"""Operazioni sui titoli e calcoli del portafoglio (tappa 6).

Le operazioni (acquisti, vendite, dividendi e titoli «già posseduti» senza data nota) sono la fonte di
verità: da queste si calcolano quantità, prezzo medio di carico, guadagni realizzati, dividendi e
l'andamento del valore nel tempo. Le posizioni della tabella «posizioni» restano per le scelte di
ogni titolo (stop, piano di accumulo, nome) e vengono tenute allineate dopo ogni modifica.

Regole:
- prezzo medio ponderato: ogni acquisto aggiunge quantità e costo (commissioni comprese); una vendita
  toglie quantità al prezzo medio e il resto è guadagno o perdita realizzata;
- gli importi in euro usano il cambio BCE del giorno dell'operazione (per il valore attuale l'ultimo
  cambio); senza cambio salvato si usa 1:1 e la valuta viene segnalata;
- il rendimento nel tempo è «ponderato per il tempo»: non lo falsano i soldi aggiunti o tolti.
"""

from __future__ import annotations

import re

import io
import math
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
import logging
from pathlib import Path

import numpy as np
import pandas as pd

from . import db, intraday, macro
from .messaggi import per_utente
from .numeri import DATA_MINIMA, VUOTI, deduci_formato, leggi_data, leggi_in_colonna, stile_colonna
from .portafoglio import valuta_posizione

log = logging.getLogger(__name__)

TIPI = {"acquisto": "Acquisto", "vendita": "Vendita", "dividendo": "Dividendo", "iniziale": "Già posseduto"}
COLONNE = ["uuid", "data", "ticker", "tipo", "quantita", "prezzo", "importo", "costi", "valuta", "conto", "nota",
           "demo"]
EPS = 1e-9
FONTE_DEMO = "demo"


class ErroreOperazione(ValueError):
    previsto = True   # errore spiegato all'utente: nel registro basta il messaggio


# --------------------------------------------------------------------- archivio

def elenco(percorso=None) -> pd.DataFrame:
    """Le operazioni valide in ordine di data (e di inserimento a parità di data)."""
    with db.connessione(percorso) as c:
        df = pd.read_sql_query(
            f"SELECT {', '.join(COLONNE)} FROM operazioni WHERE eliminato IS NULL ORDER BY data, creato, rowid", c)
    date_ = pd.to_datetime(df["data"], errors="coerce")
    if date_.isna().any():   # una data illeggibile (archivio modificato a mano): la riga si ignora, il controllo
        log.warning("%d operazioni con data illeggibile ignorate", int(date_.isna().sum()))   # dei dati la segnala
        df, date_ = df[date_.notna()].reset_index(drop=True), date_[date_.notna()].reset_index(drop=True)
    df["data"] = date_.dt.date
    for col in ("quantita", "prezzo", "importo", "costi"):
        df[col] = pd.to_numeric(df[col], errors="coerce").astype(float)
    df["costi"] = df["costi"].fillna(0.0)
    df["demo"] = df["demo"].fillna(0).astype(int).astype(bool)
    for col in ("conto", "nota"):
        df[col] = df[col].fillna("").astype(object)
    return df


def _num(v) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


# limiti di buon senso: oltre, quasi sempre è un errore di battitura
QUANTITA_MASSIMA = 1e13          # anche miliardi di monete da frazioni di centesimo
PREZZO_MASSIMO = 1e7
IMPORTO_MASSIMO = 1e9
CONTROVALORE_MASSIMO = 1e10      # quantità × prezzo


def _controlla_numero(op: dict, chiave: str, nome: str, massimo: float) -> None:
    grezzo = op.get(chiave)
    if grezzo is None or (isinstance(grezzo, str) and not grezzo.strip()):
        return
    if isinstance(grezzo, float) and math.isnan(grezzo):
        return
    x = _num(grezzo)
    if x is None:
        raise ErroreOperazione(f"{nome}: «{grezzo}» non è un numero valido.")
    if abs(x) > massimo:
        verbo = "sono troppo alte" if nome.startswith("Commissioni") else "è troppo grande"
        raise ErroreOperazione(f"{nome} {verbo} ({x:,.0f}): controlla di non aver scritto qualche zero in più."
                               .replace(",", "."))


def normalizza(op: dict) -> dict:
    """Controlla una operazione e la porta nella forma salvata. Solleva ErroreOperazione."""
    tipo = str(op.get("tipo") or "").strip().lower()
    if tipo not in TIPI:
        raise ErroreOperazione("Tipo di operazione non valido: scegli acquisto, vendita, dividendo o già posseduto.")
    ticker = db.normalizza_ticker(op.get("ticker"))
    if not ticker:
        raise ErroreOperazione("Manca il simbolo del titolo.")
    giorno = op.get("data")
    try:
        giorno = pd.Timestamp(giorno).date() if giorno is not None else None
    except (ValueError, TypeError):
        giorno = None
    if giorno is None:
        raise ErroreOperazione("Manca la data o non è valida.")
    if giorno > date.today():
        raise ErroreOperazione(f"la data {giorno:%d/%m/%Y} è nel futuro.")
    if giorno < DATA_MINIMA:
        raise ErroreOperazione(f"La data {giorno:%d/%m/%Y} è troppo vecchia: controlla l'anno.")
    _controlla_numero(op, "quantita", "La quantità", QUANTITA_MASSIMA)
    _controlla_numero(op, "prezzo", "Il prezzo", PREZZO_MASSIMO)
    _controlla_numero(op, "importo", "L'importo", IMPORTO_MASSIMO)
    _controlla_numero(op, "costi", "Commissioni e tasse", IMPORTO_MASSIMO)
    quantita, prezzo = _num(op.get("quantita")), _num(op.get("prezzo"))
    importo, costi = _num(op.get("importo")), _num(op.get("costi")) or 0.0
    if quantita and prezzo and abs(quantita * prezzo) > CONTROVALORE_MASSIMO:
        raise ErroreOperazione("Quantità per prezzo fa un importo enorme: controlla di non aver scritto qualche zero "
                               "in più.")
    if costi < 0:
        raise ErroreOperazione("Commissioni e tasse non possono essere negative.")
    if tipo == "dividendo":
        if importo is None and quantita and prezzo:
            importo = quantita * prezzo  # dividendo per azione × azioni
        if importo is None or importo <= 0:
            raise ErroreOperazione("Per un dividendo serve l'importo incassato (lordo, prima delle tasse).")
    else:
        if quantita is None or quantita <= 0:
            raise ErroreOperazione("La quantità deve essere maggiore di zero.")
        if prezzo is None or prezzo <= 0:
            raise ErroreOperazione("Il prezzo deve essere maggiore di zero.")
        importo = None
    return {
        "uuid": str(op.get("uuid") or "") or None,
        "data": giorno, "ticker": ticker, "tipo": tipo,
        "quantita": quantita, "prezzo": prezzo,
        "importo": importo, "costi": costi,
        "valuta": db.normalizza_valuta(op.get("valuta")),
        "conto": str(op.get("conto") or "").strip(),
        "nota": str(op.get("nota") or "").strip(),
        "demo": bool(op.get("demo")),
    }


def controlla_sequenza(ops: pd.DataFrame) -> str | None:
    """Messaggio d'errore se in qualche giorno si vende più di quanto si possiede."""
    for ticker, gruppo in ops.groupby("ticker", sort=False):
        q = 0.0
        for r in gruppo.itertuples():
            if r.tipo in ("acquisto", "iniziale"):
                q += r.quantita
            elif r.tipo == "vendita":
                if r.quantita > q + EPS:
                    return (f"Il {r.data:%d/%m/%Y} vendi {_q(r.quantita)} di {ticker}, ma in quel giorno ne "
                            f"possiedi {_q(q)}. Controlla la data e la quantità, o inserisci prima l'acquisto.")
                q -= r.quantita
    return None


def _q(x: float) -> str:
    return f"{x:,.6f}".rstrip("0").rstrip(".").replace(",", "X").replace(".", ",").replace("X", ".")


def _ordina(ops: pd.DataFrame) -> pd.DataFrame:
    # a parità di giorno prima gli acquisti, poi dividendi e vendite
    ordine = {"iniziale": 0, "acquisto": 1, "dividendo": 2, "vendita": 3}
    return ops.assign(_o=ops["tipo"].map(ordine)).sort_values(["data", "_o"], kind="stable").drop(columns="_o")


def _registra_titolo(c, op: dict) -> None:
    """Il titolo compare tra le posizioni e tra gli strumenti (senza toccare scelte già fatte)."""
    t = op["ticker"]
    if not c.execute("SELECT 1 FROM posizioni WHERE ticker = ?", (t,)).fetchone():
        ora = db.adesso()
        c.execute("INSERT INTO posizioni (ticker, nome, tipo, valuta, stop_pct, uuid, creato, modificato) "
                  "VALUES (?,?,?,?,?,?,?,?)",
                  (t, op.get("nome") or "", op.get("tipo_posizione") or "Azione", op["valuta"], db.STOP_PREDEFINITO,
                   db.nuovo_uuid(), ora, ora))
    if not c.execute("SELECT 1 FROM strumenti WHERE ticker = ?", (t,)).fetchone():
        c.execute("INSERT INTO strumenti (ticker, nome, valuta) VALUES (?,?,?)", (t, op.get("nome") or None,
                                                                                    op["valuta"]))


def _scrivi(c, op: dict) -> str:
    ora = db.adesso()
    codice = op.get("uuid")
    valori = (op["data"].isoformat(), op["ticker"], op["tipo"], op["quantita"], op["prezzo"], op["importo"],
              op["costi"], op["valuta"], op["conto"], op["nota"], int(op["demo"]))
    if codice and c.execute("SELECT 1 FROM operazioni WHERE uuid = ?", (codice,)).fetchone():
        c.execute("UPDATE operazioni SET data=?, ticker=?, tipo=?, quantita=?, prezzo=?, importo=?, costi=?, "
                  "valuta=?, conto=?, nota=?, demo=?, modificato=? WHERE uuid=?", (*valori, ora, codice))
    else:
        codice = codice or db.nuovo_uuid()
        c.execute("INSERT INTO operazioni (uuid, data, ticker, tipo, quantita, prezzo, importo, costi, valuta, "
                  "conto, nota, demo, creato, modificato) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (codice, *valori, ora, ora))
    _registra_titolo(c, op)
    return codice


def _verifica_in_transazione(c) -> None:
    ops = pd.read_sql_query("SELECT data, ticker, tipo, quantita FROM operazioni WHERE eliminato IS NULL", c)
    ops["data"] = pd.to_datetime(ops["data"]).dt.date
    errore = controlla_sequenza(_ordina(ops))
    if errore:
        raise ErroreOperazione(errore)


def salva(op: dict, percorso=None) -> str:
    """Aggiunge o modifica (se c'è «uuid») una operazione. Solleva ErroreOperazione se non torna."""
    op = {**op, **normalizza(op)}
    with db.connessione(percorso) as c:
        codice = _scrivi(c, op)
        _verifica_in_transazione(c)  # in caso di errore la connessione annulla tutto
    sincronizza(percorso)
    return codice


def elimina(codice: str, percorso=None) -> None:
    with db.connessione(percorso) as c:
        c.execute("UPDATE operazioni SET eliminato = ?, modificato = ? WHERE uuid = ? AND eliminato IS NULL",
                  (db.adesso(), db.adesso(), codice))
        try:
            _verifica_in_transazione(c)
        except ErroreOperazione as e:
            raise ErroreOperazione("Non posso eliminarla: senza questa operazione una vendita successiva "
                                   "supererebbe i titoli posseduti. " + str(e)) from None
    sincronizza(percorso)


def imposta_titolo(ticker: str, stop_pct: float | None = None, piano: bool | None = None, nome: str | None = None,
                   percorso=None, modo_stop: str | None = None, prezzo_stop: float | None = None,
                   valuta_stop: str | None = None) -> None:
    """Scelte di un titolo: percentuale e modo dello stop (fisso, che segue il massimo o prezzo dell'ordine
    scritto a mano), piano di accumulo (nessuno stop automatico), nome."""
    t = db.normalizza_ticker(ticker)
    if modo_stop is not None and modo_stop not in db.MODI_STOP:
        raise ErroreOperazione("Modo dello stop non valido.")
    if modo_stop == "manuale" and not (prezzo_stop is not None and math.isfinite(prezzo_stop) and prezzo_stop > 0):
        raise ErroreOperazione("Scrivi il prezzo dell'ordine di stop che hai sul broker.")
    with db.connessione(percorso) as c:
        if stop_pct is not None:
            if not 0 < stop_pct < 100:
                raise ErroreOperazione("Lo stop deve essere tra 0 e 100%.")
            c.execute("UPDATE posizioni SET stop_pct = ?, modificato = ? WHERE ticker = ?", (stop_pct, db.adesso(), t))
        if modo_stop is not None:
            manuale = modo_stop == "manuale"
            c.execute("UPDATE posizioni SET modo_stop = ?, prezzo_stop = ?, valuta_stop = ?, modificato = ? "
                      "WHERE ticker = ?", (modo_stop, prezzo_stop if manuale else None,
                                           db.normalizza_valuta(valuta_stop) if manuale and valuta_stop else None,
                                           db.adesso(), t))
        if piano is not None:
            c.execute("UPDATE posizioni SET tipo = ?, modificato = ? WHERE ticker = ?",
                      ("PAC" if piano else "Azione", db.adesso(), t))
        if nome is not None:
            c.execute("UPDATE posizioni SET nome = ?, modificato = ? WHERE ticker = ?", (nome.strip(), db.adesso(), t))


# ------------------------------------------------------------------------ cambi

class Cambi:
    """Cambi BCE (unità di valuta per un euro) con memoria.

    Se una valuta non ha nessun cambio salvato il risultato è NaN (mai 1:1 in silenzio): i valori in quella
    valuta restano fuori dai totali, che diventano «parziali». Se il cambio c'è ma è vecchio si usa l'ultimo
    disponibile e se ne ricorda la data."""

    def __init__(self, percorso=None):
        self.percorso = percorso
        self._serie: dict[str, pd.Series] = {}
        self.mancanti: set[str] = set()
        self.date_usate: dict[str, date] = {}   # data dell'ultimo cambio usato per ogni valuta

    def serie(self, valuta: str) -> pd.Series:
        v = db.normalizza_valuta(valuta)
        if v not in self._serie:
            self._serie[v] = pd.Series(dtype=float) if v == "EUR" else macro.serie_cambio(v, self.percorso)
        return self._serie[v]

    def disponibile(self, valuta: str) -> bool:
        v = db.normalizza_valuta(valuta)
        return v == "EUR" or len(self.serie(v)) > 0

    def al(self, valuta: str, giorno=None) -> float:
        v = db.normalizza_valuta(valuta)
        if v == "EUR":
            return 1.0
        s = self.serie(v)
        if len(s) == 0:
            self.mancanti.add(v)
            return float("nan")
        if giorno is None:
            self.date_usate[v] = s.index[-1].date()
            return float(s.iloc[-1])
        prima = s.loc[:pd.Timestamp(giorno)]
        return float(prima.iloc[-1] if len(prima) else s.iloc[0])

    def su_date(self, valuta: str, indice: pd.DatetimeIndex) -> pd.Series:
        v = db.normalizza_valuta(valuta)
        if v == "EUR":
            return pd.Series(1.0, index=indice)
        s = self.serie(v)
        if len(s) == 0:
            self.mancanti.add(v)
            return pd.Series(np.nan, index=indice)
        return s.reindex(s.index.union(indice)).ffill().bfill().reindex(indice)

    def cambi_vecchi(self, giorni: int = 7) -> dict[str, date]:
        """Valute il cui ultimo cambio usato ha più di «giorni» giorni (per avvisare)."""
        limite = date.today() - pd.Timedelta(days=giorni)
        return {v: d for v, d in self.date_usate.items() if d < limite}


_CODICI_VALUTA = {"EUR", "USD", "GBP", "CHF", "JPY", "CAD", "AUD", "SEK", "NOK", "DKK", "PLN", "HKD", "CNY",
                  "USDT", "USDC"}


def valuta_quotazione(ticker: str, strumento: dict | None, valuta_operazioni: str) -> str:
    """La valuta dei prezzi salvati del titolo.

    - prezzi importati da un file (o dimostrativi): la valuta indicata all'importazione;
    - la valuta indicata dalla fonte dei prezzi, se l'ha detta (Yahoo: sterline, dollari, pence già convertiti);
    - simboli con la valuta nel nome («BTC-EUR», «ETH-USD»): quella;
    - simboli con il suffisso di una borsa («VWCE.DE» → EUR, «ENI.MI» → EUR, «.SW» → CHF): quella della borsa;
    - simboli americani senza suffisso («AAPL», «BRK.B»): USD, anche se pagati in euro su Trade Republic;
    - tutto il resto (ISIN, simboli non riconosciuti): la valuta salvata per lo strumento se non è quella
      predefinita, altrimenti quella delle operazioni."""
    import re

    from .fonti import simboli
    info = strumento or {}
    fonte = str(info.get("fonte") or "")
    salvata = info.get("valuta") if isinstance(info.get("valuta"), str) and info.get("valuta").strip() else None
    if fonte in ("csv", FONTE_DEMO):
        return db.normalizza_valuta(salvata or valuta_operazioni)
    detta = info.get("valuta_fonte")
    if fonte and isinstance(detta, str) and detta.strip():   # la fonte dei prezzi ha detto la valuta
        return db.normalizza_valuta(detta)
    t = (ticker or "").strip().upper()
    m = re.fullmatch(r"[A-Z0-9]{2,10}-([A-Z]{3,4})", t)
    if m and m.group(1) in _CODICI_VALUTA:
        return db.normalizza_valuta(m.group(1))
    if fonte:
        radice, b = simboli.separa(t)
        if b is not None and b.suffisso:
            return b.valuta
        if b is not None and re.fullmatch(r"[A-Z]{1,5}([.-][A-Z])?", t):   # borsa USA («BRK.B» o «BRK-B»)
            return "USD"
    if salvata and db.normalizza_valuta(salvata) != "EUR":
        return db.normalizza_valuta(salvata)
    return db.normalizza_valuta(valuta_operazioni)


def valuta_titolo(ticker: str, percorso=None) -> str:
    """La valuta dei prezzi salvati di un titolo, decisa in un solo posto (valuta_quotazione): la usano
    Portafoglio, Analisi, Pianifica e Rapporto, così un titolo americano comprato in euro resta in dollari."""
    t = db.normalizza_ticker(ticker)
    info = db.strumento(t, percorso)
    with db.connessione(percorso) as c:
        r = c.execute("SELECT valuta FROM operazioni WHERE ticker = ? AND tipo != 'dividendo' "
                      "ORDER BY data DESC, creato DESC LIMIT 1", (t,)).fetchone()
    return valuta_quotazione(t, info, (r[0] if r and r[0] else None) or (info or {}).get("valuta") or "EUR")


# ------------------------------------------------------------------------ calcoli

def stato_titoli(ops: pd.DataFrame, cambi: Cambi | None = None) -> dict[str, dict]:
    """Per ogni titolo: quantità, costo (valuta e euro), realizzato, dividendi, costi, primo acquisto."""
    cambi = cambi or Cambi()
    esito: dict[str, dict] = {}
    for r in _ordina(ops).itertuples():
        s = esito.setdefault(r.ticker, {"quantita": 0.0, "costo": 0.0, "costo_eur": 0.0, "realizzato": 0.0,
                                        "realizzato_eur": 0.0, "dividendi": 0.0, "dividendi_eur": 0.0,
                                        "costi_eur": 0.0, "versato_eur": 0.0, "incassato_eur": 0.0,
                                        "primo": None, "valuta": r.valuta, "valute": set(), "demo": False,
                                        "operazioni": 0})
        s["valute"].add(db.normalizza_valuta(r.valuta))
        fx = cambi.al(r.valuta, r.data)
        if fx != fx and r.tipo == "dividendo":
            # dividendo in una valuta senza cambio: resta fuori dai totali (segnati «parziali»), il titolo no
            s["dividendi_senza_cambio"] = True
            s["operazioni"] += 1
            s["dividendi"] += r.importo - r.costi
            continue
        if fx != fx:
            s["senza_cambio"] = True   # acquisto o vendita senza cambio: titolo fuori dai totali
        s["operazioni"] += 1
        s["demo"] = s["demo"] or bool(r.demo)
        s["costi_eur"] += r.costi / fx
        if r.tipo in ("acquisto", "iniziale"):
            spesa = r.quantita * r.prezzo + r.costi
            if s["quantita"] <= EPS:
                s["primo"] = r.data
            s["quantita"] += r.quantita
            s["costo"] += spesa
            s["costo_eur"] += spesa / fx
            s["versato_eur"] += spesa / fx
        elif r.tipo == "vendita":
            q = min(r.quantita, s["quantita"])
            quota = q / s["quantita"] if s["quantita"] > EPS else 0.0
            ricavo = r.quantita * r.prezzo - r.costi
            s["realizzato"] += ricavo - s["costo"] * quota
            s["realizzato_eur"] += ricavo / fx - s["costo_eur"] * quota
            s["costo"] -= s["costo"] * quota
            s["costo_eur"] -= s["costo_eur"] * quota
            s["quantita"] -= q
            s["incassato_eur"] += ricavo / fx
            if s["quantita"] <= EPS:
                s["quantita"], s["costo"], s["costo_eur"] = 0.0, 0.0, 0.0
        elif r.tipo == "dividendo":
            netto = r.importo - r.costi
            s["dividendi"] += netto
            s["dividendi_eur"] += netto / fx
            s["incassato_eur"] += netto / fx
    return esito


def sincronizza(percorso=None) -> None:
    """Riporta nelle posizioni la quantità e il prezzo medio calcolati dalle operazioni."""
    cambi = Cambi(percorso)
    stato = stato_titoli(elenco(percorso), cambi)
    strumenti = {r["ticker"]: r for r in db.carica_strumenti(percorso).to_dict("records")}
    with db.connessione(percorso) as c:
        for t, s in stato.items():
            # posizione espressa nella valuta della quotazione, come i prezzi salvati (AAPL in USD anche se
            # pagata in euro), così prezzo medio, prezzo attuale e stop sono confrontabili
            ha_prezzi = c.execute("SELECT 1 FROM prezzi WHERE ticker = ? LIMIT 1", (t,)).fetchone() is not None
            valuta_q = valuta_quotazione(t, strumenti.get(t), s["valuta"]) if ha_prezzi else s["valuta"]
            if s["quantita"] <= EPS:
                pmc = None
            elif s["valute"] == {valuta_q}:
                pmc = s["costo"] / s["quantita"]
            else:
                fx = cambi.al(valuta_q)
                pmc = s["costo_eur"] * fx / s["quantita"] if fx == fx else None
            s = {**s, "valuta": valuta_q}
            ultimo = c.execute("SELECT chiusura FROM prezzi WHERE ticker = ? ORDER BY data DESC LIMIT 1", (t,)).fetchone()
            c.execute("UPDATE posizioni SET quantita = ?, prezzo_carico = ?, valuta = ?, "
                      "prezzo_attuale = COALESCE(?, prezzo_attuale) WHERE ticker = ?",
                      (s["quantita"], pmc, s["valuta"], ultimo[0] if ultimo else None, t))


_PAROLE_CATEGORIA = (
    # (categoria, parole intere): prima il tipo dichiarato, poi il nome; mai pezzi di parola (Netflix non è un ETF)
    ("Cripto", ("crypto", "cripto", "criptovaluta", "bitcoin", "ethereum", "btc", "eth")),
    ("Obbligazioni", ("obbligazioni", "obbligazionario", "obbligazionari", "obbligazionaria",
                      "obbligazionarie", "obbligazione", "obbligazionaire", "anleihen", "renten", "bond", "bonds", "govt", "govies", "government",
                      "treasury", "treasuries", "btp", "bund", "aggregate")),
    ("Materie prime", ("etc", "commodity", "commodities", "oro", "gold", "silver", "argento", "materie")),
    ("ETF e fondi", ("etf", "etp", "fund", "fondo", "fondi", "ucits", "index")),
    ("Azioni", ("azione", "azioni", "stock", "stocks", "equity", "share", "shares", "adr")),
)
_CRIPTO_SIMBOLO = re.compile(r"^[A-Z0-9]{2,10}-(EUR|USD|USDT|GBP|CHF)$")


_STRUMENTI_QUOTATI = {"etf", "etc", "etn", "etp", "fund", "fondo", "fondi", "ucits", "index"}
_AZIONARIO_NEL_NOME = {"miners", "mining", "producers", "equity", "stocks", "shares"}


def categoria(tipo: str | None, nome: str | None = "", ticker: str | None = None) -> str:
    """Tipo di strumento in parole semplici, per la ripartizione e per le ipotesi di Pianifica.

    Conta prima il tipo dichiarato («Azione», «ETF»…), poi il nome, cercando solo parole intere. Un'azione resta
    un'azione anche se nel nome c'è «Gold» (Goldman Sachs) o «etf» dentro un'altra parola (Netflix). I simboli come
    «BTC-EUR» sono cripto. Per ETF, ETC, ETN ed ETP la classe la dice il nome (un ETC su Bitcoin è cripto, un ETF
    su società minerarie d'oro è azionario). Nel dubbio «Altro», mai indovinato."""
    def testo(x) -> str:   # dalle tabelle possono arrivare NaN o None
        return x if isinstance(x, str) else ""

    if isinstance(ticker, str) and _CRIPTO_SIMBOLO.match(ticker.strip().upper()):
        return "Cripto"
    parole_tipo = set(re.findall(r"[a-zà-ù]+", testo(tipo).lower()))
    parole_nome = set(re.findall(r"[a-zà-ù]+", testo(nome).lower()))

    def classi(parole: set[str]) -> list[str]:
        return [c for c, chiavi in _PAROLE_CATEGORIA if parole & set(chiavi)]

    quotato = bool((parole_tipo | parole_nome) & _STRUMENTI_QUOTATI)
    if "Azioni" in classi(parole_tipo) and not (parole_tipo & _STRUMENTI_QUOTATI):
        return "Azioni"                # il tipo dichiarato «Azione» vince sul resto del nome
    if quotato:
        if parole_nome & _AZIONARIO_NEL_NOME and "Cripto" not in classi(parole_nome):
            return "ETF e fondi"       # Gold Miners, Gold Producers: azioni, non oro
        dal_nome = classi(parole_nome)
        for c in ("Cripto", "Obbligazioni"):
            if c in dal_nome:
                return c
        if "Materie prime" in dal_nome or parole_tipo & {"etc"}:
            return "Materie prime"     # ETC senza altro nel nome: per lo più metalli e materie prime
        return "ETF e fondi"
    for parole in (parole_tipo, parole_nome):
        trovate = classi(parole)
        if trovate:
            return trovate[0]
    return "Altro"


import threading as _threading

SOLO_LETTURA = _threading.local()   # il controllo dei dati valuta senza scrivere nell'archivio (solo nel suo thread)


def _prezzi(ticker: str, percorso=None) -> pd.Series:
    s = db.carica_prezzi(ticker, percorso)
    s = s[s > 0]
    info = db.strumento(ticker, percorso) or {}
    if len(s) and not info.get("valuta_fonte") and info.get("fonte") not in ("csv", FONTE_DEMO) \
            and db.sembra_in_pence(ticker, float(s.iloc[-1]), percorso):
        # prezzi di Londra salvati in pence: corretti una volta per tutte nell'archivio (grafici, Analisi, Pianifica)
        if not getattr(SOLO_LETTURA, "attivo", False):
            db.correggi_pence(ticker, percorso)
        s = s / 100
        s.attrs["in_pence"] = True
    return s


@dataclass
class Valutazione:
    posizioni: pd.DataFrame       # titoli posseduti oggi
    chiuse: pd.DataFrame          # titoli venduti del tutto (guadagno realizzato e dividendi)
    totali: dict
    senza_cambio: list[str]
    senza_prezzi: list[str]


COLONNE_VALUTAZIONE = ["ticker", "nome", "categoria", "valuta", "valuta_operazioni", "quantita", "prezzo_medio",
                       "prezzo", "data_prezzo", "ora_prezzo",
                       "prezzo_da_operazione", "valore", "valore_eur", "costo_eur", "guadagno_eur", "guadagno_pct",
                       "oggi_eur", "oggi_pct", "peso", "piano", "stop_pct", "modo_stop", "prezzo_stop", "valuta_stop",
                       "livello_stop", "scarto_stop",
                       "stato_stop", "codice_stop", "realizzato_eur", "dividendi_eur", "primo", "demo"]


def valuta(percorso=None) -> Valutazione:
    """Posizioni di oggi con valore, guadagni, peso e stato dello stop; totali del portafoglio."""
    ops = elenco(percorso)
    cambi = Cambi(percorso)
    stato = stato_titoli(ops, cambi)
    impostazioni = {r["ticker"]: r for r in db.carica_posizioni(percorso).to_dict("records")}
    strumenti = {r["ticker"]: r for r in db.carica_strumenti(percorso).to_dict("records")}
    modi_stop = db.impostazioni_stop(percorso)
    righe, chiuse, senza_prezzi = [], [], []
    in_pence: list[str] = []
    ultimo_op_prezzo = {}
    for r in ops.itertuples():
        if r.tipo != "dividendo":
            ultimo_op_prezzo[r.ticker] = (r.prezzo, r.data, db.normalizza_valuta(r.valuta))
    prezzi_seduta = intraday.tutti(percorso) if intraday.attivo(percorso) else {}
    for t, s in stato.items():
        imp = impostazioni.get(t, {})
        st = strumenti.get(t, {})
        nome = imp.get("nome") or st.get("nome") or ""
        if s["quantita"] <= EPS:
            chiuse.append({"ticker": t, "nome": nome, "realizzato_eur": s["realizzato_eur"],
                           "dividendi_eur": s["dividendi_eur"], "demo": s["demo"]})
            continue
        prezzi = _prezzi(t, percorso)
        da_operazione = len(prezzi) == 0
        if da_operazione:
            senza_prezzi.append(t)
            prezzo, giorno, valuta_ultima = ultimo_op_prezzo.get(t, (s["costo"] / s["quantita"], s["primo"],
                                                                     s["valuta"]))
            precedente = None
            massimo = None
        else:
            prezzo, giorno = float(prezzi.iloc[-1]), prezzi.index[-1].date()
            precedente = float(prezzi.iloc[-2]) if len(prezzi) > 1 else None
            dal_primo = prezzi.loc[pd.Timestamp(s["primo"]):] if s["primo"] else prezzi
            massimo = float(dal_primo.max()) if len(dal_primo) else None
        ora_prezzo = None
        lv = intraday.prezzo(t, percorso, _cache=prezzi_seduta) if prezzi_seduta else None
        if lv and not da_operazione and lv["seduta"] > giorno and \
                (not lv["valuta"] or lv["valuta"] == valuta_quotazione(t, st, s["valuta"])):
            # seduta in corso: ultimo prezzo (ritardo ~15 min); «oggi» rispetto alla chiusura precedente data da
            # Yahoo (l'ultima salvata può essere di qualche seduta fa). Il massimo per lo stop che lo segue resta
            # quello delle chiusure: un prezzo provvisorio non lo alza (il giorno dopo non potrebbe riscendere)
            precedente, prezzo, giorno = lv["precedente"] or prezzo, lv["prezzo"], lv["seduta"]
            ora_prezzo = lv["quando"]   # «delle 15:42 di oggi» o «del 23/12 alle 17:45»
        # prezzi nella valuta della quotazione (es. AAPL in USD), costo nella valuta in cui hai pagato (es. EUR su
        # Trade Republic): il valore si converte con il cambio di oggi, il costo con quello del giorno di ogni operazione
        # senza storico il prezzo è quello dell'ultima operazione, nella sua valuta
        valuta_q = valuta_ultima if da_operazione else valuta_quotazione(t, st, s["valuta"])
        fx = cambi.al(valuta_q)
        stessa_valuta = s["valute"] == {valuta_q}
        if stessa_valuta:
            pmc = s["costo"] / s["quantita"]
        else:   # prezzo medio espresso nella valuta della quotazione, per confrontarlo con il prezzo e lo stop
            pmc = s["costo_eur"] * fx / s["quantita"] if fx == fx else float("nan")
        if not da_operazione and prezzi.attrs.get("in_pence"):
            in_pence.append(t)
        valore = s["quantita"] * prezzo
        piano = (imp.get("tipo") or "Azione") == "PAC"
        modo, prezzo_stop, valuta_stop = modi_stop.get(t, (db.MODO_STOP_PREDEFINITO, None, None))
        stop_in_quotazione = prezzo_stop
        if modo == "manuale" and prezzo_stop is not None and valuta_stop and \
                db.normalizza_valuta(valuta_stop) != valuta_q:
            # ordine scritto in euro (come su Trade Republic) per un titolo quotato in dollari: lo si confronta
            # col prezzo convertendolo al cambio di oggi
            fx_stop = cambi.al(valuta_stop)
            stop_in_quotazione = prezzo_stop * fx / fx_stop if fx == fx and fx_stop == fx_stop else None
        stop = valuta_posizione({"ticker": t, "tipo": "PAC" if piano else "Azione", "prezzo_carico": pmc,
                                 "prezzo_attuale": prezzo, "quantita": s["quantita"], "stop_pct": imp.get("stop_pct"),
                                 "massimo": massimo, "valuta": valuta_q, "modo_stop": modo,
                                 "prezzo_stop": stop_in_quotazione})
        oggi = s["quantita"] * (prezzo - precedente) / fx if precedente and fx == fx else None
        valore_eur = valore / fx
        righe.append({
            "ticker": t, "nome": nome, "categoria": categoria(st.get("tipo"), nome, t), "valuta": valuta_q,
            "valuta_operazioni": "/".join(sorted(s["valute"])),
            "quantita": s["quantita"], "prezzo_medio": pmc, "prezzo": prezzo, "data_prezzo": giorno,
            "ora_prezzo": ora_prezzo,
            "prezzo_da_operazione": da_operazione, "valore": valore, "valore_eur": valore_eur,
            "costo_eur": s["costo_eur"], "guadagno_eur": valore_eur - s["costo_eur"],
            "guadagno_pct": valore_eur / s["costo_eur"] - 1 if s["costo_eur"] > EPS else None,
            "oggi_eur": oggi, "oggi_pct": prezzo / precedente - 1 if precedente else None,
            "peso": None, "piano": piano, "stop_pct": imp.get("stop_pct") or db.STOP_PREDEFINITO,
            "modo_stop": modo, "prezzo_stop": prezzo_stop, "valuta_stop": valuta_stop,
            "livello_stop": stop["livello_stop"], "scarto_stop": stop["scarto_dallo_stop"],
            "stato_stop": stop["stato"], "codice_stop": stop["codice"],
            "realizzato_eur": s["realizzato_eur"], "dividendi_eur": s["dividendi_eur"], "primo": s["primo"],
            "demo": s["demo"],
        })
    if any(r["ora_prezzo"] for r in righe):
        # una seduta è in corso: «Oggi» vale solo per i titoli con il prezzo di oggi. Chi ha la chiusura di ieri
        # (borsa non ancora aperta, o chiusa per festa) non somma la variazione di ieri a quella di oggi
        oggi_it = max(r["data_prezzo"] for r in righe if r["ora_prezzo"])
        for r in righe:
            if not r["ora_prezzo"] and r["data_prezzo"] is not None and r["data_prezzo"] < oggi_it:
                r["oggi_eur"] = r["oggi_pct"] = None
    pos = pd.DataFrame(righe, columns=COLONNE_VALUTAZIONE)
    # un titolo senza nome (solo ISIN) resta None, non NaN: chi legge fa «nome or ticker»
    pos["nome"] = pd.Series([x if isinstance(x, str) and x.strip() else None for x in pos["nome"]],
                            index=pos.index, dtype=object)
    # i titoli senza nessun cambio (valore o costo NaN) restano fuori dai totali, che diventano «parziali»
    incompleti = {t for t, s in stato.items() if s.get("senza_cambio")}
    con_cambio = pos[pos["valore_eur"].notna() & pos["costo_eur"].notna() & ~pos["ticker"].isin(incompleti)] \
        if len(pos) else pos
    esclusi = sorted(set(pos["ticker"]) - set(con_cambio["ticker"])) if len(pos) else []
    esclusi_chiusi = sorted(t for t, s in stato.items() if s["quantita"] <= EPS and s.get("senza_cambio"))
    totale = float(con_cambio["valore_eur"].sum()) if len(con_cambio) else 0.0
    if totale > 0:
        pos["peso"] = pos["valore_eur"] / totale
    pos = pos.sort_values("valore_eur", ascending=False, na_position="last").reset_index(drop=True)
    oggi_noti = con_cambio["oggi_eur"].dropna() if len(con_cambio) else pd.Series(dtype=float)
    base_oggi = float(con_cambio.loc[con_cambio["oggi_eur"].notna(), "valore_eur"].sum()) - float(oggi_noti.sum()) \
        if len(oggi_noti) else 0.0
    if len(oggi_noti) and any(r["ora_prezzo"] for r in righe):
        base_oggi = totale - float(oggi_noti.sum())   # seduta in corso: la percentuale è sull'intero portafoglio
    validi = {t: s for t, s in stato.items() if t not in esclusi and t not in esclusi_chiusi}
    dividendi_esclusi = sorted(t for t, s in validi.items() if s.get("dividendi_senza_cambio"))
    realizzato = sum(s["realizzato_eur"] for s in validi.values())
    dividendi = sum(s["dividendi_eur"] for s in validi.values())
    versato = sum(s["versato_eur"] for s in validi.values())
    incassato = sum(s["incassato_eur"] for s in validi.values())
    costo_aperte = float(con_cambio["costo_eur"].sum()) if len(con_cambio) else 0.0
    totali = {
        "valore": totale, "costo": costo_aperte, "guadagno_aperto": totale - costo_aperte,
        "guadagno_aperto_pct": totale / costo_aperte - 1 if costo_aperte > EPS else None,
        "realizzato": realizzato, "dividendi": dividendi,
        "guadagno_totale": totale + incassato - versato, "versato": versato, "incassato": incassato,
        "guadagno_totale_pct": (totale + incassato - versato) / versato if versato > EPS else None,
        "oggi": float(oggi_noti.sum()) if len(oggi_noti) else None,
        "oggi_pct": float(oggi_noti.sum()) / base_oggi if len(oggi_noti) and base_oggi > EPS else None,
        "ultimo_giorno": max((d for d in pos["data_prezzo"] if d is not None), default=None) if len(pos) else None,
        "ora_prezzi": max((o for o in pos["ora_prezzo"] if isinstance(o, str) and o), default=None)
        if len(pos) else None,
        "posizioni": int(len(pos)), "operazioni": int(len(ops)),
        "stop": int((pos["codice_stop"] == "stop").sum()) if len(pos) else 0,
        "vicino": int((pos["codice_stop"] == "vicino").sum()) if len(pos) else 0,
        "demo": bool(ops["demo"].any()) if len(ops) else False,
        "parziale": bool(esclusi or esclusi_chiusi or dividendi_esclusi), "esclusi": esclusi + esclusi_chiusi,
        "dividendi_esclusi": dividendi_esclusi,
        "cambi_vecchi": cambi.cambi_vecchi(),
        "in_pence": in_pence,
    }
    return Valutazione(pos, pd.DataFrame(chiuse, columns=["ticker", "nome", "realizzato_eur", "dividendi_eur", "demo"]),
                       totali, sorted(cambi.mancanti), senza_prezzi)


def xirr(flussi: list[tuple[date, float]]) -> float | None:
    """Tasso annuo che azzera il valore attuale dei flussi (negativi i soldi messi, positivi quelli ricevuti
    e il valore finale). None se non esiste o se i flussi coprono meno di un anno."""
    flussi = [(d, float(x)) for d, x in flussi if x == x and abs(x) > EPS]
    if len(flussi) < 2 or not any(x < 0 for _, x in flussi) or not any(x > 0 for _, x in flussi):
        return None
    inizio = min(d for d, _ in flussi)
    if (max(d for d, _ in flussi) - inizio).days < 365:
        return None
    t = [((d - inizio).days / 365.25, x) for d, x in flussi]

    def van(r: float) -> float:
        return sum(x / (1 + r) ** anni for anni, x in t)

    basso, alto = -0.99, 10.0
    if van(basso) * van(alto) > 0:
        return None
    for _ in range(200):
        medio = (basso + alto) / 2
        if van(basso) * van(medio) <= 0:
            alto = medio
        else:
            basso = medio
    return (basso + alto) / 2


def rendimento_personale(v: "Valutazione | None" = None, percorso=None, oggi: date | None = None) -> float | None:
    """Rendimento annuo «tuo» (XIRR, in euro): tiene conto di quando e quanto hai versato, quindi per un piano
    di accumulo è il numero più utile. Esclusi i titoli senza cambio."""
    v = v or valuta(percorso)
    esclusi = set(v.totali.get("esclusi") or [])
    cambi = Cambi(percorso)
    flussi = []
    for r in elenco(percorso).itertuples():
        if r.ticker in esclusi:
            continue
        fx = cambi.al(r.valuta, r.data)
        if fx != fx:
            continue
        if r.tipo in ("acquisto", "iniziale"):
            flussi.append((r.data, -(r.quantita * r.prezzo + r.costi) / fx))
        elif r.tipo == "vendita":
            flussi.append((r.data, (r.quantita * r.prezzo - r.costi) / fx))
        else:
            flussi.append((r.data, (r.importo - r.costi) / fx))
    if v.totali["valore"] > 0:
        flussi.append((oggi or v.totali.get("ultimo_giorno") or date.today(), v.totali["valore"]))
    return xirr(flussi)


def serie_valore(percorso=None, fino_a: date | None = None) -> pd.DataFrame:
    """Andamento giorno per giorno (in euro): valore, versato netto, incassato, guadagno, indice da 100.

    L'indice è il rendimento ponderato per il tempo: confronta il valore di ogni giorno con quello del
    giorno prima, togliendo i soldi aggiunti o ritirati, quindi misura come sono andati i titoli e non
    quanto hai versato."""
    ops = _ordina(elenco(percorso))
    colonne = ["valore", "versato", "incassato", "guadagno", "indice"]
    if len(ops) == 0:
        return pd.DataFrame(columns=colonne)
    cambi = Cambi(percorso)
    prezzi = {t: _prezzi(t, percorso) for t in ops["ticker"].unique()}
    ultimo = max([s.index[-1] for s in prezzi.values() if len(s)] + [pd.Timestamp(ops["data"].max())])
    if fino_a is not None:
        ultimo = min(ultimo, pd.Timestamp(fino_a))
    giorni = pd.bdate_range(pd.Timestamp(ops["data"].min()), ultimo)
    if len(giorni) == 0:
        return pd.DataFrame(columns=colonne)
    valore = pd.Series(0.0, index=giorni)
    flussi = pd.Series(0.0, index=giorni)
    redditi = pd.Series(0.0, index=giorni)
    strumenti = {r["ticker"]: r for r in db.carica_strumenti(percorso).to_dict("records")}
    fx_op: dict[str, pd.Series] = {}
    for t, g in ops.groupby("ticker", sort=False):
        scambi = g[g["tipo"] != "dividendo"]
        valute_scambi = {db.normalizza_valuta(v) for v in scambi["valuta"]}
        ultima_valuta = scambi["valuta"].iloc[-1] if len(scambi) else g["valuta"].iloc[-1]
        valuta_q = valuta_quotazione(t, strumenti.get(t), ultima_valuta) if len(prezzi[t]) else \
            db.normalizza_valuta(ultima_valuta)
        if not all(cambi.disponibile(v) for v in valute_scambi | {valuta_q}):
            continue   # senza cambio il titolo resta fuori dall'andamento (come dai totali), mai contato 1:1
        fx_q = cambi.su_date(valuta_q, giorni)
        delta = pd.Series(0.0, index=giorni)
        prezzo_op = pd.Series(np.nan, index=giorni)
        for r in g.itertuples():
            d = giorni[giorni.searchsorted(pd.Timestamp(r.data))] if pd.Timestamp(r.data) <= giorni[-1] else None
            if d is None:
                continue
            v_op = db.normalizza_valuta(r.valuta)
            if v_op not in fx_op:
                fx_op[v_op] = cambi.su_date(v_op, giorni)
            f = fx_op[v_op].loc[d]
            if f != f:   # dividendo in una valuta senza cambio: resta fuori (il titolo no)
                continue
            # prezzo dell'operazione portato nella valuta della quotazione (serve prima dell'inizio dello storico)
            prezzo_q = r.prezzo * fx_q.loc[d] / f if r.tipo != "dividendo" else None
            if r.tipo in ("acquisto", "iniziale"):
                delta[d] += r.quantita
                flussi[d] += (r.quantita * r.prezzo + r.costi) / f
                prezzo_op[d] = prezzo_q
            elif r.tipo == "vendita":
                delta[d] -= r.quantita
                flussi[d] -= (r.quantita * r.prezzo - r.costi) / f
                prezzo_op[d] = prezzo_q
            else:
                redditi[d] += (r.importo - r.costi) / f
        quantita = delta.cumsum().clip(lower=0)
        p = prezzi[t]
        chiusure = p.reindex(p.index.union(giorni)).ffill().reindex(giorni) if len(p) else pd.Series(np.nan, index=giorni)
        chiusure = chiusure.fillna(prezzo_op.ffill()).bfill()
        valore += (quantita * chiusure / fx_q).fillna(0.0)
    versato = flussi.cumsum()
    incassato = redditi.cumsum()
    prima = valore.shift(1).fillna(0.0)
    rend = pd.Series(0.0, index=giorni)
    con_base = prima > EPS
    rend[con_base] = (valore[con_base] + redditi[con_base] - flussi[con_base]) / prima[con_base] - 1
    nuovi = (~con_base) & (flussi > EPS)
    rend[nuovi] = (valore[nuovi] + redditi[nuovi]) / flussi[nuovi] - 1
    indice = 100 * (1 + rend).cumprod()
    # i soldi versati non sono guadagno: guadagno = valore + dividendi incassati − versato netto
    guadagno = valore + incassato - versato
    return pd.DataFrame({"valore": valore, "versato": versato, "incassato": incassato, "guadagno": guadagno,
                         "indice": indice})


def ripartizione(posizioni: pd.DataFrame, per: str = "categoria") -> pd.DataFrame:
    """Valore e peso raggruppati per «categoria», «valuta» o «titolo»."""
    if len(posizioni) == 0:
        return pd.DataFrame(columns=["etichetta", "valore", "peso"])
    if per == "titolo":
        chiave = posizioni["nome"].where(posizioni["nome"] != "", posizioni["ticker"])
    else:
        chiave = posizioni[per]
    g = posizioni.groupby(chiave)["valore_eur"].sum().sort_values(ascending=False)
    totale = g.sum()
    return pd.DataFrame({"etichetta": g.index.astype(str), "valore": g.to_numpy(),
                         "peso": (g / totale).to_numpy() if totale > 0 else 0.0})


# ------------------------------------------------------------ importazione da file

_ALIAS = {
    "data": "data", "date": "data", "giorno": "data", "data operazione": "data", "data valuta": "data",
    "ticker": "ticker", "simbolo": "ticker", "symbol": "ticker", "isin": "ticker", "codice": "ticker",
    "nome": "nome", "name": "nome", "titolo": "nome", "strumento": "nome", "descrizione titolo": "nome",
    "tipo": "tipo", "operazione": "tipo", "type": "tipo", "side": "tipo", "movimento": "tipo", "segno": "tipo",
    "quantita": "quantita", "quantità": "quantita", "qty": "quantita", "quantity": "quantita", "pezzi": "quantita",
    "azioni": "quantita", "shares": "quantita", "quote": "quantita",
    "prezzo": "prezzo", "price": "prezzo", "prezzo unitario": "prezzo", "prezzo eseguito": "prezzo",
    "importo": "importo", "amount": "importo", "totale": "importo", "controvalore": "importo",
    "commissioni": "costi", "commissione": "costi", "costi": "costi", "fee": "costi", "fees": "costi",
    "spese": "costi",
    "tasse": "tasse", "taxes": "tasse", "imposte": "tasse", "tax": "tasse",
    "valuta": "valuta", "currency": "valuta", "divisa": "valuta",
    "conto": "conto", "broker": "conto", "account": "conto", "banca": "conto",
    "nota": "nota", "note": "nota", "descrizione": "nota", "notes": "nota",
}
_TIPI_TESTO = {
    "acquisto": "acquisto", "acq": "acquisto", "a": "acquisto", "buy": "acquisto", "compra": "acquisto",
    "comprato": "acquisto", "purchase": "acquisto", "b": "acquisto", "sottoscrizione": "acquisto",
    "piano di accumulo": "acquisto", "pac": "acquisto", "savings plan": "acquisto", "saving plan": "acquisto",
    "vendita": "vendita", "v": "vendita", "sell": "vendita", "vendi": "vendita", "venduto": "vendita",
    "sale": "vendita", "s": "vendita", "rimborso": "vendita",
    "dividendo": "dividendo", "dividend": "dividendo", "div": "dividendo", "cedola": "dividendo",
    "coupon": "dividendo", "distribuzione": "dividendo", "provento": "dividendo",
    "iniziale": "iniziale", "già posseduto": "iniziale", "gia posseduto": "iniziale", "saldo iniziale": "iniziale",
}
MODELLO_CSV = (
    "data;tipo;simbolo;nome;quantita;prezzo;importo;commissioni;valuta;conto;nota\n"
    "15/01/2025;acquisto;VWCE.DE;Vanguard FTSE All-World;10;110,50;;1,00;EUR;Trade Republic;\n"
    "20/03/2025;dividendo;VWCE.DE;;;;3,20;0,83;EUR;Trade Republic;Tasse 26%\n"
    "02/06/2025;vendita;VWCE.DE;;4;121,30;;1,00;EUR;Trade Republic;\n"
)


@dataclass
class LetturaFile:
    righe: list[dict]
    errori: list[str]
    colonne_riconosciute: list[str]
    avvisi: list[str] = field(default_factory=list)   # come ho letto numeri e date dubbi, righe uguali
    # colonne di quantità o prezzi con numeri come «1.250»: da chiedere (colonna, nome, esempio, decimale, migliaia)
    domande: list[dict] = field(default_factory=list)


def _data(testo, formato: str | None = None) -> date | None:
    if testo is None or (isinstance(testo, float) and math.isnan(testo)):
        return None
    t = str(testo).strip()
    if not t:
        return None
    try:
        return leggi_data(t, formato, minimo=date(1, 1, 1))
    except ValueError:
        pass
    try:
        primo = t.split("-")[0] if "-" in t else ""
        giorno = pd.to_datetime(t, dayfirst=not (len(primo) == 4))
        return None if pd.isna(giorno) else giorno.date()
    except (ValueError, TypeError, OverflowError):
        return None


def leggi_file(file_o_percorso, scelte: dict[str, str] | None = None) -> LetturaFile:
    """Legge un CSV (o Excel) di operazioni: colonne riconosciute anche in inglese, numeri con virgola o punto.

    Quantità e prezzi come «1.250» (mille o uno virgola 25?) finiscono in `domande`; `scelte` dà la risposta per
    colonna: «decimale» o «migliaia». Senza risposta si leggono col separatore come decimale e si avvisa."""
    scelte = scelte or {}
    if hasattr(file_o_percorso, "seek"):
        try:
            file_o_percorso.seek(0)
        except (OSError, ValueError):
            pass
    nome = str(getattr(file_o_percorso, "name", file_o_percorso)).lower()
    if isinstance(file_o_percorso, (bytes, bytearray)):
        vuoto = not bytes(file_o_percorso).strip()
    else:
        try:
            vuoto = isinstance(file_o_percorso, (str, Path)) and Path(file_o_percorso).stat().st_size == 0
        except OSError:
            vuoto = False
    if vuoto:
        raise ErroreOperazione("Il file è vuoto.")
    try:
        if nome.endswith((".xlsx", ".xlsm", ".xls")):
            df = pd.read_excel(file_o_percorso, dtype=object)   # i numeri di Excel restano numeri
            df = df.astype(object).where(df.notna(), None)
        else:
            if isinstance(file_o_percorso, (bytes, bytearray)):
                dati = bytes(file_o_percorso)
            elif hasattr(file_o_percorso, "read"):
                dati = file_o_percorso.read()
                dati = dati.encode("utf-8") if isinstance(dati, str) else dati
            else:
                dati = Path(file_o_percorso).read_bytes()
            try:
                testo = dati.decode("utf-8-sig")
            except UnicodeDecodeError:
                testo = dati.decode("cp1252", errors="strict")   # CSV salvato da Excel italiano su Windows
            df = pd.read_csv(io.StringIO(testo), sep=None, engine="python", dtype=str)
    except ImportError as e:
        raise ErroreOperazione("Il vecchio formato Excel .xls non è supportato: aprilo in Excel e salvalo come .xlsx "
                               "o come CSV.") from e
    except UnicodeDecodeError as e:
        raise ErroreOperazione("Il file non è un testo leggibile: se l'hai salvato da Excel, scegli «CSV UTF-8» "
                               "oppure salvalo come .xlsx.") from e
    except Exception as e:  # noqa: BLE001 - qualunque problema di lettura va spiegato
        if nome.endswith(".xls"):
            raise ErroreOperazione("Il vecchio formato Excel .xls non è supportato: aprilo in Excel e salvalo come "
                                   ".xlsx o come CSV.") from e
        raise ErroreOperazione(per_utente(e)) from e
    if len(df) == 0:
        raise ErroreOperazione("Il file è vuoto.")
    rinomina, usate = {}, set()
    for c in df.columns:
        dest = _ALIAS.get(str(c).strip().lower().replace("_", " "))
        if dest and dest not in usate:
            rinomina[c] = dest
            usate.add(dest)
    df = df.rename(columns=rinomina)
    mancanti = [n for n, c in (("data", "data"), ("simbolo", "ticker")) if c not in df.columns]
    if mancanti:
        raise ErroreOperazione("Nel file mancano le colonne: " + ", ".join(mancanti) +
                               ". Usa il modello per vedere i nomi delle colonne.")
    numeriche = [c for c in ("quantita", "prezzo", "importo", "costi", "tasse") if c in df.columns]
    stili = {c: stile_colonna(df[c].dropna().tolist()) for c in numeriche}
    avvisi = []
    nomi_colonne = {"quantita": "quantità", "prezzo": "prezzo", "importo": "importo", "costi": "costi",
                    "tasse": "tasse"}
    domande = []
    for c, stile in stili.items():
        if stile == "incerto" and c in ("importo", "costi", "tasse"):
            stili[c] = "incerto_migliaia"   # importi in euro: «1.500» è millecinquecento, come in tutta l'app
        elif stile in ("incerto", "incerto_virgola"):
            sep = "." if stile == "incerto" else ","
            esempio = next((str(v).strip() for v in df[c].dropna() if sep in str(v)), "")
            intero, parte = (esempio.lstrip("-").split(sep) + [""])[:2]
            decimale = float(f"{intero}.{parte}") if intero.isdigit() and parte.isdigit() else None
            migliaia = float(f"{intero}{parte}") if intero.isdigit() and parte.isdigit() else None
            scelta = scelte.get(c)
            if scelta == "migliaia":
                stili[c] = "incerto_migliaia" if stile == "incerto" else "inglese"
                avvisi.append(f"Colonna {nomi_colonne[c]}: «{esempio}» letto come {_testo_numero(migliaia)}, come hai scelto.")
            elif scelta == "decimale":
                avvisi.append(f"Colonna {nomi_colonne[c]}: «{esempio}» letto come {_testo_numero(decimale)}, come hai scelto.")
            else:
                domande.append({"colonna": c, "nome": nomi_colonne[c], "esempio": esempio,
                                "decimale": decimale, "migliaia": migliaia})
                avvisi.append(f"Colonna {nomi_colonne[c]}: numeri come «{esempio}» possono voler dire migliaia o "
                              f"decimali. Li ho letti come {_testo_numero(decimale)}: se non è così, correggi il file e "
                              "riprova.")
        elif stile == "misto":
            avvisi.append(f"Colonna {nomi_colonne[c]}: numeri scritti in modi diversi (con la virgola e con il "
                          "punto): li ho letti uno per uno. Controlla l'anteprima.")
    formato_date, date_incerte = deduci_formato(df["data"].dropna().tolist())
    if formato_date == "%m/%d/%Y":
        avvisi.append("Le date sono scritte all'americana (mese/giorno/anno): le ho lette così.")
    elif formato_date == "%Y/%m/%d":
        avvisi.append("Le date sono scritte anno/mese/giorno: le ho lette così.")
    elif date_incerte:
        avvisi.append("Ho letto le date come giorno/mese/anno (all'italiana).")
    righe, errori = [], []
    for i, r in enumerate(df.to_dict("records"), start=2):
        if not any(str(v).strip() for v in r.values() if v is not None and not (isinstance(v, float) and math.isnan(v))):
            continue
        r = {k: (str(v) if isinstance(v, (int, float)) and k not in numeriche and k != "data" and v == v else v)
             for k, v in r.items()}
        valori = {c: (leggi_in_colonna(r.get(c), stili[c]) if r.get(c) not in (None, "") else None)
                  for c in numeriche}
        non_validi = [nomi_colonne[c] for c, v in valori.items()
                      if v is not None and isinstance(v, float) and math.isnan(v)
                      and str(r.get(c)).strip().lower() not in VUOTI]
        if non_validi:
            errori.append(f"Riga {i}: " + "; ".join(f"{nome} «{r.get(c)}» non è un numero"
                                                     for c, nome in nomi_colonne.items() if nome in non_validi) + ".")
            continue
        valori = {c: (None if v is None or (isinstance(v, float) and math.isnan(v)) else v) for c, v in valori.items()}
        tipo_testo = str(r.get("tipo") or "").strip().lower()
        tipo = _TIPI_TESTO.get(tipo_testo)
        q = valori.get("quantita")
        if tipo is None and not tipo_testo:
            tipo = "vendita" if q is not None and q < 0 else "acquisto"
        if tipo is None:
            errori.append(f"Riga {i}: tipo «{r.get('tipo')}» non riconosciuto (usa acquisto, vendita o dividendo).")
            continue
        if q is not None:
            q = abs(q)
        prezzo = valori.get("prezzo")
        importo = valori.get("importo")
        if tipo != "dividendo" and prezzo is None and importo and q:
            prezzo = abs(importo) / q
        op = {"data": _data(r.get("data"), formato_date), "ticker": r.get("ticker"), "tipo": tipo, "quantita": q,
              "prezzo": abs(prezzo) if prezzo is not None else None,
              "importo": abs(importo) if importo is not None else None,
              "costi": abs(valori.get("costi") or 0) + abs(valori.get("tasse") or 0),
              "valuta": r.get("valuta") or "EUR", "conto": r.get("conto") or "", "nota": r.get("nota") or "",
              "nome": str(r.get("nome") or "").strip()}
        testo_data = str(r.get("data") if r.get("data") is not None else "").strip()
        if op["data"] is None:
            errori.append(f"Riga {i}: manca la data." if testo_data.lower() in VUOTI else
                          f"Riga {i}: la data «{testo_data}» non è valida.")
            continue
        try:
            righe.append({**op, **normalizza(op)})
        except ErroreOperazione as e:
            testo = str(e)
            errori.append(f"Riga {i}: {testo[:1].lower() + testo[1:]}")
    conteggio = Counter(_impronta(r) for r in righe)
    uguali = sum(n - 1 for n in conteggio.values() if n > 1)
    if uguali:
        avvisi.append(("1 riga è uguale a un'altra" if uguali == 1 else f"{uguali} righe sono uguali ad altre") +
                      " (stesso giorno, titolo, quantità e prezzo): le importo tutte, come ordini separati "
                      "(per esempio due rate del piano di accumulo).")
    return LetturaFile(righe, errori, sorted(usate), avvisi, domande)


def _testo_numero(x) -> str:
    """1250.0 → «1.250», 1.25 → «1,25» (per spiegare come è stato letto un numero)."""
    if x is None:
        return "—"
    testo = f"{x:,.6f}".rstrip("0").rstrip(".")
    return testo.replace(",", "§").replace(".", ",").replace("§", ".")


def _impronta(op: dict) -> tuple:
    def n(x):
        return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(float(x), 6)
    return (str(op["data"]), op["ticker"], op["tipo"], n(op.get("quantita")), n(op.get("prezzo")), n(op.get("importo")))


def importa(righe: list[dict], percorso=None) -> dict:
    """Salva le righe lette dal file saltando quelle già presenti; tutto o niente se i conti non tornano."""
    # confronto per numero di copie: due ordini identici nello stesso giorno (piano di accumulo) restano due,
    # mentre reimportare lo stesso file non duplica nulla
    esistenti = Counter(_impronta(r) for r in elenco(percorso).to_dict("records"))
    eliminate = Counter(_impronta(r) for r in _eliminate(percorso).to_dict("records"))
    nel_file: Counter = Counter()
    nuove, gia_eliminate = [], 0
    for r in righe:
        k = _impronta(r)
        nel_file[k] += 1
        if nel_file[k] <= esistenti[k]:
            continue
        if nel_file[k] <= esistenti[k] + eliminate[k]:   # l'avevi eliminata: non torna da sola
            gia_eliminate += 1
            continue
        nuove.append(r)
    with db.connessione(percorso) as c:
        for r in nuove:
            _scrivi(c, {**r, "uuid": None})
        _verifica_in_transazione(c)
    sincronizza(percorso)
    return {"aggiunte": len(nuove), "gia_presenti": len(righe) - len(nuove) - gia_eliminate,
            "eliminate": gia_eliminate}


def _eliminate(percorso=None) -> pd.DataFrame:
    with db.connessione(percorso) as c:
        df = pd.read_sql_query(f"SELECT {', '.join(COLONNE)} FROM operazioni WHERE eliminato IS NOT NULL", c)
    df["data"] = pd.to_datetime(df["data"]).dt.date
    for col in ("quantita", "prezzo", "importo", "costi"):
        df[col] = pd.to_numeric(df[col], errors="coerce").astype(float)
    return df


# ------------------------------------------------------------- dati dimostrativi

DEMO = (
    # simbolo, nome, tipo, partenza, crescita annua, volatilità annua, seme
    ("DEMO.MONDO", "ETF azionario mondo", "ETF", 80.0, 0.08, 0.15, 11),
    ("DEMO.EUROPA", "ETF azioni europee", "ETF", 30.0, 0.05, 0.16, 12),
    ("DEMO.TECH", "Azione tecnologica", "Azione", 120.0, 0.15, 0.32, 13),
    ("DEMO.BOND", "ETF obbligazioni governative", "ETF obbligazionario", 100.0, 0.015, 0.05, 14),
    ("DEMO.ORO", "ETC oro fisico", "ETC materie prime", 150.0, 0.06, 0.14, 15),
)
DEMO_TICKER = tuple(d[0] for d in DEMO)


def ha_demo(percorso=None) -> bool:
    with db.connessione(percorso) as c:
        return bool(c.execute("SELECT 1 FROM operazioni WHERE demo = 1 LIMIT 1").fetchone()
                    or c.execute("SELECT 1 FROM strumenti WHERE fonte = ? LIMIT 1", (FONTE_DEMO,)).fetchone()
                    or c.execute("SELECT 1 FROM conti WHERE demo = 1 LIMIT 1").fetchone())


def _prezzi_demo(partenza, crescita, vol, seme, giorni: pd.DatetimeIndex, calo_finale: float = 0.0) -> pd.DataFrame:
    rng = np.random.default_rng(seme)
    n = len(giorni)
    mu, s = crescita / 252, vol / math.sqrt(252)
    r = rng.normal(mu - s * s / 2, s, n)
    if calo_finale:
        r[-20:] += math.log(1 + calo_finale) / 20
    chiusura = partenza * np.exp(np.cumsum(r))
    apertura = np.r_[partenza, chiusura[:-1]] * np.exp(rng.normal(0, s / 3, n))
    alto = np.maximum(apertura, chiusura) * np.exp(np.abs(rng.normal(0, s / 2, n)))
    basso = np.minimum(apertura, chiusura) * np.exp(-np.abs(rng.normal(0, s / 2, n)))
    volume = rng.lognormal(11, 0.5, n).round()
    return pd.DataFrame({"apertura": apertura, "massimo": alto, "minimo": basso, "chiusura": chiusura,
                         "volume": volume}, index=giorni).round(4)


def crea_demo(percorso=None, oggi: date | None = None) -> dict:
    """Portafoglio dimostrativo (DEMO) di circa tre anni: piano di accumulo mensile, acquisti, una vendita
    e dividendi. Non tocca i dati veri; si toglie con elimina_demo()."""
    if ha_demo(percorso):
        raise ErroreOperazione("I dati dimostrativi ci sono già.")
    oggi = oggi or date.today()
    fine = pd.Timestamp(oggi) - pd.tseries.offsets.BDay(0 if pd.Timestamp(oggi).weekday() < 5 else 1)
    giorni = pd.bdate_range(end=fine, periods=3 * 252 + 40)
    tabelle = {}
    for t, nome, tipo, partenza, crescita, vol, seme in DEMO:
        tab = _prezzi_demo(partenza, crescita, vol, seme, giorni, calo_finale=-0.12 if t == "DEMO.TECH" else 0.0)
        tabelle[t] = tab
        db.salva_prezzi(t, tab, percorso, sostituisci=True, fonte=FONTE_DEMO)
        db.registra_strumento(t, nome=nome, valuta="EUR", fonte=FONTE_DEMO, tipo=tipo, aggiornato=db.adesso(),
                              percorso=percorso)
        db.segna_ohlc(t, True, percorso)

    def prezzo(t, giorno):
        s = tabelle[t]["chiusura"]
        return float(s.loc[:giorno].iloc[-1])

    inizio = giorni[40]
    ops: list[dict] = []
    # piano di accumulo: 150 € al mese sull'ETF mondo
    for mese in pd.date_range(inizio, giorni[-1], freq="MS"):
        d = giorni[giorni.searchsorted(mese)] if mese <= giorni[-1] else None
        if d is None:
            continue
        p = prezzo("DEMO.MONDO", d)
        ops.append({"data": d.date(), "ticker": "DEMO.MONDO", "tipo": "acquisto", "quantita": round(150 / p, 4),
                    "prezzo": p, "costi": 0.0, "conto": "Trade Republic", "nota": "Piano di accumulo"})
    d0 = giorni[45]
    ops += [
        {"data": d0.date(), "ticker": "DEMO.EUROPA", "tipo": "acquisto", "quantita": 100,
         "prezzo": prezzo("DEMO.EUROPA", d0), "costi": 1.0, "conto": "Trade Republic"},
        {"data": giorni[60].date(), "ticker": "DEMO.BOND", "tipo": "acquisto", "quantita": 20,
         "prezzo": prezzo("DEMO.BOND", giorni[60]), "costi": 1.0, "conto": "Trade Republic"},
        {"data": giorni[120].date(), "ticker": "DEMO.TECH", "tipo": "acquisto", "quantita": 15,
         "prezzo": prezzo("DEMO.TECH", giorni[120]), "costi": 1.0, "conto": "Trade Republic"},
        {"data": giorni[400].date(), "ticker": "DEMO.TECH", "tipo": "vendita", "quantita": 5,
         "prezzo": prezzo("DEMO.TECH", giorni[400]), "costi": 1.0, "conto": "Trade Republic",
         "nota": "Presa parte del guadagno"},
        {"data": giorni[300].date(), "ticker": "DEMO.ORO", "tipo": "acquisto", "quantita": 8,
         "prezzo": prezzo("DEMO.ORO", giorni[300]), "costi": 1.0, "conto": "Trade Republic"},
    ]
    for k in range(1, 12):  # dividendi trimestrali, tasse 26%
        d = giorni[45 + 63 * k] if 45 + 63 * k < len(giorni) else None
        if d is None:
            continue
        lordo = round(100 * prezzo("DEMO.EUROPA", d) * 0.007, 2)
        ops.append({"data": d.date(), "ticker": "DEMO.EUROPA", "tipo": "dividendo", "importo": lordo,
                    "costi": round(lordo * 0.26, 2), "conto": "Trade Republic", "nota": "Dividendo trimestrale"})
    righe = []
    nomi = {d[0]: d[1] for d in DEMO}
    for op in ops:
        op = {**op, "valuta": "EUR", "demo": True, "nome": nomi[op["ticker"]]}
        righe.append({**op, **normalizza(op)})
    with db.connessione(percorso) as c:
        for r in righe:
            _scrivi(c, r)
        _verifica_in_transazione(c)
        c.execute("UPDATE posizioni SET tipo = 'PAC' WHERE ticker = 'DEMO.MONDO'")
        c.execute("UPDATE posizioni SET stop_pct = 10 WHERE ticker = 'DEMO.TECH'")
    sincronizza(percorso)
    from . import bilancio  # conti, movimenti e abbonamenti dimostrativi
    b = bilancio.crea_demo(oggi, percorso)
    return {"operazioni": len(righe), "strumenti": len(DEMO), "movimenti": b["movimenti"], "conti": b["conti"]}


def elimina_demo(percorso=None) -> int:
    """Toglie operazioni, posizioni, strumenti e prezzi dimostrativi. I dati veri restano."""
    with db.connessione(percorso) as c:
        n = c.execute("DELETE FROM operazioni WHERE demo = 1").rowcount
        demo = [r[0] for r in c.execute("SELECT ticker FROM strumenti WHERE fonte = ?", (FONTE_DEMO,))]
        tutti = set(demo) | set(DEMO_TICKER)
        for t in tutti:
            if not c.execute("SELECT 1 FROM operazioni WHERE ticker = ? AND demo = 0", (t,)).fetchone():
                c.execute("DELETE FROM posizioni WHERE ticker = ?", (t,))
    for t in demo:
        db.elimina_strumento(t, percorso)
    sincronizza(percorso)
    from . import bilancio
    bilancio.elimina_demo(percorso)
    return n

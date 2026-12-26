"""Mercati in stile «lista»: titoli principali, preferiti e i più mossi del giorno e della settimana.

I principali sono un elenco fisso di azioni ed ETF molto diffusi (codici ISIN verificati). Per vederne
prezzo e variazione senza salvarli tra gli strumenti, l'app scarica solo le ultime settimane di chiusure
(una volta al giorno) e le tiene in «quotazioni_brevi». I preferiti sono titoli scelti dall'utente: se
sono anche strumenti salvati si usa il loro storico completo.

Nessuna classifica di «popolarità»: non esiste una fonte ufficiale e gratuita. «I più mossi» sono
calcolati sui prezzi, quindi verificabili.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

import pandas as pd

from . import aggiornamento, dati, db, intraday, orari_borse
from .fonti import simboli
from .fonti.http import ErroreFonte


@dataclass(frozen=True)
class Titolo:
    ticker: str
    nome: str
    tipo: str       # "Azione" o "ETF"
    area: str       # "Italia", "Europa", "USA", "Mondo"
    isin: str


PRINCIPALI: tuple[Titolo, ...] = (
    # Italia (Borsa Italiana)
    Titolo("ENI.MI", "Eni", "Azione", "Italia", "IT0003132476"),
    Titolo("ENEL.MI", "Enel", "Azione", "Italia", "IT0003128367"),
    Titolo("ISP.MI", "Intesa Sanpaolo", "Azione", "Italia", "IT0000072618"),
    Titolo("UCG.MI", "UniCredit", "Azione", "Italia", "IT0005239360"),
    Titolo("RACE.MI", "Ferrari", "Azione", "Italia", "NL0011585146"),
    Titolo("STLAM.MI", "Stellantis", "Azione", "Italia", "NL00150001Q9"),
    Titolo("G.MI", "Generali", "Azione", "Italia", "IT0000062072"),
    Titolo("LDO.MI", "Leonardo", "Azione", "Italia", "IT0003856405"),
    Titolo("PST.MI", "Poste Italiane", "Azione", "Italia", "IT0003796171"),
    Titolo("STMMI.MI", "STMicroelectronics", "Azione", "Italia", "NL0000226223"),
    # Europa
    Titolo("SAP.DE", "SAP", "Azione", "Europa", "DE0007164600"),
    Titolo("SIE.DE", "Siemens", "Azione", "Europa", "DE0007236101"),
    Titolo("ALV.DE", "Allianz", "Azione", "Europa", "DE0008404005"),
    Titolo("DTE.DE", "Deutsche Telekom", "Azione", "Europa", "DE0005557508"),
    Titolo("MBG.DE", "Mercedes-Benz", "Azione", "Europa", "DE0007100000"),
    Titolo("BMW.DE", "BMW", "Azione", "Europa", "DE0005190003"),
    Titolo("ADS.DE", "Adidas", "Azione", "Europa", "DE000A1EWWW0"),
    Titolo("AIR.DE", "Airbus", "Azione", "Europa", "NL0000235190"),
    Titolo("ASML.AS", "ASML", "Azione", "Europa", "NL0010273215"),
    Titolo("MC.PA", "LVMH", "Azione", "Europa", "FR0000121014"),
    Titolo("OR.PA", "L'Oréal", "Azione", "Europa", "FR0000120321"),
    Titolo("TTE.PA", "TotalEnergies", "Azione", "Europa", "FR0000120271"),
    # Stati Uniti
    Titolo("AAPL", "Apple", "Azione", "USA", "US0378331005"),
    Titolo("MSFT", "Microsoft", "Azione", "USA", "US5949181045"),
    Titolo("NVDA", "Nvidia", "Azione", "USA", "US67066G1040"),
    Titolo("AMZN", "Amazon", "Azione", "USA", "US0231351067"),
    Titolo("GOOGL", "Alphabet (Google)", "Azione", "USA", "US02079K3059"),
    Titolo("META", "Meta Platforms", "Azione", "USA", "US30303M1027"),
    Titolo("TSLA", "Tesla", "Azione", "USA", "US88160R1014"),
    Titolo("AVGO", "Broadcom", "Azione", "USA", "US11135F1012"),
    Titolo("JPM", "JPMorgan Chase", "Azione", "USA", "US46625H1005"),
    Titolo("V", "Visa", "Azione", "USA", "US92826C8394"),
    Titolo("LLY", "Eli Lilly", "Azione", "USA", "US5324571083"),
    Titolo("NFLX", "Netflix", "Azione", "USA", "US64110L1061"),
    Titolo("KO", "Coca-Cola", "Azione", "USA", "US1912161007"),
    Titolo("XOM", "Exxon Mobil", "Azione", "USA", "US30231G1022"),
    # ETF (Xetra)
    Titolo("VWCE.DE", "Vanguard FTSE All-World (acc.)", "ETF", "Mondo", "IE00BK5BQT80"),
    Titolo("EUNL.DE", "iShares Core MSCI World (acc.)", "ETF", "Mondo", "IE00B4L5Y983"),
    Titolo("SXR8.DE", "iShares Core S&P 500 (acc.)", "ETF", "USA", "IE00B5BMR087"),
    Titolo("SXRV.DE", "iShares Nasdaq 100 (acc.)", "ETF", "USA", "IE00B53SZB19"),
    Titolo("IS3N.DE", "iShares Core MSCI Emerging Markets IMI (acc.)", "ETF", "Mondo", "IE00BKM4GZ66"),
    Titolo("EUNH.DE", "iShares Core Euro Government Bond (dist.)", "ETF", "Europa", "IE00B4WXJJ64"),
    Titolo("4GLD.DE", "Xetra-Gold (oro fisico)", "ETF", "Mondo", "DE000A0S9GB0"),
)

AREE = ("Italia", "Europa", "USA", "Mondo")
GIORNI_BREVI = 21                       # bastano per la variazione di oggi e della settimana
IMPOSTAZIONE_ULTIMO = "mercato_ultimo_aggiornamento"
IMPOSTAZIONE_TENTATIVO = "mercato_ultimo_tentativo"   # quando l'app ha provato l'ultima volta (UTC, ISO)
IMPOSTAZIONE_TENTATIVI = "mercato_tentativi"         # JSON {ticker: [seduta attesa, tentativi]}
IMPOSTAZIONE_ESITO = "mercato_ultimo_esito"          # JSON con riusciti, errori, senza fonte
ATTESA_TENTATIVI = timedelta(hours=1)               # un controllo all'ora al massimo
TENTATIVI_PER_SEDUTA = 6                            # poi si aspetta la seduta successiva
PREFISSO_QUOTA = "mercati:"                          # contatore separato delle richieste fatte da Mercati
QUOTA_MERCATI = 0.5                                  # a Mercati al massimo metà del limite giornaliero di una fonte


def _sotto_quota_mercati(fonte: str, percorso=None) -> bool:
    """Mercati non può consumare più di metà delle richieste giornaliere di una fonte con un limite (Yahoo 300):
    il resto resta per aggiornare i titoli del portafoglio."""
    limite = dati.FONTI.get(fonte, {}).get("limite")
    return limite is None or db.richieste_oggi(PREFISSO_QUOTA + fonte, percorso) < limite * QUOTA_MERCATI


def titolo(ticker: str) -> Titolo | None:
    return next((t for t in PRINCIPALI if t.ticker == ticker), None)


# ------------------------------------------------------------------ preferiti

def preferiti(percorso=None) -> list[dict]:
    with db.connessione(percorso) as c:
        righe = c.execute("SELECT codice, ticker, nome, tipo, aggiunto FROM preferiti ORDER BY aggiunto, nome")
        return [dict(zip(("codice", "ticker", "nome", "tipo", "aggiunto"), r)) for r in righe.fetchall()]


def _chiave(codice: str) -> str:
    return (codice or "").strip().upper()


def e_preferito(codice: str, percorso=None) -> bool:
    k = _chiave(codice)
    if not k:
        return False
    with db.connessione(percorso) as c:
        return c.execute("SELECT 1 FROM preferiti WHERE codice = ? OR UPPER(IFNULL(ticker,'')) = ?",
                         (k, k)).fetchone() is not None


def aggiungi_preferito(codice: str, nome: str = "", tipo: str = "", ticker: str | None = None,
                       percorso=None) -> bool:
    """Aggiunge ai preferiti un ISIN o un simbolo. Falso se c'era già."""
    k = _chiave(codice)
    if not k:
        raise ValueError("Codice vuoto.")
    if e_preferito(k, percorso) or (ticker and e_preferito(ticker, percorso)):
        return False
    if ticker is None and not simboli.isin_valido(k) and simboli.mercato(k) is not None:
        ticker = k                       # un simbolo di borsa è già il ticker
    t = titolo(ticker or "")
    with db.connessione(percorso) as c:
        c.execute("INSERT INTO preferiti (codice, ticker, nome, tipo, aggiunto) VALUES (?, ?, ?, ?, ?)",
                  (k, ticker, nome or (t.nome if t else ""), tipo or (t.tipo if t else ""), db.adesso()))
    return True


def rimuovi_preferito(codice: str, percorso=None) -> bool:
    k = _chiave(codice)
    with db.connessione(percorso) as c:
        n = c.execute("DELETE FROM preferiti WHERE codice = ? OR UPPER(IFNULL(ticker,'')) = ?", (k, k)).rowcount
    return n > 0


def cambia_preferito(codice: str, nome: str = "", tipo: str = "", ticker: str | None = None,
                     percorso=None) -> bool:
    """La stellina: aggiunge o toglie. Vero se ora è tra i preferiti."""
    if e_preferito(codice, percorso) or (ticker and e_preferito(ticker, percorso)):
        rimuovi_preferito(codice, percorso)
        if ticker:
            rimuovi_preferito(ticker, percorso)
        return False
    aggiungi_preferito(codice, nome, tipo, ticker, percorso)
    return True


def _miglior_quotazione(isin: str, percorso=None) -> dict | None:
    """Fra le borse dove è quotato, la prima che l'app sa aggiornare con le fonti attive."""
    quotazioni = aggiornamento.cerca(isin)
    for q in quotazioni:
        if dati.catena(q["simbolo"], percorso):
            return q
    return quotazioni[0] if quotazioni else None


def risolvi_preferiti(percorso=None) -> list[str]:
    """Trova il simbolo di borsa dei preferiti aggiunti con il solo ISIN. Restituisce i problemi."""
    problemi = []
    for p in preferiti(percorso):
        if p["ticker"]:
            continue
        try:
            q = _miglior_quotazione(p["codice"], percorso)
        except ErroreFonte as e:
            problemi.append(f"{p['nome'] or p['codice']}: {e}")
            continue
        if q:
            with db.connessione(percorso) as c:
                c.execute("UPDATE preferiti SET ticker = ?, nome = CASE WHEN nome = '' THEN ? ELSE nome END "
                          "WHERE codice = ?", (q["simbolo"], q.get("nome") or "", p["codice"]))
    return problemi


# ---------------------------------------------------------- quotazioni recenti

def salva_quotazioni(ticker: str, chiusure: pd.Series, fonte: str | None = None, percorso=None) -> int:
    s = pd.Series(chiusure).dropna()
    s = s[s > 0]
    with db.connessione(percorso) as c:
        c.executemany("INSERT OR REPLACE INTO quotazioni_brevi (ticker, data, chiusura, fonte) VALUES (?, ?, ?, ?)",
                      [(ticker, pd.Timestamp(d).date().isoformat(), float(v), fonte) for d, v in s.items()])
        limite = (date.today() - timedelta(days=90)).isoformat()
        c.execute("DELETE FROM quotazioni_brevi WHERE ticker = ? AND data < ?", (ticker, limite))
    return len(s)


def quotazioni(ticker: str, percorso=None) -> pd.Series:
    """Chiusure recenti: dallo storico salvato se lo strumento c'è, altrimenti dalle quotazioni brevi."""
    if db.strumento(ticker, percorso):
        ohlc = db.carica_ohlc(ticker, percorso)
        if len(ohlc):
            return ohlc["chiusura"].dropna().iloc[-60:]
    with db.connessione(percorso) as c:
        righe = c.execute("SELECT data, chiusura FROM quotazioni_brevi WHERE ticker = ? ORDER BY data",
                          (ticker,)).fetchall()
    if not righe:
        return pd.Series(dtype=float)
    return pd.Series([r[1] for r in righe], index=pd.DatetimeIndex([r[0] for r in righe]), dtype=float)


def scarica_quotazioni(ticker: str, oggi: date | None = None, percorso=None, includi_oggi: bool = False) -> dict:
    """Le ultime settimane di chiusure con la catena di fonti dello strumento (la prima che risponde).
    includi_oggi: la seduta di oggi è conclusa, quindi si tiene anche la sua chiusura."""
    oggi = oggi or date.today()
    tutte = dati.catena(ticker, percorso)
    if not tutte:
        return {"ticker": ticker, "stato": "nessuna fonte", "nuovi": 0}
    fonti = [f for f in tutte if dati.sotto_il_limite(f, percorso) and _sotto_quota_mercati(f, percorso)]
    if not fonti:
        return {"ticker": ticker, "stato": "errore", "nuovi": 0,
                "errore": "quota giornaliera della fonte riservata a Mercati esaurita: riprovo domani"}
    ultimo_errore = ""
    for f in fonti:
        db.conta_richiesta(PREFISSO_QUOTA + f, percorso)
        try:
            inizio = oggi - timedelta(days=GIORNI_BREVI + 10)
            df = (dati._scarica(f, ticker, inizio, oggi, percorso, includi_oggi=True) if includi_oggi
                  else dati._scarica(f, ticker, inizio, oggi, percorso))
        except (dati.ErroreDati, ErroreFonte) as e:
            ultimo_errore = str(e)
            continue
        if len(df):
            return {"ticker": ticker, "stato": "ok", "fonte": f,
                    "nuovi": salva_quotazioni(ticker, df["chiusura"], f, percorso)}
    return {"ticker": ticker, "stato": "errore", "errore": ultimo_errore, "nuovi": 0}


def da_seguire(percorso=None) -> list[str]:
    """Principali e preferiti con il simbolo, senza doppioni."""
    visti: dict[str, None] = {}
    for t in PRINCIPALI:
        visti[t.ticker] = None
    for p in preferiti(percorso):
        if p["ticker"]:
            visti[p["ticker"]] = None
    return list(visti)


def _adesso(adesso: datetime | None) -> datetime:
    if adesso is None:
        return datetime.now(timezone.utc)
    return adesso if adesso.tzinfo else adesso.replace(tzinfo=timezone.utc)


def _json(chiave: str, percorso=None) -> dict:
    try:
        v = json.loads(str(db.leggi_impostazione(chiave, "", percorso) or "{}"))
        return v if isinstance(v, dict) else {}
    except ValueError:
        return {}


def seduta_attesa(ticker: str, adesso: datetime | None = None) -> date | None:
    """Ultima seduta conclusa della borsa del titolo (None se la borsa non è nell'elenco degli orari)."""
    s = orari_borse.sede_del_ticker(ticker)
    return orari_borse.ultima_seduta_conclusa(s[0], _adesso(adesso)) if s else None


def _ultima_chiusura(ticker: str, percorso=None) -> date | None:
    q = quotazioni(ticker, percorso)
    return q.index[-1].date() if len(q) else None


def _da_scaricare(percorso=None, adesso: datetime | None = None, forza: bool = False) -> list[tuple[str, date | None]]:
    """Titoli seguiti (con una fonte) a cui manca la chiusura dell'ultima seduta conclusa della loro borsa.
    I titoli già salvati con il loro storico si aggiornano con «Aggiorna dati»: qui solo se non hanno prezzi."""
    tentativi = _json(IMPOSTAZIONE_TENTATIVI, percorso)
    elenco = []
    for t in da_seguire(percorso):
        info = db.strumento(t, percorso)
        if info and len(db.carica_ohlc(t, percorso)):
            continue
        if not dati.catena(t, percorso):
            continue
        attesa = seduta_attesa(t, adesso)
        ultima = _ultima_chiusura(t, percorso)
        if ultima is not None and (attesa is None or ultima >= attesa):
            continue
        prova = tentativi.get(t)
        if attesa is not None and prova and prova[0] == attesa.isoformat() and prova[1] >= TENTATIVI_PER_SEDUTA:
            continue   # la fonte non ha ancora quella chiusura: si riprova alla seduta dopo (anche se forzato)
        elenco.append((t, attesa))
    return elenco


def serve_aggiornare(oggi: date | None = None, percorso=None, adesso: datetime | None = None,
                     forza: bool = False) -> bool:
    """Come Trade Republic: a borsa chiusa bastano le chiusure. Si scarica solo quando a un titolo manca la
    chiusura dell'ultima seduta conclusa della sua borsa, al massimo una volta all'ora (subito con forza)."""
    ora = _adesso(adesso)
    if not _da_scaricare(percorso, ora, forza):
        return False
    if forza:
        return True
    ultimo = str(db.leggi_impostazione(IMPOSTAZIONE_TENTATIVO, "", percorso) or "")
    try:
        quando = datetime.fromisoformat(ultimo)
        quando = quando if quando.tzinfo else quando.replace(tzinfo=timezone.utc)
    except ValueError:
        return True
    return ora - quando >= ATTESA_TENTATIVI


def aggiorna(percorso=None, avanzamento=None, annullato=None, oggi: date | None = None,
             adesso: datetime | None = None, forza: bool = False) -> dict:
    """Quotazioni recenti dei principali e dei preferiti a cui manca l'ultima chiusura (gli strumenti con il loro
    storico si aggiornano a parte)."""
    ora = _adesso(adesso)
    oggi = oggi or orari_borse.ora_italiana(ora).date()
    problemi = risolvi_preferiti(percorso)
    elenco = _da_scaricare(percorso, ora, forza)
    tentativi = _json(IMPOSTAZIONE_TENTATIVI, percorso)
    esiti = []
    for i, (t, attesa) in enumerate(elenco):
        if annullato and annullato():
            break
        if avanzamento:
            avanzamento(i, len(elenco), f"Quotazione di {t}")
        includi_oggi = attesa is not None and attesa >= oggi
        esiti.append(scarica_quotazioni(t, oggi, percorso, includi_oggi) if includi_oggi
                     else scarica_quotazioni(t, oggi, percorso))
        if attesa is not None:
            prima = tentativi.get(t)
            n = prima[1] + 1 if prima and prima[0] == attesa.isoformat() else 1
            tentativi[t] = [attesa.isoformat(), n]
    interrotto = bool(annullato and annullato())
    riusciti = sum(1 for e in esiti if e["stato"] == "ok")
    errori = [e for e in esiti if e["stato"] == "errore"]
    senza_fonte = sum(1 for e in esiti if e["stato"] == "nessuna fonte")
    db.scrivi_impostazione(IMPOSTAZIONE_TENTATIVO, ora.isoformat(), percorso)
    db.scrivi_impostazione(IMPOSTAZIONE_TENTATIVI, json.dumps(tentativi), percorso)
    if esiti:
        db.scrivi_impostazione(IMPOSTAZIONE_ESITO, json.dumps({
            "quando": db.adesso(), "riusciti": riusciti, "errori": len(errori), "senza_fonte": senza_fonte,
            "errore": (errori[0].get("errore") or "")[:200] if errori else ""}), percorso)
    if not interrotto and riusciti:
        db.scrivi_impostazione(IMPOSTAZIONE_ULTIMO, db.adesso(), percorso)
    return {"esiti": esiti, "riusciti": riusciti, "problemi": problemi, "interrotto": interrotto,
            "senza_fonte": senza_fonte}


def ultimo_esito(percorso=None) -> dict:
    return _json(IMPOSTAZIONE_ESITO, percorso)


def fonti_mancanti(percorso=None) -> dict[str, int]:
    """Borse dei titoli seguiti senza prezzi e senza una fonte attiva che li dia: {nome della borsa: quanti titoli}.
    (Chi ha già delle chiusure salvate le continua a mostrare, con la loro data.)"""
    mancano: dict[str, int] = {}
    for t in da_seguire(percorso):
        if dati.catena(t, percorso) or len(quotazioni(t, percorso)):
            continue
        s = orari_borse.sede_del_ticker(t)
        nome = s[1].nome if s else (simboli.borsa(t).nome if simboli.borsa(t) else "altre borse")
        mancano[nome] = mancano.get(nome, 0) + 1
    return mancano


def stato_borse(percorso=None, adesso: datetime | None = None) -> list:
    """Stato (aperta/chiusa, quando riapre) delle borse dei titoli seguiti."""
    suffissi = {s[0] for t in da_seguire(percorso) if (s := orari_borse.sede_del_ticker(t))}
    return orari_borse.riassunto(suffissi, adesso)


def ultimo_aggiornamento(percorso=None) -> str:
    return str(db.leggi_impostazione(IMPOSTAZIONE_ULTIMO, "", percorso) or "")


# -------------------------------------------------------------- quadro e classifiche

def _valuta_quotazione(ticker: str, info: dict, borsa, percorso=None) -> str:
    """La valuta dei prezzi: per i titoli del portafoglio la stessa del Portafoglio (AAPL comprato in euro resta
    in dollari), per gli altri quella salvata o della borsa."""
    from . import operazioni
    if info:
        return operazioni.valuta_titolo(ticker, percorso)
    with db.connessione(percorso) as c:
        ha_operazioni = c.execute("SELECT 1 FROM operazioni WHERE ticker = ? LIMIT 1", (ticker,)).fetchone()
    if ha_operazioni:
        return operazioni.valuta_titolo(ticker, percorso)
    return borsa.valuta if borsa else ""


UNITA_LONDRA = db.UNITA_LONDRA
unita_londra = db.unita_londra
imposta_unita_londra = db.imposta_unita_londra


def _fonte_brevi(ticker: str, percorso=None) -> str | None:
    with db.connessione(percorso) as c:
        r = c.execute("SELECT fonte FROM quotazioni_brevi WHERE ticker = ? ORDER BY data DESC LIMIT 1",
                      (ticker,)).fetchone()
    return r[0] if r else None


def _unita_di_londra(ticker: str, s: pd.Series, info: dict, lv: dict | None, percorso=None) -> tuple[str | None, bool]:
    """(valuta, da dividere per 100?) per un titolo di Londra, o (None, False) se non si sa. In ordine: la tua
    scelta; Yahoo (dice la valuta); il prezzo della seduta di Yahoo a confronto; la valuta salvata della fonte;
    le tue operazioni (il Portafoglio corregge da solo i pence)."""
    scelta = unita_londra(ticker, percorso)
    if scelta:   # i dati salvati sono già stati convertiti quando hai scelto (vedi db.imposta_unita_londra)
        return ("GBP" if scelta == "GBX" else scelta), False
    if lv and len(s) and lv.get("valuta"):
        rapporto = float(s.iloc[-1]) / lv["prezzo"]
        if 50 <= rapporto <= 200:
            return lv["valuta"], True
        if 0.5 <= rapporto <= 2:
            return lv["valuta"], False
    if info.get("valuta_fonte"):
        return info["valuta_fonte"], False
    if info.get("fonte") == "yahoo" or (not info and _fonte_brevi(ticker, percorso) == "yahoo"):
        return "GBP", False   # Yahoo converte già i pence in sterline
    with db.connessione(percorso) as c:
        if c.execute("SELECT 1 FROM operazioni WHERE ticker = ? AND eliminato IS NULL LIMIT 1", (ticker,)).fetchone():
            return None, False   # ci pensa il Portafoglio, che confronta con i prezzi delle tue operazioni
    return None, False


def riga(ticker: str, nome: str = "", tipo: str = "", percorso=None) -> dict:
    """Prezzo, data e variazioni (seduta precedente e 5 sedute) di un titolo; None dove manca il dato."""
    s = quotazioni(ticker, percorso)
    t = titolo(ticker)
    info = db.strumento(ticker, percorso) or {}
    lv = intraday.prezzo(ticker, percorso)
    londra = ticker.upper().endswith(".L")
    valuta_londra, dividi = _unita_di_londra(ticker, s, info, lv, percorso) if londra else (None, False)
    if dividi and len(s):
        s = s / 100   # chiusure in pence (fonti diverse da Yahoo): si mostrano in sterline
    borsa = simboli.separa(ticker)[1]
    r = {"ticker": ticker, "nome": nome or (t.nome if t else "") or info.get("nome") or ticker,
         "tipo": tipo or (t.tipo if t else "") or info.get("tipo") or "",
         "area": t.area if t else "", "valuta": _valuta_quotazione(ticker, info, borsa, percorso),
         "prezzo": None, "data": None, "oggi": None, "settimana": None, "etichetta": "", "motivo_vuoto": "",
         "londra": londra}
    if londra and valuta_londra:
        r["valuta"] = valuta_londra
    elif londra and len(s):
        with db.connessione(percorso) as c:
            ha_operazioni = c.execute("SELECT 1 FROM operazioni WHERE ticker = ? AND eliminato IS NULL LIMIT 1",
                                      (ticker,)).fetchone()
        if not ha_operazioni:
            # la fonte non dice se sono pence, sterline o dollari: meglio dirlo che indovinare
            r["valuta"] = ""
            r["valuta_da_confermare"] = True
    if len(s):
        r["prezzo"] = float(s.iloc[-1])
        r["data"] = s.index[-1].date()
        oggi_it = orari_borse.ora_italiana(datetime.now(timezone.utc)).date()
        r["etichetta"] = ("Chiusura di oggi" if r["data"] == oggi_it
                          else f"Chiusura del {r['data']:%d/%m}")
        if len(s) >= 2 and s.iloc[-2] > 0:
            r["oggi"] = float(s.iloc[-1] / s.iloc[-2] - 1)
        if len(s) >= 6 and s.iloc[-6] > 0:
            r["settimana"] = float(s.iloc[-1] / s.iloc[-6] - 1)
    if lv and (r["data"] is None or lv["seduta"] > r["data"]) \
            and not (lv["valuta"] and r["valuta"] and lv["valuta"] != db.normalizza_valuta(r["valuta"])):
        # seduta in corso: ultimo prezzo (ritardo ~15 min) rispetto alla chiusura precedente data da Yahoo
        # (l'ultima chiusura salvata potrebbe essere di qualche seduta fa); la settimana rispetto a 7 giorni prima
        chiusura = lv["precedente"] or (r["prezzo"] if r["prezzo"] and r["data"] and r["data"] < lv["seduta"]
                                        else None)
        prima = s[s.index <= pd.Timestamp(lv["seduta"] - timedelta(days=7))] if len(s) else s
        r.update({"prezzo": lv["prezzo"], "data": lv["seduta"], "live": True, "motivo_vuoto": "",
                  "etichetta": (f"Alle {lv['ora']:%H:%M} · {intraday.RITARDO}" if lv["di_oggi"]
                                else f"Ultimo prezzo del {lv['seduta']:%d/%m} (provvisorio)"),
                  "oggi": lv["prezzo"] / chiusura - 1 if chiusura else None,
                  "settimana": float(lv["prezzo"] / prima.iloc[-1] - 1) if len(prima) and prima.iloc[-1] > 0
                  else None})
    if r["prezzo"] is not None:
        return r
    if not dati.catena(ticker, percorso):
        r["motivo_vuoto"] = f"Nessuna fonte di prezzi per {borsa.nome if borsa else 'questa borsa'}"
    else:
        r["motivo_vuoto"] = "Prezzi non ancora scaricati"
    return r


def quadro_principali(percorso=None) -> list[dict]:
    return [riga(t.ticker, t.nome, t.tipo, percorso) for t in PRINCIPALI]


def quadro_preferiti(percorso=None) -> list[dict]:
    righe = []
    for p in preferiti(percorso):
        if p["ticker"]:
            r = riga(p["ticker"], p["nome"], p["tipo"], percorso)
        else:
            r = {"ticker": None, "nome": p["nome"] or p["codice"], "tipo": p["tipo"], "area": "", "valuta": "",
                 "prezzo": None, "data": None, "oggi": None, "settimana": None, "etichetta": "",
                 "motivo_vuoto": "Simbolo di borsa non trovato: cercalo in «Cerca»"}
        r["codice"] = p["codice"]
        righe.append(r)
    return righe


def piu_mossi(righe: list[dict], periodo: str = "oggi", quanti: int = 5) -> tuple[list[dict], list[dict]]:
    """(migliori, peggiori) per variazione «oggi» o «settimana», solo fra chi ha il dato."""
    validi = [r for r in righe if r.get(periodo) is not None]
    ordinati = sorted(validi, key=lambda r: r[periodo], reverse=True)
    migliori = [r for r in ordinati if r[periodo] > 0][:quanti]
    peggiori = [r for r in reversed(ordinati) if r[periodo] < 0][:quanti]
    return migliori, peggiori


def prepara_preferiti(percorso=None, oggi: date | None = None) -> dict:
    """Dopo aver aggiunto dei preferiti: simboli mancanti e prezzi recenti di chi non li ha ancora."""
    problemi = risolvi_preferiti(percorso)
    esiti = []
    for p in preferiti(percorso):
        t = p["ticker"]
        if t and not db.strumento(t, percorso) and not len(quotazioni(t, percorso)):
            esiti.append(scarica_quotazioni(t, oggi, percorso))
    return {"esiti": esiti, "problemi": problemi}

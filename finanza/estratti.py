"""Lettura degli estratti conto (tappa 9): Trade Republic, Revolut, PayPal e Poste.

Ogni banca ha il suo «lettore», che trasforma il file in un elenco di righe uguali per tutti
(`Riga`) dentro una `Lettura`. Il resto dell'app (classificazione, anteprima, importazione)
lavora solo su `Lettura`, senza sapere da dove arriva.

Formati letti
- Trade Republic: CSV «Esportazione transazioni» (da aprile 2026) e PDF dell'estratto conto;
- Revolut: CSV dell'estratto conto (intestazioni in inglese o in italiano);
- PayPal: CSV del report delle attività (intestazioni in inglese o in italiano);
- Poste: PDF del rendiconto Postepay ed Excel/CSV della lista movimenti.

Controlli
Quando il file riporta i saldi (riepilogo iniziale/finale o saldo riga per riga), la somma
delle righe deve tornare al centesimo: se non torna la lettura segnala l'errore e l'app non
importa nulla.

Fonti online (per il futuro)
Un servizio di collegamento alle banche (PSD2, ad esempio Enable Banking) potrà essere
aggiunto come un'altra `Sorgente`: basterà che il suo metodo `leggi()` restituisca una
`Lettura` con le stesse `Riga`. Classificazione, doppioni, trasferimenti e anteprima
restano identici. Oggi nessuna sorgente online è attiva: l'app non si collega a nessuna banca.
"""

from __future__ import annotations

import csv
import hashlib
import io
import logging
import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Protocol

import pandas as pd

from .fonti.simboli import isin_valido
from .messaggi import per_utente
from .numeri import DATA_MINIMA

log = logging.getLogger(__name__)

BANCHE = {"trade_republic": "Trade Republic", "revolut": "Revolut", "paypal": "PayPal", "poste": "Poste Italiane"}

MESI = {
    # italiano
    "gen": 1, "feb": 2, "mar": 3, "apr": 4, "mag": 5, "giu": 6, "lug": 7, "ago": 8, "set": 9, "ott": 10,
    "nov": 11, "dic": 12,
    # inglese e tedesco (estratti generati con l'app in un'altra lingua)
    "jan": 1, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10, "dec": 12,
    "mär": 3, "mai": 5, "okt": 10, "dez": 12,
}


class ErroreEstratto(ValueError):
    """Il file non si può leggere o i conti non tornano: il messaggio spiega cosa fare."""

    previsto = True   # errore spiegato all'utente: nel registro basta il messaggio


# ================================================================== righe e letture

@dataclass
class Riga:
    giorno: date
    importo: int                      # centesimi con segno: negativo = uscita
    descrizione: str
    controparte: str = ""
    tipo: str = ""                    # tipo dell'operazione come lo scrive la banca
    id_esterno: str = ""              # codice dell'operazione, se il file lo riporta
    valuta: str = "EUR"
    saldo: int | None = None          # saldo dopo la riga, se il file lo riporta
    mcc: str = ""                     # codice categoria dell'esercente (carte)
    verso: str = ""                   # "contanti", "paypal", "banca": possibile trasferimento tra conti propri
    investimento: bool = False        # acquisto/vendita di titoli o cripto
    impronta: str = ""
    isin: str = ""                    # titolo comprato o venduto, se il file lo riporta
    titolo: str = ""

    @property
    def nome(self) -> str:
        """Esercente o controparte: quello che si ricorda quando correggi la categoria."""
        return self.controparte or self.descrizione

    @property
    def testo(self) -> str:
        """Testo su cui lavora la classificazione."""
        return f"{self.controparte} {self.descrizione}".strip()


@dataclass
class Lettura:
    banca: str
    formato: str                      # "CSV", "PDF", "Excel"
    righe: list[Riga]
    saldo_iniziale: int | None = None
    saldo_finale: int | None = None
    controllo: str = ""               # descrizione del controllo eseguito (vuoto se il file non ha saldi)
    avvisi: list[str] = field(default_factory=list)
    scartate: int = 0                 # righe lette ma non importabili (in sospeso, altre valute…)
    file: str = ""
    da_controllare: bool = False      # i saldi del file non tornano: nessuna riga va spuntata da sola

    @property
    def nome_banca(self) -> str:
        return BANCHE.get(self.banca, self.banca)

    @property
    def dal(self) -> date | None:
        return min((r.giorno for r in self.righe), default=None)

    @property
    def al(self) -> date | None:
        return max((r.giorno for r in self.righe), default=None)

    @property
    def entrate(self) -> int:
        return sum(r.importo for r in self.righe if r.importo > 0)

    @property
    def uscite(self) -> int:
        return -sum(r.importo for r in self.righe if r.importo < 0)


class Sorgente(Protocol):
    """Qualunque cosa sappia produrre una Lettura: un file oggi, un servizio online domani."""

    def leggi(self) -> Lettura: ...


# ======================================================================= utilità

def normalizza(testo: str) -> str:
    """Maiuscolo, senza accenti e spazi doppi: per confronti e regole."""
    t = unicodedata.normalize("NFKD", str(testo or "")).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", t.upper()).strip()


def centesimi(testo, decimale: str | None = None) -> int | None:
    """«1.234,56 €», «-10,00», «1,234.56», «-12.5» → centesimi. None se vuoto.

    `decimale` forza il separatore dei decimali quando il formato del file è noto."""
    if testo is None:
        return None
    if isinstance(testo, (int, float)) and not isinstance(testo, bool):   # celle numeriche di Excel
        if pd.isna(testo):
            return None
        if not math.isfinite(float(testo)):
            raise ErroreEstratto(f"Importo non leggibile: «{testo}».")
        return int((Decimal(str(testo)) * 100).quantize(Decimal(1), rounding="ROUND_HALF_UP"))
    t = str(testo).replace(" ", " ").replace("€", "").replace("EUR", "").strip()
    t = t.replace(" ", "").replace("'", "")
    if not t or t in {"-", "+"}:
        return None
    negativo = t.startswith("-") or t.endswith("-") or (t.startswith("(") and t.endswith(")"))
    t = t.strip("+-()")
    if decimale is None:
        if "," in t and "." in t:
            decimale = "," if t.rfind(",") > t.rfind(".") else "."
        elif "," in t:
            decimale = ","
        else:
            decimale = "."
    migliaia = "." if decimale == "," else ","
    t = t.replace(migliaia, "").replace(decimale, ".")
    try:
        v = Decimal(t)
        if not v.is_finite():
            raise InvalidOperation
    except InvalidOperation:
        raise ErroreEstratto(f"Importo non leggibile: «{testo}».") from None
    c = int((v * 100).quantize(Decimal(1), rounding="ROUND_HALF_UP"))
    return -c if negativo else c


def _data(testo, giorno_prima: bool = True) -> date:
    giorno = _data_grezza(testo)
    if giorno < DATA_MINIMA or giorno.year > date.today().year + 1:
        raise ErroreEstratto(f"Data non valida: «{testo}» (controlla l'anno).")
    return giorno


def _data_grezza(testo) -> date:
    if isinstance(testo, datetime):   # celle data di Excel
        return testo.date()
    if isinstance(testo, date):
        return testo
    t = str(testo).strip()
    if not t or t.lower() in ("nan", "nat", "none"):
        raise ErroreEstratto("Manca la data in una riga del file.")
    for formato in ("%Y-%m-%d", "%d/%m/%Y", "%d.%m.%Y", "%d-%m-%Y", "%d/%m/%y", "%Y/%m/%d"):
        try:
            return datetime.strptime(t[:10] if formato.startswith("%Y") else t.split()[0], formato).date()
        except (ValueError, IndexError):
            continue
    m = re.match(r"(\d{1,2})\s+([A-Za-zÄäÖöÜü]{3})[a-z]*\.?\s+(\d{4})", t)
    if m and m.group(2).lower() in MESI:
        return date(int(m.group(3)), MESI[m.group(2).lower()], int(m.group(1)))
    try:
        ts = pd.Timestamp(t)
    except (ValueError, TypeError, OverflowError):
        ts = pd.NaT
    if pd.isna(ts):
        raise ErroreEstratto(f"Data non leggibile: «{testo}».")
    return ts.date()


def _testo_file(percorso: Path) -> str:
    dati = percorso.read_bytes()
    for codifica in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return dati.decode(codifica)
        except UnicodeDecodeError:
            continue
    return dati.decode("latin-1", errors="replace")


def _tabella_csv(testo: str) -> pd.DataFrame:
    prima = testo.splitlines()[0] if testo else ""
    separatore = max((",", ";", "\t"), key=prima.count)
    df = pd.read_csv(io.StringIO(testo), sep=separatore, dtype=str, keep_default_na=False, quoting=csv.QUOTE_MINIMAL)
    df.columns = [str(c).strip().strip('"').strip() for c in df.columns]
    return df


def _colonne(df: pd.DataFrame, alias: dict[str, tuple[str, ...]]) -> dict[str, str]:
    """Nome interno → nome della colonna nel file, cercando le forme note (maiuscole/minuscole ignorate)."""
    presenti = {normalizza(c): c for c in df.columns}
    esito = {}
    for interno, forme in alias.items():
        for f in forme:
            if normalizza(f) in presenti:
                esito[interno] = presenti[normalizza(f)]
                break
    return esito


def assegna_impronte(banca: str, righe: list[Riga]) -> None:
    """Codice stabile di ogni riga per riconoscere i doppioni se lo stesso periodo si importa due volte.

    Con il codice dell'operazione basta quello; senza, si usano data, importo e descrizione più un
    contatore per le righe identiche nello stesso giorno (due caffè uguali restano due)."""
    visti: Counter = Counter()
    for r in righe:
        if r.id_esterno:
            base = f"{banca}|id|{r.id_esterno}"
        else:
            chiave = (r.giorno.isoformat(), r.importo, normalizza(r.descrizione)[:80])
            visti[chiave] += 1
            base = f"{banca}|{'|'.join(map(str, chiave))}|{visti[chiave]}"
        r.impronta = hashlib.sha1(base.encode()).hexdigest()[:20]


def _controlla_saldi_progressivi(righe: list[Riga], lettura: Lettura) -> None:
    """Con il saldo riga per riga: ogni saldo = saldo precedente + importo."""
    con_saldo = [r for r in righe if r.saldo is not None]
    if len(con_saldo) < len(righe) or not righe:
        return
    precedente = righe[0].saldo - righe[0].importo
    lettura.saldo_iniziale = precedente
    for r in righe:
        if precedente + r.importo != r.saldo:
            raise ErroreEstratto(
                f"I conti non tornano alla riga del {r.giorno:%d/%m/%Y} «{r.descrizione[:40]}»: saldo atteso "
                f"{_eu(precedente + r.importo)}, nel file {_eu(r.saldo)}. Il file potrebbe essere incompleto o "
                "modificato: scaricalo di nuovo dalla banca.")
        precedente = r.saldo
    lettura.saldo_finale = precedente
    lettura.controllo = f"Saldi riga per riga verificati: da {_eu(lettura.saldo_iniziale)} a {_eu(lettura.saldo_finale)}."


def _controllo_morbido(lettura: Lettura, *ordini: list[Riga]) -> None:
    """Saldo riga per riga nei CSV (Revolut, PayPal): prova gli ordini possibili delle righe; se nessuno torna
    non blocca l'importazione ma lo segnala, perché l'ordine delle righe nello stesso istante non è garantito."""
    errore = None
    for righe in ordini:
        try:
            _controlla_saldi_progressivi(righe, lettura)
            return
        except ErroreEstratto as e:
            errore = errore or e
    lettura.saldo_iniziale = lettura.saldo_finale = None
    lettura.avvisi.append(f"Saldi non verificati: {errore} Controlla il saldo dopo l'importazione.")


def _controlla_totali(lettura: Lettura) -> None:
    """Con saldo iniziale e finale nel file: iniziale + somma delle righe = finale."""
    if lettura.saldo_iniziale is None or lettura.saldo_finale is None:
        return
    atteso = lettura.saldo_iniziale + sum(r.importo for r in lettura.righe)
    if atteso != lettura.saldo_finale:
        raise ErroreEstratto(
            f"I conti non tornano: saldo iniziale {_eu(lettura.saldo_iniziale)} più i movimenti letti fa "
            f"{_eu(atteso)}, ma il file indica un saldo finale di {_eu(lettura.saldo_finale)} "
            f"(differenza {_eu(lettura.saldo_finale - atteso)}). Qualche riga non è stata letta bene: "
            "nessun movimento è stato importato.")
    lettura.controllo = (f"Totali verificati: {_eu(lettura.saldo_iniziale)} iniziali + movimenti = "
                         f"{_eu(lettura.saldo_finale)} finali.")


def _eu(c: int | None) -> str:
    if c is None:
        return "—"
    s = f"{abs(c) / 100:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{'-' if c < 0 else ''}{s} €"


# ========================================================================== Trade Republic

_ISIN = re.compile(r"\b([A-Z]{2}[A-Z0-9]{9}[0-9])\b")


def titoli_investiti(lettura: "Lettura") -> list[dict]:
    """ISIN e nome dei titoli comprati o venduti nell'estratto (righe di investimento), senza doppioni."""
    visti: dict[str, str] = {}
    for r in lettura.righe:
        if not r.investimento:
            continue
        isin, nome = r.isin, r.titolo
        if not isin:
            m = _ISIN.search(r.descrizione.upper())
            if not m or not isin_valido(m.group(1)):
                continue
            isin = m.group(1)
            dopo = r.descrizione[m.end():].strip(" ·,:-")
            nome = re.split(r",|\s{2,}|quantity|quantità|·", dopo, maxsplit=1, flags=re.IGNORECASE)[0].strip()
        if isin not in visti or (nome and not visti[isin]):
            visti[isin] = nome
    return [{"isin": k, "nome": v} for k, v in visti.items()]


_TR_COLONNE = {"datetime", "date", "account_type", "category", "type", "asset_class", "name", "symbol", "shares",
               "price", "amount", "fee", "tax", "currency", "description", "transaction_id"}


def _decimale_colonna(valori) -> tuple[str, bool]:
    """Separatore dei decimali di una colonna di importi scritti col punto dalla banca ma forse risalvati con
    Excel in italiano. Restituisce (separatore, dubbio): dubbio se nella colonna ci sono entrambi i modi."""
    testi = [str(v).strip() for v in valori if isinstance(v, str)]
    virgola = sum(bool(re.search(r",\d{1,2}$", t)) for t in testi)
    punto = sum(bool(re.search(r"\.\d{1,2}$", t)) for t in testi)
    if virgola and punto:
        return ("," if virgola > punto else "."), True
    return ("," if virgola else "."), False


def _tr_csv(df: pd.DataFrame, lettura: Lettura) -> None:
    righe = []
    decimale, dubbio = _decimale_colonna(df["amount"]) if "amount" in df else (".", False)
    if decimale == ",":
        lettura.avvisi.append("Il file ha i decimali con la virgola (forse è stato aperto e salvato con Excel): "
                              "l'ho letto così.")
    if dubbio:
        lettura.da_controllare = True
        lettura.avvisi.append("Nella colonna degli importi ci sono decimali sia col punto sia con la virgola: "
                              "nessuna riga è spuntata. Scarica di nuovo il file da Trade Republic senza aprirlo "
                              "con Excel, oppure controlla gli importi e spunta tu le righe giuste.")
    for r in df.to_dict("records"):
        importo = centesimi(r.get("amount"), decimale)
        if importo is None:            # azioni societarie senza movimento di denaro
            continue
        commissione = centesimi(r.get("fee"), decimale) or 0
        tassa = centesimi(r.get("tax"), decimale) or 0
        valuta = (r.get("currency") or "EUR").upper()
        if valuta != "EUR":
            lettura.scartate += 1
            continue
        categoria = (r.get("category") or "").upper()
        tipo = (r.get("type") or "").upper()
        nome = (r.get("counterparty_name") or "").strip()
        titolo = (r.get("name") or "").strip()
        descrizione = (r.get("description") or "").strip() or titolo or tipo.replace("_", " ").title()
        if titolo and titolo not in descrizione:
            descrizione = f"{descrizione} · {titolo}"
        riga = Riga(giorno=_data(r.get("date") or r.get("datetime")), importo=importo + commissione + tassa,
                    descrizione=descrizione, controparte=nome, tipo=f"{categoria}/{tipo}".strip("/"),
                    id_esterno=(r.get("transaction_id") or "").strip(), mcc=(r.get("mcc_code") or "").strip(),
                    investimento=categoria == "TRADING" or any(k in tipo for k in ("BUY", "SELL", "SAVINGS_PLAN")))
        if "ATM" in tipo or riga.mcc == "6011":
            riga.verso = "contanti"
        simbolo = (r.get("symbol") or "").strip().upper()
        if riga.investimento and isin_valido(simbolo):
            riga.isin, riga.titolo = simbolo, titolo
        righe.append(riga)
    righe.sort(key=lambda x: x.giorno)
    lettura.righe = righe
    lettura.avvisi.append("Il file di Trade Republic non riporta i saldi: dopo l'importazione confronta il saldo "
                          "con quello dell'app.")


def _parole_per_righe(pagina, tolleranza: float = 3.0) -> list[list[dict]]:
    parole = pagina.extract_words(keep_blank_chars=False, x_tolerance=1.5, y_tolerance=2)
    parole.sort(key=lambda w: (round(w["top"]), w["x0"]))
    righe: list[list[dict]] = []
    for w in parole:
        if righe and abs(righe[-1][0]["top"] - w["top"]) <= tolleranza:
            righe[-1].append(w)
        else:
            righe.append([w])
    for r in righe:
        r.sort(key=lambda w: w["x0"])
    return righe


def _testo(parole: list[dict]) -> str:
    return " ".join(w["text"] for w in parole)


def _apri_pdf(percorso: Path):
    try:
        import pdfplumber
    except ImportError as e:  # pragma: no cover - dipendenza dell'app
        raise ErroreEstratto("Manca il lettore di PDF: reinstalla l'app.") from e
    try:
        return pdfplumber.open(str(percorso))
    except Exception as e:  # noqa: BLE001
        log.info("PDF non leggibile: %s", e)
        raise ErroreEstratto(per_utente(e, "PDF")) from e


def _importi_in(parole: list[dict]) -> list[tuple[float, int]]:
    """Importi della riga con la posizione del loro bordo destro (gli importi sono allineati a destra)."""
    esito = []
    i = 0
    while i < len(parole):
        t = parole[i]["text"]
        if re.fullmatch(r"-?[\d.]+,\d{2}(€)?", t):
            x1 = parole[i]["x1"]
            if i + 1 < len(parole) and parole[i + 1]["text"] == "€":
                x1 = parole[i + 1]["x1"]
                i += 1
            esito.append((x1, centesimi(t, ",")))
        i += 1
    return esito


def _vicino(x: float, colonne: dict[str, float]) -> str:
    return min(colonne, key=lambda k: abs(colonne[k] - x))


def _tr_pdf(pdf, lettura: Lettura) -> None:
    righe: list[Riga] = []
    in_tabella = False
    colonne: dict[str, float] = {}
    lim_tipo = lim_descr = 0.0
    corrente: dict | None = None
    ultimo_top = 0.0

    def chiudi():
        nonlocal corrente
        if corrente and corrente["importi"]:
            entrata = sum(v for k, v in corrente["importi"] if k == "entrata")
            uscita = sum(v for k, v in corrente["importi"] if k == "uscita")
            saldo = next((v for k, v in corrente["importi"] if k == "saldo"), None)
            data_testo = " ".join(corrente["data"])
            descr = " ".join(corrente["descr"]).replace("null", "").strip()
            tipo = " ".join(corrente["tipo"])
            righe.append(Riga(giorno=_data(data_testo), importo=entrata - uscita, descrizione=descr, tipo=tipo,
                              saldo=saldo))
        corrente = None

    for pagina in pdf.pages:
        for parole in _parole_per_righe(pagina):
            testo = _testo(parole)
            maiuscolo = normalizza(testo)
            if "ESTRATTO CONTO RIASSUNTIVO" in maiuscolo:
                continue
            if lettura.saldo_iniziale is None and maiuscolo.startswith("CONTO CORRENTE"):
                importi = [v for _, v in _importi_in(parole)]
                if len(importi) >= 4:
                    lettura.saldo_iniziale, lettura.saldo_finale = importi[0], importi[-1]
                continue
            if maiuscolo.startswith("DATA") and "DESCRIZIONE" in maiuscolo and "SALDO" in maiuscolo:
                in_tabella = True
                pos = {w["text"].upper(): w for w in parole}
                lim_tipo = pos["TIPO"]["x0"] - 2 if "TIPO" in pos else 0
                lim_descr = pos["DESCRIZIONE"]["x0"] - 2
                destra = [w for w in parole if w["x0"] > pos["DESCRIZIONE"]["x1"]]
                # «IN ENTRATA» / «IN USCITA» possono stare su due righe: si usano le parole presenti
                nomi = [w for w in destra if w["text"].upper() in {"ENTRATA", "USCITA", "SALDO", "IN"}]
                colonne = {}
                for w in nomi:
                    t = w["text"].upper()
                    if t == "ENTRATA":
                        colonne["entrata"] = w["x1"]
                    elif t == "USCITA":
                        colonne["uscita"] = w["x1"]
                    elif t == "SALDO":
                        colonne["saldo"] = w["x1"]
                if len(colonne) < 3:     # intestazioni su due righe: completate dalla riga successiva
                    in_tabella = "intestazione"
                continue
            if in_tabella == "intestazione":
                for w in parole:
                    t = w["text"].upper()
                    if t in {"ENTRATA", "USCITA"}:
                        colonne[t.lower()] = w["x1"]
                if len(colonne) >= 3:
                    in_tabella = True
                continue
            if not in_tabella:
                continue
            if maiuscolo in {"PANORAMICA DEL SALDO", "SALDO TRIMESTRALE"} or maiuscolo.startswith(("PANORAMICA DEL",
                                                                                                    "NOTE SUL")):
                chiudi()
                in_tabella = False
                continue
            prima = parole[0]
            nuova = prima["x1"] < lim_tipo and re.fullmatch(r"\d{1,2}", prima["text"]) is not None
            if not nuova and corrente is None:
                continue
            if not nuova and parole[0]["top"] - ultimo_top > 30:
                continue                     # testo a piè di pagina, non fa parte della riga
            if nuova:
                chiudi()
                corrente = {"data": [], "tipo": [], "descr": [], "importi": []}
            ultimo_top = parole[0]["top"]
            importi = _importi_in(parole)
            x_importi = {x for x, _ in importi}
            for w in parole:
                if w["x1"] in x_importi or w["text"] == "€" or re.fullmatch(r"-?[\d.]+,\d{2}€?", w["text"]):
                    continue
                if w["x1"] <= lim_tipo:
                    corrente["data"].append(w["text"])
                elif w["x0"] < lim_descr:
                    corrente["tipo"].append(w["text"])
                else:
                    corrente["descr"].append(w["text"])
            for x, v in importi:
                corrente["importi"].append((_vicino(x, colonne), v))
        if in_tabella is True:
            chiudi()
    chiudi()
    lettura.righe = righe
    if not righe:
        raise ErroreEstratto("Nel PDF non ho trovato la tabella «Transazioni sul conto»: è un estratto conto di "
                             "Trade Republic?")
    riepilogo = (lettura.saldo_iniziale, lettura.saldo_finale)
    _controlla_saldi_progressivi(righe, lettura)
    if None not in riepilogo:
        progressivo = lettura.controllo
        lettura.saldo_iniziale, lettura.saldo_finale = riepilogo
        _controlla_totali(lettura)
        if progressivo:
            lettura.controllo = f"{lettura.controllo} {progressivo}"


# ================================================================================ Revolut

_REVOLUT = {
    "tipo": ("Type", "Tipo"), "prodotto": ("Product", "Prodotto"),
    "inizio": ("Started Date", "Data di inizio"), "fine": ("Completed Date", "Data di completamento"),
    "descrizione": ("Description", "Descrizione"), "importo": ("Amount", "Importo"),
    "commissione": ("Fee", "Costo", "Commissione"), "valuta": ("Currency", "Valuta"),
    "stato": ("State", "Stato"), "saldo": ("Balance", "Saldo"),
}
_REVOLUT_PRODOTTI = {"CURRENT", "ATTUALE", "CORRENTE", "CONTO CORRENTE", ""}
_REVOLUT_COMPLETATE = {"COMPLETED", "COMPLETATO", "COMPLETATA", "COMPLETATE"}


def _revolut_con(df: pd.DataFrame, lettura: Lettura, decimale: str) -> None:
    col = _colonne(df, _REVOLUT)
    valute = Counter((r.get(col["valuta"]) or "").upper() for r in df.to_dict("records"))
    valuta = "EUR" if "EUR" in valute else (valute.most_common(1)[0][0] if valute else "EUR")
    righe = []
    for r in df.to_dict("records"):
        stato = normalizza(r.get(col.get("stato", ""), "COMPLETED"))
        prodotto = normalizza(r.get(col.get("prodotto", ""), ""))
        if stato not in _REVOLUT_COMPLETATE or prodotto not in _REVOLUT_PRODOTTI or \
                (r.get(col["valuta"]) or "").upper() != valuta:
            lettura.scartate += 1
            continue
        importo = centesimi(r.get(col["importo"]), decimale) or 0
        commissione = centesimi(r.get(col.get("commissione", ""), ""), decimale) or 0
        tipo = normalizza(r.get(col.get("tipo", ""), ""))
        riga = Riga(giorno=_data(r.get(col["inizio"]) or r.get(col.get("fine", ""))),
                    importo=importo - commissione, descrizione=(r.get(col["descrizione"]) or "").strip(),
                    tipo=tipo, valuta=valuta, saldo=centesimi(r.get(col.get("saldo", ""), ""), decimale))
        descr = normalizza(riga.descrizione)
        if tipo == "ATM":
            riga.verso = "contanti"
        elif tipo in {"TOPUP", "RICARICA"}:
            riga.verso = "banca"
        elif any(k in descr for k in ("SAVINGS", "VAULT", "POCKET", "SALVADANAIO", "RISPARMI")):
            riga.verso = "banca"          # soldi spostati nel salvadanaio Revolut: non sono spese
        elif tipo in {"EXCHANGE", "CAMBIO"} or "INVEST" in tipo or "CRYPTO" in tipo:
            riga.investimento = "EXCHANGE" not in tipo and "CAMBIO" not in tipo
        righe.append(riga)
    # il saldo riga per riga va controllato nell'ordine di completamento
    righe_ordinate = righe
    lettura.righe = sorted(righe_ordinate, key=lambda x: x.giorno)
    if valuta != "EUR":
        lettura.avvisi.append(f"Il file è in {valuta}: importalo in un conto nella stessa valuta.")
    _controllo_morbido(lettura, righe_ordinate, sorted(righe_ordinate, key=lambda x: x.giorno))


def _verificata(lettura: Lettura) -> bool:
    """Saldi riga per riga controllati davvero (tutti presenti e tornano), non solo «nessun errore»."""
    return lettura.saldo_finale is not None and not any(a.startswith("Saldi non verificati") for a in lettura.avvisi)


def _revolut(df: pd.DataFrame, lettura: Lettura) -> None:
    """Revolut scrive i decimali col punto («-1.50»), ma un file aperto e risalvato con Excel in italiano li ha
    con la virgola («-1,5»). Il saldo riga per riga dice quale lettura è giusta: si prova col punto e con la
    virgola e si tiene quella in cui i saldi tornano. Se non torna nessuna, nessuna riga viene spuntata da sola."""
    letture = []
    for decimale in (".", ","):
        prova = Lettura(lettura.banca, lettura.formato, [], file=lettura.file)
        try:
            _revolut_con(df, prova, decimale)
        except ErroreEstratto:
            continue
        letture.append((decimale, prova))
    if not letture:
        _revolut_con(df, lettura, ".")       # fa comparire il messaggio di errore della lettura normale
        return
    buone = [x for x in letture if _verificata(x[1]) and any(r.saldo is not None for r in x[1].righe)]
    if buone:
        decimale, scelta = buone[0]
    else:
        col = _colonne(df, _REVOLUT)
        virgola = sum(bool(re.search(r",\d{1,2}$", str(v).strip())) for v in df[col["importo"]])
        punto = sum(bool(re.search(r"\.\d{1,2}$", str(v).strip())) for v in df[col["importo"]])
        preferito = "," if virgola > punto else "."
        decimale, scelta = next((x for x in letture if x[0] == preferito), letture[0])
        if virgola:
            # decimali con la virgola e saldi che non confermano la lettura: gli importi potrebbero essere ×10 o ×100.
            # (Col solo punto, il formato di Revolut, gli importi sono sicuri: un saldo che non torna dipende di
            # solito dall'ordine delle righe nello stesso istante, e resta l'avviso.)
            scelta.da_controllare = True
    lettura.righe, lettura.saldo_iniziale, lettura.saldo_finale = scelta.righe, scelta.saldo_iniziale, scelta.saldo_finale
    lettura.controllo, lettura.avvisi, lettura.scartate = scelta.controllo, scelta.avvisi, scelta.scartate
    lettura.da_controllare = scelta.da_controllare
    col = _colonne(df, _REVOLUT)
    _, misto = _decimale_colonna(df[col["importo"]])
    if misto:
        # «-1,50» e «-45.30» nello stesso file: la prima riga non ha un saldo precedente con cui controllarla
        lettura.da_controllare = True
        lettura.avvisi.append("Nella colonna degli importi ci sono decimali sia col punto sia con la virgola: "
                              "controlla gli importi prima di importare.")
    verificata = bool(buone)   # la lettura scelta è quella in cui i saldi tornano
    if decimale == ",":
        lettura.avvisi.insert(0, "Il file ha i decimali con la virgola (forse è stato aperto e salvato con Excel): "
                                 + ("l'ho letto così perché in questo modo i saldi tornano." if verificata and not misto
                                    else "l'ho letto così. Controlla gli importi."))
    if lettura.da_controllare:
        lettura.avvisi.append("Nessuna riga è spuntata: gli importi potrebbero essere letti male. Scarica di nuovo "
                              "il CSV da Revolut senza aprirlo con Excel, oppure controlla gli importi e spunta tu "
                              "le righe giuste.")


# ================================================================================= PayPal

_PAYPAL = {
    "data": ("Date", "Data"), "ora": ("Time", "Ora", "Orario"), "nome": ("Name", "Nome"),
    "tipo": ("Type", "Tipo"), "stato": ("Status", "Stato"), "valuta": ("Currency", "Valuta"),
    "lordo": ("Gross", "Lordo"), "commissione": ("Fee", "Tariffa", "Commissione"), "netto": ("Net", "Netto"),
    "id": ("Transaction ID", "Codice transazione", "ID transazione"), "saldo": ("Balance", "Saldo"),
    "titolo": ("Item Title", "Titolo oggetto", "Nome oggetto"),
    "impatto": ("Balance Impact", "Impatto sul saldo"),
}
_PAYPAL_COMPLETATE = {"COMPLETED", "COMPLETATO", "COMPLETATA", "COMPLETATE"}
_PAYPAL_IGNORA = ("AUTORIZZAZIONE", "AUTHORIZATION", "BLOCCO", "HOLD", "ANNULLAMENTO DELL'AUTORIZZAZIONE",
                  "VOID")
_PAYPAL_FINANZIAMENTO = ("DEPOSITO", "DEPOSIT", "BONIFICO BANCARIO", "BANK DEPOSIT", "TRASFERIMENTO DA",
                         "TRANSFER FROM", "CONTO BANCARIO", "BANK ACCOUNT", "CARTA", "CARD", "PRELIEVO",
                         "WITHDRAW", "TRASFERIMENTO AL", "TRANSFER TO", "RICARICA", "AVVIATO DALL'UTENTE",
                         "USER INITIATED")


def _paypal(df: pd.DataFrame, lettura: Lettura) -> None:
    col = _colonne(df, _PAYPAL)
    decimale = "," if any(re.search(r",\d{2}$", str(v)) for v in df[col["netto"]].head(50)) else "."
    righe = []
    for r in df.to_dict("records"):
        tipo = normalizza(r.get(col.get("tipo", ""), ""))
        stato = normalizza(r.get(col.get("stato", ""), "COMPLETED"))
        if stato not in _PAYPAL_COMPLETATE or any(k in tipo for k in _PAYPAL_IGNORA):
            lettura.scartate += 1
            continue
        if (r.get(col["valuta"]) or "EUR").upper() != "EUR":
            lettura.scartate += 1
            continue
        impatto = normalizza(r.get(col.get("impatto", ""), ""))
        if impatto in {"MEMO", "PROMEMORIA"}:
            lettura.scartate += 1
            continue
        netto = centesimi(r.get(col["netto"]), decimale)
        if not netto:
            lettura.scartate += 1
            continue
        nome = (r.get(col.get("nome", ""), "") or "").strip()
        titolo = (r.get(col.get("titolo", ""), "") or "").strip()
        tipo_originale = (r.get(col.get("tipo", ""), "") or "").strip()
        riga = Riga(giorno=_data(r.get(col["data"])), importo=netto,
                    descrizione=titolo or tipo_originale, controparte=nome, tipo=tipo,
                    id_esterno=(r.get(col.get("id", ""), "") or "").strip(),
                    saldo=centesimi(r.get(col.get("saldo", ""), ""), decimale))
        # soldi che arrivano da (o vanno verso) la banca o la carta collegata: trasferimento tra conti propri
        if not nome and any(k in tipo for k in _PAYPAL_FINANZIAMENTO):
            riga.verso = "banca"
            riga.descrizione = tipo_originale
        righe.append(riga)
    lettura.righe = sorted(righe, key=lambda x: x.giorno)
    if righe and all(r.saldo is not None for r in righe):
        _controllo_morbido(lettura, righe, list(reversed(righe)))         # anche file dal più recente


# =================================================================================== Poste

def _poste_pdf(pdf, lettura: Lettura) -> None:
    righe: list[Riga] = []
    colonne: dict[str, float] = {}
    lim_descr = 0.0
    corrente: dict | None = None
    ultimo_top = 0.0

    def chiudi():
        nonlocal corrente
        if corrente is None:
            return
        descr = " ".join(corrente["descr"]).strip()
        addebito = sum(v for k, v in corrente["importi"] if k == "addebiti")
        accredito = sum(v for k, v in corrente["importi"] if k == "accrediti")
        norm = normalizza(descr)
        if norm.startswith("SALDO INIZIALE"):
            lettura.saldo_iniziale = accredito - addebito
        elif norm.startswith("SALDO FINALE") or norm.startswith("SALDO CONTABILE FINALE"):
            lettura.saldo_finale = accredito - addebito
        elif norm.startswith(("TOTALE", "TOTALI")):
            pass
        elif corrente["importi"]:
            righe.append(Riga(giorno=corrente["giorno"], importo=accredito - addebito, descrizione=descr))
        corrente = None

    for pagina in pdf.pages:
        for parole in _parole_per_righe(pagina):
            maiuscolo = normalizza(_testo(parole))
            if maiuscolo.startswith("DATA") and "ADDEBITI" in maiuscolo and "ACCREDITI" in maiuscolo:
                for w in parole:
                    t = w["text"].upper()
                    if t in {"ADDEBITI", "ACCREDITI"}:
                        colonne[t.lower()] = w["x1"]
                    if t == "DESCRIZIONE":
                        lim_descr = w["x0"] - 2
                continue
            if not colonne:
                continue
            data = re.fullmatch(r"\d{2}/\d{2}/\d{4}", parole[0]["text"])
            if data and parole[0]["x1"] < lim_descr:
                chiudi()
                corrente = {"giorno": _data(parole[0]["text"]), "descr": [], "importi": []}
            elif corrente is None:
                continue
            elif parole[0]["top"] - ultimo_top > 30 or parole[0]["x0"] < lim_descr - 5:
                chiudi()                     # fine tabella o note a piè di pagina
                continue
            ultimo_top = parole[0]["top"]
            for w in parole:
                if w["x0"] >= lim_descr:
                    corrente["descr"].append(w["text"])
                elif re.fullmatch(r"-?[\d.]+,\d{2}", w["text"]):
                    corrente["importi"].append((_vicino(w["x1"], colonne), centesimi(w["text"], ",")))
        chiudi()
    chiudi()
    for r in righe:
        _poste_pulisci(r)
    lettura.righe = sorted(righe, key=lambda x: x.giorno)
    if not righe:
        raise ErroreEstratto("Nel PDF non ho trovato la tabella dei movimenti (Data, Valuta, Addebiti, Accrediti): "
                             "è un rendiconto di Poste?")
    if lettura.saldo_finale is None and lettura.saldo_iniziale is not None:
        lettura.avvisi.append("Il saldo finale non è nel file: dopo l'importazione confrontalo con quello dell'app.")
    _controlla_totali(lettura)


_POSTE_PREFISSI = ("PAGAMENTO POS ESERCENTE", "PAGAMENTO POS", "PAGAMENTO ON LINE", "PAGAMENTO ONLINE",
                   "PAGAMENTO PEDAGGI AUTOSTRADALI", "PRELIEVO SU ATM POSTE", "PRELIEVO SU ATM",
                   "PRELIEVO ATM", "ADDEBITO DIRETTO PREAUTORIZZATO", "ADDEBITO DIRETTO SDD",
                   "ACCREDITO BONIFICO SEPA", "ACCREDITO BONIFICO", "BONIFICO SEPA A FAVORE DI",
                   "BONIFICO A FAVORE DI", "RICARICA POSTEPAY", "PAGAMENTO BOLLETTINO", "PAGAMENTO PAGOPA")
_PAESI = r"(ITA|MLT|IRL|LUX|NLD|GBR|DEU|FRA|ESP|USA|BEL|SWE|CHE|AUT|PRT|POL|CYP)"


def _poste_pulisci(r: Riga) -> None:
    """Tipo, data reale dell'operazione ed esercente dalla descrizione di Poste."""
    t = normalizza(r.descrizione)
    for p in _POSTE_PREFISSI:
        if t.startswith(p):
            r.tipo = p.title()
            t = t[len(p):].strip()
            break
    m = re.match(r"(\d{2}/\d{2}/\d{4})\s+(\d{1,2})[.:](\d{2})\s*", t)
    if m:
        try:
            r.giorno = _data(m.group(1))
        except ErroreEstratto:
            pass
        t = t[m.end():]
    if "PRELIEVO" in normalizza(r.tipo or r.descrizione):
        r.verso = "contanti"
    if r.tipo.upper().startswith(("ACCREDITO BONIFICO", "BONIFICO")):
        da = re.search(r"\bDA\s+(.+?)(?:\s+PER\b|$)", t)
        if da:
            r.controparte = da.group(1).strip().title()
    t = re.sub(rf"\s+{_PAESI}(\s+N\.)?\s+\d+\b.*$", "", t)
    t = re.sub(r"\b[A-Z]*\d[\w/.-]*\b", " ", t)
    t = re.sub(r"\s+", " ", t).strip(" .-")
    if not r.controparte and t:
        r.controparte = t.title()


_POSTE_EXCEL = {
    "data": ("Data contabile", "Data", "Data operazione"), "valuta": ("Data valuta", "Valuta"),
    "addebiti": ("Addebiti", "Uscite", "Dare"), "accrediti": ("Accrediti", "Entrate", "Avere"),
    "importo": ("Importo",), "descrizione": ("Descrizione operazioni", "Descrizione operazione", "Descrizione",
                                             "Causale"),
}


def _poste_tabella(df: pd.DataFrame, lettura: Lettura) -> None:
    col = _colonne(df, _POSTE_EXCEL)
    righe = []
    for r in df.to_dict("records"):
        testo_data = r.get(col["data"])
        if not str(testo_data or "").strip():
            continue
        descrizione = str(r.get(col["descrizione"]) or "").strip()
        if "importo" in col:
            importo = centesimi(r.get(col["importo"]), ",") or 0
        else:
            importo = (centesimi(r.get(col.get("accrediti", "")), ",") or 0) - \
                abs(centesimi(r.get(col.get("addebiti", "")), ",") or 0)
        if normalizza(descrizione).startswith("SALDO INIZIALE"):
            lettura.saldo_iniziale = importo
            continue
        if normalizza(descrizione).startswith("SALDO FINALE"):
            lettura.saldo_finale = importo
            continue
        if not importo:
            continue
        riga = Riga(giorno=_data(testo_data), importo=importo, descrizione=descrizione)
        _poste_pulisci(riga)
        righe.append(riga)
    lettura.righe = sorted(righe, key=lambda x: x.giorno)
    _controlla_totali(lettura)


_COLONNE_TIPIZZATE = ("IMPORTO", "ADDEBIT", "ACCREDIT", "USCITE", "ENTRATE", "DARE", "AVERE", "AMOUNT", "SALDO",
                      "BALANCE", "COSTO", "FEE", "TARIFFA", "LORDO", "NETTO", "DATA", "DATE", "VALUTA")


def _come_testo(v) -> str:
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if isinstance(v, datetime):
        return v.strftime("%d/%m/%Y")
    return str(v)


def _intestazione_excel(percorso: Path) -> pd.DataFrame:
    # le celle restano col loro tipo: un importo numerico (-12,3) non deve passare dal testo «-12.3»,
    # che con la virgola decimale di Poste diventerebbe -123
    grezzo = pd.read_excel(percorso, header=None, dtype=object)
    for i in range(min(len(grezzo), 30)):
        valori = {normalizza(str(v)) for v in grezzo.iloc[i].dropna()}
        if any(v.startswith("DATA") for v in valori) and any(v.startswith("DESCRIZIONE") or v == "CAUSALE"
                                                              for v in valori):
            df = grezzo.iloc[i + 1:].copy()
            df.columns = [str(c).strip() for c in grezzo.iloc[i]]
            df = df.fillna("")
            # numeri e date restano tipizzati solo nelle colonne di importi e date; nelle altre (descrizione,
            # riferimento…) tutto diventa testo, come in un CSV
            for c in df.columns:
                nome = normalizza(c)
                if any(k in nome for k in _COLONNE_TIPIZZATE):
                    continue
                df[c] = df[c].map(_come_testo)
            return df
    raise ErroreEstratto("Nel file Excel non trovo le intestazioni (Data, Descrizione…).")


# ========================================================================= riconoscimento

def _riconosci_tabella(df: pd.DataFrame) -> str | None:
    nomi = {normalizza(c) for c in df.columns}
    if {normalizza(c) for c in _TR_COLONNE} <= nomi:
        return "trade_republic"
    if _colonne(df, {"x": ("Started Date", "Data di inizio")}) and _colonne(df, {"x": ("Product", "Prodotto")}):
        return "revolut"
    if _colonne(df, {"x": _PAYPAL["netto"]}) and _colonne(df, {"x": _PAYPAL["lordo"]}):
        return "paypal"
    if _colonne(df, {"x": _POSTE_EXCEL["descrizione"]}) and (
            _colonne(df, {"x": _POSTE_EXCEL["addebiti"]}) or _colonne(df, {"x": _POSTE_EXCEL["importo"]})):
        return "poste"
    return None


@dataclass
class FileEstratto:
    """Sorgente: un estratto conto salvato sul computer."""
    percorso: Path

    def leggi(self) -> Lettura:
        p = Path(self.percorso)
        if not p.exists():
            raise ErroreEstratto("Il file non esiste più.")
        suffisso = p.suffix.lower()
        if suffisso == ".pdf":
            with _apri_pdf(p) as pdf:
                testo = normalizza(" ".join((pg.extract_text() or "")[:3000] for pg in pdf.pages[:2]))
                if "ADDEBITI" in testo and "ACCREDITI" in testo:
                    lettura = Lettura("poste", "PDF", [], file=p.name)
                    _poste_pdf(pdf, lettura)
                elif "TRANSAZIONI SUL CONTO" in testo or "ESTRATTO CONTO RIASSUNTIVO" in testo:
                    lettura = Lettura("trade_republic", "PDF", [], file=p.name)
                    _tr_pdf(pdf, lettura)
                else:
                    raise ErroreEstratto("Non riconosco questo PDF. Per ora leggo gli estratti di Trade Republic e i "
                                         "rendiconti di Poste; per Revolut e PayPal usa il file CSV.")
        elif suffisso in {".csv", ".txt", ".tsv"}:
            try:
                df = _tabella_csv(_testo_file(p))
            except Exception as e:  # noqa: BLE001
                log.info("CSV non leggibile: %s", e)
                raise ErroreEstratto(per_utente(e, "file CSV")) from e
            banca = _riconosci_tabella(df)
            if banca is None:
                raise ErroreEstratto("Non riconosco le colonne di questo CSV. Leggo i file di Trade Republic "
                                     "(Esportazione transazioni), Revolut, PayPal e la lista movimenti di Poste.")
            lettura = Lettura(banca, "CSV", [], file=p.name)
            {"trade_republic": _tr_csv, "revolut": _revolut, "paypal": _paypal, "poste": _poste_tabella}[banca](
                df, lettura)
        elif suffisso == ".xls":
            raise ErroreEstratto("Il vecchio formato Excel .xls non è supportato: aprilo in Excel e salvalo come "
                                 ".xlsx, oppure scarica dalla banca il CSV o il PDF.")
        elif suffisso in {".xlsx", ".xlsm"}:
            try:
                df = _intestazione_excel(p)
            except ErroreEstratto:
                raise
            except Exception as e:  # noqa: BLE001
                log.info("Excel non leggibile: %s", e)
                raise ErroreEstratto(per_utente(e, "file Excel")) from e
            banca = _riconosci_tabella(df) or "poste"
            lettura = Lettura(banca, "Excel", [], file=p.name)
            {"trade_republic": _tr_csv, "revolut": _revolut, "paypal": _paypal, "poste": _poste_tabella}[banca](
                df, lettura)
        else:
            raise ErroreEstratto("Formato non supportato: scegli un file PDF, CSV o Excel.")
        if not lettura.righe:
            raise ErroreEstratto("Il file non contiene movimenti da importare.")
        for r in lettura.righe:
            if not r.verso and "PAYPAL" in normalizza(r.testo) and lettura.banca != "paypal":
                r.verso = "paypal"
        assegna_impronte(lettura.banca, lettura.righe)
        return lettura


def leggi(percorso: str | Path) -> Lettura:
    """Legge un estratto. Qualunque problema diventa un ErroreEstratto con un messaggio in italiano."""
    try:
        return FileEstratto(Path(percorso)).leggi()
    except ErroreEstratto:
        raise
    except Exception as e:  # noqa: BLE001 - un file strano non deve mai mostrare un errore imprevisto
        log.warning("Estratto non leggibile: %s", percorso, exc_info=True)
        raise ErroreEstratto(per_utente(e, "file") + " (Righe con date o importi non validi?)") from e


__all__ = ["BANCHE", "ErroreEstratto", "FileEstratto", "Lettura", "Riga", "Sorgente", "assegna_impronte",
           "centesimi", "leggi", "normalizza"]

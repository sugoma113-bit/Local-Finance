"""ESMA FIRDS: il registro ufficiale dell'Autorità europea degli strumenti finanziari negoziati nell'UE.

Gratuito e senza chiave. Ogni documento è una coppia (ISIN, sede di negoziazione); qui vengono raggruppati
per ISIN. Riceve solo il testo cercato. Documentazione: https://registers.esma.europa.eu/publication/helpApp

Il nome (gnr_full_name) è un campo «intero» (non diviso in parole) e distingue maiuscole e minuscole:
per questo la ricerca prova più scritture della stessa parola.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

from .http import ErroreFonte, scarica_json
from .simboli import isin_valido

BASE = "https://registers.esma.europa.eu/solr/esma_registers_firds/select"
NOME = "Il registro ESMA"

# tipi della classificazione CFI (ISO 10962) che interessano all'app
FILTRI_CFI = {
    "azioni": "(gnr_cfi_code:ES* OR gnr_cfi_code:EP*)",
    "etf": "gnr_cfi_code:CE*",
}
FILTRI_CFI["tutti"] = f"({FILTRI_CFI['azioni']} OR {FILTRI_CFI['etf']})"

# principali sedi europee (codice MIC → nome leggibile); le altre restano col codice
SEDI = {
    "XMIL": "Borsa Italiana", "MTAA": "Euronext Milan", "ETFP": "Borsa Italiana ETFplus", "EXGM": "Euronext Milan",
    "XETR": "Xetra", "XETA": "Xetra", "XFRA": "Borsa di Francoforte", "FRAA": "Borsa di Francoforte",
    "XMUN": "Borsa di Monaco", "XSTU": "Borsa di Stoccarda", "XDUS": "Borsa di Düsseldorf",
    "XHAM": "Borsa di Amburgo", "XBER": "Borsa di Berlino", "TGAT": "Tradegate", "GETX": "gettex",
    "XPAR": "Euronext Parigi", "XAMS": "Euronext Amsterdam", "XBRU": "Euronext Bruxelles",
    "XLIS": "Euronext Lisbona", "XDUB": "Euronext Dublino", "XMSM": "Euronext Dublino", "XOSL": "Euronext Oslo",
    "XMAD": "Borsa di Madrid", "XWBO": "Borsa di Vienna", "XSTO": "Nasdaq Stoccolma", "XHEL": "Nasdaq Helsinki",
    "XCSE": "Nasdaq Copenaghen", "XWAR": "Borsa di Varsavia", "XATH": "Borsa di Atene",
    "SGMX": "Sigma X", "HDAT": "Hi-MTF", "MOTX": "Borsa Italiana MOT",
}


@dataclass
class Strumento:
    isin: str
    nome: str
    cfi: str
    tipo: str            # «Azione», «ETF», ...
    dettaglio: str       # spiegazione del codice CFI in parole
    valuta: str = ""
    lei: str = ""
    sedi: list[str] = field(default_factory=list)   # codici MIC
    inizio: str = ""     # prima data di negoziazione nota (AAAA-MM-GG)

    @property
    def sedi_leggibili(self) -> list[str]:
        visti, out = set(), []
        for m in self.sedi:
            n = SEDI.get(m, m)
            if n not in visti:
                visti.add(n)
                out.append(n)
        return out


def _base() -> str:
    return os.environ.get("LOCALFINANCE_ESMA_URL", "").rstrip("/") or BASE


# ------------------------------------------------------------------ CFI in parole

def descrivi_cfi(cfi: str) -> tuple[str, str]:
    """(tipo breve, spiegazione) dal codice CFI a 6 lettere."""
    c = (cfi or "").upper().ljust(6, "X")
    if c.startswith("CE"):
        distribuzione = {"I": "distribuisce i proventi", "G": "accumula i proventi (non distribuisce)",
                         "J": "in parte distribuisce e in parte accumula"}.get(c[3], "")
        attivi = {"R": "immobili", "S": "titoli", "M": "attivi misti", "C": "materie prime", "D": "derivati",
                  "F": "altri fondi"}.get(c[4], "")
        parti = ["Fondo quotato in borsa (ETF)"]
        if attivi:
            parti.append(f"investe in {attivi}")
        if distribuzione:
            parti.append(distribuzione)
        return "ETF", ", ".join(parti) + "."
    if c.startswith("ES"):
        voto = {"V": "con diritto di voto", "N": "senza diritto di voto", "R": "con voto limitato",
                "E": "con voto rafforzato"}.get(c[2], "")
        return "Azione", "Azione ordinaria" + (f" {voto}" if voto else "") + "."
    if c.startswith("EP"):
        return "Azione", "Azione privilegiata (di risparmio o con priorità sui dividendi)."
    return "Altro", f"Classificazione CFI {cfi}."


# ------------------------------------------------------------------ ricerca

def _parole(testo: str) -> list[str]:
    return [p for p in re.split(r"\s+", testo.strip()) if p][:6]


def _rx(testo: str) -> str:
    """Espressione regolare che riconosce il testo con maiuscole e minuscole qualsiasi.

    Il nome nel registro è un campo intero che distingue maiuscole e minuscole («iShares Core MSCI World»):
    ogni lettera diventa [Aa]. Gli altri caratteri vengono protetti.
    """
    out = []
    for ch in testo:
        if ch.isalpha() and ch.upper() != ch.lower():
            out.append(f"[{ch.upper()}{ch.lower()}]")
        elif ch.isalnum():
            out.append(ch)
        elif ch == " ":
            out.append("\\ ")
        else:
            out.append("\\" + ch)
    return "".join(out)


def query_inizio(testo: str) -> str:
    """Nomi che iniziano con il testo cercato: veloce, perché il registro ha milioni di voci."""
    return "gnr_full_name:/" + _rx(" ".join(_parole(testo))) + ".*/"


def query_nome(testo: str) -> str:
    """Nomi che contengono tutte le parole, in quest'ordine, in qualsiasi punto: più lenta, usata se serve."""
    return "gnr_full_name:/.*" + ".*".join(_rx(p) for p in _parole(testo)) + ".*/"


def _primo(doc: dict, *chiavi: str) -> str:
    for k in chiavi:
        v = doc.get(k)
        if isinstance(v, list):
            v = v[0] if v else ""
        if v not in (None, ""):
            return str(v)
    return ""


def raggruppa(docs: list[dict]) -> list[Strumento]:
    """Un documento per sede → uno strumento per ISIN, con l'elenco delle sedi."""
    per_isin: dict[str, Strumento] = {}
    for d in docs:
        isin = _primo(d, "isin").upper()
        if not isin:
            continue
        mic = _primo(d, "mic", "trading_venue")
        s = per_isin.get(isin)
        if s is None:
            cfi = _primo(d, "gnr_cfi_code").upper()
            tipo, dettaglio = descrivi_cfi(cfi)
            s = Strumento(isin=isin, nome=_primo(d, "gnr_full_name", "gnr_short_name").strip(), cfi=cfi, tipo=tipo,
                          dettaglio=dettaglio, valuta=_primo(d, "gnr_notional_curr_code"), lei=_primo(d, "lei"))
            per_isin[isin] = s
        if mic and mic not in s.sedi:
            s.sedi.append(mic)
        inizio = _primo(d, "mrkt_trdng_start_date", "first_trade_date")[:10]
        if inizio and (not s.inizio or inizio < s.inizio):
            s.inizio = inizio
        if not s.valuta:
            s.valuta = _primo(d, "gnr_notional_curr_code")
    return list(per_isin.values())


def _interroga(q: str, filtro: str, timeout: float) -> list[dict]:
    dati = scarica_json(_base(), {"q": q, "fq": filtro, "rows": 600, "wt": "json"}, None, timeout, NOME)
    try:
        return list(dati["response"]["docs"])
    except (KeyError, TypeError) as e:
        raise ErroreFonte(f"{NOME} ha restituito un formato inatteso.") from e


def cerca_con_note(testo: str, tipo: str = "tutti", massimo: int = 40,
                   timeout: float = 25) -> tuple[list[Strumento], list[str]]:
    """Strumenti per nome o ISIN, filtrati per tipo («tutti», «azioni», «etf»), più eventuali note.

    Prima cerca i nomi che iniziano con il testo (veloce); se i risultati sono pochi, cerca le parole in
    qualsiasi punto del nome. Se il registro è troppo lento per la seconda ricerca, restano i primi risultati.
    """
    t = (testo or "").strip()
    if len(t) < 2:
        raise ErroreFonte("Scrivi almeno due lettere del nome, oppure un codice ISIN.")
    filtro = FILTRI_CFI.get(tipo, FILTRI_CFI["tutti"])
    note: list[str] = []
    if isin_valido(t.upper()):
        docs = _interroga(f"isin:{t.upper()}", filtro, timeout)
    else:
        docs = _interroga(query_inizio(t), filtro, timeout)
        if len({d.get("isin") for d in docs}) < 10:
            try:
                docs += _interroga(query_nome(t), filtro, timeout)
            except ErroreFonte:
                note.append("Il registro ESMA è lento a cercare le parole in mezzo al nome: ti mostro i nomi che "
                            "iniziano così. Prova con l'inizio del nome (per esempio «iShares Core MSCI World») "
                            "o con l'ISIN.")
    risultati = raggruppa(docs)
    chiave = t.lower()
    # prima chi inizia con il testo cercato, poi i più negoziati (più sedi), poi in ordine alfabetico
    risultati.sort(key=lambda s: (not s.nome.lower().startswith(chiave), -len(s.sedi), s.nome.lower()))
    return risultati[:massimo], note


def cerca(testo: str, tipo: str = "tutti", massimo: int = 40, timeout: float = 25) -> list[Strumento]:
    return cerca_con_note(testo, tipo, massimo, timeout)[0]

"""ESMA FIRDS: il registro ufficiale dell'Autorità europea degli strumenti finanziari negoziati nell'UE.

Gratuito e senza chiave. Ogni documento è una coppia (ISIN, sede di negoziazione); la ricerca li raggruppa
per ISIN già nel registro. Riceve solo il testo cercato.
Documentazione: https://registers.esma.europa.eu/publication/helpApp

Come si comporta il registro (verificato dal vivo, dicembre 2026):
- il nome (gnr_full_name) è diviso in parole e non distingue maiuscole e minuscole;
- le ricerche «parola*» sono rapide, quelle con l'asterisco iniziale o con una sola lettera vanno in timeout;
- lo stato TERM (negoziazione terminata) e CANC (annullato) va escluso;
- la stessa azione ha nomi diversi in ogni sede: si sceglie il più leggibile.
"""

from __future__ import annotations

import os
import re
from collections import Counter
from dataclasses import dataclass, field

from .http import ErroreFonte, scarica_json
from .simboli import isin_valido

BASE = "https://registers.esma.europa.eu/solr/esma_registers_firds/select"
NOME = "Il registro ESMA"
MASSIMO = 40

# tipi della classificazione CFI (ISO 10962) che interessano all'app
FILTRI_CFI = {
    "azioni": "(gnr_cfi_code:ES* OR gnr_cfi_code:EP*)",
    "etf": "gnr_cfi_code:CE*",
}
FILTRI_CFI["tutti"] = f"({FILTRI_CFI['azioni']} OR {FILTRI_CFI['etf']})"
FILTRO_ATTIVI = "-status:(TERM OR CANC)"

# principali sedi europee (codice MIC → nome); le altre si contano soltanto
SEDI = {
    "XMIL": "Borsa Italiana", "MTAA": "Borsa Italiana", "ETFP": "Borsa Italiana ETFplus",
    "XETR": "Xetra", "XETA": "Xetra", "XETU": "Xetra", "XFRA": "Francoforte", "FRAA": "Francoforte",
    "FRAU": "Francoforte", "XMUN": "Monaco", "MUND": "Monaco", "MUNB": "Monaco", "XSTU": "Stoccarda",
    "STUB": "Stoccarda", "STUD": "Stoccarda", "STUF": "Stoccarda", "XDUS": "Düsseldorf", "DUSD": "Düsseldorf",
    "DUSB": "Düsseldorf", "XHAM": "Amburgo", "HAMB": "Amburgo", "HAMN": "Amburgo", "HAMQ": "Amburgo",
    "HAND": "Hannover", "HANB": "Hannover", "XBER": "Berlino", "BERA": "Berlino", "BERB": "Berlino",
    "XGAT": "Tradegate", "LISZ": "Lang & Schwarz", "GETX": "gettex", "XPAR": "Euronext Parigi",
    "XAMS": "Euronext Amsterdam", "XBRU": "Euronext Bruxelles", "XLIS": "Euronext Lisbona",
    "XMSM": "Euronext Dublino", "XDUB": "Euronext Dublino", "XOSL": "Euronext Oslo", "XMAD": "Borsa di Madrid",
    "XWBO": "Borsa di Vienna", "XSTO": "Nasdaq Stoccolma", "XHEL": "Nasdaq Helsinki", "XCSE": "Nasdaq Copenaghen",
    "XWAR": "Borsa di Varsavia", "XATH": "Borsa di Atene", "CEUX": "Cboe Europe", "CEUD": "Cboe Europe",
    "CEUO": "Cboe Europe", "BEUP": "Cboe Europe", "AQEA": "Aquis", "AQEU": "Aquis", "AQED": "Aquis",
}


ORDINE_SEDI = list(dict.fromkeys(SEDI.values()))


@dataclass
class Strumento:
    isin: str
    nome: str
    cfi: str
    tipo: str            # «Azione», «ETF», ...
    dettaglio: str       # spiegazione del codice CFI in parole
    valuta: str = ""
    lei: str = ""
    sedi: list[str] = field(default_factory=list)   # codici MIC attivi
    inizio: str = ""     # prima data di negoziazione nota (AAAA-MM-GG)

    @property
    def sedi_leggibili(self) -> list[str]:
        """Le borse principali per nome (prima l'Italia, poi le più grandi), poi quante altre sedi."""
        nomi, altre = [], 0
        for m in self.sedi:
            n = SEDI.get(m)
            if n is None:
                altre += 1
            elif n not in nomi:
                nomi.append(n)
        nomi.sort(key=ORDINE_SEDI.index)
        if altre:
            nomi.append(f"altre {altre} sedi" if altre > 1 else "un'altra sede")
        return nomi

    @property
    def borse_principali(self) -> int:
        return len({SEDI[m] for m in self.sedi if m in SEDI})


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
                  "F": "altri fondi", "B": "obbligazioni", "E": "azioni"}.get(c[4], "")
        parti = ["Fondo quotato in borsa (ETF)"]
        if attivi:
            parti.append(f"investe in {attivi}")
        if distribuzione:
            parti.append(distribuzione)
        tipo = {"G": "ETF ad accumulazione", "I": "ETF a distribuzione"}.get(c[3], "ETF")
        return tipo, ", ".join(parti) + "."
    if c.startswith("ES"):
        voto = {"V": "con diritto di voto", "N": "senza diritto di voto", "R": "con voto limitato",
                "E": "con voto rafforzato"}.get(c[2], "")
        return "Azione", "Azione ordinaria" + (f" {voto}" if voto else "") + "."
    if c.startswith("EP"):
        return "Azione", "Azione privilegiata (di risparmio o con priorità sui dividendi)."
    return "Altro", f"Classificazione CFI {cfi}."


# ------------------------------------------------------------------ nomi

def parole(testo: str) -> list[str]:
    """Parole utili alla ricerca: lettere e cifre, almeno due caratteri (una lettera sola manda in timeout)."""
    return [p for p in re.split(r"[^0-9a-zà-ÿ]+", (testo or "").lower()) if len(p) >= 2][:6]


def query_nome(testo: str) -> str:
    """Ogni parola deve comparire nel nome, anche come inizio di parola («msci world» → MSCI World…)."""
    return " AND ".join(f"gnr_full_name:{p}*" for p in parole(testo))


def nome_migliore(nomi: list[str]) -> str:
    """Tra i nomi usati dalle varie sedi, il più leggibile: niente abbreviazioni, maiuscole e minuscole."""
    conta = Counter(n.strip() for n in nomi if n and n.strip())
    if not conta:
        return ""

    def punteggio(n: str):
        # finali tecnici aggiunti da alcune sedi («… ETFS», «… SHRS», «… CMN», «… oN»)
        coda = bool(re.search(r"\s(ETFS|SHRS|CMN|oN|Inhaber-Anteile)$", n))
        return (n.upper() == n, coda, n.count("."), len(n) > 70, -conta[n], -len(n))

    return min(conta, key=punteggio)


# ------------------------------------------------------------------ ricerca

def _primo(doc: dict, *chiavi: str) -> str:
    for k in chiavi:
        v = doc.get(k)
        if isinstance(v, list):
            v = v[0] if v else ""
        if v not in (None, ""):
            return str(v)
    return ""


def strumento_da_documenti(docs: list[dict]) -> Strumento | None:
    """Tutti i documenti (uno per sede) dello stesso ISIN → uno strumento."""
    validi = [d for d in docs if _primo(d, "isin")]
    if not validi:
        return None
    isin = _primo(validi[0], "isin").upper()
    cfi = Counter(_primo(d, "gnr_cfi_code").upper() for d in validi if _primo(d, "gnr_cfi_code")).most_common(1)
    cfi = cfi[0][0] if cfi else ""
    tipo, dettaglio = descrivi_cfi(cfi)
    valute = Counter(_primo(d, "gnr_notional_curr_code") for d in validi if _primo(d, "gnr_notional_curr_code"))
    sedi = []
    for d in validi:
        mic = _primo(d, "mic")
        if mic and mic not in sedi:
            sedi.append(mic)
    inizi = sorted(_primo(d, "mrkt_trdng_start_date")[:10] for d in validi if _primo(d, "mrkt_trdng_start_date"))
    return Strumento(isin=isin, nome=nome_migliore([_primo(d, "gnr_full_name") for d in validi]), cfi=cfi,
                     tipo=tipo, dettaglio=dettaglio, valuta=valute.most_common(1)[0][0] if valute else "",
                     lei=next((_primo(d, "lei") for d in validi if _primo(d, "lei")), ""), sedi=sedi,
                     inizio=inizi[0] if inizi else "")


def cerca_con_note(testo: str, tipo: str = "tutti", massimo: int = MASSIMO,
                   timeout: float = 40) -> tuple[list[Strumento], list[str]]:
    """Strumenti per nome (parole, anche iniziali) o ISIN, filtrati per tipo («tutti», «azioni», «etf»)."""
    t = (testo or "").strip()
    if isin_valido(t.upper()):
        q = f"isin:{t.upper()}"
    else:
        if not parole(t):
            raise ErroreFonte("Scrivi almeno una parola di due lettere del nome, oppure un codice ISIN.")
        q = query_nome(t)
    parametri = {"q": q, "fq": [FILTRI_CFI.get(tipo, FILTRI_CFI["tutti"]), FILTRO_ATTIVI], "rows": massimo,
                 "wt": "json", "group": "true", "group.field": "isin", "group.limit": 80, "group.ngroups": "true"}
    dati = scarica_json(_base(), parametri, None, timeout, NOME)
    try:
        gruppo = dati["grouped"]["isin"]
        gruppi = gruppo["groups"]
    except (KeyError, TypeError) as e:
        raise ErroreFonte(f"{NOME} ha restituito un formato inatteso.") from e
    risultati = [s for s in (strumento_da_documenti((g.get("doclist") or {}).get("docs") or []) for g in gruppi) if s]
    note = []
    totale = gruppo.get("ngroups") or len(risultati)
    if totale > len(risultati):
        note.append(f"Trovati {totale} strumenti: ti mostro i {len(risultati)} più pertinenti. "
                    "Aggiungi una parola per restringere (per esempio il nome dell'emittente).")
    # prima chi contiene le parole intere cercate («Eni» prima di «Eniro»), poi chi è negoziato in più borse
    cercate = set(parole(t))

    def esatte(s: Strumento) -> int:
        return len(cercate & set(parole(s.nome)))

    risultati.sort(key=lambda s: (-esatte(s), -s.borse_principali, -len(s.sedi), s.nome.lower()))
    return risultati, note


def cerca(testo: str, tipo: str = "tutti", massimo: int = MASSIMO, timeout: float = 40) -> list[Strumento]:
    return cerca_con_note(testo, tipo, massimo, timeout)[0]

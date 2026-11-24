"""SEC EDGAR: dati ufficiali delle società quotate negli Stati Uniti.

Gratuito e senza chiave. La SEC chiede però che ogni richiesta dichiari chi la
sta facendo, con un contatto (di solito un indirizzo e-mail), e limita a 10 le
richieste al secondo. Il contatto si imposta nella pagina Impostazioni e viene
inviato solo alla SEC.
Documentazione: https://www.sec.gov/os/accessing-edgar-data
"""

from __future__ import annotations

from .http import ErroreFonte, scarica_json

BASE_WWW = "https://www.sec.gov"
BASE_DATI = "https://data.sec.gov"
NOME = "La SEC"


def intestazioni(contatto: str) -> dict:
    c = (contatto or "").strip()
    if "@" not in c or " " in c or len(c) < 6:
        raise ErroreFonte(
            "Per usare i dati della SEC serve un contatto e-mail: inseriscilo nella pagina Impostazioni. "
            "La SEC lo richiede per identificare chi fa le richieste."
        )
    return {"User-Agent": f"FinanzaLocale/2.0 (uso personale; {c})"}


def cik10(cik) -> str:
    try:
        return f"{int(str(cik).strip()):010d}"
    except (TypeError, ValueError) as e:
        raise ErroreFonte("Codice CIK non valido.") from e


def elenco_societa(contatto: str, base_www: str | None = None, timeout: float = 40) -> dict:
    """Mappa simbolo -> {cik, nome} dall'elenco ufficiale della SEC."""
    dati = scarica_json(
        f"{base_www or BASE_WWW}/files/company_tickers.json", None, intestazioni(contatto), timeout, NOME
    )
    if not isinstance(dati, dict):
        raise ErroreFonte(f"{NOME} ha restituito un formato inatteso.")
    mappa = {}
    for voce in dati.values():
        if not isinstance(voce, dict):
            continue
        simbolo = str(voce.get("ticker", "")).strip().upper()
        cik = voce.get("cik_str")
        if simbolo and cik is not None and simbolo not in mappa:
            mappa[simbolo] = {"cik": int(cik), "nome": str(voce.get("title", "")).strip()}
    if not mappa:
        raise ErroreFonte(f"{NOME} ha restituito un elenco vuoto.")
    return mappa


def fatti_societa(cik, contatto: str, base_dati: str | None = None, timeout: float = 60) -> dict:
    """Tutti i dati di bilancio (XBRL) di una società."""
    dati = scarica_json(
        f"{base_dati or BASE_DATI}/api/xbrl/companyfacts/CIK{cik10(cik)}.json",
        None,
        intestazioni(contatto),
        timeout,
        NOME,
    )
    if not isinstance(dati, dict) or "facts" not in dati:
        raise ErroreFonte(f"{NOME} non ha dati di bilancio per questa società.")
    return dati


def depositi_societa(cik, contatto: str, base_dati: str | None = None, timeout: float = 40) -> dict:
    """Anagrafica della società ed elenco dei documenti depositati."""
    dati = scarica_json(
        f"{base_dati or BASE_DATI}/submissions/CIK{cik10(cik)}.json",
        None,
        intestazioni(contatto),
        timeout,
        NOME,
    )
    if not isinstance(dati, dict):
        raise ErroreFonte(f"{NOME} ha restituito un formato inatteso.")
    return dati

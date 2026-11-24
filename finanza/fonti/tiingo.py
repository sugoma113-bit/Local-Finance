"""Tiingo: prezzi di fine giornata di azioni ed ETF quotati negli USA.

API con licenza e chiave gratuita (registrazione su tiingo.com). Restituisce
prezzi già corretti per dividendi e frazionamenti (adjClose).
Documentazione: https://www.tiingo.com/documentation/end-of-day
"""

from __future__ import annotations

from datetime import date
from urllib.parse import quote

import pandas as pd

from .http import ErroreFonte, scarica_json

BASE = "https://api.tiingo.com"
NOME = "Tiingo"


def _intestazioni(token: str) -> dict:
    if not (token or "").strip():
        raise ErroreFonte("Manca la chiave Tiingo: inseriscila nella pagina Impostazioni.")
    return {"Authorization": f"Token {token.strip()}", "Content-Type": "application/json"}


def _simbolo(ticker: str) -> str:
    """Tiingo scrive le classi di azioni con il trattino: BRK.B diventa brk-b."""
    return ticker.strip().lower().replace(".", "-").replace("/", "-")


def analizza_prezzi(dati) -> pd.Series:
    if isinstance(dati, dict):
        raise ErroreFonte(f"{NOME}: {dati.get('detail') or 'risposta inattesa'}.")
    if not isinstance(dati, list):
        raise ErroreFonte(f"{NOME} ha restituito un formato inatteso.")
    date_, valori = [], []
    for riga in dati:
        if not isinstance(riga, dict):
            continue
        v = riga.get("adjClose", riga.get("close"))
        d = riga.get("date")
        if v is None or d is None:
            continue
        try:
            valore = float(v)
            giorno = pd.Timestamp(str(d)[:10])
        except (ValueError, TypeError):
            continue
        if valore > 0:
            date_.append(giorno)
            valori.append(valore)
    serie = pd.Series(valori, index=pd.DatetimeIndex(date_), dtype=float)
    serie = serie[~serie.index.duplicated(keep="last")].sort_index()
    serie.index.name = "data"
    return serie


def scarica_prezzi(
    ticker: str,
    token: str,
    inizio: date | None = None,
    base: str | None = None,
    timeout: float = 40,
) -> pd.Series:
    simbolo = quote(_simbolo(ticker), safe="-")
    parametri = {"startDate": (inizio or date(1970, 1, 1)).isoformat(), "format": "json"}
    dati = scarica_json(
        f"{base or BASE}/tiingo/daily/{simbolo}/prices",
        parametri,
        _intestazioni(token),
        timeout,
        NOME,
    )
    serie = analizza_prezzi(dati)
    if len(serie) == 0:
        raise ErroreFonte(
            f"{NOME} non ha prezzi per {ticker.upper()}. Copre azioni ed ETF quotati negli USA.", 404
        )
    serie.name = ticker.upper()
    return serie


def informazioni(ticker: str, token: str, base: str | None = None, timeout: float = 20) -> dict:
    """Nome e borsa dello strumento."""
    simbolo = quote(_simbolo(ticker), safe="-")
    dati = scarica_json(f"{base or BASE}/tiingo/daily/{simbolo}", None, _intestazioni(token), timeout, NOME)
    if not isinstance(dati, dict):
        return {}
    return {
        "nome": dati.get("name") or "",
        "borsa": dati.get("exchangeCode") or "",
        "inizio": dati.get("startDate"),
        "fine": dati.get("endDate"),
    }

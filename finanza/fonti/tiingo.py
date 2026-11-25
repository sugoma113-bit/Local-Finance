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
from .ohlc import chiusure, tabella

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
    return chiusure(analizza_ohlc(dati))


def analizza_ohlc(dati) -> pd.DataFrame:
    """Tiingo dà già apertura, massimo, minimo e chiusura corretti (adjOpen, adjHigh…)."""
    if isinstance(dati, dict):
        raise ErroreFonte(f"{NOME}: {dati.get('detail') or 'risposta inattesa'}.")
    if not isinstance(dati, list):
        raise ErroreFonte(f"{NOME} ha restituito un formato inatteso.")
    righe = []
    for r in dati:
        if not isinstance(r, dict) or r.get("date") is None:
            continue
        if r.get("adjClose") is not None:
            righe.append((r["date"], r.get("adjOpen"), r.get("adjHigh"), r.get("adjLow"), r.get("adjClose"),
                          r.get("adjVolume", r.get("volume"))))
        else:
            righe.append((r["date"], r.get("open"), r.get("high"), r.get("low"), r.get("close"), r.get("volume")))
    return tabella(righe)


def scarica_prezzi(ticker: str, token: str, inizio: date | None = None, base: str | None = None,
                   timeout: float = 40) -> pd.Series:
    return chiusure(scarica_ohlc(ticker, token, inizio, base, timeout), ticker.upper())


def scarica_ohlc(
    ticker: str,
    token: str,
    inizio: date | None = None,
    base: str | None = None,
    timeout: float = 40,
) -> pd.DataFrame:
    simbolo = quote(_simbolo(ticker), safe="-")
    parametri = {"startDate": (inizio or date(1970, 1, 1)).isoformat(), "format": "json"}
    dati = scarica_json(
        f"{base or BASE}/tiingo/daily/{simbolo}/prices",
        parametri,
        _intestazioni(token),
        timeout,
        NOME,
    )
    df = analizza_ohlc(dati)
    if len(df) == 0:
        raise ErroreFonte(
            f"{NOME} non ha prezzi per {ticker.upper()}. Copre azioni ed ETF quotati negli USA.", 404
        )
    return df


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

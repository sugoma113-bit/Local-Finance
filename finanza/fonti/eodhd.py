"""EODHD: prezzi di fine giornata di molte borse (riserva). Chiave gratuita: 20 richieste al giorno
e un anno di storico. Documentazione: https://eodhd.com/financial-apis/api-for-historical-data-and-volumes
"""

from __future__ import annotations

from datetime import date, timedelta
from urllib.parse import quote

import pandas as pd

from .http import ErroreFonte, scarica_json
from .ohlc import chiusure, tabella

BASE = "https://eodhd.com/api"
NOME = "EODHD"
STORICO_GRATUITO_GIORNI = 365


def analizza(dati) -> pd.Series:
    return chiusure(analizza_ohlc(dati))


def analizza_ohlc(dati) -> pd.DataFrame:
    if isinstance(dati, dict) and dati.get("errors") or isinstance(dati, dict) and dati.get("message"):
        raise ErroreFonte(f"{NOME}: {dati.get('message') or 'richiesta rifiutata'}.")
    if not isinstance(dati, list):
        raise ErroreFonte(f"{NOME} ha restituito un formato inatteso.")
    righe = [(r.get("date"), r.get("open"), r.get("high"), r.get("low"), r.get("close"), r.get("volume"),
              r.get("adjusted_close")) for r in dati if isinstance(r, dict)]
    return tabella(righe)


def scarica_prezzi(simbolo: str, chiave: str, inizio: date | None = None, base: str | None = None,
                   timeout: float = 40) -> pd.Series:
    return chiusure(scarica_ohlc(simbolo, chiave, inizio, base, timeout))


def scarica_ohlc(simbolo: str, chiave: str, inizio: date | None = None, base: str | None = None,
                 timeout: float = 40) -> pd.DataFrame:
    if not (chiave or "").strip():
        raise ErroreFonte(f"Manca la chiave {NOME}: inseriscila in Impostazioni → Fonti e chiavi.", 401)
    inizio = inizio or (date.today() - timedelta(days=STORICO_GRATUITO_GIORNI))
    dati = scarica_json(f"{base or BASE}/eod/{quote(simbolo, safe='.-')}",
                        {"api_token": chiave.strip(), "fmt": "json", "from": inizio.isoformat()},
                        None, timeout, NOME)
    df = analizza_ohlc(dati)
    if len(df) == 0:
        raise ErroreFonte(f"{NOME} non ha prezzi per {simbolo}.", 404)
    return df

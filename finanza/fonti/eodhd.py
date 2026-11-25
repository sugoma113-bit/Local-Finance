"""EODHD: prezzi di fine giornata di molte borse (riserva). Chiave gratuita: 20 richieste al giorno
e un anno di storico. Documentazione: https://eodhd.com/financial-apis/api-for-historical-data-and-volumes
"""

from __future__ import annotations

from datetime import date, timedelta
from urllib.parse import quote

import pandas as pd

from .http import ErroreFonte, scarica_json

BASE = "https://eodhd.com/api"
NOME = "EODHD"
STORICO_GRATUITO_GIORNI = 365


def analizza(dati) -> pd.Series:
    if isinstance(dati, dict) and dati.get("errors") or isinstance(dati, dict) and dati.get("message"):
        raise ErroreFonte(f"{NOME}: {dati.get('message') or 'richiesta rifiutata'}.")
    if not isinstance(dati, list):
        raise ErroreFonte(f"{NOME} ha restituito un formato inatteso.")
    date_, valori = [], []
    for riga in dati:
        if not isinstance(riga, dict):
            continue
        v = riga.get("adjusted_close", riga.get("close"))
        try:
            valore = float(v)
            d = pd.Timestamp(str(riga.get("date"))[:10])
        except (TypeError, ValueError):
            continue
        if valore > 0:
            date_.append(d)
            valori.append(valore)
    serie = pd.Series(valori, index=pd.DatetimeIndex(date_), dtype=float)
    serie = serie[~serie.index.duplicated(keep="last")].sort_index()
    serie.index.name = "data"
    return serie


def scarica_prezzi(simbolo: str, chiave: str, inizio: date | None = None, base: str | None = None,
                   timeout: float = 40) -> pd.Series:
    if not (chiave or "").strip():
        raise ErroreFonte(f"Manca la chiave {NOME}: inseriscila in Impostazioni → Fonti e chiavi.", 401)
    inizio = inizio or (date.today() - timedelta(days=STORICO_GRATUITO_GIORNI))
    dati = scarica_json(f"{base or BASE}/eod/{quote(simbolo, safe='.-')}",
                        {"api_token": chiave.strip(), "fmt": "json", "from": inizio.isoformat()},
                        None, timeout, NOME)
    serie = analizza(dati)
    if len(serie) == 0:
        raise ErroreFonte(f"{NOME} non ha prezzi per {simbolo}.", 404)
    return serie

"""Alpha Vantage: prezzi giornalieri (riserva). Chiave gratuita con 25 richieste al giorno.

Con il piano gratuito si ottengono gli ultimi 100 giorni circa: basta per completare gli
aggiornamenti, non per scaricare uno storico lungo.
Documentazione: https://www.alphavantage.co/documentation/#daily
"""

from __future__ import annotations

from datetime import date

import pandas as pd

from .http import ErroreFonte, scarica_json
from .ohlc import chiusure, tabella

BASE = "https://www.alphavantage.co"
NOME = "Alpha Vantage"


def analizza(dati) -> pd.Series:
    return chiusure(analizza_ohlc(dati))


def analizza_ohlc(dati) -> pd.DataFrame:
    if not isinstance(dati, dict):
        raise ErroreFonte(f"{NOME} ha restituito un formato inatteso.")
    for chiave in ("Note", "Information"):
        if chiave in dati:
            raise ErroreFonte(f"{NOME}: limite di richieste raggiunto o funzione non disponibile nel piano gratuito.", 429)
    if "Error Message" in dati:
        raise ErroreFonte(f"{NOME} non conosce questo simbolo.", 404)
    serie_grezza = dati.get("Time Series (Daily)")
    if not isinstance(serie_grezza, dict):
        raise ErroreFonte(f"{NOME} ha restituito un formato inatteso.")
    righe = []
    for giorno, v in serie_grezza.items():
        if isinstance(v, dict):
            righe.append((giorno, v.get("1. open"), v.get("2. high"), v.get("3. low"), v.get("4. close"),
                          v.get("5. volume")))
    return tabella(righe)


def scarica_prezzi(simbolo: str, chiave: str, inizio: date | None = None, base: str | None = None,
                   timeout: float = 40) -> pd.Series:
    return chiusure(scarica_ohlc(simbolo, chiave, inizio, base, timeout))


def scarica_ohlc(simbolo: str, chiave: str, inizio: date | None = None, base: str | None = None,
                 timeout: float = 40) -> pd.DataFrame:
    if not (chiave or "").strip():
        raise ErroreFonte(f"Manca la chiave {NOME}: inseriscila in Impostazioni → Fonti e chiavi.", 401)
    dati = scarica_json(f"{base or BASE}/query", {"function": "TIME_SERIES_DAILY", "symbol": simbolo,
                                                  "outputsize": "compact", "apikey": chiave.strip()},
                        None, timeout, NOME)
    df = analizza_ohlc(dati)
    if inizio is not None:
        df = df[df.index >= pd.Timestamp(inizio)]
    return df

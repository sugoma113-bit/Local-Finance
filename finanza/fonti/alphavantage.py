"""Alpha Vantage: prezzi giornalieri (riserva). Chiave gratuita con 25 richieste al giorno.

Con il piano gratuito si ottengono gli ultimi 100 giorni circa: basta per completare gli
aggiornamenti, non per scaricare uno storico lungo.
Documentazione: https://www.alphavantage.co/documentation/#daily
"""

from __future__ import annotations

from datetime import date

import pandas as pd

from .http import ErroreFonte, scarica_json

BASE = "https://www.alphavantage.co"
NOME = "Alpha Vantage"


def analizza(dati) -> pd.Series:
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
    date_, valori = [], []
    for giorno, valori_giorno in serie_grezza.items():
        try:
            v = float(valori_giorno.get("4. close"))
            d = pd.Timestamp(giorno)
        except (TypeError, ValueError, AttributeError):
            continue
        if v > 0:
            date_.append(d)
            valori.append(v)
    serie = pd.Series(valori, index=pd.DatetimeIndex(date_), dtype=float).sort_index()
    serie.index.name = "data"
    return serie


def scarica_prezzi(simbolo: str, chiave: str, inizio: date | None = None, base: str | None = None,
                   timeout: float = 40) -> pd.Series:
    if not (chiave or "").strip():
        raise ErroreFonte(f"Manca la chiave {NOME}: inseriscila in Impostazioni → Fonti e chiavi.", 401)
    dati = scarica_json(f"{base or BASE}/query", {"function": "TIME_SERIES_DAILY", "symbol": simbolo,
                                                  "outputsize": "compact", "apikey": chiave.strip()},
                        None, timeout, NOME)
    serie = analizza(dati)
    if inizio is not None:
        serie = serie[serie.index >= pd.Timestamp(inizio)]
    return serie

"""Yahoo Finance: fonte NON ufficiale, spenta di base (si accende in Impostazioni).

Si usa il servizio pubblico dei grafici, senza librerie esterne. Può smettere di funzionare in
qualsiasi momento: per questo è sempre l'ultima riserva.
"""

from __future__ import annotations

from datetime import date, datetime, time, timezone
from urllib.parse import quote

import pandas as pd

from .http import ErroreFonte, scarica_json

BASE = "https://query1.finance.yahoo.com"
NOME = "Yahoo Finance"
_INTESTAZIONI = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}


def analizza(dati) -> pd.Series:
    try:
        risultato = dati["chart"]["result"]
        if not risultato:
            errore = (dati["chart"].get("error") or {}).get("description") or "nessun dato"
            raise ErroreFonte(f"{NOME}: {errore}.", 404)
        r = risultato[0]
        tempi = r.get("timestamp") or []
        ind = r.get("indicators") or {}
        valori = None
        if ind.get("adjclose"):
            valori = ind["adjclose"][0].get("adjclose")
        if not valori and ind.get("quote"):
            valori = ind["quote"][0].get("close")
    except (KeyError, TypeError, IndexError) as e:
        raise ErroreFonte(f"{NOME} ha restituito un formato inatteso.") from e
    date_, numeri = [], []
    for t, v in zip(tempi, valori or []):
        if v is None:
            continue
        try:
            numero = float(v)
        except (TypeError, ValueError):
            continue
        if numero > 0:
            date_.append(pd.Timestamp(datetime.fromtimestamp(int(t), tz=timezone.utc).date()))
            numeri.append(numero)
    serie = pd.Series(numeri, index=pd.DatetimeIndex(date_), dtype=float)
    serie = serie[~serie.index.duplicated(keep="last")].sort_index()
    serie.index.name = "data"
    return serie


def scarica_prezzi(simbolo: str, inizio: date | None = None, base: str | None = None,
                   timeout: float = 40) -> pd.Series:
    p1 = int(datetime.combine(inizio, time()).replace(tzinfo=timezone.utc).timestamp()) if inizio else 0
    p2 = int(datetime.now(tz=timezone.utc).timestamp())
    dati = scarica_json(f"{base or BASE}/v8/finance/chart/{quote(simbolo, safe='.-^=')}",
                        {"period1": p1, "period2": p2, "interval": "1d", "events": "div,splits"},
                        _INTESTAZIONI, timeout, NOME)
    serie = analizza(dati)
    if len(serie) == 0:
        raise ErroreFonte(f"{NOME} non ha prezzi per {simbolo}.", 404)
    return serie

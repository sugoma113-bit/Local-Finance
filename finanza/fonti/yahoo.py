"""Yahoo Finance: fonte NON ufficiale, spenta di base (si accende in Impostazioni).

Si usa il servizio pubblico dei grafici, senza librerie esterne. Può smettere di funzionare in
qualsiasi momento: per questo è sempre l'ultima riserva.
"""

from __future__ import annotations

from datetime import date, datetime, time, timezone
from urllib.parse import quote

import pandas as pd

from .http import ErroreFonte, scarica_json
from .ohlc import chiusure, tabella

BASE = "https://query1.finance.yahoo.com"
NOME = "Yahoo Finance"
# borse che quotano in centesimi: prezzi divisi per 100 e valuta «intera»
CENTESIMI = {"GBP": "GBP", "GBX": "GBP", "ZAC": "ZAR", "ILA": "ILS"}
_INTESTAZIONI = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}


def analizza(dati) -> pd.Series:
    return chiusure(analizza_ohlc(dati))


def analizza_ohlc(dati) -> pd.DataFrame:
    try:
        risultato = dati["chart"]["result"]
        if not risultato:
            errore = (dati["chart"].get("error") or {}).get("description") or "nessun dato"
            raise ErroreFonte(f"{NOME}: {errore}.", 404)
        r = risultato[0]
        tempi = r.get("timestamp") or []
        ind = r.get("indicators") or {}
        q = (ind.get("quote") or [{}])[0] or {}
        corrette = (ind.get("adjclose") or [{}])[0].get("adjclose") if ind.get("adjclose") else None
        valuta = str((r.get("meta") or {}).get("currency") or "").strip()
    except (KeyError, TypeError, IndexError) as e:
        raise ErroreFonte(f"{NOME} ha restituito un formato inatteso.") from e
    n = len(tempi)

    def col(nome):
        v = q.get(nome) or []
        return list(v) + [None] * (n - len(v))

    aperture, massimi, minimi, chiusure_, volumi = col("open"), col("high"), col("low"), col("close"), col("volume")
    corrette = list(corrette or []) + [None] * (n - len(corrette or []))
    righe = []
    for i, t in enumerate(tempi):
        giorno = datetime.fromtimestamp(int(t), tz=timezone.utc).date().isoformat()
        c = chiusure_[i] if chiusure_[i] is not None else corrette[i]
        righe.append((giorno, aperture[i], massimi[i], minimi[i], c, volumi[i], corrette[i]))
    df = tabella(righe)
    # «GBp» (pence) ≠ «GBP» (sterline): conta la minuscola
    if valuta in ("GBp", "GBX", "ZAc", "ZAC", "ILA"):
        for col in ("apertura", "massimo", "minimo", "chiusura"):
            df[col] = df[col] / 100
        valuta = CENTESIMI[valuta.upper()]
    if valuta:
        df.attrs["valuta"] = valuta.upper()
    return df


def scarica_prezzi(simbolo: str, inizio: date | None = None, base: str | None = None,
                   timeout: float = 40) -> pd.Series:
    return chiusure(scarica_ohlc(simbolo, inizio, base, timeout))


def scarica_ohlc(simbolo: str, inizio: date | None = None, base: str | None = None,
                 timeout: float = 40) -> pd.DataFrame:
    p1 = int(datetime.combine(inizio, time()).replace(tzinfo=timezone.utc).timestamp()) if inizio else 0
    p2 = int(datetime.now(tz=timezone.utc).timestamp())
    dati = scarica_json(f"{base or BASE}/v8/finance/chart/{quote(simbolo, safe='.-^=')}",
                        {"period1": p1, "period2": p2, "interval": "1d", "events": "div,splits"},
                        _INTESTAZIONI, timeout, NOME)
    df = analizza_ohlc(dati)
    if len(df) == 0:
        raise ErroreFonte(f"{NOME} non ha prezzi per {simbolo}.", 404)
    return df

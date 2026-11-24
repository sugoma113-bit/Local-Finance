"""FRED, Federal Reserve Bank of St. Louis (fonte ufficiale, chiave gratuita).

Documentazione: https://fred.stlouisfed.org/docs/api/fred/
La chiave si ottiene gratis registrandosi su fred.stlouisfed.org.
"""

from __future__ import annotations

from datetime import date

import pandas as pd

from .http import ErroreFonte, scarica_json

BASE = "https://api.stlouisfed.org/fred"
NOME = "FRED"


def analizza(dati) -> pd.Series:
    if not isinstance(dati, dict) or "observations" not in dati:
        dettaglio = dati.get("error_message") if isinstance(dati, dict) else None
        raise ErroreFonte(f"{NOME} ha restituito un formato inatteso" + (f" ({dettaglio})." if dettaglio else "."))
    date_, valori = [], []
    for oss in dati["observations"]:
        v = str(oss.get("value", "")).strip()
        if v in ("", "."):  # FRED indica così i valori mancanti
            continue
        try:
            valore = float(v)
            giorno = pd.Timestamp(oss["date"])
        except (ValueError, KeyError, TypeError):
            continue
        valori.append(valore)
        date_.append(giorno)
    serie = pd.Series(valori, index=pd.DatetimeIndex(date_), dtype=float).sort_index()
    serie.index.name = "data"
    return serie


def scarica_serie(
    serie_id: str,
    chiave: str,
    unita: str = "lin",
    inizio: date | str | None = None,
    base: str | None = None,
    timeout: float = 40,
) -> pd.Series:
    """Scarica le osservazioni di una serie. unita='pc1' = variazione % sull'anno prima."""
    if not (chiave or "").strip():
        raise ErroreFonte("Manca la chiave FRED: inseriscila nella pagina Impostazioni.")
    parametri = {
        "series_id": serie_id,
        "api_key": chiave.strip(),
        "file_type": "json",
        "units": unita,
    }
    if inizio is not None:
        parametri["observation_start"] = inizio if isinstance(inizio, str) else inizio.isoformat()
    dati = scarica_json(f"{base or BASE}/series/observations", parametri, timeout=timeout, nome_fonte=NOME)
    serie = analizza(dati)
    if len(serie) == 0:
        raise ErroreFonte(f"{NOME} non ha dati per la serie {serie_id}.", 404)
    serie.name = serie_id
    return serie

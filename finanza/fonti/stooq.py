"""Stooq: prezzi giornalieri di azioni ed ETF (anche Xetra e Londra) in formato CSV.

Dal 2026 serve una chiave personale gratuita: si ottiene aprendo
https://stooq.com/q/d/?s=spy.us&get_apikey , scrivendo il codice di controllo e copiando il valore
«apikey» dal collegamento di download in fondo alla pagina.
"""

from __future__ import annotations

import csv
import io
from datetime import date

import pandas as pd

from .http import ErroreFonte, scarica_testo
from .ohlc import chiusure, tabella

BASE = "https://stooq.com"
NOME = "Stooq"


def analizza_csv(testo: str) -> pd.Series:
    return chiusure(analizza_csv_ohlc(testo))


def analizza_csv_ohlc(testo: str) -> pd.DataFrame:
    t = (testo or "").strip()
    if not t:
        raise ErroreFonte(f"{NOME} ha restituito una risposta vuota.")
    if "apikey" in t.lower()[:400] or t.lstrip().startswith("<"):
        raise ErroreFonte(f"{NOME} chiede la chiave personale (apikey): impostala in Impostazioni → Fonti e chiavi.", 401)
    if t.lower().startswith("no data") or "exceeded the daily hits limit" in t.lower():
        codice = 429 if "limit" in t.lower() else 404
        raise ErroreFonte(f"{NOME}: {'limite giornaliero raggiunto' if codice == 429 else 'nessun dato per questo simbolo'}.", codice)
    lettore = csv.DictReader(io.StringIO(t))
    campi = [c.strip().lower() for c in (lettore.fieldnames or [])]
    if "date" not in campi or "close" not in campi:
        raise ErroreFonte(f"{NOME} ha restituito un formato inatteso.")
    righe = []
    for riga in lettore:
        r = {k.strip().lower(): (v or "").strip() for k, v in riga.items() if k}
        righe.append((r.get("date"), r.get("open"), r.get("high"), r.get("low"), r.get("close"), r.get("volume")))
    return tabella(righe)


def scarica_prezzi(simbolo: str, chiave: str, inizio: date | None = None, base: str | None = None,
                   timeout: float = 40) -> pd.Series:
    return chiusure(scarica_ohlc(simbolo, chiave, inizio, base, timeout))


def scarica_ohlc(simbolo: str, chiave: str, inizio: date | None = None, base: str | None = None,
                 timeout: float = 40) -> pd.DataFrame:
    if not (chiave or "").strip():
        raise ErroreFonte(f"Manca la chiave {NOME}: inseriscila in Impostazioni → Fonti e chiavi.", 401)
    parametri = {"s": simbolo.lower(), "i": "d", "apikey": chiave.strip()}
    if inizio:
        parametri["d1"] = inizio.strftime("%Y%m%d")
        parametri["d2"] = date.today().strftime("%Y%m%d")
    df = analizza_csv_ohlc(scarica_testo(f"{base or BASE}/q/d/l/", parametri, None, timeout, NOME))
    if len(df) == 0:
        raise ErroreFonte(f"{NOME} non ha prezzi per {simbolo}.", 404)
    return df

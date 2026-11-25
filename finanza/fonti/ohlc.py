"""Tabella dei prezzi giornalieri: apertura, massimo, minimo, chiusura e volume.

Tutte le fonti restituiscono questa forma. La chiusura è quella corretta per dividendi e
frazionamenti; apertura, massimo e minimo vengono corretti con lo stesso fattore, così le candele
restano coerenti con la linea dei prezzi.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

COLONNE = ["apertura", "massimo", "minimo", "chiusura", "volume"]


def _num(v) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return math.nan
    return x if math.isfinite(x) else math.nan


def tabella(righe) -> pd.DataFrame:
    """Da righe (data, apertura, massimo, minimo, chiusura, volume[, chiusura_corretta]) a tabella
    ordinata, senza doppioni e con i valori corretti in modo coerente."""
    date_, valori = [], []
    for r in righe:
        try:
            giorno = pd.Timestamp(str(r[0])[:10])
        except (ValueError, TypeError):
            continue
        o, h, lo, c, v = (_num(x) for x in r[1:6])
        corretta = _num(r[6]) if len(r) > 6 else math.nan
        if not (c > 0):
            if corretta > 0:
                c = corretta
            else:
                continue
        if corretta > 0 and corretta != c:
            fattore = corretta / c
            o, h, lo, c = o * fattore, h * fattore, lo * fattore, corretta
            # il volume corretto va nel verso opposto (frazionamenti), ma lo si lascia com'è
        date_.append(giorno)
        valori.append((o, h, lo, c, v))
    df = pd.DataFrame(valori, index=pd.DatetimeIndex(date_), columns=COLONNE, dtype=float)
    df = df[~df.index.duplicated(keep="last")].sort_index()
    df.index.name = "data"
    return sistema(df)


def sistema(df: pd.DataFrame) -> pd.DataFrame:
    """Valori non positivi diventano mancanti; massimo e minimo racchiudono apertura e chiusura."""
    df = df.copy()
    for col in ("apertura", "massimo", "minimo"):
        df.loc[~(df[col] > 0), col] = np.nan
    if "volume" in df:
        df.loc[~(df["volume"] >= 0), "volume"] = np.nan
    pieni = df[["apertura", "massimo", "minimo"]].notna().all(axis=1)
    alto = df[["apertura", "massimo", "chiusura"]].max(axis=1)
    basso = df[["apertura", "minimo", "chiusura"]].min(axis=1)
    df.loc[pieni, "massimo"] = alto[pieni]
    df.loc[pieni, "minimo"] = basso[pieni]
    return df


def da_serie(serie: pd.Series) -> pd.DataFrame:
    """Solo chiusure (file, fonti senza candele): le altre colonne restano vuote."""
    df = pd.DataFrame({c: np.nan for c in COLONNE}, index=pd.DatetimeIndex(serie.index))
    df["chiusura"] = pd.Series(serie).astype(float).to_numpy()
    df.index.name = "data"
    return df


def chiusure(df: pd.DataFrame, nome: str | None = None) -> pd.Series:
    s = df["chiusura"].copy()
    s.index.name = "data"
    if nome:
        s.name = nome
    return s

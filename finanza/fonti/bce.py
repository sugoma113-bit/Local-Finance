"""Banca centrale europea: ECB Data Portal (fonte ufficiale, senza chiave).

Documentazione: https://data.ecb.europa.eu/help/api/data
Una serie è individuata da un "flusso" (es. EXR) e da una "chiave"
(es. D.USD.EUR.SP00.A). Si chiede il formato CSV, che contiene sempre le
colonne TIME_PERIOD e OBS_VALUE.
"""

from __future__ import annotations

import csv
import io
from datetime import date

import pandas as pd

from .http import ErroreFonte, scarica_testo

BASE = "https://data-api.ecb.europa.eu/service/data"
NOME = "La BCE"


def _data(periodo: str) -> pd.Timestamp | None:
    """Converte TIME_PERIOD nella data di fine periodo."""
    p = (periodo or "").strip()
    if not p:
        return None
    try:
        if len(p) == 10:  # 2025-03-14
            return pd.Timestamp(p)
        if len(p) == 7 and p[4] == "-" and p[5] == "Q":  # 2025-Q1
            return (pd.Period(f"{p[:4]}Q{p[6]}", freq="Q").end_time).normalize()
        if len(p) == 7 and p[4] == "-":  # 2025-03
            return (pd.Period(p, freq="M").end_time).normalize()
        if len(p) == 4:  # 2025
            return pd.Timestamp(f"{p}-12-31")
        if "-W" in p:  # 2025-W11
            return pd.Timestamp(pd.Period(p, freq="W").end_time).normalize()
    except (ValueError, TypeError):
        return None
    return None


def analizza_csv(testo: str) -> pd.Series:
    lettore = csv.DictReader(io.StringIO(testo))
    campi = lettore.fieldnames or []
    if "TIME_PERIOD" not in campi or "OBS_VALUE" not in campi:
        raise ErroreFonte(f"{NOME} ha restituito un formato inatteso.")
    date_, valori = [], []
    for riga in lettore:
        d = _data(riga.get("TIME_PERIOD", ""))
        v = (riga.get("OBS_VALUE") or "").strip()
        if d is None or v == "":
            continue
        try:
            valori.append(float(v))
        except ValueError:
            continue
        date_.append(d)
    serie = pd.Series(valori, index=pd.DatetimeIndex(date_), dtype=float)
    serie = serie[~serie.index.duplicated(keep="last")].sort_index()
    serie.index.name = "data"
    return serie


def periodo_inizio(chiave: str, inizio: date | str | None) -> str | None:
    """Scrive la data d'inizio nel formato della frequenza della serie (prima lettera della chiave).

    La BCE documenta AAAA-MM-GG per i dati giornalieri, AAAA-MM per i mensili,
    AAAA-Qn per i trimestrali e AAAA per gli annuali.
    """
    if inizio is None:
        return None
    try:
        giorno = pd.Timestamp(inizio)
    except (ValueError, TypeError):
        return str(inizio)
    frequenza = (chiave.split(".", 1)[0] or "").upper()
    if frequenza == "M":
        return f"{giorno:%Y-%m}"
    if frequenza == "Q":
        return f"{giorno.year}-Q{(giorno.month - 1) // 3 + 1}"
    if frequenza == "A":
        return f"{giorno.year}"
    return f"{giorno:%Y-%m-%d}"


def scarica_serie(
    flusso: str,
    chiave: str,
    inizio: date | str | None = None,
    ultimi: int | None = None,
    base: str | None = None,
    timeout: float = 40,
) -> pd.Series:
    """Scarica una serie storica. Solleva ErroreFonte se non ci sono dati."""
    url = f"{base or BASE}/{flusso}/{chiave}"
    parametri = {"format": "csvdata"}
    da = periodo_inizio(chiave, inizio)
    if da:
        parametri["startPeriod"] = da
    if ultimi:
        parametri["lastNObservations"] = int(ultimi)
    try:
        testo = scarica_testo(url, parametri, timeout=timeout, nome_fonte=NOME)
    except ErroreFonte as e:
        if e.codice != 400 or "startPeriod" not in parametri:
            raise
        # Richiesta rifiutata: si riprova senza la data d'inizio (lo storico completo è comunque piccolo).
        parametri.pop("startPeriod")
        testo = scarica_testo(url, parametri, timeout=timeout, nome_fonte=NOME)
    if not testo.strip():
        raise ErroreFonte(f"{NOME} non ha dati per la serie {flusso}.{chiave}.", 404)
    serie = analizza_csv(testo)
    if len(serie) == 0:
        raise ErroreFonte(f"{NOME} non ha dati per la serie {flusso}.{chiave}.", 404)
    serie.name = f"{flusso}.{chiave}"
    return serie


def scarica_prima_disponibile(alternative, inizio=None, base: str | None = None) -> tuple[pd.Series, str]:
    """Prova più (flusso, chiave) in ordine e restituisce la prima serie che risponde.

    Serve quando la BCE sostituisce un flusso con uno nuovo (per esempio l'inflazione,
    passata dal flusso ICP al flusso HICP nel 2026).
    """
    ultimo_errore: ErroreFonte | None = None
    for flusso, chiave in alternative:
        try:
            return scarica_serie(flusso, chiave, inizio=inizio, base=base), f"{flusso}.{chiave}"
        except ErroreFonte as e:
            ultimo_errore = e
            if e.codice not in (404, 400):  # problema di rete o del server: inutile insistere
                raise
    raise ultimo_errore or ErroreFonte(f"{NOME} non ha dati per questa serie.")

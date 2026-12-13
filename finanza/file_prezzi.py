"""Lettura di uno storico di prezzi da file: CSV, Excel (.xlsx) e i file «.xls» in formato XML che
offrono i siti degli emittenti di ETF (per esempio iShares). Sopra la tabella ci possono essere righe
di intestazione: la riga dei titoli viene cercata da sola.
"""

from __future__ import annotations

import csv
import io
import xml.etree.ElementTree as ET
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from .formati import analizza_numero, stile_italiano

NOMI_DATA = ("date", "data", "datetime", "giorno", "time", "timestamp", "as of", "al", "data di riferimento",
             "data nav", "nav date", "fecha", "datum")
NOMI_PREZZO = ("adj close", "adj_close", "adjclose", "chiusura rettificata", "close", "chiusura", "ultimo", "last",
               "nav per share", "nav per quota", "nav", "valore quota", "valore della quota", "net asset value",
               "prezzo", "price", "kurs", "valore", "value")
RIGHE_DA_ESPLORARE = 40


class ErroreFile(ValueError):
    previsto = True   # errore spiegato all'utente: nel registro basta il messaggio


def _norm(x) -> str:
    return " ".join(str(x or "").replace("﻿", "").strip().lower().replace("_", " ").split())


def _righe_xml(testo: bytes) -> list[list]:
    """Righe della prima tabella di un file SpreadsheetML (Excel 2003 XML)."""
    try:
        radice = ET.fromstring(testo)
    except ET.ParseError as e:
        raise ErroreFile("Il file .xls non è leggibile: aprilo in Excel e salvalo come .xlsx o .csv.") from e
    righe = []
    for riga in radice.iter():
        if not riga.tag.endswith("}Row") and riga.tag != "Row":
            continue
        valori = []
        for cella in riga:
            if not cella.tag.endswith("Cell"):
                continue
            indice = next((v for k, v in cella.attrib.items() if k.endswith("Index")), None)
            if indice:
                while len(valori) < int(indice) - 1:
                    valori.append("")
            dato = next((x for x in cella if x.tag.endswith("Data")), None)
            valori.append("".join(dato.itertext()) if dato is not None else "")
        righe.append(valori)
    return righe


def _righe(sorgente, nome: str) -> list[list]:
    if isinstance(sorgente, (str, Path)):
        nome = nome or str(sorgente)
        dati = Path(sorgente).read_bytes()
    elif hasattr(sorgente, "read"):
        dati = sorgente.read()
        if isinstance(dati, str):
            dati = dati.encode("utf-8")
    else:
        dati = bytes(sorgente)
    estensione = Path(nome or "").suffix.lower()
    inizio = dati[:200].lstrip(b"\xef\xbb\xbf").lstrip()
    if inizio.startswith(b"<?xml") or inizio.startswith(b"<Workbook"):
        return _righe_xml(dati)
    if estensione in (".xlsx", ".xlsm") or dati[:2] == b"PK":
        try:
            df = pd.read_excel(io.BytesIO(dati), header=None, dtype=object, engine="openpyxl")
        except Exception as e:
            raise ErroreFile(f"Non riesco a leggere il file Excel: {e}") from e
        return df.where(df.notna(), "").values.tolist()
    if estensione == ".xls":
        raise ErroreFile("I vecchi file .xls non sono supportati: aprilo in Excel e salvalo come .xlsx o .csv.")
    testo = dati.decode("utf-8-sig", errors="replace")
    try:
        dialetto = csv.Sniffer().sniff(testo[:4000], delimiters=";,\t|")
        separatore = dialetto.delimiter
    except csv.Error:
        separatore = ";" if testo[:4000].count(";") > testo[:4000].count(",") else ","
    return [r for r in csv.reader(io.StringIO(testo), delimiter=separatore)]


def _trova_intestazione(righe: list[list]) -> tuple[int, int, int]:
    for i, riga in enumerate(righe[:RIGHE_DA_ESPLORARE]):
        nomi = [_norm(c) for c in riga]
        col_data = next((j for nome in NOMI_DATA for j, n in enumerate(nomi) if n == nome), None)
        col_prezzo = next((j for nome in NOMI_PREZZO for j, n in enumerate(nomi) if n == nome), None)
        if col_data is not None and col_prezzo is not None and col_data != col_prezzo:
            return i, col_data, col_prezzo
    raise ErroreFile("Non trovo le colonne giuste. Servono una colonna «Data» (o Date, As Of) e una "
                     "«Chiusura» (o Close, Prezzo, NAV).")


def _data(v) -> pd.Timestamp | None:
    if isinstance(v, (datetime, date, pd.Timestamp)):
        return pd.Timestamp(v).normalize()
    t = str(v or "").strip()
    if not t:
        return None
    if len(t) >= 10 and t[4] == "-" and t[7] == "-":
        try:
            return pd.Timestamp(t[:10])
        except ValueError:
            return None
    for formato in ("%d/%m/%Y", "%d.%m.%Y", "%d-%m-%Y", "%d/%m/%y", "%b %d, %Y", "%d %b %Y", "%d-%b-%Y"):
        try:
            return pd.Timestamp(datetime.strptime(t, formato))
        except ValueError:
            continue
    try:
        return pd.Timestamp(pd.to_datetime(t, dayfirst=True))
    except (ValueError, TypeError):
        return None


def leggi(sorgente, nome: str = "") -> pd.Series:
    """Serie dei prezzi (indice = data) letta dal file. Solleva ErroreFile con un messaggio chiaro."""
    righe = _righe(sorgente, nome)
    if not righe:
        raise ErroreFile("Il file è vuoto.")
    i, cd, cp = _trova_intestazione(righe)
    corpo = [r for r in righe[i + 1:] if len(r) > max(cd, cp)]
    testi = [r[cp] for r in corpo if isinstance(r[cp], str)]
    italiano = stile_italiano(testi)
    date_, valori = [], []
    for r in corpo:
        d = _data(r[cd])
        grezzo = r[cp]
        v = float(grezzo) if isinstance(grezzo, (int, float)) else analizza_numero(grezzo, italiano)
        if d is None or v != v or v <= 0:
            continue
        date_.append(d)
        valori.append(v)
    serie = pd.Series(valori, index=pd.DatetimeIndex(date_), dtype=float)
    serie = serie[~serie.index.duplicated(keep="last")].sort_index()
    if len(serie) < 2:
        raise ErroreFile("Nel file non ci sono abbastanza righe valide (data e prezzo).")
    serie.index.name = "data"
    return serie

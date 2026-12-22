"""Errori tecnici (spesso in inglese) tradotti in messaggi per l'utente: cosa è successo e cosa fare."""

from __future__ import annotations

import sqlite3
import zipfile


def per_utente(errore: BaseException, tipo_file: str = "file") -> str:
    """Messaggio in italiano per un errore di lettura di un file (CSV, Excel, PDF) o dell'archivio."""
    import pandas as pd

    nome = errore.__class__.__name__
    testo = str(errore).lower()
    riscarica = " Se viene dalla banca o dal broker, riscaricalo e riprova."
    if isinstance(errore, pd.errors.EmptyDataError) or "no columns to parse" in testo:
        return f"Il {tipo_file} è vuoto." + riscarica
    if isinstance(errore, UnicodeDecodeError) or "codec can't decode" in testo:
        return f"Il {tipo_file} non è un testo leggibile (forse non è un CSV)." + riscarica
    if isinstance(errore, pd.errors.ParserError) or "could not determine delimiter" in testo:
        return f"Il {tipo_file} non sembra un CSV valido: non riesco a capire come sono separate le colonne." + riscarica
    if isinstance(errore, zipfile.BadZipFile) or "excel file format cannot be determined" in testo \
            or "file is not a zip file" in testo:
        return "Il file Excel è danneggiato o non è un vero file Excel." + riscarica
    if "pdf" in nome.lower() or "/root object" in testo or "eof marker" in testo or "pdfsyntax" in testo:
        return "Il PDF è danneggiato, vuoto o protetto da password." + riscarica
    if isinstance(errore, sqlite3.IntegrityError):
        return "Questi dati sono già presenti nell'archivio."
    if isinstance(errore, PermissionError):
        return f"Non posso aprire il {tipo_file}: forse è aperto in un altro programma (per esempio Excel). " \
               "Chiudilo e riprova."
    if isinstance(errore, FileNotFoundError):
        return f"Il {tipo_file} non esiste più: forse è stato spostato o cancellato."
    return f"Non riesco a leggere il {tipo_file}." + riscarica

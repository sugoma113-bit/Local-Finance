"""Archivio rovinato, vuoto o sparito all'avvio: diagnosi e ripristino da una copia, senza mai cancellare nulla."""

from __future__ import annotations

import logging
import os
import sqlite3
import tempfile
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

from finanza import db

from . import copie as srv_copie

log = logging.getLogger(__name__)

# Diagnosi possibili (None = tutto a posto)
DANNEGGIATO = "danneggiato"        # non si apre: l'app non può partire con questo archivio
DIFETTOSO = "difettoso"            # si apre ma il controllo d'integrità segnala problemi: si può continuare
VUOTO = "vuoto"                    # file di 0 byte mentre esistono copie di sicurezza
MANCANTE = "mancante"              # nessun archivio ma ci sono copie di sicurezza (per esempio cancellato per errore)
NON_RAGGIUNGIBILE = "non_raggiungibile"   # occupato, rete, permessi, disco pieno: si riprova, non si ripristina

_CODICI_ROVINATO = (11, 26)   # SQLITE_CORRUPT, SQLITE_NOTADB


def _rovinato(errore: sqlite3.DatabaseError) -> bool:
    """True solo se il file è davvero rovinato; gli errori temporanei (archivio bloccato, rete, permessi,
    disco pieno) non contano: con quelli l'archivio è sano e non va mai messo da parte."""
    codice = getattr(errore, "sqlite_errorcode", None)
    if codice is not None:
        return (codice & 0xFF) in _CODICI_ROVINATO
    testo = str(errore).lower()
    return "not a database" in testo or "malformed" in testo

_TEMPORANEI_SQLITE = ("-journal", "-wal", "-shm")


def copie_disponibili(archivio: str | Path) -> list[Path]:
    """Le copie (.zip) nella cartella delle copie automatiche, dalla più recente."""
    cartella = Path(archivio).parent / srv_copie.CARTELLA_COPIE
    if not cartella.is_dir():
        return []
    return sorted((f for f in cartella.glob("*.zip") if f.is_file()), key=lambda f: f.stat().st_mtime, reverse=True)


def diagnosi(archivio: str | Path) -> tuple[str | None, str]:
    """(stato, dettaglio tecnico). Non modifica l'archivio se è rovinato, vuoto o mancante."""
    archivio = Path(archivio)
    ci_sono_copie = bool(copie_disponibili(archivio))
    if not archivio.exists():
        return (MANCANTE, "") if ci_sono_copie else (None, "")
    try:
        vuoto = archivio.stat().st_size == 0
    except OSError as e:
        return DANNEGGIATO, str(e)
    if vuoto:
        return (VUOTO, "") if ci_sono_copie else (None, "")
    try:
        with db.connessione(archivio):
            pass
        with closing(sqlite3.connect(db.uri_sola_lettura(archivio), uri=True)) as conn:
            esito = "; ".join(str(r[0]) for r in conn.execute("PRAGMA quick_check").fetchall())
    except db.ArchivioPiuRecente:
        raise
    except sqlite3.DatabaseError as e:
        return (DANNEGGIATO if _rovinato(e) else NON_RAGGIUNGIBILE), str(e)
    if esito != "ok":
        return DIFETTOSO, esito
    return None, ""


def metti_da_parte(archivio: str | Path) -> Path | None:
    """Rinomina l'archivio in «archivio-danneggiato-<data>.db» (con i suoi file temporanei), senza cancellarlo."""
    archivio = Path(archivio)
    if not archivio.exists():
        return None
    marca = f"{datetime.now():%Y-%m-%d-%H%M%S}"
    nuovo = archivio.with_name(f"{archivio.stem}-danneggiato-{marca}{archivio.suffix}")
    _sostituisci(archivio, nuovo)
    for estensione in _TEMPORANEI_SQLITE:   # un «journal» rimasto verrebbe applicato all'archivio ripristinato
        temporaneo = archivio.with_name(archivio.name + estensione)
        if temporaneo.exists():
            os.replace(temporaneo, nuovo.with_name(nuovo.name + estensione))
    return nuovo


def _sostituisci(sorgente: Path, destinazione: Path, tentativi: int = 3) -> None:
    """os.replace con qualche tentativo: su Windows l'antivirus o OneDrive tengono a volte il file per un attimo."""
    for i in range(tentativi):
        try:
            os.replace(sorgente, destinazione)
            return
        except PermissionError:
            if i == tentativi - 1:
                raise
            time.sleep(0.5)


def ripristina_da(copia: str | Path, archivio: str | Path, password: str | None = None) -> Path | None:
    """Verifica la copia ripristinandola a parte e solo allora mette da parte l'archivio attuale e la
    sostituisce. Se la copia non va, non cambia nulla. Ritorna dove è finito l'archivio di prima."""
    archivio = Path(archivio)
    archivio.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=archivio.parent, ignore_cleanup_errors=True) as tmp:
        provvisorio = Path(tmp) / archivio.name
        srv_copie.ripristina(copia, provvisorio, password)
        da_parte = metti_da_parte(archivio)
        try:
            _sostituisci(provvisorio, archivio)
        except OSError:
            if da_parte is not None and not archivio.exists():   # si rimette tutto com'era
                os.replace(da_parte, archivio)
                for estensione in _TEMPORANEI_SQLITE:
                    t = da_parte.with_name(da_parte.name + estensione)
                    if t.exists():
                        os.replace(t, archivio.with_name(archivio.name + estensione))
            raise
    db.dimentica_preparazione()
    log.info("Archivio ripristinato da %s (quello di prima: %s)", copia, da_parte)
    return da_parte

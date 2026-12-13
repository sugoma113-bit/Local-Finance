"""Cartella dei dati: dove sta l'archivio, controllo all'avvio e spostamento verificato."""

from __future__ import annotations

import hashlib
import os
import shutil
import sys
from pathlib import Path

from finanza import db

NOME_ARCHIVIO = "archivio.db"
CARTELLA_COPIE = "copie-automatiche"


class ErroreCartella(RuntimeError):
    """Problema con la cartella dei dati, con un messaggio leggibile."""

    previsto = True   # errore spiegato all'utente: nel registro basta il messaggio


def cartella_predefinita() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "Local Finance" / "Dati"


def percorso_archivio(cartella: str | Path) -> Path:
    return Path(cartella) / NOME_ARCHIVIO


def attiva(cartella: str | Path) -> Path:
    """Usa questa cartella per l'archivio (crea la cartella se manca)."""
    c = Path(cartella)
    c.mkdir(parents=True, exist_ok=True)
    os.environ["FINANZA_DB"] = str(percorso_archivio(c))
    db.dimentica_preparazione()
    return c


def stato(cartella: str | Path | None) -> str:
    """'ok', 'mancante' (cartella non trovata, per esempio disco scollegato) o 'non_scrivibile'."""
    if not cartella:
        return "mancante"
    c = Path(cartella)
    if not c.is_dir():
        return "mancante"
    prova = c / ".prova-scrittura"
    try:
        prova.write_bytes(b"ok")
        prova.unlink()
    except OSError:
        return "non_scrivibile"
    return "ok"


def dimensione(cartella: str | Path) -> int:
    c = Path(cartella)
    return sum(f.stat().st_size for f in c.rglob("*") if f.is_file()) if c.is_dir() else 0


def _impronta(file: Path) -> str:
    h = hashlib.sha256()
    with open(file, "rb") as f:
        for blocco in iter(lambda: f.read(1 << 20), b""):
            h.update(blocco)
    return h.hexdigest()


def _dentro(figlia: Path, madre: Path) -> bool:
    try:
        figlia.relative_to(madre)
        return True
    except ValueError:
        return False


def sposta(vecchia: str | Path, nuova: str | Path, avanzamento=None) -> int:
    """Copia tutti i file nella nuova cartella, verifica che le copie siano identiche e solo
    allora elimina gli originali. Se qualcosa va storto, la vecchia cartella resta intatta e le
    copie parziali vengono tolte. Ritorna il numero di file spostati."""
    vecchia, nuova = Path(vecchia).resolve(), Path(nuova).resolve()
    if vecchia == nuova:
        raise ErroreCartella("La nuova cartella è uguale a quella attuale.")
    if _dentro(nuova, vecchia):
        raise ErroreCartella("La nuova cartella non può stare dentro quella attuale.")
    if percorso_archivio(nuova).exists():
        raise ErroreCartella("La cartella scelta contiene già un archivio di Local Finance: scegline una vuota.")
    file = [f for f in vecchia.rglob("*") if f.is_file()] if vecchia.is_dir() else []
    creata = not nuova.exists()
    copiati: list[Path] = []
    cartelle_create: list[Path] = []
    try:
        nuova.mkdir(parents=True, exist_ok=True)
        for i, f in enumerate(file, 1):
            dest = nuova / f.relative_to(vecchia)
            if dest.exists():
                raise ErroreCartella(f"Nella cartella scelta esiste già il file «{dest.name}».")
            if not dest.parent.exists():
                dest.parent.mkdir(parents=True)
                cartelle_create.append(dest.parent)
            shutil.copy2(f, dest)
            copiati.append(dest)
            if _impronta(f) != _impronta(dest):
                raise ErroreCartella(f"La copia di «{f.name}» non è identica all'originale.")
            if avanzamento:
                avanzamento(i, len(file))
    except Exception as e:
        for c in copiati:
            c.unlink(missing_ok=True)
        for c in sorted(cartelle_create, key=lambda p: len(p.parts), reverse=True):
            try:
                c.rmdir()
            except OSError:
                pass
        if creata:
            try:
                nuova.rmdir()
            except OSError:
                pass
        if isinstance(e, ErroreCartella):
            raise
        raise ErroreCartella(f"Spostamento non riuscito, i dati sono rimasti dove erano ({e}).") from e
    # copie verificate: ora si tolgono gli originali
    for f in file:
        try:
            f.unlink()
        except OSError:
            pass
    for d in sorted((p for p in vecchia.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
        try:
            d.rmdir()
        except OSError:
            pass
    try:
        vecchia.rmdir()
    except OSError:
        pass
    db.dimentica_preparazione()
    return len(file)

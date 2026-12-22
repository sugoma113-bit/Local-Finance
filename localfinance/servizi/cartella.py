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


# I soli file che appartengono a Local Finance nella cartella dei dati: tutto il resto è dell'utente
# e non va mai spostato né cancellato.
# (i file temporanei di SQLite, come «archivio.db-journal», non si copiano: l'archivio viene copiato
# con l'API di copia di SQLite, che include già tutto ciò che è stato salvato.)
_FILE_DELL_APP = (NOME_ARCHIVIO, "archivio-prima-*.db", "archivio-danneggiato-*.db",
                  "archivio-danneggiato-*.db-journal", "archivio-danneggiato-*.db-wal", "archivio-danneggiato-*.db-shm")


def file_dell_app(cartella: str | Path) -> list[Path]:
    """Archivio, copie dell'archivio e copie automatiche: l'elenco chiuso dei file di Local Finance."""
    c = Path(cartella)
    if not c.is_dir():
        return []
    trovati = {f for schema in _FILE_DELL_APP for f in c.glob(schema) if f.is_file()}
    copie = c / CARTELLA_COPIE
    if copie.is_dir():
        trovati |= {f for f in copie.glob("*.zip") if f.is_file()}
    return sorted(trovati)


def dimensione(cartella: str | Path) -> int:
    """Spazio occupato dai soli file di Local Finance."""
    return sum(f.stat().st_size for f in file_dell_app(cartella))


def cartella_per_i_dati(scelta: str | Path) -> Path:
    """La cartella da usare quando l'utente ne sceglie una: se contiene già altri file (e non un
    archivio di Local Finance), i dati vanno nella sottocartella «Local Finance», così non si
    mescolano mai con i file dell'utente."""
    c = Path(scelta)
    try:
        if c.is_dir() and not file_dell_app(c) and not (c / CARTELLA_COPIE).is_dir() and any(c.iterdir()):
            return c / "Local Finance"
    except OSError:   # cartella non leggibile: il controllo di scrittura del passo dopo lo dirà
        pass
    return c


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
    """Copia i file di Local Finance (solo quelli: vedi file_dell_app) nella nuova cartella, verifica
    che le copie siano identiche e solo allora elimina gli originali. Gli altri file della vecchia
    cartella non vengono toccati. Se qualcosa va storto, la vecchia cartella resta intatta e le
    copie parziali vengono tolte. Ritorna il numero di file spostati."""
    vecchia, nuova = Path(vecchia).resolve(), Path(nuova).resolve()
    if vecchia == nuova:
        raise ErroreCartella("La nuova cartella è uguale a quella attuale.")
    if _dentro(nuova, vecchia):
        raise ErroreCartella("La nuova cartella non può stare dentro quella attuale.")
    if percorso_archivio(nuova).exists():
        raise ErroreCartella("La cartella scelta contiene già un archivio di Local Finance: scegline una vuota.")
    file = file_dell_app(vecchia)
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
            if f.name == NOME_ARCHIVIO:
                db.copia_archivio(f, dest)   # copia coerente anche se l'archivio è aperto
                copiati.append(dest)
                if db.verifica_integrita(dest) != "ok":
                    raise ErroreCartella("La copia dell'archivio non è integra.")
                if avanzamento:
                    avanzamento(i, len(file))
                continue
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
    for d in (vecchia / CARTELLA_COPIE, vecchia):   # solo se restano vuote
        try:
            d.rmdir()
        except OSError:
            pass
    db.dimentica_preparazione()
    return len(file)

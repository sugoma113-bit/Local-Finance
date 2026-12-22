"""Copia di sicurezza (.zip, con password facoltativa) e ripristino verificato; copie automatiche.

Contenuto della copia: l'archivio, le preferenze dell'interfaccia e una scheda «contenuto.json»
con versione, data, conteggi e impronta dell'archivio. Le chiavi delle fonti non ci sono mai.
"""

from __future__ import annotations

import configparser
import hashlib
import io
import json
import os
import sqlite3
import tempfile
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import pyzipper

from finanza import db

from .. import NOME_APP, __version__

FILE_ARCHIVIO = "archivio.db"
FILE_PREFERENZE = "preferenze.ini"
FILE_SCHEDA = "contenuto.json"
CARTELLA_COPIE = "copie-automatiche"
# Sezioni delle preferenze che restano legate a questo computer e non si ripristinano.
SEZIONI_LOCALI = ("dati", "finestra", "esportazioni", "copie", "avvio", "aggiornamenti")

_CONTEGGI = {
    "posizioni": "SELECT COUNT(*) FROM posizioni",
    "operazioni": "SELECT COUNT(*) FROM operazioni WHERE eliminato IS NULL",
    "strumenti": "SELECT COUNT(*) FROM strumenti",
    "prezzi": "SELECT COUNT(*) FROM prezzi",
    "simulazioni": "SELECT COUNT(*) FROM simulazioni WHERE eliminato IS NULL",
    "conti": "SELECT COUNT(*) FROM conti WHERE eliminato IS NULL",
    "movimenti": "SELECT COUNT(*) FROM movimenti WHERE eliminato IS NULL",
    "abbonamenti": "SELECT COUNT(*) FROM abbonamenti WHERE eliminato IS NULL",
}


class ErroreCopia(RuntimeError):
    previsto = True   # errore spiegato all'utente: nel registro basta il messaggio


class PasswordRichiesta(ErroreCopia):
    pass


class PasswordErrata(ErroreCopia):
    pass


@dataclass
class SchedaCopia:
    programma: str
    versione_app: str
    versione_archivio: int
    creata: str
    conteggi: dict = field(default_factory=dict)
    impronta: str = ""
    protetta: bool = False

    @property
    def creata_leggibile(self) -> str:
        try:
            return datetime.fromisoformat(self.creata).strftime("%d/%m/%Y alle %H:%M")
        except ValueError:
            return self.creata


def _impronta_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def conteggi(percorso: Path) -> dict[str, int]:
    conn = sqlite3.connect(percorso)
    try:
        esito = {}
        for nome, sql in _CONTEGGI.items():
            try:
                esito[nome] = int(conn.execute(sql).fetchone()[0])
            except sqlite3.DatabaseError:
                esito[nome] = 0
        return esito
    finally:
        conn.close()


def _preferenze_condivisibili(file_preferenze: Path | None) -> str | None:
    if not file_preferenze or not Path(file_preferenze).exists():
        return None
    cp = configparser.ConfigParser(interpolation=None)
    cp.optionxform = str
    cp.read(file_preferenze, encoding="utf-8")
    for sezione in SEZIONI_LOCALI:
        if cp.has_section(sezione):
            cp.remove_section(sezione)
    buf = io.StringIO()
    cp.write(buf)
    return buf.getvalue()


def crea(destinazione: str | Path, archivio: str | Path, file_preferenze: str | Path | None = None,
         password: str | None = None) -> SchedaCopia:
    destinazione, archivio = Path(destinazione), Path(archivio)
    with db.connessione(archivio):
        pass  # crea o aggiorna l'archivio se serve
    with tempfile.TemporaryDirectory() as tmp:
        istantanea = db.copia_archivio(archivio, Path(tmp) / FILE_ARCHIVIO)
        scheda = SchedaCopia(
            programma=NOME_APP, versione_app=__version__, versione_archivio=db.versione_archivio(istantanea),
            creata=datetime.now().isoformat(timespec="seconds"), conteggi=conteggi(istantanea),
            impronta=_impronta_file(istantanea), protetta=bool(password))
        temporaneo = destinazione.with_name(destinazione.name + ".parziale")
        if password:
            z = pyzipper.AESZipFile(temporaneo, "w", compression=pyzipper.ZIP_DEFLATED, encryption=pyzipper.WZ_AES)
            z.setpassword(password.encode("utf-8"))
        else:
            z = zipfile.ZipFile(temporaneo, "w", zipfile.ZIP_DEFLATED)
        with z:
            z.write(istantanea, FILE_ARCHIVIO)
            pref = _preferenze_condivisibili(Path(file_preferenze) if file_preferenze else None)
            if pref is not None:
                z.writestr(FILE_PREFERENZE, pref)
            z.writestr(FILE_SCHEDA, json.dumps(scheda.__dict__, ensure_ascii=False, indent=2))
        temporaneo.replace(destinazione)
    return scheda


def _apri(file: Path, password: str | None):
    try:
        z = pyzipper.AESZipFile(file)
    except (zipfile.BadZipFile, pyzipper.BadZipFile, OSError) as e:
        raise ErroreCopia("Il file non è una copia di sicurezza valida (non è un file .zip leggibile).") from e
    nomi = z.namelist()
    if FILE_SCHEDA not in nomi or FILE_ARCHIVIO not in nomi:
        z.close()
        raise ErroreCopia("Il file non è una copia di sicurezza di Local Finance.")
    cifrata = any(i.flag_bits & 0x1 for i in z.infolist())
    if cifrata:
        if not password:
            z.close()
            raise PasswordRichiesta("Questa copia è protetta da password.")
        z.setpassword(password.encode("utf-8"))
    return z, cifrata


def _leggi_membro(z, nome: str) -> bytes:
    try:
        return z.read(nome)
    except RuntimeError as e:
        if "password" in str(e).lower():
            raise PasswordErrata("Password errata.") from e
        raise ErroreCopia(f"Copia danneggiata: {e}") from e
    except (zipfile.BadZipFile, pyzipper.BadZipFile, OSError, ValueError) as e:
        raise ErroreCopia(f"Copia danneggiata: {e}") from e


def leggi_scheda(file: str | Path, password: str | None = None) -> SchedaCopia:
    z, cifrata = _apri(Path(file), password)
    with z:
        dati = json.loads(_leggi_membro(z, FILE_SCHEDA).decode("utf-8"))
    campi = {k: dati.get(k) for k in SchedaCopia.__dataclass_fields__}
    scheda = SchedaCopia(**{k: v for k, v in campi.items() if v is not None})
    scheda.protetta = cifrata
    return scheda


def ripristina(file: str | Path, archivio: str | Path, password: str | None = None,
               file_preferenze: str | Path | None = None) -> tuple[SchedaCopia, Path | None]:
    """Verifica la copia (impronta, integrità, versione) e solo allora sostituisce l'archivio.

    Prima della sostituzione l'archivio attuale viene salvato accanto con il nome
    «archivio-prima-del-ripristino-<data>.db». Ritorna la scheda e il percorso di quella copia.
    """
    file, archivio = Path(file), Path(archivio)
    scheda = leggi_scheda(file, password)
    if scheda.versione_archivio > db.VERSIONE_SCHEMA:
        raise ErroreCopia("La copia è stata fatta con una versione più recente di Local Finance: aggiorna l'app.")
    z, _ = _apri(file, password)
    archivio.parent.mkdir(parents=True, exist_ok=True)
    try:
        with z, tempfile.TemporaryDirectory(dir=archivio.parent, ignore_cleanup_errors=True) as tmp:
            estratto = Path(tmp) / FILE_ARCHIVIO
            estratto.write_bytes(_leggi_membro(z, FILE_ARCHIVIO))
            if scheda.impronta and _impronta_file(estratto) != scheda.impronta:
                raise ErroreCopia("La copia è danneggiata: l'archivio non corrisponde alla sua impronta.")
            esito = db.verifica_integrita(estratto)
            if esito != "ok":
                raise ErroreCopia(f"La copia è danneggiata: {esito}")
            preferenze = _leggi_membro(z, FILE_PREFERENZE) if FILE_PREFERENZE in z.namelist() else None
            salvataggio = None
            if archivio.exists() and archivio.stat().st_size > 0:
                salvataggio = archivio.with_name(
                    f"{archivio.stem}-prima-del-ripristino-{datetime.now():%Y-%m-%d-%H%M%S}{archivio.suffix}")
                db.copia_archivio(archivio, salvataggio)
            os.replace(estratto, archivio)
    finally:
        db.dimentica_preparazione()   # l'archivio ripristinato va controllato (e aggiornato) alla prossima apertura
    if preferenze is not None and file_preferenze:
        _unisci_preferenze(Path(file_preferenze), preferenze.decode("utf-8"))
    return scheda, salvataggio


def _unisci_preferenze(file_preferenze: Path, testo: str) -> None:
    nuove = configparser.ConfigParser(interpolation=None)
    nuove.optionxform = str
    nuove.read_string(testo)
    attuali = configparser.ConfigParser(interpolation=None)
    attuali.optionxform = str
    if file_preferenze.exists():
        attuali.read(file_preferenze, encoding="utf-8")
    # le sezioni condivisibili tornano esattamente come nella copia (una sezione assente = valori predefiniti)
    for sezione in attuali.sections():
        if sezione not in SEZIONI_LOCALI:
            attuali.remove_section(sezione)
    for sezione in nuove.sections():
        if sezione in SEZIONI_LOCALI:
            continue
        attuali.add_section(sezione)
        for k, v in nuove.items(sezione):
            attuali.set(sezione, k, v)
    file_preferenze.parent.mkdir(parents=True, exist_ok=True)
    with open(file_preferenze, "w", encoding="utf-8") as f:
        attuali.write(f)


# ------------------------------------------------------------------ copie automatiche

def copie_automatiche(archivio: str | Path) -> list[Path]:
    c = Path(archivio).parent / CARTELLA_COPIE
    return sorted(c.glob("copia-automatica-*.zip")) if c.is_dir() else []


def copia_automatica_se_serve(archivio: str | Path, ultima: datetime | None, file_preferenze=None,
                              ogni_giorni: int = 7, da_tenere: int = 5, adesso: datetime | None = None) -> Path | None:
    """Crea una copia automatica (senza password, nella cartella dei dati) se dall'ultima sono
    passati almeno «ogni_giorni» giorni; tiene solo le ultime «da_tenere»."""
    adesso = adesso or datetime.now()
    archivio = Path(archivio)
    if not archivio.exists():
        return None
    if ultima is not None and timedelta(0) <= adesso - ultima < timedelta(days=ogni_giorni):
        return None   # (un'ultima copia «nel futuro», per un orologio sbagliato, non blocca le copie)
    if archivio.stat().st_size == 0:
        return None   # niente da salvare: una copia vuota sostituirebbe, col tempo, quelle buone
    cartella = archivio.parent / CARTELLA_COPIE
    cartella.mkdir(parents=True, exist_ok=True)
    destinazione = cartella / f"copia-automatica-{adesso:%Y-%m-%d-%H%M%S}.zip"
    crea(destinazione, archivio, file_preferenze)
    for vecchia in copie_automatiche(archivio)[:-da_tenere]:
        try:
            vecchia.unlink()
        except OSError:
            pass
    return destinazione

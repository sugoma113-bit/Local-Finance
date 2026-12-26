"""Aggiornamenti dell'app: controllo della versione più recente, scaricamento verificato del Setup.

Le versioni definitive stanno nella pagina dei rilasci del repository pubblico dell'app; se quel repository
torna privato, l'app guarda il repository pubblico dei soli rilasci (Setup e note). Le versioni di prova
non vengono proposte. Il controllo è una semplice lettura: non viene inviato nessun dato dell'utente, solo
la richiesta della pagina pubblica dei rilasci.

Ogni Setup è accompagnato dalla sua impronta SHA-256: se il file scaricato non corrisponde viene
cancellato e l'aggiornamento non parte.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from .. import NOME_APP, __version__

REPOSITORY = "sugoma113-bit/Local-Finance"
RISERVA = "sugoma113-bit/Local-Finance-rilasci"   # repository dei soli rilasci, se il codice torna privato
API = "https://api.github.com"
PAGINA_RILASCI = f"https://github.com/{REPOSITORY}/releases"
OGNI_ORE = 24  # al massimo un controllo automatico al giorno


class ErroreAggiornamento(RuntimeError):
    """Problema leggibile da mostrare all'utente."""

    previsto = True   # nel registro basta il messaggio, senza la traccia completa


@dataclass
class Rilascio:
    versione: str
    note: str
    pubblicato: str
    url_setup: str
    nome_setup: str
    dimensione: int
    sha256: str | None = None          # impronta, se GitHub la fornisce già
    url_sha256: str | None = None      # oppure il file «.sha256» accanto al Setup
    pagina: str = PAGINA_RILASCI
    extra: dict = field(default_factory=dict)


def _base() -> str:
    """Indirizzo dell'API (nei test punta a un server locale)."""
    return os.environ.get("LOCALFINANCE_RILASCI_API", "").rstrip("/") or API


def numeri_versione(testo: str) -> tuple[int, ...]:
    """«v0.10.2» → (0, 10, 2). Le versioni con suffisso (es. «-prova») contano come precedenti."""
    t = str(testo or "").strip().lstrip("vV")
    m = re.match(r"(\d+(?:\.\d+)*)(.*)", t)
    if not m:
        return (0,)
    numeri = tuple(int(n) for n in m.group(1).split("."))
    numeri = (numeri + (0, 0, 0))[:3]
    return numeri + ((0,) if m.group(2).strip() else (1,))


def piu_recente(candidata: str, attuale: str = __version__) -> bool:
    return numeri_versione(candidata) > numeri_versione(attuale)


def _leggi_json(url: str, timeout: float) -> dict:
    richiesta = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{NOME_APP.replace(' ', '')}/{__version__}",
    })
    try:
        with urllib.request.urlopen(richiesta, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise ErroreAggiornamento("Non ci sono ancora versioni pubblicate.") from e
        if e.code in (403, 429):
            raise ErroreAggiornamento("GitHub ha limitato le richieste: riprova tra un'ora.") from e
        raise ErroreAggiornamento(f"GitHub ha risposto con un errore ({e.code}).") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        from finanza.fonti.http import errore_di_rete
        raise ErroreAggiornamento(str(errore_di_rete("GitHub", e))) from e
    except ValueError as e:
        raise ErroreAggiornamento("Risposta non valida da GitHub.") from e


def ultimo_rilascio(timeout: float = 15) -> Rilascio:
    """L'ultima versione pubblicata (le versioni di prova sono escluse da GitHub in «latest»)."""
    try:
        dati = _leggi_json(f"{_base()}/repos/{REPOSITORY}/releases/latest", timeout)
    except ErroreAggiornamento as e:
        if "Non ci sono ancora" not in str(e):
            raise
        dati = _leggi_json(f"{_base()}/repos/{RISERVA}/releases/latest", timeout)
    try:
        return _rilascio_da(dati)
    except (AttributeError, KeyError, TypeError, ValueError) as e:
        raise ErroreAggiornamento("Risposta non valida da GitHub.") from e


def _rilascio_da(dati: dict) -> Rilascio:
    if not isinstance(dati, dict):
        raise ValueError("non è un oggetto")
    if dati.get("prerelease") or dati.get("draft"):
        raise ErroreAggiornamento("Non ci sono ancora versioni pubblicate.")
    assets = [a for a in (dati.get("assets") or []) if isinstance(a, dict)]
    setup = next((a for a in assets if re.match(r"LocalFinance-Setup-.*\.exe$", str(a.get("name", "")))), None)
    if setup is None or not str(setup.get("browser_download_url", "")).startswith(("https://", "http://")):
        raise ErroreAggiornamento("La versione pubblicata non contiene il Setup.")
    sha = None
    digest = str(setup.get("digest") or "")
    if digest.lower().startswith("sha256:"):
        sha = digest.split(":", 1)[1].strip().lower()
    accanto = next((a for a in assets if a.get("name") == setup["name"] + ".sha256"), None)
    return Rilascio(
        versione=str(dati.get("tag_name") or "").lstrip("vV"),
        note=str(dati.get("body") or "").strip(),
        pubblicato=str(dati.get("published_at") or "")[:10],
        url_setup=setup["browser_download_url"],
        nome_setup=setup["name"],
        dimensione=int(setup.get("size") or 0),
        sha256=sha,
        url_sha256=accanto["browser_download_url"] if accanto else None,
        pagina=str(dati.get("html_url") or PAGINA_RILASCI),
    )


def controlla(timeout: float = 15) -> Rilascio | None:
    """La versione da proporre, o None se l'app è già aggiornata. Mai una versione di prova («0.18.0-prova»)."""
    r = ultimo_rilascio(timeout)
    if not re.fullmatch(r"\d+(\.\d+){1,3}", r.versione or ""):
        return None
    return r if piu_recente(r.versione) else None


def e_ora_di_controllare(ultimo: datetime | None, adesso: datetime | None = None) -> bool:
    adesso = adesso or datetime.now()
    return ultimo is None or adesso - ultimo >= timedelta(hours=OGNI_ORE) or ultimo > adesso


def _impronta(file: Path) -> str:
    h = hashlib.sha256()
    with open(file, "rb") as f:
        for blocco in iter(lambda: f.read(1 << 20), b""):
            h.update(blocco)
    return h.hexdigest()


def _scarica_testo(url: str, timeout: float) -> str:
    r = urllib.request.Request(url, headers={"User-Agent": f"LocalFinance/{__version__}"})
    try:
        with urllib.request.urlopen(r, timeout=timeout) as risposta:
            return risposta.read(4096).decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ErroreAggiornamento("Non riesco a scaricare l'impronta del Setup.") from e


def impronta_attesa(r: Rilascio, timeout: float = 15) -> str:
    if r.sha256:
        return r.sha256
    if r.url_sha256:
        m = re.search(r"\b([0-9a-fA-F]{64})\b", _scarica_testo(r.url_sha256, timeout))
        if m:
            return m.group(1).lower()
    raise ErroreAggiornamento("Manca l'impronta di controllo del Setup: per sicurezza non lo installo.")


def cartella_scaricamenti() -> Path:
    c = Path(tempfile.gettempdir()) / "LocalFinance-aggiornamenti"
    c.mkdir(parents=True, exist_ok=True)
    return c


def scarica(r: Rilascio, cartella: Path | None = None, avanzamento=None, annullato=None,
            timeout: float = 30) -> Path:
    """Scarica il Setup e ne verifica l'impronta. Restituisce il percorso del file verificato."""
    attesa = impronta_attesa(r, timeout)
    cartella = Path(cartella or cartella_scaricamenti())
    destinazione = cartella / r.nome_setup
    parziale = destinazione.with_name(destinazione.name + ".parziale")
    richiesta = urllib.request.Request(r.url_setup, headers={"User-Agent": f"LocalFinance/{__version__}"})
    try:
        with urllib.request.urlopen(richiesta, timeout=timeout) as risposta, open(parziale, "wb") as f:
            totale = int(risposta.headers.get("Content-Length") or r.dimensione or 0)
            fatti = 0
            while True:
                if annullato and annullato():
                    raise ErroreAggiornamento("Scaricamento annullato.")
                blocco = risposta.read(1 << 16)
                if not blocco:
                    break
                f.write(blocco)
                fatti += len(blocco)
                if avanzamento:
                    avanzamento(fatti, totale, "Scarico la nuova versione…")
    except ErroreAggiornamento:
        parziale.unlink(missing_ok=True)
        raise
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        parziale.unlink(missing_ok=True)
        raise ErroreAggiornamento("Scaricamento interrotto: controlla la connessione e riprova.") from e
    if _impronta(parziale) != attesa:
        parziale.unlink(missing_ok=True)
        raise ErroreAggiornamento("Il file scaricato non corrisponde all'impronta di controllo: l'ho cancellato. "
                                  "Riprova più tardi.")
    parziale.replace(destinazione)
    return destinazione


def avvia_setup(setup: Path) -> None:
    """Avvia il Setup e lascia che chiuda l'app. Il Setup installa nella stessa cartella di prima,
    mostra solo l'avanzamento e alla fine riapre Local Finance."""
    if sys.platform != "win32":
        raise ErroreAggiornamento("L'aggiornamento automatico funziona solo su Windows.")
    argomenti = [str(setup), "/SILENT", "/SP-", "/NOCANCEL", "/NORESTART", "/CLOSEAPPLICATIONS", "/RIAVVIA=1"]
    subprocess.Popen(argomenti, close_fds=True,
                     creationflags=getattr(subprocess, "DETACHED_PROCESS", 0)
                     | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))


def nome_copia_prima(versione: str, adesso: datetime | None = None) -> str:
    adesso = adesso or datetime.now()
    return f"prima-di-aggiornare-a-{versione}-{adesso:%Y-%m-%d-%H%M%S}.zip"

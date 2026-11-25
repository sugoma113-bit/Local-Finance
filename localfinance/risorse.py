"""Accesso a icone e file dell'app, sia da sorgente sia dal programma installato (PyInstaller)."""

from __future__ import annotations

import sys
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer


def cartella_risorse() -> Path:
    """Cartella `risorse`: accanto al codice, oppure dentro il pacchetto installato."""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / "localfinance" / "risorse"
    return Path(__file__).resolve().parent / "risorse"


def percorso(*parti: str) -> Path:
    return cartella_risorse().joinpath(*parti)


@lru_cache(maxsize=64)
def _svg(nome: str) -> str:
    return percorso("icone", f"{nome}.svg").read_text(encoding="utf-8")


def pixmap_icona(nome: str, colore: str, lato: int, scala: float = 1.0) -> QPixmap:
    """Disegna l'icona Tabler `nome` nel colore indicato (le icone usano «currentColor»)."""
    svg = _svg(nome).replace("currentColor", colore)
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    fisici = max(1, int(round(lato * scala)))
    pix = QPixmap(fisici, fisici)
    pix.fill(Qt.GlobalColor.transparent)
    pittore = QPainter(pix)
    pittore.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(pittore, QRectF(0, 0, fisici, fisici))
    pittore.end()
    pix.setDevicePixelRatio(scala)
    return pix


def icona(nome: str, colore: str, colore_attivo: str | None = None, lato: int = 22) -> QIcon:
    """QIcon in due stati: normale e selezionato (per i pulsanti attivabili)."""
    ic = QIcon()
    for scala in (1.0, 2.0):
        ic.addPixmap(pixmap_icona(nome, colore, lato, scala), QIcon.Mode.Normal, QIcon.State.Off)
        ic.addPixmap(pixmap_icona(nome, colore_attivo or colore, lato, scala), QIcon.Mode.Normal, QIcon.State.On)
    return ic


def icona_app() -> QIcon:
    ic = QIcon()
    for nome in ("app.ico", "app.png"):
        p = percorso(nome)
        if p.exists():
            ic.addFile(str(p))
    return ic


LATO_ICONA = QSize(22, 22)


def file_icona_colorata(nome: str, colore: str) -> str:
    """Salva l'icona già colorata in una cartella temporanea e ne restituisce il percorso (con «/»),
    per i fogli di stile che vogliono un file (frecce dei campi numerici e delle tendine)."""
    import tempfile

    cartella = Path(tempfile.gettempdir()) / "LocalFinance-icone"
    cartella.mkdir(parents=True, exist_ok=True)
    file = cartella / f"{nome}-{colore.lstrip('#').lower()}.svg"
    if not file.exists():
        file.write_text(_svg(nome).replace("currentColor", colore), encoding="utf-8")
    return file.as_posix()

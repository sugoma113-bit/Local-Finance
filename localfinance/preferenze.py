"""Preferenze dell'interfaccia (tema, menu, finestra), ricordate tra un avvio e l'altro.

Sono salvate in un piccolo file INI nella cartella dell'utente (su Windows in %APPDATA%).
I dati finanziari non stanno qui: hanno un archivio a parte (tappa 2).
"""

from __future__ import annotations

import os

from PySide6.QtCore import QByteArray, QSettings

from . import ORGANIZZAZIONE
from .temi import TEMA_PREDEFINITO, TEMI

LARGHEZZA_MENU_MIN = 180
LARGHEZZA_MENU_MAX = 360
LARGHEZZA_MENU_PREDEFINITA = 240


def limita_larghezza(valore) -> int:
    try:
        n = int(valore)
    except (TypeError, ValueError):
        return LARGHEZZA_MENU_PREDEFINITA
    return max(LARGHEZZA_MENU_MIN, min(LARGHEZZA_MENU_MAX, n))


class Preferenze:
    """Lettura e scrittura delle preferenze; la variabile LOCALFINANCE_PREFERENZE indica un file diverso (test)."""

    def __init__(self, percorso: str | None = None):
        percorso = percorso or os.environ.get("LOCALFINANCE_PREFERENZE")
        if percorso:
            self._s = QSettings(percorso, QSettings.Format.IniFormat)
        else:
            self._s = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, ORGANIZZAZIONE, "LocalFinance")

    @property
    def file(self) -> str:
        return self._s.fileName()

    # tema
    @property
    def tema(self) -> str:
        valore = str(self._s.value("aspetto/tema", TEMA_PREDEFINITO))
        return valore if valore in TEMI else TEMA_PREDEFINITO

    @tema.setter
    def tema(self, chiave: str) -> None:
        self._s.setValue("aspetto/tema", chiave if chiave in TEMI else TEMA_PREDEFINITO)

    # menu
    @property
    def menu_fisso(self) -> bool:
        return str(self._s.value("menu/fisso", "false")).lower() in ("true", "1")

    @menu_fisso.setter
    def menu_fisso(self, valore: bool) -> None:
        self._s.setValue("menu/fisso", "true" if valore else "false")

    @property
    def larghezza_menu(self) -> int:
        return limita_larghezza(self._s.value("menu/larghezza", LARGHEZZA_MENU_PREDEFINITA))

    @larghezza_menu.setter
    def larghezza_menu(self, valore: int) -> None:
        self._s.setValue("menu/larghezza", limita_larghezza(valore))

    # finestra
    @property
    def sezione(self) -> str:
        return str(self._s.value("finestra/sezione", "panoramica"))

    @sezione.setter
    def sezione(self, chiave: str) -> None:
        self._s.setValue("finestra/sezione", chiave)

    @property
    def geometria(self) -> QByteArray | None:
        valore = self._s.value("finestra/geometria")
        return valore if isinstance(valore, QByteArray) and not valore.isEmpty() else None

    @geometria.setter
    def geometria(self, valore: QByteArray) -> None:
        self._s.setValue("finestra/geometria", valore)

    def salva(self) -> None:
        self._s.sync()

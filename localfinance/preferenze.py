"""Preferenze dell'interfaccia (aspetto, menu, finestra, cartelle), ricordate tra un avvio e l'altro.

Sono salvate in un piccolo file INI nella cartella dell'utente (su Windows in %APPDATA%).
I dati finanziari non stanno qui: sono nell'archivio, nella cartella dei dati.
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QByteArray, QSettings

from . import ORGANIZZAZIONE
from .temi import (
    CHIAVI_TEMA,
    COLORE_PREDEFINITO,
    SCALE_TESTO,
    SFONDI,
    SFONDO_PREDEFINITO,
    TEMA_PREDEFINITO,
    TESTO_PREDEFINITO,
    valido,
)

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
        return valore if valore in CHIAVI_TEMA else TEMA_PREDEFINITO

    @tema.setter
    def tema(self, chiave: str) -> None:
        self._s.setValue("aspetto/tema", chiave if chiave in CHIAVI_TEMA else TEMA_PREDEFINITO)

    @property
    def colore_personalizzato(self) -> str:
        v = str(self._s.value("aspetto/colore", COLORE_PREDEFINITO))
        return v.upper() if valido(v) else COLORE_PREDEFINITO

    @colore_personalizzato.setter
    def colore_personalizzato(self, v: str) -> None:
        self._s.setValue("aspetto/colore", v.upper() if valido(v) else COLORE_PREDEFINITO)

    @property
    def sfondo_personalizzato(self) -> str:
        v = str(self._s.value("aspetto/sfondo", SFONDO_PREDEFINITO))
        return v if v in SFONDI else SFONDO_PREDEFINITO

    @sfondo_personalizzato.setter
    def sfondo_personalizzato(self, v: str) -> None:
        self._s.setValue("aspetto/sfondo", v if v in SFONDI else SFONDO_PREDEFINITO)

    @property
    def daltonici(self) -> bool:
        return self._bool("aspetto/daltonici", False)

    @daltonici.setter
    def daltonici(self, v: bool) -> None:
        self._s.setValue("aspetto/daltonici", "true" if v else "false")

    @property
    def dimensione_testo(self) -> str:
        v = str(self._s.value("aspetto/testo", TESTO_PREDEFINITO))
        return v if v in SCALE_TESTO else TESTO_PREDEFINITO

    @dimensione_testo.setter
    def dimensione_testo(self, v: str) -> None:
        self._s.setValue("aspetto/testo", v if v in SCALE_TESTO else TESTO_PREDEFINITO)

    def ripristina_aspetto(self) -> None:
        for k in ("tema", "colore", "sfondo", "daltonici", "testo"):
            self._s.remove(f"aspetto/{k}")

    # cartelle
    def _percorso(self, chiave: str) -> Path | None:
        v = self._s.value(chiave)
        return Path(str(v)) if v not in (None, "") else None

    @property
    def cartella_dati(self) -> Path | None:
        return self._percorso("dati/cartella")

    @cartella_dati.setter
    def cartella_dati(self, v) -> None:
        self._s.setValue("dati/cartella", str(v) if v else "")

    @property
    def cartella_esportazioni(self) -> Path | None:
        """Cartella fissa per esportazioni e copie: se c'è, si salva lì senza chiedere."""
        return self._percorso("esportazioni/predefinita")

    @cartella_esportazioni.setter
    def cartella_esportazioni(self, v) -> None:
        self._s.setValue("esportazioni/predefinita", str(v) if v else "")

    @property
    def ultima_cartella(self) -> Path | None:
        return self._percorso("esportazioni/ultima")

    @ultima_cartella.setter
    def ultima_cartella(self, v) -> None:
        self._s.setValue("esportazioni/ultima", str(v) if v else "")

    # copie automatiche
    @property
    def copie_automatiche(self) -> bool:
        return self._bool("copie/automatiche", True)

    @copie_automatiche.setter
    def copie_automatiche(self, v: bool) -> None:
        self._s.setValue("copie/automatiche", "true" if v else "false")

    @property
    def ultima_copia_automatica(self) -> datetime | None:
        v = self._s.value("copie/ultima")
        try:
            return datetime.fromisoformat(str(v)) if v else None
        except ValueError:
            return None

    @ultima_copia_automatica.setter
    def ultima_copia_automatica(self, v: datetime | None) -> None:
        self._s.setValue("copie/ultima", v.isoformat(timespec="seconds") if v else "")

    # primo avvio e aggiornamenti
    @property
    def primo_avvio_fatto(self) -> bool:
        return self._bool("avvio/fatto", False)

    @primo_avvio_fatto.setter
    def primo_avvio_fatto(self, v: bool) -> None:
        self._s.setValue("avvio/fatto", "true" if v else "false")

    @property
    def ultima_versione_vista(self) -> str:
        return str(self._s.value("avvio/versione", "") or "")

    @ultima_versione_vista.setter
    def ultima_versione_vista(self, v: str) -> None:
        self._s.setValue("avvio/versione", str(v or ""))

    @property
    def controlla_aggiornamenti(self) -> bool:
        return self._bool("aggiornamenti/controlla", False)

    @controlla_aggiornamenti.setter
    def controlla_aggiornamenti(self, v: bool) -> None:
        self._s.setValue("aggiornamenti/controlla", "true" if v else "false")

    @property
    def aggiornamenti_scelti(self) -> bool:
        """True se l'utente ha già deciso (sì o no) sul controllo automatico."""
        return self._s.value("aggiornamenti/controlla") not in (None, "")

    @property
    def ultimo_controllo_aggiornamenti(self) -> datetime | None:
        v = self._s.value("aggiornamenti/ultimo")
        try:
            return datetime.fromisoformat(str(v)) if v else None
        except ValueError:
            return None

    @ultimo_controllo_aggiornamenti.setter
    def ultimo_controllo_aggiornamenti(self, v: datetime | None) -> None:
        self._s.setValue("aggiornamenti/ultimo", v.isoformat(timespec="seconds") if v else "")

    @property
    def versione_saltata(self) -> str:
        return str(self._s.value("aggiornamenti/saltata", "") or "")

    @versione_saltata.setter
    def versione_saltata(self, v: str) -> None:
        self._s.setValue("aggiornamenti/saltata", str(v or ""))

    # tasse e commissioni (regole con data di validità)
    @property
    def regole_fiscali(self) -> list:
        from finanza import fiscale
        return fiscale.da_testo(str(self._s.value("fiscale/regole", "") or ""))

    @regole_fiscali.setter
    def regole_fiscali(self, regole: list) -> None:
        from finanza import fiscale
        self._s.setValue("fiscale/regole", fiscale.a_testo(regole))

    @property
    def capitale_ipotetico(self) -> float:
        try:
            v = float(self._s.value("fiscale/capitale", 1000))
        except (TypeError, ValueError):
            v = 1000.0
        return v if v > 0 else 1000.0

    @capitale_ipotetico.setter
    def capitale_ipotetico(self, v: float) -> None:
        self._s.setValue("fiscale/capitale", float(v))

    # valori liberi (per esempio le scelte della sezione Analisi)
    def valore(self, chiave: str, predefinito=None):
        v = self._s.value(chiave)
        return predefinito if v is None or v == "" else v

    def scrivi(self, chiave: str, valore) -> None:
        self._s.setValue(chiave, valore)

    def booleano(self, chiave: str, predefinito: bool = False) -> bool:
        return self._bool(chiave, predefinito)

    def _bool(self, chiave: str, predefinito: bool) -> bool:
        v = self._s.value(chiave)
        if v is None or v == "":
            return predefinito
        return str(v).lower() in ("true", "1")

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
        """Scrive su disco e rilegge eventuali modifiche fatte da fuori (per esempio un ripristino)."""
        self._s.sync()

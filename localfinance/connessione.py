"""Controllo leggero della connessione: prova ad aprire un collegamento con il sito dati della BCE.

Non invia nessun dato: apre e chiude la connessione. Gira in sottofondo, senza bloccare la finestra.
"""

from __future__ import annotations

import socket

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Signal

HOST_PROVA = ("data-api.ecb.europa.eu", 443)
INTERVALLO_MS = 60_000


def verifica_connessione(timeout: float = 3.0) -> bool:
    try:
        with socket.create_connection(HOST_PROVA, timeout=timeout):
            return True
    except OSError:
        return False


class _Segnali(QObject):
    esito = Signal(bool)


class _Prova(QRunnable):
    def __init__(self, segnali: _Segnali, funzione):
        super().__init__()
        self._segnali = segnali
        self._funzione = funzione

    def run(self) -> None:
        try:
            ok = bool(self._funzione())
        except Exception:
            ok = False
        try:
            self._segnali.esito.emit(ok)
        except RuntimeError:  # finestra già chiusa
            pass


class ControlloConnessione(QObject):
    """Emette `stato(bool)` all'avvio e poi ogni minuto."""

    stato = Signal(bool)

    def __init__(self, parent=None, funzione=None, intervallo_ms: int = INTERVALLO_MS):
        super().__init__(parent)
        self._funzione = funzione or verifica_connessione
        self._segnali = _Segnali(self)
        self._segnali.esito.connect(self.stato.emit)
        self._timer = QTimer(self)
        self._timer.setInterval(intervallo_ms)
        self._timer.timeout.connect(self.verifica)

    def avvia(self, ritardo_ms: int = 300) -> None:
        QTimer.singleShot(ritardo_ms, self.verifica)
        self._timer.start()

    def ferma(self) -> None:
        self._timer.stop()

    def verifica(self) -> None:
        QThreadPool.globalInstance().start(_Prova(self._segnali, self._funzione))

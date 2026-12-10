"""Lavori lunghi (scaricamenti) in un thread separato, così la finestra non si blocca."""

from __future__ import annotations

import logging
import threading

from PySide6.QtCore import QThread, Signal

log = logging.getLogger(__name__)


class Lavoro(QThread):
    """Esegue funzione(*args, avanzamento=..., annullato=..., **kwargs) se la funzione li accetta.

    Segnali: avanzamento(fatti, totale, testo), finito(risultato), errore(messaggio)."""

    avanzamento = Signal(int, int, str)
    finito = Signal(object)
    errore = Signal(str)

    def __init__(self, funzione, *args, con_avanzamento: bool = False, parent=None, **kwargs):
        super().__init__(parent)
        self._funzione = funzione
        self._args = args
        self._kwargs = kwargs
        self._con_avanzamento = con_avanzamento
        self._stop = threading.Event()

    def annulla(self) -> None:
        self._stop.set()

    @property
    def annullato(self) -> bool:
        return self._stop.is_set()

    def run(self) -> None:
        try:
            kwargs = dict(self._kwargs)
            if self._con_avanzamento:
                kwargs["avanzamento"] = lambda i, n, testo="": self.avanzamento.emit(int(i), int(n), str(testo))
                kwargs["annullato"] = self._stop.is_set
            risultato = self._funzione(*self._args, **kwargs)
        except Exception as e:  # il messaggio va all'interfaccia, il dettaglio al registro
            if getattr(e, "previsto", False):
                log.info("Lavoro non riuscito: %s", e)
            else:
                log.exception("Lavoro non riuscito")
            self.errore.emit(str(e) or e.__class__.__name__)
            return
        self.finito.emit(risultato)

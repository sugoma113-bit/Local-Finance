"""Lavori lunghi (scaricamenti) in un thread separato, così la finestra non si blocca."""

from __future__ import annotations

import atexit
import logging
import os
import threading
import time

from PySide6.QtCore import QThread, Signal

log = logging.getLogger(__name__)


class Lavoro(QThread):
    """Esegue funzione(*args, avanzamento=..., annullato=..., **kwargs) se la funzione li accetta.

    Segnali: avanzamento(fatti, totale, testo), finito(risultato), errore(messaggio)."""

    avanzamento = Signal(int, int, str)
    finito = Signal(object)
    errore = Signal(str)

    _attivi: set[Lavoro] = set()       # lavori avviati e non ancora finiti
    _trattenuti: list[Lavoro] = []     # lavori bloccati (per esempio nella rete) alla chiusura dell'app

    def __init__(self, funzione, *args, con_avanzamento: bool = False, parent=None, **kwargs):
        super().__init__(parent)
        self._funzione = funzione
        self._args = args
        self._kwargs = kwargs
        self._con_avanzamento = con_avanzamento
        self._stop = threading.Event()

    def start(self, *args) -> None:
        Lavoro._attivi.add(self)
        super().start(*args)

    @classmethod
    def attivi(cls) -> list[Lavoro]:
        """I lavori ancora in corso (quelli finiti escono da soli dall'elenco)."""
        for lavoro in list(cls._attivi):
            try:
                if not lavoro.isRunning():
                    cls._attivi.discard(lavoro)
            except RuntimeError:   # oggetto Qt già distrutto
                cls._attivi.discard(lavoro)
        return list(cls._attivi)

    @classmethod
    def ferma_tutti(cls, attesa_ms: int = 5000) -> bool:
        """Chiede a tutti i lavori di fermarsi e li aspetta (al massimo «attesa_ms» in tutto).

        Un lavoro che non si ferma in tempo (per esempio una richiesta di rete appesa) viene staccato
        dalla finestra e tenuto vivo fino alla fine del processo: distruggere un thread ancora attivo
        farebbe chiudere l'app con un errore. Ritorna True se si sono fermati tutti."""
        lavori = cls.attivi()
        for lavoro in lavori:
            lavoro.annulla()
        scadenza = time.monotonic() + attesa_ms / 1000
        tutti = True
        for lavoro in lavori:
            # i lavori che leggono soltanto (l'Assistente che aspetta Ollama) si staccano subito: nessun dato da
            # salvare, inutile far aspettare la chiusura
            resta = 0 if getattr(lavoro, "solo_lettura", False) else max(0, int((scadenza - time.monotonic()) * 1000))
            if not lavoro.wait(resta):
                tutti = False
                lavoro.setParent(None)
                cls._trattenuti.append(lavoro)
                log.warning("Lavoro ancora in corso alla chiusura: %s", getattr(lavoro._funzione, "__name__", lavoro))
            cls._attivi.discard(lavoro)
        return tutti

    @classmethod
    def trattenuti_vivi(cls) -> bool:
        """True se un lavoro staccato alla chiusura è ancora in esecuzione."""
        vivi = False
        for lavoro in cls._trattenuti:
            try:
                vivi = vivi or lavoro.isRunning()
            except RuntimeError:
                pass
        return vivi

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


@atexit.register
def _alla_fine() -> None:
    """Se alla fine del programma un lavoro trattenuto è ancora bloccato (per esempio nella rete),
    si esce senza distruggerlo: altrimenti Qt chiuderebbe l'app con un errore («QThread: Destroyed
    while thread is still running»). I dati sono già salvati: il lavoro faceva solo uno scaricamento."""
    scadenza = time.monotonic() + 3
    for lavoro in list(Lavoro._trattenuti):
        try:
            lavoro.wait(max(0, int((scadenza - time.monotonic()) * 1000)))
            if lavoro.isRunning():
                logging.shutdown()
                os._exit(0)
        except RuntimeError:
            pass

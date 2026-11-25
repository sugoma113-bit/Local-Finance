"""Una sola finestra aperta alla volta: se l'app è già in esecuzione, la seconda apertura porta in
primo piano la prima e si chiude (due copie aperte potrebbero scrivere insieme nell'archivio)."""

from __future__ import annotations

import getpass
import re

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket


def nome_canale() -> str:
    try:
        utente = getpass.getuser()
    except Exception:
        utente = "utente"
    return "LocalFinance-" + re.sub(r"[^A-Za-z0-9_-]", "_", utente)


def avvisa_istanza_attiva(nome: str | None = None, attesa_ms: int = 500) -> bool:
    """True se un'altra istanza risponde (e le chiede di mostrarsi)."""
    s = QLocalSocket()
    s.connectToServer(nome or nome_canale())
    if not s.waitForConnected(attesa_ms):
        return False
    s.write(b"mostra\n")
    s.flush()
    s.waitForBytesWritten(attesa_ms)
    s.disconnectFromServer()
    if s.state() != QLocalSocket.LocalSocketState.UnconnectedState:
        s.waitForDisconnected(attesa_ms)
    return True


class Istanza(QObject):
    richiestaMostra = Signal()

    def __init__(self, nome: str | None = None, parent: QObject | None = None):
        super().__init__(parent)
        self.nome = nome or nome_canale()
        self.server = QLocalServer(self)
        self.server.newConnection.connect(self._nuova)

    def avvia(self) -> bool:
        if self.server.listen(self.nome):
            return True
        # canale rimasto da una chiusura anomala
        QLocalServer.removeServer(self.nome)
        return self.server.listen(self.nome)

    def _nuova(self) -> None:
        # ogni collegamento è una richiesta di mostrarsi: non serve leggere il messaggio, che con le
        # «named pipe» di Windows può andare perso se l'altra parte si scollega subito
        while self.server.hasPendingConnections():
            c = self.server.nextPendingConnection()
            c.disconnected.connect(c.deleteLater)
            self.richiestaMostra.emit()

    def chiudi(self) -> None:
        self.server.close()

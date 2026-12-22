"""Finestre degli aggiornamenti: versione nuova disponibile, scaricamento, novità dopo l'aggiornamento."""

from __future__ import annotations

import logging
from datetime import datetime
from html import escape
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
)

from finanza import db

from . import NOME_APP, __version__
from .aiuto import novita_dopo
from .lavori import Lavoro
from .servizi import aggiornamenti as agg
from .servizi import cartella as srv_cartella
from .servizi import copie as srv_copie

log = logging.getLogger(__name__)


def _mb(n: int) -> str:
    return f"{n / 1_048_576:.0f} MB" if n else ""


def copia_prima_di_aggiornare(versione: str, file_preferenze=None) -> str | None:
    """Copia di sicurezza dell'archivio nella cartella delle copie automatiche (se l'archivio esiste)."""
    archivio = db.percorso_db()
    if not archivio.exists():
        return None
    cartella = archivio.parent / srv_cartella.CARTELLA_COPIE
    cartella.mkdir(parents=True, exist_ok=True)
    destinazione = cartella / agg.nome_copia_prima(versione)
    srv_copie.crea(destinazione, archivio, file_preferenze)
    return str(destinazione)


class DialogoAggiornamento(QDialog):
    """Mostra la versione nuova con le note; «Aggiorna ora» scarica, verifica, fa la copia e avvia il Setup."""

    def __init__(self, rilascio: agg.Rilascio, preferenze=None, parent=None, installa=None, scarica=None):
        super().__init__(parent)
        self.rilascio = rilascio
        self.preferenze = preferenze
        self._installa = installa or agg.avvia_setup
        self._scarica = scarica or agg.scarica
        self._lavoro: Lavoro | None = None
        self.esito: str | None = None  # "installato", "dopo", "saltata"
        self._annullato = False
        self.setWindowTitle("Nuova versione disponibile")
        self.setMinimumSize(560, 460)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 18)
        lay.setSpacing(12)
        titolo = QLabel(f"È disponibile {NOME_APP} {escape(rilascio.versione)}")
        titolo.setObjectName("titoloPagina")
        lay.addWidget(titolo)
        dettagli = [f"Tu hai la versione {__version__}"]
        if rilascio.pubblicato:
            dettagli.append("pubblicata il " + datetime.fromisoformat(rilascio.pubblicato).strftime("%d/%m/%Y"))
        if rilascio.dimensione:
            dettagli.append("Setup di " + _mb(rilascio.dimensione))
        sotto = QLabel(" · ".join(dettagli))
        sotto.setObjectName("testoSecondario")
        lay.addWidget(sotto)
        self.note = QTextBrowser()
        self.note.setOpenExternalLinks(True)
        self.note.setMarkdown(rilascio.note or "Nessuna nota per questa versione.")
        lay.addWidget(self.note, 1)
        spiegazione = QLabel("«Aggiorna ora» scarica il Setup, controlla che il file sia integro, fa una copia di "
                             "sicurezza dei tuoi dati e installa. L'app si chiude e si riapre da sola.")
        spiegazione.setWordWrap(True)
        spiegazione.setObjectName("testoSecondario")
        lay.addWidget(spiegazione)
        self.barra = QProgressBar()
        self.barra.setVisible(False)
        lay.addWidget(self.barra)
        self.messaggio = QLabel("")
        self.messaggio.setWordWrap(True)
        self.messaggio.setVisible(False)
        lay.addWidget(self.messaggio)
        riga = QHBoxLayout()
        self.salta = QPushButton("Salta questa versione")
        self.salta.clicked.connect(self._salta)
        self.dopo = QPushButton("Più tardi")
        self.dopo.clicked.connect(self._dopo)
        self.aggiorna = QPushButton("Aggiorna ora")
        self.aggiorna.setObjectName("principale")
        self.aggiorna.setDefault(True)
        self.aggiorna.clicked.connect(self.avvia)
        riga.addWidget(self.salta)
        riga.addStretch(1)
        riga.addWidget(self.dopo)
        riga.addWidget(self.aggiorna)
        lay.addLayout(riga)

    def _salta(self) -> None:
        if self.preferenze is not None:
            self.preferenze.versione_saltata = self.rilascio.versione
            self.preferenze.salva()
        self.esito = "saltata"
        self.reject()

    def _dopo(self) -> None:
        if self._lavoro is not None:
            self._annullato = True
            self._lavoro.annulla()
            return
        self.esito = "dopo"
        self.reject()

    def reject(self) -> None:
        """Esc e la X valgono come «Annulla»: lo scaricamento si ferma e il Setup non parte."""
        self._annullato = True
        if self._lavoro is not None:
            self._lavoro.annulla()
            self._lavoro.wait(5000)
            self._lavoro = None
        if self.esito is None:
            self.esito = "dopo"
        super().reject()

    def avvia(self) -> None:
        self._annullato = False   # anche per «Riprova» dopo un errore
        self.aggiorna.setEnabled(False)
        self.salta.setEnabled(False)
        self.dopo.setText("Annulla")
        self.barra.setVisible(True)
        self.barra.setRange(0, 0)
        self._mostra("Scarico la nuova versione…")
        self._lavoro = Lavoro(self._scarica, self.rilascio, con_avanzamento=True, parent=self)
        self._lavoro.avanzamento.connect(self._avanzamento)
        self._lavoro.finito.connect(self._scaricato)
        self._lavoro.errore.connect(self._errore)
        self._lavoro.start()

    def _avanzamento(self, fatti: int, totale: int, _testo: str) -> None:
        if totale > 0:
            self.barra.setRange(0, 1000)
            self.barra.setValue(int(fatti * 1000 / totale))
            self._mostra(f"Scarico la nuova versione… {_mb(fatti)} di {_mb(totale)}")

    def _scaricato(self, setup) -> None:
        if self._annullato:   # annullato con Esc mentre finiva lo scaricamento
            log.info("Aggiornamento annullato dall'utente: il Setup non viene avviato")
            try:
                Path(setup).unlink(missing_ok=True)
            except (OSError, TypeError):
                pass
            return
        self._lavoro = None
        self.barra.setRange(0, 0)
        self._mostra("File verificato. Faccio la copia di sicurezza dei tuoi dati…")
        QApplication.processEvents()
        if self._annullato:
            return
        try:
            copia = copia_prima_di_aggiornare(self.rilascio.versione,
                                              self.preferenze.file if self.preferenze is not None else None)
            log.info("Copia prima dell'aggiornamento: %s", copia)
            self._mostra("Avvio l'installazione: l'app si chiude e si riapre da sola.")
            QApplication.processEvents()
            if self._annullato:   # annullato durante la copia di sicurezza
                log.info("Aggiornamento annullato prima di avviare il Setup")
                return
            self._installa(setup)
        except Exception as e:  # nessuna installazione a metà: si resta sulla versione attuale
            log.exception("Aggiornamento non avviato")
            self._errore(f"Aggiornamento non avviato: {e}")
            return
        self.esito = "installato"
        self.accept()

    def _errore(self, messaggio: str) -> None:
        self._lavoro = None
        self.barra.setVisible(False)
        self._mostra(f"<b>{escape(messaggio)}</b><br>La versione attuale resta com'è. Puoi anche scaricare il "
                     f"Setup a mano dalla <a href='{escape(self.rilascio.pagina)}'>pagina delle versioni</a>.")
        self.messaggio.setTextFormat(Qt.TextFormat.RichText)
        self.messaggio.setOpenExternalLinks(True)
        self.aggiorna.setEnabled(True)
        self.aggiorna.setText("Riprova")
        self.salta.setEnabled(True)
        self.dopo.setText("Più tardi")

    def _mostra(self, testo: str) -> None:
        self.messaggio.setText(testo)
        self.messaggio.setVisible(True)

    def closeEvent(self, evento) -> None:
        self._annullato = True   # la X vale come «Annulla» (QDialog chiama reject, che aspetta lo scaricamento)
        if self._lavoro is not None:
            self._lavoro.annulla()
        super().closeEvent(evento)


class DialogoNovita(QDialog):
    """Dopo un aggiornamento: cosa c'è di nuovo; chiede degli aggiornamenti automatici se non è mai stato scelto."""

    def __init__(self, versione_vista: str, chiedi_aggiornamenti: bool = False, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Cosa c'è di nuovo")
        self.setMinimumSize(520, 380)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 18)
        lay.setSpacing(12)
        t = QLabel(f"{NOME_APP} è stato aggiornato alla versione {__version__}")
        t.setObjectName("titoloPagina")
        t.setWordWrap(True)
        lay.addWidget(t)
        voci = novita_dopo(versione_vista, __version__)
        html = "".join(f"<p><b>Versione {escape(v)}</b></p><ul>"
                       + "".join(f"<li>{escape(p)}</li>" for p in punti) + "</ul>" for v, punti in voci)
        testo = QTextBrowser()
        testo.setHtml(html or "<p>Correzioni e miglioramenti.</p>")
        lay.addWidget(testo, 1)
        self.casella_aggiornamenti = QCheckBox("Controlla all'avvio se c'è una nuova versione")
        self.casella_aggiornamenti.setChecked(True)
        self.casella_aggiornamenti.setVisible(chiedi_aggiornamenti)
        lay.addWidget(self.casella_aggiornamenti)
        nota = QLabel("Al massimo una volta al giorno, senza inviare dati tuoi. Puoi cambiarlo in Impostazioni.")
        nota.setObjectName("testoSecondario")
        nota.setWordWrap(True)
        nota.setVisible(chiedi_aggiornamenti)
        lay.addWidget(nota)
        riga = QHBoxLayout()
        riga.addStretch(1)
        ok = QPushButton("Ho capito")
        ok.setObjectName("principale")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        riga.addWidget(ok)
        lay.addLayout(riga)

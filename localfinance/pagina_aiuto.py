"""Sezione Aiuto: guida di ogni sezione, glossario con ricerca, scorciatoie, novità e informazioni."""

from __future__ import annotations

from html import escape

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from finanza import glossario

from . import NOME_APP, __version__
from .aiuto import GUIDA, NOVITA, SCORCIATOIE, cerca_guida
from .sezioni import PER_CHIAVE, PaginaBase, _etichetta, _riquadro
from .temi import Tema
from .widget_comuni import Pila

SCHEDE = (("guida", "Guida"), ("glossario", "Glossario"), ("scorciatoie", "Scorciatoie"),
          ("novita", "Novità"), ("info", "Informazioni"))


def _testo_ricco(html: str, nome: str | None = None) -> QLabel:
    l = QLabel(html)
    l.setTextFormat(Qt.TextFormat.RichText)
    l.setWordWrap(True)
    l.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    if nome:
        l.setObjectName(nome)
    return l


def _elenco(punti: list[str]) -> str:
    return "<ul style='margin-left:-20px'>" + "".join(f"<li style='margin-bottom:4px'>{escape(p)}</li>"
                                                     for p in punti) + "</ul>"


class PaginaAiuto(PaginaBase):
    riapriPrimoAvvio = Signal()
    controllaAggiornamenti = Signal()

    def __init__(self):
        super().__init__()
        self.corpo.addWidget(_etichetta("Aiuto", "titoloPagina"))
        self.corpo.addWidget(_etichetta(
            "Tutto quello che serve per usare l'app, disponibile anche senza internet. "
            "Premi F1 in qualsiasi sezione per aprire qui la sua guida.", "testoSecondario"))
        schede = QHBoxLayout()
        schede.setSpacing(4)
        self._gruppo = QButtonGroup(self)
        self.pulsanti_schede: dict[str, QPushButton] = {}
        self.pila = Pila()
        self._indice: dict[str, int] = {}
        costruttori = {"guida": self._guida, "glossario": self._glossario, "scorciatoie": self._scorciatoie,
                       "novita": self._novita, "info": self._info}
        for chiave, testo in SCHEDE:
            b = QPushButton(testo)
            b.setCheckable(True)
            b.setObjectName("pulsantePeriodo")
            b.clicked.connect(lambda _=False, c=chiave: self.scegli_scheda(c))
            self._gruppo.addButton(b)
            self.pulsanti_schede[chiave] = b
            schede.addWidget(b)
            self._indice[chiave] = self.pila.addWidget(costruttori[chiave]())
        schede.addStretch(1)
        self.corpo.addLayout(schede)
        self.corpo.addWidget(self.pila)
        self.corpo.addStretch(1)
        self.scegli_scheda("guida")
        self.mostra_guida("panoramica")

    # ------------------------------------------------------------- schede
    @property
    def scheda(self) -> str:
        return self._scheda

    def scegli_scheda(self, chiave: str) -> None:
        chiave = chiave if chiave in self._indice else "guida"
        self._scheda = chiave
        self.pulsanti_schede[chiave].setChecked(True)
        self.pila.setCurrentIndex(self._indice[chiave])

    # -------------------------------------------------------------- guida
    def _guida(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        self.cerca_guida = QLineEdit()
        self.cerca_guida.setPlaceholderText("Cerca nella guida (per esempio «estratto» o «stop»)…")
        self.cerca_guida.setClearButtonEnabled(True)
        self.cerca_guida.textChanged.connect(self._filtra_guida)
        lay.addWidget(self.cerca_guida)
        riga = QHBoxLayout()
        riga.setSpacing(16)
        colonna = QVBoxLayout()
        colonna.setSpacing(4)
        self._gruppo_guida = QButtonGroup(self)
        self.voci_guida: dict[str, QPushButton] = {}
        for chiave in GUIDA:
            b = QPushButton(PER_CHIAVE[chiave].titolo)
            b.setCheckable(True)
            b.setObjectName("pulsantePeriodo")
            b.setMinimumWidth(150)
            b.clicked.connect(lambda _=False, c=chiave: self.mostra_guida(c))
            self._gruppo_guida.addButton(b)
            self.voci_guida[chiave] = b
            colonna.addWidget(b)
        self.nessun_risultato = _etichetta("Nessuna sezione contiene queste parole: prova il Glossario.",
                                           "testoSecondario")
        self.nessun_risultato.setVisible(False)
        colonna.addWidget(self.nessun_risultato)
        colonna.addStretch(1)
        riga.addLayout(colonna)
        f, self._lay_guida = _riquadro()
        self.titolo_guida = _etichetta("", "titoloRiquadro")
        self.frase_guida = _etichetta("", "testoSecondario")
        self.punti_guida = _testo_ricco("")
        for x in (self.titolo_guida, self.frase_guida, self.punti_guida):
            self._lay_guida.addWidget(x)
        self._lay_guida.addStretch(1)
        riga.addWidget(f, 1)
        lay.addLayout(riga)
        return w

    def mostra_guida(self, chiave: str) -> None:
        chiave = chiave if chiave in GUIDA else "panoramica"
        self.sezione_guida = chiave
        frase, punti = GUIDA[chiave]
        self.voci_guida[chiave].setChecked(True)
        self.titolo_guida.setText(PER_CHIAVE[chiave].titolo)
        self.frase_guida.setText(frase)
        self.punti_guida.setText(_elenco(punti))

    def apri_guida(self, chiave: str) -> None:
        """Da F1 o dal «?» della barra: guida della sezione indicata."""
        self.cerca_guida.clear()
        self.scegli_scheda("guida")
        self.mostra_guida(chiave)

    def _filtra_guida(self, testo: str) -> None:
        trovate = cerca_guida(testo)
        for chiave, b in self.voci_guida.items():
            b.setVisible(chiave in trovate)
        self.nessun_risultato.setVisible(not trovate)
        if trovate and self.sezione_guida not in trovate:
            self.mostra_guida(trovate[0])

    # ---------------------------------------------------------- glossario
    def _glossario(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        self.cerca_termine = QLineEdit()
        self.cerca_termine.setPlaceholderText(f"Cerca tra {len(glossario.TERMINI)} termini…")
        self.cerca_termine.setClearButtonEnabled(True)
        self.cerca_termine.textChanged.connect(self._filtra_glossario)
        lay.addWidget(self.cerca_termine)
        f, l2 = _riquadro()
        self.voci_glossario = _testo_ricco("")
        l2.addWidget(self.voci_glossario)
        lay.addWidget(f)
        self._filtra_glossario("")
        return w

    def _filtra_glossario(self, testo: str) -> None:
        voci = glossario.cerca(testo) if testo.strip() else sorted(glossario.TERMINI.items(), key=lambda x: x[0].lower())
        self.termini_mostrati = [t for t, _ in voci]
        if not voci:
            self.voci_glossario.setText(f"Nessun termine contiene «{escape(testo)}».")
            return
        self.voci_glossario.setText("".join(
            f"<p style='margin-bottom:10px'><b>{escape(t)}</b><br>{escape(d)}</p>" for t, d in voci))

    def cerca_nel_glossario(self, testo: str) -> None:
        self.scegli_scheda("glossario")
        self.cerca_termine.setText(testo)

    # -------------------------------------------------------- scorciatoie
    def _scorciatoie(self) -> QWidget:
        f, lay = _riquadro()
        righe = "".join(f"<tr><td style='padding:4px 24px 4px 0'><b>{escape(k)}</b></td>"
                        f"<td style='padding:4px 0'>{escape(d)}</td></tr>" for k, d in SCORCIATOIE)
        lay.addWidget(_testo_ricco(f"<table>{righe}</table>"))
        return f

    # ------------------------------------------------------------ novità
    def _novita(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        for versione, punti in NOVITA:
            f, l2 = _riquadro()
            attuale = "  ·  la tua versione" if versione == __version__ else ""
            l2.addWidget(_etichetta(f"Versione {versione}{attuale}", "titoloRiquadro"))
            l2.addWidget(_testo_ricco(_elenco(punti)))
            lay.addWidget(f)
        return w

    # ------------------------------------------------------- informazioni
    def _info(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        f, l2 = _riquadro()
        l2.addWidget(_etichetta(f"{NOME_APP} · versione {__version__}", "titoloRiquadro"))
        l2.addWidget(_etichetta(
            "Programma personale di analisi finanziaria che funziona sul tuo computer. I tuoi dati restano qui. "
            "Non dà certezze e non è consulenza finanziaria.", "testoSecondario"))
        riga = QHBoxLayout()
        self.pulsante_primo_avvio = QPushButton("Riapri il primo avvio guidato…")
        self.pulsante_primo_avvio.clicked.connect(lambda: self.riapriPrimoAvvio.emit())
        self.pulsante_aggiornamenti = QPushButton("Controlla gli aggiornamenti")
        self.pulsante_aggiornamenti.clicked.connect(lambda: self.controllaAggiornamenti.emit())
        riga.addWidget(self.pulsante_primo_avvio)
        riga.addWidget(self.pulsante_aggiornamenti)
        riga.addStretch(1)
        l2.addLayout(riga)
        lay.addWidget(f)

        f, l2 = _riquadro()
        l2.addWidget(_etichetta("Crediti e licenze", "titoloRiquadro"))
        l2.addWidget(_testo_ricco(
            "Icone: Tabler Icons, licenza MIT (tabler.io/icons)<br>"
            "Interfaccia: Qt for Python (PySide6), licenza LGPL v3<br>"
            "Installatore: Inno Setup (jrsoftware.org)<br>"
            "Excel: openpyxl (licenza MIT) · Cassaforte delle chiavi: keyring (licenza MIT) · "
            "Copie con password: pyzipper (licenza MIT) · Grafici: pyqtgraph (licenza MIT) · "
            "Estratti in PDF: pdfplumber (licenza MIT)<br>"
            "Dati: BCE, FRED, SEC EDGAR, Tiingo, Stooq, Alpha Vantage, EODHD, OpenFIGI (ciascuno secondo le "
            "proprie condizioni d'uso, per uso personale)", "testoSecondario"))
        lay.addWidget(f)
        return w

    def applica_tema(self, tema: Tema) -> None:
        pass

"""Le sezioni dell'app e le loro pagine (in questa tappa quasi tutte segnaposto)."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from . import NOME_APP, __version__
from .preferenze import LARGHEZZA_MENU_PREDEFINITA
from .risorse import pixmap_icona
from .temi import TEMI, Tema


@dataclass(frozen=True)
class Sezione:
    chiave: str
    titolo: str
    icona: str
    descrizione: str
    tappa: int
    in_fondo: bool = False


SEZIONI: tuple[Sezione, ...] = (
    Sezione("panoramica", "Panoramica", "home",
            "Valore del portafoglio, rendimento con selettore del periodo, stop raggiunti o vicini, "
            "migliore e peggiore posizione, e al massimo tre avvisi da guardare oggi.", 6),
    Sezione("analisi", "Analisi", "chart-line",
            "Ricerca di uno strumento, quattro numeri chiave con una frase, grafico con selettore del "
            "periodo e, su richiesta, rischio, segnali, fondamentali e confronto.", 4),
    Sezione("portafoglio", "Portafoglio", "briefcase",
            "Le tue posizioni con lo stato dello stop-loss a colori, i riepiloghi e l'importazione guidata.", 6),
    Sezione("pianifica", "Pianifica", "target",
            "Simulazione futura, piano di accumulo, quante azioni comprare e prova dello stop sullo storico.", 7),
    Sezione("mercati", "Mercati", "world",
            "Tasso BCE, inflazione dell'area euro, rendimento a 10 anni e cambio euro-dollaro, con una frase di lettura.", 7),
    Sezione("dati", "Dati", "database",
            "Strumenti salvati con fonte e stato, aggiunta di strumenti, importazione di file e verifica delle fonti.", 3),
    Sezione("impostazioni", "Impostazioni", "settings",
            "Aspetto, menu, cartella dei dati, chiavi delle fonti, esportazione e copia di sicurezza.", 2, in_fondo=True),
    Sezione("aiuto", "Aiuto", "help",
            "Glossario con ricerca e spiegazioni dei termini tecnici.", 8, in_fondo=True),
)
PER_CHIAVE = {s.chiave: s for s in SEZIONI}


def sezione(chiave: str) -> Sezione:
    return PER_CHIAVE.get(chiave, SEZIONI[0])


def _riquadro() -> tuple[QFrame, QVBoxLayout]:
    f = QFrame()
    f.setObjectName("riquadro")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(20, 18, 20, 18)
    lay.setSpacing(10)
    return f, lay


def _etichetta(testo: str, nome: str | None = None, a_capo: bool = True) -> QLabel:
    l = QLabel(testo)
    if nome:
        l.setObjectName(nome)
    l.setWordWrap(a_capo)
    return l


class PaginaBase(QScrollArea):
    """Pagina scorrevole con margini uniformi."""

    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        interno = QWidget()
        interno.setObjectName("contenuti")
        self.corpo = QVBoxLayout(interno)
        self.corpo.setContentsMargins(32, 28, 32, 28)
        self.corpo.setSpacing(16)
        self.setWidget(interno)

    def applica_tema(self, tema: Tema) -> None:  # le pagine che disegnano icone lo ridefiniscono
        pass


class PaginaSegnaposto(PaginaBase):
    """Pagina di una sezione non ancora costruita: dice cosa conterrà e in quale tappa."""

    def __init__(self, s: Sezione):
        super().__init__()
        self.sezione = s
        self.corpo.addStretch(1)
        riga = QHBoxLayout()
        riga.addStretch(1)
        f, lay = _riquadro()
        f.setMaximumWidth(560)
        lay.setContentsMargins(32, 28, 32, 28)
        lay.setSpacing(12)
        self._icona = QLabel()
        self._icona.setAlignment(Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self._icona)
        lay.addWidget(_etichetta(s.titolo, "titoloPagina"))
        lay.addWidget(_etichetta(s.descrizione, "testoSecondario"))
        tappa = _etichetta(f"In arrivo con la tappa {s.tappa}", "etichettaTappa", a_capo=False)
        riga_tappa = QHBoxLayout()
        riga_tappa.addWidget(tappa)
        riga_tappa.addStretch(1)
        lay.addSpacing(4)
        lay.addLayout(riga_tappa)
        riga.addWidget(f, 3)
        riga.addStretch(1)
        self.corpo.addLayout(riga)
        self.corpo.addStretch(2)

    def applica_tema(self, tema: Tema) -> None:
        self._icona.setPixmap(pixmap_icona(self.sezione.icona, tema.principale, 40, self.devicePixelRatioF()))


class PaginaImpostazioni(PaginaBase):
    """In questa tappa: aspetto (tema) e menu laterale. Il resto arriva con la tappa 2."""

    temaScelto = Signal(str)
    menuFissoCambiato = Signal(bool)
    ripristinaLarghezza = Signal()

    def __init__(self, tema_attuale: str, menu_fisso: bool, larghezza: int):
        super().__init__()
        self.corpo.addWidget(_etichetta("Impostazioni", "titoloPagina"))

        f, lay = _riquadro()
        lay.addWidget(_etichetta("Aspetto", "titoloRiquadro"))
        lay.addWidget(_etichetta("Il tema cambia subito, senza riavviare l'app.", "testoSecondario"))
        self._gruppo = QButtonGroup(self)
        self.scelte_tema: dict[str, QRadioButton] = {}
        for chiave in ("B", "A"):
            t = TEMI[chiave]
            testo = f"{t.nome}" + ("  (predefinito)" if chiave == "B" else "")
            rb = QRadioButton(testo)
            rb.setObjectName(f"tema{chiave}")
            rb.setMinimumWidth(280)  # campioni di colore allineati
            rb.setChecked(chiave == tema_attuale)
            self._gruppo.addButton(rb)
            self.scelte_tema[chiave] = rb
            riga = QHBoxLayout()
            riga.addWidget(rb)
            riga.addSpacing(8)
            for colore in (t.sfondo, t.superficie, t.principale, t.verde, t.rosso, t.giallo):
                c = QLabel()
                c.setFixedSize(18, 18)
                c.setStyleSheet(f"background:{colore}; border:1px solid {t.bordo}; border-radius:4px;")
                riga.addWidget(c)
            riga.addStretch(1)
            lay.addLayout(riga)
            rb.toggled.connect(lambda attivo, k=chiave: attivo and self.temaScelto.emit(k))
        self.corpo.addWidget(f)

        f, lay = _riquadro()
        lay.addWidget(_etichetta("Menu laterale", "titoloRiquadro"))
        self.casella_fisso = QCheckBox("Tieni il menu sempre aperto")
        self.casella_fisso.setChecked(menu_fisso)
        self.casella_fisso.toggled.connect(self.menuFissoCambiato.emit)
        lay.addWidget(self.casella_fisso)
        self.etichetta_larghezza = _etichetta("", "testoSecondario")
        self.mostra_larghezza(larghezza)
        lay.addWidget(self.etichetta_larghezza)
        riga = QHBoxLayout()
        pulsante = QPushButton("Ripristina larghezza")
        pulsante.clicked.connect(self.ripristinaLarghezza.emit)
        riga.addWidget(pulsante)
        riga.addStretch(1)
        lay.addLayout(riga)
        self.corpo.addWidget(f)

        f, lay = _riquadro()
        lay.addWidget(_etichetta("In arrivo con la tappa 2", "titoloRiquadro"))
        lay.addWidget(_etichetta(
            "Cartella dei dati, chiavi delle fonti, stop-loss predefinito, rischio per operazione, "
            "esportazione (Excel o CSV) e copia di sicurezza.", "testoSecondario"))
        self.corpo.addWidget(f)
        self.corpo.addStretch(1)

    def mostra_larghezza(self, larghezza: int) -> None:
        self.etichetta_larghezza.setText(
            f"Larghezza del menu: {larghezza} px. Si regola trascinando il bordo destro del menu aperto; "
            f"doppio clic sul bordo per tornare a {LARGHEZZA_MENU_PREDEFINITA} px.")

    def segna_tema(self, chiave: str) -> None:
        rb = self.scelte_tema.get(chiave)
        if rb and not rb.isChecked():
            rb.setChecked(True)


class PaginaAiuto(PaginaBase):
    """Versione e crediti; il glossario arriva con la tappa 8."""

    def __init__(self):
        super().__init__()
        self.corpo.addWidget(_etichetta("Aiuto", "titoloPagina"))
        f, lay = _riquadro()
        lay.addWidget(_etichetta(f"{NOME_APP} · versione {__version__}", "titoloRiquadro"))
        lay.addWidget(_etichetta(
            "Programma personale di analisi finanziaria che funziona sul tuo computer. "
            "Non dà certezze e non è consulenza finanziaria.", "testoSecondario"))
        self.corpo.addWidget(f)

        f, lay = _riquadro()
        lay.addWidget(_etichetta("Glossario", "titoloRiquadro"))
        lay.addWidget(_etichetta("Il glossario con ricerca e i «?» accanto ai termini tecnici arrivano con la tappa 8.",
                                 "testoSecondario"))
        self.corpo.addWidget(f)

        f, lay = _riquadro()
        lay.addWidget(_etichetta("Crediti e licenze", "titoloRiquadro"))
        crediti = QLabel(
            "Icone: Tabler Icons, licenza MIT (tabler.io/icons)<br>"
            "Interfaccia: Qt for Python (PySide6), licenza LGPL v3<br>"
            "Installatore: Inno Setup (jrsoftware.org)")
        crediti.setObjectName("testoSecondario")
        crediti.setTextFormat(Qt.TextFormat.RichText)
        crediti.setWordWrap(True)
        lay.addWidget(crediti)
        self.corpo.addWidget(f)
        self.corpo.addStretch(1)

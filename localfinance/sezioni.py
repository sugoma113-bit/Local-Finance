"""Le sezioni dell'app e le loro pagine (in questa tappa quasi tutte segnaposto)."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .risorse import pixmap_icona
from .temi import Tema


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
    Sezione("portafoglio", "Portafoglio", "briefcase",
            "Le tue operazioni e posizioni con guadagni, dividendi, andamento, ripartizione e stato dello stop.", 6),
    Sezione("bilancio", "Bilancio", "wallet",
            "Conti, entrate e uscite per categoria, trasferimenti, abbonamenti, budget e grafico dei flussi.", 8),
    Sezione("analisi", "Analisi", "chart-line",
            "Ricerca di uno strumento, quattro numeri chiave con una frase, grafico con selettore del "
            "periodo e, nelle funzioni avanzate, rischio, segnali, fondamentali e confronto.", 4),
    Sezione("pianifica", "Pianifica", "target",
            "Simulazione futura, piano di accumulo, quante azioni comprare e prova dello stop sullo storico.", 7),
    Sezione("mercati", "Mercati", "world",
            "Preferiti, i più mossi e i titoli principali; ricerca di azioni ed ETF nei registri ufficiali (ESMA "
            "e SEC) e quadro economico: tassi, inflazione, rendimenti e cambi.", 7),
    Sezione("assistente", "Assistente", "message-chatbot",
            "Domande sui tuoi dati a un modello che gira sul tuo PC (Ollama), con tre ruoli che si controllano: "
            "analista, verificatore e critico. Le fonti sono gli strumenti dell'app.", 11),
    Sezione("dati", "Dati", "database",
            "Strumenti salvati con fonte e stato, aggiunta di strumenti, importazione di file e verifica delle fonti.", 3),
    Sezione("impostazioni", "Impostazioni", "settings",
            "Aspetto, menu, cartella dei dati, chiavi delle fonti, esportazione e copia di sicurezza.", 2, in_fondo=True),
    Sezione("aiuto", "Aiuto", "help",
            "Guida di ogni sezione, glossario con ricerca, scorciatoie e novità di ogni versione.", 10, in_fondo=True),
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

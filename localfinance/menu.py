"""Navigazione: striscia di icone sempre visibile e menu completo (a scomparsa o fissato)."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import NOME_APP
from .preferenze import LARGHEZZA_MENU_PREDEFINITA, limita_larghezza
from .risorse import icona
from .sezioni import SEZIONI
from .temi import Tema

LARGHEZZA_STRISCIA = 56


class StrisciaIcone(QFrame):
    """Colonna sottile con il pulsante ☰ e un'icona per sezione (nome al passaggio del cursore)."""

    sezioneScelta = Signal(str)
    menuRichiesto = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("striscia")
        self.setFixedWidth(LARGHEZZA_STRISCIA)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 10, 8, 10)
        lay.setSpacing(6)

        self.pulsante_menu = self._pulsante("Apri il menu completo")
        self.pulsante_menu.setObjectName("pulsanteMenu")
        self.pulsante_menu.setCheckable(True)
        self.pulsante_menu.clicked.connect(lambda: self.menuRichiesto.emit())
        lay.addWidget(self.pulsante_menu, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addSpacing(8)

        self.gruppo = QButtonGroup(self)
        self.gruppo.setExclusive(True)
        self.pulsanti: dict[str, QToolButton] = {}
        in_fondo_iniziato = False
        for s in SEZIONI:
            if s.in_fondo and not in_fondo_iniziato:
                lay.addStretch(1)
                sep = QFrame()
                sep.setObjectName("separatoreStriscia")
                lay.addWidget(sep)
                in_fondo_iniziato = True
            p = self._pulsante(s.titolo)
            p.setObjectName(f"striscia_{s.chiave}")
            p.setCheckable(True)
            p.clicked.connect(lambda _=False, k=s.chiave: self.sezioneScelta.emit(k))
            self.gruppo.addButton(p)
            self.pulsanti[s.chiave] = p
            lay.addWidget(p, 0, Qt.AlignmentFlag.AlignHCenter)

    @staticmethod
    def _pulsante(suggerimento: str) -> QToolButton:
        p = QToolButton()
        p.setToolTip(suggerimento)
        p.setFixedSize(40, 40)
        p.setIconSize(QSize(22, 22))
        p.setCursor(Qt.CursorShape.PointingHandCursor)
        return p

    def segna(self, chiave: str) -> None:
        p = self.pulsanti.get(chiave)
        if p:
            p.setChecked(True)

    def applica_tema(self, t: Tema) -> None:
        self.pulsante_menu.setIcon(icona("menu-2", t.testo_secondario, t.principale))
        for s in SEZIONI:
            self.pulsanti[s.chiave].setIcon(icona(s.icona, t.testo_secondario, t.principale))


class Maniglia(QWidget):
    """Bordo destro del menu: si trascina per cambiare larghezza, doppio clic per ripristinarla."""

    trascinata = Signal(int)   # nuova larghezza proposta
    rilasciata = Signal()
    ripristino = Signal()

    def __init__(self, menu: QWidget):
        super().__init__(menu)
        self._menu = menu
        self.setObjectName("maniglia")
        self.setFixedWidth(6)
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self.setToolTip("Trascina per cambiare la larghezza · doppio clic per ripristinarla")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._inizio: QPoint | None = None
        self._larghezza_iniziale = 0

    def mousePressEvent(self, e: QMouseEvent) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._inizio = e.globalPosition().toPoint()
            self._larghezza_iniziale = self._menu.width()
            e.accept()

    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        if self._inizio is not None:
            dx = e.globalPosition().toPoint().x() - self._inizio.x()
            self.trascinata.emit(limita_larghezza(self._larghezza_iniziale + dx))
            e.accept()

    def mouseReleaseEvent(self, e: QMouseEvent) -> None:
        if self._inizio is not None:
            self._inizio = None
            self.rilasciata.emit()
            e.accept()

    def mouseDoubleClickEvent(self, e: QMouseEvent) -> None:
        self.ripristino.emit()
        e.accept()


class MenuCompleto(QFrame):
    """Menu con i nomi delle sezioni, la puntina per fissarlo e la maniglia per la larghezza."""

    sezioneScelta = Signal(str)
    puntinaCambiata = Signal(bool)
    larghezzaCambiata = Signal(int)     # durante il trascinamento
    larghezzaConfermata = Signal(int)   # al rilascio o al ripristino

    def __init__(self, larghezza: int = LARGHEZZA_MENU_PREDEFINITA):
        super().__init__()
        self.setObjectName("menuCompleto")
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        esterno = QHBoxLayout(self)
        esterno.setContentsMargins(0, 0, 0, 0)
        esterno.setSpacing(0)
        interno = QVBoxLayout()
        interno.setContentsMargins(10, 12, 6, 12)
        interno.setSpacing(4)
        esterno.addLayout(interno, 1)

        testata = QHBoxLayout()
        testata.setContentsMargins(6, 0, 0, 6)
        titolo = QLabel(NOME_APP)
        titolo.setObjectName("titoloMenu")
        testata.addWidget(titolo)
        testata.addStretch(1)
        self.puntina = QToolButton()
        self.puntina.setObjectName("puntina")
        self.puntina.setCheckable(True)
        self.puntina.setIconSize(QSize(18, 18))
        self.puntina.setCursor(Qt.CursorShape.PointingHandCursor)
        self.puntina.toggled.connect(self._puntina_cambiata)
        testata.addWidget(self.puntina)
        interno.addLayout(testata)

        self.gruppo = QButtonGroup(self)
        self.voci: dict[str, QToolButton] = {}
        in_fondo_iniziato = False
        for s in SEZIONI:
            if s.in_fondo and not in_fondo_iniziato:
                interno.addStretch(1)
                sep = QFrame()
                sep.setObjectName("separatoreStriscia")
                interno.addWidget(sep)
                in_fondo_iniziato = True
            v = QToolButton()
            v.setObjectName("voceMenu")
            v.setProperty("chiave", s.chiave)
            v.setText("  " + s.titolo)  # spazio tra icona e nome
            v.setCheckable(True)
            v.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            v.setIconSize(QSize(20, 20))
            v.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            v.setCursor(Qt.CursorShape.PointingHandCursor)
            v.clicked.connect(lambda _=False, k=s.chiave: self.sezioneScelta.emit(k))
            self.gruppo.addButton(v)
            self.voci[s.chiave] = v
            interno.addWidget(v)

        self.maniglia = Maniglia(self)
        esterno.addWidget(self.maniglia)
        self.maniglia.trascinata.connect(self._trascinata)
        self.maniglia.rilasciata.connect(lambda: self.larghezzaConfermata.emit(self.width()))
        self.maniglia.ripristino.connect(self._ripristina)
        self.imposta_larghezza(larghezza)
        self._tema: Tema | None = None

    # larghezza
    def mousePressEvent(self, evento) -> None:  # noqa: N802
        # Un clic su una zona vuota del menu resta qui: non deve arrivare alla finestra
        # (che lo leggerebbe come «clic fuori» e chiuderebbe il menu).
        evento.accept()

    def imposta_larghezza(self, larghezza: int) -> None:
        self.setFixedWidth(limita_larghezza(larghezza))

    def _trascinata(self, larghezza: int) -> None:
        self.imposta_larghezza(larghezza)
        self.larghezzaCambiata.emit(self.width())

    def _ripristina(self) -> None:
        self.imposta_larghezza(LARGHEZZA_MENU_PREDEFINITA)
        self.larghezzaCambiata.emit(self.width())
        self.larghezzaConfermata.emit(self.width())

    # puntina
    def _puntina_cambiata(self, fissata: bool) -> None:
        self._aggiorna_puntina()
        self.puntinaCambiata.emit(fissata)

    def _aggiorna_puntina(self) -> None:
        fissata = self.puntina.isChecked()
        self.puntina.setToolTip("Il menu resta aperto · clic per farlo richiudere dopo la scelta"
                                if fissata else "Tieni il menu sempre aperto")
        if self._tema:
            t = self._tema
            self.puntina.setIcon(icona("pinned" if fissata else "pin",
                                       t.principale if fissata else t.testo_secondario, lato=18))

    def segna(self, chiave: str) -> None:
        v = self.voci.get(chiave)
        if v:
            v.setChecked(True)

    def applica_tema(self, t: Tema) -> None:
        self._tema = t
        for s in SEZIONI:
            self.voci[s.chiave].setIcon(icona(s.icona, t.testo_secondario, t.principale, lato=20))
        self._aggiorna_puntina()

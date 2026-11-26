"""Navigazione: una sola barra laterale di icone che si allarga al passaggio del mouse (o con la tastiera)
mostrando i nomi delle sezioni, e che si può fissare allargata con la puntina."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QSize, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QMouseEvent
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QGraphicsDropShadowEffect,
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

LARGHEZZA_STRISCIA = 56      # barra stretta: solo icone
RITARDO_APERTURA_MS = 140    # il mouse che passa di sfuggita non la apre
RITARDO_CHIUSURA_MS = 280
DURATA_ANIMAZIONE_MS = 140


class Maniglia(QWidget):
    """Bordo destro della barra allargata: si trascina per cambiare larghezza, doppio clic per ripristinarla."""

    trascinata = Signal(int)   # nuova larghezza proposta
    rilasciata = Signal()
    ripristino = Signal()

    def __init__(self, barra: QWidget):
        super().__init__(barra)
        self._barra = barra
        self.setObjectName("maniglia")
        self.setFixedWidth(6)
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self.setToolTip("Trascina per cambiare la larghezza · doppio clic per ripristinarla")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._inizio: QPoint | None = None
        self._larghezza_iniziale = 0

    @property
    def in_trascinamento(self) -> bool:
        return self._inizio is not None

    def mousePressEvent(self, e: QMouseEvent) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._inizio = e.globalPosition().toPoint()
            self._larghezza_iniziale = self._barra.width()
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


class BarraLaterale(QFrame):
    """Icone sempre visibili; allargata mostra nomi, puntina e maniglia della larghezza.

    Non fissata si allarga sopra le pagine (che non si spostano) e si stringe quando il mouse esce;
    fissata resta allargata e le pagine le fanno posto."""

    sezioneScelta = Signal(str)
    puntinaCambiata = Signal(bool)
    larghezzaCambiata = Signal(int)     # durante il trascinamento
    larghezzaConfermata = Signal(int)   # al rilascio o al ripristino
    espansioneCambiata = Signal(bool)

    def __init__(self, larghezza: int = LARGHEZZA_MENU_PREDEFINITA, parent=None):
        super().__init__(parent)
        self.setObjectName("barraLaterale")
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.larghezza_allargata = limita_larghezza(larghezza)
        self._espansa = False
        self._fissata = False
        self._tema: Tema | None = None

        esterno = QHBoxLayout(self)
        esterno.setContentsMargins(0, 0, 0, 0)
        esterno.setSpacing(0)
        interno = QVBoxLayout()
        interno.setContentsMargins(8, 10, 2, 10)
        interno.setSpacing(6)
        esterno.addLayout(interno, 1)

        testata = QHBoxLayout()
        testata.setContentsMargins(4, 0, 0, 0)
        self.titolo = QLabel(NOME_APP)
        self.titolo.setObjectName("titoloMenu")
        testata.addWidget(self.titolo)
        testata.addStretch(1)
        self.puntina = QToolButton()
        self.puntina.setObjectName("puntina")
        self.puntina.setCheckable(True)
        self.puntina.setIconSize(QSize(18, 18))
        self.puntina.setFixedSize(30, 30)
        self.puntina.setCursor(Qt.CursorShape.PointingHandCursor)
        self.puntina.toggled.connect(self._puntina_cambiata)
        self.puntina.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.puntina.installEventFilter(self)
        testata.addWidget(self.puntina)
        contenitore_testata = QWidget()
        contenitore_testata.setFixedHeight(34)  # stessa altezza stretta o larga: le icone non saltano
        contenitore_testata.setLayout(testata)
        interno.addWidget(contenitore_testata)

        self.gruppo = QButtonGroup(self)
        self.gruppo.setExclusive(True)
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
            v.setObjectName("voceBarra")
            v.setProperty("chiave", s.chiave)
            v.setText("  " + s.titolo)
            v.setToolTip(s.titolo)
            v.setCheckable(True)
            v.setIconSize(QSize(22, 22))
            v.setFixedHeight(40)
            v.setCursor(Qt.CursorShape.PointingHandCursor)
            v.clicked.connect(lambda _=False, k=s.chiave: self._scelta(k))
            v.installEventFilter(self)
            v.setFocusPolicy(Qt.FocusPolicy.TabFocus)  # il clic non le lascia il fuoco della tastiera
            self.gruppo.addButton(v)
            self.voci[s.chiave] = v
            interno.addWidget(v)

        self.maniglia = Maniglia(self)
        esterno.addWidget(self.maniglia)
        self.maniglia.trascinata.connect(self._trascinata)
        self.maniglia.rilasciata.connect(lambda: self.larghezzaConfermata.emit(self.larghezza_allargata))
        self.maniglia.ripristino.connect(self.ripristina_larghezza)

        self._timer_apri = QTimer(self, singleShot=True, interval=RITARDO_APERTURA_MS)
        self._timer_apri.timeout.connect(self.espandi)
        self._timer_chiudi = QTimer(self, singleShot=True, interval=RITARDO_CHIUSURA_MS)
        self._timer_chiudi.timeout.connect(self._chiudi_se_fuori)
        self._animazione = QVariantAnimation(self)
        self._animazione.setDuration(DURATA_ANIMAZIONE_MS)
        self._animazione.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._animazione.valueChanged.connect(lambda v: self.setFixedWidth(int(v)))
        self._animazione.finished.connect(self._fine_animazione)
        self.animata = True
        self._mostra_stato(False)
        self.setFixedWidth(LARGHEZZA_STRISCIA)

    # ------------------------------------------------------------- stato
    @property
    def espansa(self) -> bool:
        return self._espansa

    @property
    def fissata(self) -> bool:
        return self._fissata

    def _mostra_stato(self, larga: bool) -> None:
        """Nomi, puntina e maniglia visibili solo con la barra larga."""
        self.titolo.setVisible(larga)
        self.puntina.setVisible(larga)
        self.maniglia.setVisible(larga)
        for v in self.voci.values():
            v.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon if larga
                                 else Qt.ToolButtonStyle.ToolButtonIconOnly)
            if larga:
                v.setMinimumWidth(0)
                v.setMaximumWidth(16777215)
                v.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            else:
                v.setFixedWidth(40)

    def _vai_a_larghezza(self, larghezza: int) -> None:
        self._animazione.stop()
        if not self.animata or not self.isVisible():
            self.setFixedWidth(larghezza)
            self._fine_animazione()
            return
        self._animazione.setStartValue(self.width())
        self._animazione.setEndValue(larghezza)
        self._animazione.start()

    def _fine_animazione(self) -> None:
        if not self._espansa:
            self._mostra_stato(False)
        self._ombra()

    def _ombra(self) -> None:
        """Ombra solo quando la barra allargata sta sopra la pagina (non fissata)."""
        if self._espansa and not self._fissata:
            if self.graphicsEffect() is None:
                e = QGraphicsDropShadowEffect(self)
                e.setBlurRadius(28)
                e.setOffset(6, 0)
                e.setColor(QColor(0, 0, 0, 110))
                self.setGraphicsEffect(e)
        elif self.graphicsEffect() is not None:
            self.setGraphicsEffect(None)

    def espandi(self) -> None:
        self._timer_apri.stop()
        self._timer_chiudi.stop()
        if self._espansa:
            return
        self._espansa = True
        self._ombra()
        self._mostra_stato(True)
        self.raise_()
        self._vai_a_larghezza(self.larghezza_allargata)
        self.espansioneCambiata.emit(True)

    def comprimi(self) -> None:
        self._timer_apri.stop()
        self._timer_chiudi.stop()
        if not self._espansa or self._fissata:
            return
        self._espansa = False
        for v in self.voci.values():  # i nomi spariscono subito, la barra si stringe
            v.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.titolo.setVisible(False)
        self.puntina.setVisible(False)
        self.maniglia.setVisible(False)
        self._vai_a_larghezza(LARGHEZZA_STRISCIA)
        self.espansioneCambiata.emit(False)

    def fissa(self, fissata: bool) -> None:
        fissata = bool(fissata)
        self._fissata = fissata
        if self.puntina.isChecked() != fissata:
            self.puntina.blockSignals(True)
            self.puntina.setChecked(fissata)
            self.puntina.blockSignals(False)
        if fissata:
            self.espandi()
        self._ombra()
        self._aggiorna_puntina()

    def _puntina_cambiata(self, fissata: bool) -> None:
        self.fissa(fissata)
        self.puntinaCambiata.emit(fissata)
        if not fissata and not self.underMouse():
            self.comprimi()

    def _aggiorna_puntina(self) -> None:
        self.puntina.setToolTip("Barra fissata allargata · clic per farla stringere quando esci col mouse"
                                if self._fissata else "Tieni la barra sempre allargata")
        if self._tema:
            t = self._tema
            self.puntina.setIcon(icona("pinned" if self._fissata else "pin",
                                       t.principale if self._fissata else t.testo_secondario, lato=18))

    # ------------------------------------------------------- mouse e tastiera
    def enterEvent(self, evento) -> None:  # noqa: N802
        self._timer_chiudi.stop()
        if not self._espansa:
            self._timer_apri.start()

    def leaveEvent(self, evento) -> None:  # noqa: N802
        self._timer_apri.stop()
        if self._espansa and not self._fissata:
            self._timer_chiudi.start()

    def _chiudi_se_fuori(self) -> None:
        if self.maniglia.in_trascinamento or self.underMouse():
            return
        self.comprimi()

    def eventFilter(self, oggetto, evento) -> bool:  # noqa: N802
        """Con la tastiera (Tab) la barra si allarga quando ci entri e si stringe quando ne esci.
        Il fuoco dato all'avvio o con un clic non conta."""
        tasti = (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)
        if evento.type() == QEvent.Type.FocusIn and evento.reason() in tasti:
            self.espandi()
        elif evento.type() == QEvent.Type.FocusOut and evento.reason() in tasti:
            QTimer.singleShot(0, self._dopo_uscita_tastiera)
        return False

    def _dopo_uscita_tastiera(self) -> None:
        f = QApplication.focusWidget()
        if not (f is not None and self.isAncestorOf(f)) and not self.underMouse():
            self.comprimi()

    def mousePressEvent(self, evento) -> None:  # noqa: N802
        evento.accept()  # un clic su una zona vuota resta qui

    def _scelta(self, chiave: str) -> None:
        self.sezioneScelta.emit(chiave)
        if not self._fissata:
            self.comprimi()

    # ------------------------------------------------------------ larghezza
    def imposta_larghezza(self, larghezza: int) -> None:
        self.larghezza_allargata = limita_larghezza(larghezza)
        if self._espansa:
            self._animazione.stop()
            self.setFixedWidth(self.larghezza_allargata)

    def _trascinata(self, larghezza: int) -> None:
        self.imposta_larghezza(larghezza)
        self.larghezzaCambiata.emit(self.larghezza_allargata)

    def ripristina_larghezza(self) -> None:
        self.imposta_larghezza(LARGHEZZA_MENU_PREDEFINITA)
        self.larghezzaCambiata.emit(self.larghezza_allargata)
        self.larghezzaConfermata.emit(self.larghezza_allargata)

    # ---------------------------------------------------------------- varie
    def segna(self, chiave: str) -> None:
        v = self.voci.get(chiave)
        if v:
            v.setChecked(True)

    def applica_tema(self, t: Tema) -> None:
        self._tema = t
        for s in SEZIONI:
            self.voci[s.chiave].setIcon(icona(s.icona, t.testo_secondario, t.principale))
        self._aggiorna_puntina()

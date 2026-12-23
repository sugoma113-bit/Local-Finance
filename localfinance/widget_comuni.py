"""Componenti usati da più pagine: selettore del periodo, barre della ripartizione, numeri grandi."""

from __future__ import annotations

from datetime import date

from PySide6.QtCore import QDate, QEvent, QObject, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QDateEdit,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from finanza import grafici as calcoli

from .sezioni import _etichetta, _riquadro
from .temi import TEMI, Tema


def euro(x, decimali: int = 2, segno: bool = False) -> str:
    if x is None or x != x:
        return "—"
    testo = f"{x:+,.{decimali}f}" if segno else f"{x:,.{decimali}f}"
    return testo.replace(",", "X").replace(".", ",").replace("X", ".") + " €"


def pct(x, segno: bool = True, decimali: int = 1) -> str:
    if x is None or x != x:
        return "—"
    v = round(x * 100, decimali) + 0.0   # «-0,00%» diventa «+0,00%»: una variazione minuscola non è una perdita
    return (f"{v:+.{decimali}f}%" if segno else f"{v:.{decimali}f}%").replace(".", ",")


def quantita(x) -> str:
    if x is None or x != x:
        return "—"
    testo = f"{x:,.6f}".rstrip("0").rstrip(".")
    return testo.replace(",", "X").replace(".", ",").replace("X", ".")


def prezzo(x) -> str:
    if x is None or x != x:
        return "—"
    from finanza.formati import decimali_prezzo
    decimali = decimali_prezzo(x)
    return f"{x:,.{decimali}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def senza_scorrimento_laterale(tabella, colonna_elastica: int = 0) -> None:
    """La tabella si adatta alla larghezza: la colonna indicata si accorcia (con «…») invece di far
    comparire la barra di scorrimento orizzontale."""
    from PySide6.QtWidgets import QHeaderView

    h = tabella.horizontalHeader()
    h.setStretchLastSection(False)
    h.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    h.setSectionResizeMode(colonna_elastica, QHeaderView.ResizeMode.Stretch)
    h.setMinimumSectionSize(60)
    tabella.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    tabella.setTextElideMode(Qt.TextElideMode.ElideRight)


class _ProteggiColonna(QObject):
    """Se la colonna principale (il nome) diventa più stretta del minimo, si nascondono una alla volta le colonne
    meno importanti invece di tagliare i nomi a poche lettere; tornano quando c'è spazio."""

    def __init__(self, tabella, colonna: int, minimo: int, sacrificabili: list[int], avviso=None):
        super().__init__(tabella)
        self.t, self.colonna, self.minimo, self.sacrificabili = tabella, colonna, minimo, sacrificabili
        self.avviso = avviso   # etichetta che dice quali colonne sono nascoste
        tabella.installEventFilter(self)

    def eventFilter(self, oggetto, evento) -> bool:  # noqa: N802
        if evento.type() in (QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.FontChange, QEvent.Type.StyleChange):
            QTimer.singleShot(0, self, self.sistema)
        return False

    def sistema(self) -> None:
        h = self.t.horizontalHeader()
        minimo = int(self.minimo * max(1.0, QApplication.font().pointSizeF() / 10.0))
        for c in self.sacrificabili:
            self.t.setColumnHidden(c, False)
        disponibile = self.t.viewport().width()
        for c in self.sacrificabili:
            altre = sum(max(h.sectionSizeHint(i), self.t.sizeHintForColumn(i)) for i in range(self.t.columnCount())
                        if i != self.colonna and not self.t.isColumnHidden(i))
            if disponibile - altre >= minimo:
                break
            self.t.setColumnHidden(c, True)
        if self.avviso is not None:
            nascoste = [self.t.horizontalHeaderItem(c).text() for c in reversed(self.sacrificabili)
                        if self.t.isColumnHidden(c) and self.t.horizontalHeaderItem(c)]
            self.avviso.setText(("Per far stare i nomi sono nascoste: " + ", ".join(nascoste) +
                                 ". Allarga la finestra o riduci il testo per vederle.") if nascoste else "")
            self.avviso.setVisible(bool(nascoste))


def proteggi_colonna(tabella, colonna: int, minimo: int, sacrificabili: list[int], avviso=None) -> None:
    tabella._protezione_colonna = _ProteggiColonna(tabella, colonna, minimo, sacrificabili, avviso)


class Pila(QWidget):
    """Come QStackedWidget, ma alta quanto la scheda visibile: le altre sono nascoste e non occupano spazio."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._schede: list[QWidget] = []
        self._indice = -1

    def addWidget(self, w: QWidget) -> int:  # noqa: N802 - stesso nome di QStackedWidget
        self._schede.append(w)
        self._lay.addWidget(w)
        w.setVisible(False)
        if self._indice < 0:
            self.setCurrentIndex(0)
        return len(self._schede) - 1

    def setCurrentIndex(self, i: int) -> None:  # noqa: N802
        self._indice = i
        for k, w in enumerate(self._schede):
            w.setVisible(k == i)

    def currentIndex(self) -> int:  # noqa: N802
        return self._indice

    def count(self) -> int:
        return len(self._schede)

    def widget(self, i: int) -> QWidget:
        return self._schede[i]


def riquadro_numero(titolo: str) -> tuple[QFrame, QLabel, QLabel]:
    f, lay = _riquadro()
    lay.setSpacing(2)
    lay.addWidget(_etichetta(titolo, "testoSecondario"))
    valore = QLabel("—")
    valore.setObjectName("numeroGrande")
    lay.addWidget(valore)
    sotto = _etichetta("", "testoSecondario")
    lay.addWidget(sotto)
    return f, valore, sotto


def colora(etichetta: QLabel, x, tema: Tema) -> None:
    """Verde se positivo, rosso se negativo, colore normale se zero o mancante."""
    if x is None or x != x or abs(x) < 1e-12:
        etichetta.setStyleSheet("")
    else:
        etichetta.setStyleSheet(f"color: {tema.verde if x > 0 else tema.rosso};")


class SelettorePeriodo(QWidget):
    """Pulsanti 1G…Max più le date «dal/al»; emette periodoCambiato(inizio, fine)."""

    periodoCambiato = Signal(object, object)

    def __init__(self, predefinito: str = "1A", parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self._gruppo = QButtonGroup(self)
        self._gruppo.setExclusive(True)
        self.pulsanti: dict[str, QPushButton] = {}
        for p in calcoli.PERIODI_RAPIDI:
            b = QPushButton(p.etichetta)
            b.setCheckable(True)
            b.setToolTip(p.spiegazione)
            b.setObjectName("pulsantePeriodo")
            b.clicked.connect(lambda _=False, k=p.chiave: self.scegli(k))
            self._gruppo.addButton(b)
            self.pulsanti[p.chiave] = b
            lay.addWidget(b)
        lay.addSpacing(12)
        self.dal, self.al = QDateEdit(), QDateEdit()
        for campo in (self.dal, self.al):
            campo.setCalendarPopup(True)
            campo.setDisplayFormat("dd/MM/yyyy")
            campo.dateChanged.connect(self._date_cambiate)
        lay.addWidget(QLabel("dal"))
        lay.addWidget(self.dal)
        lay.addWidget(QLabel("al"))
        lay.addWidget(self.al)
        lay.addStretch(1)
        self.chiave: str | None = predefinito
        self.primo: date | None = None
        self.ultimo: date | None = None
        self.inizio: date | None = None
        self.fine: date | None = None
        self._muto = False

    def imposta_limiti(self, primo: date | None, ultimo: date | None) -> None:
        """Nuovi dati: riapplica il periodo rapido scelto (o tiene le date se erano libere)."""
        self.primo, self.ultimo = primo, ultimo
        if primo is None or ultimo is None:
            self.inizio = self.fine = None
            return
        self._muto = True
        for campo in (self.dal, self.al):
            campo.setDateRange(QDate(primo.year, primo.month, primo.day), QDate(ultimo.year, ultimo.month, ultimo.day))
        self._muto = False
        if self.chiave or self.inizio is None:
            self.scegli(self.chiave or "MAX", emetti=False)
        else:
            self.inizio = max(self.inizio, primo)
            self.fine = min(max(self.fine, self.inizio), ultimo)
            self._mostra()

    def scegli(self, chiave: str, emetti: bool = True) -> None:
        self.chiave = chiave
        if self.primo is None:
            return
        self.inizio, self.fine = calcoli.intervallo(chiave, self.primo, self.ultimo)
        self.inizio = max(self.inizio, self.primo)
        self._mostra()
        if emetti:
            self.periodoCambiato.emit(self.inizio, self.fine)

    def _mostra(self) -> None:
        self._muto = True
        self.dal.setDate(QDate(self.inizio.year, self.inizio.month, self.inizio.day))
        self.al.setDate(QDate(self.fine.year, self.fine.month, self.fine.day))
        self._muto = False
        for k, b in self.pulsanti.items():
            b.setChecked(k == self.chiave)
        if self.chiave is None:
            self._gruppo.setExclusive(False)
            for b in self.pulsanti.values():
                b.setChecked(False)
            self._gruppo.setExclusive(True)

    def _date_cambiate(self, *_):
        if self._muto or self.primo is None:
            return
        inizio, fine = self.dal.date().toPython(), self.al.date().toPython()
        if inizio > fine:
            inizio, fine = fine, inizio
        self.chiave = None
        self.inizio, self.fine = inizio, fine
        self._mostra()
        self.periodoCambiato.emit(self.inizio, self.fine)


class BarreRipartizione(QWidget):
    """Barre orizzontali con etichetta, percentuale e valore in euro."""

    ALTEZZA_RIGA = 30

    def __init__(self, parent=None):
        super().__init__(parent)
        self._righe: list[tuple[str, float, float]] = []
        self._tema: Tema = TEMI["B"]
        self.setMinimumHeight(self.ALTEZZA_RIGA)

    def applica_tema(self, t: Tema) -> None:
        self._tema = t
        self.update()

    def imposta(self, righe: list[tuple[str, float, float]]) -> None:
        """righe: (etichetta, peso 0–1, valore in euro)."""
        self._righe = righe
        self.setFixedHeight(max(1, len(righe)) * self.ALTEZZA_RIGA + 4)
        self.update()

    def paintEvent(self, _evento) -> None:
        t = self._tema
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        larghezza = self.width()
        colonna_testo = min(240, int(larghezza * 0.32))
        colonna_numeri = 170
        area = max(40, larghezza - colonna_testo - colonna_numeri - 16)
        colori = [t.principale, t.giallo, "#C084FC", "#F472B6", t.verde, "#FB923C", "#38BDF8", t.rosso]
        f = QFont(self.font())
        p.setFont(f)
        for i, (etichetta, peso, valore) in enumerate(self._righe):
            y = i * self.ALTEZZA_RIGA + 2
            p.setPen(QColor(t.testo))
            metrica = p.fontMetrics()
            testo = metrica.elidedText(etichetta, Qt.TextElideMode.ElideRight, colonna_testo - 8)
            p.drawText(QRectF(0, y, colonna_testo, self.ALTEZZA_RIGA - 4),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, testo)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t.bordo))
            p.drawRoundedRect(QRectF(colonna_testo, y + 8, area, self.ALTEZZA_RIGA - 20), 4, 4)
            p.setBrush(QColor(colori[i % len(colori)]))
            p.drawRoundedRect(QRectF(colonna_testo, y + 8, max(3.0, area * max(0.0, min(1.0, peso))),
                                     self.ALTEZZA_RIGA - 20), 4, 4)
            p.setPen(QColor(t.testo_secondario))
            p.drawText(QRectF(colonna_testo + area + 12, y, colonna_numeri, self.ALTEZZA_RIGA - 4),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       f"{pct(peso, segno=False)}  ·  {euro(valore, 0)}")
        p.end()


class CasellaImporto(QDoubleSpinBox):
    """Casella degli importi in euro che legge i numeri come l'app intera (finanza.numeri):
    «1.500» è millecinquecento, «12.5» (punto del tastierino numerico) è dodici e cinquanta, «inf» non vale."""

    def valueFromText(self, testo: str) -> float:  # noqa: N802 - nome di Qt
        from finanza.numeri import leggi_numero
        n = leggi_numero(self._senza_affissi(testo), "importo")
        return float(n.valore) if n.valido else self.value()

    def validate(self, testo: str, posizione: int):  # noqa: N802 - nome di Qt
        from PySide6.QtGui import QValidator

        from finanza.numeri import leggi_numero
        pulito = self._senza_affissi(testo).strip()
        if not pulito or pulito in {"-", "+", ",", "."}:
            return QValidator.State.Intermediate, testo, posizione
        if any(ch not in "0123456789.,-+ \u00a0€" for ch in pulito):
            return QValidator.State.Invalid, testo, posizione
        if "-" in pulito and self.minimum() >= 0:   # niente importi negativi dove non hanno senso
            return QValidator.State.Invalid, testo, posizione
        n = leggi_numero(pulito, "importo")
        if not n.valido:
            return QValidator.State.Intermediate, testo, posizione
        if not (self.minimum() <= n.valore <= self.maximum()):
            return QValidator.State.Intermediate, testo, posizione
        return QValidator.State.Acceptable, testo, posizione

    def fixup(self, testo: str) -> str:
        return testo

    def _senza_affissi(self, testo: str) -> str:
        t = testo
        if self.prefix() and t.startswith(self.prefix()):
            t = t[len(self.prefix()):]
        if self.suffix() and t.endswith(self.suffix()):
            t = t[: -len(self.suffix())]
        return t

"""Grafici dell'app (pyqtgraph): prezzi in linea, area, candele, barre OHLC e Heikin-Ashi, con volumi,
medie mobili, linea dello stop, valori al passaggio del mouse e barra di navigazione per scegliere il
periodo; perdita dal massimo, distribuzione dei rendimenti, rendimenti mensili e grafici personalizzati."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pyqtgraph as pg
from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPicture
from PySide6.QtWidgets import (
    QAbstractItemView, QAbstractScrollArea, QApplication, QHeaderView, QLabel, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from finanza import grafici as calcoli
from finanza.indicatori import MESI

from .temi import TEMI, Tema

pg.setConfigOptions(antialias=True, foreground="#94A3B8", background=None)

MESI_BREVI = ["gen", "feb", "mar", "apr", "mag", "giu", "lug", "ago", "set", "ott", "nov", "dic"]
GIORNO = 86400


def con_trasparenza(colore: str, alfa: float) -> QColor:
    """Colore #RRGGBB con opacità (0–1), nel formato che vogliono i grafici."""
    c = QColor(colore)
    c.setAlphaF(max(0.0, min(1.0, alfa)))
    return c


def secondi(indice) -> np.ndarray:
    """Date -> secondi dal 1970 (UTC), la scala dell'asse orizzontale."""
    idx = pd.DatetimeIndex(indice).normalize()
    if idx.tz is not None:
        idx = idx.tz_convert(None)
    return idx.as_unit("s").asi8.astype(float)


# limiti assoluti dell'asse delle date: oltre, Windows non sa convertire i secondi in date
X_MINIMO = 0.0                    # 1/1/1970
X_MASSIMO = 4102444800.0          # 1/1/2100
_EPOCA = datetime(1970, 1, 1, tzinfo=timezone.utc)


def da_secondi(x: float) -> date:
    """Secondi dal 1970 -> data. Non fallisce mai: fuori dall'intervallo 1970–2100 restituisce l'estremo."""
    x = float(x)
    if not np.isfinite(x):
        x = X_MINIMO
    x = min(max(x, X_MINIMO), X_MASSIMO)
    return (_EPOCA + timedelta(seconds=x)).date()


def numero(x: float, decimali: int = 2) -> str:
    if x is None or not np.isfinite(x):
        return "—"
    testo = f"{x:,.{decimali}f}"
    return testo.replace(",", "X").replace(".", ",").replace("X", ".")


def decimali_per(valori) -> int:
    from finanza.formati import decimali_prezzo
    v = np.nanmedian(np.abs(np.asarray(valori, dtype=float))) if len(valori) else 1
    if not np.isfinite(v):
        return 2
    return decimali_prezzo(v) if v < 1 else 3 if v < 10 else 2


class Mirino:
    """Linee a croce e riquadro con i valori, vicino al cursore, per un grafico pyqtgraph.

    testi(x_vista) → (x della voce più vicina, y del punto da evidenziare o None, testo) oppure None.
    """

    def __init__(self, plot: pg.PlotItem, testi):
        self.plot = plot
        self._testi = testi
        self.verticale = pg.InfiniteLine(angle=90, movable=False)
        self.orizzontale = pg.InfiniteLine(angle=0, movable=False)
        self.punto = pg.ScatterPlotItem(size=8)
        self.riquadro = pg.TextItem(anchor=(0, 1))
        for o in (self.verticale, self.orizzontale, self.punto, self.riquadro):
            o.setZValue(30)
        self.riquadro.setZValue(31)
        self._proxy = pg.SignalProxy(plot.scene().sigMouseMoved, rateLimit=40, slot=self._muovi)
        self.nascondi()

    def applica_tema(self, t: Tema) -> None:
        penna = pg.mkPen(con_trasparenza(t.testo_secondario, 0.7), width=1, style=Qt.PenStyle.DashLine)
        self.verticale.setPen(penna)
        self.orizzontale.setPen(penna)
        self.punto.setBrush(pg.mkBrush(t.principale))
        self.punto.setPen(pg.mkPen(t.superficie, width=1.5))
        self.riquadro.fill = pg.mkBrush(con_trasparenza(t.superficie_alta, 0.94))
        self.riquadro.border = pg.mkPen(con_trasparenza(t.bordo, 1.0))
        self.riquadro.setColor(t.testo)

    def aggiungi(self) -> None:
        """Da richiamare dopo ogni plot.clear()."""
        for o in (self.verticale, self.orizzontale, self.punto, self.riquadro):
            if o.scene() is None:
                self.plot.addItem(o, ignoreBounds=True)
        self.nascondi()

    def nascondi(self) -> None:
        for o in (self.verticale, self.orizzontale, self.punto, self.riquadro):
            o.hide()

    @property
    def testo(self) -> str:
        return self.riquadro.toPlainText() if self.riquadro.isVisible() else ""

    def mostra_a(self, x: float, y: float) -> bool:
        """Mostra il mirino al punto (x, y) in coordinate del grafico; usato dal mouse e dai test."""
        voce = self._testi(x)
        if voce is None or self.verticale.scene() is None:
            self.nascondi()
            return False
        xv, yv, testo = voce
        self.verticale.setPos(xv)
        self.verticale.show()
        if yv is not None and np.isfinite(yv):
            self.orizzontale.setPos(yv)
            self.orizzontale.show()
            self.punto.setData([xv], [yv])
            self.punto.show()
        else:
            self.orizzontale.hide()
            self.punto.hide()
        self.riquadro.setText(testo)
        (x0, x1), (y0, y1) = self.plot.getViewBox().viewRange()
        a_destra = x < (x0 + x1) / 2
        in_alto = y > (y0 + y1) / 2
        # il riquadro sta accanto al cursore, dal lato dove c'è spazio
        self.riquadro.setAnchor((-0.06 if a_destra else 1.06, -0.12 if in_alto else 1.12))
        self.riquadro.setPos(x, y)
        self.riquadro.show()
        return True

    def _muovi(self, evento) -> None:
        pos = evento[0]
        vb = self.plot.getViewBox()
        if not vb.sceneBoundingRect().contains(pos):
            self.nascondi()
            return
        p = vb.mapSceneToView(pos)
        self.mostra_a(p.x(), p.y())


def piu_vicino(xs: np.ndarray, x: float) -> int:
    i = int(np.clip(np.searchsorted(xs, x), 0, len(xs) - 1))
    if i > 0 and abs(xs[i - 1] - x) < abs(xs[i] - x):
        i -= 1
    return i


class AsseDate(pg.AxisItem):
    """Asse delle date con i mesi in italiano."""

    def tickStrings(self, valori, scala, spaziatura):  # noqa: N802
        testi = []
        for v in valori:
            try:
                d = da_secondi(v)
            except (OverflowError, OSError, ValueError):
                testi.append("")
                continue
            if spaziatura >= 300 * GIORNO:
                testi.append(str(d.year))
            elif spaziatura >= 25 * GIORNO:
                testi.append(f"{MESI_BREVI[d.month - 1]} {d:%y}")
            else:
                testi.append(f"{d:%d}/{d:%m}")
        return testi

    def tickValues(self, minimo, massimo, dimensione):  # noqa: N802
        """Tacche su inizi d'anno, di mese o su giorni, secondo l'ampiezza."""
        if not np.isfinite(minimo) or not np.isfinite(massimo):
            return []
        minimo, massimo = max(minimo, X_MINIMO), min(massimo, X_MASSIMO)
        if massimo <= minimo:
            return []
        ampiezza = (massimo - minimo) / GIORNO
        inizio, fine = pd.Timestamp(da_secondi(minimo)), pd.Timestamp(da_secondi(massimo))
        if ampiezza > 365 * 4:
            passo = max(1, int(ampiezza / 365 / 8) + 1)
            date_ = pd.date_range(inizio.to_period("Y").start_time, fine, freq=f"{passo}YS")
        elif ampiezza > 120:
            passo = max(1, int(ampiezza / 30 / 9) + 1)
            date_ = pd.date_range(inizio.to_period("M").start_time, fine, freq=f"{passo}MS")
        else:
            passo = max(1, int(ampiezza / 9) + 1)
            date_ = pd.date_range(inizio.normalize(), fine, freq=f"{passo}D")
        valori = [float(v) for v in secondi(date_) if minimo <= v <= massimo]
        return [(passo * GIORNO * (365 if ampiezza > 365 * 4 else 30 if ampiezza > 120 else 1), valori)]


class Candele(pg.GraphicsObject):
    """Candele (corpo pieno) oppure barre OHLC (tacche a sinistra e a destra)."""

    def __init__(self, x, o, h, l, c, su: str, giu: str, barre: bool = False):
        super().__init__()
        self._dati = (np.asarray(x, float), np.asarray(o, float), np.asarray(h, float), np.asarray(l, float),
                      np.asarray(c, float))
        self._su, self._giu, self._barre = QColor(su), QColor(giu), barre
        self._immagine = QPicture()
        self._disegna()

    def _disegna(self) -> None:
        x, o, h, l, c = self._dati
        p = QPainter(self._immagine)
        if len(x) > 1:
            passo = float(np.median(np.diff(x)))
        else:
            passo = GIORNO
        mezza = passo * 0.35
        for xi, oi, hi, li, ci in zip(x, o, h, l, c):
            if not (np.isfinite(oi) and np.isfinite(hi) and np.isfinite(li) and np.isfinite(ci)):
                continue
            colore = self._su if ci >= oi else self._giu
            penna = pg.mkPen(colore, width=1)
            penna.setCosmetic(True)
            p.setPen(penna)
            p.drawLine(QPointF(xi, li), QPointF(xi, hi))
            if self._barre:
                p.drawLine(QPointF(xi - mezza, oi), QPointF(xi, oi))
                p.drawLine(QPointF(xi, ci), QPointF(xi + mezza, ci))
            else:
                p.setBrush(pg.mkBrush(colore))
                alto = max(abs(ci - oi), 1e-9)
                p.drawRect(QRectF(xi - mezza, min(oi, ci), 2 * mezza, alto))
        p.end()

    def paint(self, painter, *args):  # noqa: D401
        painter.drawPicture(0, 0, self._immagine)

    def boundingRect(self):  # noqa: N802
        return QRectF(self._immagine.boundingRect())


SUGGERIMENTO_ZOOM = "Ctrl + rotella per lo zoom"


class RotellaConCtrl(QObject):
    """Sopra un grafico la rotella da sola fa scorrere la pagina (l'evento passa a chi contiene il grafico);
    con Ctrl premuto fa lo zoom. Alla rotella senza Ctrl compare per poco un suggerimento."""

    def __init__(self, vista):
        super().__init__(vista)
        self.vista = vista
        self.suggerimento = QLabel(SUGGERIMENTO_ZOOM, vista)
        self.suggerimento.setObjectName("suggerimentoZoom")
        self.suggerimento.setStyleSheet("QLabel#suggerimentoZoom { background: rgba(15, 23, 42, 200); color: white; "
                                        "border-radius: 6px; padding: 6px 12px; }")
        self.suggerimento.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.suggerimento.hide()
        self._nascondi = QTimer(self)
        self._nascondi.setSingleShot(True)
        self._nascondi.setInterval(1400)
        self._nascondi.timeout.connect(self.suggerimento.hide)
        vista.viewport().installEventFilter(self)

    def mostra_suggerimento(self) -> None:
        s = self.suggerimento
        s.adjustSize()
        s.move(max(0, (self.vista.width() - s.width()) // 2), max(0, (self.vista.height() - s.height()) // 2))
        s.show()
        s.raise_()
        self._nascondi.start()

    def eventFilter(self, oggetto, evento) -> bool:  # noqa: N802
        if evento.type() == QEvent.Type.Wheel and not (evento.modifiers() & Qt.KeyboardModifier.ControlModifier):
            self.mostra_suggerimento()
            self._scorri_pagina(evento)
            return True       # il grafico non lo vede: niente zoom
        return False

    def _scorri_pagina(self, evento) -> None:
        """Passa la rotella alla prima area scorrevole che contiene il grafico (la pagina)."""
        w = self.vista.parentWidget()
        while w is not None and not isinstance(w, QAbstractScrollArea):
            w = w.parentWidget()
        if w is None:
            return
        barra = w.horizontalScrollBar() if abs(evento.angleDelta().x()) > abs(evento.angleDelta().y()) \
            else w.verticalScrollBar()
        if barra is not None and barra.maximum() > barra.minimum():
            QApplication.sendEvent(barra, evento.clone())


_TACCHE_ORIGINALI = pg.AxisItem.tickStrings


def scrivi_tacca(v: float, spaziatura: float, massimo: float) -> str:
    """Numero di un asse all'italiana: «20.000», «1,5», «1,2 mln», «3 mld» (mai «1e+08» né «250000»).
    «massimo» è il valore assoluto più grande dell'asse: decide «mln»/«mld» per tutte le tacche insieme."""
    import math
    if not np.isfinite(v):
        return ""
    if massimo >= 1e9:
        v, spaziatura, suffisso = v / 1e9, spaziatura / 1e9, " mld"
    elif massimo >= 1e6:
        v, spaziatura, suffisso = v / 1e6, spaziatura / 1e6, " mln"
    else:
        suffisso = ""
    decimali = 0 if spaziatura <= 0 or spaziatura >= 1 else min(10, int(math.ceil(-math.log10(spaziatura) - 1e-9)))
    if abs(v) < 0.5 * 10 ** -decimali:
        return "0"
    testo = f"{v:,.{decimali}f}".replace(",", "§").replace(".", ",").replace("§", ".")
    return testo.replace("-", "−") + suffisso


def _tacche_italiane(self, valori, scala, spaziatura):
    if getattr(self, "logMode", False):   # scala logaritmica: i valori sono esponenti di 10
        reali = [10 ** (float(v) * scala) if np.isfinite(v) else np.nan for v in valori]
        out = []
        for r in reali:
            if not np.isfinite(r):
                out.append("")
                continue
            # tre cifre significative, con la grandezza decisa dal numero stesso
            import math
            passo = 10 ** (math.floor(math.log10(abs(r))) - 2) if r else 1
            testo = scrivi_tacca(r, passo if r < 1 else max(passo, 1), abs(r))
            if "," in testo and not testo.endswith(("mln", "mld")):
                testo = testo.rstrip("0").rstrip(",")
            out.append(testo)
        return out
    valori = [float(v) * scala for v in valori]
    intervallo = [abs(float(x)) * scala for x in (self.range if getattr(self, "range", None) else [])]
    massimo = max([abs(v) for v in valori if np.isfinite(v)] + [x for x in intervallo if np.isfinite(x)],
                  default=0.0)
    return [scrivi_tacca(v, spaziatura * scala, massimo) for v in valori]


pg.AxisItem.tickStrings = _tacche_italiane   # tutti gli assi numerici dell'app (l'asse delle date ha il suo)


def _applica_tema_plot(plot: pg.PlotItem, t: Tema) -> None:
    for nome in ("left", "bottom", "right"):
        asse = plot.getAxis(nome)
        asse.enableAutoSIPrefix(False)
        asse.setPen(pg.mkPen(t.bordo))
        asse.setTextPen(pg.mkPen(t.testo_secondario))
    plot.showGrid(x=True, y=True, alpha=0.12)
    # il menu del tasto destro di pyqtgraph è in inglese e permette di cambiare scala e assi di nascosto
    plot.setMenuEnabled(False)
    plot.getViewBox().setMenuEnabled(False)


class GraficoPrezzi(QWidget):
    """Grafico principale della sezione Analisi, con volumi e barra di navigazione."""

    intervalloCambiato = Signal(object, object)   # date di inizio e fine scelte trascinando o zoomando
    ripristinoRichiesto = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._tema: Tema = TEMI["B"]
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.area = pg.GraphicsLayoutWidget()
        self.area.ci.setSpacing(4)
        self.rotella = RotellaConCtrl(self.area)
        lay.addWidget(self.area)
        self.prezzi = self.area.addPlot(row=0, col=0, axisItems={"bottom": AsseDate(orientation="bottom")})
        self.volumi = self.area.addPlot(row=1, col=0, axisItems={"bottom": AsseDate(orientation="bottom")})
        self.navigatore = self.area.addPlot(row=2, col=0, axisItems={"bottom": AsseDate(orientation="bottom")})
        self.area.ci.layout.setRowStretchFactor(0, 6)
        self.area.ci.layout.setRowStretchFactor(1, 1)
        self.area.ci.layout.setRowStretchFactor(2, 1)
        self.volumi.setXLink(self.prezzi)
        self.volumi.getAxis("bottom").setStyle(showValues=False)
        self.volumi.setMaximumHeight(90)
        self.navigatore.setMaximumHeight(70)
        self.navigatore.setMouseEnabled(x=False, y=False)
        self.navigatore.hideButtons()
        self.navigatore.getAxis("left").setStyle(showValues=False)
        self.navigatore.getAxis("left").setWidth(self.prezzi.getAxis("left").width())
        for plot in (self.prezzi, self.volumi):
            plot.setMouseEnabled(x=True, y=False)
            plot.hideButtons()
        self.volumi.getViewBox().setAutoVisible(y=True)
        self.volumi.enableAutoRange(axis="y")
        self.prezzi.disableAutoRange(axis="y")
        self.volumi.getAxis("left").setStyle(showValues=False)
        self.regione = pg.LinearRegionItem(movable=True)
        self.regione.setZValue(10)
        self.navigatore.addItem(self.regione)
        self.regione.sigRegionChangeFinished.connect(self._regione_spostata)
        self.prezzi.sigXRangeChanged.connect(self._zoom)
        self._attesa = QTimer(self)
        self._attesa.setSingleShot(True)
        self._attesa.setInterval(350)
        self._attesa.timeout.connect(self._emetti_intervallo)
        self._da_programma = False
        self._atteso: tuple[float, float] | None = None
        self._segnali_per_giorno: dict = {}
        self._log = False
        self._limiti: list = []
        # valori al passaggio del mouse: mirino e riquadro accanto al cursore
        self._x = np.array([])
        self._y = np.array([])
        self._righe: list[str] = []
        self.mirino = Mirino(self.prezzi, self._voce_mouse)
        self.prezzi.scene().sigMouseClicked.connect(self._clic)
        self.vuoto = pg.TextItem("", anchor=(0.5, 0.5))
        self.mostra_volumi(False)
        self.applica_tema(self._tema)

    # ------------------------------------------------------------ tema
    def applica_tema(self, t: Tema) -> None:
        self._tema = t
        self.area.setBackground(t.superficie)
        for plot in (self.prezzi, self.volumi, self.navigatore):
            _applica_tema_plot(plot, t)
        self.navigatore.showGrid(x=False, y=False)
        self.regione.setBrush(pg.mkBrush(con_trasparenza(t.principale, 0.18)))
        self.mirino.applica_tema(t)
        for linea in self.regione.lines:
            linea.setPen(pg.mkPen(t.principale, width=2))
            linea.setHoverPen(pg.mkPen(t.testo, width=3))

    def mostra_volumi(self, si: bool) -> None:
        si = bool(si)
        self.volumi.setVisible(si)
        self.volumi.setMaximumHeight(90 if si else 0)
        self.area.ci.layout.setRowStretchFactor(1, 1 if si else 0)

    # ----------------------------------------------------------- dati
    def imposta(self, tipo: str, df: pd.DataFrame, completo: pd.Series, inizio: date, fine: date,
                medie: dict[int, pd.Series] | None = None, stop: pd.Series | None = None,
                volumi: bool = False, log: bool = False, decimali: int | None = None,
                segnali: list[tuple] | None = None) -> None:
        """tipo: linea, area, candele, ohlc, heikin. df: tabella già raggruppata e calcolata (anche
        fuori dal periodo, così trascinando si vede subito il resto)."""
        t = self._tema
        self.prezzi.clear()
        self.volumi.clear()
        self.navigatore.clear()
        self.navigatore.addItem(self.regione)
        self.prezzi.setLogMode(x=False, y=log)
        self._decimali = decimali if decimali is not None else decimali_per(df["chiusura"].to_numpy() if len(df) else [])
        if len(df) == 0:
            self.vuoto.setText("Nessun prezzo da mostrare")
            self.vuoto.setColor(t.testo_secondario)
            self.prezzi.addItem(self.vuoto)
            self._x = np.array([])
            return
        x = secondi(df.index)
        self._x = x
        self._log = log
        # zoom e trascinamento restano dentro lo storico (con un po' di margine) e sopra i 5 giorni
        margine = max((x[-1] - x[0]) * 0.05, 10 * GIORNO)
        for plot in (self.prezzi, self.volumi):
            plot.setLimits(xMin=max(X_MINIMO, x[0] - margine), xMax=min(X_MASSIMO, x[-1] + margine),
                           minXRange=5 * GIORNO)
        y = df["chiusura"].to_numpy(float)
        self._y = np.log10(y) if log else y
        alti = df["massimo"].where(df["massimo"].notna(), df["chiusura"]).to_numpy(float) \
            if tipo in ("candele", "ohlc", "heikin") else y
        bassi = df["minimo"].where(df["minimo"].notna(), df["chiusura"]).to_numpy(float) \
            if tipo in ("candele", "ohlc", "heikin") else y
        self._limiti = [(x, alti, bassi)]
        trasforma = (lambda v: np.log10(v)) if log else (lambda v: v)
        if tipo in ("candele", "ohlc", "heikin"):
            self.prezzi.addItem(Candele(x, trasforma(df["apertura"].to_numpy(float)),
                                        trasforma(df["massimo"].to_numpy(float)),
                                        trasforma(df["minimo"].to_numpy(float)), trasforma(y),
                                        t.verde, t.rosso, barre=tipo == "ohlc"))
        else:
            penna = pg.mkPen(t.principale, width=2)
            if tipo == "area":
                base = np.nanmin(y) * (0.97 if not log else 1)
                curva = pg.PlotDataItem(x, y, pen=penna, fillLevel=trasforma(base),
                                        brush=pg.mkBrush(con_trasparenza(t.principale, 0.16)))
            else:
                curva = pg.PlotDataItem(x, y, pen=penna)
            self.prezzi.addItem(curva)
        colori_medie = {50: t.giallo, 200: "#C084FC"}
        for n, s in (medie or {}).items():
            if len(s):
                self._limiti.append((secondi(s.index), s.to_numpy(float), s.to_numpy(float)))
                self.prezzi.addItem(pg.PlotDataItem(secondi(s.index), s.to_numpy(float),
                                                    pen=pg.mkPen(colori_medie.get(n, t.testo_secondario), width=1.5),
                                                    name=f"Media {n} giorni"))
        if stop is not None and len(stop):
            self._limiti.append((secondi(stop.index), stop.to_numpy(float), stop.to_numpy(float)))
            self.prezzi.addItem(pg.PlotDataItem(secondi(stop.index), stop.to_numpy(float),
                                                pen=pg.mkPen(t.rosso, width=1.5, style=Qt.PenStyle.DashLine)))
        if volumi and df["volume"].notna().any():
            v = df["volume"].fillna(0).to_numpy(float)
            su = df["chiusura"].to_numpy(float) >= df["apertura"].fillna(df["chiusura"]).to_numpy(float)
            larghezza = float(np.median(np.diff(x))) * 0.7 if len(x) > 1 else GIORNO * 0.7
            pennelli = [pg.mkBrush(con_trasparenza(t.verde if s else t.rosso, 0.55)) for s in su]
            self.volumi.addItem(pg.BarGraphItem(x=x, height=v, width=larghezza, brushes=pennelli, pen=None))
        self.mostra_volumi(volumi and df["volume"].notna().any())
        # navigatore: tutta la storia
        c = completo.dropna()
        self.navigatore.addItem(pg.PlotDataItem(secondi(c.index), c.to_numpy(float),
                                                pen=pg.mkPen(t.testo_secondario, width=1)))
        self.navigatore.setXRange(secondi(c.index)[0], secondi(c.index)[-1], padding=0.01)
        self._segnali_per_giorno: dict = {}
        if segnali:
            self._disegna_segnali(segnali, df, trasforma)
        self.mirino.aggiungi()
        self._righe = self._testi(tipo, df, medie or {}, stop)
        self.mostra_intervallo(inizio, fine)

    def _disegna_segnali(self, segnali: list[tuple], df: pd.DataFrame, trasforma) -> None:
        """Triangoli sotto il minimo (▲ rialzo) o sopra il massimo (▼ ribasso), cerchio per i neutri.
        Con le candele raggruppate il segnale va sulla candela della sua settimana o del suo mese."""
        t = self._tema
        indice = df.index
        alti = df["massimo"].where(df["massimo"].notna(), df["chiusura"]).to_numpy(float)
        bassi = df["minimo"].where(df["minimo"].notna(), df["chiusura"]).to_numpy(float)
        ampiezza = float(np.nanmax(alti) - np.nanmin(bassi)) or 1.0
        punti = {+1: ([], []), -1: ([], []), 0: ([], [])}
        for giorno, direzione, nome in segnali:
            i = int(indice.searchsorted(pd.Timestamp(giorno)))
            if i >= len(indice):
                continue
            chiave = indice[i]
            self._segnali_per_giorno.setdefault(chiave, []).append(("▲" if direzione > 0 else "▼" if direzione < 0
                                                                    else "●") + " " + nome)
            if direzione > 0:
                y = bassi[i] - ampiezza * 0.025
            elif direzione < 0:
                y = alti[i] + ampiezza * 0.025
            else:
                y = alti[i] + ampiezza * 0.05
            punti[direzione if direzione in punti else 0][0].append(secondi([chiave])[0])
            punti[direzione if direzione in punti else 0][1].append(trasforma(y) if y > 0 else y)
        for direzione, simbolo, colore in ((+1, "t1", t.verde), (-1, "t", t.rosso), (0, "o", t.giallo)):
            xs, ys = punti[direzione]
            if xs:
                self.prezzi.addItem(pg.ScatterPlotItem(xs, ys, symbol=simbolo, size=11, pen=pg.mkPen(t.sfondo),
                                                       brush=pg.mkBrush(colore)))

    def _testi(self, tipo: str, df: pd.DataFrame, medie: dict | None = None, stop: pd.Series | None = None) -> list[str]:
        d = self._decimali
        righe = []
        candele = tipo in ("candele", "ohlc", "heikin")
        precedente = df["chiusura"].shift(1)
        medie = {n: s_.reindex(df.index) for n, s_ in (medie or {}).items() if len(s_)}
        stop = stop.reindex(df.index) if stop is not None and len(stop) else None
        for giorno, r in df.iterrows():
            testo = f"{giorno:%d/%m/%Y}\n"
            if candele:
                testo += (f"Apertura {numero(r['apertura'], d)}\nMassimo {numero(r['massimo'], d)}\n"
                          f"Minimo {numero(r['minimo'], d)}\nChiusura {numero(r['chiusura'], d)}")
            else:
                testo += f"Chiusura {numero(r['chiusura'], d)}"
            p = precedente.get(giorno)
            if p is not None and np.isfinite(p) and p:
                var = (r["chiusura"] / p - 1) * 100
                testo += f"\nVariazione {'+' if var >= 0 else ''}{numero(var, 2)}%"
            for n, s_ in medie.items():
                if np.isfinite(s_.get(giorno, np.nan)):
                    testo += f"\nMedia {n} giorni {numero(s_[giorno], d)}"
            if stop is not None and np.isfinite(stop.get(giorno, np.nan)):
                testo += f"\nStop {numero(stop[giorno], d)}"
            if np.isfinite(r.get("volume", np.nan)):
                testo += f"\nVolume {numero(r['volume'], 0)}"
            for voce in self._segnali_per_giorno.get(giorno, []):
                testo += f"\n{voce}"
            righe.append(testo)
        return righe

    def mostra_intervallo(self, inizio: date, fine: date) -> None:
        a, b = secondi([pd.Timestamp(inizio), pd.Timestamp(fine)])
        self._atteso = (a, b)
        self._da_programma = True
        try:
            self.prezzi.setXRange(a, b + GIORNO * 0.5, padding=0.02)
            self.regione.setRegion((a, b))
            self._adatta_y(a, b)
        finally:
            self._da_programma = False

    def _adatta_y(self, a: float, b: float) -> None:
        """L'asse verticale abbraccia i valori visibili nel periodo (prezzi e linee aggiunte)."""
        massimi, minimi = [], []
        for x, alti, bassi in getattr(self, "_limiti", []):
            m = (x >= a) & (x <= b)
            if m.any():
                massimi.append(np.nanmax(alti[m]))
                minimi.append(np.nanmin(bassi[m]))
        if not massimi:
            return
        alto, basso = float(np.nanmax(massimi)), float(np.nanmin(minimi))
        if self._log and basso > 0:
            alto, basso = np.log10(alto), np.log10(basso)
        margine = (alto - basso) * 0.06 or abs(alto) * 0.02 or 1
        self.prezzi.setYRange(basso - margine, alto + margine, padding=0)

    def intervallo_visibile(self) -> tuple[date, date]:
        a, b = self.regione.getRegion()
        return da_secondi(a), da_secondi(b)

    # -------------------------------------------------------- interazione
    def _regione_spostata(self) -> None:
        if self._da_programma:
            return
        a, b = self.regione.getRegion()
        self._atteso = (a, b)
        self._da_programma = True
        try:
            self.prezzi.setXRange(a, b, padding=0.02)
            self._adatta_y(a, b)
        finally:
            self._da_programma = False
        self._attesa.start()

    def _zoom(self, _vista=None, intervallo=None):
        if self._da_programma or not len(self._x) or intervallo is None:
            return
        a, b = float(intervallo[0]), float(intervallo[1])
        if self._atteso is not None:
            ra, rb = self._atteso
            margine = (rb - ra) * 0.05 + GIORNO
            if abs(a - ra) <= margine and abs(b - rb) <= margine:
                return  # è il cambio chiesto dal programma, arrivato in ritardo
        if b <= a:
            return
        self._da_programma = True
        try:
            self.regione.setRegion((max(a, self._x[0]), min(b, self._x[-1])))
            self._adatta_y(a, b)
        finally:
            self._da_programma = False
        self._attesa.start()

    def _emetti_intervallo(self) -> None:
        inizio, fine = self.intervallo_visibile()
        self.intervalloCambiato.emit(inizio, fine)

    def _voce_mouse(self, x: float):
        if not len(self._x) or len(self._righe) != len(self._x):
            return None
        i = piu_vicino(self._x, x)
        return self._x[i], self._y[i] if i < len(self._y) else None, self._righe[i]

    def valore_mostrato(self) -> str:
        return self.mirino.testo

    def _clic(self, evento) -> None:
        if evento.double() and self.prezzi.sceneBoundingRect().contains(evento.scenePos()):
            self.ripristinoRichiesto.emit()


class GraficoSemplice(pg.PlotWidget):
    """Perdita dal massimo, distribuzione dei rendimenti, confronto da 100 e grafici personalizzati."""

    def __init__(self, date_in_basso: bool = True, parent=None):
        assi = {"bottom": AsseDate(orientation="bottom")} if date_in_basso else {}
        super().__init__(parent=parent, axisItems=assi)
        self._date = date_in_basso
        self.rotella = RotellaConCtrl(self)
        if date_in_basso:
            self.getPlotItem().setLimits(xMin=X_MINIMO, xMax=X_MASSIMO, minXRange=5 * GIORNO)
        self._tema: Tema = TEMI["B"]
        self.getPlotItem().hideButtons()
        self.setMouseEnabled(x=True, y=False)
        self.destra: pg.ViewBox | None = None
        self.legenda = None
        # serie lette dal mirino: (nome, x in secondi, valori, decimali, suffisso, a destra)
        self._serie_mouse: list[tuple] = []
        self._per_mese = False
        self.mirino = Mirino(self.getPlotItem(), self._voce_mouse)
        self.applica_tema(self._tema)

    def applica_tema(self, t: Tema) -> None:
        self._tema = t
        self.setBackground(t.superficie)
        _applica_tema_plot(self.getPlotItem(), t)
        self.mirino.applica_tema(t)

    def _registra(self, nome: str, x, valori, decimali: int | None = None, suffisso: str = "",
                  a_destra: bool = False) -> None:
        v = np.asarray(valori, float)
        xs = np.asarray(x, float)
        if self._date and len(xs):
            tutti = np.concatenate([xs] + [s_[1] for s_ in self._serie_mouse if len(s_[1])])
            a, b = float(np.nanmin(tutti)), float(np.nanmax(tutti))
            margine = max((b - a) * 0.05, 20 * GIORNO)
            self.getPlotItem().setLimits(xMin=max(X_MINIMO, a - margine), xMax=min(X_MASSIMO, b + margine))
        self._serie_mouse.append((nome, np.asarray(x, float), v,
                                  decimali if decimali is not None else decimali_per(v[np.isfinite(v)]),
                                  suffisso, a_destra))

    def _voce_mouse(self, x: float):
        if getattr(self, "_vuoto", False):
            return None
        serie = [s_ for s_ in self._serie_mouse if len(s_[1])]
        if not serie:
            return None
        principale = serie[0]
        i = piu_vicino(principale[1], x)
        xv = principale[1][i]
        g = da_secondi(xv)
        righe = [f"{MESI[g.month - 1]} {g.year}" if self._per_mese else f"{g:%d/%m/%Y}"]
        y_punto = None
        for nome, xs, vs, dec, suff, a_destra in serie:
            j = piu_vicino(xs, xv)
            if abs(xs[j] - xv) > 20 * GIORNO or not np.isfinite(vs[j]):
                continue
            righe.append(f"{nome}: {numero(vs[j], dec)}{suff}" if nome else f"{numero(vs[j], dec)}{suff}")
            if y_punto is None and not a_destra:
                y_punto = vs[j]
                if self.getPlotItem().ctrl.logYCheck.isChecked() and y_punto > 0:
                    y_punto = float(np.log10(y_punto))
        return xv, y_punto, "\n".join(righe)

    def valore_mostrato(self) -> str:
        return self.mirino.testo

    def pulisci(self) -> None:
        self._serie_mouse = []
        if self._date:
            self.getPlotItem().setLimits(xMin=X_MINIMO, xMax=X_MASSIMO)
        self._per_mese = False
        self.getPlotItem().clear()
        if self.destra is not None:
            self.destra.clear()
        if self.legenda is not None:
            if self.legenda.scene():
                self.legenda.scene().removeItem(self.legenda)
            self.legenda = None
        self.getPlotItem().legend = None  # altrimenti la prossima legenda sarebbe quella appena tolta
        self.getPlotItem().setLogMode(False, False)
        if getattr(self, "_vuoto", False):
            for nome in ("left", "bottom", "right"):
                self.getPlotItem().getAxis(nome).setStyle(showValues=True)
            self._nota_vuoto.hide()
            self._vuoto = False
        self.mirino.aggiungi()

    def colori(self) -> list[str]:
        t = self._tema
        return [t.principale, t.giallo, "#C084FC", "#F472B6", t.verde, "#FB923C", "#38BDF8", t.rosso]

    def perdita(self, serie: pd.Series) -> None:
        self.pulisci()
        t = self._tema
        if len(serie) == 0:
            return
        x = secondi(serie.index)
        self._registra("Dal massimo", x, serie.to_numpy(float) * 100, 1, "%")
        self.plot(x, serie.to_numpy(float) * 100, pen=pg.mkPen(t.rosso, width=1.5), fillLevel=0,
                  brush=pg.mkBrush(con_trasparenza(t.rosso, 0.25)))
        self.getPlotItem().setLabel("left", "% dal massimo")
        self.enableAutoRange()

    def distribuzione(self, d: dict | None) -> None:
        self.pulisci()
        t = self._tema
        if not d:
            return
        pennelli = [pg.mkBrush(con_trasparenza(t.verde if c >= 0 else t.rosso, 0.75)) for c in d["centri"]]
        self.addItem(pg.BarGraphItem(x=d["centri"], height=d["conteggi"], width=d["larghezza"] * 0.9,
                                     brushes=pennelli, pen=None))
        self.getPlotItem().setLabel("bottom", "rendimento del giorno (%)")
        self.getPlotItem().setLabel("left", "giorni")
        self.enableAutoRange()

    def linee(self, tracce: list[dict], log: bool = False, tipo: str = "linea", scala_minima: bool = False) -> None:
        """tracce: nome, date, valori, asse ('sinistra' o 'destra'), colore facoltativo.
        scala_minima: per i saldi in euro, una piccola variazione su un saldo grande non sembra un crollo."""
        self.pulisci()
        pi = self.getPlotItem()
        self.legenda = pi.addLegend(offset=(10, 10), brush=pg.mkBrush(con_trasparenza(self._tema.superficie, 0.8)))
        self.legenda.setLabelTextColor(self._tema.testo)
        destra = [tr for tr in tracce if tr.get("asse") == "destra"]
        if destra and self.destra is None:
            self.destra = pg.ViewBox()
            pi.showAxis("right")
            pi.scene().addItem(self.destra)
            pi.getAxis("right").linkToView(self.destra)
            self.destra.setXLink(pi)
            pi.getViewBox().sigResized.connect(self._allinea_destra)
        if self.destra is not None:
            pi.getAxis("right").setVisible(bool(destra))
        pi.setLogMode(False, log)
        colori = self.colori()
        usati: set[str] = set()
        for i, tr in enumerate(tracce):
            colore = tr.get("colore") or colori[i % len(colori)]
            if colore in usati:   # due linee dello stesso colore (per esempio conti tutti azzurri): una diversa
                colore = next((c for c in colori if c not in usati), colore)
            usati.add(colore)
            x = secondi(tr["date"])
            y = np.asarray(tr["valori"], float)
            self._registra(tr["nome"], x, y, a_destra=tr.get("asse") == "destra")
            if tipo == "barre":
                larghezza = float(np.median(np.diff(x))) * 0.7 if len(x) > 1 else GIORNO
                oggetto = pg.BarGraphItem(x=x, height=y, width=larghezza, brush=pg.mkBrush(con_trasparenza(colore, 0.7)),
                                          pen=None)
            elif tipo == "area":
                oggetto = pg.PlotDataItem(x, y, pen=pg.mkPen(colore, width=2), fillLevel=0,
                                          brush=pg.mkBrush(con_trasparenza(colore, 0.15)), name=tr["nome"])
            else:
                oggetto = pg.PlotDataItem(x, y, pen=pg.mkPen(colore, width=2), name=tr["nome"])
            if tr.get("asse") == "destra" and self.destra is not None:
                self.destra.addItem(oggetto)
                if tipo == "barre":
                    self.legenda.addItem(pg.PlotDataItem(pen=pg.mkPen(colore, width=6)), tr["nome"] + " (asse destro)")
                else:
                    self.legenda.addItem(oggetto, tr["nome"] + " (asse destro)")
            else:
                pi.addItem(oggetto)
                if tipo == "barre":
                    self.legenda.addItem(pg.PlotDataItem(pen=pg.mkPen(colore, width=6)), tr["nome"])
        self.enableAutoRange()
        if self.destra is not None:
            self.destra.enableAutoRange()
            self._allinea_destra()
        punti = max((int(np.isfinite(np.asarray(tr["valori"], float)).sum()) for tr in tracce), default=0)
        if tracce and punti < 2:
            self.messaggio_vuoto("Servono almeno due giorni di dati per disegnare il grafico.")
        elif scala_minima and not log and tipo != "barre":
            sinistra = [np.asarray(tr["valori"], float) for tr in tracce if tr.get("asse") != "destra"]
            self.scala_non_esagerata(sinistra)

    def scala_non_esagerata(self, serie: list[np.ndarray], minimo_relativo: float = 0.05) -> None:
        """Se le linee variano pochissimo rispetto al loro livello (50 € su 250.000 €) l'asse non si stringe fino
        a farle sembrare un precipizio: l'intervallo mostrato è almeno il ±2,5% del livello."""
        valori = np.concatenate([v[np.isfinite(v)] for v in serie]) if serie else np.array([])
        if len(valori) == 0:
            return
        basso, alto = float(valori.min()), float(valori.max())
        livello = max(abs(basso), abs(alto))
        if livello <= 0 or alto - basso >= minimo_relativo * livello:
            return
        centro = (alto + basso) / 2
        meta = minimo_relativo * livello / 2
        self.getPlotItem().setYRange(centro - meta, centro + meta, padding=0)

    def messaggio_vuoto(self, testo: str) -> None:
        """Al posto di un grafico vuoto con un asse senza senso, una frase al centro."""
        if getattr(self, "_nota_vuoto", None) is None:
            self._nota_vuoto = QLabel(self)
            self._nota_vuoto.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._nota_vuoto.setWordWrap(True)
            self._nota_vuoto.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._nota_vuoto.setText(testo)
        self._nota_vuoto.setStyleSheet(f"color: {self._tema.testo_secondario}; background: transparent;")
        self._nota_vuoto.setGeometry(self.rect())
        self._nota_vuoto.show()
        self._nota_vuoto.raise_()
        if self.legenda is not None:
            self.legenda.hide()
        self.mirino.nascondi()
        for nome in ("left", "bottom", "right"):
            self.getPlotItem().getAxis(nome).setStyle(showValues=False)
        self._vuoto = True

    def resizeEvent(self, evento) -> None:  # noqa: N802
        super().resizeEvent(evento)
        if getattr(self, "_nota_vuoto", None) is not None:
            self._nota_vuoto.setGeometry(self.rect())

    def barre_mensili(self, df: pd.DataFrame, colonne: list[tuple[str, str, str]], linea: tuple[str, str, str] | None = None) -> None:
        """Barre affiancate per mese. colonne: (colonna, nome, colore); linea facoltativa sopra le barre."""
        self.pulisci()
        if len(df) == 0:
            return
        pi = self.getPlotItem()
        self.legenda = pi.addLegend(offset=(10, 10), brush=pg.mkBrush(con_trasparenza(self._tema.superficie, 0.8)))
        self.legenda.setLabelTextColor(self._tema.testo)
        x = secondi(df.index) + 15 * 86400  # centro del mese
        larghezza = 26 * 86400 / max(1, len(colonne))
        self._per_mese = True
        for colonna, nome, _ in colonne + ([linea] if linea else []):
            self._registra(nome, x, df[colonna].to_numpy(float), 2, " €")
        for k, (colonna, nome, colore) in enumerate(colonne):
            spost = (k - (len(colonne) - 1) / 2) * larghezza
            barre = pg.BarGraphItem(x=x + spost, height=df[colonna].to_numpy(float), width=larghezza * 0.9,
                                    brush=pg.mkBrush(colore), pen=pg.mkPen(None))
            pi.addItem(barre)
            self.legenda.addItem(pg.PlotDataItem(pen=pg.mkPen(colore, width=8)), nome)
        if linea:
            colonna, nome, colore = linea
            pi.addItem(pg.PlotDataItem(x, df[colonna].to_numpy(float), pen=pg.mkPen(colore, width=2), symbol="o",
                                       symbolSize=6, symbolBrush=colore, name=nome))
        pi.addLine(y=0, pen=pg.mkPen(self._tema.bordo))
        pi.setLabel("left", "euro")
        self.enableAutoRange()

    def ventaglio(self, df: pd.DataFrame, reale: pd.Series | None = None) -> None:
        """Scenari futuri: fascia 10–90%, fascia 25–75%, mediana e soldi versati (ed eventuale linea reale)."""
        self.pulisci()
        t = self._tema
        if len(df) == 0:
            return
        pi = self.getPlotItem()
        self.legenda = pi.addLegend(offset=(10, 10), brush=pg.mkBrush(con_trasparenza(t.superficie, 0.8)))
        self.legenda.setLabelTextColor(t.testo)
        x = secondi(df.index)
        for basso, alto, forza, nome in (("p10", "p90", 0.14, "8 scenari su 10"), ("p25", "p75", 0.28, "metà degli scenari")):
            a = pg.PlotDataItem(x, df[basso].to_numpy(float), pen=pg.mkPen(None))
            b = pg.PlotDataItem(x, df[alto].to_numpy(float), pen=pg.mkPen(None))
            pi.addItem(a)
            pi.addItem(b)
            fascia = pg.FillBetweenItem(a, b, brush=pg.mkBrush(con_trasparenza(t.principale, forza)))
            pi.addItem(fascia)
            self.legenda.addItem(pg.PlotDataItem(pen=pg.mkPen(con_trasparenza(t.principale, forza * 2.5), width=8)), nome)
        self._registra("Mediana", x, df["p50"].to_numpy(float), 0, " €")
        for col, nome in (("p25", "Scenario sfavorevole (1 su 4)"), ("p75", "Scenario favorevole (1 su 4)")):
            self._registra(nome, x, df[col].to_numpy(float), 0, " €")
        if "versato" in df:
            self._registra("Soldi versati", x, df["versato"].to_numpy(float), 0, " €")
        mediana = pg.PlotDataItem(x, df["p50"].to_numpy(float), pen=pg.mkPen(t.principale, width=2.5), name="Mediana")
        pi.addItem(mediana)
        if "versato" in df:
            versato = pg.PlotDataItem(x, df["versato"].to_numpy(float),
                                      pen=pg.mkPen(t.giallo, width=1.5, style=Qt.PenStyle.DashLine), name="Soldi versati")
            pi.addItem(versato)
        if reale is not None and len(reale):
            pi.addItem(pg.PlotDataItem(secondi(reale.index), reale.to_numpy(float), pen=pg.mkPen(t.testo_secondario, width=1.5),
                                       name="Finora"))
        pi.setLabel("left", "euro")
        self.enableAutoRange()

    def _allinea_destra(self) -> None:
        if self.destra is not None:
            vb = self.getPlotItem().getViewBox()
            self.destra.setGeometry(vb.sceneBoundingRect())
            self.destra.linkedViewChanged(vb, self.destra.XAxis)

    def dispersione(self, d: dict) -> None:
        self.pulisci()
        t = self._tema
        self.addItem(pg.ScatterPlotItem(d["x"], d["y"], size=6, pen=None,
                                        brush=pg.mkBrush(con_trasparenza(t.principale, 0.6))))
        if len(d["x"]) >= 3 and np.std(d["x"]) > 0:
            a, b = np.polyfit(d["x"], d["y"], 1)
            xs = np.array([np.min(d["x"]), np.max(d["x"])])
            self.plot(xs, a * xs + b, pen=pg.mkPen(t.giallo, width=1.5, style=Qt.PenStyle.DashLine))
        self.getPlotItem().setLabel("bottom", d["nome_x"])
        self.getPlotItem().setLabel("left", d["nome_y"])
        self.enableAutoRange()


class TabellaMensile(QTableWidget):
    """Rendimenti mese per mese colorati: verde guadagno, rosso perdita (più intenso = più grande)."""

    def __init__(self, parent=None):
        super().__init__(0, 13, parent)
        self.setHorizontalHeaderLabels([m[:3] for m in MESI] + ["Anno"])
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.setShowGrid(False)
        self._tema: Tema = TEMI["B"]

    def applica_tema(self, t: Tema) -> None:
        self._tema = t

    def imposta(self, tabella: pd.DataFrame) -> None:
        t = self._tema
        self.setRowCount(len(tabella))
        self.setVerticalHeaderLabels([str(a) for a in tabella.index])
        valori = tabella.to_numpy(dtype=float) if len(tabella) else np.empty((0, 13))
        scala = np.nanpercentile(np.abs(valori[:, :12]), 95) if np.isfinite(valori).any() else 0.05
        scala = max(float(scala), 0.01)
        for i in range(len(tabella)):
            for j in range(13):
                v = valori[i, j]
                it = QTableWidgetItem("" if not np.isfinite(v) else f"{v * 100:+.1f}%".replace(".", ","))
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if np.isfinite(v):
                    forza = min(abs(v) / scala, 1.0) * 0.75 + 0.1
                    it.setBackground(QColor(con_trasparenza(t.verde if v >= 0 else t.rosso, forza)))
                    if j == 12:
                        f = it.font()
                        f.setBold(True)
                        it.setFont(f)
                self.setItem(i, j, it)


def periodo_rapido_per(inizio: date, fine: date, primo: date, ultimo: date) -> str | None:
    """Il periodo rapido che corrisponde esattamente all'intervallo, se c'è."""
    for p in calcoli.PERIODI_RAPIDI:
        if calcoli.intervallo(p.chiave, primo, ultimo) == (inizio, fine):
            return p.chiave
    return None

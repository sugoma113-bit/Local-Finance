"""Grafici del Bilancio disegnati su misura: flussi (entrate → spese e risparmio) e barre del budget."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QToolTip, QWidget

from .temi import TEMI, Tema
from .widget_comuni import euro, pct


class GraficoFlussi(QWidget):
    """Sorgenti a sinistra, un nodo centrale «Entrate», destinazioni a destra; spessore = importo.
    Passando sopra una fascia si vede importo e quota."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._sorgenti: list[tuple[str, float, str]] = []
        self._destinazioni: list[tuple[str, float, str]] = []
        self._tema: Tema = TEMI["B"]
        self._zone: list[tuple[QPainterPath, str]] = []
        self.setMinimumHeight(300)
        self.setMouseTracking(True)

    def applica_tema(self, t: Tema) -> None:
        self._tema = t
        self.update()

    def imposta(self, sorgenti, destinazioni) -> None:
        self._sorgenti = [s for s in sorgenti if s[1] > 0]
        self._destinazioni = [d for d in destinazioni if d[1] > 0]
        self.update()

    def vuoto(self) -> bool:
        return not self._sorgenti or not self._destinazioni

    def _colonna(self, voci, x: float, larghezza: float, alto: float, basso: float, spazio: float):
        totale = sum(v[1] for v in voci) or 1.0
        disponibile = (basso - alto) - spazio * (len(voci) - 1)
        y, rett = alto, []
        for nome, valore, colore in voci:
            h = max(2.0, disponibile * valore / totale)
            rett.append((QRectF(x, y, larghezza, h), nome, valore, colore))
            y += h + spazio
        return rett

    def paintEvent(self, _evento) -> None:
        t = self._tema
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._zone = []
        if self.vuoto():
            p.setPen(QColor(t.testo_secondario))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Nessun movimento nel mese")
            p.end()
            return
        w, h = self.width(), self.height()
        margine_testo = min(210, w * 0.24)
        nodo = 14
        alto, basso, spazio = 10.0, h - 10.0, 6.0
        x_sx = margine_testo
        x_c = w / 2 - nodo / 2
        x_dx = w - margine_testo - nodo
        tot = sum(v[1] for v in self._sorgenti)
        sx = self._colonna(self._sorgenti, x_sx, nodo, alto, basso, spazio)
        dx = self._colonna(self._destinazioni, x_dx, nodo, alto, basso, spazio)
        centro = QRectF(x_c, alto, nodo, basso - alto)
        # fasce: sorgenti → centro, centro → destinazioni (proporzionali sull'altezza del nodo centrale)
        y_in = y_out = alto
        for r, nome, valore, colore in sx:
            hh = centro.height() * valore / tot
            self._fascia(p, r.right(), r.top(), r.height(), centro.left(), y_in, hh, colore, nome, valore, tot)
            y_in += hh
        tot_dx = sum(v[1] for v in self._destinazioni) or 1.0
        for r, nome, valore, colore in dx:
            hh = centro.height() * valore / tot_dx
            self._fascia(p, centro.right(), y_out, hh, r.left(), r.top(), r.height(), colore, nome, valore, tot_dx)
            y_out += hh
        p.setPen(Qt.PenStyle.NoPen)
        for r, nome, valore, colore in sx + dx:
            p.setBrush(QColor(colore))
            p.drawRoundedRect(r, 3, 3)
        p.setBrush(QColor(t.testo_secondario))
        p.drawRoundedRect(centro, 3, 3)
        f = QFont(self.font())
        p.setFont(f)
        metrica = p.fontMetrics()
        for lista, a_sinistra in ((sx, True), (dx, False)):
            for r, nome, valore, colore in lista:
                if r.height() < metrica.height() * 0.7 and len(lista) > 6:
                    continue
                testo = f"{nome}  {euro(valore, 0)}"
                testo = metrica.elidedText(testo, Qt.TextElideMode.ElideRight, int(margine_testo - 14))
                p.setPen(QColor(t.testo))
                if a_sinistra:
                    p.drawText(QRectF(4, r.center().y() - 10, r.left() - 10, 20),
                               Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, testo)
                else:
                    p.drawText(QRectF(r.right() + 8, r.center().y() - 10, margine_testo - 10, 20),
                               Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, testo)
        p.end()

    def _fascia(self, p, x0, y0, h0, x1, y1, h1, colore, nome, valore, totale) -> None:
        percorso = QPainterPath(QPointF(x0, y0))
        mx = (x0 + x1) / 2
        percorso.cubicTo(QPointF(mx, y0), QPointF(mx, y1), QPointF(x1, y1))
        percorso.lineTo(QPointF(x1, y1 + h1))
        percorso.cubicTo(QPointF(mx, y1 + h1), QPointF(mx, y0 + h0), QPointF(x0, y0 + h0))
        percorso.closeSubpath()
        c = QColor(colore)
        c.setAlphaF(0.35)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        p.drawPath(percorso)
        self._zone.append((percorso, f"{nome}: {euro(valore)} ({pct(valore / totale, segno=False, decimali=0)})"))

    def mouseMoveEvent(self, e) -> None:  # noqa: N802
        pos = e.position()
        for percorso, testo in reversed(self._zone):
            if percorso.contains(pos):
                QToolTip.showText(e.globalPosition().toPoint(), testo, self)
                return
        QToolTip.hideText()


class BarreBudget(QWidget):
    """Una riga per categoria: barra dello speso rispetto al budget (o alla spesa più alta), con testo."""

    ALTEZZA = 34

    def __init__(self, parent=None):
        super().__init__(parent)
        self._righe: list[dict] = []
        self._tema: Tema = TEMI["B"]

    def applica_tema(self, t: Tema) -> None:
        self._tema = t
        self.update()

    def imposta(self, righe: list[dict]) -> None:
        """righe: nome, colore, importo (speso), budget (o None), media (o None)."""
        self._righe = righe
        self.setFixedHeight(max(1, len(righe)) * self.ALTEZZA + 4)
        self.update()

    def testo(self, r: dict) -> str:
        speso = euro(r["importo"], 0)
        if r.get("budget"):
            resto = r["budget"] - r["importo"]
            return (f"{speso} di {euro(r['budget'], 0)} · " +
                    (f"restano {euro(resto, 0)}" if resto >= 0 else f"sforato di {euro(-resto, 0)}"))
        media = r.get("media")
        if media:
            diff = r["importo"] / media - 1
            return f"{speso} · media 3 mesi {euro(media, 0)} ({pct(diff, decimali=0)})"
        return speso

    def paintEvent(self, _evento) -> None:
        t = self._tema
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = self.width()
        col_nome = min(200, int(w * 0.24))
        col_testo = min(300, int(w * 0.36))
        area = max(40, w - col_nome - col_testo - 20)
        riferimento = max([max(r["importo"], r.get("budget") or 0) for r in self._righe] or [1]) or 1
        metrica = p.fontMetrics()
        for i, r in enumerate(self._righe):
            y = i * self.ALTEZZA + 2
            p.setPen(QColor(t.testo))
            p.drawText(QRectF(0, y, col_nome - 8, self.ALTEZZA - 4), Qt.AlignmentFlag.AlignVCenter,
                       metrica.elidedText(r["nome"], Qt.TextElideMode.ElideRight, col_nome - 10))
            x0 = col_nome
            fondo = QRectF(x0, y + 11, area, self.ALTEZZA - 22)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t.bordo))
            p.drawRoundedRect(fondo, 4, 4)
            budget = r.get("budget")
            scala = area / (max(budget, r["importo"]) if budget else riferimento)
            speso = min(r["importo"], budget) if budget else r["importo"]
            p.setBrush(QColor(r["colore"] or t.principale))
            p.drawRoundedRect(QRectF(x0, fondo.top(), max(2.0, speso * scala), fondo.height()), 4, 4)
            if budget and r["importo"] > budget:
                p.setBrush(QColor(t.rosso))
                p.drawRoundedRect(QRectF(x0 + budget * scala, fondo.top(), (r["importo"] - budget) * scala,
                                         fondo.height()), 4, 4)
            if budget:
                p.setPen(QPen(QColor(t.testo), 2))
                xb = x0 + budget * scala
                p.drawLine(QPointF(xb, fondo.top() - 4), QPointF(xb, fondo.bottom() + 4))
            sforato = budget and r["importo"] > budget
            p.setPen(QColor(t.rosso if sforato else t.testo_secondario))
            p.drawText(QRectF(x0 + area + 12, y, col_testo, self.ALTEZZA - 4), Qt.AlignmentFlag.AlignVCenter,
                       metrica.elidedText(self.testo(r), Qt.TextElideMode.ElideRight, col_testo))
        p.end()


class BarraMese(QWidget):
    """Una sola barra: quanto è stato speso rispetto a quanto è entrato nel mese."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.entrate = 0.0
        self.uscite = 0.0
        self._tema: Tema = TEMI["B"]
        self.setFixedHeight(14)

    def applica_tema(self, t: Tema) -> None:
        self._tema = t
        self.update()

    def imposta(self, entrate: float, uscite: float) -> None:
        self.entrate, self.uscite = max(0.0, entrate), max(0.0, uscite)
        self.update()

    def quota(self) -> float:
        """Parte delle entrate già spesa (1 = tutto; oltre 1 = speso più di quanto entrato)."""
        if self.entrate <= 0:
            return 1.0 if self.uscite > 0 else 0.0
        return self.uscite / self.entrate

    def paintEvent(self, _evento) -> None:
        t = self._tema
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        fondo = QRectF(0, 2, self.width(), self.height() - 4)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t.bordo))
        p.drawRoundedRect(fondo, 5, 5)
        q = self.quota()
        if q <= 0:
            return
        colore = t.verde if q < 0.8 else t.giallo if q <= 1 else t.rosso
        p.setBrush(QColor(colore))
        p.drawRoundedRect(QRectF(0, fondo.top(), max(4.0, fondo.width() * min(q, 1.0)), fondo.height()), 5, 5)

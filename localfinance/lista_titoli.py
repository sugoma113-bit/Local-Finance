"""Liste di titoli in stile app di trading: simbolo colorato, nome grande, prezzo e variazione colorata, con la
stellina dei preferiti. Un clic sulla riga apre il titolo in Analisi."""

from __future__ import annotations

from collections import Counter

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QToolButton,
                               QVBoxLayout, QWidget)

from finanza import settori

from .temi import TEMI, Tema
from .widget_comuni import pct, prezzo

STELLA_PIENA = "★"
STELLA_VUOTA = "☆"
TESTO_LETTERE = "#0B1220"   # lettere scure sui fondi chiari dei gruppi (contrasto ≥ 7:1)


def _variazione(x) -> str:
    return pct(x, segno=True, decimali=2) if x is not None else "—"


def base_testo() -> float:
    """Dimensione del testo scelta in Impostazioni (punti): tutto nelle righe è proporzionato a questa."""
    return QApplication.font().pointSizeF() if QApplication.instance() and QApplication.font().pointSizeF() > 0 \
        else 10.0


def disegna_simbolo(p: QPainter, r: QRectF, lettere: str, gruppo: settori.Gruppo | None, quadrato: bool,
                    t: Tema, font: QFont) -> None:
    """Cerchio (azione) o quadrato arrotondato (ETF/ETC) con le lettere del ticker; neutro senza gruppo."""
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    if gruppo is not None:
        fondo, testo, bordo = QColor(gruppo.colore), QColor(TESTO_LETTERE), QColor(gruppo.colore)
    else:   # gruppo sconosciuto: neutro con il bordo, così non sembra «un colore che significa qualcosa»
        fondo, testo, bordo = QColor(t.superficie_alta), QColor(t.testo), QColor(t.testo_secondario)
    p.setPen(QPen(bordo, 1.2))
    p.setBrush(fondo)
    if quadrato:
        p.drawRoundedRect(r, r.width() * 0.24, r.height() * 0.24)
    else:
        p.drawEllipse(r)
    f = QFont(font)
    f.setBold(True)
    fattore = {1: 0.46, 2: 0.40, 3: 0.33}.get(len(lettere), 0.29)
    f.setPixelSize(max(10, int(r.height() * fattore)))   # mai sotto 10 px: si devono leggere
    p.setFont(f)
    p.setPen(testo)
    p.drawText(r, Qt.AlignmentFlag.AlignCenter, lettere)


def icona_simbolo(ticker: str | None, nome: str | None, tipo: str | None, t: Tema, lato: int,
                  font: QFont | None = None, max_lettere: int = 4) -> QPixmap:
    """Lo stesso simbolo come immagine, per le tabelle (Portafoglio). Nelle tabelle il ticker è scritto accanto,
    quindi bastano poche lettere, grandi abbastanza da leggersi."""
    g = settori.gruppo(ticker, tipo, nome)
    rapporto = QApplication.instance().devicePixelRatio() if QApplication.instance() else 1.0
    pm = QPixmap(int(lato * rapporto), int(lato * rapporto))
    pm.setDevicePixelRatio(rapporto)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    disegna_simbolo(p, QRectF(0.75, 0.75, lato - 1.5, lato - 1.5), settori.lettere(ticker, nome)[:max_lettere], g,
                    settori.e_quadrato(g, tipo), t, font or QApplication.font())
    p.end()
    return pm


class SimboloTitolo(QWidget):
    def __init__(self, r: dict):
        super().__init__()
        self.gruppo = settori.gruppo(r.get("ticker"), r.get("tipo"), r.get("nome"))
        self.quadrato = settori.e_quadrato(self.gruppo, r.get("tipo"))
        self.lettere = settori.lettere(r.get("ticker") if isinstance(r.get("ticker"), str) and r.get("ticker")
                                       else r.get("codice"), r.get("nome"))
        self._tema = TEMI["B"]
        tipo = "ETF/ETC" if self.quadrato else "Azione"
        self.setToolTip(f"{tipo} · {settori.spiegazione(self.gruppo)}")

    def applica_tema(self, t: Tema, lato: int) -> None:
        self._tema = t
        self.setFixedSize(lato, lato)
        self.update()

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        disegna_simbolo(p, QRectF(0.75, 0.75, self.width() - 1.5, self.height() - 1.5), self.lettere, self.gruppo,
                        self.quadrato, self._tema, self.font())
        p.end()


class TestoAccorciato(QLabel):
    """Etichetta su una riga che, se non c'è spazio, finisce con «…» invece di allargare la pagina."""

    def __init__(self, testo: str = ""):
        super().__init__()
        self._pieno = testo
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(40)
        self.setText(testo)

    def imposta(self, testo: str) -> None:
        self._pieno = testo
        self._accorcia()

    def testo_pieno(self) -> str:
        return self._pieno

    def resizeEvent(self, e) -> None:  # noqa: N802
        super().resizeEvent(e)
        self._accorcia()

    def _accorcia(self) -> None:
        corto = QFontMetrics(self.font()).elidedText(self._pieno, Qt.TextElideMode.ElideRight, max(10, self.width()))
        if corto != self.text():
            super().setText(corto)
        self.setToolTip(self._pieno if corto != self._pieno else "")

    def changeEvent(self, e) -> None:  # noqa: N802
        super().changeEvent(e)
        if e.type() in (e.Type.FontChange, e.Type.StyleChange):
            self._accorcia()


class RigaTitolo(QFrame):
    apri = Signal(str)           # ticker (o ISIN se il simbolo non è ancora noto)
    stella = Signal(dict)        # la riga di cui cambiare il preferito
    valutaLondra = Signal(str, str)   # ticker di Londra, unità dei prezzi scelta ("" = decide l'app)

    def __init__(self, r: dict, periodo: str = "oggi", preferito: bool = False, tema: Tema | None = None,
                 etichetta_comune: str = ""):
        super().__init__()
        self.r = r
        self.setObjectName("rigaTitolo")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 8, 12, 8)
        lay.setSpacing(10)
        self.pulsante_stella = QToolButton()
        self.pulsante_stella.setObjectName("stella")
        self.pulsante_stella.setAutoRaise(True)
        self.pulsante_stella.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pulsante_stella.clicked.connect(lambda: self.stella.emit(self.r))
        lay.addWidget(self.pulsante_stella)
        self.simbolo = SimboloTitolo(r)
        lay.addWidget(self.simbolo)
        nomi = QVBoxLayout()
        nomi.setSpacing(1)
        self.nome = TestoAccorciato(r.get("nome") or r.get("ticker") or r.get("codice") or "")
        self.nome.setObjectName("nomeTitolo")
        # sotto: simbolo, gruppo (settore o classe) e, se diversa da quella delle altre righe, la data della chiusura
        etichetta = r.get("etichetta") or ""
        sotto = " · ".join(x for x in (r.get("ticker") or r.get("codice") or "",
                                        settori.etichetta(self.simbolo.gruppo)
                                        or ("ETF" if self.simbolo.quadrato else ""),
                                        "" if etichetta and etichetta == etichetta_comune else etichetta,
                                        r.get("motivo_vuoto") or "",
                                        "valuta da confermare (clic destro)" if r.get("valuta_da_confermare")
                                        else "") if x)
        self.sotto = TestoAccorciato(sotto)
        self.sotto.setObjectName("dettaglioTitolo")
        nomi.addWidget(self.nome)
        nomi.addWidget(self.sotto)
        lay.addLayout(nomi, 1)
        destra = QVBoxLayout()
        destra.setSpacing(3)
        p = r.get("prezzo")
        valuta = "?" if r.get("valuta_da_confermare") else (r.get("valuta") or "")
        self.prezzo = QLabel(f"{prezzo(p)} {valuta}".strip() if p is not None else "—")
        self.prezzo.setObjectName("prezzoTitolo")
        self.prezzo.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.variazione = QLabel(_variazione(r.get(periodo)))
        self.variazione.setObjectName("pillola")
        self.variazione.setAlignment(Qt.AlignmentFlag.AlignCenter)
        destra.addWidget(self.prezzo)
        destra.addWidget(self.variazione, 0, Qt.AlignmentFlag.AlignRight)
        lay.addLayout(destra)
        if r.get("valuta_da_confermare"):
            self.setToolTip("La fonte non dice se questi prezzi di Londra sono in pence, sterline o dollari: clic "
                            "destro per sceglierlo. Clic per aprirlo in Analisi.")
        elif r.get("data"):
            self.setToolTip(f"Ultima chiusura del {r['data']:%d/%m/%Y}. Clic per aprirlo in Analisi."
                            + (" Clic destro per la valuta dei prezzi." if r.get("londra") else ""))
        else:
            self.setToolTip((r.get("motivo_vuoto") or "Prezzo non ancora scaricato") + ". Clic per aprirlo in Analisi.")
        self._periodo = periodo
        self.imposta_preferito(preferito)
        self.applica_tema(tema or TEMI["B"])

    def imposta_preferito(self, si: bool) -> None:
        self.preferito = si
        self.pulsante_stella.setText(STELLA_PIENA if si else STELLA_VUOTA)
        self.pulsante_stella.setToolTip("Togli dai preferiti" if si else "Aggiungi ai preferiti")

    def applica_tema(self, t: Tema) -> None:
        x = self.r.get(self._periodo)
        v = round(x or 0, 2)   # «−0,00%» non è una perdita: si colora quello che si legge
        colore = t.verde if v > 0 else t.rosso if v < 0 else t.testo_secondario
        base = base_testo()   # segue «Dimensione del testo» delle Impostazioni
        self.simbolo.applica_tema(t, int(round(base * 3.6)))
        self.variazione.setMinimumWidth(int(round(base * 7.5)))
        self.setStyleSheet(
            f"QFrame#rigaTitolo {{ border-radius: 10px; }}"
            f"QFrame#rigaTitolo:hover {{ background: {t.superficie_alta}; }}"
            f"QLabel#nomeTitolo {{ font-size: {base * 1.3:.1f}pt; font-weight: 600; color: {t.testo}; }}"
            f"QLabel#dettaglioTitolo {{ font-size: {base * 0.95:.1f}pt; color: {t.testo_secondario}; }}"
            f"QLabel#prezzoTitolo {{ font-size: {base * 1.2:.1f}pt; font-weight: 600; color: {t.testo}; }}"
            f"QToolButton#stella {{ font-size: {base * 1.4:.1f}pt;"
            f" color: {t.giallo if self.preferito else t.testo_secondario}; border: none; padding: 0 2px; }}"
            f"QLabel#pillola {{ font-size: {base * 1.05:.1f}pt; color: {colore}; background: {t.sfondo};"
            f" border-radius: 6px; padding: 2px 8px; font-weight: 700; }}")

    def contextMenuEvent(self, e) -> None:  # noqa: N802
        """Per i titoli di Londra: in quale valuta sono scritti i prezzi, quando la fonte non lo dice."""
        if not self.r.get("londra") or not self.r.get("ticker"):
            return
        from PySide6.QtWidgets import QMenu

        from finanza import mercato
        menu = QMenu(self)
        menu.addSection("Prezzi di questo titolo in…")
        scelta_ora = mercato.unita_londra(self.r["ticker"])
        for codice, testo in mercato.UNITA_LONDRA.items():
            a = menu.addAction(testo)
            a.setCheckable(True)
            a.setChecked(codice == scelta_ora)
            a.triggered.connect(lambda _=False, c=codice: self.valutaLondra.emit(self.r["ticker"], c))
        a = menu.addAction("Lascia decidere all'app")
        a.triggered.connect(lambda: self.valutaLondra.emit(self.r["ticker"], ""))
        menu.exec(e.globalPos())

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton:
            self.apri.emit(self.r.get("ticker") or self.r.get("codice") or "")
        super().mouseReleaseEvent(e)


class ListaTitoli(QWidget):
    """Elenco di righe; «vuoto» è il testo mostrato quando non c'è nulla. Con «limite», oltre quel numero di
    righe compare «Mostra tutti (n)»."""

    apri = Signal(str)
    stella = Signal(dict)
    valutaLondra = Signal(str, str)

    def __init__(self, vuoto: str = "", limite: int | None = None, intestazione: bool = True):
        super().__init__()
        self._con_intestazione = intestazione
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(2)
        self._testo_vuoto = vuoto
        self._tema: Tema = TEMI["B"]
        self._limite = limite
        self._tutte = False
        self._ultimo: tuple | None = None
        self.righe: list[RigaTitolo] = []
        self.intestazione: QLabel | None = None
        self.pulsante_tutti: QPushButton | None = None

    def mostra(self, righe: list[dict], periodo: str = "oggi", preferiti: set[str] | None = None) -> None:
        self._ultimo = (righe, periodo, preferiti)
        while self._lay.count():
            w = self._lay.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        self.righe, self.intestazione, self.pulsante_tutti = [], None, None
        preferiti = preferiti or set()
        if not righe:
            l = QLabel(self._testo_vuoto)
            l.setObjectName("testoSecondario")
            l.setWordWrap(True)
            self._lay.addWidget(l)
            return
        # la data della chiusura, se è la stessa per quasi tutti, si scrive una volta sola in testa
        conte = Counter(r.get("etichetta") for r in righe if r.get("etichetta"))
        comune = ""
        if conte and self._con_intestazione:
            etichetta, quante = conte.most_common(1)[0]
            if quante >= max(2, len(righe) // 2):
                comune = etichetta
                testo = etichetta.replace("Chiusura del", "Chiusure del").replace("Chiusura di oggi", "Chiusure di oggi")
                self.intestazione = QLabel(testo + (" (salvo dove indicato)" if quante < len(righe) else ""))
                self.intestazione.setObjectName("testoSecondario")
                self._lay.addWidget(self.intestazione)
        visibili = righe if (self._tutte or not self._limite) else righe[: self._limite]
        for r in visibili:
            chiavi = {str(r.get("ticker") or "").upper(), str(r.get("codice") or "").upper()} - {""}
            w = RigaTitolo(r, periodo, bool(chiavi & preferiti), self._tema, comune)
            w.apri.connect(self.apri.emit)
            w.stella.connect(self.stella.emit)
            w.valutaLondra.connect(self.valutaLondra.emit)
            self._lay.addWidget(w)
            self.righe.append(w)
        if self._limite and len(righe) > self._limite:
            self.pulsante_tutti = QPushButton("Mostra meno" if self._tutte else f"Mostra tutti ({len(righe)})")
            self.pulsante_tutti.setObjectName("collegamento")
            self.pulsante_tutti.setCursor(Qt.CursorShape.PointingHandCursor)
            self.pulsante_tutti.clicked.connect(self._alterna)
            self._lay.addWidget(self.pulsante_tutti, 0, Qt.AlignmentFlag.AlignLeft)

    def _alterna(self) -> None:
        self._tutte = not self._tutte
        if self._ultimo:
            self.mostra(*self._ultimo)
            self.applica_tema(self._tema)

    def applica_tema(self, t: Tema) -> None:
        self._tema = t
        for w in self.righe:
            w.applica_tema(t)

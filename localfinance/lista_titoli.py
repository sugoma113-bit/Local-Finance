"""Liste di titoli in stile app di trading: nome, simbolo, prezzo e variazione colorata, con la stellina
dei preferiti. Un clic sulla riga apre il titolo in Analisi."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QToolButton, QVBoxLayout, QWidget

from .temi import TEMI, Tema
from .widget_comuni import pct, prezzo

STELLA_PIENA = "★"
STELLA_VUOTA = "☆"


def _variazione(x) -> str:
    return pct(x, segno=True, decimali=2) if x is not None else "—"


class RigaTitolo(QFrame):
    apri = Signal(str)           # ticker (o ISIN se il simbolo non è ancora noto)
    stella = Signal(dict)        # la riga di cui cambiare il preferito

    def __init__(self, r: dict, periodo: str = "oggi", preferito: bool = False, tema: Tema | None = None):
        super().__init__()
        self.r = r
        self.setObjectName("rigaTitolo")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 6, 12, 6)
        lay.setSpacing(10)
        self.pulsante_stella = QToolButton()
        self.pulsante_stella.setObjectName("stella")
        self.pulsante_stella.setAutoRaise(True)
        self.pulsante_stella.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pulsante_stella.clicked.connect(lambda: self.stella.emit(self.r))
        lay.addWidget(self.pulsante_stella)
        nomi = QVBoxLayout()
        nomi.setSpacing(0)
        self.nome = QLabel(r.get("nome") or r.get("ticker") or r.get("codice") or "")
        self.nome.setObjectName("nomeTitolo")
        sotto = " · ".join(x for x in (r.get("ticker") or r.get("codice") or "", r.get("tipo") or "",
                                        r.get("area") or "", r.get("etichetta") or r.get("motivo_vuoto") or "")
                           if x)
        self.sotto = QLabel(sotto)
        self.sotto.setObjectName("testoSecondario")
        nomi.addWidget(self.nome)
        nomi.addWidget(self.sotto)
        lay.addLayout(nomi, 1)
        destra = QVBoxLayout()
        destra.setSpacing(2)
        p = r.get("prezzo")
        self.prezzo = QLabel(f"{prezzo(p)} {r.get('valuta') or ''}".strip() if p is not None else "—")
        self.prezzo.setObjectName("prezzoTitolo")
        self.prezzo.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.variazione = QLabel(_variazione(r.get(periodo)))
        self.variazione.setObjectName("pillola")
        self.variazione.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.variazione.setMinimumWidth(78)
        destra.addWidget(self.prezzo)
        destra.addWidget(self.variazione, 0, Qt.AlignmentFlag.AlignRight)
        lay.addLayout(destra)
        if r.get("data"):
            self.setToolTip(f"Ultima chiusura del {r['data']:%d/%m/%Y}. Clic per aprirlo in Analisi.")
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
        colore = t.verde if (x or 0) > 0 else t.rosso if (x or 0) < 0 else t.testo_secondario
        self.setStyleSheet(
            f"QFrame#rigaTitolo {{ border-radius: 8px; }}"
            f"QFrame#rigaTitolo:hover {{ background: {t.superficie_alta}; }}"
            f"QLabel#nomeTitolo, QLabel#prezzoTitolo {{ font-weight: 600; }}"
            f"QToolButton#stella {{ font-size: 18px; color: {t.giallo if self.preferito else t.testo_secondario};"
            f" border: none; padding: 0 4px; }}"
            f"QLabel#pillola {{ color: {colore}; background: {t.sfondo}; border-radius: 6px; padding: 1px 8px;"
            f" font-weight: 600; }}")

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton:
            self.apri.emit(self.r.get("ticker") or self.r.get("codice") or "")
        super().mouseReleaseEvent(e)


class ListaTitoli(QWidget):
    """Elenco di righe; «vuoto» è il testo mostrato quando non c'è nulla."""

    apri = Signal(str)
    stella = Signal(dict)

    def __init__(self, vuoto: str = ""):
        super().__init__()
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(2)
        self._testo_vuoto = vuoto
        self._tema: Tema = TEMI["B"]
        self.righe: list[RigaTitolo] = []

    def mostra(self, righe: list[dict], periodo: str = "oggi", preferiti: set[str] | None = None) -> None:
        while self._lay.count():
            w = self._lay.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        self.righe = []
        preferiti = preferiti or set()
        if not righe:
            l = QLabel(self._testo_vuoto)
            l.setObjectName("testoSecondario")
            l.setWordWrap(True)
            self._lay.addWidget(l)
            return
        for r in righe:
            chiavi = {str(r.get("ticker") or "").upper(), str(r.get("codice") or "").upper()} - {""}
            w = RigaTitolo(r, periodo, bool(chiavi & preferiti), self._tema)
            w.apri.connect(self.apri.emit)
            w.stella.connect(self.stella.emit)
            self._lay.addWidget(w)
            self.righe.append(w)

    def applica_tema(self, t: Tema) -> None:
        self._tema = t
        for w in self.righe:
            w.applica_tema(t)

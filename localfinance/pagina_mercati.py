"""Pagina Mercati: tassi, inflazione, rendimenti e cambi da BCE (e FRED con chiave), con frasi di lettura."""

from __future__ import annotations

import pandas as pd
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from finanza import chiavi, macro
from finanza import grafici as calcoli

from .grafici_widget import GraficoSemplice
from .sezioni import PaginaBase, _etichetta, _riquadro
from .temi import TEMI, Tema
from .widget_comuni import SelettorePeriodo

GRUPPI = ("Area euro", "Cambi", "Stati Uniti")


def _numero(x: float, decimali: int = 2) -> str:
    return f"{x:.{decimali}f}".replace(".", ",")


class SchedaIndicatore(QFrame):
    """Riquadro cliccabile con valore, data e variazione in un anno."""

    scelta = Signal(str)

    def __init__(self, p: dict):
        super().__init__()
        self.codice = p["codice"]
        self.setObjectName("riquadro")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(p["spiegazione"] + "\nClic per vederne il grafico.")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(2)
        lay.addWidget(_etichetta(p["nome"], "testoSecondario"))
        cambio = self.codice.startswith("FX_")
        valore = _numero(p["valore"], 4 if cambio else 2) + ("" if cambio else " %")
        self.valore = QLabel(valore)
        self.valore.setObjectName("numeroGrande")
        lay.addWidget(self.valore)
        var = p.get("variazione_12m")
        if var is None:
            sotto = f"al {p['data']:%d/%m/%Y}"
        elif cambio:
            rel = p["valore"] / p["un_anno_fa"] - 1 if p.get("un_anno_fa") else 0
            sotto = f"{'+' if rel >= 0 else ''}{_numero(rel * 100, 1)}% in un anno · al {p['data']:%d/%m/%Y}"
        else:
            sotto = (f"{'+' if var >= 0 else ''}{_numero(var)} punti in un anno · al {p['data']:%d/%m/%Y}"
                     if abs(var) >= 0.005 else f"invariato in un anno · al {p['data']:%d/%m/%Y}")
        self.sotto = _etichetta(sotto, "testoSecondario")
        lay.addWidget(self.sotto)

    def mousePressEvent(self, e) -> None:  # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton:
            self.scelta.emit(self.codice)


class PaginaMercati(PaginaBase):
    def __init__(self, preferenze):
        super().__init__()
        self.preferenze = preferenze
        self._tema: Tema = TEMI["B"]
        self.schede: dict[str, SchedaIndicatore] = {}
        self._costruisci()
        self.aggiorna()

    def _costruisci(self) -> None:
        testa = QHBoxLayout()
        testa.addWidget(_etichetta("Mercati", "titoloPagina"))
        testa.addStretch(1)
        self.data = _etichetta("", "testoSecondario", a_capo=False)
        testa.addWidget(self.data)
        self.corpo.addLayout(testa)

        self.vuoto, v = _riquadro()
        v.addWidget(_etichetta("Nessun dato ancora", "titoloRiquadro"))
        v.addWidget(_etichetta("Premi «Aggiorna dati» in alto: l'app scarica dalla Banca centrale europea tasso "
                               "ufficiale, inflazione, rendimenti dei titoli di Stato e cambi (non serve nessuna "
                               "chiave).", "testoSecondario"))
        self.corpo.addWidget(self.vuoto)

        self.contenuto = QWidget()
        c = QVBoxLayout(self.contenuto)
        c.setContentsMargins(0, 0, 0, 0)
        c.setSpacing(14)
        riquadro, r = _riquadro()
        r.addWidget(_etichetta("In breve", "titoloRiquadro"))
        self.lettura = _etichetta("")
        self.lettura.setTextFormat(Qt.TextFormat.RichText)
        r.addWidget(self.lettura)
        c.addWidget(riquadro)

        self.contenitore_schede = QVBoxLayout()
        self.contenitore_schede.setSpacing(8)
        c.addLayout(self.contenitore_schede)
        self.nota_fred = _etichetta("", "testoSecondario")
        c.addWidget(self.nota_fred)

        riquadro, g = _riquadro()
        testa_g = QHBoxLayout()
        testa_g.addWidget(_etichetta("Grafico", "titoloRiquadro"))
        testa_g.addStretch(1)
        self.indicatore = QComboBox()
        self.indicatore.setMinimumWidth(260)
        self.indicatore.currentIndexChanged.connect(self._indicatore_cambiato)
        self.confronto = QComboBox()
        self.confronto.setMinimumWidth(240)
        self.confronto.currentIndexChanged.connect(lambda *_: self.aggiorna_grafico())
        testa_g.addWidget(self.indicatore)
        testa_g.addWidget(QLabel("con"))
        testa_g.addWidget(self.confronto)
        g.addLayout(testa_g)
        self.selettore = SelettorePeriodo(str(self.preferenze.valore("mercati/periodo", "5A")))
        self.selettore.periodoCambiato.connect(self._periodo_cambiato)
        g.addWidget(self.selettore)
        self.spiegazione = _etichetta("", "testoSecondario")
        g.addWidget(self.spiegazione)
        self.grafico = GraficoSemplice()
        self.grafico.setMinimumHeight(320)
        g.addWidget(self.grafico)
        c.addWidget(riquadro)
        c.addWidget(_etichetta("Fonti: Banca centrale europea (Data Portal) e, con la chiave gratuita, FRED della "
                               "Federal Reserve di St. Louis. Frasi descrittive, nessuna previsione.", "testoSecondario"))
        self.corpo.addWidget(self.contenuto)
        self.corpo.addStretch(1)

    def applica_tema(self, t: Tema) -> None:
        self._tema = t
        self.grafico.applica_tema(t)
        self.aggiorna_grafico()

    # ------------------------------------------------------------------ dati
    def aggiorna(self) -> None:
        quadro = macro.quadro()
        self.vuoto.setVisible(not quadro)
        self.contenuto.setVisible(bool(quadro))
        quando = macro.aggiornato_il()
        self.data.setText(f"Aggiornati il {pd.Timestamp(quando):%d/%m/%Y alle %H:%M}" if quando else "")
        if not quadro:
            return
        frasi = macro.lettura()
        self.lettura.setText("".join(f"<p style='margin:0 0 6px 0'>• {f}</p>" for f in frasi))
        # schede raggruppate
        while self.contenitore_schede.count():
            item = self.contenitore_schede.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout():
                _svuota(item.layout())
        self.schede = {}
        per_gruppo: dict[str, list[dict]] = {}
        for p in quadro:
            gruppo = "Cambi" if p["codice"].startswith("FX_") else p["gruppo"]
            per_gruppo.setdefault(gruppo, []).append(p)
        for gruppo in GRUPPI:
            voci = per_gruppo.get(gruppo)
            if not voci:
                continue
            self.contenitore_schede.addWidget(_etichetta(gruppo, "titoloRiquadro"))
            griglia = QGridLayout()
            griglia.setHorizontalSpacing(12)
            griglia.setVerticalSpacing(12)
            for i, p in enumerate(voci):
                s = SchedaIndicatore(p)
                s.scelta.connect(self.mostra)
                self.schede[p["codice"]] = s
                griglia.addWidget(s, i // 4, i % 4)
            for col in range(4):
                griglia.setColumnStretch(col, 1)
            self.contenitore_schede.addLayout(griglia)
        fred = chiavi.presente("fred")
        self.nota_fred.setText("" if fred else "Per tassi, rendimenti e inflazione degli Stati Uniti serve la chiave "
                               "gratuita FRED: aggiungila in Impostazioni → Fonti e chiavi, poi premi «Aggiorna dati».")
        self.nota_fred.setVisible(not fred)
        # elenco del grafico
        attuale = self.indicatore.currentData() or self.preferenze.valore("mercati/indicatore", "BCE_DFR")
        confronto = self.confronto.currentData() or self.preferenze.valore("mercati/confronto", "BCE_HICP")
        for combo in (self.indicatore, self.confronto):
            combo.blockSignals(True)
            combo.clear()
        self.confronto.addItem("— nessun confronto —", None)
        for p in quadro:
            self.indicatore.addItem(p["nome"], p["codice"])
            self.confronto.addItem(p["nome"], p["codice"])
        self.indicatore.setCurrentIndex(max(0, self.indicatore.findData(attuale)))
        self.confronto.setCurrentIndex(max(0, self.confronto.findData(confronto)))
        for combo in (self.indicatore, self.confronto):
            combo.blockSignals(False)
        self._indicatore_cambiato()

    def mostra(self, codice: str) -> None:
        i = self.indicatore.findData(codice)
        if i >= 0:
            self.indicatore.setCurrentIndex(i)
            self.grafico.setFocus()

    def _indicatore_cambiato(self, *_):
        codice = self.indicatore.currentData()
        if not codice:
            return
        self.preferenze.scrivi("mercati/indicatore", codice)
        s = macro.serie(codice)
        if len(s):
            self.selettore.imposta_limiti(s.index[0].date(), s.index[-1].date())
        ind = macro.indicatore(codice) or {}
        self.spiegazione.setText(ind.get("spiegazione", ""))
        for k, sc in self.schede.items():
            sc.setProperty("scelto", k == codice)
            sc.setStyleSheet(f"#riquadro {{ border: 1px solid {self._tema.principale}; }}" if k == codice else "")
        self.aggiorna_grafico()

    def _periodo_cambiato(self, *_):
        self.preferenze.scrivi("mercati/periodo", self.selettore.chiave or "")
        self.aggiorna_grafico()

    def aggiorna_grafico(self) -> None:
        codice = self.indicatore.currentData()
        self.grafico.pulisci()
        if not codice or self.selettore.inizio is None:
            return
        self.preferenze.scrivi("mercati/confronto", self.confronto.currentData() or "")
        tracce = []
        for c in (codice, self.confronto.currentData()):
            if not c or (tracce and c == codice):
                continue
            s = calcoli.taglia(macro.serie(c), self.selettore.inizio, self.selettore.fine)
            if len(s):
                ind = macro.indicatore(c) or {"nome": c}
                tracce.append({"nome": ind["nome"], "date": s.index, "valori": s.to_numpy(),
                               "asse": "destra" if tracce and (c.startswith("FX_") != codice.startswith("FX_")) else None})
        if tracce:
            self.grafico.linee(tracce)
            self.grafico.getPlotItem().setLabel("left", "valore" if codice.startswith("FX_") else "%")


def _svuota(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().deleteLater()
        elif item.layout():
            _svuota(item.layout())


__all__ = ["PaginaMercati"]

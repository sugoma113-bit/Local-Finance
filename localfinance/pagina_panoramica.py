"""Panoramica: la pagina iniziale con valore, andamento, avvisi da guardare oggi, migliori e peggiori."""

from __future__ import annotations

import pandas as pd
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from finanza import grafici as calcoli
from finanza import bilancio as bil
from finanza import operazioni as ops
from finanza import panoramica as pano

from .grafici_widget import GraficoSemplice
from .sezioni import PaginaBase, _etichetta, _riquadro
from .temi import TEMI, Tema
from .widget_comuni import SelettorePeriodo, colora, euro, pct, riquadro_numero

OGGETTI_AVVISO = {"rosso": "avvisoRosso", "giallo": "avvisoGiallo", "blu": "avvisoBlu"}


class PaginaPanoramica(PaginaBase):
    vaiA = Signal(str)
    apriAnalisi = Signal(str)
    aggiungiOperazione = Signal()
    creaDemo = Signal()

    def __init__(self, preferenze):
        super().__init__()
        self.preferenze = preferenze
        self._tema: Tema = TEMI["B"]
        self.valutazione: ops.Valutazione | None = None
        self.serie = pd.DataFrame()
        self.avvisi: list[dict] = []
        self._tutti = False
        self._costruisci()
        self.aggiorna()

    def _costruisci(self) -> None:
        testa = QHBoxLayout()
        testa.addWidget(_etichetta("Panoramica", "titoloPagina"))
        self.chip_demo = QLabel("DEMO")
        self.chip_demo.setObjectName("etichettaDemo")
        self.chip_demo.setToolTip("Nel portafoglio ci sono dati dimostrativi.")
        testa.addWidget(self.chip_demo)
        testa.addStretch(1)
        self.data = _etichetta("", "testoSecondario", a_capo=False)
        testa.addWidget(self.data)
        self.corpo.addLayout(testa)

        # benvenuto
        self.benvenuto, b = _riquadro()
        b.addWidget(_etichetta("Benvenuto in Local Finance", "titoloRiquadro"))
        b.addWidget(_etichetta(
            "Qui vedrai il valore del tuo portafoglio, come sta andando e le cose da guardare oggi (stop vicini, "
            "segnali comparsi, prezzi da aggiornare). Per cominciare inserisci le tue operazioni, oppure prova "
            "con i dati dimostrativi: sono inventati, segnati con DEMO e si cancellano con un clic.",
            "testoSecondario"))
        r = QHBoxLayout()
        primo = QPushButton("Aggiungi la prima operazione")
        primo.setObjectName("principale")
        primo.clicked.connect(self.aggiungiOperazione.emit)
        prova = QPushButton("Prova con dati dimostrativi")
        prova.clicked.connect(self.creaDemo.emit)
        analisi = QPushButton("Analizza uno strumento")
        analisi.clicked.connect(lambda: self.vaiA.emit("analisi"))
        for w in (primo, prova, analisi):
            r.addWidget(w)
        r.addStretch(1)
        b.addLayout(r)
        self.corpo.addWidget(self.benvenuto)

        self.contenuto = QWidget()
        c = QVBoxLayout(self.contenuto)
        c.setContentsMargins(0, 0, 0, 0)
        c.setSpacing(14)
        numeri = QHBoxLayout()
        numeri.setSpacing(14)
        f1, self.valore_totale, self.sotto_totale = riquadro_numero("Patrimonio netto")
        f1.setToolTip("Saldo dei conti del Bilancio più il valore degli investimenti del Portafoglio.")
        f2, self.valore_oggi, self.sotto_oggi = riquadro_numero("Oggi")
        f3, self.valore_guadagno, self.sotto_guadagno = riquadro_numero("Guadagno totale")
        f4, self.valore_periodo, self.sotto_periodo = riquadro_numero("Rendimento nel periodo")
        for f in (f1, f2, f3, f4):
            numeri.addWidget(f, 1)
        c.addLayout(numeri)

        riquadro, g = _riquadro()
        testa_g = QHBoxLayout()
        testa_g.addWidget(_etichetta("Nel tempo", "titoloRiquadro"))
        testa_g.addStretch(1)
        self.vista = QComboBox()
        self.vista.addItem("Patrimonio netto: conti e investimenti", "patrimonio")
        self.vista.addItem("Portafoglio: valore e soldi versati", "portafoglio")
        self.vista.setCurrentIndex(max(0, self.vista.findData(self.preferenze.valore("panoramica/vista", "patrimonio"))))
        self.vista.currentIndexChanged.connect(self._vista_cambiata)
        testa_g.addWidget(self.vista)
        g.addLayout(testa_g)
        self.selettore = SelettorePeriodo(str(self.preferenze.valore("panoramica/periodo", "1A")))
        self.selettore.periodoCambiato.connect(self._periodo_cambiato)
        g.addWidget(self.selettore)
        self.grafico = GraficoSemplice()
        self.grafico.setMinimumHeight(260)
        g.addWidget(self.grafico)
        c.addWidget(riquadro)

        riga = QHBoxLayout()
        riga.setSpacing(14)
        riquadro, a = _riquadro()
        testa_a = QHBoxLayout()
        testa_a.addWidget(_etichetta("Da guardare oggi", "titoloRiquadro"))
        testa_a.addStretch(1)
        self.pulsante_tutti = QPushButton("Mostra tutti")
        self.pulsante_tutti.clicked.connect(self._alterna_tutti)
        testa_a.addWidget(self.pulsante_tutti)
        a.addLayout(testa_a)
        self.lista_avvisi = QVBoxLayout()
        self.lista_avvisi.setSpacing(8)
        a.addLayout(self.lista_avvisi)
        a.addStretch(1)
        riga.addWidget(riquadro, 3)

        riquadro, m = _riquadro()
        m.addWidget(_etichetta("Migliori e peggiori", "titoloRiquadro"))
        griglia = QGridLayout()
        griglia.setHorizontalSpacing(16)
        griglia.setVerticalSpacing(6)
        self.voci_mp: dict[str, QLabel] = {}
        for i, (chiave, titolo) in enumerate((("migliore", "Migliore dall'acquisto"),
                                             ("peggiore", "Peggiore dall'acquisto"),
                                             ("oggi_migliore", "Migliore di oggi"),
                                             ("oggi_peggiore", "Peggiore di oggi"))):
            griglia.addWidget(_etichetta(titolo, "testoSecondario"), i, 0)
            v = _etichetta("—")
            self.voci_mp[chiave] = v
            griglia.addWidget(v, i, 1)
        griglia.setColumnStretch(1, 1)
        m.addLayout(griglia)
        apri = QPushButton("Apri il portafoglio")
        apri.clicked.connect(lambda: self.vaiA.emit("portafoglio"))
        r = QHBoxLayout()
        r.addWidget(apri)
        r.addStretch(1)
        m.addStretch(1)
        m.addLayout(r)
        riga.addWidget(riquadro, 2)
        c.addLayout(riga)
        c.addWidget(_etichetta("Numeri calcolati sui prezzi salvati: premi «Aggiorna dati» per quelli di oggi. "
                               "Non è consulenza finanziaria.", "testoSecondario"))
        self.corpo.addWidget(self.contenuto)
        self.corpo.addStretch(1)

    def applica_tema(self, t: Tema) -> None:
        self._tema = t
        self.grafico.applica_tema(t)
        self.aggiorna()

    # ------------------------------------------------------------------ dati
    def aggiorna(self, segnali: dict | None = None) -> None:
        self.valutazione = ops.valuta()
        saldi = bil.saldi()
        ha_conti = len(saldi) > 0
        vuoto = self.valutazione.totali["operazioni"] == 0 and not ha_conti
        self.benvenuto.setVisible(vuoto)
        self.contenuto.setVisible(not vuoto)
        self.chip_demo.setVisible(bool(self.valutazione.totali["demo"]) or bil.ha_demo())
        if vuoto:
            self.data.setText("")
            self.avvisi = []
            return
        self.serie = ops.serie_valore()
        self.patrimonio = bil.serie_patrimonio()
        t = self.valutazione.totali
        self.data.setText(f"Prezzi al {t['ultimo_giorno']:%d/%m/%Y}" if t["ultimo_giorno"] else "")
        conti_tot = float(saldi["saldo"].sum()) if ha_conti else 0.0
        self.valore_totale.setText(euro(t["valore"] + conti_tot))
        self.sotto_totale.setText(f"investimenti {euro(t['valore'], 0)} · conti {euro(conti_tot, 0)}" if ha_conti
                                  else f"{t['posizioni']} titoli · aggiungi i conti nel Bilancio")
        self.valore_oggi.setText(euro(t["oggi"], segno=True) if t["oggi"] is not None else "—")
        colora(self.valore_oggi, t["oggi"], self._tema)
        self.sotto_oggi.setText(pct(t["oggi_pct"], decimali=2) if t["oggi_pct"] is not None else "")
        self.valore_guadagno.setText(euro(t["guadagno_totale"], segno=True))
        colora(self.valore_guadagno, t["guadagno_totale"], self._tema)
        self.sotto_guadagno.setText(f"{pct(t['guadagno_totale_pct'])} · dividendi {euro(t['dividendi'], 0)}")
        self._limiti()
        self.aggiorna_grafico()
        self.avvisi = pano.avvisi(self.valutazione, segnali=segnali)
        self.mostra_avvisi()
        self.mostra_migliori_peggiori()

    def _periodo_cambiato(self, *_):
        self.preferenze.scrivi("panoramica/periodo", self.selettore.chiave or "")
        self.aggiorna_grafico()

    def _vista_cambiata(self, *_):
        self.preferenze.scrivi("panoramica/vista", self.vista.currentData())
        self._limiti()
        self.aggiorna_grafico()

    def _limiti(self) -> None:
        base = self.patrimonio if self.vista.currentData() == "patrimonio" and len(self.patrimonio) else self.serie
        if len(base):
            self.selettore.imposta_limiti(base.index[0].date(), base.index[-1].date())

    def aggiorna_grafico(self) -> None:
        s = self.serie
        if len(s) and self.selettore.inizio is not None:
            s = calcoli.taglia(s, self.selettore.inizio, self.selettore.fine)
        self.grafico.pulisci()
        patrimonio = getattr(self, "patrimonio", None)
        if self.vista.currentData() == "patrimonio" and patrimonio is not None and len(patrimonio):
            p = patrimonio
            if self.selettore.inizio is not None:
                p = calcoli.taglia(p, self.selettore.inizio, self.selettore.fine)
            if len(p):
                t = self._tema
                self.grafico.linee([{"nome": "Patrimonio netto", "date": p.index, "valori": p["totale"].to_numpy()},
                                    {"nome": "Conti", "date": p.index, "valori": p["conti"].to_numpy(), "colore": t.giallo},
                                    {"nome": "Investimenti", "date": p.index, "valori": p["investimenti"].to_numpy(),
                                     "colore": t.verde}])
        if len(s) < 1:
            self.valore_periodo.setText("—")
            self.sotto_periodo.setText("nessun investimento")
            return
        if self.vista.currentData() != "patrimonio" or patrimonio is None or len(patrimonio) == 0:
            self.grafico.linee([{"nome": "Valore", "date": s.index, "valori": s["valore"].to_numpy()},
                                {"nome": "Soldi versati (netti)", "date": s.index, "valori": s["versato"].to_numpy()}])
        if len(s) >= 2 and s["indice"].iloc[0] > 0:
            r = float(s["indice"].iloc[-1] / s["indice"].iloc[0] - 1)
            self.valore_periodo.setText(pct(r))
            colora(self.valore_periodo, r, self._tema)
            self.sotto_periodo.setText(f"dal {s.index[0]:%d/%m/%Y} al {s.index[-1]:%d/%m/%Y}")
        else:
            self.valore_periodo.setText("—")
            self.sotto_periodo.setText("periodo troppo breve")

    def _alterna_tutti(self) -> None:
        self._tutti = not self._tutti
        self.mostra_avvisi()

    def mostra_avvisi(self) -> None:
        while self.lista_avvisi.count():
            w = self.lista_avvisi.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        mostrati = self.avvisi if self._tutti else self.avvisi[:pano.MASSIMO_AVVISI]
        if not self.avvisi:
            self.lista_avvisi.addWidget(_etichetta("Niente di particolare oggi: nessuno stop vicino né segnali "
                                                   "nuovi sui tuoi titoli.", "testoSecondario"))
        for a in mostrati:
            f = QFrame()
            f.setObjectName(OGGETTI_AVVISO[a["livello"]])
            r = QHBoxLayout(f)
            r.setContentsMargins(12, 8, 8, 8)
            r.addWidget(_etichetta(a["testo"]), 1)
            if a.get("ticker") and a["tipo"] != "demo":
                b = QPushButton("Apri")
                b.setToolTip(f"Apri {a['ticker']} in Analisi")
                b.clicked.connect(lambda _=False, t=a["ticker"]: self.apriAnalisi.emit(t))
                r.addWidget(b)
            self.lista_avvisi.addWidget(f)
        altri = len(self.avvisi) - pano.MASSIMO_AVVISI
        self.pulsante_tutti.setVisible(altri > 0)
        self.pulsante_tutti.setText("Mostra meno" if self._tutti else f"Mostra tutti ({len(self.avvisi)})")

    def mostra_migliori_peggiori(self) -> None:
        mp = pano.migliori_peggiori(self.valutazione)
        t = self._tema
        for chiave, etichetta in self.voci_mp.items():
            r = mp[chiave]
            if r is None:
                etichetta.setText("—")
                etichetta.setStyleSheet("")
                continue
            valore = r["oggi_pct"] if chiave.startswith("oggi") else r["guadagno_pct"]
            nome = r["nome"] or r["ticker"]
            etichetta.setText(f"{nome}  {pct(valore)}")
            etichetta.setStyleSheet(f"color: {t.verde if valore > 0 else t.rosso if valore < 0 else t.testo};")


__all__ = ["PaginaPanoramica"]

"""Pagina Pianifica: scenari futuri, piano di accumulo, quante azioni comprare, prova dello stop."""

from __future__ import annotations

import math

import pandas as pd
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from finanza import pianifica as pf

from .grafici_widget import GraficoSemplice
from .pagina_dati import _tabella, adatta_altezza
from .sezioni import PaginaBase, _etichetta, _riquadro
from .temi import TEMI, Tema
from .widget_comuni import (
    CasellaImporto,
    GrigliaAdattabile,
    Pila,
    colora,
    euro,
    pct,
    prezzo,
    quantita,
    riquadro_numero,
    senza_scorrimento_laterale,
)

SCHEDE = (("futuro", "Futuro"), ("piano", "Piano di accumulo"), ("azioni", "Quante azioni"), ("stop", "Prova dello stop"))
CASUALITA = ((0.5, "metà del passato"), (1.0, "come nel passato"), (1.5, "una volta e mezza"), (2.0, "il doppio"))


def _soldi(massimo: float = 10_000_000, passo: float = 100, valore: float = 0) -> QDoubleSpinBox:
    c = CasellaImporto()
    c.setRange(0, massimo)
    c.setDecimals(2)
    c.setSingleStep(passo)
    c.setGroupSeparatorShown(True)
    c.setSuffix(" €")
    c.setValue(valore)
    c.setMinimumWidth(140)
    return c


def _percento(minimo: float, massimo: float, valore: float, decimali: int = 1) -> QDoubleSpinBox:
    c = QDoubleSpinBox()
    c.setRange(minimo, massimo)
    c.setDecimals(decimali)
    c.setSingleStep(0.5)
    c.setSuffix(" %")
    c.setValue(valore)
    return c


def _griglia(campi: list[tuple[str, QWidget]], colonne: int = 3) -> QWidget:
    """Campi con l'etichetta sopra; con la finestra stretta o il testo grande le colonne si riducono."""
    celle = []
    for etichetta, campo in campi:
        if isinstance(campo, QComboBox):   # le voci lunghe si leggono intere nella tendina, non allargano la griglia
            campo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            campo.setMinimumContentsLength(14)
            if not campo.toolTip():   # se la voce scelta è accorciata, il suggerimento la mostra intera
                campo.currentTextChanged.connect(campo.setToolTip)
        cella = QWidget()
        v = QVBoxLayout(cella)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        v.addWidget(_etichetta(etichetta, "testoSecondario"))
        v.addWidget(campo)
        celle.append(cella)
    return GrigliaAdattabile(celle, colonne=colonne, spazio=16, spazio_verticale=10, minimo=170)


def _frasi(etichetta: QLabel, frasi: list[str]) -> None:
    etichetta.setText("".join(f"<p style='margin:0 0 6px 0'>• {f}</p>" for f in frasi))


class PaginaPianifica(PaginaBase):
    avviso = Signal(str)

    def __init__(self, preferenze):
        super().__init__()
        self.preferenze = preferenze
        self._tema: Tema = TEMI["B"]
        self._costruisci()
        self.aggiorna_fonti()

    # --------------------------------------------------------------- struttura
    def _costruisci(self) -> None:
        self.corpo.addWidget(_etichetta("Pianifica", "titoloPagina"))
        self.corpo.addWidget(_etichetta(
            "Strumenti per decidere con i numeri davanti. Sono calcoli su dati passati o su ipotesi che scegli tu: "
            "mostrano cosa potrebbe succedere, non cosa succederà.", "testoSecondario"))
        schede = QHBoxLayout()
        schede.setSpacing(4)
        self._gruppo = QButtonGroup(self)
        self.pulsanti_schede: dict[str, QPushButton] = {}
        self.pile = Pila()
        for k, testo in SCHEDE:
            b = QPushButton(testo)
            b.setCheckable(True)
            b.setObjectName("pulsantePeriodo")
            b.clicked.connect(lambda _=False, c=k: self.scegli_scheda(c))
            self._gruppo.addButton(b)
            self.pulsanti_schede[k] = b
            schede.addWidget(b)
        schede.addStretch(1)
        self.corpo.addLayout(schede)
        self.pile.addWidget(self._scheda_futuro())
        self.pile.addWidget(self._scheda_piano())
        self.pile.addWidget(self._scheda_azioni())
        self.pile.addWidget(self._scheda_stop())
        self.corpo.addWidget(self.pile)
        self.corpo.addWidget(_etichetta("Non è consulenza finanziaria: rendimenti passati e scenari simulati non "
                                        "garantiscono risultati futuri. Tasse e costi non sono considerati.",
                                        "testoSecondario"))
        self.corpo.addStretch(1)
        self.scegli_scheda(str(self.preferenze.valore("pianifica/scheda", "futuro")))

    def scegli_scheda(self, chiave: str) -> None:
        chiavi = [k for k, _ in SCHEDE]
        if chiave not in chiavi:
            chiave = "futuro"
        self.pile.setCurrentIndex(chiavi.index(chiave))
        self.pulsanti_schede[chiave].setChecked(True)
        self.preferenze.scrivi("pianifica/scheda", chiave)

    @property
    def scheda(self) -> str:
        return SCHEDE[self.pile.currentIndex()][0]

    # ------------------------------------------------------------------ futuro
    def _scheda_futuro(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)
        riquadro, r = _riquadro()
        r.addWidget(_etichetta("Come potrebbe andare", "titoloRiquadro"))
        r.addWidget(_etichetta(
            "L'app crea migliaia di futuri possibili rimescolando i mesi realmente avvenuti nella storia scelta, "
            "con i tuoi versamenti. Il risultato è un ventaglio: la linea centrale è lo scenario tipico.",
            "testoSecondario"))
        self.fonte_futuro = QComboBox()
        self.fonte_futuro.setMinimumWidth(260)
        self._fonte_scelta = False  # finché non scegli tu, si propone il portafoglio appena c'è
        self.fonte_futuro.activated.connect(lambda *_: setattr(self, "_fonte_scelta", True))
        self.capitale = _soldi()
        self.versamento = _soldi(100_000, 50)
        self.anni = QSpinBox()
        self.anni.setRange(1, 50)
        self.anni.setValue(10)
        self.anni.setSuffix(" anni")
        self.casualita = QComboBox()
        for v, testo in CASUALITA:
            self.casualita.addItem(testo.capitalize(), v)   # «Oscillazioni» è già scritto sopra
        self.casualita.setCurrentIndex(1)
        self.casualita.setToolTip("Quanto ampie sono le oscillazioni rispetto alla storia scelta.")
        self.modo_rendimento = QComboBox()
        self.modo_rendimento.addItem("Ipotetico (prudente)", "scelto")
        self.modo_rendimento.setItemData(0, "Rendimento ipotetico, consigliato: prudente", Qt.ItemDataRole.ToolTipRole)
        self.modo_rendimento.addItem("Come nel passato", None)
        self.modo_rendimento.setItemData(1, "Rendimento come nel passato: servono almeno 3 anni di prezzi",
                                         Qt.ItemDataRole.ToolTipRole)
        self.rendimento_scelto = _percento(-20, 30, 5.0)
        self.rendimento_scelto.setToolTip("Ipotesi prudenti di lungo periodo: azioni ed ETF azionari 5%, "
                                          "obbligazioni 2,5%, oro e materie prime 3,5%. Puoi cambiarla.")
        self._rendimento_toccato = False
        self.rendimento_scelto.valueChanged.connect(lambda *_: setattr(self, "_rendimento_toccato", True))
        self.modo_rendimento.currentIndexChanged.connect(
            lambda *_: self.rendimento_scelto.setEnabled(self.modo_rendimento.currentData() == "scelto"))
        self.fonte_futuro.currentIndexChanged.connect(self._proponi_rendimento)
        self.obiettivo = _soldi(100_000_000, 1000)
        self.obiettivo.setSpecialValueText("nessuno")
        r.addWidget(_griglia([("Su cosa", self.fonte_futuro), ("Capitale di partenza", self.capitale),
                              ("Versamento al mese", self.versamento), ("Per quanto tempo", self.anni),
                              ("Oscillazioni", self.casualita), ("Rendimento", self.modo_rendimento),
                              ("Rendimento annuo", self.rendimento_scelto),
                              ("Obiettivo (facoltativo)", self.obiettivo)], colonne=4))
        b = QHBoxLayout()
        self.pulsante_simula = QPushButton("Calcola gli scenari")
        self.pulsante_simula.setObjectName("principale")
        self.pulsante_simula.clicked.connect(self.simula)
        b.addWidget(self.pulsante_simula)
        b.addStretch(1)
        r.addLayout(b)
        self.info_futuro = _etichetta("", "testoSecondario")
        r.addWidget(self.info_futuro)
        self.errore_futuro = _etichetta("", "notaErrore")
        r.addWidget(self.errore_futuro)
        lay.addWidget(riquadro)

        self.risultato_futuro = QWidget()
        rf = QVBoxLayout(self.risultato_futuro)
        rf.setContentsMargins(0, 0, 0, 0)
        rf.setSpacing(14)
        numeri = QHBoxLayout()
        numeri.setSpacing(14)
        f1, self.n_mediana, self.s_mediana = riquadro_numero("Valore finale tipico")
        f2, self.n_fascia, self.s_fascia = riquadro_numero("In 8 scenari su 10")
        f3, self.n_versato, self.s_versato = riquadro_numero("Soldi versati")
        f4, self.n_prob, self.s_prob = riquadro_numero("Probabilità")
        for f in (f1, f2, f3, f4):
            numeri.addWidget(f, 1)
        rf.addLayout(numeri)
        riquadro, g = _riquadro()
        g.addWidget(_etichetta("Ventaglio degli scenari", "titoloRiquadro"))
        self.grafico_futuro = GraficoSemplice()
        self.grafico_futuro.setMinimumHeight(340)
        g.addWidget(self.grafico_futuro)
        self.frasi_futuro = _etichetta("")
        self.frasi_futuro.setTextFormat(Qt.TextFormat.RichText)
        g.addWidget(self.frasi_futuro)
        self.nota_futuro = _etichetta("", "testoSecondario")
        g.addWidget(self.nota_futuro)
        rf.addWidget(riquadro)
        self.risultato_futuro.setVisible(False)
        lay.addWidget(self.risultato_futuro)
        lay.addStretch(1)
        return w

    def aggiorna_fonti(self) -> None:
        """Strumenti e portafoglio disponibili; valori di partenza presi dal portafoglio."""
        elenco = pf.fonti()
        strumenti = [(k, n) for k, n in elenco if k != pf.PORTAFOGLIO]
        for combo, voci, vuoto in ((self.fonte_futuro, elenco, None), (self.fonte_rate, elenco, None),
                                   (self.fonte_stop, strumenti, None), (self.titolo_azioni, strumenti, "— nessuno —")):
            attuale = combo.currentData()
            combo.blockSignals(True)
            combo.clear()
            if vuoto:
                combo.addItem(vuoto, None)
            for k, n in voci:
                combo.addItem(n, k)
            i = combo.findData(attuale)
            combo.setCurrentIndex(i if i >= 0 else 0)
            combo.blockSignals(False)
        if not self._fonte_scelta and elenco and elenco[0][0] == pf.PORTAFOGLIO:
            self.fonte_futuro.setCurrentIndex(0)
        vuoto = len(elenco) == 0
        self.pulsante_simula.setEnabled(not vuoto)
        self.errore_futuro.setText("")
        self.info_futuro.setText("Qui vedrai come potrebbe andare un investimento negli anni. Per iniziare serve uno "
                                 "strumento con almeno 60 giorni di prezzi: aggiungilo nella pagina Dati o prova i "
                                 "dati dimostrativi dal Portafoglio." if vuoto else "")
        self._proponi_rendimento()
        self.pulsante_stop.setEnabled(bool(strumenti))
        self.pulsante_rate.setEnabled(not vuoto)
        if self.capitale.value() == 0:
            s = pf.suggerimenti_acquisto(None)
            self.capitale.setValue(s["capitale"])
            self.capitale_azioni.setValue(s["capitale"] or 10_000)
            self._capitale_titoli, self._liquidita = s["capitale"], s["liquidita"]
            self.con_liquidita.setVisible(s["liquidita"] > 0)
            self.con_liquidita.setText(f"Conta anche la liquidità sul conto del broker ({euro(s['liquidita'], 0)})")

    def _proponi_rendimento(self, *_) -> None:
        """Propone l'ipotesi prudente adatta allo strumento scelto, se non l'hai cambiata tu."""
        if self._rendimento_toccato:
            return
        valore, _ = pf.rendimento_prudente(self.fonte_futuro.currentData())
        self.rendimento_scelto.blockSignals(True)
        self.rendimento_scelto.setValue(valore)
        self.rendimento_scelto.blockSignals(False)

    def simula(self) -> None:
        chiave = self.fonte_futuro.currentData()
        if chiave is None:
            return
        rendimento = self.rendimento_scelto.value() / 100 if self.modo_rendimento.currentData() == "scelto" else None
        try:
            r = pf.simula(chiave, self.capitale.value(), self.versamento.value(), self.anni.value(),
                          self.casualita.currentData(), rendimento, self.obiettivo.value() or None)
        except ValueError as e:
            self.errore_futuro.setText(str(e))
            self.risultato_futuro.setVisible(False)
            return
        self.errore_futuro.setText("")
        self.ultimo_scenario = r
        st = r["statistiche"]
        self.n_mediana.setText(euro(st["mediana"], 0))
        if self.modo_rendimento.currentData() == "scelto":
            proposto, _ = pf.rendimento_prudente(self.fonte_futuro.currentData())
            if abs(self.rendimento_scelto.value() - proposto) < 0.05:
                ipotesi = f"con un rendimento del {pct(r['rendimento_usato'], segno=False)} l'anno (ipotesi prudente)"
            else:
                prudente = f"{proposto:.1f}".replace(".", ",")
                ipotesi = (f"con un rendimento del {pct(r['rendimento_usato'], segno=False)} l'anno (scelto da te; "
                           f"l'ipotesi prudente è {prudente}%)")
        else:
            ipotesi = f"con il rendimento del passato ({pct(r['rendimento_usato'], segno=False)} l'anno" + \
                (", limitato)" if r.get("limitato") else ")")
        self.s_mediana.setText(f"tra {st['anni']:.0f} anni {ipotesi} · netto di tasse e bollo circa "
                               f"{euro(r['mediana_netta'], 0)} · circa {euro(st['mediana'] / r['fattore_inflazione'], 0)}"
                               " di oggi")
        self.n_fascia.setText(f"{euro(st['p10'], 0)} – {euro(st['p90'], 0)}")
        self.s_fascia.setText("il 10% va peggio, il 10% meglio")
        self.n_versato.setText(euro(st["versato"], 0))
        self.s_versato.setText(f"{euro(self.capitale.value(), 0)} subito + {euro(self.versamento.value(), 0)} al mese")
        if "prob_obiettivo" in st:
            self.n_prob.setText(pct(st["prob_obiettivo"], segno=False, decimali=0))
            self.s_prob.setText(f"di arrivare a {euro(st['obiettivo'], 0)}")
            colora(self.n_prob, st["prob_obiettivo"] - 0.5, self._tema)
        else:
            self.n_prob.setText(pct(st["prob_perdita"], segno=False, decimali=0))
            self.s_prob.setText("di finire sotto i soldi versati")
            self.n_prob.setStyleSheet("")
        self.grafico_futuro.ventaglio(r["ventaglio"])
        frasi = list(r["frasi"])
        if r["necessari"]:
            n = r["necessari"]
            frasi.append(f"Per arrivare a {euro(st['obiettivo'], 0)} servirebbero circa {euro(n[0.5], 0)} al mese "
                         f"in metà degli scenari, {euro(n[0.75], 0)} in 3 su 4, {euro(n[0.9], 0)} in 9 su 10.")
        _frasi(self.frasi_futuro, frasi)
        s = r["storico"]
        fonte = r["fonte"]
        nota = (f"Storia usata: {fonte.nome}, dal {fonte.dal:%d/%m/%Y} al {fonte.al:%d/%m/%Y} "
                f"({str(round(s['anni'], 1)).replace('.', ',')} anni): "
                f"rendimento annuo {pct(s['rendimento_annuo'])}, oscillazione annua {pct(s['volatilita_annua'], segno=False)}. "
                f"Negli scenari: rendimento {pct(r['rendimento_usato'])}, oscillazione "
                f"{pct(r['volatilita_usata'], segno=False)}.")
        if s["anni"] < 5:
            nota += (" La storia è breve: il ventaglio dipende molto da quegli anni, che potrebbero essere "
                     "stati particolarmente buoni o cattivi.")
        if not fonte.in_euro:
            nota += " Manca il cambio BCE: i rendimenti sono nella valuta dello strumento."
        self.nota_futuro.setText(nota)
        self.risultato_futuro.setVisible(True)

    # ------------------------------------------------------------------- piano
    def _scheda_piano(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)
        riquadro, r = _riquadro()
        r.addWidget(_etichetta("Calcolatore del piano di accumulo", "titoloRiquadro"))
        r.addWidget(_etichetta("Con un rendimento costante, per avere un'idea veloce. Nella realtà il rendimento "
                               "oscilla: per vedere quanto, usa la scheda «Futuro».", "testoSecondario"))
        self.domanda = QComboBox()
        self.domanda.addItem("Quanto avrò alla fine?", "finale")
        self.domanda.addItem("Quanto devo versare al mese?", "versamento")
        self.domanda.addItem("In quanto tempo ci arrivo?", "anni")
        self.domanda.currentIndexChanged.connect(self._domanda_cambiata)
        self.p_capitale = _soldi()
        self.p_versamento = _soldi(100_000, 50, 200)
        self.p_obiettivo = _soldi(100_000_000, 1000, 50_000)
        self.p_anni = QSpinBox()
        self.p_anni.setRange(1, 60)
        self.p_anni.setValue(10)
        self.p_anni.setSuffix(" anni")
        self.p_rendimento = _percento(-10, 20, 5.0)
        self.p_rendimento.setToolTip("Per un ETF azionario mondiale nel lungo periodo si usa spesso tra il 4 e il 7%; "
                                     "per le obbligazioni tra l'1 e il 3%.")
        self._campi_piano = {"capitale": self.p_capitale, "versamento": self.p_versamento,
                             "obiettivo": self.p_obiettivo, "anni": self.p_anni}
        r.addWidget(_griglia([("Domanda", self.domanda), ("Capitale di partenza", self.p_capitale),
                              ("Versamento al mese", self.p_versamento), ("Obiettivo", self.p_obiettivo),
                              ("Anni", self.p_anni), ("Rendimento annuo", self.p_rendimento)], colonne=3))
        for c in (self.p_capitale, self.p_versamento, self.p_obiettivo, self.p_rendimento):
            c.valueChanged.connect(lambda *_: self.calcola_piano())
        self.p_anni.valueChanged.connect(lambda *_: self.calcola_piano())
        numeri = QHBoxLayout()
        f1, self.n_piano, self.s_piano = riquadro_numero("Risposta")
        f2, self.n_piano_versato, self.s_piano_versato = riquadro_numero("Soldi versati")
        f3, self.n_piano_guadagno, self.s_piano_guadagno = riquadro_numero("Guadagno")
        for f in (f1, f2, f3):
            numeri.addWidget(f, 1)
        r.addLayout(numeri)
        self.grafico_piano = GraficoSemplice()
        self.grafico_piano.setMinimumHeight(260)
        r.addWidget(self.grafico_piano)
        lay.addWidget(riquadro)

        riquadro, s = _riquadro()
        s.addWidget(_etichetta("Tutto subito o a rate?", "titoloRiquadro"))
        s.addWidget(_etichetta("Nella storia dello strumento scelto: investire una somma tutta in una volta oppure "
                               "dividerla in rate mensili uguali (la parte in attesa resta ferma).", "testoSecondario"))
        self.fonte_rate = QComboBox()
        self.fonte_rate.setMinimumWidth(260)
        self.mesi_rate = QSpinBox()
        self.mesi_rate.setRange(2, 60)
        self.mesi_rate.setValue(12)
        self.mesi_rate.setSuffix(" rate")
        self.pulsante_rate = QPushButton("Confronta")
        self.pulsante_rate.clicked.connect(self.confronta_rate)
        riga = QHBoxLayout()
        for x in (self.fonte_rate, self.mesi_rate, self.pulsante_rate):
            riga.addWidget(x)
        riga.addStretch(1)
        s.addLayout(riga)
        self.frasi_rate = _etichetta("")
        self.frasi_rate.setTextFormat(Qt.TextFormat.RichText)
        s.addWidget(self.frasi_rate)
        lay.addWidget(riquadro)
        self._domanda_cambiata()
        lay.addStretch(1)
        return w

    def _domanda_cambiata(self, *_):
        d = self.domanda.currentData()
        nascosto = {"finale": "obiettivo", "versamento": "versamento", "anni": "anni"}[d]
        for k, c in self._campi_piano.items():
            c.setEnabled(k != nascosto)
        self.calcola_piano()

    def _svuota_piano(self, risposta: str, spiegazione: str) -> None:
        """Nessuna risposta possibile: anche gli altri riquadri e il grafico si svuotano (niente numeri vecchi)."""
        self.n_piano.setText(risposta)
        self.s_piano.setText(spiegazione)
        for n, sotto in ((self.n_piano_versato, self.s_piano_versato), (self.n_piano_guadagno, self.s_piano_guadagno)):
            n.setText("—")
            n.setStyleSheet("")
            sotto.setText("")
        self.grafico_piano.pulisci()

    def calcola_piano(self) -> None:
        d = self.domanda.currentData()
        cap, ver, obi = self.p_capitale.value(), self.p_versamento.value(), self.p_obiettivo.value()
        anni, rend = float(self.p_anni.value()), self.p_rendimento.value()
        r_str = f"{rend:.1f}%".replace(".", ",")
        mesi = int(round(anni * 12))
        if d == "finale":
            valore = pf.valore_finale(cap, ver, anni, rend)
            self.n_piano.setText(euro(valore, 0))
            self.s_piano.setText(f"dopo {anni:.0f} anni al {r_str} annuo")
        elif d == "versamento":
            if obi <= 0:
                self._svuota_piano("—", "indica l'obiettivo")
                return
            ver = pf.versamento_per_obiettivo(cap, obi, anni, rend)
            if ver <= 0:   # il capitale basta già
                valore = pf.valore_finale(cap, 0, anni, rend)
                self.n_piano.setText("Niente da versare")
                self.s_piano.setText(f"hai già l'obiettivo: con {euro(cap, 0)} al {r_str} arrivi a circa "
                                     f"{euro(valore, 0)} in {anni:.0f} anni senza versare nulla")
            else:
                self.n_piano.setText(euro(ver, 0) + " al mese")
                self.s_piano.setText(f"per {euro(obi, 0)} in {anni:.0f} anni al {r_str}")
                valore = obi
        else:
            if obi <= 0 or (ver <= 0 and cap <= 0):
                self._svuota_piano("—", "indica obiettivo e versamento")
                return
            t = pf.anni_per_obiettivo(cap, ver, obi, rend)
            if t is None:
                self._svuota_piano("oltre 80 anni", "con questi numeri l'obiettivo è troppo lontano")
                return
            mesi = int(round(t * 12))
            a, m = divmod(mesi, 12)
            if mesi == 0:
                self.n_piano.setText("Già raggiunto")
                self.s_piano.setText(f"il capitale di {euro(cap, 0)} supera già l'obiettivo")
            else:
                mesi_testo = "1 mese" if m == 1 else f"{m} mesi"
                anni_testo = "1 anno" if a == 1 else f"{a} anni"
                self.n_piano.setText(anni_testo + (f" e {mesi_testo}" if m else "") if a else mesi_testo)
                self.s_piano.setText(f"per {euro(obi, 0)} con {euro(ver, 0)} al mese al {r_str}")
            anni = mesi / 12
            valore = pf.valore_finale(cap, ver, anni, rend)
        tab = pf.tabella_piano(cap, ver, max(1, int(math.ceil(anni))), rend)
        versato = cap + ver * mesi
        self.n_piano_versato.setText(euro(versato, 0))
        self.s_piano_versato.setText(f"{euro(cap, 0)} subito + {euro(ver, 0)} × {mesi} "
                                     f"{'mese' if mesi == 1 else 'mesi'}")
        self.n_piano_guadagno.setText(euro(valore - versato, 0, segno=True))
        colora(self.n_piano_guadagno, valore - versato, self._tema)
        netto = pf.netto_stimato(valore, versato, anni, iniziale=cap)
        self.s_piano_guadagno.setText(f"senza tasse e costi · netto di tasse (26%) e bollo circa {euro(netto, 0)}")
        oggi = pd.Timestamp.today().normalize()
        date = [oggi + pd.DateOffset(years=int(a)) for a in tab["anno"]]
        self.grafico_piano.linee([{"nome": "Valore", "date": pd.DatetimeIndex(date), "valori": tab["valore"]},
                                  {"nome": "Soldi versati", "date": pd.DatetimeIndex(date), "valori": tab["versato"]}])

    def confronta_rate(self) -> None:
        chiave = self.fonte_rate.currentData()
        if chiave is None:
            return
        try:
            r = pf.subito_o_a_rate(chiave, self.mesi_rate.value())
        except ValueError as e:
            self.frasi_rate.setText(str(e))
            return
        m = r["mesi"]
        _frasi(self.frasi_rate, [
            f"Su {r['casi']} periodi di {m} mesi (dal {r['periodo'][0]:%m/%Y} al {r['periodo'][1]:%m/%Y}), investire "
            f"tutto subito è andato meglio nel {pct(r['unico_vince'], segno=False, decimali=0)} dei casi.",
            f"Risultato tipico: {pct(r['unico_mediana'])} tutto subito, {pct(r['rate_mediana'])} a rate; "
            f"caso peggiore: {pct(r['unico_peggiore'])} tutto subito, {pct(r['rate_peggiore'])} a rate.",
            "Di solito tutto subito rende di più perché i mercati salgono più spesso di quanto scendano; le rate "
            "riducono il rimpianto se il prezzo crolla subito dopo.",
        ])

    # ------------------------------------------------------------------ azioni
    def _scheda_azioni(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        riquadro, r = _riquadro()
        r.addWidget(_etichetta("Quante azioni comprare", "titoloRiquadro"))
        r.addWidget(_etichetta(
            "Prima decidi quanto sei disposto a perdere se scatta lo stop (una piccola parte del capitale, spesso "
            "l'1–2%); da qui l'app ricava la quantità: perdita accettata ÷ (prezzo − stop).", "testoSecondario"))
        self.titolo_azioni = QComboBox()
        self.titolo_azioni.setMinimumWidth(240)
        self.titolo_azioni.currentIndexChanged.connect(self._titolo_azioni_scelto)
        self.capitale_azioni = _soldi(100_000_000, 1000, 10_000)
        self.rischio = _percento(0.1, 100, 1.0)
        self.prezzo_azioni = QDoubleSpinBox()
        self.prezzo_azioni.setRange(0, 1_000_000)
        self.prezzo_azioni.setDecimals(4)
        self.prezzo_azioni.setValue(100)
        self.stop_azioni = _percento(0.5, 90, 15.0)
        self.commissione = _soldi(100, 0.5, 1.0)
        self.frazioni = QCheckBox("Si possono comprare frazioni")
        self.con_liquidita = QCheckBox("Conta anche la liquidità sul conto del broker")
        self.con_liquidita.setToolTip("Aggiunge al capitale il saldo dei conti del broker nel Bilancio (per esempio "
                                      "Trade Republic). Lascialo spento se lì tieni anche il fondo per le emergenze.")
        self.con_liquidita.setVisible(False)
        self._capitale_titoli, self._liquidita = 0.0, 0.0
        self.con_liquidita.toggled.connect(self._liquidita_cambiata)
        self.obiettivo_azioni = QDoubleSpinBox()
        self.obiettivo_azioni.setRange(0, 1_000_000)
        self.obiettivo_azioni.setDecimals(2)
        self.obiettivo_azioni.setSpecialValueText("nessuno")
        r.addWidget(_griglia([("Titolo (facoltativo)", self.titolo_azioni), ("Capitale", self.capitale_azioni),
                              ("Perdita massima accettata", self.rischio), ("Prezzo d'acquisto (€)", self.prezzo_azioni),
                              ("Stop sotto il prezzo", self.stop_azioni), ("Commissione per ordine", self.commissione),
                              ("Prezzo obiettivo (facoltativo)", self.obiettivo_azioni), ("", self.frazioni),
                              ("", self.con_liquidita)],
                             colonne=4))
        for c in (self.capitale_azioni, self.rischio, self.prezzo_azioni, self.stop_azioni, self.commissione,
                  self.obiettivo_azioni):
            c.valueChanged.connect(lambda *_: self.calcola_azioni())
        self.frazioni.toggled.connect(lambda *_: self.calcola_azioni())
        numeri = QHBoxLayout()
        f1, self.n_quantita, self.s_quantita = riquadro_numero("Quantità")
        f2, self.n_controvalore, self.s_controvalore = riquadro_numero("Spesa")
        f3, self.n_perdita, self.s_perdita = riquadro_numero("Perdita se scatta lo stop")
        for f in (f1, f2, f3):
            numeri.addWidget(f, 1)
        r.addLayout(numeri)
        self.frasi_azioni = _etichetta("")
        self.frasi_azioni.setTextFormat(Qt.TextFormat.RichText)
        r.addWidget(self.frasi_azioni)
        self.errore_azioni = _etichetta("", "notaErrore")
        r.addWidget(self.errore_azioni)
        lay.addWidget(riquadro)
        lay.addStretch(1)
        return w

    def _titolo_azioni_scelto(self, *_):
        t = self.titolo_azioni.currentData()
        self._nota_valuta = ""
        if t:
            s = pf.suggerimenti_acquisto(t)
            if s["prezzo"]:
                self.prezzo_azioni.setValue(s["prezzo"])
            if s["valuta"] != "EUR" and s["prezzo_originale"]:
                self._nota_valuta = (f"{t} è quotato in {s['valuta']} ({prezzo(s['prezzo_originale'])} "
                                     f"{s['valuta']}): prezzo e spesa sono in euro, al cambio BCE di oggi."
                                     if s["prezzo"] else f"{t} è quotato in {s['valuta']} e manca il cambio: "
                                     "scrivi il prezzo in euro o premi «Aggiorna dati».")
            self.stop_azioni.setValue(s["stop_pct"])
        self.calcola_azioni()

    def calcola_azioni(self) -> None:
        try:
            r = pf.quante_azioni(capitale=self.capitale_azioni.value(), rischio_pct=self.rischio.value(),
                                 prezzo=self.prezzo_azioni.value(), stop_pct=self.stop_azioni.value(),
                                 frazioni=self.frazioni.isChecked(), commissione=self.commissione.value())
        except ValueError as e:
            self.errore_azioni.setText(str(e))
            return
        self.errore_azioni.setText("")
        self.n_quantita.setText(quantita(r["quantita"]))
        self.s_quantita.setText(f"stop a {prezzo(r['prezzo_stop'])} ({pct(-r['stop_pct'] / 100)})")
        self.n_controvalore.setText(euro(r["controvalore"], 0))
        self.s_controvalore.setText(f"{pct(r['quota_capitale'], segno=False, decimali=0)} del capitale")
        self.n_perdita.setText(euro(r["perdita_massima"], 0))
        self.s_perdita.setText(f"{pct(r['perdita_pct_capitale'], segno=False)} del capitale, commissioni comprese")
        frasi = list(r["note"])
        ob = self.obiettivo_azioni.value()
        if ob > self.prezzo_azioni.value() > 0:
            rr = pf.dimensionamento.rischio_rendimento(self.prezzo_azioni.value(), r["prezzo_stop"], ob)
            frasi.append(f"Fino all'obiettivo guadagneresti {pct(rr['guadagno_pct'])}, fino allo stop perderesti "
                         f"{pct(-rr['perdita_pct'])}: ogni euro rischiato ne può rendere {rr['rapporto']:.1f}"
                         .replace(".", ",") + f". Per andare in pari basta avere ragione {pct(rr['successi_per_pareggio'], segno=False, decimali=0)} delle volte.")
        frasi.append("Con un salto di prezzo (per esempio all'apertura) la vendita può avvenire sotto lo stop e la "
                     "perdita essere più grande.")
        if getattr(self, "_nota_valuta", ""):
            frasi.insert(0, self._nota_valuta)
        _frasi(self.frasi_azioni, frasi)

    # -------------------------------------------------------------------- stop
    def _scheda_stop(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)
        riquadro, r = _riquadro()
        r.addWidget(_etichetta("Prova dello stop sullo storico", "titoloRiquadro"))
        r.addWidget(_etichetta("Cosa sarebbe successo in passato con stop di diversa ampiezza: quante volte "
                               "scattavano, quanto facevano perdere o risparmiare.", "testoSecondario"))
        self.fonte_stop = QComboBox()
        self.fonte_stop.setMinimumWidth(260)
        self.stop_scelto = _percento(1, 50, 15.0, 0)
        self.segue = QCheckBox("Lo stop sale con il massimo (stop «a inseguimento»)")
        self.segue.setChecked(False)   # come lo stop predefinito del Portafoglio: fisso sotto il prezzo d'acquisto
        self.orizzonte = QComboBox()
        for g, testo in ((126, "6 mesi"), (252, "1 anno"), (504, "2 anni")):
            self.orizzonte.addItem(testo, g)
        self.orizzonte.setCurrentIndex(1)
        r.addWidget(_griglia([("Strumento", self.fonte_stop), ("Stop da evidenziare", self.stop_scelto),
                              ("Tenendo il titolo per", self.orizzonte), ("", self.segue)], colonne=4))
        b = QHBoxLayout()
        self.pulsante_stop = QPushButton("Prova sullo storico")
        self.pulsante_stop.setObjectName("principale")
        self.pulsante_stop.clicked.connect(self.prova_stop)
        b.addWidget(self.pulsante_stop)
        b.addStretch(1)
        r.addLayout(b)
        self.errore_stop = _etichetta("", "notaErrore")
        r.addWidget(self.errore_stop)
        lay.addWidget(riquadro)

        self.risultato_stop = QWidget()
        rs = QVBoxLayout(self.risultato_stop)
        rs.setContentsMargins(0, 0, 0, 0)
        riquadro, t = _riquadro()
        self.tabella_stop = _tabella(["Stop", "Scatta", "Dopo (mediana)", "Senza stop", "Caso peggiore",
                                      "Senza stop", "Poi risale", "Uscite"])
        senza_scorrimento_laterale(self.tabella_stop, 0)
        t.addWidget(self.tabella_stop)
        self.frasi_stop = _etichetta("")
        self.frasi_stop.setTextFormat(Qt.TextFormat.RichText)
        t.addWidget(self.frasi_stop)
        self.grafico_stop = GraficoSemplice()
        self.grafico_stop.setMinimumHeight(300)
        t.addWidget(self.grafico_stop)
        t.addWidget(_etichetta("Ipotesi: vendita esattamente allo stop, riacquisto dopo un mese, niente tasse e "
                               "commissioni. I periodi analizzati si sovrappongono: non sono casi indipendenti.",
                               "testoSecondario"))
        rs.addWidget(riquadro)
        self.risultato_stop.setVisible(False)
        lay.addWidget(self.risultato_stop)
        lay.addStretch(1)
        return w

    def _liquidita_cambiata(self, attiva: bool) -> None:
        base = self._capitale_titoli or 0.0
        self.capitale_azioni.setValue((base + self._liquidita) if attiva else (base or 10_000))

    def scegli_titolo_stop(self, ticker: str) -> None:
        i = self.fonte_stop.findData(ticker)
        if i >= 0:
            self.fonte_stop.setCurrentIndex(i)
            s = pf.suggerimenti_acquisto(ticker)
            self.stop_scelto.setValue(s["stop_pct"])

    def prova_stop(self) -> None:
        t = self.fonte_stop.currentData()
        if t is None:
            return
        try:
            r = pf.prova_stop(t, self.stop_scelto.value(), self.segue.isChecked(), self.orizzonte.currentData())
        except ValueError as e:
            self.errore_stop.setText(str(e))
            self.risultato_stop.setVisible(False)
            return
        self.errore_stop.setText("")
        tab = r["tabella"]
        self.tabella_stop.setRowCount(len(tab))
        for i, x in enumerate(tab.to_dict("records")):
            valori = [f"{x['stop']:.0f}%" + ("  ← scelto" if x["scelto"] else ""), pct(x["prob_stop"], False, 0),
                      pct(x["mediana_con"], decimali=0), pct(x["mediana_senza"], decimali=0),
                      pct(x["peggiore_con"], decimali=0), pct(x["peggiore_senza"], decimali=0),
                      pct(x["risalito_dopo"], False, 0) if x["risalito_dopo"] is not None else "—",
                      str(x["numero_stop"])]
            for j, testo in enumerate(valori):
                it = QTableWidgetItem(testo)
                if j:
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if x["scelto"]:
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                self.tabella_stop.setItem(i, j, it)
        intestazioni = ["Stop", "Scatta", f"Con stop (mediana {self.orizzonte.currentText()})", "Senza stop",
                        "Peggiore con stop", "Peggiore senza", "Prezzo più alto 6 mesi dopo", "Uscite (tutta la storia)"]
        self.tabella_stop.setHorizontalHeaderLabels(intestazioni)
        adatta_altezza(self.tabella_stop, massimo_righe=8)
        _frasi(self.frasi_stop, r["frasi"])
        self.grafico_stop.linee([
            {"nome": f"Con stop del {self.stop_scelto.value():.0f}%", "date": r["curva"].index,
             "valori": (r["curva"] * 100).to_numpy()},
            {"nome": "Tenendo sempre", "date": r["tenere"].index, "valori": (r["tenere"] * 100).to_numpy()}])
        self.grafico_stop.getPlotItem().setLabel("left", "da 100")
        self.risultato_stop.setVisible(True)

    def applica_tema(self, t: Tema) -> None:
        self._tema = t
        for g in (self.grafico_futuro, self.grafico_piano, self.grafico_stop):
            g.applica_tema(t)
        self.calcola_piano()


__all__ = ["PaginaPianifica"]

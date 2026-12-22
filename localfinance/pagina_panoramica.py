"""Panoramica: la pagina iniziale, ridotta a tre domande.

1. «Quanto ho?»: patrimonio netto, variazione del mese, conti e investimenti, un grafico pulito.
2. «Come va questo mese?»: speso rispetto alle entrate, cosa resta, confronto col mese prima, dove vanno i
   soldi (grafico dei flussi e spese principali), piano di accumulo.
3. «Da fare»: al massimo tre avvisi (o «Tutto a posto»).

I dettagli (guadagni, rendimenti, migliori e peggiori) stanno nel Portafoglio e nel Bilancio."""

from __future__ import annotations

from datetime import date

import pandas as pd
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from finanza import bilancio as bil
from finanza import grafici as calcoli
from finanza import operazioni as ops
from finanza import panoramica as pano

from .grafici_bilancio import BarraMese, GraficoFlussi
from .grafici_widget import GraficoSemplice
from .sezioni import PaginaBase, _etichetta, _riquadro
from .temi import Tema, tema_iniziale
from .widget_comuni import colora, euro

PREF_SOGLIA = "bilancio/soglia_spesa_grande"
PREF_PROMEMORIA_ESTRATTI = "bilancio/promemoria_estratti"
SOGLIA_PREDEFINITA = 300.0


OGGETTI_AVVISO = {"rosso": "avvisoRosso", "giallo": "avvisoGiallo", "blu": "avvisoBlu"}
PERIODI = (("6M", "6M", "Ultimi 6 mesi"), ("1A", "1A", "Ultimo anno"), ("MAX", "Tutto", "Tutta la storia"))
MESI = ("gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre", "ottobre",
        "novembre", "dicembre")


def _collegamento(testo: str) -> QPushButton:
    b = QPushButton(testo)
    b.setFlat(True)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setObjectName("collegamento")
    return b


class PaginaPanoramica(PaginaBase):
    vaiA = Signal(str)
    apriAnalisi = Signal(str)
    aggiungiOperazione = Signal()
    creaDemo = Signal()

    def __init__(self, preferenze):
        super().__init__()
        self.preferenze = preferenze
        self._tema: Tema = tema_iniziale()
        self.valutazione: ops.Valutazione | None = None
        self.patrimonio = pd.DataFrame()
        self.avvisi: list[dict] = []
        self.pac: dict | None = None
        self._tutti = False
        periodo = str(self.preferenze.valore("panoramica/periodo", "1A"))
        self.periodo = periodo if periodo in {p[0] for p in PERIODI} else "1A"
        self._costruisci()
        self.aggiorna()

    # ------------------------------------------------------------ costruzione
    def _costruisci(self) -> None:
        testa = QHBoxLayout()
        testa.addWidget(_etichetta("Panoramica", "titoloPagina"))
        self.chip_demo = QLabel("DEMO")
        self.chip_demo.setObjectName("etichettaDemo")
        self.chip_demo.setToolTip("Ci sono dati dimostrativi: li cancelli dal Portafoglio o dal Bilancio.")
        testa.addWidget(self.chip_demo)
        testa.addStretch(1)
        self.data = _etichetta("", "testoSecondario", a_capo=False)
        testa.addWidget(self.data)
        self.corpo.addLayout(testa)

        # benvenuto
        self.benvenuto, b = _riquadro()
        b.addWidget(_etichetta("Benvenuto in Local Finance", "titoloRiquadro"))
        b.addWidget(_etichetta(
            "Qui vedrai quanto hai, come va il mese e le poche cose da fare oggi. Per cominciare inserisci "
            "le tue operazioni o i tuoi conti, oppure prova con i dati dimostrativi: sono inventati, segnati "
            "con DEMO e si cancellano con un clic.", "testoSecondario"))
        r = QHBoxLayout()
        primo = QPushButton("Aggiungi la prima operazione")
        primo.setObjectName("principale")
        primo.clicked.connect(self.aggiungiOperazione.emit)
        conti = QPushButton("Aggiungi i conti")
        conti.clicked.connect(lambda: self.vaiA.emit("bilancio"))
        prova = QPushButton("Prova con dati dimostrativi")
        prova.clicked.connect(self.creaDemo.emit)
        for w in (primo, conti, prova):
            r.addWidget(w)
        r.addStretch(1)
        b.addLayout(r)
        self.corpo.addWidget(self.benvenuto)

        self.contenuto = QWidget()
        c = QVBoxLayout(self.contenuto)
        c.setContentsMargins(0, 0, 0, 0)
        c.setSpacing(14)
        c.addWidget(self._blocco_patrimonio())
        c.addWidget(self._blocco_mese())
        c.addWidget(self._blocco_da_fare())
        c.addWidget(_etichetta("Numeri calcolati sui prezzi salvati: premi «Aggiorna dati» per quelli di oggi. "
                               "Non è consulenza finanziaria.", "testoSecondario"))
        self.corpo.addWidget(self.contenuto)
        self.corpo.addStretch(1)

    def _blocco_patrimonio(self) -> QFrame:
        riquadro, g = _riquadro()
        testa = QHBoxLayout()
        sinistra = QVBoxLayout()
        sinistra.setSpacing(2)
        sinistra.addWidget(_etichetta("Patrimonio netto", "testoSecondario"))
        riga = QHBoxLayout()
        self.valore_totale = QLabel("—")
        self.valore_totale.setObjectName("numeroGrande")
        self.valore_totale.setToolTip("Saldo dei conti del Bilancio più il valore degli investimenti del Portafoglio.")
        riga.addWidget(self.valore_totale)
        self.variazione = _etichetta("", a_capo=False)
        self.variazione.setToolTip("Differenza rispetto all'ultimo giorno del mese scorso.")
        riga.addWidget(self.variazione, 0, Qt.AlignmentFlag.AlignBottom)
        riga.addStretch(1)
        sinistra.addLayout(riga)
        self.sotto_totale = _etichetta("", "testoSecondario")
        self.sotto_totale.setTextFormat(Qt.TextFormat.RichText)
        self.sotto_totale.linkActivated.connect(self.vaiA.emit)
        sinistra.addWidget(self.sotto_totale)
        testa.addLayout(sinistra, 1)
        periodi = QHBoxLayout()
        periodi.setSpacing(4)
        self._gruppo = QButtonGroup(self)
        self.pulsanti_periodo: dict[str, QPushButton] = {}
        for chiave, testo, spiegazione in PERIODI:
            p = QPushButton(testo)
            p.setCheckable(True)
            p.setToolTip(spiegazione)
            p.setObjectName("pulsantePeriodo")
            p.setChecked(chiave == self.periodo)
            p.clicked.connect(lambda _=False, k=chiave: self.scegli_periodo(k))
            self._gruppo.addButton(p)
            self.pulsanti_periodo[chiave] = p
            periodi.addWidget(p)
        testa.addLayout(periodi)
        testa.setAlignment(periodi, Qt.AlignmentFlag.AlignTop)
        g.addLayout(testa)
        self.grafico = GraficoSemplice()
        self.grafico.setFixedHeight(240)
        g.addWidget(self.grafico)
        return riquadro

    def _blocco_mese(self) -> QFrame:
        riquadro, m = _riquadro()
        testa = QHBoxLayout()
        self.titolo_mese = _etichetta("Come va questo mese?", "titoloRiquadro")
        testa.addWidget(self.titolo_mese)
        testa.addStretch(1)
        apri = _collegamento("Apri il Bilancio →")
        apri.clicked.connect(lambda: self.vaiA.emit("bilancio"))
        testa.addWidget(apri)
        m.addLayout(testa)
        self.testo_mese = _etichetta("")
        self.testo_mese.setTextFormat(Qt.TextFormat.RichText)
        m.addWidget(self.testo_mese)
        self.barra_mese = BarraMese()
        m.addWidget(self.barra_mese)
        self.resto_mese = _etichetta("", "testoSecondario")
        m.addWidget(self.resto_mese)
        self.confronto_mese = _etichetta("", "testoSecondario")
        self.confronto_mese.setTextFormat(Qt.TextFormat.RichText)
        m.addWidget(self.confronto_mese)
        # dove vanno i soldi: entrate e spese per categoria con il grafico dei flussi del Bilancio
        self.pulsante_flussi = QPushButton("")
        self.pulsante_flussi.setObjectName("collegamento")
        self.pulsante_flussi.setCheckable(True)
        self.pulsante_flussi.setChecked(self.preferenze.booleano("panoramica/flussi_aperti", True))
        self.pulsante_flussi.toggled.connect(self.mostra_flussi)
        m.addWidget(self.pulsante_flussi, 0, Qt.AlignmentFlag.AlignLeft)
        self.blocco_flussi = QWidget()
        bf = QHBoxLayout(self.blocco_flussi)
        bf.setContentsMargins(0, 0, 0, 0)
        bf.setSpacing(16)
        self.flussi_mese = GraficoFlussi()
        self.flussi_mese.setMinimumHeight(220)
        bf.addWidget(self.flussi_mese, 3)
        colonna = QVBoxLayout()
        colonna.setSpacing(4)
        colonna.addWidget(_etichetta("Spese principali", "testoSecondario"))
        self.spese_principali = _etichetta("")
        self.spese_principali.setTextFormat(Qt.TextFormat.RichText)
        colonna.addWidget(self.spese_principali)
        colonna.addSpacing(6)
        colonna.addWidget(_etichetta("Entrate", "testoSecondario"))
        self.entrate_principali = _etichetta("")
        self.entrate_principali.setTextFormat(Qt.TextFormat.RichText)
        colonna.addWidget(self.entrate_principali)
        colonna.addStretch(1)
        bf.addLayout(colonna, 2)
        m.addWidget(self.blocco_flussi)
        self.riga_pac = _etichetta("")
        self.riga_pac.setTextFormat(Qt.TextFormat.RichText)
        self.riga_pac.linkActivated.connect(self.vaiA.emit)
        m.addWidget(self.riga_pac)
        return riquadro

    def _blocco_da_fare(self) -> QFrame:
        riquadro, a = _riquadro()
        testa = QHBoxLayout()
        testa.addWidget(_etichetta("Da fare", "titoloRiquadro"))
        testa.addStretch(1)
        self.pulsante_tutti = _collegamento("Mostra tutti")
        self.pulsante_tutti.clicked.connect(self._alterna_tutti)
        testa.addWidget(self.pulsante_tutti)
        a.addLayout(testa)
        self.lista_avvisi = QVBoxLayout()
        self.lista_avvisi.setSpacing(8)
        a.addLayout(self.lista_avvisi)
        return riquadro

    def applica_tema(self, t: Tema) -> None:
        self._tema = t
        self.grafico.applica_tema(t)
        self.barra_mese.applica_tema(t)
        self.flussi_mese.applica_tema(t)
        if getattr(self, "_tema_dati", None) != t:   # stesso tema e dati già disegnati: niente da rifare
            self.aggiorna()

    # ------------------------------------------------------------------ dati
    def aggiorna(self, segnali: dict | None = None) -> None:
        self._tema_dati = self._tema   # i dati sono disegnati con questo tema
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
        oggi = date.today()
        t = self.valutazione.totali
        self.data.setText(f"Prezzi al {t['ultimo_giorno']:%d/%m/%Y}" if t["ultimo_giorno"] else "")
        self.patrimonio = bil.serie_patrimonio()
        self.aggiorna_patrimonio(saldi, ha_conti, oggi)
        self.aggiorna_mese(ha_conti, oggi)
        self.avvisi = pano.avvisi(self.valutazione, segnali=segnali, promemoria=self.promemoria())
        self.mostra_avvisi()

    def aggiorna_patrimonio(self, saldi: pd.DataFrame, ha_conti: bool, oggi: date) -> None:
        t = self.valutazione.totali
        conti_tot = float(saldi["saldo"].sum()) if ha_conti else 0.0
        self.valore_totale.setText(euro(t["valore"] + conti_tot) + (" *" if t.get("parziale") else ""))
        esclusi = t.get("esclusi") or [f"dividendi di {x}" for x in t.get("dividendi_esclusi") or []]
        self.valore_totale.setToolTip("* parziale: esclusi " + ", ".join(esclusi) + " perché manca il cambio"
                                      if t.get("parziale") else "")
        d = pano.variazione_mese(self.patrimonio, oggi)
        if d is None:
            self.variazione.setText("")
        else:
            self.variazione.setText(f"{euro(d, 0, segno=True)} questo mese")
        colora(self.variazione, d, self._tema)
        c = self._tema.principale
        stile = f"color:{c}; text-decoration:none;"
        parti = [f"<a href='portafoglio' style='{stile}'>investimenti {euro(t['valore'], 0)}</a>"
                 if t["operazioni"] else ""]
        parti.append(f"<a href='bilancio' style='{stile}'>conti {euro(conti_tot, 0)}</a>" if ha_conti
                     else f"<a href='bilancio' style='{stile}'>aggiungi i conti nel Bilancio</a>")
        self.sotto_totale.setText(" · ".join(p for p in parti if p))
        self.aggiorna_grafico()

    def scegli_periodo(self, chiave: str) -> None:
        self.periodo = chiave
        self.preferenze.scrivi("panoramica/periodo", chiave)
        for k, b in self.pulsanti_periodo.items():
            b.setChecked(k == chiave)
        self.aggiorna_grafico()

    def aggiorna_grafico(self) -> None:
        self.grafico.pulisci()
        p = self.patrimonio
        if p is None or len(p) == 0:
            return
        inizio, fine = calcoli.intervallo(self.periodo, p.index[0].date(), p.index[-1].date())
        p = calcoli.taglia(p, max(inizio, p.index[0].date()), fine)
        if len(p):
            self.grafico.linee([{"nome": "Patrimonio netto", "date": p.index, "valori": p["totale"].to_numpy()}],
                              scala_minima=True)

    def aggiorna_mese(self, ha_conti: bool, oggi: date) -> None:
        nome = MESI[oggi.month - 1]
        self.titolo_mese.setText(f"Come va {nome}?")
        r = bil.riepilogo(oggi.year, oggi.month)
        self.riepilogo = r
        con_movimenti = ha_conti and (r.entrate > 0 or r.uscite > 0)
        self.barra_mese.setVisible(con_movimenti)
        self.resto_mese.setVisible(con_movimenti)
        self.confronto_mese.setVisible(con_movimenti)
        self.pulsante_flussi.setVisible(con_movimenti)
        if con_movimenti:
            self._aggiorna_dettaglio_mese(r, oggi)
        self.mostra_flussi(con_movimenti and self.pulsante_flussi.isChecked(), salva=False)
        if not ha_conti:
            self.testo_mese.setText("Aggiungi i tuoi conti nel Bilancio per vedere qui quanto spendi e quanto ti resta.")
        elif not con_movimenti:
            self.testo_mese.setText(f"Nessuna spesa né entrata registrata a {nome}.")
        else:
            self.barra_mese.imposta(r.entrate, r.uscite)
            if r.entrate > 0:
                self.testo_mese.setText(f"Spesi <b>{euro(r.uscite, 0)}</b> su {euro(r.entrate, 0)} entrati")
            else:
                self.testo_mese.setText(f"Spesi <b>{euro(r.uscite, 0)}</b>, nessuna entrata ancora")
            if r.risparmio >= 0:
                self.resto_mese.setText(f"Restano {euro(r.risparmio, 0)}")
            else:
                self.resto_mese.setText(f"Hai speso {euro(-r.risparmio, 0)} più di quanto è entrato")
        self.pac = pano.stato_pac(self.valutazione, ops.elenco(), oggi)
        self.riga_pac.setVisible(self.pac is not None)
        if self.pac is not None:
            t = self._tema
            if self.pac["in_regola"]:
                self.riga_pac.setText(f"Piano di accumulo <span style='color:{t.verde}'>●</span> in regola: "
                                      f"acquisto di {nome} fatto")
            else:
                mancano = ", ".join(self.pac["mancanti"])
                self.riga_pac.setText(f"Piano di accumulo <span style='color:{t.giallo}'>●</span> da fare: "
                                      f"manca l'acquisto di {nome} per {mancano}")

    def _aggiorna_dettaglio_mese(self, r, oggi: date) -> None:
        t = self._tema
        _, m1, entrate_prima, uscite_prima = bil.stessi_giorni_mese_prima(oggi)
        pezzi = []
        for nome, ora, allora, buono_se_sale in (("spese", r.uscite, uscite_prima, False),
                                                 ("entrate", r.entrate, entrate_prima, True)):
            if allora > 0:
                d = ora / allora - 1
                colore = t.verde if (d >= 0) == buono_se_sale else t.rosso
                pezzi.append(f"{nome} <span style='color:{colore}'>{'+' if d >= 0 else '−'}{abs(d):.0%}</span>"
                             .replace(".", ","))
        self.confronto_mese.setText(f"Rispetto agli stessi giorni di {MESI[m1 - 1]}: " + ", ".join(pezzi)
                                    if pezzi else "")
        self.confronto_mese.setVisible(bool(pezzi))
        f = bil.flussi(r)
        self.flussi_mese.imposta(f["sorgenti"], f["destinazioni"])

        def elenco(df, quanti=5) -> str:
            righe = [x for x in df.to_dict("records") if x["importo"] > 0][:quanti]
            return "<br>".join(f"<span style='color:{x['colore']}'>●</span> {x['nome']}: <b>{euro(x['importo'], 0)}"
                               "</b>" for x in righe) or "—"
        self.spese_principali.setText(elenco(r.spese.sort_values("importo", ascending=False)))
        self.entrate_principali.setText(elenco(r.entrate_cat.sort_values("importo", ascending=False), 3))

    def mostra_flussi(self, attivo: bool, salva: bool = True) -> None:
        self.blocco_flussi.setVisible(attivo)
        if self.pulsante_flussi.isChecked() != attivo and salva:
            self.pulsante_flussi.setChecked(attivo)
        self.pulsante_flussi.setText(("▾ " if self.pulsante_flussi.isChecked() else "▸ ") + "Dove vanno i soldi")
        if salva:
            self.preferenze.scrivi("panoramica/flussi_aperti", "1" if attivo else "0")

    # ---------------------------------------------------------------- avvisi
    def promemoria(self) -> dict:
        """Impostazioni dei promemoria del Bilancio (vedi Impostazioni → Bilancio)."""
        pm: dict = {"soglia": float(self.preferenze.valore(PREF_SOGLIA, SOGLIA_PREDEFINITA) or 0)}
        if not self.preferenze.booleano(PREF_PROMEMORIA_ESTRATTI, True):
            pm["giorni_import"] = None
        return pm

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
            self.lista_avvisi.addWidget(_etichetta("Tutto a posto: nessuno stop vicino, nessun segnale nuovo, "
                                                   "nessun rinnovo in arrivo.", "testoSecondario"))
        for a in mostrati:
            f = QFrame()
            f.setObjectName(OGGETTI_AVVISO[a["livello"]])
            r = QHBoxLayout(f)
            r.setContentsMargins(12, 8, 8, 8)
            r.addWidget(_etichetta(a["testo"]), 1)
            if a.get("vai"):
                b = QPushButton("Apri")
                b.setToolTip("Apri il Bilancio")
                b.clicked.connect(lambda _=False, v=a["vai"]: self.vaiA.emit(v))
                r.addWidget(b)
            elif a.get("ticker") and a["tipo"] != "demo":
                b = QPushButton("Apri")
                b.setToolTip(f"Apri {a['ticker']} in Analisi")
                b.clicked.connect(lambda _=False, t=a["ticker"]: self.apriAnalisi.emit(t))
                r.addWidget(b)
            self.lista_avvisi.addWidget(f)
        altri = len(self.avvisi) - pano.MASSIMO_AVVISI
        self.pulsante_tutti.setVisible(altri > 0)
        self.pulsante_tutti.setText("Mostra meno" if self._tutti else f"Mostra tutti ({len(self.avvisi)})")


__all__ = ["PaginaPanoramica"]

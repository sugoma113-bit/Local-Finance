"""Sezione Analisi: ricerca dello strumento, 4 numeri chiave con una frase, grafico grande con periodo
libero (pulsanti rapidi, date, periodi salvati, barra di navigazione) e otto tipi di grafico;
su richiesta rischio e stop-loss, fondamentali USA, confronto, grafici salvati."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
from PySide6.QtCore import QDate, Qt, Signal
from PySide6.QtGui import QColor, QCursor
from PySide6.QtWidgets import (
    QHeaderView,
    QToolTip,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QStackedWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from finanza import db, fiscale, fondamentali
from finanza import grafici as calcoli
from finanza import segnali as motore_segnali
from finanza.indicatori import pulisci
from finanza.formati import decimali_prezzo

from .crea_grafico import DialogoCreaGrafico
from .grafici_widget import GraficoPrezzi, GraficoSemplice, TabellaMensile, numero, periodo_rapido_per
from .lavori import Lavoro
from .pagina_dati import DialogoAggiungi, _tabella, adatta_altezza
from .sezioni import PaginaBase, _etichetta, _riquadro
from .temi import TEMI, Tema
from .widget_comuni import Pila

TIPI = {
    "linea": "Linea",
    "area": "Area",
    "candele": "Candele",
    "ohlc": "Barre OHLC",
    "heikin": "Heikin-Ashi",
    "perdita": "Perdita dal massimo",
    "mensili": "Rendimenti mensili",
    "distribuzione": "Distribuzione dei rendimenti",
}
CANDELE = ("candele", "ohlc", "heikin")
SPIEGAZIONI = {
    "linea": "Il prezzo di chiusura giorno per giorno.",
    "area": "Come la linea, con l'area sotto colorata per leggerla a colpo d'occhio.",
    "candele": "Ogni candela è un giorno (o una settimana, un mese): il corpo va dall'apertura alla chiusura, "
               "verde se è salito e rosso se è sceso; le linee sottili arrivano al massimo e al minimo.",
    "ohlc": "Come le candele, in forma più sottile: tacca a sinistra = apertura, a destra = chiusura.",
    "heikin": "Candele «mediate»: filtrano il rumore, così le serie di candele dello stesso colore mostrano la tendenza.",
    "perdita": "Quanto si era sotto il punto più alto raggiunto fino a quel giorno: mostra cali e recuperi.",
    "mensili": "Il rendimento di ogni mese e di ogni anno: verde guadagno, rosso perdita, più intenso = più grande.",
    "distribuzione": "Quante volte il titolo ha fatto +1%, −2%… in un giorno: più è larga, più è rischioso.",
}


def _pct(x, segno: bool = True) -> str:
    if x is None or not np.isfinite(x):
        return "—"
    return (f"{x * 100:+.1f}%" if segno else f"{x * 100:.1f}%").replace(".", ",")


def _riquadro_numero(titolo: str) -> tuple[QFrame, QLabel, QLabel]:
    f, lay = _riquadro()
    lay.setSpacing(2)
    lay.addWidget(_etichetta(titolo, "testoSecondario"))
    valore = QLabel("—")
    valore.setObjectName("numeroGrande")
    lay.addWidget(valore)
    sotto = _etichetta("", "testoSecondario")
    lay.addWidget(sotto)
    return f, valore, sotto


class PaginaAnalisi(PaginaBase):
    avviso = Signal(str)
    datiCambiati = Signal()
    avvisoRichiesto = Signal(str)

    def __init__(self, preferenze, dialoghi):
        super().__init__()
        self.preferenze = preferenze
        self.dialoghi = dialoghi
        self._tema: Tema = TEMI["B"]
        self.ticker: str | None = None
        self._ohlc = pd.DataFrame()
        self._chiusure = pd.Series(dtype=float)
        self.inizio: date | None = None
        self.fine: date | None = None
        self.periodo_rapido: str | None = str(preferenze.valore("analisi/periodo", calcoli.PERIODO_PREDEFINITO))
        self._lavoro: Lavoro | None = None
        self._costruisci()
        self.ricarica_strumenti()

    # ============================================================ struttura
    def _costruisci(self) -> None:
        self.corpo.addWidget(_etichetta("Analisi", "titoloPagina"))
        riga = QHBoxLayout()
        self.scelta = QComboBox()
        self.scelta.setEditable(True)
        self.scelta.setMinimumWidth(380)
        self.scelta.lineEdit().setPlaceholderText("Cerca tra gli strumenti salvati…")
        self.scelta.activated.connect(self._scelto_da_elenco)
        self.scelta.lineEdit().returnPressed.connect(self._invio_ricerca)
        self.pulsante_aggiungi = QPushButton("Aggiungi strumento…")
        self.pulsante_aggiungi.clicked.connect(self.aggiungi)
        self.pulsante_avviso = QPushButton("Avvisami quando…")
        self.pulsante_avviso.setToolTip("Crea un avviso su questo strumento (prezzo, variazione, stop o segnale).")
        self.pulsante_avviso.clicked.connect(lambda: self.avvisoRichiesto.emit(self.ticker or ""))
        riga.addWidget(self.scelta)
        riga.addWidget(self.pulsante_aggiungi)
        riga.addWidget(self.pulsante_avviso)
        riga.addStretch(1)
        self.corpo.addLayout(riga)

        self.vuoto = _etichetta("Nessuno strumento ancora: aggiungine uno con il simbolo (es. VWCE.DE) o con l'ISIN.",
                                "testoSecondario")
        self.corpo.addWidget(self.vuoto)

        # 4 numeri chiave
        self.contenuto = QFrame()
        c = QVBoxLayout(self.contenuto)
        c.setContentsMargins(0, 0, 0, 0)
        c.setSpacing(14)
        numeri = QHBoxLayout()
        numeri.setSpacing(14)
        f1, self.valore_prezzo, self.sotto_prezzo = _riquadro_numero("Prezzo")
        f2, self.valore_rendimento, self.sotto_rendimento = _riquadro_numero("Rendimento nel periodo")
        # netto di tasse e commissioni (regole in Impostazioni → Tasse e commissioni)
        self.netto_rendimento = _etichetta("", "testoSecondario")
        self.netto_rendimento.setTextFormat(Qt.TextFormat.RichText)
        f2.layout().addWidget(self.netto_rendimento)
        self.titolo_stato = QCheckBox("Titolo di Stato (aliquota ridotta)")
        self.titolo_stato.setToolTip("Per BTP e altri titoli di Stato si applica l'aliquota ridotta (12,5% "
                                     "predefinita). Vale solo per questo strumento.")
        self.titolo_stato.toggled.connect(self._titolo_stato)
        f3, self.valore_rischio, self.sotto_rischio = _riquadro_numero("Rischio (oscillazioni in un anno)")
        f4, self.valore_perdita, self.sotto_perdita = _riquadro_numero("Perdita massima nel periodo")
        for f in (f1, f2, f3, f4):
            numeri.addWidget(f, 1)
        c.addLayout(numeri)
        self.frase = _etichetta("", "sottotitolo")
        c.addWidget(self.frase)

        # grafico con i comandi
        riquadro, g = _riquadro()
        periodi = QHBoxLayout()
        periodi.setSpacing(4)
        self._gruppo_periodi = QButtonGroup(self)
        self._gruppo_periodi.setExclusive(True)
        self.pulsanti_periodo: dict[str, QPushButton] = {}
        for p in calcoli.PERIODI_RAPIDI:
            b = QPushButton(p.etichetta)
            b.setCheckable(True)
            b.setToolTip(p.spiegazione)
            b.setObjectName("pulsantePeriodo")
            b.clicked.connect(lambda _=False, k=p.chiave: self.scegli_periodo(k))
            self._gruppo_periodi.addButton(b)
            self.pulsanti_periodo[p.chiave] = b
            periodi.addWidget(b)
        periodi.addStretch(1)
        self.pulsante_opzioni = QPushButton("⚙ Opzioni del grafico")
        self.pulsante_opzioni.setCheckable(True)
        self.pulsante_opzioni.setToolTip("Date esatte, periodi salvati, tipo di grafico, medie, stop, volumi, scala.")
        self.pulsante_opzioni.toggled.connect(self.mostra_opzioni)
        periodi.addWidget(self.pulsante_opzioni)
        g.addLayout(periodi)
        self.opzioni = QFrame()
        self.opzioni.setObjectName("pannelloOpzioni")
        og = QVBoxLayout(self.opzioni)
        og.setContentsMargins(0, 4, 0, 4)
        og.setSpacing(8)
        date_riga = QHBoxLayout()
        self.dal = QDateEdit()
        self.al = QDateEdit()
        for campo in (self.dal, self.al):
            campo.setCalendarPopup(True)
            campo.setDisplayFormat("dd/MM/yyyy")
            campo.editingFinished.connect(self._date_scritte)
            campo.dateChanged.connect(self._date_dal_calendario)
        date_riga.addWidget(QLabel("Dal"))
        date_riga.addWidget(self.dal)
        date_riga.addWidget(QLabel("al"))
        date_riga.addWidget(self.al)
        date_riga.addStretch(1)
        og.addLayout(date_riga)

        miei = QHBoxLayout()
        miei.addWidget(QLabel("I tuoi periodi"))
        self.periodi_salvati = QComboBox()
        self.periodi_salvati.setMinimumWidth(220)
        self.periodi_salvati.activated.connect(self._periodo_salvato_scelto)
        self.pulsante_salva_periodo = QPushButton("Salva periodo…")
        self.pulsante_salva_periodo.clicked.connect(self.salva_periodo)
        self.pulsante_elimina_periodo = QPushButton("Elimina")
        self.pulsante_elimina_periodo.clicked.connect(self.elimina_periodo)
        miei.addWidget(self.periodi_salvati)
        miei.addWidget(self.pulsante_salva_periodo)
        miei.addWidget(self.pulsante_elimina_periodo)
        miei.addStretch(1)
        og.addLayout(miei)

        opzioni = QHBoxLayout()
        opzioni.addWidget(QLabel("Grafico"))
        self.tipo = QComboBox()
        for k, v in TIPI.items():
            self.tipo.addItem(v, k)
        self.tipo.setCurrentIndex(max(0, self.tipo.findData(self.preferenze.valore("analisi/tipo", "linea"))))
        self.tipo.currentIndexChanged.connect(self._tipo_cambiato)
        opzioni.addWidget(self.tipo)
        self.etichetta_raggruppa = QLabel("Ogni candela è")
        opzioni.addWidget(self.etichetta_raggruppa)
        self.raggruppa = QComboBox()
        self.raggruppa.addItem("Automatico", "auto")
        self.raggruppa.addItem("un giorno", "G")
        self.raggruppa.addItem("una settimana", "S")
        self.raggruppa.addItem("un mese", "M")
        self.raggruppa.currentIndexChanged.connect(lambda *_: self.aggiorna_grafico())
        opzioni.addWidget(self.raggruppa)
        opzioni.addStretch(1)
        og.addLayout(opzioni)
        opzioni = QHBoxLayout()
        self.casella_medie = QCheckBox("Medie mobili 50 e 200 giorni")
        self.casella_stop = QCheckBox("Linea dello stop")
        self.casella_volumi = QCheckBox("Volumi")
        self.casella_log = QCheckBox("Scala logaritmica")
        self.casella_segnali = QCheckBox("Segnali sul grafico")
        for casella, chiave in ((self.casella_medie, "medie"), (self.casella_stop, "stop"),
                                (self.casella_volumi, "volumi"), (self.casella_log, "log"),
                                (self.casella_segnali, "segnali")):
            casella.setChecked(self.preferenze.booleano(f"analisi/{chiave}", False))
            casella.toggled.connect(lambda v, k=chiave: self._opzione(k, v))
            opzioni.addWidget(casella)
        opzioni.addStretch(1)
        og.addLayout(opzioni)
        tasse = QHBoxLayout()
        tasse.addWidget(self.titolo_stato)
        tasse.addStretch(1)
        og.addLayout(tasse)
        g.addWidget(self.opzioni)
        self.spiegazione = _etichetta("", "testoSecondario")
        g.addWidget(self.spiegazione)

        self.pila = QStackedWidget()
        self.grafico = GraficoPrezzi()
        self.grafico.intervalloCambiato.connect(self._intervallo_dal_grafico)
        self.grafico.ripristinoRichiesto.connect(self._ripristina_periodo)
        self.grafico_semplice = GraficoSemplice()
        self.grafico_distribuzione = GraficoSemplice(date_in_basso=False)
        self.tabella_mensile = TabellaMensile()
        for w in (self.grafico, self.grafico_semplice, self.grafico_distribuzione, self.tabella_mensile):
            self.pila.addWidget(w)
        self.pila.setMinimumHeight(470)
        g.addWidget(self.pila)
        self.nota = _etichetta("", "notaAttenzione")
        g.addWidget(self.nota)

        azioni = QHBoxLayout()
        self.pulsante_crea = QPushButton("Crea grafico…")
        self.pulsante_crea.setObjectName("principale")
        self.pulsante_crea.clicked.connect(lambda: self.apri_crea_grafico())
        self.pulsante_png = QPushButton("Esporta immagine…")
        self.pulsante_png.clicked.connect(self.esporta_immagine)
        self.pulsante_csv = QPushButton("Esporta dati…")
        self.pulsante_csv.clicked.connect(self.esporta_dati)
        self.pulsante_ia = QPushButton("Analizza con l'IA")
        self.pulsante_ia.setEnabled(False)
        self.pulsante_ia.setToolTip("Arriva con la tappa 12: il modello scelto leggerà questo grafico.")
        for b in (self.pulsante_crea, self.pulsante_png, self.pulsante_csv, self.pulsante_ia):
            azioni.addWidget(b)
        azioni.addStretch(1)
        g.addLayout(azioni)
        c.addWidget(riquadro)

        # funzioni avanzate: rischio, segnali, fondamentali, confronto, grafici salvati (a schede)
        self.pulsante_dettagli = QPushButton("▸ Funzioni avanzate")
        self.pulsante_dettagli.setCheckable(True)
        self.pulsante_dettagli.setToolTip("Rischio e stop-loss, segnali, fondamentali, confronto con altri "
                                          "strumenti e grafici salvati.")
        self.pulsante_dettagli.toggled.connect(self._mostra_dettagli)
        r = QHBoxLayout()
        r.addWidget(self.pulsante_dettagli)
        r.addStretch(1)
        c.addLayout(r)
        self.dettagli = QFrame()
        d = QVBoxLayout(self.dettagli)
        d.setContentsMargins(0, 0, 0, 0)
        d.setSpacing(10)
        schede = QHBoxLayout()
        schede.setSpacing(4)
        self._gruppo_avanzate = QButtonGroup(self)
        self.pulsanti_avanzate: dict[str, QPushButton] = {}
        self.pila_avanzate = Pila()
        for chiave, testo, costruisci in (("rischio", "Rischio e stop", self._costruisci_rischio),
                                          ("segnali", "Segnali", self._costruisci_segnali),
                                          ("fondamentali", "Fondamentali", self._costruisci_fondamentali),
                                          ("confronto", "Confronta", self._costruisci_confronto),
                                          ("viste", "Grafici salvati", self._costruisci_viste)):
            b = QPushButton(testo)
            b.setCheckable(True)
            b.setObjectName("pulsantePeriodo")
            b.clicked.connect(lambda _=False, k=chiave: self.scegli_avanzata(k))
            self._gruppo_avanzate.addButton(b)
            self.pulsanti_avanzate[chiave] = b
            schede.addWidget(b)
            pagina = QWidget()
            pl = QVBoxLayout(pagina)
            pl.setContentsMargins(0, 0, 0, 0)
            costruisci(pl)
            self.pila_avanzate.addWidget(pagina)
        schede.addStretch(1)
        d.addLayout(schede)
        d.addWidget(self.pila_avanzate)
        self.dettagli.setVisible(False)
        c.addWidget(self.dettagli)
        self.corpo.addWidget(self.contenuto)
        self.corpo.addStretch(1)
        self._aggiorna_controlli_tipo()
        self.scegli_avanzata(str(self.preferenze.valore("analisi/scheda_avanzata", "rischio")), salva=False)
        self.mostra_opzioni(self.preferenze.booleano("analisi/opzioni_aperte", False), salva=False)
        if self.preferenze.booleano("analisi/avanzate_aperte", False):
            self.pulsante_dettagli.setChecked(True)

    def _costruisci_rischio(self, lay) -> None:
        f, l = _riquadro()
        l.addWidget(_etichetta("Rischio e stop-loss", "titoloRiquadro"))
        self.testo_rischio = _etichetta("", None)
        self.testo_rischio.setTextFormat(Qt.TextFormat.RichText)
        l.addWidget(self.testo_rischio)
        lay.addWidget(f)

    def _costruisci_fondamentali(self, lay) -> None:
        f, l = _riquadro()
        l.addWidget(_etichetta("Fondamentali (società USA, bilanci ufficiali SEC)", "titoloRiquadro"))
        self.testo_fondamentali = _etichetta("", None)
        self.testo_fondamentali.setTextFormat(Qt.TextFormat.RichText)
        l.addWidget(self.testo_fondamentali)
        self.pulsante_fondamentali = QPushButton("Scarica i fondamentali")
        self.pulsante_fondamentali.clicked.connect(self.scarica_fondamentali)
        r = QHBoxLayout()
        r.addWidget(self.pulsante_fondamentali)
        r.addStretch(1)
        l.addLayout(r)
        lay.addWidget(f)

    def _costruisci_confronto(self, lay) -> None:
        f, l = _riquadro()
        l.addWidget(_etichetta("Confronta (tutti fatti partire da 100 all'inizio del periodo)", "titoloRiquadro"))
        r = QHBoxLayout()
        self.confronti: list[QComboBox] = []
        for _ in range(3):
            cb = QComboBox()
            cb.setMinimumWidth(200)
            cb.currentIndexChanged.connect(lambda *_: self.aggiorna_confronto())
            self.confronti.append(cb)
            r.addWidget(cb)
        r.addStretch(1)
        l.addLayout(r)
        self.grafico_confronto = GraficoSemplice()
        self.grafico_confronto.setMinimumHeight(300)
        l.addWidget(self.grafico_confronto)
        l.addSpacing(6)
        self.testo_confronto = _etichetta("", "testoSecondario")
        l.addWidget(self.testo_confronto)
        lay.addWidget(f)

    def _costruisci_segnali(self, lay) -> None:
        f, l = _riquadro()
        testa = QHBoxLayout()
        testa.addWidget(_etichetta("Segnali", "titoloRiquadro"))
        testa.addStretch(1)
        testa.addWidget(QLabel("Cosa è successo dopo"))
        self.scelta_orizzonte = QComboBox()
        for n, testo in ((5, "5 giorni di borsa (una settimana)"), (20, "20 giorni (un mese)"),
                         (60, "60 giorni (un trimestre)")):
            self.scelta_orizzonte.addItem(testo, n)
        self.scelta_orizzonte.setCurrentIndex(max(0, self.scelta_orizzonte.findData(motore_segnali.orizzonte())))
        self.scelta_orizzonte.currentIndexChanged.connect(self._orizzonte_cambiato)
        testa.addWidget(self.scelta_orizzonte)
        l.addLayout(testa)
        self.riepilogo_segnali = _etichetta("", "sottotitolo")
        l.addWidget(self.riepilogo_segnali)
        self.testo_segnali = _etichetta("", None)
        self.testo_segnali.setTextFormat(Qt.TextFormat.RichText)
        self.testo_segnali.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse)
        self.testo_segnali.setOpenExternalLinks(False)
        self.testo_segnali.linkHovered.connect(self._spiegazione_su_parola)
        self.testo_segnali.linkActivated.connect(self._spiegazione_su_parola)
        self._spiegazioni_schede: dict[str, str] = {}
        l.addWidget(self.testo_segnali)
        self.pulsante_tutti_segnali = QPushButton("Mostra tutti i segnali")
        self.pulsante_tutti_segnali.setCheckable(True)
        self.pulsante_tutti_segnali.toggled.connect(self._mostra_tutti_segnali)
        r = QHBoxLayout()
        r.addWidget(self.pulsante_tutti_segnali)
        r.addStretch(1)
        l.addLayout(r)
        self.tabella_segnali = _tabella(["Segnale", "Ultima volta", "Casi", "In rialzo dopo",
                                         "Di solito", "Differenza (punti)", "Casi storici"])
        intestazione = self.tabella_segnali.horizontalHeader()
        intestazione.setStretchLastSection(False)
        intestazione.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)  # il nome si accorcia se manca spazio
        intestazione.setMinimumSectionSize(60)
        self.tabella_segnali.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tabella_segnali.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.tabella_segnali.setVisible(False)
        l.addWidget(self.tabella_segnali)
        self.nota_segnali = _etichetta("«Di solito»: quante volte il prezzo saliva in un giorno qualsiasi. "
                                       "* casi contati anche sugli altri strumenti dello stesso tipo, perché quelli "
                                       "dello strumento erano pochi. «caso?»: differenza troppo piccola per "
                                       "escludere la fortuna (la soglia è severa: con tanti segnali "
                                       "qualcuno sembra funzionare per puro caso). Casi storici: pochissimi (meno di "
                                       "10), pochi (10-19), abbastanza (20-39), molti (40-79), moltissimi (80 o più); "
                                       "dicono quanto fidarti della percentuale, non se il segnale funziona. Passa il "
                                       "mouse sui casi per la spiegazione.", "testoSecondario")
        self.nota_segnali.setWordWrap(True)
        self.nota_segnali.setVisible(False)
        l.addWidget(self.nota_segnali)
        l.addWidget(_etichetta("Percentuali calcolate sulla storia dei prezzi, non garanzie: il passato non si "
                               "ripete per forza. Non è consulenza finanziaria.", "testoSecondario"))
        lay.addWidget(f)
        self._cache_segnali: dict = {}

    def _costruisci_viste(self, lay) -> None:
        f, l = _riquadro()
        l.addWidget(_etichetta("I tuoi grafici salvati", "titoloRiquadro"))
        self.elenco_viste = QListWidget()
        self.elenco_viste.setMaximumHeight(160)
        self.elenco_viste.itemDoubleClicked.connect(lambda it: self.apri_vista(it.data(Qt.ItemDataRole.UserRole)))
        l.addWidget(self.elenco_viste)
        r = QHBoxLayout()
        apri = QPushButton("Apri")
        apri.clicked.connect(lambda: self.apri_vista(self._vista_scelta()))
        elimina = QPushButton("Elimina")
        elimina.clicked.connect(self.elimina_vista)
        r.addWidget(apri)
        r.addWidget(elimina)
        r.addStretch(1)
        l.addLayout(r)
        lay.addWidget(f)

    # ============================================================== tema
    def applica_tema(self, t: Tema) -> None:
        self._tema = t
        for w in (self.grafico, self.grafico_semplice, self.grafico_distribuzione, self.tabella_mensile,
                  self.grafico_confronto):
            w.applica_tema(t)
        if self.ticker:
            self.aggiorna_grafico()
            self.aggiorna_confronto()

    # ========================================================= strumenti
    def ricarica_strumenti(self) -> None:
        righe = db.carica_strumenti().to_dict("records")
        righe = [r for r in righe if r.get("giorni")]
        self.vuoto.setVisible(not righe)
        self.contenuto.setVisible(bool(righe))
        attuale = self.ticker or self.preferenze.valore("analisi/strumento")
        self.scelta.blockSignals(True)
        self.scelta.clear()
        for r in righe:
            self.scelta.addItem(f"{r['ticker']}  ·  {r.get('nome') or ''}".rstrip(" ·"), r["ticker"])
        self.scelta.blockSignals(False)
        for cb in self.confronti:
            prima = cb.currentData()
            cb.blockSignals(True)
            cb.clear()
            cb.addItem("— nessuno —", None)
            for r in righe:
                cb.addItem(r["ticker"], r["ticker"])
            cb.setCurrentIndex(max(0, cb.findData(prima)))
            cb.blockSignals(False)
        self._ricarica_periodi_salvati()
        self._ricarica_viste()
        tickers = [r["ticker"] for r in righe]
        if not tickers:
            self.ticker = None
            return
        self.mostra(attuale if attuale in tickers else tickers[0])

    def _scelto_da_elenco(self, indice: int) -> None:
        t = self.scelta.itemData(indice)
        if t:
            self.mostra(t)

    def _invio_ricerca(self) -> None:
        testo = self.scelta.currentText().strip()
        if not testo:
            return
        voce = testo.split("·")[0].strip().upper()
        for i in range(self.scelta.count()):
            dato = self.scelta.itemData(i)
            if dato == voce or testo.lower() in self.scelta.itemText(i).lower():
                self.scelta.setCurrentIndex(i)
                self.mostra(dato)
                return
        self.aggiungi(testo)

    def aggiungi(self, testo: str | None = None) -> bool:
        d = DialogoAggiungi(self)
        if testo:
            d.campo_ricerca.setText(testo)
            d.cerca()
        if d.exec() != QDialog.DialogCode.Accepted or not d.risultato:
            return False
        self.datiCambiati.emit()
        self.ticker = d.risultato["ticker"]
        self.ricarica_strumenti()
        self.avviso.emit(f"{self.ticker} aggiunto.")
        return True

    def mostra(self, ticker: str) -> None:
        self.ticker = ticker
        self.preferenze.scrivi("analisi/strumento", ticker)
        i = self.scelta.findData(ticker)
        if i >= 0:
            self.scelta.blockSignals(True)
            self.scelta.setCurrentIndex(i)
            self.scelta.blockSignals(False)
        self._ohlc = db.carica_ohlc(ticker)
        self._chiusure = pulisci(self._ohlc["chiusura"]) if len(self._ohlc) else pd.Series(dtype=float)
        self.titolo_stato.blockSignals(True)
        self.titolo_stato.setChecked(bool(self.preferenze.valore(f"fiscale/stato/{ticker}", "")))
        self.titolo_stato.blockSignals(False)
        self._limiti_date()
        self.scegli_periodo(self.periodo_rapido or calcoli.PERIODO_PREDEFINITO, ridisegna=False)
        self.aggiorna_grafico()
        self._aggiorna_fondamentali()
        self.aggiorna_confronto()
        if self.dettagli.isVisible():
            self.aggiorna_segnali()

    def _limiti_date(self) -> None:
        if len(self._chiusure) == 0:
            return
        primo, ultimo = self._chiusure.index[0].date(), self._chiusure.index[-1].date()
        for campo in (self.dal, self.al):
            campo.blockSignals(True)
            campo.setDateRange(QDate(primo.year, primo.month, primo.day), QDate(ultimo.year, ultimo.month, ultimo.day))
            campo.blockSignals(False)

    @property
    def primo_ultimo(self) -> tuple[date, date] | None:
        if len(self._chiusure) == 0:
            return None
        return self._chiusure.index[0].date(), self._chiusure.index[-1].date()

    # =========================================================== periodi
    def scegli_periodo(self, chiave: str, ridisegna: bool = True) -> None:
        pu = self.primo_ultimo
        if pu is None:
            return
        self.periodo_rapido = chiave
        self.preferenze.scrivi("analisi/periodo", chiave)
        self.inizio, self.fine = calcoli.intervallo(chiave, *pu)
        self._segna_periodo()
        if ridisegna:
            if self.tipo.currentData() in ("linea", "area") + CANDELE:
                self.grafico.mostra_intervallo(self.inizio, self.fine)
                if self.tipo.currentData() in CANDELE and self.raggruppa.currentData() == "auto":
                    self.aggiorna_grafico()
            else:
                self.aggiorna_grafico()
        self.aggiorna_numeri()

    def imposta_intervallo(self, inizio: date, fine: date, ridisegna: bool = True) -> None:
        pu = self.primo_ultimo
        if pu is None:
            return
        inizio, fine = max(inizio, pu[0]), min(fine, pu[1])
        if fine <= inizio:
            return
        self.inizio, self.fine = inizio, fine
        self.periodo_rapido = periodo_rapido_per(inizio, fine, *pu)
        self._segna_periodo()
        if ridisegna:
            if self.tipo.currentData() in ("linea", "area") or (
                    self.tipo.currentData() in CANDELE and self.raggruppa.currentData() != "auto"):
                self.grafico.mostra_intervallo(inizio, fine)
            else:
                self.aggiorna_grafico()
        self.aggiorna_numeri()

    def _segna_periodo(self) -> None:
        self._gruppo_periodi.setExclusive(False)
        for k, b in self.pulsanti_periodo.items():
            b.setChecked(k == self.periodo_rapido)
        self._gruppo_periodi.setExclusive(True)
        for campo, d in ((self.dal, self.inizio), (self.al, self.fine)):
            campo.blockSignals(True)
            campo.setDate(QDate(d.year, d.month, d.day))
            campo.blockSignals(False)

    def _date_scritte(self) -> None:
        self.imposta_intervallo(self.dal.date().toPython(), self.al.date().toPython())

    def _date_dal_calendario(self, *_):
        if self.dal.calendarWidget().isVisible() or self.al.calendarWidget().isVisible():
            self._date_scritte()

    def _intervallo_dal_grafico(self, inizio: date, fine: date) -> None:
        pu = self.primo_ultimo
        if pu is None:
            return
        self.inizio, self.fine = max(inizio, pu[0]), min(fine, pu[1])
        self.periodo_rapido = periodo_rapido_per(self.inizio, self.fine, *pu)
        self._segna_periodo()
        self.aggiorna_numeri()

    def _ripristina_periodo(self) -> None:
        self.scegli_periodo(self.preferenze.valore("analisi/periodo", calcoli.PERIODO_PREDEFINITO))

    def _ricarica_periodi_salvati(self) -> None:
        self.periodi_salvati.clear()
        self.periodi_salvati.addItem("— scegli —", None)
        for p in db.periodi():
            testo = p["nome"] + "  (" + (f"{p['inizio']:%d/%m/%Y}" if p["inizio"] else "inizio") + " – " + \
                (f"{p['fine']:%d/%m/%Y}" if p["fine"] else "oggi") + ")"
            self.periodi_salvati.addItem(testo, p)
        self.pulsante_elimina_periodo.setEnabled(self.periodi_salvati.count() > 1)

    def _periodo_salvato_scelto(self, indice: int) -> None:
        p = self.periodi_salvati.itemData(indice)
        if not p or self.primo_ultimo is None:
            return
        primo, ultimo = self.primo_ultimo
        self.imposta_intervallo(p["inizio"] or primo, p["fine"] or ultimo)

    def salva_periodo(self) -> str | None:
        if self.inizio is None:
            return None
        nome = self.dialoghi.chiedi_testo(self, "Salva periodo", "Nome del periodo (es. «Dal mio primo acquisto»):")
        if not nome:
            return None
        fine = None if self.primo_ultimo and self.fine == self.primo_ultimo[1] else self.fine
        codice = db.salva_periodo(nome, self.inizio, fine)
        self._ricarica_periodi_salvati()
        self.avviso.emit(f"Periodo «{nome}» salvato" + (": finisce sempre all'ultimo giorno disponibile." if fine is None else "."))
        return codice

    def elimina_periodo(self) -> None:
        p = self.periodi_salvati.currentData()
        if not p:
            self.avviso.emit("Scegli prima un periodo dall'elenco.")
            return
        db.elimina_periodo(p["uuid"])
        self._ricarica_periodi_salvati()

    # ============================================================ grafico
    def _opzione(self, chiave: str, valore: bool) -> None:
        self.preferenze.scrivi(f"analisi/{chiave}", "true" if valore else "false")
        self.aggiorna_grafico()

    def _tipo_cambiato(self, *_):
        self.preferenze.scrivi("analisi/tipo", self.tipo.currentData())
        self._aggiorna_controlli_tipo()
        self.aggiorna_grafico()

    def _aggiorna_controlli_tipo(self) -> None:
        tipo = self.tipo.currentData()
        prezzo = tipo in ("linea", "area") + CANDELE
        for w in (self.etichetta_raggruppa, self.raggruppa):
            w.setVisible(tipo in CANDELE)
        for w in (self.casella_medie, self.casella_stop, self.casella_volumi, self.casella_log, self.casella_segnali):
            w.setVisible(prezzo)
        self.spiegazione.setText(SPIEGAZIONI.get(tipo, ""))

    def regola_candele(self) -> str:
        scelta = self.raggruppa.currentData()
        if scelta != "auto" or self.inizio is None:
            return scelta if scelta != "auto" else "G"
        return calcoli.raggruppamento_automatico(self.inizio, self.fine)

    def stop_pct(self) -> float:
        return db.leggi_numero("stop_predefinito", 15.0)

    def aggiorna_grafico(self) -> None:
        if not self.ticker or self.inizio is None:
            return
        tipo = self.tipo.currentData()
        nota = ""
        chiusure = self._chiusure
        if tipo in ("linea", "area") + CANDELE:
            df = self._ohlc
            disegna = tipo
            if tipo in CANDELE and not calcoli.ha_candele(df):
                disegna = "linea"
                nota = ("Per questo strumento ci sono solo i prezzi di chiusura (file importato o storico "
                        "salvato prima delle candele): mostro la linea. Dopo il prossimo «Aggiorna dati» le "
                        "candele saranno disponibili, se la fonte le fornisce.")
            if disegna in CANDELE:
                df = calcoli.ricampiona(df, self.regola_candele())
                if disegna == "heikin":
                    df = calcoli.heikin_ashi(df)
            medie = calcoli.medie_mobili(chiusure) if self.casella_medie.isChecked() else None
            stop = calcoli.linea_stop(chiusure, self.stop_pct(), self.inizio) if self.casella_stop.isChecked() else None
            log = self.casella_log.isChecked()
            segni = self.segni_per_grafico() if self.casella_segnali.isChecked() else None
            self.grafico.imposta(disegna, df, chiusure, self.inizio, self.fine, medie=medie, stop=stop,
                                 volumi=self.casella_volumi.isChecked(), log=log, segnali=segni)
            if self.casella_volumi.isChecked() and not df["volume"].notna().any():
                nota = (nota + " " if nota else "") + "Nessun dato sui volumi per questo strumento."
            self.pila.setCurrentWidget(self.grafico)
        elif tipo == "perdita":
            self.grafico_semplice.perdita(calcoli.perdita_dal_massimo(calcoli.taglia(chiusure, self.inizio, self.fine)))
            self.pila.setCurrentWidget(self.grafico_semplice)
        elif tipo == "mensili":
            tab = calcoli.tabella_rendimenti_mensili(calcoli.taglia(chiusure, self.inizio, self.fine))
            self.tabella_mensile.imposta(tab)
            self.pila.setCurrentWidget(self.tabella_mensile)
            if len(tab) == 0:
                nota = "Periodo troppo corto per i rendimenti mensili."
        elif tipo == "distribuzione":
            d = calcoli.distribuzione(calcoli.taglia(chiusure, self.inizio, self.fine))
            self.grafico_distribuzione.distribuzione(d)
            self.pila.setCurrentWidget(self.grafico_distribuzione)
            if d:
                nota = ""
                self.spiegazione.setText(
                    SPIEGAZIONI["distribuzione"] + f" Su {d['giorni']} giorni: {_pct(d['positivi'], False)} in "
                    f"rialzo; giorno peggiore {d['peggiore']:+.1f}%".replace(".", ",") +
                    f" ({d['data_peggiore']:%d/%m/%Y}), migliore {d['migliore']:+.1f}%".replace(".", ",") +
                    f" ({d['data_migliore']:%d/%m/%Y}).")
            else:
                nota = "Periodo troppo corto per la distribuzione (servono almeno 20 giorni)."
        self.nota.setText(nota)
        self.nota.setVisible(bool(nota))
        self.aggiorna_numeri()

    # ============================================================== numeri
    def _valuta(self) -> str:
        """Valuta dei prezzi del simbolo scelto (la stessa del Portafoglio); vuota per serie dimostrative."""
        if not self.ticker or db.strumento(self.ticker) is None:
            return ""
        try:
            from finanza.operazioni import valuta_titolo
            return valuta_titolo(self.ticker)
        except Exception:  # noqa: BLE001
            return (db.strumento(self.ticker) or {}).get("valuta") or ""

    def aggiorna_numeri(self) -> None:
        if self.inizio is None or len(self._chiusure) == 0:
            return
        n = calcoli.numeri_chiave(self._chiusure, self.inizio, self.fine, self.periodo_rapido)
        valuta = self._valuta()
        d = decimali_prezzo(n["prezzo"] or 0)
        self.valore_prezzo.setText(f"{numero(n['prezzo'], d)} {valuta}".strip())
        self.sotto_prezzo.setText(f"{_pct(n['variazione_giorno'])} rispetto al giorno prima · "
                                  f"{n['data']:%d/%m/%Y}" if n["data"] else "")
        self.valore_rendimento.setText(_pct(n["rendimento"]))
        self.sotto_rendimento.setText(f"lordo, dal {self.inizio:%d/%m/%Y} al {self.fine:%d/%m/%Y}")
        self.aggiorna_netto()
        self.valore_rischio.setText(n["rischio"].capitalize() if n["rischio"] else "—")
        self.sotto_rischio.setText(f"volatilità {_pct(n['volatilita'], False)} all'anno" if n["volatilita"] else
                                   "servono almeno 20 giorni")
        self.valore_perdita.setText(_pct(n["perdita_massima"]) if n["perdita_massima"] is not None else "—")
        self.sotto_perdita.setText(f"dal {n['perdita_dal']:%d/%m/%Y} al {n['perdita_al']:%d/%m/%Y}"
                                   if n.get("perdita_dal") and (n["perdita_massima"] or 0) < 0 else "")
        for etichetta, valore in ((self.valore_rendimento, n["rendimento"]), (self.valore_perdita, n["perdita_massima"])):
            colore = self._tema.testo if valore is None or abs(valore) < 0.0005 else (
                self._tema.verde if valore > 0 else self._tema.rosso)
            etichetta.setStyleSheet(f"color: {colore};")
        colori_rischio = {"basso": self._tema.verde, "medio": self._tema.giallo, "alto": self._tema.rosso}
        self.valore_rischio.setStyleSheet(f"color: {colori_rischio.get(n['rischio'], self._tema.testo)};")
        self.frase.setText(n["frase"])
        if self.dettagli.isVisible():
            self._aggiorna_rischio()
            self.aggiorna_confronto()

    # =============================================================== netto
    def calcola_netto(self) -> dict | None:
        """Rendimento netto di chi avesse investito la somma ipotetica all'inizio e venduto alla fine."""
        if self.inizio is None or len(self._chiusure) == 0:
            return None
        periodo = self._chiusure.loc[pd.Timestamp(self.inizio):pd.Timestamp(self.fine)].dropna()
        if len(periodo) < 2:
            return None
        try:
            return fiscale.netto_periodo(float(periodo.iloc[0]), float(periodo.iloc[-1]), periodo.index[0].date(),
                                         periodo.index[-1].date(), self.preferenze.capitale_ipotetico,
                                         self.preferenze.regole_fiscali, self.titolo_stato.isChecked())
        except ValueError:
            return None

    def aggiorna_netto(self) -> None:
        r = self.calcola_netto()
        if r is None:
            self.netto_rendimento.setText("")
            return
        colore = self._tema.verde if r["netto"] > 0.0005 else self._tema.rosso if r["netto"] < -0.0005 else \
            self._tema.testo
        euro = lambda x: numero(x, 2) + " €"  # noqa: E731
        self.netto_rendimento.setText(
            f"Netto <b style='color:{colore}'>{_pct(r['netto'])}</b> su {numero(r['capitale'], 0)} € investiti")
        self.netto_rendimento.setToolTip(
            f"Stima per chi avesse investito {euro(r['capitale'])} all'inizio e venduto alla fine:\n"
            f"commissioni {euro(r['commissioni'])} · bollo {euro(r['bollo'])} · tassa "
            f"{numero(r['aliquota'] * 100, 1)}% sul guadagno {euro(r['tassa'])}\n"
            f"Si ritrovano {euro(r['finale'])} (guadagno netto {euro(r['guadagno_netto'])}).\n"
            "Il cambio di valuta non è considerato. Regole e somma in Impostazioni → Tasse e commissioni.")

    def _titolo_stato(self, attivo: bool) -> None:
        if self.ticker:
            self.preferenze.scrivi(f"fiscale/stato/{self.ticker}", "1" if attivo else "")
        self.aggiorna_netto()

    # ============================================================ dettagli
    AVANZATE = ("rischio", "segnali", "fondamentali", "confronto", "viste")

    def scegli_avanzata(self, chiave: str, salva: bool = True) -> None:
        chiave = chiave if chiave in self.AVANZATE else "rischio"
        self.pila_avanzate.setCurrentIndex(self.AVANZATE.index(chiave))
        self.pulsanti_avanzate[chiave].setChecked(True)
        if salva:
            self.preferenze.scrivi("analisi/scheda_avanzata", chiave)
            if self.dettagli.isVisible() and self.ticker:
                {"rischio": self._aggiorna_rischio, "segnali": self.aggiorna_segnali,
                 "fondamentali": self._aggiorna_fondamentali, "confronto": self.aggiorna_confronto,
                 "viste": lambda: None}[chiave]()

    def mostra_opzioni(self, attivo: bool, salva: bool = True) -> None:
        self.opzioni.setVisible(attivo)
        if self.pulsante_opzioni.isChecked() != attivo:
            self.pulsante_opzioni.blockSignals(True)
            self.pulsante_opzioni.setChecked(attivo)
            self.pulsante_opzioni.blockSignals(False)
        if salva:
            self.preferenze.scrivi("analisi/opzioni_aperte", "1" if attivo else "")

    def _mostra_dettagli(self, attivo: bool) -> None:
        self.dettagli.setVisible(attivo)
        self.pulsante_dettagli.setText(("▾ " if attivo else "▸ ") + "Funzioni avanzate")
        self.preferenze.scrivi("analisi/avanzate_aperte", "1" if attivo else "")
        if attivo:
            self._aggiorna_rischio()
            self._aggiorna_fondamentali()
            self.aggiorna_confronto()
            self.aggiorna_segnali()

    def _aggiorna_rischio(self) -> None:
        if len(self._chiusure) == 0:
            return
        stop = self.stop_pct()
        ultimo = float(self._chiusure.iloc[-1])
        massimo = float(calcoli.taglia(self._chiusure, self.inizio, self.fine).max())
        livello = massimo * (1 - stop / 100)
        distanza = ultimo / livello - 1
        valuta = self._valuta()
        testo = (f"Con uno stop del {numero(stop, 1)}% che segue il prezzo, partendo dal massimo del periodo "
                 f"({numero(massimo, decimali_prezzo(massimo))} {valuta}) lo stop sarebbe a "
                 f"<b>{numero(livello, decimali_prezzo(livello))} {valuta}</b>: ")
        if distanza >= 0:
            testo += f"il prezzo attuale è {_pct(distanza, False)} sopra."
        else:
            testo += f"il prezzo attuale è {_pct(-distanza, False)} sotto, quindi lo stop <b>sarebbe già scattato</b>."
        storia = calcoli.stop_storico(self._chiusure, stop)
        if storia:
            testo += (f"<br>Nella storia: comprando in un giorno qualsiasi, lo stop sarebbe scattato entro un anno "
                      f"nel <b>{_pct(storia['probabilita_stop'], False)}</b> dei {storia['casi']} casi; "
                      f"rendimento mediano dopo un anno {_pct(storia['rendimento_mediano_senza_stop'])} senza stop e "
                      f"{_pct(storia['rendimento_mediano_con_stop'])} con lo stop.")
        else:
            testo += "<br>Per la prova sullo storico serve più di un anno di prezzi."
        testo += "<br><span>Lo stop si cambia in Impostazioni → Investimenti.</span>"
        self.testo_rischio.setText(testo)

    def _aggiorna_fondamentali(self) -> None:
        if not self.ticker:
            return
        dati, quando = fondamentali.carica(self.ticker)
        us = "." not in self.ticker or self.ticker.endswith(".US")
        self.pulsante_fondamentali.setVisible(us)
        if not us:
            self.testo_fondamentali.setText("Disponibili solo per le società quotate negli Stati Uniti; "
                                            "gli ETF e i titoli europei non hanno questi dati nella SEC.")
            return
        if not dati:
            self.testo_fondamentali.setText("Non ancora scaricati. Serve il contatto per SEC in Impostazioni → "
                                            "Fonti e chiavi.")
            self.pulsante_fondamentali.setText("Scarica i fondamentali")
            return
        self.pulsante_fondamentali.setText("Aggiorna i fondamentali")
        es = dati.get("esercizi") or []
        righe = ["<table cellspacing='0' cellpadding='4'><tr><th align='left'>Anno</th><th align='right'>Ricavi</th>"
                 "<th align='right'>Utile netto</th><th align='right'>Margine netto</th>"
                 "<th align='right'>Passivo / attivo</th></tr>"]
        for e in es[-5:]:
            def mld(v):
                return "—" if v is None else numero(v / 1e9, 1) + " mld"
            righe.append(f"<tr><td>{e['anno']}</td><td align='right'>{mld(e.get('ricavi'))}</td>"
                         f"<td align='right'>{mld(e.get('utile_netto'))}</td>"
                         f"<td align='right'>{_pct(e.get('margine_netto'), False)}</td>"
                         f"<td align='right'>{_pct(e.get('passivo_su_attivo'), False)}</td></tr>")
        righe.append("</table>")
        oss = dati.get("osservazioni") or []
        testo = f"<b>{dati.get('nome', '')}</b> · valuta {dati.get('valuta', 'USD')}" + "".join(righe)
        if oss:
            testo += "<br>" + "<br>".join(f"• {o}" for o in oss[:4])
        if quando:
            testo += f"<br><span>Aggiornati il {str(quando)[:10]}.</span>"
        self.testo_fondamentali.setText(testo)

    def scarica_fondamentali(self) -> Lavoro | None:
        if not self.ticker or self._lavoro is not None:
            return None
        self.pulsante_fondamentali.setEnabled(False)
        self.testo_fondamentali.setText("Scarico i bilanci dalla SEC…")
        lavoro = Lavoro(fondamentali.scarica, self.ticker, parent=self)
        lavoro.finito.connect(lambda _: self._aggiorna_fondamentali())
        lavoro.errore.connect(lambda m: self.testo_fondamentali.setText(m))
        lavoro.finished.connect(self._fine_fondamentali)
        self._lavoro = lavoro
        lavoro.start()
        return lavoro

    def _fine_fondamentali(self) -> None:
        self._lavoro = None
        self.pulsante_fondamentali.setEnabled(True)

    def aggiorna_confronto(self) -> None:
        if not self.ticker or self.inizio is None:
            return
        scelti = [self.ticker] + [cb.currentData() for cb in self.confronti if cb.currentData()]
        scelti = list(dict.fromkeys(scelti))
        serie = {t: db.carica_prezzi(t) for t in scelti}
        tab = calcoli.base_100(serie, self.inizio, self.fine)
        if len(tab) == 0 or len(scelti) == 1:
            self.grafico_confronto.pulisci()
            self.testo_confronto.setText("Scegli fino a 3 strumenti da mettere a confronto.")
            if len(tab):
                self.grafico_confronto.linee([{"nome": self.ticker, "date": tab.index,
                                               "valori": tab[self.ticker].to_numpy(), "asse": "sinistra"}])
            return
        tracce = [{"nome": c, "date": tab.index, "valori": tab[c].to_numpy(), "asse": "sinistra"} for c in tab.columns]
        self.grafico_confronto.linee(tracce)
        finali = tab.iloc[-1].sort_values(ascending=False)
        self.testo_confronto.setText("Dal " + f"{tab.index[0]:%d/%m/%Y}: " +
                                     ", ".join(f"{c} {_pct(v / 100 - 1)}" for c, v in finali.items()) + ".")

    # ============================================================ segnali
    def analisi_segnali(self) -> dict | None:
        if not self.ticker or len(self._chiusure) == 0:
            return None
        chiave = (self.ticker, self._chiusure.index[-1], motore_segnali.orizzonte(),
                  tuple(sorted(motore_segnali.spenti())), len(self._chiusure))
        if chiave not in self._cache_segnali:
            self._cache_segnali = {chiave: motore_segnali.analizza(self.ticker)}
        return self._cache_segnali[chiave]

    def segnali_cambiati(self) -> None:
        """Dalle Impostazioni: segnali accesi o orizzonte cambiati."""
        self.scelta_orizzonte.blockSignals(True)
        self.scelta_orizzonte.setCurrentIndex(max(0, self.scelta_orizzonte.findData(motore_segnali.orizzonte())))
        self.scelta_orizzonte.blockSignals(False)
        if self.dettagli.isVisible():
            self.aggiorna_segnali()
        if self.casella_segnali.isChecked():
            self.aggiorna_grafico()

    def _orizzonte_cambiato(self, *_):
        motore_segnali.imposta_orizzonte(self.scelta_orizzonte.currentData())
        self.aggiorna_segnali()

    def _mostra_tutti_segnali(self, attivo: bool) -> None:
        self.tabella_segnali.setVisible(attivo)
        self.nota_segnali.setVisible(attivo)
        self.pulsante_tutti_segnali.setText("Nascondi l'elenco" if attivo else "Mostra tutti i segnali")
        if attivo:
            self.aggiorna_segnali()

    def _freccia(self, direzione: int) -> tuple[str, str]:
        t = self._tema
        return {1: ("▲", t.verde), -1: ("▼", t.rosso)}.get(direzione, ("●", t.giallo))

    def aggiorna_segnali(self) -> None:
        a = self.analisi_segnali()
        if a is None:
            return
        n = a["orizzonte"]
        self.riepilogo_segnali.setText(a["riepilogo"])
        blocchi = []
        spiega = motore_segnali.spiegazioni_attive()
        self._spiegazioni_schede = {}
        for k, v in enumerate(a["attivi"]):
            freccia, colore = self._freccia(v["direzione"])
            quando = "oggi" if v["giorni_fa"] == 0 else "ieri" if v["giorni_fa"] == 1 else f"{v['giorni_fa']} giorni fa"
            testo = motore_segnali.frase(v, n, self.ticker)
            st, origine = motore_segnali.statistiche_da_mostrare(v)
            if spiega and st:
                chiave = f"affidabilita:{k}"
                self._spiegazioni_schede[chiave] = self.spiegazione_affidabilita(v)
                aff = motore_segnali.QUANTI_CASI.get(st["affidabilita"], st["affidabilita"])
                testo = testo.replace(
                    f"Casi storici: {aff}.",
                    f"Casi storici: <a href='{chiave}' style='color:{self._tema.testo}; "
                    f"text-decoration:underline'>{aff}</a>.")
            blocchi.append(
                f"<p style='margin-bottom:10px'><span style='color:{colore}; font-size:15px'>{freccia}</span> "
                f"<b>{v['nome']}</b> · {quando}<br>{testo}"
                f"<br><span style='color:{self._tema.testo_secondario}'>{v['spiegazione']}</span></p>")
        self.testo_segnali.setText("".join(blocchi))
        self.testo_segnali.setVisible(bool(blocchi))
        if not self.pulsante_tutti_segnali.isChecked():
            return
        righe = [v for v in a["segnali"]]
        self.tabella_segnali.setRowCount(len(righe))
        for i, v in enumerate(righe):
            freccia, colore = self._freccia(v["direzione"])
            st, origine = motore_segnali.statistiche_da_mostrare(v)
            if not v["disponibile"]:
                valori = [f"{freccia} {v['nome']}", "—", "—", v["motivo"], "", "", ""]
            else:
                ultima = f"{v['ultima_volta']:%d/%m/%Y}" if v.get("ultima_volta") else "mai"
                casi = str(st["casi"]) + ("*" if origine == "incrociati" else "")
                punti = 0 if st["vantaggio"] is None else int(round(st["vantaggio"] * 100))
                diff = ("—" if st["vantaggio"] is None else (f"{punti:+d}" if punti else "0")
                        + ("" if st["oltre_il_caso"] else " (caso?)"))
                valori = [f"{freccia} {v['nome']}", ultima, casi, _pct(st["in_rialzo"], False),
                          _pct(st["base_in_rialzo"], False), diff,
                          motore_segnali.QUANTI_CASI.get(st["affidabilita"], st["affidabilita"])]
            for j, testo in enumerate(valori):
                it = QTableWidgetItem(testo)
                if j == 0:
                    it.setForeground(QColor(colore))
                    it.setToolTip(f"{v['nome']}: {v['spiegazione']}")
                if j == 5 and v["disponibile"] and st["vantaggio"] is not None and st["oltre_il_caso"]:
                    it.setForeground(QColor(self._tema.verde if st["vantaggio"] > 0 else self._tema.rosso))
                if j == 6 and spiega:
                    it.setToolTip(self.spiegazione_affidabilita(v))
                if j == 6 and v["disponibile"]:
                    colore_aff = {"scarsa": self._tema.rosso, "bassa": self._tema.giallo,
                                  "molto buona": self._tema.verde}.get(st["affidabilita"])
                    if colore_aff:
                        it.setForeground(QColor(colore_aff))
                self.tabella_segnali.setItem(i, j, it)
        self.tabella_segnali.setHorizontalHeaderItem(3, QTableWidgetItem(f"In rialzo dopo {n} g"))
        self.tabella_segnali.horizontalHeaderItem(4).setToolTip("Quante volte il prezzo saliva in un giorno qualsiasi, "
                                                                "segnale o no: il termine di paragone.")
        adatta_altezza(self.tabella_segnali, massimo_righe=25)

    def spiegazione_affidabilita(self, voce: dict) -> str:
        if not voce.get("disponibile", True):
            return voce.get("motivo", "")
        st, origine = motore_segnali.statistiche_da_mostrare(voce)
        propri = (voce.get("propri") or {}).get("casi")
        return motore_segnali.spiega_affidabilita(st, origine, self.ticker or "", propri)

    def _spiegazione_su_parola(self, collegamento: str) -> None:
        testo = self._spiegazioni_schede.get(collegamento)
        if testo:
            QToolTip.showText(QCursor.pos(), testo, self.testo_segnali)
        else:
            QToolTip.hideText()

    def segni_per_grafico(self) -> list[tuple]:
        a = self.analisi_segnali()
        if a is None:
            return []
        return [(giorno, v["direzione"], v["nome"]) for v in a["segnali"] if v.get("disponibile")
                for giorno in v.get("date_casi", [])]

    # ============================================================== viste
    def _ricarica_viste(self) -> None:
        self.elenco_viste.clear()
        for v in db.viste():
            it = QListWidgetItem(v["nome"])
            it.setData(Qt.ItemDataRole.UserRole, v)
            self.elenco_viste.addItem(it)
        if self.elenco_viste.count() == 0:
            it = QListWidgetItem("Nessun grafico salvato: creane uno con «Crea grafico…».")
            it.setFlags(Qt.ItemFlag.NoItemFlags)
            self.elenco_viste.addItem(it)

    def _vista_scelta(self) -> dict | None:
        it = self.elenco_viste.currentItem()
        return it.data(Qt.ItemDataRole.UserRole) if it else None

    def apri_crea_grafico(self, vista: dict | None = None) -> DialogoCreaGrafico:
        conf = vista["configurazione"] if vista else None
        if conf is None and self.ticker:
            conf = {"serie": [{"codice": f"prezzo:{self.ticker}", "asse": "sinistra"}], "tipo": "linea",
                    "periodo": {"dal": self.inizio.isoformat(), "al": self.fine.isoformat()} if self.periodo_rapido is None
                    else {"rapido": self.periodo_rapido}, "raggruppamento": "G", "scala": "normale"}
        d = DialogoCreaGrafico(self.dialoghi, self, conf, vista["nome"] if vista else "",
                               vista["uuid"] if vista else None, self._tema)
        d.vistaSalvata.connect(lambda _: (self._ricarica_viste(), self.avviso.emit("Grafico salvato.")))
        self._dialogo_grafico = d
        d.open()
        return d

    def apri_vista(self, vista: dict | None) -> DialogoCreaGrafico | None:
        if not vista:
            return None
        return self.apri_crea_grafico(vista)

    def elimina_vista(self) -> bool:
        v = self._vista_scelta()
        if not v:
            return False
        if not self.dialoghi.conferma(self, "Elimina grafico", f"Elimino il grafico «{v['nome']}»?", si="Elimina"):
            return False
        db.elimina_vista(v["uuid"])
        self._ricarica_viste()
        return True

    # =========================================================== esporta
    def _widget_visibile(self):
        return self.pila.currentWidget()

    def esporta_immagine(self):
        if not self.ticker:
            return None
        nome = f"{self.ticker} {TIPI[self.tipo.currentData()]} {date.today():%Y-%m-%d}.png"
        dest = self.dialoghi.salva_con_nome(self, "Esporta immagine", nome, "Immagine PNG (*.png)")
        if not dest:
            return None
        self._widget_visibile().grab().save(str(dest), "PNG")
        self.avviso.emit(f"Immagine salvata: {dest}")
        return dest

    def esporta_dati(self):
        if not self.ticker or self.inizio is None:
            return None
        nome = f"{self.ticker} {self.inizio:%Y-%m-%d} {self.fine:%Y-%m-%d}.csv"
        dest = self.dialoghi.salva_con_nome(self, "Esporta dati", nome, "File CSV (*.csv)")
        if not dest:
            return None
        df = calcoli.taglia(self._ohlc, self.inizio, self.fine).copy()
        df.index = [d.date() for d in df.index]
        df.index.name = "Data"
        df.columns = ["Apertura", "Massimo", "Minimo", "Chiusura", "Volume"]
        df.reset_index().to_csv(dest, sep=";", decimal=",", index=False, encoding="utf-8-sig")
        self.avviso.emit(f"Dati salvati: {dest}")
        return dest


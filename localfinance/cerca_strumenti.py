"""Ricerca di azioni ed ETF nei registri ufficiali (ESMA per l'Europa, SEC per gli Stati Uniti)."""

from __future__ import annotations

from html import escape

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from finanza import catalogo, db, mercato

from .lavori import Lavoro
from .sezioni import _etichetta, _riquadro

TIPI = (("tutti", "Azioni ed ETF"), ("azioni", "Solo azioni"), ("etf", "Solo ETF"))
AREE = (("europa", "Europa"), ("usa", "Stati Uniti"), ("tutte", "Entrambe"))
COLONNE = ("Nome", "Tipo", "ISIN o simbolo", "Valuta", "Dove si negozia")


def _gruppo(parent, voci, attiva, al_cambio) -> tuple[QHBoxLayout, dict[str, QPushButton]]:
    riga = QHBoxLayout()
    riga.setSpacing(4)
    gruppo = QButtonGroup(parent)
    pulsanti = {}
    for chiave, testo in voci:
        b = QPushButton(testo)
        b.setCheckable(True)
        b.setObjectName("pulsantePeriodo")
        b.setChecked(chiave == attiva)
        b.clicked.connect(lambda _=False, c=chiave: al_cambio(c))
        gruppo.addButton(b)
        pulsanti[chiave] = b
        riga.addWidget(b)
    return riga, pulsanti


class CercaStrumenti(QWidget):
    """Campo di ricerca, filtri, tabella dei risultati e scheda dello strumento scelto."""

    analizza = Signal(str)   # ISIN o simbolo da aggiungere/aprire in Analisi
    preferitiCambiati = Signal(str)   # codice aggiunto ("" se tolto)

    def __init__(self, preferenze, cerca=None):
        super().__init__()
        self.preferenze = preferenze
        self._cerca = cerca or catalogo.cerca
        self._lavoro: Lavoro | None = None
        self.voci: list[catalogo.Voce] = []
        self.tipo = str(preferenze.valore("mercati/cerca_tipo", "tutti"))
        self.area = str(preferenze.valore("mercati/cerca_area", "europa"))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        f, r = _riquadro()
        r.addWidget(_etichetta(
            "Cerca tra tutte le azioni e gli ETF negoziati nelle borse europee (registro ufficiale dell'ESMA, "
            "l'Autorità europea dei mercati) e tra le società quotate negli Stati Uniti (elenco ufficiale della "
            "SEC). Scrivi un nome, anche solo in parte, oppure un codice ISIN.", "testoSecondario"))
        riga = QHBoxLayout()
        self.campo = QLineEdit()
        self.campo.setPlaceholderText("Per esempio «Ferrari», «MSCI World», «Vanguard» oppure IE00BK5BQT80")
        self.campo.setClearButtonEnabled(True)
        self.campo.returnPressed.connect(self.cerca)
        self.pulsante_cerca = QPushButton("Cerca")
        self.pulsante_cerca.setObjectName("principale")
        self.pulsante_cerca.clicked.connect(self.cerca)
        riga.addWidget(self.campo, 1)
        riga.addWidget(self.pulsante_cerca)
        r.addLayout(riga)
        filtri = QHBoxLayout()
        g1, self.pulsanti_tipo = _gruppo(self, TIPI, self.tipo, self._tipo)
        g2, self.pulsanti_area = _gruppo(self, AREE, self.area, self._area)
        filtri.addLayout(g1)
        filtri.addSpacing(24)
        filtri.addLayout(g2)
        filtri.addStretch(1)
        r.addLayout(filtri)
        self.messaggio = _etichetta("", "testoSecondario")
        self.messaggio.setTextFormat(Qt.TextFormat.RichText)
        r.addWidget(self.messaggio)
        lay.addWidget(f)

        f, r = _riquadro()
        self.tabella = QTableWidget(0, len(COLONNE))
        self.tabella.setHorizontalHeaderLabels(COLONNE)
        self.tabella.verticalHeader().setVisible(False)
        self.tabella.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tabella.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tabella.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tabella.setMinimumHeight(200)
        h = self.tabella.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for i in range(1, len(COLONNE)):
            h.setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
        self.tabella.itemSelectionChanged.connect(self._mostra_scheda)
        self.tabella.cellDoubleClicked.connect(lambda *_: self._analizza())
        r.addWidget(self.tabella)
        lay.addWidget(f)

        self.scheda, s = _riquadro()
        self.titolo_scheda = _etichetta("", "titoloRiquadro")
        self.testo_scheda = QLabel("")
        self.testo_scheda.setTextFormat(Qt.TextFormat.RichText)
        self.testo_scheda.setWordWrap(True)
        self.testo_scheda.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        s.addWidget(self.titolo_scheda)
        s.addWidget(self.testo_scheda)
        riga = QHBoxLayout()
        self.pulsante_analizza = QPushButton("Analizza")
        self.pulsante_analizza.setObjectName("principale")
        self.pulsante_analizza.setToolTip("Apre lo strumento in Analisi; se non è ancora salvato, sceglie la borsa e "
                                          "ne scarica i prezzi.")
        self.pulsante_analizza.clicked.connect(self._analizza)
        riga.addWidget(self.pulsante_analizza)
        self.pulsante_preferito = QPushButton("☆ Aggiungi ai preferiti")
        self.pulsante_preferito.clicked.connect(self._cambia_preferito)
        riga.addWidget(self.pulsante_preferito)
        riga.addStretch(1)
        s.addLayout(riga)
        self.scheda.setVisible(False)
        lay.addWidget(self.scheda)

    # ------------------------------------------------------------- filtri
    def _tipo(self, chiave: str) -> None:
        self.tipo = chiave
        self.preferenze.scrivi("mercati/cerca_tipo", chiave)
        if self.campo.text().strip():
            self.cerca()

    def _area(self, chiave: str) -> None:
        self.area = chiave
        self.preferenze.scrivi("mercati/cerca_area", chiave)
        if self.campo.text().strip():
            self.cerca()

    # ------------------------------------------------------------- ricerca
    def cerca(self) -> Lavoro | None:
        testo = self.campo.text().strip()
        if len(testo) < 2:
            self.messaggio.setText("Scrivi almeno due lettere del nome, oppure un codice ISIN.")
            return None
        if self._lavoro is not None:
            return self._lavoro
        self.messaggio.setText("Cerco nei registri ufficiali…")
        self.pulsante_cerca.setEnabled(False)
        self._lavoro = Lavoro(self._cerca, testo, self.tipo, self.area, parent=self)
        self._lavoro.finito.connect(self._trovati)
        self._lavoro.errore.connect(self._errore)
        self._lavoro.finished.connect(self._finito)
        self._lavoro.start()
        return self._lavoro

    def _finito(self) -> None:
        self._lavoro = None
        self.pulsante_cerca.setEnabled(True)

    def _errore(self, messaggio: str) -> None:
        self.mostra_risultati({"voci": [], "note": []})
        self.messaggio.setText(f"<b>{escape(messaggio)}</b>")

    def _trovati(self, esito: dict) -> None:
        self.mostra_risultati(esito)

    def mostra_risultati(self, esito: dict) -> None:
        self.voci = list(esito.get("voci") or [])
        self.tabella.setRowCount(len(self.voci))
        for i, v in enumerate(self.voci):
            sedi = ", ".join(v.sedi[:5]) + (f" e altre {len(v.sedi) - 5}" if len(v.sedi) > 5 else "")
            for j, testo in enumerate((v.nome, v.tipo, v.codice, v.valuta, sedi)):
                it = QTableWidgetItem(testo)
                if j == 0:
                    it.setToolTip(v.nome)
                self.tabella.setItem(i, j, it)
        note = [escape(n) for n in esito.get("note") or []]
        if self.voci:
            testa = (f"{len(self.voci)} risultati. Scegline uno per vedere la scheda; doppio clic o «Analizza» "
                     "per aprirlo.")
        else:
            testa = "Nessun risultato: prova con meno parole o con il codice ISIN." if self.campo.text().strip() else ""
        self.messaggio.setText("<br>".join([testa, *note]))
        self.scheda.setVisible(False)
        if self.voci:
            self.tabella.selectRow(0)

    # --------------------------------------------------------------- scheda
    def voce_scelta(self) -> catalogo.Voce | None:
        righe = self.tabella.selectionModel().selectedRows() if self.tabella.selectionModel() else []
        return self.voci[righe[0].row()] if righe and righe[0].row() < len(self.voci) else None

    def _mostra_scheda(self) -> None:
        v = self.voce_scelta()
        if v is None:
            self.scheda.setVisible(False)
            return
        self.titolo_scheda.setText(v.nome)
        righe = [f"<b>{escape(v.tipo)}</b> · {escape(v.dettaglio)}"]
        if v.isin:
            righe.append(f"ISIN: <b>{escape(v.isin)}</b>")
        if v.simbolo:
            righe.append(f"Simbolo: <b>{escape(v.simbolo)}</b>")
        if v.valuta:
            righe.append(f"Valuta: {escape(v.valuta)}")
        if v.sedi:
            righe.append(f"Si negozia su: {escape(', '.join(v.sedi))}")
        if v.inizio:
            righe.append(f"Negoziato dal: {v.inizio[8:10]}/{v.inizio[5:7]}/{v.inizio[:4]}")
        if v.lei:
            righe.append(f"Codice dell'emittente (LEI): {escape(v.lei)}")
        fonte = ("Registro FIRDS dell'ESMA" if v.origine == "ESMA" else "Elenco delle società della SEC")
        righe.append(f"<span style='opacity:0.7'>Fonte: {fonte}</span>")
        salvato = self.gia_salvato(v)
        self.pulsante_analizza.setText("Apri in Analisi" if salvato else "Analizza (scarica i prezzi)")
        self._aggiorna_pulsante_preferito(v)
        self.testo_scheda.setText("<br>".join(righe))
        self.scheda.setVisible(True)

    def gia_salvato(self, v: catalogo.Voce) -> str | None:
        """Il ticker se lo strumento è già tra quelli salvati."""
        if v.simbolo and db.strumento(v.simbolo):
            return v.simbolo
        return None

    def _aggiorna_pulsante_preferito(self, v: catalogo.Voce) -> None:
        si = mercato.e_preferito(v.codice) or bool(v.simbolo and mercato.e_preferito(v.simbolo))
        self.pulsante_preferito.setText("★ Nei preferiti (togli)" if si else "☆ Aggiungi ai preferiti")

    def _cambia_preferito(self) -> None:
        v = self.voce_scelta()
        if v is None:
            return
        ora = mercato.cambia_preferito(v.codice, v.nome, v.tipo, v.simbolo or None)
        self._aggiorna_pulsante_preferito(v)
        self.preferitiCambiati.emit(v.codice if ora else "")

    def _analizza(self) -> None:
        v = self.voce_scelta()
        if v is not None:
            self.analizza.emit(self.gia_salvato(v) or v.codice)

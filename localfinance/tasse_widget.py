"""Impostazioni → Tasse e commissioni: regole con data di inizio validità, modificabili nel tempo."""

from __future__ import annotations

from datetime import date

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDoubleSpinBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from finanza import fiscale

from .sezioni import _etichetta, _riquadro

# colonna: (intestazione, campo, scala per mostrarlo, decimali)
COLONNE = (
    ("Valida dal", "dal", None, 0),
    ("Tassa sui guadagni %", "plusvalenze", 100, 2),
    ("Titoli di Stato %", "titoli_stato", 100, 2),
    ("Bollo % l'anno", "bollo_annuo", 100, 3),
    ("Commissione € per ordine", "commissione_fissa", 1, 2),
    ("Commissione % dell'ordine", "commissione_percentuale", 100, 3),
    ("Commissione minima €", "commissione_minima", 1, 2),
)


def _testo_numero(v: float, decimali: int) -> str:
    return f"{v:.{decimali}f}".replace(".", ",")


def _leggi_numero(testo: str) -> float:
    t = (testo or "").strip().replace("%", "").replace("€", "").replace(" ", "")
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    return float(t)


def _leggi_data(testo: str) -> date:
    t = (testo or "").strip()
    for sep in ("/", "-", "."):
        parti = t.split(sep)
        if len(parti) == 3:
            if len(parti[0]) == 4:
                return date(int(parti[0]), int(parti[1]), int(parti[2]))
            return date(int(parti[2]), int(parti[1]), int(parti[0]))
    raise ValueError(t)


class RiquadroTasse(QWidget):
    regoleCambiate = Signal()

    def __init__(self, preferenze):
        super().__init__()
        self.preferenze = preferenze
        f, lay = _riquadro()
        esterno = QVBoxLayout(self)
        esterno.setContentsMargins(0, 0, 0, 0)
        esterno.addWidget(f)
        lay.addWidget(_etichetta("Tasse e commissioni", "titoloRiquadro"))
        lay.addWidget(_etichetta(
            "Servono a calcolare il rendimento netto in Analisi e il guadagno netto nel Portafoglio. Ogni riga vale "
            "dalla sua data fino alla riga successiva: se un'aliquota o una commissione cambia, aggiungi una riga "
            "nuova e i periodi passati restano calcolati con i valori di allora. I valori iniziali sono quelli "
            "italiani (26% sui guadagni, 12,5% sui titoli di Stato, bollo 0,20% l'anno) e la commissione di "
            "Trade Republic (1 € per ordine). È una stima: non considera la compensazione delle minusvalenze.",
            "testoSecondario"))
        self.tabella = QTableWidget(0, len(COLONNE))
        self.tabella.setHorizontalHeaderLabels([c[0] for c in COLONNE])
        self.tabella.verticalHeader().setVisible(False)
        self.tabella.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tabella.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tabella.setMinimumHeight(130)
        lay.addWidget(self.tabella)
        riga = QHBoxLayout()
        self.aggiungi = QPushButton("Aggiungi una regola da oggi")
        self.aggiungi.clicked.connect(self.aggiungi_regola)
        self.elimina = QPushButton("Elimina la regola scelta")
        self.elimina.clicked.connect(self.elimina_regola)
        self.predefinite = QPushButton("Valori predefiniti")
        self.predefinite.clicked.connect(self.ripristina)
        self.salva = QPushButton("Salva")
        self.salva.setObjectName("principale")
        self.salva.clicked.connect(self.salva_regole)
        for b in (self.aggiungi, self.elimina, self.predefinite):
            riga.addWidget(b)
        riga.addStretch(1)
        riga.addWidget(self.salva)
        lay.addLayout(riga)
        riga2 = QHBoxLayout()
        riga2.addWidget(QLabel("Somma ipotetica per il rendimento netto in Analisi:"))
        self.capitale = QDoubleSpinBox()
        self.capitale.setRange(10, 10_000_000)
        self.capitale.setDecimals(0)
        self.capitale.setSingleStep(500)
        self.capitale.setSuffix(" €")
        self.capitale.setValue(self.preferenze.capitale_ipotetico)
        self.capitale.valueChanged.connect(self._capitale)
        riga2.addWidget(self.capitale)
        riga2.addStretch(1)
        lay.addLayout(riga2)
        self.messaggio = _etichetta("", "testoSecondario")
        lay.addWidget(self.messaggio)
        self.mostra(self.preferenze.regole_fiscali)

    # --------------------------------------------------------------- tabella
    def mostra(self, regole: list[fiscale.Regola]) -> None:
        self.tabella.setRowCount(len(regole))
        for i, r in enumerate(regole):
            for j, (_, campo, scala, dec) in enumerate(COLONNE):
                v = getattr(r, campo)
                testo = v.strftime("%d/%m/%Y") if campo == "dal" else _testo_numero(v * scala, dec)
                self.tabella.setItem(i, j, QTableWidgetItem(testo))

    def leggi(self) -> list[fiscale.Regola]:
        regole = []
        for i in range(self.tabella.rowCount()):
            valori = {}
            for j, (titolo, campo, scala, _) in enumerate(COLONNE):
                it = self.tabella.item(i, j)
                testo = it.text() if it else ""
                try:
                    valori[campo] = _leggi_data(testo) if campo == "dal" else _leggi_numero(testo) / scala
                except (ValueError, TypeError):
                    raise fiscale.ErroreRegole(f"Riga {i + 1}: «{testo}» non è un valore valido per «{titolo}».") \
                        from None
            regole.append(fiscale.Regola(**valori))
        return fiscale.controlla(regole)

    # --------------------------------------------------------------- azioni
    def aggiungi_regola(self) -> None:
        try:
            regole = self.leggi()
        except fiscale.ErroreRegole as e:
            self.messaggio.setText(str(e))
            return
        oggi = date.today()
        if any(r.dal == oggi for r in regole):
            self.messaggio.setText("C'è già una regola che inizia oggi: modifica quella.")
            return
        base = fiscale.regola_al(regole, oggi)
        nuova = fiscale.Regola(**{**base.__dict__, "dal": oggi})
        self.mostra(sorted([*regole, nuova], key=lambda r: r.dal))
        self.messaggio.setText("Nuova regola aggiunta con i valori attuali: modificali e premi «Salva».")

    def elimina_regola(self) -> None:
        righe = sorted({i.row() for i in self.tabella.selectedIndexes()}, reverse=True)
        if not righe:
            self.messaggio.setText("Scegli prima la riga da eliminare.")
            return
        if self.tabella.rowCount() - len(righe) < 1:
            self.messaggio.setText("Serve almeno una regola.")
            return
        for r in righe:
            self.tabella.removeRow(r)
        self.messaggio.setText("Regola tolta: premi «Salva» per confermare.")

    def ripristina(self) -> None:
        self.mostra(list(fiscale.PREDEFINITE))
        self.messaggio.setText("Valori predefiniti: premi «Salva» per confermare.")

    def salva_regole(self) -> bool:
        try:
            regole = self.leggi()
        except fiscale.ErroreRegole as e:
            self.messaggio.setText(str(e))
            return False
        self.preferenze.regole_fiscali = regole
        self.preferenze.salva()
        self.mostra(regole)
        self.messaggio.setText(f"Salvate {len(regole)} regole.")
        self.regoleCambiate.emit()
        return True

    def _capitale(self, v: float) -> None:
        self.preferenze.capitale_ipotetico = v
        self.preferenze.salva()
        self.regoleCambiate.emit()

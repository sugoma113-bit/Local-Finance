"""Dialogo «Importa estratto»: anteprima modificabile prima di salvare (tappa 9)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from finanza import bilancio as bil
from finanza import importa_estratti as ie
from finanza.estratti import Lettura

from .sezioni import _etichetta
from .temi import TEMI, Tema
from .widget_comuni import euro

FILTRI = (("tutte", "Tutte le righe"), ("controllare", "Da controllare"), ("trasferimenti", "Trasferimenti"),
          ("saltate", "Saltate"))
COLONNE = ("", "Data", "Descrizione", "Importo", "Categoria", "Stato")


def _testo_stato(p: ie.Proposta) -> str:
    if p.stato == "nuova":
        return "Da controllare" if p.categoria is None else "Nuova"
    return ie.STATI[p.stato]


class DialogoImportaEstratto(QDialog):
    def __init__(self, lettura: Lettura, parent=None, tema: Tema | None = None):
        super().__init__(parent)
        self.setWindowTitle("Importa estratto conto")
        self.resize(980, 640)
        self.lettura = lettura
        self.tema = tema or TEMI["B"]
        self.proposte: list[ie.Proposta] = []
        self.esito: ie.Esito | None = None
        self.categorie = bil.categorie()

        lay = QVBoxLayout(self)
        periodo = f"dal {lettura.dal:%d/%m/%Y} al {lettura.al:%d/%m/%Y}" if lettura.dal else ""
        lay.addWidget(_etichetta(f"{lettura.nome_banca} · {lettura.formato} · {lettura.file}", "titoloRiquadro"))
        lay.addWidget(_etichetta(f"{len(lettura.righe)} movimenti {periodo}: entrate {euro(lettura.entrate / 100)}, "
                                 f"uscite {euro(lettura.uscite / 100)}"
                                 + (f" · {lettura.scartate} righe saltate (in sospeso, altre valute o promemoria)"
                                    if lettura.scartate else ""), "testoSecondario"))
        self.controllo = _etichetta("")
        if lettura.controllo:
            self.controllo.setText(f"<span style='color:{self.tema.verde}'>✓</span> {lettura.controllo}")
        else:
            self.controllo.setVisible(False)
        lay.addWidget(self.controllo)
        for a in lettura.avvisi:
            lay.addWidget(_etichetta(f"<span style='color:{self.tema.giallo}'>●</span> {a}", "testoSecondario"))

        riga = QHBoxLayout()
        riga.addWidget(QLabel("Importa nel conto"))
        self.conto = QComboBox()
        for r in bil.conti().to_dict("records"):
            self.conto.addItem(r["nome"], r["uuid"])
        suggerito = ie.conto_suggerito(lettura)
        if suggerito:
            self.conto.setCurrentIndex(max(0, self.conto.findData(suggerito)))
        self.conto.currentIndexChanged.connect(self.prepara)
        riga.addWidget(self.conto)
        riga.addSpacing(16)
        riga.addWidget(QLabel("Mostra"))
        self.filtro = QComboBox()
        for k, t in FILTRI:
            self.filtro.addItem(t, k)
        self.filtro.currentIndexChanged.connect(self.mostra)
        riga.addWidget(self.filtro)
        riga.addStretch(1)
        lay.addLayout(riga)
        self.suggerimento = _etichetta("", "testoSecondario")
        lay.addWidget(self.suggerimento)
        self.riassunto = _etichetta("")
        lay.addWidget(self.riassunto)

        self.tabella = QTableWidget(0, len(COLONNE))
        self.tabella.setHorizontalHeaderLabels(COLONNE)
        self.tabella.verticalHeader().setVisible(False)
        self.tabella.verticalHeader().setDefaultSectionSize(36)
        self.tabella.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tabella.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.tabella.setShowGrid(False)
        intest = self.tabella.horizontalHeader()
        for i in range(len(COLONNE)):
            intest.setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
        intest.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        intest.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.tabella.setColumnWidth(0, 40)
        lay.addWidget(self.tabella, 1)
        lay.addWidget(_etichetta("Le categorie che cambi qui vengono ricordate per le prossime importazioni. "
                                 "Le righe «Forse già presenti» sono escluse: spuntale se sono davvero operazioni "
                                 "diverse.", "testoSecondario"))
        self.pulsanti = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.pulsanti.button(QDialogButtonBox.StandardButton.Cancel).setText("Annulla")
        self.pulsanti.accepted.connect(self.conferma)
        self.pulsanti.rejected.connect(self.reject)
        lay.addWidget(self.pulsanti)
        self.prepara()

    # ------------------------------------------------------------------ dati
    def prepara(self) -> None:
        conto = self.conto.currentData()
        self.proposte = ie.prepara(self.lettura, conto) if conto else []
        suggerito = ie.conto_suggerito(self.lettura)
        if conto is None:
            self.suggerimento.setText("Crea prima un conto nella scheda «Conti».")
        elif suggerito is None:
            self.suggerimento.setText(f"Non ho trovato un conto «{self.lettura.nome_banca}»: controlla di aver "
                                      "scelto quello giusto.")
        elif suggerito != conto:
            self.suggerimento.setText(f"Attenzione: l'estratto sembra di {self.lettura.nome_banca}.")
        else:
            self.suggerimento.setText("")
        self.suggerimento.setVisible(bool(self.suggerimento.text()))
        self.mostra()

    def _visibile(self, p: ie.Proposta) -> bool:
        f = self.filtro.currentData()
        if f == "controllare":
            return p.stato == "nuova" and p.categoria is None
        if f == "trasferimenti":
            return p.stato == "trasferimento" or p.motivo == "giroconto"
        if f == "saltate":
            return not p.includi
        return True

    def mostra(self) -> None:
        t = self.tabella
        t.setRowCount(0)
        righe = [p for p in self.proposte if self._visibile(p)]
        t.setRowCount(len(righe))
        for i, p in enumerate(righe):
            r = p.riga
            casella = QCheckBox()
            casella.setChecked(p.includi)
            casella.setEnabled(p.stato != "doppione")
            casella.toggled.connect(lambda v, x=p: self._includi(x, v))
            contenitore = QWidget()
            h = QHBoxLayout(contenitore)
            h.setContentsMargins(6, 0, 0, 0)
            h.addWidget(casella)
            t.setCellWidget(i, 0, contenitore)
            t.setItem(i, 1, QTableWidgetItem(f"{r.giorno:%d/%m/%Y}"))
            descr = QTableWidgetItem(r.nome[:70])
            descr.setToolTip(f"{r.descrizione}\n{r.tipo}".strip())
            t.setItem(i, 2, descr)
            importo = QTableWidgetItem(euro(r.importo / 100))
            importo.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            importo.setForeground(QColor(self.tema.verde if r.importo > 0 else self.tema.testo))
            t.setItem(i, 3, importo)
            if p.stato == "trasferimento":
                t.setItem(i, 4, QTableWidgetItem("—"))
            else:
                combo = QComboBox()
                combo.addItem("— da controllare —", None)
                for c in self.categorie.to_dict("records"):
                    combo.addItem(c["nome"], c["uuid"])
                combo.setCurrentIndex(max(0, combo.findData(p.categoria)))
                combo.setEnabled(p.stato != "doppione")
                combo.currentIndexChanged.connect(lambda _=0, x=p, cb=combo: self._categoria(x, cb.currentData()))
                t.setCellWidget(i, 4, combo)
            stato = QTableWidgetItem(_testo_stato(p))
            stato.setToolTip(p.spiegazione or (f"Categoria trovata con: {p.motivo}" if p.motivo else ""))
            if p.stato == "nuova" and p.categoria is None:
                stato.setForeground(QColor(self.tema.giallo))
            elif not p.includi:
                stato.setForeground(QColor(self.tema.testo_secondario))
            t.setItem(i, 5, stato)
        self._aggiorna_riassunto()

    def _includi(self, p: ie.Proposta, valore: bool) -> None:
        p.includi = valore
        self._aggiorna_riassunto()

    def _categoria(self, p: ie.Proposta, codice) -> None:
        p.categoria, p.categoria_scelta = codice, True
        self._aggiorna_riassunto()

    def _aggiorna_riassunto(self) -> None:
        ps = self.proposte
        inclusi = sum(p.includi for p in ps)
        doppioni = sum(p.stato == "doppione" for p in ps)
        forse = sum(p.stato == "forse" for p in ps)
        trasf = sum(p.includi and p.stato == "trasferimento" for p in ps)
        controllare = sum(p.includi and p.stato in ("nuova", "eliminata") and p.categoria is None and not p.collega_a
                          and not p.crea_in for p in ps)
        eliminate = sum(p.stato == "eliminata" and not p.includi for p in ps)
        parti = [f"<b>{inclusi}</b> da importare"]
        if trasf:
            parti.append(f"{trasf} trasferimenti tra i tuoi conti")
        if controllare:
            parti.append(f"<span style='color:{self.tema.giallo}'>{controllare} da controllare</span>")
        if doppioni:
            parti.append(f"{doppioni} già importate")
        if forse:
            parti.append(f"{forse} forse già presenti")
        if eliminate:
            parti.append(f"{eliminate} eliminate da te (spuntale per rimetterle)")
        self.riassunto.setText(" · ".join(parti))
        ok = self.pulsanti.button(QDialogButtonBox.StandardButton.Ok)
        ok.setText(f"Importa {inclusi} movimenti" if inclusi != 1 else "Importa 1 movimento")
        ok.setEnabled(inclusi > 0 and self.conto.currentData() is not None)

    def conferma(self) -> None:
        self.esito = ie.importa(self.lettura, self.conto.currentData(), self.proposte)
        self.accept()


__all__ = ["DialogoImportaEstratto"]

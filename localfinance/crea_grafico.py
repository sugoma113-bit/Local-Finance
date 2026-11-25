"""«Crea grafico»: l'utente sceglie le serie da incrociare, il tipo di grafico, il periodo, il
raggruppamento e la scala; l'anteprima si aggiorna subito. Il grafico si salva come vista con un nome
e si esporta come immagine o come dati CSV."""

from __future__ import annotations

from datetime import date

from PySide6.QtCore import QDate, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDateEdit,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from finanza import db
from finanza import grafici as calcoli

from .grafici_widget import GraficoSemplice
from .sezioni import _etichetta
from .temi import TEMI, Tema

MAX_SERIE = 6


class DialogoCreaGrafico(QDialog):
    vistaSalvata = Signal(str)

    def __init__(self, dialoghi, parent=None, configurazione: dict | None = None, nome: str = "",
                 codice: str | None = None, tema: Tema | None = None):
        super().__init__(parent)
        self.dialoghi = dialoghi
        self.codice = codice
        self.nome = nome
        self.setWindowTitle("Crea grafico" if not nome else f"Grafico «{nome}»")
        self.resize(1180, 720)
        self._tema = tema or TEMI["B"]
        self._vista: dict = {}
        self._carico = True

        lay = QVBoxLayout(self)
        divisore = QSplitter(Qt.Orientation.Horizontal)
        lay.addWidget(divisore, 1)

        # ---------------------------------------------------------- scelte
        sinistra = QWidget()
        s = QVBoxLayout(sinistra)
        s.setContentsMargins(0, 0, 8, 0)
        s.addWidget(_etichetta("1. Cosa mostrare", "sottotitolo"))
        self.filtro = QLineEdit()
        self.filtro.setPlaceholderText("Filtra: nome, simbolo, tasso, cambio…")
        self.filtro.textChanged.connect(self._filtra)
        s.addWidget(self.filtro)
        self.catalogo = QListWidget()
        self.catalogo.itemChanged.connect(self._spuntata)
        s.addWidget(self.catalogo, 2)
        s.addWidget(_etichetta(f"Serie scelte (al massimo {MAX_SERIE}) e asse", "sottotitolo"))
        self.scelte = QListWidget()
        self.scelte.setMinimumHeight(110)
        s.addWidget(self.scelte, 1)

        s.addWidget(_etichetta("2. Come", "sottotitolo"))
        griglia = QGridLayout()
        self.tipo = QComboBox()
        for k, v in calcoli.TIPI_PERSONALIZZATI.items():
            self.tipo.addItem(v, k)
        self.raggruppamento = QComboBox()
        for k, v in calcoli.RAGGRUPPAMENTI.items():
            self.raggruppamento.addItem(v, k)
        self.scala = QComboBox()
        for k, v in calcoli.SCALE.items():
            self.scala.addItem(v, k)
        self.periodo = QComboBox()
        for p in calcoli.PERIODI_RAPIDI:
            self.periodo.addItem(p.etichetta if p.chiave != "MAX" else "Tutta la storia", p.chiave)
        self.periodo.addItem("Dal… al…", "libero")
        self.dal = QDateEdit()
        self.al = QDateEdit()
        for campo in (self.dal, self.al):
            campo.setCalendarPopup(True)
            campo.setDisplayFormat("dd/MM/yyyy")
            campo.setDate(QDate.currentDate())
        self.dal.setDate(QDate.currentDate().addYears(-1))
        for i, (testo, w) in enumerate((("Tipo", self.tipo), ("Periodo", self.periodo),
                                         ("Raggruppa per", self.raggruppamento), ("Scala", self.scala))):
            griglia.addWidget(QLabel(testo), i, 0)
            griglia.addWidget(w, i, 1)
        riga_date = QHBoxLayout()
        riga_date.addWidget(QLabel("dal"))
        riga_date.addWidget(self.dal)
        riga_date.addWidget(QLabel("al"))
        riga_date.addWidget(self.al)
        griglia.addLayout(riga_date, 4, 1)
        s.addLayout(griglia)
        divisore.addWidget(sinistra)

        # -------------------------------------------------------- anteprima
        destra = QWidget()
        d = QVBoxLayout(destra)
        d.setContentsMargins(8, 0, 0, 0)
        self.grafico = GraficoSemplice()
        self.grafico_dispersione = GraficoSemplice(date_in_basso=False)
        self.grafico_dispersione.hide()
        d.addWidget(self.grafico, 1)
        d.addWidget(self.grafico_dispersione, 1)
        self.nota = _etichetta("", "testoSecondario")
        d.addWidget(self.nota)
        divisore.addWidget(destra)
        divisore.setSizes([400, 780])

        pulsanti = QHBoxLayout()
        self.pulsante_salva = QPushButton("Salva grafico…")
        self.pulsante_salva.setObjectName("principale")
        self.pulsante_salva.clicked.connect(self.salva)
        self.pulsante_png = QPushButton("Esporta immagine…")
        self.pulsante_png.clicked.connect(self.esporta_immagine)
        self.pulsante_csv = QPushButton("Esporta dati (CSV)…")
        self.pulsante_csv.clicked.connect(self.esporta_dati)
        self.pulsante_ia = QPushButton("Analizza con l'IA")
        self.pulsante_ia.setEnabled(False)
        self.pulsante_ia.setToolTip("Arriva con la tappa 12: il modello scelto leggerà questo grafico.")
        chiudi = QPushButton("Chiudi")
        chiudi.clicked.connect(self.accept)
        for b in (self.pulsante_salva, self.pulsante_png, self.pulsante_csv, self.pulsante_ia):
            pulsanti.addWidget(b)
        pulsanti.addStretch(1)
        pulsanti.addWidget(chiudi)
        lay.addLayout(pulsanti)

        self._riempi_catalogo()
        for w in (self.tipo, self.raggruppamento, self.scala, self.periodo):
            w.currentIndexChanged.connect(self.aggiorna)
        self.dal.dateChanged.connect(self.aggiorna)
        self.al.dateChanged.connect(self.aggiorna)
        self.grafico.applica_tema(self._tema)
        self.grafico_dispersione.applica_tema(self._tema)
        self._carico = False
        if configurazione:
            self.imposta_configurazione(configurazione)
        else:
            self.aggiorna()

    # ------------------------------------------------------------ catalogo
    def _riempi_catalogo(self) -> None:
        self.catalogo.blockSignals(True)
        self.catalogo.clear()
        gruppo = None
        for voce in calcoli.catalogo():
            if voce["gruppo"] != gruppo:
                gruppo = voce["gruppo"]
                intestazione = QListWidgetItem(gruppo.upper())
                intestazione.setFlags(Qt.ItemFlag.NoItemFlags)
                self.catalogo.addItem(intestazione)
            it = QListWidgetItem(voce["nome"])
            it.setData(Qt.ItemDataRole.UserRole, voce["codice"])
            it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Unchecked)
            self.catalogo.addItem(it)
        self.catalogo.blockSignals(False)
        if self.catalogo.count() == 0:
            self.nota.setText("Non ci sono ancora dati: aggiungi uno strumento nella sezione Dati o premi «Aggiorna dati».")

    def _filtra(self, testo: str) -> None:
        t = testo.strip().lower()
        for i in range(self.catalogo.count()):
            it = self.catalogo.item(i)
            if it.data(Qt.ItemDataRole.UserRole) is None:
                it.setHidden(bool(t))
            else:
                it.setHidden(bool(t) and t not in it.text().lower())

    def _voce_catalogo(self, codice: str) -> QListWidgetItem | None:
        for i in range(self.catalogo.count()):
            it = self.catalogo.item(i)
            if it.data(Qt.ItemDataRole.UserRole) == codice:
                return it
        return None

    def _spuntata(self, it: QListWidgetItem) -> None:
        codice = it.data(Qt.ItemDataRole.UserRole)
        if codice is None:
            return
        presenti = self.codici_scelti()
        if it.checkState() == Qt.CheckState.Checked and codice not in presenti:
            if len(presenti) >= MAX_SERIE:
                self.catalogo.blockSignals(True)
                it.setCheckState(Qt.CheckState.Unchecked)
                self.catalogo.blockSignals(False)
                self.nota.setText(f"Al massimo {MAX_SERIE} serie per grafico, così resta leggibile.")
                return
            self._aggiungi_scelta(codice, it.text(), "sinistra")
        elif it.checkState() == Qt.CheckState.Unchecked and codice in presenti:
            self.scelte.takeItem(presenti.index(codice))
        self.aggiorna()

    def _aggiungi_scelta(self, codice: str, nome: str, asse: str) -> None:
        it = QListWidgetItem()
        it.setData(Qt.ItemDataRole.UserRole, codice)
        riga = QWidget()
        r = QHBoxLayout(riga)
        r.setContentsMargins(6, 2, 6, 2)
        etichetta = QLabel(nome)
        etichetta.setMinimumWidth(10)
        combo = QComboBox()
        combo.addItem("asse sinistro", "sinistra")
        combo.addItem("asse destro", "destra")
        combo.setCurrentIndex(1 if asse == "destra" else 0)
        combo.setMinimumWidth(130)
        combo.currentIndexChanged.connect(self.aggiorna)
        r.addWidget(etichetta, 1)
        r.addWidget(combo)
        suggerita = riga.sizeHint()
        suggerita.setHeight(max(suggerita.height(), 40))
        it.setSizeHint(suggerita)
        self.scelte.addItem(it)
        self.scelte.setItemWidget(it, riga)
        it.setData(Qt.ItemDataRole.UserRole + 1, combo)

    def codici_scelti(self) -> list[str]:
        return [self.scelte.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.scelte.count())]

    def scegli(self, codice: str, asse: str = "sinistra") -> bool:
        """Spunta una serie (anche dai test o da una vista salvata)."""
        it = self._voce_catalogo(codice)
        if it is None:
            return False
        it.setCheckState(Qt.CheckState.Checked)
        if asse == "destra":
            i = self.codici_scelti().index(codice)
            self.scelte.item(i).data(Qt.ItemDataRole.UserRole + 1).setCurrentIndex(1)
        return True

    # ------------------------------------------------------- configurazione
    def configurazione(self) -> dict:
        serie = []
        for i in range(self.scelte.count()):
            it = self.scelte.item(i)
            combo = it.data(Qt.ItemDataRole.UserRole + 1)
            serie.append({"codice": it.data(Qt.ItemDataRole.UserRole), "asse": combo.currentData()})
        if self.periodo.currentData() == "libero":
            periodo = {"dal": self.dal.date().toPython().isoformat(), "al": self.al.date().toPython().isoformat()}
        else:
            periodo = {"rapido": self.periodo.currentData()}
        return {"serie": serie, "tipo": self.tipo.currentData(), "periodo": periodo,
                "raggruppamento": self.raggruppamento.currentData(), "scala": self.scala.currentData()}

    def imposta_configurazione(self, conf: dict) -> None:
        self._carico = True
        try:
            for combo, valore in ((self.tipo, conf.get("tipo")), (self.raggruppamento, conf.get("raggruppamento")),
                                  (self.scala, conf.get("scala"))):
                i = combo.findData(valore)
                if i >= 0:
                    combo.setCurrentIndex(i)
            p = conf.get("periodo") or {}
            if p.get("dal") or p.get("al"):
                self.periodo.setCurrentIndex(self.periodo.findData("libero"))
                if p.get("dal"):
                    self.dal.setDate(QDate.fromString(p["dal"], "yyyy-MM-dd"))
                if p.get("al"):
                    self.al.setDate(QDate.fromString(p["al"], "yyyy-MM-dd"))
            elif p.get("rapido"):
                self.periodo.setCurrentIndex(max(0, self.periodo.findData(p["rapido"])))
            mancanti = []
            for v in conf.get("serie") or []:
                if not self.scegli(v["codice"], v.get("asse") or "sinistra"):
                    mancanti.append(v["codice"].split(":", 1)[-1])
        finally:
            self._carico = False
        self.aggiorna()
        if mancanti:
            self.nota.setText("Non trovo più i dati di: " + ", ".join(mancanti) + ". Il resto del grafico è qui sotto.")

    # --------------------------------------------------------------- disegno
    def aggiorna(self, *_) -> None:
        if self._carico:
            return
        libero = self.periodo.currentData() == "libero"
        self.dal.setEnabled(libero)
        self.al.setEnabled(libero)
        conf = self.configurazione()
        vista = calcoli.costruisci_vista(conf)
        self._vista = vista
        if vista.get("dispersione"):
            self.grafico.hide()
            self.grafico_dispersione.show()
            self.grafico_dispersione.dispersione(vista["dispersione"])
        else:
            self.grafico_dispersione.hide()
            self.grafico.show()
            log = conf["scala"] == "log" and "logaritmica" not in (vista.get("nota") or "")
            self.grafico.linee(vista.get("tracce", []), log=log, tipo=conf["tipo"])
        nota = vista.get("nota") or ""
        if vista.get("periodo"):
            a, b = vista["periodo"]
            nota = (f"Dal {a:%d/%m/%Y} al {b:%d/%m/%Y}. " + nota).strip()
        self.nota.setText(nota)
        ha_dati = bool(vista.get("tracce") or vista.get("dispersione"))
        for b in (self.pulsante_salva, self.pulsante_png, self.pulsante_csv):
            b.setEnabled(ha_dati)

    # ------------------------------------------------------- salva/esporta
    def salva(self) -> str | None:
        nome = self.dialoghi.chiedi_testo(self, "Salva grafico", "Nome del grafico:", self.nome)
        if not nome:
            return None
        self.codice = db.salva_vista(nome, self.configurazione(), self.codice)
        self.nome = nome
        self.setWindowTitle(f"Grafico «{nome}»")
        self.vistaSalvata.emit(self.codice)
        return self.codice

    def _nome_file(self, estensione: str) -> str:
        base = self.nome or "Grafico Local Finance"
        return f"{base} {date.today():%Y-%m-%d}.{estensione}"

    def esporta_immagine(self):
        dest = self.dialoghi.salva_con_nome(self, "Esporta immagine", self._nome_file("png"), "Immagine PNG (*.png)")
        if not dest:
            return None
        grafico = self.grafico_dispersione if self.grafico_dispersione.isVisible() else self.grafico
        grafico.grab().save(str(dest), "PNG")
        return dest

    def esporta_dati(self):
        dest = self.dialoghi.salva_con_nome(self, "Esporta dati", self._nome_file("csv"), "File CSV (*.csv)")
        if not dest:
            return None
        calcoli.tabella_vista(self._vista).to_csv(dest, sep=";", decimal=",", index=False, encoding="utf-8-sig")
        return dest

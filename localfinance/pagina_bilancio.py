"""Pagina Bilancio: conti, movimenti, abbonamenti, categorie e budget, riepilogo del mese con flussi."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pandas as pd
from PySide6.QtCore import QDate, QEvent, QObject, Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractSpinBox,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from finanza import bilancio as bil
from finanza import classifica
from finanza import importa_estratti as ie
from finanza import ricorrenti
from finanza.estratti import ErroreEstratto, leggi as leggi_estratto
from finanza.numeri import leggi_numero

from .dialogo_estratto import DialogoImportaEstratto
from .grafici_bilancio import BarreBudget, GraficoFlussi
from .grafici_widget import GraficoSemplice
from .pagina_dati import _tabella, adatta_altezza
from .sezioni import PaginaBase, _etichetta, _riquadro
from .temi import Tema, tema_iniziale
from .widget_comuni import (
    DueParti,
    CasellaImporto,
    SelettorePeriodo,
    Pila,
    colora,
    euro,
    pct,
    riquadro_numero,
    senza_scorrimento_laterale,
)

SCHEDE = (("riepilogo", "Riepilogo"), ("movimenti", "Movimenti"), ("conti", "Conti"),
          ("abbonamenti", "Abbonamenti"), ("categorie", "Categorie e budget"))
MESI = ("gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre", "ottobre",
        "novembre", "dicembre")
GIORNI = ("lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica")
COLORI = ("#60A5FA", "#22C55E", "#FBBF24", "#F472B6", "#C084FC", "#FB923C", "#2DD4BF", "#F87171", "#94A3B8", "#38BDF8")
NOMI_COLORI = {"#60A5FA": "Azzurro", "#22C55E": "Verde", "#FBBF24": "Giallo", "#F472B6": "Rosa", "#C084FC": "Viola",
               "#FB923C": "Arancione", "#2DD4BF": "Turchese", "#F87171": "Rosso", "#94A3B8": "Grigio",
               "#38BDF8": "Celeste"}
# esempi del primo abbonamento: compilano nome e frequenza (l'importo lo scrivi tu: i prezzi cambiano)
ESEMPI_ABBONAMENTI = (("Netflix", "mensile"), ("Spotify", "mensile"), ("Amazon Prime", "annuale"),
                      ("Disney+", "mensile"), ("YouTube Premium", "mensile"), ("Palestra", "mensile"),
                      ("Telefono", "mensile"), ("Internet di casa", "mensile"), ("iCloud o Google One", "mensile"),
                      ("Assicurazione auto", "annuale"))
PERIODI_MOVIMENTI = (("mese", "Mese scelto"), ("3mesi", "Ultimi 3 mesi"), ("anno", "Quest'anno"), ("tutto", "Tutto"))


def _soldi(valore: float = 0.0, minimo: float = 0.0) -> QDoubleSpinBox:
    c = CasellaImporto()
    c.setRange(minimo, 100_000_000)
    c.setDecimals(2)
    c.setGroupSeparatorShown(True)
    c.setSuffix(" €")
    c.setValue(valore)
    c.setMinimumWidth(130)
    return c


def _giorno_breve(giorno) -> str:
    """«21/01», con l'anno se la data non è di quest'anno («01/01/2020»)."""
    if giorno is None:
        return "—"
    return f"{giorno:%d/%m}" if giorno.year == date.today().year else f"{giorno:%d/%m/%Y}"


def _data(giorno: date | None = None) -> QDateEdit:
    d = giorno or date.today()
    c = QDateEdit(QDate(d.year, d.month, d.day))
    c.setCalendarPopup(True)
    c.setDisplayFormat("dd/MM/yyyy")
    c.setMinimumDate(QDate(1970, 1, 1))   # niente 1752 o 1900 per un errore di battitura
    return c


def _qdata(giorno) -> QDate:
    d = pd.Timestamp(giorno)
    return QDate(d.year, d.month, d.day)


def _scegli_colore(combo: QComboBox, colore: str | None) -> None:
    i = combo.findData(colore)
    if i < 0 and colore:
        combo.addItem("●  personalizzato", colore)
        i = combo.count() - 1
        combo.setItemData(i, QColor(colore), Qt.ItemDataRole.ForegroundRole)
    combo.setCurrentIndex(max(0, i))


def _combo_colori() -> QComboBox:
    c = QComboBox()
    for col in COLORI:
        c.addItem("●  " + NOMI_COLORI.get(col, col), col)
        c.setItemData(c.count() - 1, QColor(col), Qt.ItemDataRole.ForegroundRole)
    return c


def _pulsanti(dialogo: QDialog, ok: str = "Salva") -> QDialogButtonBox:
    p = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    p.button(QDialogButtonBox.StandardButton.Ok).setText(ok)
    p.button(QDialogButtonBox.StandardButton.Cancel).setText("Annulla")
    p.accepted.connect(dialogo.conferma)
    p.rejected.connect(dialogo.reject)
    return p


# ======================================================================== dialoghi

class DialogoMovimento(QDialog):
    """Uscita, entrata o trasferimento tra i propri conti."""

    def __init__(self, parent=None, esistente: dict | None = None, tipo: str = "uscita", conto: str | None = None):
        super().__init__(parent)
        self.esistente = esistente
        self.codice: str | None = None
        self.setWindowTitle("Modifica movimento" if esistente else "Nuovo movimento")
        self.setMinimumWidth(480)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.campo_tipo = QComboBox()
        for k, t in (("uscita", "Uscita (spesa)"), ("entrata", "Entrata"), ("trasferimento", "Trasferimento tra i tuoi conti")):
            self.campo_tipo.addItem(t, k)
        self._conti = bil.conti().to_dict("records")
        self.campo_conto = QComboBox()
        self.campo_destinazione = QComboBox()
        for r in self._conti:
            self.campo_conto.addItem(r["nome"], r["uuid"])
            self.campo_destinazione.addItem(r["nome"], r["uuid"])
        self.campo_data = _data()
        self.campo_importo = _soldi()
        self.campo_descrizione = QLineEdit()
        self.campo_descrizione.setPlaceholderText("es. Spesa al supermercato")
        self.campo_controparte = QLineEdit()
        self.campo_controparte.setPlaceholderText("Esercente o persona (facoltativo)")
        self.campo_categoria = QComboBox()
        self.campo_etichette = QLineEdit()
        self.campo_etichette.setPlaceholderText("es. vacanze, lavoro (separate da virgole)")
        self.campo_nota = QLineEdit()
        self.etichette_campi: dict[str, QLabel] = {}
        for nome, campo in (("Tipo", self.campo_tipo), ("Conto", self.campo_conto), ("Verso il conto", self.campo_destinazione),
                            ("Data", self.campo_data), ("Importo", self.campo_importo),
                            ("Descrizione", self.campo_descrizione), ("Esercente", self.campo_controparte),
                            ("Categoria", self.campo_categoria), ("Etichette", self.campo_etichette), ("Nota", self.campo_nota)):
            e = QLabel(nome)
            self.etichette_campi[nome] = e
            form.addRow(e, campo)
        lay.addLayout(form)
        self.errore = _etichetta("", "notaErrore")
        lay.addWidget(self.errore)
        lay.addWidget(_pulsanti(self))
        self.campo_tipo.currentIndexChanged.connect(self._tipo_cambiato)
        if esistente:
            self._riempi(esistente)
        else:
            self.campo_tipo.setCurrentIndex(self.campo_tipo.findData(tipo))
            if conto:
                self.campo_conto.setCurrentIndex(max(0, self.campo_conto.findData(conto)))
            if self.campo_destinazione.count() > 1 and self.campo_destinazione.currentData() == self.campo_conto.currentData():
                self.campo_destinazione.setCurrentIndex(1)
        self._tipo_cambiato()

    def _riempi(self, e: dict) -> None:
        tipo = "trasferimento" if e["tipo"] == "trasferimento" else ("entrata" if e["importo"] > 0 else "uscita")
        self.campo_tipo.setCurrentIndex(self.campo_tipo.findData(tipo))
        if tipo == "trasferimento":
            # si modifica sempre dalla parte che esce
            uscita, entrata = (e, e.get("altro")) if e["importo"] < 0 else (e.get("altro"), e)
            self.codice_trasferimento = uscita["uuid"] if uscita else e["uuid"]
            if uscita:
                self.campo_conto.setCurrentIndex(max(0, self.campo_conto.findData(uscita["conto"])))
            if entrata:
                self.campo_destinazione.setCurrentIndex(max(0, self.campo_destinazione.findData(entrata["conto"])))
        else:
            self.campo_conto.setCurrentIndex(max(0, self.campo_conto.findData(e["conto"])))
        self.campo_data.setDate(_qdata(e["data"]))
        self.campo_importo.setValue(abs(e["importo"]))
        self.campo_descrizione.setText(e.get("descrizione") or "")
        self.campo_controparte.setText(e.get("controparte") or "")
        self.campo_etichette.setText(e.get("etichette") or "")
        self.campo_nota.setText(e.get("nota") or "")
        self._categoria_iniziale = e.get("categoria")
        self.campo_tipo.setEnabled(False)  # cambiare tipo = eliminare e ricreare

    def _tipo_cambiato(self, *_):
        tipo = self.campo_tipo.currentData()
        trasf = tipo == "trasferimento"
        for nome in ("Verso il conto",):
            self.etichette_campi[nome].setVisible(trasf)
            self.campo_destinazione.setVisible(trasf)
        for nome, campo in (("Descrizione", self.campo_descrizione), ("Esercente", self.campo_controparte),
                            ("Categoria", self.campo_categoria), ("Etichette", self.campo_etichette)):
            self.etichette_campi[nome].setVisible(not trasf)
            campo.setVisible(not trasf)
        self.etichette_campi["Conto"].setText("Dal conto" if trasf else "Conto")
        attuale = self.campo_categoria.currentData() or getattr(self, "_categoria_iniziale", None)
        self.campo_categoria.clear()
        self.campo_categoria.addItem("— da decidere —", None)
        voluto = "entrata" if tipo == "entrata" else "uscita"
        for r in bil.categorie().to_dict("records"):
            if r["tipo"] in (voluto, "neutro"):
                self.campo_categoria.addItem("●  " + r["nome"], r["uuid"])
                self.campo_categoria.setItemData(self.campo_categoria.count() - 1, QColor(r["colore"] or "#94A3B8"),
                                                 Qt.ItemDataRole.ForegroundRole)
        self.campo_categoria.setCurrentIndex(max(0, self.campo_categoria.findData(attuale)))

    def conferma(self) -> None:
        tipo = self.campo_tipo.currentData()
        try:
            if not self._conti:
                raise bil.ErroreBilancio("Crea prima un conto.")
            if tipo == "trasferimento":
                self.codice = bil.salva_trasferimento(self.campo_conto.currentData(), self.campo_destinazione.currentData(),
                                                      self.campo_importo.value(), self.campo_data.date().toPython(),
                                                      self.campo_nota.text(),
                                                      codice=getattr(self, "codice_trasferimento", None))
            else:
                segno = 1 if tipo == "entrata" else -1
                self.codice = bil.salva_movimento({
                    "uuid": (self.esistente or {}).get("uuid"), "conto": self.campo_conto.currentData(),
                    "data": self.campo_data.date().toPython(), "importo": segno * self.campo_importo.value(),
                    "descrizione": self.campo_descrizione.text(), "controparte": self.campo_controparte.text(),
                    "categoria": self.campo_categoria.currentData(), "etichette": self.campo_etichette.text(),
                    "nota": self.campo_nota.text(), "abbonamento": (self.esistente or {}).get("abbonamento")})
        except bil.ErroreBilancio as e:
            self.errore.setText(str(e))
            return
        self.accept()


class DialogoConto(QDialog):
    def __init__(self, parent=None, esistente: dict | None = None):
        super().__init__(parent)
        self.esistente = esistente
        self.setWindowTitle("Modifica conto" if esistente else "Nuovo conto")
        self.setMinimumWidth(440)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.campo_nome = QLineEdit()
        self.campo_istituto = QLineEdit()
        self.campo_istituto.setPlaceholderText("Banca o servizio (facoltativo)")
        self.campo_tipo = QComboBox()
        for k, t in bil.TIPI_CONTO.items():
            self.campo_tipo.addItem(t, k)
        self.campo_saldo = _soldi(minimo=-100_000_000)
        self.campo_data = _data()
        self.campo_colore = _combo_colori()
        form.addRow("Nome", self.campo_nome)
        form.addRow("Istituto", self.campo_istituto)
        form.addRow("Tipo", self.campo_tipo)
        form.addRow("Saldo iniziale", self.campo_saldo)
        form.addRow("alla data", self.campo_data)
        form.addRow("Colore", self.campo_colore)
        lay.addLayout(form)
        lay.addWidget(_etichetta("Il saldo parte da qui: i movimenti di quel giorno e successivi lo cambiano; quelli più "
                                 "vecchi restano come storico.", "testoSecondario"))
        self.errore = _etichetta("", "notaErrore")
        lay.addWidget(self.errore)
        lay.addWidget(_pulsanti(self))
        if esistente:
            self.campo_nome.setText(esistente["nome"])
            self.campo_istituto.setText(esistente.get("istituto") or "")
            self.campo_tipo.setCurrentIndex(max(0, self.campo_tipo.findData(esistente["tipo"])))
            self.campo_saldo.setValue(esistente["saldo_iniziale_cent"] / 100)
            if esistente.get("data_saldo_iniziale"):
                self.campo_data.setDate(_qdata(esistente["data_saldo_iniziale"]))
            _scegli_colore(self.campo_colore, esistente.get("colore"))
        else:
            _scegli_colore(self.campo_colore, bil.colore_libero())   # un colore non ancora usato da altri conti

    def conferma(self) -> None:
        try:
            bil.salva_conto({"uuid": (self.esistente or {}).get("uuid"), "nome": self.campo_nome.text(),
                             "istituto": self.campo_istituto.text(), "tipo": self.campo_tipo.currentData(),
                             "saldo_iniziale": self.campo_saldo.value(), "data_saldo_iniziale": self.campo_data.date().toPython(),
                             "colore": self.campo_colore.currentData(), "demo": (self.esistente or {}).get("demo")})
        except bil.ErroreBilancio as e:
            self.errore.setText(str(e))
            return
        self.accept()


class DialogoAbbonamento(QDialog):
    """Nome, importo e ogni quanto si paga; conto, prova gratuita e nota sono in «Altre opzioni»."""

    def __init__(self, parent=None, esistente: dict | None = None, predefinito: dict | None = None):
        super().__init__(parent)
        self.esistente = esistente
        self.setWindowTitle("Modifica abbonamento" if esistente else "Nuovo abbonamento")
        self.setMinimumWidth(440)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.campo_nome = QLineEdit()
        self.campo_nome.setPlaceholderText("es. Netflix")
        self.campo_importo = _soldi()
        self.campo_frequenza = QComboBox()
        for k, (t, _) in bil.FREQUENZE.items():
            self.campo_frequenza.addItem(t, k)
        self.campo_frequenza.setCurrentIndex(1)
        self.campo_rinnovo = _data(date.today() + timedelta(days=30))
        form.addRow("Nome", self.campo_nome)
        form.addRow("Importo", self.campo_importo)
        form.addRow("Si paga", self.campo_frequenza)
        form.addRow("Prossimo rinnovo", self.campo_rinnovo)
        lay.addLayout(form)

        self.pulsante_altre = QPushButton("▸ Altre opzioni (conto, prova gratuita, nota)")
        self.pulsante_altre.setObjectName("collegamento")
        self.pulsante_altre.clicked.connect(lambda: self.mostra_altre(not self.altre.isVisible()))
        lay.addWidget(self.pulsante_altre, 0, Qt.AlignmentFlag.AlignLeft)
        self.altre = QWidget()
        altre = QFormLayout(self.altre)
        altre.setContentsMargins(0, 0, 0, 0)
        self.campo_conto = QComboBox()
        self.campo_conto.addItem("— nessuno —", None)
        for r in bil.conti().to_dict("records"):
            self.campo_conto.addItem(r["nome"], r["uuid"])
        self.casella_prova = QCheckBox("È in prova gratuita fino al")
        self.campo_prova = _data(date.today() + timedelta(days=14))
        self.campo_prova.setEnabled(False)
        self.casella_prova.toggled.connect(self.campo_prova.setEnabled)
        riga = QHBoxLayout()
        riga.addWidget(self.casella_prova)
        riga.addWidget(self.campo_prova)
        riga.addStretch(1)
        self.campo_nota = QLineEdit()
        altre.addRow("Addebitato su", self.campo_conto)
        altre.addRow("Prova", riga)
        altre.addRow("Nota", self.campo_nota)
        lay.addWidget(self.altre)
        self.errore = _etichetta("", "notaErrore")
        lay.addWidget(self.errore)
        lay.addWidget(_pulsanti(self))
        if esistente:
            self.campo_nome.setText(esistente["nome"])
            self.campo_importo.setValue(esistente["importo"])
            self.campo_frequenza.setCurrentIndex(max(0, self.campo_frequenza.findData(esistente["frequenza"])))
            if esistente.get("prossimo_rinnovo"):
                self.campo_rinnovo.setDate(_qdata(esistente["prossimo_rinnovo"]))
            self.campo_conto.setCurrentIndex(max(0, self.campo_conto.findData(esistente.get("conto"))))
            if esistente.get("fine_prova"):
                self.casella_prova.setChecked(True)
                self.campo_prova.setDate(_qdata(esistente["fine_prova"]))
            self.campo_nota.setText(esistente.get("nota") or "")
        else:
            if self.campo_conto.count() == 2:   # un solo conto: è quello (niente errore al primo «Pagato»)
                self.campo_conto.setCurrentIndex(1)
            if predefinito:
                self.campo_nome.setText(predefinito.get("nome") or "")
                i = self.campo_frequenza.findData(predefinito.get("frequenza") or "mensile")
                self.campo_frequenza.setCurrentIndex(max(0, i))
        self._avvisato = ""
        # le opzioni in più si vedono subito solo se sono già compilate
        self.mostra_altre(bool(esistente and (esistente.get("conto") or esistente.get("fine_prova")
                                              or esistente.get("nota"))))
        (self.campo_importo if self.campo_nome.text() else self.campo_nome).setFocus()
        if self.campo_nome.text():
            self.campo_importo.selectAll()

    def mostra_altre(self, si: bool) -> None:
        self.altre.setVisible(si)
        self.pulsante_altre.setText(("▾ " if si else "▸ ") + "Altre opzioni (conto, prova gratuita, nota)")
        self.adjustSize()

    def _avviso_prima_di_salvare(self) -> str:
        """Doppioni e rinnovi nel passato: il primo «Salva» avvisa, il secondo salva comunque."""
        e = self.esistente or {}
        avvisi = []
        doppi = bil.abbonamenti_con_nome(self.campo_nome.text(), escluso=e.get("uuid"))
        if doppi:
            avvisi.append(f"Hai già un abbonamento «{doppi[0]}».")
        rinnovo = self.campo_rinnovo.date().toPython()
        cambiato = not e or e.get("prossimo_rinnovo") != rinnovo
        if cambiato and rinnovo < date.today():
            avvisi.append(f"Il prossimo rinnovo ({rinnovo:%d/%m/%Y}) è nel passato: scegli la prossima data in cui "
                          "pagherai.")
        return " ".join(avvisi) + " Premi di nuovo Salva per confermare." if avvisi else ""

    def conferma(self) -> None:
        e = self.esistente or {}
        avviso = self._avviso_prima_di_salvare()
        if avviso and avviso != self._avvisato:
            self._avvisato = avviso
            self.errore.setText(avviso)
            return
        try:
            bil.salva_abbonamento({"uuid": e.get("uuid"), "nome": self.campo_nome.text(), "importo": self.campo_importo.value(),
                                   "frequenza": self.campo_frequenza.currentData(),
                                   "prossimo_rinnovo": self.campo_rinnovo.date().toPython(),
                                   "conto": self.campo_conto.currentData(), "categoria": e.get("categoria"),
                                   "fine_prova": self.campo_prova.date().toPython() if self.casella_prova.isChecked() else None,
                                   "nota": self.campo_nota.text(), "attivo": e.get("attivo", True), "demo": e.get("demo")})
        except bil.ErroreBilancio as err:
            self.errore.setText(str(err))
            return
        self.accept()


class DialogoCategoria(QDialog):
    def __init__(self, parent=None, esistente: dict | None = None):
        super().__init__(parent)
        self.esistente = esistente
        self.setWindowTitle("Modifica categoria" if esistente else "Nuova categoria")
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.campo_nome = QLineEdit()
        self.campo_tipo = QComboBox()
        for k, t in (("uscita", "Spesa"), ("entrata", "Entrata"), ("neutro", "Soldi spostati (né spesa né entrata)")):
            self.campo_tipo.addItem(t, k)
        self.campo_colore = _combo_colori()
        form.addRow("Nome", self.campo_nome)
        form.addRow("Tipo", self.campo_tipo)
        form.addRow("Colore", self.campo_colore)
        lay.addLayout(form)
        self.errore = _etichetta("", "notaErrore")
        lay.addWidget(self.errore)
        lay.addWidget(_pulsanti(self))
        if esistente:
            self.campo_nome.setText(esistente["nome"])
            self.campo_tipo.setCurrentIndex(max(0, self.campo_tipo.findData(esistente["tipo"])))
            _scegli_colore(self.campo_colore, esistente.get("colore"))

    def conferma(self) -> None:
        try:
            bil.salva_categoria(self.campo_nome.text(), self.campo_tipo.currentData(), self.campo_colore.currentData(),
                                (self.esistente or {}).get("uuid"))
        except bil.ErroreBilancio as e:
            self.errore.setText(str(e))
            return
        self.accept()


# =========================================================================== pagina

class InvioCrea(QObject):
    """Invio (o Invio del tastierino) su un campo del primo avvio del Bilancio crea i conti."""

    def __init__(self, azione, parent=None):
        super().__init__(parent)
        self.azione = azione

    def eventFilter(self, oggetto, evento) -> bool:  # noqa: N802
        if evento.type() == QEvent.Type.KeyPress and evento.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            campo = oggetto if isinstance(oggetto, QAbstractSpinBox) else oggetto.parent()
            if isinstance(campo, QAbstractSpinBox):
                campo.interpretText()   # conta anche il saldo appena scritto
            self.azione()
            return True
        return False


class PaginaBilancio(PaginaBase):
    avviso = Signal(str)
    preferitoAggiunto = Signal(str)
    datiCambiati = Signal()
    creaDemo = Signal()
    cancellaDemo = Signal()

    def __init__(self, preferenze, dialoghi):
        super().__init__()
        self.preferenze = preferenze
        self.dialoghi = dialoghi
        self._tema: Tema = tema_iniziale()
        oggi = date.today()
        self.anno, self.mese = oggi.year, oggi.month
        self._movimenti = pd.DataFrame()
        self._costruisci()
        self.aggiorna()

    # ---------------------------------------------------------------- struttura
    def _costruisci(self) -> None:
        sinistra = QWidget()
        testa = QHBoxLayout(sinistra)
        testa.setContentsMargins(0, 0, 0, 0)
        testa.addWidget(_etichetta("Bilancio", "titoloPagina"))
        testa.addSpacing(16)
        self.pulsante_prima = QPushButton("◀")
        self.pulsante_prima.setToolTip("Mese precedente")
        self.pulsante_prima.clicked.connect(lambda: self.sposta_mese(-1))
        self.etichetta_mese = _etichetta("", "titoloRiquadro", a_capo=False)
        self.etichetta_mese.setMinimumWidth(150)
        self.etichetta_mese.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.pulsante_dopo = QPushButton("▶")
        self.pulsante_dopo.setToolTip("Mese successivo")
        self.pulsante_dopo.clicked.connect(lambda: self.sposta_mese(1))
        for w in (self.pulsante_prima, self.etichetta_mese, self.pulsante_dopo):
            testa.addWidget(w)
        destra = QWidget()
        pulsanti = QHBoxLayout(destra)
        pulsanti.setContentsMargins(0, 0, 0, 0)
        self.pulsante_nuovo = QPushButton("Nuovo movimento…")
        self.pulsante_nuovo.setObjectName("principale")
        self.pulsante_nuovo.clicked.connect(lambda: self.nuovo_movimento())
        self.pulsante_trasferimento = QPushButton("Trasferimento…")
        self.pulsante_trasferimento.clicked.connect(lambda: self.nuovo_movimento("trasferimento"))
        self.pulsante_importa = QPushButton("Importa estratto…")
        self.pulsante_importa.setToolTip("Leggi un estratto conto (PDF, CSV o Excel) di Trade Republic, Revolut, "
                                         "PayPal o Poste: vedrai un'anteprima prima di salvare.")
        self.pulsante_importa.clicked.connect(lambda: self.importa_estratto())
        pulsanti.addWidget(self.pulsante_importa)
        pulsanti.addWidget(self.pulsante_nuovo)
        pulsanti.addWidget(self.pulsante_trasferimento)
        # con la finestra stretta o il testo grande i pulsanti vanno sotto il mese invece di uscire a destra
        self.testa = DueParti(sinistra, destra, 12)
        self.corpo.addWidget(self.testa)

        self.banda_demo = QFrame()
        self.banda_demo.setObjectName("bandaDemo")
        b = QHBoxLayout(self.banda_demo)
        b.setContentsMargins(14, 8, 14, 8)
        chip = QLabel("DEMO")
        chip.setObjectName("etichettaDemo")
        b.addWidget(chip)
        b.addWidget(_etichetta("Ci sono conti, movimenti e abbonamenti dimostrativi, segnati con DEMO. I tuoi dati veri "
                               "restano quando li cancelli.", None), 1)
        cancella = QPushButton("Cancella dati dimostrativi")
        cancella.clicked.connect(self.cancellaDemo.emit)
        b.addWidget(cancella)
        self.corpo.addWidget(self.banda_demo)

        self.vuoto = self._stato_vuoto()
        self.corpo.addWidget(self.vuoto)

        self.contenuto = QWidget()
        c = QVBoxLayout(self.contenuto)
        c.setContentsMargins(0, 0, 0, 0)
        c.setSpacing(14)
        schede = QHBoxLayout()
        schede.setSpacing(4)
        self._gruppo = QButtonGroup(self)
        self.pulsanti_schede: dict[str, QPushButton] = {}
        for k, testo in SCHEDE:
            bt = QPushButton(testo)
            bt.setCheckable(True)
            bt.setObjectName("pulsantePeriodo")
            bt.clicked.connect(lambda _=False, chiave=k: self.scegli_scheda(chiave))
            self._gruppo.addButton(bt)
            self.pulsanti_schede[k] = bt
            schede.addWidget(bt)
        schede.addStretch(1)
        c.addLayout(schede)
        self.pile = Pila()
        for costruisci in (self._scheda_riepilogo, self._scheda_movimenti, self._scheda_conti, self._scheda_abbonamenti,
                           self._scheda_categorie):
            self.pile.addWidget(costruisci())
        c.addWidget(self.pile)
        c.addWidget(_etichetta("Importi in euro. Trasferimenti tra i tuoi conti e correzioni del saldo non contano come "
                               "entrate o uscite; «Investimenti» conta come soldi spostati.", "testoSecondario"))
        self.corpo.addWidget(self.contenuto)
        self.corpo.addStretch(1)
        self.scegli_scheda(str(self.preferenze.valore("bilancio/scheda", "riepilogo")))

    def _stato_vuoto(self) -> QWidget:
        self._invio = InvioCrea(self.crea_conti_suggeriti, self)
        f, v = _riquadro()
        v.addWidget(_etichetta("Prepara i tuoi conti", "titoloRiquadro"))
        v.addWidget(_etichetta("Scegli i conti che usi e, se vuoi, scrivi il saldo di oggi (lo trovi nell'app della banca). "
                               "Potrai aggiungerne altri, cambiarli o correggere il saldo quando vuoi.", "testoSecondario"))
        g = QGridLayout()
        g.setHorizontalSpacing(14)
        self.caselle_conti: dict[str, tuple[QCheckBox, QDoubleSpinBox]] = {}
        for i, (nome, _istituto, _tipo, _colore) in enumerate(bil.CONTI_SUGGERITI):
            casella = QCheckBox(nome)
            casella.setChecked(True)
            saldo = _soldi(minimo=-1_000_000)
            casella.toggled.connect(saldo.setEnabled)
            casella.toggled.connect(self._aggiorna_pulsante_crea)
            saldo.installEventFilter(self._invio)   # Invio nel saldo = «Crea i conti»
            saldo.lineEdit().installEventFilter(self._invio)
            casella.installEventFilter(self._invio)
            g.addWidget(casella, i, 0)
            g.addWidget(QLabel("saldo di oggi"), i, 1)
            g.addWidget(saldo, i, 2)
            self.caselle_conti[nome] = (casella, saldo)
        g.setColumnStretch(3, 1)
        v.addLayout(g)
        r = QHBoxLayout()
        crea = QPushButton("Crea i conti")
        crea.setObjectName("principale")
        crea.setDefault(True)
        crea.clicked.connect(self.crea_conti_suggeriti)
        self.pulsante_crea = crea
        altro = QPushButton("Aggiungi un altro conto…")
        altro.setToolTip("Un conto di una banca che non è nell'elenco, con nome, tipo e saldo a tua scelta.")
        altro.clicked.connect(lambda: self.nuovo_conto())
        prova = QPushButton("Prova con dati dimostrativi")
        prova.clicked.connect(self.creaDemo.emit)
        esempi = QPushButton("Estratti conto di prova…")
        esempi.setToolTip("Crea in una cartella degli estratti conto finti, con dati inventati, per provare "
                          "l'importazione.")
        esempi.clicked.connect(lambda: self.crea_estratti_prova())
        r.addWidget(crea)
        r.addWidget(altro)
        r.addWidget(prova)
        r.addWidget(esempi)
        r.addStretch(1)
        v.addLayout(r)
        v.addWidget(_etichetta("Spunta i conti che usi, scrivi il saldo e premi «Crea i conti» (o Invio).",
                               "testoSecondario"))
        self._aggiorna_pulsante_crea()
        return f

    def _aggiorna_pulsante_crea(self, *_) -> None:
        n = sum(1 for c, _ in self.caselle_conti.values() if c.isChecked())
        self.pulsante_crea.setText("Crea 1 conto" if n == 1 else f"Crea {n} conti" if n else "Crea i conti")
        self.pulsante_crea.setEnabled(n > 0)

    def scegli_scheda(self, chiave: str) -> None:
        chiavi = [k for k, _ in SCHEDE]
        if chiave not in chiavi:
            chiave = "riepilogo"
        self.pile.setCurrentIndex(chiavi.index(chiave))
        self.pulsanti_schede[chiave].setChecked(True)
        self.preferenze.scrivi("bilancio/scheda", chiave)

    @property
    def scheda(self) -> str:
        return SCHEDE[self.pile.currentIndex()][0]

    def applica_tema(self, t: Tema) -> None:
        self._tema = t
        for w in (self.flussi, self.barre_spese):
            w.applica_tema(t)
        for g in (self.grafico_mesi, self.grafico_saldi):
            g.applica_tema(t)
        if getattr(self, "_tema_dati", None) != t:   # stesso tema e dati già disegnati: niente da rifare
            self.aggiorna()

    # --------------------------------------------------------------- riepilogo
    def _scheda_riepilogo(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)
        numeri = QHBoxLayout()
        numeri.setSpacing(14)
        f1, self.n_entrate, self.s_entrate = riquadro_numero("Entrate")
        f2, self.n_uscite, self.s_uscite = riquadro_numero("Uscite")
        f3, self.n_risparmio, self.s_risparmio = riquadro_numero("Risparmio")
        f4, self.n_conti, self.s_conti = riquadro_numero("Saldo dei conti")
        f3.setToolTip("Entrate meno uscite. Comprende i soldi spostati negli investimenti.")
        for f in (f1, f2, f3, f4):
            numeri.addWidget(f, 1)
        lay.addLayout(numeri)
        self.riquadro_piano, r = _riquadro()
        r.addWidget(_etichetta("Piano del mese", "titoloRiquadro"))
        self.testo_piano = _etichetta("", "testoSecondario")
        r.addWidget(self.testo_piano)
        griglia = QGridLayout()
        griglia.setHorizontalSpacing(24)
        self.voci_piano: dict[str, QLabel] = {}
        for i, (k, titolo) in enumerate((("entrate", "Entrate tipiche"), ("fisse", "Spese fisse (abbonamenti)"),
                                         ("variabili", "Spese variabili"), ("disponibile", "Ti avanzano"))):
            griglia.addWidget(_etichetta(titolo, "testoSecondario"), 0, i)
            v = QLabel("—")
            v.setObjectName("titoloRiquadro")
            self.voci_piano[k] = v
            griglia.addWidget(v, 1, i)
        r.addLayout(griglia)
        self.riga_pac_piano = _etichetta("")
        self.riga_pac_piano.setTextFormat(Qt.TextFormat.RichText)
        r.addWidget(self.riga_pac_piano)
        lay.addWidget(self.riquadro_piano)
        riquadro, r = _riquadro()
        r.addWidget(_etichetta("Dove vanno i soldi", "titoloRiquadro"))
        r.addWidget(_etichetta("A sinistra le entrate del mese, a destra spese per categoria, investimenti e risparmio. "
                               "Passa il mouse sulle fasce per gli importi.", "testoSecondario"))
        self.flussi = GraficoFlussi()
        r.addWidget(self.flussi)
        lay.addWidget(riquadro)
        riquadro, r = _riquadro()
        testa = QHBoxLayout()
        testa.addWidget(_etichetta("Spese per categoria", "titoloRiquadro"))
        testa.addStretch(1)
        self.pulsante_da_controllare = QPushButton("")
        self.pulsante_da_controllare.clicked.connect(self.mostra_senza_categoria)
        testa.addWidget(self.pulsante_da_controllare)
        r.addLayout(testa)
        r.addWidget(_etichetta("Con un budget: barra fino al budget, rosso oltre. Senza: confronto con la media dei 3 mesi "
                               "prima. Il budget si imposta in «Categorie e budget».", "testoSecondario"))
        self.barre_spese = BarreBudget()
        r.addWidget(self.barre_spese)
        lay.addWidget(riquadro)
        riquadro, r = _riquadro()
        r.addWidget(_etichetta("Ultimi 12 mesi", "titoloRiquadro"))
        self.grafico_mesi = GraficoSemplice()
        self.grafico_mesi.setMinimumHeight(260)
        r.addWidget(self.grafico_mesi)
        lay.addWidget(riquadro)
        lay.addStretch(1)
        return w

    def aggiorna_riepilogo(self) -> None:
        r = bil.riepilogo(self.anno, self.mese)
        self.ultimo_riepilogo = r
        t = self._tema
        self.n_entrate.setText(euro(r.entrate))
        self.n_uscite.setText(euro(r.uscite))
        self.n_risparmio.setText(euro(r.risparmio, segno=True))
        colora(self.n_risparmio, r.risparmio, t)
        self.s_risparmio.setText((f"{pct(r.tasso_risparmio, segno=False, decimali=0)} delle entrate"
                                  if r.tasso_risparmio is not None else "nessuna entrata")
                                 + (f" · {euro(r.investito, 0)} investiti" if r.investito else ""))
        a1, m1 = bil._mese_prima(self.anno, self.mese)
        prima = bil.riepilogo(a1, m1)
        for etichetta, ora, allora in ((self.s_entrate, r.entrate, prima.entrate), (self.s_uscite, r.uscite, prima.uscite)):
            etichetta.setText(f"{MESI[m1 - 1]}: {euro(allora, 0)}" + (f" ({pct(ora / allora - 1, decimali=0)})"
                                                                       if allora else ""))
        saldi = bil.saldi()
        self.n_conti.setText(euro(float(saldi["saldo"].sum())))
        self.s_conti.setText(f"{len(saldi)} conti, oggi")
        f = bil.flussi(r)
        self.flussi.imposta(f["sorgenti"], f["destinazioni"])
        righe = [{"nome": x["nome"], "colore": x["colore"], "importo": float(x["importo"]),
                  "budget": x["budget"] if x["budget"] == x["budget"] else None, "media": x["media_3_mesi"]}
                 for x in r.spese.to_dict("records")]
        self.barre_spese.imposta(righe)
        self.pulsante_da_controllare.setText(f"{r.da_controllare} movimenti senza categoria" if r.da_controllare != 1
                                             else "1 movimento senza categoria")
        self.pulsante_da_controllare.setVisible(r.da_controllare > 0)
        self.aggiorna_piano()
        a = bil.andamento_mensile(self.anno, self.mese, 12)
        self.grafico_mesi.barre_mensili(a, [("entrate", "Entrate", t.verde), ("uscite", "Uscite", t.rosso)],
                                        ("risparmio", "Risparmio", t.principale))

    def aggiorna_piano(self) -> None:
        """Il piano vale per il mese in corso: negli altri mesi il riquadro si nasconde."""
        oggi = date.today()
        corrente = (self.anno, self.mese) == (oggi.year, oggi.month)
        self.riquadro_piano.setVisible(corrente)
        if not corrente:
            return
        p = ricorrenti.piano_del_mese(oggi)
        self.piano = p
        t = self._tema
        if not p["mesi_usati"]:
            self.testo_piano.setText("Serve almeno un mese completo di movimenti: importa gli estratti dei mesi scorsi "
                                     "per vedere quanto ti avanza in un mese tipico.")
            for v in self.voci_piano.values():
                v.setText("—")
            self.riga_pac_piano.setVisible(False)
            return
        mesi = "dell'ultimo mese" if p["mesi_usati"] == 1 else f"degli ultimi {p['mesi_usati']} mesi"
        self.testo_piano.setText(f"Un mese tipico, dalla media {mesi}. A {MESI[oggi.month - 1]} finora: entrati "
                                 f"{euro(p['entrato_finora'], 0)}, spesi {euro(p['speso_finora'], 0)}.")
        for k in ("entrate", "fisse", "variabili"):
            self.voci_piano[k].setText(euro(p[k], 0))
        self.voci_piano["disponibile"].setText(euro(p["disponibile"], 0, segno=True))
        colora(self.voci_piano["disponibile"], p["disponibile"], t)
        self.riga_pac_piano.setVisible(p["semaforo"] is not None)
        if p["semaforo"]:
            colore = {"verde": t.verde, "giallo": t.giallo, "rosso": t.rosso}[p["semaforo"]]
            self.riga_pac_piano.setText(f"Piano di accumulo ({euro(p['pac'], 0)} al mese) "
                                        f"<span style='color:{colore}'>●</span> {p['testo_pac']}")

    def mostra_senza_categoria(self) -> None:
        self.scegli_scheda("movimenti")
        self.filtro_periodo.setCurrentIndex(self.filtro_periodo.findData("mese"))
        self.filtro_categoria.setCurrentIndex(self.filtro_categoria.findData("__senza__"))

    # --------------------------------------------------------------- movimenti
    def _scheda_movimenti(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        riquadro, r = _riquadro()
        filtri = QHBoxLayout()
        self.filtro_periodo = QComboBox()
        for k, t in PERIODI_MOVIMENTI:
            self.filtro_periodo.addItem(t, k)
        self.filtro_conto = QComboBox()
        self.filtro_categoria = QComboBox()
        self.filtro_testo = QLineEdit()
        self.filtro_testo.setPlaceholderText("Cerca nella descrizione, esercente, nota o etichette")
        self.filtro_testo.setClearButtonEnabled(True)
        for wdg in (self.filtro_periodo, self.filtro_conto, self.filtro_categoria):
            wdg.currentIndexChanged.connect(lambda *_: self.aggiorna_movimenti())
            filtri.addWidget(wdg)
        self.filtro_testo.textChanged.connect(lambda *_: self.aggiorna_movimenti())
        filtri.addWidget(self.filtro_testo, 1)
        r.addLayout(filtri)
        self.riassunto_movimenti = _etichetta("", "testoSecondario")
        r.addWidget(self.riassunto_movimenti)
        self.tabella_movimenti = _tabella(["Descrizione", "Categoria", "Conto", "Importo"])
        senza_scorrimento_laterale(self.tabella_movimenti, 0)
        self.tabella_movimenti.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tabella_movimenti.cellDoubleClicked.connect(lambda *_: self.modifica_movimento())
        r.addWidget(self.tabella_movimenti)
        pulsanti = QHBoxLayout()
        self.pulsante_modifica_mov = QPushButton("Modifica…")
        self.pulsante_modifica_mov.clicked.connect(self.modifica_movimento)
        self.pulsante_categoria_mov = QPushButton("Assegna categoria…")
        self.pulsante_categoria_mov.setToolTip("Alle righe selezionate (anche più di una)")
        self.pulsante_categoria_mov.clicked.connect(self.assegna_categoria)
        self.scelta_categoria_rapida = QComboBox()
        self.pulsante_elimina_mov = QPushButton("Elimina")
        self.pulsante_elimina_mov.clicked.connect(self.elimina_movimenti)
        for wdg in (self.pulsante_modifica_mov, self.scelta_categoria_rapida, self.pulsante_categoria_mov,
                    self.pulsante_elimina_mov):
            pulsanti.addWidget(wdg)
        pulsanti.addStretch(1)
        r.addLayout(pulsanti)
        lay.addWidget(riquadro)
        lay.addStretch(1)
        return w

    def _riempi_filtri(self) -> None:
        for combo, voci, primo in (
                (self.filtro_conto, [(r["nome"], r["uuid"]) for r in bil.conti(archiviati=True).to_dict("records")],
                 ("Tutti i conti", None)),
                (self.filtro_categoria, [("Senza categoria", "__senza__")] +
                 [(r["nome"], r["uuid"]) for r in bil.categorie().to_dict("records")], ("Tutte le categorie", None))):
            attuale = combo.currentData()
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(*primo)
            for testo, dato in voci:
                combo.addItem(testo, dato)
            combo.setCurrentIndex(max(0, combo.findData(attuale)))
            combo.blockSignals(False)
        attuale = self.scelta_categoria_rapida.currentData()
        self.scelta_categoria_rapida.clear()
        for r in bil.categorie().to_dict("records"):
            self.scelta_categoria_rapida.addItem("●  " + r["nome"], r["uuid"])
            self.scelta_categoria_rapida.setItemData(self.scelta_categoria_rapida.count() - 1,
                                                     QColor(r["colore"] or "#94A3B8"), Qt.ItemDataRole.ForegroundRole)
        self.scelta_categoria_rapida.setCurrentIndex(max(0, self.scelta_categoria_rapida.findData(attuale)))

    def movimenti_filtrati(self) -> pd.DataFrame:
        periodo = self.filtro_periodo.currentData()
        fine = bil._mese(self.anno, self.mese)[1]
        if periodo == "mese":
            dal, al = bil._mese(self.anno, self.mese)
        elif periodo == "3mesi":
            a, m = bil._mese_prima(self.anno, self.mese, 2)
            dal, al = date(a, m, 1), fine
        elif periodo == "anno":
            dal, al = date(self.anno, 1, 1), fine
        else:
            dal = al = None
        m = bil.movimenti(dal=dal, al=al, conto=self.filtro_conto.currentData())
        cat = self.filtro_categoria.currentData()
        if cat == "__senza__":
            m = m[m["categoria"].isna() & (m["tipo"] == "normale")]
        elif cat:
            m = m[m["categoria"] == cat]
        testo = self.filtro_testo.text().strip().lower()
        if testo:
            campi = (m["descrizione"] + " " + m["controparte"] + " " + m["nota"] + " " + m["etichette"]).str.lower()
            m = m[campi.str.contains(testo, regex=False)]
        return m

    def aggiorna_movimenti(self) -> None:
        m = self.movimenti_filtrati()
        self._movimenti = m
        t = self._tema
        tab = self.tabella_movimenti
        tab.clearSpans()
        righe = []
        for giorno, gruppo in m.groupby("data", sort=False):
            righe.append(("giorno", giorno, gruppo))
            for r in gruppo.to_dict("records"):
                righe.append(("mov", r, None))
        tab.setRowCount(len(righe))
        grassetto = QFont(tab.font())
        grassetto.setBold(True)
        for i, (tipo, dato, gruppo) in enumerate(righe):
            if tipo == "giorno":
                normali = gruppo[gruppo["tipo"] == "normale"]["importo"].sum()
                it = QTableWidgetItem(f"{GIORNI[dato.weekday()]} {dato.day} {MESI[dato.month - 1]} {dato.year}"
                                      + (f"   ·   {euro(normali, segno=True)}" if normali else ""))
                it.setFont(grassetto)
                it.setForeground(QColor(t.testo_secondario))
                it.setFlags(Qt.ItemFlag.ItemIsEnabled)
                tab.setItem(i, 0, it)
                for j in range(1, 4):
                    vuota = QTableWidgetItem("")
                    vuota.setFlags(Qt.ItemFlag.ItemIsEnabled)
                    tab.setItem(i, j, vuota)
                tab.setSpan(i, 0, 1, 4)
                continue
            r = dato
            descr = r["descrizione"] or r["controparte"] or "(senza descrizione)"
            if r["controparte"] and r["controparte"] != r["descrizione"]:
                descr += f"  ·  {r['controparte']}"
            if r["etichette"]:
                descr += f"   #{r['etichette'].replace(', ', ' #')}"
            if r["tipo"] == "trasferimento":
                categoria, colore = "Trasferimento", t.testo_secondario
            elif r["tipo"] == "correzione":
                categoria, colore = "Correzione del saldo", t.testo_secondario
            else:
                categoria = r["nome_categoria"] or "— da decidere —"
                colore = r["colore_categoria"] if r["nome_categoria"] else t.giallo
            celle = [QTableWidgetItem(descr), QTableWidgetItem("●  " + categoria), QTableWidgetItem(r["nome_conto"]),
                     QTableWidgetItem(euro(r["importo"], segno=True))]
            celle[0].setData(Qt.ItemDataRole.UserRole, r["uuid"])
            if r["nota"]:
                celle[0].setToolTip(r["nota"])
            celle[1].setForeground(QColor(colore))
            celle[3].setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if r["tipo"] == "normale":
                celle[3].setForeground(QColor(t.verde if r["importo"] > 0 else t.testo))
            else:
                celle[3].setForeground(QColor(t.testo_secondario))
            for j, c in enumerate(celle):
                tab.setItem(i, j, c)
        adatta_altezza(tab, massimo_righe=22)
        normali = m[m["tipo"] == "normale"]
        self.riassunto_movimenti.setText(
            f"{len(m)} movimenti · entrate {euro(normali[normali['importo'] > 0]['importo'].sum(), 0)} · "
            f"uscite {euro(-normali[normali['importo'] < 0]['importo'].sum(), 0)}" if len(m) else
            "Nessun movimento con questi filtri. Aggiungine uno con «Nuovo movimento…».")
        for b in (self.pulsante_modifica_mov, self.pulsante_categoria_mov, self.pulsante_elimina_mov,
                  self.scelta_categoria_rapida):
            b.setEnabled(len(m) > 0)

    def movimenti_selezionati(self) -> list[dict]:
        tab = self.tabella_movimenti
        codici = []
        for indice in tab.selectionModel().selectedRows() if tab.selectionModel() else []:
            it = tab.item(indice.row(), 0)
            c = it.data(Qt.ItemDataRole.UserRole) if it else None
            if c:
                codici.append(c)
        m = self._movimenti.set_index("uuid")
        return [{"uuid": c, **m.loc[c].to_dict()} for c in codici if c in m.index]

    # ------------------------------------------------------------------- conti
    def _scheda_conti(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)
        riquadro, r = _riquadro()
        testa = QHBoxLayout()
        testa.addWidget(_etichetta("I tuoi conti", "titoloRiquadro"))
        testa.addStretch(1)
        nuovo = QPushButton("Nuovo conto…")
        nuovo.clicked.connect(self.nuovo_conto)
        testa.addWidget(nuovo)
        r.addLayout(testa)
        self.tabella_conti = _tabella(["Conto", "Tipo", "Saldo oggi", "Saldo iniziale", "Movimenti nel mese"])
        senza_scorrimento_laterale(self.tabella_conti, 0)
        self.tabella_conti.cellDoubleClicked.connect(lambda *_: self.modifica_conto())
        r.addWidget(self.tabella_conti)
        pulsanti = QHBoxLayout()
        for testo, azione in (("Modifica…", self.modifica_conto), ("Correggi il saldo…", self.correggi_saldo),
                              ("Movimenti del conto", self.movimenti_del_conto), ("Archivia", self.archivia_conto)):
            bt = QPushButton(testo)
            bt.clicked.connect(azione)
            pulsanti.addWidget(bt)
        pulsanti.addStretch(1)
        prova = QPushButton("Estratti conto di prova…")
        prova.setToolTip("Crea in una cartella degli estratti conto finti, con dati inventati, per provare "
                         "«Importa estratto…».")
        prova.clicked.connect(lambda: self.crea_estratti_prova())
        pulsanti.addWidget(prova)
        r.addLayout(pulsanti)
        r.addWidget(_etichetta("«Correggi il saldo»: scrivi il saldo che vedi nell'app della banca; l'app registra la "
                               "differenza come correzione, che non conta come spesa.", "testoSecondario"))
        lay.addWidget(riquadro)
        riquadro, g = _riquadro()
        g.addWidget(_etichetta("Saldo nel tempo", "titoloRiquadro"))
        self.selettore_saldi = SelettorePeriodo(str(self.preferenze.valore("bilancio/periodo_saldi", "6M")))
        self.selettore_saldi.periodoCambiato.connect(lambda *_: self._grafico_saldi())
        g.addWidget(self.selettore_saldi)
        self.grafico_saldi = GraficoSemplice()
        self.grafico_saldi.setMinimumHeight(280)
        g.addWidget(self.grafico_saldi)
        self.nota_saldi = _etichetta("", "testoSecondario")
        self.nota_saldi.setWordWrap(True)
        self.nota_saldi.hide()
        g.addWidget(self.nota_saldi)
        lay.addWidget(riquadro)
        lay.addStretch(1)
        return w

    def aggiorna_conti(self) -> None:
        s = bil.saldi()
        self._conti = s
        dal, al = bil._mese(self.anno, self.mese)
        mese = bil.movimenti(dal=dal, al=al)
        t = self._tema
        self.tabella_conti.setRowCount(len(s))
        for i, r in enumerate(s.to_dict("records")):
            n = int((mese["conto"] == r["uuid"]).sum())
            celle = [QTableWidgetItem(("DEMO · " if r["demo"] else "") + r["nome"]
                                      + (f"  ·  {r['istituto']}" if r["istituto"] and r["istituto"] not in r["nome"] else "")),
                     QTableWidgetItem(bil.TIPI_CONTO.get(r["tipo"], r["tipo"])),
                     QTableWidgetItem(euro(r["saldo"])),
                     QTableWidgetItem(euro(r["saldo_iniziale_cent"] / 100) + (
                         f" al {pd.Timestamp(r['data_saldo_iniziale']):%d/%m/%Y}" if r["data_saldo_iniziale"] else "")),
                     QTableWidgetItem(str(n))]
            celle[0].setData(Qt.ItemDataRole.UserRole, r["uuid"])
            celle[0].setForeground(QColor(r["colore"] or t.testo))
            celle[2].setForeground(QColor(t.rosso if r["saldo"] < 0 else t.testo))
            for j in (2, 3, 4):
                celle[j].setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            for j, c in enumerate(celle):
                self.tabella_conti.setItem(i, j, c)
        adatta_altezza(self.tabella_conti, massimo_righe=12)
        if len(s):
            self.tabella_conti.selectRow(0)
        self._serie_saldi = bil.serie_saldi()
        if len(self._serie_saldi):
            self.selettore_saldi.imposta_limiti(self._serie_saldi.index[0].date(), self._serie_saldi.index[-1].date())
        self._grafico_saldi()

    def _grafico_saldi(self) -> None:
        self.preferenze.scrivi("bilancio/periodo_saldi", self.selettore_saldi.chiave or "")
        s = getattr(self, "_serie_saldi", pd.DataFrame())
        self.grafico_saldi.pulisci()
        if len(s) == 0 or self.selettore_saldi.inizio is None:
            return
        s = s.loc[pd.Timestamp(self.selettore_saldi.inizio):pd.Timestamp(self.selettore_saldi.fine)]
        colori = dict(zip(self._conti["nome"], self._conti["colore"])) if hasattr(self, "_conti") else {}
        tracce = [{"nome": "Totale", "date": s.index, "valori": s["totale"].to_numpy(), "colore": self._tema.testo}]
        tracce += [{"nome": c, "date": s.index, "valori": s[c].to_numpy(), "colore": colori.get(c)}
                   for c in s.columns if c != "totale"]
        self.grafico_saldi.linee(tracce, scala_minima=True)
        ricostruiti = self._serie_saldi.attrs.get("ricostruiti") or {}
        if ricostruiti:
            elenco = ", ".join(f"{n} prima del {d:%d/%m/%Y}" for n, d in sorted(ricostruiti.items()))
            testo = (f"Saldo ricostruito dai movimenti importati ({elenco}): partendo dal saldo iniziale si tolgono "
                     "i movimenti successivi. Se lo storico importato è incompleto, quella parte può essere "
                     "imprecisa; il saldo di oggi non cambia.")
            costanti = self._serie_saldi.attrs.get("costanti") or {}
            if costanti:
                testo += " " + ", ".join(sorted(costanti)) + (" non ha" if len(costanti) == 1 else " non hanno") + \
                    " movimenti prima del saldo iniziale: lo considero costante."
            self.nota_saldi.setText(testo)
        self.nota_saldi.setVisible(bool(ricostruiti))
        self.grafico_saldi.getPlotItem().setLabel("left", "euro")

    def conto_selezionato(self) -> dict | None:
        righe = self.tabella_conti.selectionModel().selectedRows() if self.tabella_conti.selectionModel() else []
        if not righe:
            return None
        u = self.tabella_conti.item(righe[0].row(), 0).data(Qt.ItemDataRole.UserRole)
        trovati = self._conti[self._conti["uuid"] == u]
        return trovati.iloc[0].to_dict() if len(trovati) else None

    # ------------------------------------------------------------- abbonamenti
    def _scheda_abbonamenti(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)
        numeri = QHBoxLayout()
        f1, self.n_ab_mese, self.s_ab_mese = riquadro_numero("Abbonamenti al mese")
        f2, self.n_ab_anno, self.s_ab_anno = riquadro_numero("All'anno")
        f3, self.n_ab_prossimo, self.s_ab_prossimo = riquadro_numero("Prossimo rinnovo")
        for f in (f1, f2, f3):
            numeri.addWidget(f, 1)
        lay.addLayout(numeri)

        # proposte trovate negli estratti: in alto, un clic per aggiungerle
        self.riquadro_ricorrenti, rr = _riquadro()
        rr.addWidget(_etichetta("Trovati nei tuoi estratti", "titoloRiquadro"))
        rr.addWidget(_etichetta("Pagamenti che si ripetono a intervalli regolari: sono abbonamenti?",
                                "testoSecondario"))
        self.lista_ricorrenti = QVBoxLayout()
        self.lista_ricorrenti.setSpacing(6)
        rr.addLayout(self.lista_ricorrenti)
        lay.addWidget(self.riquadro_ricorrenti)

        riquadro, r = _riquadro()
        testa = QHBoxLayout()
        testa.addWidget(_etichetta("I tuoi abbonamenti", "titoloRiquadro"))
        testa.addStretch(1)
        nuovo = QPushButton("+ Aggiungi abbonamento")
        nuovo.setObjectName("principale")
        nuovo.clicked.connect(lambda: self.nuovo_abbonamento())
        testa.addWidget(nuovo)
        r.addLayout(testa)
        self.in_arrivo = _etichetta("", "notaAttenzione")
        r.addWidget(self.in_arrivo)

        # nessun abbonamento: esempi pronti
        self.ab_vuoto = QWidget()
        v = QVBoxLayout(self.ab_vuoto)
        v.setContentsMargins(0, 6, 0, 6)
        v.addWidget(_etichetta("Non hai ancora abbonamenti. Scegline uno qui sotto (poi scrivi solo l'importo) o "
                               "premi «+ Aggiungi abbonamento».", "testoSecondario"))
        griglia = QGridLayout()
        griglia.setSpacing(6)
        self.pulsanti_esempi: dict[str, QPushButton] = {}
        for i, (nome, frequenza) in enumerate(ESEMPI_ABBONAMENTI):
            b = QPushButton(nome)
            b.setObjectName("pulsantePeriodo")
            b.clicked.connect(lambda _=False, n=nome, fr=frequenza: self.nuovo_abbonamento(n, fr))
            griglia.addWidget(b, i // 5, i % 5)
            self.pulsanti_esempi[nome] = b
        v.addLayout(griglia)
        r.addWidget(self.ab_vuoto)

        self.tabella_abbonamenti = _tabella(["Nome", "Importo", "Si paga", "Al mese", "Prossimo rinnovo", "Conto", "Nota"])
        senza_scorrimento_laterale(self.tabella_abbonamenti, 6)
        self.tabella_abbonamenti.cellDoubleClicked.connect(lambda *_: self.modifica_abbonamento())
        self.tabella_abbonamenti.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tabella_abbonamenti.customContextMenuRequested.connect(self._menu_abbonamento)
        self.tabella_abbonamenti.itemSelectionChanged.connect(self._selezione_abbonamento)
        r.addWidget(self.tabella_abbonamenti)
        # azioni sull'abbonamento scelto: compaiono quando ne selezioni uno
        self.azioni_abbonamento = QWidget()
        pulsanti = QHBoxLayout(self.azioni_abbonamento)
        pulsanti.setContentsMargins(0, 0, 0, 0)
        self.titolo_scelto = _etichetta("", a_capo=False)
        pulsanti.addWidget(self.titolo_scelto)
        pulsanti.addStretch(1)
        self.pulsante_pagato = QPushButton("✓ Pagato")
        self.pulsante_pagato.setToolTip("Crea l'uscita sul conto e sposta il prossimo rinnovo.")
        self.pulsante_pagato.clicked.connect(self.registra_pagamento)
        self.pulsante_annulla_pagamento = QPushButton("Annulla pagamento")
        self.pulsante_annulla_pagamento.setToolTip("Toglie il pagamento appena registrato e rimette il rinnovo.")
        self.pulsante_annulla_pagamento.clicked.connect(self.annulla_ultimo_pagamento)
        self.pulsante_annulla_pagamento.setVisible(False)
        self.pulsante_disdici = QPushButton("Disdici")
        self.pulsante_disdici.clicked.connect(self.disattiva_abbonamento)
        for b in (self.pulsante_pagato, self.pulsante_annulla_pagamento):
            pulsanti.addWidget(b)
        modifica = QPushButton("Modifica…")
        modifica.clicked.connect(self.modifica_abbonamento)
        elimina = QPushButton("Elimina")
        elimina.clicked.connect(self.elimina_abbonamento)
        for b in (modifica, self.pulsante_disdici, elimina):
            pulsanti.addWidget(b)
        self.azioni_abbonamento.setVisible(False)
        r.addWidget(self.azioni_abbonamento)
        self.nota_abbonamenti = _etichetta("Seleziona un abbonamento per segnarlo come pagato, modificarlo o "
                                           "disdirlo (anche con il tasto destro). I pagamenti importati dagli "
                                           "estratti si collegano da soli all'abbonamento con lo stesso nome.",
                                           "testoSecondario")
        r.addWidget(self.nota_abbonamenti)
        lay.addWidget(riquadro)
        lay.addStretch(1)
        return w

    def _selezione_abbonamento(self) -> None:
        a = self.abbonamento_selezionato()
        self.azioni_abbonamento.setVisible(a is not None)
        if a is None:
            return
        self.titolo_scelto.setText(f"<b>{a['nome']}</b>")
        self.pulsante_disdici.setText("Disdici" if a["attivo"] else "Riattiva")
        self.pulsante_pagato.setEnabled(bool(a["attivo"]))
        ultimo = getattr(self, "_ultimo_pagamento", None)
        self.pulsante_annulla_pagamento.setVisible(bool(ultimo and ultimo[2] == a["uuid"]))

    def _menu_abbonamento(self, pos) -> None:
        riga = self.tabella_abbonamenti.rowAt(pos.y())
        if riga < 0:
            return
        self.tabella_abbonamenti.selectRow(riga)
        a = self.abbonamento_selezionato()
        if a is None:
            return
        menu = QMenu(self)
        if a["attivo"]:
            menu.addAction("✓ Pagato", self.registra_pagamento)
        ultimo = getattr(self, "_ultimo_pagamento", None)
        if ultimo and ultimo[2] == a["uuid"]:
            menu.addAction("Annulla l'ultimo pagamento", self.annulla_ultimo_pagamento)
        menu.addAction("Modifica…", self.modifica_abbonamento)
        menu.addAction("Disdici" if a["attivo"] else "Riattiva", self.disattiva_abbonamento)
        menu.addSeparator()
        menu.addAction("Elimina", self.elimina_abbonamento)
        menu.exec(self.tabella_abbonamenti.viewport().mapToGlobal(pos))

    def _ignorati(self) -> set[str]:
        testo = str(self.preferenze.valore("bilancio/ricorrenti_ignorati", "") or "")
        return {x for x in testo.split("|") if x}

    def aggiorna_ricorrenti(self) -> None:
        while self.lista_ricorrenti.count():
            w = self.lista_ricorrenti.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        self.ricorrenti = ricorrenti.trova(ignorati=self._ignorati())
        self.riquadro_ricorrenti.setVisible(bool(self.ricorrenti))
        for p in self.ricorrenti:
            riga = QFrame()
            h = QHBoxLayout(riga)
            h.setContentsMargins(0, 0, 0, 0)
            circa = "circa " if p["variabile"] else ""
            h.addWidget(_etichetta(f"<b>{p['nome']}</b> · {circa}{euro(p['importo'])} "
                                   f"{bil.FREQUENZE[p['frequenza']][0]} · {p['volte']} pagamenti · prossimo il "
                                   f"{p['prossimo_rinnovo']:%d/%m}"), 1)
            aggiungi = QPushButton("+ Sì, aggiungilo")
            aggiungi.setObjectName("principale")
            aggiungi.clicked.connect(lambda _=False, x=p: self.aggiungi_ricorrente(x))
            ignora = QPushButton("No, ignora")
            ignora.clicked.connect(lambda _=False, x=p: self.ignora_ricorrente(x))
            h.addWidget(aggiungi)
            h.addWidget(ignora)
            self.lista_ricorrenti.addWidget(riga)

    def aggiungi_ricorrente(self, proposta: dict) -> None:
        ricorrenti.aggiungi(proposta)
        self._cambiato(f"«{proposta['nome']}» aggiunto agli abbonamenti.")

    def ignora_ricorrente(self, proposta: dict) -> None:
        self.preferenze.scrivi("bilancio/ricorrenti_ignorati", "|".join(sorted(self._ignorati() | {proposta["chiave"]})))
        self.aggiorna_ricorrenti()

    def aggiorna_abbonamenti(self) -> None:
        df = bil.abbonamenti(tutti=True)
        self._abbonamenti = df
        attivi = df[df["attivo"]]
        tot = bil.totale_abbonamenti()
        self.n_ab_mese.setText(euro(tot["al_mese"]))
        self.s_ab_mese.setText("1 attivo" if tot["quanti"] == 1 else f"{tot['quanti']} attivi")
        self.n_ab_anno.setText(euro(tot["all_anno"], 0))
        self.s_ab_anno.setText("se restano tutti attivi")
        prossimi = attivi[attivi["prossimo_rinnovo"].notna()].sort_values("prossimo_rinnovo")
        if len(prossimi):
            p = prossimi.iloc[0]
            self.n_ab_prossimo.setText(_giorno_breve(p["prossimo_rinnovo"]))
            self.s_ab_prossimo.setText(f"{p['nome']} · {euro(p['importo'])}")
        else:
            self.n_ab_prossimo.setText("—")
            self.s_ab_prossimo.setText("")
        scad = bil.scadenze_abbonamenti(7)
        parti = []
        for s in scad:
            if s["tipo"] == "prova":
                parti.append(f"la prova di {s['nome']} finisce il {s['giorno']:%d/%m}: disdici se non ti serve")
            elif s["tipo"] == "passato":
                parti.append(f"{s['nome']}: rinnovo del {_giorno_breve(s['giorno'])} scaduto, da registrare")
            else:
                parti.append(f"{s['nome']} si rinnova il {s['giorno']:%d/%m} ({euro(s['importo'])})")
        self.in_arrivo.setText("Da ricordare: " + "; ".join(parti) + "." if parti else "")
        self.in_arrivo.setVisible(bool(parti))
        t = self._tema
        self.ab_vuoto.setVisible(len(df) == 0)
        self.tabella_abbonamenti.setVisible(len(df) > 0)
        self.nota_abbonamenti.setVisible(len(df) > 0)
        self.tabella_abbonamenti.setRowCount(len(df))
        oggi = date.today()
        for i, a in enumerate(df.to_dict("records")):
            rinnovo = a["prossimo_rinnovo"]
            celle = [QTableWidgetItem(a["nome"] + ("" if a["attivo"] else "  (disdetto)")),
                     QTableWidgetItem(euro(a["importo"])),
                     QTableWidgetItem(bil.FREQUENZE.get(a["frequenza"], (a["frequenza"],))[0]),
                     QTableWidgetItem(euro(a["al_mese"])),
                     QTableWidgetItem(f"{rinnovo:%d/%m/%Y}" if rinnovo else "—"),
                     QTableWidgetItem(a["nome_conto"] or "—"),
                     QTableWidgetItem((f"prova fino al {a['fine_prova']:%d/%m} · " if a["fine_prova"] else "") + a["nota"])]
            celle[0].setData(Qt.ItemDataRole.UserRole, a["uuid"])
            if not a["attivo"]:
                for c in celle:
                    c.setForeground(QColor(t.testo_secondario))
            elif rinnovo and rinnovo < oggi:
                celle[4].setForeground(QColor(t.giallo))
                celle[4].setToolTip("Rinnovo passato: registra il pagamento")
            for j in (1, 3):
                celle[j].setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            for j, c in enumerate(celle):
                self.tabella_abbonamenti.setItem(i, j, c)
        adatta_altezza(self.tabella_abbonamenti, massimo_righe=14)
        self._selezione_abbonamento()

    def abbonamento_selezionato(self) -> dict | None:
        righe = self.tabella_abbonamenti.selectionModel().selectedRows() if self.tabella_abbonamenti.selectionModel() else []
        if not righe:
            return None
        u = self.tabella_abbonamenti.item(righe[0].row(), 0).data(Qt.ItemDataRole.UserRole)
        t = self._abbonamenti[self._abbonamenti["uuid"] == u]
        return t.iloc[0].to_dict() if len(t) else None

    # ------------------------------------------------------- categorie e budget
    def _scheda_categorie(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        riquadro, r = _riquadro()
        testa = QHBoxLayout()
        testa.addWidget(_etichetta("Categorie e budget mensile", "titoloRiquadro"))
        testa.addStretch(1)
        nuova = QPushButton("Nuova categoria…")
        nuova.clicked.connect(self.nuova_categoria)
        testa.addWidget(nuova)
        r.addLayout(testa)
        self.tabella_categorie = _tabella(["Categoria", "Tipo", "Budget al mese", "Questo mese", "Media 3 mesi"])
        senza_scorrimento_laterale(self.tabella_categorie, 0)
        self.tabella_categorie.cellDoubleClicked.connect(lambda *_: self.modifica_categoria())
        r.addWidget(self.tabella_categorie)
        pulsanti = QHBoxLayout()
        self.campo_budget = _soldi()
        self.campo_budget.setSpecialValueText("nessuno")
        imposta = QPushButton("Imposta budget")
        imposta.clicked.connect(self.imposta_budget)
        pulsanti.addWidget(QLabel("Budget per la categoria scelta:"))
        pulsanti.addWidget(self.campo_budget)
        pulsanti.addWidget(imposta)
        pulsanti.addSpacing(20)
        for testo, azione in (("Modifica…", self.modifica_categoria), ("Elimina", self.elimina_categoria)):
            bt = QPushButton(testo)
            bt.clicked.connect(azione)
            pulsanti.addWidget(bt)
        pulsanti.addStretch(1)
        r.addLayout(pulsanti)
        r.addWidget(_etichetta("Budget a 0 = nessun budget. Tipo «soldi spostati» (Investimenti, Giroconti): non conta né "
                               "come spesa né come entrata.", "testoSecondario"))
        lay.addWidget(riquadro)
        self.tabella_categorie.itemSelectionChanged.connect(self._categoria_scelta)
        lay.addStretch(1)
        return w

    def aggiorna_categorie(self) -> None:
        cat = bil.categorie()
        self._categorie = cat
        r = getattr(self, "ultimo_riepilogo", None) or bil.riepilogo(self.anno, self.mese)
        spese = {x["categoria"]: x for x in r.spese.to_dict("records") if x["categoria"]}
        entrate = {x["categoria"]: x["importo"] for x in r.entrate_cat.to_dict("records") if x["categoria"]}
        b = bil.budget()
        tipi = {"uscita": "Spesa", "entrata": "Entrata", "neutro": "Soldi spostati"}
        self.tabella_categorie.setRowCount(len(cat))
        for i, c in enumerate(cat.to_dict("records")):
            s = spese.get(c["uuid"])
            mese = s["importo"] if s else entrate.get(c["uuid"], 0.0)
            budget = b.get(c["uuid"])
            celle = [QTableWidgetItem("●  " + c["nome"]), QTableWidgetItem(tipi.get(c["tipo"], c["tipo"])),
                     QTableWidgetItem(euro(budget, 0) if budget else "—"), QTableWidgetItem(euro(mese, 0) if mese else "—"),
                     QTableWidgetItem(euro(s["media_3_mesi"], 0) if s and s["media_3_mesi"] else "—")]
            celle[0].setData(Qt.ItemDataRole.UserRole, c["uuid"])
            celle[0].setForeground(QColor(c["colore"] or "#94A3B8"))
            if budget and mese > budget:
                celle[3].setForeground(QColor(self._tema.rosso))
            for j in (2, 3, 4):
                celle[j].setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            for j, x in enumerate(celle):
                self.tabella_categorie.setItem(i, j, x)
        adatta_altezza(self.tabella_categorie, massimo_righe=24)

    def categoria_selezionata(self) -> dict | None:
        righe = self.tabella_categorie.selectionModel().selectedRows() if self.tabella_categorie.selectionModel() else []
        if not righe:
            return None
        u = self.tabella_categorie.item(righe[0].row(), 0).data(Qt.ItemDataRole.UserRole)
        t = self._categorie[self._categorie["uuid"] == u]
        return t.iloc[0].to_dict() if len(t) else None

    def _categoria_scelta(self) -> None:
        c = self.categoria_selezionata()
        if c:
            self.campo_budget.setValue(bil.budget().get(c["uuid"], 0.0))

    # -------------------------------------------------------------- aggiornamento
    def aggiorna(self) -> None:
        self._tema_dati = self._tema   # i dati sono disegnati con questo tema
        vuoto = len(bil.conti()) == 0
        self.vuoto.setVisible(vuoto)
        self.contenuto.setVisible(not vuoto)
        self.banda_demo.setVisible(bil.ha_demo())
        for w in (self.pulsante_nuovo, self.pulsante_trasferimento, self.pulsante_importa, self.pulsante_prima,
                  self.pulsante_dopo, self.etichetta_mese):
            w.setVisible(not vuoto)
        if vuoto:
            return
        self.etichetta_mese.setText(f"{MESI[self.mese - 1]} {self.anno}")
        oggi = date.today()
        self.pulsante_dopo.setEnabled((self.anno, self.mese) < (oggi.year, oggi.month))
        self.aggiorna_riepilogo()
        self._riempi_filtri()
        self.aggiorna_movimenti()
        self.aggiorna_conti()
        self.aggiorna_abbonamenti()
        self.aggiorna_ricorrenti()
        self.aggiorna_categorie()

    def sposta_mese(self, passi: int) -> None:
        t = pd.Timestamp(self.anno, self.mese, 1) + pd.DateOffset(months=passi)
        self.anno, self.mese = t.year, t.month
        self.aggiorna()

    # ------------------------------------------------------------------ azioni
    def _esegui(self, dialogo: QDialog) -> bool:
        return dialogo.exec() == QDialog.DialogCode.Accepted

    def _cambiato(self, messaggio: str | None = None) -> None:
        self.aggiorna()
        self.datiCambiati.emit()
        if messaggio:
            self.avviso.emit(messaggio)

    def crea_conti_suggeriti(self) -> None:
        scelti = [n for n, (c, _) in self.caselle_conti.items() if c.isChecked()]
        if not scelti:
            self.avviso.emit("Scegli almeno un conto.")
            return
        saldi = {n: s.value() for n, (_, s) in self.caselle_conti.items()}
        n = bil.crea_conti_suggeriti(scelti, saldi)
        self._cambiato("Creato 1 conto." if n == 1 else f"Creati {n} conti.")
        self.scegli_scheda("conti")

    def importa_estratto(self, percorso=None) -> None:
        if len(bil.conti()) == 0:
            self.avviso.emit("Crea prima i tuoi conti: poi potrai importare gli estratti.")
            return
        percorso = percorso or self.dialoghi.apri_file(
            self, "Importa estratto conto", "Estratti conto (*.pdf *.csv *.txt *.xlsx)")
        if not percorso:
            return
        try:
            lettura = leggi_estratto(percorso)
        except ErroreEstratto as e:
            self.dialoghi.errore(self, "Estratto non letto", str(e))
            return
        dialogo = DialogoImportaEstratto(lettura, self, self._tema)
        if not self._esegui(dialogo) or dialogo.esito is None:
            return
        esito = dialogo.esito
        conto = dialogo.conto.currentData()
        if esito.importati == 0:
            parti = ["Nessun movimento nuovo"]
        else:
            parti = ["Importato 1 movimento" if esito.importati == 1 else f"Importati {esito.importati} movimenti"]
        if esito.gia_presenti:
            parti.append("1 era già importato" if esito.gia_presenti == 1 else
                         f"{esito.gia_presenti} erano già importati")
        if esito.eliminate:
            parti.append("1 l'avevi eliminato tu" if esito.eliminate == 1 else
                         f"{esito.eliminate} li avevi eliminati tu")
        if esito.trasferimenti:
            parti.append(f"{esito.trasferimenti} trasferimenti tra i tuoi conti")
        if esito.da_controllare:
            parti.append(f"{esito.da_controllare} da controllare")
        abbinati = ricorrenti.abbina_abbonamenti()
        if abbinati:
            parti.append(f"{abbinati} pagamenti collegati agli abbonamenti")
        messaggio = ", ".join(parti) + "."
        if esito.importati:
            nuovi = ricorrenti.trova(ignorati=self._ignorati())
            if len(nuovi) == 1:
                messaggio += " Ho trovato 1 pagamento che si ripete: lo vedi nella scheda Abbonamenti."
            elif nuovi:
                messaggio += f" Ho trovato {len(nuovi)} pagamenti che si ripetono: li vedi nella scheda Abbonamenti."
        self._cambiato(messaggio)
        if esito.differenza_saldo:
            if self.dialoghi.conferma(
                    self, "Saldo diverso",
                    f"Secondo l'estratto il saldo al {lettura.al:%d/%m/%Y} è {euro(lettura.saldo_finale / 100)}, "
                    f"nell'app risulta diverso di {euro(esito.differenza_saldo)}. Di solito dipende da movimenti "
                    "più vecchi inseriti a mano o mancanti. Allineo il saldo a quello dell'estratto?", si="Allinea"):
                bil.imposta_saldo(conto, lettura.saldo_finale / 100, lettura.al)
                self._cambiato("Saldo allineato all'estratto.")
        elif esito.serve_saldo:
            testo = self.dialoghi.chiedi_testo(
                self, "Saldo di oggi", f"Il file di {lettura.nome_banca} non riporta i saldi. Scrivi il saldo che vedi "
                "oggi nell'app della banca, così il Bilancio parte dal numero giusto:")
            if testo:
                n = leggi_numero(testo, "importo", minimo=-100_000_000, massimo=100_000_000)
                if not n.valido:
                    self.dialoghi.errore(self, "Saldo non salvato", n.errore or "Scrivi un numero, per esempio 1.234,56.")
                else:
                    try:
                        bil.imposta_saldo(conto, n.valore)
                        self._cambiato(f"Saldo aggiornato a {euro(n.valore)}.")
                    except (ValueError, OverflowError, bil.ErroreBilancio) as e:
                        self.avviso.emit(f"Saldo non salvato: {e}")
        self.proponi_preferiti(lettura)

    def proponi_preferiti(self, lettura) -> list[str]:
        """I titoli comprati o venduti nell'estratto (es. Trade Republic) che non sono ancora tra i preferiti
        di Mercati: chiede se aggiungerli. Restituisce i codici aggiunti."""
        from finanza import mercato
        from finanza.estratti import titoli_investiti

        nuovi = [t for t in titoli_investiti(lettura) if not mercato.e_preferito(t["isin"])]
        if not nuovi:
            return []
        nomi = ", ".join(t["nome"] or t["isin"] for t in nuovi[:6]) + ("…" if len(nuovi) > 6 else "")
        quanti = "1 titolo" if len(nuovi) == 1 else f"{len(nuovi)} titoli"
        if not self.dialoghi.conferma(
                self, "Aggiungo ai preferiti?",
                f"Nell'estratto ci sono {quanti} che hai comprato o venduto: {nomi}.\n\nLi aggiungo ai "
                "preferiti di Mercati, così ne vedi prezzo e variazione senza cercarli?", si="Aggiungi ai preferiti"):
            return []
        aggiunti = []
        for t in nuovi:
            if mercato.aggiungi_preferito(t["isin"], t["nome"]):
                aggiunti.append(t["isin"])
                self.preferitoAggiunto.emit(t["isin"])
        self.avviso.emit(f"Aggiunti ai preferiti: {quanti}. Li trovi in Mercati → Per te.")
        return aggiunti

    def crea_estratti_prova(self, cartella=None) -> None:
        from .esempi_estratti import crea_esempi
        cartella = cartella or self.dialoghi.scegli_cartella(self, "Dove salvo gli estratti di prova?")
        if not cartella:
            return
        file = crea_esempi(Path(cartella) / "Estratti di prova")
        self.dialoghi.informa(self, "Estratti di prova creati",
                              f"Ho creato {len(file)} estratti con dati inventati nella cartella «{file[0].parent}». "
                              "Importali con «Importa estratto…» (prima Poste, poi Trade Republic, Revolut e PayPal).")

    def nuovo_movimento(self, tipo: str = "uscita") -> None:
        conto = self.filtro_conto.currentData() if self.scheda == "movimenti" else None
        if self._esegui(DialogoMovimento(self, tipo=tipo, conto=conto)):
            self._cambiato("Trasferimento salvato." if tipo == "trasferimento" else "Movimento salvato.")

    def modifica_movimento(self) -> None:
        sel = self.movimenti_selezionati()
        if not sel:
            self.avviso.emit("Scegli prima un movimento nell'elenco.")
            return
        m = sel[0]
        if m["tipo"] == "correzione":
            self.avviso.emit("Le correzioni del saldo non si modificano: eliminala e correggi di nuovo il saldo.")
            return
        if m["tipo"] == "trasferimento" and m["collegato"]:
            tutti = bil.movimenti().set_index("uuid")
            if m["collegato"] in tutti.index:
                m["altro"] = {"uuid": m["collegato"], **tutti.loc[m["collegato"]].to_dict()}
        if self._esegui(DialogoMovimento(self, esistente=m)):
            self._cambiato("Movimento modificato.")

    def assegna_categoria(self) -> None:
        sel = [m for m in self.movimenti_selezionati() if m["tipo"] == "normale"]
        cat = self.scelta_categoria_rapida.currentData()
        if not sel or not cat:
            self.avviso.emit("Seleziona uno o più movimenti (non trasferimenti) e scegli la categoria.")
            return
        for m in sel:
            bil.salva_movimento({**m, "categoria": cat, "importo": m["importo"]})
        messaggio = f"Categoria assegnata a {len(sel)} movimenti."
        # sui movimenti importati la scelta diventa una regola per le prossime importazioni
        importati = [m for m in sel if str(m.get("origine") or "").startswith("estratto:")]
        nomi = {m["controparte"] or m["descrizione"] for m in importati}
        altri = 0
        for nome in nomi:
            if classifica.impara(nome, cat):
                altri += ie.applica_regola_agli_altri(nome, cat)
        if nomi:
            messaggio += " Me lo ricorderò nelle prossime importazioni"
            messaggio += f" e l'ho applicata ad altri {altri} movimenti simili." if altri else "."
        self._cambiato(messaggio)

    def elimina_movimenti(self) -> None:
        sel = self.movimenti_selezionati()
        if not sel:
            return
        testo = (f"Elimino «{sel[0]['descrizione'] or sel[0]['controparte']}» di {euro(sel[0]['importo'])}?"
                 if len(sel) == 1 else f"Elimino i {len(sel)} movimenti selezionati?")
        if any(m["tipo"] == "trasferimento" for m in sel):
            testo += " Dei trasferimenti si elimina anche l'altra metà."
        if not self.dialoghi.conferma(self, "Elimina movimenti", testo, si="Elimina"):
            return
        for m in sel:
            bil.elimina_movimento(m["uuid"])
        self._cambiato(f"Eliminati {len(sel)} movimenti.")

    def nuovo_conto(self) -> None:
        primo = len(bil.conti()) == 0
        if self._esegui(DialogoConto(self)):
            self._cambiato("Conto creato.")
            if primo:
                self.scegli_scheda("conti")

    def modifica_conto(self) -> None:
        c = self.conto_selezionato()
        if c and self._esegui(DialogoConto(self, esistente=c)):
            self._cambiato("Conto modificato.")

    def correggi_saldo(self) -> None:
        c = self.conto_selezionato()
        if not c:
            return
        testo = self.dialoghi.chiedi_testo(self, "Correggi il saldo", f"Saldo reale di oggi su {c['nome']} (in euro):",
                                           f"{c['saldo']:.2f}".replace(".", ","))
        if testo is None:
            return
        n = leggi_numero(testo, "importo", minimo=-100_000_000, massimo=100_000_000)
        if not n.valido:
            self.dialoghi.errore(self, "Saldo non valido", n.errore or "Scrivi un numero, per esempio 1.234,56.")
            return
        valore = float(n.valore)
        differenza = round(valore - float(c["saldo"]), 2)
        if differenza and not self.dialoghi.conferma(
                self, "Correggi il saldo",
                f"Il saldo di {c['nome']} passa da {euro(c['saldo'])} a {euro(valore)} "
                f"(correzione {euro(differenza, segno=True)}).", si="Conferma"):
            return
        diff = bil.imposta_saldo(c["uuid"], valore)
        self._cambiato("Il saldo era già giusto." if diff == 0 else
                       f"Saldo corretto: registrata una correzione di {euro(diff, segno=True)}.")

    def movimenti_del_conto(self) -> None:
        c = self.conto_selezionato()
        if not c:
            return
        self.scegli_scheda("movimenti")
        self.filtro_periodo.setCurrentIndex(self.filtro_periodo.findData("tutto"))
        self.filtro_conto.setCurrentIndex(max(0, self.filtro_conto.findData(c["uuid"])))

    def archivia_conto(self) -> None:
        c = self.conto_selezionato()
        if not c:
            return
        if not self.dialoghi.conferma(self, "Archivia conto", f"Archivio «{c['nome']}»? Sparisce dagli elenchi ma i suoi "
                                      "movimenti restano nello storico e nei riepiloghi.", si="Archivia"):
            return
        bil.archivia_conto(c["uuid"])
        self._cambiato("Conto archiviato.")

    def nuovo_abbonamento(self, nome: str = "", frequenza: str = "mensile") -> None:
        if self._esegui(DialogoAbbonamento(self, predefinito={"nome": nome, "frequenza": frequenza})):
            self._cambiato("Abbonamento salvato.")

    def modifica_abbonamento(self) -> None:
        a = self.abbonamento_selezionato()
        if a and self._esegui(DialogoAbbonamento(self, esistente=a)):
            self._cambiato("Abbonamento modificato.")

    def registra_pagamento(self) -> None:
        a = self.abbonamento_selezionato()
        if not a:
            return
        conto = a.get("conto") if isinstance(a.get("conto"), str) and a.get("conto") else None
        if not conto:
            attivi = bil.conti()
            if len(attivi) > 1:
                conto = self._scegli_conto(attivi, a["nome"])
                if conto is None:
                    return
        prima = a.get("prossimo_rinnovo")
        try:
            try:
                mov = bil.registra_pagamento(a["uuid"], conto=conto)
            except bil.GiaPagato as e:
                if not self.dialoghi.conferma(self, "Già pagato?", f"{e}\n\nRegistro comunque un altro pagamento?",
                                              si="Registra un altro pagamento"):
                    return
                mov = bil.registra_pagamento(a["uuid"], conto=conto, forza=True)
        except bil.ErroreBilancio as e:
            self.dialoghi.errore(self, "Pagamento non registrato", str(e))
            return
        dopo = bil.abbonamenti(tutti=True).set_index("uuid").loc[a["uuid"]]
        movimento = bil.movimenti().set_index("uuid").loc[mov] if mov in set(bil.movimenti()["uuid"]) else None
        quando = f" il {movimento['data']:%d/%m/%Y}" if movimento is not None else ""
        rinnovo = f"; prossimo rinnovo {dopo['prossimo_rinnovo']:%d/%m/%Y}" if dopo["prossimo_rinnovo"] else ""
        self._ultimo_pagamento = (mov, prima, a["uuid"], dopo["prossimo_rinnovo"])
        self._cambiato(f"Pagamento di {a['nome']} registrato{quando}{rinnovo}.")
        self._selezione_abbonamento()

    def annulla_ultimo_pagamento(self) -> None:
        ultimo = getattr(self, "_ultimo_pagamento", None)
        if not ultimo:
            self.avviso.emit("Nessun pagamento da annullare.")
            return
        mov, prima, codice, dopo = ultimo
        bil.annulla_pagamento(mov, prima, codice, rinnovo_dopo=dopo)
        self._ultimo_pagamento = None
        self.pulsante_annulla_pagamento.setVisible(False)
        self._cambiato("Pagamento annullato: il rinnovo è tornato come prima.")

    def _scegli_conto(self, attivi, nome: str) -> str | None:
        from PySide6.QtWidgets import QInputDialog
        nomi = attivi["nome"].tolist()
        scelto, ok = QInputDialog.getItem(self, "Su quale conto?", f"Da quale conto viene pagato {nome}?", nomi, 0,
                                          False)
        if not ok:
            return None
        return attivi["uuid"].iloc[nomi.index(scelto)]

    def disattiva_abbonamento(self) -> None:
        a = self.abbonamento_selezionato()
        if not a:
            return
        bil.salva_abbonamento({**a, "attivo": not a["attivo"]})
        self._cambiato(f"{a['nome']}: " + ("segnato come disdetto." if a["attivo"] else "di nuovo attivo."))

    def elimina_abbonamento(self) -> None:
        a = self.abbonamento_selezionato()
        if a and self.dialoghi.conferma(self, "Elimina abbonamento", f"Elimino «{a['nome']}»? I pagamenti già registrati "
                                        "restano tra i movimenti.", si="Elimina"):
            bil.elimina_abbonamento(a["uuid"])
            self._cambiato("Abbonamento eliminato.")

    def nuova_categoria(self) -> None:
        if self._esegui(DialogoCategoria(self)):
            self._cambiato("Categoria creata.")

    def modifica_categoria(self) -> None:
        c = self.categoria_selezionata()
        if c and self._esegui(DialogoCategoria(self, esistente=c)):
            self._cambiato("Categoria modificata.")

    def imposta_budget(self) -> None:
        c = self.categoria_selezionata()
        if not c:
            self.avviso.emit("Scegli prima una categoria nell'elenco.")
            return
        if c["tipo"] != "uscita":
            self.avviso.emit("Il budget si imposta solo sulle categorie di spesa.")
            return
        bil.imposta_budget(c["uuid"], self.campo_budget.value() or None)
        self._cambiato(f"Budget di {c['nome']}: " + (euro(self.campo_budget.value(), 0) + " al mese."
                                                     if self.campo_budget.value() else "tolto."))

    def elimina_categoria(self) -> None:
        c = self.categoria_selezionata()
        if not c:
            return
        destinazione = "Altre entrate" if c["tipo"] == "entrata" else "Altre uscite"
        if c["nome"] == destinazione:
            self.avviso.emit(f"«{destinazione}» serve per raccogliere i movimenti delle categorie eliminate.")
            return
        if not self.dialoghi.conferma(self, "Elimina categoria", f"Elimino «{c['nome']}»? I suoi movimenti passano in "
                                      f"«{destinazione}».", si="Elimina"):
            return
        n = bil.elimina_categoria(c["uuid"], bil.categoria_per_nome(destinazione))
        self._cambiato(f"Categoria eliminata, {n} movimenti spostati in «{destinazione}».")


__all__ = ["PaginaBilancio", "DialogoMovimento", "DialogoConto", "DialogoAbbonamento", "DialogoCategoria"]

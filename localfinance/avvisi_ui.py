"""Interfaccia degli avvisi personalizzati: dialogo per crearli, riquadro con l'elenco, notifiche di Windows."""

from __future__ import annotations

import pandas as pd
from PySide6.QtCore import QDate, QObject, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSystemTrayIcon,
    QTableWidgetItem,
    QVBoxLayout,
)

from finanza import avvisi as av
from finanza import db, operazioni
from finanza import segnali as motore_segnali

from .pagina_dati import _tabella, adatta_altezza
from .risorse import icona_app
from .sezioni import _etichetta, _riquadro
from .widget_comuni import prezzo, senza_scorrimento_laterale

PREFERENZA_NOTIFICHE = "notifiche/windows"


class DialogoAvviso(QDialog):
    """Nuovo avviso o modifica di uno esistente; salva da sé e mostra gli errori senza chiudersi."""

    def __init__(self, parent=None, ticker: str | None = None, esistente: dict | None = None):
        super().__init__(parent)
        self.esistente = esistente
        self.codice: str | None = None
        self.setWindowTitle("Modifica avviso" if esistente else "Nuovo avviso")
        self.setMinimumWidth(500)
        lay = QVBoxLayout(self)
        lay.addWidget(_etichetta("L'avviso si controlla a ogni aggiornamento dei dati (all'avvio e quando premi "
                                 "«Aggiorna dati»): arriva come notifica di Windows e in «Da guardare oggi». "
                                 "L'app non esegue ordini.", "testoSecondario"))
        form = QFormLayout()
        self.campo_titolo = QComboBox()
        self.campo_titolo.setEditable(True)
        self._valutazione = operazioni.valuta()
        posseduti = set(self._valutazione.posizioni["ticker"])
        for r in db.carica_strumenti().to_dict("records"):
            testo = r["ticker"] + (f"  ·  {r['nome']}" if r.get("nome") else "") + ("  (in portafoglio)"
                                                                                      if r["ticker"] in posseduti else "")
            self.campo_titolo.addItem(testo, r["ticker"])
        self.campo_titolo.currentIndexChanged.connect(self._aggiorna_suggerimento)
        self.campo_tipo = QComboBox()
        for k, testo in av.TIPI.items():
            self.campo_tipo.addItem(testo, k)
        self.campo_tipo.currentIndexChanged.connect(self._tipo_cambiato)
        self.campo_soglia = QDoubleSpinBox()
        self.campo_soglia.setRange(0, 10_000_000)
        self.campo_soglia.setDecimals(2)
        self.campo_soglia.setGroupSeparatorShown(True)
        self.campo_segnale = QComboBox()
        self.campo_segnale.addItem("Qualsiasi segnale", av.QUALSIASI_SEGNALE)
        for s in motore_segnali.SEGNALI:
            freccia = "▲" if s.direzione > 0 else "▼" if s.direzione < 0 else "●"
            self.campo_segnale.addItem(f"{freccia} {s.nome}", s.chiave)
        self.casella_ripeti = QCheckBox("Avvisami ogni volta che succede (non solo la prima)")
        self.casella_scadenza = QCheckBox("Scade il")
        self.campo_scadenza = QDateEdit(QDate.currentDate().addMonths(3))
        self.campo_scadenza.setCalendarPopup(True)
        self.campo_scadenza.setDisplayFormat("dd/MM/yyyy")
        self.campo_scadenza.setMinimumDate(QDate.currentDate())
        self.campo_scadenza.setEnabled(False)
        self.casella_scadenza.toggled.connect(self.campo_scadenza.setEnabled)
        riga_scadenza = QHBoxLayout()
        riga_scadenza.addWidget(self.casella_scadenza)
        riga_scadenza.addWidget(self.campo_scadenza)
        riga_scadenza.addStretch(1)
        self.campo_nota = QLineEdit()
        self.campo_nota.setPlaceholderText("Perché lo metti, es. «qui compro altre 5 quote»")
        form.addRow("Titolo", self.campo_titolo)
        form.addRow("Quando", self.campo_tipo)
        self.etichetta_soglia = QLabel("Soglia")
        form.addRow(self.etichetta_soglia, self.campo_soglia)
        self.etichetta_segnale = QLabel("Segnale")
        form.addRow(self.etichetta_segnale, self.campo_segnale)
        form.addRow("", self.casella_ripeti)
        form.addRow("Scadenza", riga_scadenza)
        form.addRow("Nota", self.campo_nota)
        lay.addLayout(form)
        self.suggerimento = _etichetta("", "testoSecondario")
        lay.addWidget(self.suggerimento)
        self.errore = _etichetta("", "notaErrore")
        lay.addWidget(self.errore)
        pulsanti = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        pulsanti.button(QDialogButtonBox.StandardButton.Ok).setText("Salva")
        pulsanti.button(QDialogButtonBox.StandardButton.Cancel).setText("Annulla")
        pulsanti.accepted.connect(self.conferma)
        pulsanti.rejected.connect(self.reject)
        lay.addWidget(pulsanti)
        if esistente:
            self._riempi(esistente)
        elif ticker:
            self.scegli_titolo(ticker)
        self._tipo_cambiato()

    def _riempi(self, e: dict) -> None:
        self.scegli_titolo(e["ticker"])
        self.campo_tipo.setCurrentIndex(self.campo_tipo.findData(e["tipo"]))
        if e.get("soglia") is not None and e["soglia"] == e["soglia"]:
            self.campo_soglia.setValue(float(e["soglia"]))
        if e.get("segnale"):
            self.campo_segnale.setCurrentIndex(max(0, self.campo_segnale.findData(e["segnale"])))
        self.casella_ripeti.setChecked(bool(e.get("ripeti")))
        if e.get("scade"):
            d = pd.Timestamp(e["scade"])
            self.casella_scadenza.setChecked(True)
            self.campo_scadenza.setDate(QDate(d.year, d.month, d.day))
        self.campo_nota.setText(e.get("nota") or "")

    def scegli_titolo(self, ticker: str) -> None:
        i = self.campo_titolo.findData(db.normalizza_ticker(ticker))
        if i >= 0:
            self.campo_titolo.setCurrentIndex(i)
        else:
            self.campo_titolo.setEditText(db.normalizza_ticker(ticker))

    def ticker(self) -> str:
        i = self.campo_titolo.currentIndex()
        if i >= 0 and self.campo_titolo.itemText(i) == self.campo_titolo.currentText():
            return self.campo_titolo.itemData(i)
        return db.normalizza_ticker(self.campo_titolo.currentText().split("·")[0])

    def _tipo_cambiato(self, *_):
        tipo = self.campo_tipo.currentData()
        segnale = tipo == "segnale"
        for w in (self.etichetta_soglia, self.campo_soglia):
            w.setVisible(not segnale)
        for w in (self.etichetta_segnale, self.campo_segnale):
            w.setVisible(segnale)
        if av.UNITA.get(tipo) == "%":
            self.campo_soglia.setSuffix(" %")
            self.campo_soglia.setDecimals(1)
            if self.campo_soglia.value() > 100 or self.campo_soglia.value() == 0:
                self.campo_soglia.setValue({"variazione": 3, "vicino_stop": 3}.get(tipo, 10))
        else:
            self.campo_soglia.setSuffix("")
            self.campo_soglia.setDecimals(2)
        self._aggiorna_suggerimento()

    def _aggiorna_suggerimento(self, *_):
        t = self.ticker()
        parti = []
        p = db.carica_prezzi(t)
        p = p[p > 0]
        if len(p):
            parti.append(f"Ultimo prezzo {prezzo(float(p.iloc[-1]))} ({p.index[-1]:%d/%m/%Y})")
            if self.campo_tipo.currentData() in ("sotto", "sopra") and self.campo_soglia.value() == 0 and not self.esistente:
                fattore = 0.95 if self.campo_tipo.currentData() == "sotto" else 1.05
                self.campo_soglia.setValue(round(float(p.iloc[-1]) * fattore, 2))
        pos = self._valutazione.posizioni.set_index("ticker")
        if t in pos.index:
            r = pos.loc[t]
            parti.append(f"prezzo medio {prezzo(r['prezzo_medio'])}")
            if r["livello_stop"]:
                parti.append(f"stop {prezzo(r['livello_stop'])}")
        elif self.campo_tipo.currentData() in av.SERVE_POSIZIONE:
            parti.append("non è nel portafoglio: questo tipo di avviso funziona solo sui titoli che possiedi")
        self.suggerimento.setText(" · ".join(parti))

    def dati(self) -> dict:
        tipo = self.campo_tipo.currentData()
        return {"uuid": (self.esistente or {}).get("uuid"), "ticker": self.ticker(), "tipo": tipo,
                "soglia": None if tipo == "segnale" else self.campo_soglia.value(),
                "segnale": self.campo_segnale.currentData() if tipo == "segnale" else None,
                "ripeti": self.casella_ripeti.isChecked(), "nota": self.campo_nota.text(),
                "scade": self.campo_scadenza.date().toPython() if self.casella_scadenza.isChecked() else None}

    def conferma(self) -> None:
        try:
            self.codice = av.salva(self.dati())
        except av.ErroreAvviso as e:
            self.errore.setText(str(e))
            return
        self.accept()


class RiquadroAvvisi(QObject):
    """Riquadro con l'elenco degli avvisi e i pulsanti per gestirli (usato nella pagina Portafoglio)."""

    cambiati = Signal()
    messaggio = Signal(str)

    def __init__(self, dialoghi, esegui):
        super().__init__()
        self.dialoghi = dialoghi
        self._esegui = esegui
        self.riquadro, lay = _riquadro()
        testa = QHBoxLayout()
        testa.addWidget(_etichetta("Avvisi", "titoloRiquadro"))
        testa.addStretch(1)
        self.pulsante_nuovo = QPushButton("Nuovo avviso…")
        self.pulsante_nuovo.clicked.connect(lambda: self.nuovo())
        testa.addWidget(self.pulsante_nuovo)
        lay.addLayout(testa)
        lay.addWidget(_etichetta("Soglie su prezzo, prezzo medio, variazione del giorno, stop e segnali. Gli avvisi "
                                 "di prezzo semplici li dà anche l'app del broker, in tempo reale: qui conviene "
                                 "usare soprattutto quelli che solo questa app può calcolare.", "testoSecondario"))
        self.vuoto = _etichetta("Nessun avviso: crea il primo con «Nuovo avviso…».", "testoSecondario")
        lay.addWidget(self.vuoto)
        self.tabella = _tabella(["Condizione", "Quante volte", "Stato", "Ultima volta", "Nota"])
        senza_scorrimento_laterale(self.tabella, 0)
        self.tabella.cellDoubleClicked.connect(lambda *_: self.modifica())
        lay.addWidget(self.tabella)
        r = QHBoxLayout()
        self.pulsante_modifica = QPushButton("Modifica…")
        self.pulsante_modifica.clicked.connect(self.modifica)
        self.pulsante_attiva = QPushButton("Spegni / riaccendi")
        self.pulsante_attiva.clicked.connect(self.alterna)
        self.pulsante_elimina = QPushButton("Elimina")
        self.pulsante_elimina.clicked.connect(self.elimina)
        for b in (self.pulsante_modifica, self.pulsante_attiva, self.pulsante_elimina):
            r.addWidget(b)
        r.addStretch(1)
        lay.addLayout(r)
        self._righe: list[dict] = []
        self._colori = ("#22C55E", "#F59E0B", "#94A3B8")

    def imposta_colori(self, verde: str, giallo: str, spento: str) -> None:
        self._colori = (verde, giallo, spento)

    def aggiorna(self) -> None:
        df = av.elenco()
        self._righe = df.to_dict("records")
        vuoto = len(df) == 0
        self.vuoto.setVisible(vuoto)
        for w in (self.tabella, self.pulsante_modifica, self.pulsante_attiva, self.pulsante_elimina):
            w.setVisible(not vuoto)
        self.tabella.setRowCount(len(df))
        verde, giallo, spento = self._colori
        for i, a in enumerate(self._righe):
            if a["attivo"]:
                stato, colore = ("in attesa" if a["armato"] else "scattato, si riarma quando torna sotto la soglia"), verde
            elif a["volte"]:
                stato, colore = "scattato (spento)", giallo
            else:
                stato, colore = "spento", spento
            if a["scade"]:
                stato += f" · scade il {pd.Timestamp(a['scade']):%d/%m/%Y}"
            celle = [av.descrivi(a), "ogni volta" if a["ripeti"] else "una volta", stato,
                     f"{pd.Timestamp(a['scattato_il']):%d/%m/%Y %H:%M}" if a["scattato_il"] else "mai", a["nota"] or ""]
            for j, testo in enumerate(celle):
                it = QTableWidgetItem(testo)
                if j == 0:
                    it.setData(Qt.ItemDataRole.UserRole, a["uuid"])
                    it.setToolTip(a["scattato_testo"] or "")
                if j == 2:
                    it.setForeground(QColor(colore))
                self.tabella.setItem(i, j, it)
        adatta_altezza(self.tabella, massimo_righe=10)

    def selezionato(self) -> dict | None:
        righe = self.tabella.selectionModel().selectedRows() if self.tabella.selectionModel() else []
        if not righe:
            return None
        codice = self.tabella.item(righe[0].row(), 0).data(Qt.ItemDataRole.UserRole)
        return next((a for a in self._righe if a["uuid"] == codice), None)

    def nuovo(self, ticker: str | None = None, parent=None) -> None:
        d = DialogoAvviso(parent or self.riquadro, ticker=ticker)
        if self._esegui(d):
            self._fatto("Avviso salvato: si controlla a ogni aggiornamento dei dati.")

    def modifica(self) -> None:
        a = self.selezionato()
        if a is None:
            self.messaggio.emit("Scegli prima un avviso nell'elenco.")
            return
        if self._esegui(DialogoAvviso(self.riquadro, esistente=a)):
            self._fatto("Avviso modificato.")

    def alterna(self) -> None:
        a = self.selezionato()
        if a is None:
            return
        av.imposta_attivo(a["uuid"], not a["attivo"])
        self._fatto("Avviso riacceso." if not a["attivo"] else "Avviso spento.")

    def elimina(self) -> None:
        a = self.selezionato()
        if a is None:
            return
        if not self.dialoghi.conferma(self.riquadro, "Elimina avviso", f"Elimino l'avviso «{av.descrivi(a)}»?",
                                      si="Elimina"):
            return
        av.elimina(a["uuid"])
        self._fatto("Avviso eliminato.")

    def _fatto(self, testo: str) -> None:
        self.aggiorna()
        self.cambiati.emit()
        self.messaggio.emit(testo)


class Notifiche(QObject):
    """Notifiche di Windows tramite l'icona nell'area di notifica (visibile solo mentre l'app è aperta)."""

    clic = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.icona: QSystemTrayIcon | None = None
        self.inviate: list[tuple[str, str]] = []  # per le prove

    def disponibili(self) -> bool:
        return QSystemTrayIcon.isSystemTrayAvailable()

    def invia(self, titolo: str, testo: str) -> None:
        self.inviate.append((titolo, testo))
        if not self.disponibili():
            return
        if self.icona is None:
            self.icona = QSystemTrayIcon(icona_app(), self)
            self.icona.setToolTip("Local Finance")
            self.icona.messageClicked.connect(self.clic.emit)
            self.icona.activated.connect(lambda *_: self.clic.emit())
        self.icona.show()
        self.icona.showMessage(titolo, testo, QSystemTrayIcon.MessageIcon.Information, 10_000)

    def nascondi(self) -> None:
        if self.icona is not None:
            self.icona.hide()


def testo_notifica(scattati: list[dict]) -> tuple[str, str]:
    if len(scattati) == 1:
        s = scattati[0]
        return f"Avviso: {s['condizione']}", s["testo"] + (f"\n{s['nota']}" if s["nota"] else "")
    return (f"{len(scattati)} avvisi", "\n".join(s["testo"] for s in scattati[:4])
            + ("\n…" if len(scattati) > 4 else ""))


__all__ = ["DialogoAvviso", "RiquadroAvvisi", "Notifiche", "testo_notifica", "PREFERENZA_NOTIFICHE"]


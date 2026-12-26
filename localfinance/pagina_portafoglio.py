"""Pagina Portafoglio: posizioni calcolate dalle operazioni, andamento, ripartizione, registro operazioni."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
from PySide6.QtCore import QDate, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon
from PySide6.QtWidgets import (
    QApplication,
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
    QListWidget,
    QMessageBox,
    QPushButton,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from finanza import db, fiscale, intraday, settori
from finanza import grafici as calcoli
from finanza import operazioni as ops
from finanza.numeri import leggi_numero

from .grafici_widget import GraficoSemplice
from .lista_titoli import base_testo, icona_simbolo
from .pagina_dati import _tabella, adatta_altezza
from .sezioni import PaginaBase, _etichetta, _riquadro
from .temi import Tema, tema_iniziale
from .widget_comuni import (
    proteggi_colonna,
    DueParti,
    GrigliaAdattabile,
    BarreRipartizione,
    SelettorePeriodo,
    colora,
    euro,
    pct,
    prezzo,
    quantita,
    riquadro_numero,
    senza_scorrimento_laterale,
)

CONTI_SUGGERITI = ("Trade Republic", "Revolut", "Poste Italiane", "Directa", "Fineco", "Scalable Capital")
VISTE = {
    "valore": "Valore e soldi versati",
    "indice": "Rendimento (da 100)",
    "guadagno": "Guadagno in euro",
    "perdita": "Perdita dal massimo",
}
SPIEGAZIONI_VISTE = {
    "valore": "Quanto vale il portafoglio ogni giorno e quanto ci hai versato (acquisti meno vendite): la "
              "distanza tra le due linee è il guadagno.",
    "indice": "Il rendimento dei titoli fatto partire da 100, senza l'effetto dei soldi aggiunti o tolti: "
              "si può confrontare con un indice o un ETF.",
    "guadagno": "Guadagno o perdita totale in euro: valore + dividendi incassati − soldi versati.",
    "perdita": "Quanto il rendimento era sotto il punto più alto raggiunto fino a quel giorno.",
}
RIPARTIZIONI = {"categoria": "Tipo di strumento", "valuta": "Valuta", "titolo": "Titolo"}


def _numero(testo: str, tipo: str = "numero") -> float | None:
    """Valore del campo secondo le regole comuni (finanza.numeri); None se vuoto o non valido."""
    n = leggi_numero(testo, tipo)
    return float(n.valore) if n.valido else None


def _testo_esatto(x: float) -> str:
    """Il numero scritto senza ambiguità (virgola decimale, niente punti): 1250 → «1250», 1.25 → «1,25»."""
    return f"{x:.10f}".rstrip("0").rstrip(".").replace(".", ",")


def _scegli_lettura(parent, campo: str, testo: str, migliaia: float, decimale: float) -> float | None:
    """«1.250» in un prezzo o in una quantità: chiede quale dei due numeri intendevi."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Question)
    box.setWindowTitle("Quale numero intendi?")
    if campo.startswith("file:"):
        box.setText(f"Nella colonna «{campo[5:]}» del file ci sono numeri come «{testo.strip()}».")
    else:
        box.setText(f"Nel campo «{campo}» hai scritto «{testo.strip()}».")
    box.setInformativeText(f"Intendi {quantita(migliaia)} oppure {quantita(decimale)}?")
    b_migliaia = box.addButton(quantita(migliaia), QMessageBox.ButtonRole.AcceptRole)
    b_decimale = box.addButton(quantita(decimale), QMessageBox.ButtonRole.AcceptRole)
    box.addButton("Annulla", QMessageBox.ButtonRole.RejectRole)
    box.exec()
    premuto = box.clickedButton()
    if premuto is b_migliaia:
        return migliaia
    if premuto is b_decimale:
        return decimale
    return None


def _cella(testo: str, colore: str | None = None, a_destra: bool = False, suggerimento: str = "") -> QTableWidgetItem:
    it = QTableWidgetItem(testo)
    if colore:
        it.setForeground(QColor(colore))
    if a_destra:
        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    if suggerimento:
        it.setToolTip(suggerimento)
    return it


# ===================================================================== dialoghi

class DialogoOperazione(QDialog):
    """Nuova operazione o modifica di una esistente. Salva da sé e mostra gli errori senza chiudersi."""

    def __init__(self, parent=None, esistente: dict | None = None, ticker: str | None = None, percorso=None):
        super().__init__(parent)
        self.percorso = percorso
        self.esistente = esistente
        self._scegli_lettura = _scegli_lettura   # sostituibile nei test
        self.codice: str | None = None
        self.setWindowTitle("Modifica operazione" if esistente else "Nuova operazione")
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.campo_tipo = QComboBox()
        for k, v in ops.TIPI.items():
            self.campo_tipo.addItem(v, k)
        self.campo_tipo.setToolTip("«Già posseduto»: titoli che avevi già, di cui non ricordi la data d'acquisto.")
        self.campo_data = QDateEdit(QDate.currentDate())
        self.campo_data.setCalendarPopup(True)
        self.campo_data.setDisplayFormat("dd/MM/yyyy")
        self.campo_data.setMaximumDate(QDate.currentDate())
        self.campo_titolo = QComboBox()
        self.campo_titolo.setEditable(True)
        self.campo_titolo.lineEdit().setPlaceholderText("Simbolo, es. VWCE.DE")
        self._strumenti = {r["ticker"]: r for r in db.carica_strumenti(percorso).to_dict("records")}
        for t, r in self._strumenti.items():
            self.campo_titolo.addItem(f"{t}  ·  {r['nome']}" if r.get("nome") else t, t)
        self.campo_titolo.setCurrentIndex(-1)
        self.campo_titolo.currentIndexChanged.connect(self._titolo_scelto)
        self.campo_nome = QLineEdit()
        self.campo_nome.setPlaceholderText("Facoltativo, per i titoli nuovi")
        self.campo_quantita = QLineEdit()
        self.campo_quantita.setPlaceholderText("es. 10 oppure 2,5731")
        self.campo_prezzo = QLineEdit()
        self.campo_prezzo.setPlaceholderText("prezzo per titolo")
        self.campo_importo = QLineEdit()
        self.campo_importo.setPlaceholderText("importo lordo incassato")
        self.campo_costi = QLineEdit()
        self.campo_costi.setPlaceholderText("0")
        self.campo_valuta = QComboBox()
        self.campo_valuta.addItems(list(db.VALUTE))
        self.campo_conto = QComboBox()
        self.campo_conto.setEditable(True)
        usati = sorted({c for c in ops.elenco(percorso)["conto"] if c})
        for c in dict.fromkeys(list(usati) + list(CONTI_SUGGERITI)):
            self.campo_conto.addItem(c)
        self.campo_conto.setCurrentText("")
        self.campo_nota = QLineEdit()
        form.addRow("Tipo", self.campo_tipo)
        form.addRow("Data", self.campo_data)
        form.addRow("Titolo", self.campo_titolo)
        form.addRow("Nome", self.campo_nome)
        self.etichetta_quantita = QLabel("Quantità")
        self.etichetta_prezzo = QLabel("Prezzo")
        self.etichetta_importo = QLabel("Importo")
        form.addRow(self.etichetta_quantita, self.campo_quantita)
        form.addRow(self.etichetta_prezzo, self.campo_prezzo)
        form.addRow(self.etichetta_importo, self.campo_importo)
        self.etichetta_costi = QLabel("Commissioni e tasse")
        form.addRow(self.etichetta_costi, self.campo_costi)
        form.addRow("Valuta", self.campo_valuta)
        form.addRow("Conto o broker", self.campo_conto)
        form.addRow("Nota", self.campo_nota)
        lay.addLayout(form)
        self.totale = _etichetta("", "sottotitolo")
        lay.addWidget(self.totale)
        self.errore = _etichetta("", "notaErrore")
        lay.addWidget(self.errore)
        pulsanti = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        pulsanti.button(QDialogButtonBox.StandardButton.Ok).setText("Salva")
        pulsanti.button(QDialogButtonBox.StandardButton.Cancel).setText("Annulla")
        pulsanti.accepted.connect(self.conferma)
        pulsanti.rejected.connect(self.reject)
        lay.addWidget(pulsanti)
        for campo in (self.campo_quantita, self.campo_prezzo, self.campo_importo, self.campo_costi):
            campo.textChanged.connect(self._aggiorna_totale)
        self.campo_tipo.currentIndexChanged.connect(self._tipo_cambiato)
        self.campo_valuta.currentIndexChanged.connect(self._aggiorna_totale)
        if esistente:
            self._riempi(esistente)
        elif ticker:
            self.scegli_titolo(ticker)
        self._tipo_cambiato()

    def _riempi(self, e: dict) -> None:
        self.campo_tipo.setCurrentIndex(self.campo_tipo.findData(e["tipo"]))
        d = pd.Timestamp(e["data"])
        self.campo_data.setDate(QDate(d.year, d.month, d.day))
        self.scegli_titolo(e["ticker"])
        for campo, chiave in ((self.campo_quantita, "quantita"), (self.campo_prezzo, "prezzo"),
                              (self.campo_importo, "importo"), (self.campo_costi, "costi")):
            v = e.get(chiave)
            campo.setText("" if v is None or v != v else f"{v:.6f}".rstrip("0").rstrip(".").replace(".", ","))
        self.campo_valuta.setCurrentText(e.get("valuta") or "EUR")
        self.campo_conto.setCurrentText(e.get("conto") or "")
        self.campo_nota.setText(e.get("nota") or "")

    def scegli_titolo(self, ticker: str) -> None:
        i = self.campo_titolo.findData(db.normalizza_ticker(ticker))
        if i >= 0:
            self.campo_titolo.setCurrentIndex(i)
        else:
            self.campo_titolo.setEditText(db.normalizza_ticker(ticker))

    def ticker(self) -> str:
        i = self.campo_titolo.currentIndex()
        testo = self.campo_titolo.currentText().strip()
        if i >= 0 and self.campo_titolo.itemText(i) == testo:
            return self.campo_titolo.itemData(i)
        return db.normalizza_ticker(testo.split("·")[0])

    def _titolo_scelto(self, *_):
        t = self.ticker()
        r = self._strumenti.get(t)
        if r:
            nome = r.get("nome")
            self.campo_nome.setText(nome if isinstance(nome, str) else "")
            # la valuta in cui hai già comprato questo titolo (Trade Republic: euro anche per AAPL), altrimenti
            # quella salvata per lo strumento
            valuta = r.get("valuta") if isinstance(r.get("valuta"), str) else "EUR"
            try:
                fatte = ops.elenco(self.percorso)
                fatte = fatte[(fatte["ticker"] == t) & (fatte["tipo"] != "dividendo")]
                if len(fatte):
                    valuta = fatte["valuta"].iloc[-1]
            except Exception:  # noqa: BLE001 - solo un suggerimento
                pass
            self.campo_valuta.setCurrentText(valuta or "EUR")

    def _tipo_cambiato(self, *_):
        tipo = self.campo_tipo.currentData()
        dividendo = tipo == "dividendo"
        for w in (self.etichetta_quantita, self.campo_quantita, self.etichetta_prezzo, self.campo_prezzo):
            w.setVisible(not dividendo)
        for w in (self.etichetta_importo, self.campo_importo):
            w.setVisible(dividendo)
        self.etichetta_costi.setText("Tasse trattenute" if dividendo else "Commissioni e tasse")
        self._aggiorna_totale()

    def dati(self) -> dict:
        return {"uuid": (self.esistente or {}).get("uuid"), "tipo": self.campo_tipo.currentData(),
                "data": self.campo_data.date().toPython(), "ticker": self.ticker(),
                "nome": self.campo_nome.text().strip(),
                "quantita": _numero(self.campo_quantita.text(), "quantita"),
                "prezzo": _numero(self.campo_prezzo.text(), "prezzo"),
                "importo": _numero(self.campo_importo.text(), "importo"),
                "costi": _numero(self.campo_costi.text(), "importo") or 0.0,
                "valuta": self.campo_valuta.currentText(), "conto": self.campo_conto.currentText().strip(),
                "nota": self.campo_nota.text().strip(), "demo": bool((self.esistente or {}).get("demo"))}

    def _aggiorna_totale(self, *_):
        d = self.dati()
        v = d["valuta"]
        if d["tipo"] == "dividendo":
            if d["importo"]:
                self.totale.setText(f"Netto incassato: {prezzo(d['importo'] - d['costi'])} {v}")
            else:
                self.totale.setText("")
        elif d["quantita"] and d["prezzo"]:
            lordo = d["quantita"] * d["prezzo"]
            totale = lordo + d["costi"] if d["tipo"] != "vendita" else lordo - d["costi"]
            parola = "Incassi" if d["tipo"] == "vendita" else "Spendi"
            self.totale.setText(f"{parola} {prezzo(totale)} {v} ({quantita(d['quantita'])} × {prezzo(d['prezzo'])}"
                                + (f" {'−' if d['tipo'] == 'vendita' else '+'} {prezzo(d['costi'])} di costi)"
                                   if d["costi"] else ")"))
        else:
            self.totale.setText("")
        t = d["ticker"]
        if t and self._strumenti.get(t) and d["tipo"] != "dividendo":
            valuta_q = ops.valuta_quotazione(t, self._strumenti.get(t), v)
            if valuta_q != db.normalizza_valuta(v) and self.totale.text():
                self.totale.setText(self.totale.text() + f"\n{t} è quotato in {valuta_q}: il valore lo converto con il "
                                    f"cambio BCE, quello che hai pagato resta in {v}.")

    def _controlla_numeri(self) -> bool:
        """Numeri non validi → messaggio; numeri ambigui («1.250») → chiede quale intendevi."""
        dividendo = self.campo_tipo.currentData() == "dividendo"
        campi = [("Importo", self.campo_importo, "importo")] if dividendo else \
            [("Quantità", self.campo_quantita, "quantita"), ("Prezzo", self.campo_prezzo, "prezzo")]
        campi.append((self.etichetta_costi.text(), self.campo_costi, "importo"))
        for nome, campo, tipo in campi:
            n = leggi_numero(campo.text(), tipo)
            if n.errore:
                self.errore.setText(f"{nome}: {n.errore}")
                campo.setFocus()
                return False
            if n.ambiguo and n.alternativa is not None:
                scelto = self._scegli_lettura(self, nome, campo.text(), n.valore, n.alternativa)
                if scelto is None:
                    campo.setFocus()
                    return False
                campo.setText(_testo_esatto(scelto))
        return True

    def conferma(self) -> None:
        if not self._controlla_numeri():
            return
        try:
            self.codice = ops.salva(self.dati(), self.percorso)
        except ops.ErroreOperazione as e:
            self.errore.setText(str(e))
            return
        self.accept()


class DialogoImportaOperazioni(QDialog):
    """Anteprima di un file di operazioni: righe valide, righe scartate e conferma."""

    def __init__(self, parent, file: Path, lettura: ops.LetturaFile, percorso=None):
        super().__init__(parent)
        self.percorso = percorso
        self.lettura = lettura
        self.esito: dict | None = None
        self.setWindowTitle("Importa operazioni")
        self.setMinimumWidth(760)
        lay = QVBoxLayout(self)
        n = len(lettura.righe)
        scartate = len(lettura.errori)
        lay.addWidget(_etichetta(f"«{file.name}»: " + ("1 operazione pronta" if n == 1 else f"{n} operazioni pronte")
                                 + ((", 1 riga scartata." if scartate == 1 else f", {scartate} righe scartate.")
                                    if scartate else "."),
                                 "sottotitolo"))
        if getattr(lettura, "avvisi", None):
            self.avvisi = _etichetta("\n".join("• " + a for a in lettura.avvisi), "testoSecondario")
            self.avvisi.setWordWrap(True)
            lay.addWidget(self.avvisi)
        self.anteprima = _tabella(["Data", "Tipo", "Titolo", "Quantità", "Prezzo", "Importo", "Costi", "Valuta",
                                   "Conto"])
        self.anteprima.setRowCount(min(n, 200))
        for i, r in enumerate(lettura.righe[:200]):
            valori = [f"{r['data']:%d/%m/%Y}", ops.TIPI[r["tipo"]], r["ticker"], quantita(r.get("quantita")),
                      prezzo(r.get("prezzo")), prezzo(r.get("importo")), prezzo(r.get("costi")), r["valuta"],
                      r.get("conto") or ""]
            for j, testo in enumerate(valori):
                self.anteprima.setItem(i, j, _cella(testo, a_destra=3 <= j <= 6))
        adatta_altezza(self.anteprima, massimo_righe=10)
        lay.addWidget(self.anteprima)
        if lettura.errori:
            lay.addWidget(_etichetta("Righe scartate (correggile nel file e reimportalo: le operazioni già "
                                     "importate non vengono duplicate):", "notaAttenzione"))
            self.lista_errori = QListWidget()
            self.lista_errori.addItems(lettura.errori)
            self.lista_errori.setMaximumHeight(140)
            lay.addWidget(self.lista_errori)
        lay.addWidget(_etichetta("Le operazioni identiche a quelle già salvate (stessa data, titolo, tipo, quantità "
                                 "e prezzo) vengono saltate.", "testoSecondario"))
        self.errore = _etichetta("", "notaErrore")
        lay.addWidget(self.errore)
        pulsanti = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.pulsante_ok = pulsanti.button(QDialogButtonBox.StandardButton.Ok)
        self.pulsante_ok.setText(f"Importa {n} operazioni")
        self.pulsante_ok.setEnabled(n > 0)
        pulsanti.button(QDialogButtonBox.StandardButton.Cancel).setText("Annulla")
        pulsanti.accepted.connect(self.conferma)
        pulsanti.rejected.connect(self.reject)
        lay.addWidget(pulsanti)

    def conferma(self) -> None:
        try:
            self.esito = ops.importa(self.lettura.righe, self.percorso)
        except ops.ErroreOperazione as e:
            self.errore.setText(f"Non importo niente: {e}")
            return
        self.accept()


class DialogoTitolo(QDialog):
    """Scelte di un titolo: nome, piano di accumulo e percentuale di stop."""

    def __init__(self, parent, riga: dict, percorso=None):
        super().__init__(parent)
        self.percorso = percorso
        self.ticker = riga["ticker"]
        self.setWindowTitle(f"Impostazioni di {self.ticker}")
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.campo_nome = QLineEdit(riga.get("nome") or "")
        self.casella_piano = QCheckBox("È un piano di accumulo (PAC)")
        self.casella_piano.setChecked(bool(riga.get("piano")))
        self.campo_stop = QDoubleSpinBox()
        self.campo_stop.setRange(1, 90)
        self.campo_stop.setDecimals(1)
        self.campo_stop.setSuffix(" %")
        self.campo_stop.setValue(float(riga.get("stop_pct") or db.STOP_PREDEFINITO))
        self.campo_modo = QComboBox()
        for codice, testo in (("fisso", "Fisso, sotto il mio prezzo medio"),
                              ("massimo", "Sale col massimo raggiunto"),
                              ("manuale", "Il prezzo del mio ordine sul broker")):
            self.campo_modo.addItem(testo, codice)
        modo = riga.get("modo_stop") or db.MODO_STOP_PREDEFINITO
        self.campo_modo.setCurrentIndex(max(0, self.campo_modo.findData(modo)))
        self.campo_prezzo_stop = QLineEdit()
        self.campo_prezzo_stop.setPlaceholderText("es. 85,50")
        prezzo_stop = riga.get("prezzo_stop")
        if prezzo_stop is not None and prezzo_stop == prezzo_stop:
            self.campo_prezzo_stop.setText(_testo_esatto(float(prezzo_stop)))
        # il prezzo dell'ordine si scrive nella valuta in cui compri (Trade Republic: euro anche per AAPL)
        valuta_op = str(riga.get("valuta_operazioni") or riga.get("valuta") or "EUR").split("/")[0]
        valuta_salvata = riga.get("valuta_stop") if isinstance(riga.get("valuta_stop"), str) else None
        self.valuta_stop = valuta_salvata or valuta_op
        self.etichetta_prezzo_stop = QLabel(f"Prezzo dell'ordine ({self.valuta_stop})")
        self._riga = riga
        self._avvisato_stop = False
        self.etichetta_percentuale = QLabel("Distanza dello stop")
        form.addRow("Nome", self.campo_nome)
        form.addRow("", self.casella_piano)
        form.addRow("Stop", self.campo_modo)
        form.addRow(self.etichetta_percentuale, self.campo_stop)
        form.addRow(self.etichetta_prezzo_stop, self.campo_prezzo_stop)
        lay.addLayout(form)
        self.spiegazione = _etichetta("", "testoSecondario")
        lay.addWidget(self.spiegazione)
        self.errore = _etichetta("", "notaErrore")
        lay.addWidget(self.errore)
        self.campo_modo.currentIndexChanged.connect(self._modo_cambiato)
        self._modo_cambiato()
        pulsanti = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        pulsanti.button(QDialogButtonBox.StandardButton.Ok).setText("Salva")
        pulsanti.button(QDialogButtonBox.StandardButton.Cancel).setText("Annulla")
        pulsanti.accepted.connect(self.conferma)
        pulsanti.rejected.connect(self.reject)
        lay.addWidget(pulsanti)

    def _prezzo_attuale_in(self, valuta: str) -> float | None:
        """Il prezzo di oggi del titolo nella valuta dello stop (per accorgersi di uno stop sopra il prezzo)."""
        r = self._riga
        try:
            if valuta == r.get("valuta") and r.get("prezzo"):
                return float(r["prezzo"])
            if valuta == "EUR" and r.get("valore_eur") and r.get("quantita"):
                return float(r["valore_eur"]) / float(r["quantita"])
        except (TypeError, ValueError):
            return None
        return None

    def _modo_cambiato(self, *_) -> None:
        modo = self.campo_modo.currentData()
        manuale = modo == "manuale"
        for w in (self.etichetta_prezzo_stop, self.campo_prezzo_stop):
            w.setVisible(manuale)
        for w in (self.etichetta_percentuale, self.campo_stop):
            w.setVisible(not manuale)
        self.spiegazione.setText({
            "fisso": "Lo stop resta fermo sotto il tuo prezzo medio (es. −15%), come un normale ordine di stop "
                     "sul broker.",
            "massimo": "Lo stop sale quando il titolo sale: si calcola dal prezzo più alto tra il tuo prezzo medio e "
                       "il massimo raggiunto dopo il primo acquisto (stop «a inseguimento»).",
            "manuale": "Scrivi il prezzo esatto dell'ordine di stop che hai sul broker: l'app ti avvisa quando il "
                       "prezzo ci si avvicina.",
        }[modo] + " In un piano di accumulo la soglia serve solo come avviso. L'app non esegue ordini.")

    def conferma(self) -> None:
        modo = self.campo_modo.currentData()
        prezzo_stop = None
        if modo == "manuale":
            testo = self.campo_prezzo_stop.text()
            n = leggi_numero(testo, "prezzo")
            if not n.valido or n.valore <= 0:
                self.errore.setText(n.errore or "Scrivi il prezzo dell'ordine di stop, per esempio 85,50.")
                return
            prezzo_stop = float(n.valore)
            if n.ambiguo and n.alternativa is not None:
                scelto = _scegli_lettura(self, "Prezzo dell'ordine", testo, n.valore, n.alternativa) \
                    if not hasattr(self, "_scegli_lettura") else self._scegli_lettura(
                        self, "Prezzo dell'ordine", testo, n.valore, n.alternativa)
                if scelto is None:
                    return
                prezzo_stop = float(scelto)
                self.campo_prezzo_stop.setText(_testo_esatto(prezzo_stop))
            attuale = self._prezzo_attuale_in(self.valuta_stop)
            if attuale and prezzo_stop >= attuale and not self._avvisato_stop:
                self._avvisato_stop = True
                self.errore.setText(f"Lo stop ({_testo_esatto(prezzo_stop)} {self.valuta_stop}) è sopra il prezzo di "
                                    f"oggi ({prezzo(attuale)} {self.valuta_stop}): scatterebbe subito. "
                                    "Premi di nuovo Salva per confermare.")
                return
        try:
            ops.imposta_titolo(self.ticker, stop_pct=self.campo_stop.value(), piano=self.casella_piano.isChecked(),
                               nome=self.campo_nome.text(), percorso=self.percorso, modo_stop=modo,
                               prezzo_stop=prezzo_stop, valuta_stop=self.valuta_stop)
        except ops.ErroreOperazione as e:
            self.errore.setText(str(e))
            return
        self.accept()


# ======================================================================= pagina

class PaginaPortafoglio(PaginaBase):
    avviso = Signal(str)
    datiCambiati = Signal()
    apriAnalisi = Signal(str)
    avvisiCambiati = Signal()
    provaStop = Signal(str)

    def __init__(self, preferenze, dialoghi):
        super().__init__()
        self.preferenze = preferenze
        self.dialoghi = dialoghi
        self._tema: Tema = tema_iniziale()
        self.valutazione: ops.Valutazione | None = None
        self.serie = pd.DataFrame()
        self._operazioni = pd.DataFrame()
        self._costruisci()
        self.aggiorna()

    # ------------------------------------------------------------- struttura
    def _costruisci(self) -> None:
        pulsanti_testa = QWidget()
        testa = QHBoxLayout(pulsanti_testa)
        testa.setContentsMargins(0, 0, 0, 0)
        self.pulsante_aggiungi = QPushButton("Aggiungi operazione…")
        self.pulsante_aggiungi.setObjectName("principale")
        self.pulsante_aggiungi.clicked.connect(lambda: self.aggiungi_operazione())
        self.pulsante_importa = QPushButton("Importa da file…")
        self.pulsante_importa.clicked.connect(self.importa_file)
        self.pulsante_modello = QPushButton("Scarica il modello")
        self.pulsante_modello.setToolTip("Un file CSV d'esempio con le colonne giuste, da aprire con Excel.")
        self.pulsante_modello.clicked.connect(self.salva_modello)
        self.pulsante_demo = QPushButton("Prova con dati dimostrativi")
        self.pulsante_demo.clicked.connect(self.alterna_demo)
        for b in (self.pulsante_aggiungi, self.pulsante_importa, self.pulsante_modello, self.pulsante_demo):
            testa.addWidget(b)
        # con la finestra stretta o il testo grande i pulsanti vanno sotto il titolo invece di uscire a destra
        self.testa = DueParti(_etichetta("Portafoglio", "titoloPagina"), pulsanti_testa, 12)
        self.corpo.addWidget(self.testa)

        self.banda_demo = QFrame()
        self.banda_demo.setObjectName("bandaDemo")
        b = QHBoxLayout(self.banda_demo)
        b.setContentsMargins(14, 10, 14, 10)
        chip = QLabel("DEMO")
        chip.setObjectName("etichettaDemo")
        b.addWidget(chip)
        b.addWidget(_etichetta("Ci sono dati dimostrativi: titoli e operazioni inventati, segnati con DEMO. I tuoi "
                               "dati veri non vengono toccati e restano quando li cancelli.", None), 1)
        self.pulsante_cancella_demo = QPushButton("Cancella dati dimostrativi")
        self.pulsante_cancella_demo.clicked.connect(self.cancella_demo)
        b.addWidget(self.pulsante_cancella_demo)
        self.corpo.addWidget(self.banda_demo)

        # stato vuoto
        self.vuoto, v = _riquadro()
        v.addWidget(_etichetta("Il portafoglio è vuoto", "titoloRiquadro"))
        v.addWidget(_etichetta(
            "Inserisci le tue operazioni (acquisti, vendite, dividendi) una alla volta o da un file CSV o Excel: "
            "l'app calcola da sola quantità, prezzo medio, guadagni e andamento. Se hai titoli di cui non "
            "ricordi la data d'acquisto, usa il tipo «Già posseduto». Vuoi prima vedere come funziona? "
            "Prova i dati dimostrativi: si cancellano con un clic.", "testoSecondario"))
        r = QHBoxLayout()
        primo = QPushButton("Aggiungi la prima operazione")
        primo.setObjectName("principale")
        primo.clicked.connect(lambda: self.aggiungi_operazione())
        prova = QPushButton("Prova con dati dimostrativi")
        prova.clicked.connect(self.crea_demo)
        r.addWidget(primo)
        r.addWidget(prova)
        r.addStretch(1)
        v.addLayout(r)
        self.corpo.addWidget(self.vuoto)

        self.contenuto = QWidget()
        c = QVBoxLayout(self.contenuto)
        c.setContentsMargins(0, 0, 0, 0)
        c.setSpacing(14)
        f1, self.valore_totale, self.sotto_totale = riquadro_numero("Valore attuale")
        f2, self.valore_guadagno, self.sotto_guadagno = riquadro_numero("Guadagno totale")
        f3, self.valore_oggi, self.sotto_oggi = riquadro_numero("Oggi")
        f4, self.valore_periodo, self.sotto_periodo = riquadro_numero("Rendimento dei titoli nel periodo")
        f4.setToolTip("Quanto sono andati i titoli che hai scelto nel periodo, senza contare quando e quanto hai "
                      "versato (rendimento «ponderato per il tempo»): serve a confrontarli con un indice.")
        f2.setToolTip("Valore attuale + vendite e dividendi incassati − soldi versati negli acquisti.")
        self.netto_guadagno = _etichetta("", "testoSecondario")
        self.netto_guadagno.setTextFormat(Qt.TextFormat.RichText)
        f2.layout().addWidget(self.netto_guadagno)
        f4.setToolTip("Rendimento ponderato per il tempo: non conta i soldi aggiunti o tolti nel periodo.")
        # quattro schede in riga; con importi lunghi, testo grande o finestra stretta diventano 2 + 2
        self.schede_numeri = GrigliaAdattabile([f1, f2, f3, f4], colonne=4, spazio=14)
        c.addWidget(self.schede_numeri)
        self.note = _etichetta("", "notaAttenzione")
        c.addWidget(self.note)

        # andamento
        riquadro, g = _riquadro()
        g.addWidget(_etichetta("Andamento", "titoloRiquadro"))
        self.selettore = SelettorePeriodo(str(self.preferenze.valore("portafoglio/periodo", "MAX")))
        self.selettore.periodoCambiato.connect(self._periodo_cambiato)
        g.addWidget(self.selettore)
        opzioni = QHBoxLayout()
        opzioni.addWidget(QLabel("Mostra"))
        self.vista = QComboBox()
        for k, testo in VISTE.items():
            self.vista.addItem(testo, k)
        self.vista.setCurrentIndex(max(0, self.vista.findData(self.preferenze.valore("portafoglio/vista", "valore"))))
        self.vista.currentIndexChanged.connect(self._vista_cambiata)
        opzioni.addWidget(self.vista)
        self.etichetta_confronto = QLabel("Confronta con")
        opzioni.addWidget(self.etichetta_confronto)
        self.confronto = QComboBox()
        self.confronto.setMinimumWidth(260)
        self.confronto.currentIndexChanged.connect(lambda *_: self.aggiorna_grafico())
        opzioni.addWidget(self.confronto)
        opzioni.addStretch(1)
        g.addLayout(opzioni)
        self.spiegazione = _etichetta("", "testoSecondario")
        g.addWidget(self.spiegazione)
        self.grafico = GraficoSemplice()
        self.grafico.setMinimumHeight(340)
        g.addWidget(self.grafico)
        c.addWidget(riquadro)

        # posizioni
        riquadro, p = _riquadro()
        p.addWidget(_etichetta("Posizioni", "titoloRiquadro"))
        self.tabella = _tabella(["Titolo", "Quantità", "Prezzo medio", "Prezzo", "Valore", "Guadagno", "Guadagno %",
                                 "Oggi", "Peso", "Stop"])
        senza_scorrimento_laterale(self.tabella, 0)
        # nomi leggibili anche con il testo grande: si nascondono prima Peso, Oggi, Prezzo medio (sono anche altrove)
        self.avviso_colonne = _etichetta("", "testoSecondario")
        self.avviso_colonne.setVisible(False)
        # se non basta, anche Quantità e poi Guadagno % (sono nel dettaglio del titolo)
        proteggi_colonna(self.tabella, 0, 180, [8, 7, 2, 1, 6], self.avviso_colonne)
        self.tabella.itemSelectionChanged.connect(self._selezione_posizione)
        self.tabella.cellDoubleClicked.connect(lambda *_: self.apri_in_analisi())
        p.addWidget(self.tabella)
        p.addWidget(self.avviso_colonne)
        self.pulsante_titolo = QPushButton("Stop e impostazioni…")
        self.pulsante_titolo.clicked.connect(self.imposta_titolo)
        self.pulsante_analisi = QPushButton("Vedi in Analisi")
        self.pulsante_analisi.clicked.connect(self.apri_in_analisi)
        # testi brevi: con il testo grande e la finestra stretta i cinque pulsanti devono stare in una riga
        self.pulsante_operazione_titolo = QPushButton("Nuova operazione…")
        self.pulsante_operazione_titolo.setToolTip("Nuova operazione su questo titolo")
        self.pulsante_operazione_titolo.clicked.connect(
            lambda: self.aggiungi_operazione(self.titolo_selezionato()))
        self.pulsante_avviso_titolo = QPushButton("Avviso…")
        self.pulsante_avviso_titolo.setToolTip("Crea un avviso su questo titolo")
        self.pulsante_avviso_titolo.clicked.connect(lambda: self.avvisi.nuovo(self.titolo_selezionato(), self))
        self.pulsante_prova_stop = QPushButton("Prova lo stop…")
        self.pulsante_prova_stop.setToolTip("Prova lo stop sullo storico dei prezzi")
        self.pulsante_prova_stop.clicked.connect(lambda: self.provaStop.emit(self.titolo_selezionato() or ""))
        # due gruppi: se non stanno in una riga (finestra stretta, testo grande) il secondo va sotto
        gruppi = []
        for pulsanti in ((self.pulsante_titolo, self.pulsante_analisi),
                         (self.pulsante_operazione_titolo, self.pulsante_avviso_titolo, self.pulsante_prova_stop)):
            g = QWidget()
            lg = QHBoxLayout(g)
            lg.setContentsMargins(0, 0, 0, 0)
            for w in pulsanti:
                lg.addWidget(w)
            gruppi.append(g)
        self.pulsanti_posizione = DueParti(*gruppi, spazio=6, a_destra=False)
        p.addWidget(self.pulsanti_posizione)
        self.chiuse = _etichetta("", "testoSecondario")
        p.addWidget(self.chiuse)
        c.addWidget(riquadro)

        # migliori e peggiori (spostati qui dalla Panoramica)
        riquadro, mp = _riquadro()
        mp.addWidget(_etichetta("Migliori e peggiori", "titoloRiquadro"))
        griglia = QGridLayout()
        griglia.setHorizontalSpacing(16)
        griglia.setVerticalSpacing(6)
        self.voci_mp: dict[str, QLabel] = {}
        for i, (chiave, titolo) in enumerate((("migliore", "Migliore dall'acquisto"),
                                             ("peggiore", "Peggiore dall'acquisto"),
                                             ("oggi_migliore", "Migliore di oggi"),
                                             ("oggi_peggiore", "Peggiore di oggi"))):
            griglia.addWidget(_etichetta(titolo, "testoSecondario"), i // 2, (i % 2) * 2)
            v = _etichetta("—")
            self.voci_mp[chiave] = v
            griglia.addWidget(v, i // 2, (i % 2) * 2 + 1)
        griglia.setColumnStretch(1, 1)
        griglia.setColumnStretch(3, 1)
        mp.addLayout(griglia)
        c.addWidget(riquadro)

        # ripartizione
        riquadro, rp = _riquadro()
        testa_r = QHBoxLayout()
        testa_r.addWidget(_etichetta("Ripartizione", "titoloRiquadro"))
        testa_r.addStretch(1)
        testa_r.addWidget(QLabel("per"))
        self.scelta_ripartizione = QComboBox()
        for k, testo in RIPARTIZIONI.items():
            self.scelta_ripartizione.addItem(testo, k)
        self.scelta_ripartizione.currentIndexChanged.connect(lambda *_: self.aggiorna_ripartizione())
        testa_r.addWidget(self.scelta_ripartizione)
        rp.addLayout(testa_r)
        self.barre = BarreRipartizione()
        rp.addWidget(self.barre)
        c.addWidget(riquadro)

        # operazioni
        riquadro, o = _riquadro()
        testa_o = QHBoxLayout()
        testa_o.addWidget(_etichetta("Operazioni", "titoloRiquadro"))
        testa_o.addStretch(1)
        testa_o.addWidget(QLabel("Titolo"))
        self.filtro = QComboBox()
        self.filtro.setMinimumWidth(180)
        self.filtro.currentIndexChanged.connect(lambda *_: self.aggiorna_operazioni())
        testa_o.addWidget(self.filtro)
        o.addLayout(testa_o)
        self.tabella_operazioni = _tabella(["Data", "Tipo", "Titolo", "Quantità", "Prezzo", "Importo",
                                            "Commissioni e tasse", "Conto", "Nota"])
        senza_scorrimento_laterale(self.tabella_operazioni, 8)
        self.tabella_operazioni.cellDoubleClicked.connect(lambda *_: self.modifica_operazione())
        o.addWidget(self.tabella_operazioni)
        r = QHBoxLayout()
        self.pulsante_modifica = QPushButton("Modifica…")
        self.pulsante_modifica.clicked.connect(self.modifica_operazione)
        self.pulsante_elimina = QPushButton("Elimina")
        self.pulsante_elimina.clicked.connect(self.elimina_operazione)
        r.addWidget(self.pulsante_modifica)
        r.addWidget(self.pulsante_elimina)
        r.addStretch(1)
        o.addLayout(r)
        c.addWidget(riquadro)
        c.addWidget(_etichetta("Calcoli con il prezzo medio ponderato; importi in euro al cambio BCE del giorno. "
                               "Non è consulenza finanziaria e l'app non esegue ordini.", "testoSecondario"))
        self.corpo.addWidget(self.contenuto)
        from .avvisi_ui import RiquadroAvvisi
        self.avvisi = RiquadroAvvisi(self.dialoghi, lambda d: self._esegui(d))
        self.avvisi.cambiati.connect(self.avvisiCambiati.emit)
        self.avvisi.messaggio.connect(self.avviso.emit)
        self.corpo.addWidget(self.avvisi.riquadro)
        self.corpo.addStretch(1)

    def applica_tema(self, t: Tema) -> None:
        self._tema = t
        self.grafico.applica_tema(t)
        self.barre.applica_tema(t)
        # stesso tema e stessa dimensione del testo, dati già disegnati: niente da rifare
        if getattr(self, "_tema_dati", None) != (t, base_testo()):
            self.aggiorna()

    # ---------------------------------------------------------- aggiornamento
    def aggiorna(self) -> None:
        """Ricalcola tutto dalle operazioni e dai prezzi salvati."""
        self._tema_dati = (self._tema, base_testo())   # i dati sono disegnati con questo tema e questo testo
        self.valutazione = ops.valuta()
        self._operazioni = ops.elenco()
        self.serie = ops.serie_valore()
        demo = ops.ha_demo()
        vuoto = len(self._operazioni) == 0
        self.vuoto.setVisible(vuoto)
        self.contenuto.setVisible(not vuoto)
        self.banda_demo.setVisible(demo)
        if hasattr(self, "avvisi"):
            t = self._tema
            self.avvisi.imposta_colori(t.verde, t.giallo, t.testo_secondario)
            self.avvisi.aggiorna()
        self.pulsante_demo.setText("Cancella dati dimostrativi" if demo else "Prova con dati dimostrativi")
        self.pulsante_demo.setVisible(not vuoto and not demo)  # con la DEMO c'è il pulsante nella banda gialla
        if vuoto:
            return
        self.aggiorna_numeri()
        self._riempi_confronto()
        primo = self.serie.index[0].date() if len(self.serie) else None
        ultimo = self.serie.index[-1].date() if len(self.serie) else None
        self.selettore.imposta_limiti(primo, ultimo)
        self.aggiorna_grafico()
        self.aggiorna_posizioni()
        self.aggiorna_ripartizione()
        self.mostra_migliori_peggiori()
        self._riempi_filtro()
        self.aggiorna_operazioni()

    def aggiorna_numeri(self) -> None:
        v = self.valutazione
        t = v.totali
        parziale = t.get("parziale")
        self.valore_totale.setText(euro(t["valore"]) + (" *" if parziale else ""))
        if t.get("ora_prezzi"):   # seduta in corso: prezzi di Yahoo con ritardo di circa 15 minuti
            altri = sum(1 for r in v.posizioni.to_dict("records")
                        if not (isinstance(r["ora_prezzo"], str) and r["ora_prezzo"]) and not r["prezzo_da_operazione"])
            di_oggi = str(t["ora_prezzi"]).endswith("di oggi")
            quando = (f" · prezzi {t['ora_prezzi']} ({intraday.RITARDO if di_oggi else 'provvisori'})"
                      + (f"; {altri} all'ultima chiusura scaricata" if altri else ""))
        else:
            quando = f" · prezzi al {t['ultimo_giorno']:%d/%m/%Y}" if t["ultimo_giorno"] else ""
        if t.get("esclusi"):
            nota = f"* parziale: esclusi {', '.join(t['esclusi'])} (manca il cambio)"
        elif t.get("dividendi_esclusi"):
            nota = f"* parziale: dividendi di {', '.join(t['dividendi_esclusi'])} esclusi (manca il cambio)"
        else:
            nota = f"{t['posizioni']} titoli{quando}"
        self.sotto_totale.setText(nota)
        self.valore_guadagno.setText(euro(t["guadagno_totale"], segno=True))
        colora(self.valore_guadagno, t["guadagno_totale"], self._tema)
        if parziale:
            self.valore_guadagno.setText(self.valore_guadagno.text() + " *")
        personale = ops.rendimento_personale(v)
        tuo = (f"il tuo rendimento: {pct(personale)} l'anno" if personale is not None
               else f"{pct(t['guadagno_totale_pct'])} su {euro(t['versato'], 0)} acquistati")
        self.sotto_guadagno.setText(f"{tuo} · dividendi {euro(t['dividendi'], 0)}")
        self.sotto_guadagno.setToolTip(
            "Il tuo rendimento annuo tiene conto di quando e quanto hai versato (tasso interno di rendimento): "
            "è il numero da guardare per un piano di accumulo. Compare dopo almeno un anno di operazioni. "
            f"In totale hai acquistato titoli per {euro(t['versato'], 0)}.")
        self.aggiorna_netto()
        self.valore_oggi.setText(euro(t["oggi"], segno=True) if t["oggi"] is not None else "—")
        colora(self.valore_oggi, t["oggi"], self._tema)
        self.sotto_oggi.setText(f"{pct(t['oggi_pct'], decimali=2)} rispetto alla chiusura precedente"
                                if t["oggi_pct"] is not None else "nessun prezzo del giorno prima")
        note = []
        if v.senza_prezzi:
            note.append("Senza storico dei prezzi (uso il prezzo dell'ultima operazione): " + ", ".join(v.senza_prezzi)
                        + ". Aggiungili nella pagina Dati per avere valori aggiornati.")
        if v.senza_cambio:
            note.append("Manca il cambio BCE per " + ", ".join(v.senza_cambio)
                        + ": quei titoli restano fuori dai totali finché non premi «Aggiorna dati» (mai contati 1:1).")
        if t.get("in_pence"):
            note.append("I prezzi di " + ", ".join(t["in_pence"]) + " erano salvati in pence (centesimi di sterlina): "
                        "li ho riportati in sterline.")
        vecchi = t.get("cambi_vecchi") or {}
        if vecchi:
            note.append("Cambi non aggiornati: " + ", ".join(f"{k} del {d:%d/%m/%Y}" for k, d in sorted(vecchi.items()))
                        + " (uso l'ultimo disponibile).")
        self.note.setText(" ".join(note))
        self.note.setVisible(bool(note))

    def calcola_netto(self) -> dict:
        """Se vendessi oggi tutte le posizioni aperte: commissioni di vendita e tasse sui guadagni, titolo per
        titolo (senza compensare le perdite), secondo Impostazioni → Tasse e commissioni."""
        regole = self.preferenze.regole_fiscali
        pos = self.valutazione.posizioni
        commissioni = tasse = 0.0
        for r in pos.itertuples():
            stato = bool(self.preferenze.valore(f"fiscale/stato/{r.ticker}", ""))
            if not (r.valore_eur == r.valore_eur and r.costo_eur == r.costo_eur):   # senza cambio: fuori dal calcolo
                continue
            x = fiscale.netto_se_vendessi(float(r.valore_eur), float(r.costo_eur), regole, titoli_stato=stato)
            commissioni += x["commissione"]
            tasse += x["tassa"]
        # solo le posizioni aperte: su vendite e dividendi già incassati il broker ha già trattenuto le tasse
        lordo = self.valutazione.totali["guadagno_aperto"]
        return {"commissioni": commissioni, "tasse": tasse, "netto": lordo - commissioni - tasse, "lordo": lordo}

    def aggiorna_netto(self) -> None:
        if not len(self.valutazione.posizioni):
            self.netto_guadagno.setText("")
            return
        n = self.calcola_netto()
        colore = self._tema.verde if n["netto"] > 0.005 else self._tema.rosso if n["netto"] < -0.005 else self._tema.testo
        self.netto_guadagno.setText(f"Netto delle posizioni aperte se vendessi oggi: <b style='color:{colore}'>"
                                    f"{euro(n['netto'], segno=True)}</b>")
        self.netto_guadagno.setToolTip(
            f"Guadagno delle posizioni aperte {euro(n['lordo'], segno=True)}, meno commissioni di vendita "
            f"{euro(n['commissioni'])} e tasse sui guadagni {euro(n['tasse'])}, titolo per titolo, senza compensare "
            "le perdite.\nVendite e dividendi già incassati non sono compresi: su quelli il broker ha già trattenuto "
            "le tasse.\nLe commissioni già pagate sono comprese nei costi; il bollo, "
            "addebitato ogni anno dalla banca, non è incluso.\nRegole in Impostazioni → Tasse e commissioni.")

    def _periodo_cambiato(self, *_):
        self.preferenze.scrivi("portafoglio/periodo", self.selettore.chiave or "")
        self.aggiorna_grafico()

    def _vista_cambiata(self, *_):
        self.preferenze.scrivi("portafoglio/vista", self.vista.currentData())
        self.aggiorna_grafico()

    def _riempi_confronto(self) -> None:
        attuale = self.confronto.currentData()
        self.confronto.blockSignals(True)
        self.confronto.clear()
        self.confronto.addItem("— nessuno —", None)
        posseduti = set(self.valutazione.posizioni["ticker"])
        for r in db.carica_strumenti().to_dict("records"):
            if r.get("giorni") and r["ticker"] not in posseduti:
                self.confronto.addItem(f"{r['ticker']}  ·  {r['nome']}" if r.get("nome") else r["ticker"], r["ticker"])
        i = self.confronto.findData(attuale)
        self.confronto.setCurrentIndex(max(0, i))
        self.confronto.blockSignals(False)

    def serie_nel_periodo(self) -> pd.DataFrame:
        s = self.serie
        if len(s) == 0 or self.selettore.inizio is None:
            return s
        return calcoli.taglia(s, self.selettore.inizio, self.selettore.fine)

    def aggiorna_grafico(self) -> None:
        vista = self.vista.currentData()
        self.spiegazione.setText(SPIEGAZIONI_VISTE[vista])
        self.etichetta_confronto.setVisible(vista == "indice")
        self.confronto.setVisible(vista == "indice")
        s = self.serie_nel_periodo()
        # rendimento nel periodo
        if len(s) >= 2:
            ind = s["indice"]
            r = float(ind.iloc[-1] / ind.iloc[0] - 1) if ind.iloc[0] > 0 else None
            prima = self.serie["guadagno"].loc[:s.index[0]]
            base = float(prima.iloc[-2]) if len(prima) >= 2 else 0.0
            g = float(s["guadagno"].iloc[-1]) - base
            self.valore_periodo.setText(pct(r))
            colora(self.valore_periodo, r, self._tema)
            anni = (s.index[-1] - s.index[0]).days / 365.25
            annuo = f" ({pct((1 + r) ** (1 / anni) - 1)} l'anno)" if r is not None and anni >= 1 and r > -1 else ""
            # niente euro qui: l'andamento dei titoli e i tuoi guadagni in euro sono due cose diverse (con un piano
            # di accumulo i titoli possono salire mentre i tuoi soldi perdono, se hai comprato di più in alto)
            self.sotto_periodo.setText(f"come sono andati i titoli{annuo}, dal {s.index[0]:%d/%m/%Y} al "
                                       f"{s.index[-1]:%d/%m/%Y} · i tuoi soldi nel periodo: {euro(g, 0, segno=True)}")
        else:
            self.valore_periodo.setText("—")
            self.sotto_periodo.setText("periodo troppo breve")
        self.grafico.pulisci()
        if len(s) == 0:
            return
        if vista == "valore":
            self.grafico.linee([{"nome": "Valore", "date": s.index, "valori": s["valore"].to_numpy()},
                                {"nome": "Soldi versati (netti)", "date": s.index, "valori": s["versato"].to_numpy()}],
                               scala_minima=True)
            self.grafico.getPlotItem().setLabel("left", "euro")
        elif vista == "guadagno":
            self.grafico.linee([{"nome": "Guadagno totale", "date": s.index, "valori": s["guadagno"].to_numpy()}],
                               tipo="area")
            self.grafico.getPlotItem().setLabel("left", "euro")
        elif vista == "indice":
            tracce = [{"nome": "Il tuo portafoglio", "date": s.index,
                       "valori": (s["indice"] / s["indice"].iloc[0] * 100).to_numpy()}]
            t = self.confronto.currentData()
            if t:
                p = calcoli.taglia(db.carica_prezzi(t), s.index[0], s.index[-1])
                p = p[p > 0]
                if len(p) >= 2:
                    tracce.append({"nome": t, "date": p.index, "valori": (p / p.iloc[0] * 100).to_numpy()})
            self.grafico.linee(tracce)
            self.grafico.getPlotItem().setLabel("left", "da 100")
        else:
            self.grafico.perdita(calcoli.perdita_dal_massimo(s["indice"]))

    def aggiorna_posizioni(self) -> None:
        t = self._tema
        pos = self.valutazione.posizioni
        self.tabella.setRowCount(len(pos))
        colori_stop = {"stop": t.rosso, "vicino": t.giallo, "avviso": t.giallo, "ok": t.verde}
        lato = int(round(base_testo() * 2.9))
        self.tabella.setIconSize(QSize(lato, lato))
        self.tabella.setFont(QApplication.font())   # all'avvio come dopo un cambio a caldo
        grassetto = QFont(QApplication.font())
        grassetto.setWeight(QFont.Weight.DemiBold)
        for i, r in enumerate(pos.to_dict("records")):
            if not isinstance(r.get("nome"), str):   # ISIN senza nome: pandas lo trasforma in NaN
                r["nome"] = None
            nome = r["nome"] or r["ticker"]
            # il simbolo prima del nome: se la colonna si stringe si accorcia il nome, non il simbolo
            titolo = f"{r['ticker']} · {nome}" if r["nome"] else r["ticker"]
            if r["demo"] and not str(r["ticker"]).upper().startswith("DEMO"):
                titolo = "DEMO · " + titolo
            g_col = t.verde if (r["guadagno_eur"] or 0) > 0 else t.rosso if (r["guadagno_eur"] or 0) < 0 else None
            o_v = round(r["oggi_eur"] or 0, 2)   # «−0,00 €» non è una perdita
            o_col = t.verde if o_v > 0 else t.rosso if o_v < 0 else None
            if r["piano"]:
                stop = "piano di accumulo" if r["codice_stop"] == "ok" else "sotto soglia"
            elif r["livello_stop"] is None:
                stop = "—"
            else:
                stop = {"stop": "raggiunto", "vicino": "vicino", "ok": "ok"}.get(r["codice_stop"], "—")
                stop += f" · {prezzo(r['livello_stop'])}"
            suggerimento_prezzo = ("Prezzo dell'ultima operazione: manca lo storico dei prezzi."
                                   if r["prezzo_da_operazione"]
                                   else f"Prezzo {r['ora_prezzo']} ({intraday.RITARDO})"
                                   if isinstance(r.get("ora_prezzo"), str) and r["ora_prezzo"]
                                   else f"Chiusura del {r['data_prezzo']:%d/%m/%Y}")
            celle = [
                _cella(titolo, suggerimento=f"{titolo}\nPrimo acquisto: {r['primo']:%d/%m/%Y}" if r["primo"] else titolo),
                _cella(quantita(r["quantita"]), a_destra=True),
                _cella(f"{prezzo(r['prezzo_medio'])} {r['valuta']}", a_destra=True),
                _cella(f"{prezzo(r['prezzo'])} {r['valuta']}" + (" *" if r["prezzo_da_operazione"] else ""),
                       a_destra=True, suggerimento=suggerimento_prezzo),
                _cella(euro(r["valore_eur"]), a_destra=True),
                _cella(euro(r["guadagno_eur"], segno=True), g_col, a_destra=True),
                _cella(pct(r["guadagno_pct"]), g_col, a_destra=True),
                _cella(pct(r["oggi_pct"]) if r["oggi_pct"] is not None else "—", o_col, a_destra=True),
                _cella(pct(r["peso"], segno=False), a_destra=True),
                _cella(stop, colori_stop.get(r["codice_stop"]), suggerimento=r["stato_stop"]
                       + (f" (stop {r['stop_pct']:.0f}% sotto il massimo)" if not r["piano"] else "")),
            ]
            tipo = {"ETF e fondi": "ETF", "Obbligazioni": "ETF", "Materie prime": "ETC"}.get(r.get("categoria"))
            celle[0].setIcon(QIcon(icona_simbolo(r["ticker"], r["nome"], tipo, t, lato, max_lettere=2)))
            celle[0].setFont(grassetto)
            celle[0].setToolTip(f"{r['ticker']} · {r['nome'] or ''}\n"
                                f"{settori.spiegazione(settori.gruppo(r['ticker'], tipo, r['nome']))}")
            for j, cella in enumerate(celle):
                if j == 0:
                    cella.setData(Qt.ItemDataRole.UserRole, r["ticker"])
                self.tabella.setItem(i, j, cella)
        adatta_altezza(self.tabella, massimo_righe=15)
        if len(pos):
            self.tabella.selectRow(0)
        self._selezione_posizione()
        chiuse = self.valutazione.chiuse
        if len(chiuse):
            parti = [f"{r['nome'] or r['ticker']} {euro(r['realizzato_eur'] + r['dividendi_eur'], 0, segno=True)}"
                     for r in chiuse.to_dict("records")]
            self.chiuse.setText("Titoli venduti del tutto (guadagno realizzato e dividendi): " + ", ".join(parti) + ".")
        self.chiuse.setVisible(bool(len(chiuse)))
        # contenuto nuovo: ricalcola subito quali colonne stanno (stesso risultato che all'avvio)
        QTimer.singleShot(0, self.tabella._protezione_colonna, self.tabella._protezione_colonna.sistema)

    def titolo_selezionato(self) -> str | None:
        righe = self.tabella.selectionModel().selectedRows() if self.tabella.selectionModel() else []
        if not righe:
            return None
        it = self.tabella.item(righe[0].row(), 0)
        return it.data(Qt.ItemDataRole.UserRole) if it else None

    def _selezione_posizione(self) -> None:
        scelto = self.titolo_selezionato() is not None
        for b in (self.pulsante_titolo, self.pulsante_analisi, self.pulsante_operazione_titolo,
                  self.pulsante_avviso_titolo, self.pulsante_prova_stop):
            b.setEnabled(scelto)

    def mostra_migliori_peggiori(self) -> None:
        from finanza import panoramica as pano
        mp = pano.migliori_peggiori(self.valutazione)
        t = self._tema
        for chiave, etichetta in self.voci_mp.items():
            r = mp[chiave]
            if r is None:
                etichetta.setText("—")
                etichetta.setStyleSheet("")
                continue
            valore = r["oggi_pct"] if chiave.startswith("oggi") else r["guadagno_pct"]
            etichetta.setText(f"{r['nome'] or r['ticker']}  {pct(valore)}")
            etichetta.setStyleSheet(f"color: {t.verde if valore > 0 else t.rosso if valore < 0 else t.testo};")

    def aggiorna_ripartizione(self) -> None:
        if self.valutazione is None:
            return
        r = ops.ripartizione(self.valutazione.posizioni, self.scelta_ripartizione.currentData())
        self.barre.imposta([(e, float(p), float(v)) for e, p, v in zip(r["etichetta"], r["peso"], r["valore"])])

    def _riempi_filtro(self) -> None:
        attuale = self.filtro.currentData()
        self.filtro.blockSignals(True)
        self.filtro.clear()
        self.filtro.addItem("Tutti", None)
        for t in sorted(self._operazioni["ticker"].unique()):
            self.filtro.addItem(t, t)
        self.filtro.setCurrentIndex(max(0, self.filtro.findData(attuale)))
        self.filtro.blockSignals(False)

    def operazioni_mostrate(self) -> pd.DataFrame:
        e = self._operazioni
        f = self.filtro.currentData()
        if f:
            e = e[e["ticker"] == f]
        return e.iloc[::-1]  # le più recenti in alto

    def aggiorna_operazioni(self) -> None:
        e = self.operazioni_mostrate()
        self.tabella_operazioni.setRowCount(len(e))
        t = self._tema
        colori = {"acquisto": t.testo, "vendita": t.giallo, "dividendo": t.verde, "iniziale": t.testo_secondario}
        for i, r in enumerate(e.to_dict("records")):
            celle = [
                _cella(f"{r['data']:%d/%m/%Y}"),
                _cella(ops.TIPI[r["tipo"]] + (" · DEMO" if r["demo"] else ""), colori[r["tipo"]]),
                _cella(r["ticker"]),
                _cella(quantita(r["quantita"]) if r["tipo"] != "dividendo" else "", a_destra=True),
                _cella(f"{prezzo(r['prezzo'])} {r['valuta']}" if r["tipo"] != "dividendo" else "", a_destra=True),
                _cella(f"{prezzo(r['importo'])} {r['valuta']}" if r["tipo"] == "dividendo"
                       else f"{prezzo(r['quantita'] * r['prezzo'])} {r['valuta']}", a_destra=True),
                _cella(prezzo(r["costi"]) if r["costi"] else "", a_destra=True),
                _cella(r["conto"]),
                _cella(r["nota"], suggerimento=r["nota"]),
            ]
            for j, cella in enumerate(celle):
                if j == 0:
                    cella.setData(Qt.ItemDataRole.UserRole, r["uuid"])
                self.tabella_operazioni.setItem(i, j, cella)
        adatta_altezza(self.tabella_operazioni, massimo_righe=14)
        self.pulsante_modifica.setEnabled(len(e) > 0)
        self.pulsante_elimina.setEnabled(len(e) > 0)

    def operazione_selezionata(self) -> dict | None:
        modello = self.tabella_operazioni.selectionModel()
        righe = modello.selectedRows() if modello else []
        if not righe:
            return None
        codice = self.tabella_operazioni.item(righe[0].row(), 0).data(Qt.ItemDataRole.UserRole)
        trovate = self._operazioni[self._operazioni["uuid"] == codice]
        return trovate.iloc[0].to_dict() if len(trovate) else None

    # ---------------------------------------------------------------- azioni
    def _esegui(self, dialogo: QDialog) -> bool:
        """Apre un dialogo (sostituibile nelle prove)."""
        return dialogo.exec() == QDialog.DialogCode.Accepted

    def _cambiato(self, messaggio: str | None = None) -> None:
        self.aggiorna()
        self.datiCambiati.emit()
        if messaggio:
            self.avviso.emit(messaggio)

    def aggiungi_operazione(self, ticker: str | None = None) -> None:
        d = DialogoOperazione(self, ticker=ticker)
        if self._esegui(d):
            self._cambiato("Operazione salvata.")

    def modifica_operazione(self) -> None:
        e = self.operazione_selezionata()
        if e is None:
            self.avviso.emit("Scegli prima un'operazione nell'elenco.")
            return
        d = DialogoOperazione(self, esistente=e)
        if self._esegui(d):
            self._cambiato("Operazione modificata.")

    def elimina_operazione(self) -> None:
        e = self.operazione_selezionata()
        if e is None:
            self.avviso.emit("Scegli prima un'operazione nell'elenco.")
            return
        descrizione = f"{ops.TIPI[e['tipo']].lower()} di {e['ticker']} del {e['data']:%d/%m/%Y}"
        if not self.dialoghi.conferma(self, "Elimina operazione", f"Elimino l'operazione «{descrizione}»? "
                                      "Quantità, prezzo medio e grafici verranno ricalcolati.", si="Elimina"):
            return
        try:
            ops.elimina(e["uuid"])
        except ops.ErroreOperazione as errore:
            self.dialoghi.errore(self, "Operazione non eliminata", str(errore))
            return
        self._cambiato("Operazione eliminata.")

    def importa_file(self) -> None:
        file = self.dialoghi.apri_file(self, "Importa operazioni", "File di operazioni (*.csv *.txt *.xlsx)")
        if file is None:
            return
        try:
            lettura = ops.leggi_file(file)
            if lettura.domande:   # quantità o prezzi come «1.250»: chiedi quale numero intendevi
                scegli = getattr(self.dialoghi, "scegli_lettura", None) or _scegli_lettura
                scelte = {}
                for q in lettura.domande:
                    if q["decimale"] is None or q["migliaia"] is None:
                        continue
                    scelto = scegli(self, f"file:{q['nome']}", q["esempio"], q["migliaia"], q["decimale"])
                    if scelto is None:
                        return
                    scelte[q["colonna"]] = "migliaia" if scelto == q["migliaia"] else "decimale"
                if scelte:
                    lettura = ops.leggi_file(file, scelte)
        except ops.ErroreOperazione as e:
            self.dialoghi.errore(self, "File non letto", str(e))
            return
        d = DialogoImportaOperazioni(self, Path(file), lettura)
        if self._esegui(d) and d.esito:
            gia, tolte = d.esito["gia_presenti"], d.esito.get("eliminate", 0)
            n = d.esito["aggiunte"]
            parti = ["Importata 1 operazione" if n == 1 else f"Importate {n} operazioni"]
            if gia:
                parti.append(f"{gia} già presenti, saltate")
            if tolte:
                parti.append(f"{tolte} le avevi eliminate tu, non le rimetto")
            self._cambiato(parti[0] + (f" ({'; '.join(parti[1:])})." if len(parti) > 1 else "."))

    def salva_modello(self) -> None:
        file = self.dialoghi.salva_con_nome(self, "Salva il modello", "modello-operazioni.csv", "File CSV (*.csv)")
        if file is None:
            return
        Path(file).write_text(ops.MODELLO_CSV, encoding="utf-8-sig")
        self.avviso.emit(f"Modello salvato in {Path(file).name}: aprilo con Excel, compilalo e importalo.")

    def imposta_titolo(self) -> None:
        t = self.titolo_selezionato()
        if t is None:
            return
        riga = self.valutazione.posizioni.set_index("ticker").loc[t].to_dict()
        d = DialogoTitolo(self, {"ticker": t, **riga})
        if self._esegui(d):
            self._cambiato(f"Impostazioni di {t} salvate.")

    def apri_in_analisi(self) -> None:
        t = self.titolo_selezionato()
        if t:
            self.apriAnalisi.emit(t)

    def alterna_demo(self) -> None:
        if ops.ha_demo():
            self.cancella_demo()
        else:
            self.crea_demo()

    def crea_demo(self) -> None:
        try:
            esito = ops.crea_demo()
        except ops.ErroreOperazione as e:
            self.avviso.emit(str(e))
            return
        self._cambiato(f"Creati dati dimostrativi (DEMO): {esito['strumenti']} titoli, {esito['operazioni']} operazioni, "
                       f"{esito.get('conti', 0)} conti e {esito.get('movimenti', 0)} movimenti.")

    def cancella_demo(self) -> None:
        if not self.dialoghi.conferma(self, "Cancella dati dimostrativi",
                                      "Tolgo tutti i dati dimostrativi (DEMO): titoli, prezzi, operazioni, conti, movimenti "
                                      "e abbonamenti? I tuoi dati veri restano.",
                                      si="Cancella"):
            return
        n = ops.elimina_demo()
        self._cambiato(f"Dati dimostrativi cancellati ({n} operazioni).")


__all__ = ["PaginaPortafoglio", "DialogoOperazione", "DialogoImportaOperazioni", "DialogoTitolo"]

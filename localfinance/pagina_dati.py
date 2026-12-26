"""Sezione Dati: strumenti salvati con fonte e stato, aggiunta di strumenti (anche per ISIN),
importazione di file e, su richiesta, stato delle fonti."""

from __future__ import annotations

from datetime import date, datetime
import html
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QWidget,
    QApplication,
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from finanza import aggiornamento, collaudo, dati, db, diagnostica
from finanza.fonti.http import ErroreFonte

from . import __version__
from .lavori import Lavoro
from .servizi import copie as srv_copie
from .sezioni import PaginaBase, _etichetta, _riquadro
from .widget_comuni import DueParti
from .temi import TEMI, Tema


def quando_leggibile(iso: str | None, oggi: date | None = None) -> str:
    if not iso:
        return ""
    try:
        t = datetime.fromisoformat(iso)
    except ValueError:
        return iso
    oggi = oggi or date.today()
    if t.date() == oggi:
        return f"oggi alle {t:%H:%M}"
    if (oggi - t.date()).days == 1:
        return f"ieri alle {t:%H:%M}"
    return f"il {t:%d/%m/%Y} alle {t:%H:%M}"


def _pct(x: float) -> str:
    return f"{x:.1f}".replace(".", ",") + "%"


def _riquadro_numero(titolo: str) -> tuple[QFrame, QLabel]:
    f, lay = _riquadro()
    lay.setSpacing(4)
    lay.addWidget(_etichetta(titolo, "testoSecondario"))
    numero = QLabel("0")
    numero.setObjectName("numeroGrande")
    lay.addWidget(numero)
    return f, numero


def _tabella(colonne: list[str]) -> QTableWidget:
    t = QTableWidget(0, len(colonne))
    t.setHorizontalHeaderLabels(colonne)
    t.verticalHeader().setVisible(False)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    t.setShowGrid(False)
    t.setAlternatingRowColors(False)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    t.horizontalHeader().setStretchLastSection(True)
    t.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    t.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    t.setWordWrap(False)
    return t


def adatta_altezza(t: QTableWidget, minimo_righe: int = 1, massimo_righe: int = 14) -> None:
    """Altezza della tabella pari alle sue righe (entro un massimo), così la pagina scorre tutta insieme."""
    t.setProperty("adatta_righe", (minimo_righe, massimo_righe))   # per riadattarla quando cambia il tema/testo
    t.resizeRowsToContents()
    righe = max(minimo_righe, min(t.rowCount(), massimo_righe))
    alta = t.verticalHeader().defaultSectionSize() if t.rowCount() == 0 else t.rowHeight(0)
    t.setFixedHeight(t.horizontalHeader().height() + righe * alta + 2 * t.frameWidth() + 4)


def riadatta_tabelle(radice) -> None:
    """Ricalcola l'altezza di tutte le tabelle adattate sotto «radice»: all'avvio le tabelle vengono riempite
    prima che tema e dimensione del testo siano applicati, e resterebbero schiacciate."""
    for t in radice.findChildren(QTableWidget):
        limiti = t.property("adatta_righe")
        if limiti:
            adatta_altezza(t, int(limiti[0]), int(limiti[1]))


class PaginaDati(PaginaBase):
    datiCambiati = Signal()
    avviso = Signal(str)

    def __init__(self, dialoghi):
        super().__init__()
        self.dialoghi = dialoghi
        self._tema: Tema = TEMI["B"]
        self.esiti: dict[str, dict] = {}
        self._lavoro: Lavoro | None = None

        self.corpo.addWidget(_etichetta("Dati", "titoloPagina"))
        riga = QHBoxLayout()
        riga.setSpacing(16)
        f1, self.numero_salvati = _riquadro_numero("Strumenti salvati")
        f2, self.numero_aggiornati = _riquadro_numero("Aggiornati")
        f3, self.numero_problemi = _riquadro_numero("Da controllare")
        for f in (f1, f2, f3):
            riga.addWidget(f, 1)
        self.corpo.addLayout(riga)
        self.frase = _etichetta("", "testoSecondario")
        self.corpo.addWidget(self.frase)

        f, lay = _riquadro()
        self.pulsante_aggiungi = QPushButton("Aggiungi strumento…")
        self.pulsante_aggiungi.setObjectName("principale")
        self.pulsante_aggiungi.clicked.connect(self.aggiungi)
        self.pulsante_importa = QPushButton("Importa file…")
        self.pulsante_importa.clicked.connect(self.importa)
        self.pulsante_aggiorna_uno = QPushButton("Aggiorna lo strumento scelto")
        self.pulsante_aggiorna_uno.clicked.connect(self.aggiorna_selezionato)
        self.pulsante_elimina = QPushButton("Elimina lo strumento scelto")
        self.pulsante_elimina.clicked.connect(self.elimina_selezionato)
        # due gruppi: con la finestra stretta o il testo grande il secondo va sotto invece di uscire a destra
        gruppi = []
        for coppia in ((self.pulsante_aggiungi, self.pulsante_importa),
                       (self.pulsante_aggiorna_uno, self.pulsante_elimina)):
            g = QWidget()
            lg = QHBoxLayout(g)
            lg.setContentsMargins(0, 0, 0, 0)
            for b in coppia:
                lg.addWidget(b)
            gruppi.append(g)
        lay.addWidget(DueParti(*gruppi, spazio=6, a_destra=False))
        self.vuoto = _etichetta(
            "Nessuno strumento ancora. Aggiungine uno con il simbolo (per esempio VWCE.DE o AAPL) o con il "
            "codice ISIN, oppure importa lo storico da un file.", "testoSecondario")
        lay.addWidget(self.vuoto)
        self.tabella = _tabella(["Simbolo", "Nome", "Fonte", "Ultimo giorno", "Stato", "Verifica tra fonti"])
        self.tabella.itemSelectionChanged.connect(self._aggiorna_pulsanti)
        lay.addWidget(self.tabella)
        self.corpo.addWidget(f)

        self.pulsante_dettagli = QPushButton("Mostra dettagli")
        self.pulsante_dettagli.setCheckable(True)
        self.pulsante_dettagli.toggled.connect(self._mostra_dettagli)
        self.corpo.addLayout(_riga_sinistra(self.pulsante_dettagli))
        self.dettagli, lay = _riquadro()
        lay.addWidget(_etichetta("Stato delle fonti", "titoloRiquadro"))
        lay.addWidget(_etichetta(
            "Richieste fatte oggi a ogni fonte: l'app non supera mai i limiti dei piani gratuiti e, se una "
            "fonte non risponde, passa da sola alla riserva.", "testoSecondario"))
        self.tabella_fonti = _tabella(["Fonte", "Stato", "Richieste oggi", "Ultimo errore di oggi"])
        self.tabella_fonti.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        lay.addWidget(self.tabella_fonti)
        self.nota_macro = _etichetta("", "testoSecondario")
        lay.addWidget(self.nota_macro)
        self.pulsante_prova_rete = QPushButton("Prova le connessioni")
        self.pulsante_prova_rete.setToolTip("Una richiesta leggera a BCE, ESMA e GitHub: dice quali rispondono e, "
                                            "se no, perché (rete, certificato, servizio lento).")
        self.pulsante_prova_rete.clicked.connect(self.prova_connessioni)
        lay.addLayout(_riga_sinistra(self.pulsante_prova_rete))
        self.esito_rete = _etichetta("", "testoSecondario")
        self.esito_rete.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self.esito_rete)
        self._prova_rete: Lavoro | None = None
        self._costruisci_controllo()
        self.dettagli.setVisible(False)
        self.corpo.addWidget(self.dettagli)
        self.corpo.addStretch(1)
        self.aggiorna_vista()

    # ------------------------------------------------------------ vista
    def applica_tema(self, tema: Tema) -> None:
        self._tema = tema
        self.aggiorna_vista()

    def _mostra_dettagli(self, attivo: bool) -> None:
        self.dettagli.setVisible(attivo)
        self.pulsante_dettagli.setText("Nascondi dettagli" if attivo else "Mostra dettagli")
        if attivo:
            self._aggiorna_fonti()

    # ------------------------------------------------------------------ controllo dei dati (collaudo)
    def _costruisci_controllo(self) -> None:
        f, lay = _riquadro()
        lay.addWidget(_etichetta("Controllo dei dati", "titoloRiquadro"))
        lay.addWidget(_etichetta(
            "Un giro di verifiche sull'archivio sul tuo PC, senza rete e senza cambiare nulla: operazioni "
            "incoerenti, prezzi mancanti o vecchi, cambi mancanti, salti di prezzo strani, copie di sicurezza. "
            "Il rapporto da copiare non contiene importi, quantità, prezzi né nomi dei conti.", "testoSecondario"))
        self.pulsante_controllo = QPushButton("Controlla i miei dati")
        self.pulsante_controllo.clicked.connect(self.controlla_dati)
        self.pulsante_copia_controllo = QPushButton("Copia il rapporto (senza importi)")
        self.pulsante_copia_controllo.clicked.connect(self.copia_rapporto)
        self.pulsante_copia_controllo.setEnabled(False)
        lay.addLayout(_riga_sinistra(self.pulsante_controllo, self.pulsante_copia_controllo))
        self.esito_controllo = _etichetta("", "testoSecondario")
        self.esito_controllo.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self.esito_controllo)
        self._controllo: Lavoro | None = None
        self._esiti_controllo: list = []
        self.corpo.addWidget(f)

    def controlla_dati(self) -> Lavoro | None:
        if self._controllo is not None:
            return None
        self.pulsante_controllo.setEnabled(False)
        self.esito_controllo.setText("Controllo in corso…")
        copie = srv_copie.copie_automatiche(db.percorso_db())
        lavoro = Lavoro(collaudo.controlla, copie=copie, parent=self)
        lavoro.finito.connect(self.mostra_controllo)
        lavoro.errore.connect(lambda testo: self.esito_controllo.setText(f"Controllo non riuscito: {testo}"))
        lavoro.finished.connect(self._fine_controllo)
        self._controllo = lavoro
        lavoro.start()
        return lavoro

    def _fine_controllo(self) -> None:
        self._controllo = None
        self.pulsante_controllo.setEnabled(True)

    def mostra_controllo(self, esiti: list) -> None:
        t = self._tema
        self._esiti_controllo = list(esiti)
        colore = {collaudo.OK: t.verde, collaudo.ATTENZIONE: t.giallo, collaudo.PROBLEMA: t.rosso}
        righe = []
        for e in esiti:
            voci = (": " + html.escape(", ".join(e.voci[:12])) + (" …" if len(e.voci) > 12 else "")) if e.voci else ""
            righe.append(f"<span style='color:{colore[e.livello]}'>●</span> <b>{html.escape(e.titolo)}</b> — "
                         f"{html.escape(e.dettaglio)}{voci}")
        problemi = sum(e.livello == collaudo.PROBLEMA for e in esiti)
        attenzioni = sum(e.livello == collaudo.ATTENZIONE for e in esiti)
        righe.append(f"<br>{problemi} problemi, {attenzioni} cose da guardare.")
        self.esito_controllo.setText("<br>".join(righe))
        self.pulsante_copia_controllo.setEnabled(True)

    def copia_rapporto(self) -> None:
        if not self._esiti_controllo:
            return
        QApplication.clipboard().setText(collaudo.rapporto(self._esiti_controllo, __version__))
        self.avviso.emit("Rapporto copiato: puoi incollarlo in un messaggio (non contiene importi).")

    def prova_connessioni(self) -> Lavoro | None:
        if self._prova_rete is not None:
            return None
        self.pulsante_prova_rete.setEnabled(False)
        self.esito_rete.setText("Prova in corso…")
        lavoro = Lavoro(diagnostica.prova_tutto, parent=self)
        lavoro.finito.connect(self.mostra_esito_rete)
        lavoro.errore.connect(lambda testo: self.esito_rete.setText(f"Prova non riuscita: {testo}"))
        lavoro.finished.connect(self._fine_prova_rete)
        self._prova_rete = lavoro
        lavoro.start()
        return lavoro

    def _fine_prova_rete(self) -> None:
        self._prova_rete = None
        self.pulsante_prova_rete.setEnabled(True)

    def mostra_esito_rete(self, esiti: list) -> None:
        t = self._tema
        righe = []
        for e in esiti:
            if e["ok"]:
                righe.append(f"<span style='color:{t.verde}'>●</span> <b>{e['nome']}</b> ({e['uso']}): "
                             f"risponde in {e['secondi']:.1f} s".replace(".", ","))
            else:
                righe.append(f"<span style='color:{t.rosso}'>●</span> <b>{e['nome']}</b> ({e['uso']}): "
                             f"{e['messaggio']}")
        righe.append(f"<br>{diagnostica.riassunto(esiti)}")
        self.esito_rete.setText("<br>".join(righe))

    def stato_strumento(self, r: dict, oggi: date | None = None) -> tuple[str, str]:
        """(testo, colore) dello stato di uno strumento."""
        t = self._tema
        esito = self.esiti.get(r["ticker"])
        if esito and esito.get("stato") == "errore":
            return "Errore all'ultimo aggiornamento", t.rosso
        if r.get("fonte") == "csv":
            return "Importato da file", t.testo_secondario
        st = dati.stato_dati(r["ticker"], oggi=oggi)
        if st["ultimo"] is None:
            return "Nessun prezzo", t.rosso
        if st["vecchi"]:
            return f"Vecchio ({st['giorni_di_ritardo']} giorni di borsa)", t.giallo
        if esito and esito.get("riserva"):
            return "Aggiornato con la riserva", t.verde
        return "Aggiornato", t.verde

    def aggiorna_vista(self) -> None:
        righe = db.carica_strumenti().to_dict("records")
        self.vuoto.setVisible(not righe)
        self.tabella.setVisible(bool(righe))
        self.tabella.setRowCount(len(righe))
        aggiornati = problemi = 0
        for i, r in enumerate(righe):
            stato, colore = self.stato_strumento(r)
            if colore == self._tema.verde:
                aggiornati += 1
            elif colore in (self._tema.giallo, self._tema.rosso):
                problemi += 1
            verifica = db.ultima_verifica(r["ticker"])
            testo_v, colore_v = "—", self._tema.testo_secondario
            if verifica and verifica["esito"] in ("concorde", "divergente"):
                testo_v = (f"{'concorde' if verifica['esito'] == 'concorde' else 'DIVERSA'} con "
                           f"{dati.nome_fonte(verifica['fonte_b'])} ({_pct(verifica['scarto_pct'] or 0)})")
                colore_v = self._tema.verde if verifica["esito"] == "concorde" else self._tema.giallo
                if verifica["esito"] == "divergente":
                    problemi += 1 if colore == self._tema.verde else 0
            valori = [r["ticker"], r.get("nome") or "", dati.nome_fonte(r.get("fonte")),
                      _giorno(r.get("ultimo")), "● " + stato, testo_v]
            for j, v in enumerate(valori):
                it = QTableWidgetItem(str(v))
                if j == 4:
                    it.setForeground(QColor(colore))
                if j == 5:
                    it.setForeground(QColor(colore_v))
                if j == 0:
                    it.setData(Qt.ItemDataRole.UserRole, r["ticker"])
                self.tabella.setItem(i, j, it)
        adatta_altezza(self.tabella)
        self.numero_salvati.setText(str(len(righe)))
        self.numero_aggiornati.setText(str(aggiornati))
        self.numero_problemi.setText(str(problemi))
        ultimo = aggiornamento.ultimo_aggiornamento()
        if not righe:
            self.frase.setText("Aggiungi il primo strumento per iniziare.")
        elif ultimo:
            self.frase.setText(f"Ultimo aggiornamento {quando_leggibile(ultimo)}. "
                               + ("Tutto in ordine." if not problemi else
                                  f"{problemi} {'strumento' if problemi == 1 else 'strumenti'} da controllare."))
        else:
            self.frase.setText("Nessun aggiornamento ancora: premi «Aggiorna dati» in alto.")
        self._aggiorna_pulsanti()
        if self.dettagli.isVisible():
            self._aggiorna_fonti()

    def _aggiorna_fonti(self) -> None:
        righe = aggiornamento.stato_fonti()
        self.tabella_fonti.setRowCount(len(righe))
        for i, r in enumerate(righe):
            colore = self._tema.verde if r["pronta"] else self._tema.testo_secondario
            richieste = f"{r['richieste']} di {r['limite']}" if r["limite"] else str(r["richieste"])
            valori = [r["breve"], "● " + r["nota"], richieste,
                      r["errore"] or ""]
            for j, v in enumerate(valori):
                it = QTableWidgetItem(v)
                if j == 1:
                    it.setForeground(QColor(colore))
                if j == 3 and v:
                    it.setForeground(QColor(self._tema.rosso))
                    it.setToolTip(v)
                self.tabella_fonti.setItem(i, j, it)
        adatta_altezza(self.tabella_fonti, massimo_righe=20)
        codici = db.codici_macro()
        quando = db.leggi_impostazione("macro_aggiornato")
        self.nota_macro.setText(
            f"Indicatori macro e cambi salvati: {len(codici)}" + (f", aggiornati {quando_leggibile(quando)}." if quando else "."))

    def _aggiorna_pulsanti(self) -> None:
        scelto = self.selezionato()
        self.pulsante_aggiorna_uno.setEnabled(bool(scelto) and self._lavoro is None)
        self.pulsante_elimina.setEnabled(bool(scelto))

    def selezionato(self) -> str | None:
        righe = self.tabella.selectionModel().selectedRows() if self.tabella.selectionModel() else []
        if not righe:
            return None
        it = self.tabella.item(righe[0].row(), 0)
        return it.data(Qt.ItemDataRole.UserRole) if it else None

    def seleziona(self, ticker: str) -> None:
        for i in range(self.tabella.rowCount()):
            if self.tabella.item(i, 0).data(Qt.ItemDataRole.UserRole) == ticker:
                self.tabella.selectRow(i)
                return

    # ---------------------------------------------------------- azioni
    def registra_esiti(self, esiti: list[dict]) -> None:
        for e in esiti:
            self.esiti[e["ticker"]] = e
        self.aggiorna_vista()

    def aggiungi(self) -> bool:
        d = DialogoAggiungi(self)
        if d.exec() != QDialog.DialogCode.Accepted:
            return False
        self._dopo_aggiunta(d.risultato)
        return True

    def _dopo_aggiunta(self, esito: dict) -> None:
        self.esiti[esito["ticker"]] = esito
        self.aggiorna_vista()
        self.seleziona(esito["ticker"])
        self.datiCambiati.emit()
        self.avviso.emit(f"{esito['ticker']} aggiunto: {esito['nuovi']} prezzi da {dati.nome_fonte(esito['fonte'])}.")

    def importa(self) -> bool:
        file = self.dialoghi.apri_file(self, "Scegli il file con lo storico dei prezzi",
                                       "Storico dei prezzi (*.csv *.txt *.xlsx *.xls);;Tutti i file (*)")
        if not file:
            return False
        try:
            serie = dati.leggi_file_prezzi(str(file), str(file))
        except dati.ErroreDati as e:
            self.dialoghi.errore(self, "File non leggibile", str(e))
            return False
        d = DialogoImporta(self, Path(file), serie)
        if d.exec() != QDialog.DialogCode.Accepted:
            return False
        try:
            esito = dati.importa_csv_prezzi(d.simbolo(), str(file), nome=d.campo_nome.text().strip() or None,
                                            valuta=d.valuta())
        except dati.ErroreDati as e:
            self.dialoghi.errore(self, "Importazione non riuscita", str(e))
            return False
        self.esiti.pop(esito["ticker"], None)
        self.aggiorna_vista()
        self.seleziona(esito["ticker"])
        self.datiCambiati.emit()
        self.avviso.emit(f"{esito['ticker']}: importati {esito['nuovi']} prezzi dal file.")
        return True

    def aggiorna_selezionato(self) -> Lavoro | None:
        t = self.selezionato()
        if not t or self._lavoro is not None:
            return None
        self._lavoro = Lavoro(dati.aggiorna_cache, t, parent=self)
        self._lavoro.finito.connect(self._fine_aggiornamento_uno)
        self._lavoro.errore.connect(lambda msg, t=t: self._errore_aggiornamento_uno(t, msg))
        self._lavoro.finished.connect(self._lavoro_concluso)
        self.pulsante_aggiorna_uno.setText("Aggiorno…")
        self._aggiorna_pulsanti()
        self._lavoro.start()
        return self._lavoro

    def _lavoro_concluso(self) -> None:
        self._lavoro = None
        self.pulsante_aggiorna_uno.setText("Aggiorna lo strumento scelto")
        self._aggiorna_pulsanti()

    def _fine_aggiornamento_uno(self, esito: dict) -> None:
        self.esiti[esito["ticker"]] = esito
        self.aggiorna_vista()
        self.seleziona(esito["ticker"])
        self.datiCambiati.emit()
        self.avviso.emit(f"{esito['ticker']}: {esito['stato']} ({esito['nuovi']} nuovi prezzi).")

    def _errore_aggiornamento_uno(self, ticker: str, messaggio: str) -> None:
        self.esiti[ticker] = {"ticker": ticker, "stato": "errore", "errore": messaggio}
        self.aggiorna_vista()
        self.dialoghi.errore(self, f"{ticker} non aggiornato", messaggio)

    def elimina_selezionato(self) -> bool:
        t = self.selezionato()
        if not t:
            return False
        if not self.dialoghi.conferma(self, "Elimina strumento",
                                      f"Elimino {t} e tutti i suoi prezzi salvati? Le posizioni nel portafoglio "
                                      "non vengono toccate.", si="Elimina"):
            return False
        db.elimina_strumento(t)
        self.esiti.pop(t, None)
        self.aggiorna_vista()
        self.datiCambiati.emit()
        self.avviso.emit(f"{t} eliminato.")
        return True


def _giorno(iso) -> str:
    try:
        return date.fromisoformat(str(iso)[:10]).strftime("%d/%m/%Y")
    except (TypeError, ValueError):
        return "—"


def _riga_sinistra(*widget) -> QHBoxLayout:
    r = QHBoxLayout()
    for w in widget:
        r.addWidget(w)
    r.addStretch(1)
    return r


# ====================================================================== dialoghi

class DialogoAggiungi(QDialog):
    """Cerca per simbolo o ISIN, sceglie la quotazione e scarica lo storico (in sottofondo)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Aggiungi strumento")
        self.setMinimumWidth(560)
        self.risultato: dict | None = None
        self._lavoro: Lavoro | None = None
        lay = QVBoxLayout(self)
        lay.addWidget(_etichetta(
            "Scrivi il simbolo con il finale della borsa (VWCE.DE per Xetra, ENI.MI per Milano, AAPL per gli "
            "USA) oppure il codice ISIN che trovi su Trade Republic o nella scheda dell'ETF.", "testoSecondario"))
        riga = QHBoxLayout()
        self.campo_ricerca = QLineEdit()
        self.campo_ricerca.setPlaceholderText("Simbolo o ISIN, es. VWCE.DE oppure IE00BK5BQT80")
        self.campo_ricerca.returnPressed.connect(self.cerca)
        self.pulsante_cerca = QPushButton("Cerca")
        self.pulsante_cerca.clicked.connect(self.cerca)
        riga.addWidget(self.campo_ricerca, 1)
        riga.addWidget(self.pulsante_cerca)
        lay.addLayout(riga)
        self.risultati = QListWidget()
        self.risultati.setMinimumHeight(140)
        self.risultati.currentItemChanged.connect(self._scelto)
        lay.addWidget(self.risultati)
        form = QFormLayout()
        self.campo_nome = QLineEdit()
        self.campo_valuta = QComboBox()
        self.campo_valuta.addItems(list(db.VALUTE))
        form.addRow("Nome", self.campo_nome)
        form.addRow("Valuta dei prezzi", self.campo_valuta)
        lay.addLayout(form)
        self.messaggio = _etichetta("", "testoSecondario")
        lay.addWidget(self.messaggio)
        self.pulsanti = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.pulsante_ok = self.pulsanti.button(QDialogButtonBox.StandardButton.Ok)
        self.pulsante_ok.setText("Aggiungi e scarica i prezzi")
        self.pulsante_ok.setEnabled(False)
        self.pulsanti.button(QDialogButtonBox.StandardButton.Cancel).setText("Annulla")
        self.pulsanti.accepted.connect(self.aggiungi)
        self.pulsanti.rejected.connect(self.reject)
        lay.addWidget(self.pulsanti)

    def _messaggio(self, testo: str, tipo: str = "testoSecondario") -> None:
        self.messaggio.setObjectName(tipo)
        self.messaggio.setText(testo)
        self.messaggio.style().unpolish(self.messaggio)
        self.messaggio.style().polish(self.messaggio)

    def cerca(self) -> None:
        self.risultati.clear()
        self.pulsante_ok.setEnabled(False)
        testo = self.campo_ricerca.text()
        self._messaggio("Cerco…")
        self.pulsante_cerca.setEnabled(False)
        self._lavoro = Lavoro(aggiornamento.cerca, testo, parent=self)
        self._lavoro.finito.connect(self._trovati)
        self._lavoro.errore.connect(lambda m: self._messaggio(m, "notaErrore"))
        self._lavoro.finished.connect(lambda: self.pulsante_cerca.setEnabled(True))
        self._lavoro.start()

    def _trovati(self, elenco: list[dict]) -> None:
        for r in elenco:
            testo = f"{r['simbolo']}  ·  {r['borsa']}" + (f"  ·  {r['nome']}" if r["nome"] else "")
            it = QListWidgetItem(testo)
            it.setData(Qt.ItemDataRole.UserRole, r)
            self.risultati.addItem(it)
        self._nota_trovati = ("" if len(elenco) == 1 else
                              f"{len(elenco)} quotazioni trovate: scegli quella della borsa dove compri. ")
        self.risultati.setCurrentRow(0)

    def _scelto(self, it: QListWidgetItem | None, _prima=None) -> None:
        if it is None:
            self.pulsante_ok.setEnabled(False)
            return
        r = it.data(Qt.ItemDataRole.UserRole)
        if r["nome"] and not self.campo_nome.text():
            self.campo_nome.setText(r["nome"])
        self.campo_valuta.setCurrentText(r["valuta"])
        catena = dati.catena(r["simbolo"])
        nota = getattr(self, "_nota_trovati", "")
        if catena:
            self._messaggio(nota + "Prezzi da " + " → ".join(dati.nome_fonte(f) for f in catena)
                            + " (la prima disponibile).")
        else:
            self._messaggio(nota + "Nessuna fonte disponibile per questa borsa con le chiavi attuali: aggiungi una chiave "
                            "in Impostazioni → Fonti e chiavi, oppure importa lo storico da un file.", "notaAttenzione")
        self.pulsante_ok.setEnabled(bool(catena))

    def scelta(self) -> dict | None:
        it = self.risultati.currentItem()
        return it.data(Qt.ItemDataRole.UserRole) if it else None

    def aggiungi(self) -> None:
        r = self.scelta()
        if not r:
            return
        self.pulsante_ok.setEnabled(False)
        self._messaggio(f"Scarico lo storico di {r['simbolo']}…")
        self._lavoro = Lavoro(aggiornamento.aggiungi, r["simbolo"], self.campo_nome.text().strip(),
                              self.campo_valuta.currentText(), r.get("tipo") or None, parent=self)
        self._lavoro.finito.connect(self._aggiunto)
        self._lavoro.errore.connect(self._errore)
        self._lavoro.start()

    def _aggiunto(self, esito: dict) -> None:
        self.risultato = esito
        self.accept()

    def _errore(self, messaggio: str) -> None:
        self._messaggio(messaggio, "notaErrore")
        self.pulsante_ok.setEnabled(True)


class DialogoImporta(QDialog):
    """Anteprima del file e dati dello strumento prima dell'importazione."""

    def __init__(self, parent, file: Path, serie):
        super().__init__(parent)
        self.setWindowTitle("Importa storico da file")
        self.setMinimumWidth(480)
        lay = QVBoxLayout(self)
        prezzo = f"{serie.iloc[-1]:,.4f}".replace(",", "X").replace(".", ",").replace("X", ".").rstrip("0").rstrip(",")
        lay.addWidget(_etichetta(
            f"«{file.name}»: {len(serie)} prezzi dal {serie.index[0]:%d/%m/%Y} al {serie.index[-1]:%d/%m/%Y}; "
            f"ultimo prezzo {prezzo}.", "sottotitolo"))
        form = QFormLayout()
        self.campo_simbolo = QLineEdit(file.stem.split(" ")[0].upper()[:20])
        self.campo_nome = QLineEdit()
        self.campo_valuta = QComboBox()
        for v in db.VALUTE:
            self.campo_valuta.addItem(v, v)
            if v == "GBP":   # i titoli di Londra sono spesso quotati in pence
                self.campo_valuta.addItem("GBp – pence di sterlina (divido per 100)", "GBX")
        form.addRow("Simbolo o nome breve", self.campo_simbolo)
        form.addRow("Nome", self.campo_nome)
        form.addRow("Valuta", self.campo_valuta)
        lay.addLayout(form)
        self._ultimo = float(serie.iloc[-1])
        self.nota_pence = _etichetta("", "testoSecondario")
        lay.addWidget(self.nota_pence)
        self.campo_simbolo.textChanged.connect(self._proponi_pence)
        self._proponi_pence()
        lay.addWidget(_etichetta("Se lo strumento esiste già, il suo storico viene sostituito da quello del file. "
                                 "Per aggiornarlo in futuro, importa un file più recente.", "testoSecondario"))
        self.errore = _etichetta("", "notaErrore")
        lay.addWidget(self.errore)
        pulsanti = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        pulsanti.button(QDialogButtonBox.StandardButton.Ok).setText("Importa")
        pulsanti.button(QDialogButtonBox.StandardButton.Cancel).setText("Annulla")
        pulsanti.accepted.connect(self._conferma)
        pulsanti.rejected.connect(self.reject)
        lay.addWidget(pulsanti)

    def simbolo(self) -> str:
        return self.campo_simbolo.text().strip().upper()

    def valuta(self) -> str:
        return self.campo_valuta.currentData() or self.campo_valuta.currentText()

    def _proponi_pence(self) -> None:
        """Un titolo di Londra (.L) con prezzi alti è quasi sempre in pence: lo si propone, l'utente decide."""
        sembra = self.simbolo().endswith(".L") and (
            self._ultimo >= 50 or db.sembra_in_pence(self.simbolo(), self._ultimo))
        if sembra and self.campo_valuta.currentData() in ("EUR", "GBP"):
            self.campo_valuta.setCurrentIndex(self.campo_valuta.findData("GBX"))
        self.nota_pence.setText(
            "Titolo di Londra con prezzi alti: sembrano in pence. Se nel file sono già in sterline, scegli GBP."
            if sembra else "")

    def _conferma(self) -> None:
        if not self.simbolo():
            self.errore.setText("Scrivi un simbolo o un nome breve.")
            return
        self.accept()


__all__ = ["PaginaDati", "DialogoAggiungi", "DialogoImporta", "quando_leggibile", "ErroreFonte"]

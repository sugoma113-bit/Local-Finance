"""Pagina Impostazioni: aspetto, menu, cartella dei dati, esportazione, copia di sicurezza,
chiavi delle fonti, investimenti e importazione dalla versione 2."""

from __future__ import annotations

import logging
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QLocale, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QToolButton,
    QVBoxLayout,
)

from finanza import aggiornamento, dati, db, intraday
from finanza import segnali as motore_segnali

from . import __version__
from .dialoghi import Dialoghi
from .lavori import Lavoro
from .preferenze import LARGHEZZA_MENU_PREDEFINITA, Preferenze
from .sezioni import PaginaBase, _etichetta, _riquadro
from .servizi import cartella as srv_cartella
from .servizi import chiavi as srv_chiavi
from .servizi import copie as srv_copie
from .servizi import esporta as srv_esporta
from .servizi import versione2 as srv_v2
from .temi import (
    CHIAVE_PERSONALIZZATO,
    COLORI_PRINCIPALI,
    SCALE_TESTO,
    SFONDI,
    TEMI,
    Tema,
    con_daltonici,
    correggi_leggibilita,
    simile_a_significato,
    tema_personalizzato,
    valuta_leggibilita,
)

log = logging.getLogger(__name__)

STOP_PREDEFINITO = 15.0
RISCHIO_PREDEFINITO = 1.0
NOMI_TESTO = {"piccolo": "Piccolo", "normale": "Normale", "grande": "Grande"}


def leggibile(n: int) -> str:
    for unita in ("byte", "KB", "MB", "GB"):
        if n < 1024 or unita == "GB":
            return f"{n:.0f} {unita}" if unita == "byte" else f"{n:.1f} {unita}".replace(".", ",")
        n /= 1024
    return str(n)


def _dec(x: float) -> str:
    return f"{x:.1f}".replace(".", ",")


def _riga(*widget, stretch: bool = True) -> QHBoxLayout:
    r = QHBoxLayout()
    r.setSpacing(8)
    for w in widget:
        r.addWidget(w)
    if stretch:
        r.addStretch(1)
    return r


def _campione_colore(colore: str, bordo: str, lato: int = 18) -> QLabel:
    c = QLabel()
    c.setFixedSize(lato, lato)
    c.setStyleSheet(f"background:{colore}; border:1px solid {bordo}; border-radius:4px;")
    return c


class PaginaImpostazioni(PaginaBase):
    aspettoCambiato = Signal()
    menuFissoCambiato = Signal(bool)
    ripristinaLarghezza = Signal()
    preferenzeRipristinate = Signal()
    fontiCambiate = Signal()
    segnaliCambiati = Signal()
    archivioCambiato = Signal()  # dati ripristinati, importati o spostati: le pagine si ricaricano
    avviso = Signal(str)
    controllaAggiornamenti = Signal()
    riapriPrimoAvvio = Signal()
    fiscaleCambiato = Signal()

    def __init__(self, preferenze: Preferenze, dialoghi: Dialoghi | None = None):
        super().__init__()
        self.preferenze = preferenze
        self.dialoghi = dialoghi or Dialoghi(preferenze)
        self.corpo.addWidget(_etichetta("Impostazioni", "titoloPagina"))
        self._costruisci_aspetto()
        self._costruisci_menu()
        self._costruisci_cartella()
        self._costruisci_esporta()
        self._costruisci_copie()
        self._costruisci_chiavi()
        self._costruisci_investimenti()
        self._costruisci_segnali()
        self._costruisci_notifiche()
        self._costruisci_bilancio()
        self._costruisci_versione2()
        from .tasse_widget import RiquadroTasse
        self.tasse = RiquadroTasse(self.preferenze)
        self.tasse.regoleCambiate.connect(self.fiscaleCambiato.emit)
        self.corpo.addWidget(self.tasse)
        self._costruisci_aggiornamenti()
        self.corpo.addStretch(1)
        self.aggiorna_tutto()

    # ================================================================ aspetto
    def _costruisci_aspetto(self) -> None:
        f, lay = _riquadro()
        lay.addWidget(_etichetta("Aspetto", "titoloRiquadro"))
        lay.addWidget(_etichetta("Le modifiche si vedono subito, senza riavviare l'app.", "testoSecondario"))
        self._gruppo_tema = QButtonGroup(self)
        self.scelte_tema: dict[str, QRadioButton] = {}
        self._campioni_tema: dict[str, QHBoxLayout] = {}
        for chiave, testo in (("B", TEMI["B"].nome + "  (predefinito)"), ("A", TEMI["A"].nome),
                              (CHIAVE_PERSONALIZZATO, "Personalizzato")):
            rb = QRadioButton(testo)
            rb.setObjectName(f"tema{chiave}")
            rb.setMinimumWidth(280)
            self._gruppo_tema.addButton(rb)
            self.scelte_tema[chiave] = rb
            riga = QHBoxLayout()
            riga.addWidget(rb)
            riga.addSpacing(8)
            campioni = QHBoxLayout()
            campioni.setSpacing(6)
            riga.addLayout(campioni)
            riga.addStretch(1)
            self._campioni_tema[chiave] = campioni
            lay.addLayout(riga)
            rb.toggled.connect(lambda attivo, k=chiave: attivo and self._scegli_tema(k))

        # pannello del tema personalizzato
        self.pannello_personalizzato = QFrame()
        pp = QVBoxLayout(self.pannello_personalizzato)
        pp.setContentsMargins(26, 4, 0, 4)
        pp.setSpacing(8)
        pp.addWidget(_etichetta("Colore principale (pulsanti, selezioni, grafici)", "sottotitolo"))
        riga_colori = QHBoxLayout()
        riga_colori.setSpacing(8)
        self._gruppo_colori = QButtonGroup(self)
        self._gruppo_colori.setExclusive(True)
        self.campioni_colore: dict[str, QToolButton] = {}
        for nome, colore in COLORI_PRINCIPALI:
            b = QToolButton()
            b.setObjectName("campione")
            b.setCheckable(True)
            b.setFixedSize(28, 28)
            b.setToolTip(nome)
            b.setStyleSheet(f"background:{colore};")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, c=colore: self._scegli_colore(c))
            self._gruppo_colori.addButton(b)
            self.campioni_colore[colore] = b
            riga_colori.addWidget(b)
        self.pulsante_altro_colore = QPushButton("Altro colore…")
        self.pulsante_altro_colore.clicked.connect(self._altro_colore)
        riga_colori.addSpacing(6)
        riga_colori.addWidget(self.pulsante_altro_colore)
        self.campione_attuale = QLabel()
        self.campione_attuale.setFixedSize(28, 28)
        riga_colori.addWidget(self.campione_attuale)
        riga_colori.addStretch(1)
        pp.addLayout(riga_colori)

        pp.addWidget(_etichetta("Sfondo", "sottotitolo"))
        riga_sfondi = QHBoxLayout()
        riga_sfondi.setSpacing(16)
        self._gruppo_sfondi = QButtonGroup(self)
        self.scelte_sfondo: dict[str, QRadioButton] = {}
        for chiave, s in SFONDI.items():
            box = QHBoxLayout()
            box.setSpacing(6)
            rb = QRadioButton(s.nome)
            rb.setObjectName(f"sfondo_{chiave}")
            self._gruppo_sfondi.addButton(rb)
            self.scelte_sfondo[chiave] = rb
            rb.toggled.connect(lambda attivo, k=chiave: attivo and self._scegli_sfondo(k))
            box.addWidget(rb)
            box.addWidget(_campione_colore(s.sfondo, s.bordo))
            box.addWidget(_campione_colore(s.superficie, s.bordo))
            riga_sfondi.addLayout(box)
        riga_sfondi.addStretch(1)
        pp.addLayout(riga_sfondi)

        self.nota_leggibilita = _etichetta("", "notaOk")
        self.pulsante_correggi = QPushButton("Correggi il colore")
        self.pulsante_correggi.clicked.connect(self._correggi)
        riga_nota = QHBoxLayout()
        riga_nota.addWidget(self.nota_leggibilita, 1)
        riga_nota.addWidget(self.pulsante_correggi)
        pp.addLayout(riga_nota)
        lay.addWidget(self.pannello_personalizzato)

        self.casella_daltonici = QCheckBox(
            "Colori adatti ai daltonici: azzurro, arancio e giallo chiaro al posto di verde, rosso e giallo")
        self.casella_daltonici.toggled.connect(self._daltonici)
        lay.addWidget(self.casella_daltonici)

        self.scelta_testo = QComboBox()
        for k in SCALE_TESTO:
            self.scelta_testo.addItem(NOMI_TESTO[k], k)
        self.scelta_testo.currentIndexChanged.connect(self._dimensione_testo)
        lay.addLayout(_riga(_etichetta("Dimensione del testo", a_capo=False), self.scelta_testo))

        self.pulsante_ripristina_aspetto = QPushButton("Ripristina l'aspetto predefinito")
        self.pulsante_ripristina_aspetto.clicked.connect(self._ripristina_aspetto)
        lay.addLayout(_riga(self.pulsante_ripristina_aspetto))
        self.corpo.addWidget(f)

    def _scegli_tema(self, chiave: str) -> None:
        if self.preferenze.tema != chiave:
            self.preferenze.tema = chiave
            self.aspettoCambiato.emit()
        self._aggiorna_aspetto()

    def _scegli_colore(self, colore: str) -> None:
        self.preferenze.colore_personalizzato = colore
        if self.preferenze.tema != CHIAVE_PERSONALIZZATO:
            self.preferenze.tema = CHIAVE_PERSONALIZZATO
        self.aspettoCambiato.emit()
        self._aggiorna_aspetto()

    def _altro_colore(self) -> None:
        scelto = self.dialoghi.scegli_colore(self, self.preferenze.colore_personalizzato)
        if scelto:
            self._scegli_colore(scelto)

    def _scegli_sfondo(self, chiave: str) -> None:
        if self.preferenze.sfondo_personalizzato != chiave:
            self.preferenze.sfondo_personalizzato = chiave
            self.aspettoCambiato.emit()
        self._aggiorna_aspetto()

    def _correggi(self) -> None:
        f = SFONDI[self.preferenze.sfondo_personalizzato]
        self._scegli_colore(correggi_leggibilita(self.preferenze.colore_personalizzato, f.superficie))
        self.avviso.emit("Colore schiarito per renderlo leggibile su questo sfondo.")

    def _daltonici(self, attivo: bool) -> None:
        if self.preferenze.daltonici != attivo:
            self.preferenze.daltonici = attivo
            self.aspettoCambiato.emit()

    def _dimensione_testo(self, _indice: int) -> None:
        k = self.scelta_testo.currentData()
        if k and self.preferenze.dimensione_testo != k:
            self.preferenze.dimensione_testo = k
            self.aspettoCambiato.emit()

    def _ripristina_aspetto(self) -> None:
        self.preferenze.ripristina_aspetto()
        self.aspettoCambiato.emit()
        self._aggiorna_aspetto()
        self.avviso.emit("Aspetto predefinito ripristinato.")

    def _aggiorna_aspetto(self) -> None:
        p = self.preferenze
        for widget in [*self.scelte_tema.values(), *self.scelte_sfondo.values(), self.casella_daltonici,
                       self.scelta_testo, *self.campioni_colore.values()]:
            widget.blockSignals(True)
        try:
            self.scelte_tema[p.tema].setChecked(True)
            self.scelte_sfondo[p.sfondo_personalizzato].setChecked(True)
            colore = p.colore_personalizzato
            pronto = self.campioni_colore.get(colore)
            self._gruppo_colori.setExclusive(False)
            for b in self.campioni_colore.values():
                b.setChecked(b is pronto)
            self._gruppo_colori.setExclusive(True)
            self.casella_daltonici.setChecked(p.daltonici)
            self.scelta_testo.setCurrentIndex(max(0, self.scelta_testo.findData(p.dimensione_testo)))
        finally:
            for widget in [*self.scelte_tema.values(), *self.scelte_sfondo.values(), self.casella_daltonici,
                           self.scelta_testo, *self.campioni_colore.values()]:
                widget.blockSignals(False)
        self.pannello_personalizzato.setVisible(p.tema == CHIAVE_PERSONALIZZATO)
        sfondo = SFONDI[p.sfondo_personalizzato]
        self.campione_attuale.setStyleSheet(
            f"background:{colore}; border:2px solid {sfondo.testo}; border-radius:14px;")
        self.campione_attuale.setToolTip(f"Colore attuale {colore}")
        ok, rapporto = valuta_leggibilita(colore, p.sfondo_personalizzato)
        simile = simile_a_significato(colore, p.daltonici)
        if not ok:
            self.nota_leggibilita.setObjectName("notaAttenzione")
            self.nota_leggibilita.setText(
                f"Questo colore si legge poco sullo sfondo scelto (contrasto {_dec(rapporto)}:1, minimo 3:1).")
        elif simile:
            self.nota_leggibilita.setObjectName("notaAttenzione")
            self.nota_leggibilita.setText(
                f"Leggibile, ma somiglia al {simile} che nell'app ha un significato: potrebbe confondere.")
        else:
            self.nota_leggibilita.setObjectName("notaOk")
            self.nota_leggibilita.setText(f"Leggibile (contrasto {_dec(rapporto)}:1).")
        self.nota_leggibilita.style().unpolish(self.nota_leggibilita)
        self.nota_leggibilita.style().polish(self.nota_leggibilita)
        self.pulsante_correggi.setVisible(not ok)
        # campioni accanto ai nomi dei temi
        for chiave, layout in self._campioni_tema.items():
            while layout.count():
                w = layout.takeAt(0).widget()
                if w:
                    w.deleteLater()
            t = TEMI[chiave] if chiave in TEMI else tema_personalizzato(colore, p.sfondo_personalizzato)
            if p.daltonici:
                t = con_daltonici(t)
            for c in (t.sfondo, t.superficie, t.principale, t.verde, t.rosso, t.giallo):
                layout.addWidget(_campione_colore(c, t.bordo))

    # ================================================================== menu
    def _costruisci_menu(self) -> None:
        f, lay = _riquadro()
        lay.addWidget(_etichetta("Barra laterale", "titoloRiquadro"))
        self.casella_fisso = QCheckBox("Tieni la barra laterale sempre allargata (con i nomi delle sezioni)")
        self.casella_fisso.toggled.connect(self.menuFissoCambiato.emit)
        lay.addWidget(self.casella_fisso)
        self.etichetta_larghezza = _etichetta("", "testoSecondario")
        lay.addWidget(self.etichetta_larghezza)
        pulsante = QPushButton("Ripristina larghezza")
        pulsante.clicked.connect(self.ripristinaLarghezza.emit)
        lay.addLayout(_riga(pulsante))
        self.corpo.addWidget(f)

    def mostra_larghezza(self, larghezza: int) -> None:
        self.etichetta_larghezza.setText(
            f"La barra di icone si allarga da sola quando ci passi sopra col mouse e si stringe quando esci; "
            f"con la puntina (o questa casella) resta allargata. Larghezza da allargata: {larghezza} px: si "
            f"regola trascinandone il bordo destro, doppio clic sul bordo per tornare a "
            f"{LARGHEZZA_MENU_PREDEFINITA} px.")

    # ====================================================== cartella dei dati
    def _costruisci_cartella(self) -> None:
        f, lay = _riquadro()
        lay.addWidget(_etichetta("Cartella dei dati", "titoloRiquadro"))
        lay.addWidget(_etichetta(
            "Qui ci sono l'archivio con tutti i tuoi dati e le copie automatiche. Se la cambi, l'app sposta "
            "tutto, controlla che la copia sia identica e solo dopo cancella la vecchia cartella.",
            "testoSecondario"))
        self.etichetta_cartella = _etichetta("", "percorso")
        self.etichetta_cartella.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.etichetta_cartella)
        self.etichetta_spazio = _etichetta("", "testoSecondario")
        lay.addWidget(self.etichetta_spazio)
        apri = QPushButton("Apri la cartella")
        apri.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.cartella_dati))))
        self.pulsante_cambia_cartella = QPushButton("Cambia cartella…")
        self.pulsante_cambia_cartella.clicked.connect(self.cambia_cartella)
        lay.addLayout(_riga(apri, self.pulsante_cambia_cartella))
        self.corpo.addWidget(f)

    @property
    def archivio(self) -> Path:
        return db.percorso_db()

    @property
    def cartella_dati(self) -> Path:
        return self.archivio.parent

    def _aggiorna_cartella(self) -> None:
        self.etichetta_cartella.setText(str(self.cartella_dati))
        self.etichetta_spazio.setText(f"Spazio occupato: {leggibile(srv_cartella.dimensione(self.cartella_dati))}")

    def cambia_cartella(self) -> None:
        if self._lavori_in_corso():
            return
        nuova = self.dialoghi.scegli_cartella(self, "Scegli la nuova cartella dei dati", self.cartella_dati.parent)
        if not nuova:
            return
        nuova = srv_cartella.cartella_per_i_dati(nuova)
        nome_archivio = self.archivio.name
        n = len(srv_cartella.file_dell_app(self.cartella_dati))
        copie = n - 1 if srv_cartella.percorso_archivio(self.cartella_dati).exists() else n
        descrizione = f"l'archivio e {copie} copie" if copie else "l'archivio"
        if not self.dialoghi.conferma(
                self, "Cambia cartella dei dati",
                f"Sposto i dati di Local Finance ({descrizione}, "
                f"{leggibile(srv_cartella.dimensione(self.cartella_dati))}) in:\n{nuova}\n\n"
                "Prima copio e verifico. Gli altri file della cartella attuale non vengono toccati.", si="Sposta"):
            return
        if self._lavori_in_corso():   # un lavoro può essere partito mentre sceglievi la cartella
            return
        try:
            with self._attesa():
                srv_cartella.sposta(self.cartella_dati, nuova)
        except srv_cartella.ErroreCartella as e:
            self.dialoghi.errore(self, "Cartella non cambiata", str(e))
            return
        except (OSError, sqlite3.Error) as e:
            log.warning("Spostamento della cartella non riuscito", exc_info=True)
            self.dialoghi.errore(self, "Cartella non cambiata", f"Spostamento non riuscito, i dati sono rimasti "
                                 f"dove erano.\n\nDettagli: {e}")
            return
        self.preferenze.cartella_dati = nuova
        self.preferenze.salva()
        os.environ["FINANZA_DB"] = str(Path(nuova) / nome_archivio)
        db.dimentica_preparazione()
        self._aggiorna_cartella()
        self.archivioCambiato.emit()
        self.avviso.emit("Dati spostati nella nuova cartella.")

    # ============================================================== esporta
    def _costruisci_esporta(self) -> None:
        f, lay = _riquadro()
        lay.addWidget(_etichetta("Esporta i dati", "titoloRiquadro"))
        lay.addWidget(_etichetta(
            "Per leggere o rielaborare i tuoi dati in Excel, LibreOffice o Google Fogli. Un foglio (o un file) "
            "per argomento: posizioni, operazioni, strumenti, prezzi, simulazioni, conti, movimenti, abbonamenti. "
            "Le chiavi delle fonti non vengono mai esportate.", "testoSecondario"))
        self.pulsante_excel = QPushButton("Esporta in Excel…")
        self.pulsante_excel.clicked.connect(lambda: self.esporta("excel"))
        self.pulsante_csv = QPushButton("Esporta in CSV…")
        self.pulsante_csv.clicked.connect(lambda: self.esporta("csv"))
        lay.addLayout(_riga(self.pulsante_excel, self.pulsante_csv))
        lay.addSpacing(6)
        lay.addWidget(_etichetta("Dove salvare esportazioni e copie", "sottotitolo"))
        self.etichetta_cartella_export = _etichetta("", "testoSecondario")
        lay.addWidget(self.etichetta_cartella_export)
        fissa = QPushButton("Usa sempre una cartella…")
        fissa.clicked.connect(self._scegli_cartella_fissa)
        self.pulsante_chiedi_sempre = QPushButton("Chiedi ogni volta")
        self.pulsante_chiedi_sempre.clicked.connect(self._togli_cartella_fissa)
        lay.addLayout(_riga(fissa, self.pulsante_chiedi_sempre))
        self.corpo.addWidget(f)

    def _aggiorna_esporta(self) -> None:
        fissa = self.preferenze.cartella_esportazioni
        if fissa:
            self.etichetta_cartella_export.setText(f"Sempre in: {fissa}")
        else:
            self.etichetta_cartella_export.setText(
                "Ogni volta con «Salva con nome»; la finestra si apre nell'ultima cartella usata.")
        self.pulsante_chiedi_sempre.setEnabled(bool(fissa))

    def _scegli_cartella_fissa(self) -> None:
        c = self.dialoghi.scegli_cartella(self, "Cartella per esportazioni e copie")
        if c:
            self.preferenze.cartella_esportazioni = c
            self._aggiorna_esporta()

    def _togli_cartella_fissa(self) -> None:
        self.preferenze.cartella_esportazioni = None
        self._aggiorna_esporta()

    def esporta(self, formato: str) -> Path | None:
        oggi = datetime.now().strftime("%Y-%m-%d")
        if formato == "excel":
            nome, filtro, funzione = f"Local Finance {oggi}.xlsx", "Cartella di lavoro Excel (*.xlsx)", srv_esporta.esporta_excel
        else:
            nome, filtro, funzione = f"Local Finance {oggi} CSV.zip", "Archivio di file CSV (*.zip)", srv_esporta.esporta_csv
        dest = self.dialoghi.salva_con_nome(self, "Esporta i dati", nome, filtro)
        if not dest:
            return None
        try:
            with self._attesa():
                funzione(dest)
        except Exception as e:
            log.exception("Esportazione non riuscita")
            self.dialoghi.errore(self, "Esportazione non riuscita", str(e))
            return None
        self.avviso.emit(f"Dati esportati in {dest}")
        return dest

    # ===================================================== copia di sicurezza
    def _costruisci_copie(self) -> None:
        f, lay = _riquadro()
        lay.addWidget(_etichetta("Copia di sicurezza", "titoloRiquadro"))
        lay.addWidget(_etichetta(
            "Un unico file .zip con tutto l'archivio e le preferenze, da conservare (per esempio su una chiavetta) "
            "e da cui ripristinare tutto con un clic. Puoi proteggerlo con una password.", "testoSecondario"))
        self.pulsante_crea_copia = QPushButton("Crea copia di sicurezza…")
        self.pulsante_crea_copia.setObjectName("principale")
        self.pulsante_crea_copia.clicked.connect(self.crea_copia)
        self.pulsante_ripristina = QPushButton("Ripristina da una copia…")
        self.pulsante_ripristina.clicked.connect(self.ripristina_copia)
        lay.addLayout(_riga(self.pulsante_crea_copia, self.pulsante_ripristina))
        self.casella_automatiche = QCheckBox(
            "Copia automatica una volta a settimana, alla chiusura (tiene le ultime 5 nella cartella dei dati)")
        self.casella_automatiche.toggled.connect(self._automatiche)
        lay.addWidget(self.casella_automatiche)
        self.etichetta_ultima_copia = _etichetta("", "testoSecondario")
        lay.addWidget(self.etichetta_ultima_copia)
        self.corpo.addWidget(f)

    def _automatiche(self, attivo: bool) -> None:
        self.preferenze.copie_automatiche = attivo

    def _aggiorna_copie(self) -> None:
        self.casella_automatiche.blockSignals(True)
        self.casella_automatiche.setChecked(self.preferenze.copie_automatiche)
        self.casella_automatiche.blockSignals(False)
        elenco = srv_copie.copie_automatiche(self.archivio)
        ultima = self.preferenze.ultima_copia_automatica
        if ultima:
            self.etichetta_ultima_copia.setText(
                f"Ultima copia automatica: {ultima:%d/%m/%Y alle %H:%M} · copie conservate: {len(elenco)}")
        else:
            self.etichetta_ultima_copia.setText("Nessuna copia automatica ancora: la prima si fa alla chiusura.")

    def crea_copia(self) -> Path | None:
        ok, password = self.dialoghi.nuova_password(self)
        if not ok:
            return None
        nome = f"Copia Local Finance {datetime.now():%Y-%m-%d %H%M}.zip"
        dest = self.dialoghi.salva_con_nome(self, "Salva la copia di sicurezza", nome, "Copia di sicurezza (*.zip)")
        if not dest:
            return None
        try:
            with self._attesa():
                self.preferenze.salva()
                srv_copie.crea(dest, self.archivio, self.preferenze.file, password)
        except Exception as e:
            log.exception("Copia non riuscita")
            self.dialoghi.errore(self, "Copia non riuscita", str(e))
            return None
        self.avviso.emit(f"Copia di sicurezza salvata{' con password' if password else ''}: {dest}")
        return dest

    def ripristina_copia(self) -> bool:
        if self._lavori_in_corso():
            return False
        file = self.dialoghi.apri_file(self, "Scegli la copia da ripristinare", "Copia di sicurezza (*.zip)")
        if not file:
            return False
        password = None
        for _ in range(3):
            try:
                scheda = srv_copie.leggi_scheda(file, password)
                break
            except srv_copie.PasswordRichiesta:
                password = self.dialoghi.chiedi_password(self, "Questa copia è protetta. Scrivi la password:")
            except srv_copie.PasswordErrata:
                password = self.dialoghi.chiedi_password(self, "Password errata. Riprova:")
            except srv_copie.ErroreCopia as e:
                self.dialoghi.errore(self, "Copia non valida", str(e))
                return False
            if password is None:
                return False
        else:
            self.dialoghi.errore(self, "Ripristino annullato", "Password errata per tre volte.")
            return False
        c = scheda.conteggi
        riepilogo = (f"Copia del {scheda.creata_leggibile} (Local Finance {scheda.versione_app}).\n\n"
                     f"Contiene: {c.get('posizioni', 0)} posizioni, {c.get('operazioni', 0)} operazioni, {c.get('strumenti', 0)} strumenti, "
                     f"{c.get('prezzi', 0)} prezzi, {c.get('conti', 0)} conti, {c.get('movimenti', 0)} movimenti, "
                     f"{c.get('abbonamenti', 0)} abbonamenti.\n\n"
                     "I dati attuali verranno sostituiti; prima ne salvo una copia nella cartella dei dati.")
        if not self.dialoghi.conferma(self, "Ripristina la copia", riepilogo, si="Ripristina"):
            return False
        if self._lavori_in_corso():   # un lavoro può essere partito mentre sceglievi la copia
            return False
        try:
            with self._attesa():
                self.preferenze.salva()
                _, salvataggio = srv_copie.ripristina(file, self.archivio, password, self.preferenze.file)
                self.preferenze.salva()
        except srv_copie.ErroreCopia as e:
            self.dialoghi.errore(self, "Ripristino non riuscito", f"{e}\n\nI dati attuali non sono stati toccati.")
            return False
        except (OSError, sqlite3.Error) as e:   # per esempio file bloccato da OneDrive o dall'antivirus
            log.warning("Ripristino non riuscito", exc_info=True)
            self.dialoghi.errore(self, "Ripristino non riuscito",
                                 "Non riesco a sostituire l'archivio: forse è bloccato da un altro programma "
                                 f"(OneDrive, antivirus). Riprova tra poco.\n\nDettagli: {e}")
            return False
        self.aggiorna_tutto()
        self.preferenzeRipristinate.emit()
        self.archivioCambiato.emit()
        extra = f"\n\nI dati di prima sono salvati in:\n{salvataggio}" if salvataggio else ""
        self.dialoghi.informa(self, "Ripristino completato", "Dati ripristinati e verificati." + extra)
        return True

    # ============================================================ fonti e chiavi
    def _costruisci_chiavi(self) -> None:
        f, lay = _riquadro()
        lay.addWidget(_etichetta("Fonti e chiavi", "titoloRiquadro"))
        lay.addWidget(_etichetta(
            "Chiavi gratuite delle fonti dei dati (facoltative). Sono custodite nella cassaforte delle credenziali "
            "di Windows, mai nell'archivio, nelle esportazioni o nelle copie. «Prova» fa una piccola richiesta "
            "alla fonte per controllare che la chiave funzioni.", "testoSecondario"))
        self.nota_cassaforte = _etichetta("", "notaErrore")
        lay.addWidget(self.nota_cassaforte)
        griglia = QGridLayout()
        griglia.setHorizontalSpacing(10)
        griglia.setVerticalSpacing(8)
        self.campi_chiave: dict[str, QLineEdit] = {}
        self.stati_chiave: dict[str, QLabel] = {}
        self.pulsanti_elimina: dict[str, QPushButton] = {}
        self.pulsanti_prova: dict[str, QPushButton] = {}
        self._prove: dict[str, Lavoro] = {}
        for i, fonte in enumerate(srv_chiavi.FONTI):
            nome = QLabel(f"<b>{fonte.nome}</b><br><span>{fonte.descrizione}</span>")
            nome.setTextFormat(Qt.TextFormat.RichText)
            nome.setWordWrap(True)
            nome.setMinimumWidth(200)
            campo = QLineEdit()
            campo.setObjectName(f"chiave_{fonte.chiave}")
            if fonte.segreta:
                campo.setEchoMode(QLineEdit.EchoMode.Password)
            campo.setMinimumWidth(220)
            campo.returnPressed.connect(lambda k=fonte.chiave: self.salva_chiave(k))
            salva = QPushButton("Salva")
            salva.clicked.connect(lambda _=False, k=fonte.chiave: self.salva_chiave(k))
            elimina = QPushButton("Elimina")
            elimina.clicked.connect(lambda _=False, k=fonte.chiave: self.elimina_chiave(k))
            prova = QPushButton("Prova")
            prova.clicked.connect(lambda _=False, k=fonte.chiave: self.prova_chiave(k))
            self.pulsanti_prova[fonte.chiave] = prova
            stato = QLabel()
            link = QLabel(f'<a href="{fonte.registrazione}">Come ottenerla</a>')
            link.setTextFormat(Qt.TextFormat.RichText)
            link.setOpenExternalLinks(True)
            for col, w in enumerate((nome, campo, salva, prova, elimina, stato, link)):
                griglia.addWidget(w, i, col)
            self.campi_chiave[fonte.chiave] = campo
            self.stati_chiave[fonte.chiave] = stato
            self.pulsanti_elimina[fonte.chiave] = elimina
        griglia.setColumnStretch(1, 1)
        lay.addLayout(griglia)
        self.casella_yahoo = QCheckBox(
            "Usa anche Yahoo Finance come ultima riserva (fonte non ufficiale: può smettere di funzionare "
            "o dare dati imprecisi)")
        self.casella_yahoo.toggled.connect(self._yahoo)
        lay.addWidget(self.casella_yahoo)
        self.casella_seduta = QCheckBox(
            "Con Yahoo, prezzi durante la seduta: a borsa aperta ogni 5 minuti per portafoglio, preferiti e titoli "
            "principali (ritardo di circa 15 minuti; al massimo 120 richieste al giorno)")
        self.casella_seduta.toggled.connect(self._seduta)
        lay.addWidget(self.casella_seduta)
        self.corpo.addWidget(f)

    def _seduta(self, acceso: bool) -> None:
        intraday.attiva(acceso)
        self.fontiCambiate.emit()
        self.avviso.emit("Prezzi della seduta accesi: a borsa aperta si aggiornano ogni 5 minuti." if acceso
                         else "Prezzi della seduta spenti: restano le chiusure.")

    def _yahoo(self, attivo: bool) -> None:
        dati.attiva_yahoo(attivo)
        self.casella_seduta.setEnabled(attivo)
        self.fontiCambiate.emit()
        self.avviso.emit("Yahoo Finance acceso come ultima riserva." if attivo else "Yahoo Finance spento.")

    def prova_chiave(self, nome: str) -> Lavoro | None:
        if nome in self._prove:
            return None
        if self.campi_chiave[nome].text().strip():
            self.salva_chiave(nome)
        try:
            presente = bool(srv_chiavi.leggi(nome))
        except srv_chiavi.ErroreCassaforte:
            presente = False
        if not presente:
            self.avviso.emit("Prima scrivi e salva la chiave.")
            return None
        stato = self.stati_chiave[nome]
        self._imposta_stato(stato, "Provo…", "testoSecondario")
        self.pulsanti_prova[nome].setEnabled(False)
        lavoro = Lavoro(aggiornamento.prova_fonte, nome, parent=self)
        lavoro.finito.connect(lambda msg, n=nome: self._esito_prova(n, True, msg))
        lavoro.errore.connect(lambda msg, n=nome: self._esito_prova(n, False, msg))
        lavoro.finished.connect(lambda n=nome: self._fine_prova(n))
        self._prove[nome] = lavoro
        lavoro.start()
        return lavoro

    def _esito_prova(self, nome: str, ok: bool, messaggio: str) -> None:
        stato = self.stati_chiave[nome]
        self._imposta_stato(stato, "Funziona" if ok else "Non funziona", "notaOk" if ok else "notaErrore")
        stato.setToolTip(messaggio)
        self.avviso.emit(messaggio)
        self.fontiCambiate.emit()

    def _fine_prova(self, nome: str) -> None:
        self._prove.pop(nome, None)
        self.pulsanti_prova[nome].setEnabled(True)

    @staticmethod
    def _imposta_stato(etichetta: QLabel, testo: str, nome: str) -> None:
        etichetta.setText(testo)
        etichetta.setObjectName(nome)
        etichetta.style().unpolish(etichetta)
        etichetta.style().polish(etichetta)

    def _aggiorna_chiavi(self) -> None:
        disponibile = srv_chiavi.disponibile()
        self.nota_cassaforte.setVisible(not disponibile)
        self.nota_cassaforte.setText("La cassaforte delle credenziali non è disponibile su questo computer: "
                                     "le chiavi non si possono salvare.")
        for f in srv_chiavi.FONTI:
            try:
                valore = srv_chiavi.leggi(f.chiave) if disponibile else None
            except srv_chiavi.ErroreCassaforte:
                valore = None
            campo, stato = self.campi_chiave[f.chiave], self.stati_chiave[f.chiave]
            campo.setEnabled(disponibile)
            campo.clear()
            if valore:
                campo.setPlaceholderText(
                    ("salvata " + srv_chiavi.mascherata(valore)) if f.segreta else f"salvato: {valore}")
                stato.setText("Salvata")
                stato.setObjectName("notaOk")
            else:
                campo.setPlaceholderText("incolla qui la chiave" if f.segreta else "Nome Cognome nome@esempio.it")
                stato.setText("Non impostata")
                stato.setObjectName("testoSecondario")
            stato.setToolTip("")
            stato.style().unpolish(stato)
            stato.style().polish(stato)
            self.pulsanti_elimina[f.chiave].setEnabled(bool(valore))
            self.pulsanti_prova[f.chiave].setEnabled(disponibile and f.chiave not in self._prove)
        self.casella_yahoo.blockSignals(True)
        self.casella_yahoo.setChecked(dati.yahoo_attivo())
        self.casella_yahoo.blockSignals(False)
        self.casella_seduta.blockSignals(True)
        self.casella_seduta.setChecked(str(db.leggi_impostazione(intraday.IMPOSTAZIONE_ATTIVO, "1")) == "1")
        self.casella_seduta.setEnabled(dati.yahoo_attivo())
        self.casella_seduta.blockSignals(False)

    def salva_chiave(self, nome: str) -> None:
        valore = self.campi_chiave[nome].text().strip()
        if not valore:
            self.avviso.emit("Scrivi o incolla prima la chiave.")
            return
        try:
            srv_chiavi.salva(nome, valore)
        except srv_chiavi.ErroreCassaforte as e:
            self.dialoghi.errore(self, "Chiave non salvata", str(e))
            return
        self._aggiorna_chiavi()
        self.fontiCambiate.emit()
        self.avviso.emit(f"{srv_chiavi.PER_CHIAVE[nome].nome}: salvata nella cassaforte di Windows.")

    def elimina_chiave(self, nome: str) -> None:
        try:
            srv_chiavi.elimina(nome)
        except srv_chiavi.ErroreCassaforte as e:
            self.dialoghi.errore(self, "Chiave non eliminata", str(e))
            return
        self._aggiorna_chiavi()
        self.fontiCambiate.emit()
        self.avviso.emit(f"{srv_chiavi.PER_CHIAVE[nome].nome}: eliminata.")

    # ============================================================= investimenti
    def _costruisci_investimenti(self) -> None:
        f, lay = _riquadro()
        lay.addWidget(_etichetta("Investimenti", "titoloRiquadro"))
        lay.addWidget(_etichetta(
            "Valori proposti quando aggiungi una posizione o calcoli quante azioni comprare; puoi sempre "
            "cambiarli caso per caso.", "testoSecondario"))
        self.campo_stop = QDoubleSpinBox()
        self.campo_stop.setRange(1, 50)
        self.campo_stop.setDecimals(1)
        self.campo_stop.setSingleStep(0.5)
        self.campo_stop.setSuffix(" %")
        self.campo_stop.valueChanged.connect(lambda v: self._salva_numero("stop_predefinito", v))
        self.campo_rischio = QDoubleSpinBox()
        self.campo_rischio.setRange(0.1, 10)
        self.campo_rischio.setDecimals(1)
        self.campo_rischio.setSingleStep(0.1)
        self.campo_rischio.setSuffix(" %")
        self.campo_rischio.valueChanged.connect(lambda v: self._salva_numero("rischio_operazione_pct", v))
        for campo in (self.campo_stop, self.campo_rischio):
            campo.setLocale(QLocale(QLocale.Language.Italian, QLocale.Country.Italy))
        self.campo_valuta = QComboBox()
        for v in db.VALUTE:
            self.campo_valuta.addItem(v)
        self.campo_valuta.currentTextChanged.connect(lambda v: db.scrivi_impostazione("valuta_base", v))
        griglia = QGridLayout()
        griglia.setHorizontalSpacing(12)
        for i, (testo, campo, spiegazione) in enumerate((
                ("Stop-loss predefinito", self.campo_stop, "Perdita dal massimo oltre la quale vendere."),
                ("Rischio per operazione", self.campo_rischio, "Quota del capitale che accetti di perdere se scatta lo stop."),
                ("Valuta di base", self.campo_valuta, "Valuta in cui vedi i totali."))):
            griglia.addWidget(QLabel(testo), i, 0)
            griglia.addWidget(campo, i, 1)
            griglia.addWidget(_etichetta(spiegazione, "testoSecondario"), i, 2)
        griglia.setColumnStretch(2, 1)
        lay.addLayout(griglia)
        self.corpo.addWidget(f)

    def _salva_numero(self, chiave: str, valore: float) -> None:
        db.scrivi_impostazione(chiave, f"{valore:.2f}")

    def _aggiorna_investimenti(self) -> None:
        for campo, chiave, predefinito in ((self.campo_stop, "stop_predefinito", STOP_PREDEFINITO),
                                           (self.campo_rischio, "rischio_operazione_pct", RISCHIO_PREDEFINITO)):
            campo.blockSignals(True)
            campo.setValue(db.leggi_numero(chiave, predefinito))
            campo.blockSignals(False)
        self.campo_valuta.blockSignals(True)
        self.campo_valuta.setCurrentText(db.leggi_impostazione("valuta_base", "EUR"))
        self.campo_valuta.blockSignals(False)

    # ================================================================= segnali
    def _costruisci_notifiche(self) -> None:
        f, lay = _riquadro()
        lay.addWidget(_etichetta("Notifiche", "titoloRiquadro"))
        self.casella_notifiche = QCheckBox("Quando scatta un avviso, mostra anche una notifica di Windows")
        self.casella_notifiche.setChecked(self.preferenze.booleano("notifiche/windows", True))
        self.casella_notifiche.toggled.connect(lambda v: self.preferenze.scrivi("notifiche/windows", "true" if v else "false"))
        lay.addWidget(self.casella_notifiche)
        lay.addWidget(_etichetta("Gli avvisi si controllano all'avvio e a ogni «Aggiorna dati»; compaiono comunque in "
                                 "«Da fare» nella Panoramica. Si creano dal Portafoglio o con «Avvisami quando…» in Analisi.",
                                 "testoSecondario"))
        self.corpo.addWidget(f)

    def _costruisci_bilancio(self) -> None:
        from .pagina_panoramica import PREF_PROMEMORIA_ESTRATTI, PREF_SOGLIA, SOGLIA_PREDEFINITA
        f, lay = _riquadro()
        lay.addWidget(_etichetta("Bilancio e promemoria", "titoloRiquadro"))
        riga = QHBoxLayout()
        riga.addWidget(QLabel("Avvisami di ogni spesa da almeno"))
        self.campo_soglia_spesa = QDoubleSpinBox()
        self.campo_soglia_spesa.setRange(0, 1_000_000)
        self.campo_soglia_spesa.setDecimals(0)
        self.campo_soglia_spesa.setSuffix(" €")
        self.campo_soglia_spesa.setSpecialValueText("mai")
        self.campo_soglia_spesa.setValue(float(self.preferenze.valore(PREF_SOGLIA, SOGLIA_PREDEFINITA)))
        self.campo_soglia_spesa.valueChanged.connect(lambda v: self.preferenze.scrivi(PREF_SOGLIA, f"{v:.0f}"))
        riga.addWidget(self.campo_soglia_spesa)
        riga.addStretch(1)
        lay.addLayout(riga)
        self.casella_promemoria_estratti = QCheckBox("Ricordami di importare gli estratti conto ogni mese")
        self.casella_promemoria_estratti.setChecked(self.preferenze.booleano(PREF_PROMEMORIA_ESTRATTI, True))
        self.casella_promemoria_estratti.toggled.connect(
            lambda v: self.preferenze.scrivi(PREF_PROMEMORIA_ESTRATTI, "true" if v else "false"))
        lay.addWidget(self.casella_promemoria_estratti)
        lay.addWidget(_etichetta("Le spese grandi degli ultimi 7 giorni e i promemoria compaiono in «Da fare» nella "
                                 "Panoramica. Il promemoria degli estratti parte dopo la prima importazione.",
                                 "testoSecondario"))
        self.corpo.addWidget(f)

    def _costruisci_segnali(self) -> None:
        f, lay = _riquadro()
        lay.addWidget(_etichetta("Segnali", "titoloRiquadro"))
        lay.addWidget(_etichetta(
            "Quali segnali cercare nei prezzi e dopo quanti giorni misurare cosa è successo. Quelli spenti non "
            "compaiono né in Analisi né sul grafico.", "testoSecondario"))
        riga = QHBoxLayout()
        riga.addWidget(QLabel("Orizzonte predefinito"))
        self.campo_orizzonte = QComboBox()
        for n, testo in ((5, "5 giorni di borsa (una settimana)"), (20, "20 giorni (un mese)"),
                         (60, "60 giorni (un trimestre)")):
            self.campo_orizzonte.addItem(testo, n)
        self.campo_orizzonte.currentIndexChanged.connect(self._orizzonte_segnali)
        riga.addWidget(self.campo_orizzonte)
        riga.addStretch(1)
        lay.addLayout(riga)
        griglia = QGridLayout()
        griglia.setHorizontalSpacing(18)
        self.caselle_segnali: dict[str, QCheckBox] = {}
        for i, sg in enumerate(motore_segnali.SEGNALI):
            freccia = "▲" if sg.direzione > 0 else "▼" if sg.direzione < 0 else "●"
            c = QCheckBox(f"{freccia} {sg.nome}")
            c.setToolTip(sg.spiegazione)
            c.toggled.connect(self._segnali_accesi)
            self.caselle_segnali[sg.chiave] = c
            griglia.addWidget(c, i // 2, i % 2)
        lay.addLayout(griglia)
        self.casella_spiegazioni = QCheckBox("Spiega l'affidabilità (da scarsa a molto buona) con un riquadro "
                                             "quando ci passi sopra con il mouse")
        self.casella_spiegazioni.setChecked(motore_segnali.spiegazioni_attive())
        self.casella_spiegazioni.toggled.connect(self._spiegazioni_segnali)
        lay.addWidget(self.casella_spiegazioni)
        tutti = QPushButton("Accendi tutti")
        tutti.clicked.connect(self._accendi_tutti_segnali)
        lay.addLayout(_riga(tutti))
        self.corpo.addWidget(f)

    def _orizzonte_segnali(self, *_):
        motore_segnali.imposta_orizzonte(self.campo_orizzonte.currentData())
        self.segnaliCambiati.emit()

    def _segnali_accesi(self, *_):
        spenti = {k for k, c in self.caselle_segnali.items() if not c.isChecked()}
        motore_segnali.imposta_spenti(spenti)
        self.segnaliCambiati.emit()

    def _spiegazioni_segnali(self, attive: bool) -> None:
        motore_segnali.imposta_spiegazioni(attive)
        self.segnaliCambiati.emit()

    def _accendi_tutti_segnali(self) -> None:
        motore_segnali.imposta_spenti(set())
        self._aggiorna_segnali()
        self.segnaliCambiati.emit()

    def _aggiorna_segnali(self) -> None:
        spenti = motore_segnali.spenti()
        for k, c in self.caselle_segnali.items():
            c.blockSignals(True)
            c.setChecked(k not in spenti)
            c.blockSignals(False)
        self.campo_orizzonte.blockSignals(True)
        self.campo_orizzonte.setCurrentIndex(max(0, self.campo_orizzonte.findData(motore_segnali.orizzonte())))
        self.campo_orizzonte.blockSignals(False)
        self.casella_spiegazioni.blockSignals(True)
        self.casella_spiegazioni.setChecked(motore_segnali.spiegazioni_attive())
        self.casella_spiegazioni.blockSignals(False)

    # ============================================================== versione 2
    def _costruisci_versione2(self) -> None:
        f, lay = _riquadro()
        lay.addWidget(_etichetta("Dati della versione 2", "titoloRiquadro"))
        lay.addWidget(_etichetta(
            "Se usavi la versione precedente, scegli il file «finanza.db» nella sua cartella «dati»: posizioni, "
            "strumenti e prezzi vengono aggiunti senza cancellare nulla, le chiavi passano nella cassaforte.",
            "testoSecondario"))
        b = QPushButton("Importa dati della versione 2…")
        b.clicked.connect(self.importa_versione2)
        lay.addLayout(_riga(b))
        self.corpo.addWidget(f)

    def importa_versione2(self) -> dict | None:
        file = self.dialoghi.apri_file(self, "Scegli l'archivio della versione 2", "Archivio della versione 2 (*.db)")
        if not file:
            return None
        try:
            with self._attesa():
                esito = srv_v2.importa(file)
        except (srv_v2.ErroreVersione2, srv_chiavi.ErroreCassaforte) as e:
            self.dialoghi.errore(self, "Importazione non riuscita", str(e))
            return None
        self.dialoghi.informa(
            self, "Importazione completata",
            f"Aggiunti: {esito['posizioni']} posizioni, {esito['strumenti']} strumenti, {esito['prezzi']} prezzi, "
            f"{esito['serie_macro']} valori macro, {esito['chiavi']} chiavi.")
        from finanza import operazioni
        operazioni.sincronizza()
        self.aggiorna_tutto()
        self.archivioCambiato.emit()
        return esito

    # ========================================================== aggiornamenti
    def _costruisci_aggiornamenti(self) -> None:
        from .servizi import aggiornamenti as srv_agg

        f, lay = _riquadro()
        lay.addWidget(_etichetta("Aggiornamenti e primo avvio", "titoloRiquadro"))
        lay.addWidget(_etichetta(
            "Il controllo legge solo la pagina pubblica delle versioni, senza inviare dati tuoi. Niente viene "
            "installato senza il tuo «Aggiorna»; prima di installare l'app verifica il file e fa una copia di "
            f"sicurezza. Versione installata: {__version__}.", "testoSecondario"))
        self.casella_aggiornamenti = QCheckBox("Controlla all'avvio se c'è una nuova versione (una volta al giorno)")
        self.casella_aggiornamenti.toggled.connect(self._aggiornamenti_cambiati)
        lay.addWidget(self.casella_aggiornamenti)
        self.ultimo_controllo = _etichetta("", "testoSecondario")
        lay.addWidget(self.ultimo_controllo)
        ora = QPushButton("Controlla ora")
        ora.clicked.connect(lambda: self.controllaAggiornamenti.emit())
        guidato = QPushButton("Riapri il primo avvio guidato…")
        guidato.clicked.connect(lambda: self.riapriPrimoAvvio.emit())
        pagina = QLabel(f"<a href='{srv_agg.PAGINA_RILASCI}'>Pagina delle versioni</a>")
        pagina.setOpenExternalLinks(True)
        lay.addLayout(_riga(ora, guidato, pagina))
        self.corpo.addWidget(f)

    def _aggiornamenti_cambiati(self, attivo: bool) -> None:
        self.preferenze.controlla_aggiornamenti = attivo
        self.preferenze.salva()

    def _aggiorna_aggiornamenti(self) -> None:
        p = self.preferenze
        self.casella_aggiornamenti.blockSignals(True)
        self.casella_aggiornamenti.setChecked(p.controlla_aggiornamenti)
        self.casella_aggiornamenti.blockSignals(False)
        u = p.ultimo_controllo_aggiornamenti
        self.ultimo_controllo.setText(f"Ultimo controllo: {u:%d/%m/%Y alle %H:%M}." if u else "Nessun controllo fatto finora.")

    # ================================================================ comune
    def _lavori_in_corso(self) -> bool:
        """True (con un messaggio) se c'è un lavoro in sottofondo: ripristino e spostamento aspettano."""
        if not Lavoro.attivi():
            return False
        self.dialoghi.informa(self, "Attendi un momento",
                              "C'è un aggiornamento dei dati in corso: questa operazione sarà disponibile "
                              "appena finisce.")
        return True

    @contextmanager
    def _attesa(self):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            yield
        finally:
            QApplication.restoreOverrideCursor()

    def aggiorna_tutto(self) -> None:
        self._aggiorna_aspetto()
        self.casella_fisso.blockSignals(True)
        self.casella_fisso.setChecked(self.preferenze.menu_fisso)
        self.casella_fisso.blockSignals(False)
        self.mostra_larghezza(self.preferenze.larghezza_menu)
        self._aggiorna_cartella()
        self._aggiorna_esporta()
        self._aggiorna_copie()
        self._aggiorna_chiavi()
        self._aggiorna_investimenti()
        self._aggiorna_segnali()
        self._aggiorna_aggiornamenti()
        self.tasse.mostra(self.preferenze.regole_fiscali)
        self.tasse.capitale.blockSignals(True)
        self.tasse.capitale.setValue(self.preferenze.capitale_ipotetico)
        self.tasse.capitale.blockSignals(False)

    def applica_tema(self, tema: Tema) -> None:
        self._aggiorna_aspetto()

    def segna_tema(self, chiave: str) -> None:  # compatibilità
        self._aggiorna_aspetto()

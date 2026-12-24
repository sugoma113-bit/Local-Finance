"""Finestra principale: barra laterale (icone che si allargano), barra superiore, pagine e avvisi."""

from __future__ import annotations

import logging
from datetime import datetime

from PySide6.QtCore import QEvent, QObject, QSize, Qt, QTimer
from PySide6.QtGui import QCloseEvent, QColor, QFont, QKeySequence, QPalette, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from finanza import aggiornamento, avvisi, db, intraday, mercato, operazioni

from . import NOME_APP, __version__
from .connessione import ControlloConnessione
from .dialoghi import Dialoghi
from .impostazioni import PaginaImpostazioni
from .lavori import Lavoro
from .pagina_assistente import PaginaAssistente
from .pagina_analisi import PaginaAnalisi
from .pagina_dati import PaginaDati, quando_leggibile, riadatta_tabelle
from .avvisi_ui import PREFERENZA_NOTIFICHE, Notifiche, testo_notifica
from .pagina_bilancio import PaginaBilancio
from .pagina_mercati import PaginaMercati
from .pagina_panoramica import PaginaPanoramica
from .pagina_pianifica import PaginaPianifica
from .pagina_portafoglio import PaginaPortafoglio
from .menu import LARGHEZZA_STRISCIA, BarraLaterale
from .preferenze import Preferenze
from .risorse import file_icona_colorata, icona, icona_app
from .servizi import copie as srv_copie
from .pagina_aiuto import PaginaAiuto
from .servizi import aggiornamenti as srv_agg
from .sezioni import SEZIONI, PaginaSegnaposto, sezione
from .temi import (
    CHIAVE_PERSONALIZZATO, SCALE_TESTO, Tema, con_daltonici, foglio_di_stile, imposta_tema_iniziale, tema,
    tema_personalizzato,
)

log = logging.getLogger(__name__)
DIMENSIONE_TESTO_BASE = 10


class Avviso(QLabel):
    """Breve messaggio in basso a destra che sparisce da solo."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("avviso")
        self.setWordWrap(True)
        self.setMaximumWidth(380)
        self.hide()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def mostra(self, testo: str, durata_ms: int = 3500) -> None:
        self.setText(testo)
        self.adjustSize()
        self.riposiziona()
        self.show()
        self.raise_()
        self._timer.start(durata_ms)

    def riposiziona(self) -> None:
        p = self.parentWidget()
        if p:
            self.move(p.width() - self.width() - 20, p.height() - self.height() - 20)


class BarraSuperiore(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("barraSuperiore")
        self.setFixedHeight(56)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(24, 0, 16, 0)
        lay.setSpacing(16)
        self.titolo = QLabel()
        self.titolo.setObjectName("titoloSezione")
        lay.addWidget(self.titolo)
        self.aiuto = QToolButton()
        self.aiuto.setObjectName("pulsanteAiuto")
        self.aiuto.setAutoRaise(True)
        self.aiuto.setFixedSize(30, 30)
        self.aiuto.setIconSize(QSize(18, 18))
        self.aiuto.setCursor(Qt.CursorShape.PointingHandCursor)
        self.aiuto.setToolTip("Aiuto di questa sezione (F1)")
        self.aiuto.setAccessibleName("Aiuto di questa sezione")
        lay.addWidget(self.aiuto)
        lay.addStretch(1)
        self.icona_stato = QLabel()
        self.stato = QLabel("Verifico la connessione…")
        self.stato.setObjectName("statoConnessione")
        lay.addWidget(self.icona_stato)
        lay.addWidget(self.stato)
        self.data = QLabel("Dati: nessun aggiornamento")
        self.data.setObjectName("dataDati")
        lay.addWidget(self.data)
        self.aggiorna = QPushButton("Aggiorna dati")
        self.aggiorna.setObjectName("principale")
        self.aggiorna.setCursor(Qt.CursorShape.PointingHandCursor)
        lay.addWidget(self.aggiorna)
        self._online: bool | None = None
        self._tema: Tema | None = None

    @property
    def online(self) -> bool | None:
        return self._online

    def mostra_ultimo_aggiornamento(self, iso: str | None) -> None:
        self.data.setText(f"Dati aggiornati {quando_leggibile(iso)}" if iso else "Dati: nessun aggiornamento")

    def in_aggiornamento(self, attivo: bool) -> None:
        self.aggiorna.setEnabled(True)
        self.aggiorna.setText("Annulla" if attivo else "Aggiorna dati")
        if attivo:
            self.data.setText("Preparo l'aggiornamento…")

    def mostra_avanzamento(self, fatti: int, totale: int, testo: str) -> None:
        self.data.setText(f"{min(fatti + 1, totale)} di {totale} · {testo}")

    def imposta_online(self, online: bool | None) -> None:
        self._online = online
        if online is None:
            self.stato.setText("Verifico la connessione…")
        else:
            self.stato.setText("Online" if online else "Offline · lavori sui dati salvati")
        self._ridisegna_icona()

    def _ridisegna_icona(self) -> None:
        if not self._tema:
            return
        t = self._tema
        if self._online is None:
            nome, colore = "wifi", t.testo_secondario
        elif self._online:
            nome, colore = "wifi", t.verde
        else:
            nome, colore = "wifi-off", t.giallo
        self.icona_stato.setPixmap(icona(nome, colore, lato=16).pixmap(16, 16))

    def applica_tema(self, t: Tema) -> None:
        self._tema = t
        self.aggiorna.setIcon(icona("refresh", t.su_principale, lato=16))
        self.aiuto.setIcon(icona("help", t.testo_secondario, lato=18))
        self._ridisegna_icona()


class FinestraPrincipale(QMainWindow):
    def __init__(self, preferenze: Preferenze | None = None, controllo_connessione: bool = True,
                 dialoghi: Dialoghi | None = None, copie_automatiche: bool = True,
                 controllo_aggiornamenti: bool = True):
        preferenze = preferenze or Preferenze()
        # la dimensione del testo salvata va impostata prima di creare la finestra e le pagine: i widget creati
        # prima resterebbero alla dimensione vecchia (all'avvio con «grande» metà interfaccia restava piccola)
        app = QApplication.instance()
        carattere = QFont(app.font())
        carattere.setPointSizeF(DIMENSIONE_TESTO_BASE * SCALE_TESTO.get(preferenze.dimensione_testo, 1.0))
        app.setFont(carattere)
        super().__init__()
        self.preferenze = preferenze
        self.dialoghi = dialoghi or Dialoghi(self.preferenze)
        self._copie_automatiche = copie_automatiche
        self.setWindowTitle(NOME_APP)
        self.setWindowIcon(icona_app())
        self.setMinimumSize(980, 640)
        self.resize(1280, 800)

        centrale = QWidget()
        centrale.setObjectName("centrale")
        self.setCentralWidget(centrale)
        self._centrale = centrale
        riga = QHBoxLayout(centrale)
        riga.setContentsMargins(0, 0, 0, 0)
        riga.setSpacing(0)
        self._riga = riga

        # posto riservato alla barra nel layout: largo quanto le icone, o quanto la barra se è fissata;
        # la barra vera sta sopra e, allargata ma non fissata, copre le pagine senza spostarle
        self._posto_barra = QWidget()
        self._posto_barra.setFixedWidth(LARGHEZZA_STRISCIA)
        riga.addWidget(self._posto_barra)
        self.barra_laterale = BarraLaterale(self.preferenze.larghezza_menu, parent=centrale)
        centrale.installEventFilter(self)

        destra = QVBoxLayout()
        destra.setContentsMargins(0, 0, 0, 0)
        destra.setSpacing(0)
        self.barra = BarraSuperiore()
        destra.addWidget(self.barra)
        self.pagine = QStackedWidget()
        destra.addWidget(self.pagine, 1)
        riga.addLayout(destra, 1)

        self.pagina: dict[str, QWidget] = {}
        imposta_tema_iniziale(self.tema_attivo())   # le pagine nascono già con il tema giusto
        for s in SEZIONI:
            if s.chiave == "impostazioni":
                p = PaginaImpostazioni(self.preferenze, self.dialoghi)
                p.aspettoCambiato.connect(self.applica_aspetto)
                p.menuFissoCambiato.connect(self.imposta_menu_fisso)
                p.ripristinaLarghezza.connect(self.ripristina_larghezza_menu)
                p.preferenzeRipristinate.connect(self._dopo_ripristino)
                self.pagina_impostazioni = p
            elif s.chiave == "aiuto":
                p = PaginaAiuto()
                p.riapriPrimoAvvio.connect(self.riapri_primo_avvio)
                p.controllaAggiornamenti.connect(lambda: self.controlla_aggiornamenti(manuale=True))
                self.pagina_aiuto = p
            elif s.chiave == "dati":
                p = PaginaDati(self.dialoghi)
                self.pagina_dati = p
            elif s.chiave == "analisi":
                p = PaginaAnalisi(self.preferenze, self.dialoghi)
                self.pagina_analisi = p
            elif s.chiave == "portafoglio":
                p = PaginaPortafoglio(self.preferenze, self.dialoghi)
                self.pagina_portafoglio = p
            elif s.chiave == "panoramica":
                p = PaginaPanoramica(self.preferenze)
                self.pagina_panoramica = p
            elif s.chiave == "bilancio":
                p = PaginaBilancio(self.preferenze, self.dialoghi)
                p.preferitoAggiunto.connect(self.prepara_preferito)
                self.pagina_bilancio = p
            elif s.chiave == "pianifica":
                p = PaginaPianifica(self.preferenze)
                self.pagina_pianifica = p
            elif s.chiave == "assistente":
                p = PaginaAssistente(self.preferenze)
                self.pagina_assistente = p
            elif s.chiave == "mercati":
                p = PaginaMercati(self.preferenze)
                p.analizzaStrumento.connect(self.analizza_da_catalogo)
                p.preferitoAggiunto.connect(self.prepara_preferito)
                p.fontiAttivate.connect(self._yahoo_da_mercati)
                p.apriFonti.connect(lambda: self.vai_a("impostazioni"))
                self.pagina_mercati = p
            else:
                p = PaginaSegnaposto(s)
            self.pagina[s.chiave] = p
            self.pagine.addWidget(p)

        self.avviso = Avviso(centrale)
        self.pagina_impostazioni.avviso.connect(self.avviso.mostra)
        self.pagina_dati.avviso.connect(self.avviso.mostra)
        self.pagina_analisi.avviso.connect(self.avviso.mostra)
        self.pagina_dati.datiCambiati.connect(self.pagina_analisi.ricarica_strumenti)
        self.pagina_analisi.datiCambiati.connect(self.pagina_dati.aggiorna_vista)
        self.pagina_impostazioni.segnaliCambiati.connect(self.pagina_analisi.segnali_cambiati)
        self.pagina_impostazioni.fontiCambiate.connect(self.pagina_dati.aggiorna_vista)
        self.pagina_impostazioni.archivioCambiato.connect(self.ricarica_pagine)
        self.pagina_impostazioni.controllaAggiornamenti.connect(lambda: self.controlla_aggiornamenti(manuale=True))
        self.pagina_impostazioni.riapriPrimoAvvio.connect(self.riapri_primo_avvio)
        self.pagina_impostazioni.fiscaleCambiato.connect(self._fiscale_cambiato)
        self.pagina_impostazioni.segnaliCambiati.connect(self.pagina_panoramica.aggiorna)
        po, pa = self.pagina_portafoglio, self.pagina_panoramica
        po.avviso.connect(self.avviso.mostra)
        po.datiCambiati.connect(pa.aggiorna)
        po.datiCambiati.connect(self.pagina_analisi.ricarica_strumenti)
        po.datiCambiati.connect(self.pagina_dati.aggiorna_vista)
        po.apriAnalisi.connect(self.apri_in_analisi)
        pa.vaiA.connect(self.vai_a)
        pa.apriAnalisi.connect(self.apri_in_analisi)
        pa.aggiungiOperazione.connect(self._prima_operazione)
        pa.creaDemo.connect(po.crea_demo)
        po.avvisiCambiati.connect(pa.aggiorna)
        pb = self.pagina_bilancio
        pb.avviso.connect(self.avviso.mostra)
        pb.datiCambiati.connect(pa.aggiorna)
        pb.creaDemo.connect(po.crea_demo)
        pb.cancellaDemo.connect(po.cancella_demo)
        po.datiCambiati.connect(pb.aggiorna)
        po.provaStop.connect(self.prova_stop)
        po.datiCambiati.connect(self.pagina_pianifica.aggiorna_fonti)
        self.pagina_analisi.avvisoRichiesto.connect(lambda t: po.avvisi.nuovo(t or None, self))
        self.pagina_pianifica.avviso.connect(self.avviso.mostra)
        self.notifiche = Notifiche(self)
        self.notifiche.clic.connect(lambda: (self.mostra_in_primo_piano(), self.vai_a("panoramica")))
        QTimer.singleShot(1500, self.controlla_avvisi)
        self.pagina_dati.datiCambiati.connect(self._prezzi_cambiati)
        self.pagina_analisi.datiCambiati.connect(self._prezzi_cambiati)
        self._aggiornamento: Lavoro | None = None

        # collegamenti
        bl = self.barra_laterale
        bl.sezioneScelta.connect(self.vai_a)
        bl.puntinaCambiata.connect(self.imposta_menu_fisso)
        bl.larghezzaCambiata.connect(self._larghezza_in_corso)
        bl.larghezzaConfermata.connect(self._larghezza_confermata)
        bl.espansioneCambiata.connect(lambda _: self.avviso.raise_())
        self.barra.aggiorna.clicked.connect(self.aggiorna_dati)
        self.barra.aiuto.clicked.connect(self.aiuto_sezione)
        QShortcut(QKeySequence(Qt.Key.Key_F1), self, activated=self.aiuto_sezione)
        QShortcut(QKeySequence(Qt.Key.Key_F5), self, activated=self.aggiorna_dati)
        for i, s_ in enumerate(SEZIONI[:9]):
            QShortcut(QKeySequence(f"Ctrl+{i + 1}"), self, activated=lambda c=s_.chiave: self.vai_a(c))
        self._controllo: Lavoro | None = None
        self.barra.mostra_ultimo_aggiornamento(aggiornamento.ultimo_aggiornamento())
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, activated=self._esc)
        QApplication.instance().installEventFilter(self)

        self._menu_fisso = False
        self._chiave_tema = self.preferenze.tema
        self.applica_aspetto()
        geometria = self.preferenze.geometria
        if geometria is not None:
            self.restoreGeometry(geometria)
        self.imposta_menu_fisso(self.preferenze.menu_fisso, salva=False)
        self.vai_a(self.preferenze.sezione, salva=False)

        self.connessione = ControlloConnessione(self)
        self.connessione.stato.connect(self.barra.imposta_online)
        self.connessione.stato.connect(self._connessione_cambiata)
        if controllo_connessione:
            self.connessione.avvia()
        self._quotazioni: Lavoro | None = None
        self._quotazioni_da_rifare = False
        self._preparazione: Lavoro | None = None
        self._preparazione_da_rifare = False
        self._seduta: Lavoro | None = None
        self._da_ridisegnare: set[str] = set()   # pagine da ridisegnare quando le apri (prezzi della seduta)
        self.pagina_impostazioni.fontiCambiate.connect(self._fonti_cambiate)
        if controllo_aggiornamenti:
            QTimer.singleShot(8000, self._controllo_automatico)
            # ogni pochi minuti un controllo locale: si scarica solo se una borsa ha chiuso una seduta nuova
            # (al massimo una volta all'ora), così la sera arrivano le chiusure del giorno
            self._timer_quotazioni = QTimer(self)
            self._timer_quotazioni.setInterval(5 * 60 * 1000)
            self._timer_quotazioni.timeout.connect(self._controllo_quotazioni)
            self._timer_quotazioni.start()
            # prezzi della seduta (borsa aperta): un primo giro poco dopo l'avvio, poi con il controllo qui sopra
            QTimer.singleShot(30_000, self.aggiorna_seduta_se_serve)

    # ---------------------------------------------------------------- sezioni
    @property
    def sezione_corrente(self) -> str:
        return self._sezione

    def vai_a(self, chiave: str, salva: bool = True) -> None:
        s = sezione(chiave)
        self._sezione = s.chiave
        self._ridisegna_se_serve(s.chiave)
        self.pagine.setCurrentWidget(self.pagina[s.chiave])
        self.barra.titolo.setText(s.titolo)
        self.barra_laterale.segna(s.chiave)
        self.setWindowTitle(f"{s.titolo} · {NOME_APP}")
        if salva:
            self.preferenze.sezione = s.chiave

    # ---------------------------------------------------------- barra laterale
    @property
    def menu_aperto(self) -> bool:
        """La barra laterale è allargata (al passaggio del mouse o fissata)."""
        return self.barra_laterale.espansa

    @property
    def menu_fisso(self) -> bool:
        return self._menu_fisso

    def apri_menu(self) -> None:
        self.barra_laterale.espandi()

    def chiudi_menu(self) -> None:
        self.barra_laterale.comprimi()

    def _posiziona_barra(self) -> None:
        self.barra_laterale.setGeometry(0, 0, self.barra_laterale.width(), self._centrale.height())
        self.barra_laterale.raise_()
        if getattr(self, "avviso", None) is not None:
            self.avviso.raise_()

    def imposta_menu_fisso(self, fisso: bool, salva: bool = True) -> None:
        fisso = bool(fisso)
        self._menu_fisso = fisso
        self.barra_laterale.fissa(fisso)
        if not fisso and not self.barra_laterale.underMouse():
            self.barra_laterale.comprimi()
        self._posto_barra.setFixedWidth(self.barra_laterale.larghezza_allargata if fisso else LARGHEZZA_STRISCIA)
        c = self.pagina_impostazioni.casella_fisso
        if c.isChecked() != fisso:
            c.blockSignals(True)
            c.setChecked(fisso)
            c.blockSignals(False)
        if salva:
            self.preferenze.menu_fisso = fisso

    def _larghezza_in_corso(self, larghezza: int) -> None:
        if self._menu_fisso:
            self._posto_barra.setFixedWidth(larghezza)
        self.pagina_impostazioni.mostra_larghezza(larghezza)

    def _larghezza_confermata(self, larghezza: int) -> None:
        self.preferenze.larghezza_menu = larghezza
        self.pagina_impostazioni.mostra_larghezza(self.preferenze.larghezza_menu)

    def ripristina_larghezza_menu(self) -> None:
        self.barra_laterale.ripristina_larghezza()

    def _esc(self) -> None:
        if self.menu_aperto and not self._menu_fisso:
            self.chiudi_menu()

    def eventFilter(self, oggetto: QObject, evento: QEvent) -> bool:
        if oggetto is self._centrale and evento.type() == QEvent.Type.Resize:
            self._posiziona_barra()
        # clic su una pagina con la barra allargata (non fissata): si stringe
        elif (evento.type() == QEvent.Type.MouseButtonPress and self.menu_aperto and not self._menu_fisso
                and isinstance(oggetto, QWidget) and oggetto.window() is self
                and not (oggetto is self.barra_laterale or self.barra_laterale.isAncestorOf(oggetto))):
            self.chiudi_menu()
        return False

    # ------------------------------------------------------------------- tema
    @property
    def tema_corrente(self) -> str:
        return self._chiave_tema

    def tema_attivo(self, chiave: str | None = None) -> Tema:
        """Il tema con tutte le scelte dell'utente (colori personalizzati, daltonici)."""
        p = self.preferenze
        chiave = chiave or p.tema
        t = (tema_personalizzato(p.colore_personalizzato, p.sfondo_personalizzato)
             if chiave == CHIAVE_PERSONALIZZATO else tema(chiave))
        return con_daltonici(t) if p.daltonici else t

    def applica_aspetto(self, chiave: str | None = None) -> None:
        """Applica a tutta l'app il tema (quello salvato, o «chiave» solo per questa volta)."""
        t = self.tema_attivo(chiave)
        scala = SCALE_TESTO.get(self.preferenze.dimensione_testo, 1.0)
        self._chiave_tema = t.chiave
        self._tema = t
        app = QApplication.instance()
        font = QFont(app.font())
        font.setPointSizeF(DIMENSIONE_TESTO_BASE * scala)
        app.setFont(font)
        tavolozza = app.palette()
        tavolozza.setColor(QPalette.ColorRole.Link, QColor(t.principale))
        tavolozza.setColor(QPalette.ColorRole.LinkVisited, QColor(t.principale))
        app.setPalette(tavolozza)
        app.setStyleSheet(foglio_di_stile(t, scala, file_icona_colorata("chevron-up", t.testo_secondario),
                                          file_icona_colorata("chevron-down", t.testo_secondario)))
        self.barra_laterale.applica_tema(t)
        self.barra.applica_tema(t)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)   # ridisegnare tutte le pagine richiede qualche secondo
        try:
            for p in self.pagina.values():
                p.applica_tema(t)
        finally:
            QApplication.restoreOverrideCursor()
        QTimer.singleShot(0, self, lambda: riadatta_tabelle(self))   # dopo che il nuovo stile è stato applicato

    def imposta_tema(self, chiave: str, salva: bool = True) -> None:
        if salva:
            self.preferenze.tema = chiave
            self.applica_aspetto()
        else:
            self.applica_aspetto(chiave)
        self.pagina_impostazioni._aggiorna_aspetto()

    def _dopo_ripristino(self) -> None:
        self.applica_aspetto()
        self.imposta_menu_fisso(self.preferenze.menu_fisso, salva=False)
        self.barra_laterale.imposta_larghezza(self.preferenze.larghezza_menu)
        self.pagina_impostazioni.aggiorna_tutto()

    # ------------------------------------------------------- aggiornamento
    @property
    def aggiornamento_in_corso(self) -> bool:
        return self._aggiornamento is not None

    def aggiorna_dati(self) -> Lavoro | None:
        """Pulsante «Aggiorna dati»: avvia l'aggiornamento in sottofondo, o lo annulla se è in corso."""
        if self._aggiornamento is not None:
            self._aggiornamento.annulla()
            self.barra.data.setText("Annullo dopo lo strumento in corso…")
            self.barra.aggiorna.setEnabled(False)
            return None
        if self.barra.online is False:
            self.avviso.mostra("Sei offline: l'app lavora sui dati già salvati. Riprova quando torna la connessione.")
            return None
        lavoro = Lavoro(aggiornamento.aggiorna_tutto, con_avanzamento=True, parent=self)
        lavoro.avanzamento.connect(self.barra.mostra_avanzamento)
        lavoro.finito.connect(self._fine_aggiornamento)
        lavoro.errore.connect(lambda m: self.avviso.mostra(f"Aggiornamento non riuscito: {m}", 8000))
        lavoro.finished.connect(self._lavoro_aggiornamento_finito)
        self._aggiornamento = lavoro
        self.barra.in_aggiornamento(True)
        lavoro.start()
        return lavoro

    def _fine_aggiornamento(self, esito: dict) -> None:
        self.pagina_dati.registra_esiti(esito["strumenti"])
        if esito.get("macro"):
            self.pagina_mercati.registra_esiti(esito["macro"])
        self.pagina_analisi.ricarica_strumenti()
        self._prezzi_cambiati()
        self.avviso.mostra(esito["riepilogo"], 8000)

    def _lavoro_aggiornamento_finito(self) -> None:
        self._aggiornamento = None
        self.barra.in_aggiornamento(False)
        self.barra.mostra_ultimo_aggiornamento(aggiornamento.ultimo_aggiornamento())

    def _prezzi_cambiati(self) -> None:
        """Nuovi prezzi o strumenti: avvisi controllati, poi portafoglio, panoramica, pianifica e mercati."""
        operazioni.sincronizza()
        scattati = self._controlla_senza_ridisegnare()
        self.pagina_portafoglio.aggiorna()
        self.pagina_panoramica.aggiorna()
        self.pagina_pianifica.aggiorna_fonti()
        self.pagina_mercati.aggiorna()
        self.pagina_bilancio.aggiorna()
        self._notifica(scattati)

    def _controlla_senza_ridisegnare(self) -> list[dict]:
        try:
            return avvisi.controlla()
        except Exception as e:  # noqa: BLE001 - un errore negli avvisi non deve bloccare l'app
            self.avviso.mostra(f"Controllo degli avvisi non riuscito: {e}")
            return []

    def controlla_avvisi(self) -> list[dict]:
        """Controllo all'avvio (o a richiesta): notifica gli avvisi scattati e aggiorna le pagine che li mostrano."""
        scattati = self._controlla_senza_ridisegnare()
        if scattati:
            self.pagina_portafoglio.avvisi.aggiorna()
            self.pagina_panoramica.aggiorna()
            self._notifica(scattati)
        return scattati

    def _notifica(self, scattati: list[dict]) -> None:
        if not scattati:
            return
        titolo, testo = testo_notifica(scattati)
        self.avviso.mostra(f"{titolo}. {testo.splitlines()[0]}", 10_000)
        if self.preferenze.booleano(PREFERENZA_NOTIFICHE, True):
            self.notifiche.invia(titolo, testo)

    def prova_stop(self, ticker: str) -> None:
        self.vai_a("pianifica")
        self.pagina_pianifica.scegli_scheda("stop")
        if ticker:
            self.pagina_pianifica.scegli_titolo_stop(ticker)

    def ricarica_pagine(self) -> None:
        """Archivio sostituito (ripristino, importazione, nuova cartella): tutte le pagine rileggono i dati."""
        self.pagina_dati.aggiorna_vista()
        self.pagina_analisi.ricarica_strumenti()
        self._prezzi_cambiati()

    def apri_in_analisi(self, ticker: str) -> None:
        self.pagina_analisi.ricarica_strumenti()
        if not db.ultimo_giorno(ticker):
            self.avviso.mostra(f"Per {ticker} non ci sono ancora prezzi: aggiungilo nella pagina Dati per analizzarlo.")
            return
        self.vai_a("analisi")
        self.pagina_analisi.mostra(ticker)

    def _prima_operazione(self) -> None:
        self.vai_a("portafoglio")
        self.pagina_portafoglio.aggiungi_operazione()

    def mostra_in_primo_piano(self) -> None:
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()

    def copia_automatica(self) -> None:
        """Alla chiusura: copia settimanale, se attiva. Un errore non blocca la chiusura."""
        if not (self._copie_automatiche and self.preferenze.copie_automatiche):
            return
        try:
            fatta = srv_copie.copia_automatica_se_serve(
                db.percorso_db(), self.preferenze.ultima_copia_automatica, self.preferenze.file)
            if fatta:
                self.preferenze.ultima_copia_automatica = datetime.now()
                log.info("Copia automatica: %s", fatta)
        except Exception:
            log.exception("Copia automatica non riuscita")

    def _fiscale_cambiato(self) -> None:
        self.pagina_analisi.aggiorna_netto()
        if len(getattr(self.pagina_portafoglio, "_operazioni", [])):
            self.pagina_portafoglio.aggiorna_netto()

    # --------------------------------------------------------------- catalogo
    def analizza_da_catalogo(self, codice: str) -> None:
        """Da Mercati → Cerca: apre lo strumento in Analisi; se non è salvato, propone di aggiungerlo."""
        self.vai_a("analisi")
        if db.strumento(codice):
            self.pagina_analisi.mostra(codice)
        else:
            self.pagina_analisi.aggiungi(codice)

    # ------------------------------------------------------------------ aiuto
    def aiuto_sezione(self) -> None:
        """F1 o «?»: guida della sezione in cui ci si trova."""
        chiave = self.sezione_corrente
        if chiave != "aiuto":
            self.pagina_aiuto.apri_guida(chiave)
        self.vai_a("aiuto")

    # ------------------------------------------------------------ primo avvio
    def avvia_partenza(self, partenza: str) -> None:
        """Esegue la scelta «Come vuoi iniziare?» del primo avvio guidato."""
        if partenza == "demo":
            self.pagina_portafoglio.crea_demo()
            self.vai_a("panoramica")
        elif partenza == "estratto":
            from finanza import bilancio
            self.vai_a("bilancio")
            if len(bilancio.conti()) == 0:
                self.avviso.mostra("Scegli qui i tuoi conti e premi «Crea i conti»: poi «Importa estratto».", 8000)
            else:
                self.pagina_bilancio.importa_estratto()
        elif partenza == "v2":
            self.vai_a("impostazioni")
            self.pagina_impostazioni.importa_versione2()
        else:
            self.vai_a("panoramica")

    def riapri_primo_avvio(self, esegui=None) -> None:
        from .primo_avvio import PrimoAvvio

        p = self.preferenze
        d = PrimoAvvio(self, cartella=p.cartella_dati, tema_attuale=p.tema, riaperto=True,
                       aggiornamenti=p.controlla_aggiornamenti or not p.aggiornamenti_scelti)
        (esegui or (lambda x: x.exec()))(d)
        scelte = d.scelte
        if d.tema_cambiato:
            self.imposta_tema(scelte.tema)
        else:
            self.applica_aspetto()  # toglie l'eventuale anteprima
        p.controlla_aggiornamenti = scelte.aggiornamenti
        p.salva()
        self.pagina_impostazioni.aggiorna_tutto()
        self.avvia_partenza(scelte.partenza)

    def mostra_novita_se_serve(self, esegui=None) -> bool:
        """Dopo un aggiornamento mostra le novità (una volta per versione)."""
        from .aggiornamenti_ui import DialogoNovita

        p = self.preferenze
        vista = p.ultima_versione_vista
        p.ultima_versione_vista = __version__
        p.salva()
        if not vista or not srv_agg.piu_recente(__version__, vista):
            return False
        d = DialogoNovita(vista, chiedi_aggiornamenti=not p.aggiornamenti_scelti, parent=self)
        (esegui or (lambda x: x.exec()))(d)
        if not p.aggiornamenti_scelti:
            p.controlla_aggiornamenti = d.casella_aggiornamenti.isChecked()
            p.salva()
            self.pagina_impostazioni.aggiorna_tutto()
        return True

    # -------------------------------------------------------- aggiornamenti
    # ------------------------------------------------------------- mercati
    def aggiorna_quotazioni_se_serve(self, forza: bool = False) -> Lavoro | None:
        """In sottofondo: chiusure dei titoli principali e dei preferiti, quando una borsa ne ha una nuova
        (al massimo una volta all'ora; subito con forza, per esempio dopo aver attivato una fonte)."""
        if self._quotazioni is not None:
            self._quotazioni_da_rifare = self._quotazioni_da_rifare or forza
            return None
        if self._aggiornamento is not None or self.barra.online is False \
                or not mercato.serve_aggiornare(forza=forza):
            return None
        lavoro = Lavoro(mercato.aggiorna, con_avanzamento=True, parent=self, forza=forza)
        lavoro.finito.connect(self._quotazioni_pronte)
        lavoro.finished.connect(self._quotazioni_terminate)
        self._quotazioni = lavoro
        lavoro.start()
        return lavoro

    def _quotazioni_pronte(self, *_) -> None:
        self.pagina_mercati.aggiorna_home()

    def _quotazioni_terminate(self) -> None:
        self._quotazioni = None
        self.pagina_mercati.aggiorna_home()
        if self._quotazioni_da_rifare and self.isVisible():
            self._quotazioni_da_rifare = False
            self.aggiorna_quotazioni_se_serve(forza=True)

    def _controllo_quotazioni(self) -> None:
        if self.isVisible():
            self.aggiorna_quotazioni_se_serve()
            self.aggiorna_seduta_se_serve()

    def aggiorna_seduta_se_serve(self) -> Lavoro | None:
        """A borsa aperta, ogni 5 minuti (o più, per non finire le richieste): prezzi della seduta di portafoglio,
        preferiti e principali da Yahoo, con ritardo di circa 15 minuti. Mai mentre «Aggiorna dati» lavora."""
        if self._seduta is not None or self._aggiornamento is not None or self.barra.online is False \
                or not self.isVisible():
            return None
        try:
            if not intraday.serve_aggiornare():
                return None
        except Exception as e:  # noqa: BLE001 — un controllo locale non deve fermare l'app
            log.warning("Controllo dei prezzi della seduta non riuscito: %s", e)
            return None
        lavoro = Lavoro(intraday.aggiorna, parent=self)
        lavoro.finito.connect(self._seduta_pronta)
        lavoro.finished.connect(self._seduta_terminata)
        self._seduta = lavoro
        lavoro.start()
        return lavoro

    def _seduta_pronta(self, esito=None) -> None:
        if not isinstance(esito, dict) or not esito.get("riusciti"):
            self.pagina_mercati.aggiorna_home()   # la riga di stato dice cosa non è andato
            return
        scattati = self._controlla_senza_ridisegnare()   # gli stop si controllano anche con i prezzi della seduta
        # si ridisegna subito solo la pagina che stai guardando; le altre quando le apri (ogni 5 minuti
        # ridisegnarle tutte bloccherebbe la finestra per quasi un secondo)
        self._da_ridisegnare |= {"portafoglio", "panoramica", "mercati"}
        self._ridisegna_se_serve(self._sezione)
        self._notifica(scattati)

    def _ridisegna_se_serve(self, chiave: str) -> None:
        if chiave not in getattr(self, "_da_ridisegnare", ()):
            return
        self._da_ridisegnare.discard(chiave)
        {"portafoglio": self.pagina_portafoglio.aggiorna, "panoramica": self.pagina_panoramica.aggiorna,
         "mercati": self.pagina_mercati.aggiorna_home}[chiave]()

    def _seduta_terminata(self) -> None:
        self._seduta = None

    def _forza_quotazioni_con_misura(self) -> None:
        """Tentativo immediato (fonte cambiata, connessione tornata) ma non più di uno ogni 15 minuti:
        la connessione che va e viene o le prove delle chiavi non devono consumare la quota delle fonti."""
        import time
        ora = time.monotonic()
        if ora - getattr(self, "_ultimo_forzato", -1e9) < 15 * 60:
            return
        self._ultimo_forzato = ora
        self.aggiorna_quotazioni_se_serve(forza=True)

    def _fonti_cambiate(self) -> None:
        """Fonte attivata o chiave salvata: Mercati si riempie subito, senza riavviare."""
        self.pagina_mercati.aggiorna_home()
        self._forza_quotazioni_con_misura()

    def _yahoo_da_mercati(self) -> None:
        self.pagina_impostazioni.aggiorna_tutto()   # la casella di Yahoo in Impostazioni resta allineata
        self.pagina_dati.aggiorna_vista()
        self.avviso.mostra("Yahoo Finance attivato: scarico i prezzi dei titoli…")
        self.aggiorna_quotazioni_se_serve(forza=True)

    def _connessione_cambiata(self, online) -> None:
        if online and getattr(self, "_era_offline", False) and self.isVisible():
            self._forza_quotazioni_con_misura()   # tornata la connessione: si riprova
        self._era_offline = online is False

    def prepara_preferito(self, codice: str = "") -> Lavoro | None:
        """Nuovi preferiti: simbolo di borsa e prezzi recenti, in sottofondo, un lavoro alla volta."""
        if self._preparazione is not None:
            self._preparazione_da_rifare = True
            return None
        self._preparazione_da_rifare = False
        lavoro = Lavoro(mercato.prepara_preferiti, parent=self)
        lavoro.finito.connect(self._quotazioni_pronte)
        lavoro.finished.connect(self._preparazione_terminata)
        self._preparazione = lavoro
        lavoro.start()
        return lavoro

    def _preparazione_terminata(self) -> None:
        self._preparazione = None
        if self._preparazione_da_rifare:
            self.prepara_preferito()

    def _controllo_automatico(self) -> None:
        if not self.isVisible():        # finestra già chiusa: niente lavori in sottofondo
            return
        self.aggiorna_quotazioni_se_serve()
        p = self.preferenze
        if p.controlla_aggiornamenti and srv_agg.e_ora_di_controllare(p.ultimo_controllo_aggiornamenti):
            self.controlla_aggiornamenti(manuale=False)

    def controlla_aggiornamenti(self, manuale: bool = False) -> Lavoro | None:
        if self._controllo is not None:
            return self._controllo
        lavoro = Lavoro(srv_agg.controlla, parent=self)
        # metodi della finestra (non lambda): così le risposte arrivano nel thread dell'interfaccia
        self._controllo_manuale = manuale
        lavoro.finito.connect(self._fine_controllo)
        lavoro.errore.connect(self._fine_controllo_errore)
        lavoro.finished.connect(self._controllo_terminato)
        self._controllo = lavoro
        if manuale:
            self.avviso.mostra("Controllo se c'è una nuova versione…")
        lavoro.start()
        return lavoro

    def _fine_controllo(self, rilascio) -> None:
        self._esito_controllo(rilascio, self._controllo_manuale)

    def _fine_controllo_errore(self, messaggio: str) -> None:
        self._errore_controllo(messaggio, self._controllo_manuale)

    def _controllo_terminato(self) -> None:
        self._controllo = None

    def _esito_controllo(self, rilascio, manuale: bool, esegui=None) -> None:
        p = self.preferenze
        p.ultimo_controllo_aggiornamenti = datetime.now()
        p.salva()
        self.pagina_impostazioni.aggiorna_tutto()
        if rilascio is None:
            if manuale:
                self.avviso.mostra(f"Hai già l'ultima versione ({__version__}).")
            return
        if not manuale and rilascio.versione == p.versione_saltata:
            log.info("Versione %s disponibile ma saltata dall'utente", rilascio.versione)
            return
        from .aggiornamenti_ui import DialogoAggiornamento

        d = DialogoAggiornamento(rilascio, p, self)
        (esegui or (lambda x: x.exec()))(d)
        if d.esito == "installato":
            self.close()
            QApplication.instance().quit()

    def _errore_controllo(self, messaggio: str, manuale: bool) -> None:
        log.info("Controllo aggiornamenti non riuscito: %s", messaggio)
        if manuale:
            self.dialoghi.errore(self, "Controllo non riuscito", messaggio)

    # ----------------------------------------------------------------- eventi
    def resizeEvent(self, evento) -> None:
        super().resizeEvent(evento)
        self.avviso.riposiziona()

    def showEvent(self, evento) -> None:
        super().showEvent(evento)
        # alla prima apparizione lo stile è applicato davvero: le tabelle riempite prima vanno rimisurate
        # (solo la prima volta: riaprire la finestra dall'icona non deve rifare il lavoro)
        if not getattr(self, "_tabelle_misurate", False):
            self._tabelle_misurate = True
            QTimer.singleShot(0, self, lambda: riadatta_tabelle(self))

    def closeEvent(self, evento: QCloseEvent) -> None:
        if Lavoro.attivi():   # aggiornamenti, prezzi di Mercati, ricerche: si fermano tutti, al massimo 5 s
            from PySide6.QtCore import QEventLoop
            from PySide6.QtWidgets import QMessageBox
            nota = QMessageBox(QMessageBox.Icon.Information, NOME_APP,
                               "Sto fermando l'aggiornamento in corso… (al massimo qualche secondo)",
                               QMessageBox.StandardButton.NoButton, self)
            nota.setModal(False)
            nota.show()
            QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                Lavoro.ferma_tutti(5000)
            finally:
                QApplication.restoreOverrideCursor()
                nota.close()
                nota.deleteLater()
        self.connessione.ferma()
        self.notifiche.nascondi()
        QApplication.instance().removeEventFilter(self)
        self.preferenze.geometria = self.saveGeometry()
        self.copia_automatica()
        self.preferenze.salva()
        super().closeEvent(evento)


def descrizione_versione() -> str:
    return f"{NOME_APP} {__version__}"

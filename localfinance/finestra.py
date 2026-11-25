"""Finestra principale: striscia di icone, menu completo, barra superiore, pagine e avvisi."""

from __future__ import annotations

import logging
from datetime import datetime

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QCloseEvent, QColor, QFont, QKeySequence, QPalette, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from finanza import aggiornamento, db, operazioni

from . import NOME_APP, __version__
from .connessione import ControlloConnessione
from .dialoghi import Dialoghi
from .impostazioni import PaginaImpostazioni
from .lavori import Lavoro
from .pagina_analisi import PaginaAnalisi
from .pagina_dati import PaginaDati, quando_leggibile
from .pagina_panoramica import PaginaPanoramica
from .pagina_portafoglio import PaginaPortafoglio
from .menu import LARGHEZZA_STRISCIA, MenuCompleto, StrisciaIcone
from .preferenze import Preferenze
from .risorse import file_icona_colorata, icona, icona_app
from .servizi import copie as srv_copie
from .sezioni import SEZIONI, PaginaAiuto, PaginaSegnaposto, sezione
from .temi import CHIAVE_PERSONALIZZATO, SCALE_TESTO, Tema, con_daltonici, foglio_di_stile, tema, tema_personalizzato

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
        self._ridisegna_icona()


class FinestraPrincipale(QMainWindow):
    def __init__(self, preferenze: Preferenze | None = None, controllo_connessione: bool = True,
                 dialoghi: Dialoghi | None = None, copie_automatiche: bool = True):
        super().__init__()
        self.preferenze = preferenze or Preferenze()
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

        self.striscia = StrisciaIcone()
        riga.addWidget(self.striscia)

        self.menu = MenuCompleto(self.preferenze.larghezza_menu)
        self.menu.hide()

        destra = QVBoxLayout()
        destra.setContentsMargins(0, 0, 0, 0)
        destra.setSpacing(0)
        self.barra = BarraSuperiore()
        destra.addWidget(self.barra)
        self.pagine = QStackedWidget()
        destra.addWidget(self.pagine, 1)
        riga.addLayout(destra, 1)

        self.pagina: dict[str, QWidget] = {}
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
        self.pagina_dati.datiCambiati.connect(self._prezzi_cambiati)
        self.pagina_analisi.datiCambiati.connect(self._prezzi_cambiati)
        self._aggiornamento: Lavoro | None = None

        # collegamenti
        self.striscia.sezioneScelta.connect(self.vai_a)
        self.striscia.menuRichiesto.connect(self.alterna_menu)
        self.menu.sezioneScelta.connect(self.vai_a)
        self.menu.puntinaCambiata.connect(self.imposta_menu_fisso)
        self.menu.larghezzaCambiata.connect(self._larghezza_in_corso)
        self.menu.larghezzaConfermata.connect(self._larghezza_confermata)
        self.barra.aggiorna.clicked.connect(self.aggiorna_dati)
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
        if controllo_connessione:
            self.connessione.avvia()

    # ---------------------------------------------------------------- sezioni
    @property
    def sezione_corrente(self) -> str:
        return self._sezione

    def vai_a(self, chiave: str, salva: bool = True) -> None:
        s = sezione(chiave)
        self._sezione = s.chiave
        self.pagine.setCurrentWidget(self.pagina[s.chiave])
        self.barra.titolo.setText(s.titolo)
        self.striscia.segna(s.chiave)
        self.menu.segna(s.chiave)
        self.setWindowTitle(f"{s.titolo} · {NOME_APP}")
        if not self._menu_fisso:
            self.chiudi_menu()
        if salva:
            self.preferenze.sezione = s.chiave

    # ------------------------------------------------------------------- menu
    @property
    def menu_aperto(self) -> bool:
        return self.menu.isVisible()

    @property
    def menu_fisso(self) -> bool:
        return self._menu_fisso

    def alterna_menu(self) -> None:
        if self._menu_fisso:
            # fissato: il ☰ lo sblocca e lo richiude
            self.imposta_menu_fisso(False)
            self.chiudi_menu()
        elif self.menu_aperto:
            self.chiudi_menu()
        else:
            self.apri_menu()

    def apri_menu(self) -> None:
        if self._menu_fisso:
            return
        self.menu.setParent(self._centrale)
        self._posiziona_menu_sovrapposto()
        self.menu.show()
        self.menu.raise_()
        self.avviso.raise_()
        self.striscia.pulsante_menu.setChecked(True)

    def chiudi_menu(self) -> None:
        if self._menu_fisso:
            return
        self.menu.hide()
        self.striscia.pulsante_menu.setChecked(False)

    def _posiziona_menu_sovrapposto(self) -> None:
        self.menu.setGeometry(LARGHEZZA_STRISCIA, 0, self.menu.width(), self._centrale.height())

    def imposta_menu_fisso(self, fisso: bool, salva: bool = True) -> None:
        fisso = bool(fisso)
        self._menu_fisso = fisso
        if fisso:
            self.menu.setParent(self._centrale)
            self._riga.insertWidget(1, self.menu)
            self.menu.show()
            self.striscia.pulsante_menu.setChecked(True)
        else:
            self._riga.removeWidget(self.menu)
            self.menu.setParent(self._centrale)
            self.menu.hide()
            self.striscia.pulsante_menu.setChecked(False)
        for widget, valore in ((self.menu.puntina, fisso), (self.pagina_impostazioni.casella_fisso, fisso)):
            if widget.isChecked() != valore:
                widget.blockSignals(True)
                widget.setChecked(valore)
                widget.blockSignals(False)
        self.menu._aggiorna_puntina()
        if salva:
            self.preferenze.menu_fisso = fisso

    def _larghezza_in_corso(self, larghezza: int) -> None:
        if self.menu_aperto and not self._menu_fisso:
            self._posiziona_menu_sovrapposto()
        self.pagina_impostazioni.mostra_larghezza(larghezza)

    def _larghezza_confermata(self, larghezza: int) -> None:
        self.preferenze.larghezza_menu = larghezza
        self.pagina_impostazioni.mostra_larghezza(self.preferenze.larghezza_menu)

    def ripristina_larghezza_menu(self) -> None:
        self.menu._ripristina()

    def _esc(self) -> None:
        if self.menu_aperto and not self._menu_fisso:
            self.chiudi_menu()

    def eventFilter(self, oggetto: QObject, evento: QEvent) -> bool:
        # clic fuori dal menu sovrapposto: si richiude
        if (evento.type() == QEvent.Type.MouseButtonPress and self.menu_aperto and not self._menu_fisso
                and isinstance(oggetto, QWidget) and oggetto.window() is self):
            if not (self.menu.isAncestorOf(oggetto) or oggetto is self.menu
                    or oggetto is self.striscia.pulsante_menu):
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
        self.striscia.applica_tema(t)
        self.menu.applica_tema(t)
        self.barra.applica_tema(t)
        for p in self.pagina.values():
            p.applica_tema(t)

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
        self.menu.imposta_larghezza(self.preferenze.larghezza_menu)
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
        self.pagina_analisi.ricarica_strumenti()
        self._prezzi_cambiati()
        self.avviso.mostra(esito["riepilogo"], 8000)

    def _lavoro_aggiornamento_finito(self) -> None:
        self._aggiornamento = None
        self.barra.in_aggiornamento(False)
        self.barra.mostra_ultimo_aggiornamento(aggiornamento.ultimo_aggiornamento())

    def _prezzi_cambiati(self) -> None:
        """Nuovi prezzi o strumenti: portafoglio e panoramica si ricalcolano."""
        operazioni.sincronizza()
        self.pagina_portafoglio.aggiorna()
        self.pagina_panoramica.aggiorna()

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

    # ----------------------------------------------------------------- eventi
    def resizeEvent(self, evento) -> None:
        super().resizeEvent(evento)
        if self.menu_aperto and not self._menu_fisso:
            self._posiziona_menu_sovrapposto()
        self.avviso.riposiziona()

    def closeEvent(self, evento: QCloseEvent) -> None:
        if self._aggiornamento is not None:
            self._aggiornamento.annulla()
            self._aggiornamento.wait(30000)
        self.connessione.ferma()
        QApplication.instance().removeEventFilter(self)
        self.preferenze.geometria = self.saveGeometry()
        self.copia_automatica()
        self.preferenze.salva()
        super().closeEvent(evento)


def descrizione_versione() -> str:
    return f"{NOME_APP} {__version__}"

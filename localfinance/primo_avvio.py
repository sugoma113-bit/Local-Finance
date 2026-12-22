"""Primo avvio guidato: cinque passi brevi, ognuno si può saltare.

1. Benvenuto  2. Cartella dei dati  3. Tema  4. Come vuoi iniziare  5. Aggiornamenti

La procedura si apre una sola volta (al primo avvio) e si può riaprire dall'Aiuto o dalle
Impostazioni; riaperta, salta il passo della cartella (che si cambia in Impostazioni, con lo
spostamento verificato dei file).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from . import NOME_APP
from .risorse import file_icona_colorata, icona_app
from .servizi import cartella as srv_cartella
from .temi import TEMI, TEMA_PREDEFINITO, foglio_di_stile, tema

PARTENZE = (
    ("vuoto", "Parto da zero", "Aggiungerò io conti e investimenti quando mi servono."),
    ("demo", "Provo con i dati dimostrativi",
     "Titoli, conti e movimenti inventati e segnati «DEMO», per esplorare l'app. Si cancellano con un clic."),
    ("estratto", "Importo un estratto conto",
     "Trade Republic, Revolut, PayPal o Poste: scegli i tuoi conti e poi importi il file."),
    ("v2", "Importo i dati della versione 2",
     "Se usavi la versione precedente: posizioni, strumenti e prezzi vengono aggiunti senza cancellare nulla."),
)


@dataclass
class Scelte:
    cartella: Path
    tema: str = TEMA_PREDEFINITO
    partenza: str = "vuoto"
    aggiornamenti: bool = True


def _testo(t: str, nome: str | None = None) -> QLabel:
    l = QLabel(t)
    l.setWordWrap(True)
    if nome:
        l.setObjectName(nome)
    return l


class PrimoAvvio(QDialog):
    def __init__(self, parent=None, cartella: Path | None = None, tema_attuale: str = TEMA_PREDEFINITO,
                 aggiornamenti: bool = True, riaperto: bool = False, scegli_cartella=None):
        super().__init__(parent)
        self.riaperto = riaperto
        self._scegli = scegli_cartella
        self._foglio_iniziale = QApplication.instance().styleSheet()
        self.setWindowTitle(f"Benvenuto in {NOME_APP}" if not riaperto else "Primo avvio guidato")
        self.setWindowIcon(icona_app())
        self.setMinimumSize(640, 460)
        self.setObjectName("contenuti")  # stesso sfondo delle pagine interne, senza riquadri a contrasto
        self.scelte = Scelte(cartella=Path(cartella or srv_cartella.cartella_predefinita()),
                             tema=tema_attuale if tema_attuale in TEMI or riaperto else TEMA_PREDEFINITO,
                             aggiornamenti=aggiornamenti)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 24, 28, 20)
        lay.setSpacing(14)
        self.passo_testo = _testo("", "testoSecondario")
        lay.addWidget(self.passo_testo)
        self.pagine = QStackedWidget()
        lay.addWidget(self.pagine, 1)
        self._passi: list[tuple[str, QWidget]] = [("benvenuto", self._benvenuto())]
        if not riaperto:
            self._passi.append(("cartella", self._cartella()))
        self._passi += [("tema", self._tema()), ("partenza", self._partenza()), ("aggiornamenti", self._aggiornamenti())]
        for _, w in self._passi:
            self.pagine.addWidget(w)

        riga = QHBoxLayout()
        self.salta = QPushButton("Salta e inizia")
        self.salta.setToolTip("Tiene le scelte fatte finora e quelle predefinite per i passi restanti.")
        self.salta.clicked.connect(self.accept)
        self.indietro = QPushButton("Indietro")
        self.indietro.clicked.connect(lambda: self.vai(self.pagine.currentIndex() - 1))
        self.avanti = QPushButton("Avanti")
        self.avanti.setObjectName("principale")
        self.avanti.setDefault(True)
        self.avanti.clicked.connect(self._avanti)
        riga.addWidget(self.salta)
        riga.addStretch(1)
        riga.addWidget(self.indietro)
        riga.addWidget(self.avanti)
        lay.addLayout(riga)
        self.tema_cambiato = False  # riaperta: il tema (anche personalizzato) si tocca solo se l'utente lo cambia
        if not riaperto:
            self._anteprima(self.scelte.tema)
        self.vai(0)

    # ------------------------------------------------------------- passi
    @property
    def chiavi_passi(self) -> list[str]:
        return [k for k, _ in self._passi]

    @property
    def passo(self) -> str:
        return self._passi[self.pagine.currentIndex()][0]

    def vai(self, indice: int) -> None:
        indice = max(0, min(indice, len(self._passi) - 1))
        self.pagine.setCurrentIndex(indice)
        ultimo = indice == len(self._passi) - 1
        self.indietro.setEnabled(indice > 0)
        self.avanti.setText("Inizia" if ultimo else "Avanti")
        self.salta.setVisible(not ultimo)
        self.passo_testo.setText(f"Passo {indice + 1} di {len(self._passi)}")

    def _avanti(self) -> None:
        if self.passo == "cartella" and not self._cartella_valida():
            return
        if self.pagine.currentIndex() == len(self._passi) - 1:
            self.accept()
        else:
            self.vai(self.pagine.currentIndex() + 1)

    def accept(self) -> None:
        if "cartella" in self.chiavi_passi and not self._cartella_valida():
            self.vai(self.chiavi_passi.index("cartella"))
            return
        self.scelte.partenza = next((k for k, rb in self.scelte_partenza.items() if rb.isChecked()), "vuoto")
        self.scelte.aggiornamenti = self.casella_aggiornamenti.isChecked()
        super().accept()

    def reject(self) -> None:
        """Chiudere la finestra equivale a «Salta»: l'app parte con le scelte predefinite."""
        self.accept()

    def done(self, codice: int) -> None:
        # l'anteprima del tema la toglie chi applica davvero le scelte (la finestra principale)
        if codice != QDialog.DialogCode.Accepted:
            QApplication.instance().setStyleSheet(self._foglio_iniziale)
        super().done(codice)

    # ------------------------------------------------------------ pagine
    def _pagina(self, titolo: str, testo: str) -> tuple[QWidget, QVBoxLayout]:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(12)
        v.addWidget(_testo(titolo, "titoloPagina"))
        if testo:
            v.addWidget(_testo(testo, "testoSecondario"))
        return w, v

    def _benvenuto(self) -> QWidget:
        w, v = self._pagina(f"Benvenuto in {NOME_APP}",
                            "Il tuo aiuto per seguire investimenti, conti e spese. Prima di iniziare, tre cose:")
        for titolo, testo in (
            ("I tuoi dati restano sul tuo computer.",
             "Niente account, niente cloud: l'archivio sta in una cartella che scegli tu."),
            ("Internet serve solo per scaricare prezzi e dati di mercato.",
             "Da fonti ufficiali (BCE, FRED, SEC e altre). Senza connessione il resto funziona lo stesso."),
            ("Ti aiuta a ragionare, non decide per te.",
             "Mostra numeri, storia e scenari: non dà certezze e non è consulenza finanziaria."),
        ):
            v.addWidget(_testo(f"<b>{titolo}</b><br>{testo}"))
        v.addStretch(1)
        v.addWidget(_testo("Ci vuole meno di un minuto e ogni passo si può saltare.", "testoSecondario"))
        return w

    def _cartella(self) -> QWidget:
        w, v = self._pagina("Dove salvo i tuoi dati?",
                            "Scegli una cartella sul tuo computer. Puoi cambiarla più avanti in Impostazioni: "
                            "l'app sposta i file e controlla che la copia sia identica.")
        riquadro = QFrame()
        riquadro.setObjectName("riquadro")
        r = QHBoxLayout(riquadro)
        r.setContentsMargins(16, 12, 16, 12)
        self.etichetta_cartella = _testo("")
        self.etichetta_cartella.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        r.addWidget(self.etichetta_cartella, 1)
        cambia = QPushButton("Cambia…")
        cambia.clicked.connect(self.cambia_cartella)
        r.addWidget(cambia)
        v.addWidget(riquadro)
        self.stato_cartella = _testo("", "testoSecondario")
        v.addWidget(self.stato_cartella)
        v.addStretch(1)
        self._mostra_cartella()
        return w

    def cambia_cartella(self) -> None:
        if self._scegli is None:
            from .dialoghi import Dialoghi
            from .preferenze import Preferenze
            scelta = Dialoghi(Preferenze()).scegli_cartella(self, "Cartella dei dati", self.scelte.cartella.parent)
        else:
            scelta = self._scegli()
        if scelta:
            self.scelte.cartella = srv_cartella.cartella_per_i_dati(scelta)
            self._sottocartella = self.scelte.cartella != Path(scelta)
            self._mostra_cartella()

    def _mostra_cartella(self) -> None:
        c = self.scelte.cartella
        self.etichetta_cartella.setText(str(c))
        if srv_cartella.percorso_archivio(c).exists():
            self.stato_cartella.setText("In questa cartella c'è già un archivio di Local Finance: lo userò così com'è, "
                                        "senza cancellare nulla.")
        elif getattr(self, "_sottocartella", False):
            self.stato_cartella.setText("La cartella scelta contiene già altri file: metto i dati nella sottocartella "
                                        "«Local Finance», così restano separati dai tuoi file.")
        elif c.exists():
            self.stato_cartella.setText("La cartella esiste: aggiungerò lì il nuovo archivio.")
        else:
            self.stato_cartella.setText("La cartella non esiste ancora: la creerò io.")

    def _cartella_valida(self) -> bool:
        c = self.scelte.cartella
        try:
            c.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        if srv_cartella.stato(c) == "ok":
            return True
        self.stato_cartella.setText("<b>In questa cartella non posso salvare.</b> Scegline un'altra (per esempio "
                                    "dentro «Documenti»).")
        return False

    def _tema(self) -> QWidget:
        w, v = self._pagina("Scegli i colori",
                            "Entrambi i temi sono scuri e riposano la vista. L'anteprima è dal vivo; in Impostazioni "
                            "puoi anche scegliere un colore tuo, la dimensione del testo e i colori per daltonici.")
        self._gruppo_tema = QButtonGroup(self)
        self.scelte_tema: dict[str, QRadioButton] = {}
        for chiave in ("B", "A"):
            t = TEMI[chiave]
            riga = QHBoxLayout()
            rb = QRadioButton(t.nome + ("  (predefinito)" if chiave == TEMA_PREDEFINITO else ""))
            rb.setChecked(chiave == self.scelte.tema)
            rb.toggled.connect(lambda attivo, c=chiave: attivo and self._scegli_tema(c))
            self._gruppo_tema.addButton(rb)
            self.scelte_tema[chiave] = rb
            riga.addWidget(rb)
            for colore in (t.sfondo, t.superficie, t.principale, t.verde, t.rosso):
                c = QLabel()
                c.setFixedSize(22, 22)
                c.setStyleSheet(f"background:{colore}; border:1px solid {t.bordo}; border-radius:4px;")
                riga.addWidget(c)
            riga.addStretch(1)
            v.addLayout(riga)
        if self.scelte.tema not in TEMI:
            v.addWidget(_testo("Ora usi un tema personalizzato: resta com'è finché non ne scegli uno qui.",
                               "testoSecondario"))
        v.addStretch(1)
        return w

    def _scegli_tema(self, chiave: str) -> None:
        self.tema_cambiato = True
        self._anteprima(chiave)

    def _anteprima(self, chiave: str) -> None:
        self.scelte.tema = chiave
        t = tema(chiave)
        QApplication.instance().setStyleSheet(foglio_di_stile(
            t, 1.0, file_icona_colorata("chevron-up", t.testo_secondario),
            file_icona_colorata("chevron-down", t.testo_secondario)))

    def _partenza(self) -> QWidget:
        w, v = self._pagina("Come vuoi iniziare?", "")
        self._gruppo_partenza = QButtonGroup(self)
        self.scelte_partenza: dict[str, QRadioButton] = {}
        for chiave, titolo, spiegazione in PARTENZE:
            rb = QRadioButton(titolo)
            rb.setChecked(chiave == self.scelte.partenza)
            self._gruppo_partenza.addButton(rb)
            self.scelte_partenza[chiave] = rb
            v.addWidget(rb)
            s = _testo(spiegazione, "testoSecondario")
            s.setContentsMargins(26, 0, 0, 6)
            v.addWidget(s)
        v.addStretch(1)
        return w

    def _aggiornamenti(self) -> QWidget:
        w, v = self._pagina("Aggiornamenti", "L'app può controllare da sola se è uscita una versione nuova.")
        self.casella_aggiornamenti = QCheckBox("Controlla all'avvio se c'è una nuova versione (al massimo una volta al giorno)")
        self.casella_aggiornamenti.setChecked(self.scelte.aggiornamenti)
        v.addWidget(self.casella_aggiornamenti)
        for testo in (
            "Il controllo legge soltanto la pagina pubblica delle versioni: non viene inviato nessun tuo dato.",
            "Non installa nulla da sola: ti mostra le novità e aspetta il tuo «Aggiorna».",
            "Prima di installare verifica che il file scaricato sia integro e fa una copia di sicurezza dei tuoi dati.",
            "Puoi cambiare idea quando vuoi in Impostazioni, o controllare a mano dall'Aiuto.",
        ):
            v.addWidget(_testo("•  " + testo, "testoSecondario"))
        v.addStretch(1)
        return w

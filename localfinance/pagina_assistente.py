"""Assistente (tappa I): domande sui tuoi dati a un modello che gira sul tuo PC (Ollama), con tre ruoli che si
controllano: l'analista risponde con gli strumenti dell'app, il verificatore controlla numeri e affermazioni,
il critico corregge se serve. Le fonti (gli strumenti usati) le scrive l'app. Nessun dato esce dal computer."""

from __future__ import annotations

import html

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QPlainTextEdit,
    QPushButton,
    QTextBrowser,
    QWidget,
)

from finanza import assistente

from .lavori import Lavoro
from .sezioni import PaginaBase
from .temi import TEMI, Tema
from .widget_comuni import DueParti, GrigliaAdattabile, _etichetta, _riquadro

ESEMPI = (
    "Come va il mio portafoglio?",
    "Quali titoli sono vicini allo stop?",
    "Quanto ha reso il mio titolo più grande nell'ultimo anno?",
)


def _esegui(messaggi: list[dict], modello: str, tre_ruoli: bool, avanzamento=None, annullato=None):
    passo = (lambda t: avanzamento(0, 0, t)) if avanzamento else None
    if tre_ruoli:
        return assistente.chiedi_con_verifica(messaggi, modello, su_passo=passo, annullato=annullato)
    return assistente.chiedi(messaggi, modello, su_passo=passo)


class PaginaAssistente(PaginaBase):
    avviso = Signal(str)

    def __init__(self, preferenze):
        super().__init__()
        self.preferenze = preferenze
        self._tema: Tema = TEMI["B"]
        self.messaggi: list[dict] = []
        self.voci: list[tuple[str, str, dict]] = []   # (chi, testo, controlli) per ridisegnare la chat
        self._lavoro: Lavoro | None = None
        self._abbandonati: list[Lavoro] = []   # risposte interrotte: finiscono da sole, senza mostrare nulla
        self._modelli: Lavoro | None = None
        self._costruisci()

    # --------------------------------------------------------------- struttura
    def _costruisci(self) -> None:
        self.corpo.addWidget(_etichetta("Assistente", "titoloPagina"))
        self.corpo.addWidget(_etichetta(
            "Fai domande sui tuoi dati. Risponde un modello che gira sul tuo PC con Ollama e usa solo i numeri "
            "calcolati dall'app: nessun dato esce dal computer. Con il controllo a tre ruoli un verificatore "
            "ricontrolla numeri e affermazioni e un critico corregge la risposta se serve. Non è consulenza "
            "finanziaria.", "testoSecondario"))

        f, lay = _riquadro()
        sinistra = QWidget()
        r = QHBoxLayout(sinistra)
        r.setContentsMargins(0, 0, 0, 0)
        r.addWidget(_etichetta("Modello", "testoSecondario", a_capo=False))
        self.scelta_modello = QComboBox()
        self.scelta_modello.setMinimumContentsLength(16)
        self.scelta_modello.currentTextChanged.connect(self._modello_scelto)
        r.addWidget(self.scelta_modello)
        self.pulsante_modelli = QPushButton("Aggiorna elenco")
        self.pulsante_modelli.clicked.connect(self.cerca_modelli)
        r.addWidget(self.pulsante_modelli)
        destra = QWidget()
        d = QHBoxLayout(destra)
        d.setContentsMargins(0, 0, 0, 0)
        self.casella_tre = QCheckBox("Controllo a tre ruoli (più lento, più affidabile)")
        self.casella_tre.setChecked(str(self.preferenze.valore("assistente/tre_ruoli", "1")) == "1")
        self.casella_tre.toggled.connect(lambda v: self.preferenze.scrivi("assistente/tre_ruoli", "1" if v else "0"))
        d.addWidget(self.casella_tre)
        lay.addWidget(DueParti(sinistra, destra, 12))
        self.stato_ollama = _etichetta("", "testoSecondario")
        self.stato_ollama.setTextFormat(Qt.TextFormat.RichText)
        self.stato_ollama.setOpenExternalLinks(True)
        lay.addWidget(self.stato_ollama)
        self.corpo.addWidget(f)

        self.chat = QTextBrowser()
        self.chat.setOpenExternalLinks(False)
        self.chat.setMinimumHeight(360)
        self.corpo.addWidget(self.chat, 1)

        self.pulsanti_esempio = []
        for testo in ESEMPI:
            b = QPushButton(testo)
            b.setObjectName("pulsantePeriodo")
            b.setToolTip("Chiedi: " + testo)
            b.clicked.connect(lambda _=False, t=testo: self.invia(t))
            self.pulsanti_esempio.append(b)
        # con la finestra stretta gli esempi vanno su più righe invece di uscire a destra
        self.corpo.addWidget(GrigliaAdattabile(self.pulsanti_esempio, colonne=3, spazio=6, minimo=150))

        self.domanda = QPlainTextEdit()
        self.domanda.setPlaceholderText("Scrivi una domanda… (Ctrl+Invio per inviare)")
        self.domanda.setFixedHeight(72)
        self.corpo.addWidget(self.domanda)
        QShortcut(QKeySequence("Ctrl+Return"), self.domanda, activated=lambda: self.invia())
        riga = QHBoxLayout()
        self.passo = _etichetta("", "testoSecondario")
        riga.addWidget(self.passo, 1)
        self.pulsante_interrompi = QPushButton("Interrompi")
        self.pulsante_interrompi.setToolTip("Lascia perdere questa risposta: puoi subito fare un'altra domanda")
        self.pulsante_interrompi.clicked.connect(self.interrompi)
        self.pulsante_interrompi.setVisible(False)
        riga.addWidget(self.pulsante_interrompi)
        self.pulsante_nuova = QPushButton("Nuova conversazione")
        self.pulsante_nuova.clicked.connect(self.nuova)
        riga.addWidget(self.pulsante_nuova)
        self.pulsante_invia = QPushButton("Invia")
        self.pulsante_invia.setObjectName("principale")
        self.pulsante_invia.clicked.connect(lambda: self.invia())
        riga.addWidget(self.pulsante_invia)
        self.corpo.addLayout(riga)
        self._ridisegna()

    # ----------------------------------------------------------------- modelli
    def showEvent(self, evento) -> None:  # noqa: N802
        super().showEvent(evento)
        if self.scelta_modello.count() == 0 and self._modelli is None:
            self.cerca_modelli()

    def cerca_modelli(self) -> None:
        if self._modelli is not None:
            return
        self.stato_ollama.setText("Cerco Ollama sul tuo PC…")
        lavoro = Lavoro(assistente.modelli_disponibili, parent=self)
        lavoro.finito.connect(self._modelli_trovati)
        lavoro.errore.connect(self._ollama_assente)
        lavoro.finished.connect(lambda: setattr(self, "_modelli", None))
        self._modelli = lavoro
        lavoro.start()

    def _modelli_trovati(self, nomi) -> None:
        utili = [n for n in (nomi or []) if "embed" not in n.lower()]
        salvato = str(self.preferenze.valore("assistente/modello", "") or "")
        self.scelta_modello.blockSignals(True)
        self.scelta_modello.clear()
        self.scelta_modello.addItems(utili)
        scelto = salvato if salvato in utili else assistente.modello_predefinito(utili)
        if scelto:
            self.scelta_modello.setCurrentText(scelto)
        self.scelta_modello.blockSignals(False)
        if utili:
            quanti = "1 modello disponibile" if len(utili) == 1 else f"{len(utili)} modelli disponibili"
            self.stato_ollama.setText(f"Ollama è attivo sul tuo PC: {quanti}.")
        else:
            self.stato_ollama.setText(
                "Ollama è attivo ma non ha modelli di testo. Scaricane uno, per esempio con "
                "<code>ollama pull qwen3:8b</code>, poi premi «Aggiorna elenco».")
        self._abilita()

    def _ollama_assente(self, messaggio: str) -> None:
        self.scelta_modello.clear()
        self.stato_ollama.setText(
            f"{html.escape(messaggio)} Ollama si scarica gratis da "
            "<a href='https://ollama.com/download'>ollama.com</a>; poi premi «Aggiorna elenco».")
        self._abilita()

    def _modello_scelto(self, nome: str) -> None:
        if nome:
            self.preferenze.scrivi("assistente/modello", nome)

    def _abilita(self) -> None:
        occupato = self._lavoro is not None
        pronto = not occupato and bool(self.scelta_modello.currentText())
        self.pulsante_invia.setEnabled(pronto)
        for b in self.pulsanti_esempio:
            b.setEnabled(pronto)
        self.domanda.setReadOnly(occupato)
        self.pulsante_nuova.setEnabled(not occupato)
        self.pulsante_interrompi.setVisible(occupato)

    # -------------------------------------------------------------------- chat
    def invia(self, testo: str | None = None) -> Lavoro | None:
        testo = (testo if testo is not None else self.domanda.toPlainText()).strip()
        modello = self.scelta_modello.currentText()
        if not testo or self._lavoro is not None or not modello:
            return None
        self.domanda.clear()
        self.messaggi.append({"role": "user", "content": testo})
        self.voci.append(("tu", testo, {}))
        self._ridisegna()
        lavoro = Lavoro(_esegui, list(self.messaggi), modello, self.casella_tre.isChecked(),
                        con_avanzamento=True, parent=self)
        lavoro.solo_lettura = True   # alla chiusura dell'app non si aspetta Ollama
        lavoro.avanzamento.connect(lambda _a, _b, t: self.passo.setText(t + "…"))
        lavoro.finito.connect(self._risposta)
        lavoro.errore.connect(self._errore)
        lavoro.finished.connect(lambda l=lavoro: self._terminato(l))
        self._lavoro = lavoro
        self.passo.setText("Analista: preparo la risposta…")
        self._abilita()
        lavoro.start()
        return lavoro

    def interrompi(self) -> None:
        """La risposta in corso si lascia finire in sottofondo (non si può fermare una richiesta a Ollama già
        partita) ma non si mostra: la pagina è subito libera."""
        lavoro = self._lavoro
        if lavoro is None:
            return
        lavoro.annulla()
        for segnale in (lavoro.finito, lavoro.errore, lavoro.avanzamento):
            try:
                segnale.disconnect()
            except (RuntimeError, TypeError):
                pass
        self._abbandonati.append(lavoro)
        lavoro.finished.connect(lambda l=lavoro: self._abbandonati.remove(l) if l in self._abbandonati else None)
        if self.messaggi and self.messaggi[-1].get("role") == "user":
            self.messaggi.pop()
        self.voci.append(("nota", "Risposta interrotta.", {}))
        self._lavoro = None
        self.passo.setText("")
        self._abilita()
        self._ridisegna()

    def _risposta(self, r) -> None:
        # nella conversazione restano domande e risposte, non i dati degli strumenti: una chat lunga non deve
        # superare la memoria del modello (gli strumenti si richiamano quando servono)
        self.messaggi = [{"role": m["role"], "content": m.get("content") or ""} for m in r.messaggi
                         if m.get("role") in ("user", "assistant") and (m.get("content") or "").strip()]
        self.voci.append(("assistente", r.testo, dict(getattr(r, "controlli", {}) or {}), ))
        self._ridisegna()

    def _errore(self, messaggio: str) -> None:
        if self.messaggi and self.messaggi[-1].get("role") == "user":
            self.messaggi.pop()   # la domanda si può rifare
        self.voci.append(("errore", messaggio, {}))
        self._ridisegna()

    def _terminato(self, lavoro=None) -> None:
        if lavoro is not None and lavoro is not self._lavoro:
            return   # una risposta interrotta che finisce adesso: non tocca quella nuova
        self._lavoro = None
        self.passo.setText("")
        self._abilita()

    def nuova(self) -> None:
        if self._lavoro is not None:
            return
        self.messaggi, self.voci = [], []
        self._ridisegna()

    # --------------------------------------------------------------- disegno
    def _controlli_html(self, c: dict) -> str:
        if not c:
            return ""
        t = self._tema
        n = c.get("numeri") or {}
        parti = []
        esito = c.get("esito")
        if n.get("totale"):
            # solo un controllo di presenza: il numero c'è nei dati con lo stesso verso e la stessa unità,
            # non che sia usato per il titolo giusto (quello lo guarda il verificatore)
            parti.append(f"Numeri presenti nei dati dell'app: {n.get('trovati', 0)} su {n.get('totale', 0)}")
        if esito == "ok" and "verificatore" in c.get("ruoli", []):
            testo = "✓ Verificata: il verificatore non ha trovato problemi"
            if c.get("corretta"):
                testo = "✓ Corretta dal critico dopo il controllo del verificatore"
            parti.append(f"<span style='color:{t.verde}'>{html.escape(testo)}</span>")
        elif esito == "da_controllare":
            mancano = ", ".join(n.get("non_trovati") or [])
            parti.append(f"<span style='color:{t.giallo}'>⚠ Da controllare"
                         + (f": numeri non trovati nei dati {html.escape(mancano)}" if mancano else "")
                         + (f" ({html.escape(c['nota'])})" if c.get("nota") else "") + "</span>")
        elif esito == "non_verificato":
            parti.append(f"Non verificata: {html.escape(c.get('nota') or 'controllo non completato')}")
        if c.get("fonti"):
            parti.append("Fonti: " + html.escape(", ".join(c["fonti"])) + " (calcoli dell'app sul tuo PC)")
        elif "verificatore" in c.get("ruoli", []):
            parti.append("Nessuno strumento usato: i numeri non vengono dai tuoi dati.")
        return f"<div style='color:{t.testo_secondario}; font-size:small'>{'<br>'.join(parti)}</div>"

    def _ridisegna(self) -> None:
        t = self._tema
        if not self.voci:
            self.chat.setHtml(f"<p style='color:{t.testo_secondario}'>Scrivi una domanda o premi un esempio qui "
                              "sotto. Le risposte usano i numeri del tuo portafoglio, dei tuoi conti e dei prezzi "
                              "salvati.</p>")
            return
        blocchi = []
        for chi, testo, controlli in self.voci:
            corpo = html.escape(testo).replace("\n", "<br>")
            if chi == "tu":
                blocchi.append(f"<p style='margin-top:14px'><b>Tu</b><br>{corpo}</p>")
            elif chi == "nota":
                blocchi.append(f"<p style='color:{t.testo_secondario}'>{corpo}</p>")
            elif chi == "errore":
                blocchi.append(f"<p style='color:{t.rosso}'><b>Non riuscito</b><br>{corpo}</p>")
            else:
                blocchi.append(f"<p><b>Assistente</b><br>{corpo}</p>{self._controlli_html(controlli)}")
        self.chat.setHtml("".join(blocchi))
        barra = self.chat.verticalScrollBar()
        barra.setValue(barra.maximum())

    def applica_tema(self, t: Tema) -> None:
        self._tema = t
        self._ridisegna()


__all__ = ["PaginaAssistente"]

"""Pagina Mercati: «Per te» (preferiti, i più mossi, titoli principali), ricerca di azioni ed ETF nei registri
ufficiali, e quadro economico (tassi, inflazione, rendimenti e cambi da BCE, e FRED con chiave)."""

from __future__ import annotations

import pandas as pd
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from finanza import chiavi, dati, intraday, macro, mercato
from finanza import grafici as calcoli

from .cerca_strumenti import CercaStrumenti
from .grafici_widget import GraficoSemplice
from .lista_titoli import ListaTitoli
from .sezioni import PaginaBase, _etichetta, _riquadro
from .temi import TEMI, Tema
from .widget_comuni import Pila, SelettorePeriodo

GRUPPI = ("Area euro", "Cambi", "Stati Uniti")
SCHEDE = (("home", "Per te"), ("cerca", "Cerca"), ("economia", "Economia"))
PRINCIPALI_IN_VISTA = 10
FILTRI_TIPO = (("tutti", "Tutti"), ("Azione", "Azioni"), ("ETF", "ETF"))
FILTRI_AREA = (("tutte", "Tutte le aree"), ("Italia", "Italia"), ("Europa", "Europa"), ("USA", "USA"),
               ("Mondo", "Mondo"))


def _numero(x: float, decimali: int = 2) -> str:
    return f"{x:.{decimali}f}".replace(".", ",")


class SchedaIndicatore(QFrame):
    """Riquadro cliccabile con valore, data e variazione in un anno."""

    scelta = Signal(str)

    def __init__(self, p: dict):
        super().__init__()
        self.codice = p["codice"]
        self.setObjectName("riquadro")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(p["spiegazione"] + "\nClic per vederne il grafico.")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(2)
        lay.addWidget(_etichetta(p["nome"], "testoSecondario"))
        cambio = self.codice.startswith("FX_")
        valore = _numero(p["valore"], 4 if cambio else 2) + ("" if cambio else " %")
        self.valore = QLabel(valore)
        self.valore.setObjectName("numeroGrande")
        lay.addWidget(self.valore)
        var = p.get("variazione_12m")
        if var is None:
            sotto = f"al {p['data']:%d/%m/%Y}"
        elif cambio:
            rel = p["valore"] / p["un_anno_fa"] - 1 if p.get("un_anno_fa") else 0
            sotto = f"{'+' if rel >= 0 else ''}{_numero(rel * 100, 1)}% in un anno · al {p['data']:%d/%m/%Y}"
        else:
            sotto = (f"{'+' if var >= 0 else ''}{_numero(var)} punti in un anno · al {p['data']:%d/%m/%Y}"
                     if abs(var) >= 0.005 else f"invariato in un anno · al {p['data']:%d/%m/%Y}")
        self.sotto = _etichetta(sotto, "testoSecondario")
        lay.addWidget(self.sotto)

    def mousePressEvent(self, e) -> None:  # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton:
            self.scelta.emit(self.codice)


def _gruppo_pulsanti(parent, voci, attiva: str, azione) -> tuple[QHBoxLayout, dict[str, QPushButton]]:
    riga = QHBoxLayout()
    riga.setSpacing(4)
    gruppo = QButtonGroup(parent)
    pulsanti = {}
    for chiave, testo in voci:
        b = QPushButton(testo)
        b.setCheckable(True)
        b.setObjectName("pulsantePeriodo")
        b.setChecked(chiave == attiva)
        b.clicked.connect(lambda _=False, c=chiave: azione(c))
        gruppo.addButton(b)
        pulsanti[chiave] = b
        riga.addWidget(b)
    return riga, pulsanti


class PaginaMercati(PaginaBase):
    analizzaStrumento = Signal(str)
    preferitoAggiunto = Signal(str)   # codice appena messo tra i preferiti: la finestra ne scarica i prezzi
    fontiAttivate = Signal()          # l'utente ha acceso Yahoo da qui: la finestra scarica subito
    apriFonti = Signal()              # «Usa una chiave gratuita…»: Impostazioni → Fonti e chiavi

    def __init__(self, preferenze):
        super().__init__()
        self.preferenze = preferenze
        self._tema: Tema = TEMI["B"]
        self.schede: dict[str, SchedaIndicatore] = {}
        self.ultimi_esiti: list[dict] = []
        self._costruisci()
        self.aggiorna()
        self.scegli_scheda(str(self.preferenze.valore("mercati/scheda", "home")))
        # stato delle borse (aperta/chiusa, conto alla rovescia): calcolato in locale, ogni secondo, senza rete
        self._orologio = QTimer(self)
        self._orologio.setInterval(1000)
        self._orologio.timeout.connect(self.aggiorna_borse)
        self._suffissi: set[str] | None = None   # borse dei titoli seguiti, ricalcolate in aggiorna_home

    def _costruisci(self) -> None:
        testa = QHBoxLayout()
        testa.addWidget(_etichetta("Mercati", "titoloPagina"))
        testa.addStretch(1)
        self.data = _etichetta("", "testoSecondario", a_capo=False)
        testa.addWidget(self.data)
        self.corpo.addLayout(testa)

        riga = QHBoxLayout()
        riga.setSpacing(4)
        self._gruppo_schede = QButtonGroup(self)
        self.pulsanti_schede: dict[str, QPushButton] = {}
        for chiave, testo in SCHEDE:
            b = QPushButton(testo)
            b.setCheckable(True)
            b.setObjectName("pulsantePeriodo")
            b.clicked.connect(lambda _=False, c=chiave: self.scegli_scheda(c))
            self._gruppo_schede.addButton(b)
            self.pulsanti_schede[chiave] = b
            riga.addWidget(b)
        riga.addStretch(1)
        self.corpo.addLayout(riga)
        self.pila = Pila()
        self.corpo.addWidget(self.pila)

        self._indice_schede = {"home": self.pila.addWidget(self._costruisci_home())}
        self.cerca = CercaStrumenti(self.preferenze)
        self.cerca.analizza.connect(self.analizzaStrumento.emit)
        self.cerca.preferitiCambiati.connect(self._preferito_da_ricerca)
        self._indice_schede["cerca"] = self.pila.addWidget(self.cerca)
        economia = QWidget()
        self._corpo_economia = QVBoxLayout(economia)
        self._corpo_economia.setContentsMargins(0, 0, 0, 0)
        self._corpo_economia.setSpacing(14)
        self._indice_schede["economia"] = self.pila.addWidget(economia)

        self.vuoto, v = _riquadro()
        v.addWidget(_etichetta("Nessun dato ancora", "titoloRiquadro"))
        v.addWidget(_etichetta("Premi «Aggiorna dati» in alto: l'app scarica dalla Banca centrale europea tasso "
                               "ufficiale, inflazione, rendimenti dei titoli di Stato e cambi (non serve nessuna "
                               "chiave).", "testoSecondario"))
        self.esiti_vuoto = _etichetta("", "testoSecondario")
        self.esiti_vuoto.setTextFormat(Qt.TextFormat.RichText)
        v.addWidget(self.esiti_vuoto)
        self._corpo_economia.addWidget(self.vuoto)

        self.contenuto = QWidget()
        c = QVBoxLayout(self.contenuto)
        c.setContentsMargins(0, 0, 0, 0)
        c.setSpacing(14)
        riquadro, r = _riquadro()
        r.addWidget(_etichetta("In breve", "titoloRiquadro"))
        self.lettura = _etichetta("")
        self.lettura.setTextFormat(Qt.TextFormat.RichText)
        r.addWidget(self.lettura)
        c.addWidget(riquadro)

        self.contenitore_schede = QVBoxLayout()
        self.contenitore_schede.setSpacing(8)
        c.addLayout(self.contenitore_schede)
        self.nota_fred = _etichetta("", "testoSecondario")
        c.addWidget(self.nota_fred)

        riquadro, g = _riquadro()
        testa_g = QHBoxLayout()
        testa_g.addWidget(_etichetta("Grafico", "titoloRiquadro"))
        testa_g.addStretch(1)
        self.indicatore = QComboBox()
        self.indicatore.setMinimumWidth(260)
        self.indicatore.currentIndexChanged.connect(self._indicatore_cambiato)
        self.confronto = QComboBox()
        self.confronto.setMinimumWidth(240)
        self.confronto.currentIndexChanged.connect(lambda *_: self.aggiorna_grafico())
        testa_g.addWidget(self.indicatore)
        testa_g.addWidget(QLabel("con"))
        testa_g.addWidget(self.confronto)
        g.addLayout(testa_g)
        self.selettore = SelettorePeriodo(str(self.preferenze.valore("mercati/periodo", "5A")))
        self.selettore.periodoCambiato.connect(self._periodo_cambiato)
        g.addWidget(self.selettore)
        self.spiegazione = _etichetta("", "testoSecondario")
        g.addWidget(self.spiegazione)
        self.grafico = GraficoSemplice()
        self.grafico.setMinimumHeight(320)
        g.addWidget(self.grafico)
        c.addWidget(riquadro)
        c.addWidget(_etichetta("Fonti: Banca centrale europea (Data Portal) e, con la chiave gratuita, FRED della "
                               "Federal Reserve di St. Louis. Frasi descrittive, nessuna previsione.", "testoSecondario"))
        self._corpo_economia.addWidget(self.contenuto)
        self.corpo.addStretch(1)

    def _costruisci_home(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)
        self.periodo_mossi = str(self.preferenze.valore("mercati/periodo_mossi", "oggi"))
        self.filtro_tipo = str(self.preferenze.valore("mercati/filtro_tipo", "tutti"))
        self.filtro_area = str(self.preferenze.valore("mercati/filtro_area", "tutte"))

        self.borse = _etichetta("")
        self.borse.setTextFormat(Qt.TextFormat.RichText)
        self.borse.setWordWrap(True)
        lay.addWidget(self.borse)
        self.stato_prezzi = _etichetta("", "testoSecondario")
        self.stato_prezzi.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self.stato_prezzi)

        # mai una pagina vuota: se mancano le fonti lo dice in grande, con i pulsanti per risolvere
        self.riquadro_fonti, v = _riquadro()
        self.titolo_fonti = _etichetta("Per vedere i prezzi serve una fonte", "titoloRiquadro")
        v.addWidget(self.titolo_fonti)
        self.testo_fonti = _etichetta("")
        self.testo_fonti.setTextFormat(Qt.TextFormat.RichText)
        self.testo_fonti.setWordWrap(True)
        v.addWidget(self.testo_fonti)
        pulsanti = QHBoxLayout()
        self.pulsante_yahoo = QPushButton("Attiva Yahoo Finance")
        self.pulsante_yahoo.setObjectName("principale")
        self.pulsante_yahoo.clicked.connect(self.attiva_yahoo)
        self.pulsante_chiave = QPushButton("Usa una chiave gratuita…")
        self.pulsante_chiave.clicked.connect(self.apriFonti.emit)
        pulsanti.addWidget(self.pulsante_yahoo)
        pulsanti.addWidget(self.pulsante_chiave)
        pulsanti.addStretch(1)
        v.addLayout(pulsanti)
        self.riquadro_fonti.hide()
        lay.addWidget(self.riquadro_fonti)

        f, v = _riquadro()
        v.addWidget(_etichetta("I miei preferiti", "titoloRiquadro"))
        self.lista_preferiti = ListaTitoli("Nessun preferito ancora: tocca ☆ accanto a un titolo qui sotto o nella "
                                           "ricerca, e lo ritrovi qui con prezzo e variazione.", limite=10)
        self._collega(self.lista_preferiti)
        v.addWidget(self.lista_preferiti)
        lay.addWidget(f)

        f, v = _riquadro()
        testa = QHBoxLayout()
        testa.addWidget(_etichetta("I più mossi", "titoloRiquadro"))
        testa.addStretch(1)
        riga, self.pulsanti_mossi = _gruppo_pulsanti(self, (("oggi", "Ultima seduta"), ("settimana", "Settimana")),
                                                     self.periodo_mossi, self.scegli_periodo_mossi)
        testa.addLayout(riga)
        v.addLayout(testa)
        colonne = QHBoxLayout()
        colonne.setSpacing(18)
        for attr, titolo in (("lista_salita", "In salita"), ("lista_discesa", "In discesa")):
            c = QVBoxLayout()
            c.addWidget(_etichetta(titolo, "testoSecondario"))
            # la data delle chiusure una volta sola, sopra «In salita»
            lista = ListaTitoli("Compaiono quando ci sono i prezzi.", intestazione=attr == "lista_salita")
            self._collega(lista)
            setattr(self, attr, lista)
            c.addWidget(lista)
            c.addStretch(1)
            colonne.addLayout(c, 1)
        v.addLayout(colonne)
        v.addWidget(_etichetta("Calcolati sulle ultime chiusure dei titoli principali e dei tuoi preferiti (ultima "
                               "seduta rispetto alla precedente): dicono cosa si è mosso, non cosa comprare.",
                               "testoSecondario"))
        lay.addWidget(f)

        f, v = _riquadro()
        v.addWidget(_etichetta("Titoli principali", "titoloRiquadro"))
        filtri = QHBoxLayout()
        riga, self.pulsanti_tipo = _gruppo_pulsanti(self, FILTRI_TIPO, self.filtro_tipo, self.scegli_tipo)
        filtri.addLayout(riga)
        filtri.addSpacing(12)
        riga, self.pulsanti_area = _gruppo_pulsanti(self, FILTRI_AREA, self.filtro_area, self.scegli_area)
        filtri.addLayout(riga)
        filtri.addStretch(1)
        v.addLayout(filtri)
        self.lista_principali = ListaTitoli("Nessun titolo con questi filtri.")
        self._collega(self.lista_principali)
        v.addWidget(self.lista_principali)
        self.principali_tutti = False
        self.pulsante_tutti = QPushButton("")
        self.pulsante_tutti.setObjectName("collegamento")
        self.pulsante_tutti.clicked.connect(self._mostra_tutti_principali)
        v.addWidget(self.pulsante_tutti, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(f)
        return w

    def _collega(self, lista: ListaTitoli) -> None:
        lista.apri.connect(lambda codice: codice and self.analizzaStrumento.emit(codice))
        lista.stella.connect(self.cambia_preferito)
        lista.valutaLondra.connect(self.scegli_valuta_londra)

    # ---------------------------------------------------------------- per te
    def scegli_periodo_mossi(self, periodo: str) -> None:
        self.periodo_mossi = periodo
        self.preferenze.scrivi("mercati/periodo_mossi", periodo)
        self.aggiorna_home()

    def _mostra_tutti_principali(self) -> None:
        self.principali_tutti = not self.principali_tutti
        self.aggiorna_home()

    def scegli_tipo(self, chiave: str) -> None:
        self.filtro_tipo = chiave
        self.preferenze.scrivi("mercati/filtro_tipo", chiave)
        self.aggiorna_home()

    def scegli_area(self, chiave: str) -> None:
        self.filtro_area = chiave
        self.preferenze.scrivi("mercati/filtro_area", chiave)
        self.aggiorna_home()

    def cambia_preferito(self, r: dict) -> None:
        codice = r.get("codice") or r.get("ticker") or ""
        if not codice:
            return
        ora = mercato.cambia_preferito(codice, r.get("nome") or "", r.get("tipo") or "", r.get("ticker"))
        self.aggiorna_home()
        if ora:
            self.preferitoAggiunto.emit(codice)

    def scegli_valuta_londra(self, ticker: str, unita: str) -> None:
        mercato.imposta_unita_londra(ticker, unita or None)
        self.aggiorna_home()

    def _preferito_da_ricerca(self, codice: str) -> None:
        self.aggiorna_home()
        if codice:
            self.preferitoAggiunto.emit(codice)

    def aggiorna_home(self) -> None:
        pref = mercato.quadro_preferiti()
        chiavi = {str(x).upper() for r in pref for x in (r.get("ticker"), r.get("codice")) if x}
        principali = mercato.quadro_principali()
        p = self.periodo_mossi
        self.lista_preferiti.mostra(pref, p, chiavi)
        tutti = {r["ticker"]: r for r in principali}
        for r in pref:
            if r.get("ticker"):
                tutti.setdefault(r["ticker"], r)
        salita, discesa = mercato.piu_mossi(list(tutti.values()), p)
        self.lista_salita.mostra(salita, p, chiavi)
        self.lista_discesa.mostra(discesa, p, chiavi)
        filtrati = [r for r in principali if (self.filtro_tipo == "tutti" or r["tipo"] == self.filtro_tipo)
                    and (self.filtro_area == "tutte" or r["area"] == self.filtro_area)]
        corti = filtrati if self.principali_tutti else filtrati[:PRINCIPALI_IN_VISTA]
        self.lista_principali.mostra(corti, p, chiavi)
        self.pulsante_tutti.setVisible(len(filtrati) > PRINCIPALI_IN_VISTA)
        self.pulsante_tutti.setText("Mostra meno" if self.principali_tutti else f"Mostra tutti ({len(filtrati)})")
        self._suffissi = None
        self.aggiorna_borse()
        self._aggiorna_fonti()
        con_prezzo = sum(1 for r in principali if r["prezzo"] is not None)
        ultimo = mercato.ultimo_aggiornamento()
        esito = mercato.ultimo_esito()
        if con_prezzo:
            date_ = [r["data"] for r in principali if r.get("data") and not r.get("live")]
            recente = max(date_) if date_ else None
            quando = f"{ultimo[8:10]}/{ultimo[5:7]} alle {ultimo[11:16]}" if len(ultimo) >= 16 else "—"
            self.stato_prezzi.setText(
                (f"Prezzi: chiusure fino al {recente:%d/%m}" if recente else "Prezzi di chiusura")
                + f" · scaricati il {quando}. A borsa chiusa vedi l'ultima chiusura, come nelle app di trading; "
                  "quando una borsa chiude una seduta l'app scarica da sola la nuova chiusura (controllo ogni ora).")
        elif esito.get("errori") and not esito.get("riusciti"):
            motivo = esito.get("errore") or "la fonte non ha risposto"
            self.stato_prezzi.setText(f"<b>Non riesco a scaricare i prezzi</b> ({motivo}). Riprovo da solo ogni ora "
                                      "e quando torna la connessione, oppure premi «Aggiorna dati».")
        elif any(dati.catena(t.ticker) for t in mercato.PRINCIPALI):
            self.stato_prezzi.setText("Prezzi in arrivo: l'app li sta scaricando (oppure premi «Aggiorna dati»).")
        else:
            self.stato_prezzi.setText("")
        try:
            seduta = intraday.descrizione()
        except Exception:  # noqa: BLE001 — una riga informativa non deve fermare la pagina
            seduta = ""
        if seduta:
            testo = self.stato_prezzi.text()
            self.stato_prezzi.setText(f"{seduta}<br>{testo}" if testo else seduta)

    def aggiorna_borse(self) -> None:
        """Pallino verde = aperta, grigio = chiusa, con quando chiude o riapre (ora italiana)."""
        if not hasattr(self, "borse"):
            return
        from finanza import orari_borse
        t = self._tema
        try:
            if self._suffissi is None:
                self._suffissi = {s_[0] for t_ in mercato.da_seguire() if (s_ := orari_borse.sede_del_ticker(t_))}
            stati = orari_borse.riassunto(self._suffissi)
        except Exception:  # noqa: BLE001 — un problema di calcolo non deve fermare la pagina
            stati = []
        parti = []
        for s_ in stati:
            colore = t.verde if s_.aperta else t.testo_secondario
            parti.append(f"<span style='color:{colore}'>●</span> {orari_borse.frase(s_)}")
        testo = " &nbsp;&nbsp; ".join(parti)
        if self.borse.text() != testo:
            self.borse.setText(testo)

    def _aggiorna_fonti(self) -> None:
        mancano = mercato.fonti_mancanti()
        if not mancano:
            self.riquadro_fonti.hide()
            return
        tutti = len(mercato.da_seguire())
        senza = sum(mancano.values())
        elenco = ", ".join(f"{n} ({q})" for n, q in sorted(mancano.items(), key=lambda x: -x[1]))
        if senza >= tutti:
            self.titolo_fonti.setText("Per vedere i prezzi serve una fonte")
            inizio = "Nessuna fonte di prezzi è attiva, quindi qui non compare nessun prezzo."
        else:
            self.titolo_fonti.setText("Alcuni titoli sono senza prezzo")
            inizio = f"{senza} titoli su {tutti} non hanno una fonte che copra la loro borsa: {elenco}."
        yahoo = dati.yahoo_attivo()
        self.pulsante_yahoo.setVisible(not yahoo)
        self.testo_fonti.setText(
            inizio + "<br>La strada più semplice è <b>Yahoo Finance</b>: gratuito, senza chiave e senza "
            "registrazione, copre Milano, Francoforte, Parigi, Amsterdam, Londra e New York. Non è una fonte "
            "ufficiale e può smettere di funzionare. Riceve solo i simboli dei titoli (per esempio ENI.MI), anche "
            "quelli dei tuoi preferiti e del portafoglio: nessun tuo dato personale.<br>"
            "In alternativa, chiavi gratuite: Tiingo (Stati Uniti), Stooq (Stati Uniti, Xetra, Londra), "
            "EODHD (tutte, ma solo 20 richieste al giorno).")
        self.riquadro_fonti.show()

    def showEvent(self, evento) -> None:  # noqa: N802
        super().showEvent(evento)
        self.aggiorna_borse()
        self._orologio.start()   # ogni secondo, ma solo mentre la pagina è sullo schermo

    def hideEvent(self, evento) -> None:  # noqa: N802
        self._orologio.stop()
        super().hideEvent(evento)

    def attiva_yahoo(self) -> None:
        """Il clic sul pulsante, con la spiegazione accanto, è il consenso dell'utente."""
        dati.attiva_yahoo(True)
        self.aggiorna_home()
        self.fontiAttivate.emit()

    # -------------------------------------------------------------- schede
    @property
    def scheda(self) -> str:
        return self._scheda

    def scegli_scheda(self, chiave: str) -> None:
        chiave = chiave if chiave in self._indice_schede else "home"
        self._scheda = chiave
        self.pulsanti_schede[chiave].setChecked(True)
        self.pila.setCurrentIndex(self._indice_schede[chiave])
        self.preferenze.scrivi("mercati/scheda", chiave)
        self.data.setVisible(chiave == "economia")

    def registra_esiti(self, esiti: list[dict]) -> None:
        """Esiti dell'ultimo scaricamento degli indicatori: se qualcosa non va, la pagina dice cosa."""
        self.ultimi_esiti = list(esiti or [])
        self.aggiorna()

    def applica_tema(self, t: Tema) -> None:
        self._tema = t
        for lista in (self.lista_preferiti, self.lista_salita, self.lista_discesa, self.lista_principali):
            lista.applica_tema(t)
        self.grafico.applica_tema(t)
        self.aggiorna_grafico()

    # ------------------------------------------------------------------ dati
    def aggiorna(self) -> None:
        self.aggiorna_home()
        quadro = macro.quadro()
        self.vuoto.setVisible(not quadro)
        self.contenuto.setVisible(bool(quadro))
        self.esiti_vuoto.setText(self._testo_esiti())
        quando = macro.aggiornato_il()
        self.data.setText(f"Aggiornati il {pd.Timestamp(quando):%d/%m/%Y alle %H:%M}" if quando else "")
        if not quadro:
            return
        frasi = macro.lettura()
        self.lettura.setText("".join(f"<p style='margin:0 0 6px 0'>• {f}</p>" for f in frasi))
        # schede raggruppate
        while self.contenitore_schede.count():
            item = self.contenitore_schede.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout():
                _svuota(item.layout())
        self.schede = {}
        per_gruppo: dict[str, list[dict]] = {}
        for p in quadro:
            gruppo = "Cambi" if p["codice"].startswith("FX_") else p["gruppo"]
            per_gruppo.setdefault(gruppo, []).append(p)
        for gruppo in GRUPPI:
            voci = per_gruppo.get(gruppo)
            if not voci:
                continue
            self.contenitore_schede.addWidget(_etichetta(gruppo, "titoloRiquadro"))
            griglia = QGridLayout()
            griglia.setHorizontalSpacing(12)
            griglia.setVerticalSpacing(12)
            for i, p in enumerate(voci):
                s = SchedaIndicatore(p)
                s.scelta.connect(self.mostra)
                self.schede[p["codice"]] = s
                griglia.addWidget(s, i // 4, i % 4)
            for col in range(4):
                griglia.setColumnStretch(col, 1)
            self.contenitore_schede.addLayout(griglia)
        fred = chiavi.presente("fred")
        self.nota_fred.setText("" if fred else "Per tassi, rendimenti e inflazione degli Stati Uniti serve la chiave "
                               "gratuita FRED: aggiungila in Impostazioni → Fonti e chiavi, poi premi «Aggiorna dati».")
        self.nota_fred.setVisible(not fred)
        # elenco del grafico
        attuale = self.indicatore.currentData() or self.preferenze.valore("mercati/indicatore", "BCE_DFR")
        confronto = self.confronto.currentData() or self.preferenze.valore("mercati/confronto", "BCE_HICP")
        for combo in (self.indicatore, self.confronto):
            combo.blockSignals(True)
            combo.clear()
        self.confronto.addItem("— nessun confronto —", None)
        for p in quadro:
            self.indicatore.addItem(p["nome"], p["codice"])
            self.confronto.addItem(p["nome"], p["codice"])
        self.indicatore.setCurrentIndex(max(0, self.indicatore.findData(attuale)))
        self.confronto.setCurrentIndex(max(0, self.confronto.findData(confronto)))
        for combo in (self.indicatore, self.confronto):
            combo.blockSignals(False)
        self._indicatore_cambiato()

    def _testo_esiti(self) -> str:
        e = self.ultimi_esiti
        if not e:
            return ""
        ok = [x for x in e if x["stato"] == "ok"]
        errori = [x for x in e if x["stato"] == "errore"]
        saltati = [x for x in e if x["stato"] == "saltato"]
        righe = [f"Ultimo aggiornamento: {len(ok)} indicatori scaricati su {len(e)}."]
        righe += [f"• {x['nome']}: {x['dettaglio']}" for x in errori[:8]]
        if saltati:
            righe.append(f"{len(saltati)} indicatori USA saltati: serve la chiave FRED.")
        if ok and not macro.quadro():
            righe.append("I dati sono stati scaricati ma non riesco a leggerli: segnalamelo, con questo messaggio.")
        from html import escape
        return "<br>".join(escape(r) for r in righe)

    def mostra(self, codice: str) -> None:
        i = self.indicatore.findData(codice)
        if i >= 0:
            self.indicatore.setCurrentIndex(i)
            self.grafico.setFocus()

    def _indicatore_cambiato(self, *_):
        codice = self.indicatore.currentData()
        if not codice:
            return
        self.preferenze.scrivi("mercati/indicatore", codice)
        s = macro.serie(codice)
        if len(s):
            self.selettore.imposta_limiti(s.index[0].date(), s.index[-1].date())
        ind = macro.indicatore(codice) or {}
        self.spiegazione.setText(ind.get("spiegazione", ""))
        for k, sc in self.schede.items():
            sc.setProperty("scelto", k == codice)
            sc.setStyleSheet(f"#riquadro {{ border: 1px solid {self._tema.principale}; }}" if k == codice else "")
        self.aggiorna_grafico()

    def _periodo_cambiato(self, *_):
        self.preferenze.scrivi("mercati/periodo", self.selettore.chiave or "")
        self.aggiorna_grafico()

    def aggiorna_grafico(self) -> None:
        codice = self.indicatore.currentData()
        self.grafico.pulisci()
        if not codice or self.selettore.inizio is None:
            return
        self.preferenze.scrivi("mercati/confronto", self.confronto.currentData() or "")
        tracce = []
        for c in (codice, self.confronto.currentData()):
            if not c or (tracce and c == codice):
                continue
            s = calcoli.taglia(macro.serie(c), self.selettore.inizio, self.selettore.fine)
            if len(s):
                ind = macro.indicatore(c) or {"nome": c}
                tracce.append({"nome": ind["nome"], "date": s.index, "valori": s.to_numpy(),
                               "asse": "destra" if tracce and (c.startswith("FX_") != codice.startswith("FX_")) else None})
        if tracce:
            self.grafico.linee(tracce)
            self.grafico.getPlotItem().setLabel("left", "valore" if codice.startswith("FX_") else "%")


def _svuota(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().deleteLater()
        elif item.layout():
            _svuota(item.layout())


__all__ = ["PaginaMercati"]

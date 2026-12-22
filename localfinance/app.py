"""Avvio dell'app, registro degli errori e prova di avvio automatica (usata dalla costruzione su GitHub)."""

from __future__ import annotations

import argparse
import logging
import os
import sqlite3
import sys
import traceback
from pathlib import Path

from PySide6.QtCore import QLocale, QPoint, QStandardPaths, Qt, QTimer
from PySide6.QtGui import QCursor, QFont
from PySide6.QtWidgets import QApplication, QMessageBox

from finanza import db, operazioni

from . import NOME_APP, ORGANIZZAZIONE, __version__
from .finestra import FinestraPrincipale
from .lavori import Lavoro
from .istanza import Istanza, avvisa_istanza_attiva
from .preferenze import Preferenze
from .servizi import cartella as srv_cartella
from .servizi import recupero as srv_recupero
from .sezioni import SEZIONI

log = logging.getLogger("localfinance")


def cartella_registro() -> Path:
    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)
    p = Path(base or Path.home() / ".localfinance") / "registro"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _prepara_registro() -> Path:
    file = cartella_registro() / "localfinance.log"
    logging.basicConfig(
        filename=file, level=logging.INFO, encoding="utf-8",
        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    return file


def _gestore_errori(file_registro: Path):
    def gestore(tipo, valore, tb):
        testo = "".join(traceback.format_exception(tipo, valore, tb))
        log.error("Errore non gestito:\n%s", testo)
        if QApplication.instance():
            QMessageBox.critical(
                None, NOME_APP,
                "Si è verificato un errore imprevisto.\n\n"
                f"I dettagli sono nel file:\n{file_registro}\n\n"
                "Puoi continuare a usare l'app; se l'errore si ripete, invia quel file.")
    return gestore


def collega_cassaforte() -> None:
    """Il nucleo di calcolo legge le chiavi delle fonti dalla cassaforte di Windows."""
    from finanza import chiavi as chiavi_nucleo

    from .servizi import chiavi

    chiavi_nucleo.registra_lettore(chiavi.leggi)


def crea_app(argv: list[str]) -> QApplication:
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName(NOME_APP)
    app.setOrganizationName(ORGANIZZAZIONE)
    app.setApplicationVersion(__version__)
    app.setStyle("Fusion")
    QLocale.setDefault(QLocale(QLocale.Language.Italian, QLocale.Country.Italy))
    font = QFont("Segoe UI" if sys.platform == "win32" else app.font().family(), 10)
    app.setFont(font)
    return app


def scegli_cartella_dati(preferenze: Preferenze) -> Path | None:
    """Cartella dei dati da usare. Se quella salvata non si trova (per esempio un disco esterno
    scollegato) chiede cosa fare; None se l'utente sceglie di uscire."""
    from .dialoghi import Dialoghi

    salvata = preferenze.cartella_dati
    if salvata is None:
        # di riserva (il primo avvio guidato la sceglie prima): cartella predefinita
        c = srv_cartella.cartella_predefinita()
        preferenze.cartella_dati = c
        preferenze.salva()
        return c
    while srv_cartella.stato(salvata) != "ok":
        problema = ("non si trova" if srv_cartella.stato(salvata) == "mancante"
                    else "non permette di salvare")
        m = QMessageBox(QMessageBox.Icon.Warning, NOME_APP,
                        f"La cartella dei dati {problema}:\n{salvata}\n\n"
                        "Se è su un disco esterno o in rete, ricollegalo e scegli «Riprova».")
        riprova = m.addButton("Riprova", QMessageBox.ButtonRole.AcceptRole)
        altra = m.addButton("Scegli un'altra cartella…", QMessageBox.ButtonRole.ActionRole)
        nuova = m.addButton("Crea una cartella nuova e vuota…", QMessageBox.ButtonRole.ActionRole)
        m.addButton("Esci", QMessageBox.ButtonRole.RejectRole)
        m.exec()
        cliccato = m.clickedButton()
        if cliccato is riprova:
            continue
        if cliccato in (altra, nuova):
            scelta = Dialoghi(preferenze).scegli_cartella(None, "Cartella dei dati")
            if not scelta:
                continue
            if cliccato is altra and not srv_cartella.percorso_archivio(scelta).exists():
                QMessageBox.information(None, NOME_APP, "In quella cartella non c'è un archivio di Local Finance.")
                continue
            preferenze.cartella_dati = scelta
            preferenze.salva()
            salvata = scelta
            continue
        return None
    return Path(salvata)


def esegui_primo_avvio(preferenze: Preferenze, esegui=None):
    """Primo avvio guidato: salva cartella, tema e scelta sugli aggiornamenti; restituisce le scelte."""
    from .primo_avvio import PrimoAvvio

    d = PrimoAvvio(cartella=srv_cartella.cartella_predefinita(), tema_attuale=preferenze.tema)
    (esegui or (lambda x: x.exec()))(d)
    s = d.scelte
    preferenze.cartella_dati = s.cartella
    preferenze.tema = s.tema
    preferenze.controlla_aggiornamenti = s.aggiornamenti
    preferenze.primo_avvio_fatto = True
    preferenze.ultima_versione_vista = __version__
    preferenze.salva()
    log.info("Primo avvio: cartella %s, tema %s, partenza %s, aggiornamenti %s",
             s.cartella, s.tema, s.partenza, s.aggiornamenti)
    return s


def prepara_avvio(preferenze: Preferenze, esegui=None):
    """Prima della finestra: primo avvio guidato se serve. Chi usava già l'app (cartella salvata,
    versioni precedenti alla 0.10) non lo rivede: vedrà invece le novità."""
    if preferenze.primo_avvio_fatto:
        return None
    if preferenze.cartella_dati is None:
        return esegui_primo_avvio(preferenze, esegui)
    preferenze.primo_avvio_fatto = True
    if not preferenze.ultima_versione_vista:
        preferenze.ultima_versione_vista = "0.9.0"  # le versioni precedenti non lo registravano
    preferenze.salva()
    return None


_TESTI_RECUPERO = {
    srv_recupero.DANNEGGIATO: (
        "Il file dei tuoi dati è rovinato e non si apre. Può succedere se il computer si spegne di colpo, "
        "se il disco si scollega o con programmi di sincronizzazione come OneDrive.\n\n"
        "Il file rovinato lo metto da parte, non lo cancello."),
    srv_recupero.DIFETTOSO: (
        "Il controllo dei tuoi dati ha trovato degli errori: alcune informazioni potrebbero essere rovinate.\n\n"
        "Puoi ripristinare una copia (il file attuale lo metto da parte, non lo cancello) oppure continuare così."),
    srv_recupero.VUOTO: (
        "Il file dei tuoi dati è vuoto, ma nella cartella ci sono copie di sicurezza.\n\n"
        "Se non hai cancellato tu i dati, ripristina la copia più recente."),
    srv_recupero.NON_RAGGIUNGIBILE: (
        "Il file dei tuoi dati è occupato o non raggiungibile: può essere in uso da un altro programma "
        "(OneDrive, antivirus) o su un disco di rete scollegato. I dati non sono rovinati.\n\n"
        "Aspetta qualche secondo e premi «Riprova»."),
    srv_recupero.MANCANTE: (
        "Non trovo il file dei tuoi dati in questa cartella, ma ci sono copie di sicurezza.\n\n"
        "Se non l'hai cancellato tu, ripristina la copia più recente."),
}


def _data_copia(copia: Path) -> str:
    from datetime import datetime
    return datetime.fromtimestamp(copia.stat().st_mtime).strftime("%d/%m/%Y")


def chiedi_recupero(stato: str, dettaglio: str, copie: list[Path], finestra_padre=None) -> tuple[str, Path | None]:
    """Finestra «Non riesco ad aprire i tuoi dati». Ritorna ("ripristina", copia), ("continua", None) o ("esci", None)."""
    from PySide6.QtWidgets import QFileDialog

    box = QMessageBox(finestra_padre)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle(NOME_APP)
    box.setText("Non riesco ad aprire i tuoi dati" if stato != srv_recupero.DIFETTOSO else "I tuoi dati hanno degli errori")
    box.setInformativeText(_TESTI_RECUPERO[stato])
    if dettaglio:
        box.setDetailedText(dettaglio)
    if stato == srv_recupero.NON_RAGGIUNGIBILE:   # archivio sano: niente ripristino, solo riprovare
        riprova = box.addButton("Riprova", QMessageBox.ButtonRole.AcceptRole)
        esci = box.addButton("Esci", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(riprova)
        box.setEscapeButton(esci)
        box.exec()
        return ("di_nuovo", None) if box.clickedButton() is riprova else ("esci", None)
    ultima = box.addButton(f"Ripristina la copia del {_data_copia(copie[0])}", QMessageBox.ButtonRole.AcceptRole) \
        if copie else None
    scegli = box.addButton("Scegli una copia…", QMessageBox.ButtonRole.ActionRole)
    continua = None
    if stato == srv_recupero.DIFETTOSO:
        continua = box.addButton("Continua comunque", QMessageBox.ButtonRole.ActionRole)
    elif stato in (srv_recupero.VUOTO, srv_recupero.MANCANTE):
        continua = box.addButton("Inizia senza dati", QMessageBox.ButtonRole.ActionRole)
    esci = box.addButton("Esci", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(ultima or scegli)
    box.setEscapeButton(esci)
    box.exec()
    premuto = box.clickedButton()
    if ultima is not None and premuto is ultima:
        return "ripristina", copie[0]
    if premuto is scegli:
        cartella = str(copie[0].parent) if copie else ""
        file, _ = QFileDialog.getOpenFileName(finestra_padre, "Scegli la copia da ripristinare", cartella,
                                              "Copia di sicurezza (*.zip)")
        return ("ripristina", Path(file)) if file else ("di_nuovo", None)
    if continua is not None and premuto is continua:
        return "continua", None
    return "esci", None


def _chiedi_password(finestra_padre=None, domanda: str = "Scrivi la password:") -> str | None:
    from PySide6.QtWidgets import QInputDialog, QLineEdit

    testo, ok = QInputDialog.getText(finestra_padre, NOME_APP, domanda, QLineEdit.EchoMode.Password)
    return testo if ok and testo else None


def controlla_archivio(finestra_padre=None, chiedi=None, chiedi_password=None) -> bool:
    """Apre l'archivio (aggiornandolo se serve) e ne verifica l'integrità. Se è rovinato, vuoto o sparito
    mentre esistono copie di sicurezza, propone di ripristinarne una. False se non si può usare."""
    from .servizi import copie as srv_copie

    archivio = db.percorso_db()
    chiedi = chiedi or (lambda st, det, cp: chiedi_recupero(st, det, cp, finestra_padre))
    chiedi_password = chiedi_password or (lambda domanda: _chiedi_password(finestra_padre, domanda))
    for _ in range(20):   # si ripete finché l'archivio è a posto, l'utente esce o sceglie di continuare
        try:
            stato, dettaglio = srv_recupero.diagnosi(archivio)
        except db.ArchivioPiuRecente as e:
            QMessageBox.critical(finestra_padre, NOME_APP, str(e))
            return False
        if stato is None:
            return True
        log.error("Archivio non utilizzabile (%s): %s", stato, dettaglio)
        scelta, copia = chiedi(stato, dettaglio, srv_recupero.copie_disponibili(archivio))
        if scelta == "esci":
            return False
        if scelta == "continua":
            if stato == srv_recupero.VUOTO or stato == srv_recupero.MANCANTE:
                with db.connessione(archivio):
                    pass   # archivio nuovo e vuoto
            return True
        if scelta != "ripristina" or copia is None or stato == srv_recupero.NON_RAGGIUNGIBILE:
            continue   # un archivio solo occupato è sano: non si sostituisce mai con una copia
        password, errate = None, 0
        while True:
            try:
                srv_recupero.ripristina_da(copia, archivio, password)
                break
            except srv_copie.PasswordRichiesta:
                password = chiedi_password("Questa copia è protetta. Scrivi la password:")
            except srv_copie.PasswordErrata:
                errate += 1
                if errate >= 3:
                    QMessageBox.warning(finestra_padre, NOME_APP, "Password errata per tre volte.")
                    break
                password = chiedi_password("Password errata. Riprova:")
            except (srv_copie.ErroreCopia, OSError, sqlite3.Error) as e:
                log.warning("Ripristino all'avvio non riuscito", exc_info=True)
                QMessageBox.warning(finestra_padre, NOME_APP, f"Questa copia non si può ripristinare: {e}\n\n"
                                    "Il file dei dati è rimasto dove era. Prova con un'altra copia o riprova tra poco.")
                break
            if password is None:
                break
    return False


def controlli_funzionali(cartella: Path) -> str:
    """Nell'eseguibile verifica che i componenti inclusi funzionino davvero: cassaforte delle
    credenziali, esportazione Excel e CSV, copia con password e ripristino. Solleva un errore se no."""
    import os
    from datetime import date, timedelta

    import pandas as pd

    from .servizi import chiavi, copie, esporta

    righe = []
    db.salva_posizioni(pd.DataFrame([{"ticker": "PROVA", "quantita": 1, "prezzo_carico": 10}]))
    if chiavi.disponibile():
        chiavi.salva("prova_avvio", "valore-di-prova")
        letta = chiavi.leggi("prova_avvio")
        chiavi.elimina("prova_avvio")
        if letta != "valore-di-prova" or chiavi.leggi("prova_avvio") is not None:
            raise RuntimeError("cassaforte delle credenziali: lettura o eliminazione non riuscita")
        righe.append("cassaforte: ok")
    elif sys.platform == "win32":
        raise RuntimeError("cassaforte delle credenziali di Windows non disponibile")
    else:
        righe.append("cassaforte: non disponibile (non Windows)")
    esporta.esporta_excel(cartella / "prova-esportazione.xlsx")
    esporta.esporta_csv(cartella / "prova-esportazione-csv.zip")
    righe.append("esportazione Excel e CSV: ok")
    file = cartella / "prova-copia.zip"
    copie.crea(file, db.percorso_db(), password="prova-password")
    if not copie.leggi_scheda(file, "prova-password").protetta:
        raise RuntimeError("copia con password non protetta")
    copie.ripristina(file, db.percorso_db(), "prova-password")
    if db.carica_posizioni()["ticker"].tolist() != ["PROVA"]:
        raise RuntimeError("ripristino non riuscito")
    righe.append("copia con password e ripristino: ok")
    if os.environ.get("LOCALFINANCE_PROVA_RETE") == "1":
        # prova dal vivo con la BCE (dati pubblici, senza chiave): verifica il collegamento reale nell'eseguibile
        from finanza.fonti import bce
        serie = bce.scarica_serie("EXR", "D.USD.EUR.SP00.A", inizio=(date.today() - timedelta(days=20)).isoformat())
        if len(serie) == 0:
            raise RuntimeError("la BCE non ha restituito il cambio euro-dollaro")
        righe.append(f"BCE dal vivo: ok (cambio euro-dollaro {serie.iloc[-1]:.4f} del {serie.index[-1]:%d/%m/%Y})")
        # ogni indicatore della sezione Mercati, uno per uno (un errore non ferma gli altri)
        from finanza import macro
        for ind in macro.INDICATORI:
            if ind["fonte"] != "bce":
                continue
            try:
                s_, origine = macro._scarica(ind, None)
                righe.append(f"BCE {ind['codice']}: {len(s_)} valori, ultimo {s_.index[-1]:%d/%m/%Y} ({origine})")
            except Exception as e:  # noqa: BLE001 - qui si registra, non si ferma la prova
                righe.append(f"BCE {ind['codice']}: ERRORE {e}")
        from finanza.fonti import esma
        import time
        registro_fermo = False
        for testo, tipo, obbligatorio in (("Vanguard FTSE", "etf", True), ("Ferrari", "azioni", True),
                                          ("IE00BK5BQT80", "tutti", True), ("MSCI World", "etf", True)):
            if registro_fermo:
                righe.append(f"ESMA «{testo}»: saltata, registro non disponibile")
                continue
            inizio = time.monotonic()
            try:
                trovati, note = esma.cerca_con_note(testo, tipo)
            except Exception as e:  # noqa: BLE001
                # un registro lento o in manutenzione non è un difetto dell'app: si annota e si va avanti;
                # ogni altro errore (risposta non capita, nessun risultato) fa fallire la prova
                if obbligatorio and not getattr(e, "temporaneo", False):
                    raise
                righe.append(f"ESMA «{testo}»: non verificata, registro non disponibile ({e})")
                registro_fermo = True
                continue
            secondi = time.monotonic() - inizio
            if obbligatorio and not trovati:
                raise RuntimeError(f"il registro ESMA non ha trovato «{testo}»")
            primo = f"; primo {trovati[0].nome} ({trovati[0].isin}, {trovati[0].cfi}, {len(trovati[0].sedi)} sedi)" \
                if trovati else ""
            righe.append(f"ESMA «{testo}»: {len(trovati)} risultati in {secondi:.1f} s{primo}"
                         + (f" [{note[0][:40]}…]" if note else ""))
    return "\n".join(righe) + "\n"


def dati_di_prova() -> None:
    """Qualche strumento finto (prezzi generati, nessuna rete) per le schermate della prova di avvio."""
    from datetime import date, timedelta

    import numpy as np
    import pandas as pd

    oggi = date.today()
    giorni = pd.bdate_range(end=oggi - timedelta(days=1), periods=900)
    for ticker, nome, fonte, valuta, ritardo, seme in (
            ("VWCE.DE", "Vanguard FTSE All-World (PROVA)", "stooq", "EUR", 0, 1),
            ("AAPL", "Apple (PROVA)", "tiingo", "USD", 0, 2),
            ("ENI.MI", "Eni (PROVA)", "eodhd", "EUR", 12, 3),
            ("ETF MIO", "ETF importato da file (PROVA)", "csv", "EUR", 0, 4)):
        g = giorni[: len(giorni) - ritardo]
        rng = np.random.default_rng(seme)
        chiusure = 100 * np.exp(np.cumsum(rng.normal(0.0003, 0.01, len(g))))
        if fonte in ("stooq", "tiingo"):
            aperture = np.r_[chiusure[0], chiusure[:-1]] * (1 + rng.normal(0, 0.002, len(g)))
            tab = pd.DataFrame({"apertura": aperture,
                                "massimo": np.maximum(aperture, chiusure) * (1 + np.abs(rng.normal(0, 0.004, len(g)))),
                                "minimo": np.minimum(aperture, chiusure) * (1 - np.abs(rng.normal(0, 0.004, len(g)))),
                                "chiusura": chiusure, "volume": rng.integers(200_000, 2_000_000, len(g)).astype(float)},
                               index=g)
            db.salva_prezzi(ticker, tab, sostituisci=True, fonte=fonte)
        else:
            db.salva_prezzi(ticker, pd.Series(chiusure, index=g), sostituisci=True, fonte=fonte)
        db.registra_strumento(ticker, nome=nome, valuta=valuta, fonte=fonte, aggiornato=db.adesso())
        db.segna_ohlc(ticker, True)
    db.salva_verifica("VWCE.DE", {"giorno": giorni[-1].date().isoformat(), "fonte_a": "stooq", "prezzo_a": 100.0,
                                  "fonte_b": "eodhd", "prezzo_b": 100.2, "scarto_pct": 0.2, "esito": "concorde"})
    db.salva_verifica("AAPL", {"giorno": giorni[-1].date().isoformat(), "fonte_a": "tiingo", "prezzo_a": 100.0,
                               "fonte_b": "stooq", "prezzo_b": 103.1, "scarto_pct": 3.0, "esito": "divergente"})
    # tassi, inflazione e cambi finti per la pagina Mercati (nessuna rete)
    mesi = pd.date_range(end=oggi, periods=60, freq="MS")
    rng = np.random.default_rng(9)
    db.salva_serie_macro("BCE_DFR", pd.Series(np.r_[np.full(20, -0.5), np.full(12, 2.0), np.full(16, 4.0),
                                                     np.full(12, 2.0)], index=mesi), fonte="bce")
    db.salva_serie_macro("BCE_HICP", pd.Series(np.clip(2 + np.cumsum(rng.normal(0, 0.4, 60)), 0.6, 10.5),
                                               index=mesi).round(1), fonte="bce")
    db.salva_serie_macro("BCE_BTP10", pd.Series(3.5 + np.cumsum(rng.normal(0, 0.12, 60)), index=mesi).round(2),
                         fonte="bce")
    db.salva_serie_macro("BCE_REND10", pd.Series(2.4 + np.cumsum(rng.normal(0, 0.02, len(giorni))), index=giorni)
                         .round(2), fonte="bce")
    db.salva_serie_macro("BCE_ESTR", pd.Series(1.9 + np.cumsum(rng.normal(0, 0.005, len(giorni))), index=giorni)
                         .round(3), fonte="bce")
    db.salva_serie_macro("FX_USD", pd.Series(1.08 + np.cumsum(rng.normal(0, 0.003, len(giorni))), index=giorni)
                         .round(4), fonte="bce")
    db.scrivi_impostazione("macro_aggiornato", db.adesso())
    db.conta_richiesta("stooq", quante=4)
    db.conta_richiesta("eodhd", quante=2)
    db.segna_errore_fonte("eodhd", "EODHD non ha prezzi per ENI.MI (esempio di errore).")
    db.scrivi_impostazione("ultimo_aggiornamento", db.adesso())


def prova_avvio(finestra: FinestraPrincipale, cartella: Path) -> None:
    """Apre ogni sezione nei temi B, A e Personalizzato, con la barra stretta, allargata e fissata, e salva
    le immagini (la pagina Impostazioni anche per intero). Scrive `esito.txt` e chiude l'app."""
    cartella.mkdir(parents=True, exist_ok=True)
    passi: list = []
    p = finestra.preferenze

    def foto(nome: str) -> None:
        QApplication.processEvents()
        finestra.grab().save(str(cartella / f"{nome}.png"))

    def foto_impostazioni_intera(nome: str) -> None:
        QApplication.processEvents()
        finestra.pagina_impostazioni.widget().grab().save(str(cartella / f"{nome}.png"))

    def personalizza() -> None:
        p.colore_personalizzato = "#A78BFA"
        p.sfondo_personalizzato = "nero"

    # il cursore lontano dalla barra laterale, che altrimenti si allargherebbe al passaggio
    passi.append(lambda: QCursor.setPos(finestra.mapToGlobal(QPoint(900, 500))))
    passi.append(finestra.chiudi_menu)
    for chiave_tema in ("B", "A", "P"):
        if chiave_tema == "P":
            passi.append(personalizza)
        passi.append(lambda k=chiave_tema: finestra.imposta_tema(k, salva=True))  # preferenze di prova
        for s in SEZIONI:
            passi.append(lambda c=s.chiave: finestra.vai_a(c, salva=False))
            passi.append(lambda n=f"{chiave_tema}_{s.chiave}": foto(n))
        passi.append(lambda n=f"{chiave_tema}_impostazioni_intera": foto_impostazioni_intera(n))
        passi.append(lambda: finestra.vai_a("panoramica", salva=False))
        passi.append(finestra.apri_menu)
        passi.append(lambda n=f"{chiave_tema}_menu_aperto": foto(n))
        passi.append(lambda: finestra.imposta_menu_fisso(True, salva=False))
        passi.append(lambda: finestra.barra_laterale._trascinata(320))
        passi.append(lambda n=f"{chiave_tema}_menu_fisso": foto(n))
        passi.append(lambda: (finestra.imposta_menu_fisso(False, salva=False), finestra.chiudi_menu()))
    # sezione Dati con i dettagli delle fonti
    passi.append(lambda: finestra.imposta_tema("B", salva=True))
    passi.append(lambda: finestra.vai_a("dati", salva=False))
    passi.append(lambda: finestra.pagina_dati.pulsante_dettagli.setChecked(True))
    passi.append(lambda: foto("B_dati_dettagli"))
    passi.append(lambda: finestra.pagina_dati.widget().grab().save(str(cartella / "B_dati_intera.png")))
    passi.append(lambda: finestra.pagina_dati.pulsante_dettagli.setChecked(False))
    # sezione Analisi: un'immagine per tipo di grafico
    pa = finestra.pagina_analisi
    passi.append(lambda: pa.ricarica_strumenti())
    passi.append(lambda: pa.mostra("VWCE.DE"))
    passi.append(lambda: finestra.vai_a("analisi", salva=False))
    for chiave_tipo, periodo in (("linea", "1A"), ("candele", "6M"), ("ohlc", "3M"), ("heikin", "6M"),
                                 ("area", "3A"), ("perdita", "3A"), ("mensili", "MAX"), ("distribuzione", "1A")):
        passi.append(lambda k=chiave_tipo: pa.tipo.setCurrentIndex(pa.tipo.findData(k)))
        passi.append(lambda pr=periodo: pa.scegli_periodo(pr))
        if chiave_tipo == "candele":
            passi.append(lambda: (pa.casella_medie.setChecked(True), pa.casella_volumi.setChecked(True)))
        passi.append(lambda n=f"B_analisi_{chiave_tipo}": foto(n))
        if chiave_tipo == "candele":
            passi.append(lambda: (pa.casella_medie.setChecked(False), pa.casella_volumi.setChecked(False)))
    passi.append(lambda: pa.tipo.setCurrentIndex(pa.tipo.findData("candele")))
    passi.append(lambda: pa.scegli_periodo("6M"))
    passi.append(lambda: pa.casella_segnali.setChecked(True))
    passi.append(lambda: foto("B_analisi_segnali_sul_grafico"))

    def mirino_al_centro():
        g = pa.grafico
        xs = g._x if hasattr(g, "_x") else None
        if xs is not None and len(xs):
            i = len(xs) * 2 // 3
            g.mirino.mostra_a(float(xs[i]), float(g._y[i]))

    passi.append(mirino_al_centro)
    passi.append(lambda: foto("B_analisi_valore_sotto_il_cursore"))
    passi.append(lambda: pa.grafico.mirino.nascondi())
    passi.append(lambda: pa.casella_segnali.setChecked(False))
    passi.append(lambda: pa.tipo.setCurrentIndex(pa.tipo.findData("linea")))
    passi.append(lambda: pa.confronti[0].setCurrentIndex(pa.confronti[0].findData("AAPL")))
    passi.append(lambda: pa.pulsante_dettagli.setChecked(True))
    passi.append(lambda: pa.pulsante_tutti_segnali.setChecked(True))
    passi.append(lambda: pa.widget().grab().save(str(cartella / "B_analisi_intera.png")))
    passi.append(lambda: pa.pulsante_dettagli.setChecked(False))
    passi.append(lambda: pa.mostra("ENI.MI"))
    passi.append(lambda: pa.tipo.setCurrentIndex(pa.tipo.findData("candele")))
    passi.append(lambda: foto("B_analisi_candele_non_disponibili"))
    passi.append(lambda: pa.tipo.setCurrentIndex(pa.tipo.findData("linea")))

    def crea_grafico():
        d = pa.apri_crea_grafico()
        d.scegli("prezzo:AAPL", "destra")
        d.periodo.setCurrentIndex(d.periodo.findData("3A"))
        prova_avvio.dialogo = d

    passi.append(crea_grafico)
    passi.append(lambda: prova_avvio.dialogo.grab().save(str(cartella / "B_crea_grafico.png")))
    passi.append(lambda: prova_avvio.dialogo.close())
    # portafoglio e panoramica con i dati dimostrativi
    po, pn = finestra.pagina_portafoglio, finestra.pagina_panoramica
    passi.append(po.crea_demo)
    passi.append(lambda: finestra.vai_a("panoramica", salva=False))
    passi.append(lambda: foto("B_panoramica_demo"))
    passi.append(lambda: pn.widget().grab().save(str(cartella / "B_panoramica_intera.png")))
    passi.append(lambda: finestra.vai_a("portafoglio", salva=False))
    passi.append(lambda: foto("B_portafoglio_demo"))
    passi.append(lambda: po.widget().grab().save(str(cartella / "B_portafoglio_intera.png")))
    passi.append(lambda: po.vista.setCurrentIndex(po.vista.findData("indice")))
    passi.append(lambda: po.confronto.setCurrentIndex(po.confronto.findData("VWCE.DE")))
    passi.append(lambda: po.contenuto.layout().itemAt(2).widget().grab().save(
        str(cartella / "B_portafoglio_rendimento.png")))
    passi.append(lambda: po.vista.setCurrentIndex(po.vista.findData("valore")))

    def dialogo_operazione():
        from .pagina_portafoglio import DialogoOperazione
        d = DialogoOperazione(finestra, ticker="DEMO.MONDO")
        d.campo_quantita.setText("2,5")
        d.campo_prezzo.setText("101,30")
        d.campo_costi.setText("1")
        d.show()
        prova_avvio.dialogo = d

    passi.append(dialogo_operazione)
    passi.append(lambda: prova_avvio.dialogo.grab().save(str(cartella / "B_dialogo_operazione.png")))
    passi.append(lambda: prova_avvio.dialogo.close())
    # Bilancio, una schermata per scheda (con i dati dimostrativi)
    pb = finestra.pagina_bilancio
    passi.append(lambda: finestra.vai_a("bilancio", salva=False))
    for chiave in ("riepilogo", "movimenti", "conti", "abbonamenti", "categorie"):
        passi.append(lambda k=chiave: pb.scegli_scheda(k))
        passi.append(lambda k=chiave: pb.widget().grab().save(str(cartella / f"B_bilancio_{k}.png")))
    passi.append(lambda: pb.scegli_scheda("riepilogo"))
    passi.append(lambda: foto("B_bilancio"))

    def dialogo_movimento():
        from .pagina_bilancio import DialogoMovimento
        d = DialogoMovimento(finestra)
        d.campo_importo.setValue(23.40)
        d.campo_descrizione.setText("Spesa al mercato")
        d.show()
        prova_avvio.dialogo = d

    passi.append(dialogo_movimento)
    passi.append(lambda: prova_avvio.dialogo.grab().save(str(cartella / "B_dialogo_movimento.png")))
    passi.append(lambda: prova_avvio.dialogo.close())

    # Estratti conto di prova: lettura del PDF (anche nel programma installato) e importazione
    def dialogo_estratto():
        from finanza import bilancio as bil
        from finanza.estratti import leggi
        from .dialogo_estratto import DialogoImportaEstratto
        from .esempi_estratti import crea_esempi
        prova_avvio.estratti = crea_esempi(cartella / "estratti")
        bil.crea_conti_suggeriti([n for n, *_ in bil.CONTI_SUGGERITI])
        d = DialogoImportaEstratto(leggi(prova_avvio.estratti[0]), finestra, pb._tema)
        d.show()
        prova_avvio.dialogo = d

    def importa_altri():
        from finanza import importa_estratti as ie
        from finanza import ricorrenti
        from finanza.estratti import leggi
        prova_avvio.dialogo.conferma()
        prova_avvio.dialogo.close()
        for p in prova_avvio.estratti[1:]:
            if p.suffix == ".csv":
                lettura = leggi(p)
                conto = ie.conto_suggerito(lettura)
                ie.importa(lettura, conto, ie.prepara(lettura, conto))
        ricorrenti.abbina_abbonamenti()
        pb.aggiorna()

    passi.append(dialogo_estratto)
    passi.append(lambda: prova_avvio.dialogo.grab().save(str(cartella / "B_dialogo_estratto.png")))
    passi.append(importa_altri)
    for chiave in ("riepilogo", "movimenti", "abbonamenti"):
        passi.append(lambda k=chiave: pb.scegli_scheda(k))
        passi.append(lambda k=chiave: pb.widget().grab().save(str(cartella / f"B_estratti_{k}.png")))
    passi.append(lambda: pb.scegli_scheda("riepilogo"))
    passi.append(lambda: finestra.vai_a("panoramica", salva=False))
    passi.append(lambda: pn.widget().grab().save(str(cartella / "B_panoramica_patrimonio.png")))
    # Mercati
    pm, pp = finestra.pagina_mercati, finestra.pagina_pianifica
    def quotazioni_di_prova():
        """Solo nella cartella di prova: chiusure inventate per vedere «Per te» con dei numeri."""
        import numpy as np
        import pandas as pd
        from finanza import mercato
        caso = np.random.default_rng(7)
        giorni = pd.bdate_range(end=pd.Timestamp.today().normalize() - pd.Timedelta(days=1), periods=15)
        for t in mercato.PRINCIPALI:
            passi_ = 1 + caso.normal(0, 0.012, len(giorni))
            mercato.salva_quotazioni(t.ticker, pd.Series(100 * np.cumprod(passi_), index=giorni), "prova")
        mercato.aggiungi_preferito("VWCE.DE")
        mercato.aggiungi_preferito("NVDA")
        db.scrivi_impostazione(mercato.IMPOSTAZIONE_ULTIMO, db.adesso())
        pm.scegli_scheda("home")
        pm.aggiorna_home()

    passi.append(lambda: finestra.vai_a("mercati", salva=False))
    passi.append(quotazioni_di_prova)
    passi.append(lambda: foto("B_mercati_per_te"))
    passi.append(lambda: pm.widget().grab().save(str(cartella / "B_mercati_per_te_intera.png")))
    passi.append(lambda: pm.scegli_scheda("economia"))
    passi.append(lambda: foto("B_mercati"))
    passi.append(lambda: pm.widget().grab().save(str(cartella / "B_mercati_intera.png")))

    def catalogo_di_prova():
        from finanza.catalogo import Voce
        pm.scegli_scheda("cerca")
        pm.cerca.campo.setText("vanguard all-world")
        pm.cerca.mostra_risultati({"voci": [
            Voce("ESMA", "Vanguard FTSE All-World UCITS ETF (USD) Accumulating", "ETF ad accumulazione",
                 "Fondo quotato in borsa (ETF), investe in titoli, accumula i proventi (non distribuisce).",
                 isin="IE00BK5BQT80", valuta="USD", sedi=["Borsa Italiana ETFplus", "Xetra", "Francoforte", "Euronext Amsterdam", "altre 11 sedi"],
                 inizio="2019-07-23"),
            Voce("ESMA", "Vanguard FTSE All-World UCITS ETF", "ETF a distribuzione",
                 "Fondo quotato in borsa (ETF), investe in titoli, distribuisce i proventi.", isin="IE00B3RBWM25",
                 valuta="USD", sedi=["Xetra", "Borsa Italiana ETFplus"], inizio="2012-05-22"),
        ], "note": []})

    passi.append(catalogo_di_prova)
    passi.append(lambda: foto("B_mercati_cerca"))
    passi.append(lambda: pm.scegli_scheda("economia"))
    # Pianifica, una schermata per scheda (con i dati dimostrativi)
    passi.append(lambda: finestra.vai_a("pianifica", salva=False))
    passi.append(pp.aggiorna_fonti)
    passi.append(lambda: (pp.scegli_scheda("futuro"), pp.versamento.setValue(200), pp.obiettivo.setValue(40_000),
                          pp.simula()))
    passi.append(lambda: pp.widget().grab().save(str(cartella / "B_pianifica_futuro.png")))
    passi.append(lambda: (pp.scegli_scheda("piano"), pp.fonte_rate.setCurrentIndex(
        max(0, pp.fonte_rate.findData("DEMO.MONDO"))), pp.confronta_rate()))
    passi.append(lambda: pp.widget().grab().save(str(cartella / "B_pianifica_piano.png")))
    passi.append(lambda: (pp.scegli_scheda("azioni"), pp.titolo_azioni.setCurrentIndex(
        max(0, pp.titolo_azioni.findData("DEMO.TECH"))), pp.obiettivo_azioni.setValue(320)))
    passi.append(lambda: pp.widget().grab().save(str(cartella / "B_pianifica_azioni.png")))
    passi.append(lambda: finestra.prova_stop("DEMO.TECH"))
    passi.append(pp.prova_stop)
    passi.append(lambda: pp.widget().grab().save(str(cartella / "B_pianifica_stop.png")))
    passi.append(lambda: pp.scegli_scheda("futuro"))

    # avvisi: uno che scatta subito e uno in attesa
    def crea_avvisi():
        from finanza import avvisi as av
        p_tech = float(db.carica_prezzi("DEMO.TECH").iloc[-1])
        av.salva({"ticker": "DEMO.TECH", "tipo": "sotto", "soglia": round(p_tech * 1.02, 2),
                  "nota": "Valuta se comprarne altre 2"})
        av.salva({"ticker": "DEMO.MONDO", "tipo": "perdita_carico", "soglia": 10, "ripeti": True})
        av.salva({"ticker": "VWCE.DE", "tipo": "segnale", "segnale": "medie_su"})
        finestra.controlla_avvisi()
        finestra.pagina_portafoglio.avvisi.aggiorna()

    passi.append(crea_avvisi)
    passi.append(lambda: finestra.vai_a("panoramica", salva=False))
    passi.append(lambda: pn.widget().grab().save(str(cartella / "B_panoramica_avviso.png")))
    passi.append(lambda: finestra.vai_a("portafoglio", salva=False))
    passi.append(lambda: po.avvisi.riquadro.grab().save(str(cartella / "B_avvisi_elenco.png")))

    def dialogo_avviso():
        from .avvisi_ui import DialogoAvviso
        d = DialogoAvviso(finestra, ticker="DEMO.TECH")
        d.campo_tipo.setCurrentIndex(d.campo_tipo.findData("vicino_stop"))
        d.show()
        prova_avvio.dialogo = d

    passi.append(dialogo_avviso)
    passi.append(lambda: prova_avvio.dialogo.grab().save(str(cartella / "B_dialogo_avviso.png")))
    passi.append(lambda: prova_avvio.dialogo.close())
    passi.append(lambda: (operazioni.elimina_demo(), finestra.ricarica_pagine()))
    # tappa 10: primo avvio guidato (ogni passo), Aiuto, aggiornamento disponibile, novità
    def primo_avvio_aperto():
        from .primo_avvio import PrimoAvvio
        d = PrimoAvvio(finestra, cartella=cartella / "dati-prova", tema_attuale="B")
        d.resize(700, 500)
        d.show()
        prova_avvio.primo = d

    passi.append(primo_avvio_aperto)
    for i, nome in enumerate(("benvenuto", "cartella", "tema", "partenza", "aggiornamenti")):
        passi.append(lambda i=i: prova_avvio.primo.vai(i))
        passi.append(lambda nome=nome: (QApplication.processEvents(),
                                        prova_avvio.primo.grab().save(str(cartella / f"C_primo_avvio_{nome}.png"))))
    passi.append(lambda: (prova_avvio.primo.done(0), finestra.applica_aspetto()))
    pai = finestra.pagina_aiuto
    passi.append(lambda: (finestra.vai_a("bilancio", salva=False), finestra.aiuto_sezione()))
    passi.append(lambda: foto("C_aiuto_guida_bilancio"))
    for scheda in ("glossario", "scorciatoie", "novita", "info"):
        passi.append(lambda scheda=scheda: pai.scegli_scheda(scheda))
        passi.append(lambda scheda=scheda: pai.widget().grab().save(str(cartella / f"C_aiuto_{scheda}.png")))
    passi.append(lambda: pai.scegli_scheda("guida"))

    def dialogo_aggiornamento():
        from .aggiornamenti_ui import DialogoAggiornamento
        from .servizi.aggiornamenti import Rilascio
        r = Rilascio(versione="9.9.9", note="## Novità\n- Esempio di nota di versione\n- Seconda voce",
                     pubblicato="2026-12-20", url_setup="", nome_setup="LocalFinance-Setup-9.9.9.exe",
                     dimensione=70_000_000)
        d = DialogoAggiornamento(r, None, finestra)
        d.show()
        prova_avvio.agg = d

    passi.append(dialogo_aggiornamento)
    passi.append(lambda: prova_avvio.agg.grab().save(str(cartella / "C_dialogo_aggiornamento.png")))
    passi.append(lambda: prova_avvio.agg.close())

    def dialogo_novita():
        from .aggiornamenti_ui import DialogoNovita
        d = DialogoNovita("0.9.0", chiedi_aggiornamenti=True, parent=finestra)
        d.show()
        prova_avvio.novita = d

    passi.append(dialogo_novita)
    passi.append(lambda: prova_avvio.novita.grab().save(str(cartella / "C_dialogo_novita.png")))
    passi.append(lambda: prova_avvio.novita.close())
    passi.append(lambda: (finestra.vai_a("impostazioni", salva=False),
                          foto_impostazioni_intera("C_impostazioni_aggiornamenti")))
    passi.append(lambda: finestra.pagina_impostazioni.tasse.grab().save(str(cartella / "C_tasse_e_commissioni.png")))
    # testo grande e colori per daltonici
    passi.append(lambda: setattr(p, "dimensione_testo", "grande"))
    passi.append(lambda: setattr(p, "daltonici", True))
    passi.append(lambda: finestra.imposta_tema("B", salva=True))
    passi.append(lambda: finestra.vai_a("impostazioni", salva=False))
    passi.append(lambda: foto("B_impostazioni_testo_grande_daltonici"))

    def esegui(indice: int = 0) -> None:
        try:
            if indice < len(passi):
                passi[indice]()
                QTimer.singleShot(60, lambda: esegui(indice + 1))
                return
            controlli = controlli_funzionali(cartella)
            (cartella / "esito.txt").write_text("OK\n" + controlli, encoding="utf-8")
        except Exception:
            (cartella / "esito.txt").write_text("ERRORE\n" + traceback.format_exc(), encoding="utf-8")
        finestra.close()
        QApplication.instance().quit()

    QTimer.singleShot(800, esegui)


def usa_certificati_di_sistema() -> bool:
    """Le connessioni sicure (HTTPS) si fidano degli stessi certificati di Windows, come Edge e Chrome.

    Senza, Python usa un suo elenco interno: con un antivirus che controlla le connessioni HTTPS, o con un sito
    che non manda il certificato intermedio, la verifica fallisce («unable to get issuer certificate»)."""
    try:
        import truststore
        truststore.inject_into_ssl()
    except Exception:  # noqa: BLE001 - senza, restano i certificati interni di Python
        log.warning("Certificati di sistema non disponibili: uso quelli interni.", exc_info=True)
        return False
    log.info("Connessioni sicure: certificati di sistema.")
    return True


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    parser = argparse.ArgumentParser(prog="LocalFinance", add_help=True)
    parser.add_argument("--prova-avvio", metavar="CARTELLA",
                        help="apre tutte le schermate, salva le immagini nella cartella e chiude")
    opzioni, _ = parser.parse_known_args(argv[1:])

    app = crea_app(argv)  # prima del registro: serve il nome dell'app per la cartella giusta
    file_registro = _prepara_registro()
    sys.excepthook = _gestore_errori(file_registro)
    log.info("Avvio %s %s", NOME_APP, __version__)
    usa_certificati_di_sistema()
    collega_cassaforte()
    if opzioni.prova_avvio:
        cartella = Path(opzioni.prova_avvio)
        prefs = Preferenze(str(cartella / "preferenze-prova.ini"))
        srv_cartella.attiva(cartella / "dati-prova")
        if not controlla_archivio():
            return 1
        dati_di_prova()
        finestra = FinestraPrincipale(prefs, controllo_connessione=False, copie_automatiche=False,
                                      controllo_aggiornamenti=False)
        finestra.barra_laterale.animata = False  # schermate senza animazioni a metà
        finestra.resize(1280, 800)
        finestra.show()
        prova_avvio(finestra, cartella)
    else:
        if avvisa_istanza_attiva():
            log.info("App già aperta: porto in primo piano la finestra esistente")
            return 0
        istanza = Istanza(parent=app)
        istanza.avvia()
        prefs = Preferenze()
        scelte = prepara_avvio(prefs)
        cartella_dati = scegli_cartella_dati(prefs)
        if cartella_dati is None:
            return 0
        srv_cartella.attiva(cartella_dati)
        log.info("Cartella dei dati: %s", cartella_dati)
        if not controlla_archivio():
            return 1
        finestra = FinestraPrincipale(prefs)
        istanza.richiestaMostra.connect(finestra.mostra_in_primo_piano)
        finestra.show()
        if scelte is not None:
            QTimer.singleShot(300, lambda: finestra.avvia_partenza(scelte.partenza))
        else:
            QTimer.singleShot(600, finestra.mostra_novita_se_serve)
    codice = app.exec()
    tutti_fermi = Lavoro.ferma_tutti(2000) and not Lavoro.trattenuti_vivi()
    log.info("Chiusura con codice %s", codice)
    if not tutti_fermi:
        # un lavoro è ancora bloccato (per esempio in una richiesta di rete): i dati sono già salvati,
        # si esce senza distruggere il thread, che altrimenti farebbe chiudere l'app con un errore
        logging.shutdown()
        os._exit(codice)
    return codice


if __name__ == "__main__":
    sys.exit(main())

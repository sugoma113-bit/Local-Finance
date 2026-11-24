"""Avvio dell'app, registro degli errori e prova di avvio automatica (usata dalla costruzione su GitHub)."""

from __future__ import annotations

import argparse
import logging
import sys
import traceback
from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QMessageBox

from . import NOME_APP, ORGANIZZAZIONE, __version__
from .finestra import FinestraPrincipale
from .preferenze import Preferenze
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


def crea_app(argv: list[str]) -> QApplication:
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName(NOME_APP)
    app.setOrganizationName(ORGANIZZAZIONE)
    app.setApplicationVersion(__version__)
    app.setStyle("Fusion")
    font = QFont("Segoe UI" if sys.platform == "win32" else app.font().family(), 10)
    app.setFont(font)
    return app


def prova_avvio(finestra: FinestraPrincipale, cartella: Path) -> None:
    """Apre ogni sezione nei due temi, con il menu chiuso, aperto e fissato, e salva le immagini.

    Scrive `esito.txt` con OK oppure con l'errore, poi chiude l'app.
    """
    cartella.mkdir(parents=True, exist_ok=True)
    passi: list = []

    def foto(nome: str) -> None:
        QApplication.processEvents()
        finestra.grab().save(str(cartella / f"{nome}.png"))

    for chiave_tema in ("B", "A"):
        passi.append(lambda k=chiave_tema: finestra.imposta_tema(k, salva=False))
        for s in SEZIONI:
            passi.append(lambda c=s.chiave: finestra.vai_a(c, salva=False))
            passi.append(lambda n=f"{chiave_tema}_{s.chiave}": foto(n))
        passi.append(lambda: finestra.vai_a("panoramica", salva=False))
        passi.append(finestra.apri_menu)
        passi.append(lambda n=f"{chiave_tema}_menu_aperto": foto(n))
        passi.append(lambda: finestra.imposta_menu_fisso(True, salva=False))
        passi.append(lambda: finestra.menu.imposta_larghezza(320))
        passi.append(lambda n=f"{chiave_tema}_menu_fisso": foto(n))
        passi.append(lambda: finestra.imposta_menu_fisso(False, salva=False))

    def esegui(indice: int = 0) -> None:
        try:
            if indice < len(passi):
                passi[indice]()
                QTimer.singleShot(60, lambda: esegui(indice + 1))
                return
            (cartella / "esito.txt").write_text("OK\n", encoding="utf-8")
        except Exception:
            (cartella / "esito.txt").write_text("ERRORE\n" + traceback.format_exc(), encoding="utf-8")
        finestra.close()
        QApplication.instance().quit()

    QTimer.singleShot(800, esegui)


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
    if opzioni.prova_avvio:
        cartella = Path(opzioni.prova_avvio)
        prefs = Preferenze(str(cartella / "preferenze-prova.ini"))
        finestra = FinestraPrincipale(prefs, controllo_connessione=False)
        finestra.resize(1280, 800)
        finestra.show()
        prova_avvio(finestra, cartella)
    else:
        finestra = FinestraPrincipale()
        finestra.show()
    codice = app.exec()
    log.info("Chiusura con codice %s", codice)
    return codice


if __name__ == "__main__":
    sys.exit(main())

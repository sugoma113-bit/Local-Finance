"""Scrive le note della versione (Markdown) a partire dalle novità dell'Aiuto.

Uso: python strumenti/note_versione.py [versione] [file]   (predefinita: quella dell'app; senza file stampa)
Esce con errore se la versione non ha novità scritte: così non si pubblica una versione senza note.
"""
import sys
from pathlib import Path

RADICE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RADICE))
from localfinance import __version__  # noqa: E402
from localfinance.aiuto import NOVITA  # noqa: E402

versione = (sys.argv[1] if len(sys.argv) > 1 else __version__).lstrip("vV")
punti = dict(NOVITA).get(versione)
if not punti:
    sys.exit(f"Mancano le novità della versione {versione} in localfinance/aiuto.py")
righe = [f"## Novità della versione {versione}", ""] + [f"- {p}" for p in punti] + [
    "",
    "### Come installare",
    "Se l'app controlla gli aggiornamenti, te lo propone da sola. Altrimenti scarica `LocalFinance-Setup-"
    f"{versione}.exe` qui sotto e avvialo: i tuoi dati restano dove sono.",
    "Windows può mostrare «Windows ha protetto il PC»: clicca **Ulteriori informazioni** e poi **Esegui comunque** "
    "(il programma non è firmato digitalmente). Il file `.sha256` contiene l'impronta per verificare il Setup.",
]
testo = "\n".join(righe) + "\n"
if len(sys.argv) > 2:
    Path(sys.argv[2]).write_text(testo, encoding="utf-8")
else:
    sys.stdout.buffer.write(testo.encode("utf-8"))

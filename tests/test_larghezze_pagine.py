"""Tappa J2: con la finestra stretta (980 px, il minimo) e con il testo grande nessuna pagina deve uscire a destra
(niente scorrimento orizzontale), e all'avvio con «grande» già salvato tutta l'interfaccia è grande."""

import pytest
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QScrollArea

from localfinance.finestra import FinestraPrincipale
from localfinance.preferenze import Preferenze
from tests.test_impostazioni import DialoghiFinti


@pytest.fixture()
def carattere_ripristinato():
    from localfinance.app import crea_app
    app = QApplication.instance()
    prima = QFont(app.font())
    crea_app([])   # come all'avvio vero: carattere dell'app impostato prima della finestra
    yield
    app.setFont(prima)


def _finestra(qtbot, dimensione: str, larghezza: int) -> FinestraPrincipale:
    p = Preferenze()
    p.dimensione_testo = dimensione
    f = FinestraPrincipale(preferenze=p, controllo_connessione=False, dialoghi=DialoghiFinti(),
                           copie_automatiche=False, controllo_aggiornamenti=False)
    qtbot.addWidget(f)
    f.resize(larghezza, 800)
    f.show()
    return f


def _sporgenza(pagina) -> int:
    """Quanti pixel il contenuto chiede oltre la larghezza visibile (0 se ci sta)."""
    fuori = [0]
    for s in [pagina, *pagina.findChildren(QScrollArea)]:
        if not isinstance(s, QScrollArea):
            continue
        if s.isVisibleTo(pagina) and s.widget() is not None:
            fuori.append(s.widget().minimumSizeHint().width() - s.viewport().width())
            fuori.append(s.horizontalScrollBar().maximum())
    return max(fuori)


@pytest.mark.parametrize("dimensione", ["normale", "grande"])
def test_nessuna_pagina_esce_a_destra_a_980(qtbot, carattere_ripristinato, dimensione):
    f = _finestra(qtbot, dimensione, 980)
    f.pagina["portafoglio"].alterna_demo()   # con le posizioni e i loro pulsanti
    for chiave in ("panoramica", "portafoglio", "bilancio", "analisi", "mercati", "pianifica", "dati", "assistente"):
        f.vai_a(chiave, salva=False)
        qtbot.wait(150)
        assert _sporgenza(f.pagina[chiave]) <= 0, (chiave, dimensione, _sporgenza(f.pagina[chiave]))
    f.close()


SCRIPT_AVVIO = """
import os, sys, tempfile
c = tempfile.mkdtemp()
os.environ.update(FINANZA_DB=c + "/f.db", LOCALFINANCE_PREFERENZE=c + "/p.ini", HOME=c, QT_QPA_PLATFORM="offscreen")
from localfinance.app import crea_app
app = crea_app([""])
from PySide6.QtGui import QFontInfo
from localfinance.finestra import FinestraPrincipale
from localfinance.preferenze import Preferenze
p = Preferenze()
p.dimensione_testo = "grande"
f = FinestraPrincipale(preferenze=p, controllo_connessione=False, copie_automatiche=False,
                       controllo_aggiornamenti=False)
f.resize(1280, 800)
f.show()
app.processEvents()
po = f.pagina["portafoglio"]
misure = [QFontInfo(w.font()).pixelSize() for w in (po.pulsante_aggiungi, po.selettore.pulsanti["MAX"],
                                                     po.spiegazione, po.tabella.horizontalHeader())]
print(QFontInfo(app.font()).pixelSize(), *misure)
"""


@pytest.mark.parametrize("dimensione", ["normale", "grande"])
def test_schede_del_portafoglio_con_importi_lunghi(qtbot, carattere_ripristinato, dimensione):
    """Importi a 6 cifre (1.000 quote a 150 €): le quattro schede vanno 2 + 2 invece di uscire a destra."""
    from PySide6.QtWidgets import QLabel
    f = _finestra(qtbot, dimensione, 980)
    po = f.pagina["portafoglio"]
    po.alterna_demo()
    f.vai_a("portafoglio", salva=False)
    qtbot.wait(150)
    for etichetta, testo in ((po.valore_totale, "1.234.567,89 €"), (po.valore_guadagno, "+987.654,32 €"),
                             (po.valore_oggi, "+12.345,67 €"), (po.valore_periodo, "+123,4%")):
        assert isinstance(etichetta, QLabel)
        etichetta.setText(testo)
    qtbot.wait(150)
    assert _sporgenza(po) <= 0, (dimensione, _sporgenza(po), po.schede_numeri.colonne)
    f.close()


def test_avvio_con_testo_grande_salvato():
    """In un processo nuovo, come all'avvio vero: con «grande» salvato pulsanti, testi e intestazioni sono grandi
    (prima metà interfaccia restava alla dimensione normale)."""
    import os
    import subprocess
    import sys
    radice = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    uscita = subprocess.run([sys.executable, "-c", SCRIPT_AVVIO], cwd=radice, capture_output=True, text=True,
                            timeout=120, env={**os.environ, "PYTHONPATH": radice})
    assert uscita.returncode == 0, uscita.stderr[-2000:]
    atteso, *misure = (int(x) for x in uscita.stdout.split()[-5:])
    assert atteso > 13 and all(m >= atteso - 1 for m in misure), (atteso, misure)

"""Tappa E: tabelle non schiacciate all'avvio e numeri degli assi leggibili."""

import numpy as np
import pandas as pd
import pytest
from PySide6.QtWidgets import QApplication, QTableWidget, QTableWidgetItem, QWidget

from finanza import bilancio as b
from localfinance.finestra import FinestraPrincipale
from localfinance.grafici_widget import GraficoSemplice, scrivi_tacca
from localfinance.pagina_dati import adatta_altezza, riadatta_tabelle
from tests.test_impostazioni import DialoghiFinti


@pytest.fixture()
def finestra(qtbot):
    f = FinestraPrincipale(controllo_connessione=False, dialoghi=DialoghiFinti(), copie_automatiche=False)
    f.barra_laterale.animata = False
    qtbot.addWidget(f)
    f.resize(1280, 800)
    f.show()
    yield f
    f.close()


def _riempi(t: QTableWidget, righe: int) -> None:
    t.setColumnCount(2)
    t.setRowCount(righe)
    for r in range(righe):
        for c in range(2):
            t.setItem(r, c, QTableWidgetItem(f"riga {r}"))


def test_tabella_si_rimisura_quando_cambia_il_testo(qtbot):
    contenitore = QWidget()
    qtbot.addWidget(contenitore)
    t = QTableWidget(contenitore)
    _riempi(t, 4)
    adatta_altezza(t, 1, 10)
    prima = t.height()
    f = t.font()
    f.setPointSize(f.pointSize() * 2)   # come all'avvio: il testo più grande arriva dopo
    t.setFont(f)
    riadatta_tabelle(contenitore)
    assert t.height() > prima
    assert t.property("adatta_righe") in ((1, 10), [1, 10])


def test_riavvio_con_conti_gia_presenti_tabelle_intere(qtbot):
    for i in range(5):
        b.salva_conto({"nome": f"Conto {i}", "tipo": "corrente", "saldo_iniziale": 100 * i})
    f = FinestraPrincipale(controllo_connessione=False, dialoghi=DialoghiFinti(), copie_automatiche=False)
    f.barra_laterale.animata = False
    qtbot.addWidget(f)
    f.resize(1280, 800)
    f.show()
    qtbot.wait(50)
    QApplication.processEvents()
    for t in f.findChildren(QTableWidget):
        limiti = t.property("adatta_righe")
        if not limiti or t.rowCount() == 0:
            continue
        righe = max(int(limiti[0]), min(t.rowCount(), int(limiti[1])))
        necessaria = t.horizontalHeader().height() + righe * t.rowHeight(0) + 2 * t.frameWidth()
        assert t.height() >= necessaria, t.objectName()
    f.close()


def test_conti_nuovi_hanno_colori_diversi():
    for i in range(4):
        b.salva_conto({"nome": f"C{i}", "tipo": "corrente"})
    colori = list(b.conti()["colore"])
    assert len(set(colori)) == len(colori)


@pytest.mark.parametrize("valore, passo, massimo, atteso", [
    (20000, 5000, 20000, "20.000"),
    (251150, 50, 251200, "251.150"),
    (1.5, 0.5, 2, "1,5"),
    (-3000, 1000, 3000, "−3.000"),
    (100_000_000, 20_000_000, 100_000_000, "100 mln"),
    (1_200_000, 200_000, 1_400_000, "1,2 mln"),
    (0.0000001, 0.5, 2, "0"),
    (0.0000643, 0.000001, 0.0001, "0,000064"),
    (950_000, 50_000, 1_200_000, "0,95 mln"),
    (9e11, 1e11, 1e12, "900 mld"),
])
def test_tacche_all_italiana(valore, passo, massimo, atteso):
    assert scrivi_tacca(valore, passo, massimo) == atteso


def test_asse_senza_notazione_scientifica(qtbot):
    g = GraficoSemplice()
    qtbot.addWidget(g)
    date_ = pd.date_range("2025-01-01", periods=10)
    g.linee([{"nome": "Totale", "date": date_, "valori": np.linspace(1e8, 2e8, 10)}])
    asse = g.getPlotItem().getAxis("left")
    testi = asse.tickStrings([1e8, 1.5e8, 2e8], 1, 5e7)
    assert all("e+" not in x for x in testi)
    assert asse.labelUnitPrefix == ""


def test_scala_non_esagerata(qtbot):
    g = GraficoSemplice()
    qtbot.addWidget(g)
    date_ = pd.date_range("2025-01-01", periods=10)
    g.linee([{"nome": "Totale", "date": date_, "valori": np.linspace(251150, 251200, 10)}], scala_minima=True)
    basso, alto = g.getPlotItem().getViewBox().viewRange()[1]
    assert alto - basso >= 0.05 * 251200 * 0.99


def test_un_solo_giorno_mostra_un_messaggio(qtbot):
    g = GraficoSemplice()
    qtbot.addWidget(g)
    g.linee([{"nome": "Totale", "date": pd.date_range("2025-01-01", periods=1), "valori": [100.0]}])
    assert g._vuoto
    g.linee([{"nome": "Totale", "date": pd.date_range("2025-01-01", periods=3), "valori": [1.0, 2.0, 3.0]}])
    assert not g._vuoto


def test_linee_dello_stesso_colore_diventano_diverse(qtbot):
    g = GraficoSemplice()
    qtbot.addWidget(g)
    date_ = pd.date_range("2025-01-01", periods=5)
    g.linee([{"nome": n, "date": date_, "valori": np.arange(5.0) + i, "colore": "#60A5FA"}
             for i, n in enumerate(("A", "B", "C"))])
    penne = {it.opts["pen"].color().name() for it in g.getPlotItem().listDataItems()
             if it.name() in ("A", "B", "C")}
    assert len(penne) == 3

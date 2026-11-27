"""Tappa 9: importazione degli estratti dall'interfaccia del Bilancio."""

import pytest
from PySide6.QtWidgets import QComboBox, QDialog

from finanza import bilancio as b
from localfinance.dialogo_estratto import DialogoImportaEstratto
from localfinance.finestra import FinestraPrincipale
from tests.test_bilancio_ui import _accetta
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


@pytest.fixture
def cartella(finestra, tmp_path):
    pb = finestra.pagina_bilancio
    finestra.dialoghi.risposte["scegli_cartella"] = tmp_path
    pb.crea_estratti_prova()
    assert finestra.dialoghi.mostrati[-1][0] == "informa"
    return tmp_path / "Estratti di prova"


def test_importa_con_anteprima_categoria_imparata_e_saldo(finestra, cartella, monkeypatch, qtbot):
    pb = finestra.pagina_bilancio
    avvisi = []
    pb.avviso.connect(avvisi.append)
    pb.importa_estratto(cartella / "Poste - rendiconto di prova.pdf")
    assert "Crea prima i tuoi conti" in avvisi[-1]
    b.crea_conti_suggeriti([n for n, *_ in b.CONTI_SUGGERITI])
    pb.aggiorna()
    visti = {}

    def prepara(d: DialogoImportaEstratto):
        if visti:
            return
        visti["dialogo"] = d
        assert d.conto.currentText() == "Poste Italiane", ([d.conto.itemText(i) for i in range(d.conto.count())], d.lettura.banca, b.conti()[["nome","istituto","tipo"]].values.tolist())
        assert d.controllo.isVisibleTo(d)
        assert "da importare" in d.riassunto.text() and "da controllare" in d.riassunto.text()
        d.filtro.setCurrentIndex(d.filtro.findData("controllare"))
        assert d.tabella.rowCount() == 3                          # Sapori di Mare, tre mesi
        combo = d.tabella.cellWidget(0, 4)
        assert isinstance(combo, QComboBox)
        combo.setCurrentIndex(combo.findText("Ristoranti e bar"))
        d.filtro.setCurrentIndex(d.filtro.findData("trasferimenti"))
        assert d.tabella.rowCount() == 9                          # 3 prelievi + 6 giroconti
        d.filtro.setCurrentIndex(0)
        assert d.pulsanti.button(d.pulsanti.StandardButton.Ok).text().startswith("Importa ")

    _accetta(pb, monkeypatch, prepara)
    pb.importa_estratto(cartella / "Poste - rendiconto di prova.pdf")
    m = b.movimenti()
    sapori = m[m["controparte"] == "Sapori Di Mare"]
    assert len(sapori) == 3 and sapori["nome_categoria"].tolist().count("Ristoranti e bar") == 1
    # assegnare la categoria dall'elenco: diventa regola e vale anche per gli altri
    pb.scegli_scheda("movimenti")
    monkeypatch.setattr(pb, "movimenti_selezionati", lambda: [sapori[sapori["categoria"].isna()].iloc[0].to_dict()])
    pb.scelta_categoria_rapida.setCurrentIndex(pb.scelta_categoria_rapida.findData(b.categoria_per_nome("Ristoranti e bar")))
    messaggi = []
    pb.avviso.connect(messaggi.append)
    pb.assegna_categoria()
    assert "ricorderò" in messaggi[-1] and "altri 1" in messaggi[-1]
    m = b.movimenti()
    assert (m[m["controparte"] == "Sapori Di Mare"]["nome_categoria"] == "Ristoranti e bar").all()
    # Trade Republic CSV: niente saldi nel file → l'app chiede il saldo di oggi
    finestra.dialoghi.risposte["chiedi_testo"] = "1.234,56"
    pb.importa_estratto(cartella / "Trade Republic - esportazione di prova.csv")
    tr = b.conti().set_index("nome").loc["Trade Republic", "uuid"]
    assert b.saldo(tr) == pytest.approx(1234.56)
    # file non riconosciuto
    sbagliato = cartella / "LEGGIMI.txt"
    pb.importa_estratto(sbagliato)
    assert finestra.dialoghi.mostrati[-1][0] == "errore"


def test_annulla_non_salva_nulla(finestra, cartella, monkeypatch):
    pb = finestra.pagina_bilancio
    b.crea_conti_suggeriti(["Revolut"])
    monkeypatch.setattr(pb, "_esegui", lambda d: QDialog.DialogCode.Rejected == 1)
    pb.importa_estratto(cartella / "Revolut - estratto di prova.csv")
    assert len(b.movimenti()) == 0

"""Tappa 8: pagina Bilancio, dialoghi e patrimonio netto nella Panoramica."""

from datetime import date, timedelta

import pytest
from PySide6.QtWidgets import QDialog

from finanza import bilancio as b
from finanza import operazioni as o
from localfinance.finestra import FinestraPrincipale
from localfinance.pagina_bilancio import DialogoAbbonamento, DialogoCategoria, DialogoConto, DialogoMovimento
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


def _accetta(pagina, monkeypatch, prepara=None):
    def esegui(d):
        if prepara:
            prepara(d)
        d.conferma()
        return d.result() == QDialog.DialogCode.Accepted
    monkeypatch.setattr(pagina, "_esegui", esegui)


def test_primo_avvio_crea_i_conti_suggeriti(finestra):
    pb = finestra.pagina_bilancio
    assert pb.vuoto.isVisibleTo(pb) and not pb.contenuto.isVisibleTo(pb)
    assert set(pb.caselle_conti) == {"Trade Republic", "Revolut", "Poste Italiane", "PayPal", "Contanti"}
    pb.caselle_conti["Poste Italiane"][0].setChecked(False)
    pb.caselle_conti["Revolut"][1].setValue(523.10)
    pb.crea_conti_suggeriti()
    assert pb.contenuto.isVisibleTo(pb)
    assert b.conti()["nome"].tolist() == ["Trade Republic", "Revolut", "PayPal", "Contanti"]
    assert pb.tabella_conti.rowCount() == 4 and "523,10 €" in pb.n_conti.text()
    assert "€" in finestra.pagina_panoramica.valore_totale.text()   # la panoramica mostra il patrimonio


def test_dialogo_movimento_uscita_entrata_trasferimento(finestra, qtbot):
    b.crea_conti_suggeriti(["Revolut", "PayPal"])
    d = DialogoMovimento(finestra)
    qtbot.addWidget(d)
    assert not d.campo_destinazione.isVisibleTo(d)
    d.campo_importo.setValue(12.5)
    d.campo_descrizione.setText("Pizza")
    d.campo_categoria.setCurrentIndex(d.campo_categoria.findData(b.categoria_per_nome("Ristoranti e bar")))
    d.campo_etichette.setText("Amici, sabato")
    d.conferma()
    m = b.movimenti().iloc[0]
    assert m["importo"] == -12.5 and m["nome_categoria"] == "Ristoranti e bar" and m["etichette"] == "amici, sabato"
    e = DialogoMovimento(finestra, tipo="entrata")
    qtbot.addWidget(e)
    nomi = [e.campo_categoria.itemText(i) for i in range(e.campo_categoria.count())]
    assert any("Stipendio" in n for n in nomi) and not any("Alimentari" in n for n in nomi)
    t = DialogoMovimento(finestra, tipo="trasferimento")
    qtbot.addWidget(t)
    assert t.campo_destinazione.isVisibleTo(t) and not t.campo_categoria.isVisibleTo(t)
    assert t.campo_destinazione.currentData() != t.campo_conto.currentData()
    t.campo_importo.setValue(50)
    t.conferma()
    assert len(b.movimenti()) == 3
    z = DialogoMovimento(finestra)
    qtbot.addWidget(z)
    z.conferma()
    assert "zero" in z.errore.text()


def test_elenco_movimenti_filtri_categoria_rapida_ed_eliminazione(finestra, monkeypatch):
    o.crea_demo()
    pb = finestra.pagina_bilancio
    pb.aggiorna()
    pb.scegli_scheda("movimenti")
    righe = pb.tabella_movimenti.rowCount()
    assert righe > len(pb._movimenti)        # con le intestazioni dei giorni
    assert pb.tabella_movimenti.columnSpan(0, 0) == 4
    pb.filtro_testo.setText("supermercato")
    assert set(pb._movimenti["descrizione"]) == {"Spesa al supermercato"}
    pb.filtro_testo.setText("")
    pb.filtro_periodo.setCurrentIndex(pb.filtro_periodo.findData("tutto"))
    totale = len(pb._movimenti)
    # un movimento senza categoria, poi categoria rapida
    conto = b.conti()["uuid"].iloc[0]
    b.salva_movimento({"conto": conto, "data": date.today(), "importo": -7, "descrizione": "Edicola"})
    pb.aggiorna()
    pb.filtro_categoria.setCurrentIndex(pb.filtro_categoria.findData("__senza__"))
    assert pb._movimenti["descrizione"].tolist() == ["Edicola"]
    pb.tabella_movimenti.selectRow(1)
    pb.scelta_categoria_rapida.setCurrentIndex(pb.scelta_categoria_rapida.findData(b.categoria_per_nome("Svago")))
    pb.assegna_categoria()
    assert b.movimenti().set_index("descrizione").loc["Edicola", "nome_categoria"] == "Svago"
    pb.filtro_categoria.setCurrentIndex(0)
    pb.filtro_testo.setText("Edicola")
    pb.tabella_movimenti.selectRow(1)
    pb.elimina_movimenti()
    assert "Edicola" not in b.movimenti()["descrizione"].tolist()
    pb.filtro_testo.setText("")
    assert len(pb._movimenti) == totale


def test_modifica_movimento_e_trasferimento(finestra, monkeypatch):
    b.crea_conti_suggeriti(["Revolut", "PayPal"])
    rev, pp = b.conti()["uuid"].tolist()
    b.salva_movimento({"conto": rev, "data": date.today(), "importo": -10, "descrizione": "Libro"})
    b.salva_trasferimento(rev, pp, 30, date.today())
    pb = finestra.pagina_bilancio
    pb.aggiorna()
    pb.scegli_scheda("movimenti")

    def prepara(d):
        d.campo_importo.setValue(15)

    _accetta(pb, monkeypatch, prepara)
    righe = {pb.tabella_movimenti.item(i, 0).text(): i for i in range(pb.tabella_movimenti.rowCount())
             if pb.tabella_movimenti.item(i, 0)}
    pb.tabella_movimenti.selectRow(righe["Libro  ·  "] if "Libro  ·  " in righe else
                                   next(i for t, i in righe.items() if t.startswith("Libro")))
    pb.modifica_movimento()
    assert b.movimenti().set_index("descrizione").loc["Libro", "importo"] == -15
    riga_tr = next(i for t, i in righe.items() if t.startswith("Trasferimento da"))
    pb.tabella_movimenti.selectRow(riga_tr)
    pb.modifica_movimento()
    m = b.movimenti()
    tr = m[m["tipo"] == "trasferimento"]
    assert sorted(tr["importo"].tolist()) == [-15, 15] and len(tr) == 2


def test_conti_correzione_saldo_e_archiviazione(finestra, monkeypatch):
    b.crea_conti_suggeriti(["Revolut"], {"Revolut": 100})
    pb = finestra.pagina_bilancio
    pb.aggiorna()
    finestra.dialoghi.risposte["chiedi_testo"] = "87,30"
    pb.tabella_conti.selectRow(0)
    pb.correggi_saldo()
    assert b.saldi()["saldo"].iloc[0] == pytest.approx(87.3)
    assert pb.tabella_conti.item(0, 2).text() == "87,30 €"
    _accetta(pb, monkeypatch, lambda d: d.campo_nome.setText("Revolut personale"))
    pb.tabella_conti.selectRow(0)
    pb.modifica_conto()
    assert b.conti()["nome"].tolist() == ["Revolut personale"]
    pb.tabella_conti.selectRow(0)
    pb.archivia_conto()
    assert len(b.conti()) == 0 and pb.vuoto.isVisibleTo(pb)


def test_abbonamenti_dialogo_pagamento_e_avvisi_in_panoramica(finestra, monkeypatch):
    b.crea_conti_suggeriti(["Revolut"], {"Revolut": 100})
    pb = finestra.pagina_bilancio
    pb.aggiorna()

    def prepara(d):
        assert isinstance(d, DialogoAbbonamento)
        d.campo_nome.setText("Musica")
        d.campo_importo.setValue(10)
        d.campo_rinnovo.setDate(d.campo_rinnovo.date().currentDate().addDays(1))
        d.campo_conto.setCurrentIndex(1)

    _accetta(pb, monkeypatch, prepara)
    pb.nuovo_abbonamento()
    assert pb.tabella_abbonamenti.rowCount() == 1 and pb.n_ab_mese.text() == "10,00 €"
    assert "si rinnova" in pb.in_arrivo.text()
    finestra.pagina_panoramica.aggiorna()
    assert any(a["tipo"] == "abbonamento" and "Musica si rinnova domani" in a["testo"]
               for a in finestra.pagina_panoramica.avvisi)
    pb.tabella_abbonamenti.selectRow(0)
    pb.registra_pagamento()
    assert b.saldi()["saldo"].iloc[0] == 90
    pb.tabella_abbonamenti.selectRow(0)
    pb.disattiva_abbonamento()
    assert b.totale_abbonamenti()["quanti"] == 0 and "(disdetto)" in pb.tabella_abbonamenti.item(0, 0).text()


def test_categorie_e_budget(finestra, monkeypatch):
    b.crea_conti_suggeriti(["Revolut"])
    pb = finestra.pagina_bilancio
    pb.aggiorna()
    _accetta(pb, monkeypatch, lambda d: (d.campo_nome.setText("Animali"),))
    pb.nuova_categoria()
    riga = next(i for i in range(pb.tabella_categorie.rowCount()) if "Animali" in pb.tabella_categorie.item(i, 0).text())
    pb.tabella_categorie.selectRow(riga)
    pb.campo_budget.setValue(80)
    pb.imposta_budget()
    assert b.budget()[b.categoria_per_nome("Animali")] == 80
    assert any(r["nome"] == "Animali" and r["budget"] == 80 for r in pb.barre_spese._righe)
    riga = next(i for i in range(pb.tabella_categorie.rowCount()) if "Stipendio" in pb.tabella_categorie.item(i, 0).text())
    pb.tabella_categorie.selectRow(riga)
    pb.imposta_budget()
    assert b.categoria_per_nome("Stipendio") not in b.budget()     # solo sulle spese
    riga = next(i for i in range(pb.tabella_categorie.rowCount()) if "Animali" in pb.tabella_categorie.item(i, 0).text())
    pb.tabella_categorie.selectRow(riga)
    pb.elimina_categoria()
    assert b.categoria_per_nome("Animali") is None
    d = DialogoCategoria(finestra)
    d.campo_nome.setText("Casa")
    d.conferma()
    assert "Esiste già" in d.errore.text()


def test_riepilogo_mese_flussi_e_navigazione(finestra):
    o.crea_demo()
    pb = finestra.pagina_bilancio
    pb.aggiorna()
    assert pb.n_entrate.text() == "1.650,00 €" or pb.n_entrate.text().endswith("€")
    assert not pb.flussi.vuoto() and pb.barre_spese._righe
    assert pb.grafico_mesi.legenda is not None
    mese = pb.etichetta_mese.text()
    assert not pb.pulsante_dopo.isEnabled()          # niente mesi futuri
    pb.sposta_mese(-1)
    assert pb.etichetta_mese.text() != mese and pb.pulsante_dopo.isEnabled()
    pb.sposta_mese(-12)
    assert pb.flussi.vuoto()                          # prima dei dati dimostrativi


def test_panoramica_patrimonio_netto_e_demo(finestra):
    pa = finestra.pagina_panoramica
    finestra.pagina_bilancio.creaDemo.emit()
    assert pa.chip_demo.isVisibleTo(pa) and "conti" in pa.sotto_totale.text()
    assert "investimenti" in pa.sotto_totale.text() and "questo mese" in pa.variazione.text()
    totale = sum(b.saldi()["saldo"]) + o.valuta().totali["valore"]
    from localfinance.widget_comuni import euro
    assert pa.valore_totale.text() == euro(totale)
    # blocco del mese: barra dello speso e piano di accumulo dimostrativo
    assert pa.barra_mese.isVisibleTo(pa) and "Spesi" in pa.testo_mese.text()
    assert pa.pac is not None and pa.riga_pac.isVisibleTo(pa)
    # periodi del grafico: solo 6M, 1A e Tutto
    assert set(pa.pulsanti_periodo) == {"6M", "1A", "MAX"}
    pa.scegli_periodo("6M")
    assert finestra.preferenze.valore("panoramica/periodo") == "6M" and pa.pulsanti_periodo["6M"].isChecked()
    vinti = []
    pa.vaiA.connect(vinti.append)
    pa.sotto_totale.linkActivated.emit("bilancio")
    assert vinti == ["bilancio"]
    finestra.pagina_bilancio.cancellaDemo.emit()
    assert not b.ha_demo() and pa.benvenuto.isVisibleTo(pa)


def test_solo_conti_senza_investimenti(finestra):
    b.crea_conti_suggeriti(["Contanti"], {"Contanti": 50}, giorno=date.today() - timedelta(days=3))
    pa = finestra.pagina_panoramica
    pa.aggiorna()
    assert pa.contenuto.isVisibleTo(pa) and pa.valore_totale.text() == "50,00 €"
    assert "investimenti" not in pa.sotto_totale.text() and "conti" in pa.sotto_totale.text()
    assert pa.pac is None and not pa.riga_pac.isVisibleTo(pa)
    assert "Nessuna spesa" in pa.testo_mese.text() and not pa.barra_mese.isVisibleTo(pa)


def test_dialogo_conto_e_tipo(finestra, qtbot):
    d = DialogoConto(finestra)
    qtbot.addWidget(d)
    d.campo_nome.setText("Libretto")
    d.campo_tipo.setCurrentIndex(d.campo_tipo.findData("risparmio"))
    d.campo_saldo.setValue(1000)
    d.conferma()
    c = b.conti().iloc[0]
    assert c["tipo"] == "risparmio" and c["saldo_iniziale_cent"] == 100000

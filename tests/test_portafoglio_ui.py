"""Tappa 6: pagine Portafoglio e Panoramica, dialoghi, avvisi da guardare oggi."""

from datetime import date

import pandas as pd
import pytest
from PySide6.QtWidgets import QDialog

from finanza import db
from finanza import operazioni as o
from finanza import panoramica as pano
from localfinance.finestra import FinestraPrincipale
from localfinance.pagina_portafoglio import DialogoImportaOperazioni, DialogoOperazione, DialogoTitolo
from tests.test_impostazioni import DialoghiFinti


@pytest.fixture()
def finestra(qtbot):
    f = FinestraPrincipale(controllo_connessione=False, dialoghi=DialoghiFinti(), copie_automatiche=False)
    qtbot.addWidget(f)
    f.resize(1280, 800)
    f.show()
    yield f
    f.close()


def _prezzi(ticker, valori, inizio="2025-01-01"):
    db.salva_prezzi(ticker, pd.Series(valori, index=pd.bdate_range(inizio, periods=len(valori)), dtype=float),
                    sostituisci=True, fonte="stooq")
    db.registra_strumento(ticker, nome=f"Titolo {ticker}", fonte="csv", valuta="EUR")   # prezzi in euro


def test_vuoto_poi_dati_dimostrativi_e_cancellazione(finestra):
    po, pa = finestra.pagina_portafoglio, finestra.pagina_panoramica
    assert po.vuoto.isVisibleTo(po) and not po.contenuto.isVisibleTo(po)
    assert pa.benvenuto.isVisibleTo(pa) and not pa.chip_demo.isVisibleTo(pa)
    po.crea_demo()
    assert po.banda_demo.isVisibleTo(po) and po.contenuto.isVisibleTo(po)
    assert not po.pulsante_demo.isVisibleTo(po)  # c'è già quello nella banda gialla
    assert po.tabella.rowCount() == 5 and po.tabella.item(0, 0).text().startswith("DEMO · ")
    assert po.tabella_operazioni.rowCount() == len(o.elenco())
    assert pa.contenuto.isVisibleTo(pa) and pa.chip_demo.isVisibleTo(pa)  # aggiornata dal segnale
    assert "€" in pa.valore_totale.text() and pa.avvisi
    po.cancella_demo()
    assert po.vuoto.isVisibleTo(po) and pa.benvenuto.isVisibleTo(pa)
    assert not o.ha_demo()


def test_dialogo_operazione_salva_e_mostra_errori(finestra, qtbot):
    _prezzi("AAA", [10, 11, 12])
    d = DialogoOperazione(finestra, ticker="AAA")
    qtbot.addWidget(d)
    assert d.ticker() == "AAA" and d.campo_nome.text() == "Titolo AAA"
    d.campo_data.setDate(date(2025, 1, 1))
    d.campo_quantita.setText("1.000,5")
    d.campo_prezzo.setText("10")
    d.campo_costi.setText("1,50")
    assert "Spendi 10.006,50 EUR" in d.totale.text()
    d.conferma()
    assert d.result() == QDialog.DialogCode.Accepted and d.codice
    assert o.elenco()["quantita"].iloc[0] == 1000.5
    # vendita troppo grande: errore nel dialogo, che resta aperto
    v = DialogoOperazione(finestra, ticker="AAA")
    qtbot.addWidget(v)
    v.campo_tipo.setCurrentIndex(v.campo_tipo.findData("vendita"))
    v.campo_quantita.setText("2000")
    v.campo_prezzo.setText("12")
    assert v.totale.text().startswith("Incassi")
    v.conferma()
    assert "possiedi" in v.errore.text() and v.result() != QDialog.DialogCode.Accepted
    # il dividendo mostra l'importo e nasconde quantità e prezzo
    v.campo_tipo.setCurrentIndex(v.campo_tipo.findData("dividendo"))
    assert v.campo_importo.isVisibleTo(v) and not v.campo_quantita.isVisibleTo(v)
    assert v.etichetta_costi.text() == "Tasse trattenute"
    # titolo nuovo scritto a mano
    n = DialogoOperazione(finestra)
    qtbot.addWidget(n)
    n.campo_titolo.setEditText("nuovo.mi")
    assert n.ticker() == "NUOVO.MI"


def test_modifica_elimina_e_impostazioni_del_titolo(finestra, monkeypatch):
    _prezzi("AAA", [10, 11, 12])
    o.salva({"data": date(2025, 1, 1), "ticker": "AAA", "tipo": "acquisto", "quantita": 5, "prezzo": 10})
    po = finestra.pagina_portafoglio
    po.aggiorna()

    def esegui(dialogo):
        if isinstance(dialogo, DialogoOperazione):
            dialogo.campo_quantita.setText("7")
        if isinstance(dialogo, DialogoTitolo):
            dialogo.campo_stop.setValue(8)
            dialogo.casella_piano.setChecked(True)
        dialogo.conferma()
        return dialogo.result() == QDialog.DialogCode.Accepted

    monkeypatch.setattr(po, "_esegui", esegui)
    po.tabella_operazioni.selectRow(0)
    po.modifica_operazione()
    assert o.elenco()["quantita"].iloc[0] == 7 and po.tabella.item(0, 1).text() == "7"
    po.tabella.selectRow(0)
    po.imposta_titolo()
    r = o.valuta().posizioni.iloc[0]
    assert r["stop_pct"] == 8 and r["piano"]
    assert po.tabella.item(0, 9).text().startswith("piano")
    po.tabella_operazioni.selectRow(0)
    po.elimina_operazione()
    assert len(o.elenco()) == 0 and po.vuoto.isVisibleTo(po)


def test_importazione_da_file_con_anteprima(finestra, tmp_path, monkeypatch):
    f = tmp_path / "ops.csv"
    f.write_text("data;tipo;simbolo;quantita;prezzo\n01/02/2025;acquisto;BBB;5;10\n02/02/2025;boh;BBB;1;1\n",
                 encoding="utf-8")
    po = finestra.pagina_portafoglio
    finestra.dialoghi.file_da_aprire = f
    visti = []

    def esegui(dialogo):
        visti.append(dialogo)
        assert isinstance(dialogo, DialogoImportaOperazioni)
        assert dialogo.anteprima.rowCount() == 1 and dialogo.lista_errori.count() == 1
        dialogo.conferma()
        return True

    monkeypatch.setattr(po, "_esegui", esegui)
    monkeypatch.setattr(finestra.dialoghi, "apri_file", lambda *a, **k: f, raising=False)
    po.importa_file()
    assert visti and len(o.elenco()) == 1 and po.tabella.rowCount() == 1


def test_modello_csv(finestra, tmp_path, monkeypatch):
    dest = tmp_path / "modello.csv"
    monkeypatch.setattr(finestra.dialoghi, "salva_con_nome", lambda *a, **k: dest, raising=False)
    finestra.pagina_portafoglio.salva_modello()
    assert len(o.leggi_file(dest).righe) == 3


def test_viste_del_grafico_e_periodo(finestra):
    po = finestra.pagina_portafoglio
    po.crea_demo()
    for k in ("valore", "indice", "guadagno", "perdita"):
        po.vista.setCurrentIndex(po.vista.findData(k))
        assert po.spiegazione.text()
    assert po.confronto.isVisibleTo(po) is False  # «perdita» non ha confronto
    po.vista.setCurrentIndex(po.vista.findData("indice"))
    assert po.confronto.isVisibleTo(po)
    po.selettore.scegli("1A")
    s = po.serie_nel_periodo()
    assert (s.index[-1] - s.index[0]).days <= 366 and po.valore_periodo.text().endswith("%")
    assert finestra.preferenze.valore("portafoglio/periodo") == "1A"
    po.scelta_ripartizione.setCurrentIndex(po.scelta_ripartizione.findData("titolo"))
    assert len(po.barre._righe) == 5


def test_apri_in_analisi(finestra):
    po = finestra.pagina_portafoglio
    po.crea_demo()
    po.tabella.selectRow(0)
    po.apri_in_analisi()
    assert finestra.sezione_corrente == "analisi" and finestra.pagina_analisi.ticker == po.titolo_selezionato()


def test_avvisi_in_ordine_e_al_massimo_tre(finestra):
    _prezzi("GIU", [100, 120, 100])          # dal massimo 120, stop 15% a 102: raggiunto
    _prezzi("SU", [100, 101, 102])
    for t in ("GIU", "SU"):
        o.salva({"data": date(2025, 1, 1), "ticker": t, "tipo": "acquisto", "quantita": 1, "prezzo": 100})
    o.imposta_titolo("GIU", modo_stop="massimo")
    v = o.valuta()
    segnali = {"SU": [{"nome": "Prova", "direzione": 1, "giorni_fa": 0}]}
    a = pano.avvisi(v, oggi=date(2025, 3, 1), segnali=segnali)
    tipi = [x["tipo"] for x in a]
    assert tipi[0] == "stop" and "segnale" in tipi and "vecchi" in tipi
    assert tipi.index("segnale") < tipi.index("vecchi")
    assert "Decidi se vendere" in a[0]["testo"]
    pa = finestra.pagina_panoramica
    pa.aggiorna(segnali={})
    assert pa.lista_avvisi.count() <= pano.MASSIMO_AVVISI
    mp = pano.migliori_peggiori(v)
    assert mp["migliore"]["ticker"] == "SU" and mp["peggiore"]["ticker"] == "GIU"
    po = finestra.pagina_portafoglio
    po.aggiorna()
    assert po.voci_mp["migliore"].text().startswith("Titolo SU")


def test_panoramica_pulsanti_di_benvenuto(finestra, monkeypatch):
    pa = finestra.pagina_panoramica
    aperti = []
    monkeypatch.setattr(finestra.pagina_portafoglio, "aggiungi_operazione", lambda *a: aperti.append(1))
    pa.aggiungiOperazione.emit()
    assert finestra.sezione_corrente == "portafoglio" and aperti
    pa.creaDemo.emit()
    assert o.ha_demo() and pa.contenuto.isVisibleTo(pa)

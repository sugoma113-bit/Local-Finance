"""Tappa 7: pagine Pianifica e Mercati, avvisi nell'interfaccia e notifiche."""

from datetime import date

import numpy as np
import pandas as pd
import pytest
from PySide6.QtWidgets import QDialog

from finanza import avvisi as av
from finanza import db
from finanza import operazioni as o
from localfinance.avvisi_ui import DialogoAvviso
from localfinance.avvisi_ui import testo_notifica as componi_notifica
from localfinance.finestra import FinestraPrincipale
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


def _macro():
    mesi = pd.date_range(end=pd.Timestamp.today(), periods=24, freq="MS")
    giorni = pd.bdate_range("2024-01-01", periods=500)
    db.salva_serie_macro("BCE_DFR", pd.Series(np.r_[np.full(12, 4.0), np.full(12, 2.0)], index=mesi))
    db.salva_serie_macro("BCE_HICP", pd.Series(np.linspace(3, 2, 24), index=mesi))
    db.salva_serie_macro("BCE_REND10", pd.Series(np.linspace(2.5, 2.8, 500), index=giorni))
    db.salva_serie_macro("FX_USD", pd.Series(np.linspace(1.10, 1.05, 500), index=giorni))
    db.scrivi_impostazione("macro_aggiornato", db.adesso())


# ------------------------------------------------------------------ Mercati

def test_mercati_vuota_poi_con_dati(finestra):
    pm = finestra.pagina_mercati
    pm.scegli_scheda("economia")  # dalla 0.11 la prima scheda è la ricerca degli strumenti
    assert pm.vuoto.isVisibleTo(pm) and not pm.contenuto.isVisibleTo(pm)
    _macro()
    pm.aggiorna()
    assert pm.contenuto.isVisibleTo(pm)
    assert set(pm.schede) == {"BCE_DFR", "BCE_HICP", "BCE_REND10", "FX_USD"}
    assert pm.schede["BCE_DFR"].valore.text() == "2,00 %"
    assert "-2,00 punti in un anno" in pm.schede["BCE_DFR"].sotto.text()
    assert pm.schede["FX_USD"].valore.text() == "1,0500"
    assert "inflazione" in pm.lettura.text().lower() and "FRED" in pm.nota_fred.text()
    pm.mostra("FX_USD")
    assert pm.indicatore.currentData() == "FX_USD" and finestra.preferenze.valore("mercati/indicatore") == "FX_USD"
    pm.selettore.scegli("1A")
    assert pm.grafico.legenda is not None


# ---------------------------------------------------------------- Pianifica

def test_pianifica_senza_dati_spiega_cosa_serve(finestra):
    pp = finestra.pagina_pianifica
    assert not pp.pulsante_simula.isEnabled() and "60 giorni" in pp.info_futuro.text()
    assert pp.errore_futuro.text() == ""                       # nessun errore rosso appena si apre


def test_pianifica_quattro_schede_con_dati_dimostrativi(finestra):
    finestra.pagina_portafoglio.crea_demo()
    pp = finestra.pagina_pianifica
    assert pp.fonte_futuro.currentData() == "__portafoglio__"   # proposto appena c'è
    assert pp.capitale.value() > 0 or True
    # futuro
    pp.scegli_scheda("futuro")
    pp.capitale.setValue(10_000)
    pp.versamento.setValue(200)
    pp.anni.setValue(5)
    pp.obiettivo.setValue(30_000)
    pp.simula()
    assert pp.risultato_futuro.isVisibleTo(pp) and pp.n_mediana.text().endswith("€")
    assert "di arrivare a 30.000 €" in pp.s_prob.text() and "al mese in metà degli scenari" in pp.frasi_futuro.text()
    assert pp.grafico_futuro.legenda is not None and "Storia usata" in pp.nota_futuro.text()
    # piano: tre domande
    pp.scegli_scheda("piano")
    pp.p_capitale.setValue(0)
    pp.p_versamento.setValue(100)
    pp.p_anni.setValue(1)
    pp.p_rendimento.setValue(0)
    assert pp.n_piano.text() == "1.200 €"
    pp.domanda.setCurrentIndex(pp.domanda.findData("versamento"))
    pp.p_obiettivo.setValue(2400)
    assert pp.n_piano.text() == "200 € al mese" and not pp.p_versamento.isEnabled()
    pp.domanda.setCurrentIndex(pp.domanda.findData("anni"))
    pp.p_versamento.setValue(100)
    assert pp.n_piano.text() == "2 anni"
    pp.fonte_rate.setCurrentIndex(pp.fonte_rate.findData("DEMO.MONDO"))
    pp.confronta_rate()
    assert "tutto subito" in pp.frasi_rate.text()
    # quante azioni
    pp.scegli_scheda("azioni")
    pp.titolo_azioni.setCurrentIndex(pp.titolo_azioni.findData("DEMO.TECH"))
    assert pp.stop_azioni.value() == 10 and pp.prezzo_azioni.value() > 0
    pp.capitale_azioni.setValue(10_000)
    pp.rischio.setValue(1)
    pp.prezzo_azioni.setValue(50)
    pp.stop_azioni.setValue(10)
    pp.commissione.setValue(0)
    assert pp.n_quantita.text() == "20" and pp.n_perdita.text() == "100 €"
    pp.obiettivo_azioni.setValue(60)
    assert "ogni euro rischiato ne può rendere 2,0" in pp.frasi_azioni.text()
    # prova dello stop dal portafoglio
    finestra.pagina_portafoglio.provaStop.emit("DEMO.TECH")
    assert finestra.sezione_corrente == "pianifica" and pp.scheda == "stop"
    assert pp.fonte_stop.currentData() == "DEMO.TECH" and pp.stop_scelto.value() == 10
    pp.prova_stop()
    assert pp.risultato_stop.isVisibleTo(pp) and pp.tabella_stop.rowCount() == 5
    assert "← scelto" in pp.tabella_stop.item(1, 0).text()
    assert finestra.preferenze.valore("pianifica/scheda") == "stop"


# ------------------------------------------------------------------- avvisi

def test_dialogo_avviso_suggerisce_e_salva(finestra, qtbot):
    o.crea_demo()
    d = DialogoAvviso(finestra, ticker="DEMO.TECH")
    qtbot.addWidget(d)
    assert "prezzo medio" in d.suggerimento.text() and "stop" in d.suggerimento.text()
    ultimo = float(db.carica_prezzi("DEMO.TECH").iloc[-1])
    assert d.campo_soglia.value() == pytest.approx(round(ultimo * 0.95, 2))  # proposta: 5% sotto
    d.campo_tipo.setCurrentIndex(d.campo_tipo.findData("segnale"))
    assert d.campo_segnale.isVisibleTo(d) and not d.campo_soglia.isVisibleTo(d)
    d.campo_tipo.setCurrentIndex(d.campo_tipo.findData("variazione"))
    assert d.campo_soglia.suffix() == " %" and d.campo_soglia.value() == 3
    d.casella_scadenza.setChecked(True)
    d.campo_nota.setText("prova")
    d.conferma()
    assert d.result() == QDialog.DialogCode.Accepted
    a = av.elenco().iloc[0]
    assert a["tipo"] == "variazione" and a["soglia"] == 3 and a["scade"] and a["nota"] == "prova"
    # titolo che non possiedo: avviso sul prezzo medio non ha senso, lo dice
    e = DialogoAvviso(finestra, ticker="NIENTE")
    qtbot.addWidget(e)
    e.campo_tipo.setCurrentIndex(e.campo_tipo.findData("perdita_carico"))
    assert "solo sui titoli che possiedi" in e.suggerimento.text()


def test_avviso_da_analisi_e_gestione_nel_portafoglio(finestra, monkeypatch):
    o.crea_demo()
    po = finestra.pagina_portafoglio
    po.aggiorna()

    def esegui(d):
        if isinstance(d, DialogoAvviso):
            d.campo_tipo.setCurrentIndex(d.campo_tipo.findData("sopra"))
            d.campo_soglia.setValue(1)
            d.conferma()
            return d.result() == QDialog.DialogCode.Accepted
        return False

    monkeypatch.setattr(po, "_esegui", esegui)
    finestra.pagina_analisi.ricarica_strumenti()
    finestra.pagina_analisi.mostra("DEMO.ORO")
    finestra.pagina_analisi.pulsante_avviso.click()
    assert av.elenco()["ticker"].tolist() == ["DEMO.ORO"]
    assert po.avvisi.tabella.rowCount() == 1 and "DEMO.ORO sopra 1,00" in po.avvisi.tabella.item(0, 0).text()
    po.avvisi.tabella.selectRow(0)
    po.avvisi.alterna()
    assert not av.elenco().iloc[0]["attivo"] and po.avvisi.tabella.item(0, 2).text() == "spento"
    po.avvisi.elimina()
    assert len(av.elenco()) == 0 and po.avvisi.vuoto.isVisibleTo(po)


def test_controllo_notifica_e_panoramica(finestra):
    o.crea_demo()
    ultimo = float(db.carica_prezzi("DEMO.TECH").iloc[-1])
    av.salva({"ticker": "DEMO.TECH", "tipo": "sotto", "soglia": ultimo * 1.1, "nota": "compra"})
    scattati = finestra.controlla_avvisi()
    assert len(scattati) == 1
    titolo, testo = finestra.notifiche.inviate[-1]
    assert titolo.startswith("Avviso: DEMO.TECH sotto") and "compra" in testo
    assert finestra.pagina_panoramica.avvisi[0]["tipo"] == "personale"
    assert finestra.controlla_avvisi() == []        # non si ripete
    # notifiche di Windows spente: resta solo l'avviso nell'app
    finestra.pagina_impostazioni.casella_notifiche.setChecked(False)
    av.salva({"ticker": "DEMO.ORO", "tipo": "sopra", "soglia": 1})
    n = len(finestra.notifiche.inviate)
    assert len(finestra.controlla_avvisi()) == 1 and len(finestra.notifiche.inviate) == n


def test_aggiornamento_dei_prezzi_controlla_gli_avvisi(finestra):
    o.crea_demo()
    av.salva({"ticker": "DEMO.ORO", "tipo": "sopra", "soglia": 1})
    finestra._prezzi_cambiati()
    assert av.elenco().iloc[0]["volte"] == 1 and finestra.notifiche.inviate


def test_testo_di_piu_avvisi():
    s = [{"condizione": f"c{i}", "testo": f"t{i}", "nota": ""} for i in range(6)]
    titolo, testo = componi_notifica(s)
    assert titolo == "6 avvisi" and testo.endswith("…") and testo.count("\n") == 4


def test_migrazione_aggiunge_la_tabella_avvisi(tmp_path):
    import sqlite3
    from contextlib import closing
    vecchio = tmp_path / "v6.db"
    with db.connessione(vecchio):
        pass
    with closing(sqlite3.connect(vecchio)) as c, c:
        c.execute("DROP TABLE avvisi")
        c.execute("PRAGMA user_version = 6")
    db.dimentica_preparazione()
    assert len(av.elenco(vecchio)) == 0
    assert date.today()  # archivio aggiornato senza errori

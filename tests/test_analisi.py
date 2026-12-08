"""Tappa 4: candele e volumi dalle fonti (archivio v5), calcoli dei grafici, sezione Analisi,
periodi salvati, «Crea grafico» con viste salvate ed esportazioni."""

from datetime import date

import numpy as np
import pandas as pd
import pytest
from PySide6.QtCore import QDate

from finanza import dati, db
from finanza import grafici as g
from finanza.fonti import eodhd, ohlc, stooq, tiingo, yahoo
from localfinance.crea_grafico import DialogoCreaGrafico
from localfinance.finestra import FinestraPrincipale
from localfinance.grafici_widget import GraficoPrezzi, da_secondi, numero, secondi
from tests.test_impostazioni import DialoghiFinti


def tabella_finta(inizio="2022-01-03", fine="2025-03-11", seme=0, con_ohlc=True):
    giorni = pd.bdate_range(inizio, fine)
    rng = np.random.default_rng(seme)
    c = 100 * np.exp(np.cumsum(rng.normal(0.0003, 0.01, len(giorni))))
    o = np.r_[c[0], c[:-1]]
    df = pd.DataFrame({"apertura": o, "massimo": np.maximum(o, c) * 1.004, "minimo": np.minimum(o, c) * 0.996,
                       "chiusura": c, "volume": rng.integers(1000, 5000, len(giorni)).astype(float)}, index=giorni)
    if not con_ohlc:
        df[["apertura", "massimo", "minimo", "volume"]] = np.nan
    df.index.name = "data"
    return df


# ------------------------------------------------------------ fonti con candele

def test_tabella_ohlc_corregge_in_modo_coerente():
    t = ohlc.tabella([("2025-03-10", 10, 12, 9, 11, 100, 5.5),      # chiusura corretta = metà
                      ("2025-03-11", 11, 10, 12, 11.5, -5),          # massimo/minimo incoerenti, volume < 0
                      ("2025-03-11", 11, 12, 10, 11.6, 50),          # doppione: vince l'ultimo
                      ("data sbagliata", 1, 1, 1, 1, 1),
                      ("2025-03-12", None, None, None, 0, 0)])        # chiusura non valida: scartata
    assert list(t.index.strftime("%Y-%m-%d")) == ["2025-03-10", "2025-03-11"]
    r = t.loc["2025-03-10"]
    assert (r["apertura"], r["massimo"], r["minimo"], r["chiusura"]) == (5, 6, 4.5, 5.5)
    r = t.loc["2025-03-11"]
    assert r["massimo"] >= max(r["apertura"], r["chiusura"]) and r["minimo"] <= min(r["apertura"], r["chiusura"])
    s = ohlc.da_serie(pd.Series([1.0, 2.0], index=pd.bdate_range("2025-01-01", periods=2)))
    assert s["apertura"].isna().all() and s["chiusura"].tolist() == [1, 2]


def test_le_fonti_danno_apertura_massimo_minimo_volume(server_dati):
    server_dati.rotte = {
        "/stooq/q/d/l/": (200, "text/csv", "Date,Open,High,Low,Close,Volume\n2025-03-10,10,11,9,10.5,1000\n"),
        "/eodhd/eod/VWCE.XETRA": (200, "application/json", [
            {"date": "2025-03-10", "open": 100, "high": 104, "low": 98, "close": 102, "adjusted_close": 51,
             "volume": 7}]),
        "/tiingo-api/tiingo/daily/aapl/prices": (200, "application/json", [
            {"date": "2025-03-10T00:00:00Z", "close": 200, "adjOpen": 99, "adjHigh": 101, "adjLow": 97,
             "adjClose": 100, "adjVolume": 5}]),
        "/yahoo/v8/finance/chart/SPY": (200, "application/json", {"chart": {"result": [{
            "timestamp": [1741590000], "indicators": {
                "quote": [{"open": [500.0], "high": [510.0], "low": [490.0], "close": [505.0], "volume": [9]}],
                "adjclose": [{"adjclose": [252.5]}]}}]}}),
    }
    s = stooq.scarica_ohlc("x.de", "k").iloc[0]
    assert (s["apertura"], s["massimo"], s["minimo"], s["chiusura"], s["volume"]) == (10, 11, 9, 10.5, 1000)
    e = eodhd.scarica_ohlc("VWCE.XETRA", "k").iloc[0]
    assert (e["apertura"], e["massimo"], e["minimo"], e["chiusura"]) == (50, 52, 49, 51)
    t = tiingo.scarica_ohlc("AAPL", "k").iloc[0]
    assert (t["apertura"], t["chiusura"], t["volume"]) == (99, 100, 5)
    y = yahoo.scarica_ohlc("SPY").iloc[0]
    assert (y["apertura"], y["massimo"], y["chiusura"]) == (250, 255, 252.5)


def test_archivio_v5_salva_e_rilegge_le_candele():
    df = tabella_finta("2025-01-02", "2025-01-10")
    assert db.salva_prezzi("VWCE.DE", df, sostituisci=True, fonte="stooq") == len(df)
    letto = db.carica_ohlc("VWCE.DE")
    assert list(letto.columns) == ["apertura", "massimo", "minimo", "chiusura", "volume"]
    assert np.allclose(letto.to_numpy(), df.to_numpy())
    assert db.carica_prezzi("VWCE.DE").tolist() == pytest.approx(df["chiusura"].tolist())


def test_storici_vecchi_riscaricati_una_volta_per_le_candele(monkeypatch):
    chiamate = []

    def fonte(ticker, inizio, percorso=None):
        chiamate.append(inizio)
        d = tabella_finta("2024-01-02", "2025-03-10")
        return d[d.index >= pd.Timestamp(inizio)] if inizio else d

    monkeypatch.setitem(dati.SCARICATORI, "stooq", fonte)
    monkeypatch.setattr(dati, "PRONTE_PER_PROVA", {"stooq"})
    # storico salvato prima della tappa 4: solo chiusure, segno «ohlc» a zero
    db.salva_prezzi("VWCE.DE", tabella_finta("2024-01-02", "2025-03-10")["chiusura"], sostituisci=True, fonte="stooq")
    db.registra_strumento("VWCE.DE", fonte="stooq")
    assert db.strumento("VWCE.DE")["ohlc"] == 0
    r = dati.aggiorna_cache("VWCE.DE", oggi=date(2025, 3, 11))  # già aggiornato, ma senza candele
    assert chiamate == [None] and r["stato"] == "aggiornato"
    assert db.strumento("VWCE.DE")["ohlc"] == 1 and db.carica_ohlc("VWCE.DE")["apertura"].notna().all()
    r = dati.aggiorna_cache("VWCE.DE", oggi=date(2025, 3, 11))
    assert r["stato"] == "già aggiornato" and chiamate == [None]  # una sola volta
    # una riserva con storico corto non viene usata per il riscarico completo
    db.segna_ohlc("VWCE.DE", False)
    corte = []
    monkeypatch.setitem(dati.SCARICATORI, "stooq", lambda *a: (_ for _ in ()).throw(dati.ErroreDati("giù")))
    monkeypatch.setitem(dati.SCARICATORI, "eodhd", lambda t, i, p=None: corte.append(i) or fonte(t, i))
    monkeypatch.setattr(dati, "PRONTE_PER_PROVA", {"stooq", "eodhd"})
    dati.aggiorna_cache("VWCE.DE", oggi=date(2025, 3, 12))
    assert corte and corte[0] is not None and len(db.carica_prezzi("VWCE.DE")) > 250


# ------------------------------------------------------------------ calcoli

def test_periodi():
    primo, ultimo = date(2020, 1, 2), date(2025, 3, 12)  # mercoledì
    assert g.intervallo("1G", primo, ultimo) == (date(2025, 3, 6), ultimo)  # 5 giorni di borsa
    assert g.intervallo("1M", primo, ultimo) == (date(2025, 2, 12), ultimo)
    assert g.intervallo("YTD", primo, ultimo) == (date(2025, 1, 1), ultimo)
    assert g.intervallo("5A", primo, ultimo) == (date(2020, 3, 12), ultimo)
    assert g.intervallo("MAX", primo, ultimo) == (primo, ultimo)
    assert g.intervallo("5A", date(2023, 1, 2), ultimo)[0] == date(2023, 1, 2)  # non prima dei dati
    with pytest.raises(ValueError):
        g.intervallo("7Q", primo, ultimo)


def test_numeri_chiave_e_frase():
    s = pd.Series([100, 110, 99, 120, 121.0], index=pd.bdate_range("2025-03-03", periods=5))
    n = g.numeri_chiave(s, date(2025, 3, 3), date(2025, 3, 7), "1M")
    assert n["prezzo"] == 121 and n["rendimento"] == pytest.approx(0.21)
    assert n["variazione_giorno"] == pytest.approx(121 / 120 - 1)
    assert n["perdita_massima"] == pytest.approx(-0.1) and n["perdita_dal"] == date(2025, 3, 4)
    assert n["volatilita"] is None  # meno di 20 giorni
    assert n["frase"] == "Nell'ultimo mese +21,0%; il calo peggiore dal punto più alto è stato -10,0%."
    assert g.numeri_chiave(s, date(2025, 3, 3), date(2025, 3, 7), "1G")["rendimento"] == pytest.approx(121 / 120 - 1)
    lunga = tabella_finta()["chiusura"]
    n = g.numeri_chiave(lunga, date(2024, 3, 11), date(2025, 3, 11), "1A")
    assert n["rischio"] in ("basso", "medio", "alto") and 0.1 < n["volatilita"] < 0.25
    assert g.livello_rischio(0.05) == "basso" and g.livello_rischio(0.15) == "medio" and g.livello_rischio(0.3) == "alto"
    assert g.numeri_chiave(pd.Series(dtype=float), date(2025, 1, 1), date(2025, 2, 1))["prezzo"] is None


def test_ricampiona_e_heikin_ashi():
    df = tabella_finta("2025-03-03", "2025-03-14")
    s = g.ricampiona(df, "S")
    assert list(s.index.strftime("%Y-%m-%d")) == ["2025-03-07", "2025-03-14"]
    prima = df.loc["2025-03-03":"2025-03-07"]
    r = s.iloc[0]
    assert r["apertura"] == prima["apertura"].iloc[0] and r["chiusura"] == prima["chiusura"].iloc[-1]
    assert r["massimo"] == prima["massimo"].max() and r["minimo"] == prima["minimo"].min()
    assert r["volume"] == prima["volume"].sum()
    assert len(g.ricampiona(tabella_finta(), "M")) == 39
    ha = g.heikin_ashi(df)
    assert ha["chiusura"].iloc[0] == pytest.approx(df.iloc[0][["apertura", "massimo", "minimo", "chiusura"]].mean())
    assert ha["apertura"].iloc[1] == pytest.approx((ha["apertura"].iloc[0] + ha["chiusura"].iloc[0]) / 2)
    assert (ha["massimo"] >= ha[["apertura", "chiusura"]].max(axis=1) - 1e-9).all()
    assert g.ha_candele(df) and not g.ha_candele(tabella_finta(con_ohlc=False))
    assert g.raggruppamento_automatico(date(2025, 1, 1), date(2025, 3, 1)) == "G"
    assert g.raggruppamento_automatico(date(2023, 1, 1), date(2025, 3, 1)) == "S"
    assert g.raggruppamento_automatico(date(2015, 1, 1), date(2025, 3, 1)) == "M"


def test_altri_grafici():
    s = pd.Series([100, 120, 90, 130.0], index=pd.bdate_range("2025-01-01", periods=4))
    assert g.perdita_dal_massimo(s).tolist() == pytest.approx([0, 0, -0.25, 0])
    lunga = tabella_finta()["chiusura"]
    d = g.distribuzione(lunga)
    assert d["conteggi"].sum() == d["giorni"] == len(lunga) - 1 and 0.3 < d["positivi"] < 0.7
    assert g.distribuzione(s) is None
    t = g.tabella_rendimenti_mensili(lunga)
    assert list(t.index) == [2025, 2024, 2023, 2022] and "Anno" in t.columns
    b = g.base_100({"A": lunga, "B": lunga * 2}, date(2024, 1, 2), date(2025, 1, 2))
    assert (b.iloc[0] == 100).all() and b["A"].equals(b["B"])
    m = g.medie_mobili(lunga)
    assert set(m) == {50, 200} and m[200].index[0] == lunga.index[199]
    st = g.linea_stop(s, 10)
    assert st.tolist() == pytest.approx([90, 108, 108, 117])
    assert g.stop_storico(lunga, 15)["casi"] > 0 and g.stop_storico(s, 15) is None


def _strumenti_in_archivio():
    db.salva_prezzi("VWCE.DE", tabella_finta(seme=1), sostituisci=True, fonte="stooq")
    db.registra_strumento("VWCE.DE", nome="Vanguard", fonte="stooq", valuta="EUR")
    db.segna_ohlc("VWCE.DE")
    db.salva_prezzi("AAPL", tabella_finta(seme=2), sostituisci=True, fonte="tiingo")
    db.registra_strumento("AAPL", nome="Apple", fonte="tiingo", valuta="USD")
    db.segna_ohlc("AAPL")
    db.salva_serie_macro("BCE_DFR", pd.Series([4.0, 3.75, 3.5], index=pd.to_datetime(
        ["2024-06-12", "2024-09-18", "2024-10-23"])), fonte="bce")


def test_catalogo_e_viste_personalizzate():
    _strumenti_in_archivio()
    codici = {v["codice"] for v in g.catalogo()}
    assert {"prezzo:AAPL", "rend:VWCE.DE", "perdita:AAPL", "volatilita:AAPL", "macro:BCE_DFR"} <= codici
    conf = {"serie": [{"codice": "prezzo:VWCE.DE"}, {"codice": "macro:BCE_DFR", "asse": "destra"}],
            "tipo": "linea", "periodo": {"rapido": "1A"}, "raggruppamento": "S", "scala": "normale"}
    v = g.costruisci_vista(conf)
    assert [t["asse"] for t in v["tracce"]] == ["sinistra", "destra"] and v["periodo"][1] == date(2025, 3, 11)
    assert v["tracce"][0]["date"][-1].weekday() <= 4 and len(v["tracce"][0]["valori"]) < 60
    conf["periodo"] = {"dal": "2024-01-01", "al": "2024-06-30"}
    conf["scala"] = "base100"
    v = g.costruisci_vista(conf)
    assert v["tracce"][0]["valori"][0] == pytest.approx(100) and v["periodo"] == (date(2024, 1, 1), date(2024, 6, 30))
    conf["serie"] = [{"codice": "rend:VWCE.DE"}]
    assert "non si possono far partire da 100" in g.costruisci_vista(conf)["nota"]
    disp = g.costruisci_vista({"serie": [{"codice": "prezzo:AAPL"}, {"codice": "prezzo:VWCE.DE"}],
                               "tipo": "dispersione", "periodo": {"rapido": "1A"}})
    assert len(disp["dispersione"]["x"]) > 200 and "Correlazione" in disp["nota"]
    assert "esattamente due" in g.costruisci_vista({"serie": [{"codice": "prezzo:AAPL"}], "tipo": "dispersione"})["nota"]
    assert list(g.tabella_vista(disp).columns)[0] == "Data"
    assert g.costruisci_vista({"serie": []})["nota"] == "Scegli almeno una serie."


def test_viste_e_periodi_nell_archivio():
    codice = db.salva_vista("Il mio grafico", {"serie": [{"codice": "prezzo:AAPL"}]})
    assert db.viste()[0]["configurazione"]["serie"][0]["codice"] == "prezzo:AAPL"
    assert db.salva_vista("Rinominato", {"serie": []}, codice) == codice and db.viste()[0]["nome"] == "Rinominato"
    db.elimina_vista(codice)
    assert db.viste() == []
    p = db.salva_periodo("Dal primo acquisto", date(2024, 2, 1), None)
    assert db.periodi() == [{"uuid": p, "nome": "Dal primo acquisto", "inizio": date(2024, 2, 1), "fine": None}]
    db.elimina_periodo(p)
    assert db.periodi() == []


# --------------------------------------------------------------- interfaccia

@pytest.fixture()
def finestra(qtbot):
    _strumenti_in_archivio()
    dialoghi = DialoghiFinti()
    f = FinestraPrincipale(controllo_connessione=False, dialoghi=dialoghi, copie_automatiche=False)
    qtbot.addWidget(f)
    f.resize(1280, 800)
    f.show()
    f.vai_a("analisi")
    f.dialoghi_finti = dialoghi
    yield f
    f.close()


def test_analisi_mostra_numeri_e_periodi(finestra):
    p = finestra.pagina_analisi
    assert p.ticker in ("AAPL", "VWCE.DE") and p.contenuto.isVisible()
    p.mostra("VWCE.DE")
    assert p.periodo_rapido == "1A" and p.pulsanti_periodo["1A"].isChecked()
    assert (p.inizio, p.fine) == (date(2024, 3, 11), date(2025, 3, 11))
    assert p.valore_prezzo.text().endswith("EUR") and "Nell'ultimo anno" in p.frase.text()
    assert p.valore_rischio.text() in ("Basso", "Medio", "Alto")
    p.scegli_periodo("YTD")
    assert p.inizio == date(2025, 1, 1) and p.dal.date() == QDate(2025, 1, 1) and "Da inizio anno" in p.frase.text()
    assert finestra.preferenze.valore("analisi/periodo") == "YTD"
    # periodo libero con le date: nessun pulsante rapido acceso
    p.dal.setDate(QDate(2024, 6, 3))
    p._date_scritte()
    assert p.inizio == date(2024, 6, 3) and p.periodo_rapido is None
    assert not any(b.isChecked() for b in p.pulsanti_periodo.values())
    assert "Nel periodo scelto" in p.frase.text()
    # trascinando nel navigatore
    p._intervallo_dal_grafico(date(2023, 1, 2), date(2023, 12, 29))
    assert (p.inizio, p.fine) == (date(2023, 1, 2), date(2023, 12, 29)) and "dal 02/01/2023" in p.sotto_rendimento.text()
    p._ripristina_periodo()
    assert p.periodo_rapido == "YTD"


def test_periodi_salvati(finestra):
    p = finestra.pagina_analisi
    p.mostra("VWCE.DE")
    p.imposta_intervallo(date(2024, 2, 1), date(2025, 3, 11))
    finestra.dialoghi_finti.risposte["chiedi_testo"] = "Dal mio primo acquisto"
    assert p.salva_periodo()
    salvato = db.periodi()[0]
    assert salvato["inizio"] == date(2024, 2, 1) and salvato["fine"] is None  # arriva sempre all'ultimo giorno
    assert "finisce sempre all'ultimo giorno" in finestra.avviso.text()
    p.scegli_periodo("1M")
    p._periodo_salvato_scelto(1)
    assert (p.inizio, p.fine) == (date(2024, 2, 1), date(2025, 3, 11))
    p.periodi_salvati.setCurrentIndex(1)
    p.elimina_periodo()
    assert db.periodi() == [] and p.periodi_salvati.count() == 1


def test_tipi_di_grafico(finestra):
    p = finestra.pagina_analisi
    p.mostra("VWCE.DE")
    for tipo, widget in (("linea", p.grafico), ("candele", p.grafico), ("ohlc", p.grafico), ("heikin", p.grafico),
                         ("area", p.grafico), ("perdita", p.grafico_semplice), ("mensili", p.tabella_mensile),
                         ("distribuzione", p.grafico_distribuzione)):
        p.tipo.setCurrentIndex(p.tipo.findData(tipo))
        assert p.pila.currentWidget() is widget, tipo
        assert not p.nota.isVisible(), (tipo, p.nota.text())
    assert "Su 251 giorni" in p.spiegazione.text() or "giorni:" in p.spiegazione.text()
    assert finestra.preferenze.valore("analisi/tipo") == "distribuzione"
    p.tipo.setCurrentIndex(p.tipo.findData("candele"))
    assert p.raggruppa.isVisibleTo(p.opzioni) and p.regola_candele() == "S"  # un anno: candele settimanali
    p.scegli_periodo("3M")
    assert p.regola_candele() == "G"
    p.raggruppa.setCurrentIndex(p.raggruppa.findData("M"))
    assert p.regola_candele() == "M"
    p.casella_volumi.setChecked(True)
    p.casella_medie.setChecked(True)
    p.casella_stop.setChecked(True)
    assert p.grafico.volumi.isVisible() and finestra.preferenze.booleano("analisi/volumi")


def test_candele_non_disponibili_con_solo_chiusure(finestra):
    db.salva_prezzi("MIO", tabella_finta(con_ohlc=False)["chiusura"], sostituisci=True, fonte="csv")
    db.registra_strumento("MIO", fonte="csv")
    p = finestra.pagina_analisi
    p.ricarica_strumenti()
    p.mostra("MIO")
    p.tipo.setCurrentIndex(p.tipo.findData("candele"))
    assert p.nota.isVisible() and "solo i prezzi di chiusura" in p.nota.text()
    p.casella_volumi.setChecked(True)
    assert "Nessun dato sui volumi" in p.nota.text()


def test_dettagli_rischio_confronto_fondamentali(finestra):
    p = finestra.pagina_analisi
    p.mostra("VWCE.DE")
    p.pulsante_dettagli.setChecked(True)
    assert "lo stop sarebbe a" in p.testo_rischio.text() and "Nella storia" in p.testo_rischio.text()
    assert "solo per le società quotate negli Stati Uniti" in p.testo_fondamentali.text()
    assert not p.pulsante_fondamentali.isVisible()
    p.confronti[0].setCurrentIndex(p.confronti[0].findData("AAPL"))
    assert "AAPL" in p.testo_confronto.text() and "VWCE.DE" in p.testo_confronto.text()
    p.mostra("AAPL")
    p.scegli_avanzata("fondamentali")
    assert p.pulsante_fondamentali.isVisible() and "Non ancora scaricati" in p.testo_fondamentali.text()


def test_esportazioni(finestra, tmp_path):
    p = finestra.pagina_analisi
    p.mostra("VWCE.DE")
    p.scegli_periodo("1M")
    finestra.dialoghi_finti.risposte["salva_con_nome"] = str(tmp_path)
    immagine = p.esporta_immagine()
    assert immagine.exists() and immagine.stat().st_size > 2000
    file = p.esporta_dati()
    testo = file.read_text(encoding="utf-8-sig")
    assert testo.splitlines()[0] == "Data;Apertura;Massimo;Minimo;Chiusura;Volume" and "2025-03-11" in testo


def test_crea_grafico_salva_apre_ed_elimina(finestra, qtbot, tmp_path):
    p = finestra.pagina_analisi
    p.mostra("VWCE.DE")
    d = p.apri_crea_grafico()
    qtbot.addWidget(d)
    assert d.codici_scelti() == ["prezzo:VWCE.DE"]  # parte dallo strumento che si stava guardando
    assert d.scegli("macro:BCE_DFR", "destra") and d.configurazione()["serie"][1]["asse"] == "destra"
    assert len(d._vista["tracce"]) == 2 and d.pulsante_salva.isEnabled()
    d.filtro.setText("apple")
    visibili = [d.catalogo.item(i).text() for i in range(d.catalogo.count()) if not d.catalogo.item(i).isHidden()]
    assert visibili and all("Apple" in v for v in visibili)
    finestra.dialoghi_finti.risposte["chiedi_testo"] = "ETF e tassi"
    codice = d.salva()
    assert db.viste()[0]["nome"] == "ETF e tassi" and p.elenco_viste.item(0).text() == "ETF e tassi"
    finestra.dialoghi_finti.risposte["salva_con_nome"] = str(tmp_path)
    assert d.esporta_immagine().exists() and "ETF e tassi" in d.esporta_dati().name
    d.close()
    p.elenco_viste.setCurrentRow(0)
    riaperto = p.apri_vista(p._vista_scelta())
    qtbot.addWidget(riaperto)
    assert riaperto.codice == codice and riaperto.codici_scelti() == ["prezzo:VWCE.DE", "macro:BCE_DFR"]
    riaperto.tipo.setCurrentIndex(riaperto.tipo.findData("dispersione"))
    assert riaperto.grafico_dispersione.isVisible() or riaperto._vista.get("dispersione") is not None \
        or "troppo pochi" in riaperto.nota.text()
    riaperto.close()
    finestra.dialoghi_finti.risposte["conferma"] = True
    assert p.elimina_vista() and db.viste() == []


def test_crea_grafico_limiti_e_serie_mancanti(qtbot):
    _strumenti_in_archivio()
    d = DialogoCreaGrafico(DialoghiFinti(), configurazione={
        "serie": [{"codice": "prezzo:SPARITO"}, {"codice": "prezzo:AAPL"}], "tipo": "barre",
        "periodo": {"rapido": "3M"}, "raggruppamento": "M", "scala": "log"})
    qtbot.addWidget(d)
    assert d.codici_scelti() == ["prezzo:AAPL"] and "SPARITO" in d.nota.text()
    for codice in ("rend:AAPL", "perdita:AAPL", "volatilita:AAPL", "prezzo:VWCE.DE", "rend:VWCE.DE"):
        d.scegli(codice)
    assert len(d.codici_scelti()) == 6
    assert not d.scegli("perdita:VWCE.DE") or len(d.codici_scelti()) == 6
    assert "Al massimo 6" in d.nota.text()


# ------------------------------------------------------------------ widget

def test_grafico_valori_al_passaggio_e_intervallo(qtbot):
    w = GraficoPrezzi()
    qtbot.addWidget(w)
    w.resize(900, 500)
    w.show()
    df = tabella_finta("2025-01-02", "2025-03-11")
    w.imposta("candele", df, df["chiusura"], date(2025, 2, 3), date(2025, 3, 11), volumi=True)
    assert w.intervallo_visibile() == (date(2025, 2, 3), date(2025, 3, 11))
    assert "Apertura" in w._righe[-1] and "11/03/2025" in w._righe[-1] and "Volume" in w._righe[-1]
    ricevuti = []
    w.intervalloCambiato.connect(lambda a, b: ricevuti.append((a, b)))
    a, b = secondi([pd.Timestamp("2025-01-06"), pd.Timestamp("2025-02-28")])
    w.regione.setRegion((a, b))
    w._regione_spostata()
    qtbot.waitUntil(lambda: bool(ricevuti), timeout=2000)
    assert ricevuti[-1] == (date(2025, 1, 6), date(2025, 2, 28))
    w.imposta("linea", df.iloc[:0], df["chiusura"].iloc[:0], date(2025, 1, 2), date(2025, 1, 3))
    assert w.vuoto.toPlainText() == "Nessun prezzo da mostrare"


def test_conversioni():
    assert da_secondi(secondi([pd.Timestamp("2025-03-11")])[0]) == date(2025, 3, 11)
    assert secondi(pd.DatetimeIndex(["2025-03-11"]).as_unit("ns"))[0] == secondi([date(2025, 3, 11)])[0]
    assert numero(1234.5) == "1.234,50" and numero(float("nan")) == "—"

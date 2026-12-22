"""Tappa F (0.15.2): correzioni chieste dai tre revisori sulla 0.15.1."""

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from finanza import bilancio as b
from finanza import db, estratti
from finanza import importa_estratti as ie
from finanza import operazioni as o
from finanza import pianifica as pf
from finanza import simulazione as sim
from finanza.formati import decimali_prezzo
from finanza.fonti import yahoo

REVOLUT_EXCEL = (
    "Type;Product;Started Date;Completed Date;Description;Amount;Fee;Currency;State;Balance\n"
    "CARD_PAYMENT;Current;2026-12-01 10:00:00;2026-12-01 11:00:00;Bar Roma;-1,5;0,00;EUR;COMPLETED;98,5\n"
    "CARD_PAYMENT;Current;2026-12-02 10:00:00;2026-12-02 11:00:00;Spesa Conad;-45,30;0,00;EUR;COMPLETED;53,2\n"
    "CARD_PAYMENT;Current;2026-12-03 10:00:00;2026-12-03 11:00:00;Stipendio;1250;0,00;EUR;COMPLETED;1303,2\n"
)
REVOLUT_ROTTO = (
    "Type,Product,Started Date,Completed Date,Description,Amount,Fee,Currency,State,Balance\n"
    "CARD_PAYMENT,Current,2026-12-01 10:00:00,2026-12-01 11:00:00,Bar,-1.50,0.00,EUR,COMPLETED,98.50\n"
    "CARD_PAYMENT,Current,2026-12-02 10:00:00,2026-12-02 11:00:00,Spesa,-45.30,0.00,EUR,COMPLETED,10.00\n"
)


# ------------------------------------------------------------------ Revolut risalvato da Excel

def test_revolut_risalvato_da_excel_si_legge_con_la_virgola(tmp_path):
    f = tmp_path / "revolut.csv"
    f.write_text(REVOLUT_EXCEL, encoding="utf-8")
    l = estratti.leggi(f)
    assert [r.importo for r in l.righe] == [-150, -4530, 125000]
    assert l.controllo.startswith("Saldi riga per riga verificati")
    assert not l.da_controllare
    assert any("virgola" in a for a in l.avvisi)


def test_revolut_con_saldi_che_non_tornano_nessuna_riga_spuntata(tmp_path):
    f = tmp_path / "revolut.csv"
    f.write_text(REVOLUT_EXCEL.replace(";1303,2\n", ";999\n"), encoding="utf-8")
    l = estratti.leggi(f)
    assert l.da_controllare
    conto = b.salva_conto({"nome": "Revolut", "tipo": "corrente"})
    proposte = ie.prepara(l, conto)
    assert proposte and not any(p.includi for p in proposte)
    assert all("saldi" in p.spiegazione for p in proposte)


def test_revolut_excel_con_un_saldo_mancante_non_spuntato(tmp_path):
    f = tmp_path / "revolut.csv"
    f.write_text(REVOLUT_EXCEL.replace(";53,2\n", ";\n"), encoding="utf-8")
    l = estratti.leggi(f)
    assert l.da_controllare
    assert not any("saldi tornano" in a for a in l.avvisi)


def test_revolut_importi_misti_da_controllare(tmp_path):
    f = tmp_path / "revolut.csv"
    f.write_text(REVOLUT_EXCEL.replace(";-45,30;", ";-45.30;"), encoding="utf-8")
    assert estratti.leggi(f).da_controllare


def test_revolut_normale_invariato(tmp_path):
    f = tmp_path / "revolut.csv"
    f.write_text(REVOLUT_ROTTO.replace(",10.00\n", ",53.20\n"), encoding="utf-8")
    l = estratti.leggi(f)
    assert [r.importo for r in l.righe] == [-150, -4530] and not l.da_controllare
    assert not any("virgola" in a for a in l.avvisi)


def test_colonna_trade_republic_con_virgola():
    assert estratti._decimale_colonna(["-12,5", "1.250,00"]) == (",", False)
    assert estratti._decimale_colonna(["-12.50", "1,250.00", "3"]) == (".", False)
    assert estratti._decimale_colonna(["-12,50", "-3.20"])[1] is True


# ------------------------------------------------------------------ prezzi minuscoli

@pytest.mark.parametrize("x, attesi", [(150, 2), (0.5, 4), (0.0012, 5), (0.0000643, 7), (0, 2), (1e-12, 10)])
def test_decimali_prezzo(x, attesi):
    assert decimali_prezzo(x) == attesi


def test_prezzo_minuscolo_leggibile():
    from localfinance.widget_comuni import prezzo
    assert prezzo(0.0000643) == "0,0000643"
    assert prezzo(1234.5) == "1.234,50"


def test_tacche_di_prezzi_minuscoli_tutte_diverse(qtbot):
    from localfinance.grafici_widget import GraficoSemplice
    g = GraficoSemplice()
    qtbot.addWidget(g)
    asse = g.getPlotItem().getAxis("left")
    for basso, alto in ((0.00118, 0.00126), (0.0000118, 0.0000125)):
        passo = (alto - basso) / 4
        valori = [basso + i * passo for i in range(5)]
        testi = asse.tickStrings(valori, 1, passo)
        assert len(set(testi)) == len(testi), testi
        assert all(t != "0" for t in testi)


# ------------------------------------------------------------------ valuta dalla fonte e pence

def _risposta_yahoo(valuta, chiusure):
    t0 = 1_700_000_000
    return {"chart": {"result": [{"meta": {"currency": valuta}, "timestamp": [t0 + i * 86400 for i in range(len(chiusure))],
                                  "indicators": {"quote": [{"open": chiusure, "high": chiusure, "low": chiusure,
                                                            "close": chiusure, "volume": [1] * len(chiusure)}]}}]}}


def test_yahoo_pence_divisi_per_100():
    df = yahoo.analizza_ohlc(_risposta_yahoo("GBp", [450.0, 460.0]))
    assert df["chiusura"].tolist() == [4.5, 4.6] and df.attrs["valuta"] == "GBP"
    df = yahoo.analizza_ohlc(_risposta_yahoo("USD", [500.0, 501.0]))
    assert df["chiusura"].tolist() == [500.0, 501.0] and df.attrs["valuta"] == "USD"


def test_valuta_detta_dalla_fonte_vince():
    info = {"fonte": "yahoo", "valuta": "GBP", "valuta_fonte": "USD"}
    assert o.valuta_quotazione("CSPX.L", info, "EUR") == "USD"
    assert o.valuta_quotazione("CSPX.L", {"fonte": "yahoo", "valuta": "GBP"}, "EUR") == "GBP"


def test_pence_da_altre_fonti_riconosciuti(monkeypatch):
    from finanza import dati
    o.salva({"data": date(2025, 1, 2), "ticker": "BP.L", "tipo": "acquisto", "quantita": 100, "prezzo": 4.5,
                "valuta": "GBP"})
    giorni = pd.bdate_range("2025-01-01", periods=5)
    tab = pd.DataFrame({"apertura": 450.0, "massimo": 452.0, "minimo": 448.0, "chiusura": 450.0, "volume": 1.0},
                       index=giorni)
    monkeypatch.setitem(dati.SCARICATORI, "stooq", lambda *a, **k: tab)
    df = dati._scarica("stooq", "BP.L", None, date(2026, 1, 1), None)
    assert df["chiusura"].iloc[-1] == pytest.approx(4.5) and df.attrs["valuta"] == "GBP"


def test_pence_gia_salvati_corretti_nel_portafoglio():
    o.salva({"data": date(2025, 1, 2), "ticker": "BP.L", "tipo": "acquisto", "quantita": 100, "prezzo": 4.5,
                "valuta": "GBP"})
    db.registra_strumento("BP.L", valuta="GBP", fonte="stooq")
    db.salva_prezzi("BP.L", pd.DataFrame({"chiusura": [450.0, 455.0]},
                                         index=pd.DatetimeIndex(["2025-01-03", "2025-01-06"], name="data")), fonte="stooq")
    v = o.valuta()
    r = v.posizioni.set_index("ticker").loc["BP.L"]
    assert r["prezzo"] == pytest.approx(4.55)
    assert v.totali["in_pence"] == ["BP.L"]


def test_un_vero_rialzo_di_25_volte_non_e_toccato():
    o.salva({"data": date(2025, 1, 2), "ticker": "XYZ.L", "tipo": "acquisto", "quantita": 100, "prezzo": 1.0,
                "valuta": "GBP"})
    db.registra_strumento("XYZ.L", valuta="GBP", fonte="stooq")
    db.salva_prezzi("XYZ.L", pd.DataFrame({"chiusura": [25.0, 25.0]},
                                          index=pd.DatetimeIndex(["2025-01-03", "2025-01-06"], name="data")), fonte="stooq")
    r = o.valuta().posizioni.set_index("ticker").loc["XYZ.L"]
    assert r["prezzo"] == 25.0


def test_titolo_americano_pagato_in_euro_resta_in_dollari_ovunque():
    o.salva({"data": date(2025, 1, 2), "ticker": "AAPL", "tipo": "acquisto", "quantita": 1, "prezzo": 120,
                "valuta": "EUR"})
    db.registra_strumento("AAPL", fonte="tiingo")   # registrato in euro dalla prima operazione
    assert (db.strumento("AAPL") or {}).get("valuta") == "EUR"
    assert o.valuta_titolo("AAPL") == "USD"


# ------------------------------------------------------------------ «1.250» nei file di operazioni

def test_quantita_1250_nel_file_chiede():
    csv = b"data;simbolo;quantita;prezzo\n01/02/2025;VWCE.DE;1.250;0,95\n02/02/2025;VWCE.DE;3;1,10\n"
    l = o.leggi_file(csv)
    assert [d["colonna"] for d in l.domande] == ["quantita"]
    assert l.domande[0]["migliaia"] == 1250 and l.domande[0]["decimale"] == 1.25
    l2 = o.leggi_file(csv, {"quantita": "migliaia"})
    assert [r["quantita"] for r in l2.righe] == [1250.0, 3.0] and not l2.domande
    l3 = o.leggi_file(b'data,simbolo,quantita,prezzo\n01/02/2025,AAPL,"1,250",3\n', {"quantita": "migliaia"})
    assert l3.righe[0]["quantita"] == 1250.0


def test_importa_file_dall_interfaccia_chiede(qtbot, tmp_path):
    from localfinance.finestra import FinestraPrincipale
    from tests.test_impostazioni import DialoghiFinti
    f = tmp_path / "op.csv"
    f.write_bytes(b"data;simbolo;quantita;prezzo\n01/02/2025;VWCE.DE;1.250;0,95\n")
    dialoghi = DialoghiFinti()
    dialoghi.risposte["apri_file"] = str(f)
    chieste = []

    def scegli(parent, campo, testo, migliaia, decimale):
        chieste.append((campo, testo))
        return migliaia
    dialoghi.scegli_lettura = scegli
    w = FinestraPrincipale(controllo_connessione=False, dialoghi=dialoghi, copie_automatiche=False)
    qtbot.addWidget(w)
    letti = []
    import localfinance.pagina_portafoglio as pp
    originale = pp.DialogoImportaOperazioni

    class Finto:
        def __init__(self, parent, percorso, lettura):
            letti.append(lettura)
            self.esito = None
    pp.DialogoImportaOperazioni = Finto
    try:
        w.pagina_portafoglio._esegui = lambda d: False
        w.pagina_portafoglio.importa_file()
    finally:
        pp.DialogoImportaOperazioni = originale
    assert chieste == [("file:quantità", "1.250")]
    assert letti[0].righe[0]["quantita"] == 1250.0
    w.close()


# ------------------------------------------------------------------ Pianifica con altre frequenze

def _salva_serie(ticker, s):
    db.registra_strumento(ticker, fonte="csv", valuta="EUR")
    db.salva_prezzi(ticker, pd.DataFrame({"chiusura": s}), fonte="csv")


def test_pianifica_cripto_sette_giorni_su_sette():
    rng = np.random.default_rng(1)
    d = pd.date_range("2022-12-24", periods=4 * 365)
    _salva_serie("BTC-EUR", pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.70 / np.sqrt(365), len(d)))), index=d))
    x = sim.statistiche_storiche(pf.storico("BTC-EUR").rendimenti)
    assert 3.8 <= x["anni"] <= 4.3
    assert 0.63 <= x["volatilita_annua"] <= 0.77


def test_pianifica_dati_settimanali():
    rng = np.random.default_rng(2)
    d = pd.date_range("2017-01-06", periods=8 * 52, freq="W-FRI")
    _salva_serie("SETT", pd.Series(100 * np.exp(np.cumsum(rng.normal(0.08 / 52, 0.16 / np.sqrt(52), len(d)))), index=d))
    st = pf.storico("SETT")
    x = sim.statistiche_storiche(st.rendimenti)
    assert st.gaussiano and 7.8 <= x["anni"] <= 8.1
    assert 0.13 <= x["volatilita_annua"] <= 0.19
    r = pf.simula("SETT", 10000, 200, 10, rendimento_annuo=0.045, n_percorsi=1000)
    assert 38_000 < r["statistiche"]["mediana"] < 60_000


# ------------------------------------------------------------------ saldi ricostruiti, netto, colori

def test_saldo_ricostruito_all_indietro():
    oggi = date.today()
    c = b.salva_conto({"nome": "R", "tipo": "corrente", "saldo_iniziale": 1000, "data_saldo_iniziale": oggi})
    b.salva_movimento({"conto": c, "data": oggi - timedelta(days=10), "importo": -100, "descrizione": "spesa"})
    s = b.serie_saldi()
    assert s.loc[pd.Timestamp(oggi - timedelta(days=11)), "R"] == 1100
    assert s.loc[pd.Timestamp(oggi - timedelta(days=10)), "R"] == 1000
    assert s["R"].iloc[-1] == 1000
    assert "R" in s.attrs["ricostruiti"]


def test_saldo_senza_movimenti_passati_invariato():
    oggi = date.today()
    b.salva_conto({"nome": "S", "tipo": "corrente", "saldo_iniziale": 500, "data_saldo_iniziale": oggi})
    s = b.serie_saldi()
    assert s["S"].iloc[-1] == 500 and not s.attrs["ricostruiti"]


def test_netto_delle_posizioni_aperte(qtbot, tmp_path):
    from localfinance.finestra import FinestraPrincipale
    from localfinance.preferenze import Preferenze
    o.salva({"data": date(2024, 1, 2), "ticker": "AAA.DE", "tipo": "acquisto", "quantita": 10, "prezzo": 100})
    o.salva({"data": date(2024, 6, 2), "ticker": "AAA.DE", "tipo": "vendita", "quantita": 10, "prezzo": 200})
    o.salva({"data": date(2024, 7, 2), "ticker": "BBB.DE", "tipo": "acquisto", "quantita": 10, "prezzo": 50})
    f = FinestraPrincipale(Preferenze(str(tmp_path / "p.ini")), controllo_connessione=False,
                           copie_automatiche=False, controllo_aggiornamenti=False)
    qtbot.addWidget(f)
    pp = f.pagina_portafoglio
    pp.aggiorna()
    n = pp.calcola_netto()
    # posizione aperta in pari (prezzo dell'ultima operazione): il guadagno di 1.000 € già incassato non entra
    assert n["lordo"] == pytest.approx(0, abs=0.01)
    assert "posizioni aperte" in pp.netto_guadagno.text()
    f.close()


def test_conti_dal_dialogo_con_colori_diversi(qtbot):
    from localfinance.pagina_bilancio import DialogoConto
    colori = []
    for nome in ("Uno", "Due", "Tre"):
        d = DialogoConto(None)
        qtbot.addWidget(d)
        d.campo_nome.setText(nome)
        colori.append(d.campo_colore.currentData())
        d.conferma()
    assert len(set(colori)) == 3
    assert list(b.conti()["colore"]) == colori


def test_modifica_conto_senza_colore_lo_conserva():
    c = b.salva_conto({"nome": "Viola", "tipo": "corrente", "colore": "#C084FC"})
    b.salva_conto({"uuid": c, "nome": "Viola 2", "tipo": "corrente"})
    assert b.conti().set_index("uuid").loc[c, "colore"] == "#C084FC"


def test_nono_conto_non_uguale_all_ottavo():
    for i in range(10):
        b.salva_conto({"nome": f"C{i}", "tipo": "corrente"})
    colori = list(b.conti()["colore"])
    assert all(colori[i] != colori[i + 1] for i in range(len(colori) - 1))


def test_migrazione_ricolora_conti_doppi(tmp_path):
    import sqlite3
    from contextlib import closing
    p = tmp_path / "a.db"
    b.salva_conto({"nome": "A", "tipo": "corrente", "colore": "#60A5FA"}, p)
    b.salva_conto({"nome": "B", "tipo": "corrente", "colore": "#60A5FA"}, p)
    with closing(sqlite3.connect(p)) as c:
        db._a_v11(c)
        c.commit()
    colori = list(b.conti(p)["colore"])
    assert colori[0] == "#60A5FA" and colori[1] != "#60A5FA"


# ------------------------------------------------------------------ grafici

def test_grafici_senza_menu_inglese(qtbot):
    from localfinance.grafici_widget import GraficoPrezzi, GraficoSemplice
    g = GraficoSemplice()
    qtbot.addWidget(g)
    assert not g.getPlotItem().getViewBox().menuEnabled()
    gp = GraficoPrezzi()
    qtbot.addWidget(gp)
    assert not gp.prezzi.getViewBox().menuEnabled()


def test_scala_minima_solo_se_chiesta(qtbot):
    from localfinance.grafici_widget import GraficoSemplice
    g = GraficoSemplice()
    qtbot.addWidget(g)
    date_ = pd.date_range("2025-01-01", periods=10)
    chiamate = []
    g.scala_non_esagerata = lambda *a, **k: chiamate.append(a)
    g.linee([{"nome": "EUR/USD", "date": date_, "valori": np.linspace(1.08, 1.10, 10)}])
    assert chiamate == []
    g.linee([{"nome": "Saldo", "date": date_, "valori": np.linspace(1.08, 1.10, 10)}], scala_minima=True)
    assert len(chiamate) == 1


def test_messaggio_vuoto_senza_mirino_e_senza_tracce(qtbot):
    from localfinance.grafici_widget import GraficoSemplice
    g = GraficoSemplice()
    qtbot.addWidget(g)
    g.linee([])
    assert not getattr(g, "_vuoto", False)
    g.linee([{"nome": "T", "date": pd.date_range("2025-01-01", periods=1), "valori": [1.0]}])
    assert g._vuoto and g._voce_mouse(0) is None


@pytest.mark.parametrize("pence, atteso", [(225.0, 2.25), (1125.0, 11.25), (450.0, 4.5)])
def test_pence_anche_dopo_grandi_movimenti_e_nel_grafico(pence, atteso):
    o.salva({"data": date(2025, 1, 2), "ticker": "BP.L", "tipo": "acquisto", "quantita": 100, "prezzo": 4.5,
             "valuta": "GBP"})
    db.registra_strumento("BP.L", valuta="GBP", fonte="stooq")
    db.salva_prezzi("BP.L", pd.DataFrame({"chiusura": [450.0, pence]},
                                         index=pd.DatetimeIndex(["2025-01-03", "2025-01-06"], name="data")), fonte="stooq")
    r = o.valuta().posizioni.set_index("ticker").loc["BP.L"]
    assert r["prezzo"] == pytest.approx(atteso)
    serie = o.serie_valore(fino_a=date(2025, 1, 6))
    assert serie["valore"].max() < 2000


def test_avviso_stop_con_prezzi_minuscoli():
    from finanza.panoramica import _e
    assert _e(0.0000643) == "0,0000643" and _e(1234.5) == "1.234,50"


def test_primo_giorno_conti_suggeriti_piu_estratto_niente_salti():
    """Conti col saldo di oggi + estratto Revolut dei mesi passati: il totale cambia solo con i movimenti."""
    oggi = date.today()
    r = b.salva_conto({"nome": "Revolut", "tipo": "corrente", "saldo_iniziale": 1000, "data_saldo_iniziale": oggi})
    b.salva_conto({"nome": "Poste", "tipo": "corrente", "saldo_iniziale": 5200, "data_saldo_iniziale": oggi})
    b.salva_movimento({"conto": r, "data": oggi - timedelta(days=20), "importo": -210, "descrizione": "spesa"})
    s = b.serie_saldi()
    assert s["Poste"].iloc[0] == 5200 and not s.isna().any().any()
    salti = s["totale"].diff().dropna()
    assert set(salti[salti != 0].round(2)) == {-210.0}
    assert "Poste" in s.attrs["costanti"]


def test_conto_archiviato_non_allunga_la_serie():
    oggi = date.today()
    vecchio = b.salva_conto({"nome": "Vecchio", "tipo": "corrente"})
    b.salva_movimento({"conto": vecchio, "data": oggi - timedelta(days=700), "importo": -5, "descrizione": "x"})
    b.archivia_conto(vecchio)
    b.salva_conto({"nome": "Nuovo", "tipo": "corrente", "saldo_iniziale": 100, "data_saldo_iniziale": oggi})
    assert len(b.serie_saldi()) < 10


def test_movimento_del_1900_rifiutato():
    c = b.salva_conto({"nome": "X", "tipo": "corrente"})
    with pytest.raises(b.ErroreBilancio):
        b.salva_movimento({"conto": c, "data": date(1900, 1, 1), "importo": -5, "descrizione": "x"})


def test_pence_salvati_corretti_una_volta_nell_archivio():
    o.salva({"data": date(2025, 1, 2), "ticker": "BP.L", "tipo": "acquisto", "quantita": 100, "prezzo": 4.5,
             "valuta": "GBP"})
    db.registra_strumento("BP.L", valuta="GBP", fonte="stooq")
    db.salva_prezzi("BP.L", pd.DataFrame({"chiusura": [450.0, 455.0]},
                                         index=pd.DatetimeIndex(["2025-01-03", "2025-01-06"], name="data")), fonte="stooq")
    o.valuta()
    assert db.carica_prezzi("BP.L").iloc[-1] == pytest.approx(4.55)
    assert db.strumento("BP.L")["valuta_fonte"] == "GBP"
    assert o.valuta().totali["in_pence"] == []   # la seconda volta non c'è più niente da correggere

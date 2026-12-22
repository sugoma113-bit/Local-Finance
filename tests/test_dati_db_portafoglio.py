import io
import sqlite3
from datetime import date

import numpy as np
import pandas as pd
import pytest

from finanza import analisi_portafoglio as ap
from finanza import dati, db
from finanza.portafoglio import riepilogo, valuta_portafoglio, valuta_posizione


@pytest.fixture()
def percorso(tmp_path):
    return tmp_path / "prova.db"


# ----------------------------------------------------------------- demo

def test_serie_demo_deterministiche_e_diverse():
    a = dati.serie_demo("DEMO · Crescita")
    b = dati.serie_demo("DEMO · Crescita")
    c = dati.serie_demo("DEMO · Volatile")
    assert a.equals(b)
    assert not np.allclose(a.to_numpy()[:100], c.to_numpy()[:100])
    assert (a > 0).all() and a.index.is_monotonic_increasing
    a.iloc[0] = -1  # modificare una copia non rovina la serie in memoria
    assert dati.serie_demo("DEMO · Crescita").iloc[0] == 100.0


def test_demo_volatilita_esatta():
    from finanza.simulazione import statistiche_storiche

    for nome, cfg in dati.SERIE_DEMO.items():
        st = statistiche_storiche(dati.rendimenti_log(dati.serie_demo(nome)))
        assert st["volatilita_annua"] == pytest.approx(cfg["vol"], abs=1e-9), nome


def test_rendimenti_prezzi_non_validi():
    with pytest.raises(dati.ErroreDati):
        dati.rendimenti_log(pd.Series([1.0, 0.0, 2.0]))
    with pytest.raises(dati.ErroreDati):
        dati.rendimenti_log(pd.Series([1.0]))


def test_risolvi_nome(percorso):
    db.salva_prezzi("VWCE.DE", pd.Series([1.0, 2.0], index=pd.to_datetime(["2025-01-02", "2025-01-03"])), percorso)
    assert dati.risolvi_nome("vwce.de", percorso) == "VWCE.DE"
    assert dati.risolvi_nome("demo · crescita", percorso) == "DEMO · Crescita"
    assert dati.risolvi_nome("Demo Crescita", percorso) == "DEMO · Crescita"
    assert dati.risolvi_nome("volatile", percorso) == "DEMO · Volatile"
    assert dati.risolvi_nome("boh", percorso) is None and dati.risolvi_nome("", percorso) is None


# ------------------------------------------------------------ cache prezzi

class FonteFinta:
    """Imita una fonte di prezzi: restituisce i giorni lavorativi richiesti e conta le chiamate."""

    def __init__(self, fino_a: date, fattore: float = 1.0):
        self.fino_a = fino_a
        self.fattore = fattore
        self.chiamate = []

    def __call__(self, ticker, inizio, percorso=None):
        self.chiamate.append(inizio)
        start = pd.Timestamp(inizio) if inizio else pd.Timestamp("2024-01-01")
        completo = pd.bdate_range("2024-01-01", pd.Timestamp(self.fino_a))
        # il prezzo di un giorno dipende solo dalla data, come in una fonte vera
        valori = pd.Series((100 + 0.1 * np.arange(len(completo))) * self.fattore, index=completo)
        return valori[valori.index >= start]


def usa(monkeypatch, fonte, nome="yahoo"):
    monkeypatch.setitem(dati.SCARICATORI, nome, fonte)
    monkeypatch.setattr(dati, "PRONTE_PER_PROVA", dati.PRONTE_PER_PROVA | {nome})
    return fonte


def test_cache_scarica_solo_il_mancante(percorso, monkeypatch):
    oggi = date(2025, 3, 12)  # mercoledì
    f1 = usa(monkeypatch, FonteFinta(date(2025, 3, 12)))
    r1 = dati.aggiorna_cache("aapl", oggi=oggi, percorso=percorso, nome="Apple")
    assert r1["stato"] == "aggiornato" and r1["nuovi"] > 100 and r1["fonte"] == "yahoo"
    assert f1.chiamate == [None]  # prima volta: storico completo
    # la giornata di oggi non si salva: il prezzo può essere ancora provvisorio
    assert db.ultimo_giorno("AAPL", percorso) == date(2025, 3, 11)
    info = db.strumento("AAPL", percorso)
    assert info["fonte"] == "yahoo" and info["nome"] == "Apple" and info["valuta"] == "USD" and info["aggiornato"]
    assert db.fonti_prezzi("AAPL", percorso) == {"yahoo": r1["nuovi"]}  # ogni prezzo ha la sua fonte

    # stessa giornata: nessun download
    f2 = usa(monkeypatch, FonteFinta(date(2025, 3, 12)))
    r2 = dati.aggiorna_cache("AAPL", oggi=oggi, percorso=percorso)
    assert r2["stato"] == "già aggiornato" and f2.chiamate == []

    # due giorni dopo: si riscaricano pochi giorni, non tutto lo storico
    f3 = usa(monkeypatch, FonteFinta(date(2025, 3, 14)))
    r3 = dati.aggiorna_cache("AAPL", oggi=date(2025, 3, 14), percorso=percorso)
    assert f3.chiamate == [date(2025, 2, 27)] and r3["stato"] == "aggiornato" and r3["nuovi"] == 2
    s = db.carica_prezzi("AAPL", percorso)
    assert s.index.is_unique and s.index[-1] == pd.Timestamp("2025-03-13")
    assert db.strumento("AAPL", percorso)["nome"] == "Apple"  # l'anagrafica non si perde


def test_cache_weekend_non_scarica(percorso, monkeypatch):
    usa(monkeypatch, FonteFinta(date(2025, 3, 14)))  # venerdì
    dati.aggiorna_cache("X", oggi=date(2025, 3, 15), percorso=percorso)
    f2 = usa(monkeypatch, FonteFinta(date(2025, 3, 14)))
    r = dati.aggiorna_cache("X", oggi=date(2025, 3, 16), percorso=percorso)  # domenica
    assert r["stato"] == "già aggiornato" and f2.chiamate == []
    r = dati.aggiorna_cache("X", oggi=date(2025, 3, 17), percorso=percorso)  # lunedì
    assert r["stato"] == "già aggiornato"  # l'ultimo giorno utile era venerdì


def test_cache_storico_ricalcolato_dalla_fonte(percorso, monkeypatch):
    usa(monkeypatch, FonteFinta(date(2025, 3, 11)))
    dati.aggiorna_cache("DIV", oggi=date(2025, 3, 12), percorso=percorso)
    vecchio = db.carica_prezzi("DIV", percorso)
    # dopo un dividendo la fonte abbassa tutto lo storico dell'1%
    f = usa(monkeypatch, FonteFinta(date(2025, 3, 20), fattore=0.99))
    r = dati.aggiorna_cache("DIV", oggi=date(2025, 3, 21), percorso=percorso)
    assert r["stato"] == "storico ricalcolato" and f.chiamate == [date(2025, 2, 27), None]
    nuovo = db.carica_prezzi("DIV", percorso)
    assert nuovo.iloc[0] == pytest.approx(vecchio.iloc[0] * 0.99) and nuovo.index[-1] == pd.Timestamp("2025-03-20")


def test_cache_aggiornamento_completo_e_cambio_fonte(percorso, monkeypatch):
    usa(monkeypatch, FonteFinta(date(2025, 3, 11)))
    dati.aggiorna_cache("Z", oggi=date(2025, 3, 12), percorso=percorso)
    n1 = len(db.carica_prezzi("Z", percorso))
    f2 = usa(monkeypatch, FonteFinta(date(2025, 3, 11)))
    dati.aggiorna_cache("Z", oggi=date(2025, 3, 12), completo=True, percorso=percorso)
    assert f2.chiamate == [None] and len(db.carica_prezzi("Z", percorso)) == n1
    # passando a un'altra fonte lo storico viene sostituito per intero
    t = usa(monkeypatch, FonteFinta(date(2025, 3, 11), fattore=2.0), "tiingo")
    r = dati.aggiorna_cache("Z", fonte="tiingo", oggi=date(2025, 3, 12), percorso=percorso)
    assert t.chiamate == [None] and r["fonte"] == "tiingo"
    assert db.carica_prezzi("Z", percorso).iloc[0] == pytest.approx(200.0)
    assert db.strumento("Z", percorso)["fonte"] == "tiingo"


def test_cache_nuovo_strumento_tiingo_in_dollari(percorso, monkeypatch):
    usa(monkeypatch, FonteFinta(date(2025, 3, 11)), "tiingo")
    dati.aggiorna_cache("MSFT", fonte="tiingo", oggi=date(2025, 3, 12), percorso=percorso)
    assert db.strumento("MSFT", percorso)["valuta"] == "USD"
    assert dati.valuta_di("MSFT", percorso) == "USD" and dati.valuta_di("DEMO · Crescita") == "EUR"
    dati.aggiorna_cache("MSFT", oggi=date(2025, 3, 12), percorso=percorso, nome="Microsoft", valuta="usd")
    assert dati.etichetta("MSFT", percorso) == "MSFT · Microsoft"


def test_cache_errore_della_fonte_non_cancella_i_dati(percorso, monkeypatch):
    usa(monkeypatch, FonteFinta(date(2025, 3, 11)))
    dati.aggiorna_cache("Q", oggi=date(2025, 3, 12), percorso=percorso)
    n = len(db.carica_prezzi("Q", percorso))

    def rotta(t, i, percorso=None):
        raise dati.ErroreDati("rete assente")

    usa(monkeypatch, rotta)
    with pytest.raises(dati.ErroreDati):
        dati.aggiorna_cache("Q", oggi=date(2025, 3, 12), completo=True, percorso=percorso)
    assert len(db.carica_prezzi("Q", percorso)) == n

    def vuota(t, i, percorso=None):
        return pd.Series(dtype=float)

    usa(monkeypatch, vuota)
    with pytest.raises(dati.ErroreDati, match="Nessun dato"):
        dati.aggiorna_cache("NUOVO", oggi=date(2025, 3, 12), percorso=percorso)
    r = dati.aggiorna_cache("Q", oggi=date(2025, 3, 20), percorso=percorso)
    assert r["stato"] == "nessun nuovo dato" and len(db.carica_prezzi("Q", percorso)) == n


def test_simboli_non_ammessi_e_fonti_sconosciute(percorso):
    for cattivo in ("  ", "demo · crescita", "Il mio portafoglio"):
        with pytest.raises(dati.ErroreDati):
            dati.aggiorna_cache(cattivo, percorso=percorso)
    with pytest.raises(dati.ErroreDati, match="sconosciuta"):
        dati.aggiorna_cache("AAA", fonte="boh", percorso=percorso)


def test_tiingo_senza_chiave_e_con_server(percorso, server_dati):
    with pytest.raises(dati.ErroreDati, match="Manca la chiave Tiingo"):
        dati.aggiorna_cache("AAPL", fonte="tiingo", percorso=percorso)
    from localfinance.servizi import chiavi as cassaforte
    cassaforte.salva("tiingo", "segreta")
    server_dati.rotte = {"/tiingo-api/tiingo/daily/aapl/prices": (200, "application/json", [
        {"date": "2025-03-10T00:00:00.000Z", "adjClose": 198.5},
        {"date": "2025-03-11T00:00:00.000Z", "adjClose": 200.5}])}
    r = dati.aggiorna_cache("AAPL", fonte="tiingo", oggi=date(2025, 3, 12), percorso=percorso)
    assert r["nuovi"] == 2 and db.ultimo_prezzo("AAPL", percorso) == 200.5
    assert server_dati.richieste[-1]["intestazioni"]["authorization"] == "Token segreta"


def test_aggiorna_tutti(percorso, monkeypatch):
    usa(monkeypatch, FonteFinta(date(2025, 3, 11)))
    dati.aggiorna_cache("AAA", oggi=date(2025, 3, 12), percorso=percorso)
    dati.aggiorna_cache("BBB", oggi=date(2025, 3, 12), percorso=percorso)
    dati.importa_csv_prezzi("MIO", io.StringIO("Data;Chiusura\n02/01/2025;10,5\n03/01/2025;10,7\n"), percorso=percorso)

    def a_meta(t, i, percorso=None):
        if t == "BBB":
            raise dati.ErroreDati("simbolo rimosso dalla fonte")
        return FonteFinta(date(2025, 3, 18))(t, i)

    usa(monkeypatch, a_meta)
    esiti = {e["ticker"]: e for e in dati.aggiorna_tutti(oggi=date(2025, 3, 19), percorso=percorso)}
    assert esiti["AAA"]["stato"] == "aggiornato" and esiti["BBB"]["stato"] == "errore"
    assert "MIO" not in esiti  # gli strumenti importati da file non si aggiornano da soli


def test_stato_dati(percorso):
    assert dati.stato_dati("DEMO · Crescita")["demo"]
    assert dati.stato_dati("NIENTE", percorso=percorso)["vecchi"]
    db.salva_prezzi("AAA", pd.Series([1.0, 2.0], index=pd.to_datetime(["2025-03-10", "2025-03-11"])), percorso)
    assert dati.stato_dati("AAA", oggi=date(2025, 3, 12), percorso=percorso)["giorni_di_ritardo"] == 0
    st = dati.stato_dati("AAA", oggi=date(2025, 3, 31), percorso=percorso)
    assert st["giorni_di_ritardo"] == 13 and st["vecchi"]
    assert not dati.stato_dati("AAA", oggi=date(2025, 3, 17), percorso=percorso)["vecchi"]


# ------------------------------------------------------- importa da CSV

def test_importa_csv_prezzi_formati(percorso):
    it = "Data;Chiusura\n02/01/2025;10,50\n03/01/2025;10,70\n06/01/2025;abc\n07/01/2025;0\n01/02/2025;11,00\n"
    r = dati.importa_csv_prezzi("etf mio", io.StringIO(it), nome="ETF", valuta="eur", percorso=percorso)
    assert r["ticker"] == "ETF MIO" and r["nuovi"] == 3 and r["ultimo"] == date(2025, 2, 1)  # giorno/mese/anno
    assert db.strumento("ETF MIO", percorso)["fonte"] == "csv"
    en = "Date,Open,High,Low,Close,Adj Close,Volume\n2025-01-03,1,1,1,200.5,198.25,10\n2025-01-02,1,1,1,\"1,200.50\",197.0,10\n"
    s = dati.leggi_csv_prezzi(io.StringIO(en))
    assert s.tolist() == [197.0, 198.25]  # ordinata per data; preferita la chiusura rettificata
    with pytest.raises(dati.ErroreDati, match="aggiornarlo importa"):
        dati.aggiorna_cache("ETF MIO", percorso=percorso)
    with pytest.raises(dati.ErroreDati, match="Non trovo le colonne"):
        dati.leggi_csv_prezzi(io.StringIO("a;b\n1;2\n"))
    with pytest.raises(dati.ErroreDati, match="abbastanza righe"):
        dati.leggi_csv_prezzi(io.StringIO("Data;Prezzo\n02/01/2025;10\n"))
    with pytest.raises(dati.ErroreDati):
        dati.importa_csv_prezzi("", io.StringIO(it), percorso=percorso)


# --------------------------------------------------------------- database

def test_migrazione_da_versione_1(tmp_path):
    p = tmp_path / "vecchio.db"
    c = sqlite3.connect(p)
    c.executescript("""
        CREATE TABLE posizioni (id INTEGER PRIMARY KEY AUTOINCREMENT, ticker TEXT NOT NULL, nome TEXT,
            tipo TEXT NOT NULL DEFAULT 'Azione', quantita REAL, prezzo_carico REAL, prezzo_attuale REAL,
            stop_pct REAL, massimo REAL);
        CREATE TABLE prezzi (ticker TEXT NOT NULL, data TEXT NOT NULL, chiusura REAL NOT NULL, PRIMARY KEY (ticker, data));
        CREATE TABLE impostazioni (chiave TEXT PRIMARY KEY, valore TEXT);
        INSERT INTO posizioni (ticker, nome, tipo, quantita, prezzo_carico, prezzo_attuale, stop_pct)
            VALUES ('ENI.MI', 'Eni', 'Azione', 10, 13.5, 14.2, 15);
        INSERT INTO prezzi VALUES ('ENI.MI', '2025-01-02', 13.9), ('ENI.MI', '2025-01-03', 14.2);
        INSERT INTO impostazioni VALUES ('stop_predefinito', '12');
    """)
    c.commit()
    c.close()
    pos = db.carica_posizioni(p)
    assert pos["ticker"].tolist() == ["ENI.MI"] and pos["valuta"].tolist() == ["EUR"] and pos["quantita"].iloc[0] == 10
    assert db.strumento("ENI.MI", p)["fonte"] == "yahoo"  # la v1 scaricava solo da Yahoo
    assert db.leggi_numero("stop_predefinito", 15, p) == 12
    assert len(db.carica_prezzi("ENI.MI", p)) == 2
    db.salva_documento("prova", {"a": 1}, p)  # le tabelle nuove esistono
    assert db.carica_documento("prova", p)[0] == {"a": 1}
    assert db.versione_archivio(p) == db.VERSIONE_SCHEMA


def test_database_ricreato_se_cancellato(tmp_path):
    p = tmp_path / "x.db"
    db.scrivi_impostazione("a", "1", p)
    p.unlink()
    assert db.leggi_impostazione("a", "assente", p) == "assente"  # nessun errore: il file viene ricreato


def test_posizioni_salva_e_carica(percorso):
    df = pd.DataFrame(
        [
            {"ticker": " aapl ", "nome": "Apple", "tipo": "Azione", "valuta": "usd", "quantita": 3,
             "prezzo_carico": 100, "prezzo_attuale": 120, "stop_pct": None, "massimo": None},
            {"ticker": "", "nome": "vuota"},
            {"ticker": "VWCE", "nome": "ETF", "tipo": "boh", "valuta": "euro!", "quantita": 10,
             "prezzo_carico": 90, "prezzo_attuale": float("nan"), "stop_pct": 20, "massimo": 95},
            {"ticker": "ZZZ", "stop_pct": 150},
        ]
    )
    n = db.salva_posizioni(df, percorso, stop_predefinito=15)
    assert n == 3
    out = db.carica_posizioni(percorso)
    assert list(out.columns) == db.COLONNE_POSIZIONI
    assert list(out["ticker"]) == ["AAPL", "VWCE", "ZZZ"]
    assert list(out["tipo"]) == ["Azione", "Azione", "Azione"]  # tipo non valido -> Azione
    assert list(out["valuta"]) == ["USD", "EUR", "EUR"]  # valuta non valida -> EUR
    assert out["stop_pct"].tolist() == [15.0, 20.0, 15.0]  # stop assente o assurdo -> predefinito
    assert np.isnan(out["prezzo_attuale"].iloc[1])
    db.salva_posizioni(df.iloc[:0], percorso)
    assert len(db.carica_posizioni(percorso)) == 0


def test_posizioni_db_vuoto(percorso):
    out = db.carica_posizioni(percorso)
    assert list(out.columns) == db.COLONNE_POSIZIONI and len(out) == 0


def test_impostazioni_documenti_e_macro(percorso):
    assert db.leggi_impostazione("x", "d", percorso) == "d"
    db.scrivi_impostazione("x", 12.5, percorso)
    assert db.leggi_impostazione("x", None, percorso) == "12.5" and db.leggi_numero("x", 0, percorso) == 12.5
    db.scrivi_impostazione("x", "  ", percorso)  # valore vuoto = cancella
    assert db.leggi_impostazione("x", "d", percorso) == "d" and db.leggi_numero("x", 7, percorso) == 7
    db.salva_documento("fondamentali:AAA", {"x": [1, 2]}, percorso)
    assert db.chiavi_documenti("fondamentali:", percorso) == ["fondamentali:AAA"]
    db.elimina_documento("fondamentali:AAA", percorso)
    assert db.carica_documento("fondamentali:AAA", percorso) == (None, None)
    s = pd.Series([1.0, 2.0], index=pd.to_datetime(["2025-01-31", "2025-02-28"]))
    db.salva_serie_macro("BCE_HICP", s, percorso)
    db.salva_serie_macro("BCE_HICP", s.iloc[1:], percorso)  # sostituisce
    assert db.carica_serie_macro("BCE_HICP", percorso).tolist() == [2.0] and db.codici_macro(percorso) == ["BCE_HICP"]
    assert len(db.carica_serie_macro("NIENTE", percorso)) == 0


def test_strumenti_elimina_e_svuota(percorso):
    db.salva_prezzi("AAA", pd.Series([1.0], index=pd.to_datetime(["2025-01-02"])), percorso)
    db.registra_strumento("AAA", nome="Uno", valuta="usd", fonte="tiingo", tipo="ETF", percorso=percorso)
    db.registra_strumento("AAA", nome=None, valuta=None, percorso=percorso)  # None = non toccare
    tabella = db.carica_strumenti(percorso)
    assert tabella.iloc[0].to_dict() | {} == tabella.iloc[0].to_dict()
    assert tabella["nome"].iloc[0] == "Uno" and tabella["valuta"].iloc[0] == "USD" and tabella["giorni"].iloc[0] == 1
    db.salva_documento("fondamentali:AAA", {}, percorso)
    db.elimina_prezzi("aaa", percorso)
    assert db.elenco_ticker(percorso) == [] and db.strumento("AAA", percorso) is None
    assert db.carica_documento("fondamentali:AAA", percorso) == (None, None)
    with pytest.raises(ValueError):
        db.registra_strumento("  ", percorso=percorso)
    db.salva_posizioni(pd.DataFrame([{"ticker": "A"}]), percorso)
    db.scrivi_impostazione("k", "v", percorso)
    db.svuota(percorso=percorso)
    assert len(db.carica_posizioni(percorso)) == 0 and db.leggi_impostazione("k", None, percorso) == "v"


# ------------------------------------------------------------------ stop-loss

def riga(**kw):
    base = {"ticker": "T", "nome": "", "tipo": "Azione", "valuta": "EUR", "quantita": 10,
            "prezzo_carico": 100.0, "prezzo_attuale": 100.0, "stop_pct": 15.0, "massimo": None}
    base.update(kw)
    return base


def test_stop_livello_e_stati():
    ok = valuta_posizione(riga(prezzo_attuale=110))
    assert ok["livello_stop"] == pytest.approx(85.0) and ok["codice"] == "ok"
    assert ok["variazione"] == pytest.approx(0.10)
    assert ok["controvalore"] == pytest.approx(1100) and ok["utile_perdita"] == pytest.approx(100)
    assert ok["controvalore_eur"] == pytest.approx(1100)

    assert valuta_posizione(riga(prezzo_attuale=88))["codice"] == "vicino"
    assert valuta_posizione(riga(prezzo_attuale=85))["codice"] == "stop"  # esattamente sullo stop
    assert valuta_posizione(riga(prezzo_attuale=70))["codice"] == "stop"


def test_stop_dal_massimo_raggiunto():
    r = valuta_posizione(riga(prezzo_attuale=125, massimo=160, modo_stop="massimo"))
    assert r["livello_stop"] == pytest.approx(136.0) and r["codice"] == "stop"
    assert valuta_posizione(riga(prezzo_attuale=125, massimo=90, modo_stop="massimo"))["livello_stop"] == \
        pytest.approx(85.0)
    # predefinito: fisso sotto il prezzo di carico, come un normale ordine di stop
    assert valuta_posizione(riga(prezzo_attuale=125, massimo=160))["livello_stop"] == pytest.approx(85.0)


def test_pac_solo_avviso():
    assert valuta_posizione(riga(tipo="PAC", prezzo_attuale=70))["codice"] == "avviso"
    assert valuta_posizione(riga(tipo="PAC", prezzo_attuale=70))["stato"].startswith("Avviso")
    assert valuta_posizione(riga(tipo="PAC", prezzo_attuale=120))["codice"] == "ok"


def test_dati_mancanti_e_stop_non_valido():
    assert valuta_posizione(riga(prezzo_attuale=float("nan")))["codice"] == "mancante"
    assert valuta_posizione(riga(prezzo_carico=None))["codice"] == "mancante"
    assert valuta_posizione(riga(stop_pct=float("nan")))["livello_stop"] == pytest.approx(85.0)
    assert valuta_posizione(riga(stop_pct=250))["livello_stop"] == pytest.approx(85.0)
    senza_quantita = valuta_posizione(riga(quantita=None, prezzo_attuale=110))
    assert senza_quantita["codice"] == "ok" and senza_quantita["controvalore"] is None


def test_valute_e_totali_in_euro():
    df = pd.DataFrame([riga(ticker="A", prezzo_attuale=80), riga(ticker="B", prezzo_attuale=88),
                       riga(ticker="C", tipo="PAC", prezzo_attuale=70),
                       riga(ticker="D", prezzo_attuale=float("nan")),
                       riga(ticker="E", valuta="USD", prezzo_attuale=130)])
    senza = riepilogo(valuta_portafoglio(df))
    assert (senza["posizioni"], senza["stop"], senza["vicino"], senza["avvisi"], senza["mancanti"]) == (5, 1, 1, 1, 1)
    assert senza["controvalore"] == pytest.approx(10 * (80 + 88 + 70))  # la posizione in dollari resta fuori
    assert senza["valute_senza_cambio"] == ["USD"]
    con = riepilogo(valuta_portafoglio(df, {"USD": 1.25}))
    assert con["controvalore"] == pytest.approx(10 * (80 + 88 + 70) + 1300 / 1.25) and con["valute_senza_cambio"] == []
    assert con["utile_perdita"] == pytest.approx(10 * (-20 - 12 - 30) + 300 / 1.25)
    vuoto = riepilogo(valuta_portafoglio(pd.DataFrame()))
    assert vuoto["posizioni"] == 0 and vuoto["valute_senza_cambio"] == []


# -------------------------------------------------------- analisi portafoglio

def _prepara_portafoglio(percorso):
    a = dati.serie_demo("DEMO · Crescita")
    b = dati.serie_demo("DEMO · Prudente")
    db.salva_prezzi("AAA", a, percorso)
    db.salva_prezzi("BBB", b, percorso)
    db.salva_prezzi("USA", a * 1.0, percorso)
    db.registra_strumento("USA", valuta="USD", percorso=percorso)
    db.salva_posizioni(pd.DataFrame([
        riga(ticker="AAA", quantita=10, prezzo_attuale=100),                # 1000 EUR
        riga(ticker="BBB", quantita=20, prezzo_attuale=100),                # 2000 EUR
        riga(ticker="BBB", tipo="PAC", quantita=10, prezzo_attuale=100),    # 1000 EUR, stesso simbolo
        riga(ticker="USA", valuta="USD", quantita=10, prezzo_attuale=125),  # 1250 USD
        riga(ticker="NUOVA", quantita=5, prezzo_attuale=200),               # 1000 EUR, senza storico
        riga(ticker="SENZAPREZZO", quantita=5, prezzo_attuale=None),
    ]), percorso)


def test_analisi_portafoglio_pesi_e_concentrazione(percorso):
    _prepara_portafoglio(percorso)
    db.salva_serie_macro("FX_USD", pd.Series([1.25], index=pd.to_datetime(["2013-01-01"])), percorso)
    an = ap.analizza(percorso)
    pesi = an["pesi"].set_index("ticker")["peso"]
    assert an["totale"] == pytest.approx(6000)  # 1000 + 3000 + 1250/1,25 + 1000
    assert pesi["BBB"] == pytest.approx(0.5) and pesi["USA"] == pytest.approx(1 / 6)
    c = an["concentrazione"]
    assert c["simbolo_massimo"] == "BBB" and c["peso_massimo"] == pytest.approx(0.5)
    assert c["posizioni_equivalenti"] == pytest.approx(1 / (0.25 + 3 / 36))
    assert an["per_valuta"]["USD"] == pytest.approx(1 / 6) and an["per_tipo"]["PAC"] == pytest.approx(1 / 6)
    assert an["senza_storico"] == ["NUOVA"] and an["valute_senza_cambio"] == []
    testo = " ".join(an["osservazioni"])
    assert "BBB pesa il 50%" in testo and "Senza storico dei prezzi: NUOVA" in testo


def test_analisi_portafoglio_rischio(percorso):
    _prepara_portafoglio(percorso)
    db.salva_serie_macro("FX_USD", pd.Series([1.25], index=pd.to_datetime(["2013-01-01"])), percorso)
    r = ap.analizza(percorso)["rischio"]
    assert r["simboli"] == ["BBB", "AAA", "USA"] and r["copertura"] == pytest.approx(5 / 6)
    assert sum(r["pesi"]) == pytest.approx(1.0) and sum(r["contributi"].values()) == pytest.approx(1.0)
    # AAA e USA hanno gli stessi rendimenti (cambio costante): correlazione 1 e segnalazione
    assert r["correlazioni"].loc["AAA", "USA"] == pytest.approx(1.0)
    assert r["coppie_molto_correlate"][0][:2] in (("AAA", "USA"), ("USA", "AAA"))
    # formula della volatilità verificata a mano
    sett = pd.concat({"BBB": db.carica_prezzi("BBB", percorso), "AAA": db.carica_prezzi("AAA", percorso)}, axis=1)
    sett = sett.resample("W-FRI").last().pct_change().dropna()
    cov = sett.cov().to_numpy() * 52
    w = np.array([0.6, 0.4])  # AAA e USA sono la stessa serie: insieme pesano il 40%
    assert r["volatilita"] == pytest.approx(float(np.sqrt(w @ cov @ w)), rel=1e-9)
    assert r["rapporto_diversificazione"] > 1.0
    assert r["serie"].iloc[0] == 100.0 and r["massimo_drawdown"]["profondita"] < 0
    assert r["non_convertiti"] == []
    assert ap.serie_portafoglio(percorso).name == dati.PORTAFOGLIO


def test_analisi_portafoglio_senza_cambio_e_vuoto(percorso):
    vuoto = ap.analizza(percorso)
    assert vuoto["rischio"] is None and "Nessuna posizione" in vuoto["osservazioni"][0]
    with pytest.raises(dati.ErroreDati):
        ap.serie_portafoglio(percorso)
    _prepara_portafoglio(percorso)
    an = ap.analizza(percorso)
    assert an["valute_senza_cambio"] == ["USD"] and an["totale"] == pytest.approx(5000)  # dollari esclusi, mai 1:1
    testo = " ".join(an["osservazioni"])
    assert "Manca il cambio per: USD" in testo and "esclusi" in testo
    assert an["rischio"]["non_convertiti"] == []        # il titolo senza cambio non entra nemmeno nel rischio


def test_conversione_in_euro_cambia_il_rischio(percorso):
    # Stesso titolo in dollari, ma con un cambio che oscilla: in euro la volatilità aumenta.
    a = dati.serie_demo("DEMO · Prudente")
    db.salva_prezzi("USA", a, percorso)
    db.registra_strumento("USA", valuta="USD", percorso=percorso)
    db.salva_posizioni(pd.DataFrame([riga(ticker="USA", valuta="USD", quantita=10, prezzo_attuale=100)]), percorso)
    assert ap.analizza(percorso)["rischio"] is None          # senza cambio il titolo in dollari resta fuori
    db.salva_serie_macro("FX_USD", pd.Series(1.1, index=a.index), percorso)   # cambio fisso
    senza = ap.analizza(percorso)["rischio"]["volatilita"]
    rng = np.random.default_rng(0)
    cambio = pd.Series(1.1 * np.exp(np.cumsum(rng.normal(0, 0.006, len(a)))), index=a.index)
    db.salva_serie_macro("FX_USD", cambio, percorso)
    con = ap.analizza(percorso)["rischio"]["volatilita"]
    assert con > senza * 1.2

"""Tappa 3: simboli e ISIN, nuove fonti (Stooq, Alpha Vantage, EODHD, Yahoo, OpenFIGI), catena con
riserve e limiti, etichetta della fonte su ogni prezzo, verifica incrociata, aggiornamento completo,
prova delle chiavi, lettura dei file degli emittenti. Nessun test usa internet vero."""

import io
import sqlite3
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from finanza import aggiornamento, dati, db, file_prezzi
from finanza.fonti import alphavantage, eodhd, openfigi, simboli, stooq, yahoo
from finanza.fonti.http import ErroreFonte
from localfinance.servizi import chiavi as cassaforte

OGGI = date(2025, 3, 12)  # mercoledì


# ------------------------------------------------------------------- simboli

def test_simboli_e_borse():
    assert simboli.separa("vwce.de")[0] == "VWCE" and simboli.borsa("VWCE.DE").nome.startswith("Xetra")
    assert simboli.mercato("AAPL") == "US" and simboli.mercato("ENI.MI") == "EU"
    assert simboli.borsa("BRK.B").mercato == "US"  # classe di azioni, non una borsa
    assert simboli.borsa("XYZ.QQQ") is None and simboli.mercato("XYZ.QQQ") is None
    assert simboli.per_fonte("VWCE.DE", "stooq") == "vwce.de"
    assert simboli.per_fonte("VWCE.DE", "eodhd") == "VWCE.XETRA"
    assert simboli.per_fonte("VWCE.DE", "alpha_vantage") == "VWCE.DEX"
    assert simboli.per_fonte("VWCE.DE", "tiingo") is None
    assert simboli.per_fonte("ENI.MI", "stooq") is None and simboli.per_fonte("ENI.MI", "eodhd") == "ENI.MI"
    assert simboli.per_fonte("BRK.B", "stooq") == "brk-b.us" and simboli.per_fonte("BRK.B", "yahoo") == "BRK-B"
    assert simboli.per_fonte("SWDA.L", "stooq") == "swda.uk"


def test_isin():
    assert simboli.isin_valido("IE00BK5BQT80") and simboli.isin_valido("us0378331005")
    assert not simboli.isin_valido("US0378331006") and not simboli.isin_valido("VWCE.DE")
    assert simboli.da_openfigi("VWCE", "GY") == "VWCE.DE" and simboli.da_openfigi("AAPL", "UW") == "AAPL"
    assert simboli.da_openfigi("X", "ZZ") is None


# --------------------------------------------------------------- connettori

def test_stooq(server_dati):
    csv = "Date,Open,High,Low,Close,Volume\n2025-03-10,1,1,1,120.5,10\n2025-03-11,1,1,1,121.25,10\n"
    server_dati.rotte = {"/stooq/q/d/l/": (200, "text/csv", csv)}
    s = stooq.scarica_prezzi("vwce.de", "k123", date(2025, 3, 1))
    assert s.tolist() == [120.5, 121.25]
    p = server_dati.richieste[-1]["parametri"]
    assert p["s"] == "vwce.de" and p["apikey"] == "k123" and p["d1"] == "20250301" and p["i"] == "d"
    with pytest.raises(ErroreFonte, match="Manca la chiave Stooq"):
        stooq.scarica_prezzi("vwce.de", "")
    server_dati.rotte = {"/stooq/q/d/l/": (200, "text/html", "Get your apikey:\n1. Open https://stooq.com")}
    with pytest.raises(ErroreFonte, match="chiede la chiave") as e:
        stooq.scarica_prezzi("vwce.de", "sbagliata")
    assert e.value.codice == 401
    server_dati.rotte = {"/stooq/q/d/l/": (200, "text/csv", "No data")}
    with pytest.raises(ErroreFonte) as e:
        stooq.scarica_prezzi("zzz.de", "k")
    assert e.value.codice == 404


def test_alpha_vantage(server_dati):
    corpo = {"Time Series (Daily)": {"2025-03-11": {"4. close": "101.5"}, "2025-03-10": {"4. close": "100.0"},
                                     "2025-02-01": {"4. close": "90.0"}}}
    server_dati.rotte = {"/av/query": (200, "application/json", corpo)}
    s = alphavantage.scarica_prezzi("IBM", "k", date(2025, 3, 1))
    assert s.tolist() == [100.0, 101.5]
    assert server_dati.richieste[-1]["parametri"]["outputsize"] == "compact"
    server_dati.rotte = {"/av/query": (200, "application/json", {"Note": "Thank you for using Alpha Vantage!"})}
    with pytest.raises(ErroreFonte) as e:
        alphavantage.scarica_prezzi("IBM", "k")
    assert e.value.codice == 429
    server_dati.rotte = {"/av/query": (200, "application/json", {"Error Message": "Invalid API call."})}
    with pytest.raises(ErroreFonte, match="non conosce"):
        alphavantage.scarica_prezzi("ZZZ", "k")


def test_eodhd_e_yahoo(server_dati):
    server_dati.rotte = {
        "/eodhd/eod/VWCE.XETRA": (200, "application/json", [
            {"date": "2025-03-10", "close": 120.0, "adjusted_close": 119.5},
            {"date": "2025-03-11", "close": 121.0, "adjusted_close": 120.5}]),
        "/yahoo/v8/finance/chart/VWCE.DE": (200, "application/json", {"chart": {"result": [{
            "timestamp": [1741590000, 1741676400],
            "indicators": {"quote": [{"close": [120.0, None]}], "adjclose": [{"adjclose": [119.0, 120.0]}]}}]}}),
    }
    assert eodhd.scarica_prezzi("VWCE.XETRA", "k", date(2025, 3, 1)).tolist() == [119.5, 120.5]
    assert server_dati.richieste[-1]["parametri"]["from"] == "2025-03-01"
    y = yahoo.scarica_prezzi("VWCE.DE", date(2025, 3, 1))
    assert y.tolist() == [119.0, 120.0] and y.index[0] == pd.Timestamp("2025-03-10")
    server_dati.rotte = {"/yahoo/v8/finance/chart/ZZZ": (200, "application/json",
                                                         {"chart": {"result": None, "error": {"description": "No data found"}}})}
    with pytest.raises(ErroreFonte, match="No data"):
        yahoo.scarica_prezzi("ZZZ")


def test_openfigi_e_cerca(server_dati):
    risposta = [{"data": [
        {"ticker": "VWCE", "exchCode": "GY", "name": "VANGUARD FTSE ALL-WORLD", "securityType2": "Mutual Fund"},
        {"ticker": "VWCE", "exchCode": "IM", "name": "VANGUARD FTSE ALL-WORLD"},
        {"ticker": "VWCE", "exchCode": "GY", "name": "duplicato"},
        {"ticker": "VWRA", "exchCode": "LN", "name": "VANGUARD FTSE ALL-WORLD"},
        {"ticker": "XXX", "exchCode": "ZZ", "name": "borsa non coperta"}]}]
    server_dati.rotte = {"/figi/mapping": (200, "application/json", risposta)}
    elenco = aggiornamento.cerca(" ie00bk5bqt80 ")
    assert [r["simbolo"] for r in elenco] == ["VWCE.DE", "VWCE.MI", "VWRA.L"]
    assert elenco[0]["valuta"] == "EUR" and elenco[0]["nome"] == "Vanguard Ftse All-World"
    assert server_dati.richieste[-1]["corpo"] == [{"idType": "ID_ISIN", "idValue": "IE00BK5BQT80"}]
    server_dati.rotte = {"/figi/mapping": (200, "application/json", [{"warning": "No identifier found."}])}
    with pytest.raises(ErroreFonte, match="non conosce"):
        openfigi.cerca_isin("IE00BK5BQT80")
    with pytest.raises(ErroreFonte, match="cifra di controllo"):
        aggiornamento.cerca("IE00BK5BQT81")
    with pytest.raises(ErroreFonte, match="Borsa non riconosciuta"):
        aggiornamento.cerca("ABC.ZZZ")
    assert aggiornamento.cerca("vwce.de")[0]["borsa"].startswith("Xetra")


# ------------------------------------------------------- catena e riserve

class FonteFinta:
    def __init__(self, fino_a=date(2025, 3, 11), fattore=1.0, errore=None):
        self.fino_a, self.fattore, self.errore, self.chiamate = fino_a, fattore, errore, []

    def __call__(self, ticker, inizio, percorso=None):
        self.chiamate.append((ticker, inizio))
        if self.errore:
            raise dati.ErroreDati(self.errore)
        giorni = pd.bdate_range("2024-06-03", pd.Timestamp(self.fino_a))
        s = pd.Series((100 + 0.1 * np.arange(len(giorni))) * self.fattore, index=giorni)
        return s[s.index >= pd.Timestamp(inizio)] if inizio else s


def usa(monkeypatch, **fonti):
    for nome, f in fonti.items():
        monkeypatch.setitem(dati.SCARICATORI, nome, f)
    monkeypatch.setattr(dati, "PRONTE_PER_PROVA", set(fonti))
    return fonti


def test_catena_secondo_chiavi_e_borsa():
    assert dati.catena("AAPL") == [] and dati.catena("VWCE.DE") == []
    cassaforte.salva("tiingo", "t")
    cassaforte.salva("stooq", "s")
    cassaforte.salva("eodhd", "e")
    assert dati.catena("AAPL") == ["tiingo", "stooq", "eodhd"]
    assert dati.catena("VWCE.DE") == ["stooq", "eodhd"]
    assert dati.catena("ENI.MI") == ["eodhd"]  # Stooq non copre Milano
    assert dati.catena("VWCE.DE", preferita="eodhd") == ["eodhd", "stooq"]
    dati.attiva_yahoo(True)
    assert dati.catena("ENI.MI") == ["eodhd", "yahoo"]
    assert dati.catena("XYZ.QQQ") == []


def test_nessuna_fonte_disponibile_messaggio_chiaro():
    with pytest.raises(dati.ErroreDati, match="Nessuna fonte disponibile"):
        dati.aggiorna_cache("VWCE.DE", oggi=OGGI)


def test_riserva_quando_la_principale_non_risponde(monkeypatch):
    f = usa(monkeypatch, stooq=FonteFinta(errore="Stooq non è raggiungibile"), eodhd=FonteFinta())
    r = dati.aggiorna_cache("VWCE.DE", oggi=OGGI, nome="Vanguard")
    assert r["fonte"] == "eodhd" and r["riserva"] and r["stato"] == "aggiornato"
    assert r["tentativi"][0] == ("stooq", "Stooq non è raggiungibile") and r["tentativi"][1] == ("eodhd", "ok")
    assert db.strumento("VWCE.DE")["fonte"] == "eodhd" and db.strumento("VWCE.DE")["valuta"] == "EUR"
    assert db.fonti_prezzi("VWCE.DE") == {"eodhd": r["nuovi"]}
    uso = db.uso_fonti_oggi()
    assert uso["stooq"]["richieste"] == 1 and "raggiungibile" in uso["stooq"]["errore"]
    assert uso["eodhd"]["richieste"] == 1 and uso["eodhd"]["errore"] is None
    assert f["stooq"].chiamate and f["eodhd"].chiamate == [("VWCE.DE", None)]


def test_limite_giornaliero_rispettato(monkeypatch):
    f = usa(monkeypatch, stooq=FonteFinta(), eodhd=FonteFinta())
    db.conta_richiesta("stooq", quante=dati.FONTI["stooq"]["limite"])
    r = dati.aggiorna_cache("VWCE.DE", oggi=OGGI)
    assert r["fonte"] == "eodhd" and r["tentativi"][0] == ("stooq", "limite giornaliero raggiunto")
    assert f["stooq"].chiamate == []
    db.conta_richiesta("eodhd", quante=dati.FONTI["eodhd"]["limite"])
    with pytest.raises(dati.ErroreDati, match="Nessuna fonte ha aggiornato"):
        dati.aggiorna_cache("SWDA.L", oggi=OGGI)


def test_fonti_diverse_si_uniscono_solo_se_concordano(monkeypatch):
    usa(monkeypatch, stooq=FonteFinta(fino_a=date(2025, 3, 5)))
    dati.aggiorna_cache("VWCE.DE", oggi=date(2025, 3, 6))
    n = len(db.carica_prezzi("VWCE.DE"))
    # Stooq non risponde, EODHD dice le stesse cose: si aggiungono i giorni mancanti con la sua etichetta
    usa(monkeypatch, stooq=FonteFinta(errore="giù"), eodhd=FonteFinta(fattore=1.001))
    r = dati.aggiorna_cache("VWCE.DE", oggi=OGGI)
    assert r["fonte"] == "eodhd" and r["nuovi"] == 4
    assert db.fonti_prezzi("VWCE.DE") == {"stooq": n, "eodhd": 4}
    assert db.strumento("VWCE.DE")["fonte"] == "stooq"  # la principale resta Stooq
    # una riserva con storico corto e prezzi diversi non viene mescolata
    usa(monkeypatch, stooq=FonteFinta(errore="giù"), eodhd=FonteFinta(fino_a=date(2025, 3, 14), fattore=1.05))
    with pytest.raises(dati.ErroreDati, match="non li mescolo"):
        dati.aggiorna_cache("VWCE.DE", oggi=date(2025, 3, 17))
    assert len(db.carica_prezzi("VWCE.DE")) == n + 4
    # una fonte con storico completo e prezzi diversi sostituisce tutto lo storico
    usa(monkeypatch, stooq=FonteFinta(errore="giù"), yahoo=FonteFinta(fino_a=date(2025, 3, 14), fattore=1.05))
    r = dati.aggiorna_cache("VWCE.DE", oggi=date(2025, 3, 17))
    assert r["stato"] == "storico sostituito" and db.fonti_prezzi("VWCE.DE") == {"yahoo": r["nuovi"]}


def test_verifica_incrociata(monkeypatch):
    usa(monkeypatch, stooq=FonteFinta(), eodhd=FonteFinta(fattore=1.004))
    dati.aggiorna_cache("VWCE.DE", oggi=OGGI)
    v = dati.verifica_incrociata("VWCE.DE", oggi=OGGI)
    assert v["esito"] == "concorde" and v["fonte_a"] == "stooq" and v["fonte_b"] == "eodhd"
    assert v["giorno"] == "2025-03-11" and v["scarto_pct"] == pytest.approx(0.398, abs=0.01)
    assert dati.verifica_incrociata("VWCE.DE", oggi=OGGI + timedelta(days=3)) is None  # meno di una settimana
    usa(monkeypatch, stooq=FonteFinta(), eodhd=FonteFinta(fattore=1.03))
    v = dati.verifica_incrociata("VWCE.DE", oggi=OGGI + timedelta(days=3), forza=True)
    assert v["esito"] == "divergente" and db.ultima_verifica("VWCE.DE")["esito"] == "divergente"
    usa(monkeypatch, stooq=FonteFinta(), eodhd=FonteFinta(errore="EODHD giù"))
    assert dati.verifica_incrociata("VWCE.DE", oggi=OGGI, forza=True)["esito"] == "errore"
    usa(monkeypatch, stooq=FonteFinta())  # nessuna seconda fonte: niente verifica
    assert dati.verifica_incrociata("VWCE.DE", oggi=OGGI, forza=True) is None


def test_aggiorna_tutto_con_macro_avanzamento_e_riepilogo(monkeypatch, server_dati):
    usa(monkeypatch, stooq=FonteFinta(), eodhd=FonteFinta(fattore=1.03))
    dati.aggiorna_cache("VWCE.DE", oggi=date(2025, 3, 4))
    dati.aggiorna_cache("SWDA.L", oggi=date(2025, 3, 4))
    dati.importa_csv_prezzi("MIO", io.StringIO("Data;Chiusura\n02/01/2025;10,5\n03/01/2025;10,7\n"))
    server_dati.rotte = {"/bce/*": (200, "text/csv", "TIME_PERIOD,OBS_VALUE\n2025-03-10,2.5\n2025-03-11,2.75\n")}
    passi = []
    from finanza import mercato
    monkeypatch.setattr(mercato, "serve_aggiornare", lambda oggi=None, percorso=None, **k: False)  # in test_mercato
    esito = aggiornamento.aggiorna_tutto(avanzamento=lambda i, n, t: passi.append((i, n, t)), oggi=OGGI)
    assert [p[2] for p in passi] == ["Prezzi di SWDA.L", "Prezzi di VWCE.DE", "Tassi, inflazione e cambi"]
    assert all(p[1] == 3 for p in passi)
    tickers = {e["ticker"]: e for e in esito["strumenti"]}
    assert set(tickers) == {"SWDA.L", "VWCE.DE"}  # i file importati non si aggiornano da soli
    assert tickers["VWCE.DE"]["verifica"]["esito"] == "divergente"
    assert "2 strumenti su 2 aggiornati" in esito["riepilogo"] and "Attenzione: prezzi diversi" in esito["riepilogo"]
    assert any(e["stato"] == "ok" for e in esito["macro"]) and db.codici_macro()
    assert aggiornamento.ultimo_aggiornamento() == esito["quando"]
    assert db.uso_fonti_oggi()["bce"]["richieste"] >= 1


def test_aggiorna_tutto_annullato(monkeypatch):
    usa(monkeypatch, stooq=FonteFinta())
    for t in ("A1.DE", "A2.DE", "A3.DE"):
        dati.aggiorna_cache(t, oggi=date(2025, 3, 4))
    chiamati = []

    def annullato():
        return len(chiamati) >= 1

    esito = aggiornamento.aggiorna_tutto(avanzamento=lambda i, n, t: chiamati.append(t), annullato=annullato,
                                         oggi=OGGI)
    assert esito["interrotto"] and len(esito["strumenti"]) == 1 and esito["macro"] == []
    assert esito["riepilogo"].startswith("Aggiornamento interrotto")
    assert aggiornamento.ultimo_aggiornamento() is None


def test_stato_e_prova_delle_fonti(server_dati):
    righe = {r["codice"]: r for r in aggiornamento.stato_fonti()}
    assert not righe["tiingo"]["pronta"] and righe["bce"]["pronta"] and righe["yahoo"]["nota"].startswith("spento")
    cassaforte.salva("stooq", "s")
    csv = "Date,Open,High,Low,Close,Volume\n2025-03-10,1,1,1,560.5,10\n"
    server_dati.rotte = {"/stooq/q/d/l/": (200, "text/csv", csv),
                         "/tiingo-api/tiingo/daily/spy": (200, "application/json", {"name": "SPDR S&P 500"})}
    assert "1 prezzi recenti" in aggiornamento.prova_fonte("stooq")
    assert db.richieste_oggi("stooq") == 1
    cassaforte.salva("tiingo", "t")
    assert "SPDR" in aggiornamento.prova_fonte("tiingo")
    assert aggiornamento.stato_fonti()[1]["richieste"] == 1
    db.conta_richiesta("stooq", quante=500)
    with pytest.raises(ErroreFonte, match="richieste di oggi finite"):
        aggiornamento.prova_fonte("stooq")


# -------------------------------------------------------------- file degli emittenti

def test_file_xml_degli_emittenti_con_intestazione():
    xml = """<?xml version="1.0"?>
<ss:Workbook xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">
<ss:Worksheet ss:Name="Storico"><ss:Table>
<ss:Row><ss:Cell><ss:Data ss:Type="String">iShares Core MSCI World</ss:Data></ss:Cell></ss:Row>
<ss:Row><ss:Cell><ss:Data ss:Type="String">Al 11/mar/2025</ss:Data></ss:Cell></ss:Row>
<ss:Row><ss:Cell><ss:Data ss:Type="String">As Of</ss:Data></ss:Cell><ss:Cell><ss:Data ss:Type="String">Currency</ss:Data></ss:Cell><ss:Cell><ss:Data ss:Type="String">NAV per Share</ss:Data></ss:Cell></ss:Row>
<ss:Row><ss:Cell><ss:Data ss:Type="String">Mar 11, 2025</ss:Data></ss:Cell><ss:Cell><ss:Data ss:Type="String">USD</ss:Data></ss:Cell><ss:Cell><ss:Data ss:Type="Number">102.35</ss:Data></ss:Cell></ss:Row>
<ss:Row><ss:Cell><ss:Data ss:Type="String">Mar 10, 2025</ss:Data></ss:Cell><ss:Cell><ss:Data ss:Type="String">USD</ss:Data></ss:Cell><ss:Cell><ss:Data ss:Type="Number">101.10</ss:Data></ss:Cell></ss:Row>
</ss:Table></ss:Worksheet></ss:Workbook>"""
    s = file_prezzi.leggi(io.BytesIO(xml.encode()), "Storico.xls")
    assert s.tolist() == [101.10, 102.35] and s.index[-1] == pd.Timestamp("2025-03-11")


def test_file_excel_e_csv(tmp_path):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.append(["Xtrackers MSCI World"])
    ws.append([])
    ws.append(["Data", "NAV"])
    ws.append([pd.Timestamp("2025-03-10").to_pydatetime(), 95.5])
    ws.append([pd.Timestamp("2025-03-11").to_pydatetime(), 96.25])
    file = tmp_path / "storico.xlsx"
    wb.save(file)
    assert dati.leggi_file_prezzi(str(file), str(file)).tolist() == [95.5, 96.25]
    csv = tmp_path / "x.csv"
    csv.write_text("Note\nData;Valore quota\n10/03/2025;1.234,50\n11/03/2025;1.240,00\n", encoding="utf-8")
    assert dati.leggi_file_prezzi(str(csv)).tolist() == [1234.5, 1240.0]
    vecchio = tmp_path / "vecchio.xls"
    vecchio.write_bytes(b"\xd0\xcf\x11\xe0" + b"\x00" * 100)
    with pytest.raises(dati.ErroreDati, match="salvalo come .xlsx"):
        dati.leggi_file_prezzi(str(vecchio), str(vecchio))
    r = dati.importa_csv_prezzi("ETF XL", str(file), valuta="EUR")
    assert r["nuovi"] == 2 and db.fonti_prezzi("ETF XL") == {"csv": 2}


# ---------------------------------------------------------------- archivio v4

def test_aggiornamento_archivio_alla_v4_etichetta_le_fonti(tmp_path):
    p = tmp_path / "v3.db"
    with db.connessione(p) as c:
        pass
    c = sqlite3.connect(p)
    c.execute("ALTER TABLE prezzi DROP COLUMN fonte")
    c.execute("ALTER TABLE serie_macro DROP COLUMN fonte")
    c.execute("DROP TABLE uso_fonti")
    c.execute("DROP TABLE verifiche")
    c.execute("INSERT INTO strumenti (ticker, fonte) VALUES ('AAPL', 'tiingo')")
    c.execute("INSERT INTO prezzi (ticker, data, chiusura) VALUES ('AAPL', '2025-03-10', 200)")
    c.execute("INSERT INTO serie_macro (codice, data, valore) VALUES ('FRED_UST10', '2025-03-10', 4.2)")
    c.execute("PRAGMA user_version = 3")
    c.commit()
    c.close()
    db.dimentica_preparazione()
    assert db.fonti_prezzi("AAPL", p) == {"tiingo": 1}
    with db.connessione(p) as c:
        assert c.execute("SELECT fonte FROM serie_macro").fetchone()[0] == "fred"
    assert list(tmp_path.glob(f"v3-prima-della-v{db.VERSIONE_SCHEMA}-*.db"))

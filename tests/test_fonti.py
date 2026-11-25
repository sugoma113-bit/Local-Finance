"""Connettori alle fonti esterne, provati contro un server locale che ne imita le risposte."""

from datetime import date

import pandas as pd
import pytest

from finanza import db, macro
from finanza.fonti import bce, fred, sec, tiingo
from finanza.fonti import http as rete
from finanza.fonti.http import ErroreFonte

CSV_BCE = (
    "KEY,FREQ,CURRENCY,CURRENCY_DENOM,EXR_TYPE,EXR_SUFFIX,TIME_PERIOD,OBS_VALUE,OBS_STATUS,TITLE,TITLE_COMPL,UNIT\n"
    'EXR.D.USD.EUR.SP00.A,D,USD,EUR,SP00,A,2025-03-10,1.0845,A,US dollar/Euro,"ECB reference exchange rate, US dollar/Euro, 2:15 pm (C.E.T.)",USD\n'
    'EXR.D.USD.EUR.SP00.A,D,USD,EUR,SP00,A,2025-03-11,1.0920,A,US dollar/Euro,"ECB reference exchange rate, US dollar/Euro, 2:15 pm (C.E.T.)",USD\n'
    'EXR.D.USD.EUR.SP00.A,D,USD,EUR,SP00,A,2025-03-12,,H,US dollar/Euro,"ECB reference exchange rate, US dollar/Euro, 2:15 pm (C.E.T.)",USD\n'
    'EXR.D.USD.EUR.SP00.A,D,USD,EUR,SP00,A,2025-03-13,1.0850,A,US dollar/Euro,"ECB reference exchange rate, US dollar/Euro, 2:15 pm (C.E.T.)",USD\n'
)


def csv_bce(righe):
    return "KEY,TIME_PERIOD,OBS_VALUE\n" + "".join(f"K,{d},{v}\n" for d, v in righe)


# ------------------------------------------------------------------- http

def test_http_errori_e_gzip(server_dati):
    server_dati.rotte = {
        "/ok": (200, "application/json", {"a": 1}),
        "/401": (401, "application/json", {"detail": "Invalid token."}),
        "/404": (404, "text/plain", "niente"),
        "/429": (429, "application/json", {"message": "slow down"}),
        "/500": (500, "text/html", "<html>errore</html>"),
        "/418": (418, "application/json", {"error_message": "teiera"}),
        "/rotto": (200, "application/json", "{non json"),
    }
    b = server_dati.base
    assert rete.scarica_json(b + "/ok", {"x": 1, "vuoto": None}) == {"a": 1}
    assert server_dati.richieste[-1]["parametri"] == {"x": "1"}
    assert "gzip" in server_dati.richieste[-1]["intestazioni"]["accept-encoding"]

    with pytest.raises(ErroreFonte, match="negato l'accesso.*Invalid token") as e:
        rete.scarica(b + "/401", nome_fonte="Tiingo")
    assert e.value.codice == 401
    with pytest.raises(ErroreFonte, match="non ha trovato") as e:
        rete.scarica(b + "/404")
    assert e.value.codice == 404
    with pytest.raises(ErroreFonte, match="troppe richieste"):
        rete.scarica(b + "/429")
    with pytest.raises(ErroreFonte, match="problema temporaneo") as e:
        rete.scarica(b + "/500")
    assert "<html>" not in str(e.value)
    with pytest.raises(ErroreFonte, match="teiera"):
        rete.scarica(b + "/418")
    with pytest.raises(ErroreFonte, match="non valida"):
        rete.scarica_json(b + "/rotto")


def test_http_senza_compressione(server_dati):
    server_dati.comprimi = False
    server_dati.rotte = {"/ok": (200, "text/plain", "ciao")}
    assert rete.scarica_testo(server_dati.base + "/ok") == "ciao"


def test_http_rete_assente():
    with pytest.raises(ErroreFonte, match="non è raggiungibile"):
        rete.scarica("http://127.0.0.1:1/x", timeout=2)


# -------------------------------------------------------------------- BCE

def test_bce_analizza_csv_giornaliero():
    s = bce.analizza_csv(CSV_BCE)
    assert list(s.index.strftime("%Y-%m-%d")) == ["2025-03-10", "2025-03-11", "2025-03-13"]
    assert s.iloc[-1] == 1.0850


def test_bce_periodi_mensili_trimestrali_annuali():
    s = bce.analizza_csv(csv_bce([("2025-01", 2.5), ("2025-02", 2.3), ("2024-Q4", 1.0), ("2023", 5.4), ("boh", 1)]))
    assert pd.Timestamp("2025-01-31") in s.index and pd.Timestamp("2025-02-28") in s.index
    assert pd.Timestamp("2024-12-31") in s.index and pd.Timestamp("2023-12-31") in s.index
    assert len(s) == 4 and s.index.is_monotonic_increasing


def test_bce_formato_inatteso():
    with pytest.raises(ErroreFonte, match="formato inatteso"):
        bce.analizza_csv("a,b\n1,2\n")


def test_bce_scarica_serie_e_parametri(server_dati):
    server_dati.rotte = {"/bce/EXR/D.USD.EUR.SP00.A": (200, "text/csv", CSV_BCE)}
    s = bce.scarica_serie("EXR", "D.USD.EUR.SP00.A", inizio=date(2025, 1, 1), ultimi=5)
    assert len(s) == 3 and s.name == "EXR.D.USD.EUR.SP00.A"
    p = server_dati.richieste[-1]["parametri"]
    assert p == {"format": "csvdata", "startPeriod": "2025-01-01", "lastNObservations": "5"}


def test_bce_data_di_inizio_nel_formato_della_frequenza(server_dati):
    assert bce.periodo_inizio("D.USD.EUR.SP00.A", "1999-01-01") == "1999-01-01"
    assert bce.periodo_inizio("B.U2.EUR.4F.KR.DFR.LEV", date(2004, 9, 1)) == "2004-09-01"
    assert bce.periodo_inizio("M.U2.N.000000.4D0.ANR", "1999-01-01") == "1999-01"
    assert bce.periodo_inizio("Q.X", date(2020, 5, 3)) == "2020-Q2"
    assert bce.periodo_inizio("A.X", "2020-05-03") == "2020"
    assert bce.periodo_inizio("M.X", None) is None
    server_dati.rotte = {"/bce/HICP/M.U2.N.000000.4D0.ANR": (200, "text/csv", csv_bce([("2025-11", 2.1)]))}
    bce.scarica_serie("HICP", "M.U2.N.000000.4D0.ANR", inizio="1999-01-01")
    assert server_dati.richieste[-1]["parametri"] == {"format": "csvdata", "startPeriod": "1999-01"}


def test_bce_riprova_senza_data_se_la_richiesta_viene_rifiutata(server_dati):
    def risposta(richiesta):
        if "startPeriod" in richiesta["parametri"]:
            return 400, "text/plain", "Bad request"
        return 200, "text/csv", csv_bce([("2025-03-10", 1.5), ("2025-03-11", 1.6)])

    server_dati.rotte = {"/bce/EST/B.X": risposta}
    s = bce.scarica_serie("EST", "B.X", inizio="2019-10-01")
    assert len(s) == 2 and len(server_dati.richieste) == 2
    assert "startPeriod" not in server_dati.richieste[-1]["parametri"]
    # senza data d'inizio un errore 400 resta un errore
    server_dati.rotte = {"/bce/EST/B.X": (400, "text/plain", "Bad request")}
    with pytest.raises(ErroreFonte) as e:
        bce.scarica_serie("EST", "B.X")
    assert e.value.codice == 400


def test_bce_senza_dati_e_alternative(server_dati):
    server_dati.rotte = {
        "/bce/HICP/M.U2.N.000000.4D0.ANR": (404, "text/plain", "No results found."),
        "/bce/ICP/M.U2.N.000000.4.ANR": (200, "text/csv", csv_bce([("2025-11", 2.1), ("2025-12", 1.9)])),
        "/bce/VUOTO/X": (200, "text/csv", ""),
    }
    with pytest.raises(ErroreFonte) as e:
        bce.scarica_serie("VUOTO", "X")
    assert e.value.codice == 404
    s, origine = bce.scarica_prima_disponibile(
        [("HICP", "M.U2.N.000000.4D0.ANR"), ("ICP", "M.U2.N.000000.4.ANR")])
    assert origine == "ICP.M.U2.N.000000.4.ANR" and s.iloc[-1] == 1.9
    with pytest.raises(ErroreFonte):
        bce.scarica_prima_disponibile([("HICP", "M.U2.N.000000.4D0.ANR"), ("NO", "NO")])


def test_bce_alternative_non_insiste_se_il_server_e_guasto(server_dati):
    server_dati.rotte = {"/bce/A/1": (500, "text/plain", "x"), "/bce/B/2": (200, "text/csv", csv_bce([("2025-01", 1)]))}
    with pytest.raises(ErroreFonte, match="problema temporaneo"):
        bce.scarica_prima_disponibile([("A", "1"), ("B", "2")])
    assert len(server_dati.richieste) == 1


# ------------------------------------------------------------------- FRED

def test_fred(server_dati):
    server_dati.rotte = {
        "/fred/series/observations": lambda r: (
            (200, "application/json", {"observations": [
                {"date": "2025-01-01", "value": "4.33"}, {"date": "2025-01-02", "value": "."},
                {"date": "2025-01-03", "value": "4.31"}, {"date": "rotta", "value": "1"}]})
            if r["parametri"].get("api_key") == "buona"
            else (400, "application/json", {"error_code": 400, "error_message": "Bad Request. The value for variable api_key is not registered."})
        )
    }
    s = fred.scarica_serie("DFF", "buona", unita="pc1", inizio="2025-01-01")
    assert s.tolist() == [4.33, 4.31] and s.name == "DFF"
    p = server_dati.richieste[-1]["parametri"]
    assert p["series_id"] == "DFF" and p["file_type"] == "json" and p["units"] == "pc1" and p["observation_start"] == "2025-01-01"
    with pytest.raises(ErroreFonte, match="not registered"):
        fred.scarica_serie("DFF", "cattiva")
    with pytest.raises(ErroreFonte, match="Manca la chiave FRED"):
        fred.scarica_serie("DFF", "  ")


def test_fred_formato_inatteso_e_vuoto(server_dati):
    server_dati.rotte = {"/fred/series/observations": (200, "application/json", {"observations": []})}
    with pytest.raises(ErroreFonte, match="non ha dati"):
        fred.scarica_serie("X", "k")
    with pytest.raises(ErroreFonte, match="formato inatteso"):
        fred.analizza({"altro": 1})


# ----------------------------------------------------------------- Tiingo

RISPOSTA_TIINGO = [
    {"date": "2025-03-10T00:00:00.000Z", "close": 200.0, "adjClose": 198.5, "volume": 1},
    {"date": "2025-03-11T00:00:00.000Z", "close": 202.0, "adjClose": 200.5, "volume": 1},
    {"date": "2025-03-12T00:00:00.000Z", "close": 0.0, "adjClose": 0.0, "volume": 1},
    {"date": "2025-03-13T00:00:00.000Z", "close": 205.0, "volume": 1},
]


def test_tiingo_prezzi_e_intestazioni(server_dati):
    server_dati.rotte = {"/tiingo-api/tiingo/daily/brk-b/prices": (200, "application/json", RISPOSTA_TIINGO)}
    s = tiingo.scarica_prezzi("BRK-B", " chiave123 ", inizio=date(2025, 3, 1))
    assert s.tolist() == [198.5, 200.5, 205.0]  # adjClose quando c'è; zeri scartati
    assert s.index[0] == pd.Timestamp("2025-03-10") and s.index.tz is None
    r = server_dati.richieste[-1]
    assert r["intestazioni"]["authorization"] == "Token chiave123"
    assert r["parametri"]["startDate"] == "2025-03-01"
    assert "token" not in r["parametri"]  # la chiave non finisce nell'indirizzo


def test_tiingo_errori(server_dati):
    server_dati.rotte = {
        "/tiingo-api/tiingo/daily/vuoto/prices": (200, "application/json", []),
        "/tiingo-api/tiingo/daily/strano/prices": (200, "application/json", {"detail": "Error: ticker not allowed"}),
    }
    with pytest.raises(ErroreFonte, match="Manca la chiave Tiingo"):
        tiingo.scarica_prezzi("AAPL", "")
    with pytest.raises(ErroreFonte, match="non ha trovato"):
        tiingo.scarica_prezzi("NONESISTE", "k")
    with pytest.raises(ErroreFonte, match="non ha prezzi per VUOTO"):
        tiingo.scarica_prezzi("vuoto", "k")
    with pytest.raises(ErroreFonte, match="not allowed"):
        tiingo.scarica_prezzi("strano", "k")


def test_tiingo_informazioni(server_dati):
    server_dati.rotte = {"/tiingo-api/tiingo/daily/aapl": (200, "application/json",
                         {"ticker": "AAPL", "name": "Apple Inc", "exchangeCode": "NASDAQ", "startDate": "1980-12-12"})}
    assert tiingo.informazioni("AAPL", "k")["nome"] == "Apple Inc"


# -------------------------------------------------------------------- SEC

def test_sec_contatto_obbligatorio():
    for cattivo in ("", "pippo", "a b@c.it", None):
        with pytest.raises(ErroreFonte, match="contatto e-mail"):
            sec.intestazioni(cattivo)
    assert "nome@esempio.it" in sec.intestazioni(" nome@esempio.it ")["User-Agent"]
    assert sec.cik10(320193) == "0000320193" and sec.cik10("0000320193") == "0000320193"
    with pytest.raises(ErroreFonte):
        sec.cik10("abc")


def test_sec_elenco_e_richieste(server_dati):
    server_dati.rotte = {
        "/sec-www/files/company_tickers.json": (200, "application/json", {
            "0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
            "1": {"cik_str": 789019, "ticker": "msft", "title": "MICROSOFT CORP"},
            "2": "sporco"}),
        "/sec-dati/api/xbrl/companyfacts/CIK0000320193.json": (200, "application/json", {"cik": 320193, "facts": {}}),
        "/sec-dati/submissions/CIK0000320193.json": (200, "application/json", {"name": "Apple Inc."}),
        "/sec-dati/api/xbrl/companyfacts/CIK0000000001.json": (200, "application/json", {"cik": 1}),
    }
    elenco = sec.elenco_societa("io@esempio.it")
    assert elenco["AAPL"] == {"cik": 320193, "nome": "Apple Inc."} and "MSFT" in elenco and len(elenco) == 2
    assert "io@esempio.it" in server_dati.richieste[-1]["intestazioni"]["user-agent"]
    assert sec.fatti_societa(320193, "io@esempio.it")["cik"] == 320193
    assert sec.depositi_societa("320193", "io@esempio.it")["name"] == "Apple Inc."
    with pytest.raises(ErroreFonte, match="non ha dati di bilancio"):
        sec.fatti_societa(1, "io@esempio.it")
    with pytest.raises(ErroreFonte, match="non ha trovato"):
        sec.fatti_societa(999, "io@esempio.it")


# ------------------------------------------------------------------ macro

def _rotte_bce():
    return {
        "/bce/FM/B.U2.EUR.4F.KR.DFR.LEV": (200, "text/csv", csv_bce([("2024-06-12", 3.75), ("2024-09-18", 3.5), ("2025-06-11", 2.0)])),
        "/bce/EST/B.EU000A2X2A25.WT": (200, "text/csv", csv_bce([("2025-11-12", 1.93), ("2025-11-13", 1.92)])),
        "/bce/FM/M.U2.EUR.RT.MM.EURIBOR3MD_.HSTA": (500, "text/plain", "guasto"),
        "/bce/HICP/M.U2.N.000000.4D0.ANR": (200, "text/csv", csv_bce([("2024-10", 2.0), ("2025-10", 2.4)])),
        "/bce/YC/B.U2.EUR.4F.G_N_A.SV_C_YM.SR_10Y": (200, "text/csv", csv_bce([("2025-11-13", 2.75)])),
        "/bce/IRS/M.IT.L.L40.CI.0000.EUR.N.Z": (200, "text/csv", csv_bce([("2025-10", 3.45)])),
        "/bce/EXR/D.USD.EUR.SP00.A": (200, "text/csv", csv_bce([("2024-11-13", 1.06), ("2025-11-13", 1.166)])),
        "/bce/EXR/D.GBP.EUR.SP00.A": (200, "text/csv", csv_bce([("2025-11-13", 0.88)])),
    }


def test_macro_aggiorna_quadro_e_lettura(server_dati):
    server_dati.rotte = _rotte_bce()
    db.salva_posizioni(pd.DataFrame([{"ticker": "X", "valuta": "gbp", "quantita": 1, "prezzo_carico": 1}]))
    esiti = {e["codice"]: e for e in macro.aggiorna()}
    assert esiti["BCE_DFR"]["stato"] == "ok" and esiti["FX_USD"]["stato"] == "ok" and esiti["FX_GBP"]["stato"] == "ok"
    assert esiti["BCE_EURIBOR3M"]["stato"] == "errore"  # un guasto non ferma gli altri
    assert esiti["FRED_FEDFUNDS"]["stato"] == "saltato"
    assert macro.aggiornato_il() is not None

    q = {x["codice"]: x for x in macro.quadro(oggi=date(2025, 11, 14))}
    assert q["BCE_DFR"]["valore"] == 2.0
    # serie "a gradini": dodici mesi prima del 14/11/2025 il tasso era 3,5
    assert q["BCE_DFR"]["un_anno_fa"] == 3.5 and q["BCE_DFR"]["variazione_12m"] == pytest.approx(-1.5)
    assert q["BCE_HICP"]["variazione_12m"] == pytest.approx(0.4)
    assert q["FX_USD"]["gruppo"] == "Cambi" and "BCE_EURIBOR3M" not in q

    testo = " ".join(macro.lettura(oggi=date(2025, 11, 14)))
    assert "2,4% annuo" in testo and "sopra l'obiettivo" in testo
    assert "1,50 punti sotto" in testo
    assert "tasso reale" in testo and "-0,4%" in testo
    assert "inclinata verso l'alto" in testo
    assert "70 punti base" in testo
    assert "rafforzato del 10,0%" in testo


def test_macro_cambi_e_conversione(server_dati):
    assert macro.cambio("EUR") == 1.0 and macro.cambio("USD") is None
    prezzi = pd.Series([100.0, 110.0, 121.0], index=pd.to_datetime(["2025-01-02", "2025-01-03", "2025-01-06"]))
    stessa, ok = macro.in_euro(prezzi, "USD")
    assert not ok and stessa.equals(prezzi)
    db.salva_serie_macro("FX_USD", pd.Series([1.0, 1.1], index=pd.to_datetime(["2025-01-02", "2025-01-03"])))
    assert macro.cambio("usd") == 1.1
    eur, ok = macro.in_euro(prezzi, "USD")
    assert ok and eur.tolist() == pytest.approx([100.0, 100.0, 110.0])  # il cambio si trascina in avanti
    assert macro.in_euro(prezzi, "EUR") == (prezzi, True) or macro.in_euro(prezzi, "EUR")[1]


def test_macro_tasso_privo_di_rischio():
    tasso, origine = macro.tasso_privo_rischio()
    assert tasso == 0.02 and "predefinito" in origine
    db.salva_serie_macro("BCE_ESTR", pd.Series([1.92], index=pd.to_datetime(["2025-11-13"])))
    tasso, origine = macro.tasso_privo_rischio()
    assert tasso == pytest.approx(0.0192) and "€STR" in origine
    db.scrivi_impostazione("tasso_privo_rischio_pct", "3,5")
    assert macro.tasso_privo_rischio()[0] == pytest.approx(0.035)
    db.scrivi_impostazione("tasso_privo_rischio_pct", "")
    assert macro.tasso_privo_rischio()[0] == pytest.approx(0.0192)


def test_macro_fred_con_chiave(server_dati):
    server_dati.rotte = {"/fred/series/observations": lambda r: (200, "application/json", {"observations": [
        {"date": "2024-11-01", "value": "4.0"}, {"date": "2025-11-01", "value": "3.0" if r["parametri"]["series_id"] != "DGS10" else "4.5"}]})}
    from localfinance.servizi import chiavi as cassaforte
    cassaforte.salva("fred", "abc")
    esiti = {e["codice"]: e["stato"] for e in macro.aggiorna(solo=["FRED_FEDFUNDS", "FRED_UST10", "FRED_UST2", "FRED_CPI"])}
    assert set(esiti.values()) == {"ok"} and len(esiti) == 4
    cpi = [r for r in server_dati.richieste if r["parametri"]["series_id"] == "CPIAUCSL"][0]
    assert cpi["parametri"]["units"] == "pc1"
    testo = " ".join(macro.lettura())
    assert "tasso della Fed è al 3,00%" in testo and "Curva USA" in testo and "positiva" in testo


def test_macro_senza_dati():
    assert macro.quadro() == [] and macro.lettura() == [] and macro.punto("BCE_DFR") is None
    assert macro.indicatore("FX_CHF")["alternative"] == [("EXR", "D.CHF.EUR.SP00.A")]
    assert macro.indicatore("BOH") is None

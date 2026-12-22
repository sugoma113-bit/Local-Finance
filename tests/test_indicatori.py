import math

import numpy as np
import pandas as pd
import pytest

from finanza import dati
from finanza import indicatori as ind


def crescita_costante(g=0.0004, giorni=800, fine="2025-06-30"):
    date_ = pd.bdate_range(end=fine, periods=giorni)
    return pd.Series(100 * (1 + g) ** np.arange(giorni), index=date_)


def test_pulisci():
    s = pd.Series([1.0, np.nan, -2.0, 3.0, 4.0],
                  index=pd.to_datetime(["2025-01-03", "2025-01-01", "2025-01-02", "2025-01-06", "2025-01-06"]))
    p = ind.pulisci(s)
    assert p.tolist() == [1.0, 4.0] and p.index.is_monotonic_increasing


def test_rendimento_e_volatilita_crescita_costante():
    g = 0.0004
    s = crescita_costante(g)
    assert ind.rendimento_annuo(s) == pytest.approx((1 + g) ** 252 - 1, rel=1e-9)
    assert ind.volatilita_annua(s) == pytest.approx(0.0, abs=1e-12)
    assert ind.sharpe(s) is None  # volatilità nulla
    assert ind.sortino(s) is None
    assert float(ind.drawdown(s).min()) == 0.0
    assert ind.massimo_drawdown(s)["profondita"] == 0.0
    p = ind.rendimenti_periodi(s)
    assert p["Max"] == pytest.approx((1 + g) ** 799 - 1)
    assert p["1A"] == pytest.approx((1 + g) ** 261 - 1, rel=0.02)  # circa 261 giorni lavorativi in un anno
    assert p["5A"] is None and p["3A"] is not None
    # da inizio anno: dal 31/12/2024 al 30/06/2025
    n = len(s[s.index.year == 2025])
    assert p["YTD"] == pytest.approx((1 + g) ** n - 1)


def test_periodi_con_storico_corto_e_annualizza():
    s = crescita_costante(giorni=30)
    p = ind.rendimenti_periodi(s)
    assert p["1M"] is not None and p["3M"] is None and p["1A"] is None
    assert list(p) == ["1M", "3M", "6M", "YTD", "1A", "3A", "5A", "Max"]
    assert ind.annualizza(0.21, 24) == pytest.approx(0.1)
    assert ind.annualizza(0.05, 6) is None and ind.annualizza(None, 36) is None
    vuoto = ind.rendimenti_periodi(pd.Series([1.0], index=pd.to_datetime(["2025-01-01"])))
    assert all(v is None for v in vuoto.values())


def test_massimo_drawdown_con_date():
    s = pd.Series([100, 120, 90, 80, 100, 130],
                  index=pd.to_datetime(["2025-01-01", "2025-01-02", "2025-01-03", "2025-01-06", "2025-01-07", "2025-01-08"]))
    m = ind.massimo_drawdown(s)
    assert m["profondita"] == pytest.approx(80 / 120 - 1)
    assert str(m["picco"]) == "2025-01-02" and str(m["fondo"]) == "2025-01-06" and str(m["recupero"]) == "2025-01-08"
    assert m["giorni_discesa"] == 4 and m["giorni_recupero"] == 2
    non_recuperato = ind.massimo_drawdown(s.iloc[:5])
    assert non_recuperato["recupero"] is None and non_recuperato["giorni_recupero"] is None
    c = ind.drawdown_corrente(s.iloc[:5])
    assert c["valore"] == pytest.approx(100 / 120 - 1) and c["massimo"] == 120


def test_sharpe_e_sortino():
    s = dati.serie_demo("DEMO · Crescita")
    r, v = ind.rendimento_annuo(s), ind.volatilita_annua(s)
    assert v == pytest.approx(0.18, abs=1e-6)
    assert ind.sharpe(s, 0.02) == pytest.approx((r - 0.02) / v)
    assert ind.sharpe(s, 0.02) < ind.sharpe(s, 0.0)
    assert ind.sortino(s, 0.02) > ind.sharpe(s, 0.02)  # la deviazione al ribasso è minore della totale


def test_intervallo_52_settimane():
    s = pd.Series([50, 200, 100, 150, 120],
                  index=pd.to_datetime(["2023-01-02", "2023-06-01", "2025-01-02", "2025-03-03", "2025-06-02"]))
    i = ind.intervallo_52_settimane(s)
    assert i["massimo"] == 150 and i["minimo"] == 100  # i valori più vecchi di un anno non contano
    assert i["dal_massimo"] == pytest.approx(-0.2) and i["posizione"] == pytest.approx(0.4)


def test_mensili_e_tabella():
    s = dati.serie_demo("DEMO · Crescita")
    m = ind.statistiche_mensili(s)
    assert 0 < m["positivi"] < 1 and m["peggiore"] < 0 < m["migliore"] and m["mesi"] > 130
    t = ind.tabella_mensile(s)
    assert list(t.columns) == ind.MESI + ["Anno"]
    anno = 2024
    atteso = s[s.index.year == anno].iloc[-1] / s[s.index.year == anno - 1].iloc[-1] - 1
    assert t.loc[anno, "Anno"] == pytest.approx(atteso)
    # il prodotto dei rendimenti mensili dà quello dell'anno
    assert np.prod(1 + t.loc[anno, ind.MESI].to_numpy(dtype=float)) - 1 == pytest.approx(atteso)
    assert ind.statistiche_mensili(s.iloc[:20]) is None


def test_perdita_a_rischio():
    s = dati.serie_demo("DEMO · Volatile")
    p = ind.perdita_a_rischio(s)
    assert 0.05 < p < 0.4
    assert ind.perdita_a_rischio(dati.serie_demo("DEMO · Prudente")) < p
    assert ind.perdita_a_rischio(s.iloc[:50]) is None
    assert ind.perdita_a_rischio(crescita_costante()) == 0.0  # mai in perdita


def _rsi_manuale(valori, n=14):
    """Calcolo indipendente dell'RSI di Wilder, passo per passo."""
    delta = np.diff(valori)
    salite, discese = np.clip(delta, 0, None), np.clip(-delta, 0, None)
    ms, md = salite[0], discese[0]
    for i in range(1, len(delta)):
        ms = ms + (salite[i] - ms) / n
        md = md + (discese[i] - md) / n
    return 100.0 if md == 0 else 100 - 100 / (1 + ms / md)


def test_rsi_contro_calcolo_manuale():
    rng = np.random.default_rng(3)
    v = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, 300)))
    s = pd.Series(v, index=pd.bdate_range("2024-01-01", periods=300))
    assert ind.rsi(s).iloc[-1] == pytest.approx(_rsi_manuale(v), rel=1e-9)
    assert ind.rsi(s).iloc[:13].isna().all()
    assert ind.rsi(crescita_costante(giorni=60)).iloc[-1] == 100.0
    fermo = pd.Series([10.0] * 40, index=pd.bdate_range("2024-01-01", periods=40))
    assert ind.rsi(fermo).iloc[-1] == 50.0


def test_medie_macd_bollinger():
    s = dati.serie_demo("DEMO · Crescita")
    assert ind.sma(s, 50).iloc[-1] == pytest.approx(s.iloc[-50:].mean())
    assert ind.sma(s, 50).iloc[:49].isna().all()
    m = ind.macd(s)
    assert (m["istogramma"].dropna() == (m["macd"] - m["segnale"]).dropna()).all()
    b = ind.bollinger(s)
    ultimo = b.iloc[-1]
    assert ultimo["inferiore"] < ultimo["media"] < ultimo["superiore"]
    assert ultimo["superiore"] - ultimo["media"] == pytest.approx(2 * s.iloc[-20:].std(ddof=0))


def test_quadro_tecnico_tendenze_e_incrocio():
    giu = np.linspace(200, 100, 300)
    su = np.linspace(100, 220, 300)
    s = pd.Series(np.concatenate([giu, su]), index=pd.bdate_range(end="2025-06-30", periods=600))
    q = ind.quadro_tecnico(s)
    assert q["tendenza"] == "rialzista" and q["incrocio"]["tipo"] == "rialzista"
    assert q["rsi_stato"] == "ipercomprato" and q["macd_stato"] == "positivo"
    assert q["distanza_media_200"] > 0 and q["momentum_12_1"] > 0
    assert any("sopra la media a 200 giorni" in f for f in q["segnali"])
    assert all("." not in f.rstrip(".").replace("giorni.", "") or "%" not in f or "," in f for f in q["segnali"])

    q2 = ind.quadro_tecnico(pd.Series(np.concatenate([su, giu]), index=s.index))
    assert q2["tendenza"] == "ribassista" and q2["incrocio"]["tipo"] == "ribassista" and q2["rsi_stato"] == "ipervenduto"

    breve = ind.quadro_tecnico(s.iloc[-100:])
    assert "breve periodo" in breve["tendenza"] and "media_200" in breve and breve["media_200"] is None
    cortissimo = ind.quadro_tecnico(s.iloc[-10:])
    assert cortissimo["tendenza"] == "dati insufficienti" and cortissimo["segnali"]


def test_livelli_supporti_e_resistenze():
    x = np.arange(504)
    s = pd.Series(100 + 10 * np.sin(x / 20), index=pd.bdate_range(end="2025-06-30", periods=504))
    z = ind.livelli(s)
    assert z["resistenze"] and z["resistenze"][0]["prezzo"] == pytest.approx(110, abs=0.5)
    assert z["supporti"] and z["supporti"][0]["prezzo"] == pytest.approx(90, abs=0.5)
    assert z["resistenze"][0]["tocchi"] >= 3 and z["supporti"][0]["distanza"] < 0 < z["resistenze"][0]["distanza"]
    assert ind.livelli(s.iloc[:10]) == {"supporti": [], "resistenze": []}


def test_scheda_completa():
    sc = ind.scheda(dati.serie_demo("DEMO · Crescita"), 0.02)
    for chiave in ("ultimo", "periodi", "rendimento_annuo", "volatilita", "sharpe", "sortino",
                   "massimo_drawdown", "drawdown_corrente", "intervallo_52s", "mensili", "perdita_a_rischio_mensile"):
        assert sc[chiave] is not None, chiave
    serie = dati.serie_demo("DEMO · Crescita")
    assert sc["anni"] == pytest.approx((serie.index[-1] - serie.index[0]).days / 365.25)   # anni di calendario
    with pytest.raises(ValueError):
        ind.scheda(pd.Series([1.0], index=pd.to_datetime(["2025-01-01"])))


def test_confronto_correlazioni_e_beta():
    a = dati.serie_demo("DEMO · Crescita")
    b = dati.serie_demo("DEMO · Prudente")
    corr = ind.correlazioni({"A": a, "A2": a * 2, "B": b})
    assert corr.loc["A", "A2"] == pytest.approx(1.0)
    assert abs(corr.loc["A", "B"]) < 0.4  # serie generate in modo indipendente
    assert ind.beta(a, a) == pytest.approx(1.0)
    # una serie che replica due volte i rendimenti settimanali ha beta 2
    sett = a.resample("W-FRI").last()
    doppia = (1 + 2 * sett.pct_change().fillna(0)).cumprod() * 100
    assert ind.beta(doppia, sett) == pytest.approx(2.0, rel=1e-6)
    base = ind.base_100({"A": a, "B": b.iloc[500:]})
    assert base.iloc[0].tolist() == [100.0, 100.0] and len(base) == len(b) - 500
    assert ind.correlazioni({"A": a.iloc[:20], "B": b.iloc[:20]}).empty
    assert ind.allinea({}).empty


def test_tabella_confronto():
    serie = {n: dati.serie_demo(n) for n in dati.SERIE_DEMO}
    serie["corta"] = pd.Series([1.0, 2.0], index=pd.to_datetime(["2025-01-01", "2025-01-02"]))
    t = ind.tabella_confronto(serie, 0.02)
    assert list(t["strumento"]) == list(dati.SERIE_DEMO)  # le serie troppo corte sono escluse
    assert {"1M", "1A", "volatilita", "sharpe", "massimo_drawdown", "rsi", "tendenza"} <= set(t.columns)
    riga = t.set_index("strumento").loc["DEMO · Volatile"]
    assert riga["volatilita"] == pytest.approx(0.32, abs=1e-6) and riga["massimo_drawdown"] < -0.3
    assert not math.isnan(riga["rsi"])


def test_annualizzazione_su_giorni_di_calendario():
    """Cripto (7 giorni su 7) e dati settimanali: prima si contavano sempre 252 osservazioni l'anno."""
    giorni = pd.date_range("2020-01-01", periods=3 * 365 + 1, freq="D")
    cripto = pd.Series(100 * 1.10 ** (np.arange(len(giorni)) / 365), index=giorni)
    assert ind.rendimento_annuo(cripto) == pytest.approx(0.10, abs=0.002)
    settimane = cripto.iloc[::7]
    assert ind.rendimento_annuo(settimane) == pytest.approx(0.10, abs=0.002)

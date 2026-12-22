import numpy as np
import pandas as pd
import pytest

from finanza import backtest as bt
from finanza import dati
from finanza.dimensionamento import dimensiona, rischio_rendimento


def serie(valori, inizio="2020-01-01"):
    return pd.Series(np.asarray(valori, dtype=float), index=pd.bdate_range(inizio, periods=len(valori)))


def dente_di_sega(cicli=12, su=30, giu=10):
    v = [100.0]
    for _ in range(cicli):
        for _ in range(su):
            v.append(v[-1] * 1.01)
        for _ in range(giu):
            v.append(v[-1] * 0.97)
    return serie(v)


# ------------------------------------------------------- frequenza dello stop

def _forza_bruta(v, stop, h, segue):
    """Calcolo indipendente, un giorno d'acquisto alla volta."""
    soglia = 1 - stop / 100
    scattati, finali_con, finali_senza = [], [], []
    for i in range(len(v) - h):
        riferimento, esito = v[i], None
        for k in range(1, h + 1):
            if segue:
                riferimento = max(riferimento, v[i + k])
            if v[i + k] <= riferimento * soglia:
                esito = v[i + k] / v[i] - 1        # si esce alla chiusura del giorno dello stop
                break
        scattati.append(esito is not None)
        finali_senza.append(v[i + h] / v[i] - 1)
        finali_con.append(esito if esito is not None else v[i + h] / v[i] - 1)
    return np.array(scattati), np.array(finali_con), np.array(finali_senza)


@pytest.mark.parametrize("segue", [False, True])
@pytest.mark.parametrize("stop,h", [(15, 20), (10, 40), (25, 60)])
def test_frequenza_stop_contro_forza_bruta(segue, stop, h):
    s = dente_di_sega()
    r = bt.frequenza_stop(s, stop, h, segue_il_prezzo=segue)
    scattati, con, senza = _forza_bruta(s.to_numpy(), stop, h, segue)
    assert r["casi"] == len(scattati)
    assert r["probabilita_stop"] == pytest.approx(scattati.mean())
    assert r["rendimento_medio_con_stop"] == pytest.approx(con.mean())
    assert r["rendimento_medio_senza_stop"] == pytest.approx(senza.mean())
    assert r["peggiore_con_stop"] == pytest.approx(con.min())
    assert r["rendimento_mediano_con_stop"] == pytest.approx(np.median(con))


def test_frequenza_stop_casi_limite():
    sale = serie(100 * 1.001 ** np.arange(400))
    r = bt.frequenza_stop(sale, 15, 100)
    assert r["probabilita_stop"] == 0.0 and r["giorni_mediani_allo_stop"] is None and r["risalito_dopo"] is None
    assert r["rendimento_mediano_con_stop"] == pytest.approx(r["rendimento_mediano_senza_stop"])
    scende = serie(100 * 0.99 ** np.arange(400))
    r = bt.frequenza_stop(scende, 15, 100)
    assert r["probabilita_stop"] == 1.0
    assert -0.16 < r["peggiore_con_stop"] <= -0.15           # chiusura del giorno dello stop, un po' sotto il 15%
    assert r["risalito_dopo"] == 0.0 and r["rendimento_mediano_dopo"] < 0
    # lo stop che segue il prezzo scatta almeno quanto quello fisso
    s = dati.serie_demo("DEMO · Volatile")
    assert (bt.frequenza_stop(s, 15, 252, True)["probabilita_stop"]
            >= bt.frequenza_stop(s, 15, 252, False)["probabilita_stop"])
    # uno stop più largo scatta meno spesso
    assert bt.frequenza_stop(s, 30, 252)["probabilita_stop"] < bt.frequenza_stop(s, 10, 252)["probabilita_stop"]


@pytest.mark.parametrize("kw", [{"stop_pct": 0}, {"stop_pct": 100}, {"orizzonte_giorni": 2}, {"orizzonte_giorni": 5000}])
def test_frequenza_stop_parametri_non_validi(kw):
    argomenti = {"stop_pct": 15, "orizzonte_giorni": 100, **kw}
    with pytest.raises(ValueError):
        bt.frequenza_stop(dente_di_sega(), **argomenti)


def test_frequenza_stop_storico_corto():
    with pytest.raises(ValueError, match="troppo corto"):
        bt.frequenza_stop(serie(range(1, 100)), 15, 252)


# --------------------------------------------------------- regola di stop

def test_regola_stop_passo_per_passo():
    coda = [100.0] * 60
    v = [100, 110, 120, 100, 90, 95, 130, 130, 110, 108] + coda
    r = bt.regola_stop(serie(v), 15, segue_il_prezzo=True, rientro_giorni=2)
    # scende da 120 a 100 (-16,7%): si vende a 100; due giorni dopo si rientra a 95
    assert r["numero_stop"] == 2
    u = r["uscite"][0]
    assert u["prezzo"] == 100 and u["prezzo_rientro"] == 95
    curva = r["curva"].to_numpy()
    assert curva[:6] == pytest.approx([1.0, 1.1, 1.2, 1.0, 1.0, 1.0])
    assert curva[6] == pytest.approx(130 / 95) and curva[7] == pytest.approx(130 / 95)
    # da 130 a 110 (-15,4%): secondo stop a 110, rientro due giorni dopo a 100
    assert curva[8] == pytest.approx(130 / 95 * 110 / 130)
    assert r["uscite"][1]["prezzo"] == 110 and r["uscite"][1]["prezzo_rientro"] == 100
    assert r["finale_con_stop"] == pytest.approx(110 / 95 - 1)
    assert r["finale_tenere"] == pytest.approx(0.0)
    assert r["rientri"] == 2 and r["rientri_a_prezzo_piu_alto"] == 0
    assert 0 < r["quota_tempo_investito"] < 1


def test_regola_stop_fisso_e_senza_stop():
    v = [100, 130, 112, 110, 84] + [84.0] * 60
    fisso = bt.regola_stop(serie(v), 15, segue_il_prezzo=False, rientro_giorni=500)
    assert fisso["numero_stop"] == 1 and fisso["uscite"][0]["prezzo"] == 84  # -16% dal prezzo d'ingresso
    assert "rientro" not in fisso["uscite"][0]
    segue = bt.regola_stop(serie(v), 15, segue_il_prezzo=True, rientro_giorni=500)
    assert segue["uscite"][0]["prezzo"] == 110  # 110/130 = -15,4% dal massimo: lo stop che segue scatta prima
    assert segue["finale_con_stop"] == pytest.approx(0.10) and fisso["finale_con_stop"] == pytest.approx(-0.16)
    sale = bt.regola_stop(serie(100 * 1.001 ** np.arange(300)), 15)
    assert sale["numero_stop"] == 0 and sale["finale_con_stop"] == pytest.approx(sale["finale_tenere"])
    assert sale["quota_tempo_investito"] == 1.0
    with pytest.raises(ValueError):
        bt.regola_stop(serie(range(1, 30)), 15)
    with pytest.raises(ValueError):
        bt.regola_stop(dente_di_sega(), 15, rientro_giorni=0)


# ---------------------------------------------------- PAC o versamento unico

def test_pac_contro_unico_serie_monotone():
    sale = pd.Series(100 * 1.01 ** np.arange(60), index=pd.date_range("2019-01-31", periods=60, freq="ME"))
    r = bt.pac_contro_unico(sale, 12)
    assert r["unico_vince"] == 1.0 and r["casi"] == 48
    assert r["unico_mediana"] == pytest.approx(1.01**12 - 1)
    atteso_rate = np.mean([1.01 ** (12 - k) for k in range(12)]) - 1
    assert r["rate_mediana"] == pytest.approx(atteso_rate)
    scende = pd.Series(100 * 0.99 ** np.arange(60), index=sale.index)
    r = bt.pac_contro_unico(scende, 12)
    assert r["unico_vince"] == 0.0 and r["rate_peggiore"] > r["unico_peggiore"]


def test_pac_contro_unico_errori():
    with pytest.raises(ValueError):
        bt.pac_contro_unico(dati.serie_demo("DEMO · Crescita"), 1)
    with pytest.raises(ValueError, match="troppo corto"):
        bt.pac_contro_unico(serie(range(1, 100)), 12)
    r = bt.pac_contro_unico(dati.serie_demo("DEMO · Crescita"), 12)
    assert 0 <= r["unico_vince"] <= 1 and r["rate_p10"] >= r["rate_peggiore"]


# ----------------------------------------------------- regola media mobile

def test_regola_media_mobile_senza_informazione_futura():
    s = dati.serie_demo("DEMO · Volatile").iloc[:900]
    n = 50
    r = bt.regola_media_mobile(s, n)
    v = s.to_numpy()
    media = pd.Series(v).rolling(n).mean().to_numpy()
    valore, curva = 1.0, []
    for i in range(n, len(v)):  # primo giorno utile: quello dopo la prima media disponibile
        if i > n and v[i - 1] > media[i - 1]:
            valore *= v[i] / v[i - 1]
        curva.append(valore)
    assert len(r["curva"]) == len(curva)
    assert r["curva"].to_numpy() == pytest.approx(np.array(curva))
    assert r["finale_tenere"] == pytest.approx(v[-1] / v[n] - 1)
    assert 0 < r["quota_tempo_investito"] < 1 and r["operazioni"] > 0
    assert r["massimo_calo_regola"] <= 0
    with pytest.raises(ValueError):
        bt.regola_media_mobile(s, 5)
    with pytest.raises(ValueError, match="troppo corto"):
        bt.regola_media_mobile(s.iloc[:100], 200)


# ----------------------------------------------------------- dimensionamento

def test_dimensiona_caso_base():
    d = dimensiona(10_000, 1.0, 50.0, stop_pct=15)
    assert d["quantita"] == 13 and d["controvalore"] == 650
    assert d["prezzo_stop"] == pytest.approx(42.5) and d["perdita_massima"] == pytest.approx(97.5)
    assert d["perdita_massima"] <= d["rischio_scelto"] == 100
    assert d["quota_capitale"] == pytest.approx(0.065) and not d["limitata_dal_capitale"] and d["note"] == []
    f = dimensiona(10_000, 1.0, 50.0, stop_pct=15, frazioni=True)
    assert f["quantita"] == pytest.approx(13.3333) and f["perdita_massima"] == pytest.approx(100, abs=0.01)
    p = dimensiona(10_000, 1.0, 50.0, prezzo_stop=45.0)
    assert p["quantita"] == 20 and p["stop_pct"] == pytest.approx(10.0)


def test_dimensiona_limiti_e_commissioni():
    limitata = dimensiona(1_000, 50.0, 100.0, stop_pct=1)
    assert limitata["limitata_dal_capitale"] and limitata["quantita"] == 10 and limitata["controvalore"] == 1000
    assert any("limitata dal capitale" in n for n in limitata["note"])
    assert any("concentrazione" in n for n in limitata["note"])
    comm = dimensiona(10_000, 1.0, 50.0, stop_pct=15, commissione=1.0)
    assert comm["quantita"] == 13 and comm["perdita_massima"] == pytest.approx(13 * 7.5 + 2)
    assert comm["perdita_massima"] <= 100
    care = dimensiona(1_000, 0.1, 50.0, stop_pct=15, commissione=1.0)
    assert care["quantita"] == 0 and care["perdita_massima"] == 0 and "commissioni" in care["note"][0]
    piccola = dimensiona(1_000, 0.5, 400.0, stop_pct=15)
    assert piccola["quantita"] == 0 and "nemmeno un'azione" in piccola["note"][0]


@pytest.mark.parametrize("kw", [
    {"capitale": 0}, {"rischio_pct": 0}, {"rischio_pct": 101}, {"prezzo": 0}, {"stop_pct": 0},
    {"stop_pct": 100}, {"stop_pct": None}, {"prezzo_stop": 60}, {"prezzo_stop": -1}, {"commissione": -1},
])
def test_dimensiona_errori(kw):
    argomenti = {"capitale": 10_000, "rischio_pct": 1, "prezzo": 50, "stop_pct": 15, **kw}
    with pytest.raises(ValueError):
        dimensiona(**argomenti)


def test_rischio_rendimento():
    r = rischio_rendimento(100, 85, 145)
    assert r["rapporto"] == pytest.approx(3.0) and r["successi_per_pareggio"] == pytest.approx(0.25)
    assert r["perdita_pct"] == pytest.approx(0.15) and r["guadagno_pct"] == pytest.approx(0.45)
    with pytest.raises(ValueError):
        rischio_rendimento(100, 110, 145)

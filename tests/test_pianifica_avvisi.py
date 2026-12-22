"""Tappa 7: calcoli di Pianifica e avvisi personalizzati."""

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from finanza import avvisi as av
from finanza import db
from finanza import operazioni as o
from finanza import pianifica as pf


def _prezzi(ticker, valori, inizio="2020-01-01", valuta="EUR"):
    s = pd.Series(valori, index=pd.bdate_range(inizio, periods=len(valori)), dtype=float)
    db.salva_prezzi(ticker, s, sostituisci=True, fonte="stooq")
    db.registra_strumento(ticker, fonte="csv", valuta=valuta)   # prezzi nella valuta indicata
    return s


def _casuale(n=1500, seme=1):
    rng = np.random.default_rng(seme)
    return 100 * np.exp(np.cumsum(rng.normal(0.0003, 0.01, n)))


# ------------------------------------------------------------------ piano

def test_valore_finale_e_versamento_per_obiettivo_sono_coerenti():
    assert pf.valore_finale(1000, 100, 1, 0) == pytest.approx(2200)
    v = pf.valore_finale(10_000, 200, 10, 5)
    assert pf.versamento_per_obiettivo(10_000, v, 10, 5) == pytest.approx(200, rel=1e-9)
    assert pf.versamento_per_obiettivo(100_000, 50_000, 5, 3) == 0  # già oltre l'obiettivo
    # 12 versamenti da 100 a inizio mese al 12% annuo composto
    m = 1.12 ** (1 / 12) - 1
    atteso = sum(100 * (1 + m) ** (12 - k) for k in range(12))
    assert pf.valore_finale(0, 100, 1, 12) == pytest.approx(atteso)
    anni = pf.anni_per_obiettivo(0, 500, 60_000, 4)
    assert pf.valore_finale(0, 500, anni, 4) >= 60_000 > pf.valore_finale(0, 500, anni - 1 / 12, 4)
    assert pf.anni_per_obiettivo(0, 1, 10**9, 0) is None
    t = pf.tabella_piano(1000, 100, 3, 0)
    assert t["versato"].tolist() == [1000, 2200, 3400, 4600] and (t["guadagno"] == 0).all()
    with pytest.raises(ValueError):
        pf.versamento_per_obiettivo(0, 0, 5, 3)


def test_fonti_e_storico_in_euro():
    _prezzi("CORTO", [1.0] * 30)
    _prezzi("USA", _casuale(400), valuta="USD")
    db.salva_serie_macro("FX_USD", pd.Series(1.1, index=pd.bdate_range("2020-01-01", periods=400)))
    chiavi = [k for k, _ in pf.fonti()]
    assert "USA" in chiavi and "CORTO" not in chiavi and pf.PORTAFOGLIO not in chiavi
    st = pf.storico("USA")
    assert st.in_euro and len(st.rendimenti) == 399
    with pytest.raises(ValueError, match="almeno 60"):
        pf.storico("CORTO")


def test_simulazione_portafoglio_con_obiettivo_e_inflazione():
    o.crea_demo()
    assert pf.fonti()[0][0] == pf.PORTAFOGLIO
    with pytest.raises(ValueError, match="almeno 3 anni"):   # storia del DEMO troppo breve per «come nel passato»
        pf.simula(pf.PORTAFOGLIO, 10_000, 200, 5, n_percorsi=100)
    r = pf.simula(pf.PORTAFOGLIO, 10_000, 200, 5, rendimento_annuo=0.05, obiettivo=30_000, inflazione_pct=2,
                  n_percorsi=500)
    assert r["rendimento_usato"] == pytest.approx(0.05) and r["mediana_netta"] < r["statistiche"]["mediana"]
    st = r["statistiche"]
    assert st["versato"] == pytest.approx(10_000 + 200 * 60)
    assert st["p10"] <= st["mediana"] <= st["p90"]
    v = r["ventaglio"]
    assert len(v) == 61 and v.index[0].day == 1 and (v["p10"] <= v["p90"]).all()
    assert set(r["necessari"]) == {0.5, 0.75, 0.9}
    assert r["necessari"][0.5] <= r["necessari"][0.75] <= r["necessari"][0.9]
    assert "di oggi" in r["frasi"][-1] and r["fattore_inflazione"] == pytest.approx(1.02 ** 5)
    with pytest.raises(ValueError):
        pf.simula(pf.PORTAFOGLIO, 0, 0, 5)


def test_inflazione_dal_dato_bce_o_predefinita():
    assert pf.inflazione_attuale()[0] == pf.INFLAZIONE_PREDEFINITA
    db.salva_serie_macro("BCE_HICP", pd.Series([2.4, 2.6], index=pd.to_datetime(["2026-09-01", "2026-10-01"])))
    v, testo = pf.inflazione_attuale()
    assert v == 2.6 and "10/2026" in testo


def test_suggerimenti_e_quante_azioni():
    o.crea_demo()
    s = pf.suggerimenti_acquisto("DEMO.TECH")
    assert s["stop_pct"] == 10 and s["prezzo"] > 0 and s["capitale"] > 0
    r = pf.quante_azioni(capitale=10_000, rischio_pct=1, prezzo=50, stop_pct=10)
    assert r["quantita"] == 20 and r["perdita_massima"] == pytest.approx(100)
    assert pf.suggerimenti_acquisto(None)["prezzo"] is None


def test_prova_stop_e_tutto_subito_o_a_rate():
    _prezzi("AAA", _casuale(1500, 3))
    r = pf.prova_stop("AAA", 12, segue_il_prezzo=True)
    t = r["tabella"]
    assert 12.0 in t["stop"].tolist() and t["scelto"].sum() == 1
    assert (t.sort_values("stop")["prob_stop"].diff().dropna() <= 1e-12).all()  # stop più largo, scatta meno
    assert len(r["curva"]) == len(r["tenere"]) and len(r["frasi"]) >= 3
    _prezzi("CORTO", _casuale(200))
    with pytest.raises(ValueError, match="Servono più di"):
        pf.prova_stop("CORTO", 10)
    s = pf.subito_o_a_rate("AAA", 12)
    assert 0 <= s["unico_vince"] <= 1 and s["mesi"] == 12


# ----------------------------------------------------------------- avvisi

def _op(ticker, prezzo, quantita=10, giorno=date(2025, 1, 1)):
    o.salva({"data": giorno, "ticker": ticker, "tipo": "acquisto", "quantita": quantita, "prezzo": prezzo})


def test_avviso_di_prezzo_scatta_una_volta_e_si_spegne():
    _prezzi("AAA", [100, 99, 94])
    codice = av.salva({"ticker": "AAA", "tipo": "sotto", "soglia": 95})
    scattati = av.controlla()
    assert [s["uuid"] for s in scattati] == [codice] and "sceso a 94,00, sotto 95,00" in scattati[0]["testo"]
    a = av.elenco().iloc[0]
    assert not a["attivo"] and a["volte"] == 1 and a["scattato_testo"]
    assert av.controlla() == []  # spento


def test_avviso_ripetuto_si_riarma_solo_dopo_che_la_condizione_torna_falsa():
    _prezzi("AAA", [100, 99, 94])
    av.salva({"ticker": "AAA", "tipo": "sotto", "soglia": 95, "ripeti": True})
    assert len(av.controlla()) == 1
    assert av.controlla() == []          # ancora sotto: niente doppioni
    _prezzi("AAA", [100, 99, 94, 97])
    assert av.controlla() == []          # risalito: si riarma
    assert av.elenco().iloc[0]["armato"]
    _prezzi("AAA", [100, 99, 94, 97, 93])
    assert len(av.controlla()) == 1 and av.elenco().iloc[0]["volte"] == 2


def test_avvisi_su_prezzo_medio_variazione_e_stop():
    _prezzi("AAA", [100, 120, 130, 110, 85])
    _op("AAA", 100, giorno=date(2020, 1, 1))
    o.imposta_titolo("AAA", stop_pct=30, modo_stop="massimo")   # stop = 130 × 0,7 = 91 (segue il massimo)
    av.salva({"ticker": "AAA", "tipo": "perdita_carico", "soglia": 10})
    av.salva({"ticker": "AAA", "tipo": "guadagno_carico", "soglia": 50})
    av.salva({"ticker": "AAA", "tipo": "variazione", "soglia": 20})
    av.salva({"ticker": "AAA", "tipo": "vicino_stop", "soglia": 5})
    testi = {s["condizione"]: s["testo"] for s in av.controlla()}
    assert len(testi) == 3                         # il guadagno del 50% non c'è
    assert any("perde il 15,0% sul tuo prezzo medio" in t for t in testi.values())
    assert any("-22,7% in un giorno" in t for t in testi.values())
    assert any("sotto lo stop" in t for t in testi.values())
    assert "AAA perde più del 10% sul prezzo medio" in testi


def test_avvisi_su_titoli_senza_posizione_o_senza_prezzi():
    _prezzi("NON_MIO", [10, 11])
    av.salva({"ticker": "NON_MIO", "tipo": "perdita_carico", "soglia": 5})
    av.salva({"ticker": "VUOTO", "tipo": "sopra", "soglia": 5})
    assert av.controlla() == []


def test_avviso_su_segnale():
    _prezzi("AAA", [10, 11])
    av.salva({"ticker": "AAA", "tipo": "segnale", "segnale": "sopra_200"})
    qualsiasi = av.salva({"ticker": "AAA", "tipo": "segnale"})
    segnali = {"AAA": [{"chiave": "rsi_basso", "nome": "RSI sotto 30", "giorni_fa": 0, "direzione": 1}]}
    scattati = av.controlla(segnali=segnali)
    assert [s["uuid"] for s in scattati] == [qualsiasi] and "RSI sotto 30" in scattati[0]["testo"]
    assert "un segnale qualsiasi" in av.descrivi(av.elenco().set_index("uuid").loc[qualsiasi].to_dict()
                                                 | {"ticker": "AAA"})


def test_scadenza_validazione_modifica_eliminazione():
    _prezzi("AAA", [100, 90])
    with pytest.raises(av.ErroreAvviso, match="soglia"):
        av.salva({"ticker": "AAA", "tipo": "sotto"})
    with pytest.raises(av.ErroreAvviso, match="già passata"):
        av.salva({"ticker": "AAA", "tipo": "sotto", "soglia": 1, "scade": date.today() - timedelta(days=1)})
    with pytest.raises(av.ErroreAvviso, match="Tipo"):
        av.salva({"ticker": "AAA", "tipo": "boh", "soglia": 1})
    codice = av.salva({"ticker": "AAA", "tipo": "sotto", "soglia": 50, "scade": date.today()})
    assert av.controlla(oggi=date.today() + timedelta(days=1)) == []
    assert not av.elenco().iloc[0]["attivo"]       # scaduto
    av.salva({"uuid": codice, "ticker": "AAA", "tipo": "sotto", "soglia": 95})
    av.imposta_attivo(codice, True)
    assert len(av.controlla()) == 1 and av.recenti()[0]["uuid"] == codice
    av.elimina(codice)
    assert len(av.elenco()) == 0

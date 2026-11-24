import json
from datetime import date

import numpy as np
import pandas as pd
import pytest

from finanza import dati, db, rapporto, skill
from tests.test_fondamentali import depositi_finti, fatti_finti


def riga(**kw):
    base = {"ticker": "T", "nome": "", "tipo": "Azione", "valuta": "EUR", "quantita": 10,
            "prezzo_carico": 100.0, "prezzo_attuale": 100.0, "stop_pct": 15.0, "massimo": None}
    base.update(kw)
    return base


@pytest.fixture()
def con_dati():
    """Due strumenti salvati, un portafoglio, dati macro e fondamentali."""
    a = dati.serie_demo("DEMO · Crescita")
    b = dati.serie_demo("DEMO · Prudente")
    db.salva_prezzi("PROVA", a)
    db.registra_strumento("PROVA", nome="Società di Prova", valuta="USD", fonte="tiingo")
    db.salva_prezzi("ETF", b)
    db.registra_strumento("ETF", nome="ETF prudente", valuta="EUR", fonte="yahoo")
    ultimo = float(a.iloc[-1])
    db.salva_posizioni(pd.DataFrame([
        riga(ticker="PROVA", valuta="USD", quantita=10, prezzo_carico=ultimo / 0.9, prezzo_attuale=ultimo),
        riga(ticker="ETF", tipo="PAC", quantita=50, prezzo_carico=100, prezzo_attuale=float(b.iloc[-1])),
    ]))
    db.salva_serie_macro("FX_USD", pd.Series([1.10, 1.25], index=pd.to_datetime(["2014-01-02", "2025-12-30"])))
    db.salva_serie_macro("BCE_ESTR", pd.Series([1.9], index=pd.to_datetime(["2025-12-30"])))
    db.salva_serie_macro("BCE_HICP", pd.Series([2.0, 2.4], index=pd.to_datetime(["2024-11-30", "2025-11-30"])))
    db.salva_serie_macro("BCE_DFR", pd.Series([3.0, 2.0], index=pd.to_datetime(["2024-06-12", "2025-06-11"])))
    from finanza import fondamentali as fond

    f = fond.estrai(fatti_finti(), depositi_finti())
    f["ticker"] = "PROVA"
    db.salva_documento("fondamentali:PROVA", f)
    return {"ultimo": ultimo}


# ----------------------------------------------------------------- rapporto

def test_rapporto_demo():
    r = rapporto.costruisci("DEMO · Crescita")
    assert r["demo"] and r["valuta"] == "EUR" and r["fonte"] == "dati fittizi"
    assert r["posizioni"] == [] and r["fondamentali"] is None
    assert r["scenari"]["p10"] < r["scenari"]["mediana"] < r["scenari"]["p90"]
    assert r["stop_storico"]["stop_pct"] == 15
    assert any("fittizi" in p for p in r["attenzione"])
    assert r["sintesi"][0].startswith("DEMO · Crescita: ultimo valore")
    testo = rapporto.in_markdown(r)
    for titolo in ("# Scheda analista", "## In sintesi", "## Andamento", "## Rischio", "## Analisi tecnica",
                   "## Stop-loss del 15% nella storia", "## Scenari simulati a 5 anni"):
        assert titolo in testo
    import re

    assert not re.search(r"\bnan\b", testo.lower()) and "None" not in testo


def test_rapporto_strumento_reale_completo(con_dati):
    r = rapporto.costruisci("prova".upper(), oggi=date(2026, 1, 2))
    assert r["etichetta"] == "PROVA · Società di Prova" and r["valuta"] == "USD" and r["fonte"] == "Tiingo"
    assert not r["stato_dati"]["vecchi"]
    pos = r["posizioni"][0]
    assert pos["variazione"] == pytest.approx(-0.10) and pos["codice"] == "ok"
    assert pos["controvalore_eur"] == pytest.approx(10 * con_dati["ultimo"] / 1.25)
    assert r["tasso_privo_rischio"]["valore"] == pytest.approx(0.019)
    assert r["fondamentali"]["esercizi"][-1]["ricavi"] == 1800
    v = r["valutazione"]
    assert v["disponibile"] and v["prezzo_utili"] == pytest.approx(con_dati["ultimo"] / 2.7)
    assert r["macro"] and "inflazione" in r["macro"][0].lower()
    testo = rapporto.in_markdown(r)
    assert "## La tua posizione" in testo and "## Fondamentali — esercizio 2024" in testo and "## Contesto macro" in testo
    assert "In portafoglio (Azione)" in " ".join(r["sintesi"])
    c = rapporto.compatto(r)
    json.dumps(c)
    assert c["mie_posizioni"][0]["variazione_dal_carico_pct"] == -10.0
    assert c["fondamentali"]["esercizio"] == 2024 and len(json.dumps(c, ensure_ascii=False)) < 5000


def test_rapporto_punti_di_attenzione(con_dati):
    # dati vecchi
    r = rapporto.costruisci("PROVA", oggi=date(2026, 6, 1), con_scenari=False)
    assert r["scenari"] is None and any("fermi al" in p for p in r["attenzione"])
    # strumento volatile in forte calo, con posizione sullo stop
    v = dati.serie_demo("DEMO · Volatile")
    crollo = pd.concat([v, pd.Series(float(v.iloc[-1]) * np.linspace(0.99, 0.5, 60),
                                     index=pd.bdate_range(v.index[-1] + pd.Timedelta(days=1), periods=60))])
    db.salva_prezzi("CROLLO", crollo)
    db.salva_posizioni(pd.DataFrame([riga(ticker="CROLLO", quantita=1, prezzo_carico=float(v.iloc[-1]),
                                          prezzo_attuale=float(crollo.iloc[-1]))]))
    r = rapporto.costruisci("CROLLO", oggi=crollo.index[-1].date() + pd.Timedelta(days=1))
    testo = " ".join(r["attenzione"])
    assert "dal massimo" in testo and "molto volatile" in testo and "raggiunto il livello di stop-loss" in testo
    assert "ribassista" in testo and "ipervenduto" not in testo or "RSI" in testo
    assert "stop stretto" in testo


def test_rapporto_storico_corto_e_portafoglio(con_dati):
    db.salva_prezzi("NUOVO", dati.serie_demo("DEMO · Crescita").iloc[-40:])
    r = rapporto.costruisci("NUOVO")
    assert r["stop_storico"] is None and r["scenari"] is None
    assert any("poco affidabili" in p for p in r["attenzione"])
    assert rapporto.in_markdown(r)
    p = rapporto.costruisci(dati.PORTAFOGLIO)
    assert p["portafoglio"] and p["fonte"] == "calcolato dalle tue posizioni" and p["andamento"]["ultimo"] > 0
    with pytest.raises(dati.ErroreDati):
        rapporto.costruisci("INESISTENTE")


# -------------------------------------------------------------------- skill

def test_registro_e_formato_per_ollama():
    strumenti = skill.strumenti_ollama()
    nomi = [s["function"]["name"] for s in strumenti]
    assert nomi == list(skill.SKILL) and len(nomi) == 12 and len(set(nomi)) == 12
    for s in strumenti:
        f = s["function"]
        assert s["type"] == "function" and f["description"] and f["parameters"]["type"] == "object"
        assert set(f["parameters"]["required"]) <= set(f["parameters"]["properties"])
    json.dumps(strumenti)
    assert len(json.dumps(strumenti, ensure_ascii=False)) < 9000  # deve stare comodamente nel contesto del modello
    assert all(sk.esempio for sk in skill.SKILL.values())


def test_skill_sconosciuta_e_argomenti_sporchi():
    assert "sconosciuta" in skill.esegui("boh", {})["errore"]
    assert "errore" in skill.esegui("simula_scenari", None)
    assert "errore" in skill.esegui("simula_scenari", "testo")
    assert "strumenti" in skill.esegui("elenca_strumenti", None)


def test_elenca_e_scheda(con_dati):
    e = skill.esegui("elenca_strumenti", {})
    nomi = [s["nome"] for s in e["strumenti"]]
    assert "PROVA" in nomi and "DEMO · Crescita" in nomi and e["portafoglio"] == "posizioni salvate: 2"
    assert e["societa_con_fondamentali"] == ["PROVA"]
    assert next(s for s in e["strumenti"] if s["nome"] == "PROVA")["descrizione"] == "Società di Prova"
    s = skill.esegui("scheda_strumento", {"simbolo": "prova"})
    assert s["strumento"] == "PROVA · Società di Prova" and "scenari_simulati" not in s and s["mie_posizioni"]
    assert "non disponibile" in skill.esegui("scheda_strumento", {"strumento": "XYZ"})["errore"]
    assert "Manca il nome" in skill.esegui("scheda_strumento", {})["errore"]


def test_confronta(con_dati):
    c = skill.esegui("confronta_strumenti", {"strumenti": ["PROVA", "etf", "demo volatile"]})
    assert [r["strumento"] for r in c["confronto"]] == ["PROVA", "ETF", "DEMO · Volatile"]
    assert set(c["correlazioni"]) == {"PROVA / ETF", "PROVA / DEMO · Volatile", "ETF / DEMO · Volatile"}
    come_testo = skill.esegui("confronta", {"strumenti": "PROVA, ETF"})  # alias e elenco scritto come testo
    assert len(come_testo["confronto"]) == 2
    assert "almeno due" in skill.esegui("confronta_strumenti", {"strumenti": ["PROVA"]})["errore"]
    assert "diversi" in skill.esegui("confronta_strumenti", {"strumenti": ["PROVA", "prova"]})["errore"]


def test_simula_scenari_e_piano(con_dati):
    s = skill.esegui("simula_scenari", {"strumento": "demo · crescita", "anni": "5", "capitale_iniziale": 1000,
                                         "versamento_mensile": "100,5", "obiettivo": 9000})
    assert s["strumento"] == "DEMO · Crescita" and s["dati_fittizi"] is True
    assert s["ipotesi"]["versamento_mensile"] == 100.5 and s["risultati"]["totale_versato"] == round(1000 + 100.5 * 60)
    ris = s["risultati"]
    assert ris["scenario_prudente_p10"] <= ris["valore_finale_mediano"] <= ris["scenario_favorevole_p90"]
    assert "probabilita_raggiungere_obiettivo_pct" in ris
    ptf = skill.esegui("simula", {"strumento": "il mio portafoglio", "anni": 3})
    assert ptf["strumento"] == dati.PORTAFOGLIO and not ptf["dati_fittizi"]
    assert "al massimo 40" in skill.esegui("simula_scenari", {"strumento": "PROVA", "anni": 500})["errore"]
    assert "non è un numero" in skill.esegui("simula_scenari", {"strumento": "PROVA", "anni": "boh"})["errore"]
    assert "maggiore di zero" in skill.esegui("simula_scenari", {"strumento": "PROVA", "capitale": 0})["errore"]

    p = skill.esegui("piano_accumulo", {"strumento": "PROVA", "obiettivo": 50000, "anni": 10, "sicurezza_pct": 80})
    livelli = {t["sicurezza_pct"]: t["versamento_mensile"] for t in p["altri_livelli"]}
    assert livelli[50.0] <= livelli[80.0] <= livelli[90.0] and p["versamento_mensile_necessario"] == livelli[80.0]
    assert "Manca il parametro 'obiettivo'" in skill.esegui("piano_accumulo", {"strumento": "PROVA"})["errore"]


def test_portafoglio_skill(con_dati):
    st = skill.esegui("stato_stop_loss", {})  # alias della versione precedente
    assert st["riepilogo"]["posizioni"] == 2 and st["riepilogo"]["valute_senza_cambio"] == []
    prova = next(p for p in st["posizioni"] if p["simbolo"] == "PROVA")
    assert prova["variazione_dal_carico_pct"] == -10.0 and prova["distanza_dallo_stop_pct"] == pytest.approx(5.9, abs=0.1)
    an = skill.esegui("analisi_portafoglio", {})
    assert set(an["pesi_pct"]) == {"PROVA", "ETF"} and sum(an["pesi_pct"].values()) == pytest.approx(100, abs=0.2)
    assert an["rischio"]["volatilita_annua_pct"] > 0 and "USD" in an["per_valuta_pct"]
    json.dumps(an)
    db.svuota(("posizioni",))
    assert "Nessuna posizione" in skill.esegui("stato_portafoglio", {})["messaggio"]
    assert "Nessuna posizione" in skill.esegui("analisi_portafoglio", {})["messaggio"]


def test_dimensiona_e_verifica_stop(con_dati):
    d = skill.esegui("dimensiona_posizione", {"capitale": "10.000", "prezzo": 50, "rischio_pct": 1, "stop_pct": 15})
    assert d["quantita"] == 13 and d["perdita_massima_se_scatta_lo_stop"] == 97.5
    predefiniti = skill.esegui("dimensiona_posizione", {"capitale": 10000, "prezzo": 50})
    assert predefiniti["ipotesi"]["stop_pct"] == 15 and predefiniti["ipotesi"]["rischio_per_operazione_pct"] == 1
    db.scrivi_impostazione("stop_predefinito", 10)
    db.scrivi_impostazione("rischio_operazione_pct", 2)
    personali = skill.esegui("dimensiona_posizione", {"capitale": 10000, "prezzo": 50})
    assert personali["quantita"] == 40 and personali["ipotesi"]["stop_pct"] == 10
    assert "Manca il parametro 'capitale'" in skill.esegui("dimensiona_posizione", {"prezzo": 50})["errore"]
    assert "errore" in skill.esegui("dimensiona_posizione", {"capitale": 1000, "prezzo": 50, "stop_pct": 150})

    v = skill.esegui("verifica_stop_loss", {"strumento": "demo volatile", "stop_pct": 15, "mesi": 12})
    assert v["ipotesi"]["tipo_di_stop"].startswith("fisso") and 0 < v["stop_scattato_pct_dei_casi"] < 100
    segue = skill.esegui("verifica_stop_loss", {"strumento": "demo volatile", "stop_pct": 15, "segue_il_prezzo": "true"})
    assert segue["stop_scattato_pct_dei_casi"] >= v["stop_scattato_pct_dei_casi"]
    db.salva_prezzi("CORTO", dati.serie_demo("DEMO · Crescita").iloc[-100:])
    assert "troppo corto" in skill.esegui("verifica_stop_loss", {"strumento": "CORTO"})["errore"]


def test_fondamentali_macro_glossario(con_dati):
    f = skill.esegui("fondamentali_societa", {"simbolo": "prova"})
    assert f["societa"] == "Società di Prova Inc." and f["punteggio_piotroski"] == "9 su 9"
    assert f["esercizi"][-1]["esercizio"] == 2024 and f["esercizi"][-1]["margine_netto_pct"] == 15.0
    assert f["valutazione"]["prezzo_utili"] == pytest.approx(con_dati["ultimo"] / 2.7, abs=0.06)
    manca = skill.esegui("fondamentali_societa", {"simbolo": "MSFT"})
    assert "non sono ancora stati scaricati" in manca["messaggio"] and manca["societa_disponibili"] == ["PROVA"]

    m = skill.esegui("quadro_macro", {})
    assert {i["nome"] for i in m["indicatori"]} >= {"Tasso BCE sui depositi", "Cambio EUR/USD"} and m["lettura"]
    db.svuota(("serie_macro",))
    assert "non sono ancora stati scaricati" in skill.esegui("macro", {})["messaggio"]

    g = skill.esegui("spiega_termine", {"termine": "drawdown"})
    assert g["definizioni"][0]["termine"].startswith("Drawdown")
    assert "termini_disponibili" in skill.esegui("spiega_termine", {"termine": "zzzz"})
    assert "termini_disponibili" in skill.esegui("glossario", {})


def test_le_skill_non_usano_la_rete(con_dati, monkeypatch):
    """Tutte le skill devono funzionare a rete spenta: qui qualsiasi richiesta HTTP fa fallire il test."""
    from finanza.fonti import http as rete

    def vietato(*a, **k):
        raise AssertionError("una skill ha provato a usare la rete")

    monkeypatch.setattr(rete, "scarica", vietato)
    argomenti = {
        "elenca_strumenti": {}, "scheda_strumento": {"strumento": "PROVA"},
        "confronta_strumenti": {"strumenti": ["PROVA", "ETF"]},
        "simula_scenari": {"strumento": "PROVA", "anni": 3}, "piano_accumulo": {"strumento": "ETF", "obiettivo": 10000, "anni": 5},
        "stato_portafoglio": {}, "analisi_portafoglio": {},
        "dimensiona_posizione": {"capitale": 5000, "prezzo": 20},
        "verifica_stop_loss": {"strumento": "PROVA"}, "fondamentali_societa": {"simbolo": "PROVA"},
        "quadro_macro": {}, "spiega_termine": {"termine": "RSI"},
    }
    assert set(argomenti) == set(skill.SKILL)
    for nome, arg in argomenti.items():
        esito = skill.esegui(nome, arg)
        assert "errore" not in esito, (nome, esito)
        json.dumps(esito, default=str)

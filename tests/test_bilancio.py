"""Tappa 8: conti, movimenti, trasferimenti, correzioni, riepilogo, budget, flussi, abbonamenti, patrimonio."""

from datetime import date, timedelta

import pandas as pd
import pytest

from finanza import bilancio as b
from finanza import db
from finanza import operazioni as o


def _conto(nome="Revolut", saldo=1000.0, giorno=date(2026, 1, 1)):
    return b.salva_conto({"nome": nome, "tipo": "corrente", "saldo_iniziale": saldo, "data_saldo_iniziale": giorno})


def _cat(nome):
    return b.categoria_per_nome(nome)


def test_conti_suggeriti_e_doppioni():
    assert b.crea_conti_suggeriti(["Trade Republic", "PayPal", "Contanti"], {"PayPal": 25.5}) == 3
    nomi = b.conti()["nome"].tolist()
    assert nomi == ["Trade Republic", "PayPal", "Contanti"]
    assert b.crea_conti_suggeriti(["PayPal"]) == 0            # già presente
    with pytest.raises(b.ErroreBilancio, match="già un conto"):
        b.salva_conto({"nome": "paypal"})
    pp = b.conti().set_index("nome").loc["PayPal"]
    assert pp["tipo"] == "paypal" and b.saldo(pp["uuid"]) == 25.5


def test_saldo_movimenti_e_storico_precedente():
    c = _conto()
    b.salva_movimento({"conto": c, "data": date(2026, 1, 5), "importo": -50.25, "categoria": _cat("Alimentari")})
    b.salva_movimento({"conto": c, "data": date(2026, 2, 1), "importo": 1500, "categoria": _cat("Stipendio")})
    b.salva_movimento({"conto": c, "data": date(2025, 12, 1), "importo": -999})  # prima del saldo iniziale: storico
    assert b.saldo(c) == pytest.approx(2449.75)
    assert b.saldo(c, date(2026, 1, 31)) == pytest.approx(949.75)
    with pytest.raises(b.ErroreBilancio, match="zero"):
        b.salva_movimento({"conto": c, "importo": 0})
    with pytest.raises(b.ErroreBilancio, match="conto"):
        b.salva_movimento({"importo": 3})


def test_centesimi_senza_errori_di_arrotondamento():
    c = _conto(saldo=0)
    for _ in range(10):
        b.salva_movimento({"conto": c, "data": date(2026, 1, 2), "importo": 0.1})
    assert b.saldo(c) == 1.0 and b.cent(0.29) == 29


def test_trasferimento_collegato_non_e_spesa_ed_elimina_entrambe():
    a, c = _conto("A", 500), _conto("B", 0)
    codice = b.salva_trasferimento(a, c, 200, date(2026, 1, 10), "giroconto")
    assert b.saldo(a) == 300 and b.saldo(c) == 200
    r = b.riepilogo(2026, 1)
    assert r.entrate == 0 and r.uscite == 0
    m = b.movimenti()
    assert set(m["tipo"]) == {"trasferimento"} and m["descrizione"].str.contains("Trasferimento").all()
    b.salva_trasferimento(a, c, 150, date(2026, 1, 11), codice=codice)  # modifica: ricrea la coppia
    assert b.saldo(a) == 350 and b.saldo(c) == 150 and len(b.movimenti()) == 2
    b.elimina_movimento(b.movimenti()["uuid"].iloc[0])
    assert len(b.movimenti()) == 0 and b.saldo(a) == 500
    with pytest.raises(b.ErroreBilancio, match="diversi"):
        b.salva_trasferimento(a, a, 5)


def test_correzione_del_saldo():
    c = _conto(saldo=100)
    assert b.imposta_saldo(c, 87.5, date(2026, 3, 1)) == pytest.approx(-12.5)
    assert b.saldo(c) == 87.5 and b.imposta_saldo(c, 87.5) == 0
    assert b.movimenti().iloc[0]["tipo"] == "correzione"
    assert b.riepilogo(2026, 3).uscite == 0                  # la correzione non è una spesa


def test_riepilogo_categorie_rimborsi_neutre_e_senza_categoria():
    c = _conto(saldo=0)
    for giorno, importo, cat in ((5, 2000, "Stipendio"), (6, -100, "Alimentari"), (7, -40, "Alimentari"),
                                  (8, 15, "Alimentari"), (9, -300, "Investimenti"), (10, -20, None), (11, 30, None)):
        b.salva_movimento({"conto": c, "data": date(2026, 4, giorno), "importo": importo,
                           "categoria": _cat(cat) if cat else None})
    r = b.riepilogo(2026, 4)
    assert r.entrate == 2030 and r.uscite == pytest.approx(145)        # 100 + 40 − 15 rimborso + 20 senza categoria
    assert r.investito == 300 and r.risparmio == pytest.approx(1885) and r.da_controllare == 2
    spese = r.spese.set_index("nome")
    assert spese.loc["Alimentari", "importo"] == 125 and spese.loc[b.SENZA_CATEGORIA, "importo"] == 20
    assert spese["quota"].sum() == pytest.approx(1)
    f = b.flussi(r)
    assert [d[0] for d in f["destinazioni"]][-2:] == ["Investito", "Risparmio"]
    assert sum(s[1] for s in f["sorgenti"]) == pytest.approx(sum(d[1] for d in f["destinazioni"]))


def test_flussi_in_deficit_e_budget():
    c = _conto(saldo=0)
    b.salva_movimento({"conto": c, "data": date(2026, 5, 2), "importo": 500, "categoria": _cat("Stipendio")})
    b.salva_movimento({"conto": c, "data": date(2026, 5, 3), "importo": -800, "categoria": _cat("Viaggi")})
    b.imposta_budget(_cat("Viaggi"), 600)
    b.imposta_budget(_cat("Svago"), 100)
    r = b.riepilogo(2026, 5)
    assert b.flussi(r)["sorgenti"][-1][0] == "Dai risparmi"
    s = r.spese.set_index("nome")
    assert s.loc["Viaggi", "budget"] == 600 and s.loc["Svago", "importo"] == 0 and s.loc["Svago", "budget"] == 100
    b.imposta_budget(_cat("Svago"), None)
    assert _cat("Svago") not in b.budget()
    with pytest.raises(b.ErroreBilancio):
        b.imposta_budget(_cat("Svago"), -5)


def test_media_degli_ultimi_tre_mesi_e_andamento():
    c = _conto(saldo=0)
    for m in (1, 2, 3):
        b.salva_movimento({"conto": c, "data": date(2026, m, 3), "importo": -30 * m, "categoria": _cat("Svago")})
    b.salva_movimento({"conto": c, "data": date(2026, 4, 3), "importo": -10, "categoria": _cat("Svago")})
    r = b.riepilogo(2026, 4)
    assert r.spese.set_index("nome").loc["Svago", "media_3_mesi"] == pytest.approx(60)
    a = b.andamento_mensile(2026, 4, 4)
    assert a["uscite"].tolist() == [30, 60, 90, 10] and len(a) == 4


def test_categorie_nuova_doppione_eliminazione():
    nuova = b.salva_categoria("Animali", "uscita", "#ff0000")
    with pytest.raises(b.ErroreBilancio, match="Esiste già"):
        b.salva_categoria("animali", "uscita", "#000")
    c = _conto()
    b.salva_movimento({"conto": c, "data": date(2026, 1, 3), "importo": -5, "categoria": nuova})
    altre = _cat("Altre uscite")
    assert b.elimina_categoria(nuova, altre) == 1
    assert b.movimenti().iloc[0]["categoria"] == altre and "Animali" not in b.categorie()["nome"].tolist()


def test_conto_con_movimenti_si_archivia_non_si_elimina():
    c = _conto()
    b.salva_movimento({"conto": c, "data": date(2026, 1, 3), "importo": -5})
    with pytest.raises(b.ErroreBilancio, match="archivialo"):
        b.elimina_conto(c)
    b.archivia_conto(c)
    assert len(b.conti()) == 0 and len(b.conti(archiviati=True)) == 1
    vuoto = _conto("Vuoto")
    b.elimina_conto(vuoto)
    assert "Vuoto" not in b.conti(archiviati=True)["nome"].tolist()


def test_abbonamenti_totali_scadenze_e_pagamento():
    c = _conto(saldo=100)
    oggi = date.today()
    a = b.salva_abbonamento({"nome": "Musica", "importo": 12, "frequenza": "mensile", "conto": c,
                             "prossimo_rinnovo": oggi + timedelta(days=2)})
    b.salva_abbonamento({"nome": "Cloud", "importo": 24, "frequenza": "annuale", "conto": c,
                         "prossimo_rinnovo": oggi + timedelta(days=200), "fine_prova": oggi + timedelta(days=1)})
    t = b.totale_abbonamenti()
    assert t["al_mese"] == pytest.approx(14) and t["all_anno"] == pytest.approx(168) and t["quanti"] == 2
    s = b.scadenze_abbonamenti(7)
    assert [(x["tipo"], x["nome"]) for x in s] == [("prova", "Cloud"), ("rinnovo", "Musica")]
    b.registra_pagamento(a)
    assert b.saldo(c) == 88
    ab = b.abbonamenti().set_index("nome").loc["Musica"]
    assert ab["prossimo_rinnovo"] == (pd.Timestamp(oggi + timedelta(days=2)) + pd.DateOffset(months=1)).date()
    assert b.movimenti().iloc[0]["nome_categoria"] == "Abbonamenti"
    with pytest.raises(b.ErroreBilancio, match="Frequenza"):
        b.salva_abbonamento({"nome": "x", "importo": 1, "frequenza": "boh"})


def test_serie_saldi_e_patrimonio_con_investimenti():
    c = _conto(saldo=1000, giorno=date.today() - timedelta(days=5))
    b.salva_movimento({"conto": c, "data": date.today() - timedelta(days=2), "importo": -100})
    s = b.serie_saldi()
    assert s["totale"].iloc[0] == 1000 and s["totale"].iloc[-1] == 900
    db.salva_prezzi("AAA", pd.Series([10.0, 12.0], index=pd.bdate_range(end=date.today(), periods=2)),
                    sostituisci=True, fonte="stooq")
    db.registra_strumento("AAA", fonte="csv")   # prezzi in euro (AAA senza suffisso sarebbe un titolo USA)
    o.salva({"data": pd.bdate_range(end=date.today(), periods=2)[0].date(), "ticker": "AAA", "tipo": "acquisto",
             "quantita": 10, "prezzo": 10})
    p = b.serie_patrimonio()
    assert p["totale"].iloc[-1] == pytest.approx(900 + 120)


def test_demo_del_bilancio_insieme_al_portafoglio():
    vero = _conto("Vero", 10)
    o.crea_demo()
    assert b.ha_demo() and len(b.conti()) == 4 and len(b.abbonamenti()) == 5
    assert b.conti().set_index("nome").loc["Revolut (DEMO)", "demo"]
    o.elimina_demo()
    assert not b.ha_demo() and b.conti()["uuid"].tolist() == [vero] and len(b.abbonamenti()) == 0
    assert len(b.movimenti()) == 0


def test_migrazione_v8(tmp_path):
    import sqlite3
    from contextlib import closing
    vecchio = tmp_path / "v7.db"
    with db.connessione(vecchio):
        pass
    with closing(sqlite3.connect(vecchio)) as c, c:
        c.execute("DROP TABLE budget")
        c.execute("PRAGMA user_version = 7")
    db.dimentica_preparazione()
    assert b.budget(vecchio) == {} and len(b.conti(vecchio)) == 0


def test_variazione_mese_e_stato_pac():
    from finanza import panoramica as pano
    giorni = pd.date_range("2026-09-25", "2026-10-10", freq="D")
    p = pd.DataFrame({"totale": [100.0 + i for i in range(len(giorni))]}, index=giorni)
    # ultimo giorno di settembre = 105, ultimo dato = 115
    assert pano.variazione_mese(p, date(2026, 10, 10)) == 10
    assert pano.variazione_mese(p.iloc[7:], date(2026, 10, 10)) == 8   # niente mese prima: dal primo dato
    assert pano.variazione_mese(pd.DataFrame(), date(2026, 10, 10)) is None
    o.crea_demo()
    v = o.valuta()
    s = pano.stato_pac(v, o.elenco())
    assert s["titoli"] == 1
    inizio = date.today().replace(day=1)
    ops = o.elenco()
    ops = ops[~((ops["ticker"] == "DEMO.MONDO") & (pd.to_datetime(ops["data"]).dt.date >= inizio))]
    s2 = pano.stato_pac(v, ops)
    assert not s2["in_regola"] and s2["mancanti"]

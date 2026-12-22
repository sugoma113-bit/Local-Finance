"""Tappa 6: operazioni, prezzo medio, realizzato, dividendi, valore nel tempo, importazione e dati DEMO."""

import sqlite3
from contextlib import closing
from datetime import date

import numpy as np
import pandas as pd
import pytest

from finanza import db
from finanza import operazioni as o


def prezzi(ticker, valori, inizio="2025-01-01", fonte="stooq"):
    s = pd.Series(valori, index=pd.bdate_range(inizio, periods=len(valori)), dtype=float)
    db.salva_prezzi(ticker, s, sostituisci=True, fonte=fonte)
    # «csv»: prezzi nella valuta indicata (EUR), non in quella della borsa del simbolo (AAA senza suffisso = USA)
    db.registra_strumento(ticker, fonte="csv" if fonte == "stooq" else fonte)
    return s


def op(**k):
    base = {"data": date(2025, 1, 1), "ticker": "AAA", "tipo": "acquisto", "quantita": 10, "prezzo": 100,
            "costi": 0, "valuta": "EUR"}
    return o.salva({**base, **k})


def test_prezzo_medio_vendita_e_realizzato():
    prezzi("AAA", [100, 110, 120, 130, 125])
    op(costi=2)                                                       # 10 a 100 + 2 di commissioni
    op(data=date(2025, 1, 2), quantita=10, prezzo=110)                # medio (1002 + 1100) / 20 = 105,1
    op(data=date(2025, 1, 3), tipo="vendita", quantita=5, prezzo=120, costi=1)
    st = o.stato_titoli(o.elenco())["AAA"]
    assert st["quantita"] == pytest.approx(15)
    assert st["costo"] / st["quantita"] == pytest.approx(2102 / 20)
    assert st["realizzato"] == pytest.approx(5 * 120 - 1 - 2102 / 4)
    pos = db.carica_posizioni().set_index("ticker").loc["AAA"]
    assert pos["quantita"] == pytest.approx(15) and pos["prezzo_carico"] == pytest.approx(2102 / 20)
    assert pos["prezzo_attuale"] == 125


def test_non_si_vende_piu_di_quanto_si_possiede():
    op()
    with pytest.raises(o.ErroreOperazione, match="possiedi 10"):
        op(data=date(2025, 1, 2), tipo="vendita", quantita=11)
    assert len(o.elenco()) == 1  # niente salvato
    codice_acq = o.elenco()["uuid"].iloc[0]
    op(data=date(2025, 1, 2), tipo="vendita", quantita=10)
    with pytest.raises(o.ErroreOperazione, match="Non posso eliminarla"):
        o.elimina(codice_acq)
    with pytest.raises(o.ErroreOperazione, match="nel futuro"):
        op(data=date(2999, 1, 1))
    with pytest.raises(o.ErroreOperazione, match="quantità"):
        op(quantita=0)
    with pytest.raises(o.ErroreOperazione, match="importo"):
        op(tipo="dividendo", quantita=None, prezzo=None)


def test_modifica_ed_eliminazione():
    codice = op()
    o.salva({"uuid": codice, "data": date(2025, 1, 1), "ticker": "AAA", "tipo": "acquisto", "quantita": 4,
             "prezzo": 50})
    e = o.elenco()
    assert len(e) == 1 and e["quantita"].iloc[0] == 4
    o.elimina(codice)
    assert len(o.elenco()) == 0
    with db.connessione() as c:  # eliminazione morbida: la riga resta con la data di eliminazione
        assert c.execute("SELECT eliminato FROM operazioni WHERE uuid = ?", (codice,)).fetchone()[0]


def test_valutazione_guadagni_dividendi_e_stop():
    prezzi("AAA", [100, 102, 104, 90, 84])
    op()
    op(data=date(2025, 1, 3), tipo="dividendo", quantita=None, prezzo=None, importo=10, costi=2.6)
    o.imposta_titolo("AAA", stop_pct=15)
    v = o.valuta()
    r = v.posizioni.iloc[0]
    assert r["valore_eur"] == 840 and r["guadagno_eur"] == -160 and r["guadagno_pct"] == pytest.approx(-0.16)
    assert r["oggi_eur"] == pytest.approx(-60) and r["peso"] == 1
    assert r["livello_stop"] == pytest.approx(100 * 0.85) and r["codice_stop"] == "stop"  # fisso: dal prezzo medio
    assert r["modo_stop"] == "fisso"
    o.imposta_titolo("AAA", modo_stop="massimo")
    r = o.valuta().posizioni.iloc[0]
    assert r["livello_stop"] == pytest.approx(104 * 0.85) and r["codice_stop"] == "stop"  # stop dal massimo
    o.imposta_titolo("AAA", modo_stop="manuale", prezzo_stop=81)
    r = o.valuta().posizioni.iloc[0]
    assert r["livello_stop"] == pytest.approx(81) and r["codice_stop"] == "vicino"        # ordine scritto a mano
    with pytest.raises(o.ErroreOperazione):
        o.imposta_titolo("AAA", modo_stop="manuale")
    o.imposta_titolo("AAA", modo_stop="massimo")
    assert v.totali["dividendi"] == pytest.approx(7.4)
    assert v.totali["guadagno_totale"] == pytest.approx(840 + 7.4 - 1000)
    o.imposta_titolo("AAA", piano=True)
    assert o.valuta().posizioni.iloc[0]["codice_stop"] == "avviso"  # piano di accumulo: solo avviso
    with pytest.raises(o.ErroreOperazione):
        o.imposta_titolo("AAA", stop_pct=150)


def test_senza_prezzi_usa_l_ultima_operazione():
    op(ticker="NUOVO", prezzo=20)
    v = o.valuta()
    assert v.senza_prezzi == ["NUOVO"] and v.posizioni.iloc[0]["prezzo"] == 20
    assert db.strumento("NUOVO") is not None  # registrato tra gli strumenti per scaricarne i prezzi


def test_valuta_estera_con_cambio_del_giorno():
    prezzi("USA", [100, 100, 110])
    db.registra_strumento("USA", valuta="USD")   # prezzi importati in dollari
    db.salva_serie_macro("FX_USD", pd.Series([1.0, 1.25, 1.1], index=pd.bdate_range("2025-01-01", periods=3)))
    op(ticker="USA", valuta="USD")
    v = o.valuta()
    r = v.posizioni.iloc[0]
    assert r["costo_eur"] == pytest.approx(1000) and r["valore_eur"] == pytest.approx(1100 / 1.1)
    assert v.senza_cambio == []
    op(ticker="GBX", valuta="GBP", data=date(2025, 1, 2))
    assert "GBP" in o.valuta().senza_cambio


def test_serie_valore_e_rendimento_ponderato_per_il_tempo():
    prezzi("AAA", [100, 110, 110, 121, 121])
    op()                                                   # 1000 il primo giorno
    op(data=date(2025, 1, 3), quantita=10, prezzo=110)     # altri 1100: non è guadagno
    s = o.serie_valore()
    assert s["valore"].tolist() == pytest.approx([1000, 1100, 2200, 2420, 2420])
    assert s["versato"].iloc[-1] == pytest.approx(2100)
    assert s["guadagno"].iloc[-1] == pytest.approx(320)
    # +10% e poi +10%: indice 121 anche se a metà sono stati aggiunti soldi
    assert s["indice"].iloc[-1] == pytest.approx(121)
    op(data=date(2025, 1, 6), tipo="vendita", quantita=20, prezzo=121)
    s = o.serie_valore()
    assert s["valore"].iloc[-1] == 0 and s["guadagno"].iloc[-1] == pytest.approx(320)


def test_ripartizione_e_categorie():
    prezzi("ETF1", [10, 10])
    prezzi("AZ1", [30, 30])
    db.registra_strumento("ETF1", tipo="ETP")
    db.registra_strumento("AZ1", tipo="Common Stock")
    op(ticker="ETF1", quantita=70, prezzo=10)
    op(ticker="AZ1", quantita=10, prezzo=30)
    r = o.ripartizione(o.valuta().posizioni, "categoria")
    assert r["etichetta"].tolist() == ["ETF e fondi", "Azioni"] and r["peso"].tolist() == pytest.approx([0.7, 0.3])
    assert o.categoria("ETC materie prime") == "Materie prime" and o.categoria(None, "BTP Italia") == "Obbligazioni"
    assert o.categoria("") == "Altro"


def test_importazione_da_file(tmp_path):
    f = tmp_path / "ops.csv"
    f.write_text(
        "Date;Type;Symbol;Quantity;Price;Fees;Taxes;Currency;Notes\n"
        "15/01/2025;Buy;aaa;10;100,50;1,00;;EUR;\n"
        "20/03/2025;dividend;AAA;;;;0,52;EUR;cedola\n"
        "2025-04-01;sell;AAA;-4;120;1;;EUR;\n"
        "boh;buy;AAA;1;1;;;EUR;\n"
        "02/04/2025;regalo;AAA;1;1;;;EUR;\n", encoding="utf-8")
    letto = o.leggi_file(f)
    assert len(letto.righe) == 2  # il dividendo senza importo (solo tasse) è un errore
    assert any("Riga 5" in e and "data" in e for e in letto.errori)
    assert any("Riga 6" in e and "regalo" in e for e in letto.errori)
    assert any("Riga 3" in e for e in letto.errori)
    assert {r["tipo"] for r in letto.righe} == {"acquisto", "vendita"}
    assert next(r for r in letto.righe if r["tipo"] == "vendita")["quantita"] == 4
    esito = o.importa(letto.righe)
    assert esito == {"aggiunte": 2, "gia_presenti": 0, "eliminate": 0}
    assert o.importa(letto.righe) == {"aggiunte": 0, "gia_presenti": 2, "eliminate": 0}  # reimportare non duplica
    assert o.stato_titoli(o.elenco())["AAA"]["quantita"] == 6
    modello = tmp_path / "modello.csv"
    modello.write_text(o.MODELLO_CSV, encoding="utf-8")
    assert len(o.leggi_file(modello).righe) == 3 and not o.leggi_file(modello).errori
    with pytest.raises(o.ErroreOperazione, match="mancano le colonne"):
        bad = tmp_path / "bad.csv"
        bad.write_text("a;b\n1;2\n", encoding="utf-8")
        o.leggi_file(bad)


def test_importazione_tutto_o_niente(tmp_path):
    f = tmp_path / "ops.csv"
    f.write_text("data;tipo;simbolo;quantita;prezzo\n01/02/2025;acquisto;BBB;5;10\n02/02/2025;vendita;BBB;9;10\n",
                 encoding="utf-8")
    with pytest.raises(o.ErroreOperazione, match="possiedi 5"):
        o.importa(o.leggi_file(f).righe)
    assert len(o.elenco()) == 0


def test_dati_dimostrativi_si_creano_e_si_tolgono_senza_toccare_i_veri():
    prezzi("VERO", [10, 11])
    op(ticker="VERO", prezzo=10)
    esito = o.crea_demo(oggi=date(2026, 11, 25))
    assert esito["strumenti"] == 5 and o.ha_demo()
    v = o.valuta()
    demo = v.posizioni[v.posizioni["demo"]]
    assert len(demo) == 5 and v.totali["demo"]
    assert demo.set_index("ticker").loc["DEMO.MONDO", "piano"]
    assert v.totali["dividendi"] > 0 and v.totali["realizzato"] != 0
    assert all(db.strumento(t)["fonte"] == "demo" for t in o.DEMO_TICKER)
    with pytest.raises(o.ErroreOperazione, match="ci sono già"):
        o.crea_demo()
    s = o.serie_valore()
    assert s["guadagno"].iloc[-1] == pytest.approx(v.totali["guadagno_totale"], rel=1e-6)
    o.elimina_demo()
    assert not o.ha_demo()
    assert o.valuta().posizioni["ticker"].tolist() == ["VERO"]
    assert db.strumento("DEMO.MONDO") is None and len(db.carica_prezzi("DEMO.MONDO")) == 0
    assert db.carica_posizioni()["ticker"].tolist() == ["VERO"]


def test_aggiornamento_salta_gli_strumenti_dimostrativi(monkeypatch):
    from finanza import dati
    o.crea_demo()
    chiamati = []
    monkeypatch.setattr(dati, "aggiorna_cache", lambda t, **k: chiamati.append(t) or {"ticker": t, "stato": "ok"})
    monkeypatch.setattr(dati, "verifica_incrociata", lambda *a, **k: None)
    dati.aggiorna_tutti()
    assert not set(chiamati) & set(o.DEMO_TICKER)


def test_migrazione_converte_le_posizioni_esistenti(tmp_path):
    vecchio = tmp_path / "vecchio.db"
    with db.connessione(vecchio) as c:
        pass
    with closing(sqlite3.connect(vecchio)) as c, c:  # simula un archivio v5 con una posizione e senza operazioni
        c.execute("DROP TABLE operazioni")
        c.execute("PRAGMA user_version = 5")
        c.execute("INSERT INTO posizioni (ticker, tipo, valuta, quantita, prezzo_carico, stop_pct, uuid, creato, "
                  "modificato) VALUES ('ENI.MI', 'Azione', 'EUR', 10, 12.5, 15, 'x', '2024-05-02T10:00:00', "
                  "'2024-05-02T10:00:00')")
    db.dimentica_preparazione()
    e = o.elenco(vecchio)
    assert len(e) == 1 and e.iloc[0]["tipo"] == "iniziale" and e.iloc[0]["data"] == date(2024, 5, 2)
    assert e.iloc[0]["quantita"] == 10 and e.iloc[0]["prezzo"] == 12.5
    assert any(p.name.startswith("vecchio-prima-della-v") for p in tmp_path.iterdir())


def test_velocita(benchmark=None):
    o.crea_demo()
    import time
    t = time.perf_counter()
    o.valuta()
    o.serie_valore()
    assert time.perf_counter() - t < 2
    assert np.isfinite(o.serie_valore()["indice"]).all()

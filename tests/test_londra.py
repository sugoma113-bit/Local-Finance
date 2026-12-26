"""Titoli di Londra: valuta dei prezzi da confermare in Mercati e importazione da file in pence."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from finanza import dati, db, mercato


def _brevi(ticker, valori, fonte="stooq"):
    s = pd.Series(valori, index=pd.date_range(end=pd.Timestamp(date.today() - timedelta(days=1)),
                                              periods=len(valori)), dtype=float)
    mercato.salva_quotazioni(ticker, s, fonte)


def test_preferito_di_londra_senza_yahoo_valuta_da_confermare():
    mercato.aggiungi_preferito("BP.L", "BP", "Azione", "BP.L")
    _brevi("BP.L", [450.0, 452.0])
    r = mercato.riga("BP.L")
    assert r["valuta_da_confermare"] and r["valuta"] == "" and r["prezzo"] == 452.0
    # scelgo «pence»: i prezzi salvati diventano sterline, una volta sola
    mercato.imposta_unita_londra("BP.L", "GBX")
    r = mercato.riga("BP.L")
    assert not r.get("valuta_da_confermare") and r["valuta"] == "GBP" and r["prezzo"] == pytest.approx(4.52)
    mercato.imposta_unita_londra("BP.L", "GBX")              # di nuovo la stessa: niente doppia divisione
    assert mercato.riga("BP.L")["prezzo"] == pytest.approx(4.52)
    # torno indietro: si rimoltiplica
    mercato.imposta_unita_londra("BP.L", None)
    r = mercato.riga("BP.L")
    assert r["prezzo"] == pytest.approx(452.0) and r["valuta_da_confermare"]


def test_etf_di_londra_in_dollari():
    _brevi("IWDA.L", [100.0, 101.0])
    mercato.imposta_unita_londra("IWDA.L", "USD")
    r = mercato.riga("IWDA.L")
    assert r["valuta"] == "USD" and r["prezzo"] == 101.0 and not r.get("valuta_da_confermare")


def test_con_yahoo_la_valuta_si_sa():
    _brevi("SHEL.L", [27.0, 27.5], fonte="yahoo")
    r = mercato.riga("SHEL.L")
    assert r["valuta"] == "GBP" and not r.get("valuta_da_confermare")


def test_scarichi_dopo_la_scelta_seguono_la_scelta(monkeypatch):
    giorni = pd.bdate_range(end=pd.Timestamp(date.today() - timedelta(days=3)), periods=10)
    monkeypatch.setitem(dati.SCARICATORI, "stooq", lambda t, i, p=None: pd.Series(450.0 + np.arange(10), index=giorni))
    db.imposta_unita_londra("BP.L", "GBX")
    df = dati._scarica("stooq", "BP.L", date.today() - timedelta(days=30), date.today(), None)
    assert df["chiusura"].iloc[-1] == pytest.approx(4.59) and df.attrs["valuta"] == "GBP"
    db.imposta_unita_londra("BP.L", "USD")
    df = dati._scarica("stooq", "BP.L", date.today() - timedelta(days=30), date.today(), None)
    assert df["chiusura"].iloc[-1] == 459.0 and df.attrs["valuta"] == "USD"


def test_importazione_da_file_in_pence(tmp_path):
    f = tmp_path / "bp.csv"
    f.write_text("Data;Chiusura\n2026-12-01;450,00\n2026-12-02;452,00\n", encoding="utf-8")
    esito = dati.importa_csv_prezzi("BP.L", str(f), nome="BP", valuta="GBX")
    assert esito["ticker"] == "BP.L"
    s = db.carica_prezzi("BP.L")
    assert s.iloc[-1] == pytest.approx(4.52)
    info = db.strumento("BP.L")
    assert info["valuta"] == "GBP" and info["valuta_fonte"] == "GBP"


def test_dialogo_importa_propone_pence(qtbot, tmp_path):
    from localfinance.pagina_dati import DialogoImporta
    serie = pd.Series([450.0, 452.0], index=pd.to_datetime(["2026-12-01", "2026-12-02"]))
    f = tmp_path / "BP.L.csv"
    f.write_text("x", encoding="utf-8")
    d = DialogoImporta(None, f, serie)
    qtbot.addWidget(d)
    d.campo_simbolo.setText("BP.L")
    assert d.valuta() == "GBX" and "pence" in d.nota_pence.text()
    d.campo_valuta.setCurrentIndex(d.campo_valuta.findData("GBP"))   # l'utente sa che sono sterline
    assert d.valuta() == "GBP"
    d.campo_simbolo.setText("VWCE.DE")
    assert d.nota_pence.text() == ""


def test_menu_della_riga_di_londra(qtbot):
    from localfinance.lista_titoli import ListaTitoli
    mercato.aggiungi_preferito("BP.L", "BP", "Azione", "BP.L")
    _brevi("BP.L", [450.0, 452.0])
    lista = ListaTitoli("vuoto")
    qtbot.addWidget(lista)
    lista.mostra([mercato.riga("BP.L")])
    riga = lista.findChildren(__import__("localfinance.lista_titoli", fromlist=["RigaTitolo"]).RigaTitolo)[0]
    assert "?" in riga.prezzo.text() and "valuta da confermare" in riga.sotto.testo_pieno()
    scelte = []
    lista.valutaLondra.connect(lambda t, u: scelte.append((t, u)))
    riga.valutaLondra.emit("BP.L", "GBX")
    assert scelte == [("BP.L", "GBX")]

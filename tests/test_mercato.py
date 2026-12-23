"""Mercati «Per te»: titoli principali, preferiti, quotazioni recenti e i più mossi."""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from finanza import dati, mercato
from finanza.fonti import simboli


def _serie(inizio=100.0, passi=(1, 1, 1, 1, 1, 2), fine="2026-12-04"):
    idx = pd.bdate_range(end=fine, periods=len(passi))
    v = [inizio]
    for p in passi[1:]:
        v.append(v[-1] * p)
    return pd.Series(v, index=idx, dtype=float)


def test_principali_hanno_codici_validi():
    assert len(mercato.PRINCIPALI) >= 40
    assert len({t.ticker for t in mercato.PRINCIPALI}) == len(mercato.PRINCIPALI)
    for t in mercato.PRINCIPALI:
        assert simboli.isin_valido(t.isin), t
        assert simboli.mercato(t.ticker) is not None, t
        assert t.tipo in ("Azione", "ETF") and t.area in mercato.AREE


def test_preferiti_aggiungi_togli_e_stellina():
    assert mercato.preferiti() == []
    assert mercato.aggiungi_preferito("AAPL")
    assert not mercato.aggiungi_preferito("aapl")                     # niente doppioni
    p = mercato.preferiti()[0]
    assert p["ticker"] == "AAPL" and p["nome"] == "Apple" and p["tipo"] == "Azione"
    assert mercato.aggiungi_preferito("IE00BK5BQT80", "Vanguard FTSE All-World", "ETF")
    assert mercato.preferiti()[1]["ticker"] is None                    # il simbolo si cerca dopo
    assert mercato.e_preferito("ie00bk5bqt80")
    assert mercato.cambia_preferito("AAPL") is False and not mercato.e_preferito("AAPL")
    assert mercato.cambia_preferito("SAP.DE") is True and mercato.e_preferito("SAP.DE")
    with pytest.raises(ValueError):
        mercato.aggiungi_preferito(" ")


def test_risolvi_preferito_da_isin(monkeypatch):
    mercato.aggiungi_preferito("IE00BK5BQT80", "Vanguard", "ETF")
    monkeypatch.setattr(mercato.aggiornamento, "cerca", lambda isin: [
        {"simbolo": "VWCE.MI", "nome": "Vanguard Ftse All-World", "borsa": "Milano"},
        {"simbolo": "VWCE.DE", "nome": "Vanguard Ftse All-World", "borsa": "Xetra"}])
    monkeypatch.setattr(dati, "catena", lambda t, percorso=None, preferita=None: ["stooq"] if t.endswith(".DE") else [])
    assert mercato.risolvi_preferiti() == []
    assert mercato.preferiti()[0]["ticker"] == "VWCE.DE"           # la prima borsa aggiornabile


def test_quotazioni_variazioni_e_piu_mossi():
    mercato.salva_quotazioni("AAPL", _serie(100, (1, 1, 1, 1, 1, 1.05)))
    mercato.salva_quotazioni("SAP.DE", _serie(50, (1, 1.1, 1, 1, 1, 0.98)))
    mercato.salva_quotazioni("ENI.MI", _serie(10, (1, 1, 1, 1, 1, 1.0)))
    r = mercato.riga("AAPL")
    assert r["prezzo"] == pytest.approx(105) and r["oggi"] == pytest.approx(0.05)
    assert r["settimana"] == pytest.approx(0.05) and r["valuta"] == "USD" and r["nome"] == "Apple"
    s = mercato.riga("SAP.DE")
    assert s["oggi"] == pytest.approx(-0.02) and s["settimana"] == pytest.approx(1.1 * 0.98 - 1)
    righe = mercato.quadro_principali()
    su, giu = mercato.piu_mossi(righe, "oggi")
    assert [x["ticker"] for x in su] == ["AAPL"] and [x["ticker"] for x in giu] == ["SAP.DE"]
    su, giu = mercato.piu_mossi(righe, "settimana")
    assert [x["ticker"] for x in su] == ["SAP.DE", "AAPL"] and giu == []
    vuota = mercato.riga("MSFT")
    assert vuota["prezzo"] is None and vuota["oggi"] is None


def test_scarica_quotazioni_con_la_catena(monkeypatch):
    chiamate = []

    def finto(fonte, ticker, inizio, oggi, percorso):
        chiamate.append(fonte)
        if fonte == "tiingo":
            raise dati.ErroreDati("limite")
        s = _serie(100, (1, 1, 1, 1, 1, 1.01))
        return pd.DataFrame({"chiusura": s})

    monkeypatch.setattr(dati, "catena", lambda t, percorso=None, preferita=None: ["tiingo", "stooq"])
    monkeypatch.setattr(dati, "_scarica", finto)
    e = mercato.scarica_quotazioni("AAPL", oggi=date(2026, 12, 5))
    assert e["stato"] == "ok" and e["fonte"] == "stooq" and chiamate == ["tiingo", "stooq"]
    assert mercato.riga("AAPL")["oggi"] == pytest.approx(0.01)
    monkeypatch.setattr(dati, "catena", lambda t, percorso=None, preferita=None: [])
    assert mercato.scarica_quotazioni("MSFT")["stato"] == "nessuna fonte"


def test_aggiorna_una_volta_al_giorno(monkeypatch):
    monkeypatch.setattr(dati, "catena", lambda t, percorso=None, preferita=None: ["stooq"])
    fatti = []
    monkeypatch.setattr(mercato, "scarica_quotazioni",
                        lambda t, oggi=None, percorso=None, includi_oggi=False: fatti.append(t) or {"ticker": t, "stato": "ok", "nuovi": 3})
    oggi = date(2026, 12, 8)
    assert mercato.serve_aggiornare(oggi)
    esito = mercato.aggiorna(oggi=oggi)
    assert esito["riusciti"] == len(mercato.PRINCIPALI) and len(fatti) == len(mercato.PRINCIPALI)
    assert not mercato.serve_aggiornare(date.today()) or date.today() != oggi
    # «Aggiorna dati» lo fa solo se non è già stato fatto oggi
    from finanza import aggiornamento, macro
    monkeypatch.setattr(macro, "aggiorna", lambda percorso=None: [])
    monkeypatch.setattr(mercato, "serve_aggiornare", lambda oggi=None, percorso=None, **k: False)
    assert aggiornamento.aggiorna_tutto()["mercato"] is None
    monkeypatch.setattr(mercato, "serve_aggiornare", lambda oggi=None, percorso=None, **k: True)
    assert aggiornamento.aggiorna_tutto()["mercato"]["riusciti"] == len(mercato.PRINCIPALI)


# ------------------------------------------------------------------ interfaccia

def _finestra(qtbot, tmp_path):
    from localfinance.finestra import FinestraPrincipale
    from localfinance.preferenze import Preferenze

    f = FinestraPrincipale(Preferenze(str(tmp_path / "p.ini")), controllo_connessione=False,
                           copie_automatiche=False, controllo_aggiornamenti=False)
    qtbot.addWidget(f)
    return f


def test_pagina_per_te(qtbot, tmp_path, monkeypatch):
    mercato.salva_quotazioni("AAPL", _serie(100, (1, 1, 1, 1, 1, 1.05)))
    mercato.salva_quotazioni("SAP.DE", _serie(50, (1, 1, 1, 1, 1, 0.97)))
    f = _finestra(qtbot, tmp_path)
    pm = f.pagina_mercati
    assert pm.scheda == "home"
    assert [r.r["ticker"] for r in pm.lista_salita.righe] == ["AAPL"]
    assert [r.r["ticker"] for r in pm.lista_discesa.righe] == ["SAP.DE"]
    assert pm.lista_salita.righe[0].variazione.text() == "+5,00%"
    assert len(pm.lista_principali.righe) == 10 and pm.pulsante_tutti.text() == f"Mostra tutti ({len(mercato.PRINCIPALI)})"
    pm.pulsante_tutti.click()
    assert len(pm.lista_principali.righe) == len(mercato.PRINCIPALI)
    pm.scegli_tipo("ETF")
    assert all(r.r["tipo"] == "ETF" for r in pm.lista_principali.righe)
    pm.scegli_area("Italia")
    assert pm.lista_principali.righe == [] or all(r.r["area"] == "Italia" for r in pm.lista_principali.righe)
    pm.scegli_tipo("tutti")
    assert {r.r["area"] for r in pm.lista_principali.righe} == {"Italia"}
    # stellina: entra nei preferiti e la finestra ne prepara i prezzi
    preparati = []
    monkeypatch.setattr(f, "prepara_preferito", lambda codice: preparati.append(codice))
    pm.preferitoAggiunto.disconnect()
    pm.preferitoAggiunto.connect(f.prepara_preferito)
    pm.scegli_area("tutte")
    riga_aapl = next(r for r in pm.lista_principali.righe if r.r["ticker"] == "AAPL")
    riga_aapl.pulsante_stella.click()
    assert mercato.e_preferito("AAPL") and preparati == ["AAPL"]
    assert [r.r["ticker"] for r in pm.lista_preferiti.righe] == ["AAPL"]
    assert pm.lista_preferiti.righe[0].pulsante_stella.text() == "★"
    # clic sulla riga: si apre in Analisi
    aperti = []
    pm.analizzaStrumento.disconnect()
    pm.analizzaStrumento.connect(aperti.append)
    from PySide6.QtCore import Qt
    qtbot.mouseClick(pm.lista_preferiti.righe[0], Qt.MouseButton.LeftButton)
    assert aperti == ["AAPL"]
    pm.lista_preferiti.righe[0].pulsante_stella.click()
    assert not mercato.e_preferito("AAPL") and pm.lista_preferiti.righe == []


def test_stato_prezzi_senza_fonti(qtbot, tmp_path):
    f = _finestra(qtbot, tmp_path)
    pm = f.pagina_mercati
    pm.scegli_scheda("home")
    assert not pm.riquadro_fonti.isHidden() and "Yahoo Finance" in pm.testo_fonti.text()
    assert not pm.pulsante_yahoo.isHidden()


def test_titoli_dall_estratto_trade_republic(tmp_path):
    from finanza import estratti
    from localfinance.esempi_estratti import crea_esempi

    file = {p.name: p for p in crea_esempi(tmp_path)}
    tr = estratti.leggi(next(p for n, p in file.items() if n.endswith(".csv") and "Trade" in n))
    titoli = estratti.titoli_investiti(tr)
    assert titoli == [{"isin": "IE00BK5BQT80", "nome": "Vanguard FTSE All-World"}]
    # dal testo (PDF e altri formati): l'ISIN nella descrizione
    righe = [estratti.Riga(date(2026, 11, 3), -10000, "Buy trade IE00B4L5Y983 iShares Core MSCI World, quantity: 1",
                           investimento=True),
             estratti.Riga(date(2026, 11, 4), -500, "Pagamento IE00B4L5Y983", investimento=False),
             estratti.Riga(date(2026, 11, 5), -100, "Buy trade XX0000000000 nulla", investimento=True)]
    l = estratti.Lettura("trade_republic", "PDF", righe)
    assert estratti.titoli_investiti(l) == [{"isin": "IE00B4L5Y983", "nome": "iShares Core MSCI World"}]


def test_bilancio_propone_i_preferiti(qtbot, tmp_path, monkeypatch):
    from finanza import estratti

    f = _finestra(qtbot, tmp_path)
    pb = f.pagina_bilancio
    preparati = []
    monkeypatch.setattr(f, "prepara_preferito", lambda codice="": preparati.append(codice))
    pb.preferitoAggiunto.disconnect()
    pb.preferitoAggiunto.connect(f.prepara_preferito)
    riga = estratti.Riga(date(2026, 11, 3), -10000, "acquisto", investimento=True, isin="IE00BK5BQT80",
                         titolo="Vanguard FTSE All-World")
    lettura = estratti.Lettura("trade_republic", "CSV", [riga])
    domande = []
    monkeypatch.setattr(pb.dialoghi, "conferma", lambda *a, **k: domande.append(a[2]) or True)
    assert pb.proponi_preferiti(lettura) == ["IE00BK5BQT80"]
    assert "Vanguard FTSE All-World" in domande[0] and preparati == ["IE00BK5BQT80"]
    assert mercato.e_preferito("IE00BK5BQT80")
    assert pb.proponi_preferiti(lettura) == [] and len(domande) == 1    # già nei preferiti: non richiede


def test_prepara_preferiti(monkeypatch):
    mercato.aggiungi_preferito("AAPL")
    mercato.aggiungi_preferito("IE00BK5BQT80", "Vanguard", "ETF")
    monkeypatch.setattr(mercato, "_miglior_quotazione", lambda isin, percorso=None: {"simbolo": "VWCE.DE", "nome": ""})
    scaricati = []
    monkeypatch.setattr(mercato, "scarica_quotazioni",
                        lambda t, oggi=None, percorso=None, includi_oggi=False: scaricati.append(t) or {"ticker": t, "stato": "ok"})
    esito = mercato.prepara_preferiti()
    assert sorted(scaricati) == ["AAPL", "VWCE.DE"] and esito["problemi"] == []


def test_quotazioni_in_sottofondo_una_volta_al_giorno(qtbot, tmp_path, monkeypatch, quotazioni_automatiche):
    monkeypatch.setattr(dati, "catena", lambda t, percorso=None, preferita=None: ["stooq"])
    chiamate = []
    monkeypatch.setattr(mercato, "aggiorna", lambda percorso=None, avanzamento=None, annullato=None, oggi=None, **k:
                        chiamate.append(1) or {"riusciti": 0})
    f = _finestra(qtbot, tmp_path)
    lavoro = f.aggiorna_quotazioni_se_serve()
    assert lavoro is not None
    qtbot.waitUntil(lavoro.isFinished, timeout=5000)
    qtbot.waitUntil(lambda: f._quotazioni is None, timeout=5000)
    assert chiamate == [1]
    monkeypatch.setattr(mercato, "serve_aggiornare", lambda oggi=None, percorso=None, **k: False)
    assert f.aggiorna_quotazioni_se_serve() is None              # già fatto oggi

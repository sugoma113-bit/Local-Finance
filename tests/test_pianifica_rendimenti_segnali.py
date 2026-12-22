"""Tappa D: Pianifica prudente, calcolatore coerente, rendimenti chiari (XIRR, YTD), segnali severi."""

from datetime import date

import numpy as np
import pandas as pd
import pytest

from finanza import db, grafici, indicatori
from finanza import operazioni as o
from finanza import pianifica as pf
from finanza import segnali as s


def test_rendimento_prudente_per_tipo():
    db.registra_strumento("VWCE.DE", nome="Vanguard FTSE All-World UCITS ETF", tipo="ETF", fonte="stooq")
    db.registra_strumento("IBGL.DE", nome="iShares Euro Govt Bond", tipo="ETF obbligazionario", fonte="stooq")
    assert pf.rendimento_prudente("VWCE.DE")[0] == 5.0
    assert pf.rendimento_prudente("IBGL.DE")[0] == 2.5
    assert pf.rendimento_prudente(None)[0] == 5.0


def test_passato_con_storia_lunga_e_tetto():
    giorni = pd.bdate_range("2018-01-01", periods=252 * 5)
    salita = pd.Series(100 * 1.4 ** (np.arange(len(giorni)) / 252), index=giorni)   # +40% l'anno
    db.salva_prezzi("BOOM.DE", salita, sostituisci=True, fonte="csv")
    db.registra_strumento("BOOM.DE", fonte="csv")
    r = pf.simula("BOOM.DE", 0, 200, 10, n_percorsi=200)
    assert r["limitato"] and r["rendimento_usato"] == pytest.approx(0.12, abs=0.005)   # non +40%
    assert any("limitato al 12%" in f for f in r["frasi"])


def test_netto_stimato():
    assert pf.netto_stimato(100_000, 50_000, 10) == pytest.approx(100_000 - 13_000 - 0.002 * 10 * 75_000)
    assert pf.netto_stimato(40_000, 50_000, 10) == pytest.approx(40_000 - 0.002 * 10 * 45_000)   # niente tasse


def test_calcolatore_obiettivo_gia_raggiunto_e_anni(qtbot):
    from localfinance.pagina_pianifica import PaginaPianifica
    from localfinance.preferenze import Preferenze
    p = PaginaPianifica(Preferenze())
    qtbot.addWidget(p)
    p.domanda.setCurrentIndex(p.domanda.findData("versamento"))
    p.p_capitale.setValue(100_000)
    p.p_obiettivo.setValue(50_000)
    p.p_anni.setValue(10)
    p.p_rendimento.setValue(5)
    assert p.n_piano.text() == "Niente da versare" and "senza versare nulla" in p.s_piano.text()
    assert not p.n_piano_guadagno.text().startswith("-") and "−" not in p.n_piano_guadagno.text()
    # «In quanto tempo»: soldi versati e guadagno con i mesi esatti, non con gli anni arrotondati per eccesso
    p.domanda.setCurrentIndex(p.domanda.findData("anni"))
    p.p_capitale.setValue(1000)
    p.p_versamento.setValue(150)
    p.p_obiettivo.setValue(20_000)
    mesi = round(pf.anni_per_obiettivo(1000, 150, 20_000, 5) * 12)
    assert p.n_piano_versato.text().replace(".", "").startswith(str(1000 + 150 * mesi))
    # nessuna risposta: gli altri riquadri si svuotano
    p.p_rendimento.setValue(-10)
    p.p_versamento.setValue(0)
    assert p.n_piano_versato.text() == "—" and p.n_piano_guadagno.text() == "—"


def test_da_inizio_anno_dal_31_dicembre():
    s_ = pd.Series([100, 110, 111], index=pd.to_datetime(["2025-12-31", "2026-01-02", "2026-01-05"]))
    analisi = grafici.numeri_chiave(s_, date(2026, 1, 1), date(2026, 1, 5), "YTD")["rendimento"]
    assert analisi == pytest.approx(0.11) == indicatori.rendimenti_periodi(s_)["YTD"]


def test_rendimento_personale_xirr():
    assert o.xirr([(date(2020, 1, 1), -1000), (date(2021, 12, 31), 1210)]) == pytest.approx(0.10, abs=0.001)
    assert o.xirr([(date(2020, 1, 1), -1000), (date(2020, 6, 1), 1100)]) is None    # meno di un anno
    giorni = pd.bdate_range("2023-01-02", "2025-01-02")
    db.salva_prezzi("ETF.DE", pd.Series(np.linspace(100, 121, len(giorni)), index=giorni), sostituisci=True,
                    fonte="csv")
    db.registra_strumento("ETF.DE", fonte="csv")
    o.salva({"data": date(2023, 1, 2), "ticker": "ETF.DE", "tipo": "acquisto", "quantita": 10, "prezzo": 100})
    r = o.rendimento_personale(oggi=date(2025, 1, 2))
    assert r == pytest.approx(0.10, abs=0.002)


def test_segnali_severi_e_panoramica(monkeypatch):
    from finanza import panoramica
    rumore = s.statistiche(np.r_[np.full(30, 0.01), np.full(20, -0.01)], np.r_[np.full(50, 0.01), np.full(50, -0.01)],
                           orizzonte=20)
    assert not rumore["oltre_il_caso"] and not rumore["utile"]        # +10 punti su 50 casi sovrapposti: caso
    attivi = [{"nome": "A", "direzione": 1, "giorni_fa": 0, "propri": {"utile": False, "vantaggio": 0.2}},
              {"nome": "B", "direzione": -1, "giorni_fa": 1, "propri": {"utile": True, "vantaggio": -0.15}},
              {"nome": "C", "direzione": 1, "giorni_fa": 1, "propri": {"utile": True, "vantaggio": -0.4}}]
    monkeypatch.setattr(panoramica.motore_segnali, "analizza", lambda *a, **k: {"attivi": attivi})
    panoramica._CACHE_SEGNALI.clear()
    assert [a["nome"] for a in panoramica._segnali_attivi("XYZ")] == ["B"]   # C: «compra» seguito da cali, fuori


def test_casi_indipendenti_dalle_date_vere():
    chiusure = pd.Series(np.arange(1, 1001, dtype=float), index=pd.bdate_range("2020-01-01", periods=1000))
    rari = chiusure.index[::50][:15]                           # casi lontani: tutti indipendenti
    assert s.casi_indipendenti(chiusure, rari, 20) == 15
    fitti = chiusure.index[100:200:5]                          # ogni 5 giorni con orizzonte 20: un quarto
    assert s.casi_indipendenti(chiusure, fitti, 20) == pytest.approx(1 + 19 * 0.25)


def test_futuro_con_poca_storia_resta_vicino_al_rendimento_scelto():
    giorni = pd.bdate_range("2026-08-01", periods=70)
    salto = pd.Series(100 * 1.01 ** np.arange(70), index=giorni)     # +1% al giorno per 3 mesi
    db.salva_prezzi("BOOM.DE", salto, sostituisci=True, fonte="csv")
    db.registra_strumento("BOOM.DE", fonte="csv")
    r = pf.simula("BOOM.DE", 0, 200, 10, rendimento_annuo=0.05, n_percorsi=1000)
    fisso = pf.valore_finale(0, 200, 10, 5)
    assert abs(r["statistiche"]["mediana"] / fisso - 1) < 0.15
    assert any("meno di un anno" in f for f in r["frasi"])

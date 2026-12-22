"""Tasse e commissioni (regole nel tempo, rendimento netto) e valore sotto il cursore nei grafici."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from finanza import fiscale
from finanza.fiscale import Regola

# ------------------------------------------------------------------ calcoli

def test_regola_al_e_commissione():
    regole = [Regola(dal=date(2014, 7, 1)), Regola(dal=date(2027, 1, 1), plusvalenze=0.33, commissione_fissa=2)]
    assert fiscale.regola_al(regole, date(2026, 12, 31)).plusvalenze == 0.26
    assert fiscale.regola_al(regole, date(2027, 1, 1)).plusvalenze == 0.33
    assert fiscale.regola_al(regole, date(2000, 1, 1)).dal == date(2014, 7, 1)  # prima della prima: la prima
    r = Regola(dal=date(2020, 1, 1), commissione_fissa=0, commissione_percentuale=0.001, commissione_minima=5)
    assert r.commissione(1000) == 5 and r.commissione(10000) == pytest.approx(10)
    assert Regola(dal=date(2020, 1, 1)).aliquota(True) == 0.125


def test_bollo_su_un_anno_e_con_cambio_di_aliquota():
    base = [Regola(dal=date(2014, 7, 1))]
    assert fiscale.bollo(base, date(2025, 1, 1), date(2026, 1, 1), 1000, 1000) == pytest.approx(2.0)
    assert fiscale.bollo(base, date(2025, 1, 1), date(2025, 1, 1), 1000, 1000) == 0
    due = base + [Regola(dal=date(2025, 7, 2), bollo_annuo=0.004)]
    b = fiscale.bollo(due, date(2025, 1, 1), date(2026, 1, 1), 1000, 1000)
    assert b == pytest.approx(1000 * (0.002 * 182 + 0.004 * 183) / 365)


def test_netto_periodo_guadagno():
    r = fiscale.netto_periodo(100, 120, date(2025, 1, 1), date(2026, 1, 1), 1000, [Regola(dal=date(2014, 7, 1))])
    investito = 999
    valore = investito * 1.2                       # 1198,8
    bollo = 0.002 * (investito + valore) / 2       # valore medio per un anno
    guadagno = valore - 1 - 1000                   # commissione di vendita; costo con quella di acquisto
    tassa = 0.26 * guadagno
    assert r["lordo"] == pytest.approx(0.2)
    assert r["commissioni"] == 2 and r["bollo"] == pytest.approx(bollo) and r["tassa"] == pytest.approx(tassa)
    assert r["finale"] == pytest.approx(valore - 1 - tassa - bollo)
    assert r["netto"] == pytest.approx(r["finale"] / 1000 - 1) and 0 < r["netto"] < 0.2


def test_netto_periodo_perdita_senza_tassa_e_aliquota_alla_vendita():
    regole = [Regola(dal=date(2014, 7, 1)), Regola(dal=date(2026, 6, 1), plusvalenze=0.30)]
    perdita = fiscale.netto_periodo(100, 80, date(2025, 1, 1), date(2025, 12, 31), 1000, regole)
    assert perdita["tassa"] == 0 and perdita["netto"] < -0.2
    g = fiscale.netto_periodo(100, 150, date(2025, 1, 1), date(2026, 7, 1), 1000, regole)
    assert g["aliquota"] == 0.30  # vale la regola del giorno di vendita
    stato = fiscale.netto_periodo(100, 150, date(2025, 1, 1), date(2026, 7, 1), 1000, regole, titoli_stato=True)
    assert stato["aliquota"] == 0.125 and stato["netto"] > g["netto"]
    with pytest.raises(ValueError):
        fiscale.netto_periodo(0, 150, date(2025, 1, 1), date(2026, 7, 1), 1000, regole)


def test_netto_se_vendessi():
    r = fiscale.netto_se_vendessi(1500, 1000, [Regola(dal=date(2014, 7, 1))], date(2026, 12, 5))
    assert r["commissione"] == 1 and r["tassa"] == pytest.approx(0.26 * 499)
    assert r["guadagno_netto"] == pytest.approx(499 * 0.74) and r["netto_pct"] == pytest.approx(499 * 0.74 / 1000)
    p = fiscale.netto_se_vendessi(800, 1000, [Regola(dal=date(2014, 7, 1))], date(2026, 12, 5))
    assert p["tassa"] == 0 and p["guadagno_netto"] == -201


def test_salvataggio_e_controlli():
    regole = [Regola(dal=date(2027, 1, 1), plusvalenze=0.3), Regola(dal=date(2014, 7, 1))]
    testo = fiscale.a_testo(regole)
    tornate = fiscale.da_testo(testo)
    assert [r.dal for r in tornate] == [date(2014, 7, 1), date(2027, 1, 1)] and tornate[1].plusvalenze == 0.3
    assert fiscale.da_testo("") == list(fiscale.PREDEFINITE)
    assert fiscale.da_testo("non json") == list(fiscale.PREDEFINITE)
    with pytest.raises(fiscale.ErroreRegole, match="stesso giorno"):
        fiscale.controlla([Regola(dal=date(2020, 1, 1)), Regola(dal=date(2020, 1, 1))])
    with pytest.raises(fiscale.ErroreRegole, match="plusvalenze"):
        fiscale.controlla([Regola(dal=date(2020, 1, 1), plusvalenze=1.5)])
    with pytest.raises(fiscale.ErroreRegole, match="negative"):
        fiscale.controlla([Regola(dal=date(2020, 1, 1), commissione_fissa=-1)])
    with pytest.raises(fiscale.ErroreRegole, match="almeno una"):
        fiscale.controlla([])


def test_preferenze(tmp_path):
    from localfinance.preferenze import Preferenze

    p = Preferenze(str(tmp_path / "p.ini"))
    assert p.regole_fiscali == list(fiscale.PREDEFINITE) and p.capitale_ipotetico == 1000
    p.regole_fiscali = [Regola(dal=date(2014, 7, 1), commissione_fissa=2)]
    p.capitale_ipotetico = 5000
    p.salva()
    q = Preferenze(str(tmp_path / "p.ini"))
    assert q.regole_fiscali[0].commissione_fissa == 2 and q.capitale_ipotetico == 5000


# ------------------------------------------------------------------ interfaccia

def test_riquadro_tasse(qtbot, tmp_path):
    from localfinance.preferenze import Preferenze
    from localfinance.tasse_widget import RiquadroTasse

    p = Preferenze(str(tmp_path / "p.ini"))
    w = RiquadroTasse(p)
    qtbot.addWidget(w)
    assert w.tabella.rowCount() == 1 and w.tabella.item(0, 1).text() == "26,00"
    w.aggiungi_regola()
    assert w.tabella.rowCount() == 2 and w.tabella.item(1, 0).text() == date.today().strftime("%d/%m/%Y")
    w.tabella.item(1, 4).setText("2,50")
    w.tabella.item(1, 1).setText("33")
    emessi = []
    w.regoleCambiate.connect(lambda: emessi.append(1))
    assert w.salva_regole() and emessi
    regole = p.regole_fiscali
    assert regole[1].commissione_fissa == 2.5 and regole[1].plusvalenze == pytest.approx(0.33)
    w.tabella.item(1, 1).setText("abc")
    assert not w.salva_regole() and "non è un valore valido" in w.messaggio.text()
    w.tabella.item(1, 1).setText("150")
    assert not w.salva_regole() and "plusvalenze" in w.messaggio.text()
    w.ripristina()
    w.tabella.selectRow(0)
    w.elimina_regola()
    assert "almeno una" in w.messaggio.text()
    w.capitale.setValue(2500)
    assert p.capitale_ipotetico == 2500


def _ohlc(n=300, salita=True):
    idx = pd.bdate_range(end="2026-12-01", periods=n)
    c = pd.Series(np.linspace(100, 150 if salita else 70, n), index=idx)
    return pd.DataFrame({"apertura": c, "massimo": c + 1, "minimo": c - 1, "chiusura": c, "volume": 1000.0}), c


def test_analisi_mostra_il_netto(qtbot, tmp_path, monkeypatch):
    from finanza import db
    from localfinance.finestra import FinestraPrincipale
    from localfinance.preferenze import Preferenze

    df, c = _ohlc()
    db.registra_strumento("PROVA", nome="Prova", valuta="EUR")
    db.salva_prezzi("PROVA", df)
    f = FinestraPrincipale(Preferenze(str(tmp_path / "p.ini")), controllo_connessione=False,
                           copie_automatiche=False, controllo_aggiornamenti=False)
    qtbot.addWidget(f)
    pa = f.pagina_analisi
    pa.mostra("PROVA")
    r = pa.calcola_netto()
    assert r is not None and 0 < r["netto"] < r["lordo"]
    assert "Netto" in pa.netto_rendimento.text() and "commissioni" in pa.netto_rendimento.toolTip()
    prima = r["netto"]
    pa.titolo_stato.setChecked(True)
    assert pa.calcola_netto()["netto"] > prima and f.preferenze.valore("fiscale/stato/PROVA") == "1"
    # le regole cambiate in Impostazioni si riflettono subito
    f.preferenze.regole_fiscali = [Regola(dal=date(2000, 1, 1), plusvalenze=0.5, titoli_stato=0.5)]
    f.pagina_impostazioni.fiscaleCambiato.emit()
    assert pa.calcola_netto()["aliquota"] == 0.5


def test_portafoglio_netto_con_demo(qtbot, tmp_path):
    from finanza import operazioni
    from localfinance.finestra import FinestraPrincipale
    from localfinance.preferenze import Preferenze

    operazioni.crea_demo()
    f = FinestraPrincipale(Preferenze(str(tmp_path / "p.ini")), controllo_connessione=False,
                           copie_automatiche=False, controllo_aggiornamenti=False)
    qtbot.addWidget(f)
    pp = f.pagina_portafoglio
    pp.aggiorna()
    n = pp.calcola_netto()
    lordo = pp.valutazione.totali["guadagno_aperto"]
    assert n["commissioni"] == pytest.approx(len(pp.valutazione.posizioni))  # 1 € per titolo venduto
    assert n["netto"] == pytest.approx(lordo - n["commissioni"] - n["tasse"])
    assert "Netto delle posizioni aperte se vendessi oggi" in pp.netto_guadagno.text()


def test_mirino_grafico_prezzi(qtbot):
    from localfinance.grafici_widget import GraficoPrezzi, secondi

    df, c = _ohlc()
    g = GraficoPrezzi()
    qtbot.addWidget(g)
    g.resize(800, 400)
    g.imposta("candele", df, c, df.index[100].date(), df.index[-1].date(), medie={50: c.rolling(50).mean()},
              stop=c * 0.85)
    g.show()
    giorno = df.index[200]
    assert g.mirino.mostra_a(secondi([giorno])[0] + 3600, float(c[giorno]))
    testo = g.valore_mostrato()
    assert testo.startswith(f"{giorno:%d/%m/%Y}") and "Chiusura" in testo and "Apertura" in testo
    assert "Variazione +" in testo and "Media 50 giorni" in testo and "Stop" in testo
    assert g.mirino.punto.isVisible() and g.mirino.orizzontale.isVisible()
    g.mirino.nascondi()
    assert g.valore_mostrato() == ""


def test_mirino_grafici_semplici(qtbot):
    from localfinance.grafici_widget import GraficoSemplice, secondi

    df, c = _ohlc()
    s = GraficoSemplice()
    qtbot.addWidget(s)
    s.resize(600, 300)
    s.show()
    s.linee([{"nome": "Prezzo", "date": c.index, "valori": c.values},
             {"nome": "Altro", "date": c.index, "valori": c.values * 2, "asse": "destra"}])
    x = secondi([c.index[50]])[0]
    assert s.mirino.mostra_a(x, float(c.iloc[50]))
    assert s.valore_mostrato().splitlines() == [f"{c.index[50]:%d/%m/%Y}", f"Prezzo: {c.iloc[50]:.2f}".replace(".", ","),
                                                f"Altro: {c.iloc[50] * 2:.2f}".replace(".", ",")]
    s.perdita(c / c.cummax() - 1)
    assert s.mirino.mostra_a(x, 0) and "Dal massimo: 0,0%" in s.valore_mostrato()
    mesi = pd.DataFrame({"entrate": [100.0, 200.0], "uscite": [50.0, 80.0]},
                        index=pd.DatetimeIndex(["2026-10-01", "2026-11-01"]))
    s.barre_mensili(mesi, [("entrate", "Entrate", "#00ff00"), ("uscite", "Uscite", "#ff0000")])
    assert s.mirino.mostra_a(secondi([pd.Timestamp("2026-11-16")])[0], 100)
    assert s.valore_mostrato().splitlines()[0] == "Nov 2026" and "Entrate: 200,00 €" in s.valore_mostrato()
    s.pulisci()
    assert not s.mirino.mostra_a(x, 0)  # niente dati: niente riquadro


def test_riprova_sugli_errori_temporanei(monkeypatch):
    import io
    import urllib.error

    from finanza.fonti import http

    chiamate = []

    class Risposta(io.BytesIO):
        headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class Apri:
        def __init__(self, esiti):
            self.esiti = esiti

        def open(self, richiesta, timeout=None):
            chiamate.append(1)
            e = self.esiti.pop(0)
            if isinstance(e, Exception):
                raise e
            return Risposta(e)

    def errore(codice):
        return urllib.error.HTTPError("http://x", codice, "x", {}, None)

    monkeypatch.setattr(http, "PAUSE_RIPROVA", (0.0, 0.0))
    monkeypatch.setattr(http, "_apri", lambda url, a=Apri([errore(503), TimeoutError(), b"ok"]): a)
    assert http.scarica("http://x") == b"ok" and len(chiamate) == 3
    chiamate.clear()
    monkeypatch.setattr(http, "_apri", lambda url, a=Apri([errore(404)]): a)
    with pytest.raises(http.ErroreFonte):
        http.scarica("http://x")
    assert len(chiamate) == 1  # un 404 non si riprova
    chiamate.clear()
    monkeypatch.setattr(http, "_apri", lambda url, a=Apri([errore(504)] * 3): a)
    with pytest.raises(http.ErroreFonte, match="504") as info:
        http.scarica("http://x")
    assert len(chiamate) == 3 and info.value.temporaneo
    monkeypatch.setattr(http, "_apri", lambda url, a=Apri([TimeoutError()] * 3): a)
    with pytest.raises(http.ErroreFonte, match="in tempo") as info:
        http.scarica("http://x")
    assert info.value.temporaneo and not http.ErroreFonte("x", 404).temporaneo

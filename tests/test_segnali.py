"""Tappa 5: motore dei segnali con prezzi costruiti a mano, niente dati futuri, casi senza doppioni,
statistiche e confronto con un giorno qualsiasi, casi incrociati, impostazioni e interfaccia."""

import time
from datetime import date

import numpy as np
import pandas as pd
import pytest

from finanza import db
from finanza import segnali as s
from localfinance.finestra import FinestraPrincipale
from tests.test_impostazioni import DialoghiFinti


def tabella(chiusure, inizio="2020-01-01", ohlc=None, volumi=None):
    giorni = pd.bdate_range(inizio, periods=len(chiusure))
    c = np.asarray(chiusure, float)
    df = pd.DataFrame({"apertura": np.nan, "massimo": np.nan, "minimo": np.nan, "chiusura": c, "volume": np.nan},
                      index=giorni)
    if ohlc is not None:
        df["apertura"], df["massimo"], df["minimo"] = ohlc
    if volumi is not None:
        df["volume"] = volumi
    return df


def casuale(n=3000, seme=0):
    rng = np.random.default_rng(seme)
    c = 100 * np.exp(np.cumsum(rng.normal(0.0003, 0.012, n)))
    o = np.r_[c[0], c[:-1]] * (1 + rng.normal(0, 0.003, n))
    return tabella(c, "2010-01-04", (o, np.maximum(o, c) * 1.005, np.minimum(o, c) * 0.995), rng.lognormal(10, 0.6, n))


# ------------------------------------------------------- segnali costruiti a mano

def test_prezzo_sopra_e_sotto_la_media_a_200():
    c = [100.0] * 220 + [110.0] * 30 + [90.0] * 30
    df = tabella(c)
    su = s.casi(s.PER_CHIAVE["sopra_200"], df)
    giu = s.casi(s.PER_CHIAVE["sotto_200"], df)
    assert list(su) == [df.index[220]] and list(giu) == [df.index[250]]


def test_incrocio_delle_medie():
    c = list(np.linspace(100, 80, 260)) + list(np.linspace(80, 130, 200))
    df = tabella(c)
    su = s.casi(s.PER_CHIAVE["medie_su"], df)
    assert len(su) == 1
    m50, m200 = df["chiusura"].rolling(50).mean(), df["chiusura"].rolling(200).mean()
    i = df.index.get_loc(su[0])
    assert m50.iloc[i] > m200.iloc[i] and m50.iloc[i - 1] <= m200.iloc[i - 1]


def test_massimi_minimi_resistenza_supporto_calo():
    c = [100.0] * 260 + [101.0] + [100.0] * 20 + [79.0]
    df = tabella(c)
    assert list(s.casi(s.PER_CHIAVE["massimo_anno"], df)) == [df.index[260]]
    assert list(s.casi(s.PER_CHIAVE["resistenza"], df)) == [df.index[260]]
    assert list(s.casi(s.PER_CHIAVE["minimo_anno"], df)) == [df.index[281]]
    assert list(s.casi(s.PER_CHIAVE["calo_20"], df)) == [df.index[281]]


def test_rsi_e_bollinger():
    c = [100.0 + (i % 2) * 0.5 for i in range(60)] + [100 - 2 * k for k in range(1, 12)]
    df = tabella(c)
    rsi = s.casi(s.PER_CHIAVE["rsi_basso"], df)
    boll = s.casi(s.PER_CHIAVE["bollinger_sotto"], df)
    assert len(rsi) == 1 and rsi[0] > df.index[60] and len(boll) == 1 and boll[0] == df.index[60]


def test_candele_e_volumi():
    c = np.array([100, 99, 101, 100, 100, 100.0] + [100.0] * 30)
    o = np.array([100, 100.5, 98.5, 100, 100, 100] + [100.0] * 30)
    df = tabella(c, ohlc=(o, np.maximum(o, c) + 0.2, np.minimum(o, c) - 0.2))
    assert list(s.casi(s.PER_CHIAVE["inghiotte_su"], df)) == [df.index[2]]
    # martello: discesa, poi corpo piccolo in alto e lunga ombra in basso
    c2 = list(np.linspace(110, 100, 15)) + [100.2]
    o2 = list(np.linspace(110.5, 100.5, 15)) + [100.0]
    hi = [max(a, b) + 0.1 for a, b in zip(o2, c2)]
    lo = [min(a, b) - 0.1 for a, b in zip(o2, c2)]
    lo[-1] = 98.0
    hi[-1] = 100.25
    df2 = tabella(c2, ohlc=(np.array(o2), np.array(hi), np.array(lo)))
    assert list(s.casi(s.PER_CHIAVE["martello"], df2)) == [df2.index[-1]]
    v = np.r_[np.full(30, 1000.0), 5000.0, 1000.0]
    c3 = np.r_[np.full(30, 100.0), 103.0, 103.0]
    df3 = tabella(c3, volumi=v)
    assert list(s.casi(s.PER_CHIAVE["volumi_su"], df3)) == [df3.index[30]]
    assert s.casi(s.PER_CHIAVE["volumi_giu"], df3).empty
    # senza candele o volumi questi segnali non si calcolano
    solo_chiusure = tabella(c3)
    assert not s.disponibile(s.PER_CHIAVE["martello"], solo_chiusure)
    assert not s.disponibile(s.PER_CHIAVE["volumi_su"], solo_chiusure)


# ------------------------------------------------------------------ regole

def test_niente_dati_futuri():
    """Un segnale calcolato su tutto lo storico coincide con quello calcolato fermandosi a quel giorno."""
    df = casuale(1500, seme=3)
    for sg in s.SEGNALI:
        tutti = s.giorni_accesi(sg, df)
        for giorno in tutti[-5:]:
            fino_a = df.loc[:giorno]
            assert giorno in s.giorni_accesi(sg, fino_a), sg.chiave


def test_un_segnale_acceso_piu_giorni_conta_una_volta():
    c = [100.0] * 210 + [110.0] * 2 + [99.0] + [111.0] + [98.0] * 2 + [112.0] * 10
    df = tabella(c)
    accesi = s.giorni_accesi(s.PER_CHIAVE["sopra_200"], df)
    assert len(accesi) == 3
    assert list(s.casi(s.PER_CHIAVE["sopra_200"], df)) == [accesi[0], accesi[2]]  # il secondo è troppo vicino


def test_statistiche_e_giorno_qualsiasi():
    c = pd.Series([100, 110, 99, 120, 121, 130.0], index=pd.bdate_range("2025-01-01", periods=6))
    giorni = c.index[[0, 2, 4]]
    r = s.rendimenti_dopo(c, giorni, 1)
    assert r.tolist() == pytest.approx([0.1, 120 / 99 - 1, 130 / 121 - 1])
    assert len(s.rendimenti_dopo(c, c.index[[5]], 1)) == 0  # senza il giorno dopo non è un caso
    st = s.statistiche(np.array([0.1, -0.05, 0.02, 0.03]), np.array([0.01, -0.01, 0.02, -0.02]))
    assert st["casi"] == 4 and st["in_rialzo"] == 0.75 and st["base_in_rialzo"] == 0.5
    assert st["vantaggio"] == pytest.approx(0.25) and st["affidabilita"] == "scarsa"
    assert not st["oltre_il_caso"]  # con 4 casi 25 punti possono essere fortuna
    molti = s.statistiche(np.r_[np.full(80, 0.01), np.full(20, -0.01)], np.r_[np.full(50, 0.01), np.full(50, -0.01)],
                          orizzonte=5)
    assert molti["affidabilita"] == "molto buona" and molti["oltre_il_caso"] and molti["utile"]
    # con un orizzonte di 20 giorni e casi a 5 giorni di distanza i casi si sovrappongono: valgono come 25
    sovrapposti = s.statistiche(np.r_[np.full(80, 0.01), np.full(20, -0.01)],
                                np.r_[np.full(50, 0.01), np.full(50, -0.01)], orizzonte=20)
    assert sovrapposti["casi_indipendenti"] == 25 and not sovrapposti["oltre_il_caso"]
    assert [s.affidabilita(n) for n in (0, 9, 10, 19, 20, 39, 40, 79, 80, 500)] == [
        "scarsa", "scarsa", "bassa", "bassa", "media", "media", "buona", "buona", "molto buona", "molto buona"]
    assert s.affidabilita(80, incrociati=True) == "buona" and s.affidabilita(5, incrociati=True) == "scarsa"


def test_velocita_su_vent_anni():
    df = casuale(5200)
    inizio = time.perf_counter()
    a = s.analizza("X", tabella=df, incrocia=False)
    assert time.perf_counter() - inizio < 5  # in locale ~0,1 s; le macchine di prova (in parallelo) sono più lente
    assert len(a["segnali"]) == len(s.SEGNALI) and all("propri" in v for v in a["segnali"])


# ------------------------------------------------------- archivio e incroci

def _salva(ticker, df, tipo=None):
    db.salva_prezzi(ticker, df, sostituisci=True, fonte="stooq")
    db.registra_strumento(ticker, fonte="stooq", tipo=tipo)


def test_casi_incrociati_con_altri_strumenti_dello_stesso_tipo():
    _salva("A.DE", casuale(700, 1), "ETF")
    _salva("B.DE", casuale(3000, 2), "ETF")
    _salva("C.DE", casuale(3000, 3), "ETF")
    _salva("D", casuale(3000, 4), "Azione")
    assert set(s.gruppo_di("A.DE")) == {"B.DE", "C.DE"}
    a = s.analizza("A.DE")
    v = next(x for x in a["segnali"] if x["chiave"] == "sopra_200")
    assert v["propri"]["casi"] < s.CASI_BUONI and v["incrociati"]["casi"] > v["propri"]["casi"]
    assert set(v["incrociati"]["strumenti"]) <= {"B.DE", "C.DE"}
    st, origine = s.statistiche_da_mostrare(v)
    assert origine == "incrociati" and st is v["incrociati"]
    assert st["affidabilita"] == s.affidabilita(st["casi"], incrociati=True)
    testo = s.frase(v, a["orizzonte"], "A.DE")
    assert "altri strumenti dello stesso tipo" in testo and f"{v['propri']['casi']}" in testo
    senza = s.analizza("A.DE", incrocia=False)
    assert all(x.get("incrociati") is None for x in senza["segnali"])


def test_impostazioni_segnali_spenti_e_orizzonte():
    _salva("B.DE", casuale(1200, 2))
    assert s.orizzonte() == 20 and s.spenti() == set()
    s.imposta_spenti({"rsi_alto", "calma"})
    s.imposta_orizzonte(60)
    a = s.analizza("B.DE")
    assert a["orizzonte"] == 60 and {"rsi_alto", "calma"}.isdisjoint(v["chiave"] for v in a["segnali"])
    s.imposta_orizzonte(7)
    assert s.orizzonte() == 20


def test_attivi_e_riepilogo():
    c = [100.0] * 220 + [110.0] * 3
    _salva("Z.DE", tabella(c))
    a = s.analizza("Z.DE", incrocia=False)
    attivo = next(v for v in a["attivi"] if v["chiave"] == "sopra_200")
    assert attivo["giorni_fa"] == 2 and "al rialzo" in a["riepilogo"]
    assert s.riepilogo([]) == "Nessun segnale comparso negli ultimi 5 giorni di borsa."
    v = {"propri": s.statistiche(np.array([]), np.array([0.01])), "incrociati": None}
    assert "non ci sono casi" in s.frase(v, 20, "Z.DE")


# ----------------------------------------------------------------- interfaccia

@pytest.fixture()
def finestra(qtbot):
    _salva("VWCE.DE", casuale(1500, 5), "ETF")
    _salva("SWDA.L", casuale(1500, 6), "ETF")
    f = FinestraPrincipale(controllo_connessione=False, dialoghi=DialoghiFinti(), copie_automatiche=False)
    qtbot.addWidget(f)
    f.resize(1280, 800)
    f.show()
    f.vai_a("analisi")
    f.pagina_analisi.mostra("VWCE.DE")
    yield f
    f.close()


def test_riquadro_segnali_e_tabella(finestra):
    p = finestra.pagina_analisi
    p.pulsante_dettagli.setChecked(True)
    assert "negli ultimi 5 giorni" in p.riepilogo_segnali.text()
    p.pulsante_tutti_segnali.setChecked(True)
    assert p.tabella_segnali.rowCount() == len(s.SEGNALI)
    nomi = [p.tabella_segnali.item(i, 0).text() for i in range(p.tabella_segnali.rowCount())]
    assert nomi[0].startswith("▲ Media a 50") and any(n.startswith("● ") for n in nomi)
    assert p.tabella_segnali.horizontalHeaderItem(3).text() == "In rialzo dopo 20 g"
    p.scelta_orizzonte.setCurrentIndex(p.scelta_orizzonte.findData(5))
    assert s.orizzonte() == 5 and p.tabella_segnali.horizontalHeaderItem(3).text() == "In rialzo dopo 5 g"


def test_segnali_sul_grafico(finestra):
    p = finestra.pagina_analisi
    p.tipo.setCurrentIndex(p.tipo.findData("candele"))
    p.scegli_periodo("MAX")
    p.casella_segnali.setChecked(True)
    assert p.grafico._segnali_per_giorno and finestra.preferenze.booleano("analisi/segnali")
    giorno, voci = next(iter(p.grafico._segnali_per_giorno.items()))
    i = list(p.grafico._x).index(p.grafico._x[np.searchsorted(p.grafico._x, giorno.value // 10**9)])
    assert any(v in p.grafico._righe[i] for v in voci)
    p.casella_segnali.setChecked(False)
    assert not p.grafico._segnali_per_giorno


def test_impostazioni_dei_segnali(finestra):
    imp = finestra.pagina_impostazioni
    p = finestra.pagina_analisi
    p.pulsante_dettagli.setChecked(True)
    p.pulsante_tutti_segnali.setChecked(True)
    imp.caselle_segnali["calma"].setChecked(False)
    assert "calma" in s.spenti() and p.tabella_segnali.rowCount() == len(s.SEGNALI) - 1
    imp.campo_orizzonte.setCurrentIndex(imp.campo_orizzonte.findData(60))
    assert p.scelta_orizzonte.currentData() == 60
    imp._accendi_tutti_segnali()
    assert s.spenti() == set() and imp.caselle_segnali["calma"].isChecked()


def test_prezzi_rimasti_alla_data_giusta(finestra):
    a = finestra.pagina_analisi.analisi_segnali()
    assert a["ultimo_giorno"] == db.ultimo_giorno("VWCE.DE") and isinstance(a["ultimo_giorno"], date)


def test_spiegazioni_dell_affidabilita():
    st = s.statistiche(np.r_[np.full(30, 0.01), np.full(20, -0.01)], np.full(100, 0.01))
    testo = s.spiega_affidabilita(st)
    assert testo.startswith("Affidabilità buona: 50 casi.") and "Tra 40 e 79" in testo
    assert f"±{s.margine(st):.0f} punti" in testo and s.margine(st) == pytest.approx(196 * (0.6 * 0.4 / 50) ** 0.5)
    incr = dict(s.statistiche(np.full(85, 0.01), np.full(100, 0.01)), casi_altri=70, strumenti=["B.DE", "C.DE"])
    incr["affidabilita"] = s.affidabilita(85, incrociati=True)
    t2 = s.spiega_affidabilita(incr, "incrociati", "A.DE", 15)
    assert "Affidabilità buona: 85 casi" in t2 and "15 sono di A.DE e 70 di altri" in t2 and "scende da molto buona a buona" in t2
    assert "niente da misurare" in s.spiega_affidabilita(s.statistiche(np.array([]), np.array([0.01])))
    for livello in ("scarsa", "bassa", "media", "buona", "molto buona"):
        assert s._SIGNIFICATO[livello]
    assert s.spiegazioni_attive()
    s.imposta_spiegazioni(False)
    assert not s.spiegazioni_attive()


def test_riquadri_e_impostazione_per_spegnerli(finestra):
    p = finestra.pagina_analisi
    imp = finestra.pagina_impostazioni
    p.pulsante_dettagli.setChecked(True)
    p.pulsante_tutti_segnali.setChecked(True)
    t = p.tabella_segnali
    assert all(t.item(i, 6).toolTip().startswith(("Affidabilità ", "Nessun caso", "Servono"))
               or t.item(i, 6).toolTip() for i in range(t.rowCount()))
    assert "Affidabilità" in t.item(0, 6).toolTip()
    if p._spiegazioni_schede:
        chiave = next(iter(p._spiegazioni_schede))
        assert f"href='{chiave}'" in p.testo_segnali.text()
    assert imp.casella_spiegazioni.isChecked()
    imp.casella_spiegazioni.setChecked(False)
    assert not s.spiegazioni_attive()
    assert all(t.item(i, 6).toolTip() == "" for i in range(t.rowCount()))
    assert "href=" not in p.testo_segnali.text() and not p._spiegazioni_schede
    imp.casella_spiegazioni.setChecked(True)
    assert t.item(0, 6).toolTip()


def test_i_casi_incrociati_non_mescolano_dati_dimostrativi():
    from finanza import operazioni
    _salva("VERO.DE", casuale(1200, 7), "ETF")
    operazioni.crea_demo()
    assert "DEMO.MONDO" not in s.gruppo_di("VERO.DE")
    assert "VERO.DE" not in s.gruppo_di("DEMO.EUROPA") and "DEMO.MONDO" in s.gruppo_di("DEMO.EUROPA")

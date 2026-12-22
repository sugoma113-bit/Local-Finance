"""Tappa C: valute (quotazione e operazione), mai 1:1 senza cambio, stop come sul broker, abbonamenti sicuri."""

from datetime import date, timedelta

import pandas as pd
import pytest

from finanza import bilancio as b
from finanza import db
from finanza import operazioni as o
from finanza import pianifica as pf


def _prezzi(ticker, valori, inizio="2025-01-01", fonte="stooq", valuta=None):
    s = pd.Series(valori, index=pd.bdate_range(inizio, periods=len(valori)), dtype=float)
    db.salva_prezzi(ticker, s, sostituisci=True, fonte=fonte)
    db.registra_strumento(ticker, fonte=fonte, valuta=valuta)
    return s


def _cambio_usd(valori=(1.10, 1.10, 1.10), inizio="2025-01-01"):
    db.salva_serie_macro("FX_USD", pd.Series(list(valori), index=pd.bdate_range(inizio, periods=len(valori))))


# ------------------------------------------------------------------ valute

def test_azione_usa_pagata_in_euro():
    """Trade Republic: AAPL pagata in euro, prezzi in dollari. Prima il prezzo in USD era letto come euro (+9,4%)."""
    _prezzi("AAPL", [200, 200, 200])
    _cambio_usd()
    o.salva({"data": date(2025, 1, 1), "ticker": "AAPL", "tipo": "acquisto", "quantita": 1, "prezzo": 181.82,
             "costi": 1, "valuta": "EUR"})
    v = o.valuta()
    r = v.posizioni.iloc[0]
    assert r["valuta"] == "USD" and r["valuta_operazioni"] == "EUR"
    assert r["valore_eur"] == pytest.approx(200 / 1.10)
    assert r["guadagno_eur"] == pytest.approx(200 / 1.10 - 182.82, abs=0.01)      # circa −1 €, non +17 €
    assert r["prezzo_medio"] == pytest.approx(182.82 * 1.10)                      # in dollari, come il prezzo
    assert not v.totali["parziale"]


def test_senza_cambio_mai_uno_a_uno():
    _prezzi("AAPL", [200, 200, 200])
    _prezzi("VWCE.DE", [110, 110, 110])
    for t, p in (("AAPL", 180), ("VWCE.DE", 100)):
        o.salva({"data": date(2025, 1, 1), "ticker": t, "tipo": "acquisto", "quantita": 10, "prezzo": p,
                 "valuta": "EUR"})
    v = o.valuta()
    assert v.senza_cambio == ["USD"] and v.totali["parziale"] and v.totali["esclusi"] == ["AAPL"]
    assert v.totali["valore"] == pytest.approx(1100)          # solo VWCE: i 2.000 USD non diventano 2.000 €
    s = o.serie_valore()
    assert s["valore"].iloc[-1] == pytest.approx(1100)
    _cambio_usd()
    v = o.valuta()
    assert not v.totali["parziale"] and v.totali["valore"] == pytest.approx(1100 + 2000 / 1.1)


def test_cambio_vecchio_segnalato():
    _prezzi("AAPL", [200, 200, 200])
    _cambio_usd(inizio="2025-01-01")
    o.salva({"data": date(2025, 1, 1), "ticker": "AAPL", "tipo": "acquisto", "quantita": 1, "prezzo": 180,
             "valuta": "EUR"})
    v = o.valuta()
    assert "USD" in v.totali["cambi_vecchi"] and v.totali["cambi_vecchi"]["USD"] == date(2025, 1, 3)


def test_valuta_della_quotazione():
    assert o.valuta_quotazione("AAPL", {"fonte": "yahoo", "valuta": "EUR"}, "EUR") == "USD"
    assert o.valuta_quotazione("VWCE.DE", {"fonte": "stooq"}, "USD") == "EUR"
    assert o.valuta_quotazione("MIOFONDO", {"fonte": "csv", "valuta": "CHF"}, "EUR") == "CHF"
    assert o.valuta_quotazione("NUOVO", None, "GBP") == "GBP"
    assert o.valuta_quotazione("BTC-EUR", {"fonte": "yahoo", "valuta": "EUR"}, "EUR") == "EUR"   # non USD
    assert o.valuta_quotazione("ETH-USD", {"fonte": "yahoo"}, "EUR") == "USD"
    assert o.valuta_quotazione("IE00B4L5Y983", {"fonte": "yahoo", "valuta": "EUR"}, "EUR") == "EUR"
    assert o.valuta_quotazione("BRK.B", {"fonte": "yahoo"}, "EUR") == "USD"
    assert o.valuta_quotazione("NESN.SW", {"fonte": "yahoo"}, "EUR") == "CHF"


def test_quante_azioni_in_euro_con_la_liquidita_del_broker():
    _prezzi("AAPL", [200, 200, 220])
    _cambio_usd()
    o.salva({"data": date(2025, 1, 1), "ticker": "AAPL", "tipo": "acquisto", "quantita": 10, "prezzo": 180,
             "valuta": "EUR"})
    conto = b.salva_conto({"nome": "Trade Republic", "istituto": "Trade Republic", "tipo": "corrente",
                           "saldo_iniziale": 500, "data_saldo_iniziale": date(2025, 1, 1)})
    assert conto
    s = pf.suggerimenti_acquisto("AAPL")
    assert s["valuta"] == "USD" and s["prezzo_originale"] == 220
    assert s["prezzo"] == pytest.approx(200)                              # 220 USD al cambio 1,10
    # la liquidità del broker è a parte: si aggiunge solo se lo scegli (può essere il fondo per le emergenze)
    assert s["capitale"] == pytest.approx(10 * 220 / 1.1) and s["liquidita"] == 500


# ------------------------------------------------------------------ stop

def test_stop_fisso_massimo_e_manuale():
    _prezzi("DEMO.EU", [30.78, 40, 43.87, 37.29], fonte="csv", valuta="EUR")
    o.salva({"data": date(2025, 1, 1), "ticker": "DEMO.EU", "tipo": "acquisto", "quantita": 10, "prezzo": 30.78})
    r = o.valuta().posizioni.iloc[0]
    assert r["modo_stop"] == "fisso" and r["livello_stop"] == pytest.approx(30.78 * 0.85)
    assert r["codice_stop"] == "ok"                                   # +21%: nessun falso «vicino allo stop»
    o.imposta_titolo("DEMO.EU", modo_stop="massimo")
    r = o.valuta().posizioni.iloc[0]
    assert r["livello_stop"] == pytest.approx(43.87 * 0.85) and r["codice_stop"] == "vicino"
    o.imposta_titolo("DEMO.EU", modo_stop="manuale", prezzo_stop=37.5)
    assert o.valuta().posizioni.iloc[0]["codice_stop"] == "stop"


def test_dialogo_titolo_salva_il_modo(qtbot):
    from localfinance.pagina_portafoglio import DialogoTitolo
    _prezzi("DEMO.EU", [10, 11], fonte="csv", valuta="EUR")
    o.salva({"data": date(2025, 1, 1), "ticker": "DEMO.EU", "tipo": "acquisto", "quantita": 1, "prezzo": 10})
    riga = o.valuta().posizioni.iloc[0].to_dict()
    d = DialogoTitolo(None, riga)
    qtbot.addWidget(d)
    assert d.campo_modo.currentData() == "fisso" and not d.campo_prezzo_stop.isVisibleTo(d)
    d.campo_modo.setCurrentIndex(d.campo_modo.findData("manuale"))
    assert d.campo_prezzo_stop.isVisibleTo(d) and not d.campo_stop.isVisibleTo(d)
    d.campo_prezzo_stop.setText("abc")
    d.conferma()
    assert d.errore.text() and db.impostazioni_stop()["DEMO.EU"][0] == "fisso"
    d.campo_prezzo_stop.setText("9,25")
    d.conferma()
    assert db.impostazioni_stop()["DEMO.EU"] == ("manuale", 9.25, "EUR")


def test_migrazione_v10(tmp_path):
    import sqlite3
    archivio = tmp_path / "vecchio.db"
    with db.connessione(archivio) as c:
        c.execute("ALTER TABLE abbonamenti DROP COLUMN giorno_rinnovo")
        c.execute("ALTER TABLE posizioni DROP COLUMN modo_stop")
        c.execute("ALTER TABLE posizioni DROP COLUMN prezzo_stop")
        c.execute("INSERT INTO abbonamenti (uuid, nome, importo_cent, prossimo_rinnovo, creato, modificato) "
                  "VALUES ('a', 'Netflix', 1399, '2026-01-31', 'x', 'x')")
        c.execute("PRAGMA user_version = 9")
    db.dimentica_preparazione()
    with db.connessione(archivio) as c:
        assert c.execute("SELECT giorno_rinnovo FROM abbonamenti").fetchone()[0] == 31
        assert "modo_stop" in {r[1] for r in c.execute("PRAGMA table_info(posizioni)")}
    from contextlib import closing
    with closing(sqlite3.connect(archivio)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == db.VERSIONE_SCHEMA


# ------------------------------------------------------------------ abbonamenti

def _abbonamento(rinnovo, conto=None, nome="Netflix"):
    return b.salva_abbonamento({"nome": nome, "importo": 13.99, "frequenza": "mensile", "prossimo_rinnovo": rinnovo,
                                "conto": conto})


def test_rinnovi_al_31_non_scivolano():
    assert b._avanza(date(2026, 1, 31), "mensile", 31) == date(2026, 2, 28)
    assert b._avanza(date(2026, 2, 28), "mensile", 31) == date(2026, 3, 31)
    assert b._avanza(date(2024, 2, 29), "annuale", 29) == date(2025, 2, 28)
    assert b._avanza(date(2026, 1, 31), "settimanale", 31) == date(2026, 2, 7)


def test_pagato_tre_volte_registra_un_solo_pagamento():
    conto = b.salva_conto({"nome": "Revolut", "tipo": "corrente"})
    oggi = date.today()
    codice = _abbonamento(oggi + timedelta(days=3))     # un solo conto: usato da solo
    b.registra_pagamento(codice)
    for _ in range(2):
        with pytest.raises(b.GiaPagato):
            b.registra_pagamento(codice)
    assert len(b.movimenti()) == 1 and b.movimenti()["data"].iloc[0] == oggi          # mai nel futuro
    a = b.abbonamenti().iloc[0]
    assert a["conto"] == conto and a["prossimo_rinnovo"] == b._avanza(oggi + timedelta(days=3), "mensile")
    b.registra_pagamento(codice, forza=True)                                           # se lo vuoi davvero
    assert len(b.movimenti()) == 2


def test_pagamento_senza_conto_con_piu_conti():
    b.salva_conto({"nome": "Revolut", "tipo": "corrente"})
    b.salva_conto({"nome": "Poste", "tipo": "corrente"})
    codice = _abbonamento(date.today())
    with pytest.raises(b.ErroreBilancio, match="conto"):
        b.registra_pagamento(codice)


def test_annulla_pagamento():
    b.salva_conto({"nome": "Revolut", "tipo": "corrente"})
    rinnovo = date.today() - timedelta(days=2)
    codice = _abbonamento(rinnovo)
    mov = b.registra_pagamento(codice)
    assert b.movimenti()["data"].iloc[0] == rinnovo                # proposto il giorno del rinnovo
    b.annulla_pagamento(mov, rinnovo, codice)
    assert len(b.movimenti()) == 0 and b.abbonamenti().iloc[0]["prossimo_rinnovo"] == rinnovo


def test_ui_pagato_doppio_click_e_doppioni(qtbot, monkeypatch):
    from localfinance.finestra import FinestraPrincipale
    from localfinance.pagina_bilancio import DialogoAbbonamento
    from tests.test_impostazioni import DialoghiFinti
    b.salva_conto({"nome": "Revolut", "tipo": "corrente"})
    _abbonamento(date.today())
    dialoghi = DialoghiFinti()
    f = FinestraPrincipale(controllo_connessione=False, dialoghi=dialoghi, copie_automatiche=False)
    qtbot.addWidget(f)
    pb = f.pagina_bilancio
    pb.aggiorna()
    a = b.abbonamenti().iloc[0].to_dict()
    pb.abbonamento_selezionato = lambda: a
    dialoghi.risposte["conferma"] = [False]
    pb.registra_pagamento()
    pb.registra_pagamento()                              # secondo clic: chiede, rispondi no
    assert len(b.movimenti()) == 1 and "Già pagato?" in dialoghi.titoli("conferma")
    pb.annulla_ultimo_pagamento()
    assert len(b.movimenti()) == 0
    d = DialogoAbbonamento(pb)
    qtbot.addWidget(d)
    assert d.campo_conto.currentData() is not None       # un solo conto: già scelto
    d.campo_nome.setText("netflix ")
    d.campo_importo.setValue(13.99)
    d.conferma()
    assert "Hai già un abbonamento" in d.errore.text() and len(b.abbonamenti()) == 1
    d.conferma()                                         # secondo Salva: lo aggiunge comunque
    assert len(b.abbonamenti()) == 2
    f.close()


# ------------------------------------------------------------------ casi trovati dai revisori

def test_dividendo_in_dollari_senza_cambio():
    _prezzi("VWCE.DE", [110, 110, 110])
    o.salva({"data": date(2025, 1, 1), "ticker": "VWCE.DE", "tipo": "acquisto", "quantita": 10, "prezzo": 100})
    o.salva({"data": date(2025, 1, 2), "ticker": "VWCE.DE", "tipo": "dividendo", "importo": 50, "valuta": "USD"})
    v = o.valuta()
    assert v.totali["parziale"] and v.totali["dividendi_esclusi"] == ["VWCE.DE"] and v.totali["esclusi"] == []
    assert v.totali["valore"] == pytest.approx(1100)                            # il titolo resta nel totale
    assert v.totali["guadagno_totale"] == pytest.approx(100)                    # mai NaN, dividendo escluso
    s = o.serie_valore()
    assert s["valore"].iloc[-1] == pytest.approx(1100)                          # il grafico non va a zero


def test_titolo_senza_prezzi_comprato_in_due_valute():
    _cambio_usd([1.2, 1.2, 1.2])
    o.salva({"data": date(2025, 1, 1), "ticker": "NOPREZZI", "tipo": "acquisto", "quantita": 10, "prezzo": 100,
             "valuta": "EUR"})
    o.salva({"data": date(2025, 1, 2), "ticker": "NOPREZZI", "tipo": "acquisto", "quantita": 10, "prezzo": 120,
             "valuta": "USD"})
    r = o.valuta().posizioni.iloc[0]
    assert r["valuta"] == "USD" and r["valore_eur"] == pytest.approx(20 * 120 / 1.2)   # 2.000 €, non 2.400 €


def test_stop_manuale_scritto_in_euro_per_un_titolo_in_dollari():
    _prezzi("AAPL", [200, 200, 220])
    _cambio_usd()
    o.salva({"data": date(2025, 1, 1), "ticker": "AAPL", "tipo": "acquisto", "quantita": 1, "prezzo": 181.82,
             "valuta": "EUR"})
    o.imposta_titolo("AAPL", modo_stop="manuale", prezzo_stop=170, valuta_stop="EUR")   # ordine su TR in euro
    r = o.valuta().posizioni.iloc[0]
    assert r["livello_stop"] == pytest.approx(170 * 1.10)                    # 187 USD
    assert r["scarto_stop"] == pytest.approx(220 / 187 - 1)
    assert r["prezzo_stop"] == 170 and r["valuta_stop"] == "EUR"            # nel dialogo resta quello che hai scritto


def test_stop_uguale_in_analisi_e_portafoglio():
    from finanza import analisi_portafoglio as ap
    _prezzi("DEMO.EU", [100, 150, 125], fonte="csv", valuta="EUR")
    o.salva({"data": date(2025, 1, 1), "ticker": "DEMO.EU", "tipo": "acquisto", "quantita": 1, "prezzo": 100})
    o.imposta_titolo("DEMO.EU", modo_stop="massimo")
    portafoglio = o.valuta().posizioni.iloc[0]
    analisi = ap.valuta_tutto()[0].set_index("ticker").loc["DEMO.EU"]
    assert analisi["livello_stop"] == pytest.approx(portafoglio["livello_stop"]) == pytest.approx(127.5)
    assert analisi["codice"] == portafoglio["codice_stop"] == "stop"


def test_abbonamenti_senza_conto_accanto_a_uno_con_conto():
    from localfinance.pagina_bilancio import PaginaBilancio
    from localfinance.preferenze import Preferenze
    from tests.test_impostazioni import DialoghiFinti
    c1 = b.salva_conto({"nome": "Revolut", "tipo": "corrente"})
    b.salva_conto({"nome": "Poste", "tipo": "corrente"})
    _abbonamento(date.today(), conto=c1)
    _abbonamento(date.today(), nome="Spotify")
    df = b.abbonamenti()
    assert df.set_index("nome").loc["Spotify", "conto"] is None and df.set_index("nome").loc["Spotify", "nome_conto"] is None
    p = PaginaBilancio(Preferenze(), DialoghiFinti())   # prima: errore imprevisto e app che non si apriva
    p.aggiorna()
    with pytest.raises(b.ErroreBilancio, match="conto"):
        b.registra_pagamento(df.set_index("nome").loc["Spotify", "uuid"])


def test_cambio_di_frequenza_riprende_il_giorno():
    codice = b.salva_abbonamento({"nome": "Palestra", "importo": 10, "frequenza": "settimanale",
                                  "prossimo_rinnovo": date(2026, 12, 3)})
    b.salva_abbonamento({"uuid": codice, "nome": "Palestra", "importo": 10, "frequenza": "settimanale",
                         "prossimo_rinnovo": date(2026, 12, 24)})
    b.salva_abbonamento({"uuid": codice, "nome": "Palestra", "importo": 10, "frequenza": "mensile",
                         "prossimo_rinnovo": date(2026, 12, 24)})
    b.salva_conto({"nome": "Revolut", "tipo": "corrente"})
    b.registra_pagamento(codice, giorno=date(2026, 12, 24))
    assert b.abbonamenti().iloc[0]["prossimo_rinnovo"] == date(2027, 1, 24)


def test_rinnovo_arretrato_non_salta_un_mese():
    b.salva_conto({"nome": "Revolut", "tipo": "corrente"})
    codice = b.salva_abbonamento({"nome": "Netflix", "importo": 10, "frequenza": "mensile",
                                  "prossimo_rinnovo": date(2026, 8, 31)})
    b.registra_pagamento(codice, giorno=date(2026, 12, 22))
    assert b.abbonamenti().iloc[0]["prossimo_rinnovo"] == date(2026, 12, 31)

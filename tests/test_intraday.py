"""Tappa H: prezzi durante la seduta (Yahoo, ritardo ~15 minuti) per portafoglio, preferiti e principali."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import pytest

from finanza import dati, db, intraday, mercato, operazioni
from finanza.fonti import yahoo
from finanza.fonti.http import ErroreFonte

APERTA = datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc)    # mercoledì, Milano e Xetra aperte, New York no
SERA = datetime(2026, 12, 23, 21, 0, tzinfo=timezone.utc)       # Milano chiusa, New York aperta
NOTTE = datetime(2026, 12, 23, 23, 30, tzinfo=timezone.utc)     # tutto chiuso


@pytest.fixture()
def yahoo_acceso():
    dati.attiva_yahoo(True)
    yield


def _ts(x: datetime) -> int:
    return int(x.timestamp())


# ------------------------------------------------------------------------------------------------ lettura

def test_legge_spark_v7_v8_e_grafico_con_pence():
    t = _ts(APERTA)
    v7 = {"spark": {"result": [
        {"symbol": "ENI.MI", "response": [{"meta": {"currency": "EUR", "regularMarketPrice": 14.2,
                                                    "regularMarketTime": t, "previousClose": 14.0},
                                           "timestamp": [t - 300, t], "indicators": {"quote": [{"close": [14.1, 14.2]}]}}]},
        {"symbol": "VOD.L", "response": [{"meta": {"currency": "GBp", "regularMarketPrice": 71.5,
                                                   "regularMarketTime": t, "chartPreviousClose": 70.0},
                                          "timestamp": [t], "indicators": {"quote": [{"close": [71.5]}]}}]}]}}
    r = yahoo.analizza_seduta(v7)
    assert r["ENI.MI"]["prezzo"] == 14.2 and r["ENI.MI"]["precedente"] == 14.0 and r["ENI.MI"]["valuta"] == "EUR"
    assert r["VOD.L"]["prezzo"] == pytest.approx(0.715) and r["VOD.L"]["valuta"] == "GBP"
    assert r["VOD.L"]["precedente"] == pytest.approx(0.70)
    v8 = {"AAPL": {"symbol": "AAPL", "timestamp": [t - 300, t], "close": [190.0, None], "chartPreviousClose": 188.0}}
    r = yahoo.analizza_seduta(v8)
    assert r["AAPL"]["prezzo"] == 190.0 and r["AAPL"]["ora"] == APERTA - timedelta(minutes=5)
    grafico = {"chart": {"result": [{"meta": {"symbol": "SAP.DE", "currency": "EUR", "regularMarketPrice": 230.0,
                                              "regularMarketTime": t, "chartPreviousClose": 228.0},
                                     "timestamp": [t], "indicators": {"quote": [{"close": [230.0]}]}}]}}
    assert yahoo.analizza_seduta(grafico)["SAP.DE"]["prezzo"] == 230.0
    assert yahoo.analizza_seduta({"spark": {"result": []}}) == {}
    with pytest.raises(ErroreFonte):
        yahoo.analizza_seduta([1, 2])


# ------------------------------------------------------------------------------------------------ quando

def test_solo_a_borsa_aperta_e_con_yahoo_acceso(yahoo_acceso):
    mercato.aggiungi_preferito("ENI.MI")
    assert "ENI.MI" in intraday.da_aggiornare(adesso=APERTA)
    assert "ENI.MI" not in intraday.da_aggiornare(adesso=NOTTE)
    assert "AAPL" in intraday.da_aggiornare(adesso=SERA) and "ENI.MI" not in intraday.da_aggiornare(adesso=SERA)
    assert intraday.serve_aggiornare(adesso=APERTA)
    assert not intraday.serve_aggiornare(adesso=NOTTE)
    intraday.attiva(False)
    assert not intraday.serve_aggiornare(adesso=APERTA)
    intraday.attiva(True)
    dati.attiva_yahoo(False)
    assert not intraday.serve_aggiornare(adesso=APERTA)


def test_ultimo_prezzo_subito_dopo_la_chiusura(yahoo_acceso):
    chiusa_da_poco = datetime(2026, 12, 23, 16, 40, tzinfo=timezone.utc)   # Milano chiude alle 17:30 italiane
    assert "ENI.MI" in intraday.da_aggiornare(adesso=chiusa_da_poco)
    assert "ENI.MI" not in intraday.da_aggiornare(adesso=chiusa_da_poco + timedelta(minutes=30))


def test_tutti_i_principali_solo_se_le_richieste_bastano(yahoo_acceso):
    mercato.aggiungi_preferito("ENI.MI")
    # 40+ principali ogni 5 minuti per tutta la giornata supererebbero le richieste: restano i tuoi titoli
    assert intraday.da_aggiornare(adesso=APERTA) == ["ENI.MI"]
    assert intraday.intervallo(adesso=APERTA) == intraday.INTERVALLO_MINIMO
    # verso la fine della seduta le richieste bastano anche per i principali
    tardi = datetime(2026, 12, 23, 20, 30, tzinfo=timezone.utc)   # solo New York, ultima mezz'ora
    assert "AAPL" in intraday.da_aggiornare(adesso=tardi)


def test_intervallo_si_allunga_per_non_finire_le_richieste(yahoo_acceso):
    tickers = intraday.da_aggiornare(adesso=APERTA)
    db.conta_richiesta(intraday.PREFISSO_QUOTA + "yahoo", quante=intraday.limite() - 10)
    lungo = intraday.intervallo(adesso=APERTA)
    assert lungo > intraday.INTERVALLO_MINIMO and tickers
    db.conta_richiesta(intraday.PREFISSO_QUOTA + "yahoo", quante=10)
    assert not intraday.serve_aggiornare(adesso=APERTA)                 # richieste di oggi finite
    assert "finite" in intraday.descrizione(adesso=APERTA)


def test_ogni_cinque_minuti_non_prima(yahoo_acceso):
    mercato.aggiungi_preferito("ENI.MI")   # con pochi titoli tuoi bastano le richieste per 5 minuti
    intraday.aggiorna(adesso=APERTA, scarica_gruppo=lambda s: {})
    assert not intraday.serve_aggiornare(adesso=APERTA + timedelta(minutes=2))
    assert intraday.serve_aggiornare(adesso=APERTA + timedelta(minutes=5))


# ------------------------------------------------------------------------------------------------ scarico

def _finto_gruppo(chiamate, prezzi):
    def scarica(simboli_):
        chiamate.append(list(simboli_))
        return {s: {"simbolo": s, "prezzo": prezzi.get(s, 10.0), "precedente": 9.0, "valuta": "EUR",
                    "ora": APERTA - timedelta(minutes=15)} for s in simboli_}
    return scarica


def test_gruppi_da_venti_e_quota_contata(yahoo_acceso):
    chiamate = []
    tickers = intraday.da_aggiornare(adesso=APERTA)
    esito = intraday.aggiorna(adesso=APERTA, scarica_gruppo=_finto_gruppo(chiamate, {}))
    assert esito["riusciti"] == len(tickers) > 20
    assert len(chiamate) == -(-len(tickers) // 20) and all(len(c) <= 20 for c in chiamate)
    assert intraday.richieste_oggi() == len(chiamate) == db.richieste_oggi("yahoo")
    v = intraday.prezzo("ENI.MI", adesso=APERTA)
    assert v["prezzo"] == 10.0 and v["seduta"] == date(2026, 12, 23) and v["ora"].hour == 10   # ora italiana


def test_se_il_gruppo_non_va_uno_per_titolo(yahoo_acceso):
    def rotto(s):
        raise ErroreFonte("formato cambiato", 404)
    uno = []

    def singolo(s):
        uno.append(s)
        return {s: {"simbolo": s, "prezzo": 5.0, "precedente": None, "valuta": None, "ora": APERTA}}
    esito = intraday.aggiorna(adesso=APERTA, scarica_gruppo=rotto, scarica_uno=singolo)
    assert esito["gruppo"] is False and esito["riusciti"] == len(uno) > 0
    # oggi non si riprova il gruppo: si va subito uno per titolo
    gruppo = []
    intraday.aggiorna(adesso=APERTA + timedelta(minutes=10), scarica_gruppo=lambda s: gruppo.append(s) or {},
                      scarica_uno=singolo)
    assert gruppo == []


def test_rete_assente_si_ferma_subito(yahoo_acceso):
    uno = []

    def singolo(s):
        uno.append(s)
        raise ErroreFonte("niente connessione", None)
    intraday.aggiorna(adesso=APERTA, scarica_gruppo=lambda s: (_ for _ in ()).throw(ErroreFonte("x", 404)),
                      scarica_uno=singolo)
    assert len(uno) == 1


def test_orari_impossibili_scartati(yahoo_acceso):
    def futuro(s):
        return {x: {"simbolo": x, "prezzo": 1.0, "precedente": None, "valuta": "EUR",
                    "ora": APERTA + timedelta(hours=3)} for x in s}
    assert intraday.aggiorna(adesso=APERTA, scarica_gruppo=futuro)["riusciti"] == 0


# ------------------------------------------------------------------------------------------------ chi legge

def _adesso_live():
    return datetime.now(timezone.utc) - timedelta(minutes=15)


def _scrivi_live(ticker, prezzo, precedente=None, valuta="EUR", ora=None):
    prezzi = intraday.tutti()
    ora = ora or _adesso_live()
    from finanza import orari_borse
    prezzi[ticker] = {"prezzo": prezzo, "precedente": precedente, "valuta": valuta, "ora": ora.isoformat(),
                      "seduta": orari_borse.ora_italiana(ora).date().isoformat()}
    db.scrivi_impostazione(intraday.IMPOSTAZIONE_PREZZI, json.dumps(prezzi))


def _oggi_it():
    from finanza import orari_borse
    return orari_borse.ora_italiana(datetime.now(timezone.utc)).date()


def _chiusure_fino_a_ieri(ticker, valori):
    ieri = pd.Timestamp(_oggi_it() - timedelta(days=1))
    s = pd.Series(valori, index=pd.date_range(end=ieri, periods=len(valori)), dtype=float)
    mercato.salva_quotazioni(ticker, s, "yahoo")
    return s


def test_mercati_mostra_il_prezzo_della_seduta(yahoo_acceso):
    _chiusure_fino_a_ieri("ENI.MI", [10, 10, 10, 10, 10, 10.0])
    _scrivi_live("ENI.MI", 10.5, precedente=9.0)
    r = mercato.riga("ENI.MI")
    assert r["live"] and r["prezzo"] == 10.5 and r["data"] == _oggi_it()
    assert r["oggi"] == pytest.approx(10.5 / 9.0 - 1)       # rispetto alla chiusura precedente data da Yahoo
    _scrivi_live("ENI.MI", 10.5, precedente=None)
    assert mercato.riga("ENI.MI")["oggi"] == pytest.approx(0.05)   # senza: l'ultima chiusura salvata
    assert r["etichetta"].startswith("Alle ") and "ritardo" in r["etichetta"]
    intraday.attiva(False)
    assert not mercato.riga("ENI.MI").get("live")


def test_la_chiusura_ufficiale_vince_sul_prezzo_della_seduta(yahoo_acceso):
    oggi = pd.Timestamp(_oggi_it())
    mercato.salva_quotazioni("ENI.MI", pd.Series([10.0, 11.0], index=[oggi - pd.Timedelta(days=1), oggi]), "yahoo")
    _scrivi_live("ENI.MI", 99.0)
    r = mercato.riga("ENI.MI")
    assert not r.get("live") and r["prezzo"] == 11.0


def test_prezzo_di_ieri_o_valuta_diversa_ignorati(yahoo_acceso):
    _chiusure_fino_a_ieri("ENI.MI", [10, 10.0])
    _scrivi_live("ENI.MI", 50.0, ora=datetime.now(timezone.utc) - timedelta(days=1, hours=1))
    assert not mercato.riga("ENI.MI").get("live")
    _scrivi_live("ENI.MI", 50.0, valuta="USD")
    assert not mercato.riga("ENI.MI").get("live")


def test_portafoglio_con_il_prezzo_della_seduta(yahoo_acceso):
    db.salva_prezzi("ENI.MI", pd.Series([10.0, 10.0, 10.0], index=pd.date_range(
        end=pd.Timestamp(_oggi_it() - timedelta(days=1)), periods=3)), sostituisci=True, fonte="stooq")
    db.registra_strumento("ENI.MI", nome="Eni", fonte="stooq", valuta="EUR")
    operazioni.salva({"data": date.today() - timedelta(days=10), "ticker": "ENI.MI", "tipo": "acquisto",
                      "quantita": 100, "prezzo": 9.0, "valuta": "EUR"})
    _scrivi_live("ENI.MI", 11.0, precedente=10.0)
    v = operazioni.valuta()
    p = v.posizioni.iloc[0]
    assert p["prezzo"] == 11.0 and p["ora_prezzo"] and p["data_prezzo"] == _oggi_it()
    assert p["oggi_eur"] == pytest.approx(100.0)            # 100 quote × (11 − 10)
    assert v.totali["ora_prezzi"] == p["ora_prezzo"]
    assert "ENI.MI" in intraday.titoli_in_portafoglio()
    intraday.attiva(False)
    v = operazioni.valuta()
    assert v.posizioni.iloc[0]["prezzo"] == 10.0 and v.totali["ora_prezzi"] is None


def test_finestra_mostra_i_prezzi_della_seduta(qtbot, yahoo_acceso):
    from localfinance.finestra import FinestraPrincipale
    from tests.test_impostazioni import DialoghiFinti
    db.salva_prezzi("ENI.MI", pd.Series([10.0, 10.0], index=pd.date_range(
        end=pd.Timestamp(_oggi_it() - timedelta(days=1)), periods=2)), sostituisci=True, fonte="stooq")
    db.registra_strumento("ENI.MI", nome="Eni", fonte="stooq", valuta="EUR")
    operazioni.salva({"data": _oggi_it() - timedelta(days=5), "ticker": "ENI.MI", "tipo": "acquisto",
                      "quantita": 10, "prezzo": 9.0, "valuta": "EUR"})
    f = FinestraPrincipale(controllo_connessione=False, dialoghi=DialoghiFinti(), copie_automatiche=False,
                           controllo_aggiornamenti=False)
    qtbot.addWidget(f)
    f.show()
    po = f.pagina_portafoglio
    assert "prezzi al" in po.sotto_totale.text()
    _scrivi_live("ENI.MI", 12.0)
    db.scrivi_impostazione(intraday.IMPOSTAZIONE_ESITO, json.dumps({
        "quando": datetime.now(timezone.utc).isoformat(), "riusciti": 1, "errore": ""}))
    f.vai_a("portafoglio", salva=False)
    f._seduta_pronta({"riusciti": 1})
    assert "di oggi" in po.sotto_totale.text() and "ritardo" in po.sotto_totale.text()
    assert "Prezzo delle" in po.tabella.item(0, 3).toolTip() or any(
        "Prezzo delle" in (po.tabella.item(0, c).toolTip() or "") for c in range(po.tabella.columnCount()))
    # in Impostazioni l'opzione si spegne e torna la chiusura
    f.pagina_impostazioni.casella_seduta.setChecked(False)
    assert not intraday.attivo()
    f._seduta_pronta({"riusciti": 1})
    assert "prezzi al" in po.sotto_totale.text()
    f.close()


def test_massimo_dello_stop_non_sale_col_prezzo_provvisorio(yahoo_acceso):
    db.salva_prezzi("ENI.MI", pd.Series([10.0, 10.0], index=pd.date_range(
        end=pd.Timestamp(_oggi_it() - timedelta(days=1)), periods=2)), sostituisci=True, fonte="stooq")
    db.registra_strumento("ENI.MI", nome="Eni", fonte="stooq", valuta="EUR")
    operazioni.salva({"data": _oggi_it() - timedelta(days=5), "ticker": "ENI.MI", "tipo": "acquisto",
                      "quantita": 1, "prezzo": 9.0, "valuta": "EUR"})
    prima = operazioni.valuta().posizioni.iloc[0]["livello_stop"]
    _scrivi_live("ENI.MI", 20.0, precedente=10.0)
    p = operazioni.valuta().posizioni.iloc[0]
    assert p["prezzo"] == 20.0 and p["livello_stop"] == prima


def test_aapl_comprato_in_euro_resta_in_dollari_in_mercati(yahoo_acceso):
    operazioni.salva({"data": _oggi_it() - timedelta(days=5), "ticker": "AAPL", "tipo": "acquisto",
                      "quantita": 1, "prezzo": 180.0, "valuta": "EUR"})
    db.registra_strumento("AAPL", nome="Apple", fonte="yahoo", valuta="EUR")   # come dopo «Aggiorna dati»
    _chiusure_fino_a_ieri("AAPL", [200.0, 200.0])
    _scrivi_live("AAPL", 210.0, precedente=200.0, valuta="USD")
    r = mercato.riga("AAPL")
    assert r["valuta"] == "USD" and r.get("live") and r["prezzo"] == 210.0


def test_tetto_delle_richieste_yahoo(yahoo_acceso):
    mercato.aggiungi_preferito("ENI.MI")
    assert intraday.serve_aggiornare(adesso=APERTA)
    db.conta_richiesta("yahoo", quante=int(300 * intraday.TETTO_YAHOO))
    assert not intraday.serve_aggiornare(adesso=APERTA)


def _posizione(ticker, chiusure, valuta="EUR"):
    db.salva_prezzi(ticker, pd.Series(chiusure, index=pd.date_range(
        end=pd.Timestamp(_oggi_it() - timedelta(days=1)), periods=len(chiusure)), dtype=float),
        sostituisci=True, fonte="stooq")
    db.registra_strumento(ticker, nome=ticker, fonte="stooq", valuta=valuta)
    operazioni.salva({"data": _oggi_it() - timedelta(days=5), "ticker": ticker, "tipo": "acquisto",
                      "quantita": 10, "prezzo": 9.0, "valuta": valuta})


def test_mattina_milano_aperta_new_york_no(yahoo_acceso):
    """Solo un titolo ha il prezzo della seduta: niente errori e «Oggi» non somma la variazione di ieri."""
    _posizione("ENI.MI", [10.0, 10.0])
    _posizione("AAPL", [190.0, 200.0], "USD")              # ieri +10 $ per quota
    _scrivi_live("ENI.MI", 10.5, precedente=10.0)
    v = operazioni.valuta()
    pos = {r["ticker"]: r for r in v.posizioni.to_dict("records")}
    assert pos["ENI.MI"]["oggi_eur"] == pytest.approx(5.0)
    assert pos["AAPL"]["oggi_eur"] is None or pos["AAPL"]["oggi_eur"] != pos["AAPL"]["oggi_eur"]
    assert v.totali["oggi"] == pytest.approx(5.0) and v.totali["ora_prezzi"] == pos["ENI.MI"]["ora_prezzo"]


def test_avvisi_usano_il_prezzo_della_seduta(yahoo_acceso):
    from finanza import avvisi
    _posizione("ENI.MI", [14.0, 14.0])
    avvisi.salva({"ticker": "ENI.MI", "tipo": "sotto", "soglia": 13.5})
    assert avvisi.controlla() == []
    _scrivi_live("ENI.MI", 13.2, precedente=14.0)
    scattati = avvisi.controlla()
    assert len(scattati) == 1 and "provvisorio" in scattati[0]["testo"] and "13,20" in scattati[0]["testo"]


def test_risposte_rotte_si_saltano_senza_fermare_il_giro():
    t = _ts(APERTA)
    buono = {"symbol": "ENI.MI", "response": [{"meta": {"currency": "EUR", "regularMarketPrice": 14.0,
                                                        "regularMarketTime": t}}]}
    rotti = [
        {"symbol": "A.MI", "response": "testo"},
        {"symbol": "B.MI", "response": [{"meta": "testo"}]},
        {"symbol": "C.MI", "response": [{"meta": {"regularMarketPrice": 5, "regularMarketTime": "ieri"}}]},
        {"symbol": "D.MI", "response": [{"meta": {"regularMarketPrice": float("inf"), "regularMarketTime": t}}]},
        {"symbol": "E.MI", "response": [{"meta": {"regularMarketPrice": 5, "regularMarketTime": 10 ** 15}}]},
        "non un dizionario",
    ]
    r = yahoo.analizza_seduta({"spark": {"result": [buono, *rotti]}})
    assert list(r) == ["ENI.MI"]
    ms = yahoo.analizza_seduta({"spark": {"result": [{"symbol": "F.MI", "response": [
        {"meta": {"regularMarketPrice": 5, "regularMarketTime": t * 1000}}]}]}})
    assert ms["F.MI"]["ora"] == APERTA                       # millisecondi riconosciuti
    assert yahoo.analizza_seduta({"spark": {"result": "x"}}) == {}


def test_troppe_richieste_non_spengono_il_gruppo(yahoo_acceso):
    def occupato(s):
        raise ErroreFonte("troppe richieste", 429)
    uno = []
    esito = intraday.aggiorna(adesso=APERTA, scarica_gruppo=occupato, scarica_uno=lambda s: uno.append(s) or {})
    assert esito["gruppo"] is True and uno == []             # giro saltato, niente richieste una per titolo


def test_eccezione_inattesa_non_ferma_e_salva_l_esito(yahoo_acceso):
    def strano(s):
        raise KeyError("x")
    esito = intraday.aggiorna(adesso=APERTA, scarica_gruppo=strano)
    assert esito["riusciti"] == 0 and "inattesa" in intraday.esito()["errore"]


def test_dopo_mezzanotte_resta_come_chiusura_provvisoria(yahoo_acceso):
    _chiusure_fino_a_ieri("ENI.MI", [10.0, 10.0])
    ieri_sera = datetime.combine(_oggi_it() - timedelta(days=1), datetime.min.time()).replace(
        hour=17, minute=45, tzinfo=timezone.utc) - timedelta(days=1)   # seduta di due giorni fa…
    _scrivi_live("ENI.MI", 11.0, ora=ieri_sera)
    assert not mercato.riga("ENI.MI").get("live")            # …più vecchia della chiusura salvata: ignorata
    mercato.salva_quotazioni("ENI.MI", pd.Series([9.0], index=[pd.Timestamp(_oggi_it() - timedelta(days=3))]), "yahoo")
    with db.connessione() as c:
        c.execute("DELETE FROM quotazioni_brevi WHERE ticker = 'ENI.MI' AND data >= ?",
                  ((_oggi_it() - timedelta(days=2)).isoformat(),))
    r = mercato.riga("ENI.MI")
    assert r.get("live") and "provvisorio" in r["etichetta"] and r["prezzo"] == 11.0

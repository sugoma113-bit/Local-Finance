"""Tappa 11: controllo dei dati (collaudo con i dati veri)."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from finanza import collaudo, db, operazioni

OGGI = date(2026, 12, 23)


def _op(ticker, tipo, giorni_fa, quantita=10.0, prezzo=10.0, valuta="EUR"):
    operazioni.salva({"data": OGGI - timedelta(days=giorni_fa), "ticker": ticker, "tipo": tipo,
                      "quantita": quantita, "prezzo": prezzo, "valuta": valuta})


def _diretta(ticker, giorni_fa, quantita, prezzo=10.0, tipo="vendita"):
    """Come dopo un vecchio import o una modifica a mano: l'app non lo lascerebbe inserire."""
    import uuid
    with db.connessione() as c:
        c.execute("INSERT INTO operazioni (uuid, data, ticker, tipo, quantita, prezzo, valuta, creato, modificato) "
                  "VALUES (?, ?, ?, ?, ?, ?, 'EUR', datetime('now'), datetime('now'))",
                  (str(uuid.uuid4()), (OGGI - timedelta(days=giorni_fa)).isoformat(), ticker, tipo, quantita, prezzo))


def _vendita_diretta(ticker, giorni_fa, quantita, prezzo=10.0):
    _diretta(ticker, giorni_fa, quantita, prezzo)


def _prezzi(ticker, valori, fine=OGGI - timedelta(days=1)):
    db.salva_prezzi(ticker, pd.Series(valori, index=pd.date_range(end=pd.Timestamp(fine), periods=len(valori)),
                                      dtype=float), sostituisci=True, fonte="stooq")
    db.registra_strumento(ticker, nome=ticker, fonte="stooq", valuta="EUR")


def _per_titolo(esiti):
    return {e.titolo: e for e in esiti}


def test_archivio_vuoto_tutto_in_ordine():
    esiti = collaudo.controlla(oggi=OGGI, copie=[])
    assert esiti[0].livello != collaudo.PROBLEMA
    assert "Archivio integro" in _per_titolo(esiti)
    assert _per_titolo(esiti)["Nessuna copia di sicurezza"].livello == collaudo.ATTENZIONE


def test_trova_i_problemi_del_portafoglio():
    _op("ENI.MI", "acquisto", 30, 10)
    _diretta("AAPL", -5, 1, 150.0, "acquisto")               # data futura
    _op("ISP.MI", "acquisto", 10, 5, 3.0)
    _op("ISP.MI", "acquisto", 10, 5, 3.0)                    # doppia
    _op("SAP.DE", "acquisto", 40, 2, 200.0)
    _prezzi("SAP.DE", [200.0] * 10, fine=OGGI - timedelta(days=30))   # prezzi fermi da un mese
    _op("TSLA", "acquisto", 40, 1, 200.0, "USD")
    _prezzi("TSLA", [200.0, 200.0, 70.0, 70.0])              # salto −65%
    _vendita_diretta("ENI.MI", 20, 15)                       # vende più di quanto ha
    esiti = _per_titolo(collaudo.controlla(oggi=OGGI, copie=[]))
    assert "ENI.MI (dal 03/12/2026)" in esiti["Vendite oltre le quote possedute"].voci
    assert esiti["Vendite oltre le quote possedute"].livello == collaudo.PROBLEMA
    assert any("AAPL" in v for v in esiti["Operazioni con data futura"].voci)
    assert any("ISP.MI" in v for v in esiti["Possibili operazioni doppie"].voci)
    assert any("SAP.DE" in v for v in esiti["Prezzi vecchi"].voci)
    assert any("TSLA" in v and "-65%" in v for v in esiti["Salti di prezzo sospetti"].voci)
    assert "ISP.MI" in esiti["Titoli posseduti senza prezzi"].voci


def test_problemi_prima_e_rapporto_senza_importi():
    _op("ENI.MI", "acquisto", 30, 123.456, 14.789)
    _vendita_diretta("ENI.MI", 20, 200, 15.5)
    esiti = collaudo.controlla(oggi=OGGI, copie=[])
    livelli = [e.livello for e in esiti]
    assert livelli == sorted(livelli, key=[collaudo.PROBLEMA, collaudo.ATTENZIONE, collaudo.OK].index)
    testo = collaudo.rapporto(esiti, "0.17.0")
    assert "ENI.MI" in testo and "0.17.0" in testo and "problemi" in testo
    for segreto in ("123", "14,7", "14.7", "15,5", "15.5", "200"):
        assert segreto not in testo.split("\n", 1)[1], segreto


def test_copia_recente_e_vecchia(tmp_path):
    import os
    import time
    copia = tmp_path / "copia-automatica-1.zip"
    copia.write_bytes(b"x")
    assert _per_titolo(collaudo.controlla(oggi=date.today(), copie=[copia]))["Copie di sicurezza"].livello == \
        collaudo.OK
    vecchio = time.time() - 40 * 86400
    os.utime(copia, (vecchio, vecchio))
    assert "Copia di sicurezza vecchia" in _per_titolo(collaudo.controlla(oggi=date.today(), copie=[copia]))


def test_non_modifica_l_archivio():
    _op("ENI.MI", "acquisto", 30, 10)
    prima = db.percorso_db().read_bytes()
    collaudo.controlla(oggi=OGGI, copie=[])
    assert db.percorso_db().read_bytes() == prima


def test_pagina_dati_controllo(qtbot):
    from PySide6.QtWidgets import QApplication

    from localfinance.pagina_dati import PaginaDati
    from tests.test_impostazioni import DialoghiFinti
    _op("ENI.MI", "acquisto", 30, 10)
    _vendita_diretta("ENI.MI", 20, 15)
    p = PaginaDati(DialoghiFinti())
    qtbot.addWidget(p)
    assert not p.pulsante_copia_controllo.isEnabled()
    p.controlla_dati()
    qtbot.waitUntil(lambda: p._controllo is None, timeout=10000)
    assert "Vendite oltre le quote possedute" in p.esito_controllo.text()
    p.copia_rapporto()
    assert "Controllo dei dati di Local Finance" in QApplication.clipboard().text()


def test_titolo_di_londra_in_pence_non_scrive_nell_archivio():
    _op("VOD.L", "acquisto", 30, 100, 0.70, "GBP")
    _prezzi("VOD.L", [71.0, 72.0])                           # in pence
    prima = db.percorso_db().read_bytes()
    esiti = _per_titolo(collaudo.controlla(oggi=OGGI, copie=[]))
    assert "VOD.L" in esiti["Prezzi di Londra in pence"].voci
    assert db.percorso_db().read_bytes() == prima


def test_isin_senza_nome_con_altri_titoli_non_blocca_l_app(qtbot):
    """K1: un ISIN senza nome accanto a titoli con nome (dati demo) faceva cadere la finestra."""
    from localfinance.finestra import FinestraPrincipale
    from tests.test_impostazioni import DialoghiFinti
    _op("ENI.MI", "acquisto", 30, 10)
    db.registra_strumento("ENI.MI", nome="Eni", fonte="stooq", valuta="EUR")
    _op("IE00B4L5Y983", "acquisto", 20, 3, 90.0)
    v = operazioni.valuta()
    nomi = {r["ticker"]: r["nome"] for r in v.posizioni.to_dict("records")}
    assert nomi["IE00B4L5Y983"] is None
    f = FinestraPrincipale(controllo_connessione=False, dialoghi=DialoghiFinti(), copie_automatiche=False,
                           controllo_aggiornamenti=False)
    qtbot.addWidget(f)
    f.vai_a("portafoglio", salva=False)
    testi = [f.pagina_portafoglio.tabella.item(i, 0).text() for i in range(f.pagina_portafoglio.tabella.rowCount())]
    assert "IE00B4L5Y983" in testi and not any("nan" in x for x in testi)
    f.close()


def test_cambi_mancanti_segnalati():
    _op("AAPL", "acquisto", 30, 1, 150.0, "USD")
    db.salva_prezzi("AAPL", pd.Series([150.0, 151.0], index=pd.date_range(
        end=pd.Timestamp(OGGI - timedelta(days=1)), periods=2)), sostituisci=True, fonte="tiingo")
    db.registra_strumento("AAPL", nome="Apple", fonte="tiingo", valuta="USD")
    esiti = _per_titolo(collaudo.controlla(oggi=OGGI, copie=[]))
    assert "Cambi mancanti" in esiti and "AAPL" in esiti["Cambi mancanti"].voci


def test_frazionamento_dal_prezzo_dell_operazione():
    _op("NVDA.DE", "acquisto", 30, 1, 1200.0)                # comprata prima del frazionamento 10:1
    _prezzi("NVDA.DE", [120.0] * 40)                         # storico già rettificato dalla fonte
    esiti = _per_titolo(collaudo.controlla(oggi=OGGI, copie=[]))
    assert any("NVDA.DE" in v and "10:1" in v for v in esiti["Possibili frazionamenti non registrati"].voci)


def test_valuta_tipi_dividendi_importi_e_date():
    _op("IWDA.L", "acquisto", 30, 10, 100.0, "USD")
    _prezzi("IWDA.L", [80.0] * 40)
    db.registra_strumento("IWDA.L", nome="iShares World", fonte="stooq", valuta="GBP")
    _diretta("ENEL.MI", 10, 0, 0.2, "dividendo")
    _diretta("ISP.MI", 10, 1, 1.0, "regalo")
    _diretta("ENI.MI", 10, 1e10, 1e3, "acquisto")
    with db.connessione() as c:
        c.execute("UPDATE operazioni SET data = 'boh' WHERE ticker = 'ISP.MI'")
    esiti = _per_titolo(collaudo.controlla(oggi=OGGI, copie=[]))
    assert any("IWDA.L" in v for v in esiti["Valuta da confermare"].voci)
    assert "ENEL.MI" in esiti["Dividendi di titoli mai comprati"].voci
    assert any("ENI.MI" in v for v in esiti["Operazioni con importi enormi"].voci)
    assert "Operazioni con data illeggibile" in esiti
    assert len(operazioni.elenco()) >= 3                      # la riga illeggibile si ignora, l'app non cade


def test_prezzi_di_londra_importati_in_pence():
    _op("BP.L", "acquisto", 30, 100, 4.5, "GBP")
    db.salva_prezzi("BP.L", pd.Series([450.0, 452.0], index=pd.date_range(
        end=pd.Timestamp(OGGI - timedelta(days=1)), periods=2)), sostituisci=True, fonte="csv")
    db.registra_strumento("BP.L", nome="BP", fonte="csv", valuta="GBP")
    esiti = _per_titolo(collaudo.controlla(oggi=OGGI, copie=[]))
    assert "BP.L" in esiti["Prezzi di Londra importati in pence"].voci


def test_una_verifica_che_si_blocca_non_ferma_le_altre(monkeypatch):
    _op("ENI.MI", "acquisto", 30, 10)
    monkeypatch.setattr(collaudo, "_prezzi_delle_operazioni", lambda *a: 1 / 0)
    esiti = _per_titolo(collaudo.controlla(oggi=OGGI, copie=[]))
    assert "Verifica non riuscita: prezzi delle operazioni" in esiti and "Archivio integro" in esiti


def test_frazionamento_con_operazione_in_euro_su_titolo_in_dollari():
    db.salva_serie_macro("FX_USD", pd.Series([1.10] * 60, index=pd.date_range(
        end=pd.Timestamp(OGGI), periods=60)))
    _op("NVDA", "acquisto", 30, 1, 1090.0, "EUR")            # 1.090 € ≈ 1.200 $, prima del frazionamento 10:1
    db.salva_prezzi("NVDA", pd.Series([120.0] * 40, index=pd.date_range(
        end=pd.Timestamp(OGGI - timedelta(days=1)), periods=40)), sostituisci=True, fonte="tiingo")
    db.registra_strumento("NVDA", nome="Nvidia", fonte="tiingo", valuta="EUR")
    esiti = _per_titolo(collaudo.controlla(oggi=OGGI, copie=[]))
    assert any("NVDA" in v and "10:1" in v for v in esiti["Possibili frazionamenti non registrati"].voci)


def test_operazione_piu_vecchia_dei_cambi():
    db.salva_serie_macro("FX_USD", pd.Series([1.10] * 5, index=pd.date_range(end=pd.Timestamp(OGGI), periods=5)))
    _op("AAPL", "acquisto", 60, 1, 140.0, "EUR")
    db.salva_prezzi("AAPL", pd.Series([150.0] * 80, index=pd.date_range(
        end=pd.Timestamp(OGGI - timedelta(days=1)), periods=80)), sostituisci=True, fonte="tiingo")
    db.registra_strumento("AAPL", nome="Apple", fonte="tiingo", valuta="EUR")
    esiti = _per_titolo(collaudo.controlla(oggi=OGGI, copie=[]))
    assert any("AAPL" in v for v in esiti["Operazioni più vecchie dei cambi salvati"].voci)


def test_simbolo_col_punto_e_cambi_vecchi_nella_stessa_valuta():
    db.salva_serie_macro("FX_USD", pd.Series([1.10] * 5, index=pd.date_range(end=pd.Timestamp(OGGI), periods=5)))
    _op("KO", "acquisto", 60, 1, 60.0, "USD")
    db.salva_prezzi("KO", pd.Series([60.0] * 80, index=pd.date_range(
        end=pd.Timestamp(OGGI - timedelta(days=1)), periods=80)), sostituisci=True, fonte="tiingo")
    db.registra_strumento("KO", nome="Coca-Cola", fonte="tiingo", valuta="USD")
    _op("VWCE.DE", "acquisto", 20, 1, 50.0)
    _prezzi("VWCE.DE", [100.0] * 40)
    esiti = _per_titolo(collaudo.controlla(oggi=OGGI, copie=[]))
    assert any("KO" in v for v in esiti["Operazioni più vecchie dei cambi salvati"].voci)
    voci = esiti["Prezzi delle operazioni lontani dalla chiusura"].voci
    assert any("VWCE.DE" in v and "0,50 volte" in v for v in voci)

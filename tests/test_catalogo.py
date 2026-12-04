"""Ricerca di azioni ed ETF nei registri ufficiali (ESMA, SEC) e scheda Mercati."""

from __future__ import annotations

import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from finanza import catalogo
from finanza.fonti import esma
from finanza.fonti.http import ErroreFonte

DOCS = [
    # due sedi per lo stesso ETF, una per un altro ETF, un'azione
    {"isin": "IE00BK5BQT80", "mic": "XETR", "gnr_full_name": "Vanguard FTSE All-World UCITS ETF USD Accumulating",
     "gnr_cfi_code": "CEOGES", "gnr_notional_curr_code": "USD", "lei": "549300LEI0000000001",
     "mrkt_trdng_start_date": "2019-07-24T00:00:00Z"},
    {"isin": "IE00BK5BQT80", "mic": "ETFP", "gnr_full_name": "Vanguard FTSE All-World UCITS ETF USD Accumulating",
     "gnr_cfi_code": "CEOGES", "gnr_notional_curr_code": "USD", "mrkt_trdng_start_date": "2019-07-25T00:00:00Z"},
    {"isin": "IE00B3RBWM25", "mic": "XAMS", "gnr_full_name": "Vanguard FTSE All-World UCITS ETF USD Distributing",
     "gnr_cfi_code": "CEOIES", "gnr_notional_curr_code": "USD"},
    {"isin": "NL0011585146", "mic": "MTAA", "gnr_full_name": "FERRARI N.V.", "gnr_cfi_code": "ESVUFR",
     "gnr_notional_curr_code": "EUR"},
]


class _Solr(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        self.server.richieste.append(q)
        corpo = json.dumps(self.server.risposta).encode()
        self.send_response(self.server.codice)
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)


@pytest.fixture()
def solr(monkeypatch):
    server = HTTPServer(("127.0.0.1", 0), _Solr)
    server.richieste = []
    server.risposta = {"response": {"numFound": len(DOCS), "docs": DOCS}}
    server.codice = 200
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("LOCALFINANCE_ESMA_URL", f"http://127.0.0.1:{server.server_address[1]}/select")
    yield server
    server.shutdown()
    server.server_close()


def test_descrivi_cfi():
    assert esma.descrivi_cfi("CEOGES")[0] == "ETF" and "accumula" in esma.descrivi_cfi("CEOGES")[1]
    assert "distribuisce" in esma.descrivi_cfi("CEOIES")[1]
    assert esma.descrivi_cfi("ESVUFR") == ("Azione", "Azione ordinaria con diritto di voto.")
    assert esma.descrivi_cfi("EPNXXX")[0] == "Azione"
    assert esma.descrivi_cfi("DBFTFB")[0] == "Altro"


def test_query_maiuscole_e_minuscole_qualsiasi():
    import re
    q = esma.query_inizio("vanguard ftse")
    rx = re.compile(q.split(":", 1)[1].strip("/").replace("\\ ", " "))
    for nome in ("VANGUARD FTSE ALL-WORLD", "Vanguard FTSE All-World UCITS ETF", "vanguard ftse"):
        assert rx.fullmatch(nome)
    assert not rx.fullmatch("iShares Vanguard FTSE")  # «inizia con»
    q2 = esma.query_nome("msci world")
    rx2 = re.compile(q2.split(":", 1)[1].strip("/"))
    assert rx2.fullmatch("iShares Core MSCI World UCITS ETF") and not rx2.fullmatch("MSCI Europe")
    assert esma.query_inizio("S&P 500/x") == "gnr_full_name:/[Ss]\\&[Pp]\\ 500\\/[Xx].*/"


def test_ricerca_lenta_ripiega_sui_nomi_che_iniziano(solr, monkeypatch):
    chiamate = []
    vero = esma._interroga

    def finto(q, filtro, timeout):
        chiamate.append(q)
        if q.startswith("gnr_full_name:/.*"):
            raise ErroreFonte("Il registro ESMA ha un problema temporaneo (errore 504): riprova più tardi.")
        return vero(q, filtro, timeout)

    monkeypatch.setattr(esma, "_interroga", finto)
    r, note = esma.cerca_con_note("vanguard", "etf")
    assert len(chiamate) == 2 and r and note and "inizio del nome" in note[0]


def test_cerca_raggruppa_per_isin_e_ordina(solr):
    r = esma.cerca("vanguard", "etf")
    q = solr.richieste[-1]
    assert q["fq"] == [esma.FILTRI_CFI["etf"]] and q["q"][0].startswith("gnr_full_name:/.*[Vv][Aa][Nn]")
    isin = [s.isin for s in r]
    assert isin.count("IE00BK5BQT80") == 1
    acc = r[0]
    assert acc.isin == "IE00BK5BQT80" and acc.sedi == ["XETR", "ETFP"]  # più sedi → prima
    assert acc.sedi_leggibili == ["Xetra", "Borsa Italiana ETFplus"]
    assert acc.inizio == "2019-07-24" and acc.valuta == "USD" and acc.lei.startswith("5493")


def test_cerca_per_isin_e_errori(solr):
    esma.cerca("ie00bk5bqt80")
    assert solr.richieste[-1]["q"] == ["isin:IE00BK5BQT80"]
    with pytest.raises(ErroreFonte, match="due lettere"):
        esma.cerca("a")
    solr.risposta = {"errore": "strano"}
    with pytest.raises(ErroreFonte, match="formato"):
        esma.cerca("ferrari")
    solr.codice = 500
    with pytest.raises(ErroreFonte):
        esma.cerca("ferrari")


def test_catalogo_europa_usa_e_note(solr, monkeypatch):
    from finanza import chiavi, fondamentali

    elenco = {"AAPL": {"cik": 320193, "nome": "Apple Inc."}, "SPY": {"cik": 884394, "nome": "SPDR S&P 500 ETF TRUST"},
              "RACE": {"cik": 1648416, "nome": "Ferrari N.V."}}
    monkeypatch.setattr(fondamentali, "elenco_societa", lambda percorso=None: elenco)
    monkeypatch.setattr(chiavi, "presente", lambda nome: False)
    r = catalogo.cerca("ferrari", "tutti", "tutte")
    assert [v.origine for v in r["voci"]] and all(v.origine == "ESMA" for v in r["voci"])
    assert r["note"] and "contatto SEC" in r["note"][0]
    with pytest.raises(ErroreFonte, match="contatto SEC"):
        catalogo.cerca("ferrari", "tutti", "usa")
    monkeypatch.setattr(chiavi, "presente", lambda nome: True)
    usa = catalogo.cerca("ferrari", "tutti", "usa")["voci"]
    assert [(v.simbolo, v.tipo, v.codice) for v in usa] == [("RACE", "Azione", "RACE")]
    assert [v.simbolo for v in catalogo.cerca("spdr", "etf", "usa")["voci"]] == ["SPY"]
    assert catalogo.cerca("spdr", "azioni", "usa")["voci"] == []
    assert [v.simbolo for v in catalogo.cerca("aapl", "tutti", "usa")["voci"]] == ["AAPL"]  # per simbolo
    solr.codice = 500
    r = catalogo.cerca("ferrari", "tutti", "tutte")  # l'Europa non risponde: restano gli USA, con la nota
    assert [v.simbolo for v in r["voci"]] == ["RACE"] and r["note"][0].startswith("Europa:")


# ------------------------------------------------------------------ interfaccia

def _voci():
    return [catalogo.Voce("ESMA", "Vanguard FTSE All-World UCITS ETF USD Accumulating", "ETF",
                          "Fondo quotato in borsa (ETF), investe in titoli, accumula i proventi (non distribuisce).",
                          isin="IE00BK5BQT80", valuta="USD", sedi=["Xetra", "Borsa Italiana ETFplus"],
                          inizio="2019-07-24"),
            catalogo.Voce("SEC", "Apple Inc.", "Azione", "Società quotata negli Stati Uniti.", simbolo="AAPL",
                          valuta="USD", sedi=["USA"])]


def test_cerca_strumenti_widget(qtbot, tmp_path):
    from localfinance.cerca_strumenti import CercaStrumenti
    from localfinance.preferenze import Preferenze

    chiamate = []

    def finta(testo, tipo, area):
        chiamate.append((testo, tipo, area))
        return {"voci": _voci(), "note": ["Stati Uniti: nota di prova"]}

    w = CercaStrumenti(Preferenze(str(tmp_path / "p.ini")), cerca=finta)
    qtbot.addWidget(w)
    w.campo.setText("a")
    assert w.cerca() is None and "due lettere" in w.messaggio.text()
    w.campo.setText("vanguard")
    w.cerca()
    qtbot.waitUntil(lambda: w.tabella.rowCount() == 2 and w._lavoro is None, timeout=8000)
    assert chiamate[-1] == ("vanguard", "tutti", "europa")
    assert "nota di prova" in w.messaggio.text()
    assert w.scheda.isVisibleTo(w) and "IE00BK5BQT80" in w.testo_scheda.text()
    assert "Borsa Italiana ETFplus" in w.testo_scheda.text() and "24/07/2019" in w.testo_scheda.text()
    emessi = []
    w.analizza.connect(emessi.append)
    w.pulsante_analizza.click()
    w.tabella.selectRow(1)
    w.pulsante_analizza.click()
    assert emessi == ["IE00BK5BQT80", "AAPL"]
    qtbot.waitUntil(lambda: w._lavoro is None, timeout=3000)
    w.pulsanti_tipo["etf"].click()  # cambiare filtro rifà la ricerca
    qtbot.waitUntil(lambda: len(chiamate) == 2, timeout=5000)
    assert chiamate[-1][1] == "etf"


def test_cerca_strumenti_errore(qtbot, tmp_path):
    from localfinance.cerca_strumenti import CercaStrumenti
    from localfinance.preferenze import Preferenze

    def rotta(*_):
        raise ErroreFonte("Il registro ESMA non è raggiungibile.")

    w = CercaStrumenti(Preferenze(str(tmp_path / "p.ini")), cerca=rotta)
    qtbot.addWidget(w)
    w.campo.setText("ferrari")
    w.cerca()
    qtbot.waitUntil(lambda: "non è raggiungibile" in w.messaggio.text(), timeout=5000)
    assert w.tabella.rowCount() == 0


def test_mercati_schede_ed_esiti(qtbot, tmp_path):
    from localfinance.pagina_mercati import PaginaMercati
    from localfinance.preferenze import Preferenze

    p = PaginaMercati(Preferenze(str(tmp_path / "p.ini")))
    qtbot.addWidget(p)
    assert p.scheda == "cerca"
    p.scegli_scheda("economia")
    assert p.scheda == "economia" and p.vuoto.isVisibleTo(p)
    p.registra_esiti([
        {"codice": "BCE_DFR", "nome": "Tasso sui depositi BCE", "stato": "errore", "dettaglio": "La BCE non risponde."},
        {"codice": "FRED_UST10", "nome": "Treasury 10 anni", "stato": "saltato", "dettaglio": "chiave"},
    ])
    testo = p.esiti_vuoto.text()
    assert "0 indicatori scaricati su 2" in testo and "La BCE non risponde" in testo and "chiave FRED" in testo


def test_finestra_analizza_da_catalogo(qtbot, tmp_path, monkeypatch):
    from localfinance.finestra import FinestraPrincipale
    from localfinance.preferenze import Preferenze

    f = FinestraPrincipale(Preferenze(str(tmp_path / "p.ini")), controllo_connessione=False,
                           copie_automatiche=False, controllo_aggiornamenti=False)
    qtbot.addWidget(f)
    aggiunti, mostrati = [], []
    monkeypatch.setattr(f.pagina_analisi, "aggiungi", lambda codice=None: aggiunti.append(codice))
    monkeypatch.setattr(f.pagina_analisi, "mostra", lambda t: mostrati.append(t))
    f.pagina_mercati.analizzaStrumento.emit("IE00BK5BQT80")
    assert f.sezione_corrente == "analisi" and aggiunti == ["IE00BK5BQT80"]
    from finanza import db
    db.registra_strumento("AAPL", nome="Apple", valuta="USD")
    f.pagina_mercati.analizzaStrumento.emit("AAPL")
    assert mostrati == ["AAPL"]

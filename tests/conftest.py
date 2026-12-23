import gzip
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

import keyring
import pytest
from keyring.backend import KeyringBackend

# L'interfaccia si prova senza schermo.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


class CassaforteInMemoria(KeyringBackend):
    """Cassaforte finta per i test: le chiavi vere di Windows non vengono mai toccate."""
    priority = 1

    def __init__(self):
        super().__init__()
        self.dati = {}

    def get_password(self, servizio, nome):
        return self.dati.get((servizio, nome))

    def set_password(self, servizio, nome, valore):
        self.dati[(servizio, nome)] = valore

    def delete_password(self, servizio, nome):
        from keyring.errors import PasswordDeleteError
        if (servizio, nome) not in self.dati:
            raise PasswordDeleteError("assente")
        del self.dati[(servizio, nome)]


@pytest.fixture(autouse=True)
def cassaforte(monkeypatch):
    from finanza import chiavi as chiavi_nucleo
    from localfinance.servizi import chiavi
    c = CassaforteInMemoria()
    keyring.set_keyring(c)
    monkeypatch.setattr(chiavi, "_preparata", True)
    chiavi_nucleo.registra_lettore(chiavi.leggi)
    yield c
    chiavi_nucleo.registra_lettore(None)


_AGGIORNA_QUOTAZIONI = None


@pytest.fixture(autouse=True)
def niente_quotazioni_automatiche(monkeypatch):
    """Le quotazioni di Mercati in sottofondo (8 secondi dopo l'apertura) non partono da sole nei test:
    finirebbero dentro un altro test. Chi le vuole provare usa `quotazioni_automatiche`."""
    global _AGGIORNA_QUOTAZIONI
    from localfinance.finestra import FinestraPrincipale
    if _AGGIORNA_QUOTAZIONI is None:
        _AGGIORNA_QUOTAZIONI = FinestraPrincipale.aggiorna_quotazioni_se_serve
    monkeypatch.setattr(FinestraPrincipale, "aggiorna_quotazioni_se_serve", lambda self, forza=False: None)
    monkeypatch.setattr(FinestraPrincipale, "aggiorna_seduta_se_serve", lambda self: None)   # prezzi della seduta


@pytest.fixture
def quotazioni_automatiche(monkeypatch):
    from localfinance.finestra import FinestraPrincipale
    monkeypatch.setattr(FinestraPrincipale, "aggiorna_quotazioni_se_serve", _AGGIORNA_QUOTAZIONI)


@pytest.fixture(autouse=True)
def db_temporaneo(tmp_path, monkeypatch):
    """Ogni test usa un database vuoto e un Ollama irraggiungibile, salvo diversa richiesta."""
    monkeypatch.setenv("FINANZA_DB", str(tmp_path / "test.db"))
    monkeypatch.setenv("OLLAMA_HOST", "127.0.0.1:1")  # porta chiusa
    monkeypatch.setenv("LOCALFINANCE_PREFERENZE", str(tmp_path / "preferenze.ini"))
    # niente scritture nelle cartelle vere dell'utente
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    from finanza import db
    db.dimentica_preparazione()
    return tmp_path / "test.db"


# ------------------------------------------------------------ Ollama finto

class _GestoreOllama(BaseHTTPRequestHandler):
    def log_message(self, *a):  # silenzia i log
        pass

    def _rispondi(self, codice, corpo):
        dati = json.dumps(corpo).encode()
        self.send_response(codice)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(dati)))
        self.end_headers()
        self.wfile.write(dati)

    def do_GET(self):
        if self.path == "/api/tags":
            self._rispondi(200, {"models": self.server.modelli})
        else:
            self._rispondi(404, {"error": "non trovato"})

    def do_POST(self):
        lunghezza = int(self.headers.get("Content-Length", 0))
        corpo = json.loads(self.rfile.read(lunghezza).decode())
        self.server.richieste.append(corpo)
        if not self.server.copione:
            self._rispondi(500, {"error": "copione esaurito"})
            return
        voce = self.server.copione.pop(0)
        if isinstance(voce, tuple):  # (codice, corpo)
            self._rispondi(*voce)
        else:
            self._rispondi(200, voce)


@pytest.fixture()
def ollama_finto(monkeypatch):
    server = HTTPServer(("127.0.0.1", 0), _GestoreOllama)
    server.modelli = [{"name": "nomic-embed-text:latest"}, {"name": "qwen3:8b"}, {"name": "llama3.1:8b"}]
    server.copione = []
    server.richieste = []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("OLLAMA_HOST", f"127.0.0.1:{server.server_address[1]}")
    yield server
    server.shutdown()
    server.server_close()


# ------------------------------------------------- fonti dati finte (HTTP)

class _GestoreDati(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        lunghezza = int(self.headers.get("Content-Length", 0))
        corpo = self.rfile.read(lunghezza)
        try:
            corpo = json.loads(corpo.decode("utf-8"))
        except ValueError:
            pass
        self.do_GET(corpo)

    def do_GET(self, corpo=None):
        u = urlparse(self.path)
        self.server.richieste.append(
            {"percorso": u.path, "parametri": {k: v[0] for k, v in parse_qs(u.query).items()},
             "intestazioni": {k.lower(): v for k, v in self.headers.items()}, "corpo": corpo}
        )
        risposta = None
        for prefisso, valore in self.server.rotte.items():
            if u.path == prefisso or u.path.startswith(prefisso.rstrip("*")) and prefisso.endswith("*"):
                risposta = valore
                break
        if risposta is None:
            risposta = (404, "application/json", b'{"detail": "Not found."}')
        if callable(risposta):
            risposta = risposta(self.server.richieste[-1])
        codice, tipo, corpo = risposta
        if isinstance(corpo, (dict, list)):
            corpo = json.dumps(corpo).encode()
        elif isinstance(corpo, str):
            corpo = corpo.encode("utf-8")
        intestazioni = {"Content-Type": tipo}
        if self.server.comprimi and "gzip" in self.headers.get("Accept-Encoding", ""):
            corpo = gzip.compress(corpo)
            intestazioni["Content-Encoding"] = "gzip"
        self.send_response(codice)
        for k, v in intestazioni.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)


@pytest.fixture()
def server_dati(monkeypatch):
    """Server locale che imita tutte le fonti. Le rotte si impostano nel test."""
    from finanza.fonti import alphavantage, bce, eodhd, fred, openfigi, sec, stooq, tiingo, yahoo

    server = HTTPServer(("127.0.0.1", 0), _GestoreDati)
    server.rotte = {}
    server.richieste = []
    server.comprimi = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    server.base = base
    monkeypatch.setattr(bce, "BASE", base + "/bce")
    monkeypatch.setattr(fred, "BASE", base + "/fred")
    monkeypatch.setattr(tiingo, "BASE", base + "/tiingo-api")
    monkeypatch.setattr(sec, "BASE_WWW", base + "/sec-www")
    monkeypatch.setattr(sec, "BASE_DATI", base + "/sec-dati")
    monkeypatch.setattr(stooq, "BASE", base + "/stooq")
    monkeypatch.setattr(alphavantage, "BASE", base + "/av")
    monkeypatch.setattr(eodhd, "BASE", base + "/eodhd")
    monkeypatch.setattr(yahoo, "BASE", base + "/yahoo")
    monkeypatch.setattr(openfigi, "BASE", base + "/figi")
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture(autouse=True)
def niente_rete_vera(monkeypatch):
    """Nessun test deve poter raggiungere internet: le fonti puntano a una porta chiusa."""
    from finanza.fonti import alphavantage, bce, eodhd, fred, openfigi, sec, stooq, tiingo, yahoo

    from finanza.fonti import http as http_fonti

    monkeypatch.setattr(http_fonti, "PAUSE_RIPROVA", (0.0,))  # una riprova, senza attese
    chiuso = "http://127.0.0.1:1"
    for modulo in (stooq, alphavantage, eodhd, yahoo, openfigi):
        monkeypatch.setattr(modulo, "BASE", chiuso)
    monkeypatch.setattr(bce, "BASE", chiuso)
    monkeypatch.setattr(fred, "BASE", chiuso)
    monkeypatch.setattr(tiingo, "BASE", chiuso)
    monkeypatch.setattr(sec, "BASE_WWW", chiuso)
    monkeypatch.setattr(sec, "BASE_DATI", chiuso)

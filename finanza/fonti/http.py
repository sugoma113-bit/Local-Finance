"""Richieste HTTP in sola lettura, con messaggi d'errore comprensibili."""

from __future__ import annotations

import gzip
import json
import logging
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib

AGENTE = "LocalFinance/0.3 (uso personale)"
log = logging.getLogger(__name__)
_LOCALI = {"127.0.0.1", "localhost", "::1"}


class ErroreFonte(Exception):
    """Errore nel dialogo con una fonte dati esterna."""

    previsto = True   # errore spiegato all'utente: nel registro basta il messaggio

    def __init__(self, messaggio: str, codice: int | None = None):
        super().__init__(messaggio)
        self.codice = codice

    @property
    def temporaneo(self) -> bool:
        """Il server era lento o in difficoltà: riprovando più tardi di solito funziona."""
        return self.codice in ERRORI_TEMPORANEI or self.codice == CODICE_TEMPO_SCADUTO


def _apri(url: str):
    host = urllib.parse.urlparse(url).hostname or ""
    if host in _LOCALI:
        # Verso questo computer non si passa mai da un proxy.
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener()


def _dettaglio(corpo: bytes) -> str:
    """Estrae un messaggio d'errore leggibile dal corpo della risposta, se c'è."""
    try:
        testo = corpo.decode("utf-8", errors="replace").strip()
    except Exception:
        return ""
    if not testo:
        return ""
    try:
        dati = json.loads(testo)
    except json.JSONDecodeError:
        return "" if "<" in testo[:200] else testo[:200]
    if isinstance(dati, dict):
        for chiave in ("error_message", "detail", "message", "error", "Error Message"):
            if isinstance(dati.get(chiave), str):
                return dati[chiave][:300]
    return ""


def _decomprimi(corpo: bytes, codifica: str | None) -> bytes:
    codifica = (codifica or "").lower()
    try:
        if "gzip" in codifica:
            return gzip.decompress(corpo)
        if "deflate" in codifica:
            try:
                return zlib.decompress(corpo)
            except zlib.error:
                return zlib.decompress(corpo, -zlib.MAX_WBITS)
    except (OSError, zlib.error) as e:
        raise ErroreFonte("Risposta compressa non leggibile.") from e
    return corpo


def _errore_http(e: urllib.error.HTTPError, nome_fonte: str) -> ErroreFonte:
    try:
        corpo = _decomprimi(e.read(), e.headers.get("Content-Encoding") if e.headers else None)
    except Exception:
        corpo = b""
    dettaglio = _dettaglio(corpo)
    coda = f" ({dettaglio})" if dettaglio else ""
    if e.code in (401, 403):
        msg = f"{nome_fonte} ha negato l'accesso: chiave o contatto mancante, non valido, oppure limite superato{coda}."
    elif e.code == 404:
        msg = f"{nome_fonte} non ha trovato il dato richiesto{coda}."
    elif e.code == 429:
        msg = f"{nome_fonte} segnala troppe richieste: riprova più tardi{coda}."
    elif e.code >= 500:
        msg = f"{nome_fonte} ha un problema temporaneo (errore {e.code}): riprova più tardi."
    else:
        msg = f"{nome_fonte} ha rifiutato la richiesta (errore {e.code}){coda}."
    return ErroreFonte(msg, e.code)


def invia_json(url: str, corpo, intestazioni: dict | None = None, timeout: float = 30,
               nome_fonte: str = "La fonte"):
    """Richiesta POST con corpo JSON (serve a OpenFIGI); restituisce la risposta JSON."""
    dati = json.dumps(corpo).encode("utf-8")
    testa = {"User-Agent": AGENTE, "Content-Type": "application/json", "Accept": "application/json",
             "Accept-Encoding": "gzip, deflate"}
    testa.update(intestazioni or {})
    richiesta = urllib.request.Request(url, data=dati, headers=testa, method="POST")
    try:
        with _apri(url).open(richiesta, timeout=timeout) as r:
            testo = _decomprimi(r.read(), r.headers.get("Content-Encoding")).decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        raise _errore_http(e, nome_fonte) from e
    except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError) as e:
        raise ErroreFonte(
            f"{nome_fonte} non è raggiungibile: controlla la connessione a internet e riprova.") from e
    try:
        return json.loads(testo)
    except json.JSONDecodeError as e:
        raise ErroreFonte(f"{nome_fonte} ha restituito una risposta non valida.") from e


CODICE_CERTIFICATO = -2   # certificato del sito non verificato
CODICE_SENZA_RETE = -3    # nessuna connessione (o nome del sito non trovato)


def errore_di_rete(nome_fonte: str, e: BaseException) -> "ErroreFonte":
    """Messaggio preciso per un errore di rete; il dettaglio tecnico va nel registro."""
    motivo = getattr(e, "reason", e)
    log.warning("%s: errore di rete: %r", nome_fonte, motivo)
    if isinstance(motivo, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY_FAILED" in str(motivo):
        return ErroreFonte(
            f"{nome_fonte}: il certificato di sicurezza del sito non è stato verificato. Succede quando un "
            "antivirus controlla le connessioni HTTPS o con una rete aziendale; riprova, e se continua "
            "controlla le impostazioni dell'antivirus.", CODICE_CERTIFICATO)
    if isinstance(motivo, (socket.timeout, TimeoutError)):
        return ErroreFonte(f"{nome_fonte} non risponde in tempo: riprova più tardi.", CODICE_TEMPO_SCADUTO)
    return ErroreFonte(f"{nome_fonte} non è raggiungibile: controlla la connessione a internet e riprova.",
                       CODICE_SENZA_RETE)


# errori del server che di solito passano da soli: si riprova dopo una pausa (secondi)
ERRORI_TEMPORANEI = {502, 503, 504}
PAUSE_RIPROVA: tuple[float, ...] = (2.0, 6.0)
CODICE_TEMPO_SCADUTO = -1  # nessuna risposta entro il tempo massimo


def scarica(
    url: str,
    parametri: dict | None = None,
    intestazioni: dict | None = None,
    timeout: float = 30,
    nome_fonte: str = "La fonte",
    riprova: bool = True,
) -> bytes:
    """Esegue una richiesta GET e restituisce il corpo della risposta (con `riprova`, gli errori temporanei
    si riprovano dopo una pausa)."""
    if parametri:
        puliti = {k: v for k, v in parametri.items() if v is not None}
        separatore = "&" if "?" in url else "?"
        url = url + separatore + urllib.parse.urlencode(puliti, doseq=True)  # liste = parametro ripetuto
    testa = {"User-Agent": AGENTE, "Accept-Encoding": "gzip, deflate", "Accept": "*/*"}
    testa.update(intestazioni or {})
    richiesta = urllib.request.Request(url, headers=testa, method="GET")
    for tentativo, pausa in enumerate((*(PAUSE_RIPROVA if riprova else ()), None)):
        try:
            with _apri(url).open(richiesta, timeout=timeout) as r:
                return _decomprimi(r.read(), r.headers.get("Content-Encoding"))
        except urllib.error.HTTPError as e:
            if pausa is not None and e.code in ERRORI_TEMPORANEI:
                time.sleep(pausa)
                continue
            raise _errore_http(e, nome_fonte) from e
        except (socket.timeout, TimeoutError) as e:
            if pausa is not None:
                time.sleep(pausa)
                continue
            raise ErroreFonte(f"{nome_fonte} non risponde in tempo: riprova più tardi.",
                              CODICE_TEMPO_SCADUTO) from e
        except (urllib.error.URLError, ConnectionError, OSError) as e:
            motivo = getattr(e, "reason", e)
            if pausa is not None and isinstance(motivo, (socket.timeout, TimeoutError)):
                time.sleep(pausa)
                continue
            raise errore_di_rete(nome_fonte, e) from e
    raise AssertionError("non raggiungibile")  # il ciclo termina sempre con return o raise


def scarica_testo(url: str, parametri=None, intestazioni=None, timeout: float = 30, nome_fonte="La fonte") -> str:
    return scarica(url, parametri, intestazioni, timeout, nome_fonte).decode("utf-8-sig", errors="replace")


def scarica_json(url: str, parametri=None, intestazioni=None, timeout: float = 30, nome_fonte="La fonte"):
    testo = scarica_testo(url, parametri, intestazioni, timeout, nome_fonte)
    try:
        return json.loads(testo)
    except json.JSONDecodeError as e:
        raise ErroreFonte(f"{nome_fonte} ha restituito una risposta non valida.") from e

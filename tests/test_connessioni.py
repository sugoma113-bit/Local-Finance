"""Connessioni: certificati di Windows, errori di rete precisi e «Prova le connessioni»."""

from __future__ import annotations

import logging
import socket
import ssl
import urllib.error

from finanza import diagnostica
from finanza.fonti import http


def test_errori_di_rete_distinti():
    cert = urllib.error.URLError(ssl.SSLCertVerificationError(1, "certificate verify failed: unable to get issuer certificate"))
    e = http.errore_di_rete("BCE", cert)
    assert e.codice == http.CODICE_CERTIFICATO and "certificato" in str(e) and "antivirus" in str(e)
    assert not e.temporaneo
    e = http.errore_di_rete("BCE", urllib.error.URLError(socket.timeout("timed out")))
    assert e.codice == http.CODICE_TEMPO_SCADUTO and e.temporaneo
    e = http.errore_di_rete("BCE", urllib.error.URLError(socket.gaierror(11001, "getaddrinfo failed")))
    assert e.codice == http.CODICE_SENZA_RETE and "connessione" in str(e)


def test_prova_e_riassunto():
    esito = diagnostica.prova("Locale", "http://127.0.0.1:1/", timeout=2)
    assert not esito["ok"] and esito["tipo"] == "rete"
    tutti_rete = [{"ok": False, "tipo": "rete"}] * 3
    assert "senza connessione" in diagnostica.riassunto(tutti_rete)
    assert "antivirus" in diagnostica.riassunto([{"ok": True, "tipo": ""}, {"ok": False, "tipo": "certificato"}])
    assert "riprova più tardi" in diagnostica.riassunto([{"ok": True, "tipo": ""}, {"ok": False, "tipo": "lento"}])
    assert diagnostica.riassunto([{"ok": True, "tipo": ""}]) == "Tutte le connessioni funzionano."


def test_certificati_di_sistema():
    import truststore

    from localfinance.app import usa_certificati_di_sistema
    try:
        assert usa_certificati_di_sistema()
        assert ssl.SSLContext is truststore.SSLContext
    finally:
        truststore.extract_from_ssl()


def test_errori_previsti_senza_traccia(qtbot, caplog):
    from localfinance.lavori import Lavoro
    from localfinance.servizi.aggiornamenti import ErroreAggiornamento

    def fallisce():
        raise ErroreAggiornamento("Non ci sono ancora versioni pubblicate.")

    caplog.set_level(logging.INFO, logger="localfinance.lavori")
    l = Lavoro(fallisce)
    l.start()
    qtbot.waitUntil(l.isFinished, timeout=5000)
    r = [x for x in caplog.records if x.name == "localfinance.lavori"]
    assert r and r[-1].levelno == logging.INFO and r[-1].exc_info is None


def test_pulsante_prova_le_connessioni(qtbot, tmp_path, monkeypatch):
    from localfinance.finestra import FinestraPrincipale
    from localfinance.preferenze import Preferenze

    monkeypatch.setattr(diagnostica, "prova_tutto", lambda: [
        {"nome": "BCE", "uso": "cambi", "ok": False, "tipo": "certificato", "secondi": 0.2,
         "messaggio": "BCE: il certificato di sicurezza del sito non è stato verificato."},
        {"nome": "GitHub", "uso": "aggiornamenti", "ok": True, "tipo": "", "secondi": 0.4, "messaggio": "risponde"}])
    f = FinestraPrincipale(Preferenze(str(tmp_path / "p.ini")), controllo_connessione=False,
                           copie_automatiche=False, controllo_aggiornamenti=False)
    qtbot.addWidget(f)
    pd_ = f.pagina_dati
    lavoro = pd_.prova_connessioni()
    qtbot.waitUntil(lavoro.isFinished, timeout=5000)
    qtbot.waitUntil(lambda: pd_.pulsante_prova_rete.isEnabled(), timeout=5000)
    testo = pd_.esito_rete.text()
    assert "certificato" in testo and "GitHub" in testo and "0,4 s" in testo and "antivirus" in testo


def test_errori_leggibili_sono_previsti():
    """Ogni errore con un messaggio per l'utente va nel registro senza la traccia completa."""
    from finanza import bilancio, dati, estratti, operazioni
    from finanza.fonti.http import ErroreFonte
    from localfinance.servizi.copie import ErroreCopia

    for classe in (ErroreFonte, bilancio.ErroreBilancio, dati.ErroreDati, estratti.ErroreEstratto,
                   operazioni.ErroreOperazione, ErroreCopia):
        assert classe.previsto is True, classe

"""«Prova le connessioni»: una richiesta piccola a ogni servizio online usato dall'app, per capire subito
se un problema dipende dalla rete, dal certificato o dal servizio stesso."""

from __future__ import annotations

import time

from .fonti import http

# (nome, indirizzo di prova, a cosa serve) — richieste leggere, senza chiavi
SERVIZI = (
    ("BCE", "https://data-api.ecb.europa.eu/service/data/EXR/D.USD.EUR.SP00.A?lastNObservations=1&format=csvdata",
     "cambi, tassi e inflazione"),
    ("ESMA", "https://registers.esma.europa.eu/solr/esma_registers_firds/select?q=isin:IE00BK5BQT80&rows=0&wt=json",
     "ricerca di azioni ed ETF"),
    ("GitHub", "https://api.github.com/zen", "aggiornamenti dell'app"),
)


def prova(nome: str, url: str, timeout: float = 15) -> dict:
    inizio = time.monotonic()
    try:   # una prova sola, senza riprovare: deve dire com'è la rete adesso
        http.scarica(url, timeout=timeout, nome_fonte=nome, riprova=False)
    except http.ErroreFonte as e:
        tipo = {http.CODICE_CERTIFICATO: "certificato", http.CODICE_SENZA_RETE: "rete",
                http.CODICE_TEMPO_SCADUTO: "lento"}.get(e.codice, "servizio")
        return {"nome": nome, "ok": False, "tipo": tipo, "messaggio": str(e),
                "secondi": time.monotonic() - inizio}
    return {"nome": nome, "ok": True, "tipo": "", "messaggio": "risponde", "secondi": time.monotonic() - inizio}


def prova_tutto(servizi=SERVIZI) -> list[dict]:
    esiti = []
    for nome, url, uso in servizi:
        e = prova(nome, url)
        e["uso"] = uso
        esiti.append(e)
    return esiti


def riassunto(esiti: list[dict]) -> str:
    falliti = [e for e in esiti if not e["ok"]]
    if not falliti:
        return "Tutte le connessioni funzionano."
    if all(e["tipo"] == "rete" for e in esiti):
        return "Nessun servizio raggiungibile: il computer sembra senza connessione a internet."
    if any(e["tipo"] == "certificato" for e in falliti):
        return ("Alcuni siti non superano la verifica del certificato: di solito è un antivirus che controlla "
                "le connessioni HTTPS. Aggiungi Local Finance alle eccezioni dell'antivirus.")
    return "Alcuni servizi non rispondono adesso: di solito si risolve da solo, riprova più tardi."

"""Assistente locale basato su Ollama, con le skill dell'app come strumenti.

Il modello linguistico NON legge i dati grezzi e NON fa i conti: sceglie una
skill (vedi skill.py), il programma la esegue sul tuo computer e gli restituisce
un riepilogo compatto, che lui spiega in italiano. La comunicazione con Ollama
avviene solo su questo computer (127.0.0.1), salvo che tu imposti la variabile
OLLAMA_HOST. Le skill non usano mai la rete.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import date
from typing import Callable
from urllib.parse import urlparse

from . import dati, db, skill

MAX_MESSAGGI = 16  # quanti messaggi recenti si rimandano al modello
MAX_CARATTERI_STRUMENTO = 7000
CONTESTO_TOKEN = 8192


class ErroreOllama(Exception):
    """Ollama non raggiungibile o risposta non valida."""

    previsto = True   # errore spiegato all'utente: nel registro basta il messaggio


SISTEMA = (
    "Sei l'assistente analista di un'app di finanza personale che gira sul computer dell'utente. "
    "Rispondi sempre in italiano, in modo chiaro, concreto e breve (di norma meno di 180 parole).\n"
    "Regole:\n"
    "1) Ogni numero deve venire dagli strumenti: non inventare e non calcolare a mente. Se serve un dato, "
    "chiama lo strumento adatto; se lo strumento segnala un errore o un dato mancante, dillo all'utente.\n"
    "2) Riporta i numeri così come li ricevi, con la loro unità, e indica le ipotesi usate "
    "(strumento, anni, importi, stop).\n"
    "3) Non dire cosa comprare o vendere e non dare consigli personalizzati: presenta dati, confronti, "
    "rischi e punti di attenzione. La decisione è dell'utente.\n"
    "4) Simulazioni e verifiche storiche descrivono scenari e passato, non il futuro: ricordalo in una frase.\n"
    "5) Se i dati sono fittizi (serie DEMO) dillo.\n"
    "6) Se la domanda è generica o manca un'informazione necessaria, chiedi un chiarimento invece di tirare a indovinare."
)

SISTEMA_COMMENTO = (
    "Sei un analista che spiega una scheda a un investitore non esperto. Scrivi in italiano, in 5-7 frasi brevi. "
    "Usa SOLO i numeri presenti nei dati forniti, senza aggiungerne altri. Metti in evidenza: andamento, rischio, "
    "tendenza, punti di attenzione. Non dire se comprare o vendere. Chiudi ricordando che il passato non "
    "garantisce il futuro."
)


# ------------------------------------------------------------------ rete

def url_base() -> str:
    v = os.environ.get("OLLAMA_HOST", "").strip() or "http://127.0.0.1:11434"
    if "://" not in v:
        v = "http://" + v
    p = urlparse(v)
    if p.port is None:
        v = f"{p.scheme}://{p.hostname}:11434"
    return v.rstrip("/")


# Connessione diretta, senza passare da eventuali proxy di sistema.
_APRI = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _richiesta(percorso: str, corpo: dict | None = None, url: str | None = None, timeout: float = 10):
    indirizzo = (url or url_base()) + percorso
    intestazioni = {}
    dati_ = None
    if corpo is not None:
        dati_ = json.dumps(corpo).encode("utf-8")
        intestazioni["Content-Type"] = "application/json"
    req = urllib.request.Request(indirizzo, data=dati_, headers=intestazioni,
                                 method="POST" if dati_ is not None else "GET")
    try:
        with _APRI.open(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            dettaglio = json.loads(e.read().decode("utf-8")).get("error", "")
        except Exception:
            dettaglio = ""
        if "does not support tools" in str(dettaglio):
            raise ErroreOllama(
                "Questo modello non sa usare gli strumenti dell'app. Scegline un altro dal menu "
                "(per esempio qwen3:8b o llama3.1:8b)."
            ) from e
        raise ErroreOllama(f"Ollama ha risposto con un errore ({e.code}). {dettaglio}".strip()) from e
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
        raise ErroreOllama(
            "Non riesco a contattare Ollama. Controlla che sia avviato "
            "(icona vicino all'orologio) e riprova."
        ) from e
    except json.JSONDecodeError as e:
        raise ErroreOllama("Risposta non valida da Ollama.") from e


def modelli_disponibili(url: str | None = None, timeout: float = 3) -> list[str]:
    risp = _richiesta("/api/tags", None, url, timeout)
    return sorted(m["name"] for m in risp.get("models", []) if m.get("name"))


def modello_predefinito(nomi: list[str]) -> str | None:
    utili = [n for n in nomi if "embed" not in n.lower()]
    for preferito in ("qwen3", "llama3.1", "llama3", "mistral", "gemma3"):
        for n in utili:
            if n.lower().startswith(preferito):
                return n
    return utili[0] if utili else None


# -------------------------------------------------------------- strumenti

def esegui_strumento(nome: str, argomenti: dict, percorso=None) -> dict:
    return skill.esegui(nome, argomenti, percorso)


def _accorcia(valore, massimo_elementi: int = 25):
    """Taglia le liste troppo lunghe: i modelli locali hanno poca memoria di contesto."""
    if isinstance(valore, dict):
        return {k: _accorcia(v, massimo_elementi) for k, v in valore.items()}
    if isinstance(valore, list):
        tagliata = [_accorcia(v, massimo_elementi) for v in valore[:massimo_elementi]]
        if len(valore) > massimo_elementi:
            tagliata.append(f"… e altri {len(valore) - massimo_elementi} elementi non mostrati")
        return tagliata
    return valore


def _per_il_modello(risultato: dict) -> str:
    testo = json.dumps(_accorcia(risultato), ensure_ascii=False, default=str)
    if len(testo) > MAX_CARATTERI_STRUMENTO:
        testo = json.dumps(_accorcia(risultato, 8), ensure_ascii=False, default=str)
    if len(testo) > MAX_CARATTERI_STRUMENTO:
        testo = testo[:MAX_CARATTERI_STRUMENTO] + " …(risultato troncato)"
    return testo


def contesto(percorso=None, oggi: date | None = None) -> str:
    """Poche righe che dicono al modello che cosa c'è nell'app in questo momento."""
    nomi = dati.nomi_disponibili(percorso)
    mostrati = ", ".join(nomi[:30]) + (f" e altri {len(nomi) - 30}" if len(nomi) > 30 else "")
    n_posizioni = len(db.carica_posizioni(percorso))
    return (
        f"Data di oggi: {(oggi or date.today()):%d/%m/%Y}.\n"
        f"Strumenti con prezzi salvati: {mostrati}.\n"
        f"Portafoglio dell'utente: posizioni salvate = {n_posizioni}"
        + (" (si può usare «Il mio portafoglio» come strumento)." if n_posizioni else ".")
    )


# ------------------------------------------------------------------- chat

@dataclass
class Risposta:
    testo: str
    messaggi: list = field(default_factory=list)
    traccia: list = field(default_factory=list)


def _pulisci(testo: str) -> str:
    testo = re.sub(r"<think>.*?</think>", "", testo or "", flags=re.S)
    testo = re.sub(r"^.*?</think>", "", testo, flags=re.S) if "</think>" in testo else testo
    return testo.strip()


def _riduci(messaggi: list[dict], massimo: int = MAX_MESSAGGI) -> list[dict]:
    """Tiene gli ultimi messaggi, partendo sempre da una domanda dell'utente."""
    if len(messaggi) <= massimo:
        return list(messaggi)
    coda = messaggi[-massimo:]
    for i, m in enumerate(coda):
        if m.get("role") == "user":
            return coda[i:]
    return [m for m in messaggi if m.get("role") == "user"][-1:]


def _chiamate_nel_testo(testo: str) -> list[dict]:
    """Alcuni modelli scrivono la chiamata allo strumento come testo JSON: la si riconosce qui."""
    t = testo.strip()
    blocco = re.search(r"```(?:json)?\s*(.*?)```", t, flags=re.S)
    if blocco:
        t = blocco.group(1).strip()
    if not (t.startswith("{") or t.startswith("[")):
        return []
    try:
        dati_ = json.loads(t)
    except json.JSONDecodeError:
        return []
    voci = dati_ if isinstance(dati_, list) else [dati_]
    chiamate = []
    for v in voci:
        if not isinstance(v, dict):
            return []
        nome = v.get("name") or (v.get("function") or {}).get("name")
        argomenti = v.get("arguments", v.get("parameters", (v.get("function") or {}).get("arguments", {})))
        if nome not in skill.SKILL and nome not in skill.ALIAS:
            return []
        chiamate.append({"function": {"name": nome, "arguments": argomenti or {}}})
    return chiamate


def chiedi(
    messaggi: list[dict],
    modello: str,
    url: str | None = None,
    max_giri: int = 6,
    timeout: float = 300,
    percorso=None,
    su_passo: Callable[[str], None] | None = None,
) -> Risposta:
    """Invia la conversazione a Ollama gestendo le chiamate alle skill.

    `messaggi` è la conversazione senza il messaggio di sistema. `su_passo`,
    se indicato, viene chiamato con il titolo di ogni skill eseguita.
    """
    conversazione = [m for m in messaggi if m.get("role") != "system"]
    sistema = {"role": "system", "content": SISTEMA + "\n\n" + contesto(percorso)}
    traccia: list[dict] = []
    strumenti = skill.strumenti_ollama()

    for _ in range(max_giri):
        risp = _richiesta(
            "/api/chat",
            {
                "model": modello,
                "messages": [sistema] + _riduci(conversazione),
                "tools": strumenti,
                "stream": False,
                "options": {"temperature": 0.2, "num_ctx": CONTESTO_TOKEN},
            },
            url,
            timeout,
        )
        msg = risp.get("message") or {}
        contenuto = msg.get("content") or ""
        chiamate = msg.get("tool_calls") or []
        if not chiamate:
            chiamate = _chiamate_nel_testo(_pulisci(contenuto))
            if chiamate:
                contenuto = ""
        voce = {"role": "assistant", "content": contenuto}
        if chiamate:
            voce["tool_calls"] = chiamate
        conversazione.append(voce)

        if not chiamate:
            testo = _pulisci(contenuto) or (
                "Il modello non ha prodotto una risposta. Riprova o scegli un altro modello."
            )
            return Risposta(testo, conversazione, traccia)

        for ch in chiamate:
            f = ch.get("function") or {}
            nome = f.get("name", "")
            args = f.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {}
            if su_passo:
                titolo = (skill.SKILL.get(nome) or skill.SKILL.get(skill.ALIAS.get(nome, "")))
                su_passo(titolo.titolo if titolo else nome)
            risultato = skill.esegui(nome, args, percorso)
            traccia.append({"strumento": nome, "argomenti": args, "risultato": risultato})
            conversazione.append({"role": "tool", "tool_name": nome, "content": _per_il_modello(risultato)})

    return Risposta(
        "Non sono riuscito a completare la richiesta (troppi passaggi). Prova a formularla in modo più semplice.",
        conversazione,
        traccia,
    )


def commenta_scheda(scheda_compatta: dict, modello: str, url: str | None = None, timeout: float = 300) -> str:
    """Chiede al modello un commento discorsivo a una scheda già calcolata."""
    risp = _richiesta(
        "/api/chat",
        {
            "model": modello,
            "messages": [
                {"role": "system", "content": SISTEMA_COMMENTO},
                {"role": "user", "content": "Dati della scheda (percentuali già in %):\n"
                 + json.dumps(scheda_compatta, ensure_ascii=False, default=str)},
            ],
            "stream": False,
            "options": {"temperature": 0.2, "num_ctx": CONTESTO_TOKEN},
        },
        url,
        timeout,
    )
    testo = _pulisci(((risp.get("message") or {}).get("content")) or "")
    if not testo:
        raise ErroreOllama("Il modello non ha prodotto un commento. Riprova o scegli un altro modello.")
    return testo

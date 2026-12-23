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
    controlli: dict = field(default_factory=dict)   # con chiedi_con_verifica: numeri, problemi, fonti, ruoli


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


# ------------------------------------------------- rete di tre ruoli (tappa I)
#
# 1) l'analista risponde usando gli strumenti dell'app (chiedi, qui sopra);
# 2) il programma controlla che ogni numero della risposta sia nei dati degli strumenti, poi il verificatore
#    (lo stesso modello, con un altro compito) segnala affermazioni non sostenute, consigli e ipotesi mancanti;
# 3) solo se ci sono problemi, il critico riscrive la risposta correggendoli. La riga delle fonti la scrive il
#    programma, non il modello. Tutto in locale, uno dopo l'altro: niente modelli in parallelo.

SISTEMA_VERIFICATORE = (
    "Sei il VERIFICATORE di un'app di finanza personale. Ricevi la domanda dell'utente, i DATI restituiti dagli "
    "strumenti dell'app (l'unica fonte valida) e la BOZZA di risposta dell'analista. Il programma ha già "
    "controllato i numeri e ti dice quali non ha trovato nei dati. Controlla: 1) che ogni affermazione sia "
    "sostenuta dai dati; 2) che non ci siano consigli di comprare o vendere; 3) che ipotesi e limiti importanti "
    "siano detti (simulazioni e passato non sono il futuro; dati DEMO). Rispondi SOLO con JSON nella forma "
    '{"esito": "ok" oppure "da_correggere", "problemi": ["frase breve", ...]}. Se è tutto corretto: '
    '{"esito": "ok", "problemi": []}.'
)

SISTEMA_CRITICO = (
    "Sei il REVISORE CRITICO di un'app di finanza personale. Scrivi in italiano la risposta finale per "
    "l'utente partendo dalla BOZZA e correggendo i PROBLEMI segnalati. Regole: usa solo numeri presenti nei DATI "
    "(togli quelli non trovati, non inventarne); non dire cosa comprare o vendere; aggiungi in una frase il rischio "
    "o il limite principale; resta sotto le 200 parole; non scrivere la riga delle fonti (la aggiunge l'app). "
    "Scrivi solo la risposta, senza premesse."
)

_DATA = re.compile(r"\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b|\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}:\d{2}\b")
_NUMERO = re.compile(r"(?<![\w.,])([-+−]?)(\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?)(\s?%)?")


def _valore(testo: str) -> tuple[float, int]:
    """«1.234,5» → (1234.5, 1 decimale). «12.5» (punto decimale) → 12.5. Ritorna anche i decimali scritti."""
    if "," in testo:
        intero, dec = testo.replace(".", "").split(",", 1)
        return float(f"{intero}.{dec}"), len(dec)
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", testo):
        return float(testo.replace(".", "")), 0
    return float(testo), len(testo.split(".", 1)[1]) if "." in testo else 0


def numeri_nel_testo(testo: str) -> list[dict]:
    """Numeri scritti nella risposta (formato italiano), senza date, orari, anni e numeri di elenco."""
    pulito = _DATA.sub(" ", testo or "")
    pulito = re.sub(r"(?m)^\s*\d+[.)]\s", " ", pulito)   # «1. » «2) » all'inizio di una riga
    trovati = []
    for m in _NUMERO.finditer(pulito):
        segno, corpo, perc = m.group(1), m.group(2), bool(m.group(3))
        try:
            v, decimali = _valore(corpo)
        except ValueError:
            continue
        if not perc and decimali == 0 and (1900 <= v <= 2100 or v <= 12):
            continue   # anni e numeri piccoli (anni di durata, mesi, quante voci): non sono dati da verificare
        trovati.append({"testo": (segno + corpo + ("%" if perc else "")).replace("−", "-"),
                        "valore": -v if segno in ("-", "−") else v, "percento": perc, "decimali": decimali})
    return trovati


def numeri_nei_dati(valore, raccolti: list[float] | None = None) -> list[float]:
    """Tutti i numeri presenti nei risultati e negli argomenti degli strumenti (anche dentro i testi)."""
    raccolti = [] if raccolti is None else raccolti
    if isinstance(valore, bool) or valore is None:
        return raccolti
    if isinstance(valore, (int, float)):
        if valore == valore:
            raccolti.append(float(valore))
    elif isinstance(valore, dict):
        for v in valore.values():
            numeri_nei_dati(v, raccolti)
    elif isinstance(valore, (list, tuple)):
        for v in valore:
            numeri_nei_dati(v, raccolti)
    elif isinstance(valore, str) and any(c.isdigit() for c in valore):
        raccolti.extend(n["valore"] for n in numeri_nel_testo(valore))
        for m in re.finditer(r"-?\d+(?:\.\d+)?", valore):   # numeri scritti all'inglese nei testi degli strumenti
            try:
                raccolti.append(float(m.group()))
            except ValueError:
                pass
    return raccolti


def _corrisponde(n: dict, dati_: list[float]) -> bool:
    v, dec = abs(n["valore"]), n["decimali"]
    tolleranza = 0.5 * 10 ** -dec + 1e-9   # «12,3» va bene per 12,25…12,35
    candidati = []
    for c in dati_:
        c = abs(c)
        candidati.append(c)
        if n["percento"] or c < 1.5:
            candidati.append(c * 100)        # 0,123 nei dati = 12,3% nella risposta
    return any(abs(v - c) <= tolleranza or (c > 0 and abs(v - c) / c <= 0.005) for c in candidati)


def controlla_numeri(testo: str, traccia: list[dict]) -> dict:
    """Quanti numeri della risposta si ritrovano nei dati degli strumenti, e quali no."""
    dati_ = []
    for passo in traccia:
        numeri_nei_dati(passo.get("risultato"), dati_)
        numeri_nei_dati(passo.get("argomenti"), dati_)
    numeri = numeri_nel_testo(testo)
    mancanti = [n["testo"] for n in numeri if not _corrisponde(n, dati_)]
    return {"totale": len(numeri), "trovati": len(numeri) - len(mancanti), "non_trovati": mancanti}


def fonti(traccia: list[dict]) -> list[str]:
    """Le skill usate, nell'ordine, con il loro titolo (sono la fonte di ogni numero)."""
    visti: dict[str, None] = {}
    for passo in traccia:
        nome = passo.get("strumento", "")
        s = skill.SKILL.get(nome) or skill.SKILL.get(skill.ALIAS.get(nome, ""))
        titolo = s.titolo if s else nome
        args = passo.get("argomenti") or {}
        dettaglio = next((str(v) for k, v in args.items() if k in ("ticker", "strumento", "simbolo", "nome") and v),
                         "")
        voce = f"«{titolo}»" + (f" ({dettaglio})" if dettaglio else "")
        if isinstance(passo.get("risultato"), dict) and passo["risultato"].get("errore"):
            voce += " – non riuscito"
        visti[voce] = None
    return list(visti)


def _json_dal_testo(testo: str) -> dict:
    t = _pulisci(testo)
    blocco = re.search(r"\{.*\}", t, flags=re.S)
    if not blocco:
        return {}
    try:
        v = json.loads(blocco.group(0))
        return v if isinstance(v, dict) else {}
    except json.JSONDecodeError:
        return {}


def _dati_per_ruoli(traccia: list[dict]) -> str:
    if not traccia:
        return "(nessuno strumento usato: nessun dato)"
    return "\n".join(f"- {p.get('strumento')} {json.dumps(p.get('argomenti') or {}, ensure_ascii=False)}: "
                     f"{_per_il_modello(p.get('risultato') or {})}" for p in traccia)


def _parla(sistema: str, utente: str, modello: str, url: str | None, timeout: float, formato_json: bool) -> str:
    corpo = {"model": modello, "messages": [{"role": "system", "content": sistema},
                                            {"role": "user", "content": utente}],
             "stream": False, "options": {"temperature": 0.1, "num_ctx": CONTESTO_TOKEN}}
    if formato_json:
        corpo["format"] = "json"
    risp = _richiesta("/api/chat", corpo, url, timeout)
    return ((risp.get("message") or {}).get("content")) or ""


def chiedi_con_verifica(
    messaggi: list[dict],
    modello: str,
    url: str | None = None,
    timeout: float = 300,
    percorso=None,
    su_passo: Callable[[str], None] | None = None,
    modello_verifica: str | None = None,
) -> Risposta:
    """Come chiedi, più verificatore e critico. In risposta.controlli: numeri controllati, problemi, fonti e
    quali ruoli hanno lavorato. modello_verifica: un secondo modello per verificatore e critico (facoltativo)."""
    avvisa = su_passo or (lambda _t: None)
    avvisa("Analista: preparo la risposta")
    bozza = chiedi(messaggi, modello, url, timeout=timeout, percorso=percorso,
                   su_passo=lambda t: avvisa(f"Analista: uso «{t}»"))
    domanda = next((m.get("content", "") for m in reversed(messaggi) if m.get("role") == "user"), "")
    numeri = controlla_numeri(bozza.testo, bozza.traccia)
    controlli = {"ruoli": ["analista"], "numeri": numeri, "problemi": [], "corretta": False,
                 "fonti": fonti(bozza.traccia), "esito": "ok"}
    bozza.controlli = controlli
    if numeri["totale"] == 0 and not bozza.traccia:
        return bozza   # saluto o domanda di chiarimento: niente da verificare
    secondo = modello_verifica or modello
    dati_testo = _dati_per_ruoli(bozza.traccia)
    avvisa("Verificatore: controllo numeri e affermazioni")
    richiesta = (f"DOMANDA:\n{domanda}\n\nDATI:\n{dati_testo}\n\nBOZZA:\n{bozza.testo}\n\n"
                 f"NUMERI DELLA BOZZA NON TROVATI NEI DATI (controllo del programma): "
                 f"{', '.join(numeri['non_trovati']) or 'nessuno'}")
    giudizio = _json_dal_testo(_parla(SISTEMA_VERIFICATORE, richiesta, secondo, url, timeout, True))
    controlli["ruoli"].append("verificatore")
    problemi = [str(p).strip() for p in (giudizio.get("problemi") or []) if str(p).strip()][:6]
    if numeri["non_trovati"]:
        problemi.insert(0, "Numeri non trovati nei dati: " + ", ".join(numeri["non_trovati"]))
    controlli["problemi"] = problemi
    da_correggere = bool(problemi) or str(giudizio.get("esito", "ok")).lower() != "ok"
    if not da_correggere:
        return bozza
    avvisa("Critico: correggo la risposta")
    finale = _pulisci(_parla(SISTEMA_CRITICO, richiesta + "\n\nPROBLEMI:\n- " + "\n- ".join(problemi or ["vedi sopra"]),
                             secondo, url, timeout, False))
    controlli["ruoli"].append("critico")
    dopo = controlla_numeri(finale, bozza.traccia)
    if not finale or len(dopo["non_trovati"]) > len(numeri["non_trovati"]):
        # il critico ha peggiorato le cose: resta la bozza, con l'avviso dei numeri da controllare
        controlli["esito"] = "da_controllare"
        return bozza
    controlli.update({"numeri": dopo, "corretta": True, "esito": "ok" if not dopo["non_trovati"] else "da_controllare"})
    conversazione = list(bozza.messaggi)
    if conversazione and conversazione[-1].get("role") == "assistant":
        conversazione[-1] = {**conversazione[-1], "content": finale}
    r = Risposta(finale, conversazione, bozza.traccia)
    r.controlli = controlli
    return r

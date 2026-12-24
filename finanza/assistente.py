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
    "5) Se i dati sono fittizi (serie DEMO) dillo. Se un prezzo è provvisorio (seduta in corso) dillo.\n"
    "7) Indica sempre la valuta degli importi; guadagni e rendimenti sono lordi, senza tasse e costi. "
    "Scrivi i numeri in cifre.\n"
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
    resto = v.split("://", 1)[1]
    if resto.startswith("::1") or resto == "::" or resto.startswith(":::"):   # IPv6 senza parentesi quadre
        porta = resto[4:] if resto.startswith("::1:") else ""
        v = v.split("://", 1)[0] + "://[::1]" + (f":{porta}" if porta else "")
    p = urlparse(v)
    if p.hostname in ("0.0.0.0", "::"):   # «tutte le schede di rete» sul server = questo computer per chi chiede
        v = f"{p.scheme}://127.0.0.1" + (f":{p.port}" if p.port else "")
    p = urlparse(v)
    if p.port is None:
        host = f"[{p.hostname}]" if ":" in (p.hostname or "") else p.hostname
        v = f"{p.scheme}://{host}:11434"
    return v.rstrip("/")


# Connessione diretta, senza passare da eventuali proxy di sistema.
_APRI = urllib.request.build_opener(urllib.request.ProxyHandler({}))


_LOCALI = {"127.0.0.1", "localhost", "::1"}


def indirizzo_permesso(url: str) -> bool:
    """I dati del portafoglio vanno solo a Ollama su questo computer. Un computer della rete di casa (192.168…,
    10…, 172.16–31…) solo se l'hai chiesto con LOCALFINANCE_OLLAMA_RETE_LOCALE=1; un indirizzo su internet mai."""
    import ipaddress
    host = (urlparse(url).hostname or "").lower()
    if host in _LOCALI:
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False   # un nome (ollama.example.com) potrebbe essere ovunque
    if ip.is_loopback:
        return True
    return ip.is_private and os.environ.get("LOCALFINANCE_OLLAMA_RETE_LOCALE", "") == "1"


def _richiesta(percorso: str, corpo: dict | None = None, url: str | None = None, timeout: float = 10):
    base = url or url_base()
    if not indirizzo_permesso(base):
        raise ErroreOllama(
            f"Per proteggere i tuoi dati l'assistente parla solo con Ollama su questo computer, non con {base}. "
            "Togli la variabile OLLAMA_HOST (o usa 127.0.0.1).")
    indirizzo = base + percorso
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
        spiegazione = ""
        if "memory" in str(dettaglio).lower():
            spiegazione = "Il PC non ha abbastanza memoria per questo modello: scegline uno più piccolo. "
        elif "not found" in str(dettaglio).lower():
            spiegazione = "Il modello non è installato: scaricalo con «ollama pull» o scegline un altro. "
        if spiegazione:   # spiegato in italiano: il testo tecnico di Ollama finisce solo nel registro
            raise ErroreOllama(spiegazione.strip()) from e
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
    "siano detti (simulazioni e passato non sono il futuro; dati DEMO; prezzi provvisori); 4) che ogni numero sia "
    "riferito al titolo giusto, con il segno giusto (guadagno o perdita, salita o discesa), la valuta giusta e "
    "l'unità giusta (euro, percentuale, punti). Rispondi SOLO con JSON nella forma "
    '{"esito": "ok" oppure "da_correggere", "problemi": ["frase breve", ...]}. Se è tutto corretto: '
    '{"esito": "ok", "problemi": []}.'
)

SISTEMA_CRITICO = (
    "Sei il REVISORE CRITICO di un'app di finanza personale. Scrivi in italiano la risposta finale per "
    "l'utente partendo dalla BOZZA e correggendo i PROBLEMI segnalati. Regole: usa solo numeri presenti nei DATI "
    "(togli quelli non trovati, non inventarne) e non cambiarne segno, valuta o unità; non dire cosa comprare o "
    "vendere; aggiungi in una frase il rischio "
    "o il limite principale; resta sotto le 200 parole; non scrivere la riga delle fonti (la aggiunge l'app). "
    "Scrivi solo la risposta, senza premesse."
)

_MESI = ("gennaio|febbraio|marzo|aprile|maggio|giugno|luglio|agosto|settembre|ottobre|novembre|dicembre|"
         "gen|feb|mar|apr|mag|giu|lug|ago|set|ott|nov|dic")
_DATA = re.compile(r"\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b|\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}:\d{2}\b"
                   rf"|\b\d{{1,2}}\s+(?:{_MESI})\b\.?(?:\s+\d{{4}})?", re.I)
_NOMI_CON_NUMERI = re.compile(r"S&P\s*500|Stoxx\s*\d+|FTSE\s+(?:MIB|100|250)|DAX\s*\d*|Nasdaq[\s-]*\d+|"
                              r"Russell\s*\d+|CAC\s*40|IBEX\s*35|Nikkei\s*225|MSCI\s+\w+|\b[A-Z]{2,5}\d+\b", re.I)
_NUMERO = re.compile(r"(?<![\w.,])([-+−]?)(\d{1,3}(?:,\d{3})+\.\d+|\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?)"
                     r"(\s?%|\s?punti(?: percentuali)?)?(\s*(?:mila|milioni|miliardi|mln|mld)\b)?"
                     r"(\s*(?:€|euro|\$|usd|dollari|eur|gbp|chf|sterline|franchi))?", re.I)
_SEGNO_MENO = re.compile(r"(perd|pers|cal[oa]|sces|ribass|negativ|in rosso|diminu|crollat|giù)\w*\s+(?:\w+\s+){0,3}$",
                         re.I)
_SEGNO_PIU = re.compile(r"(guadagn|salit|sale\b|rialz|positiv|in verde|aument|crescit|cresciut|su di)\w*\s+"
                        r"(?:\w+\s+){0,3}$", re.I)
_MOLTIPLICATORI = {"mila": 1e3, "milioni": 1e6, "mln": 1e6, "miliardi": 1e9, "mld": 1e9}
_CHIAVI_PERCENTUALI = ("pct", "percent", "rendimento", "volatil", "prob", "peso", "variazione", "drawdown",
                       "perdita_massima", "tasso", "inflazione", "cagr")


def _valore(testo: str) -> tuple[float, int]:
    """«1.234,5» → (1234.5, 1 decimale). «12.5» (punto decimale) → 12.5. «1,234.56» (all'inglese) → 1234.56.
    Ritorna anche i decimali scritti."""
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+\.\d+", testo):
        intero, dec = testo.replace(",", "").split(".", 1)
        return float(f"{intero}.{dec}"), len(dec)
    if "," in testo:
        intero, dec = testo.replace(".", "").split(",", 1)
        return float(f"{intero}.{dec}"), len(dec)
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", testo):
        return float(testo.replace(".", "")), 0
    return float(testo), len(testo.split(".", 1)[1]) if "." in testo else 0


def numeri_nel_testo(testo: str) -> list[dict]:
    """Numeri scritti nella risposta (formato italiano o inglese), senza date, orari, anni, nomi di indici e
    numeri di elenco. Per ogni numero: valore, se è una percentuale o un importo, e il verso atteso (+1 se la
    frase dice guadagno/salita, -1 se perdita/discesa o se c'è il segno meno, None se non si sa)."""
    pulito = _DATA.sub(" ", testo or "")
    pulito = _NOMI_CON_NUMERI.sub(" ", pulito)
    pulito = re.sub(r"(?m)^\s*\d+[.)]\s", " ", pulito)   # «1. » «2) » all'inizio di una riga
    trovati = []
    for m in _NUMERO.finditer(pulito):
        segno, corpo = m.group(1), m.group(2)
        perc = bool(m.group(3)) and "%" in m.group(3)
        punti = bool(m.group(3)) and "punti" in m.group(3).lower()
        importo = bool(m.group(5))
        try:
            v, decimali = _valore(corpo)
        except ValueError:
            continue
        if m.group(4):
            v *= _MOLTIPLICATORI.get(m.group(4).strip().lower(), 1)
            decimali = -int(round(__import__("math").log10(_MOLTIPLICATORI.get(m.group(4).strip().lower(), 1))))
        anno = decimali == 0 and re.fullmatch(r"\d{4}", corpo) and 1900 <= v <= 2100
        if not (perc or punti or importo) and (anno or (decimali == 0 and v <= 12)):
            continue   # anni e numeri piccoli senza unità (anni di durata, mesi, quante voci)
        prima = pulito[max(0, m.start() - 40):m.start()]
        verso = -1 if segno in ("-", "−") else 1 if segno == "+" else \
            (-1 if _SEGNO_MENO.search(prima) else 1 if _SEGNO_PIU.search(prima) else None)
        trovati.append({"testo": (segno + corpo + ("%" if perc else "")).replace("−", "-"),
                        "valore": -v if segno in ("-", "−") else v, "percento": perc or punti,
                        "importo": importo, "decimali": max(decimali, -9), "verso": verso})
    return trovati


def numeri_nei_dati(valore, raccolti: list | None = None, chiave: str = "") -> list:
    """Tutti i numeri presenti nei risultati e negli argomenti degli strumenti (anche dentro i testi), come
    (valore, è una percentuale?). Una percentuale è un campo con «pct», «rendimento», «volatilità»… nel nome o un
    testo con «%»: in quel caso 0,123 vale anche 12,3%."""
    raccolti = [] if raccolti is None else raccolti
    perc_chiave = any(k in chiave.lower() for k in _CHIAVI_PERCENTUALI)
    if isinstance(valore, bool) or valore is None:
        return raccolti
    if isinstance(valore, (int, float)):
        if valore == valore:
            raccolti.append((float(valore), perc_chiave))
    elif isinstance(valore, dict):
        for k, v in valore.items():
            numeri_nei_dati(v, raccolti, str(k))
    elif isinstance(valore, (list, tuple)):
        for v in valore:
            numeri_nei_dati(v, raccolti, chiave)
    elif isinstance(valore, str) and any(c.isdigit() for c in valore):
        raccolti.extend((n["valore"], n["percento"] or perc_chiave) for n in numeri_nel_testo(valore))
        for m in re.finditer(r"-?\d+(?:\.\d+)?", valore):   # numeri scritti all'inglese nei testi degli strumenti
            try:
                raccolti.append((float(m.group()), perc_chiave))
            except ValueError:
                pass
    return raccolti


def _corrisponde(n: dict, dati_: list) -> bool:
    """Il numero della risposta c'è nei dati con lo stesso verso e la stessa unità (a meno dell'arrotondamento)."""
    v, dec = abs(n["valore"]), n["decimali"]
    tolleranza = 0.5 * 10 ** -dec + 1e-9   # «12,3» va bene per 12,25…12,35
    for c, e_perc in dati_:
        if n["verso"] is not None and c != 0 and (c > 0) != (n["verso"] > 0):
            continue   # «guadagna il 5%» non corrisponde a −5% nei dati
        candidati = []
        if n["percento"]:
            if e_perc:
                candidati += [abs(c), abs(c) * 100]   # 12,3 o 0,123 in un campo percentuale
        elif not e_perc or n["importo"]:
            candidati.append(abs(c))                  # importi e numeri semplici: solo dati che non sono percentuali
        if any(abs(v - x) <= tolleranza or (x > 0 and abs(v - x) / x <= 0.002) for x in candidati):
            return True
    return False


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
    annullato: Callable[[], bool] | None = None,
) -> Risposta:
    """Come chiedi, più verificatore e critico. In risposta.controlli: numeri controllati, problemi, fonti, ruoli
    ed esito («ok» verificata, «da_controllare», «non_verificato»). modello_verifica: un secondo modello per
    verificatore e critico (facoltativo). Se un ruolo dopo l'analista non risponde, o se si interrompe, resta la
    risposta dell'analista con la nota «non verificata»: non si perde mai."""
    avvisa = su_passo or (lambda _t: None)
    fermo = annullato or (lambda: False)
    avvisa("Analista: preparo la risposta")
    bozza = chiedi(messaggi, modello, url, timeout=timeout, percorso=percorso,
                   su_passo=lambda t: avvisa(f"Analista: uso «{t}»"))
    domanda = next((m.get("content", "") for m in reversed(messaggi) if m.get("role") == "user"), "")
    numeri = controlla_numeri(bozza.testo, bozza.traccia)
    controlli = {"ruoli": ["analista"], "numeri": numeri, "problemi": [], "corretta": False,
                 "fonti": fonti(bozza.traccia), "esito": "ok", "nota": ""}
    bozza.controlli = controlli
    if numeri["totale"] == 0 and not bozza.traccia:
        controlli["esito"] = "senza_numeri"
        return bozza   # saluto o domanda di chiarimento: niente da verificare

    def non_verificata(nota: str) -> Risposta:
        controlli.update({"esito": "non_verificato", "nota": nota})
        return bozza

    if fermo():
        return non_verificata("interrotta prima del controllo")
    secondo = modello_verifica or modello
    dati_testo = _dati_per_ruoli(bozza.traccia)
    richiesta = (f"DOMANDA:\n{domanda}\n\nDATI:\n{dati_testo}\n\nBOZZA:\n{bozza.testo}\n\n"
                 f"NUMERI DELLA BOZZA NON TROVATI NEI DATI (controllo del programma): "
                 f"{', '.join(numeri['non_trovati']) or 'nessuno'}")
    giudizio: dict = {}
    try:
        for tentativo in range(2):   # una risposta illeggibile si richiede una volta
            avvisa("Verificatore: controllo numeri e affermazioni" + (" (di nuovo)" if tentativo else ""))
            giudizio = _json_dal_testo(_parla(SISTEMA_VERIFICATORE, richiesta, secondo, url, timeout, True))
            if "esito" in giudizio or fermo():
                break
    except ErroreOllama as e:
        return non_verificata(f"il verificatore non ha risposto ({e})")
    controlli["ruoli"].append("verificatore")
    leggibile = "esito" in giudizio
    problemi = [str(p).strip() for p in (giudizio.get("problemi") or []) if str(p).strip()][:6]
    if numeri["non_trovati"]:
        problemi.insert(0, "Numeri non trovati nei dati: " + ", ".join(numeri["non_trovati"]))
    controlli["problemi"] = problemi
    if not problemi and not leggibile:
        return non_verificata("il verificatore non ha dato una risposta leggibile")
    if not problemi and str(giudizio.get("esito", "")).lower() == "ok":
        return bozza
    if fermo():
        controlli["esito"] = "da_controllare"
        return bozza
    avvisa("Critico: correggo la risposta")
    try:
        finale = _pulisci(_parla(SISTEMA_CRITICO,
                                 richiesta + "\n\nPROBLEMI:\n- " + "\n- ".join(problemi or ["vedi sopra"]),
                                 secondo, url, timeout, False))
    except ErroreOllama as e:
        controlli.update({"esito": "da_controllare", "nota": f"il critico non ha risposto ({e})"})
        return bozza
    controlli["ruoli"].append("critico")
    dopo = controlla_numeri(finale, bozza.traccia)
    migliora = bool(finale) and (not dopo["non_trovati"] or len(dopo["non_trovati"]) < len(numeri["non_trovati"]))
    if not migliora:
        # il critico non ha migliorato i numeri: resta la bozza, con l'avviso dei numeri da controllare
        controlli["esito"] = "da_controllare"
        return bozza
    controlli.update({"numeri": dopo, "corretta": True, "esito": "ok" if not dopo["non_trovati"] else "da_controllare"})
    conversazione = list(bozza.messaggi)
    if conversazione and conversazione[-1].get("role") == "assistant":
        conversazione[-1] = {**conversazione[-1], "content": finale}
    r = Risposta(finale, conversazione, bozza.traccia)
    r.controlli = controlli
    return r

"""Dati di mercato: serie dimostrative, fonti dei prezzi e cache locale.

Idea chiave: i prezzi si scaricano una volta e si salvano nel database locale.
Agli aggiornamenti successivi si scarica solo ciò che manca, e se la cache è
già aggiornata non si usa la rete.

Fonti dei prezzi (catena: la prima disponibile è la principale, le altre sono riserve)
--------------------------------------------------------------------------------------
- USA:    Tiingo → Stooq → Alpha Vantage → EODHD → Yahoo (se acceso)
- Europa: Stooq → EODHD → Alpha Vantage → Yahoo (se acceso)
- csv     File importato a mano (storico scaricato dal sito della borsa o dell'emittente dell'ETF).
Yahoo Finance non è ufficiale ed è spento di base.

Le serie "DEMO" sono FITTIZIE (generate al computer): servono solo a provare
l'app senza usare dati reali.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta

import numpy as np
import pandas as pd

from . import chiavi, db
from . import file_prezzi as _file_prezzi
from .fonti import alphavantage as _alpha
from .fonti import eodhd as _eodhd
from .fonti import ohlc as _ohlc
from .fonti import simboli
from .fonti import stooq as _stooq
from .fonti import tiingo as _tiingo
from .fonti import yahoo as _yahoo
from .fonti.http import ErroreFonte

log = logging.getLogger(__name__)

GIORNI_ANNO = 252
PORTAFOGLIO = "Il mio portafoglio"


class ErroreDati(Exception):
    """Problema nel recupero o nella preparazione dei dati."""

    previsto = True   # errore spiegato all'utente: nel registro basta il messaggio


# ------------------------------------------------------------ serie demo

SERIE_DEMO = {
    "DEMO · Crescita": {"mu": 0.09, "vol": 0.18, "seed": 11},
    "DEMO · Prudente": {"mu": 0.04, "vol": 0.07, "seed": 22},
    "DEMO · Volatile": {"mu": 0.12, "vol": 0.32, "seed": 33},
}
_CACHE_DEMO: dict[str, pd.Series] = {}


def serie_demo(nome: str, anni: int = 12) -> pd.Series:
    """Serie di prezzi fittizia, sempre uguale per lo stesso nome.

    Ha periodi calmi e periodi turbolenti e rendimenti con code spesse,
    per assomigliare a un mercato vero più di una semplice curva normale.
    """
    if nome not in SERIE_DEMO:
        raise ErroreDati(f"Serie dimostrativa sconosciuta: {nome}")
    chiave = f"{nome}|{anni}"
    if chiave in _CACHE_DEMO:
        return _CACHE_DEMO[chiave].copy()
    cfg = SERIE_DEMO[nome]
    rng = np.random.default_rng(cfg["seed"])
    n = anni * GIORNI_ANNO

    fattori = np.empty(n)
    turbolento = False
    for i in range(n):
        if not turbolento and rng.random() < 0.01:
            turbolento = True
        elif turbolento and rng.random() < 0.06:
            turbolento = False
        fattori[i] = 2.0 if turbolento else 0.8

    x = fattori * rng.standard_t(5, n)  # code spesse e volatilità a periodi
    z = (x - x.mean()) / x.std(ddof=1)  # media 0 e deviazione standard 1 esatte
    vol_g = cfg["vol"] / np.sqrt(GIORNI_ANNO)
    # Così la serie mostra davvero la volatilità e la tendenza indicate (niente sorprese nella demo).
    r = cfg["mu"] / GIORNI_ANNO - 0.5 * vol_g**2 + vol_g * z

    prezzi = 100.0 * np.exp(np.concatenate([[0.0], np.cumsum(r)]))
    date_ = pd.bdate_range(end="2025-12-31", periods=n + 1)
    serie = pd.Series(prezzi, index=date_, name=nome)
    serie.index.name = "data"
    _CACHE_DEMO[chiave] = serie
    return serie.copy()


def e_demo(nome: str) -> bool:
    return nome in SERIE_DEMO


def serie_per_nome(nome: str, percorso=None) -> pd.Series:
    """Serie demo oppure serie salvata nella cache locale."""
    if nome in SERIE_DEMO:
        return serie_demo(nome)
    s = db.carica_prezzi(nome, percorso)
    if len(s) == 0:
        raise ErroreDati(f"Nessun dato salvato per {nome}.")
    return s


def nomi_disponibili(percorso=None) -> list[str]:
    return list(SERIE_DEMO) + db.elenco_ticker(percorso)


def risolvi_nome(nome: str, percorso=None) -> str | None:
    """Trova il nome esatto di uno strumento ignorando maiuscole e spazi."""
    cercato = " ".join(str(nome or "").split()).lower()
    if not cercato:
        return None
    nomi = nomi_disponibili(percorso)
    for n in nomi:
        if n.lower() == cercato:
            return n
    # Tolleranza per i nomi demo: "demo crescita", "crescita"
    semplice = cercato.replace("·", " ").replace("demo", " ").split()
    for n in SERIE_DEMO:
        if semplice and semplice[-1] == n.split("·")[-1].strip().lower():
            return n
    return None


def etichetta(nome: str, percorso=None) -> str:
    """Nome leggibile: simbolo più descrizione, se disponibile."""
    if nome in SERIE_DEMO:
        return nome
    info = db.strumento(nome, percorso)
    if info and info.get("nome"):
        return f"{nome} · {info['nome']}"
    return nome


def valuta_di(nome: str, percorso=None) -> str:
    if nome in SERIE_DEMO:
        return "EUR"
    info = db.strumento(nome, percorso)
    return (info or {}).get("valuta") or "EUR"


def rendimenti_log(serie: pd.Series) -> np.ndarray:
    v = serie.dropna().to_numpy(dtype=float)
    if len(v) < 2:
        raise ErroreDati("Servono almeno due prezzi.")
    if np.any(v <= 0):
        raise ErroreDati("La serie contiene prezzi nulli o negativi.")
    return np.diff(np.log(v))


def stato_dati(nome: str, oggi: date | None = None, percorso=None) -> dict:
    """Quanto sono recenti i dati di uno strumento."""
    if nome in SERIE_DEMO:
        return {"demo": True, "ultimo": None, "giorni_di_ritardo": 0, "vecchi": False}
    ultimo = db.ultimo_giorno(nome, percorso)
    oggi = oggi or date.today()
    if ultimo is None:
        return {"demo": False, "ultimo": None, "giorni_di_ritardo": None, "vecchi": True}
    ritardo = int(np.busday_count(ultimo, giorno_lavorativo_precedente(oggi))) if ultimo < oggi else 0
    ritardo = max(ritardo, 0)
    return {"demo": False, "ultimo": ultimo, "giorni_di_ritardo": ritardo, "vecchi": ritardo > 5}


# ------------------------------------------------------------------- fonti

class Fonte(dict):
    """Descrizione di una fonte dei prezzi (dizionario, per compatibilità con la versione 2)."""


FONTI: dict[str, Fonte] = {
    "tiingo": Fonte(nome="Tiingo · API con licenza (azioni ed ETF USA)", breve="Tiingo", ufficiale=True,
                    valuta="USD", chiave="tiingo", limite=900, mercati=("US",), storico="completo"),
    "stooq": Fonte(nome="Stooq · prezzi giornalieri (USA, Xetra, Londra)", breve="Stooq", ufficiale=True,
                   valuta="EUR", chiave="stooq", limite=200, mercati=("EU", "US"), storico="completo"),
    "alpha_vantage": Fonte(nome="Alpha Vantage · riserva (ultimi 100 giorni)", breve="Alpha Vantage",
                           ufficiale=True, valuta="USD", chiave="alpha_vantage", limite=25, mercati=("US", "EU"),
                           storico="100 giorni"),
    "eodhd": Fonte(nome="EODHD · riserva (un anno di storico)", breve="EODHD", ufficiale=True, valuta="EUR",
                   chiave="eodhd", limite=20, mercati=("EU", "US"), storico="1 anno"),
    "yahoo": Fonte(nome="Yahoo Finance · non ufficiale (ultima riserva)", breve="Yahoo (non ufficiale)",
                   ufficiale=False, valuta="EUR", chiave=None, limite=300, mercati=("US", "EU"), storico="completo"),
    "csv": Fonte(nome="File importato · lo storico lo carichi tu", breve="File", ufficiale=None, valuta="EUR",
                 chiave=None, limite=None, mercati=(), storico="completo"),
}
# Ordine delle fonti per mercato: la prima disponibile è la principale, le altre sono riserve.
CATENE = {"US": ("tiingo", "stooq", "alpha_vantage", "eodhd", "yahoo"),
          "EU": ("stooq", "eodhd", "alpha_vantage", "yahoo")}
IMPOSTAZIONE_YAHOO = "fonte_yahoo_attiva"
SOGLIA_VERIFICA_PCT = 1.0
GIORNI_TRA_VERIFICHE = 7
# Solo per i test: fonti considerate pronte anche senza chiave.
PRONTE_PER_PROVA: set[str] = set()


def yahoo_attivo(percorso=None) -> bool:
    return str(db.leggi_impostazione(IMPOSTAZIONE_YAHOO, "0", percorso)) == "1"


def attiva_yahoo(attivo: bool, percorso=None) -> None:
    db.scrivi_impostazione(IMPOSTAZIONE_YAHOO, "1" if attivo else "0", percorso)


def fonte_pronta(codice: str, percorso=None) -> bool:
    """La fonte si può usare: ha la chiave (se serve) ed è accesa."""
    if codice in PRONTE_PER_PROVA:
        return True
    f = FONTI.get(codice)
    if not f or codice == "csv":
        return False
    if codice == "yahoo":
        return yahoo_attivo(percorso)
    return chiavi.presente(f["chiave"]) if f["chiave"] else True


def sotto_il_limite(codice: str, percorso=None) -> bool:
    limite = FONTI.get(codice, {}).get("limite")
    return limite is None or db.richieste_oggi(codice, percorso) < limite


def catena(ticker: str, percorso=None, preferita: str | None = None) -> list[str]:
    """Le fonti da provare per questo strumento, nell'ordine: principale e riserve disponibili."""
    m = simboli.mercato(ticker)
    if m is None:
        return []
    ordine = list(CATENE.get(m, ()))
    if preferita in ordine:
        ordine.remove(preferita)
        ordine.insert(0, preferita)
    return [f for f in ordine if simboli.per_fonte(ticker, f) and fonte_pronta(f, percorso)]


def _da_fonte(funzione, *args):
    try:
        return funzione(*args)
    except ErroreFonte as e:
        raise ErroreDati(str(e)) from e


def scarica_tiingo(ticker: str, inizio: date | None = None, percorso=None) -> pd.Series:
    return _da_fonte(_tiingo.scarica_ohlc, simboli.per_fonte(ticker, "tiingo") or ticker,
                     chiavi.leggi("tiingo"), inizio)


def scarica_stooq(ticker: str, inizio: date | None = None, percorso=None) -> pd.Series:
    simbolo = simboli.per_fonte(ticker, "stooq")
    if not simbolo:
        raise ErroreDati(f"Stooq non copre la borsa di {ticker}.")
    return _da_fonte(_stooq.scarica_ohlc, simbolo, chiavi.leggi("stooq"), inizio)


def scarica_alpha_vantage(ticker: str, inizio: date | None = None, percorso=None) -> pd.Series:
    simbolo = simboli.per_fonte(ticker, "alpha_vantage")
    if not simbolo:
        raise ErroreDati(f"Alpha Vantage non copre la borsa di {ticker}.")
    return _da_fonte(_alpha.scarica_ohlc, simbolo, chiavi.leggi("alpha_vantage"), inizio)


def scarica_eodhd(ticker: str, inizio: date | None = None, percorso=None) -> pd.Series:
    simbolo = simboli.per_fonte(ticker, "eodhd")
    if not simbolo:
        raise ErroreDati(f"EODHD non copre la borsa di {ticker}.")
    return _da_fonte(_eodhd.scarica_ohlc, simbolo, chiavi.leggi("eodhd"), inizio)


def scarica_yahoo(ticker: str, inizio: date | None = None, percorso=None) -> pd.Series:
    return _da_fonte(_yahoo.scarica_ohlc, simboli.per_fonte(ticker, "yahoo") or ticker, inizio)


# Le funzioni si cercano qui al momento dell'uso: i test possono sostituirle.
SCARICATORI = {"tiingo": scarica_tiingo, "stooq": scarica_stooq, "alpha_vantage": scarica_alpha_vantage,
               "eodhd": scarica_eodhd, "yahoo": scarica_yahoo}


def nome_fonte(codice: str | None) -> str:
    return FONTI.get(codice or "", {}).get("breve", "—")


def giorno_lavorativo_precedente(oggi: date) -> date:
    g = oggi - timedelta(days=1)
    while g.weekday() >= 5:
        g -= timedelta(days=1)
    return g


def _scarica(fonte: str, ticker: str, inizio: date | None, oggi: date, percorso,
             includi_oggi: bool = False) -> pd.DataFrame:
    """Tabella con apertura, massimo, minimo, chiusura, volume (anche da fonti che danno solo chiusure).
    includi_oggi: la seduta di oggi è già conclusa (vedi orari_borse) e la sua chiusura si può tenere."""
    db.conta_richiesta(fonte, percorso)
    try:
        grezzo = SCARICATORI[fonte](ticker, inizio, percorso)
    except ErroreDati as e:
        db.segna_errore_fonte(fonte, str(e), percorso)
        raise
    valuta_fonte = getattr(grezzo, "attrs", {}).get("valuta") if isinstance(grezzo, (pd.DataFrame, pd.Series)) else None
    df = grezzo.copy() if isinstance(grezzo, pd.DataFrame) else _ohlc.da_serie(pd.Series(grezzo).dropna())
    for col in _ohlc.COLONNE:
        if col not in df:
            df[col] = np.nan
    df = df[_ohlc.COLONNE].astype(float)
    if len(df) == 0:
        return df
    df.index = pd.DatetimeIndex(df.index).normalize()
    df = df[df["chiusura"] > 0]
    # Il prezzo di oggi può essere ancora provvisorio: si salvano solo le giornate concluse.
    df = df[df.index <= pd.Timestamp(oggi)] if includi_oggi else df[df.index < pd.Timestamp(oggi)]
    df = df[~df.index.duplicated(keep="last")].sort_index()
    df.index.name = "data"
    df = _ohlc.sistema(df)
    scelta = db.unita_londra(ticker, percorso) if str(ticker).upper().endswith(".L") else None
    if valuta_fonte is None and scelta and scelta != "GBX":
        valuta_fonte = scelta   # hai detto tu in che valuta sono i prezzi di questo titolo di Londra
    if valuta_fonte is None and len(df) and (scelta == "GBX" or (
            scelta is None and _in_pence(ticker, float(df["chiusura"].iloc[-1]), percorso))):
        for col in ("apertura", "massimo", "minimo", "chiusura"):
            df[col] = df[col] / 100
        valuta_fonte = "GBP"
        log.info("%s: prezzi di %s in pence, divisi per 100", ticker, fonte)
    df.attrs["valuta"] = valuta_fonte
    return df


def _in_pence(ticker: str, ultimo: float, percorso=None) -> bool:
    return db.sembra_in_pence(ticker, ultimo, percorso)


def _scarto_max(a: pd.Series, b: pd.Series) -> float | None:
    comuni = a.index.intersection(b.index)
    if not len(comuni):
        return None
    return float((a.loc[comuni] / b.loc[comuni] - 1).abs().max())


def _aggiorna_da(fonte: str, t: str, info: dict | None, oggi: date, completo: bool, percorso,
                 registra) -> dict:
    """Un tentativo di aggiornamento con una sola fonte. Solleva ErroreDati se non riesce."""
    ultimo = db.ultimo_giorno(t, percorso)
    fonte_dati = db.fonte_ultimo_prezzo(t, percorso) or (info or {}).get("fonte")
    if completo or ultimo is None:
        tab = _scarica(fonte, t, None, oggi, percorso)
        if len(tab) == 0:
            raise ErroreDati(f"Nessun dato ricevuto per {t}.")
        nuovi = db.salva_prezzi(t, tab, percorso, sostituisci=True, fonte=fonte)
        registra(fonte, tab.attrs.get("valuta"))
        db.segna_ohlc(t, True, percorso)
        return {"stato": "aggiornato", "nuovi": nuovi}

    # Aggiornamento parziale: si riscaricano anche alcuni giorni già salvati per verificare che lo
    # storico non sia stato ricalcolato (dividendi, frazionamenti) e, se la fonte è diversa, che
    # dica le stesse cose della fonte precedente.
    tab = _scarica(fonte, t, ultimo - timedelta(days=12), oggi, percorso)
    serie = tab["chiusura"]
    salvata = db.carica_prezzi(t, percorso)
    scarto = _scarto_max(serie, salvata)
    stessa_fonte = fonte_dati in (None, fonte)
    if scarto is not None and scarto > 0.002:
        # si riscarica tutto solo da una fonte con lo storico completo: una riserva con storico corto
        # (EODHD, Alpha Vantage) taglierebbe la serie
        if FONTI[fonte]["storico"] == "completo":
            completa = _scarica(fonte, t, None, oggi, percorso)
            if len(completa) == 0:
                raise ErroreDati(f"Nessun dato ricevuto per {t}.")
            nuovi = db.salva_prezzi(t, completa, percorso, sostituisci=True, fonte=fonte)
            registra(fonte, completa.attrs.get("valuta"))
            db.segna_ohlc(t, True, percorso)
            return {"stato": "storico ricalcolato" if stessa_fonte else "storico sostituito", "nuovi": nuovi}
        raise ErroreDati(f"{nome_fonte(fonte)} dà prezzi diversi da quelli salvati per {t} "
                         f"(scarto {scarto * 100:.1f}%): non li mescolo.")
    if scarto is None and not stessa_fonte:
        raise ErroreDati(f"{nome_fonte(fonte)} non ha giorni in comune con i dati salvati di {t}.")
    nuova = tab[tab.index > pd.Timestamp(ultimo)]
    registra(fonte if stessa_fonte else None, tab.attrs.get("valuta") if stessa_fonte else None)
    if len(nuova) == 0:
        return {"stato": "nessun nuovo dato", "nuovi": 0}
    nuovi = db.salva_prezzi(t, nuova, percorso, fonte=fonte)
    return {"stato": "aggiornato", "nuovi": nuovi}


def aggiorna_cache(
    ticker: str,
    fonte: str | None = None,
    oggi: date | None = None,
    completo: bool = False,
    percorso=None,
    nome: str | None = None,
    valuta: str | None = None,
    tipo: str | None = None,
) -> dict:
    """Aggiorna lo storico di un simbolo scaricando solo i giorni mancanti.

    Senza «fonte» prova la catena dello strumento (principale e riserve). Se una fonte non risponde,
    ha finito le richieste del giorno o non copre la borsa, passa alla successiva. Ogni prezzo
    salvato porta l'etichetta della sua fonte; fonti diverse si mescolano solo se concordano.

    Restituisce: ticker, stato, nuovi, ultimo, fonte, tentativi (fonte, esito).
    """
    t = db.normalizza_ticker(ticker)
    if not t:
        raise ErroreDati("Inserisci un simbolo.")
    if t in {n.upper() for n in SERIE_DEMO} or t == PORTAFOGLIO.upper():
        raise ErroreDati("Questo nome è riservato.")
    oggi = oggi or date.today()
    info = db.strumento(t, percorso)
    fonte_salvata = (info or {}).get("fonte")
    if fonte is None and fonte_salvata == "csv":
        raise ErroreDati(f"{t} è stato importato da un file: per aggiornarlo importa un nuovo file.")
    if fonte is not None and fonte not in SCARICATORI:
        raise ErroreDati(f"Fonte dei prezzi sconosciuta: {fonte}")

    ultimo = db.ultimo_giorno(t, percorso)
    if fonte is not None and fonte_salvata and fonte_salvata != fonte and ultimo is not None:
        completo = True  # scelta esplicita di un'altra fonte: si sostituisce lo storico
    # storici salvati prima delle candele: si riscaricano una volta completi (apertura, massimo, minimo)
    serve_ohlc = bool(info) and ultimo is not None and not info.get("ohlc") and fonte_salvata != "csv"
    if not completo and not serve_ohlc and ultimo is not None and ultimo >= giorno_lavorativo_precedente(oggi):
        if nome is not None or valuta is not None or tipo is not None:
            db.registra_strumento(t, nome=nome, valuta=valuta, tipo=tipo, percorso=percorso)
        return {"ticker": t, "stato": "già aggiornato", "nuovi": 0, "ultimo": ultimo,
                "fonte": fonte or fonte_salvata, "tentativi": []}

    if fonte is not None:
        da_provare = [fonte]
    else:
        da_provare = catena(t, percorso, preferita=fonte_salvata)
        if not da_provare:
            raise ErroreDati(
                f"Nessuna fonte disponibile per {t}: imposta una chiave in Impostazioni → Fonti e chiavi "
                "oppure importa lo storico da un file.")

    def registra(fonte_usata: str | None, valuta_fonte: str | None = None):
        db.registra_strumento(
            t, nome=nome,
            valuta=valuta if valuta is not None else (None if info and info.get("valuta") else
                                                      _valuta_predefinita(t, fonte_usata)),
            fonte=fonte_usata, tipo=tipo, aggiornato=db.adesso(), percorso=percorso, valuta_fonte=valuta_fonte)

    tentativi: list[tuple[str, str]] = []
    ultimo_errore = None
    for f in da_provare:
        if not sotto_il_limite(f, percorso):
            tentativi.append((f, "limite giornaliero raggiunto"))
            continue
        completo_qui = completo or (serve_ohlc and FONTI[f]["storico"] == "completo")
        try:
            esito = _aggiorna_da(f, t, info, oggi, completo_qui, percorso, registra)
        except ErroreDati as e:
            tentativi.append((f, str(e)))
            ultimo_errore = e
            continue
        tentativi.append((f, "ok"))
        db.segna_errore_fonte(f, None, percorso)
        return {"ticker": t, "stato": esito["stato"], "nuovi": esito["nuovi"],
                "ultimo": db.ultimo_giorno(t, percorso), "fonte": f, "tentativi": tentativi,
                "riserva": f != da_provare[0]}
    if len(da_provare) == 1 and ultimo_errore is not None:
        raise ultimo_errore
    dettaglio = "; ".join(f"{nome_fonte(f)}: {e}" for f, e in tentativi)
    raise ErroreDati(f"Nessuna fonte ha aggiornato {t}. {dettaglio}")


def _valuta_predefinita(ticker: str, fonte: str | None) -> str:
    b = simboli.borsa(ticker)
    if b is not None:
        return b.valuta
    return FONTI.get(fonte or "", {}).get("valuta", "EUR")


def verifica_incrociata(ticker: str, oggi: date | None = None, percorso=None, forza: bool = False) -> dict | None:
    """Confronta l'ultimo prezzo salvato con quello di un'altra fonte disponibile (al massimo una
    volta a settimana per strumento, e solo se la fonte ha ancora richieste nel giorno).
    Restituisce l'esito (anche salvato nell'archivio) oppure None se non si è potuto fare."""
    t = db.normalizza_ticker(ticker)
    oggi = oggi or date.today()
    precedente = db.ultima_verifica(t, percorso)
    if precedente and not forza:
        try:
            eta = (oggi - date.fromisoformat(precedente["quando"][:10])).days
        except ValueError:
            eta = GIORNI_TRA_VERIFICHE
        if eta < GIORNI_TRA_VERIFICHE:
            return None
    salvata = db.carica_prezzi(t, percorso)
    if len(salvata) == 0:
        return None
    fonte_a = db.fonte_ultimo_prezzo(t, percorso)
    altre = [f for f in catena(t, percorso) if f != fonte_a and sotto_il_limite(f, percorso)]
    if not altre:
        return None
    fonte_b = altre[0]
    ultimo = salvata.index[-1].date()
    try:
        confronto = _scarica(fonte_b, t, ultimo - timedelta(days=10), oggi, percorso)["chiusura"]
    except ErroreDati as e:
        esito = {"giorno": ultimo.isoformat(), "fonte_a": fonte_a, "fonte_b": fonte_b, "esito": "errore",
                 "dettaglio": str(e)}
        db.salva_verifica(t, esito, percorso)
        return esito
    comuni = salvata.index.intersection(confronto.index)
    if not len(comuni):
        esito = {"giorno": ultimo.isoformat(), "fonte_a": fonte_a, "fonte_b": fonte_b, "esito": "nessun giorno comune"}
        db.salva_verifica(t, esito, percorso)
        return esito
    g = comuni[-1]
    pa, pb = float(salvata.loc[g]), float(confronto.loc[g])
    scarto = abs(pa / pb - 1) * 100
    esito = {"giorno": g.date().isoformat(), "fonte_a": fonte_a, "prezzo_a": pa, "fonte_b": fonte_b,
             "prezzo_b": pb, "scarto_pct": round(scarto, 3),
             "esito": "divergente" if scarto > SOGLIA_VERIFICA_PCT else "concorde"}
    db.salva_verifica(t, esito, percorso)
    return esito


def aggiorna_tutti(oggi: date | None = None, percorso=None, avanzamento=None, annullato=None,
                   verifiche_max: int = 5) -> list[dict]:
    """Aggiorna tutti gli strumenti scaricabili. Gli errori non fermano gli altri.

    «avanzamento(i, n, ticker)» viene chiamata prima di ogni strumento; se «annullato()» diventa
    vera ci si ferma. Al massimo «verifiche_max» verifiche incrociate per volta."""
    esiti = []
    strumenti = [r for r in db.carica_strumenti(percorso).to_dict("records") if r.get("fonte") not in ("csv", "demo")]
    verifiche = 0
    for i, r in enumerate(strumenti):
        if annullato and annullato():
            break
        if avanzamento:
            avanzamento(i, len(strumenti), r["ticker"])
        try:
            esito = aggiorna_cache(r["ticker"], oggi=oggi, percorso=percorso)
        except ErroreDati as e:
            esito = {"ticker": r["ticker"], "stato": "errore", "errore": str(e), "nuovi": 0,
                     "ultimo": db.ultimo_giorno(r["ticker"], percorso), "fonte": r.get("fonte")}
        if esito["stato"] != "errore" and verifiche < verifiche_max:
            v = verifica_incrociata(r["ticker"], oggi=oggi, percorso=percorso)
            if v is not None:
                verifiche += 1
                esito["verifica"] = v
        esiti.append(esito)
    return esiti


# ---------------------------------------------------------- importa da CSV

def leggi_csv_prezzi(file_o_percorso, nome: str = "") -> pd.Series:
    """Legge uno storico di prezzi da file (CSV, Excel o XML degli emittenti di ETF): servono una
    colonna con la data e una con il prezzo."""
    try:
        return _file_prezzi.leggi(file_o_percorso, nome)
    except _file_prezzi.ErroreFile as e:
        raise ErroreDati(str(e)) from e
    except OSError as e:
        raise ErroreDati(f"Non riesco a leggere il file: {e}") from e


leggi_file_prezzi = leggi_csv_prezzi


def importa_csv_prezzi(
    ticker: str, file_o_percorso, nome: str | None = None, valuta: str = "EUR",
    tipo: str | None = None, percorso=None,
) -> dict:
    t = db.normalizza_ticker(ticker)
    if not t:
        raise ErroreDati("Inserisci un simbolo o un nome breve per lo strumento.")
    if t in {n.upper() for n in SERIE_DEMO} or t == PORTAFOGLIO.upper():
        raise ErroreDati("Questo nome è riservato.")
    serie = leggi_csv_prezzi(file_o_percorso, str(file_o_percorso) if isinstance(file_o_percorso, (str,)) else "")
    in_pence = str(valuta or "").strip().upper() in ("GBX", "GBP_PENCE", "GBPENCE") or str(valuta).strip() == "GBp"
    if in_pence:   # prezzi di Londra in pence: si salvano in sterline, come quelli delle fonti
        serie = serie / 100
        valuta = "GBP"
    n = db.salva_prezzi(t, serie, percorso, sostituisci=True, fonte="csv")
    db.registra_strumento(t, nome=nome, valuta=valuta, fonte="csv", tipo=tipo, aggiornato=db.adesso(),
                          valuta_fonte="GBP" if in_pence else None, percorso=percorso)
    return {"ticker": t, "stato": "importato", "nuovi": n, "ultimo": serie.index[-1].date(), "fonte": "csv"}

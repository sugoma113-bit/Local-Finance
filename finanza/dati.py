"""Dati di mercato: serie dimostrative, fonti dei prezzi e cache locale.

Idea chiave: i prezzi si scaricano una volta e si salvano nel database locale.
Agli aggiornamenti successivi si scarica solo ciò che manca, e se la cache è
già aggiornata non si usa la rete.

Fonti dei prezzi
----------------
- tiingo  API con licenza e chiave gratuita. Azioni ed ETF quotati negli USA.
- yahoo   Yahoo Finance tramite libreria NON ufficiale. Copre anche le borse
          europee, ma può smettere di funzionare. Facoltativa.
- csv     File importato a mano (per esempio lo storico scaricato dal sito
          della borsa o dell'emittente dell'ETF).

Le serie "DEMO" sono FITTIZIE (generate al computer): servono solo a provare
l'app senza usare dati reali.
"""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd

from . import db
from .fonti import tiingo as _tiingo
from .fonti.http import ErroreFonte
from .formati import analizza_numero, stile_italiano

GIORNI_ANNO = 252
PORTAFOGLIO = "Il mio portafoglio"


class ErroreDati(Exception):
    """Problema nel recupero o nella preparazione dei dati."""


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

def scarica_yahoo(ticker: str, inizio: date | None = None, percorso=None) -> pd.Series:
    """Scarica i prezzi di chiusura da Yahoo Finance (libreria non ufficiale).

    Può smettere di funzionare in qualsiasi momento: per questo è isolata qui.
    """
    try:
        import yfinance as yf
    except ImportError as e:
        raise ErroreDati(
            "Il modulo per Yahoo Finance non è installato. "
            "Chiudi l'app e fai doppio clic su installa-dati.bat."
        ) from e

    opzioni: dict = {"auto_adjust": True, "progress": False}
    if inizio is not None:
        opzioni["start"] = inizio.isoformat()
    else:
        opzioni["period"] = "max"
    try:
        df = yf.download(ticker, **opzioni)
    except Exception as e:  # la libreria solleva errori di vario tipo
        raise ErroreDati(f"Download non riuscito per {ticker}: {e}") from e
    if df is None or len(df) == 0:
        raise ErroreDati(
            f"Nessun dato ricevuto per {ticker}. Controlla il simbolo (esempi: AAPL, VWCE.DE) "
            "e la connessione a internet."
        )
    chiusura = df["Close"]
    if isinstance(chiusura, pd.DataFrame):
        chiusura = chiusura.iloc[:, 0]
    chiusura = chiusura.dropna().astype(float)
    indice = pd.DatetimeIndex(chiusura.index)
    if indice.tz is not None:
        indice = indice.tz_localize(None)
    chiusura.index = indice.normalize()
    return chiusura


def scarica_tiingo(ticker: str, inizio: date | None = None, percorso=None) -> pd.Series:
    token = db.leggi_impostazione("tiingo_token", "", percorso)
    try:
        return _tiingo.scarica_prezzi(ticker, token, inizio)
    except ErroreFonte as e:
        raise ErroreDati(str(e)) from e


FONTI = {
    "tiingo": {
        "nome": "Tiingo · API con licenza (azioni ed ETF USA)",
        "breve": "Tiingo",
        "ufficiale": True,
        "valuta": "USD",
    },
    "yahoo": {
        "nome": "Yahoo Finance · non ufficiale (anche borse europee)",
        "breve": "Yahoo (non ufficiale)",
        "ufficiale": False,
        "valuta": "EUR",
    },
    "csv": {"nome": "File CSV · lo storico lo carichi tu", "breve": "File CSV", "ufficiale": None, "valuta": "EUR"},
}
# Le funzioni si cercano qui al momento dell'uso: i test possono sostituirle.
SCARICATORI = {"tiingo": scarica_tiingo, "yahoo": scarica_yahoo}


def nome_fonte(codice: str | None) -> str:
    return FONTI.get(codice or "", {}).get("breve", "—")


def giorno_lavorativo_precedente(oggi: date) -> date:
    g = oggi - timedelta(days=1)
    while g.weekday() >= 5:
        g -= timedelta(days=1)
    return g


def _scarica(fonte: str, ticker: str, inizio: date | None, oggi: date, percorso) -> pd.Series:
    serie = pd.Series(SCARICATORI[fonte](ticker, inizio, percorso)).dropna()
    if len(serie) == 0:
        return pd.Series(dtype=float, index=pd.DatetimeIndex([]))
    serie.index = pd.DatetimeIndex(serie.index).normalize()
    serie = serie.astype(float)
    serie = serie[serie > 0]
    # Il prezzo di oggi può essere ancora provvisorio: si salvano solo le giornate concluse.
    serie = serie[serie.index < pd.Timestamp(oggi)]
    serie = serie[~serie.index.duplicated(keep="last")].sort_index()
    return serie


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
    """Aggiorna la cache locale di un simbolo scaricando solo i giorni mancanti.

    Se i prezzi storici della fonte risultano cambiati (succede dopo dividendi o
    frazionamenti, perché le fonti ricalcolano lo storico), l'intera serie viene
    riscaricata da sola.

    Restituisce un dizionario con: ticker, stato, nuovi, ultimo, fonte.
    """
    t = db.normalizza_ticker(ticker)
    if not t:
        raise ErroreDati("Inserisci un simbolo.")
    if t in {n.upper() for n in SERIE_DEMO} or t == PORTAFOGLIO.upper():
        raise ErroreDati("Questo nome è riservato.")
    oggi = oggi or date.today()
    info = db.strumento(t, percorso)
    fonte_salvata = (info or {}).get("fonte")
    fonte = fonte or fonte_salvata or "yahoo"
    if fonte == "csv":
        raise ErroreDati(
            f"{t} è stato importato da un file: per aggiornarlo importa un nuovo file CSV."
        )
    if fonte not in SCARICATORI:
        raise ErroreDati(f"Fonte dei prezzi sconosciuta: {fonte}")

    ultimo = db.ultimo_giorno(t, percorso)
    if fonte_salvata and fonte_salvata != fonte and ultimo is not None:
        completo = True  # non si mescolano prezzi di fonti diverse

    def registra():
        db.registra_strumento(
            t,
            nome=nome,
            valuta=valuta if valuta is not None else (None if info else FONTI[fonte]["valuta"]),
            fonte=fonte,
            tipo=tipo,
            aggiornato=db.adesso(),
            percorso=percorso,
        )

    if not completo and ultimo is not None and ultimo >= giorno_lavorativo_precedente(oggi):
        if nome is not None or valuta is not None or tipo is not None:
            db.registra_strumento(t, nome=nome, valuta=valuta, tipo=tipo, percorso=percorso)
        return {"ticker": t, "stato": "già aggiornato", "nuovi": 0, "ultimo": ultimo, "fonte": fonte}

    if completo or ultimo is None:
        serie = _scarica(fonte, t, None, oggi, percorso)
        if len(serie) == 0:
            raise ErroreDati(f"Nessun dato ricevuto per {t}.")
        nuovi = db.salva_prezzi(t, serie, percorso, sostituisci=True)
        registra()
        return {
            "ticker": t,
            "stato": "aggiornato",
            "nuovi": nuovi,
            "ultimo": db.ultimo_giorno(t, percorso),
            "fonte": fonte,
        }

    # Aggiornamento parziale: si riscaricano anche alcuni giorni già salvati per
    # verificare che lo storico della fonte non sia stato ricalcolato.
    serie = _scarica(fonte, t, ultimo - timedelta(days=12), oggi, percorso)
    salvata = db.carica_prezzi(t, percorso)
    comuni = serie.index.intersection(salvata.index)
    ricalcolato = False
    if len(comuni):
        scarto = (serie.loc[comuni] / salvata.loc[comuni] - 1).abs().max()
        ricalcolato = bool(scarto > 0.002)
    if ricalcolato:
        serie = _scarica(fonte, t, None, oggi, percorso)
        if len(serie) == 0:
            raise ErroreDati(f"Nessun dato ricevuto per {t}.")
        nuovi = db.salva_prezzi(t, serie, percorso, sostituisci=True)
        registra()
        return {
            "ticker": t,
            "stato": "storico ricalcolato",
            "nuovi": nuovi,
            "ultimo": db.ultimo_giorno(t, percorso),
            "fonte": fonte,
        }

    nuova = serie[serie.index > pd.Timestamp(ultimo)]
    if len(nuova) == 0:
        registra()
        return {"ticker": t, "stato": "nessun nuovo dato", "nuovi": 0, "ultimo": ultimo, "fonte": fonte}
    nuovi = db.salva_prezzi(t, nuova, percorso)
    registra()
    return {
        "ticker": t,
        "stato": "aggiornato",
        "nuovi": nuovi,
        "ultimo": db.ultimo_giorno(t, percorso),
        "fonte": fonte,
    }


def aggiorna_tutti(oggi: date | None = None, percorso=None) -> list[dict]:
    """Aggiorna tutti gli strumenti scaricabili. Gli errori non fermano gli altri."""
    esiti = []
    strumenti = db.carica_strumenti(percorso)
    for r in strumenti.to_dict("records"):
        if r.get("fonte") not in SCARICATORI:
            continue
        try:
            esiti.append(aggiorna_cache(r["ticker"], oggi=oggi, percorso=percorso))
        except ErroreDati as e:
            esiti.append({"ticker": r["ticker"], "stato": "errore", "errore": str(e), "nuovi": 0,
                          "ultimo": None, "fonte": r.get("fonte")})
    return esiti


# ---------------------------------------------------------- importa da CSV

_COLONNE_DATA = ("date", "data", "datetime", "giorno", "time", "timestamp")
_COLONNE_PREZZO = (
    "adj close", "adj_close", "adjclose", "chiusura rettificata", "close", "chiusura",
    "ultimo", "last", "prezzo", "price", "nav", "valore", "value",
)


def leggi_csv_prezzi(file_o_percorso) -> pd.Series:
    """Legge uno storico di prezzi da CSV: serve una colonna con la data e una con il prezzo."""
    try:
        df = pd.read_csv(file_o_percorso, sep=None, engine="python", dtype=str)
    except Exception as e:
        raise ErroreDati(f"Non riesco a leggere il file: {e}") from e
    if len(df) == 0 or len(df.columns) < 2:
        raise ErroreDati("Il file deve avere almeno due colonne (data e prezzo) e una riga di dati.")
    nomi = {str(c).strip().lower(): c for c in df.columns}
    col_data = next((nomi[n] for n in _COLONNE_DATA if n in nomi), None)
    col_prezzo = next((nomi[n] for n in _COLONNE_PREZZO if n in nomi), None)
    if col_data is None or col_prezzo is None:
        raise ErroreDati(
            "Non trovo le colonne giuste. Servono una colonna «Data» (o Date) e una «Chiusura» "
            "(o Close, Prezzo, Ultimo, NAV)."
        )
    testi = df[col_data].astype(str).str.strip()
    iso = testi.str.match(r"^\d{4}-\d{2}-\d{2}").all()
    date_ = pd.to_datetime(testi.str[:10] if iso else testi, errors="coerce", dayfirst=not iso,
                           format="%Y-%m-%d" if iso else None)
    italiano = stile_italiano(df[col_prezzo].tolist())
    valori = df[col_prezzo].map(lambda x: analizza_numero(x, italiano)).astype(float)
    serie = pd.Series(valori.to_numpy(), index=pd.DatetimeIndex(date_))
    serie = serie[serie.index.notna()].dropna()
    serie = serie[serie > 0]
    serie.index = serie.index.normalize()
    serie = serie[~serie.index.duplicated(keep="last")].sort_index()
    if len(serie) < 2:
        raise ErroreDati("Nel file non ci sono abbastanza righe valide (data e prezzo).")
    serie.index.name = "data"
    return serie


def importa_csv_prezzi(
    ticker: str, file_o_percorso, nome: str | None = None, valuta: str = "EUR",
    tipo: str | None = None, percorso=None,
) -> dict:
    t = db.normalizza_ticker(ticker)
    if not t:
        raise ErroreDati("Inserisci un simbolo o un nome breve per lo strumento.")
    if t in {n.upper() for n in SERIE_DEMO} or t == PORTAFOGLIO.upper():
        raise ErroreDati("Questo nome è riservato.")
    serie = leggi_csv_prezzi(file_o_percorso)
    n = db.salva_prezzi(t, serie, percorso, sostituisci=True)
    db.registra_strumento(t, nome=nome, valuta=valuta, fonte="csv", tipo=tipo, aggiornato=db.adesso(),
                          percorso=percorso)
    return {"ticker": t, "stato": "importato", "nuovi": n, "ultimo": serie.index[-1].date(), "fonte": "csv"}

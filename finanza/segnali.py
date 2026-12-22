"""Motore dei segnali tecnici con la loro storia.

Un segnale è una situazione riconoscibile nei prezzi (per esempio «il prezzo supera la media a 200
giorni»). Per ogni segnale si cercano tutte le volte che è comparso in passato e si misura cosa è
successo dopo 5, 20 e 60 giorni di borsa, confrontandolo con un giorno qualsiasi dello stesso storico.

Regole:
- ogni segnale usa solo i dati disponibili fino a quel giorno (nessuno sguardo al futuro);
- un segnale che resta acceso più giorni conta una volta sola: conta il giorno in cui si accende, e
  dopo un caso ne serve almeno un altro distanziato di DISTANZA_MINIMA giorni di borsa;
- quando i casi dello strumento sono pochi si aggiungono quelli degli altri strumenti salvati dello
  stesso tipo, tenendoli distinti nel risultato.

Sono percentuali storiche, non previsioni né consulenza.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Callable

import numpy as np
import pandas as pd

from . import db, indicatori

ORIZZONTI = (5, 20, 60)
ORIZZONTE_PREDEFINITO = 20
DISTANZA_MINIMA = 5          # giorni di borsa tra due casi dello stesso segnale
GIORNI_ATTIVO = 5            # un segnale comparso negli ultimi 5 giorni di borsa è «attivo»
CASI_BUONI = 40   # sotto questa soglia si aggiungono i casi degli altri strumenti
CASI_MINIMI = 10
# Affidabilità in 5 livelli secondo il numero di casi (soglia minima di ciascun livello)
LIVELLI = ((80, "molto buona"), (40, "buona"), (20, "media"), (10, "bassa"), (0, "scarsa"))
IMPOSTAZIONE_SPENTI = "segnali_spenti"
IMPOSTAZIONE_ORIZZONTE = "segnali_orizzonte"
IMPOSTAZIONE_SPIEGAZIONI = "segnali_spiegazioni"


@dataclass(frozen=True)
class Segnale:
    chiave: str
    nome: str
    direzione: int          # +1 al rialzo, -1 al ribasso, 0 neutro
    spiegazione: str
    richiede: str           # "chiusura", "ohlc" oppure "volume"
    calcola: Callable[[pd.DataFrame], pd.Series]


# ------------------------------------------------------------ condizioni

def _accende(condizione: pd.Series) -> pd.Series:
    """Vero solo nel giorno in cui la condizione passa da falsa a vera."""
    c = condizione.fillna(False).astype(bool)
    return c & ~c.shift(1, fill_value=False)


def _incrocio_su(a: pd.Series, b: pd.Series) -> pd.Series:
    return _accende(a > b) & a.shift(1).notna() & b.shift(1).notna()


def _incrocio_giu(a: pd.Series, b: pd.Series) -> pd.Series:
    return _accende(a < b) & a.shift(1).notna() & b.shift(1).notna()


def _c(df):
    return df["chiusura"]


def _medie_su(df):
    c = _c(df)
    return _incrocio_su(c.rolling(50).mean(), c.rolling(200).mean())


def _medie_giu(df):
    c = _c(df)
    return _incrocio_giu(c.rolling(50).mean(), c.rolling(200).mean())


def _sopra_200(df):
    c = _c(df)
    return _incrocio_su(c, c.rolling(200).mean())


def _sotto_200(df):
    c = _c(df)
    return _incrocio_giu(c, c.rolling(200).mean())


def _rsi_basso(df):
    return _accende(indicatori.rsi(_c(df)) < 30)


def _rsi_alto(df):
    return _accende(indicatori.rsi(_c(df)) > 70)


def _macd_su(df):
    m = indicatori.macd(_c(df))
    return _incrocio_su(m["macd"], m["segnale"])


def _macd_giu(df):
    m = indicatori.macd(_c(df))
    return _incrocio_giu(m["macd"], m["segnale"])


def _bollinger_sotto(df):
    b = indicatori.bollinger(_c(df))
    return _accende(_c(df) < b["inferiore"])


def _bollinger_sopra(df):
    b = indicatori.bollinger(_c(df))
    return _accende(_c(df) > b["superiore"])


def _massimo_anno(df):
    c = _c(df)
    return _accende(c > c.shift(1).rolling(252, min_periods=252).max())


def _minimo_anno(df):
    c = _c(df)
    return _accende(c < c.shift(1).rolling(252, min_periods=252).min())


def _resistenza(df):
    c = _c(df)
    return _accende(c > c.shift(1).rolling(60, min_periods=60).max())


def _supporto(df):
    c = _c(df)
    return _accende(c < c.shift(1).rolling(60, min_periods=60).min())


def _calo_20(df):
    c = _c(df)
    return _accende(c / c.cummax() - 1 <= -0.20)


def _inghiotte_su(df):
    o, c = df["apertura"], df["chiusura"]
    prima_giu = c.shift(1) < o.shift(1)
    return prima_giu & (c > o) & (o <= c.shift(1)) & (c >= o.shift(1)) & ((c - o) > (o.shift(1) - c.shift(1)))


def _inghiotte_giu(df):
    o, c = df["apertura"], df["chiusura"]
    prima_su = c.shift(1) > o.shift(1)
    return prima_su & (c < o) & (o >= c.shift(1)) & (c <= o.shift(1)) & ((o - c) > (c.shift(1) - o.shift(1)))


def _martello(df):
    o, h, l, c = df["apertura"], df["massimo"], df["minimo"], df["chiusura"]
    corpo = (c - o).abs()
    ampiezza = (h - l).replace(0, np.nan)
    ombra_bassa = np.minimum(o, c) - l
    ombra_alta = h - np.maximum(o, c)
    in_discesa = c.shift(1) < c.shift(1).rolling(10).mean()
    forma = (ombra_bassa >= 2 * corpo) & (ombra_alta <= corpo.clip(lower=ampiezza * 0.1)) & (corpo / ampiezza <= 0.35)
    return forma.fillna(False) & in_discesa.fillna(False)


def _volumi(df, verso: int):
    v = df["volume"]
    media = v.shift(1).rolling(20, min_periods=20).mean()
    forte = v > 2 * media
    mossa = _c(df).pct_change()
    return _accende(forte & ((mossa > 0) if verso > 0 else (mossa < 0)))


def _calma(df):
    r = np.log(_c(df)).diff()
    vol = r.rolling(20, min_periods=20).std()
    soglia = vol.shift(1).rolling(252, min_periods=252).quantile(0.10)
    return _accende(vol < soglia)


SEGNALI: tuple[Segnale, ...] = (
    Segnale("medie_su", "Media a 50 giorni sopra quella a 200", +1,
            "La media degli ultimi 50 giorni supera quella degli ultimi 200: la tendenza di medio periodo gira al rialzo.",
            "chiusura", _medie_su),
    Segnale("medie_giu", "Media a 50 giorni sotto quella a 200", -1,
            "La media degli ultimi 50 giorni scende sotto quella degli ultimi 200: la tendenza gira al ribasso.",
            "chiusura", _medie_giu),
    Segnale("sopra_200", "Prezzo sopra la media a 200 giorni", +1,
            "Il prezzo torna sopra la media degli ultimi 200 giorni (circa un anno di borsa).", "chiusura", _sopra_200),
    Segnale("sotto_200", "Prezzo sotto la media a 200 giorni", -1,
            "Il prezzo scende sotto la media degli ultimi 200 giorni.", "chiusura", _sotto_200),
    Segnale("rsi_basso", "RSI sotto 30 (forte calo recente)", +1,
            "L'indice RSI misura la forza dei movimenti recenti: sotto 30 il prezzo è sceso molto in poco tempo "
            "e a volte rimbalza.", "chiusura", _rsi_basso),
    Segnale("rsi_alto", "RSI sopra 70 (forte salita recente)", -1,
            "Sopra 70 il prezzo è salito molto in poco tempo e a volte rallenta o ritraccia.", "chiusura", _rsi_alto),
    Segnale("macd_su", "MACD incrocia al rialzo", +1,
            "Il MACD (differenza tra una media veloce e una lenta) supera la sua linea di segnale: lo slancio "
            "cresce.", "chiusura", _macd_su),
    Segnale("macd_giu", "MACD incrocia al ribasso", -1,
            "Il MACD scende sotto la sua linea di segnale: lo slancio diminuisce.", "chiusura", _macd_giu),
    Segnale("bollinger_sotto", "Chiusura sotto la banda di Bollinger", +1,
            "Il prezzo chiude sotto la banda inferiore (media a 20 giorni meno due deviazioni): movimento "
            "insolitamente ampio verso il basso.", "chiusura", _bollinger_sotto),
    Segnale("bollinger_sopra", "Chiusura sopra la banda di Bollinger", -1,
            "Il prezzo chiude sopra la banda superiore: movimento insolitamente ampio verso l'alto.",
            "chiusura", _bollinger_sopra),
    Segnale("massimo_anno", "Nuovo massimo dell'anno", +1,
            "La chiusura più alta degli ultimi 252 giorni di borsa.", "chiusura", _massimo_anno),
    Segnale("minimo_anno", "Nuovo minimo dell'anno", -1,
            "La chiusura più bassa degli ultimi 252 giorni di borsa.", "chiusura", _minimo_anno),
    Segnale("resistenza", "Rottura della resistenza a 3 mesi", +1,
            "Il prezzo supera il livello più alto degli ultimi 60 giorni di borsa.", "chiusura", _resistenza),
    Segnale("supporto", "Rottura del supporto a 3 mesi", -1,
            "Il prezzo scende sotto il livello più basso degli ultimi 60 giorni di borsa.", "chiusura", _supporto),
    Segnale("calo_20", "Calo di oltre il 20% dal massimo", +1,
            "Il prezzo è oltre il 20% sotto il punto più alto raggiunto: fase di forte ribasso, a volte seguita "
            "da un rimbalzo.", "chiusura", _calo_20),
    Segnale("inghiotte_su", "Candela che inghiotte al rialzo", +1,
            "Dopo una giornata in calo, una giornata in rialzo con un corpo che contiene tutto il corpo della "
            "precedente.", "ohlc", _inghiotte_su),
    Segnale("inghiotte_giu", "Candela che inghiotte al ribasso", -1,
            "Dopo una giornata in rialzo, una giornata in calo con un corpo che contiene tutto il corpo della "
            "precedente.", "ohlc", _inghiotte_giu),
    Segnale("martello", "Martello dopo una discesa", +1,
            "Dopo una discesa, una candela con corpo piccolo in alto e una lunga ombra in basso: i compratori "
            "hanno recuperato il calo della giornata.", "ohlc", _martello),
    Segnale("volumi_su", "Volumi alti con rialzo", +1,
            "Scambi oltre il doppio della media degli ultimi 20 giorni in una giornata di rialzo.",
            "volume", lambda df: _volumi(df, +1)),
    Segnale("volumi_giu", "Volumi alti con ribasso", -1,
            "Scambi oltre il doppio della media degli ultimi 20 giorni in una giornata di ribasso.",
            "volume", lambda df: _volumi(df, -1)),
    Segnale("calma", "Oscillazioni molto più basse del solito", 0,
            "Le oscillazioni dell'ultimo mese sono tra le più basse dell'ultimo anno: spesso precedono un "
            "movimento forte, in una direzione o nell'altra.", "chiusura", _calma),
)
PER_CHIAVE = {s.chiave: s for s in SEGNALI}


# ----------------------------------------------------------------- casi

def disponibile(segnale: Segnale, df: pd.DataFrame) -> bool:
    if segnale.richiede == "chiusura":
        return True
    colonne = ["apertura", "massimo", "minimo"] if segnale.richiede == "ohlc" else ["volume"]
    if not all(c in df for c in colonne) or len(df) == 0:
        return False
    return bool(df[colonne].notna().all(axis=1).mean() >= 0.8)


def giorni_accesi(segnale: Segnale, df: pd.DataFrame) -> pd.DatetimeIndex:
    """Giorni in cui il segnale si accende (prima del filtro sulla distanza minima)."""
    if len(df) == 0 or not disponibile(segnale, df):
        return pd.DatetimeIndex([])
    acceso = segnale.calcola(df)
    acceso = acceso.fillna(False).astype(bool) if acceso.dtype != bool else acceso
    return df.index[acceso.reindex(df.index, fill_value=False).to_numpy()]


def casi(segnale: Segnale, df: pd.DataFrame, distanza: int = DISTANZA_MINIMA) -> pd.DatetimeIndex:
    """Giorni dei casi, con almeno «distanza» giorni di borsa tra uno e l'altro."""
    accesi = giorni_accesi(segnale, df)
    if len(accesi) == 0:
        return accesi
    posizioni = df.index.get_indexer(accesi)
    tenuti, ultima = [], -10**9
    for p in posizioni:
        if p - ultima >= distanza:
            tenuti.append(p)
            ultima = p
    return df.index[tenuti]


def rendimenti_dopo(chiusure: pd.Series, giorni: pd.DatetimeIndex, orizzonte: int) -> np.ndarray:
    """Rendimento da quel giorno a «orizzonte» giorni di borsa dopo (solo se quel giorno esiste già)."""
    c = chiusure.to_numpy(float)
    pos = chiusure.index.get_indexer(giorni)
    pos = pos[(pos >= 0) & (pos + orizzonte < len(c))]
    return c[pos + orizzonte] / c[pos] - 1


def casi_indipendenti(chiusure: pd.Series, giorni: pd.DatetimeIndex, orizzonte: int) -> float:
    """Quanti casi valgono come indipendenti: un caso a meno di «orizzonte» giorni dal precedente guarda in parte
    gli stessi giorni e vale solo per la parte nuova (distanza / orizzonte). Calcolato sulle date vere."""
    pos = chiusure.index.get_indexer(giorni)
    pos = np.sort(pos[(pos >= 0) & (pos + orizzonte < len(chiusure))])
    if len(pos) == 0:
        return 0.0
    return float(1 + np.minimum(1.0, np.diff(pos) / max(orizzonte, 1)).sum())


def base(chiusure: pd.Series, orizzonte: int) -> np.ndarray:
    """Rendimenti di tutti i giorni (un «giorno qualsiasi»)."""
    c = chiusure.to_numpy(float)
    if len(c) <= orizzonte:
        return np.array([])
    return c[orizzonte:] / c[:-orizzonte] - 1


def affidabilita(n: int, incrociati: bool = False) -> str:
    """Da «scarsa» a «molto buona» secondo i casi; i casi presi da altri strumenti valgono un livello in meno,
    perché strumenti diversi non si comportano mai del tutto allo stesso modo."""
    livello = next(i for i, (soglia, _) in enumerate(LIVELLI) if n >= soglia)
    if incrociati:
        livello = min(livello + 1, len(LIVELLI) - 1)
    return LIVELLI[livello][1]


# come leggere il numero di casi, in parole semplici (non dice se il segnale funziona)
QUANTI_CASI = {"scarsa": "pochissimi", "bassa": "pochi", "media": "abbastanza", "buona": "molti",
               "molto buona": "moltissimi"}
Z_OLTRE_IL_CASO = 3.0       # severo: si guardano decine di segnali, qualcuno «funziona» sempre per caso
VANTAGGIO_UTILE = 0.10      # almeno 10 punti in più (o in meno) di un giorno qualsiasi
CASI_UTILI = 20             # casi indipendenti


def statistiche(rend: np.ndarray, rend_base: np.ndarray, orizzonte: int = ORIZZONTE_PREDEFINITO,
                distanza: int = DISTANZA_MINIMA, n_effettivo: float | None = None) -> dict:
    n = int(len(rend))
    esito = {"casi": n, "affidabilita": affidabilita(n), "in_rialzo": None, "mediana": None, "peggiore": None,
             "migliore": None, "base_in_rialzo": None, "vantaggio": None, "oltre_il_caso": False}
    if len(rend_base):
        esito["base_in_rialzo"] = float((rend_base > 0).mean())
    if n:
        esito.update(in_rialzo=float((rend > 0).mean()), mediana=float(np.median(rend)),
                     peggiore=float(rend.min()), migliore=float(rend.max()))
        if esito["base_in_rialzo"] is not None:
            esito["vantaggio"] = esito["in_rialzo"] - esito["base_in_rialzo"]
            # con pochi casi anche il puro caso produce scarti di qualche punto. Due correzioni:
            # 1) i casi a meno di «orizzonte» giorni l'uno dall'altro guardano in parte gli stessi giorni: valgono
            #    come meno casi indipendenti (n effettivo);
            # 2) si guardano decine di segnali per tre orizzonti: con la soglia solita (2 errori) uno su venti
            #    sembrerebbe funzionare per puro caso, quindi la soglia è 3 errori.
            b = esito["base_in_rialzo"]
            n_eff = max(1.0, n_effettivo if n_effettivo is not None else n * min(1.0, distanza / max(orizzonte, 1)))
            errore = np.sqrt(max(b * (1 - b), 1e-9) / n_eff)
            esito["casi_indipendenti"] = round(n_eff, 1)
            esito["oltre_il_caso"] = bool(n_eff >= CASI_MINIMI and abs(esito["vantaggio"]) > Z_OLTRE_IL_CASO * errore)
            esito["utile"] = bool(esito["oltre_il_caso"] and abs(esito["vantaggio"]) >= VANTAGGIO_UTILE
                                  and n_eff >= CASI_UTILI)
    esito.setdefault("utile", False)
    return esito


# ------------------------------------------------------------ impostazioni

def spenti(percorso=None) -> set[str]:
    try:
        return set(json.loads(db.leggi_impostazione(IMPOSTAZIONE_SPENTI, "[]", percorso) or "[]"))
    except (json.JSONDecodeError, TypeError):
        return set()


def imposta_spenti(chiavi: set[str], percorso=None) -> None:
    db.scrivi_impostazione(IMPOSTAZIONE_SPENTI, json.dumps(sorted(chiavi)), percorso)


def orizzonte(percorso=None) -> int:
    try:
        n = int(float(db.leggi_impostazione(IMPOSTAZIONE_ORIZZONTE, ORIZZONTE_PREDEFINITO, percorso)))
    except (TypeError, ValueError):
        n = ORIZZONTE_PREDEFINITO
    return n if n in ORIZZONTI else ORIZZONTE_PREDEFINITO


def imposta_orizzonte(n: int, percorso=None) -> None:
    db.scrivi_impostazione(IMPOSTAZIONE_ORIZZONTE, str(n if n in ORIZZONTI else ORIZZONTE_PREDEFINITO), percorso)


def spiegazioni_attive(percorso=None) -> bool:
    """Riquadro con la spiegazione dell'affidabilità al passaggio del mouse (acceso se mai scelto)."""
    return str(db.leggi_impostazione(IMPOSTAZIONE_SPIEGAZIONI, "1", percorso)) != "0"


def imposta_spiegazioni(attive: bool, percorso=None) -> None:
    db.scrivi_impostazione(IMPOSTAZIONE_SPIEGAZIONI, "1" if attive else "0", percorso)


_SIGNIFICATO = {
    "scarsa": "Meno di 10 casi: bastano pochi casi in più per cambiare molto la percentuale. "
              "Prendila come un indizio, non come un dato.",
    "bassa": "Tra 10 e 19 casi: la percentuale dà un'idea, ma è ancora molto incerta.",
    "media": "Tra 20 e 39 casi: la percentuale è indicativa, con un margine di errore ancora ampio.",
    "buona": "Tra 40 e 79 casi: la percentuale è abbastanza stabile.",
    "molto buona": "80 casi o più: la percentuale è stabile, pochi casi in più quasi non la cambierebbero.",
}


def margine(st: dict) -> float | None:
    """Margine di errore approssimato (in punti) della percentuale «in rialzo», al 95%."""
    n, p = st.get("casi") or 0, st.get("in_rialzo")
    if not n or p is None:
        return None
    return 196 * math.sqrt(p * (1 - p) / n)


def spiega_affidabilita(st: dict | None, origine: str = "propri", ticker: str = "",
                        casi_propri: int | None = None) -> str:
    """Testo del riquadro che spiega perché l'affidabilità è quella (testo semplice, più righe)."""
    if not st or not st.get("casi"):
        return "Nessun caso nella storia dei prezzi: non c'è niente da misurare, quindi l'affidabilità è scarsa."
    livello = st["affidabilita"]
    da_casi = affidabilita(st["casi"])
    righe = [f"Affidabilità {livello}: {st['casi']} {'caso' if st['casi'] == 1 else 'casi'}.",
             _SIGNIFICATO.get(da_casi, "")]
    m = margine(st)
    if m is not None:
        righe.append(f"La percentuale «in rialzo» può scostarsi di circa ±{m:.0f} punti da quella vera.")
    if origine == "incrociati":
        altri = st.get("strumenti") or []
        propri = casi_propri if casi_propri is not None else st["casi"] - st.get("casi_altri", 0)
        nomi = ", ".join(altri[:4]) + ("…" if len(altri) > 4 else "")
        scende = (f"il livello scende da {da_casi} a {livello}" if da_casi != livello
                  else "il livello resta scarsa, il più basso")
        righe.append(f"Di questi, {propri} sono di {ticker or 'questo strumento'} e {st.get('casi_altri', 0)} di "
                     f"altri strumenti dello stesso tipo ({nomi}): poiché strumenti diversi non si comportano "
                     f"del tutto allo stesso modo, {scende}.")
    righe.append("L'affidabilità dice quanto fidarti della percentuale, non se il segnale funziona: "
                  "per quello guarda la differenza con un giorno qualsiasi.")
    return "\n".join(r for r in righe if r)


# ----------------------------------------------------------------- analisi

def _tabella(ticker: str, percorso=None) -> pd.DataFrame:
    df = db.carica_ohlc(ticker, percorso)
    df = df[df["chiusura"] > 0]
    return df[~df.index.duplicated(keep="last")].sort_index()


def gruppo_di(ticker: str, percorso=None) -> list[str]:
    """Gli altri strumenti salvati dello stesso tipo (o tutti, se il tipo non è indicato)."""
    strumenti = db.carica_strumenti(percorso)
    if len(strumenti) == 0:
        return []
    mio = db.strumento(ticker, percorso) or {}
    tipo = (mio.get("tipo") or "").strip()
    altri = strumenti[strumenti["ticker"] != db.normalizza_ticker(ticker)]
    # i prezzi dimostrativi sono inventati: non si mescolano mai con quelli veri (e viceversa)
    demo = altri["fonte"].fillna("") == "demo"
    altri = altri[demo] if mio.get("fonte") == "demo" else altri[~demo]
    if tipo:
        stesso = altri[altri["tipo"].fillna("").str.strip() == tipo]
        if len(stesso):
            altri = stesso
    return [t for t, g in zip(altri["ticker"], altri["giorni"]) if g and g > 260]


def analizza(ticker: str, percorso=None, orizzonte_giorni: int | None = None, incrocia: bool = True,
             tabella: pd.DataFrame | None = None, oggi: pd.Timestamp | None = None) -> dict:
    """Tutti i segnali accesi per lo strumento, con statistiche proprie e, se servono, incrociate."""
    n_giorni = orizzonte_giorni or orizzonte(percorso)
    df = tabella if tabella is not None else _tabella(ticker, percorso)
    esclusi = spenti(percorso)
    chiusure = df["chiusura"]
    rend_base_propri = base(chiusure, n_giorni)
    altri: dict[str, pd.DataFrame] | None = None
    elenco = []
    for s in SEGNALI:
        if s.chiave in esclusi:
            continue
        voce = {"chiave": s.chiave, "nome": s.nome, "direzione": s.direzione, "spiegazione": s.spiegazione,
                "disponibile": disponibile(s, df)}
        if not voce["disponibile"]:
            voce["motivo"] = ("servono apertura, massimo e minimo" if s.richiede == "ohlc"
                              else "servono i volumi")
            elenco.append(voce)
            continue
        giorni = casi(s, df)
        voce["ultima_volta"] = giorni[-1].date() if len(giorni) else None
        recenti = giorni[giorni.isin(df.index[-GIORNI_ATTIVO:])] if len(df) else giorni[:0]
        voce["attivo"] = bool(len(recenti))
        voce["giorni_fa"] = int(len(df) - 1 - df.index.get_loc(recenti[-1])) if len(recenti) else None
        voce["date_casi"] = list(giorni)
        propri = statistiche(rendimenti_dopo(chiusure, giorni, n_giorni), rend_base_propri, n_giorni,
                             n_effettivo=casi_indipendenti(chiusure, giorni, n_giorni))
        voce["propri"] = propri
        voce["incrociati"] = None
        if incrocia and propri["casi"] < CASI_BUONI:
            if altri is None:
                altri = {t: _tabella(t, percorso) for t in gruppo_di(ticker, percorso)}
            rend = [rendimenti_dopo(chiusure, giorni, n_giorni)]
            rend_base = [rend_base_propri]
            indipendenti = casi_indipendenti(chiusure, giorni, n_giorni)
            usati = []
            for t, d in altri.items():
                if not disponibile(s, d):
                    continue
                g = casi(s, d)
                r = rendimenti_dopo(d["chiusura"], g, n_giorni)
                if len(r):
                    rend.append(r)
                    usati.append(t)
                    indipendenti += casi_indipendenti(d["chiusura"], g, n_giorni)
                rend_base.append(base(d["chiusura"], n_giorni))
            if usati:
                insieme = statistiche(np.concatenate(rend), np.concatenate(rend_base), n_giorni,
                                      n_effettivo=indipendenti)
                insieme["strumenti"] = usati
                insieme["casi_altri"] = insieme["casi"] - propri["casi"]
                insieme["affidabilita"] = affidabilita(insieme["casi"], incrociati=True)
                voce["incrociati"] = insieme
        elenco.append(voce)
    attivi = [v for v in elenco if v.get("attivo")]
    return {"ticker": db.normalizza_ticker(ticker), "orizzonte": n_giorni, "segnali": elenco, "attivi": attivi,
            "ultimo_giorno": df.index[-1].date() if len(df) else None,
            "riepilogo": riepilogo(attivi)}


def statistiche_da_mostrare(voce: dict) -> tuple[dict | None, str]:
    """Le statistiche più solide (proprie se bastano, altrimenti incrociate) e da dove vengono."""
    propri = voce.get("propri")
    incrociati = voce.get("incrociati")
    if propri is None:
        return None, ""
    if incrociati and propri["casi"] < CASI_BUONI and incrociati["casi"] > propri["casi"]:
        return incrociati, "incrociati"
    return propri, "propri"


def riepilogo(attivi: list[dict]) -> str:
    if not attivi:
        return "Nessun segnale comparso negli ultimi 5 giorni di borsa."
    su = sum(1 for v in attivi if v["direzione"] > 0)
    giu = sum(1 for v in attivi if v["direzione"] < 0)
    neutri = len(attivi) - su - giu
    parti = []
    if su:
        parti.append(f"{su} al rialzo")
    if giu:
        parti.append(f"{giu} al ribasso")
    if neutri:
        parti.append(f"{neutri} {'neutro' if neutri == 1 else 'neutri'}")
    totale = len(attivi)
    return f"{totale} {'segnale' if totale == 1 else 'segnali'} negli ultimi 5 giorni di borsa: " + ", ".join(parti) + "."


def _pct(x: float | None, segno: bool = True) -> str:
    if x is None:
        return "—"
    return (f"{x * 100:+.1f}%" if segno else f"{x * 100:.0f}%").replace(".", ",")


def _casi(n: int) -> str:
    return f"{n} {'caso' if n == 1 else 'casi'}"


def _volte(n: int) -> str:
    return "una volta" if n == 1 else f"{n} volte"


def frase(voce: dict, orizzonte_giorni: int, ticker: str) -> str:
    """Spiegazione di un segnale con la sua storia, in italiano semplice."""
    st, origine = statistiche_da_mostrare(voce)
    if st is None:
        return voce.get("motivo", "")
    if st["casi"] == 0:
        return f"Nella storia disponibile non ci sono casi con almeno {orizzonte_giorni} giorni di borsa dopo."
    dove = f"nella storia di {ticker}" if origine == "propri" else (
        f"su {ticker} e su {len(st['strumenti'])} {'altro strumento' if len(st['strumenti']) == 1 else 'altri strumenti'} "
        f"dello stesso tipo ({_casi(voce['propri']['casi'])} di {ticker}, {st['casi_altri']} degli altri)")
    testo = (f"È successo {_volte(st['casi'])} {dove}: dopo {orizzonte_giorni} giorni di borsa il prezzo era più alto "
             f"nel {_pct(st['in_rialzo'], False)} dei casi (rendimento mediano {_pct(st['mediana'])}, caso peggiore "
             f"{_pct(st['peggiore'])}).")
    if st["base_in_rialzo"] is not None and st["vantaggio"] is not None:
        punti = round(st["vantaggio"] * 100)
        testo += (f" In un giorno qualsiasi la percentuale era {_pct(st['base_in_rialzo'], False)}: "
                  f"{'vantaggio' if punti >= 0 else 'svantaggio'} di {abs(punti)} {'punto' if abs(punti) == 1 else 'punti'}")
        testo += ("." if st["oltre_il_caso"] else
                  ", una differenza troppo piccola per escludere che sia dovuta al caso.")
    testo += f" Casi storici: {QUANTI_CASI.get(st['affidabilita'], st['affidabilita'])}."
    return testo

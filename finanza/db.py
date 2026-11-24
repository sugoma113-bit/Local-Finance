"""Archivio locale (SQLite): posizioni, strumenti, prezzi, serie macro, documenti, impostazioni.

Il file si trova in  dati/finanza.db  dentro la cartella dell'app, quindi resta
sul tuo disco. Per usare un altro percorso imposta la variabile d'ambiente
FINANZA_DB.

Versione 2 dello schema: rispetto alla 1 aggiunge la valuta delle posizioni,
l'anagrafica degli strumenti, le serie macroeconomiche e una cache di documenti.
Un database della versione 1 viene aggiornato automaticamente senza perdere dati.
"""

from __future__ import annotations

import json
import math
import os
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path

import pandas as pd

VERSIONE_SCHEMA = 2

COLONNE_POSIZIONI = [
    "ticker",
    "nome",
    "tipo",
    "valuta",
    "quantita",
    "prezzo_carico",
    "prezzo_attuale",
    "stop_pct",
    "massimo",
]
TIPI = ("Azione", "PAC")
VALUTE = ("EUR", "USD", "GBP", "CHF", "JPY", "SEK", "NOK", "DKK", "CAD", "AUD", "PLN", "HKD")
STOP_PREDEFINITO = 15.0


def percorso_db() -> Path:
    env = os.environ.get("FINANZA_DB")
    if env:
        return Path(env)
    return Path(__file__).resolve().parent.parent / "dati" / "finanza.db"


_SCHEMA = """
CREATE TABLE IF NOT EXISTS posizioni (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker TEXT NOT NULL,
    nome TEXT,
    tipo TEXT NOT NULL DEFAULT 'Azione',
    valuta TEXT NOT NULL DEFAULT 'EUR',
    quantita REAL,
    prezzo_carico REAL,
    prezzo_attuale REAL,
    stop_pct REAL,
    massimo REAL
);
CREATE TABLE IF NOT EXISTS prezzi (
    ticker TEXT NOT NULL,
    data TEXT NOT NULL,
    chiusura REAL NOT NULL,
    PRIMARY KEY (ticker, data)
);
CREATE TABLE IF NOT EXISTS impostazioni (
    chiave TEXT PRIMARY KEY,
    valore TEXT
);
CREATE TABLE IF NOT EXISTS strumenti (
    ticker TEXT PRIMARY KEY,
    nome TEXT,
    valuta TEXT NOT NULL DEFAULT 'EUR',
    fonte TEXT,
    tipo TEXT,
    aggiornato TEXT
);
CREATE TABLE IF NOT EXISTS serie_macro (
    codice TEXT NOT NULL,
    data TEXT NOT NULL,
    valore REAL NOT NULL,
    PRIMARY KEY (codice, data)
);
CREATE TABLE IF NOT EXISTS documenti (
    chiave TEXT PRIMARY KEY,
    contenuto TEXT NOT NULL,
    aggiornato TEXT NOT NULL
);
"""

_PRONTI: set[str] = set()


def _prepara(conn: sqlite3.Connection) -> None:
    """Crea le tabelle mancanti e aggiorna un database della versione precedente."""
    # Un database v1 ha la tabella posizioni senza la colonna "valuta".
    esistenti = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "posizioni" in esistenti:
        colonne = {r[1] for r in conn.execute("PRAGMA table_info(posizioni)")}
        if "valuta" not in colonne:
            conn.execute("ALTER TABLE posizioni ADD COLUMN valuta TEXT NOT NULL DEFAULT 'EUR'")
    conn.executescript(_SCHEMA)
    versione = conn.execute("PRAGMA user_version").fetchone()[0]
    if versione < VERSIONE_SCHEMA:
        # I prezzi scaricati con la versione 1 provenivano tutti da Yahoo Finance.
        conn.execute(
            "INSERT OR IGNORE INTO strumenti (ticker, fonte) SELECT DISTINCT ticker, 'yahoo' FROM prezzi"
        )
        conn.execute(f"PRAGMA user_version = {VERSIONE_SCHEMA}")
    conn.commit()


@contextmanager
def connessione(percorso: str | Path | None = None):
    p = Path(percorso) if percorso else percorso_db()
    p.parent.mkdir(parents=True, exist_ok=True)
    nuovo = not p.exists()
    conn = sqlite3.connect(p, timeout=30)
    try:
        chiave = str(p.resolve())
        if nuovo or chiave not in _PRONTI:
            _prepara(conn)
            _PRONTI.add(chiave)
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def adesso() -> str:
    return datetime.now().isoformat(timespec="seconds")


# ---------------------------------------------------------------- utilità

def _testo(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and math.isnan(v):
        return ""
    try:
        if pd.isna(v):
            return ""
    except (TypeError, ValueError):
        pass
    return str(v).strip()


def _num(v, predefinito: float | None = None) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return predefinito
    if math.isnan(x) or math.isinf(x):
        return predefinito
    return x


def normalizza_ticker(ticker) -> str:
    return _testo(ticker).upper()


def normalizza_valuta(valuta, predefinita: str = "EUR") -> str:
    v = _testo(valuta).upper()
    return v if len(v) == 3 and v.isalpha() else predefinita


# --------------------------------------------------------------- posizioni

def carica_posizioni(percorso=None) -> pd.DataFrame:
    with connessione(percorso) as c:
        df = pd.read_sql_query(
            f"SELECT {', '.join(COLONNE_POSIZIONI)} FROM posizioni ORDER BY id", c
        )
    for col in ("quantita", "prezzo_carico", "prezzo_attuale", "stop_pct", "massimo"):
        df[col] = pd.to_numeric(df[col], errors="coerce").astype(float)
    for col in ("ticker", "nome", "tipo", "valuta"):
        df[col] = df[col].fillna("").astype(object)
    return df


def salva_posizioni(df: pd.DataFrame, percorso=None, stop_predefinito: float = STOP_PREDEFINITO) -> int:
    """Sostituisce l'elenco delle posizioni. Le righe senza ticker vengono scartate."""
    righe = []
    for r in df.to_dict("records"):
        ticker = normalizza_ticker(r.get("ticker"))
        if not ticker:
            continue
        tipo = _testo(r.get("tipo"))
        if tipo not in TIPI:
            tipo = "Azione"
        stop = _num(r.get("stop_pct"), stop_predefinito)
        if stop is None or not 0 < stop < 100:
            stop = stop_predefinito
        righe.append(
            (
                ticker,
                _testo(r.get("nome")),
                tipo,
                normalizza_valuta(r.get("valuta")),
                _num(r.get("quantita")),
                _num(r.get("prezzo_carico")),
                _num(r.get("prezzo_attuale")),
                stop,
                _num(r.get("massimo")),
            )
        )
    with connessione(percorso) as c:
        c.execute("DELETE FROM posizioni")
        c.executemany(
            "INSERT INTO posizioni (ticker, nome, tipo, valuta, quantita, prezzo_carico, "
            "prezzo_attuale, stop_pct, massimo) VALUES (?,?,?,?,?,?,?,?,?)",
            righe,
        )
    return len(righe)


# ---------------------------------------------------------------- strumenti

def registra_strumento(
    ticker: str,
    nome: str | None = None,
    valuta: str | None = None,
    fonte: str | None = None,
    tipo: str | None = None,
    aggiornato: str | None = None,
    percorso=None,
) -> None:
    """Crea o aggiorna l'anagrafica di uno strumento. I campi None restano invariati."""
    t = normalizza_ticker(ticker)
    if not t:
        raise ValueError("Simbolo mancante.")
    with connessione(percorso) as c:
        c.execute("INSERT OR IGNORE INTO strumenti (ticker) VALUES (?)", (t,))
        for colonna, valore in (
            ("nome", None if nome is None else _testo(nome)),
            ("valuta", None if valuta is None else normalizza_valuta(valuta)),
            ("fonte", fonte),
            ("tipo", tipo),
            ("aggiornato", aggiornato),
        ):
            if valore is not None:
                c.execute(f"UPDATE strumenti SET {colonna} = ? WHERE ticker = ?", (valore, t))


def strumento(ticker: str, percorso=None) -> dict | None:
    t = normalizza_ticker(ticker)
    with connessione(percorso) as c:
        r = c.execute(
            "SELECT ticker, nome, valuta, fonte, tipo, aggiornato FROM strumenti WHERE ticker = ?", (t,)
        ).fetchone()
    if not r:
        return None
    return dict(zip(("ticker", "nome", "valuta", "fonte", "tipo", "aggiornato"), r))


def carica_strumenti(percorso=None) -> pd.DataFrame:
    """Anagrafica degli strumenti con il riepilogo dei prezzi salvati."""
    with connessione(percorso) as c:
        df = pd.read_sql_query(
            "SELECT s.ticker, s.nome, s.valuta, s.fonte, s.tipo, s.aggiornato, "
            "MIN(p.data) AS primo, MAX(p.data) AS ultimo, COUNT(p.data) AS giorni "
            "FROM strumenti s LEFT JOIN prezzi p ON p.ticker = s.ticker "
            "GROUP BY s.ticker ORDER BY s.ticker",
            c,
        )
    return df


def elimina_strumento(ticker: str, percorso=None) -> None:
    t = normalizza_ticker(ticker)
    with connessione(percorso) as c:
        c.execute("DELETE FROM prezzi WHERE ticker = ?", (t,))
        c.execute("DELETE FROM strumenti WHERE ticker = ?", (t,))
        c.execute("DELETE FROM documenti WHERE chiave = ?", (f"fondamentali:{t}",))


# ------------------------------------------------------------------ prezzi

def salva_prezzi(ticker: str, serie: pd.Series, percorso=None, sostituisci: bool = False) -> int:
    t = normalizza_ticker(ticker)
    s = serie.dropna()
    righe = [(t, pd.Timestamp(i).strftime("%Y-%m-%d"), float(v)) for i, v in s.items()]
    with connessione(percorso) as c:
        c.execute("INSERT OR IGNORE INTO strumenti (ticker) VALUES (?)", (t,))
        if sostituisci:
            c.execute("DELETE FROM prezzi WHERE ticker = ?", (t,))
        c.executemany("INSERT OR REPLACE INTO prezzi (ticker, data, chiusura) VALUES (?,?,?)", righe)
    return len(righe)


def carica_prezzi(ticker: str, percorso=None) -> pd.Series:
    t = normalizza_ticker(ticker)
    with connessione(percorso) as c:
        df = pd.read_sql_query(
            "SELECT data, chiusura FROM prezzi WHERE ticker = ? ORDER BY data", c, params=(t,)
        )
    serie = pd.Series(
        df["chiusura"].astype(float).to_numpy(),
        index=pd.to_datetime(df["data"]),
        name=t,
    )
    serie.index.name = "data"
    return serie


def ultimo_giorno(ticker: str, percorso=None) -> date | None:
    t = normalizza_ticker(ticker)
    with connessione(percorso) as c:
        riga = c.execute("SELECT MAX(data) FROM prezzi WHERE ticker = ?", (t,)).fetchone()
    if not riga or riga[0] is None:
        return None
    return date.fromisoformat(riga[0])


def ultimo_prezzo(ticker: str, percorso=None) -> float | None:
    t = normalizza_ticker(ticker)
    with connessione(percorso) as c:
        riga = c.execute(
            "SELECT chiusura FROM prezzi WHERE ticker = ? ORDER BY data DESC LIMIT 1", (t,)
        ).fetchone()
    return float(riga[0]) if riga else None


def riepilogo_cache(percorso=None) -> pd.DataFrame:
    with connessione(percorso) as c:
        df = pd.read_sql_query(
            "SELECT ticker AS Simbolo, MIN(data) AS 'Primo giorno', MAX(data) AS 'Ultimo giorno', "
            "COUNT(*) AS Giorni FROM prezzi GROUP BY ticker ORDER BY ticker",
            c,
        )
    return df


def elenco_ticker(percorso=None) -> list[str]:
    """Simboli per cui esiste almeno un prezzo salvato."""
    with connessione(percorso) as c:
        righe = c.execute("SELECT DISTINCT ticker FROM prezzi ORDER BY ticker").fetchall()
    return [r[0] for r in righe]


def elimina_prezzi(ticker: str, percorso=None) -> None:
    """Compatibilità con la versione 1: elimina strumento e prezzi."""
    elimina_strumento(ticker, percorso)


# -------------------------------------------------------------- serie macro

def salva_serie_macro(codice: str, serie: pd.Series, percorso=None, sostituisci: bool = True) -> int:
    s = serie.dropna()
    righe = [(codice, pd.Timestamp(i).strftime("%Y-%m-%d"), float(v)) for i, v in s.items()]
    with connessione(percorso) as c:
        if sostituisci:
            c.execute("DELETE FROM serie_macro WHERE codice = ?", (codice,))
        c.executemany(
            "INSERT OR REPLACE INTO serie_macro (codice, data, valore) VALUES (?,?,?)", righe
        )
    return len(righe)


def carica_serie_macro(codice: str, percorso=None) -> pd.Series:
    with connessione(percorso) as c:
        df = pd.read_sql_query(
            "SELECT data, valore FROM serie_macro WHERE codice = ? ORDER BY data", c, params=(codice,)
        )
    serie = pd.Series(df["valore"].astype(float).to_numpy(), index=pd.to_datetime(df["data"]), name=codice)
    serie.index.name = "data"
    return serie


def codici_macro(percorso=None) -> list[str]:
    with connessione(percorso) as c:
        righe = c.execute("SELECT DISTINCT codice FROM serie_macro ORDER BY codice").fetchall()
    return [r[0] for r in righe]


# ---------------------------------------------------------------- documenti

def salva_documento(chiave: str, contenuto, percorso=None) -> None:
    testo = json.dumps(contenuto, ensure_ascii=False)
    with connessione(percorso) as c:
        c.execute(
            "INSERT OR REPLACE INTO documenti (chiave, contenuto, aggiornato) VALUES (?,?,?)",
            (chiave, testo, adesso()),
        )


def carica_documento(chiave: str, percorso=None):
    """Ritorna (contenuto, aggiornato) oppure (None, None)."""
    with connessione(percorso) as c:
        r = c.execute("SELECT contenuto, aggiornato FROM documenti WHERE chiave = ?", (chiave,)).fetchone()
    if not r:
        return None, None
    try:
        return json.loads(r[0]), r[1]
    except json.JSONDecodeError:
        return None, None


def chiavi_documenti(prefisso: str = "", percorso=None) -> list[str]:
    with connessione(percorso) as c:
        righe = c.execute(
            "SELECT chiave FROM documenti WHERE chiave LIKE ? ORDER BY chiave", (prefisso + "%",)
        ).fetchall()
    return [r[0] for r in righe]


def elimina_documento(chiave: str, percorso=None) -> None:
    with connessione(percorso) as c:
        c.execute("DELETE FROM documenti WHERE chiave = ?", (chiave,))


# ------------------------------------------------------------ impostazioni

def leggi_impostazione(chiave: str, predefinito=None, percorso=None):
    with connessione(percorso) as c:
        riga = c.execute("SELECT valore FROM impostazioni WHERE chiave = ?", (chiave,)).fetchone()
    return riga[0] if riga and riga[0] is not None else predefinito


def leggi_numero(chiave: str, predefinito: float, percorso=None) -> float:
    v = _num(leggi_impostazione(chiave, None, percorso))
    return predefinito if v is None else v


def scrivi_impostazione(chiave: str, valore, percorso=None) -> None:
    with connessione(percorso) as c:
        if valore is None or str(valore).strip() == "":
            c.execute("DELETE FROM impostazioni WHERE chiave = ?", (chiave,))
        else:
            c.execute(
                "INSERT OR REPLACE INTO impostazioni (chiave, valore) VALUES (?, ?)",
                (chiave, str(valore).strip()),
            )


# ------------------------------------------------------------------ pulizia

def svuota(tabelle=("posizioni", "prezzi", "strumenti", "serie_macro", "documenti"), percorso=None) -> None:
    ammesse = {"posizioni", "prezzi", "strumenti", "serie_macro", "documenti", "impostazioni"}
    with connessione(percorso) as c:
        for t in tabelle:
            if t in ammesse:
                c.execute(f"DELETE FROM {t}")

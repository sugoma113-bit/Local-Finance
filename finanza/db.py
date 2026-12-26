"""Archivio locale (SQLite): posizioni, strumenti, prezzi, serie macro, documenti, impostazioni,
simulazioni salvate e, per il Bilancio, conti, categorie, movimenti, abbonamenti, regole e profili.

Il percorso del file si imposta con la variabile d'ambiente FINANZA_DB (l'app la imposta sulla
cartella dei dati scelta dall'utente).

Versioni dello schema:
  1  posizioni e prezzi
  2  valuta delle posizioni, anagrafica degli strumenti, serie macro, documenti
  3  codice unico e date di creazione/modifica per i dati dell'utente (sincronizzazione futura),
     simulazioni salvate, tabelle del Bilancio (importi in centesimi), registro degli aggiornamenti.
  4  fonte di ogni prezzo e di ogni valore macro, conteggio giornaliero delle richieste alle fonti,
     esiti della verifica incrociata tra fonti.
  5  apertura, massimo, minimo e volume di ogni giorno (per le candele), grafici e periodi salvati.
Un archivio di una versione precedente viene aggiornato in automatico, dopo averne fatto una copia
nella stessa cartella.
"""

from __future__ import annotations

import json
import math
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from urllib.parse import quote

import pandas as pd

VERSIONE_SCHEMA = 11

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

# Tabelle con i dati inseriti dall'utente: hanno un codice unico (uuid), le date di creazione e di
# modifica e la data di eliminazione (le righe eliminate restano come «segnaposto» per la
# sincronizzazione futura). Prezzi e serie macro sono copie riscaricabili e non ne hanno bisogno.
_SCHEMA_V3 = """
CREATE TABLE IF NOT EXISTS registro_versioni (
    versione INTEGER NOT NULL,
    data TEXT NOT NULL,
    nota TEXT
);
CREATE TABLE IF NOT EXISTS simulazioni (
    uuid TEXT PRIMARY KEY,
    nome TEXT NOT NULL,
    tipo TEXT NOT NULL,
    parametri TEXT NOT NULL,
    risultato TEXT,
    creato TEXT NOT NULL,
    modificato TEXT NOT NULL,
    eliminato TEXT
);
CREATE TABLE IF NOT EXISTS conti (
    uuid TEXT PRIMARY KEY,
    nome TEXT NOT NULL,
    istituto TEXT,
    tipo TEXT NOT NULL DEFAULT 'corrente',
    valuta TEXT NOT NULL DEFAULT 'EUR',
    saldo_iniziale_cent INTEGER NOT NULL DEFAULT 0,
    data_saldo_iniziale TEXT,
    colore TEXT,
    ordine INTEGER NOT NULL DEFAULT 0,
    archiviato INTEGER NOT NULL DEFAULT 0,
    creato TEXT NOT NULL,
    modificato TEXT NOT NULL,
    eliminato TEXT
);
CREATE TABLE IF NOT EXISTS categorie (
    uuid TEXT PRIMARY KEY,
    nome TEXT NOT NULL,
    tipo TEXT NOT NULL DEFAULT 'uscita',
    colore TEXT,
    icona TEXT,
    genitore TEXT REFERENCES categorie(uuid),
    ordine INTEGER NOT NULL DEFAULT 0,
    predefinita INTEGER NOT NULL DEFAULT 0,
    creato TEXT NOT NULL,
    modificato TEXT NOT NULL,
    eliminato TEXT
);
CREATE TABLE IF NOT EXISTS movimenti (
    uuid TEXT PRIMARY KEY,
    conto TEXT NOT NULL REFERENCES conti(uuid),
    data TEXT NOT NULL,
    importo_cent INTEGER NOT NULL,
    valuta TEXT NOT NULL DEFAULT 'EUR',
    descrizione TEXT,
    controparte TEXT,
    categoria TEXT REFERENCES categorie(uuid),
    stato_categoria TEXT NOT NULL DEFAULT 'da_controllare',
    tipo TEXT NOT NULL DEFAULT 'normale',
    collegato TEXT,
    nota TEXT,
    origine TEXT NOT NULL DEFAULT 'manuale',
    impronta TEXT,
    abbonamento TEXT,
    creato TEXT NOT NULL,
    modificato TEXT NOT NULL,
    eliminato TEXT
);
CREATE INDEX IF NOT EXISTS movimenti_conto_data ON movimenti(conto, data);
CREATE UNIQUE INDEX IF NOT EXISTS movimenti_impronta ON movimenti(conto, impronta) WHERE impronta IS NOT NULL;
CREATE TABLE IF NOT EXISTS abbonamenti (
    uuid TEXT PRIMARY KEY,
    nome TEXT NOT NULL,
    importo_cent INTEGER NOT NULL,
    valuta TEXT NOT NULL DEFAULT 'EUR',
    frequenza TEXT NOT NULL DEFAULT 'mensile',
    prossimo_rinnovo TEXT,
    conto TEXT REFERENCES conti(uuid),
    categoria TEXT REFERENCES categorie(uuid),
    fine_prova TEXT,
    disdetta TEXT,
    nota TEXT,
    attivo INTEGER NOT NULL DEFAULT 1,
    creato TEXT NOT NULL,
    modificato TEXT NOT NULL,
    eliminato TEXT
);
CREATE TABLE IF NOT EXISTS regole_categorie (
    uuid TEXT PRIMARY KEY,
    testo TEXT NOT NULL,
    categoria TEXT NOT NULL REFERENCES categorie(uuid),
    origine TEXT NOT NULL DEFAULT 'utente',
    creato TEXT NOT NULL,
    modificato TEXT NOT NULL,
    eliminato TEXT
);
CREATE TABLE IF NOT EXISTS profili_banca (
    uuid TEXT PRIMARY KEY,
    nome TEXT NOT NULL,
    configurazione TEXT NOT NULL,
    creato TEXT NOT NULL,
    modificato TEXT NOT NULL,
    eliminato TEXT
);
"""

# Categorie iniziali del Bilancio (nome, tipo, colore). L'utente può modificarle.
CATEGORIE_PREDEFINITE: tuple[tuple[str, str, str], ...] = (
    ("Alimentari", "uscita", "#4ADE80"),
    ("Ristoranti e bar", "uscita", "#FB923C"),
    ("Svago", "uscita", "#C084FC"),
    ("Casa", "uscita", "#60A5FA"),
    ("Bollette", "uscita", "#38BDF8"),
    ("Trasporti", "uscita", "#FBBF24"),
    ("Carburante", "uscita", "#F59E0B"),
    ("Salute", "uscita", "#F87171"),
    ("Abbonamenti", "uscita", "#A78BFA"),
    ("Shopping", "uscita", "#F472B6"),
    ("Viaggi", "uscita", "#2DD4BF"),
    ("Istruzione", "uscita", "#818CF8"),
    ("Regali", "uscita", "#FDA4AF"),
    ("Altre uscite", "uscita", "#94A3B8"),
    ("Stipendio", "entrata", "#22C55E"),
    ("Altre entrate", "entrata", "#86EFAC"),
    ("Investimenti", "neutro", "#0EA5E9"),
    ("Giroconti", "neutro", "#64748B"),
)


def nuovo_uuid() -> str:
    return str(uuid.uuid4())


def _colonne(conn: sqlite3.Connection, tabella: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({tabella})")}


def _a_v1(conn: sqlite3.Connection) -> None:
    conn.executescript(_SCHEMA)


def _a_v2(conn: sqlite3.Connection) -> None:
    if "valuta" not in _colonne(conn, "posizioni"):
        conn.execute("ALTER TABLE posizioni ADD COLUMN valuta TEXT NOT NULL DEFAULT 'EUR'")
    conn.executescript(_SCHEMA)
    # I prezzi scaricati con la versione 1 provenivano tutti da Yahoo Finance.
    conn.execute("INSERT OR IGNORE INTO strumenti (ticker, fonte) SELECT DISTINCT ticker, 'yahoo' FROM prezzi")


def _a_v3(conn: sqlite3.Connection) -> None:
    ora = adesso()
    colonne = _colonne(conn, "posizioni")
    for nome in ("uuid", "creato", "modificato"):
        if nome not in colonne:
            conn.execute(f"ALTER TABLE posizioni ADD COLUMN {nome} TEXT")
    for (rid,) in conn.execute("SELECT id FROM posizioni WHERE uuid IS NULL").fetchall():
        conn.execute("UPDATE posizioni SET uuid = ?, creato = ?, modificato = ? WHERE id = ?",
                     (nuovo_uuid(), ora, ora, rid))
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS posizioni_uuid ON posizioni(uuid)")
    conn.executescript(_SCHEMA_V3)
    if conn.execute("SELECT COUNT(*) FROM categorie").fetchone()[0] == 0:
        for i, (nome, tipo, colore) in enumerate(CATEGORIE_PREDEFINITE):
            conn.execute(
                "INSERT INTO categorie (uuid, nome, tipo, colore, ordine, predefinita, creato, modificato) "
                "VALUES (?,?,?,?,?,1,?,?)", (nuovo_uuid(), nome, tipo, colore, i, ora, ora))


def _a_v4(conn: sqlite3.Connection) -> None:
    if "fonte" not in _colonne(conn, "prezzi"):
        conn.execute("ALTER TABLE prezzi ADD COLUMN fonte TEXT")
        conn.execute("UPDATE prezzi SET fonte = (SELECT s.fonte FROM strumenti s WHERE s.ticker = prezzi.ticker)")
    if "fonte" not in _colonne(conn, "serie_macro"):
        conn.execute("ALTER TABLE serie_macro ADD COLUMN fonte TEXT")
        conn.execute("UPDATE serie_macro SET fonte = CASE WHEN codice LIKE 'FRED%' THEN 'fred' ELSE 'bce' END")
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS uso_fonti (
            fonte TEXT NOT NULL,
            giorno TEXT NOT NULL,
            richieste INTEGER NOT NULL DEFAULT 0,
            ultimo_errore TEXT,
            ultimo_errore_il TEXT,
            PRIMARY KEY (fonte, giorno)
        );
        CREATE TABLE IF NOT EXISTS verifiche (
            ticker TEXT NOT NULL,
            quando TEXT NOT NULL,
            giorno TEXT,
            fonte_a TEXT,
            prezzo_a REAL,
            fonte_b TEXT,
            prezzo_b REAL,
            scarto_pct REAL,
            esito TEXT NOT NULL,
            PRIMARY KEY (ticker, quando)
        );
    """)


def _a_v5(conn: sqlite3.Connection) -> None:
    colonne = _colonne(conn, "prezzi")
    for nome in ("apertura", "massimo", "minimo", "volume"):
        if nome not in colonne:
            conn.execute(f"ALTER TABLE prezzi ADD COLUMN {nome} REAL")
    if "ohlc" not in _colonne(conn, "strumenti"):
        # 0 = lo storico ha solo le chiusure: al prossimo aggiornamento si riscarica una volta completo
        conn.execute("ALTER TABLE strumenti ADD COLUMN ohlc INTEGER NOT NULL DEFAULT 0")
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS viste_grafici (
            uuid TEXT PRIMARY KEY,
            nome TEXT NOT NULL,
            configurazione TEXT NOT NULL,
            creato TEXT NOT NULL,
            modificato TEXT NOT NULL,
            eliminato TEXT
        );
        CREATE TABLE IF NOT EXISTS periodi_salvati (
            uuid TEXT PRIMARY KEY,
            nome TEXT NOT NULL,
            inizio TEXT,
            fine TEXT,
            creato TEXT NOT NULL,
            modificato TEXT NOT NULL,
            eliminato TEXT
        );
    """)


def _a_v6(conn: sqlite3.Connection) -> None:
    """Operazioni sui titoli (acquisti, vendite, dividendi): da qui si calcolano le posizioni.
    Le posizioni già salvate diventano una operazione «iniziale» (titoli già posseduti, data non nota)."""
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS operazioni (
            uuid TEXT PRIMARY KEY,
            data TEXT NOT NULL,
            ticker TEXT NOT NULL,
            tipo TEXT NOT NULL,
            quantita REAL,
            prezzo REAL,
            importo REAL,
            costi REAL NOT NULL DEFAULT 0,
            valuta TEXT NOT NULL DEFAULT 'EUR',
            conto TEXT,
            nota TEXT,
            demo INTEGER NOT NULL DEFAULT 0,
            creato TEXT NOT NULL,
            modificato TEXT NOT NULL,
            eliminato TEXT
        );
        CREATE INDEX IF NOT EXISTS operazioni_ticker ON operazioni (ticker, data);
    """)
    converti_posizioni_senza_operazioni(conn)


def converti_posizioni_senza_operazioni(conn: sqlite3.Connection) -> int:
    """Per ogni posizione con quantità e prezzo di carico ma senza operazioni crea l'operazione «iniziale»."""
    righe = conn.execute(
        "SELECT ticker, valuta, quantita, prezzo_carico, creato FROM posizioni "
        "WHERE quantita > 0 AND prezzo_carico > 0 AND ticker NOT IN "
        "(SELECT ticker FROM operazioni WHERE eliminato IS NULL)").fetchall()
    ora = adesso()
    for ticker, valuta, quantita, carico, creato in righe:
        giorno = (creato or ora)[:10]
        conn.execute(
            "INSERT INTO operazioni (uuid, data, ticker, tipo, quantita, prezzo, costi, valuta, nota, creato, "
            "modificato) VALUES (?,?,?,?,?,?,0,?,?,?,?)",
            (nuovo_uuid(), giorno, ticker, "iniziale", quantita, carico, valuta or "EUR",
             "Posizione già presente prima del registro delle operazioni", ora, ora))
    return len(righe)


def _a_v7(conn: sqlite3.Connection) -> None:
    """Avvisi personalizzati: soglie su prezzo, prezzo medio, variazione, stop e segnali."""
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS avvisi (
            uuid TEXT PRIMARY KEY,
            ticker TEXT NOT NULL,
            tipo TEXT NOT NULL,
            soglia REAL,
            segnale TEXT,
            ripeti INTEGER NOT NULL DEFAULT 0,
            attivo INTEGER NOT NULL DEFAULT 1,
            armato INTEGER NOT NULL DEFAULT 1,
            nota TEXT,
            scade TEXT,
            scattato_il TEXT,
            scattato_testo TEXT,
            volte INTEGER NOT NULL DEFAULT 0,
            creato TEXT NOT NULL,
            modificato TEXT NOT NULL,
            eliminato TEXT
        );
        CREATE INDEX IF NOT EXISTS avvisi_ticker ON avvisi (ticker);
    """)


def _a_v8(conn: sqlite3.Connection) -> None:
    """Bilancio: budget mensile per categoria, segno DEMO su conti e abbonamenti, etichette sui movimenti."""
    if "demo" not in _colonne(conn, "conti"):
        conn.execute("ALTER TABLE conti ADD COLUMN demo INTEGER NOT NULL DEFAULT 0")
    if "demo" not in _colonne(conn, "abbonamenti"):
        conn.execute("ALTER TABLE abbonamenti ADD COLUMN demo INTEGER NOT NULL DEFAULT 0")
    if "etichette" not in _colonne(conn, "movimenti"):
        conn.execute("ALTER TABLE movimenti ADD COLUMN etichette TEXT")
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS budget (
            categoria TEXT PRIMARY KEY REFERENCES categorie(uuid),
            importo_cent INTEGER NOT NULL,
            modificato TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS movimenti_data ON movimenti(data);
    """)


def _a_v9(conn: sqlite3.Connection) -> None:
    """Mercati: titoli preferiti e quotazioni recenti dei titoli principali (per «I più mossi»)."""
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS preferiti (
            codice TEXT PRIMARY KEY,
            ticker TEXT,
            nome TEXT NOT NULL DEFAULT '',
            tipo TEXT NOT NULL DEFAULT '',
            aggiunto TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS quotazioni_brevi (
            ticker TEXT NOT NULL,
            data TEXT NOT NULL,
            chiusura REAL NOT NULL,
            fonte TEXT,
            PRIMARY KEY (ticker, data)
        );
    """)


def _a_v10(conn: sqlite3.Connection) -> None:
    """Stop come sul broker (fisso, che segue il massimo o prezzo dell'ordine scritto a mano) e giorno del
    rinnovo degli abbonamenti (così un rinnovo al 31 non scivola al 28 per sempre)."""
    if "modo_stop" not in _colonne(conn, "posizioni"):
        conn.execute("ALTER TABLE posizioni ADD COLUMN modo_stop TEXT")
    if "prezzo_stop" not in _colonne(conn, "posizioni"):
        conn.execute("ALTER TABLE posizioni ADD COLUMN prezzo_stop REAL")
    if "valuta_stop" not in _colonne(conn, "posizioni"):   # valuta in cui hai scritto il prezzo dell'ordine
        conn.execute("ALTER TABLE posizioni ADD COLUMN valuta_stop TEXT")
    if "giorno_rinnovo" not in _colonne(conn, "abbonamenti"):
        conn.execute("ALTER TABLE abbonamenti ADD COLUMN giorno_rinnovo INTEGER")
    # anche se un aggiornamento precedente si fosse interrotto dopo aver aggiunto la colonna
    conn.execute("UPDATE abbonamenti SET giorno_rinnovo = CAST(substr(prossimo_rinnovo, 9, 2) AS INTEGER) "
                 "WHERE prossimo_rinnovo IS NOT NULL AND giorno_rinnovo IS NULL")


def _a_v11(conn: sqlite3.Connection) -> None:
    """Valuta dei prezzi detta dalla fonte (per esempio i titoli di Londra in pence) e un colore per ciascun conto."""
    if "valuta_fonte" not in _colonne(conn, "strumenti"):
        conn.execute("ALTER TABLE strumenti ADD COLUMN valuta_fonte TEXT")
    # titoli di Londra scaricati da una fonte: si riscaricano una volta, controllando sterline e pence
    conn.execute("UPDATE strumenti SET ohlc = 0 WHERE ticker LIKE '%.L' AND fonte IS NOT NULL "
                 "AND fonte NOT IN ('csv', 'demo')")
    # conti con lo stesso colore (prima il dialogo proponeva sempre il primo): dal secondo in poi un colore libero
    if "conti" in {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}:
        tavolozza = ("#60A5FA", "#22C55E", "#FBBF24", "#F472B6", "#C084FC", "#FB923C", "#2DD4BF", "#F87171")
        righe = conn.execute("SELECT uuid, colore FROM conti WHERE eliminato IS NULL ORDER BY creato, rowid").fetchall()
        usati: set[str] = set()
        for i, (codice, colore) in enumerate(righe):
            if colore and colore.upper() not in usati:
                usati.add(colore.upper())
                continue
            nuovo = next((x for x in tavolozza if x.upper() not in usati), tavolozza[i % len(tavolozza)])
            usati.add(nuovo.upper())
            conn.execute("UPDATE conti SET colore = ? WHERE uuid = ?", (nuovo, codice))


# Passaggi di aggiornamento: l'elemento i porta l'archivio dalla versione i alla i+1.
_PASSAGGI = (_a_v1, _a_v2, _a_v3, _a_v4, _a_v5, _a_v6, _a_v7, _a_v8, _a_v9, _a_v10, _a_v11)
assert len(_PASSAGGI) == VERSIONE_SCHEMA


class ArchivioPiuRecente(RuntimeError):
    """L'archivio è stato creato da una versione più recente dell'app."""


def versione_archivio(percorso: str | Path) -> int:
    conn = sqlite3.connect(Path(percorso))
    try:
        return int(conn.execute("PRAGMA user_version").fetchone()[0])
    finally:
        conn.close()


def copia_archivio(sorgente: str | Path, destinazione: str | Path) -> Path:
    """Copia coerente dell'archivio (anche mentre è in uso), con l'API di copia di SQLite."""
    destinazione = Path(destinazione)
    destinazione.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(Path(sorgente))
    dst = sqlite3.connect(destinazione)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return destinazione


def uri_sola_lettura(percorso: str | Path) -> str:
    """Indirizzo «file:» per aprire un archivio in sola lettura. I caratteri speciali del percorso
    («%», «#», «?», spazi) vengono codificati; le cartelle di rete (\\\\server\\cartella) diventano
    «file:////server/cartella», la forma che SQLite accetta."""
    p = Path(percorso)
    if not p.is_absolute():
        p = p.absolute()
    testo = quote(p.as_posix(), safe="/:")
    if testo.startswith("//"):
        testo = "//" + testo
    return f"file:{testo}?mode=ro"


def verifica_integrita(percorso: str | Path | None = None) -> str:
    """'ok' se l'archivio è integro, altrimenti la descrizione del problema."""
    p = Path(percorso) if percorso else percorso_db()
    try:
        if not p.is_file():
            return "file non trovato"
        conn = sqlite3.connect(uri_sola_lettura(p), uri=True)
        try:
            righe = conn.execute("PRAGMA quick_check").fetchall()
        finally:
            conn.close()
    except sqlite3.DatabaseError as e:
        return str(e)
    testo = "; ".join(str(r[0]) for r in righe)
    return "ok" if testo == "ok" else testo


def _prepara(conn: sqlite3.Connection, percorso: Path | None = None) -> None:
    """Crea l'archivio o lo porta all'ultima versione, un passaggio alla volta."""
    versione = conn.execute("PRAGMA user_version").fetchone()[0]
    esistenti = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if versione == 0 and "posizioni" in esistenti:
        # archivi delle prime versioni senza numero: 1 se manca la valuta, altrimenti 2 senza numero
        versione = 1
    if versione > VERSIONE_SCHEMA:
        raise ArchivioPiuRecente(
            f"L'archivio è della versione {versione}, più recente di questa app ({VERSIONE_SCHEMA}): "
            "aggiorna Local Finance.")
    if versione == VERSIONE_SCHEMA:
        return
    if esistenti and percorso is not None:
        conn.commit()
        copia = percorso.with_name(f"{percorso.stem}-prima-della-v{VERSIONE_SCHEMA}-{date.today().isoformat()}"
                                   f"{percorso.suffix or '.db'}")
        if not copia.exists():
            copia_archivio(percorso, copia)
    for i in range(versione, VERSIONE_SCHEMA):
        _PASSAGGI[i](conn)
        conn.execute(f"PRAGMA user_version = {i + 1}")
        conn.execute("CREATE TABLE IF NOT EXISTS registro_versioni (versione INTEGER NOT NULL, data TEXT NOT NULL, nota TEXT)")
        conn.execute("INSERT INTO registro_versioni (versione, data, nota) VALUES (?,?,?)",
                     (i + 1, adesso(), "creazione" if not esistenti else "aggiornamento"))
    conn.commit()


_PRONTI: set[str] = set()


@contextmanager
def connessione(percorso: str | Path | None = None):
    p = Path(percorso) if percorso else percorso_db()
    p.parent.mkdir(parents=True, exist_ok=True)
    nuovo = not p.exists()
    conn = sqlite3.connect(p, timeout=30)
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        chiave = str(p.resolve())
        if nuovo or chiave not in _PRONTI:
            _prepara(conn, None if nuovo else p)
            _PRONTI.add(chiave)
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def dimentica_preparazione() -> None:
    """Dopo uno spostamento o un ripristino l'archivio va ricontrollato al prossimo accesso."""
    _PRONTI.clear()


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

MODI_STOP = ("fisso", "massimo", "manuale")
MODO_STOP_PREDEFINITO = "fisso"


def impostazioni_stop(percorso=None) -> dict[str, tuple[str, float | None, str | None]]:
    """Per ogni titolo: (modo dello stop, prezzo dell'ordine se scritto a mano, valuta di quel prezzo)."""
    with connessione(percorso) as c:
        righe = c.execute("SELECT ticker, modo_stop, prezzo_stop, valuta_stop FROM posizioni").fetchall()
    return {t: (m if m in MODI_STOP else MODO_STOP_PREDEFINITO, p, v) for t, m, p, v in righe}


def carica_posizioni(percorso=None, con_codice: bool = False) -> pd.DataFrame:
    """Le posizioni salvate; con_codice=True aggiunge la colonna «uuid» (codice unico)."""
    colonne = COLONNE_POSIZIONI + (["uuid"] if con_codice else [])
    with connessione(percorso) as c:
        df = pd.read_sql_query(
            f"SELECT {', '.join(colonne)} FROM posizioni ORDER BY id", c
        )
    for col in ("quantita", "prezzo_carico", "prezzo_attuale", "stop_pct", "massimo"):
        df[col] = pd.to_numeric(df[col], errors="coerce").astype(float)
    for col in [c for c in ("ticker", "nome", "tipo", "valuta", "uuid") if c in df.columns]:
        df[col] = df[col].fillna("").astype(object)
    return df


def salva_posizioni(df: pd.DataFrame, percorso=None, stop_predefinito: float = STOP_PREDEFINITO) -> int:
    """Sostituisce l'elenco delle posizioni. Le righe senza ticker vengono scartate.

    Il codice unico di ogni posizione resta lo stesso: viene preso dalla colonna «uuid» se c'è,
    altrimenti dalla posizione già salvata con lo stesso simbolo. La data di modifica cambia solo
    per le posizioni davvero modificate.
    """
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
                _testo(r.get("uuid")),
            )
        )
    ora = adesso()
    with connessione(percorso) as c:
        precedenti = c.execute(
            f"SELECT uuid, creato, modificato, {', '.join(COLONNE_POSIZIONI)} FROM posizioni ORDER BY id"
        ).fetchall()
        per_uuid = {p[0]: p for p in precedenti}
        liberi_per_ticker: dict[str, list] = {}
        for p in precedenti:
            liberi_per_ticker.setdefault(p[3], []).append(p)
        usati: set[str] = set()
        finali = []
        for riga in righe:
            valori, codice = riga[:9], riga[9]
            prec = per_uuid.get(codice) if codice and codice not in usati else None
            if prec is None:
                for cand in liberi_per_ticker.get(valori[0], []):
                    if cand[0] not in usati and not any(cand[0] == x[0] for x in righe if x[9]):
                        prec = cand
                        break
            if prec is not None:
                codice, creato = prec[0], prec[1]
                modificato = prec[2] if tuple(prec[3:]) == tuple(valori) else ora
            else:
                codice = codice if codice and codice not in usati else nuovo_uuid()
                creato = modificato = ora
            usati.add(codice)
            finali.append((*valori, codice, creato, modificato))
        c.execute("DELETE FROM posizioni")
        c.executemany(
            "INSERT INTO posizioni (ticker, nome, tipo, valuta, quantita, prezzo_carico, "
            "prezzo_attuale, stop_pct, massimo, uuid, creato, modificato) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            finali,
        )
    return len(finali)


# ---------------------------------------------------------------- strumenti

def sembra_in_pence(ticker: str, ultimo: float, percorso=None) -> bool:
    """Titolo di Londra con prezzi che sembrano in pence (le fonti diverse da Yahoo non lo dicono): il prezzo è
    fra 30 e 300 volte quello delle tue operazioni. In sterline vorrebbe dire un titolo salito di 30–300 volte,
    praticamente impossibile; in pence copre un titolo sceso fino al −70% o salito fino al +200%."""
    try:
        ultimo = float(ultimo)
    except (TypeError, ValueError):
        return False
    if not str(ticker).upper().endswith(".L") or not (ultimo > 0):
        return False
    with connessione(percorso) as c:
        prezzi = [r[0] for r in c.execute("SELECT prezzo FROM operazioni WHERE ticker = ? AND tipo != 'dividendo' "
                                          "AND prezzo > 0", (normalizza_ticker(ticker),))]
    if not prezzi:
        return False
    prezzi.sort()
    mediano = prezzi[len(prezzi) // 2] if len(prezzi) % 2 else (prezzi[len(prezzi) // 2 - 1] + prezzi[len(prezzi) // 2]) / 2
    return 30 <= ultimo / mediano <= 300


UNITA_LONDRA = {"GBX": "pence di sterlina (GBp)", "GBP": "sterline (GBP)", "USD": "dollari (USD)",
                "EUR": "euro (EUR)"}
IMPOSTAZIONE_UNITA_LONDRA = "mercato_unita_londra"   # JSON {ticker: unità} scelta da te per i titoli di Londra


def _unita_salvate(percorso=None) -> dict:
    import json
    try:
        v = json.loads(str(leggi_impostazione(IMPOSTAZIONE_UNITA_LONDRA, "{}", percorso) or "{}"))
    except ValueError:
        return {}
    return v if isinstance(v, dict) else {}


def unita_londra(ticker: str, percorso=None) -> str | None:
    """In che valuta sono scritti i prezzi di un titolo di Londra secondo te (None: decide l'app)."""
    u = _unita_salvate(percorso).get(normalizza_ticker(ticker))
    return u if u in UNITA_LONDRA else None


def imposta_unita_londra(ticker: str, unita: str | None, percorso=None) -> None:
    """Salva la tua scelta e converte una volta i prezzi già salvati (storico e quotazioni di Mercati): con
    «pence» si dividono per 100, tornando da «pence» a un'altra scelta si rimoltiplicano. Gli scaricamenti
    successivi seguono la scelta (dati._scarica)."""
    import json
    t = normalizza_ticker(ticker)
    prima = unita_londra(t, percorso)
    unita = unita if unita in UNITA_LONDRA else None
    divisore = 1.0
    if unita == "GBX" and prima != "GBX":
        divisore = 100.0
    elif prima == "GBX" and unita != "GBX":
        divisore = 0.01
    v = _unita_salvate(percorso)
    if unita:
        v[t] = unita
    else:
        v.pop(t, None)
    with connessione(percorso) as c:
        if divisore != 1.0:
            c.execute("UPDATE prezzi SET chiusura = chiusura / ?, apertura = apertura / ?, massimo = massimo / ?, "
                      "minimo = minimo / ? WHERE ticker = ?", (divisore, divisore, divisore, divisore, t))
            c.execute("UPDATE quotazioni_brevi SET chiusura = chiusura / ? WHERE ticker = ?", (divisore, t))
        c.execute("UPDATE strumenti SET valuta_fonte = ? WHERE ticker = ?",
                  ("GBP" if unita == "GBX" else unita, t))
        c.execute("INSERT OR REPLACE INTO impostazioni (chiave, valore) VALUES (?, ?)",
                  (IMPOSTAZIONE_UNITA_LONDRA, json.dumps(v)))


def correggi_pence(ticker: str, percorso=None) -> None:
    """Divide per 100 i prezzi salvati di un titolo di Londra riconosciuto in pence e segna la valuta GBP:
    così grafici, rendimenti e Analisi li vedono giusti anche senza riscaricarli."""
    t = normalizza_ticker(ticker)
    with connessione(percorso) as c:
        c.execute("UPDATE prezzi SET chiusura = chiusura / 100, apertura = apertura / 100, "
                  "massimo = massimo / 100, minimo = minimo / 100 WHERE ticker = ?", (t,))
        c.execute("UPDATE strumenti SET valuta_fonte = 'GBP' WHERE ticker = ?", (t,))


def registra_strumento(
    ticker: str,
    nome: str | None = None,
    valuta: str | None = None,
    fonte: str | None = None,
    tipo: str | None = None,
    aggiornato: str | None = None,
    percorso=None,
    valuta_fonte: str | None = None,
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
            ("valuta_fonte", None if valuta_fonte is None else normalizza_valuta(valuta_fonte)),
        ):
            if valore is not None:
                c.execute(f"UPDATE strumenti SET {colonna} = ? WHERE ticker = ?", (valore, t))


def strumento(ticker: str, percorso=None) -> dict | None:
    t = normalizza_ticker(ticker)
    with connessione(percorso) as c:
        r = c.execute(
            "SELECT ticker, nome, valuta, fonte, tipo, aggiornato, ohlc, valuta_fonte FROM strumenti WHERE ticker = ?",
            (t,)).fetchone()
    if not r:
        return None
    return dict(zip(("ticker", "nome", "valuta", "fonte", "tipo", "aggiornato", "ohlc", "valuta_fonte"), r))


def carica_strumenti(percorso=None) -> pd.DataFrame:
    """Anagrafica degli strumenti con il riepilogo dei prezzi salvati."""
    with connessione(percorso) as c:
        df = pd.read_sql_query(
            "SELECT s.ticker, s.nome, s.valuta, s.fonte, s.tipo, s.aggiornato, s.valuta_fonte, "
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
        c.execute("DELETE FROM verifiche WHERE ticker = ?", (t,))
        c.execute("DELETE FROM strumenti WHERE ticker = ?", (t,))
        c.execute("DELETE FROM documenti WHERE chiave = ?", (f"fondamentali:{t}",))


# ------------------------------------------------------------------ prezzi

def _opz(v) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def salva_prezzi(ticker: str, serie, percorso=None, sostituisci: bool = False,
                 fonte: str | None = None) -> int:
    """Salva i prezzi. «serie» è una serie di chiusure oppure una tabella con le colonne apertura,
    massimo, minimo, chiusura, volume. «fonte» è l'etichetta della fonte da cui arrivano."""
    t = normalizza_ticker(ticker)
    if isinstance(serie, pd.DataFrame):
        df = serie[serie["chiusura"].notna()]
        righe = [(t, pd.Timestamp(i).strftime("%Y-%m-%d"), float(r["chiusura"]), fonte,
                  _opz(r.get("apertura")), _opz(r.get("massimo")), _opz(r.get("minimo")), _opz(r.get("volume")))
                 for i, r in df.iterrows()]
    else:
        s = serie.dropna()
        righe = [(t, pd.Timestamp(i).strftime("%Y-%m-%d"), float(v), fonte, None, None, None, None)
                 for i, v in s.items()]
    with connessione(percorso) as c:
        c.execute("INSERT OR IGNORE INTO strumenti (ticker) VALUES (?)", (t,))
        if sostituisci:
            c.execute("DELETE FROM prezzi WHERE ticker = ?", (t,))
        c.executemany("INSERT OR REPLACE INTO prezzi (ticker, data, chiusura, fonte, apertura, massimo, minimo, "
                      "volume) VALUES (?,?,?,?,?,?,?,?)", righe)
    return len(righe)


def carica_ohlc(ticker: str, percorso=None) -> pd.DataFrame:
    """Tabella dei prezzi con apertura, massimo, minimo, chiusura e volume (vuoti dove mancano)."""
    t = normalizza_ticker(ticker)
    with connessione(percorso) as c:
        df = pd.read_sql_query("SELECT data, apertura, massimo, minimo, chiusura, volume FROM prezzi "
                               "WHERE ticker = ? ORDER BY data", c, params=(t,))
    df.index = pd.to_datetime(df.pop("data"))
    df.index.name = "data"
    return df.astype(float)


def segna_ohlc(ticker: str, completo: bool = True, percorso=None) -> None:
    with connessione(percorso) as c:
        c.execute("UPDATE strumenti SET ohlc = ? WHERE ticker = ?", (1 if completo else 0, normalizza_ticker(ticker)))


def fonti_prezzi(ticker: str, percorso=None) -> dict[str, int]:
    """Quante chiusure salvate arrivano da ciascuna fonte."""
    t = normalizza_ticker(ticker)
    with connessione(percorso) as c:
        righe = c.execute("SELECT COALESCE(fonte, ''), COUNT(*) FROM prezzi WHERE ticker = ? GROUP BY fonte",
                          (t,)).fetchall()
    return {r[0]: r[1] for r in righe}


def fonte_ultimo_prezzo(ticker: str, percorso=None) -> str | None:
    t = normalizza_ticker(ticker)
    with connessione(percorso) as c:
        r = c.execute("SELECT fonte FROM prezzi WHERE ticker = ? ORDER BY data DESC LIMIT 1", (t,)).fetchone()
    return r[0] if r else None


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

def salva_serie_macro(codice: str, serie: pd.Series, percorso=None, sostituisci: bool = True,
                      fonte: str | None = None) -> int:
    s = serie.dropna()
    righe = [(codice, pd.Timestamp(i).strftime("%Y-%m-%d"), float(v), fonte) for i, v in s.items()]
    with connessione(percorso) as c:
        if sostituisci:
            c.execute("DELETE FROM serie_macro WHERE codice = ?", (codice,))
        c.executemany(
            "INSERT OR REPLACE INTO serie_macro (codice, data, valore, fonte) VALUES (?,?,?,?)", righe
        )
    return len(righe)


# ----------------------------------------------------- uso delle fonti

def oggi_iso() -> str:
    return date.today().isoformat()


def richieste_oggi(fonte: str, percorso=None, giorno: str | None = None) -> int:
    with connessione(percorso) as c:
        r = c.execute("SELECT richieste FROM uso_fonti WHERE fonte = ? AND giorno = ?",
                      (fonte, giorno or oggi_iso())).fetchone()
    return int(r[0]) if r else 0


def conta_richiesta(fonte: str, percorso=None, giorno: str | None = None, quante: int = 1) -> None:
    with connessione(percorso) as c:
        c.execute("INSERT INTO uso_fonti (fonte, giorno, richieste) VALUES (?,?,?) "
                  "ON CONFLICT(fonte, giorno) DO UPDATE SET richieste = richieste + excluded.richieste",
                  (fonte, giorno or oggi_iso(), quante))


def segna_errore_fonte(fonte: str, errore: str | None, percorso=None, giorno: str | None = None) -> None:
    with connessione(percorso) as c:
        c.execute("INSERT OR IGNORE INTO uso_fonti (fonte, giorno, richieste) VALUES (?,?,0)",
                  (fonte, giorno or oggi_iso()))
        c.execute("UPDATE uso_fonti SET ultimo_errore = ?, ultimo_errore_il = ? WHERE fonte = ? AND giorno = ?",
                  (errore, adesso() if errore else None, fonte, giorno or oggi_iso()))


def uso_fonti_oggi(percorso=None, giorno: str | None = None) -> dict[str, dict]:
    with connessione(percorso) as c:
        righe = c.execute("SELECT fonte, richieste, ultimo_errore, ultimo_errore_il FROM uso_fonti WHERE giorno = ?",
                          (giorno or oggi_iso(),)).fetchall()
    return {r[0]: {"richieste": r[1], "errore": r[2], "errore_il": r[3]} for r in righe}


# --------------------------------------------------- verifica incrociata

def salva_verifica(ticker: str, esito: dict, percorso=None) -> None:
    with connessione(percorso) as c:
        c.execute("INSERT OR REPLACE INTO verifiche (ticker, quando, giorno, fonte_a, prezzo_a, fonte_b, prezzo_b, "
                  "scarto_pct, esito) VALUES (?,?,?,?,?,?,?,?,?)",
                  (normalizza_ticker(ticker), esito.get("quando") or adesso(), esito.get("giorno"),
                   esito.get("fonte_a"), esito.get("prezzo_a"), esito.get("fonte_b"), esito.get("prezzo_b"),
                   esito.get("scarto_pct"), esito["esito"]))


def ultima_verifica(ticker: str, percorso=None) -> dict | None:
    with connessione(percorso) as c:
        r = c.execute("SELECT quando, giorno, fonte_a, prezzo_a, fonte_b, prezzo_b, scarto_pct, esito FROM verifiche "
                      "WHERE ticker = ? ORDER BY quando DESC LIMIT 1", (normalizza_ticker(ticker),)).fetchone()
    if not r:
        return None
    return dict(zip(("quando", "giorno", "fonte_a", "prezzo_a", "fonte_b", "prezzo_b", "scarto_pct", "esito"), r))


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
    ammesse = {"posizioni", "prezzi", "strumenti", "serie_macro", "documenti", "impostazioni", "simulazioni",
               "movimenti", "abbonamenti", "regole_categorie", "profili_banca", "conti", "uso_fonti", "verifiche",
               "viste_grafici", "periodi_salvati", "operazioni", "avvisi", "budget"}
    with connessione(percorso) as c:
        for t in tabelle:
            if t in ammesse:
                c.execute(f"DELETE FROM {t}")


# ----------------------------------------------------- grafici e periodi salvati

def salva_vista(nome: str, configurazione: dict, codice: str | None = None, percorso=None) -> str:
    """Crea o aggiorna una vista (grafico personalizzato) e ne restituisce il codice."""
    ora = adesso()
    testo = json.dumps(configurazione, ensure_ascii=False, sort_keys=True)
    with connessione(percorso) as c:
        if codice and c.execute("SELECT 1 FROM viste_grafici WHERE uuid = ?", (codice,)).fetchone():
            c.execute("UPDATE viste_grafici SET nome = ?, configurazione = ?, modificato = ?, eliminato = NULL "
                      "WHERE uuid = ?", (nome.strip(), testo, ora, codice))
            return codice
        codice = codice or nuovo_uuid()
        c.execute("INSERT INTO viste_grafici (uuid, nome, configurazione, creato, modificato) VALUES (?,?,?,?,?)",
                  (codice, nome.strip(), testo, ora, ora))
    return codice


def viste(percorso=None) -> list[dict]:
    with connessione(percorso) as c:
        righe = c.execute("SELECT uuid, nome, configurazione, modificato FROM viste_grafici "
                          "WHERE eliminato IS NULL ORDER BY nome COLLATE NOCASE").fetchall()
    esito = []
    for codice, nome, conf, modificato in righe:
        try:
            dati = json.loads(conf)
        except json.JSONDecodeError:
            continue
        esito.append({"uuid": codice, "nome": nome, "configurazione": dati, "modificato": modificato})
    return esito


def elimina_vista(codice: str, percorso=None) -> None:
    ora = adesso()
    with connessione(percorso) as c:
        c.execute("UPDATE viste_grafici SET eliminato = ?, modificato = ? WHERE uuid = ?", (ora, ora, codice))


def salva_periodo(nome: str, inizio: date | None, fine: date | None, percorso=None) -> str:
    ora = adesso()
    codice = nuovo_uuid()
    with connessione(percorso) as c:
        c.execute("INSERT INTO periodi_salvati (uuid, nome, inizio, fine, creato, modificato) VALUES (?,?,?,?,?,?)",
                  (codice, nome.strip(), inizio.isoformat() if inizio else None,
                   fine.isoformat() if fine else None, ora, ora))
    return codice


def periodi(percorso=None) -> list[dict]:
    with connessione(percorso) as c:
        righe = c.execute("SELECT uuid, nome, inizio, fine FROM periodi_salvati WHERE eliminato IS NULL "
                          "ORDER BY creato").fetchall()
    return [{"uuid": r[0], "nome": r[1], "inizio": date.fromisoformat(r[2]) if r[2] else None,
             "fine": date.fromisoformat(r[3]) if r[3] else None} for r in righe]


def elimina_periodo(codice: str, percorso=None) -> None:
    ora = adesso()
    with connessione(percorso) as c:
        c.execute("UPDATE periodi_salvati SET eliminato = ?, modificato = ? WHERE uuid = ?", (ora, ora, codice))

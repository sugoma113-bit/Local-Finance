"""Importazione dei dati della versione 2 (file «finanza.db» nella cartella «dati» della vecchia app).

I dati vengono uniti a quelli attuali senza cancellare nulla: le posizioni già presenti (stesso
simbolo e tipo) restano come sono, prezzi e strumenti mancanti vengono aggiunti. Le chiavi che la
versione 2 teneva nell'archivio passano nella cassaforte di Windows e non restano nell'archivio.
"""

from __future__ import annotations

import shutil
import sqlite3
from contextlib import closing
import tempfile
from pathlib import Path

from finanza import db

from . import chiavi

# chiave nella versione 2  ->  nome nella cassaforte
_CHIAVI_V2 = {"tiingo_token": "tiingo", "fred_key": "fred", "sec_contatto": "sec_contatto"}


class ErroreVersione2(RuntimeError):
    previsto = True   # errore spiegato all'utente: nel registro basta il messaggio


def importa(file_v2: str | Path, percorso=None) -> dict[str, int]:
    file_v2 = Path(file_v2)
    if not file_v2.is_file():
        raise ErroreVersione2("File non trovato.")
    try:
        with closing(sqlite3.connect(f"file:{file_v2.as_posix()}?mode=ro", uri=True)) as conn:
            tabelle = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    except sqlite3.DatabaseError as e:
        raise ErroreVersione2("Il file scelto non è un archivio valido.") from e
    if "posizioni" not in tabelle:
        raise ErroreVersione2("Il file scelto non è un archivio della versione 2 (manca l'elenco delle posizioni).")
    esito = {"posizioni": 0, "strumenti": 0, "prezzi": 0, "serie_macro": 0, "documenti": 0,
             "impostazioni": 0, "chiavi": 0}
    with tempfile.TemporaryDirectory() as tmp:
        copia = Path(tmp) / "v2.db"
        shutil.copy2(file_v2, copia)
        with db.connessione(copia) as c2:  # porta la copia alla versione attuale dello schema
            vecchie = dict(c2.execute("SELECT chiave, valore FROM impostazioni").fetchall())
        for k_v2, nome in _CHIAVI_V2.items():
            valore = (vecchie.get(k_v2) or "").strip()
            if valore and not chiavi.leggi(nome):
                chiavi.salva(nome, valore)
                esito["chiavi"] += 1
        with db.connessione(percorso) as c:
            c.execute("ATTACH DATABASE ? AS v2", (str(copia),))
            try:
                prima = c.total_changes
                c.execute("""
                    INSERT INTO posizioni (ticker, nome, tipo, valuta, quantita, prezzo_carico, prezzo_attuale,
                                           stop_pct, massimo, uuid, creato, modificato)
                    SELECT p.ticker, p.nome, p.tipo, p.valuta, p.quantita, p.prezzo_carico, p.prezzo_attuale,
                           p.stop_pct, p.massimo, p.uuid, p.creato, p.modificato
                    FROM v2.posizioni p
                    WHERE NOT EXISTS (SELECT 1 FROM main.posizioni m WHERE m.ticker = p.ticker AND m.tipo = p.tipo)
                      AND NOT EXISTS (SELECT 1 FROM main.posizioni m WHERE m.uuid = p.uuid)
                    ORDER BY p.id""")
                esito["posizioni"] = c.total_changes - prima
                db.converti_posizioni_senza_operazioni(c)  # le posizioni importate diventano operazioni «iniziali»
                for tabella, colonne in (("strumenti", "ticker, nome, valuta, fonte, tipo, aggiornato"),
                                         ("prezzi", "ticker, data, chiusura"),
                                         ("serie_macro", "codice, data, valore"),
                                         ("documenti", "chiave, contenuto, aggiornato")):
                    prima = c.total_changes
                    c.execute(f"INSERT OR IGNORE INTO main.{tabella} ({colonne}) SELECT {colonne} FROM v2.{tabella}")
                    esito[tabella] = c.total_changes - prima
                prima = c.total_changes
                segnaposto = ",".join("?" * len(_CHIAVI_V2))
                c.execute(f"INSERT OR IGNORE INTO main.impostazioni (chiave, valore) "
                          f"SELECT chiave, valore FROM v2.impostazioni WHERE chiave NOT IN ({segnaposto})",
                          tuple(_CHIAVI_V2))
                esito["impostazioni"] = c.total_changes - prima
                c.commit()
            finally:
                c.execute("DETACH DATABASE v2")
            # residui di chiavi eventualmente già presenti nell'archivio attuale
            c.execute(f"DELETE FROM impostazioni WHERE chiave IN ({','.join('?' * len(_CHIAVI_V2))})",
                      tuple(_CHIAVI_V2))
    return esito

"""Esportazione dei dati in Excel (un foglio per argomento) o in CSV (un file per argomento, in uno .zip).

Si esporta il contenuto leggibile: niente codici interni né righe eliminate, importi in euro.
Le chiavi delle fonti non sono nell'archivio e quindi non finiscono mai nei file esportati.
"""

from __future__ import annotations

import io
import re
import sqlite3
import zipfile
from datetime import datetime
from pathlib import Path

import pandas as pd

from finanza import db

from .. import NOME_APP, __version__

# Impostazioni che non vanno mai esportate (residui della versione 2).
_RISERVATE = re.compile(r"(?:token|key|chiave|password|segret|secret|contatto)", re.IGNORECASE)


def _leggi(conn: sqlite3.Connection, sql: str, params=()) -> pd.DataFrame:
    return pd.read_sql_query(sql, conn, params=params)


def _euro(serie: pd.Series) -> pd.Series:
    return (pd.to_numeric(serie, errors="coerce") / 100).round(2)


def raccogli(percorso=None) -> dict[str, pd.DataFrame]:
    """Le tabelle da esportare, con intestazioni in italiano, nell'ordine dei fogli."""
    with db.connessione(percorso) as c:
        fogli: dict[str, pd.DataFrame] = {}
        fogli["Posizioni"] = _leggi(c, """
            SELECT ticker AS Simbolo, nome AS Nome, tipo AS Tipo, valuta AS Valuta, quantita AS Quantità,
                   prezzo_carico AS 'Prezzo di carico', prezzo_attuale AS 'Prezzo attuale',
                   stop_pct AS 'Stop %', CASE COALESCE(modo_stop, 'fisso') WHEN 'fisso' THEN 'Fisso'
                   WHEN 'massimo' THEN 'Sale col massimo' ELSE 'Prezzo del mio ordine' END AS 'Tipo di stop',
                   prezzo_stop AS 'Prezzo dell''ordine', valuta_stop AS 'Valuta dell''ordine',
                   massimo AS 'Massimo raggiunto', modificato AS 'Ultima modifica'
            FROM posizioni ORDER BY id""")
        operazioni = _leggi(c, """
            SELECT data AS Data, CASE tipo WHEN 'acquisto' THEN 'Acquisto' WHEN 'vendita' THEN 'Vendita'
                   WHEN 'dividendo' THEN 'Dividendo' ELSE 'Già posseduto' END AS Tipo, ticker AS Simbolo,
                   quantita AS Quantità, prezzo AS Prezzo, importo AS Importo,
                   costi AS 'Commissioni e tasse', valuta AS Valuta, conto AS Conto, nota AS Nota,
                   CASE demo WHEN 1 THEN 'sì' ELSE '' END AS Dimostrativa
            FROM operazioni WHERE eliminato IS NULL ORDER BY data, creato""")
        fogli["Operazioni"] = operazioni
        fogli["Strumenti"] = _leggi(c, """
            SELECT s.ticker AS Simbolo, s.nome AS Nome, s.valuta AS Valuta, s.tipo AS Tipo, s.fonte AS Fonte,
                   s.aggiornato AS Aggiornato, MIN(p.data) AS 'Primo giorno', MAX(p.data) AS 'Ultimo giorno',
                   COUNT(p.data) AS Giorni
            FROM strumenti s LEFT JOIN prezzi p ON p.ticker = s.ticker GROUP BY s.ticker ORDER BY s.ticker""")
        fogli["Prezzi"] = _leggi(c, "SELECT ticker AS Simbolo, data AS Data, apertura AS Apertura, "
                                     "massimo AS Massimo, minimo AS Minimo, chiusura AS Chiusura, volume AS Volume, "
                                     "fonte AS Fonte FROM prezzi ORDER BY ticker, data")
        fogli["Serie macro"] = _leggi(c, "SELECT codice AS Codice, data AS Data, valore AS Valore "
                                          "FROM serie_macro ORDER BY codice, data")
        fogli["Simulazioni"] = _leggi(c, """
            SELECT nome AS Nome, tipo AS Tipo, parametri AS Parametri, risultato AS Risultato, creato AS Creata
            FROM simulazioni WHERE eliminato IS NULL ORDER BY creato""")
        conti = _leggi(c, """
            SELECT nome AS Nome, istituto AS Istituto, tipo AS Tipo, valuta AS Valuta,
                   saldo_iniziale_cent AS 'Saldo iniziale', data_saldo_iniziale AS 'Data saldo iniziale'
            FROM conti WHERE eliminato IS NULL ORDER BY ordine, nome""")
        conti["Saldo iniziale"] = _euro(conti["Saldo iniziale"])
        fogli["Conti"] = conti
        fogli["Categorie"] = _leggi(c, """
            SELECT nome AS Nome, tipo AS Tipo FROM categorie WHERE eliminato IS NULL ORDER BY ordine, nome""")
        mov = _leggi(c, """
            SELECT m.data AS Data, co.nome AS Conto, m.importo_cent AS Importo, m.valuta AS Valuta,
                   m.descrizione AS Descrizione, m.controparte AS Controparte, ca.nome AS Categoria,
                   m.tipo AS Tipo, m.nota AS Nota, m.origine AS Origine
            FROM movimenti m LEFT JOIN conti co ON co.uuid = m.conto LEFT JOIN categorie ca ON ca.uuid = m.categoria
            WHERE m.eliminato IS NULL ORDER BY m.data, co.nome""")
        mov["Importo"] = _euro(mov["Importo"])
        fogli["Movimenti"] = mov
        abb = _leggi(c, """
            SELECT a.nome AS Nome, a.importo_cent AS Importo, a.valuta AS Valuta, a.frequenza AS Frequenza,
                   a.prossimo_rinnovo AS 'Prossimo rinnovo', co.nome AS Conto, ca.nome AS Categoria,
                   a.fine_prova AS 'Fine prova', a.disdetta AS Disdetta, a.nota AS Nota,
                   CASE a.attivo WHEN 1 THEN 'sì' ELSE 'no' END AS Attivo
            FROM abbonamenti a LEFT JOIN conti co ON co.uuid = a.conto LEFT JOIN categorie ca ON ca.uuid = a.categoria
            WHERE a.eliminato IS NULL ORDER BY a.nome""")
        abb["Importo"] = _euro(abb["Importo"])
        fogli["Abbonamenti"] = abb
        fogli["Grafici salvati"] = _leggi(c, "SELECT nome AS Nome, configurazione AS Configurazione, "
                                             "modificato AS Modificato FROM viste_grafici WHERE eliminato IS NULL "
                                             "ORDER BY nome")
        fogli["Periodi salvati"] = _leggi(c, "SELECT nome AS Nome, inizio AS Dal, fine AS Al FROM periodi_salvati "
                                             "WHERE eliminato IS NULL ORDER BY creato")
        imp = _leggi(c, "SELECT chiave AS Impostazione, valore AS Valore FROM impostazioni ORDER BY chiave")
        fogli["Impostazioni"] = imp[~imp["Impostazione"].str.contains(_RISERVATE)].reset_index(drop=True)
    return fogli


def _leggimi(fogli: dict[str, pd.DataFrame]) -> pd.DataFrame:
    righe = [("Programma", f"{NOME_APP} {__version__}"),
             ("Esportato il", datetime.now().strftime("%d/%m/%Y %H:%M")),
             ("Nota", "Importi in euro (o nella valuta indicata). Le chiavi delle fonti non sono incluse."),
             ("", "")]
    righe += [(nome, f"{len(df)} righe") for nome, df in fogli.items()]
    return pd.DataFrame(righe, columns=["Voce", "Valore"])


def esporta_excel(destinazione: str | Path, percorso=None) -> dict[str, int]:
    from openpyxl.utils import get_column_letter

    fogli = raccogli(percorso)
    destinazione = Path(destinazione)
    temporaneo = destinazione.with_name(destinazione.name + ".parziale")
    with pd.ExcelWriter(temporaneo, engine="openpyxl") as w:
        for nome, df in {"Leggimi": _leggimi(fogli), **fogli}.items():
            df.to_excel(w, sheet_name=nome, index=False)
            ws = w.sheets[nome]
            ws.freeze_panes = "A2"
            for i, col in enumerate(df.columns, 1):
                campione = [str(col)] + [str(v) for v in df[col].head(200).tolist()]
                ws.column_dimensions[get_column_letter(i)].width = min(60, max(10, max(map(len, campione)) + 2))
    temporaneo.replace(destinazione)
    return {nome: len(df) for nome, df in fogli.items()}


def esporta_csv(destinazione: str | Path, percorso=None) -> dict[str, int]:
    """Uno .zip con un file CSV per argomento, pronto per Excel italiano (separatore «;», virgola decimale)."""
    fogli = raccogli(percorso)
    destinazione = Path(destinazione)
    temporaneo = destinazione.with_name(destinazione.name + ".parziale")
    with zipfile.ZipFile(temporaneo, "w", zipfile.ZIP_DEFLATED) as z:
        for nome, df in {"Leggimi": _leggimi(fogli), **fogli}.items():
            buf = io.StringIO()
            df.to_csv(buf, sep=";", decimal=",", index=False)
            z.writestr(f"{nome.lower().replace(' ', '-')}.csv", "﻿" + buf.getvalue())
    temporaneo.replace(destinazione)
    return {nome: len(df) for nome, df in fogli.items()}

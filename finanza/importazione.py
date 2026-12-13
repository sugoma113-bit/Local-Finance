"""Importazione facoltativa delle posizioni da un file CSV.

Il file deve avere una riga di intestazione. Colonne riconosciute (anche in
forme simili): ticker/simbolo, nome, tipo, valuta, quantita, prezzo_carico,
prezzo_attuale, stop_pct, massimo. Separatore , oppure ; e decimali con
virgola o punto.
"""

from __future__ import annotations

import pandas as pd

from .db import COLONNE_POSIZIONI, normalizza_valuta
from .formati import analizza_numero, stile_italiano

_ALIAS = {
    "ticker": "ticker", "simbolo": "ticker", "symbol": "ticker", "isin": "ticker",
    "nome": "nome", "name": "nome", "descrizione": "nome", "titolo": "nome",
    "tipo": "tipo", "type": "tipo",
    "valuta": "valuta", "currency": "valuta", "divisa": "valuta",
    "quantita": "quantita", "quantità": "quantita", "qty": "quantita", "quantity": "quantita",
    "prezzo_carico": "prezzo_carico", "carico": "prezzo_carico", "prezzo di carico": "prezzo_carico",
    "prezzo medio": "prezzo_carico", "average price": "prezzo_carico",
    "prezzo_attuale": "prezzo_attuale", "prezzo": "prezzo_attuale", "prezzo attuale": "prezzo_attuale",
    "price": "prezzo_attuale",
    "stop_pct": "stop_pct", "stop": "stop_pct", "stop-loss": "stop_pct", "stop loss": "stop_pct",
    "massimo": "massimo", "massimo raggiunto": "massimo", "max": "massimo",
}
_NUMERICHE = ["quantita", "prezzo_carico", "prezzo_attuale", "stop_pct", "massimo"]


class ErroreImportazione(Exception):
    previsto = True   # errore spiegato all'utente: nel registro basta il messaggio


def leggi_csv_posizioni(file_o_percorso) -> pd.DataFrame:
    try:
        df = pd.read_csv(file_o_percorso, sep=None, engine="python", dtype=str)
    except Exception as e:
        raise ErroreImportazione(f"Non riesco a leggere il file: {e}") from e
    if len(df) == 0:
        raise ErroreImportazione("Il file è vuoto.")

    rinomina = {}
    gia_usate = set()
    for c in df.columns:
        chiave = str(c).strip().lower()
        destinazione = _ALIAS.get(chiave)
        if destinazione and destinazione not in gia_usate:
            rinomina[c] = destinazione
            gia_usate.add(destinazione)
    df = df.rename(columns=rinomina)
    if "ticker" not in df.columns:
        raise ErroreImportazione("Manca la colonna del simbolo (ticker/simbolo).")

    for c in COLONNE_POSIZIONI:
        if c not in df.columns:
            df[c] = None
    df = df[COLONNE_POSIZIONI].copy()
    for c in _NUMERICHE:
        italiano = stile_italiano(df[c].tolist())
        df[c] = df[c].map(lambda x, it=italiano: analizza_numero(x, it)).astype(float)
    df["tipo"] = df["tipo"].where(df["tipo"].isin(["Azione", "PAC"]), "Azione")
    df["valuta"] = df["valuta"].map(normalizza_valuta)
    df["ticker"] = df["ticker"].fillna("").astype(str).str.strip().str.upper()
    df["nome"] = df["nome"].fillna("").astype(str).str.strip()
    df = df[df["ticker"] != ""]
    if len(df) == 0:
        raise ErroreImportazione("Nel file non c'è nessuna riga con un simbolo.")
    return df.reset_index(drop=True)


MODELLO_CSV = (
    "ticker;nome;tipo;valuta;quantita;prezzo_carico;prezzo_attuale;stop_pct;massimo\n"
    "ESEMPIO1;Azione di esempio;Azione;EUR;10;100,00;105,50;15;\n"
    "ESEMPIO2;ETF in piano di accumulo;PAC;EUR;25;50,00;48,20;;\n"
)

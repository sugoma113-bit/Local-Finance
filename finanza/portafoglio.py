"""Valutazione delle posizioni e controllo degli stop-loss.

Regole:
- Azione: stop-loss. Il livello di stop è il prezzo di carico (oppure, se indicato,
  il massimo raggiunto dopo l'acquisto) ridotto della percentuale di stop.
- PAC: nessuno stop automatico. Il piano di accumulo si basa su acquisti regolari
  a prescindere dal prezzo, quindi qui c'è solo un avviso di monitoraggio.

Lo stop-loss è un promemoria: il programma NON esegue ordini. Inoltre, nella
realtà, con gap di prezzo l'uscita può avvenire a un livello peggiore dello stop.

Gli importi di ogni posizione sono nella valuta della posizione; i totali sono
in euro quando sono disponibili i cambi della BCE (pagina «Contesto macro»).
"""

from __future__ import annotations

import math

import pandas as pd

SOGLIA_VICINO = 0.05  # "vicino allo stop" se il prezzo è a meno del 5% sopra il livello
COLONNE_VALUTATE = [
    "ticker", "nome", "tipo", "valuta", "quantita", "prezzo_carico", "prezzo_attuale",
    "livello_stop", "variazione", "scarto_dallo_stop", "controvalore", "utile_perdita",
    "controvalore_eur", "utile_perdita_eur", "stato", "codice",
]


def _valido(x) -> bool:
    try:
        return x is not None and not math.isnan(float(x)) and float(x) > 0
    except (TypeError, ValueError):
        return False


def valuta_posizione(riga, cambi: dict | None = None) -> dict:
    """Valuta una posizione. `cambi` = unità di valuta per un euro (es. {"USD": 1.08})."""
    tipo = riga.get("tipo") or "Azione"
    carico = riga.get("prezzo_carico")
    attuale = riga.get("prezzo_attuale")
    quantita = riga.get("quantita")
    stop_pct = riga.get("stop_pct")
    massimo = riga.get("massimo")
    valuta = str(riga.get("valuta") or "EUR").upper()
    if not _valido(stop_pct) or float(stop_pct) >= 100:
        stop_pct = 15.0

    # modo dello stop, come l'ordine sul broker: «fisso» dal prezzo medio (predefinito), «massimo» (sale col
    # prezzo più alto raggiunto dopo il primo acquisto) o «manuale» (il prezzo dell'ordine scritto da te)
    modo = riga.get("modo_stop") or "fisso"
    base = None
    if modo == "manuale" and _valido(riga.get("prezzo_stop")):
        livello = float(riga.get("prezzo_stop"))
    else:
        if _valido(carico):
            base = float(carico)
            if modo == "massimo" and _valido(massimo):
                base = max(base, float(massimo))
        livello = base * (1 - float(stop_pct) / 100) if base else None

    esito = {
        "ticker": riga.get("ticker"),
        "nome": riga.get("nome") or "",
        "tipo": tipo,
        "valuta": valuta,
        "quantita": quantita,
        "prezzo_carico": carico,
        "prezzo_attuale": attuale,
        "livello_stop": livello,
        "variazione": None,
        "scarto_dallo_stop": None,
        "controvalore": None,
        "utile_perdita": None,
        "controvalore_eur": None,
        "utile_perdita_eur": None,
        "stato": "Dati mancanti",
        "codice": "mancante",
    }
    esito["modo_stop"] = modo
    if not _valido(attuale) or livello is None or not _valido(carico):
        return esito

    attuale = float(attuale)
    esito["variazione"] = attuale / float(carico) - 1
    esito["scarto_dallo_stop"] = attuale / livello - 1
    if _valido(quantita):
        esito["controvalore"] = float(quantita) * attuale
        esito["utile_perdita"] = float(quantita) * (attuale - float(carico))
        tasso = 1.0 if valuta == "EUR" else (cambi or {}).get(valuta)
        if _valido(tasso):
            esito["controvalore_eur"] = esito["controvalore"] / float(tasso)
            esito["utile_perdita_eur"] = esito["utile_perdita"] / float(tasso)

    sotto = attuale <= livello
    vicino = (not sotto) and esito["scarto_dallo_stop"] <= SOGLIA_VICINO
    if tipo == "PAC":
        if sotto:
            esito["stato"], esito["codice"] = "Avviso: sotto soglia (solo monitoraggio)", "avviso"
        else:
            esito["stato"], esito["codice"] = "In monitoraggio", "ok"
    else:
        if sotto:
            esito["stato"], esito["codice"] = "Stop raggiunto", "stop"
        elif vicino:
            esito["stato"], esito["codice"] = "Vicino allo stop", "vicino"
        else:
            esito["stato"], esito["codice"] = "OK", "ok"
    return esito


def valuta_portafoglio(df: pd.DataFrame, cambi: dict | None = None) -> pd.DataFrame:
    if df is None or len(df) == 0:
        return pd.DataFrame(columns=COLONNE_VALUTATE)
    return pd.DataFrame([valuta_posizione(r, cambi) for r in df.to_dict("records")], columns=COLONNE_VALUTATE)


def _somma(colonna: pd.Series) -> float:
    return float(pd.to_numeric(colonna, errors="coerce").fillna(0).sum())


def riepilogo(valutato: pd.DataFrame) -> dict:
    """Conteggi e totali in euro. `valute_senza_cambio` elenca le valute escluse dai totali."""
    if len(valutato) == 0:
        return {"posizioni": 0, "stop": 0, "vicino": 0, "avvisi": 0, "mancanti": 0,
                "controvalore": 0.0, "utile_perdita": 0.0, "valute_senza_cambio": []}
    con_valore = valutato[pd.to_numeric(valutato["controvalore"], errors="coerce").notna()]
    senza_cambio = con_valore[pd.to_numeric(con_valore["controvalore_eur"], errors="coerce").isna()]
    return {
        "posizioni": int(len(valutato)),
        "stop": int((valutato["codice"] == "stop").sum()),
        "vicino": int((valutato["codice"] == "vicino").sum()),
        "avvisi": int((valutato["codice"] == "avviso").sum()),
        "mancanti": int((valutato["codice"] == "mancante").sum()),
        "controvalore": _somma(valutato["controvalore_eur"]),
        "utile_perdita": _somma(valutato["utile_perdita_eur"]),
        "valute_senza_cambio": sorted(set(senza_cambio["valuta"].tolist())),
    }

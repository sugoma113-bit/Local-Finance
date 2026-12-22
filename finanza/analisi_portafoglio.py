"""Analisi del portafoglio nel suo insieme: pesi, concentrazione, correlazioni, rischio.

I pesi si calcolano sul controvalore in euro. Il rischio si calcola solo sugli
strumenti di cui è salvato lo storico dei prezzi (pagina «Dati di mercato»),
convertito in euro quando sono disponibili i cambi della BCE.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from . import dati, db, macro
from .formati import art, numero
from .indicatori import allinea, massimo_drawdown, pulisci, rendimento_annuo, volatilita_annua
from .portafoglio import riepilogo, valuta_portafoglio

SETTIMANE_ANNO = 52


def _p(frazione: float) -> str:
    return f"{frazione * 100:.0f}%"

MIN_SETTIMANE = 26


def cambi_correnti(valute, percorso=None) -> dict:
    """Ultimo cambio BCE per ogni valuta (unità di valuta per un euro)."""
    esito = {}
    for v in {str(x or "EUR").upper() for x in valute}:
        tasso = macro.cambio(v, percorso)
        if tasso:
            esito[v] = tasso
    return esito


def _valuta_titolo(simbolo: str, percorso=None) -> str:
    from . import operazioni
    return operazioni.valuta_titolo(simbolo, percorso)


def allinea_stop(valutato: pd.DataFrame, percorso=None) -> pd.DataFrame:
    """Livello e stato dello stop presi dal Portafoglio (operazioni.valuta), l'unico posto che conosce il modo
    dello stop (fisso, col massimo, prezzo dell'ordine) e i massimi: così Analisi, Assistente e Portafoglio
    dicono la stessa cosa sullo stesso titolo."""
    from . import operazioni
    try:
        pos = operazioni.valuta(percorso).posizioni.set_index("ticker")
    except Exception:  # noqa: BLE001 - senza operazioni resta il calcolo semplice
        return valutato
    v = valutato.copy()
    if len(v) == 0:
        return v
    conteggio = v["ticker"].value_counts()
    for i, t in v["ticker"].items():
        if t in pos.index:
            r = pos.loc[t]
            if conteggio.get(t, 0) == 1:
                # anche valuta, prezzi e valori: quelli del Portafoglio (titolo in dollari pagato in euro → dollari)
                for col, sorgente in (("valuta", "valuta"), ("quantita", "quantita"), ("prezzo_carico", "prezzo_medio"),
                                      ("prezzo_attuale", "prezzo"), ("controvalore", "valore"),
                                      ("controvalore_eur", "valore_eur"), ("utile_perdita_eur", "guadagno_eur")):
                    if col in v.columns:
                        v[col] = v[col].astype(object)
                        v.at[i, col] = r[sorgente]
                if "variazione" in v.columns and r["prezzo_medio"] and r["prezzo_medio"] == r["prezzo_medio"]:
                    v["variazione"] = v["variazione"].astype(object)
                    v.at[i, "variazione"] = r["prezzo"] / r["prezzo_medio"] - 1
                if "utile_perdita" in v.columns and r["prezzo_medio"] == r["prezzo_medio"]:
                    v["utile_perdita"] = v["utile_perdita"].astype(object)
                    v.at[i, "utile_perdita"] = (r["prezzo"] - r["prezzo_medio"]) * r["quantita"]
            v.at[i, "livello_stop"] = r["livello_stop"]
            v.at[i, "scarto_dallo_stop"] = r["scarto_stop"]
            v.at[i, "stato"] = r["stato_stop"]
            v.at[i, "codice"] = r["codice_stop"]
    return v


def valuta_tutto(percorso=None) -> tuple[pd.DataFrame, dict]:
    """Posizioni salvate, valutate e convertite in euro dove possibile."""
    posizioni = db.carica_posizioni(percorso)
    cambi = cambi_correnti(posizioni["valuta"].tolist(), percorso)
    valutato = allinea_stop(valuta_portafoglio(posizioni, cambi), percorso)
    return valutato, riepilogo(valutato)


def _pesi(valutato: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """Controvalore in euro per simbolo. Senza cambio il titolo resta fuori (mai 1:1) e lo si segnala."""
    righe = valutato[pd.to_numeric(valutato["controvalore"], errors="coerce") > 0].copy()
    if len(righe) == 0:
        return pd.DataFrame(columns=["ticker", "valore", "peso"]), []
    senza_cambio = sorted(set(righe.loc[righe["controvalore_eur"].isna(), "valuta"]))
    righe["valore"] = pd.to_numeric(righe["controvalore_eur"], errors="coerce")
    righe = righe[righe["valore"].notna()]
    if len(righe) == 0:
        return pd.DataFrame(columns=["ticker", "valore", "peso"]), senza_cambio
    per_simbolo = righe.groupby("ticker", sort=False).agg(
        valore=("valore", "sum"), nome=("nome", "first"), valuta=("valuta", "first")).reset_index()
    per_simbolo["peso"] = per_simbolo["valore"] / per_simbolo["valore"].sum()
    return per_simbolo.sort_values("peso", ascending=False).reset_index(drop=True), senza_cambio


def _storici(simboli: list[str], valute: dict[str, str], percorso=None) -> tuple[dict[str, pd.Series], list[str]]:
    """Storico in euro degli strumenti che ne hanno uno; elenco di quelli non convertiti."""
    serie, non_convertiti = {}, []
    for simbolo in simboli:
        s = db.carica_prezzi(simbolo, percorso)
        if len(s) < 60:
            continue
        valuta = valute.get(simbolo) or _valuta_titolo(simbolo, percorso)
        convertita, ok = macro.in_euro(s, valuta, percorso)
        if not ok:
            non_convertiti.append(simbolo)
        serie[simbolo] = pulisci(convertita)
    return serie, non_convertiti


def analizza(percorso=None) -> dict:
    """Analisi completa del portafoglio salvato."""
    valutato, sintesi = valuta_tutto(percorso)
    pesi, senza_cambio = _pesi(valutato)
    esito: dict = {
        "sintesi": sintesi,
        "posizioni": int(len(valutato)),
        "pesi": pesi,
        "valute_senza_cambio": senza_cambio,
        "osservazioni": [],
        "rischio": None,
    }
    if len(pesi) == 0:
        esito["osservazioni"].append(
            "Nessuna posizione con quantità e prezzo: inseriscile nella pagina «Portafoglio e stop-loss»."
        )
        return esito

    totale = float(pesi["valore"].sum())
    hhi = float((pesi["peso"] ** 2).sum())
    esito["totale"] = totale
    esito["concentrazione"] = {
        "indice": hhi,
        "posizioni_equivalenti": 1 / hhi,
        "peso_massimo": float(pesi["peso"].iloc[0]),
        "simbolo_massimo": pesi["ticker"].iloc[0],
    }
    righe = valutato[pd.to_numeric(valutato["controvalore"], errors="coerce") > 0].copy()
    righe["valore"] = pd.to_numeric(righe["controvalore_eur"], errors="coerce")
    righe = righe[righe["valore"].notna()]   # senza cambio: fuori, mai 1:1 (come in _pesi)
    esito["per_tipo"] = (righe.groupby("tipo")["valore"].sum() / totale).to_dict()
    esito["per_valuta"] = (righe.groupby("valuta")["valore"].sum() / totale).to_dict()

    oss = esito["osservazioni"]
    c = esito["concentrazione"]
    if c["peso_massimo"] > 0.25 and len(pesi) > 1:
        oss.append(
            f"{c['simbolo_massimo']} pesa {art('il', _p(c['peso_massimo']))} del portafoglio: l'andamento complessivo dipende molto da questa posizione."
        )
    if len(pesi) >= 3 and c["posizioni_equivalenti"] < len(pesi) * 0.6:
        oss.append(
            f"Le {len(pesi)} posizioni equivalgono, per concentrazione, a circa {numero(c['posizioni_equivalenti'], 1)} posizioni di pari peso."
        )
    estere = {v: q for v, q in esito["per_valuta"].items() if v != "EUR"}
    if estere and sum(estere.values()) > 0.3:
        oss.append(
            f"{art('Il', _p(sum(estere.values())))} del portafoglio è in valuta estera ({', '.join(sorted(estere))}): "
            "il valore in euro dipende anche dal cambio."
        )
    if senza_cambio:
        oss.append(
            f"Manca il cambio per: {', '.join(senza_cambio)}. Quei titoli sono esclusi da questa analisi; "
            "premi «Aggiorna dati» per scaricare i cambi BCE."
        )

    # ------------------------------------------------------------- rischio
    valute = dict(zip(pesi["ticker"], pesi["valuta"]))
    storici, non_convertiti = _storici(pesi["ticker"].tolist(), valute, percorso)
    senza_storico = [t for t in pesi["ticker"] if t not in storici]
    esito["senza_storico"] = senza_storico
    if senza_storico:
        oss.append(
            f"Senza storico dei prezzi: {', '.join(senza_storico)}. Sono esclusi dall'analisi del rischio; "
            "scaricali o importali dalla pagina «Dati di mercato»."
        )
    if not storici:
        return esito

    prezzi = allinea(storici)
    settimanali = prezzi.resample("W-FRI").last().dropna(how="any").pct_change().dropna(how="any")
    if len(settimanali) < MIN_SETTIMANE:
        oss.append("Il periodo comune tra gli storici è troppo breve (meno di sei mesi) per stimare il rischio.")
        return esito

    coperti = pesi[pesi["ticker"].isin(storici)].copy()
    copertura = float(coperti["peso"].sum())
    w = (coperti["peso"] / coperti["peso"].sum()).to_numpy()
    simboli = coperti["ticker"].tolist()
    r = settimanali[simboli]
    cov = r.cov().to_numpy() * SETTIMANE_ANNO
    vol_singole = np.sqrt(np.diag(cov))
    varianza = float(w @ cov @ w)
    vol = math.sqrt(max(varianza, 0.0))
    contributi = (w * (cov @ w) / varianza) if varianza > 0 else np.zeros(len(w))
    corr = r.corr()

    giornalieri = prezzi[simboli].pct_change().dropna(how="any")
    indice = (1 + giornalieri.to_numpy() @ w).cumprod()
    serie_ptf = pd.Series(np.concatenate([[1.0], indice]) * 100,
                          index=prezzi.index[-len(indice) - 1:], name=dati.PORTAFOGLIO)

    coppie = []
    for i in range(len(simboli)):
        for j in range(i + 1, len(simboli)):
            coppie.append((simboli[i], simboli[j], float(corr.iloc[i, j])))
    coppie.sort(key=lambda x: -x[2])
    molto_correlate = [c_ for c_ in coppie if c_[2] >= 0.85]

    esito["rischio"] = {
        "copertura": copertura,
        "simboli": simboli,
        "pesi": w.tolist(),
        "volatilita": vol,
        "volatilita_singole": dict(zip(simboli, vol_singole.tolist())),
        "contributi": dict(zip(simboli, contributi.tolist())),
        "rapporto_diversificazione": float((w @ vol_singole) / vol) if vol > 0 else None,
        "correlazioni": corr,
        "correlazione_media": float(np.mean([c_[2] for c_ in coppie])) if coppie else None,
        "coppie_molto_correlate": molto_correlate,
        "serie": serie_ptf,
        "rendimento_annuo": rendimento_annuo(serie_ptf),
        "volatilita_storica": volatilita_annua(serie_ptf),
        "massimo_drawdown": massimo_drawdown(serie_ptf),
        "periodo": (prezzi.index[0].date(), prezzi.index[-1].date()),
        "non_convertiti": non_convertiti,
    }
    if molto_correlate:
        a, b, valore = molto_correlate[0]
        oss.append(
            f"{a} e {b} si muovono quasi insieme (correlazione {valore:.2f}".replace(".", ",")
            + "): tenerli entrambi diversifica poco."
        )
    principale = max(esito["rischio"]["contributi"].items(), key=lambda x: x[1])
    indice_p = simboli.index(principale[0])
    if len(simboli) > 1 and principale[1] > 0.5 and principale[1] > w[indice_p] + 0.1:
        oss.append(
            f"{principale[0]} genera {art('il', _p(principale[1]))} del rischio complessivo pur pesando "
            f"{art('il', _p(w[indice_p]))}."
        )
    if non_convertiti:
        oss.append(
            f"Rendimenti in valuta locale (cambio storico non disponibile) per: {', '.join(non_convertiti)}."
        )
    if copertura < 0.999:
        oss.append(f"L'analisi del rischio copre {art('il', _p(copertura))} del valore del portafoglio.")
    return esito


def serie_portafoglio(percorso=None) -> pd.Series:
    """Andamento storico del portafoglio attuale (pesi di oggi, ribilanciati ogni giorno), base 100."""
    analisi = analizza(percorso)
    rischio = analisi.get("rischio")
    if not rischio:
        raise dati.ErroreDati(
            "Per analizzare il portafoglio servono posizioni con quantità e prezzo e lo storico dei "
            "prezzi di almeno uno strumento (pagina «Dati di mercato»)."
        )
    return rischio["serie"]

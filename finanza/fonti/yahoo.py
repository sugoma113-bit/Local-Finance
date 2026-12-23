"""Yahoo Finance: fonte NON ufficiale, spenta di base (si accende in Impostazioni).

Si usa il servizio pubblico dei grafici, senza librerie esterne. Può smettere di funzionare in
qualsiasi momento: per questo è sempre l'ultima riserva.
"""

from __future__ import annotations

from datetime import date, datetime, time, timezone
from urllib.parse import quote

import pandas as pd

from .http import ErroreFonte, scarica_json
from .ohlc import chiusure, tabella

BASE = "https://query1.finance.yahoo.com"
NOME = "Yahoo Finance"
# borse che quotano in centesimi: prezzi divisi per 100 e valuta «intera»
CENTESIMI = {"GBP": "GBP", "GBX": "GBP", "ZAC": "ZAR", "ILA": "ILS"}
_INTESTAZIONI = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}


def analizza(dati) -> pd.Series:
    return chiusure(analizza_ohlc(dati))


def analizza_ohlc(dati) -> pd.DataFrame:
    try:
        risultato = dati["chart"]["result"]
        if not risultato:
            errore = (dati["chart"].get("error") or {}).get("description") or "nessun dato"
            raise ErroreFonte(f"{NOME}: {errore}.", 404)
        r = risultato[0]
        tempi = r.get("timestamp") or []
        ind = r.get("indicators") or {}
        q = (ind.get("quote") or [{}])[0] or {}
        corrette = (ind.get("adjclose") or [{}])[0].get("adjclose") if ind.get("adjclose") else None
        valuta = str((r.get("meta") or {}).get("currency") or "").strip()
    except (KeyError, TypeError, IndexError) as e:
        raise ErroreFonte(f"{NOME} ha restituito un formato inatteso.") from e
    n = len(tempi)

    def col(nome):
        v = q.get(nome) or []
        return list(v) + [None] * (n - len(v))

    aperture, massimi, minimi, chiusure_, volumi = col("open"), col("high"), col("low"), col("close"), col("volume")
    corrette = list(corrette or []) + [None] * (n - len(corrette or []))
    righe = []
    for i, t in enumerate(tempi):
        giorno = datetime.fromtimestamp(int(t), tz=timezone.utc).date().isoformat()
        c = chiusure_[i] if chiusure_[i] is not None else corrette[i]
        righe.append((giorno, aperture[i], massimi[i], minimi[i], c, volumi[i], corrette[i]))
    df = tabella(righe)
    # «GBp» (pence) ≠ «GBP» (sterline): conta la minuscola
    if valuta in ("GBp", "GBX", "ZAc", "ZAC", "ILA"):
        for col in ("apertura", "massimo", "minimo", "chiusura"):
            df[col] = df[col] / 100
        valuta = CENTESIMI[valuta.upper()]
    if valuta:
        df.attrs["valuta"] = valuta.upper()
    return df


def scarica_prezzi(simbolo: str, inizio: date | None = None, base: str | None = None,
                   timeout: float = 40) -> pd.Series:
    return chiusure(scarica_ohlc(simbolo, inizio, base, timeout))


def scarica_ohlc(simbolo: str, inizio: date | None = None, base: str | None = None,
                 timeout: float = 40) -> pd.DataFrame:
    p1 = int(datetime.combine(inizio, time()).replace(tzinfo=timezone.utc).timestamp()) if inizio else 0
    p2 = int(datetime.now(tz=timezone.utc).timestamp())
    dati = scarica_json(f"{base or BASE}/v8/finance/chart/{quote(simbolo, safe='.-^=')}",
                        {"period1": p1, "period2": p2, "interval": "1d", "events": "div,splits"},
                        _INTESTAZIONI, timeout, NOME)
    df = analizza_ohlc(dati)
    if len(df) == 0:
        raise ErroreFonte(f"{NOME} non ha prezzi per {simbolo}.", 404)
    return df


# ------------------------------------------------------------ prezzi durante la seduta (ritardo ~15 minuti)

GRUPPO_MASSIMO = 20   # simboli per richiesta di gruppo


def _numero(x) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v and v > 0 else None


def _ultimo_valido(tempi, valori) -> tuple[int | None, float | None]:
    for t, v in zip(reversed(list(tempi or [])), reversed(list(valori or []))):
        n = _numero(v)
        if n is not None and t is not None:
            return int(t), n
    return None, None


def _voce_seduta(simbolo: str, meta: dict, tempi, chiusure_) -> dict | None:
    """Un prezzo della seduta: ultimo scambio, ora (UTC), chiusura precedente e valuta, in unità intere."""
    t, ultimo = _ultimo_valido(tempi, chiusure_)
    prezzo = _numero(meta.get("regularMarketPrice")) or ultimo
    quando = meta.get("regularMarketTime") or t
    if prezzo is None or not quando:
        return None
    precedente = _numero(meta.get("previousClose")) or _numero(meta.get("chartPreviousClose"))
    valuta = str(meta.get("currency") or "").strip()
    if valuta in ("GBp", "GBX", "ZAc", "ZAC", "ILA"):
        prezzo = prezzo / 100
        precedente = precedente / 100 if precedente else None
        valuta = CENTESIMI[valuta.upper()]
    return {"simbolo": simbolo, "prezzo": prezzo, "precedente": precedente, "valuta": valuta.upper() or None,
            "ora": datetime.fromtimestamp(int(quando), tz=timezone.utc)}


def analizza_seduta(dati) -> dict[str, dict]:
    """Legge le risposte di Yahoo con i prezzi della seduta, in tutti i formati conosciuti:
    «spark» v7 ({"spark": {"result": [{"symbol", "response": [grafico]}]}}), «spark» v8 ({simbolo: {"timestamp",
    "close", "previousClose"…}}) e il grafico di un titolo ({"chart": {"result": [grafico]}})."""
    esito: dict[str, dict] = {}
    if not isinstance(dati, dict):
        raise ErroreFonte(f"{NOME} ha restituito un formato inatteso.")

    def da_grafico(simbolo, g):
        if not isinstance(g, dict):
            return
        meta = g.get("meta") or {}
        q = ((g.get("indicators") or {}).get("quote") or [{}])[0] or {}
        voce = _voce_seduta(simbolo or meta.get("symbol"), meta, g.get("timestamp"), q.get("close"))
        if voce and voce["simbolo"]:
            esito[voce["simbolo"]] = voce

    if "spark" in dati:
        for r in (dati["spark"] or {}).get("result") or []:
            for g in r.get("response") or []:
                da_grafico(r.get("symbol"), g)
    elif "chart" in dati:
        for g in (dati["chart"] or {}).get("result") or []:
            da_grafico(None, g)
    else:
        for simbolo, v in dati.items():
            if isinstance(v, dict) and ("close" in v or "timestamp" in v):
                voce = _voce_seduta(v.get("symbol") or simbolo, v, v.get("timestamp"), v.get("close"))
                if voce:
                    esito[voce["simbolo"]] = voce
    return esito


def scarica_seduta_gruppo(simboli: list[str], base: str | None = None, timeout: float = 20) -> dict[str, dict]:
    """Prezzi della seduta di più simboli con una sola richiesta (al massimo GRUPPO_MASSIMO)."""
    dati = scarica_json(f"{base or BASE}/v7/finance/spark",
                        {"symbols": ",".join(simboli[:GRUPPO_MASSIMO]), "range": "1d", "interval": "5m"},
                        _INTESTAZIONI, timeout, NOME)
    return analizza_seduta(dati)


def scarica_seduta(simbolo: str, base: str | None = None, timeout: float = 20) -> dict[str, dict]:
    """Prezzi della seduta di un simbolo (riserva se la richiesta di gruppo non funziona)."""
    dati = scarica_json(f"{base or BASE}/v8/finance/chart/{quote(simbolo, safe='.-^=')}",
                        {"range": "1d", "interval": "5m"}, _INTESTAZIONI, timeout, NOME)
    return analizza_seduta(dati)

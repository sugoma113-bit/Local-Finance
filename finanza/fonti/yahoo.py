"""Yahoo Finance: fonte NON ufficiale, spenta di base (si accende in Impostazioni).

Si usa il servizio pubblico dei grafici, senza librerie esterne. Può smettere di funzionare in
qualsiasi momento: per questo è sempre l'ultima riserva.
"""

from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta, timezone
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
    return v if math.isfinite(v) and v > 0 else None


def _istante(x) -> datetime | None:
    """Ora UTC da un timestamp in secondi (o millisecondi); None se assurda (prima del 2000 o fra più di un giorno)."""
    try:
        t = float(x)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(t):
        return None
    if t > 1e11:   # millisecondi
        t /= 1000
    try:
        quando = datetime.fromtimestamp(int(t), tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None
    if quando.year < 2000 or quando > datetime.now(timezone.utc) + timedelta(days=1):
        return None
    return quando


def _ultimo_valido(tempi, valori) -> tuple[int | None, float | None]:
    if not isinstance(tempi, list) or not isinstance(valori, list):
        return None, None
    for t, v in zip(reversed(tempi), reversed(valori)):
        n = _numero(v)
        if n is not None and _istante(t) is not None:
            return t, n
    return None, None


def _voce_seduta(simbolo: str, meta: dict, tempi, chiusure_) -> dict | None:
    """Un prezzo della seduta: ultimo scambio, ora (UTC), chiusura precedente e valuta, in unità intere."""
    if not isinstance(meta, dict) or not simbolo or not isinstance(simbolo, str):
        return None
    t, ultimo = _ultimo_valido(tempi, chiusure_)
    prezzo = _numero(meta.get("regularMarketPrice")) or ultimo
    quando = _istante(meta.get("regularMarketTime")) or _istante(t)
    if prezzo is None or quando is None:
        return None
    precedente = _numero(meta.get("previousClose")) or _numero(meta.get("chartPreviousClose"))
    valuta = str(meta.get("currency") or "").strip()
    if valuta in ("GBp", "GBX", "ZAc", "ZAC", "ILA"):
        prezzo = prezzo / 100
        precedente = precedente / 100 if precedente else None
        valuta = CENTESIMI[valuta.upper()]
    return {"simbolo": simbolo, "prezzo": prezzo, "precedente": precedente, "valuta": valuta.upper() or None,
            "ora": quando}


def analizza_seduta(dati) -> dict[str, dict]:
    """Legge le risposte di Yahoo con i prezzi della seduta, in tutti i formati conosciuti:
    «spark» v7 ({"spark": {"result": [{"symbol", "response": [grafico]}]}}), «spark» v8 ({simbolo: {"timestamp",
    "close", "previousClose"…}}) e il grafico di un titolo ({"chart": {"result": [grafico]}})."""
    esito: dict[str, dict] = {}
    if not isinstance(dati, dict):
        raise ErroreFonte(f"{NOME} ha restituito un formato inatteso.")

    def elenco(x) -> list:
        return x if isinstance(x, list) else []

    def da_grafico(simbolo, g):
        # una voce rotta si salta: le altre restano buone
        try:
            meta = g.get("meta") if isinstance(g, dict) else None
            if not isinstance(meta, dict):
                return
            ind = g.get("indicators") if isinstance(g.get("indicators"), dict) else {}
            q = elenco(ind.get("quote"))
            q = q[0] if q and isinstance(q[0], dict) else {}
            voce = _voce_seduta(simbolo or meta.get("symbol"), meta, g.get("timestamp"), q.get("close"))
        except (AttributeError, TypeError, ValueError, KeyError, IndexError):
            return
        if voce:
            esito[voce["simbolo"]] = voce

    if "spark" in dati:
        spark = dati["spark"] if isinstance(dati["spark"], dict) else {}
        for r in elenco(spark.get("result")):
            if isinstance(r, dict):
                for g in elenco(r.get("response")):
                    da_grafico(r.get("symbol"), g)
    elif "chart" in dati:
        grafico = dati["chart"] if isinstance(dati["chart"], dict) else {}
        for g in elenco(grafico.get("result")):
            da_grafico(None, g)
    else:
        for simbolo, v in dati.items():
            if isinstance(v, dict) and ("close" in v or "timestamp" in v):
                try:
                    voce = _voce_seduta(v.get("symbol") or simbolo, v, v.get("timestamp"), v.get("close"))
                except (TypeError, ValueError, KeyError):
                    voce = None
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

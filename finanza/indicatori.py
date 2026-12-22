"""Indicatori calcolati sulle serie di prezzi: rendimento, rischio, analisi tecnica, confronto.

Tutte le funzioni sono deterministiche e lavorano su una serie di prezzi di
chiusura (pandas Series con indice di date). Gli indicatori descrivono il
passato: non sono previsioni né indicazioni di acquisto o vendita.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .formati import art

GIORNI_ANNO = 252
PERIODI = [("1M", 1), ("3M", 3), ("6M", 6), ("1A", 12), ("3A", 36), ("5A", 60)]
NOMI_PERIODI = {
    "1M": "1 mese", "3M": "3 mesi", "6M": "6 mesi", "YTD": "Da inizio anno",
    "1A": "1 anno", "3A": "3 anni", "5A": "5 anni", "Max": "Tutto lo storico",
}
MESI = ["Gen", "Feb", "Mar", "Apr", "Mag", "Giu", "Lug", "Ago", "Set", "Ott", "Nov", "Dic"]


def pulisci(serie: pd.Series) -> pd.Series:
    s = pd.Series(serie).dropna().astype(float)
    s = s[s > 0]
    s = s[~s.index.duplicated(keep="last")].sort_index()
    return s


def _log_rend(s: pd.Series) -> np.ndarray:
    return np.diff(np.log(s.to_numpy()))


# ------------------------------------------------------------- rendimento

def rendimenti_periodi(serie: pd.Series) -> dict[str, float | None]:
    """Rendimento totale su periodi standard che terminano all'ultima data della serie."""
    s = pulisci(serie)
    if len(s) < 2:
        return {k: None for k in ["1M", "3M", "6M", "YTD", "1A", "3A", "5A", "Max"]}
    ultimo_giorno, ultimo = s.index[-1], float(s.iloc[-1])
    esito: dict[str, float | None] = {}
    for etichetta, mesi in PERIODI:
        inizio = ultimo_giorno - pd.DateOffset(months=mesi)
        if s.index[0] > inizio + pd.Timedelta(days=7):
            esito[etichetta] = None  # storico troppo corto per questo periodo
            continue
        base = s.asof(inizio)
        if pd.isna(base):
            base = s.iloc[0]
        esito[etichetta] = ultimo / float(base) - 1
    precedenti = s[s.index.year < ultimo_giorno.year]
    ytd = ultimo / float(precedenti.iloc[-1]) - 1 if len(precedenti) else None
    ordinato = {k: esito[k] for k in ("1M", "3M", "6M")}
    ordinato["YTD"] = ytd
    ordinato.update({k: esito[k] for k in ("1A", "3A", "5A")})
    ordinato["Max"] = ultimo / float(s.iloc[0]) - 1
    return ordinato


def annualizza(rendimento: float | None, mesi: int) -> float | None:
    if rendimento is None or mesi < 12 or rendimento <= -1:
        return None
    return (1 + rendimento) ** (12 / mesi) - 1


def _anni_di_calendario(s: pd.Series) -> float:
    return max((s.index[-1] - s.index[0]).days, 1) / 365.25


def osservazioni_per_anno(s: pd.Series) -> float:
    """Quante quotazioni in un anno ha davvero la serie: 252 per una borsa, 365 per le cripto, 52 per i dati
    settimanali. Contare sempre 252 sbaglierebbe rendimento e oscillazione delle serie diverse."""
    if len(s) < 3:
        return float(GIORNI_ANNO)
    stima = (len(s) - 1) / _anni_di_calendario(s)
    return float(GIORNI_ANNO) if 240 <= stima <= 262 else float(stima)


def rendimento_annuo(serie: pd.Series) -> float | None:
    """Rendimento annuo composto medio, sugli anni di calendario coperti dalla serie."""
    s = pulisci(serie)
    if len(s) < 2:
        return None
    return float(math.exp(_log_rend(s).mean() * osservazioni_per_anno(s)) - 1)


def volatilita_annua(serie: pd.Series) -> float | None:
    s = pulisci(serie)
    if len(s) < 3:
        return None
    return float(_log_rend(s).std(ddof=1) * math.sqrt(osservazioni_per_anno(s)))


def sharpe(serie: pd.Series, privo_rischio: float = 0.0) -> float | None:
    r, v = rendimento_annuo(serie), volatilita_annua(serie)
    if r is None or v is None or v < 1e-9:  # volatilità nulla: il rapporto non ha senso
        return None
    return (r - privo_rischio) / v


def sortino(serie: pd.Series, privo_rischio: float = 0.0) -> float | None:
    s = pulisci(serie)
    if len(s) < 3:
        return None
    giornalieri = s.pct_change().dropna().to_numpy()
    soglia = (1 + privo_rischio) ** (1 / GIORNI_ANNO) - 1
    sotto = np.minimum(giornalieri - soglia, 0.0)
    deviazione = math.sqrt(float(np.mean(sotto**2))) * math.sqrt(GIORNI_ANNO)
    if deviazione < 1e-9:
        return None
    return (rendimento_annuo(s) - privo_rischio) / deviazione


# ---------------------------------------------------------------- rischio

def drawdown(serie: pd.Series) -> pd.Series:
    """Distanza percentuale dal massimo precedente (valori <= 0)."""
    s = pulisci(serie)
    return s / s.cummax() - 1


def massimo_drawdown(serie: pd.Series) -> dict | None:
    """Il peggior calo dal picco al minimo, con le date e l'eventuale recupero."""
    s = pulisci(serie)
    if len(s) < 2:
        return None
    dd = s / s.cummax() - 1
    fondo = dd.idxmin()
    picco = s.loc[:fondo].idxmax()
    dopo = s.loc[fondo:]
    recuperati = dopo[dopo >= s.loc[picco]]
    recupero = recuperati.index[0] if len(recuperati) else None
    return {
        "profondita": float(dd.min()),
        "picco": picco.date(),
        "fondo": fondo.date(),
        "recupero": None if recupero is None else recupero.date(),
        "giorni_discesa": int((fondo - picco).days),
        "giorni_recupero": None if recupero is None else int((recupero - fondo).days),
    }


def drawdown_corrente(serie: pd.Series) -> dict | None:
    s = pulisci(serie)
    if len(s) < 2:
        return None
    return {
        "valore": float(s.iloc[-1] / s.max() - 1),
        "massimo": float(s.max()),
        "data_massimo": s.idxmax().date(),
    }


def intervallo_52_settimane(serie: pd.Series) -> dict | None:
    s = pulisci(serie)
    if len(s) < 2:
        return None
    finestra = s[s.index > s.index[-1] - pd.Timedelta(days=365)]
    ultimo, massimo, minimo = float(s.iloc[-1]), float(finestra.max()), float(finestra.min())
    ampiezza = massimo - minimo
    return {
        "massimo": massimo,
        "data_massimo": finestra.idxmax().date(),
        "minimo": minimo,
        "data_minimo": finestra.idxmin().date(),
        "dal_massimo": ultimo / massimo - 1,
        "dal_minimo": ultimo / minimo - 1,
        "posizione": (ultimo - minimo) / ampiezza if ampiezza > 0 else 0.5,
    }


def rendimenti_mensili(serie: pd.Series) -> pd.Series:
    s = pulisci(serie)
    fine_mese = s.resample("ME").last().dropna()
    return fine_mese.pct_change().dropna()


def statistiche_mensili(serie: pd.Series) -> dict | None:
    r = rendimenti_mensili(serie)
    if len(r) < 3:
        return None
    return {
        "mesi": int(len(r)),
        "positivi": float((r > 0).mean()),
        "migliore": float(r.max()),
        "data_migliore": r.idxmax().date(),
        "peggiore": float(r.min()),
        "data_peggiore": r.idxmin().date(),
        "medio": float(r.mean()),
    }


def tabella_mensile(serie: pd.Series) -> pd.DataFrame:
    """Rendimenti mese per mese (righe = anni, colonne = mesi) più il totale dell'anno."""
    s = pulisci(serie)
    if len(s) < 2:
        return pd.DataFrame()
    r = rendimenti_mensili(s)
    tabella = pd.DataFrame(index=sorted(set(s.index.year)), columns=MESI + ["Anno"], dtype=float)
    for giorno, valore in r.items():
        tabella.loc[giorno.year, MESI[giorno.month - 1]] = valore
    fine_anno = s.groupby(s.index.year).last()
    inizio_anno = s.groupby(s.index.year).first()
    for anno in tabella.index:
        base = fine_anno.get(anno - 1, inizio_anno[anno])
        tabella.loc[anno, "Anno"] = fine_anno[anno] / base - 1
    return tabella


def perdita_a_rischio(serie: pd.Series, livello: float = 0.95, giorni: int = 21) -> float | None:
    """Perdita su `giorni` di borsa che storicamente è stata superata solo nel (1-livello) dei casi."""
    s = pulisci(serie)
    if len(s) < giorni + 60:
        return None
    r = (s / s.shift(giorni) - 1).dropna().to_numpy()
    return float(max(-np.percentile(r, (1 - livello) * 100), 0.0))


# --------------------------------------------------------- analisi tecnica

def sma(serie: pd.Series, n: int) -> pd.Series:
    return pulisci(serie).rolling(n, min_periods=n).mean()


def ema(serie: pd.Series, n: int) -> pd.Series:
    return pulisci(serie).ewm(span=n, adjust=False, min_periods=n).mean()


def rsi(serie: pd.Series, n: int = 14) -> pd.Series:
    """Indice di forza relativa (metodo di Wilder), tra 0 e 100."""
    s = pulisci(serie)
    delta = s.diff()
    salite = delta.clip(lower=0)
    discese = -delta.clip(upper=0)
    media_salite = salite.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    media_discese = discese.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    rapporto = media_salite / media_discese.replace(0, np.nan)
    indice = 100 - 100 / (1 + rapporto)
    indice = indice.where(media_discese != 0, 100.0)  # solo salite: massimo
    indice = indice.where(~((media_salite == 0) & (media_discese == 0)), 50.0)  # prezzo fermo
    return indice.where(media_salite.notna())


def macd(serie: pd.Series, veloce: int = 12, lenta: int = 26, segnale: int = 9) -> pd.DataFrame:
    s = pulisci(serie)
    linea = s.ewm(span=veloce, adjust=False, min_periods=lenta).mean() - s.ewm(
        span=lenta, adjust=False, min_periods=lenta).mean()
    linea_segnale = linea.ewm(span=segnale, adjust=False, min_periods=segnale).mean()
    return pd.DataFrame({"macd": linea, "segnale": linea_segnale, "istogramma": linea - linea_segnale})


def bollinger(serie: pd.Series, n: int = 20, k: float = 2.0) -> pd.DataFrame:
    s = pulisci(serie)
    media = s.rolling(n, min_periods=n).mean()
    dev = s.rolling(n, min_periods=n).std(ddof=0)
    superiore, inferiore = media + k * dev, media - k * dev
    ampiezza = (superiore - inferiore).replace(0, np.nan)
    return pd.DataFrame({"media": media, "superiore": superiore, "inferiore": inferiore,
                         "posizione": (s - inferiore) / ampiezza})


def livelli(serie: pd.Series, finestra: int = 10, giorni: int = 504, tolleranza: float = 0.02,
            quanti: int = 3) -> dict:
    """Supporti e resistenze: prezzi attorno ai quali, negli ultimi due anni, il prezzo ha invertito più volte."""
    s = pulisci(serie).iloc[-giorni:]
    v = s.to_numpy()
    n = len(v)
    if n < 2 * finestra + 5:
        return {"supporti": [], "resistenze": []}
    perni = []
    for i in range(finestra, n - finestra):
        tratto = v[i - finestra : i + finestra + 1]
        if v[i] == tratto.max() or v[i] == tratto.min():
            perni.append(float(v[i]))
    perni.sort()
    gruppi: list[list[float]] = []
    for p in perni:
        if gruppi and p <= gruppi[-1][0] * (1 + tolleranza):
            gruppi[-1].append(p)
        else:
            gruppi.append([p])
    zone = [{"prezzo": float(np.mean(g)), "tocchi": len(g)} for g in gruppi]
    ultimo = float(v[-1])
    sotto = sorted((z for z in zone if z["prezzo"] < ultimo * 0.995), key=lambda z: -z["prezzo"])[:quanti]
    sopra = sorted((z for z in zone if z["prezzo"] > ultimo * 1.005), key=lambda z: z["prezzo"])[:quanti]
    for z in sotto + sopra:
        z["distanza"] = z["prezzo"] / ultimo - 1
    return {"supporti": sotto, "resistenze": sopra}


def _ultimo(serie: pd.Series) -> float | None:
    if len(serie) == 0 or pd.isna(serie.iloc[-1]):
        return None
    return float(serie.iloc[-1])


def quadro_tecnico(serie: pd.Series) -> dict:
    """Sintesi dell'analisi tecnica con frasi descrittive."""
    s = pulisci(serie)
    n = len(s)
    esito: dict = {"osservazioni": n, "tendenza": "dati insufficienti", "segnali": []}
    if n < 30:
        esito["segnali"].append("Storico troppo corto per l'analisi tecnica (servono almeno 30 giorni).")
        return esito
    ultimo = float(s.iloc[-1])
    m50, m200 = _ultimo(sma(s, 50)), _ultimo(sma(s, 200))
    esito.update({"ultimo": ultimo, "data": s.index[-1].date(), "media_50": m50, "media_200": m200})

    if m200 is not None:
        esito["distanza_media_200"] = ultimo / m200 - 1
        if ultimo > m200 and m50 > m200:
            esito["tendenza"] = "rialzista"
        elif ultimo < m200 and m50 < m200:
            esito["tendenza"] = "ribassista"
        else:
            esito["tendenza"] = "incerta"
        verso = "sopra" if ultimo >= m200 else "sotto"
        esito["segnali"].append(
            f"Il prezzo è {verso} la media a 200 giorni "
            + art("del", f"{abs(esito['distanza_media_200']) * 100:.1f}%".replace(".", ","))
            + f" (tendenza di fondo {esito['tendenza']})."
        )
        differenza = (sma(s, 50) - sma(s, 200)).dropna()
        segno = np.sign(differenza.to_numpy())
        cambi = np.nonzero(np.diff(segno) != 0)[0]
        if len(cambi):
            giorno = differenza.index[cambi[-1] + 1]
            tipo = "rialzista" if segno[cambi[-1] + 1] > 0 else "ribassista"
            giorni_fa = int((s.index[-1] - giorno).days)
            esito["incrocio"] = {"tipo": tipo, "data": giorno.date(), "giorni_fa": giorni_fa}
            if giorni_fa <= 180:
                esito["segnali"].append(
                    f"Incrocio {tipo} tra media a 50 e a 200 giorni il {giorno:%d/%m/%Y}."
                )
    elif m50 is not None:
        esito["tendenza"] = "rialzista (breve periodo)" if ultimo > m50 else "ribassista (breve periodo)"
        esito["segnali"].append(
            "Storico inferiore a 200 giorni: la tendenza è valutata solo sulla media a 50 giorni."
        )

    valore_rsi = _ultimo(rsi(s))
    if valore_rsi is not None:
        esito["rsi"] = valore_rsi
        if valore_rsi >= 70:
            esito["rsi_stato"] = "ipercomprato"
            esito["segnali"].append(f"RSI a {valore_rsi:.0f}: zona di ipercomprato (salita rapida di recente).")
        elif valore_rsi <= 30:
            esito["rsi_stato"] = "ipervenduto"
            esito["segnali"].append(f"RSI a {valore_rsi:.0f}: zona di ipervenduto (discesa rapida di recente).")
        else:
            esito["rsi_stato"] = "neutro"

    m = macd(s)
    if len(m.dropna()) >= 2:
        ist = m["istogramma"].dropna()
        esito["macd"] = float(m["macd"].iloc[-1])
        esito["macd_segnale"] = float(m["segnale"].iloc[-1])
        esito["macd_stato"] = "positivo" if ist.iloc[-1] > 0 else "negativo"
        if np.sign(ist.iloc[-1]) != np.sign(ist.iloc[-2]) and ist.iloc[-1] != 0:
            esito["segnali"].append(
                f"Il MACD ha appena incrociato la sua linea di segnale verso {'l’alto' if ist.iloc[-1] > 0 else 'il basso'}."
            )

    b = bollinger(s)
    posizione = _ultimo(b["posizione"])
    if posizione is not None:
        esito["bollinger_posizione"] = posizione
        if posizione > 1:
            esito["segnali"].append("Il prezzo è sopra la banda di Bollinger superiore (movimento esteso).")
        elif posizione < 0:
            esito["segnali"].append("Il prezzo è sotto la banda di Bollinger inferiore (movimento esteso).")

    if n > GIORNI_ANNO + 1:
        esito["momentum_12_1"] = float(s.iloc[-22] / s.iloc[-GIORNI_ANNO - 1] - 1)

    zone = livelli(s)
    esito.update(zone)
    if zone["supporti"]:
        z = zone["supporti"][0]
        esito["segnali"].append(
            f"Supporto più vicino intorno a {z['prezzo']:.2f} ({z['distanza'] * 100:.1f}%)".replace(".", ",") + "."
        )
    if zone["resistenze"]:
        z = zone["resistenze"][0]
        esito["segnali"].append(
            f"Resistenza più vicina intorno a {z['prezzo']:.2f} (+{z['distanza'] * 100:.1f}%)".replace(".", ",") + "."
        )
    return esito


# ---------------------------------------------------------------- sintesi

def scheda(serie: pd.Series, privo_rischio: float = 0.0) -> dict:
    """Tutti gli indicatori di rendimento e rischio di uno strumento."""
    s = pulisci(serie)
    if len(s) < 2:
        raise ValueError("Servono almeno due prezzi.")
    return {
        "ultimo": float(s.iloc[-1]),
        "data": s.index[-1].date(),
        "primo_giorno": s.index[0].date(),
        "osservazioni": int(len(s)),
        "anni": _anni_di_calendario(s),
        "periodi": rendimenti_periodi(s),
        "rendimento_annuo": rendimento_annuo(s),
        "volatilita": volatilita_annua(s),
        "sharpe": sharpe(s, privo_rischio),
        "sortino": sortino(s, privo_rischio),
        "massimo_drawdown": massimo_drawdown(s),
        "drawdown_corrente": drawdown_corrente(s),
        "intervallo_52s": intervallo_52_settimane(s),
        "mensili": statistiche_mensili(s),
        "perdita_a_rischio_mensile": perdita_a_rischio(s),
    }


# --------------------------------------------------------------- confronto

def allinea(serie: dict[str, pd.Series]) -> pd.DataFrame:
    """Prezzi di più strumenti sulle sole date in cui tutti hanno un valore (con riporto fino a 5 giorni)."""
    if not serie:
        return pd.DataFrame()
    df = pd.concat({k: pulisci(v) for k, v in serie.items()}, axis=1).sort_index()
    df = df.ffill(limit=5)
    return df.dropna(how="any")


def base_100(serie: dict[str, pd.Series]) -> pd.DataFrame:
    df = allinea(serie)
    if len(df) == 0:
        return df
    return df / df.iloc[0] * 100


def rendimenti_settimanali(serie: dict[str, pd.Series]) -> pd.DataFrame:
    """Rendimenti settimanali: riducono l'effetto di orari e festività diverse tra mercati."""
    df = allinea(serie)
    if len(df) == 0:
        return df
    return df.resample("W-FRI").last().dropna(how="any").pct_change().dropna(how="any")


def correlazioni(serie: dict[str, pd.Series]) -> pd.DataFrame:
    r = rendimenti_settimanali(serie)
    if len(r) < 12:
        return pd.DataFrame()
    return r.corr()


def beta(serie: pd.Series, riferimento: pd.Series) -> float | None:
    r = rendimenti_settimanali({"a": serie, "b": riferimento})
    if len(r) < 26 or r["b"].var() == 0:
        return None
    return float(r["a"].cov(r["b"]) / r["b"].var())


def tabella_confronto(serie: dict[str, pd.Series], privo_rischio: float = 0.0) -> pd.DataFrame:
    """Una riga per strumento con gli indicatori principali (ognuno sul proprio storico)."""
    righe = []
    for nome, s in serie.items():
        p = pulisci(s)
        if len(p) < 3:
            continue
        periodi = rendimenti_periodi(p)
        mdd = massimo_drawdown(p)
        tecnica = quadro_tecnico(p)
        righe.append(
            {
                "strumento": nome,
                "ultimo": float(p.iloc[-1]),
                "data": p.index[-1].date(),
                "1M": periodi["1M"],
                "3M": periodi["3M"],
                "YTD": periodi["YTD"],
                "1A": periodi["1A"],
                "3A": periodi["3A"],
                "rendimento_annuo": rendimento_annuo(p),
                "volatilita": volatilita_annua(p),
                "sharpe": sharpe(p, privo_rischio),
                "massimo_drawdown": mdd["profondita"] if mdd else None,
                "drawdown_corrente": float(p.iloc[-1] / p.max() - 1),
                "dal_massimo_52s": (intervallo_52_settimane(p) or {}).get("dal_massimo"),
                "rsi": tecnica.get("rsi"),
                "tendenza": tecnica.get("tendenza"),
                "anni": len(p) / GIORNI_ANNO,
            }
        )
    return pd.DataFrame(righe)

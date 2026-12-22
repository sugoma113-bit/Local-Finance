"""Calcoli per i grafici e per la sezione Analisi: periodi, numeri chiave, raggruppamenti, candele
Heikin-Ashi, perdita dal massimo, rendimenti mensili, distribuzione, confronto da 100, medie mobili,
linea dello stop e grafici personalizzati («Crea grafico»).

Niente interfaccia qui: tutto si prova con i test.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from . import db, indicatori, macro

GIORNI_ANNO = 252


# ----------------------------------------------------------------- periodi

@dataclass(frozen=True)
class Periodo:
    chiave: str
    etichetta: str
    spiegazione: str


PERIODI_RAPIDI: tuple[Periodo, ...] = (
    Periodo("1G", "1G", "Ultima giornata: variazione rispetto alla chiusura precedente (grafico: ultimi 5 giorni)"),
    Periodo("1M", "1M", "Ultimo mese"),
    Periodo("3M", "3M", "Ultimi 3 mesi"),
    Periodo("6M", "6M", "Ultimi 6 mesi"),
    Periodo("YTD", "Da inizio anno", "Dal primo gennaio"),
    Periodo("1A", "1A", "Ultimo anno"),
    Periodo("3A", "3A", "Ultimi 3 anni"),
    Periodo("5A", "5A", "Ultimi 5 anni"),
    Periodo("MAX", "Max", "Tutta la storia disponibile"),
)
PERIODO_PREDEFINITO = "1A"
_MESI = {"1M": 1, "3M": 3, "6M": 6, "1A": 12, "3A": 36, "5A": 60}


def intervallo(chiave: str, primo: date, ultimo: date) -> tuple[date, date]:
    """Date di inizio e fine di un periodo rapido, rispetto all'ultimo giorno con dati."""
    if chiave == "MAX":
        return primo, ultimo
    if chiave == "1G":
        inizio = (pd.Timestamp(ultimo) - pd.tseries.offsets.BDay(4)).date()
    elif chiave == "YTD":
        inizio = date(ultimo.year, 1, 1)
    elif chiave in _MESI:
        inizio = (pd.Timestamp(ultimo) - pd.DateOffset(months=_MESI[chiave])).date()
    else:
        raise ValueError(f"Periodo sconosciuto: {chiave}")
    return max(inizio, primo), ultimo


def taglia(dati, inizio: date | None, fine: date | None):
    """Serie o tabella ristretta al periodo (estremi compresi)."""
    if dati is None or len(dati) == 0:
        return dati
    m = np.ones(len(dati), dtype=bool)
    if inizio is not None:
        m &= dati.index >= pd.Timestamp(inizio)
    if fine is not None:
        m &= dati.index <= pd.Timestamp(fine)
    return dati[m]


# ----------------------------------------------------------- numeri chiave

def livello_rischio(volatilita: float | None) -> str | None:
    if volatilita is None:
        return None
    if volatilita < 0.10:
        return "basso"
    if volatilita < 0.20:
        return "medio"
    return "alto"


def _pct(x: float, segno: bool = True) -> str:
    testo = f"{x * 100:+.1f}%" if segno else f"{x * 100:.1f}%"
    return testo.replace(".", ",")


def base_periodo(serie: pd.Series, inizio: date, periodo: str | None, finestra: pd.Series) -> float:
    """Il prezzo da cui si misura il rendimento del periodo, come in indicatori.rendimenti_periodi:
    per «da inizio anno» l'ultima chiusura dell'anno prima (non la prima di gennaio, che perderebbe la prima
    seduta); per gli altri periodi l'ultima chiusura nel giorno d'inizio o prima."""
    giorno = pd.Timestamp(inizio) - (pd.Timedelta(days=1) if periodo == "YTD" else pd.Timedelta(0))
    prima = serie[serie.index <= giorno]
    return float(prima.iloc[-1]) if len(prima) else float(finestra.iloc[0])


def numeri_chiave(serie: pd.Series, inizio: date, fine: date, periodo: str | None = None) -> dict:
    """Prezzo e variazione del giorno, rendimento del periodo, rischio (volatilità annua),
    perdita massima nel periodo, con una frase che li riassume."""
    s = indicatori.pulisci(serie)
    esito = {"prezzo": None, "data": None, "variazione_giorno": None, "rendimento": None,
             "volatilita": None, "rischio": None, "perdita_massima": None, "frase": "Nessun prezzo disponibile."}
    if len(s) == 0:
        return esito
    fino = s[s.index <= pd.Timestamp(fine)]
    if len(fino) == 0:
        return esito
    esito["prezzo"] = float(fino.iloc[-1])
    esito["data"] = fino.index[-1].date()
    if len(fino) >= 2:
        esito["variazione_giorno"] = float(fino.iloc[-1] / fino.iloc[-2] - 1)
    finestra = taglia(s, inizio, fine)
    if periodo == "1G":
        esito["rendimento"] = esito["variazione_giorno"]
    elif len(finestra) >= 2:
        esito["rendimento"] = float(finestra.iloc[-1] / base_periodo(s, inizio, periodo, finestra) - 1)
    rend = np.log(finestra).diff().dropna()
    if len(rend) >= 20:
        esito["volatilita"] = float(rend.std(ddof=1) * math.sqrt(indicatori.osservazioni_per_anno(finestra)))
        esito["rischio"] = livello_rischio(esito["volatilita"])
    mdd = indicatori.massimo_drawdown(finestra) if len(finestra) >= 2 else None
    if mdd:
        esito["perdita_massima"] = mdd["profondita"]
        esito["perdita_dal"], esito["perdita_al"] = mdd["picco"], mdd["fondo"]
    esito["frase"] = frase(esito, periodo)
    return esito


def frase(n: dict, periodo: str | None) -> str:
    nomi = {"1G": "Nell'ultima giornata", "1M": "Nell'ultimo mese", "3M": "Negli ultimi 3 mesi",
            "6M": "Negli ultimi 6 mesi", "YTD": "Da inizio anno", "1A": "Nell'ultimo anno",
            "3A": "Negli ultimi 3 anni", "5A": "Negli ultimi 5 anni", "MAX": "Da quando ci sono dati"}
    inizio = nomi.get(periodo or "", "Nel periodo scelto")
    if n.get("rendimento") is None:
        return "Pochi dati nel periodo scelto: allarga il periodo."
    parti = [f"{inizio} {_pct(n['rendimento'])}"]
    if n.get("rischio"):
        parti.append({"basso": "con oscillazioni contenute", "medio": "con oscillazioni medie",
                      "alto": "con oscillazioni ampie"}[n["rischio"]])
    testo = ", ".join(parti)
    if n.get("perdita_massima") is not None and n["perdita_massima"] < -0.0005 and periodo != "1G":
        testo += f"; il calo peggiore dal punto più alto è stato {_pct(n['perdita_massima'])}"
    return testo + "."


# ------------------------------------------------------------ raggruppamenti

RAGGRUPPAMENTI = {"G": "Giorno", "S": "Settimana", "M": "Mese"}
_REGOLE = {"S": "W-FRI", "M": "ME"}


def raggruppamento_automatico(inizio: date, fine: date) -> str:
    giorni = (fine - inizio).days
    if giorni <= 200:
        return "G"
    if giorni <= 3 * 366:
        return "S"
    return "M"


def ricampiona(df: pd.DataFrame, regola: str) -> pd.DataFrame:
    """Candele per settimana o mese: prima apertura, massimo, minimo, ultima chiusura, somma dei volumi.
    L'etichetta è l'ultimo giorno di borsa del gruppo."""
    if regola == "G" or len(df) == 0:
        return df
    gruppi = df.groupby(pd.Grouper(freq=_REGOLE[regola]))
    out = pd.DataFrame({
        "apertura": gruppi["apertura"].first(),
        "massimo": gruppi["massimo"].max(),
        "minimo": gruppi["minimo"].min(),
        "chiusura": gruppi["chiusura"].last(),
        "volume": gruppi["volume"].sum(min_count=1),
    })
    ultimo_giorno = df["chiusura"].groupby(pd.Grouper(freq=_REGOLE[regola])).apply(
        lambda x: x.index.max() if len(x) else pd.NaT)
    out.index = pd.DatetimeIndex(ultimo_giorno.reindex(out.index).to_numpy())
    out = out[out["chiusura"].notna()]
    out.index.name = "data"
    return out


def ricampiona_serie(s: pd.Series, regola: str, come: str = "ultimo") -> pd.Series:
    if regola == "G" or len(s) == 0:
        return s
    g = s.groupby(pd.Grouper(freq=_REGOLE[regola]))
    valori = g.last() if come == "ultimo" else g.mean()
    giorni = g.apply(lambda x: x.index.max() if len(x) else pd.NaT)
    valori.index = pd.DatetimeIndex(giorni.reindex(valori.index).to_numpy())
    return valori.dropna()


def ha_candele(df: pd.DataFrame) -> bool:
    """Ci sono apertura, massimo e minimo per la grande maggioranza dei giorni."""
    if len(df) == 0:
        return False
    pieni = df[["apertura", "massimo", "minimo"]].notna().all(axis=1)
    return bool(pieni.mean() >= 0.8)


def heikin_ashi(df: pd.DataFrame) -> pd.DataFrame:
    """Candele «mediate»: chiusura = media dei quattro prezzi, apertura = media della candela precedente."""
    d = df.dropna(subset=["apertura", "massimo", "minimo", "chiusura"])
    if len(d) == 0:
        return d.copy()
    c = (d["apertura"] + d["massimo"] + d["minimo"] + d["chiusura"]).to_numpy() / 4
    o = np.empty(len(d))
    o[0] = (d["apertura"].iloc[0] + d["chiusura"].iloc[0]) / 2
    for i in range(1, len(d)):
        o[i] = (o[i - 1] + c[i - 1]) / 2
    alto = np.maximum.reduce([d["massimo"].to_numpy(), o, c])
    basso = np.minimum.reduce([d["minimo"].to_numpy(), o, c])
    out = pd.DataFrame({"apertura": o, "massimo": alto, "minimo": basso, "chiusura": c,
                        "volume": d["volume"].to_numpy()}, index=d.index)
    return out


# ---------------------------------------------------------- altri grafici

def perdita_dal_massimo(serie: pd.Series) -> pd.Series:
    """Quanto si è sotto il massimo raggiunto fino a quel giorno (0 = sul massimo, -0,2 = -20%)."""
    s = indicatori.pulisci(serie)
    return s / s.cummax() - 1 if len(s) else s


def tabella_rendimenti_mensili(serie: pd.Series) -> pd.DataFrame:
    """Righe = anni (dal più recente), colonne = mesi più «Anno»."""
    t = indicatori.tabella_mensile(serie)
    return t.sort_index(ascending=False) if len(t) else t


def distribuzione(serie: pd.Series, classi: int = 41) -> dict | None:
    """Istogramma dei rendimenti giornalieri in percentuale, con qualche statistica."""
    s = indicatori.pulisci(serie)
    r = s.pct_change().dropna() * 100
    if len(r) < 20:
        return None
    limite = float(np.ceil(max(abs(r.quantile(0.005)), abs(r.quantile(0.995)), 0.5)))
    bordi = np.linspace(-limite, limite, classi + 1)
    conteggi, _ = np.histogram(r.clip(-limite, limite), bins=bordi)
    return {"centri": (bordi[:-1] + bordi[1:]) / 2, "conteggi": conteggi, "larghezza": float(bordi[1] - bordi[0]),
            "giorni": int(len(r)), "positivi": float((r > 0).mean()), "medio": float(r.mean()),
            "peggiore": float(r.min()), "data_peggiore": r.idxmin().date(),
            "migliore": float(r.max()), "data_migliore": r.idxmax().date(),
            "oltre_2": float((r.abs() > 2).mean())}


def base_100(serie: dict[str, pd.Series], inizio: date | None = None, fine: date | None = None) -> pd.DataFrame:
    """Tutte le serie fatte partire da 100 nel primo giorno comune del periodo."""
    tagliate = {k: taglia(indicatori.pulisci(v), inizio, fine) for k, v in serie.items()}
    tagliate = {k: v for k, v in tagliate.items() if len(v) >= 2}
    if not tagliate:
        return pd.DataFrame()
    return indicatori.base_100(tagliate)


def medie_mobili(serie: pd.Series, giorni: tuple[int, ...] = (50, 200)) -> dict[int, pd.Series]:
    """Calcolate sull'intera storia (così sono giuste anche all'inizio del periodo guardato)."""
    s = indicatori.pulisci(serie)
    return {n: s.rolling(n).mean().dropna() for n in giorni if len(s) >= n}


def linea_stop(serie: pd.Series, stop_pct: float, inizio: date | None = None) -> pd.Series:
    """Livello dello stop che segue il prezzo: il massimo raggiunto dall'inizio del periodo, meno lo stop."""
    s = taglia(indicatori.pulisci(serie), inizio, None)
    return s.cummax() * (1 - stop_pct / 100) if len(s) else s


# ------------------------------------------------------------ Crea grafico

TIPI_PERSONALIZZATI = {"linea": "Linea", "area": "Area", "barre": "Barre", "dispersione": "Dispersione"}
SCALE = {"normale": "Normale", "log": "Logaritmica", "base100": "Tutti da 100"}


def catalogo(percorso=None) -> list[dict]:
    """Le serie che si possono mettere in un grafico personalizzato."""
    voci = []
    for r in db.carica_strumenti(percorso).to_dict("records"):
        t, nome = r["ticker"], r.get("nome") or r["ticker"]
        etichetta = f"{t} · {nome}" if nome != t else t
        voci += [
            {"codice": f"prezzo:{t}", "nome": f"{etichetta} — prezzo", "gruppo": "Strumenti", "unita": r.get("valuta") or ""},
            {"codice": f"rend:{t}", "nome": f"{etichetta} — rendimento dal primo giorno", "gruppo": "Strumenti", "unita": "%"},
            {"codice": f"perdita:{t}", "nome": f"{etichetta} — perdita dal massimo", "gruppo": "Strumenti", "unita": "%"},
            {"codice": f"volatilita:{t}", "nome": f"{etichetta} — oscillazioni (volatilità a 3 mesi)", "gruppo": "Strumenti", "unita": "%"},
        ]
    for codice in db.codici_macro(percorso):
        ind = macro.indicatore(codice)
        nome = ind["nome"] if ind else codice
        voci.append({"codice": f"macro:{codice}", "nome": nome, "gruppo": "Macro e cambi",
                     "unita": (ind or {}).get("unita", "")})
    return voci


def serie_da_codice(codice: str, percorso=None) -> pd.Series:
    tipo, _, chi = codice.partition(":")
    if tipo == "macro":
        s = db.carica_serie_macro(chi, percorso)
    else:
        prezzi = indicatori.pulisci(db.carica_prezzi(chi, percorso))
        if tipo == "prezzo":
            s = prezzi
        elif tipo == "rend":
            s = (prezzi / prezzi.iloc[0] - 1) * 100 if len(prezzi) else prezzi
        elif tipo == "perdita":
            s = perdita_dal_massimo(prezzi) * 100
        elif tipo == "volatilita":
            s = np.log(prezzi).diff().rolling(63).std() * math.sqrt(GIORNI_ANNO) * 100
        else:
            raise ValueError(f"Serie sconosciuta: {codice}")
    s = s.dropna()
    s.name = codice
    return s


def periodo_della_vista(conf: dict, serie: list[pd.Series]) -> tuple[date, date] | None:
    piene = [s for s in serie if len(s)]
    if not piene:
        return None
    primo = min(s.index[0] for s in piene).date()
    ultimo = max(s.index[-1] for s in piene).date()
    p = conf.get("periodo") or {}
    if p.get("dal") or p.get("al"):
        inizio = date.fromisoformat(p["dal"]) if p.get("dal") else primo
        fine = date.fromisoformat(p["al"]) if p.get("al") else ultimo
        return max(inizio, primo), min(fine, ultimo)
    return intervallo(p.get("rapido") or PERIODO_PREDEFINITO, primo, ultimo)


def costruisci_vista(conf: dict, percorso=None) -> dict:
    """Prepara i dati di un grafico personalizzato.

    conf = {"serie": [{"codice": "prezzo:VWCE.DE", "asse": "sinistra"|"destra"}, ...],
            "tipo": "linea"|"area"|"barre"|"dispersione", "periodo": {"rapido": "1A"} o {"dal":…, "al":…},
            "raggruppamento": "G"|"S"|"M", "scala": "normale"|"log"|"base100"}
    Restituisce tracce (nome, date, valori, asse), l'eventuale dispersione e una nota.
    """
    voci = conf.get("serie") or []
    if not voci:
        return {"tracce": [], "nota": "Scegli almeno una serie.", "periodo": None}
    nomi = {v["codice"]: v["nome"] for v in catalogo(percorso)}
    grezze = [serie_da_codice(v["codice"], percorso) for v in voci]
    periodo = periodo_della_vista(conf, grezze)
    if periodo is None:
        return {"tracce": [], "nota": "Nessun dato per le serie scelte.", "periodo": None}
    inizio, fine = periodo
    regola = conf.get("raggruppamento") or "G"
    scala = conf.get("scala") or "normale"
    tagliate = []
    for v, s in zip(voci, grezze):
        t = taglia(s, inizio, fine)
        t = ricampiona_serie(t, regola, "media" if v["codice"].startswith("macro:") else "ultimo")
        tagliate.append(t)
    nota = ""
    if conf.get("tipo") == "dispersione":
        if len(voci) != 2:
            return {"tracce": [], "nota": "La dispersione confronta esattamente due serie.", "periodo": periodo}
        a, b = tagliate
        comuni = a.index.intersection(b.index)
        if len(comuni) < 3:
            return {"tracce": [], "nota": "Le due serie hanno troppo pochi giorni in comune.", "periodo": periodo}
        x, y = a.loc[comuni], b.loc[comuni]
        corr = float(np.corrcoef(x, y)[0, 1]) if x.std() > 0 and y.std() > 0 else None
        return {"tracce": [], "dispersione": {"x": x.to_numpy(), "y": y.to_numpy(), "date": comuni,
                                               "nome_x": nomi.get(voci[0]["codice"], voci[0]["codice"]),
                                               "nome_y": nomi.get(voci[1]["codice"], voci[1]["codice"]),
                                               "correlazione": corr},
                "nota": _nota_correlazione(corr), "periodo": periodo}
    tracce = []
    for v, t in zip(voci, tagliate):
        if len(t) == 0:
            continue
        valori = t
        if scala == "base100":
            primo_valore = t.iloc[0]
            if primo_valore == 0 or v["codice"].startswith(("rend:", "perdita:")):
                nota = "Le serie in percentuale non si possono far partire da 100: restano come sono."
            else:
                valori = t / primo_valore * 100
        tracce.append({"codice": v["codice"], "nome": nomi.get(v["codice"], v["codice"]),
                       "date": t.index, "valori": valori.to_numpy(dtype=float),
                       "asse": v.get("asse") or "sinistra"})
    if scala == "log" and any((tr["valori"] <= 0).any() for tr in tracce):
        nota = "La scala logaritmica non accetta valori negativi o zero: uso la scala normale."
    return {"tracce": tracce, "nota": nota, "periodo": periodo}


def _nota_correlazione(c: float | None) -> str:
    if c is None:
        return ""
    forza = "forte" if abs(c) >= 0.7 else "moderato" if abs(c) >= 0.4 else "debole"
    verso = "nella stessa direzione" if c > 0 else "in direzioni opposte"
    return (f"Correlazione {c:+.2f}".replace(".", ",") +
            f": legame {forza}, tendono a muoversi {verso}." if abs(c) >= 0.2 else
            f"Correlazione {c:+.2f}".replace(".", ",") + ": quasi nessun legame.")


def tabella_vista(vista: dict) -> pd.DataFrame:
    """Dati di un grafico personalizzato in forma di tabella (per l'esportazione CSV)."""
    if vista.get("dispersione"):
        d = vista["dispersione"]
        return pd.DataFrame({"Data": [x.date() for x in d["date"]], d["nome_x"]: d["x"], d["nome_y"]: d["y"]})
    colonne = {}
    for tr in vista.get("tracce", []):
        colonne[tr["nome"]] = pd.Series(tr["valori"], index=tr["date"])
    if not colonne:
        return pd.DataFrame()
    df = pd.DataFrame(colonne)
    df.index = [d.date() for d in df.index]
    df.index.name = "Data"
    return df.reset_index()


def stop_storico(serie: pd.Series, stop_pct: float) -> dict | None:
    """Quante volte, comprando in un giorno qualsiasi dell'ultimo storico, lo stop sarebbe scattato
    entro un anno. None se lo storico è troppo corto."""
    from .backtest import frequenza_stop

    s = indicatori.pulisci(serie)
    if len(s) < GIORNI_ANNO + 30:
        return None
    try:
        return frequenza_stop(s, stop_pct, GIORNI_ANNO, segue_il_prezzo=True)
    except ValueError:
        return None


"""Contesto macroeconomico da fonti ufficiali: BCE (senza chiave) e FRED (chiave gratuita).

Le serie vengono scaricate solo su richiesta e salvate nel database locale.
Da qui si ricavano anche i cambi (per convertire in euro) e il tasso privo di
rischio usato negli indicatori di rendimento corretto per il rischio.
"""

from __future__ import annotations

from datetime import date

import pandas as pd

from . import db
from .fonti import bce, fred
from .fonti.http import ErroreFonte
from .formati import art

TASSO_PRIVO_RISCHIO_PREDEFINITO = 2.0  # % annuo, usato solo se mancano sia l'€STR sia un valore impostato

INDICATORI = [
    {
        "codice": "BCE_DFR",
        "nome": "Tasso BCE sui depositi",
        "gruppo": "Area euro",
        "unita": "%",
        "fonte": "bce",
        "alternative": [("FM", "B.U2.EUR.4F.KR.DFR.LEV"), ("FM", "D.U2.EUR.4F.KR.DFR.LEV")],
        "inizio": "1999-01-01",
        "gradini": True,
        "spiegazione": "Il tasso di riferimento della politica monetaria della BCE: orienta i tassi di conti deposito, mutui e obbligazioni.",
    },
    {
        "codice": "BCE_ESTR",
        "nome": "€STR (tasso overnight)",
        "gruppo": "Area euro",
        "unita": "%",
        "fonte": "bce",
        "alternative": [("EST", "B.EU000A2X2A25.WT")],
        "inizio": "2019-10-01",
        "spiegazione": "Tasso a cui le banche si prestano denaro per un giorno: qui è usato come rendimento «privo di rischio».",
    },
    {
        "codice": "BCE_EURIBOR3M",
        "nome": "Euribor 3 mesi",
        "gruppo": "Area euro",
        "unita": "%",
        "fonte": "bce",
        "alternative": [("FM", "M.U2.EUR.RT.MM.EURIBOR3MD_.HSTA")],
        "inizio": "1999-01-01",
        "spiegazione": "Tasso interbancario a tre mesi: è il riferimento di molti mutui a tasso variabile.",
    },
    {
        "codice": "BCE_HICP",
        "nome": "Inflazione area euro (annua)",
        "gruppo": "Area euro",
        "unita": "%",
        "fonte": "bce",
        "alternative": [("HICP", "M.U2.N.000000.4D0.ANR"), ("ICP", "M.U2.N.000000.4.ANR")],
        "inizio": "1999-01-01",
        "spiegazione": "Variazione dei prezzi al consumo rispetto a un anno prima. L'obiettivo della BCE è il 2%.",
    },
    {
        "codice": "BCE_REND10",
        "nome": "Rendimento 10 anni area euro (AAA)",
        "gruppo": "Area euro",
        "unita": "%",
        "fonte": "bce",
        "alternative": [("YC", "B.U2.EUR.4F.G_N_A.SV_C_YM.SR_10Y")],
        "inizio": "2004-09-01",
        "spiegazione": "Rendimento dei titoli di Stato a 10 anni dei Paesi dell'area euro con rating AAA.",
    },
    {
        "codice": "BCE_BTP10",
        "nome": "Rendimento BTP 10 anni",
        "gruppo": "Area euro",
        "unita": "%",
        "fonte": "bce",
        "alternative": [("IRS", "M.IT.L.L40.CI.0000.EUR.N.Z")],
        "inizio": "1999-01-01",
        "spiegazione": "Rendimento dei titoli di Stato italiani a lungo termine (media mensile).",
    },
    {
        "codice": "FRED_FEDFUNDS",
        "nome": "Tasso Fed (effettivo)",
        "gruppo": "Stati Uniti",
        "unita": "%",
        "fonte": "fred",
        "serie": "DFF",
        "inizio": "1999-01-01",
        "spiegazione": "Tasso di riferimento della banca centrale statunitense.",
    },
    {
        "codice": "FRED_UST10",
        "nome": "Rendimento Treasury 10 anni",
        "gruppo": "Stati Uniti",
        "unita": "%",
        "fonte": "fred",
        "serie": "DGS10",
        "inizio": "1999-01-01",
        "spiegazione": "Rendimento dei titoli di Stato USA a 10 anni.",
    },
    {
        "codice": "FRED_UST2",
        "nome": "Rendimento Treasury 2 anni",
        "gruppo": "Stati Uniti",
        "unita": "%",
        "fonte": "fred",
        "serie": "DGS2",
        "inizio": "1999-01-01",
        "spiegazione": "Rendimento dei titoli di Stato USA a 2 anni.",
    },
    {
        "codice": "FRED_CPI",
        "nome": "Inflazione USA (annua)",
        "gruppo": "Stati Uniti",
        "unita": "%",
        "fonte": "fred",
        "serie": "CPIAUCSL",
        "unita_fred": "pc1",
        "inizio": "1999-01-01",
        "spiegazione": "Variazione dei prezzi al consumo USA rispetto a un anno prima.",
    },
    {
        "codice": "FRED_DISOCC",
        "nome": "Disoccupazione USA",
        "gruppo": "Stati Uniti",
        "unita": "%",
        "fonte": "fred",
        "serie": "UNRATE",
        "inizio": "1999-01-01",
        "spiegazione": "Quota di forza lavoro senza impiego negli Stati Uniti.",
    },
]
_PER_CODICE = {i["codice"]: i for i in INDICATORI}


def codice_cambio(valuta: str) -> str:
    return f"FX_{valuta.upper()}"


def _indicatore_cambio(valuta: str) -> dict:
    v = valuta.upper()
    return {
        "codice": codice_cambio(v),
        "nome": f"Cambio EUR/{v}",
        "gruppo": "Cambi",
        "unita": v,
        "fonte": "bce",
        "alternative": [("EXR", f"D.{v}.EUR.SP00.A")],
        "inizio": "1999-01-01",
        "spiegazione": f"Quante unità di {v} servono per comprare un euro (cambio di riferimento BCE).",
    }


def indicatore(codice: str) -> dict | None:
    if codice in _PER_CODICE:
        return _PER_CODICE[codice]
    if codice.startswith("FX_") and len(codice) == 6:
        return _indicatore_cambio(codice[3:])
    return None


def valute_in_uso(percorso=None) -> list[str]:
    """Valute diverse dall'euro presenti tra posizioni e strumenti, più il dollaro."""
    valute = {"USD"}
    for v in db.carica_posizioni(percorso)["valuta"].tolist():
        valute.add(db.normalizza_valuta(v))
    for v in db.carica_strumenti(percorso)["valuta"].tolist():
        valute.add(db.normalizza_valuta(v))
    valute.discard("EUR")
    return sorted(valute)


# --------------------------------------------------------------- download

def _scarica(ind: dict, percorso) -> tuple[pd.Series, str]:
    if ind["fonte"] == "bce":
        return bce.scarica_prima_disponibile(ind["alternative"], inizio=ind.get("inizio"))
    chiave = db.leggi_impostazione("fred_key", "", percorso)
    serie = fred.scarica_serie(ind["serie"], chiave, ind.get("unita_fred", "lin"), ind.get("inizio"))
    return serie, ind["serie"]


def aggiorna(percorso=None, solo: list[str] | None = None) -> list[dict]:
    """Scarica e salva gli indicatori. Ogni indicatore è indipendente dagli altri."""
    elenco = list(INDICATORI) + [_indicatore_cambio(v) for v in valute_in_uso(percorso)]
    if solo is not None:
        elenco = [i for i in elenco if i["codice"] in solo]
    ha_fred = bool(db.leggi_impostazione("fred_key", "", percorso))
    esiti = []
    for ind in elenco:
        if ind["fonte"] == "fred" and not ha_fred:
            esiti.append({"codice": ind["codice"], "nome": ind["nome"], "stato": "saltato",
                          "dettaglio": "chiave FRED non impostata"})
            continue
        try:
            serie, origine = _scarica(ind, percorso)
            n = db.salva_serie_macro(ind["codice"], serie, percorso)
            esiti.append({"codice": ind["codice"], "nome": ind["nome"], "stato": "ok",
                          "dettaglio": f"{n} osservazioni ({origine})"})
        except ErroreFonte as e:
            esiti.append({"codice": ind["codice"], "nome": ind["nome"], "stato": "errore", "dettaglio": str(e)})
    db.scrivi_impostazione("macro_aggiornato", db.adesso(), percorso)
    return esiti


# ----------------------------------------------------------------- lettura

def serie(codice: str, percorso=None) -> pd.Series:
    return db.carica_serie_macro(codice, percorso)


def _valore_al(s: pd.Series, giorno: pd.Timestamp) -> float | None:
    if len(s) == 0 or giorno < s.index[0]:
        return None
    v = s.asof(giorno)
    return None if pd.isna(v) else float(v)


def punto(codice: str, percorso=None, oggi: date | None = None) -> dict | None:
    """Ultimo valore di un indicatore e confronto con dodici mesi prima."""
    ind = indicatore(codice)
    s = serie(codice, percorso)
    if ind is None or len(s) == 0:
        return None
    ultimo_giorno = s.index[-1]
    riferimento = pd.Timestamp(oggi or date.today()) if ind.get("gradini") else ultimo_giorno
    riferimento = max(riferimento, ultimo_giorno)
    valore = float(s.iloc[-1])
    un_anno_fa = _valore_al(s, riferimento - pd.DateOffset(years=1))
    return {
        "codice": codice,
        "nome": ind["nome"],
        "gruppo": ind["gruppo"],
        "unita": ind["unita"],
        "spiegazione": ind["spiegazione"],
        "valore": valore,
        "data": ultimo_giorno.date(),
        "un_anno_fa": un_anno_fa,
        "variazione_12m": None if un_anno_fa is None else valore - un_anno_fa,
    }


def quadro(percorso=None, oggi: date | None = None) -> list[dict]:
    """Tutti gli indicatori disponibili nella cache, nell'ordine di presentazione."""
    presenti = set(db.codici_macro(percorso))
    codici = [i["codice"] for i in INDICATORI if i["codice"] in presenti]
    codici += sorted(c for c in presenti if c.startswith("FX_"))
    return [p for p in (punto(c, percorso, oggi) for c in codici) if p is not None]


def _n(x: float, decimali: int = 2) -> str:
    return f"{x:.{decimali}f}".replace(".", ",")


def lettura(percorso=None, oggi: date | None = None) -> list[str]:
    """Frasi descrittive ricavate dagli indicatori. Nessuna previsione."""
    p = {x["codice"]: x for x in quadro(percorso, oggi)}
    frasi: list[str] = []

    hicp, dfr = p.get("BCE_HICP"), p.get("BCE_DFR")
    if hicp:
        v = hicp["valore"]
        posizione = "vicina all'" if abs(v - 2) <= 0.3 else ("sopra l'" if v > 2 else "sotto l'")
        frasi.append(
            f"L'inflazione dell'area euro è {art('al', _n(v, 1) + '%')} annuo ({hicp['data']:%m/%Y}), {posizione}obiettivo BCE del 2%."
        )
    if dfr:
        testo = f"Il tasso BCE sui depositi è {art('al', _n(dfr['valore']) + '%')}"
        if dfr["variazione_12m"] is not None:
            d = dfr["variazione_12m"]
            if abs(d) < 0.005:
                testo += ", invariato rispetto a dodici mesi fa"
            else:
                testo += f", {_n(abs(d))} punti {'sopra' if d > 0 else 'sotto'} il livello di dodici mesi fa"
        frasi.append(testo + ".")
    if hicp and dfr:
        reale = dfr["valore"] - hicp["valore"]
        frasi.append(
            f"Il tasso reale (tasso BCE meno inflazione) è circa {_n(reale, 1)}%: "
            + ("la liquidità remunerata al tasso ufficiale tiene il passo dell'inflazione."
               if reale >= 0 else "la liquidità remunerata al tasso ufficiale perde potere d'acquisto.")
        )
    lungo, breve = p.get("BCE_REND10"), p.get("BCE_ESTR") or dfr
    if lungo and breve:
        pendenza = lungo["valore"] - breve["valore"]
        forma = "inclinata verso l'alto (il lungo termine rende più del breve)" if pendenza > 0.1 else (
            "invertita (il breve termine rende più del lungo)" if pendenza < -0.1 else "piatta")
        frasi.append(
            f"La curva dei rendimenti dell'area euro è {forma}: 10 anni {art('al', _n(lungo['valore']) + '%')}, "
            f"breve termine {art('al', _n(breve['valore']) + '%')}."
        )
    btp = p.get("BCE_BTP10")
    if btp and lungo:
        spread = (btp["valore"] - lungo["valore"]) * 100
        frasi.append(
            f"Il BTP a 10 anni rende {art('il', _n(btp['valore']) + '%')} (media di {btp['data']:%m/%Y}), circa "
            f"{spread:.0f} punti base sopra il riferimento AAA dell'area euro: è il premio richiesto per il rischio Italia."
        )
    usd = p.get("FX_USD")
    if usd:
        testo = f"Un euro vale {_n(usd['valore'], 4)} dollari"
        if usd["un_anno_fa"]:
            var = usd["valore"] / usd["un_anno_fa"] - 1
            if abs(var) >= 0.005:
                testo += (
                    f"; in dodici mesi l'euro si è {'rafforzato' if var > 0 else 'indebolito'} {art('del', _n(abs(var) * 100, 1) + '%')}, "
                    f"il che ha {'ridotto' if var > 0 else 'aumentato'} il valore in euro degli investimenti in dollari"
                )
        frasi.append(testo + ".")
    fed, cpi = p.get("FRED_FEDFUNDS"), p.get("FRED_CPI")
    if fed:
        frasi.append(f"Negli Stati Uniti il tasso della Fed è {art('al', _n(fed['valore']) + '%')}"
                     + (f" e l'inflazione {art('al', _n(cpi['valore'], 1) + '%')} annuo." if cpi else "."))
    u10, u2 = p.get("FRED_UST10"), p.get("FRED_UST2")
    if u10 and u2:
        pendenza = u10["valore"] - u2["valore"]
        frasi.append(
            f"Curva USA: 10 anni {art('al', _n(u10['valore']) + '%')}, 2 anni {art('al', _n(u2['valore']) + '%')} "
            f"({'positiva' if pendenza >= 0 else 'invertita'}, differenza {_n(pendenza)} punti)."
        )
    return frasi


def aggiornato_il(percorso=None) -> str | None:
    return db.leggi_impostazione("macro_aggiornato", None, percorso)


# ------------------------------------------------------------------- cambi

def serie_cambio(valuta: str, percorso=None) -> pd.Series:
    """Unità di valuta per un euro (cambio di riferimento BCE)."""
    return serie(codice_cambio(valuta), percorso)


def cambio(valuta: str, percorso=None) -> float | None:
    """Ultimo cambio disponibile: unità di valuta per un euro. 1 per l'euro."""
    v = db.normalizza_valuta(valuta)
    if v == "EUR":
        return 1.0
    s = serie_cambio(v, percorso)
    if len(s) == 0:
        return None
    return float(s.iloc[-1])


def in_euro(prezzi: pd.Series, valuta: str, percorso=None) -> tuple[pd.Series, bool]:
    """Converte una serie di prezzi in euro. Ritorna (serie, convertita)."""
    v = db.normalizza_valuta(valuta)
    if v == "EUR":
        return prezzi, True
    fx = serie_cambio(v, percorso)
    if len(fx) == 0:
        return prezzi, False
    allineato = fx.reindex(prezzi.index.union(fx.index)).ffill().reindex(prezzi.index)
    convertita = (prezzi / allineato).dropna()
    if len(convertita) < 2:
        return prezzi, False
    convertita.name = prezzi.name
    return convertita, True


# ---------------------------------------------------- tasso privo di rischio

def tasso_privo_rischio(percorso=None) -> tuple[float, str]:
    """Tasso annuo (frazione) e descrizione della sua origine."""
    manuale = db.leggi_impostazione("tasso_privo_rischio_pct", None, percorso)
    if manuale is not None:
        try:
            return float(str(manuale).replace(",", ".")) / 100, "valore impostato da te"
        except ValueError:
            pass
    s = serie("BCE_ESTR", percorso)
    if len(s):
        return float(s.iloc[-1]) / 100, f"€STR del {s.index[-1]:%d/%m/%Y} (BCE)"
    return TASSO_PRIVO_RISCHIO_PREDEFINITO / 100, "valore predefinito (scarica i dati BCE per usare l'€STR)"

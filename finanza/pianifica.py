"""Pianifica (tappa 7): collega simulazione, piano di accumulo, dimensionamento e prove dello stop
ai dati dell'app (portafoglio, strumenti salvati, cambi BCE, inflazione).

Tutto qui è calcolo su dati passati o su ipotesi scelte dall'utente: scenari, non previsioni."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import backtest, db, dimensionamento, indicatori, macro, operazioni
from . import simulazione as sim
from .formati import importo

PORTAFOGLIO = "__portafoglio__"
GIORNI_ANNO_BORSA = 252
GIORNI_MINIMI = 60
ANNI_MINIMI_PASSATO = 3          # sotto, il rendimento «come nel passato» non è credibile
RENDIMENTO_MASSIMO_PASSATO = 0.12  # tetto (±12% annuo) al rendimento preso dal passato
# ipotesi prudenti di rendimento annuo nominale per tipo di strumento (% annuo)
RENDIMENTI_PRUDENTI = {"Azioni": 5.0, "ETF e fondi": 5.0, "Obbligazioni": 2.5, "Materie prime": 3.5,
                       "Cripto": 0.0, "Altro": 4.0}   # cripto: nessuna ipotesi credibile, la sceglie l'utente
# oscillazioni annue tipiche, usate solo quando lo strumento ha meno di un anno di prezzi
OSCILLAZIONI_TIPICHE = {"Azioni": 0.30, "ETF e fondi": 0.16, "Obbligazioni": 0.06, "Materie prime": 0.18,
                        "Cripto": 0.70, "Altro": 0.20}


def _categoria(chiave: str | None, percorso=None) -> str:
    if not chiave or chiave == PORTAFOGLIO:
        return "ETF e fondi"
    info = db.strumento(chiave, percorso) or {}
    return operazioni.categoria(info.get("tipo"), info.get("nome"), chiave)
ALIQUOTA = 0.26
BOLLO = 0.002
INFLAZIONE_PREDEFINITA = 2.0  # % annuo se manca il dato BCE


@dataclass
class Storico:
    chiave: str
    nome: str
    rendimenti: np.ndarray  # logaritmici giornalieri, in euro
    dal: pd.Timestamp
    al: pd.Timestamp
    in_euro: bool           # False se mancava il cambio per convertire
    gaussiano: bool = False  # dati settimanali o mensili: rendimenti giornalieri ricostruiti (media e oscillazione)


def fonti(percorso=None) -> list[tuple[str, str]]:
    """Su cosa si può simulare: il portafoglio (se ha abbastanza storia) e gli strumenti salvati."""
    esito = []
    s = operazioni.serie_valore(percorso)
    if len(s) > GIORNI_MINIMI and (s["valore"] > 0).sum() > GIORNI_MINIMI:
        esito.append((PORTAFOGLIO, "Il tuo portafoglio (com'è andato finora)"))
    for r in db.carica_strumenti(percorso).to_dict("records"):
        if (r.get("giorni") or 0) > GIORNI_MINIMI:
            nome = f"{r['ticker']} · {r['nome']}" if r.get("nome") else r["ticker"]
            esito.append((r["ticker"], nome))
    return esito


def storico(chiave: str, percorso=None) -> Storico:
    """Rendimenti giornalieri in euro del portafoglio o di uno strumento."""
    if chiave == PORTAFOGLIO:
        s = operazioni.serie_valore(percorso)
        s = s[s["valore"] > 0]["indice"]
        nome, in_euro = "il tuo portafoglio", True
    else:
        prezzi = db.carica_prezzi(chiave, percorso)
        prezzi = prezzi[prezzi > 0]
        valuta = operazioni.valuta_titolo(chiave, percorso)
        s, in_euro = macro.in_euro(prezzi, valuta, percorso) if valuta != "EUR" else (prezzi, True)
        nome = chiave
    s = s.dropna()
    s = s[s > 0]
    # la simulazione ragiona in giorni di borsa (252 l'anno): le serie con un'altra frequenza si riportano lì
    f = indicatori.osservazioni_per_anno(s) if len(s) >= 3 else float(GIORNI_ANNO_BORSA)
    gaussiano = False
    if f > 262:
        # cripto, 7 giorni su 7: si tengono i giorni feriali; il movimento del fine settimana finisce nel lunedì
        s = s.reindex(pd.bdate_range(s.index[0], s.index[-1])).ffill().dropna()
    if f < 200:
        # dati settimanali o mensili: rendimenti giornalieri con la stessa media e la stessa oscillazione annua
        # (allargare a giorni con valori ripetuti creerebbe giorni fermi e salti finti)
        rp = np.log(s / s.shift(1)).dropna().to_numpy()
        rp = rp[np.isfinite(rp)]
        if len(rp) < 24:
            raise ValueError(f"Servono più prezzi per simulare {nome}: ci sono solo {len(rp) + 1} quotazioni.")
        mu, sigma = float(rp.mean() * f), float(rp.std(ddof=1) * math.sqrt(f))
        n = max(GIORNI_MINIMI + 1, round(indicatori._anni_di_calendario(s) * GIORNI_ANNO_BORSA))
        z = np.random.default_rng(7).standard_normal(n)
        z = (z - z.mean()) / z.std(ddof=1)
        r = mu / GIORNI_ANNO_BORSA + z * sigma / math.sqrt(GIORNI_ANNO_BORSA)
        gaussiano = True
    else:
        r = np.log(s / s.shift(1)).dropna().to_numpy()
        r = r[np.isfinite(r)]
    if len(r) < GIORNI_MINIMI:
        raise ValueError(f"Servono almeno {GIORNI_MINIMI} giorni di prezzi per simulare {nome}.")
    return Storico(chiave, nome, r, s.index[0], s.index[-1], in_euro, gaussiano)


def inflazione_attuale(percorso=None) -> tuple[float, str]:
    """Ultima inflazione annua dell'area euro (BCE) o il 2% se manca."""
    p = macro.punto("BCE_HICP", percorso)
    if p:
        return float(p["valore"]), f"inflazione BCE di {p['data']:%m/%Y}"
    return INFLAZIONE_PREDEFINITA, "2% (obiettivo BCE: manca il dato aggiornato)"


def rendimento_prudente(chiave: str | None, percorso=None) -> tuple[float, str]:
    """Rendimento annuo prudente (%) da proporre per lo strumento o per il portafoglio, con la spiegazione."""
    if not chiave:
        return 5.0, "ipotesi prudente per un ETF azionario mondiale"
    if chiave == PORTAFOGLIO:
        pos = operazioni.valuta(percorso).posizioni
        pos = pos[pos["valore_eur"].notna()] if len(pos) else pos
        if len(pos) == 0 or pos["valore_eur"].sum() <= 0:
            return 5.0, "ipotesi prudente per un ETF azionario mondiale"
        pesi = pos["valore_eur"] / pos["valore_eur"].sum()
        r = float(sum(w * RENDIMENTI_PRUDENTI.get(c, 4.0) for w, c in zip(pesi, pos["categoria"])))
        return round(r, 1), "ipotesi prudente pesata sui tipi di titoli che hai"
    info = db.strumento(chiave, percorso) or {}
    cat = operazioni.categoria(info.get("tipo"), info.get("nome"))
    return RENDIMENTI_PRUDENTI.get(cat, 4.0), f"ipotesi prudente per {cat.lower()}" if cat != "Altro" else \
        "ipotesi prudente"


def netto_stimato(valore: float, versato: float, anni: float, iniziale: float | None = None) -> float:
    """Valore dopo le tasse (26% sul guadagno, aliquota di azioni ed ETF) e il bollo (0,2% l'anno sul valore
    medio, che va dal capitale iniziale al valore finale): una stima semplice."""
    guadagno = max(valore - versato, 0.0)
    partenza = versato if iniziale is None else iniziale
    bollo = BOLLO * anni * (valore + partenza) / 2
    return valore - ALIQUOTA * guadagno - bollo


def simula(chiave: str, capitale: float, versamento: float, anni: int, casualita: float = 1.0,
           rendimento_annuo: float | None = None, obiettivo: float | None = None,
           inflazione_pct: float | None = None, n_percorsi: int = 5000, percorso=None, seme: int = 42) -> dict:
    """Ventaglio di scenari futuri per capitale iniziale + versamento mensile."""
    if capitale < 0 or versamento < 0:
        raise ValueError("Capitale e versamento non possono essere negativi.")
    if capitale == 0 and versamento == 0:
        raise ValueError("Indica un capitale iniziale o un versamento mensile.")
    st = storico(chiave, percorso)
    limitato = False
    if rendimento_annuo is None:   # «come nel passato»: solo con abbastanza storia, e con un tetto
        anni_storia = (st.al - st.dal).days / 365.25
        if anni_storia < ANNI_MINIMI_PASSATO:
            raise ValueError(f"Per usare il rendimento del passato servono almeno {ANNI_MINIMI_PASSATO} anni di "
                             f"prezzi ({st.nome} ne ha " + f"{anni_storia:.1f}".replace(".", ",") +
                             "): usa il rendimento prudente.")
        passato = sim.statistiche_storiche(st.rendimenti)["rendimento_annuo"]
        if abs(passato) > RENDIMENTO_MASSIMO_PASSATO:
            rendimento_annuo = math.copysign(RENDIMENTO_MASSIMO_PASSATO, passato)
            limitato = True
    anni_storia = (st.al - st.dal).days / 365.25
    rendimenti, metodo, oscillazioni_tipiche = st.rendimenti, ("gaussiano" if st.gaussiano else "blocchi"), None
    if anni_storia < 1:
        # con meno di un anno di prezzi i «blocchi» del passato non sono rappresentativi (e spostano il risultato
        # lontano dal rendimento scelto): si usano le oscillazioni tipiche del tipo di strumento, centrate
        oscillazioni_tipiche = OSCILLAZIONI_TIPICHE.get(_categoria(chiave, percorso), 0.20)
        rng = np.random.default_rng(seme)
        rendimenti = rng.standard_normal(252 * 10) * oscillazioni_tipiche / math.sqrt(252)
        metodo = "gaussiano"
    parametri = sim.Parametri(anni=anni, n_percorsi=n_percorsi, casualita=casualita,
                              rendimento_annuo=rendimento_annuo, seed=seme, metodo=metodo)
    ris = sim.simula(rendimenti, parametri)
    stat = ris.statistiche(capitale, versamento, obiettivo)
    ventaglio = ris.ventaglio(capitale, versamento)
    inizio = pd.Timestamp.today().normalize() + pd.offsets.MonthBegin(1)
    ventaglio.index = pd.date_range(inizio, periods=len(ventaglio), freq="MS")
    frasi = sim.descrizione(stat)
    inflazione = inflazione_pct if inflazione_pct is not None else inflazione_attuale(percorso)[0]
    fattore = (1 + inflazione / 100) ** anni
    frasi.append(f"Con un'inflazione del {inflazione:.1f}% annuo".replace(".", ",")
                 + f", la mediana equivale a circa {importo(stat['mediana'] / fattore, 'EUR', 0)} di oggi.")
    necessari = {}
    if obiettivo and obiettivo > 0:
        for p in (0.5, 0.75, 0.9):
            necessari[p] = ris.versamento_necessario(capitale, obiettivo, p)
    storico_stat = sim.statistiche_storiche(st.rendimenti)
    if oscillazioni_tipiche is not None:
        frasi.insert(0, f"{st.nome} ha meno di un anno di prezzi: per le oscillazioni uso quelle tipiche di "
                        f"{_categoria(chiave, percorso).lower()} (circa {oscillazioni_tipiche * 100:.0f}% l'anno).")
    if st.gaussiano and oscillazioni_tipiche is None:
        frasi.insert(0, f"{st.nome} ha prezzi settimanali o mensili: gli scenari usano la sua oscillazione annua "
                        "con una distribuzione normale.")
    if limitato:
        passato_pct = f"{storico_stat['rendimento_annuo'] * 100:.1f}".replace(".", ",")
        if storico_stat["rendimento_annuo"] > 0:
            frasi.append(f"Il rendimento del passato ({passato_pct}% l'anno) è troppo alto per durare: negli "
                         "scenari l'ho limitato al 12% l'anno.")
        else:
            frasi.append(f"Il rendimento del passato ({passato_pct}% l'anno) è molto negativo: negli scenari l'ho "
                         "limitato a −12% l'anno.")
    netto = netto_stimato(stat["mediana"], stat["versato"], anni, iniziale=capitale)
    return {"statistiche": stat, "ventaglio": ventaglio, "frasi": frasi, "necessari": necessari,
            "storico": storico_stat, "fonte": st, "inflazione": inflazione, "fattore_inflazione": fattore,
            "rendimento_usato": ris.rendimento_annuo_usato, "volatilita_usata": ris.volatilita_annua_usata,
            "limitato": limitato, "mediana_netta": netto}


# ----------------------------------------------------------- piano di accumulo

def _mensile(rendimento_annuo_pct: float) -> float:
    return (1 + rendimento_annuo_pct / 100) ** (1 / 12) - 1


def valore_finale(capitale: float, versamento: float, anni: float, rendimento_annuo_pct: float) -> float:
    """Valore dopo «anni» con versamenti a inizio mese e rendimento costante (nessuna oscillazione)."""
    n, m = round(anni * 12), _mensile(rendimento_annuo_pct)
    if abs(m) < 1e-12:
        return capitale + versamento * n
    crescita = (1 + m) ** n
    return capitale * crescita + versamento * (crescita - 1) / m * (1 + m)


def versamento_per_obiettivo(capitale: float, obiettivo: float, anni: float, rendimento_annuo_pct: float) -> float:
    """Versamento mensile costante per arrivare all'obiettivo con un rendimento costante."""
    if obiettivo <= 0 or anni <= 0:
        raise ValueError("Obiettivo e anni devono essere maggiori di zero.")
    n, m = round(anni * 12), _mensile(rendimento_annuo_pct)
    resto = obiettivo - (capitale * (1 + m) ** n if abs(m) > 1e-12 else capitale)
    if resto <= 0:
        return 0.0
    fattore = n if abs(m) < 1e-12 else ((1 + m) ** n - 1) / m * (1 + m)
    return resto / fattore


def anni_per_obiettivo(capitale: float, versamento: float, obiettivo: float, rendimento_annuo_pct: float,
                       massimo: int = 80) -> float | None:
    """Quanti anni servono (None se non ci si arriva entro «massimo» anni)."""
    if valore_finale(capitale, versamento, 0, rendimento_annuo_pct) >= obiettivo:
        return 0.0
    for mesi in range(1, massimo * 12 + 1):
        if valore_finale(capitale, versamento, mesi / 12, rendimento_annuo_pct) >= obiettivo:
            return mesi / 12
    return None


def tabella_piano(capitale: float, versamento: float, anni: int, rendimento_annuo_pct: float) -> pd.DataFrame:
    """Anno per anno: versato e valore con rendimento costante."""
    righe = []
    for a in range(0, anni + 1):
        v = valore_finale(capitale, versamento, a, rendimento_annuo_pct)
        versato = capitale + versamento * 12 * a
        righe.append({"anno": a, "versato": versato, "valore": v, "guadagno": v - versato})
    return pd.DataFrame(righe)


def subito_o_a_rate(chiave: str, mesi: int = 12, percorso=None) -> dict:
    """Nella storia di uno strumento: investire tutto subito o in «mesi» rate uguali."""
    if chiave == PORTAFOGLIO:
        s = operazioni.serie_valore(percorso)
        serie = s[s["valore"] > 0]["indice"]
    else:
        serie = db.carica_prezzi(chiave, percorso)
    return backtest.pac_contro_unico(serie[serie > 0], mesi)


# ------------------------------------------------------------- quante azioni

# conti del Bilancio che sono conti di un broker: la loro liquidità è capitale destinato a investire
BROKER = ("TRADE REPUBLIC", "SCALABLE", "DEGIRO", "DIRECTA", "INTERACTIVE BROKERS", "XTB", "TRADING 212", "BUX")


def suggerimenti_acquisto(ticker: str | None, percorso=None) -> dict:
    """Valori di partenza, tutti in euro: capitale = valore dei titoli (la liquidità sui conti del broker è a parte:
    si aggiunge solo se lo scegli, perché lì spesso c'è anche il fondo per le emergenze),
    prezzo = ultima chiusura convertita in euro col cambio BCE, stop = quello del titolo."""
    v = operazioni.valuta(percorso)
    capitale = v.totali["valore"] or 0.0
    liquidita = 0.0
    try:
        import re

        from . import bilancio
        saldi = bilancio.saldi(percorso)
        if len(saldi):
            testo = (saldi["nome"].fillna("") + " " + saldi["istituto"].fillna("")).str.upper()
            schema = re.compile(r"\b(" + "|".join(re.escape(b) for b in BROKER) + r")\b")
            broker = testo.apply(lambda t: bool(schema.search(t)))
            liquidita = float(saldi.loc[broker & ~saldi["demo"].astype(bool), "saldo"].sum())
    except Exception:  # noqa: BLE001 - senza Bilancio si usa solo il valore dei titoli
        liquidita = 0.0
    prezzo, prezzo_originale, stop, valuta = None, None, db.STOP_PREDEFINITO, "EUR"
    if ticker:
        p = db.carica_prezzi(ticker, percorso)
        p = p[p > 0]
        prezzo_originale = float(p.iloc[-1]) if len(p) else None
        pos = v.posizioni.set_index("ticker")
        valuta = operazioni.valuta_quotazione(ticker, db.strumento(ticker, percorso), "EUR")
        if ticker in pos.index:
            valuta = pos.loc[ticker, "valuta"]
            if pos.loc[ticker, "stop_pct"]:
                stop = float(pos.loc[ticker, "stop_pct"])
        prezzo = prezzo_originale
        if prezzo_originale is not None and valuta != "EUR":
            fx = operazioni.Cambi(percorso).al(valuta)
            prezzo = prezzo_originale / fx if fx == fx else None
    return {"capitale": round(capitale, 2), "liquidita": round(max(liquidita, 0.0), 2), "prezzo": prezzo,
            "prezzo_originale": prezzo_originale, "stop_pct": stop, "valuta": valuta}


def quante_azioni(**k) -> dict:
    return dimensionamento.dimensiona(**k)


# --------------------------------------------------------------- prova dello stop

STOP_DA_PROVARE = (5.0, 10.0, 15.0, 20.0, 25.0)


def prova_stop(ticker: str, stop_scelto: float = 15.0, segue_il_prezzo: bool = True, orizzonte_giorni: int = 252,
               percorso=None) -> dict:
    """Confronto di più livelli di stop sulla storia dello strumento, più la curva per lo stop scelto."""
    serie = db.carica_prezzi(ticker, percorso)
    serie = serie[serie > 0]
    livelli = sorted(set(STOP_DA_PROVARE) | {float(stop_scelto)})
    tabella = []
    for livello in livelli:
        try:
            f = backtest.frequenza_stop(serie, livello, orizzonte_giorni, segue_il_prezzo)
        except ValueError as e:
            raise ValueError(f"{e} Servono più di {orizzonte_giorni + 30} giorni di prezzi.") from None
        r = backtest.regola_stop(serie, livello, segue_il_prezzo)
        tabella.append({"stop": livello, "scelto": livello == float(stop_scelto),
                        "prob_stop": f["probabilita_stop"], "giorni_allo_stop": f["giorni_mediani_allo_stop"],
                        "mediana_con": f["rendimento_mediano_con_stop"], "mediana_senza": f["rendimento_mediano_senza_stop"],
                        "peggiore_con": f["peggiore_con_stop"], "peggiore_senza": f["peggiore_senza_stop"],
                        "risalito_dopo": f["risalito_dopo"], "numero_stop": r["numero_stop"],
                        "finale_con": r["finale_con_stop"], "finale_tenere": r["finale_tenere"],
                        "calo_con": r["massimo_calo_con_stop"], "calo_tenere": r["massimo_calo_tenere"]})
    scelta = backtest.regola_stop(serie, float(stop_scelto), segue_il_prezzo)
    riga = next(t for t in tabella if t["scelto"])
    return {"tabella": pd.DataFrame(tabella), "curva": scelta["curva"], "tenere": scelta["tenere"],
            "uscite": scelta["uscite"], "periodo": scelta["periodo"], "frasi": frasi_stop(riga, orizzonte_giorni,
                                                                                           segue_il_prezzo)}


def _p(x) -> str:
    return "—" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x * 100:.0f}%"


def frasi_stop(r: dict, orizzonte: int, segue: bool) -> list[str]:
    tipo = "dal massimo raggiunto dopo l'acquisto" if segue else "dal prezzo d'acquisto"
    frasi = [
        f"Comprando in un giorno qualsiasi del passato, uno stop del {r['stop']:.0f}% {tipo} sarebbe scattato "
        f"nel {_p(r['prob_stop'])} dei casi entro {orizzonte // 21} mesi.",
        f"Risultato tipico a {orizzonte // 21} mesi: {_p(r['mediana_con'])} con lo stop, {_p(r['mediana_senza'])} "
        f"tenendo sempre; il caso peggiore: {_p(r['peggiore_con'])} con lo stop, {_p(r['peggiore_senza'])} senza.",
    ]
    if r["risalito_dopo"] is not None:
        frasi.append(f"Dopo essere scattato, sei mesi più tardi il prezzo era più alto nel {_p(r['risalito_dopo'])} "
                     "dei casi: lo stop limita le perdite ma a volte fa uscire prima di una risalita.")
    frasi.append(f"Applicando la regola a tutta la storia (vendi allo stop, ricompri dopo un mese): "
                 f"{_p(r['finale_con'])} contro {_p(r['finale_tenere'])} tenendo sempre; calo massimo "
                 f"{_p(r['calo_con'])} contro {_p(r['calo_tenere'])}; {r['numero_stop']} uscite.")
    return frasi

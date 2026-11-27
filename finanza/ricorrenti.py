"""Pagamenti ricorrenti, abbonamenti e promemoria del Bilancio (tappa 9).

- `trova`: dai movimenti importati riconosce le uscite che si ripetono a intervalli regolari
  (ogni mese, ogni 3 mesi, ogni anno…) con importi simili, e le propone come abbonamenti;
- `abbina_abbonamenti`: collega i pagamenti importati agli abbonamenti già inseriti e sposta in
  avanti la data del prossimo rinnovo, così l'avviso «rinnovo non registrato» sparisce da solo;
- `spese_grandi`, `da_controllare` e `giorni_da_ultimo_import`: i promemoria per la Panoramica.
"""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd

from . import bilancio as bil
from . import db
from .classifica import chiave
from .estratti import normalizza

# intervallo medio in giorni → frequenza, con la tolleranza ammessa
_FREQUENZE = (("settimanale", 7, 2), ("mensile", 30.4, 4), ("trimestrale", 91, 10), ("semestrale", 182, 15),
              ("annuale", 365, 20))
VARIAZIONE_MASSIMA = 0.20       # bollette: importi che cambiano più del 20% non sono un addebito fisso
VARIAZIONE_FISSI = 0.03         # tutto il resto: l'importo deve restare quasi uguale
CATEGORIE_VARIABILI = {"Bollette"}
CATEGORIE_ESCLUSE = {"Alimentari", "Ristoranti e bar", "Carburante"}   # spese ripetute ma non abbonamenti


def _uscite(percorso=None, oggi: date | None = None) -> pd.DataFrame:
    oggi = oggi or date.today()
    m = bil.movimenti(percorso, dal=oggi - timedelta(days=400), al=oggi)
    m = m[(m["tipo"] == "normale") & (m["importo_cent"] < 0) & (m["tipo_categoria"].fillna("") != "neutro")
          & ~m["demo"]].copy()
    m["chiave"] = [chiave(a or b) for a, b in zip(m["controparte"], m["descrizione"])]
    return m[m["chiave"] != ""]


def trova(percorso=None, oggi: date | None = None, ignorati: set[str] | None = None) -> list[dict]:
    """Uscite che si ripetono con regolarità e non sono ancora tra gli abbonamenti."""
    oggi = oggi or date.today()
    ignorati = {normalizza(x) for x in (ignorati or set())}
    m = _uscite(percorso, oggi)
    ab = bil.abbonamenti(percorso, tutti=True)
    gia = {chiave(n) for n in ab["nome"]} | {normalizza(n) for n in ab["nome"]}
    collegati = set(m["chiave"][m["abbonamento"].notna()]) if "abbonamento" in m else set()
    esito = []
    for k, g in m.groupby("chiave"):
        if k in ignorati or k in collegati or any(k == x or (x and x in k) for x in gia):
            continue
        g = g.sort_values("data")
        if len(g) < 3:
            continue
        giorni = pd.to_datetime(pd.Series(g["data"].tolist()))
        intervalli = giorni.diff().dt.days.dropna().to_numpy()
        medio = float(np.median(intervalli))
        frequenza = next((f for f, gg, tol in _FREQUENZE if abs(medio - gg) <= tol
                          and np.all(np.abs(intervalli - gg) <= tol * 2)), None)
        if frequenza is None:
            continue
        categoria = g["nome_categoria"].iloc[-1]
        if categoria in CATEGORIE_ESCLUSE:
            continue
        importi = -g["importo"].to_numpy()
        limite = VARIAZIONE_MASSIMA if categoria in CATEGORIE_VARIABILI else VARIAZIONE_FISSI
        if importi.mean() <= 0 or importi.std() / importi.mean() > limite:
            continue
        ultimo = g.iloc[-1]
        prossimo = bil._avanza(ultimo["data"], frequenza)
        if prossimo < oggi - timedelta(days=max(10, medio * 0.5)):
            continue                     # non si ripete più: probabilmente disdetto
        esito.append({"chiave": k, "nome": (ultimo["controparte"] or ultimo["descrizione"]).strip()[:60],
                      "importo": round(float(importi[-1]), 2), "frequenza": frequenza, "volte": int(len(g)),
                      "prossimo_rinnovo": prossimo, "conto": ultimo["conto"], "categoria": ultimo["categoria"],
                      "variabile": bool(importi.std() / importi.mean() > 0.03)})
    return sorted(esito, key=lambda x: -x["importo"] * bil.FREQUENZE[x["frequenza"]][1])   # dal più caro al mese


def aggiungi(proposta: dict, percorso=None) -> str:
    """Crea l'abbonamento dalla proposta e collega i pagamenti già importati."""
    codice = bil.salva_abbonamento({"nome": proposta["nome"], "importo": proposta["importo"],
                                    "frequenza": proposta["frequenza"], "prossimo_rinnovo": proposta["prossimo_rinnovo"],
                                    "conto": proposta["conto"], "categoria": proposta.get("categoria")}, percorso)
    m = _uscite(percorso)
    codici = m[m["chiave"] == proposta["chiave"]]["uuid"].tolist()
    with db.connessione(percorso) as c:
        c.executemany("UPDATE movimenti SET abbonamento = ? WHERE uuid = ?", [(codice, u) for u in codici])
    return codice


def abbina_abbonamenti(percorso=None, oggi: date | None = None) -> int:
    """Collega i pagamenti importati agli abbonamenti (stesso nome, importo simile, vicino al rinnovo) e porta
    avanti il prossimo rinnovo. Restituisce quanti pagamenti sono stati collegati."""
    oggi = oggi or date.today()
    m = _uscite(percorso, oggi)
    m = m[m["abbonamento"].isna()]
    collegati = 0
    for a in bil.abbonamenti(percorso).to_dict("records"):
        if a["demo"] or not a["prossimo_rinnovo"]:
            continue
        nome = chiave(a["nome"]) or normalizza(a["nome"])
        parole = [p for p in nome.split() if len(p) > 2][:2]
        if not parole:
            continue
        candidati = m[[all(p in normalizza(f"{x} {y}") for p in parole)
                       for x, y in zip(m["controparte"], m["descrizione"])]]
        candidati = candidati[abs(-candidati["importo"] - a["importo"]) <= max(1.0, a["importo"] * 0.15)]
        if a["conto"]:
            candidati = candidati[candidati["conto"] == a["conto"]]
        rinnovo = a["prossimo_rinnovo"]
        usati = []
        for r in candidati.sort_values("data").to_dict("records"):
            if r["data"] < rinnovo - timedelta(days=7):
                continue                 # pagamento di un periodo già registrato
            usati.append(r["uuid"])
            while rinnovo <= r["data"] + timedelta(days=7):
                rinnovo = bil._avanza(rinnovo, a["frequenza"])
        if usati:
            with db.connessione(percorso) as c:
                c.executemany("UPDATE movimenti SET abbonamento = ? WHERE uuid = ?", [(a["uuid"], u) for u in usati])
                c.execute("UPDATE abbonamenti SET prossimo_rinnovo = ?, modificato = ? WHERE uuid = ?",
                          (rinnovo.isoformat(), db.adesso(), a["uuid"]))
            collegati += len(usati)
            m = m[~m["uuid"].isin(usati)]
    return collegati


# ======================================================================= promemoria

def spese_grandi(soglia: float, giorni: int = 7, oggi: date | None = None, percorso=None) -> list[dict]:
    """Uscite pari o sopra la soglia negli ultimi giorni (trasferimenti e giroconti esclusi)."""
    if not soglia or soglia <= 0:
        return []
    oggi = oggi or date.today()
    m = bil.movimenti(percorso, dal=oggi - timedelta(days=giorni), al=oggi)
    m = m[(m["tipo"] == "normale") & (m["importo"] <= -soglia) & (m["tipo_categoria"].fillna("") != "neutro")
          & ~m["demo"]]
    return [{"giorno": r["data"], "importo": -r["importo"], "nome": r["controparte"] or r["descrizione"],
             "conto": r["nome_conto"]} for r in m.sort_values("data", ascending=False).to_dict("records")]


def da_controllare(percorso=None) -> int:
    with db.connessione(percorso) as c:
        return c.execute("SELECT COUNT(*) FROM movimenti m JOIN conti c ON c.uuid = m.conto WHERE m.eliminato IS NULL "
                         "AND m.tipo = 'normale' AND m.categoria IS NULL AND c.demo = 0").fetchone()[0]


def giorni_da_ultimo_import(oggi: date | None = None, percorso=None) -> int | None:
    from .importa_estratti import ultimo_import
    u = ultimo_import(percorso)
    return None if u is None else ((oggi or date.today()) - u).days


__all__ = ["abbina_abbonamenti", "aggiungi", "da_controllare", "giorni_da_ultimo_import", "spese_grandi", "trova"]


# ===================================================================== piano del mese

def importo_pac_mensile(oggi: date | None = None, percorso=None) -> float:
    """Quanto va in media ogni mese nei piani di accumulo (acquisti degli ultimi 3 mesi sui titoli col piano)."""
    from . import operazioni as ops
    oggi = oggi or date.today()
    pos = ops.valuta(percorso).posizioni
    if len(pos) == 0 or "piano" not in pos:
        return 0.0
    piani = set(pos[pos["piano"].astype(bool)]["ticker"])
    if not piani:
        return 0.0
    o = ops.elenco(percorso)
    o = o[o["ticker"].isin(piani) & (o["tipo"] == "acquisto")]
    o = o[pd.to_datetime(o["data"]).dt.date > oggi - timedelta(days=92)]
    if len(o) == 0:
        return 0.0
    valori = o["importo"].where(o["importo"].notna(), o["quantita"] * o["prezzo"])
    totale = float(pd.to_numeric(valori, errors="coerce").abs().sum())
    mesi = max(1, len({(d.year, d.month) for d in pd.to_datetime(o["data"])}))
    return totale / mesi


def piano_del_mese(oggi: date | None = None, percorso=None) -> dict:
    """Quanto entra, quanto se ne va in spese fisse e variabili e quanto avanza in un mese tipico (media dei
    3 mesi precedenti), con il semaforo del piano di accumulo per il mese in corso."""
    from . import operazioni as ops
    from .panoramica import stato_pac
    oggi = oggi or date.today()
    mesi = []
    a, m = oggi.year, oggi.month
    for k in range(1, 4):
        aa, mm = bil._mese_prima(a, m, k)
        r = bil.riepilogo(aa, mm, percorso)
        if r.movimenti:
            mesi.append(r)
    attuale = bil.riepilogo(a, m, percorso)
    esito = {"mesi_usati": len(mesi), "speso_finora": attuale.uscite, "entrato_finora": attuale.entrate,
             "entrate": 0.0, "fisse": 0.0, "variabili": 0.0, "disponibile": 0.0, "pac": 0.0, "semaforo": None,
             "testo_pac": ""}
    if not mesi:
        return esito
    entrate = float(np.mean([r.entrate for r in mesi]))
    uscite = float(np.mean([r.uscite for r in mesi]))
    fisse = bil.totale_abbonamenti(percorso)["al_mese"]
    variabili = max(0.0, uscite - fisse)
    disponibile = entrate - fisse - variabili
    esito.update(entrate=entrate, fisse=fisse, variabili=variabili, disponibile=disponibile)
    pac = importo_pac_mensile(oggi, percorso)
    esito["pac"] = pac
    if pac > 0:
        stato = stato_pac(ops.valuta(percorso), ops.elenco(percorso), oggi)
        if stato and stato["in_regola"]:
            esito["semaforo"], esito["testo_pac"] = "verde", "acquisto del mese fatto"
        elif disponibile >= pac:
            esito["semaforo"] = "giallo"
            esito["testo_pac"] = "acquisto del mese ancora da fare: in un mese tipico ti avanzano i soldi"
        else:
            esito["semaforo"] = "rosso"
            esito["testo_pac"] = ("il piano supera quello che ti avanza in un mese tipico: valuta se ridurlo "
                                  "o tagliare qualche spesa")
    return esito

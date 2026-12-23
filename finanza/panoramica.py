"""Panoramica: gli avvisi da guardare oggi, in ordine di importanza, e i titoli migliori e peggiori."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd

from . import db
from . import segnali as motore_segnali
from .operazioni import Valutazione

MASSIMO_AVVISI = 3
GIORNI_VECCHI = 5  # prezzi più vecchi di così (giorni di borsa) vanno aggiornati

# priorità: più è bassa, più l'avviso è importante
_PRIORITA = {"stop": 0, "personale": 1, "pac": 1, "vicino": 2, "abbonamento": 2, "spesa": 2, "segnale": 3,
             "controllare": 4, "estratti": 5, "vecchi": 4, "senza_prezzi": 5, "cambio": 6, "demo": 7}


def _nome(r) -> str:
    return f"{r['nome']} ({r['ticker']})" if r.get("nome") else r["ticker"]


def _e(x: float) -> str:
    from .formati import decimali_prezzo
    d = decimali_prezzo(x)
    return f"{x:,.{d}f}".replace(",", "X").replace(".", ",").replace("X", ".")


_CACHE_SEGNALI: dict[tuple, list] = {}


def _segnali_attivi(ticker: str) -> list | None:
    """Segnali accesi di un titolo, ricalcolati solo se cambiano i prezzi, il giorno o le impostazioni dei
    segnali (la Panoramica si aggiorna spesso, i prezzi una volta al giorno)."""
    try:
        chiave = (ticker, db.ultimo_giorno(ticker), date.today(), motore_segnali.orizzonte(),
                  tuple(sorted(motore_segnali.spenti())), str(db.percorso_db()))
    except Exception:  # noqa: BLE001 - senza chiave affidabile si ricalcola
        chiave = None
    if chiave is not None and chiave in _CACHE_SEGNALI:
        return _CACHE_SEGNALI[chiave]
    try:
        attivi = motore_segnali.analizza(ticker, incrocia=False)["attivi"]
    except Exception:  # noqa: BLE001 - un titolo senza storico non deve fermare gli avvisi
        return None
    # nella pagina iniziale solo i segnali con un vantaggio storico chiaro (molti casi, oltre il caso, ≥10 punti):
    # gli altri restano in Analisi, così «Da fare» non si riempie di segnali contrastanti
    # e solo se il passato va nel verso che il segnale promette (un «segnale d'acquisto» seguito di solito da
    # cali non è un invito a comprare)
    attivi = [a for a in attivi if (a.get("propri") or {}).get("utile")
              and np.sign((a.get("propri") or {}).get("vantaggio") or 0) == np.sign(a.get("direzione") or 0)]
    if chiave is not None:
        if len(_CACHE_SEGNALI) > 200:
            _CACHE_SEGNALI.clear()
        _CACHE_SEGNALI[chiave] = attivi
    return attivi


def avvisi(v: Valutazione, oggi: date | None = None, segnali: dict[str, list[dict]] | None = None,
           personali: list[dict] | None = None, scadenze: list[dict] | None = None,
           promemoria: dict | None = None) -> list[dict]:
    """Elenco ordinato di avvisi: tipo, livello (rosso, giallo, blu), testo, ticker (o None).

    «segnali» = segnali comparsi di recente per titolo; se manca si calcolano (senza casi incrociati,
    servono solo i nomi)."""
    oggi = oggi or date.today()
    esito: list[dict] = []
    pos = v.posizioni
    for r in pos.to_dict("records"):
        ora = r.get("ora_prezzo")
        provvisorio = (f" (prezzo delle {ora}, provvisorio: la seduta è in corso, verifica sul broker)"
                       if isinstance(ora, str) and ora else "")
        if r["codice_stop"] == "stop":
            esito.append({"tipo": "stop", "livello": "rosso", "ticker": r["ticker"],
                          "testo": f"{_nome(r)} è sotto lo stop: prezzo {_e(r['prezzo'])}{provvisorio}, stop a "
                                   f"{_e(r['livello_stop'])}. Decidi se vendere: l'app non esegue ordini."})
        elif r["codice_stop"] == "avviso":
            esito.append({"tipo": "pac", "livello": "giallo", "ticker": r["ticker"],
                          "testo": f"{_nome(r)} (piano di accumulo) è sotto la soglia di controllo del "
                                   f"{r['stop_pct']:.0f}%: nessuno stop automatico, solo da tenere d'occhio."})
        elif r["codice_stop"] == "vicino":
            sopra = f"{r['scarto_stop'] * 100:.1f}".replace(".", ",")
            esito.append({"tipo": "vicino", "livello": "giallo", "ticker": r["ticker"],
                          "testo": f"{_nome(r)} è vicino allo stop: {_e(r['prezzo'])}{provvisorio}, stop a "
                                   f"{_e(r['livello_stop'])} ({sopra}% sopra)."})
    if segnali is None:
        segnali = {}
        for t in pos["ticker"]:
            attivi = _segnali_attivi(t)
            if attivi is not None:
                segnali[t] = attivi
    nomi = {r["ticker"]: r for r in pos.to_dict("records")}
    for t, attivi in segnali.items():  # un avviso per titolo, con i suoi segnali dal più recente
        if not attivi:
            continue
        attivi = sorted(attivi, key=lambda s: s.get("giorni_fa", 9))
        parti = []
        for s in attivi:
            quando = ("oggi" if s.get("giorni_fa") == 0 else "ieri" if s.get("giorni_fa") == 1
                      else f"{s.get('giorni_fa')} giorni fa")
            freccia = "▲" if s["direzione"] > 0 else "▼" if s["direzione"] < 0 else "●"
            parti.append(f"{freccia} {s['nome']} ({quando})")
        su = sum(1 for s in attivi if s["direzione"] > 0)
        giu = sum(1 for s in attivi if s["direzione"] < 0)
        seguito = "seguito" if len(attivi) == 1 else "seguiti"
        verso = (f"storicamente {seguito} da rialzi" if su and not giu else f"storicamente {seguito} da ribassi"
                 if giu and not su else "contrastanti" if su and giu else "neutri" if len(attivi) > 1 else "neutro")
        titolo = _nome(nomi.get(t, {"ticker": t, "nome": ""}))
        esito.append({"tipo": "segnale", "livello": "blu", "ticker": t, "giorni_fa": attivi[0].get("giorni_fa", 9),
                      "testo": f"{'Segnale' if len(attivi) == 1 else str(len(attivi)) + ' segnali'} {verso} su "
                               f"{titolo}: " + "; ".join(parti) + ". In Analisi vedi cosa è successo dopo nella storia."})
    limite = (pd.Timestamp(oggi) - pd.tseries.offsets.BDay(GIORNI_VECCHI)).date()
    vecchi = [r for r in pos.to_dict("records") if not r["prezzo_da_operazione"] and not r["demo"]
              and r["data_prezzo"] is not None and r["data_prezzo"] < limite]
    if vecchi:
        esito.append({"tipo": "vecchi", "livello": "giallo", "ticker": None,
                      "testo": f"Prezzi vecchi per {len(vecchi)} titoli (il più vecchio al "
                               f"{min(r['data_prezzo'] for r in vecchi):%d/%m/%Y}): premi «Aggiorna dati»."})
    if v.senza_prezzi:
        esito.append({"tipo": "senza_prezzi", "livello": "giallo", "ticker": v.senza_prezzi[0],
                      "testo": "Senza storico dei prezzi: " + ", ".join(v.senza_prezzi) +
                               ". Uso il prezzo dell'ultima operazione: aggiungili nella pagina Dati."})
    if v.senza_cambio:
        esito.append({"tipo": "cambio", "livello": "giallo", "ticker": None,
                      "testo": "Manca il cambio BCE per " + ", ".join(v.senza_cambio) +
                               ": quei titoli restano fuori dai totali finché non aggiorni i dati."})
    from . import avvisi as avvisi_personali
    for a in (personali if personali is not None else avvisi_personali.recenti()):
        quando = pd.Timestamp(a["scattato_il"])
        esito.append({"tipo": "personale", "livello": "giallo", "ticker": a["ticker"],
                      "testo": f"Il tuo avviso ({quando:%d/%m %H:%M}): {a['scattato_testo']}"
                               + (f" Nota: {a['nota']}" if a.get("nota") else "")})
    from . import bilancio
    for a in (scadenze if scadenze is not None else bilancio.scadenze_abbonamenti(3, oggi)):
        g = a["giorno"]
        quando = "oggi" if g == oggi else "domani" if g == oggi + timedelta(days=1) else f"il {g:%d/%m}"
        if a["tipo"] == "prova":
            testo = f"La prova gratuita di {a['nome']} finisce {quando}: disdici se non ti serve ({_e(a['importo'])} €)."
        elif a["tipo"] == "passato":
            testo = f"{a['nome']}: il rinnovo del {g:%d/%m} non è ancora registrato nel Bilancio."
        else:
            testo = f"{a['nome']} si rinnova {quando}: {_e(a['importo'])} €."
        esito.append({"tipo": "abbonamento", "livello": "giallo" if a["tipo"] == "prova" else "blu", "ticker": None,
                      "testo": testo})
    # promemoria del Bilancio: spese grandi, movimenti da controllare, estratti da importare
    from . import ricorrenti
    pm = promemoria if promemoria is not None else {}
    for s in pm.get("spese_grandi", ricorrenti.spese_grandi(pm.get("soglia", 0), oggi=oggi)):
        esito.append({"tipo": "spesa", "livello": "giallo", "ticker": None,
                      "testo": f"Spesa grande il {s['giorno']:%d/%m}: {_e(s['importo'])} € a «{s['nome'][:40]}» "
                               f"({s['conto']}). Se non la riconosci, controlla subito con la banca."})
    n = pm.get("da_controllare", ricorrenti.da_controllare())
    if n:
        esito.append({"tipo": "controllare", "livello": "blu", "ticker": None, "vai": "bilancio",
                      "testo": f"{n} {'movimento' if n == 1 else 'movimenti'} senza categoria nel Bilancio: "
                               "assegnala, l'app la ricorderà per le prossime volte."})
    giorni = pm.get("giorni_import", ricorrenti.giorni_da_ultimo_import(oggi))
    if giorni is not None and giorni >= pm.get("ogni", 35):
        esito.append({"tipo": "estratti", "livello": "blu", "ticker": None, "vai": "bilancio",
                      "testo": f"Sono passati {giorni} giorni dall'ultima importazione: scarica gli estratti conto "
                               "del mese e importali nel Bilancio."})
    if v.totali.get("demo"):
        esito.append({"tipo": "demo", "livello": "blu", "ticker": None,
                      "testo": "Stai guardando anche dati dimostrativi (DEMO): sono inventati. Li togli dalla "
                               "pagina Portafoglio con «Cancella dati dimostrativi»."})
    esito.sort(key=lambda a: (_PRIORITA[a["tipo"]], a.get("giorni_fa", 0)))
    return esito


def migliori_peggiori(v: Valutazione) -> dict:
    """Titolo migliore e peggiore per guadagno dall'acquisto e per variazione di oggi."""
    pos = v.posizioni
    esito = {"migliore": None, "peggiore": None, "oggi_migliore": None, "oggi_peggiore": None}
    if len(pos) == 0:
        return esito
    g = pos.dropna(subset=["guadagno_pct"])
    if len(g):
        esito["migliore"] = g.loc[g["guadagno_pct"].idxmax()].to_dict()
        esito["peggiore"] = g.loc[g["guadagno_pct"].idxmin()].to_dict()
    o = pos.dropna(subset=["oggi_pct"])
    o = o[np.isfinite(o["oggi_pct"].astype(float))]
    if len(o):
        esito["oggi_migliore"] = o.loc[o["oggi_pct"].idxmax()].to_dict()
        esito["oggi_peggiore"] = o.loc[o["oggi_pct"].idxmin()].to_dict()
    return esito


# ======================================================== blocchi della pagina iniziale

def variazione_mese(patrimonio: pd.DataFrame, oggi: date | None = None) -> float | None:
    """Di quanto è cambiato il patrimonio netto dall'ultimo giorno del mese scorso (o dal primo dato)."""
    if patrimonio is None or len(patrimonio) == 0:
        return None
    oggi = oggi or date.today()
    t = patrimonio["totale"]
    prima = t[t.index < pd.Timestamp(oggi.year, oggi.month, 1)]
    base = float(prima.iloc[-1]) if len(prima) else float(t.iloc[0])
    return float(t.iloc[-1]) - base


def stato_pac(v: Valutazione, operazioni: pd.DataFrame, oggi: date | None = None) -> dict | None:
    """Piani di accumulo: quanti hanno già un acquisto nel mese corrente. None se non ce ne sono."""
    pos = v.posizioni
    if len(pos) == 0 or "piano" not in pos:
        return None
    piani = pos[pos["piano"].astype(bool)]
    if len(piani) == 0:
        return None
    oggi = oggi or date.today()
    inizio = date(oggi.year, oggi.month, 1)
    fatti, mancanti = [], []
    for r in piani.to_dict("records"):
        o = operazioni[(operazioni["ticker"] == r["ticker"]) & (operazioni["tipo"] == "acquisto")] \
            if len(operazioni) else operazioni
        giorni = pd.to_datetime(o["data"]).dt.date if len(o) else pd.Series(dtype=object)
        nome = r.get("nome") or r["ticker"]
        (fatti if any(inizio <= g <= oggi for g in giorni) else mancanti).append(nome)
    return {"titoli": len(piani), "fatti": fatti, "mancanti": mancanti, "in_regola": not mancanti}

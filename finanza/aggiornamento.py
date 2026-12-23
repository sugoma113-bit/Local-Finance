"""Aggiornamento completo dei dati (pulsante «Aggiorna dati»), stato delle fonti e prova delle chiavi.

Tutto qui gira anche in un thread separato: non tocca l'interfaccia, riceve solo due funzioni
(«avanzamento» e «annullato»).
"""

from __future__ import annotations

from datetime import date, timedelta

from . import chiavi, dati, db, macro
from .fonti import alphavantage, eodhd, fred, sec, stooq, tiingo, yahoo
from .fonti import openfigi, simboli
from .fonti.http import ErroreFonte

IMPOSTAZIONE_ULTIMO = "ultimo_aggiornamento"


def aggiorna_tutto(percorso=None, avanzamento=None, annullato=None, oggi: date | None = None) -> dict:
    """Strumenti (con riserve e verifica incrociata) e poi indicatori macro e cambi."""
    strumenti = db.carica_strumenti(percorso)
    n_strumenti = int((~strumenti["fonte"].isin(["csv", "demo"])).sum()) if len(strumenti) else 0
    totale = n_strumenti + 1

    def passo_strumento(i, n, ticker):
        if avanzamento:
            avanzamento(i, totale, f"Prezzi di {ticker}")

    esiti = dati.aggiorna_tutti(oggi=oggi, percorso=percorso, avanzamento=passo_strumento, annullato=annullato)
    esiti_macro: list[dict] = []
    interrotto = bool(annullato and annullato())
    if not interrotto:
        if avanzamento:
            avanzamento(n_strumenti, totale, "Tassi, inflazione e cambi")
        for codice in ("bce", "fred"):
            db.conta_richiesta(codice, percorso, quante=0)
        esiti_macro = macro.aggiorna(percorso)
        for e in esiti_macro:
            fonte = "fred" if e["codice"].startswith("FRED") else "bce"
            if e["stato"] != "saltato":
                db.conta_richiesta(fonte, percorso)
            if e["stato"] == "errore":
                db.segna_errore_fonte(fonte, e["dettaglio"], percorso)
    esito_mercato = None
    interrotto = bool(annullato and annullato())
    if not interrotto:
        from . import mercato   # qui per evitare l'importazione circolare
        # «Aggiorna dati»: subito, senza aspettare l'ora tra un controllo e l'altro
        if mercato.serve_aggiornare(oggi, percorso, forza=True):
            if avanzamento:
                avanzamento(n_strumenti, totale, "Quotazioni dei titoli principali e dei preferiti")
            esito_mercato = mercato.aggiorna(percorso, annullato=annullato, oggi=oggi, forza=True)
    quando = db.adesso()
    if not interrotto:
        db.scrivi_impostazione(IMPOSTAZIONE_ULTIMO, quando, percorso)
    return {"strumenti": esiti, "macro": esiti_macro, "mercato": esito_mercato, "quando": quando,
            "interrotto": interrotto, "riepilogo": riepilogo(esiti, esiti_macro, interrotto)}


def riepilogo(esiti: list[dict], esiti_macro: list[dict], interrotto: bool = False) -> str:
    ok = [e for e in esiti if e["stato"] != "errore"]
    errori = [e for e in esiti if e["stato"] == "errore"]
    nuovi = sum(e.get("nuovi", 0) for e in esiti)
    divergenti = [e["ticker"] for e in esiti if (e.get("verifica") or {}).get("esito") == "divergente"]
    riserve = [e["ticker"] for e in esiti if e.get("riserva")]
    parti = []
    if esiti:
        parti.append(f"{len(ok)} strumenti su {len(esiti)} aggiornati ({nuovi} nuovi prezzi)")
    macro_ok = sum(1 for e in esiti_macro if e["stato"] == "ok")
    if esiti_macro:
        parti.append(f"{macro_ok} indicatori macro")
    testo = ("Aggiornamento interrotto. " if interrotto else "") + (", ".join(parti) or "Nessun dato da aggiornare") + "."
    if errori:
        testo += f" Problemi con: {', '.join(e['ticker'] for e in errori[:4])}{'…' if len(errori) > 4 else ''}."
    if riserve:
        testo += f" Usata una fonte di riserva per: {', '.join(riserve[:4])}."
    if divergenti:
        testo += f" Attenzione: prezzi diversi tra le fonti per {', '.join(divergenti)}."
    return testo


def ultimo_aggiornamento(percorso=None) -> str | None:
    return db.leggi_impostazione(IMPOSTAZIONE_ULTIMO, None, percorso)


# ---------------------------------------------------------------- stato delle fonti

FONTI_MACRO = {
    "bce": {"breve": "BCE", "nome": "Banca centrale europea · tassi, inflazione, cambi", "chiave": None,
            "limite": None, "ufficiale": True},
    "fred": {"breve": "FRED", "nome": "Federal Reserve di St. Louis · dati macro USA", "chiave": "fred",
             "limite": None, "ufficiale": True},
    "sec": {"breve": "SEC", "nome": "SEC EDGAR · bilanci delle società USA", "chiave": "sec_contatto",
            "limite": None, "ufficiale": True},
}


def stato_fonti(percorso=None) -> list[dict]:
    uso = db.uso_fonti_oggi(percorso)
    righe = []
    for codice, f in list(dati.FONTI.items()) + list(FONTI_MACRO.items()):
        if codice == "csv":
            continue
        chiave = f.get("chiave")
        if codice == "yahoo":
            pronta = dati.yahoo_attivo(percorso)
            nota = "acceso" if pronta else "spento (si accende in Impostazioni)"
        elif chiave:
            pronta = chiavi.presente(chiave)
            nota = "pronta" if pronta else ("manca il contatto" if chiave == "sec_contatto" else "manca la chiave")
        else:
            pronta, nota = True, "pronta, senza chiave"
        u = uso.get(codice, {})
        righe.append({"codice": codice, "breve": f["breve"], "nome": f["nome"], "pronta": pronta, "nota": nota,
                      "richieste": u.get("richieste", 0), "limite": f.get("limite"), "errore": u.get("errore"),
                      "ufficiale": f.get("ufficiale")})
    return righe


# ------------------------------------------------------------------ prova delle chiavi

def prova_fonte(codice: str, percorso=None) -> str:
    """Una piccola richiesta per controllare che chiave e collegamento funzionino.
    Restituisce un messaggio di conferma; solleva ErroreFonte con un messaggio chiaro."""
    dieci_giorni_fa = date.today() - timedelta(days=10)
    if codice in dati.FONTI and dati.FONTI[codice].get("limite"):
        if not dati.sotto_il_limite(codice, percorso):
            raise ErroreFonte(f"{dati.nome_fonte(codice)}: richieste di oggi finite, riprova domani.", 429)
        db.conta_richiesta(codice, percorso)
    if codice == "tiingo":
        info = tiingo.informazioni("SPY", chiavi.leggi("tiingo"))
        return f"Tiingo risponde: {info.get('nome') or 'SPY'}."
    if codice == "stooq":
        s = stooq.scarica_prezzi("spy.us", chiavi.leggi("stooq"), dieci_giorni_fa)
        return f"Stooq risponde: {len(s)} prezzi recenti di SPY."
    if codice == "alpha_vantage":
        s = alphavantage.scarica_prezzi("IBM", chiavi.leggi("alpha_vantage"), dieci_giorni_fa)
        return f"Alpha Vantage risponde: {len(s)} prezzi recenti di IBM."
    if codice == "eodhd":
        s = eodhd.scarica_prezzi("AAPL.US", chiavi.leggi("eodhd"), dieci_giorni_fa)
        return f"EODHD risponde: {len(s)} prezzi recenti di AAPL."
    if codice == "fred":
        s = fred.scarica_serie("DFF", chiavi.leggi("fred"), "lin", (date.today() - timedelta(days=30)).isoformat())
        return f"FRED risponde: tasso Fed {s.iloc[-1]:.2f}%.".replace(".", ",", 1) if len(s) else "FRED risponde."
    if codice == "sec_contatto":
        d = sec.depositi_societa(320193, chiavi.leggi("sec_contatto"))
        return f"SEC risponde: {d.get('name') or 'Apple'}."
    if codice == "yahoo":
        s = yahoo.scarica_prezzi("SPY", dieci_giorni_fa)
        return f"Yahoo risponde: {len(s)} prezzi recenti di SPY."
    raise ErroreFonte("Fonte sconosciuta.")


# --------------------------------------------------------------- nuovi strumenti

def cerca(testo: str) -> list[dict]:
    """Da un ISIN (via OpenFIGI) o da un simbolo, le quotazioni che l'app può seguire."""
    t = (testo or "").strip().upper()
    if not t:
        raise ErroreFonte("Scrivi un simbolo (es. VWCE.DE, AAPL) o un codice ISIN.")
    if simboli.isin_valido(t):
        return openfigi.cerca_isin(t)
    if len(t) == 12 and t[:2].isalpha() and t[2:].isalnum() and any(c.isdigit() for c in t):
        raise ErroreFonte("Sembra un ISIN, ma la cifra di controllo non torna: ricontrollalo.")
    radice, b = simboli.separa(t)
    if b is None:
        noti = ", ".join(s for s in simboli.BORSE if s)
        raise ErroreFonte(f"Borsa non riconosciuta. Usa uno di questi finali: {noti} (nessun finale = USA).")
    return [{"simbolo": t, "nome": "", "borsa": b.nome, "valuta": b.valuta, "tipo": "", "isin": ""}]


def aggiungi(simbolo: str, nome: str = "", valuta: str | None = None, tipo: str | None = None,
             percorso=None) -> dict:
    """Primo scarico dello storico di un nuovo strumento con la catena di fonti."""
    return dati.aggiorna_cache(simbolo, percorso=percorso, nome=nome or None, valuta=valuta, tipo=tipo)

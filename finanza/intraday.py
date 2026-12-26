"""Prezzi durante la seduta (tappa H): ogni 5 minuti, solo a borsa aperta, i prezzi dei preferiti, dei titoli
principali di Mercati e del portafoglio, da Yahoo Finance (ritardo di circa 15 minuti).

- Si scaricano solo i titoli la cui borsa è aperta (o ha chiuso da poco: l'ultimo prezzo della seduta).
- Una sola richiesta ogni 20 titoli; se la richiesta di gruppo non funziona, si passa titolo per titolo.
- Al massimo QUOTA_INTRADAY del limite giornaliero di Yahoo: se la giornata è lunga (Milano + New York)
  l'intervallo si allunga da solo per non finire le richieste prima della chiusura.
- I prezzi della seduta non si salvano nello storico: restano a parte e valgono finché non arriva la chiusura
  ufficiale della giornata, che li sostituisce.
"""

from __future__ import annotations

import json
import math
from datetime import datetime, timedelta, timezone

from . import dati, db, orari_borse
from .fonti import simboli, yahoo
from .fonti.http import ErroreFonte

FONTE = "yahoo"
PREFISSO_QUOTA = "intraday:"
QUOTA_INTRADAY = 0.3                     # al massimo 90 delle 300 richieste giornaliere di Yahoo
TETTO_YAHOO = 0.7                        # e mai oltre il 70% delle richieste Yahoo del giorno (resta il resto
                                         # per «Aggiorna dati» del portafoglio)
INTERVALLO_MINIMO = timedelta(minutes=5)
DOPO_LA_CHIUSURA = timedelta(minutes=40)  # controlli dopo la chiusura: con 15 minuti di ritardo arriva anche
                                          # il prezzo dell'asta di chiusura
RITARDO = "ritardo ~15 min"
IMPOSTAZIONE_ATTIVO = "intraday_attivo"   # "1" (predefinito) o "0"
IMPOSTAZIONE_PREZZI = "intraday_prezzi"   # JSON {ticker: {prezzo, precedente, valuta, ora, seduta}}
IMPOSTAZIONE_ULTIMO = "intraday_ultimo"   # quando si è provato l'ultima volta (UTC, ISO)
IMPOSTAZIONE_ESITO = "intraday_esito"     # JSON {quando, riusciti, errore, gruppo}


def _adesso(adesso: datetime | None) -> datetime:
    if adesso is None:
        return datetime.now(timezone.utc)
    return adesso if adesso.tzinfo else adesso.replace(tzinfo=timezone.utc)


def _json(chiave: str, percorso=None) -> dict:
    try:
        v = json.loads(str(db.leggi_impostazione(chiave, "", percorso) or "{}"))
        return v if isinstance(v, dict) else {}
    except ValueError:
        return {}


def attivo(percorso=None) -> bool:
    """Acceso se Yahoo è acceso e l'opzione non è stata spenta in Impostazioni."""
    return dati.yahoo_attivo(percorso) and str(db.leggi_impostazione(IMPOSTAZIONE_ATTIVO, "1", percorso)) == "1"


def attiva(acceso: bool, percorso=None) -> None:
    db.scrivi_impostazione(IMPOSTAZIONE_ATTIVO, "1" if acceso else "0", percorso)


def limite(percorso=None) -> int:
    lim = dati.FONTI.get(FONTE, {}).get("limite") or 300
    return int(lim * QUOTA_INTRADAY)


def richieste_oggi(percorso=None) -> int:
    return db.richieste_oggi(PREFISSO_QUOTA + FONTE, percorso)


def _sotto_il_tetto(percorso=None) -> bool:
    lim = dati.FONTI.get(FONTE, {}).get("limite") or 300
    return db.richieste_oggi(FONTE, percorso) < lim * TETTO_YAHOO


# ----------------------------------------------------------------------------- quali titoli

def titoli_in_portafoglio(percorso=None) -> list[str]:
    """Titoli con quantità positiva (acquisti e già posseduti meno vendite)."""
    with db.connessione(percorso) as c:
        righe = c.execute("SELECT ticker, SUM(CASE WHEN tipo IN ('acquisto', 'iniziale') THEN quantita "
                          "WHEN tipo = 'vendita' THEN -quantita ELSE 0 END) FROM operazioni "
                          "WHERE eliminato IS NULL GROUP BY ticker").fetchall()
    return [t for t, q in righe if t and (q or 0) > 1e-9]


def seguiti(percorso=None, solo_tuoi: bool = False) -> list[str]:
    """Prima il portafoglio, poi preferiti e (se non solo_tuoi) principali di Mercati, senza doppioni."""
    from . import mercato
    visti: dict[str, None] = {}
    tuoi = titoli_in_portafoglio(percorso) + [p["ticker"] for p in mercato.preferiti(percorso) if p["ticker"]]
    for t in tuoi + ([] if solo_tuoi else mercato.da_seguire(percorso)):
        visti[t] = None
    return list(visti)


def _in_seduta(ticker: str, ora: datetime) -> bool:
    """La borsa del titolo è aperta, o ha chiuso da meno di DOPO_LA_CHIUSURA (ultimo prezzo della seduta)."""
    s = orari_borse.sede_del_ticker(ticker)
    if not s:
        return False
    st = orari_borse.stato(s[0], ora)
    if st.aperta:
        return True
    sede = s[1]
    oggi = orari_borse.locale(sede.zona, ora).date()
    if not orari_borse.e_seduta(sede, oggi):
        return False
    chiusura = orari_borse.a_utc(sede.zona, oggi, orari_borse.orario(sede, oggi)[1])
    return chiusura <= ora < chiusura + DOPO_LA_CHIUSURA


def _aperti(tickers: list[str], ora: datetime) -> list[str]:
    return [t for t in tickers if simboli.per_fonte(t, FONTE) and _in_seduta(t, ora)]


def da_aggiornare(percorso=None, adesso: datetime | None = None) -> list[str]:
    """Titoli con la borsa aperta. Se per tenere tutti ogni 5 minuti le richieste di oggi non bastano, si tengono
    solo portafoglio e preferiti (i principali di Mercati mostrano la chiusura); se anche così non bastano,
    l'intervallo si allunga (vedi intervallo)."""
    ora = _adesso(adesso)
    tutti_ = _aperti(seguiti(percorso), ora)
    tuoi = _aperti(seguiti(percorso, solo_tuoi=True), ora)
    if not tuoi or len(tuoi) == len(tutti_):
        return tutti_
    rimaste = limite(percorso) - richieste_oggi(percorso)
    giri = _minuti_alla_fine(tutti_, ora) / (INTERVALLO_MINIMO.total_seconds() / 60)
    return tutti_ if _richieste_per_giro(len(tutti_), percorso) * giri <= rimaste else tuoi


def _minuti_alla_fine(tickers: list[str], ora: datetime) -> float:
    """Minuti fino all'ultima chiusura di oggi fra le borse dei titoli (più il controllo dopo la chiusura)."""
    fine = ora
    for t in tickers:
        s = orari_borse.sede_del_ticker(t)
        if not s:
            continue
        sede = s[1]
        oggi = orari_borse.locale(sede.zona, ora).date()
        if orari_borse.e_seduta(sede, oggi):
            fine = max(fine, orari_borse.a_utc(sede.zona, oggi, orari_borse.orario(sede, oggi)[1]) + DOPO_LA_CHIUSURA)
    return max(0.0, (fine - ora).total_seconds() / 60)


def _richieste_per_giro(n: int, percorso=None) -> int:
    if n == 0:
        return 0
    if _json(IMPOSTAZIONE_ESITO, percorso).get("gruppo") is False \
            and _json(IMPOSTAZIONE_ESITO, percorso).get("giorno") == db.oggi_iso():
        return n                                     # oggi la richiesta di gruppo non funziona: una per titolo
    return math.ceil(n / yahoo.GRUPPO_MASSIMO)


def intervallo(percorso=None, adesso: datetime | None = None, tickers: list[str] | None = None) -> timedelta:
    """Ogni 5 minuti; più a lungo se con quel ritmo le richieste di oggi finirebbero prima della chiusura."""
    ora = _adesso(adesso)
    tickers = da_aggiornare(percorso, ora) if tickers is None else tickers
    per_giro = _richieste_per_giro(len(tickers), percorso)
    rimaste = limite(percorso) - richieste_oggi(percorso)
    if per_giro == 0 or rimaste <= 0:
        return INTERVALLO_MINIMO
    giri = rimaste // per_giro
    if giri <= 0:
        return timedelta(days=1)
    minuti = _minuti_alla_fine(tickers, ora) / giri
    return max(INTERVALLO_MINIMO, timedelta(minutes=math.ceil(minuti)))


def serve_aggiornare(percorso=None, adesso: datetime | None = None) -> bool:
    if not attivo(percorso):
        return False
    ora = _adesso(adesso)
    tickers = da_aggiornare(percorso, ora)
    if not tickers or not dati.sotto_il_limite(FONTE, percorso) or not _sotto_il_tetto(percorso):
        return False
    if richieste_oggi(percorso) + _richieste_per_giro(len(tickers), percorso) > limite(percorso):
        return False
    try:
        ultimo = datetime.fromisoformat(str(db.leggi_impostazione(IMPOSTAZIONE_ULTIMO, "", percorso) or ""))
        ultimo = ultimo if ultimo.tzinfo else ultimo.replace(tzinfo=timezone.utc)
    except ValueError:
        return True
    # un minuto di tolleranza: il controllo della finestra scatta ogni 5 minuti esatti
    return ora - ultimo >= intervallo(percorso, ora, tickers) - timedelta(minutes=1)


# ----------------------------------------------------------------------------- scarico e lettura

def _formato_rotto(e: ErroreFonte) -> bool:
    testo = str(e).lower()
    return e.codice in (400, 404, 410, 422) or "formato" in testo or "non valida" in testo


def _conta(percorso, quante: int = 1) -> None:
    db.conta_richiesta(FONTE, percorso, quante=quante)
    db.conta_richiesta(PREFISSO_QUOTA + FONTE, percorso, quante=quante)


def aggiorna(percorso=None, adesso: datetime | None = None, scarica_gruppo=None, scarica_uno=None) -> dict:
    """Scarica i prezzi della seduta dei titoli con la borsa aperta e li tiene da parte (non nello storico)."""
    ora = _adesso(adesso)
    scarica_gruppo = scarica_gruppo or yahoo.scarica_seduta_gruppo
    scarica_uno = scarica_uno or yahoo.scarica_seduta
    tickers = da_aggiornare(percorso, ora)
    db.scrivi_impostazione(IMPOSTAZIONE_ULTIMO, ora.isoformat(), percorso)
    per_simbolo = {simboli.per_fonte(t, FONTE): t for t in tickers}
    trovati: dict[str, dict] = {}
    errore = ""
    esito_prima = _json(IMPOSTAZIONE_ESITO, percorso)
    gruppo_ok = not (esito_prima.get("gruppo") is False and esito_prima.get("giorno") == db.oggi_iso())
    simboli_ = list(per_simbolo)
    if gruppo_ok:
        for i in range(0, len(simboli_), yahoo.GRUPPO_MASSIMO):
            if richieste_oggi(percorso) >= limite(percorso) or not _sotto_il_tetto(percorso):
                errore = "richieste di oggi per i prezzi della seduta finite: riprendo domani"
                break
            blocco = simboli_[i:i + yahoo.GRUPPO_MASSIMO]
            _conta(percorso)
            try:
                trovati.update(scarica_gruppo(blocco))
            except ErroreFonte as e:
                errore = str(e)
                # solo se la richiesta di gruppo non esiste più (formato cambiato, 400/404) si passa a una per
                # titolo; con troppe richieste, server in difficoltà o rete assente si salta il giro e basta
                if not trovati and _formato_rotto(e):
                    gruppo_ok = False
                break
            except Exception as e:  # noqa: BLE001 — una risposta strana non deve fermare l'app
                errore = f"risposta inattesa di Yahoo ({type(e).__name__})"
                break
    if not gruppo_ok:
        for s in simboli_:
            if s in trovati:
                continue
            if richieste_oggi(percorso) >= limite(percorso) or not _sotto_il_tetto(percorso):
                errore = "richieste di oggi per i prezzi della seduta finite: riprendo domani"
                break
            _conta(percorso)
            try:
                trovati.update(scarica_uno(s))
                errore = ""
            except (TypeError, ValueError, KeyError, AttributeError) as e:
                errore = f"risposta inattesa di Yahoo ({type(e).__name__})"
                continue
            except ErroreFonte as e:
                errore = str(e)
                if e.codice in (None, 429) or e.temporaneo:
                    break   # rete assente, troppe richieste o servizio giù: inutile insistere ora
    prezzi = _json(IMPOSTAZIONE_PREZZI, percorso)
    oggi_it = orari_borse.ora_italiana(ora).date()
    prezzi = {t: v for t, v in prezzi.items() if str(v.get("seduta")) >= (oggi_it - timedelta(days=7)).isoformat()}
    riusciti = 0
    for simbolo, v in trovati.items():
        t = per_simbolo.get(simbolo) or per_simbolo.get(str(simbolo).upper())
        if not t:
            continue
        quando = v["ora"]
        if quando > ora + timedelta(minutes=5) or quando < ora - timedelta(days=4):
            continue   # orario impossibile: meglio non mostrarlo
        prezzi[t] = {"prezzo": v["prezzo"], "precedente": v.get("precedente"), "valuta": v.get("valuta"),
                     "ora": quando.isoformat(), "seduta": orari_borse.ora_italiana(quando).date().isoformat()}
        riusciti += 1
    db.scrivi_impostazione(IMPOSTAZIONE_PREZZI, json.dumps(prezzi), percorso)
    db.scrivi_impostazione(IMPOSTAZIONE_ESITO, json.dumps({
        "quando": ora.isoformat(), "riusciti": riusciti, "richiesti": len(tickers), "errore": errore[:200],
        "gruppo": gruppo_ok, "giorno": db.oggi_iso()}), percorso)
    return {"riusciti": riusciti, "richiesti": len(tickers), "errore": errore, "gruppo": gruppo_ok}


def prezzo(ticker: str, percorso=None, adesso: datetime | None = None, _cache: dict | None = None) -> dict | None:
    """Ultimo prezzo della seduta di oggi del titolo, se c'è: {prezzo, precedente, valuta, ora (datetime, ora
    italiana), seduta (date)}. Chi legge lo usa solo se è più recente dell'ultima chiusura salvata."""
    if not attivo(percorso):
        return None
    prezzi = _cache if _cache is not None else _json(IMPOSTAZIONE_PREZZI, percorso)
    v = prezzi.get(ticker)
    if not v:
        return None
    try:
        quando = orari_borse.ora_italiana(datetime.fromisoformat(v["ora"]))
        p = float(v["prezzo"])
    except (KeyError, TypeError, ValueError):
        return None
    oggi_it = orari_borse.ora_italiana(_adesso(adesso)).date()
    if not p > 0 or quando.date() > oggi_it or quando.date() < oggi_it - timedelta(days=4):
        return None
    # dopo mezzanotte l'ultimo prezzo della seduta di ieri resta valido come chiusura provvisoria, finché non
    # arriva la chiusura ufficiale (chi legge lo usa solo se è più recente dell'ultima chiusura salvata)
    prec = v.get("precedente")
    return {"prezzo": p, "precedente": float(prec) if prec else None, "valuta": v.get("valuta"),
            "ora": quando, "seduta": quando.date(), "di_oggi": quando.date() == oggi_it,
            "quando": (f"delle {quando:%H:%M} di oggi" if quando.date() == oggi_it
                       else f"del {quando:%d/%m} alle {quando:%H:%M}")}


def tutti(percorso=None) -> dict:
    """Le voci salvate, per leggerne molte senza rileggere l'impostazione ogni volta (vedi prezzo(_cache=…))."""
    return _json(IMPOSTAZIONE_PREZZI, percorso)


def esito(percorso=None) -> dict:
    return _json(IMPOSTAZIONE_ESITO, percorso)


def descrizione(percorso=None, adesso: datetime | None = None) -> str:
    """Una riga per Mercati: «Prezzi della seduta ogni 5 min (Yahoo, ritardo ~15 min) · ultimo alle 15:42»."""
    if not attivo(percorso):
        return ""
    ora = _adesso(adesso)
    tickers = da_aggiornare(percorso, ora)
    e = esito(percorso)
    ultimo = ""
    try:
        quando = orari_borse.ora_italiana(datetime.fromisoformat(e.get("quando", "")))
        if quando.date() == orari_borse.ora_italiana(ora).date() and e.get("riusciti"):
            ultimo = f" · aggiornati alle {quando:%H:%M}"
    except ValueError:
        pass
    if not tickers:
        return f"Prezzi della seduta: con le borse chiuse restano le chiusure{ultimo}." if ultimo else ""
    if richieste_oggi(percorso) >= limite(percorso) or not _sotto_il_tetto(percorso):
        return f"Prezzi della seduta fermi: richieste di oggi finite, riprendo domani{ultimo}."
    minuti = int(intervallo(percorso, ora, tickers).total_seconds() // 60)
    errore = f" · ultimo tentativo non riuscito: {e['errore']}" if e.get("errore") and not e.get("riusciti") else ""
    tutti_aperti = _aperti(seguiti(percorso), ora)
    solo_tuoi = (" Per non finire le richieste di oggi si aggiornano portafoglio e preferiti; i titoli principali "
                 "restano alla chiusura." if len(tickers) < len(tutti_aperti) else "")
    return f"Prezzi della seduta ogni {minuti} min (Yahoo, {RITARDO}){ultimo}{errore}.{solo_tuoi}"

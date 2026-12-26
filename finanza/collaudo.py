"""Controllo dei dati (tappa 11): un giro di verifiche sull'archivio sul tuo PC, senza rete e senza modificare
nulla. Serve al collaudo con i dati veri: trova operazioni incoerenti, prezzi mancanti o vecchi, cambi
mancanti, prezzi di Londra sospetti, salti di prezzo strani, copie di sicurezza vecchie.

Il rapporto da copiare non contiene importi, quantità, prezzi, nomi dei conti né descrizioni dei movimenti:
solo conteggi, simboli dei titoli e date, così si può inviare a chi aiuta senza mostrare quanto hai.
"""

from __future__ import annotations

import platform
import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime

import pandas as pd

from . import db

OK, ATTENZIONE, PROBLEMA = "ok", "attenzione", "problema"
SALTO_SOSPETTO = 0.5          # variazione di un giorno oltre il ±50%: probabile errore della fonte o frazionamento
PREZZI_VECCHI_GIORNI = 7      # posizione aperta senza prezzi da più di una settimana
COPIA_VECCHIA_GIORNI = 14


@dataclass
class Esito:
    livello: str              # ok, attenzione, problema
    titolo: str
    dettaglio: str = ""
    voci: list[str] = field(default_factory=list)   # simboli o date, mai importi


def _con(percorso=None):
    return db.connessione(percorso)


def _integrita(percorso=None) -> Esito:
    try:
        with _con(percorso) as c:
            esito = c.execute("PRAGMA integrity_check").fetchone()[0]
            chiavi = c.execute("PRAGMA foreign_key_check").fetchall()
    except sqlite3.DatabaseError as e:
        return Esito(PROBLEMA, "Archivio danneggiato", f"SQLite: {e}. Ripristina l'ultima copia da Dati.")
    if esito != "ok":
        return Esito(PROBLEMA, "Archivio danneggiato", f"SQLite segnala: {esito}. Ripristina l'ultima copia da Dati.")
    if chiavi:
        return Esito(ATTENZIONE, "Collegamenti interni non coerenti",
                     f"{len(chiavi)} righe puntano a voci che non esistono più (per esempio un conto eliminato).")
    return Esito(OK, "Archivio integro", "Il controllo di SQLite non trova danni.")


def _operazioni(percorso=None) -> pd.DataFrame:
    from . import operazioni
    return operazioni.elenco(percorso)


def _quantita_negative(ops: pd.DataFrame) -> Esito:
    """Vendite di più quote di quelle possedute in quel momento (in ordine di data)."""
    sbagliati: dict[str, str] = {}
    for t, g in ops[ops["tipo"].isin(["acquisto", "iniziale", "vendita"])].groupby("ticker"):
        q = 0.0
        for r in g.itertuples():
            q += (r.quantita or 0) * (-1 if r.tipo == "vendita" else 1)
            if q < -1e-6 and t not in sbagliati:
                sbagliati[t] = f"{t} (dal {r.data:%d/%m/%Y})"
    if sbagliati:
        return Esito(PROBLEMA, "Vendite oltre le quote possedute",
                     "In queste date risultano vendute più quote di quelle comprate fino a quel giorno: manca un "
                     "acquisto o la data di una vendita è sbagliata. Guadagni e rendimenti non sono affidabili.",
                     list(sbagliati.values()))
    return Esito(OK, "Quote coerenti", "Nessuna vendita supera le quote possedute.")


def _operazioni_strane(ops: pd.DataFrame, oggi: date) -> list[Esito]:
    esiti = []
    future = ops[ops["data"] > oggi]
    if len(future):
        esiti.append(Esito(ATTENZIONE, "Operazioni con data futura",
                           "Contano già nel portafoglio: controlla che la data sia giusta.",
                           sorted({f"{r.ticker} ({r.data:%d/%m/%Y})" for r in future.itertuples()})))
    compravendite = ops[ops["tipo"].isin(["acquisto", "iniziale", "vendita"])]
    senza_prezzo = compravendite[~(compravendite["prezzo"].fillna(0) > 0) | ~(compravendite["quantita"].fillna(0) > 0)]
    if len(senza_prezzo):
        esiti.append(Esito(PROBLEMA, "Operazioni senza prezzo o quantità",
                           "Acquisti o vendite con prezzo o quantità a zero: il prezzo medio è sbagliato.",
                           sorted({f"{r.ticker} ({r.data:%d/%m/%Y})" for r in senza_prezzo.itertuples()})))
    chiavi = ["data", "ticker", "tipo", "quantita", "prezzo"]
    doppie = compravendite[compravendite.duplicated(subset=chiavi, keep=False)]
    if len(doppie):
        esiti.append(Esito(ATTENZIONE, "Possibili operazioni doppie",
                           "Stesso giorno, titolo, tipo, quantità e prezzo: se non le hai fatte davvero due volte, "
                           "eliminane una (l'eliminazione si può annullare).",
                           sorted({f"{r.ticker} ({r.data:%d/%m/%Y})" for r in doppie.itertuples()})))
    if not esiti:
        esiti.append(Esito(OK, "Operazioni in ordine", "Nessuna data futura, prezzo mancante o operazione doppia."))
    return esiti


def _prezzi(ops: pd.DataFrame, oggi: date, percorso=None) -> list[Esito]:
    esiti = []
    aperti = []
    for t, g in ops[ops["tipo"].isin(["acquisto", "iniziale", "vendita"])].groupby("ticker"):
        q = sum((r.quantita or 0) * (-1 if r.tipo == "vendita" else 1) for r in g.itertuples())
        if q > 1e-9:
            aperti.append(t)
    senza, vecchi, salti, pence = [], [], [], []
    for t in aperti:
        s = db.carica_prezzi(t, percorso)
        s = s[s > 0] if len(s) else s
        if not len(s):
            if not str(t).upper().startswith("DEMO"):
                senza.append(t)
            continue
        ultimo = s.index[-1].date()
        if (oggi - ultimo).days > PREZZI_VECCHI_GIORNI and not str(t).upper().startswith("DEMO"):
            vecchi.append(f"{t} (ultimo {ultimo:%d/%m/%Y})")
        rend = s.pct_change().dropna()
        strani = rend[rend.abs() > SALTO_SOSPETTO]
        if len(strani):
            salti.append(f"{t} ({strani.index[-1]:%d/%m/%Y}, {strani.iloc[-1]:+.0%})")
        if str(t).upper().endswith(".L") and db.sembra_in_pence(t, float(s.iloc[-1]), percorso):
            pence.append(t)
    if senza:
        esiti.append(Esito(PROBLEMA, "Titoli posseduti senza prezzi",
                           "Valgono al prezzo dell'ultima operazione. Premi «Aggiorna dati» o, in Impostazioni › "
                           "Fonti, controlla che ci sia una fonte per la loro borsa.", senza))
    if vecchi:
        esiti.append(Esito(ATTENZIONE, "Prezzi vecchi", f"Nessun prezzo nuovo da più di {PREZZI_VECCHI_GIORNI} "
                           "giorni: la fonte potrebbe non avere più il titolo, o il simbolo è cambiato.", vecchi))
    if salti:
        esiti.append(Esito(ATTENZIONE, "Salti di prezzo sospetti",
                           f"Variazioni di un giorno oltre il ±{SALTO_SOSPETTO:.0%}: spesso un frazionamento delle "
                           "azioni o un errore della fonte. Se è un frazionamento, le quantità vanno corrette.",
                           salti))
    if pence:
        esiti.append(Esito(ATTENZIONE, "Prezzi di Londra in pence",
                           "I prezzi salvati sembrano in pence rispetto alle tue operazioni: l'app li corregge "
                           "quando valuta il portafoglio; se le tue operazioni sono in pence, scrivile in sterline.",
                           pence))
    if not esiti:
        esiti.append(Esito(OK, "Prezzi in ordine", f"{len(aperti)} titoli posseduti, tutti con prezzi recenti e "
                           "senza salti sospetti."))
    return esiti


def _valuta_senza_scrivere(percorso=None):
    from . import operazioni
    operazioni.SOLO_LETTURA["attivo"] = True
    try:
        return operazioni.valuta(percorso)
    finally:
        operazioni.SOLO_LETTURA["attivo"] = False


def _cambi(percorso=None) -> Esito:
    try:
        v = _valuta_senza_scrivere(percorso)
    except Exception as e:  # noqa: BLE001 — il controllo deve dire cosa non va, non fermarsi
        return Esito(PROBLEMA, "Il portafoglio non si calcola", f"Errore: {type(e).__name__}: {e}")
    mancanti = list(v.totali.get("valute_senza_cambio") or [])
    if mancanti:
        return Esito(ATTENZIONE, "Cambi mancanti", "Per queste valute non c'è un cambio in euro: i totali sono "
                     "parziali. Premi «Aggiorna dati».", mancanti)
    return Esito(OK, "Portafoglio calcolato", f"{len(v.posizioni)} posizioni aperte, cambi presenti.")


def _stop(percorso=None) -> Esito:
    try:
        v = _valuta_senza_scrivere(percorso)
    except Exception:  # noqa: BLE001
        return Esito(OK, "Stop", "Non controllati: il portafoglio non si calcola (vedi sopra).")
    sopra = [r["ticker"] for r in v.posizioni.to_dict("records")
             if r.get("livello_stop") and r.get("prezzo") and r["livello_stop"] > r["prezzo"] * 1.5]
    if sopra:
        return Esito(ATTENZIONE, "Stop molto sopra il prezzo", "Lo stop è oltre il 50% sopra il prezzo attuale: "
                     "forse è scritto in un'altra valuta o con una virgola fuori posto.", sopra)
    return Esito(OK, "Stop", "Nessuno stop fuori scala.")


def _movimenti(oggi: date, percorso=None) -> list[Esito]:
    esiti = []
    with _con(percorso) as c:
        futuri = c.execute("SELECT COUNT(*) FROM movimenti WHERE eliminato IS NULL AND data > ?",
                           (oggi.isoformat(),)).fetchone()[0]
        da_controllare = c.execute("SELECT COUNT(*) FROM movimenti WHERE eliminato IS NULL AND "
                                   "stato_categoria = 'da_controllare'").fetchone()[0]
        conti_vuoti = c.execute("SELECT COUNT(*) FROM conti c WHERE archiviato = 0 AND NOT EXISTS (SELECT 1 FROM "
                                "movimenti m WHERE m.conto = c.uuid AND m.eliminato IS NULL)").fetchone()[0]
    if futuri:
        esiti.append(Esito(ATTENZIONE, "Movimenti con data futura", f"{futuri} movimenti hanno una data dopo oggi: "
                           "contano già nel saldo. Se sono spese programmate va bene."))
    if da_controllare:
        esiti.append(Esito(ATTENZIONE, "Movimenti da controllare", f"{da_controllare} movimenti hanno la categoria "
                           "proposta ma non confermata: in Bilancio puoi confermarli tutti insieme."))
    if conti_vuoti:
        esiti.append(Esito(OK, "Conti senza movimenti", f"{conti_vuoti} conti non hanno movimenti: se non li usi "
                           "puoi archiviarli."))
    if not esiti:
        esiti.append(Esito(OK, "Movimenti in ordine", "Nessuna data futura e nessuna categoria da confermare."))
    return esiti


def _copie(oggi: date, copie: list | None) -> Esito:
    if copie is None:
        return Esito(OK, "Copie di sicurezza", "Non controllate.")
    if not copie:
        return Esito(ATTENZIONE, "Nessuna copia di sicurezza",
                     "Non trovo copie automatiche: in Dati puoi farne una o attivarle.")
    ultima = max(datetime.fromtimestamp(p.stat().st_mtime).date() for p in copie)
    if (oggi - ultima).days > COPIA_VECCHIA_GIORNI:
        return Esito(ATTENZIONE, "Copia di sicurezza vecchia",
                     f"L'ultima copia automatica è del {ultima:%d/%m/%Y}: fanne una nuova da Dati.")
    return Esito(OK, "Copie di sicurezza", f"Ultima copia del {ultima:%d/%m/%Y} ({len(copie)} in tutto).")


def controlla(percorso=None, oggi: date | None = None, copie: list | None = None) -> list[Esito]:
    """Tutte le verifiche, dalla più grave. Non modifica l'archivio e non usa la rete. copie: i file delle copie
    automatiche (li trova l'interfaccia, che sa dove stanno)."""
    oggi = oggi or date.today()
    esiti = [_integrita(percorso)]
    if esiti[0].livello == PROBLEMA:
        return esiti
    ops = _operazioni(percorso)
    if len(ops):
        esiti.append(_quantita_negative(ops))
        esiti += _operazioni_strane(ops, oggi)
        esiti += _prezzi(ops, oggi, percorso)
        esiti.append(_cambi(percorso))
        esiti.append(_stop(percorso))
    else:
        esiti.append(Esito(OK, "Portafoglio", "Nessuna operazione salvata."))
    esiti += _movimenti(oggi, percorso)
    esiti.append(_copie(oggi, copie))
    ordine = {PROBLEMA: 0, ATTENZIONE: 1, OK: 2}
    return sorted(esiti, key=lambda e: ordine[e.livello])


def rapporto(esiti: list[Esito], versione: str = "") -> str:
    """Testo da copiare: senza importi, quantità, prezzi, nomi dei conti o descrizioni."""
    simbolo = {OK: "✓", ATTENZIONE: "!", PROBLEMA: "✗"}
    righe = [f"Controllo dei dati di Local Finance {versione} · {date.today():%d/%m/%Y} · "
             f"{platform.system()} {platform.release()}"]
    for e in esiti:
        righe.append(f"{simbolo[e.livello]} {e.titolo}: {e.dettaglio}")
        for v in e.voci[:30]:
            righe.append(f"    - {v}")
    problemi = sum(e.livello == PROBLEMA for e in esiti)
    attenzioni = sum(e.livello == ATTENZIONE for e in esiti)
    righe.append(f"Totale: {problemi} problemi, {attenzioni} cose da guardare.")
    return "\n".join(righe)

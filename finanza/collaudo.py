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
CALO_SOSPETTO = -0.3          # un giorno sotto il −30% (frazionamento 3:2 o 2:1) o sopra il +50% (raggruppamento,
SALITA_SOSPETTA = 0.5         # errore della fonte): da guardare
RAPPORTO_PREZZO = (0.8, 1.25)  # prezzo dell'operazione / chiusura dello stesso giorno: fuori è sospetto
FRAZIONAMENTI = (2, 3, 4, 5, 8, 10, 15, 20, 25, 50)
IMPORTO_ASSURDO = 1e9         # un'operazione da più di un miliardo è quasi sempre una virgola fuori posto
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
    senza, vecchi, salti, pence, da_file = [], [], [], [], []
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
        strani = rend[(rend < CALO_SOSPETTO) | (rend > SALITA_SOSPETTA)]
        if len(strani):
            salti.append(f"{t} ({strani.index[-1]:%d/%m/%Y}, {strani.iloc[-1]:+.0%})")
        if str(t).upper().endswith(".L") and db.sembra_in_pence(t, float(s.iloc[-1]), percorso):
            pence.append(t)
            if (db.strumento(t, percorso) or {}).get("fonte") == "csv":
                da_file.append(t)
    if senza:
        esiti.append(Esito(PROBLEMA, "Titoli posseduti senza prezzi",
                           "Valgono al prezzo dell'ultima operazione. Premi «Aggiorna dati» o, in Impostazioni › "
                           "Fonti, controlla che ci sia una fonte per la loro borsa.", senza))
    if vecchi:
        esiti.append(Esito(ATTENZIONE, "Prezzi vecchi", f"Nessun prezzo nuovo da più di {PREZZI_VECCHI_GIORNI} "
                           "giorni: la fonte potrebbe non avere più il titolo, o il simbolo è cambiato.", vecchi))
    if salti:
        esiti.append(Esito(ATTENZIONE, "Salti di prezzo sospetti",
                           f"Un giorno sotto il {CALO_SOSPETTO:.0%} o sopra il +{SALITA_SOSPETTA:.0%}: spesso un "
                           "frazionamento delle azioni o un errore della fonte. Se è un frazionamento, le quantità "
                           "vanno corrette.", salti))
    if da_file:
        esiti.append(Esito(PROBLEMA, "Prezzi di Londra importati in pence",
                           "Questi prezzi vengono da un file e sembrano in pence: l'app non li corregge e il valore "
                           "risulta 100 volte più alto. Reimporta il file scegliendo la valuta «GBp – pence di sterlina».",
                           da_file))
    altri_pence = [t for t in pence if t not in da_file]
    if altri_pence:
        esiti.append(Esito(ATTENZIONE, "Prezzi di Londra in pence",
                           "I prezzi scaricati sembrano in pence rispetto alle tue operazioni: l'app li divide per "
                           "100 quando valuta il portafoglio. Se invece sono le tue operazioni a essere in pence, "
                           "scrivile in sterline.", altri_pence))
    if not esiti:
        esiti.append(Esito(OK, "Prezzi in ordine", f"{len(aperti)} titoli posseduti, tutti con prezzi recenti e "
                           "senza salti sospetti."))
    return esiti


def _valuta_senza_scrivere(percorso=None):
    from . import operazioni
    operazioni.SOLO_LETTURA.attivo = True
    try:
        return operazioni.valuta(percorso)
    finally:
        operazioni.SOLO_LETTURA.attivo = False


def _cambi(v) -> list[Esito]:
    esiti = []
    if v.senza_cambio:
        mancanti = {db.normalizza_valuta(x) for x in v.senza_cambio}
        esclusi = [r["ticker"] for r in v.posizioni.to_dict("records")
                   if db.normalizza_valuta(r.get("valuta") or "") in mancanti
                   or db.normalizza_valuta(r.get("valuta_operazioni") or "") in mancanti]
        esiti.append(Esito(ATTENZIONE, "Cambi mancanti",
                           f"Per {', '.join(v.senza_cambio)} non c'è un cambio in euro: questi titoli restano fuori "
                           "dai totali, che sono parziali. Premi «Aggiorna dati».", esclusi))
    if v.totali.get("dividendi_esclusi"):
        esiti.append(Esito(ATTENZIONE, "Dividendi senza cambio",
                           "Alcuni dividendi in valuta non hanno il cambio del loro giorno e restano fuori.",
                           list(v.totali["dividendi_esclusi"])[:30]))
    vecchi = v.totali.get("cambi_vecchi") or {}
    if vecchi:
        voci = [f"{k} ({d:%d/%m/%Y})" if hasattr(d, "strftime") else str(k)
                for k, d in (vecchi.items() if isinstance(vecchi, dict) else [(x, None) for x in vecchi])]
        esiti.append(Esito(ATTENZIONE, "Cambi vecchi", "L'ultimo cambio salvato ha più di qualche giorno: premi "
                           "«Aggiorna dati».", voci))
    if not esiti:
        esiti.append(Esito(OK, "Portafoglio calcolato", f"{len(v.posizioni)} posizioni aperte, cambi presenti."))
    return esiti


def _stop(v) -> Esito:
    sopra = [r["ticker"] for r in v.posizioni.to_dict("records")
             if r.get("livello_stop") and r.get("prezzo") and r["livello_stop"] > r["prezzo"] * 1.5]
    if sopra:
        return Esito(ATTENZIONE, "Stop molto sopra il prezzo", "Lo stop è oltre il 50% sopra il prezzo attuale: "
                     "forse è scritto in un'altra valuta, con una virgola fuori posto, o c'è stato un frazionamento.",
                     sopra)
    return Esito(OK, "Stop", "Nessuno stop fuori scala.")


def _prezzi_delle_operazioni(ops: pd.DataFrame, percorso=None) -> list[Esito]:
    """Il prezzo di ogni acquisto o vendita confrontato con la chiusura salvata dello stesso giorno (stessa
    valuta). Trova frazionamenti (lo storico delle fonti è già rettificato), pence, valute e virgole sbagliate."""
    from . import operazioni
    cambi = operazioni.Cambi(percorso)
    sospetti, frazionati, prima_dei_cambi = [], [], []
    compravendite = ops[ops["tipo"].isin(["acquisto", "iniziale", "vendita"]) & (ops["prezzo"].fillna(0) > 0)]
    for t, g in compravendite.groupby("ticker"):
        if str(t).upper().startswith("DEMO"):
            continue
        s = db.carica_prezzi(t, percorso)
        s = s[s > 0] if len(s) else s
        if not len(s):
            continue
        valuta_q = operazioni.valuta_titolo(t, percorso)
        for r in g.itertuples():
            prezzo = float(r.prezzo)
            valuta_op = r.valuta or "EUR"
            serie_op = cambi.serie(valuta_op) if db.normalizza_valuta(valuta_op) != "EUR" else None
            if serie_op is not None and len(serie_op) and pd.Timestamp(r.data) < serie_op.index[0]:
                prima_dei_cambi.append(f"{t} ({r.data:%d/%m/%Y})")   # costo in euro con un cambio successivo
            if valuta_op != valuta_q:
                # operazione in euro (Trade Republic) su un titolo in dollari: si porta il prezzo nella valuta del
                # titolo al cambio di quel giorno; senza cambio di quel periodo la riga si salta
                serie_c = [cambi.serie(v) for v in (valuta_op, valuta_q) if db.normalizza_valuta(v) != "EUR"]
                if any(not len(x) for x in serie_c):
                    continue
                if any(pd.Timestamp(r.data) < x.index[0] for x in serie_c):
                    if f"{t} ({r.data:%d/%m/%Y})" not in prima_dei_cambi:
                        prima_dei_cambi.append(f"{t} ({r.data:%d/%m/%Y})")
                    continue
                prezzo = prezzo * cambi.al(valuta_q, r.data) / cambi.al(valuta_op, r.data)
            prima = s[s.index <= pd.Timestamp(r.data)]
            if not len(prima) or (pd.Timestamp(r.data) - prima.index[-1]).days > 5:
                continue
            k = prezzo / float(prima.iloc[-1])
            if RAPPORTO_PREZZO[0] <= k <= RAPPORTO_PREZZO[1]:
                continue
            fattore = next((f for f in FRAZIONAMENTI if abs(k / f - 1) < 0.12), None)
            if fattore and fattore not in (100,):
                frazionati.append(f"{t} ({r.data:%d/%m/%Y}, circa {fattore}:1)")
            elif (85 <= k <= 115 or 0.0085 <= k <= 0.0115) and str(t).upper().endswith(".L"):
                sospetti.append(f"{t} ({r.data:%d/%m/%Y}, pence/sterline)")
            elif 85 <= k <= 115 or 0.0085 <= k <= 0.0115:
                sospetti.append(f"{t} ({r.data:%d/%m/%Y}, 100 volte diverso: virgola fuori posto?)")
            else:
                volte = f"{k:.2f}".replace(".", ",")   # formato italiano solo sul numero, non sul simbolo
                sospetti.append(f"{t} ({r.data:%d/%m/%Y}, {volte} volte la chiusura)")
    esiti = []
    if prima_dei_cambi:
        esiti.append(Esito(ATTENZIONE, "Operazioni più vecchie dei cambi salvati",
                           "Per queste date non c'è il cambio: l'app usa il primo disponibile, quindi il costo in euro "
                           "è approssimato. «Aggiorna dati» scarica lo storico completo della BCE.",
                           sorted(set(prima_dei_cambi))[:30]))
    if frazionati:
        esiti.append(Esito(PROBLEMA, "Possibili frazionamenti non registrati",
                           "Il prezzo pagato è un multiplo esatto della chiusura di quel giorno: le fonti mostrano "
                           "lo storico già diviso per il frazionamento. Moltiplica la quantità e dividi il prezzo "
                           "delle operazioni precedenti per lo stesso numero, altrimenti guadagno e stop sono "
                           "sbagliati.", sorted(set(frazionati))))
    if sospetti:
        esiti.append(Esito(PROBLEMA, "Prezzi delle operazioni lontani dalla chiusura",
                           "Il prezzo scritto nell'operazione è molto diverso dalla chiusura di quel giorno: "
                           "controlla valuta, virgola e simbolo del titolo.", sorted(set(sospetti))[:30]))
    if not esiti:
        esiti.append(Esito(OK, "Prezzi delle operazioni", "Coerenti con le chiusure dei loro giorni."))
    return esiti


def _valute_e_tipi(ops: pd.DataFrame, percorso=None) -> list[Esito]:
    from . import operazioni
    esiti = []
    diverse = sorted({f"{t} (operazioni in {v}, prezzi in {operazioni.valuta_titolo(t, percorso)})"
                      for t, v in ops[["ticker", "valuta"]].drop_duplicates().itertuples(index=False)
                      if v not in ("EUR", operazioni.valuta_titolo(t, percorso)) and not str(t).startswith("DEMO")})
    if diverse:
        esiti.append(Esito(ATTENZIONE, "Valuta da confermare",
                           "Le operazioni sono in una valuta diversa da quella dei prezzi (succede con gli ETF di "
                           "Londra quotati in dollari): controlla in quale valuta è quotato il titolo.", diverse))
    solo_dividendi = sorted(set(ops.loc[ops["tipo"] == "dividendo", "ticker"]) -
                            set(ops.loc[ops["tipo"].isin(["acquisto", "iniziale"]), "ticker"]))
    if solo_dividendi:
        esiti.append(Esito(ATTENZIONE, "Dividendi di titoli mai comprati",
                           "Entrano nei totali, ma di solito manca l'acquisto o il simbolo è scritto in modo diverso.",
                           solo_dividendi))
    sconosciuti = sorted(set(ops.loc[~ops["tipo"].isin(list(operazioni.TIPI)), "tipo"].astype(str)))
    if sconosciuti:
        esiti.append(Esito(PROBLEMA, "Tipi di operazione sconosciuti", "Queste righe non vengono contate.",
                           sconosciuti))
    enormi = ops[(ops["quantita"].fillna(0) * ops["prezzo"].fillna(0)).abs() > IMPORTO_ASSURDO]
    if len(enormi):
        esiti.append(Esito(PROBLEMA, "Operazioni con importi enormi",
                           "Più di un miliardo: quasi sempre una virgola fuori posto.",
                           sorted({f"{r.ticker} ({r.data:%d/%m/%Y})" for r in enormi.itertuples()})))
    return esiti


def _date_illeggibili(percorso=None) -> Esito | None:
    with _con(percorso) as c:
        n = c.execute("SELECT COUNT(*) FROM operazioni WHERE eliminato IS NULL AND date(data) IS NULL").fetchone()[0]
    if n:
        return Esito(PROBLEMA, "Operazioni con data illeggibile",
                     f"{n} operazioni hanno una data che non si legge e vengono ignorate: correggile o eliminale.")
    return None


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
    automatiche (li trova l'interfaccia, che sa dove stanno). Se una verifica si blocca le altre continuano."""
    oggi = oggi or date.today()
    esiti = [_integrita(percorso)]
    if esiti[0].livello == PROBLEMA:
        return esiti

    def prova(titolo: str, funzione, *argomenti):
        try:
            r = funzione(*argomenti)
        except Exception as e:  # noqa: BLE001 — una verifica che si blocca non deve fermare le altre
            esiti.append(Esito(PROBLEMA, f"Verifica non riuscita: {titolo}", f"{type(e).__name__}: {e}"))
            return None
        if r is None:
            return None
        esiti.extend(r if isinstance(r, list) else [r])
        return r

    prova("date", _date_illeggibili, percorso)
    try:
        ops = _operazioni(percorso)
    except Exception as e:  # noqa: BLE001
        ops = None
        esiti.append(Esito(PROBLEMA, "Le operazioni non si leggono", f"{type(e).__name__}: {e}"))
    if ops is not None and len(ops):
        prova("quote", _quantita_negative, ops)
        prova("operazioni", _operazioni_strane, ops, oggi)
        prova("valute e tipi", _valute_e_tipi, ops, percorso)
        prova("prezzi", _prezzi, ops, oggi, percorso)
        prova("prezzi delle operazioni", _prezzi_delle_operazioni, ops, percorso)
        try:
            v = _valuta_senza_scrivere(percorso)
        except Exception as e:  # noqa: BLE001
            v = None
            esiti.append(Esito(PROBLEMA, "Il portafoglio non si calcola", f"{type(e).__name__}: {e}"))
        if v is not None:
            prova("cambi", _cambi, v)
            prova("stop", _stop, v)
    elif ops is not None:
        esiti.append(Esito(OK, "Portafoglio", "Nessuna operazione salvata."))
    prova("movimenti", _movimenti, oggi, percorso)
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

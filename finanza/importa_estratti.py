"""Dall'estratto letto ai movimenti del Bilancio (tappa 9).

1. `prepara` confronta ogni riga con quello che c'è già e propone cosa fare:
   - **nuova**, con la categoria trovata dalla classificazione (o «Da controllare»);
   - **doppione**: la stessa riga è già stata importata (stessa impronta) → saltata;
   - **forse già presente**: stesso importo nello stesso conto a un giorno di distanza (ad esempio
     inserito a mano o da un altro formato dello stesso estratto) → saltata, ma la puoi includere;
   - **trasferimento**: soldi spostati tra due conti tuoi. Se l'altra metà è già nel Bilancio le due
     righe vengono collegate; un prelievo al bancomat crea da solo l'entrata nel conto Contanti.
2. `importa` salva tutto in un'unica transazione: o entra tutto, o niente.

PayPal senza doppi conteggi
Un acquisto pagato con PayPal compare due volte: nell'estratto PayPal (con il nome del negozio) e
in quello della banca o della carta («PAYPAL *…»). La riga della banca resta una spesa finché PayPal
non viene importato; quando arriva, la ricarica di PayPal si abbina alla riga della banca e
entrambe diventano un trasferimento: la spesa resta una sola, quella con il nome del negozio.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

import pandas as pd

from . import bilancio as bil
from . import db
from .classifica import Classificatore, impara
from .estratti import Lettura, Riga, normalizza

GIORNI_ABBINAMENTO = 4
STATI = {"nuova": "Nuova", "doppione": "Già importata", "forse": "Forse già presente",
         "trasferimento": "Trasferimento", "eliminata": "Eliminata da te"}

# Parole che identificano un conto proprio nelle descrizioni delle altre banche.
_PAROLE_ISTITUTO = {
    "PAYPAL": ("PAYPAL",),
    "REVOLUT": ("REVOLUT",),
    "TRADE REPUBLIC": ("TRADE REPUBLIC",),
    "POSTE": ("POSTEPAY", "BANCOPOSTA", "POSTE ITALIANE"),
}


@dataclass
class Proposta:
    riga: Riga
    categoria: str | None
    motivo: str
    stato: str = "nuova"
    includi: bool = True
    collega_a: str | None = None          # movimento già presente da collegare come altra metà
    crea_in: str | None = None            # conto in cui creare l'altra metà (Contanti)
    spiegazione: str = ""
    categoria_scelta: bool = False        # cambiata da te nell'anteprima: diventa una regola


@dataclass
class Esito:
    importati: int = 0
    saltati: int = 0
    gia_presenti: int = 0                   # saltate perché già importate
    eliminate: int = 0                      # saltate perché le avevi eliminate
    trasferimenti: int = 0
    collegati: int = 0
    regole: list[str] = field(default_factory=list)
    da_controllare: int = 0
    saldo_impostato: bool = False
    differenza_saldo: float | None = None   # saldo del file meno saldo dell'app alla stessa data
    serve_saldo: bool = False               # il file non ha saldi: chiedere il saldo attuale


def parole_conto(conto: dict) -> tuple[str, ...]:
    testo = normalizza(f"{conto.get('nome', '')} {conto.get('istituto', '')}")
    if conto.get("tipo") == "paypal":
        testo += " PAYPAL"
    parole = []
    for chiave, sinonimi in _PAROLE_ISTITUTO.items():
        if chiave in testo:
            parole.extend(sinonimi)
    return tuple(parole)


def conto_suggerito(lettura: Lettura, percorso=None) -> str | None:
    """Il conto del Bilancio che corrisponde alla banca dell'estratto, se c'è (i conti veri prima dei DEMO)."""
    df = bil.conti(percorso).sort_values("demo", kind="stable")
    chiave = normalizza(lettura.nome_banca)
    for r in df.to_dict("records"):
        if lettura.banca == "paypal" and r["tipo"] == "paypal":
            return r["uuid"]
        if chiave in normalizza(f"{r['nome']} {r['istituto']}") or normalizza(r["nome"]) in chiave:
            return r["uuid"]
    return None


def _conto_contanti(conti: pd.DataFrame, escluso: str) -> str | None:
    c = conti[(conti["tipo"] == "contanti") & (conti["uuid"] != escluso)]
    return c["uuid"].iloc[0] if len(c) else None


def prepara(lettura: Lettura, conto: str, percorso=None) -> list[Proposta]:
    if lettura.dal is None:
        return []
    conti = bil.conti(percorso, archiviati=True)
    info = {r["uuid"]: r for r in conti.to_dict("records")}
    if conto not in info:
        raise bil.ErroreBilancio("Scegli il conto in cui importare.")
    parole_questo = parole_conto(info[conto])
    giroconti = bil.categoria_per_nome(bil.GIROCONTI, percorso)
    classificatore = Classificatore(percorso)

    dal = lettura.dal - timedelta(days=GIORNI_ABBINAMENTO + 1)
    al = lettura.al + timedelta(days=GIORNI_ABBINAMENTO + 1)
    impronte, eliminate = set(), {}
    with db.connessione(percorso) as c:
        for impronta, eliminato in c.execute("SELECT impronta, eliminato FROM movimenti WHERE conto = ? "
                                             "AND impronta IS NOT NULL", (conto,)):
            if eliminato:
                eliminate[impronta] = eliminato
            else:
                impronte.add(impronta)
    esistenti = bil.movimenti(percorso, dal=dal, al=al)
    stesso = esistenti[(esistenti["conto"] == conto) & (esistenti["tipo"] != "correzione")]
    altri = esistenti[(esistenti["conto"] != conto) & (esistenti["tipo"] == "normale")
                      & esistenti["collegato"].isna()].copy()
    altri["_testo"] = [normalizza(f"{a} {b} {n}") for a, b, n in
                       zip(altri["controparte"], altri["descrizione"], altri["nota"])]
    usati_altri: set[str] = set()
    usati_stesso: set[str] = set()
    contanti = _conto_contanti(conti, conto)

    proposte = []
    for r in lettura.righe:
        cat, motivo = classificatore.categoria(r)
        p = Proposta(r, cat, motivo)
        proposte.append(p)
        if r.impronta in impronte:
            p.stato, p.includi, p.spiegazione = "doppione", False, "Già importata in passato."
            continue
        gemelli = stesso[(stesso["importo_cent"] == r.importo)
                         & (abs(pd.to_datetime(stesso["data"]) - pd.Timestamp(r.giorno)) <= pd.Timedelta(days=1))
                         & ~stesso["uuid"].isin(usati_stesso)]
        if len(gemelli):
            g = gemelli.iloc[0]
            usati_stesso.add(g["uuid"])
            p.stato, p.includi = "forse", False
            p.spiegazione = (f"C'è già un movimento uguale il {g['data']:%d/%m} («{g['descrizione'][:40]}»): "
                             "spunta la riga se è davvero un'altra operazione.")
            continue
        # altra metà di un trasferimento tra conti propri
        testo = normalizza(r.testo)
        candidati = altri[(altri["importo_cent"] == -r.importo)
                          & (abs(pd.to_datetime(altri["data"]) - pd.Timestamp(r.giorno))
                             <= pd.Timedelta(days=GIORNI_ABBINAMENTO))
                          & ~altri["uuid"].isin(usati_altri)]
        scelto = None
        for m in candidati.to_dict("records"):
            parole_altro = parole_conto(info.get(m["conto"], {}))
            lato_altro = (m["categoria"] == giroconti and giroconti is not None) or \
                any(k in m["_testo"] for k in parole_questo)
            lato_questo = bool(r.verso) or any(k in testo for k in parole_altro)
            if lato_altro or lato_questo:
                if scelto is None or abs(m["data"] - r.giorno) < abs(scelto["data"] - r.giorno):
                    scelto = m
        if scelto is not None:
            usati_altri.add(scelto["uuid"])
            p.stato, p.collega_a, p.categoria, p.motivo = "trasferimento", scelto["uuid"], None, "abbinamento"
            verso = "verso" if r.importo < 0 else "da"
            p.spiegazione = f"Trasferimento {verso} {scelto['nome_conto']} (abbinato al movimento del {scelto['data']:%d/%m})."
            continue
        if r.verso == "contanti" and contanti and r.importo < 0:
            p.stato, p.crea_in, p.categoria, p.motivo = "trasferimento", contanti, None, "prelievo"
            p.spiegazione = f"Prelievo: i soldi passano nel conto {info[contanti]['nome']}."
            continue
        altro_proprio = any(k in testo for u, x in info.items() if u != conto for k in parole_conto(x))
        if r.verso in {"banca", "contanti"} or (altro_proprio and r.verso != "paypal"):
            if giroconti:
                p.categoria, p.motivo = giroconti, "giroconto"
            p.spiegazione = ("Soldi spostati tra conti tuoi: diventerà un trasferimento quando importi "
                             "l'estratto dell'altro conto.")
        elif r.verso == "paypal":
            p.spiegazione = ("Pagamento con PayPal: se importi anche l'estratto PayPal diventa un trasferimento "
                             "e la spesa resta quella con il nome del negozio.")
    # righe che avevi eliminato: la proposta resta completa (trasferimento, prelievo…) ma non spuntata
    for p in proposte:
        if p.riga.impronta in eliminate and p.stato != "doppione":
            quando = str(eliminate[p.riga.impronta])[:10]
            try:
                quando = f" il {date.fromisoformat(quando):%d/%m/%Y}"
            except ValueError:
                quando = ""
            p.stato, p.includi = "eliminata", False
            p.spiegazione = f"L'avevi eliminata{quando}: spuntala se vuoi rimetterla."
    if lettura.da_controllare:   # saldi del file che non tornano: decidi tu riga per riga
        for p in proposte:
            if p.includi:
                p.includi = False
                p.spiegazione = (p.spiegazione + " " if p.spiegazione else "") + \
                    "Controlla l'importo: i saldi del file non tornano."
    return proposte


def importa(lettura: Lettura, conto: str, proposte: list[Proposta], percorso=None) -> Esito:
    """Salva le proposte incluse. Tutto o niente."""
    esito = Esito()
    ora = db.adesso()
    origine = f"estratto:{lettura.banca}"
    elenco_conti = bil.conti(percorso, archiviati=True)
    nomi = dict(zip(elenco_conti["uuid"], elenco_conti["nome"]))
    with db.connessione(percorso) as c:
        prima = c.execute("SELECT COUNT(*) FROM movimenti WHERE conto = ? AND eliminato IS NULL", (conto,)).fetchone()[0]
        vuoti = {u for (u,) in c.execute("SELECT uuid FROM conti WHERE uuid NOT IN (SELECT conto FROM movimenti "
                                         "WHERE eliminato IS NULL)")}
        prime_date: dict[str, date] = {}
        for p in proposte:
            if not p.includi:
                esito.saltati += 1
                if p.stato == "doppione":
                    esito.gia_presenti += 1
                elif p.stato == "eliminata":
                    esito.eliminate += 1
                continue
            r = p.riga
            if r.impronta:
                # una riga che avevi eliminato e ora rimetti: quella vecchia resta eliminata nello storico ma
                # libera la sua impronta (che deve essere unica per conto)
                c.execute("UPDATE movimenti SET impronta = NULL, modificato = ? WHERE conto = ? AND impronta = ? "
                          "AND eliminato IS NOT NULL", (ora, conto, r.impronta))
            uuid = db.nuovo_uuid()
            # in elenco si vede il nome pulito; il testo originale della banca resta nella nota
            nome = r.nome.strip()
            originale = r.descrizione.strip() if r.descrizione.strip() != nome else ""
            if p.collega_a or p.crea_in:
                altro = p.collega_a or db.nuovo_uuid()
                c.execute("INSERT INTO movimenti (uuid, conto, data, importo_cent, valuta, descrizione, controparte, "
                          "nota, stato_categoria, tipo, collegato, origine, impronta, creato, modificato) "
                          "VALUES (?,?,?,?,?,?,?,?,'confermata','trasferimento',?,?,?,?,?)",
                          (uuid, conto, r.giorno.isoformat(), r.importo, r.valuta, nome, r.controparte, originale,
                           altro, origine, r.impronta, ora, ora))
                if p.collega_a:
                    c.execute("UPDATE movimenti SET tipo = 'trasferimento', collegato = ?, categoria = NULL, "
                              "stato_categoria = 'confermata', modificato = ? WHERE uuid = ?", (uuid, ora, p.collega_a))
                    esito.collegati += 1
                else:
                    c.execute("INSERT INTO movimenti (uuid, conto, data, importo_cent, descrizione, stato_categoria, "
                              "tipo, collegato, origine, creato, modificato) VALUES (?,?,?,?,?,'confermata',"
                              "'trasferimento',?,?,?,?)",
                              (altro, p.crea_in, r.giorno.isoformat(), -r.importo,
                               f"Prelievo da {nomi.get(conto, 'conto')}", uuid, origine, ora, ora))
                    prime_date[p.crea_in] = min(prime_date.get(p.crea_in, r.giorno), r.giorno)
                esito.trasferimenti += 1
            else:
                stato = "confermata" if p.categoria_scelta else ("automatica" if p.categoria else "da_controllare")
                c.execute("INSERT INTO movimenti (uuid, conto, data, importo_cent, valuta, descrizione, controparte, "
                          "nota, categoria, stato_categoria, tipo, origine, impronta, creato, modificato) "
                          "VALUES (?,?,?,?,?,?,?,?,?,?,'normale',?,?,?,?)",
                          (uuid, conto, r.giorno.isoformat(), r.importo, r.valuta, nome, r.controparte, originale,
                           p.categoria, stato, origine, r.impronta, ora, ora))
                if p.categoria is None:
                    esito.da_controllare += 1
            esito.importati += 1
        # un conto senza movimenti (ad esempio Contanti) parte dal primo prelievo importato
        for u, giorno in prime_date.items():
            if u in vuoti:
                c.execute("UPDATE conti SET data_saldo_iniziale = ?, modificato = ? WHERE uuid = ? "
                          "AND (data_saldo_iniziale IS NULL OR data_saldo_iniziale > ?)",
                          (giorno.isoformat(), ora, u, giorno.isoformat()))
        riga_conto = c.execute("SELECT saldo_iniziale_cent, data_saldo_iniziale FROM conti WHERE uuid = ?",
                               (conto,)).fetchone()
        inizio_conto = date.fromisoformat(riga_conto[1]) if riga_conto[1] else date.today()
        primo_import = prima == 0
        if primo_import and lettura.dal and lettura.dal < inizio_conto:
            # primo estratto di questo conto: il saldo parte dal suo inizio, così i movimenti contano
            if lettura.saldo_iniziale is not None:
                c.execute("UPDATE conti SET saldo_iniziale_cent = ?, data_saldo_iniziale = ?, modificato = ? "
                          "WHERE uuid = ?", (lettura.saldo_iniziale, lettura.dal.isoformat(), ora, conto))
                esito.saldo_impostato = True
            else:
                c.execute("UPDATE conti SET data_saldo_iniziale = ?, modificato = ? WHERE uuid = ?",
                          (lettura.dal.isoformat(), ora, conto))
                esito.serve_saldo = True
    for p in proposte:
        if p.includi and p.categoria_scelta and p.categoria:
            k = impara(p.riga.nome, p.categoria, percorso)
            if k and k not in esito.regole:
                esito.regole.append(k)
    if lettura.saldo_finale is not None and lettura.al:
        esito.differenza_saldo = round(lettura.saldo_finale / 100 - bil.saldo(conto, lettura.al, percorso), 2)
    elif lettura.saldo_finale is None and not esito.serve_saldo:
        esito.serve_saldo = lettura.banca == "trade_republic"
    return esito


def applica_regola_agli_altri(testo: str, categoria: str, percorso=None) -> int:
    """Dopo una correzione: assegna la stessa categoria agli altri movimenti «da controllare» dello stesso
    esercente. Restituisce quanti sono stati aggiornati."""
    from .classifica import chiave
    k = chiave(testo)
    if not k:
        return 0
    m = bil.movimenti(percorso)
    m = m[(m["tipo"] == "normale") & m["categoria"].isna()]
    codici = [u for u, a, b in zip(m["uuid"], m["controparte"], m["descrizione"])
              if chiave(a or b) == k]
    if not codici:
        return 0
    with db.connessione(percorso) as c:
        c.executemany("UPDATE movimenti SET categoria = ?, stato_categoria = 'automatica', modificato = ? WHERE uuid = ?",
                      [(categoria, db.adesso(), u) for u in codici])
    return len(codici)


def ultimo_import(percorso=None) -> date | None:
    with db.connessione(percorso) as c:
        r = c.execute("SELECT MAX(creato) FROM movimenti WHERE origine LIKE 'estratto:%' AND eliminato IS NULL").fetchone()
    return pd.Timestamp(r[0]).date() if r and r[0] else None


__all__ = ["Esito", "Proposta", "STATI", "applica_regola_agli_altri", "conto_suggerito", "importa", "parole_conto",
           "prepara", "ultimo_import"]

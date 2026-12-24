"""Avvisi personalizzati (tappa 7): soglie scelte dall'utente, controllate a ogni aggiornamento dei dati.

Un avviso «scatta» quando la sua condizione diventa vera. Se è «una volta sola» poi si spegne; se è
«ogni volta» si riarma solo dopo che la condizione è tornata falsa, così non ripete lo stesso messaggio
a ogni aggiornamento. L'app non esegue ordini: l'avviso è solo un promemoria."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pandas as pd

from . import db, intraday, operazioni
from . import segnali as motore_segnali

TIPI = {
    "sotto": "Prezzo scende sotto",
    "sopra": "Prezzo sale sopra",
    "perdita_carico": "Perdita sul prezzo medio oltre",
    "guadagno_carico": "Guadagno sul prezzo medio oltre",
    "variazione": "Variazione in un giorno oltre (±)",
    "vicino_stop": "Prezzo a meno di questa distanza dallo stop",
    "segnale": "Compare un segnale",
}
UNITA = {"sotto": "prezzo", "sopra": "prezzo", "perdita_carico": "%", "guadagno_carico": "%", "variazione": "%",
         "vicino_stop": "%", "segnale": None}
SERVE_POSIZIONE = {"perdita_carico", "guadagno_carico", "vicino_stop"}
QUALSIASI_SEGNALE = "*"
GIORNI_IN_PANORAMICA = 3


class ErroreAvviso(ValueError):
    previsto = True   # errore spiegato all'utente: nel registro basta il messaggio


def _ora() -> str:
    return db.adesso()


def elenco(percorso=None, solo_attivi: bool = False) -> pd.DataFrame:
    with db.connessione(percorso) as c:
        df = pd.read_sql_query(
            "SELECT uuid, ticker, tipo, soglia, segnale, ripeti, attivo, armato, nota, scade, scattato_il, "
            "scattato_testo, volte, creato FROM avvisi WHERE eliminato IS NULL ORDER BY ticker, creato", c)
    for col in ("ripeti", "attivo", "armato"):
        df[col] = df[col].astype(bool)
    for col in ("segnale", "nota", "scade", "scattato_il", "scattato_testo"):
        df[col] = df[col].astype(object).where(df[col].notna(), None)
    if solo_attivi:
        df = df[df["attivo"]]
    return df.reset_index(drop=True)


def descrivi(a: dict) -> str:
    """La condizione in parole: «VWCE.DE sotto 100,00»."""
    t, s = a["tipo"], a.get("soglia")
    n = (lambda x: f"{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."))
    if t == "sotto":
        return f"{a['ticker']} sotto {n(s)}"
    if t == "sopra":
        return f"{a['ticker']} sopra {n(s)}"
    if t == "perdita_carico":
        return f"{a['ticker']} perde più del {_sg(s)}% sul prezzo medio"
    if t == "guadagno_carico":
        return f"{a['ticker']} guadagna più del {_sg(s)}% sul prezzo medio"
    if t == "variazione":
        return f"{a['ticker']} si muove più del {_sg(s)}% in un giorno"
    if t == "vicino_stop":
        return f"{a['ticker']} a meno del {_sg(s)}% dallo stop"
    nome = "un segnale qualsiasi" if a.get("segnale") in (None, "", QUALSIASI_SEGNALE) else (
        f"il segnale «{motore_segnali.PER_CHIAVE[a['segnale']].nome}»" if a["segnale"] in motore_segnali.PER_CHIAVE
        else f"il segnale {a['segnale']}")
    return f"{a['ticker']}: compare {nome}"


def salva(avviso: dict, percorso=None) -> str:
    tipo = avviso.get("tipo")
    if tipo not in TIPI:
        raise ErroreAvviso("Tipo di avviso non valido.")
    ticker = db.normalizza_ticker(avviso.get("ticker"))
    if not ticker:
        raise ErroreAvviso("Scegli il titolo.")
    soglia = avviso.get("soglia")
    if tipo != "segnale":
        try:
            soglia = float(soglia)
        except (TypeError, ValueError):
            raise ErroreAvviso("Indica la soglia.") from None
        if soglia <= 0:
            raise ErroreAvviso("La soglia deve essere maggiore di zero.")
        if UNITA[tipo] == "%" and soglia >= 100 and tipo != "guadagno_carico":
            raise ErroreAvviso("La percentuale deve essere sotto 100.")
    else:
        soglia = None
        if avviso.get("segnale") not in (None, "", QUALSIASI_SEGNALE) and avviso["segnale"] not in motore_segnali.PER_CHIAVE:
            raise ErroreAvviso("Segnale sconosciuto.")
    scade = avviso.get("scade")
    if scade:
        scade = pd.Timestamp(scade).date()
        if scade < date.today():
            raise ErroreAvviso("La scadenza è già passata.")
    ora = _ora()
    codice = avviso.get("uuid")
    valori = (ticker, tipo, soglia, avviso.get("segnale") or (QUALSIASI_SEGNALE if tipo == "segnale" else None),
              int(bool(avviso.get("ripeti"))), int(avviso.get("attivo", True)), (avviso.get("nota") or "").strip(),
              scade.isoformat() if scade else None)
    with db.connessione(percorso) as c:
        if codice and c.execute("SELECT 1 FROM avvisi WHERE uuid = ?", (codice,)).fetchone():
            c.execute("UPDATE avvisi SET ticker=?, tipo=?, soglia=?, segnale=?, ripeti=?, attivo=?, nota=?, scade=?, "
                      "armato=1, modificato=? WHERE uuid=?", (*valori, ora, codice))
        else:
            codice = db.nuovo_uuid()
            c.execute("INSERT INTO avvisi (uuid, ticker, tipo, soglia, segnale, ripeti, attivo, nota, scade, creato, "
                      "modificato) VALUES (?,?,?,?,?,?,?,?,?,?,?)", (codice, *valori, ora, ora))
    return codice


def elimina(codice: str, percorso=None) -> None:
    with db.connessione(percorso) as c:
        c.execute("UPDATE avvisi SET eliminato = ?, modificato = ? WHERE uuid = ?", (_ora(), _ora(), codice))


def imposta_attivo(codice: str, attivo: bool, percorso=None) -> None:
    with db.connessione(percorso) as c:
        c.execute("UPDATE avvisi SET attivo = ?, armato = 1, modificato = ? WHERE uuid = ?",
                  (int(attivo), _ora(), codice))


# ---------------------------------------------------------------- controllo

def _pc(x: float, segno: bool = False) -> str:
    return (f"{x:+.1f}%" if segno else f"{x:.1f}%").replace(".", ",")


def _sg(x: float) -> str:
    return f"{x:g}".replace(".", ",")


def _stato(a: dict, prezzi: pd.Series, pos: dict | None, segnali_attivi: list[dict] | None,
           quando_seduta: str | None = None) -> tuple[bool, str | None]:
    """(condizione vera?, testo) per un avviso, sull'ultimo prezzo disponibile (anche quello della seduta in
    corso: allora quando_seduta dice l'ora e che è provvisorio)."""
    if a["tipo"] in SERVE_POSIZIONE and pos is None:
        return False, None
    if a["tipo"] == "segnale":
        voluti = [s for s in (segnali_attivi or []) if s.get("giorni_fa", 9) <= 1
                  and a.get("segnale") in (None, "", QUALSIASI_SEGNALE, s["chiave"])]
        if not voluti:
            return False, None
        nomi = ", ".join(s["nome"] for s in voluti)
        return True, f"{a['ticker']}: comparso {nomi}."
    if len(prezzi) == 0:
        return False, None
    p, giorno = float(prezzi.iloc[-1]), prezzi.index[-1]
    quando = quando_seduta or f"(chiusura del {giorno:%d/%m/%Y})"
    n = (lambda x: f"{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."))
    s = a["soglia"]
    if a["tipo"] == "sotto":
        return p < s, f"{a['ticker']} è sceso a {n(p)}, sotto {n(s)} {quando}."
    if a["tipo"] == "sopra":
        return p > s, f"{a['ticker']} è salito a {n(p)}, sopra {n(s)} {quando}."
    if a["tipo"] == "variazione":
        if len(prezzi) < 2:
            return False, None
        v = p / float(prezzi.iloc[-2]) - 1
        return abs(v) * 100 >= s, f"{a['ticker']} {_pc(v * 100, segno=True)} in un giorno {quando}."
    medio = pos["prezzo_medio"]
    if a["tipo"] == "perdita_carico":
        v = p / medio - 1
        return -v * 100 >= s, f"{a['ticker']} perde il {_pc(-v * 100)} sul tuo prezzo medio di {n(medio)} {quando}."
    if a["tipo"] == "guadagno_carico":
        v = p / medio - 1
        return v * 100 >= s, f"{a['ticker']} guadagna il {_pc(v * 100)} sul tuo prezzo medio di {n(medio)} {quando}."
    if a["tipo"] == "vicino_stop":
        livello = pos.get("livello_stop")
        if not livello:
            return False, None
        distanza = (p / livello - 1) * 100
        return distanza <= s, (f"{a['ticker']} è a {_pc(distanza)} dallo stop ({n(livello)}) {quando}." if distanza > 0
                               else f"{a['ticker']} è sotto lo stop ({n(livello)}) {quando}.")
    return False, None


def _con_seduta(ticker: str, prezzi: pd.Series, percorso=None) -> tuple[pd.Series, str | None]:
    """Aggiunge il prezzo della seduta in corso (Yahoo, ritardo ~15 min) se è più recente dell'ultima chiusura
    e nella stessa valuta; la variazione del giorno usa la chiusura precedente data da Yahoo."""
    lv = intraday.prezzo(ticker, percorso)
    if not lv or (len(prezzi) and pd.Timestamp(lv["seduta"]) <= prezzi.index[-1]):
        return prezzi, None
    if lv["valuta"] and lv["valuta"] != operazioni.valuta_titolo(ticker, percorso):
        return prezzi, None
    s = prezzi.copy()
    if lv["precedente"]:
        s.loc[pd.Timestamp(lv["seduta"]) - pd.Timedelta(seconds=1)] = lv["precedente"]
    s.loc[pd.Timestamp(lv["seduta"])] = lv["prezzo"]
    return s.sort_index(), f"(ultimo prezzo {lv['quando']}, provvisorio)"


def controlla(percorso=None, oggi: date | None = None, segnali: dict[str, list[dict]] | None = None) -> list[dict]:
    """Controlla gli avvisi attivi e restituisce quelli scattati ora ({uuid, ticker, testo, nota})."""
    oggi = oggi or date.today()
    avvisi = elenco(percorso, solo_attivi=True)
    if len(avvisi) == 0:
        return []
    v = operazioni.valuta(percorso)
    posizioni = {r["ticker"]: r for r in v.posizioni.to_dict("records")}
    segnali = dict(segnali or {})
    scattati, ora = [], _ora()
    with db.connessione(percorso) as c:
        for a in avvisi.to_dict("records"):
            if a["scade"] and pd.Timestamp(a["scade"]).date() < oggi:
                c.execute("UPDATE avvisi SET attivo = 0, modificato = ? WHERE uuid = ?", (ora, a["uuid"]))
                continue
            if a["tipo"] == "segnale" and a["ticker"] not in segnali:
                try:
                    segnali[a["ticker"]] = motore_segnali.analizza(a["ticker"], percorso, incrocia=False)["attivi"]
                except Exception:  # noqa: BLE001 - un titolo senza storico non deve fermare gli altri
                    segnali[a["ticker"]] = []
            prezzi = db.carica_prezzi(a["ticker"], percorso)
            prezzi, quando_seduta = _con_seduta(a["ticker"], prezzi[prezzi > 0], percorso)
            vero, testo = _stato(a, prezzi, posizioni.get(a["ticker"]), segnali.get(a["ticker"]), quando_seduta)
            stesso_giorno = str(a.get("scattato_il") or "")[:10] == oggi.isoformat()
            if vero and a["armato"] and not (quando_seduta and stesso_giorno):
                # con i prezzi provvisori della seduta un avviso che si ripete scatta al massimo una volta al giorno
                scattati.append({"uuid": a["uuid"], "ticker": a["ticker"], "testo": testo, "nota": a["nota"] or "",
                                 "condizione": descrivi(a)})
                c.execute("UPDATE avvisi SET armato = 0, attivo = ?, scattato_il = ?, scattato_testo = ?, "
                          "volte = volte + 1, modificato = ? WHERE uuid = ?",
                          (int(bool(a["ripeti"])), ora, testo, ora, a["uuid"]))
            elif not vero and not a["armato"]:
                c.execute("UPDATE avvisi SET armato = 1, modificato = ? WHERE uuid = ?", (ora, a["uuid"]))
    return scattati


def recenti(percorso=None, giorni: int = GIORNI_IN_PANORAMICA) -> list[dict]:
    """Avvisi scattati negli ultimi giorni, per «Da guardare oggi»."""
    limite = (datetime.now() - timedelta(days=giorni)).isoformat(timespec="seconds")
    df = elenco(percorso)
    df = df[df["scattato_il"].notna() & (df["scattato_il"] >= limite)]
    return df.sort_values("scattato_il", ascending=False).to_dict("records")

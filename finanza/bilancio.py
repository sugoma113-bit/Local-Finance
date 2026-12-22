"""Bilancio (tappa 8): conti, movimenti, trasferimenti, correzioni del saldo, categorie, budget,
abbonamenti, riepilogo del mese, flussi e patrimonio netto.

Regole:
- gli importi si salvano in centesimi (interi) per non accumulare errori di arrotondamento;
  segno negativo = uscita, positivo = entrata;
- il saldo di un conto parte dal saldo iniziale alla sua data e somma i movimenti da quel giorno;
  i movimenti più vecchi restano come storico ma non cambiano il saldo;
- trasferimenti tra i propri conti e correzioni del saldo non sono né entrate né uscite;
- le categorie «neutre» (Investimenti, Giroconti) contano come soldi spostati, non spesi;
- un rimborso (importo positivo in una categoria di spesa) riduce la spesa di quella categoria.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np
import pandas as pd

from . import db
from .numeri import DATA_MINIMA

TIPI_CONTO = {"corrente": "Conto corrente", "carta": "Carta prepagata", "risparmio": "Conto di risparmio",
              "paypal": "PayPal", "contanti": "Contanti"}
CONTI_SUGGERITI = (
    ("Trade Republic", "Trade Republic", "corrente", "#22C55E"),
    ("Revolut", "Revolut", "corrente", "#60A5FA"),
    ("Poste Italiane", "Poste Italiane", "corrente", "#FBBF24"),
    ("PayPal", "PayPal", "paypal", "#38BDF8"),
    ("Contanti", "", "contanti", "#94A3B8"),
)
FREQUENZE = {"settimanale": ("ogni settimana", 52 / 12), "mensile": ("ogni mese", 1.0),
             "trimestrale": ("ogni 3 mesi", 1 / 3), "semestrale": ("ogni 6 mesi", 1 / 6),
             "annuale": ("ogni anno", 1 / 12)}
SENZA_CATEGORIA = "Senza categoria"
GIROCONTI = "Giroconti"
COLORE_SENZA = "#94A3B8"


class ErroreBilancio(ValueError):
    previsto = True   # errore spiegato all'utente: nel registro basta il messaggio


def cent(euro) -> int:
    return int(round(float(euro) * 100))


def euro(centesimi) -> float:
    return (centesimi or 0) / 100


def _giorno(x) -> date:
    if x is None:
        return date.today()
    return pd.Timestamp(x).date()


# ======================================================================= categorie

def categorie(percorso=None) -> pd.DataFrame:
    with db.connessione(percorso) as c:
        df = pd.read_sql_query("SELECT uuid, nome, tipo, colore, ordine, predefinita FROM categorie "
                               "WHERE eliminato IS NULL ORDER BY tipo DESC, ordine, nome", c)
    return df


def categoria_per_nome(nome: str, percorso=None) -> str | None:
    with db.connessione(percorso) as c:
        r = c.execute("SELECT uuid FROM categorie WHERE nome = ? AND eliminato IS NULL", (nome,)).fetchone()
    return r[0] if r else None


def salva_categoria(nome: str, tipo: str, colore: str, codice: str | None = None, percorso=None) -> str:
    nome = (nome or "").strip()
    if not nome:
        raise ErroreBilancio("Scrivi il nome della categoria.")
    if tipo not in ("uscita", "entrata", "neutro"):
        raise ErroreBilancio("Tipo di categoria non valido.")
    ora = db.adesso()
    with db.connessione(percorso) as c:
        doppia = c.execute("SELECT uuid FROM categorie WHERE lower(nome) = lower(?) AND eliminato IS NULL", (nome,)).fetchone()
        if doppia and doppia[0] != codice:
            raise ErroreBilancio(f"Esiste già una categoria «{nome}».")
        if codice:
            c.execute("UPDATE categorie SET nome=?, tipo=?, colore=?, modificato=? WHERE uuid=?",
                      (nome, tipo, colore, ora, codice))
        else:
            codice = db.nuovo_uuid()
            ordine = c.execute("SELECT COALESCE(MAX(ordine), 0) + 1 FROM categorie").fetchone()[0]
            c.execute("INSERT INTO categorie (uuid, nome, tipo, colore, ordine, creato, modificato) "
                      "VALUES (?,?,?,?,?,?,?)", (codice, nome, tipo, colore, ordine, ora, ora))
    return codice


def elimina_categoria(codice: str, sposta_in: str | None = None, percorso=None) -> int:
    """Elimina una categoria; i suoi movimenti passano a «sposta_in» (o restano senza categoria)."""
    with db.connessione(percorso) as c:
        n = c.execute("UPDATE movimenti SET categoria = ?, modificato = ? WHERE categoria = ?",
                      (sposta_in, db.adesso(), codice)).rowcount
        c.execute("UPDATE abbonamenti SET categoria = ? WHERE categoria = ?", (sposta_in, codice))
        c.execute("DELETE FROM budget WHERE categoria = ?", (codice,))
        c.execute("UPDATE categorie SET eliminato = ?, modificato = ? WHERE uuid = ?", (db.adesso(), db.adesso(), codice))
    return n


# =========================================================================== conti

def conti(percorso=None, archiviati: bool = False) -> pd.DataFrame:
    with db.connessione(percorso) as c:
        df = pd.read_sql_query(
            "SELECT uuid, nome, istituto, tipo, valuta, saldo_iniziale_cent, data_saldo_iniziale, colore, ordine, "
            "archiviato, demo FROM conti WHERE eliminato IS NULL" + ("" if archiviati else " AND archiviato = 0") +
            " ORDER BY ordine, nome", c)
    df["archiviato"] = df["archiviato"].astype(bool)
    df["demo"] = df["demo"].astype(bool)
    return df


COLORI_CONTI = ("#60A5FA", "#22C55E", "#FBBF24", "#F472B6", "#C084FC", "#FB923C", "#2DD4BF", "#F87171")


def _colore_libero(c) -> str:
    """Il primo colore della tavolozza non ancora usato dai conti (così le linee del grafico si distinguono);
    finita la tavolozza, si riparte dal primo a giro."""
    righe = [str(r[0] or "").upper() for r in c.execute("SELECT colore FROM conti WHERE eliminato IS NULL")]
    usati = set(righe)
    return next((x for x in COLORI_CONTI if x.upper() not in usati), COLORI_CONTI[len(righe) % len(COLORI_CONTI)])


def colore_libero(percorso=None) -> str:
    with db.connessione(percorso) as c:
        return _colore_libero(c)


def salva_conto(conto: dict, percorso=None) -> str:
    nome = (conto.get("nome") or "").strip()
    if not nome:
        raise ErroreBilancio("Scrivi il nome del conto.")
    tipo = conto.get("tipo") or "corrente"
    if tipo not in TIPI_CONTO:
        raise ErroreBilancio("Tipo di conto non valido.")
    saldo = cent(conto.get("saldo_iniziale") or 0)
    giorno = _giorno(conto.get("data_saldo_iniziale"))
    if giorno < DATA_MINIMA:
        raise ErroreBilancio("La data del saldo iniziale è troppo vecchia: controlla l'anno.")
    ora = db.adesso()
    codice = conto.get("uuid")
    with db.connessione(percorso) as c:
        doppio = c.execute("SELECT uuid FROM conti WHERE lower(nome) = lower(?) AND eliminato IS NULL", (nome,)).fetchone()
        if doppio and doppio[0] != codice:
            raise ErroreBilancio(f"Esiste già un conto «{nome}».")
        colore = conto.get("colore")
        if not colore and codice:   # modifica senza colore: resta quello di prima
            r = c.execute("SELECT colore FROM conti WHERE uuid = ?", (codice,)).fetchone()
            colore = r[0] if r else None
        colore = colore or _colore_libero(c)
        valori = (nome, (conto.get("istituto") or "").strip(), tipo, saldo, giorno.isoformat(),
                  colore, int(bool(conto.get("demo"))))
        if codice:
            c.execute("UPDATE conti SET nome=?, istituto=?, tipo=?, saldo_iniziale_cent=?, data_saldo_iniziale=?, "
                      "colore=?, demo=?, modificato=? WHERE uuid=?", (*valori, ora, codice))
        else:
            codice = db.nuovo_uuid()
            ordine = c.execute("SELECT COALESCE(MAX(ordine), 0) + 1 FROM conti").fetchone()[0]
            c.execute("INSERT INTO conti (uuid, nome, istituto, tipo, saldo_iniziale_cent, data_saldo_iniziale, "
                      "colore, demo, ordine, creato, modificato) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                      (codice, *valori, ordine, ora, ora))
    return codice


def crea_conti_suggeriti(nomi: list[str], saldi: dict[str, float] | None = None, giorno=None, percorso=None) -> int:
    """Crea i conti scelti tra quelli suggeriti (Trade Republic, Revolut, Poste Italiane, PayPal, Contanti)."""
    esistenti = set(conti(percorso, archiviati=True)["nome"].str.lower())
    n = 0
    for nome, istituto, tipo, colore in CONTI_SUGGERITI:
        if nome in nomi and nome.lower() not in esistenti:
            salva_conto({"nome": nome, "istituto": istituto, "tipo": tipo, "colore": colore,
                         "saldo_iniziale": (saldi or {}).get(nome, 0), "data_saldo_iniziale": giorno}, percorso)
            n += 1
    return n


def archivia_conto(codice: str, archiviato: bool = True, percorso=None) -> None:
    with db.connessione(percorso) as c:
        c.execute("UPDATE conti SET archiviato = ?, modificato = ? WHERE uuid = ?", (int(archiviato), db.adesso(), codice))


def elimina_conto(codice: str, percorso=None) -> None:
    """Solo per conti senza movimenti: gli altri si archiviano, così lo storico resta."""
    with db.connessione(percorso) as c:
        if c.execute("SELECT 1 FROM movimenti WHERE conto = ? AND eliminato IS NULL LIMIT 1", (codice,)).fetchone():
            raise ErroreBilancio("Il conto ha dei movimenti: archivialo invece di eliminarlo, così lo storico resta.")
        c.execute("UPDATE conti SET eliminato = ?, modificato = ? WHERE uuid = ?", (db.adesso(), db.adesso(), codice))


# ======================================================================== movimenti

COLONNE_MOVIMENTI = ["uuid", "conto", "data", "importo_cent", "descrizione", "controparte", "categoria", "tipo",
                     "collegato", "nota", "etichette", "origine", "abbonamento"]


def movimenti(percorso=None, dal=None, al=None, conto: str | None = None) -> pd.DataFrame:
    """Movimenti validi con nome del conto e della categoria, dal più recente."""
    condizioni, parametri = ["m.eliminato IS NULL", "co.eliminato IS NULL"], []
    if dal is not None:
        condizioni.append("m.data >= ?")
        parametri.append(_giorno(dal).isoformat())
    if al is not None:
        condizioni.append("m.data <= ?")
        parametri.append(_giorno(al).isoformat())
    if conto:
        condizioni.append("m.conto = ?")
        parametri.append(conto)
    with db.connessione(percorso) as c:
        df = pd.read_sql_query(
            "SELECT m.uuid, m.conto, co.nome AS nome_conto, co.colore AS colore_conto, co.demo AS demo, m.data, "
            "m.importo_cent, m.descrizione, m.controparte, m.categoria, ca.nome AS nome_categoria, "
            "ca.colore AS colore_categoria, ca.tipo AS tipo_categoria, m.tipo, m.collegato, m.nota, m.etichette, "
            "m.origine, m.abbonamento FROM movimenti m JOIN conti co ON co.uuid = m.conto "
            "LEFT JOIN categorie ca ON ca.uuid = m.categoria AND ca.eliminato IS NULL WHERE "
            + " AND ".join(condizioni) + " ORDER BY m.data DESC, m.creato DESC", c, params=parametri)
    df["data"] = pd.to_datetime(df["data"]).dt.date
    df["importo"] = df["importo_cent"] / 100
    df["demo"] = df["demo"].fillna(0).astype(bool)
    for col in ("descrizione", "controparte", "nota", "etichette", "nome_categoria"):
        df[col] = df[col].fillna("")
    return df


def salva_movimento(m: dict, percorso=None) -> str:
    """Movimento normale (entrata o uscita). L'importo è in euro: negativo = uscita."""
    if not m.get("conto"):
        raise ErroreBilancio("Scegli il conto.")
    try:
        importo = cent(m.get("importo"))
    except (TypeError, ValueError):
        raise ErroreBilancio("Importo non valido.") from None
    if importo == 0:
        raise ErroreBilancio("L'importo non può essere zero.")
    giorno = _giorno(m.get("data"))
    if giorno > date.today() + timedelta(days=366):
        raise ErroreBilancio("La data è troppo nel futuro.")
    if giorno < DATA_MINIMA:
        raise ErroreBilancio(f"La data è troppo vecchia: controlla l'anno (prima del {DATA_MINIMA:%d/%m/%Y} non "
                             "si possono registrare movimenti).")
    etichette = ", ".join(sorted({e.strip().lower() for e in str(m.get("etichette") or "").split(",") if e.strip()}))
    ora = db.adesso()
    codice = m.get("uuid")
    valori = (m["conto"], giorno.isoformat(), importo, (m.get("descrizione") or "").strip(),
              (m.get("controparte") or "").strip(), m.get("categoria") or None,
              "confermata" if m.get("categoria") else "da_controllare", (m.get("nota") or "").strip(),
              etichette or None, m.get("abbonamento"))
    with db.connessione(percorso) as c:
        if codice and c.execute("SELECT 1 FROM movimenti WHERE uuid = ?", (codice,)).fetchone():
            c.execute("UPDATE movimenti SET conto=?, data=?, importo_cent=?, descrizione=?, controparte=?, categoria=?, "
                      "stato_categoria=?, nota=?, etichette=?, abbonamento=?, modificato=? WHERE uuid=?",
                      (*valori, ora, codice))
        else:
            codice = db.nuovo_uuid()
            c.execute("INSERT INTO movimenti (uuid, conto, data, importo_cent, descrizione, controparte, categoria, "
                      "stato_categoria, nota, etichette, abbonamento, tipo, origine, creato, modificato) "
                      "VALUES (?,?,?,?,?,?,?,?,?,?,?,'normale','manuale',?,?)", (codice, *valori, ora, ora))
    return codice


def salva_trasferimento(da: str, a: str, importo_euro: float, giorno=None, nota: str = "", codice: str | None = None,
                        percorso=None) -> str:
    """Due movimenti collegati: esce da «da», entra in «a». Non sono né entrate né uscite."""
    if not da or not a or da == a:
        raise ErroreBilancio("Scegli due conti diversi.")
    importo = abs(cent(importo_euro))
    if importo == 0:
        raise ErroreBilancio("L'importo non può essere zero.")
    giorno = _giorno(giorno).isoformat()
    ora = db.adesso()
    with db.connessione(percorso) as c:
        nomi = dict(c.execute("SELECT uuid, nome FROM conti WHERE uuid IN (?,?)", (da, a)).fetchall())
        if codice:
            altro = c.execute("SELECT collegato FROM movimenti WHERE uuid = ?", (codice,)).fetchone()
            c.execute("DELETE FROM movimenti WHERE uuid IN (?,?)", (codice, altro[0] if altro else None))
        uscita, entrata = codice or db.nuovo_uuid(), db.nuovo_uuid()
        for u, conto, segno, altro_conto, collegato in ((uscita, da, -1, a, entrata), (entrata, a, 1, da, uscita)):
            verso = "verso" if segno < 0 else "da"
            c.execute("INSERT INTO movimenti (uuid, conto, data, importo_cent, descrizione, tipo, collegato, nota, "
                      "stato_categoria, origine, creato, modificato) VALUES (?,?,?,?,?,'trasferimento',?,?, "
                      "'confermata','manuale',?,?)",
                      (u, conto, giorno, segno * importo, f"Trasferimento {verso} {nomi.get(altro_conto, '?')}",
                       collegato, nota.strip(), ora, ora))
    return uscita


def elimina_movimento(codice: str, percorso=None) -> None:
    """Elimina (in modo recuperabile) il movimento e, per un trasferimento, anche la sua metà collegata."""
    with db.connessione(percorso) as c:
        r = c.execute("SELECT collegato FROM movimenti WHERE uuid = ?", (codice,)).fetchone()
        ora = db.adesso()
        for u in (codice, r[0] if r else None):
            if u:
                c.execute("UPDATE movimenti SET eliminato = ?, modificato = ? WHERE uuid = ?", (ora, ora, u))


def saldo(conto: str, al=None, percorso=None) -> float:
    al = _giorno(al).isoformat()
    with db.connessione(percorso) as c:
        r = c.execute("SELECT saldo_iniziale_cent, COALESCE(data_saldo_iniziale, '0000-01-01') FROM conti WHERE uuid = ?",
                      (conto,)).fetchone()
        if not r:
            raise ErroreBilancio("Conto non trovato.")
        somma = c.execute("SELECT COALESCE(SUM(importo_cent), 0) FROM movimenti WHERE conto = ? AND eliminato IS NULL "
                          "AND data >= ? AND data <= ?", (conto, r[1], al)).fetchone()[0]
    return euro(r[0] + somma)


def saldi(percorso=None, al=None) -> pd.DataFrame:
    df = conti(percorso)
    df["saldo"] = [saldo(u, al, percorso) for u in df["uuid"]]
    return df


def imposta_saldo(conto: str, saldo_reale: float, giorno=None, percorso=None) -> float:
    """Allinea il saldo a quello reale (dall'app della banca) con un movimento di correzione. Restituisce la
    differenza registrata (0 se era già giusto)."""
    giorno = _giorno(giorno)
    diff = cent(saldo_reale) - cent(saldo(conto, giorno, percorso))
    if diff == 0:
        return 0.0
    ora = db.adesso()
    with db.connessione(percorso) as c:
        c.execute("INSERT INTO movimenti (uuid, conto, data, importo_cent, descrizione, tipo, stato_categoria, origine, "
                  "creato, modificato) VALUES (?,?,?,?,'Correzione del saldo','correzione','confermata','manuale',?,?)",
                  (db.nuovo_uuid(), conto, giorno.isoformat(), diff, ora, ora))
    return euro(diff)


def serie_saldi(percorso=None, fino_a=None) -> pd.DataFrame:
    """Saldo giorno per giorno di ogni conto (colonne = nomi dei conti) e totale.

    Prima del saldo iniziale, se ci sono movimenti importati, il saldo si ricostruisce all'indietro
    (saldo iniziale meno i movimenti successivi): è il caso tipico di chi scrive il saldo di oggi e importa
    l'estratto dei mesi passati. In attrs["ricostruiti"] i conti ricostruiti, con la data del saldo iniziale."""
    df = conti(percorso)
    if len(df) == 0:
        return pd.DataFrame()
    fine = pd.Timestamp(_giorno(fino_a))
    m = movimenti(percorso, al=fine.date())
    if len(m):
        m = m[m["conto"].isin(set(df["uuid"]))]   # solo i conti attivi decidono da quando parte la serie
    date_mov = pd.to_datetime(m["data"]) if len(m) else pd.Series(dtype="datetime64[ns]")
    inizio = pd.Timestamp(min(df["data_saldo_iniziale"].dropna(), default=date.today().isoformat()))
    if len(m):
        inizio = min(inizio, date_mov.min() - pd.Timedelta(days=1))
    if inizio > fine:
        inizio = fine
    giorni = pd.date_range(inizio, fine, freq="D")
    esito, ricostruiti, costanti = {}, {}, {}
    for r in df.to_dict("records"):
        partenza = pd.Timestamp(r["data_saldo_iniziale"] or inizio.date())
        del_conto = m[m["conto"] == r["uuid"]] if len(m) else m
        date_conto = date_mov[m["conto"] == r["uuid"]] if len(m) else date_mov
        dopo = del_conto[date_conto >= partenza]
        giornaliero = dopo.groupby(pd.to_datetime(dopo["data"]))["importo_cent"].sum().reindex(giorni, fill_value=0)
        s_ = (r["saldo_iniziale_cent"] + giornaliero.cumsum()) / 100
        prima = del_conto[date_conto < partenza]
        if len(prima):
            # fine del giorno g < partenza: saldo iniziale meno i movimenti tra g (escluso) e la partenza (esclusa)
            per_giorno = prima.groupby(pd.to_datetime(prima["data"]))["importo_cent"].sum()
            per_giorno = per_giorno.reindex(giorni, fill_value=0)
            dopo_g = per_giorno[::-1].cumsum()[::-1].shift(-1, fill_value=0)   # somma dei giorni successivi a g
            indietro = (r["saldo_iniziale_cent"] - dopo_g) / 100
            maschera = giorni < partenza
            s_[maschera] = indietro[maschera]
            # prima del movimento più vecchio il saldo resta quello ricostruito (niente buchi né salti nel totale)
            primo = pd.to_datetime(prima["data"]).min() - pd.Timedelta(days=1)
            if (giorni < primo).any():
                s_[giorni < primo] = s_[giorni == primo].iloc[0] if (giorni == primo).any() else s_[giorni >= primo].iloc[0]
            ricostruiti[r["nome"]] = partenza.date()
        else:
            # nessun movimento prima del saldo iniziale: lo considero costante (niente salti finti nel totale)
            s_[giorni < partenza] = r["saldo_iniziale_cent"] / 100
            if partenza > giorni[0]:
                costanti[r["nome"]] = partenza.date()
        esito[r["nome"]] = s_
    out = pd.DataFrame(esito, index=giorni)
    out["totale"] = out.sum(axis=1)
    out.attrs["ricostruiti"] = ricostruiti
    out.attrs["costanti"] = costanti if ricostruiti else {}
    return out


def serie_patrimonio(percorso=None) -> pd.DataFrame:
    """Patrimonio netto nel tempo: conti + investimenti (valore del portafoglio), giorno per giorno."""
    from . import operazioni
    conti_s = serie_saldi(percorso)
    port = operazioni.serie_valore(percorso)
    if len(conti_s) == 0 and len(port) == 0:
        return pd.DataFrame(columns=["conti", "investimenti", "totale"])
    inizi = [s.index[0] for s in (conti_s, port) if len(s)]
    giorni = pd.date_range(min(inizi), pd.Timestamp(date.today()), freq="D")
    c = conti_s["totale"].reindex(giorni).ffill().fillna(0.0) if len(conti_s) else pd.Series(0.0, index=giorni)
    i = port["valore"].reindex(giorni).ffill().fillna(0.0) if len(port) else pd.Series(0.0, index=giorni)
    return pd.DataFrame({"conti": c, "investimenti": i, "totale": c + i})


# ================================================================ riepilogo del mese

@dataclass
class Riepilogo:
    anno: int
    mese: int
    entrate: float
    uscite: float
    investito: float
    risparmio: float
    tasso_risparmio: float | None
    spese: pd.DataFrame        # per categoria: nome, colore, importo, budget, quota, media_3_mesi
    entrate_cat: pd.DataFrame  # per categoria
    movimenti: int
    da_controllare: int


def _mese(anno: int, mese: int) -> tuple[date, date]:
    return date(anno, mese, 1), date(anno, mese, calendar.monthrange(anno, mese)[1])


def _mese_prima(anno: int, mese: int, quanti: int = 1) -> tuple[int, int]:
    t = pd.Timestamp(anno, mese, 1) - pd.DateOffset(months=quanti)
    return t.year, t.month


def _per_categoria(m: pd.DataFrame) -> pd.DataFrame:
    """Somma per categoria dei movimenti normali (escluse le categorie neutre)."""
    m = m[(m["tipo"] == "normale") & (m["tipo_categoria"].fillna("") != "neutro")].copy()
    if len(m) == 0:
        return pd.DataFrame(columns=["categoria", "nome", "colore", "tipo", "importo"])
    senza = m["categoria"].isna()
    m.loc[senza, "tipo_categoria"] = np.where(m.loc[senza, "importo_cent"] > 0, "entrata", "uscita")
    m.loc[senza, "nome_categoria"] = SENZA_CATEGORIA
    m.loc[senza, "colore_categoria"] = COLORE_SENZA
    m["chiave"] = m["categoria"].fillna("__senza__" + m["tipo_categoria"])
    g = m.groupby("chiave").agg(nome=("nome_categoria", "first"), colore=("colore_categoria", "first"),
                                tipo=("tipo_categoria", "first"), importo=("importo_cent", "sum")).reset_index()
    g["importo"] = g["importo"] / 100
    g["categoria"] = g["chiave"].where(~g["chiave"].str.startswith("__senza__"), None)
    return g.drop(columns="chiave")


def budget(percorso=None) -> dict[str, float]:
    with db.connessione(percorso) as c:
        return {k: v / 100 for k, v in c.execute("SELECT categoria, importo_cent FROM budget")}


def imposta_budget(categoria: str, importo_mensile: float | None, percorso=None) -> None:
    with db.connessione(percorso) as c:
        if not importo_mensile:
            c.execute("DELETE FROM budget WHERE categoria = ?", (categoria,))
        else:
            if importo_mensile < 0:
                raise ErroreBilancio("Il budget non può essere negativo.")
            c.execute("INSERT INTO budget (categoria, importo_cent, modificato) VALUES (?,?,?) ON CONFLICT(categoria) "
                      "DO UPDATE SET importo_cent = excluded.importo_cent, modificato = excluded.modificato",
                      (categoria, cent(importo_mensile), db.adesso()))


def totali_periodo(dal: date, al: date, percorso=None) -> tuple[float, float]:
    """(entrate, uscite) fra due date, con le stesse regole del riepilogo del mese."""
    g = _per_categoria(movimenti(percorso, dal, al))
    entrate = float(g[g["tipo"] == "entrata"]["importo"].sum())
    uscite = -float(g[g["tipo"] == "uscita"]["importo"].sum())
    return entrate + 0.0, uscite + 0.0


def stessi_giorni_mese_prima(oggi: date, percorso=None) -> tuple[int, int, float, float]:
    """Mese precedente dal giorno 1 allo stesso giorno di oggi: (anno, mese, entrate, uscite).
    Serve a confrontare un mese ancora in corso con un periodo di uguale lunghezza."""
    a, m = _mese_prima(oggi.year, oggi.month)
    giorno = min(oggi.day, calendar.monthrange(a, m)[1])
    return (a, m, *totali_periodo(date(a, m, 1), date(a, m, giorno), percorso))


def riepilogo(anno: int, mese: int, percorso=None) -> Riepilogo:
    dal, al = _mese(anno, mese)
    m = movimenti(percorso, dal, al)
    g = _per_categoria(m)
    spese = g[g["tipo"] == "uscita"].copy().reset_index(drop=True)
    spese["importo"] = -spese["importo"]           # spese positive; un rimborso le riduce
    entrate = g[g["tipo"] == "entrata"].copy()
    # media degli ultimi 3 mesi per categoria
    a3, m3 = _mese_prima(anno, mese, 3)
    prima = movimenti(percorso, date(a3, m3, 1), dal - timedelta(days=1))
    gp = _per_categoria(prima)
    medie = {(r["categoria"] or "__" + r["tipo"]): -r["importo"] / 3 for r in gp.to_dict("records") if r["tipo"] == "uscita"}
    b = budget(percorso)
    spese["budget"] = [b.get(c) if c else None for c in spese["categoria"]]
    spese["media_3_mesi"] = [medie.get(c or "__uscita", 0.0) for c in spese["categoria"]]
    # categorie con budget ma nessuna spesa nel mese
    nomi = categorie(percorso).set_index("uuid")
    for c, v in b.items():
        if c not in set(spese["categoria"].dropna()) and c in nomi.index:
            spese.loc[len(spese)] = {"categoria": c, "nome": nomi.loc[c, "nome"], "colore": nomi.loc[c, "colore"],
                                     "tipo": "uscita", "importo": 0.0, "budget": v, "media_3_mesi": medie.get(c, 0.0)}
    spese = spese.sort_values("importo", ascending=False).reset_index(drop=True)
    tot_uscite = float(spese["importo"].sum())
    tot_entrate = float(entrate["importo"].sum())
    spese["quota"] = spese["importo"] / tot_uscite if tot_uscite > 0 else 0.0
    normali = m[m["tipo"] == "normale"]
    # i giroconti (soldi spostati tra conti propri) non sono investimenti
    neutri = normali[(normali["tipo_categoria"].fillna("") == "neutro") & (normali["nome_categoria"] != GIROCONTI)]
    investito = -float(neutri["importo_cent"].sum()) / 100 + 0.0
    risparmio = tot_entrate - tot_uscite
    return Riepilogo(anno, mese, tot_entrate, tot_uscite, investito, risparmio,
                     risparmio / tot_entrate if tot_entrate > 0 else None,
                     spese, entrate.sort_values("importo", ascending=False).reset_index(drop=True),
                     int(len(normali)), int(normali["categoria"].isna().sum()))


def _totali_mese(m: pd.DataFrame) -> dict:
    """Entrate, uscite, risparmio e investito di un insieme di movimenti (stesse regole del riepilogo)."""
    g = _per_categoria(m)
    entrate = float(g[g["tipo"] == "entrata"]["importo"].sum())
    uscite = -float(g[g["tipo"] == "uscita"]["importo"].sum())
    normali = m[m["tipo"] == "normale"]
    neutri = normali[(normali["tipo_categoria"].fillna("") == "neutro") & (normali["nome_categoria"] != GIROCONTI)]
    investito = -float(neutri["importo_cent"].sum()) / 100
    return {"entrate": entrate + 0.0, "uscite": uscite + 0.0, "risparmio": entrate - uscite,
            "investito": investito + 0.0, "movimenti": int(len(normali))}


def totali_mesi(anno: int, mese: int, mesi: int = 12, percorso=None) -> list[dict]:
    """Per ognuno degli ultimi «mesi» mesi fino a quello indicato: anno, mese, entrate, uscite, risparmio,
    investito e numero di movimenti. Una sola lettura dei movimenti e un solo raggruppamento per tutto
    il periodo; le regole sono quelle del riepilogo (_totali_mese), riga per riga."""
    a0, m0 = _mese_prima(anno, mese, mesi - 1)
    m = movimenti(percorso, date(a0, m0, 1), _mese(anno, mese)[1])
    chiave = [(d.year, d.month) for d in m["data"]]
    m = m.assign(_chiave=pd.Series(chiave, index=m.index, dtype=object))
    normali = m[m["tipo"] == "normale"]
    cat = normali["tipo_categoria"].fillna("")
    # entrate e uscite: categorie non neutre; senza categoria decide il segno
    conta = normali[cat != "neutro"]
    tipo = np.where(conta["categoria"].isna(), np.where(conta["importo_cent"] > 0, "entrata", "uscita"),
                    conta["tipo_categoria"].fillna(""))
    somme = conta.assign(_tipo=tipo).groupby(["_chiave", "_tipo"])["importo_cent"].sum()
    neutri = normali[(cat == "neutro") & (normali["nome_categoria"] != GIROCONTI)]
    investito = neutri.groupby("_chiave")["importo_cent"].sum()
    quanti = normali.groupby("_chiave").size()
    esito = []
    for k in range(mesi - 1, -1, -1):
        a, mm = _mese_prima(anno, mese, k)
        e = float(somme.get(((a, mm), "entrata"), 0)) / 100
        u = -float(somme.get(((a, mm), "uscita"), 0)) / 100
        esito.append({"anno": a, "mese": mm, "entrate": e + 0.0, "uscite": u + 0.0, "risparmio": e - u,
                      "investito": -float(investito.get((a, mm), 0)) / 100 + 0.0,
                      "movimenti": int(quanti.get((a, mm), 0))})
    return esito


def andamento_mensile(anno: int, mese: int, mesi: int = 12, percorso=None) -> pd.DataFrame:
    """Entrate, uscite e risparmio degli ultimi «mesi» mesi fino a quello indicato."""
    righe = [{"mese": pd.Timestamp(t["anno"], t["mese"], 1), "entrate": t["entrate"], "uscite": t["uscite"],
              "risparmio": t["risparmio"], "investito": t["investito"]}
             for t in totali_mesi(anno, mese, mesi, percorso)]
    return pd.DataFrame(righe, columns=["mese", "entrate", "uscite", "risparmio", "investito"]).set_index("mese")


def flussi(r: Riepilogo) -> dict:
    """Dati per il grafico dei flussi: sorgenti (entrate) → destinazioni (spese, investito, risparmio)."""
    sorgenti = [(x["nome"], float(x["importo"]), x["colore"]) for x in r.entrate_cat.to_dict("records") if x["importo"] > 0]
    destinazioni = [(x["nome"], float(x["importo"]), x["colore"]) for x in r.spese.to_dict("records") if x["importo"] > 0]
    if r.investito > 0:
        destinazioni.append(("Investito", r.investito, "#0EA5E9"))
    resto = sum(s[1] for s in sorgenti) - sum(d[1] for d in destinazioni)
    if resto > 0.005:
        destinazioni.append(("Risparmio", resto, "#22C55E"))
    elif resto < -0.005:
        sorgenti.append(("Dai risparmi", -resto, "#F59E0B"))
    return {"sorgenti": sorgenti, "destinazioni": destinazioni}


# ======================================================================= abbonamenti

def abbonamenti(percorso=None, tutti: bool = False) -> pd.DataFrame:
    with db.connessione(percorso) as c:
        df = pd.read_sql_query(
            "SELECT a.uuid, a.nome, a.importo_cent, a.frequenza, a.prossimo_rinnovo, a.conto, co.nome AS nome_conto, "
            "a.categoria, ca.nome AS nome_categoria, a.fine_prova, a.nota, a.attivo, a.demo FROM abbonamenti a "
            "LEFT JOIN conti co ON co.uuid = a.conto LEFT JOIN categorie ca ON ca.uuid = a.categoria "
            "WHERE a.eliminato IS NULL" + ("" if tutti else " AND a.attivo = 1") + " ORDER BY a.prossimo_rinnovo, a.nome", c)
    df["importo"] = df["importo_cent"] / 100
    df["al_mese"] = [r["importo"] * FREQUENZE.get(r["frequenza"], ("", 1))[1] for r in df.to_dict("records")]
    df["attivo"] = df["attivo"].astype(bool)
    df["demo"] = df["demo"].astype(bool)
    for col in ("prossimo_rinnovo", "fine_prova"):
        df[col] = pd.to_datetime(df[col]).dt.date
        df[col] = df[col].astype(object).where(df[col].notna(), None)
    df["nota"] = df["nota"].fillna("")
    for col in ("conto", "nome_conto", "categoria", "nome_categoria"):   # NaN di pandas → None (mai «nan»)
        df[col] = df[col].astype(object).where(df[col].notna(), None)
    return df


def salva_abbonamento(a: dict, percorso=None) -> str:
    nome = (a.get("nome") or "").strip()
    if not nome:
        raise ErroreBilancio("Scrivi il nome dell'abbonamento.")
    try:
        importo = abs(cent(a.get("importo")))
    except (TypeError, ValueError):
        raise ErroreBilancio("Importo non valido.") from None
    if importo == 0:
        raise ErroreBilancio("L'importo non può essere zero.")
    if a.get("frequenza", "mensile") not in FREQUENZE:
        raise ErroreBilancio("Frequenza non valida.")
    ora = db.adesso()
    codice = a.get("uuid")
    rinnovo = _giorno(a["prossimo_rinnovo"]).isoformat() if a.get("prossimo_rinnovo") else None
    prova = _giorno(a["fine_prova"]).isoformat() if a.get("fine_prova") else None
    valori = (nome, importo, a.get("frequenza", "mensile"), rinnovo, a.get("conto"),
              a.get("categoria") or categoria_per_nome("Abbonamenti", percorso), prova, (a.get("nota") or "").strip(),
              int(a.get("attivo", True)), int(bool(a.get("demo"))))
    with db.connessione(percorso) as c:
        if codice:
            precedente = c.execute("SELECT prossimo_rinnovo, frequenza FROM abbonamenti WHERE uuid = ?",
                                   (codice,)).fetchone()
            c.execute("UPDATE abbonamenti SET nome=?, importo_cent=?, frequenza=?, prossimo_rinnovo=?, conto=?, categoria=?, "
                      "fine_prova=?, nota=?, attivo=?, demo=?, modificato=? WHERE uuid=?", (*valori, ora, codice))
            # rinnovo o frequenza cambiati da te: il giorno del mese si riprende dalla data del prossimo rinnovo
            if rinnovo and (precedente is None or precedente[0] != rinnovo or precedente[1] != valori[2]):
                c.execute("UPDATE abbonamenti SET giorno_rinnovo = ? WHERE uuid = ?", (int(rinnovo[8:10]), codice))
        else:
            codice = db.nuovo_uuid()
            c.execute("INSERT INTO abbonamenti (uuid, nome, importo_cent, frequenza, prossimo_rinnovo, conto, categoria, "
                      "fine_prova, nota, attivo, demo, creato, modificato, giorno_rinnovo) "
                      "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (codice, *valori, ora, ora, int(rinnovo[8:10]) if rinnovo else None))
    return codice


def abbonamenti_con_nome(nome: str, escluso: str | None = None, percorso=None) -> list[str]:
    """Abbonamenti attivi con lo stesso nome (maiuscole e spazi a parte): per avvisare dei doppioni."""
    chiave = " ".join(str(nome or "").lower().split())
    df = abbonamenti(percorso)
    return [r["nome"] for r in df.to_dict("records")
            if " ".join(r["nome"].lower().split()) == chiave and r["uuid"] != escluso]


def elimina_abbonamento(codice: str, percorso=None) -> None:
    with db.connessione(percorso) as c:
        c.execute("UPDATE abbonamenti SET eliminato = ?, modificato = ? WHERE uuid = ?", (db.adesso(), db.adesso(), codice))


_PASSI = {"settimanale": pd.DateOffset(weeks=1), "mensile": pd.DateOffset(months=1),
          "trimestrale": pd.DateOffset(months=3), "semestrale": pd.DateOffset(months=6),
          "annuale": pd.DateOffset(years=1)}
_GIORNI_PERIODO = {"settimanale": 7, "mensile": 30, "trimestrale": 91, "semestrale": 182, "annuale": 365}


def _avanza(giorno: date, frequenza: str, giorno_mese: int | None = None) -> date:
    """La scadenza successiva. Con «giorno_mese» (il giorno del primo rinnovo) un rinnovo al 31 torna al 31
    nei mesi che lo hanno invece di scivolare per sempre al 28."""
    prossimo = (pd.Timestamp(giorno) + _PASSI[frequenza]).date()
    if giorno_mese and frequenza != "settimanale":
        ultimo = calendar.monthrange(prossimo.year, prossimo.month)[1]
        prossimo = prossimo.replace(day=min(int(giorno_mese), ultimo))
    return prossimo


class GiaPagato(ErroreBilancio):
    """C'è già un pagamento recente di questo abbonamento: serve una conferma per registrarne un altro."""

    def __init__(self, messaggio: str, giorno: date):
        super().__init__(messaggio)
        self.giorno = giorno


def giorno_pagamento_proposto(previsto: date | None, oggi: date | None = None) -> date:
    """Il rinnovo previsto se cade entro una settimana da oggi (prima o dopo), altrimenti oggi."""
    oggi = oggi or date.today()
    if previsto and abs((previsto - oggi).days) <= 7:
        return min(previsto, oggi)   # mai nel futuro
    return oggi


def registra_pagamento(codice: str, giorno=None, percorso=None, conto: str | None = None,
                       forza: bool = False) -> str:
    """Registra il pagamento del rinnovo come uscita sul conto dell'abbonamento e sposta il prossimo rinnovo.

    Senza conto: se c'è un solo conto si usa quello (e lo si ricorda), altrimenti serve sceglierlo. Se lo stesso
    abbonamento risulta già pagato da poco (metà del periodo) solleva GiaPagato, a meno di forza=True: così un
    doppio clic non registra due pagamenti e non sposta il rinnovo di due periodi."""
    a = abbonamenti(percorso, tutti=True).set_index("uuid").loc[codice]
    conto = conto or a["conto"]
    if not conto:
        attivi = conti(percorso)
        if len(attivi) == 1:
            conto = attivi["uuid"].iloc[0]
        else:
            raise ErroreBilancio("Indica su quale conto viene addebitato l'abbonamento.")
    previsto = a["prossimo_rinnovo"]
    giorno = _giorno(giorno) if giorno else giorno_pagamento_proposto(previsto)
    if not forza:
        finestra = max(3, _GIORNI_PERIODO.get(a["frequenza"], 30) // 2)
        with db.connessione(percorso) as c:
            ultimo = c.execute("SELECT MAX(data) FROM movimenti WHERE abbonamento = ? AND eliminato IS NULL",
                               (codice,)).fetchone()[0]
        if ultimo and abs((date.fromisoformat(ultimo) - giorno).days) < finestra:
            quando = date.fromisoformat(ultimo)
            raise GiaPagato(f"Hai già registrato un pagamento di {a['nome']} il {quando:%d/%m/%Y}.", quando)
    mov = salva_movimento({"conto": conto, "data": giorno, "importo": -a["importo"], "descrizione": a["nome"],
                           "controparte": a["nome"], "categoria": a["categoria"], "abbonamento": codice}, percorso)
    with db.connessione(percorso) as c:
        giorno_mese = c.execute("SELECT giorno_rinnovo FROM abbonamenti WHERE uuid = ?", (codice,)).fetchone()[0]
    prossimo = _avanza(previsto or giorno, a["frequenza"], giorno_mese)  # il calendario dei rinnovi resta quello
    while prossimo <= giorno and previsto and previsto < giorno - timedelta(days=_GIORNI_PERIODO[a["frequenza"]]):
        # rinnovo rimasto molto indietro: il prossimo è la prima data del calendario dopo il pagamento
        prossimo = _avanza(prossimo, a["frequenza"], giorno_mese)
    with db.connessione(percorso) as c:
        c.execute("UPDATE abbonamenti SET prossimo_rinnovo = ?, conto = COALESCE(conto, ?), modificato = ? "
                  "WHERE uuid = ?", (prossimo.isoformat(), conto, db.adesso(), codice))
    return mov


def annulla_pagamento(movimento: str, rinnovo_prima: date | None, codice: str, percorso=None,
                      rinnovo_dopo: date | None = None) -> None:
    """Annulla un pagamento appena registrato: elimina il movimento e rimette il rinnovo di prima (solo se nel
    frattempo non l'hai cambiato tu)."""
    elimina_movimento(movimento, percorso)
    with db.connessione(percorso) as c:
        attuale = c.execute("SELECT prossimo_rinnovo FROM abbonamenti WHERE uuid = ?", (codice,)).fetchone()
        if rinnovo_dopo is None or (attuale and attuale[0] == rinnovo_dopo.isoformat()):
            c.execute("UPDATE abbonamenti SET prossimo_rinnovo = ?, modificato = ? WHERE uuid = ?",
                      (rinnovo_prima.isoformat() if rinnovo_prima else None, db.adesso(), codice))


def totale_abbonamenti(percorso=None) -> dict:
    df = abbonamenti(percorso)
    al_mese = float(df["al_mese"].sum()) if len(df) else 0.0
    return {"al_mese": al_mese, "all_anno": al_mese * 12, "quanti": int(len(df))}


def scadenze_abbonamenti(giorni: int = 7, oggi: date | None = None, percorso=None) -> list[dict]:
    """Rinnovi e fine delle prove gratuite nei prossimi «giorni» (e rinnovi già passati da registrare)."""
    oggi = oggi or date.today()
    limite = oggi + timedelta(days=giorni)
    esito = []
    for a in abbonamenti(percorso).to_dict("records"):
        if a["fine_prova"] and oggi <= a["fine_prova"] <= limite:
            esito.append({"tipo": "prova", "giorno": a["fine_prova"], **a})
        elif a["prossimo_rinnovo"] and a["prossimo_rinnovo"] <= limite:
            esito.append({"tipo": "passato" if a["prossimo_rinnovo"] < oggi else "rinnovo",
                          "giorno": a["prossimo_rinnovo"], **a})
    return sorted(esito, key=lambda x: x["giorno"])


# ============================================================ dati dimostrativi

def crea_demo(oggi: date | None = None, percorso=None) -> dict:
    """Tre conti e circa sei mesi di movimenti inventati, più qualche abbonamento (tutto segnato DEMO)."""
    oggi = oggi or date.today()
    rng = np.random.default_rng(21)
    inizio = (pd.Timestamp(oggi) - pd.DateOffset(months=6)).replace(day=1).date()
    ids = {}
    for nome, istituto, tipo, colore, iniziale in (("Revolut (DEMO)", "Revolut", "corrente", "#60A5FA", 1200.0),
                                                    ("Trade Republic (DEMO)", "Trade Republic", "corrente", "#22C55E", 3000.0),
                                                    ("Contanti (DEMO)", "", "contanti", "#94A3B8", 150.0)):
        ids[istituto or "Contanti"] = salva_conto({"nome": nome, "istituto": istituto, "tipo": tipo, "colore": colore,
                                                   "saldo_iniziale": iniziale, "data_saldo_iniziale": inizio,
                                                   "demo": True}, percorso)
    cat = {r["nome"]: r["uuid"] for r in categorie(percorso).to_dict("records")}
    rev, tr, cash = ids["Revolut"], ids["Trade Republic"], ids["Contanti"]
    n = 0

    def mov(conto, giorno, importo, descr, categoria, controparte=""):
        nonlocal n
        if giorno <= oggi:
            salva_movimento({"conto": conto, "data": giorno, "importo": round(importo, 2), "descrizione": descr,
                             "controparte": controparte or descr, "categoria": cat.get(categoria)}, percorso)
            n += 1

    for k in range(7):
        m0 = (pd.Timestamp(inizio) + pd.DateOffset(months=k)).date()
        g = lambda d: min(m0.replace(day=d), oggi)  # noqa: E731
        if m0.replace(day=27) <= oggi:
            mov(rev, m0.replace(day=27), 1650, "Stipendio", "Stipendio", "Datore di lavoro")
        mov(rev, g(2), -450, "Affitto", "Casa", "Proprietario")
        mov(rev, g(10), -round(rng.uniform(45, 80), 2), "Luce e gas", "Bollette", "Fornitore energia")
        for _ in range(int(rng.integers(5, 9))):
            mov(rev, min(m0 + timedelta(days=int(rng.integers(0, 28))), oggi), -round(rng.uniform(12, 70), 2),
                "Spesa al supermercato", "Alimentari", "Supermercato")
        for _ in range(int(rng.integers(2, 5))):
            mov(rev, min(m0 + timedelta(days=int(rng.integers(0, 28))), oggi), -round(rng.uniform(8, 45), 2),
                "Cena o caffè", "Ristoranti e bar", "Bar e ristoranti")
        mov(rev, g(15), -round(rng.uniform(30, 60), 2), "Carburante", "Carburante", "Distributore")
        mov(cash, g(12), -round(rng.uniform(10, 40), 2), "Mercato", "Alimentari", "Mercato rionale")
        if k % 2 == 0:
            mov(rev, g(20), -round(rng.uniform(25, 120), 2), "Acquisto online", "Shopping", "Negozio online")
        if m0.replace(day=28) <= oggi:
            salva_trasferimento(rev, tr, 300, m0.replace(day=28), "Versamento per il piano di accumulo", percorso=percorso)
            mov(tr, m0.replace(day=28), -150, "Piano di accumulo ETF", "Investimenti", "Trade Republic")
    salva_trasferimento(rev, cash, 100, min(inizio + timedelta(days=40), oggi), "Prelievo", percorso=percorso)
    abbon = 0
    for nome, importo, freq, giorno_rinnovo, prova in (("Streaming video (DEMO)", 12.99, "mensile", 5, None),
                                                       ("Musica (DEMO)", 10.99, "mensile", 18, None),
                                                       ("Palestra (DEMO)", 39.0, "mensile", 1, None),
                                                       ("Archivio foto (DEMO)", 29.99, "annuale", 60, None),
                                                       ("Giornale online (DEMO)", 9.99, "mensile", 3, 3)):
        rinnovo = oggi + timedelta(days=giorno_rinnovo % 28) if freq == "mensile" else oggi + timedelta(days=giorno_rinnovo)
        salva_abbonamento({"nome": nome, "importo": importo, "frequenza": freq, "prossimo_rinnovo": rinnovo,
                           "conto": rev, "fine_prova": oggi + timedelta(days=prova) if prova else None,
                           "nota": "prova gratuita: disdire se non serve" if prova else "", "demo": True}, percorso)
        abbon += 1
        if freq == "mensile" and not prova:
            for k in range(6):
                giorno = (pd.Timestamp(rinnovo) - pd.DateOffset(months=k + 1)).date()
                if giorno >= inizio:
                    mov(rev, giorno, -importo, nome.replace(" (DEMO)", ""), "Abbonamenti")
    return {"conti": 3, "movimenti": n, "abbonamenti": abbon}


def elimina_demo(percorso=None) -> int:
    with db.connessione(percorso) as c:
        demo = [r[0] for r in c.execute("SELECT uuid FROM conti WHERE demo = 1")]
        n = 0
        for u in demo:
            n += c.execute("DELETE FROM movimenti WHERE conto = ?", (u,)).rowcount
        c.execute("DELETE FROM abbonamenti WHERE demo = 1")
        c.execute("DELETE FROM conti WHERE demo = 1")
    return n


def ha_demo(percorso=None) -> bool:
    with db.connessione(percorso) as c:
        return bool(c.execute("SELECT 1 FROM conti WHERE demo = 1 LIMIT 1").fetchone())

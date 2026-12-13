"""Fondamentali delle società quotate negli USA, dai dati ufficiali SEC EDGAR.

Dai "company facts" (i numeri dei bilanci depositati, in formato XBRL) si
ricavano i principali dati annuali, gli indici più usati e un punteggio di
solidità (Piotroski). Sono dati dichiarati dalle società: qui vengono solo
letti e messi in ordine, senza stime.

Limiti:
- solo società che depositano presso la SEC (quotate negli Stati Uniti);
- dati annuali (più l'ultimo trimestre per ricavi e utile);
- le società usano etichette diverse per le stesse voci: quando una voce non
  viene trovata resta vuota, non viene inventata.
"""

from __future__ import annotations

import math
from datetime import date

from . import chiavi, db
from .fonti import sec
from .fonti.http import ErroreFonte
from .formati import art

ANNUALI = {"10-K", "10-K/A", "10-KT", "20-F", "20-F/A", "40-F", "40-F/A"}
TRIMESTRALI = {"10-Q", "10-Q/A"}
TASSONOMIE = ("us-gaap", "ifrs-full", "dei")
SCADENZA_ELENCO_GIORNI = 30

# Per ogni voce: etichette possibili in ordine di preferenza. "flusso" = valore di un
# periodo (conto economico, rendiconto); "istante" = valore a una data (stato patrimoniale).
CONCETTI = {
    "ricavi": ("flusso", [
        "Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet",
        "RevenueFromContractWithCustomerIncludingAssessedTax", "RevenuesNetOfInterestExpense",
        "Revenue", "RevenueFromContractsWithCustomers",
    ]),
    "utile_lordo": ("flusso", ["GrossProfit"]),
    "utile_operativo": ("flusso", ["OperatingIncomeLoss", "ProfitLossFromOperatingActivities"]),
    "utile_netto": ("flusso", [
        "NetIncomeLoss", "ProfitLossAttributableToOwnersOfParent", "ProfitLoss",
        "NetIncomeLossAvailableToCommonStockholdersBasic",
    ]),
    "eps_diluito": ("flusso", ["EarningsPerShareDiluted", "DilutedEarningsLossPerShare"]),
    "flusso_operativo": ("flusso", [
        "NetCashProvidedByUsedInOperatingActivities",
        "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
        "CashFlowsFromUsedInOperatingActivities",
    ]),
    "investimenti": ("flusso", [
        "PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets",
        "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
    ]),
    "azioni_diluite": ("flusso", [
        "WeightedAverageNumberOfDilutedSharesOutstanding", "AdjustedWeightedAverageShares",
    ]),
    "dividendo_azione": ("flusso", [
        "CommonStockDividendsPerShareDeclared", "CommonStockDividendsPerShareCashPaid",
    ]),
    "attivo": ("istante", ["Assets"]),
    "attivo_corrente": ("istante", ["AssetsCurrent", "CurrentAssets"]),
    "passivo": ("istante", ["Liabilities"]),
    "passivo_corrente": ("istante", ["LiabilitiesCurrent", "CurrentLiabilities"]),
    "patrimonio": ("istante", [
        "StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
        "EquityAttributableToOwnersOfParent", "Equity",
    ]),
    "cassa": ("istante", [
        "CashAndCashEquivalentsAtCarryingValue",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents", "CashAndCashEquivalents",
    ]),
    "debito_lungo": ("istante", ["LongTermDebtNoncurrent", "LongTermDebt", "NoncurrentPortionOfNoncurrentBorrowings"]),
}

EVENTI_8K = {
    "1.01": "accordo rilevante",
    "1.02": "fine di un accordo rilevante",
    "2.01": "acquisizione o cessione completata",
    "2.02": "risultati di periodo",
    "2.05": "ristrutturazione",
    "2.06": "svalutazioni",
    "3.01": "avviso sulla quotazione",
    "4.01": "cambio del revisore",
    "4.02": "bilanci precedenti non più affidabili",
    "5.02": "cambi ai vertici",
    "5.07": "esito del voto degli azionisti",
    "7.01": "comunicazione al mercato",
    "8.01": "altri eventi",
}
TIPI_DEPOSITO = {
    "10-K": "Bilancio annuale",
    "10-K/A": "Bilancio annuale (rettifica)",
    "10-Q": "Relazione trimestrale",
    "8-K": "Comunicazione di evento",
    "20-F": "Bilancio annuale (società estera)",
    "40-F": "Bilancio annuale (società canadese)",
    "6-K": "Comunicazione (società estera)",
}


class ErroreFondamentali(Exception):
    previsto = True   # errore spiegato all'utente: nel registro basta il messaggio


# ------------------------------------------------------------ lettura XBRL

def _giorno(testo) -> date | None:
    try:
        return date.fromisoformat(str(testo)[:10])
    except (TypeError, ValueError):
        return None


def _numero(v) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) or math.isinf(x) else x


def _serie_del_concetto(fatti: dict, etichetta: str):
    """Ritorna (unità, voci) per un'etichetta, scegliendo l'unità più recente."""
    for tassonomia in TASSONOMIE:
        concetto = (fatti.get(tassonomia) or {}).get(etichetta)
        if not concetto:
            continue
        migliore = None
        for unita, voci in (concetto.get("units") or {}).items():
            if not voci:
                continue
            ultima = max((str(v.get("end", "")) for v in voci), default="")
            candidato = (ultima, len(voci), unita, voci)
            if migliore is None or candidato[:2] > migliore[:2]:
                migliore = candidato
        if migliore:
            return migliore[2], migliore[3]
    return None, []


def _annuali(voci: list, tipo: str) -> dict[str, float]:
    """Valori annuali per data di fine esercizio; a parità di data vale il deposito più recente."""
    scelti: dict[str, tuple[str, float]] = {}
    for v in voci:
        if v.get("form") not in ANNUALI:
            continue
        fine, valore = _giorno(v.get("end")), _numero(v.get("val"))
        if fine is None or valore is None:
            continue
        inizio = _giorno(v.get("start"))
        if tipo == "flusso":
            if inizio is None or not 330 <= (fine - inizio).days <= 380:
                continue
        elif inizio is not None:
            continue
        chiave, depositato = fine.isoformat(), str(v.get("filed", ""))
        if chiave not in scelti or depositato >= scelti[chiave][0]:
            scelti[chiave] = (depositato, valore)
    return {k: v[1] for k, v in scelti.items()}


def _trimestrali(voci: list) -> dict[str, float]:
    scelti: dict[str, tuple[str, float]] = {}
    for v in voci:
        if v.get("form") not in TRIMESTRALI:
            continue
        inizio, fine, valore = _giorno(v.get("start")), _giorno(v.get("end")), _numero(v.get("val"))
        if inizio is None or fine is None or valore is None or not 80 <= (fine - inizio).days <= 100:
            continue
        chiave, depositato = fine.isoformat(), str(v.get("filed", ""))
        if chiave not in scelti or depositato >= scelti[chiave][0]:
            scelti[chiave] = (depositato, valore)
    return {k: v[1] for k, v in scelti.items()}


def _voce(fatti: dict, nome: str) -> tuple[dict[str, float], dict[str, float], str | None]:
    """Valori annuali e trimestrali di una voce, unendo le etichette alternative."""
    tipo, etichette = CONCETTI[nome]
    annuali: dict[str, float] = {}
    trimestrali: dict[str, float] = {}
    unita_scelta = None
    for etichetta in etichette:
        unita, voci = _serie_del_concetto(fatti, etichetta)
        if not voci:
            continue
        a = _annuali(voci, tipo)
        if a and unita_scelta is None:
            unita_scelta = unita
        for k, v in a.items():
            annuali.setdefault(k, v)
        if tipo == "flusso":
            for k, v in _trimestrali(voci).items():
                trimestrali.setdefault(k, v)
    return annuali, trimestrali, unita_scelta


def _div(a, b) -> float | None:
    if a is None or b is None or b == 0:
        return None
    return a / b


def _crescita(nuovo, vecchio) -> float | None:
    if nuovo is None or vecchio is None or vecchio <= 0:
        return None
    return nuovo / vecchio - 1


def _cagr(nuovo, vecchio, anni: int) -> float | None:
    if nuovo is None or vecchio is None or vecchio <= 0 or nuovo <= 0 or anni <= 0:
        return None
    return (nuovo / vecchio) ** (1 / anni) - 1


# ------------------------------------------------------------- estrazione

def estrai(dati_fatti: dict, dati_depositi: dict | None = None, max_esercizi: int = 6) -> dict:
    """Mette in ordine i dati di bilancio. Solleva ErroreFondamentali se non c'è nulla di utile."""
    fatti = dati_fatti.get("facts") or {}
    voci = {nome: _voce(fatti, nome) for nome in CONCETTI}

    fine_esercizi = sorted(set(voci["ricavi"][0]) | set(voci["utile_netto"][0]))
    if not fine_esercizi:
        raise ErroreFondamentali(
            "Non trovo dati annuali di ricavi o utile per questa società nei dati SEC."
        )
    fine_esercizi = fine_esercizi[-max_esercizi:]

    esercizi = []
    for fine in fine_esercizi:
        r = {"fine": fine, "anno": int(fine[:4])}
        for nome in CONCETTI:
            r[nome] = voci[nome][0].get(fine)
        r["flusso_libero"] = None
        if r["flusso_operativo"] is not None:
            r["flusso_libero"] = r["flusso_operativo"] - abs(r["investimenti"] or 0.0)
        r["margine_lordo"] = _div(r["utile_lordo"], r["ricavi"])
        r["margine_operativo"] = _div(r["utile_operativo"], r["ricavi"])
        r["margine_netto"] = _div(r["utile_netto"], r["ricavi"])
        r["roe"] = _div(r["utile_netto"], r["patrimonio"]) if (r["patrimonio"] or 0) > 0 else None
        r["roa"] = _div(r["utile_netto"], r["attivo"])
        r["passivo_su_attivo"] = _div(r["passivo"], r["attivo"])
        r["liquidita_corrente"] = _div(r["attivo_corrente"], r["passivo_corrente"])
        esercizi.append(r)
    for i, r in enumerate(esercizi):
        prec = esercizi[i - 1] if i > 0 else None
        r["crescita_ricavi"] = _crescita(r["ricavi"], prec["ricavi"]) if prec else None
        r["crescita_utile"] = _crescita(r["utile_netto"], prec["utile_netto"]) if prec else None

    ultimo = esercizi[-1]
    base = esercizi[-4] if len(esercizi) >= 4 else None
    risultato = {
        "nome": dati_fatti.get("entityName") or "",
        "cik": dati_fatti.get("cik"),
        "valuta": voci["ricavi"][2] or voci["utile_netto"][2] or "USD",
        "esercizi": esercizi,
        "crescita_ricavi_3a": _cagr(ultimo["ricavi"], base["ricavi"], 3) if base else None,
        "crescita_utile_3a": _cagr(ultimo["utile_netto"], base["utile_netto"], 3) if base else None,
        "ultimo_trimestre": _ultimo_trimestre(voci),
        "piotroski": piotroski(esercizi),
        "profilo": {},
        "depositi": [],
        "societa_estera": False,
    }
    if dati_depositi:
        risultato["profilo"] = profilo(dati_depositi)
        risultato["depositi"] = depositi_recenti(dati_depositi)
        moduli = set((dati_depositi.get("filings") or {}).get("recent", {}).get("form", [])[:200])
        risultato["societa_estera"] = bool(moduli & {"20-F", "40-F", "6-K"}) and "10-K" not in moduli
    risultato["osservazioni"] = osservazioni(risultato)
    return risultato


def _ultimo_trimestre(voci: dict) -> dict | None:
    ricavi_t, utile_t = voci["ricavi"][1], voci["utile_netto"][1]
    date_t = sorted(set(ricavi_t) | set(utile_t))
    if not date_t:
        return None
    fine = date_t[-1]
    giorno = _giorno(fine)

    def anno_prima(valori: dict) -> float | None:
        for k, v in valori.items():
            d = _giorno(k)
            if d and abs((giorno - d).days - 365) <= 10:
                return v
        return None

    r, u = ricavi_t.get(fine), utile_t.get(fine)
    r0, u0 = anno_prima(ricavi_t), anno_prima(utile_t)
    return {
        "fine": fine,
        "ricavi": r,
        "ricavi_anno_prima": r0,
        "crescita_ricavi": _crescita(r, r0),
        "utile_netto": u,
        "utile_anno_prima": u0,
        "crescita_utile": _crescita(u, u0),
    }


def piotroski(esercizi: list[dict]) -> dict | None:
    """Punteggio di solidità di Piotroski (0-9) sull'ultimo esercizio rispetto al precedente.

    I criteri che non si possono calcolare per mancanza di dati non contano né a
    favore né contro: il punteggio è espresso sui soli criteri disponibili.
    """
    if len(esercizi) < 2:
        return None
    t, p = esercizi[-1], esercizi[-2]

    def maggiore(a, b):
        return None if a is None or b is None else a > b

    leva_t, leva_p = _div(t["debito_lungo"], t["attivo"]), _div(p["debito_lungo"], p["attivo"])
    rot_t, rot_p = _div(t["ricavi"], t["attivo"]), _div(p["ricavi"], p["attivo"])
    criteri = [
        ("Utile positivo rispetto all'attivo (ROA > 0)", None if t["roa"] is None else t["roa"] > 0),
        ("Flusso di cassa operativo positivo", None if t["flusso_operativo"] is None else t["flusso_operativo"] > 0),
        ("ROA in aumento", maggiore(t["roa"], p["roa"])),
        ("Flusso di cassa operativo superiore all'utile",
         maggiore(t["flusso_operativo"], t["utile_netto"])),
        ("Debito a lungo termine in calo rispetto all'attivo",
         None if leva_t is None or leva_p is None else leva_t <= leva_p),
        ("Liquidità corrente in aumento", maggiore(t["liquidita_corrente"], p["liquidita_corrente"])),
        ("Nessuna diluizione (azioni non aumentate)",
         None if t["azioni_diluite"] is None or p["azioni_diluite"] is None
         else t["azioni_diluite"] <= p["azioni_diluite"] * 1.001),
        ("Margine lordo in aumento", maggiore(t["margine_lordo"], p["margine_lordo"])),
        ("Rotazione dell'attivo in aumento", maggiore(rot_t, rot_p)),
    ]
    disponibili = [c for c in criteri if c[1] is not None]
    if len(disponibili) < 5:
        return None
    return {
        "punteggio": sum(1 for c in disponibili if c[1]),
        "su": len(disponibili),
        "dettaglio": [{"criterio": c[0], "esito": c[1]} for c in criteri],
    }


def profilo(dati_depositi: dict) -> dict:
    return {
        "nome": dati_depositi.get("name") or "",
        "settore": dati_depositi.get("sicDescription") or "",
        "simboli": list(dati_depositi.get("tickers") or []),
        "borse": [b for b in (dati_depositi.get("exchanges") or []) if b],
        "fine_esercizio": dati_depositi.get("fiscalYearEnd") or "",
        "categoria": dati_depositi.get("category") or "",
    }


def depositi_recenti(dati_depositi: dict, quanti: int = 12) -> list[dict]:
    recenti = (dati_depositi.get("filings") or {}).get("recent") or {}
    moduli = recenti.get("form") or []
    cik = str(dati_depositi.get("cik") or "").lstrip("0")
    uscita = []
    for i, modulo in enumerate(moduli):
        if modulo not in TIPI_DEPOSITO:
            continue

        def campo(nome):
            valori = recenti.get(nome) or []
            return valori[i] if i < len(valori) else ""

        descrizione = TIPI_DEPOSITO[modulo]
        if modulo == "8-K" and campo("items"):
            eventi = [EVENTI_8K[c.strip()] for c in str(campo("items")).split(",") if c.strip() in EVENTI_8K]
            if eventi:
                descrizione += ": " + ", ".join(dict.fromkeys(eventi))
        accesso = str(campo("accessionNumber")).replace("-", "")
        documento = campo("primaryDocument")
        url = ""
        if cik and accesso and documento:
            url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{accesso}/{documento}"
        uscita.append({"data": campo("filingDate"), "tipo": modulo, "descrizione": descrizione, "url": url})
        if len(uscita) >= quanti:
            break
    return uscita


def _pct(x: float, decimali: int = 1) -> str:
    return f"{x * 100:.{decimali}f}".replace(".", ",") + "%"


def osservazioni(f: dict) -> list[str]:
    """Frasi descrittive ricavate dai numeri. Non sono giudizi di convenienza."""
    es = f["esercizi"]
    u = es[-1]
    frasi = []
    if u["crescita_ricavi"] is not None:
        verso = "cresciuti" if u["crescita_ricavi"] >= 0 else "calati"
        testo = f"Nell'esercizio {u['anno']} i ricavi sono {verso} {art('del', _pct(abs(u['crescita_ricavi'])))}"
        if f.get("crescita_ricavi_3a") is not None:
            testo += f"; negli ultimi tre anni la crescita media annua è stata {art('del', _pct(f['crescita_ricavi_3a']))}"
        frasi.append(testo + ".")
    if u["utile_netto"] is not None and u["utile_netto"] < 0:
        frasi.append(f"L'esercizio {u['anno']} si è chiuso in perdita.")
    elif u["margine_netto"] is not None:
        testo = f"Il margine netto è {art('del', _pct(u['margine_netto']))}"
        if len(es) >= 4 and es[-4]["margine_netto"] is not None:
            diff = u["margine_netto"] - es[-4]["margine_netto"]
            if abs(diff) >= 0.01:
                testo += f", {'in aumento' if diff > 0 else 'in calo'} rispetto {art('al', _pct(es[-4]['margine_netto']))} di tre anni prima"
        frasi.append(testo + ".")
    if u["flusso_libero"] is not None:
        if u["flusso_libero"] < 0:
            frasi.append("Il flusso di cassa libero è negativo: l'attività assorbe più cassa di quanta ne generi.")
        elif u["utile_netto"] and u["utile_netto"] > 0:
            rapporto = u["flusso_libero"] / u["utile_netto"]
            if rapporto < 0.6:
                frasi.append("Il flusso di cassa libero è molto inferiore all'utile contabile: conviene capire perché.")
    if u["patrimonio"] is not None and u["patrimonio"] <= 0:
        frasi.append("Il patrimonio netto è negativo o nullo (spesso per forti riacquisti di azioni): il ROE non è significativo.")
    elif u["passivo_su_attivo"] is not None and u["passivo_su_attivo"] > 0.8:
        frasi.append(f"Le passività sono pari {art('al', _pct(u['passivo_su_attivo'], 0))} dell'attivo: struttura finanziaria molto indebitata.")
    if len(es) >= 2 and u["azioni_diluite"] and es[-2]["azioni_diluite"]:
        var = u["azioni_diluite"] / es[-2]["azioni_diluite"] - 1
        if var <= -0.01:
            frasi.append(f"Il numero di azioni è sceso {art('del', _pct(abs(var)))} in un anno (riacquisti).")
        elif var >= 0.03:
            frasi.append(f"Il numero di azioni è aumentato {art('del', _pct(var))} in un anno (diluizione).")
    if f.get("piotroski"):
        p = f["piotroski"]
        frasi.append(f"Punteggio di solidità Piotroski: {p['punteggio']} su {p['su']} criteri calcolabili.")
    if f.get("societa_estera"):
        frasi.append("È una società estera quotata negli USA: i dati possono essere in un'altra valuta e meno dettagliati.")
    return frasi


# ------------------------------------------------------------- valutazione

def valutazione(f: dict, prezzo: float | None, valuta_prezzo: str | None) -> dict:
    """Multipli di mercato calcolati con l'ultimo prezzo salvato.

    Si calcolano solo se prezzo e bilancio sono nella stessa valuta e la società
    non è estera (per le estere un titolo USA può rappresentare più azioni).
    """
    u = f["esercizi"][-1]
    esito = {"disponibile": False, "motivo": "", "prezzo": prezzo, "esercizio": u["anno"]}
    if prezzo is None or prezzo <= 0:
        esito["motivo"] = "Manca un prezzo salvato per questo simbolo: scaricalo dalla pagina Dati di mercato."
        return esito
    if f.get("societa_estera"):
        esito["motivo"] = "Società estera: i multipli non vengono calcolati perché un titolo USA può rappresentare più azioni."
        return esito
    if (valuta_prezzo or "").upper() != (f.get("valuta") or "").upper():
        esito["motivo"] = (
            f"Il prezzo è in {valuta_prezzo or '?'} e il bilancio in {f.get('valuta') or '?'}: "
            "i multipli non sarebbero corretti."
        )
        return esito
    azioni = u["azioni_diluite"]
    cap = prezzo * azioni if azioni else None
    esito.update(
        {
            "disponibile": True,
            "capitalizzazione": cap,
            "prezzo_utili": _div(prezzo, u["eps_diluito"]) if (u["eps_diluito"] or 0) > 0 else None,
            "prezzo_ricavi": _div(cap, u["ricavi"]) if cap and (u["ricavi"] or 0) > 0 else None,
            "rendimento_flusso_libero": _div(u["flusso_libero"], cap) if cap else None,
            "rendimento_dividendo": _div(u["dividendo_azione"], prezzo),
        }
    )
    return esito


# ------------------------------------------------------- download e cache

def _chiave(ticker: str) -> str:
    return f"fondamentali:{db.normalizza_ticker(ticker)}"


def elenco_societa(percorso=None, forza: bool = False) -> dict:
    """Elenco simbolo -> CIK della SEC, tenuto in cache per un mese."""
    elenco, quando = db.carica_documento("sec:elenco", percorso)
    if elenco and quando and not forza:
        try:
            eta = (date.today() - date.fromisoformat(quando[:10])).days
        except ValueError:
            eta = SCADENZA_ELENCO_GIORNI + 1
        if eta <= SCADENZA_ELENCO_GIORNI:
            return elenco
    elenco = sec.elenco_societa(chiavi.leggi("sec_contatto"))
    db.salva_documento("sec:elenco", elenco, percorso)
    return elenco


def scarica(ticker: str, percorso=None) -> dict:
    """Scarica dalla SEC i dati di una società, li elabora e li salva nella cache."""
    t = db.normalizza_ticker(ticker)
    if not t:
        raise ErroreFondamentali("Inserisci il simbolo di una società quotata negli USA (es. AAPL).")
    contatto = chiavi.leggi("sec_contatto")
    try:
        elenco = elenco_societa(percorso)
        voce = elenco.get(t) or elenco.get(t.replace(".", "-"))
        if not voce:
            raise ErroreFondamentali(
                f"{t} non è nell'elenco della SEC. I fondamentali sono disponibili solo per le società "
                "quotate negli Stati Uniti; gli ETF e i titoli quotati solo in Europa non ci sono."
            )
        fatti = sec.fatti_societa(voce["cik"], contatto)
        try:
            depositi = sec.depositi_societa(voce["cik"], contatto)
        except ErroreFonte:
            depositi = None
    except ErroreFonte as e:
        raise ErroreFondamentali(str(e)) from e
    risultato = estrai(fatti, depositi)
    risultato["ticker"] = t
    if not risultato["nome"]:
        risultato["nome"] = voce.get("nome", "")
    db.salva_documento(_chiave(t), risultato, percorso)
    return risultato


def carica(ticker: str, percorso=None) -> tuple[dict | None, str | None]:
    """Dati salvati nella cache: (fondamentali, data di aggiornamento)."""
    return db.carica_documento(_chiave(ticker), percorso)


def societa_salvate(percorso=None) -> list[str]:
    return [c.split(":", 1)[1] for c in db.chiavi_documenti("fondamentali:", percorso)]

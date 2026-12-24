"""Le "skill" dell'app: analisi pronte all'uso, richiamabili dall'assistente e dalle pagine.

Ogni skill è una funzione che riceve pochi parametri, fa i calcoli sul tuo
computer usando SOLO i dati già salvati (non usa mai la rete) e restituisce un
riepilogo compatto. L'assistente locale sceglie quale skill usare e poi spiega
il risultato: i numeri non li produce lui.

Per aggiungere una skill basta scrivere una funzione e registrarla in fondo
al file con `Skill(...)`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from . import analisi_portafoglio, backtest, dati, db, fondamentali, glossario, macro, rapporto
from . import indicatori as ind
from .dimensionamento import dimensiona
from .formati import analizza_numero, grande
from .simulazione import Parametri, simula, statistiche_storiche

NOTA_SCENARI = "Scenari simulati dal passato, non previsioni. Importi lordi, senza tasse né costi."
NOTA_STORICO = "Verifica sul passato: non garantisce il futuro e non considera tasse, costi né salti di prezzo."


@dataclass
class Skill:
    nome: str
    titolo: str
    descrizione: str
    funzione: Callable[[dict, object], dict]
    parametri: dict = field(default_factory=dict)
    obbligatori: list = field(default_factory=list)
    esempio: str = ""
    categoria: str = "Analisi"

    def strumento_ollama(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.nome,
                "description": self.descrizione,
                "parameters": {"type": "object", "properties": self.parametri, "required": self.obbligatori},
            },
        }


# ------------------------------------------------------- lettura argomenti

def _grezzo(argomenti: dict, *chiavi):
    for chiave in chiavi:
        if chiave in argomenti and argomenti[chiave] not in (None, ""):
            return argomenti[chiave]
    return None


def _numero(argomenti: dict, chiavi, predefinito=None, minimo=None, massimo=None, etichetta=None):
    chiavi = (chiavi,) if isinstance(chiavi, str) else chiavi
    etichetta = etichetta or chiavi[0]
    v = _grezzo(argomenti, *chiavi)
    if v is None:
        if predefinito is None:
            return None
        return predefinito
    x = analizza_numero(v, migliaia_con_punto=True)  # «10.000» scritto da una persona è diecimila
    if x != x:
        raise ValueError(f"Il valore di '{etichetta}' non è un numero: {v}")
    if minimo is not None and x < minimo:
        raise ValueError(f"'{etichetta}' deve essere almeno {minimo:g}.")
    if massimo is not None and x > massimo:
        raise ValueError(f"'{etichetta}' deve essere al massimo {massimo:g}.")
    return x


def _obbligatorio(argomenti: dict, chiavi, **kw):
    x = _numero(argomenti, chiavi, **kw)
    if x is None:
        nome = chiavi if isinstance(chiavi, str) else chiavi[0]
        raise ValueError(f"Manca il parametro '{nome}'.")
    return x


def _vero(argomenti: dict, chiave: str, predefinito: bool = False) -> bool:
    v = argomenti.get(chiave)
    if v is None:
        return predefinito
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("true", "vero", "si", "sì", "1", "yes")


_ALIAS_PORTAFOGLIO = {"portafoglio", "il mio portafoglio", "mio portafoglio", "il portafoglio", "tutto il portafoglio"}


def _strumento(argomenti: dict, percorso, ammetti_portafoglio: bool = True) -> str:
    v = _grezzo(argomenti, "strumento", "simbolo", "ticker", "nome")
    if v is None:
        raise ValueError("Manca il nome dello strumento. Disponibili: " + ", ".join(_disponibili(percorso)))
    testo = " ".join(str(v).split())
    if ammetti_portafoglio and testo.lower() in _ALIAS_PORTAFOGLIO:
        return dati.PORTAFOGLIO
    nome = dati.risolvi_nome(testo, percorso)
    if nome is None:
        raise ValueError(
            f"Strumento '{testo}' non disponibile. Disponibili: " + ", ".join(_disponibili(percorso))
            + ". Per aggiungerne altri si usa la pagina «Dati di mercato»."
        )
    return nome


def _disponibili(percorso) -> list[str]:
    return dati.nomi_disponibili(percorso)


def _serie(nome: str, percorso):
    if nome == dati.PORTAFOGLIO:
        return analisi_portafoglio.serie_portafoglio(percorso)
    return dati.serie_per_nome(nome, percorso)


def _pct(x, cifre: int = 1):
    return None if x is None or x != x else round(float(x) * 100, cifre)


# -------------------------------------------------------------------- skill

def _elenca_strumenti(argomenti: dict, percorso) -> dict:
    voci = []
    for nome in _disponibili(percorso):
        if dati.e_demo(nome):
            descrizione = "serie dimostrativa con dati fittizi"
        else:
            descrizione = (db.strumento(nome, percorso) or {}).get("nome") or ""
        voci.append({"nome": nome, "descrizione": descrizione, "valuta": dati.valuta_di(nome, percorso)})
    posizioni = db.carica_posizioni(percorso)
    return {
        "strumenti": voci,
        "portafoglio": f"posizioni salvate: {len(posizioni)}" if len(posizioni) else "nessuna posizione salvata",
        "societa_con_fondamentali": fondamentali.societa_salvate(percorso),
    }


def _scheda_strumento(argomenti: dict, percorso) -> dict:
    nome = _strumento(argomenti, percorso)
    return rapporto.compatto(rapporto.costruisci(nome, percorso, con_scenari=False))


def _confronta(argomenti: dict, percorso) -> dict:
    grezzi = _grezzo(argomenti, "strumenti", "simboli", "nomi")
    if isinstance(grezzi, str):
        grezzi = [p for p in grezzi.replace(";", ",").split(",") if p.strip()]
    if not isinstance(grezzi, (list, tuple)) or len(grezzi) < 2:
        raise ValueError("Indica almeno due strumenti da confrontare, in un elenco.")
    nomi = []
    for g in list(grezzi)[:5]:
        n = _strumento({"strumento": g}, percorso)
        if n not in nomi:
            nomi.append(n)
    if len(nomi) < 2:
        raise ValueError("Servono almeno due strumenti diversi.")
    serie = {n: _serie(n, percorso) for n in nomi}
    tasso, _ = macro.tasso_privo_rischio(percorso)
    tabella = ind.tabella_confronto(serie, tasso)
    righe = []
    for r in tabella.to_dict("records"):
        righe.append({
            "strumento": r["strumento"],
            "rendimento_1_anno_pct": _pct(r["1A"]),
            "rendimento_3_anni_pct": _pct(r["3A"]),
            "rendimento_annuo_medio_pct": _pct(r["rendimento_annuo"]),
            "volatilita_pct": _pct(r["volatilita"]),
            "indice_sharpe": None if r["sharpe"] is None or r["sharpe"] != r["sharpe"] else round(r["sharpe"], 2),
            "calo_massimo_pct": _pct(r["massimo_drawdown"]),
            "distanza_dal_massimo_pct": _pct(r["drawdown_corrente"]),
            "tendenza": r["tendenza"],
            "anni_di_storico": round(r["anni"], 1),
        })
    corr = ind.correlazioni(serie)
    correlazioni = {}
    if not corr.empty:
        for i, a in enumerate(nomi):
            for b in nomi[i + 1:]:
                correlazioni[f"{a} / {b}"] = round(float(corr.loc[a, b]), 2)
    return {
        "confronto": righe,
        "correlazioni": correlazioni,
        "nota": "Ogni strumento è misurato sul proprio storico; le correlazioni sul periodo comune. " + NOTA_STORICO,
    }


def _simula_scenari(argomenti: dict, percorso) -> dict:
    nome = _strumento(argomenti, percorso)
    anni = int(round(_numero(argomenti, ("anni", "orizzonte"), 10, 1, 40)))
    capitale = _numero(argomenti, ("capitale_iniziale", "capitale"), 10_000.0, 0)
    versamento = _numero(argomenti, ("versamento_mensile", "versamento"), 0.0, 0)
    casualita = _numero(argomenti, "casualita", 1.0, 0, 5)
    obiettivo = _numero(argomenti, "obiettivo", None, 0)
    rend_pct = _numero(argomenti, "rendimento_annuo_pct", None, -50, 50)
    if capitale == 0 and versamento == 0:
        raise ValueError("Indica un capitale iniziale o un versamento mensile maggiore di zero.")

    rend = dati.rendimenti_log(_serie(nome, percorso))
    ris = simula(rend, Parametri(anni=anni, n_percorsi=3000, casualita=casualita,
                                 rendimento_annuo=None if rend_pct is None else rend_pct / 100, seed=42))
    s = ris.statistiche(capitale, versamento, obiettivo if obiettivo else None)
    storico = statistiche_storiche(rend)
    esito = {
        "strumento": nome,
        "dati_fittizi": dati.e_demo(nome),
        "ipotesi": {
            "anni": anni,
            "capitale_iniziale": capitale,
            "versamento_mensile": versamento,
            "casualita": casualita,
            "rendimento_annuo_usato_pct": round(ris.rendimento_annuo_usato * 100, 2),
            "scenari_simulati": 3000,
        },
        "storico": {
            "anni_di_storico": round(storico["anni"], 1),
            "rendimento_annuo_pct": _pct(storico["rendimento_annuo"], 2),
            "volatilita_annua_pct": _pct(storico["volatilita_annua"], 2),
            "calo_massimo_storico_pct": _pct(storico["max_drawdown"]),
        },
        "risultati": {
            "totale_versato": round(s["versato"]),
            "valore_finale_mediano": round(s["mediana"]),
            "scenario_prudente_p10": round(s["p10"]),
            "scenario_favorevole_p90": round(s["p90"]),
            "probabilita_chiudere_in_perdita_pct": _pct(s["prob_perdita"]),
            "calo_massimo_tipico_pct": _pct(s["dd_mediano"]),
            "probabilita_calo_oltre_15pct": _pct(s["prob_dd"]),
        },
        "nota": NOTA_SCENARI,
    }
    if "prob_obiettivo" in s:
        esito["risultati"]["obiettivo"] = round(s["obiettivo"])
        esito["risultati"]["probabilita_raggiungere_obiettivo_pct"] = _pct(s["prob_obiettivo"])
    return esito


def _piano_accumulo(argomenti: dict, percorso) -> dict:
    nome = _strumento(argomenti, percorso)
    obiettivo = _obbligatorio(argomenti, "obiettivo", minimo=1)
    anni = int(round(_numero(argomenti, ("anni", "orizzonte"), 10, 1, 40)))
    capitale = _numero(argomenti, ("capitale_iniziale", "capitale"), 0.0, 0)
    sicurezza = _numero(argomenti, ("sicurezza_pct", "probabilita_pct"), 70.0, 1, 99)
    rend = dati.rendimenti_log(_serie(nome, percorso))
    ris = simula(rend, Parametri(anni=anni, n_percorsi=3000, seed=42))
    livelli = sorted({50.0, sicurezza, 90.0})
    tabella = []
    for p in livelli:
        v = ris.versamento_necessario(capitale, obiettivo, p / 100)
        tabella.append({"sicurezza_pct": p, "versamento_mensile": round(v), "totale_versato": round(ris.versato(capitale, v))})
    scelto = next(t for t in tabella if t["sicurezza_pct"] == sicurezza)
    return {
        "strumento": nome,
        "dati_fittizi": dati.e_demo(nome),
        "ipotesi": {"obiettivo": obiettivo, "anni": anni, "capitale_iniziale": capitale, "sicurezza_pct": sicurezza},
        "versamento_mensile_necessario": scelto["versamento_mensile"],
        "totale_versato": scelto["totale_versato"],
        "altri_livelli": tabella,
        "nota": "«Sicurezza» = quota di scenari simulati in cui l'obiettivo viene raggiunto. " + NOTA_SCENARI,
    }


def _num(x, cifre: int = 2):
    return None if x is None or x != x else round(float(x), cifre)


def _stato_dalle_operazioni(percorso) -> dict | None:
    """Lo stesso quadro della pagina Portafoglio (operazioni): solo i titoli posseduti oggi, con i totali della
    pagina (guadagno totale, oggi). None se non ci sono operazioni."""
    from . import operazioni
    if not len(operazioni.elenco(percorso)):
        return None
    v = operazioni.valuta(percorso)
    t = v.totali
    voci = []
    for r in v.posizioni.to_dict("records"):
        ora = r.get("ora_prezzo")
        voci.append({
            "simbolo": r["ticker"], "nome": r["nome"], "valuta": r["valuta"], "quantita": _num(r["quantita"], 4),
            "prezzo": _num(r["prezzo"]), "prezzo_medio": _num(r["prezzo_medio"]),
            "prezzo_provvisorio": f"prezzo {ora}, provvisorio" if isinstance(ora, str) and ora else None,
            "valore_eur": _num(r["valore_eur"]), "guadagno_eur": _num(r["guadagno_eur"]),
            "guadagno_pct": _pct(r["guadagno_pct"], 2), "oggi_pct": _pct(r["oggi_pct"], 2),
            "peso_pct": _pct(r["peso"]),
            "stato_stop": r["codice_stop"], "livello_stop": _num(r["livello_stop"]),
            "distanza_dallo_stop_pct": _pct(r["scarto_stop"]),
        })
    return {
        "riepilogo": {
            "posizioni_aperte": len(voci), "titoli_venduti_del_tutto": len(v.chiuse),
            "valore_totale_eur": _num(t["valore"]),
            "guadagno_totale_eur": _num(t["guadagno_totale"]), "guadagno_totale_pct": _pct(t["guadagno_totale_pct"]),
            "guadagno_posizioni_aperte_eur": _num(t["guadagno_aperto"]),
            "guadagno_realizzato_eur": _num(t["realizzato"]), "dividendi_eur": _num(t["dividendi"]),
            "oggi_eur": _num(t["oggi"]), "oggi_pct": _pct(t["oggi_pct"], 2),
            "stop_raggiunti": t["stop"], "vicine_allo_stop": t["vicino"],
            "prezzi": (f"prezzi {t['ora_prezzi']}, provvisori" if t.get("ora_prezzi")
                       else f"chiusure al {t['ultimo_giorno']:%d/%m/%Y}" if t.get("ultimo_giorno") else None),
            "dati_dimostrativi": bool(t.get("demo")),
        },
        "posizioni": voci[:25],
        "nota": "Importi lordi, senza tasse e costi. Lo stop è un promemoria: il programma non esegue ordini.",
    }


def _stato_portafoglio(argomenti: dict, percorso) -> dict:
    dalle_operazioni = _stato_dalle_operazioni(percorso)
    if dalle_operazioni is not None:
        return dalle_operazioni
    valutato, sintesi = analisi_portafoglio.valuta_tutto(percorso)
    if len(valutato) == 0:
        return {"messaggio": "Nessuna posizione salvata. Si inseriscono nella pagina «Portafoglio e stop-loss»."}
    voci = []
    for r in valutato.to_dict("records"):
        voci.append({
            "simbolo": r["ticker"],
            "tipo": r["tipo"],
            "stato": r["stato"],
            "variazione_dal_carico_pct": _pct(r["variazione"]),
            "distanza_dallo_stop_pct": _pct(r["scarto_dallo_stop"]),
            "controvalore_eur": None if r["controvalore_eur"] is None or r["controvalore_eur"] != r["controvalore_eur"]
            else round(float(r["controvalore_eur"])),
        })
    return {
        "riepilogo": {
            "posizioni": sintesi["posizioni"],
            "stop_raggiunti": sintesi["stop"],
            "vicine_allo_stop": sintesi["vicino"],
            "avvisi_pac": sintesi["avvisi"],
            "con_dati_mancanti": sintesi["mancanti"],
            "controvalore_totale_eur": round(sintesi["controvalore"]),
            "utile_perdita_totale_eur": round(sintesi["utile_perdita"]),
            "valute_senza_cambio": sintesi["valute_senza_cambio"],
        },
        "posizioni": voci[:25],
        "nota": "Lo stop-loss è un promemoria: il programma non esegue ordini.",
    }


def _analisi_portafoglio(argomenti: dict, percorso) -> dict:
    an = analisi_portafoglio.analizza(percorso)
    if len(an["pesi"]) == 0:
        return {"messaggio": an["osservazioni"][0]}
    esito = {
        "valore_totale_eur": round(an["totale"]),
        "pesi_pct": {r["ticker"]: _pct(r["peso"]) for r in an["pesi"].head(15).to_dict("records")},
        "posizioni_equivalenti": round(an["concentrazione"]["posizioni_equivalenti"], 1),
        "per_valuta_pct": {k: _pct(v) for k, v in an["per_valuta"].items()},
        "per_tipo_pct": {k: _pct(v) for k, v in an["per_tipo"].items()},
        "osservazioni": an["osservazioni"],
    }
    r = an["rischio"]
    if r:
        esito["rischio"] = {
            "volatilita_annua_pct": _pct(r["volatilita"]),
            "rendimento_annuo_storico_pct": _pct(r["rendimento_annuo"]),
            "calo_massimo_storico_pct": _pct((r["massimo_drawdown"] or {}).get("profondita")),
            "contributo_al_rischio_pct": {k: _pct(v) for k, v in r["contributi"].items()},
            "correlazione_media": None if r["correlazione_media"] is None else round(r["correlazione_media"], 2),
            "copertura_dell_analisi_pct": _pct(r["copertura"], 0),
            "periodo": f"{r['periodo'][0]} / {r['periodo'][1]}",
        }
    esito["nota"] = "Pesi attuali applicati al passato. " + NOTA_STORICO
    return esito


def _dimensiona_posizione(argomenti: dict, percorso) -> dict:
    capitale = _obbligatorio(argomenti, ("capitale", "capitale_totale"), minimo=0.01)
    prezzo = _obbligatorio(argomenti, ("prezzo", "prezzo_ingresso"), minimo=0.0001)
    rischio = _numero(argomenti, ("rischio_pct", "rischio"), None)
    if rischio is None:
        rischio = db.leggi_numero("rischio_operazione_pct", 1.0, percorso)
    prezzo_stop = _numero(argomenti, "prezzo_stop", None)
    stop = _numero(argomenti, ("stop_pct", "stop"), None)
    if stop is None and prezzo_stop is None:
        stop = db.leggi_numero("stop_predefinito", db.STOP_PREDEFINITO, percorso)
    d = dimensiona(capitale, rischio, prezzo, stop_pct=stop, prezzo_stop=prezzo_stop,
                   frazioni=_vero(argomenti, "frazioni"))
    return {
        "ipotesi": {"capitale": capitale, "rischio_per_operazione_pct": rischio, "prezzo_ingresso": prezzo,
                    "stop_pct": round(d["stop_pct"], 2), "prezzo_stop": round(d["prezzo_stop"], 4)},
        "quantita": d["quantita"],
        "controvalore": round(d["controvalore"], 2),
        "quota_del_capitale_pct": _pct(d["quota_capitale"]),
        "perdita_massima_se_scatta_lo_stop": round(d["perdita_massima"], 2),
        "note": d["note"],
        "nota": "Calcolo, non consiglio: con un salto di prezzo la perdita reale può essere maggiore.",
    }


def _verifica_stop_loss(argomenti: dict, percorso) -> dict:
    nome = _strumento(argomenti, percorso)
    stop = _numero(argomenti, ("stop_pct", "stop"), None, 1, 90)
    if stop is None:
        stop = db.leggi_numero("stop_predefinito", db.STOP_PREDEFINITO, percorso)
    mesi = int(round(_numero(argomenti, ("mesi", "orizzonte_mesi"), 12, 1, 60)))
    segue = _vero(argomenti, "segue_il_prezzo")
    r = backtest.frequenza_stop(_serie(nome, percorso), stop, mesi * backtest.GIORNI_MESE, segue)
    return {
        "strumento": nome,
        "dati_fittizi": dati.e_demo(nome),
        "ipotesi": {"stop_pct": stop, "orizzonte_mesi": mesi,
                    "tipo_di_stop": "segue il prezzo (dal massimo)" if segue else "fisso (dal prezzo d'acquisto)",
                    "periodo_analizzato": f"{r['periodo'][0]} / {r['periodo'][1]}"},
        "stop_scattato_pct_dei_casi": _pct(r["probabilita_stop"]),
        "giorni_di_borsa_mediani_prima_dello_stop": r["giorni_mediani_allo_stop"],
        "rendimento_mediano_senza_stop_pct": _pct(r["rendimento_mediano_senza_stop"]),
        "rendimento_mediano_con_stop_pct": _pct(r["rendimento_mediano_con_stop"]),
        "caso_peggiore_senza_stop_pct": _pct(r["peggiore_senza_stop"]),
        "caso_peggiore_con_stop_pct": _pct(r["peggiore_con_stop"]),
        "prezzo_piu_alto_6_mesi_dopo_lo_stop_pct_dei_casi": _pct(r["risalito_dopo"]),
        "nota": "Si considera l'acquisto in ogni giorno del passato. " + NOTA_STORICO,
    }


def _fondamentali_societa(argomenti: dict, percorso) -> dict:
    v = _grezzo(argomenti, "simbolo", "strumento", "ticker", "societa", "nome")
    if v is None:
        raise ValueError("Manca il simbolo della società (es. AAPL).")
    simbolo = db.normalizza_ticker(v)
    f, quando = fondamentali.carica(simbolo, percorso)
    if not f:
        salvate = fondamentali.societa_salvate(percorso)
        return {
            "messaggio": f"I fondamentali di {simbolo} non sono ancora stati scaricati. Si scaricano dalla pagina "
            "«Fondamentali» (solo società quotate negli USA, fonte SEC).",
            "societa_disponibili": salvate,
        }
    es = f["esercizi"]
    valuta = f.get("valuta")
    anni = [{
        "esercizio": e["anno"],
        "ricavi": grande(e["ricavi"], valuta),
        "utile_netto": grande(e["utile_netto"], valuta),
        "margine_netto_pct": _pct(e["margine_netto"]),
        "flusso_di_cassa_libero": grande(e["flusso_libero"], valuta),
        "roe_pct": _pct(e["roe"]),
    } for e in es[-4:]]
    esito = {
        "societa": f.get("nome") or simbolo,
        "settore": (f.get("profilo") or {}).get("settore", ""),
        "dati_aggiornati_il": (quando or "")[:10],
        "esercizi": anni,
        "crescita_ricavi_media_3_anni_pct": _pct(f.get("crescita_ricavi_3a")),
        "osservazioni": f.get("osservazioni", []),
        "fonte": "SEC EDGAR (bilanci depositati dalla società)",
    }
    if f.get("piotroski"):
        esito["punteggio_piotroski"] = f"{f['piotroski']['punteggio']} su {f['piotroski']['su']}"
    prezzo = db.ultimo_prezzo(simbolo, percorso)
    val = fondamentali.valutazione(f, prezzo, dati.valuta_di(simbolo, percorso) if prezzo else None)
    if val["disponibile"]:
        esito["valutazione"] = {
            "prezzo": round(prezzo, 2),
            "prezzo_utili": None if val["prezzo_utili"] is None else round(val["prezzo_utili"], 1),
            "prezzo_ricavi": None if val["prezzo_ricavi"] is None else round(val["prezzo_ricavi"], 1),
            "capitalizzazione_stimata": grande(val["capitalizzazione"], valuta),
            "rendimento_dividendo_pct": _pct(val["rendimento_dividendo"], 2),
        }
    else:
        esito["valutazione"] = val["motivo"]
    return esito


def _quadro_macro(argomenti: dict, percorso) -> dict:
    punti = macro.quadro(percorso)
    if not punti:
        return {"messaggio": "I dati macro non sono ancora stati scaricati. Si scaricano dalla pagina «Contesto macro» (fonte BCE)."}
    return {
        "indicatori": [{
            "nome": p["nome"],
            "valore": round(p["valore"], 4 if p["gruppo"] == "Cambi" else 2),
            "unita": p["unita"],
            "data": str(p["data"]),
            "variazione_12_mesi": None if p["variazione_12m"] is None else round(p["variazione_12m"], 4 if p["gruppo"] == "Cambi" else 2),
        } for p in punti],
        "lettura": macro.lettura(percorso),
        "aggiornato_il": (macro.aggiornato_il(percorso) or "")[:10],
        "fonti": "BCE (area euro e cambi), FRED (Stati Uniti)",
    }


def _spiega_termine(argomenti: dict, percorso) -> dict:
    v = _grezzo(argomenti, "termine", "parola", "nome")
    if v is None:
        return {"termini_disponibili": list(glossario.TERMINI)}
    trovati = glossario.cerca(str(v))
    if not trovati:
        return {"messaggio": f"«{v}» non è nel glossario.", "termini_disponibili": list(glossario.TERMINI)}
    return {"definizioni": [{"termine": t, "spiegazione": d} for t, d in trovati[:3]]}


# ----------------------------------------------------------------- registro

_P_STRUMENTO = {"type": "string", "description": "Nome esatto dello strumento (da elenca_strumenti) oppure «Il mio portafoglio»"}

SKILL: dict[str, Skill] = {}


def registra(skill: Skill) -> None:
    SKILL[skill.nome] = skill


registra(Skill(
    "elenca_strumenti", "Strumenti disponibili",
    "Elenca gli strumenti di cui sono salvati i prezzi, e dice se ci sono posizioni e fondamentali salvati.",
    _elenca_strumenti, esempio="Quali strumenti posso analizzare?", categoria="Dati"))
registra(Skill(
    "scheda_strumento", "Scheda di uno strumento",
    "Scheda completa di uno strumento: rendimenti per periodo, volatilità, calo massimo, tendenza, RSI, "
    "punti di attenzione, stato della mia posizione e verifica storica dello stop-loss.",
    _scheda_strumento, {"strumento": _P_STRUMENTO}, ["strumento"],
    "Fammi la scheda di DEMO · Crescita"))
registra(Skill(
    "confronta_strumenti", "Confronto tra strumenti",
    "Confronta da 2 a 5 strumenti: rendimento, volatilità, Sharpe, calo massimo, tendenza e correlazioni.",
    _confronta, {"strumenti": {"type": "array", "items": {"type": "string"}, "description": "Nomi degli strumenti"}},
    ["strumenti"], "Confronta DEMO · Crescita e DEMO · Prudente"))
registra(Skill(
    "simula_scenari", "Simulazione di scenari",
    "Simula migliaia di scenari futuri (Monte Carlo) e restituisce valore finale tipico, fasce, probabilità di "
    "perdita e di raggiungere un obiettivo. Sono scenari, non previsioni.",
    _simula_scenari,
    {
        "strumento": _P_STRUMENTO,
        "anni": {"type": "integer", "description": "Orizzonte in anni (1-40)"},
        "capitale_iniziale": {"type": "number", "description": "Capitale iniziale in euro"},
        "versamento_mensile": {"type": "number", "description": "Versamento mensile in euro"},
        "casualita": {"type": "number", "description": "Indice di casualità: 0 nessuna, 1 come lo storico, 2 doppia"},
        "obiettivo": {"type": "number", "description": "Capitale obiettivo in euro (facoltativo)"},
        "rendimento_annuo_pct": {"type": "number", "description": "Rendimento annuo in % da usare al posto dello storico (facoltativo)"},
    },
    ["strumento", "anni"], "Come potrebbe andare un piano da 200 € al mese su DEMO · Crescita in 10 anni?",
    "Pianificazione"))
registra(Skill(
    "piano_accumulo", "Versamento per un obiettivo",
    "Calcola quanto versare ogni mese per raggiungere un capitale obiettivo in un certo numero di anni, con un "
    "dato livello di sicurezza negli scenari simulati.",
    _piano_accumulo,
    {
        "strumento": _P_STRUMENTO,
        "obiettivo": {"type": "number", "description": "Capitale da raggiungere in euro"},
        "anni": {"type": "integer", "description": "In quanti anni"},
        "capitale_iniziale": {"type": "number", "description": "Capitale già disponibile in euro"},
        "sicurezza_pct": {"type": "number", "description": "Quota di scenari in cui raggiungere l'obiettivo (es. 70)"},
    },
    ["strumento", "obiettivo", "anni"], "Quanto devo versare al mese per arrivare a 50.000 € in 10 anni con DEMO · Crescita?",
    "Pianificazione"))
registra(Skill(
    "stato_portafoglio", "Stato del portafoglio e degli stop-loss",
    "Stato delle posizioni salvate: quali hanno raggiunto o sono vicine allo stop-loss, variazione dal prezzo "
    "di carico, controvalore totale in euro.",
    _stato_portafoglio, esempio="Quali dei miei stop-loss sono vicini?", categoria="Portafoglio"))
registra(Skill(
    "analisi_portafoglio", "Analisi del portafoglio",
    "Analizza il portafoglio nel suo insieme: pesi, concentrazione, esposizione valutaria, volatilità, "
    "contributo al rischio di ogni posizione, correlazioni e osservazioni.",
    _analisi_portafoglio, esempio="Il mio portafoglio è ben diversificato?", categoria="Portafoglio"))
registra(Skill(
    "dimensiona_posizione", "Quante azioni comprare",
    "Calcola quante azioni comprare in base al capitale, al rischio massimo per operazione (in % del capitale) "
    "e alla distanza dello stop-loss.",
    _dimensiona_posizione,
    {
        "capitale": {"type": "number", "description": "Capitale complessivo in euro"},
        "prezzo": {"type": "number", "description": "Prezzo d'ingresso dell'azione"},
        "rischio_pct": {"type": "number", "description": "Perdita massima accettata in % del capitale (es. 1)"},
        "stop_pct": {"type": "number", "description": "Distanza dello stop-loss in % (es. 15)"},
        "frazioni": {"type": "boolean", "description": "true se si possono comprare frazioni di azione"},
    },
    ["capitale", "prezzo"], "Ho 10.000 €, voglio rischiare l'1% su un'azione a 50 € con stop al 15%: quante ne compro?",
    "Pianificazione"))
registra(Skill(
    "verifica_stop_loss", "Lo stop-loss nella storia",
    "Verifica sul passato quante volte uno stop-loss sarebbe scattato dopo l'acquisto e con quale effetto sul "
    "rendimento, per uno strumento.",
    _verifica_stop_loss,
    {
        "strumento": _P_STRUMENTO,
        "stop_pct": {"type": "number", "description": "Stop-loss in % (es. 15)"},
        "mesi": {"type": "integer", "description": "Periodo di osservazione dopo l'acquisto, in mesi (es. 12)"},
        "segue_il_prezzo": {"type": "boolean", "description": "true = stop calcolato dal massimo raggiunto"},
    },
    ["strumento"], "Uno stop del 15% su DEMO · Volatile quante volte sarebbe scattato in un anno?"))
registra(Skill(
    "fondamentali_societa", "Fondamentali di una società",
    "Dati di bilancio di una società quotata negli USA (ricavi, utile, margini, flusso di cassa, ROE, "
    "punteggio di Piotroski, multipli), dai bilanci depositati alla SEC e già scaricati.",
    _fondamentali_societa, {"simbolo": {"type": "string", "description": "Simbolo della società, es. AAPL"}},
    ["simbolo"], "Come sono i conti di AAPL?"))
registra(Skill(
    "quadro_macro", "Contesto macroeconomico",
    "Tassi della BCE, inflazione, rendimenti dei titoli di Stato, cambio euro/dollaro e dati USA, con una "
    "lettura in parole semplici. Dati ufficiali BCE e FRED già scaricati.",
    _quadro_macro, esempio="Com'è il contesto macro adesso?", categoria="Dati"))
registra(Skill(
    "spiega_termine", "Glossario",
    "Spiega in parole semplici un termine finanziario usato nell'app (es. volatilità, drawdown, Sharpe, RSI).",
    _spiega_termine, {"termine": {"type": "string", "description": "Il termine da spiegare"}}, ["termine"],
    "Cosa vuol dire drawdown?", "Dati"))

ALIAS = {
    "simula": "simula_scenari",
    "stato_stop_loss": "stato_portafoglio",
    "glossario": "spiega_termine",
    "confronta": "confronta_strumenti",
    "fondamentali": "fondamentali_societa",
    "macro": "quadro_macro",
}


def strumenti_ollama() -> list[dict]:
    return [s.strumento_ollama() for s in SKILL.values()]


def esegui(nome: str, argomenti: dict | None = None, percorso=None) -> dict:
    """Esegue una skill. Gli errori tornano come {"errore": ...}, mai come eccezione."""
    skill = SKILL.get(nome) or SKILL.get(ALIAS.get(nome, ""))
    if skill is None:
        return {"errore": f"Skill sconosciuta: {nome}. Disponibili: {', '.join(SKILL)}"}
    if not isinstance(argomenti, dict):
        argomenti = {}
    try:
        return skill.funzione(argomenti, percorso)
    except (dati.ErroreDati, fondamentali.ErroreFondamentali, ValueError, TypeError, KeyError, ZeroDivisionError) as e:
        return {"errore": str(e)}

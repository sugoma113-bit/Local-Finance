"""Scheda analista: tutte le informazioni principali su uno strumento, in un colpo solo.

Mette insieme andamento, rischio, analisi tecnica, posizione in portafoglio,
verifica storica dello stop-loss, scenari simulati, fondamentali (se disponibili)
e contesto macro. Ogni numero viene dai moduli di calcolo; il testo è composto
con regole fisse, senza modelli linguistici. Non è una raccomandazione.
"""

from __future__ import annotations

from datetime import date

import pandas as pd

from . import backtest, dati, db, fondamentali, macro
from . import indicatori as ind
from .formati import art, data_it, grande, importo, numero, percentuale, quantita
from .portafoglio import valuta_posizione
from .simulazione import Parametri, simula

AVVERTENZA = (
    "Scheda generata automaticamente da dati storici e bilanci depositati. Descrive il passato e scenari "
    "ipotetici: non è una previsione né una raccomandazione di acquisto o vendita."
)


def _serie(nome: str, percorso=None) -> pd.Series:
    if nome == dati.PORTAFOGLIO:
        from .analisi_portafoglio import serie_portafoglio

        return serie_portafoglio(percorso)
    return dati.serie_per_nome(nome, percorso)


def _scenari(rend, anni: int = 5, percorsi: int = 2000) -> dict | None:
    try:
        ris = simula(rend, Parametri(anni=anni, n_percorsi=percorsi, seed=42))
    except ValueError:
        return None
    s = ris.statistiche(1.0, 0.0, soglia_dd=0.15)
    return {
        "anni": anni,
        "percorsi": percorsi,
        "mediana": s["mediana"] - 1,
        "p10": s["p10"] - 1,
        "p90": s["p90"] - 1,
        "prob_perdita": s["prob_perdita"],
        "prob_calo_15": s["prob_dd"],
        "calo_tipico": s["dd_mediano"],
    }


def costruisci(nome: str, percorso=None, oggi: date | None = None, con_scenari: bool = True) -> dict:
    """Raccoglie tutte le informazioni disponibili su uno strumento."""
    serie = ind.pulisci(_serie(nome, percorso))
    if len(serie) < 2:
        raise dati.ErroreDati(f"Storico insufficiente per {nome}.")
    e_portafoglio = nome == dati.PORTAFOGLIO
    demo = dati.e_demo(nome)
    info = None if (demo or e_portafoglio) else db.strumento(nome, percorso)
    if demo or e_portafoglio:
        valuta = "EUR"
    else:
        from .operazioni import valuta_titolo
        valuta = valuta_titolo(nome, percorso)
    tasso, origine_tasso = macro.tasso_privo_rischio(percorso)
    stop_predefinito = db.leggi_numero("stop_predefinito", db.STOP_PREDEFINITO, percorso)

    r: dict = {
        "nome": nome,
        "etichetta": nome if (demo or e_portafoglio) else dati.etichetta(nome, percorso),
        "demo": demo,
        "portafoglio": e_portafoglio,
        "valuta": valuta,
        "fonte": "dati fittizi" if demo else ("calcolato dalle tue posizioni" if e_portafoglio
                                              else dati.nome_fonte((info or {}).get("fonte"))),
        "stato_dati": {"demo": True, "ultimo": None, "giorni_di_ritardo": 0, "vecchi": False}
        if (demo or e_portafoglio) else dati.stato_dati(nome, oggi, percorso),
        "andamento": ind.scheda(serie, tasso),
        "tasso_privo_rischio": {"valore": tasso, "origine": origine_tasso},
        "tecnica": ind.quadro_tecnico(serie),
        "posizioni": [],
        "stop_storico": None,
        "stop_pct": stop_predefinito,
        "scenari": None,
        "fondamentali": None,
        "valutazione": None,
        "macro": [],
    }

    if not (demo or e_portafoglio):
        posizioni = db.carica_posizioni(percorso)
        mie = posizioni[posizioni["ticker"] == db.normalizza_ticker(nome)]
        cambi = {valuta: macro.cambio(valuta, percorso)} if valuta != "EUR" else {}
        from .analisi_portafoglio import allinea_stop
        valutate = pd.DataFrame([valuta_posizione(p, cambi) for p in mie.to_dict("records")])
        r["posizioni"] = allinea_stop(valutate, percorso).to_dict("records") if len(valutate) else []
        azioni = [p for p in mie.to_dict("records") if p.get("tipo") != "PAC"]
        if azioni and azioni[0].get("stop_pct") == azioni[0].get("stop_pct"):
            r["stop_pct"] = float(azioni[0]["stop_pct"])

    try:
        r["stop_storico"] = backtest.frequenza_stop(serie, r["stop_pct"], 252)
    except ValueError:
        pass
    if con_scenari:
        try:
            r["scenari"] = _scenari(dati.rendimenti_log(serie))
        except dati.ErroreDati:
            pass

    if not (demo or e_portafoglio):
        fond, quando = fondamentali.carica(nome, percorso)
        if fond and fond.get("esercizi"):
            r["fondamentali"] = fond
            r["fondamentali_aggiornati"] = quando
            r["valutazione"] = fondamentali.valutazione(fond, float(serie.iloc[-1]), valuta)
    r["macro"] = macro.lettura(percorso, oggi)[:4]
    r["attenzione"] = punti_di_attenzione(r)
    r["sintesi"] = sintesi(r)
    return r


# ------------------------------------------------------------------ testi

def punti_di_attenzione(r: dict) -> list[str]:
    """Elementi su cui soffermarsi, ricavati con regole fisse dai numeri."""
    a = r["andamento"]
    punti: list[str] = []
    if r["demo"]:
        punti.append("Dati fittizi: questa serie è generata dal computer e serve solo a provare l'app.")
    st = r["stato_dati"]
    if not r["demo"] and st.get("vecchi") and st.get("ultimo"):
        punti.append(
            f"I prezzi sono fermi al {data_it(st['ultimo'])}: aggiornali dalla pagina «Dati di mercato» prima di trarre conclusioni."
        )
    if a["anni"] < 3:
        punti.append(
            f"Lo storico copre solo {numero(a['anni'], 1)} anni: medie e probabilità sono poco affidabili."
        )
    corrente = a["drawdown_corrente"]
    if corrente and corrente["valore"] <= -0.20:
        punti.append(
            f"Il prezzo è a {percentuale(corrente['valore'])} dal massimo del {data_it(corrente['data_massimo'])}."
        )
    if a["volatilita"] is not None and a["volatilita"] >= 0.30:
        punti.append(
            f"Strumento molto volatile ({percentuale(a['volatilita'], 0)} annuo): oscillazioni ampie sono la norma."
        )
    mdd = a["massimo_drawdown"]
    if mdd and mdd["profondita"] <= -0.40:
        punti.append(
            f"In passato ha perso fino {art('al', percentuale(abs(mdd['profondita']), 0))} dal picco "
            f"({data_it(mdd['picco'])} – {data_it(mdd['fondo'])})."
        )
    ss = r["stop_storico"]
    if ss and ss["probabilita_stop"] >= 0.5:
        punti.append(
            f"Con questa volatilità uno stop {art('del', numero(r['stop_pct'], 0) + '%')} sarebbe scattato entro 12 mesi "
            f"{art('nel', percentuale(ss['probabilita_stop'], 0))} dei casi storici: è uno stop stretto per questo strumento."
        )
    t = r["tecnica"]
    if t.get("tendenza") == "ribassista":
        punti.append("Tendenza di fondo ribassista: prezzo e media a 50 giorni sono sotto la media a 200 giorni.")
    if t.get("rsi_stato") == "ipercomprato":
        punti.append(f"RSI a {t['rsi']:.0f}: il prezzo è salito molto in poco tempo.")
    elif t.get("rsi_stato") == "ipervenduto":
        punti.append(f"RSI a {t['rsi']:.0f}: il prezzo è sceso molto in poco tempo.")
    for p in r["posizioni"]:
        if p["codice"] == "stop":
            punti.append(f"La tua posizione ({p['tipo']}) ha raggiunto il livello di stop-loss.")
        elif p["codice"] == "vicino":
            punti.append(
                f"La tua posizione è a {percentuale(p['scarto_dallo_stop'])} dal livello di stop-loss."
            )
        elif p["codice"] == "avviso":
            punti.append("Il tuo PAC è sotto la soglia di monitoraggio (nessuna azione automatica).")
    f = r["fondamentali"]
    if f:
        u = f["esercizi"][-1]
        if u.get("utile_netto") is not None and u["utile_netto"] < 0:
            punti.append(f"La società ha chiuso in perdita l'esercizio {u['anno']}.")
        if u.get("flusso_libero") is not None and u["flusso_libero"] < 0:
            punti.append("Il flusso di cassa libero dell'ultimo esercizio è negativo.")
        p = f.get("piotroski")
        if p and p["su"] >= 7 and p["punteggio"] <= 3:
            punti.append(f"Punteggio di solidità Piotroski basso: {p['punteggio']} su {p['su']}.")
    v = r["valutazione"]
    if v and v.get("disponibile") and v.get("prezzo_utili") and v["prezzo_utili"] >= 40:
        punti.append(
            f"Il prezzo è pari a {numero(v['prezzo_utili'], 0)} volte gli utili dell'ultimo esercizio: "
            "incorpora aspettative di crescita elevate."
        )
    return punti


def sintesi(r: dict) -> list[str]:
    a = r["andamento"]
    frasi = [f"{r['etichetta']}: ultimo valore {importo(a['ultimo'], r['valuta'])} al {data_it(a['data'])}."]
    p = a["periodi"]
    pezzi = []
    if p.get("1A") is not None:
        pezzi.append(f"negli ultimi 12 mesi {percentuale(p['1A'], segno=True)}")
    if a["rendimento_annuo"] is not None and a["volatilita"] is not None:
        pezzi.append(
            f"in media {percentuale(a['rendimento_annuo'], segno=True)} l'anno su {numero(a['anni'], 1)} anni di storico, "
            f"con volatilità {art('del', percentuale(a['volatilita'], 0))}"
        )
    if pezzi:
        frasi.append("Andamento: " + "; ".join(pezzi) + ".")
    mdd, corrente = a["massimo_drawdown"], a["drawdown_corrente"]
    if mdd and corrente:
        frasi.append(
            f"Rischio: calo massimo storico {percentuale(mdd['profondita'])}; oggi è a "
            f"{percentuale(corrente['valore'])} dal massimo."
        )
    t = r["tecnica"]
    if t.get("tendenza") and t["tendenza"] != "dati insufficienti":
        frasi.append(f"Tendenza di fondo: {t['tendenza']}.")
    sc = r["scenari"]
    if sc:
        frasi.append(
            f"Scenari a {sc['anni']} anni (simulati): esito tipico {percentuale(sc['mediana'], segno=True)}, "
            f"fascia centrale da {percentuale(sc['p10'], segno=True)} a {percentuale(sc['p90'], segno=True)}, "
            f"probabilità di chiudere in perdita {percentuale(sc['prob_perdita'], 0)}."
        )
    for pos in r["posizioni"]:
        if pos["livello_stop"] is not None and pos["scarto_dallo_stop"] is not None:
            frasi.append(
                f"In portafoglio ({pos['tipo']}): carico {importo(pos['prezzo_carico'], r['valuta'])}, "
                f"{percentuale(pos['variazione'], segno=True)} dal carico, livello di stop "
                f"{importo(pos['livello_stop'], r['valuta'])} ({percentuale(pos['scarto_dallo_stop'], segno=True)} di distanza)."
            )
    return frasi


def _riga(nome: str, valore: str) -> str:
    return f"- **{nome}:** {valore}"


def in_markdown(r: dict) -> str:
    """Scheda completa in formato testo (Markdown), da salvare o stampare."""
    a, t, v = r["andamento"], r["tecnica"], r["valuta"]
    righe = [f"# Scheda analista — {r['etichetta']}", "", f"_{AVVERTENZA}_", "",
             f"Fonte dei prezzi: {r['fonte']}. Ultimo dato: {data_it(a['data'])}. Valuta: {v}.", "",
             "## In sintesi", ""]
    righe += [f"- {f}" for f in r["sintesi"]]
    if r["attenzione"]:
        righe += ["", "## Punti di attenzione", ""] + [f"- {f}" for f in r["attenzione"]]

    righe += ["", "## Andamento", ""]
    for chiave, valore in a["periodi"].items():
        righe.append(_riga(ind.NOMI_PERIODI[chiave], percentuale(valore, segno=True)))
    righe.append(_riga("Rendimento annuo composto", percentuale(a["rendimento_annuo"], segno=True)))

    righe += ["", "## Rischio", "",
              _riga("Volatilità annua", percentuale(a["volatilita"])),
              _riga("Indice di Sharpe", numero(a["sharpe"])),
              _riga("Indice di Sortino", numero(a["sortino"]))]
    mdd = a["massimo_drawdown"]
    if mdd:
        recupero = f"recuperato il {data_it(mdd['recupero'])}" if mdd["recupero"] else "non ancora recuperato"
        righe.append(_riga("Calo massimo dal picco",
                           f"{percentuale(mdd['profondita'])} (dal {data_it(mdd['picco'])} al {data_it(mdd['fondo'])}, {recupero})"))
    if a["drawdown_corrente"]:
        righe.append(_riga("Distanza dal massimo", percentuale(a["drawdown_corrente"]["valore"])))
    if a["perdita_a_rischio_mensile"] is not None:
        righe.append(_riga("Perdita mensile superata nel 5% dei casi", percentuale(a["perdita_a_rischio_mensile"])))
    if a["mensili"]:
        m = a["mensili"]
        righe.append(_riga("Mesi positivi", f"{percentuale(m['positivi'], 0)} (migliore {percentuale(m['migliore'], segno=True)}, "
                                            f"peggiore {percentuale(m['peggiore'], segno=True)})"))
    righe.append(_riga("Tasso privo di rischio usato",
                       f"{percentuale(r['tasso_privo_rischio']['valore'], 2)} — {r['tasso_privo_rischio']['origine']}"))

    righe += ["", "## Analisi tecnica", "", _riga("Tendenza di fondo", str(t.get("tendenza", "—")))]
    if t.get("media_50") is not None:
        righe.append(_riga("Media a 50 giorni", importo(t["media_50"], v)))
    if t.get("media_200") is not None:
        righe.append(_riga("Media a 200 giorni", importo(t["media_200"], v)))
    if t.get("rsi") is not None:
        righe.append(_riga("RSI (14)", f"{numero(t['rsi'], 0)} — {t.get('rsi_stato', '')}"))
    righe += [f"- {s}" for s in t.get("segnali", [])]

    if r["posizioni"]:
        righe += ["", "## La tua posizione", ""]
        for p in r["posizioni"]:
            righe.append(
                f"- {p['tipo']}: quantità {quantita(p['quantita'])}, carico {importo(p['prezzo_carico'], v)}, "
                f"attuale {importo(p['prezzo_attuale'], v)}, livello di stop {importo(p['livello_stop'], v)} — {p['stato']}"
            )

    ss = r["stop_storico"]
    if ss:
        righe += ["", f"## Stop-loss {art('del', numero(r['stop_pct'], 0) + '%')} nella storia", "",
                  _riga("Casi in cui sarebbe scattato entro 12 mesi", percentuale(ss["probabilita_stop"], 0)),
                  _riga("Rendimento mediano a 12 mesi senza stop", percentuale(ss["rendimento_mediano_senza_stop"], segno=True)),
                  _riga("Rendimento mediano a 12 mesi con stop", percentuale(ss["rendimento_mediano_con_stop"], segno=True))]
        if ss["risalito_dopo"] is not None:
            righe.append(_riga("Casi in cui, sei mesi dopo lo stop, il prezzo era più alto", percentuale(ss["risalito_dopo"], 0)))

    sc = r["scenari"]
    if sc:
        righe += ["", f"## Scenari simulati a {sc['anni']} anni", "",
                  _riga("Esito tipico (mediana)", percentuale(sc["mediana"], segno=True)),
                  _riga("Scenario prudente (10° percentile)", percentuale(sc["p10"], segno=True)),
                  _riga("Scenario favorevole (90° percentile)", percentuale(sc["p90"], segno=True)),
                  _riga("Probabilità di chiudere in perdita", percentuale(sc["prob_perdita"], 0)),
                  _riga("Probabilità di un calo di almeno il 15% lungo il percorso", percentuale(sc["prob_calo_15"], 0))]

    f = r["fondamentali"]
    if f:
        u = f["esercizi"][-1]
        vf = f.get("valuta") or "USD"
        righe += ["", f"## Fondamentali — esercizio {u['anno']} (fonte: SEC EDGAR)", "",
                  _riga("Ricavi", f"{grande(u['ricavi'], vf)} ({percentuale(u['crescita_ricavi'], segno=True)} sull'anno prima)"),
                  _riga("Utile netto", grande(u["utile_netto"], vf)),
                  _riga("Margine netto", percentuale(u["margine_netto"])),
                  _riga("Flusso di cassa libero", grande(u["flusso_libero"], vf)),
                  _riga("ROE", percentuale(u["roe"]))]
        val = r["valutazione"]
        if val and val.get("disponibile"):
            righe += [_riga("Capitalizzazione stimata", grande(val["capitalizzazione"], vf)),
                      _riga("Prezzo/utili", numero(val["prezzo_utili"], 1)),
                      _riga("Prezzo/ricavi", numero(val["prezzo_ricavi"], 1))]
        righe += [f"- {o}" for o in f.get("osservazioni", [])]

    if r["macro"]:
        righe += ["", "## Contesto macro (fonti: BCE, FRED)", ""] + [f"- {m}" for m in r["macro"]]
    righe += ["", "---", f"Generata il {data_it(date.today())} da Finanza locale."]
    return "\n".join(righe) + "\n"


def _arrotonda(x, cifre: int = 1):
    return None if x is None else round(float(x) * 100, cifre)


def compatto(r: dict) -> dict:
    """Versione ridotta della scheda, adatta a un modello linguistico locale (percentuali già in %)."""
    a, t = r["andamento"], r["tecnica"]
    esito = {
        "strumento": r["etichetta"],
        "dati_fittizi": r["demo"],
        "valuta": r["valuta"],
        "ultimo_prezzo": round(a["ultimo"], 2),
        "data_ultimo_prezzo": str(a["data"]),
        "anni_di_storico": round(a["anni"], 1),
        "rendimenti_pct": {ind.NOMI_PERIODI[k]: _arrotonda(v) for k, v in a["periodi"].items() if v is not None},
        "rendimento_annuo_medio_pct": _arrotonda(a["rendimento_annuo"]),
        "volatilita_annua_pct": _arrotonda(a["volatilita"]),
        "indice_sharpe": None if a["sharpe"] is None else round(a["sharpe"], 2),
        "calo_massimo_storico_pct": _arrotonda((a["massimo_drawdown"] or {}).get("profondita")),
        "distanza_dal_massimo_pct": _arrotonda((a["drawdown_corrente"] or {}).get("valore")),
        "tendenza_di_fondo": t.get("tendenza"),
        "rsi": None if t.get("rsi") is None else round(t["rsi"]),
        "segnali_tecnici": t.get("segnali", [])[:4],
        "punti_di_attenzione": r["attenzione"][:6],
    }
    if r["posizioni"]:
        esito["mie_posizioni"] = [
            {"tipo": p["tipo"], "stato": p["stato"], "variazione_dal_carico_pct": _arrotonda(p["variazione"]),
             "distanza_dallo_stop_pct": _arrotonda(p["scarto_dallo_stop"])}
            for p in r["posizioni"]
        ]
    ss = r["stop_storico"]
    if ss:
        esito["stop_loss_storico"] = {
            "stop_pct": r["stop_pct"],
            "scattato_entro_12_mesi_pct_dei_casi": _arrotonda(ss["probabilita_stop"], 0),
            "prezzo_piu_alto_6_mesi_dopo_lo_stop_pct_dei_casi": _arrotonda(ss["risalito_dopo"], 0),
        }
    sc = r["scenari"]
    if sc:
        esito["scenari_simulati"] = {
            "anni": sc["anni"],
            "esito_tipico_pct": _arrotonda(sc["mediana"]),
            "scenario_prudente_pct": _arrotonda(sc["p10"]),
            "scenario_favorevole_pct": _arrotonda(sc["p90"]),
            "probabilita_perdita_pct": _arrotonda(sc["prob_perdita"], 0),
        }
    f = r["fondamentali"]
    if f:
        u = f["esercizi"][-1]
        esito["fondamentali"] = {
            "esercizio": u["anno"],
            "ricavi": grande(u["ricavi"], f.get("valuta")),
            "crescita_ricavi_pct": _arrotonda(u["crescita_ricavi"]),
            "margine_netto_pct": _arrotonda(u["margine_netto"]),
            "roe_pct": _arrotonda(u["roe"]),
            "osservazioni": f.get("osservazioni", [])[:4],
        }
        val = r["valutazione"]
        if val and val.get("disponibile") and val.get("prezzo_utili"):
            esito["fondamentali"]["prezzo_utili"] = round(val["prezzo_utili"], 1)
    return esito

"""Verifiche storiche ("backtest") su regole semplici.

Rispondono a domande del tipo «in passato, cosa sarebbe successo se…».
Limiti da tenere sempre presenti:
- il passato non garantisce il futuro;
- non ci sono tasse, commissioni né differenze tra prezzo di stop e prezzo di
  vendita effettivo (con un gap la vendita può avvenire più in basso);
- i casi analizzati si sovrappongono nel tempo, quindi non sono indipendenti;
- provare molte regole finché una "funziona" porta a risultati illusori.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view

from .indicatori import pulisci, sma

GIORNI_ANNO = 252
GIORNI_MESE = 21


def frequenza_stop(
    serie: pd.Series,
    stop_pct: float,
    orizzonte_giorni: int = GIORNI_ANNO,
    segue_il_prezzo: bool = False,
    giorni_dopo: int = 126,
) -> dict:
    """Quante volte, comprando in un giorno qualsiasi del passato, lo stop sarebbe scattato.

    Per ogni possibile giorno d'acquisto si guarda il periodo successivo
    (`orizzonte_giorni` di borsa). Lo stop scatta se il prezzo scende di `stop_pct`
    dal prezzo d'acquisto (oppure dal massimo raggiunto dopo l'acquisto, se
    `segue_il_prezzo`). Si vende alla chiusura del giorno in cui il prezzo tocca lo stop (con un salto di
    prezzo, sotto il livello: come nella realtà).
    """
    if not 0 < stop_pct < 100:
        raise ValueError("Lo stop deve essere tra 0 e 100%.")
    if not 5 <= orizzonte_giorni <= 1260:
        raise ValueError("L'orizzonte deve essere tra 5 e 1260 giorni di borsa.")
    s = pulisci(serie)
    v = s.to_numpy()
    n = len(v)
    if n < orizzonte_giorni + 30:
        raise ValueError("Storico troppo corto per questo orizzonte.")
    soglia = 1 - stop_pct / 100
    finestre = sliding_window_view(v, orizzonte_giorni + 1)  # una riga per giorno d'acquisto
    relativi = finestre / finestre[:, :1]
    riferimento = np.maximum.accumulate(relativi, axis=1) if segue_il_prezzo else None
    sotto = relativi <= (riferimento * soglia if segue_il_prezzo else soglia)
    scattato = sotto.any(axis=1)
    giorno_stop = np.where(scattato, sotto.argmax(axis=1), -1)
    casi = len(scattato)

    finale_senza = relativi[:, -1] - 1
    # si esce alla chiusura del giorno in cui il prezzo tocca lo stop, come in regola_stop: con un salto di
    # prezzo (gap) la chiusura è sotto il livello e la perdita è più grande dello stop, come nella realtà
    righe = np.nonzero(scattato)[0]
    uscita = np.ones(casi)
    uscita[righe] = relativi[righe, giorno_stop[righe]]
    finale_con = np.where(scattato, uscita - 1, finale_senza)
    del sotto, riferimento

    # Che cosa ha fatto il prezzo dopo lo stop
    dopo = []
    indici = np.nonzero(scattato)[0]
    for i in indici:
        g = i + giorno_stop[i]
        if g + giorni_dopo < n:
            dopo.append(v[g + giorni_dopo] / v[g] - 1)
    dopo = np.array(dopo)

    return {
        "casi": int(casi),
        "stop_pct": float(stop_pct),
        "orizzonte_giorni": int(orizzonte_giorni),
        "segue_il_prezzo": bool(segue_il_prezzo),
        "probabilita_stop": float(scattato.mean()),
        "giorni_mediani_allo_stop": float(np.median(giorno_stop[scattato])) if scattato.any() else None,
        "rendimento_mediano_senza_stop": float(np.median(finale_senza)),
        "rendimento_mediano_con_stop": float(np.median(finale_con)),
        "rendimento_medio_senza_stop": float(finale_senza.mean()),
        "rendimento_medio_con_stop": float(finale_con.mean()),
        "peggiore_senza_stop": float(finale_senza.min()),
        "peggiore_con_stop": float(finale_con.min()),
        "giorni_dopo": int(giorni_dopo),
        "casi_dopo": int(len(dopo)),
        "risalito_dopo": float((dopo > 0).mean()) if len(dopo) else None,
        "rendimento_mediano_dopo": float(np.median(dopo)) if len(dopo) else None,
        "periodo": (s.index[0].date(), s.index[-1].date()),
    }


def regola_stop(
    serie: pd.Series,
    stop_pct: float,
    segue_il_prezzo: bool = True,
    rientro_giorni: int = GIORNI_MESE,
) -> dict:
    """Applica una regola di stop-loss a tutto lo storico e la confronta con il tenere sempre.

    Regola: si è investiti; se il prezzo di chiusura scende di `stop_pct` dal
    riferimento (prezzo d'ingresso, oppure massimo dall'ingresso se
    `segue_il_prezzo`) si vende a quella chiusura e si resta liquidi per
    `rientro_giorni` di borsa, poi si ricompra.
    """
    if not 0 < stop_pct < 100:
        raise ValueError("Lo stop deve essere tra 0 e 100%.")
    if rientro_giorni < 1:
        raise ValueError("I giorni di attesa prima del rientro devono essere almeno 1.")
    s = pulisci(serie)
    v = s.to_numpy()
    n = len(v)
    if n < 60:
        raise ValueError("Storico troppo corto (servono almeno 60 giorni).")
    soglia = 1 - stop_pct / 100
    valore = np.empty(n)
    valore[0] = 1.0
    investito = True
    riferimento = v[0]
    attesa = 0
    uscite: list[dict] = []
    giorni_investito = 0
    for i in range(1, n):
        if investito:
            valore[i] = valore[i - 1] * v[i] / v[i - 1]
            giorni_investito += 1
            if segue_il_prezzo:
                riferimento = max(riferimento, v[i])
            if v[i] <= riferimento * soglia:
                investito = False
                attesa = rientro_giorni
                uscite.append({"data": s.index[i].date(), "prezzo": float(v[i])})
        else:
            valore[i] = valore[i - 1]
            attesa -= 1
            if attesa <= 0:
                investito = True
                riferimento = v[i]
                uscite[-1]["rientro"] = s.index[i].date()
                uscite[-1]["prezzo_rientro"] = float(v[i])
    curva = pd.Series(valore, index=s.index, name="Con stop-loss")
    tenere = pd.Series(v / v[0], index=s.index, name="Tenere sempre")
    rientri_piu_cari = sum(1 for u in uscite if u.get("prezzo_rientro", 0) > u["prezzo"])
    chiuse = sum(1 for u in uscite if "prezzo_rientro" in u)
    return {
        "curva": curva,
        "tenere": tenere,
        "finale_con_stop": float(valore[-1] - 1),
        "finale_tenere": float(tenere.iloc[-1] - 1),
        "massimo_calo_con_stop": float((curva / curva.cummax() - 1).min()),
        "massimo_calo_tenere": float((tenere / tenere.cummax() - 1).min()),
        "numero_stop": len(uscite),
        "rientri_a_prezzo_piu_alto": rientri_piu_cari,
        "rientri": chiuse,
        "quota_tempo_investito": giorni_investito / (n - 1),
        "uscite": uscite,
        "periodo": (s.index[0].date(), s.index[-1].date()),
    }


def pac_contro_unico(serie: pd.Series, mesi: int = 12) -> dict:
    """Confronta, su tutti i periodi storici, il versamento unico con il versamento a rate mensili.

    Stessa somma totale: nel primo caso investita tutta subito, nel secondo in
    `mesi` rate uguali (la parte non ancora investita resta liquida a rendimento
    zero). Il confronto è fatto alla fine del periodo di accumulo.
    """
    if not 2 <= mesi <= 120:
        raise ValueError("Il numero di mesi deve essere tra 2 e 120.")
    s = pulisci(serie)
    mensile = s.resample("ME").last().dropna()
    p = mensile.to_numpy()
    if len(p) < mesi + 12:
        raise ValueError("Storico troppo corto per questo confronto.")
    finestre = sliding_window_view(p, mesi + 1)  # prezzi da t0 a t0+mesi
    finale = finestre[:, -1:]
    unico = (finale / finestre[:, :1]).ravel()
    rate = (finale / finestre[:, :mesi]).mean(axis=1)
    differenza = unico - rate
    return {
        "mesi": int(mesi),
        "casi": int(len(unico)),
        "unico_vince": float((differenza > 0).mean()),
        "unico_mediana": float(np.median(unico) - 1),
        "rate_mediana": float(np.median(rate) - 1),
        "unico_peggiore": float(unico.min() - 1),
        "rate_peggiore": float(rate.min() - 1),
        "unico_p10": float(np.percentile(unico, 10) - 1),
        "rate_p10": float(np.percentile(rate, 10) - 1),
        "unico_migliore": float(unico.max() - 1),
        "rate_migliore": float(rate.max() - 1),
        "periodo": (mensile.index[0].date(), mensile.index[-1].date()),
    }


def regola_media_mobile(serie: pd.Series, giorni: int = 200) -> dict:
    """Regola di tendenza: investiti solo quando il prezzo è sopra la sua media mobile.

    Il segnale di un giorno si applica dal giorno dopo (non si usa informazione futura).
    """
    if not 20 <= giorni <= 400:
        raise ValueError("La media mobile deve essere tra 20 e 400 giorni.")
    s = pulisci(serie)
    if len(s) < giorni + 60:
        raise ValueError("Storico troppo corto per questa media mobile.")
    media = sma(s, giorni)
    dentro = (s > media).shift(1)
    valido = media.shift(1).notna()
    s2 = s[valido]
    dentro = dentro[valido].astype(bool)
    rend = s2.pct_change().fillna(0.0)
    curva = (1 + rend.where(dentro, 0.0)).cumprod()
    tenere = s2 / s2.iloc[0]
    cambi = int((dentro.astype(int).diff().abs() > 0).sum())
    return {
        "curva": curva.rename("Con media mobile"),
        "tenere": tenere.rename("Tenere sempre"),
        "finale_regola": float(curva.iloc[-1] - 1),
        "finale_tenere": float(tenere.iloc[-1] - 1),
        "massimo_calo_regola": float((curva / curva.cummax() - 1).min()),
        "massimo_calo_tenere": float((tenere / tenere.cummax() - 1).min()),
        "operazioni": cambi,
        "quota_tempo_investito": float(dentro.mean()),
        "periodo": (s2.index[0].date(), s2.index[-1].date()),
    }

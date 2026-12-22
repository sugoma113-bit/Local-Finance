"""Simulazione di scenari (Monte Carlo) a partire dall'andamento storico.

IMPORTANTE: il risultato è un ventaglio di scenari possibili, NON una previsione.
Il passato non garantisce il futuro.

Come funziona
-------------
1. Dai prezzi storici si ricavano i rendimenti giornalieri (logaritmici).
2. Si generano migliaia di percorsi futuri:
   - "blocchi": si ricampionano a blocchi (di default 21 giorni, circa un mese)
     i rendimenti realmente avvenuti. Così si conservano code spesse e periodi
     di alta volatilità raggruppati, che una curva normale non ha.
   - "gaussiano": rendimenti normali con la media e la volatilità storiche
     (più semplice e meno realistico).
3. L'INDICE DI CASUALITÀ scala l'ampiezza della componente casuale:
   0 = nessuna casualità (tutti i percorsi uguali, solo la tendenza media),
   1 = casualità pari a quella storica, 2 = il doppio, e così via.
4. Si simulano anche i versamenti mensili (piano di accumulo): ogni versamento
   avviene all'inizio del mese.

Per risparmiare memoria si conserva solo l'indice di prezzo ai confini mensili
e il massimo drawdown di ogni percorso. Il valore del capitale è lineare nei
versamenti, quindi si può ricalcolare istantaneamente per qualsiasi importo.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

GIORNI_ANNO = 252
GIORNI_MESE = 21
METODI = {
    "blocchi": "Ricampionamento storico a blocchi (consigliato)",
    "gaussiano": "Distribuzione normale (semplificato)",
}
_ELEMENTI_PER_BLOCCO = 2_000_000  # limita la memoria usata


@dataclass(frozen=True)
class Parametri:
    anni: int = 10
    n_percorsi: int = 5000
    metodo: str = "blocchi"
    casualita: float = 1.0
    rendimento_annuo: float | None = None  # composto, in frazione (0.06 = 6%); None = storico
    lunghezza_blocco: int = 21
    seed: int | None = 42

    def verifica(self, n_rendimenti: int) -> None:
        if not 1 <= self.anni <= 50:
            raise ValueError("Gli anni devono essere tra 1 e 50.")
        if not 100 <= self.n_percorsi <= 100_000:
            raise ValueError("Il numero di percorsi deve essere tra 100 e 100.000.")
        if self.metodo not in METODI:
            raise ValueError(f"Metodo sconosciuto: {self.metodo}")
        if not 0 <= self.casualita <= 5:
            raise ValueError("L'indice di casualità deve essere tra 0 e 5.")
        if self.rendimento_annuo is not None and self.rendimento_annuo <= -0.99:
            raise ValueError("Il rendimento annuo non può essere -99% o meno.")
        if n_rendimenti < 60:
            raise ValueError("Servono almeno 60 giorni di storico per simulare.")
        if not 1 <= self.lunghezza_blocco <= min(252, n_rendimenti):
            raise ValueError("Lunghezza del blocco non valida.")


@dataclass
class Risultato:
    parametri: Parametri
    B: np.ndarray  # (n_percorsi, mesi+1): indice di prezzo ai confini mensili, B[:,0] = 1
    max_dd: np.ndarray  # (n_percorsi,): massimo calo dal picco (0.25 = -25%)
    rendimento_annuo_usato: float  # composto
    volatilita_annua_usata: float

    @property
    def mesi(self) -> int:
        return self.B.shape[1] - 1

    # ------------------------------------------------------------ valori
    def valori(self, capitale: float, versamento: float) -> np.ndarray:
        """Valore del capitale a ogni confine mensile (n_percorsi, mesi+1).

        Il valore è letto PRIMA del versamento di quel mese.
        """
        M = self.mesi
        cs = np.cumsum(1.0 / self.B[:, :M], axis=1)
        V = np.empty_like(self.B)
        V[:, 0] = capitale
        V[:, 1:] = self.B[:, 1:] * (capitale + versamento * cs)
        return V

    def finale(self, capitale: float, versamento: float) -> np.ndarray:
        M = self.mesi
        S = np.sum(1.0 / self.B[:, :M], axis=1)
        return self.B[:, M] * (capitale + versamento * S)

    def versato(self, capitale: float, versamento: float) -> float:
        return capitale + versamento * self.mesi

    # -------------------------------------------------------- statistiche
    def statistiche(
        self,
        capitale: float,
        versamento: float,
        obiettivo: float | None = None,
        soglia_dd: float = 0.15,
    ) -> dict:
        fin = self.finale(capitale, versamento)
        versato = self.versato(capitale, versamento)
        p05, p10, p25, p50, p75, p90, p95 = np.percentile(fin, [5, 10, 25, 50, 75, 90, 95])
        anni = self.mesi / 12
        out = {
            "anni": anni,
            "n_percorsi": int(self.B.shape[0]),
            "versato": float(versato),
            "p05": float(p05),
            "p10": float(p10),
            "p25": float(p25),
            "mediana": float(p50),
            "p75": float(p75),
            "p90": float(p90),
            "p95": float(p95),
            "prob_perdita": float(np.mean(fin < versato - 1e-9)),
            "dd_mediano": float(np.median(self.max_dd)),
            "dd_p90": float(np.percentile(self.max_dd, 90)),
            "soglia_dd": float(soglia_dd),
            "prob_dd": float(np.mean(self.max_dd >= soglia_dd)),
            "rendimento_annuo_mediano_strumento": float(np.median(self.B[:, -1]) ** (1 / anni) - 1),
        }
        if obiettivo is not None and obiettivo > 0:
            out["obiettivo"] = float(obiettivo)
            out["prob_obiettivo"] = float(np.mean(fin >= obiettivo))
        return out

    def ventaglio(
        self, capitale: float, versamento: float, percentili=(10, 25, 50, 75, 90)
    ) -> pd.DataFrame:
        """Percentili del valore mese per mese, più il totale versato."""
        V = self.valori(capitale, versamento)
        q = np.percentile(V, list(percentili), axis=0)
        df = pd.DataFrame({f"p{p}": q[i] for i, p in enumerate(percentili)})
        df.index.name = "mese"
        df["versato"] = capitale + versamento * np.arange(self.mesi + 1)
        return df

    def versamento_necessario(self, capitale: float, obiettivo: float, probabilita: float) -> float:
        """Versamento mensile minimo per raggiungere l'obiettivo con la probabilità data.

        Calcolo esatto sui percorsi simulati: il valore finale è
        capitale*G + versamento*S, quindi per ogni percorso si ricava il
        versamento che raggiunge l'obiettivo e si prende il quantile.
        """
        if not 0 < probabilita < 1:
            raise ValueError("La probabilità deve essere tra 0 e 1 (esclusi).")
        M = self.mesi
        G = self.B[:, M]
        S = G * np.sum(1.0 / self.B[:, :M], axis=1)
        necessario = (obiettivo - capitale * G) / S
        c = float(np.quantile(necessario, probabilita, method="higher"))
        return max(c, 0.0)


# ------------------------------------------------------------------ storico

def statistiche_storiche(rendimenti: np.ndarray) -> dict:
    r = np.asarray(rendimenti, dtype=float)
    r = r[np.isfinite(r)]
    if len(r) < 2:
        raise ValueError("Servono almeno due rendimenti.")
    cum = np.concatenate([[1.0], np.exp(np.cumsum(r))])
    dd = 1 - cum / np.maximum.accumulate(cum)
    return {
        "giorni": int(len(r)),
        "anni": len(r) / GIORNI_ANNO,
        "rendimento_annuo": float(math.exp(r.mean() * GIORNI_ANNO) - 1),
        "volatilita_annua": float(r.std(ddof=1) * math.sqrt(GIORNI_ANNO)),
        "max_drawdown": float(dd.max()),
    }


# --------------------------------------------------------------- simulazione

def simula(rendimenti: np.ndarray, p: Parametri) -> Risultato:
    r = np.asarray(rendimenti, dtype=float)
    r = r[np.isfinite(r)]
    p.verifica(len(r))

    mu_h = float(r.mean())
    sd_h = float(r.std(ddof=1))
    if p.rendimento_annuo is not None:
        mu_t = math.log1p(p.rendimento_annuo) / GIORNI_ANNO
    else:
        mu_t = mu_h

    M = p.anni * 12
    H = M * GIORNI_MESE
    rng = np.random.default_rng(p.seed)
    dimensione = max(50, _ELEMENTI_PER_BLOCCO // H)

    L = p.lunghezza_blocco
    n_blocchi = math.ceil(H / L)
    offset = np.arange(L)
    # media «vista» dai blocchi: i giorni ai bordi dello storico entrano in meno blocchi, quindi la media dei
    # giorni estratti non è la media semplice. Centrare su questa evita che il risultato si allontani dal
    # rendimento scelto (molto, con storici brevi).
    partenze_possibili = len(r) - L + 1
    pesi = np.convolve(np.ones(partenze_possibili), np.ones(L))[: len(r)]
    mu_blocchi = float(np.dot(pesi, r) / pesi.sum())

    parti_B: list[np.ndarray] = []
    parti_dd: list[np.ndarray] = []
    fatti = 0
    while fatti < p.n_percorsi:
        c = min(dimensione, p.n_percorsi - fatti)
        if p.metodo == "gaussiano":
            sim = mu_t + p.casualita * sd_h * rng.standard_normal((c, H))
        else:
            partenze = rng.integers(0, len(r) - L + 1, size=(c, n_blocchi))
            idx = (partenze[:, :, None] + offset[None, None, :]).reshape(c, n_blocchi * L)[:, :H]
            sim = mu_t + p.casualita * (r[idx] - mu_blocchi)

        P = np.exp(np.cumsum(sim, axis=1))  # (c, H)
        B = np.empty((c, M + 1))
        B[:, 0] = 1.0
        B[:, 1:] = P[:, GIORNI_MESE - 1 :: GIORNI_MESE]

        Pfull = np.concatenate([np.ones((c, 1)), P], axis=1)
        dd = (1.0 - Pfull / np.maximum.accumulate(Pfull, axis=1)).max(axis=1)

        parti_B.append(B)
        parti_dd.append(dd)
        fatti += c

    return Risultato(
        parametri=p,
        B=np.vstack(parti_B),
        max_dd=np.concatenate(parti_dd),
        rendimento_annuo_usato=float(math.exp(mu_t * GIORNI_ANNO) - 1),
        volatilita_annua_usata=float(sd_h * p.casualita * math.sqrt(GIORNI_ANNO)),
    )


# ------------------------------------------------------------- descrizione

def descrizione(stat: dict, valuta: str = "EUR") -> list[str]:
    """Frasi in italiano semplice che riassumono i risultati (importi nella valuta indicata)."""
    from .formati import art, conta, importo, percentuale

    def euro(x):
        return importo(x, valuta, 0)

    n_scenari = f"{stat['n_percorsi']:,}".replace(",", ".")
    frasi = [
        f"Su {n_scenari} scenari simulati a {conta(stat['anni'], 'anno', 'anni')}, "
        f"il valore finale tipico (mediana) è circa {euro(stat['mediana'])}, "
        f"a fronte di {euro(stat['versato'])} versati.",
        f"In 8 scenari su 10 il valore finale sta tra {euro(stat['p10'])} e {euro(stat['p90'])}: "
        "il 10% degli scenari è peggiore del primo valore e il 10% è migliore del secondo.",
        f"{art('Nel', percentuale(stat['prob_perdita'], 0))} circa degli scenari il valore finale "
        "è inferiore a quanto versato.",
        f"Durante il percorso, il calo massimo dal picco supera {art('il', percentuale(stat['soglia_dd'], 0))} "
        f"{art('nel', percentuale(stat['prob_dd'], 0))} degli scenari (calo tipico: {percentuale(stat['dd_mediano'], 0)}).",
    ]
    if "prob_obiettivo" in stat:
        frasi.append(
            f"L'obiettivo di {euro(stat['obiettivo'])} viene raggiunto o superato "
            f"{art('nel', percentuale(stat['prob_obiettivo'], 0))} circa degli scenari."
        )
    return frasi

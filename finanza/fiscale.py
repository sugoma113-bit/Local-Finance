"""Tasse e commissioni: regole con data di validità e calcolo del rendimento netto (stima).

Ogni regola vale dal giorno indicato fino al giorno prima della regola successiva: quando un'aliquota o una
commissione cambia, si aggiunge una regola nuova e i periodi passati restano calcolati con quella di allora.

Le aliquote predefinite sono quelle italiane per le persone fisiche:
- 26% sulle plusvalenze e sui redditi di capitale (azioni, ETF), dal 1° luglio 2014;
- 12,5% per titoli di Stato e assimilati;
- imposta di bollo 0,20% l'anno sul valore dei prodotti finanziari.

È una stima: non considera la compensazione delle minusvalenze, i casi particolari (per esempio ETF con
quote di titoli di Stato) né le regole del singolo intermediario.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields
from datetime import date

GIORNI_ANNO = 365.0


@dataclass(frozen=True)
class Regola:
    dal: date
    plusvalenze: float = 0.26          # aliquota su guadagni (azioni, ETF)
    titoli_stato: float = 0.125        # aliquota ridotta per titoli di Stato
    bollo_annuo: float = 0.002         # imposta di bollo, frazione del valore all'anno
    commissione_fissa: float = 1.0     # euro per ordine
    commissione_percentuale: float = 0.0  # frazione dell'importo dell'ordine
    commissione_minima: float = 0.0   # euro per ordine, se la percentuale dà meno

    def commissione(self, importo: float) -> float:
        """Costo di un ordine (acquisto o vendita) dell'importo indicato, in euro."""
        return max(self.commissione_fissa + abs(importo) * self.commissione_percentuale, self.commissione_minima)

    def aliquota(self, titoli_stato: bool = False) -> float:
        return self.titoli_stato if titoli_stato else self.plusvalenze

    def come_dict(self) -> dict:
        d = asdict(self)
        d["dal"] = self.dal.isoformat()
        return d

    @classmethod
    def da_dict(cls, d: dict) -> "Regola":
        nomi = {f.name for f in fields(cls)}
        valori = {k: v for k, v in d.items() if k in nomi}
        valori["dal"] = date.fromisoformat(str(valori["dal"])[:10])
        for k in nomi - {"dal"}:
            if k in valori:
                valori[k] = float(valori[k])
        return cls(**valori)


PREDEFINITE = (Regola(dal=date(2014, 7, 1)),)


class ErroreRegole(ValueError):
    previsto = True   # errore spiegato all'utente: nel registro basta il messaggio


def controlla(regole: list[Regola]) -> list[Regola]:
    """Ordina per data e controlla che i valori abbiano senso. Solleva ErroreRegole con un messaggio leggibile."""
    if not regole:
        raise ErroreRegole("Serve almeno una regola.")
    ordinate = sorted(regole, key=lambda r: r.dal)
    date_viste = set()
    for r in ordinate:
        if r.dal in date_viste:
            raise ErroreRegole(f"Ci sono due regole che iniziano lo stesso giorno ({r.dal:%d/%m/%Y}).")
        date_viste.add(r.dal)
        for nome, v, massimo in (("tassa sulle plusvalenze", r.plusvalenze, 1), ("tassa sui titoli di Stato",
                                 r.titoli_stato, 1), ("imposta di bollo", r.bollo_annuo, 0.05),
                                 ("commissione in percentuale", r.commissione_percentuale, 0.1)):
            if not 0 <= v <= massimo:
                raise ErroreRegole(f"Valore non valido per {nome} nella regola dal {r.dal:%d/%m/%Y}.")
        if r.commissione_fissa < 0 or r.commissione_minima < 0:
            raise ErroreRegole(f"Le commissioni non possono essere negative (regola dal {r.dal:%d/%m/%Y}).")
    return ordinate


def da_testo(testo: str | None) -> list[Regola]:
    """Regole salvate (JSON) → elenco; se mancano o sono rovinate, quelle predefinite."""
    if not testo:
        return list(PREDEFINITE)
    try:
        return controlla([Regola.da_dict(d) for d in json.loads(testo)])
    except (ValueError, KeyError, TypeError):
        return list(PREDEFINITE)


def a_testo(regole: list[Regola]) -> str:
    return json.dumps([r.come_dict() for r in controlla(regole)])


def regola_al(regole: list[Regola], giorno: date) -> Regola:
    """La regola in vigore quel giorno (prima della prima regola vale la prima)."""
    ordinate = sorted(regole, key=lambda r: r.dal)
    scelta = ordinate[0]
    for r in ordinate:
        if r.dal <= giorno:
            scelta = r
    return scelta


def bollo(regole: list[Regola], inizio: date, fine: date, valore_inizio: float, valore_fine: float) -> float:
    """Imposta di bollo stimata per il possesso da inizio a fine, con il valore che passa in modo lineare
    da valore_inizio a valore_fine; ogni tratto usa l'aliquota in vigore."""
    giorni = (fine - inizio).days
    if giorni <= 0:
        return 0.0
    tagli = sorted({inizio, fine, *(r.dal for r in regole if inizio < r.dal < fine)})
    totale = 0.0
    for a, b in zip(tagli, tagli[1:]):
        fa, fb = (a - inizio).days / giorni, (b - inizio).days / giorni
        medio = valore_inizio + (valore_fine - valore_inizio) * (fa + fb) / 2
        totale += regola_al(regole, a).bollo_annuo * medio * (b - a).days / GIORNI_ANNO
    return totale


def netto_periodo(prezzo_inizio: float, prezzo_fine: float, inizio: date, fine: date, capitale: float,
                  regole: list[Regola], titoli_stato: bool = False) -> dict:
    """Rendimento netto di chi investe «capitale» euro il giorno inizio e vende tutto il giorno fine.

    Commissioni di acquisto e vendita con le regole in vigore quei giorni, bollo per il periodo di possesso,
    tassa sul guadagno (solo se positivo) con l'aliquota in vigore alla vendita. Le commissioni entrano nel
    costo fiscale, come prevede la normativa.
    """
    if not (prezzo_inizio > 0 and prezzo_fine > 0 and capitale > 0):
        raise ValueError("Servono prezzi e capitale positivi.")
    r_in, r_fi = regola_al(regole, inizio), regola_al(regole, fine)
    comm_acquisto = r_in.commissione(capitale)
    investito = max(capitale - comm_acquisto, 0.0)
    quote = investito / prezzo_inizio
    valore_fine = quote * prezzo_fine
    comm_vendita = r_fi.commissione(valore_fine)
    imposta_bollo = bollo(regole, inizio, fine, investito, valore_fine)
    guadagno_fiscale = valore_fine - comm_vendita - capitale
    tassa = max(guadagno_fiscale, 0.0) * r_fi.aliquota(titoli_stato)
    finale = valore_fine - comm_vendita - tassa - imposta_bollo
    return {
        "capitale": capitale, "commissioni": comm_acquisto + comm_vendita, "bollo": imposta_bollo, "tassa": tassa,
        "aliquota": r_fi.aliquota(titoli_stato), "lordo": prezzo_fine / prezzo_inizio - 1,
        "finale": finale, "netto": finale / capitale - 1, "guadagno_netto": finale - capitale,
    }


def netto_se_vendessi(valore: float, costo: float, regole: list[Regola], giorno: date | None = None,
                      titoli_stato: bool = False) -> dict:
    """Guadagno netto di una posizione aperta se venduta il giorno indicato (oggi): commissione di vendita e
    tassa sul guadagno. Il costo deve già comprendere le commissioni pagate all'acquisto. Il bollo resta
    escluso: lo addebita l'intermediario ogni anno, indipendentemente dalla vendita."""
    r = regola_al(regole, giorno or date.today())
    comm = r.commissione(valore)
    guadagno = valore - comm - costo
    tassa = max(guadagno, 0.0) * r.aliquota(titoli_stato)
    return {"commissione": comm, "tassa": tassa, "guadagno_netto": guadagno - tassa,
            "netto_pct": (guadagno - tassa) / costo if costo > 0 else None}

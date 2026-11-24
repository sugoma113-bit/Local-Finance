"""Dimensionamento di una posizione in base al rischio.

Idea: prima si decide quanto si è disposti a perdere se scatta lo stop
(una percentuale del capitale), poi si ricava quante azioni comprare.

    quantità = importo a rischio / (prezzo d'ingresso - prezzo di stop)

È un calcolo, non un consiglio: con un gap di prezzo la perdita reale può
superare quella prevista.
"""

from __future__ import annotations

import math

from .formati import art


def dimensiona(
    capitale: float,
    rischio_pct: float,
    prezzo: float,
    stop_pct: float | None = None,
    prezzo_stop: float | None = None,
    frazioni: bool = False,
    commissione: float = 0.0,
) -> dict:
    """Calcola la quantità acquistabile rispettando il rischio massimo scelto.

    capitale      capitale complessivo disponibile
    rischio_pct   perdita massima accettata su questa operazione, in % del capitale
    prezzo        prezzo d'ingresso
    stop_pct      distanza dello stop in % (in alternativa a prezzo_stop)
    prezzo_stop   prezzo dello stop
    frazioni      True se si possono comprare frazioni di azione
    commissione   costo fisso per ordine (si contano acquisto e vendita)
    """
    if not capitale or capitale <= 0:
        raise ValueError("Il capitale deve essere maggiore di zero.")
    if not 0 < rischio_pct <= 100:
        raise ValueError("Il rischio per operazione deve essere tra 0 e 100%.")
    if not prezzo or prezzo <= 0:
        raise ValueError("Il prezzo d'ingresso deve essere maggiore di zero.")
    if commissione < 0:
        raise ValueError("La commissione non può essere negativa.")
    if prezzo_stop is None:
        if stop_pct is None or not 0 < stop_pct < 100:
            raise ValueError("Indica lo stop in percentuale (tra 0 e 100) oppure il prezzo dello stop.")
        prezzo_stop = prezzo * (1 - stop_pct / 100)
    if not 0 < prezzo_stop < prezzo:
        raise ValueError("Il prezzo dello stop deve essere positivo e inferiore al prezzo d'ingresso.")

    perdita_per_azione = prezzo - prezzo_stop
    costi = 2 * commissione
    rischio = capitale * rischio_pct / 100
    disponibile_per_rischio = rischio - costi
    note: list[str] = []

    quantita = max(disponibile_per_rischio, 0.0) / perdita_per_azione
    limitata = False
    massima = max(capitale - commissione, 0.0) / prezzo
    if quantita > massima:
        quantita, limitata = massima, True
    if not frazioni:
        quantita = math.floor(quantita + 1e-9)
    else:
        quantita = math.floor(quantita * 10000 + 1e-6) / 10000

    controvalore = quantita * prezzo
    perdita_massima = quantita * perdita_per_azione + (costi if quantita > 0 else 0.0)
    if disponibile_per_rischio <= 0:
        note.append("Le commissioni da sole superano l'importo che vuoi rischiare.")
    elif quantita == 0:
        note.append("Con questi valori non si riesce a comprare nemmeno un'azione intera restando nel rischio scelto.")
    if limitata:
        note.append("La quantità è limitata dal capitale disponibile: il rischio effettivo è inferiore a quello scelto.")
    quota = controvalore / capitale
    if quota > 0.25 and quantita > 0:
        quota_testo = f"{quota * 100:.0f}%"
        note.append(f"La posizione varrebbe {art('il', quota_testo)} del capitale: è una concentrazione elevata.")
    return {
        "quantita": quantita,
        "controvalore": controvalore,
        "quota_capitale": quota,
        "prezzo_stop": prezzo_stop,
        "stop_pct": (1 - prezzo_stop / prezzo) * 100,
        "rischio_scelto": rischio,
        "perdita_massima": perdita_massima,
        "perdita_pct_capitale": perdita_massima / capitale,
        "limitata_dal_capitale": limitata,
        "note": note,
    }


def rischio_rendimento(prezzo: float, prezzo_stop: float, obiettivo: float) -> dict:
    """Rapporto tra guadagno possibile (fino all'obiettivo) e perdita possibile (fino allo stop)."""
    if not (0 < prezzo_stop < prezzo < obiettivo):
        raise ValueError("Deve valere: stop < prezzo d'ingresso < obiettivo.")
    guadagno, perdita = obiettivo - prezzo, prezzo - prezzo_stop
    rapporto = guadagno / perdita
    return {
        "guadagno_pct": guadagno / prezzo,
        "perdita_pct": perdita / prezzo,
        "rapporto": rapporto,
        # quota minima di operazioni vincenti per andare in pari con questo rapporto
        "successi_per_pareggio": 1 / (1 + rapporto),
    }

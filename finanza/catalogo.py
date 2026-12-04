"""Catalogo di azioni ed ETF da fonti ufficiali.

- Europa: registro FIRDS dell'ESMA (tutti gli strumenti negoziati nelle sedi dell'UE).
- Stati Uniti: elenco delle società della SEC (serve il contatto SEC, come per i fondamentali).

Il catalogo dà le anagrafiche; i prezzi si scaricano poi con le fonti dell'app quando si sceglie «Analizza».
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from . import chiavi
from .fonti import esma
from .fonti.http import ErroreFonte


@dataclass
class Voce:
    origine: str            # "ESMA" o "SEC"
    nome: str
    tipo: str               # "Azione", "ETF"
    dettaglio: str
    isin: str = ""
    simbolo: str = ""       # per gli USA
    valuta: str = ""
    sedi: list[str] = field(default_factory=list)
    inizio: str = ""
    lei: str = ""

    @property
    def codice(self) -> str:
        """Quello che serve per aggiungere lo strumento: ISIN (Europa) o simbolo (USA)."""
        return self.isin or self.simbolo

    def come_dict(self) -> dict:
        return asdict(self)


def _usa(testo: str, tipo: str, massimo: int, percorso=None) -> list[Voce]:
    from . import fondamentali

    elenco = fondamentali.elenco_societa(percorso)
    t = testo.strip().upper()
    parole = [p for p in re.split(r"\s+", t) if p]
    trovati = []
    for simbolo, v in elenco.items():
        nome = str(v.get("nome") or "")
        su = nome.upper()
        if simbolo != t and not all(p in su for p in parole):
            continue
        e_etf = bool(re.search(r"\bETF\b|\bETN\b", su))
        if (tipo == "azioni" and e_etf) or (tipo == "etf" and not e_etf):
            continue
        trovati.append(Voce(origine="SEC", nome=nome, tipo="ETF" if e_etf else "Azione",
                            dettaglio=("Fondo quotato negli Stati Uniti." if e_etf else
                                       "Società quotata negli Stati Uniti (elenco ufficiale della SEC)."),
                            simbolo=simbolo, valuta="USD", sedi=["USA"]))
    trovati.sort(key=lambda x: (x.simbolo != t, not x.nome.upper().startswith(t), x.nome.upper()))
    return trovati[:massimo]


def cerca(testo: str, tipo: str = "tutti", area: str = "europa", massimo: int = 40, percorso=None) -> dict:
    """Cerca per nome, ISIN o simbolo USA. area: «europa», «usa», «tutte».

    Restituisce {"voci": [...], "note": [...]}: una fonte che non risponde non blocca l'altra.
    """
    voci: list[Voce] = []
    note: list[str] = []
    if area in ("europa", "tutte"):
        try:
            trovati, note_esma = esma.cerca_con_note(testo, tipo, massimo)
            note += note_esma
            for s in trovati:
                voci.append(Voce(origine="ESMA", nome=s.nome, tipo=s.tipo, dettaglio=s.dettaglio, isin=s.isin,
                                 valuta=s.valuta, sedi=s.sedi_leggibili, inizio=s.inizio, lei=s.lei))
        except ErroreFonte as e:
            if area == "europa":
                raise
            note.append(f"Europa: {e}")
    if area in ("usa", "tutte"):
        if not chiavi.presente("sec_contatto"):
            msg = ("Per cercare tra le società USA serve il contatto SEC (gratuito): aggiungilo in Impostazioni → "
                   "Fonti e chiavi.")
            if area == "usa":
                raise ErroreFonte(msg)
            note.append(msg)
        else:
            try:
                voci += _usa(testo, tipo, massimo, percorso)
            except Exception as e:  # noqa: BLE001 - errore della fonte USA: si mostra come nota
                if area == "usa":
                    raise ErroreFonte(str(e)) from e
                note.append(f"Stati Uniti: {e}")
    return {"voci": voci, "note": note}

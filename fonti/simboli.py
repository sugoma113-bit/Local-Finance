"""Simboli degli strumenti nelle varie fonti.

Nell'app ogni strumento ha un simbolo unico nello stile più diffuso: AAPL per gli USA, VWCE.DE per
Xetra, ENI.MI per Milano. Qui si traduce quel simbolo nel formato di ciascuna fonte e si riconosce
il mercato. Una fonte che non copre una borsa restituisce None.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Borsa:
    suffisso: str
    nome: str
    valuta: str
    mercato: str          # "US" oppure "EU"
    stooq: str | None
    eodhd: str | None
    alpha_vantage: str | None
    tiingo: bool = False


BORSE: dict[str, Borsa] = {
    "": Borsa("", "Stati Uniti", "USD", "US", "{t}.us", "{t}.US", "{t}", tiingo=True),
    ".DE": Borsa(".DE", "Xetra (Germania)", "EUR", "EU", "{t}.de", "{t}.XETRA", "{t}.DEX"),
    ".F": Borsa(".F", "Francoforte", "EUR", "EU", None, "{t}.F", "{t}.FRK"),
    ".MI": Borsa(".MI", "Borsa Italiana (Milano)", "EUR", "EU", None, "{t}.MI", None),
    ".L": Borsa(".L", "Londra", "GBP", "EU", "{t}.uk", "{t}.LSE", "{t}.LON"),
    ".AS": Borsa(".AS", "Amsterdam", "EUR", "EU", None, "{t}.AS", None),
    ".PA": Borsa(".PA", "Parigi", "EUR", "EU", None, "{t}.PA", None),
    ".SW": Borsa(".SW", "Svizzera", "CHF", "EU", None, "{t}.SW", None),
    ".MC": Borsa(".MC", "Madrid", "EUR", "EU", None, "{t}.MC", None),
}

# Codici di borsa di OpenFIGI (Bloomberg) -> suffisso dell'app
DA_OPENFIGI = {
    "US": "", "UN": "", "UQ": "", "UA": "", "UP": "", "UR": "", "UW": "", "UV": "", "UF": "",
    "GY": ".DE", "GR": ".DE", "GF": ".F", "IM": ".MI", "LN": ".L", "NA": ".AS", "FP": ".PA",
    "SW": ".SW", "SE": ".SW", "SM": ".MC",
}


def separa(ticker: str) -> tuple[str, Borsa | None]:
    """(radice, borsa): «VWCE.DE» -> ("VWCE", Xetra); «BRK.B» resta negli USA."""
    t = (ticker or "").strip().upper()
    m = re.match(r"^(.+?)(\.[A-Z]{1,3})$", t)
    if m and m.group(2) in BORSE:
        return m.group(1), BORSE[m.group(2)]
    if m:  # suffisso sconosciuto: borsa non riconosciuta
        if len(m.group(2)) == 2 and m.group(1).isalpha() and t.count(".") == 1 and len(m.group(1)) <= 5:
            # BRK.B, BF.B: classi di azioni USA
            return t, BORSE[""]
        return m.group(1), None
    return t, BORSE[""]


def borsa(ticker: str) -> Borsa | None:
    return separa(ticker)[1]


def mercato(ticker: str) -> str | None:
    b = borsa(ticker)
    return b.mercato if b else None


def per_fonte(ticker: str, fonte: str) -> str | None:
    """Il simbolo nel formato della fonte, oppure None se la fonte non copre quella borsa."""
    radice, b = separa(ticker)
    if b is None:
        return None
    if fonte == "tiingo":
        return radice if b.tiingo else None
    if fonte == "yahoo":
        return radice.replace(".", "-") + b.suffisso
    modello = getattr(b, fonte, None)
    if not modello:
        return None
    if fonte == "stooq":
        return modello.format(t=radice.lower().replace(".", "-"))
    if fonte == "eodhd":
        return modello.format(t=radice.replace(".", "-"))
    return modello.format(t=radice)


# ----------------------------------------------------------------- ISIN

def isin_valido(testo: str) -> bool:
    """Controlla forma e cifra di controllo di un codice ISIN (es. IE00BK5BQT80)."""
    s = (testo or "").strip().upper()
    if not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]", s):
        return False
    cifre = "".join(str(int(c, 36)) for c in s[:-1])
    totale = 0
    for i, c in enumerate(reversed(cifre)):
        n = int(c)
        if i % 2 == 0:
            n *= 2
            if n > 9:
                n -= 9
        totale += n
    return (10 - totale % 10) % 10 == int(s[-1])


def da_openfigi(ticker: str, codice_borsa: str) -> str | None:
    """Simbolo dell'app per un risultato di OpenFIGI (ticker + codice di borsa)."""
    suffisso = DA_OPENFIGI.get((codice_borsa or "").upper())
    if suffisso is None or not ticker:
        return None
    radice = ticker.strip().upper().replace("/", ".").replace(" ", "")
    return radice + suffisso

"""Formattazione e lettura di numeri all'italiana (1.234,56 €)."""

from __future__ import annotations

import math
import re

SIMBOLI_VALUTA = {"EUR": "€", "USD": "$", "GBP": "£", "CHF": "CHF", "JPY": "¥"}


def _manca(valore) -> bool:
    if valore is None:
        return True
    try:
        return math.isnan(float(valore))
    except (TypeError, ValueError):
        return True


def _separatori(testo: str) -> str:
    # Scambia , e . della formattazione inglese con quella italiana.
    return testo.replace(",", "§").replace(".", ",").replace("§", ".")


def decimali_prezzo(valore) -> int:
    """Decimali per un prezzo: 2 da 1 in su, 4 fino a 0,01, sotto almeno tre cifre significative
    (0,0000643 e non «0,0000»), al massimo 10."""
    import math
    try:
        x = abs(float(valore))
    except (TypeError, ValueError):
        return 2
    if not math.isfinite(x) or x == 0 or x >= 1:
        return 2
    if x >= 0.01:
        return 4
    return min(10, -math.floor(math.log10(x)) + 2)


def euro(valore, decimali: int = 0) -> str:
    if _manca(valore):
        return "—"
    return _separatori(f"{float(valore):,.{decimali}f}") + " €"


def importo(valore, valuta: str = "EUR", decimali: int = 2) -> str:
    """Importo con il simbolo della valuta indicata."""
    if _manca(valore):
        return "—"
    simbolo = SIMBOLI_VALUTA.get((valuta or "EUR").upper(), (valuta or "").upper())
    return _separatori(f"{float(valore):,.{decimali}f}") + f" {simbolo}"


def numero(valore, decimali: int = 2) -> str:
    if _manca(valore):
        return "—"
    return _separatori(f"{float(valore):,.{decimali}f}")


def quantita(valore) -> str:
    """Quantità con al massimo quattro decimali, senza zeri inutili: 12 · 0,5 · 3,1416."""
    if _manca(valore):
        return "—"
    testo = f"{float(valore):,.4f}".rstrip("0").rstrip(".")
    return _separatori(testo)


def percentuale(frazione, decimali: int = 1, segno: bool = False) -> str:
    """Accetta una frazione (0.153) e restituisce '15,3%'. Con segno=True: '+15,3%'."""
    if _manca(frazione):
        return "—"
    formato = f"{float(frazione) * 100:+,.{decimali}f}" if segno else f"{float(frazione) * 100:,.{decimali}f}"
    return _separatori(formato) + "%"


def grande(valore, valuta: str | None = None) -> str:
    """Numeri grandi in forma compatta: 1,23 mld, 456 mln."""
    if _manca(valore):
        return "—"
    v = float(valore)
    assoluto = abs(v)
    if assoluto >= 1e12:
        testo = _separatori(f"{v / 1e9:,.0f}") + " mld"  # es. 3.450 mld
        return testo + (f" {SIMBOLI_VALUTA.get(valuta.upper(), valuta.upper())}" if valuta else "")
    elif assoluto >= 1e9:
        testo = f"{v / 1e9:.2f} mld"
    elif assoluto >= 1e6:
        testo = f"{v / 1e6:.1f} mln"
    elif assoluto >= 1e3:
        testo = f"{v / 1e3:.1f} mila"
    else:
        testo = f"{v:.2f}"
    testo = testo.replace(".", ",")
    if valuta:
        testo += f" {SIMBOLI_VALUTA.get(valuta.upper(), valuta.upper())}"
    return testo


def conta(n, singolare: str, plurale: str, decimali: int = 0) -> str:
    """Numero seguito dal nome al singolare o al plurale: «1 giorno», «3 giorni», «1.250 giorni»."""
    if _manca(n):
        return f"— {plurale}"
    valore = float(n)
    nome = singolare if abs(valore - 1.0) < 1e-9 else plurale
    return f"{numero(valore, decimali)} {nome}"


def data_it(giorno) -> str:
    if giorno is None:
        return "—"
    try:
        return f"{giorno:%d/%m/%Y}"
    except (TypeError, ValueError):
        return str(giorno)


def analizza_numero(testo, migliaia_con_punto: bool = False) -> float:
    """Legge un numero scritto all'italiana o all'inglese. Ritorna NaN se non è un numero.

    «10.000» è ambiguo: diecimila all'italiana, dieci all'inglese. Con
    migliaia_con_punto=True vale la lettura italiana (punto = separatore delle migliaia).
    """
    if testo is None:
        return float("nan")
    if isinstance(testo, bool):
        return float("nan")
    if isinstance(testo, (int, float)):
        return float(testo) if math.isfinite(float(testo)) else float("nan")
    t = (
        str(testo).replace("€", "").replace("$", "").replace("£", "").replace("%", "")
        .replace("\xa0", "").replace(" ", "").replace("'", "").strip()
    )
    if not t or t.lower() in ("nan", "none", "null", "-", "—", "n.d."):
        return float("nan")
    if "," in t and "." in t:
        # Il separatore decimale è l'ultimo dei due che compare.
        if t.rfind(",") > t.rfind("."):
            t = t.replace(".", "").replace(",", ".")
        else:
            t = t.replace(",", "")
    elif "," in t:
        t = t.replace(",", ".")
    elif migliaia_con_punto and re.fullmatch(r"-?\d{1,3}(\.\d{3})+", t):
        t = t.replace(".", "")
    try:
        v = float(t)
    except ValueError:
        return float("nan")
    return v if math.isfinite(v) else float("nan")   # «inf» e «infinity» non sono numeri da salvare


def stile_italiano(valori) -> bool:
    """Vero se tra i valori compare una virgola decimale (es. «10,5»): allora il punto separa le migliaia."""
    for v in valori:
        if v is None:
            continue
        t = str(v).strip().rstrip("€%$£ ").strip()
        if re.search(r",\d{1,2}$", t):
            return True
    return False


_APOSTROFATE = {"del": "dell'", "al": "all'", "nel": "nell'", "il": "l'", "dal": "dall'", "sul": "sull'",
                "Il": "L'", "Nel": "Nell'", "Al": "All'", "Del": "Dell'"}
# Davanti a «zero» si usa la forma in -lo: «dello 0,5%», «nello 0% dei casi».
_DAVANTI_A_ZERO = {"del": "dello", "al": "allo", "nel": "nello", "il": "lo", "dal": "dallo", "sul": "sullo",
                   "Il": "Lo", "Nel": "Nello", "Al": "Allo", "Del": "Dello"}


def _cifre_iniziali(testo: str) -> tuple[str, bool]:
    """Parte intera con cui comincia il testo (senza grassetto) e se è preceduta da un segno."""
    testo = str(testo).strip().lstrip("*_")  # eventuale grassetto Markdown
    if testo[:1] in "+-−":
        return "", True
    cifre = ""
    for c in testo:
        if c.isdigit():
            cifre += c
        elif c == "." and cifre:  # separatore delle migliaia
            continue
        else:
            break
    return cifre, False


def _inizia_per_vocale(testo: str) -> bool:
    """Vero se il numero, letto ad alta voce, comincia per vocale (uno, otto, undici, ottanta...)."""
    cifre, con_segno = _cifre_iniziali(testo)
    if con_segno or not cifre:  # con il segno davanti non si elide: «del +8%»
        return False
    n = int(cifre)
    if n in (1, 8, 11):
        return True
    for base in (10, 100, 1000, 10000):  # ottanta, ottocento, ottomila, ottantamila
        if 8 * base <= n < 9 * base:
            return True
    return 11000 <= n < 12000  # undicimila


def art(preposizione: str, testo: str) -> str:
    """Unisce articolo e numero rispettando l'elisione: art("del", "8%") -> "dell'8%", art("del", "5%") -> "del 5%"."""
    if preposizione in _APOSTROFATE and _inizia_per_vocale(testo):
        return _APOSTROFATE[preposizione] + str(testo)
    cifre, con_segno = _cifre_iniziali(testo)
    if preposizione in _DAVANTI_A_ZERO and not con_segno and cifre and int(cifre) == 0:
        return f"{_DAVANTI_A_ZERO[preposizione]} {testo}"
    return f"{preposizione} {testo}"

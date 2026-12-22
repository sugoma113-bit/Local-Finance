"""Un solo modo di leggere numeri e date scritti da una persona o presi da un file.

Regole (app in italiano):
- virgola e punto insieme: l'ultimo dei due è il decimale («1.234,56», «1,234.56»);
- solo la virgola: è il decimale («12,5», «1,374»);
- solo il punto con 1-2 cifre dopo («12.5», «3.75»): è il decimale (il tastierino numerico scrive il punto);
- solo il punto a gruppi di tre («1.500», «1.250.000»): separatore delle migliaia. Per gli importi in euro
  è sempre così (millecinquecento). Per prezzi e quantità è ambiguo (un ETF può valere 1,25 o 1.250 €):
  il valore è letto come migliaia e l'alternativa decimale è proposta all'utente;
- «inf», «NaN», testo e numeri non finiti non sono numeri validi.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import date, datetime

# gruppi di tre cifre dopo il punto; mai con uno zero davanti («0.500» è per forza un decimale)
_MIGLIAIA_COL_PUNTO = re.compile(r"-?[1-9]\d{0,2}(\.\d{3})+")
_DECIMALE_COL_PUNTO = re.compile(r"-?\d*\.\d{1,2}")
# celle dei file che valgono «vuoto» (non un errore)
VUOTI = {"", "nan", "none", "null", "-", "—", "–", "n.d.", "nd", "n/a", "na"}
_VUOTI = VUOTI

TIPI = ("importo", "prezzo", "quantita", "percentuale", "numero")


@dataclass
class Numero:
    valore: float | None
    ambiguo: bool = False             # «1.250» in un prezzo o in una quantità
    alternativa: float | None = None  # l'altra lettura possibile (1,25)
    errore: str | None = None         # messaggio in italiano se il testo non è un numero valido

    @property
    def valido(self) -> bool:
        return self.errore is None and self.valore is not None


_CODICI = re.compile(r"(?i)(?<![a-z])(euro|eur|usd|gbp|chf|dollari)(?![a-z])")


def _pulisci(testo: str) -> str:
    t = _CODICI.sub("", str(testo))
    t = (t.replace("€", "").replace("$", "").replace("£", "").replace("%", "")
         .replace("\xa0", "").replace("\u202f", "").replace(" ", "").replace("'", "").replace("−", "-")
         .replace("–", "-").strip())
    if t.startswith("+"):
        t = t[1:]
    if len(t) > 1 and t.endswith("-") and t[:-1].replace(".", "").replace(",", "").isdigit():
        t = "-" + t[:-1]   # meno finale di alcuni estratti: «25,00-»
    return t


def leggi_numero(testo, tipo: str = "numero", minimo: float | None = None,
                 massimo: float | None = None) -> Numero:
    """Legge un numero secondo le regole del modulo. Vuoto → Numero(None) senza errore."""
    if testo is None or isinstance(testo, bool):
        return Numero(None)
    if isinstance(testo, (int, float)):
        v = float(testo)
        if math.isnan(v):
            return Numero(None)
        return _limiti(Numero(v), minimo, massimo) if math.isfinite(v) else Numero(None, errore="Non è un numero valido.")
    t = _pulisci(testo)
    if not t:
        return Numero(None)
    if t.lower() in ("nan", "inf", "infinity", "-inf", "-infinity") or "e" in t.lower():
        return Numero(None, errore=f"«{str(testo).strip()}» non è un numero valido: scrivi le cifre, per esempio 1.234,56.")
    negativo = False
    if t.startswith("(") and t.endswith(")"):
        negativo, t = True, t[1:-1]
    ambiguo, alternativa = False, None
    if "," in t and "." in t:
        if t.rfind(",") > t.rfind("."):
            t = t.replace(".", "").replace(",", ".")
        else:
            t = t.replace(",", "")
    elif "," in t:
        if t.count(",") > 1:   # «1,234,567»: migliaia all'inglese
            t = t.replace(",", "")
        else:
            t = t.replace(",", ".")
    elif _MIGLIAIA_COL_PUNTO.fullmatch(t):
        decimale = t if t.count(".") == 1 else None
        t = t.replace(".", "")
        if tipo in ("prezzo", "quantita", "numero") and decimale is not None:
            ambiguo = True
            try:
                alternativa = float(decimale)
            except ValueError:
                alternativa = None
    elif t.count(".") > 1:
        return Numero(None, errore=f"«{testo}» non è un numero valido.")
    try:
        v = float(t)
    except ValueError:
        return Numero(None, errore=f"«{testo}» non è un numero valido: scrivi le cifre, per esempio 1.234,56.")
    if not math.isfinite(v):
        return Numero(None, errore=f"«{testo}» non è un numero valido.")
    if negativo:
        v = -v
        alternativa = -alternativa if alternativa is not None else None
    return _limiti(Numero(v, ambiguo, alternativa), minimo, massimo)


def _limiti(n: Numero, minimo, massimo) -> Numero:
    if n.valore is None:
        return n
    if minimo is not None and n.valore < minimo:
        n.errore = f"Il valore deve essere almeno {minimo:g}."
    elif massimo is not None and n.valore > massimo:
        n.errore = f"Il valore è troppo grande (al massimo {massimo:,.0f}).".replace(",", ".")
    return n


def valore(testo, tipo: str = "numero") -> float:
    """Il valore letto oppure NaN (comodo per i dati presi dai file)."""
    n = leggi_numero(testo, tipo)
    return n.valore if n.valido else float("nan")


def stile_colonna(valori) -> str:
    """«italiano», «inglese», «incerto» o «misto» per una colonna di un file, guardando tutti i valori.

    - italiano: virgola decimale («12,5», «1,374»), «1.234,5», più gruppi col punto («1.000.000»), «0,500»;
    - inglese: punto decimale («12.5», «0.500»), «1,234.5», più gruppi con la virgola («1,000,000»);
    - «1,250» (una virgola e tre cifre) è italiano, salvo che la colonna abbia prove inglesi;
    - incerto: ci sono solo numeri come «1.250»;
    - misto: prove italiane e inglesi insieme (file incollato da più fonti): si legge cella per cella."""
    it = en = virgola3 = punto3 = False
    for v in valori:
        if v is None or isinstance(v, (int, float)):
            continue
        t = _pulisci(v).strip("()").lstrip("-")
        if not t or t.lower() in VUOTI:
            continue
        if "," in t and "." in t:
            if t.rfind(",") > t.rfind("."):
                it = True
            else:
                en = True
        elif "," in t:
            if t.count(",") > 1:
                en = True
            elif re.fullmatch(r"[1-9]\d{0,2},\d{3}", t):
                virgola3 = True
            else:
                it = True
        elif "." in t:
            if t.count(".") > 1:
                it = True        # «1.000.000»: solo migliaia all'italiana
            elif _MIGLIAIA_COL_PUNTO.fullmatch(t):
                punto3 = True
            else:
                en = True        # «12.5», «0.500», «3.1416»
    if virgola3 and not en and not it:
        return "incerto_virgola"   # solo «1,300»: 1,3 all'italiana o 1.300 all'inglese? si avvisa
    if it and en:
        return "misto"
    if it:
        return "italiano"
    if en:
        return "inglese"
    if punto3:
        return "incerto"
    return "inglese"


def leggi_in_colonna(testo, stile: str) -> float:
    """Valore di una cella secondo lo stile della sua colonna (NaN se vuoto o non è un numero).

    «incerto_migliaia» legge «1.250» come milleduecentocinquanta (colonne di importi in euro)."""
    if testo is None or isinstance(testo, bool):
        return float("nan")
    if isinstance(testo, (int, float)):
        v = float(testo)
        return v if math.isfinite(v) else float("nan")
    t = _pulisci(testo)
    if t.lower() in VUOTI or "e" in t.lower():
        return float("nan")
    if stile == "misto":
        n = leggi_numero(t, "importo")
        return float(n.valore) if n.valido else float("nan")
    negativo = t.startswith("(") and t.endswith(")")
    t = t.strip("()")
    if stile in ("italiano", "incerto_migliaia", "incerto_virgola"):
        t = t.replace(".", "").replace(",", ".")
    else:   # inglese o incerto: il punto è il decimale (formato dei file esportati dai programmi)
        t = t.replace(",", "")
    try:
        v = float(t)
    except ValueError:
        return float("nan")
    if not math.isfinite(v):
        return float("nan")
    return -v if negativo else v


# ======================================================================= date

DATA_MINIMA = date(1970, 1, 1)
_FORMATI = ("%Y-%m-%d", "%d/%m/%Y", "%d.%m.%Y", "%d-%m-%Y", "%Y/%m/%d", "%d/%m/%y", "%m/%d/%Y")


def _prova(testo: str, formato: str) -> date | None:
    t = testo.strip()
    t = t[:10] if formato.startswith("%Y") else t.split()[0] if t else t
    try:
        return datetime.strptime(t, formato).date()
    except (ValueError, IndexError):
        return None


def deduci_formato(valori) -> tuple[str | None, bool]:
    """Il formato che legge tutte le date della colonna e se la scelta giorno/mese è incerta.

    Con «04/03/2026» si sceglie giorno/mese (all'italiana) ma la scelta è incerta finché nessun giorno supera 12."""
    testi = [str(v).strip() for v in valori if v is not None and str(v).strip() and str(v).strip().lower() != "nan"]
    if not testi:
        return None, False
    buoni = [f for f in _FORMATI if all(_prova(t, f) is not None for t in testi)]
    if not buoni:
        return None, False
    scelto = buoni[0]
    incerto = scelto == "%d/%m/%Y" and "%m/%d/%Y" in buoni
    return scelto, incerto


def leggi_data(testo, formato: str | None = None, minimo: date = DATA_MINIMA,
               massimo: date | None = None) -> date:
    """Data da un testo (o da un datetime). Solleva ValueError con un messaggio in italiano."""
    if isinstance(testo, datetime):
        giorno = testo.date()
    elif isinstance(testo, date):
        giorno = testo
    else:
        t = str(testo or "").strip()
        if not t or t.lower() in ("nan", "nat", "none"):
            raise ValueError("Manca la data.")
        giorno = None
        for f in ([formato] if formato else []) + [f for f in _FORMATI if f != formato and f != "%m/%d/%Y"]:
            giorno = _prova(t, f)
            if giorno is not None:
                break
        if giorno is None:
            raise ValueError(f"La data «{t}» non è valida (scrivi giorno/mese/anno, per esempio 04/03/2026).")
    if giorno < minimo:
        raise ValueError(f"La data {giorno:%d/%m/%Y} è troppo vecchia: controlla l'anno.")
    if massimo is not None and giorno > massimo:
        raise ValueError(f"La data {giorno:%d/%m/%Y} è nel futuro.")
    return giorno

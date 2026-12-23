"""Orari delle borse: aperta o chiusa, ultima seduta conclusa, quando riapre. Tutto calcolato in locale.

I fusi orari si calcolano qui (regole dell'ora legale europea e statunitense) per non dipendere dal fuso
impostato sul PC né dal pacchetto «tzdata» su Windows: si parte sempre dall'ora UTC.

Le festività seguono le regole dei calendari ufficiali (Borsa Italiana, Deutsche Börse/Xetra, Euronext,
London Stock Exchange, NYSE): feste fisse, Pasqua, giorni «osservati». Per le borse con un calendario
meno usato (Svizzera, Madrid) le regole sono indicative e la pagina lo dice («calendario stimato»).
I calendari ufficiali si pubblicano un anno per volta: le regole coprono gli anni noti (ANNI_VERIFICATI),
gli altri anni sono marcati come stimati.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

ANNI_VERIFICATI = (2026, 2027)
# anni in cui le regole sono state confrontate con il calendario ufficiale di ciascuna borsa
VERIFICATI_PER_BORSA = {"MI": (2026, 2027), "DE": (2026,), "F": (2026,), "PA": (2026, 2027), "AS": (2026, 2027),
                        "L": (2026, 2027), "US": (2026, 2027)}
# Borsa Italiana: il 24 e il 31 dicembre chiusa del tutto nel 2026; dal 2027 chiude solo il Trading After Hours
MILANO_VIGILIE_CHIUSE = (2026,)
MARGINE_CHIUSURA = timedelta(minutes=45)   # dopo la chiusura, il tempo che le fonti impiegano a pubblicarla

GIORNI = ("lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica")
GIORNI_BREVI = ("lun", "mar", "mer", "gio", "ven", "sab", "dom")


# ------------------------------------------------------------------ fusi orari

def _ultima_domenica(anno: int, mese: int) -> date:
    g = date(anno, mese + 1, 1) - timedelta(days=1) if mese < 12 else date(anno, 12, 31)
    return g - timedelta(days=(g.weekday() + 1) % 7)


def _ennesima(anno: int, mese: int, giorno_settimana: int, n: int) -> date:
    """n-esimo giorno della settimana del mese (n=1 primo); giorno_settimana 0 = lunedì."""
    g = date(anno, mese, 1)
    g += timedelta(days=(giorno_settimana - g.weekday()) % 7)
    return g + timedelta(weeks=n - 1)


def _ultimo(anno: int, mese: int, giorno_settimana: int) -> date:
    g = date(anno, mese + 1, 1) - timedelta(days=1) if mese < 12 else date(anno, 12, 31)
    return g - timedelta(days=(g.weekday() - giorno_settimana) % 7)


ZONE = {
    # zona: (ore standard rispetto a UTC, regola dell'ora legale)
    "europa": (1, "ue"),     # Milano, Francoforte, Parigi, Amsterdam, Zurigo, Madrid
    "londra": (0, "ue"),
    "new_york": (-5, "usa"),
}


def _scarto(zona: str, istante: datetime) -> timedelta:
    """Differenza fra l'ora locale della zona e UTC in un dato istante (UTC)."""
    base, regola = ZONE[zona]
    anno = istante.year
    if regola == "ue":   # dall'ultima domenica di marzo all'ultima di ottobre, alle 01:00 UTC
        inizio = datetime.combine(_ultima_domenica(anno, 3), time(1), timezone.utc)
        fine = datetime.combine(_ultima_domenica(anno, 10), time(1), timezone.utc)
    else:                # dalla seconda domenica di marzo alla prima di novembre, alle 2:00 locali
        inizio = datetime.combine(_ennesima(anno, 3, 6, 2), time(2), timezone.utc) - timedelta(hours=base)
        fine = datetime.combine(_ennesima(anno, 11, 6, 1), time(2), timezone.utc) - timedelta(hours=base + 1)
    return timedelta(hours=base + (1 if inizio <= istante < fine else 0))


def locale(zona: str, istante: datetime) -> datetime:
    """Ora locale (senza fuso) di un istante UTC."""
    istante = istante.astimezone(timezone.utc)
    return (istante + _scarto(zona, istante)).replace(tzinfo=None)


def a_utc(zona: str, giorno: date, ora: time) -> datetime:
    """Istante UTC di un'ora locale (gli orari di borsa non cadono mai nell'ora del cambio)."""
    ingenuo = datetime.combine(giorno, ora)
    prova = (ingenuo - timedelta(hours=ZONE[zona][0])).replace(tzinfo=timezone.utc)
    return (ingenuo - _scarto(zona, prova)).replace(tzinfo=timezone.utc)


def ora_italiana(istante: datetime) -> datetime:
    return locale("europa", istante)


# ------------------------------------------------------------------ festività

def pasqua(anno: int) -> date:
    """Domenica di Pasqua (calendario gregoriano, algoritmo anonimo)."""
    a, b, c = anno % 19, anno // 100, anno % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_) // 451
    mese = (h + l_ - 7 * m + 114) // 31
    giorno = (h + l_ - 7 * m + 114) % 31 + 1
    return date(anno, mese, giorno)


def _osservato_usa(g: date) -> date:
    """Festa USA di sabato → venerdì, di domenica → lunedì."""
    if g.weekday() == 5:
        return g - timedelta(days=1)
    if g.weekday() == 6:
        return g + timedelta(days=1)
    return g


def _feste_londra(anno: int) -> dict[date, str]:
    p = pasqua(anno)
    feste = {p - timedelta(days=2): "Venerdì Santo", p + timedelta(days=1): "Lunedì dell'Angelo",
             _ennesima(anno, 5, 0, 1): "festa di inizio maggio", _ultimo(anno, 5, 0): "festa di primavera",
             _ultimo(anno, 8, 0): "festa d'estate"}
    capodanno = date(anno, 1, 1)
    while capodanno.weekday() >= 5:
        capodanno += timedelta(days=1)
    feste[capodanno] = "Capodanno"
    natale, s_stefano = date(anno, 12, 25), date(anno, 12, 26)
    # Natale o Santo Stefano nel fine settimana: la festa passa ai primi giorni feriali successivi
    usati = set()
    for g, nome in ((natale, "Natale"), (s_stefano, "Santo Stefano")):
        while g.weekday() >= 5 or g in usati:
            g += timedelta(days=1)
        usati.add(g)
        feste[g] = nome
    return feste


def _feste_usa(anno: int) -> dict[date, str]:
    feste = {
        _ennesima(anno, 1, 0, 3): "Martin Luther King Day",
        _ennesima(anno, 2, 0, 3): "Presidents' Day",
        pasqua(anno) - timedelta(days=2): "Venerdì Santo",
        _ultimo(anno, 5, 0): "Memorial Day",
        _osservato_usa(date(anno, 6, 19)): "Juneteenth",
        _osservato_usa(date(anno, 7, 4)): "Indipendenza",
        _ennesima(anno, 9, 0, 1): "Labor Day",
        _ennesima(anno, 11, 3, 4): "Ringraziamento",
        _osservato_usa(date(anno, 12, 25)): "Natale",
    }
    capodanno = date(anno, 1, 1)
    if capodanno.weekday() == 6:          # domenica → lunedì; di sabato non si sposta al venerdì prima
        feste[capodanno + timedelta(days=1)] = "Capodanno"
    elif capodanno.weekday() < 5:
        feste[capodanno] = "Capodanno"
    return feste


def _feste_europa(anno: int, codice: str) -> dict[date, str]:
    p = pasqua(anno)
    feste = {date(anno, 1, 1): "Capodanno", p - timedelta(days=2): "Venerdì Santo",
             p + timedelta(days=1): "Lunedì dell'Angelo", date(anno, 5, 1): "Festa del lavoro",
             date(anno, 12, 25): "Natale", date(anno, 12, 26): "Santo Stefano"}
    if codice in ("DE", "F", "SW", "MC") or (codice == "MI" and anno in MILANO_VIGILIE_CHIUSE):
        feste[date(anno, 12, 24)] = "Vigilia di Natale"
        feste[date(anno, 12, 31)] = "San Silvestro"
    if codice == "MI":
        feste[date(anno, 8, 15)] = "Ferragosto"
    if codice == "SW":
        feste[date(anno, 1, 2)] = "San Bertoldo"
        feste[p + timedelta(days=39)] = "Ascensione"
        feste[p + timedelta(days=50)] = "Lunedì di Pentecoste"
        feste[date(anno, 8, 1)] = "Festa nazionale svizzera"
    return feste


# ------------------------------------------------------------------ borse

@dataclass(frozen=True)
class Sede:
    codice: str          # «MI», «DE», «US»…
    nome: str            # nome breve per la pagina
    zona: str
    apre: time
    chiude: time
    regole_ufficiali: bool = True


SEDI: dict[str, Sede] = {
    ".MI": Sede("MI", "Milano", "europa", time(9, 0), time(17, 30)),
    ".DE": Sede("DE", "Xetra", "europa", time(9, 0), time(17, 30)),
    ".F": Sede("F", "Francoforte", "europa", time(8, 0), time(22, 0)),
    ".PA": Sede("PA", "Parigi", "europa", time(9, 0), time(17, 30)),
    ".AS": Sede("AS", "Amsterdam", "europa", time(9, 0), time(17, 30)),
    ".L": Sede("L", "Londra", "londra", time(8, 0), time(16, 30)),
    "": Sede("US", "New York", "new_york", time(9, 30), time(16, 0)),
    ".SW": Sede("SW", "Zurigo", "europa", time(9, 0), time(17, 30), regole_ufficiali=False),
    ".MC": Sede("MC", "Madrid", "europa", time(9, 0), time(17, 30), regole_ufficiali=False),
}


def sede_del_ticker(ticker: str) -> tuple[str, Sede] | None:
    from .fonti import simboli
    b = simboli.borsa(ticker)
    if b is None or b.suffisso not in SEDI:
        return None
    return b.suffisso, SEDI[b.suffisso]


def festa(sede: Sede, giorno: date) -> str | None:
    """Nome della festività che chiude la borsa in quel giorno (None se è un giorno di seduta o un fine settimana)."""
    if sede.codice == "US":
        feste = _feste_usa(giorno.year)
    elif sede.codice == "L":
        feste = _feste_londra(giorno.year)
    else:
        feste = _feste_europa(giorno.year, sede.codice)
    return feste.get(giorno)


def e_seduta(sede: Sede, giorno: date) -> bool:
    return giorno.weekday() < 5 and festa(sede, giorno) is None


def orario(sede: Sede, giorno: date) -> tuple[time, time]:
    """Apertura e chiusura locali in quel giorno, con le chiusure anticipate di fine anno e degli USA."""
    apre, chiude = sede.apre, sede.chiude
    if sede.codice in ("PA", "AS") and (giorno.month, giorno.day) in ((12, 24), (12, 31)):
        chiude = time(14, 5)
    elif sede.codice == "L" and (giorno.month, giorno.day) in ((12, 24), (12, 31)):
        chiude = time(12, 30)
    elif sede.codice == "US":
        anno = giorno.year
        dopo_ringraziamento = _ennesima(anno, 11, 3, 4) + timedelta(days=1)
        if giorno == dopo_ringraziamento or (giorno.month, giorno.day) == (12, 24):
            chiude = time(13, 0)
        elif (giorno.month, giorno.day) == (7, 3) and date(anno, 7, 4).weekday() < 5:
            chiude = time(13, 0)
    return apre, chiude


def stimato(sede: Sede, anno: int) -> bool:
    return not sede.regole_ufficiali or anno not in VERIFICATI_PER_BORSA.get(sede.codice, ())


def _seduta_successiva(sede: Sede, giorno: date) -> date:
    g = giorno
    while not e_seduta(sede, g):
        g += timedelta(days=1)
    return g


def _seduta_precedente(sede: Sede, giorno: date) -> date:
    g = giorno
    while not e_seduta(sede, g):
        g -= timedelta(days=1)
    return g


def _adesso(adesso: datetime | None) -> datetime:
    if adesso is None:
        return datetime.now(timezone.utc)
    return adesso if adesso.tzinfo else adesso.replace(tzinfo=timezone.utc)


@dataclass
class StatoBorsa:
    suffisso: str
    nome: str
    aperta: bool
    motivo: str                 # «aperta», «prima dell'apertura», «dopo la chiusura», «fine settimana», «festività: Natale»
    ultima_seduta: date         # ultima seduta con la chiusura già disponibile (chiusura + margine)
    chiude: datetime | None     # se aperta: quando chiude (ora italiana)
    riapre: datetime | None     # se chiusa: quando riapre (ora italiana)
    stimato: bool


def ultima_seduta_conclusa(suffisso: str, adesso: datetime | None = None) -> date:
    """Ultimo giorno di seduta la cui chiusura dovrebbe essere già pubblicata dalle fonti."""
    sede = SEDI[suffisso]
    ora = _adesso(adesso)
    oggi = locale(sede.zona, ora).date()
    if e_seduta(sede, oggi):
        chiusura = a_utc(sede.zona, oggi, orario(sede, oggi)[1])
        if ora >= chiusura + MARGINE_CHIUSURA:
            return oggi
    return _seduta_precedente(sede, oggi - timedelta(days=1))


def stato(suffisso: str, adesso: datetime | None = None) -> StatoBorsa:
    sede = SEDI[suffisso]
    ora = _adesso(adesso)
    oggi = locale(sede.zona, ora).date()
    seduta_oggi = e_seduta(sede, oggi)
    ultima = ultima_seduta_conclusa(suffisso, ora)
    if seduta_oggi:
        apre, chiude = orario(sede, oggi)
        t_apre, t_chiude = a_utc(sede.zona, oggi, apre), a_utc(sede.zona, oggi, chiude)
        if t_apre <= ora < t_chiude:
            return StatoBorsa(suffisso, sede.nome, True, "aperta", ultima, ora_italiana(t_chiude), None,
                              stimato(sede, oggi.year))
        if ora < t_apre:
            return StatoBorsa(suffisso, sede.nome, False, "prima dell'apertura", ultima, None,
                              ora_italiana(t_apre), stimato(sede, oggi.year))
        motivo = "dopo la chiusura"
    elif oggi.weekday() >= 5:
        motivo = "fine settimana"
    else:
        motivo = f"festività: {festa(sede, oggi)}"
    prossimo = _seduta_successiva(sede, oggi + timedelta(days=1))
    riapre = ora_italiana(a_utc(sede.zona, prossimo, orario(sede, prossimo)[0]))
    return StatoBorsa(suffisso, sede.nome, False, motivo, ultima, None, riapre,
                      stimato(sede, oggi.year) or stimato(sede, prossimo.year))


def quando(momento: datetime, adesso: datetime | None = None) -> str:
    """«alle 9:00», «domani alle 9:00», «lun 28/12 alle 9:00» (ora italiana)."""
    oggi = ora_italiana(_adesso(adesso)).date()
    ora = f"{momento.hour}:{momento.minute:02d}"
    if momento.date() == oggi:
        return f"alle {ora}"
    if momento.date() == oggi + timedelta(days=1):
        return f"domani alle {ora}"
    return f"{GIORNI_BREVI[momento.weekday()]} {momento:%d/%m} alle {ora}"


def frase(s: StatoBorsa, adesso: datetime | None = None) -> str:
    """«Milano chiusa · riapre lun 28/12 alle 9:00», «New York aperta · chiude alle 22:00»."""
    if s.aperta:
        testo = f"{s.nome} aperta · chiude {quando(s.chiude, adesso)}"
    else:
        perche = f" ({s.motivo.split(': ', 1)[1]})" if s.motivo.startswith("festività") else ""
        testo = f"{s.nome} chiusa{perche} · riapre {quando(s.riapre, adesso)}"
    return testo + (" (orario stimato)" if s.stimato else "")


def riassunto(suffissi, adesso: datetime | None = None) -> list[StatoBorsa]:
    """Stato delle borse indicate, nell'ordine Milano, Europa, Londra, New York, altre."""
    ordine = list(SEDI)
    visti = sorted({s for s in suffissi if s in SEDI}, key=ordine.index)
    return [stato(s, adesso) for s in visti]

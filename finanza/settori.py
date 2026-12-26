"""Gruppo (settore per le azioni, classe per gli altri strumenti) e simbolo delle righe dei titoli, tutto in locale.

Niente loghi: sono marchi delle società. Al loro posto un simbolo con le lettere del ticker (ENI, ENEL, ISP),
tondo per le azioni e quadrato per gli ETF/ETC, colorato secondo il gruppo.

- Azioni: il settore, fisso per i titoli principali (classificazione semplificata in 6 gruppi; per gli altri
  titoli il settore non si conosce senza rete, quindi resta neutro, mai indovinato).
- Altri strumenti: la classe (ETF azionario, obbligazionario, oro e materie prime, cripto), dal tipo e dal nome.

I colori evitano il verde e il rosso (guadagno/perdita), il giallo (stella e avvisi) e il blu e l'arancio della
modalità per daltonici; il colore non è mai l'unico segnale: forma del simbolo e nome del gruppo sotto il titolo.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import operazioni


@dataclass(frozen=True)
class Gruppo:
    nome: str          # «Tecnologia», «ETF azionario»…
    colore: str        # fondo del simbolo (temi scuri); le lettere sono scure
    quadrato: bool     # forma: quadrato arrotondato per ETF/ETC, cerchio per le azioni


GRUPPI: dict[str, Gruppo] = {g.nome: g for g in (
    Gruppo("Tecnologia", "#A494FA", False),
    Gruppo("Finanza", "#E9D5FF", False),
    Gruppo("Industria", "#CBD5E1", False),
    Gruppo("Energia", "#D6B48A", False),
    Gruppo("Consumi", "#F9A8D4", False),
    Gruppo("Salute", "#A5F3FC", False),
    Gruppo("ETF azionario", "#C7D2FE", True),
    Gruppo("ETF obbligazionario", "#E2E8F0", True),
    Gruppo("Oro e materie prime", "#E9D3B0", True),
    Gruppo("Cripto", "#F0ABFC", True),
)}

# settore dei titoli principali (classificazione semplificata, verificata sulle attività principali delle società)
PRINCIPALI: dict[str, str] = {
    "ENI.MI": "Energia", "ENEL.MI": "Energia", "ISP.MI": "Finanza", "UCG.MI": "Finanza",
    "RACE.MI": "Consumi", "STLAM.MI": "Consumi", "G.MI": "Finanza", "LDO.MI": "Industria",
    "PST.MI": "Finanza", "STMMI.MI": "Tecnologia",
    "SAP.DE": "Tecnologia", "SIE.DE": "Industria", "ALV.DE": "Finanza", "DTE.DE": "Tecnologia",
    "MBG.DE": "Consumi", "BMW.DE": "Consumi", "ADS.DE": "Consumi", "AIR.DE": "Industria",
    "ASML.AS": "Tecnologia", "MC.PA": "Consumi", "OR.PA": "Consumi", "TTE.PA": "Energia",
    "AAPL": "Tecnologia", "MSFT": "Tecnologia", "NVDA": "Tecnologia", "AMZN": "Consumi",
    "GOOGL": "Tecnologia", "META": "Tecnologia", "TSLA": "Consumi", "AVGO": "Tecnologia",
    "JPM": "Finanza", "V": "Finanza", "LLY": "Salute", "NFLX": "Tecnologia", "KO": "Consumi",
    "XOM": "Energia",
    "VWCE.DE": "ETF azionario", "EUNL.DE": "ETF azionario", "SXR8.DE": "ETF azionario",
    "SXRV.DE": "ETF azionario", "IS3N.DE": "ETF azionario", "EUNH.DE": "ETF obbligazionario",
    "4GLD.DE": "Oro e materie prime",
    # resto del FTSE MIB e grandi titoli europei e americani (settori GICS, raggruppati come sopra;
    # chimica e materiali di base non hanno un gruppo e restano neutri)
    "A2A.MI": "Energia", "AMP.MI": "Salute", "AZM.MI": "Finanza", "BAMI.MI": "Finanza", "BMED.MI": "Finanza",
    "BPE.MI": "Finanza", "BMPS.MI": "Finanza", "CPR.MI": "Consumi", "DIA.MI": "Salute", "ERG.MI": "Energia",
    "FBK.MI": "Finanza", "HER.MI": "Energia", "IG.MI": "Energia", "IVG.MI": "Industria", "MB.MI": "Finanza",
    "MONC.MI": "Consumi", "NEXI.MI": "Finanza", "PIRC.MI": "Consumi", "PRY.MI": "Industria", "REC.MI": "Salute",
    "SPM.MI": "Energia", "SRG.MI": "Energia", "TEN.MI": "Energia", "TRN.MI": "Energia", "TIT.MI": "Tecnologia",
    "UNI.MI": "Finanza", "BC.MI": "Consumi", "BGN.MI": "Finanza", "IP.MI": "Industria", "INW.MI": "Tecnologia",
    "LTMC.MI": "Consumi", "FCT.MI": "Industria",
    "VOW3.DE": "Consumi", "BAYN.DE": "Salute", "DBK.DE": "Finanza", "MUV2.DE": "Finanza", "IFX.DE": "Tecnologia",
    "RHM.DE": "Industria", "RMS.PA": "Consumi", "SU.PA": "Industria", "BNP.PA": "Finanza", "SAN.PA": "Salute",
    "SAN.MC": "Finanza", "ITX.MC": "Consumi", "IBE.MC": "Energia", "NESN.SW": "Consumi", "ROG.SW": "Salute",
    "NOVN.SW": "Salute",
    "UNH": "Salute", "JNJ": "Salute", "PFE": "Salute", "MRK": "Salute", "MA": "Finanza", "BRK.B": "Finanza",
    "PG": "Consumi", "WMT": "Consumi", "HD": "Consumi", "PEP": "Consumi", "COST": "Consumi", "ORCL": "Tecnologia",
    "AMD": "Tecnologia", "INTC": "Tecnologia", "DIS": "Tecnologia", "CVX": "Energia", "BA": "Industria",
    "CAT": "Industria", "GE": "Industria",
}

# come la classe si scrive sotto il titolo, quando è utile dirla
ETICHETTE = {"Oro e materie prime": "Oro (ETC)"}
_DA_CATEGORIA = {"ETF e fondi": "ETF azionario", "Obbligazioni": "ETF obbligazionario",
                 "Materie prime": "Oro e materie prime", "Cripto": "Cripto"}


def _testo(x) -> str:
    """Dalle tabelle possono arrivare NaN o None al posto di un testo vuoto."""
    return x if isinstance(x, str) else ""


def gruppo(ticker: str | None, tipo: str | None = None, nome: str | None = None) -> Gruppo | None:
    """Settore (azioni principali) o classe dello strumento; None se non si sa (simbolo neutro)."""
    ticker, tipo, nome = _testo(ticker), _testo(tipo), _testo(nome)
    t = ticker.strip().upper()
    if t not in PRINCIPALI and "-" in t and "." not in t:
        t_punto = t.replace("-", ".")   # classi di azioni USA scritte col trattino (BRK-B = BRK.B)
        if t_punto in PRINCIPALI:
            t = t_punto
    if t in PRINCIPALI:
        return GRUPPI[PRINCIPALI[t]]
    cat = operazioni.categoria(tipo, nome, t or None)
    if cat == "Azioni" or cat == "Altro":
        return None
    nome_gruppo = _DA_CATEGORIA.get(cat)
    parole = set("".join(c if c.isalnum() else " " for c in f"{tipo or ''} {nome or ''}".lower()).split())
    if nome_gruppo == "ETF azionario" and ("etf" not in parole or parole & {"lifestrategy", "multi", "balanced",
                                                                         "bilanciato", "misto", "allocation"}):
        return None   # fondo generico o misto: non diciamo «azionario» senza saperlo
    return GRUPPI.get(nome_gruppo) if nome_gruppo else None


SPIEGAZIONI = {
    "Tecnologia": "tecnologia, software, semiconduttori, internet, media e telecomunicazioni",
    "Finanza": "banche, assicurazioni, pagamenti e gestori del risparmio",
    "Industria": "industria, costruzioni, difesa e trasporti",
    "Energia": "petrolio, gas, elettricità e servizi di rete",
    "Consumi": "auto, lusso, commercio e beni di uso quotidiano",
    "Salute": "farmaci, apparecchi medici e sanità",
    "ETF azionario": "fondo quotato che investe in azioni",
    "ETF obbligazionario": "fondo quotato che investe in obbligazioni",
    "Oro e materie prime": "strumento che segue oro, argento o altre materie prime",
    "Cripto": "criptovaluta o strumento che la segue",
}


def spiegazione(g: Gruppo | None) -> str:
    """Una riga che dice cosa comprende il gruppo, per il suggerimento sul simbolo."""
    if g is None:
        return "settore non noto: il colore si vede solo per i titoli principali, non lo indoviniamo"
    return f"{etichetta(g)}: {SPIEGAZIONI.get(g.nome, '')}".rstrip(": ")


def etichetta(g: Gruppo | None) -> str:
    return ETICHETTE.get(g.nome, g.nome) if g else ""


def e_quadrato(g: Gruppo | None, tipo: str | None) -> bool:
    """ETF ed ETC quadrati, azioni tonde (anche senza settore)."""
    if g is not None:
        return g.quadrato
    return _testo(tipo).strip().upper() in ("ETF", "ETC", "ETP", "FONDO")


def lettere(ticker: str | None, nome: str | None = None) -> str:
    """Lettere del simbolo: la radice del ticker (ENI, ENEL, ISP; STLAM → STL); senza ticker le iniziali del nome."""
    ticker, nome = _testo(ticker), _testo(nome)
    parti = ticker.strip().upper().split(".")
    radice = (parti[1] if parti[0] == "DEMO" and len(parti) > 1 else parti[0]).split("-")[0]   # DEMO.MONDO → MON
    radice = "".join(c for c in radice if c.isalnum())
    if radice and not (len(radice) == 12 and radice[:2].isalpha() and radice[2:].isalnum() and any(
            ch.isdigit() for ch in radice)):   # un ISIN non è un simbolo leggibile
        return radice if len(radice) <= 4 else radice[:3]
    parole = [p for p in "".join(c if c.isalnum() else " " for c in (nome or "")).split()
              if p.upper() not in {"DE", "DI", "DEL", "THE", "AND", "INC", "SPA", "AG", "SE", "PLC", "CORP"}]
    if not parole:
        return "?"
    return (parole[0][0] + (parole[1][0] if len(parole) > 1 else "")).upper()

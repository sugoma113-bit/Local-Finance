"""OpenFIGI: dal codice ISIN ai simboli di borsa. Servizio gratuito, anche senza chiave
(circa 25 richieste al minuto). Riceve solo l'ISIN. Documentazione: https://www.openfigi.com/api
"""

from __future__ import annotations

from .http import ErroreFonte, invia_json
from .simboli import BORSE, da_openfigi, isin_valido

BASE = "https://api.openfigi.com/v3"
NOME = "OpenFIGI"


def cerca_isin(isin: str, base: str | None = None, timeout: float = 20) -> list[dict]:
    """Quotazioni dello strumento nelle borse coperte dall'app: simbolo, nome, borsa, valuta proposta."""
    codice = (isin or "").strip().upper()
    if not isin_valido(codice):
        raise ErroreFonte("Il codice ISIN non è valido (controlla lettere e cifre).", 400)
    dati = invia_json(f"{base or BASE}/mapping", [{"idType": "ID_ISIN", "idValue": codice}], None, timeout, NOME)
    if not isinstance(dati, list) or not dati or not isinstance(dati[0], dict):
        raise ErroreFonte(f"{NOME} ha restituito un formato inatteso.")
    if "warning" in dati[0] or not dati[0].get("data"):
        raise ErroreFonte(f"{NOME} non conosce questo ISIN.", 404)
    risultati, visti = [], set()
    for voce in dati[0]["data"]:
        simbolo = da_openfigi(voce.get("ticker") or "", voce.get("exchCode") or "")
        if not simbolo or simbolo in visti:
            continue
        visti.add(simbolo)
        suffisso = "." + simbolo.rsplit(".", 1)[1] if "." in simbolo and "." + simbolo.rsplit(".", 1)[1] in BORSE else ""
        b = BORSE[suffisso]
        risultati.append({"simbolo": simbolo, "nome": (voce.get("name") or "").title(), "borsa": b.nome,
                          "valuta": b.valuta, "tipo": voce.get("securityType2") or voce.get("securityType") or "",
                          "isin": codice})
    if not risultati:
        raise ErroreFonte("Lo strumento esiste, ma non è quotato nelle borse che l'app sa aggiornare.", 404)
    ordine = ["", ".DE", ".MI", ".AS", ".PA", ".L", ".F", ".SW", ".MC"]
    risultati.sort(key=lambda r: ordine.index("." + r["simbolo"].rsplit(".", 1)[1])
                   if "." in r["simbolo"] and "." + r["simbolo"].rsplit(".", 1)[1] in ordine else 0)
    return risultati

"""Chiavi delle fonti dati nella cassaforte delle credenziali di Windows (Gestione credenziali).

Le chiavi non vengono mai scritte nell'archivio, nelle esportazioni o nelle copie di sicurezza.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass

import keyring
from keyring.errors import KeyringError, PasswordDeleteError

SERVIZIO = "Local Finance"


@dataclass(frozen=True)
class Fonte:
    chiave: str
    nome: str
    descrizione: str
    registrazione: str
    segreta: bool = True


FONTI: tuple[Fonte, ...] = (
    Fonte("tiingo", "Tiingo", "Prezzi di azioni ed ETF USA", "https://www.tiingo.com/account/api/token"),
    Fonte("stooq", "Stooq", "Prezzi di azioni ed ETF europei (codice «apikey» dal link di download)",
          "https://stooq.com/q/d/?s=spy.us&get_apikey"),
    Fonte("fred", "FRED", "Dati macroeconomici USA", "https://fred.stlouisfed.org/docs/api/api_key.html"),
    Fonte("alpha_vantage", "Alpha Vantage", "Riserva per i prezzi", "https://www.alphavantage.co/support/#api-key"),
    Fonte("eodhd", "EODHD", "Riserva per i prezzi", "https://eodhd.com/register"),
    Fonte("sec_contatto", "Contatto per SEC", "Nome ed e-mail richiesti da SEC per scaricare i bilanci USA",
          "https://www.sec.gov/os/accessing-edgar-data", segreta=False),
)
PER_CHIAVE = {f.chiave: f for f in FONTI}


class ErroreCassaforte(RuntimeError):
    previsto = True   # errore spiegato all'utente: nel registro basta il messaggio


_preparata = False


def _prepara() -> None:
    global _preparata
    if _preparata:
        return
    if sys.platform == "win32":
        # scelta esplicita: evita la ricerca automatica, che nell'eseguibile può non trovare nulla
        from keyring.backends import Windows
        keyring.set_keyring(Windows.WinVaultKeyring())
    _preparata = True


def disponibile() -> bool:
    _prepara()
    try:
        return keyring.get_keyring().priority > 0
    except Exception:
        return False


def leggi(nome: str) -> str | None:
    _prepara()
    try:
        return keyring.get_password(SERVIZIO, nome)
    except KeyringError as e:
        raise ErroreCassaforte(str(e)) from e


def salva(nome: str, valore: str) -> None:
    valore = (valore or "").strip()
    if not valore:
        elimina(nome)
        return
    _prepara()
    try:
        keyring.set_password(SERVIZIO, nome, valore)
    except KeyringError as e:
        raise ErroreCassaforte(f"Non riesco a salvare la chiave nella cassaforte di Windows: {e}") from e


def elimina(nome: str) -> None:
    _prepara()
    try:
        keyring.delete_password(SERVIZIO, nome)
    except PasswordDeleteError:
        pass
    except KeyringError as e:
        raise ErroreCassaforte(str(e)) from e


def presenti() -> dict[str, bool]:
    esito = {}
    for f in FONTI:
        try:
            esito[f.chiave] = bool(leggi(f.chiave))
        except ErroreCassaforte:
            esito[f.chiave] = False
    return esito


def mascherata(valore: str | None) -> str:
    if not valore:
        return ""
    return "•" * 8 + valore[-4:] if len(valore) > 6 else "•" * len(valore)

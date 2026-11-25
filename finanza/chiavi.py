"""Accesso alle chiavi delle fonti dal nucleo di calcolo.

Il nucleo non sa dove stanno le chiavi: l'app registra una funzione di lettura (la cassaforte delle
credenziali di Windows). Senza registrazione si leggono le variabili d'ambiente
LOCALFINANCE_CHIAVE_<NOME> (utile per prove a riga di comando).
"""

from __future__ import annotations

import os
from typing import Callable

_lettore: Callable[[str], str | None] | None = None


def registra_lettore(funzione: Callable[[str], str | None] | None) -> None:
    global _lettore
    _lettore = funzione


def leggi(nome: str) -> str:
    """La chiave (o il contatto) per la fonte «nome»; stringa vuota se manca."""
    if _lettore is not None:
        try:
            return (_lettore(nome) or "").strip()
        except Exception:
            return ""
    return os.environ.get(f"LOCALFINANCE_CHIAVE_{nome.upper()}", "").strip()


def presente(nome: str) -> bool:
    return bool(leggi(nome))

"""Kuerzel statt Account-Name des Rekordspielers aus Wingman-Daten. Server und App rechnen es
gleich: der Server speichert nur Kuerzel, die App findet daran den Rekordspieler im Top-Log.
Liegt auch im Server-Paket, deshalb nur Standardbibliothek.
"""

from __future__ import annotations

import hashlib
import re

KUERZEL = re.compile(r"^rk-[0-9a-f]{24}$")


def konto_form(konto: object) -> str:
    """Kontoname ohne Unterschied zwischen Wingman ("Name_1234") und Log ("Name.1234")."""
    return konto.replace(".", "_").casefold() if isinstance(konto, str) else ""


def kuerzel(link: str, konto: str) -> str:
    """Kuerzel des Rekordspielers statt seines Account-Namens; ein Kuerzel bleibt, wie es ist.
    Haengt am Log-Link, damit dasselbe Konto in zwei Logs verschieden heisst.
    """
    if KUERZEL.match(konto):
        return konto
    return "rk-" + hashlib.sha256(f"{link}|{konto_form(konto)}".encode()).hexdigest()[:24]

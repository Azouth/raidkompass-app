"""Pruefung ganzer Zahlen aus fremder Eingabe (Seite, Server, Dateien).

Wahrheitswerte zaehlen nie als Zahl, obwohl Python `True` als 1 behandelt: sonst wuerde aus
`true` der Seite still die Nummer 1. Floats wie 3.0 gelten hier nicht als ganz.
"""

from __future__ import annotations

# Groesste Nummer, die JavaScript noch genau darstellt; groessere kaemen verfaelscht an.
NUMMER_MAX = 2**53 - 1


def ganz(wert: object, mindestens: int | None = None, hoechstens: int | None = None) -> bool:
    """Ganze Zahl (kein Wahrheitswert) in den Grenzen, beide einschliesslich; None heisst offen."""
    if not isinstance(wert, int) or isinstance(wert, bool):
        return False
    return (mindestens is None or wert >= mindestens) and (hoechstens is None or wert <= hoechstens)


def nummer(wert: object) -> int | None:
    """Positive Nummer bis `NUMMER_MAX` (Datenbank- oder Server-Id), sonst None."""
    return wert if ganz(wert, 1, NUMMER_MAX) else None

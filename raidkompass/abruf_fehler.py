"""Fehler eines Abrufs fremder Antworten (Wingman, Skill-Symbole). Eigene Datei ohne httpx: die
Logik-Module `wingman` und `symbole` brauchen die Klasse, duerfen aber kein httpx kennen.
Geworfen wird sie von `app/abruf_grenzen.py` (Netz) und von `wingman` (Format der Antwort).
"""

from __future__ import annotations


class AbrufFehler(Exception):
    """Ein Abruf ist gescheitert; `code` sagt warum (netz, status_<n>, zu_gross, zu_langsam, json,
    antwort_fehler, format)."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code

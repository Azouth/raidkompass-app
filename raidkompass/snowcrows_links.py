"""Links auf Seiten von Snow Crows: Knopf auf der Kampfseite und "Benchmark-Variante" je Raid-Platz.

Snow Crows erlaubt Links, aber keine Uebernahme von Inhalten. Darum stehen in der Konfig nur
Adressen und unsere eigene Einordnung (Klasse, Spezialisierung, Rolle), nie Build-Daten.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from raidkompass.konfig import adresse_sicher, konfig_datei

DATEI = "snowcrows.json"


def adresse(spez: str | None, art: str | None) -> str:
    """Seite fuer Spezialisierung und Schadensart, sonst die Uebersicht (nur aus der Konfig)."""
    sc = konfig_datei(DATEI)
    return (sc["builds"].get(spez) or {}).get(art) or sc["rueckfall"]


def hat(spez: str | None, art: str | None) -> bool:
    """Gibt es fuer Spezialisierung und Schadensart eine eigene Seite?"""
    return art in (konfig_datei(DATEI)["builds"].get(spez) or {})


def erlaubt(url: object) -> bool:
    """Nur https auf dem Host aus der Konfig, ohne Steuerzeichen."""
    return (
        isinstance(url, str)
        and adresse_sicher(url)
        and url.startswith("https://")
        and urlsplit(url).hostname == konfig_datei(DATEI)["host"]
    )


def plaetze(klasse: str | None = None) -> list[dict]:
    """Raid-Plaetze (ohne Adresse) in der Reihenfolge der Konfig, auf Wunsch nur einer Klasse."""
    return [
        {k: v for k, v in p.items() if k != "url"}
        for p in konfig_datei(DATEI)["raid_plaetze"]
        if klasse is None or p["klasse"] == klasse
    ]


def platz_adresse(platz_id: object) -> str | None:
    """Adresse eines Raid-Platzes, oder None bei unbekannter id."""
    return next(
        (p["url"] for p in konfig_datei(DATEI)["raid_plaetze"] if p["id"] == platz_id), None
    )

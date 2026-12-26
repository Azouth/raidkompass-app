"""Gepflegte Raid-Builds laden und fuer die Seite ordnen, aus `konfig/builds/` (darunter Metabattle,
CC BY-SA 4.0). "Wird geprueft": der Build stammt von vor dem letzten Balance-Termin oder
`pruefung.status` ist weder `ok` noch `quelle_alt`; solche Builds sind nie "Empfohlen".
`quelle_alt` bleibt empfohlen mit Hinweis, bis ein Patch nach `pruefung.datum` kommt.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from raidkompass import sprache
from raidkompass.konfig import konfig_datei, konfig_pfad

ORDNER = "builds"
QUELLE_ALT = "quelle_alt"
METABATTLE = "metabattle"


def dateien(wurzel: Path | None = None) -> dict[str, dict]:
    """Alle Build-Dateien als {relativer Pfad: Inhalt}, z. B. `metabattle/heal-firebrand.json`."""
    wurzel = wurzel or konfig_pfad(ORDNER)
    return {
        p.relative_to(wurzel).as_posix(): json.loads(p.read_text(encoding="utf8"))
        for p in sorted(wurzel.rglob("*.json"))
    }


def laden(wurzel: Path | None = None) -> list[dict]:
    """Alle Builds, sortiert nach Klasse, Rolle und Name; Texte in der Sprache der App
    (`sprache.ueberlagern`).
    """
    regeln = konfig_datei("raid_builds.json")
    klassen = [k["id"] for k in regeln["klassen"]]
    rollen = regeln["rollen"]
    # Uebersetzt sind die Dateien der obersten Ebene (`konfig/en/builds/<name>.json`, wie
    # `konfig/uebersetzung.json` builds); Unterordner wie `metabattle/` bleiben, wie sie sind.
    builds = [
        b if "/" in pfad else sprache.ueberlagern("builds", Path(pfad).stem, b)
        for pfad, b in dateien(wurzel).items()
    ]
    return sorted(
        builds,
        key=lambda b: (klassen.index(b["klasse"]), rollen.index(b["rolle"]), b["anzeige_name"]),
    )


def balance_termine(patches: dict | None = None) -> list[str]:
    """Daten der Balance-Patches (JJJJ-MM-TT), aufsteigend."""
    patches = patches or konfig_datei("patches.json")
    return sorted(p["datum"] for p in patches["patches"] if p["art"] == "balance")


def wird_geprueft(build: dict, termine: list[str], heute: date) -> bool:
    """True, wenn ein Balance-Termin nach `balance_stand` liegt und schon erreicht ist, oder der
    Build nicht als `ok` geprueft ist."""
    status = build["pruefung"]["status"]
    if status not in ("ok", QUELLE_ALT):
        return True
    # Bei alter Quelle zaehlt der Tag unserer Pruefung: die Patches davor kennt der Faktencheck.
    stand = build["pruefung"]["datum"] if status == QUELLE_ALT else build["balance_stand"]
    tag = heute.isoformat()
    return any(stand < t <= tag for t in termine)


def quelle_alt_seit(build: dict, termine: list[str], heute: date) -> str | None:
    """Datum des letzten Balance-Patches, den die Quelle noch nicht kennt (Hinweis auf der
    Build-Seite); None, wenn der Status nicht `quelle_alt` ist oder der Build geprueft wird."""
    if build["pruefung"]["status"] != QUELLE_ALT or wird_geprueft(build, termine, heute):
        return None
    tag = heute.isoformat()
    return max((t for t in termine if build["balance_stand"] < t <= tag), default=None)


def empfohlen(builds: list[dict], klasse: str, termine: list[str], heute: date) -> dict | None:
    """Der "Fang hiermit an"-Build einer Klasse, oder None, wenn er gerade geprueft wird."""
    for b in builds:
        if b["klasse"] == klasse and b["empfohlen"] and not wird_geprueft(b, termine, heute):
            return b
    return None


def kurzform(build: dict, termine: list[str], heute: date) -> dict:
    """Was Einstieg und Klassenseite je Build brauchen (ohne Ausruestung und Texte)."""
    return {
        "id": build["id"],
        "klasse": build["klasse"],
        "spezialisierung": build["spezialisierung"],
        "spez_de": build["anzeige"][f"spez:{build['build']['spez'][-1]['id']}"]["name"],
        "anzeige_name": build["anzeige_name"],
        "rolle": build["rolle"],
        "nur_bosse": build["nur_bosse"],
        "einsteiger": build["einsteiger"],
        "schwierigkeit": build["schwierigkeit"],
        "leicht": build.get("leicht"),
        "kurz": build["texte"]["kurz"],
        "wird_geprueft": wird_geprueft(build, termine, heute),
        "empfohlen": build["empfohlen"] and not wird_geprueft(build, termine, heute),
    }


def uebersicht(builds: list[dict], termine: list[str], heute: date) -> dict:
    """Klassen in fester Reihenfolge mit Builds und empfohlenem Build, dazu Rollen und Fragen."""
    regeln = konfig_datei("raid_builds.json")
    klassen = []
    for k in regeln["klassen"]:
        eigene = [kurzform(b, termine, heute) for b in builds if b["klasse"] == k["id"]]
        start = empfohlen(builds, k["id"], termine, heute)
        klassen.append({**k, "builds": eigene, "empfohlen": start["id"] if start else None})
    return {
        "klassen": klassen,
        "rollen": regeln["rollen"],
        "sonderrollen": regeln["sonderrollen"],
        "hilf_mir_waehlen": regeln["hilf_mir_waehlen"],
    }


def finden(builds: list[dict], build_id: str) -> dict | None:
    """Ein Build nach id, oder None."""
    return next((b for b in builds if b["id"] == build_id), None)

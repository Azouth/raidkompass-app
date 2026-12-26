"""Mechaniken je Spieler und am Gegner aus dem EI-JSON, eingeordnet nach dem Mechanik-Katalog.

Aufruf von Hand: `python -m raidkompass.mechaniken <json oder json.gz>`.

Treffer derselben Mechanik im Abstand unter `episoden.luecke_ms` sind eine Episode (EI zaehlt
Bodenflaechen je Tick). Nicht im Katalog heisst `unbekannt`; trifft eine Mechanik viele der Squad
(`gruppenthema.anteil`), ist sie Gruppenthema und zaehlt nicht persoenlich.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from raidkompass import katalog
from raidkompass.ei import json_lesen
from raidkompass.kampf import ist_spieler
from raidkompass.konfig import konfig_datei

UNBEKANNT = "unbekannt"
AUFGABE = "aufgabe"
KITER = "kiter"


def spieler_liste(d: dict) -> list[dict]:
    """Squad-Spieler in Log-Reihenfolge; der Index ist die Spieler-Nummer `nr` im Bericht."""
    return [p for p in d.get("players") or [] if ist_spieler(p)]


def ist_cm(d: dict) -> bool:
    """CM oder Legendary CM; nur dann gelten Katalog-Eintraege mit `nur_cm`."""
    return bool(d.get("isCM") or d.get("isLegendaryCM"))


def ereignisse(d: dict) -> dict[str, dict[str, list[int]]]:
    """Zeiten (ms, aufsteigend) je Akteur und EI-Kurzname; Zeiten vor Logbeginn zaehlen als 0."""
    ergebnis: dict[str, dict[str, list[int]]] = {}
    for mechanik in d.get("mechanics") or []:
        name = mechanik.get("name")
        if not name:
            continue
        for eintrag in mechanik.get("mechanicsData") or []:
            akteur = eintrag.get("actor")
            zeit = eintrag.get("time")
            if akteur is None or zeit is None:
                continue
            ergebnis.setdefault(akteur, {}).setdefault(name, []).append(max(0, int(zeit)))
    for je_name in ergebnis.values():
        for zeiten in je_name.values():
            zeiten.sort()
    return ergebnis


def episoden_beginne(zeiten: list[int], luecke_ms: int) -> list[int]:
    """Beginn jeder Episode; ein Treffer startet eine neue, wenn der vorige luecke_ms her ist."""
    beginne: list[int] = []
    letzte = None
    for zeit in sorted(zeiten):
        if letzte is None or zeit - letzte >= luecke_ms:
            beginne.append(zeit)
        letzte = zeit
    return beginne


def je_spieler(
    d: dict, katalog_boss: dict | None, aufgaben: dict[int, list[str]], cfg: dict
) -> dict[int, list[dict]]:
    """Mechaniken jedes Spielers (`nr` -> Liste im Format `mechanik` des Kampfberichts).

    `aufgaben` kommt aus `aufgaben.erkennen`, `cfg` ist `konfig/bewertung.json`.
    """
    spieler = spieler_liste(d)
    treffer = ereignisse(d)
    allgemein = katalog.allgemein_namen()
    cm = ist_cm(d)
    luecke = cfg["episoden"]["luecke_ms"]
    regel = cfg["aufgaben"]["kiter"].get(str(d.get("triggerID"))) or {}
    eigene = [treffer.get(p.get("name"), {}) for p in spieler]
    betroffen: dict[str, int] = {}
    for namen in eigene:
        for name in namen:
            betroffen[name] = betroffen.get(name, 0) + 1
    ergebnis: dict[int, list[dict]] = {}
    for nr, namen in enumerate(eigene):
        liste = []
        for name, zeiten in namen.items():
            eintrag = katalog.in_boss(katalog_boss, name, cm)
            if name in allgemein or (eintrag and eintrag["betrifft"] != "spieler"):
                continue
            art = eintrag["art"] if eintrag else UNBEKANNT
            if KITER in aufgaben.get(nr, []) and name == regel.get("mechanik_top"):
                art = AUFGABE
            beginne = episoden_beginne(zeiten, luecke)
            liste.append(
                {
                    "ei_name": name,
                    "art": art,
                    "episoden": len(beginne),
                    "zeiten_ms": beginne,
                    "gruppenthema": betroffen[name] >= cfg["gruppenthema"]["anteil"] * len(spieler),
                    "vorlaeufig": katalog.vorlaeufig(eintrag) if eintrag else False,
                }
            )
        ergebnis[nr] = sorted(liste, key=lambda m: (m["zeiten_ms"][0], m["ei_name"]))
    return ergebnis


def gegner(d: dict, katalog_boss: dict | None, cfg: dict) -> list[dict]:
    """Ereignisse am Boss oder an Adds, keinem Spieler zugeordnet: Katalog-Eintraege mit `betrifft:
    gegner` und unbekannte Namen, deren Akteur kein Squad-Spieler ist. Nie ein persoenlicher
    Fehler.
    """
    namen_spieler = {p.get("name") for p in spieler_liste(d)}
    allgemein = katalog.allgemein_namen()
    cm = ist_cm(d)
    gesammelt: dict[str, list[int]] = {}
    eintraege: dict[str, dict | None] = {}
    for akteur, je_name in ereignisse(d).items():
        for name, zeiten in je_name.items():
            eintrag = katalog.in_boss(katalog_boss, name, cm)
            if name in allgemein:
                continue
            gegner_eintrag = eintrag is not None and eintrag["betrifft"] == "gegner"
            fremd_unbekannt = eintrag is None and akteur not in namen_spieler
            if gegner_eintrag or fremd_unbekannt:
                gesammelt.setdefault(name, []).extend(zeiten)
                eintraege[name] = eintrag
    liste = []
    for name, zeiten in gesammelt.items():
        eintrag = eintraege[name]
        beginne = episoden_beginne(zeiten, cfg["episoden"]["luecke_ms"])
        liste.append(
            {
                "ei_name": name,
                "art": eintrag["art"] if eintrag else UNBEKANNT,
                "episoden": len(beginne),
                "zeiten_ms": beginne,
                "vorlaeufig": katalog.vorlaeufig(eintrag) if eintrag else False,
            }
        )
    return sorted(liste, key=lambda m: (m["zeiten_ms"][0], m["ei_name"]))


def main(argv: list[str] | None = None) -> int:
    """Kommandozeile: druckt Mechaniken je Spieler (mit erkannten Aufgaben) und am Gegner."""
    # aufgaben nutzt die Hilfen dieses Moduls; oben importiert waere es ein Kreis.
    from raidkompass import aufgaben

    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print("Aufruf: python -m raidkompass.mechaniken <json>")
        return 2
    d = json_lesen(Path(argv[0]))
    cfg = konfig_datei("bewertung.json")
    boss_id = int(d.get("triggerID") or 0)
    boss = katalog.boss(boss_id)
    erkannt = aufgaben.erkennen(d, boss_id, cfg)
    ausgabe = {"spieler": je_spieler(d, boss, erkannt, cfg), "gegner": gegner(d, boss, cfg)}
    print(json.dumps(ausgabe, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

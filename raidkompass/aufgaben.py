"""Aufgaben je Spieler erkennen: Katalog-Aufgaben aus EI-Mechaniken plus Kiter ueber Positionen.
Eine Aufgabe ist nie ein persoenlicher Fehler. Kiter ist genau ein Spieler, der lange genug weit
von den anderen weg ist (bei Sabetha: die Flak-Mechanik deutlich oefter hat); bei Mehrdeutigkeit
lieber kein Kiter als ein falscher.
"""

from __future__ import annotations

import json
import math
import statistics
import sys
from pathlib import Path

from raidkompass import katalog
from raidkompass.ei import json_lesen
from raidkompass.konfig import konfig_datei
from raidkompass.mechaniken import KITER, ereignisse, ist_cm, spieler_liste


def erkennen(d: dict, boss_id: int, cfg: dict) -> dict[int, list[str]]:
    """Aufgaben jedes Spielers (`nr` -> Schluessel, Kiter zuerst, sonst alphabetisch). `boss_id` ist
    die triggerID, `cfg` ist `konfig/bewertung.json`.
    """
    spieler = spieler_liste(d)
    treffer = ereignisse(d)
    katalog_boss = katalog.boss(boss_id)
    cm = ist_cm(d)
    ergebnis: dict[int, list[str]] = {}
    for nr, p in enumerate(spieler):
        schluessel = set()
        for name in treffer.get(p.get("name"), {}):
            eintrag = katalog.in_boss(katalog_boss, name, cm)
            if eintrag and eintrag["art"] == "aufgabe" and eintrag["betrifft"] == "spieler":
                schluessel.add(katalog.schluessel(eintrag))
        ergebnis[nr] = sorted(schluessel)
    regel = cfg["aufgaben"]["kiter"].get(str(boss_id))
    if regel:
        nr = kiter(d, spieler, regel, cfg["aufgaben"]["andere_min"])
        if nr is None or not _top_bei_mechanik(spieler, treffer, nr, regel.get("mechanik_top")):
            nr = _deutlich_meiste(spieler, treffer, regel)
        if nr is not None:
            ergebnis[nr] = [KITER, *ergebnis[nr]]
    return ergebnis


def kiter(d: dict, spieler: list[dict], regel: dict, andere_min: int) -> int | None:
    """Nummer des einzigen Spielers, der weit weg von der Gruppe steht, oder None."""
    meta = d.get("combatReplayMetaData") or {}
    zoll, takt = meta.get("inchToPixel"), meta.get("pollingRate")
    if not zoll or not takt:
        return None
    bahnen = [p.get("combatReplayData") or {} for p in spieler]
    weit = [0] * len(spieler)
    gemessen = [0] * len(spieler)
    for zeit in range(0, int(d.get("durationMS") or 0) + 1, takt):
        orte = [replay_ort(bahn, zeit, takt) for bahn in bahnen]
        for nr, ort in enumerate(orte):
            andere = [o for j, o in enumerate(orte) if j != nr and o is not None]
            if ort is None or len(andere) < andere_min:
                continue
            mitte_x = statistics.median(o[0] for o in andere)
            mitte_y = statistics.median(o[1] for o in andere)
            gemessen[nr] += 1
            if math.dist(ort, (mitte_x, mitte_y)) / zoll > regel["abstand_inch"]:
                weit[nr] += 1
    kandidaten = [
        nr
        for nr in range(len(spieler))
        if gemessen[nr] and weit[nr] / gemessen[nr] >= regel["zeit_anteil_min"]
    ]
    return kandidaten[0] if len(kandidaten) == 1 else None


def replay_ort(bahn: dict, zeit: int, takt: int) -> tuple[float, float] | None:
    """Ort in Pixeln; None ohne Position oder wenn der Spieler down, tot oder weg ist."""
    for art in ("down", "dead", "dc"):
        for von, bis in bahn.get(art) or []:
            if von <= zeit < bis:
                return None
    positionen = bahn.get("positions") or []
    index = (zeit - int(bahn.get("start") or 0)) // takt
    if not 0 <= index < len(positionen):
        return None
    x, y = positionen[index][:2]
    return float(x), float(y)


def _top_bei_mechanik(spieler: list[dict], treffer: dict, nr: int, mechanik: str | None) -> bool:
    """Ohne Mechanik wahr; sonst muss `nr` allein die meisten Eintraege dieser Mechanik haben."""
    if not mechanik:
        return True
    zahlen = [len(treffer.get(p.get("name"), {}).get(mechanik, [])) for p in spieler]
    andere = [z for j, z in enumerate(zahlen) if j != nr]
    return zahlen[nr] > max(andere, default=0)


def _deutlich_meiste(spieler: list[dict], treffer: dict, regel: dict) -> int | None:
    """Spieler mit deutlich den meisten Eintraegen von `mechanik_top`, sonst None. Nur mit
    `mechanik_faktor` in der Regel (Sabetha): mindestens `mechanik_min` Eintraege und mindestens
    `mechanik_faktor`-mal so viele wie der Zweite.
    """
    mechanik, faktor = regel.get("mechanik_top"), regel.get("mechanik_faktor")
    if not mechanik or not faktor:
        return None
    zahlen = sorted(
        (
            (len(treffer.get(p.get("name"), {}).get(mechanik, [])), nr)
            for nr, p in enumerate(spieler)
        ),
        reverse=True,
    )
    if not zahlen:
        return None
    (erster, nr), zweiter = zahlen[0], zahlen[1][0] if len(zahlen) > 1 else 0
    return nr if erster >= regel["mechanik_min"] and erster >= faktor * zweiter else None


def main(argv: list[str] | None = None) -> int:
    """Kommandozeile: druckt die erkannten Aufgaben je Spieler als JSON."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print("Aufruf: python -m raidkompass.aufgaben <json>")
        return 2
    d = json_lesen(Path(argv[0]))
    erkannt = erkennen(d, int(d.get("triggerID") or 0), konfig_datei("bewertung.json"))
    print(json.dumps(erkannt, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Downs und Tode als Episoden mit Ursache, Folgetod und Aufgabe.

Aufruf von Hand: `python -m raidkompass.tode <json oder json.gz>` druckt die Episoden.

Ursache `mechanik`: Katalog-Treffer desselben Spielers kurz vor oder nach der Episode (davor
gewinnt), sonst `treffer` (kein Tipp), sonst `unbekannt`. Folgetod gibt es nur im Wipe
(`noten.wipe_ab`); Folgetod und Aufgabe (nur der Kiter) zaehlen nie.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

from raidkompass import aufgaben, katalog
from raidkompass.ei import json_lesen
from raidkompass.konfig import konfig_datei
from raidkompass.mechaniken import KITER, ereignisse, ist_cm, spieler_liste

DOWN, TOD = "down", "tod"
# Reihenfolge bei gleicher Zeit: erst hinfallen, dann sterben, zuletzt aufstehen.
STATUS = {"Downed": 0, "Dead": 1, "DC": 2, "Got up": 3, "Resp": 3}
UNBEKANNT = {"art": "unbekannt", "ei_name": None, "skill": None, "abstand_ms": None}
AUSGEFALLEN, ENDE = "ausgefallen", "ende"


def episoden(
    d: dict, katalog_boss: dict | None, aufgaben_je: dict[int, list[str]], cfg: dict
) -> list[dict]:
    """Alle Episoden des Kampfes, nach Zeit sortiert. `aufgaben_je` kommt aus `aufgaben.erkennen`,
    `cfg` ist `konfig/bewertung.json`.
    """
    spieler = spieler_liste(d)
    treffer = ereignisse(d)
    roh = []
    for nr, p in enumerate(spieler):
        roh.extend(_verlauf(nr, treffer.get(p.get("name"), {})))
    roh.sort(key=lambda e: (e["zeit_ms"], e["nr"], e["art"] == TOD))
    fenster = cfg["ursache"]["fenster_ms"]
    ursachen = []
    for e in roh:
        p = spieler[e["nr"]]
        ursache = _mechanik(treffer.get(p.get("name"), {}), katalog_boss, ist_cm(d), e, fenster)
        if ursache is None and e["art"] == TOD:
            ursache = _treffer(p, d.get("skillMap") or {}, e["zeit_ms"], fenster)
        ursachen.append(ursache or dict(UNBEKANNT))
    kollaps, wipe_ab = None, None
    if not d.get("success"):
        regel = cfg["folgetod"]
        kollaps = _letzter_kollaps(roh, math.ceil(regel["ausgefallen_anteil"] * len(spieler)))
        wipe_ende = int(d.get("durationMS") or 0) - regel["ende_s"] * 1000
        ende = next(
            (
                e["zeit_ms"]
                for e, u in zip(roh, ursachen, strict=True)
                if e["zeit_ms"] >= wipe_ende and u["art"] != "mechanik"
            ),
            None,
        )
        wipe_ab = min((g for g in (kollaps, ende) if g is not None), default=None)
    ergebnis = []
    for e, ursache in zip(roh, ursachen, strict=True):
        grund = None
        if wipe_ab is not None and e["zeit_ms"] >= wipe_ab:
            grund = AUSGEFALLEN if kollaps is not None and e["zeit_ms"] >= kollaps else ENDE
        aufgabe = KITER in aufgaben_je.get(e["nr"], []) and ursache["art"] != "mechanik"
        ergebnis.append(
            {
                **e,
                "ursache": ursache,
                "folgetod": grund is not None,
                "folgetod_grund": grund,
                "aufgabe": aufgabe,
                "zaehlt": grund is None and not aufgabe,
            }
        )
    return ergebnis


def ausgefallen(episoden_liste: list[dict], nr: int, zeit: int) -> int:
    """Wie viele andere Spieler zur Zeit `zeit` schon down oder tot sind. Gleichzeitige Episoden
    zaehlen nicht mit: sechs Downs in derselben Millisekunde sind ein Ereignis, kein
    Folgeschaden.
    """
    return len(
        {
            e["nr"]
            for e in episoden_liste
            if e["nr"] != nr
            and e["zeit_ms"] < zeit
            and (e["ende_ms"] is None or e["ende_ms"] > zeit)
        }
    )


def beginnt_ausfall(e: dict, episoden_liste: list[dict]) -> bool:
    """Down, oder Tod ohne Down davor: ein Ausfall (Down mit anschliessendem Tod zaehlt einmal)."""
    if e.get("art") == DOWN:
        return True
    return not any(
        d.get("art") == DOWN and d.get("nr") == e.get("nr") and d.get("ende_ms") == e.get("zeit_ms")
        for d in episoden_liste
    )


def _letzter_kollaps(roh: list[dict], grenze: int) -> int | None:
    """Beginn des letzten Zusammenbruchs, nach dem die Squad nicht mehr aufsteht; sonst None.
    Zusammenbruch: schon `grenze` andere Spieler ausgefallen; Erholung: spaeter wieder weniger
    als `grenze` zugleich.
    """
    beginn = None
    for e in roh:
        if beginn is not None and _erholt(roh, beginn, e["zeit_ms"], grenze):
            beginn = None
        if beginn is None and ausgefallen(roh, e["nr"], e["zeit_ms"]) >= grenze:
            beginn = e["zeit_ms"]
    if beginn is not None and _erholt(roh, beginn, math.inf, grenze):
        return None
    return beginn


def _erholt(roh: list[dict], von: int, bis: float, grenze: int) -> bool:
    """Sind zwischen `von` und `bis` einmal weniger als `grenze` Spieler zugleich ausgefallen?"""
    enden = sorted(
        {e["ende_ms"] for e in roh if e["ende_ms"] is not None and von < e["ende_ms"] <= bis}
    )
    for t in enden:
        draussen = {
            x["nr"] for x in roh if x["zeit_ms"] <= t and (x["ende_ms"] is None or x["ende_ms"] > t)
        }
        if len(draussen) < grenze:
            return True
    return False


def _verlauf(nr: int, namen: dict[str, list[int]]) -> list[dict]:
    """Downs und Tode eines Spielers aus seinen Status-Ereignissen (ohne Ursache)."""
    status = sorted((zeit, STATUS[name], name) for name in STATUS for zeit in namen.get(name, []))
    liste: list[dict] = []
    down = tod = None
    for zeit, _, name in status:
        if name == "Downed" and down is None:
            if tod is not None:  # wiederbelebt, ohne dass EI es meldet
                tod["ende_ms"], tod = zeit, None
            down = _episode(nr, DOWN, zeit, "offen")
            liste.append(down)
        elif name == "Dead" and tod is None:
            if down is not None:
                down["ende_ms"], down["ausgang"], down = zeit, "tot", None
            tod = _episode(nr, TOD, zeit, None)
            liste.append(tod)
        elif name in ("Got up", "Resp"):
            if down is not None:
                down["ende_ms"], down["ausgang"], down = zeit, "aufgestanden", None
            if tod is not None:
                tod["ende_ms"], tod = zeit, None
        elif name == "DC" and down is not None:
            down = None  # bleibt offen: wie es ausging, weiss das Log nicht
    return liste


def _episode(nr: int, art: str, zeit: int, ausgang: str | None) -> dict:
    return {"nr": nr, "art": art, "zeit_ms": zeit, "ende_ms": None, "ausgang": ausgang}


def _mechanik(
    namen: dict[str, list[int]], katalog_boss: dict | None, cm: bool, e: dict, fenster: int
) -> dict | None:
    """Vermutete Mechanik-Ursache im Fenster um die Episode (davor vor danach), sonst None."""
    kandidaten = []
    for name, zeiten in namen.items():
        eintrag = katalog.in_boss(katalog_boss, name, cm)
        if not eintrag or eintrag["folge"] != "down" or eintrag["betrifft"] != "spieler":
            continue
        kandidaten += [(z - e["zeit_ms"], name) for z in zeiten if abs(z - e["zeit_ms"]) <= fenster]
    if not kandidaten:
        return None
    abstand, name = min(kandidaten, key=lambda k: (k[0] > 0, abs(k[0]), k[1]))
    return {"art": "mechanik", "ei_name": name, "skill": None, "abstand_ms": abstand}


def _treffer(p: dict, skills: dict, tod_zeit: int, fenster: int) -> dict | None:
    """Neuester Treffer mit Schaden vor dem Down, aus dem Todesrueckblick dieses Todes."""
    rueckblicke = [
        r
        for r in p.get("deathRecap") or []
        if r.get("deathTime") is not None and abs(r["deathTime"] - tod_zeit) <= fenster
    ]
    if not rueckblicke:
        return None
    rueckblick = min(rueckblicke, key=lambda r: abs(r["deathTime"] - tod_zeit))
    mit_schaden = [t for t in rueckblick.get("toDown") or [] if (t.get("damage") or 0) > 0]
    if not mit_schaden:
        return None
    letzter = max(mit_schaden, key=lambda t: t.get("time") or 0)
    name = (skills.get(f"s{letzter.get('id')}") or {}).get("name")
    zeit = letzter.get("time")
    abstand = int(zeit) - tod_zeit if isinstance(zeit, (int, float)) else None
    return (
        {"art": "treffer", "ei_name": None, "skill": name, "abstand_ms": abstand} if name else None
    )


def main(argv: list[str] | None = None) -> int:
    """Kommandozeile: druckt die Episoden des Kampfes als JSON."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print("Aufruf: python -m raidkompass.tode <json>")
        return 2
    d = json_lesen(Path(argv[0]))
    cfg = konfig_datei("bewertung.json")
    boss_id = int(d.get("triggerID") or 0)
    erkannt = aufgaben.erkennen(d, boss_id, cfg)
    print(
        json.dumps(episoden(d, katalog.boss(boss_id), erkannt, cfg), ensure_ascii=False, indent=1)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Rotation eines Spielers als Zeitleiste.

Aufruf von Hand: `python -m raidkompass.rotation <json oder json.gz> <Konto>` druckt die
Zeitleiste.

Eine Funktion fuer eigenes und Top-Log (`wingman.top_log_auszug` bringt das EI-HTML in die Form
des EI-JSON). Zeiten zaehlen ab Beginn von Phase 1. Procs fehlen; Luecken ab `luecke_ms` heissen
"keine Aktion erfasst", nie Leerlauf, weil Sofort-Skills in Logs teils fehlen.
"""

from __future__ import annotations

import json
import sys

from raidkompass import symbole
from raidkompass.konfig import konfig_datei

PHASE_1 = "Phase 1"
PROC = ("isTraitProc", "isGearProc", "isUnconditionalProc")
UNBEKANNT = ("Unknown", "2Hand", "")


def start_ms(d: dict) -> int:
    """Beginn von Phase 1 in ms ab Logbeginn; 0 ohne diese Phase."""
    for phase in d.get("phases") or []:
        if phase.get("name") == PHASE_1 and isinstance(phase.get("start"), (int, float)):
            return max(int(phase["start"]), 0)
    return 0


def _ende_ms(d: dict) -> int | None:
    """Ende des ganzen Kampfes (Phase 0) in ms ab Logbeginn."""
    phasen = d.get("phases") or []
    ende = phasen[0].get("end") if phasen else None
    return int(ende) if isinstance(ende, (int, float)) else None


def zeitleiste(d: dict, spieler: dict, luecke_ms: int | None = None) -> dict:
    """Rotation nach Schema `rotation.schema.json` fuer einen Spieler des Logs `d`."""
    luecke_ms = konfig_datei("rotation.json")["luecke_ms"] if luecke_ms is None else luecke_ms
    beginn = start_ms(d)
    karte = d.get("skillMap") or {}
    casts, skills = [], {}
    for eintrag in spieler.get("rotation") or []:
        skill = eintrag.get("id")
        if not isinstance(skill, int) or isinstance(skill, bool):
            continue
        info = karte.get(f"s{skill}") or {}
        if any(info.get(k) for k in PROC):
            continue
        vorher = len(casts)
        for cast in eintrag.get("skills") or []:
            zeit = cast.get("castTime")
            if not isinstance(zeit, (int, float)):
                continue
            casts.append(
                {
                    "id": skill,
                    "t_ms": int(zeit) - beginn,
                    "dauer_ms": max(int(cast.get("duration") or 0), 0),
                    "abgebrochen": (cast.get("timeGained") or 0) < 0,
                    "auto": info.get("autoAttack") is True,
                }
            )
        if len(casts) == vorher:
            continue
        name = info.get("name")
        skills[str(skill)] = {
            "name": name if isinstance(name, str) and name else str(skill),
            "symbol": symbole.schluessel(info.get("icon")),
        }
    casts.sort(key=lambda c: (c["t_ms"], c["id"]))
    ende = _ende_ms(d)
    return {
        "start_ms": beginn,
        "casts": casts,
        "skills": skills,
        "luecken": luecken(casts, luecke_ms, None if ende is None else ende - beginn),
        "phasen": phasen(d, beginn),
    }


def phasen(d: dict, beginn: int) -> list[dict]:
    """Phasen des Logs relativ zu `beginn`, ohne den ganzen Kampf.

    Die Rotation des Besten zeigt so ihre eigenen Phasengrenzen; sie liegen anders als deine.
    """
    ergebnis = []
    for p in (d.get("phases") or [])[1:]:
        start, ende, name = p.get("start"), p.get("end"), p.get("name")
        if (
            not isinstance(name, str)
            or not name
            or not all(isinstance(z, (int, float)) for z in (start, ende))
        ):
            continue
        ergebnis.append(
            {
                "name": name[:80],
                "t_ms": int(start) - beginn,
                "ende_ms": int(ende) - beginn,
                "breakbar": p.get("breakbarPhase") is True,
            }
        )
    return ergebnis


def symbole_ergaenzen(rot: dict, skill_karte: dict) -> dict:
    """Fehlende Symbole einer Zeitleiste ueber dieselbe Skill-ID aus einer anderen `skillMap`: das
    Top-Log nennt Symbole teils als Wiki-Pfade ohne Schluessel, das eigene Log derselben Spec
    meist mit render.guildwars2.com.
    """
    skills = {}
    for skill, info in rot["skills"].items():
        ersatz = symbole.schluessel((skill_karte.get(f"s{skill}") or {}).get("icon"))
        skills[skill] = {**info, "symbol": info["symbol"] or ersatz}
    return {**rot, "skills": skills}


def luecken(casts: list[dict], luecke_ms: int, ende_ms: int | None) -> list[dict]:
    """Zeitraeume ab `luecke_ms` ohne erfassten Cast, von 0 bis `ende_ms` (relativ)."""
    ergebnis = []
    belegt_bis = 0
    for cast in casts:
        if cast["t_ms"] - belegt_bis >= luecke_ms:
            ergebnis.append({"t_ms": belegt_bis, "dauer_ms": cast["t_ms"] - belegt_bis})
        belegt_bis = max(belegt_bis, cast["t_ms"] + cast["dauer_ms"])
    if ende_ms is not None and ende_ms - belegt_bis >= luecke_ms:
        ergebnis.append({"t_ms": belegt_bis, "dauer_ms": ende_ms - belegt_bis})
    return ergebnis


def anfang(rotation: dict, bis_ms: int) -> dict:
    """Rotation bis `bis_ms` ab Beginn der ersten Phase (Eroeffnung), gleiche Form wie das Ganze.

    Casts vor der ersten Phase (Vorziehen) gehoeren dazu; Luecken enden spaetestens bei `bis_ms`.
    """
    casts = [c for c in rotation["casts"] if c["t_ms"] < bis_ms]
    ids = {str(c["id"]) for c in casts}
    return {
        "start_ms": rotation["start_ms"],
        "casts": casts,
        "skills": {k: v for k, v in rotation["skills"].items() if k in ids},
        "luecken": [
            {"t_ms": lu["t_ms"], "dauer_ms": min(lu["dauer_ms"], bis_ms - lu["t_ms"])}
            for lu in rotation["luecken"]
            if lu["t_ms"] < bis_ms
        ],
        "phasen": [p for p in rotation.get("phasen") or [] if p["t_ms"] < bis_ms],
    }


def abbrueche(rotation: dict) -> int:
    """Zahl der abgebrochenen Casts einer Zeitleiste."""
    return sum(1 for c in rotation["casts"] if c["abgebrochen"])


def waffen(spieler: dict) -> list[list[str]]:
    """Waffensaetze an Land, je Satz die Waffen, ohne Doppel (EI: `weaponSets` oder `weapons`).

    EI-JSON-Reihenfolge: Platz 0-1 erster Landsatz, 2-3 zweiter Landsatz, 4-7 unter Wasser.
    """
    listen = [s.get("weapons") for s in spieler.get("weaponSets") or [] if isinstance(s, dict)]
    if not listen:
        listen = [spieler.get("weapons")]
    saetze: list[list[str]] = []
    for liste in listen:
        if not isinstance(liste, list):
            continue
        for teil in (liste[0:2], liste[2:4]):
            satz = [w for w in teil if isinstance(w, str) and w not in UNBEKANNT]
            if satz and satz not in saetze:
                saetze.append(satz)
    return saetze


def main(argv: list[str] | None = None) -> int:
    """Kommandozeile: Zeitleiste eines Kontos aus einem EI-JSON drucken."""
    from raidkompass.ei import json_lesen  # noqa: PLC0415

    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2:
        print("Aufruf: python -m raidkompass.rotation <json> <Konto>", file=sys.stderr)
        return 2
    d = json_lesen(argv[0])
    spieler = next((p for p in d.get("players") or [] if p.get("account") == argv[1]), None)
    if spieler is None:
        print("Konto nicht im Log", file=sys.stderr)
        return 1
    sys.stdout.reconfigure(encoding="utf8")
    print(json.dumps(zeitleiste(d, spieler), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

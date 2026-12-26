"""Wingman-Antworten vor dem Speichern kuerzen: nur die Felder, die die App liest (Allowlist, was
Wingman neu dazuschreibt, faellt weg). Account- und Charakternamen bleiben nicht liegen, nur
Kuerzel.
"""

from __future__ import annotations

import math
import re

from raidkompass.wingman_kuerzel import kuerzel

TEXT_MAX = 200
# Ein Log-Link, der unveraendert in eine Adresse und einen Dateinamen darf (Regel wie in der App).
LINK = re.compile(r"[0-9A-Za-z][0-9A-Za-z_-]*")
# Felder je Eintrag, die die App liest (Namen wie bei Wingman).
PATCH_FELDER = ("id", "from", "until", "minGameBuild")
BOSS_FELDER = ("hasCM", "hasLCM", "onlyCM")
SKILL_FELDER = ("name", "icon", "aa", "traitProc", "gearProc", "unconditionalProc")
# Ein Cast im EI-HTML-Format: [Start in s, Skill-ID, Dauer ms, Status, ...]; die App liest vier.
CAST_FELDER = 4


def _ist_zahl(wert: object) -> bool:
    if isinstance(wert, float):
        return math.isfinite(wert)
    return isinstance(wert, int) and not isinstance(wert, bool)


def _ist_text(wert: object) -> bool:
    return isinstance(wert, str) and len(wert) <= TEXT_MAX


def _dict(wert: object) -> dict:
    return wert if isinstance(wert, dict) else {}


def _liste(wert: object) -> list:
    return wert if isinstance(wert, list) else []


def _auswahl(quelle: dict, felder: tuple[str, ...]) -> dict:
    """Nur die genannten Felder, und nur mit Zahl, Text, Ja/Nein oder null als Wert."""
    return {
        f: quelle[f]
        for f in felder
        if f in quelle
        and (
            quelle[f] is None
            or isinstance(quelle[f], bool)
            or _ist_zahl(quelle[f])
            or _ist_text(quelle[f])
        )
    }


def _zahlen(wert: object) -> dict[str, float]:
    """Spec -> Zahl; alles andere faellt weg."""
    return {k: v for k, v in _dict(wert).items() if _ist_text(k) and _ist_zahl(v)}


def patches(daten: object) -> dict:
    """`/api/patches`: je Era nur ID, Zeitraum und Spielstand."""
    liste = _liste(_dict(daten).get("patches"))
    return {"patches": [_auswahl(p, PATCH_FELDER) for p in liste if isinstance(p, dict)]}


def bosse(daten: object) -> dict:
    """`/api/bosses`: je bossID nur, welche Modi Wingman fuehrt."""
    return {
        k: _auswahl(b, BOSS_FELDER)
        for k, b in _dict(daten).items()
        if _ist_text(k) and isinstance(b, dict)
    }


def boss(daten: object) -> dict:
    """`/api/boss`: Mitte und Bestwert je Block, Bestwert gesamt, Top-Link und -Kuerzel je Spec."""
    d = _dict(daten)
    links = {
        k: v
        for k, v in _dict(d.get("professions_top_Links")).items()
        if _ist_text(k) and _ist_text(v) and LINK.fullmatch(v)
    }
    namen = _dict(d.get("professions_top_Names"))
    ergebnis = {
        k: d[k]
        for k in ("bossID", "era", "lastUpdated")
        if _ist_text(d.get(k)) or _ist_zahl(d.get(k))
    }
    for block in ("powerDPS", "conditionDPS"):
        if isinstance(d.get(block), dict):
            ergebnis[block] = {
                f: _zahlen(d[block].get(f)) for f in ("professions_med", "professions_top")
            }
    ergebnis["professions_top"] = _zahlen(d.get("professions_top"))
    ergebnis["professions_top_Links"] = links
    ergebnis["professions_top_Names"] = {
        k: kuerzel(link, namen[k])
        for k, link in links.items()
        if isinstance(namen.get(k), str) and 0 < len(namen[k]) <= TEXT_MAX
    }
    return ergebnis


def top_kuerzel(stat: object) -> dict[str, set[str]]:
    """Link -> Kuerzel der Rekordspieler, die eine gekuerzte Statistik fuer diesen Link nennt."""
    d = _dict(stat)
    links, namen = _dict(d.get("professions_top_Links")), _dict(d.get("professions_top_Names"))
    ergebnis: dict[str, set[str]] = {}
    for spez, link in links.items():
        if isinstance(link, str) and LINK.fullmatch(link):
            ergebnis.setdefault(link, set())
            if isinstance(namen.get(spez), str):
                ergebnis[link].add(namen[spez])
    return ergebnis


def _casts(rotation: object) -> list[list]:
    """Casts des ganzen Kampfes (Rotation[0]), je Cast nur die vier Zahlen, die die App liest."""
    erste = _liste(rotation)[:1]
    return [
        c[:CAST_FELDER]
        for c in _liste(erste[0] if erste else None)
        if isinstance(c, list) and len(c) >= CAST_FELDER and all(map(_ist_zahl, c[:CAST_FELDER]))
    ]


def _waffen(teil: object) -> list[str]:
    return [w for w in _liste(teil) if _ist_text(w)]


def _spieler(p: dict, kurz: str) -> dict:
    """Ein Rekordspieler: Kuerzel statt Konto, kein Charaktername, nur Spec, Waffen, Rotation."""
    return {
        "acc": kurz,
        "profession": p.get("profession") if _ist_text(p.get("profession")) else None,
        "isFake": p.get("isFake") is True,
        "notInSquad": p.get("notInSquad") is True,
        "weaponSets": [
            {"l1Set": _waffen(s.get("l1Set")), "l2Set": _waffen(s.get("l2Set"))}
            for s in _liste(p.get("weaponSets"))
            if isinstance(s, dict)
        ],
        "details": {"rotation": [_casts(_dict(p.get("details")).get("rotation"))]},
    }


def _ziele(zeile: object) -> list[list] | None:
    """Schaden eines Spielers je Phasenziel ([Schaden, Power, Condi, Breakbar]), nur Zahlen."""
    if not isinstance(zeile, list):
        return None
    return [[z for z in ziel if _ist_zahl(z)] if isinstance(ziel, list) else [] for ziel in zeile]


def _phase(p: dict, behalten: list[int]) -> dict:
    """Eine Phase mit Name, Zeiten und dem Schaden nur der behaltenen Spieler (in Reihenfolge)."""
    werte = _liste(p.get("dpsStatsTargets"))
    phase = {f: p[f] for f in ("start", "end", "duration") if _ist_zahl(p.get(f))}
    if _ist_text(p.get("name")):
        phase["name"] = p["name"]
    phase["breakbarPhase"] = p.get("breakbarPhase") is True
    phase["dpsStatsTargets"] = [_ziele(werte[i]) if i < len(werte) else None for i in behalten]
    return phase


def top_log(daten: object, link: str, gesucht: set[str]) -> dict:
    """Ein Top-Log (EI-HTML-Format): nur die gesuchten Rekordspieler, Phasen und ihre Skills."""
    d = _dict(daten)
    behalten, spieler = [], []
    for i, p in enumerate(_liste(d.get("players"))):
        acc = p.get("acc") if isinstance(p, dict) else None
        if isinstance(acc, str) and 0 < len(acc) <= TEXT_MAX and kuerzel(link, acc) in gesucht:
            behalten.append(i)
            spieler.append(_spieler(p, kuerzel(link, acc)))
    skills = {f"s{int(c[1])}" for s in spieler for c in s["details"]["rotation"][0]}
    karte = _dict(d.get("skillMap"))
    return {
        "players": spieler,
        "phases": [_phase(p, behalten) for p in _liste(d.get("phases")) if isinstance(p, dict)],
        "skillMap": {
            k: _auswahl(karte[k], SKILL_FELDER)
            for k in sorted(skills)
            if isinstance(karte.get(k), dict)
        },
    }

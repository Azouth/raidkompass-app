"""Rueckblick eines Raid-Abends aus den Logs des Leads, rein rechnend. Die App rechnet hier, was der
Server als Entwurf (`RueckblickEntwurf`) bekommt: nur Boss-Slugs aus `konfig/guide_liste.json`,
Modus, Zahlen und Ja/Nein, nie Spielernamen.

Je Boss und Modus eine Kachel; Gegner ausserhalb der Guide-Liste zaehlen als `weitere`. Bestzeit
nur gegen fruehere Kills in diesen Logs.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import UTC, datetime

from raidkompass.konfig import konfig_datei

BOSSE_MAX = 40  # wie das Schema des Servers
BERICHTE_MAX = 60
ZEIT_MAX_S = 6 * 3600


def slugs() -> dict[int, str]:
    """triggerID -> Slug aus der Guide-Liste (jede triggerID eines Bosses)."""
    liste = konfig_datei("guide_liste.json")["bosse"]
    return {int(t): slug for slug, eintrag in liste.items() for t in eintrag["trigger_ids"]}


def _zahl(wert: object) -> bool:
    return isinstance(wert, int | float) and not isinstance(wert, bool) and math.isfinite(wert)


def _sekunden(ms: float) -> int:
    return min(ZEIT_MAX_S, max(1, round(ms / 1000)))


def _zeit(text: str) -> datetime | None:
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except (TypeError, ValueError):
        return None


def _kill_ms(aufzeichnungen: Iterable[Mapping]) -> float | None:
    """Kuerzeste Dauer einer gelungenen Aufzeichnung; None ohne Kill."""
    zeiten = [
        k["dauer_ms"]
        for k in aufzeichnungen
        if k.get("erfolg") and _zahl(k.get("dauer_ms")) and k["dauer_ms"] > 0
    ]
    return min(zeiten) if zeiten else None


def _weitester(versuche: Sequence[Sequence[Mapping]], bericht_von: Callable, rest: list) -> dict:
    """Phase und Rest-Leben des weitesten Versuchs ohne Kill (leer ohne Bericht). `rest`: wie viele
    Berichte noch gefragt werden duerfen (eine Zahl in einer Liste, wird heruntergezaehlt)."""
    bester: tuple | None = None
    for versuch in versuche:
        for k in versuch:
            if rest[0] <= 0:
                break
            rest[0] -= 1
            bericht = bericht_von(k.get("id"))
            if not isinstance(bericht, Mapping):
                continue
            erreicht = bericht.get("erreichte_phase")
            phase = erreicht.get("nr") if isinstance(erreicht, Mapping) else None
            phase = int(phase) if _zahl(phase) and 1 <= phase <= 20 else None
            leben = bericht.get("boss_rest")
            leben = round(leben) if _zahl(leben) and 0 <= leben <= 100 else None
            if phase is None and leben is None:
                continue
            schluessel = (phase or 0, -(leben if leben is not None else 101))
            if bester is None or schluessel > bester[0]:
                bester = (schluessel, phase, leben)
    if bester is None:
        return {}
    return {"phase": bester[1], "rest_prozent": bester[2]}


def zusammenfassung(
    versuche: Sequence[Sequence[Mapping]],
    bericht_von: Callable[[int], Mapping | None],
    frueher: Iterable[Mapping],
    slug_von: Mapping[int, str] | None = None,
) -> dict | None:
    """Der Entwurf fuer den Server (`RueckblickEntwurf`); None ohne einen Versuch an einem Boss
    der Guide-Liste."""
    slug_von = slugs() if slug_von is None else slug_von
    je_boss: dict[tuple[str, str], list[Sequence[Mapping]]] = {}
    weitere: set[tuple] = set()
    anfang, ende, spieler = None, None, 0
    for versuch in versuche:
        if not versuch:
            continue
        erster = versuch[0]
        for k in versuch:
            start = _zeit(k.get("start_utc") or "")
            if start is not None:
                schluss = start.timestamp() + (k.get("dauer_ms") or 0) / 1000
                anfang = start.timestamp() if anfang is None else min(anfang, start.timestamp())
                ende = schluss if ende is None else max(ende, schluss)
            if _zahl(k.get("spieler_anzahl")):
                spieler = max(spieler, int(k["spieler_anzahl"]))
        slug = slug_von.get(erster.get("boss_id"))
        modus = erster.get("modus") if erster.get("modus") in ("normal", "cm", "lcm") else "normal"
        if slug is None:
            weitere.add((erster.get("boss_id"), modus))
            continue
        je_boss.setdefault((slug, modus), []).append(versuch)
    if not je_boss:
        return None
    bestzeit: dict[tuple[str, str], float] = {}
    for k in frueher:
        slug = slug_von.get(k.get("boss_id"))
        ms = _kill_ms([k])
        if slug is not None and ms is not None:
            schluessel = (slug, k.get("modus") or "normal")
            bestzeit[schluessel] = min(ms, bestzeit.get(schluessel, ms))
    bosse, berichte_rest = [], [BERICHTE_MAX]
    for (slug, modus), liste in list(je_boss.items())[:BOSSE_MAX]:
        boss = {"slug": slug, "modus": modus, "versuche": min(99, len(liste))}
        kill = _kill_ms([k for v in liste for k in v])
        if kill is not None:
            boss.update(kill=True, zeit_s=_sekunden(kill))
            alt = bestzeit.get((slug, modus))
            if alt is not None and boss["zeit_s"] < _sekunden(alt):
                boss["vorher_s"] = _sekunden(alt)
        else:
            boss.update(kill=False, **_weitester(liste, bericht_von, berichte_rest))
        bosse.append(boss)
    minuten = math.ceil((ende - anfang) / 60) if anfang is not None and ende is not None else 1
    return {
        "dauer_min": min(24 * 60, max(1, minuten)),
        "spieler": min(50, max(1, spieler)),
        "bosse": bosse,
        "weitere": min(99, len(weitere)),
    }

"""Lage je Boss am Raid-Abend: hoechstens drei belegte Aussagen fuer den Lead, rein rechnend.
Falsche Aussagen schaden mehr als keine, darum braucht jede den neuesten und einen weiteren
Versuch und traegt `belege`. Namen stehen nie in der Ansage, die der Lead vorliest.

Aufruf von Hand: `python -m raidkompass.abend_lage`.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Callable, Mapping, Sequence

from raidkompass import katalog
from raidkompass.konfig import konfig_datei

ARTEN = ("mechanik_wiederholt", "erster_tod", "breakbar_dauer", "downs_tode", "fortschritt")
ANSAGE_WERTE = frozenset({"mechanik", "tipp", "x", "y", "zahl", "phase"})
MS_JE_S = 1000


def einstellungen() -> dict:
    """Der Abschnitt `abend.lage` aus `konfig/bewertung.json`."""
    return konfig_datei("bewertung.json")["abend"]["lage"]


def _zeit(ms: float) -> str:
    """Kampfzeit als "1:05" (Minuten:Sekunden), wie die Seite sie zeigt."""
    sekunden = int(ms // MS_JE_S)
    return f"{sekunden // 60}:{sekunden % 60:02d}"


def _erster_satz(text: str) -> str:
    """Erster Satz eines Katalogtexts (bis ". ", "; ", "! " oder "? "), mit Punkt am Ende."""
    satz = re.split(r"(?<=[.;!?])\s+", text.strip())[0].rstrip(";,:")
    return satz if not satz or satz[-1] in ".!?" else f"{satz}."


def _aussage(
    art: str,
    schluessel: str,
    cfg: Mapping,
    werte: dict,
    belege: dict,
    namen: list[dict] | None = None,
    ansage: dict | None = None,
    guide: dict | None = None,
    vorlaeufig: bool = False,
    gewicht: str | None = None,
) -> dict:
    """Eine Aussage nach Vertrag 4.5; `gewicht` nennt den Eintrag in `gewichte`, sonst die Art."""
    return {
        "art": art,
        "schluessel": f"abend_lage.{schluessel}",
        "gewicht": cfg["gewichte"][gewicht or art],
        "werte": werte,
        "namen": (namen or [])[: cfg["namen_max"]],
        "ansage": ansage,
        "belege": belege,
        "guide": guide,
        "vorlaeufig": vorlaeufig,
    }


def _ansage(schluessel: str, **werte: object) -> dict:
    """Satz fuer die Ansage; nur Werte ohne Namen (ANSAGE_WERTE)."""
    if not set(werte) <= ANSAGE_WERTE:
        raise ValueError(f"Ansage mit unerlaubten Werten: {sorted(set(werte) - ANSAGE_WERTE)}")
    return {"schluessel": f"abend_lage.ansage.{schluessel}", "werte": werte}


def _texte(boss: Mapping, katalog_boss: Callable[[int], dict | None]) -> Callable[[str], dict]:
    """Kurzname und Tipp je Mechanik aus dem Katalog; ohne Eintrag der Name aus dem Abend."""
    ohne = boss.get("katalog") == katalog.KEIN_KATALOG or boss.get("boss_id") is None
    eintraege = None if ohne else katalog_boss(boss["boss_id"])
    cm = boss.get("modus") in ("cm", "lcm")

    def texte(ei_name: str) -> dict:
        eintrag = katalog.in_boss(eintraege, ei_name, cm=cm)
        if eintrag is None:
            return {"kurz": None, "tipp": ""}
        tipp = katalog.text(eintrag, "ausweichen") or katalog.text(eintrag, "fuer_lead")
        return {"kurz": katalog.kurzname(eintrag), "tipp": _erster_satz(tipp)}

    return texte


def _mechaniken(boss: Mapping, cfg: Mapping, texte: Callable[[str], dict]) -> list[dict]:
    """Fehler-Mechaniken, die im neuesten und in genug weiteren Versuchen jemanden trafen, gezaehlt
    je Versuch. Gruppenthemen treffen fast alle: ohne Namen und mit kleinerem Gewicht, sonst
    verdraengten sie die Hinweise auf Einzelne.
    """
    n = len(boss["versuche"])
    liste = []
    for m in boss.get("mechaniken") or []:
        reihe = m.get("je_versuch") or []
        if m.get("betrifft") != "spieler" or len(reihe) != n or not reihe[-1]:
            continue
        mit = sum(1 for x in reihe if x)
        if mit < cfg["min_versuche"]:
            continue
        text = texte(m["ei_name"])
        name = text["kurz"] or m.get("name") or m["ei_name"]
        namen = (
            []
            if m.get("gruppenthema")
            else [
                {"name": s["name"], "x": s["versuche_getroffen"]}
                for s in sorted(
                    m.get("je_spieler") or [],
                    key=lambda s: (-s["versuche_getroffen"], -s["anzahl"], s["name"]),
                )
                if (s.get("je_versuch") or [0])[-1]
            ]
        )
        ansage = (
            _ansage("mechanik", mechanik=name, tipp=text["tipp"])
            if text["tipp"]
            else _ansage("mechanik_ohne_tipp", mechanik=name, x=mit, y=n)
        )
        liste.append(
            _aussage(
                "mechanik_wiederholt",
                "mechanik",
                cfg,
                {"mechanik": name, "x": mit, "y": n, "zuletzt": reihe[-1]},
                {"je_versuch": list(reihe)},
                namen,
                ansage,
                m.get("guide"),
                bool(m.get("vorlaeufig")),
                "gruppenthema" if m.get("gruppenthema") else None,
            )
        )
    return liste


def _gezaehlt(versuch: Mapping) -> list[dict]:
    """Downs und Tode eines Versuchs, die zaehlen (vor dem Wipe, keine Folgetode, keine Aufgabe)."""
    wipe_ab = versuch.get("wipe_ab_ms")
    return [
        e
        for e in versuch.get("episoden") or []
        if e.get("art") in ("down", "tod")
        and e.get("zaehlt")
        and (wipe_ab is None or (e.get("zeit_ms") or 0) < wipe_ab)
    ]


def _erster_tod(boss: Mapping, cfg: Mapping) -> list[dict]:
    """Derselbe Spieler starb im neuesten und in weiteren Versuchen zuerst. Die Aussage nennt nur
    die Reihenfolge der Folgen (`folge_s` Sekunden), keine Ursache.
    """
    versuche = boss["versuche"]
    neu = versuche[-1].get("erster_tod")
    if not neu or neu.get("wertung") != "zaehlt" or not neu.get("name"):
        return []
    zeiten = [
        v["erster_tod"]["zeit_ms"]
        if v.get("erster_tod")
        and v["erster_tod"].get("wertung") == "zaehlt"
        and v["erster_tod"].get("name") == neu["name"]
        else None
        for v in versuche
    ]
    x = sum(1 for z in zeiten if z is not None)
    if x < cfg["min_versuche"]:
        return []
    bis = neu["zeit_ms"] + cfg["folge_s"] * MS_JE_S
    folgen = sum(
        1
        for e in _gezaehlt(versuche[-1])
        if e.get("name") != neu["name"] and neu["zeit_ms"] < (e.get("zeit_ms") or 0) <= bis
    )
    werte = {"x": x, "y": len(versuche), "zeit": _zeit(neu["zeit_ms"])}
    if folgen:
        werte |= {"folgen": folgen, "s": cfg["folge_s"]}
    return [
        _aussage(
            "erster_tod",
            "erster_tod_folgen" if folgen else "erster_tod",
            cfg,
            werte,
            {"zeit_ms": zeiten},
            [{"name": neu["name"], "x": x}],
        )
    ]


def _breakbar(boss: Mapping, cfg: Mapping) -> list[dict]:
    """Eine Breakbar dauerte im neuesten Versuch deutlich laenger als davor oder blieb stehen,
    obwohl sie davor fiel; bei mehreren zaehlt der groesste Unterschied.
    """
    versuche = boss["versuche"]
    if len(versuche) < 2:
        return []
    neu, vor = versuche[-1].get("breakbar") or [], versuche[-2].get("breakbar") or []
    bester = None
    for i, (a, b) in enumerate(zip(neu, vor, strict=False)):
        if b["ergebnis"] != "gebrochen" or a["ergebnis"] not in ("gebrochen", "verpasst"):
            continue
        mehr = float("inf") if a["ergebnis"] == "verpasst" else a["dauer_ms"] - b["dauer_ms"]
        if mehr >= cfg["breakbar_laenger_s"] * MS_JE_S and (bester is None or mehr > bester[0]):
            bester = (mehr, i, a, b)
    if bester is None:
        return []
    _, i, a, b = bester
    reihe = []
    for v in versuche:
        fenster = (v.get("breakbar") or [])[i : i + 1]
        gebrochen = fenster and fenster[0]["ergebnis"] == "gebrochen"
        reihe.append(round(fenster[0]["dauer_ms"] / MS_JE_S) if gebrochen else None)
    werte = {"nr": i + 1, "vor": round(b["dauer_ms"] / MS_JE_S)}
    if a["ergebnis"] == "verpasst":
        schluessel = "breakbar_stehen"
    else:
        schluessel, werte["neu"] = "breakbar", round(a["dauer_ms"] / MS_JE_S)
    return [
        _aussage(
            "breakbar_dauer",
            schluessel,
            cfg,
            werte,
            {"dauer_s": reihe},
            ansage=_ansage("breakbar", zahl=i + 1),
        )
    ]


def _downs_tode(boss: Mapping, cfg: Mapping) -> list[dict]:
    """Viele Downs und Tode vor dem Wipe im neuesten und in weiteren Versuchen; nur die Zahl."""
    versuche = boss["versuche"]
    reihe = [len(_gezaehlt(v)) for v in versuche]
    viele = sum(1 for z in reihe if z >= cfg["downs_ab"])
    if reihe[-1] < cfg["downs_ab"] or viele < cfg["min_versuche"]:
        return []
    je_name: dict[str, int] = {}
    for e in _gezaehlt(versuche[-1]):
        if e.get("name"):
            je_name[e["name"]] = je_name.get(e["name"], 0) + 1
    namen = [{"name": n, "x": x} for n, x in sorted(je_name.items(), key=lambda p: (-p[1], p[0]))]
    return [
        _aussage(
            "downs_tode",
            "downs_tode",
            cfg,
            {"zahl": reihe[-1], "x": viele, "y": len(versuche)},
            {"je_versuch": reihe},
            namen,
            _ansage("downs_tode", zahl=reihe[-1]),
        )
    ]


def _rest(versuch: Mapping) -> float | None:
    """Boss-Leben am Ende eines Versuchs in Prozent; Kill 0, unbekannt None."""
    if versuch.get("erfolg"):
        return 0.0
    rest = versuch.get("boss_rest")
    return float(rest) if isinstance(rest, int | float) else None


def _fortschritt(boss: Mapping, cfg: Mapping) -> list[dict]:
    """Boss-Leben am Ende der letzten `trend_ab` Wipes: besser, schlechter oder gleich. Nur Wipes
    mit bekanntem Rest; ein Kill beantwortet die Frage "kommen wir weiter?" schon.
    """
    versuche = boss["versuche"]
    letzte = versuche[-cfg["trend_ab"] :]
    reste = [_rest(v) for v in letzte]
    if len(letzte) < cfg["trend_ab"] or any(v.get("erfolg") for v in letzte) or None in reste:
        return []
    neu, davor = reste[-1], reste[:-1]
    if neu <= min(davor) - cfg["fortschritt_punkte"]:
        richtung = "besser"
    elif neu >= max(davor) + cfg["fortschritt_punkte"]:
        richtung = "schlechter"
    else:
        richtung = "gleich"
    ansage = _ansage("fortschritt", zahl=round(neu)) if richtung == "besser" else None
    return [
        _aussage(
            "fortschritt",
            f"fortschritt.{richtung}",
            cfg,
            {"reihe": " → ".join(f"{round(r)} %" for r in reste)},
            {"rest": [_rest(v) for v in versuche]},
            ansage=ansage,
        )
    ]


def aussagen(
    boss: Mapping,
    cfg: Mapping | None = None,
    katalog_boss: Callable[[int], dict | None] = katalog.boss,
) -> list[dict]:
    """Hoechstens `max_saetze` Aussagen zum Boss, wichtigste zuerst (Gewicht, dann Art nach
    `ARTEN`); unter `min_versuche` Versuchen leer.
    """
    cfg = einstellungen() if cfg is None else cfg
    versuche: Sequence = boss.get("versuche") or []
    if len(versuche) < cfg["min_versuche"]:
        return []
    kandidaten = [
        *_mechaniken(boss, cfg, _texte(boss, katalog_boss)),
        *_erster_tod(boss, cfg),
        *_breakbar(boss, cfg),
        *_downs_tode(boss, cfg),
        *_fortschritt(boss, cfg),
    ]
    # sorted ist stabil: bei gleichem Gewicht bleibt die Reihenfolge der Arten und Mechaniken.
    return sorted(kandidaten, key=lambda a: -a["gewicht"])[: cfg["max_saetze"]]


def main(argv: list[str] | None = None) -> int:
    """Kommandozeile: Lage je Boss des Beispielabends (`abend.main`) als JSON."""
    from raidkompass import abend  # noqa: PLC0415
    from raidkompass.pfade import PAKET  # noqa: PLC0415

    del argv  # keine Argumente
    beispiele = PAKET.parent / "tests" / "daten" / "gw2" / "e3" / "beispiele"
    wipe = json.loads((beispiele / "kampfbericht_wipe_folgetode.json").read_text(encoding="utf8"))
    samarog = {"boss_id": 17188, "boss_name": "Samarog", "kategorie": "Raid", "modus": "normal"}
    beispiel = [
        {**samarog, "id": i, "erfolg": 0, "start_utc": f"2026-12-11T19:{10 * i}:00Z"}
        | {"dauer_ms": 182000}
        for i in (1, 2, 3)
    ]
    ergebnis = abend.abend(beispiel, {1: wipe, 2: wipe, 3: wipe})
    sys.stdout.reconfigure(encoding="utf8")
    for boss in ergebnis["bosse"]:
        print(json.dumps(aussagen(boss), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Squad-Tabelle eines Kampfes: alle Spieler mit Rolle, Boss-DPS und Boons, aus dem EI-JSON.

Aufruf von Hand: `python -m raidkompass.squad <json oder json.gz>` druckt die Tabelle.

Downs und Tode stehen nur im Kampfbericht, weil `defenses` unzuverlaessig zaehlt. Die Rolle ist
eine Schaetzung (Schwellen in `konfig/rollen_schwellen.json`); Heilzahlen werden nie verglichen,
weil sie nur mit Healing-Addon vollstaendig sind.
"""

from __future__ import annotations

import dataclasses
import json
import statistics
import sys
from collections.abc import Collection
from pathlib import Path

from raidkompass.ei import json_lesen
from raidkompass.kampf import (
    EigeneWerte,
    Kampf,
    boss_schaden_von,
    boss_ziele,
    eigene_werte,
    ich_finden,
    ist_spieler,
    kampf_aus_json,
)
from raidkompass.konfig import konfig_datei

MASSSTAB_DPS, MASSSTAB_SUPPORT, MASSSTAB_HEILER = "dps", "support", "heiler"
MASSSTAB_UNKLAR = "unklar"


def _abgabe(liste: list | None, buff_id: int) -> float:
    """Abgabe eines Boons in Phase 0 (Prozentpunkte Uptime); fehlt der Eintrag, ist es 0."""
    for eintrag in liste or []:
        if eintrag.get("id") == buff_id and eintrag.get("buffData"):
            return float(eintrag["buffData"][0].get("generation", 0.0))
    return 0.0


def _merkmale(p: dict, boons: dict, schwellen: dict, heil_stufe: int) -> dict:
    """Boon- und Heiler-Merkmale eines Spielers (ohne den Vergleich mit den anderen)."""
    ref = schwellen["referenz"]

    def gemessen(buff: str) -> tuple[float, str]:
        """(Abgabe, Bezug): das Hoehere aus Untergruppe und Squad und wo es gemessen wurde."""
        gruppe = _abgabe(p.get("groupBuffs"), boons[buff])
        squad = _abgabe(p.get("squadBuffs"), boons[buff])
        return (gruppe, "gruppe") if gruppe >= squad else (squad, "squad")

    def abgabe(buff: str) -> float:
        return gemessen(buff)[0]

    quick, alac = abgabe("quickness"), abgabe("alacrity")
    heil_boon = max(abgabe("regeneration"), abgabe("aegis")) >= schwellen["schwellen"]["heil_regen"]
    return {
        "bezug": {b: gemessen(b)[1] for b in ("quickness", "alacrity")},
        "quickness": quick,
        "alacrity": alac,
        "boon_quickness": quick >= ref["boon_ja"],
        "boon_alacrity": alac >= ref["boon_ja"],
        "heiler": (p.get("healing") or 0) >= heil_stufe and heil_boon,
    }


def _rolle(
    m: dict, dps: int, dps_median: float | None, schwellen: dict, unklar_ab: float
) -> tuple[str, str]:
    """(Rollenschluessel, Massstab) aus den Merkmalen; die Schluessel stehen in `de.json`."""
    boon = m["boon_quickness"] or m["boon_alacrity"]
    if m["heiler"]:
        rein = dps_median is None or dps < schwellen["schwellen"]["support_dmg_rel"] * dps_median
        return ("heiler", MASSSTAB_HEILER) if rein else ("hybrid", MASSSTAB_SUPPORT)
    if boon:
        return "boon", MASSSTAB_SUPPORT
    if max(m["quickness"], m["alacrity"]) >= unklar_ab:
        return "dps", MASSSTAB_UNKLAR
    return "dps", MASSSTAB_DPS


def _boon_name(m: dict) -> str:
    """Welche Boons ein Spieler abgibt: `quickness`, `alacrity`, `beide` oder leer."""
    if m["boon_quickness"] and m["boon_alacrity"]:
        return "beide"
    return "quickness" if m["boon_quickness"] else "alacrity" if m["boon_alacrity"] else ""


def squad_aus_json(d: dict, eigene_konten=()) -> dict:
    """Baut die Squad-Tabelle: `spieler` (ich zuerst, dann nach Boss-DPS) und `massstaebe`.
    `vergleich` ist Prozent des Besten im selben Massstab, None ohne Vergleich (reiner Heiler,
    unklare Rolle, niemand sonst).
    """
    app = konfig_datei("app.json")
    boons, heil_stufe = app["boons"], app["squad"]["heil_stufe"]
    unklar_ab = app["squad"]["boon_unklar_ab"]
    schwellen = konfig_datei("rollen_schwellen.json")
    ziele = boss_ziele(d)
    ich = ich_finden(d, eigene_konten)
    spieler = [p for p in d.get("players") or [] if ist_spieler(p)]
    daten = []
    for p in spieler:
        dps, schaden = boss_schaden_von(p, ziele)
        daten.append((p, dps, schaden, _merkmale(p, boons, schwellen, heil_stufe)))
    dps_spieler = [
        dps
        for _, dps, _, m in daten
        if not m["heiler"] and not (m["boon_quickness"] or m["boon_alacrity"])
    ]
    median = statistics.median(dps_spieler) if dps_spieler else None
    zeilen = []
    for p, dps, schaden, m in daten:
        rolle, massstab = _rolle(m, dps, median, schwellen, unklar_ab)
        zeilen.append(
            {
                "name": p.get("name") or "",
                "konto": p.get("account") or "",
                "gruppe": int(p.get("group") or 0),
                "klasse": p.get("profession") or "",
                "rolle": rolle,
                "boons": _boon_name(m),
                "massstab": massstab,
                "boss_dps": dps,
                "boss_schaden": schaden,
                "quickness_abgabe": round(m["quickness"], 1),
                "alacrity_abgabe": round(m["alacrity"], 1),
                "abgabe_bezug": m["bezug"],
                "ich": p is ich,
            }
        )
    _vergleiche(zeilen)
    zeilen.sort(key=lambda z: (not z["ich"], -z["boss_dps"]))
    return {"spieler": zeilen, "healing_addon": any(p.get("extHealingStats") for p in spieler)}


def _vergleiche(zeilen: list[dict]) -> None:
    """Setzt `vergleich` je Spieler: Prozent des Besten im selben Massstab (und Boon-Rolle)."""
    beste: dict[tuple, int] = {}
    anzahl: dict[tuple, int] = {}
    for z in zeilen:
        schluessel = (z["massstab"], z["boons"] if z["massstab"] == MASSSTAB_SUPPORT else "")
        z["_schluessel"] = schluessel
        beste[schluessel] = max(beste.get(schluessel, 0), z["boss_dps"])
        anzahl[schluessel] = anzahl.get(schluessel, 0) + 1
    for z in zeilen:
        schluessel = z.pop("_schluessel")
        if (
            z["massstab"] in (MASSSTAB_HEILER, MASSSTAB_UNKLAR)
            or anzahl[schluessel] < 2
            or not beste[schluessel]
        ):
            z["vergleich"] = None
        else:
            z["vergleich"] = round(z["boss_dps"] / beste[schluessel] * 100, 1)


def rolle_von(d: dict, konto: str) -> tuple[str | None, str]:
    """(Rolle, Massstab) des Spielers mit diesem Konto, wie die Squad-Tabelle sie schaetzt. Fehlt
    das Konto im Log, ist es `unklar`: der Kampf zaehlt im Verlauf nicht, und das Nachtragen
    versucht ihn nicht endlos wieder.
    """
    zeile = next((z for z in squad_aus_json(d)["spieler"] if z["konto"] == konto), None)
    return (zeile["rolle"], zeile["massstab"]) if zeile else (None, MASSSTAB_UNKLAR)


def kampf_und_werte(
    d: dict, eigene_konten: Collection[str] = ()
) -> tuple[Kampf, EigeneWerte | None]:
    """Kampf und meine Werte samt geschaetzter Rolle, so wie der Import sie speichert."""
    werte = eigene_werte(d, eigene_konten)
    if werte is not None:
        rolle, massstab = rolle_von(d, werte.konto)
        werte = dataclasses.replace(werte, rolle=rolle, massstab=massstab)
    return kampf_aus_json(d), werte


def squad_lesen(pfad: Path, eigene_konten=()) -> dict:
    """Liest eine EI-JSON-Datei (auch `.json.gz`) und baut die Squad-Tabelle."""
    return squad_aus_json(json_lesen(Path(pfad)), eigene_konten)


def main(argv: list[str] | None = None) -> int:
    """Kommandozeile: druckt die Squad-Tabelle als JSON."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print("Aufruf: python -m raidkompass.squad <json>")
        return 2
    print(json.dumps(squad_lesen(Path(argv[0])), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

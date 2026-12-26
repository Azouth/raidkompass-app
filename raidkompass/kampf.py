"""Einen Kampf aus dem Elite-Insights-JSON lesen: Kampfdaten und eigene Werte.

Aufruf von Hand: `python -m raidkompass.kampf <json oder json.gz> [Konto ...]`.

Optionale Felder immer mit `.get`, damit ein fehlendes nie den Import stoppt. "Ich" ist nur, wer
eindeutig ein eigenes Konto hat (`ich_und_quelle`); ein fremdes Log ohne eigenes Konto hat kein
"ich".
"""

from __future__ import annotations

import json
import re
import statistics
import sys
from collections.abc import Collection, Iterable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from raidkompass.ei import json_lesen
from raidkompass.konfig import konfig_datei

KATEGORIE_GOLEM = "Golem"
KATEGORIE_SONSTIGE = "Sonstige"
# Schwierigkeiten eines Kampfes (`modus_aus_json`); einzige Liste, Guides und Wingman nehmen sie
# von hier.
MODI = ("normal", "cm", "lcm")
# EI haengt solche Zusaetze an den Kampfnamen; die Anzeige nennt nur den Boss.
NAMENSZUSATZ = re.compile(r"(\s+\(Late Start\)|\s+CM|\s+\d+)+$")
OFFSET_MIT_LEERZEICHEN = re.compile(r"\s+([+-]\d\d:\d\d)$")


@dataclass(frozen=True)
class Kampf:
    """Was ueber den Kampf selbst bekannt ist, unabhaengig davon, wer ich bin."""

    boss_id: int
    boss_name: str
    kategorie: str
    modus: str
    erfolg: bool
    start_utc: str
    dauer_ms: int
    gw2_build: int
    arc_version: str
    spieler_anzahl: int
    aufzeichner_konto: str
    healing_daten: bool


@dataclass(frozen=True)
class EigeneWerte:
    """Grundlage der Prozentwerte fuer mich. None heisst: nicht bestimmbar."""

    konto: str
    spezialisierung: str
    gruppe: int
    boss_dps: int
    boss_schaden: int
    squad_anteil: float | None
    quickness_gruppe: float | None
    alacrity_gruppe: float | None
    # Nur gespeichert, nie gezeigt: `defenses` zaehlt Downs und Tode unzuverlaessig. Die Spalten
    # sind Pflicht im Schema, deshalb bleiben sie; Seiten nehmen Downs und Tode aus den Episoden des
    # Kampfberichts (`bericht.py`).
    downs: int
    tode: int
    # Geschaetzte Rolle aus `squad.py`, None = noch nicht ermittelt. Steht hier, damit der Verlauf
    # Heiler- und Schadenskaempfe trennt, ohne den Cache zu lesen. Eine bestaetigte Rolle gilt davor
    # (`bericht.wirksame_rolle`).
    rolle: str | None = None
    massstab: str | None = None


def ist_spieler(p: dict) -> bool:
    """Echter Mitspieler: weder NPC noch Unbeteiligter noch Platzhalter."""
    return not (p.get("friendlyNPC") or p.get("notInSquad") or p.get("isFake"))


def _start_utc(d: dict) -> str:
    """Kampfbeginn als UTC-Zeit `YYYY-MM-DDTHH:MM:SSZ`; leer, wenn EI keine Zeit liefert."""
    roh = d.get("timeStartStd") or ""
    try:
        zeit = datetime.fromisoformat(OFFSET_MIT_LEERZEICHEN.sub(r"\1", roh))
    except ValueError:
        return ""
    if zeit.tzinfo is None:
        return ""
    return zeit.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _bossname(d: dict, eintrag: dict | None) -> str:
    """Anzeigename aus `bosse.json`, sonst der bereinigte EI-Kampfname."""
    if eintrag:
        return eintrag["name_de"]
    roh = d.get("fightName") or d.get("name") or "Unbekannt"
    return NAMENSZUSATZ.sub("", roh).strip() or roh


def modus_aus_json(d: dict) -> str:
    """Schwierigkeit eines EI-JSON: `lcm`, `cm` oder `normal`."""
    if d.get("isLegendaryCM"):
        return "lcm"
    return "cm" if d.get("isCM") else "normal"


def kampf_aus_json(d: dict, bosse: dict | None = None) -> Kampf:
    """Liest die Kampfdaten. `bosse` ist die Tabelle aus `konfig/bosse.json` (Standard: laden)."""
    bosse = konfig_datei("bosse.json")["bosse"] if bosse is None else bosse
    boss_id = int(d.get("triggerID") or 0)
    eintrag = bosse.get(str(boss_id))
    spieler = [p for p in d.get("players") or [] if ist_spieler(p)]
    kategorie = eintrag["kategorie"] if eintrag else KATEGORIE_SONSTIGE
    if len(spieler) == 1:
        kategorie = KATEGORIE_GOLEM
    return Kampf(
        boss_id=boss_id,
        boss_name=_bossname(d, eintrag),
        kategorie=kategorie,
        modus=modus_aus_json(d),
        erfolg=bool(d.get("success")),
        start_utc=_start_utc(d),
        dauer_ms=int(d.get("durationMS") or 0),
        gw2_build=int(d.get("gW2Build") or 0),
        arc_version=d.get("arcVersion") or "",
        spieler_anzahl=len(spieler),
        aufzeichner_konto=d.get("recordedAccountBy") or "",
        healing_daten=any(p.get("extHealingStats") for p in spieler),
    )


def ich_und_quelle(d: dict, eigene_konten: Collection[str] = ()) -> tuple[dict | None, str | None]:
    """Mein Spieler im Log und woher die Zuordnung kommt (`aufzeichner`, `konto`, `einziger`). Nur
    eindeutige Faelle; sonst (None, None), dann waehlt der Spieler selbst.
    """
    spieler = [p for p in d.get("players") or [] if ist_spieler(p)]
    aufzeichner = d.get("recordedAccountBy")
    if aufzeichner and aufzeichner in eigene_konten:
        von_aufzeichner = next((p for p in spieler if p.get("account") == aufzeichner), None)
        if von_aufzeichner:
            return von_aufzeichner, "aufzeichner"
    eigene = [p for p in spieler if p.get("account") in eigene_konten]
    if len(eigene) == 1:
        return eigene[0], "konto"
    return (spieler[0], "einziger") if len(spieler) == 1 else (None, None)


def ich_finden(d: dict, eigene_konten: Collection[str] = ()) -> dict | None:
    """Mein Spieler im Log (siehe `ich_und_quelle`)."""
    return ich_und_quelle(d, eigene_konten)[0]


def boss_ziele(d: dict) -> list[int]:
    """Indizes der Ziele des ganzen Kampfes (Phase 0); fehlt die Angabe, alle Ziele."""
    phasen = d.get("phases") or [{}]
    ziele = phasen[0].get("targets")
    return list(ziele) if ziele else list(range(len(d.get("targets") or [])))


def boss_schaden_von(p: dict, ziele: Iterable[int]) -> tuple[int, int]:
    """(Boss-DPS, Boss-Schaden) eines Spielers: Summe ueber die Ziele, Phase 0."""
    dps = schaden = 0
    liste = p.get("dpsTargets") or []
    for t in ziele:
        if t < len(liste) and liste[t]:
            dps += liste[t][0].get("dps", 0)
            schaden += liste[t][0].get("damage", 0)
    return dps, schaden


def uptime(p: dict, buff_id: int, aktiv: bool = False) -> float | None:
    """Empfangene Uptime in Prozent, Phase 0.

    `aktiv` nimmt `buffUptimesActive` (nur die Zeit, in der der Spieler lebte und im Kampf war).
    Kein Eintrag fuer den Boon heisst 0, eine fehlende Liste heisst unbekannt.
    """
    liste = p.get("buffUptimesActive" if aktiv else "buffUptimes")
    if liste is None:
        return None
    for eintrag in liste:
        if eintrag.get("id") == buff_id:
            daten = eintrag.get("buffData") or [{}]
            return float(daten[0].get("uptime", 0))
    return 0.0


def gruppenmittel(mitglieder: list[dict], buff_id: int, aktiv: bool = False) -> float | None:
    """Mittel der Uptime ueber die Untergruppe; None ohne Daten. Mit `aktiv` wie EI "Group N" bei
    "Phase active duration", gewichtet mit der aktiven Zeit; das einfache Mittel weicht dort bis
    1,8 Punkte ab.
    """
    if not aktiv:
        werte = [w for w in (uptime(p, buff_id) for p in mitglieder) if w is not None]
        return round(statistics.fmean(werte), 3) if werte else None
    paare = [
        (wert, float((p.get("activeTimes") or [0])[0]))
        for p in mitglieder
        if (wert := uptime(p, buff_id, aktiv=True)) is not None
    ]
    gewicht = sum(zeit for _, zeit in paare)
    if gewicht <= 0:
        return None
    return round(sum(wert * zeit for wert, zeit in paare) / gewicht, 3)


def eigene_werte(d: dict, eigene_konten: Collection[str] = ()) -> EigeneWerte | None:
    """Berechnet meine Werte; None, wenn ich im Log nicht vorkomme."""
    ich = ich_finden(d, eigene_konten)
    if ich is None:
        return None
    boons = konfig_datei("app.json")["boons"]
    spieler = [p for p in d.get("players") or [] if ist_spieler(p)]
    ziele = boss_ziele(d)
    dps, schaden = boss_schaden_von(ich, ziele)
    gesamt = sum(boss_schaden_von(p, ziele)[1] for p in spieler)
    allein = len(spieler) < 2
    gruppe = ich.get("group", 0)
    mitglieder = [p for p in spieler if p.get("group") == gruppe]
    defense = (ich.get("defenses") or [{}])[0]
    return EigeneWerte(
        konto=ich.get("account") or "",
        spezialisierung=ich.get("profession") or "",
        gruppe=int(gruppe or 0),
        boss_dps=dps,
        boss_schaden=schaden,
        squad_anteil=None if allein or gesamt <= 0 else round(schaden / gesamt * 100, 3),
        quickness_gruppe=None if allein else gruppenmittel(mitglieder, boons["quickness"]),
        alacrity_gruppe=None if allein else gruppenmittel(mitglieder, boons["alacrity"]),
        downs=int(defense.get("downCount", 0)),
        tode=int(defense.get("deadCount", 0)),
    )


def kampf_lesen(
    pfad: Path, eigene_konten: Collection[str] = (), bosse: dict | None = None
) -> tuple[Kampf, EigeneWerte | None]:
    """Liest eine EI-JSON-Datei (auch `.json.gz`) und liefert Kampf und meine Werte."""
    d = json_lesen(Path(pfad))
    return kampf_aus_json(d, bosse), eigene_werte(d, eigene_konten)


def main(argv: list[str] | None = None) -> int:
    """Kommandozeile: druckt Kampf und eigene Werte als JSON."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print("Aufruf: python -m raidkompass.kampf <json> [Konto ...]")
        return 2
    kampf, werte = kampf_lesen(Path(argv[0]), argv[1:])
    print(json.dumps({"kampf": asdict(kampf), "werte": asdict(werte) if werte else None}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

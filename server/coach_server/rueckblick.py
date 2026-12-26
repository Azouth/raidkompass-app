"""Rueckblick eines Raid-Abends aus einem Termin.

Die App des Leads schickt nur strukturierte Werte (Boss-Slugs, Modus, Zahlen, Ja/Nein), keinen
Text und keine Namen; das Schema ist streng. Der Server baut Bild, Textzeile und Alt-Text selbst,
in der Sprache der Gilde.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

import raidkompass
from coach_server import sprache as sp
from coach_server.bot import entwerten
from coach_server.dienste import ApiFehler
from coach_server.termin_post import AKZENT, V2

KONFIG = Path(raidkompass.__file__).resolve().parent / "konfig"
ALT_MAX = 1024  # Discord: Beschreibung eines Bildes
BOSSE_MAX = 40
Sekunden = Annotated[int, Field(ge=1, le=6 * 3600)]


class _Streng(BaseModel):
    """Nur bekannte Felder, Typen ohne Umwandlung ("1" ist keine Zahl, 1 kein Ja)."""

    model_config = ConfigDict(extra="forbid", strict=True)


class RueckblickBoss(_Streng):
    """Ein Boss des Abends: Kill mit Kampfzeit, sonst der weiteste Versuch (Phase, Rest-Leben)."""

    slug: Annotated[str, Field(pattern=r"^[a-z0-9-]{2,40}$")]
    modus: Literal["normal", "cm", "lcm"] = "normal"
    kill: bool
    versuche: Annotated[int, Field(ge=1, le=99)]
    zeit_s: Sekunden | None = None
    vorher_s: Sekunden | None = None
    phase: Annotated[int, Field(ge=1, le=20)] | None = None
    rest_prozent: Annotated[int, Field(ge=0, le=100)] | None = None

    @model_validator(mode="after")
    def _passend(self) -> RueckblickBoss:
        """Kill: Zeit Pflicht, keine Phase; ohne Kill: keine Zeiten. Bestzeit nur schneller."""
        if self.kill:
            if self.zeit_s is None or self.phase is not None or self.rest_prozent is not None:
                raise ValueError("kill")
            if self.vorher_s is not None and self.vorher_s <= self.zeit_s:
                raise ValueError("vorher")
        elif self.zeit_s is not None or self.vorher_s is not None:
            raise ValueError("wipe")
        return self


class RueckblickEntwurf(_Streng):
    """`PUT /v1/termine/{id}/rueckblick`: die Zusammenfassung des Abends aus den Logs des Leads.
    `weitere`: Kaempfe gegen Gegner ausserhalb der Guide-Liste (gezaehlt, nicht genannt)."""

    dauer_min: Annotated[int, Field(ge=1, le=24 * 60)]
    spieler: Annotated[int, Field(ge=1, le=50)]
    bosse: Annotated[list[RueckblickBoss], Field(min_length=1, max_length=BOSSE_MAX)]
    weitere: Annotated[int, Field(ge=0, le=99)] = 0


class RueckblickAntwort(BaseModel):
    """Vorschau fuer die App: Stand, Textzeile, Alt-Text und das Bild (PNG als Base64); dazu wohin
    er geht (wie `termine_modelle.RueckblickStand`), damit die Karte es schon beim ersten Oeffnen
    nennt.
    """

    stand: Literal["entwurf", "gepostet", "verworfen"]
    text: str
    alt: str
    bild_png: str | None
    eigener_kanal: bool = False
    kanal_name: str | None = None


@cache
def boss_namen() -> dict[str, str]:
    """Slug -> Name des Bosses (wie im Spiel) in der Reihenfolge der Guide-Liste; der Name kommt
    von der ersten triggerID des Slugs, die `bosse.json` kennt (ein Test prueft alle Slugs)."""
    liste = json.loads((KONFIG / "guide_liste.json").read_text(encoding="utf-8"))["bosse"]
    bosse = json.loads((KONFIG / "bosse.json").read_text(encoding="utf-8"))["bosse"]
    namen = {}
    for slug, eintrag in liste.items():
        bekannt = [str(t) for t in eintrag["trigger_ids"] if str(t) in bosse]
        if bekannt:
            namen[slug] = bosse[bekannt[0]]["name_de"]
    return namen


def pruefen(entwurf: RueckblickEntwurf) -> dict:
    """Prueft, was das Schema nicht kann: Slug bekannt (422 `ungueltig`, `feld` slug), jeder Boss
    und Modus hoechstens einmal. Gibt die Daten zum Speichern zurueck (nur Zahlen und Slugs)."""
    namen = boss_namen()
    gesehen = set()
    for boss in entwurf.bosse:
        if boss.slug not in namen:
            raise ApiFehler(422, "ungueltig", {"feld": "slug"})
        if (boss.slug, boss.modus) in gesehen:
            raise ApiFehler(422, "ungueltig", {"feld": "bosse"})
        gesehen.add((boss.slug, boss.modus))
    return entwurf.model_dump()


def _uhr(sekunden: int) -> str:
    """Kampfzeit "4:13" (oder "1:02:05")."""
    minuten, sek = divmod(sekunden, 60)
    stunden, minuten = divmod(minuten, 60)
    return f"{stunden}:{minuten:02d}:{sek:02d}" if stunden else f"{minuten}:{sek:02d}"


def _dauer(minuten: int) -> str:
    """Dauer des Abends "2 h 41 min" oder "45 min"."""
    stunden, rest = divmod(minuten, 60)
    if not stunden:
        return f"{rest} min"
    return f"{stunden} h {rest} min" if rest else f"{stunden} h"


def _name(boss: dict) -> str:
    """Bossname, mit Modus, wenn er nicht normal ist ("Xera (CM)")."""
    name = boss_namen()[boss["slug"]]
    return name if boss["modus"] == "normal" else f"{name} ({boss['modus'].upper()})"


def _t(sprache: str, schluessel: str, **werte) -> str:
    """Text unter `discord.rueckblick.` in `sprache`."""
    return sp.t(sprache, f"discord.rueckblick.{schluessel}", **werte)


def _weit(boss: dict, sprache: str) -> str:
    """Wie weit der beste Versuch ohne Kill kam: "Phase 2 · 38 % übrig"; ohne Bericht leer."""
    teile = []
    if boss.get("phase") is not None:
        teile.append(f"Phase {boss['phase']}")
    if boss.get("rest_prozent") is not None:
        teile.append(_t(sprache, "rest", n=boss["rest_prozent"]))
    return " · ".join(teile)


def _versuche(zahl: int, sprache: str) -> str:
    """ "1 Versuch" oder "3 Versuche"."""
    return _t(sprache, "versuch") if zahl == 1 else _t(sprache, "versuche", n=zahl)


def zahlen(daten: dict) -> tuple[int, int, int]:
    """(Kills, Bosse, neue Bestzeiten)."""
    bosse = daten["bosse"]
    kills = sum(1 for b in bosse if b["kill"])
    besten = sum(1 for b in bosse if b["kill"] and b.get("vorher_s"))
    return kills, len(bosse), besten


def textzeile(daten: dict, sprache: str) -> str:
    """ "8 von 9 Bossen gelegt · 2 h 41 min · 2 neue Bestzeiten" """
    kills, alle, besten = zahlen(daten)
    teile = [
        _t(sprache, "gelegt_einer" if alle == 1 else "gelegt", kills=kills, alle=alle),
        _dauer(daten["dauer_min"]),
    ]
    if besten:
        wort = _t(sprache, "bestzeit" if besten == 1 else "bestzeiten")
        teile.append(f"{besten} {wort}")
    weitere = daten.get("weitere")
    if weitere:
        teile.append(_t(sprache, "kaempfe", n=weitere) if weitere > 1 else _t(sprache, "ein_kampf"))
    return " · ".join(teile)


def alt_text(daten: dict, titel: str, sprache: str) -> str:
    """Alt-Text des Bildes mit allen Bossen (Screenreader, Handy; hoechstens 1024 Zeichen)."""
    titel = " ".join(titel.split())
    teile = [_t(sprache, "alt", titel=titel, zeile=textzeile(daten, sprache))]
    for b in daten["bosse"]:
        versuche = _versuche(b["versuche"], sprache)
        if b["kill"]:
            satz = _t(sprache, "alt_kill", name=_name(b), zeit=_uhr(b["zeit_s"]), versuche=versuche)
            if b.get("vorher_s"):
                satz += ", " + _t(sprache, "alt_bestzeit", zeit=_uhr(b["vorher_s"]))
        else:
            weit = _weit(b, sprache)
            satz = _t(sprache, "alt_kein_kill", name=_name(b), versuche=versuche)
            satz += f", {weit}" if weit else ""
        teile.append(satz + ".")
    text = " ".join(teile)
    return text if len(text) <= ALT_MAX else text[: ALT_MAX - 1] + "…"


def bild_daten(daten: dict, gilde: str, titel: str, datum_kurz: str, sprache: str) -> dict:
    """Daten fuer `glas_bild.rueckblick` (Aufbau dort)."""
    bosse = []
    for b in daten["bosse"]:
        kachel = {"name": _name(b), "kill": b["kill"], "versuche": b["versuche"]}
        if b["kill"]:
            kachel["zeit"] = _uhr(b["zeit_s"])
            if b.get("vorher_s"):
                kachel["vorher"] = _uhr(b["vorher_s"])
        else:
            kachel["weit"] = _weit(b, sprache)
        bosse.append(kachel)
    return {
        "sprache": sprache,
        "gilde": gilde,
        "titel": titel,
        "datum_kurz": datum_kurz,
        "dauer": _dauer(daten["dauer_min"]),
        "spieler": daten["spieler"],
        "weitere": daten.get("weitere", 0),
        "bosse": bosse,
    }


def nachricht(
    text: str,
    alt: str,
    bild_name: str | None,
    antwort_auf: str | None,
    sprache: str,
    bezug: str | None = None,
) -> dict:
    """Die Discord-Nachricht (Components V2): Bild, Textzeile, Quellenhinweis. Ohne Bild steht der
    Alt-Text da. `bezug` steht vorn in der Textzeile, wenn kein Termin-Post darueber steht.
    """
    if bild_name:
        oben = {
            "type": 12,
            "items": [{"media": {"url": f"attachment://{bild_name}"}, "description": alt}],
        }
        anhaenge = [{"id": 0, "filename": bild_name, "description": alt}]
    else:
        oben, anhaenge = {"type": 10, "content": entwerten(alt)}, []
    zeile = [_t(sprache, "titel"), *([entwerten(bezug)] if bezug else []), entwerten(text)]
    inhalt = [
        oben,
        {"type": 10, "content": " · ".join(zeile)},
        {"type": 10, "content": _t(sprache, "quelle")},
    ]
    ergebnis = {
        "flags": V2,
        "components": [{"type": 17, "accent_color": AKZENT, "components": inhalt}],
        "allowed_mentions": {"parse": []},
        "attachments": anhaenge,
    }
    if antwort_auf:
        ergebnis["message_reference"] = {"message_id": antwort_auf, "fail_if_not_exists": False}
    return ergebnis

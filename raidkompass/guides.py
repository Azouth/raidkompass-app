"""Boss-Guides laden und fuer die App aufbereiten. Ein Guide ist eine JSON-Datei je Boss in
`konfig/guides/<slug>.json`; Mechanik-Texte stehen nur im Mechanik-Katalog (Verweis per
`ei_name`). In CM/LCM gilt, was in `schritte[].modi.<modus>` steht, Fehlendes nur mit `erbt`.
Geprueft wird in `werkzeuge/guide_gueltig.py`, damit `jsonschema` nicht in die Exe kommt.
"""

from __future__ import annotations

import functools
import json
import re
from pathlib import Path

from raidkompass import sprache
from raidkompass.kampf import MODI
from raidkompass.konfig import konfig_datei, konfig_pfad
from raidkompass.pfade import PAKET

ORDNER = "guides"
UEBUNGEN = "uebungen"
REGELN = "guide_regeln.json"
GUIDE_LISTE = "guide_liste.json"
SCHWIERIGKEIT = "guide_schwierigkeit.json"
SLUG_MUSTER = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
# Rollen, auf die `rolle_fuer` ohne Sonderaufgabe zurueckfaellt.
DPS = "dps"
HEILER = "heiler"
# Abschnitte der Guide-Seite, auf die ein Sprungziel zeigt, vom genauesten zum groebsten.
ABSCHNITT_SCHRITT = "schritte"
ABSCHNITT_MECHANIK = "mechaniken"
ABSCHNITT_UEBERSICHT = "uebersicht"


def regeln() -> dict:
    """`guide_regeln.json` mit Begriffen in der Sprache der App, geteilt, darum
    nie veraendern."""
    return _regeln(sprache.aktuell())


@functools.cache
def _regeln(code: str) -> dict:
    return sprache.ueberlagern("guide_regeln", "guide_regeln", konfig_datei(REGELN), code)


def wortmuster(wort: str) -> re.Pattern:
    """Wie die Guide-Seite ein Begriffs-Wort im Text findet: ganzes Wort mit Endung aus `endungen`,
    ein Schluss-e faellt vor "ing" weg ("kite" trifft "kiting"); ein Bindestrich verbindet
    Woerter.
    """
    grenze = r"(?![^\W\d_]|-)"
    formen = [re.escape(wort) + regeln()["endungen"] + grenze]
    if wort.lower().endswith("e"):
        formen.append(re.escape(wort[:-1]) + "ing" + grenze)
    return re.compile(rf"(?<![^\W\d_])(?<!-)(?:{'|'.join(formen)})", re.IGNORECASE)


def ordner() -> Path:
    """Ordner der eingebauten Guides. Tests ersetzen ihn durch feste Test-Guides, damit neue oder
    geaenderte Inhalte keine Engine- und Seiten-Tests brechen."""
    return konfig_pfad(ORDNER)


def eintraege() -> dict[str, dict]:
    """Alle Kaempfe mit Guide in Spielreihenfolge: Slug -> {trigger_ids, gruppe (nur Raid
    Encounters)}. Erst die Raidbosse (`bosse`), dann die Raid Encounters (`encounter`)."""
    daten = konfig_datei(GUIDE_LISTE)
    return daten["bosse"] | daten["encounter"]


def liste() -> list[str]:
    """Slugs aller eingebauten Guides, sortiert."""
    return sorted(p.stem for p in ordner().glob("*.json"))


def laden(slug: str) -> dict:
    """Eingebauter Guide zu `slug`; `KeyError`, wenn es ihn nicht gibt. Der Slug wird gegen ein
    Muster geprueft, weil er aus der Oberflaeche kommt (kein `../app`).
    """
    if not isinstance(slug, str) or not SLUG_MUSTER.match(slug) or slug not in liste():
        raise KeyError(f"Kein Guide: {slug!r}")
    guide = json.loads((ordner() / f"{slug}.json").read_text(encoding="utf8"))
    return sprache.ueberlagern("guides", slug, guide)


def sicherheit() -> dict[str, str]:
    """`sicherheit` (entwurf, geprueft, gruppe) je eingebautem Guide; liest die Dateien ohne
    Uebersetzung, weil die Guide-Liste nur dieses Feld braucht."""
    return {
        p.stem: json.loads(p.read_text(encoding="utf8"))["sicherheit"]
        for p in ordner().glob("*.json")
    }


def uebungen_ordner() -> Path:
    """Ordner der Uebungen ohne Bosskampf; Tests ersetzen ihn wie `ordner`."""
    return konfig_pfad(UEBUNGEN)


def uebungen() -> list[str]:
    """Slugs aller Uebungen, sortiert."""
    return sorted(p.stem for p in uebungen_ordner().glob("*.json"))


TEST_GOLEM = "test-golem"  # Uebung mit den Boon- und Zustandslisten (Reiter Addons, Plan Addons 9)


def listen_symbole(uebung: dict) -> list[str]:
    """Symbol-Adressen der Boon- und Zustandslisten einer Uebung (Plan Addons 9)."""
    return [z["icon"] for s in uebung.get("schritte", []) for z in s.get("liste", [])]


def uebung_laden(slug: str) -> dict:
    """Uebung zu `slug`; `KeyError`, wenn es sie nicht gibt (Slug geprueft wie bei `laden`)."""
    if not isinstance(slug, str) or not SLUG_MUSTER.match(slug) or slug not in uebungen():
        raise KeyError(f"Keine Uebung: {slug!r}")
    uebung = json.loads((uebungen_ordner() / f"{slug}.json").read_text(encoding="utf8"))
    return sprache.ueberlagern("uebungen", slug, uebung)


def alle_slugs() -> list[str]:
    """Slugs aller Eintraege der Guide-Liste: Uebungen und Boss-Guides (Spiegel, Pruefung)."""
    return uebungen() + liste()


def schwierigkeit() -> dict[str, int]:
    """Geschaetzte Schwierigkeit 1 bis 5 je Boss-Slug fuer die Guide-Kacheln (Quelle:
    `konfig/guide_schwierigkeit.json`); Bosse ohne Wert fehlen.
    """
    bosse = konfig_datei(SCHWIERIGKEIT)["bosse"]
    return {slug: e["punkte"] for slug, e in bosse.items() if isinstance(e.get("punkte"), int)}


def bossbild(slug: str) -> dict:
    """Chibi-Bilder eines Bosses: {"gross", "marke", "mehrere", "einzeln"}. Adressen relativ zu
    `app/web` (None, wenn die Datei fehlt); der Dateiname kommt nur aus dem Slug, nie aus der
    Guide-Datei.
    """
    cfg = regeln()["bossbilder"]
    gueltig = isinstance(slug, str) and SLUG_MUSTER.match(slug) is not None

    def adresse(name: str) -> str | None:
        datei = f"{cfg['ordner']}/{name}.webp"
        return datei if gueltig and (PAKET / "app" / "web" / datei).is_file() else None

    return {
        "gross": adresse(slug),
        "marke": adresse(f"{slug}_marke"),
        "mehrere": slug in cfg["mehrere_gegner"],
        "einzeln": {
            name: datei
            for name in (cfg["einzelmarken"].get(slug, []) if gueltig else [])
            if (datei := adresse(f"{name}_marke"))
        },
    }


def rotation_gruppe(guide: dict, rolle: str) -> str | None:
    """Gruppen-Schluessel einer Rolle mit `rotation` (dort erbt sie die Szene), sonst None."""
    eintrag = next((r for r in guide["rollen"] if r["id"] == rolle), {})
    return (eintrag.get("rotation") or {}).get("gruppe")


def rotation_gruppen(guide: dict) -> dict[str, list[dict]]:
    """Rollen mit `rotation` je Gruppen-Schluessel."""
    gruppen: dict[str, list[dict]] = {}
    for rolle in guide["rollen"]:
        if "rotation" in rolle:
            gruppen.setdefault(rolle["rotation"]["gruppe"], []).append(rolle)
    return gruppen


def _je_boss() -> dict[int, dict]:
    """Eingebaute Guides je triggerID in der Sprache der App, geteilt, darum nie veraendern."""
    return _je_boss_in(sprache.aktuell())


@functools.cache
def _je_boss_in(code: str) -> dict[int, dict]:
    """Eingebaute Guides je triggerID in der Sprache `code`, einmal gelesen und geteilt, darum nie
    veraendern (die Auswertung fragt je Kampf fuer jede Mechanik).
    """
    return {t: guide for guide in map(laden, liste()) for t in guide["trigger_ids"]}


def fuer_boss(trigger_id: int) -> dict | None:
    """Eingebauter Guide zu einer triggerID (geteilt, nur lesen); None, wenn es keinen gibt."""
    return _je_boss().get(trigger_id)


def rolle_fuer(trigger_id: int, spieler: dict | None) -> str:
    """Guide-Rolle eines Spielers: Sonderaufgabe (z. B. Kiter), sonst Heiler, sonst DPS. Tragen
    mehrere Rotationsplaetze dieselbe Aufgabe, kommt der Gruppen-Schluessel, weil ein Log nicht
    zeigt, welchen Platz er hat.
    """
    guide = _je_boss().get(trigger_id)
    if guide is None or not spieler:
        return DPS
    aufgaben = set(spieler.get("aufgaben") or [])
    for rolle in guide["rollen"]:
        if rolle.get("aufgabe") in aufgaben:
            gruppe = (rolle.get("rotation") or {}).get("gruppe")
            gleiche = [r for r in guide["rollen"] if r.get("aufgabe") == rolle["aufgabe"]]
            return gruppe if gruppe and len(gleiche) > 1 else rolle["id"]
    if spieler.get("rolle") == HEILER and any(r["id"] == HEILER for r in guide["rollen"]):
        return HEILER
    return DPS


def ziel(
    trigger_id: int,
    modus: str,
    ei_name: str,
    rolle: str | None = None,
    zeit_ms: int | None = None,
    phasen: list[dict] | None = None,
    leben: list | None = None,
) -> dict | None:
    """Sprungziel im Guide fuer eine Mechanik; None ohne Guide. Bei mehreren Schritten entscheidet
    der Treffer-Zeitpunkt (EI-Phase, sonst Leben des Bosses); bleibt es offen, oeffnet sich die
    Mechanik-Kachel.
    """
    guide = _je_boss().get(trigger_id)
    if guide is None:
        return None
    modus = modus if modus in guide["modi"] else "normal"
    rolle = (
        rolle if rolle in {r["id"] for r in guide["rollen"]} | set(rotation_gruppen(guide)) else DPS
    )
    basis = {"slug": guide["slug"], "modus": modus, "rolle": rolle, "mechanik": ei_name}
    kandidaten = [s for s in guide["schritte"] if gilt_in(s, modus) and ei_name in s["mechaniken"]]
    if zeit_ms is not None and len(kandidaten) > 1:
        kandidaten = _nach_zeit(kandidaten, zeit_ms, phasen or [], leben or [])
    if len(kandidaten) == 1:
        return {**basis, "abschnitt": ABSCHNITT_SCHRITT, "schritt": kandidaten[0]["id"]}
    if kandidaten or any(m.get("ei_name") == ei_name for m in guide["mechaniken"]):
        return {**basis, "abschnitt": ABSCHNITT_MECHANIK, "schritt": None}
    return {**basis, "abschnitt": ABSCHNITT_UEBERSICHT, "schritt": None}


def _nach_zeit(kandidaten: list[dict], zeit_ms: int, phasen: list[dict], leben: list) -> list:
    """Schritte, die zum Zeitpunkt passen: erst ueber die EI-Phase, dann ueber das Leben."""
    namen = {
        p.get("name")
        for p in phasen
        if not p.get("breakbar") and p.get("start_ms", 0) <= zeit_ms <= p.get("ende_ms", -1)
    }
    nach_phase = [s for s in kandidaten if namen & set(s["ei_phasen"])]
    if len(nach_phase) == 1:
        return nach_phase
    wert = leben_bei(leben, zeit_ms)
    if wert is None:
        return kandidaten
    nach_leben = [s for s in kandidaten if "hp_bereich" in s and _im_bereich(wert, s["hp_bereich"])]
    return nach_leben or kandidaten


def leben_bei(leben: list, zeit_ms: int) -> float | None:
    """Leben des Bosses in Prozent zur Zeit (letzter Wert davor); None ohne Verlauf."""
    wert = None
    for zeit, prozent in leben:
        if zeit > zeit_ms:
            break
        wert = prozent
    return wert


def _im_bereich(wert: float, bereich: list[float]) -> bool:
    """`bereich` = [von, bis]; ein Split [66, 66] trifft nur genau diesen Wert (gerundet)."""
    von, bis = max(bereich), min(bereich)
    if von == bis:
        return round(wert) == round(von)
    return bis < wert <= von


def gilt_in(schritt: dict, modus: str) -> bool:
    """Gibt es den Schritt in diesem Modus (`nur_in`; ohne Liste in jedem)?"""
    nur = _feld(schritt, "nur_in")
    return modus in nur if isinstance(nur, list) else True


def grundmodus(schritt: dict) -> str:
    """Modus, fuer den der Grundinhalt des Schritts gilt (Normal oder erster aus `nur_in`)."""
    return next((m for m in MODI if gilt_in(schritt, m)), "normal")


def _feld(wert, schluessel: str):
    """Feld eines Objekts aus fremden Daten; None, wenn es keines ist oder das Feld fehlt."""
    return wert.get(schluessel) if isinstance(wert, dict) else None


def im_modus(schritt: dict, modus: str, _tiefe: int = 0) -> dict:
    """Inhalt eines Schritts in einem Modus: {was, szenen, alles, ausschnitt}. Fehlendes gilt nur
    mit `erbt`, sonst bleibt es leer; falsche Typen zaehlen als fehlend, `erbt` hoechstens zwei
    Stufen tief.
    """
    ausschnitt = _feld(schritt, "ausschnitt")
    if modus == "normal" or modus == grundmodus(schritt):
        szenen = _feld(schritt, "szenen")
        return {
            "was": _feld(schritt, "was"),
            "szenen": dict(szenen) if isinstance(szenen, dict) else {},
            "alles": _feld(schritt, "alles"),
            "ausschnitt": ausschnitt,
        }
    leer = {"was": None, "szenen": {}, "alles": None, "ausschnitt": ausschnitt}
    eigen = _feld(_feld(schritt, "modi"), modus)
    if not isinstance(eigen, dict):
        return leer
    erbt = eigen.get("erbt")
    erbe = leer
    if erbt in MODI and erbt != modus and _tiefe < 2:
        erbe = im_modus(schritt, erbt, _tiefe + 1)
    eigene_szenen = eigen.get("szenen")
    alles, blick = eigen.get("alles"), eigen.get("ausschnitt")
    return {
        "was": eigen.get("was") or erbe["was"],
        "szenen": {**erbe["szenen"], **(eigene_szenen if isinstance(eigene_szenen, dict) else {})},
        "alles": erbe["alles"] if alles is None else alles,
        "ausschnitt": erbe["ausschnitt"] if blick is None else blick,
    }


def szene(schritt: dict, rolle: str, modus: str, gruppe: str | None = None) -> dict:
    """Szene einer Rolle: {satz, kurz, gefahr, objekte, rueckfall, aus_gruppe}. Ohne eigene Objekte
    gelten die der DPS-Szene, ein Rotationsplatz nimmt die Szene seiner Gruppe.
    """
    szenen = im_modus(schritt, modus)["szenen"]
    aus_gruppe = rolle not in szenen and bool(gruppe) and gruppe in szenen
    eigene = szenen.get(gruppe) if aus_gruppe else szenen.get(rolle)
    hat_objekte = isinstance(_feld(eigene, "objekte"), list)
    quelle = eigene if hat_objekte else szenen.get(DPS)
    gefahr = _feld(eigene, "gefahr")
    if gefahr is None:
        gefahr = _feld(quelle, "gefahr")
    objekte = _feld(quelle, "objekte")
    return {
        "satz": _feld(eigene, "satz"),
        "kurz": _feld(eigene, "kurz"),
        "gefahr": gefahr if isinstance(gefahr, list) else [],
        "objekte": objekte if isinstance(objekte, list) else [],
        "rueckfall": not hat_objekte,
        "aus_gruppe": aus_gruppe,
    }

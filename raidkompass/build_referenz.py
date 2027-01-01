"""Gepflegte Raid-Builds laden und fuer die Seite ordnen, aus `konfig/builds/` (Lizenzordner der
Quellen laut `konfig/build_quellen.json`). "Wird geprueft": der Build stammt von vor dem letzten
Balance-Termin oder `pruefung.status` ist weder `ok` noch `quelle_alt`; solche Builds sind nie
"Empfohlen". `quelle_alt` bleibt empfohlen mit Hinweis, bis ein Patch nach `pruefung.datum` kommt.
"""

from __future__ import annotations

import functools
import json
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from raidkompass import build_abgleich, snowcrows_links, sprache
from raidkompass.konfig import konfig_datei, konfig_pfad

ORDNER = "builds"
QUELLE_ALT = "quelle_alt"


def ordner() -> Path:
    """Ordner der eingebauten Builds. Tests ersetzen ihn durch feste Muster-Builds."""
    return konfig_pfad(ORDNER)


def dateien(wurzel: Path | None = None) -> dict[str, dict]:
    """Alle Build-Dateien als {relativer Pfad: Inhalt}, z. B. `metabattle/heal-firebrand.json`."""
    wurzel = wurzel or ordner()
    return {
        p.relative_to(wurzel).as_posix(): json.loads(p.read_text(encoding="utf8"))
        for p in sorted(wurzel.rglob("*.json"))
    }


def laden(wurzel: Path | None = None) -> list[dict]:
    """Alle Builds, sortiert nach Klasse, Rolle und Name; Texte in der Sprache der App. Die Builds
    sind geteilt, darum nie veraendern."""
    return list(_laden_in(wurzel or ordner(), sprache.aktuell()))


@functools.lru_cache(maxsize=8)
def _laden_in(wurzel: Path, code: str) -> tuple[dict, ...]:
    """Builds aus `wurzel` in der Sprache `code`, einmal je Ordner und Sprache gelesen: jede
    Build-Seite und jeder Abgleich braucht alle."""
    regeln = konfig_datei("raid_builds.json")
    klassen = [k["id"] for k in regeln["klassen"]]
    rollen = regeln["rollen"]
    builds = [
        sprache.ueberlagern("builds", pfad.removesuffix(".json"), b, code)
        for pfad, b in dateien(wurzel).items()
    ]
    return tuple(
        sorted(
            builds,
            key=lambda b: (klassen.index(b["klasse"]), rollen.index(b["rolle"]), b["anzeige_name"]),
        )
    )


def balance_termine(patches: dict | None = None) -> list[str]:
    """Daten der Balance-Patches (JJJJ-MM-TT), aufsteigend."""
    patches = patches or konfig_datei("patches.json")
    return sorted(p["datum"] for p in patches["patches"] if p["art"] == "balance")


def wird_geprueft(build: dict, termine: list[str], heute: date) -> bool:
    """True, wenn ein Balance-Termin nach `balance_stand` liegt und schon erreicht ist, oder der
    Build nicht als `ok` geprueft ist."""
    status = build["pruefung"]["status"]
    if status not in ("ok", QUELLE_ALT):
        return True
    # Bei alter Quelle zaehlt der Tag unserer Pruefung: die Patches davor kennt der Faktencheck.
    stand = build["pruefung"]["datum"] if status == QUELLE_ALT else build["balance_stand"]
    tag = heute.isoformat()
    return any(stand < t <= tag for t in termine)


def quelle_alt_seit(build: dict, termine: list[str], heute: date) -> str | None:
    """Datum des letzten Balance-Patches, den die Quelle noch nicht kennt (Hinweis auf der
    Build-Seite); None, wenn der Status nicht `quelle_alt` ist oder der Build geprueft wird."""
    if build["pruefung"]["status"] != QUELLE_ALT or wird_geprueft(build, termine, heute):
        return None
    tag = heute.isoformat()
    return max((t for t in termine if build["balance_stand"] < t <= tag), default=None)


def empfohlen(builds: list[dict], klasse: str, termine: list[str], heute: date) -> dict | None:
    """Der "Fang hiermit an"-Build einer Klasse, oder None, wenn er gerade geprueft wird."""
    for b in builds:
        if b["klasse"] == klasse and b["empfohlen"] and not wird_geprueft(b, termine, heute):
            return b
    return None


def sonderwerte(build: dict, regeln: dict | None = None) -> list[dict]:
    """Werte ausserhalb der Standardwerte aus `raid_builds.json`, je Name mit belegten Plaetzen und
    dem Weg im Handelsposten: [{name, plaetze, bezug}]. Leer = der Build kommt mit normaler
    Ausruestung aus. Eine Gruppe, die auch einen Standardwert erlaubt, zaehlt nicht."""
    regeln = regeln or konfig_datei("raid_builds.json")
    standard = [set(s["attribute"]) for s in regeln["standardwerte"]]
    funde: dict[str, dict] = {}
    for gruppe in build_abgleich.wertegruppen(build):
        eintraege = [build["anzeige"].get(f"werte:{i}") or {} for i in gruppe["erlaubt"]]
        if any(set(e.get("attribute") or []) in standard for e in eintraege):
            continue
        name = eintraege[0].get("name") or str(gruppe["erlaubt"][0])
        fund = funde.setdefault(
            name, {"attribute": set(eintraege[0].get("attribute") or []), "plaetze": []}
        )
        fund["plaetze"].extend(gruppe["plaetze"])
    return [
        {"name": n, "plaetze": f["plaetze"], "bezug": _bezug(f["attribute"], f["plaetze"], regeln)}
        for n, f in funde.items()
    ]


def _bezug(attribute: set, plaetze: list[str], regeln: dict) -> dict:
    """Je Gruppe der Plaetze (ruestung, waffe, schmuck, ruecken), ob es sie exotisch im
    Handelsposten gibt: {id, gruppen: [{gruppe, teile, kaufbar}]}. `id` waehlt den Suchnamen in
    den Texten; None, wenn die Kombination nicht in `bezug` steht (dann nichts kaufbar)."""
    eintrag = next((e for e in regeln["bezug"] if set(e["attribute"]) == attribute), None)
    kaufbar = set(eintrag["kaufbar"]) if eintrag else set()
    arten = konfig_datei("ausruestung.json")["plaetze"]
    zaehlung: dict[str, int] = {}
    for platz in plaetze:
        art = arten[platz]
        gruppe = "schmuck" if art in regeln["bezug_schmuck"] else art
        zaehlung[gruppe] = zaehlung.get(gruppe, 0) + 1
    return {
        "id": eintrag["id"] if eintrag else None,
        "gruppen": [
            {"gruppe": g, "teile": n, "kaufbar": g in kaufbar} for g, n in zaehlung.items()
        ],
    }


def ersatz(build: dict, regeln: dict | None = None) -> str | None:
    """Standardwert, der bei diesem Build statt der Sonderwerte auch geht (`raid_builds.json`
    `ersatz`), oder None."""
    regeln = regeln or konfig_datei("raid_builds.json")
    return regeln["ersatz"].get(build["id"])


def quelle_info(build: dict) -> dict:
    """Was die Oberflaeche zur Quelle braucht, aus `build_quellen.json` (nie aus der Datei):
    Lizenzname, ob wir geaendert haben, und welche Seite der Rotations-Knopf oeffnet."""
    arten = konfig_datei("build_quellen.json")["arten"]
    art = arten[build["quelle"]["art"]]
    host = (urlsplit(build["links"]["rotation"]).hostname or "").removeprefix("www.")
    rotation = next((a for a, q in arten.items() if host in q["hosts"]), "andere")
    lizenz = art["lizenz"]
    return {
        "lizenz": lizenz["name"] if lizenz else None,
        "geaendert": art["geaendert"],
        "rotation": rotation,
    }


def snowcrows_platz(build: dict) -> str | None:
    """id des Raid-Platzes mit derselben Spezialisierung und Rolle, oder None."""
    return next(
        (
            p["id"]
            for p in snowcrows_links.plaetze(build["klasse"])
            if p["spezialisierung"] == build["spezialisierung"] and p["rolle"] == build["rolle"]
        ),
        None,
    )


def kurzform(build: dict, termine: list[str], heute: date) -> dict:
    """Was Einstieg und Klassenseite je Build brauchen (ohne Ausruestung und Texte)."""
    return {
        "id": build["id"],
        "klasse": build["klasse"],
        "spezialisierung": build["spezialisierung"],
        "spez_de": build["anzeige"][f"spez:{build['build']['spez'][-1]['id']}"]["name"],
        "anzeige_name": build["anzeige_name"],
        "rolle": build["rolle"],
        "nur_bosse": build["nur_bosse"],
        "leicht": build.get("leicht"),
        "sonderwerte": sonderwerte(build),
        "kurz": build["texte"]["kurz"],
        "wird_geprueft": wird_geprueft(build, termine, heute),
        "empfohlen": build["empfohlen"] and not wird_geprueft(build, termine, heute),
    }


def _plaetze_der_klasse(builds: list[dict], klasse: str) -> list[dict]:
    """Snow-Crows-Plaetze der Klasse; `eigener` sagt, ob wir einen Build fuer Spezialisierung und
    Rolle haben."""
    eigene = {(b["spezialisierung"], b["rolle"]) for b in builds if b["klasse"] == klasse}
    return [
        {**p, "eigener": (p["spezialisierung"], p["rolle"]) in eigene}
        for p in snowcrows_links.plaetze(klasse)
    ]


def uebersicht(builds: list[dict], termine: list[str], heute: date) -> dict:
    """Klassen in fester Reihenfolge mit Builds, empfohlenem Build und Snow-Crows-Plaetzen, dazu
    Rollen, Fragen und die Namen aus der Danke-Liste (Adressen bleiben in der Konfig)."""
    regeln = konfig_datei("raid_builds.json")
    klassen = []
    for k in regeln["klassen"]:
        eigene = [kurzform(b, termine, heute) for b in builds if b["klasse"] == k["id"]]
        start = empfohlen(builds, k["id"], termine, heute)
        klassen.append(
            {
                **k,
                "builds": eigene,
                "empfohlen": start["id"] if start else None,
                "snowcrows": _plaetze_der_klasse(builds, k["id"]),
            }
        )
    return {
        "klassen": klassen,
        "rollen": regeln["rollen"],
        "sonderrollen": regeln["sonderrollen"],
        "hilf_mir_waehlen": regeln["hilf_mir_waehlen"],
        "danke": [d["name"] for d in konfig_datei("build_quellen.json")["danke"]],
    }


def finden(builds: list[dict], build_id: str) -> dict | None:
    """Ein Build nach id, oder None."""
    return next((b for b in builds if b["id"] == build_id), None)

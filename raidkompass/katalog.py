"""Mechanik-Katalog lesen: was eine EI-Mechanik je Boss bedeutet. Er liegt als
`konfig/mechanik_katalog.json`, damit er in der Exe steckt; Texte gehen nur ueber `text()` an die
Oberflaeche, in der Sprache der App.

Aufruf von Hand: `python -m raidkompass.katalog <triggerID>`.
"""

from __future__ import annotations

import functools
import json
import re
import sys

from raidkompass import sprache
from raidkompass.konfig import konfig_datei

KATALOG_DATEI = "mechanik_katalog.json"
TEXTFELDER = ("ei_voll", "was", "ausweichen", "fuer_lead")
KEIN_KATALOG = "keiner"


def laden() -> dict:
    """Der ganze Katalog in der Sprache der App, geteilt, darum nie
    veraendern."""
    return _laden(sprache.aktuell())


@functools.cache
def _laden(code: str) -> dict:
    return sprache.ueberlagern(
        "mechanik_katalog", "mechanik_katalog", konfig_datei(KATALOG_DATEI), code
    )


def boss(trigger_id: int) -> dict | None:
    """Katalog-Eintrag des Bosses mit dieser triggerID (positiv), None ohne Katalog."""
    for eintrag in laden()["bosse"]:
        if trigger_id in eintrag["trigger_ids"]:
            return eintrag
    return None


def allgemein_namen() -> frozenset[str]:
    """Namen der allgemeinen EI-Eintraege (Dead, Downed, Res ...); sie behandelt der Code selbst."""
    return frozenset(e["ei_name"] for e in laden().get("allgemein") or [])


def eintrag(trigger_id: int, ei_name: str) -> dict | None:
    """Eintrag einer Mechanik: zuerst die des Bosses, dann die allgemeinen; None, wenn unbekannt."""
    gefunden = boss(trigger_id)
    for e in (gefunden or {}).get("mechaniken", []) + (laden().get("allgemein") or []):
        if e["ei_name"] == ei_name:
            return e
    return None


def in_boss(katalog_boss: dict | None, ei_name: str, cm: bool) -> dict | None:
    """Eintrag einer Mechanik im Boss-Katalog, der in diesem Modus gilt (nur_cm nur in CM/LCM)."""
    for e in (katalog_boss or {}).get("mechaniken", []):
        if e["ei_name"] == ei_name:
            return None if e.get("nur_cm") and not cm else e
    return None


def text(eintrag: dict, feld: str) -> str:
    """Text eines Eintrags (`ei_voll`, `was`, `ausweichen`, `fuer_lead`), schon in der Sprache von
    `laden`."""
    if feld not in TEXTFELDER:
        raise ValueError(f"Kein Textfeld im Katalog: {feld}")
    return eintrag[feld]


def anzeigename(eintrag: dict) -> str:
    """Name fuer die Oberflaeche: EI-Name, mit Zusatz (`name_de`) in Klammern. Der Zusatz entfaellt,
    wenn er nur wiederholt, was schon dasteht (auch Teilwort, Gross/klein egal).
    """
    name, zusatz = eintrag["ei_voll"], eintrag.get("name_de")
    teile = re.fullmatch(r"(.*) \((.*)\)", name)
    schon_da = {name.casefold(), *(t.casefold() for t in (teile.groups() if teile else ()))}
    if not zusatz or zusatz.casefold() in schon_da:
        return name
    return f"{name[:-1]}, {zusatz})" if name.endswith(")") else f"{name} ({zusatz})"


def kurzname(eintrag: dict) -> str:
    """Kurzer deutscher Name fuer Grafiken, sonst der EI-Name.

    Der EI-Name steht dann in der Erklaerung hinter "?", damit Guides und Logs auffindbar
    bleiben.
    """
    zusatz = eintrag.get("name_de")
    return zusatz[:1].upper() + zusatz[1:] if zusatz else eintrag["ei_voll"]


def vorlaeufig(eintrag: dict) -> bool:
    """Ein Entwurf zaehlt fuer Noten, wird aber als vorlaeufig gekennzeichnet."""
    return eintrag["sicherheit"] != "geprueft"


def gruppen_fail(eintrag: dict | None) -> bool:
    """Folge eines Gruppenfehlers (Leiste nicht gebrochen), zaehlt in keiner Note."""
    return bool(eintrag and eintrag.get("gruppen_fail"))


def stand(katalog_boss: dict | None) -> str:
    """`geprueft` (alle Eintraege geprueft), sonst `entwurf`; ohne Katalog `keiner`."""
    if not katalog_boss:
        return KEIN_KATALOG
    alle = katalog_boss["mechaniken"]
    return "geprueft" if all(not vorlaeufig(e) for e in alle) else "entwurf"


def schluessel(eintrag: dict) -> str:
    """Schluessel einer Aufgabe aus dem Langnamen, z. B. "Fixate: Samarog" -> `fixate_samarog`.

    Ziffern fallen weg (Schema der Aufgaben: nur a-z und _), dadurch werden gleichartige Aufgaben
    wie Xeras "Button 1" bis "Button 3" zu einer.
    """
    return re.sub(r"[^a-z]+", "_", eintrag["ei_voll"].lower()).strip("_")


def aufgabe(katalog_boss: dict | None, aufgabe_schluessel: str) -> dict | None:
    """Erster Aufgaben-Eintrag des Bosses mit diesem Schluessel (fuer die Texte der Oberflaeche)."""
    for e in (katalog_boss or {}).get("mechaniken", []):
        if e["art"] == "aufgabe" and schluessel(e) == aufgabe_schluessel:
            return e
    return None


def main(argv: list[str] | None = None) -> int:
    """Kommandozeile: druckt die Eintraege eines Bosses als JSON."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or not argv[0].isdigit():
        print("Aufruf: python -m raidkompass.katalog <triggerID>")
        return 2
    print(json.dumps(boss(int(argv[0])), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

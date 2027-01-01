"""Uebersetzungen: Texte finden und Uebersetzungsspeicher anwenden. Drei JSON-Formate: Speicher
(`{"<deutscher Text>": "<englischer Text>"}`), Schluessel (`en.json` wie `de.json`, dazu Stand-Datei
mit Pruefsummen) und Rechtstexte (ganze Datei mit Kopf `_quelle`). Quellen und Textfelder:
`konfig/uebersetzung.json`. Offenes und Fehler findet `werkzeuge/uebersetzung_pruefen.py`.
Nur Standardbibliothek.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re

from raidkompass.konfig import konfig_datei

KONFIG = "uebersetzung.json"
# Pfad "a.b[2].c": Listenplatz in eckigen Klammern, Schluessel ohne Punkt und Klammer.
PFAD_TEIL = re.compile(r"\[(\d+)\]|\.?([^.\[\]]+)")


def einstellungen() -> dict:
    """`konfig/uebersetzung.json`, geteilt, darum nie veraendern."""
    return konfig_datei(KONFIG)


def pruefsumme(wert) -> str:
    """SHA-256 (12 Zeichen) eines Texts oder JSON-Werts; erkennt Aenderungen, schuetzt nichts."""
    text = wert if isinstance(wert, str) else json.dumps(wert, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode("utf8")).hexdigest()[:12]


def _ist_text(namen: list[str], felder, ohne) -> bool:
    weg = f".{'.'.join(namen)}."
    if any(n.startswith("_") for n in namen) or any(f".{o}." in weg for o in ohne):
        return False
    return felder is None or any(n in felder for n in namen)


def texte(daten, felder=None, ohne=()) -> dict[str, str]:
    """Jeder zu uebersetzende Text als {pfad: text} in Dateireihenfolge. Ein String ist Text, wenn
    ein Schluessel auf seinem Weg in `felder` steht (None: jeder), keiner in `ohne` und keiner
    mit "_" beginnt. Leere Strings zaehlen nicht.
    """
    ergebnis: dict[str, str] = {}

    def lauf(wert, pfad: str, namen: list[str]) -> None:
        if isinstance(wert, dict):
            for schluessel, inhalt in wert.items():
                if re.search(r"[.\[\]]", schluessel):
                    raise ValueError(f"{pfad}: Schluessel {schluessel!r} mit Punkt oder Klammer")
                lauf(inhalt, f"{pfad}.{schluessel}" if pfad else schluessel, [*namen, schluessel])
        elif isinstance(wert, list):
            for i, inhalt in enumerate(wert):
                lauf(inhalt, f"{pfad}[{i}]", namen)
        elif isinstance(wert, str) and wert.strip() and _ist_text(namen, felder, ohne):
            ergebnis[pfad] = wert

    lauf(daten, "", [])
    return ergebnis


def recht_pruefsumme(de: dict, quelle: dict) -> str:
    """Pruefsumme aller Texte eines deutschen Rechtstexts: steht sie im Kopf `_quelle.pruefsumme`
    der Uebersetzung, ist diese aktuell; sonst gilt der deutsche Text ganz.
    """
    return pruefsumme(texte(de, quelle.get("felder"), quelle.get("ohne", ())))


def _teile(pfad: str) -> list[str | int]:
    return [int(platz) if platz else name for platz, name in PFAD_TEIL.findall(pfad)]


def holen(daten, pfad: str):
    """Wert an `pfad` ("a.b[2].c"); KeyError oder IndexError, wenn es ihn nicht gibt."""
    for teil in _teile(pfad):
        daten = daten[teil]
    return daten


def setzen(daten, pfad: str, wert) -> None:
    """Setzt den Wert an `pfad`; fehlende Zwischenstufen werden Objekte (fuer `en.json`)."""
    *weg, letzter = _teile(pfad)
    for teil in weg:
        daten = daten[teil] if isinstance(teil, int) else daten.setdefault(teil, {})
    daten[letzter] = wert


def anwenden(daten, speicher: dict[str, str], felder=None, ohne=()):
    """Kopie von `daten`, in der jeder Text durch seine Uebersetzung aus `speicher` ersetzt ist;
    fehlt sie, bleibt der deutsche Text.
    """
    ergebnis = copy.deepcopy(daten)
    for pfad, text in texte(daten, felder, ohne).items():
        if speicher.get(text):
            setzen(ergebnis, pfad, speicher[text])
    return ergebnis

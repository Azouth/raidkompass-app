"""Uebersetzungen: Texte finden, Uebersetzungsspeicher anwenden, Offenes und Fehler finden. Drei
JSON-Formate: Speicher (`{"<deutscher Text>": "<englischer Text>"}`), Schluessel (`en.json` wie
`de.json`, dazu Stand-Datei mit Pruefsummen) und Rechtstexte (ganze Datei mit Kopf `_quelle`).
Quellen und Textfelder: `konfig/uebersetzung.json`. Nur Standardbibliothek.
"""

from __future__ import annotations

import copy
import functools
import hashlib
import json
import re

from raidkompass.konfig import geteilt, werkzeug_geteilt

KONFIG = "uebersetzung.json"
GLOSSAR = "glossar_en.json"
PLATZHALTER = re.compile(r"\{[^{}\s]*\}")
NAME_IM_SPIEL = re.compile(r"\(im deutschen Spiel: [^)]*\)")
ADRESSE = re.compile(r"https?://[^\s)\"'<>]+|[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
ZAHL = re.compile(r"\d+(?:[.,]\d+)*")
MONATE = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
# "20 December 2026" oder "20 Dec 2026": so schreibt der englische Text "20.12.2026".
DATUM_WORT = re.compile(
    r"\b(\d{1,2}) (Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?"
    r"|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?) (\d{4})\b"
)
UMLAUT = re.compile(r"[äöüÄÖÜß]")
# Pfad "a.b[2].c": Listenplatz in eckigen Klammern, Schluessel ohne Punkt und Klammer.
PFAD_TEIL = re.compile(r"\[(\d+)\]|\.?([^.\[\]]+)")
ARTEN = ("fehlend", "veraltet", "verwaist", "funde", "hinweise")
# Ganzes Wort; mit Bindestrich verbundene Woerter sind ein anderer Begriff ("Boon-Geber").
WORTGRENZE = r"(?<![\w-])(?:{})(?![\w-])"


def einstellungen() -> dict:
    """`konfig/uebersetzung.json`, geteilt, darum nie veraendern."""
    return geteilt(KONFIG)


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


def _zahlen(text: str) -> list[str]:
    """Ziffernfolgen ohne Tausender- und Dezimalzeichen ("1.000" = "1,000"); ein Datum mit Monat als
    Wort zaehlt wie "20.12.2026".
    """
    rein = PLATZHALTER.sub(" ", ADRESSE.sub(" ", text))
    rein = DATUM_WORT.sub(
        lambda m: f"{int(m[1]):02d}.{MONATE.index(m[2][:3].lower()) + 1:02d}.{m[3]}", rein
    )
    return sorted(re.sub(r"[.,]", "", z) for z in ZAHL.findall(rein))


def _en_muster(name: str) -> re.Pattern:
    """Englischer Begriff als Wortanfang, ohne Gross/klein, Leerzeichen gleich Bindestrich. Endungen
    sind frei; ein End-e faellt bei langen Woertern weg, damit "dodge" auch "dodging" trifft.
    """
    woerter = re.split(r"[\s-]+", name.strip())
    if len(woerter[-1]) >= 5 and woerter[-1].endswith("e"):
        woerter[-1] = woerter[-1][:-1]
    return re.compile(r"(?<!\w)" + r"[\s-]+".join(map(re.escape, woerter)), re.IGNORECASE)


def glossar_formen(begriffe: list[dict]) -> dict[str, tuple[list[str], bool]]:
    """{deutsche Form: (englische Formen, sicher)} aus `glossar_en.json`. Sicher ist eine Form, wenn
    alle ihre Eintraege belegt oder bestaetigt sind und keinen `kontext` haben (sonst kann das
    deutsche Wort anderes heissen).
    """
    formen: dict[str, tuple[list[str], bool]] = {}
    for e in begriffe:
        offiziell = e.get("offiziell", {})
        englisch = [n for n in (e["en"], offiziell.get("en")) if n]
        sicher = "kontext" not in e and "bestaetigt" in e.get("faktencheck", "bestaetigt")
        for de in {e["de"], *e.get("de_auch", []), offiziell.get("de")} - {None}:
            bisher, bisher_sicher = formen.get(de, ([], True))
            formen[de] = (list(dict.fromkeys([*bisher, *englisch])), bisher_sicher and sicher)
    return {
        de: (en, sicher)
        for de, (en, sicher) in formen.items()
        if de.casefold() not in {n.casefold() for n in en}
    }


@functools.cache
def _glossar() -> tuple[re.Pattern, dict[str, tuple[list[re.Pattern], list[str], bool]]]:
    """Suchmuster aller deutschen Formen und je Form (englische Muster, Namen, sicher). Klein
    geschriebene Formen zaehlen auch gross am Satzanfang.
    """
    formen = {
        de: ([_en_muster(n) for n in en], en, sicher)
        for de, (en, sicher) in glossar_formen(werkzeug_geteilt(GLOSSAR)["begriffe"]).items()
    }
    for de, wert in list(formen.items()):
        formen.setdefault(de[0].upper() + de[1:], wert)
    laengste_zuerst = sorted(formen, key=len, reverse=True)
    muster = re.compile(WORTGRENZE.format("|".join(map(re.escape, laengste_zuerst))))
    return muster, formen


def glossar_pruefen(de: str, en: str) -> tuple[list[str], list[str]]:
    """Glossar-Treue: (Funde, Hinweise) fuer ein Paar. Steht eine deutsche Glossarform im deutschen
    Text (Gross/klein beachtet), muss eine englische im englischen stehen; fehlt sie, ist es bei
    sicheren Formen ein Fund, sonst ein Hinweis.
    """
    if de in einstellungen()["amtliche_namen"]:
        return [], []
    muster, formen = _glossar()
    de = NAME_IM_SPIEL.sub("", de)
    ergebnis: tuple[list[str], list[str]] = ([], [])
    for form in dict.fromkeys(muster.findall(de)):
        en_muster, namen, sicher = formen[form]
        if not any(m.search(en) for m in en_muster):
            soll = " oder ".join(f'"{n}"' for n in namen)
            if sicher:
                ergebnis[0].append(f'Glossar: "{form}" heisst {soll}')
            else:
                ergebnis[1].append(f'Glossar (unsicher): "{form}" meist {soll}')
    return ergebnis


def hinweise(de: str, en: str) -> list[str]:
    """Was am Paar vielleicht nicht stimmt; blockiert nichts (heute: unsichere Glossar-Formen)."""
    return glossar_pruefen(de, en)[1]


def funde(de: str, en: str) -> list[str]:
    """Was am Paar (deutsch, englisch) sicher nicht stimmt: andere Platzhalter, Zahlen oder
    Adressen, fremdes HTML, deutsche Reste im Englischen oder ein sicherer Glossar-Begriff ohne
    englische Form.
    """
    ergebnis = []
    if set(PLATZHALTER.findall(de)) != set(PLATZHALTER.findall(en)):
        ergebnis.append(f"Platzhalter {sorted(set(PLATZHALTER.findall(de)))} noetig")
    if _zahlen(de) != _zahlen(en):
        ergebnis.append(f"Zahlen {_zahlen(de)} noetig, englisch {_zahlen(en)}")
    if set(ADRESSE.findall(de)) != set(ADRESSE.findall(en)):
        ergebnis.append(f"Adressen {sorted(set(ADRESSE.findall(de)))} noetig")
    if re.search(r"[<>]", en) and not re.search(r"[<>]", de):
        ergebnis.append("< oder > im Englischen (kein HTML)")
    woerter = set(einstellungen()["rest_deutsch"])
    reste = [
        w
        for w in re.findall(r"[^\W\d_]+", PLATZHALTER.sub(" ", ADRESSE.sub(" ", en)))
        if (w.lower() in woerter and not w.isupper()) or UMLAUT.search(w)
    ]
    if reste:
        ergebnis.append(f"Rest-Deutsch: {', '.join(dict.fromkeys(reste))}")
    return ergebnis + glossar_pruefen(de, en)[0]


def vergleichen(soll: dict[str, str], bekannt: dict[str, tuple[str, str]]) -> dict[str, list]:
    """Was offen ist: `soll` = {schluessel: deutscher Text}, `bekannt` = {schluessel: (englischer
    Text, Pruefsumme)}. Ergebnis: fehlend, veraltet, verwaist als Schluessel-Listen, funde und
    hinweise als (schluessel, meldung).
    """
    ergebnis = {art: [] for art in ARTEN}
    for schluessel, de in soll.items():
        if schluessel not in bekannt:
            ergebnis["fehlend"].append(schluessel)
            continue
        en, stand = bekannt[schluessel]
        if stand != pruefsumme(de):
            ergebnis["veraltet"].append(schluessel)
        ergebnis["funde"] += [(schluessel, f) for f in funde(de, en)]
        ergebnis["hinweise"] += [(schluessel, h) for h in hinweise(de, en)]
    ergebnis["verwaist"] = [s for s in bekannt if s not in soll]
    return ergebnis

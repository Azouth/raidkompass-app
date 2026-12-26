"""Gruppentaktik je Boss-Guide ("Bei uns"): pruefen und bereinigen. Sie ergaenzt den Standard-Guide
und ersetzt hoechstens einzelne Saetze, loescht nie etwas; Eintraege zu ids, die es nicht mehr
gibt, zeigt die Seite als "Abschnitt gibt es nicht mehr". Dieselbe Pruefung laeuft auf dem Server
(streng) und in der App (defensiv), darum nur Standardbibliothek.
"""

from __future__ import annotations

import functools
import json
import re
import unicodedata
from pathlib import Path
from urllib.parse import urlsplit

REGELN_PFAD = Path(__file__).resolve().parent / "konfig" / "guide_regeln.json"
DATUM_MUSTER = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
LISTEN = ("taktik", "cheese", "videos")


@functools.cache
def regeln() -> dict:
    """`guide_regeln.json`, einmal gelesen und geteilt, darum nie veraendern."""
    return json.loads(REGELN_PFAD.read_text(encoding="utf8"))


def _eigen() -> dict:
    return regeln()["eigen"]


def slug_gueltig(slug: object) -> bool:
    """Ob `slug` wie ein Guide-Name aussieht (Kleinbuchstaben, Ziffern, Bindestriche)."""
    e = _eigen()
    return (
        isinstance(slug, str)
        and len(slug) <= e["slug_max"]
        and re.fullmatch(e["slug_muster"], slug) is not None
    )


def leer() -> dict:
    """Ein Overlay ohne Inhalt."""
    return {"format": _eigen()["format"]}


def pruefen(inhalt: object) -> tuple[dict, list[str]]:
    """Bereinigte Kopie und Fehlerliste (`pfad: meldung`); keine Fehler heisst gueltig. Ungueltige
    Teile fallen weg. Wirft nie.
    """
    e = _eigen()
    if not isinstance(inhalt, dict):
        return leer(), ["(ganz): kein Objekt"]
    try:
        groesse = len(json.dumps(inhalt, ensure_ascii=False).encode("utf8"))
    except (TypeError, ValueError, RecursionError):
        return leer(), ["(ganz): kein gueltiges JSON"]
    if groesse > e["inhalt_max_kb"] * 1024:
        return leer(), [f"(ganz): {groesse // 1024} KB, erlaubt {e['inhalt_max_kb']} KB"]
    fehler: list[str] = []
    if inhalt.get("format") != e["format"]:
        fehler.append(f"format: muss {e['format']} sein")
    for schluessel in inhalt:
        if schluessel not in ("format", "schritte", *LISTEN):
            fehler.append(f"{_kurz(schluessel)}: unbekanntes Feld")
    sauber = leer()
    if "schritte" in inhalt:
        schritte = _schritte(inhalt["schritte"], fehler)
        if schritte:
            sauber["schritte"] = schritte
    for name in LISTEN:
        if name in inhalt:
            eintraege = _liste(name, inhalt[name], fehler)
            if eintraege:
                sauber[name] = eintraege
    return sauber, fehler


def _kurz(wert: object) -> str:
    """Schluessel fuer Meldungen: als Text, gekuerzt (fremde Eingabe)."""
    return str(wert)[:40]


def _id_gueltig(wert: object) -> bool:
    return isinstance(wert, str) and re.fullmatch(_eigen()["id_muster"], wert) is not None


def _schritte(wert: object, fehler: list[str]) -> dict:
    e = _eigen()
    if not isinstance(wert, dict):
        fehler.append("schritte: kein Objekt")
        return {}
    if len(wert) > e["anzahl_max"]["schritte"]:
        fehler.append(f"schritte: hoechstens {e['anzahl_max']['schritte']}")
        return {}
    sauber = {}
    for schritt, rollen in wert.items():
        pfad = f"schritte.{_kurz(schritt)}"
        if not _id_gueltig(schritt):
            fehler.append(f"{pfad}: keine gueltige Schritt-id")
            continue
        if not isinstance(rollen, dict) or len(rollen) > e["anzahl_max"]["rollen"]:
            fehler.append(f"{pfad}: Objekt mit hoechstens {e['anzahl_max']['rollen']} Rollen")
            continue
        je_rolle = {}
        for rolle, szene in rollen.items():
            rollen_pfad = f"{pfad}.{_kurz(rolle)}"
            if not _id_gueltig(rolle):
                fehler.append(f"{rollen_pfad}: keine gueltige Rollen-id")
                continue
            teile = _eintrag("szene", rollen_pfad, szene, fehler)
            if teile:
                je_rolle[rolle] = teile
            else:
                fehler.append(f"{rollen_pfad}: braucht satz oder notiz")
        if je_rolle:
            sauber[schritt] = je_rolle
    return sauber


def _liste(name: str, wert: object, fehler: list[str]) -> list[dict]:
    maximal = _eigen()["anzahl_max"][name]
    if not isinstance(wert, list) or len(wert) > maximal:
        fehler.append(f"{name}: Liste mit hoechstens {maximal} Eintraegen")
        return []
    sauber = []
    for i, eintrag in enumerate(wert):
        pfad = f"{name}[{i}]"
        teile = _eintrag(name, pfad, eintrag, fehler)
        fehlend = [f for f in _eigen()["pflicht"][name] if f not in teile]
        if fehlend:
            fehler.append(f"{pfad}: {', '.join(fehlend)} fehlt")
            continue
        sauber.append(teile)
    return sauber


def _eintrag(art: str, pfad: str, wert: object, fehler: list[str]) -> dict:
    """Felder eines Eintrags nach `eigen.felder[art]`; unbekannte und ungueltige fallen weg."""
    if not isinstance(wert, dict):
        fehler.append(f"{pfad}: kein Objekt")
        return {}
    felder = _eigen()["felder"][art]
    sauber = {}
    for feld, inhalt in wert.items():
        feld_pfad = f"{pfad}.{_kurz(feld)}"
        if feld not in felder:
            fehler.append(f"{feld_pfad}: unbekanntes Feld")
            continue
        ergebnis = _wert(felder[feld], feld, inhalt)
        if isinstance(ergebnis, Fehler):
            fehler.append(f"{feld_pfad}: {ergebnis.text}")
        else:
            sauber[feld] = ergebnis
    return sauber


class Fehler:
    """Grund, warum ein Wert nicht passt (Rueckgabe von `_wert`, damit None kein Sonderfall ist)."""

    def __init__(self, text: str):
        self.text = text


def _wert(typ: str, feld: str, wert: object):
    """Der bereinigte Wert oder `Fehler`."""
    e = _eigen()
    if typ == "text":
        return _text(wert, regeln()["textlaengen"][feld])
    if typ == "textliste":
        maximal = e["anzahl_max"][feld]
        if not isinstance(wert, list) or not 1 <= len(wert) <= maximal:
            return Fehler(f"Liste mit 1 bis {maximal} Texten")
        texte = [_text(w, regeln()["textlaengen"][feld]) for w in wert]
        falsch = next((t for t in texte if isinstance(t, Fehler)), None)
        return falsch or texte
    if typ in ("modus", "video_art"):
        erlaubt = e["modi"] if typ == "modus" else e["video_arten"]
        return wert if wert in erlaubt else Fehler(f"erlaubt: {', '.join(erlaubt)}")
    if typ == "sekunde":
        gueltig = isinstance(wert, int) and not isinstance(wert, bool)
        if gueltig and 0 <= wert <= e["zeitmarke_max_s"]:
            return wert
        return Fehler(f"ganze Zahl 0 bis {e['zeitmarke_max_s']}")
    if typ == "datum":
        ok = isinstance(wert, str) and DATUM_MUSTER.fullmatch(wert)
        return wert if ok else Fehler("Datum als JJJJ-MM-TT")
    if typ == "url":
        return _url(wert)
    return Fehler("unbekannter Typ")


def _text(wert: object, maximal: int):
    """Normalisierter Text (Zeilenumbrueche bleiben) oder `Fehler`: leer, zu lang oder HTML."""
    if not isinstance(wert, str):
        return Fehler("kein Text")
    text = unicodedata.normalize("NFC", wert)
    text = "".join(z for z in text if z == "\n" or unicodedata.category(z)[0] != "C").strip()
    if not text:
        return Fehler("leer")
    if "<" in text or ">" in text:
        return Fehler("nur Text, kein HTML (< oder >)")
    if len(text) > maximal:
        return Fehler(f"{len(text)} Zeichen, erlaubt {maximal}")
    return text


def _url(wert: object):
    """HTTPS-Adresse auf einem erlaubten Video-Host, ohne Zugangsdaten und Leerzeichen."""
    if not isinstance(wert, str) or len(wert) > _eigen()["url_max"]:
        return Fehler(f"Adresse mit hoechstens {_eigen()['url_max']} Zeichen")
    if not wert.startswith("https://") or any(z.isspace() for z in wert):
        return Fehler("Adresse muss mit https:// beginnen")
    try:
        teile = urlsplit(wert)
    except ValueError:
        return Fehler("keine gueltige Adresse")
    # "name@host" verschleiert, wohin die Adresse wirklich fuehrt.
    if "@" in teile.netloc or teile.hostname not in regeln()["video_hosts"]:
        return Fehler(f"nur {', '.join(regeln()['video_hosts'])}")
    return wert

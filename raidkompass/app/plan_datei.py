"""Plan-Dateien auf dem PC: Entwurf des Leads in `lead_plan.json`, Uebernommenes je Konto in
`lead_plan_uebernommen_<konto>.json`. Jeder Schreibvorgang laeuft ueber `aendern`: Sperre je
Datei, lesen, aendern, streng pruefen, atomar schreiben (pywebview ruft Methoden in eigenen
Threads). Eine kaputte Datei wird beiseitegelegt, nicht geloescht.
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from raidkompass import lead_plan
from raidkompass.dateien import atomar_schreiben
from raidkompass.lokale_daten import PLAN_DATEI, beiseitelegen

UEBERNOMMEN_ART = "raidkompass_uebernommen"
HERKUNFT = ("lead", "abend", "version", "zeit", "konto")


class KaputteDatei(ValueError):
    """Die Datei ist kein lesbarer Plan (zu gross, kein UTF-8, kein JSON)."""


@dataclass(frozen=True)
class Art:
    """Eine Art Plan-Datei: fester Name im Datenordner, Pruefung (`pruefen(daten, streng)`),
    leere Datei und Text fuer die Platte."""

    name: str
    pruefen: Callable[[object, bool], tuple[dict, list[str]]]
    leer: Callable[[], dict]
    text: Callable[[dict], str]


def datei_text(datei: dict) -> str:
    """Plan-Datei als JSON-Text mit kompakten Plaenen (eigene Datei und Export)."""
    bosse = {
        slug: {modus: lead_plan.kompakt(plan) for modus, plan in modi.items()}
        for slug, modi in datei["bosse"].items()
    }
    return json.dumps({**datei, "bosse": bosse}, ensure_ascii=False, indent=1)


def uebernommen_leer() -> dict:
    """Datei fuer uebernommene Plaene ohne Bosse."""
    return {
        "format": lead_plan.regeln()["format"],
        "art": UEBERNOMMEN_ART,
        "geaendert": None,
        "bosse": {},
    }


def _herkunft(wert: object) -> dict | None:
    """Herkunft eines uebernommenen Bosses: Name des Leads, Abend, Planversion, Zeit, Konto."""
    if not isinstance(wert, dict) or set(wert) != set(HERKUNFT):
        return None
    zahlen = [wert[k] for k in ("abend", "version", "konto")]
    if not all(isinstance(z, int) and not isinstance(z, bool) and z >= 0 for z in zahlen):
        return None
    grenze = lead_plan.regeln()["herkunft_text_max"]
    texte = [wert["lead"], wert["zeit"]]
    if not all(isinstance(t, str) and 0 < len(t) <= grenze and "\n" not in t for t in texte):
        return None
    return {k: wert[k] for k in HERKUNFT}


def uebernommen_pruefen(daten: object, streng: bool = True) -> tuple[dict, list[str]]:
    """Datei uebernommener Plaene pruefen, wie `lead_plan.datei_pruefen`; je Boss `herkunft` und
    `modi` (die Plaene prueft `datei_pruefen`). Ein Boss ohne gueltige Herkunft faellt weg."""
    sauber = uebernommen_leer()
    if not isinstance(daten, dict) or daten.get("art") != UEBERNOMMEN_ART:
        return sauber, ["datei"]
    bosse = daten.get("bosse")
    if not isinstance(bosse, dict):
        return sauber, ["datei"]
    modi = {s: b.get("modi") if isinstance(b, dict) else None for s, b in bosse.items()}
    als_plan = {**daten, "art": lead_plan.regeln()["datei_art"], "bosse": modi}
    geprueft, fehler = lead_plan.datei_pruefen(als_plan, streng=False)
    for slug, plaene in geprueft["bosse"].items():
        herkunft = _herkunft(bosse[slug].get("herkunft"))
        if herkunft is None:
            fehler.append("herkunft")
            continue
        sauber["bosse"][slug] = {"herkunft": herkunft, "modi": plaene}
    sauber["geaendert"] = geprueft["geaendert"]
    fehler = list(dict.fromkeys(fehler))
    if streng and fehler:
        return uebernommen_leer(), fehler
    return sauber, fehler


def uebernommen_text(datei: dict) -> str:
    """Datei uebernommener Plaene als JSON-Text mit kompakten Plaenen."""
    bosse = {
        slug: {**boss, "modi": {m: lead_plan.kompakt(p) for m, p in boss["modi"].items()}}
        for slug, boss in datei["bosse"].items()
    }
    return json.dumps({**datei, "bosse": bosse}, ensure_ascii=False, indent=1)


EIGENE = Art(PLAN_DATEI, lead_plan.datei_pruefen, lead_plan.leere_datei, datei_text)


def uebernommen(konto: int) -> Art:
    """Datei der uebernommenen Plaene eines Kontos (`lead_plan_uebernommen_<konto>.json`)."""
    name = lead_plan.regeln()["uebernommen_datei"].replace("*", str(int(konto)))
    return Art(name, uebernommen_pruefen, uebernommen_leer, uebernommen_text)


_sperren: dict[str, threading.Lock] = {}
_sperren_sperre = threading.Lock()
# Rueckgaengig je Datei: Fassung nach dem gesicherten Schreiben, ob es vorher eine Datei gab und
# welches Konto gesichert hat. Nur im Speicher, damit ein Neustart Rueckgaengig beendet.
_rueckgaengig: dict[str, dict] = {}


def _sperre(pfad: Path) -> threading.Lock:
    with _sperren_sperre:
        return _sperren.setdefault(str(pfad.resolve()), threading.Lock())


def plan_pfad(daten_ordner: Path) -> Path:
    """Ort der eigenen Plan-Datei."""
    return Path(daten_ordner) / PLAN_DATEI


def vorher_pfad(pfad: Path) -> Path:
    """Ort der vorigen Fassung einer Datei (`lead_plan.vorher.json`)."""
    return pfad.with_name(f"{pfad.stem}.vorher.json")


def _abdruck(daten: bytes | None) -> str:
    """sha256 von Bytes, "" ohne Datei."""
    return "" if daten is None else hashlib.sha256(daten).hexdigest()


def fassung(pfad: Path) -> str:
    """sha256 der Bytes einer Datei, "" ohne Datei. Damit merkt sich die App vor einer Rueckfrage,
    welche Fassung sie gelesen hat, und vergleicht danach."""
    try:
        return _abdruck(pfad.read_bytes())
    except FileNotFoundError:
        return ""


def _grenze() -> int:
    return int(lead_plan.regeln()["datei_max_kb"] * 1024)


def _bytes(pfad: Path) -> bytes | None:
    """Die Bytes der Datei, hoechstens Grenze plus eins; None ohne Datei. Andere `OSError` gehen
    an den Aufrufer (gesperrt ist nicht kaputt)."""
    try:
        with pfad.open("rb") as f:
            return f.read(_grenze() + 1)
    except FileNotFoundError:
        return None


def datei_lesen(pfad: Path) -> object:
    """Liest eine Plan-Datei als JSON; die Groesse wird vor dem Lesen geprueft.

    Streng wie der Server (`lead_plan.json_lesen`): kein NaN, kein Infinity, keine doppelten
    Schluessel. Wirft `KaputteDatei`.
    """
    if pfad.stat().st_size > _grenze():
        raise KaputteDatei("zu_gross")
    return _json(pfad.read_bytes())


def _json(daten: bytes) -> object:
    """JSON aus Bytes, streng (`lead_plan.json_lesen`); wirft `KaputteDatei`."""
    if len(daten) > _grenze():
        raise KaputteDatei("zu_gross")
    try:
        return lead_plan.json_lesen(daten.decode("utf8"))
    except (UnicodeDecodeError, ValueError, RecursionError) as fehler:
        raise KaputteDatei("kein_json") from fehler


def _auswerten(daten: bytes | None, art: Art) -> dict | None:
    """Die defensiv gepruefte Datei aus ihren Bytes, leer ohne Datei; None, wenn sie kaputt ist."""
    if daten is None:
        return art.leer()
    try:
        roh = _json(daten)
    except KaputteDatei:
        return None
    datei, fehler = art.pruefen(roh, False)
    return None if "datei" in fehler else datei


def _gesperrt_lesen(pfad: Path, art: Art) -> tuple[dict, str, bool]:
    """(Datei, Fassung, kaputt) aus denselben Bytes; nur mit gehaltener Sperre der Datei.
    Eine kaputte Datei wird hier beiseitegelegt, die Fassung ist danach "" (keine Datei)."""
    daten = _bytes(pfad)
    datei = _auswerten(daten, art)
    if datei is None:
        beiseitelegen(pfad)
        return art.leer(), "", True
    return datei, _abdruck(daten), False


def lesen(daten_ordner: Path, art: Art = EIGENE) -> tuple[dict, bool]:
    """Die Datei (defensiv geprueft) und ob sie kaputt war; siehe `lesen_mit_fassung`."""
    datei, _, kaputt = lesen_mit_fassung(daten_ordner, art)
    return datei, kaputt


def lesen_mit_fassung(daten_ordner: Path, art: Art = EIGENE) -> tuple[dict, str, bool]:
    """(Datei, Fassung, kaputt): Inhalt und Fassung stammen aus denselben Bytes. Eine kaputte Datei
    wird nur unter der Sperre nach erneutem Lesen beiseitegelegt.
    """
    pfad = Path(daten_ordner) / art.name
    daten = _bytes(pfad)
    datei = _auswerten(daten, art)
    if datei is not None:
        return datei, _abdruck(daten), False
    with _sperre(pfad):
        return _gesperrt_lesen(pfad, art)


def eigene_lesen(daten_ordner: Path) -> tuple[dict, bool]:
    """Die eigene Plan-Datei des Leads, wie `lesen`."""
    return lesen(daten_ordner, EIGENE)


def eigene_schreiben(daten_ordner: Path, datei: dict) -> dict:
    """Ersetzt die eigene Plan-Datei ganz (Werkzeuge und Tests), ueber `aendern`."""
    return aendern(daten_ordner, EIGENE, lambda _: datei)


def aendern(
    daten_ordner: Path,
    art: Art,
    aenderung: Callable[[dict], dict],
    erwartet: str | None = None,
    sichern: bool = False,
    besitzer: int | None = None,
    bedingung: Callable[[dict], str | None] | None = None,
) -> dict:
    """Aendert eine Plan-Datei unter ihrer Sperre: lesen, `aenderung(datei)`, streng pruefen, atomar
    schreiben. Weicht die Datei von `erwartet` ab, bleibt sie unveraendert (`geaendert`).
    `sichern` behaelt die vorige Fassung fuer `rueckgaengig`.
    """
    pfad = Path(daten_ordner) / art.name
    with _sperre(pfad):
        datei, alt, _ = _gesperrt_lesen(pfad, art)
        if erwartet is not None and alt != erwartet:
            return {"ok": False, "grund": "geaendert"}
        grund = bedingung(datei) if bedingung is not None else None
        if grund:
            return {"ok": False, "grund": grund}
        neu, fehler = art.pruefen(aenderung(datei), True)
        if fehler:
            return {"fehler": "ungueltig", "meldungen": fehler}
        neu["geaendert"] = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        daten = art.text(neu).encode("utf8")
        if len(daten) > _grenze():
            return {"fehler": "datei_voll"}
        pfad.parent.mkdir(parents=True, exist_ok=True)
        sicherung = vorher_pfad(pfad)
        _rueckgaengig.pop(str(pfad.resolve()), None)
        sicherung.unlink(missing_ok=True)
        if sichern and alt:
            atomar_schreiben(sicherung, pfad.read_bytes())
        atomar_schreiben(pfad, daten)
        if sichern:
            _rueckgaengig[str(pfad.resolve())] = {
                "fassung": _abdruck(daten),
                "vorher": bool(alt),
                "besitzer": besitzer,
            }
        return {"ok": True, "datei": neu}


def rueckgaengig(daten_ordner: Path, art: Art, besitzer: int | None) -> dict:
    """Holt die vorige Fassung nach `aendern` mit `sichern` zurueck; nur fuer das sichernde Konto
    und solange die Datei noch genau so ist wie damals geschrieben.
    """
    pfad = Path(daten_ordner) / art.name
    with _sperre(pfad):
        gemerkt = _rueckgaengig.get(str(pfad.resolve()))
        if gemerkt is None or besitzer is None or gemerkt["besitzer"] != besitzer:
            return {"ok": False, "grund": "nichts"}
        if fassung(pfad) != gemerkt["fassung"]:
            return {"ok": False, "grund": "veraendert"}
        sicherung = vorher_pfad(pfad)
        if gemerkt["vorher"]:
            atomar_schreiben(pfad, sicherung.read_bytes())
        else:
            pfad.unlink(missing_ok=True)
        sicherung.unlink(missing_ok=True)
        _rueckgaengig.pop(str(pfad.resolve()), None)
        return {"ok": True}


def aufraeumen(daten_ordner: Path) -> None:
    """Loescht alte Sicherungen (`*.vorher.json`) beim Start der App: Rueckgaengig gilt nur bis
    zum naechsten Start. Die Dateien uebernommener Plaene aller Konten gehoeren dazu."""
    ordner = Path(daten_ordner)
    muster = lead_plan.regeln()["uebernommen_datei"]
    # Nur die Dateien selbst (`..._<konto>.json`), nicht Sicherungen und Beiseitegelegtes.
    konten = [p for p in ordner.glob(muster) if p.stem.rpartition("_")[2].isdigit()]
    namen = [EIGENE.name] + [p.name for p in konten]
    for name in namen:
        pfad = ordner / name
        with _sperre(pfad):
            _rueckgaengig.pop(str(pfad.resolve()), None)
            vorher_pfad(pfad).unlink(missing_ok=True)

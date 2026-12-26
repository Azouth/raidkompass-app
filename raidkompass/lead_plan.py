"""Lead-Plan je Boss und Modus: Marker auf der Karte, Notizen am Guide-Abschnitt, Zeichnungen in der
Szene einer Mechanik. Die Plan-Datei (`<daten>/lead_plan.json`, Export `*.rkplan`) sammelt alle
Plaene.

Dieselbe Pruefung laeuft streng auf dem Server und defensiv in der App, darum nur
Standardbibliothek und Regeln aus `konfig/lead_plan.json`. Fehler sind kurze Codes (z. B.
`marker_max`).
"""

from __future__ import annotations

import functools
import json
import math
import re
import unicodedata
from pathlib import Path

REGELN_PFAD = Path(__file__).resolve().parent / "konfig" / "lead_plan.json"
MARKER_FELDER = ("id", "zeichen", "ort", "text", "schritt", "nr", "anker")
NOTIZ_FELDER = ("id", "anker", "text")
ZEICHNUNG_FELDER = ("id", "art", "farbe", "punkte", "anker")
# (Art, Liste im Plan): Art steht in Meldungen, Sperren und Schluesseln wie "zeichnung:z1".
ARTEN = (("notiz", "notizen"), ("marker", "marker"), ("zeichnung", "zeichnungen"))
# Ort beim Mitschauen ueber die Grundform hinaus; App und Server pruefen gleich.
MECHANIK_FELDER = ("eintrag", "variante", "szenenschritt")


@functools.cache
def regeln() -> dict:
    """`lead_plan.json`, einmal gelesen und geteilt, darum nie veraendern."""
    return json.loads(REGELN_PFAD.read_text(encoding="utf8"))


def leer() -> dict:
    """Ein Plan ohne Eintraege (volle Form)."""
    return {"format": regeln()["format"], "marker": [], "notizen": [], "zeichnungen": []}


def json_lesen(daten: bytes | str) -> object:
    """`json.loads` ohne NaN, Infinity (auch 1e400) und doppelte Schluessel, sonst ValueError; sonst
    lasen zwei Leser denselben Text verschieden.
    """
    return json.loads(
        daten,
        parse_constant=_kein_json,
        parse_float=_endlich,
        object_pairs_hook=_ohne_doppelte,
    )


def _kein_json(wert: str) -> None:
    raise ValueError(f"{wert} ist kein JSON")


def _endlich(wert: str) -> float:
    zahl = float(wert)
    if not math.isfinite(zahl):
        raise ValueError(f"{wert} ist zu gross")
    return zahl


def _ohne_doppelte(paare: list[tuple[str, object]]) -> dict:
    ergebnis = dict(paare)
    if len(ergebnis) != len(paare):
        raise ValueError("doppelter Schluessel")
    return ergebnis


def kompakt(plan: dict) -> dict:
    """Plan ohne leere Zeichnungsliste und ohne `nr`/`anker` mit None (Datei, Senden, Server)."""
    ergebnis = {k: v for k, v in plan.items() if not (k == "zeichnungen" and not v)}
    ergebnis["marker"] = [
        {k: v for k, v in m.items() if not (k in ("nr", "anker") and v is None)}
        for m in plan["marker"]
    ]
    return ergebnis


def groesse(plan: dict) -> int:
    """UTF-8-Bytes des Plans in kompakter Form und ohne Leerzeichen (`json_text`)."""
    return len(json_text(kompakt(plan)).encode("utf8"))


def json_text(wert: object) -> str:
    """JSON ohne Leerzeichen; so misst `pruefen` die Grenze `inhalt_max_kb` und entstehen
    Fingerabdruck und Meldungskopie. Mit Leerzeichen laege ein voller Plan (rund 8 % groesser)
    ueber der Grenze.
    """
    return json.dumps(wert, ensure_ascii=False, separators=(",", ":"))


def eintraege(plan: dict) -> list[tuple[str, dict]]:
    """(Art, Eintrag) aller Notizen, Marker und Zeichnungen; nimmt volle und kompakte Form."""
    return [(art, e) for art, liste in ARTEN for e in plan.get(liste, [])]


def ist_leer(plan: dict) -> bool:
    """Ob der Plan keine Notiz, keinen Marker und keine Zeichnung hat."""
    return not eintraege(plan)


def hat_s3(plan: dict) -> bool:
    """Ob der Plan etwas enthaelt, das aeltere Versionen nicht lesen (Zeichnung, Marker mit Nummer
    oder Szene); nimmt volle und kompakte Form.
    """
    return bool(plan.get("zeichnungen")) or any(
        m.get("nr") is not None or m.get("anker") is not None for m in plan.get("marker", [])
    )


def leere_datei(geaendert: str | None = None) -> dict:
    """Eine Plan-Datei ohne Bosse."""
    r = regeln()
    return {"format": r["format"], "art": r["datei_art"], "geaendert": geaendert, "bosse": {}}


def slug_gueltig(slug: object) -> bool:
    """Ob `slug` wie ein Guide-Name aussieht (Kleinbuchstaben, Ziffern, Bindestriche)."""
    r = regeln()
    return (
        isinstance(slug, str)
        and len(slug) <= r["slug_max"]
        and re.fullmatch(r["slug_muster"], slug) is not None
    )


def modus_gueltig(modus: object) -> bool:
    """Ob `modus` ein bekannter Modus ist (normal, cm, lcm)."""
    return isinstance(modus, str) and modus in regeln()["modi"]


def pruefen(inhalt: object, streng: bool = True) -> tuple[dict, list[str]]:
    """Bereinigte Kopie und Fehlercodes; keine Fehler heisst gueltig. Wirft nie. Defensiv bleibt
    alles Gueltige stehen; streng gibt es bei einem Fehler nur den leeren Plan, damit nie ein
    halber gespeichert wird.
    """
    fehler: list[str] = []
    sauber = _plan(inhalt, fehler)
    fehler = list(dict.fromkeys(fehler))
    if streng and fehler:
        return leer(), fehler
    return sauber, fehler


def datei_pruefen(daten: object, streng: bool = True) -> tuple[dict, list[str]]:
    """Plan-Datei pruefen (lokal oder Export); wie `pruefen`, Codes gelten fuer die ganze Datei."""
    r = regeln()
    fehler: list[str] = []
    sauber = leere_datei()
    if not isinstance(daten, dict):
        return sauber, ["datei"]
    if daten.get("format") != r["format"] or daten.get("art") != r["datei_art"]:
        return sauber, ["datei"]
    if any(k not in ("format", "art", "geaendert", "bosse") for k in daten):
        fehler.append("feld")
    geaendert = daten.get("geaendert")
    if isinstance(geaendert, str) and len(geaendert) <= 40:
        sauber["geaendert"] = geaendert
    bosse = daten.get("bosse")
    if not isinstance(bosse, dict) or len(bosse) > r["bosse_max"]:
        fehler.append("bosse_max" if isinstance(bosse, dict) else "datei")
        bosse = {}
    for slug, modi in bosse.items():
        if not slug_gueltig(slug) or not isinstance(modi, dict):
            fehler.append("slug")
            continue
        je_modus = {}
        for modus, plan in modi.items():
            if not modus_gueltig(modus):
                fehler.append("modus")
                continue
            plan_sauber, plan_fehler = pruefen(plan, streng=False)
            fehler += plan_fehler
            if not ist_leer(plan_sauber):
                je_modus[modus] = plan_sauber
        if je_modus:
            sauber["bosse"][slug] = je_modus
    fehler = list(dict.fromkeys(fehler))
    if streng and fehler:
        return leere_datei(), fehler
    return sauber, fehler


def _plan(inhalt: object, fehler: list[str]) -> dict:
    r = regeln()
    sauber = leer()
    if not isinstance(inhalt, dict):
        fehler.append("plan")
        return sauber
    try:
        roh = len(json_text(inhalt).encode("utf8"))
    except (TypeError, ValueError, RecursionError):
        fehler.append("plan")
        return sauber
    if roh > r["inhalt_max_kb"] * 1024:
        fehler.append("inhalt_max_kb")
        return sauber
    if inhalt.get("format") != r["format"]:
        fehler.append("format")
    if any(k not in ("format", "marker", "notizen", "zeichnungen") for k in inhalt):
        fehler.append("feld")
    sauber["marker"] = _liste(inhalt.get("marker", []), "marker_max", _marker, fehler)
    sauber["notizen"] = _liste(inhalt.get("notizen", []), "notizen_max", _notiz, fehler)
    sauber["zeichnungen"] = _liste(
        inhalt.get("zeichnungen", []), "zeichnungen_max", _zeichnung, fehler
    )
    # Erst normalisiert ist die Groesse echt: aus 1 wird 1.0, und so wird gespeichert.
    if groesse(sauber) > r["inhalt_max_kb"] * 1024:
        fehler.append("inhalt_max_kb")
        return leer()
    return sauber


def _liste(wert: object, grenze: str, eintrag, fehler: list[str]) -> list[dict]:
    """Gueltige Eintraege bis zur Grenze; doppelte ids zaehlen nur einmal."""
    if not isinstance(wert, list):
        fehler.append("liste")
        return []
    maximal = regeln()[grenze]
    if len(wert) > maximal:
        fehler.append(grenze)
    sauber, ids = [], set()
    for roh in wert:
        teil = eintrag(roh, fehler)
        if teil is None:
            continue
        if teil["id"] in ids:
            fehler.append("doppelt")
            continue
        if len(sauber) < maximal:
            ids.add(teil["id"])
            sauber.append(teil)
    return sauber


def _marker(wert: object, fehler: list[str]) -> dict | None:
    r = regeln()
    if not isinstance(wert, dict):
        fehler.append("marker")
        return None
    if any(k not in MARKER_FELDER for k in wert):
        fehler.append("feld")
    if not id_gueltig(wert.get("id")):
        fehler.append("id")
        return None
    if wert.get("zeichen") not in r["zeichen"]:
        fehler.append("zeichen")
        return None
    ort = _ort(wert.get("ort"))
    if ort is None:
        fehler.append("ort")
        return None
    text = _text(wert.get("text", ""), r["marker_text_max"], leer_erlaubt=True)
    # Eine Beschriftung auf der Karte hat genau eine Zeile.
    if text is None or "\n" in text:
        fehler.append("marker_text_max")
        return None
    schritt = wert.get("schritt")
    if schritt is not None and not id_gueltig(schritt):
        fehler.append("schritt")
        return None
    nr = wert.get("nr")
    if nr is not None and (
        isinstance(nr, bool) or not isinstance(nr, int) or not 1 <= nr <= r["nr_max"]
    ):
        fehler.append("nr")
        return None
    anker = wert.get("anker")
    if anker is not None:
        anker = _szene(anker)
        # Ein Marker gilt entweder in einem Schritt der Ablauf-Karte oder in einer Szene.
        if anker is None or schritt is not None:
            fehler.append("anker")
            return None
    return {
        "id": wert["id"],
        "zeichen": wert["zeichen"],
        "ort": ort,
        "text": text,
        "schritt": schritt,
        "nr": nr,
        "anker": anker,
    }


def _zeichnung(wert: object, fehler: list[str]) -> dict | None:
    r = regeln()
    if not isinstance(wert, dict):
        fehler.append("zeichnung")
        return None
    if any(k not in ZEICHNUNG_FELDER for k in wert):
        fehler.append("feld")
    if not id_gueltig(wert.get("id")):
        fehler.append("id")
        return None
    if wert.get("art") not in r["zeichnung_arten"]:
        fehler.append("art")
        return None
    if wert.get("farbe") not in r["farben"]:
        fehler.append("farbe")
        return None
    punkte = punkte_pruefen(wert.get("punkte"), wert["art"])
    if punkte is None:
        fehler.append("punkte")
        return None
    anker = _szene(wert.get("anker"))
    if anker is None:
        fehler.append("anker")
        return None
    return {
        "id": wert["id"],
        "art": wert["art"],
        "farbe": wert["farbe"],
        "punkte": punkte,
        "anker": anker,
    }


def _notiz(wert: object, fehler: list[str]) -> dict | None:
    r = regeln()
    if not isinstance(wert, dict):
        fehler.append("notiz")
        return None
    if any(k not in NOTIZ_FELDER for k in wert):
        fehler.append("feld")
    if not id_gueltig(wert.get("id")):
        fehler.append("id")
        return None
    anker = _anker(wert.get("anker"))
    if anker is None:
        fehler.append("anker")
        return None
    text = _text(wert.get("text"), r["notiz_max"], leer_erlaubt=False)
    if text is None:
        fehler.append("notiz_max")
        return None
    return {"id": wert["id"], "anker": anker, "text": text}


def id_gueltig(wert: object) -> bool:
    """Ob `wert` eine id von Marker, Notiz, Schritt oder Rolle ist (`id_muster`)."""
    return isinstance(wert, str) and re.fullmatch(regeln()["id_muster"], wert) is not None


def mechanik_pruefen(ort: dict) -> dict | None:
    """Mechanik, Variante und Szenenschritt eines Orts beim Mitschauen, alle als id oder null; ohne
    Mechanik leeres dict, bei falscher Form None.
    """
    werte = {k: ort.get(k) for k in MECHANIK_FELDER}
    if werte["eintrag"] is None:
        return {} if all(w is None for w in werte.values()) else None
    return werte if all(w is None or id_gueltig(w) for w in werte.values()) else None


def _anker(wert: object) -> dict | None:
    r = regeln()
    if not isinstance(wert, dict) or set(wert) != {"art", "id"}:
        return None
    art, kennung = wert["art"], wert["id"]
    if art not in r["anker_arten"]:
        return None
    # Mechaniken heissen im Guide oft wie in Elite Insights ("Sword.C", "CC.G End"); nur
    # Schritte und Rollen haben immer Guide-ids.
    if art in ("mechanik", "ei_name"):
        kennung = _text(kennung, r["anker_id_max"], leer_erlaubt=False)
        if kennung is None or "\n" in kennung:
            return None
    elif not id_gueltig(kennung) or (art == "boss" and kennung != "boss"):
        return None
    return {"art": art, "id": kennung}


def _szene(wert: object) -> dict | None:
    """Anker einer Szene `{eintrag, variante}`; `variante` None heisst alle Varianten."""
    if not isinstance(wert, dict) or set(wert) != {"eintrag", "variante"}:
        return None
    eintrag, variante = wert["eintrag"], wert["variante"]
    if not id_gueltig(eintrag) or (variante is not None and not id_gueltig(variante)):
        return None
    return {"eintrag": eintrag, "variante": variante}


def punkte_pruefen(wert: object, art: str) -> list[list[float]] | None:
    """2 bis `punkte_max` Punkte, beim Kreis genau 2 (Mitte, Randpunkt)."""
    if not isinstance(wert, list):
        return None
    if not 2 <= len(wert) <= regeln()["punkte_max"] or (art == "kreis" and len(wert) != 2):
        return None
    punkte = [_ort(p) for p in wert]
    return None if any(p is None for p in punkte) else punkte


def _ort(wert: object) -> list[float] | None:
    """[x, y] als endliche Zahlen innerhalb von `welt_max`, auf 0,1 gerundet; bool zaehlt nicht.

    Bei Ganzzahlen kommt die Grenze vor `float`, sonst wirft 10**400 einen OverflowError.
    """
    if not isinstance(wert, list) or len(wert) != 2:
        return None
    grenze = regeln()["welt_max"]
    ort = []
    for v in wert:
        if isinstance(v, bool) or not isinstance(v, int | float):
            return None
        if isinstance(v, int) and abs(v) > grenze:
            return None
        v = float(v)
        if not math.isfinite(v) or abs(v) > grenze:
            return None
        # + 0.0 macht aus -0.0 eine 0.0: gleiche Formen brauchen gleiche Fingerabdruecke.
        ort.append(round(v, 1) + 0.0)
    return ort


def _text(wert: object, maximal: int, leer_erlaubt: bool) -> str | None:
    """Normalisierter Text (NFC, ohne Steuerzeichen ausser Zeilenumbruch, ohne Rand) oder None.

    Spitze Klammern bleiben erlaubt ("<3", "-> links"): die Seite setzt jeden Text nur als Text ein.
    """
    if not isinstance(wert, str):
        return None
    text = unicodedata.normalize("NFC", wert)
    text = "".join(z for z in text if z == "\n" or unicodedata.category(z)[0] != "C").strip()
    if (not text and not leer_erlaubt) or len(text) > maximal:
        return None
    return text

"""Mechanik-Liste und Szenen eines Guides aufloesen. Ein Guide mit `mechanik_liste` bekommt in der
Ansicht die Teile `eintraege`, `ablauf`, `rueck` (alte Rollen, Schritte, Karten -> Eintrag) und
`ohne_szene`.

Python rechnet alles, JS interpoliert nur linear. Die `zeitachse` bildet Szenenzeit `t` (ms) auf
Kampfzeit ab. Guide-Dateien sind fremde Eingabe: falsche Typen brechen nichts ab.
"""

from __future__ import annotations

import math
import re
from itertools import pairwise

from raidkompass import guide_ansicht, guide_zoom, sprache
from raidkompass.guide_ansicht import _feld, _liste, _zahl, text
from raidkompass.kampf import MODI

# Flaechen-Arten der Szene, die die Engine unter anderem Namen zeichnet (sonst gleicher Name).
ENGINE_ART = {"welle": "ring", "giftboden": "kreis", "marke": "objekt", "rechteck": "bodenfeld"}
# Flaechen von einem Anfang (ort oder an) bis zu einem Ende (Ort nach oder Akteur zu).
LINIEN = ("strahl", "faden", "pfeil")
# Flaechen, die sich mit `dreht` drehen koennen.
DREHBAR = ("kegel", "strahl", "geschosse")
# Felder der Szene, die die Engine nicht kennt (sie bleiben am Teil, nicht am Engine-Objekt).
NUR_SZENE = (
    "id",
    "weg",
    "zeige_weg",
    "nur_in",
    "von",
    "bis",
    "an",
    "blick",
    "beleg",
    "quelle",
    "breakbar",
    "laeuft",
    "zu",
    "zielweg",
)
WEG_ARTEN = ("lauf", "sprung", "flug", "stoss", "sturz")
NACHKOMMA = 1


# ------------------------------------------------------------------ Uhr


class Uhr:
    """Abbildung Szenenzeit -> Kampfzeit aus `zeitachse` (`start`, `raffung`, `spruenge`)."""

    def __init__(self, film: dict) -> None:
        achse = _objekt(_feld(film, "zeitachse"))
        self.dauer = _ganz_oder(_feld(film, "dauer"), 0)
        start = _ganz_oder(_feld(achse, "start"), 0)
        raffung = [r for r in _liste(_feld(achse, "raffung")) if _abschnitt(r)]
        spruenge = {
            int(s["bei"]): int(s["ms"])
            for s in _liste(_feld(achse, "spruenge"))
            if _zahl(_feld(s, "bei")) is not None and _zahl(_feld(s, "ms"), 0) is not None
        }
        marken = {0, self.dauer, *spruenge}
        marken |= {int(r[f]) for r in raffung for f in ("von", "bis")}
        self.punkte: list[list[float]] = []
        kampf = start
        letzte = 0
        for t in sorted(m for m in marken if 0 <= m <= self.dauer):
            kampf += (t - letzte) * _faktor(raffung, letzte, t)
            self.punkte.append([t, kampf])
            if t in spruenge:
                kampf += spruenge[t]
                self.punkte.append([t, kampf])
            letzte = t

    def kampf(self, t: float) -> float:
        """Kampfzeit (ms) bei Szenenzeit t; an einem Sprung gilt schon der Wert danach."""
        for (t0, k0), (t1, k1) in zip(self.punkte, self.punkte[1:], strict=False):
            if t0 <= t < t1:
                return k0 + (t - t0) * (k1 - k0) / (t1 - t0)
        return self.punkte[-1][1] if t >= self.punkte[-1][0] else self.punkte[0][1]

    def szene(self, kampf: float) -> float | None:
        """Szenenzeit (ganze ms), zu der die Kampfzeit erreicht ist; liegt sie in einem Sprung,
        dessen t; None, wenn sie hinter dem Ende der Szene liegt."""
        if kampf <= self.punkte[0][1]:
            return self.punkte[0][0]
        for (t0, k0), (t1, k1) in zip(self.punkte, self.punkte[1:], strict=False):
            if k0 <= kampf <= k1:
                return t0 if t1 == t0 else round(t0 + (kampf - k0) * (t1 - t0) / (k1 - k0))
        return None


def _objekt(wert) -> dict:
    """Objekt aus fremden Daten, sonst ein leeres."""
    return wert if isinstance(wert, dict) else {}


def _ganz_oder(wert, ersatz: int) -> int:
    zahl = _zahl(wert, 0)
    return int(zahl) if zahl is not None else ersatz


def _abschnitt(r) -> bool:
    von, bis, faktor = (
        _zahl(_feld(r, "von"), 0),
        _zahl(_feld(r, "bis"), 0),
        _zahl(_feld(r, "faktor"), 0),
    )
    # Faktor unter 1 ist Zeitlupe; 0 haelte die Kampfzeit an.
    return None not in (von, bis, faktor) and von < bis and faktor > 0


def _faktor(raffung: list, von: float, bis: float) -> float:
    """Raffung des Abschnitts [von, bis] (liegt ganz in einer Raffung oder in keiner)."""
    mitte = (von + bis) / 2
    return next((r["faktor"] for r in raffung if r["von"] <= mitte < r["bis"]), 1)


def _verlauf(uhr: Uhr, von: float, ende: float | None, dauer_kampf: float, a: float, b: float):
    """Schluesselbilder [[t, wert]] fuer einen Wert, der ab Szenenzeit `von` in `dauer_kampf` ms
    Kampfzeit linear von a nach b geht. Endet er in einem Zeitsprung, steht der Wert vor dem
    Sprung als eigenes Bild.
    """
    k0 = uhr.kampf(von)
    fertig = uhr.szene(k0 + dauer_kampf)
    schluss = min(x for x in (fertig, ende, uhr.dauer) if x is not None)
    nach_sprung = uhr.kampf(schluss)

    def wert(k: float) -> float:
        return round(a + (b - a) * min(1.0, max(0.0, (k - k0) / dauer_kampf)), NACHKOMMA)

    bilder = [[von, wert(k0)]]
    bilder += [
        [t, wert(k)]
        for t, k in uhr.punkte
        if von < t < schluss or (von < t == schluss and k < nach_sprung)
    ]
    bilder.append([schluss, wert(nach_sprung) if schluss != fertig else b])
    return bilder


def _pulse(uhr: Uhr, von: float, bis: float, takt: float, dauer_kampf: float, a: float, b: float):
    """Wie `_verlauf`, aber je `takt` ms Kampfzeit von vorn (wiederholte Welle): am Taktende ein
    Sprung zurueck auf a, 1 ms lang. Der letzte Takt endet mit der Flaeche; ein Takt ganz in
    einem Zeitsprung faellt weg.
    """
    k0, k1 = uhr.kampf(von), uhr.kampf(bis)
    bilder = []
    for n in range(math.ceil((k1 - k0) / takt)):
        start, naechster = uhr.szene(k0 + n * takt), uhr.szene(k0 + (n + 1) * takt)
        ende = bis if naechster is None else min(bis, naechster)
        if start >= ende:
            continue
        stueck = _verlauf(uhr, start, ende, dauer_kampf, a, b)
        if ende < bis:
            for bild in stueck:
                bild[0] = min(bild[0], ende - 1)
            if stueck[-1][0] < ende - 1:
                stueck.append([ende - 1, stueck[-1][1]])
        bilder += stueck
    return bilder


# ------------------------------------------------------------------ Teile


def position(weg: list, t: float) -> tuple[float, float] | None:
    """Lage eines aufgeloesten Wegs [{t, x, y, art}] zur Zeit t, wie `SzeneZeit.zustand` in JS:
    linear zwischen den Bildern, `sprung` haelt bis zum Zielbild und springt dann.

    Nur fuer die Pruefregeln; ein Kreuztest haelt beide gleich.
    """
    if not weg:
        return None
    if t <= weg[0]["t"]:
        return weg[0]["x"], weg[0]["y"]
    for a, b in zip(weg, weg[1:], strict=False):
        if a["t"] <= t < b["t"]:
            if b["art"] == "sprung":
                return a["x"], a["y"]
            anteil = (t - a["t"]) / (b["t"] - a["t"])
            return a["x"] + anteil * (b["x"] - a["x"]), a["y"] + anteil * (b["y"] - a["y"])
    return weg[-1]["x"], weg[-1]["y"]


def _weg(welt: guide_ansicht.Welt, roh, traeger: dict | None = None) -> list[dict]:
    """Wegpunkte mit Weltlage; unbekannte Orte fallen weg. Ein Punkt `an` liegt am Akteur
    (`traeger`); zwischen zwei Punkten am selben Akteur folgt der Weg dessen Wegpunkten und
    springt mit.
    """
    aus, vorher = [], None
    for p in _liste(roh):
        t = _zahl(_feld(p, "t"), 0)
        an = _feld(p, "an") if isinstance(_feld(p, "an"), str) else None
        traeger_weg = (traeger or {}).get(an) or []
        mit_art = None
        if an and t is not None and traeger_weg:
            if vorher and vorher[0] == an:
                aus += [dict(w) for w in traeger_weg if vorher[1] < w["t"] < t]
                mit_art = next((w["art"] for w in traeger_weg if w["t"] == t), None)
            lage = position(traeger_weg, t)
        else:
            treffer = welt.ort(_feld(p, "ort")) if isinstance(_feld(p, "ort"), str) else None
            lage = tuple(treffer[0]) if treffer else None
        if lage and t is not None:
            art = _feld(p, "art") if _feld(p, "art") in WEG_ARTEN else mit_art or "lauf"
            punkt = {"t": t, "x": lage[0], "y": lage[1], "art": art}
            if _feld(p, "superspeed") is True:
                punkt["superspeed"] = True
            aus.append(punkt)
        vorher = (an, t) if an else None
    return aus


def linien_ende(start, ziel, laenge=None) -> tuple:
    """Ende einer Linie zum Ziel; mit `laenge` (Strahl fester Laenge) zeigt sie nur in dessen
    Richtung. Wie `SzeneZeit.zustand` in JS."""
    abstand = math.dist(start, ziel)
    if not laenge or abstand < 1e-6:
        return tuple(ziel)
    s = laenge / abstand
    return tuple(round(a + (b - a) * s, NACHKOMMA) for a, b in zip(start, ziel, strict=True))


def _laenge(roh: dict, mechaniken: dict):
    """Feste Laenge eines Strahls: an der Flaeche, sonst an ihrer Karte."""
    karte = _objekt(mechaniken.get(text(roh.get("mechanik"))[:160]))
    return roh.get("laenge", karte.get("laenge"))


def _engine(roh: dict, art: str, ort) -> dict:
    """Engine-Objekt eines Teils: Felder ohne die nur fuer die Szene, Art und erster Ort."""
    objekt = {k: v for k, v in roh.items() if k not in NUR_SZENE}
    objekt["art"] = art
    if ort is not None:
        objekt["ort"] = ort
    return objekt


def _breakbar(uhr: Uhr, roh) -> dict | None:
    """Breakbar eines Akteurs: von `von` bis `bis` sichtbar, die Fuellung leert sich in dieser Zeit
    (Kampfzeit) von 1 auf `ende` (Standard 0, gebrochen)."""
    von, bis = _zahl(_feld(roh, "von"), 0), _zahl(_feld(roh, "bis"), 0)
    if von is None or bis is None or bis <= von:
        return None
    ende = _zahl(_feld(roh, "ende"), 0, 1) or 0
    dauer = uhr.kampf(bis) - uhr.kampf(von)
    return {"von": von, "bis": bis, "fuellung": _verlauf(uhr, von, bis, dauer, 1, ende)}


def _blick_angabe(welt, wert, t: float, akteure=()) -> dict | None:
    """Ein Eintrag der Blickrichtung ab Szenenzeit t: Grad, Akteur (`zu`) oder Ort. Akteur-Namen
    gehen vor Ort-Namen (Slothasor "slublings" hiess beides); unbekannte Namen fallen weg.
    """
    grad = _zahl(wert, -720, 720)
    if grad is not None:
        return {"t": t, "richtung": grad}
    if not isinstance(wert, str) or not wert:
        return None
    if wert in akteure or wert not in welt.orte:
        return {"t": t, "zu": wert}
    treffer = welt.ort(wert)
    return {"t": t, "x": treffer[0][0], "y": treffer[0][1]} if treffer else None


def _blick(welt, roh: dict, weg: list, akteure=()) -> list[dict]:
    """Blickrichtung eines Akteurs als Eintraege ab ihrer Zeit: `blick` am Akteur gilt ab dem
    ersten Wegpunkt, `blick` an einem Wegpunkt ab dessen Zeit; `akteure`: Ids der Szene."""
    start = weg[0]["t"] if weg else 0
    roh_weg = [p for p in _liste(_feld(roh, "weg")) if isinstance(p, dict)]
    angaben = [(start, roh.get("blick"))] + [
        (_zahl(p.get("t"), 0), p.get("blick")) for p in roh_weg
    ]
    aus = [
        _blick_angabe(welt, w, t, akteure) for t, w in angaben if w is not None and t is not None
    ]
    return sorted((x for x in aus if x), key=lambda x: x["t"])


def _akteur(welt, mechaniken, uhr: Uhr, roh: dict, traeger: dict | None = None) -> dict:
    """Aufgeloester Akteur; `traeger` (Wege je Id) fuer Wegpunkte `an` (getragene Teile)."""
    weg = _weg(welt, _feld(roh, "weg"), traeger)
    blick = _blick(welt, roh, weg, traeger or ())
    ort = {"x": weg[0]["x"], "y": weg[0]["y"]} if weg else None
    objekt = guide_ansicht.objekt_aufloesen(
        welt, _engine(roh, text(roh.get("art")), ort), mechaniken
    )
    breakbar = _breakbar(uhr, roh.get("breakbar"))
    if breakbar:
        objekt["breakbar"] = True
    if any(w["art"] == "stoss" for w in weg):
        objekt["stoss"] = True
    if blick:
        # Die Engine zeichnet den Blickpfeil nach Osten, der Player dreht ihn je Bild.
        objekt["blick"] = 0
    return {
        "id": text(roh.get("id")),
        "art": text(roh.get("art")),
        "objekt": objekt,
        "zeige_weg": roh.get("zeige_weg") is True,
        "beispiel": roh.get("beispiel") is True,
        "nur_in": _liste(roh.get("nur_in")),
        "weg": weg,
        "von": _zahl(roh.get("von"), 0),
        "bis": _bis(roh.get("bis")),
        "breakbar": breakbar,
        "blick": blick,
    }


def _bis(wert):
    """`bis` eines Akteurs: Zeit, oder je Variante {id: Zeit} (Keep Construct: die weisse Kugel
    faengt Du nur in einer Variante)."""
    if isinstance(wert, dict):
        return {k: v for k, v in wert.items() if _zahl(v, 0) is not None} or None
    return _zahl(wert, 0)


def akteur_da(akteur: dict, t: float, variante: str | None = None) -> bool:
    """Ist der aufgeloeste Akteur zur Szenenzeit t zu sehen: ab dem ersten Wegpunkt und `von`,
    vor `bis` (wie `SzeneZeit.zustand` in JS)? `bis` je Variante gilt nur in dieser Variante."""
    weg, von, bis = akteur["weg"], akteur.get("von"), akteur.get("bis")
    if isinstance(bis, dict):
        bis = bis.get(variante)
    return bool(weg) and t >= weg[0]["t"] and (von is None or t >= von) and (bis is None or t < bis)


def _flaeche(welt, mechaniken, uhr: Uhr, akteure: dict, roh: dict, welle_innen=None) -> dict:
    """Flaeche mit Lage, Sichtbarkeit und Schluesselbildern (Ableitungen). Eine Welle
    ohne `r_innen` ist ein Band am Rand: Innenradius `welle_innen` mal r (guide_regeln szene)."""
    karte = _objekt(mechaniken.get(text(roh.get("mechanik"))[:160]))
    zeit = _objekt(_feld(karte, "zeit"))
    von = _zahl(roh.get("von"), 0) or 0
    an = text(roh.get("an")) or None
    weg = akteure.get(an, {}).get("weg", []) if an else []
    if an:
        lage = position(weg, von)
    else:
        treffer = welt.ort(roh.get("ort")) if isinstance(roh.get("ort"), str) else None
        lage = tuple(treffer[0]) if treffer else None
    ort = {"x": lage[0], "y": lage[1]} if lage else None
    art = text(roh.get("art"))
    engine = _engine(roh, ENGINE_ART.get(art, art), ort)
    zu = text(roh.get("zu")) or None
    zielweg = _weg(welt, roh.get("zielweg"), {i: a["weg"] for i, a in akteure.items()})
    if art in LINIEN:
        # Die Engine zeichnet eine Linie ab `von` (Ort) bis `nach`; `von` der Szene ist eine Zeit.
        # Mit `zu` liegt das Ende zuerst am Akteur bei Beginn, der Player zieht es dann mit.
        engine["von"] = ort
        ende = position(akteure[zu]["weg"] if zu in akteure else zielweg, von)
        if ende and ort:
            ende = linien_ende((ort["x"], ort["y"]), ende, _zahl(_laenge(roh, mechaniken), 0))
            engine["nach"] = {"x": ende[0], "y": ende[1]}
    ziel = None
    if art == "rechteck":
        # `nach` eines Rechtecks ist sein Wanderziel, kein Linienende: die Engine bekommt es nicht.
        treffer = welt.ort(engine.pop("nach", None)) if isinstance(roh.get("nach"), str) else None
        ziel = tuple(treffer[0]) if treffer else None
    objekt = guide_ansicht.objekt_aufloesen(welt, engine, mechaniken)
    r = _zahl(objekt.get("r"), 0)
    if art == "marke" and an in akteure:
        # Kopfzeichen stehen ueber der Figur ihres Traegers: die Engine braucht dessen Gestalt.
        figur = akteure[an]["objekt"]
        objekt["traeger"] = {k: figur[k] for k in ("art", "groesse", "silhouette") if k in figur}
        if "marke" in figur:
            objekt["traeger"]["marke"] = True
    if art == "welle" and welle_innen and r and "r_innen" not in objekt:
        objekt["r_innen"] = round(r * welle_innen, 1)
    richtung = _richtung(roh, lage, akteure, von)
    if richtung is None and art == "rechteck" and lage and ziel and ziel != lage:
        richtung = round(math.degrees(math.atan2(ziel[1] - lage[1], ziel[0] - lage[0])), NACHKOMMA)
    if richtung is None and art in ("geschosse", "rechteck"):
        richtung = 0
    if richtung is not None:
        objekt["richtung"] = richtung
    lebt = _zahl(zeit.get("lebt"), 1)
    bis = _zahl(roh.get("bis"), 0)
    if bis is None and lebt is not None:
        bis = uhr.szene(uhr.kampf(von) + lebt)
    weg = None
    if art == "rechteck" and lage and not an:
        objekt["punkte"] = rechteck_ecken(lage, objekt.get("rechteck"), richtung)
        if ziel and bis is not None:
            weg = [{"t": von, "x": lage[0], "y": lage[1], "art": "lauf"}]
            weg.append({"t": bis, "x": ziel[0], "y": ziel[1], "art": "lauf"})
            # Laufpfeil der Engine: zeigt im Standbild, wohin das Rechteck wandert (Abnahme 1).
            dx, dy = ziel[0] - lage[0], ziel[1] - lage[1]
            if dx or dy:
                objekt["laufrichtung"] = round(math.degrees(math.atan2(dy, dx)), NACHKOMMA)
    nachwachsen = _zahl(zeit.get("nachwachsen"), 1)
    wieder = None
    if nachwachsen is not None and _zahl(roh.get("bis"), 0) is not None:
        wieder = uhr.szene(uhr.kampf(bis) + nachwachsen)
    r0, r1 = _zahl(objekt.get("r"), 0), _zahl(objekt.get("r_ende"), 0)
    waechst = _zahl(zeit.get("waechst"), 1)
    # takt ohne Drehung: die Flaeche beginnt je Takt neu (Wachsen, Laden, Leeren von vorn), ohne
    # eigenes Ende bis zum Ende der Szene.
    puls = _zahl(objekt.get("takt"), 50, 60000) if art not in DREHBAR else None

    def verlauf(dauer: float, a: float, b: float) -> list:
        if puls:
            return _pulse(uhr, von, uhr.dauer if bis is None else bis, puls, dauer, a, b)
        return _verlauf(uhr, von, bis, dauer, a, b)

    if art == "geschosse":
        # Geschosse fliegen von `von` bis `bis` gleichmaessig vom Abstand r (ohne: 0) bis r_ende.
        start = r0 or 0
        flug = None if bis is None or r1 is None else uhr.kampf(bis) - uhr.kampf(von)
        radius = _verlauf(uhr, von, bis, flug, start, r1) if flug else [[von, start]]
    elif r0 is None:
        radius = None
    elif r1 is not None and waechst is not None:
        radius = verlauf(waechst, r0, r1)
    elif r1 is not None and art == "welle" and bis is not None:
        # Eine Welle ohne Wachstumszeit der Karte laeuft ueber ihre ganze Dauer bis r_ende; vorher
        # blieb sie bei r stehen (Decima-Druckwelle dicht um den Boss).
        radius = verlauf(uhr.kampf(bis) - uhr.kampf(von), r0, r1)
    else:
        radius = [[von, r0]]
    leert = _zahl(zeit.get("leert"), 1)
    if leert:
        objekt["fuellung"] = "laedt"
    laedt = _zahl(zeit.get("laedt"), 1)
    if art == "strahl":
        # Ein laufender Strahl fuellt sich von `ort` bis `nach` (Fuellung 0 bis 1 wie beim Laden).
        laedt = _zahl(roh.get("laeuft"), 1) or _zahl(zeit.get("laeuft"), 1) or laedt
    if _wachsen_ohne_bild(objekt, radius, leert or laedt):
        # Ohne Wachsen im Bild sagt die Legende nicht "Waechst" und keine Endlinie steht da (z. B.
        # Gorseval Kugeln, Sabir Sturmwand ohne zeit.waechst an der Karte; `szene_pruefen` meldet
        # das).
        objekt = {k: v for k, v in objekt.items() if k != "verhalten"}
    return {
        "id": text(roh.get("id")),
        "art": art,
        "objekt": objekt,
        "x": lage[0] if lage and not an else None,
        "y": lage[1] if lage and not an else None,
        "an": an,
        "zu": zu,
        **({"zielweg": zielweg} if zielweg else {}),
        "von": von,
        "bis": bis,
        "wieder": wieder,
        "r": radius,
        "fuellung": verlauf(leert, 1, 0) if leert else verlauf(laedt, 0, 1) if laedt else None,
        "richtung": richtung,
        "drehung": _drehung(uhr, von, bis, objekt) if art in DREHBAR else None,
        "weg": weg,
        "nur_in": _liste(roh.get("nur_in")),
        "reisst": None,
    }


def _wachsen_ohne_bild(objekt: dict, radius: list | None, fuellt: float | None) -> bool:
    """Verhalten waechst/schrumpft, aber in der Szene aendern sich weder Radius noch Fuellung."""
    art = _objekt(objekt.get("verhalten")).get("art")
    return art in ("waechst", "schrumpft") and not fuellt and len({r for _, r in radius or []}) < 2


def _riss(flaeche: dict, roh: dict, riss: dict) -> dict:
    """Ein Faden mit `reisst_bei` (Szenenzeit) reisst dort sichtbar: der Player laesst die Mitte
    (`luecke`, Anteil der Laenge) weg, `nachlauf` ms spaeter ist er weg (Dhuum, Abnahme E-H)."""
    bei = _zahl(roh.get("reisst_bei"), 0)
    if bei is None or flaeche["art"] != "faden":
        return flaeche
    ende = bei + (_zahl(riss.get("nachlauf"), 0) or 0)
    bis = min(flaeche["bis"], ende) if flaeche["bis"] else ende
    luecke = _zahl(riss.get("luecke"), 0, 1) or 0
    return {**flaeche, "reisst": {"bei": bei, "luecke": luecke}, "bis": bis}


def rechteck_ecken(mitte, masse, grad: float) -> list | None:
    """Ecken eines Rechtecks [Laenge, Breite] um `mitte`, die Laenge zeigt in `grad` (Welt)."""
    if not (isinstance(masse, list) and len(masse) == 2 and all(_zahl(m, 0) for m in masse)):
        return None
    w = math.radians(grad)
    ax, ay = math.cos(w) * masse[0] / 2, math.sin(w) * masse[0] / 2
    bx, by = -math.sin(w) * masse[1] / 2, math.cos(w) * masse[1] / 2
    return [
        [
            round(mitte[0] + sx * ax + sy * bx, NACHKOMMA),
            round(mitte[1] + sx * ay + sy * by, NACHKOMMA),
        ]
        for sx, sy in ((1, 1), (1, -1), (-1, -1), (-1, 1))
    ]


def _drehung(uhr: Uhr, von: float, bis: float | None, objekt: dict) -> list | None:
    """Drehung eines Kegels oder Strahls ab `von` als [[t, grad]] (Grad seit `von`): gleichmaessig
    mit `dreht` Grad je Sekunde Kampfzeit, mit `takt` in Stufen (je Takt ein Sprung, 1 ms lang).
    Ohne `dreht` None."""
    dreht, takt = _zahl(objekt.get("dreht"), -3600, 3600), _zahl(objekt.get("takt"), 50, 60000)
    if not dreht:
        return None
    ende = min(x for x in (bis, uhr.dauer) if x is not None)
    k0, k1 = uhr.kampf(von), uhr.kampf(ende)
    if k1 <= k0:
        return None
    if not takt:
        return _verlauf(uhr, von, ende, k1 - k0, 0, dreht * (k1 - k0) / 1000)
    bilder = [[von, 0]]
    for n in range(1, int((k1 - k0) // takt) + 1):
        t = uhr.szene(k0 + n * takt)
        if t is not None and t + 1 <= ende:
            schritt = round(dreht * takt / 1000, NACHKOMMA)
            bilder += [
                [t, round(schritt * (n - 1), NACHKOMMA)],
                [t + 1, round(schritt * n, NACHKOMMA)],
            ]
    return bilder


def _richtung(roh: dict, lage, akteure: dict, von: float) -> float | None:
    """Kegel: Richtung in Grad, fest oder zum Akteur `blick` bei Beginn (danach fest)."""
    fest = _zahl(roh.get("richtung"), -720, 720)
    if fest is not None:
        return fest
    ziel = akteure.get(text(roh.get("blick")))
    punkt = position(ziel["weg"], von) if ziel else None
    if lage is None or punkt is None or punkt == tuple(lage):
        return None
    return round(math.degrees(math.atan2(punkt[1] - lage[1], punkt[0] - lage[0])), NACHKOMMA)


def aktiv(flaeche: dict, t: float) -> bool:
    """Ist die aufgeloeste Flaeche zur Szenenzeit t zu sehen (`von` bis `bis`, ab `wieder` neu)?"""
    if t < flaeche["von"]:
        return False
    if flaeche["bis"] is None or t < flaeche["bis"]:
        return True
    return flaeche["wieder"] is not None and t >= flaeche["wieder"]


def _steht(weg: list, t: float) -> bool:
    """Steht der Akteur zur Zeit t: vor dem ersten oder nach dem letzten Wegpunkt, in einer Pause
    (zwei Punkte am selben Ort) oder vor einem Sprung (er haelt bis dahin)?"""
    for a, b in zip(weg, weg[1:], strict=False):
        if a["t"] <= t < b["t"]:
            return b["art"] == "sprung" or (a["x"], a["y"]) == (b["x"], b["y"])
    return True


def in_varianten(teil: dict, varianten: list) -> bool:
    """Gehoert das Teil zu einer der Varianten (None = Szene ohne Varianten)?"""
    nur = _liste(teil.get("nur_in"))
    return not nur or any(v is None or v in nur for v in varianten)


def reihen(flaechen: list) -> list[list[dict]]:
    """Flaechen je Reihe: die Wuerfe einer `wurf_takt`-Flaeche (`reihe`) zusammen, sonst jede fuer
    sich.

    Eine Reihe gilt als gezeigt, wenn eines ihrer Stuecke zu sehen ist (Standbild).
    """
    aus: dict[str, list] = {}
    for f in flaechen:
        aus.setdefault(f.get("reihe") or f["id"], []).append(f)
    return list(aus.values())


def standbild(t: int, bis: int, varianten: list, akteure: list, flaechen: list) -> int:
    """Zeit des Standbilds eines Schritts ohne eigenes `bild`: der fruehe Kandidat (Beginn, Mitte,
    Wegpunkte, Flaechenbeginne), der die meisten Flaechen des Schritts zeigt; am Schrittende
    waeren kurze schon vorbei.
    """
    flaechen = [f for f in flaechen if in_varianten(f, varianten)]
    du = [a["weg"] for a in akteure if a["art"] == "du" and in_varianten(a, varianten)]
    neu_flaechen = [f for f in flaechen if t <= f["von"] < bis and f["art"] != "marke"]
    neu, alle = reihen(neu_flaechen), reihen(flaechen)
    mitte = (t + bis) // 2
    kandidaten = {t, mitte, *(f["von"] for f in neu_flaechen)}
    kandidaten |= {p["t"] for weg in du for p in weg if t <= p["t"] < bis}

    def wert(x: float) -> tuple:
        vorbei = [any(f["bis"] is not None and f["bis"] <= x for f in r) for r in neu]
        gezeigt = [any(aktiv(f, x) for f in r) for r in neu]
        return (
            sum(gezeigt),
            sum(g or v for g, v in zip(gezeigt, vorbei, strict=True)),
            sum(any(aktiv(f, x) for f in r) for r in alle),
            all(_steht(weg, x) for weg in du),
        )

    beste = max(sorted(kandidaten), key=wert)
    return int(beste) if wert(beste)[2:] != (0, False) else mitte


def _schritte(roh: list, varianten: list[str], dauer: int, akteure: list, flaechen: list):
    """Schritte mit Ende (`bis`: naechster Schritt derselben Variante) und Standbild (`bild` aus
    den Daten, sonst `standbild`)."""
    schritte = [s for s in roh if isinstance(s, dict) and _zahl(s.get("t"), 0) is not None]

    def sichtbar(s: dict, v: str | None) -> bool:
        return v is None or not _liste(s.get("nur_in")) or v in s["nur_in"]

    aus = []
    for s in schritte:
        eigene = [v for v in (varianten or [None]) if sichtbar(s, v)]
        enden = [
            min([x["t"] for x in schritte if sichtbar(x, v) and x["t"] > s["t"]] + [dauer])
            for v in eigene
        ]
        bis = min(enden) if enden else dauer
        bild = _zahl(s.get("bild"), 0)
        if bild is None:
            bild = standbild(s["t"], bis, eigene or [None], akteure, flaechen)
        aus.append(
            {
                "id": text(s.get("id")),
                "t": s["t"],
                "bis": bis,
                "bild": bild,
                "ansage": text(s.get("ansage")),
                "text": text(s.get("text")),
                "befehl": text(s.get("befehl")),
                "nur_in": _liste(s.get("nur_in")),
            }
        )
    return aus


# ------------------------------------------------------------------ Szene


def szenen_arena(guide: dict, film: dict, uhr: Uhr, regeln: dict) -> dict | None:
    """Eigene Arena einer Szene oder None (dann gilt die des Guides): Teilkarte, Formen in ihrer
    Lage bei Szenenbeginn, ohne feste Objekte oder ohne Einschuebe. `schluessel` trennt das
    Gelaende im Browser-Cache von dem der Arena.
    """
    karte = text(_feld(film, "karte")) or None
    ohne = tuple(o for o in _liste(_feld(film, "ohne_objekte")) if isinstance(o, str))
    ohne_einschub = _feld(film, "ohne_einschub") is True
    roh = guide_ansicht._teilkarte(_feld(guide, "arena"), karte)
    bewegt = any(_feld(f, "lagen") for f in _liste(_feld(roh, "formen")))
    if not karte and not ohne and not ohne_einschub and not bewegt:
        return None
    beginn = _zahl(_objekt(_feld(film, "zeitachse")).get("lage"), 0)
    beginn = uhr.kampf(0) if beginn is None else beginn
    eigen = guide_ansicht.arena(guide, regeln, karte, beginn, ohne)
    if ohne_einschub:
        eigen["formen"] = [f for f in eigen["formen"] if f.get("art") != "einschub"]
    eigen["schluessel"] = (
        f"{karte or 'arena'}{'-ohne-einschub' if ohne_einschub else ''}@{round(beginn)}"
    )
    return eigen


def szene_aufloesen(guide: dict, film: dict, welt, mechaniken: dict, arena: dict, regeln: dict):
    """Szene eines Eintrags fertig fuer den Player (Vertrag 4.2). `arena` (eigene Arena der Szene,
    `szenen_arena`) ist null, wenn die des Guides gilt."""
    uhr = Uhr(film)
    eigene = szenen_arena(guide, film, uhr, regeln)
    roh_akteure = [a for a in _liste(_feld(film, "akteure")) if isinstance(a, dict)]
    akteure = [_akteur(welt, mechaniken, uhr, a) for a in roh_akteure]
    # Zweiter Durchgang fuer getragene Teile (Wegpunkte `an`): die Traeger-Wege stehen jetzt fest.
    traeger = {a["id"]: a["weg"] for a in akteure}
    akteure = [_akteur(welt, mechaniken, uhr, a, traeger) for a in roh_akteure]
    je_id = {a["id"]: a for a in akteure}
    welle_innen = _zahl(_objekt(regeln.get("szene")).get("welle_innen"), 0, 1)
    riss = _objekt(_objekt(regeln.get("szene")).get("faden_riss"))
    flaechen = []
    for f in _liste(_feld(film, "flaechen")):
        if isinstance(f, dict) and "wurf_takt" in f:
            flaechen += _wuerfe(welt, mechaniken, uhr, je_id, f)
        elif isinstance(f, dict):
            flaechen.append(_riss(_flaeche(welt, mechaniken, uhr, je_id, f, welle_innen), f, riss))
    _naehte(flaechen)
    varianten = [
        {"id": text(v.get("id")), "art": text(v.get("art")), "name": text(v.get("name"))}
        for v in _liste(_feld(film, "varianten"))
        if isinstance(v, dict)
    ]
    achse = _objekt(_feld(film, "zeitachse"))
    lupe = _objekt(_feld(film, "lupe"))
    treffer = welt.ort(lupe.get("ort")) if isinstance(lupe.get("ort"), str) else None
    return {
        "dauer": uhr.dauer,
        "arena": eigene,
        "ausschnitt": _ausschnitt(film, akteure, flaechen, eigene or arena, regeln),
        "uhr": uhr.punkte,
        # Ohne `zeitachse.start` ist die Kampfzeit nur die Szenenzeit ab 0:00 (auch mit raffung
        # allein): der Player zeigt sie nicht ("Kampfzeit 0:00" bei Slothasor Schlaf).
        "kampfzeit": _zahl(achse.get("start"), 0) is not None,
        # Kampfzeit, deren Form-Zustaende die ganze Szene zeigt (`zeitachse.zustand`), sonst None.
        "zustand_fest": _zahl(achse.get("zustand"), 0),
        "raffung": [r for r in _liste(_feld(achse, "raffung")) if _abschnitt(r)],
        "spruenge": _liste(_feld(achse, "spruenge")),
        "akteure": akteure,
        "flaechen": flaechen,
        "schritte": _schritte(
            _liste(_feld(film, "schritte")),
            [v["id"] for v in varianten],
            uhr.dauer,
            akteure,
            flaechen,
        ),
        "varianten": varianten,
        "lupe": {
            "x": treffer[0][0],
            "y": treffer[0][1],
            "r": _zahl(lupe.get("r"), 1),
            "von": _zahl(lupe.get("von"), 0),
            "bis": _zahl(lupe.get("bis"), 0),
        }
        if treffer
        else None,
        "belege": belege(guide, film, mechaniken),
    }


def _wuerfe(welt, mechaniken, uhr: Uhr, akteure: dict, roh: dict) -> list[dict]:
    """Geschosse aus einer wandernden Quelle: je `wurf_takt` ms Kampfzeit ein Wurf vom Ort der
    Quelle, als eigene Flaeche `<id>_<n>`, der `lebt` lang gerade nach aussen fliegt. Ein Flug
    ueber das Szenenende endet dort.
    """
    karte = _objekt(mechaniken.get(text(roh.get("mechanik"))[:160]))
    flug = _zahl(_objekt(karte.get("zeit")).get("lebt"), 1)
    takt = _zahl(roh.get("wurf_takt"), 50, 60000)
    von, bis = _zahl(roh.get("von"), 0) or 0, _zahl(roh.get("bis"), 0)
    r0 = _zahl(roh.get("r", karte.get("r")), 0) or 0
    r1 = _zahl(roh.get("r_ende", karte.get("r_ende")), 0)
    if not (flug and takt and bis and r1 is not None):
        return []
    dreht = _zahl(roh.get("dreht", karte.get("dreht")), -3600, 3600) or 0
    aus = []
    k0, n = uhr.kampf(von), 0
    while k0 + n * takt < uhr.kampf(bis):
        k = k0 + n * takt
        ende = uhr.szene(k + flug)
        wurf = {feld: wert for feld, wert in roh.items() if feld != "wurf_takt"}
        wurf.update(
            id=f"{text(roh.get('id'))}_{n + 1}",
            von=uhr.szene(k),
            bis=ende if ende is not None else uhr.dauer,
            richtung=round(((_zahl(roh.get("richtung")) or 0) + dreht * n * takt / 1000) % 360, 1),
            dreht=0,
        )
        if ende is None:
            anteil = (uhr.kampf(uhr.dauer) - k) / flug
            wurf["r_ende"] = round(r0 + (r1 - r0) * anteil, NACHKOMMA)
        f = _flaeche(welt, mechaniken, uhr, akteure, wurf)
        if f["an"] and f["objekt"].get("ort"):
            # Der Wurf startet am Ort der Quelle zu seiner Zeit und folgt ihr danach nicht.
            ort = [round(v, NACHKOMMA) for v in f["objekt"]["ort"]]
            f["x"], f["y"], f["an"], f["objekt"]["ort"] = ort[0], ort[1], None, ort
        f["reihe"] = text(roh.get("id"))
        aus.append(f)
        n += 1
    return aus


def _naehte(flaechen: list) -> None:
    """Feste Strahlen, bei denen das Ende des einen der Anfang des anderen ist, kennen sich als
    Nachbarn (`objekt.nachbarn`); der Player zeichnet dort keinen Rand, sonst zeigte ein Band aus
    Stuecken Naehte (Qadim-Teppich).
    """

    def gleich(o: dict) -> tuple:
        von, nach = o["von"], o["nach"]
        # Nur gerade weiter: an einer Ecke liesse ein offenes Ende eine Luecke.
        richtung = round(math.degrees(math.atan2(nach[1] - von[1], nach[0] - von[0])))
        return (*(o.get(k) for k in ("mechanik", "breite", "boden", "farbe")), richtung)

    def zugleich(a: dict, b: dict) -> bool:
        zeit = (b["bis"] is None or a["von"] < b["bis"]) and (
            a["bis"] is None or b["von"] < a["bis"]
        )
        getrennt = a["nur_in"] and b["nur_in"] and not set(a["nur_in"]) & set(b["nur_in"])
        return zeit and not getrennt

    stuecke = [
        f
        for f in flaechen
        if f["art"] == "strahl"
        and not f["an"]
        and not f["zu"]
        and "dreht" not in f["objekt"]
        and f["objekt"].get("von") is not None
        and f["objekt"].get("nach") is not None
    ]
    for a in stuecke:
        for b in stuecke:
            if (
                a is not b
                and a["objekt"].get("nach") == b["objekt"].get("von")
                and gleich(a["objekt"]) == gleich(b["objekt"])
                and zugleich(a, b)
            ):
                for f, ende, nachbar in ((a, "ende", b), (b, "anfang", a)):
                    ids = f["objekt"].setdefault("nachbarn", {}).setdefault(ende, [])
                    if nachbar["id"] not in ids:
                        ids.append(nachbar["id"])


def _ausschnitt(film: dict, akteure: list, flaechen: list, arena: dict, regeln: dict):
    """Gesetzter Ausschnitt, sonst die Zoom-Stufe um alle Wegpunkte und Flaechen (ohne Einschuebe,
    ohne Flaechen und Wuerfe an einem Akteur); ohne Zoom-Regeln oder bei ganzer Arena das
    Arena-Rechteck.
    """
    gesetzt = guide_ansicht._rechteck(_feld(film, "ausschnitt"))
    if gesetzt:
        return gesetzt
    lage = guide_zoom.Arena(arena)
    kaesten = [
        [p["x"], p["y"], p["x"], p["y"]]
        for a in akteure
        for p in a["weg"]
        if not lage.im_einschub([p["x"], p["y"]])
    ]
    # Wuerfe einer mitlaufenden Quelle zaehlen wie jede `an`-Flaeche nicht mit (Greer, Abnahme 1).
    mitlaufend = {
        text(f.get("id"))
        for f in _liste(_feld(film, "flaechen"))
        if isinstance(f, dict) and "wurf_takt" in f and "an" in f
    }
    for f in flaechen:
        if f.get("reihe") in mitlaufend:
            continue
        r = max((w for _, w in f["r"] or []), default=0)
        if f["x"] is not None and not lage.im_einschub([f["x"], f["y"]]):
            kaesten.append([f["x"] - r, f["y"] - r, f["x"] + r, f["y"] + r])
        if f["art"] == "rechteck" and f["objekt"].get("punkte"):
            # Ecken am Anfang und, wenn es wandert, am Ziel.
            ecken = f["objekt"]["punkte"]
            dx, dy = (
                (0, 0) if not f["weg"] else (f["weg"][-1]["x"] - f["x"], f["weg"][-1]["y"] - f["y"])
            )
            kaesten += [
                [x + v * dx, y + v * dy, x + v * dx, y + v * dy] for x, y in ecken for v in (0, 1)
            ]
        if f["art"] in LINIEN and f["objekt"].get("ausdehnung"):
            kaesten.append(f["objekt"]["ausdehnung"])
        if f["art"] in LINIEN and f.get("zielweg"):
            kaesten += _zielweg_kaesten(f, akteure)
        nach = f["objekt"].get("nach")
        if f["drehung"] and f["art"] == "strahl" and f["x"] is not None and isinstance(nach, list):
            # Ein drehender Strahl ueberstreicht den Kreis um seinen Anfang.
            r = math.dist((f["x"], f["y"]), nach)
            kaesten.append([f["x"] - r, f["y"] - r, f["x"] + r, f["y"] + r])
    inhalt = guide_zoom._rahmen(kaesten)
    skizze = _objekt(regeln.get("skizze"))
    if inhalt is None or "zoom" not in skizze:
        return lage.rechteck
    zoom = guide_zoom.Zoom(arena, skizze)
    return zoom.rahmen(inhalt, zoom.stufe(inhalt)) or lage.rechteck


def _zielweg_kaesten(f: dict, akteure: list) -> list[list[float]]:
    """Kaesten um das Ende einer Linie mit `zielweg`, solange sie zu sehen ist: an jedem Zielpunkt
    und dreimal dazwischen, weil ein Strahl auf einem Bogen schwenkt. Sonst zaehlte nur das Ende
    bei Beginn.
    """
    zielweg = f["zielweg"]
    ende = f["bis"] if f["bis"] is not None else zielweg[-1]["t"]
    stuetzen = sorted({f["von"], ende, *(p["t"] for p in zielweg if f["von"] < p["t"] < ende)})
    zeiten = [a + (b - a) * i / 4 for a, b in pairwise(stuetzen) for i in range(4)] + [ende]
    traeger = next((a["weg"] for a in akteure if a["id"] == f["an"]), None) if f["an"] else None
    rand = 0.0
    if f["art"] == "strahl":
        rand = (_zahl(f["objekt"].get("breite"), 1) or guide_ansicht.STRAHL_BREITE) / 2
    laenge = _zahl(f["objekt"].get("laenge"), 0)
    kaesten = []
    for t in zeiten:
        start = position(traeger, t) if traeger else (f["x"], f["y"])
        ziel = position(zielweg, t)
        if start is None or start[0] is None or ziel is None:
            continue
        x, y = linien_ende(start, ziel, laenge)
        kaesten.append([x - rand, y - rand, x + rand, y + rand])
    return kaesten


def belege(guide: dict, film: dict, mechaniken: dict) -> list[dict]:
    """Liste hinter dem Knopf "Quellen": {was, quelle, titel, art}; art ist
    `messung` (Log), `quelle` (Text, Bild, Code), `beispiel` (Empfehlung) oder `geschaetzt`."""
    quellen = _objekt(_feld(guide, "quellen"))
    orte = _objekt(_feld(_feld(guide, "arena"), "orte"))
    aus: list[dict] = []

    def neu(was: str, quelle, art: str | None = None) -> None:
        q = text(quelle)
        titel = text(_feld(quellen.get(q), "titel")) if isinstance(quellen, dict) else ""
        art = art or ("messung" if q.startswith("L") else "quelle" if q else "geschaetzt")
        eintrag = {"was": was, "quelle": q or None, "titel": titel, "art": art}
        if was and eintrag not in aus:
            aus.append(eintrag)

    karten = [
        text(f.get("mechanik")) for f in _liste(_feld(film, "flaechen")) if _feld(f, "mechanik")
    ]
    for name in dict.fromkeys(karten):
        karte = _objekt(mechaniken.get(name))
        if "r" in karte:
            ende = f" bis {text(karte['r_ende'])}" if "r_ende" in karte else ""
            neu(f"Größe {name}: {text(karte['r'])}{ende}", karte.get("quelle"))
        zeit = _feld(karte, "zeit")
        if isinstance(zeit, dict):
            neu(text(zeit.get("beleg")), zeit.get("quelle"))
    arena = guide_ansicht._teilkarte(_feld(guide, "arena"), _feld(film, "karte"))
    belegt = list(_liste(_feld(film, "flaechen")))
    for form in _liste(_feld(arena, "formen")):
        for teil in [form, *_liste(_feld(form, "kacheln"))]:
            belegt.extend(_liste(_feld(teil, "zustaende")))
    for akteur in _liste(_feld(film, "akteure")):
        belegt.extend(_liste(_feld(akteur, "anzeige")))
    for f in belegt:
        beleg = _feld(f, "beleg")
        if isinstance(beleg, dict):
            neu(text(beleg.get("satz")), beleg.get("quelle"))
    for a in _liste(_feld(film, "akteure")):
        if _feld(a, "beispiel") is True:
            neu(
                f"Beispielweg: {text(a.get('text')) or text(a.get('id'))}",
                a.get("quelle"),
                "beispiel",
            )
        for p in _liste(_feld(a, "weg")):
            name = text(_feld(p, "ort"))
            ort = orte.get(name) if isinstance(orte, dict) else None
            if isinstance(ort, dict):
                quelle = ort.get("quelle") if ort.get("quelle") != "geschaetzt" else None
                neu(f"Ort {name}", quelle, "beispiel" if ort.get("beispiel") is True else None)
    return aus


# ------------------------------------------------------------------ Liste, Ablauf, Rueckweg


def _sekunden(ms: float) -> str:
    s = ms / 1000
    return f"{s:g}" if s == int(s) else f"{s:.1f}".replace(".", sprache.t("einheit.dezimal"))


def _uhrzeit(ms: float) -> str:
    s = int(ms // 1000)
    return f"{s // 60}:{s % 60:02d}"


def wann(eintrag: dict, mechaniken: dict, schritte: dict) -> str:
    """Zeile "wann" der Liste: aus Karten-`zeit` ("ab 0:25, alle 25 s"), sonst aus dem HP-Text des
    ersten Schritts, sonst leer; in der Sprache der App. Bei 100 % oder 0:00 "von Anfang an";
    nennt der Name Prozente, bleibt sie leer.
    """
    if "%" in text(eintrag.get("name")):  # "Split bei 75 %": der Name sagt es schon
        return ""
    for name in _liste(eintrag.get("karten")):
        zeit = _objekt(_feld(mechaniken.get(text(name)), "zeit"))
        erstes, takt = _zahl(zeit.get("erstes"), 0), _zahl(zeit.get("takt"), 1)
        if erstes is not None and takt is None and erstes < 2000:
            return sprache.t("guide_szenen.wann_anfang")
        if erstes is not None and takt is not None:
            werte = {"zeit": _uhrzeit(erstes), "takt": _sekunden(takt)}
            return sprache.t("guide_szenen.wann_ab_alle", werte)
        if erstes is not None:
            return sprache.t("guide_szenen.wann_ab", {"zeit": _uhrzeit(erstes)})
    for sid in _liste(_feld(eintrag.get("zuordnung"), "schritte")):
        hp = text(_feld(schritte.get(text(sid)), "hp"))
        zahl = re.match(r"\s*(\d+(?:[.,]\d+)?)", hp) if "%" in hp else None
        uhr = re.match(r"\s*(\d+:\d\d)", hp)
        if (
            hp.startswith("Start ")
            or (uhr and uhr.group(1) == "0:00")
            or (zahl and zahl.group(1) == "100")
        ):
            return sprache.t("guide_szenen.wann_anfang")
        if uhr:  # Abschnitt nach Zeit statt Leben ("0:00 bis etwa 0:50")
            return sprache.t("guide_szenen.wann_ab", {"zeit": uhr.group(1)})
        if hp:
            return sprache.t("guide_szenen.wann_ab_hp", {"hp": zahl.group(1)}) if zahl else hp
    return ""


def _alt(eintrag: dict, schritte: dict) -> dict:
    """Standard {rolle, schritt} fuer Mitschauen und Spiegel: erste zugeordnete Rolle und erster
    Schritt, in dem die Aufgabe vorkommt."""
    zuordnung = _objekt(_feld(eintrag, "zuordnung"))
    rollen = _feld(zuordnung, "rollen")
    rolle = next(iter(rollen), None) if isinstance(rollen, dict) else None
    schritt = next(
        (text(s) for s in _liste(zuordnung.get("schritte")) if text(s) in schritte), None
    )
    return {"rolle": rolle, "schritt": schritt}


def liste_bauen(guide: dict, welt, mechaniken: dict, regeln: dict, arena: dict) -> dict | None:
    """Teil `mechanik_liste` der Ansicht (Vertrag 4.2) oder None, wenn der Guide keine Liste hat.
    `welt` und `mechaniken` wie in `guide_ansicht`, `arena` aufgeloest (`guide_ansicht.arena`)."""
    roh = _feld(guide, "mechanik_liste")
    if not isinstance(roh, list):
        return None
    schritte = {
        text(s.get("id")): s for s in _liste(_feld(guide, "schritte")) if isinstance(s, dict)
    }
    eintraege = []
    rueck: dict = {"rollen": {}, "schritte": {}, "karten": {}}
    for e in roh:
        if not isinstance(e, dict):
            continue
        eid = text(e.get("id"))
        karten = [text(k) for k in _liste(e.get("karten"))]
        erste = mechaniken.get(karten[0]) if karten else None
        film = e.get("szene")
        eintraege.append(
            {
                "id": eid,
                "name": text(e.get("name")),
                "symbol": text(e.get("symbol")) or text(_feld(erste, "symbol")) or None,
                "art": text(_feld(erste, "art")),
                "info": text(_feld(erste, "info")),
                "tun": text(_feld(erste, "tun")),
                "wann": wann(e, mechaniken, schritte),
                "modi": [m for m in MODI if m in (_liste(e.get("modi")) or MODI)],
                "karten": karten,
                "alt": _alt(e, schritte),
                "szene": szene_aufloesen(guide, film, welt, mechaniken, arena, regeln)
                if isinstance(film, dict)
                else None,
            }
        )
        for k in karten:
            rueck["karten"].setdefault(k, eid)
        zuordnung = _objekt(_feld(e, "zuordnung"))
        for rolle, ziel in _objekt(_feld(zuordnung, "rollen")).items():
            eintrag = {"eintrag": eid, **(ziel if isinstance(ziel, dict) else {})}
            rueck["rollen"].setdefault(rolle, []).append(eintrag)
        for sid in _liste(zuordnung.get("schritte")):
            rueck["schritte"].setdefault(text(sid), []).append(eid)
    ablauf = [
        {
            "schritt": sid,
            "titel": text(s.get("titel")),
            "hp": text(s.get("hp")),
            "modi": [m for m in MODI if _gilt_in(s, m)],
            "eintraege": rueck["schritte"].get(sid, []),
        }
        for sid, s in schritte.items()
    ]
    ohne = [
        text(_feld(o, "karte")) for o in _liste(_feld(guide, "ohne_szene")) if _feld(o, "karte")
    ]
    return {"eintraege": eintraege, "ablauf": ablauf, "rueck": rueck, "ohne_szene": ohne}


def _gilt_in(schritt: dict, modus: str) -> bool:
    nur = _liste(schritt.get("nur_in"))
    return not nur or modus in nur


def eintrag_fuer(rueck: dict, ziel: dict) -> dict | None:
    """Wohin ein altes Sprungziel (`guides.ziel`) in der neuen Ansicht fuehrt: Karte -> Eintrag,
    sonst die Rolle, sonst der Abschnitt im Ablauf, sonst None (die Karte leuchtet dann in "Alle
    Mechaniken").
    """
    rollen = rueck.get("rollen", {}).get(_feld(ziel, "rolle"), [])
    eintrag = rueck.get("karten", {}).get(_feld(ziel, "mechanik"))
    if eintrag:
        passend = next((r for r in rollen if r["eintrag"] == eintrag), None)
        return dict(passend) if passend else {"eintrag": eintrag}
    schritt = _feld(ziel, "schritt")
    im_schritt = rueck.get("schritte", {}).get(schritt, [])
    if rollen:
        return dict(next((r for r in rollen if r["eintrag"] in im_schritt), rollen[0]))
    return {"ablauf": schritt} if schritt in rueck.get("schritte", {}) else None

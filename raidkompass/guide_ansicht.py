"""Fertige Ansicht eines Boss-Guides fuer Seite, Editor und Werkzeuge: Python loest alles auf (Orte
als Weltpunkte, Rollen, Modi, Mechaniken), JS projiziert und zeichnet nur. `bauen(guide,
katalog_texte)` liefert `arena`, `rollen`, `modi`, `mechaniken`, `begriffe`, `erklaerungen`.
Guide-Dateien sind fremde Eingabe: falsche Typen brechen nichts ab. Laeuft ohne jsonschema (Exe).
"""

from __future__ import annotations

import math
import re
from urllib.parse import urlsplit

from raidkompass import guide_zoom, guides, katalog
from raidkompass.kampf import MODI
from raidkompass.konfig import konfig_datei

# Weltkoordinaten ausserhalb gelten als kaputt (wie WELT_MAX in arena_grund.js).
WELT_MAX = 1e6
ORTSFELDER = ("ort", "von", "nach", "um", "mitte")
# Feld, an dem ein Objekt steht (Standard `ort`); Keile und Bogen ohne Angabe stehen an `mitte`.
# Dieselbe Zuordnung steht in BAUSTEINE (arena_teile.js), ein Test haelt beide gleich.
ANKER = {"strahl": "von", "wand": "von", "faden": "von", "pfeil": "von", "bogen": "um"}
AN_DER_MITTE = ("keile", "bogen")
MITTE = "mitte"
# Felder, die ein Objekt von seiner Mechanik erbt, wenn es sie nicht selbst hat.
VORGABEN = (
    "r",
    "farbe",
    "anzahl",
    "verhalten",
    "r_ende",
    "r_innen",
    "laenge",
    "breite",
    "dreht",
    "takt",
    "stueck",
    "rechteck",
    "legende",
    "material",
)
# Objekte, deren Flaeche `r` um ihren Ort reicht (fuer die Ausdehnung).
MIT_RADIUS = ("kreis", "ring", "kegel", "keile", "kugel", "bodenfeld")
# Breite eines Strahls ohne Angabe (wie strahl() in arena_teile.js).
STRAHL_BREITE = 100
LOG_QUELLE = re.compile(r"L[0-9]+")
# Schutzgrenze fuer Verweise aus fremden Guides (Mechanik-Namen, Log-Quellen), kein Stellwert.
VERWEIS_MAX = 160
GEMESSEN, UNGEFAEHR = "gemessen", "ungefaehr"
HAUPT, NEBEN = "haupt", "neben"
# Orte, zu denen ein Spieler laufen soll: nur sie tragen `herkunft` (Regel "Klammern nur am Ziel").
ZIELORTE = ("ziel", "marker")
SCHEMA = "schema/guide.schema.json"


# ------------------------------------------------------------------ Werte aus fremden Daten


def _feld(wert, schluessel: str):
    """Feld eines Objekts; None, wenn es keines ist oder das Feld fehlt."""
    return wert.get(schluessel) if isinstance(wert, dict) else None


def _liste(wert) -> list:
    return wert if isinstance(wert, list) else []


def _zahl(wert, unten: float = -WELT_MAX, oben: float = WELT_MAX) -> float | None:
    """Endliche Zahl im Bereich (keine Wahrheitswerte), sonst None."""
    if isinstance(wert, bool) or not isinstance(wert, int | float):
        return None
    return wert if math.isfinite(wert) and unten <= wert <= oben else None


def _ganz(wert) -> int | None:
    """Ganze Zahl wie `Number.isInteger` in JS (auch 3.0), sonst None."""
    zahl = _zahl(wert, -(2**53), 2**53)
    return int(zahl) if zahl is not None and float(zahl).is_integer() else None


def text(wert) -> str:
    """Text aus fremden Daten wie `text` der Seite: Zeichenkette oder Zahl, sonst leer."""
    if isinstance(wert, str):
        return wert
    zahl = _zahl(wert, -math.inf, math.inf)
    if zahl is None:
        return ""
    return str(int(zahl)) if float(zahl).is_integer() and abs(zahl) < 1e21 else repr(float(zahl))


def kuerzen(wert, feld: str, laengen: dict) -> str:
    """Text nach `textlaengen` (guide_regeln.json) gekuerzt; ohne Grenze ganz."""
    grenze = _ganz(_feld(laengen, feld))
    inhalt = text(wert)
    return inhalt[:grenze] if grenze and grenze > 0 else inhalt


def _punkt(angabe) -> list[float] | None:
    """Punkt {x, y} als [x, y]; None ohne gueltige Zahlen."""
    x, y = _zahl(_feld(angabe, "x")), _zahl(_feld(angabe, "y"))
    return None if x is None or y is None else [x, y]


def _rechteck(angabe) -> list[float] | None:
    werte = [_zahl(v) for v in _liste(angabe)]
    if len(werte) != 4 or None in werte:
        return None
    return werte if werte[2] - werte[0] >= 1 and werte[3] - werte[1] >= 1 else None


# ------------------------------------------------------------------ Orte


class Welt:
    """Bezug der Ortsangaben einer Arena: Mitte, Radius, benannte Orte (Ersatzwerte wie die Engine:
    ohne `orte.mitte` die Rechteckmitte, ohne `r` die halbe kurze Seite)."""

    def __init__(self, arena) -> None:
        rechteck = _rechteck(_feld(arena, "rechteck")) or [0, 0, 1000, 1000]
        orte = _feld(arena, "orte")
        self.orte = orte if isinstance(orte, dict) else {}
        mitte = _punkt(self.orte.get(MITTE))
        self.mitte = mitte or [(rechteck[0] + rechteck[2]) / 2, (rechteck[1] + rechteck[3]) / 2]
        kurz = min(rechteck[2] - rechteck[0], rechteck[3] - rechteck[1]) / 2
        self.r = _zahl(_feld(arena, "r"), 1) or kurz

    def punkt(self, angabe) -> list[float] | None:
        """Punkt {x, y} oder Winkel/Anteil um die Mitte (Grad wie in EI) als Weltpunkt."""
        xy = _punkt(angabe)
        if xy is not None or not isinstance(angabe, dict):
            return xy
        winkel = _zahl(angabe.get("winkel"), -720, 720)
        anteil = _zahl(angabe.get("anteil"), 0, 3)
        if winkel is None or anteil is None:
            return None
        # Gerechnet wie bogenmass() in arena_grund.js: Seite und Pruefung sehen dieselben Zahlen.
        bogen = (winkel * math.pi) / 180
        abstand = anteil * self.r
        return [
            self.mitte[0] + abstand * math.cos(bogen),
            self.mitte[1] + abstand * math.sin(bogen),
        ]

    def ort(self, angabe, lokal: dict | None = None) -> tuple[list[float], str] | None:
        """(Weltpunkt, Herkunft) einer Ortsangabe oder None. `lokal` kennt `du` und `boss` der
        Szene; ein benannter Ort ohne Log-Quelle (L<n>) ist "ungefaehr"."""
        if isinstance(angabe, str):
            if lokal and angabe in lokal:
                return lokal[angabe]
            benannt = self.orte.get(angabe)
            if not isinstance(benannt, dict):
                return None
            xy = self.punkt({k: benannt.get(k) for k in ("x", "y", "winkel", "anteil")})
            gemessen = LOG_QUELLE.fullmatch(text(benannt.get("quelle"))[:VERWEIS_MAX])
            return None if xy is None else (xy, GEMESSEN if gemessen else UNGEFAEHR)
        xy = self.punkt(angabe)
        return None if xy is None else (xy, UNGEFAEHR)


def orte_aufloesen(welt: Welt, element, lokal: dict | None = None) -> tuple[dict, dict]:
    """(Kopie mit Weltpunkten, Herkunft je Feld). Winkel (Zahlen, `von`/`nach` am Bogen) bleiben;
    `punkte` einzeln, die Herkunft der Punkte ist die des ersten."""
    aus, herkunft = dict(element), {}
    for feld in ORTSFELDER:
        wert = element.get(feld)
        treffer = welt.ort(wert, lokal) if isinstance(wert, str | dict) else None
        if treffer:
            aus[feld], herkunft[feld] = treffer
    if isinstance(element.get("punkte"), list):
        treffer = [welt.ort(p, lokal) for p in element["punkte"]]
        aus["punkte"] = [t[0] if t else p for t, p in zip(treffer, element["punkte"], strict=True)]
        if treffer:
            gemessen = all(t and t[1] == GEMESSEN for t in treffer)
            herkunft["punkte"] = GEMESSEN if gemessen else UNGEFAEHR
    return aus, herkunft


def figuren_orte(welt: Welt, objekte: list) -> dict:
    """Orte von `du` und `boss` einer Szene (jeweils die erste Figur mit gueltigem Ort), damit
    Pfeile und Faeden auf die Figuren zeigen koennen."""
    lokal: dict = {}
    for o in objekte:
        art = _feld(o, "art")
        if art in ("du", "boss") and art not in lokal:
            treffer = welt.ort(o.get("ort"))
            if treffer:
                lokal[art] = treffer
    return lokal


def verweis(wert) -> str:
    """Name einer Mechanik als Verweisziel (`ei_name`, `id`, `mechanik` eines Objekts), gekuerzt
    wie alle Verweise: fremde Guides koennen beliebig lange Texte schicken.
    """
    return text(wert)[:VERWEIS_MAX]


def mechaniken_je_name(guide: dict) -> dict:
    """Mechaniken je `ei_name` oder `id` (die erste gewinnt), Verweisziel von `objekt.mechanik`."""
    aus: dict = {}
    for m in _liste(_feld(guide, "mechaniken")):
        name = verweis(_feld(m, "ei_name")) or verweis(_feld(m, "id"))
        if name and name not in aus:
            aus[name] = m
    return aus


def objekt_aufloesen(welt: Welt, objekt, mechaniken: dict, lokal: dict | None = None):
    """Ein Objekt einer Szene fertig fuer die Engine (siehe Modul-Doku); Nicht-Objekte bleiben."""
    if not isinstance(objekt, dict):
        return objekt
    aus, herkunft = orte_aufloesen(welt, objekt, lokal)
    art = objekt.get("art")
    anker = ANKER.get(art, "ort") if isinstance(art, str) else "ort"
    if art in AN_DER_MITTE and objekt.get(anker) is None:
        treffer = welt.ort(MITTE, lokal)
        if treffer:
            aus[anker], herkunft[anker] = treffer
    if anker not in objekt and art == "bodenfeld":
        anker = "punkte"
    aus.pop("herkunft", None)
    if art in ZIELORTE:
        aus["herkunft"] = (
            UNGEFAEHR if objekt.get("beispiel") is True else herkunft.get(anker, GEMESSEN)
        )
    mechanik = mechaniken.get(verweis(objekt.get("mechanik")))
    if isinstance(mechanik, dict):
        for feld in VORGABEN:
            # Ein Pfeil zeigt eine Bewegung, nicht die Flaeche seiner Mechanik: deren Legendenwort
            # ersetzte sonst das Wort der Pfeilart ("Hammerschlag" statt "Rueckstoss"); eigenes nur.
            if feld == "legende" and art == "pfeil":
                continue
            if feld not in objekt and feld in mechanik:
                aus[feld] = mechanik[feld]
    aus["rang"] = NEBEN if objekt.get("rang") == NEBEN else HAUPT
    ausdehnung = _ausdehnung(welt, aus)
    if ausdehnung:
        aus["ausdehnung"] = ausdehnung
    return aus


def _weltpunkt(wert) -> bool:
    return isinstance(wert, list) and len(wert) == 2 and all(_zahl(v) is not None for v in wert)


def _kegel_punkte(objekt: dict) -> list | None:
    """Spitze und Bogenpunkte eines Kegels als Weltpunkte; None, wenn Ort, Radius, Breite oder
    Richtung fehlen.
    """
    mitte = objekt.get("ort")
    r = max((_zahl(objekt.get(f), 1) or 0.0 for f in ("r", "r_ende")), default=0.0) or None
    breite, richtung = (
        _zahl(objekt.get("breite"), 0.1, 360),
        _zahl(objekt.get("richtung"), -720, 720),
    )
    nach = objekt.get("nach")
    if richtung is None and _weltpunkt(mitte) and _weltpunkt(nach) and nach != mitte:
        richtung = math.degrees(math.atan2(nach[1] - mitte[1], nach[0] - mitte[0]))
    if not _weltpunkt(mitte) or r is None or breite is None or richtung is None:
        return None
    a0, a1 = richtung - breite / 2, richtung + breite / 2
    winkel = [a0, a1, *(w for w in range(-1080, 1081, 90) if a0 < w < a1)]
    return [mitte] + [
        [mitte[0] + r * math.cos(math.radians(w)), mitte[1] + r * math.sin(math.radians(w))]
        for w in winkel
    ]


def _ausdehnung(welt: Welt, objekt: dict) -> list[float] | None:
    """Rahmen [x0, y0, x1, y1] um alle Weltpunkte eines aufgeloesten Objekts, Flaechen um ihren
    Radius erweitert. Ein Kegel zaehlt nur mit seiner Flaeche, nicht mit dem ganzen Kreis.
    """
    art = objekt.get("art")
    kegel = _kegel_punkte(objekt) if art == "kegel" else None
    punkte = kegel or [objekt[f] for f in ORTSFELDER if _weltpunkt(objekt.get(f))]
    punkte += [p for p in _liste(objekt.get("punkte")) if _weltpunkt(p)]
    if not punkte:
        return None
    rand = 0.0
    if art in MIT_RADIUS and "punkte" not in objekt and not kegel:
        rand = max(_zahl(objekt.get(f), 1) or 0.0 for f in ("r", "r_ende"))
    elif art == "wechsel":
        rand = max(
            (_zahl(_feld(p, "r"), 1) or 0.0 for p in _liste(objekt.get("phasen"))), default=0
        )
    elif art == "strahl":
        rand = (_zahl(objekt.get("breite"), 1) or STRAHL_BREITE) / 2
    elif art == "bogen":
        rand = (_zahl(objekt.get("anteil"), 0.02, 3) or 0.0) * welt.r
    xs, ys = [p[0] for p in punkte], [p[1] for p in punkte]
    return [min(xs) - rand, min(ys) - rand, max(xs) + rand, max(ys) + rand]


def szenen_objekte(welt: Welt, mechaniken: dict, feste: list, objekte: list) -> list:
    """Objekte einer Szene aufgeloest; `du`/`boss` kommen aus festen Objekten und Szene (wie die
    Engine sie zeichnet: feste zuerst)."""
    lokal = figuren_orte(welt, [*feste, *objekte])
    return [objekt_aufloesen(welt, o, mechaniken, lokal) for o in objekte]


def szene_aufloesen(guide: dict, szene: dict) -> dict:
    """Kopie einer Szene mit aufgeloesten Objekten (wie `bauen` sie liefert), fuer Werkzeuge und
    Tests, die eigene Szenen zeichnen (Galerie, Messpunkte)."""
    roh = _feld(guide, "arena")
    welt, feste = Welt(roh), _liste(_feld(roh, "objekte"))
    objekte = _liste(_feld(szene, "objekte"))
    return {**szene, "objekte": szenen_objekte(welt, mechaniken_je_name(guide), feste, objekte)}


def _teilkarte(roh, karte: str | None):
    """Rohe Arena einer Szene: die Arena oder ihre Teilkarte `karte`; Orte, Radius, Mitte und
    Drehung bleiben die der Arena, weil beide dieselben Koordinaten haben.
    """
    teil = _feld(_feld(roh, "teilkarten"), karte) if karte else None
    if not isinstance(teil, dict) or not isinstance(roh, dict):
        return roh
    aus = {k: v for k, v in roh.items() if k != "gelaende"}
    aus |= {
        k: teil[k] for k in ("rechteck", "drehung", "formen", "gelaende", "uebersicht") if k in teil
    }
    legende = text(teil.get("titel")) or roh.get("legende")
    return {**aus, "objekte": _liste(teil.get("objekte")), "orientierung": {}, "legende": legende}


def lage_bei(lagen: list, kampf_ms: float) -> dict:
    """Lage {x, y, drehung} einer bewegten Form zur Kampfzeit, linear zwischen zwei Lagen. Die
    Drehung nimmt den kurzen Weg, weil Messungen denselben Winkel mal als -180, mal als 180
    nennen.
    """
    reihe = sorted(lagen, key=lambda lage: lage["t"])
    a = next((x for x in reversed(reihe) if x["t"] <= kampf_ms), reihe[0])
    b = next((x for x in reihe if x["t"] > kampf_ms), reihe[-1])
    f = (kampf_ms - a["t"]) / (b["t"] - a["t"]) if b["t"] > a["t"] else 0
    dreh = (b["drehung"] - a["drehung"] + 180) % 360 - 180
    return {
        "x": a["x"] + f * (b["x"] - a["x"]),
        "y": a["y"] + f * (b["y"] - a["y"]),
        "drehung": a["drehung"] + f * dreh,
    }


def form_bei(form: dict, kampf_ms: float | None) -> dict:
    """Aufgeloeste Form in ihrer Lage zur Kampfzeit (`lagen`). Ohne Lagen oder Zeit die Form, wie
    sie ist.
    """
    lagen = [x for x in _liste(form.get("lagen")) if isinstance(x, dict)]
    aus = {k: v for k, v in form.items() if k not in ("lagen", "lagen_quelle")}
    if kampf_ms is None or len(lagen) < 2:
        return aus
    erste, jetzt = sorted(lagen, key=lambda lage: lage["t"])[0], lage_bei(lagen, kampf_ms)
    dreh = jetzt["drehung"] - erste["drehung"]
    cos, sin = math.cos(math.radians(dreh)), math.sin(math.radians(dreh))

    def bewegt(p):
        if not _weltpunkt(p):
            return p
        dx, dy = p[0] - erste["x"], p[1] - erste["y"]
        return [jetzt["x"] + dx * cos - dy * sin, jetzt["y"] + dx * sin + dy * cos]

    if "mitte" in aus:
        aus["mitte"] = bewegt(aus["mitte"])
    if isinstance(aus.get("punkte"), list):
        aus["punkte"] = [bewegt(p) for p in aus["punkte"]]
    for feld in ("winkel", "von", "bis"):
        if isinstance(aus.get(feld), int | float):
            aus[feld] = aus[feld] + dreh
    if dreh and aus.get("art") in ("rechteck", "raster") and "winkel" not in aus:
        aus["winkel"] = dreh
    return aus


def arena(
    guide: dict, regeln: dict | None = None, karte: str | None = None, kampf_ms=None, ohne=()
) -> dict:
    """Arena fuer die Engine; fehlt `mitte`, setzt die Engine die Rechteckmitte ein und meldet es.
    `karte` waehlt eine Teilkarte, `kampf_ms` legt bewegte Formen in ihre Lage, `ohne` laesst
    feste Objekte an diesen Orten weg.
    """
    roh = _teilkarte(_feld(guide, "arena"), karte)
    welt = Welt(roh)
    aus = {
        k: roh[k]
        for k in ("rechteck", "drehung", "r", "legende", "uebersicht")
        if isinstance(roh, dict) and k in roh
    }
    aus["anim"] = (guides.regeln() if regeln is None else regeln).get("skizze", {}).get("anim", {})
    mitte = _punkt(welt.orte.get(MITTE))
    if mitte:
        aus["mitte"] = mitte
    aus["formen"] = [
        form_bei(orte_aufloesen(welt, f)[0], kampf_ms) if isinstance(f, dict) else f
        for f in _liste(_feld(roh, "formen"))
    ]
    mechaniken = mechaniken_je_name(guide)
    feste = [
        o
        for o in [*_liste(_feld(roh, "objekte")), *orientierung(roh)]
        if not (isinstance(o, dict) and o.get("ort") in ohne)
    ]
    aus["objekte"] = [objekt_aufloesen(welt, o, mechaniken) for o in feste]
    gelaende = _feld(roh, "gelaende")
    if isinstance(gelaende, dict):
        aus["gelaende"] = gelaende_ansicht(gelaende)
    return aus


def gelaende_ansicht(gelaende: dict) -> dict:
    """`arena.gelaende` fuer teile/gelaende.js: Art und Stil, dazu `werte` aus `gelaende.json`
    (`allgemein` plus der Stil). Ein unbekannter Stil liefert nur `allgemein`."""
    stile = konfig_datei("gelaende.json")
    werte = {**stile["allgemein"], **stile["stile"].get(gelaende.get("stil"), {})}
    return {**gelaende, "werte": werte}


def orientierung(arena) -> list[dict]:
    """Eingang und Merkpunkte (`arena.orientierung`) als feste Objekte der Arten `eingang` und
    `merkpunkt`, die jede Szene zeigt (Zeichnung in arena_teile.js)."""
    teil = _feld(arena, "orientierung")
    aus = []
    eingang = _feld(teil, "eingang")
    if isinstance(eingang, dict):
        aus.append({"art": "eingang", **_nur(eingang, ("ort", "richtung", "text"))})
    for punkt in _liste(_feld(teil, "merkpunkte")):
        if isinstance(punkt, dict):
            felder = ("ort", "text", "symbol", "zeitfenster", "szenen")
            aus.append({"art": "merkpunkt", **_nur(punkt, felder)})
    return aus


def _nur(quelle: dict, felder: tuple[str, ...]) -> dict:
    return {k: quelle[k] for k in felder if k in quelle}


# ------------------------------------------------------------------ Rollen und Rotation


def rotation(rolle) -> dict | None:
    """Platz einer Rolle in einer Reihum-Aufgabe, geprueft und mit Standardwerten, oder None."""
    r = _feld(rolle, "rotation")
    gruppe = text(_feld(r, "gruppe"))
    platz, von = _ganz(_feld(r, "platz")), _ganz(_feld(r, "von"))
    if not gruppe or platz is None or von is None or platz < 1 or platz > von:
        return None
    name = text(r.get("name")) or gruppe
    artikel = r.get("artikel") if r.get("artikel") in ("der", "die", "das") else "der"
    zeiten = [
        {
            "s": _ganz(z["s"]),
            "unsicher": z.get("unsicher") is True,
            "wo": text(z.get("wo")),
            "vertretung": z.get("vertretung") is True,
        }
        for z in _liste(r.get("zeiten"))
        if (s := _ganz(_feld(z, "s"))) is not None and 0 <= s <= 3600
    ]
    offen = _ganz(r.get("offen_s"))
    return {
        "gruppe": gruppe,
        "name": name,
        "platz": platz,
        "von": von,
        "wort": text(r.get("wort")) or name,
        "artikel": artikel,
        "einmal": r.get("einmal") is True,
        "zeiten": zeiten,
        "spieluhr": r.get("spieluhr") is True,
        "offen": offen if offen is not None and 0 < offen <= 120 else None,
        "zeitbasis": text(r.get("zeitbasis")),
    }


def einsaetze(rot: dict, anzahl: int) -> list[dict]:
    """Die ersten `anzahl` Einsaetze eines Platzes (`rotation`): {nummer, zeit, vertretung}. Der
    k-te Eintrag in `zeiten` ist Einsatz platz + k * von; danach geht die Reihe ohne Zeit weiter."""
    aus = []
    for k in range(anzahl):
        zeit = rot["zeiten"][k] if k < len(rot["zeiten"]) else None
        vertretung = bool(zeit and zeit["vertretung"])
        aus.append(
            {"nummer": rot["platz"] + k * rot["von"], "zeit": zeit, "vertretung": vertretung}
        )
    return aus


def eigene_einsaetze(rot: dict) -> list[dict]:
    """Einsaetze, die der Platz selbst nimmt ({nummer, zeit}), so viele, wie Dran-Zeile und Satz
    der Seite brauchen: alle mit Zeit, dahinter mindestens drei ohne."""
    alle = einsaetze(rot, len(rot["zeiten"]) + 3)
    return [{"nummer": e["nummer"], "zeit": e["zeit"]} for e in alle if not e["vertretung"]]


def rollen_reihe(guide: dict, regeln: dict) -> list[dict]:
    """Rollen in der Reihenfolge der Rollenwahl: Grundrollen, dahinter ihre Unterrollen, dann der
    Rest; Plaetze einer Rotation stehen zusammen.
    """
    grund = [text(x) for x in _liste(regeln.get("grundrollen"))]
    rollen = [
        r for r in _liste(_feld(guide, "rollen")) if isinstance(r, dict) and text(r.get("id"))
    ]

    def ordnen(alle: list[dict]) -> list[dict]:
        def stelle(i: int, r: dict) -> float:
            rot = rotation(r)
            if not rot:
                return i
            erster = next(
                k for k, x in enumerate(alle) if (rotation(x) or {}).get("gruppe") == rot["gruppe"]
            )
            return erster + rot["platz"] / 100

        return [r for _, r in sorted(enumerate(alle), key=lambda e: stelle(*e))]

    reihe: list[dict] = []
    for rid in grund:
        r = next((x for x in rollen if text(x.get("id")) == rid), None)
        if r is not None:
            reihe.append(r)
        unter = [
            x for x in rollen if text(x.get("id")) not in grund and text(x.get("ueber")) == rid
        ]
        reihe += ordnen(unter)
    rest = [r for r in rollen if not any(r is x for x in reihe)]
    return reihe + ordnen(rest)


# ------------------------------------------------------------------ Texte


def begriffe(guide: dict, regeln: dict) -> list[dict]:
    """Fachwoerter [{wort, erklaerung}]: erst die des Guides, dann die allgemeinen; das erste
    Vorkommen eines Worts gewinnt."""
    aus: dict[str, str] = {}
    for b in [*_liste(_feld(guide, "begriffe")), *_liste(regeln.get("begriffe"))]:
        wort = text(_feld(b, "wort")).strip()
        if wort and wort not in aus:
            aus[wort] = text(_feld(b, "erklaerung"))
    return [{"wort": w, "erklaerung": e} for w, e in aus.items()]


def _karten_arten() -> list[str]:
    return konfig_datei(SCHEMA)["$defs"]["mechanik"]["properties"]["art"]["enum"]


def mechanik_text(mechanik: dict, katalog_: dict) -> dict:
    """Name und Text einer Mechanik wie auf ihrer Kachel: Katalog per ei_name, sonst der eigene Text
    des Guides. `nur_cm`: gibt es nur im Challenge Mode.
    """
    ei = text(mechanik.get("ei_name"))
    k = katalog_.get(ei) if ei and isinstance(katalog_, dict) else None
    nur_cm = (_feld(k, "nur_cm") if ei else mechanik.get("nur_cm")) is True
    eigener = mechanik.get("text")
    name = text(_feld(eigener, "name")) or ei or text(mechanik.get("id"))
    log, inhalt, zusatz = "", text(_feld(eigener, "was")), text(_feld(eigener, "ausweichen"))
    if isinstance(k, dict):
        deutsch = text(k.get("name_de"))
        log = text(k.get("log_name")) or ei
        # Der Katalog fuehrt deutsche Namen klein ("weggeschleudert"); als Ueberschrift gross.
        name = deutsch[0].upper() + deutsch[1:] if deutsch else log
        log = log if deutsch else ""
        inhalt, zusatz = text(k.get("ausweichen")), ""
    art = text(mechanik.get("art"))
    info, tun = text(mechanik.get("info")), text(mechanik.get("tun"))
    if art in _karten_arten() and info and tun:
        return {
            "name": name,
            "log": log,
            "art": art,
            "info": info,
            "tun": tun,
            "text": f"{info} {tun}",
            "zusatz": "",
            "nur_cm": nur_cm,
        }
    return {
        "name": name,
        "log": log,
        "art": "",
        "info": "",
        "tun": "",
        "text": inhalt,
        "zusatz": zusatz,
        "nur_cm": nur_cm,
    }


def erklaerungen(guide: dict, katalog_: dict, regeln: dict) -> dict:
    """Quellen der Erklaerung je Objekt der Skizze: {begriffe, mechaniken, boss_mechanik}, damit
    jeder Satz nur einmal in den Daten steht. `boss_mechanik` ist die erste Mechanik mit Form
    `boss`.
    """
    mechaniken: dict[str, str] = {}
    for m in _liste(_feld(guide, "mechaniken")):
        schluessel = text(_feld(m, "ei_name")) or text(_feld(m, "id"))
        if schluessel:
            mechaniken[schluessel] = mechanik_text(m, katalog_)["text"]
    namen = mechaniken_je_name(guide)
    boss = next((k for k, m in namen.items() if _feld(m, "form") == "boss"), "")
    return {"begriffe": begriffe(guide, regeln), "mechaniken": mechaniken, "boss_mechanik": boss}


def katalog_texte(guide: dict) -> dict:
    """Texte der Mechaniken, auf die der Guide per `ei_name` verweist. `nur_cm` kommt allein aus dem
    Katalog.
    """
    k_boss = katalog.boss(guide["trigger_ids"][0])
    namen = {m["ei_name"] for m in guide["mechaniken"] if "ei_name" in m}
    for schritt in guide["schritte"]:
        namen |= set(schritt["mechaniken"])
    texte = {}
    for name in sorted(namen):
        eintrag = katalog.in_boss(k_boss, name, cm=True)
        if eintrag is not None:
            texte[name] = {
                "name": katalog.anzeigename(eintrag),
                "name_de": eintrag.get("name_de") or "",
                "log_name": eintrag["ei_voll"],
                "was": katalog.text(eintrag, "was"),
                "ausweichen": katalog.text(eintrag, "ausweichen"),
                "nur_cm": eintrag.get("nur_cm") is True,
            }
    return texte


# ------------------------------------------------------------------ Szenen


def _orte_der_szene(objekte: list) -> list[str]:
    """Benannte Orte, die eine Szene benutzt (offene Punkte und Beispielaufstellungen)."""
    namen: list[str] = []
    for o in objekte:
        for feld in ("ort", "von", "nach", "um"):
            wert = _feld(o, feld)
            if isinstance(wert, str) and wert not in namen:
                namen.append(wert)
    return namen


def _mit_beispiel(welt: Welt, objekte: list, orte: list[str]) -> bool:
    """Steht eine Beispielaufstellung in der Szene (Objekt oder benutzter Ort mit `beispiel`)?"""
    return any(_feld(o, "beispiel") is True for o in objekte) or any(
        _feld(welt.orte.get(n), "beispiel") is True for n in orte
    )


def _gleich_schluessel(wert) -> str:
    """Vergleichstext mit sortierten Schluesseln: gleiche Objekte gelten unabhaengig von der
    Reihenfolge ihrer Felder als gleich (Zahlen wie in JS: 3.0 gleich 3)."""
    if isinstance(wert, dict):
        return "{" + ",".join(f"{k!r}:{_gleich_schluessel(wert[k])}" for k in sorted(wert)) + "}"
    if isinstance(wert, list):
        return "[" + ",".join(map(_gleich_schluessel, wert)) + "]"
    if isinstance(wert, bool) or wert is None or isinstance(wert, str):
        return repr(wert)
    return text(wert) or repr(wert)


def alles_roh(schritt: dict, modus: str, rollen: list[dict]) -> dict:
    """Gesamtansicht eines Schritts fuer den Lead: `alles` des Modus, sonst alle Rollen zusammen.
    Gleiche Objekte stehen nur einmal da, es gilt der hoechste Rang (Haupt vor Neben).
    """
    inhalt = guides.im_modus(schritt, modus)
    alles = inhalt["alles"]
    if isinstance(alles, dict):
        return {
            "satz": alles.get("satz"),
            "gefahr": _liste(alles.get("gefahr")),
            "objekte": _liste(alles.get("objekte")),
        }
    namen = {text(r.get("id")): r for r in rollen}
    gesehen, objekte, gefahr = {}, [], []
    for rolle in namen or inhalt["szenen"]:
        r = namen.get(rolle, {})
        gruppe = text(r.get("gruppe"))
        s = guides.szene(schritt, rolle, modus, gruppe)
        gefahr += [g for g in s["gefahr"] if g not in gefahr]
        if s["rueckfall"] and rolle != guides.DPS:
            continue
        name = (
            (text(r.get("gruppe_name")) or gruppe)
            if s["aus_gruppe"]
            else (text(r.get("name")) or rolle)
        )
        du = next((o for o in s["objekte"] if _feld(o, "art") == "du"), None)
        du_ort = du["ort"] if du is not None and "ort" in du else None
        hat_ort = du is not None and "ort" in du
        for o in s["objekte"]:
            neu = o
            if o is du:
                neu = {"art": "spieler", "ort": du_ort, "text": name} if hat_ort else None
            elif any(_feld(o, f) == "du" for f in ("ort", "von", "nach")):
                felder = ("ort", "von", "nach")
                ersatz = {k: du_ort if v == "du" and k in felder else v for k, v in o.items()}
                neu = ersatz if hat_ort else None
            if neu is None:
                continue
            ohne_rang = (
                {k: v for k, v in neu.items() if k != "rang"} if isinstance(neu, dict) else neu
            )
            schluessel = _gleich_schluessel(ohne_rang)
            if schluessel not in gesehen:
                gesehen[schluessel] = len(objekte)
                objekte.append(neu)
            elif (
                _feld(objekte[gesehen[schluessel]], "rang") == NEBEN and _feld(neu, "rang") != NEBEN
            ):
                objekte[gesehen[schluessel]] = neu
    return {"satz": "", "gefahr": gefahr, "objekte": objekte}


# ------------------------------------------------------------------ Ganze Ansicht


class _Bauer:
    """Gemeinsame Teile beim Bau einer Ansicht (Welt, Mechaniken, feste Objekte, Textlaengen)."""

    def __init__(self, guide: dict, regeln: dict) -> None:
        self.guide = guide
        self.welt = Welt(_feld(guide, "arena"))
        self.mechaniken = mechaniken_je_name(guide)
        self.feste = _liste(_feld(_feld(guide, "arena"), "objekte"))
        self.laengen = regeln.get("textlaengen") or {}
        self.skizze = regeln.get("skizze") or {}
        self.arena = arena(guide, regeln)

    def szene(self, roh: dict, gesetzt) -> dict:
        """Szene fertig fuer die Engine: Satz und Kurztext gekuerzt, Objekte aufgeloest; den
        Ausschnitt setzt `guide_zoom` je Schritt.
        """
        objekte = roh["objekte"]
        orte = _orte_der_szene(objekte)
        aus = {
            "satz": kuerzen(roh.get("satz"), "satz", self.laengen),
            "kurz": kuerzen(roh.get("kurz"), "kurz", self.laengen),
            "gefahr": roh["gefahr"],
            "objekte": szenen_objekte(self.welt, self.mechaniken, self.feste, objekte),
            "orte": orte,
            "beispiel": _mit_beispiel(self.welt, objekte, orte),
            "ausschnitt": gesetzt,
        }
        if "rueckfall" in roh:
            aus["rueckfall"] = roh["rueckfall"]
        return aus


def _mit_rotation(guide: dict, schritt: dict) -> bool:
    """Nennt der Schritt eine Mechanik mit `zuweisung: rotation`? Nur dort gilt der Satz zur
    Reihenfolge der Plaetze (QtP: keine Orbs mehr)."""
    namen = {
        text(_feld(m, "ei_name")) or text(_feld(m, "id"))
        for m in _liste(_feld(guide, "mechaniken"))
        if _feld(m, "zuweisung") == "rotation"
    }
    return any(text(n) in namen for n in _liste(schritt.get("mechaniken")))


def _quellen_nummer(qid: str) -> tuple[int, str]:
    """Sortierschluessel einer Quellen-ID: Q-Nummern nach Zahl (Q2 vor Q10), alles andere danach."""
    nummer = qid[1:] if qid.startswith("Q") else ""
    return (int(nummer), "") if nummer.isdigit() else (2**31, qid)


def mehr_zum_boss(guide: dict, regeln: dict | None = None) -> list[dict]:
    """Links der Zeile "Mehr zum Boss": je Host aus `mehr_zum_boss` (guide_regeln.json) die erste
    Quelle mit HTTPS-Adresse, als {quelle, name, url} in der Reihenfolge der Regel."""
    regeln = regeln if regeln is not None else guides.regeln()
    quellen = _feld(guide, "quellen")
    quellen = quellen if isinstance(quellen, dict) else {}
    aus = []
    for eintrag in _liste(regeln.get("mehr_zum_boss")):
        host, name = text(_feld(eintrag, "host")), text(_feld(eintrag, "name"))
        for qid in sorted(quellen, key=_quellen_nummer):
            url = text(_feld(quellen[qid], "url"))
            teile = urlsplit(url)
            if teile.scheme == "https" and teile.hostname == host and "@" not in teile.netloc:
                aus.append({"quelle": qid, "name": name, "url": url})
                break
    return aus


def bauen(guide: dict, katalog_: dict, regeln: dict | None = None) -> dict:
    """Ganze Ansicht eines Guides (siehe Modul-Doku). `katalog_` aus `katalog_texte`, `regeln`
    ist `guide_regeln.json` (Standard: die eingebaute)."""
    regeln = regeln if regeln is not None else guides.regeln()
    bauer = _Bauer(guide, regeln)
    reihe = rollen_reihe(guide, regeln)
    grund = [text(x) for x in _liste(regeln.get("grundrollen"))]
    rollen = []
    for r in reihe:
        rot = rotation(r)
        if rot:
            rot["einsaetze"] = eigene_einsaetze(rot)
        rid = text(r.get("id"))
        rollen.append(
            {
                "id": rid,
                "name": r.get("name"),
                "kurz": r.get("kurz"),
                "unter": rid not in grund,
                "rotation": rot,
            }
        )
    fuer_alles = [
        {
            "id": r["id"],
            "name": text(r["name"]) or r["id"],
            "gruppe": (r["rotation"] or {}).get("gruppe"),
            "gruppe_name": (r["rotation"] or {}).get("name"),
        }
        for r in rollen
    ]
    gruppen = list(dict.fromkeys(r["rotation"]["gruppe"] for r in rollen if r["rotation"]))
    mechaniken = [m for m in _liste(_feld(guide, "mechaniken")) if isinstance(m, dict)]
    texte = [mechanik_text(m, katalog_) for m in mechaniken]
    schluessel = [text(m.get("ei_name")) or text(m.get("id")) for m in mechaniken]
    # Was es nur im CM gibt, kommt im normalen Modus in keinem Schritt vor (auch wenn der Schritt
    # beide Modi teilt); sonst stuende "nur CM" neben einem Sprung in einen Schritt ohne sie.
    nur_cm = {k for k, t in zip(schluessel, texte, strict=True) if t["nur_cm"]}
    modi = {}
    for modus in MODI:
        if not isinstance(_feld(_feld(guide, "modi"), modus), dict):
            continue
        schritte = []
        for s in _liste(_feld(guide, "schritte")):
            if not isinstance(s, dict) or not guides.gilt_in(s, modus):
                continue
            inhalt = guides.im_modus(s, modus)
            blick = inhalt["ausschnitt"]
            szenen = {
                r["id"]: bauer.szene(
                    guides.szene(s, r["id"], modus, (r["rotation"] or {}).get("gruppe")), blick
                )
                for r in rollen
            }
            szenen |= {g: bauer.szene(guides.szene(s, g, modus, g), blick) for g in gruppen}
            alles = bauer.szene(alles_roh(s, modus, fuer_alles), blick)
            guide_zoom.schritt(szenen, alles, bauer.arena, bauer.skizze)
            schritte.append(
                {
                    "id": s.get("id"),
                    "titel": s.get("titel"),
                    "hp": s.get("hp"),
                    "mechaniken": [
                        m
                        for m in _liste(s.get("mechaniken"))
                        if modus != "normal" or text(m) not in nur_cm
                    ],
                    "mit_rotation": _mit_rotation(guide, s),
                    "was": kuerzen(inhalt["was"], "was", bauer.laengen),
                    "szenen": szenen,
                    "alles": alles,
                }
            )
        modi[modus] = schritte
    erkl = erklaerungen(guide, katalog_, regeln)
    # Spaet importiert: szene nutzt die Bausteine dieses Moduls (Welt, objekt_aufloesen).
    from raidkompass import szene

    aus = {
        "arena": arena(guide, regeln),
        "rollen": rollen,
        "modi": modi,
        "mechaniken": [
            {"schluessel": k, "daten": m, **t}
            for k, m, t in zip(schluessel, mechaniken, texte, strict=True)
        ],
        "begriffe": erkl["begriffe"],
        "erklaerungen": erkl,
        # Ohne Adresse: quelle_oeffnen holt sie selbst aus der Guide-Datei.
        "mehr_zum_boss": [
            {"quelle": m["quelle"], "name": m["name"]} for m in mehr_zum_boss(guide, regeln)
        ],
    }
    liste = szene.liste_bauen(guide, bauer.welt, bauer.mechaniken, regeln, bauer.arena)
    if liste is not None:
        aus["mechanik_liste"] = liste
    return aus

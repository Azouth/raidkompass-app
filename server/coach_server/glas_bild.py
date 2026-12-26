"""Glas-Bilder fuer Discord: SVG-Vorlage, gerendert mit resvg (Aufstellung, Banner, Rueckblick,
Emojis).

Nutzertexte stehen nur als maskierte Textknoten im SVG, Bilder nur als eigene `data:`-Bilder.
resvg liest nur die mitgelieferte Inter-Schrift, kein Netz, damit Windows und Linux gleich
aussehen. Der teure Grund wird je Layout einmal gerendert; resvg haelt die GIL, darum nur im
Arbeitsprozess (`bildwerk.py`).
"""

from __future__ import annotations

import base64
import json
import math
import random
import time
from functools import cache, lru_cache
from pathlib import Path
from xml.sax.saxutils import escape

import resvg_py

from coach_server import sprache as sp
from coach_server import termin_anzeige as anzeige
from coach_server.termin_anzeige import (
    GRUPPEN,
    ROLLEN,
    bank_name,
    gruppe_name,
    gruppe_von,
    klassen_kurz,
    rolle_name,
)

ORDNER = Path(__file__).resolve().parent
SCHRIFT = ORDNER / "schrift"
SCHRIFT_DATEIEN = [
    str(SCHRIFT / d) for d in ("Inter-Regular.ttf", "Inter-SemiBold.ttf", "Inter-ExtraBold.ttf")
]
LOGO = ORDNER / "logo-128.png"
BREITE = 680  # Punkte; gerendert in `zoom`-facher Groesse

# Farben aus dem dunklen Glas-Thema von kern (`theme.css`)
F = {
    "text": "#eae5ed",
    "gedaempft": "#e2dae4",
    "label": "#cdc1d0",
    "schwach": "#b9aebc",
    "akzent": "#b678e0",
    "akzent_hell": "#e4b9f9",
    "marke": "#d692b1",
    "gruen": "#7bdd85",
    "gelb": "#e8c46a",
    "rot": "#f0909c",
}
# Farbflecken des Hintergrunds: (x, y relativ, Farbe, Deckkraft, Ende des Verlaufs)
FLECKEN = [
    (0.88, 0.04, "#d692b1", 0.18, 0.42),
    (0.12, 0.12, "#9650aa", 0.34, 0.50),
    (0.92, 0.88, "#78325a", 0.42, 0.55),
    (0.06, 0.92, "#5a328c", 0.40, 0.52),
]
PILLEN = {  # Fuellung, Deckkraft, Rand, Randdeckkraft, Schrift
    "neutral": ("#ffffff", 0.12, "#ffffff", 0.22, F["text"]),
    "akzent": ("#b678e0", 0.30, "#e4b9f9", 0.60, "#f6e4fd"),
    "gruen": ("#1a2e22", 0.92, "#7bdd85", 0.45, F["gruen"]),
    "gelb": ("#352c19", 0.92, "#e8c46a", 0.55, F["gelb"]),
    "rot": ("#351a22", 0.92, "#f0909c", 0.50, F["rot"]),
}
# Eigene Klassen-Zeichen (keine ArenaNet-Bilder): Kuerzel und Farbe, in Menue-Reihenfolge
KLASSEN_FARBE = {
    "Guardian": "#72C1D9",
    "Warrior": "#FFD166",
    "Revenant": "#D16E5A",
    "Ranger": "#8CDC82",
    "Thief": "#C08F95",
    "Engineer": "#D09C59",
    "Elementalist": "#F68A87",
    "Mesmer": "#B679D5",
    "Necromancer": "#52A76F",
}
SYMBOL_FARBE = {
    "herz": "#7bdd85",
    "schwert": "#f0909c",
    "sanduhr": "#e8c46a",
    "schild": "#5ba3d0",
    "pfeil": "#c99cf0",
}
# Eigene Rollen-Symbole im 32er-Raster
SYMBOL_FORM = {
    "herz": '<circle cx="11" cy="12.5" r="6.2"/><circle cx="21" cy="12.5" r="6.2"/>'
    '<path d="M5.1 14.6 16 27 26.9 14.6Z"/>',
    "schwert": '<g transform="rotate(45 16 16)"><rect x="13.4" y="3" width="5.2" height="17.5" '
    'rx="1.2"/><polygon points="13.4,3.2 16,-1 18.6,3.2"/><rect x="8.2" y="20" width="15.6" '
    'height="4" rx="1.6"/><rect x="14.2" y="23.6" width="3.6" height="6.8" rx="1.4"/></g>',
    "sanduhr": '<rect x="7" y="3" width="18" height="3" rx="1.3"/><rect x="7" y="26" width="18" '
    'height="3" rx="1.3"/><path d="M9.5 6h13v2.2c0 3.8-3.6 6-5 7.8 1.4 1.8 5 4 5 7.8V26h-13'
    'v-2.2c0-3.8 3.6-6 5-7.8-1.4-1.8-5-4-5-7.8Z"/>',
    "schild": '<path d="M16 2.8 27 6.8v8.4c0 6.6-4.6 11.6-11 14-6.4-2.4-11-7.4-11-14V6.8Z"/>',
    "pfeil": '<path d="M5 26c2-9 8-15 17-16" fill="none" stroke-width="4" stroke-linecap="round"/>'
    '<polygon points="20,3.5 29,9.6 20.6,16"/>',
}


def _t(daten: dict, schluessel: str, **werte) -> str:
    """Text unter `discord.` in der Sprache der Bilddaten."""
    return sp.t(_sprache(daten), f"discord.{schluessel}", **werte)


def _sprache(daten: dict) -> str:
    return daten.get("sprache", sp.STANDARD)


def klassen_zeichen_von(klasse: str) -> tuple[str, str]:
    """Kuerzel und Farbe; eine neue Klasse aus der API bekommt ihre ersten Buchstaben in Grau."""
    return klassen_kurz(klasse), KLASSEN_FARBE.get(klasse, "#b9aebc")


# ---------------------------------------------------------------- Schrift und Text


@cache
def _breiten() -> dict:
    """Vorschub je Zeichen der drei Gewichte (aus `schrift/breiten.json`)."""
    return json.loads((SCHRIFT / "breiten.json").read_text(encoding="utf-8"))


def fuer_bild(text: str) -> str:
    """Nur Zeichen, die Inter zeichnen kann (sonst leere Kaestchen); ohne Steuerzeichen."""
    bekannt = _breiten()["400"]["breiten"]
    sauber = "".join(z for z in text if z >= " " and str(ord(z)) in bekannt)
    return " ".join(sauber.split()) or "?"


def breite(inhalt: str, groesse: float, gewicht: int = 400, sperr: float = 0.0) -> float:
    """Breite eines Textes in Punkten (Summe der Vorschuebe; nie schmaler als das Gerenderte)."""
    tabelle = _breiten()[str(gewicht)]
    zeichen, standard = tabelle["breiten"], tabelle["breiten"]["63"]  # "?" fuer Unbekanntes
    summe = sum(zeichen.get(str(ord(z)), standard) for z in inhalt)
    return summe * groesse / tabelle["einheiten"] + sperr * len(inhalt)


def kuerzen(inhalt: str, max_breite: float, groesse: float, gewicht: int = 400) -> str:
    """Kuerzt mit Auslassungszeichen, bis der Text passt (lange Discord-Namen und Titel)."""
    if breite(inhalt, groesse, gewicht) <= max_breite:
        return inhalt
    while inhalt and breite(inhalt + "…", groesse, gewicht) > max_breite:
        inhalt = inhalt[:-1]
    return inhalt.rstrip() + "…"


def text(
    x, y, inhalt, groesse, farbe, gewicht=400, anker="start", sperr=0.0, deckkraft=1.0, extra=""
) -> str:
    """Ein SVG-Text; der Inhalt wird maskiert (Namen und Titel sind fremde Eingaben)."""
    attr = f' text-anchor="{anker}"' if anker != "start" else ""
    attr += f' letter-spacing="{sperr}"' if sperr else ""
    attr += f' fill-opacity="{deckkraft}"' if deckkraft != 1 else ""
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-family="Inter" font-size="{groesse}" '
        f'font-weight="{gewicht}" fill="{farbe}"{attr}{extra}>{escape(inhalt)}</text>'
    )


def text_teile(x, y, teile, groesse) -> str:
    """Text aus Teilen mit eigener Farbe und Staerke: [(text, farbe, gewicht), ...]."""
    spans = "".join(f'<tspan fill="{f}" font-weight="{g}">{escape(t)}</tspan>' for t, f, g in teile)
    return f'<text x="{x:.1f}" y="{y:.1f}" font-family="Inter" font-size="{groesse}">{spans}</text>'


class Svg:
    """Sammelt Definitionen und Inhalt eines SVG-Bildes; vergibt eindeutige Kennungen. `teil` waehlt
    "grund" (teuer, nur vom Layout abhaengig), "inhalt" oder "alles".
    """

    def __init__(self, b: int, h: int, teil: str = "alles"):
        self.b, self.h, self.teil = b, h, teil
        self.defs: list[str] = [
            '<filter id="schatten" x="-30%" y="-30%" width="160%" height="180%">'
            '<feGaussianBlur stdDeviation="9"/></filter>'
            '<filter id="leuchten" x="-50%" y="-80%" width="200%" height="260%">'
            '<feGaussianBlur stdDeviation="7"/></filter>'
            '<linearGradient id="rand" x1="0" y1="0" x2="0" y2="1">'
            '<stop offset="0" stop-color="#fff" stop-opacity=".34"/>'
            '<stop offset=".3" stop-color="#fff" stop-opacity=".15"/>'
            '<stop offset="1" stop-color="#fff" stop-opacity=".09"/></linearGradient>'
            '<linearGradient id="glanz" x1="0" y1="0" x2=".6" y2="1">'
            '<stop offset="0" stop-color="#fff" stop-opacity=".07"/>'
            '<stop offset=".5" stop-color="#fff" stop-opacity="0"/></linearGradient>'
        ]
        self.teile: list[str] = []
        self.grund_uri = ""
        self._n = 0

    def neu_id(self, vor: str) -> str:
        """Eindeutige Kennung fuer Verlaeufe, Masken und Ausschnitte."""
        self._n += 1
        return f"{vor}{self._n}"

    def add(self, *teile: str) -> None:
        """Haengt Inhalt an (Namen, Zahlen, Pillen)."""
        if self.teil != "grund":
            self.teile.extend(teile)

    def add_grund(self, *teile: str) -> None:
        """Haengt Grund an (Hintergrund, Schatten, Glas)."""
        if self.teil != "inhalt":
            self.teile.extend(teile)

    def fertig(self) -> str:
        """Das ganze SVG als Text; im Inhalt-Teil liegt der fertige Grund als Bild ganz unten."""
        grund = (
            f'<image width="{self.b}" height="{self.h}" xlink:href="{self.grund_uri}"/>'
            if self.grund_uri
            else ""
        )
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            f'width="{self.b}" height="{self.h}" viewBox="0 0 {self.b} {self.h}">'
            f"<defs>{''.join(self.defs)}</defs>{grund}{''.join(self.teile)}</svg>"
        )


def rendern(svg: str, zoom: float = 2.0) -> bytes:
    """SVG zu PNG; doppelte Aufloesung fuer scharfe Schrift (Discord verkleinert)."""
    return bytes(
        resvg_py.svg_to_bytes(
            svg_string=svg, font_files=SCHRIFT_DATEIEN, skip_system_fonts=True, zoom=zoom
        )
    )


@lru_cache(maxsize=64)
def _grund_uri(svg_grund: str, zoom: float) -> str:
    """Rendert den Grund eines Layouts einmal und haelt ihn als PNG im Speicher."""
    return "data:image/png;base64," + base64.b64encode(rendern(svg_grund, zoom)).decode("ascii")


def bild(baue, daten: dict, zoom: float = 2.0) -> bytes:
    """Ein Glas-Bild in zwei Schritten: Grund aus dem Speicher, darueber den Inhalt."""
    grund = baue(daten, "grund").fertig()
    s = baue(daten, "inhalt")
    s.grund_uri = _grund_uri(grund, zoom)
    return rendern(s.fertig(), zoom)


# ---------------------------------------------------------------- Bausteine


def hintergrund(s: Svg) -> None:
    """Dunkler Grund mit vier Farbflecken."""
    g = s.neu_id("hg")
    s.defs.append(
        f'<linearGradient id="{g}" x1="0" y1="0" x2="1" y2="1"><stop offset="0" '
        'stop-color="#1d1224"/><stop offset=".6" stop-color="#241426"/>'
        '<stop offset="1" stop-color="#1a1020"/></linearGradient>'
    )
    s.add_grund(f'<rect width="{s.b}" height="{s.h}" fill="url(#{g})"/>')
    for cx, cy, farbe, deck, ende in FLECKEN:
        r = math.hypot(max(cx, 1 - cx), max(cy, 1 - cy))
        i = s.neu_id("fl")
        s.defs.append(
            f'<radialGradient id="{i}" cx="{cx}" cy="{cy}" r="{r:.3f}">'
            f'<stop offset="0" stop-color="{farbe}" stop-opacity="{deck}"/>'
            f'<stop offset="{ende}" stop-color="{farbe}" stop-opacity="0"/></radialGradient>'
        )
        s.add_grund(f'<rect width="{s.b}" height="{s.h}" fill="url(#{i})"/>')


def schatten(s: Svg, x, y, b, h, r, versatz=7, deck=0.42) -> None:
    """Weicher Schatten nur ausserhalb der Karte (wie CSS box-shadow); innen bleibt es klar."""
    m = s.neu_id("m")
    s.defs.append(
        f'<mask id="{m}" maskUnits="userSpaceOnUse" x="0" y="0" width="{s.b}" height="{s.h}">'
        f'<rect width="{s.b}" height="{s.h}" fill="#fff"/>'
        f'<rect x="{x}" y="{y}" width="{b}" height="{h}" rx="{r}" fill="#000"/></mask>'
    )
    s.add_grund(
        f'<g mask="url(#{m})"><rect x="{x}" y="{y + versatz}" width="{b}" height="{h}" rx="{r}" '
        f'fill="#000" fill-opacity="{deck}" filter="url(#schatten)"/></g>'
    )


def glaskarte(s: Svg, x, y, b, h, r=18, deck=0.075, milch_quelle: str | None = None) -> None:
    """Milchige Glaskarte: Schatten, (unscharfer Hintergrund), weisser Schleier, Lichtkante oben."""
    schatten(s, x, y, b, h, r)
    if milch_quelle:
        c = s.neu_id("c")
        s.defs.append(
            f'<clipPath id="{c}"><rect x="{x}" y="{y}" width="{b}" height="{h}" rx="{r}"/>'
            "</clipPath>"
        )
        s.add_grund(
            f'<g clip-path="url(#{c})"><use xlink:href="#{milch_quelle}" filter="url(#milch)"/></g>'
        )
    s.add_grund(
        f'<rect x="{x}" y="{y}" width="{b}" height="{h}" rx="{r}" fill="#fff" '
        f'fill-opacity="{deck}"/>',
        f'<rect x="{x}" y="{y}" width="{b}" height="{h}" rx="{r}" fill="url(#glanz)"/>',
        f'<rect x="{x + 0.5}" y="{y + 0.5}" width="{b - 1}" height="{h - 1}" rx="{r - 0.5}" '
        'fill="none" stroke="url(#rand)" stroke-width="1"/>',
    )


def heldenkarte(s: Svg, x, y, b, h, r=20) -> None:
    """Hervorgehobene Karte im Violett-Verlauf (wie "Letzter Kampf" in der App)."""
    g, gl = s.neu_id("held"), s.neu_id("heldglanz")
    s.defs.append(
        f'<linearGradient id="{g}" x1="0" y1="0" x2="1" y2="1"><stop offset="0" '
        'stop-color="#76306f"/><stop offset="1" stop-color="#431a60"/></linearGradient>'
        f'<radialGradient id="{gl}" cx=".08" cy="0" r=".9"><stop offset="0" stop-color="#d692b1" '
        'stop-opacity=".22"/><stop offset=".62" stop-color="#d692b1" stop-opacity="0"/>'
        "</radialGradient>"
    )
    schatten(s, x, y, b, h, r, versatz=8, deck=0.5)
    s.add_grund(
        f'<rect x="{x}" y="{y}" width="{b}" height="{h}" rx="{r}" fill="url(#{g})"/>',
        f'<rect x="{x}" y="{y}" width="{b}" height="{h}" rx="{r}" fill="url(#{gl})"/>',
        f'<rect x="{x + 0.5}" y="{y + 0.5}" width="{b - 1}" height="{h - 1}" rx="{r - 0.5}" '
        'fill="none" stroke="#ffdcf0" stroke-opacity=".38"/>',
    )


def pille(
    s: Svg, x, y_mitte, inhalt, art="neutral", groesse=9.5, anker="start", symbol_svg=""
) -> float:
    """Runde Pille; gibt die Breite zurueck. anker "end": x ist der rechte Rand."""
    fuell, fdeck, rand, rdeck, schrift = PILLEN[art]
    extra = 14 if symbol_svg else 0
    b = breite(inhalt, groesse, 600) + 14 + extra
    h = groesse + 8
    x0 = x - b if anker == "end" else x
    s.add(
        f'<rect x="{x0:.1f}" y="{y_mitte - h / 2:.1f}" width="{b:.1f}" height="{h}" '
        f'rx="{h / 2}" fill="{fuell}" fill-opacity="{fdeck}" stroke="{rand}" '
        f'stroke-opacity="{rdeck}"/>'
    )
    if symbol_svg:
        s.add(symbol_svg.format(x=x0 + 6, y=y_mitte - 5.5))
    s.add(text(x0 + 7 + extra, y_mitte + groesse * 0.36, inhalt, groesse, schrift, 600))
    return b


def symbol(name: str, x, y, px, farbe: str | None = None) -> str:
    """Eigenes Rollen-Symbol (32er-Raster)."""
    farbe = farbe or SYMBOL_FARBE[name]
    strich = f' stroke="{farbe}"' if name == "pfeil" else ""
    return (
        f'<g transform="translate({x:.1f} {y:.1f}) scale({px / 32:.4f})" fill="{farbe}"{strich}>'
        f"{SYMBOL_FORM[name]}</g>"
    )


def klassen_zeichen(klasse: str, x, y, px=26) -> str:
    """Klassen-Zeichen: getoentes Glasquadrat mit Rand und Kuerzel in Klassenfarbe."""
    kurz, f = klassen_zeichen_von(klasse)
    return (
        f'<rect x="{x}" y="{y}" width="{px}" height="{px}" rx="{px * 0.3:.1f}" fill="{f}" '
        f'fill-opacity=".2" stroke="{f}" stroke-opacity=".75"/>'
        + text(x + px / 2, y + px * 0.67, kurz, round(px * 0.42, 1), f, 800, "middle", -0.2)
    )


@cache
def _logo_uri() -> str:
    """Raidkompass-Logo als data:-Bild (eigene Datei des Servers)."""
    return "data:image/png;base64," + base64.b64encode(LOGO.read_bytes()).decode("ascii")


def logo_marke(s: Svg, x_rechts, y_grund) -> float:
    """Kleines Raidkompass-Logo mit Namen, rechtsbuendig; gibt den linken Rand zurueck."""
    w = breite("Raidkompass", 11, 600)
    c = s.neu_id("lc")
    x_logo = x_rechts - w - 20
    s.defs.append(
        f'<clipPath id="{c}"><rect x="{x_logo:.1f}" y="{y_grund - 11}" width="15" height="15" '
        'rx="4"/></clipPath>'
    )
    s.add_grund(
        f'<image x="{x_logo:.1f}" y="{y_grund - 11}" width="15" height="15" '
        f'clip-path="url(#{c})" xlink:href="{_logo_uri()}"/>',
        text(x_rechts, y_grund, "Raidkompass", 11, F["marke"], 600, "end"),
    )
    return x_logo


def gross_zahl(s: Svg, x, y, inhalt: str, groesse=32) -> None:
    """Grosse Zahl rechts im Kopf (Belegung, Bosse) mit weichem Leuchten."""
    s.add(
        text(
            x,
            y,
            inhalt,
            groesse,
            "#db96f7",
            800,
            "end",
            deckkraft=0.55,
            extra=' filter="url(#leuchten)"',
        ),
        text(x, y, inhalt, groesse, F["akzent_hell"], 800, "end"),
    )


# ---------------------------------------------------------------- Aufstellung (Post A)

PLATZ_H = 42
KOPF_H = 34  # Kopfzeile einer Gruppenkarte
LUECKE = 6  # zwischen Plaetzen
RAND_UNTEN = 10


def platz(s: Svg, x, y, b, a: dict, sprache: str, rang: str = "") -> None:
    """Ein belegter Platz: Klassen-Zeichen, Name, Spezialisierung, Rolle, "kann auch"."""
    s.add(
        f'<rect x="{x:.1f}" y="{y}" width="{b:.1f}" height="{PLATZ_H}" rx="12" fill="#fff" '
        'fill-opacity=".065" stroke="#fff" stroke-opacity=".11"/>',
        klassen_zeichen(a["klasse"], round(x + 8, 1), y + 8),
    )
    rechts = 0.0
    if a.get("lead"):
        lead = sp.t(sprache, "discord.lead")
        rechts = pille(s, x + b - 8, y + 14, lead, "akzent", 9.5, "end") + 6
    if rang:
        rechts = pille(s, x + b - 8, y + 14, rang, "neutral", 9.5, "end") + 6
    name = kuerzen(fuer_bild(a["name"]), b - 43 - 8 - rechts, 14, 600)
    s.add(text(x + 43, y + 19, name, 14, F["text"], 600))
    teile = [(a["spez"], F["gedaempft"], 400)]
    if gruppe_von(a["rolle"]) != "dps":
        teile.append((" · " + rolle_name(a["rolle"], sprache), F["gedaempft"], 400))
    kann = sp.t(sprache, "discord.kann")
    for k in a["kann"]:
        teile.append((f" · {kann} ", F["schwach"], 400))
        teile.append((rolle_name(k, sprache), SYMBOL_FARBE[ROLLEN[k]], 600))
    ganz = "".join(t for t, _, _ in teile)
    platz_b = b - 43 - 8
    if breite(ganz, 11) > platz_b:  # zu lang: ein gekuerzter Text in einer Farbe
        s.add(text(x + 43, y + 34, kuerzen(ganz, platz_b, 11), 11, F["gedaempft"]))
    else:
        s.add(text_teile(x + 43, y + 34, teile, 11))


def frei_platz(s: Svg, x, y, b, gruppe: str, sprache: str) -> None:
    """Freier Platz: leerer, gestrichelter Glas-Slot mit Plus (`gruppe`: ihr Name)."""
    s.add(
        f'<rect x="{x + 0.5:.1f}" y="{y + 0.5}" width="{b - 1:.1f}" height="{PLATZ_H - 1}" '
        'rx="12" fill="#fff" fill-opacity=".025" stroke="#fff" stroke-opacity=".38" '
        'stroke-dasharray="4 3"/>',
        f'<circle cx="{x + 21:.1f}" cy="{y + 21}" r="12" fill="none" stroke="{F["akzent_hell"]}" '
        'stroke-opacity=".8" stroke-width="1.4" stroke-dasharray="3 2.4"/>',
        f'<path d="M{x + 21:.1f} {y + 16}v10M{x + 16:.1f} {y + 21}h10" '
        f'stroke="{F["akzent_hell"]}" stroke-width="1.8" stroke-linecap="round"/>',
        text(x + 43, y + 19, sp.t(sprache, "discord.bild.frei"), 14, F["akzent_hell"], 600),
        text(
            x + 43, y + 34, sp.t(sprache, "discord.bild.gesucht", gruppe=gruppe), 11, F["gedaempft"]
        ),
    )


def _zeilen_hoehe(zeilen: int) -> int:
    """Hoehe einer Karte mit `zeilen` Plaetzen untereinander."""
    return KOPF_H + zeilen * PLATZ_H + (zeilen - 1) * LUECKE + RAND_UNTEN


def gruppe_platz_zahl(a: dict, gruppe: str) -> int:
    """Plaetze, die eine Gruppenkarte zeigt: Bedarf, mehr nur wenn mehr Leute dabei sind."""
    drin = sum(1 for p in a["dabei"] if p["gruppe"] == gruppe)
    return max(a["bedarf"].get(gruppe, 0), drin)


def gruppen_karte(s: Svg, a: dict, x, y, b, gruppe: str, spalten: int) -> int:
    """Glaskarte einer Rollengruppe mit belegten und freien Plaetzen; gibt die Hoehe zurueck."""
    drin = [p for p in a["dabei"] if p["gruppe"] == gruppe]
    bedarf = a["bedarf"].get(gruppe, 0)
    anzahl = gruppe_platz_zahl(a, gruppe)
    h = _zeilen_hoehe(math.ceil(anzahl / spalten))
    glaskarte(s, x, y, b, h)
    sprache = _sprache(a)
    name = gruppe_name(gruppe, sprache)
    s.add(
        symbol(GRUPPEN[gruppe], x + 12, y + 10, 14),
        text(x + 32, y + 22, name.upper(), 11, F["label"], 800, sperr=1),
    )
    frei = bedarf - len(drin)
    if frei > 0:
        stand = _t(a, "bild.gruppe_offen", drin=len(drin), bedarf=bedarf, frei=frei)
        pille(s, x + b - 12, y + 17, stand, "akzent", 10, "end")
    else:
        stand = _t(a, "bild.gruppe_voll", drin=len(drin), bedarf=bedarf)
        pille(s, x + b - 12, y + 17, stand, "gruen", 10, "end")
    pb = (b - 20 - (spalten - 1) * LUECKE) / spalten
    for i in range(anzahl):
        px = x + 10 + (i % spalten) * (pb + LUECKE)
        py = y + KOPF_H + (i // spalten) * (PLATZ_H + LUECKE)
        if i < len(drin):
            platz(s, px, py, pb, drin[i], sprache)
        else:
            frei_platz(s, px, py, pb, name, sprache)
    return h


def _bank_zeilen(a: dict, leute: list) -> int:
    """Zeilen einer Bank-Karte: hoechstens `bank_max` Leute, sonst eine Zeile "+n weitere"."""
    zeige = min(len(leute), a.get("bank_max", 4))
    return max(1, zeige) + (1 if len(leute) > zeige else 0)


def bank_hoehe(a: dict, leute: list) -> int:
    """Hoehe einer Karte "Warteliste" oder "Ersatz" (Zeile "+n weitere" ist niedriger)."""
    zeige = min(len(leute), a.get("bank_max", 4))
    weitere = len(leute) > zeige
    return _zeilen_hoehe(max(1, zeige)) + (22 if weitere else 0)


def bank_karte(s: Svg, a: dict, x, y, b, h, art: str) -> None:
    """Warteliste oder Ersatz (`art`): kleine Glaskarte mit Erklaerung und den ersten Eintraegen."""
    sprache = _sprache(a)
    leute = a[art]
    zeige = leute[: a.get("bank_max", 4)]
    glaskarte(s, x, y, b, h, deck=0.06)
    titel = bank_name(art, sprache).upper()
    s.add(
        text(x + 12, y + 22, f"{titel} · {len(leute)}", 11, F["label"], 800, sperr=1),
        text(x + b - 12, y + 22, _t(a, f"bild.{art}_kurz"), 10.5, F["schwach"], 400, "end"),
    )
    for i, p in enumerate(zeige):
        rang = _t(a, "bild.platz", n=i + 1) if art == "warteliste" else ""
        platz(s, x + 10, y + KOPF_H + i * (PLATZ_H + LUECKE), b - 20, p, sprache, rang)
    if not zeige:
        s.add(text(x + 14, y + 60, _t(a, "niemand"), 12, F["schwach"]))
    if len(leute) > len(zeige):
        y_rest = y + KOPF_H + len(zeige) * (PLATZ_H + LUECKE) + 8
        rest = _t(a, "bild.weitere", n=len(leute) - len(zeige))
        s.add(text(x + 14, y_rest, rest, 11, F["schwach"]))


def _layout(a: dict) -> dict:
    """Lage der Karten: links Heal und Boon-DPS, rechts DPS und darunter Warteliste und Ersatz.

    Gruppen ohne Plaetze fallen weg; ohne linke Spalte nimmt DPS die ganze Breite (drei Spalten).
    """
    links = [g for g in ("heal", "boon") if gruppe_platz_zahl(a, g)]
    y0 = 112
    if links:
        x_r, b_r, dps_spalten = 258, 406, 2
    else:
        x_r, b_r, dps_spalten = 16, 648, 3
    karten = []
    y = y0
    for g in links:
        h = _zeilen_hoehe(gruppe_platz_zahl(a, g))
        karten.append(("gruppe", g, 16, y, 232, h, 1))
        y += h + 10
    y_links = y
    y = y0
    if gruppe_platz_zahl(a, "dps"):
        h = _zeilen_hoehe(math.ceil(gruppe_platz_zahl(a, "dps") / dps_spalten))
        karten.append(("gruppe", "dps", x_r, y, b_r, h, dps_spalten))
        y += h + 10
    hb = max(bank_hoehe(a, a["warteliste"]), bank_hoehe(a, a["ersatz"]))
    halb = (b_r - 10) / 2
    karten.append(("warteliste", "", x_r, y, halb, hb, 0))
    karten.append(("ersatz", "", x_r + halb + 10, y, halb, hb, 0))
    y += hb + 10
    hoehe = max(y_links, y) + 20  # Platz fuer die Fusszeile
    return {"karten": karten, "hoehe": int(hoehe)}


def _zeit_und_lead(a: dict) -> str:
    """ "So 13.12. · 21:00 MEZ · Lead Kyrios"; ohne Ersteller (Konto geloescht) nur die Zeit."""
    if not a.get("lead"):
        return a["zeit"]
    return f"{a['zeit']} · {_t(a, 'lead')} {fuer_bild(a['lead'])}"


def _kopf_zeile(daten: dict, art: str, gilde: str) -> str:
    """Kopfzeile in Grossbuchstaben: "RAID-TERMIN · GILDE" (`art`: Schluessel unter `bild`)."""
    return f"{_t(daten, f'bild.{art}')} · {fuer_bild(gilde).upper()}"


def aufstellung(a: dict, teil: str = "alles") -> Svg:
    """Post A: die ganze Aufstellung als ein Glas-Bild, 680 Punkte breit."""
    lage = _layout(a)
    s = Svg(BREITE, lage["hoehe"], teil)
    hintergrund(s)
    heldenkarte(s, 16, 16, 648, 84)
    status = a.get("status", "offen")
    titel = kuerzen(fuer_bild(a["titel"]), 430, 23, 800)
    s.add(
        text(
            34,
            40,
            _kopf_zeile(a, "raid_termin", a["gilde"]),
            10.5,
            "#f3e3f5",
            600,
            sperr=1.2,
            deckkraft=0.88,
        ),
        text(34, 68, titel, 23, "#fbf4fd", 800),
        text(34, 89, kuerzen(_zeit_und_lead(a), 430, 13), 13, "#f1e6f3"),
    )
    if status == "abgesagt":  # Titel durchgestrichen
        s.add(
            f'<rect x="32" y="60" width="{breite(titel, 23, 800) + 4:.1f}" height="2.5" '
            f'fill="{F["rot"]}"/>'
        )
    plaetze = sum(a["bedarf"].values())
    gross_zahl(s, 646, 62, f"{len(a['dabei'])}/{plaetze}")
    frei = {g: n - sum(1 for p in a["dabei"] if p["gruppe"] == g) for g, n in a["bedarf"].items()}
    sprache = _sprache(a)
    offen = [
        _t(a, "bild.ein_frei", n=n, gruppe=gruppe_name(g, sprache))
        for g, n in frei.items()
        if n > 0
    ]
    if status == "abgesagt":
        pille(s, 646, 83, _t(a, "status.abgesagt"), "rot", 10.5, "end")
    elif status in ("laeuft", "vorbei"):
        pille(s, 646, 83, a.get("status_text") or _t(a, "status.vorbei"), "gelb", 10.5, "end")
    elif offen:
        gesamt = sum(n for n in frei.values() if n > 0)
        stand = offen[0] if len(offen) == 1 else _t(a, "bild.plaetze_frei", n=gesamt)
        pille(s, 646, 83, stand, "akzent", 10.5, "end")
    else:
        pille(s, 646, 83, _t(a, "bild.alle_belegt"), "gruen", 10.5, "end")
    for art, g, x, y, b, h, spalten in lage["karten"]:
        if art == "gruppe":
            gruppen_karte(s, a, x, y, b, g, spalten)
        else:
            bank_karte(s, a, x, y, b, h, art)
    # Fusszeile rechts: unten links legt Discord die Marke "ALT" ueber das Bild
    y_fuss = lage["hoehe"] - 12
    x_logo = logo_marke(s, 662, y_fuss)
    fuss = _t(a, "bild.stand", zeit=a["stand"])
    if a["abgemeldet"]:
        fuss = f"{_t(a, 'bild.abgemeldet', n=a['abgemeldet'])} · {fuss}"
    s.add(text(x_logo - 14, y_fuss, fuss, 11, F["schwach"], 400, "end"))
    return s


# ---------------------------------------------------------------- Banner (Rueckfall B)


def landschaft(s: Svg) -> str:
    """Eigene Stimmungs-Landschaft (Himmel, Mond, Bergketten, Turm, Nebel) als Gruppe.

    Die Sterne liegen in einer eigenen Gruppe: Das Milchglas verwischt nur die Landschaft.
    """
    zufall = random.Random(7)
    hg, mo, kf, km = s.neu_id("himmel"), s.neu_id("mond"), s.neu_id("kf"), s.neu_id("km")
    s.defs.append(
        f'<linearGradient id="{hg}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" '
        'stop-color="#150b1d"/><stop offset=".6" stop-color="#4a1f5c"/><stop offset="1" '
        'stop-color="#2a1232"/></linearGradient>'
        f'<radialGradient id="{mo}" cx=".5" cy=".5" r=".5"><stop offset="0" stop-color="#ffe3f4" '
        'stop-opacity=".5"/><stop offset=".3" stop-color="#e4b9f9" stop-opacity=".2"/>'
        '<stop offset="1" stop-color="#e4b9f9" stop-opacity="0"/></radialGradient>'
        f'<linearGradient id="{kf}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" '
        'stop-color="#7a3f8f"/><stop offset="1" stop-color="#3a1a48"/></linearGradient>'
        f'<linearGradient id="{km}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" '
        'stop-color="#3d1b4e"/><stop offset="1" stop-color="#1f0f27"/></linearGradient>'
        '<filter id="milch" filterUnits="userSpaceOnUse" x="-20" y="-20" width="720" height="240">'
        '<feGaussianBlur stdDeviation="10"/></filter>'
        '<filter id="nebel" x="-20%" y="-60%" width="140%" height="220%">'
        '<feGaussianBlur stdDeviation="7"/></filter>'
    )
    sterne = "".join(
        f'<circle cx="{zufall.uniform(0, 680):.0f}" cy="{zufall.uniform(4, 96):.0f}" '
        f'r="{zufall.choice((0.6, 0.8, 1.0, 1.3))}" fill="#fff" '
        f'fill-opacity="{zufall.uniform(0.3, 0.85):.2f}"/>'
        for _ in range(52)
    )
    s.defs.append(f'<g id="sterne">{sterne}</g>')

    def kette(spitzen, fuellung, deck, kante):
        punkte = " ".join(f"L{x} {y}" for x, y in spitzen)
        linie = "M" + " L".join(f"{x} {y}" for x, y in spitzen)
        return (
            f'<path d="M0 200 {punkte} L680 200Z" fill="{fuellung}" fill-opacity="{deck}"/>'
            f'<path d="{linie}" fill="none" stroke="#f0c9fb" stroke-opacity="{kante}" '
            'stroke-width="1.2" stroke-linejoin="round"/>'
        )

    fern = [
        (0, 112),
        (48, 84),
        (92, 104),
        (150, 66),
        (205, 98),
        (262, 78),
        (320, 106),
        (372, 74),
        (430, 100),
        (486, 62),
        (540, 96),
        (598, 72),
        (650, 98),
        (680, 86),
    ]
    mitte = [
        (0, 140),
        (64, 116),
        (118, 136),
        (186, 102),
        (244, 132),
        (306, 112),
        (372, 140),
        (436, 108),
        (500, 134),
        (566, 110),
        (626, 136),
        (680, 118),
    ]
    nah = [
        (0, 172),
        (80, 152),
        (160, 172),
        (246, 150),
        (334, 176),
        (430, 154),
        (522, 174),
        (604, 156),
        (680, 170),
    ]
    turm = (
        '<path d="M452 132 L452 62 L448 62 L458 30 L468 62 L464 62 L464 132Z M436 140 L436 86 '
        f'L433 86 L441 68 L449 86 L446 86 L446 140Z" fill="url(#{km})"/>'
        '<rect x="456" y="72" width="4" height="8" rx="2" fill="#ffd9a8" fill-opacity=".9"/>'
        '<circle cx="458" cy="76" r="9" fill="#ffd9a8" fill-opacity=".14"/>'
    )
    s.defs.append(
        f'<g id="landschaft"><rect width="680" height="200" fill="url(#{hg})"/>'
        f'<circle cx="452" cy="40" r="62" fill="url(#{mo})"/>'
        '<circle cx="452" cy="40" r="17" fill="#f6dcef" fill-opacity=".92"/>'
        '<circle cx="460" cy="35" r="14.5" fill="#2a1534" fill-opacity=".42"/>'
        + kette(fern, f"url(#{kf})", 0.6, 0.30)
        + '<ellipse cx="220" cy="112" rx="240" ry="14" fill="#e9c6f5" fill-opacity=".10" '
        'filter="url(#nebel)"/>'
        + turm
        + kette(mitte, f"url(#{km})", 0.97, 0.22)
        + '<ellipse cx="480" cy="150" rx="260" ry="12" fill="#e9c6f5" fill-opacity=".09" '
        'filter="url(#nebel)"/>' + kette(nah, "#211029", 1, 0.14) + "</g>"
    )
    return "landschaft"


def ring(s: Svg, cx, cy, r, anteil: float) -> None:
    """Fortschrittsring im Verlauf der App (Blau, Indigo, Violett)."""
    g = s.neu_id("ring")
    s.defs.append(
        f'<linearGradient id="{g}" x1="0" y1="1" x2="1" y2="0"><stop offset="0" '
        'stop-color="#5793bd"/><stop offset=".55" stop-color="#8a5bc0"/><stop offset="1" '
        'stop-color="#e4b9f9"/></linearGradient>'
    )
    umfang = 2 * math.pi * r
    s.add(
        f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="#fff" stroke-opacity=".14" '
        'stroke-width="7"/>',
        f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="url(#{g})" stroke-width="7" '
        f'stroke-linecap="round" stroke-dasharray="{umfang * anteil:.1f} {umfang:.1f}" '
        f'transform="rotate(-90 {cx} {cy})"/>',
    )


def banner(a: dict, teil: str = "alles") -> Svg:
    """Rueckfall B: Kopfbild 680 x 200 mit Titel, Zeit, Lead, Belegung und eigener Landschaft."""
    s = Svg(BREITE, 200, teil)
    quelle = landschaft(s)
    s.add_grund(f'<use xlink:href="#{quelle}"/>', '<use xlink:href="#sterne"/>')
    # Karte endet bei y 152: unten links legt Discord die Marke "ALT" ueber das Bild
    glaskarte(s, 18, 16, 404, 136, r=22, deck=0.10, milch_quelle=quelle)
    s.add(
        text(38, 42, _kopf_zeile(a, "raid_termin", a["gilde"]), 10.5, F["label"], 600, sperr=1.2),
        text(38, 72, kuerzen(fuer_bild(a["titel"]), 370, 25, 800), 25, "#fbf4fd", 800),
        text(38, 96, a["zeit"], 13, F["text"], 600),
    )
    plaetze = sum(a["bedarf"].values())
    x = 38.0
    pillen = [_t(a, "bild.plaetze", n=plaetze)]
    if a.get("lead"):
        pillen.insert(0, f"{_t(a, 'lead')} {kuerzen(fuer_bild(a['lead']), 160, 11, 600)}")
    for inhalt in pillen:
        x += pille(s, x, 126, inhalt, "neutral", 11) + 6
    belegt = len(a["dabei"])
    glaskarte(s, 512, 24, 150, 150, r=75, deck=0.10, milch_quelle=quelle)
    ring(s, 587, 99, 58, min(1.0, belegt / max(1, plaetze)))
    s.add(
        text(
            587,
            104,
            f"{belegt}/{plaetze}",
            28,
            "#db96f7",
            800,
            "middle",
            deckkraft=0.5,
            extra=' filter="url(#leuchten)"',
        ),
        text(587, 104, f"{belegt}/{plaetze}", 28, "#fbf4fd", 800, "middle"),
        text(587, 124, _t(a, "bild.dabei"), 10, F["label"], 600, "middle", sperr=1.2),
    )
    return s


# ---------------------------------------------------------------- Rueckblick


def stern(cx, cy, r, farbe) -> str:
    """Eigener fuenfzackiger Stern (Bestzeit)."""
    punkte = []
    for i in range(10):
        w = -math.pi / 2 + i * math.pi / 5
        rr = r if i % 2 == 0 else r * 0.45
        punkte.append(f"{cx + rr * math.cos(w):.2f},{cy + rr * math.sin(w):.2f}")
    return f'<polygon points="{" ".join(punkte)}" fill="{farbe}"/>'


def boss_kachel(s: Svg, x, y, b, h, boss: dict, r: dict) -> None:
    """Eine Boss-Kachel: Kill mit Zeit (und Bestzeit) oder kein Kill mit Fortschritt."""
    best = bool(boss.get("vorher"))
    glaskarte(s, x, y, b, h, r=16, deck=0.07)
    if best:
        s.add(
            f'<rect x="{x + 0.5:.1f}" y="{y + 0.5}" width="{b - 1:.1f}" height="{h - 1}" '
            'rx="15.5" fill="#e8c46a" fill-opacity=".07" stroke="#e8c46a" stroke-opacity=".65"/>'
        )
    # Lange Namen ("Statue of Darkness (Augen)", "... (CM)") erst kleiner, dann gekuerzt.
    groesse = 13 if breite(boss["name"], 13, 600) <= b - 50 else 11.5
    s.add(
        text(x + 14, y + 22, kuerzen(boss["name"], b - 50, groesse, 600), groesse, F["text"], 600)
    )
    cx, cy = x + b - 22, y + 18
    versuche = (
        _t(r, "rueckblick.versuch")
        if boss["versuche"] == 1
        else _t(r, "rueckblick.versuche", n=boss["versuche"])
    )
    if boss["kill"]:
        s.add(
            f'<circle cx="{cx:.1f}" cy="{cy}" r="9" fill="#1a2e22" stroke="#7bdd85" '
            'stroke-opacity=".6"/>',
            f'<path d="M{cx - 4:.1f} {cy} l3 3 l5.5 -6" fill="none" stroke="#7bdd85" '
            'stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
            text(x + 14, y + 54, boss["zeit"], 24, F["gelb"] if best else F["akzent_hell"], 800),
            text(x + 14, y + 71, versuche, 10.5, F["schwach"]),
        )
        if best:
            pille(
                s,
                x + b - 12,
                y + 50,
                _t(r, "rueckblick.bestzeit"),
                "gelb",
                10,
                "end",
                symbol_svg='<g transform="translate({x} {y})">'
                + stern(5.5, 5.5, 5.5, F["gelb"])
                + "</g>",
            )
            s.add(
                text(
                    x + b - 12,
                    y + 71,
                    _t(r, "bild.vorher", zeit=boss["vorher"]),
                    10.5,
                    F["schwach"],
                    400,
                    "end",
                )
            )
    else:
        s.add(
            f'<circle cx="{cx:.1f}" cy="{cy}" r="9" fill="#351a22" stroke="#f0909c" '
            'stroke-opacity=".6"/>',
            f'<path d="M{cx - 3.5:.1f} {cy - 3.5} l7 7 M{cx + 3.5:.1f} {cy - 3.5} l-7 7" '
            'stroke="#f0909c" stroke-width="2" stroke-linecap="round"/>',
            text(x + 14, y + 52, _t(r, "bild.kein_kill"), 15, F["rot"], 800),
            text(
                x + 14,
                y + 71,
                kuerzen(f"{versuche} · {boss.get('weit', '')}".rstrip(" ·"), b - 28, 10.5),
                10.5,
                F["schwach"],
            ),
        )


def _rueckblick_zeile(r: dict, besten: int, wort: str) -> str:
    """ "2 h 41 min · 10 Spieler · 2 neue Bestzeiten" (plus "· 1 weiterer Kampf")."""
    zeile = _t(r, "bild.spieler", dauer=r["dauer"], spieler=r["spieler"], besten=besten, wort=wort)
    weitere = r.get("weitere") or 0
    if weitere:
        mehr = (
            _t(r, "rueckblick.ein_kampf")
            if weitere == 1
            else _t(r, "rueckblick.kaempfe", n=weitere)
        )
        zeile += f" · {mehr}"
    return kuerzen(zeile, 470, 13)


def rueckblick(r: dict, teil: str = "alles") -> Svg:
    """Rueckblick: Kopf mit Zahlen, eine Kachel je Boss (drei je Zeile), ohne Namen von Spielern.
    Das Bild waechst nach unten, das Schema erlaubt hoechstens 40 Bosse.
    """
    bosse = r["bosse"]
    zeilen = max(1, math.ceil(len(bosse) / 3))
    hoehe = 112 + zeilen * 92 + 22
    s = Svg(BREITE, hoehe, teil)
    hintergrund(s)
    heldenkarte(s, 16, 16, 648, 84)
    kills = sum(1 for b in bosse if b["kill"])
    besten = sum(1 for b in bosse if b.get("vorher"))
    wort = _t(r, "rueckblick.bestzeit" if besten == 1 else "rueckblick.bestzeiten")
    s.add(
        text(
            34,
            40,
            _kopf_zeile(r, "rueckblick", f"{r['datum_kurz']} · {r['gilde']}"),
            10.5,
            "#f3e3f5",
            600,
            sperr=1.2,
            deckkraft=0.88,
        ),
        text(34, 68, kuerzen(fuer_bild(r["titel"]), 420, 23, 800), 23, "#fbf4fd", 800),
        text(34, 89, _rueckblick_zeile(r, besten, wort), 13, "#f1e6f3"),
        text(
            646,
            85,
            _t(r, "bild.bosse_gelegt"),
            10.5,
            "#f3e3f5",
            600,
            "end",
            sperr=1.2,
            deckkraft=0.88,
        ),
    )
    gross_zahl(s, 646, 60, f"{kills}/{len(bosse)}")
    b, h = (648 - 20) / 3, 82
    for i, boss in enumerate(bosse):
        boss_kachel(s, 16 + (i % 3) * (b + 10), 112 + (i // 3) * (h + 10), b, h, boss, r)
    x_logo = logo_marke(s, 662, hoehe - 12)
    s.add_grund(
        text(
            x_logo - 14,
            hoehe - 12,
            _t(r, "bild.fuss_rueckblick"),
            11,
            F["schwach"],
            400,
            "end",
        )
    )
    return s


# ---------------------------------------------------------------- App-Emojis (128 x 128)


def _emoji_kachel(s: Svg, farbe: str) -> None:
    """Glas-Kachel eines Emojis: dunkles Violett, Ton der Farbe, Glanz oben, Rand in der Farbe."""
    g, gl = s.neu_id("eg"), s.neu_id("egl")
    s.defs.append(
        f'<linearGradient id="{g}" x1="0" y1="0" x2="1" y2="1"><stop offset="0" '
        f'stop-color="{farbe}" stop-opacity=".42"/><stop offset=".55" stop-color="#3a2342"/>'
        '<stop offset="1" stop-color="#1d1224"/></linearGradient>'
        f'<linearGradient id="{gl}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" '
        'stop-opacity=".30"/><stop offset="1" stop-color="#fff" stop-opacity="0"/>'
        "</linearGradient>"
    )
    s.add(
        '<rect x="4" y="4" width="120" height="120" rx="32" fill="#2a1d31"/>',
        f'<rect x="4" y="4" width="120" height="120" rx="32" fill="url(#{g})"/>',
        '<path d="M36 6h56a30 30 0 0 1 30 30v14c-30 10-80 12-116 0v-14a30 30 0 0 1 30-30z" '
        f'fill="url(#{gl})"/>',
        f'<rect x="6.5" y="6.5" width="115" height="115" rx="30" fill="none" stroke="{farbe}" '
        'stroke-opacity=".9" stroke-width="5"/>',
    )


def emoji_klasse(klasse: str) -> str:
    """App-Emoji einer Klasse: Glas-Kachel mit Kuerzel."""
    kurz, farbe = klassen_zeichen_von(klasse)
    s = Svg(128, 128)
    _emoji_kachel(s, farbe)
    s.add(text(64, 86, kurz, 58, farbe, 800, "middle", -1.5))
    return s.fertig()


def emoji_rolle(name: str) -> str:
    """App-Emoji eines Rollen-Symbols: Glas-Kachel mit eigenem Symbol."""
    s = Svg(128, 128)
    _emoji_kachel(s, SYMBOL_FARBE[name])
    s.add(symbol(name, 22, 22, 84))
    return s.fertig()


def emoji_frei() -> str:
    """App-Emoji fuer einen freien Platz: gestrichelte, leere Kachel mit Plus."""
    s = Svg(128, 128)
    s.add(
        '<rect x="10" y="10" width="108" height="108" rx="30" fill="#e4b9f9" fill-opacity=".10" '
        'stroke="#e4b9f9" stroke-width="6" stroke-dasharray="16 11"/>',
        '<path d="M64 40v48M40 64h48" stroke="#e4b9f9" stroke-width="10" stroke-linecap="round"/>',
    )
    return s.fertig()


def emoji_svgs() -> dict[str, str]:
    """Alle App-Emojis als SVG; Name wie bei Discord (`rk_<kuerzel>`, `rk_<symbol>`, `rk_frei`)."""
    svgs = {anzeige.emoji_klasse(k): emoji_klasse(k) for k in KLASSEN_FARBE}
    svgs.update({anzeige.emoji_symbol(name): emoji_rolle(name) for name in SYMBOL_FARBE})
    svgs["rk_frei"] = emoji_frei()
    return svgs


ARTEN = {"aufstellung": aufstellung, "banner": banner, "rueckblick": rueckblick}


def zeichnen(art: str, daten: dict, zoom: float = 2.0) -> bytes:
    """Ein Bild der Art `aufstellung`, `banner` oder `rueckblick` als PNG (im Arbeitsprozess)."""
    return bild(ARTEN[art], daten, zoom)


BEISPIEL = ORDNER / "glas_beispiel.json"


def probe(ordner: Path | None = None) -> dict[str, dict]:
    """Zeichnet jede Art mit Beispieldaten und misst Zeit und Groesse. Fuer das Server-Image:
    `python -m coach_server.glas_bild probe [ordner]` beweist, dass resvg und die Schrift dort
    laufen.
    """
    beispiel = json.loads(BEISPIEL.read_text(encoding="utf-8"))
    ergebnis = {}
    for art in ARTEN:
        zeiten = []
        for _ in range(2):
            start = time.perf_counter()
            png = zeichnen(art, beispiel[art])
            zeiten.append(round(time.perf_counter() - start, 2))
        if ordner is not None:
            ordner.mkdir(parents=True, exist_ok=True)
            (ordner / f"{art}.png").write_bytes(png)
        ergebnis[art] = {"kalt_s": zeiten[0], "warm_s": zeiten[1], "kb": len(png) // 1024}
    return ergebnis


if __name__ == "__main__":
    import sys

    if sys.argv[1:2] != ["probe"]:
        sys.exit("Aufruf: python -m coach_server.glas_bild probe [ordner]")
    print(json.dumps(probe(Path(sys.argv[2]) if len(sys.argv) > 2 else None)))

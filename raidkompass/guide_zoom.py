"""Bildausschnitt je Szene einer Guide-Karte: er umfasst Hauptobjekte und Gefahren, mit Rand und nur
in festen Zoomstufen, damit die Karte zwischen Schritten ruhig bleibt. Ist er nicht lesbar
(verdeckte Figuren, zu kleine Flaechen), wird er zur Detailansicht um Du, Gruppe, Boss und Ziel.
`rang: "neben"` zaehlt nie. Verbindlich ist die Messung im Browser.
"""

from __future__ import annotations

import math

from raidkompass import guide_ansicht

# Bildbreite und Rand der Engine in Bild-Einheiten (arena_grund.js BREITE, RAND).
BREITE, RAND = 100, 8
HAUPT, UEBERSICHT = "haupt", "uebersicht"
# Diese Figuren zeichnet die Engine zuerst, damit Du, Gruppe und Spieler nie unter ihnen liegen.
GROSSE_FIGUREN = ("boss", "add", "verbuendet")
KLEINE_FIGUREN = ("du", "spieler", "gruppe")
# Um diese Objekte baut sich die Detailansicht.
KERN = ("du", "gruppe", "boss", "ziel")
FLAECHEN = ("kreis", "ring", "kugel", "bodenfeld", "kegel", "keile")


# ------------------------------------------------------------------ Geometrie


def _rahmen(rechtecke: list) -> list[float] | None:
    """Kleinster Rahmen [x0, y0, x1, y1] um alle Rechtecke; None ohne Rechteck."""
    if not rechtecke:
        return None
    return [
        min(r[0] for r in rechtecke),
        min(r[1] for r in rechtecke),
        max(r[2] for r in rechtecke),
        max(r[3] for r in rechtecke),
    ]


def _innen(punkt, rahmen) -> bool:
    return rahmen[0] <= punkt[0] <= rahmen[2] and rahmen[1] <= punkt[1] <= rahmen[3]


def _schnitt(a, b) -> float:
    """Flaeche, die zwei Rechtecke [x0, y0, x1, y1] gemeinsam haben."""
    breit = min(a[2], b[2]) - max(a[0], b[0])
    hoch = min(a[3], b[3]) - max(a[1], b[1])
    return max(0.0, breit) * max(0.0, hoch)


class Arena:
    """Was der Zoom von der aufgeloesten Arena braucht: Rechteck, Drehung, Einschuebe, Formen."""

    def __init__(self, arena: dict) -> None:
        self.rechteck = guide_ansicht._rechteck(arena.get("rechteck")) or [0, 0, 1000, 1000]
        self.drehung = guide_ansicht._zahl(arena.get("drehung"), -360, 360) or 0
        breit, hoch = self.rechteck[2] - self.rechteck[0], self.rechteck[3] - self.rechteck[1]
        self.lang = max(breit, hoch)
        self.verhaeltnis = self.lang / min(breit, hoch)
        self.formen = [f for f in guide_ansicht._liste(arena.get("formen")) if isinstance(f, dict)]
        self.einschuebe = [
            (f["mitte"], f["r"])
            for f in self.formen
            if f.get("art") == "einschub"
            and guide_ansicht._weltpunkt(f.get("mitte"))
            and guide_ansicht._zahl(f.get("r"), 1)
        ]

    def im_einschub(self, punkt) -> bool:
        """Liegt der Weltpunkt im Kreis eines Einschubs (die Engine zeichnet ihn in einer Ecke)?"""
        return any(math.dist(punkt, m) <= r for m, r in self.einschuebe)

    def massstab(self, rahmen) -> tuple[float, float]:
        """(Bild-Einheiten je Welt-Einheit, Bildbreite in Einheiten) wie `projektion` der Engine."""
        x0, y0, x1, y1 = rahmen or self.rechteck
        cos, sin = math.cos(math.radians(self.drehung)), math.sin(math.radians(self.drehung))
        breit = abs((x1 - x0) * cos) + abs((y1 - y0) * sin)
        hoch = abs((x1 - x0) * sin) + abs((y1 - y0) * cos)
        m = (BREITE - 2 * RAND) / max(breit, hoch)
        return m, breit * m + 2 * RAND

    def formen_rahmen(self, gefahr: list) -> list:
        """Ausdehnung der Arena-Formen, die den Ausschnitt mitbestimmen: Gefahr in der Szene und
        Sektoren (dort ist die Arena selbst die Information).
        """
        ids = {g for g in gefahr if isinstance(g, str)}
        aus = []
        for f in self.formen:
            teile = [guide_ansicht.text(guide_ansicht._feld(t, "id")) for t in f.get("teile") or []]
            gefahr_ = guide_ansicht.text(f.get("id")) in ids or ids.intersection(teile)
            if not gefahr_ and f.get("art") != "sektoren":
                continue
            mitte, r = f.get("mitte"), guide_ansicht._zahl(f.get("r"), 1)
            if guide_ansicht._weltpunkt(mitte) and r:
                aus.append([mitte[0] - r, mitte[1] - r, mitte[0] + r, mitte[1] + r])
            punkte = guide_ansicht._liste(f.get("punkte"))
            punkte = [p for p in punkte if guide_ansicht._weltpunkt(p)]
            if punkte:
                aus.append(_rahmen([[*p, *p] for p in punkte]))
        return aus


# ------------------------------------------------------------------ Objekte


def anker(objekt: dict):
    """Weltpunkt, an dem die Engine ein Objekt prueft und zeichnet (`BAUSTEINE` in arena_teile.js),
    oder None."""
    art = objekt.get("art")
    feld = guide_ansicht.ANKER.get(art, "ort") if isinstance(art, str) else "ort"
    punkt = objekt.get(feld)
    if punkt is None and art == "bodenfeld":
        punkt = (guide_ansicht._liste(objekt.get("punkte")) or [None])[0]
    return punkt if guide_ansicht._weltpunkt(punkt) else None


def _zaehlt(objekt, arena: Arena) -> bool:
    """Hauptobjekt mit Ort ausserhalb der Einschuebe (nur solche bestimmen den Ausschnitt)."""
    punkt = anker(objekt) if isinstance(objekt, dict) else None
    return punkt is not None and objekt.get("rang") == HAUPT and not arena.im_einschub(punkt)


def _figur_kasten(objekt: dict, figuren: dict) -> tuple[float, float, float] | None:
    """(Breite, Hoehe, Versatz nach unten) der Figur in Bild-Einheiten wie `figur` der Engine."""
    art = objekt.get("art")
    kasten = figuren["kasten"]
    if art in KLEINE_FIGUREN:
        return tuple(kasten[art])
    if art not in GROSSE_FIGUREN:
        return None
    groesse = objekt.get("groesse")
    faktor = figuren["groessen"].get(groesse, 1) if isinstance(groesse, str) else 1
    # Boss und Gegner mit Einzelmarke haben den Kasten der Boss-Figur (markeFigur der Engine);
    # Verbuendete haben den Kasten eines Gegners.
    if art == "boss" or "marke" in objekt:
        b, h, dy = kasten["boss"]
        s = figuren["boss"] * faktor
    else:
        b, h, dy = kasten["add"]
        klein = objekt.get("silhouette") == "klein"
        s = (figuren["add_klein"] if klein else figuren["add"]) * faktor
    return b * s, h * s, dy * s


def ueberdeckungen(objekte: list, arena: Arena, rahmen, figuren: dict) -> list[dict]:
    """Je Paar von Hauptfiguren der Anteil des Kastens, den die spaetere Figur verdeckt: [{unten,
    oben, anteil, abstand, welt}].
    """
    m, _ = arena.massstab(rahmen)
    cos, sin = math.cos(math.radians(arena.drehung)), math.sin(math.radians(arena.drehung))
    figur = []
    for i, o in enumerate(objekte):
        kasten = _figur_kasten(o, figuren) if _zaehlt(o, arena) else None
        if kasten:
            x, y = anker(o)
            # Bild: x nach rechts, y nach unten, gedreht wie die Engine.
            bx, by = (x * cos - y * sin) * m, -(x * sin + y * cos) * m
            b, h, dy = kasten
            figur.append((i, [bx - b / 2, by + dy - h / 2, bx + b / 2, by + dy + h / 2], (bx, by)))
    figur.sort(key=lambda f: objekte[f[0]].get("art") not in GROSSE_FIGUREN)
    aus = []
    for k, (i, unten, pi) in enumerate(figur):
        flaeche = (unten[2] - unten[0]) * (unten[3] - unten[1])
        for j, oben, pj in figur[k + 1 :]:
            aus.append(
                {
                    "unten": i,
                    "oben": j,
                    "anteil": _schnitt(unten, oben) / flaeche,
                    "abstand": math.dist(pi, pj),
                    "welt": math.dist(anker(objekte[i]), anker(objekte[j])),
                }
            )
    return aus


def flaechen_px(objekte: list, arena: Arena, rahmen, px: float) -> list[tuple[int, float]]:
    """Radius jeder Hauptflaeche in Bildschirm-Pixeln bei Kartenbreite `px`: [(index, r_px)]."""
    m, breite = arena.massstab(rahmen)
    aus = []
    for i, o in enumerate(objekte):
        r = guide_ansicht._zahl(o.get("r"), 1) if isinstance(o, dict) else None
        if r and o.get("art") in FLAECHEN and "punkte" not in o and _zaehlt(o, arena):
            aus.append((i, r * m * px / breite))
    return aus


# ------------------------------------------------------------------ Ausschnitt


class Zoom:
    """Ausschnitt-Regeln fuer eine Arena mit den Werten aus `skizze` (guide_regeln.json)."""

    def __init__(self, arena: dict, skizze: dict) -> None:
        self.arena = Arena(arena)
        self.cfg = skizze["zoom"]
        self.figuren = skizze["figuren"]
        self.px = skizze["px_min"]
        self.stufen = sorted({*(s for s in self.cfg["stufen"] if 0 < s < 1), 1})

    def stufe(self, inhalt) -> float:
        """Kleinste Stufe, in die der Inhalt [x0, y0, x1, y1] mit Rand passt (1 = ganze Arena)."""
        rand = 1 - 2 * self.cfg["rand_anteil"]
        noetig = max(inhalt[2] - inhalt[0], inhalt[3] - inhalt[1]) / rand
        return next((s for s in self.stufen if s * self.arena.lang >= noetig), 1)

    def rahmen(self, inhalt, stufe: float) -> list | None:
        """Ausschnitt der Stufe um die Mitte des Inhalts, in der Arena gehalten; None = ganz."""
        if stufe >= 1:
            return None
        rand = 1 - 2 * self.cfg["rand_anteil"]
        breit, hoch = inhalt[2] - inhalt[0], inhalt[3] - inhalt[1]
        lang = stufe * self.arena.lang
        # Nicht schmaler als die Arena selbst: die Karte behaelt ihre Hoehe und springt weniger.
        schmal = min(self.cfg["seitenverhaeltnis_max"], self.arena.verhaeltnis)
        kurz = max(min(breit, hoch) / rand, lang / schmal)
        w, h = (lang, kurz) if breit >= hoch else (kurz, lang)
        r = self.arena.rechteck
        # Nie hoeher als breit, solange die Arena es nicht ist: die Fensterhoehe begrenzt die
        # Kartenbreite (guide_seite.css), eine hohe Karte passte nicht unter Rollen und Satz.
        if r[2] - r[0] >= r[3] - r[1]:
            w = max(w, h)
        w, h = min(w, r[2] - r[0]), min(h, r[3] - r[1])
        # Mitte des Inhalts, so verschoben, dass der Ausschnitt in der Arena bleibt.
        cx = min(max((inhalt[0] + inhalt[2]) / 2, r[0] + w / 2), r[2] - w / 2)
        cy = min(max((inhalt[1] + inhalt[3]) / 2, r[1] + h / 2), r[3] - h / 2)
        return [cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2]

    def probleme(self, objekte: list, rahmen) -> list[str]:
        """Lesbarkeits-Probleme eines Ausschnitts (leer = lesbar), ohne die, die kein Zoom loest."""
        aus = [
            f"Figur {u['unten']} zu {u['anteil']:.0%} unter Figur {u['oben']}"
            for u in ueberdeckungen(objekte, self.arena, rahmen, self.figuren)
            if u["anteil"] > self.cfg["ueberdeckung_max"] and u["welt"] >= self.cfg["zusammen_welt"]
        ]
        klein = self.stufen[0] * self.arena.lang
        mindest = self.cfg["flaeche_r_min_px"]
        erreichbar = dict(flaechen_px(objekte, self.arena, [0, 0, klein, klein], self.px))
        aus += [
            f"Flaeche {i} nur {r:.0f} px"
            for i, r in flaechen_px(objekte, self.arena, rahmen, self.px)
            if r < mindest <= erreichbar[i]
        ]
        return aus

    def inhalt(self, szene: dict) -> list | None:
        """Rahmen um Hauptobjekte und bestimmende Arena-Formen der Szene (None ohne Inhalt)."""
        objekte = [o for o in szene["objekte"] if _zaehlt(o, self.arena) and o.get("ausdehnung")]
        return _rahmen(
            [o["ausdehnung"] for o in objekte]
            + self.arena.formen_rahmen(guide_ansicht._liste(szene.get("gefahr")))
        )

    def szene(self, szene: dict) -> tuple[list | None, bool]:
        """(Ausschnitt, Detail) fuer eine Szene ohne handgesetzten Ausschnitt."""
        objekte = szene["objekte"]
        inhalt = self.inhalt(szene)
        if inhalt is None:
            return None, False
        stufe = self.stufe(inhalt)
        rahmen = self.rahmen(inhalt, stufe)
        kern = _rahmen(
            [
                o["ausdehnung"]
                for o in objekte
                if _zaehlt(o, self.arena) and o.get("art") in KERN and o.get("ausdehnung")
            ]
        )
        if kern is None or not self.probleme(objekte, rahmen):
            return rahmen, False
        # Groesste kleinere Stufe um den Kern, die lesbar ist.
        for s in reversed([s for s in self.stufen if self.stufe(kern) <= s < stufe]):
            detail = self.rahmen(kern, s)
            if not self.probleme(objekte, detail):
                return detail, True
        return rahmen, False


def _rang_setzen(szene: dict, arena: Arena) -> None:
    """Bei einem Ausschnitt stehen Nebenobjekte und Objekte, deren Ort ausserhalb liegt, nur in der
    Uebersicht (Orte in Einschueben bleiben, die Engine zeichnet sie in ihrer Ecke)."""
    rahmen = szene.get("ausschnitt")
    for o in szene["objekte"]:
        punkt = anker(o) if isinstance(o, dict) and rahmen else None
        if punkt and arena.im_einschub(punkt):
            continue
        if punkt and (o.get("rang") == guide_ansicht.NEBEN or not _innen(punkt, rahmen)):
            o["rang"] = UEBERSICHT


def _gemeinsam(zoom: Zoom, szenen: list[dict]):
    """Ein Ausschnitt fuer alle Rollen des Schritts, wenn er fuer jede lesbar ist und keine Rolle
    vergroessert, sonst False."""
    inhalte = [i for i in (zoom.inhalt(s) for s in szenen) if i is not None]
    if not inhalte:
        return False
    alle = _rahmen(inhalte)
    stufe = zoom.stufe(alle)
    if any(zoom.stufe(i) < stufe for i in inhalte):
        return False
    rahmen = zoom.rahmen(alle, stufe)
    if any(zoom.probleme(s["objekte"], rahmen) for s in szenen):
        return False
    return rahmen


def schritt(szenen: dict, alles: dict, arena: dict, skizze: dict) -> None:
    """Setzt `ausschnitt`, `detail` und den Rang "uebersicht" in allen Szenen eines Schritts. Ohne
    `skizze.zoom` bleibt es beim handgesetzten Ausschnitt.
    """
    if "zoom" in skizze:
        zoom = Zoom(arena, skizze)
        eigene = {}
        for name, szene in [*szenen.items(), (None, alles)]:
            if szene.get("ausschnitt") is None:
                eigene[name] = zoom.szene(szene)
        gemeinsam = _gemeinsam(zoom, [szenen[n] for n in eigene if n is not None])
        for name, (rahmen, detail) in eigene.items():
            szene = alles if name is None else szenen[name]
            if name is not None and gemeinsam is not False:
                rahmen, detail = gemeinsam, False
            szene["ausschnitt"], szene["detail"] = rahmen, detail
    for szene in [*szenen.values(), alles]:
        szene.setdefault("detail", False)
        _rang_setzen(szene, Arena(arena))


def lesbarkeit_grenzen(arena: dict, szene: dict, skizze: dict) -> dict:
    """Grenzen fuer die Figuren-Messung im Browser (`sichtpruefung_guide.js`): hoechster verdeckter
    Anteil und Abstand in Bild-Einheiten, ab dem Figuren nicht mehr absichtlich zusammenstehen."""
    m, _ = Arena(arena).massstab(szene.get("ausschnitt"))
    cfg = skizze["zoom"]
    return {"ueberdeckung_max": cfg["ueberdeckung_max"], "zusammen": cfg["zusammen_welt"] * m}


def vorhersage(szene: dict, arena: dict, skizze: dict, px: float) -> dict:
    """Vorhergesagte Lesbarkeit einer fertigen Szene bei Kartenbreite `px`, zum Vergleich mit der
    Browser-Messung.
    """
    a = Arena(arena)
    rahmen = szene.get("ausschnitt")
    _, breite = a.massstab(rahmen)
    paare = ueberdeckungen(szene["objekte"], a, rahmen, skizze["figuren"])
    return {
        "ueberdeckung": [
            {
                "unten": p["unten"],
                "oben": p["oben"],
                "anteil": p["anteil"],
                "abstand_px": p["abstand"] * px / breite,
            }
            for p in paare
        ],
        "flaechen": [list(f) for f in flaechen_px(szene["objekte"], a, rahmen, px)],
    }

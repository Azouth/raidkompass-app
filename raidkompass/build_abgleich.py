"""Abgleich eines Raid-Builds mit einem Charakter, reine Logik ohne Netz. Je Teil der Referenz eine
Zeile mit Stufe (muss, soll, fein) und Zustand `traegt`, `woanders`, `fehlt` (nirgends, alle Orte
gelesen) oder `unklar` (ein Ort fehlt). Kosten nur fuer `fehlt`.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from raidkompass import ausruestung, bezugswege
from raidkompass.bestand import Bestand, Fundort
from raidkompass.konfig import konfig_datei

ZUSTAENDE = ("traegt", "woanders", "fehlt", "unklar")
WegeFuer = Callable[[str, str | None, str | None], dict]
# Ergebnis eines Vergleichs im Build-Tab: erfuellt, nicht erfuellt, oder ueber eine Alternative.
ALTERNATIVE = "alternative"


def regeln_laden() -> dict:
    """Regeln aus `konfig/build_abgleich.json`."""
    return konfig_datei("build_abgleich.json")


@dataclass
class _Daten:
    """Was ueber den Charakter bekannt ist; None heisst nicht gelesen."""

    referenz: dict
    regeln: dict
    name: str | None = None
    klasse: str | None = None
    build: dict | None = None
    andere_builds: list[tuple[int, dict]] = field(default_factory=list)
    vorlage: dict | None = None
    items: dict = field(default_factory=dict)
    werte: dict = field(default_factory=dict)
    angelegt: list | None = None
    bestand: Bestand = field(default_factory=Bestand)

    @property
    def ausr(self) -> dict:
        """Regeln aus `ausruestung.json` (Plaetze, Waffensaetze, Seltenheiten)."""
        return ausruestung.regeln_laden()

    def belegt(self) -> dict[str, dict]:
        """Teile der gewaehlten Vorlage je Platz."""
        return {t["slot"]: t for t in (self.vorlage or {}).get("equipment", []) if t.get("slot")}

    def item(self, teil: dict | None) -> dict:
        """Item eines Teils, {} wenn unbekannt."""
        return self.items.get(teil["id"]) or {} if teil else {}

    def details(self, teil: dict | None) -> dict:
        """`details` des Items eines Teils, {} wenn unbekannt."""
        return self.item(teil).get("details") or {}


# ---------------------------------------------------------------- Zeilen


def _zeile(zid: str, teil: str, stufe: str, ids: list, platz: str | None = None) -> dict:
    gruppe = ausruestung.regeln_laden()["plaetze"].get(platz) if platz else None
    return {
        "id": zid,
        "teil": teil,
        "platz": platz,
        "gruppe": gruppe,
        "stufe": stufe,
        "zustand": "unklar",
        "alternative": False,
        "soll": {"ids": ids},
        "ist": None,
        "fundorte": [],
        "grund": "nicht_gelesen",
        "befund_art": None,
        "wege": None,
        "kosten": None,
    }


def _setzen(z: dict, zustand: str, **felder) -> dict:
    z.update(zustand=zustand, grund=felder.pop("grund", None), **felder)
    return z


def _grund(bestand: Bestand, ort: str | None = None) -> str:
    """Grund fuer `unklar`: fehlt ein Recht, sagt die Zeile das, sonst "nicht gelesen"."""
    fehlt = bestand.fehlt
    if ort is not None:
        return fehlt.get(ort, "nicht_gelesen")
    return "recht_fehlt" if "recht_fehlt" in fehlt.values() else "nicht_gelesen"


def _bau(z: dict, d: _Daten, pruefen: Callable[[dict], object], ist: Callable[[dict], list]):
    """Teil des Builds (Elite, Traits, Skills, Legenden, Tiere): nur die Build-Tabs zaehlen."""
    if d.build is None:
        return _setzen(z, "unklar", grund=_grund(d.bestand, "tab"))
    z["ist"] = {"ids": ist(d.build)}
    treffer = pruefen(d.build)
    if treffer:
        return _setzen(z, "traegt", alternative=treffer == ALTERNATIVE)
    funde = [Fundort("tab", d.name, nr).als_dict() for nr, b in d.andere_builds if pruefen(b)]
    return _setzen(z, "woanders" if funde else "fehlt", fundorte=funde)


def _gegenstand(
    z: dict,
    d: _Daten,
    ist: list,
    fehlend: list[Callable[[dict], bool]],
    befund_art: str | None,
    alternative: bool = False,
):
    """Teil der Ausruestung: `woanders` nur, wenn jedes fehlende Stueck irgendwo liegt; sonst
    `fehlt`, solange alle Orte gelesen sind, sonst `unklar`.
    """
    if d.vorlage is None:
        return _setzen(z, "unklar", grund=_grund(d.bestand, "tab"), befund_art=befund_art)
    z["ist"] = {"ids": ist}
    if not fehlend:
        return _setzen(z, "traegt", alternative=alternative)
    je_stueck = [d.bestand.suchen(b) for b in fehlend]
    if all(je_stueck):
        funde = list(dict.fromkeys(f for liste in je_stueck for f in liste))
        return _setzen(z, "woanders", fundorte=[f.als_dict() for f in funde])
    if d.bestand.fehlt:
        return _setzen(z, "unklar", grund=_grund(d.bestand), befund_art=befund_art)
    return _setzen(z, "fehlt", befund_art=befund_art)


# ---------------------------------------------------------------- Build-Tab


def _spez(build: dict) -> list[dict]:
    return [x for x in build.get("specializations") or [] if x]


def _skills(build: dict) -> list[int]:
    s = build.get("skills") or {}
    return [x for x in (s.get("heal"), *(s.get("utilities") or []), s.get("elite")) if x]


def _legenden(build: dict) -> list[int]:
    return sorted(int(x.removeprefix("Legend")) for x in build.get("legends") or [] if x)


def _bau_zeilen(d: _Daten) -> list[dict]:
    """Zeilen fuer Elite, Legenden, Traits, Skills und Tiere."""
    s, b, p = d.regeln["stufen"], d.referenz["build"], d.referenz["pflicht"]
    elite = b["spez"][2]["id"]
    zeilen = [
        _bau(
            _zeile("elite", "elite", s["elite"], [elite]),
            d,
            lambda x: elite in [y["id"] for y in _spez(x)],
            lambda x: [y["id"] for y in _spez(x)[2:3]],
        )
    ]
    if b["legenden"]:
        soll = sorted(int(x.removeprefix("Legend")) for x in b["legenden"])
        z = _zeile("legenden", "legenden", s["legenden"], soll)
        zeilen.append(_bau(z, d, lambda x: _legenden(x) == soll, _legenden))
    for linie in b["spez"]:
        pflicht = any(t in p["traits"] for t in linie["traits"])
        z = _zeile(
            f"traits|{linie['id']}", "traits", s["traits_pflicht" if pflicht else "traits"], []
        )
        z["soll"]["ids"] = linie["traits"]

        def gleich(x, linie=linie):
            return any(
                y["id"] == linie["id"] and y.get("traits") == linie["traits"] for y in _spez(x)
            )

        def wahl(x, linie=linie):
            return next((y.get("traits", []) for y in _spez(x) if y["id"] == linie["id"]), [])

        zeilen.append(_bau(z, d, gleich, wahl))
    # Beim Widergaenger bestimmen die Legenden die Fertigkeiten.
    if not (b["legenden"] and d.regeln["ohne_skills_wenn_legenden"]):
        for skill in p["skills"]:
            z = _zeile(f"skills|{skill}", "skills", s["skills_pflicht"], [skill])
            zeilen.append(_bau(z, d, lambda x, skill=skill: skill in _skills(x), _skills))
        rest = [x for x in (b["heal"], *b["utilities"], b["elite"]) if x and x not in p["skills"]]
        ersatz = set(d.referenz["alternativen"].get("utilities", []))
        zeilen.append(
            _bau(
                _zeile("skills", "skills", s["skills"], rest),
                d,
                lambda x: _skills_passen(x, rest, b["utilities"], ersatz),
                _skills,
            )
        )
    if b["tiere"]:
        z = _zeile("tiere", "tiere", s["tiere"], b["tiere"])

        def tiere(x):
            return [t for t in ((x.get("pets") or {}).get("terrestrial") or []) if t]

        zeilen.append(_bau(z, d, lambda x: set(b["tiere"]) <= set(tiere(x)), tiere))
    return zeilen


def _skills_passen(build: dict, soll: list[int], utilities: list, ersatz: set[int]) -> object:
    """Alle Skills da, oder fehlende Utilities durch Alternativen ersetzt."""
    ist = set(_skills(build))
    fehlen = [x for x in soll if x not in ist]
    if not fehlen:
        return True
    if all(x in utilities for x in fehlen) and len(ersatz & ist) >= len(fehlen):
        return ALTERNATIVE
    return False


# ---------------------------------------------------------------- Ausruestung


def _waffen_typen(d: _Daten) -> dict[str, str]:
    """Waffentyp des Builds je Waffenplatz; Saetze, die der Beruf nicht hat, fallen weg."""
    saetze = d.ausr["waffensaetze"]
    typen = {}
    for satz in _saetze(d):
        haupt, neben = saetze[satz["satz"] - 1]
        typen[haupt] = satz["haupt"]
        if satz["neben"]:
            typen[neben] = satz["neben"]
    return typen


def _saetze(d: _Daten) -> list[dict]:
    """Waffensaetze des Builds; ohne Waffenwechsel nur der erste."""
    ohne = d.klasse in d.ausr["ohne_waffenwechsel"]
    return [s for s in d.referenz["build"]["waffen"] if not (ohne and s["satz"] == 2)]


def _passt_platz(d: _Daten, teil: dict, platz: str) -> bool:
    """Ob das Item des Teils auf den Platz passt (Typ, Ruestungsklasse, Waffentyp des Builds)."""
    gruppe = d.ausr["plaetze"][platz]
    item = d.item(teil)
    if item.get("type") != d.regeln["item_typen"][gruppe]:
        return False
    details = item.get("details") or {}
    if gruppe == "ruestung":
        return details.get("type") == platz and details.get("weight_class") == d.regeln[
            "gewicht"
        ].get(d.klasse)
    if gruppe == "waffe":
        return details.get("type") == _waffen_typen(d).get(platz)
    return (
        gruppe not in d.regeln["detail_typen"]
        or details.get("type") == (d.regeln["detail_typen"][gruppe])
    )


def _werte_id(d: _Daten, teil: dict | None) -> int | None:
    """Gewaehlte oder feste Werte eines Teils."""
    if not teil:
        return None
    wahl = teil.get("stats") or d.details(teil).get("infix_upgrade")
    return wahl["id"] if wahl else None


def _attribute(d: _Daten, werte_id: int | None, teil: dict | None = None) -> set[str]:
    """Attribute einer Werte-Kombination aus `/v2/itemstats`, sonst aus Build-Datei oder Teil."""
    if werte_id in d.werte:
        return {a["attribute"] for a in d.werte[werte_id]["attributes"]}
    anzeige = d.referenz["anzeige"].get(f"werte:{werte_id}", {})
    if anzeige.get("attribute"):
        return set(anzeige["attribute"])
    return set(((teil or {}).get("stats") or {}).get("attributes") or {})


def familie(attribute: set[str], regeln: dict) -> str | None:
    """Werte-Familie (heilung, segen, zustand, kraft) nach der ersten passenden Regel."""
    if not attribute:
        return None
    for r in regeln["werte_familien"]:
        if set(r["wenn"]) <= attribute and not set(r["ohne"]) & attribute:
            return r["familie"]
    return None


def _werte_passen(d: _Daten, teil: dict, erlaubt: list[int]) -> bool:
    """Werte erlaubt oder noch waehlbar (Ruestkammer: immer waehlbar)."""
    gewaehlt = _werte_id(d, teil)
    if gewaehlt is not None:
        return gewaehlt in erlaubt
    return bool(set(d.details(teil).get("stat_choices") or []) & set(erlaubt))


def wertegruppen(referenz: dict) -> list[dict]:
    """Fuer Anzeige und Abgleich nur belegbare Plaetze zaehlen, etwa keine Nebenhand zum Stab."""
    d = _Daten(referenz, regeln_laden(), klasse=referenz["klasse"])
    typen = _waffen_typen(d)
    arten = d.ausr["plaetze"]
    gruppen = []
    for gruppe in referenz["ausruestung"]["werte"]:
        plaetze = [p for p in gruppe["plaetze"] if arten[p] != "waffe" or p in typen]
        if plaetze:
            gruppen.append({**gruppe, "plaetze": plaetze})
    return gruppen


def _werte_zeilen(d: _Daten) -> list[dict]:
    s = d.regeln["stufen"]
    belegt = d.belegt()
    zeilen = []
    for gruppe in wertegruppen(d.referenz):
        erlaubt = gruppe["erlaubt"]
        familien = {familie(_attribute(d, w), d.regeln) for w in erlaubt}
        for platz in gruppe["plaetze"]:
            z = _zeile(f"werte|{platz}", "werte", s["werte_familie"], erlaubt, platz)
            teil = belegt.get(platz)
            ist = _werte_id(d, teil)
            # Nur die Werte zaehlen hier; einen falschen Waffentyp meldet die Waffen-Zeile.
            if ist in erlaubt:
                zeilen.append(_gegenstand(z, d, [ist], [], None))
                continue
            if familie(_attribute(d, ist, teil), d.regeln) in familien and teil:
                z["stufe"] = s["werte"]

            def bedingung(t, platz=platz, erlaubt=erlaubt):
                return _passt_platz(d, t, platz) and _werte_passen(d, t, erlaubt)

            ids = [] if ist is None else [ist]
            zeilen.append(_gegenstand(z, d, ids, [bedingung], "werte_anders"))
    return zeilen


def _typ(name: str | None) -> str | None:
    """Waffentyp ohne Gross-/Kleinschreibung: Builds schreiben "Longbow", die GW2-API "LongBow"."""
    return name.lower() if name else None


def _waffen_zeilen(d: _Daten) -> list[dict]:
    s, p = d.regeln["stufen"], d.referenz["pflicht"]
    belegt = d.belegt()
    zeilen = []
    for satz in _saetze(d):
        haupt, neben = d.ausr["waffensaetze"][satz["satz"] - 1]
        stufe = s["waffen_pflicht"] if satz["satz"] in p["waffen"] else s["waffen"]
        z = _zeile(f"waffen|{satz['satz']}", "waffen", stufe, [])
        z["gruppe"] = "waffe"
        ist = [belegt[x]["id"] for x in (haupt, neben) if x in belegt]
        typen = tuple(_typ(d.details(belegt.get(x)).get("type")) for x in (haupt, neben))
        alternativen = [
            a for a in d.referenz["alternativen"].get("waffen", []) if a["satz"] == satz["satz"]
        ]
        passend = [
            a for a in [satz, *alternativen] if typen == (_typ(a["haupt"]), _typ(a["neben"]))
        ]
        if passend:
            zeilen.append(_gegenstand(z, d, ist, [], None, alternative=passend[0] is not satz))
            continue
        fehlend = [
            lambda t, typ=typ: (
                d.item(t).get("type") == "Weapon" and _typ(d.details(t).get("type")) == typ
            )
            for typ, da in zip((_typ(satz["haupt"]), _typ(satz["neben"])), typen, strict=True)
            if typ and typ != da
        ]
        zeilen.append(_gegenstand(z, d, ist, fehlend, "waffe_fehlt"))
    return zeilen


def _aufwertungen(d: _Daten, teil: dict | None, art: str) -> list[int]:
    """Runen oder Sigille eines Teils; fest eingebaute stehen im Item."""
    if not teil:
        return []
    details = d.details(teil)
    ids = teil.get("upgrades") or [
        details.get(f) for f in ("suffix_item_id", "secondary_suffix_item_id") if details.get(f)
    ]
    return [i for i in ids if ((d.items.get(i) or {}).get("details") or {}).get("type") == art]


def _stapel_von(ids: list[int]) -> Callable[[dict], bool]:
    return lambda t: t["id"] in ids


def _aufwertung_zeilen(d: _Daten) -> list[dict]:
    s, a, alt = d.regeln["stufen"], d.referenz["ausruestung"], d.referenz["alternativen"]
    belegt, art = d.belegt(), d.regeln["detail_typen"]
    ruestung = [
        belegt[p]
        for p, g in d.ausr["plaetze"].items()
        if g in d.ausr["gruppen_rune"] and p in belegt
    ]
    runen = [_aufwertungen(d, t, art["rune"]) for t in ruestung]
    ist = sorted({r for liste in runen for r in liste})
    erlaubt = a["rune"] + alt.get("rune", [])
    ok = bool(ruestung) and all(any(r in erlaubt for r in liste) for liste in runen)
    z = _zeile("rune", "rune", s["rune"], a["rune"])
    fehlend = [] if ok else [_stapel_von(a["rune"])]
    zeilen = [_gegenstand(z, d, ist, fehlend, "rune_anders", ok and not set(ist) <= set(a["rune"]))]
    saetze = {x["satz"] for x in _saetze(d)}
    for sig in a["sigille"]:
        if sig["satz"] not in saetze:
            continue
        plaetze = d.ausr["waffensaetze"][sig["satz"] - 1]
        ist = [x for p in plaetze for x in _aufwertungen(d, belegt.get(p), art["sigill"])]
        fehlen = [x for x in sig["erlaubt"] if x not in ist]
        z = _zeile(f"sigille|{sig['satz']}", "sigille", s["sigille"], sig["erlaubt"])
        z["gruppe"] = "waffe"
        fehlend = [_stapel_von([x]) for x in fehlen]
        zeilen.append(_gegenstand(z, d, ist, fehlend, "sigill_anders"))
    return zeilen


def _relikt_zeile(d: _Daten) -> dict:
    """Relikt: nur in der angelegten Ausruestung lesbar; die API zeigt die Freischaltung nicht,
    darum wird es nie `fehlt`.
    """
    s, soll = d.regeln["stufen"], d.referenz["ausruestung"]["relikt"]
    z = _zeile("relikt", "relikt", s["relikt"], soll, d.ausr["relikt"]["platz"])
    if d.vorlage is None:
        return _setzen(z, "unklar", grund=_grund(d.bestand, "tab"), befund_art="relikt_anders")
    if not d.vorlage.get("is_active"):
        return _setzen(z, "unklar", grund="nur_aktive_vorlage", befund_art="relikt_anders")
    if d.angelegt is None:
        return _setzen(z, "unklar", grund="nicht_gelesen", befund_art="relikt_anders")
    platz = d.ausr["relikt"]["platz"]
    relikt = next((t["id"] for t in d.angelegt if t.get("slot") == platz), None)
    z["ist"] = {"ids": [] if relikt is None else [relikt]}
    ersatz = d.referenz["alternativen"].get("relikt", [])
    if relikt in soll or relikt in ersatz:
        return _setzen(z, "traegt", alternative=relikt not in soll)
    funde = d.bestand.suchen(_stapel_von(soll))
    if funde:
        return _setzen(z, "woanders", fundorte=[f.als_dict() for f in funde])
    return _setzen(z, "unklar", grund="relikt_freischaltung", befund_art="relikt_anders")


def _seltenheit_zeile(d: _Daten) -> dict | None:
    """Waffen und Schmuck mindestens auf der Ziel-Seltenheit (eine Zeile fuer alle Plaetze)."""
    ziel, reihe = d.regeln["seltenheit_ziel"], d.ausr["seltenheiten"]
    belegt, typen = d.belegt(), _waffen_typen(d)
    plaetze = [
        p
        for g in d.referenz["ausruestung"]["werte"]
        for p in g["plaetze"]
        if d.ausr["plaetze"][p] in ziel and (d.ausr["plaetze"][p] != "waffe" or p in typen)
    ]
    if not plaetze:
        return None
    erlaubt = {p: g["erlaubt"] for g in d.referenz["ausruestung"]["werte"] for p in g["plaetze"]}
    z = _zeile("seltenheit", "seltenheit", d.regeln["stufen"]["seltenheit"], [])

    def rang(teil):
        seltenheit = d.item(teil).get("rarity")
        return reihe.index(seltenheit) if seltenheit in reihe else -1

    # Ein leerer Platz erfuellt "aufgestiegen" so wenig wie ein exotisches Teil, sonst hiesse es
    # "Passt schon", obwohl Schmuck fehlt. Kosten traegt nur die Werte-Zeile.
    offen = [
        p
        for p in plaetze
        if p not in belegt or rang(belegt[p]) < reihe.index(ziel[d.ausr["plaetze"][p]])
    ]
    fehlend = [
        lambda t, p=p: (
            _passt_platz(d, t, p)
            and _werte_passen(d, t, erlaubt[p])
            and rang(t) >= reihe.index(ziel[d.ausr["plaetze"][p]])
        )
        for p in offen
    ]
    ist = [belegt[p]["id"] for p in offen if p in belegt]
    return _gegenstand(z, d, ist, fehlend, None)


def _rest_zeilen(d: _Daten) -> list[dict]:
    """Infusionen (fein) sowie Essen und Verbrauch (nur Empfehlung, nie `fehlt`)."""
    s, a = d.regeln["stufen"], d.referenz["ausruestung"]
    zeilen = []
    if a["infusionen"]:
        ist = [i for t in d.belegt().values() for i in t.get("infusions") or []]
        z = _zeile("infusionen", "infusionen", s["infusionen"], a["infusionen"])
        fehlend = [_stapel_von([x]) for x in a["infusionen"] if x not in ist]
        zeilen.append(_gegenstand(z, d, sorted(set(ist)), fehlend, None))
    for teil in d.regeln["nie_fehlt"]:
        if not a[teil]:
            continue
        z = _zeile(teil, teil, s[teil], a[teil])
        funde = d.bestand.suchen(_stapel_von(a[teil]))
        if funde:
            zeilen.append(_setzen(z, "woanders", fundorte=[f.als_dict() for f in funde]))
        else:
            zeilen.append(_setzen(z, "unklar", grund=d.regeln["empfehlung_grund"]))
    return zeilen


def zeilen_der_referenz(d: _Daten) -> list[dict]:
    """Alle Zeilen in der Reihenfolge der Konfig (Stufe, dann Zustand, sonst wie im Build)."""
    zeilen = [
        *_bau_zeilen(d),
        *_waffen_zeilen(d),
        *_werte_zeilen(d),
        _seltenheit_zeile(d),
        *_aufwertung_zeilen(d),
        _relikt_zeile(d),
        *_rest_zeilen(d),
    ]
    folge = d.regeln["reihenfolge"]
    return sorted(
        (z for z in zeilen if z),
        key=lambda z: (folge["stufe"].index(z["stufe"]), folge["zustand"].index(z["zustand"])),
    )


# ---------------------------------------------------------------- Kosten und Ergebnis


def _werte_art(d: _Daten, z: dict) -> str:
    """Werte-Art fuer die Wege: die des Solls (Werte-Zeile) oder die des ganzen Builds."""
    ids = (
        z["soll"]["ids"]
        if z["teil"] == "werte"
        else d.referenz["ausruestung"]["werte"][0]["erlaubt"]
    )
    return bezugswege.werte_art(a for w in ids for a in _attribute(d, w))


def _kosten(wege: dict) -> dict:
    """Kosten des ersten Wegs; ohne Weg ist der Preis unbekannt (zaehlt als `ohne_preis`)."""
    erster = next(iter(wege.get("guenstig") or wege.get("teurer") or []), None)
    if erster is None:
        return {"kupfer": None, "waehrungen": [], "zeit": None}
    a = erster["anzeige"]
    return {
        "kupfer": a["kupfer"]["von"],
        "waehrungen": [
            {"id": w["id"], "name": w["name"], "menge": w["menge"]} for w in a["waehrungen"]
        ],
        "zeit": erster.get("zeit"),
    }


def _wege_anhaengen(zeilen: list[dict], d: _Daten, wege_fuer: WegeFuer) -> dict:
    """Je Befund der Schluessel der Wege; Kosten nur fuer `fehlt`."""
    wege: dict[str, dict] = {}
    for z in zeilen:
        if not z["befund_art"]:
            continue
        art = _werte_art(d, z)
        schluessel = f"{z['befund_art']}|{z['gruppe'] or ''}|{art}"
        if schluessel not in wege:
            wege[schluessel] = wege_fuer(z["befund_art"], z["gruppe"], art)
        z["wege"] = schluessel
        if z["zustand"] == "fehlt":
            z["kosten"] = _kosten(wege[schluessel])
    return wege


def _passt(referenz: dict, charakter: dict | None, build_tab: dict | None) -> str | None:
    if charakter is None:
        return None
    if charakter["klasse"] != referenz["klasse"]:
        return "andere_klasse"
    if build_tab is None:
        # Vorlage noch nicht geladen oder Recht `builds` fehlt: Elite unbekannt, nicht "anders".
        return None
    linien = build_tab.get("build", {}).get("specializations") or []
    elite = referenz["build"]["spez"][2]["id"]
    return "ja" if any(x and x["id"] == elite for x in linien) else "andere_spez"


def zusammenfassen(zeilen: list[dict], regeln: dict) -> dict:
    """Zaehlung je Stufe und Zustand, `bereit` und Kosten (Kosten nur fuer `fehlt`)."""
    zahl = {
        st: {z: sum(1 for x in zeilen if x["stufe"] == st and x["zustand"] == z) for z in ZUSTAENDE}
        for st in regeln["reihenfolge"]["stufe"]
    }
    muss = zahl["muss"]
    # Ohne muss-Zeilen (anderer Beruf, kein Abgleich) laesst sich nichts sagen.
    if muss["unklar"] or not any(x["stufe"] == "muss" for x in zeilen):
        bereit = "unbekannt"
    elif muss["fehlt"]:
        bereit = "nein"
    elif muss["woanders"]:
        bereit = "fast"
    else:
        bereit = "ja"
    kosten = [x["kosten"] for x in zeilen if x["zustand"] == "fehlt" and x["kosten"]]
    stufen = regeln["zeit_stufen"]
    zeiten = [k["zeit"] for k in kosten if k.get("zeit")]
    waehrungen: dict[int, int] = {}
    namen: dict[int, str] = {}
    for k in kosten:
        for w in k["waehrungen"]:
            waehrungen[w["id"]] = waehrungen.get(w["id"], 0) + w["menge"]
            namen[w["id"]] = w["name"]
    return {
        **zahl,
        "bereit": bereit,
        "kosten": {
            "kupfer": sum(k["kupfer"] or 0 for k in kosten),
            "ohne_preis": sum(1 for k in kosten if k["kupfer"] is None),
            "waehrungen": [
                {"id": i, "name": namen[i], "menge": m} for i, m in sorted(waehrungen.items())
            ],
            "zeit": max(zeiten, key=stufen.index) if zeiten else None,
        },
    }


def _daten(referenz: dict, regeln: dict, **felder) -> _Daten:
    return _Daten(referenz, regeln, **felder)


def bau_wertung(referenz: dict, bauplan: dict, regeln: dict | None = None) -> tuple:
    """Wie gut ein Build-Tab passt: erfuellte muss-Teile, dann alle erfuellten, dann der aktive.
    Vergleichbar per `max`; waehlt Tab und besten Charakter.
    """
    regeln = regeln or regeln_laden()
    zeilen = _bau_zeilen(_daten(referenz, regeln, build=bauplan["build"]))
    traegt = [z for z in zeilen if z["zustand"] == "traegt"]
    return sum(z["stufe"] == "muss" for z in traegt), len(traegt), bauplan["is_active"]


def vorschlag_build(
    referenz: dict, bauplaene: list[dict], regeln: dict | None = None
) -> int | None:
    """Build-Tab mit der besten `bau_wertung` (bei Gleichstand der kleinste)."""
    regeln = regeln or regeln_laden()
    if not bauplaene:
        return None
    return max(bauplaene, key=lambda t: (*bau_wertung(referenz, t, regeln), -t["tab"]))["tab"]


def abgleichen(
    referenz: dict,
    *,
    charakter: dict | None = None,
    build_tab: dict | None = None,
    bauplaene: list[dict] | None = None,
    ausruestung: dict | None = None,
    items: dict | None = None,
    werte: dict | None = None,
    angelegt: list[dict] | None = None,
    bestand: Bestand | None = None,
    tabs: dict | None = None,
    wird_geprueft: bool = False,
    wege_fuer: WegeFuer | None = None,
    regeln: dict | None = None,
) -> dict:
    """Abgleich-Ergebnis ohne die Seitendaten, die `app/api_builds.py` anhaengt. Was None ist, gilt
    als nicht gelesen.
    """
    regeln = regeln or regeln_laden()
    passt = _passt(referenz, charakter, build_tab)
    gewaehlt = (build_tab or {}).get("tab")
    d = _daten(
        referenz,
        regeln,
        name=(charakter or {}).get("name"),
        klasse=(charakter or {}).get("klasse", referenz["klasse"]),
        build=(build_tab or {}).get("build"),
        andere_builds=[(t["tab"], t["build"]) for t in bauplaene or [] if t["tab"] != gewaehlt],
        vorlage=ausruestung,
        items=items or {},
        werte=werte or {},
        angelegt=angelegt,
        bestand=bestand or Bestand(),
    )
    zeilen = [] if passt == "andere_klasse" else zeilen_der_referenz(d)
    wege = _wege_anhaengen(zeilen, d, wege_fuer) if wege_fuer else {}
    return {
        "build": referenz["id"],
        "wird_geprueft": wird_geprueft,
        "charakter": charakter,
        "passt": passt,
        "tabs": tabs,
        "zeilen": zeilen,
        "zusammenfassung": zusammenfassen(zeilen, regeln),
        "nicht_geprueft": list(regeln["nicht_geprueft"]),
        "wege": wege,
    }

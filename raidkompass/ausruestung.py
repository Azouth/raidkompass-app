"""Ausruestungs-TUeV: objektive Luecken einer Ausruestungsvorlage, reine Logik ohne Netz, Regeln aus
`konfig/ausruestung.json`. Bewertet wird nur, was ohne Build-Referenz sicher feststeht. Das
Relikt steht nur in der angelegten Ausruestung; der Aufrufer sagt mit `relikt`, ob eines angelegt
ist. Nicht Bewertetes wird je Grund gezaehlt, nie still weggelassen.
"""

from __future__ import annotations

from collections import Counter

from raidkompass.konfig import geteilt


def regeln_laden() -> dict:
    """Regeln aus `konfig/ausruestung.json`, geteilt (`konfig.geteilt`), darum nie veraendern."""
    return geteilt("ausruestung.json")


def tuev(
    vorlage: dict,
    items: dict[int, dict],
    werte: dict[int, dict],
    regeln: dict | None = None,
    *,
    klasse: str | None = None,
    stufe: int | None = None,
    relikt: bool | None = None,
) -> dict:
    """Befunde einer Vorlage. `stufe` unter `stufe_min` heisst: noch nichts bewerten. `relikt` None
    heisst unbekannt (kein Recht, nicht geladen), dann gibt es dazu keinen Befund.
    """
    regeln = regeln or regeln_laden()
    if stufe is not None and stufe < regeln["stufe_min"]:
        return _ergebnis([], [], Counter(), ["unter_80"], regeln, relikt)
    belegt, nicht, nicht_plaetze, vorhanden = _einordnen(vorlage, items, regeln)
    befunde = []
    relikt_platz = regeln["relikt"]["platz"]
    for platz, gruppe in regeln["plaetze"].items():
        if platz in belegt and platz != relikt_platz:
            befunde += _teil_pruefen(platz, gruppe, *belegt[platz], regeln)
    for platz in _leer(belegt, vorhanden, klasse, regeln):
        befunde.append(_befund("platz_leer", platz, regeln["plaetze"][platz], regeln))
    if regeln["relikt"]["pruefen"] and relikt is False:
        befunde.append(_befund("relikt_fehlt", relikt_platz, "relikt", regeln))
    gemischt = _werte_zaehlen(belegt, werte, regeln)
    if len(gemischt) > 1:
        befunde.append(_befund("werte_gemischt", None, None, regeln, zaehlung=gemischt))
    plaetze = [_getragen_eintrag(p, i, regeln) for p, (_, i) in belegt.items()]
    return _ergebnis(plaetze, befunde, nicht, [], regeln, relikt, nicht_plaetze)


def getragen(vorlage: dict, items: dict[int, dict], regeln: dict | None = None) -> list[dict]:
    """Bewertbare Teile einer Vorlage fuer das Bild der Ausruestung; dieselbe Auswahl wie die
    `plaetze` des TUeV (unbekannte Items und nicht bewertete Plaetze fehlen).
    """
    regeln = regeln or regeln_laden()
    belegt = _einordnen(vorlage, items, regeln)[0]
    return [_getragen_eintrag(p, i, regeln) for p, (_, i) in belegt.items()]


def _getragen_eintrag(platz: str, item: dict, regeln: dict) -> dict:
    """Ein getragenes Teil; Zweihand kommt aus dem Item, nicht aus einer Liste von Hand."""
    gruppe = regeln["plaetze"][platz]
    typ = (item.get("details") or {}).get("type")
    return {
        "platz": platz,
        "gruppe": gruppe,
        "id": item["id"],
        "name": item["name"],
        "seltenheit": item["rarity"],
        "icon": item.get("icon"),
        "zweihand": gruppe in regeln["gruppen_sigill"] and typ in regeln["zweihand_typen"],
    }


def leere_plaetze(
    vorlage: dict, items: dict[int, dict], regeln: dict | None = None, klasse: str | None = None
) -> list[str]:
    """Plaetze ohne angelegtes Teil, die ein Befund `platz_leer` waeren. Gemeinsame Stelle fuer den
    TUeV und den Qual-Widerstand-Planer; ein Platz mit unbekanntem Item ist nicht leer.
    """
    regeln = regeln or regeln_laden()
    belegt, _, _, vorhanden = _einordnen(vorlage, items, regeln)
    return _leer(belegt, vorhanden, klasse, regeln)


def unter_ziel(vorlage: dict, items: dict[int, dict], regeln: dict | None = None) -> list[str]:
    """Plaetze mit einem Teil unter `seltenheit_ziel` (Exotisch und schlechter); solche Teile haben
    keinen Infusionsplatz. Unbekannte Items zaehlen nicht.
    """
    regeln = regeln or regeln_laden()
    belegt = _einordnen(vorlage, items, regeln)[0]
    return [
        platz
        for platz in regeln["plaetze"]
        if platz in belegt
        and regeln["plaetze"][platz] in regeln["gruppen_seltenheit"]
        and _unter(belegt[platz][1]["rarity"], regeln["seltenheit_ziel"], regeln)
    ]


def _unter(seltenheit: str, grenze: str, regeln: dict) -> bool:
    """Liegt `seltenheit` in der Reihe `seltenheiten` unter `grenze`?"""
    reihe = regeln["seltenheiten"]
    return reihe.index(seltenheit) < reihe.index(grenze)


def _leer(belegt: dict, vorhanden: set, klasse: str | None, regeln: dict) -> list[str]:
    """Leere Plaetze ohne das Relikt (das steht nicht in den Vorlagen) und ohne erlaubte Luecken."""
    return [
        platz
        for platz in regeln["plaetze"]
        if platz != regeln["relikt"]["platz"]
        and platz not in vorhanden
        and not _leer_erlaubt(platz, belegt, klasse, regeln)
    ]


def _einordnen(vorlage: dict, items: dict[int, dict], regeln: dict):
    """Teilt die angelegten Teile: (belegt, nicht bewertet, Namen davon, vorhandene Plaetze).
    Unbekanntes Item oder unbekannte Seltenheit machen einen Platz nicht leer, nur nicht
    bewertbar.
    """
    angelegt = vorlage.get("equipment", [])
    vorhanden = {t.get("slot") for t in angelegt}
    belegt: dict[str, tuple[dict, dict]] = {}
    nicht = Counter()
    # Namen der nicht geprueften Plaetze, damit die Seite "Atemgerät" statt "Unterwasser 2" sagt.
    nicht_plaetze = []
    for teil in angelegt:
        platz = teil.get("slot")
        if platz in regeln["nicht_bewertet"]:
            nicht[regeln["nicht_bewertet"][platz]] += 1
            nicht_plaetze.append(platz)
        elif (
            platz not in regeln["plaetze"]
            or teil["id"] not in items
            or items[teil["id"]].get("rarity") not in regeln["seltenheiten"]
        ):
            nicht["unbekannt"] += 1
        else:
            belegt[platz] = (teil, items[teil["id"]])
    return belegt, nicht, nicht_plaetze, vorhanden


# ---------------------------------------------------------------- Regeln je Teil


def _teil_pruefen(platz: str, gruppe: str, teil: dict, item: dict, regeln: dict) -> list[dict]:
    """Befunde eines angelegten Teils."""
    details = item.get("details") or {}
    befunde = []
    seltenheit = item["rarity"]
    if gruppe in regeln["gruppen_seltenheit"]:
        if _unter(seltenheit, regeln["seltenheit_mindestens"], regeln):
            befunde.append(
                _befund("seltenheit_niedrig", platz, gruppe, regeln, seltenheit=seltenheit)
            )
        elif _unter(seltenheit, regeln["seltenheit_ziel"], regeln):
            befunde.append(_befund("seltenheit_exotisch", platz, gruppe, regeln))
    if (
        gruppe in regeln["gruppen_werte"]
        and details.get("stat_choices")
        and not teil.get("stats")
        and not details.get("infix_upgrade")
    ):
        befunde.append(_befund("werte_fehlen", platz, gruppe, regeln))
    # Fest eingebaute Runen und Sigille stehen nicht in `upgrades`, sondern im Item; die API liefert
    # ein leeres zweites Feld als "".
    fest = sum(bool(details.get(f)) for f in ("suffix_item_id", "secondary_suffix_item_id"))
    eingesetzt = len(teil.get("upgrades", [])) or fest
    if gruppe in regeln["gruppen_rune"] and not eingesetzt:
        befunde.append(_befund("rune_fehlt", platz, gruppe, regeln, anzahl=1))
    if gruppe in regeln["gruppen_sigill"]:
        zweihand = details.get("type") in regeln["zweihand_typen"]
        noetig = regeln["sigille"]["zweihand" if zweihand else "einhand"]
        if eingesetzt < noetig:
            befunde.append(
                _befund("sigill_fehlt", platz, gruppe, regeln, anzahl=noetig - eingesetzt)
            )
    frei = _infusion_frei(teil, details, regeln)
    if frei:
        befunde.append(_befund("infusion_leer", platz, gruppe, regeln, anzahl=frei))
    ring = regeln["ring"]
    if gruppe == ring["gruppe"] and seltenheit == ring["seltenheit"]:
        eingestimmt, infundiert = ring_varianten(item, ring)
        if not eingestimmt and item["id"] not in ring["ohne_einstimmen"]:
            befunde.append(_befund("ring_einstimmbar", platz, gruppe, regeln))
        if not infundiert and item["id"] not in ring["ohne_infundieren"]:
            befunde.append(_befund("ring_infundierbar", platz, gruppe, regeln))
    return befunde


def _infusion_frei(teil: dict, details: dict, regeln: dict) -> int:
    """Freie Infusionsplaetze; Veredelungsplaetze (Amulett) zaehlen nicht."""
    plaetze = sum(
        regeln["infusion_flag"] in p.get("flags", []) for p in details.get("infusion_slots", [])
    )
    return max(0, plaetze - len(teil.get("infusions", [])))


def ring_varianten(item: dict, ring: dict | None = None) -> tuple[bool, bool]:
    """(eingestimmt, infundiert) eines Rings. Die Item-Flags Attuned und Infused entscheiden (leere
    Liste heisst "weder noch"); nur ohne Flag-Liste zaehlt der Name. Der Planer nutzt dieselbe
    Regel.
    """
    ring = ring or regeln_laden()["ring"]
    flags = item.get("flags")
    if flags is not None:
        return ring["flag_eingestimmt"] in flags, ring["flag_infundiert"] in flags
    name = item.get("name", "")
    return (
        any(m in name for m in ring["marker_eingestimmt"]),
        any(m in name for m in ring["marker_infundiert"]),
    )


def _leer_erlaubt(platz: str, belegt: dict, klasse: str | None, regeln: dict) -> bool:
    """Leere Waffenplaetze, die kein Befund sind."""
    if platz in regeln["zweiter_satz"] and klasse in regeln["ohne_waffenwechsel"]:
        return True
    for haupt, neben in regeln["waffensaetze"]:
        if platz != neben:
            continue
        if haupt not in belegt:
            return True  # Die leere oder unbekannte Haupthand meldet sich selbst.
        details = belegt[haupt][1].get("details") or {}
        return details.get("type") in regeln["zweihand_typen"]
    return False


def _werte_zaehlen(belegt: dict, werte: dict, regeln: dict) -> list[dict]:
    """Werte-Kombinationen der angelegten Teile mit Anzahl, haeufigste zuerst."""
    zaehlung = Counter()
    for platz, (teil, item) in belegt.items():
        if regeln["plaetze"][platz] not in regeln["gruppen_werte"]:
            continue
        details = item.get("details") or {}
        wahl = teil.get("stats") or details.get("infix_upgrade")
        if wahl:
            zaehlung[werte.get(wahl["id"], {}).get("name") or f"#{wahl['id']}"] += 1
    return [{"name": n, "anzahl": a} for n, a in zaehlung.most_common()]


# ---------------------------------------------------------------- Ergebnis


def _befund(art: str, platz: str | None, gruppe: str | None, regeln: dict, **werte) -> dict:
    """Ein Befund als Dict (Form siehe Modultext)."""
    eintrag = regeln["arten"][art]
    return {
        "art": art,
        "platz": platz,
        "gruppe": gruppe,
        "schwere": eintrag["schwere"],
        "wofuer": eintrag["wofuer"],
        "werte": werte,
    }


def _ergebnis(
    plaetze,
    befunde,
    nicht: Counter,
    hinweise: list[str],
    regeln: dict,
    relikt: bool | None,
    nicht_plaetze: list[str] | None = None,
) -> dict:
    """Sortierte Befunde, nicht bewertete Plaetze (Zahl und Namen) und Kennzahlen der Kacheln."""
    reihe_platz = list(regeln["plaetze"])
    reihe_art = list(regeln["arten"])
    befunde = sorted(
        befunde,
        key=lambda b: (
            regeln["schwere"].index(b["schwere"]),
            reihe_platz.index(b["platz"]) if b["platz"] in reihe_platz else len(reihe_platz),
            reihe_art.index(b["art"]),
        ),
    )
    ziel = regeln["seltenheiten"].index(regeln["seltenheit_ziel"])
    bewertet = [p for p in plaetze if p["gruppe"] in regeln["gruppen_seltenheit"]]
    leer = [
        b
        for b in befunde
        if b["art"] == "platz_leer" and b["gruppe"] in regeln["gruppen_seltenheit"]
    ]

    def summe(*arten: str) -> int:
        return sum(b["werte"].get("anzahl", 1) for b in befunde if b["art"] in arten)

    return {
        "plaetze": plaetze,
        "befunde": befunde,
        "nicht_bewertet": {
            "anzahl": sum(nicht.values()),
            "gruende": dict(nicht),
            "plaetze": nicht_plaetze or [],
        },
        "hinweise": hinweise,
        "zusammenfassung": {
            "aufgestiegen": sum(p["seltenheit"] in regeln["seltenheiten"][ziel:] for p in bewertet),
            "plaetze": len(bewertet) + len(leer),
            # Zeilen wie in der Liste ("2 Sigille fehlen" ist eine), damit Kachel und Liste passen.
            "aufwertungen_fehlen": sum(
                b["art"] in ("rune_fehlt", "sigill_fehlt", "relikt_fehlt") for b in befunde
            ),
            "relikt_geprueft": regeln["relikt"]["pruefen"] and relikt is not None,
            "infusion_frei": summe("infusion_leer"),
        },
    }

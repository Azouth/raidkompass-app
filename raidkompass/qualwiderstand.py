"""Qual-Widerstand-Planer fuer Fraktale: AR der Vorlage und billigster Weg zu einer Fraktalstufe.
Reine Rechnung ohne Netz; `None` heisst "unbekannt", nie 0, Betraege sind ganze Kupfer, Regeln
stehen in `konfig/qualwiderstand.json`.

Durchgerechnet wird jede Teilmenge der Platz-Aktionen samt Aufteilung eigener Infusionen, den
Rest fuellt eine Kauf-Tabelle. Gerechnet wird mit Sofortkauf-Preisen.
"""

from __future__ import annotations

import math
from collections import Counter
from fractions import Fraction
from itertools import combinations, product

from raidkompass import ausruestung
from raidkompass.konfig import geteilt

KUPFER_JE_SILBER = 100
# Eigene Infusionen gleicher Stufe: angelegte bleiben zuerst, dann ausgebaute, dann Bestand.
HERKUNFT = ("angelegt", "ausgebaut", "bestand")


# ---------------------------------------------------------------- Grundlagen


def regeln_laden() -> dict:
    """Regeln aus `konfig/qualwiderstand.json`, geteilt (`konfig.geteilt`), darum nie veraendern."""
    return geteilt("qualwiderstand.json")


def bedarf(stufe: int, regeln: dict | None = None) -> int:
    """Noetiger Qual-Widerstand fuer eine Fraktalstufe (0 unter Stufe 20)."""
    f = (regeln or regeln_laden())["formel"]
    stufe = min(stufe, f["hoechststufe"])
    if stufe < f["ab_stufe"]:
        return 0
    # Bruchrechnung statt Fliesskomma: aufrunden darf an keiner Stelle um 1 danebenliegen.
    wert = (Fraction(str(f["faktor"])) * stufe - f["abzug"]) / Fraction(str(f["teiler"]))
    return math.ceil(wert)


def bereit_bis(wert: int, regeln: dict | None = None) -> int:
    """Hoechste Fraktalstufe, fuer die `wert` AR reichen."""
    regeln = regeln or regeln_laden()
    stufen = range(1, regeln["formel"]["hoechststufe"] + 1)
    return max(s for s in stufen if bedarf(s, regeln) <= wert)


def ziel_standard(bereit: int, fraktalstufe: int | None, regeln: dict) -> int:
    """Eigene Fraktalstufe + 5, sonst die Stufe, fuer die der AR reicht (`bereit`), + 5."""
    z = regeln["ziel"]
    start = fraktalstufe if fraktalstufe is not None else bereit
    return max(z["min"], min(z["max"], start + z["standard_plus"]))


def silber(kupfer: int) -> int:
    """Kupfer auf ganze Silber gerundet (halbe auf), so wie die Seite Summen zeigt ("4,88 Gold").

    Gerundet wird nur hier, fuer den Vergleich gezeigter Summen.
    """
    return (kupfer + KUPFER_JE_SILBER // 2) // KUPFER_JE_SILBER * KUPFER_JE_SILBER


# ---------------------------------------------------------------- AR der Vorlage


def stufe_von(item: dict | None, regeln: dict) -> int | None:
    """AR einer Infusion (auch Stat-Infusionen); None, wenn das Item unbekannt ist."""
    if item is None:
        return None
    infix = (item.get("details") or {}).get("infix_upgrade") or {}
    attribut = regeln["infusionen"]["attribut"]
    return sum(a["modifier"] for a in infix.get("attributes") or [] if a["attribute"] == attribut)


def _infusionsplaetze(item: dict, regeln: dict) -> int:
    """Infusionsplaetze eines Items (Anreicherungsplaetze am Amulett zaehlen nicht)."""
    flag = regeln["infusionen"]["platz_flag"]
    details = item.get("details") or {}
    return sum(flag in p.get("flags", []) for p in details.get("infusion_slots") or [])


def _teile(vorlage: dict, items: dict, regeln: dict, slots: list[str]) -> tuple[list[dict], int]:
    """Teile der Vorlage in `slots` mit Plaetzen und Stufen; dazu die Zahl nicht bewerteter
    (Teil oder Infusion ohne Item)."""
    teile, nicht_bewertet = [], 0
    for teil in vorlage.get("equipment") or []:
        if teil.get("slot") not in slots:
            continue
        item = items.get(teil["id"])
        if item is None:
            nicht_bewertet += 1
            continue
        stufen = [stufe_von(items.get(i), regeln) for i in teil.get("infusions") or []]
        nicht_bewertet += stufen.count(None)
        teile.append(
            {
                "slot": teil["slot"],
                "item": item,
                "plaetze": _infusionsplaetze(item, regeln),
                "stufen": [s for s in stufen if s is not None],
                "unbekannt": stufen.count(None),
            }
        )
    return teile, nicht_bewertet


def ar(vorlage: dict, items: dict, regeln: dict | None = None) -> dict:
    """AR der Vorlage (erster Waffensatz), `bereit_bis` (hoechste Fraktalstufe dafuer), Plaetze je
    Teil und Zahl nicht bewerteter Teile."""
    regeln = regeln or regeln_laden()
    teile, nicht_bewertet = _teile(vorlage, items, regeln, regeln["plaetze"]["zaehlen"])
    wert = sum(sum(t["stufen"]) for t in teile)
    return {
        "ar": wert,
        "bereit_bis": bereit_bis(wert, regeln),
        "plaetze": sum(t["plaetze"] for t in teile),
        "teile": teile,
        "nicht_bewertet": nicht_bewertet,
    }


def _bleibende(teile: list[dict], teilmenge) -> list[dict]:
    """Teile, die nicht in die Schmiede gehen; ihre Infusionen bleiben stecken."""
    verschmiedet = {slot for _, slot in teilmenge}
    return [t for t in teile if t["slot"] not in verschmiedet]


# ---------------------------------------------------------------- Platz-Aktionen


def moegliche_aktionen(teile: list[dict], regeln: dict) -> tuple[list[tuple[str, str]], bool]:
    """Platz-Aktionen `(art, slot)`, die an diesen Teilen gehen; dazu, ob ein Ring unklar blieb.
    Ringe: aufgestiegen mit weniger als 3 Plaetzen; Ruecken: aufgestiegen, 1 Platz.
    """
    ring = ausruestung.regeln_laden()["ring"]
    regel = regeln["aktionen"]
    ist_ring, ist_ruecken = regel["ring_einstimmen"]["teil"], regel["ruecken_infundieren"]["teil"]
    aktionen, unklar = [], False
    for teil in teile:
        item = teil["item"]
        if item.get("rarity") != ring["seltenheit"]:
            continue
        eingestimmt, infundiert = ausruestung.ring_varianten(item, ring)
        arten = {(item.get("details") or {}).get("type"), item.get("type")}
        if ist_ring in arten and teil["plaetze"] < 3:
            if teil["plaetze"] == 2 and not (eingestimmt or infundiert):
                unklar = True
                continue
            if not eingestimmt:
                aktionen.append(("ring_einstimmen", teil["slot"]))
            if not infundiert:
                aktionen.append(("ring_infundieren", teil["slot"]))
        elif ist_ruecken in arten and teil["plaetze"] == 1 and not infundiert:
            aktionen.append(("ruecken_infundieren", teil["slot"]))
    return [a for a in aktionen if regel[a[0]]["an"]], unklar


def _preis_zutat(zutat: dict, preise: dict | None) -> int:
    """Live-Preis fuer handelbare Zutaten, sonst der Haendler-Richtwert."""
    live = (preise or {}).get(zutat["id"]) if zutat.get("handel") else None
    return live["kupfer"] if live and live["menge"] > 0 else zutat["kupfer"]


def _zutaten_kosten(regel: dict, anzahl: int, zutaten: dict, preise: dict | None) -> tuple:
    """(Kupfer, Relikte) fuer `anzahl` gleiche Aktionen; Zutaten in `zutaten` kosten nichts."""
    kupfer = relikte = 0
    for zutat in regel["zutaten"]:
        fehlt = max(0, anzahl * zutat["anzahl"] - zutaten.get(zutat["id"], 0))
        kupfer += fehlt * _preis_zutat(zutat, preise)
        relikte += fehlt * zutat["relikte"]
    return kupfer, relikte


def _aktionen_kosten(teilmenge, regeln: dict, zutaten: dict, preise: dict | None) -> list[tuple]:
    """Je Aktion `(art, slot, kupfer, relikte)`; Zutaten aus dem Bestand gehen an die ersten."""
    kosten = []
    for art, regel in regeln["aktionen"].items():
        vorher = (0, 0)
        for n, slot in enumerate((s for a, s in teilmenge if a == art), 1):
            jetzt = _zutaten_kosten(regel, n, zutaten, preise)
            kosten.append((art, slot, jetzt[0] - vorher[0], jetzt[1] - vorher[1]))
            vorher = jetzt
    return kosten


def _fehlende_voraussetzungen(arten: set[str], regeln: dict, meisterschaften: dict | None):
    """Meisterschaften, die fuer diese Aktionen fehlen (leer, wenn unbekannt)."""
    if meisterschaften is None:
        return []
    m = regeln["meisterschaft"]
    stufe = meisterschaften.get(m["id"])
    noetig = {v for art in arten for v in regeln["aktionen"][art]["voraussetzungen"]}
    return sorted(v for v in noetig if stufe is None or stufe < m["stufen"][v])


def _im_spiel_pruefen(aktionen, regeln: dict, brieftasche, meisterschaften) -> dict:
    """Je Aktionsart, was die App nicht pruefen konnte (Meisterschaft, Relikte)."""
    offen = {}
    for art in dict.fromkeys(a for a, _ in aktionen):
        regel = regeln["aktionen"][art]
        liste = list(regel["voraussetzungen"]) if meisterschaften is None else []
        if brieftasche is None and any(z["relikte"] for z in regel["zutaten"]):
            liste.append("relikte")
        offen[art] = liste
    return offen


# ---------------------------------------------------------------- Infusionen kaufen


def kaufpreise(regeln: dict, preise: dict | None) -> dict[int, int]:
    """Kaufbare Stufen mit Preis in Kupfer.

    Mit Live-Preisen nur Stufen mit genug Angeboten (`min_angebote`), ohne Live-Preise die
    Richtwerte; ab `nie_ab` nie.
    """
    p, ids = regeln["preise"], regeln["infusionen"]
    if not preise:
        stufen = {int(s): k for s, k in p["richtwerte_kupfer"].items()}
    else:
        stufen = {}
        for item_id in range(ids["erste_id"], ids["letzte_id"] + 1):
            live = preise.get(item_id)
            if live and live["menge"] >= p["min_angebote"]:
                stufen[item_id - ids["erste_id"] + 1] = live["kupfer"]
    return {s: k for s, k in stufen.items() if s < p["nie_ab"]}


def kauf_tabelle(plaetze_max: int, ziel: int, preise: dict[int, int]) -> tuple[list, list]:
    """Billigste Kaeufe: `kosten[s][a]` fuer hoechstens s Infusionen mit zusammen mindestens a AR.

    `wahl[s][a]` ist die Stufe der zuletzt gekauften (0 = der Platz bleibt frei), fuer `gekauft`.
    """
    kosten = [[0] + [math.inf] * ziel]
    wahl = [[0] * (ziel + 1)]
    for _ in range(plaetze_max):
        vorher = kosten[-1]
        zeile, gewaehlt = list(vorher), [0] * (ziel + 1)
        for a in range(1, ziel + 1):
            for stufe, preis in preise.items():
                k = vorher[max(0, a - stufe)] + preis
                if k < zeile[a]:
                    zeile[a], gewaehlt[a] = k, stufe
        kosten.append(zeile)
        wahl.append(gewaehlt)
    return kosten, wahl


def gekauft(wahl: list, plaetze: int, ziel: int) -> list[int]:
    """Stufen der Kaeufe zu `kosten[plaetze][ziel]` aus `kauf_tabelle`."""
    stufen = []
    while plaetze > 0 and ziel > 0:
        stufe = wahl[plaetze][ziel]
        if stufe:
            stufen.append(stufe)
            ziel = max(0, ziel - stufe)
        plaetze -= 1
    return sorted(stufen)


def fuellen(plaetze: int, ziel: int, eigene: list[int], tabelle: tuple[list, list]):
    """Billigste Belegung: (Kupfer, Zahl genutzter eigener, gekaufte Stufen) oder None.

    `eigene` absteigend. Genutzt werden die staerksten eigenen; bei gleichen Kosten mehr eigene.
    """
    kosten, wahl = tabelle
    summen = [0]
    for stufe in eigene:
        summen.append(summen[-1] + stufe)
    bestes = None
    for f in range(min(plaetze, len(eigene)), -1, -1):
        rest = max(0, ziel - summen[f])
        k = kosten[plaetze - f][rest]
        if bestes is None or k < bestes[0]:
            bestes = (k, f, rest)
    k, f, rest = bestes
    if k == math.inf:
        return None
    return k, f, gekauft(wahl, plaetze - f, rest)


# ---------------------------------------------------------------- Plan


def plan(
    vorlage: dict,
    items: dict,
    *,
    ziel: int | None = None,
    fraktalstufe: int | None = None,
    bestand: dict[int, int] | None = None,
    brieftasche: dict[int, int] | None = None,
    meisterschaften: dict[int, int] | None = None,
    preise: dict[int, dict] | None = None,
    regeln: dict | None = None,
) -> dict:
    """Billigster Weg zum Qual-Widerstand fuer Fraktalstufe `ziel`. Fehlende Eingaben (None) rechnet
    der Plan ohne und nennt sie in `hinweise`; `mischung` ist die billigste Mischung aller
    Stufen, falls billiger.
    """
    regeln = regeln or regeln_laden()
    basis = ar(vorlage, items, regeln)
    z = regeln["ziel"]
    standard = ziel_standard(basis["bereit_bis"], fraktalstufe, regeln)
    if not isinstance(ziel, int) or isinstance(ziel, bool):
        ziel = standard
    ziel = max(z["min"], min(z["max"], ziel))
    noetig = bedarf(ziel, regeln)
    # Ohne aufgestiegenes Teil auf dem Platz gibt es dort keinen Infusionsplatz: der Plan darf nicht
    # so tun, als waeren sie da, und muss sagen, was fehlt.
    zaehlen = regeln["plaetze"]["zaehlen"]
    leer = [s for s in ausruestung.leere_plaetze(vorlage, items) if s in zaehlen]
    unter = [s for s in ausruestung.unter_ziel(vorlage, items) if s in zaehlen]
    ergebnis = {
        "ar": basis["ar"],
        "bereit_bis": basis["bereit_bis"],
        "ziel": ziel,
        "ziel_standard": standard,
        "ziel_grenzen": {"min": z["min"], "max": z["max"]},
        "bedarf": noetig,
        "fehlt": max(0, noetig - basis["ar"]),
        "plaetze": _platz_lage(basis, ()),
        "leer": leer,
        "nicht_aufgestiegen": unter,
        "leer_bringt": (len(leer) + len(unter)) * regeln["plaetze"]["leer_bringt"],
        "zuerst_besorgen": False,
        "nicht_bewertet": basis["nicht_bewertet"],
        "preise": "live" if preise else "richtwert",
        "preise_stand": None if preise else regeln["preise"]["richtwert_stand"],
        "erreichbar": True,
        "schritte": [],
        "summe": {"kupfer": 0, "relikte": 0, "kupfer_herstellen": None},
        "spaeter": [],
        "waffensatz_b": None,
        "ersetzt": [],
        "ersetzt_teile": [],
        "belegung": [],
        "mischung": None,
        "zusammenlegen": _zusammenlegen(bestand, regeln),
        "empfehlung_stufe": regeln["empfehlung"]["stufe"],
        "hinweise": _hinweise(vorlage, regeln, fraktalstufe, bestand, brieftasche, meisterschaften),
    }
    aktionen, unklar = moegliche_aktionen(basis["teile"], regeln)
    if unklar:
        ergebnis["hinweise"].append("ring_unklar")
    preise_stufe = kaufpreise(regeln, preise)
    if ergebnis["fehlt"] == 0:
        angelegt = [s for t in basis["teile"] for s in t["stufen"]]
        ergebnis["waffensatz_b"] = _waffensatz_b(
            vorlage, items, regeln, angelegt, basis["plaetze"], preise_stufe
        )
        return ergebnis

    relikte_da = None
    if brieftasche is not None:
        relikte_da = brieftasche.get(geteilt("waehrungen.json")["ids"]["relikte"], 0)
    ids, bestand = regeln["infusionen"], bestand or {}
    infusionen = range(ids["erste_id"], ids["letzte_id"] + 1)
    umgebung = {
        "ziel": noetig,
        "preise": preise,
        "bestand": [i - ids["erste_id"] + 1 for i in infusionen for _ in range(bestand.get(i, 0))],
        "zutaten": {i: n for i, n in bestand.items() if i not in infusionen},
        "meisterschaften": meisterschaften,
        "relikte_da": relikte_da,
    }
    stufe = regeln["empfehlung"]["stufe"]
    empfohlen = {s: k for s, k in preise_stufe.items() if s >= stufe}
    jetzt, alle = _suchen(aktionen, basis, regeln, umgebung, stufe, empfohlen)
    mischung, mischung_alle = _suchen(aktionen, basis, regeln, umgebung, 0, preise_stufe)
    if jetzt is None and mischung is not None:
        # Nur mit der Empfehlungsstufe geht es nicht (zu wenig Angebote): die Mischung wird der Weg.
        ergebnis["hinweise"].append("empfehlung_aus")
        jetzt, alle, mischung = mischung, mischung_alle, None
    ergebnis["spaeter"] = _spaeter(jetzt, alle, relikte_da)
    if jetzt is None:
        ergebnis["erreichbar"] = False
        ergebnis["zuerst_besorgen"] = bool(leer or unter)
        return ergebnis
    if _hoeher_noetig(jetzt, stufe, noetig):
        ergebnis["hinweise"].append("empfehlung_hoeher")
        if leer or unter:
            # Hoehere Stufen nur, weil Infusionsplaetze fehlen: kein Weg, erst die Teile.
            ergebnis["zuerst_besorgen"] = True
            return ergebnis

    offen = {
        "teile": basis["teile"],
        "pruefen": _im_spiel_pruefen(aktionen, regeln, brieftasche, meisterschaften),
    }
    ergebnis["schritte"] = _schritte(jetzt, regeln, preise_stufe, offen)
    ergebnis["plaetze"] = _platz_lage(basis, jetzt["teilmenge"])
    ergebnis.update(_ersetzt(jetzt, basis["teile"]))
    ergebnis["belegung"] = _belegung(jetzt)
    ergebnis["summe"] = _summe(ergebnis["schritte"])
    ergebnis["mischung"] = _mischung(
        jetzt, ergebnis["summe"], mischung, regeln, preise_stufe, offen
    )
    # Was ein gezeigter Weg aus dem Bestand einsetzt oder als Zutat braucht, ist kein Ueberschuss
    # zum Zusammenlegen. Die Wege sind Alternativen: je Stufe zaehlt der, der am meisten braucht.
    verplant = Counter()
    for weg in [jetzt, *([mischung] if ergebnis["mischung"] else [])]:
        verplant |= weg["als_zutat"] + Counter(s for s, k in weg["genutzt"] if k == "bestand")
    ergebnis["zusammenlegen"] = _zusammenlegen(bestand, regeln, verplant)
    final = [s for s, _ in jetzt["genutzt"]] + jetzt["gekauft"]
    ergebnis["waffensatz_b"] = _waffensatz_b(
        vorlage, items, regeln, final, jetzt["plaetze"], preise_stufe
    )
    if any(s.get("teuer") for s in ergebnis["schritte"]):
        ergebnis["hinweise"].append("teuer")
    if any(a in ("ring_einstimmen", "ring_infundieren") for a, _ in jetzt["teilmenge"]):
        ergebnis["hinweise"].append("ring_varianten")
    return ergebnis


def _suchen(aktionen, basis: dict, regeln: dict, umgebung: dict, mindestens: int, kaufbar: dict):
    """Beste Loesung ueber alle Teilmengen der Platz-Aktionen: (jetzt moeglich, ohne Sperren).
    Sperren sind fehlende Meisterschaften und zu wenig Relikte (`umgebung`; None = unbekannt,
    dann erlaubt).
    """
    tabelle = kauf_tabelle(basis["plaetze"] + len(aktionen), umgebung["ziel"], kaufbar)
    umgebung = {**umgebung, "mindestens": mindestens, "tabelle": tabelle}
    jetzt, alle = None, None
    for n in range(len(aktionen) + 1):
        for teilmenge in combinations(aktionen, n):
            loesung = _loesung(teilmenge, basis, regeln, umgebung)
            if loesung is None:
                continue
            arten = {a for a, _ in teilmenge}
            loesung["fehlt"] = _fehlende_voraussetzungen(arten, regeln, umgebung["meisterschaften"])
            relikte_da = umgebung["relikte_da"]
            if relikte_da is not None and loesung["relikte"] > relikte_da:
                loesung["fehlt"].append("relikte")
            if alle is None or _rangfolge(loesung) < _rangfolge(alle):
                alle = loesung
            if not loesung["fehlt"] and (jetzt is None or _rangfolge(loesung) < _rangfolge(jetzt)):
                jetzt = loesung
    return jetzt, alle


def _rangfolge(loesung: dict) -> tuple:
    """Billigste zuerst: Gold, dann Relikte, dann weniger Aktionen."""
    return loesung["kupfer"], loesung["relikte"], len(loesung["teilmenge"])


def _loesung(teilmenge, basis: dict, regeln: dict, umgebung: dict) -> dict | None:
    """Billigste Belegung fuer eine Teilmenge von Platz-Aktionen (None = Ziel nicht erreichbar).
    Probiert jede Aufteilung eigener Infusionen und je verschmiedetem Teil Retten oder Verlieren;
    bei Gleichstand gewinnt die erste Variante.
    """
    m = umgebung["mindestens"]
    bleiben = _bleibende(basis["teile"], teilmenge)
    angelegt = [s for t in bleiben for s in t["stufen"]]
    belegt = [t for t in basis["teile"] if t not in bleiben and t["stufen"]]
    nuetzlich = [t for t in belegt if max(t["stufen"]) >= m]
    plaetze = basis["plaetze"] + len(teilmenge)
    bestes = None
    for zutaten, vorrat, als_zutat in _zutat_varianten(teilmenge, regeln, umgebung):
        aktion_kosten = _aktionen_kosten(teilmenge, regeln, zutaten, umgebung["preise"])
        kupfer = sum(k for _, _, k, _ in aktion_kosten)
        fest = [(s, "angelegt") for s in angelegt if s >= m]
        fest += [(s, "bestand") for s in vorrat if s >= m]
        for n in range(len(nuetzlich) + 1):
            for retten in combinations(nuetzlich, n):
                eigene = fest + [(s, "ausgebaut") for t in retten for s in t["stufen"] if s >= m]
                eigene.sort(key=lambda e: (-e[0], HERKUNFT.index(e[1])))
                staerke = [s for s, _ in eigene]
                belegung = fuellen(plaetze, umgebung["ziel"], staerke, umgebung["tabelle"])
                if belegung is None:
                    continue
                gesamt = kupfer + n * regeln["entfernen"]["kupfer"] + belegung[0]
                if bestes is None or gesamt < bestes["kupfer"]:
                    bestes = {
                        "kupfer": gesamt,
                        "relikte": sum(r for _, _, _, r in aktion_kosten),
                        "teilmenge": teilmenge,
                        "aktion_kosten": aktion_kosten,
                        "plaetze": plaetze,
                        "angelegt": angelegt,
                        "als_zutat": als_zutat,
                        "entfernt": [t["slot"] for t in retten],
                        "verloren": {t["slot"]: t["stufen"] for t in belegt if t not in retten},
                        "eigene": eigene,
                        "genutzt": eigene[: belegung[1]],
                        "gekauft": belegung[2],
                    }
    return bestes


def _zutat_varianten(teilmenge, regeln: dict, umgebung: dict):
    """Aufteilungen eigener Infusionen, die eine Aktion auch als Zutat braucht: jede gibt es nur
    einmal, als Zutat kostet sie nichts, fehlt dann aber als Infusion. Variante `(zutaten,
    vorrat, als_zutat)`, meiste Zutaten zuerst.
    """
    ids = regeln["infusionen"]
    erste = ids["erste_id"]
    noetig = Counter()
    for art, _ in teilmenge:
        for z in regeln["aktionen"][art]["zutaten"]:
            if erste <= z["id"] <= ids["letzte_id"]:
                noetig[z["id"]] += z["anzahl"]
    vorrat = Counter(umgebung["bestand"])
    wahl = [range(min(n, vorrat[i - erste + 1]), -1, -1) for i, n in noetig.items()]
    for anzahl in product(*wahl):
        nimm = {i: k for i, k in zip(noetig, anzahl, strict=True) if k}
        als_zutat = Counter({i - erste + 1: k for i, k in nimm.items()})
        yield {**umgebung["zutaten"], **nimm}, sorted((vorrat - als_zutat).elements()), als_zutat


# ---------------------------------------------------------------- Ergebnis aufbereiten


def _schritte(loesung: dict, regeln: dict, preise_stufe: dict[int, int], offen: dict) -> list:
    """Schritte: Entfernen, Einstimmen, Infundieren, dann Infusionen (niedrig zuerst).

    `offen`: Teile der Vorlage und je Aktionsart, was im Spiel zu pruefen bleibt.
    """
    e = regeln["entfernen"]
    schritte = [
        {
            "art": "infusionen_entfernen",
            "platz": slot,
            "anzahl": len(next(t["stufen"] for t in offen["teile"] if t["slot"] == slot)),
            "kupfer": e["kupfer"],
            "relikte": 0,
            "weg": e["weg"],
        }
        for slot in loesung["entfernt"]
    ]
    verloren = dict(loesung["verloren"])
    for art, slot, kupfer, relikte in loesung["aktion_kosten"]:
        schritte.append(
            {
                "art": art,
                "platz": slot,
                "kupfer": kupfer,
                "relikte": relikte,
                "verloren": verloren.pop(slot, []),
                "pruefen": offen["pruefen"].get(art, []),
                "weg": regeln["aktionen"][art]["weg"],
            }
        )
    return schritte + _infusions_schritte(loesung, regeln, preise_stufe)


def _infusions_schritte(loesung: dict, regeln: dict, preise_stufe: dict[int, int]) -> list[dict]:
    """Infusionen je Stufe, niedrig zuerst; angelegte, die bleiben, brauchen keinen Schritt."""
    h = regeln["herstellen"]
    schritte = []
    for stufe in sorted({s for s, _ in loesung["genutzt"]} | set(loesung["gekauft"])):
        herkunft = [k for s, k in loesung["genutzt"] if s == stufe]
        kaufen = loesung["gekauft"].count(stufe)
        bestand, wieder = herkunft.count("bestand"), herkunft.count("ausgebaut")
        if not (kaufen or bestand or wieder):
            continue
        herstellen = None
        unten = preise_stufe.get(stufe - 1)
        if kaufen and stufe >= h["ab_stufe"] and unten is not None:
            einzeln = 2 * unten + h["reagens_kupfer"]
            # Zutaten je Stueck stehen am Preis, damit niemand den Reagens-Preis allein vergleicht.
            herstellen = {
                "kupfer": kaufen * einzeln,
                "weg": h["weg"],
                "billiger": einzeln < preise_stufe[stufe],
                "vorstufe": stufe - 1,
                "vorstufe_kupfer": unten,
                "reagens_kupfer": h["reagens_kupfer"],
            }
        schritte.append(
            {
                "art": "infusion_kaufen",
                "stufe": stufe,
                "anzahl": kaufen + bestand + wieder,
                "kaufen": kaufen,
                "bestand": bestand,
                "wieder": wieder,
                "kupfer": kaufen * preise_stufe[stufe] if kaufen else 0,
                "relikte": 0,
                "teuer": stufe >= regeln["preise"]["teuer_ab"],
                "herstellen": herstellen,
                "weg": regeln["kaufen"]["weg"],
            }
        )
    return schritte


def _summe(schritte: list[dict]) -> dict:
    """Kupfer und Relikte getrennt; dazu die Summe, wenn jede Stufe den billigeren Weg nimmt."""
    kupfer = sum(s["kupfer"] for s in schritte)
    sparen = sum(
        s["kupfer"] - s["herstellen"]["kupfer"]
        for s in schritte
        if s.get("herstellen") and s["herstellen"]["billiger"]
    )
    return {
        "kupfer": kupfer,
        "relikte": sum(s["relikte"] for s in schritte),
        "kupfer_herstellen": kupfer - sparen if sparen > 0 else None,
    }


def _bester_preis(summe: dict) -> int:
    """Kupfer des billigeren Wegs: mit Herstellen, wenn das billiger ist, sonst alles kaufen."""
    k = summe["kupfer_herstellen"]
    return summe["kupfer"] if k is None else k


def _platz_lage(basis: dict, teilmenge) -> dict:
    """Plaetze nach den Schmiede-Schritten, bevor Infusionen dazukommen. Verschmiedete Teile sind
    leer; andere eingesetzte Infusionen bleiben, auch unbekannte (ein Platz mit unbekannter
    Infusion ist nicht frei).
    """
    bleiben = _bleibende(basis["teile"], teilmenge)
    belegt = sorted((s for t in bleiben for s in t["stufen"]), reverse=True)
    unbekannt = sum(t["unbekannt"] for t in bleiben)
    danach = basis["plaetze"] + len(teilmenge)
    return {
        "jetzt": basis["plaetze"],
        "danach": danach,
        "frei": danach - len(belegt) - unbekannt,
        "belegt": belegt,
        "unbekannt": unbekannt,
    }


def _ersetzt(loesung: dict, teile: list[dict]) -> dict:
    """Eingesetzte Infusionen, die der Plan ueberschreibt: `ersetzt` (Stufen) und `ersetzt_teile`.
    Zuerst die niedrigsten bekannten, unbekannte erst zuletzt, weil sie wertvoll sein koennen.
    Teile in der Schmiede fehlen.
    """
    bleiben = _bleibende(teile, loesung["teilmenge"])
    genutzt = Counter(s for s, k in loesung["genutzt"] if k == "angelegt")
    ungenutzt = sorted((Counter(loesung["angelegt"]) - genutzt).elements())
    frei = loesung["plaetze"] - len(loesung["genutzt"]) - len(loesung["gekauft"])
    zu_viel = max(0, len(ungenutzt) + sum(t["unbekannt"] for t in bleiben) - frei)
    ersetzt = ungenutzt[:zu_viel]
    offen, rest_unbekannt = Counter(ersetzt), zu_viel - len(ersetzt)
    liste = []
    for teil in bleiben:
        anzahl = 0
        for stufe in teil["stufen"]:
            if offen[stufe] > 0:
                offen[stufe] -= 1
                anzahl += 1
        hier = min(rest_unbekannt, teil["unbekannt"])
        rest_unbekannt -= hier
        if anzahl or hier:
            liste.append({"platz": teil["slot"], "anzahl": anzahl, "unbekannt": hier})
    return {"ersetzt": ersetzt, "ersetzt_teile": liste}


def _belegung(loesung: dict) -> list[int]:
    """Stufen aller Infusionen nach dem Plan, hoch zuerst (Platz-Rechnung "13 x +9 = 117")."""
    return sorted([s for s, _ in loesung["genutzt"]] + loesung["gekauft"], reverse=True)


def _mischung(empfohlen: dict, summe: dict, mischung: dict | None, regeln, preise_stufe, offen):
    """Billigste Mischung aller Stufen, nur wenn sie billiger ist als der empfohlene Weg. Verglichen
    werden die gezeigten Summen (je Weg der billigere Preis, auf Silber gerundet).
    """
    if mischung is None or mischung["kupfer"] >= empfohlen["kupfer"]:
        return None
    schritte = _schritte(mischung, regeln, preise_stufe, offen)
    eigene = _summe(schritte)
    ersparnis = silber(_bester_preis(summe)) - silber(_bester_preis(eigene))
    if ersparnis <= 0:
        return None
    return {
        "stufen": sorted({s["stufe"] for s in schritte if s["art"] == "infusion_kaufen"}),
        "ersparnis": ersparnis,
        "schritte": schritte,
        "summe": eigene,
        **_ersetzt(mischung, offen["teile"]),
        "plaetze": mischung["plaetze"],
        "belegung": _belegung(mischung),
    }


def _spaeter(jetzt: dict | None, alle: dict | None, relikte_da: int | None) -> list[dict]:
    """Aktionen, die billiger waeren, aber gerade nicht gehen (Meisterschaft, Relikte)."""
    if alle is None or (jetzt is not None and _rangfolge(alle) >= _rangfolge(jetzt)):
        return []
    schon = set(jetzt["teilmenge"]) if jetzt else set()
    ersparnis = jetzt["kupfer"] - alle["kupfer"] if jetzt else None
    return [
        {
            "art": art,
            "platz": slot,
            "grund": alle["fehlt"],
            "relikte_noetig": alle["relikte"],
            "relikte_da": relikte_da,
            "ersparnis": ersparnis,
        }
        for art, slot in alle["teilmenge"]
        if (art, slot) not in schon
    ]


def _zusammenlegen(
    bestand: dict[int, int] | None, regeln: dict, verplant: Counter | None = None
) -> list[dict]:
    """Eigene Infusionen unter der Empfehlungsstufe, von denen zwei gleiche eine hoehere ergeben.
    `verplant` (je Stufe) setzt ein gezeigter Weg schon ein; nur der Rest zaehlt, sonst stuende
    dieselbe Infusion zweimal auf der Seite.
    """
    ids, h = regeln["infusionen"], regeln["herstellen"]
    grenze = regeln["empfehlung"]["stufe"]
    verplant = verplant or Counter()
    liste = []
    for item_id, gesamt in sorted((bestand or {}).items()):
        stufe = item_id - ids["erste_id"] + 1
        anzahl = gesamt - verplant[stufe]
        if ids["erste_id"] <= item_id <= ids["letzte_id"] and stufe < grenze and anzahl >= 2:
            paare = anzahl // 2
            liste.append(
                {
                    "stufe": stufe,
                    "anzahl": anzahl,
                    "ergibt": stufe + 1,
                    "paare": paare,
                    "kupfer": paare * h["reagens_kupfer"],
                    "relikte": 0,
                    "weg": h["weg"],
                }
            )
    return liste


def _waffensatz_b(vorlage, items, regeln, stufen_a, plaetze_a, preise_stufe) -> dict | None:
    """Zweiter Waffensatz: dieselben Stufen wie die Waffen im ersten (die Waffen tragen die
    niedrigsten Stufen). Stufen ohne Kaufpreis stehen in `nicht_kaufbar`; dann ist `kupfer` None,
    denn eine Teilsumme saehe wie der ganze Preis aus.
    """
    teile, _ = _teile(vorlage, items, regeln, regeln["plaetze"]["waffen_b"])
    plaetze = sum(t["plaetze"] for t in teile)
    if not plaetze:
        return None
    noetig = (_aufgefuellt(stufen_a, plaetze_a) + [0] * plaetze)[:plaetze]
    jetzt = _aufgefuellt([s for t in teile for s in t["stufen"]], plaetze)
    kaufen = [n for n, j in zip(sorted(noetig), jetzt, strict=True) if j < n]
    nicht_kaufbar = [s for s in kaufen if s not in preise_stufe]
    return {
        "plaetze": plaetze,
        "ar": sum(jetzt),
        "kaufen": kaufen,
        "nicht_kaufbar": nicht_kaufbar,
        "kupfer": None if nicht_kaufbar else sum(preise_stufe[s] for s in kaufen),
    }


def _aufgefuellt(stufen: list[int], plaetze: int) -> list[int]:
    """Stufen aufsteigend auf genau `plaetze` Plaetze (freie Plaetze als 0 vorn)."""
    stufen = sorted(stufen)[-plaetze:] if plaetze else []
    return [0] * (plaetze - len(stufen)) + stufen


def _hoeher_noetig(loesung: dict, stufe: int, noetig: int) -> bool:
    """True, wenn die Empfehlungsstufe in allen Plaetzen (plus staerkere eigene) nicht reicht."""
    eigene = [s for s, _ in loesung["eigene"]][: loesung["plaetze"]]
    return sum(eigene) + (loesung["plaetze"] - len(eigene)) * stufe < noetig


def _hinweise(vorlage, regeln, fraktalstufe, bestand, brieftasche, meisterschaften) -> list[str]:
    """Was die Rechnung nicht weiss oder bewusst weglaesst (Schluessel fuer die Seitentexte)."""
    hinweise = []
    slots = {t.get("slot") for t in vorlage.get("equipment") or []}
    if slots & set(regeln["plaetze"]["unterwasser"]):
        hinweise.append("unterwasser")
    if fraktalstufe is not None and fraktalstufe >= regeln["ziel"]["konto_boni_hinweis_ab"]:
        hinweise.append("konto_boni")
    for wert, name in (
        (bestand, "bestand_unbekannt"),
        (brieftasche, "relikte_unbekannt"),
        (meisterschaften, "meisterschaft_unbekannt"),
    ):
        if wert is None:
            hinweise.append(name)
    return hinweise

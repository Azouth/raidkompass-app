"""Unterreiter Fraktale von "Mein Charakter": Qual-Widerstand-Planer. Fehlt ein Recht oder antwortet
ein Teil nicht, ist er "unbekannt" (`None`, nie 0). Fehlt ein Ort des Bestands, rechnet der Plan
ganz ohne Bestand, weil ein halber vollstaendig aussaehe. Ein Zielwechsel liest nur den
Zwischenspeicher.
"""

from __future__ import annotations

from raidkompass import bezugswege, gw2api, qualwiderstand
from raidkompass.app.api_charakter import (
    geheim_abfangen,
    seitendaten,
    vorlage_waehlen,
)
from raidkompass.gw2api import Antwort
from raidkompass.gw2modelle import ABLAGE, MATERIAL, Inventar

# Die Pruefung "ein Modell fuer alle Orte" (test_019_review) liest Stapel und Tasche hier.
from raidkompass.gw2modelle import Stapel as Stapel
from raidkompass.gw2modelle import Tasche as Tasche
from raidkompass.konfig import konfig_datei

BESTAND_ORTE = ("bank", "gemeinsam", "material", "inventar")


def preis_ids(regeln: dict) -> list[int]:
    """Item-IDs fuer `/v2/commerce/prices`: alle Qual-Infusionen und handelbare Zutaten."""
    ids = regeln["infusionen"]
    zutaten = {
        z["id"] for a in regeln["aktionen"].values() for z in a["zutaten"] if z.get("handel")
    }
    return [*range(ids["erste_id"], ids["letzte_id"] + 1), *sorted(zutaten)]


def _zaehlen(orte: dict[str, list]) -> dict[int, int]:
    """Anzahl je Item-ID ueber alle gelesenen Orte."""
    bestand: dict[int, int] = {}
    for ort, liste in orte.items():
        if ort == "inventar":
            liste = [p for t in liste["bags"] if t for p in t["inventory"]]
        for platz in liste:
            if platz:
                bestand[platz["id"]] = bestand.get(platz["id"], 0) + platz["count"]
    return bestand


class FraktaleApi:
    """Mixin; nutzt `_gw2_zugang` aus `CharakterApi`."""

    @geheim_abfangen
    def fraktale(self, name: str, vorlage: int | None = None, ziel: int | None = None) -> dict:
        """Seitendaten des Unterreiters Fraktale (Charakter, Vorlage, Ziel-Fraktalstufe)."""
        gw2 = self._gw2_zugang()
        unbekannt = self._charakter_unbekannt(name)
        if unbekannt is not None:
            return unbekannt
        regeln = konfig_datei("qualwiderstand.json")
        geladen = gw2.ausruestung_laden(name)
        if geladen.daten is None:
            return seitendaten(geladen)
        tab = vorlage_waehlen(geladen.daten["vorlagen"], vorlage)
        if tab is None:
            return seitendaten(geladen, keine_vorlage=True)
        teile = {
            "konto": gw2.hole("konto", gw2api.Konto),
            "meisterschaften": gw2.hole("meisterschaften_konto", gw2api.MEISTERSCHAFTEN),
            "brieftasche": gw2.hole("brieftasche", gw2api.BRIEFTASCHE),
            "bank": gw2.hole("bank", ABLAGE),
            "gemeinsam": gw2.hole("gemeinsam", ABLAGE),
            "material": gw2.hole("material", MATERIAL),
            "inventar": gw2.hole("inventar", Inventar, pfad={"name": name}),
            "preise": gw2.hole_ids("preise", preis_ids(regeln), gw2api.Preis),
        }
        if any(t.status == "laedt" for t in teile.values()):
            return seitendaten(Antwort("laedt"))
        daten = {k: t.daten for k, t in teile.items()}
        orte = {o: daten[o] for o in BESTAND_ORTE}
        if any(liste is None for liste in orte.values()):
            orte = {}
        preise = {
            p["id"]: {"kupfer": p["sells"]["unit_price"], "menge": p["sells"]["quantity"]}
            for p in daten["preise"] or []
        }
        fraktalstufe = (daten["konto"] or {}).get("fractal_level")
        ergebnis = qualwiderstand.plan(
            tab,
            geladen.daten["items"],
            ziel=ziel,
            fraktalstufe=fraktalstufe,
            bestand=_zaehlen(orte) if orte else None,
            brieftasche=_als_dict(daten["brieftasche"], "value"),
            meisterschaften=_als_dict(daten["meisterschaften"], "level"),
            preise=preise or None,
            regeln=regeln,
        )
        # Die Weg-Karte zeigt Kosten je Stueck mit Live-Preis und Bestand aus der Brieftasche;
        # die Kosten des Schritts stehen am Schritt selbst.
        lage = bezugswege.lage_aus_api(
            konto=daten["konto"],
            brieftasche=daten["brieftasche"],
            preise=daten["preise"],
            preise_zeit=teile["preise"].stand,
        )
        mischung = ergebnis["mischung"]
        for schritt in [
            *ergebnis["schritte"],
            *(mischung["schritte"] if mischung else []),
            *ergebnis["zusammenlegen"],
        ]:
            schritt["anleitung"] = bezugswege.weg(schritt["weg"], lage)
            if schritt.get("herstellen"):
                h = schritt["herstellen"]
                h["anleitung"] = bezugswege.weg(h["weg"], lage)
        mit_daten = [geladen, *(t for t in teile.values() if t.daten is not None)]
        gesamt = gw2api.zusammen(mit_daten, lambda _: None)
        gesamt.fehlende_rechte = sorted({r for t in teile.values() for r in t.fehlende_rechte})
        return seitendaten(
            gesamt,
            **ergebnis,
            vorlage=tab["tab"],
            vorlage_name=tab["name"],
            fraktalstufe=fraktalstufe,
            bestand_orte=sorted(orte, key=BESTAND_ORTE.index),
            preise_zeit=teile["preise"].stand if preise else None,
        )


def _als_dict(liste: list[dict] | None, feld: str) -> dict[int, int] | None:
    """Liste `[{id, <feld>}]` als `{id: wert}`; None bleibt None (unbekannt)."""
    return None if liste is None else {e["id"]: e[feld] for e in liste}

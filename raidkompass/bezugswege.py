"""Wege "Wo bekomme ich das?" je Befund- oder Schritt-Art aus `konfig/wege.json`, geordnet fuer die
Lage des Spielers: unpassende Wege fallen weg (`ausgeblendet`), was aus gebundener Waehrung
bezahlbar ist, kommt zuerst, Wege ohne Gilde oder ausverkauft ganz hinten. Geld ist ueberall
ganze Kupfer; `sofort` wird nie geraten.
"""

from __future__ import annotations

import copy
import functools
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from raidkompass import sprache
from raidkompass.konfig import konfig_datei

KUPFER_JE_GOLD = 10_000


@dataclass(frozen=True)
class Lage:
    """Was ueber den Spieler bekannt ist; None heisst unbekannt (kein Recht, keine Daten). Gold
    steht in Kupfer, `preise` ist der Sofortkauf in Kupfer.
    """

    gruppe: str | None = None
    werte: str | None = None
    gilde: bool | None = None
    brieftasche: Mapping[int, int] | None = None
    preise: Mapping[int, int] | None = None
    preise_zeit: float | None = None
    vault: Mapping[int, dict] | None = None


def in_kupfer(gold: float) -> int:
    """Gold aus der Datei in ganze Kupfer (halbe auf); ueber Decimal, damit 0,0018 genau 18 ist."""
    return int((Decimal(str(gold)) * KUPFER_JE_GOLD).to_integral_value(ROUND_HALF_UP))


def daten() -> dict:
    """`wege.json` mit Geld in Kupfer und Texten in der Sprache der App (`sprache.ueberlagern`),
    einmal gelesen und geteilt, darum nie veraendern."""
    return _daten(sprache.aktuell())


@functools.cache
def _daten(code: str) -> dict:
    roh = sprache.ueberlagern("wege", "wege", copy.deepcopy(konfig_datei("wege.json")), code)
    for w in roh["wege"]:
        k = w["kosten"]
        gold = k.pop("gold")
        k["kupfer"] = in_kupfer(gold)
        k["kupfer_bis"] = in_kupfer(k.pop("gold_bis", gold))
        for p in w["preis_items"]:
            p["richtwert_kupfer"] = in_kupfer(p.pop("richtwert"))
    return roh


def alle() -> list[dict]:
    """Alle Wege aus der Konfig (ungeordnet, ohne Lage)."""
    return daten()["wege"]


def werte_art(attribute: Iterable[str]) -> str:
    """'andere' bei Zustand, Heilung oder Segen in den Attributen (/v2/itemstats), sonst 'kraft'."""
    andere = set(daten()["werte_arten"]["andere_wenn"])
    return "andere" if andere & set(attribute) else "kraft"


def lage_aus_api(
    gruppe: str | None = None,
    werte: str | None = None,
    konto: dict | None = None,
    brieftasche: list[dict] | None = None,
    preise: list[dict] | None = None,
    preise_zeit: float | None = None,
    vault_angebote: list[dict] | None = None,
    vault_konto: list[dict] | None = None,
) -> Lage:
    """Lage aus Antworten der GW2-API (Konto, Brieftasche, Preise, Gewoelbe). Fehlt eine Antwort
    (kein Recht, nicht erreichbar), bleibt dieser Teil unbekannt.
    """
    vault = None
    if vault_angebote is not None or vault_konto is not None:
        vault = {a["id"]: {"cost": a["cost"]} for a in vault_angebote or []}
        for a in vault_konto or []:
            vault.setdefault(a["id"], {}).update(
                cost=a["cost"], purchased=a.get("purchased"), purchase_limit=a.get("purchase_limit")
            )
    if preise is not None:
        preise = {p["id"]: p["sells"]["unit_price"] for p in preise if p["sells"]["unit_price"] > 0}
    return Lage(
        gruppe=gruppe,
        werte=werte,
        gilde=None if konto is None else konto["gilde"],
        brieftasche=None if brieftasche is None else {w["id"]: w["value"] for w in brieftasche},
        preise=preise,
        preise_zeit=preise_zeit,
        vault=vault,
    )


def _vault(w: dict, lage: Lage) -> dict | None:
    """Gewoelbe-Angebot mit Preis der Saison und Rest (None = unbekannt)."""
    angebot = w.get("vault_angebot")
    if not angebot:
        return None
    live = (lage.vault or {}).get(angebot["id"], {})
    gekauft, grenze = live.get("purchased"), live.get("purchase_limit")
    rest = None if gekauft is None or grenze is None else max(grenze - gekauft, 0)
    return dict(angebot, preis=live.get("cost", angebot["preis"]), rest=rest, live="cost" in live)


def _waehrungen(w: dict, lage: Lage, vault: dict | None) -> list[dict]:
    """Gebundene Waehrungen eines Wegs mit Namen, Menge und Bestand aus der Brieftasche."""
    k = w["kosten"]
    ids = konfig_datei("waehrungen.json")["ids"]
    teile = [dict(k["waehrung"], waehrung=k["waehrung"]["id"])] if k["waehrung"] else []
    if k["relikte"]:
        teile.append({"waehrung": ids["relikte"], "menge": k["relikte"]})
    teile += [a for a in k.get("dazu", []) if "waehrung" in a]
    namen = daten()["waehrungen"]
    ergebnis = []
    for t in teile:
        # Im Gewoelbe gilt der Preis der laufenden Saison, nicht der aus der Datei.
        menge = vault["preis"] if vault and t["waehrung"] == ids["ruhm"] else t["menge"]
        hast = None if lage.brieftasche is None else lage.brieftasche.get(t["waehrung"], 0)
        ergebnis.append(
            {
                "id": t["waehrung"],
                "name": namen[str(t["waehrung"])],
                "menge": menge,
                "bis": t.get("bis"),
                "hast": hast,
                "reicht": None if hast is None else hast >= menge,
            }
        )
    return ergebnis


def _zeit(
    w: dict, lage: Lage, waehrungen: list[dict], machbar: bool | None, fehlt: list[str]
) -> tuple[str, str | None]:
    """Stufe und Text der Zeit; `sofort` ohne Text, wenn der Bestand den Weg heute bezahlt."""
    pruefbar = set(daten()["zeit_sofort_bei"])
    offen = [
        v
        for v in w["voraussetzungen"]
        if v["art"] not in pruefbar or (v["art"] == "gilde" and lage.gilde is not True)
    ]
    # Nur mit gebundener Waehrung: ein reiner Gold-Weg (Handwerk) wird durch Gold nicht schneller.
    if waehrungen and machbar is True and not fehlt and not offen:
        return "sofort", None
    return w["zeit"], w["zeit_text"]


def _kupfer(w: dict, lage: Lage) -> dict:
    """Kupfer von/bis je Stueck: fester Anteil plus Handelsposten-Teile (live oder Richtwert).
    Live: `zeit` ist der Abruf (Zeitstempel); sonst `stand`, das Datum des Richtwerts.
    """
    k = w["kosten"]
    preise = lage.preise or {}
    teile = 0
    alle_live = bool(w["preis_items"])
    for p in w["preis_items"]:
        if p["id"] in preise:
            teile += preise[p["id"]] * p["menge"]
        else:
            teile += p["richtwert_kupfer"] * p["menge"]
            alle_live = False
    return {
        "von": k["kupfer"] + teile,
        "bis": k["kupfer_bis"] + teile,
        "live": alle_live,
        "zeit": lage.preise_zeit if alle_live else None,
        "stand": None if alle_live else k["richtwert_stand"],
    }


def bewerten(w: dict, lage: Lage | None = None) -> dict:
    """Ein Weg mit `anzeige`: Kupfer (live oder Richtwert mit Stand), Waehrungen mit Bestand,
    Zutaten, Gewoelbe-Angebot, `machbar` (Bestand reicht True/False, unbekannt None), `fehlt`,
    `zeit` und `zeit_text` (siehe oben).
    """
    lage = lage or Lage()
    vault = _vault(w, lage)
    kupfer = _kupfer(w, lage)
    waehrungen = _waehrungen(w, lage, vault)
    zutaten = [
        {"id": a["item"], "name": daten()["items"][str(a["item"])], "menge": a["menge"]}
        for a in w["kosten"].get("dazu", [])
        if "item" in a
    ]
    reicht = [x["reicht"] for x in waehrungen]
    if lage.brieftasche is not None and kupfer["von"]:
        gold = konfig_datei("waehrungen.json")["ids"]["gold"]  # Wert in Kupfer
        reicht.append(lage.brieftasche.get(gold, 0) >= kupfer["von"])
    if False in reicht:
        machbar = False
    elif reicht and None not in reicht:
        machbar = True
    else:
        machbar = None
    fehlt = []
    if lage.gilde is False and any(v["art"] == "gilde" for v in w["voraussetzungen"]):
        fehlt.append("gilde")
    if vault and vault["rest"] == 0:
        fehlt.append("vault_leer")
    zeit, zeit_text = _zeit(w, lage, waehrungen, machbar, fehlt)
    anzeige = {
        "kupfer": kupfer,
        "waehrungen": waehrungen,
        "zutaten": zutaten,
        "vault": vault,
        "machbar": machbar,
        "aus_bestand": machbar is True and bool(waehrungen),
        "fehlt": fehlt,
        "zeit": zeit,
        "zeit_text": zeit_text,
    }
    return dict(w, anzeige=anzeige)


def wege(art: str, lage: Lage | None = None) -> dict:
    """Wege fuer eine Befund- oder Schritt-Art in dieser Lage: `{"guenstig", "teurer",
    "ausgeblendet"}`. Zuerst, was aus dem Bestand bezahlbar ist, dann nach `rang`; Wege, denen
    etwas fehlt, ganz hinten.
    """
    lage = lage or Lage()
    passend, ausgeblendet = [], 0
    for w in alle():
        if art not in w["fuer"]:
            continue
        if lage.gruppe and "gruppen" in w and lage.gruppe not in w["gruppen"]:
            continue
        if lage.werte and lage.werte not in w["passt_zu"]:
            ausgeblendet += 1
            continue
        passend.append(bewerten(w, lage))

    def reihenfolge(w: dict) -> tuple:
        a = w["anzeige"]
        return bool(a["fehlt"]), not a["aus_bestand"], w["rang"]

    passend.sort(key=reihenfolge)
    return {
        "guenstig": [w for w in passend if not w["teuer"]],
        "teurer": [w for w in passend if w["teuer"]],
        "ausgeblendet": ausgeblendet,
    }


def weg(weg_id: str, lage: Lage | None = None) -> dict | None:
    """Ein Weg nach ID mit `anzeige`, sonst None (fuer Planer-Schritte mit festem Weg)."""
    gefunden = next((w for w in alle() if w["id"] == weg_id), None)
    return None if gefunden is None else bewerten(gefunden, lage)

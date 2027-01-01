"""Unterreiter Ausruestung von "Mein Charakter". Prueft die gewaehlte Vorlage mit dem
Ausruestungs-TUeV (`ausruestung.py`) und haengt je Befund Bezugswege an. Gruppe, Gilde,
Brieftasche, Preise und Gewoelbe-Angebote sind Zugabe: fehlt ein Recht, bleibt der Teil unbekannt
und die Befunde kommen trotzdem. Status `laedt`: die Seite fragt nach.
"""

from __future__ import annotations

from raidkompass import ausruestung, bezugswege, gw2api, qualwiderstand, symbole
from raidkompass.app.api_charakter import (
    geheim_abfangen,
    seitendaten,
    vorlage_waehlen,
)
from raidkompass.konfig import konfig_datei


def _werte_arten(vorlage: dict, items: dict, werte: dict) -> dict[str | None, str]:
    """Werte-Art ("kraft" oder "andere") je Platz; Schluessel None gilt fuer die ganze Vorlage.
    Leere Plaetze und Befunde ohne Platz nehmen die Art der ganzen Vorlage: ein Teil mit Zustand,
    Heilung oder Segen genuegt dort fuer "andere".
    """
    je_platz: dict[str | None, list[str]] = {}
    for teil in vorlage["equipment"]:
        details = (items.get(teil["id"]) or {}).get("details") or {}
        wahl = teil.get("stats") or details.get("infix_upgrade")
        if not wahl or wahl["id"] not in werte:
            continue
        je_platz[teil["slot"]] = [a["attribute"] for a in werte[wahl["id"]]["attributes"]]
    arten: dict[str | None, str] = {p: bezugswege.werte_art(a) for p, a in je_platz.items()}
    if je_platz:
        arten[None] = bezugswege.werte_art([a for liste in je_platz.values() for a in liste])
    return arten


def _wege_ids(arten: set[str]) -> tuple[list[int], list[int]]:
    """Item-IDs fuer Live-Preise und IDs der Gewoelbe-Angebote aller Wege dieser Befund-Arten."""
    wege = [w for w in bezugswege.alle() if arten & set(w["fuer"])]
    preise = sorted({p["id"] for w in wege for p in w["preis_items"]})
    vault = sorted({w["vault_angebot"]["id"] for w in wege if w.get("vault_angebot")})
    return preise, vault


class AusruestungApi:
    """Mixin; nutzt `_gw2_zugang` aus `CharakterApi` und `_symbole_zugang` aus `BewertungApi`."""

    def _ausruestung_bild(
        self, vorlage: dict, items: dict, angelegt: gw2api.Antwort
    ) -> tuple[dict, gw2api.Antwort | None]:
        """Daten fuer das Bild der Ausruestung, gemeinsam fuer "Mein Charakter" und den
        Raid-Build-Abgleich: `getragen` und `symbole`. Das Relikt steht nur in der angelegten
        Ausruestung, darum nur bei der aktiven Vorlage.
        """
        liste = ausruestung.getragen(vorlage, items)
        relikt_antwort = None
        relikt_id = self._relikt_id(vorlage, angelegt)
        if relikt_id is not None:
            # Liegt das Item schon vor (Bestand des Abgleichs), braucht es keine eigene Anfrage.
            if relikt_id in items:
                relikt_items = [items[relikt_id]]
            else:
                relikt_antwort = self._gw2_zugang().hole_ids("items", [relikt_id], gw2api.Item)
                relikt_items = relikt_antwort.daten or []
            for item in relikt_items:
                liste.append(
                    {
                        "platz": konfig_datei("ausruestung.json")["relikt"]["platz"],
                        "gruppe": "relikt",
                        "id": item["id"],
                        "name": item["name"],
                        "seltenheit": item["rarity"],
                        "icon": item.get("icon"),
                        "zweihand": False,
                    }
                )
        uris = self._symbole_zugang().daten_uris(e["icon"] for e in liste if e["icon"])
        getragen = {
            e["platz"]: {
                **{k: v for k, v in e.items() if k != "icon"},
                "symbol": symbole.schluessel(e["icon"]),
            }
            for e in liste
        }
        bild = {"getragen": getragen, "symbole": uris}
        return bild, relikt_antwort

    @staticmethod
    def _relikt_id(vorlage: dict, angelegt: gw2api.Antwort) -> int | None:
        """Item-ID des angelegten Relikts, wenn die Vorlage aktiv und die Ausruestung gelesen."""
        if not vorlage.get("is_active") or angelegt.daten is None:
            return None
        platz = konfig_datei("ausruestung.json")["relikt"]["platz"]
        return next((t["id"] for t in angelegt.daten["equipment"] if t.get("slot") == platz), None)

    @geheim_abfangen
    def ausruestung(self, name: str, vorlage: int | None = None) -> dict:
        """Befunde der Vorlage `vorlage` (sonst der aktiven) von Charakter `name`, je mit Wegen.
        Befunde gleicher Art, Gruppe und Werte-Art teilen sich die Wege; bei Arten mit
        `zum_planer` ist `wege` None, die Seite verweist auf den Planer.
        """
        gw2 = self._gw2_zugang()
        unbekannt = self._charakter_unbekannt(name)
        if unbekannt is not None:
            return unbekannt
        kerndaten = gw2.hole("kern", gw2api.Kern, pfad={"name": name})
        geladen = gw2.ausruestung_laden(name)
        gesamt = gw2api.zusammen([kerndaten, geladen], lambda _: None)
        if kerndaten.daten is None or geladen.daten is None:
            return seitendaten(gesamt)
        gewaehlt = vorlage_waehlen(geladen.daten["vorlagen"], vorlage)
        if gewaehlt is None:
            return seitendaten(gesamt, keine_vorlage=True)
        angelegt = gw2.hole("charakter", gw2api.Charakter, pfad={"name": name})
        relikt = None
        regeln = konfig_datei("ausruestung.json")
        if angelegt.daten is not None:
            platz = regeln["relikt"]["platz"]
            relikt = any(t["slot"] == platz for t in angelegt.daten["equipment"])
        ergebnis = ausruestung.tuev(
            gewaehlt,
            geladen.daten["items"],
            geladen.daten["werte"],
            regeln,
            klasse=kerndaten.daten["profession"],
            stufe=kerndaten.daten["level"],
            relikt=relikt,
        )
        # Qual-Widerstand aus dem Planer (eine Rechnung fuer beide Unterreiter).
        qual = qualwiderstand.ar(gewaehlt, geladen.daten["items"])
        zum_planer = {a for a, e in regeln["arten"].items() if e.get("zum_planer")}
        preis_ids, vault_ids = _wege_ids({b["art"] for b in ergebnis["befunde"]} - zum_planer)
        lage_teile = {
            "konto": gw2.hole("konto", gw2api.Konto),
            "brieftasche": gw2.hole("brieftasche", gw2api.BRIEFTASCHE),
            "preise": gw2.hole_ids("preise", preis_ids, gw2api.Preis),
            "vault_angebote": gw2.hole_ids("vault_angebote", vault_ids, gw2api.VaultAngebot),
            "vault_konto": gw2.hole("vault_konto_angebote", gw2api.KONTO_ANGEBOTE),
        }
        arten = _werte_arten(gewaehlt, geladen.daten["items"], geladen.daten["werte"])
        wege: dict[str, dict] = {}
        for b in ergebnis["befunde"]:
            if b["art"] in zum_planer:
                b["wege"] = None
                continue
            werte = arten.get(b["platz"], arten.get(None))
            schluessel = f"{b['art']}|{b['gruppe'] or ''}|{werte or ''}"
            b["wege"] = schluessel
            if schluessel not in wege:
                lage = bezugswege.lage_aus_api(
                    gruppe=b["gruppe"],
                    werte=werte,
                    konto=lage_teile["konto"].daten,
                    brieftasche=lage_teile["brieftasche"].daten,
                    preise=lage_teile["preise"].daten,
                    preise_zeit=lage_teile["preise"].stand,
                    vault_angebote=lage_teile["vault_angebote"].daten,
                    vault_konto=lage_teile["vault_konto"].daten,
                )
                wege[schluessel] = bezugswege.wege(b["art"], lage)
        bild, relikt_antwort = self._ausruestung_bild(gewaehlt, geladen.daten["items"], angelegt)
        # Laedt eine Zugabe noch, fragt die Seite nach. Fehlende Rechte der Zugaben verschweigt sie,
        # weil die Befunde ohne sie vollstaendig sind (nur die Reihenfolge der Wege ist dann
        # ungenauer).
        zugaben = [angelegt, *lage_teile.values(), *filter(None, [relikt_antwort])]
        if gesamt.status == "ok" and any(t.status == "laedt" for t in zugaben):
            gesamt.status = "laedt"
        return seitendaten(
            gesamt,
            vorlage=gewaehlt["tab"],
            vorlage_name=gewaehlt["name"],
            **ergebnis,
            wege=wege,
            fang_an=regeln["fang_an"],
            qual_widerstand={"ar": qual["ar"], "bereit_bis": qual["bereit_bis"]},
            **bild,
        )

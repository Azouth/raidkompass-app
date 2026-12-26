"""Unterreiter Woche von "Mein Charakter" (kontoweit): holt Raids, Wizard's Vault, Tagesfraktale und
Brieftasche ueber den GW2-Client; `wochenplan.py` rechnet die Seitendaten. Jeder Teil steht fuer
sich: fehlt ein Recht, zeigt nur er weniger. Die Modelle behalten nur Zahlen, IDs und Namen (User
Agreement 2.2.3 ii).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from pydantic import Field

from raidkompass import gw2api, qualwiderstand, wochenplan
from raidkompass.app.api_charakter import geheim_abfangen, seitendaten, vorlage_waehlen
from raidkompass.gw2api import Antwort, Basis, Id, Kurz, Text
from raidkompass.konfig import konfig_datei

Zahl = Annotated[int, Field(ge=0)]


class RaidEreignis(Basis):
    """Begegnung oder Checkpoint in `/v2/raids` (Slug wie `vale_guardian`)."""

    id: Kurz
    type: Kurz = ""


class RaidFluegel(Basis):
    """Ein Fluegel mit seinen Begegnungen."""

    id: Kurz
    events: Annotated[list[RaidEreignis], Field(max_length=20)] = []


class Raid(Basis):
    """Ein Eintrag aus `/v2/raids?ids=all`."""

    id: Kurz
    wings: Annotated[list[RaidFluegel], Field(max_length=12)] = []


class VaultZeitraum(Basis):
    """`/v2/account/wizardsvault/daily` oder `weekly`, nur der Gesamtfortschritt.

    Nicht fuer `special`: der Endpunkt hat keine meta-Felder.
    """

    meta_progress_current: Zahl
    meta_progress_complete: Zahl
    meta_reward_astral: Zahl = 0
    meta_reward_claimed: bool = False


class Saison(Basis):
    """`/v2/wizardsvault`: Ende der Saison als ISO-Zeit."""

    end: Kurz


class Kategorie(Basis):
    """`/v2/achievements/categories/{id}`: IDs der Erfolge von heute."""

    achievements: Annotated[list[Id], Field(max_length=200)] = []


class Erfolg(Basis):
    """`/v2/achievements`: nur ID und Name."""

    id: Id
    name: Text


RAIDS = Annotated[list[Raid], Field(max_length=30)]
ERLEDIGT = Annotated[list[Kurz], Field(max_length=200)]


def _teil(pflicht: list[Antwort], daten, letzter_reset: float, weitere_rechte=()) -> dict:
    """Ein Teil der Seite: Status und Stand aus den noetigen Abrufen, `daten` aus wochenplan.
    `weitere_rechte` nennt Rechte, ohne die der Teil nur weniger zeigt (z. B. "wie oft noch").
    """
    gesamt = gw2api.zusammen(pflicht, lambda _: None)
    fehlend = sorted({*gesamt.fehlende_rechte, *weitere_rechte})
    return {
        **seitendaten(gesamt),
        "fehlende_rechte": fehlend,
        "vor_reset": wochenplan.vor_reset(gesamt.stand, letzter_reset),
        "daten": daten,
    }


def _konto(brieftasche, erledigt, regeln: dict) -> dict | None:
    """Kontostand und, getrennt davon, die geschaetzten Magnetitscherben dieser Woche."""
    stand = wochenplan.kontostand(brieftasche, regeln)
    if stand is None:
        return None
    return {**stand, "magnetit_woche": wochenplan.magnetit_woche(erledigt, regeln)}


def _ausruestung(geladen: Antwort, auswahl: dict) -> dict | None:
    """Charakter, Vorlage und hoechste Fraktalstufe, fuer die ihr Qual-Widerstand reicht. None,
    solange die Ausruestung fehlt: die Seite sagt dann "nicht geprueft".
    """
    if geladen.daten is None:
        return None
    tab = vorlage_waehlen(geladen.daten["vorlagen"], auswahl.get("vorlage"))
    if tab is None:
        return {"name": auswahl["name"], "keine_vorlage": True}
    return {
        "name": auswahl["name"],
        "vorlage": tab["tab"],
        "vorlage_name": tab["name"],
        "bereit_bis": qualwiderstand.ar(tab, geladen.daten["items"])["bereit_bis"],
    }


class WocheApi:
    """Mixin; nutzt `_gw2_zugang` aus `CharakterApi` und `_auswahl` (gemerkte Charakterwahl)."""

    @geheim_abfangen
    def woche(self) -> dict:
        """Seitendaten des Unterreiters Woche. `status` ist "ok", sobald ein Teil Daten hat; ein
        fehlendes Recht allein haelt die anderen Teile nie auf.
        """
        gw2 = self._gw2_zugang()
        regeln = konfig_datei("wochenplan.json")
        reset = wochenplan.reset(datetime.now(UTC), regeln)
        abrufe: list[Antwort] = []

        def hole(name: str, modell, **wahl) -> Antwort:
            antwort = gw2.hole(name, modell, **wahl)
            abrufe.append(antwort)
            return antwort

        def hole_ids(name: str, ids, modell) -> Antwort:
            antwort = gw2.hole_ids(name, ids, modell)
            abrufe.append(antwort)
            return antwort

        def hole_ausruestung(name: str) -> Antwort:
            antwort = gw2.ausruestung_laden(name)
            abrufe.append(antwort)
            return antwort

        aufbau = hole("raids", RAIDS, params={"ids": "all"})
        erledigt = hole("raids_konto", ERLEDIGT)
        raids = wochenplan.raids(aufbau.daten, erledigt.daten, regeln)

        tag, woche = hole("vault_tag", VaultZeitraum), hole("vault_woche", VaultZeitraum)
        vault = wochenplan.vault(tag.daten, woche.daten, regeln)

        oeffentlich = hole_ids("vault_angebote", regeln["vault"]["angebote"], gw2api.VaultAngebot)
        items = oeffentlich
        if oeffentlich.daten is not None:
            items = hole_ids("items", [a["item_id"] for a in oeffentlich.daten], gw2api.Item)
        saison = hole("vault_saison", Saison)
        eigene = hole("vault_konto_angebote", gw2api.KONTO_ANGEBOTE)
        angebote = wochenplan.angebote(
            oeffentlich.daten, eigene.daten, items.daten, saison.daten, regeln
        )

        kategorie = hole(
            "erfolge_kategorie", Kategorie, pfad={"id": regeln["fraktale"]["kategorie"]}
        )
        heute = kategorie
        if kategorie.daten is not None:
            heute = hole_ids("erfolge", kategorie.daten["achievements"], Erfolg)
        konto = hole("konto", gw2api.Konto)
        stufe = (konto.daten or {}).get("fractal_level")
        rechte = gw2.rechte()
        # Ohne progression fehlt die Fraktalstufe in /v2/account; die Liste kommt trotzdem.
        ohne_stufe = rechte.status == "ok" and "progression" not in rechte.daten
        fraktale = wochenplan.fraktale(heute.daten, stufe, regeln)
        auswahl = self._auswahl()
        if fraktale is not None:
            fraktale["ausruestung"] = None
            if auswahl and self._charakter_unbekannt(auswahl["name"]) is None:
                fraktale["ausruestung"] = _ausruestung(hole_ausruestung(auswahl["name"]), auswahl)

        geld = hole("brieftasche", gw2api.BRIEFTASCHE)

        teile = {
            # /v2/raids erkennt nur neue Begegnungen; sonst kommen die Fluegel aus der Konfig.
            "raids": _teil(
                [erledigt, *([aufbau] if aufbau.status == "laedt" else [])],
                raids,
                reset["woche_letzter"],
            ),
            "vault": _teil([tag, woche], vault, reset["tag_letzter"]),
            "angebote": _teil(
                [oeffentlich, items, saison],
                angebote,
                reset["woche_letzter"],
                eigene.fehlende_rechte,
            ),
            "fraktale": _teil(
                [kategorie, heute],
                fraktale,
                reset["tag_letzter"],
                ["progression"] if ohne_stufe else [],
            ),
            "konto": _teil(
                [geld],
                _konto(geld.daten, erledigt.daten, regeln),
                reset["tag_letzter"],
            ),
        }
        laedt = any(a.status == "laedt" for a in abrufe)
        mit_daten = [t for t in teile.values() if t["status"] == "ok" or t["stand"] is not None]
        if not mit_daten:
            gesamt = gw2api.zusammen(
                [a for a in abrufe if a.status != "recht_fehlt"], lambda _: None
            )
            status = "laedt" if laedt else gesamt.status
            return seitendaten(Antwort(status), reset=reset, teile=teile)
        staende = [t["stand"] for t in mit_daten if t["stand"] is not None]
        ueberblick = Antwort(
            "ok",
            stand=min(staende) if staende else None,
            alt=laedt or any(t["alt"] for t in teile.values()),
            fehlende_rechte=sorted({r for t in teile.values() for r in t["fehlende_rechte"]}),
        )
        return seitendaten(ueberblick, reset=reset, teile=teile)

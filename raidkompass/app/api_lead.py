"""Raid-Abend-Teil der Api: "Dein Abend" fuer alle (nur lokale Logs, ohne Server) und die
Lead-Aktionen. `_ist_lead` ist die einzige Rollenpruefung in Python; ohne Lead-Rolle steht in
jeder Lage-Aussage `ansage: null`. Dass ein Menue etwas versteckt, reicht nie.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import UTC, datetime

from kern.ui.api_basis import fehler_abfangen

from raidkompass import (
    abend,
    abend_lage,
    einstellungen,
    guides,
    katalog,
    noten,
    serverzeit,
    zusammenfassung,
)
from raidkompass.app.betrieb import Betrieb
from raidkompass.app.zugang import FREI
from raidkompass.bericht import BerichtFehler, bericht_fuer
from raidkompass.datenbank import Datenbank
from raidkompass.konfig import Konfig, konfig_datei

LEAD_ROLLEN = ("raidlead", "admin")
KEIN_LEAD = {"fehler": "kein_lead"}
# Karten der Raid-Abend-Seite, die zugeklappt starten (Seite unter 3000 px); offen bleibt, was
# der Lead aufklappt.
ABEND_KLAPPEN = ("raster", "tode", "gehapert", "cc", "boons")


def abend_offen_gueltig(wert: object) -> bool:
    """Ob `wert` eine Liste aufgeklappter Karten aus `ABEND_KLAPPEN` ist (`abend_offen`)."""
    return (
        isinstance(wert, list)
        and len(wert) <= len(ABEND_KLAPPEN)
        and all(isinstance(k, str) and k in ABEND_KLAPPEN for k in wert)
    )


# Grenzen fuer "alle Kaempfe": `start_utc` steht als `YYYY-MM-DDTHH:MM:SSZ` in der Datenbank.
ALLE = ("0000-01-01T00:00:00Z", "9999-12-31T23:59:59Z")

log = logging.getLogger(__name__)


def gestartete(db: Datenbank) -> list[abend.Fenster]:
    """Fenster der vom Lead gestarteten Abende (Vorlauf aus `app.json` `abend_live`)."""
    vorlauf = konfig_datei("app.json")["abend_live"]["vorlauf_min"]
    return abend.gestartete_fenster(db.abende(), datetime.now(UTC), vorlauf)


class LeadApi:
    """Mixin; die nutzende Klasse setzt `_betrieb`, `_db` und `_konfig` in `__init__`."""

    _betrieb: Betrieb
    _db: Datenbank
    _konfig: Konfig

    def _ist_lead(self) -> bool:
        """Raid-Lead oder Admin laut letztem Zugangsstand, mit Server und freiem Zugang."""
        stand = self._betrieb.zugang.stand()
        mitglied = stand.get("mitglied") or {}
        return (
            self._betrieb.server is not None
            and stand.get("zugang") in FREI
            and mitglied.get("rolle") in LEAD_ROLLEN
        )

    @fehler_abfangen
    def auswertung_abende(self) -> dict:
        """Alle eigenen Abende mit Kaempfen, neuester zuerst (`abend.abende`); `offen`: die Karten,
        die der Nutzer aufgeklappt hat (Einstellung `abend_offen`); `lead`: ob die Seite die
        Teile fuer Raid-Leads zeigt (Start und Ende, Ansage).
        """
        cfg = abend.einstellungen()
        kaempfe = self._db.kaempfe_zeitraum(*ALLE)
        offen = einstellungen.laden(self._konfig.daten_ordner).get("abend_offen")
        return {
            "abende": abend.abende(kaempfe, cfg, gestartete(self._db)),
            "offen": offen if abend_offen_gueltig(offen) else [],
            "lead": self._ist_lead(),
        }

    @fehler_abfangen
    def auswertung_abend(self, abend_id: str) -> dict:
        """Ein Abend je Boss plus `ohne_bericht` (Kaempfe ohne Bericht) und `top_mechaniken`. Jede
        Mechanik traegt `guide` (Sprungziel, Rolle DPS, None ohne Guide); `ansage` nur fuer
        Leads.
        """
        lead = self._ist_lead()
        cfg = abend.einstellungen()
        gestartet = gestartete(self._db)
        fenster = abend.fenster_fuer(abend_id, gestartet, cfg)
        if fenster is None:
            return {"fehler": "ungueltig"}
        # Filtert die Kategorien schon vor `abend.abend`, damit fuer Golem- und Training-Kaempfe
        # kein Bericht gerechnet wird und `ohne_bericht` nur echte Luecken zaehlt.
        im_fenster = self._db.kaempfe_zeitraum(
            serverzeit.text(fenster.von), serverzeit.text(fenster.bis)
        )
        kaempfe = [
            k
            for k in im_fenster
            if k.get("kategorie") not in cfg["ohne_kategorien"]
            and abend.abend_id_von(k.get("start_utc") or "", gestartet, cfg) == fenster.id
        ]
        berichte, ohne_bericht = {}, 0
        for k in kaempfe:
            try:
                berichte[k["id"]] = bericht_fuer(self._konfig.daten_ordner, k["id"], self._db)
            except BerichtFehler:
                ohne_bericht += 1
            except Exception as fehler:  # noqa: BLE001 - ein kaputtes Log darf den Abend nie verhindern
                ohne_bericht += 1
                log.warning(
                    "Bericht fuer Kampf %s nicht moeglich: %s", k["id"], type(fehler).__name__
                )
        ergebnis = abend.abend(kaempfe, berichte, abend_id=fenster.id, cfg=cfg, gestartet=gestartet)
        eigene = self._db.eigene_konten()
        for boss in ergebnis["bosse"]:
            for eintrag in boss["mechaniken"] + boss["merkzettel"]:
                eintrag["guide"] = guides.ziel(boss["boss_id"], boss["modus"], eintrag["ei_name"])
            nur_cm = (
                zusammenfassung.nur_cm(katalog.boss(boss["boss_id"]))
                if boss["katalog"] != katalog.KEIN_KATALOG
                else set()
            )
            for m in boss["mechaniken"]:
                m["nur_cm"] = m["ei_name"] in nur_cm
            boss["lage"] = abend_lage.aussagen(boss)
            if not lead:
                for aussage in boss["lage"]:
                    aussage["ansage"] = None  # Ansage im Voice ist eine Lead-Aktion
            # "Du" nur, wenn genau ein Spieler des Bosses ein eigenes Konto hat: Eigene Konten
            # sind alle, die je ein Log aufgezeichnet haben; mehrere im Kampf sind nicht eindeutig.
            ich = [s for s in boss["spieler"] if s["konto"] in eigene]
            for s in boss["spieler"]:
                s["ich"] = len(ich) == 1 and s is ich[0]
            ich_konto = ich[0]["konto"] if len(ich) == 1 else None
            for versuch in boss["versuche"]:
                bericht = berichte.get(versuch["kampf_id"]) or {}
                versuch.update(versuch_bild(versuch, bericht, ich_konto))
        return {
            **ergebnis,
            "neuester_boss": neuester_boss(ergebnis["bosse"]),
            "ohne_bericht": ohne_bericht,
            "top_mechaniken": cfg["top_mechaniken"],
        }


def neuester_boss(bosse: list[dict]) -> dict | None:
    """Boss und Modus des zuletzt begonnenen Versuchs mit dessen Kampf-Nummer; None ohne Versuch."""
    versuche = [(v["start_utc"], v["kampf_id"], b) for b in bosse for v in b["versuche"]]
    if not versuche:
        return None
    _, kampf_id, boss = max(versuche, key=lambda e: (e[0], e[1]))
    return {"boss_id": boss["boss_id"], "modus": boss["modus"], "kampf_id": kampf_id}


def versuch_bild(versuch: Mapping, bericht: Mapping, ich_konto: str | None = None) -> dict:
    """Leistenwerte eines Versuchs und seine Boons aus dem Bericht. `striche`: Phasenbeginne als
    Boss-Leben in Prozent (bei gleichem ganzen Prozent bleibt die letzte). Ohne Lebensverlauf
    (Twin Largos) sind `striche` und `tod_leben` leer.
    """
    leben = [p for p in bericht.get("boss_leben") or [] if isinstance(p, list) and len(p) == 2]

    def leben_bei(ms: object) -> float | None:
        if not leben or not isinstance(ms, int | float):
            return None
        vorher = [w for t, w in leben if t <= ms]
        return float(vorher[-1] if vorher else leben[0][1])

    striche: dict[int, dict] = {}
    for ph in bericht.get("phasen") or []:
        wert = (
            leben_bei(ph.get("start_ms")) if ph.get("start_ms") and not ph.get("breakbar") else None
        )
        if wert is not None:
            striche[round(wert)] = {"name": str(ph.get("name") or ""), "leben": round(wert, 1)}
    erster = versuch.get("erster_tod") or {}
    boons = {}
    for g in bericht.get("gruppen") or []:
        abdeckung, gnoten = g.get("abdeckung") or {}, g.get("noten") or {}
        boons[str(g.get("gruppe"))] = {
            b: _boon(abdeckung.get(b), gnoten.get(b)) for b in noten.BOONS
        }
    ich_gruppe = next(
        (
            s.get("gruppe")
            for s in bericht.get("spieler") or []
            if ich_konto and s.get("konto") == ich_konto
        ),
        None,
    )
    phasen = [
        {
            "name": str(ph.get("name") or ""),
            "start_ms": int(ph["start_ms"]),
            "ende_ms": int(ph["ende_ms"]),
            "breakbar": bool(ph.get("breakbar")),
        }
        for ph in bericht.get("phasen") or []
        if isinstance(ph.get("start_ms"), int | float)
        and isinstance(ph.get("ende_ms"), int | float)
    ]
    return {
        "phasen": phasen,
        "striche": list(striche.values()),
        "tod_leben": leben_bei(erster.get("zeit_ms")) if erster else None,
        "boons": boons,
        "ich_gruppe": ich_gruppe if isinstance(ich_gruppe, int) else None,
    }


def _boon(wert: object, note: object) -> dict:
    """Abdeckung und Note eines Boons; ohne Note (kein Geber) nur der Wert."""
    note = note if isinstance(note, Mapping) and note.get("stufe") else {}
    return {
        "wert": float(wert) if isinstance(wert, int | float) else None,
        "stufe": note.get("stufe"),
        "s_ab": note.get("s_ab"),
        "hoechst": note.get("hoechst"),
        "vorlaeufig": bool(note.get("vorlaeufig")),
    }

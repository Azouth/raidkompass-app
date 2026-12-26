"""Bruecke fuer "Gruppe schaut mit". Der Lead schaltet um (`mitschau_schalten`) und sieht nur die
Zahl der Mitschauenden; die Guide-Seite meldet ihren Ort (`mitschau_ort`). Mitglieder fragen
`mitschau_stand` ohne Netz. Kennt der eigene Guide eine gezeigte Mechanik nicht (anderer Stand),
springt die Karte nur zu Boss, Modus und Schritt.
"""

from __future__ import annotations

import functools
from pathlib import Path

from kern.ui.api_basis import fehler_abfangen

from raidkompass import einstellungen, guide_ansicht, guides, sprache
from raidkompass.app.api_guides import boss_namen
from raidkompass.app.api_lead import KEIN_LEAD


@functools.lru_cache(maxsize=64)
def _schritte(ordner: Path, slug: str, modus: str, code: str) -> tuple[tuple[str, str], ...]:
    """(id, titel) der Schritte eines eingebauten Guides; je Ordner und Sprache `code` gemerkt (die
    Dateien aendern sich nur mit einem App-Update, Tests setzen einen eigenen Ordner)."""
    try:
        inhalt = guides.laden(slug)
    except KeyError:
        return ()
    ansicht = guide_ansicht.bauen(inhalt, guide_ansicht.katalog_texte(inhalt), guides.regeln())
    return tuple((s["id"], s["titel"]) for s in ansicht["modi"].get(modus, []))


@functools.lru_cache(maxsize=64)
def _eintraege(ordner: Path, slug: str) -> dict[str, str]:
    """{id: Name} der Mechaniken mit Szene eines eingebauten Guides; je Ordner gemerkt wie
    `_schritte` (die Karte fragt zweimal je Sekunde)."""
    try:
        liste = guides.laden(slug).get("mechanik_liste")
    except KeyError:
        return {}
    return {
        e["id"]: e.get("name") if isinstance(e.get("name"), str) and e["name"] else e["id"]
        for e in (liste if isinstance(liste, list) else [])
        if isinstance(e, dict) and isinstance(e.get("id"), str) and isinstance(e.get("szene"), dict)
    }


def eintrag_name(slug: object, eintrag: object) -> str | None:
    """Name der Mechanik `eintrag` im eigenen Guide von `slug`; None ohne Mechanik oder wenn der
    eigene Guide sie nicht kennt (dann springt die Mitschau-Karte nicht zu ihr)."""
    if not isinstance(slug, str) or not isinstance(eintrag, str):
        return None
    return _eintraege(guides.ordner(), slug).get(eintrag)


def schritt_lage(slug: str, modus: str, schritt: str | None) -> dict:
    """Nummer, Zahl und Titel des Schritts im Guide ({nr, von, titel}); nr None, wenn es ihn
    (nach einem Guide-Update) nicht mehr gibt. Die Mitschau-Karte fragt das zweimal je Sekunde."""
    schritte = (
        _schritte(guides.ordner(), slug, modus, sprache.aktuell()) if isinstance(slug, str) else ()
    )
    nr = next((i for i, (sid, _) in enumerate(schritte, 1) if sid == schritt), None)
    return {"nr": nr, "von": len(schritte), "titel": schritte[nr - 1][1] if nr else None}


class MitschauApi:
    """Mixin; die nutzende Klasse setzt `_betrieb` und `_konfig` und hat `_ist_lead`."""

    @fehler_abfangen
    def mitschau_stand(self) -> dict:
        """Stand fuer die Raid-Abend-Seite: `lead` (eigener Abend: Schalter, Zahl der
        Mitschauenden) und `folgen` (gewaehlter fremder Abend: was sein Lead gerade zeigt)."""
        b = self._betrieb
        eigener = b.abend.eigener() if self._ist_lead() else None
        lead = None
        if eigener is not None:
            lead = {
                "abend_id": eigener["id"],
                "an": b.mitschau.an(),
                "folgende": b.mitschau.folgende(eigener["id"]),
            }
        ziel = b.mitschau.ziel()
        abend = next((a for a in b.abend.liste() if a["id"] == ziel), None)
        folgen = None
        if abend is not None:
            gezeigt = b.mitschau.gezeigt(ziel)
            if gezeigt is not None:
                gezeigt["boss"] = boss_namen().get(gezeigt["slug"], gezeigt["slug"])
                gezeigt["schritt_lage"] = schritt_lage(
                    gezeigt["slug"], gezeigt["modus"], gezeigt["schritt"]
                )
                gezeigt["eintrag_name"] = eintrag_name(gezeigt["slug"], gezeigt.get("eintrag"))
            zu = einstellungen.laden(self._konfig.daten_ordner).get("mitschau_zu") or {}
            folgen = {
                "abend_id": ziel,
                "lead_name": abend["lead_name"],
                "start": abend["start"],
                "gezeigt": gezeigt,
                "zu": bool(zu.get(str(ziel), self._ist_lead())),
            }
        live = b.live
        return {
            "lead": lead,
            "folgen": folgen,
            "verbunden": bool(live and live.verbunden()),
        }

    @fehler_abfangen
    def mitschau_schalten(self, an: bool) -> dict:
        """Schalter "Gruppe schaut mit" (nur Raid-Leads); gilt bis zum naechsten Umlegen."""
        if not self._ist_lead():
            return dict(KEIN_LEAD)
        if not isinstance(an, bool):
            return {"fehler": "ungueltig"}
        self._betrieb.mitschau.schalten(an)
        return {"ok": True, "an": an}

    @fehler_abfangen
    def mitschau_ort(self, ort: dict) -> dict:
        """Die Guide-Seite meldet Boss, Modus und Schritt (oder `{offen: false}`). Hinaus geht es
        nur, solange der eigene Abend laeuft und der Schalter an ist; die Rolle nie."""
        if not self._ist_lead():
            return {"ok": True}
        if not self._betrieb.mitschau.ort_melden(ort):
            return {"fehler": "ungueltig"}
        return {"ok": True}

    @fehler_abfangen
    def mitschau_zuklappen(self, abend_id: int, zu: bool) -> dict:
        """Merkt, ob die Mitschau-Karte dieses Abends zugeklappt ist (nur laufende Abende)."""
        if not isinstance(abend_id, int) or isinstance(abend_id, bool) or not isinstance(zu, bool):
            return {"fehler": "ungueltig"}
        laufend = {str(a["id"]) for a in self._betrieb.abend.liste()}
        if str(abend_id) not in laufend:
            return {"fehler": "unbekannt"}
        ordner = self._konfig.daten_ordner
        alt = einstellungen.laden(ordner).get("mitschau_zu")
        neu = {k: v for k, v in (alt if isinstance(alt, dict) else {}).items() if k in laufend}
        neu[str(abend_id)] = zu
        einstellungen.setzen(ordner, "mitschau_zu", neu)
        return {"ok": True}

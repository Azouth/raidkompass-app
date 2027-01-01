"""Bruecke fuer die Zuordnung zu einem Raid-Abend. Der Vorschlag "Laut Log bist du bei ..." entsteht
hier in Python: neuestes eigenes Log, dessen Konten, Vergleich mit den Kuerzeln der laufenden
Abende (`abend_zuordnung.vorschlag`). Die Oberflaeche zeigt ihn nur an; gewechselt wird nie von
selbst, nur auf Klick (`abend_waehlen`). Die Konten verlassen diese Methode nie: die Antwort
nennt nur Nummer und Lead-Namen.
"""

from __future__ import annotations

import logging

from kern.ui.api_basis import fehler_abfangen

from raidkompass import serverzeit
from raidkompass.abend_zuordnung import vorschlag
from raidkompass.app.betrieb import Betrieb
from raidkompass.bericht import bericht_fuer
from raidkompass.datenbank import Datenbank
from raidkompass.konfig import Konfig, konfig_datei

log = logging.getLogger(__name__)


class AbendWahlApi:
    """Mixin; die nutzende Klasse setzt `_betrieb`, `_db` und `_konfig`."""

    _betrieb: Betrieb
    _db: Datenbank
    _konfig: Konfig

    @fehler_abfangen
    def abend_kuerzel_merken(self, an: bool) -> dict:
        """Merkt den Haken "Konten zuordnen" des Leads (ab Werk aus); nur ein Wahrheitswert."""
        if not isinstance(an, bool):
            return {"fehler": "ungueltig"}
        self._betrieb.abend.kuerzel_merken(an)
        return {"ok": True}

    @fehler_abfangen
    def abend_vorschlag(self) -> dict:
        """Laufende Abende anderer Leads, zu denen das neueste eigene Log passt: {treffer} mit `{id,
        lead_name}`. Leer ohne Log oder Kuerzel, vor dem Abendbeginn und fuer den schon
        gewaehlten Abend.
        """
        stand = self._betrieb.abend
        eigener = stand.eigener()
        kandidaten = [
            a for a in stand.roh() if a["kuerzel"] and (eigener is None or a["id"] != eigener["id"])
        ]
        if not kandidaten:
            return {"treffer": []}
        kampf = self._neuester_kampf()
        if kampf is None:
            return {"treffer": []}
        ids = vorschlag(
            kandidaten,
            self._konten_im_kampf(kampf["id"]),
            serverzeit.sekunden(kampf.get("start_utc")),
            stand.versatz_s(),
            konfig_datei("app.json")["abend_live"]["uhr_toleranz_min"],
        )
        namen = {a["id"]: a["lead_name"] for a in stand.liste()}
        gewaehlt = stand.gewaehlt()
        return {"treffer": [{"id": i, "lead_name": namen[i]} for i in ids if i != gewaehlt]}

    def _neuester_kampf(self) -> dict | None:
        """Der neueste Kampf der eigenen Logs; None ohne."""
        kaempfe, _ = self._db.kaempfe(None, False, 0, 1)
        return kaempfe[0] if kaempfe else None

    def _konten_im_kampf(self, kampf_id: int) -> list[str]:
        """Alle Konten im Log eines Kampfes (aus dem Bericht); leer, wenn er nicht lesbar ist."""
        try:
            bericht = bericht_fuer(self._konfig.daten_ordner, kampf_id, self._db)
        except Exception as fehler:  # noqa: BLE001 - ein kaputtes Log darf nur den Vorschlag kosten
            log.warning("Abend-Vorschlag ohne Log: %s", type(fehler).__name__)
            return []
        return [s["konto"] for s in bericht.get("spieler", []) if s.get("konto")]

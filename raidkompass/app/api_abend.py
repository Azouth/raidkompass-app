"""Bruecke fuer laufende Raid-Abende. Namen und Parameter stehen in `BRUECKE`; die Bruecke geht
ueber `Betrieb.abend` (`app/abend_stand.py`). Abend-Ids hier sind die des Servers (Zahl), nicht
die lokalen Abend-IDs `s:<nr>` der Raid-Abend-Seite. Starten und Beenden duerfen nur Raid-Leads
und Admins; die Rolle prueft Python (`LeadApi._ist_lead`), nicht JavaScript.
"""

from __future__ import annotations

from kern.ui.api_basis import fehler_abfangen

from raidkompass.app.api_lead import KEIN_LEAD
from raidkompass.app.betrieb import Betrieb


class AbendApi:
    """Mixin; die nutzende Klasse setzt `_betrieb` und `_konfig` und hat `_ist_lead` (`LeadApi`)."""

    _betrieb: Betrieb

    @fehler_abfangen
    def abende(self) -> dict:
        """Laufende Abende aller Leads und die eigene Wahl: {abende, gewaehlt}. `hinweis:
        "ohne_verbindung"` heisst, die Liste kann nicht stimmen; `"server_kennt_abende_nicht"`
        kommt von einer alten Serverversion.
        """
        stand = self._betrieb.abend
        stand.oeffnen()
        antwort = {"abende": stand.liste(), "gewaehlt": stand.gewaehlt()}
        if self._betrieb.zugang.stand().get("zugang") == "offline":
            antwort["hinweis"] = "ohne_verbindung"
        elif not stand.server_kennt_abende():
            antwort["hinweis"] = "server_kennt_abende_nicht"
        return antwort

    @fehler_abfangen
    def abend_eigener(self) -> dict:
        """Laufender Abend des Leads ({abend: null} ohne) und gemerkter Haken; sonst `kein_lead`."""
        if not self._ist_lead():
            return dict(KEIN_LEAD)
        stand = self._betrieb.abend
        antwort = {"abend": stand.eigener(), "kuerzel_vorgabe": stand.kuerzel_vorgabe()}
        if not stand.server_kennt_abende():
            antwort["hinweis"] = "server_kennt_abende_nicht"
        return antwort

    @fehler_abfangen
    def abend_starten(self, kuerzel_an: bool, termin_id: int | None = None) -> dict:
        """Startet den Abend des Leads (mit Kontokuerzeln nur bei `kuerzel_an`); mit `termin_id` aus
        einem Raid-Termin. Plaene gehen nicht mit. Laeuft schon einer: `{fehler: "laeuft_schon",
        abend}`; ohne bekanntes Konto `kuerzel_leer: true`.
        """
        if not self._ist_lead():
            return dict(KEIN_LEAD)
        if not isinstance(kuerzel_an, bool):
            return {"fehler": "ungueltig"}
        if termin_id is not None and (
            not isinstance(termin_id, int)
            or isinstance(termin_id, bool)
            or not 1 <= termin_id <= 2**53
        ):
            return {"fehler": "ungueltig"}
        antwort = self._betrieb.abend.starten(kuerzel_an, termin_id)
        if termin_id is not None:
            self._betrieb.termine.aufnehmen_lokal()  # der Termin laeuft jetzt
        return antwort

    @fehler_abfangen
    def abend_beenden(self) -> dict:
        """Beendet den eigenen laufenden Abend: {ok: True}, ohne Abend `{fehler: "kein_abend"}`."""
        if not self._ist_lead():
            return dict(KEIN_LEAD)
        return self._betrieb.abend.beenden()

    @fehler_abfangen
    def abend_waehlen(self, abend_id: int | None) -> dict:
        """Waehlt den Abend, dessen Plan das Mitglied in den Guides sieht (None: keiner)."""
        if abend_id is not None and (not isinstance(abend_id, int) or isinstance(abend_id, bool)):
            return {"fehler": "ungueltig"}
        return {"ok": self._betrieb.abend.waehlen(abend_id)}

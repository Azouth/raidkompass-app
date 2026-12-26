"""Admin-Teil der Api: Leitstand, Mitglied-Detail, Freigeben, Rolle, Sperre. Eingaben aus JavaScript
werden auf feste Werte gekuerzt; ob jemand Admin ist, entscheidet allein der Server (403). Der
Leitstand haelt Karten per Live-Verbindung aktuell und laedt alle `neu_laden_s` Sekunden die
ganze Liste, falls die Verbindung zwischendurch abriss.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta

from kern.ui.api_basis import fehler_abfangen

from raidkompass import einstellungen, termine
from raidkompass.app.betrieb import Betrieb
from raidkompass.app.leitstand import bewerten, zeit
from raidkompass.app.server_verbindung import ServerNichtErreichbar
from raidkompass.app.speichern import export_speichern
from raidkompass.datenbank import Datenbank
from raidkompass.konfig import Konfig, konfig_datei
from raidkompass.version import VERSION

# Rollen, die die App vergeben darf; `anfaenger` heisst in der Anzeige und auf dem Server Mitglied.
# Admin wird man nur ueber ADMIN_DISCORD_IDS des Servers.
ROLLEN = ("anfaenger", "raidlead")
GRUND_MAX = 200


def gilde_grenzen() -> dict:
    """Laengen fuer Grund und Nachricht in der Gilden-Verwaltung (app.json `gilde`)."""
    cfg = konfig_datei("app.json")["gilde"]
    return {"grund_max": cfg["grund_max"], "nachricht_max": cfg["nachricht_max"]}


def ganzzahl(wert: object) -> int | None:
    """Positive ganze Zahl (keine Wahrheitswerte), sonst None."""
    if isinstance(wert, int) and not isinstance(wert, bool) and 0 < wert < 2**53:
        return wert
    return None


def _utc(zeitpunkt: datetime) -> str:
    """Zeit im Format der Datenbank und des Servers (`YYYY-MM-DDTHH:MM:SSZ`)."""
    return zeitpunkt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def aenderung_pruefen(aenderung: object) -> dict | None:
    """Nur bekannte Felder mit erlaubten Werten; None, wenn etwas nicht passt."""
    if not isinstance(aenderung, dict) or not aenderung:
        return None
    if set(aenderung) - {"status", "rolle", "gesperrt_bis", "grund"}:
        return None
    sauber = {}
    if "status" in aenderung:
        if aenderung["status"] not in ("frei", "gesperrt"):
            return None
        sauber["status"] = aenderung["status"]
    if "rolle" in aenderung:
        if aenderung["rolle"] not in ROLLEN:
            return None
        sauber["rolle"] = aenderung["rolle"]
    bis = aenderung.get("gesperrt_bis")
    if bis is not None:
        if zeit(bis) is None:
            return None
        sauber["gesperrt_bis"] = _utc(zeit(bis))
    grund = aenderung.get("grund")
    if grund is not None:
        if not isinstance(grund, str):
            return None
        sauber["grund"] = grund[:GRUND_MAX]
    return sauber


class AdminApi:
    """Mixin; die nutzende Klasse setzt `_betrieb`, `_db` und `_konfig` in `__init__`."""

    _betrieb: Betrieb
    _db: Datenbank
    _konfig: Konfig

    def _admin_server(self):
        """Serververbindung, wenn der gemerkte Zugang Admin ist; sonst None."""
        mitglied = self._betrieb.zugang.stand().get("mitglied") or {}
        if self._betrieb.server is None or mitglied.get("rolle") != "admin":
            return None
        return self._betrieb.server

    def _raidbeginn(self, jetzt: datetime) -> tuple[datetime | None, str]:
        """Raidbeginn heute: von Hand gesetzt, sonst der erste eigene Raid-Kampf heute."""
        hand = zeit(einstellungen.laden(self._konfig.daten_ordner).get("raidbeginn"))
        heute = jetzt.astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
        if hand is not None and hand >= heute:
            return hand, "hand"
        kategorien = konfig_datei("app.json")["leitstand"]["raid_kategorien"]
        erster = zeit(self._db.erster_kampf_seit(_utc(heute), kategorien))
        return erster, "automatisch" if erster else "keiner"

    @fehler_abfangen
    def admin_abo(self, an: bool) -> dict:
        """Leitstand auf (Karten laden, Live-Abo an) oder zu (Abo aus, Karten vergessen)."""
        if not isinstance(an, bool):
            return {"fehler": "ungueltig"}
        server = self._admin_server()
        if server is None:
            return {"fehler": "kein_admin"}
        if self._betrieb.live:
            self._betrieb.live.abo(an)
        if not an:
            self._betrieb.karten.leeren()
            return {"ok": True}
        return self._karten_laden(server)

    def _karten_laden(self, server) -> dict:
        """Ganze Liste per REST in den Speicher; Fehler kommen als {"fehler": ...} zurueck."""
        try:
            antwort = server.admin_mitglieder()
        except ServerNichtErreichbar as fehler:
            return {"fehler": fehler.code}
        if "mitglieder" not in antwort:
            return {"fehler": antwort.get("fehler", "unerwartet")}
        karten = self._betrieb.karten
        karten.alle_setzen(antwort["mitglieder"], time.monotonic())
        # Ein aelterer Server schickt keine Gilden: dann bleibt der Kasten im Leitstand weg.
        gilden = antwort.get("gilden")
        karten.gilden = (
            [g for g in gilden if isinstance(g, dict)] if isinstance(gilden, list) else []
        )
        tage = antwort.get("ohne_bot_tage")
        karten.ohne_bot_tage = (
            tage if isinstance(tage, int) and not isinstance(tage, bool) else None
        )
        return {"ok": True}

    @fehler_abfangen
    def admin_leitstand(self, stand: str | None = None) -> dict | None:
        """Karten mit Statuswort und Problemen; None, wenn sich seit `stand` nichts geaendert hat.
        Der Stand enthaelt die Minute: Probleme wie "kein Log seit Raidbeginn" entstehen auch
        ohne neue Nachricht, nur durch die Zeit.
        """
        server = self._admin_server()
        if server is None:
            return {"fehler": "kein_admin"}
        karten = self._betrieb.karten
        grenzen = konfig_datei("app.json")["leitstand"]
        alt = karten.geladen_um
        if alt is None or time.monotonic() - alt >= grenzen["neu_laden_s"]:
            geladen = self._karten_laden(server)
            if "fehler" in geladen and alt is None:
                return geladen
        jetzt = datetime.now(UTC)
        raidbeginn, quelle = self._raidbeginn(jetzt)
        neuer_stand = f"{karten.version}|{jetzt:%H%M}|{raidbeginn}"
        if stand == neuer_stand:
            return None
        return {
            "stand": neuer_stand,
            "mitglieder": bewerten(karten.liste(), jetzt, raidbeginn, VERSION, grenzen),
            "raidbeginn": _utc(raidbeginn) if raidbeginn else None,
            "raidbeginn_quelle": quelle,
            "live": bool(self._betrieb.live and self._betrieb.live.verbunden()),
            "abfrage_ms": grenzen["abfrage_ms"],
            "raid_puffer_min": grenzen["raid_puffer_min"],
            "gilden": [
                {"name": str(g.get("name", "")), "ohne_bot": g.get("ohne_bot") is True}
                for g in karten.gilden
                if g.get("status") == "aktiv"
            ],
            "ohne_bot_tage": karten.ohne_bot_tage,
        }

    @fehler_abfangen
    def admin_raidbeginn(self, uhrzeit: str | None) -> dict:
        """Raidbeginn heute von Hand ("20:15"); None oder "" heisst wieder automatisch."""
        if uhrzeit in (None, ""):
            einstellungen.setzen(self._konfig.daten_ordner, "raidbeginn", None)
            return {"ok": True}
        try:
            stunde, minute = (int(teil) for teil in str(uhrzeit).split(":"))
            beginn = (
                datetime.now()
                .astimezone()
                .replace(hour=stunde, minute=minute, second=0, microsecond=0)
            )
        except ValueError:
            return {"fehler": "ungueltig"}
        einstellungen.setzen(self._konfig.daten_ordner, "raidbeginn", _utc(beginn))
        return {"ok": True}

    def _admin_aufruf(self, aufruf) -> dict:
        """Fuehrt einen Serveraufruf aus, wenn der Zugang Admin ist."""
        server = self._admin_server()
        if server is None:
            return {"fehler": "kein_admin"}
        try:
            return aufruf(server)
        except ServerNichtErreichbar as fehler:
            return {"fehler": fehler.code}

    @fehler_abfangen
    def admin_gilden(self) -> dict:
        """Admin-Reiter: offene Antraege, alle Gilden mit Status, Mitgliedern und Rechten."""
        antwort = self._admin_aufruf(lambda s: s.admin_gilden())
        if "fehler" not in antwort:
            antwort["grenzen"] = gilde_grenzen()
        return antwort

    @fehler_abfangen
    def admin_gilde_entscheiden(self, gilde_id: int, bestaetigen: bool) -> dict:
        """Zugestimmte Gilde bestaetigen (aktiv) oder ablehnen (geloescht, Bot geht)."""
        nummer = ganzzahl(gilde_id)
        if nummer is None or not isinstance(bestaetigen, bool):
            return {"fehler": "ungueltig"}
        return self._admin_aufruf(lambda s: s.admin_gilde_entscheiden(nummer, bestaetigen))

    @fehler_abfangen
    def admin_ohne_gilde(self, offen: bool | None = None) -> dict:
        """Liest (None) oder setzt (nur Betreiber) den Schalter "Anmeldung ohne Gilde"."""
        if offen is not None and type(offen) is not bool:
            return {"fehler": "ungueltig"}
        return self._admin_aufruf(lambda s: s.admin_ohne_gilde(offen))

    @fehler_abfangen
    def admin_antrag_loeschen(self, antrag_id: int) -> dict:
        """Offenen Antrag auf eine Gilde loeschen."""
        nummer = ganzzahl(antrag_id)
        if nummer is None:
            return {"fehler": "ungueltig"}
        return self._admin_aufruf(lambda s: s.admin_antrag_loeschen(nummer))

    @fehler_abfangen
    def admin_termine(self, gilde_id: int) -> dict:
        """Termine einer Gilde fuer den Betreiber: Kopf und Zahlen, keine Namen von Angemeldeten.
        Die Antwort wird gegen `termine.AdminTermine` geprueft.
        """
        nummer = ganzzahl(gilde_id)
        if nummer is None:
            return {"fehler": "ungueltig"}
        roh = self._admin_aufruf(lambda s: s.admin_termine(nummer))
        if "fehler" in roh:
            return roh
        daten = termine.lesen(termine.AdminTermine, roh)
        return daten if daten is not None else {"fehler": "unerwartet"}

    @fehler_abfangen
    def admin_termin(self, termin_id: int, aktion: str, grund: str) -> dict:
        """Betreiber sagt einen Termin ab oder loescht ihn, immer mit Grund (3 bis 200 Zeichen);
        der Ersteller sieht den Grund in seiner Zeitleiste."""
        nummer = ganzzahl(termin_id)
        if nummer is None or aktion not in ("absagen", "loeschen") or not isinstance(grund, str):
            return {"fehler": "ungueltig"}
        grund = grund.strip()
        if not 3 <= len(grund) <= GRUND_MAX:
            return {"fehler": "ungueltig"}
        return self._admin_aufruf(lambda s: s.admin_termin(nummer, aktion, grund))

    @fehler_abfangen
    def admin_mitglied(self, mitglied_id: int) -> dict:
        """Detail eines Mitglieds, genau wie dessen "Mein Konto"."""
        nummer = ganzzahl(mitglied_id)
        if nummer is None:
            return {"fehler": "ungueltig"}
        return self._admin_aufruf(lambda s: s.admin_mitglied(nummer))

    @fehler_abfangen
    def admin_export(self, mitglied_id: int) -> dict:
        """Auskunft fuer ein Mitglied als Datei."""
        nummer = ganzzahl(mitglied_id)
        if nummer is None:
            return {"fehler": "ungueltig"}
        antwort = self._admin_aufruf(lambda s: s.admin_export(nummer))
        if "fehler" in antwort:
            return antwort
        return export_speichern(self._fenster, antwort, f"raidkompass-auskunft-{nummer}")

    @fehler_abfangen
    def admin_ereignisse(self, mitglied_id: int | None = None, seite: int = 0) -> dict:
        """Zeitleiste eines Mitglieds (oder aller), neueste zuerst."""
        nummer = None if mitglied_id is None else ganzzahl(mitglied_id)
        if (mitglied_id is not None and nummer is None) or not (
            isinstance(seite, int) and not isinstance(seite, bool) and 0 <= seite < 10_000
        ):
            return {"fehler": "ungueltig"}
        return self._admin_aufruf(lambda s: s.admin_ereignisse(nummer, seite))

    @fehler_abfangen
    def admin_mitglied_aendern(self, mitglied_id: int, aenderung: dict) -> dict:
        """Freigeben, Rolle, Sperre mit Grund und freiwilligem Ende, Entsperren."""
        nummer = ganzzahl(mitglied_id)
        sauber = aenderung_pruefen(aenderung)
        if nummer is None or sauber is None:
            return {"fehler": "ungueltig"}
        if "gesperrt_bis" in sauber and zeit(sauber["gesperrt_bis"]) <= datetime.now(
            UTC
        ) + timedelta(minutes=1):
            return {"fehler": "ungueltig"}
        antwort = self._admin_aufruf(lambda s: s.admin_aendern(nummer, sauber))
        if "id" in antwort:
            self._betrieb.karten.setzen(antwort)
        return antwort

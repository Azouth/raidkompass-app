"""Daten-Teil der Api: Kaempfe, Verlauf, Warteschlange. Erwartbare Fehler kommen als `{"fehler":
"<code>"}`, Text in `texte/de.json` unter `fehler.<code>`. Pfade gehen nie nach JavaScript, nur
Dateinamen.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from kern.ui.api_basis import fehler_abfangen

from raidkompass import sprache
from raidkompass.ansichten import Ansichten
from raidkompass.datenbank import ROLLEN, Datenbank
from raidkompass.import_dienst import ImportDienst
from raidkompass.konfig import Konfig, konfig_datei
from raidkompass.verlauf_noten import NotenVerlauf

LOG_ENDUNGEN = ("zevtc", "evtc")


class DatenApi:
    """Mixin mit den Daten-Methoden; die nutzende Klasse setzt die Felder in `__init__`."""

    _konfig: Konfig
    _db: Datenbank
    _ansichten: Ansichten
    _dienst: ImportDienst | None
    _fenster: object
    _wingman_zugang: (
        Callable  # aus BewertungApi (ein Zugang je Api, Abrufe gelten fuer alle Seiten)
    )

    @fehler_abfangen
    def import_status(self) -> dict:
        """Stand der Auswertung: Zaehler je Status, `gesamt`, `erledigt`, neuester Kampf.
        `aufbereiten` ist der Fortschritt beim Neu-Auswerten alter Caches, None ohne
        Import-Dienst.
        """
        if self._dienst is not None:
            stand = self._dienst.status()
        else:
            zaehler = self._db.zaehler()
            neuester = self._db.kampf()
            stand = {
                **zaehler,
                "wartend": zaehler["wartet"],
                "laeuft": 0,
                "neuester_kampf_id": neuester["id"] if neuester else None,
                "hinweis": "",
                "aufbereiten": None,
            }
        stand = {
            k: stand[k]
            for k in (
                "wartend",
                "laeuft",
                "fertig",
                "abgelehnt",
                "fehler",
                "neuester_kampf_id",
                "hinweis",
                "aufbereiten",
            )
        }
        stand["erledigt"] = stand["fertig"] + stand["abgelehnt"] + stand["fehler"]
        stand["gesamt"] = stand["erledigt"] + stand["wartend"] + stand["laeuft"]
        return stand

    @fehler_abfangen
    def kampf(self, kampf_id: int | None = None) -> dict:
        """Ein Kampf mit Prozentwerten und Verlauf; ohne Nummer der neueste eigene. `{"kampf":
        None}`: es gibt noch keinen.
        """
        ergebnis = self._ansichten.kampf(kampf_id)
        return ergebnis or {"kampf": None, "werte": None, "verlauf": None}

    @fehler_abfangen
    def letzte_kaempfe(self) -> list:
        """Die neuesten Kaempfe fuer die Startseite (Anzahl aus `app.json`)."""
        return self._ansichten.letzte(konfig_datei("app.json")["anzeige"]["letzte_kaempfe"])

    @fehler_abfangen
    def kaempfe_bosse(self, nur_kills: bool = False) -> dict:
        """Bosse nach Kategorie und Wing mit Zahl der Versuche, Kills und letzten Ergebnissen."""
        punkte_max = konfig_datei("app.json")["anzeige"]["punkte_max"]
        return self._ansichten.bosse(bool(nur_kills), punkte_max)

    @fehler_abfangen
    def kaempfe_boss(self, boss_id: int, nur_kills: bool = False) -> dict:
        """Die Versuche an einem Boss (neueste zuerst, hoechstens `kampfliste_max`)."""
        grenze = konfig_datei("app.json")["anzeige"]["kampfliste_max"]
        return self._ansichten.boss_kaempfe(int(boss_id), bool(nur_kills), grenze)

    @fehler_abfangen
    def wartende_logs(self) -> list:
        """Die naechsten Logs in der Warteschlange (Boss-Ordner und Zeit, keine Pfade)."""
        return self._ansichten.wartende(konfig_datei("app.json")["anzeige"]["wartende_zeigen"])

    @fehler_abfangen
    def log_vorziehen(self, log_id: int) -> dict:
        """Zieht ein wartendes Log in der Warteschlange nach vorn (Klick darauf)."""
        self._db.log_vorziehen(int(log_id))
        return {"ok": True}

    @fehler_abfangen
    def problem_logs(self) -> list:
        """Abgelehnte und fehlerhafte Logs mit Grund (Dateiname und Boss-Ordner, keine Pfade)."""
        return [
            {
                "id": z["id"],
                "datei": Path(z["pfad"]).name,
                "ordner": Path(z["pfad"]).parent.name,
                "status": z["status"],
                "grund": z["grund"],
                "versuche": z["versuche"],
            }
            for z in self._db.problem_logs()
        ]

    @fehler_abfangen
    def log_erneut(self, log_id: int) -> dict:
        """Setzt ein abgelehntes oder fehlerhaftes Log fuer einen neuen Versuch zurueck."""
        self._db.log_erneut(int(log_id))
        self._db.log_vorziehen(int(log_id))
        return {"ok": True}

    @fehler_abfangen
    def log_datei_waehlen(self) -> dict:
        """Dateidialog fuer ein einzelnes Log; reiht es ein und zieht es nach vorn."""
        if self._dienst is None or self._fenster is None:
            return {"fehler": "nicht_verfuegbar"}
        import webview

        endungen = ";".join(f"*.{e}" for e in LOG_ENDUNGEN)
        wahl = self._fenster.create_file_dialog(
            webview.OPEN_DIALOG,
            file_types=(
                sprache.t("dateidialog.logs", {"endungen": endungen}),
                sprache.t("dateidialog.alle"),
            ),
        )
        if not wahl:
            return {"ok": False, "grund": "abgebrochen"}
        return self._dienst.datei_einlesen(Path(wahl[0]))

    def _noten_verlauf(self) -> NotenVerlauf:
        return NotenVerlauf(self._db, self._konfig.daten_ordner, self._wingman_zugang())

    @fehler_abfangen
    def verlauf_noten(
        self, boss_id: int | None = None, spez: str | None = None, massstab: str | None = None
    ) -> dict:
        """Noten-Verlauf "Werde ich besser?" fuer Boss (None: alle), Spezialisierung und Rolle.
        Unbekannte Werte gelten als "nicht gewaehlt".
        """
        if boss_id is not None and (isinstance(boss_id, bool) or not isinstance(boss_id, int)):
            return {"fehler": "ungueltig"}
        spez = spez if isinstance(spez, str) else None
        massstab = massstab if isinstance(massstab, str) else None
        return self._noten_verlauf().auswerten(boss_id, spez, massstab)

    @fehler_abfangen
    def verlauf_rolle_setzen(self, boss_id: int | None, spez: str, rolle: str) -> dict:
        """Bestaetigt eine Rolle fuer alle Kaempfe ohne Rolle zu Boss (None: alle) und Spez. Antwort
        `{"ok": True, "anzahl": n}`; `ungueltig` bei unbekannter Rolle oder falschem Typ.
        """
        gueltig_boss = boss_id is None or (type(boss_id) is int)
        if rolle not in ROLLEN or not isinstance(spez, str) or not gueltig_boss:
            return {"fehler": "ungueltig"}
        ids = self._noten_verlauf().ohne_rolle_ids(boss_id, spez)
        for kampf_id in ids:
            self._db.rolle_setzen(kampf_id, rolle)
        return {"ok": True, "anzahl": len(ids)}

"""Ablauf je Log: finden, auswerten, lesen, speichern. Ohne eigenen Thread.

Aufruf von Hand: `python -m raidkompass.import_dienst` (ein Durchlauf, echter Datenordner).

`ein_durchlauf()` laeuft im Takt im Hintergrund: ein Paket der neuesten wartenden Logs
(vorgezogene zuerst). Alte Logs vor der ersten Abtastung folgen `alte_logs`, spaetere werden
immer ausgewertet. Wartet nichts, folgt ein Schritt des Aufbereitens.
"""

from __future__ import annotations

import shutil
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from raidkompass import ei, gw2_ordner, squad
from raidkompass import einstellungen as einst
from raidkompass.aufbereiten import Aufbereiter
from raidkompass.dateien import atomar_schreiben
from raidkompass.datenbank import Datenbank
from raidkompass.konfig import konfig_datei
from raidkompass.log_waechter import Waechter, ist_fertiges_log, log_dateien, sha256_datei

SEKUNDEN_JE_TAG = 86400
TAGE_BEI_90_TAGE = 90


@dataclass(frozen=True)
class LogErgebnis:
    """Was mit einem Log geschah. `neu` = Log entstand nach dem Start dieser Sitzung."""

    log_id: int
    status: str
    grund: str
    kampf_id: int | None
    neu: bool


class ImportDienst:
    """Fuehrt die Warteschlange der Logs. Alle Abhaengigkeiten sind austauschbar (Tests)."""

    def __init__(
        self,
        daten_ordner: Path,
        db: Datenbank,
        ordner_finden: Callable[[dict], gw2_ordner.Ordner] = gw2_ordner.finden,
        ei_stapel: Callable[..., list[ei.EiErgebnis]] = ei.ei_stapel,
        ei_exe: Callable[[], Path | None] = ei.ei_exe,
        jetzt: Callable[[], float] = time.time,
        stabil_s: float | None = None,
        prozesse: int | None = None,
        erst_nach_einfuehrung: bool = False,
        aufbereiter: Aufbereiter | None = None,
    ):
        self._ordner = Path(daten_ordner)
        self._cache = self._ordner / "cache"
        self._db = db
        self._ordner_finden = ordner_finden
        self._ei_stapel = ei_stapel
        self._ei_exe = ei_exe
        self._jetzt = jetzt
        self._stabil_s = stabil_s
        self._erst_nach_einfuehrung = erst_nach_einfuehrung
        self._start = jetzt()
        cfg = konfig_datei("app.json")
        self._cfg = cfg["import"]
        self._ei_version = cfg["ei_version"]
        self._prozesse = prozesse or ei.prozesse_anzahl(self._cfg["ei_prozesse_max"])
        self._waechter: Waechter | None = None
        self.aufbereiter = aufbereiter or Aufbereiter(
            self._ordner, db, ei_stapel=ei_stapel, ei_exe=ei_exe
        )
        self._laeuft = 0
        self.hinweis = ""

    # ---------------------------------------------------------------- Abtasten

    def _fruehestens(self, erste: float, regel: str) -> float | None:
        """Aelteste Aenderungszeit, die noch eingelesen wird (None = alles)."""
        if regel == "keine":
            return erste
        if regel == "90_tage":
            return erste - TAGE_BEI_90_TAGE * SEKUNDEN_JE_TAG
        return None

    def _abtasten(self) -> None:
        """Findet neue, fertige Logs im Log-Ordner und reiht sie als `wartet` ein."""
        eingestellt = einst.laden(self._ordner)
        # Die erste Abtastung wartet auf die Einfuehrung: dort waehlt man, ob alte Logs zaehlen.
        # Sonst stuenden mit der Vorgabe "alle" schon alle alten Logs in der Warteschlange.
        erste_wartet = (
            eingestellt["erste_abtastung"] is None and not eingestellt["assistent_fertig"]
        )
        if self._erst_nach_einfuehrung and erste_wartet:
            return
        logs = self._ordner_finden(eingestellt).logs
        if logs is None:
            self.hinweis = "log_ordner_fehlt"
            return
        erste = eingestellt["erste_abtastung"]
        if erste is None:
            erste = self._jetzt()
            einst.setzen(self._ordner, "erste_abtastung", erste)
        # Lokal halten: `neu_abtasten` (Oberflaeche, anderer Thread) darf das Feld jederzeit leeren.
        waechter = self._waechter
        if waechter is None:
            waechter = self._waechter = Waechter(
                self._stabil_s,
                bekannt_hash=self._db.hash_bekannt,
                bekannte_dateien=self._db.bekannte_dateien(),
                fruehestens=self._fruehestens(erste, eingestellt["alte_logs"]),
            )
        self.hinweis = ""
        for fund in waechter.pruefen(logs):
            self._db.log_hinzufuegen(
                fund.sha256, str(fund.pfad), fund.groesse, fund.geaendert, "ordner"
            )

    def neu_abtasten(self) -> None:
        """Nach einer geaenderten Einstellung (Log-Ordner, alte Logs): Waechter beim naechsten
        Durchlauf neu aufsetzen, damit Ordner und Grenze fuer alte Logs neu gelten."""
        self._waechter = None

    def ordner_einlesen(self, pfad: Path) -> dict[str, int]:
        """Reiht alle noch unbekannten Logs eines (alten) Ordners ein, als Hand-Import.

        Hand-Importe lernen keine eigenen Konten: der Ordner kann Logs anderer enthalten.
        """
        waechter = Waechter(0, bekannt_hash=self._db.hash_bekannt)
        gesamt = len(log_dateien(Path(pfad)))
        neu = 0
        for fund in waechter.pruefen(Path(pfad)):
            neu += self._db.log_hinzufuegen(
                fund.sha256, str(fund.pfad), fund.groesse, fund.geaendert, "hand"
            )[1]
        return {"neu": neu, "bekannt": gesamt - neu}

    def datei_einlesen(self, pfad: Path) -> dict:
        """Reiht ein Log von Hand ein und zieht es nach vorn; ein bekanntes, abgelehntes oder
        fehlerhaftes bekommt einen neuen Versuch. Gibt `{"ok": True, "log_id", "status"}` oder
        `{"ok": False, "grund": "kein_log"}`.
        """
        pfad = Path(pfad)
        if not ist_fertiges_log(pfad):
            return {"ok": False, "grund": "kein_log"}
        stat = pfad.stat()
        log_id, _ = self._db.log_hinzufuegen(
            sha256_datei(pfad), str(pfad), stat.st_size, stat.st_mtime, "hand"
        )
        self._db.log_erneut(log_id)
        self._db.log_vorziehen(log_id)
        return {"ok": True, "log_id": log_id, "status": self._db.log_status(log_id)}

    # ---------------------------------------------------------------- Auswerten

    def ein_durchlauf(self) -> list[LogErgebnis]:
        """Tastet ab und wertet ein Paket wartender Logs aus. Gibt die Ergebnisse zurueck.

        Ohne wartende Logs kommt ein Schritt des Aufbereitens; er liefert keine Ergebnisse, weil
        alte Kaempfe kein Ereignis sind.
        """
        self._abtasten()
        paket = self._db.logs_wartend(
            self._cfg["max_versuche"], self._prozesse * self._cfg["logs_je_aufruf"]
        )
        if not paket:
            self.aufbereiter.schritt()
            return []
        vorhanden = []
        ergebnisse = []
        for log in paket:
            if Path(log["pfad"]).is_file():
                vorhanden.append(log)
            else:  # die Datei wurde geloescht oder verschoben: nicht wiederholbar
                self._db.log_fehler(log["id"], ei.DEFEKT, self._ei_version, 1)
                ergebnisse.append(LogErgebnis(log["id"], "fehler", ei.DEFEKT, None, False))
        if not vorhanden:
            return ergebnisse
        exe = self._ei_exe()
        if exe is None:
            self.hinweis = "ei_fehlt"
            return ergebnisse
        arbeit = self._cache / "_arbeit" / uuid.uuid4().hex
        self._laeuft = len(vorhanden)
        try:
            roh = self._ei_stapel(
                [Path(log["pfad"]) for log in vorhanden],
                exe,
                arbeit,
                prozesse=self._prozesse,
                je_aufruf=self._cfg["logs_je_aufruf"],
                timeout_je_log_s=self._cfg["ei_timeout_s"],
            )
            for log, ergebnis in zip(vorhanden, roh, strict=True):
                ergebnisse.append(self._verarbeiten(log, ergebnis))
        finally:
            self._laeuft = 0
            shutil.rmtree(arbeit, ignore_errors=True)
        return ergebnisse

    def _verarbeiten(self, log: dict, ergebnis: ei.EiErgebnis) -> LogErgebnis:
        """Speichert das Ergebnis eines Logs; ein kaputtes JSON wird zum Fehler dieses Logs."""
        neu = log["geaendert"] >= self._start
        if ergebnis.status == "abgelehnt":
            self._db.log_abgelehnt(log["id"], ergebnis.grund, self._ei_version)
            return LogErgebnis(log["id"], "abgelehnt", ergebnis.grund, None, neu)
        if ergebnis.status == "ok":
            try:
                kampf_id = self._ok_speichern(log, ergebnis)
            except Exception:  # ein defektes JSON darf den Lauf nie stoppen
                status = self._db.log_fehler(
                    log["id"], ei.DEFEKT, self._ei_version, self._cfg["max_versuche"]
                )
                return LogErgebnis(log["id"], status, ei.DEFEKT, None, neu)
            return LogErgebnis(log["id"], "fertig", "", kampf_id, neu)
        status = self._db.log_fehler(
            log["id"], ergebnis.grund, self._ei_version, self._cfg["max_versuche"]
        )
        return LogErgebnis(log["id"], status, ergebnis.grund, None, neu)

    def _ok_speichern(self, log: dict, ergebnis: ei.EiErgebnis) -> int:
        """Legt das EI-Ergebnis in den Cache, liest den Kampf und speichert alles."""
        ziel = self._cache / f"{log['hash']}.json.gz"
        ziel.parent.mkdir(parents=True, exist_ok=True)
        atomar_schreiben(ziel, ei.json_gz(ergebnis.json_datei))
        try:
            d = ei.json_lesen(ziel)
            konten = self._db.eigene_konten()
            # Ein Log aus dem eigenen arcdps-Ordner hat ich selbst aufgezeichnet, auch das erste.
            aus_ordner = log["quelle"] == "ordner" and bool(d.get("recordedAccountBy"))
            if aus_ordner:
                konten.add(d["recordedAccountBy"])
            kampf, werte = squad.kampf_und_werte(d, konten)
            kampf_id = self._db.kampf_speichern(
                log["id"], kampf, werte, self._ei_version, ziel.name, ei.CACHE_STAND
            )
        except Exception:
            ziel.unlink(missing_ok=True)
            raise
        if aus_ordner:
            self._db.konto_merken(kampf.aufzeichner_konto)
        return kampf_id

    def status(self) -> dict:
        """Stand fuer die Oberflaeche: Zaehler, neuester eigener Kampf, Hinweis, Aufbereiten."""
        zaehler = self._db.zaehler()
        neuester = self._db.kampf()
        return {
            "wartend": max(zaehler["wartet"] - self._laeuft, 0),
            "laeuft": self._laeuft,
            "fertig": zaehler["fertig"],
            "abgelehnt": zaehler["abgelehnt"],
            "fehler": zaehler["fehler"],
            "neuester_kampf_id": neuester["id"] if neuester else None,
            "hinweis": self.hinweis,
            "aufbereiten": self.aufbereiter.status(),
        }

    def vorziehen(self, log_id: int) -> None:
        """Zieht ein wartendes Log in der Warteschlange nach vorn."""
        self._db.log_vorziehen(log_id)


def dienst_fuer(daten_ordner: Path) -> ImportDienst:
    """Dienst mit echter Datenbank und echten Orten im Datenordner."""
    return ImportDienst(daten_ordner, Datenbank(daten_ordner))


def main() -> int:
    """Kommandozeile: ein Durchlauf mit dem Datenordner der App (`GW2COACH_DATEN` gilt)."""
    from raidkompass import konfig

    ordner = konfig.laden().daten_ordner
    dienst = dienst_fuer(ordner)
    dienst.ein_durchlauf()
    print(dienst.status())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

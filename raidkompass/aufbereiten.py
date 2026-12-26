"""Alte Kaempfe im Hintergrund nachziehen: Rolle nachtragen, Cache neu aufbereiten, Berichte. Aufruf
von Hand: `python -m raidkompass.aufbereiten` Aufbereitet wird nur, wenn keine neuen Logs warten
und das Spiel nicht laeuft (EI braucht viel Rechenzeit), im Thread des Imports, damit sich EI und
Datenbank nie streiten. Ein nicht aufbereitbares Log wird in dieser Sitzung nicht mehr versucht.
"""

from __future__ import annotations

import contextlib
import logging
import math
import shutil
import time
import uuid
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from kern.windows import prozess_laeuft

from raidkompass import ei, squad
from raidkompass.dateien import atomar_schreiben
from raidkompass.datenbank import Datenbank
from raidkompass.kampf import kampf_lesen
from raidkompass.konfig import konfig_datei

log = logging.getLogger("raidkompass")
BERICHTE_ORDNER = "berichte"
ARBEIT_ORDNER = "_arbeit"


def bericht_rechnen(daten_ordner: Path, kampf_id: int, db: Datenbank) -> dict:
    """Kampfbericht ueber `bericht.bericht_fuer`, das selbst zwischenspeichert. Spaet importiert:
    `bericht.py` baut auf vielen Modulen auf; so haengt der Import nicht davon ab, und ein Fehler
    darin trifft nur das Vorrechnen.
    """
    from raidkompass import bericht  # noqa: PLC0415

    return bericht.bericht_fuer(daten_ordner, kampf_id, db)


class Aufbereiter:
    """Bereitet alte Caches neu auf, rechnet Berichte vor; Abhaengigkeiten tauschbar."""

    def __init__(
        self,
        daten_ordner: Path,
        db: Datenbank,
        ei_stapel: Callable[..., list[ei.EiErgebnis]] = ei.ei_stapel,
        ei_exe: Callable[[], Path | None] = ei.ei_exe,
        spiel_laeuft: Callable[[], bool] | None = None,
        bericht_fuer: Callable[[Path, int, Datenbank], dict] = bericht_rechnen,
        prozesse: int | None = None,
        uhr: Callable[[], float] = time.monotonic,
    ):
        self._ordner = Path(daten_ordner)
        self._cache = self._ordner / "cache"
        self._db = db
        self._ei_stapel = ei_stapel
        self._ei_exe = ei_exe
        self._bericht_fuer = bericht_fuer
        cfg = konfig_datei("app.json")
        self._cfg = cfg["aufbereiten"]
        self._import = cfg["import"]
        self._spiel_exe = cfg["spiel"]["exe"]
        self._spiel_laeuft = spiel_laeuft or self._spiel_pruefen
        self._prozesse = prozesse or ei.prozesse_anzahl(self._cfg["prozesse_max"])
        self._fehlversuche: Counter[int] = Counter()
        self._aufgegeben: set[int] = set()
        self._berichte_versucht: set[int] = set()
        self._rollen_versucht: set[int] = set()
        self.pause = False
        # Gemessene Arbeit dieser Sitzung (Logs, Sekunden) fuer die Restdauer im Kopf der App.
        self._uhr = uhr
        self._gemessen_logs = 0
        self._gemessen_s = 0.0

    def _spiel_pruefen(self) -> bool:
        """Ob das Spiel laeuft; laesst sich das nicht feststellen, lieber pausieren."""
        try:
            return prozess_laeuft([self._spiel_exe])
        except OSError:
            return True

    def schritt(self) -> str:
        """Ein Paket Arbeit; Rueckgabe `rollen`, `aufbereitet`, `berichte` oder `nichts`."""
        if self._rollen_nachtragen():
            return "rollen"
        alt = self._db.logs_cache_alt(
            ei.CACHE_STAND, self._prozesse * self._cfg["logs_je_aufruf"], self._aufgegeben
        )
        self.pause = bool(alt) and self._spiel_laeuft()
        if alt and not self.pause and self._aufbereiten(alt):
            return "aufbereitet"
        return "berichte" if self._berichte_rechnen() else "nichts"

    # ---------------------------------------------------------------- Rollen

    def _rollen_nachtragen(self) -> bool:
        """Schaetzt die Rolle fuer ein Paket Kaempfe ohne Rolle aus ihrem Cache. False: keine offen.
        Ein unlesbarer Cache wird in dieser Sitzung nicht wieder versucht; der Kampf zaehlt im
        Verlauf so lange nicht mit.
        """
        paket = self._db.kaempfe_ohne_rolle(self._cfg["rollen_je_durchlauf"], self._rollen_versucht)
        for z in paket:
            try:
                d = ei.json_lesen(self._cache / z["json_datei"])
                rolle, massstab = squad.rolle_von(d, z["konto"])
            except Exception:  # ein einzelner Cache darf das Nachtragen nie stoppen
                self._rollen_versucht.add(z["kampf_id"])
                log.warning("Rolle fuer Kampf %s nicht lesbar", z["kampf_id"], exc_info=True)
                continue
            self._db.rolle_schaetzung_setzen(z["kampf_id"], rolle, massstab)
        return bool(paket)

    # ---------------------------------------------------------------- Caches

    def _aufbereiten(self, logs: list[dict]) -> bool:
        """Wertet ein Paket alter Logs mit der aktuellen EI-Konfig neu aus. False ohne EI-Lauf."""
        vorhanden = []
        for eintrag in logs:
            if Path(eintrag["pfad"]).is_file():
                vorhanden.append(eintrag)
            else:  # geloescht oder verschoben: der alte Cache bleibt die einzige Quelle
                self._aufgegeben.add(eintrag["id"])
        exe = self._ei_exe() if vorhanden else None
        if exe is None:
            return False
        arbeit = self._cache / ARBEIT_ORDNER / uuid.uuid4().hex
        beginn = self._uhr()
        try:
            roh = self._ei_stapel(
                [Path(e["pfad"]) for e in vorhanden],
                exe,
                arbeit,
                prozesse=self._prozesse,
                je_aufruf=self._cfg["logs_je_aufruf"],
                timeout_je_log_s=self._import["ei_timeout_s"],
            )
            for eintrag, ergebnis in zip(vorhanden, roh, strict=True):
                self._ersetzen(eintrag, ergebnis)
        finally:
            shutil.rmtree(arbeit, ignore_errors=True)
        self._gemessen_logs += len(vorhanden)
        self._gemessen_s += self._uhr() - beginn
        return True

    def _ersetzen(self, eintrag: dict, ergebnis: ei.EiErgebnis) -> None:
        """Ersetzt den Cache eines Logs, wenn die neue Ausgabe lesbar ist."""
        if ergebnis.status == "abgelehnt":
            # Mit Phasen lehnt EI manche Logs ab, die es ohne annahm: der alte Cache bleibt.
            self._aufgegeben.add(eintrag["id"])
            return
        try:
            if ergebnis.status != "ok":
                raise OSError(ergebnis.grund)
            # Erst lesen, dann ersetzen: ein kaputtes Ergebnis verdraengt nie einen guten Cache.
            kampf_lesen(ergebnis.json_datei)
            # Liest die Oberflaeche gerade, ist die Datei gesperrt; dann klappt es spaeter.
            atomar_schreiben(self._cache / eintrag["json_datei"], ei.json_gz(ergebnis.json_datei))
        except Exception as fehler:  # ein einzelnes Log darf den Lauf nie stoppen
            self._fehlversuche[eintrag["id"]] += 1
            if self._fehlversuche[eintrag["id"]] >= self._import["max_versuche"]:
                self._aufgegeben.add(eintrag["id"])
                log.warning("Aufbereiten von Log %s aufgegeben: %r", eintrag["id"], fehler)
            return
        self._db.cache_stand_setzen(eintrag["id"], ei.CACHE_STAND)
        for bericht in (self._cache / BERICHTE_ORDNER).glob(f"{eintrag['hash']}.b*.json"):
            with contextlib.suppress(OSError):
                bericht.unlink()

    # ---------------------------------------------------------------- Berichte

    def _berichte_rechnen(self) -> bool:
        """Rechnet bis zu `berichte_je_durchlauf` Berichte vor, neueste Kaempfe zuerst. Je Kampf
        hoechstens ein Versuch je Sitzung; der Bericht selbst merkt sich, was fertig ist.
        """
        offen = [
            k
            for k in self._db.kampf_ids_mit_stand(ei.CACHE_STAND)
            if k not in self._berichte_versucht
        ]
        paket = offen[: self._cfg["berichte_je_durchlauf"]]
        fehler = 0
        for kampf_id in paket:
            self._berichte_versucht.add(kampf_id)
            try:
                self._bericht_fuer(self._ordner, kampf_id, self._db)
            except Exception:  # ein Bericht darf die anderen nie stoppen
                fehler += 1
                if fehler == 1:
                    log.warning("Bericht fuer Kampf %s fehlgeschlagen", kampf_id, exc_info=True)
        if fehler > 1:
            log.warning("Berichte vorrechnen: %d von %d fehlgeschlagen", fehler, len(paket))
        return bool(paket)

    # ---------------------------------------------------------------- Stand

    def status(self) -> dict:
        """Fortschritt fuer den Kopf der App. Aufgegebene Logs zaehlen nicht mit, sonst endete die
        Anzeige nie; `minuten` ist die geschaetzte Restdauer reiner Arbeitszeit.
        """
        zahlen = self._db.cache_stand_zahlen(ei.CACHE_STAND)
        aufgegeben = len(self._aufgegeben)
        offen = max(zahlen["alt"] - aufgegeben, 0)
        gesamt = max(zahlen["gesamt"] - aufgegeben, 0)
        return {
            "offen": offen,
            "erledigt": gesamt - offen,
            "gesamt": gesamt,
            "pause": self.pause and offen > 0,
            "minuten": math.ceil(offen / self._rate_je_minute()),
        }

    def _rate_je_minute(self) -> float:
        """Aufbereitete Logs je Minute: gemessen, sobald es ein Paket gab, sonst die Schaetzung."""
        if self._gemessen_logs and self._gemessen_s > 0:
            return self._gemessen_logs * 60 / self._gemessen_s
        return self._cfg["schaetzung_je_minute"]


def main() -> int:
    """Kommandozeile: ein Schritt im Datenordner der App (`GW2COACH_DATEN` gilt)."""
    from raidkompass import konfig  # noqa: PLC0415

    ordner = konfig.laden().daten_ordner
    aufbereiter = Aufbereiter(ordner, Datenbank(ordner))
    print(aufbereiter.schritt(), aufbereiter.status())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

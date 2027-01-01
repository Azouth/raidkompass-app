"""Neue, fertig geschriebene Logs in einem Ordner finden.

Aufruf von Hand: `python -m raidkompass.log_waechter <ordner>` (listet fertige Logs).

arcdps schreibt ein Log nicht in einem Zug: es gilt als fertig, wenn seine Groesse `stabil_s`
Sekunden gleich blieb und bei `.zevtc` ein ZIP mit genau einem Eintrag vorliegt. Schon
verarbeitete Dateien werden nicht erneut gelesen.
"""

from __future__ import annotations

import hashlib
import os
import sys
import time
import zipfile
from collections.abc import Callable, Collection, Iterator
from dataclasses import dataclass
from pathlib import Path

from raidkompass.konfig import konfig_datei

EVTC_KENNUNG = b"EVTC"
BLOCK = 1024 * 1024


@dataclass(frozen=True)
class Gefunden:
    """Ein fertiges, noch nicht bekanntes Log."""

    pfad: Path
    groesse: int
    geaendert: float
    sha256: str


def _log_eintraege(ordner: Path, endungen: Collection[str] | None) -> Iterator[os.DirEntry]:
    """Verzeichniseintraege aller Log-Dateien unter `ordner`, ohne Verknuepfungen zu folgen."""
    endungen = tuple(
        e.lower() for e in endungen or konfig_datei("app.json")["spiel"]["log_endungen"]
    )
    offen = [ordner]
    while offen:
        try:
            with os.scandir(offen.pop()) as eintraege:
                for eintrag in eintraege:
                    if eintrag.is_dir(follow_symlinks=False):
                        offen.append(eintrag.path)
                    elif eintrag.name.lower().endswith(endungen) and eintrag.is_file():
                        yield eintrag
        except OSError:
            continue


def log_dateien(ordner: Path, endungen: Collection[str] | None = None) -> list[Path]:
    """Alle Log-Dateien unter `ordner` (rekursiv, arcdps legt Unterordner je Boss an)."""
    return [Path(eintrag.path) for eintrag in _log_eintraege(ordner, endungen)]


def ist_fertiges_log(pfad: Path) -> bool:
    """`.zevtc`: ZIP mit genau einem Eintrag. `.evtc`: beginnt mit der EVTC-Kennung."""
    try:
        if pfad.suffix.lower() == ".zevtc":
            if not zipfile.is_zipfile(pfad):
                return False
            with zipfile.ZipFile(pfad) as archiv:
                return len(archiv.namelist()) == 1
        with pfad.open("rb") as datei:
            return datei.read(len(EVTC_KENNUNG)) == EVTC_KENNUNG
    except (OSError, zipfile.BadZipFile):
        return False


def sha256_datei(pfad: Path) -> str:
    """SHA-256 einer Datei, blockweise gelesen."""
    pruefsumme = hashlib.sha256()
    with pfad.open("rb") as datei:
        while block := datei.read(BLOCK):
            pruefsumme.update(block)
    return pruefsumme.hexdigest()


class Waechter:
    """Merkt sich je Datei, seit wann ihre Groesse gleich ist, und meldet fertige neue Logs."""

    def __init__(
        self,
        stabil_s: float | None = None,
        uhr: Callable[[], float] = time.monotonic,
        bekannt_hash: Callable[[str], bool] = lambda h: False,
        bekannte_dateien: Collection[tuple[str, int, float]] = (),
        fruehestens: float | None = None,
    ):
        self.stabil_s = (
            konfig_datei("app.json")["import"]["stabil_s"] if stabil_s is None else stabil_s
        )
        self._uhr = uhr
        self._bekannt_hash = bekannt_hash
        # Zustand je Pfad: (groesse, geaendert, seit wann unveraendert)
        self._beobachtet: dict[Path, tuple[int, float, float]] = {}
        self._erledigt: set[tuple[str, int, float]] = set(bekannte_dateien)
        self._gemeldet: set[str] = set()
        # Aeltere Dateien (Aenderungszeit) werden gar nicht erst gelesen.
        self._fruehestens = fruehestens

    def pruefen(self, ordner: Path) -> list[Gefunden]:
        """Ein Rundgang: gibt die Logs zurueck, die jetzt neu und fertig sind."""
        jetzt = self._uhr()
        fertig = []
        for eintrag in _log_eintraege(ordner, None):
            # Der Verzeichniseintrag liefert Groesse und Zeit ohne eigenen Dateizugriff. Fuer eine
            # Datei, die arcdps noch offen hat, kann er unter Windows veraltet sein: darum filtert
            # er nur Bekanntes und Altes aus, Kandidaten werden frisch gelesen.
            try:
                vorab = eintrag.stat()
                if (eintrag.path, vorab.st_size, vorab.st_mtime) in self._erledigt:
                    continue
                if self._fruehestens is not None and vorab.st_mtime < self._fruehestens:
                    continue
                pfad = Path(eintrag.path)
                stat = pfad.stat()
            except OSError:
                continue
            stand = (str(pfad), stat.st_size, stat.st_mtime)
            if stand in self._erledigt or stat.st_size == 0:
                continue
            if self._fruehestens is not None and stat.st_mtime < self._fruehestens:
                continue
            alt = self._beobachtet.get(pfad)
            if alt is None or alt[:2] != (stat.st_size, stat.st_mtime):
                alt = self._beobachtet[pfad] = (stat.st_size, stat.st_mtime, jetzt)
            if jetzt - alt[2] < self.stabil_s or not ist_fertiges_log(pfad):
                continue
            try:
                pruefsumme = sha256_datei(pfad)
            except OSError:
                continue
            self._erledigt.add(stand)
            del self._beobachtet[pfad]
            if pruefsumme in self._gemeldet or self._bekannt_hash(pruefsumme):
                continue
            self._gemeldet.add(pruefsumme)
            fertig.append(Gefunden(pfad, stat.st_size, stat.st_mtime, pruefsumme))
        return fertig


def main(argv: list[str] | None = None) -> int:
    """Kommandozeile: wartet kurz und listet die fertigen Logs eines Ordners."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print("Aufruf: python -m raidkompass.log_waechter <ordner>")
        return 2
    waechter = Waechter()
    ordner = Path(argv[0])
    waechter.pruefen(ordner)
    time.sleep(waechter.stabil_s + 0.1)
    funde = waechter.pruefen(ordner)
    print(f"{len(funde)} fertige Logs")
    for fund in funde[:20]:
        print(f"{fund.sha256[:12]}  {fund.groesse:>9}  {fund.pfad.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

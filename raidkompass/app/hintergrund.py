"""Hintergrund-Thread der App: ruft im festen Takt die Aufgaben auf (`Betrieb.takt`).

Ein einziger Thread, damit Import, Einrichtungs-Check, Ereignisse und Live-Verbindung
nacheinander laufen und sich nie um die Datenbank oder EI streiten. Eine Ausnahme in einer
Aufgabe wird protokolliert (und an `bei_fehler` gemeldet) und beendet den Thread nicht. Der Takt
kommt aus `app.json` (`import.abfrage_s`).
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

from raidkompass.konfig import konfig_datei

log = logging.getLogger("raidkompass")


class Hintergrund:
    """Ein Thread, der alle `takt_s` Sekunden jede Aufgabe einmal aufruft."""

    def __init__(
        self,
        aufgaben: list[Callable[[], object]],
        takt_s: float | None = None,
        bei_fehler: Callable[[BaseException], object] | None = None,
    ):
        self._aufgaben = aufgaben
        self._bei_fehler = bei_fehler
        self._takt_s = konfig_datei("app.json")["import"]["abfrage_s"] if takt_s is None else takt_s
        self._halt = threading.Event()
        self._thread: threading.Thread | None = None

    def dazu(self, aufgabe: Callable[[], object]) -> None:
        """Haengt eine Aufgabe an, z. B. die arcdps-Automatik der Api; jederzeit, sie wirkt ab
        dem naechsten Takt (die App startet den Hintergrund vor der Api)."""
        self._aufgaben.append(aufgabe)

    def starten(self) -> None:
        """Startet den Thread (nur einmal)."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._halt.clear()
        self._thread = threading.Thread(
            target=self._lauf, name="raidkompass-hintergrund", daemon=True
        )
        self._thread.start()

    def stoppen(self, warten_s: float = 10.0) -> None:
        """Bittet den Thread zu enden und wartet hoechstens `warten_s` Sekunden."""
        self._halt.set()
        if self._thread is not None:
            self._thread.join(warten_s)

    def laeuft(self) -> bool:
        """Ob der Thread gerade arbeitet."""
        return self._thread is not None and self._thread.is_alive()

    def _lauf(self) -> None:
        """Schleife: Aufgaben aufrufen, dann bis zum naechsten Takt warten."""
        while not self._halt.is_set():
            for aufgabe in self._aufgaben:
                if self._halt.is_set():
                    break
                try:
                    aufgabe()
                except (
                    Exception
                ) as fehler:  # eine fehlerhafte Aufgabe darf die anderen nicht stoppen
                    log.exception("Hintergrund-Aufgabe fehlgeschlagen")
                    self._fehler_weitergeben(fehler)
            self._halt.wait(self._takt_s)

    def _fehler_weitergeben(self, fehler: BaseException) -> None:
        """Meldet eine Ausnahme weiter; scheitert das Melden selbst, bleibt es beim Protokoll."""
        if self._bei_fehler is None:
            return
        try:
            self._bei_fehler(fehler)
        except Exception:
            log.exception("Fehler konnte nicht gemeldet werden")

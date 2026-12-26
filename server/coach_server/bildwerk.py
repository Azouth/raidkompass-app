"""Eigener Arbeitsprozess fuer die Glas-Bilder.

resvg haelt beim Rendern die Python-Sperre (GIL, gemessen 1,76 s). In einem Server-Thread stuende
jede Antwort still, auch die 3-Sekunden-Antworten an Discord. Haengt ein Bild, wird der Prozess
beendet und neu gestartet. Kein `ProcessPoolExecutor`: Er kann eine haengende Aufgabe nicht
abbrechen.
"""

from __future__ import annotations

import asyncio
import logging
import multiprocessing
import threading
from concurrent.futures import ThreadPoolExecutor
from multiprocessing.connection import Connection

log = logging.getLogger("coach_server")


class BildFehler(Exception):
    """Zeichnen fehlgeschlagen oder zu langsam; der Aufrufer nimmt den Text-Rueckfall."""


def _arbeiter(rohr: Connection) -> None:
    """Laeuft im Arbeitsprozess: nimmt Auftraege (art, daten, zoom) und schickt PNG oder Fehler."""
    from coach_server import glas_bild  # erst hier laden: Schrift und resvg nur im Arbeitsprozess

    glas_bild.breite("Start", 14)  # Breitentabelle laden, bevor der erste Auftrag kommt
    rohr.send(("bereit", None))
    while True:
        try:
            auftrag = rohr.recv()
        except EOFError:
            return
        if auftrag is None:
            return
        art, daten, zoom = auftrag
        try:
            rohr.send(("ok", glas_bild.zeichnen(art, daten, zoom)))
        except Exception as fehler:  # noqa: BLE001 - jeder Fehler geht als Text zurueck
            rohr.send(("fehler", type(fehler).__name__))


class BildWerk:
    """Zeichnet Glas-Bilder in einem eigenen Prozess; `zeichnen` blockiert den Server nicht."""

    def __init__(self, zoom: float = 2.0, zeit_s: float = 10.0, start_s: float = 30.0):
        self.zoom = zoom
        self.zeit_s = zeit_s
        self.start_s = start_s
        self._sperre = threading.Lock()
        self._faden = ThreadPoolExecutor(1, thread_name_prefix="bildwerk")
        self._prozess: multiprocessing.Process | None = None
        self._rohr: Connection | None = None

    def _starten(self) -> None:
        """Startet den Arbeitsprozess ("spawn": gleich unter Windows und Linux, ohne Erbe) und
        wartet, bis er Schrift und resvg geladen hat."""
        kontext = multiprocessing.get_context("spawn")
        hier, dort = kontext.Pipe()
        prozess = kontext.Process(
            target=_arbeiter, args=(dort,), daemon=True, name="raidkompass-bildwerk"
        )
        try:
            prozess.start()
        except (OSError, RuntimeError) as fehler:  # kein Prozess moeglich: Text statt Bild
            hier.close()
            dort.close()
            raise BildFehler("start") from fehler
        dort.close()
        self._prozess, self._rohr = prozess, hier
        if not hier.poll(self.start_s) or hier.recv()[0] != "bereit":
            self._beenden()
            raise BildFehler("start")

    def _beenden(self) -> None:
        """Beendet den Arbeitsprozess sofort (nach Zeitueberschreitung oder beim Herunterfahren)."""
        if self._prozess is not None:
            self._prozess.kill()
            self._prozess.join(timeout=5)
        if self._rohr is not None:
            self._rohr.close()
        self._prozess = self._rohr = None

    def zeichnen_blockierend(self, art: str, daten: dict) -> bytes:
        """Ein Bild; wartet hoechstens `zeit_s` Sekunden, sonst BildFehler und neuer Prozess."""
        with self._sperre:
            try:
                if self._prozess is None or not self._prozess.is_alive():
                    self._beenden()
                    self._starten()
                self._rohr.send((art, daten, self.zoom))
                if not self._rohr.poll(self.zeit_s):
                    self._beenden()
                    raise BildFehler("zu_langsam")
                ergebnis, inhalt = self._rohr.recv()
            except (EOFError, OSError, BrokenPipeError) as fehler:
                self._beenden()
                raise BildFehler("prozess_weg") from fehler
        if ergebnis != "ok":
            raise BildFehler(inhalt)
        return inhalt

    async def zeichnen(self, art: str, daten: dict) -> bytes:
        """Wie `zeichnen_blockierend`, aber wartet im eigenen Thread (der Server bleibt frei)."""
        schleife = asyncio.get_running_loop()
        return await schleife.run_in_executor(self._faden, self.zeichnen_blockierend, art, daten)

    def schliessen(self) -> None:
        """Beim Herunterfahren: wartende Auftraege verwerfen, Arbeitsprozess beenden."""
        self._faden.shutdown(wait=False, cancel_futures=True)
        with self._sperre:
            self._beenden()

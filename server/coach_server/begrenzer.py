"""Mengenbegrenzung im Speicher (Schutz gegen Ausprobieren und Lastspitzen).

Die Schluessel sind gesalzene Hashes (z. B. von der IP-Adresse) und leben nur im Arbeitsspeicher:
IP-Adressen werden weder gespeichert noch protokolliert.
"""

from __future__ import annotations

import hashlib
import secrets
from collections import deque

from coach_server.uhr import Uhr


class Begrenzer:
    """Gleitendes Zeitfenster je Schluessel."""

    def __init__(self, uhr: Uhr):
        self._uhr = uhr
        self._salz = secrets.token_bytes(16)
        self._zeiten: dict[str, deque[float]] = {}

    def schluessel(self, bereich: str, wert: str) -> str:
        """Bildet den (nicht rueckrechenbaren) Schluessel fuer einen Bereich und einen Wert."""
        roh = self._salz + bereich.encode() + b"\0" + wert.encode()
        return bereich + ":" + hashlib.sha256(roh).hexdigest()[:20]

    def erlaubt(self, bereich: str, wert: str, maximal: int, fenster_s: float) -> bool:
        """Zaehlt einen Aufruf; False, wenn im Fenster schon `maximal` Aufrufe liegen."""
        jetzt = self._uhr.jetzt().timestamp()
        schluessel = self.schluessel(bereich, wert)
        zeiten = self._zeiten.setdefault(schluessel, deque())
        while zeiten and zeiten[0] <= jetzt - fenster_s:
            zeiten.popleft()
        if len(zeiten) >= maximal:
            return False
        zeiten.append(jetzt)
        return True

    def wartezeit(self, bereich: str, wert: str, fenster_s: float) -> float:
        """Sekunden, bis der aelteste gezaehlte Aufruf aus dem Fenster faellt (0: keiner gezaehlt).

        Nach einem abgelehnten `erlaubt` ist das die Zeit bis zum naechsten freien Platz.
        """
        zeiten = self._zeiten.get(self.schluessel(bereich, wert))
        if not zeiten:
            return 0.0
        return max(0.0, zeiten[0] + fenster_s - self._uhr.jetzt().timestamp())

    def aufraeumen(self, aelter_als_s: float = 3600) -> None:
        """Entfernt Schluessel ohne neue Aufrufe (stuendlich vom Takt gerufen)."""
        grenze = self._uhr.jetzt().timestamp() - aelter_als_s
        for schluessel in [k for k, z in self._zeiten.items() if not z or z[-1] < grenze]:
            del self._zeiten[schluessel]

"""Stand der Raid-Termine in der App. Der Server schickt bei Aenderung nur Nummer und Version; die
App zaehlt einen Zaehler hoch, der Puls traegt ihn als `kennung`, die offene Seite holt sich
frisch. Ohne Live-Verbindung aendert sich die Kennung zeitgesteuert.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

from raidkompass import termine


def _ganzzahl(wert: object) -> bool:
    return isinstance(wert, int) and not isinstance(wert, bool)


class TerminStand:
    """Was die App ueber Termine der aktiven Gilde weiss (ohne Netz)."""

    def __init__(
        self,
        gilde: Callable[[], int | None] = lambda: None,
        live_verbunden: Callable[[], bool] = lambda: False,
        uhr: Callable[[], float] = time.monotonic,
    ) -> None:
        self._gilde = gilde
        self._live_verbunden = live_verbunden
        self._uhr = uhr
        self._sperre = threading.Lock()
        self._zaehler = 0
        self._liste: tuple[float, dict] | None = None
        self._spezialisierungen: dict | None = None
        self._rueckblicke: dict[int, dict] = {}  # Vorschau je Termin, nur im Speicher

    def aufnehmen(self, push: object) -> bool:
        """Push `termin` des Servers; True, wenn er zur aktiven Gilde passt und zaehlt."""
        if not isinstance(push, dict):
            return False
        gilde, termin, version = push.get("gilde"), push.get("termin"), push.get("version")
        if not _ganzzahl(gilde) or not _ganzzahl(termin):
            return False
        if version is not None and not _ganzzahl(version):
            return False
        if gilde != self._gilde():
            return False
        with self._sperre:
            self._zaehler += 1
            self._liste = None
        return True

    def aufnehmen_lokal(self) -> None:
        """Eigene Aenderung geschrieben: wie ein Push, falls er wegen fehlender Live-Verbindung
        nicht kommt (die Startkachel holt dann frisch)."""
        with self._sperre:
            self._zaehler += 1
            self._liste = None

    def kennung(self) -> str:
        """Aendert sich bei jedem passenden Push, ohne Live-Verbindung zusaetzlich im Takt."""
        with self._sperre:
            kennung = str(self._zaehler)
        if not self._live_verbunden():
            takt = termine.regeln()["abfrage_ohne_live_s"]
            kennung += f"~{int(self._uhr() // takt)}"
        return kennung

    def liste_merken(self, liste: dict) -> None:
        """Zuletzt geholte Liste (`termine.TerminListe` als dict) fuer die Startkachel."""
        with self._sperre:
            self._liste = (self._uhr(), liste)

    def liste(self) -> dict | None:
        """Die gemerkte Liste, solange sie jung genug ist und kein Push dazwischenkam."""
        with self._sperre:
            if self._liste is None:
                return None
            zeit, liste = self._liste
        return liste if self._uhr() - zeit < termine.regeln()["liste_gueltig_s"] else None

    def spezialisierungen(self) -> dict | None:
        """Gemerkte Liste der Klassen und Spezialisierungen des Servers."""
        with self._sperre:
            return self._spezialisierungen

    def spezialisierungen_merken(self, liste: dict) -> None:
        with self._sperre:
            self._spezialisierungen = liste

    def rueckblick(self, termin_id: int) -> dict | None:
        """Gemerkte Rueckblick-Vorschau eines Termins (nicht bei jedem Oeffnen neu zeichnen)."""
        with self._sperre:
            return self._rueckblicke.get(termin_id)

    def rueckblick_merken(self, termin_id: int, vorschau: dict | None) -> None:
        """Vorschau merken; None vergisst sie (gepostet oder verworfen)."""
        with self._sperre:
            if vorschau is None:
                self._rueckblicke.pop(termin_id, None)
            else:
                self._rueckblicke[termin_id] = vorschau

    def leeren(self) -> None:
        """Andere Gilde oder abgemeldet: nichts von vorher gilt."""
        with self._sperre:
            self._zaehler += 1
            self._liste = None
            self._rueckblicke.clear()

"""Stufen des Datenschutzes: welche Ereignis-Art die App erzeugen und senden darf. Der Server ist
die Quelle des Stands; bis er bekannt ist, gilt jede Stufe als aus. Der Stand gehoert zu einem
Konto und ist nach Abmelden oder Kontowechsel weg.
"""

from __future__ import annotations

import json
import threading
from functools import cache

from raidkompass.pfade import PAKET

STUFEN = ("betreiber_anzeige", "fehler", "freiwillig")
# `notizen_senden`: Warnung vor dem ersten Senden an die Gruppe je Abend;
# der Server merkt die Version je Abend (plan_bestaetigungen), keine Wahl in Mein Konto.
ZUSTIMMUNGEN = ("fehler", "freiwillig", "hilfesitzung", "bedingungen", "notizen_senden")


@cache
def textversionen() -> dict[str, int]:
    """Version je Zustimmungstext aus `texte/datenschutz.json` (`textversionen`)."""
    pfad = PAKET / "app" / "web" / "texte" / "datenschutz.json"
    return dict(json.loads(pfad.read_text(encoding="utf8"))["textversionen"])


class Stand:
    """Die wirksamen Stufen des angemeldeten Kontos; Lesen und Schreiben aus mehreren Threads."""

    def __init__(self) -> None:
        self._sperre = threading.Lock()
        self._konto: int | None = None
        self._stufen: dict[str, bool] = {}

    def setzen(self, konto: int | None, stufen: object) -> None:
        """Neuer Stand vom Server; unbekannte Schluessel fallen weg, fehlende gelten als aus."""
        sauber = {s: stufen.get(s) is True for s in STUFEN} if isinstance(stufen, dict) else {}
        with self._sperre:
            self._konto = konto if sauber else None
            self._stufen = sauber

    def leeren(self) -> None:
        """Vergisst den Stand (Abmelden, Konto geloescht, anderes Konto)."""
        self.setzen(None, None)

    def an(self, stufe: str) -> bool:
        """Ob die Stufe fuer das aktuelle Konto an ist; ohne bekannten Stand: aus."""
        with self._sperre:
            return self._stufen.get(stufe, False)

    def erlaubt(self, stufe: str) -> int | None:
        """Mitglied-ID, fuer die Daten dieser Stufe entstehen duerfen; None: nicht erlaubt."""
        with self._sperre:
            return self._konto if self._stufen.get(stufe, False) else None

    @property
    def konto(self) -> int | None:
        """Mitglied-ID, zu der der Stand gehoert (None: unbekannt)."""
        with self._sperre:
            return self._konto

    def alle(self) -> dict[str, bool]:
        """Kopie des Stands (fuer Mein Konto und Tests)."""
        with self._sperre:
            return dict(self._stufen)

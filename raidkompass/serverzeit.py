"""Serverzeit lesen und schreiben: die eine Form `2026-12-18T19:02:11Z` (UTC, ganze Sekunden),
in der Datenbank, Server und Plan-Dateien Zeitpunkte speichern.

Streng mit Absicht: Bruchteile, Versatz und andere Formen sind hier ungueltig. Wer fremde
Zeitangaben lockerer liest (GW2-API, Datenbankfelder mit Bruchteilen), tut das an seiner Stelle.
"""

from __future__ import annotations

from datetime import UTC, datetime

FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def lesen(text: object) -> datetime | None:
    """Zeitpunkt (UTC) aus genau dieser Form; None bei allem anderen, auch bei Nicht-Text."""
    if not isinstance(text, str):
        return None
    try:
        return datetime.strptime(text, FORMAT).replace(tzinfo=UTC)
    except ValueError:
        return None


def sekunden(text: object) -> float | None:
    """Sekunden seit 1970 aus einer Serverzeit; None, wenn `lesen` sie nicht annimmt."""
    zeitpunkt = lesen(text)
    return zeitpunkt.timestamp() if zeitpunkt else None


def text(zeitpunkt: datetime) -> str:
    """Zeitpunkt als Serverzeit; ohne Zeitzone gilt er als Ortszeit dieses PCs."""
    return zeitpunkt.astimezone(UTC).strftime(FORMAT)


def jetzt() -> str:
    """Jetzt als Serverzeit."""
    return text(datetime.now(UTC))

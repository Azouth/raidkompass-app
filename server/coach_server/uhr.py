"""Uhr und Zeittext des Servers.

Alle Zeiten sind UTC und als Text `2026-12-11T20:00:00Z` gespeichert; dieser Text sortiert
richtig und ist ohne Zeitzonenfragen vergleichbar. Die Uhr ist austauschbar, damit Tests
Ablaufzeiten (Ticket nach 5 min, Hilfe-Anfrage nach 10 min) ohne Warten pruefen.
"""

from __future__ import annotations

from datetime import UTC, datetime

FORMAT = "%Y-%m-%dT%H:%M:%SZ"


class Uhr:
    """Echte Systemuhr (UTC)."""

    def jetzt(self) -> datetime:
        """Aktuelle UTC-Zeit."""
        return datetime.now(UTC)


def zeit_text(zeit: datetime) -> str:
    """UTC-Zeit als Text `...Z`."""
    return zeit.astimezone(UTC).strftime(FORMAT)


def text_zeit(text: str) -> datetime | None:
    """Liest `zeit_text`-Format zurueck; None bei allem anderen."""
    try:
        return datetime.strptime(text, FORMAT).replace(tzinfo=UTC)
    except (TypeError, ValueError):
        return None

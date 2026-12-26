"""Ordnet ein Mitglied einem laufenden Abend zu, ohne dass der Server Kontonamen braucht: der Lead
schickt ein gesalzenes Kuerzel (HMAC-SHA256, Salz je Abend), die App rechnet dasselbe fuer ihre
Konten. Das Kuerzel ist pseudonym, nicht anonym; darum neues Salz je Abend. Die Zuordnung ist nur
ein Vorschlag.
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime

ZEIT_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
# Server und Mitglied tragen dieselbe Zeichenfolge als Salz; ein Entschluesseln waere nur ein
# weiterer Fehlerweg (Salz kaputt) ohne Gewinn.
KONTEN_MAX = 3


def _normiert(konto: str) -> str:
    """Konto ohne Rand und in Kleinschrift: GW2-Konten unterscheiden Gross und Klein nicht."""
    return konto.strip().casefold()


def kuerzel(konto: str, salz: str) -> str:
    """Kuerzel eines Kontos fuer ein Salz: HMAC-SHA256 als 64 Hexzeichen."""
    return hmac.new(
        salz.encode("utf8"), _normiert(konto).encode("utf8"), hashlib.sha256
    ).hexdigest()


def kuerzel_der_konten(konten: Iterable[str], salz: str) -> list[str]:
    """Kuerzel der eigenen Konten, hoechstens `KONTEN_MAX`, ohne Doppelte, stabil sortiert.

    Die Auswahl der ersten drei haengt nur von den Kontonamen ab, nicht vom Salz; ein Neustart
    des Abends meldet also dieselben Konten.
    """
    gesehen: dict[str, str] = {}
    for konto in sorted(konten, key=_normiert):
        if isinstance(konto, str) and _normiert(konto):
            gesehen.setdefault(_normiert(konto), konto)
    return [kuerzel(k, salz) for k in list(gesehen.values())[:KONTEN_MAX]]


def epoche(text: object) -> float | None:
    """Epoche in Sekunden aus `2026-12-18T19:02:11Z`; None bei allem anderen."""
    try:
        return datetime.strptime(text, ZEIT_FORMAT).replace(tzinfo=UTC).timestamp()  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def vorschlag(
    abende: Sequence[dict],
    konten_neuestes_log: Iterable[str],
    log_zeit: float | None,
    versatz: float,
    toleranz_min: float,
) -> list[int]:
    """Nummern der Abende, zu denen das neueste eigene Log passt (leer: kein Vorschlag). `versatz`
    ist Serverzeit minus PC-Zeit, `toleranz_min` wie weit ein Log vor dem Abendbeginn noch
    zaehlt. Ein Abend ohne Kuerzel ist nie zuzuordnen.
    """
    konten = {_normiert(k) for k in konten_neuestes_log if isinstance(k, str)}
    konten.discard("")
    if not konten or log_zeit is None:
        return []
    log_server = log_zeit + versatz
    treffer = []
    for abend in abende:
        start = epoche(abend.get("start"))
        gemeldet = abend.get("kuerzel")
        salz = abend.get("salz")
        if start is None or not gemeldet or not isinstance(salz, str):
            continue
        if log_server < start - toleranz_min * 60:
            continue
        if any(kuerzel(k, salz) in gemeldet for k in konten):
            treffer.append(abend["id"])
    return sorted(treffer)

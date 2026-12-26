"""Dateien so schreiben, dass ein Absturz nie eine halbe Datei hinterlaesst. Eigenes Modul statt
`lokale_daten.py`, weil `lokale_daten` die arcdps-Einrichtung importiert (Kreisimport).
"""

from __future__ import annotations

import contextlib
import os
import secrets
import time
from pathlib import Path

from raidkompass.konfig import konfig_datei


def neu_schreiben(pfad: Path, inhalt: bytes) -> None:
    """Schreibt eine neue Datei (nie ueber eine vorhandene) und bringt sie auf die Platte."""
    with pfad.open("xb") as f:
        f.write(inhalt)
        f.flush()
        os.fsync(f.fileno())


def atomar_schreiben(pfad: Path, inhalt: bytes, endung: str = ".tmp") -> None:
    """Ersetzt `pfad` in einem Zug ueber eine Zwischendatei `<name>.<zufall><endung>` und
    `os.replace`: am Ziel liegt immer die alte oder die ganze neue Datei. Scheitert etwas, wird
    die Zwischendatei entfernt.
    """
    zwischen = pfad.with_name(f"{pfad.name}.{secrets.token_hex(8)}{endung}")
    try:
        neu_schreiben(zwischen, inhalt)
        ersetzen(zwischen, pfad)
    except BaseException:
        with contextlib.suppress(OSError):
            zwischen.unlink(missing_ok=True)
        raise


def ersetzen(quelle: Path, ziel: Path) -> None:
    """`os.replace` mit kurzen Wiederholversuchen, solange Windows "Zugriff verweigert" meldet:
    Python oeffnet Dateien ohne FILE_SHARE_DELETE, schon ein Lesen im Nachbar-Thread oder ein
    Virenscanner blockiert das Ersetzen. Bleibt die Datei gesperrt, geht der Fehler weiter.
    """
    cfg = None
    versuch = 1
    while True:
        try:
            os.replace(quelle, ziel)
            return
        except PermissionError:
            cfg = cfg or konfig_datei("app.json")["dateien"]
            if versuch >= cfg["ersetzen_versuche"]:
                raise
            versuch += 1
            time.sleep(cfg["ersetzen_warten_s"])

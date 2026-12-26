"""Schema-Migration fuer SQLite ueber `PRAGMA user_version`, gemeinsam fuer Client und Server.

Vor jeder Aenderung entsteht eine Sicherung per `Connection.backup()`. Eine Datenbank, die neuer
ist als der Code, wird verweigert statt veraendert, damit ein Rueckschritt auf eine alte
Programmversion nie Daten zerstoert. Schritte duerfen kein `executescript` nutzen: es beendet die
Transaktion, in der die Version steigt.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Sequence
from pathlib import Path

Schritt = Callable[[sqlite3.Connection], None]


class DatenbankZuNeu(Exception):
    """Die Datenbank wurde von einer neueren Programmversion angelegt."""


def version(verbindung: sqlite3.Connection) -> int:
    """Aktuelle `user_version` der Datenbank."""
    return verbindung.execute("PRAGMA user_version").fetchone()[0]


def migrieren(
    verbindung: sqlite3.Connection,
    schritte: Sequence[Schritt],
    sicherung_pfad: str | Path | None = None,
) -> int:
    """Fuehrt fehlende Schritte aus (`schritte[i]` hebt von Version i auf i+1) und gibt die neue
    Version zurueck. Jeder Schritt hat eine eigene Transaktion; Sicherung nur, wenn etwas zu tun
    ist und die Datenbank nicht neu ist.
    """
    aktuell = version(verbindung)
    ziel = len(schritte)
    if aktuell > ziel:
        raise DatenbankZuNeu(
            f"Datenbank hat Version {aktuell}, dieses Programm kennt nur Version {ziel}. "
            "Bitte das Programm aktualisieren."
        )
    if aktuell == ziel:
        return aktuell
    if aktuell > 0 and sicherung_pfad is not None:
        _sichern(verbindung, Path(sicherung_pfad))
    for nummer in range(aktuell, ziel):
        verbindung.execute("BEGIN")
        try:
            schritte[nummer](verbindung)
            if not verbindung.in_transaction:
                raise RuntimeError(
                    f"Migrationsschritt {nummer} hat die Transaktion beendet (executescript?)"
                )
            # PRAGMA user_version nimmt keine Parameter; nummer ist hier immer eine Ganzzahl.
            verbindung.execute(f"PRAGMA user_version = {nummer + 1}")
        except BaseException:
            # Nur zurueckrollen, wenn noch eine Transaktion offen ist; sonst verdeckt der
            # Rollback-Fehler die eigentliche Ursache.
            if verbindung.in_transaction:
                verbindung.execute("ROLLBACK")
            raise
        verbindung.execute("COMMIT")
    return ziel


def _sichern(verbindung: sqlite3.Connection, ziel: Path) -> None:
    """Kopiert die Datenbank vor der Migration in eine eigene Datei."""
    ziel.parent.mkdir(parents=True, exist_ok=True)
    kopie = sqlite3.connect(ziel)
    try:
        verbindung.backup(kopie)
    finally:
        kopie.close()

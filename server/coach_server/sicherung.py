"""Sicherung der Datenbank: konsistente Kopie im laufenden Betrieb, alte Kopien loeschen.

`python -m coach_server.sicherung` legt `coach-<UTC-Zeit>.db.age` in `sicherung/` an (SQLCipher,
zusaetzlich age). Kopien aelter als `sicherung.tage` und Klartext-Reste werden geloescht.
Zurueckspielen: `age -d -i <privat> coach-....db.age > coach.db` in den Datenordner, Server
starten.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from coach_server.konfig import konfig_laden
from coach_server.verschluesselung import klartext_kopien_loeschen, kopie_verpacken, oeffnen

MUSTER = "coach-*.db*"


def sichern(
    datenbank: Path,
    ordner: Path,
    tage: int,
    jetzt: datetime | None = None,
    schluessel: str | None = None,
    empfaenger: str | None = None,
) -> Path:
    """Kopiert `datenbank` nach `ordner`, prueft und verschluesselt die Kopie und loescht Kopien
    (auch Migrationskopien) aelter als `tage`."""
    jetzt = jetzt or datetime.now(UTC)
    ordner.mkdir(parents=True, exist_ok=True)
    ziel = ordner / f"coach-{jetzt:%Y%m%d-%H%M%S}.db"
    # Nur lesend oeffnen: eine fehlende Datenbank soll ein Fehler sein, keine leere Sicherung.
    quelle = oeffnen(f"{datenbank.resolve().as_uri()}?mode=ro", schluessel, uri=True)
    try:
        ergebnis = kopie_verpacken(quelle, ziel, schluessel, empfaenger)
    finally:
        quelle.close()
    klartext_kopien_loeschen(datenbank, schluessel, ordner)
    grenze = jetzt - timedelta(days=tage)
    # Migrationskopien enthalten dieselben Personendaten: gleiche Frist wie die Sicherungen.
    alte = [*ordner.glob(MUSTER), *datenbank.parent.glob(f"{datenbank.stem}.*.bak*")]
    for alt in alte:
        if alt != ergebnis and datetime.fromtimestamp(alt.stat().st_mtime, UTC) < grenze:
            alt.unlink()
    return ergebnis


def main() -> int:
    """Sichert die Datenbank des Servers mit dessen Konfiguration (Umgebung und `betrieb.json`)."""
    konfig = konfig_laden()
    werte = konfig.betrieb["sicherung"]
    ziel = sichern(
        konfig.datenbank,
        konfig.datenbank.parent / werte["ordner"],
        werte["tage"],
        schluessel=konfig.datenbank_schluessel,
        empfaenger=konfig.sicherung_empfaenger,
    )
    print(f"Sicherung: {ziel.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

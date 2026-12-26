"""Ruhende Verschluesselung: SQLCipher und age.

Die Datenbank liegt mit SQLCipher verschluesselt (`DATENBANK_SCHLUESSEL`, 64 Hexzeichen, nie im
Repository oder in der Sicherung). Der Schluessel wird roh uebergeben, das spart die Ableitung
bei jeder kurzen Verbindung. Ohne Schluessel (nur lokal) bleibt es bei sqlite3. Sicherungen
werden zusaetzlich mit age verschluesselt.
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
from pathlib import Path

SCHLUESSEL_MUSTER = re.compile(r"[0-9a-f]{64}")
EMPFAENGER_MUSTER = re.compile(r"age1[0-9a-z]{58}")
KLARTEXT_KOPF = b"SQLite format 3\x00"
log = logging.getLogger("coach_server")


class SchluesselFehler(ValueError):
    """Schluessel oder Empfaenger haben nicht die erwartete Form."""


def schluessel_pruefen(schluessel: str | None) -> str | None:
    """Gibt den Schluessel zurueck, wenn er 64 Hexzeichen (klein) hat; None bleibt None."""
    if schluessel is None:
        return None
    if not SCHLUESSEL_MUSTER.fullmatch(schluessel):
        raise SchluesselFehler("DATENBANK_SCHLUESSEL muss 64 Hexzeichen (0-9, a-f) haben")
    return schluessel


def empfaenger_pruefen(empfaenger: str | None) -> str | None:
    """Gibt den age-Empfaenger zurueck, wenn er die Form `age1...` hat; None bleibt None."""
    if empfaenger is None:
        return None
    if not EMPFAENGER_MUSTER.fullmatch(empfaenger):
        raise SchluesselFehler("SICHERUNG_EMPFAENGER muss ein oeffentlicher age-Schluessel sein")
    return empfaenger


def oeffnen(pfad: str | Path, schluessel: str | None, **optionen) -> sqlite3.Connection:
    """Oeffnet eine Verbindung, mit Schluessel ueber SQLCipher. Der Schluessel steht im SQL-Text,
    weil PRAGMA keine Parameter nimmt; er ist vorher auf 64 Hexzeichen geprueft.
    """
    if schluessel is None:
        return sqlite3.connect(pfad, **optionen)
    from sqlcipher3 import dbapi2

    verbindung = dbapi2.connect(str(pfad), **optionen)
    verbindung.execute(f"PRAGMA key = \"x'{schluessel_pruefen(schluessel)}'\"")  # nosemgrep
    return verbindung


def zeilen_fabrik(schluessel: str | None):
    """Die Row-Klasse passend zur Bibliothek (sqlite3.Row oder die von SQLCipher)."""
    if schluessel is None:
        return sqlite3.Row
    from sqlcipher3 import dbapi2

    return dbapi2.Row


def ist_klartext(pfad: Path) -> bool:
    """True, wenn die Datei eine unverschluesselte SQLite-Datenbank ist."""
    if not pfad.is_file():
        return False
    with pfad.open("rb") as datei:
        return datei.read(len(KLARTEXT_KOPF)) == KLARTEXT_KOPF


def age_schreiben(daten: bytes, ziel: Path, empfaenger: str) -> Path:
    """Schreibt `daten` mit age fuer `empfaenger` verschluesselt nach `ziel` (Rechte 600)."""
    import pyrage
    from pyrage import x25519

    geheim = pyrage.encrypt(daten, [x25519.Recipient.from_str(empfaenger_pruefen(empfaenger))])
    zwischen = ziel.with_name(ziel.name + ".tmp")
    zwischen.write_bytes(geheim)
    zwischen.chmod(0o600)
    os.replace(zwischen, ziel)
    return ziel


def kopieren(quelle: sqlite3.Connection, ziel: Path, schluessel: str | None) -> None:
    """Konsistente Kopie per Backup-Schnittstelle, mit demselben Schluessel wie die Quelle."""
    kopie = oeffnen(ziel, schluessel)
    try:
        quelle.backup(kopie)
    finally:
        kopie.close()


def kopie_verpacken(quelle: sqlite3.Connection, ziel: Path, schluessel, empfaenger) -> Path:
    """Gepruefte Kopie der Datenbank nach `ziel`, mit Empfaenger zusaetzlich als age. Die
    Zwischendatei wird danach geloescht, eine beschaedigte Kopie nie verpackt.
    """
    kopieren(quelle, ziel, schluessel)
    probe = oeffnen(ziel, schluessel)
    try:
        ergebnis = probe.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        probe.close()
    if ergebnis != "ok":
        ziel.unlink()
        raise RuntimeError(f"Kopie beschaedigt: {ergebnis}")
    if empfaenger is None:
        return ziel
    verpackt = age_schreiben(ziel.read_bytes(), ziel.with_name(ziel.name + ".age"), empfaenger)
    ziel.unlink()
    return verpackt


def umschluesseln(pfad: Path, schluessel: str, empfaenger: str | None) -> Path | None:
    """Verschluesselt eine unverschluesselte Datenbank an Ort und Stelle. Vorher entsteht eine
    Klartext-Kopie nur als age-Datei, damit der alte Stand zurueckkommt; bricht etwas ab, bleibt
    die alte Datei.
    """
    alt = sqlite3.connect(pfad)
    try:
        # Was noch im Write-Ahead-Log steht, gehoert in die Datei, bevor sie gelesen wird.
        alt.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        version = alt.execute("PRAGMA user_version").fetchone()[0]
    finally:
        alt.close()
    kopie = None
    if empfaenger is not None:
        kopie = age_schreiben(
            pfad.read_bytes(), pfad.with_name(f"{pfad.stem}.klartext.bak.age"), empfaenger
        )
    neu = pfad.with_name(pfad.name + ".neu")
    neu.unlink(missing_ok=True)
    from sqlcipher3 import dbapi2

    quelle = dbapi2.connect(str(pfad))
    try:
        # ATTACH nimmt den Schluessel als Text; er ist auf 64 Hexzeichen geprueft.
        quelle.execute(  # nosemgrep
            f"ATTACH DATABASE ? AS neu KEY \"x'{schluessel_pruefen(schluessel)}'\"", (str(neu),)
        )
        quelle.execute("SELECT sqlcipher_export('neu')")
        # PRAGMA nimmt keine Parameter; die Version ist eine Zahl.
        quelle.execute(f"PRAGMA neu.user_version = {int(version)}")  # nosemgrep
        quelle.execute("DETACH DATABASE neu")
    finally:
        quelle.close()
    probe = oeffnen(neu, schluessel)
    try:
        if probe.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("Verschluesselte Kopie ist beschaedigt")
    finally:
        probe.close()
    for rest in (pfad.with_name(pfad.name + "-wal"), pfad.with_name(pfad.name + "-shm")):
        rest.unlink(missing_ok=True)
    os.replace(neu, pfad)
    return kopie


def klartext_kopien_loeschen(
    datenbank: Path, schluessel: str | None, ordner: Path | None
) -> list[str]:
    """Loescht Klartext-Kopien der Datenbank, nur wenn Schluessel, verschluesselte Datenbank und die
    age-Kopie des Klartexts (der Rueckweg) vorhanden sind. Klartext erkennt man am SQLite-Kopf;
    `-wal`-, `-shm`- und `-journal`-Reste gehen mit.
    """
    if schluessel is None or ist_klartext(datenbank):
        return []
    if not datenbank.with_name(f"{datenbank.stem}.klartext.bak.age").is_file():
        return []
    probe = oeffnen(datenbank, schluessel)
    try:
        if probe.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            return []
    except Exception:
        return []
    finally:
        probe.close()
    kandidaten = list(datenbank.parent.glob(f"{datenbank.stem}.*.bak"))
    if ordner is not None:
        kandidaten += ordner.glob("coach-*.db")
    geloescht = []
    for kopie in kandidaten:
        if not ist_klartext(kopie):
            continue
        for rest in ("", "-wal", "-shm", "-journal"):
            kopie.with_name(kopie.name + rest).unlink(missing_ok=True)
        geloescht.append(kopie.name)
        log.info("Klartext-Kopie geloescht: %s", kopie.name)
    if geloescht:
        log.info("Klartext-Kopien geloescht: %d", len(geloescht))
    return geloescht

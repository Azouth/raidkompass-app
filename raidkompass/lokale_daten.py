"""Lokale Daten loeschen. Geloescht wird erst beim naechsten Start, weil laufende Teile Dateien
offen halten und Windows offene Dateien nicht loescht; die App legt nur einen Merker an. Haelt
ein anderes Programm eine Datei fest, bleiben Datei und Merker, und der naechste Start versucht
es erneut.

Aufruf von Hand: `python -m raidkompass.lokale_daten <datenordner>` (loescht sofort).
"""

from __future__ import annotations

import contextlib
import shutil
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path

from raidkompass import arcdps_einrichten, lead_plan

MERKER = "loeschen.angefordert"
# Plan des Leads; plan_datei nimmt den Namen von hier, der Name der Kopien kommt aus der Konfig.
PLAN_DATEI = "lead_plan.json"


def plan_muster(name: str) -> tuple[str, ...]:
    """Muster einer Plan-Datei samt Zwischendateien, Beiseitegelegtem und voriger Fassung
    (`plan_datei.vorher_pfad`)."""
    stamm = Path(name).stem
    return (name, f"{name}.*", f"{stamm}.defekt-*", f"{stamm}.vorher.json")


# Dateimuster im Datenordner, die "lokale Daten" sind.
DATEIEN = (
    "coach.db",
    "coach.db-wal",
    "coach.db-shm",
    "coach.v*.bak",
    "coach.defekt-*",
    "ereignisse.jsonl",
    "ereignisse.jsonl.*",
    "ereignisse.tmp",  # Zwischendatei bis Version 0.0.10, kann irgendwann entfallen
    "einstellungen.json",
    "einstellungen.json.*",
    "einstellungen.v*.bak",
    "einstellungen.defekt-*",
    *plan_muster(PLAN_DATEI),
    # Vom Lead uebernommene Plaene (app/plan_datei.py UEBERNOMMEN).
    *plan_muster(lead_plan.regeln()["uebernommen_datei"]),
)
DATENBANK = "coach.db"
# Begleitdateien von SQLite im WAL-Modus; sie gehoeren zur alten Datei und wandern mit ihr.
DATENBANK_BEGLEITER = ("-wal", "-shm")
# Lade- und Sicherungsordner der arcdps-Einrichtung; arcdps selbst bleibt im Spiel.
ORDNER = ("cache", arcdps_einrichten.WURZEL, "logs")


def anfordern(ordner: str | Path) -> None:
    """Legt den Merker an; geloescht wird beim naechsten Start."""
    pfad = Path(ordner)
    pfad.mkdir(parents=True, exist_ok=True)
    (pfad / MERKER).write_text("1", encoding="utf8")


def angefordert(ordner: str | Path) -> bool:
    """Liegt ein Merker vor?"""
    return (Path(ordner) / MERKER).is_file()


def loeschen(ordner: str | Path, keyring_dienst: str | None = None) -> tuple[list[str], list[str]]:
    """Loescht alle lokalen Daten; gibt (geloescht, fehlgeschlagen) als Namen zurueck.

    Mit `keyring_dienst` auch den GW2-API-Schluessel (Name `gw2_schluessel` in der Rueckgabe).
    Der Merker geht nur weg, wenn alles geloescht ist.
    """
    pfad = Path(ordner)
    weg, fehler = [], []
    if keyring_dienst:
        from raidkompass import tresor

        try:
            # Sonst bliebe eine alte Kopie aus einer aelteren Version verdeckt liegen und kaeme
            # spaeter wieder.
            tresor.altlasten_entfernen(keyring_dienst)
            tresor.loeschen(keyring_dienst, tresor.GW2_NAME)
            weg.append("gw2_schluessel")
        except Exception:  # noqa: BLE001 - kaputter Anmeldespeicher: naechster Start versucht es
            fehler.append("gw2_schluessel")
    ziele = [d for m in DATEIEN for d in pfad.glob(m) if d.is_file()]
    ziele += [pfad / n for n in ORDNER if (pfad / n).is_dir()]
    for ziel in ziele:
        try:
            shutil.rmtree(ziel) if ziel.is_dir() else ziel.unlink()
            weg.append(ziel.name)
        except OSError:
            fehler.append(ziel.name)
    if not fehler:
        (pfad / MERKER).unlink(missing_ok=True)
    return weg, fehler


def wenn_angefordert(
    ordner: str | Path, keyring_dienst: str | None = None
) -> tuple[list[str], list[str]]:
    """Loescht, wenn der Merker liegt; sonst passiert nichts."""
    return loeschen(ordner, keyring_dienst) if angefordert(ordner) else ([], [])


def beiseitelegen(pfad: Path, begleiter: tuple[str, ...] = ()) -> Path:
    """Benennt `pfad` in `<name>.defekt-<zeit><endung>` um, samt Begleitdateien (`<pfad><anhang>`).

    Gibt den neuen Pfad zurueck. Vorhandene Namen bekommen eine Nummer, nichts wird ueberschrieben.
    """
    stempel = datetime.now().strftime("%Y%m%d-%H%M%S")
    ziel = pfad.with_name(f"{pfad.stem}.defekt-{stempel}{pfad.suffix}")
    nummer = 1
    while ziel.exists():
        nummer += 1
        ziel = pfad.with_name(f"{pfad.stem}.defekt-{stempel}-{nummer}{pfad.suffix}")
    # Begleitdateien zuerst: scheitert eine (gesperrt), bleibt alles beisammen, der naechste Start
    # versucht es erneut. Andersherum laege ein altes WAL neben einer neuen, leeren Datenbank.
    for anhang in begleiter:
        teil = pfad.with_name(pfad.name + anhang)
        if teil.exists():
            teil.replace(ziel.with_name(ziel.name + anhang))
    pfad.replace(ziel)
    return ziel


def datenbank_lesbar(pfad: Path) -> bool:
    """Ob `pfad` eine unbeschaedigte SQLite-Datenbank ist (fehlende Datei gilt als lesbar).
    Gesperrte oder nicht oeffnenbare Dateien sind kein Schaden: der Fehler geht weiter, statt
    eine heile Datenbank beiseitezulegen.
    """
    if not pfad.is_file():
        return True
    verbindung = sqlite3.connect(pfad)
    try:
        return verbindung.execute("PRAGMA quick_check(1)").fetchone()[0] == "ok"
    except sqlite3.OperationalError:
        raise
    except sqlite3.DatabaseError:
        return False
    finally:
        verbindung.close()


def beschaedigte_beiseitelegen(ordner: str | Path) -> list[str]:
    """Legt eine beschaedigte Datenbank oder Einstellungsdatei beiseite; gibt die Arten zurueck.

    Arten: "datenbank", "einstellungen". Laeuft beim Start, bevor etwas die Dateien oeffnet.
    """
    from raidkompass import einstellungen

    pfad = Path(ordner)
    arten = []
    if not datenbank_lesbar(pfad / DATENBANK):
        beiseitelegen(pfad / DATENBANK, DATENBANK_BEGLEITER)
        arten.append("datenbank")
    datei = pfad / einstellungen.DATEINAME
    if datei.is_file() and not einstellungen.lesbar(datei):
        beiseitelegen(datei)
        arten.append("einstellungen")
    return arten


def deinstallieren(daten_ordner: str | Path, keyring_dienst: str) -> None:
    """Loescht alle Spuren der App auf diesem PC: Anmeldung, GW2-API-Schluessel, Datenordner.
    Velopack ruft das nur bei der Deinstallation; die Anmeldung zuerst, falls das Zeitlimit
    greift. Sie darf nie scheitern.
    """
    from raidkompass import tresor

    with contextlib.suppress(Exception):  # ein kaputter Anmeldespeicher haelt sie nicht auf
        tresor.altlasten_entfernen(keyring_dienst)
    for name in (tresor.TOKEN_NAME, tresor.GW2_NAME):
        try:
            tresor.loeschen(keyring_dienst, name)
        except Exception:  # noqa: BLE001 - ein kaputter Anmeldespeicher haelt sie nicht auf
            pass
    for versuch in range(2):
        shutil.rmtree(daten_ordner, ignore_errors=True)
        if not Path(daten_ordner).exists():
            return
        if versuch == 0:
            time.sleep(1)


def main(argv: list[str] | None = None) -> int:
    """Kommandozeile: loescht die lokalen Daten im angegebenen Ordner sofort."""
    argumente = sys.argv[1:] if argv is None else argv
    if len(argumente) != 1:
        print("Aufruf: python -m raidkompass.lokale_daten <datenordner>", file=sys.stderr)
        return 2
    from raidkompass import konfig  # noqa: PLC0415 - nur fuer den Aufruf von Hand

    weg, fehler = loeschen(argumente[0], konfig.laden().keyring_dienst)
    print("Geloescht:", ", ".join(weg) or "nichts")
    if fehler:
        print("Nicht geloescht (Datei in Benutzung):", ", ".join(fehler), file=sys.stderr)
    return 1 if fehler else 0


if __name__ == "__main__":
    sys.exit(main())

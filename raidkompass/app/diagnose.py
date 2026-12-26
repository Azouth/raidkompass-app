"""Diagnose fuer den Support. `erstellen` sammelt Version, Einrichtungs-Codes und das Protokollende
und bereinigt sie: Pfade, Benutzername, Accountnamen, Discord-IDs, E-Mail- und IP-Adressen werden
Platzhalter. Die App zeigt den Text nur als Vorschau, speichert ihn auf Klick und verschickt ihn
nie. `GW2COACH_DESKTOP` ersetzt den Desktop (Tests).
"""

from __future__ import annotations

import ctypes
import getpass
import os
import platform
import re
from datetime import UTC, datetime
from pathlib import Path

from raidkompass.konfig import konfig_datei
from raidkompass.version import VERSION

DATEINAME = "Raidkompass-Diagnose.txt"
# Reihenfolge zaehlt: erst Benutzerordner (auch mit Leerzeichen im Namen), dann andere Pfade,
# dann was in Pfaden nicht mehr vorkommt.
MUSTER = (
    (re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+[^\\/\r\n]+", re.IGNORECASE), "<Benutzerordner>"),
    # Bis Zeilenende oder Anfuehrungszeichen: Ordnernamen haben auch Leerzeichen ("Max Mustermann").
    (re.compile(r"(?:[A-Za-z]:|\\\\[^\\/\s]+)[\\/][^\r\n\"'<>|]*"), "<Pfad>"),
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "<E-Mail>"),
    (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"), "<IP>"),
    (re.compile(r"\b(?:[0-9A-Fa-f]{0,4}:){3,7}[0-9A-Fa-f]{0,4}\b"), "<IP>"),
    (re.compile(r"\b[^\W\d_]\w*(?: \w+)?\.\d{4}\b"), "<Account>"),
    (re.compile(r"\b\d{17,20}\b"), "<Nummer>"),
)


def _bekannte() -> list[tuple[str, str]]:
    """Ordner und Name dieses PCs, die woertlich ersetzt werden (laengste zuerst)."""
    werte = [(str(Path.home()), "<Benutzerordner>")]
    for name in ("APPDATA", "LOCALAPPDATA", "USERPROFILE"):
        if os.environ.get(name):
            werte.append((os.environ[name], "<Benutzerordner>"))
    try:
        werte.append((getpass.getuser(), "<Name>"))
    except (OSError, KeyError):
        pass
    return sorted({w for w in werte if len(w[0]) >= 3}, key=lambda w: -len(w[0]))


def bereinigen(text: str, bekannte: list[tuple[str, str]] | None = None) -> str:
    """Ersetzt alles Persoenliche im Text durch Platzhalter (siehe Modulbeschreibung)."""
    for wert, platzhalter in _bekannte() if bekannte is None else bekannte:
        text = re.sub(re.escape(wert), platzhalter, text, flags=re.IGNORECASE)
    for muster, platzhalter in MUSTER:
        text = muster.sub(platzhalter, text)
    return text


def _protokoll(daten_ordner: Path, zeilen: int) -> list[str]:
    """Die letzten `zeilen` Zeilen von app.log (aelteste Datei zuerst)."""
    logs = Path(daten_ordner) / "logs"
    dateien = sorted(logs.glob("app.log.*"), key=lambda p: p.name, reverse=True)
    alle: list[str] = []
    for datei in [*dateien, logs / "app.log"]:
        if datei.is_file():
            alle += datei.read_text(encoding="utf8", errors="replace").splitlines()
    return alle[-zeilen:]


def erstellen(daten_ordner: Path, einrichtung: dict | None = None) -> str:
    """Der bereinigte Diagnosetext; liest nur lokale Dateien, ruft nie den Server."""
    cfg = konfig_datei("app.json")["diagnose"]
    einrichtung = einrichtung or {}
    codes = [
        f"{p.get('stufe')}: {p.get('code')}"
        for p in einrichtung.get("punkte") or []
        if isinstance(p, dict) and p.get("stufe") in ("rot", "gelb")
    ]
    teile = [
        "Raidkompass-Diagnose",
        f"Erstellt: {datetime.now(UTC):%Y-%m-%d %H:%M} UTC",
        f"App-Version: {VERSION}",
        f"Windows: {platform.platform()}",
        f"Einrichtung: {einrichtung.get('ampel') or 'unbekannt'}",
        *(f"  {c}" for c in codes),
        "",
        f"Protokoll (letzte {cfg['zeilen_max']} Zeilen):",
        *_protokoll(daten_ordner, cfg["zeilen_max"]),
    ]
    return bereinigen("\n".join(teile) + "\n")


def desktop() -> Path:
    """Der Desktop des Benutzers (auch wenn OneDrive ihn verschoben hat)."""
    if os.environ.get("GW2COACH_DESKTOP"):
        return Path(os.environ["GW2COACH_DESKTOP"])
    puffer = ctypes.create_unicode_buffer(260)
    ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, puffer)  # CSIDL_DESKTOPDIRECTORY
    return Path(puffer.value) if puffer.value else Path.home() / "Desktop"


def auf_desktop(daten_ordner: Path) -> Path:
    """Legt die Diagnose nach einem Startfehler auf den Desktop; gibt den Pfad zurueck."""
    ziel = desktop() / DATEINAME
    ziel.write_text(erstellen(daten_ordner), encoding="utf-8")
    return ziel

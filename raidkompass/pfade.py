"""Wurzel und Ordner des Raidkompass an einer Stelle.

Drei Fragen werden nur hier beantwortet, damit Start, Konfig, EI-Suche und Bauwerkzeuge sie
nicht je selbst aus Dateipfaden zusammensetzen: wo liegt das Paket, wo die Wurzel des Projekts
(Entwicklung) bzw. des Exe-Inhalts (`_MEIPASS`), und wo liegen die lokalen Werkzeuge.
"""

from __future__ import annotations

import sys
from pathlib import Path

# In der Exe liegt diese Datei unter _MEIPASS/<Paketname>; die mitgelieferten Ordner (app/web,
# konfig) liegen dort daneben, also stimmt der Pfad in Entwicklung und Exe gleich.
PAKET = Path(__file__).resolve().parent


def ist_exe() -> bool:
    """True, wenn der Code aus einer PyInstaller-Exe laeuft."""
    return hasattr(sys, "_MEIPASS")


def projekt_wurzel() -> Path:
    """Ordner mit `pyproject.toml` ueber dem Paket (nur in der Entwicklung sinnvoll)."""
    for ordner in PAKET.parents:
        if (ordner / "pyproject.toml").is_file():
            return ordner
    raise FileNotFoundError(f"Keine pyproject.toml ueber {PAKET}")


def exe_inhalt() -> Path:
    """Inhalt der Exe (`_MEIPASS`); dort liegt der mitgelieferte Ordner `ei/`."""
    return Path(sys._MEIPASS)


def werkzeuge_ordner() -> Path:
    """Lokale, nicht versionierte Werkzeuge (portables .NET, vpk, EI-Build)."""
    return projekt_wurzel() / ".werkzeuge"


def ereignis_schema() -> Path:
    """Das Ereignis-Schema des Servers; die Exe bekommt dieselbe Datei in `konfig/` mit."""
    if ist_exe():
        return PAKET / "konfig" / "ereignisse.json"
    return projekt_wurzel() / "server" / "coach_server" / "schema" / "ereignisse.json"

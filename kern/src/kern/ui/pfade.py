"""Pfade zu den Dateien von kern und zu mitgelieferten Dateien einer App. kern kennt nur seine
eigenen Ordner; die App reicht ihren mitgelieferten Ordner an `datei_finden` weiter. So
funktioniert es unter Python, aus einer Installation und in einer PyInstaller-Exe.
"""

from __future__ import annotations

from pathlib import Path


def web_ordner() -> Path:
    """Ordner `web/` von kern (theme.css, shell.js, Vorlage-Seiten). In einer PyInstaller-Exe liegt
    er unter `_MEIPASS/kern/ui/web`; der Pfad relativ zur Datei stimmt in beiden Faellen.
    """
    return Path(__file__).resolve().parent / "web"


def datei_finden(
    pfad: str | Path, arbeitsordner: str | Path, mitgeliefert: str | Path | None = None
) -> Path:
    """Sucht erst im Arbeitsordner, dann im mitgelieferten Ordner der App, damit eigene Dateien die
    mitgelieferten ersetzen. Existiert nichts, kommt der Pfad im Arbeitsordner zurueck, damit die
    Fehlermeldung ihn nennt.
    """
    pfad = Path(pfad)
    if pfad.is_absolute():
        return pfad
    eigene = Path(arbeitsordner) / pfad
    kandidaten = [eigene] + ([Path(mitgeliefert) / pfad] if mitgeliefert else [])
    for kandidat in kandidaten:
        if kandidat.exists():
            return kandidat
    return eigene

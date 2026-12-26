"""Baut Apps als Windows-Exe mit PyInstaller. Der Ordner-Modus (onedir) startet schneller als eine
einzelne Datei. Den Web-Ordner von kern (theme.css, shell.js) fuegt `bauen` selbst hinzu, damit
keine App wissen muss, wo kern installiert ist.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path

import PyInstaller.__main__

from kern.ui.pfade import web_ordner

TRENNER = os.pathsep  # Windows ";", sonst ":"


def bauen(
    name: str,
    einstieg: str,
    daten: Sequence[tuple[str, str]],
    wurzel: str | Path,
    versteckte_imports: Sequence[str] = (),
    ausgabe: str | Path | None = None,
    spec_ordner: str | Path | None = None,
    symbol: str | Path | None = None,
    excludes: Sequence[str] = (),
) -> Path:
    """Baut `name` als onedir-Exe ohne Konsole und gibt den Ordner der Exe zurueck. `wurzel` steht
    im Suchpfad, weil Apps ihre Module mit absoluten Importen laden; `excludes` sind Module, die
    PyInstaller nicht mitnehmen soll.
    """
    wurzel = Path(wurzel)
    ausgabe = Path(ausgabe) if ausgabe else wurzel / "dist"
    argumente = [
        str(einstieg),
        f"--name={name}",
        "--noconsole",
        "--noconfirm",
        "--clean",
        f"--paths={wurzel}",
        f"--distpath={ausgabe}",
    ]
    if spec_ordner:
        argumente.append(f"--specpath={spec_ordner}")
        argumente.append(f"--workpath={Path(spec_ordner) / 'work'}")
    if symbol:
        argumente.append(f"--icon={symbol}")
    alle_daten = [(str(web_ordner()), "kern/ui/web"), *daten]
    argumente += [f"--add-data={quelle}{TRENNER}{ziel}" for quelle, ziel in alle_daten]
    argumente += [f"--hidden-import={modul}" for modul in versteckte_imports]
    argumente += [f"--exclude-module={modul}" for modul in excludes]
    PyInstaller.__main__.run(argumente)
    return ausgabe / name

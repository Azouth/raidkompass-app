"""Baut Elite Insights (EI) aus dem MIT-lizenzierten Quelltext zu einer eigenstaendigen Exe.

Aufruf: `python -m raidkompass.werkzeuge.ei_bauen [--neu]`

Selbst gebaut, weil die fertigen Downloads ein installiertes .NET 10 brauchen; der eigene Build
laeuft ohne Installation und Adminrechte. Die Lizenz liegt daneben (`LICENSE-EI.txt`, MIT
verlangt den Hinweis). Der Klon braucht `core.longpaths=true`.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from kern.windows import ohne_fenster

from raidkompass.ei import EI_EXE
from raidkompass.konfig import konfig_datei
from raidkompass.pfade import werkzeuge_ordner

WERKZEUGE = werkzeuge_ordner()
PROJEKT = r"GW2EI.Executables\GW2EI.Applications\GW2EIParserCLI"


def klon_befehl(repository: str, tag: str, ziel: Path) -> list[str]:
    """`git clone` des Tags, flach und mit langen Pfaden."""
    return [
        "git",
        "clone",
        "-c",
        "core.longpaths=true",
        "--depth",
        "1",
        "--branch",
        tag,
        repository,
        str(ziel),
    ]


def publish_befehl(dotnet: Path, ziel: Path) -> list[str]:
    """`dotnet publish` als eigenstaendiges Windows-Programm."""
    return [
        str(dotnet),
        "publish",
        PROJEKT,
        "-c",
        "Release",
        "-r",
        "win-x64",
        "--self-contained",
        "-o",
        str(ziel),
    ]


def _lauf(befehl: list[str], ordner: Path | None = None, **zusatz) -> None:
    """Fuehrt einen Befehl unsichtbar aus und bricht mit seiner Ausgabe ab, wenn er scheitert."""
    ergebnis = subprocess.run(
        befehl,
        cwd=ordner,
        creationflags=ohne_fenster(False),
        capture_output=True,
        text=True,
        encoding="utf8",
        errors="replace",
        **zusatz,
    )
    if ergebnis.returncode != 0:
        ausgabe = f"{ergebnis.stdout[-1500:]}\n{ergebnis.stderr[-1500:]}"
        raise SystemExit(f"Fehlgeschlagen: {' '.join(befehl[:3])}\n{ausgabe}")


def bauen(neu: bool = False) -> Path:
    """Baut EI nach `.werkzeuge/ei/<version>/` und gibt den Pfad der Exe zurueck."""
    app, bau = konfig_datei("app.json"), konfig_datei("bau.json")
    ziel = WERKZEUGE / "ei" / app["ei_version"]
    exe = ziel / EI_EXE
    if exe.exists() and not neu:
        print(f"EI {app['ei_version']} ist schon gebaut: {exe}")
        return exe
    dotnet = WERKZEUGE / "dotnet10" / "dotnet.exe"
    if not dotnet.exists():
        raise SystemExit(
            f"Portables .NET fehlt: {dotnet} (Skript .werkzeuge/dl/dotnet-install.ps1)"
        )
    umgebung = {**os.environ, "DOTNET_CLI_TELEMETRY_OPTOUT": "1", "DOTNET_NOLOGO": "1"}
    with tempfile.TemporaryDirectory(prefix="ei_quelle_") as temp:
        quelle = Path(temp) / "quelle"
        _lauf(klon_befehl(bau["ei_repository"], bau["ei_tag"], quelle))
        if ziel.exists():
            shutil.rmtree(ziel)
        _lauf(publish_befehl(dotnet, ziel), quelle, env=umgebung)
        shutil.copy2(quelle / "LICENSE", ziel / "LICENSE-EI.txt")
    if not exe.exists():
        raise SystemExit(f"Build ohne {EI_EXE}: {ziel}")
    pruefsumme = hashlib.sha256(exe.read_bytes()).hexdigest()
    (ziel / "ei.sha256").write_text(pruefsumme + "\n", encoding="utf8")
    print(f"EI {app['ei_version']} gebaut: {exe}\nSHA-256 {pruefsumme}")
    return exe


def main(argv: list[str] | None = None) -> int:
    """Kommandozeile."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--neu", action="store_true", help="auch bauen, wenn schon vorhanden")
    argumente = parser.parse_args(argv)
    bauen(argumente.neu)
    return 0


if __name__ == "__main__":
    sys.exit(main())

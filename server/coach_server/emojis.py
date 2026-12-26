"""`python -m coach_server.emojis`: eigene App-Emojis zeichnen und bei Discord hochladen. Keine
ArenaNet-Symbole.

python -m coach_server.emojis zeichnen <ordner>   # PNGs zum Ansehen, ohne Netz python -m
coach_server.emojis hochladen [--ersetzen]

`hochladen` laeuft einmal im Server-Container, laedt fehlende Emojis hoch und schreibt Name -> ID
nach `emojis.json`. Bei 429 einmal warten, sonst Abbruch.
"""

from __future__ import annotations

import argparse
import base64
import json
import logging
import re
import sys
import time
from pathlib import Path

import httpx

log = logging.getLogger("coach_server")
DATEINAME = "emojis.json"
NAME_MUSTER = re.compile(r"rk_[a-z]{2,10}")
NUMMER_MUSTER = re.compile(r"[0-9]{15,25}")
API = "https://discord.com/api/v10"


def zeichnen() -> dict[str, bytes]:
    """Alle Emojis als PNG 128 x 128 (Name -> Bild)."""
    from coach_server import glas_bild

    return {name: glas_bild.rendern(svg, 1) for name, svg in glas_bild.emoji_svgs().items()}


def emojis_laden(ordner: Path) -> dict[str, str]:
    """Name -> Emoji-ID aus `emojis.json`; leer ohne Datei oder bei unpassendem Inhalt."""
    pfad = ordner / DATEINAME
    try:
        roh = json.loads(pfad.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(roh, dict):
        return {}
    return {
        str(n): str(i)
        for n, i in roh.items()
        if NAME_MUSTER.fullmatch(str(n)) and NUMMER_MUSTER.fullmatch(str(i))
    }


def _anfrage(client: httpx.Client, methode: str, pfad: str, **kwargs) -> httpx.Response:
    """Ein Aufruf; bei 429 einmal `retry_after` (hoechstens 60 s) warten und wiederholen."""
    antwort = client.request(methode, pfad, **kwargs)
    if antwort.status_code == 429:
        try:
            warten = min(60.0, float(antwort.json().get("retry_after", 5)))
        except (ValueError, AttributeError):
            warten = 5.0
        time.sleep(warten)
        antwort = client.request(methode, pfad, **kwargs)
    return antwort


def hochladen(
    token: str,
    ordner: Path,
    ersetzen: bool = False,
    client: httpx.Client | None = None,
    bilder: dict[str, bytes] | None = None,
) -> dict[str, str]:
    """Laedt fehlende Emojis der App hoch und schreibt `emojis.json`; gibt Name -> ID zurueck."""
    bilder = bilder if bilder is not None else zeichnen()
    client = client or httpx.Client(base_url=API, timeout=20)
    client.headers["Authorization"] = f"Bot {token}"
    antwort = _anfrage(client, "GET", "/applications/@me")
    antwort.raise_for_status()
    app = str(antwort.json()["id"])
    antwort = _anfrage(client, "GET", f"/applications/{app}/emojis")
    antwort.raise_for_status()
    vorhanden = {
        e["name"]: str(e["id"])
        for e in antwort.json().get("items", [])
        if NAME_MUSTER.fullmatch(str(e.get("name", "")))
    }
    if ersetzen:
        for name, nummer in list(vorhanden.items()):
            if name in bilder:
                _anfrage(
                    client, "DELETE", f"/applications/{app}/emojis/{nummer}"
                ).raise_for_status()
                del vorhanden[name]
    for name, png in bilder.items():
        if name in vorhanden:
            continue
        bild = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
        antwort = _anfrage(
            client, "POST", f"/applications/{app}/emojis", json={"name": name, "image": bild}
        )
        antwort.raise_for_status()
        vorhanden[name] = str(antwort.json()["id"])
    ergebnis = {n: vorhanden[n] for n in bilder if n in vorhanden}
    (ordner / DATEINAME).write_text(json.dumps(ergebnis, indent=1), encoding="utf-8")
    return ergebnis


def main(argumente: list[str] | None = None) -> int:
    """Befehlszeile: `zeichnen <ordner>` oder `hochladen [--ersetzen]`."""
    teiler = argparse.ArgumentParser(prog="python -m coach_server.emojis")
    befehle = teiler.add_subparsers(dest="befehl", required=True)
    z = befehle.add_parser("zeichnen", help="PNGs in einen Ordner schreiben")
    z.add_argument("ordner", type=Path)
    h = befehle.add_parser("hochladen", help="fehlende Emojis bei Discord hochladen")
    h.add_argument("--ersetzen", action="store_true", help="unsere vorhandenen vorher loeschen")
    args = teiler.parse_args(argumente)
    if args.befehl == "zeichnen":
        args.ordner.mkdir(parents=True, exist_ok=True)
        for name, png in zeichnen().items():
            (args.ordner / f"{name}.png").write_bytes(png)
        print(f"{len(list(args.ordner.glob('rk_*.png')))} Emojis in {args.ordner}")
        return 0
    from coach_server.konfig import KonfigFehler, konfig_laden

    try:
        konfig = konfig_laden()
    except KonfigFehler as fehler:
        print(f"Konfiguration fehlt: {fehler}", file=sys.stderr)
        return 2
    if konfig.bot is None:
        print("DISCORD_BOT_TOKEN fehlt: ohne Bot gibt es keine App-Emojis.", file=sys.stderr)
        return 2
    try:
        ergebnis = hochladen(konfig.bot.token, konfig.datenbank.parent, args.ersetzen)
    except httpx.HTTPError as fehler:
        print(f"Discord: {type(fehler).__name__}", file=sys.stderr)
        return 1
    print(f"{len(ergebnis)} Emojis bereit, gespeichert in {konfig.datenbank.parent / DATEINAME}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

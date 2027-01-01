"""Mitgelieferte Konfig und Pfade des Raidkompass an einer Stelle. Umgebungsvariablen:
`GW2COACH_DATEN` (Datenordner), `GW2COACH_SERVER` (Server- und Update-Adresse, `aus` = ohne),
`GW2COACH_KEYRING` (Dienstname im Anmeldespeicher); `GW2COACH_QUELLEN`, `GW2COACH_WINGMAN`,
`GW2COACH_GW2API` lenken fremde Quellen auf 127.0.0.1 oder schalten sie ab (jeder andere Wert
auch).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from raidkompass.pfade import PAKET


@dataclass(frozen=True)
class Konfig:
    """Alles, was die App beim Start ueber sich selbst wissen muss."""

    name: str
    pack_id: str
    kanal: str
    keyring_dienst: str
    server_url: str | None
    update_quelle: str | None
    daten_ordner: Path


WERKZEUG_KONFIG = PAKET / "werkzeuge" / "konfig"
# Gelesene Dateien je Pfad mit ihrem Stand (Aenderungszeit, Groesse): Werkzeuge schreiben Konfig
# zur Laufzeit, darum wird bei geaendertem Stand neu gelesen statt ein alter Inhalt geliefert.
_GELESEN: dict[Path, tuple[tuple[int, int], dict]] = {}


def konfig_pfad(name: str) -> Path:
    """Pfad einer mitgelieferten Konfig-Datei, auch aus einer PyInstaller-Exe."""
    return PAKET / "konfig" / name


def _lesen(pfad: Path) -> dict:
    """Liest eine JSON-Datei ohne Zwischenspeicher."""
    return json.loads(pfad.read_text(encoding="utf8"))


def _geteilt(pfad: Path) -> dict:
    datei = pfad.stat()
    stand = (datei.st_mtime_ns, datei.st_size)
    treffer = _GELESEN.get(pfad)
    if treffer is not None and treffer[0] == stand:
        return treffer[1]
    daten = _lesen(pfad)
    _GELESEN[pfad] = (stand, daten)
    return daten


def konfig_datei(name: str) -> dict:
    """Mitgelieferte JSON-Konfig, einmal gelesen und von allen geteilt, darum nie veraendern (wer
    aendern will, nimmt `copy.deepcopy`). Aendert sich die Datei, kommt der neue Inhalt."""
    return _geteilt(konfig_pfad(name))


def werkzeug_konfig_datei(name: str) -> dict:
    """Wie `konfig_datei` fuer die Konfig der Werkzeuge (`werkzeuge/konfig/`, nicht in der Exe)."""
    return _geteilt(WERKZEUG_KONFIG / name)


def daten_ordner(pack_id: str, umgebung: dict | None = None) -> Path:
    """`%APPDATA%\\<packId>`, ausserhalb des Programmordners (uebersteht Updates)."""
    umgebung = os.environ if umgebung is None else umgebung
    if umgebung.get("GW2COACH_DATEN"):
        return Path(umgebung["GW2COACH_DATEN"])
    return Path(umgebung.get("APPDATA") or Path.home()) / pack_id


LOKALE_NAMEN = {"localhost", "127.0.0.1", "::1"}
OHNE_SERVER = "aus"


def adresse_sicher(url: str) -> bool:
    """Nur HTTPS, oder HTTP auf diesem PC. Ueber unverschluesseltes HTTP liessen sich Token mitlesen
    und Updates samt Pruefsumme faelschen.
    """
    teile = urlparse(url)
    return teile.scheme == "https" or (teile.scheme == "http" and teile.hostname in LOKALE_NAMEN)


def update_quelle(server: str | None, kanal: str) -> str | None:
    """Update-Quelle: ein vorhandener Ordner gilt direkt, sonst `<server>/updates/<kanal>/`.

    Nur sichere Adressen (`adresse_sicher`); andere ergeben keine Quelle, die App sucht dann keine
    Updates.
    """
    if not server:
        return None
    if Path(server).is_dir():
        return server
    if not adresse_sicher(server):
        return None
    return f"{server.rstrip('/')}/updates/{kanal}/"


def laden(umgebung: dict | None = None) -> Konfig:
    """Baut die `Konfig` aus `app.json`, `bau.json` und den drei Umgebungsvariablen."""
    umgebung = os.environ if umgebung is None else umgebung
    app, bau = konfig_datei("app.json"), konfig_datei("bau.json")
    gesetzt = umgebung.get("GW2COACH_SERVER")
    if gesetzt == OHNE_SERVER:
        server = update = None
    elif gesetzt and Path(gesetzt).is_dir():
        # Ein Ordner ist nur ein Update-Feed (Update-Test ohne Server), kein Server.
        server, update = None, gesetzt
    else:
        server = gesetzt or app["server_url"]
        update = update_quelle(gesetzt or app["update_url"], app["kanal"])
    return Konfig(
        name=app["name"],
        pack_id=bau["pack_id"],
        kanal=app["kanal"],
        keyring_dienst=umgebung.get("GW2COACH_KEYRING") or app["keyring_dienst"],
        server_url=server,
        update_quelle=update,
        daten_ordner=daten_ordner(bau["pack_id"], umgebung),
    )


if __name__ == "__main__":
    print(laden())

"""Baut die Raidkompass-Exe und packt sie mit Velopack zu Installer und Update-Feed.

Aufruf: `python -m raidkompass.werkzeuge.bauen [--version x.y.z] [--ausgabe <ordner>]
[--nur-exe]`

Ablauf: PyInstaller (onedir, ohne Konsole), `vpk pack`, `Releases/`. `--version` ueberschreibt
`version.py` nur fuer Update-Tests. `--probebau-ersetzen` entfernt vorher einen eigenen Probebau
derselben Version.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx
from kern.bauen import bauen as exe_huelle
from kern.windows import ohne_fenster

from raidkompass import patchnotes, sprache
from raidkompass.app.server_verbindung import tls_kontext
from raidkompass.ei import EI_EXE
from raidkompass.konfig import konfig_datei, update_quelle
from raidkompass.pfade import PAKET, projekt_wurzel, werkzeuge_ordner
from raidkompass.version import VERSION, tupel

BOM = b"\xef\xbb\xbf"

WURZEL = projekt_wurzel()
WERKZEUGE = werkzeuge_ordner()
ARBEIT = WURZEL / "build" / "raidkompass"


def exe_bauen_lauf(bau: dict) -> Path:
    """PyInstaller-Lauf mit allen mitgelieferten Dateien; gibt den Ordner der Exe zurueck."""
    ei_ordner = WERKZEUGE / "ei" / konfig_datei("app.json")["ei_version"]
    if not (ei_ordner / EI_EXE).exists() or not (ei_ordner / "LICENSE-EI.txt").exists():
        raise SystemExit(f"EI-Build fehlt: python -m raidkompass.werkzeuge.ei_bauen ({ei_ordner})")
    daten = [
        (str(ei_ordner), "ei"),
        (str(PAKET / "app" / "web"), "raidkompass/app/web"),
        (str(PAKET / "konfig"), "raidkompass/konfig"),
        # Eine Schemadatei fuer App und Server; `pfade.ereignis_schema` findet sie dort.
        (
            str(WURZEL / "server" / "coach_server" / "schema" / "ereignisse.json"),
            "raidkompass/konfig",
        ),
    ]
    return exe_huelle(
        bau["exe_name"],
        str(PAKET / "app" / "start.py"),
        daten,
        WURZEL,
        # keyring sucht seine Backends sonst ueber Entry-Points, die in der Exe fehlen
        ["keyring.backends.Windows", "win32ctypes.pywin32.win32cred"],
        ausgabe=ARBEIT / "dist",
        spec_ordner=ARBEIT,
        symbol=WURZEL / bau["symbol"] if bau.get("symbol") else None,
        excludes=bau.get("ausschliessen", ()),
    )


@contextmanager
def version_eingetragen(version: str) -> Iterator[None]:
    """Traegt `version` waehrend des Baus in `version.py` ein und stellt die Datei danach her. Sonst
    meldete eine Testversion dem Server weiter die Nummer aus `version.py`, und ein erzwungenes
    Update fande nie ein Ende.
    """
    datei = PAKET / "version.py"
    alt = datei.read_bytes()
    if version == VERSION:
        yield
        return
    datei.write_bytes(
        alt.replace(f'VERSION = "{VERSION}"'.encode(), f'VERSION = "{version}"'.encode())
    )
    try:
        yield
    finally:
        datei.write_bytes(alt)


def notizen_buendeln(version: str, ziel: Path) -> Path | None:
    """Alle Patchnotes bis `version` in eine Datei, neueste zuerst; None, wenn es keine gibt.
    Danach je weiterer Sprache ihr Teil aus `<version>.<sprache>.md` (`patchnotes.buendeln`)."""
    grenze = tupel(version)
    dateien = sorted(
        ((tupel(d.stem), d) for d in (PAKET / "notizen").glob("*.md") if tupel(d.stem)),
        reverse=True,
    )
    deutsch = {d.stem: d.read_text(encoding="utf8") for v, d in dateien if v <= grenze}
    if not deutsch:
        return None
    andere = {}
    for code in sprache.vorhanden():
        pfade = {v: PAKET / "notizen" / f"{v}.{code}.md" for v in deutsch}
        andere[code] = {v: p.read_text(encoding="utf8") for v, p in pfade.items() if p.is_file()}
    ziel.parent.mkdir(parents=True, exist_ok=True)
    ziel.write_text(patchnotes.buendeln(deutsch, andere), encoding="utf8")
    return ziel


def vpk_packen(bau: dict, exe_ordner: Path, version: str, ausgabe: Path) -> None:
    """`vpk pack` mit portablem .NET; bricht mit der Ausgabe von vpk ab, wenn es scheitert."""
    vpk = WERKZEUGE / "vpk" / "vpk.exe"
    if not vpk.exists():
        raise SystemExit(f"vpk fehlt: {vpk} (dotnet tool install vpk --tool-path .werkzeuge/vpk)")
    notizen = notizen_buendeln(version, ARBEIT / "notizen.md")
    befehl = [
        str(vpk),
        "pack",
        "--packId",
        bau["pack_id"],
        "--packVersion",
        version,
        "--packDir",
        str(exe_ordner),
        "--mainExe",
        f"{bau['exe_name']}.exe",
        "--packTitle",
        bau["titel"],
        "--packAuthors",
        bau["autor"],
        "--channel",
        bau["kanal"],
        "--instLocation",
        bau["installation"],
        "--outputDir",
        str(ausgabe),
    ]
    if notizen is not None:
        befehl += ["--releaseNotes", str(notizen)]
    if bau.get("symbol"):
        befehl += ["--icon", str(WURZEL / bau["symbol"])]
    umgebung = dict(
        os.environ,
        DOTNET_ROOT=str(WERKZEUGE / "dotnet10"),
        DOTNET_CLI_TELEMETRY_OPTOUT="1",
        DOTNET_NOLOGO="1",
    )
    lauf = subprocess.run(
        befehl,
        env=umgebung,
        capture_output=True,
        text=True,
        creationflags=ohne_fenster(niedrige_prioritaet=False),
    )
    if lauf.returncode != 0:
        raise SystemExit(f"vpk pack gescheitert:\n{lauf.stdout[-2000:]}\n{lauf.stderr[-2000:]}")
    fehlend = [m for m in (f"*-{version}-*full.nupkg", "*Setup.exe") if not list(ausgabe.glob(m))]
    if fehlend:  # der Exit-Code allein beweist nichts
        raise SystemExit(f"vpk pack ohne erwartete Dateien {fehlend} in {ausgabe}")


def vpk_version_pruefen(bau: dict) -> None:
    """vpk und das Python-Paket `velopack` muessen die Version aus `bau.json` haben; verschiedene
    Versionen schreiben Feeds, die sich nicht sicher gegenseitig lesen.
    """
    from importlib.metadata import version

    soll = bau["vpk_version"]
    if version("velopack") != soll:
        raise SystemExit(f"Python-Paket velopack {version('velopack')}, bau.json verlangt {soll}")
    vpk = WERKZEUGE / "vpk" / "vpk.exe"
    lauf = subprocess.run(
        [str(vpk), "-h"],
        env=dict(os.environ, DOTNET_ROOT=str(WERKZEUGE / "dotnet10")),
        capture_output=True,
        text=True,
        creationflags=ohne_fenster(niedrige_prioritaet=False),
    )
    if f"Velopack CLI {soll}" not in lauf.stdout:
        raise SystemExit(f"vpk meldet '{lauf.stdout.strip()[:80]}', bau.json verlangt {soll}")


def server_feed_adresse(bau: dict) -> str:
    """Adresse von `releases.<kanal>.json` auf dem Update-Server aus `app.json` und `bau.json`."""
    quelle = update_quelle(konfig_datei("app.json")["update_url"], bau["kanal"])
    if quelle is None:
        raise SystemExit("Keine sichere Update-Adresse in app.json; Probebau wird nicht ersetzt")
    return f"{quelle}releases.{bau['kanal']}.json"


def veroeffentlichte_versionen(url: str, http: httpx.Client | None = None) -> set[str]:
    """Versionen im Server-Feed, nur lesend; bricht ab, wenn der Feed nicht lesbar ist, denn ohne
    Antwort ist unklar, ob die Version ausgeliefert ist.
    """
    http = http or httpx.Client(timeout=20, verify=tls_kontext())
    try:
        antwort = http.get(url)
        antwort.raise_for_status()
        return {eintrag["Version"] for eintrag in antwort.json()["Assets"]}
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as fehler:
        raise SystemExit(f"Server-Feed nicht lesbar ({url}): {fehler}") from fehler


def _lesen(datei: Path) -> tuple[bytes, str]:
    """Inhalt ohne BOM und die BOM selbst, damit vpk die Datei danach unveraendert vorfindet."""
    roh = datei.read_bytes()
    bom = BOM if roh.startswith(BOM) else b""
    return bom, roh[len(bom) :].decode("utf8")


def probebau_entfernen(
    ausgabe: Path, bau: dict, version: str, veroeffentlicht: set[str], trocken: bool
) -> list[str]:
    """Entfernt einen nie ausgelieferten Probebau von `version` aus dem Feed-Ordner `ausgabe`.
    Bricht ab, wenn die Version im Server-Feed steht oder lokal eine hoehere liegt (die
    Delta-Kette risse); mit `trocken` wird nichts geaendert.
    """
    if version in veroeffentlicht:
        raise SystemExit(
            f"Version {version} steht im Server-Feed und ist ausgeliefert; sie wird nie ersetzt. "
            "Neue Versionsnummer nehmen."
        )
    pack, kanal = bau["pack_id"], bau["kanal"]
    namen = {f"{pack}-{version}-{kanal}-{art}.nupkg" for art in ("full", "delta")}
    feed = ausgabe / f"releases.{kanal}.json"
    liste = ausgabe / f"RELEASES-{kanal}"
    feed_bom, feed_text = _lesen(feed) if feed.exists() else (b"", '{"Assets":[]}')
    eintraege = json.loads(feed_text)["Assets"]
    lokal = {e["Version"] for e in eintraege}
    if any(tupel(v) is None for v in lokal):
        raise SystemExit(f"Unbekannte Versionsform im Feed-Ordner {sorted(lokal)}; nichts ersetzt")
    hoeher = sorted(v for v in lokal if tupel(v) > tupel(version))
    if hoeher:
        raise SystemExit(f"Im Feed-Ordner liegen hoehere Versionen {hoeher}; nichts ersetzt")
    behalten = [e for e in eintraege if e["Version"] != version]
    liste_bom, liste_text = _lesen(liste) if liste.exists() else (b"", "")
    zeilen = liste_text.splitlines(keepends=True)
    zeilen_behalten = [z for z in zeilen if not (z.split() and z.split()[1] in namen)]
    dateien = sorted(
        d for d in ausgabe.glob(f"{pack}-{version}-{kanal}-*.nupkg") if d.name in namen
    )

    schritte = [f"Datei entfernen: {d.name}" for d in dateien]
    if len(behalten) < len(eintraege):
        schritte.append(f"{feed.name}: {len(eintraege) - len(behalten)} Eintraege entfernen")
    if len(zeilen_behalten) < len(zeilen):
        schritte.append(f"{liste.name}: {len(zeilen) - len(zeilen_behalten)} Zeilen entfernen")
    if trocken or not schritte:
        return schritte
    for datei in dateien:
        datei.unlink()
    if len(behalten) < len(eintraege):
        text = json.dumps({"Assets": behalten}, ensure_ascii=False, separators=(",", ":"))
        feed.write_bytes(feed_bom + text.encode("utf8"))
    if len(zeilen_behalten) < len(zeilen):
        liste.write_bytes(liste_bom + "".join(zeilen_behalten).rstrip("\n").encode("utf8"))
    return schritte


def main(argv=None) -> int:
    """Kommandozeile: baut die Exe und, wenn nicht `--nur-exe`, den Velopack-Feed."""
    ap = argparse.ArgumentParser(description="Raidkompass bauen")
    ap.add_argument("--version", default=VERSION, help="Paketversion (Standard: version.py)")
    ap.add_argument("--ausgabe", default=str(WURZEL / "Releases"), help="Ordner fuer den Feed")
    ap.add_argument("--nur-exe", action="store_true", help="nur PyInstaller, kein vpk")
    ap.add_argument(
        "--probebau-ersetzen",
        action="store_true",
        help="eigenen, nie ausgelieferten Probebau derselben Version im Feed-Ordner ersetzen",
    )
    ap.add_argument(
        "--trocken", action="store_true", help="mit --probebau-ersetzen: nur anzeigen, nicht bauen"
    )
    a = ap.parse_args(argv)
    if tupel(a.version) is None:
        raise SystemExit(f"Version '{a.version}' ist keine Ziffernfolge wie 0.1.2")
    if a.trocken and not a.probebau_ersetzen:
        raise SystemExit("--trocken gibt es nur zusammen mit --probebau-ersetzen")
    if a.probebau_ersetzen and a.nur_exe:
        raise SystemExit("--probebau-ersetzen betrifft den Feed und passt nicht zu --nur-exe")
    bau = konfig_datei("bau.json")
    ausgabe = Path(a.ausgabe)
    if a.probebau_ersetzen:
        veroeffentlicht = veroeffentlichte_versionen(server_feed_adresse(bau))
        schritte = probebau_entfernen(ausgabe, bau, a.version, veroeffentlicht, trocken=True)
        print("\n".join(schritte) or f"Kein Probebau von {a.version} in {ausgabe}")
        if a.trocken:
            return 0
    if not a.nur_exe:
        vpk_version_pruefen(bau)
    with version_eingetragen(a.version):
        exe_ordner = exe_bauen_lauf(bau)
    if not a.nur_exe:
        if a.probebau_ersetzen:
            probebau_entfernen(ausgabe, bau, a.version, veroeffentlicht, trocken=False)
        vpk_packen(bau, exe_ordner, a.version, ausgabe)
        print(f"Feed: {a.ausgabe}")
    print(f"Exe: {exe_ordner / (bau['exe_name'] + '.exe')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

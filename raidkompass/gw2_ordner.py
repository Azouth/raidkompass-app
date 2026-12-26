"""Spielordner, arcdps-Konfiguration und Log-Ordner finden. Aufruf von Hand: `python -m
raidkompass.gw2_ordner`. Spielordner kommen aus ArenaNet-Registry, Deinstallations-Eintrag,
Steam, Standardpfaden und den vom Nutzer hinzugefuegten; nur die `id` (Hash des Pfads) geht an
die Oberflaeche. Ein selbst gewaehlter Log-Ordner gilt allein, ohne Rueckfall auf die Suche. Es
wird nie geschrieben.
"""

from __future__ import annotations

import hashlib
import os
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from raidkompass import arcdps_ini
from raidkompass.konfig import konfig_datei

# (wurzel "HKLM" oder "HKCU", schluessel, name) -> alle gefundenen Werte (beide Registry-Sichten)
RegistryLeser = Callable[[str, str, str], list[str]]
STEAM, ARENANET, HAND = "steam", "arenanet", "hand"
# Quelle eines vom Nutzer hinzugefuegten Ordners; der Testhaken der Einrichtung erlaubt nur sie.
EINSTELLUNG = "einstellung"
# Kennung eines Spielordners (`ordner_id`): geht statt des Pfads an JavaScript und ins Protokoll.
KENNUNG = re.compile(r"[0-9a-f]{12}")


@dataclass(frozen=True)
class Ordner:
    """Gefundene Orte. `quelle` nennt je Teil, woher er stammt (z. B. "registry", "ini")."""

    spiel: Path | None = None
    arcdps_konfig: Path | None = None
    logs: Path | None = None
    quelle: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Spielordner:
    """Eine Installation des Spiels. `id` ersetzt den Pfad ausserhalb von Python; `zuletzt` ist die
    Zeit des letzten Starts oder Updates (0 = unbekannt), `da` False, wenn die Programmdatei
    fehlt.
    """

    id: str
    pfad: Path
    art: str
    quelle: str
    zuletzt: float
    aktiv: bool = True
    da: bool = True


def normiert(pfad: str | Path) -> str:
    """Pfad zum Vergleichen: Windows-Schreibweise, ohne Schraegstrich am Ende, klein."""
    return os.path.normcase(os.path.normpath(str(pfad))).rstrip("\\/").lower()


def ordner_id(pfad: str | Path) -> str:
    """Kennung eines Spielordners fuer die Oberflaeche (kein Pfad, aber je Ordner gleich)."""
    return hashlib.sha256(normiert(pfad).encode("utf8")).hexdigest()[:12]


def registry_lesen(wurzel: str, schluessel: str, name: str) -> list[str]:
    """Liest einen Registry-Wert in der 64- und der 32-Bit-Sicht (nur lesend)."""
    if sys.platform != "win32":
        return []
    import winreg

    basis = {"HKLM": winreg.HKEY_LOCAL_MACHINE, "HKCU": winreg.HKEY_CURRENT_USER}[wurzel]
    werte = []
    for sicht in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            with winreg.OpenKey(basis, schluessel, 0, winreg.KEY_READ | sicht) as key:
                wert = winreg.QueryValueEx(key, name)[0]
        except OSError:
            continue
        if isinstance(wert, str) and wert and wert not in werte:
            werte.append(wert)
    return werte


def dokumente_ordner() -> Path | None:
    """Der Windows-Ordner "Dokumente", auch wenn er verlegt ist (OneDrive)."""
    import platformdirs

    pfad = platformdirs.user_documents_dir()
    return Path(pfad) if pfad else None


def _ist_spielordner(pfad: Path, exe: str) -> bool:
    """Ein Spielordner enthaelt die Programmdatei des Spiels."""
    return (pfad / exe).is_file()


def _steam_bibliotheken(steam: Path) -> list[Path]:
    """Alle Steam-Bibliotheken aus `libraryfolders.vdf` (zusaetzlich zum Steam-Ordner selbst)."""
    ergebnis = [steam]
    for vdf in (
        steam / "steamapps" / "libraryfolders.vdf",
        steam / "config" / "libraryfolders.vdf",
    ):
        try:
            text = vdf.read_text(encoding="utf8", errors="replace")
        except OSError:
            continue
        for treffer in re.findall(r'"path"\s+"([^"]+)"', text):
            pfad = Path(treffer.replace("\\\\", "\\"))
            if pfad not in ergebnis:
                ergebnis.append(pfad)
    return ergebnis


def _spiel_ueber_steam(registry: RegistryLeser, kfg: dict) -> list[Path]:
    """Spielordner ueber die Steam-Bibliotheken und das Manifest des Spiels."""
    gefunden = []
    for steam in registry("HKCU", kfg["steam_registry_schluessel"], kfg["steam_registry_wert"]):
        for bibliothek in _steam_bibliotheken(Path(steam)):
            manifest = bibliothek / "steamapps" / f"appmanifest_{kfg['steam_app_id']}.acf"
            try:
                text = manifest.read_text(encoding="utf8", errors="replace")
            except OSError:
                continue
            treffer = re.search(r'"installdir"\s+"([^"]+)"', text)
            if treffer:
                kandidat = bibliothek / "steamapps" / "common" / treffer.group(1)
                if _ist_spielordner(kandidat, kfg["exe"]):
                    gefunden.append(kandidat)
    return gefunden


def _ordner_aus_wert(wert: str) -> Path:
    """Ordner aus einem Registry-Wert: ein Pfad zur Programmdatei (auch in Anfuehrungszeichen, mit
    " -uninstall" oder ",0" dahinter) wird zu ihrem Ordner, ein Ordner bleibt einer."""
    treffer = re.search(r'"?([^"]+?\.exe)', wert, re.IGNORECASE)
    return Path(treffer.group(1)).parent if treffer else Path(wert.strip().strip('"'))


def _spiel_ueber_uninstall(registry: RegistryLeser, kfg: dict) -> list[Path]:
    """Spielordner ueber den Deinstallations-Eintrag; `InstallLocation` ist dort meist leer, den
    Pfad nennen `DisplayIcon` und `UninstallString`.
    """
    gefunden = []
    for wurzel in ("HKLM", "HKCU"):
        for name in kfg["uninstall_werte"]:
            for wert in registry(wurzel, kfg["uninstall_schluessel"], name):
                pfad = _ordner_aus_wert(wert)
                if _ist_spielordner(pfad, kfg["exe"]):
                    gefunden.append(pfad)
    return gefunden


def _zuletzt_gespielt(pfad: Path, kfg: dict) -> float:
    """Zeitpunkt des letzten Spiellaufs oder Updates: Das Spiel schreibt dabei in `Gw2.dat`; fehlt
    es, zaehlt die Programmdatei. So ist ein verwaister alter Ordner aelter als der benutzte.
    """
    for name in (kfg["archiv"], kfg["exe"]):
        try:
            return (pfad / name).stat().st_mtime
        except OSError:
            continue
    return 0.0


def _kandidaten(registry: RegistryLeser, kfg: dict) -> list[tuple[Path, str]]:
    """Alle automatisch gefundenen Spielordner als (Pfad, Quelle), ohne Doppelte; bei mehreren
    Quellen zaehlt die erste.
    """
    roh: list[tuple[Path, str]] = []
    for wert in registry("HKLM", kfg["registry_schluessel"], kfg["registry_wert"]):
        roh.append((_ordner_aus_wert(wert), "registry"))
    roh += [(p, "uninstall") for p in _spiel_ueber_uninstall(registry, kfg)]
    roh += [(p, STEAM) for p in _spiel_ueber_steam(registry, kfg)]
    roh += [(Path(p), "standard") for p in kfg["standardpfade"]]
    gesehen: set[str] = set()
    gueltig = []
    for pfad, woher in roh:
        schluessel = normiert(pfad)
        if schluessel in gesehen or not _ist_spielordner(pfad, kfg["exe"]):
            continue
        gesehen.add(schluessel)
        gueltig.append((pfad, woher))
    return gueltig


def _art(pfad: Path, woher: str) -> str:
    """Steam, wenn der Ordner in einer Steam-Bibliothek liegt; sonst die ArenaNet-Fassung."""
    if woher == STEAM or "steamapps" in re.split(r"[\\/]", normiert(pfad)):
        return STEAM
    return ARENANET


def _hand_ordner(einstellungen: dict) -> list[str]:
    """Die vom Nutzer hinzugefuegten Ordner aus den Einstellungen (nur Texte)."""
    werte = einstellungen.get("spiele_hand")
    return [w for w in werte if isinstance(w, str) and w] if isinstance(werte, list) else []


def alle(
    einstellungen: dict | None = None,
    registry: RegistryLeser = registry_lesen,
    kfg: dict | None = None,
) -> list[Spielordner]:
    """Alle Spielordner, zuletzt gespielter zuerst. Hinzugefuegte Ordner stehen auch bei fehlender
    Programmdatei drin (`da` False): eine selbst gewaehlte Quelle verschwindet nie still.
    """
    einstellungen = einstellungen or {}
    kfg = kfg or konfig_datei("app.json")["spiel"]
    aus = {normiert(w) for w in einstellungen.get("spiele_aus") or [] if isinstance(w, str)}
    gefunden = [(p, woher, _art(p, woher)) for p, woher in _kandidaten(registry, kfg)]
    bekannt = {normiert(p) for p, _, _ in gefunden}
    for wert in _hand_ordner(einstellungen):
        if normiert(wert) not in bekannt:
            bekannt.add(normiert(wert))
            gefunden.append((Path(wert), EINSTELLUNG, HAND))
    liste = [
        Spielordner(
            id=ordner_id(pfad),
            pfad=pfad,
            art=art,
            quelle=woher,
            zuletzt=_zuletzt_gespielt(pfad, kfg),
            aktiv=normiert(pfad) not in aus,
            da=_ist_spielordner(pfad, kfg["exe"]),
        )
        for pfad, woher, art in gefunden
    ]
    return sorted(liste, key=lambda o: -o.zuletzt)


def ini_von(spiel: Path, kfg: dict | None = None) -> Path | None:
    """Die `arcdps.ini` eines Spielordners, wenn es sie gibt."""
    kfg = kfg or konfig_datei("app.json")["spiel"]
    ini = spiel / kfg["arcdps_ini"]
    return ini if ini.is_file() else None


def ordner_fuer(spiel: Spielordner, kfg: dict | None = None) -> Ordner:
    """`Ordner` (Spielordner und arcdps.ini) fuer genau diese Installation; Logs bleiben offen."""
    ini = ini_von(spiel.pfad, kfg)
    quelle = {"spiel": spiel.quelle} | ({"arcdps_konfig": spiel.quelle} if ini else {})
    return Ordner(spiel.pfad, ini, None, quelle)


def ini_logpfad(ini: Path, abschnitte: list[str], schluessel: str) -> str | None:
    """Wert von `schluessel` aus dem ersten der `abschnitte`, in dem er gefuellt ist."""
    daten = arcdps_ini.lesen(ini)
    for name in abschnitte if daten else []:
        gefunden = arcdps_ini.wert(daten, name, schluessel)
        if gefunden:
            return gefunden
    return None


def _log_ordner(pfad: Path, unterordner: str) -> Path | None:
    """arcdps legt unter dem gewaehlten Ordner `arcdps.cbtlogs` an; sonst gilt der Ordner selbst."""
    if (pfad / unterordner).is_dir():
        return pfad / unterordner
    return pfad if pfad.is_dir() else None


def finden(
    einstellungen: dict | None = None,
    registry: RegistryLeser = registry_lesen,
    dokumente: Callable[[], Path | None] = dokumente_ordner,
) -> Ordner:
    """Findet Spielordner, arcdps.ini und Log-Ordner; Nicht Gefundenes bleibt None. Der Log-Pfad
    kommt vom zuletzt gespielten aktiven Ordner, der schon eine ini hat.
    """
    einstellungen = einstellungen or {}
    kfg = konfig_datei("app.json")["spiel"]
    quelle: dict[str, str] = {}
    aktive = [o for o in alle(einstellungen, registry, kfg) if o.aktiv and o.da]
    spiel = aktive[0].pfad if aktive else None
    if aktive:
        quelle["spiel"] = aktive[0].quelle
    ini = ini_von(spiel, kfg) if spiel else None
    if ini:
        quelle["arcdps_konfig"] = aktive[0].quelle

    logs = None
    gewaehlt = einstellungen.get("log_ordner")
    if gewaehlt:
        # Ein selbst gewaehlter Ordner gilt allein. Fehlt er (Laufwerk ab, verschoben), meldet die
        # App "nicht gefunden", statt still einen anderen einzulesen.
        logs = _log_ordner(Path(gewaehlt), kfg["logs_unterordner"])
        if logs:
            quelle["logs"] = "einstellung"
        return Ordner(spiel, ini, logs, quelle)
    log_ini = next((i for o in aktive if (i := ini_von(o.pfad, kfg))), None)
    if log_ini:
        aus_ini = ini_logpfad(log_ini, kfg["ini_abschnitte"], kfg["ini_logpfad_schluessel"])
        if aus_ini:
            logs = _log_ordner(Path(aus_ini), kfg["logs_unterordner"])
            quelle["logs"] = "ini"
    if logs is None:
        docs = dokumente()
        standard = docs / kfg["dokumente_logs"] if docs else None
        if standard and standard.is_dir():
            logs, quelle["logs"] = standard, "dokumente"
    if logs is None:
        quelle.pop("logs", None)
    return Ordner(spiel, ini, logs, quelle)


def main() -> int:
    """Kommandozeile: druckt, was auf diesem PC gefunden wird."""
    gefunden = finden()
    for name in ("spiel", "arcdps_konfig", "logs"):
        wert = getattr(gefunden, name)
        print(f"{name:14} {wert if wert else '-'}  ({gefunden.quelle.get(name, '')})")
    for o in alle():
        print(f"ordner {o.id} {o.art:8} {o.quelle:11} aktiv={o.aktiv} da={o.da} {o.pfad}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

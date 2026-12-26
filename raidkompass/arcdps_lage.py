"""Zustand des Spielordners rund um arcdps, nur lesend. Aufruf von Hand: `python -m
raidkompass.arcdps_lage` Einrichtungs-Check und Einrichten lesen den Spielordner beide hierueber;
der Plan rechnet seinen Endzustand mit derselben Einordnung (`lader_einordnen`) nach. Alle Pfade
in der `SpielLage` sind relativ.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from kern.windows import Dateiversion, dateiversion

from raidkompass import arcdps_ini
from raidkompass.gw2_ordner import Ordner
from raidkompass.konfig import konfig_datei

VersionsLeser = Callable[[str], Dateiversion | None]


@dataclass(frozen=True)
class SpielLage:
    """Was im Spielordner liegt. `lader` ist `standalone`, `nexus` oder None (keiner, unbekannt oder
    zwei Lader zugleich). `fremd`: Lader-Dateien, die weder arcdps noch Nexus sind. `log_stand`:
    `fehlt`, `update_fehlgeschlagen` oder `ok`.
    """

    lader: str | None
    arcdps_kopien: tuple[tuple[str, str], ...]
    fremd: tuple[str, ...]
    erweiterungen: dict[str, tuple[tuple[str, str | None], ...]]
    update_wartet: bool
    log_stand: str
    dateien: dict[str, Dateiversion | None]


def versionstext(feld: str) -> str:
    """Versionstext ohne die Leer- und Nullzeichen, mit denen manche DLLs ihn auffuellen."""
    return feld.strip(" \x00")


def _log_stand(spiel: Path, arc: dict) -> str:
    """Hat arcdps schon einmal gestartet und konnte es sich aktualisieren? (`arcdps.log`)"""
    try:
        with (spiel / arc["log_datei"]).open("rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - arc["log_lesefenster"]))
            zeilen = f.read().decode("utf8", errors="replace").splitlines()
    except OSError:
        return "fehlt"
    if any(arc["log_fehlzeile"] in z for z in zeilen[-arc["log_zeilen"] :]):
        return "update_fehlgeschlagen"
    return "ok"


def ist_nexus(dateien: dict[str, Dateiversion | None], arc: dict) -> bool:
    """Ist die Lader-Datei von Nexus (laut Beschreibung in der Versionsressource)?"""
    info = dateien.get(arc["nexus_datei"])
    return bool(info and arc["nexus_beschreibung"] in info.beschreibung)


def lader_einordnen(
    dateien: dict[str, Dateiversion | None], arc: dict
) -> tuple[str | None, tuple[tuple[str, str], ...], tuple[str, ...]]:
    """(lader, arcdps_kopien, fremd) aus den Versionen der vorhandenen Dateien, ohne Dateizugriff,
    damit der Plan seinen Endzustand mit derselben Regel nachrechnen kann.
    """
    muster = re.compile(arc["versionsmuster"])
    kopien = tuple(
        (rel, versionstext(info.datei))
        for rel in arc["dateien"]
        if (info := dateien.get(rel)) and muster.match(versionstext(info.datei))
    )
    nexus = ist_nexus(dateien, arc)
    standalone = any(rel in arc["standalone_dateien"] for rel, _ in kopien)
    if standalone and nexus:
        lader = None  # Nexus als d3d11.dll und arcdps als dxgi.dll: zwei Lader, keiner gilt.
    elif standalone:
        lader = "standalone"
    else:
        lader = "nexus" if nexus else None
    arcdps_dateien = {rel for rel, _ in kopien}
    fremd = tuple(
        rel
        for rel in arc["lader_dateien"]
        if rel in dateien
        and rel not in arcdps_dateien
        and not (nexus and rel == arc["nexus_datei"])
    )
    return lader, kopien, fremd


def _update_wartet(spiel: Path, arc: dict) -> bool:
    """Liegt ein Update einer arcdps-Datei bereit? Nur arcdps-Namen, nicht die anderer Addons.
    Bekannt ist `addons\\arcdps\\arcdps.dll_update`; geprueft wird `<name>_update` fuer jeden
    Dateinamen, unter dem arcdps liegen kann.
    """
    ordner = spiel / arc["update_ordner"]
    return any((ordner / f"{Path(rel).name}_update").is_file() for rel in arc["dateien"])


def lesen(spiel: Path, version: VersionsLeser = dateiversion, kfg: dict | None = None) -> SpielLage:
    """Liest die Lage im Spielordner. `version` und `kfg` sind fuer Tests austauschbar."""
    kfg = kfg or konfig_datei("einrichtung.json")
    arc = kfg["arcdps"]
    relevant = dict.fromkeys([*arc["dateien"], *arc["lader_dateien"], arc["nexus_datei"]])
    dateien = {rel: version(str(spiel / rel)) for rel in relevant if (spiel / rel).is_file()}
    lader, kopien, fremd = lader_einordnen(dateien, arc)

    erweiterungen = {}
    for bereich, namen in kfg["erweiterungen"]["dateien"].items():
        gefunden = []
        for ort in kfg["erweiterungen"]["orte"]:
            for name in namen:
                if (spiel / ort / name).is_file():
                    info = version(str(spiel / ort / name))
                    rel = str(Path(ort) / name)
                    gefunden.append((rel, versionstext(info.datei) if info else None))
        erweiterungen[bereich] = tuple(gefunden)

    return SpielLage(
        lader=lader,
        arcdps_kopien=kopien,
        fremd=fremd,
        erweiterungen=erweiterungen,
        update_wartet=_update_wartet(spiel, arc),
        log_stand=_log_stand(spiel, arc),
        dateien=dateien,
    )


def ini_inhalte(ordner: Ordner, kfg: dict | None = None) -> dict[str, dict | None]:
    """Inhalt von `arcdps.ini` (Ort aus `gw2_ordner`) und `arcdps_table.ini`; None fuer fehlende."""
    kfg = kfg or konfig_datei("einrichtung.json")
    arc = ordner.arcdps_konfig
    table = ordner.spiel / kfg["arcdps"]["table_ini"] if ordner.spiel else None
    return {
        "arcdps": arcdps_ini.lesen(arc) if arc else None,
        "table": arcdps_ini.lesen(table) if table else None,
    }


def main() -> int:
    """Kommandozeile: druckt die Lage im gefundenen Spielordner dieses PCs (nur lesend)."""
    from raidkompass.gw2_ordner import finden

    spiel = finden().spiel
    if spiel is None:
        print("Spielordner nicht gefunden")
        return 1
    for name, wert in vars(lesen(spiel)).items():
        print(f"{name:14} {wert}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

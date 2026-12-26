"""Einrichtungs-Check: ist arcdps so eingerichtet, dass der Raidkompass Logs bekommt? Aufruf von
Hand: `python -m raidkompass.einrichtung` Der Check liest nur und liefert Codes, Stufen und
Werte, nie Pfade. Stufe `grau` heisst "unbekannt" und zaehlt nicht fuer die Ampel.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from kern.windows import dateiversion

from raidkompass import arcdps_ini, arcdps_lage
from raidkompass.arcdps_lage import SpielLage, VersionsLeser
from raidkompass.datenbank import Datenbank
from raidkompass.gw2_ordner import Ordner
from raidkompass.gw2_ordner import finden as ordner_finden
from raidkompass.konfig import konfig_datei
from raidkompass.log_waechter import log_dateien
from raidkompass.version import tupel as version_tupel

RANG = {"grau": 0, "gruen": 1, "gelb": 2, "rot": 3}
OK = "ok"
UNBEKANNT = "unbekannt"
LOG_SPEICHERN_AUS = "log_speichern_aus"  # auch fuer "Einstellungen uebernehmen" (arcdps_plan)
ABHAENGIG_VOM_SPIEL = (
    "arcdps",
    "lader",
    "arcdps_geladen",
    "arcdps_aktuell",
    "healing",
    "boon_table",
    "ini",
    "log_speichern",
    "vorlage",
)
LOG_CODES = {"fehlt": "arcdps_nie_geladen", "update_fehlgeschlagen": "arcdps_update_fehlgeschlagen"}


@dataclass(frozen=True)
class Punkt:
    """Ein Pruefpunkt. `code` ist `ok` oder der Problemcode, `werte` enthalten nie Pfade."""

    bereich: str
    code: str
    stufe: str
    werte: dict


@dataclass(frozen=True)
class Lage:
    """Zustand der App, den der Check nicht selbst lesen kann (None = unbekannt)."""

    ei_vorhanden: bool | None = None
    letzte_auswertung: tuple[str, str] | None = None  # (status, grund) des letzten Logs
    healing_im_letzten_kampf: bool | None = None  # Healing-Daten im letzten eigenen Kampf
    arcdps_aktuell: str | None = None  # neueste arcdps-Version laut Server


@dataclass(frozen=True)
class Ergebnis:
    """Ampel, alle Punkte, erkannte arcdps-Version und Lader; `hash` aendert sich mit dem Inhalt."""

    ampel: str
    punkte: tuple[Punkt, ...]
    arcdps_version: str | None
    lader: str | None
    hash: str

    def als_dict(self) -> dict:
        """JSON-faehige Form fuer Oberflaeche und Server."""
        return {
            "ampel": self.ampel,
            "arcdps_version": self.arcdps_version,
            "lader": self.lader,
            "hash": self.hash,
            "punkte": [vars(p) for p in self.punkte],
        }


class _Pruefung:
    """Sammelt die Punkte eines Laufs; kennt die Stufen aus der Konfig."""

    def __init__(self, kfg: dict):
        self.kfg = kfg
        self.punkte: list[Punkt] = []

    def add(self, bereich: str, code: str = OK, **werte) -> None:
        """Fuegt einen Punkt hinzu; die Stufe kommt aus der Konfig (`ok` ist gruen)."""
        stufe = "gruen" if code == OK else self.kfg["stufen"][code]
        self.punkte.append(Punkt(bereich, code, stufe, werte))

    def grau(self, bereich: str) -> None:
        """Fuegt einen Punkt hinzu, der nicht beurteilt werden kann."""
        self.punkte.append(Punkt(bereich, UNBEKANNT, "grau", {}))


def _arcdps(p: _Pruefung, lage: Lage, sl: SpielLage) -> str | None:
    """Punkte zu arcdps, Lader, Start-Protokoll und Aktualitaet. Gibt die Version zurueck."""
    kopien = sl.arcdps_kopien
    version = max((v for _, v in kopien), key=lambda v: version_tupel(v) or (), default=None)
    if not kopien:
        p.add("arcdps", "arcdps_fehlt")
    elif len(kopien) > 1:
        p.add(
            "arcdps", "arcdps_doppelt", anzahl=len(kopien), versionen=sorted(v for _, v in kopien)
        )
    else:
        p.add("arcdps", version=version)

    # Eine fremde d3d11.dll ohne arcdps und Nexus heisst: ein unbekanntes Programm laedt hier.
    if sl.lader:
        p.add("lader", lader=sl.lader)
    elif kopien or p.kfg["arcdps"]["nexus_datei"] in sl.fremd:
        p.add("lader", "lader_unbekannt")
    else:
        p.grau("lader")

    if not kopien:
        p.grau("arcdps_geladen")
        p.grau("arcdps_aktuell")
        return None
    p.add("arcdps_geladen", LOG_CODES.get(sl.log_stand, OK))
    neu, alt = version_tupel(lage.arcdps_aktuell), version_tupel(version)
    if neu is None or alt is None:
        p.grau("arcdps_aktuell")
    elif alt < neu:
        p.add("arcdps_aktuell", "arcdps_veraltet", installiert=version, aktuell=lage.arcdps_aktuell)
    else:
        p.add("arcdps_aktuell", installiert=version)
    return version


def _erweiterung(p: _Pruefung, sl: SpielLage, bereich: str, lage_aktiv: bool | None) -> None:
    """Healing Stats oder Boon Table: genau eine Datei in Spielordner, `bin64` oder `addons`."""
    gefunden = sl.erweiterungen[bereich]
    if not gefunden:
        p.add(bereich, f"{bereich}_fehlt")
    elif len(gefunden) > 1:
        p.add(bereich, f"{bereich}_doppelt", anzahl=len(gefunden))
    elif lage_aktiv is False:
        p.add(bereich, f"{bereich}_nicht_aktiv")
    else:
        p.add(bereich, version=gefunden[0][1])


def log_schalter(daten: dict[str, dict[str, str]] | None, kfg: dict) -> bool | None:
    """Speichert arcdps Logs laut `arcdps.ini`? None, wenn ini oder Schluessel fehlen."""
    if daten is None:
        return None
    regel = kfg["log_speichern"]
    ist = arcdps_ini.wert(daten, regel["abschnitt"], regel["schluessel"])
    return None if ist is None else ist == regel["soll"]


def _ini(p: _Pruefung, ordner: Ordner, vorlage: dict) -> None:
    """Punkte aus der `arcdps.ini`: Logs speichern und Abweichungen von der Vorlage."""
    daten = arcdps_ini.lesen(ordner.arcdps_konfig) if ordner.arcdps_konfig else None
    if daten is None:
        p.add("ini", "ini_fehlt")
        p.grau("log_speichern")
        p.grau("vorlage")
        return
    p.add("ini")
    an = log_schalter(daten, p.kfg)
    if an is None:
        p.grau("log_speichern")
    elif an:
        p.add("log_speichern")
    else:
        p.add("log_speichern", LOG_SPEICHERN_AUS)

    geprueft, abweichungen = 0, []
    for e in vorlage.get("eintraege", []):
        ist = arcdps_ini.wert(daten, e["abschnitt"], e["schluessel"])
        if ist is None:
            continue
        geprueft += 1
        if not arcdps_ini.passt(ist, e["soll"], e["vergleich"]):
            werte = {"schluessel": e["schluessel"], "ist": ist, "soll": e["soll"]}
            abweichungen.append(Punkt("vorlage", e["code"], e["stufe"], werte))
    p.punkte.extend(abweichungen)
    if not abweichungen:
        p.add("vorlage", geprueft=geprueft)


def _log_ordner(p: _Pruefung, logs: Path | None, endungen: tuple[str, ...]) -> None:
    """Gibt es den Log-Ordner und liegen Logs darin? Zaehlt Dateien und Gesamtgroesse."""
    if logs is None:
        p.add("log_ordner", "log_ordner_fehlt")
        return
    dateien = log_dateien(logs, endungen)
    if dateien:
        groesse = sum(d.stat().st_size for d in dateien)
        p.add("log_ordner", anzahl=len(dateien), groesse_mb=round(groesse / 1_000_000))
    else:
        p.add("log_ordner", "log_ordner_leer")


def _auswertung(p: _Pruefung, lage: Lage) -> None:
    """Punkte zu Elite Insights und zum Ausgang des letzten Logs."""
    status, grund = lage.letzte_auswertung or (None, "")
    startfehler = status == "fehler" and grund in p.kfg["ei_startfehler_gruende"]
    if lage.ei_vorhanden is None:
        p.grau("ei")
    elif not lage.ei_vorhanden:
        p.add("ei", "ei_fehlt")
    elif startfehler:
        p.add("ei", "ei_startfehler", grund=grund)
    elif status is None:
        p.grau("ei")
    else:
        p.add("ei")
    if status is None:
        p.grau("auswertung")
    elif status == "abgelehnt":
        p.add("auswertung", "auswertung_abgelehnt", grund=grund)
    elif status == "fehler":
        p.add("auswertung", "auswertung_fehler", grund=grund)
    else:
        p.add("auswertung")


def pruefen(
    ordner: Ordner,
    lage: Lage | None = None,
    version: VersionsLeser = dateiversion,
    kfg: dict | None = None,
    vorlage: dict | None = None,
) -> Ergebnis:
    """Fuehrt alle Pruefungen aus 8.3 aus. Alles Einspeisbare ist fuer Tests austauschbar."""
    lage = lage or Lage()
    kfg = kfg or konfig_datei("einrichtung.json")
    vorlage = vorlage if vorlage is not None else konfig_datei("arcdps_vorlage.json")
    endungen = tuple(konfig_datei("app.json")["spiel"]["log_endungen"])
    p = _Pruefung(kfg)
    arcdps_version = lader = None
    if ordner.spiel is None:
        p.add("spiel", "spiel_fehlt")
        for bereich in ABHAENGIG_VOM_SPIEL:
            p.grau(bereich)
    else:
        p.add("spiel")
        sl = arcdps_lage.lesen(ordner.spiel, version, kfg)
        lader = sl.lader
        arcdps_version = _arcdps(p, lage, sl)
        _erweiterung(p, sl, "healing", lage.healing_im_letzten_kampf)
        _erweiterung(p, sl, "boon_table", None)
        _ini(p, ordner, vorlage)
    _log_ordner(p, ordner.logs, endungen)
    _auswertung(p, lage)

    rang = max((RANG[x.stufe] for x in p.punkte), default=0)
    ampel = next(name for name, wert in RANG.items() if wert == rang)
    inhalt = json.dumps([vars(x) for x in p.punkte] + [arcdps_version, lader], sort_keys=True)
    pruefsumme = hashlib.sha256(inhalt.encode("utf8")).hexdigest()[:16]
    return Ergebnis(ampel, tuple(p.punkte), arcdps_version, lader, pruefsumme)


def lage_aus_datenbank(
    db: Datenbank, ei_vorhanden: bool | None, arcdps_aktuell: str | None = None
) -> Lage:
    """Baut die `Lage` aus der lokalen Datenbank (letztes Log, letzter eigener Kampf)."""
    kampf = db.kampf()
    return Lage(
        ei_vorhanden=ei_vorhanden,
        letzte_auswertung=db.letzte_auswertung(),
        healing_im_letzten_kampf=bool(kampf["healing_daten"]) if kampf else None,
        arcdps_aktuell=arcdps_aktuell,
    )


def main() -> int:
    """Kommandozeile: prueft die Installation dieses PCs (nur lesend) und druckt das Ergebnis."""
    from raidkompass.ei import ei_exe

    ergebnis = pruefen(ordner_finden(), Lage(ei_vorhanden=ei_exe() is not None))
    print(f"Ampel {ergebnis.ampel}, arcdps {ergebnis.arcdps_version}, Lader {ergebnis.lader}")
    for punkt in ergebnis.punkte:
        print(f"{punkt.stufe:6} {punkt.bereich:16} {punkt.code:30} {punkt.werte or ''}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Ein Log-Ordner fuer alle Spielordner: lesen, vergleichen, Eingabe pruefen. arcdps speichert in
`<Speicherort>\\arcdps.cbtlogs`, den Speicherort nennt `boss_encounter_path` in `arcdps.ini`.

Es gilt der von Hand gewaehlte Ordner, sonst der des zuletzt gespielten aktiven Ordners mit ini,
sonst der Standard unter Dokumente. Ordner, die woanders speichern, stehen unter `abweichend`;
ihre Logs sieht die App nicht. Hier wird nur gelesen.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath

from raidkompass import arcdps_ini
from raidkompass.gw2_ordner import Spielordner, ini_logpfad, ini_von, normiert
from raidkompass.konfig import konfig_datei

UNGUELTIG, NETZ, IM_SPIEL, KEIN_RECHT, FEHLT, ZEICHEN = (
    "pfad_ungueltig",
    "pfad_netz",
    "pfad_im_spiel",
    "keine_schreibrechte",
    "ordner_fehlt",
    "pfad_zeichen",
)
ANZEIGE_BENUTZER = "Benutzerordner"
LAUFWERK = re.compile(r"[A-Za-z]:\\")
VERBOTEN = re.compile(r'[\x00-\x1f"<>|?*]')
MAX_ZEICHEN = 200


class PfadFehler(ValueError):
    """Die Eingabe taugt nicht als Speicherort; `code` sagt warum."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class LogStand:
    """Soll-Speicherort und wie jeder Spielordner dazu steht. `woher`: `einstellung`, `ini` oder
    `standard`; `abweichend`: Kennungen aktiver Ordner, die woanders speichern; None = unbekannt.
    """

    basis: Path | None
    standard: Path | None
    woher: str
    je_ordner: dict[str, Path | None] = field(default_factory=dict)
    abweichend: tuple[str, ...] = ()

    @property
    def ist_standard(self) -> bool:
        """Speichert die App am Standard-Ort unter Dokumente?"""
        return gleich(self.basis, self.standard)


def gleich(a: Path | None, b: Path | None) -> bool:
    """Zeigen zwei Pfade auf denselben Ordner (Windows: ohne Gross- und Kleinschreibung)?"""
    return a is not None and b is not None and normiert(a) == normiert(b)


def _kfg() -> dict:
    return konfig_datei("app.json")["spiel"]


def ohne_unterordner(pfad: Path) -> Path:
    """Speicherort zu einem Log-Ordner: `...\\arcdps.cbtlogs` am Ende faellt weg."""
    if pfad.name.lower() == _kfg()["logs_unterordner"].lower():
        return pfad.parent
    return pfad


def standard_basis(dokumente: Path | None) -> Path | None:
    """Standard-Speicherort von arcdps unter Dokumente (ohne `arcdps.cbtlogs`)."""
    if dokumente is None:
        return None
    return ohne_unterordner(dokumente / _kfg()["dokumente_logs"])


def ordner_basis(spiel: Path, standard: Path | None) -> tuple[bool, Path | None]:
    """(hat ini, Speicherort) eines Spielordners; leerer Wert ist der Standard."""
    kfg = _kfg()
    ini = ini_von(spiel, kfg)
    if ini is None or arcdps_ini.lesen(ini) is None:
        return False, None
    # Wie `gw2_ordner.finden`: [session] vor [main], leer heisst Standard.
    wert = ini_logpfad(ini, kfg["ini_abschnitte"], kfg["ini_logpfad_schluessel"])
    return True, Path(wert.strip()) if wert and wert.strip() else standard


def lesen(ordner: list[Spielordner], einstellungen: dict, dokumente: Path | None) -> LogStand:
    """Soll-Speicherort und Stand je Ordner (Regeln im Modultext), nur lesend."""
    standard = standard_basis(dokumente)
    je_ordner: dict[str, Path | None] = {}
    aktiv_mit_ini = []
    for o in ordner:
        hat_ini, basis = ordner_basis(o.pfad, standard) if o.da else (False, None)
        je_ordner[o.id] = basis if hat_ini else None
        if hat_ini and o.aktiv:
            aktiv_mit_ini.append((o, basis))
    gewaehlt = einstellungen.get("log_ordner")
    if gewaehlt:
        basis, woher = ohne_unterordner(Path(gewaehlt)), "einstellung"
    elif aktiv_mit_ini:
        basis, woher = aktiv_mit_ini[0][1], "ini"  # `alle` sortiert: zuletzt gespielt zuerst
    else:
        basis, woher = standard, "standard"
    abweichend = tuple(o.id for o, b in aktiv_mit_ini if not gleich(b, basis))
    return LogStand(basis, standard, woher, je_ordner, abweichend)


def ini_wert(basis: Path, standard: Path | None) -> str:
    """Wert fuer `boss_encounter_path`: leer fuer den Standard, sonst der Pfad."""
    return "" if gleich(basis, standard) else str(basis)


def pruefen(text: object, home: Path, spielordner: list[Path]) -> tuple[Path, list[str]]:
    """(Speicherort, Hinweise) aus einer Eingabe; `PfadFehler` mit Code, wenn sie nicht taugt
    (Netzpfad, nicht absolut, unter Windows oder im Spielordner). Nur ASCII: wie arcdps Umlaute
    liest, ist ungeprueft.
    """
    if not isinstance(text, str):
        raise PfadFehler(UNGUELTIG)
    roh = text.strip()
    if not roh or len(roh) > MAX_ZEICHEN or VERBOTEN.search(roh):
        raise PfadFehler(UNGUELTIG)
    roh = roh.replace("/", "\\")
    if roh.startswith("\\\\"):
        raise PfadFehler(NETZ)
    if roh.lower() == ANZEIGE_BENUTZER.lower() or roh.lower().startswith(
        ANZEIGE_BENUTZER.lower() + "\\"
    ):
        roh = str(home) + roh[len(ANZEIGE_BENUTZER) :]
    if not LAUFWERK.match(roh) or ":" in roh[2:]:
        raise PfadFehler(UNGUELTIG)
    if not roh.isascii():
        raise PfadFehler(ZEICHEN)
    windows_pfad = PureWindowsPath(roh)
    if any(t in ("..", ".") for t in windows_pfad.parts):
        raise PfadFehler(UNGUELTIG)
    if windows_pfad.name.lower() == _kfg()["logs_unterordner"].lower():
        windows_pfad = windows_pfad.parent
    innen = str(windows_pfad).lower().rstrip("\\")
    if _liegt_in(innen, windows_pfad.drive.lower() + "\\windows"):
        raise PfadFehler(UNGUELTIG)
    if any(_liegt_in(innen, str(PureWindowsPath(str(s))).lower()) for s in spielordner):
        raise PfadFehler(IM_SPIEL)
    hinweise = ["onedrive"] if any("onedrive" in t.lower() for t in windows_pfad.parts) else []
    return Path(str(windows_pfad)), hinweise


def _liegt_in(innen: str, ordner: str) -> bool:
    """Ist `innen` der Ordner selbst oder liegt darin (beides kleine Windows-Pfade)?"""
    ordner = ordner.rstrip("\\")
    return innen == ordner or innen.startswith(ordner + "\\")


def beschreibbar(pfad: Path, probe) -> None:
    """`PfadFehler` `ordner_fehlt`, wenn der Ordner fehlt, `keine_schreibrechte` ohne Recht.

    `probe(ordner) -> bool` ist die Schreibprobe der Einrichtung (Datei anlegen und loeschen).
    """
    if not pfad.is_dir():
        raise PfadFehler(FEHLT)
    if not probe(pfad):
        raise PfadFehler(KEIN_RECHT)

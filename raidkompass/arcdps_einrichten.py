"""Ein-Klick-Einrichtung ausfuehren und zuruecknehmen. `einrichten` prueft den Plan erneut, laedt
alle Dateien in einen Ladeordner, prueft sie und schreibt erst dann (alles oder nichts), mit
Sicherung je Datei; scheitert ein Schritt, wird der Lauf zurueckgenommen. Im Spielordner
entstehen nur die Dateien des Plans, nie Ordner. Absolute Pfade gehen nie in ein Ergebnis.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import secrets
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from kern.windows import dateiversion, prozess_laeuft

from raidkompass import arcdps_ini, arcdps_lage
from raidkompass.arcdps_lage import VersionsLeser
from raidkompass.arcdps_plan import (
    ERSETZEN,
    INI,
    NEU,
    Plan,
    Schritt,
    endzustand_ok,
    erlaubte_ziele,
)
from raidkompass.arcdps_quellen import (
    PRUEFUNG,
    TEILE,
    QuellFehler,
    QuellInfo,
    konfig_laden,
    rel_sicher,
    testbasis,
)
from raidkompass.dateien import atomar_schreiben, neu_schreiben
from raidkompass.gw2_ordner import KENNUNG, Ordner, ordner_id

OK, ABGELEHNT, FEHLER, RUECKGAENGIG = "ok", "abgelehnt", "fehler", "rueckgaengig"
VORSCHAU = "vorschau"
SPIEL_LAEUFT = "spiel_laeuft"
PLAN_FEHLER = "plan_fehler"
SCHREIBEN = "schreiben_fehlgeschlagen"
ZURUECK = "zuruecksetzen_fehlgeschlagen"
ENTFERNT = "datei_entfernt"
VERAENDERT = "veraendert"
SPIEL_FEHLT = "spiel_fehlt"
KEINE_RECHTE = "keine_schreibrechte"
KEINE_SICHERUNG = "keine_sicherung"
PROTOKOLL_DEFEKT = "protokoll_defekt"
ZIEL_UNSICHER = "ziel_unsicher"
# Der Server hat "Fuer mich einrichten" abgeschaltet.
ABGESCHALTET = "abgeschaltet"

NEU_ENDUNG = ".raidkompass-neu"
WURZEL, LADEN, SICHERUNG, ERLEDIGT, DEFEKT = "arcdps", "laden", "sicherung", "erledigt", "defekt"
PROTOKOLL = "protokoll.json"
SCHEMA = 2
SCHEMATA = (1, 2)  # Schema 1: Laeufe ohne `spiel_id`
LAEUFT, FERTIG = "laeuft", "fertig"
INI_TEILE = ("ini", "table_ini")
LAUFNAME = re.compile(r"\d{8}-\d{6}-\d{6}-[0-9a-f]{4}")
SICHERUNGSNAME = re.compile(r"\d{1,4}\.bak")
SHA256 = re.compile(r"[0-9a-f]{64}")
SPIEL_ID = KENNUNG
EINTRAG_FELDER = {"teil", "rel", "vorher", "nachher", "geaendert_ns", "zugriff_ns", "sicherung"}

Fortschritt = Callable[[str, str | None, int], None]
Lader = Callable[[QuellInfo, Path], Path]


@dataclass(frozen=True)
class Ergebnis:
    """Ausgang von `einrichten` oder `rueckgaengig`; `grund` ist der Code (None bei Erfolg). Nur
    `schritte` enthaelt relative Pfade, die Api gibt davon nie das Ziel weiter.
    """

    ergebnis: str
    grund: str | None = None
    schritte: tuple[Schritt, ...] = ()
    teile: tuple[str, ...] = ()
    veraendert: tuple[str, ...] = ()


class _Abbruch(Exception):
    """Interner Abbruch eines Laufs mit dem Code fuer das Ergebnis."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


# ---------------------------------------------------------------- Pruefungen


def ziel_sicher(spiel: Path, rel: str) -> bool:
    """Liegt `rel` sicher im Spielordner? Prueft `rel_sicher` und am echten Ordner, dass der
    aufgeloeste Pfad dort liegt; Verknuepfungen fallen so auf. Der Elternordner muss bestehen.
    """
    if not rel_sicher(rel):
        return False
    try:
        basis = spiel.resolve(strict=True)
        voll = (spiel / rel).resolve()
        innen = voll.relative_to(basis)
    except (OSError, RuntimeError, ValueError):
        return False
    gleich = [t.lower() for t in innen.parts] == [t.lower() for t in rel.split("\\")]
    return gleich and voll.parent.is_dir()


def _liegt_in(pfad: Path, ordner: Path) -> bool:
    """Liegt `pfad` (aufgeloest) in `ordner` oder ist er es? Fuer Lade- und Sicherungsordner."""
    try:
        pfad.resolve().relative_to(ordner.resolve())
    except ValueError:
        return False
    except (OSError, RuntimeError):
        return True  # Nicht aufloesbar: im Zweifel ablehnen.
    return True


def schreibprobe(ordner: Path) -> bool:
    """Darf hier geschrieben und geloescht werden? Die Probedatei traegt die Endung der
    Zwischendateien, damit ein Rest nach einem Absturz mit entfernt wird.
    """
    probe = ordner / f"probe-{secrets.token_hex(4)}{NEU_ENDUNG}"
    try:
        with probe.open("xb") as f:
            f.write(b"probe")
        probe.unlink()
    except OSError:
        return False
    return True


def _laeuft(spiel_laeuft: Callable[[], bool]) -> bool:
    """Laeuft das Spiel? Laesst es sich nicht feststellen, gilt es als laufend (nicht schreiben)."""
    try:
        return bool(spiel_laeuft())
    except OSError:
        return True


def _spiel_laeuft(kfg: dict) -> Callable[[], bool]:
    """Die echte Abfrage "laeuft das Spiel?" ueber die Prozessnamen aus der Konfig."""
    return lambda: prozess_laeuft(kfg["spiel_prozesse"])


def spiel_offen(spiel_laeuft: Callable[[], bool] | None, kfg: dict) -> bool:
    """Laeuft das Spiel (eingespeiste Abfrage oder die echte)? Unklar gilt als laufend."""
    return _laeuft(spiel_laeuft or _spiel_laeuft(kfg))


def spielordner(ordner: Ordner, umgebung: dict | None) -> Path | None:
    """Der Spielordner, in den geschrieben werden darf; None, wenn keiner. Mit Testhaken
    `GW2COACH_QUELLEN` zaehlt nur ein ausdruecklich gewaehlter Ordner, damit ein Test nie in den
    echten schreibt.
    """
    if ordner.spiel is None:
        return None
    if testbasis(umgebung) and ordner.quelle.get("spiel") != "einstellung":
        return None
    return ordner.spiel


# ---------------------------------------------------------------- Dateien


def _sha256(daten: bytes | None) -> str | None:
    """sha256 als Hex-Text; None fuer "keine Datei"."""
    return None if daten is None else hashlib.sha256(daten).hexdigest()


def _datei_hash(pfad: Path) -> str | None:
    """sha256 einer Datei oder None, wenn es sie nicht gibt (andere Lesefehler gehen weiter)."""
    try:
        with pfad.open("rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()
    except FileNotFoundError:
        return None


def _ablegen(ziel: Path, inhalt: bytes) -> None:
    """Ersetzt `ziel` in einem Zug ueber `<ziel>.<zufall>.raidkompass-neu`. Bleibt die Zwischendatei
    nach einem Absturz liegen, raeumt der naechste Lauf sie weg.
    """
    atomar_schreiben(ziel, inhalt, NEU_ENDUNG)


def _json_schreiben(pfad: Path, daten: dict) -> None:
    """Schreibt JSON ueber eine Zwischendatei: ein Absturz hinterlaesst nie ein halbes Protokoll."""
    atomar_schreiben(pfad, json.dumps(daten, indent=1).encode("utf8"))


def lauf_name() -> str:
    """Name eines Laufs: Zeit bis zur Mikrosekunde plus Zufall; sortiert wie die Zeit."""
    return f"{datetime.now():%Y%m%d-%H%M%S-%f}-{secrets.token_hex(2)}"


def _neuer_lauf_ordner(basis: Path, spiel: Path) -> Path:
    """Legt `basis/<lauf>` neu an (ein vorhandener Ordner bricht ab). Er darf nie im Spielordner
    liegen, auch nicht ueber eine Verknuepfung; geprueft wird vorher, damit dort kein leerer
    Ordner entsteht.
    """
    ordner = basis / lauf_name()
    if _liegt_in(ordner, spiel):
        raise _Abbruch(PLAN_FEHLER)
    try:
        basis.mkdir(parents=True, exist_ok=True)
        ordner.mkdir()
    except OSError as fehler:
        raise _Abbruch(SCHREIBEN) from fehler
    return ordner


def _reste_entfernen(spiel: Path, orte: set[str]) -> None:
    """Entfernt eigene Zwischendateien (`*.raidkompass-neu`) eines abgebrochenen Laufs. Nur in den
    genannten Ordnern (relativ, "" ist der Hauptordner), wenn sie sicher im Spielordner liegen,
    und nur Dateien mit genau dieser Endung.
    """
    for ort in orte:
        if ort and not ziel_sicher(spiel, ort):
            continue
        for rest in (spiel / ort).glob(f"*{NEU_ENDUNG}"):
            if rest.is_file() and not rest.is_symlink():
                with contextlib.suppress(OSError):
                    rest.unlink()


def _zielorte(kfg: dict) -> set[str]:
    """Alle Ordner, in die je geschrieben wird (relativ, "" ist der Hauptordner)."""
    return {rel.rpartition("\\")[0] for ziele in erlaubte_ziele(kfg).values() for rel in ziele}


# ---------------------------------------------------------------- Einrichten


def einrichten(
    plan: Plan,
    ordner: Ordner,
    daten: Path,
    quellen: dict[str, QuellInfo | None],
    laden: Lader,
    spiel_laeuft: Callable[[], bool] | None = None,
    version: VersionsLeser = dateiversion,
    fortschritt: Fortschritt | None = None,
    probe: Callable[[Path], bool] = schreibprobe,
    kfg: dict | None = None,
    umgebung: dict | None = None,
    freigabe: Callable[[], bool] | None = None,
) -> Ergebnis:
    """Fuehrt den Plan im Spielordner aus (Ablauf siehe Modultext). `freigabe()` fragt den
    Server-Abschalter vor jedem Download und vor dem Schreiben; ist er aus, endet der Lauf mit
    `abgeschaltet`, bevor im Spielordner etwas liegt.
    """
    kfg = kfg or konfig_laden(umgebung)
    spiel_laeuft = spiel_laeuft or _spiel_laeuft(kfg)
    melden = fortschritt or (lambda *_: None)
    if plan.abgelehnt:
        return Ergebnis(ABGELEHNT, plan.abgelehnt)
    spiel = spielordner(ordner, umgebung)
    if spiel is None:
        return Ergebnis(ABGELEHNT, SPIEL_FEHLT)
    if not plan.schritte:
        return Ergebnis(OK)

    melden("pruefen", None, 0)
    arbeit = daten / WURZEL
    if not _plan_gueltig(plan, spiel, quellen, version, kfg) or _liegt_in(arbeit, spiel):
        return Ergebnis(ABGELEHNT, PLAN_FEHLER)
    if _laeuft(spiel_laeuft):
        return Ergebnis(ABGELEHNT, SPIEL_LAEUFT)
    _reste_entfernen(spiel, _zielorte(kfg))
    if not all(probe((spiel / s.ziel).parent) for s in plan.schritte):
        return Ergebnis(ABGELEHNT, KEINE_RECHTE)

    ladeordner = None
    try:
        ladeordner = _neuer_lauf_ordner(arbeit / LADEN, spiel)
        inhalte = _alles_laden(plan, quellen, laden, ladeordner, melden, freigabe)
        if freigabe is not None and not freigabe():
            return Ergebnis(FEHLER, ABGESCHALTET)
        return _schreiben(plan, spiel, arbeit, inhalte, spiel_laeuft, melden, kfg)
    except _Abbruch as abbruch:
        return Ergebnis(FEHLER, abbruch.code)
    finally:
        if ladeordner is not None:
            shutil.rmtree(ladeordner, ignore_errors=True)


def _plan_gueltig(plan: Plan, spiel: Path, quellen: dict, version, kfg: dict) -> bool:
    """Ziele sicher und erlaubt (`endzustand_ok` mit der Lage von jetzt), Quellen passend."""
    for s in plan.schritte:
        if s.art not in (NEU, ERSETZEN, INI) or not ziel_sicher(spiel, s.ziel):
            return False
        if s.art == INI:
            if s.teil not in INI_TEILE or not s.aenderungen:
                return False
            continue
        info = quellen.get(s.teil)
        if s.teil not in TEILE or info is None or info.teil != s.teil or info.version != s.neu:
            return False
    if len({s.teil for s in plan.schritte}) != len(plan.schritte):
        return False
    return endzustand_ok(arcdps_lage.lesen(spiel, version), plan.schritte, kfg)


def _alles_laden(
    plan: Plan,
    quellen: dict,
    laden: Lader,
    ladeordner: Path,
    melden: Fortschritt,
    freigabe: Callable[[], bool] | None = None,
) -> dict[str, bytes]:
    """Laedt jede noetige Datei und gibt die geprueften Bytes je Teil zurueck. Der Hash wird nach
    dem Laden erneut geprueft, weil die Datei dazwischen auf der Platte lag; genau diese Bytes
    werden abgelegt.
    """
    downloads = [s for s in plan.schritte if s.art in (NEU, ERSETZEN)]
    dateien: dict[str, Path] = {}
    for i, s in enumerate(downloads):
        melden("laden", s.teil, 100 * i // len(downloads))
        if freigabe is not None and not freigabe():
            raise _Abbruch(ABGESCHALTET)
        try:
            dateien[s.teil] = laden(quellen[s.teil], ladeordner)
        except QuellFehler as fehler:
            raise _Abbruch(fehler.code) from fehler
        except OSError as fehler:
            raise _Abbruch(SCHREIBEN) from fehler
    melden("sicher_pruefen", None, 0)
    inhalte = {}
    for teil, pfad in dateien.items():
        info = quellen[teil]
        try:
            inhalt = pfad.read_bytes()
        except OSError as fehler:
            raise _Abbruch(PRUEFUNG) from fehler
        rechner = hashlib.new(info.hash_art, inhalt, usedforsecurity=False)
        if len(inhalt) > info.max_bytes or rechner.hexdigest() != info.hash:
            raise _Abbruch(PRUEFUNG)
        inhalte[teil] = inhalt
    return inhalte


def _schreiben(
    plan: Plan,
    spiel: Path,
    arbeit: Path,
    inhalte: dict[str, bytes],
    spiel_laeuft: Callable[[], bool],
    melden: Fortschritt,
    kfg: dict,
) -> Ergebnis:
    """Sichert und schreibt Schritt fuer Schritt; bei jedem Fehler wird der Lauf zurueckgenommen."""
    melden("sichern", None, 0)
    lauf = _neuer_lauf_ordner(arbeit / SICHERUNG, spiel)
    protokoll = {
        "schema": SCHEMA,
        "spiel_id": ordner_id(spiel),
        "zeit": datetime.now().isoformat(timespec="seconds"),
        "status": LAEUFT,
        "eintraege": [],
    }
    try:
        _json_schreiben(lauf / PROTOKOLL, protokoll)
    except OSError:
        # Noch nichts im Spielordner geschrieben: der leere Lauf verschwindet wieder.
        shutil.rmtree(lauf, ignore_errors=True)
        return Ergebnis(FEHLER, SCHREIBEN)
    try:
        for i, s in enumerate(plan.schritte):
            melden("einrichten", s.teil, 100 * i // len(plan.schritte))
            protokoll["eintraege"].append(
                _schritt_ausfuehren(s, i, spiel, lauf, inhalte, spiel_laeuft, protokoll)
            )
    except (_Abbruch, OSError, ValueError) as fehler:
        # ValueError kommt nur aus `arcdps_ini.setzen` (ungueltige Aenderung im Plan).
        if isinstance(fehler, _Abbruch):
            code = fehler.code
        else:
            code = SCHREIBEN if isinstance(fehler, OSError) else PLAN_FEHLER
        if code == SCHREIBEN and _laeuft(spiel_laeuft):
            code = SPIEL_LAEUFT  # Eine gesperrte Datei heisst meist: das Spiel wurde gestartet.
        # Den eigenen Lauf immer zuruecknehmen, auch wenn das Spiel inzwischen laeuft: Was davon
        # gesperrt ist, scheitert und bleibt fuer "Rueckgaengig" im Protokoll.
        zurueck = _zuruecknehmen(lauf, spiel, lambda: False, True, erlaubte_ziele(kfg))
        return Ergebnis(FEHLER, code if zurueck.ergebnis == RUECKGAENGIG else ZURUECK)
    protokoll["status"] = FERTIG
    # Alles liegt richtig; scheitert nur dieser Vermerk, steht der Lauf als unterbrochen da und
    # bleibt mit "Rueckgaengig" zuruecknehmbar. Kein Grund, den Erfolg zu verschweigen.
    with contextlib.suppress(OSError):
        _json_schreiben(lauf / PROTOKOLL, protokoll)
    _alte_entfernen(
        arbeit / SICHERUNG,
        kfg["sicherungen_behalten"],
        erlaubte_ziele(kfg),
        unterbrochene_schonen=True,
    )
    melden("einrichten", None, 100)
    return Ergebnis(OK, schritte=plan.schritte, teile=tuple(s.teil for s in plan.schritte))


def _schritt_ausfuehren(
    s: Schritt,
    nummer: int,
    spiel: Path,
    lauf: Path,
    inhalte: dict[str, bytes],
    spiel_laeuft: Callable[[], bool],
    protokoll: dict,
) -> dict:
    """Ein Schritt: sichern, protokollieren, ablegen, Hash nachpruefen. Der Protokolleintrag steht
    vor dem Ersetzen auf der Platte, so laesst sich auch ein Absturz dazwischen zuruecknehmen.
    """
    if _laeuft(spiel_laeuft):
        raise _Abbruch(SPIEL_LAEUFT)
    if not ziel_sicher(spiel, s.ziel):
        raise _Abbruch(PLAN_FEHLER)
    ziel = spiel / s.ziel
    vorhanden = ziel.is_file()
    if (s.art == NEU) == vorhanden:
        raise _Abbruch(PLAN_FEHLER)  # Seit dem Planen angelegt oder verschwunden.
    stand = ziel.stat() if vorhanden else None
    alt = ziel.read_bytes() if vorhanden else None
    inhalt = arcdps_ini.setzen(alt, list(s.aenderungen)) if s.art == INI else inhalte[s.teil]
    eintrag = {
        "teil": s.teil,
        "rel": s.ziel,
        "vorher": _sha256(alt),
        "nachher": _sha256(inhalt),
        "geaendert_ns": stand.st_mtime_ns if stand else None,
        "zugriff_ns": stand.st_atime_ns if stand else None,
        "sicherung": f"{nummer}.bak" if vorhanden else None,
    }
    if alt is not None:
        neu_schreiben(lauf / eintrag["sicherung"], alt)
    _json_schreiben(
        lauf / PROTOKOLL, {**protokoll, "eintraege": [*protokoll["eintraege"], eintrag]}
    )
    _ablegen(ziel, inhalt)
    if _datei_hash(ziel) != eintrag["nachher"]:
        raise _Abbruch(ENTFERNT)
    return eintrag


# ---------------------------------------------------------------- Rueckgaengig


def laeufe(
    daten: Path, kfg: dict | None = None, spiel_id: str | None = None, alt_id: str | None = None
) -> list[dict]:
    """Zuruecknehmbare Laeufe, neuester zuerst, ohne Pfade. `status`: `fertig`, `laeuft`
    (abgebrochen oder aktiv) oder `defekt` (Protokoll unlesbar). Mit `spiel_id` nur die Laeufe
    dieses Ordners.
    """
    erlaubt = erlaubte_ziele(kfg)
    ergebnis = []
    for lauf in _lauf_ordner(daten / WURZEL / SICHERUNG):
        zeit, status, teile, lauf_spiel = _status(lauf, erlaubt, alt_id)
        if spiel_id is not None and lauf_spiel != spiel_id:
            continue
        ergebnis.append(
            {
                "name": lauf.name,
                "zeit": zeit,
                "status": status,
                "teile": teile,
                "spiel_id": lauf_spiel,
            }
        )
    return ergebnis


def _status(
    lauf: Path, erlaubt: dict[str, set[str]], alt_id: str | None = None
) -> tuple[str | None, str, list[str], str | None]:
    """(zeit, status, teile, spiel_id) eines Laufs. Liest so streng wie "Rueckgaengig", damit die
    Karte nie `fertig` zeigt, was das Zuruecknehmen als defekt beiseitelegt.
    """
    try:
        protokoll = _protokoll_lesen(lauf, erlaubt)
    except ValueError:
        return None, DEFEKT, [], None
    teile = list(dict.fromkeys(e["teil"] for e in protokoll["eintraege"]))
    return protokoll["zeit"], protokoll["status"], teile, protokoll.get("spiel_id", alt_id)


def rueckgaengig(
    ordner: Ordner,
    daten: Path,
    bestaetigt: bool = False,
    spiel_laeuft: Callable[[], bool] | None = None,
    kfg: dict | None = None,
    umgebung: dict | None = None,
    alt_id: str | None = None,
) -> Ergebnis:
    """Nimmt den neuesten Lauf dieses Spielordners zurueck, nur bei geschlossenem Spiel. Seither
    geaenderte Dateien meldet es als `veraendert` und stellt sie nur mit `bestaetigt` zurueck;
    ein unsicheres Protokoll wird beiseite gelegt.
    """
    kfg = kfg or konfig_laden(umgebung)
    spiel_laeuft = spiel_laeuft or _spiel_laeuft(kfg)
    try:
        spiel, offen = _offene_laeufe(ordner, daten, umgebung, alt_id, kfg)
    except _Abbruch as abbruch:
        return Ergebnis(ABGELEHNT, abbruch.code)
    if _laeuft(spiel_laeuft):
        return Ergebnis(ABGELEHNT, SPIEL_LAEUFT)
    _reste_entfernen(spiel, _zielorte(kfg))
    erlaubt = erlaubte_ziele(kfg)
    ergebnis = _zuruecknehmen(offen[0], spiel, spiel_laeuft, bestaetigt, erlaubt)
    _alte_entfernen(
        daten / WURZEL / SICHERUNG / ERLEDIGT, kfg["sicherungen_behalten"], erlaubt, False
    )
    return ergebnis


def vorschau_alles(
    ordner: Ordner,
    daten: Path,
    kfg: dict | None = None,
    umgebung: dict | None = None,
    alt_id: str | None = None,
) -> Ergebnis:
    """Was "alles zuruecknehmen" taete, ohne zu schreiben: `teile` kommen zurueck, `veraendert`
    ginge verloren. So fragt die Seite einmal vor allem statt mitten im Zuruecknehmen.
    """
    kfg = kfg or konfig_laden(umgebung)
    try:
        spiel, offen = _offene_laeufe(ordner, daten, umgebung, alt_id, kfg)
    except _Abbruch as abbruch:
        return Ergebnis(ABGELEHNT, abbruch.code)
    erlaubt = erlaubte_ziele(kfg)
    # Hash jeder Datei nach den schon durchgespielten (neueren) Laeufen, sonst der auf der Platte.
    stand: dict[str, str | None] = {}

    def jetzt(rel: str) -> str | None:
        return stand[rel] if rel in stand else _datei_hash(spiel / rel)

    teile, veraendert = [], []
    for lauf in offen:
        try:
            eintraege = _protokoll_lesen(lauf, erlaubt)["eintraege"]
        except ValueError:
            continue
        if not all(ziel_sicher(spiel, e["rel"]) for e in eintraege):
            return Ergebnis(FEHLER, ZIEL_UNSICHER)
        veraendert += _einordnen(eintraege, jetzt)[1]
        teile += [e["teil"] for e in reversed(eintraege)]
        stand.update((e["rel"], e["vorher"]) for e in reversed(eintraege))
    return Ergebnis(
        VORSCHAU, teile=tuple(dict.fromkeys(teile)), veraendert=tuple(dict.fromkeys(veraendert))
    )


def _offene_laeufe(
    ordner: Ordner, daten: Path, umgebung: dict | None, alt_id: str | None, kfg: dict
) -> tuple[Path, list[Path]]:
    """(Spielordner, offene Laeufe dieses Ordners, neueste zuerst). Ein defekter Lauf zaehlt mit,
    solange er der neueste ist, damit "Rueckgaengig" ihn beiseite legt.
    """
    spiel = spielordner(ordner, umgebung)
    if spiel is None:
        raise _Abbruch(SPIEL_FEHLT)
    eigene = ordner_id(spiel)
    erlaubt = erlaubte_ziele(kfg)
    offen = []
    for i, lauf in enumerate(_lauf_ordner(daten / WURZEL / SICHERUNG)):
        _, status, _, lauf_spiel = _status(lauf, erlaubt, alt_id)
        if lauf_spiel == eigene or (status == DEFEKT and i == 0):
            offen.append(lauf)
    if not offen:
        raise _Abbruch(KEINE_SICHERUNG)
    return spiel, offen


def _einordnen(
    eintraege: list[dict], hash_jetzt: Callable[[str], str | None]
) -> tuple[list[dict], list[str]]:
    """(zurueck, veraendert) fuer die Eintraege eines Laufs, rueckwaerts: Hash jetzt = nachher ->
    zurueck; = vorher -> nichts; sonst zurueck und `veraendert`.
    """
    zurueck, veraendert = [], []
    for e in reversed(eintraege):
        jetzt = hash_jetzt(e["rel"])
        if jetzt != e["nachher"] and jetzt == e["vorher"]:
            continue
        if jetzt != e["nachher"]:
            veraendert.append(e["teil"])
        zurueck.append(e)
    return zurueck, veraendert


def _zuruecknehmen(
    lauf: Path,
    spiel: Path,
    spiel_laeuft: Callable[[], bool],
    bestaetigt: bool,
    erlaubt: dict[str, set[str]],
) -> Ergebnis:
    """Stellt einen Lauf zurueck und verschiebt ihn nach `erledigt` (Regeln bei `rueckgaengig`)."""
    try:
        eintraege = _protokoll_lesen(lauf, erlaubt)["eintraege"]
    except ValueError:
        with contextlib.suppress(OSError):
            _verschieben(lauf, DEFEKT)
        return Ergebnis(FEHLER, PROTOKOLL_DEFEKT)
    if not all(ziel_sicher(spiel, e["rel"]) for e in eintraege):
        # Der Spielordner hat sich veraendert (z. B. `addons` ist jetzt eine Verknuepfung): nichts
        # schreiben, den Lauf aber behalten, damit er nach dem Aufraeumen zuruecknehmbar bleibt.
        return Ergebnis(FEHLER, ZIEL_UNSICHER)
    try:
        zurueck, veraendert = _einordnen(eintraege, lambda rel: _datei_hash(spiel / rel))
        if veraendert and not bestaetigt:
            return Ergebnis(FEHLER, VERAENDERT, veraendert=tuple(dict.fromkeys(veraendert)))
        for e in zurueck:
            if _laeuft(spiel_laeuft):
                return Ergebnis(FEHLER, SPIEL_LAEUFT)
            _eintrag_zurueck(e, spiel, lauf)
        _verschieben(lauf, ERLEDIGT)
    except OSError:
        return Ergebnis(FEHLER, ZURUECK)
    return Ergebnis(RUECKGAENGIG, teile=tuple(dict.fromkeys(e["teil"] for e in eintraege)))


def _eintrag_zurueck(e: dict, spiel: Path, lauf: Path) -> None:
    """Stellt eine Datei zurueck: Bytes aus der Sicherung, Aenderungszeit wie vorher, oder weg."""
    ziel = spiel / e["rel"]
    if not ziel_sicher(spiel, e["rel"]):
        raise OSError("Ziel nicht mehr sicher")
    if e["vorher"] is None:
        ziel.unlink(missing_ok=True)
        return
    inhalt = (lauf / e["sicherung"]).read_bytes()
    if _sha256(inhalt) != e["vorher"]:
        raise OSError("Sicherung beschaedigt")
    _ablegen(ziel, inhalt)
    os.utime(ziel, ns=(e["zugriff_ns"], e["geaendert_ns"]))
    if _datei_hash(ziel) != e["vorher"]:
        raise OSError("Datei nach dem Zuruecksetzen anders")


def _protokoll_lesen(lauf: Path, erlaubt: dict[str, set[str]]) -> dict:
    """Das ganze Protokoll; ValueError, wenn es unlesbar ist oder ein Wert nicht passt. Es liegt im
    Datenordner und ist fremde Eingabe: Pfade muessen `rel_sicher` bestehen und erlaubte Ziele
    sein, Sicherungen feste Namen haben.
    """
    try:
        protokoll = json.loads((lauf / PROTOKOLL).read_text(encoding="utf8"))
    except (OSError, ValueError, RecursionError) as fehler:
        raise ValueError("Protokoll unlesbar") from fehler
    if not isinstance(protokoll, dict) or protokoll.get("schema") not in SCHEMATA:
        raise ValueError("Schema")
    if protokoll["schema"] >= 2 and not (
        isinstance(protokoll.get("spiel_id"), str) and SPIEL_ID.fullmatch(protokoll["spiel_id"])
    ):
        raise ValueError("spiel_id")
    if protokoll.get("status") not in (FERTIG, LAEUFT) or not isinstance(
        protokoll.get("zeit"), str
    ):
        raise ValueError("Kopf")
    eintraege = protokoll.get("eintraege")
    if not isinstance(eintraege, list):
        raise ValueError("eintraege")
    for e in eintraege:
        if not (isinstance(e, dict) and set(e) == EINTRAG_FELDER and _eintrag_ok(e, lauf, erlaubt)):
            raise ValueError("Eintrag")
    return protokoll


def _eintrag_ok(e: dict, lauf: Path, erlaubt: dict[str, set[str]]) -> bool:
    """Prueft einen Protokolleintrag Feld fuer Feld; jeder Typ ist moeglich (fremde Eingabe)."""
    if not isinstance(e["teil"], str) or e["teil"] not in erlaubt or not isinstance(e["rel"], str):
        return False
    if e["rel"].lower() not in erlaubt[e["teil"]]:
        return False
    if not rel_sicher(e["rel"]):
        return False
    if not (isinstance(e["nachher"], str) and SHA256.fullmatch(e["nachher"])):
        return False
    if e["vorher"] is None:
        return e["sicherung"] is None
    zeiten_ok = all(
        isinstance(e[n], int) and not isinstance(e[n], bool) and e[n] >= 0
        for n in ("geaendert_ns", "zugriff_ns")
    )
    return (
        isinstance(e["vorher"], str)
        and bool(SHA256.fullmatch(e["vorher"]))
        and zeiten_ok
        and isinstance(e["sicherung"], str)
        and bool(SICHERUNGSNAME.fullmatch(e["sicherung"]))
        and (lauf / e["sicherung"]).is_file()
    )


def _lauf_ordner(basis: Path) -> list[Path]:
    """Ordner der Laeufe (feste Namensform), neuester zuerst; ohne `erledigt` und `defekt`."""
    if not basis.is_dir():
        return []
    gefunden = [p for p in basis.iterdir() if p.is_dir() and LAUFNAME.fullmatch(p.name)]
    return sorted(gefunden, key=lambda p: p.name, reverse=True)


def _verschieben(lauf: Path, wohin: str) -> None:
    """Verschiebt einen Lauf nach `sicherung\\erledigt` bzw. `sicherung\\defekt`."""
    ziel = lauf.parent / wohin
    ziel.mkdir(exist_ok=True)
    os.replace(lauf, ziel / lauf.name)


def _alte_entfernen(
    basis: Path, behalten: int, erlaubt: dict[str, set[str]], unterbrochene_schonen: bool
) -> None:
    """Behaelt je Spielordner die neuesten `behalten` Laeufe, aeltere werden geloescht. Ein
    unterbrochener Lauf bleibt immer liegen, weil er der einzige Weg ist, eine halb eingerichtete
    Installation zurueckzunehmen.
    """
    gezaehlt: dict[str | None, int] = {}
    for i, alt in enumerate(_lauf_ordner(basis)):
        _, status, _, lauf_spiel = _status(alt, erlaubt)
        if status != DEFEKT:
            gezaehlt[lauf_spiel] = gezaehlt.get(lauf_spiel, 0) + 1
        if (i if status == DEFEKT else gezaehlt[lauf_spiel] - 1) < behalten:
            continue
        status = status if unterbrochene_schonen else None
        if status == LAEUFT:
            continue
        if status == DEFEKT:
            with contextlib.suppress(OSError):
                _verschieben(alt, DEFEKT)
            continue
        shutil.rmtree(alt, ignore_errors=True)

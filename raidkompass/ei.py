"""Elite Insights (EI) aufrufen, eine einzige Stelle fuer Raidkompass und Werkzeuge. Aufruf von
Hand: `python -m raidkompass.ei <log> [<log> ...]` Die EI-Kommandozeile gibt auch bei abgelehnten
Logs Exit-Code 0; Erfolg heisst: `Processed - {...}` meldet `"parsed":true` und die Datei aus
`generatedFiles` liegt da. Prozesse laufen unsichtbar mit niedriger Prioritaet, damit das Spiel
nicht ruckelt.
"""

from __future__ import annotations

import gzip
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from kern.windows import ohne_fenster

from raidkompass.konfig import konfig_datei, konfig_pfad
from raidkompass.pfade import exe_inhalt, ist_exe, werkzeuge_ordner

EI_EXE = "GuildWars2EliteInsights-CLI.exe"
ZEILE_PRAEFIX = "Processed - "
# Stand der EI-Ausgabe: 1 ohne Phasen, 2 mit Phasen. Steht in `logs.cache_stand`; aeltere Caches
# bereitet `aufbereiten.py` neu auf.
CACHE_STAND = 2

# Grund-Codes wie bei den Ereignissen `log_problem`.
ZU_KURZ = "zu_kurz"
KEINE_ZIELE = "keine_ziele"
EI_FEHLER = "ei_fehler"
ZEITLIMIT = "zeitlimit"
DEFEKT = "defekt"

# Meldungstexte von EI, an denen eine Ablehnung (kein Fehler) erkannt wird. Die Texte stammen aus
# den aufgezeichneten Ausgaben in tests/daten/gw2/ei_ausgabe.jsonl.
ABLEHNUNGEN = (
    ("No Targets found", KEINE_ZIELE),
    ("No valid targets found for phases", KEINE_ZIELE),  # Harvest Temple
    ("Log is too short", ZU_KURZ),
)

Aufruf = Callable[..., subprocess.CompletedProcess]


@dataclass(frozen=True)
class EiErgebnis:
    """Ausgang eines Logs: `ok`, `abgelehnt` (erwartet, nicht wiederholen) oder `fehler`."""

    log: Path
    status: str
    grund: str = ""
    json_datei: Path | None = None
    ms: int = 0


def ei_exe(version: str | None = None) -> Path | None:
    """Sucht die EI-Exe: erst im Exe-Paket (`ei/`), dann in `.werkzeuge/ei/<version>/`."""
    version = version or konfig_datei("app.json")["ei_version"]
    kandidat = (
        exe_inhalt() / "ei" / EI_EXE if ist_exe() else werkzeuge_ordner() / "ei" / version / EI_EXE
    )
    return kandidat if kandidat.is_file() else None


def konfig_text(ausgabe: Path, vorlage: str | None = None) -> str:
    """Setzt den Ausgabeordner in die Vorlage (`konfig/ei.conf.vorlage`) ein."""
    if vorlage is None:
        vorlage = konfig_pfad("ei.conf.vorlage").read_text(encoding="utf8")
    return vorlage.replace("{out}", str(ausgabe))


def statuszeilen(text: str) -> list[dict]:
    """Alle `Processed - {...}`-Zeilen der EI-Ausgabe als dict. Defekte Zeilen fallen weg."""
    ergebnis = []
    for zeile in text.splitlines():
        if not zeile.startswith(ZEILE_PRAEFIX):
            continue
        try:
            eintrag = json.loads(zeile[len(ZEILE_PRAEFIX) :])
        except json.JSONDecodeError:
            continue
        if isinstance(eintrag, dict):
            ergebnis.append(eintrag)
    return ergebnis


def json_lesen(pfad: Path) -> dict:
    """Liest eine EI-JSON-Datei, auch `.json.gz` (CompressRaw)."""
    if str(pfad).endswith(".gz"):
        with gzip.open(pfad, "rt", encoding="utf8") as f:
            return json.load(f)
    return json.loads(Path(pfad).read_text(encoding="utf8"))


def json_gz(pfad: Path) -> bytes:
    """Inhalt einer EI-Ausgabe gzip-gepackt, wie er im Cache liegt (CompressRaw liefert ihn so)."""
    roh = Path(pfad).read_bytes()
    return roh if str(pfad).endswith(".gz") else gzip.compress(roh)


def _schluessel(pfad: str | Path) -> str:
    """Vergleichsform eines Pfads (EI druckt den Pfad so, wie er uebergeben wurde)."""
    return os.path.normcase(os.path.abspath(pfad))


def _ergebnis(log: Path, zeile: dict | None, ms_gesamt: int) -> EiErgebnis:
    """Urteilt ueber ein Log anhand seiner Statuszeile und der erzeugten Datei."""
    if zeile is None:
        return EiErgebnis(log, "fehler", EI_FEHLER, None, ms_gesamt)
    ms = int(zeile.get("elapsed") or 0)
    if not zeile.get("parsed"):
        status = str(zeile.get("status") or "")
        for muster, grund in ABLEHNUNGEN:
            if muster in status:
                return EiErgebnis(log, "abgelehnt", grund, None, ms)
        return EiErgebnis(log, "fehler", EI_FEHLER, None, ms)
    for name in zeile.get("generatedFiles") or []:
        if name.endswith((".json", ".json.gz")) and Path(name).is_file():
            return EiErgebnis(log, "ok", "", Path(name), ms)
    return EiErgebnis(log, "fehler", EI_FEHLER, None, ms)


def ei_starten(
    logs: Sequence[Path],
    exe: Path,
    ausgabe: Path,
    timeout_s: float,
    aufruf: Aufruf = subprocess.run,
) -> subprocess.CompletedProcess:
    """Startet EI unsichtbar fuer die Logs und gibt den rohen Prozessausgang zurueck;
    `subprocess.TimeoutExpired` und `OSError` gehen unveraendert weiter.
    """
    ausgabe.mkdir(parents=True, exist_ok=True)
    konf = ausgabe / "ei.conf"
    konf.write_text(konfig_text(ausgabe), encoding="utf8")
    return aufruf(
        [str(exe), "-c", str(konf), *[str(p) for p in logs]],
        creationflags=ohne_fenster(),
        capture_output=True,
        text=True,
        encoding="utf8",
        errors="replace",
        timeout=timeout_s,
    )


def ei_aufrufen(
    logs: Sequence[Path],
    exe: Path,
    ausgabe: Path,
    timeout_je_log_s: float,
    aufruf: Aufruf = subprocess.run,
) -> list[EiErgebnis]:
    """Ein EI-Prozess fuer mehrere Logs; Ergebnisse in Reihenfolge von `logs`. `aufruf` ist
    austauschbar, damit Tests ohne echtes EI laufen.
    """
    logs = [Path(p) for p in logs]
    start = time.monotonic()
    try:
        lauf = ei_starten(logs, exe, ausgabe, timeout_je_log_s * max(len(logs), 1), aufruf)
    except subprocess.TimeoutExpired:
        return [EiErgebnis(p, "fehler", ZEITLIMIT) for p in logs]
    except OSError:
        return [EiErgebnis(p, "fehler", EI_FEHLER) for p in logs]
    ms_gesamt = int((time.monotonic() - start) * 1000)
    nach_pfad = {_schluessel(z.get("fileName") or ""): z for z in statuszeilen(lauf.stdout or "")}
    return [_ergebnis(p, nach_pfad.get(_schluessel(p)), ms_gesamt) for p in logs]


def gruppen(logs: Sequence[Path], prozesse: int, je_aufruf: int) -> list[list[Path]]:
    """Teilt Logs auf: gleichmaessig auf `prozesse`, aber nie mehr als `je_aufruf` je Gruppe."""
    logs = list(logs)
    if not logs:
        return []
    groesse = min(je_aufruf, max(1, -(-len(logs) // max(prozesse, 1))))
    return [logs[i : i + groesse] for i in range(0, len(logs), groesse)]


def prozesse_anzahl(maximum: int, kerne: int | None = None) -> int:
    """Anzahl paralleler EI-Prozesse: hoechstens `maximum`, hoechstens die Haelfte der Kerne."""
    kerne = kerne or os.cpu_count() or 2
    return max(1, min(maximum, kerne // 2))


def ei_stapel(
    logs: Sequence[Path],
    exe: Path,
    arbeitsordner: Path,
    prozesse: int | None = None,
    je_aufruf: int | None = None,
    timeout_je_log_s: float | None = None,
    aufruf: Aufruf = subprocess.run,
) -> list[EiErgebnis]:
    """Viele Logs auswerten: gebuendelte Aufrufe, mehrere Prozesse, je Gruppe ein Unterordner;
    Standardwerte aus `app.json` (Block `import`).
    """
    einstellung = konfig_datei("app.json")["import"]
    prozesse = prozesse or prozesse_anzahl(einstellung["ei_prozesse_max"])
    je_aufruf = je_aufruf or einstellung["logs_je_aufruf"]
    timeout_je_log_s = timeout_je_log_s or einstellung["ei_timeout_s"]
    teile = gruppen(logs, prozesse, je_aufruf)
    if not teile:
        return []

    def lauf(nummer_teil):
        nummer, teil = nummer_teil
        return ei_aufrufen(teil, exe, arbeitsordner / f"g{nummer:03d}", timeout_je_log_s, aufruf)

    with ThreadPoolExecutor(max_workers=prozesse) as pool:
        ergebnisse = list(pool.map(lauf, enumerate(teile)))
    return [e for teil in ergebnisse for e in teil]


def main(argv: Sequence[str] | None = None) -> int:
    """Kommandozeile: wertet Logs in einen Wegwerf-Ordner aus und druckt den Status."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print("Aufruf: python -m raidkompass.ei <log> [<log> ...]")
        return 2
    exe = ei_exe()
    if exe is None:
        print("EI fehlt: python -m raidkompass.werkzeuge.ei_bauen")
        return 1
    arbeit = Path(tempfile.mkdtemp(prefix="ei_"))
    try:
        for e in ei_stapel([Path(p) for p in argv], exe, arbeit):
            print(f"{e.status:10} {e.grund or '-':12} {e.ms:6} ms  {e.log.name}")
    finally:
        shutil.rmtree(arbeit, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

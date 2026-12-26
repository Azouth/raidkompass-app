"""Latenz-Messung: Dauer vom Logende bis zur sichtbaren Seite. Je Messpunkt eine Zeile in
`<daten>/logs/latenz.jsonl`, nur Zeitstempel, Nummern und feste Woerter. Die Datei bleibt lokal.
Die Messung ist still: Schreibfehler werden verschluckt. Python stempelt `t` selbst (eine Uhr
fuer alle Punkte).
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Iterable
from pathlib import Path

from raidkompass.dateien import atomar_schreiben, ersetzen
from raidkompass.import_dienst import LogErgebnis

DATEI = "latenz.jsonl"
KAPUTT = "latenz.jsonl.kaputt"
BROWSER_ARTEN = ("erkannt", "gezeichnet", "sichtbar")
UNBEKANNTE_SEITE = "andere"
# Obergrenze je Zeile (grosszuegig); eine Datei weit darueber ist keine von uns.
ZEILE_MAX_BYTES = 512
KAMPF_ID_MAX = 2**31


class Latenz:
    """Schreibt die Messpunkte; ein Objekt je App (Thread-sicher: Takt und Bruecke getrennt)."""

    def __init__(
        self,
        ordner: str | Path,
        cfg: dict,
        jetzt: Callable[[], float] = time.time,
    ) -> None:
        self.an = bool(cfg["an"])
        self._max = int(cfg["max_zeilen"])
        self._seiten = frozenset(cfg["seiten"])
        self._pfad = Path(ordner) / "logs" / DATEI
        self._jetzt = jetzt
        self._zeilen: int | None = None  # beim ersten Schreiben gezaehlt
        self._sperre = threading.Lock()

    def jetzt(self) -> float:
        """Die Uhr der Messung (Sekunden seit 1970), damit der Takt dieselbe benutzt."""
        return self._jetzt()

    def fertig(self, ergebnisse: Iterable[LogErgebnis], durchlauf_t: float) -> None:
        """Je neuem, fertig ausgewertetem Log eine Zeile; alte Logs und Fehler nicht."""
        if not self.an:
            return
        ergebnisse = list(ergebnisse)
        t = self._jetzt()
        for e in ergebnisse:
            if e.neu and e.status == "fertig" and e.kampf_id is not None:
                self._schreiben(
                    {
                        "t": round(t, 3),
                        "art": "fertig",
                        "log_id": e.log_id,
                        "kampf_id": e.kampf_id,
                        "durchlauf_t": round(durchlauf_t, 3),
                        "paket": len(ergebnisse),
                    }
                )

    def browser(self, art: object, seite: object, kampf_id: object, sichtbar: object) -> bool:
        """Messpunkt aus der Oberflaeche; verwirft alles ausserhalb der festen Liste (False)."""
        if not self.an or art not in BROWSER_ARTEN:
            return False
        eintrag: dict = {"t": round(self._jetzt(), 3), "art": art}
        if art != "sichtbar":
            if not _ganzzahl(kampf_id) or not isinstance(sichtbar, bool):
                return False
            eintrag["kampf_id"] = kampf_id
            eintrag["seite"] = (
                seite if isinstance(seite, str) and seite in self._seiten else UNBEKANNTE_SEITE
            )
            eintrag["sichtbar"] = sichtbar
        self._schreiben(eintrag)
        return True

    def _schreiben(self, eintrag: dict) -> None:
        """Haengt eine Zeile an (kuerzt vorher bei voller Datei); Fehler werden verschluckt."""
        zeile = json.dumps(eintrag, separators=(",", ":")) + "\n"
        with self._sperre:
            try:
                self._pfad.parent.mkdir(parents=True, exist_ok=True)
                if self._zeilen is None:
                    self._zeilen = self._zaehlen()
                if self._zeilen >= self._max:
                    self._kuerzen()
                with self._pfad.open("a", encoding="utf8", newline="\n") as f:
                    f.write(zeile)
                self._zeilen += 1
            except (OSError, UnicodeDecodeError):
                self._zeilen = None  # beim naechsten Mal neu zaehlen (und ggf. beiseitelegen)

    def _zaehlen(self) -> int:
        """Zeilen der Datei; eine unlesbare oder viel zu grosse Datei wird beiseitegelegt."""
        if not self._pfad.is_file():
            return 0
        if self._pfad.stat().st_size > self._max * ZEILE_MAX_BYTES:
            return self._beiseite()
        try:
            return len(self._pfad.read_text(encoding="utf8").splitlines())
        except UnicodeDecodeError:
            return self._beiseite()

    def _beiseite(self) -> int:
        """Legt die Datei als `latenz.jsonl.kaputt` beiseite (eine Kopie) und beginnt leer."""
        ersetzen(self._pfad, self._pfad.with_name(KAPUTT))
        return 0

    def _kuerzen(self) -> None:
        """Behaelt die neuere Haelfte der Zeilen (atomar), damit die Datei begrenzt bleibt."""
        zeilen = self._pfad.read_text(encoding="utf8").splitlines()[-(self._max // 2) :]
        atomar_schreiben(self._pfad, ("\n".join(zeilen) + "\n").encode("utf8"))
        self._zeilen = len(zeilen)


def _ganzzahl(wert: object) -> bool:
    """Eine Kampfnummer: ganze Zahl (kein Wahrheitswert), nicht negativ, nicht absurd gross."""
    return isinstance(wert, int) and not isinstance(wert, bool) and 0 <= wert < KAMPF_ID_MAX

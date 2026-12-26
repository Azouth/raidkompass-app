"""JSON-Zwischenspeicher mit Frist, Fehlersperre und Neuladen im Hintergrund, geteilt von Wingman
und GW2-Client. Veraltete Daten bleiben nutzbar, bis frische da sind; ein Fehlschlag sperrt neue
Versuche `fehler_ttl_s` lang. `neu_beginnen` (z. B. neuer GW2-Schluessel) verwirft laufende
Abrufe, damit Daten des alten Schluessels nicht im Speicher des neuen landen.
"""

from __future__ import annotations

import json
import logging
import math
import threading
import time
from collections.abc import Callable
from pathlib import Path

from raidkompass.abruf_fehler import AbrufFehler
from raidkompass.dateien import atomar_schreiben

log = logging.getLogger("raidkompass")

Pruefung = Callable[[object], bool]


class Zwischenspeicher:
    """Cache-Eintraege je Name in einem Ordner; `art` benennt Threads und Protokollzeilen."""

    def __init__(
        self,
        ordner: str | Path,
        fehler_ttl_s: float,
        uhr: Callable[[], float] = time.time,
        art: str = "abruf",
    ):
        self.ordner = Path(ordner)
        self.fehler_ttl_s = fehler_ttl_s
        self._uhr = uhr
        self._art = art
        self._sperre = threading.Lock()
        self._laeufe: dict[str, threading.Thread] = {}
        self._generation = 0

    @property
    def generation(self) -> int:
        """Zaehler von `neu_beginnen`; ein Abruf merkt ihn sich beim Start."""
        return self._generation

    def neu_beginnen(self) -> None:
        """Alles, was bis jetzt begonnen hat, gilt als veraltet und schreibt nicht mehr."""
        with self._sperre:
            self._generation += 1

    # ------------------------------------------------------------ Dateien

    def datei(self, name: str) -> Path:
        """Pfad des Eintrags `name` (der Aufrufer sorgt fuer harmlose Namen)."""
        return self.ordner / f"{name}.json"

    def lesen(self, name: str, gueltig: Pruefung | None = None) -> dict | None:
        """Cache-Eintrag; eine kaputte oder von `gueltig` abgelehnte Datei gilt als fehlend (der
        naechste Abruf ersetzt sie).
        """
        try:
            eintrag = json.loads(self.datei(name).read_text(encoding="utf8"))
        except (OSError, ValueError, RecursionError):
            return None
        if not isinstance(eintrag, dict) or not isinstance(eintrag.get("geholt"), (int, float)):
            return None
        if gueltig and "daten" in eintrag and not gueltig(eintrag["daten"]):
            return None
        return eintrag

    def schreiben(self, name: str, eintrag: dict) -> None:
        """Atomar, damit ein Abbruch nie eine halbe Datei hinterlaesst."""
        self.ordner.mkdir(parents=True, exist_ok=True)
        atomar_schreiben(self.datei(name), json.dumps(eintrag, ensure_ascii=False).encode("utf8"))

    # ------------------------------------------------------------ Bewerten und Auffrischen

    def bewerten(
        self, eintrag: dict | None, ttl_s: float, frisch_ab: float = -math.inf
    ) -> tuple[object, bool, str | None]:
        """(Daten oder None, Abruf noetig, Fehlercode) eines Cache-Eintrags. `frisch_ab`: was vorher
        geholt oder versucht wurde, gilt als veraltet (Knopf "Aktualisieren"), die Daten bleiben
        bis zum neuen Abruf sichtbar.
        """
        jetzt = self._uhr()
        if eintrag is None:
            return None, True, None
        daten = eintrag.get("daten")
        frisch = (
            jetzt - eintrag["geholt"] < ttl_s
            and eintrag["geholt"] >= frisch_ab
            and "daten" in eintrag
        )
        versucht = eintrag.get("versucht")
        gesperrt = (
            isinstance(versucht, (int, float))
            and jetzt - versucht < self.fehler_ttl_s
            and versucht >= frisch_ab
        )
        return (
            (daten if "daten" in eintrag else None),
            not (frisch or gesperrt),
            eintrag.get("fehler"),
        )

    def auffrischen(
        self,
        name: str,
        ttl_s: float,
        holen: Callable[[], object],
        gueltig: Pruefung | None = None,
        frisch_ab: float = -math.inf,
        generation: int | None = None,
    ):
        """Holt einen Eintrag neu, wenn noetig; gibt die alten oder neuen Daten oder None. `holen`
        liefert die Daten oder wirft `AbrufFehler` (sperrt den naechsten Versuch). Lief seit
        `generation` `neu_beginnen`, wird nichts geschrieben.
        """
        stand = self._generation if generation is None else generation
        alt = self.lesen(name, gueltig)
        daten, abruf, _ = self.bewerten(alt, ttl_s, frisch_ab)
        if not abruf:
            return daten
        try:
            neu = holen()
        except AbrufFehler as fehler:
            eintrag = {k: v for k, v in (alt or {"geholt": 0}).items() if k in ("geholt", "daten")}
            eintrag = {**eintrag, "fehler": fehler.code, "versucht": self._uhr()}
            return daten if self._schreiben_wenn(stand, name, eintrag) else None
        return (
            neu
            if self._schreiben_wenn(stand, name, {"geholt": self._uhr(), "daten": neu})
            else None
        )

    def _schreiben_wenn(self, stand: int, name: str, eintrag: dict) -> bool:
        """Schreibt nur, wenn seit `stand` kein `neu_beginnen` lief (unter der Sperre geprueft)."""
        with self._sperre:
            if self._generation != stand:
                return False
            self.schreiben(name, eintrag)
            return True

    # ------------------------------------------------------------ Hintergrund

    def im_hintergrund(self, schluessel: str, arbeit: Callable[[], object]) -> None:
        """Startet `arbeit` in einem Thread, hoechstens einmal gleichzeitig je Schluessel. Ein
        fertiger Thread traegt sich aus `_laeufe` aus, sonst wuechse die Liste mit jeder Anfrage.
        """

        def sicher() -> None:
            try:
                arbeit()
            except Exception:  # noqa: BLE001 (ein Abruf darf die App nie stoeren)
                log.exception("%s-Abruf %s", self._art, schluessel)
            finally:
                with self._sperre:
                    if self._laeufe.get(schluessel) is threading.current_thread():
                        del self._laeufe[schluessel]

        with self._sperre:
            lauf = self._laeufe.get(schluessel)
            if lauf is not None and lauf.is_alive():
                return
            lauf = threading.Thread(target=sicher, name=f"{self._art}-{schluessel}", daemon=True)
            self._laeufe[schluessel] = lauf
            lauf.start()

    def warten(self, timeout_s: float | None = None) -> None:
        """Wartet, bis alle Hintergrund-Abrufe fertig sind (Tests und Kommandozeile)."""
        with self._sperre:
            laeufe = list(self._laeufe.values())
        for lauf in laeufe:
            lauf.join(timeout_s)

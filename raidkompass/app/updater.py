"""Updates ueber Velopack: pruefen, laden mit Fortschritt, anwenden. Unter Python gibt es keine
Installation: Zustand `nicht_installiert`, kein Fehler. Patchnotes: der Feed traegt alle
Versionen, gezeigt wird alles, was neuer ist als die installierte, in der Sprache der App, sonst
Deutsch.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable

from raidkompass import patchnotes, sprache
from raidkompass.konfig import konfig_datei
from raidkompass.version import tupel

NICHT_INSTALLIERT = "not properly installed"
# Zustaende, in denen ein neues Pruefen das laufende Update nicht stoeren darf.
BESCHAEFTIGT = ("laedt", "bereit", "startet")
_ABSCHNITT = re.compile(r"^##\s+Version\s+(\d+(?:\.\d+)*)\s*$")
# Merkmale in Fehlertexten (Python, Windows, httpx, Velopack); erkannt wird nur Eindeutiges.
_PLATZ = ("no space", "errno 28", "winerror 112", "disk full", "not enough space")
_VERBINDUNG = ("connect", "timeout", "timed out", "network", "getaddrinfo", "name resolution")


def _velopack_manager(quelle: str):
    """Erzeugt den Velopack-Manager; wirft, wenn die App nicht installiert ist."""
    import velopack

    if quelle.startswith(("http://", "https://")):
        # Ohne Zeitlimit wartet Velopack bei einem haengenden Server endlos.
        zeit_ms = int(konfig_datei("app.json")["update_timeout_s"] * 1000)
        return velopack.UpdateManager(
            velopack.HttpSource(quelle, velopack.HttpOptions([], zeit_ms))
        )
    return velopack.UpdateManager(quelle)


def notizen_lesen(
    text: str, ziel: str, installiert: str | None, code: str | None = None
) -> list[dict]:
    """Patchnotes als Liste [{version, punkte}], neueste zuerst, nur Versionen ueber `installiert`;
    je Version in der Sprache `code` (Vorgabe: die der App), sonst deutsch."""
    teile = patchnotes.sprachteile(text)
    deutsch = _abschnitte(teile[sprache.STANDARD], ziel)
    eigene = _abschnitte(teile.get(code or sprache.aktuell(), ""), ziel)
    uebersetzt = {a["version"]: a for a in eigene if a["punkte"]}
    unten = tupel(installiert) or ()
    neuer = [
        uebersetzt.get(a["version"], a)
        for a in deutsch
        if a["punkte"] and tupel(a["version"]) > unten
    ]
    return sorted(neuer, key=lambda a: tupel(a["version"]), reverse=True)


def _abschnitte(text: str, ziel: str) -> list[dict]:
    """Abschnitte [{version, punkte}] eines Sprachteils. Ohne Abschnitte gilt der ganze Text als
    Notiz zur Zielversion; ein fuehrendes "- " faellt weg.
    """
    abschnitte: list[dict] = []
    aktuell = None
    for zeile in text.splitlines():
        treffer = _ABSCHNITT.match(zeile.strip())
        if treffer:
            aktuell = {"version": treffer.group(1), "punkte": []}
            abschnitte.append(aktuell)
            continue
        punkt = zeile.strip().removeprefix("- ").strip()
        if not punkt:
            continue
        if aktuell is None:
            aktuell = {"version": ziel, "punkte": []}
            abschnitte.append(aktuell)
        aktuell["punkte"].append(punkt)
    return abschnitte


def fehler_ursache(fehler: str | None) -> str | None:
    """ "platz" (Laufwerk voll) oder "verbindung" (kein Netz), wenn der Fehlertext es verraet."""
    text = (fehler or "").lower()
    if any(merkmal in text for merkmal in _PLATZ):
        return "platz"
    if any(merkmal in text for merkmal in _VERBINDUNG):
        return "verbindung"
    return None


class Updater:
    """Haelt den Update-Zustand fuer die Oberflaeche."""

    def __init__(self, quelle: str | None, manager_fabrik: Callable = _velopack_manager) -> None:
        self._quelle = quelle
        self._fabrik = manager_fabrik
        self._manager = None
        self._installiert: str | None = None
        self._info = None
        self._lock = threading.Lock()
        self._zustand = {
            "zustand": "keins",
            "prozent": 0,
            "version": None,
            "groesse": None,
        }
        # Notizen aus dem Feed mit allen Sprachen; `status` waehlt daraus, damit ein Wechsel der
        # Sprache auch ein schon gefundenes Update betrifft.
        self._notizen = ""
        self._fehler: str | None = None

    def _setzen(self, **werte) -> None:
        """Aendert den Zustand unter Sperre, weil der Lade-Thread ihn auch schreibt."""
        with self._lock:
            self._zustand.update(werte)

    def status(self) -> dict:
        """Aktueller Zustand als einfaches dict, mit der installierten Version (`aktuell`).

        `ursache` ("platz", "verbindung" oder None) nennt dem Nutzer den Grund eines Fehlers.
        """
        with self._lock:
            zustand, notizen = dict(self._zustand), self._notizen
            ursache = fehler_ursache(self._fehler)
            return dict(
                zustand,
                notizen=notizen_lesen(notizen, zustand["version"] or "", self._installiert),
                fehler=self._fehler,
                ursache=ursache,
                aktuell=self._installiert,
            )

    def aktuelle_version(self) -> str | None:
        """Version laut Installation, oder None, wenn nicht installiert."""
        return self._installiert if self._manager_holen() else None

    def _manager_holen(self):
        """Gibt den Manager oder None, und setzt dabei den Zustand `nicht_installiert`."""
        if self._manager is not None:
            return self._manager
        if not self._quelle:
            self._setzen(zustand="nicht_installiert")
            return None
        try:
            self._manager = self._fabrik(self._quelle)
        except RuntimeError as fehler:
            if NICHT_INSTALLIERT not in str(fehler):
                self._fehler = f"{type(fehler).__name__}: {fehler}"
                self._setzen(zustand="fehler")
                return None
            self._setzen(zustand="nicht_installiert")
            return None
        self._installiert = self._manager.get_current_version()
        return self._manager

    def pruefen(self) -> dict:
        """Fragt die Update-Quelle, ob eine neuere Version da ist (nicht waehrend eines Updates)."""
        if self.status()["zustand"] in BESCHAEFTIGT:
            return self.status()
        manager = self._manager_holen()
        if manager is None:
            return self.status()
        try:
            info = manager.check_for_updates()
        except Exception as fehler:  # noqa: BLE001 - Netz- und Feed-Fehler zeigen wir an
            self._fehler = f"{type(fehler).__name__}: {fehler}"
            self._setzen(zustand="fehler")
            return self.status()
        self._fehler = None
        self._info = info
        if info is None:
            self._notizen = ""
            self._setzen(zustand="keins", version=None, groesse=None)
        else:
            ziel = info.TargetFullRelease
            self._notizen = ziel.NotesMarkdown or ""
            self._setzen(
                zustand="verfuegbar",
                version=ziel.Version,
                groesse=ziel.Size,
                prozent=0,
            )
        return self.status()

    def laden(self) -> dict:
        """Startet den Download im Hintergrund; der Fortschritt steht in `status()`."""
        if self._info is None or self.status()["zustand"] not in ("verfuegbar", "fehler"):
            return self.status()
        self._fehler = None
        self._setzen(zustand="laedt", prozent=0)
        threading.Thread(target=self._laden_lauf, daemon=True).start()
        return self.status()

    def _laden_lauf(self) -> None:
        """Download mit Fortschrittsmeldung; Fehler landen im Zustand statt im Thread."""
        try:
            self._manager.download_updates(self._info, lambda p: self._setzen(prozent=int(p)))
        except Exception as fehler:  # noqa: BLE001 - jeder Fehler muss in der Oberflaeche ankommen
            self._fehler = f"{type(fehler).__name__}: {fehler}"
            self._setzen(zustand="fehler")
            return
        self._setzen(zustand="bereit", prozent=100)

    def anwenden(self, schliessen: Callable[[], object] | None = None) -> dict:
        """Uebergibt das Update an Velopack und schliesst die App (nur bei `bereit`). Die App
        schliesst sich ueber `schliessen` selbst, damit der Betrieb noch offene Ereignisse senden
        kann.
        """
        # "startet" darf noch einmal: blieb die App offen, war die erste Uebergabe wirkungslos.
        if self.status()["zustand"] not in ("bereit", "startet"):
            return self.status()
        self._manager.wait_exit_then_apply_updates(self._info, silent=True, restart=True)
        self._setzen(zustand="startet")
        if schliessen is not None:
            schliessen()
        return self.status()

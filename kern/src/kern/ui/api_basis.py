"""Gemeinsamer Teil jeder App-Api, ohne Fortschritt, Fahrplan und Simulation. Eigene Datei, damit
eine App wie der Raidkompass `ApiBasis` nutzen kann, ohne numpy und die Simulation zu laden. Was
JavaScript erreicht und die Seitenwache regelt `kern.ui.bruecke`: nur oeffentliche Methoden, nie
Attribute oder Unterobjekte.
"""

from __future__ import annotations

import functools


def fehler_abfangen(methode):
    """Wandelt Ausnahmen in {"fehler": ...} um, damit die GUI sie zeigen kann. Oeffentlich, weil
    abgeleitete Apis dieselbe Regel brauchen.
    """

    @functools.wraps(methode)
    def huelle(*args, **kwargs):
        try:
            return methode(*args, **kwargs)
        except Exception as fehler:  # noqa: BLE001 - jede Ausnahme soll sichtbar werden
            return {"fehler": f"{type(fehler).__name__}: {fehler}"}

    return huelle


class ApiBasis:
    """Gemeinsamer Teil jeder App-Api: Name, Untertitel, Version und das Fenster. Fortschritt,
    Fahrplan und Simulation gehoeren nicht dazu, damit eine andere App sie nicht nach JavaScript
    freigibt.
    """

    def __init__(
        self,
        name: str = "Grundgeruest",
        untertitel: str = "Projekt-HUD",
        version: str = "Version 0.1",
    ) -> None:
        self._info = {"name": name, "untertitel": untertitel, "version": version}
        # Unterstrich: die Bruecke gibt nur oeffentliche Methoden an JavaScript weiter. Das Fenster
        # setzt `kern.ui.app.fenster_erzeugen`, z. B. fuer Dateidialoge.
        self._fenster = None

    @fehler_abfangen
    def app_info(self) -> dict:
        """Name, Untertitel und Version fuer die Seitenleiste."""
        return dict(self._info)

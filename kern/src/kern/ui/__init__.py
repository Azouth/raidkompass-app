"""Zentrale App mit moderner Oberflaeche (pywebview + HTML/CSS). Die Oberflaeche liegt in `web/`,
die Daten liefert `AppApi`, die erst beim ersten Zugriff geladen wird, weil sie numpy und die
Simulation mitbringt, die andere Apps nicht brauchen.
"""

from kern.ui.api_basis import ApiBasis

__all__ = ["ApiBasis", "AppApi"]


def __getattr__(name: str):
    """Laedt `AppApi` bei Bedarf."""
    if name == "AppApi":
        from kern.ui.api import AppApi

        return AppApi
    raise AttributeError(name)

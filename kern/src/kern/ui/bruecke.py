"""Python-Bruecke zwischen Seite und Api: nur oeffentliche Methoden, jede hinter der Seitenwache.
pywebview loest Namen per getattr auf und schliesst Unterstriche nicht aus; darum bekommt es ein
Objekt ohne Attribute, und die Methoden kommen einzeln ueber `window.expose`. Fremde Seiten
bekommen nichts.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from urllib.parse import urlsplit

FREMDE_SEITE = "fremde_seite"


class GesperrteApi:
    """`js_api` fuer pywebview: gibt keinen einzigen Namen heraus, auch keinen mit Unterstrich."""

    __slots__ = ()

    def __getattribute__(self, name: str):
        """Jeder Zugriff scheitert; pywebview liest das als "gibt es nicht"."""
        raise AttributeError(name)

    def __dir__(self) -> list[str]:
        """Nichts zum Auflisten, damit pywebview keine Funktion aus diesem Objekt anlegt."""
        return []


def gleiche_herkunft(adresse: object, eigene: object) -> bool:
    """True, wenn `adresse` auf demselben http(s)-Server liegt wie `eigene` (Schema, Rechner, Port).
    Alles andere (fremde Rechner, anderer Port, about:, data:, file:, leere Werte) ist fremd.
    """
    if not adresse or not eigene:
        return False
    try:
        a, b = urlsplit(str(adresse)), urlsplit(str(eigene))
        return a.scheme in ("http", "https") and (a.scheme, a.hostname, a.port) == (
            b.scheme,
            b.hostname,
            b.port,
        )
    except ValueError:  # z. B. ungueltiger Port in der Adresse
        return False


def eigene_seite_offen(fenster) -> bool:
    """True, wenn das Fenster die eigene Seite zeigt; ohne Fenster (Tests, Sichtpruefung) immer.
    `get_current_url` wartet bis zu 20 s auf das Laden der Seite.
    """
    if fenster is None:
        return True
    from webview.errors import WebViewException

    try:
        adresse = fenster.get_current_url()
    except WebViewException:  # Seite nach 20 s nicht geladen: nichts herausgeben
        return False
    return gleiche_herkunft(adresse, fenster.real_url)


def oeffentliche_methoden(api: object) -> dict[str, Callable]:
    """Name -> gebundene Methode fuer jede oeffentliche Methode der Klasse von `api` (auch Mixins).
    Nur Funktionen der Klasse, keine Attribute des Objekts: Unterobjekte bleiben in Python.
    """
    klasse = type(api)
    return {
        name: getattr(api, name)
        for name in dir(klasse)
        if not name.startswith("_") and inspect.isfunction(inspect.getattr_static(klasse, name))
    }


def _mit_wache(name: str, methode: Callable, fenster) -> Callable:
    """Funktion mit Namen und Parametern von `methode`, die nur der eigenen Seite antwortet."""

    def aufruf(*argumente):
        if not eigene_seite_offen(fenster):
            return {"fehler": FREMDE_SEITE}
        return methode(*argumente)

    aufruf.__name__ = name
    # pywebview liest die Parameternamen fuer die JavaScript-Funktion aus der Signatur.
    aufruf.__signature__ = inspect.signature(methode)
    return aufruf


def bruecken_funktionen(api: object, fenster=None) -> list[Callable]:
    """Eine Funktion je oeffentlicher Methode von `api`, jede hinter der Seitenwache von `fenster`.
    `fenster` None: Aufrufe kommen nicht aus einem pywebview-Fenster (Sichtpruefung, Tests).
    """
    return [_mit_wache(n, m, fenster) for n, m in oeffentliche_methoden(api).items()]


def zustand_sperren(fenster) -> None:
    """`window.pywebview.state` nimmt keine Werte aus JavaScript an: pywebview setzt sie beim Laden
    unmaskiert als `'<json>'` in die Seite, ein Wert mit `'` liefe dort als Skript.
    """
    from webview.state import State

    class GesperrterZustand(State):
        """Zustand, der Schreiben aus JavaScript (`should_update_js=False`) verwirft."""

        def __setattr__(self, key, value, should_update_js=True):
            if should_update_js:
                super().__setattr__(key, value, should_update_js)

    fenster.state = GesperrterZustand(fenster)

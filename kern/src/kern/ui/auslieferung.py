"""Kleine WSGI-App, die genau zwei Ordner ausliefert: den Web-Ordner von kern und den der App.

`/kern/...` kommt aus dem Web-Ordner von kern (theme.css, shell.js), alles andere aus dem der
App. So gilt `/kern/theme.css` egal ob kern neben der App liegt, im venv installiert ist oder in
einer Exe steckt. Ausserhalb dieser zwei Ordner ist nichts erreichbar (kein `..`, keine
Verknuepfungen aus dem Ordner heraus).
"""

from __future__ import annotations

import mimetypes
from collections.abc import Callable, Iterable
from pathlib import Path
from urllib.parse import unquote

from kern.ui.pfade import web_ordner

KERN_PRAEFIX = "/kern/"

# Windows liefert fuer .js und .css je nach Registry falsche Typen; Browser lehnen Skripte
# mit falschem Typ ab, deshalb feste Werte fuer die Dateien, die die Oberflaeche braucht.
_TYPEN = {
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
}


def _datei_in(wurzel: Path, relativ: str) -> Path | None:
    """Datei unter `wurzel` oder None, wenn sie fehlt oder ausserhalb von `wurzel` liegt."""
    if not relativ or "\x00" in relativ:
        return None
    kandidat = (wurzel / relativ).resolve()
    if not kandidat.is_relative_to(wurzel.resolve()) or not kandidat.is_file():
        return None
    return kandidat


def web_app(app_web: str | Path | None = None) -> Callable:
    """WSGI-App fuer pywebview; `app_web` ist der Web-Ordner der App (Standard: der von kern)."""
    kern_web = web_ordner()
    app_ordner = Path(app_web) if app_web else kern_web

    def antwort(start_response, status: str, koerper: bytes, typ: str = "text/plain"):
        start_response(
            status,
            [
                ("Content-Type", typ),
                ("Content-Length", str(len(koerper))),
                ("Cache-Control", "no-cache, no-store, must-revalidate"),
            ],
        )
        return [koerper]

    def app(environ: dict, start_response: Callable) -> Iterable[bytes]:
        if environ.get("REQUEST_METHOD") not in ("GET", "HEAD"):
            return antwort(start_response, "405 Method Not Allowed", b"")
        pfad = unquote(environ.get("PATH_INFO", "/"))
        if pfad.startswith(KERN_PRAEFIX):
            wurzel, relativ = kern_web, pfad[len(KERN_PRAEFIX) :]
        else:
            wurzel, relativ = app_ordner, pfad.lstrip("/") or "index.html"
        datei = _datei_in(wurzel, relativ)
        if datei is None:
            return antwort(start_response, "404 Not Found", b"")
        typ = _TYPEN.get(datei.suffix) or mimetypes.guess_type(datei.name)[0]
        return antwort(
            start_response, "200 OK", datei.read_bytes(), typ or "application/octet-stream"
        )

    return app

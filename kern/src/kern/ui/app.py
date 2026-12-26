"""Startet die zentrale App in einem eigenen Fenster (pywebview). Unter Windows nutzt pywebview den
Edge-WebView2 aus Windows 10/11, die Oberflaeche laeuft also ohne Browser und ohne Server.
"""

from __future__ import annotations

import ctypes
import re
import sys
from pathlib import Path

from kern.ui.api_basis import ApiBasis
from kern.ui.auslieferung import web_app
from kern.ui.bruecke import GesperrteApi, bruecken_funktionen, gleiche_herkunft, zustand_sperren
from kern.ui.pfade import web_ordner

# Windows-DWM-Attribute fuer die Titelleiste (Farben ab Windows 11).
_DWM_DUNKEL = 20
_DWM_LEISTE = 35
_DWM_SCHRIFT = 36

# Fenstergroesse: Wunsch, Untergrenze und hoechster Anteil am Bildschirm. Die Untergrenze passt auf
# 1024x768; frueher lag sie bei 1100 Pixeln Breite, dort war das Fenster rechts abgeschnitten.
GROESSE = (1500, 950)
MIN_GROESSE = (960, 600)
BILDSCHIRM_ANTEIL = 0.9


def css_farbe(name: str) -> str:
    """Farbwert `--<name>: #rrggbb` aus theme.css lesen (einzige Farbquelle)."""
    css = (web_ordner() / "theme.css").read_text(encoding="utf-8")
    treffer = re.search(rf"--{re.escape(name)}:\s*(#[0-9a-fA-F]{{6}})", css)
    if not treffer:
        raise KeyError(f"Farbe --{name} nicht in theme.css gefunden")
    return treffer.group(1)


def colorref(hex_farbe: str) -> int:
    """'#rrggbb' in das Windows-Format 0x00BBGGRR umrechnen."""
    r, g, b = (int(hex_farbe[i : i + 2], 16) for i in (1, 3, 5))
    return (b << 16) | (g << 8) | r


def titelleiste_faerben(window) -> None:
    """Faerbt die Titelleiste in Hintergrund- und Schriftfarbe der App (nur Windows). Ohne das
    bleibt sie bei hellem Windows weiss. Schlaegt es fehl, bleibt die Leiste hell und die App
    laeuft weiter.
    """
    if sys.platform != "win32":
        return
    try:
        hwnd = window.native.Handle.ToInt32()
        werte = (
            (_DWM_DUNKEL, 1),
            (_DWM_LEISTE, colorref(css_farbe("bg"))),
            (_DWM_SCHRIFT, colorref(css_farbe("text"))),
        )
        setzen = ctypes.windll.dwmapi.DwmSetWindowAttribute
        # Ohne argtypes wuerde ctypes das Handle als C-int behandeln; ein 64-Bit-Handle
        # kann dabei ueberlaufen. Deshalb Typen explizit setzen.
        setzen.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint]
        for attribut, wert in werte:
            c_wert = ctypes.c_int(wert)
            setzen(hwnd, attribut, ctypes.byref(c_wert), ctypes.sizeof(c_wert))
    except (AttributeError, OverflowError, OSError, KeyError, ValueError):
        return


def fensterlage(flaeche: tuple[int, int, int, int] | None) -> dict:
    """Groesse und Lage des Fensters auf der Arbeitsflaeche `(x, y, breite, hoehe)`: mittig,
    hoechstens BILDSCHIRM_ANTEIL der Flaeche, nie unter MIN_GROESSE. Ohne x und y setzt Windows
    das Fenster versetzt und es ragt ueber den Rand.
    """
    if flaeche is None:
        return {
            "x": None,
            "y": None,
            "breite": GROESSE[0],
            "hoehe": GROESSE[1],
            "min_size": MIN_GROESSE,
        }
    x, y, platz_b, platz_h = flaeche
    groesse = [
        min(platz, max(unten, min(wunsch, int(platz * BILDSCHIRM_ANTEIL))))
        for wunsch, unten, platz in zip(GROESSE, MIN_GROESSE, (platz_b, platz_h), strict=True)
    ]
    untergrenze = tuple(min(unten, g) for unten, g in zip(MIN_GROESSE, groesse, strict=True))
    return {
        "x": x + (platz_b - groesse[0]) // 2,
        "y": y + (platz_h - groesse[1]) // 2,
        "breite": groesse[0],
        "hoehe": groesse[1],
        "min_size": untergrenze,
    }


def _arbeitsflaeche(webview) -> tuple[int, int, int, int] | None:
    """Arbeitsflaeche des ersten Bildschirms (ohne Taskleiste) laut pywebview, None wenn unbekannt.
    Fehlt `frame`, gilt der ganze Bildschirm.
    """
    try:
        erster = webview.screens[0]
    except (AttributeError, IndexError, OSError):
        return None
    rahmen = getattr(erster, "frame", None)
    try:
        return int(rahmen.X), int(rahmen.Y), int(rahmen.Width), int(rahmen.Height)
    except (AttributeError, TypeError, ValueError):
        return erster.x, erster.y, erster.width, erster.height


def navigation_sperren(window) -> None:
    """Das Fenster laedt nichts ausser vom eigenen lokalen Server (nur Edge-WebView2), weil
    pywebview die Python-Bruecke auch fremden Seiten gibt. Fremde Navigation wird abgebrochen,
    fremde Anfragen bekommen 403.
    """

    def navigation(_sender, args) -> None:
        if not gleiche_herkunft(args.Uri, window.real_url):
            args.Cancel = True

    def anfrage(sender, args) -> None:
        if not gleiche_herkunft(args.Request.Uri, window.real_url):
            args.Response = sender.Environment.CreateWebResourceResponse(None, 403, "Forbidden", "")

    def bereit(sender, _args) -> None:
        sender.CoreWebView2.WebResourceRequested += anfrage

    steuerelement = window.native.webview
    steuerelement.NavigationStarting += navigation
    steuerelement.CoreWebView2InitializationCompleted += bereit


def ladebild_zeigen(window, text: str, logo: str | Path | None = None) -> None:
    """Zeigt Logo und `text`, bis die erste Seite geladen ist (nur Edge-WebView2). Der WebView2
    braucht auf langsamen PCs bis zu 28 s; ein WinForms-Feld ueberdeckt das Steuerelement, weil
    HTML erst nach dem WebView2 laeuft.
    """
    import clr

    clr.AddReference("System.Windows.Forms")
    clr.AddReference("System.Drawing")
    from System.Drawing import ColorTranslator, Font, Image, SolidBrush
    from System.Windows.Forms import DockStyle, Panel

    feld = Panel()
    feld.Dock = DockStyle.Fill
    feld.BackColor = ColorTranslator.FromHtml(css_farbe("bg"))
    bild = Image.FromFile(str(logo)) if logo else None
    schrift = Font("Segoe UI", 16.0)
    pinsel = SolidBrush(ColorTranslator.FromHtml(css_farbe("text")))

    def malen(sender, args) -> None:
        g = args.Graphics
        breite, hoehe = sender.ClientSize.Width, sender.ClientSize.Height
        masse = g.MeasureString(text, schrift)
        abstand = 18
        bild_h = bild.Height + abstand if bild else 0
        y = (hoehe - bild_h - masse.Height) / 2
        if bild:
            g.DrawImage(bild, int((breite - bild.Width) / 2), int(y), bild.Width, bild.Height)
        g.DrawString(text, schrift, pinsel, float((breite - masse.Width) / 2), float(y + bild_h))

    def weg(_sender=None, _args=None) -> None:
        if feld.IsDisposed:
            return
        window.native.Controls.Remove(feld)
        feld.Dispose()

    feld.Paint += malen
    feld.Resize += lambda sender, _args: sender.Invalidate()
    window.native.Controls.Add(feld)
    feld.BringToFront()
    window.native.webview.NavigationCompleted += weg


def fenster_erzeugen(
    api: ApiBasis,
    titel: str | None = None,
    app_web: str | Path | None = None,
):
    """Legt das Fenster fuer `api` an, noch ohne Anzeige. JavaScript erreicht nur oeffentliche
    Methoden, jede hinter der Seitenwache (`kern.ui.bruecke`). Eigene Funktion, damit Tests den
    Aufrufweg ohne sichtbares Fenster pruefen.
    """
    import webview

    info = api.app_info()
    lage = fensterlage(_arbeitsflaeche(webview))
    fenster = webview.create_window(
        titel or f"{info['name']} - HUD",
        url=web_app(app_web),
        js_api=GesperrteApi(),
        width=lage["breite"],
        height=lage["hoehe"],
        x=lage["x"],
        y=lage["y"],
        min_size=lage["min_size"],
        background_color=css_farbe("bg"),
    )
    fenster.expose(*bruecken_funktionen(api, fenster))
    zustand_sperren(fenster)
    api._fenster = fenster
    return fenster


def starten(
    api: ApiBasis | None = None,
    titel: str | None = None,
    debug: bool = False,
    app_web: str | Path | None = None,
    ladetext: str | None = None,
    ladelogo: str | Path | None = None,
) -> None:
    """Oeffnet das Fenster und blockiert, bis es geschlossen wird. `app_web` ist der Web-Ordner
    einer eigenen App (mit `index.html`); mit `ladetext` zeigt das Fenster bis zur ersten Seite
    ein Ladebild.
    """
    try:
        import webview
    except ImportError as fehler:
        raise SystemExit("pywebview fehlt: pip install pywebview") from fehler

    if api is None:
        from kern.ui.api import AppApi

        api = AppApi()
    # Die Seiten kommen vom eigenen lokalen Server; file:// braucht keine App. Erlaubt, koennte eine
    # untergeschobene lokale HTML-Datei weitere Dateien lesen und die Python-Bruecke nutzen.
    webview.settings["ALLOW_FILE_URLS"] = False
    fenster = fenster_erzeugen(api, titel, app_web)
    fenster.events.before_show += navigation_sperren
    if ladetext:
        fenster.events.before_show += lambda window: ladebild_zeigen(window, ladetext, ladelogo)
    fenster.events.shown += titelleiste_faerben
    webview.start(debug=debug)

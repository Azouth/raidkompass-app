"""Einstieg der Raidkompass-Exe. Reihenfolge ist wichtig: Velopack zuerst (es bearbeitet
Installations-Argumente und beendet), dann Einzelinstanz, Loeschung lokaler Daten, Protokoll,
Betrieb und zuletzt das Fenster. Startfehler enden in einer deutschen Meldung mit Support-Adresse
und einer bereinigten Diagnose auf dem Desktop.
"""

from __future__ import annotations

import ctypes
import hashlib
import logging
import os
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from logging.handlers import RotatingFileHandler

NEUSTART = "--neustart"
# Datenordner des laufenden Starts, sobald er feststeht: nur dann legt ein Startfehler die Diagnose
# an (vorher gibt es kein Protokoll, und kein Test liest so je den echten Datenordner).
_daten_ordner = None
# MessageBoxW: OK, Fehlerzeichen, immer im Vordergrund (ein App-Fenster gibt es dann noch nicht).
_MB_FEHLER = 0x10 | 0x40000
# Nur fuer den Fall, dass nicht einmal die mitgelieferten Texte lesbar sind (kaputte Installation).
_NOTTEXT = "Raidkompass konnte nicht starten. Bitte installiere die App neu."


def _velopack_zuerst() -> None:
    """Fuehrt die Velopack-Startlogik aus; ausserhalb einer Installation tut sie nichts.

    Bei der Deinstallation (nur dann, nicht beim Update) loescht `_deinstallieren` die lokalen
    Daten, so wie es der Datenschutzhinweis sagt.
    """
    import velopack

    velopack.App().on_before_uninstall_fast_callback(_deinstallieren).run()


def _deinstallieren(_version: str) -> None:
    """Velopack-Haken vor der Deinstallation: Datenordner und Anmeldung entfernen, nur die festen
    Orte der App. Test-Variablen duerfen nie bestimmen, was geloescht wird.
    """
    from raidkompass import konfig, lokale_daten

    eingestellt = konfig.laden({"APPDATA": os.environ.get("APPDATA", "")})
    lokale_daten.deinstallieren(eingestellt.daten_ordner, eingestellt.keyring_dienst)


def _protokoll(ordner) -> logging.Logger:
    """Rotierendes Protokoll `logs/app.log` im Datenordner; Token und Pfade gehoeren nie hinein.

    Alte Teile (`app.log.1` ...) gehen nach `diagnose.protokoll_tage` aus `app.json` weg.
    """
    from raidkompass.konfig import konfig_datei

    logs = ordner / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    grenze = time.time() - konfig_datei("app.json")["diagnose"]["protokoll_tage"] * 86400
    for alt in logs.glob("app.log.*"):
        if alt.stat().st_mtime < grenze:
            alt.unlink(missing_ok=True)
    logger = logging.getLogger("raidkompass")
    logger.setLevel(logging.INFO)
    handler = RotatingFileHandler(
        logs / "app.log", maxBytes=512_000, backupCount=3, encoding="utf8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)

    def haken(art, wert, spur):
        logger.error("Unbehandelte Ausnahme", exc_info=(art, wert, spur))

    sys.excepthook = haken
    threading.excepthook = lambda a: haken(a.exc_type, a.exc_value, a.exc_traceback)
    return logger


def neu_starten() -> None:
    """Startet die App als neuen Prozess (der wartet auf das Ende dieses Prozesses)."""
    from kern.windows import ohne_fenster

    if getattr(sys, "frozen", False):
        befehl = [sys.executable, NEUSTART]
    else:
        befehl = [sys.executable, "-m", "raidkompass.app.start", NEUSTART]
    # Unter python.exe oeffnete sich sonst eine Konsole; normale Prioritaet, es ist die App selbst.
    subprocess.Popen(befehl, creationflags=ohne_fenster(niedrige_prioritaet=False), close_fds=True)


def _einzelinstanz(name: str, warten_s: float) -> bool:
    """Einzelinstanz belegen; nach einem Neustart bis `warten_s` auf den alten Prozess warten."""
    from kern.windows import einzelinstanz

    ende = time.monotonic() + warten_s
    while not einzelinstanz(name):
        if time.monotonic() >= ende:
            return False
        time.sleep(0.25)
    return True


def seit_prozessstart() -> float:
    """Sekunden seit dem Start dieses Prozesses (fuer die Startzeiten im Protokoll).

    In der Exe laeuft vor Python schon der PyInstaller-Lader; den misst nur die Uhr von Windows.
    """
    erzeugt, rest = ctypes.c_ulonglong(), (ctypes.c_ulonglong * 3)()
    kernel = ctypes.windll.kernel32
    kernel.GetProcessTimes.argtypes = [ctypes.c_void_p] + [ctypes.c_void_p] * 4
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    kernel.GetProcessTimes(
        kernel.GetCurrentProcess(),
        ctypes.byref(erzeugt),
        ctypes.byref(rest, 0),
        ctypes.byref(rest, 8),
        ctypes.byref(rest, 16),
    )
    jetzt = ctypes.c_ulonglong()
    kernel.GetSystemTimeAsFileTime(ctypes.byref(jetzt))
    return (jetzt.value - erzeugt.value) / 1e7


def _texte() -> dict:
    """Die Texte der Oberflaeche in der Sprache der App (`sprache.texte`, fehlende deutsch); Python
    braucht sie vor dem Fenster. Die Sprache steht fest, sobald `CoachApi` angelegt ist; davor
    gilt Deutsch.
    """
    from raidkompass import sprache

    return sprache.texte()


def startfehler_text(fehler: BaseException, datei: str | None = None) -> str:
    """Meldung fuer einen Fehler beim Start: was tun, wohin schreiben, ohne Traceback.

    `datei`: Name der Diagnose auf dem Desktop; ohne sie nennt die Meldung nur die Adresse.
    """
    from raidkompass.konfig import konfig_datei

    texte = _texte()["startfehler"]
    return texte["text" if datei else "text_ohne_datei"].format(
        email=konfig_datei("app.json")["datenschutz"]["email"],
        code=type(fehler).__name__,
        datei=datei,
    )


def _diagnose_ablegen() -> str | None:
    """Nach einem Startfehler: bereinigte Diagnose auf den Desktop; Dateiname oder None."""
    if _daten_ordner is None:
        return None
    try:
        from raidkompass.app import diagnose

        return diagnose.auf_desktop(_daten_ordner).name
    except Exception:  # noqa: BLE001 - ohne Datei bleibt die Meldung mit der Adresse
        logging.getLogger("raidkompass").error("Diagnose nicht angelegt", exc_info=True)
        return None


def debug_port(umgebung: dict | None = None) -> int | None:
    """Port fuer die Fernsteuerung von WebView2 im Exe-Test, sonst None. Nur im Testmodus und mit
    Portangabe in `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS`; die App setzt ihn selbst, weil der
    GitHub-Runner die Umgebungsvariable nicht weiterreicht.
    """
    from raidkompass.arcdps_quellen import testbasis

    umgebung = os.environ if umgebung is None else umgebung
    if testbasis(umgebung) is None:
        return None
    treffer = re.search(
        r"--remote-debugging-port=(\d{1,5})\b",
        umgebung.get("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", ""),
    )
    port = int(treffer.group(1)) if treffer else 0
    return port if 1024 <= port <= 65535 else None


def _meldung_zeigen(text: str) -> None:
    """Windows-Meldungsfenster mit Fehlerzeichen; blockiert bis "OK"."""
    ctypes.windll.user32.MessageBoxW(None, text, "Raidkompass", _MB_FEHLER)


def main(zeigen: Callable[[str], None] = _meldung_zeigen) -> int:
    """Startet die App; 0 auch, wenn schon eine Instanz laeuft, 1 nach einem Startfehler.

    Ein Fehler landet im Protokoll (soweit es schon steht) und als deutsche Meldung bei `zeigen`.
    """
    try:
        return _starten()
    except (Exception, SystemExit) as fehler:  # noqa: BLE001 - jeder Startfehler braucht eine Meldung
        # SystemExit mit Text (z. B. kern: "pywebview fehlt") ist ein Fehler, ein Ende mit 0 nicht.
        if isinstance(fehler, SystemExit) and fehler.code in (None, 0):
            raise
        logging.getLogger("raidkompass").error("Startfehler", exc_info=fehler)
        datei = _diagnose_ablegen()
        try:
            text = startfehler_text(fehler, datei)
        except Exception:  # noqa: BLE001 - die Meldung selbst darf nie scheitern
            text = _NOTTEXT
        try:
            zeigen(text)
        except Exception:  # noqa: BLE001 - scheitert sogar das Meldungsfenster, bleibt das Protokoll
            logging.getLogger("raidkompass").error("Meldung nicht anzeigbar", exc_info=True)
        return 1


def _tresor_bereinigen(konfig, logger: logging.Logger) -> None:
    """Einmal je Installation: alte Kopien von vor 0.1.10 aus dem Anmeldespeicher entfernen, vor der
    ersten Anmeldepruefung. Scheitert es, versucht es der naechste Start erneut.
    """
    from raidkompass import einstellungen, tresor

    if einstellungen.laden(konfig.daten_ordner)["tresor_bereinigt"]:
        return
    try:
        anzahl = tresor.altlasten_entfernen(konfig.keyring_dienst)
    except Exception:  # noqa: BLE001 - der Start darf daran nie scheitern
        logger.warning("Anmeldespeicher: Bereinigung fehlgeschlagen", exc_info=True)
        return
    einstellungen.setzen(konfig.daten_ordner, "tresor_bereinigt", True)
    if anzahl:
        logger.info("Anmeldespeicher: %d alte Kopien bereinigt", anzahl)


def _starten() -> int:
    """Der eigentliche Start (siehe Modulbeschreibung)."""
    _velopack_zuerst()

    from kern.ui.app import starten

    from raidkompass import konfig as konfig_modul
    from raidkompass import lokale_daten
    from raidkompass.app import plan_datei
    from raidkompass.app.api import CoachApi
    from raidkompass.app.betrieb import Betrieb
    from raidkompass.datenbank import Datenbank
    from raidkompass.import_dienst import ImportDienst
    from raidkompass.pfade import PAKET

    konfig = konfig_modul.laden()
    global _daten_ordner
    _daten_ordner = konfig.daten_ordner
    # Der Kurzhash des Datenordners trennt Testinstanzen mit eigenem Datenordner voneinander.
    kurz = hashlib.sha1(
        str(konfig.daten_ordner).lower().encode("utf8"), usedforsecurity=False
    ).hexdigest()[:8]
    warten_s = (
        konfig_modul.konfig_datei("app.json")["neustart_warten_s"] if NEUSTART in sys.argv else 0
    )
    if not _einzelinstanz(f"{konfig.pack_id}-{kurz}", warten_s):
        return 0

    geloescht, fehlgeschlagen = lokale_daten.wenn_angefordert(
        konfig.daten_ordner, konfig.keyring_dienst
    )
    logger = _protokoll(konfig.daten_ordner)
    logger.info("Start (Python bereit nach %.1f s)", seit_prozessstart())
    if geloescht:
        logger.info("Lokale Daten geloescht: %s", ", ".join(geloescht))
    if fehlgeschlagen:
        logger.warning("Nicht geloescht, naechster Start versucht es erneut: %s", fehlgeschlagen)
    reparatur = lokale_daten.beschaedigte_beiseitelegen(konfig.daten_ordner)
    if reparatur:
        logger.warning("Beschaedigt, beiseitegelegt und neu angelegt: %s", ", ".join(reparatur))
    # Erst nach dem Beiseitelegen: `einstellungen.laden` legte eine defekte Datei sonst still weg.
    _tresor_bereinigen(konfig, logger)
    # Rueckgaengig fuer Uebernehmen und Import gilt nur bis zum Neustart.
    plan_datei.aufraeumen(konfig.daten_ordner)
    db = Datenbank(konfig.daten_ordner)
    dienst = ImportDienst(konfig.daten_ordner, db, erst_nach_einfuehrung=True)
    # Der Betrieb wertet erst bei freiem Zugang (ok oder offline) aus und haelt dann die
    # Live-Verbindung; beim Schliessen sendet er offene Ereignisse noch einmal.
    betrieb = Betrieb(konfig, db, dienst)
    betrieb.starten()
    logger.info("Fenster wird geoeffnet nach %.1f s", seit_prozessstart())
    # nosemgrep unten: debug_port liefert nur im Exe-Test (Testserver an diesem PC) einen Port,
    # im Betrieb immer None (siehe Docstring und tests/app/test_gw2_startschutz.py).
    port = debug_port()
    if port is not None:
        import webview

        webview.settings["REMOTE_DEBUGGING_PORT"] = port  # nosemgrep
    try:
        starten(
            CoachApi(
                konfig,
                db=db,
                dienst=dienst,
                betrieb=betrieb,
                neustart=neu_starten,
                reparatur=reparatur,
                startzeit=seit_prozessstart,
            ),
            titel=konfig.name,
            app_web=PAKET / "app" / "web",
            ladetext=_texte()["app"]["startet"],
            ladelogo=PAKET / "app" / "web" / "bilder" / "logo-102.png",
        )
    finally:
        betrieb.stoppen()
    logger.info("Ende")
    return 0


if __name__ == "__main__":
    sys.exit(main())

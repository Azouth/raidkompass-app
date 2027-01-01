"""System-Teil der Api: Einstellungen, Assistent, Lizenzen, lokale Daten. Aus JavaScript lassen sich
nur Schluessel in `ERLAUBT` setzen; Ordner nur ueber den Windows-Dialog. Pfade gehen nie nach
JavaScript (sie koennten den Windows-Benutzernamen zeigen), die Seite sieht nur den Namen des
Log-Ordners.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from kern.ui.api_basis import fehler_abfangen

from raidkompass import eingabe, einstellungen, gw2_ordner, lokale_daten, sprache
from raidkompass.app import diagnose
from raidkompass.app.api_guides import GUIDE_ANSICHTEN, guide_rolle_gueltig
from raidkompass.app.api_lead import abend_offen_gueltig
from raidkompass.app.betrieb import Betrieb
from raidkompass.app.speichern import datei_speichern
from raidkompass.ei import ei_exe
from raidkompass.import_dienst import ImportDienst
from raidkompass.konfig import Konfig, adresse_sicher, konfig_datei
from raidkompass.log_waechter import log_dateien

# Wahl fuer das Aussehen (kern App.aussehen); die erste gilt ab Werk und fuer alles Unbekannte.
AUSSEHEN = ("dunkel", "hell", "system")
# Schluessel, die die Oberflaeche setzen darf, mit einer Pruefung des Werts.
ERLAUBT: dict[str, Callable[[object], bool]] = {
    "alte_logs": lambda w: w in ("alle", "90_tage", "keine"),
    "animationen_reduzieren": lambda w: isinstance(w, bool),
    "log_ordner": lambda w: w is None,  # nur "wieder automatisch"; waehlen geht ueber den Dialog
    "abend_offen": abend_offen_gueltig,
    "navigation_eingeklappt": lambda w: isinstance(w, bool),
    "aussehen": lambda w: w in AUSSEHEN,
    # Boss-Guides: ganzer Guide oder nur die eigene Rolle, fuer alle Bosse.
    "guide_ansicht": lambda w: w in GUIDE_ANSICHTEN,
    "guide_rolle": guide_rolle_gueltig,
    # None = wie Windows; nur angebotene Sprachen (`app.json` sprachen).
    "sprache": lambda w: w is None or w in sprache.angeboten(),
    # Hinweis "jetzt auch auf Englisch" gezeigt (`sprache.bisherige_behalten`); nur abschalten.
    "sprache_hinweis": lambda w: w is False,
}
# Diese Schluessel aendern, welche Logs eingereiht werden: der Waechter faengt danach neu an.
NEU_ABTASTEN = ("alte_logs", "log_ordner")


def aussehen(eingestellt: dict) -> str:
    """Gemerktes Aussehen; eine kaputte oder fremde Angabe gilt als ab Werk (dunkel)."""
    wahl = eingestellt.get("aussehen")
    return wahl if wahl in AUSSEHEN else AUSSEHEN[0]


def _sprache_wahl(eingestellt: dict) -> dict:
    """Karte "Sprache" der Einstellungen: angebotene Sprachen mit Namen, die eigene Wahl (None = wie
    Windows), die Sprache gerade und die von Windows. Die Karte erscheint erst ab zwei
    angebotenen Sprachen.
    """
    wahl = eingestellt.get("sprache")
    namen = sprache.namen()
    return {
        "angeboten": [{"code": s, "name": namen.get(s, s)} for s in sprache.angeboten()],
        "wahl": wahl if wahl in sprache.angeboten() else None,
        "aktuell": sprache.aktuell(),
        "windows": namen.get(sprache.waehlen(None, umgebung={})),
    }


def pfad_anzeige(pfad: Path) -> str:
    """Pfad fuer die Anzeige; der eigene Benutzerordner wird zu "Benutzerordner",
    damit kein Windows-Name in Bildschirmfotos landet."""
    try:
        return str(Path("Benutzerordner") / pfad.relative_to(Path.home()))
    except ValueError:
        return str(pfad)


class SystemApi:
    """Mixin; die nutzende Klasse setzt `_konfig`, `_betrieb`, `_dienst`, `_fenster`, `_browser`
    und `_neustart`."""

    _konfig: Konfig
    _betrieb: Betrieb
    _dienst: ImportDienst | None
    _fenster: object
    _browser: Callable[[str], object]
    _neustart: Callable[[], None] | None

    @fehler_abfangen
    def einstellungen(self) -> dict:
        """Was die Seite Einstellungen zeigt: Log-Ordner (Name, Herkunft, Pfad zum Anzeigen), alte
        Logs, Bewegung, ob der Assistent fertig ist, Tipps zur Schadensverbesserung,
        Wingman-Vergleich.
        """
        eingestellt = einstellungen.laden(self._konfig.daten_ordner)
        ordner = gw2_ordner.finden(eingestellt)
        logs = ordner.logs
        return {
            "log_ordner": {
                "gewaehlt": eingestellt.get("log_ordner") is not None,
                "gefunden": logs is not None,
                "name": logs.name if logs else None,
                "pfad": pfad_anzeige(logs) if logs else None,
                "quelle": ordner.quelle.get("logs"),
                "anzahl": len(log_dateien(logs)) if logs else None,
            },
            "alte_logs": eingestellt.get("alte_logs"),
            "animationen_reduzieren": bool(eingestellt.get("animationen_reduzieren")),
            "aussehen": aussehen(eingestellt),
            "assistent_fertig": bool(eingestellt.get("assistent_fertig")),
            # None heisst: noch nie gefragt (die Kampfseite fragt); gesetzt wird ueber
            # `tipps_schaden_setzen` (api_bewertung).
            "tipps_schaden": eingestellt.get("tipps_schaden"),
            "sprache": _sprache_wahl(eingestellt),
        }

    @fehler_abfangen
    def einstellung_setzen(self, schluessel: str, wert) -> dict:
        """Setzt einen erlaubten Schluessel; andere Schluessel oder Werte: `ungueltig`."""
        pruefen = ERLAUBT.get(schluessel) if isinstance(schluessel, str) else None
        if pruefen is None or not pruefen(wert):
            return {"fehler": "ungueltig"}
        einstellungen.setzen(self._konfig.daten_ordner, schluessel, wert)
        if schluessel in NEU_ABTASTEN:
            self._neu_abtasten()
        if schluessel == "sprache":
            # Gilt sofort fuer alles, was Python liefert; die Oberflaeche laedt sich danach neu.
            return {"ok": True, "sprache": sprache.bestimmen(wert)}
        return {"ok": True}

    def _neu_abtasten(self) -> None:
        """Waechter neu aufsetzen und die Einrichtung neu pruefen (anderer Ordner, andere Regel)."""
        if self._dienst is not None:
            self._dienst.neu_abtasten()
        self._betrieb.einrichtung_faellig()

    def _ordner_dialog(self) -> Path | None:
        """Windows-Dialog "Ordner waehlen"; None bei Abbruch."""
        import webview

        wahl = self._fenster.create_file_dialog(webview.FOLDER_DIALOG)
        return Path(wahl[0]) if wahl else None

    def _spiel_dialog(self) -> Path | None:
        """Windows-Dialog "Datei oeffnen" fuer die Programmdatei des Spiels; None bei Abbruch.

        Der Filter kann nur Endungen (`*.exe`), keinen festen Dateinamen: pywebview lehnt alles
        andere ab. Den Namen prueft deshalb der Aufrufer.
        """
        import webview

        filter_text = konfig_datei("app.json")["spiel"]["dateidialog_filter"]
        wahl = self._fenster.create_file_dialog(webview.FileDialog.OPEN, file_types=(filter_text,))
        return Path(wahl[0]) if wahl else None

    @fehler_abfangen
    def log_ordner_waehlen(self) -> dict:
        """Log-Ordner von Hand waehlen (statt automatisch); gibt nur den Ordnernamen zurueck."""
        if self._fenster is None:
            return {"fehler": "nicht_verfuegbar"}
        pfad = self._ordner_dialog()
        if pfad is None:
            return {"ok": False, "grund": "abgebrochen"}
        einstellungen.setzen(self._konfig.daten_ordner, "log_ordner", str(pfad))
        self._neu_abtasten()
        return {"ok": True, "name": pfad.name, "anzahl": len(log_dateien(pfad))}

    @fehler_abfangen
    def ordner_einlesen(self) -> dict:
        """Einen alten Ordner einmal einlesen (z. B. Logs von einem frueheren PC)."""
        if self._fenster is None or self._dienst is None:
            return {"fehler": "nicht_verfuegbar"}
        pfad = self._ordner_dialog()
        if pfad is None:
            return {"ok": False, "grund": "abgebrochen"}
        return {"ok": True, **self._dienst.ordner_einlesen(pfad)}

    @fehler_abfangen
    def assistent_abschliessen(self) -> dict:
        """Merkt sich, dass der Einfuehrungs-Assistent durch ist (Ereignis `assistent`).

        Wer die Einfuehrung durch hat, kennt den aktuellen Datenschutz (Schritt 2 oder ohne
        Server Schritt 5): "Datenschutz verbessert" kaeme danach doppelt.
        """
        einstellungen.einfuehrung_fertig(self._konfig.daten_ordner)
        self._betrieb.ereignisse.ereignis("assistent", fertig=True)
        return {"ok": True}

    @fehler_abfangen
    def assistent_schritt(self, schritt: int) -> dict:
        """Schritt, den die Einfuehrung gerade zeigt; als Ereignis nur mit Stufe `freiwillig`."""
        letzter = self._betrieb.ereignisse.feld("assistent", "schritt")["max"]
        if not eingabe.ganz(schritt, 1, letzter):
            return {"fehler": "ungueltig"}
        self._betrieb.assistent_schritt(schritt)
        return {"ok": True}

    @fehler_abfangen
    def anleitung_oeffnen(self) -> dict:
        """Oeffnet die Anleitung zu arcdps im Browser (Adresse aus `app.json`)."""
        return self._adresse_oeffnen("anleitung_arcdps")

    @fehler_abfangen
    def impressum_oeffnen(self) -> dict:
        """Oeffnet das Impressum im Browser (Adresse aus `app.json`)."""
        return self._adresse_oeffnen("impressum")

    def _adresse_oeffnen(self, schluessel: str) -> dict:
        """Oeffnet eine Adresse aus `app.json` im Browser, nie im App-Fenster; nur https."""
        adresse = konfig_datei("app.json").get(schluessel)
        if not isinstance(adresse, str) or not adresse_sicher(adresse):
            return {"fehler": "ungueltig"}
        self._browser(adresse)
        return {"ok": True}

    @fehler_abfangen
    def lizenzen(self) -> dict:
        """Mitgelieferte Programme und fremde Inhalte (Build-Daten, Videos, Links) mit Lizenz; der
        Text der EI-Lizenz kommt aus dem EI-Ordner."""
        lizenzen = sprache.ueberlagern("lizenzen", "lizenzen", konfig_datei("lizenzen.json"))
        liste = lizenzen["programme"]
        exe = ei_exe()
        datei = exe.parent / "LICENSE-EI.txt" if exe else None
        text = datei.read_text(encoding="utf8") if datei and datei.is_file() else None
        return {"programme": liste, "inhalte": lizenzen["inhalte"], "ei_text": text}

    @fehler_abfangen
    def app_beenden(self) -> dict:
        """Schliesst die App (Pflicht-Update abgelehnt); `beendet` ist False ohne echtes Fenster."""
        if self._fenster is None:
            return {"ok": True, "beendet": False}
        self._fenster.destroy()
        return {"ok": True, "beendet": True}

    @fehler_abfangen
    def diagnose_vorschau(self) -> dict:
        """Die bereinigte Diagnose zum Ansehen; nur lokale Dateien."""
        return {"text": diagnose.erstellen(self._konfig.daten_ordner, self._betrieb.einrichtung)}

    @fehler_abfangen
    def diagnose_speichern(self) -> dict:
        """Speichert die Diagnose, wo das Mitglied waehlt; verschickt wird nichts."""
        text = diagnose.erstellen(self._konfig.daten_ordner, self._betrieb.einrichtung)
        return datei_speichern(
            self._fenster, text, diagnose.DATEINAME, sprache.t("dateidialog.text")
        )

    @fehler_abfangen
    def lokale_daten_loeschen(self) -> dict:
        """Loescht Auswertungen, Zwischenspeicher, Warteschlange und Einstellungen beim Neustart.
        Vorher wird abgemeldet, weil die Anmeldung an die Geraete-Kennung in den Einstellungen
        haengt.
        """
        if self._betrieb.server is not None:
            self._betrieb.server.abmelden()
        lokale_daten.anfordern(self._konfig.daten_ordner)
        if self._neustart is None:
            return {"ok": True, "neustart": False}
        self._neustart()
        if self._fenster is not None:
            self._fenster.destroy()  # der neue Prozess wartet, bis dieser hier beendet ist
        return {"ok": True, "neustart": True}

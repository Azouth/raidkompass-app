"""Alles, was die Oberflaeche des Raidkompass aufrufen kann; Fehler kommen als {"fehler": ...}. Die
Methoden verteilen sich auf Mixins in `api_*.py` (Daten, Konto, Admin, Hilfe, System, arcdps,
Bewertung, Raid-Abend, Guides, Charakter, Builds); hier stehen Grundlegendes, Puls und Updates.
Felder mit Unterstrich gibt pywebview nicht an JavaScript.
"""

from __future__ import annotations

import logging
import webbrowser
from collections.abc import Callable

from kern.ui.api_basis import ApiBasis, fehler_abfangen

from raidkompass import einstellungen, sprache
from raidkompass.ansichten import Ansichten
from raidkompass.app.api_abend import AbendApi
from raidkompass.app.api_abend_wahl import AbendWahlApi
from raidkompass.app.api_addons import AddonsApi
from raidkompass.app.api_admin import AdminApi
from raidkompass.app.api_arcdps import ArcdpsApi
from raidkompass.app.api_ausruestung import AusruestungApi
from raidkompass.app.api_bewertung import BewertungApi
from raidkompass.app.api_builds import BuildsApi
from raidkompass.app.api_charakter import CharakterApi
from raidkompass.app.api_daten import DatenApi
from raidkompass.app.api_fraktale import FraktaleApi
from raidkompass.app.api_gilde import GildeApi
from raidkompass.app.api_guides import GuideApi
from raidkompass.app.api_hilfe import HilfeApi
from raidkompass.app.api_konto import KontoApi
from raidkompass.app.api_lead import LeadApi
from raidkompass.app.api_meldungen import MeldungenApi
from raidkompass.app.api_mitschau import MitschauApi
from raidkompass.app.api_plan import PlanApi
from raidkompass.app.api_system import SystemApi, aussehen
from raidkompass.app.api_termine import TermineApi
from raidkompass.app.api_woche import WocheApi
from raidkompass.app.arcdps_ablauf import ArcdpsAblauf
from raidkompass.app.betrieb import Betrieb
from raidkompass.app.updater import Updater
from raidkompass.datenbank import Datenbank
from raidkompass.import_dienst import ImportDienst
from raidkompass.konfig import Konfig, konfig_datei
from raidkompass.version import VERSION


class CoachApi(
    CharakterApi,
    AusruestungApi,
    FraktaleApi,
    WocheApi,
    BuildsApi,
    BewertungApi,
    LeadApi,
    AbendApi,
    AbendWahlApi,
    MitschauApi,
    MeldungenApi,
    TermineApi,
    PlanApi,
    GuideApi,
    AdminApi,
    GildeApi,
    HilfeApi,
    KontoApi,
    SystemApi,
    ArcdpsApi,
    AddonsApi,
    DatenApi,
    ApiBasis,
):
    """Die Api des Raidkompass."""

    def __init__(
        self,
        konfig: Konfig,
        updater: Updater | None = None,
        db: Datenbank | None = None,
        dienst: ImportDienst | None = None,
        betrieb: Betrieb | None = None,
        browser: Callable[[str], object] = webbrowser.open,
        neustart: Callable[[], None] | None = None,
        reparatur: list[str] | None = None,
        startzeit: Callable[[], float] | None = None,
    ) -> None:
        # Der Untertitel kommt je Sprache aus den Texten (`app_info`, `marke.untertitel`).
        super().__init__(name=konfig.name, version=f"Version {VERSION}")
        self._konfig = konfig
        self._updater = updater or Updater(konfig.update_quelle)
        self._db = db or Datenbank(konfig.daten_ordner)
        self._ansichten = Ansichten(self._db)
        self._dienst = dienst
        self._betrieb = betrieb or Betrieb(konfig, self._db, dienst)
        self._arcdps = ArcdpsAblauf(konfig.daten_ordner, self._betrieb)
        # Eigene Aufgabe statt Teil von `Betrieb.takt`: der Takt endet ohne freien Zugang frueh,
        # die Automatik ist rein lokal und gilt auch waehrend die Freischaltung aussteht.
        self._betrieb.hintergrund.dazu(self._arcdps_takt)
        self._browser = browser
        self._login: dict | None = None
        self._neustart = neustart
        # Beim Start beiseitegelegte, beschaedigte Dateien ("datenbank", "einstellungen").
        self._reparatur = list(reparatur or [])
        self._startzeit = startzeit
        # Sprache aus Einstellung, Windows und Konfig; gilt fuer alles, was Python liefert.
        daten = einstellungen.laden(konfig.daten_ordner)
        felder = sprache.bisherige_behalten(daten)
        if felder:
            daten = {**daten, **felder}
            einstellungen.speichern(konfig.daten_ordner, daten)
        sprache.bestimmen(daten.get("sprache"))

    @fehler_abfangen
    def app_info(self) -> dict:
        """Name, Untertitel, laufende Version, Bewegungs-Einstellung, gemerkte Wahl der Seitenleiste
        (None: nach Fensterbreite) und Sprache samt Rechtstext-Dateien.
        """
        info = dict(self._info)
        info["sprache"] = sprache.aktuell()
        info["sprache_fehlt"] = sprache.fehlt()
        # "Jetzt auch auf Englisch" fuer bisherige Nutzer (`sprache.bisherige_behalten`), bis die
        # Oberflaeche ihn gezeigt hat (`einstellung_setzen("sprache_hinweis", False)`).
        info["sprache_hinweis"] = bool(
            einstellungen.laden(self._konfig.daten_ordner)["sprache_hinweis"]
        )
        info["untertitel"] = sprache.t("marke.untertitel")
        rechtstexte = ("datenschutz", "nutzung")
        info["rechtstexte"] = {n: sprache.rechtstext_datei(n) for n in rechtstexte}
        # Dazu der Satz `sprache.rechtstext_nur_deutsch`.
        info["rechtstexte_nur_deutsch"] = [n for n in rechtstexte if sprache.rechtstext_fehlt(n)]
        installiert = self._updater.aktuelle_version()
        info["version"] = f"Version {installiert or VERSION}"
        info["installiert"] = installiert is not None
        info["reparatur"] = self._reparatur
        info["messung"] = self._betrieb.latenz.an  # sonst ruft die Oberflaeche die Messung nie auf
        eingestellt = einstellungen.laden(self._konfig.daten_ordner)
        info["animationen_reduzieren"] = bool(eingestellt.get("animationen_reduzieren"))
        info["aussehen"] = aussehen(eingestellt)
        nav = eingestellt.get("navigation_eingeklappt")
        info["navigation_eingeklappt"] = nav if isinstance(nav, bool) else None
        anzeige = konfig_datei("app.json")["anzeige"]
        info["anzeige"] = {k: anzeige[k] for k in ("puls_ms", "aktualisieren_min_s", "mitschau_ms")}
        info["anzeige"]["untaetig_nach_s"] = konfig_datei("app.json")["live"]["untaetig_nach_s"]
        info["anzeige"]["zugang_knopf_nach_s"] = konfig_datei("app.json")["zugang"]["knopf_nach_s"]
        for schluessel in ("update_pruefen_min", "update_schliessen_max_s"):
            info["anzeige"][schluessel] = konfig_datei("app.json")[schluessel]
        arcdps = konfig_datei("app.json")["einrichtung"]
        info["anzeige"]["arcdps_stand_ms"] = arcdps["arcdps_stand_ms"]
        info["anzeige"]["arcdps_warten_ms"] = arcdps["arcdps_warten_ms"]
        info["anzeige"]["arcdps_bereiche"] = arcdps["arcdps_bereiche"]
        # Name der Spieldatei fuer die Texte "Ordner mit Gw2-64.exe" (eine Quelle: app.json).
        info["anzeige"]["arcdps_spiel_exe"] = konfig_datei("app.json")["spiel"]["exe"]
        hilfe = konfig_datei("app.json")["hilfe"]
        info["anzeige"].update(
            {
                k: hilfe[k]
                for k in (
                    "text_max",
                    "hinweis_max",
                    "hervorheben_s",
                    "spiegel_seiten",
                    "spiegel_nur_ort",
                    "meldung_s",
                    "angebot_merken_s",
                )
            }
        )
        return info

    @fehler_abfangen
    def start_fertig(self) -> dict:
        """Die Oberflaeche zeigt ihre erste Ansicht: Startzeit ins Protokoll (einmal je Start)."""
        if self._startzeit is not None:
            logging.getLogger("raidkompass").info("Erste Ansicht nach %.1f s", self._startzeit())
            self._startzeit = None
        return {}

    @fehler_abfangen
    def puls(self) -> dict:
        """Kleine, oft abgefragte Zustandsmeldung (alle `puls_ms`): Zugang, Live, Auswertung. Fragt
        den Server nur, wenn der Zugang faellig ist (siehe `zugang.Zugang`).
        """
        live = self._betrieb.live
        einrichtung = self._betrieb.einrichtung
        return {
            "zugang": self.zustand(),
            "live": {"verbunden": bool(live and live.verbunden())},
            "import": self.import_status(),
            "einrichtung_ampel": einrichtung["ampel"] if einrichtung else None,
            # Hilfesitzungen, Hinweise und Ticket-Meldungen (Meldungen werden dabei abgeholt).
            "hilfe": live.stand.puls() if live else None,
            "plan": self._plan_stand(),
            # Abend gestartet, beendet, neuer Lead: coach.js zeichnet die Raid-Abend-Seite neu.
            "abende": self._betrieb.abend.kennung(),
            # Glocke (ungelesen, None: noch kein Push) und neue Meldungen: die Seiten fragen nach.
            "anstoesse": dict(live.anstoesse) if live else None,
            "termine": self._betrieb.termine.kennung(),
            # Die Automatik hat die Log-Speicherung eingeschaltet: coach.js zeigt es einmal.
            "arcdps_fertig": self._arcdps.meldung_abholen(),
        }

    def _plan_stand(self) -> dict:
        """Gewaehlter Abend und seine `plan_version` aus der Liste (ohne Netz); der Guide fragt
        nach, sobald sich das aendert.
        """
        stand = self._betrieb.abend
        nummer = stand.gewaehlt()
        abend = next((a for a in stand.liste() if a.get("id") == nummer), None)
        if abend is None:
            return {"abend": None, "version": None}
        return {"abend": nummer, "version": abend.get("plan_version")}

    @fehler_abfangen
    def latenz(self, art: str, seite: str, kampf_id: int, sichtbar: bool) -> dict:
        """Messpunkt der Oberflaeche (`erkannt`, `gezeichnet`, `sichtbar`); siehe `app/latenz.py`.
        Antwortet immer `{}`, auch bei ausgeschalteter Messung oder verworfenem Eintrag; die
        Oberflaeche braucht keine Rueckmeldung.
        """
        self._betrieb.latenz.browser(art, seite, kampf_id, sichtbar)
        return {}

    @fehler_abfangen
    def update_status(self) -> dict:
        """Zustand des Updaters (ohne Netzzugriff)."""
        return self._updater.status()

    @fehler_abfangen
    def update_pruefen(self) -> dict:
        """Fragt die Update-Quelle und gibt den neuen Zustand zurueck."""
        return self._updater.pruefen()

    @fehler_abfangen
    def update_laden(self) -> dict:
        """Startet den Download im Hintergrund."""
        return self._updater.laden()

    @fehler_abfangen
    def update_anwenden(self) -> dict:
        """Uebergibt das geladene Update an Velopack und schliesst das Fenster (Neustart danach)."""
        fenster = self._fenster
        return self._updater.anwenden(fenster.destroy if fenster is not None else None)

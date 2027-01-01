"""Der laufende Betrieb der App: Zugang, Live-Verbindung, Ereignisse, Import und Einrichtungs-Check.
Der Hintergrund-Takt fragt den Zugang, haelt die Live-Verbindung passend an oder startet sie,
wertet neue Logs aus und prueft die Einrichtung. Import und Live laufen nur bei freiem Zugang.
Ereignisse entstehen nur, wenn ihre Datenschutz-Stufe an ist.
"""

from __future__ import annotations

import functools
import logging
import threading
import time
import traceback
from collections.abc import Callable

from raidkompass import einrichtung, einstellungen, gw2_ordner, symbole
from raidkompass.abend_zuordnung import kuerzel_der_konten
from raidkompass.app.abend_stand import AbendStand
from raidkompass.app.abruf import Abrufer
from raidkompass.app.api_guides import gruppentaktik_vergessen
from raidkompass.app.ereignisse import Ereignisse
from raidkompass.app.hintergrund import Hintergrund
from raidkompass.app.latenz import Latenz
from raidkompass.app.leitstand import Karten
from raidkompass.app.live import Live
from raidkompass.app.mitschau_stand import MitschauStand
from raidkompass.app.server_verbindung import ServerNichtErreichbar, ServerVerbindung
from raidkompass.app.stufen import STUFEN, Stand, textversionen
from raidkompass.app.termin_stand import TerminStand
from raidkompass.app.zugang import Zugang
from raidkompass.datenbank import Datenbank
from raidkompass.ei import ei_exe
from raidkompass.import_dienst import ImportDienst, LogErgebnis
from raidkompass.konfig import Konfig, konfig_datei
from raidkompass.version import VERSION

log = logging.getLogger("raidkompass")
LOG_GRUENDE = ("zu_kurz", "keine_ziele", "ei_fehler", "zeitlimit", "defekt")
UNERWARTET = "unerwartet"


def ohne_ausnahme(methode):
    """Api-Methode, die nie eine Ausnahme nach JavaScript gibt: gemeldet, Antwort `unerwartet`.

    Wie `kern.ui.api_basis.fehler_abfangen`, aber ohne den Text der Ausnahme (er kann einen Pfad
    enthalten). Die nutzende Klasse hat `_betrieb`.
    """

    @functools.wraps(methode)
    def huelle(self, *args, **kwargs):
        try:
            return methode(self, *args, **kwargs)
        except Exception as fehler:  # noqa: BLE001 - jede Ausnahme wird gemeldet, nie gezeigt
            self._betrieb.fehler_melden(fehler)
            return {"fehler": UNERWARTET}

    return huelle


class Betrieb:
    """Haelt alle laufenden Teile der App zusammen; `starten` und `stoppen` rahmen das Fenster."""

    def __init__(
        self,
        konfig: Konfig,
        db: Datenbank,
        dienst: ImportDienst | None = None,
        server: ServerVerbindung | None = None,
        einrichtung_pruefen: Callable[[], dict] | None = None,
        uhr: Callable[[], float] = time.monotonic,
    ):
        self._ordner = konfig.daten_ordner
        self._db = db
        self._dienst = dienst
        self._uhr = uhr
        geraet = einstellungen.geraet_id(self._ordner)
        if server is None and konfig.server_url:
            server = ServerVerbindung(
                konfig.server_url,
                VERSION,
                geraet,
                konfig.keyring_dienst,
                timeout_s=konfig_datei("app.json")["zugang"]["hello_timeout_s"],
            )
        self.server = server
        self.zugang = Zugang(server, self._ordner, bei_gilde=self._gilde_gewechselt)
        self.stufen = Stand()
        self.ereignisse = Ereignisse(self._ordner, stufen=self.stufen)
        self._start_offen: dict | None = None  # app_start (und update), bis freiwillig an ist
        # Hoechster Schritt der ersten Einfuehrung und der zuletzt gemeldete (Ereignis `assistent`).
        self._assistent_schritt: int | None = None
        self._assistent_gemeldet: int | None = None
        # Karten des Leitstands; nur bei Admins mit offenem Leitstand gefuellt.
        self.karten = Karten()
        self.abend = AbendStand(  # Raid-Abend live (Spur S)
            self._ordner,
            server,
            db=db,
            ich_id=self._ich_id,
            live_verbunden=lambda: self.live is not None and self.live.verbunden(),
            kuerzel_rechnen=lambda salz: kuerzel_der_konten(db.eigene_konten(), salz),
        )
        # Gruppe schaut mit: eigener Abend zeigt, gewaehlter Abend folgt.
        self.mitschau = MitschauStand(
            self._ordner,
            eigener_abend=lambda: (self.abend.eigener() or {}).get("id"),
            gewaehlter_abend=lambda: self.abend.gewaehlt(),
        )
        self.termine = TerminStand(  # Raid-Anmeldung: Push `termin`, Startkachel
            gilde=lambda: server.gilde if server is not None else None,
            live_verbunden=lambda: self.live is not None and self.live.verbunden(),
        )
        self.live = (
            Live(
                server,
                self.ereignisse,
                VERSION,
                geraet,
                self.zugang.markieren,
                bei_karte=self.karten.setzen,
                bei_abo=self.karten.veraltet,
                bei_stufen=self.stufen_neu,
                bei_abend=self._abend_neu,
                bei_termin=self.termine.aufnehmen,
                ich_id=self._ich_id,
                mitschau=self.mitschau,
            )
            if server
            else None
        )
        self.einrichtung: dict | None = None
        self._einrichtung_pruefen = einrichtung_pruefen or self._einrichtung_lesen
        self._einrichtung_faellig = True
        self._einrichtung_zeit = 0.0
        cfg = konfig_datei("app.json")
        self._einrichtung_s = cfg["einrichtung"]["intervall_min"] * 60
        self.latenz = Latenz(self._ordner, cfg["messung"])
        self._symbole: symbole.Symbole | None = None
        self._symbole_sperre = threading.Lock()
        self._symbole_vorgeladen = False
        self.hintergrund = Hintergrund([self.takt], bei_fehler=self.fehler_melden)

    @property
    def symbole(self) -> symbole.Symbole:
        """Der eine Symbol-Cache der App; entsteht beim ersten Gebrauch und liest erst dann die
        Umgebung (`GW2COACH_WINGMAN`), wie zuvor in der Api."""
        with self._symbole_sperre:
            if self._symbole is None:
                self._symbole = symbole.Symbole(self._ordner / "cache", abruf=Abrufer())
            return self._symbole

    def starten(self) -> None:
        """App-Start (und ein Update seit dem letzten Start) vormerken, Hintergrund-Takt starten.

        Die Version wird sofort gemerkt: ein Update zaehlt einmal, auch wenn es nie gemeldet
        wird.
        """
        vorher = einstellungen.laden(self._ordner).get("app_version")
        if vorher != VERSION:
            einstellungen.setzen(self._ordner, "app_version", VERSION)
        self._start_offen = {
            "update_von": str(vorher)[:20] if vorher and vorher != VERSION else None
        }
        self._start_melden()
        self.hintergrund.starten()

    def _start_melden(self) -> None:
        """Meldet den vorgemerkten Start, sobald `freiwillig` an ist (einmal je Prozess)."""
        offen = self._start_offen
        if offen is None or self.stufen.erlaubt("freiwillig") is None:
            return
        self._start_offen = None
        if offen["update_von"]:
            self.ereignisse.ereignis("update", von=offen["update_von"], nach=VERSION)
        # Nur die Version: die Windows-Version wertet niemand aus (Datenminimierung).
        self.ereignisse.ereignis("app_start", version=VERSION)

    def _abend_neu(self, nachricht: object) -> None:
        """`willkommen` oder Push `abend`: Liste aufnehmen, Mitschau-Staende alter Abende weg."""
        self.abend.aufnehmen(nachricht)
        self.mitschau.abende_behalten({a["id"] for a in self.abend.liste()})

    def stufen_neu(self, konto: int | None, stufen: object) -> None:
        """Neuer Stand der Stufen vom Server. Ein anderes Konto leert die ganze Warteschlange, eine
        abgeschaltete Stufe ihren Teil: was nicht mehr gesendet werden darf, bleibt nicht liegen.
        """
        mitglied = self.zugang.stand().get("mitglied") or {}
        if mitglied.get("freiwillig_neu") and isinstance(stufen, dict):
            stufen = {**stufen, "freiwillig": False}
        if self.stufen.konto is not None and konto != self.stufen.konto:
            self.ereignisse.leeren()
        # Nur ein Ja desselben Kontos zaehlt, nicht der erste Stand nach dem Start.
        war_aus = self.stufen.konto is not None and konto == self.stufen.konto
        war_aus = war_aus and not self.stufen.an("freiwillig")
        self.stufen.setzen(konto, stufen)
        for stufe in STUFEN:
            if not self.stufen.an(stufe):
                self.ereignisse.stufe_leeren(stufe)
        self._start_melden()
        self._assistent_melden(ja=war_aus and self.stufen.an("freiwillig"))

    def assistent_schritt(self, schritt: int) -> None:
        """Merkt den hoechsten erreichten Schritt der ersten Einfuehrung und meldet ihn, wenn
        `freiwillig` an ist. "Einfuehrung noch einmal ansehen" meldet nichts.
        """
        if einstellungen.laden(self._ordner).get("assistent_fertig"):
            return
        self._assistent_schritt = max(self._assistent_schritt or 0, schritt)
        self._assistent_melden()

    def _assistent_melden(self, ja: bool = False) -> None:
        """Meldet einen neuen Schritt der Einfuehrung; nach einem frischen Ja bei fertiger
        Einfuehrung einmal `fertig`, damit der Betreiber den aktuellen Stand sieht.
        """
        schritt = self._assistent_schritt
        if schritt is not None and schritt != self._assistent_gemeldet:
            if self.ereignisse.ereignis("assistent", schritt=schritt) is not None:
                self._assistent_gemeldet = schritt
        elif ja and einstellungen.laden(self._ordner).get("assistent_fertig"):
            self.ereignisse.ereignis("assistent", fertig=True)

    def abgemeldet(self) -> None:
        """Abmelden oder Konto geloescht: Warteschlange, Stand der Stufen, Gildenwahl und eine
        noch nicht gesendete Antwort vergessen (sie gehoert zu diesem Konto)."""
        self.ereignisse.leeren()
        self.stufen.leeren()
        self.abend.leeren()
        self.termine.leeren()
        self.zugang.gilde_vergessen()
        einstellungen.setzen(self._ordner, "datenschutz_ausstehend", None)

    def _gilde_gewechselt(self) -> None:
        """Andere Gilde aktiv (gewaehlt oder die alte ist weg): Abende und Gruppentaktik der alten
        Gilde vergessen und Live neu verbinden, damit Pushes aus der neuen kommen. Laeuft unter
        der Sperre des Zugangs, deshalb nichts, was wartet.
        """
        self.abend.leeren()
        self.termine.leeren()
        gruppentaktik_vergessen(self._ordner)
        if self.live:
            self.live.neu_verbinden()

    def _ich_id(self) -> int | None:
        """Mitglied-ID des angemeldeten Kontos laut letztem Zugangsstand."""
        return (self.zugang.stand().get("mitglied") or {}).get("id")

    def entscheidungen_nachholen(self) -> bool:
        """Sendet die gemerkte Antwort auf "Kurz zum Datenschutz"; True: nichts offen. Jede Antwort
        des Servers beendet das Nachholen, auch eine Ablehnung.
        """
        offen = einstellungen.laden(self._ordner).get("datenschutz_ausstehend")
        if not isinstance(offen, dict) or not isinstance(offen.get("fehler"), bool):
            return True
        if self.server is None or not self.server.token():
            return False
        try:
            antwort = self.server.entscheidung_setzen(
                "fehler", offen["fehler"], textversionen()["fehler"]
            )
        except ServerNichtErreichbar:
            return False
        einstellungen.setzen(self._ordner, "datenschutz_ausstehend", None)
        if "stufen" in antwort:
            self.stufen_neu(self._ich_id(), antwort["stufen"])
        return True

    def stoppen(self) -> None:
        """Symbol-Abruf, Hintergrund und Live beenden (Live sendet offene Ereignisse vorher)."""
        if self._symbole is not None:
            self._symbole.stoppen()
        self.hintergrund.stoppen()
        if self.live:
            self.live.stoppen()

    def fehler_melden(self, fehler: BaseException) -> None:
        """Ausnahme als gedrosseltes Ereignis `fehler` (Code, Modul, Zeile; nie Pfade)."""
        spur = traceback.extract_tb(fehler.__traceback__)
        letzte = spur[-1] if spur else None
        modul = letzte.filename.replace("\\", "/").rsplit("/", 1)[-1] if letzte else "-"
        self.ereignisse.fehler(type(fehler).__name__, modul, letzte.lineno if letzte else 0)

    # ------------------------------------------------------------ Takt

    def takt(self) -> None:
        """Ein Durchlauf des Hintergrunds (alle `import.abfrage_s` Sekunden)."""
        self.zugang.pruefen()
        if not self.zugang.frei():
            if self.live:
                self.live.stoppen(warten_s=0)
            return
        self.symbole_vorladen()
        if self.live:
            self.live.starten()
            if self.live.verbunden():
                self.entscheidungen_nachholen()
        if self._dienst is not None:
            beginn = self.latenz.jetzt()
            ergebnisse = self._dienst.ein_durchlauf()
            self.latenz.fertig(
                ergebnisse, beginn
            )  # vor dem Melden: dessen Dauer gehoert nicht dazu
            self.import_melden(ergebnisse)
        if self._einrichtung_faellig or self._uhr() - self._einrichtung_zeit >= self._einrichtung_s:
            self.einrichtung_neu()

        self.abend.takt()

    def symbole_vorladen(self) -> None:
        """Merkt die Symbole der Raid-Builds und Boons einmal je Prozess zum Vorladen vor, erst nach
        der Einfuehrung und nur mit Zugang `ok`; offline scheiterte jeder Abruf.
        """
        if self._symbole_vorgeladen or self.symbole.basis is None:
            return
        if self.zugang.stand().get("zugang") != "ok":
            return
        if not einstellungen.laden(self._ordner).get("assistent_fertig"):
            return
        self._symbole_vorgeladen = True
        anzahl = self.symbole.vorladen(symbole.vorladen_liste())
        log.info("Symbole vorladen: %d fehlen im Cache", anzahl)

    def import_melden(self, ergebnisse: list[LogErgebnis]) -> None:
        """Wertet einen Import-Durchlauf aus: ein abgelehntes oder fehlerhaftes neues Log meldet
        nur seinen Grund (`log_problem`). Kaempfe selbst gehen nie an den Server.
        """
        for e in ergebnisse:
            if e.status == "fehler":
                self._einrichtung_faellig = True  # ein Importfehler kann an der Einrichtung liegen
            if not e.neu:
                continue
            if e.status == "fertig" and e.kampf_id is not None:
                self._spiel_build_pruefen(e.kampf_id)
            elif e.status in ("abgelehnt", "fehler"):
                grund = e.grund if e.grund in LOG_GRUENDE else "ei_fehler"
                self.ereignisse.ereignis("log_problem", grund=grund)

    def _spiel_build_pruefen(self, kampf_id: int) -> None:
        """Ein hoeherer Spielbuild im neuen Log heisst Spiel-Update: dann die Einrichtung neu
        pruefen, weil arcdps danach oft veraltet ist. Gemerkt wird das nur auf diesem PC.
        """
        kampf = self._db.kampf(kampf_id)
        build = kampf.get("gw2_build") if kampf else None
        bisher = einstellungen.laden(self._ordner).get("letzter_spiel_build")
        if isinstance(build, int) and (bisher is None or build > bisher):
            einstellungen.setzen(self._ordner, "letzter_spiel_build", build)
            if bisher is not None:
                self._einrichtung_faellig = True

    # ------------------------------------------------------------ Einrichtung

    def _einrichtung_lesen(self) -> dict:
        """Der echte Check (nur lesend) mit dem Zustand der App aus der Datenbank."""
        ordner = gw2_ordner.finden(einstellungen.laden(self._ordner))
        lage = einrichtung.lage_aus_datenbank(
            self._db, ei_exe() is not None, self.zugang.arcdps_aktuell
        )
        return einrichtung.pruefen(ordner, lage).als_dict()

    def einrichtung_faellig(self) -> None:
        """Der naechste Takt prueft die Einrichtung neu (z. B. nach einem anderen Log-Ordner)."""
        self._einrichtung_faellig = True

    def einrichtung_neu(self) -> dict:
        """Prueft die Einrichtung; meldet sie live und als Ereignis bei neuer Ampel oder Codes."""
        ergebnis = self._einrichtung_pruefen()
        self.einrichtung = ergebnis
        self._einrichtung_faellig = False
        self._einrichtung_zeit = self._uhr()
        if self.live:
            self.live.einrichtung_melden(ergebnis)
        rot = sorted({p["code"] for p in ergebnis["punkte"] if p["stufe"] == "rot"})
        gelb = sorted({p["code"] for p in ergebnis["punkte"] if p["stufe"] == "gelb"})
        # `einrichtung_hash` merkt sich nur Ampel und Codes: geaenderte Anzahlen sind kein Ereignis.
        fingerabdruck = "|".join([ergebnis["ampel"], ",".join(rot), ",".join(gelb)])
        # Gemerkt wird nur, was wirklich als Ereignis entstand: nach dem Einschalten von
        # `freiwillig` zaehlt der aktuelle Stand als neu.
        if einstellungen.laden(self._ordner).get("einrichtung_hash") != fingerabdruck:
            neu = self.ereignisse.ereignis(
                "einrichtung", ampel=ergebnis["ampel"], rot=rot, gelb=gelb
            )
            if neu is not None:
                einstellungen.setzen(self._ordner, "einrichtung_hash", fingerabdruck)
        return ergebnis

"""Live-Verbindung der App zum Server (WebSocket `/v1/live`). Genau ein Thread besitzt die
Verbindung, andere legen nur Wuensche ab. Nach Abbruch wird mit wachsender Wartezeit neu
verbunden; bei Zugangscode (44xx) oder ohne Token wird `bei_zugang` angestossen. Eine kaputte
Nachricht (1008) wird nach `ablehnungen_max` Malen verworfen, sonst sendete die App sie endlos
neu.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable

from websockets.exceptions import ConnectionClosed, WebSocketException
from websockets.sync.client import connect

from raidkompass.app import live_protokoll as protokoll
from raidkompass.app.ereignisse import Ereignisse
from raidkompass.app.hilfe_stand import HilfeStand
from raidkompass.app.mitschau_stand import MitschauStand
from raidkompass.app.server_verbindung import ServerVerbindung
from raidkompass.konfig import konfig_datei

log = logging.getLogger("raidkompass")


class Live:
    """Haelt die Live-Verbindung in einem eigenen Thread."""

    def __init__(
        self,
        server: ServerVerbindung,
        ereignisse: Ereignisse,
        version: str,
        geraet: str,
        bei_zugang: Callable[[], None],
        bei_karte: Callable[[dict], None] | None = None,
        bei_abo: Callable[[], None] | None = None,
        bei_stufen: Callable[[int | None, object], None] | None = None,
        bei_abend: Callable[[dict], None] | None = None,
        bei_termin: Callable[[dict], object] | None = None,
        ich_id: Callable[[], int | None] = lambda: None,
        mitschau: MitschauStand | None = None,
        verbinden: Callable = connect,
        uhr: Callable[[], float] = time.monotonic,
    ):
        self._server = server
        self._ereignisse = ereignisse
        self._version = version
        self._geraet = geraet
        self._bei_zugang = bei_zugang
        self._bei_karte = bei_karte
        self._bei_abo = bei_abo
        # Ohne Betrieb (Tests) nur den Stand setzen; der Betrieb leert dazu die Warteschlange.
        self._bei_stufen = bei_stufen or ereignisse.stufen.setzen
        # `willkommen` und Push `abend` tragen die Liste der Raid-Abende (Spur S, `AbendStand`).
        self._bei_abend = bei_abend
        self._bei_termin = bei_termin
        self._ich_id = ich_id
        self._mitschau = mitschau
        # Zaehler neuer Meldungen (Push `meldung`); der Puls reicht ihn weiter, die Seite Meldungen
        # fragt bei einer Aenderung nach.
        self.anstoesse = {"meldung": 0}
        self._verbinden = verbinden
        self._uhr = uhr
        self._cfg = konfig_datei("app.json")["live"]
        self._halt = threading.Event()
        # Gildenwechsel: die Sitzung endet, der Thread verbindet sofort mit neuem `X-Gilde`.
        self._neu = threading.Event()
        self._thread: threading.Thread | None = None
        self._verbunden = False
        self._versuch = 0
        # Wuensche anderer Threads; nur der Live-Thread sendet.
        self._aktiv = True
        self._ansicht: dict | None = None
        self._ansicht_seit: float | None = None
        self._einrichtung: dict | None = None
        self._abo = False
        self._abo_gesendet = False
        # Stand des Servers aus `willkommen` und spaeteren Nachrichten.
        self._server_hash: str | None = None
        # Hilfesitzungen, Hinweise und Ticket-Meldungen; die Oberflaeche liest sie mit dem Puls.
        self.stand = HilfeStand(ich_id)
        # Ablehnungen (1008): zuletzt gesendete Art, Zaehler in Folge, verworfenes Check-Ergebnis.
        self._zuletzt: str | None = None
        self._zuletzt_nachricht: dict | None = None
        self._ablehnungen = 0
        self._abgelehnt_art: str | None = None
        self._abgelehnt_gleich = 0
        self._verworfen_hash: str | None = None

    # ------------------------------------------------------------ Steuerung

    def starten(self) -> None:
        """Startet den Thread, wenn er nicht schon laeuft."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._halt.clear()
        self._thread = threading.Thread(target=self._lauf, name="raidkompass-live", daemon=True)
        self._thread.start()

    def stoppen(self, warten_s: float = 5.0) -> None:
        """Beendet die Verbindung (offene Ereignisse werden vorher noch gesendet)."""
        self._halt.set()
        if self._thread is not None:
            self._thread.join(warten_s)

    def verbunden(self) -> bool:
        """Besteht gerade eine begruesste Verbindung?"""
        return self._verbunden

    def neu_verbinden(self) -> None:
        """Beendet die laufende Sitzung ohne Wartezeit danach (andere Gilde gewaehlt); wartet
        nicht, der Live-Thread erledigt es selbst."""
        self._neu.set()

    # ------------------------------------------------------------ Wuensche anderer Threads

    def ansicht_melden(self, ansicht: dict) -> None:
        """Merkt die aktuelle Ansicht; hinaus geht sie nur in einer aktiven Hilfesitzung."""
        self._ansicht = ansicht
        if self.stand.aktiv():
            self._ansicht_seit = self._uhr()

    def ansicht_gemeldet(self) -> dict | None:
        """Zuletzt gemeldete Ansicht (fuer den Kontext eines Tickets)."""
        return self._ansicht

    def aktivitaet(self, aktiv: bool) -> None:
        """Meldet, ob das Fenster benutzt wird; gesendet wird nur ein Wechsel."""
        if aktiv != self._aktiv:
            self._aktiv = aktiv
            self._ansicht_seit = self._uhr()

    def abo(self, an: bool) -> None:
        """Leitstand offen oder zu; der Server schickt Karten nur, solange das Abo an ist."""
        self._abo = an

    def einrichtung_melden(self, ergebnis: dict) -> None:
        """Neues Ergebnis des Checks; gesendet, wenn der Server einen anderen Hash kennt."""
        self._einrichtung = ergebnis

    # ------------------------------------------------------------ Thread

    def _lauf(self) -> None:
        """Verbinden, Sitzung halten, bei Abbruch mit Wartezeit neu verbinden."""
        while not self._halt.is_set():
            if not self._server.token():
                self._bei_zugang()
                return
            self._neu.clear()  # vor den Kopfzeilen: die neue Verbindung traegt die neue Gilde
            try:
                with self._verbinden(
                    self._server.live_url,
                    additional_headers=self._server.kopfzeilen(),
                    max_size=self._cfg["nachricht_kb"] * 1024,
                    ping_interval=self._cfg["ping_s"],
                    ping_timeout=self._cfg["ping_s"],
                    open_timeout=self._cfg["willkommen_timeout_s"],
                    **self._server.live_optionen(),
                ) as ws:
                    self._sitzung(ws)
            except ConnectionClosed as fehler:
                folge = protokoll.nach_schliessen(fehler.rcvd.code if fehler.rcvd else None)
                if folge == "zugang":
                    self._verbunden = False
                    self._bei_zugang()
                    return
                if folge == "abgelehnt":
                    self._abgelehnt()
                else:
                    self._ablehnungen = 0
            except (OSError, TimeoutError, WebSocketException, ValueError) as fehler:
                log.info("Live-Verbindung nicht moeglich: %s", type(fehler).__name__)
            finally:
                war_verbunden, self._verbunden = self._verbunden, False
                self.stand.getrennt()
            if self._halt.is_set():
                return
            if self._neu.is_set():
                continue
            if war_verbunden:
                self._bei_zugang()  # Server weg? hello entscheidet ueber "offline" und die Kulanz
            self._halt.wait(
                protokoll.wartezeit(self._versuch, self._cfg["warten_s"], self._cfg["streuung"])
            )
            self._versuch += 1

    def _abgelehnt(self) -> None:
        """Der Server hat die zuletzt gesendete Nachricht abgelehnt: warten oder verwerfen."""
        art = self._zuletzt
        self._ablehnungen += 1
        self._versuch = max(self._versuch, self._ablehnungen)
        if (
            art == "zeigen"
            and self._mitschau is not None
            and protokoll.erweitert(self._zuletzt_nachricht)
        ):
            # Der Server kuendigte die Mechanik an und lehnt sie doch ab: nicht verwerfen, sondern
            # ab dem Neuaufbau nur Boss, Modus und Schritt (sonst Neuaufbau ohne Ende).
            self._mitschau.erweiterung_aus()
            log.warning("Server lehnt zeigen mit Mechanik ab; bis zum Neustart nur die Grundfelder")
            return
        self._abgelehnt_gleich = self._abgelehnt_gleich + 1 if art == self._abgelehnt_art else 1
        self._abgelehnt_art = art
        grenze = self._cfg["ablehnungen_max"]
        if protokoll.nach_ablehnung(art, self._abgelehnt_gleich, grenze) != "verwerfen":
            log.info("Server lehnt die Nachricht %s ab (%d. Mal)", art, self._abgelehnt_gleich)
            return
        if art == "einrichtung" and self._einrichtung is not None:
            self._verworfen_hash = self._einrichtung["hash"]
        elif art == "abo":
            self._abo = False
        elif art in ("zeigen", "folgen") and self._mitschau is not None:
            self._mitschau.verwerfen()
        log.warning("Server lehnt die Nachricht %s dauerhaft ab; sie wird verworfen", art)
        self._ereignisse.fehler("live_abgelehnt", str(art), 0)
        self._abgelehnt_art, self._abgelehnt_gleich = None, 0

    def _send(self, ws, nachricht: dict) -> None:
        """Sendet und merkt sich die Art: bei einer Ablehnung (1008) ist sie die Ursache."""
        self._zuletzt = nachricht["typ"]
        self._zuletzt_nachricht = nachricht
        ws.send(json.dumps(nachricht))

    def _sitzung(self, ws) -> None:
        """Eine Verbindung: begruessen, dann empfangen und senden, bis `stoppen` gerufen wird."""
        self._send(ws, protokoll.hallo(self._version, self._geraet))
        art, willkommen = protokoll.eingang(
            json.loads(ws.recv(timeout=self._cfg["willkommen_timeout_s"]))
        )
        if art != "willkommen":
            return
        self._server_hash = willkommen.get("einrichtung_hash")
        self._bei_stufen(self._ich_id(), willkommen.get("stufen"))
        self.stand.willkommen(willkommen)
        if self._bei_abend is not None:
            self._bei_abend(willkommen)
        self._verbunden = True
        self._versuch = 0
        self._ansicht_seit = 0.0  # nach jedem Aufbau den Stand einmal melden
        self._abo_gesendet = False  # der Server kennt das Abo nur je Verbindung
        if self._mitschau is not None:
            # Der Server kennt Folgen und Zeigen nur je Verbindung, seine Funktionen auch.
            self._mitschau.verbunden(protokoll.funktionen(willkommen))
        self._bei_zugang()  # Server wieder da: Zugang frisch fragen (aus offline wird ok)
        stand = {"gesendet_bis": None, "gesendet_um": 0.0, "erstes_neu": None}
        self._ereignisse.neu.set()  # Rest aus der letzten Sitzung oder dem letzten Start
        while not self._halt.is_set() and not self._neu.is_set():
            try:
                self._empfangen(ws.recv(timeout=self._cfg["empfang_takt_s"]), stand)
            except TimeoutError:
                pass
            self._senden(ws, stand)
        self._ereignisse_senden(ws, stand, sofort=True)

    def _empfangen(self, roh: str, stand: dict) -> None:
        """Setzt eine Nachricht des Servers um."""
        try:
            art, wert = protokoll.eingang(json.loads(roh))
        except ValueError:
            return
        if art == "quittung":
            self._ablehnungen = 0  # der Server nimmt wieder an
            self._ereignisse.quittiert(wert)
            stand["gesendet_bis"] = None
            self._ereignisse.neu.set()  # mehr als eine Nachricht voll wartete: weiter senden
        elif art == "zugang":
            self._bei_zugang()
        elif art == "stufen":
            self._bei_stufen(self._ich_id(), wert)
            # Nach dem Einschalten fehlt dem Server das Freiwillige: Aktivitaet, Einrichtung neu.
            self._ansicht_seit, self._server_hash = 0.0, None
        elif art == "abend" and self._bei_abend is not None:
            self._bei_abend(wert)
        elif art == "mitglied" and self._bei_karte is not None:
            self._bei_karte(wert)
        elif art == "gezeigt" and self._mitschau is not None:
            self._mitschau.aufnehmen(wert)
        elif art == "meldung":
            self.anstoesse["meldung"] += 1
        elif art == "termin" and self._bei_termin is not None:
            self._bei_termin(wert)
        elif art in protokoll.STAND_TYPEN and self.stand.aufnehmen(art, wert):
            self._ansicht_seit = 0.0  # Sitzung an oder aus: Ansicht (mit oder ohne Inhalt) melden

    def _senden(self, ws, stand: dict) -> None:
        """Schickt, was ansteht: Ansicht (entprellt), Mitschauen, Einrichtung (neuer Hash),
        Ereignisse."""
        jetzt = self._uhr()
        freiwillig = self._ereignisse.stufen.an("freiwillig")
        seit = self._ansicht_seit
        if seit is not None and jetzt - seit >= self._cfg["ansicht_entprellen_s"]:
            self._ansicht_seit = None
            aktiv = self._aktiv if freiwillig else None
            self._send(ws, protokoll.ansicht(aktiv, self._ansicht, self.stand.eigen()))
        if self._abo != self._abo_gesendet:
            self._send(ws, protokoll.abo(self._abo))
            self._abo_gesendet = self._abo
            # Was vor diesem Moment geschah, schickt der Server nicht mehr einzeln: neu laden.
            if self._abo and self._bei_abo is not None:
                self._bei_abo()
        if self._mitschau is not None:
            for nachricht in self._mitschau.nachrichten():
                self._send(ws, nachricht)
        ergebnis = self._einrichtung
        bekannt = (self._server_hash, self._verworfen_hash)
        if freiwillig and ergebnis is not None and ergebnis["hash"] not in bekannt:
            self._send(ws, protokoll.einrichtung(ergebnis))
            self._server_hash = ergebnis["hash"]
        self._ereignisse_senden(ws, stand)

    def _ereignisse_senden(self, ws, stand: dict, sofort: bool = False) -> None:
        """Sendet gesammelt (`ereignisse_sammeln_s` nach dem ersten neuen), dann wartet er."""
        jetzt = self._uhr()
        if stand["gesendet_bis"] is not None:
            if jetzt - stand["gesendet_um"] < self._cfg["quittung_warten_s"]:
                return
            stand["gesendet_bis"] = None  # keine Quittung: noch einmal senden
        if not sofort and not self._ereignisse.neu.is_set() and stand["erstes_neu"] is None:
            return
        offen = self._ereignisse.offen(self._cfg["ereignisse_je_nachricht"])
        self._ereignisse.neu.clear()
        if not offen:
            stand["erstes_neu"] = None
            return
        if stand["erstes_neu"] is None:
            stand["erstes_neu"] = jetzt
        voll = len(offen) >= self._cfg["ereignisse_je_nachricht"]
        if sofort or voll or jetzt - stand["erstes_neu"] >= self._cfg["ereignisse_sammeln_s"]:
            self._send(ws, protokoll.ereignisse(offen))
            stand.update(gesendet_bis=offen[-1]["nr"], gesendet_um=jetzt, erstes_neu=None)

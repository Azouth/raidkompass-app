"""Konto- und Verbindungsteil der Api: Zugang, Login, Live, Einrichtung. Das Token bleibt in Python,
JavaScript sieht nur Zustaende und den Pruefcode. Der Browser oeffnet nur die Login-Adresse des
eigenen Servers, nie eine aus der Antwort. Eingaben aus JavaScript werden auf feste Felder und
Laengen gekuerzt.
"""

from __future__ import annotations

import time
from collections.abc import Callable

from kern.ui.api_basis import fehler_abfangen

from raidkompass import einstellungen, guides, sprache
from raidkompass.app.api_hilfe import inhalt_pruefen
from raidkompass.app.betrieb import Betrieb
from raidkompass.app.server_verbindung import ServerNichtErreichbar
from raidkompass.app.speichern import export_speichern
from raidkompass.app.spiegel_zuschnitt import Kontext
from raidkompass.app.stufen import STUFEN, textversionen
from raidkompass.app.zugang import sperre_lesen
from raidkompass.datenbank import Datenbank
from raidkompass.konfig import Konfig, adresse_sicher, konfig_datei

ANSICHT_TEXTE = {"reiter": 30, "titel": 80, "guide_id": 40}


def _text(wert: object, laenge: int) -> str | None:
    """Kurzer Text oder None."""
    return wert[:laenge] if isinstance(wert, str) and wert else None


def _download_url() -> str | None:
    """Download-Seite der neuen Version aus `app.json`, nur mit sicherer Adresse (sonst None)."""
    adresse = konfig_datei("app.json").get("download_url")
    return adresse if isinstance(adresse, str) and adresse_sicher(adresse) else None


class KontoApi:
    """Mixin; die nutzende Klasse setzt `_betrieb`, `_browser`, `_login`, `_konfig`, `_db` und
    `_fenster`."""

    _betrieb: Betrieb
    _fenster: object | None
    _db: Datenbank
    _konfig: Konfig
    _browser: Callable[[str], object]
    _login: dict | None
    # Haken "mindestens 18" fuer genau einen Anmeldevorgang, nur im Speicher.
    _alter_vorab: bool = False

    @fehler_abfangen
    def zustand(self, neu: bool = False) -> dict:
        """Zugang fuer die Overlays (11.2); `neu` fragt den Server sofort ("Erneut pruefen")."""
        stand = self._betrieb.zugang.pruefen(erzwingen=neu is True)
        return {
            **stand,
            "mit_server": self._betrieb.server is not None,
            "download_url": _download_url(),
            "alter_bestaetigt": self._alter_bestaetigt(),
            "assistent_fertig": einstellungen.laden(self._konfig.daten_ordner).get(
                "assistent_fertig"
            )
            is True,
            "datenschutz_kurz": self._datenschutz_kurz(),
        }

    def _datenschutz_kurz(self) -> str | None:
        """ "update": wer die Einfuehrung kennt, sieht einmal "Datenschutz verbessert"."""
        werte = einstellungen.laden(self._konfig.daten_ordner)
        gesehen = werte.get("datenschutz_gesehen")
        alt = not isinstance(gesehen, int) or gesehen < einstellungen.kurzinfo_version()
        return "update" if werte.get("assistent_fertig") is True and alt else None

    @fehler_abfangen
    def gilde_waehlen(self, gilde_id: int) -> dict:
        """Macht eine andere Gilde aktiv, ohne neue Anmeldung. Nicht, solange der eigene Raid-Abend
        laeuft: er gehoert zur bisherigen Gilde und die App hielte ihn sonst fuer beendet
        (`abend_laeuft`).
        """
        if self._betrieb.server is None:
            return {"fehler": "kein_server"}
        if gilde_id == self._betrieb.server.gilde:
            return {"ok": True, "zugang": self.zustand()}
        if self._betrieb.abend.eigener() is not None:
            return {"fehler": "abend_laeuft"}
        if not self._betrieb.zugang.gilde_waehlen(gilde_id):
            return {"fehler": "ungueltig"}
        self._eigen_abgleich_um = None  # Gruppentaktik der neuen Gilde gleich beim naechsten Guide
        return {"ok": True, "zugang": self.zustand()}

    @fehler_abfangen
    def gilde_angebot(self, gilde_id: int, beitreten: bool) -> dict:
        """Antwort auf "Gilde X nutzt Raidkompass. Beitreten?": ja legt die Mitgliedschaft an (die
        Gilde schaltet frei), nein merkt der Server. Nur fuer ein Angebot aus dem letzten
        Zugangsstand; danach der neue Zugang.
        """
        mitglied = self._betrieb.zugang.stand().get("mitglied") or {}
        angebote = [a["id"] for a in mitglied.get("angebote", [])]
        if type(gilde_id) is not int or gilde_id not in angebote or type(beitreten) is not bool:
            return {"fehler": "ungueltig"}
        antwort = self._server_aufruf(lambda s: s.gilde_angebot(gilde_id, beitreten))
        if antwort.get("fehler"):
            return {"fehler": antwort["fehler"]}
        return {"ok": True, "zugang": self.zustand(neu=True)}

    @fehler_abfangen
    def gilde_anmelden(self) -> dict:
        """ "Meine Gilde anmelden": oeffnet die Seite "Gilde anmelden" des eigenen Servers im
        Browser, nie eine Adresse aus einer Antwort.
        """
        server = self._betrieb.server
        if server is None:
            return {"fehler": "kein_server"}
        self._browser(sprache.link(server.basis + "/gilde/anfragen"))
        return {"ok": True}

    @fehler_abfangen
    def datenschutz_antwort(self, fehler: bool | None) -> dict:
        """Antwort auf "Kurz zum Datenschutz": Fehlerberichte ja/nein; None: nur gelesen. Erst lokal
        gemerkt, dann gesendet; bis der Server erreichbar ist, bleiben Fehlerberichte aus.
        """
        if fehler is not None and not isinstance(fehler, bool):
            return {"fehler": "ungueltig"}
        ordner = self._konfig.daten_ordner
        einstellungen.setzen(ordner, "datenschutz_gesehen", einstellungen.kurzinfo_version())
        if fehler is None:
            return {"ok": True, "gesendet": False}
        einstellungen.setzen(ordner, "datenschutz_ausstehend", {"fehler": fehler})
        return {"ok": True, "gesendet": self._betrieb.entscheidungen_nachholen()}

    def _alter_bestaetigt(self) -> bool:
        """Ist der Haken "mindestens 18" fuer die naechste Anmeldung gesetzt?"""
        return self._alter_vorab is True

    @fehler_abfangen
    def alter_bestaetigen(self, ja: bool) -> dict:
        """Haken "Ich bin mindestens 18" vor dem Login. Er gilt fuer genau einen Anmeldevorgang und
        geht nur bei dessen Erfolg an den Server. Er liegt nie auf der Platte, damit ihn auf
        einem geteilten PC niemand fuer ein anderes Konto erbt.
        """
        if ja is not True:
            return {"fehler": "ungueltig"}
        self._alter_vorab = True
        return {"ok": True}

    @fehler_abfangen
    def update_download(self) -> dict:
        """Oeffnet die Download-Seite aus der Konfig (Rueckfall, wenn das Update nicht klappt)."""
        adresse = _download_url()
        if adresse is None:
            return {"fehler": "kein_download"}
        self._browser(adresse)
        return {"ok": True}

    @fehler_abfangen
    def login_starten(self) -> dict:
        """Neues Login-Ticket; oeffnet den Browser, gibt den Pruefcode zum Vergleichen zurueck."""
        server = self._betrieb.server
        if server is None:
            return {"fehler": "kein_server"}
        if not self._alter_bestaetigt():
            return {"fehler": "alter_fehlt"}
        # Der Haken gehoert ab hier zu diesem einen Vorgang; ein neuer Start braucht einen neuen.
        self._alter_vorab = False
        self._login = None
        try:
            start = server.auth_start()
        except ServerNichtErreichbar as fehler:
            return {"fehler": fehler.code}
        url = start.get("login_url")
        if not isinstance(url, str) or not url.startswith(server.basis + "/auth/login?code="):
            return {"fehler": "login_adresse"}
        self._login = {"ticket": start["ticket"], "bis": time.monotonic() + start["gueltig_s"]}
        self._browser(sprache.link(url))  # Anmeldeseite in der Sprache der App.
        return {
            "ok": True,
            "pruefcode": start["pruefcode"],
            "gueltig_s": start["gueltig_s"],
            "intervall_s": start["intervall_s"],
        }

    @fehler_abfangen
    def login_pruefen(self) -> dict:
        """Stand der Anmeldung: wartet, ok (mit neuem Zugang), abgelehnt (mit Grund), abgelaufen."""
        login = self._login
        if login is None or time.monotonic() > login["bis"]:
            self._login = None
            return {"status": "abgelaufen"}
        try:
            antwort = self._betrieb.server.auth_poll(login["ticket"])
        except ServerNichtErreichbar:
            return {"status": "wartet"}
        status = antwort.get("status")
        if status == "ok":
            self._login = None
            # Die Anmeldung gilt als Annahme der Nutzungsbedingungen (Satz am Knopf) samt Haken
            # dieses Vorgangs; klappt das Senden nicht, fragt die App spaeter.
            self._bedingungen_senden()
            return {"status": "ok", "zugang": self.zustand(neu=True)}
        if status in ("abgelehnt", "abgelaufen"):
            self._login = None
            ergebnis = {"status": status, "grund": antwort.get("grund")}
            # Gesperrtes Konto: Grund und Ende der Sperre fuer das Fenster.
            if ergebnis["grund"] == "gesperrt":
                ergebnis["sperre"] = sperre_lesen(antwort.get("sperre"))
            return ergebnis
        return {"status": "wartet"}

    @fehler_abfangen
    def bedingungen_annehmen(self, alter: bool = False) -> dict:
        """Knopf "Annehmen" der geaenderten Nutzungsbedingungen: sendet den Pflicht-Haken `alter`
        und die Annahme und gibt den neuen Zugang zurueck. Der Haken vom Login zaehlt hier nicht.
        """
        if alter is not True:
            return {"fehler": "alter_fehlt"}
        antwort = self._bedingungen_senden()
        if antwort.get("fehler"):
            return {"fehler": antwort["fehler"]}
        return {"ok": True, "zugang": self.zustand(neu=True)}

    def _bedingungen_senden(self) -> dict:
        """Sendet Haken "mindestens 18" und Annahme der Nutzungsbedingungen in der Fassung dieser
        App; der Server nimmt die Fassung "ab 18" nur mit dem Haken an.
        """
        version = textversionen()["bedingungen"]
        alter = self._server_aufruf(lambda s: s.entscheidung_setzen("alter_18", True, version))
        if alter.get("fehler"):
            return alter
        return self._server_aufruf(lambda s: s.entscheidung_setzen("bedingungen", True, version))

    @fehler_abfangen
    def abmelden(self) -> dict:
        """Meldet ab (Server und Anmeldespeicher) und beendet die Live-Verbindung."""
        if self._betrieb.server is None:
            return {"fehler": "kein_server"}
        self._betrieb.server.abmelden()
        return self._abgemeldet()

    def _abgemeldet(self) -> dict:
        """Gemeinsamer Abschluss von Abmelden und Konto loeschen; eine noch laufende Anmeldung und
        ihr Altershaken enden hier mit.
        """
        if self._betrieb.live:
            self._betrieb.live.stoppen()
            self._betrieb.live.stand.leeren()
        self._betrieb.abgemeldet()
        self._betrieb.karten.leeren()
        self._alter_vorab, self._login = False, None
        self._betrieb.zugang.markieren()
        return {"ok": True, "zugang": self.zustand()}

    @fehler_abfangen
    def konto(self) -> dict:
        """Mein Konto: genau die Daten, die der Admin ueber mich sieht (`GET /v1/konto`)."""
        return self._server_aufruf(lambda s: s.konto())

    @fehler_abfangen
    def konto_ereignisse(self, seite: int = 0) -> dict:
        """Eine Seite der eigenen Zeitleiste."""
        if not (isinstance(seite, int) and not isinstance(seite, bool) and 0 <= seite < 10_000):
            return {"fehler": "ungueltig"}
        return self._server_aufruf(lambda s: s.konto_ereignisse(seite))

    @fehler_abfangen
    def konto_export(self) -> dict:
        """ "Meine Daten herunterladen": Export vom Server, gespeichert, wo das Mitglied waehlt."""
        antwort = self._server_aufruf(lambda s: s.konto_export())
        if "fehler" in antwort:
            return antwort
        return export_speichern(self._fenster, antwort, "raidkompass-meine-daten")

    @fehler_abfangen
    def konto_loeschen(self) -> dict:
        """Loescht das Konto beim Server; danach ist die App abgemeldet (Login-Overlay)."""
        antwort = self._server_aufruf(lambda s: s.konto_loeschen())
        return self._abgemeldet() if antwort.get("ok") else antwort

    @fehler_abfangen
    def entscheidungen(self) -> dict:
        """Eigene Stufen und Entscheidungen vom Server (Mein Konto)."""
        return self._server_aufruf(lambda s: s.entscheidungen())

    @fehler_abfangen
    def entscheidung_setzen(self, art: str, wert: bool) -> dict:
        """Eigene Wahl: Stufe an oder aus, Nutzungsbedingungen annehmen. Die Textversion kommt aus
        `datenschutz.json`, nie aus JavaScript, damit der Server die Fassung kennt, die diese App
        zeigt.
        """
        if not isinstance(wert, bool) or art not in (*STUFEN, "bedingungen"):
            return {"fehler": "ungueltig"}
        version = None if art == "betreiber_anzeige" else textversionen()[art]
        antwort = self._server_aufruf(lambda s: s.entscheidung_setzen(art, wert, version))
        if "stufen" in antwort:  # sofort wirksam, nicht erst mit der Nachricht des Servers
            mitglied = self._betrieb.zugang.stand().get("mitglied") or {}
            if art == "freiwillig" and mitglied.get("freiwillig_neu"):
                # Die Nachfrage ist beantwortet: erst der neue Zugang hebt die Pause der Stufe auf.
                mitglied = self._betrieb.zugang.pruefen(erzwingen=True).get("mitglied") or mitglied
            self._betrieb.stufen_neu(mitglied.get("id"), antwort["stufen"])
        return antwort

    @fehler_abfangen
    def pflichthinweis(self) -> dict:
        """Pflichthinweis der ArenaNet Content Use Policy fuer die Fusszeile jeder Seite mit
        Spielinhalten; woertlich und englisch, nur in `gw2api.json`. Geht ohne Server und
        Internet.
        """
        return {"text": konfig_datei("gw2api.json")["pflichthinweis"]}

    @fehler_abfangen
    def datenschutz(self) -> dict:
        """Angaben zum Verantwortlichen und Adresse des Impressums aus `app.json`; der Text steht in
        `texte/datenschutz.json`. `arenanet` ist der woertliche Pflichthinweis aus `gw2api.json`.
        Geht ohne Server und Internet.
        """
        app = konfig_datei("app.json")
        angaben = app["datenschutz"]
        werte = {k: angaben.get(k) for k in ("verantwortlicher", "anschrift", "email", "stand")}
        arenanet = konfig_datei("gw2api.json")["pflichthinweis"]
        return {**werte, "impressum": app.get("impressum"), "arenanet": arenanet}

    def _server_aufruf(self, aufruf) -> dict:
        """Fuehrt einen Serveraufruf aus; ohne Server oder Netz kommt ein Fehlercode zurueck."""
        if self._betrieb.server is None:
            return {"fehler": "kein_server"}
        try:
            return aufruf(self._betrieb.server)
        except ServerNichtErreichbar as fehler:
            return {"fehler": fehler.code}

    @fehler_abfangen
    def ansicht_melden(self, ansicht: dict) -> dict:
        """Aktuelle Ansicht (Reiter, Titel, Boss); hinaus geht sie nur in einer Hilfesitzung. Den
        Seiteninhalt behaelt die App nur waehrend einer Sitzung und zugeschnitten; bei
        Datenschutz, Impressum, Hilfe und Admin nur die Seiten-id.
        """
        if not isinstance(ansicht, dict):
            return {"fehler": "ungueltig"}
        sauber = {k: _text(ansicht.get(k), n) for k, n in ANSICHT_TEXTE.items()}
        boss = ansicht.get("boss_id")
        ganz = isinstance(boss, int) and not isinstance(boss, bool) and 0 <= boss < 2**53
        sauber["boss_id"] = boss if ganz else None
        cfg = konfig_datei("app.json")["hilfe"]
        inhalt = ansicht.get("inhalt")
        seite = inhalt.get("seite") if isinstance(inhalt, dict) else None
        if seite not in cfg["spiegel_seiten"]:
            seite = None
        if seite is None or seite in cfg["spiegel_nur_ort"]:
            sauber["titel"] = None
        live = self._betrieb.live
        if live:
            if seite is not None:
                live.stand.besuch(seite)
            if live.stand.eigen() is not None and seite is not None:
                sauber["inhalt"] = inhalt_pruefen(inhalt, self._spiegel_kontext(), self._verworfen)
            live.ansicht_melden(sauber)
        return {"ok": True}

    def _spiegel_kontext(self) -> Kontext:
        """Was Python selbst zum Zuschnitt beitraegt: eigene Konten, Einrichtung, Guides."""
        live = self._betrieb.live
        return Kontext(
            eigene_konten=frozenset(self._db.eigene_konten()),
            einrichtung=tuple((self._betrieb.einrichtung or {}).get("punkte") or ()),
            guides=frozenset(guides.alle_slugs()),
            verbunden=live.verbunden() if live else None,
        )

    def _verworfen(self) -> None:
        """Der Sicherheitsgurt hat eine Ansicht verworfen: Ereignis ohne Inhalt (gedrosselt)."""
        self._betrieb.ereignisse.fehler("spiegel_verworfen", "spiegel", 0)

    @fehler_abfangen
    def aktivitaet(self, aktiv: bool) -> dict:
        """Wird das Fenster benutzt? (5 min ohne Eingabe oder minimiert heisst nein.)"""
        if not isinstance(aktiv, bool):
            return {"fehler": "ungueltig"}
        if self._betrieb.live:
            self._betrieb.live.aktivitaet(aktiv)
        return {"ok": True}

    @fehler_abfangen
    def einrichtung(self, neu: bool = False) -> dict:
        """Letztes Ergebnis des Einrichtungs-Checks; `neu` prueft sofort ("Neu pruefen")."""
        if neu is True or self._betrieb.einrichtung is None:
            return self._betrieb.einrichtung_neu()
        return self._betrieb.einrichtung

    @fehler_abfangen
    def js_fehler(self, art: str, modul: str, zeile: int) -> dict:
        """Fehler aus JavaScript als gedrosseltes Ereignis (Art, Datei, Zeile; nie der Text)."""
        if not isinstance(zeile, int) or isinstance(zeile, bool):
            zeile = 0
        art = _text(art, 40) or "js"
        modul = (_text(modul, 200) or "-").rsplit("/", 1)[-1].split("?", 1)[0][:40]
        self._betrieb.ereignisse.fehler(art, modul, max(0, min(zeile, 1_000_000)))
        return {"ok": True}

"""Gilden-Teil der Api: Glocke, Regeln, Gilden-Verwaltung, Rechte, dazu Kanal, Zeitzone und
Discord-Rollen der Raid-Termine und der Kanal fuer Rueckblicke. Eingaben werden auf feste Werte
gekuerzt; ob jemand verwalten darf, entscheidet der Server. Nach jeder Aenderung des eigenen
Stands fragt die App `/v1/hello` neu.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from kern.ui.api_basis import fehler_abfangen

from raidkompass import eingabe, sprache
from raidkompass.app.api_admin import gilde_grenzen
from raidkompass.app.betrieb import Betrieb
from raidkompass.app.server_verbindung import ServerNichtErreichbar
from raidkompass.konfig import adresse_sicher, konfig_datei

DATUM = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
DISCORD_NUMMER = re.compile(r"([0-9]{17,20})?")
# IANA-Form, z. B. Europe/Berlin oder America/Argentina/Salta
ZONE = re.compile(r"[A-Za-z][A-Za-z0-9_+-]*(/[A-Za-z0-9_+-]+){0,2}")
SPRACHE_CODE = re.compile(r"[a-z]{2,3}")  # wie der Server (termine_modelle.TerminEinstellungen)
ZONE_MAX = 64  # wie der Server (termine_modelle.TerminEinstellungen)
STATUS = ("frei", "gesperrt", "abgelehnt")
ROLLEN = ("mitglied", "raidlead", "verwalter")


def _cfg() -> dict:
    return konfig_datei("app.json")["gilde"]


def recht_pruefen(recht: object, an: object, bis: object, grund: object) -> dict | None:
    """Koerper fuer einen Rechte-Haken; None, wenn etwas nicht passt."""
    cfg = _cfg()
    if recht not in cfg["rechte"] or not isinstance(an, bool):
        return None
    if an:
        return {"recht": recht, "an": True}
    if bis is not None and not (isinstance(bis, str) and DATUM.fullmatch(bis)):
        return None
    text = _grund_pruefen(grund)
    return None if text is None else {"recht": recht, "an": False, "bis": bis, "grund": text}


def _grund_pruefen(grund: object) -> str | None:
    """Grund einer Pause (Recht oder ganze Gilde) oder fuer das Beenden einer Gilde, getrimmt;
    None, wenn leer oder zu lang."""
    if not isinstance(grund, str) or not grund.strip() or len(grund) > _cfg()["grund_max"]:
        return None
    return grund.strip()


def einstellungen_pruefen(felder: object) -> dict | None:
    """Nur bekannte Einstellungen mit erlaubten Werten; leere Nummer heisst entfernen."""
    if not isinstance(felder, dict) or not felder:
        return None
    sauber = {}
    for name, wert in felder.items():
        if name == "zuordnung" and wert in ("automatisch", "freischalten"):
            sauber[name] = wert
        elif name == "anfragen_bot" and isinstance(wert, bool):
            sauber[name] = wert
        elif (
            name in ("zugang_rolle_id", "raidlead_rolle_id", "kanal_id")
            and isinstance(wert, str)
            and DISCORD_NUMMER.fullmatch(wert)
        ):
            sauber[name] = wert
        else:
            return None
    return sauber


def _kanal(kanal_id: object) -> str | None:
    """Kanalnummer aus JavaScript, leer heisst None; ValueError, wenn sie nicht passt."""
    kanal = "" if kanal_id is None else kanal_id
    if not isinstance(kanal, str) or not DISCORD_NUMMER.fullmatch(kanal):
        raise ValueError(kanal_id)
    return kanal or None


def termin_einstellungen_pruefen(
    kanal_id: object, zeitzone: object, rollen: object, rueckblick_kanal_id: object = None
) -> dict | None:
    """Koerper fuer `PUT /v1/gilde/termine`; None, wenn etwas nicht passt. Leerer Kanal heisst
    keiner, leerer Rueckblick-Kanal "unter dem Termin"; die Zeitzone prueft der Server (alle
    IANA-Zonen).
    """
    try:
        kanal, rueckblick = _kanal(kanal_id), _kanal(rueckblick_kanal_id)
    except ValueError:
        return None
    if not isinstance(zeitzone, str) or len(zeitzone) > ZONE_MAX or not ZONE.fullmatch(zeitzone):
        return None
    if not isinstance(rollen, list) or len(rollen) > _cfg()["termin_rollen_max"]:
        return None
    if any(not isinstance(r, str) or not r or not DISCORD_NUMMER.fullmatch(r) for r in rollen):
        return None
    return {
        "kanal_id": kanal,
        "zeitzone": zeitzone,
        "rollen": list(dict.fromkeys(rollen)),
        "rueckblick_kanal_id": rueckblick,
    }


def _termine_auswahl(antwort: dict) -> dict:
    """Haengt die Zeitzonen zur Auswahl und die Hoechstzahl der Rollen an (app.json `gilde`)."""
    if "fehler" not in antwort:
        cfg = _cfg()
        antwort["zeitzonen"] = cfg["zeitzonen"]
        antwort["rollen_max"] = cfg["termin_rollen_max"]
    return antwort


class GildeApi:
    """Mixin; die nutzende Klasse setzt `_betrieb` in `__init__`."""

    _betrieb: Betrieb
    _browser: Callable[[str], object]

    def _gilde_aufruf(self, aufruf, neu_fragen: bool = False) -> dict:
        """Serveraufruf; ohne Server oder Netz ein Fehlercode. `neu_fragen`: danach `/v1/hello`."""
        if self._betrieb.server is None:
            return {"fehler": "kein_server"}
        try:
            antwort = aufruf(self._betrieb.server)
        except ServerNichtErreichbar as fehler:
            return {"fehler": fehler.code}
        if neu_fragen and "fehler" not in antwort:
            self._betrieb.zugang.markieren()
        return antwort

    @fehler_abfangen
    def glocke(self) -> dict:
        """Eigene Eintraege der Glocke (neueste zuerst) und die Zahl der ungelesenen."""
        return self._gilde_aufruf(lambda s: s.glocke())

    @fehler_abfangen
    def glocke_gelesen(self, bis_id: int) -> dict:
        """Eintraege bis `bis_id` gelesen; die Zahl im Kopf kommt mit dem naechsten hello."""
        nummer = eingabe.nummer(bis_id)
        if nummer is None:
            return {"fehler": "ungueltig"}
        return self._gilde_aufruf(lambda s: s.glocke_gelesen(nummer), neu_fragen=True)

    @fehler_abfangen
    def gilde_regeln(self) -> dict:
        """Regeln der eigenen Rolle in der aktiven Gilde."""
        return self._gilde_aufruf(lambda s: s.gilde_regeln())

    @fehler_abfangen
    def gilde_regeln_annehmen(self, version: int) -> dict:
        """Regeln in der gezeigten Version annehmen."""
        nummer = eingabe.nummer(version)
        if nummer is None:
            return {"fehler": "ungueltig"}
        return self._gilde_aufruf(lambda s: s.gilde_regeln_annehmen(nummer), neu_fragen=True)

    @fehler_abfangen
    def gilde_amt_abgeben(self) -> dict:
        """Raid-Lead gibt sein Amt ab, etwa beim Umzug aus der EU."""
        return self._gilde_aufruf(lambda s: s.gilde_amt_abgeben(), neu_fragen=True)

    @fehler_abfangen
    def vereinbarung_oeffnen(self) -> dict:
        """Oeffnet die geltende Gilden-Vereinbarung (`/vereinbarung` des Servers) im Browser."""
        server = self._betrieb.server
        if server is None:
            return {"fehler": "kein_server"}
        adresse = sprache.link(server.basis + "/vereinbarung")
        if not adresse_sicher(adresse):
            return {"fehler": "ungueltig"}
        self._browser(adresse)
        return {"ok": True}

    @fehler_abfangen
    def gilde_verwaltung(self) -> dict:
        """Seite "Gilde verwalten" der aktiven Gilde, mit den Grenzen der Eingabefelder."""
        antwort = self._gilde_aufruf(lambda s: s.gilde_verwaltung())
        if "fehler" not in antwort:
            antwort["grenzen"] = gilde_grenzen()
        return antwort

    @fehler_abfangen
    def gilde_mitglied(self, mitglied_id: int, status: str | None, rolle: str | None) -> dict:
        """Freischalten, ablehnen, sperren oder Rolle setzen (genau eins)."""
        nummer = eingabe.nummer(mitglied_id)
        if nummer is None or (status is None) == (rolle is None):
            return {"fehler": "ungueltig"}
        if (status is not None and status not in STATUS) or (
            rolle is not None and rolle not in ROLLEN
        ):
            return {"fehler": "ungueltig"}
        aenderung = {"status": status} if status else {"rolle": rolle}
        return self._gilde_aufruf(lambda s: s.gilde_mitglied(nummer, aenderung), neu_fragen=True)

    @fehler_abfangen
    def gilde_recht(
        self, mitglied_id: int, recht: str, an: bool, bis: str | None, grund: str | None
    ) -> dict:
        """Rechte-Haken eines Mitglieds der aktiven Gilde."""
        nummer = eingabe.nummer(mitglied_id)
        koerper = recht_pruefen(recht, an, bis, grund)
        if nummer is None or koerper is None:
            return {"fehler": "ungueltig"}
        return self._gilde_aufruf(lambda s: s.gilde_recht(nummer, koerper))

    @fehler_abfangen
    def gilde_einstellungen(self, felder: dict) -> dict:
        """Zuordnung der aktiven Gilde aendern."""
        sauber = einstellungen_pruefen(felder)
        if sauber is None:
            return {"fehler": "ungueltig"}
        return self._gilde_aufruf(lambda s: s.gilde_einstellungen(sauber))

    @fehler_abfangen
    def gilde_discord(self) -> dict:
        """Rollen und Textkanaele des Discord-Servers der aktiven Gilde."""
        return self._gilde_aufruf(lambda s: s.gilde_discord())

    @fehler_abfangen
    def gilde_termine(self) -> dict:
        """Termin-Kanal, Zeitzone, Discord-Rollen und Rueckblick-Kanal der aktiven Gilde (nur
        Verwalter)."""
        return _termine_auswahl(self._gilde_aufruf(lambda s: s.gilde_termine()))

    @fehler_abfangen
    def gilde_termine_setzen(
        self,
        kanal_id: str | None,
        zeitzone: str,
        rollen: list,
        rueckblick_kanal_id: str | None = None,
        probe: str | None = None,
        sprache: str | None = None,
    ) -> dict:
        """Setzt Kanal, Zeitzone und Discord-Rollen der Raid-Termine; nach neuer Kanalwahl steht das
        Ergebnis der Probe-Nachricht in `probe` bzw. `rueckblick_probe`. `probe` schickt sie noch
        einmal. `sprache`: None laesst sie.
        """
        koerper = termin_einstellungen_pruefen(kanal_id, zeitzone, rollen, rueckblick_kanal_id)
        if koerper is None or probe not in (None, "termin", "rueckblick"):
            return {"fehler": "ungueltig"}
        if sprache is not None:
            if not isinstance(sprache, str) or not SPRACHE_CODE.fullmatch(sprache):
                return {"fehler": "ungueltig"}
            koerper["sprache"] = sprache
        if probe:
            koerper["probe" if probe == "termin" else "rueckblick_probe"] = True
        return _termine_auswahl(self._gilde_aufruf(lambda s: s.gilde_termine_setzen(koerper)))

    @fehler_abfangen
    def gilde_nachricht(self, text: str, mitglied_id: int | None = None) -> dict:
        """Nachricht an ein Mitglied oder alle Mitglieder der aktiven Gilde."""
        nummer = None if mitglied_id is None else eingabe.nummer(mitglied_id)
        grenze = _cfg()["nachricht_max"]
        if not isinstance(text, str) or not text.strip() or len(text) > grenze:
            return {"fehler": "ungueltig"}
        if mitglied_id is not None and nummer is None:
            return {"fehler": "ungueltig"}
        return self._gilde_aufruf(lambda s: s.gilde_nachricht(text.strip(), nummer))

    @fehler_abfangen
    def admin_recht(
        self,
        mitglied_id: int,
        gilde_id: int | None,
        recht: str,
        an: bool,
        bis: str | None,
        grund: str | None,
    ) -> dict:
        """Betreiber: Rechte-Haken einer Person in einer Gilde (kontoweit ohne Gilde)."""
        nummer = eingabe.nummer(mitglied_id)
        gilde = None if gilde_id is None else eingabe.nummer(gilde_id)
        koerper = recht_pruefen(recht, an, bis, grund)
        if nummer is None or koerper is None or (gilde_id is not None and gilde is None):
            return {"fehler": "ungueltig"}
        koerper["gilde_id"] = gilde
        return self._admin_aufruf(lambda s: s.admin_recht(nummer, koerper))

    @fehler_abfangen
    def admin_nachricht(self, text: str, mitglied_id: int | None, gilde_id: int | None) -> dict:
        """Betreiber: Nachricht an eine Person oder an alle Freien einer Gilde (genau eins)."""
        person = None if mitglied_id is None else eingabe.nummer(mitglied_id)
        gilde = None if gilde_id is None else eingabe.nummer(gilde_id)
        grenze = _cfg()["nachricht_max"]
        if not isinstance(text, str) or not text.strip() or len(text) > grenze:
            return {"fehler": "ungueltig"}
        if (person is None) == (gilde is None):
            return {"fehler": "ungueltig"}
        return self._admin_aufruf(lambda s: s.admin_nachricht(text.strip(), person, gilde))

    @fehler_abfangen
    def admin_gilde_pause(self, gilde_id: int, pausieren: bool, grund: str | None = None) -> dict:
        """Betreiber: Gilde pausieren (Grund Pflicht, DSA Art. 17) oder fortsetzen (ohne Grund)."""
        nummer = eingabe.nummer(gilde_id)
        if nummer is None or not isinstance(pausieren, bool):
            return {"fehler": "ungueltig"}
        if not pausieren:
            return self._admin_aufruf(lambda s: s.admin_gilde_pause(nummer, False))
        text = _grund_pruefen(grund)
        if text is None:
            return {"fehler": "grund_fehlt"}
        return self._admin_aufruf(lambda s: s.admin_gilde_pause(nummer, True, text))

    @fehler_abfangen
    def admin_gilde_beenden(self, gilde_id: int, grund: str) -> dict:
        """Betreiber: Gilde beenden mit Grund (nicht rueckgaengig; der Server loescht ihre Daten
        sofort)."""
        nummer = eingabe.nummer(gilde_id)
        if nummer is None:
            return {"fehler": "ungueltig"}
        text = _grund_pruefen(grund)
        if text is None:
            return {"fehler": "grund_fehlt"}
        return self._admin_aufruf(lambda s: s.admin_gilde_beenden(nummer, text))

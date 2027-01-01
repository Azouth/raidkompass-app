"""Bruecke fuer den Reiter "Termine" und die Startkachel. Der Server der aktiven Gilde entscheidet;
die App prueft Eingaben und Antworten (`raidkompass.termine`), fremde Texte kommen nur escaped an
die Seite. Der Charaktername bleibt auf dem PC. Der Rueckblick wird lokal gerechnet; nur Slugs
und Zahlen gehen an den Server, gepostet wird erst auf Klick.
"""

from __future__ import annotations

import logging

from kern.ui.api_basis import fehler_abfangen

from raidkompass import abend, eingabe, gw2api, rueckblick, serverzeit, termine
from raidkompass.app.api_charakter import geheim_abfangen
from raidkompass.app.api_lead import ALLE, gestartete
from raidkompass.app.betrieb import Betrieb
from raidkompass.app.server_verbindung import ServerNichtErreichbar, ServerVerbindung
from raidkompass.bericht import BerichtFehler, bericht_fuer
from raidkompass.datenbank import Datenbank
from raidkompass.gw2modelle import BAUPLAENE
from raidkompass.konfig import Konfig, konfig_datei

# Zusatzfelder, die eine Fehlerantwort des Servers an die Seite weitergeben darf (nur Zahlen oder
# feste Woerter, nie freie Texte).
FEHLER_ZUSATZ = {
    "version": eingabe.ganz,
    "gruppe": lambda w: w in ("heal", "boon", "dps"),
    "frei_wird": lambda w: w in ("heal", "boon", "dps"),
    "feld": lambda w: isinstance(w, str) and w.isidentifier() and len(w) <= 30,
}
LEITUNG_IN_GILDE = ("raidlead", "verwalter")

log = logging.getLogger(__name__)


def _fehler(roh: dict) -> dict:
    """Fehlerantwort des Servers, auf Code und erlaubte Zusatzfelder gekuerzt."""
    code = roh.get("fehler")
    if not isinstance(code, str) or not code.isidentifier() or len(code) > 40:
        code = "unerwartet"
    zusatz = {k: roh[k] for k, gut in FEHLER_ZUSATZ.items() if k in roh and gut(roh[k])}
    return {"fehler": code, **zusatz}


class TermineApi:
    """Mixin; die nutzende Klasse setzt `_betrieb`, `_db` und `_konfig` und hat `_gw2_zugang`
    (`CharakterApi`)."""

    _betrieb: Betrieb
    _db: Datenbank
    _konfig: Konfig

    # ------------------------------------------------------------ Hilfen

    def _gilde_rolle(self) -> tuple[int | None, str | None]:
        """Aktive Gilde und die eigene Rolle darin (laut letztem `/v1/hello`)."""
        mitglied = self._betrieb.zugang.stand().get("mitglied") or {}
        gilde = mitglied.get("gilde")
        rolle = next((g["rolle"] for g in mitglied.get("gilden") or [] if g["id"] == gilde), None)
        return gilde, rolle

    def _termin_aufruf(self, aufruf, modell) -> dict:
        """Ein Aufruf beim Server, Antwort gegen `modell` geprueft; Fehler als `{fehler}`."""
        server: ServerVerbindung | None = self._betrieb.server
        if server is None:
            return {"fehler": "kein_server"}
        if self._gilde_rolle()[0] is None:
            return {"fehler": "keine_gilde"}
        # Zuletzt nicht erreichbar: nicht erneut warten (die Startseite fragt bei jedem Oeffnen).
        if self._betrieb.zugang.stand().get("zugang") == "offline":
            return {"fehler": "nicht_erreichbar"}
        try:
            roh = aufruf(server)
        except ServerNichtErreichbar as fehler:
            return {"fehler": fehler.code}
        if "fehler" in roh:
            return _fehler(roh)
        daten = termine.lesen(modell, roh)
        return daten if daten is not None else {"fehler": "unerwartet"}

    def _geschrieben(self, antwort: dict) -> dict:
        """Nach einer Aenderung: die Startkachel holt beim naechsten Mal frisch."""
        if "fehler" not in antwort:
            self._betrieb.termine.aufnehmen_lokal()
        return antwort

    # ------------------------------------------------------------ Lesen

    @fehler_abfangen
    def termine(self) -> dict:
        """Termine der aktiven Gilde: {termine, server_zeit, darf_anlegen, vorlage, grenzen}."""
        antwort = self._termin_aufruf(lambda s: s.termine(), termine.TerminListe)
        if "fehler" in antwort:
            return antwort
        self._betrieb.termine.liste_merken(antwort)
        return {**antwort, **self._vorgaben()}

    def _vorgaben(self) -> dict:
        """Ob der Knopf "Neuer Termin" erscheint (der Server prueft trotzdem), ab wann "Raid-Abend
        starten" erscheint, der eigene Discord-Name fuer die Vorschau und die Vorgaben aus
        `app.json` (Plaetze, Grenzen, Rollen, Klassen-Zeichen).
        """
        r = termine.regeln()
        grenzen = {k: r[k] for k in ("plaetze_max", "titel_max", "hinweis_max", "kann_max")}
        name = (self._betrieb.zugang.stand().get("mitglied") or {}).get("name")
        return {
            "darf_anlegen": self._gilde_rolle()[1] in LEITUNG_IN_GILDE,
            "abend_start_vor_h": r["abend_start_vor_h"],
            "ich_name": name if isinstance(name, str) else "",
            "vorlage": dict(r["vorlage"]),
            "grenzen": grenzen,
            "rolle_gruppe": dict(r["rolle_gruppe"]),
            "kann": list(r["kann"]),
            "klassen": {k: dict(v) for k, v in r["klassen"].items()},
        }

    @fehler_abfangen
    def termin(self, termin_id: int) -> dict:
        """Ein Termin mit Aufstellung (`TerminDetail`)."""
        if not eingabe.ganz(termin_id, 1, 2**53):
            return {"fehler": "ungueltig"}
        return self._termin_aufruf(lambda s: s.termin(termin_id), termine.TerminDetail)

    @fehler_abfangen
    def termin_discord_oeffnen(self, termin_id: int) -> dict:
        """Oeffnet den Discord-Post des Termins im Browser, nie im App-Fenster. Die Seite gibt nur
        die Nummer; die Adresse kommt frisch vom Server und ist gegen `DISCORD_LINK` geprueft."""
        t = self.termin(termin_id)
        if "fehler" in t:
            return t
        if t["discord"]["link"] is None:
            return {"fehler": "kein_link"}
        self._browser(t["discord"]["link"])
        return {"ok": True}

    @fehler_abfangen
    def termin_naechster(self) -> dict:
        """Startkachel: der laufende oder naechste offene Termin ({termin: null} ohne) und ob
        die Person Termine anlegen darf. Ohne Gilde oder Server `{fehler}` (die Kachel fehlt)."""
        liste = self._betrieb.termine.liste()
        if liste is None:
            liste = self._termin_aufruf(lambda s: s.termine(), termine.TerminListe)
            if "fehler" in liste:
                return liste
            self._betrieb.termine.liste_merken(liste)
        return {
            "termin": termine.naechster(liste["termine"]),
            "darf_anlegen": self._gilde_rolle()[1] in LEITUNG_IN_GILDE,
        }

    @fehler_abfangen
    def spezialisierungen(self) -> dict:
        """Klassen und Spezialisierungen vom Server (fuer die Auswahl ohne API-Schluessel)."""
        gemerkt = self._betrieb.termine.spezialisierungen()
        if gemerkt is not None:
            return gemerkt
        antwort = self._termin_aufruf(lambda s: s.spezialisierungen(), termine.Spezialisierungen)
        if "fehler" not in antwort:
            self._betrieb.termine.spezialisierungen_merken(antwort)
        return antwort

    # ------------------------------------------------------------ Charakter (bleibt lokal)

    @geheim_abfangen
    def termin_charaktere(self) -> dict:
        """Charaktere ab Stufe 80 aus dem API-Schluessel: {status, charaktere: [{name, klasse}]}.

        `status` wie bei "Mein Charakter" (ok, laedt, aus = kein Schluessel, recht_fehlt ...);
        die Seite fragt bei `laedt` nach `nachladen_ms` erneut.
        """
        gw2 = self._gw2_zugang()
        namen = gw2.hole("charaktere", gw2api.CHARAKTERE)
        if namen.daten is None:
            return {
                "status": namen.status,
                "charaktere": [],
                "nachladen_ms": gw2.kfg["nachladen_ms"],
            }
        kerne = [gw2.hole("kern", gw2api.Kern, pfad={"name": n}) for n in namen.daten]
        stufe_min = konfig_datei("ausruestung.json")["stufe_min"]
        liste = [
            {"name": k.daten["name"], "klasse": k.daten["profession"]}
            for k in kerne
            if k.daten is not None and k.daten["level"] >= stufe_min
        ]
        gesamt = gw2api.zusammen([namen, *kerne], lambda _: None)
        return {
            "status": gesamt.status,
            "charaktere": liste,
            "nachladen_ms": gw2.kfg["nachladen_ms"],
        }

    @geheim_abfangen
    def termin_charakter_spez(self, name: str) -> dict:
        """Klasse und Elite-Spezialisierung des aktiven Build-Tabs von `name` (sonst Core = 0):
        {status, klasse, spez_id}. Nur Charaktere aus `termin_charaktere`."""
        if not isinstance(name, str) or not 1 <= len(name) <= 40:
            return {"fehler": "ungueltig"}
        gw2 = self._gw2_zugang()
        namen = gw2.hole("charaktere", gw2api.CHARAKTERE)
        if namen.daten is None or name not in namen.daten:
            return {"fehler": "unbekannt"}
        grund = gw2.hole("kern", gw2api.Kern, pfad={"name": name})
        if grund.daten is None:
            return {"status": grund.status, "nachladen_ms": gw2.kfg["nachladen_ms"]}
        klasse = grund.daten["profession"]
        tabs = gw2.hole("bauplaene", BAUPLAENE, pfad={"name": name})
        aktiv = next((t for t in tabs.daten or [] if t["is_active"]), None)
        linien = [s["id"] for s in (aktiv["build"]["specializations"] if aktiv else []) if s]
        spez = self.spezialisierungen()
        spez_id = termine.vorbelegung(klasse, linien, None if "fehler" in spez else spez)
        return {
            "status": tabs.status,
            "klasse": klasse,
            "spez_id": spez_id,
            "nachladen_ms": gw2.kfg["nachladen_ms"],
        }

    # ------------------------------------------------------------ Schreiben

    @fehler_abfangen
    def termin_anlegen(self, daten: dict) -> dict:
        """Neuer Termin: {titel, datum, uhrzeit, bedarf, hinweis}; Antwort `TerminAntwort`."""
        sauber = termine.termin_eingabe(daten)
        if sauber is None:
            return {"fehler": "ungueltig"}
        aufruf = self._termin_aufruf(lambda s: s.termin_anlegen(sauber), termine.TerminAntwort)
        return self._geschrieben(aufruf)

    @fehler_abfangen
    def termin_aendern(self, termin_id: int, daten: dict) -> dict:
        """Termin aendern (mit `version`; `nur_pruefen` nennt nur, wer verschoben wuerde)."""
        sauber = termine.termin_eingabe(daten, aendern=True)
        if not eingabe.ganz(termin_id, 1, 2**53) or sauber is None:
            return {"fehler": "ungueltig"}
        aufruf = self._termin_aufruf(
            lambda s: s.termin_aendern(termin_id, sauber), termine.TerminAntwort
        )
        return aufruf if sauber["nur_pruefen"] else self._geschrieben(aufruf)

    @fehler_abfangen
    def termin_absagen(self, termin_id: int, version: int) -> dict:
        """Sagt den Termin ab (Ersteller oder Verwalter)."""
        if not eingabe.ganz(termin_id, 1, 2**53) or not eingabe.ganz(version, 0, 2**53):
            return {"fehler": "ungueltig"}
        aufruf = self._termin_aufruf(
            lambda s: s.termin_absagen(termin_id, version), termine.TerminAntwort
        )
        return self._geschrieben(aufruf)

    @fehler_abfangen
    def termin_anmelden(self, termin_id: int, daten: dict) -> dict:
        """Eigene Anmeldung: {klasse, spez_id, rolle, kann, art, bestaetigt}. Wechselt die Gruppe,
        kommt erst `{fehler: "rueckfrage", gruppe, frei_wird}`; mit `bestaetigt` geht es durch."""
        sauber = termine.anmelde_eingabe(daten)
        if not eingabe.ganz(termin_id, 1, 2**53) or sauber is None:
            return {"fehler": "ungueltig"}
        aufruf = self._termin_aufruf(
            lambda s: s.termin_anmelden(termin_id, sauber), termine.AnmeldeAntwort
        )
        return self._geschrieben(aufruf)

    @fehler_abfangen
    def termin_abmelden(self, termin_id: int) -> dict:
        """Eigene Anmeldung zurueckziehen."""
        if not eingabe.ganz(termin_id, 1, 2**53):
            return {"fehler": "ungueltig"}
        aufruf = self._termin_aufruf(lambda s: s.termin_abmelden(termin_id), termine.AnmeldeAntwort)
        return self._geschrieben(aufruf)

    @fehler_abfangen
    def termin_nachruecken(self, termin_id: int, nr: int, version: int) -> dict:
        """Laesst Anmeldung `nr` von Warteliste oder Ersatz auf einen freien Platz."""
        if (
            not eingabe.ganz(termin_id, 1, 2**53)
            or not eingabe.ganz(nr, 1, 2**53)
            or not eingabe.ganz(version, 0, 2**53)
        ):
            return {"fehler": "ungueltig"}
        aufruf = self._termin_aufruf(
            lambda s: s.termin_lead_aktion(termin_id, nr, "nachruecken", {"version": version}),
            termine.TerminAntwort,
        )
        return self._geschrieben(aufruf)

    @fehler_abfangen
    def termin_entfernen(self, termin_id: int, nr: int, version: int, grund: str = "") -> dict:
        """Nimmt Anmeldung `nr` von der Liste; `grund` ist freiwillig (hoechstens 200 Zeichen)."""
        if (
            not eingabe.ganz(termin_id, 1, 2**53)
            or not eingabe.ganz(nr, 1, 2**53)
            or not eingabe.ganz(version, 0, 2**53)
        ):
            return {"fehler": "ungueltig"}
        if not isinstance(grund, str) or len(grund.strip()) > termine.regeln()["hinweis_max"]:
            return {"fehler": "ungueltig"}
        daten = {"version": version, "grund": grund.strip()}
        aufruf = self._termin_aufruf(
            lambda s: s.termin_lead_aktion(termin_id, nr, "entfernen", daten),
            termine.TerminAntwort,
        )
        return self._geschrieben(aufruf)

    @fehler_abfangen
    def termin_neu_posten(self, termin_id: int) -> dict:
        """Postet den Termin im Discord neu (Ersteller oder Verwalter)."""
        if not eingabe.ganz(termin_id, 1, 2**53):
            return {"fehler": "ungueltig"}
        aufruf = self._termin_aufruf(
            lambda s: s.termin_neu_posten(termin_id), termine.TerminAntwort
        )
        return self._geschrieben(aufruf)

    @fehler_abfangen
    def termin_loeschen(self, termin_id: int) -> dict:
        """Loescht den Termin ganz (nur Verwalter; der Server prueft es)."""
        if not eingabe.ganz(termin_id, 1, 2**53):
            return {"fehler": "ungueltig"}
        aufruf = self._termin_aufruf(lambda s: s.termin_loeschen(termin_id), termine.Ok)
        return self._geschrieben(aufruf)

    # ------------------------------------------------------------ Rueckblick

    def _rueckblick_rechnen(self, server_abend_id: int) -> dict:
        """Entwurf aus den Logs dieses PCs fuer den Abend mit der Server-Nummer; `{fehler}`, wenn
        der Abend nicht hier gestartet wurde (`anderer_pc`) oder keine Kaempfe hat.
        """
        zeile = next((a for a in self._db.abende() if a["server_id"] == server_abend_id), None)
        if zeile is None:
            return {"fehler": "anderer_pc"}
        cfg = abend.einstellungen()
        gestartet = gestartete(self._db)
        fenster = abend.fenster_fuer(f"s:{zeile['id']}", gestartet, cfg)
        if fenster is None:
            return {"fehler": "keine_kaempfe"}
        kaempfe = self._db.kaempfe_zeitraum(
            serverzeit.text(fenster.von), serverzeit.text(fenster.bis)
        )
        versuche = abend.versuche_von(kaempfe, fenster.id, cfg, gestartet)
        frueher = [
            k
            for k in self._db.kaempfe_zeitraum(ALLE[0], serverzeit.text(fenster.von))
            if k.get("erfolg")
        ]
        entwurf = rueckblick.zusammenfassung(versuche, self._bericht_oder_nichts, frueher)
        return entwurf if entwurf is not None else {"fehler": "keine_kaempfe"}

    def _bericht_oder_nichts(self, kampf_id: int) -> dict | None:
        """Kampfbericht fuer Phase und Rest-Leben eines Wipes; ein kaputtes Log gibt None."""
        try:
            return bericht_fuer(self._konfig.daten_ordner, kampf_id, self._db)
        except BerichtFehler:
            return None
        except Exception as fehler:  # noqa: BLE001 - ein Log darf den Rueckblick nie verhindern
            log.warning("Bericht fuer Kampf %s nicht moeglich: %s", kampf_id, type(fehler).__name__)
            return None

    @fehler_abfangen
    def termin_rueckblick(self, termin_id: int, neu: bool = False) -> dict:
        """Vorschau des Rueckblicks: {stand, text, alt, bild_png, entwurf}. Gemerkt je Termin;
        `neu` rechnet aus den Logs neu (etwa nachdem weitere Logs angekommen sind)."""
        if not eingabe.ganz(termin_id, 1, 2**53) or not isinstance(neu, bool):
            return {"fehler": "ungueltig"}
        gemerkt = self._betrieb.termine.rueckblick(termin_id)
        if gemerkt is not None and not neu:
            return gemerkt
        t = self.termin(termin_id)
        if "fehler" in t:
            return t
        if t["status"] != "vorbei" or t["abend_id"] is None:
            return {"fehler": "kein_abend_termin"}
        entwurf = self._rueckblick_rechnen(t["abend_id"])
        if "fehler" in entwurf:
            return entwurf
        vorschau = self._termin_aufruf(
            lambda s: s.termin_rueckblick(termin_id, entwurf), termine.RueckblickVorschau
        )
        if "fehler" in vorschau:
            return vorschau
        vorschau = {**vorschau, "entwurf": entwurf}
        self._betrieb.termine.rueckblick_merken(termin_id, vorschau)
        return vorschau

    @fehler_abfangen
    def termin_rueckblick_posten(self, termin_id: int) -> dict:
        """Der Bot postet den gespeicherten Entwurf im Discord (Antwort auf den Termin-Post)."""
        if not eingabe.ganz(termin_id, 1, 2**53):
            return {"fehler": "ungueltig"}
        aufruf = self._termin_aufruf(
            lambda s: s.termin_rueckblick_posten(termin_id), termine.TerminAntwort
        )
        if "fehler" not in aufruf or aufruf["fehler"] == "schon_gepostet":
            self._betrieb.termine.rueckblick_merken(termin_id, None)
        return self._geschrieben(aufruf)

    @fehler_abfangen
    def termin_rueckblick_verwerfen(self, termin_id: int) -> dict:
        """ "Nicht posten": der Entwurf bleibt ungepostet, die Karte verschwindet."""
        if not eingabe.ganz(termin_id, 1, 2**53):
            return {"fehler": "ungueltig"}
        aufruf = self._termin_aufruf(
            lambda s: s.termin_rueckblick_verwerfen(termin_id), termine.TerminAntwort
        )
        if "fehler" not in aufruf:
            self._betrieb.termine.rueckblick_merken(termin_id, None)
        return self._geschrieben(aufruf)

"""REST-Gespraech der App mit dem Server; nur hier und in `live.py` wird gefunkt. Jede Anfrage
traegt `X-Client-Version` und `X-Geraet`, der Server bindet die Sitzung ans Geraet. Das Token
liegt nur im Windows-Anmeldespeicher. HTTP nur an diesem PC. Zertifikate gegen certifi, nicht
gegen den Windows-Speicher (dort lehnte ein abgelaufenes "ISRG Root X2" das Zertifikat ab).
"""

from __future__ import annotations

import ssl

import certifi
import httpx

from raidkompass import sprache, tresor
from raidkompass.konfig import adresse_sicher
from raidkompass.tresor import TOKEN_NAME


def tls_kontext() -> ssl.SSLContext:
    """Zertifikatspruefung fuer REST und Live: certifi-Liste, Hostname und Zertifikat Pflicht."""
    return ssl.create_default_context(cafile=certifi.where())


class ServerNichtErreichbar(Exception):
    """Kein Netz, Zeitueberschreitung, Server-Fehler (5xx) oder Mengengrenze (429).

    Der Text ist der Grund (Statuscode oder Name des Netzfehlers), `code` der Fehlercode fuer die
    Oberflaeche.
    """

    @property
    def code(self) -> str:
        """`zu_viele_anfragen` bei 429 (Grenze je Route oder Bremse je Absender: "warte eine
        Minute"), sonst `nicht_erreichbar`."""
        return "zu_viele_anfragen" if str(self) == "429" else "nicht_erreichbar"


def server_aufruf(server, aufruf) -> dict:
    """Ruft `aufruf(server)` fuer eine Kontoaktion; ohne Server, Anmeldung oder Netz `{fehler}`."""
    if server is None:
        return {"fehler": "kein_server"}
    if not server.token():
        return {"fehler": "anmeldung_noetig"}
    try:
        return aufruf(server)
    except ServerNichtErreichbar as fehler:
        return {"fehler": fehler.code}


class ServerVerbindung:
    """REST-Aufrufe an den Server; `http` ist in Tests ein FastAPI-TestClient."""

    def __init__(
        self,
        basis_url: str,
        version: str,
        geraet: str,
        keyring_dienst: str,
        timeout_s: float = 5,
        http: httpx.Client | None = None,
        speicher=tresor,
    ):
        if not adresse_sicher(basis_url):
            raise ValueError("Server nur ueber HTTPS (oder HTTP auf diesem PC)")
        self.basis = basis_url.rstrip("/")
        self._version = version
        self._geraet = geraet
        self._dienst = keyring_dienst
        self._http = http or httpx.Client(timeout=timeout_s, verify=tls_kontext())
        self._speicher = speicher
        self.gilde: int | None = None

    def live_optionen(self) -> dict:
        """Zusatz fuer den Live-Aufbau: bei wss:// der certifi-Kontext (ws:// erlaubt keinen)."""
        return {"ssl": tls_kontext()} if self.basis.startswith("https://") else {}

    @property
    def live_url(self) -> str:
        """Adresse des Live-Kanals (ws:// bzw. wss://)."""
        return "ws" + self.basis[4:] + "/v1/live"

    def token(self) -> str | None:
        """Das gespeicherte Token oder None."""
        return self._speicher.lesen(self._dienst, TOKEN_NAME)

    def kopfzeilen(self) -> dict[str, str]:
        """Kopfzeilen jeder Anfrage, auch fuer den Aufbau der Live-Verbindung."""
        # `X-Ohne-Gilde`: diese App kennt die Nutzung ohne Gilde; alte Apps schicken es nicht und
        # sehen ohne freie Gilde weiter "wartet" (Server, `ohne_gilde.py`).
        kopf = {"X-Client-Version": self._version, "X-Geraet": self._geraet, "X-Ohne-Gilde": "1"}
        token = self.token()
        if token:
            kopf["Authorization"] = f"Bearer {token}"
        if self.gilde is not None:
            kopf["X-Gilde"] = str(self.gilde)
        return kopf

    def _anfrage(
        self, methode: str, pfad: str, json: dict | None = None, abfrage: dict | None = None
    ) -> dict:
        """Eine Anfrage; Antworten mit 4xx kommen als dict zurueck (`{"fehler": ...}`)."""
        try:
            antwort = self._http.request(
                methode, self.basis + pfad, json=json, params=abfrage, headers=self.kopfzeilen()
            )
        except httpx.HTTPError as fehler:
            raise ServerNichtErreichbar(type(fehler).__name__) from fehler
        if antwort.status_code >= 500 or antwort.status_code == 429:
            raise ServerNichtErreichbar(str(antwort.status_code))
        try:
            daten = antwort.json()
        except ValueError as fehler:
            raise ServerNichtErreichbar("keine_json_antwort") from fehler
        return daten if isinstance(daten, dict) else {"fehler": "unerwartet"}

    def hello(self) -> dict:
        """Zugangsstatus und Serverdaten (`/v1/hello`)."""
        return self._anfrage("GET", "/v1/hello")

    def auth_start(self) -> dict:
        """Neues Login-Ticket, gebunden an dieses Geraet: ticket, pruefcode, login_url, Fristen."""
        return self._anfrage("POST", "/v1/auth/start", {"geraet": self._geraet})

    def auth_poll(self, ticket: str) -> dict:
        """Ergebnis der Anmeldung; bei `ok` wird das Token gespeichert und nicht zurueckgegeben."""
        antwort = self._anfrage("POST", "/v1/auth/poll", {"ticket": ticket})
        token = antwort.pop("token", None)
        if antwort.get("status") == "ok" and token:
            self._speicher.schreiben(self._dienst, TOKEN_NAME, token)
        return antwort

    def konto(self) -> dict:
        """Die eigenen Daten, genau wie der Admin sie sieht (`GET /v1/konto`)."""
        return self._anfrage("GET", "/v1/konto")

    def konto_ereignisse(self, seite: int) -> dict:
        """Eine Seite der eigenen Zeitleiste."""
        return self._anfrage("GET", "/v1/konto/ereignisse", abfrage={"seite": seite})

    def konto_export(self) -> dict:
        """Alles, was der Server ueber mich hat (`GET /v1/konto/export`)."""
        return self._anfrage("GET", "/v1/konto/export")

    def konto_loeschen(self) -> dict:
        """Loescht das Konto beim Server; bei Erfolg ist auch das Token weg."""
        antwort = self._anfrage("DELETE", "/v1/konto")
        if antwort.get("ok"):
            self._speicher.loeschen(self._dienst, TOKEN_NAME)
        return antwort

    def entscheidungen(self) -> dict:
        """Eigene Stufen und Entscheidungen ({stufen, entscheidungen})."""
        return self._anfrage("GET", "/v1/konto/entscheidungen")

    def entscheidung_setzen(self, art: str, wert: bool, text_version: int | None) -> dict:
        """Eine eigene Wahl (Stufe oder Nutzungsbedingungen) mit Version und Sprache des gezeigten
        Texts (Nutzungsbedingungen: `nutzung`, Stufen: `datenschutz`)."""
        koerper = {"art": art, "wert": wert}
        if text_version is not None:
            koerper["text_version"] = text_version
        text = "nutzung" if art == "bedingungen" else "datenschutz"
        abfrage = {"sprache": sprache.rechtstext_sprache(text)}
        return self._anfrage("PUT", "/v1/konto/entscheidungen", koerper, abfrage)

    def admin_mitglieder(self) -> dict:
        """Karten aller Mitglieder fuer den Leitstand (nur Admins)."""
        return self._anfrage("GET", "/v1/admin/mitglieder")

    def admin_mitglied(self, mitglied_id: int) -> dict:
        """Detail eines Mitglieds (dieselben Daten wie dessen "Mein Konto")."""
        return self._anfrage("GET", f"/v1/admin/mitglieder/{mitglied_id}")

    def admin_export(self, mitglied_id: int) -> dict:
        """Auskunft fuer ein Mitglied, das per Mail fragt (nur Admins)."""
        return self._anfrage("GET", f"/v1/admin/mitglieder/{mitglied_id}/export")

    def admin_aendern(self, mitglied_id: int, aenderung: dict) -> dict:
        """Freigeben, Rolle setzen, sperren oder entsperren; Antwort ist das neue Detail."""
        return self._anfrage("PATCH", f"/v1/admin/mitglieder/{mitglied_id}", aenderung)

    def admin_ereignisse(self, mitglied_id: int | None, seite: int) -> dict:
        """Zeitleiste aller oder eines Mitglieds."""
        abfrage = {"seite": seite}
        if mitglied_id is not None:
            abfrage["mitglied"] = mitglied_id
        return self._anfrage("GET", "/v1/admin/ereignisse", abfrage=abfrage)

    def admin_gilden(self) -> dict:
        """Alle Gilden mit Mitgliedern und offene Antraege (Gilde anmelden)."""
        return self._anfrage("GET", "/v1/admin/gilden")

    def admin_gilde_entscheiden(self, gilde_id: int, bestaetigen: bool) -> dict:
        """Bestaetigt eine zugestimmte Gilde oder lehnt sie ab; Antwort ist die neue Uebersicht."""
        aktion = "bestaetigen" if bestaetigen else "ablehnen"
        return self._anfrage("POST", f"/v1/admin/gilden/{gilde_id}/{aktion}")

    def admin_antrag_loeschen(self, antrag_id: int) -> dict:
        """Loescht einen offenen Antrag; Antwort ist die neue Uebersicht."""
        return self._anfrage("DELETE", f"/v1/admin/gilden/antraege/{antrag_id}")

    def admin_ohne_gilde(self, offen: bool | None = None) -> dict:
        """Schalter "Anmeldung ohne Gilde" lesen oder (mit `offen`) setzen (Betreiber)."""
        if offen is None:
            return self._anfrage("GET", "/v1/admin/ohne-gilde")
        return self._anfrage("PUT", "/v1/admin/ohne-gilde", {"offen": offen})

    def gilde_angebot(self, gilde_id: int, beitreten: bool) -> dict:
        """Antwort auf "Gilde X nutzt Raidkompass. Beitreten?" (ja: Mitglied, nein: merken)."""
        aktion = "beitreten" if beitreten else "nein"
        return self._anfrage("POST", f"/v1/gilden/angebote/{gilde_id}/{aktion}")

    def tickets(self, alle: bool) -> dict:
        """Eigene Tickets oder (Team) alle; Kopf je Ticket ohne Verlauf."""
        return self._anfrage("GET", "/v1/tickets", abfrage={"alle": "true"} if alle else None)

    def ticket(self, ticket_id: int) -> dict:
        """Ticket mit Verlauf; die Nachrichten der Gegenseite gelten danach als gelesen."""
        return self._anfrage("GET", f"/v1/tickets/{ticket_id}")

    def ticket_anlegen(self, text: str, live: bool, kontext: dict) -> dict:
        """Neues Ticket; `live` oeffnet zusaetzlich eine Hilfe-Anfrage."""
        return self._anfrage(
            "POST", "/v1/tickets", {"text": text, "live": live, "kontext": kontext}
        )

    def frage_an_leads(self, text: str) -> dict:
        """Frage an die Raid-Leads der aktiven Gilde (ohne Kontext und Live-Hilfe)."""
        return self._anfrage("POST", "/v1/tickets", {"art": "raidlead", "text": text})

    # ------------------------------------------------------------ Glocke und Gilde

    def glocke(self) -> dict:
        """Eigene Eintraege der Glocke, neueste zuerst, und die Zahl der ungelesenen."""
        return self._anfrage("GET", "/v1/glocke")

    def glocke_gelesen(self, bis_id: int) -> dict:
        """Eigene Eintraege bis `bis_id` als gelesen markieren."""
        return self._anfrage("POST", "/v1/glocke/gelesen", {"bis_id": bis_id})

    def gilde_regeln(self) -> dict:
        """Regeln der eigenen Rolle in der aktiven Gilde und ob sie offen sind, in der Sprache der
        App, soweit der Server sie hat."""
        return self._anfrage("GET", "/v1/gilde/regeln", abfrage={"sprache": sprache.aktuell()})

    def gilde_regeln_annehmen(self, version: int) -> dict:
        """Regeln der eigenen Rolle in der gezeigten Version annehmen. Dieselbe `sprache` wie beim
        Lesen: der Server leitet daraus mit derselben Regel ab, welche Fassung zu sehen war."""
        abfrage = {"sprache": sprache.aktuell()}
        return self._anfrage("POST", "/v1/gilde/regeln", {"version": version}, abfrage)

    def gilde_amt_abgeben(self) -> dict:
        """Raid-Lead gibt sein Amt in der aktiven Gilde ab und bleibt Mitglied."""
        return self._anfrage("POST", "/v1/gilde/amt_abgeben", {})

    def gilde_verwaltung(self) -> dict:
        """Seite "Gilde verwalten" der aktiven Gilde (nur Verwalter)."""
        return self._anfrage("GET", "/v1/gilde/verwaltung")

    def gilde_mitglied(self, mitglied_id: int, aenderung: dict) -> dict:
        """Status oder Rolle eines Mitglieds der aktiven Gilde."""
        return self._anfrage("PATCH", f"/v1/gilde/mitglieder/{mitglied_id}", aenderung)

    def gilde_recht(self, mitglied_id: int, recht: dict) -> dict:
        """Rechte-Haken eines Mitglieds der aktiven Gilde."""
        return self._anfrage("PUT", f"/v1/gilde/rechte/{mitglied_id}", recht)

    def gilde_einstellungen(self, felder: dict) -> dict:
        """Zuordnung der aktiven Gilde (automatisch, Rollen, Kanal)."""
        return self._anfrage("PATCH", "/v1/gilde/einstellungen", felder)

    def gilde_discord(self) -> dict:
        """Rollen und Textkanaele des Discord-Servers der aktiven Gilde."""
        return self._anfrage("GET", "/v1/gilde/discord")

    def gilde_termine(self) -> dict:
        """Termin-Kanal, Zeitzone, Discord-Rollen und Rueckblick-Kanal der aktiven Gilde
        (Verwalter)."""
        return self._anfrage("GET", "/v1/gilde/termine")

    def gilde_termine_setzen(self, daten: dict) -> dict:
        """Setzt sie (`TerminEinstellungen`); nach neuer Kanalwahl mit Ergebnis der Proben."""
        return self._anfrage("PUT", "/v1/gilde/termine", daten)

    def gilde_nachricht(self, text: str, mitglied_id: int | None) -> dict:
        """Nachricht der Gildenleitung in die Glocke (eine Person oder alle)."""
        return self._anfrage(
            "POST", "/v1/gilde/nachricht", {"text": text, "mitglied_id": mitglied_id}
        )

    def admin_recht(self, mitglied_id: int, recht: dict) -> dict:
        """Rechte-Haken einer Person (Betreiber; `gilde_id` im Koerper, kontoweit ohne)."""
        return self._anfrage("PUT", f"/v1/admin/rechte/{mitglied_id}", recht)

    def admin_nachricht(self, text: str, mitglied_id: int | None, gilde_id: int | None) -> dict:
        """Nachricht des Betreibers in die Glocke: an eine Person oder an eine ganze Gilde."""
        koerper = {"text": text, "mitglied_id": mitglied_id, "gilde_id": gilde_id}
        return self._anfrage("POST", "/v1/admin/nachricht", koerper)

    def admin_gilde_pause(self, gilde_id: int, pausieren: bool, grund: str | None = None) -> dict:
        """Gilde pausieren (mit Grund, Mitglieder und Discord-Admin lesen ihn) oder fortsetzen
        (ohne Grund, Betreiber)."""
        if pausieren:
            return self._anfrage("POST", f"/v1/admin/gilden/{gilde_id}/pausieren", {"grund": grund})
        return self._anfrage("POST", f"/v1/admin/gilden/{gilde_id}/fortsetzen")

    def admin_gilde_beenden(self, gilde_id: int, grund: str) -> dict:
        """Gilde beenden mit Grund (Betreiber): der Server loescht sofort alle ihre Daten bis auf
        die Nachweise."""
        return self._anfrage("POST", f"/v1/admin/gilden/{gilde_id}/beenden", {"grund": grund})

    def ticket_nachricht(self, ticket_id: int, text: str) -> dict:
        """Weitere Nachricht im Ticket (Mitglied oder Team)."""
        return self._anfrage("POST", f"/v1/tickets/{ticket_id}/nachrichten", {"text": text})

    def beitrag_melden(self, ticket_id: int, nachricht_id: int, meldung: dict) -> dict:
        """Meldet eine Frage an die Raid-Leads oder eine Antwort (`meldung`: Grund und Text)."""
        pfad = f"/v1/tickets/{int(ticket_id)}/nachrichten/{int(nachricht_id)}/meldungen"
        return self._anfrage("POST", pfad, meldung)

    def ticket_status(self, ticket_id: int, status: str) -> dict:
        """Status setzen (nur Team)."""
        return self._anfrage("PATCH", f"/v1/tickets/{ticket_id}", {"status": status})

    def hilfe_anbieten(self, mitglied_id: int) -> dict:
        """Admin bietet einem Mitglied eine Hilfesitzung an."""
        return self._anfrage("POST", "/v1/hilfe", {"mitglied_id": mitglied_id})

    def hilfe_aktion(self, sitzung_id: int, aktion: str, daten: dict | None = None) -> dict:
        """`zusagen` (`daten`: Textversion) oder `beenden` (auch Ablehnen und Zurueckziehen). Die
        Zusage nennt die Sprache des gezeigten Hinweises zur Hilfesitzung (`datenschutz`)."""
        abfrage = None
        if aktion == "zusagen":
            abfrage = {"sprache": sprache.rechtstext_sprache("datenschutz")}
        return self._anfrage("POST", f"/v1/hilfe/{sitzung_id}/{aktion}", daten, abfrage)

    def hilfe_hinweis(self, sitzung_id: int, hinweis: dict) -> dict:
        """Hervorheben oder Nachricht an das Mitglied der Sitzung."""
        return self._anfrage("POST", f"/v1/hilfe/{sitzung_id}/hinweis", hinweis)

    def guides_eigen(self) -> dict:
        """Die veroeffentlichte Gruppentaktik aller Bosse (alle Freigeschalteten)."""
        return self._anfrage("GET", "/v1/guides/eigen")

    def admin_guide(self, slug: str, version: int | None = None) -> dict:
        """Versionen eines Bosses mit der neuesten, oder (mit `version`) eine bestimmte."""
        pfad = f"/v1/admin/guides/{slug}" + (f"/{version}" if version is not None else "")
        return self._anfrage("GET", pfad)

    def admin_guide_speichern(self, slug: str, inhalt: dict) -> dict:
        """Speichert die Gruppentaktik als neue Version (Entwurf)."""
        return self._anfrage("POST", f"/v1/admin/guides/{slug}", {"inhalt": inhalt})

    def admin_guide_veroeffentlichen(self, slug: str, version: int) -> dict:
        """Macht eine Version fuer alle sichtbar (auch eine alte: "zurueck auf Version n")."""
        return self._anfrage("POST", f"/v1/admin/guides/{slug}/{version}/veroeffentlichen")

    def admin_guide_zuruecknehmen(self, slug: str) -> dict:
        """Nimmt die Veroeffentlichung zurueck; alle sehen wieder den Standard-Guide."""
        return self._anfrage("POST", f"/v1/admin/guides/{slug}/zuruecknehmen")

    def abende(self) -> dict:
        """Laufende Raid-Abende mit Serverzeit (`GET /v1/abende`, Vertrag 4.3)."""
        return self._anfrage("GET", "/v1/abende")

    def abend_starten(self, salz: str, kuerzel: list[str], termin_id: int | None = None) -> dict:
        """Startet den Abend des Leads; Antwort `{abend}` oder `{fehler, abend}` (laeuft schon). Mit
        `termin_id` aus einem Raid-Termin: der Termin laeuft dann, Anmelden ist zu.
        """
        koerper = {"salz": salz, "kuerzel": kuerzel}
        if termin_id is not None:
            koerper["termin_id"] = int(termin_id)
        return self._anfrage("POST", "/v1/abende", koerper)

    def abend_beenden(self, abend_id: int) -> dict:
        """Beendet den Abend (Lead oder Admin); der Server loescht ihn samt Plaenen."""
        return self._anfrage("POST", f"/v1/abende/{int(abend_id)}/beenden")

    def abend_plaene(self, abend_id: int) -> dict:
        """Alle Plaene des Abends mit `plan_version` (`GET /v1/abende/<id>/plan`)."""
        return self._anfrage("GET", f"/v1/abende/{int(abend_id)}/plan")

    def abend_plan_setzen(
        self,
        abend_id: int,
        slug: str,
        modus: str,
        inhalt: dict,
        bestaetigt: int | None = None,
        basis: int | None = None,
    ) -> dict:
        """Sendet den Plan fuer Boss und Modus (nur der Lead). `bestaetigt`: Textversion der
        Warnung; `basis`: zuletzt bekannte Planversion, bei Abweichung 409.
        """
        pfad = f"/v1/abende/{int(abend_id)}/plan/{slug}"
        koerper = {"modus": modus, "inhalt": inhalt}
        if bestaetigt is not None:
            koerper["bestaetigt"] = {"text": int(bestaetigt)}
        if basis is not None:
            koerper["basis"] = int(basis)
        # Die Warnung steht in den Texten der App, also in ihrer Sprache (Nachweis).
        return self._anfrage("PUT", pfad, koerper, {"sprache": sprache.aktuell()})

    def notiz_melden(self, abend_id: int, slug: str, meldung: dict) -> dict:
        """Meldet eine gesendete Notiz oder Beschriftung (`meldung` ist geprueft)."""
        return self._anfrage("POST", f"/v1/abende/{int(abend_id)}/plan/{slug}/meldungen", meldung)

    def meldungen(self, betreiber: bool) -> dict:
        """Meldungen der eigenen Gilde (Gildenleitung) oder aller Gilden (Betreiber)."""
        return self._anfrage("GET", "/v1/admin/meldungen" if betreiber else "/v1/gilde/meldungen")

    def meldung_bearbeiten(self, nr: int, aktion: str, daten: dict, betreiber: bool) -> dict:
        """Entscheiden, Nachricht oder Pause zu einer Meldung (`aktion` ist geprueft)."""
        bereich = "admin" if betreiber else "gilde"
        return self._anfrage("POST", f"/v1/{bereich}/meldungen/{int(nr)}/{aktion}", daten)

    def eigene_meldungen(self) -> dict:
        """Eigene Meldungen mit Ergebnis (`GET /v1/konto/meldungen`)."""
        return self._anfrage("GET", "/v1/konto/meldungen")

    def abend_plan_loeschen(
        self, abend_id: int, slug: str, modus: str, basis: int | None = None
    ) -> dict:
        """Nimmt den Plan fuer Boss und Modus weg (nur der Lead des Abends); `basis` wie beim
        Setzen."""
        pfad = f"/v1/abende/{int(abend_id)}/plan/{slug}"
        abfrage = {"modus": modus} if basis is None else {"modus": modus, "basis": int(basis)}
        return self._anfrage("DELETE", pfad, abfrage=abfrage)

    # Raid-Anmeldung (Plan raid-anmeldung 6): Termine der Gilde aus `X-Gilde`. Nummern sind Zahlen.

    def termine(self) -> dict:
        """Kommende, laufende und kuerzlich vorbeigegangene Termine (`GET /v1/termine`)."""
        return self._anfrage("GET", "/v1/termine")

    def termin(self, termin_id: int) -> dict:
        """Ein Termin mit Aufstellung (`GET /v1/termine/<id>`)."""
        return self._anfrage("GET", f"/v1/termine/{int(termin_id)}")

    def termin_anlegen(self, daten: dict) -> dict:
        """Neuer Termin (`TerminNeu`); Antwort `TerminAntwort`."""
        return self._anfrage("POST", "/v1/termine", daten)

    def termin_aendern(self, termin_id: int, daten: dict) -> dict:
        """Titel, Zeit, Plaetze oder Hinweis aendern (`TerminAendern`, mit `version`)."""
        return self._anfrage("PATCH", f"/v1/termine/{int(termin_id)}", daten)

    def termin_absagen(self, termin_id: int, version: int) -> dict:
        """Sagt den Termin ab (Ersteller oder Verwalter)."""
        return self._anfrage("POST", f"/v1/termine/{int(termin_id)}/absagen", {"version": version})

    def termin_anmelden(self, termin_id: int, daten: dict) -> dict:
        """Eigene Anmeldung anlegen oder aendern (`Anmeldung`); Antwort `AnmeldeAntwort`."""
        return self._anfrage("PUT", f"/v1/termine/{int(termin_id)}/anmeldung", daten)

    def termin_abmelden(self, termin_id: int) -> dict:
        """Eigene Anmeldung zurueckziehen."""
        return self._anfrage("DELETE", f"/v1/termine/{int(termin_id)}/anmeldung")

    def termin_lead_aktion(self, termin_id: int, nr: int, aktion: str, daten: dict) -> dict:
        """`nachruecken` oder `entfernen` fuer Anmeldung `nr` (Ersteller oder Verwalter)."""
        if aktion not in ("nachruecken", "entfernen"):
            raise ValueError(aktion)
        pfad = f"/v1/termine/{int(termin_id)}/anmeldungen/{int(nr)}/{aktion}"
        return self._anfrage("POST", pfad, daten)

    def termin_neu_posten(self, termin_id: int) -> dict:
        """Postet den Termin im Discord neu (fehlte oder Bot durfte nicht schreiben)."""
        return self._anfrage("POST", f"/v1/termine/{int(termin_id)}/neu_posten")

    def termin_loeschen(self, termin_id: int) -> dict:
        """Loescht den Termin ganz (nur Verwalter)."""
        return self._anfrage("DELETE", f"/v1/termine/{int(termin_id)}")

    def termin_rueckblick(self, termin_id: int, daten: dict) -> dict:
        """Rueckblick als Entwurf speichern (`RueckblickEntwurf`); Antwort mit Vorschau."""
        return self._anfrage("PUT", f"/v1/termine/{int(termin_id)}/rueckblick", daten)

    def termin_rueckblick_posten(self, termin_id: int) -> dict:
        """Der Bot postet den Rueckblick im Discord (Antwort auf den Termin-Post)."""
        return self._anfrage("POST", f"/v1/termine/{int(termin_id)}/rueckblick/posten")

    def termin_rueckblick_verwerfen(self, termin_id: int) -> dict:
        """ "Nicht posten": der Entwurf bleibt ungepostet."""
        return self._anfrage("DELETE", f"/v1/termine/{int(termin_id)}/rueckblick")

    def admin_termine(self, gilde_id: int) -> dict:
        """Alle Termine einer Gilde fuer den Betreiber (ohne Namen der Angemeldeten)."""
        return self._anfrage("GET", "/v1/admin/termine", abfrage={"gilde": int(gilde_id)})

    def admin_termin(self, termin_id: int, aktion: str, grund: str) -> dict:
        """Betreiber: `absagen` oder `loeschen` eines Termins, nur mit Grund."""
        if aktion == "absagen":
            pfad = f"/v1/admin/termine/{int(termin_id)}/absagen"
            return self._anfrage("POST", pfad, {"grund": grund})
        if aktion == "loeschen":
            pfad = f"/v1/admin/termine/{int(termin_id)}"
            return self._anfrage("DELETE", pfad, {"grund": grund})
        raise ValueError(aktion)

    def spezialisierungen(self) -> dict:
        """Klassen und Spezialisierungen fuer die Auswahl ohne API-Schluessel."""
        return self._anfrage("GET", "/v1/spezialisierungen")

    def abmelden(self) -> None:
        """Beendet die Sitzung beim Server (wenn erreichbar) und loescht das Token immer."""
        try:
            if self.token():
                self._anfrage("POST", "/v1/auth/logout")
        except ServerNichtErreichbar:
            pass
        finally:
            self._speicher.loeschen(self._dienst, TOKEN_NAME)

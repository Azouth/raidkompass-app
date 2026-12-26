"""Hilfe-Teil der Api: Tickets, Hilfesitzung, Spiegelansicht. Eingaben werden vor dem Senden auf
Laenge, Typ und Werte geprueft; entscheiden darf der Server. Der Inhalt der offenen Seite geht
nur in einer aktiven Hilfesitzung und nur fuer `hilfe.spiegel_seiten` hinaus, zugeschnitten auf
erlaubte Felder; trifft der Sicherheitsgurt (Pfade, Discord-IDs, echte Namen), geht nichts
hinaus.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable

from kern.ui.api_basis import fehler_abfangen

from raidkompass import guides, lead_plan
from raidkompass.app.betrieb import Betrieb
from raidkompass.app.server_verbindung import ServerNichtErreichbar
from raidkompass.app.spiegel_zuschnitt import Kontext, gurt_trifft, zuschneiden
from raidkompass.app.stufen import textversionen
from raidkompass.konfig import konfig_datei
from raidkompass.version import VERSION

TICKET_STATUS = ("offen", "in_arbeit", "erledigt")
ZIEL_MUSTER = re.compile(r"[a-z0-9_:-]{1,40}")


def _nummer(wert: object) -> int | None:
    """Positive ganze Zahl (keine Wahrheitswerte), sonst None."""
    if isinstance(wert, int) and not isinstance(wert, bool) and 0 < wert < 2**53:
        return wert
    return None


def _text(wert: object, maximal: int) -> str | None:
    """Nicht leerer Text bis `maximal` Zeichen, sonst None (der Server bereinigt noch einmal)."""
    if not isinstance(wert, str) or not wert.strip() or len(wert) > maximal:
        return None
    return wert


def gw2_schluessel_drin(text: str) -> bool:
    """Steht im Text etwas, das wie ein GW2-API-Schluessel aussieht (Muster aus `gw2api.json`)? So
    ein Text geht nie an den Server, weder im Ticket noch in der Hilfe-Sitzung.
    """
    muster = konfig_datei("gw2api.json")["schluessel_muster"].removeprefix("^").removesuffix("$")
    return re.search(muster, text) is not None


def kontext_standard() -> Kontext:
    """Zuschnitt-Kontext ohne laufende App (Tests, Werkzeuge): nur die eingebauten Guides."""
    return Kontext(guides=frozenset(guides.alle_slugs()))


def inhalt_pruefen(
    inhalt: object, kontext: Kontext | None = None, verworfen: Callable[[], object] | None = None
) -> dict | None:
    """`{seite, daten}` einer erlaubten Seite, zugeschnitten und klein genug; sonst None.
    `verworfen` wird gerufen, wenn der Sicherheitsgurt trifft (Ereignis ohne Inhalt).
    """
    cfg = konfig_datei("app.json")["hilfe"]
    if not isinstance(inhalt, dict) or inhalt.get("seite") not in cfg["spiegel_seiten"]:
        return None
    zuschnitt = zuschneiden(inhalt["seite"], inhalt.get("daten"), kontext or kontext_standard())
    if zuschnitt is None:
        return None
    if gurt_trifft(zuschnitt.daten, zuschnitt.geheim):
        if verworfen:
            verworfen()
        return None
    try:
        text = json.dumps({"seite": inhalt["seite"], "daten": zuschnitt.daten}, ensure_ascii=False)
    except (TypeError, ValueError):
        return None
    # Zurueck aus dem Text: so geht nur reines JSON hinaus (keine Tupel, keine fremden Typen).
    return json.loads(text) if len(text.encode()) <= cfg["inhalt_max_kb"] * 1024 else None


def seiten_pruefen(seiten: object) -> list[str] | None:
    """Hoechstens `letzte_seiten` Seiten-ids aus der Seitenliste, sonst None."""
    cfg = konfig_datei("app.json")["hilfe"]
    if not isinstance(seiten, list) or len(seiten) > cfg["letzte_seiten"]:
        return None
    if not all(isinstance(s, str) and s in cfg["spiegel_seiten"] for s in seiten):
        return None
    return list(seiten)


def _passt(wert: object, muster: object, teile: dict) -> bool:
    """Passt `wert` zur Form `muster` aus `konfig/spiegel_schema.json` (Beschreibung dort)?"""
    if isinstance(muster, str) and muster.startswith("@"):
        return _passt(wert, teile[muster[1:]], teile)
    if wert is None:
        return True
    if isinstance(muster, str):
        ist_zahl = isinstance(wert, (int, float)) and not isinstance(wert, bool)
        return {
            "text": isinstance(wert, str),
            "zahl": ist_zahl,
            "bool": isinstance(wert, bool),
            "wert": isinstance(wert, (str, bool)) or ist_zahl,
            "leer": False,
        }[muster]
    if isinstance(wert, dict) and set(wert) == {"fehler"} and isinstance(wert["fehler"], str):
        return True  # Fehler einer Api-Methode steht anstelle der Daten
    if isinstance(muster, list):
        return isinstance(wert, list) and all(_passt(w, muster[0], teile) for w in wert)
    if not isinstance(wert, dict):
        return False
    for schluessel, eintrag in wert.items():
        form = muster.get(schluessel)
        if form is None and "*" in muster and str(schluessel).isdigit():
            form = muster["*"]
        if form is None or not _passt(eintrag, form, teile):
            return False
    return True


def spiegel_inhalt(inhalt: object) -> dict | None:
    """Inhalt fuer die Spiegelansicht des Admins, oder None, wenn er nicht gezeichnet werden darf.
    Er kommt von einem anderen Mitglied und ist fremde Eingabe: nur `{seite, daten}` einer
    erlaubten Seite, passend zum Schema.
    """
    cfg = konfig_datei("app.json")["hilfe"]
    schema = konfig_datei("spiegel_schema.json")
    if not isinstance(inhalt, dict) or set(inhalt) != {"seite", "daten"}:
        return None
    seite, daten = inhalt["seite"], inhalt["daten"]
    if not isinstance(seite, str) or seite not in cfg["spiegel_seiten"]:
        return None
    if not isinstance(daten, dict) or not _passt(daten, schema["seiten"][seite], schema["teile"]):
        return None
    if (
        seite == "guides"
        and daten.get("slug") is not None
        and daten["slug"] not in guides.alle_slugs()
    ):
        return None
    return inhalt


class HilfeApi:
    """Mixin; die nutzende Klasse setzt `_betrieb` in `__init__`."""

    _betrieb: Betrieb
    _kontext: dict | None = None  # Kontext, den das Formular zuletzt gezeigt hat

    def _aufruf(self, aufruf) -> dict:
        """Serveraufruf; ohne Server oder Netz kommt ein Fehlercode zurueck."""
        if self._betrieb.server is None:
            return {"fehler": "kein_server"}
        try:
            return aufruf(self._betrieb.server)
        except ServerNichtErreichbar as fehler:
            # 429 heisst: zu viele Anfragen (Flutgrenze), nicht "Server weg".
            return {"fehler": fehler.code}

    def _stand(self):
        """Stand der Hilfesitzungen und Tickets aus der Live-Verbindung (oder None)."""
        return self._betrieb.live.stand if self._betrieb.live else None

    # ------------------------------------------------------------ Tickets

    @fehler_abfangen
    def hilfe_kontext(self) -> dict:
        """Was ein neues Ticket mitschicken wuerde: Version, letzte Seiten, Ampel der Einrichtung
        mit den Codes roter und gelber Punkte (nie Werte), Bereiche fuer "Wo hakt es?".
        Abgeschickt wird genau der Stand beim Oeffnen der Seite.
        """
        cfg = konfig_datei("app.json")["hilfe"]
        stand = self._stand()
        besuche = [
            b for b in (stand.verweilen() if stand else []) if b[0] not in cfg["besuche_ohne"]
        ]
        seiten: list[str] = []
        dauer: dict[str, float] = {}
        for seite, sekunden in reversed(besuche):
            if seite not in seiten:
                seiten.append(seite)
            dauer[seite] = dauer.get(seite, 0.0) + sekunden
        laengste = max(dauer, key=dauer.get) if dauer else None
        einrichtung = self._betrieb.einrichtung or {}
        punkte = einrichtung.get("punkte") or []
        codes = [p.get("code") for p in punkte if p.get("stufe") in ("rot", "gelb")]
        self._kontext = {
            "version": VERSION,
            "seiten": seiten[: cfg["letzte_seiten"]],
            "ampel": einrichtung.get("ampel"),
            "codes": [c for c in codes if isinstance(c, str)][: cfg["codes_max"]],
        }
        vorschlag = cfg["bereich_je_seite"].get(laengste, cfg["bereiche"][-1])
        return {**self._kontext, "bereiche": cfg["bereiche"], "bereich": vorschlag}

    @fehler_abfangen
    def ticket_anlegen(
        self, text: str, live: bool, technik: bool, bereich: str | None = None
    ) -> dict:
        """Neues Ticket; `technik` (Haken, von Haus aus aus) schickt Version, letzte Seiten und die
        Einrichtung mit, `bereich` ist die Antwort auf "Wo hakt es?" (aus `hilfe.bereiche`)."""
        cfg = konfig_datei("app.json")["hilfe"]
        sauber = _text(text, cfg["text_max"])
        if sauber is None or not isinstance(live, bool) or not isinstance(technik, bool):
            return {"fehler": "ungueltig"}
        if bereich is not None and bereich not in cfg["bereiche"]:
            return {"fehler": "ungueltig"}
        if gw2_schluessel_drin(sauber):
            return {"fehler": "gw2_schluessel"}
        alles = self._kontext or self.hilfe_kontext()
        kontext = {k: w for k, w in alles.items() if technik and w}
        if "seiten" in kontext and seiten_pruefen(kontext["seiten"]) is None:
            del kontext["seiten"]
        if bereich is not None:
            kontext["bereich"] = bereich
        return self._aufruf(lambda s: s.ticket_anlegen(sauber, live, kontext))

    @fehler_abfangen
    def frage_an_leads(self, text: str) -> dict:
        """Frage an die Raid-Leads der aktiven Gilde: nur Text, kein Kontext und keine Live-Hilfe;
        ein GW2-Schluessel im Text geht nie hinaus.
        """
        sauber = _text(text, konfig_datei("app.json")["hilfe"]["text_max"])
        if sauber is None:
            return {"fehler": "ungueltig"}
        if gw2_schluessel_drin(sauber):
            return {"fehler": "gw2_schluessel"}
        return self._aufruf(lambda s: s.frage_an_leads(sauber))

    @fehler_abfangen
    def tickets(self, alle: bool = False) -> dict:
        """Eigene Tickets oder (Raid-Lead und Admin) alle; setzt den Zaehler ungelesener neu."""
        if not isinstance(alle, bool):
            return {"fehler": "ungueltig"}
        antwort = self._aufruf(lambda s: s.tickets(alle))
        stand = self._stand()
        if "tickets" in antwort and stand is not None:
            stand.zaehler_setzen(
                "team" if alle else "eigen", sum(t.get("ungelesen", 0) for t in antwort["tickets"])
            )
        return antwort

    @fehler_abfangen
    def ticket(self, ticket_id: int) -> dict:
        """Ein Ticket mit Verlauf."""
        nummer = _nummer(ticket_id)
        if nummer is None:
            return {"fehler": "ungueltig"}
        return self._aufruf(lambda s: s.ticket(nummer))

    @fehler_abfangen
    def ticket_antworten(self, ticket_id: int, text: str) -> dict:
        """Weitere Nachricht im Ticket (Mitglied oder Team)."""
        nummer = _nummer(ticket_id)
        sauber = _text(text, konfig_datei("app.json")["hilfe"]["text_max"])
        if nummer is None or sauber is None:
            return {"fehler": "ungueltig"}
        if gw2_schluessel_drin(sauber):
            return {"fehler": "gw2_schluessel"}
        return self._aufruf(lambda s: s.ticket_nachricht(nummer, sauber))

    @fehler_abfangen
    def ticket_status(self, ticket_id: int, status: str) -> dict:
        """Status setzen: offen, in Arbeit, erledigt (nur Raid-Lead und Admin, Server prueft)."""
        nummer = _nummer(ticket_id)
        if nummer is None or status not in TICKET_STATUS:
            return {"fehler": "ungueltig"}
        return self._aufruf(lambda s: s.ticket_status(nummer, status))

    @fehler_abfangen
    def beitrag_melden(self, ticket_id: int, nachricht_id: int, grund: str, text: str) -> dict:
        """Meldet eine Frage an die Raid-Leads oder eine Antwort darauf: Grund aus fester Auswahl,
        freiwilliger Text. Antwort `{ok, nur_betreiber}` oder `{fehler}`; ob melden erlaubt ist,
        entscheidet der Server.
        """
        regeln = lead_plan.regeln()
        ticket, nachricht = _nummer(ticket_id), _nummer(nachricht_id)
        if ticket is None or nachricht is None or grund not in ("name", "beleidigend", "anderes"):
            return {"fehler": "ungueltig"}
        if not isinstance(text, str):
            return {"fehler": "ungueltig"}
        meldung = {"grund": grund, "text": text.strip()[: regeln["meldung_text_max"]]}
        antwort = self._aufruf(lambda s: s.beitrag_melden(ticket, nachricht, meldung))
        if not isinstance(antwort.get("nr"), int):
            return {"fehler": str(antwort.get("fehler") or "unbekannt")[:40]}
        return {"ok": True, "nur_betreiber": antwort.get("nur_betreiber") is True}

    # ------------------------------------------------------------ Hilfesitzung

    @fehler_abfangen
    def hilfe_anbieten(self, mitglied_id: int) -> dict:
        """Admin bietet einem Mitglied Hilfe an (Leitstand-Karte, Ticket)."""
        nummer = _nummer(mitglied_id)
        if nummer is None:
            return {"fehler": "ungueltig"}
        return self._aufruf(lambda s: s.hilfe_anbieten(nummer))

    @fehler_abfangen
    def hilfe_zusagen(self, sitzung_id: int) -> dict:
        """Annehmen (Mitglied) oder Beitreten (Admin). Die Textversion, die das Mitglied vor dem Ja
        sieht, setzt Python, nie die Oberflaeche.
        """
        nummer = _nummer(sitzung_id)
        if nummer is None:
            return {"fehler": "ungueltig"}
        ja = {"text_version": textversionen()["hilfesitzung"]}
        return self._aufruf(lambda s: s.hilfe_aktion(nummer, "zusagen", ja))

    @fehler_abfangen
    def hilfe_beenden(self, sitzung_id: int) -> dict:
        """Beenden, Ablehnen ("Nein danke") oder Zurueckziehen."""
        nummer = _nummer(sitzung_id)
        if nummer is None:
            return {"fehler": "ungueltig"}
        return self._aufruf(lambda s: s.hilfe_aktion(nummer, "beenden"))

    @fehler_abfangen
    def hilfe_hinweis(self, sitzung_id: int, art: str, wert: str) -> dict:
        """Admin: Element hervorheben (`ziel`) oder kurze Nachricht (`text`) an das Mitglied."""
        nummer = _nummer(sitzung_id)
        if nummer is None or not isinstance(wert, str):
            return {"fehler": "ungueltig"}
        if gw2_schluessel_drin(wert):
            return {"fehler": "gw2_schluessel"}
        if art == "hervorheben" and ZIEL_MUSTER.fullmatch(wert):
            hinweis = {"art": art, "ziel": wert}
        elif art == "nachricht" and _text(wert, konfig_datei("app.json")["hilfe"]["hinweis_max"]):
            hinweis = {"art": art, "text": wert}
        else:
            return {"fehler": "ungueltig"}
        return self._aufruf(lambda s: s.hilfe_hinweis(nummer, hinweis))

    @fehler_abfangen
    def admin_hilfe_ansicht(self, mitglied_id: int, stand: int | None = None) -> dict | None:
        """Letzte Ansicht des Mitglieds in meiner Sitzung; None, wenn seit `stand` unveraendert."""
        nummer = _nummer(mitglied_id)
        if nummer is None or (stand is not None and _nummer(stand) is None):
            return {"fehler": "ungueltig"}
        stand_jetzt = self._stand()
        ansicht = stand_jetzt.spiegel(nummer, stand) if stand_jetzt else None
        if ansicht is None:
            return None
        sauber = {k: ansicht.get(k) for k in ("mitglied_id", "reiter", "titel", "stand")}
        inhalt = spiegel_inhalt(ansicht.get("inhalt"))
        if not inhalt:
            return sauber
        # Bei diesen Seiten zeigt der Admin nur "liest gerade ..." aus seiner eigenen de.json.
        nur_ort = inhalt["seite"] in konfig_datei("app.json")["hilfe"]["spiegel_nur_ort"]
        return {**sauber, "inhalt": inhalt, "nur_ort": nur_ort}

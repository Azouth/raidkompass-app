"""Bruecke fuer Meldungen. Der Betreiber sieht die Meldungen aller Gilden mit Namen, die
Gildenleitung die ihrer Gilde ohne Namen; der Server entscheidet und prueft jede Aktion erneut.
Gemeldete Zeichnungen sind fremde JSON-Eingabe: Python liest sie streng und prueft jeden Strich,
die Seite bekommt nur `vorschau` oder None.
"""

from __future__ import annotations

from kern.ui.api_basis import fehler_abfangen

from raidkompass import lead_plan, lead_plan_meldung
from raidkompass.app.api_guides import boss_namen
from raidkompass.app.api_mitschau import eintrag_name, schritt_lage
from raidkompass.app.server_verbindung import ServerNichtErreichbar

GRUND_MAX = 200
NACHRICHT_MAX = 400
AKTIONEN = {
    "entscheiden": {"entscheidung": ("entfernen", "ablehnen"), "grund": GRUND_MAX},
    "nachricht": {"text": NACHRICHT_MAX},
    "widerspruch": {},  # nur Betreiber
    "pause": {
        "recht": ("notizen_senden", "mitschauen"),
        "dauer": ("tage", "offen", "aufheben"),
        "grund": GRUND_MAX,
    },
}


def aktion_pruefen(aktion: object, daten: object) -> dict | None:
    """Daten einer Aktion zu einer Meldung: nur bekannte Felder, Auswahl oder Text mit Grenze."""
    regeln = AKTIONEN.get(aktion) if isinstance(aktion, str) else None
    if regeln is None or not isinstance(daten, dict) or not set(daten) <= set(regeln):
        return None
    sauber = {}
    for feld, regel in regeln.items():
        wert = daten.get(feld, "" if isinstance(regel, int) else None)
        if isinstance(regel, tuple):
            if wert not in regel:
                return None
        elif not isinstance(wert, str) or len(wert) > regel:
            return None
        sauber[feld] = wert.strip() if isinstance(wert, str) else wert
    return sauber


def vorschau(kopie: object) -> list[dict] | None:
    """Striche einer gemeldeten Zeichnung als [{art, punkte}] oder None, wenn die Kopie kaputt ist;
    nie eine Ausnahme.
    """
    r = lead_plan.regeln()
    if not isinstance(kopie, str):
        return None
    try:
        groesse = len(kopie.encode("utf8"))
    except UnicodeEncodeError:  # einzelne Ersatzzeichen aus "\ud800" im JSON des Servers
        return None
    if groesse > r["inhalt_max_kb"] * 1024:
        return None
    try:
        liste = lead_plan.json_lesen(kopie)
    except (ValueError, RecursionError):
        return None
    if not isinstance(liste, list) or not 0 < len(liste) <= r["zeichnungen_max"]:
        return None
    striche = [lead_plan_meldung.form_pruefen(z) for z in liste]
    return None if None in striche else striche


# Felder, die eine Karte ausmachen (die Einheit, ueber die der Server entscheidet).
GRUPPE = ("abend_id", "ticket_id", "slug", "modus", "art", "eintrag_id", "kopie")


def _typisiert(m: dict) -> tuple[dict, tuple]:
    """Meldung mit sicheren Feldern und ihr Gruppenschluessel. Kaputte Felder oder fehlende Herkunft
    ergeben eine eigene Karte ohne Vorschau, die nie mit anderen zusammengelegt wird.
    """
    falsch = [k for k in GRUPPE if not (m.get(k) is None or type(m.get(k)) in (str, int))]
    sauber = {**m, **dict.fromkeys(falsch)}
    if not isinstance(sauber.get("ort"), dict):
        sauber["ort"] = {}
    if falsch or (m.get("abend_id") is None and m.get("ticket_id") is None):
        return sauber, ("einzeln", m["id"])
    return sauber, (*(m.get(k) for k in GRUPPE), m.get("status") == "offen")


def gruppieren(meldungen: list[dict]) -> list[dict]:
    """Meldungen zum selben Eintrag in derselben Fassung als eine Karte, genau die Einheit, ueber
    die der Server entscheidet. Eine andere Fassung oder kaputte Felder (`_typisiert`) ergeben
    eine eigene Karte.
    """
    namen = boss_namen()
    gruppen: dict[tuple, dict] = {}
    for m in meldungen:
        if not isinstance(m, dict) or type(m.get("id")) is not int:
            continue
        m, schluessel = _typisiert(m)
        g = gruppen.setdefault(
            schluessel,
            {**m, "boss": namen.get(m.get("slug"), m.get("slug")), "nummern": [], "gruende": []}
            | {"melder": [], "zusaetze": []},
        )
        ort = m["ort"]
        if ort.get("art") == "schritt" and "schritt_titel" not in g:
            g["schritt_titel"] = schritt_lage(m.get("slug"), m.get("modus"), ort.get("id"))["titel"]
        if ort.get("art") == "eintrag" and "eintrag_name" not in g:
            g["eintrag_name"] = eintrag_name(m.get("slug"), ort.get("id"))
        if m.get("art") == "zeichnung" and "vorschau" not in g:
            g["vorschau"] = vorschau(m.get("kopie"))
        g["nummern"].append(m["id"])
        g["gruende"].append(m.get("grund"))
        if isinstance(m.get("melder"), str) and m["melder"]:
            g["melder"].append(m["melder"])
        if isinstance(m.get("text"), str) and m["text"]:
            g["zusaetze"].append(m["text"])
    return list(gruppen.values())


def _ganzzahl(wert: object) -> int | None:
    return wert if isinstance(wert, int) and not isinstance(wert, bool) and wert > 0 else None


class MeldungenApi:
    """Mixin; die nutzende Klasse setzt `_betrieb`."""

    def _ist_betreiber(self) -> bool:
        mitglied = self._betrieb.zugang.stand().get("mitglied") or {}
        return mitglied.get("rolle") == "admin"

    def _server_aufruf(self, aufruf) -> dict:
        """Ruft den Server; ohne Verbindung oder Netz `{fehler}`."""
        server = self._betrieb.server
        if server is None or not server.token():
            return {"fehler": "anmeldung_noetig"}
        try:
            return aufruf(server)
        except ServerNichtErreichbar as fehler:
            return {"fehler": fehler.code}

    @fehler_abfangen
    def meldungen(self) -> dict:
        """Meldungen, die dieses Konto bearbeiten darf: {betreiber, meldungen} oder {fehler}."""
        betreiber = self._ist_betreiber()
        antwort = self._server_aufruf(lambda s: s.meldungen(betreiber))
        if "fehler" in antwort:
            return antwort
        roh = antwort.get("meldungen")
        return {
            "betreiber": betreiber,
            "meldungen": gruppieren(roh if isinstance(roh, list) else []),
        }

    @fehler_abfangen
    def meldung_aktion(self, nr: int, aktion: str, daten: dict) -> dict:
        """Notiz entfernen oder Meldung ablehnen (`entscheiden`), `nachricht` an den Lead, `pause`
        (Recht des Leads) oder `widerspruch` (nur Betreiber); mit Grund, wo er Pflicht ist.
        """
        nummer = _ganzzahl(nr)
        sauber = aktion_pruefen(aktion, daten)
        if nummer is None or sauber is None:
            return {"fehler": "ungueltig"}
        betreiber = self._ist_betreiber()
        return self._server_aufruf(
            lambda s: s.meldung_bearbeiten(nummer, aktion, sauber, betreiber)
        )

    @fehler_abfangen
    def meine_meldungen(self) -> dict:
        """Eigene Meldungen mit ihrem Ergebnis und dem Namen des Bosses (Mein Konto)."""
        antwort = self._server_aufruf(lambda s: s.eigene_meldungen())
        roh = antwort.get("meldungen")
        if "fehler" in antwort or not isinstance(roh, list):
            return antwort
        namen = boss_namen()
        liste = [
            {**m, "boss": namen.get(m.get("slug"), m.get("slug"))}
            for m in roh
            if isinstance(m, dict)
        ]
        return {"meldungen": liste}

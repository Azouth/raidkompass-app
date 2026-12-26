"""Zugang der App: darf sie laufen, welches Overlay zeigt sie sonst? `Zugang` fragt `/v1/hello` nur,
wenn es faellig ist, und sperrt nur die Oberflaeche; alles Schuetzenswerte prueft der Server. Ist
der Server weg, laeuft die App ab dem letzten Kontakt `kulanz_stunden` weiter, gemessen an der
PC-Uhr; eine zurueckgestellte Uhr beendet die Kulanz.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from raidkompass import einstellungen
from raidkompass.app.leitstand import zeit
from raidkompass.app.server_verbindung import ServerNichtErreichbar, ServerVerbindung
from raidkompass.konfig import konfig_datei

SERVER_STATUS = ("update_pflicht", "login", "gesperrt", "wartet", "ok")
FREI = ("ok", "offline")
# Warum der Server eine neue Anmeldung verlangt: Discord-Bestaetigung abgelaufen oder eine neu
# freigeschaltete Gilde, in der das Konto Verwalter wird. Unbekannte Werte zeigen den Standardtext.
LOGIN_GRUENDE = ("discord_pruefen", "verwalter")
GILDEN_ROLLEN = ("mitglied", "raidlead", "verwalter")
LEAD_IN_GILDE = ("raidlead", "verwalter")
# Wer sperrt: der Betreiber das Konto oder die Gilde die Mitgliedschaft.
SPERRE_ARTEN = ("konto", "gilde")
# Einstellung: ein empfangener Stopp des arcdps-Abschalters.
ARCDPS_STOPP = "arcdps_stopp"


def ganz(wert: object, minimum: int = 1) -> bool:
    """Ganze Zahl ab `minimum`, aber kein Wahrheitswert."""
    return isinstance(wert, int) and not isinstance(wert, bool) and wert >= minimum


def _ganzzahl(wert: object) -> bool:
    """Positive ganze Zahl, aber kein Wahrheitswert."""
    return ganz(wert)


def pausen_lesen(roh: object) -> dict:
    """Pausierte Rechte aus `/v1/hello`: Recht -> {bis, grund} als kurze Texte."""
    if not isinstance(roh, dict):
        return {}
    sauber = {}
    for recht, p in list(roh.items())[:20]:
        if isinstance(recht, str) and len(recht) <= 40 and isinstance(p, dict):
            bis, grund = p.get("bis"), p.get("grund")
            sauber[recht] = {
                "bis": bis[:20] if isinstance(bis, str) else None,
                "grund": grund[:200] if isinstance(grund, str) else "",
            }
    return sauber


def sperre_lesen(roh: object) -> dict:
    """Sperre aus `/v1/hello` oder `auth/poll` fuer das Sperrfenster: `art` konto oder gilde (None:
    nicht genannt), `grund` und `bis` (ggf. None), `kontakt` fuer den Widerspruch.
    """
    roh = roh if isinstance(roh, dict) else {}
    grund, bis = roh.get("grund"), zeit(roh.get("bis"))
    return {
        "art": roh.get("art") if roh.get("art") in SPERRE_ARTEN else None,
        "grund": (grund.strip()[:200] or None) if isinstance(grund, str) else None,
        "bis": bis.isoformat() if bis else None,
        "kontakt": konfig_datei("app.json")["datenschutz"]["email"],
    }


def gilden_lesen(roh: object, anzahl_max: int, name_max: int) -> list[dict] | None:
    """Gilden aus `/v1/hello` (`mitglied.gilden`): Nummer, Name, Rolle, offene Regeln, pausierte
    Rechte und die Namen der Verwalter (alte Server: leer). None: der Server kennt keine
    Gildenwahl. Unbrauchbare Eintraege fallen weg.
    """
    if not isinstance(roh, list):
        return None
    gilden = []
    for g in roh[:anzahl_max]:
        if not isinstance(g, dict) or not _ganzzahl(g.get("id")):
            continue
        if g.get("rolle") not in GILDEN_ROLLEN or not isinstance(g.get("name"), str):
            continue
        gilden.append(
            {
                "id": g["id"],
                "name": g["name"][:name_max],
                "rolle": g["rolle"],
                "regeln_offen": g.get("regeln_offen") is True,
                "vereinbarung_neu": g.get("vereinbarung_neu") is True,
                "pausen": pausen_lesen(g.get("pausen")),
                "s3": g.get("s3") is True,
                "vereinbarung_fehlt": g.get("vereinbarung_fehlt") is True,
                "verwalter": [
                    n[:name_max]
                    for n in (g.get("verwalter") or [])[:anzahl_max]
                    if isinstance(n, str)
                ]
                if isinstance(g.get("verwalter"), list)
                else [],
            }
        )
    return gilden


def angebote_lesen(roh: object, anzahl_max: int, name_max: int) -> list[dict]:
    """Angebote aus `/v1/hello` (`mitglied.angebote`): Nummer, Name, Status (offen oder nein).
    Unbrauchbare Eintraege fallen weg; ein alter Server schickt keine (leere Liste)."""
    if not isinstance(roh, list):
        return []
    return [
        {"id": a["id"], "name": a["name"][:name_max], "status": a["status"]}
        for a in roh[:anzahl_max]
        if isinstance(a, dict)
        and _ganzzahl(a.get("id"))
        and isinstance(a.get("name"), str)
        and a.get("status") in ("offen", "nein")
    ]


def aktive_gilde(gilden: list[dict], gemerkt: object, standard: object) -> int | None:
    """Die gemerkte Wahl, wenn es sie noch gibt; sonst die Standardgilde, sonst die erste."""
    nummern = [g["id"] for g in gilden]
    for wunsch in (gemerkt, standard):
        if wunsch in nummern and _ganzzahl(wunsch):
            return wunsch
    return nummern[0] if nummern else None


def rolle_in_app(rolle_server: object, gilden: list[dict] | None, aktiv: int | None) -> object:
    """Rolle fuer Menue und Lead-Funktionen: Betreiber bleibt `admin`; mit Gildenwahl zaehlt die
    Rolle in der aktiven Gilde, bei altem Server die des Servers.
    """
    if rolle_server == "admin" or not gilden:
        return rolle_server
    rolle = next((g["rolle"] for g in gilden if g["id"] == aktiv), None)
    return "raidlead" if rolle in LEAD_IN_GILDE else "anfaenger"


def entscheiden(
    hello: dict | None,
    letzter_kontakt: datetime | None,
    jetzt: datetime,
    kulanz_stunden: float,
    uhr_toleranz_min: float,
) -> dict:
    """Zustand aus der hello-Antwort (None = Server nicht erreichbar) und dem letzten Kontakt.
    Rueckgabe: `zugang`, `offline_bis` (nur bei offline) und `grund` (nur bei keine_verbindung:
    `nie`, `uhr` oder `kulanz_vorbei`).
    """
    if hello is not None:
        status = hello.get("status")
        return {
            "zugang": status if status in SERVER_STATUS else "keine_verbindung",
            "offline_bis": None,
            "grund": None if status in SERVER_STATUS else "unbekannt",
        }
    if letzter_kontakt is None:
        grund = "nie"
    elif jetzt < letzter_kontakt - timedelta(minutes=uhr_toleranz_min):
        grund = "uhr"
    elif jetzt < letzter_kontakt + timedelta(hours=kulanz_stunden):
        bis = letzter_kontakt + timedelta(hours=kulanz_stunden)
        return {"zugang": "offline", "offline_bis": bis, "grund": None}
    else:
        grund = "kulanz_vorbei"
    return {"zugang": "keine_verbindung", "offline_bis": None, "grund": grund}


def _jetzt() -> datetime:
    """Aktuelle Zeit in UTC."""
    return datetime.now(UTC)


class Zugang:
    """Letzter Zugangsstand; ohne Server (Entwicklung, bis Schritt 21) gilt immer `ok`."""

    def __init__(
        self,
        server: ServerVerbindung | None,
        daten_ordner: Path,
        jetzt: Callable[[], datetime] = _jetzt,
        uhr: Callable[[], float] = time.monotonic,
        bei_gilde: Callable[[], None] | None = None,
    ):
        self._server = server
        self._ordner = daten_ordner
        self._jetzt = jetzt
        self._uhr = uhr
        self._bei_gilde = bei_gilde
        # Gilden und Rolle aus dem letzten hello (fuer die Wahl ohne neue Nachfrage).
        self._gilden: list[dict] | None = None
        self._rolle_server: object = None
        self._cfg = konfig_datei("app.json")["zugang"]
        self._sperre = threading.Lock()
        self._geprueft: float | None = None
        self._markiert = True
        self._fehlgeschlagen = False
        self._stand = {
            "zugang": "pruefen",
            "mitglied": None,
            "offline_bis": None,
            "grund": None,
            "kulanz_stunden": None,
        }
        self.arcdps_aktuell: str | None = None
        # Abschalter des Servers fuer "Fuer mich einrichten": ein empfangener Stopp gilt ueber
        # Neustarts, bis ein hello ausdruecklich erlaubt. Ohne je empfangenen Stopp bleibt es
        # erlaubt, auch ohne Server (bewusst).
        self.arcdps_einrichten = einstellungen.laden(daten_ordner).get(ARCDPS_STOPP) is not True

    def _arcdps_schalter(self, wert: object) -> None:
        """Uebernimmt den Abschalter aus hello: nur ein ausdrueckliches true oder false aendert ihn,
        ein fehlendes Feld laesst den letzten Stand.
        """
        if not isinstance(wert, bool):
            return
        self.arcdps_einrichten = wert
        einstellungen.setzen(self._ordner, ARCDPS_STOPP, not wert)

    def arcdps_frisch(self) -> bool:
        """Abschalter vor einem Download oder einer Installation. Ist die letzte Nachfrage aelter
        als `arcdps_frisch_s`, fragt es neu, damit ein Stopp nicht erst mit dem naechsten Takt
        ankommt; ohne Server gilt der letzte Stand.
        """
        with self._sperre:
            geprueft = self._geprueft
        if geprueft is None or self._uhr() - geprueft >= self._cfg["arcdps_frisch_s"]:
            self.pruefen(erzwingen=True)
        return self.arcdps_einrichten

    def stand(self) -> dict:
        """Der zuletzt ermittelte Stand (ohne Netzzugriff)."""
        return dict(self._stand)

    # ------------------------------------------------------------ Gildenwahl

    def _mitglied_stand(self, mitglied: dict) -> dict:
        """Das Mitglied fuer Oberflaeche und Lead-Pruefung, mit Gilden und Rolle der aktiven und
        dem Stand ohne Gilde (`ohne_gilde`, `angebote`, `wartet`)."""
        aktiv = self._server.gilde if self._server is not None else None
        anzahl, laenge = self._cfg["gilden_max"], self._cfg["gilde_name_max"]
        return {
            "id": mitglied.get("id"),
            "name": mitglied.get("name"),
            "rolle": rolle_in_app(self._rolle_server, self._gilden, aktiv),
            "ticket_team": mitglied.get("ticket_team") is True,
            "lead_fragen": mitglied.get("lead_fragen") is True,
            "gilden_an": mitglied.get("gilden_an") is True,
            "bedingungen_offen": mitglied.get("bedingungen_offen") is True,
            "freiwillig_neu": mitglied.get("freiwillig_neu") is True,
            "gilden": list(self._gilden or []),
            "gilde": aktiv,
            "ohne_gilde": mitglied.get("ohne_gilde") is True,
            "angebote": angebote_lesen(mitglied.get("angebote"), anzahl, laenge),
            "wartet": mitglied.get("wartet") is True,
            "glocke": glocke if ganz(glocke := mitglied.get("glocke"), 0) else 0,
            "pausen": pausen_lesen(mitglied.get("pausen")),
        }

    def _gilden_uebernehmen(self, mitglied: object, gemerkt: object) -> None:
        """Gilden und Rolle aus einem hello; bestimmt die aktive Gilde und meldet einen Wechsel."""
        mitglied = mitglied if isinstance(mitglied, dict) else {}
        self._rolle_server = mitglied.get("rolle")
        cfg = self._cfg
        self._gilden = gilden_lesen(
            mitglied.get("gilden"), cfg["gilden_max"], cfg["gilde_name_max"]
        )
        neu = aktive_gilde(self._gilden or [], gemerkt, mitglied.get("gilde_standard"))
        self._aktiv_setzen(neu)

    def _aktiv_setzen(self, neu: int | None) -> None:
        """Setzt die Gilde fuer `X-Gilde`; ein Wechsel (nicht das erste Setzen) geht an
        `bei_gilde`."""
        alt = self._server.gilde
        self._server.gilde = neu
        if alt is not None and alt != neu and self._bei_gilde is not None:
            self._bei_gilde()

    def gilde_waehlen(self, gilde_id: object) -> bool:
        """Waehlt eine der Gilden aus dem letzten hello und merkt sie; False, wenn es sie nicht
        (mehr) gibt."""
        with self._sperre:
            if self._server is None or not _ganzzahl(gilde_id):
                return False
            if gilde_id not in [g["id"] for g in self._gilden or []]:
                return False
            einstellungen.setzen(self._ordner, "gilde", gilde_id)
            self._aktiv_setzen(gilde_id)
            if self._stand.get("mitglied"):
                self._stand = {
                    **self._stand,
                    "mitglied": self._mitglied_stand(self._stand["mitglied"]),
                }
            return True

    def gilde_vergessen(self) -> None:
        """Abmelden: Wahl und Gilden vergessen."""
        with self._sperre:
            einstellungen.setzen(self._ordner, "gilde", None)
            self._gilden, self._rolle_server = None, None
            if self._server is not None:
                self._server.gilde = None

    def frei(self) -> bool:
        """Darf die App arbeiten (Import, Live)?"""
        return self._stand["zugang"] in FREI

    def markieren(self) -> None:
        """Beim naechsten `pruefen` sofort fragen (Live meldet `zugang` oder einen 44xx-Code)."""
        self._markiert = True

    def _faellig(self) -> bool:
        """Frist abgelaufen: die des aktuellen Zustands, nach einem Abbruch die Fehlerfrist."""
        if self._markiert or self._geprueft is None:
            return True
        if self._fehlgeschlagen:
            frist = self._cfg["fehler_wiederholen_s"]
        else:
            frist = self._cfg["pruefen_s"][self._stand["zugang"]]
        return self._uhr() - self._geprueft >= frist

    def pruefen(self, erzwingen: bool = False) -> dict:
        """Fragt den Server, wenn faellig (oder `erzwingen`), und gibt den Stand zurueck. Bricht das
        Ermitteln ab, bleibt der alte Stand, die Ausnahme geht weiter (Protokoll) und die
        naechste Pruefung ist nach `fehler_wiederholen_s` faellig.
        """
        with self._sperre:
            if erzwingen or self._faellig():
                self._markiert = False
                self._geprueft = self._uhr()
                try:
                    self._stand = self._ermitteln()
                except Exception:
                    self._fehlgeschlagen = True
                    raise
                self._fehlgeschlagen = False
            return dict(self._stand)

    def _ermitteln(self) -> dict:
        """Ein Gespraech mit dem Server und die Entscheidung daraus."""
        if self._server is None:
            return {
                "zugang": "ok",
                "mitglied": None,
                "offline_bis": None,
                "grund": None,
                "kulanz_stunden": None,
            }
        try:
            hello = self._server.hello()
        except ServerNichtErreichbar:
            hello = None
        jetzt = self._jetzt()
        gespeichert = einstellungen.laden(self._ordner)
        letzter = gespeichert.get("letzter_kontakt")
        # Unlesbarer Wert (von Hand geaendert, halb geschrieben) zaehlt wie "nie"; sonst brach jede
        # Zugangspruefung ab, auch mit erreichbarem Server.
        letzter = zeit(letzter)
        # Die Kulanz legt der Server fest; gemerkt wird sie, damit sie auch ohne Server gilt.
        kulanz = (hello or {}).get("kulanz_stunden")
        if not isinstance(kulanz, int | float) or isinstance(kulanz, bool) or kulanz < 0:
            kulanz = gespeichert.get("kulanz_stunden") or self._cfg["kulanz_stunden"]
        ergebnis = entscheiden(hello, letzter, jetzt, kulanz, self._cfg["uhr_toleranz_min"])
        if ergebnis["zugang"] == "ok":
            einstellungen.setzen(self._ordner, "letzter_kontakt", jetzt.isoformat())
            einstellungen.setzen(self._ordner, "kulanz_stunden", kulanz)
        if hello is not None:
            self.arcdps_aktuell = hello.get("arcdps_aktuell")
            self._arcdps_schalter(hello.get("arcdps_einrichten"))
        mitglied = (hello or {}).get("mitglied") or self._stand.get("mitglied")
        if hello is not None:
            self._gilden_uebernehmen(hello.get("mitglied"), gespeichert.get("gilde"))
        bis = ergebnis["offline_bis"]
        return {
            "zugang": ergebnis["zugang"],
            # Die eigene Nummer braucht die Hilfesitzung: welche Meldung betrifft mich als Mitglied?
            # `ticket_team` fehlt bei einem Server vor dieser Version: dann keine Ticket-Verwaltung.
            "mitglied": self._mitglied_stand(mitglied)
            if mitglied and ergebnis["zugang"] in ("ok", "offline", "wartet")
            else None,
            "offline_bis": bis.isoformat() if bis else None,
            "grund": ergebnis["grund"],
            "login_grund": (hello or {}).get("login_grund")
            if ergebnis["zugang"] == "login" and (hello or {}).get("login_grund") in LOGIN_GRUENDE
            else None,
            "kulanz_stunden": kulanz,
            # Fuer das Anmeldefenster: darf man ohne Gilde mitmachen, gibt es "Gilde anmelden"?
            "ohne_gilde_offen": (hello or {}).get("ohne_gilde_offen") is True,
            "gilde_anmelden": (hello or {}).get("gilde_anmelden") is True,
            # Bot-Gateway gestoert: Gildenfunktionen gesperrt, die App laeuft weiter.
            "discord_gestoert": (hello or {}).get("discord_gestoert") is True
            and ergebnis["zugang"] == "ok",
            # Gesperrt: wer, warum, bis wann und an wen ein Widerspruch geht (Sperrfenster).
            "sperre": sperre_lesen((hello or {}).get("sperre"))
            if ergebnis["zugang"] == "gesperrt"
            else None,
        }

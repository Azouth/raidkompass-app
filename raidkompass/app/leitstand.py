"""Regeln des Admin-Leitstands und der Speicher fuer die Karten der Mitglieder. `bewerten` ist eine
reine Funktion (Grenzen in `app.json`, Abschnitt `leitstand`). `Karten` haelt den letzten Stand;
Live-Thread und Oberflaeche greifen getrennt zu, deshalb die Sperre.
"""

from __future__ import annotations

import threading
from datetime import datetime, timedelta

from raidkompass.version import tupel as version

PROBLEME = (
    "hilfe_angefragt",
    "wartet",
    "einrichtung_rot",
    "einrichtung_gelb",
    "fehler",
    "version_alt",
    "kein_log",
)


def zeit(text: str | None) -> datetime | None:
    """Zeit des Servers ("2026-12-11T20:00:00Z") als datetime, sonst None."""
    if not isinstance(text, str) or not text:
        return None
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def statuswort(karte: dict) -> str:
    """gesperrt, wartet, online, untaetig, offline oder keine_angabe.

    `online` None: das Mitglied hat der Betreiber-Anzeige widersprochen. `aktiv` None: keine
    Freigabe der freiwilligen Daten, nur "verbunden" ist bekannt.
    """
    if karte.get("status") in ("gesperrt", "wartet"):
        return karte["status"]
    if karte.get("online") is None:
        return "keine_angabe"
    if karte.get("online"):
        return "untaetig" if karte.get("aktiv") is False else "online"
    return "offline"


def probleme(
    karte: dict,
    jetzt: datetime,
    raidbeginn: datetime | None,
    neueste: tuple[int, ...] | None,
    grenzen: dict,
) -> list[str]:
    """Problem-Codes einer Karte in fester Reihenfolge.

    Probleme entstehen nur aus Daten, die das Mitglied freigegeben hat: fehlt ein Feld, ist es
    unbekannt, nicht "in Ordnung" und nicht "fehlt".
    """
    gefunden = set()
    if karte.get("hilfe") == "angefragt":
        gefunden.add("hilfe_angefragt")
    if karte.get("status") == "wartet":
        gefunden.add("wartet")
    ampel = (karte.get("einrichtung") or {}).get("ampel")
    if ampel in ("rot", "gelb"):
        gefunden.add(f"einrichtung_{ampel}")
    fehler = zeit((karte.get("letzter_fehler") or {}).get("zeit"))
    if fehler and jetzt - fehler <= timedelta(hours=grenzen["fehler_stunden"]):
        gefunden.add("fehler")
    eigene = version(karte.get("version"))
    if eigene and neueste and eigene < neueste:
        gefunden.add("version_alt")
    # "Kein Log" nur mit Kampf-Daten (erkennbar an `aktiv`, das nur bei Stufe freiwillig gesetzt
    # ist): sonst waere "kein Kampf bekannt" ein falscher Alarm.
    if karte.get("online") and karte.get("aktiv") is not None and raidbeginn is not None:
        seit = max(raidbeginn, zeit(karte.get("online_seit")) or raidbeginn)
        kampf = zeit((karte.get("letzter_kampf") or {}).get("zeit"))
        ohne_kampf = kampf is None or kampf < raidbeginn
        if ohne_kampf and jetzt - seit > timedelta(minutes=grenzen["raid_puffer_min"]):
            gefunden.add("kein_log")
    return [p for p in PROBLEME if p in gefunden]


def _rang(eintrag: dict) -> int:
    """Reihenfolge: Hilfe angefragt, wartet, mit Problemen, online, Rest."""
    if "hilfe_angefragt" in eintrag["probleme"]:
        return 0
    if eintrag["statuswort"] == "wartet":
        return 1
    if eintrag["probleme"]:
        return 2
    if eintrag["statuswort"] in ("online", "untaetig"):
        return 3
    return 4


def bewerten(
    karten: list[dict],
    jetzt: datetime,
    raidbeginn: datetime | None,
    eigene_version: str,
    grenzen: dict,
) -> list[dict]:
    """Karten mit `statuswort` und `probleme`, sortiert.

    Neueste Version = hoechste Version aller Mitglieder und dieser App (der Update-Feed ist von
    hier aus nicht bekannt).
    """
    versionen = [v for v in (version(k.get("version")) for k in karten) if v]
    versionen += [v for v in (version(eigene_version),) if v]
    neueste = max(versionen) if versionen else None
    liste = [
        {
            **k,
            "statuswort": statuswort(k),
            "probleme": probleme(k, jetzt, raidbeginn, neueste, grenzen),
        }
        for k in karten
    ]
    return sorted(liste, key=lambda e: (_rang(e), str(e.get("name", "")).lower(), e.get("id", 0)))


class Karten:
    """Zuletzt bekannte Karte je Mitglied; `version` steigt bei jeder Aenderung."""

    def __init__(self) -> None:
        self._sperre = threading.Lock()
        self._karten: dict[int, dict] = {}
        self.version = 0
        self.geladen_um: float | None = None
        # Gilden mit ihrer Art (ohne Bot) und der Frist bis zur Neuanmeldung, aus derselben Antwort;
        # aendern sich nur mit einer Migration, deshalb ohne eigene Version.
        self.gilden: list[dict] = []
        self.ohne_bot_tage: int | None = None

    def alle_setzen(self, karten: list[dict], um: float) -> None:
        """Ersetzt alle Karten (Antwort von `GET /v1/admin/mitglieder`)."""
        with self._sperre:
            self._karten = {k["id"]: k for k in karten if isinstance(k.get("id"), int)}
            self.version += 1
            self.geladen_um = um

    def setzen(self, karte: dict) -> None:
        """Eine neue Karte (Live oder Antwort einer Aenderung); aeltere Staende werden ignoriert."""
        if not isinstance(karte, dict) or not isinstance(karte.get("id"), int):
            return
        with self._sperre:
            alt = self._karten.get(karte["id"])
            if alt is not None and karte.get("stand", 0) < alt.get("stand", 0):
                return
            # Gleicher Inhalt mit neuerem Stand: nichts neu zeichnen, nur den Stand merken.
            gleich = alt is not None and {**alt, "stand": None} == {**karte, "stand": None}
            self._karten[karte["id"]] = karte
            if not gleich:
                self.version += 1

    def veraltet(self) -> None:
        """Die naechste Abfrage laedt die ganze Liste neu; bis dahin bleiben die alten Karten."""
        with self._sperre:
            if self.geladen_um is not None:
                self.geladen_um = 0.0

    def entfernen(self, mitglied_id: int) -> None:
        """Vergisst eine Karte (Mitglied geloescht)."""
        with self._sperre:
            if self._karten.pop(mitglied_id, None) is not None:
                self.version += 1

    def liste(self) -> list[dict]:
        """Kopie aller Karten."""
        with self._sperre:
            return [dict(k) for k in self._karten.values()]

    def leeren(self) -> None:
        """Vergisst alles (Abmelden, Leitstand geschlossen)."""
        with self._sperre:
            self._karten = {}
            self.version += 1
            self.geladen_um = None

"""Was der Server ueber Hilfesitzungen und Tickets meldet, fuer die Oberflaeche. Der Live-Thread
legt hier ab (`aufnehmen`), die Oberflaeche holt es mit dem Puls. Angezeigt wird nur, was der
Server zuletzt gemeldet hat. Alles bleibt im Speicher, nichts geht auf die Platte.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable

from raidkompass.konfig import konfig_datei

OFFEN = ("angefragt", "aktiv")
MELDUNGEN_MAX = 50


class HilfeStand:
    """Thread-sicherer Speicher fuer Sitzungen, Meldungen und Zaehler."""

    def __init__(self, ich_id: Callable[[], int | None], uhr: Callable[[], float] = time.monotonic):
        self._ich_id = ich_id
        self._uhr = uhr
        self._besuche: deque[tuple[str, float]] = deque(
            maxlen=konfig_datei("app.json")["hilfe"]["besuche_max"]
        )
        self._sperre = threading.Lock()
        self._eigen: dict | None = None
        self._team: dict[int, dict] = {}
        self._meldungen: deque[dict] = deque(maxlen=MELDUNGEN_MAX)
        self._ungelesen = {"eigen": 0, "team": 0}
        self._spiegel: dict[int, dict] = {}
        self._spiegel_stand = 0

    # ------------------------------------------------------------ Lesen

    def eigen(self) -> dict | None:
        """Eigene offene Sitzung als Mitglied (angefragt oder aktiv) oder None."""
        return self._eigen

    def aktiv(self) -> bool:
        """Laeuft die eigene Sitzung? Nur dann geht die Ansicht samt Inhalt hinaus."""
        return bool(self._eigen) and self._eigen.get("status") == "aktiv"

    def puls(self) -> dict:
        """Stand fuer den Puls; Meldungen werden dabei abgeholt (genau einmal)."""
        with self._sperre:
            meldungen = list(self._meldungen)
            self._meldungen.clear()
            return {
                "eigen": self._eigen,
                "team": sorted(self._team.values(), key=lambda s: s["id"]),
                "meldungen": meldungen,
                "ungelesen": dict(self._ungelesen),
            }

    def spiegel(self, mitglied_id: int, stand: int | None) -> dict | None:
        """Letzte Ansicht des Mitglieds in meiner Sitzung; None, wenn seit `stand` gleich."""
        with self._sperre:
            ansicht = self._spiegel.get(mitglied_id)
        if ansicht is None or ansicht["stand"] == stand:
            return None
        return ansicht

    def verweilen(self) -> list[tuple[str, float]]:
        """Zuletzt besuchte Seiten, aelteste zuerst, je mit Verweildauer in Sekunden."""
        with self._sperre:
            besuche = list(self._besuche)
        if not besuche:
            return []
        enden = [start for _, start in besuche[1:]] + [self._uhr()]
        return [(seite, ende - start) for (seite, start), ende in zip(besuche, enden, strict=True)]

    # ------------------------------------------------------------ Schreiben

    def besuch(self, seite: str) -> None:
        """Seite gezeigt; ein erneutes Zeichnen derselben Seite zaehlt zum laufenden Besuch."""
        with self._sperre:
            if not self._besuche or self._besuche[-1][0] != seite:
                self._besuche.append((seite, self._uhr()))

    def zaehler_setzen(self, seite: str, anzahl: int) -> None:
        """Ungelesene Nachrichten nach dem Laden der Ticketliste (der Server zaehlt genau)."""
        with self._sperre:
            self._ungelesen[seite] = max(0, int(anzahl))

    def willkommen(self, nachricht: dict) -> None:
        """Stand nach jedem Aufbau der Verbindung; ersetzt alles Bisherige."""
        with self._sperre:
            self._eigen = self._nur_offen(nachricht.get("hilfe"))
            self._team = {
                s["id"]: s for s in nachricht.get("hilfe_team") or [] if isinstance(s, dict)
            }
            self._ungelesen["eigen"] = int(nachricht.get("tickets_ungelesen") or 0)

    def aufnehmen(self, art: str, wert: dict) -> bool:
        """Nachricht des Servers; True, wenn die eigene Sitzung an- oder abgeschaltet wurde."""
        with self._sperre:
            if art == "hilfe":
                return self._hilfe(wert)
            if art == "hinweis":
                felder = {k: wert.get(k) for k in ("id", "ziel", "text")}
                self._meldungen.append({"art": "hinweis", "was": wert.get("art"), **felder})
            elif art == "ticket":
                self._ticket(wert)
            elif art == "hilfe_ansicht":
                self._spiegel_stand += 1
                self._spiegel[wert.get("mitglied_id")] = {**wert, "stand": self._spiegel_stand}
        return False

    def getrennt(self) -> None:
        """Live-Verbindung weg: Sitzungen und Anfragen sind unbekannt, also nicht zeigen (sonst
        bliebe ein wirkungsloser Knopf stehen). Meldungen und ungelesene Antworten bleiben.
        """
        with self._sperre:
            self._eigen, self._team = None, {}
            self._spiegel.clear()

    def leeren(self) -> None:
        """Abgemeldet: nichts aus der alten Sitzung bleibt sichtbar."""
        with self._sperre:
            self._eigen, self._team = None, {}
            self._meldungen.clear()
            self._ungelesen = {"eigen": 0, "team": 0}
            self._spiegel.clear()
            self._besuche.clear()

    # ------------------------------------------------------------ intern

    @staticmethod
    def _nur_offen(sitzung: object) -> dict | None:
        """Nur angefragte und aktive Sitzungen zaehlen."""
        if isinstance(sitzung, dict) and sitzung.get("status") in OFFEN:
            return sitzung
        return None

    def _hilfe(self, s: dict) -> bool:
        """Neuer Stand einer Sitzung: eigene oder die eines Mitglieds, dem ich (Admin) helfe."""
        ich = self._ich_id()
        war_aktiv = bool(self._eigen) and self._eigen.get("status") == "aktiv"
        if s.get("mitglied_id") == ich:
            self._eigen = self._nur_offen(s)
            if s.get("status") == "beendet":
                self._meldungen.append({"art": "hilfe_beendet", "grund": s.get("grund")})
        else:
            fuer_mich = s.get("admin_id") in (ich, None)
            if fuer_mich and s.get("status") in OFFEN:
                self._team[s["id"]] = s
            else:
                self._team.pop(s.get("id"), None)
                self._spiegel.pop(s.get("mitglied_id"), None)
        jetzt_aktiv = bool(self._eigen) and self._eigen.get("status") == "aktiv"
        return war_aktiv != jetzt_aktiv

    def _ticket(self, t: dict) -> None:
        """Ticket-Meldung: Antworten zaehlen beim Besitzer, neue Beitraege beim Team."""
        art = t.get("art")
        if t.get("seite") == "mitglied":
            if art == "antwort":
                self._ungelesen["eigen"] += 1
            self._meldungen.append({"art": f"ticket_{art}", "id": t.get("id")})
        elif t.get("seite") == "team" and art in ("neu", "nachricht", "live_abgelaufen"):
            if art != "live_abgelaufen":
                self._ungelesen["team"] += 1
            self._meldungen.append(
                {"art": f"ticket_{art}", "id": t.get("id"), "name": t.get("name")}
            )

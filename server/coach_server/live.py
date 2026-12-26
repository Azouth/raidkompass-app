"""Live-Zustand im Arbeitsspeicher: Verbindungen, online und aktiv, Nachrichten an Admins.

Nach einem Neustart melden die Apps sich neu. Gesichert werden nur `zuletzt_online` und
`zuletzt_aktiv`, nur mit Stufe `freiwillig`. Ein Worker auf der Ereignisschleife, daher keine
Sperren. Pushes lesen Konto, Mitgliedschaft und Rolle erst unmittelbar vor dem Versand, damit ein
Entzug sofort wirkt.
"""

from __future__ import annotations

import json
from collections import deque
from collections.abc import Callable
from datetime import datetime
from sqlite3 import Connection

from coach_server import gilden, mitschauen
from coach_server.anmeldung import Mitglied, mitglied_aus
from coach_server.dienste import Dienste
from coach_server.entscheidungen import stufen
from coach_server.konto import zusammenfassung
from coach_server.uhr import zeit_text

_ZEIT_SPALTEN = {
    "zuletzt_online": "UPDATE mitglieder SET zuletzt_online = ? WHERE id = ?",
    "zuletzt_aktiv": "UPDATE mitglieder SET zuletzt_aktiv = ? WHERE id = ?",
}


class Verbindung:
    """Eine offene WebSocket-Verbindung einer App."""

    def __init__(self, ws, mitglied: Mitglied, version: str, gilde_id: int | None = None):
        self.ws = ws
        # Gilde aus `X-Gilde` beim Verbinden (None: Standardgilde); sie waehlt nur, welche
        # Gildendaten die Verbindung bekommt, die Rechte prueft jeder Versand neu.
        self.gilde_id = gilde_id
        self.mitglied_id = mitglied.id
        self.token_hash = mitglied.token_hash
        self.betreiber = mitglied.betreiber
        self.session_geraet = mitglied.geraet
        self.version = version
        self.geraet = ""
        self.begruesst = False
        self.abo = False
        self.zeiten: deque[float] = deque()
        self.aktiv = False
        # Vom Server geschlossen (Abmelden, Sperre, Entzug): die Empfangsschleife nimmt danach
        # nichts mehr an, auch keine Nachricht, die schon unterwegs war.
        self.zu = False
        # Abend, dessen gezeigtem Guide diese Verbindung folgt (Mitschauen, nur im Speicher).
        self.folgt: int | None = None

    async def senden(self, nachricht: dict) -> None:
        """Schickt eine Nachricht; eine kaputte Verbindung wird still ignoriert."""
        try:
            await self.ws.send_text(
                json.dumps(nachricht, ensure_ascii=False, separators=(",", ":"))
            )
        except Exception:  # noqa: BLE001 - jede Art von Verbindungsabbruch ist hier gleich zu behandeln
            return

    async def schliessen(self, code: int) -> None:
        """Schliesst die Verbindung mit einem Protokollcode."""
        self.zu = True
        try:
            await self.ws.close(code)
        except Exception:  # noqa: BLE001
            return


class Live:
    """Verbindungsverwaltung und Ist-Zustand."""

    def __init__(self, d: Dienste):
        self._d = d
        self._verbindungen: dict[int, list[Verbindung]] = {}
        # Verbindungen vor ihrem `hallo`: zaehlen fuer die Grenze, sind aber noch nicht "online".
        self._wartend: dict[int, list[Verbindung]] = {}
        self._online_seit: dict[int, str] = {}
        # Seit wann ein Mitglied ohne Verbindung ist (Hilfesitzung endet nach `hilfe.trennung_s`).
        self._getrennt_seit: dict[int, datetime] = {}
        self._ansichten: dict[int, dict] = {}
        self.stand = 0
        # Mitschauen (`mitschauen.py`): je Abend, was sein Lead gerade zeigt, und die zuletzt
        # gemeldete Zahl der Folgenden mit Zeit. Nur im Speicher, nie gesichert.
        self.gezeigt: dict[int, dict] = {}
        self.folgende_gemeldet: dict[int, tuple[int, float]] = {}
        self.zaehler: dict[str, int] = {}

    # ------------------------------------------------------------ Abfragen

    def verbindungen_von(self, mitglied_id: int) -> list[Verbindung]:
        """Offene Verbindungen eines Mitglieds (zwei PCs sind erlaubt)."""
        return list(self._verbindungen.get(mitglied_id, []))

    def anzahl_verbindungen(self, mitglied_id: int) -> int:
        """Offene Verbindungen eines Mitglieds, begruesste und noch wartende."""
        return len(self._verbindungen.get(mitglied_id, [])) + len(
            self._wartend.get(mitglied_id, [])
        )

    def online_ids(self) -> list[int]:
        """Alle Mitglieder mit mindestens einer Verbindung."""
        return list(self._verbindungen)

    def alle_verbindungen(self) -> list[Verbindung]:
        """Alle begruessten Verbindungen (Mitschauen zaehlt und sucht Folgende)."""
        return [v for liste in self._verbindungen.values() for v in liste]

    def zustand(self, mitglied_id: int) -> dict:
        """Online und aktiv; aktiv heisst: mindestens eine Verbindung meldet Eingaben."""
        verbindungen = self._verbindungen.get(mitglied_id, [])
        return {
            "online": bool(verbindungen),
            "aktiv": any(v.aktiv for v in verbindungen),
            "online_seit": self._online_seit.get(mitglied_id),
        }

    def getrennt_seit(self, mitglied_id: int, standard: datetime) -> datetime | None:
        """None, solange das Mitglied verbunden ist; sonst seit wann nicht (oder `standard`)."""
        if self._verbindungen.get(mitglied_id):
            return None
        return self._getrennt_seit.get(mitglied_id, standard)

    def ansicht(self, mitglied_id: int) -> dict | None:
        """Zuletzt gemeldete Ansicht; nur waehrend einer aktiven Hilfesitzung vorhanden."""
        return self._ansichten.get(mitglied_id)

    def hat_abo(self) -> bool:
        """Ob irgendein Admin den Leitstand offen hat."""
        return any(v.abo for liste in self._verbindungen.values() for v in liste)

    # ------------------------------------------------------------ Verbindungen verwalten

    def vormerken(self, v: Verbindung) -> None:
        """Merkt eine frisch angenommene Verbindung, damit sie vor dem `hallo` schon mitzaehlt."""
        self._wartend.setdefault(v.mitglied_id, []).append(v)

    def _vergessen_wartend(self, v: Verbindung) -> None:
        """Entfernt eine Verbindung aus der Liste der wartenden."""
        liste = self._wartend.get(v.mitglied_id, [])
        if v in liste:
            liste.remove(v)
        if not liste:
            self._wartend.pop(v.mitglied_id, None)

    async def verbunden(self, v: Verbindung) -> None:
        """Nimmt eine begruesste Verbindung auf und meldet den Admins das Mitglied als online."""
        self._vergessen_wartend(v)
        neu = v.mitglied_id not in self._verbindungen
        self._verbindungen.setdefault(v.mitglied_id, []).append(v)
        self._getrennt_seit.pop(v.mitglied_id, None)
        if neu:
            jetzt = zeit_text(self._d.uhr.jetzt())
            self._online_seit[v.mitglied_id] = jetzt
            self._zeit_sichern(v.mitglied_id, "zuletzt_online", jetzt)
            await self.mitglied_geaendert(v.mitglied_id)

    async def getrennt(self, v: Verbindung) -> None:
        """Entfernt eine Verbindung (mehrfach aufrufbar); ohne weitere ist das Mitglied offline."""
        self._vergessen_wartend(v)
        liste = self._verbindungen.get(v.mitglied_id, [])
        if v not in liste:
            return
        liste.remove(v)
        await mitschauen.getrennt(self._d, v, letzte=not liste)
        if liste:
            return
        del self._verbindungen[v.mitglied_id]
        self._getrennt_seit[v.mitglied_id] = self._d.uhr.jetzt()
        self._online_seit.pop(v.mitglied_id, None)
        self._ansichten.pop(v.mitglied_id, None)
        self._zeit_sichern(v.mitglied_id, "zuletzt_online", zeit_text(self._d.uhr.jetzt()))
        await self.mitglied_geaendert(v.mitglied_id)

    async def schliessen(self, mitglied_id: int, code: int) -> None:
        """Schliesst alle Verbindungen eines Mitglieds (Sperre, Konto geloescht)."""
        for v in [*self.verbindungen_von(mitglied_id), *self._wartend.get(mitglied_id, [])]:
            await self.getrennt(v)
            await v.schliessen(code)

    async def schliessen_sitzung(self, token_hash: str, code: int) -> None:
        """Schliesst die Verbindungen, die mit genau diesem Token angemeldet sind (Abmelden), auch
        die noch ohne `hallo`; sonst kaeme eine solche nach dem Abmelden noch durch.
        """
        alle = [*self._verbindungen.values(), *self._wartend.values()]
        for v in [v for liste in alle for v in liste if v.token_hash == token_hash]:
            await self.getrennt(v)
            await v.schliessen(code)

    async def alle_schliessen(self, code: int = 1001) -> None:
        """Server faehrt herunter: alle Verbindungen schliessen (die Apps verbinden neu)."""
        for mitglied_id in {*self._verbindungen, *self._wartend}:
            await self.schliessen(mitglied_id, code)

    def vergessen(self, mitglied_id: int) -> None:
        """Entfernt Zustand eines geloeschten Mitglieds."""
        self._ansichten.pop(mitglied_id, None)
        self._online_seit.pop(mitglied_id, None)
        self._getrennt_seit.pop(mitglied_id, None)

    def _konto(self, c: Connection, mitglied_id: int) -> Mitglied | None:
        """Das Konto mit geltendem Status und Betreiber-Recht, wie es jetzt in der DB steht."""
        zeile = c.execute("SELECT * FROM mitglieder WHERE id = ?", (mitglied_id,)).fetchone()
        return mitglied_aus(self._d, zeile, zeit_text(self._d.uhr.jetzt())) if zeile else None

    def konto_jetzt(self, c: Connection, mitglied_id: int) -> Mitglied | None:
        """Wie `_konto`, fuer Pruefungen anderer Module in deren DB-Block (Mitschauen)."""
        return self._konto(c, mitglied_id)

    async def rechte_neu_lesen(self, mitglied_id: int) -> None:
        """Nach Aenderung von Sperre, Mitgliedschaft oder Rolle: nicht mehr Berechtigte fliegen
        sofort raus (4403), allen anderen wird das Betreiber-Recht neu gesetzt. Sonst behielten
        sie ihren Datenstrom bis zur Trennung.
        """
        alle = [*self.verbindungen_von(mitglied_id), *self._wartend.get(mitglied_id, [])]
        with self._d.db.verbinden() as c:
            konto = self._konto(c, mitglied_id)
            zugang = konto is not None and gilden.hat_zugang(self._d, c, konto)
            ohne_gilde = [
                v
                for v in alle
                if zugang
                and v.gilde_id is not None
                and not gilden.lesbar(self._d, c, konto, v.gilde_id)
            ]
        if not zugang:
            await self.schliessen(mitglied_id, 4403)
            return
        for v in ohne_gilde:
            await self.getrennt(v)
            await v.schliessen(4403)
        for v in self.verbindungen_von(mitglied_id):
            v.betreiber = konto.betreiber
            if not v.betreiber:
                v.abo = False
        await mitschauen.rechte_geaendert(self._d, mitglied_id)

    async def rechte_alle_pruefen(self) -> None:
        """Takt: Rechte aller Verbundenen neu lesen. Eine ablaufende Discord-Bestaetigung aendert
        nichts in der Datenbank, die Verbindung bliebe sonst offen.
        """
        for mitglied_id in {*self._verbindungen, *self._wartend}:
            await self.rechte_neu_lesen(mitglied_id)

    # ------------------------------------------------------------ Nachrichten

    async def an_mitglied(self, mitglied_id: int, nachricht: dict) -> None:
        """An alle Verbindungen eines Mitglieds."""
        for v in self.verbindungen_von(mitglied_id):
            await v.senden(nachricht)

    async def _je_verbindung(
        self,
        bauen: Callable[[Connection, Verbindung], dict | None],
        nur: Callable[[Verbindung], bool] = lambda v: True,
    ) -> None:
        """Rechnet fuer jede begruesste Verbindung (vorab gefiltert mit `nur`, ohne Datenbank) ihre
        Nachricht direkt vor ihrem Versand; None heisst: diese bekommt nichts."""
        for v in [v for liste in self._verbindungen.values() for v in liste if nur(v)]:
            if v not in self._verbindungen.get(v.mitglied_id, []):
                continue  # waehrend des Versands an andere getrennt
            with self._d.db.verbinden() as c:
                nachricht = bauen(c, v)
            if nachricht is not None:
                await v.senden(nachricht)

    async def je_verbindung(
        self,
        bauen: Callable[[Connection, Verbindung], dict | None],
        nur: Callable[[Verbindung], bool],
    ) -> None:
        """`_je_verbindung` fuer andere Module (Mitschauen: an die Folgenden eines Abends)."""
        await self._je_verbindung(bauen, nur)

    async def an_admins(self, nachricht: dict) -> None:
        """An alle Betreiber mit offenem Leitstand (Abo), Recht beim Versand geprueft."""
        await self._je_verbindung(
            lambda c, v: nachricht if self._ist_betreiber(c, v.mitglied_id) else None,
            nur=lambda v: v.abo,
        )

    def ist_betreiber(self, mitglied_id: int) -> bool:
        """Ob das Konto jetzt Betreiber ist (fuer Anfragen auf einer offenen Verbindung)."""
        with self._d.db.verbinden() as c:
            return self._ist_betreiber(c, mitglied_id)

    def _ist_betreiber(self, c: Connection, mitglied_id: int) -> bool:
        """Betreiber mit ungesperrtem Konto (jetzt, nicht beim Verbinden)."""
        konto = self._konto(c, mitglied_id)
        return konto is not None and konto.status == "aktiv" and konto.betreiber

    async def an_betreiber(self, nachricht: dict, ausser: int | None = None) -> None:
        """An alle verbundenen Betreiber (Support-Tickets, Hilfe)."""
        await self._je_verbindung(
            lambda c, v: nachricht if self._ist_betreiber(c, v.mitglied_id) else None,
            nur=lambda v: v.mitglied_id != ausser,
        )

    def _in_gilde(self, c: Connection, mitglied_id: int, gilde_id: int, rolle_min: str) -> bool:
        """Ob das Konto jetzt ungesperrt und in der Gilde frei mit mindestens `rolle_min` ist und
        die Nutzungsbedingungen angenommen hat.
        """
        konto = self._konto(c, mitglied_id)
        if konto is None or konto.status != "aktiv" or gilden.bedingungen_offen(self._d, c, konto):
            return False
        rolle = {z["gilde_id"]: z["rolle"] for z in gilden.freie(self._d, c, mitglied_id)}
        return gilde_id in rolle and gilden.RANG[rolle[gilde_id]] >= gilden.RANG[rolle_min]

    async def an_gilde(
        self, gilde_id: int, nachricht: dict, rolle_min: str, ausser: int | None = None
    ) -> None:
        """An alle Verbundenen, die jetzt in dieser Gilde frei sind und mindestens `rolle_min`
        haben (Raid-Lead-Fragen: raidlead). Betreiber ohne Mitgliedschaft bekommen nichts."""
        await self._je_verbindung(
            lambda c, v: (
                nachricht if self._in_gilde(c, v.mitglied_id, gilde_id, rolle_min) else None
            ),
            nur=lambda v: v.mitglied_id != ausser,
        )

    async def an_jeden(
        self, bauen: Callable[[Connection, Mitglied, int | None], dict | None]
    ) -> None:
        """Jeder Verbindung ihre eigene Nachricht: `bauen` bekommt das Konto (jetzt gelesen) und die
        Gilde der Verbindung und liefert die Nachricht oder None. So sieht jeder nur, was er
        jetzt sehen darf.
        """

        def je_konto(c: Connection, v: Verbindung) -> dict | None:
            konto = self._konto(c, v.mitglied_id)
            if konto is None or not gilden.hat_zugang(self._d, c, konto):
                return None
            return bauen(c, konto, v.gilde_id)

        await self._je_verbindung(je_konto)

    async def mitglied_geaendert(self, mitglied_id: int) -> None:
        """Erhoeht den Stand und schickt Admins mit Abo die neue Zusammenfassung des Mitglieds."""
        self.stand += 1
        if not self.hat_abo():
            return
        with self._d.db.verbinden() as c:
            zeile = c.execute("SELECT * FROM mitglieder WHERE id = ?", (mitglied_id,)).fetchone()
            if zeile is None:
                return
            karte = zusammenfassung(self._d, c, zeile)
        await self.an_admins({"v": 1, "typ": "mitglied", "mitglied": karte})

    async def ereignis_an_admins(self, ereignis: dict) -> None:
        """Meldet ein neues Ereignis den Admins mit Abo (Zeitleiste)."""
        if self.hat_abo():
            eintrag = {k: ereignis[k] for k in ("id", "mitglied_id", "zeit", "art", "sv", "daten")}
            await self.an_admins({"v": 1, "typ": "ereignis", "ereignis": eintrag})

    # ------------------------------------------------------------ Ansicht

    def ansicht_setzen(self, mitglied_id: int, ansicht: dict | None) -> None:
        """Behaelt die Ansicht (nur in aktiver Hilfesitzung) oder verwirft sie."""
        if ansicht is None:
            self._ansichten.pop(mitglied_id, None)
        else:
            self._ansichten[mitglied_id] = ansicht

    def aktiv_vergessen(self, mitglied_id: int) -> None:
        """Stufe `freiwillig` aus: die Aktivitaet der offenen Verbindungen gilt nicht mehr."""
        for v in self.verbindungen_von(mitglied_id):
            v.aktiv = False

    def _zeit_sichern(self, mitglied_id: int, spalte: str, text: str) -> None:
        """Schreibt `zuletzt_online` oder `zuletzt_aktiv`, nur mit Stufe `freiwillig`."""
        with self._d.db.verbinden() as c:
            if stufen(c, mitglied_id)["freiwillig"]:
                c.execute(_ZEIT_SPALTEN[spalte], (text, mitglied_id))

    def zeiten_sichern(self, jetzt: datetime) -> None:
        """Schreibt `zuletzt_online` und `zuletzt_aktiv` aller Online-Mitglieder (jede Minute)."""
        text = zeit_text(jetzt)
        for m in self.online_ids():
            self._zeit_sichern(m, "zuletzt_online", text)
            if self.zustand(m)["aktiv"]:
                self._zeit_sichern(m, "zuletzt_aktiv", text)

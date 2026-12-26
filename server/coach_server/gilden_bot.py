"""Bot-Ereignisse der Gilden: Austritt, Rollen, Bot entfernt, Kanal, Abgleich.

`GUILD_MEMBER_REMOVE` beendet die Mitgliedschaft sofort, `GUILD_DELETE` pausiert die Gilde. Der
Abgleich fragt je Mitgliedschaft einzeln, nie ganze Listen. `DiscordStand` liegt nur im Speicher:
Nach einem Neustart gilt nichts als bestaetigt.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from sqlite3 import Connection, Row

import httpx

from coach_server import abende, gilden, gilden_rollen, glocke
from coach_server.bot import entwerten
from coach_server.dienste import Dienste
from coach_server.gateway import rest_holen
from coach_server.identitaet import DISCORD_ID_MUSTER
from coach_server.uhr import Uhr, zeit_text

log = logging.getLogger("coach_server")
UNBEKANNTES_MITGLIED = 10007  # JSON-Fehlercode von Discord: Person nicht auf dem Server
ADMINISTRATOR = 1 << 3
VIEW_CHANNEL = 1 << 10
ROLLE_ALS_UEBERSCHREIBUNG = 0  # Typ einer Kanal-Ueberschreibung fuer eine Rolle


def _id(wert: object) -> str | None:
    """Discord-Kennung als Text oder None, wenn sie keine ist."""
    text = str(wert) if isinstance(wert, (str, int)) and not isinstance(wert, bool) else ""
    return text if DISCORD_ID_MUSTER.fullmatch(text) else None


def _nutzer(daten: dict) -> str | None:
    """Kennung der Person aus einem Mitgliedsobjekt (`user.id`) oder None."""
    nutzer = daten.get("user")
    return _id(nutzer.get("id")) if isinstance(nutzer, dict) else None


def _zahl(wert: object) -> int | None:
    """Rechte-Bitfeld (Text oder Zahl) als Zahl; None, wenn unlesbar."""
    try:
        zahl = int(str(wert))
    except ValueError:
        return None
    return zahl if zahl >= 0 else None


def kanal_oeffentlich(jeder: int, ueberschreibungen: list, gilde_discord_id: str) -> bool:
    """Ob @everyone den Kanal sehen darf (Recht VIEW_CHANNEL nach den Ueberschreibungen). Andere
    Rollen kann der Bot nicht beurteilen.
    """
    if jeder & ADMINISTRATOR:
        return True
    rechte = jeder
    for u in ueberschreibungen:
        if not isinstance(u, dict) or str(u.get("id")) != gilde_discord_id:
            continue
        if str(u.get("type")) != str(ROLLE_ALS_UEBERSCHREIBUNG):
            continue
        erlaubt, verboten = _zahl(u.get("allow")), _zahl(u.get("deny"))
        if erlaubt is None or verboten is None:
            return True  # unlesbar: im Zweifel als sichtbar behandeln
        rechte = (rechte & ~verboten) | erlaubt
    return bool(rechte & VIEW_CHANNEL)


def nur_jeder(ueberschreibungen: list, gilde_discord_id: str) -> list[dict]:
    """Nur die Kanal-Ueberschreibungen der Rolle @everyone; die uebrigen (auch solche fuer einzelne
    Personen mit deren Discord-ID) behaelt der Server nicht, auch nicht im Arbeitsspeicher."""
    return [
        u
        for u in ueberschreibungen
        if isinstance(u, dict)
        and str(u.get("id")) == gilde_discord_id
        and str(u.get("type")) == str(ROLLE_ALS_UEBERSCHREIBUNG)
    ]


class DiscordStand:
    """Wie aktuell Discord die Mitgliedschaften der Gilden mit Bot bestaetigt."""

    def __init__(self, uhr: Uhr, max_min: int):
        self._uhr = uhr
        self._max = timedelta(minutes=max_min)
        self.verbunden = False
        self.getrennt_seit: datetime | None = uhr.jetzt()  # Start zaehlt als getrennt
        self._abgeglichen: set[str] = set()  # in dieser Sitzung abgeglichen
        self._zuletzt: dict[str, datetime] = {}  # letzter sicherer Stand je Server

    def sitzung_neu(self) -> None:
        """READY: verbunden, aber nichts abgeglichen (Ereignisse dazwischen koennen fehlen)."""
        self.verbunden, self.getrennt_seit = True, None
        self._abgeglichen.clear()

    def fortgesetzt(self) -> None:
        """RESUMED: Discord hat alles Verpasste nachgeliefert; der Abgleich gilt weiter."""
        self.verbunden, self.getrennt_seit = True, None

    def getrennt(self) -> None:
        """Verbindung weg: der sichere Stand der abgeglichenen Gilden ist jetzt."""
        jetzt = self._uhr.jetzt()
        if self.verbunden:
            for server in self._abgeglichen:
                self._zuletzt[server] = jetzt
            self.getrennt_seit = jetzt
        self.verbunden = False

    def abgeglichen(self, server: str) -> None:
        """Abgleich dieser Gilde fertig: sicher bis jetzt, und solange das Gateway verbunden ist."""
        self._abgeglichen.add(server)
        self._zuletzt[server] = self._uhr.jetzt()

    def unsicher(self, server: str) -> None:
        """Stoerung nur dieser Gilde (`GUILD_DELETE` mit `unavailable`): Frist laeuft ab jetzt."""
        if server in self._abgeglichen:
            self._abgeglichen.discard(server)
            self._zuletzt[server] = self._uhr.jetzt()

    def vergessen(self, server: str) -> None:
        """Bot nicht mehr auf dem Server: nichts mehr bestaetigt."""
        self._abgeglichen.discard(server)
        self._zuletzt.pop(server, None)

    def bestaetigt(self, server: str) -> bool:
        """Ob Mitgliedschaften dieser Gilde gerade als von Discord bestaetigt gelten."""
        if self.verbunden and server in self._abgeglichen:
            return True
        zuletzt = self._zuletzt.get(server)
        return zuletzt is not None and self._uhr.jetzt() - zuletzt <= self._max


class GildenBot:
    """Empfaenger des Gateways und Abgleich ueber REST. Ohne `http` und `konfig` gleicht der Bot
    nichts ab, und Gilden mit Bot bleiben unbestaetigt.
    """

    def __init__(self, d: Dienste, http: httpx.AsyncClient | None = None):
        self._d = d
        self.http = http
        self.konfig = d.konfig.bot
        self._bereit: set[str] = set()  # Server aus READY: GUILD_CREATE dafuer ist kein Beitritt
        self._jeder: dict[str, int] = {}  # Rechte von @everyone je Server (fuer den Kanal)
        self._kanal: dict[str, list] = {}  # @everyone im Kanal fuer Bot-Meldungen (`nur_jeder`)
        self._abgleiche: dict[str, asyncio.Task] = {}
        self._voll: datetime | None = None  # letzter Abgleich aller Gilden
        self._ausfall_gemeldet = False
        self._fehler_gemeldet = False

    @property
    def _cfg(self) -> dict:
        return self._d.betrieb["gateway"]

    # ------------------------------------------------------------ Gateway-Empfaenger

    async def verbunden(self, neu: bool, gilden_ids: list[str]) -> None:
        """READY oder RESUMED. Nach READY fehlen Server, von denen der Bot entfernt wurde, waehrend
        er getrennt war: diese Gilden pausieren (der Abgleich je Server folgt mit GUILD_CREATE)."""
        stand = self._d.discord_stand
        if not neu:
            stand.fortgesetzt()
            return
        stand.sitzung_neu()
        # Abgleiche aus der alten Sitzung koennen Ereignisse der Luecke verpasst haben.
        for aufgabe in self._abgleiche.values():
            aufgabe.cancel()
        self._abgleiche.clear()
        self._voll = self._d.uhr.jetzt()
        self._bereit = {g for g in gilden_ids if _id(g)}
        await self._fehlende_pausieren()

    async def getrennt(self) -> None:
        """Verbindung weg: ab jetzt laeuft die Frist `bestaetigung_max_min`."""
        self._d.discord_stand.getrennt()

    async def ereignis(self, name: str, daten: dict) -> None:
        """Ein Ereignis vom Gateway; alles, was nicht zu unseren Gilden passt, faellt weg."""
        behandeln = {
            "GUILD_CREATE": self._server_da,
            "GUILD_DELETE": self._server_weg,
            "GUILD_MEMBER_REMOVE": self._mitglied_weg,
            "GUILD_MEMBER_UPDATE": self._mitglied_geaendert,
            "CHANNEL_UPDATE": self._kanal_geaendert,
            "GUILD_ROLE_UPDATE": self._rolle_geaendert,
        }.get(name)
        if behandeln is None:
            return
        try:
            await behandeln(daten)
        except Exception:  # noqa: BLE001 - ein Fehler darf das Gateway nicht trennen
            # Das Ereignis ist verloren (Discord liefert es nicht neu): die Gilde gilt ab jetzt
            # nur noch fuer die Frist als bestaetigt, und ein Abgleich holt den Stand neu.
            log.exception("Gateway: Ereignis %s nicht verarbeitet", name)
            server = _id(daten.get("guild_id") or daten.get("id"))
            if server is not None:
                self._d.discord_stand.unsicher(server)
                self.abgleich_starten(server)

    # ------------------------------------------------------------ Ereignisse

    async def _mitglied_weg(self, daten: dict) -> None:
        server, nutzer = _id(daten.get("guild_id")), _nutzer(daten)
        if server and nutzer:
            await self.austritt(server, nutzer)

    async def _mitglied_geaendert(self, daten: dict) -> None:
        server, nutzer = _id(daten.get("guild_id")), _nutzer(daten)
        rollen = daten.get("roles")
        if server and nutzer and isinstance(rollen, list):
            await self._rollen(server, nutzer, rollen)

    async def _server_da(self, daten: dict) -> None:
        server = _id(daten.get("id"))
        if server is None or daten.get("unavailable") is True:
            return
        empfaenger = []
        with self._d.db.verbinden() as c:
            gilde = self._gilde(c, server)
            if gilde is not None:
                self._kanal_merken(gilde, daten)
                if gilde["status"] == "pausiert" and server not in self._bereit:
                    werte = {"gilde": gilde["name"]}
                    empfaenger = self._glocke(
                        c, gilde["id"], "bot_zurueck", self._betreiber(c), werte
                    )
        self._bereit.add(server)
        if empfaenger:
            log.warning("Gateway: Bot ist wieder auf der pausierten Gilde %s", gilde["id"])
            await self._melden(empfaenger)
        if gilde is not None:
            await self._kanal_pruefen(server)
        # Auch Server ohne Gilde: Entsteht die Gilde gleich (Bot-Schritt der Anmeldung), ist ihr
        # Stand damit schon sicher; ohne Mitgliedschaften ist der Abgleich sofort fertig.
        self.abgleich_starten(server)

    async def _server_weg(self, daten: dict) -> None:
        server = _id(daten.get("id"))
        if server is None:
            return
        if daten.get("unavailable") is True:
            self._d.discord_stand.unsicher(server)
            return
        await self.bot_entfernt(server)

    async def _kanal_geaendert(self, daten: dict) -> None:
        server, kanal = _id(daten.get("guild_id")), _id(daten.get("id"))
        ueber = daten.get("permission_overwrites")
        if not server or not kanal or not isinstance(ueber, list):
            return
        with self._d.db.verbinden() as c:
            gilde = self._gilde(c, server)
        if gilde is None or gilde["kanal_id"] != kanal:
            return
        self._kanal[server] = nur_jeder(ueber, server)
        await self._kanal_pruefen(server)

    async def _rolle_geaendert(self, daten: dict) -> None:
        server, rolle = _id(daten.get("guild_id")), daten.get("role")
        if not server or not isinstance(rolle, dict) or _id(rolle.get("id")) != server:
            return  # nur @everyone (Kennung = Server) entscheidet ueber "oeffentlich"
        rechte = _zahl(rolle.get("permissions"))
        if rechte is None:
            return
        self._jeder[server] = rechte
        await self._kanal_pruefen(server)

    # ------------------------------------------------------------ Wirkungen

    async def austritt(self, server: str, nutzer: str) -> bool:
        """Person hat den Discord-Server verlassen: Mitgliedschaft in dieser Gilde endet, ein
        Angebot dieser Gilde verfaellt. True, wenn eine Mitgliedschaft endete.
        """
        with self._d.db.verbinden() as c:
            c.execute(
                "DELETE FROM gilden_angebote WHERE gilde_id IN "
                "(SELECT id FROM gilden WHERE discord_guild_id = ?) "
                "AND mitglied_id IN (SELECT id FROM mitglieder WHERE discord_id = ?)",
                (server, nutzer),
            )
            z = self._mitgliedschaft(c, server, nutzer)
            if z is None or z["status"] not in ("wartet", "frei"):
                return False
            aenderung = gilden.aendern(self._d, c, z["gilde_id"], z["mitglied_id"], "beendet")
        # War die Person Verwalter, melden es `nach_aenderung` und `gilden_verwaltung.verwalter_weg`
        # (eine Regel fuer jeden Weg): Glocke an uebrige Verwalter, Discord-Admin, Betreiber.
        await gilden.nach_aenderung(self._d, aenderung)
        await self._d.ereignisse.server_ereignis(
            z["mitglied_id"], "gilde:austritt", {"gilde_id": z["gilde_id"], "durch": "bot"}
        )
        return True

    async def _rollen(self, server: str, nutzer: str, rollen: list) -> bool:
        """Rollen aus Discord auf die Mitgliedschaft anwenden; False, wenn sie unlesbar sind."""
        if not all(_id(r) for r in rollen):
            return False
        with self._d.db.verbinden() as c:
            z = self._mitgliedschaft(c, server, nutzer)
            if z is None or z["status"] not in ("wartet", "frei"):
                return True
            aenderung = gilden_rollen.anwenden(
                self._d, c, z["gilde_id"], z["mitglied_id"], [str(r) for r in rollen]
            )
        if aenderung is not None:
            await gilden.nach_aenderung(self._d, aenderung)
        return True

    async def bot_entfernt(self, server: str) -> bool:
        """Der Bot ist nicht mehr auf dem Server: Gilde pausiert (nie eine Gilde ohne Bot)."""
        self._d.discord_stand.vergessen(server)
        self._kanal.pop(server, None)
        laufend = self._abgleiche.pop(server, None)
        if laufend is not None:
            laufend.cancel()
        jetzt = zeit_text(self._d.uhr.jetzt())
        with self._d.db.verbinden() as c:
            gilde = self._gilde(c, server)
            if gilde is None or gilde["status"] not in ("aktiv", "zugestimmt"):
                return False
            c.execute(
                "UPDATE gilden SET status = 'pausiert', status_seit = ? WHERE id = ?",
                (jetzt, gilde["id"]),
            )
            gilden.in_gilde(c, "DELETE FROM abende WHERE gilde_id = :gilde_id", gilde["id"])
            betroffen = [
                z["mitglied_id"]
                for z in c.execute(
                    "SELECT mitglied_id FROM mitgliedschaften WHERE gilde_id = ? AND "
                    "status IN ('wartet', 'frei')",
                    (gilde["id"],),
                )
            ]
            empfaenger = [
                *self._verwalter(c, gilde["id"]),
                *self._discord_admin(c, gilde["id"]),
                *self._betreiber(c),
            ]
            werte = {
                "satz": "bot_entfernt",
                "gilde": gilde["name"],
                "tage": self._d.betrieb["gilden"]["pausiert_max_tage"],
            }
            empfaenger = self._glocke(c, gilde["id"], "gilde_pausiert", empfaenger, werte)
        log.warning("Gateway: Gilde %s pausiert, der Bot wurde entfernt", gilde["id"])
        await abende.melden(self._d)
        for mitglied_id in betroffen:
            await gilden.zugang_neu(self._d, mitglied_id)
        await self._melden(empfaenger)
        self._d.bot.hinweis(
            f"Gilde {entwerten(gilde['name'])} ist pausiert: Der Bot wurde vom Discord entfernt."
        )
        return True

    async def _fehlende_pausieren(self) -> None:
        """Nach READY: aktive Gilden mit Bot, deren Server nicht in der Sitzung steht, pausieren.
        Fehlen mehr als `gateway.fehlend_max`, ist eher das Token falsch: Dann pausiert keine,
        die Gilden bleiben bis zum Abgleich gesperrt.
        """
        with self._d.db.verbinden() as c:
            fehlend = [
                z["discord_guild_id"]
                for z in c.execute(
                    "SELECT discord_guild_id FROM gilden WHERE ohne_bot = 0 AND "
                    "status IN ('aktiv', 'zugestimmt') ORDER BY id"
                )
                if z["discord_guild_id"] not in self._bereit
            ]
        if len(fehlend) > self._cfg["fehlend_max"]:
            log.warning("Gateway: %s Gilden fehlen in der Sitzung, keine pausiert", len(fehlend))
            self._d.bot.hinweis(
                f"Dem Bot fehlen {len(fehlend)} Gilden auf einmal. Keine ist pausiert, "
                "sie bleiben gesperrt. Prüf, ob das Bot-Token stimmt."
            )
            return
        for server in fehlend:
            await self.bot_entfernt(server)

    # ------------------------------------------------------------ Kanal fuer Bot-Meldungen

    def _kanal_merken(self, gilde: Row, daten: dict) -> None:
        """Aus GUILD_CREATE: Rechte von @everyone und die Ueberschreibungen des Gildenkanals."""
        server = gilde["discord_guild_id"]
        for rolle in daten.get("roles") or []:
            if isinstance(rolle, dict) and _id(rolle.get("id")) == server:
                rechte = _zahl(rolle.get("permissions"))
                if rechte is not None:
                    self._jeder[server] = rechte
        for kanal in daten.get("channels") or []:
            if not isinstance(kanal, dict) or not gilde["kanal_id"]:
                continue
            ueber = kanal.get("permission_overwrites")
            if _id(kanal.get("id")) == gilde["kanal_id"] and isinstance(ueber, list):
                self._kanal[server] = nur_jeder(ueber, server)

    async def _kanal_pruefen(self, server: str) -> None:
        """Sieht @everyone den Kanal fuer Bot-Meldungen, wird er zurueckgesetzt."""
        if server not in self._jeder or server not in self._kanal:
            return
        if not kanal_oeffentlich(self._jeder[server], self._kanal[server], server):
            return
        with self._d.db.verbinden() as c:
            gilde = self._gilde(c, server)
            if gilde is None or not gilde["kanal_id"]:
                return
            c.execute("UPDATE gilden SET kanal_id = NULL WHERE id = ?", (gilde["id"],))
            empfaenger = self._glocke(
                c,
                gilde["id"],
                "kanal_oeffentlich",
                self._verwalter(c, gilde["id"]),
                {"gilde": gilde["name"]},
            )
        self._kanal.pop(server, None)
        log.warning("Gateway: Kanal der Gilde %s ist oeffentlich, Meldungen gestoppt", gilde["id"])
        await self._melden(empfaenger)

    # ------------------------------------------------------------ Abgleich

    def abgleich_starten(self, server: str) -> None:
        """Startet den Abgleich eines Servers neu (ein laufender wird abgebrochen)."""
        alt = self._abgleiche.pop(server, None)
        if alt is not None:
            alt.cancel()
        aufgabe = asyncio.get_running_loop().create_task(self._abgleich_sicher(server))
        self._abgleiche[server] = aufgabe
        aufgabe.add_done_callback(
            lambda a: self._abgleiche.pop(server, None) if self._abgleiche.get(server) is a else 0
        )

    async def _abgleich_sicher(self, server: str) -> None:
        """Abgleich als Hintergrundaufgabe: Netzfehler nur ins Protokoll (Gilde bleibt unsicher)."""
        try:
            await self.abgleichen(server)
        except httpx.HTTPError as fehler:
            log.warning("Gateway: Abgleich gestoert (%s)", type(fehler).__name__)

    async def abgleichen(self, server: str) -> bool:
        """Fragt Discord je Mitgliedschaft dieser Gilde; True, wenn vollstaendig. 10007 heisst
        Austritt, sonst werden Rollen angewendet; jede andere Antwort bricht ab (im Zweifel
        sperren).
        """
        konfig = self.konfig
        if konfig is None or self.http is None:
            return False
        with self._d.db.verbinden() as c:
            zeilen = c.execute(
                "SELECT s.gilde_id, m.discord_id FROM mitgliedschaften s "
                "JOIN mitglieder m ON m.id = s.mitglied_id JOIN gilden g ON g.id = s.gilde_id "
                "WHERE g.discord_guild_id = ? AND g.ohne_bot = 0 "
                "AND s.status IN ('wartet', 'frei') ORDER BY s.mitglied_id",
                (server,),
            ).fetchall()
        for z in zeilen:
            status, daten = await rest_holen(
                self.http,
                konfig.api_basis,
                konfig.token,
                f"/guilds/{server}/members/{z['discord_id']}",
                self._cfg["rest_versuche"],
                self._cfg["rest_warten_max_s"],
            )
            nutzer = _nutzer(daten) if isinstance(daten, dict) else None
            if status == 200 and nutzer == z["discord_id"]:
                if await self._rollen(server, nutzer, daten.get("roles") or []):
                    continue
            elif status == 404 and isinstance(daten, dict):
                if daten.get("code") == UNBEKANNTES_MITGLIED:
                    await self.austritt(server, z["discord_id"])
                    continue
            log.warning(
                "Gateway: Abgleich der Gilde %s abgebrochen (Discord antwortet mit %s)",
                z["gilde_id"],
                status,
            )
            return False
        self._d.discord_stand.abgeglichen(server)
        return True

    # ------------------------------------------------------------ Takt

    def takt(self) -> None:
        """Jede Minute (Takt): Ausfall einmal melden, einmal am Tag alle Gilden abgleichen."""
        zustand, jetzt = gateway_zustand(self._d), self._d.uhr.jetzt()
        if zustand == "fehler" and not self._fehler_gemeldet:
            self._fehler_gemeldet = True
            self._d.bot.hinweis(
                f"Der Bot kann sich nicht mit Discord verbinden (Code {self._d.gateway.fehler}). "
                "Gilden mit Bot sind gesperrt."
            )
        if zustand == "weg" and not self._ausfall_gemeldet:
            self._ausfall_gemeldet = True
            minuten = self._d.betrieb["gilden"]["bestaetigung_max_min"]
            log.warning("Gateway: seit %s Minuten keine Verbindung", minuten)
            self._d.bot.hinweis(
                f"Die Discord-Verbindung des Bots ist seit {minuten} Minuten weg. "
                "Gilden mit Bot sind gesperrt, bis sie wieder steht."
            )
        elif zustand == "verbunden" and self._ausfall_gemeldet:
            self._ausfall_gemeldet = False
            self._d.bot.hinweis("Die Discord-Verbindung des Bots steht wieder.")
        tag = timedelta(hours=self._cfg["abgleich_stunden"])
        if zustand == "verbunden" and self._voll is not None and jetzt - self._voll >= tag:
            self._voll = jetzt
            with self._d.db.verbinden() as c:
                server = [
                    z[0]
                    for z in c.execute(
                        "SELECT discord_guild_id FROM gilden WHERE ohne_bot = 0 "
                        "AND status IN ('aktiv', 'zugestimmt')"
                    )
                ]
            for s in server:
                self.abgleich_starten(s)

    async def warten(self) -> None:
        """Wartet auf laufende Abgleiche (Tests, Herunterfahren)."""
        if self._abgleiche:
            await asyncio.gather(*self._abgleiche.values(), return_exceptions=True)

    # ------------------------------------------------------------ Hilfen

    @staticmethod
    def _gilde(c: Connection, server: str) -> Row | None:
        """Gilde mit Bot zu dieser Server-Kennung; Gilden ohne Bot nie."""
        return c.execute(
            "SELECT * FROM gilden WHERE discord_guild_id = ? AND ohne_bot = 0", (server,)
        ).fetchone()

    @staticmethod
    def _mitgliedschaft(c: Connection, server: str, nutzer: str) -> Row | None:
        """Mitgliedschaft dieser Person in genau der Gilde des Servers (nur Gilden mit Bot)."""
        return c.execute(
            "SELECT s.gilde_id, s.mitglied_id, s.status, s.rolle, g.name "
            "FROM mitgliedschaften s JOIN gilden g ON g.id = s.gilde_id "
            "JOIN mitglieder m ON m.id = s.mitglied_id "
            "WHERE g.discord_guild_id = ? AND g.ohne_bot = 0 AND m.discord_id = ?",
            (server, nutzer),
        ).fetchone()

    @staticmethod
    def _verwalter(c: Connection, gilde_id: int) -> list[int]:
        """Konten der freien Verwalter der Gilde."""
        return gilden.verwalter_ids(c, gilde_id)

    @staticmethod
    def _discord_admin(c: Connection, gilde_id: int) -> list[int]:
        """Konto des Discord-Admins, der der Anmeldung zugestimmt hat (falls er eins hat)."""
        konto = gilden.discord_admin(c, gilde_id)[1]
        return [konto] if konto else []

    def _betreiber(self, c: Connection) -> list[int]:
        """Konten der Betreiber (`ADMIN_DISCORD_IDS`)."""
        return gilden.betreiber_ids(self._d, c)

    def _glocke(
        self,
        c: Connection,
        gilde_id: int,
        art: str,
        empfaenger: list[int],
        werte: dict,
        ausser: int | None = None,
    ) -> list[int]:
        """Glocke fuer jede Person einmal (ohne `ausser`); gibt die Empfaenger zurueck."""
        jetzt = zeit_text(self._d.uhr.jetzt())
        einmal = [m for m in dict.fromkeys(empfaenger) if m != ausser]
        for mitglied_id in einmal:
            glocke.senden(c, mitglied_id, gilde_id, art, werte, {"gilde": gilde_id}, jetzt)
        return einmal

    async def _melden(self, empfaenger: list[int]) -> None:
        """Push der Glocke an jede Person (nach dem Speichern)."""
        for mitglied_id in empfaenger:
            await glocke.melden(self._d, mitglied_id)


def gateway_zustand(d: Dienste) -> str:
    """Zustand fuer Statuskarte und Takt: aus (kein Gateway), verbunden, verbindet (kurz getrennt),
    weg (laenger als `gilden.bestaetigung_max_min`, Gilden mit Bot gesperrt) oder fehler (Code
    aus `NICHT_WIEDER`).
    """
    if d.gateway is None:
        return "aus"
    if d.gateway.zustand == "fehler":
        return "fehler"
    stand = d.discord_stand
    if stand.verbunden:
        return "verbunden"
    grenze = timedelta(minutes=d.betrieb["gilden"]["bestaetigung_max_min"])
    seit = stand.getrennt_seit
    return "weg" if seit is not None and d.uhr.jetzt() - seit >= grenze else "verbindet"

"""Discord-Gateway: dauerhafte Verbindung des Bots fuer Server- und Mitgliedsereignisse.

Ein eigener kleiner Client statt discord.py oder hikari: Die Bibliotheken braechten einen zweiten
HTTP-Stapel und einen Mitglieder-Zwischenspeicher. Das Token steht nur in Identify und Resume,
nie im Protokoll; `websockets` bekommt einen Logger ohne Debug-Zeilen.
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
from collections.abc import Callable
from typing import Protocol

import httpx
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, WebSocketException

log = logging.getLogger("coach_server")
# Eigener Logger fuer websockets: auf Debug schriebe die Bibliothek jeden Rahmen, auch Identify.
WS_LOG = logging.getLogger("coach_server.gateway_ws")
WS_LOG.setLevel(logging.INFO)

GUILDS = 1 << 0
GUILD_MEMBERS = 1 << 1  # privilegiert: im Developer-Portal "Server Members Intent"
INTENTS = GUILDS | GUILD_MEMBERS
VERSION = 10
# Schliesscodes ohne Wiederverbinden (docs.discord.com, Opcodes and Status Codes).
NICHT_WIEDER = {
    4004: "Bot-Token falsch",
    4010: "Shard ungueltig",
    4011: "Sharding noetig",
    4012: "API-Version ungueltig",
    4013: "Intents ungueltig",
    4014: "Intent nicht freigeschaltet (Server Members Intent im Developer-Portal)",
}
# Sitzung nicht fortsetzbar, neu anmelden (falsche Nummer, Sitzung abgelaufen).
NEU_ANMELDEN = {4007, 4009}
# Eigenes Schliessen: nicht 1000/1001, sonst verwirft Discord die Sitzung.
SELBST_ZU = 4000


class Empfaenger(Protocol):
    """Wer die Ereignisse bekommt (`gilden_bot.GildenBot`)."""

    async def verbunden(self, neu: bool, gilden: list[str]) -> None:
        """READY (`neu`, mit den Servern der Sitzung) oder RESUMED (`neu` False, keine Liste)."""

    async def getrennt(self) -> None:
        """Die Verbindung ist weg (vor dem naechsten Versuch)."""

    async def ereignis(self, name: str, daten: dict) -> None:
        """Ein Dispatch-Ereignis (op 0) ausser READY und RESUMED."""


class GatewayEnde(Exception):
    """Discord hat mit einem Code geschlossen, nach dem neu verbinden nichts bringt."""

    def __init__(self, code: int):
        super().__init__(code)
        self.code = code


async def rest_holen(
    http: httpx.AsyncClient,
    basis: str,
    token: str,
    pfad: str,
    versuche: int = 3,
    warten_max_s: float = 60,
    schlafen: Callable = asyncio.sleep,
) -> tuple[int, object]:
    """GET an die Discord-API mit dem Bot-Token; gibt Status und JSON (None ohne JSON) zurueck.

    Bei 429 wird `retry_after` abgewartet, bei leerem Eimer `X-RateLimit-Reset-After`, nie
    laenger als `warten_max_s`.
    """
    for _ in range(versuche):
        antwort = await http.get(f"{basis}{pfad}", headers={"Authorization": f"Bot {token}"})
        try:
            daten = antwort.json()
        except ValueError:
            daten = None
        if antwort.status_code == 429:
            await schlafen(min(_sekunden(daten, "retry_after"), warten_max_s))
            continue
        if antwort.headers.get("x-ratelimit-remaining") == "0":
            pause = _sekunden(antwort.headers, "x-ratelimit-reset-after")
            await schlafen(min(pause, warten_max_s))
        return antwort.status_code, daten
    return 429, None


def _sekunden(quelle: object, name: str) -> float:
    """Wartezeit in Sekunden aus JSON oder Kopfzeilen; 1 Sekunde, wenn sie fehlt oder unlesbar."""
    try:
        wert = float(quelle.get(name, 1)) if hasattr(quelle, "get") else 1.0
    except (TypeError, ValueError):
        return 1.0
    return wert if 0 <= wert < float("inf") else 1.0


class Gateway:
    """Eine Gateway-Verbindung mit Fortsetzen, Herzschlag und Wiederverbinden. `verbinden` ersetzt
    `websockets.connect` (Tests).
    """

    def __init__(
        self,
        token: str,
        empfaenger: Empfaenger,
        http: httpx.AsyncClient,
        api_basis: str,
        cfg: dict,
        verbinden: Callable = connect,
        zufall: Callable[[], float] = random.random,
    ):
        self._token = token
        self._empfaenger = empfaenger
        self._http = http
        self._basis = api_basis
        self._cfg = cfg
        self._verbinden = verbinden
        self._zufall = zufall
        self._sitzung: str | None = None
        self._fortsetzen_url: str | None = None
        self._seq: int | None = None
        self._ack = True
        self._pause = 0.0  # naechste Wartezeit vor einem neuen Versuch
        self._stopp = asyncio.Event()
        self.zustand = "aus"
        self.fehler: int | None = None

    def __repr__(self) -> str:
        return f"Gateway(zustand={self.zustand!r})"  # nie das Token

    def stoppen(self) -> None:
        """Beendet `laufen` beim naechsten Halt (Herunterfahren)."""
        self._stopp.set()

    async def laufen(self) -> None:
        """Verbindet und haelt die Verbindung, bis `stoppen` oder ein Code aus `NICHT_WIEDER`."""
        while not self._stopp.is_set():
            war_verbunden = False
            try:
                war_verbunden = await self._eine_verbindung()
            except GatewayEnde as ende:
                self.zustand, self.fehler = "fehler", ende.code
                log.warning("Gateway beendet: %s (Code %s)", NICHT_WIEDER[self.fehler], self.fehler)
                await self._empfaenger.getrennt()
                return
            except (OSError, TimeoutError, WebSocketException, httpx.HTTPError, ValueError) as f:
                log.warning("Gateway: Verbindung gestoert (%s)", type(f).__name__)
            except Exception:  # noqa: BLE001 - die Aufgabe darf nie still sterben
                log.exception("Gateway: unerwarteter Fehler")
            if self.zustand == "verbunden" or war_verbunden:
                await self._empfaenger.getrennt()
            self.zustand = "getrennt"
            await self._warten()

    async def _warten(self) -> None:
        """Pause vor dem naechsten Versuch (mit Zufall), abbrechbar durch `stoppen`."""
        start, hoechstens = self._cfg["backoff_start_s"], self._cfg["backoff_max_s"]
        self._pause = min(hoechstens, self._pause * 2) if self._pause else start
        await self._ruhen(self._pause * (0.5 + self._zufall() / 2))

    async def _adresse(self) -> str:
        """Adresse fuer eine neue Sitzung; wartet, wenn das Tageskontingent fast leer ist."""
        status, daten = await rest_holen(self._http, self._basis, self._token, "/gateway/bot")
        if status in (401, 403):
            raise GatewayEnde(4004)
        if status != 200 or not isinstance(daten, dict) or not isinstance(daten.get("url"), str):
            raise ValueError("gateway_bot")
        grenze = daten.get("session_start_limit")
        uebrig = grenze.get("remaining") if isinstance(grenze, dict) else None
        if isinstance(uebrig, int) and uebrig < 1:
            pause = _sekunden(grenze, "reset_after") / 1000
            log.warning("Gateway: Anmeldungen fuer heute verbraucht, warte %.0f s", pause)
            await self._ruhen(pause)
        return daten["url"]

    async def _ruhen(self, sekunden: float) -> None:
        """Wartet `sekunden`, endet aber sofort bei `stoppen`."""
        try:
            await asyncio.wait_for(self._stopp.wait(), timeout=sekunden)
        except TimeoutError:
            pass

    async def _eine_verbindung(self) -> bool:
        """Eine Verbindung von Hello bis zum Schliessen; True, wenn sie READY oder RESUMED war."""
        self.zustand = "verbindet"
        fortsetzen = self._sitzung is not None and self._fortsetzen_url is not None
        basis = self._fortsetzen_url if fortsetzen else await self._adresse()
        if self._stopp.is_set():
            return False
        adresse = f"{basis.rstrip('/')}/?v={VERSION}&encoding=json"
        war_verbunden = False
        async with self._verbinden(
            adresse,
            max_size=int(self._cfg["nachricht_max_mb"] * 1024 * 1024),
            ping_interval=None,  # Lebenszeichen ist der Herzschlag des Gateways
            open_timeout=self._cfg["hello_timeout_s"],
            logger=WS_LOG,
        ) as ws:
            hallo = json.loads(await asyncio.wait_for(ws.recv(), self._cfg["hello_timeout_s"]))
            abstand = _abstand(hallo)
            herz = asyncio.create_task(self._herzschlag(ws, abstand))
            halt = asyncio.create_task(self._bei_stopp_schliessen(ws))
            try:
                await self._anmelden(ws, fortsetzen)
                async for roh in ws:
                    if await self._verarbeiten(ws, json.loads(roh)):
                        war_verbunden = True
            except ConnectionClosed:
                pass
            finally:
                herz.cancel()
                halt.cancel()
            code = ws.close_code
        self._nach_schliessen(code)
        return war_verbunden

    async def _bei_stopp_schliessen(self, ws) -> None:
        """Herunterfahren: mit 1000 schliessen (Sitzung darf enden, der Neustart meldet neu an)."""
        await self._stopp.wait()
        await ws.close(1000)

    def _nach_schliessen(self, code: int | None) -> None:
        """Wertet den Schliesscode aus: Ende, neu anmelden oder fortsetzen."""
        if code in NICHT_WIEDER:
            raise GatewayEnde(code)
        if code in NEU_ANMELDEN:
            self._sitzung_vergessen()

    def _sitzung_vergessen(self) -> None:
        self._sitzung, self._fortsetzen_url, self._seq = None, None, None

    async def _anmelden(self, ws, fortsetzen: bool) -> None:
        """Identify (neue Sitzung) oder Resume (letzte Sitzung mit letzter Nummer)."""
        if fortsetzen:
            d = {"token": self._token, "session_id": self._sitzung, "seq": self._seq}
            await ws.send(json.dumps({"op": 6, "d": d}))
            return
        eigenschaften = {"os": "linux", "browser": "raidkompass", "device": "raidkompass"}
        d = {"token": self._token, "intents": INTENTS, "properties": eigenschaften}
        await ws.send(json.dumps({"op": 2, "d": d}))

    async def _verarbeiten(self, ws, nachricht: object) -> bool:
        """Eine Nachricht von Discord; True bei READY oder RESUMED."""
        if not isinstance(nachricht, dict):
            return False
        if isinstance(nachricht.get("s"), int):
            self._seq = nachricht["s"]
        op = nachricht.get("op")
        if op == 11:
            self._ack = True
        elif op == 1:
            await ws.send(json.dumps({"op": 1, "d": self._seq}))
        elif op == 7:
            await ws.close(SELBST_ZU)
        elif op == 9:
            if nachricht.get("d") is not True:
                self._sitzung_vergessen()
                von, bis = self._cfg["neu_warten_s"]
                await asyncio.sleep(von + (bis - von) * self._zufall())
            await ws.close(SELBST_ZU)
        elif op == 0:
            return await self._ereignis(str(nachricht.get("t")), nachricht.get("d"))
        return False

    async def _ereignis(self, name: str, daten: object) -> bool:
        """Dispatch: READY und RESUMED setzen die Sitzung, alles andere geht weiter."""
        if not isinstance(daten, dict):
            return False
        if name == "READY":
            self._sitzung = str(daten.get("session_id") or "") or None
            url = daten.get("resume_gateway_url")
            self._fortsetzen_url = url if isinstance(url, str) else None
            gilden = [str(g.get("id")) for g in daten.get("guilds") or [] if isinstance(g, dict)]
            self._verbunden()
            log.info("Gateway: verbunden (neue Sitzung)")
            await self._empfaenger.verbunden(True, gilden)
            return True
        if name == "RESUMED":
            self._verbunden()
            log.info("Gateway: Sitzung fortgesetzt")
            await self._empfaenger.verbunden(False, [])
            return True
        await self._empfaenger.ereignis(name, daten)
        return False

    def _verbunden(self) -> None:
        self.zustand, self._pause = "verbunden", 0.0

    async def _herzschlag(self, ws, abstand: float) -> None:
        """Herzschlag im Abstand aus Hello; ohne Bestaetigung bis zum naechsten: schliessen."""
        await asyncio.sleep(abstand * self._zufall())
        self._ack = True
        try:
            while True:
                if not self._ack:
                    log.warning("Gateway: keine Antwort auf den Herzschlag, verbinde neu")
                    await ws.close(SELBST_ZU)
                    return
                self._ack = False
                await ws.send(json.dumps({"op": 1, "d": self._seq}))
                await asyncio.sleep(abstand)
        except ConnectionClosed:
            return  # das Ende der Verbindung wertet `_eine_verbindung` aus


def _abstand(hallo: object) -> float:
    """Herzschlag-Abstand in Sekunden aus Hello (op 10); ValueError, wenn es kein Hello ist."""
    d = hallo.get("d") if isinstance(hallo, dict) and hallo.get("op") == 10 else None
    abstand = d.get("heartbeat_interval") if isinstance(d, dict) else None
    if not isinstance(abstand, (int, float)) or isinstance(abstand, bool) or abstand <= 0:
        raise ValueError("hello")
    return float(abstand) / 1000

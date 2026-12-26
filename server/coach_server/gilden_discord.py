"""Discord-Zugriff fuer "Gilde anmelden": OAuth2 Code-Grant mit PKCE (S256), einmal als Anmeldung
(`identify guilds`), einmal als Bot hinzufuegen (`bot identify guilds`).

Den Server, zu dem der Bot kam, nimmt der Server nur aus der Token-Antwort, nie aus der
Rueckleitung (`guild_id` ist dort nur ein Hinweis). Admin heisst Besitzer oder ADMINISTRATOR;
MANAGE_GUILD reicht nicht.
"""

from __future__ import annotations

import base64
import hashlib
import logging
from dataclasses import dataclass, field
from urllib.parse import urlencode, urlparse

import httpx

from coach_server.bot import BotKonfig
from coach_server.identitaet import DISCORD_ID_MUSTER, SERVERLISTE_SEITE
from coach_server.konfig import DiscordKonfig

log = logging.getLogger("coach_server")
ADMINISTRATOR = 1 << 3
TEXTKANAL = 0
SCOPES_ANMELDEN = "identify guilds"
SCOPES_BOT = "bot identify guilds"
RUECKLEITUNG = "/gilde/discord"
# Laengste Discord-Servernamen (100 Zeichen); laenger kommt von Discord nicht.
NAME_MAX = 100


@dataclass(frozen=True)
class Server:
    """Ein Eintrag der Serverliste: Name und ob die Person dort Admin im Sinne dieses Moduls ist."""

    name: str
    nachweis: str | None  # "besitzer", "administrator" oder None


@dataclass(frozen=True)
class Anmeldung:
    """Ergebnis eines Code-Tauschs. `bot_server`: Nummer und Name aus der Token-Antwort, nur beim
    Bot-Weg. `server` ist die Serverliste (nur im Arbeitsspeicher, danach verwerfen)."""

    discord_id: str
    name: str
    server: dict[str, Server] = field(repr=False)
    bot_server: tuple[str, str] | None = None


class DiscordFehler(Exception):
    """Discord hat die Anmeldung nicht bestaetigt oder antwortet unerwartet."""


def nachweis(eintrag: dict) -> str | None:
    """Admin-Nachweis aus einem Eintrag von `/users/@me/guilds`: besitzer, administrator, None."""
    if eintrag.get("owner") is True:
        return "besitzer"
    try:
        rechte = int(str(eintrag.get("permissions", "0")))
    except ValueError:
        return None
    return "administrator" if rechte & ADMINISTRATOR else None


def _challenge(verifier: str) -> str:
    """PKCE-Challenge (S256) zum Verifier."""
    summe = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(summe).rstrip(b"=").decode()


class GildenDiscord:
    """Discord-Aufrufe der Gilden-Anmeldung; `bot` (Bot-Token) braucht nur `bot_entfernen`."""

    def __init__(
        self,
        konfig: DiscordKonfig,
        oeffentliche_url: str,
        bot: BotKonfig | None,
        http: httpx.Client | None = None,
    ):
        self._k = konfig
        self._bot = bot
        self._rueck = f"{oeffentliche_url}{RUECKLEITUNG}"
        self._http = http or httpx.Client(timeout=10)

    @property
    def anmeldeseite(self) -> str:
        """Herkunft der Discord-Anmeldeseite (fuer `form-action` der Gilden-Seiten)."""
        teile = urlparse(self._k.authorize_url)
        return f"{teile.scheme}://{teile.netloc}"

    def login_url(self, state: str, verifier: str) -> str:
        """Discord-Anmeldung mit `identify guilds` (Antrag, Admin-Nachweis)."""
        return self._url(state, verifier, SCOPES_ANMELDEN, {})

    def bot_url(self, state: str, verifier: str, server_id: str, rechte: int) -> str:
        """Bot hinzufuegen: Server vorgewaehlt und gesperrt, Rechte aus der Konfiguration."""
        zusatz = {"permissions": str(rechte), "guild_id": server_id, "disable_guild_select": "true"}
        return self._url(state, verifier, SCOPES_BOT, zusatz)

    def _url(self, state: str, verifier: str, scopes: str, zusatz: dict) -> str:
        abfrage = {
            "client_id": self._k.client_id,
            "redirect_uri": self._rueck,
            "response_type": "code",
            "scope": scopes,
            "state": state,
            "code_challenge": _challenge(verifier),
            "code_challenge_method": "S256",
            **zusatz,
        }
        return f"{self._k.authorize_url}?{urlencode(abfrage)}"

    def ermitteln(self, code: str, verifier: str) -> Anmeldung:
        """Tauscht den Code; liest Nutzer, Serverliste und (Bot-Weg) den Server aus dem Token."""
        try:
            antwort = self._http.post(
                f"{self._k.api_basis}/oauth2/token",
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": self._rueck,
                    "code_verifier": verifier,
                    "client_id": self._k.client_id,
                    "client_secret": self._k.client_secret,
                },
            )
            if antwort.status_code != 200:
                raise DiscordFehler("token")
            token = antwort.json()
            kopf = {"Authorization": f"Bearer {token['access_token']}"}
            nutzer = self._http.get(f"{self._k.api_basis}/users/@me", headers=kopf)
            liste = self._http.get(
                f"{self._k.api_basis}/users/@me/guilds",
                params={"limit": SERVERLISTE_SEITE},
                headers=kopf,
            )
            if nutzer.status_code != 200 or liste.status_code != 200:
                raise DiscordFehler("nutzer")
            daten = nutzer.json()
            discord_id = str(daten.get("id", ""))
            if not DISCORD_ID_MUSTER.fullmatch(discord_id):
                raise DiscordFehler("nutzer")
            name = str(daten.get("global_name") or daten.get("username") or "")
            return Anmeldung(discord_id, name, _serverliste(liste.json()), _bot_server(token))
        except (httpx.HTTPError, KeyError, ValueError, TypeError, AttributeError) as fehler:
            raise DiscordFehler("anbieter") from fehler

    def bot_entfernen(self, server_id: str) -> bool:
        """Der Bot verlaesst einen Server (abgelehnte Gilde, falscher Server); True bei Erfolg.

        `DELETE /users/@me/guilds/{id}` mit dem Bot-Token; 404 heisst, er ist schon weg.
        """
        if self._bot is None or not DISCORD_ID_MUSTER.fullmatch(server_id):
            return False
        try:
            antwort = self._http.delete(
                f"{self._bot.api_basis}/users/@me/guilds/{server_id}",
                headers={"Authorization": f"Bot {self._bot.token}"},
            )
        except httpx.HTTPError as fehler:
            log.warning(
                "Gilde: Bot konnte einen Server nicht verlassen (%s)", type(fehler).__name__
            )
            return False
        if antwort.status_code not in (204, 404):
            log.warning(
                "Gilde: Bot verlaesst Server nicht, Discord antwortet mit %s", antwort.status_code
            )
            return False
        return True


class BotDiscord:
    """REST-Aufrufe des Bots fuer die Gilden-Verwaltung; Fehler werden zu None (die Route sagt
    dann "Discord gerade nicht erreichbar")."""

    def __init__(self, bot: BotKonfig, http: httpx.Client | None = None):
        self._bot = bot
        self._http = http or httpx.Client(timeout=10)

    def _get(self, pfad: str) -> object | None:
        try:
            antwort = self._http.get(
                f"{self._bot.api_basis}{pfad}", headers={"Authorization": f"Bot {self._bot.token}"}
            )
            return antwort.json() if antwort.status_code == 200 else None
        except (httpx.HTTPError, ValueError) as fehler:
            log.warning("Gilde: Discord-Abruf fehlgeschlagen (%s)", type(fehler).__name__)
            return None

    def rollen(self, server_id: str) -> list[dict] | None:
        """Rollen des Servers (Nummer, Name) ohne @everyone und ohne Rollen von Bots."""
        daten = self._get(f"/guilds/{server_id}/roles")
        if not isinstance(daten, list):
            return None
        return [
            {"id": str(r["id"]), "name": str(r.get("name") or "")[:NAME_MAX]}
            for r in daten
            if isinstance(r, dict)
            and DISCORD_ID_MUSTER.fullmatch(str(r.get("id", "")))
            and str(r["id"]) != server_id
            and not r.get("managed")
        ]

    def kanaele(self, server_id: str) -> list[dict] | None:
        """Textkanaele mit Name und ob @everyone sie nicht sehen kann (`privat`)."""
        rollen = self._get(f"/guilds/{server_id}/roles")
        kanaele = self._get(f"/guilds/{server_id}/channels")
        if not isinstance(rollen, list) or not isinstance(kanaele, list):
            return None
        jeder = next(
            (r for r in rollen if isinstance(r, dict) and str(r.get("id")) == server_id), None
        )
        if jeder is None:
            return None
        grund = _zahl(jeder.get("permissions"))
        return [
            {
                "id": str(k["id"]),
                "name": str(k.get("name") or "")[:NAME_MAX],
                "privat": _privat(grund, k, server_id),
            }
            for k in kanaele
            if isinstance(k, dict)
            and k.get("type") == TEXTKANAL
            and DISCORD_ID_MUSTER.fullmatch(str(k.get("id", "")))
        ]

    def kanal_privat(self, server_id: str, kanal_id: str) -> bool | None:
        """Ob der Kanal zu diesem Server gehoert und @everyone ihn nicht sieht; None: unbekannt."""
        liste = self.kanaele(server_id)
        if liste is None:
            return None
        return any(k["id"] == kanal_id and k["privat"] for k in liste)

    def direkt_kanal(self, discord_id: str) -> str | None:
        """Kanal fuer eine Direktnachricht an diese Person (`POST /users/@me/channels`)."""
        if not DISCORD_ID_MUSTER.fullmatch(discord_id):
            return None
        try:
            antwort = self._http.post(
                f"{self._bot.api_basis}/users/@me/channels",
                headers={"Authorization": f"Bot {self._bot.token}"},
                json={"recipient_id": discord_id},
            )
            nummer = str(antwort.json().get("id", "")) if antwort.status_code == 200 else ""
        except (httpx.HTTPError, ValueError, AttributeError) as fehler:
            log.warning("Gilde: Direktnachricht nicht moeglich (%s)", type(fehler).__name__)
            return None
        return nummer if DISCORD_ID_MUSTER.fullmatch(nummer) else None


def _zahl(wert: object) -> int:
    """Rechte-Bits von Discord (als Text) als Zahl; Unlesbares zaehlt als 0."""
    try:
        return int(str(wert))
    except ValueError:
        return 0


def _privat(grund: int, kanal: dict, server_id: str) -> bool:
    """Ob @everyone den Kanal nicht sehen kann; dieselbe Rechnung wie das Bot-Gateway."""
    from coach_server.gilden_bot import kanal_oeffentlich  # gilden_bot laedt die Gilden-Module

    return not kanal_oeffentlich(grund, kanal.get("permission_overwrites") or [], server_id)


def _serverliste(liste: object) -> dict[str, Server]:
    """Serverliste als Nummer -> Server; unlesbare Eintraege fallen weg."""
    if not isinstance(liste, list):
        raise DiscordFehler("gilden")
    ergebnis = {}
    for eintrag in liste:
        if not isinstance(eintrag, dict):
            continue
        nummer = str(eintrag.get("id", ""))
        if DISCORD_ID_MUSTER.fullmatch(nummer):
            ergebnis[nummer] = Server(str(eintrag.get("name") or "")[:NAME_MAX], nachweis(eintrag))
    return ergebnis


def _bot_server(token: dict) -> tuple[str, str] | None:
    """Nummer und Name des Servers, zu dem der Bot kam (nur in der Token-Antwort des Bot-Wegs)."""
    gilde = token.get("guild")
    if not isinstance(gilde, dict):
        return None
    nummer = str(gilde.get("id", ""))
    if not DISCORD_ID_MUSTER.fullmatch(nummer):
        return None
    return nummer, str(gilde.get("name") or "")[:NAME_MAX]

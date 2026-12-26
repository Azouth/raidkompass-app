"""Wer meldet sich an, und in welchen unserer Gilden ist die Person laut Discord?

Zurueck kommt nur der Schnitt mit den aktiven Gilden: `gilden` (Mitglied) und `ohne` (sicher
nicht). Serverliste und Rollen-IDs bleiben in dieser Funktion, Discord-Tokens werden verworfen.
Ohne `gilden.an` zaehlt nur die Heimat.
"""

from __future__ import annotations

import base64
import hashlib
import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass, replace
from urllib.parse import urlencode

import httpx

from coach_server.eingabe import KENNUNG_MUSTER
from coach_server.konfig import DiscordKonfig

DISCORD_ID_MUSTER = re.compile(r"[0-9]{1,25}")
SCOPES = "identify guilds.members.read"
SCOPES_GILDEN = "identify guilds guilds.members.read"
# Groesste Seite von `/users/@me/guilds`. Kommt eine volle Seite, ist die Liste vielleicht
# unvollstaendig: dann kein Austritt.
SERVERLISTE_SEITE = 200
# Testformular: hoechstens so viele Server-IDs (wie eine volle Discord-Seite).
TEST_GILDEN_MAX = SERVERLISTE_SEITE


@dataclass(frozen=True)
class Identitaet:
    """Ergebnis der Anmeldung. Eine Gilde, ueber die Discord nichts Sicheres sagt (Fehler, fehlende
    Pflichtrolle), steht weder in `gilden` noch in `ohne`.
    """

    discord_id: str
    name: str
    gilden: frozenset[str] = frozenset()
    ohne: frozenset[str] = frozenset()
    # (Gilde, Rolle): gefragte Rollen, die die Person hat; `rollen_bekannt`: Gilden mit Antwort.
    rollen: frozenset[tuple[str, str]] = frozenset()
    rollen_bekannt: frozenset[str] = frozenset()

    @property
    def ist_mitglied(self) -> bool:
        """Ob die Person in mindestens einer aktiven Gilde ist (sonst kein Login)."""
        return bool(self.gilden)


class IdentitaetFehler(Exception):
    """Die Anmeldung beim Anbieter ist gescheitert (Code ungueltig, Anbieter nicht erreichbar)."""


def _schnitt(discord_id: str, name: str, server: set[str], aktive: Collection[str]) -> Identitaet:
    """Identitaet aus einer vollstaendigen Serverliste: nur der Schnitt mit `aktive` bleibt."""
    aktiv = frozenset(aktive)
    return Identitaet(discord_id, name, aktiv & server, aktiv - server)


class TestIdentitaet:
    """Formular-Anmeldung fuer lokale Tests; nie ausserhalb von localhost aktiv (siehe `konfig`)."""

    modus = "test"

    def __init__(self, oeffentliche_url: str, heimat: str = "0"):
        self._basis = oeffentliche_url
        self._heimat = heimat

    def login_url(self, ticket, code: str, state: str) -> str:
        """Adresse, zu der `/auth/login` weiterleitet: das Testformular mit dem Code."""
        return f"{self._basis}/auth/test?{urlencode({'code': code})}"

    def ermitteln(
        self,
        discord_id: str,
        name: str,
        mitglied: bool,
        aktive: Collection[str],
        serverliste: str | None = None,
        rollen: str | None = None,
        rollen_fragen: Mapping[str, frozenset[str]] | None = None,
    ) -> Identitaet:
        """Identitaet aus den Formularfeldern; ungueltige Kennungen sind ein Fehler.

        `serverliste` (Server-IDs, "-" fuer keine) und `rollen` spielen die Discord-Antworten im
        Test nach.
        """
        if not KENNUNG_MUSTER.fullmatch(discord_id or ""):
            raise IdentitaetFehler("discord_id")
        if serverliste is not None:
            # "-" steht fuer eine leere Liste (in keinem Server), ein leeres Feld fuer "kein Wert".
            server = {s.strip() for s in serverliste.split(",")} - {"", "-"}
            if len(server) > TEST_GILDEN_MAX or not all(
                DISCORD_ID_MUSTER.fullmatch(s) for s in server
            ):
                raise IdentitaetFehler("gilden")
            ident = _schnitt(discord_id, name, server, aktive)
            hat = {r.strip() for r in (rollen or "").split(",")} - {""}
            if not all(DISCORD_ID_MUSTER.fullmatch(r) for r in hat):
                raise IdentitaetFehler("rollen")
            gefragt = {g: f for g, f in (rollen_fragen or {}).items() if g in ident.gilden}
            return replace(
                ident,
                rollen=frozenset((g, r) for g, f in gefragt.items() for r in f & hat),
                rollen_bekannt=frozenset(gefragt),
            )
        heimat = frozenset({self._heimat}) & frozenset(aktive)
        if mitglied:
            return Identitaet(discord_id, name, heimat)
        return Identitaet(discord_id, name, ohne=heimat)


class DiscordIdentitaet:
    """Discord-OAuth2 mit PKCE; `http` ist austauschbar (Tests: `httpx.MockTransport`)."""

    modus = "discord"

    def __init__(
        self,
        konfig: DiscordKonfig,
        oeffentliche_url: str,
        http: httpx.Client | None = None,
        mehrere_gilden: bool = False,
    ):
        self._k = konfig
        self._redirect = f"{oeffentliche_url}/auth/discord/callback"
        self._http = http or httpx.Client(timeout=10)
        self._mehrere = mehrere_gilden

    @property
    def scopes(self) -> str:
        """Discord-Rechte der Anmeldung: `guilds` nur mit mehreren Gilden (Schalter)."""
        return SCOPES_GILDEN if self._mehrere else SCOPES

    def login_url(self, ticket, code: str, state: str) -> str:
        """Discord-Adresse mit State und PKCE-Challenge des Tickets."""
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(ticket["pkce_verifier"].encode()).digest())
            .rstrip(b"=")
            .decode()
        )
        abfrage = {
            "client_id": self._k.client_id,
            "redirect_uri": self._redirect,
            "response_type": "code",
            "scope": self.scopes,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        return f"{self._k.authorize_url}?{urlencode(abfrage)}"

    def ermitteln(
        self,
        code: str,
        pkce_verifier: str,
        aktive: Collection[str],
        rollen_fragen: Mapping[str, frozenset[str]] | None = None,
        rollen_max: int = 5,
    ) -> Identitaet:
        """Tauscht den Code gegen ein Token, liest Nutzer und Gilden (und die gefragten Rollen),
        verwirft das Token."""
        try:
            antwort = self._http.post(
                f"{self._k.api_basis}/oauth2/token",
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": self._redirect,
                    "code_verifier": pkce_verifier,
                    "client_id": self._k.client_id,
                    "client_secret": self._k.client_secret,
                },
            )
            if antwort.status_code != 200:
                raise IdentitaetFehler("token")
            kopf = {"Authorization": f"Bearer {antwort.json()['access_token']}"}
            nutzer = self._http.get(f"{self._k.api_basis}/users/@me", headers=kopf)
            if nutzer.status_code != 200:
                raise IdentitaetFehler("nutzer")
            daten = nutzer.json()
            discord_id = str(daten.get("id", ""))
            if not DISCORD_ID_MUSTER.fullmatch(discord_id):
                raise IdentitaetFehler("nutzer")
            name = daten.get("global_name") or daten.get("username") or ""
            if self._mehrere:
                ident = self._pflichtrolle(
                    kopf, self._aus_serverliste(kopf, discord_id, name, aktive)
                )
                return self._gildenrollen(kopf, ident, rollen_fragen or {}, rollen_max)
            return self._nur_heimat(kopf, discord_id, name, aktive)
        except (httpx.HTTPError, KeyError, ValueError, TypeError, AttributeError) as fehler:
            raise IdentitaetFehler("anbieter") from fehler

    def _aus_serverliste(
        self, kopf: dict, discord_id: str, name: str, aktive: Collection[str]
    ) -> Identitaet:
        """Ein Abruf `/users/@me/guilds`; nur der Schnitt mit den aktiven Gilden bleibt."""
        antwort = self._http.get(
            f"{self._k.api_basis}/users/@me/guilds",
            params={"limit": SERVERLISTE_SEITE},
            headers=kopf,
        )
        if antwort.status_code != 200:
            raise IdentitaetFehler("gilden")
        liste = antwort.json()
        server = {str(g["id"]) for g in liste}
        if not all(DISCORD_ID_MUSTER.fullmatch(s) for s in server):
            raise IdentitaetFehler("gilden")
        ident = _schnitt(discord_id, name, server, aktive)
        if len(liste) >= SERVERLISTE_SEITE:
            # Vielleicht fehlt eine Seite: was nicht in der Liste steht, ist kein sicherer Austritt.
            return Identitaet(discord_id, name, ident.gilden)
        return ident

    def _gildenrollen(
        self, kopf: dict, ident: Identitaet, fragen: Mapping[str, frozenset[str]], maximal: int
    ) -> Identitaet:
        """Rollen der Person in den Gilden mit Rollen-Regel (je ein Abruf `/member`, hoechstens
        `maximal`). Nur gefragte Rollen bleiben; ohne Antwort ist die Gilde nicht bekannt."""
        rollen: set[tuple[str, str]] = set()
        bekannt: set[str] = set()
        for gilde in sorted(g for g in fragen if g in ident.gilden)[:maximal]:
            antwort = self._http.get(
                f"{self._k.api_basis}/users/@me/guilds/{gilde}/member", headers=kopf
            )
            if antwort.status_code != 200:
                continue
            hat = {str(r) for r in antwort.json().get("roles", [])}
            rollen |= {(gilde, r) for r in fragen[gilde] & hat}
            bekannt.add(gilde)
        return replace(ident, rollen=frozenset(rollen), rollen_bekannt=frozenset(bekannt))

    def _nur_heimat(
        self, kopf: dict, discord_id: str, name: str, aktive: Collection[str]
    ) -> Identitaet:
        """Nur die Heimat ueber `/member`: 200 Treffer, 404 sicher kein Mitglied, jede andere
        Antwort weder noch (kein Login, aber auch kein Austritt).
        """
        heimat = self._k.guild_id
        if heimat not in aktive:
            return Identitaet(discord_id, name)
        mitglied = self._mitglied_abfragen(kopf)
        if mitglied.status_code == 200:
            treffer = frozenset({heimat}) if self._rolle_reicht(mitglied) else frozenset()
            return Identitaet(discord_id, name, treffer)
        if mitglied.status_code == 404:
            return Identitaet(discord_id, name, ohne=frozenset({heimat}))
        return Identitaet(discord_id, name)

    def _mitglied_abfragen(self, kopf: dict) -> httpx.Response:
        """`/users/@me/guilds/{heimat}/member` (Rollen der Person im Heimat-Discord)."""
        return self._http.get(
            f"{self._k.api_basis}/users/@me/guilds/{self._k.guild_id}/member", headers=kopf
        )

    def _rolle_reicht(self, mitglied: httpx.Response) -> bool:
        """Ob die `/member`-Antwort die Pflichtrolle zeigt (ohne Pflichtrolle immer). Die
        Rollen-IDs bleiben in dieser Funktion."""
        if self._k.rolle_id is None:
            return True
        rollen = mitglied.json().get("roles", []) if mitglied.status_code == 200 else []
        return self._k.rolle_id in {str(r) for r in rollen}

    def _pflichtrolle(self, kopf: dict, ident: Identitaet) -> Identitaet:
        """Mit `DISCORD_ROLLE_ID` zaehlt die Heimat nur mit dieser Rolle als Treffer (ein
        zusaetzlicher Abruf, nur dann)."""
        heimat = self._k.guild_id
        if self._k.rolle_id is None or heimat not in ident.gilden:
            return ident
        if self._rolle_reicht(self._mitglied_abfragen(kopf)):
            return ident
        return replace(ident, gilden=ident.gilden - {heimat})

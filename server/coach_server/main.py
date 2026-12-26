"""Zusammenbau des Servers: Dienste, Router, Fehlerformat, Sicherheitskoepfe, Lebenszyklus.

`app_bauen` bekommt Uhr, Identitaet und arcdps-Abruf von aussen, damit Tests ohne Netz laufen.
Mit `LOGIN_MODUS=aus` antwortet jede Anmeldung mit 503 `nicht_eingerichtet`. Das Bot-Gateway
laeuft im selben Prozess, weil ein Austritt sofort die Live-Verbindungen treffen muss.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable
from contextlib import asynccontextmanager
from functools import partial

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from coach_server import (
    abende,
    admin,
    auth,
    entscheidungen,
    gilden_seiten,
    gilden_verwaltung,
    glocke,
    guides,
    hilfe,
    interaktion,
    konto,
    live_kanal,
    meldungen,
    ohne_gilde,
    seiten,
    termine_routen,
    tickets,
    wingman_spiegel,
)
from coach_server.anmeldung import Anmeldung
from coach_server.arcdps import version_holen
from coach_server.begrenzer import Begrenzer
from coach_server.bildwerk import BildWerk
from coach_server.bot import LeitstandBot
from coach_server.bremse import Bremse
from coach_server.datenbank import Datenbank
from coach_server.dienste import ApiFehler, Dienste
from coach_server.ereignisse import Ereignisse
from coach_server.gateway import Gateway
from coach_server.gilden_bot import DiscordStand, GildenBot
from coach_server.gilden_discord import BotDiscord, GildenDiscord
from coach_server.hilfe_daten import beim_start_beenden
from coach_server.hilfe_tickets import HilfeTickets
from coach_server.identitaet import DiscordIdentitaet, TestIdentitaet
from coach_server.konfig import Konfig
from coach_server.live import Live
from coach_server.login_tickets import LoginTickets
from coach_server.spezialisierungen import Spezialisierungen, gespeichert_laden
from coach_server.takt import Takt
from coach_server.termin_schreiber import TerminSchreiber
from coach_server.uhr import Uhr
from coach_server.wingman_spiegel import Abruf, WingmanSpiegel

# Jede Antwort bekommt die strenge CSP der Browser-Seiten, auch kuenftige Routen; Seiten mit eigener
# CSP behalten sie (`setdefault`).
SICHERHEITSKOEPFE = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": seiten.SEITEN_KOPF["Content-Security-Policy"],
}
# Alle Wege der Anmeldung (App und Browser); im Modus `aus` antworten sie mit "nicht eingerichtet".
LOGIN_PFADE = ("/auth/", "/v1/auth/")


def dienste_bauen(
    konfig: Konfig,
    uhr: Uhr | None,
    identitaet,
    gilden_discord: GildenDiscord | None = None,
    discord_http: httpx.AsyncClient | None = None,
    bot_discord: BotDiscord | None = None,
) -> Dienste:
    """Erzeugt alle Dienste in der richtigen Reihenfolge. `gilden_discord`, `discord_http` und
    `bot_discord` ersetzen in Tests die Discord-Zugriffe.
    """
    d = Dienste()
    d.konfig = konfig
    d.uhr = uhr or Uhr()
    d.db = Datenbank(
        konfig.datenbank,
        konfig.datenbank_schluessel,
        konfig.heimat,
        konfig.sicherung_empfaenger,
        konfig.datenbank.parent / konfig.betrieb["sicherung"]["ordner"],
    )
    d.begrenzer = Begrenzer(d.uhr)
    d.anmeldung = Anmeldung(d)
    d.login = LoginTickets(d)
    d.ereignisse = Ereignisse(d)
    d.live = Live(d)
    d.bot = LeitstandBot(
        konfig.bot,
        d.begrenzer,
        konfig.betrieb["bot"]["je_minute"],
        d.db,
        d.uhr,
        admins=konfig.admin_discord_ids,
        heimat=konfig.heimat.discord_guild_id,
    )
    d.hilfe_tickets = HilfeTickets(d)
    if identitaet is not None:
        d.identitaet = identitaet
    elif konfig.login_modus == "discord":
        d.identitaet = DiscordIdentitaet(
            konfig.discord,
            konfig.oeffentliche_url,
            mehrere_gilden=konfig.betrieb["gilden"]["an"],
        )
    elif konfig.login_modus == "test":
        d.identitaet = TestIdentitaet(konfig.oeffentliche_url, konfig.heimat.discord_guild_id)
    else:
        # LOGIN_MODUS=aus: es gibt keinen Anmeldeweg; die Middleware `login_aus` haelt alle
        # Anmeldepfade vorher an. Nie auf das Testformular zurueckfallen.
        d.identitaet = None
    d.spezialisierungen = Spezialisierungen.aus_datei()
    gespeichert_laden(d.spezialisierungen, konfig.datenbank.parent)  # Stand nach dem Auffrischen
    d.gilden_discord = gilden_discord
    if gilden_discord is None and konfig.discord is not None:
        d.gilden_discord = GildenDiscord(konfig.discord, konfig.oeffentliche_url, konfig.bot)
    d.bot_discord = bot_discord
    if bot_discord is None and konfig.bot is not None:
        d.bot_discord = BotDiscord(konfig.bot)
    d.discord_stand = DiscordStand(d.uhr, konfig.betrieb["gilden"]["bestaetigung_max_min"])
    d.gilden_bot = GildenBot(d, discord_http)
    return d


def gateway_bauen(d: Dienste) -> Gateway | None:
    """Das Bot-Gateway, wenn `gilden.an` gilt und ein Bot-Token da ist; sonst None. Ohne Token
    bleiben Gilden mit Bot gesperrt (nie bestaetigt), das steht im Protokoll.
    """
    if not d.betrieb["gilden"]["an"]:
        return None
    bot = d.konfig.bot
    if bot is None:
        logging.getLogger("coach_server").warning(
            "Bot-Gateway aus: kein DISCORD_BOT_TOKEN; Gilden mit Bot bleiben gesperrt"
        )
        return None
    if d.gilden_bot.http is None:
        d.gilden_bot.http = httpx.AsyncClient(timeout=10)
    return Gateway(bot.token, d.gilden_bot, d.gilden_bot.http, bot.api_basis, d.betrieb["gateway"])


def app_bauen(
    konfig: Konfig,
    uhr: Uhr | None = None,
    identitaet=None,
    arcdps_abruf: Callable[[], str | None] | None = None,
    mit_takt: bool = True,
    wingman_abruf: Abruf | None = None,
    gilden_discord: GildenDiscord | None = None,
    discord_http: httpx.AsyncClient | None = None,
    bot_discord: BotDiscord | None = None,
) -> FastAPI:
    """Baut die FastAPI-Anwendung. `arcdps_abruf`, `wingman_abruf`, `gilden_discord`, `discord_http`
    und `bot_discord` ersetzen in Tests die Abrufe bei deltaconnected und Wingman und die
    Discord-Zugriffe.
    """
    d = dienste_bauen(
        konfig, uhr, identitaet, gilden_discord, discord_http=discord_http, bot_discord=bot_discord
    )
    d.wingman = WingmanSpiegel(
        konfig.datenbank.parent / konfig.betrieb["wingman"]["ordner"],
        konfig.wingman_quelle,
        konfig.betrieb,
        wingman_abruf,
        lambda: d.uhr.jetzt().timestamp(),
    )
    url = konfig.betrieb.get("arcdps_version_url")
    if arcdps_abruf is None and url:
        arcdps_abruf = partial(version_holen, url, konfig.betrieb["arcdps_timeout_s"])
    takt = Takt(d, arcdps_abruf)
    # Discord-Posts der Termine: Bilder im eigenen Arbeitsprozess, der erst beim ersten Bild
    # startet.
    termine_cfg = konfig.betrieb["termine"]
    schreiber = TerminSchreiber(d, BildWerk(termine_cfg["bild_zoom"], termine_cfg["bild_zeit_s"]))
    d.termin_post = schreiber.anstossen

    @asynccontextmanager
    async def lebenszyklus(app: FastAPI):
        # Startreihenfolge: erst Loeschungen und Rechteentzuege wiederholen, dann Fristen, erst
        # danach HTTP, Pushes und Bot-Jobs. Bis der Discord-Abgleich fertig ist, gelten
        # Mitgliedschaften als unbestaetigt.
        await konto.loeschliste_anwenden(d)
        takt.bereinigen()
        beim_start_beenden(d)
        await abende.auto_beenden(d)
        aufgabe = asyncio.create_task(takt.schleife()) if mit_takt else None
        d.gateway = gateway_bauen(d)
        gateway = asyncio.create_task(d.gateway.laufen()) if d.gateway else None
        yield
        if gateway:
            d.gateway.stoppen()  # schliesst die Verbindung sauber; sonst nach 5 s abbrechen
            with contextlib.suppress(asyncio.CancelledError, TimeoutError):
                await asyncio.wait_for(gateway, 5)
            await d.gilden_bot.warten()
            await d.gilden_bot.http.aclose()
        if aufgabe:
            aufgabe.cancel()
        await d.live.alle_schliessen(1001)
        await d.ereignisse.schreiben()
        await takt.statuskarte.warten()
        await takt.patchnotes.warten()
        await d.bot.warten()
        await schreiber.schliessen()
        await d.hilfe_tickets.warten()

    # Keine automatische Dokumentationsseite: sie wuerde die Schnittstelle unnoetig vorfuehren.
    app = FastAPI(lifespan=lebenszyklus, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.dienste = d
    app.state.takt = takt
    app.state.termin_schreiber = schreiber
    for router in (
        auth.router,
        konto.router,
        entscheidungen.router,
        admin.router,
        gilden_seiten.router,
        gilden_seiten.admin_router,
        ohne_gilde.router,
        ohne_gilde.admin_router,
        gilden_verwaltung.router,
        gilden_verwaltung.admin_router,
        glocke.router,
        tickets.router,
        hilfe.router,
        guides.router,
        guides.admin_router,
        abende.router,
        meldungen.router,
        termine_routen.router,
        termine_routen.admin_router,
        live_kanal.router,
        interaktion.router,
        seiten.router,
        wingman_spiegel.router,
    ):
        app.include_router(router)

    @app.exception_handler(ApiFehler)
    async def api_fehler(_: Request, fehler: ApiFehler) -> JSONResponse:
        return JSONResponse({**fehler.zusatz, "fehler": fehler.code}, status_code=fehler.status)

    @app.exception_handler(RequestValidationError)
    async def ungueltig(_: Request, __: RequestValidationError) -> JSONResponse:
        return JSONResponse({"fehler": "ungueltig"}, status_code=422)

    @app.exception_handler(Exception)
    async def unerwartet(_: Request, __: Exception) -> JSONResponse:
        # Keine Python-Fehlertexte nach aussen; die Einzelheiten stehen im Protokoll des Servers.
        return JSONResponse({"fehler": "intern"}, status_code=500)

    @app.exception_handler(StarletteHTTPException)
    async def http_fehler(_: Request, fehler: StarletteHTTPException) -> JSONResponse:
        code = {404: "nicht_gefunden", 405: "methode_nicht_erlaubt"}.get(
            fehler.status_code, "fehler"
        )
        return JSONResponse({"fehler": code}, status_code=fehler.status_code)

    if konfig.login_modus == "aus":

        @app.middleware("http")
        async def login_aus(request: Request, call_next):
            if request.url.path.startswith(LOGIN_PFADE):
                return JSONResponse({"fehler": "nicht_eingerichtet"}, status_code=503)
            return await call_next(request)

    # Innerhalb von `koepfe`: auch die 429 der Bremse traegt die Sicherheitskoepfe.
    app.add_middleware(Bremse, dienste=d)

    @app.middleware("http")
    async def koepfe(request: Request, call_next):
        antwort = await call_next(request)
        for name, wert in SICHERHEITSKOEPFE.items():
            antwort.headers.setdefault(name, wert)
        if request.url.path.startswith("/v1/"):
            antwort.headers.setdefault("Cache-Control", "no-store")
        return antwort

    return app

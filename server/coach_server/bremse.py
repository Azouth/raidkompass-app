"""Globale Bremse je Absender ueber alle Routen, auch fuer Anfragen ohne Anmeldung, 404 und 405, die
die Grenzen je Route nicht zaehlen.

Gezaehlt wird je IPv4-Adresse oder IPv6-/64-Netz im Minutenfenster, nur im Speicher; darueber 429
mit `Retry-After`. Hinter Caddy zaehlt die Adresse aus `X-Forwarded-For`, aber nur von Caddy.
Werte in `betrieb.json` unter `bremse`.
"""

from __future__ import annotations

import logging
import math

from fastapi.responses import JSONResponse
from starlette.requests import HTTPConnection
from starlette.types import ASGIApp, Receive, Scope, Send

from coach_server.dienste import Dienste
from coach_server.eingabe import absender, absender_netz
from coach_server.seiten import ansicht, seite

log = logging.getLogger("coach_server")
FENSTER_S = 60
# Schliesscode fuer den Live-Kanal: "Try Again Later" (RFC 6455, IANA-Liste).
SPAETER = 1013


class Bremse:
    """ASGI-Middleware: zaehlt HTTP und WebSocket je Absender, bremst ueber `bremse.je_min`."""

    def __init__(self, app: ASGIApp, dienste: Dienste):
        self.app = app
        self.d = dienste
        self._abgelehnt = 0
        self._gemeldet_um: float | None = None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        cfg = self.d.betrieb["bremse"]
        wer = absender_netz(absender(HTTPConnection(scope)))
        if scope["path"] in cfg["ausnahmen"] or self.d.begrenzer.erlaubt(
            "bremse", wer, cfg["je_min"], FENSTER_S
        ):
            await self.app(scope, receive, send)
            return
        self._melden()
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": SPAETER})
            return
        warten = str(max(1, math.ceil(self.d.begrenzer.wartezeit("bremse", wer, FENSTER_S))))
        if scope["path"].startswith("/v1/"):
            antwort = JSONResponse({"fehler": "zu_viele_anfragen"}, status_code=429)
        else:
            a = ansicht(HTTPConnection(scope), self.d.betrieb)
            antwort = seite(a, a.t("seite.zu_viele_titel"), a.t("seite.warte_kurz"), 429)
        antwort.headers["Retry-After"] = warten
        await antwort(scope, receive, send)

    def _melden(self) -> None:
        """Zaehlt eine Ablehnung; hoechstens eine Warnung je Minute, nie mit Adresse."""
        self._abgelehnt += 1
        jetzt = self.d.uhr.jetzt().timestamp()
        if self._gemeldet_um is None or jetzt - self._gemeldet_um >= FENSTER_S:
            log.warning("Bremse je Absender: %d Anfragen abgelehnt", self._abgelehnt)
            self._abgelehnt, self._gemeldet_um = 0, jetzt

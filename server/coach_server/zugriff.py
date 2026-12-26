"""Zentrale Rechtepruefung jeder angemeldeten Anfrage. Der Server prueft alles Schuetzenswerte
selbst, die Oberflaeche sperrt nur zusaetzlich.

Die Annotationen stehen in der Signatur einer Route: `Kontozugang`, `Angemeldet`, `InGilde`,
`RaidLeadInGilde`, `Betreiber`, `recht_noetig("<recht>")`. Fremde Gilde: 404, Pause: 403
`recht_pausiert`.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from functools import cache
from typing import Annotated

from fastapi import Depends, Path, Query, Request
from starlette.requests import HTTPConnection

from coach_server import gilden, rechte
from coach_server.anmeldung import Mitglied
from coach_server.dienste import ApiFehler, Dienste, dienste_von
from coach_server.eingabe import version_tupel
from coach_server.gilden import Gildenzugang
from coach_server.uhr import zeit_text

GILDE_KOPF = "x-gilde"


def anfrage_pruefen(d: Dienste, request: Request, bereich: str = "api") -> Mitglied:
    """Prueft Version, Token, Mengengrenze und Betreiber-Sperre; sonst `ApiFehler`. `bereich` waehlt
    die Mengengrenze: `admin` fuer Betreiber- und Lead-Routen, sonst `api`.
    """
    version = version_tupel(request.headers.get("x-client-version"))
    if version is None:
        raise ApiFehler(400, "version_fehlt")
    if version < (version_tupel(d.konfig.min_version) or (0, 0, 0)):
        raise ApiFehler(426, "update_noetig")
    kopf = request.headers.get("authorization", "")
    token = kopf[7:] if kopf.lower().startswith("bearer ") else None
    mitglied = d.anmeldung.mitglied_zu_token(token, request.headers.get("x-geraet"))
    if mitglied is None:
        raise ApiFehler(401, "anmeldung_noetig")
    grenze = d.betrieb["grenzen"]["admin_je_min" if bereich == "admin" else "api_je_min"]
    if not d.begrenzer.erlaubt(bereich, mitglied.token_hash, grenze, 60):
        raise ApiFehler(429, "zu_viele_anfragen")
    if mitglied.status == "gesperrt":
        raise ApiFehler(403, "gesperrt")
    return mitglied


def gilde_aus_kopf(request: HTTPConnection) -> int | None:
    """Gewuenschte Gilde aus `X-Gilde` (REST und Live-Kanal); fehlt sie, None. Unlesbar oder
    ausserhalb: 422."""
    wert = request.headers.get(GILDE_KOPF)
    if wert is None:
        return None
    if not wert.isdigit() or len(wert) > 16 or not 1 <= int(wert) <= 2**53:
        raise ApiFehler(422, "ungueltig")
    return int(wert)


@cache
def stufe_noetig(stufe: str) -> Callable[[Request], Awaitable[Mitglied]]:
    """Abhaengigkeit fuer `konto`, `app` oder `betreiber`. Async fuer die Ereignisschleife und
    zwischengespeichert, damit FastAPI sie je Anfrage einmal ausfuehrt (sonst zaehlte die
    Mengengrenze doppelt).
    """

    async def abhaengigkeit(request: Request) -> Mitglied:
        d = dienste_von(request)
        mitglied = anfrage_pruefen(d, request, "admin" if stufe == "betreiber" else "api")
        if stufe == "betreiber" and not mitglied.betreiber:
            raise ApiFehler(403, "rolle_fehlt")
        if stufe == "app":
            with d.db.verbinden() as c:
                if not gilden.hat_zugang(d, c, mitglied):
                    raise ApiFehler(403, "nicht_freigegeben")
        return mitglied

    return abhaengigkeit


@cache
def gilde_noetig(
    rolle_min: str = "mitglied", vereinbarung_egal: bool = False, bedingungen_egal: bool = False
) -> Callable[[Request], Awaitable[Gildenzugang]]:
    """Abhaengigkeit fuer Gilden-Routen: Gilde aktiv, Mitgliedschaft frei, Rolle reicht.
    `vereinbarung_egal` und `bedingungen_egal` lassen nur die Wege offen, ueber die man wieder
    hinauskommt (Regeln annehmen, Amt abgeben).
    """

    async def abhaengigkeit(request: Request) -> Gildenzugang:
        d = dienste_von(request)
        mitglied = anfrage_pruefen(d, request, "api" if rolle_min == "mitglied" else "admin")
        gewuenscht = gilde_aus_kopf(request)
        with d.db.verbinden() as c:
            if rolle_min != "betreiber":
                return gilden.zugang(
                    d, c, mitglied, gewuenscht, rolle_min, vereinbarung_egal, bedingungen_egal
                )
            if not mitglied.betreiber:
                raise ApiFehler(403, "rolle_fehlt")
            return gilden.zugang(d, c, mitglied, gewuenscht or gilden.heimat_id(d, c), "mitglied")

    return abhaengigkeit


@cache
def recht_noetig(recht: str) -> Callable[[Request], Awaitable[Gildenzugang]]:
    """Abhaengigkeit fuer Routen mit einem einzelnen Recht: Gilde wie `InGilde`, Rolle aus
    `rechte.ROLLE_MIN`, keine Pause. Ein Betreiber ohne Mitgliedschaft hat kein Gildenrecht.
    """
    rolle_min = rechte.ROLLE_MIN[recht] or "mitglied"

    async def abhaengigkeit(request: Request) -> Gildenzugang:
        d = dienste_von(request)
        mitglied = anfrage_pruefen(d, request, "api" if rolle_min == "mitglied" else "admin")
        gewuenscht = gilde_aus_kopf(request)
        with d.db.verbinden() as c:
            zugang = gilden.zugang(d, c, mitglied, gewuenscht, rolle_min)
            if zugang.rolle == "betreiber":
                raise ApiFehler(403, "rolle_fehlt")
            rechte.pruefen(c, mitglied.id, zugang.gilde_id, recht, zeit_text(d.uhr.jetzt()))
        return zugang

    return abhaengigkeit


# Zahlen aus der Adresse: ohne Obergrenze liesse eine riesige Zahl SQLite mit einem Fehler (500)
# antworten; 2**53 ist die groesste Ganzzahl, die JSON und JavaScript sicher abbilden.
IdPfad = Annotated[int, Path(ge=1, le=2**53)]
SeiteAbfrage = Annotated[int, Query(ge=0, le=10000)]
IdAbfrage = Annotated[int | None, Query(ge=1, le=2**53)]
TextAbfrage = Annotated[str | None, Query(max_length=40)]

Kontozugang = Annotated[Mitglied, Depends(stufe_noetig("konto"))]
Angemeldet = Annotated[Mitglied, Depends(stufe_noetig("app"))]
Betreiber = Annotated[Mitglied, Depends(stufe_noetig("betreiber"))]
InGilde = Annotated[Gildenzugang, Depends(gilde_noetig("mitglied"))]
RaidLeadInGilde = Annotated[Gildenzugang, Depends(gilde_noetig("raidlead"))]
InGildeRegeln = Annotated[Gildenzugang, Depends(gilde_noetig("mitglied", True))]
RaidLeadRegeln = Annotated[Gildenzugang, Depends(gilde_noetig("raidlead", True))]
# Eigener Ruecktritt als Raid-Lead: nur Konto und Rolle, ohne Vereinbarung und Nutzungsbedingungen.
LeadRuecktritt = Annotated[Gildenzugang, Depends(gilde_noetig("raidlead", True, True))]
BetreiberInGilde = Annotated[Gildenzugang, Depends(gilde_noetig("betreiber"))]
VerwalterInGilde = Annotated[Gildenzugang, Depends(gilde_noetig("verwalter"))]
AbendStarten = Annotated[Gildenzugang, Depends(recht_noetig("abend_starten"))]
NotizenSenden = Annotated[Gildenzugang, Depends(recht_noetig("notizen_senden"))]


def betreiber_noetig() -> object:
    """`Depends(...)` fuer ganze Router, die nur Betreiber nutzen (Leitstand, Gruppentaktik)."""
    return Depends(stufe_noetig("betreiber"))

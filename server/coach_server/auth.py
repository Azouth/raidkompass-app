"""Oeffentliche Routen: `/healthz`, `/v1/hello`, Login (App und Browser) und Abmelden.

`/v1/hello` ist eingefroren: Felder werden nie umbenannt oder entfernt, nur neue optionale kommen
dazu. Die Browser-Seiten sind feste HTML-Seiten in der Sprache der Anfrage; Eingaben werden nur
escaped ausgegeben.
"""

from __future__ import annotations

import asyncio
import html
from urllib.parse import parse_qs

from fastapi import APIRouter, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field

from coach_server import entscheidungen, gilden, gilden_verwaltung, glocke, ohne_gilde, rechte
from coach_server.anmeldung import Mitglied
from coach_server.dienste import ApiFehler, dienste_von
from coach_server.eingabe import absender, kennung_pruefen, version_tupel
from coach_server.hilfe_daten import beenden_fuer
from coach_server.identitaet import IdentitaetFehler
from coach_server.live import Live
from coach_server.seiten import SEITEN_KOPF, Ansicht, ansicht, nicht_gefunden, seite
from coach_server.ticket_daten import lead_gilden
from coach_server.uhr import zeit_text
from coach_server.zugriff import Kontozugang

router = APIRouter()
FORMULAR_MAX = 4096
# Felder des Testformulars, Texte unter `anmeldung.test_<name>`.
TEST_FELDER = ("discord_id", "name", "mitglied", "server", "rollen", "knopf")


class StartAnfrage(BaseModel):
    """Kennung des Geraets, an das die Sitzung gebunden wird (Pflicht, sonst 400)."""

    geraet: str | None = Field(default=None, max_length=100)


class PollAnfrage(BaseModel):
    """Das geheime Ticket aus `auth/start`."""

    ticket: str = Field(max_length=200)


@router.get("/healthz")
async def gesund() -> dict:
    """Lebenszeichen fuer Ueberwachung und Docker."""
    return {"ok": True}


@router.get("/v1/hello")
async def hello(request: Request) -> dict:
    """Zugangsstatus (Rangfolge update_pflicht, login, gesperrt, wartet, ok) und Serverdaten.

    Ohne freie Gilde: Mit `X-Ohne-Gilde: 1` und zugelassenem Konto kommt `ok` mit `ohne_gilde:
    true`.
    """
    d = dienste_von(request)
    kopf = request.headers.get("authorization", "")
    token = kopf[7:] if kopf.lower().startswith("bearer ") else None
    # Je Adresse, nicht je mitgeschicktem Token: sonst umgeht jeder die Grenze mit neuen Tokens.
    if not d.begrenzer.erlaubt(
        "hello", absender(request), d.betrieb["grenzen"]["hello_je_min"], 60
    ):
        raise ApiFehler(429, "zu_viele_anfragen")
    version = version_tupel(request.headers.get("x-client-version")) or (0, 0, 0)
    mitglied = d.anmeldung.mitglied_zu_token(token, request.headers.get("x-geraet"))
    zugang, rolle, meine, standard, glocke_zahl, pausen = None, None, [], None, 0, {}
    lead_fragen, gestoert, bedingungen, grund, sperre = False, False, False, None, None
    solo, solo_daten = False, {"angebote": [], "wartet": False}
    with d.db.verbinden() as c:
        offen = ohne_gilde.offen(c)
        if mitglied is not None:
            zugang = gilden.zugangsstatus(d, c, mitglied)
            if zugang == "login":
                grund = gilden.login_grund(d, c, mitglied)
            if (
                zugang in ("wartet", "gesperrt")
                and mitglied.status == "aktiv"
                and ohne_gilde.app_kann(request.headers)
                and ohne_gilde.zulassen(d, c, mitglied.id)
            ):
                zugang, solo = "ok", True
            if zugang == "gesperrt":
                sperre = gilden.sperre(d, c, mitglied)
            rolle = gilden.rolle_konto(d, c, mitglied)
            meine = gilden.fuer_app(d, c, mitglied)
            standard = gilden.standard_gilde(d, c, mitglied)
            solo_daten = ohne_gilde.fuer_app(c, mitglied.id)
            glocke_zahl = glocke.ungelesen(c, mitglied.id)
            lead_fragen = bool(lead_gilden(d, c, mitglied))
            jetzt = zeit_text(d.uhr.jetzt())
            pausen = {
                r: p
                for r, p in rechte.eigene_pausen(c, mitglied.id, None, jetzt).items()
                if r in rechte.KONTO_RECHTE
            }
            gestoert = gilden.discord_gestoert(d, c, mitglied.id)
            bedingungen = gilden.bedingungen_offen(d, c, mitglied)
            mehr_infos = entscheidungen.freiwillig_neu(d, c, mitglied.id)
    if version < (version_tupel(d.konfig.min_version) or (0, 0, 0)):
        status = "update_pflicht"
    elif mitglied is None:
        status = "login"
    else:
        status = zugang
    if mitglied is not None and mitglied.status != "gesperrt":
        _kontakt_vermerken(d, mitglied)
    zeigen = mitglied is not None and zugang != "gesperrt"
    return {
        "api": 1,
        "status": status,
        "min_version": d.konfig.min_version,
        "server_zeit": zeit_text(d.uhr.jetzt()),
        "kulanz_stunden": d.betrieb["kulanz_stunden"],
        # Vor der Anmeldung: darf man ohne Gilde mitmachen, und gibt es die Seiten "Gilde anmelden"
        # (nur mit `gilden.an` und Discord)?
        "ohne_gilde_offen": offen,
        "gilde_anmelden": bool(d.betrieb["gilden"]["an"] and d.gilden_discord is not None),
        # Angemeldet, aber "login": Discord muss die Gilde neu bestaetigen (`discord_pruefen`), oder
        # eine Gilde des neuen Verwalters wurde nach Sitzungsbeginn freigeschaltet (`verwalter`).
        "login_grund": grund if status == "login" else None,
        # Gilde mit Bot ohne Bestaetigung durch das Bot-Gateway: Gildenfunktionen dort gesperrt, bis
        # Discord wieder bestaetigt; eine neue Anmeldung hilft nicht.
        "discord_gestoert": gestoert,
        # `gilden`: freie, bestaetigte Mitgliedschaften; `gilde_standard`: die Gilde ohne `X-Gilde`.
        # `bedingungen_offen`: Nutzungsbedingungen noch anzunehmen, bis dahin `gilden` leer.
        # `freiwillig_neu`: "Mehr Infos" wird neu gefragt.
        "mitglied": {
            "id": mitglied.id,
            "name": mitglied.name,
            "rolle": rolle,
            "ticket_team": mitglied.betreiber,
            "gilden": meine,
            "gilde_standard": standard,
            # Ohne freie Gilde: Angebote ("Gilde X nutzt Raidkompass") und ob eine eigene
            # Mitgliedschaft noch auf Freischaltung wartet (ohne Namen der Gilde).
            "ohne_gilde": solo,
            **solo_daten,
            "glocke": glocke_zahl,
            "pausen": pausen,
            "lead_fragen": lead_fragen,
            "gilden_an": d.betrieb["gilden"]["an"],
            "bedingungen_offen": bedingungen,
            "freiwillig_neu": mehr_infos,
        }
        if zeigen
        else None,
        "arcdps_aktuell": d.arcdps_aktuell,
        # Abschalter fuer die Einrichtung von arcdps; alte Apps ignorieren ihn.
        "arcdps_einrichten": d.betrieb["arcdps_einrichten"]["an"],
        # Nur bei `gesperrt`, nur die eigene Sperre: Art (konto oder gilde), Grund des Betreibers
        # (die Gilde nennt keinen) und Ende. Alte Apps ignorieren es.
        **({"sperre": sperre} if status == "gesperrt" else {}),
    }


def _kontakt_vermerken(d, mitglied: Mitglied) -> None:
    """Vermerkt den letzten Kontakt nur als Tagesdatum, hoechstens einmal je Tag.

    Er dient der Loeschung nach 12 Monaten ohne Kontakt und, ohne Widerspruch, der Anzeige "zuletzt
    da" fuer den Betreiber; eine genaue Uhrzeit braucht dafuer niemand. Die Anzeige darf nie
    zusaetzliche Anfragen der App ausloesen, sie nutzt nur diesen Vermerk.
    """
    heute = d.uhr.jetzt().date().isoformat()
    with d.db.verbinden() as c:
        c.execute(
            "UPDATE mitglieder SET letzter_kontakt = ? "
            "WHERE id = ? AND (letzter_kontakt IS NULL OR letzter_kontakt != ?)",
            (heute, mitglied.id, heute),
        )


@router.post("/v1/auth/start")
async def auth_start(request: Request, anfrage: StartAnfrage | None = None) -> dict:
    """Neues Login-Ticket: geheim fuer `poll`, Code in der Browser-Adresse, Pruefcode zum Zeigen."""
    d = dienste_von(request)
    if not d.begrenzer.erlaubt(
        "auth_start", absender(request), d.betrieb["grenzen"]["auth_start_je_min"], 60
    ):
        raise ApiFehler(429, "zu_viele_anfragen")
    # Ohne Geraet galte das Token auf jedem PC, ein kopiertes also auch.
    geraet = kennung_pruefen(anfrage.geraet if anfrage else None)
    if geraet is None:
        raise ApiFehler(400, "geraet_fehlt")
    ticket, code, pruefcode = d.login.ticket_anlegen(geraet, ohne_gilde.app_kann(request.headers))
    return {
        "ticket": ticket,
        "pruefcode": pruefcode,
        "login_url": f"{d.konfig.oeffentliche_url}/auth/login?code={code}",
        "intervall_s": d.betrieb["login"]["intervall_s"],
        "gueltig_s": d.betrieb["login"]["gueltig_s"],
    }


@router.post("/v1/auth/poll")
async def auth_poll(request: Request, anfrage: PollAnfrage) -> dict:
    """Fragt das Ergebnis ab; das Token kommt genau einmal."""
    d = dienste_von(request)
    grenze = d.betrieb["grenzen"]["auth_poll_je_min"]
    if not (
        d.begrenzer.erlaubt("auth_poll_ticket", anfrage.ticket, grenze, 60)
        and d.begrenzer.erlaubt("auth_poll_ip", absender(request), grenze * 4, 60)
    ):
        raise ApiFehler(429, "zu_viele_anfragen")
    return d.login.abfragen(anfrage.ticket)


@router.post("/v1/auth/logout")
async def auth_logout(request: Request, ich: Kontozugang) -> dict:
    """Beendet die Sitzung dieses Tokens und schliesst ihre Live-Verbindung."""
    d = dienste_von(request)
    d.anmeldung.abmelden(ich.token_hash)
    await beenden_fuer(d, ich.id, "abmelden")
    live: Live = d.live
    await live.schliessen_sitzung(ich.token_hash, 4401)
    return {"ok": True}


def _ansicht(request: Request, ticket=None) -> Ansicht:
    """Sprache der Anmeldeseiten; nach dem Rueckweg von Discord die des Tickets."""
    gemerkt = ticket["sprache"] if ticket is not None else None
    return ansicht(request, dienste_von(request).betrieb, gemerkt)


def _abgelaufen(a: Ansicht) -> HTMLResponse:
    return seite(a, a.t("seite.link_abgelaufen"), a.t("anmeldung.in_app_neu"), 400)


@router.get("/auth/login")
async def auth_login(request: Request, code: str = "") -> Response:
    """Leitet im Browser zu Discord oder zum Testformular weiter; das Ticket merkt sich die
    Sprache der Adresse (`?sprache=` der App) fuer die Seiten nach dem Rueckweg."""
    d = dienste_von(request)
    ticket = d.login.offenes_ticket(code=code)
    a = _ansicht(request)
    if ticket is None:
        return _abgelaufen(a)
    adresse = d.identitaet.login_url(ticket, code, d.login.state_vergeben(ticket, a.sprache))
    return RedirectResponse(adresse, status_code=302, headers=SEITEN_KOPF)


async def formular_felder(request: Request) -> dict[str, str]:
    """Felder eines abgeschickten Formulars (nur kleine Formulare, nur Text)."""
    koerper = await request.body()
    if len(koerper) > FORMULAR_MAX:
        return {}
    try:
        felder = parse_qs(koerper.decode("utf-8"), max_num_fields=10)
    except (UnicodeDecodeError, ValueError):
        return {}
    return {name: werte[0] for name, werte in felder.items() if werte}


def _bestaetigungsseite(a: Ansicht, info: dict) -> HTMLResponse:
    """Zeigt Name und Pruefcode; erst der Knopf (POST) meldet die App an."""
    formular = (
        f"<form method='post' action='{html.escape(a.link('/auth/bestaetigen'), quote=True)}'>"
        f"<input type='hidden' name='bestaetigung' value='{html.escape(info['bestaetigung'])}'>"
        f"<div class='code'>{html.escape(info['pruefcode'])}</div>"
        f"<button type='submit'>{html.escape(a.t('anmeldung.code_knopf'))}</button></form>"
        f"<p class='hinweis'>{html.escape(a.t('anmeldung.code_hinweis'))}</p>"
    )
    return seite(
        a,
        a.t("anmeldung.code_titel"),
        a.t("anmeldung.code_text", name=info["name"]),
        formular=formular,
    )


def _aktive(d) -> frozenset[str]:
    """Discord-IDs der aktiven Gilden: nur mit ihnen wird die Serverliste geschnitten."""
    with d.db.verbinden() as c:
        return frozenset(gilden.aktive_discord_ids(c))


def _rollen_fragen(d) -> dict[str, frozenset[str]]:
    """Je aktive Gilde mit Rollen-Regel die Discord-Rollen, nach denen die Anmeldung fragt; ohne
    `gilden.an` keine.
    """
    if not d.betrieb["gilden"]["an"]:
        return {}
    with d.db.verbinden() as c:
        return {
            z["discord_guild_id"]: frozenset(
                r for r in (z["zugang_rolle_id"], z["raidlead_rolle_id"]) if r
            )
            for z in c.execute(
                "SELECT discord_guild_id, zugang_rolle_id, raidlead_rolle_id FROM gilden "
                "WHERE status = 'aktiv' AND (zugang_rolle_id IS NOT NULL "
                "OR raidlead_rolle_id IS NOT NULL)"
            )
        }


async def _vormerken(request: Request, a: Ansicht, ticket, identitaet) -> HTMLResponse:
    """Haengt die Identitaet an das Ticket und zeigt die Bestaetigungsseite."""
    d = dienste_von(request)
    info = d.login.identitaet_vormerken(ticket, identitaet)
    if info is None:
        return _abgelaufen(a)
    return _bestaetigungsseite(a, info)


@router.post("/auth/bestaetigen")
async def auth_bestaetigen(request: Request) -> HTMLResponse:
    """Bestaetigung des Pruefcodes: schliesst das Ticket ab (auch bei Ablehnung dieselbe Seite).

    Den Grund einer Ablehnung erfaehrt nur die App (poll), nicht der Browser.
    """
    d = dienste_von(request)
    a = _ansicht(request)
    grenze = d.betrieb["grenzen"]["bestaetigen_je_min"]
    if not d.begrenzer.erlaubt("bestaetigen", absender(request), grenze, 60):
        return seite(a, a.t("seite.zu_viele_versuche"), a.t("anmeldung.kurz_warten"), 429)
    felder = await formular_felder(request)
    ergebnis = d.login.bestaetigen(felder.get("bestaetigung", ""))
    if ergebnis is None:
        return _abgelaufen(a)
    status, mitglied_id, austritte, abgleich = ergebnis
    for aenderung in austritte:
        await d.ereignisse.server_ereignis(
            aenderung.mitglied_id,
            "gilde:austritt",
            {"gilde_id": aenderung.gilde_id, "durch": "anmeldung"},
        )
        await gilden.nach_aenderung(d, aenderung)
    for aenderung in abgleich.aenderungen:
        await d.ereignisse.server_ereignis(
            aenderung.mitglied_id,
            "gilde:verwaltung",
            {
                "gilde_id": aenderung.gilde_id,
                "was": "rolle",
                "rolle": aenderung.rolle_neu,
                "durch": "discord",
            },
        )
        await gilden.nach_aenderung(d, aenderung)
    if mitglied_id is not None and abgleich.neu_wartend:
        await gilden_verwaltung.anfragen_neu(d, mitglied_id, abgleich.neu_wartend)
    if status == "ok":
        await d.ereignisse.server_ereignis(mitglied_id, "anmeldung")
        await d.live.mitglied_geaendert(mitglied_id)
        d.bot.anmeldungen_melden()  # wartet auf Freischaltung
    return seite(a, a.t("anmeldung.fertig_titel"), a.t("anmeldung.fertig_text"))


@router.get("/auth/test")
async def auth_test(request: Request, code: str = "") -> HTMLResponse:
    """Testformular (nur im Testmodus); abgeschickt wird es per POST."""
    d = dienste_von(request)
    ticket = d.login.offenes_ticket(code=code) if d.identitaet.modus == "test" else None
    a = _ansicht(request, ticket)
    if d.identitaet.modus != "test":
        return nicht_gefunden(a)
    if ticket is None:
        return _abgelaufen(a)
    feld = {k: html.escape(a.t(f"anmeldung.test_{k}")) for k in TEST_FELDER}
    formular = (
        f"<form method='post' action='{html.escape(a.link('/auth/test'), quote=True)}'>"
        f"<input type='hidden' name='code' value='{html.escape(code, quote=True)}'>"
        f"<p><label>{feld['discord_id']} <input name='discord_id' required></label></p>"
        f"<p><label>{feld['name']} <input name='name'></label></p>"
        "<p><label><input type='checkbox' name='mitglied' value='ja' checked> "
        f"{feld['mitglied']}</label></p>"
        f"<p><label>{feld['server']} <input name='gilden'></label></p>"
        f"<p><label>{feld['rollen']} <input name='rollen'></label></p>"
        f"<p><button type='submit'>{feld['knopf']}</button></p></form>"
    )
    return seite(a, a.t("anmeldung.test_titel"), a.t("anmeldung.test_text"), formular=formular)


@router.post("/auth/test")
async def auth_test_senden(request: Request) -> HTMLResponse:
    """Nimmt das Testformular an und zeigt die Bestaetigungsseite."""
    d = dienste_von(request)
    if d.identitaet.modus != "test":
        return nicht_gefunden(_ansicht(request))
    felder = await formular_felder(request)
    ticket = d.login.offenes_ticket(code=felder.get("code", ""))
    a = _ansicht(request, ticket)
    if ticket is None:
        return _abgelaufen(a)
    try:
        identitaet = d.identitaet.ermitteln(
            felder.get("discord_id", ""),
            felder.get("name", ""),
            felder.get("mitglied") == "ja",
            _aktive(d),
            felder.get("gilden") or None,
            felder.get("rollen") or None,
            _rollen_fragen(d),
        )
    except IdentitaetFehler:
        return seite(a, a.t("anmeldung.ungueltig_titel"), a.t("anmeldung.ungueltig_text"), 400)
    return await _vormerken(request, a, ticket, identitaet)


@router.get("/auth/discord/callback")
async def auth_discord(
    request: Request, code: str = "", state: str = "", error: str = ""
) -> HTMLResponse:
    """Rueckkehr von Discord: Code gegen Identitaet tauschen, dann Bestaetigung anzeigen."""
    d = dienste_von(request)
    ticket = d.login.offenes_ticket(state=state) if d.identitaet.modus == "discord" else None
    a = _ansicht(request, ticket)
    if d.identitaet.modus != "discord":
        return nicht_gefunden(a)
    if error or ticket is None or not code:
        titel = a.t("seite.anmeldung_nicht_moeglich")
        return seite(a, titel, a.t("anmeldung.in_app_anmelden"), 400)
    try:
        # Die Abfrage bei Discord blockiert bis zu mehreren Sekunden; im Thread haelt sie die
        # Schleife nicht auf.
        identitaet = await asyncio.to_thread(
            d.identitaet.ermitteln,
            code,
            ticket["pkce_verifier"],
            _aktive(d),
            _rollen_fragen(d),
            d.betrieb["gilden"]["rollen_abfragen_max"],
        )
    except IdentitaetFehler:
        titel = a.t("seite.anmeldung_nicht_moeglich")
        return seite(a, titel, a.t("seite.discord_nicht_bestaetigt"), 400)
    return await _vormerken(request, a, ticket, identitaet)

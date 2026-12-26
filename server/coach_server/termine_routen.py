"""Routen der Raid-Anmeldung.

Jede Route arbeitet in der Gilde der Anfrage; ein Termin einer anderen Gilde ist 404. Die Rechte
werden in derselben Transaktion geprueft, in der geschrieben wird. Die Gilden-Einstellungen
pruefen den Kanal bei Discord, er muss zum Server der Gilde gehoeren, sonst postete der Bot in
eine fremde Gilde.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
from typing import NoReturn

import httpx
from fastapi import APIRouter, Request

from coach_server import bot, rueckblick, sprache, termine
from coach_server.bildwerk import BildFehler
from coach_server.dienste import ApiFehler, Dienste, dienste_von
from coach_server.eingabe import text_bereinigen
from coach_server.gilden import Gildenzugang, discord_sprache, in_gilde
from coach_server.glas_bild import LOGO
from coach_server.rueckblick import RueckblickAntwort, RueckblickEntwurf
from coach_server.termin_post import ortszeit, zeit_kurz
from coach_server.termine_modelle import (
    DISCORD_NUMMER,
    Absagen,
    AdminGrund,
    AdminTermine,
    AnmeldeAntwort,
    Anmeldung,
    EinstellungenAntwort,
    Entfernen,
    LeadAktion,
    Spezialisierungen,
    TerminAendern,
    TerminAntwort,
    TerminDetail,
    TerminEinstellungen,
    TerminListe,
    TerminNeu,
)
from coach_server.uhr import zeit_text
from coach_server.zugriff import (
    Angemeldet,
    Betreiber,
    IdAbfrage,
    IdPfad,
    InGilde,
    VerwalterInGilde,
    betreiber_noetig,
)

log = logging.getLogger("coach_server")
router = APIRouter()
admin_router = APIRouter(prefix="/v1/admin", dependencies=[betreiber_noetig()])
PROBE_BILD = "raidkompass-probe.png"
KANALTYPEN = (0, 5)  # Textkanal, Ankuendigungen
KANALNAME_MAX = 100  # Discord erlaubt bis 100 Zeichen
NUMMER = re.compile(DISCORD_NUMMER)


def _antwort(d: Dienste, zugang: Gildenzugang, termin_id: int, verschoben=()) -> dict:
    with d.db.verbinden() as c:
        t = termine.termin_laden(c, zugang.gilde_id, termin_id)
        return {"termin": termine.fuer_app(d, c, zugang, t), "verschoben": list(verschoben)}


@router.get("/v1/termine", response_model=TerminListe)
async def liste(request: Request, zugang: InGilde) -> dict:
    """Kommende und laufende Termine der Gilde plus die letzten Tage, je mit eigener Anmeldung;
    fuer die Leitung dazu, wohin neue Termine und Rueckblicke gehen (`ort`)."""
    d = dienste_von(request)
    termine.kein_betreiber(zugang)
    with d.db.verbinden() as c:
        return {
            "server_zeit": zeit_text(d.uhr.jetzt()),
            "termine": termine.liste(d, c, zugang),
            "ort": termine.ort(c, zugang),
        }


@router.get("/v1/termine/{termin_id}", response_model=TerminDetail)
async def lesen(request: Request, termin_id: IdPfad, zugang: InGilde) -> dict:
    """Ein Termin mit Aufstellung; die Leitung sieht zusaetzlich Weg, Zeiten, Abgemeldete."""
    d = dienste_von(request)
    termine.kein_betreiber(zugang)
    with d.db.verbinden() as c:
        return termine.fuer_app(d, c, zugang, termine.termin_laden(c, zugang.gilde_id, termin_id))


@router.post("/v1/termine", status_code=201, response_model=TerminAntwort)
async def anlegen(request: Request, neu: TerminNeu, zugang: InGilde) -> dict:
    """Legt einen Termin an (Recht `termine_anlegen`, ab Raid-Lead)."""
    d = dienste_von(request)
    with d.db.verbinden() as c:
        t = termine.anlegen(d, c, zugang, neu)
    await termine.geaendert(d, zugang.gilde_id, t["id"], t["version"])
    return _antwort(d, zugang, t["id"])


@router.patch("/v1/termine/{termin_id}", response_model=TerminAntwort)
async def aendern(request: Request, termin_id: IdPfad, a: TerminAendern, zugang: InGilde) -> dict:
    """Aendert Titel, Zeit, Plaetze oder Hinweis (Ersteller, Verwalter); `nur_pruefen` sagt nur,
    wer auf die Warteliste rutschen wuerde."""
    d = dienste_von(request)
    with d.db.verbinden() as c:
        verschoben, glocke_an = termine.aendern(d, c, zugang, termin_id, a)
        version = termine.termin_laden(c, zugang.gilde_id, termin_id)["version"]
    if not a.nur_pruefen:
        await termine.geaendert(d, zugang.gilde_id, termin_id, version, glocke_an)
    return _antwort(d, zugang, termin_id, verschoben)


@router.post("/v1/termine/{termin_id}/absagen", response_model=TerminAntwort)
async def absagen(
    request: Request, termin_id: IdPfad, zugang: InGilde, a: Absagen | None = None
) -> dict:
    """Sagt den Termin ab (Ersteller, Verwalter)."""
    d = dienste_von(request)
    with d.db.verbinden() as c:
        glocke_an = termine.absagen(d, c, zugang, termin_id, a.version if a else None)
        version = termine.termin_laden(c, zugang.gilde_id, termin_id)["version"]
    await termine.geaendert(d, zugang.gilde_id, termin_id, version, glocke_an)
    return _antwort(d, zugang, termin_id)


@router.put("/v1/termine/{termin_id}/anmeldung", response_model=AnmeldeAntwort)
async def anmelden(
    request: Request, termin_id: IdPfad, auswahl: Anmeldung, zugang: InGilde
) -> dict:
    """Eigene Anmeldung anlegen oder aendern, auch als Ersatz (Recht `termine_anmelden`)."""
    d = dienste_von(request)
    if not termine.klick_erlaubt(d, zugang.mitglied.discord_id):
        raise ApiFehler(429, "zu_viele_anfragen")
    with d.db.verbinden() as c:
        person = termine.app_person(d, c, zugang)
        t = termine.termin_laden(c, zugang.gilde_id, termin_id)
        ergebnis = termine.anmelden_in(d, c, t, person, auswahl, "app")
        t = termine.termin_laden(c, zugang.gilde_id, termin_id)
        termin = termine.fuer_app(d, c, zugang, t)
    await termine.geaendert(d, zugang.gilde_id, termin_id, ergebnis.version)
    return termine.antwort(ergebnis, termin)


@router.delete("/v1/termine/{termin_id}/anmeldung", response_model=AnmeldeAntwort)
async def abmelden(request: Request, termin_id: IdPfad, zugang: InGilde) -> dict:
    """Eigene Anmeldung zurueckziehen; der Platz bleibt frei, bis die Leitung nachruecken laesst."""
    d = dienste_von(request)
    if not termine.klick_erlaubt(d, zugang.mitglied.discord_id):
        raise ApiFehler(429, "zu_viele_anfragen")
    with d.db.verbinden() as c:
        person = termine.app_person(d, c, zugang)
        t = termine.termin_laden(c, zugang.gilde_id, termin_id)
        ergebnis = termine.abmelden_in(d, c, t, person)
        termin = termine.fuer_app(d, c, zugang, termine.termin_laden(c, zugang.gilde_id, termin_id))
    if ergebnis.version != t["version"]:
        await termine.geaendert(d, zugang.gilde_id, termin_id, ergebnis.version)
    return termine.antwort(ergebnis, termin)


@router.post("/v1/termine/{termin_id}/anmeldungen/{nr}/nachruecken", response_model=TerminAntwort)
async def nachruecken(
    request: Request, termin_id: IdPfad, nr: IdPfad, a: LeadAktion, zugang: InGilde
) -> dict:
    """Laesst jemanden von Warteliste oder Ersatz auf einen freien Platz (Ersteller, Verwalter)."""
    d = dienste_von(request)
    with d.db.verbinden() as c:
        glocke_an = termine.nachruecken(d, c, zugang, termin_id, nr, a.version)
        version = termine.termin_laden(c, zugang.gilde_id, termin_id)["version"]
    await termine.geaendert(d, zugang.gilde_id, termin_id, version, glocke_an)
    return _antwort(d, zugang, termin_id)


@router.post("/v1/termine/{termin_id}/anmeldungen/{nr}/entfernen", response_model=TerminAntwort)
async def entfernen(
    request: Request, termin_id: IdPfad, nr: IdPfad, a: Entfernen, zugang: InGilde
) -> dict:
    """Nimmt jemanden von der Liste (Ersteller, Verwalter; Grund freiwillig)."""
    d = dienste_von(request)
    with d.db.verbinden() as c:
        termine.entfernen(d, c, zugang, termin_id, nr, a.version, a.grund)
        version = termine.termin_laden(c, zugang.gilde_id, termin_id)["version"]
    await termine.geaendert(d, zugang.gilde_id, termin_id, version)
    return _antwort(d, zugang, termin_id)


@router.post("/v1/termine/{termin_id}/neu_posten", response_model=TerminAntwort)
async def neu_posten(request: Request, termin_id: IdPfad, zugang: InGilde) -> dict:
    """Postet den Termin neu, nachdem der Post fehlte oder der Bot nicht schreiben durfte."""
    d = dienste_von(request)
    with d.db.verbinden() as c:
        t = termine.neu_posten(d, c, zugang, termin_id)
    await termine.geaendert(d, zugang.gilde_id, termin_id, t["version"])
    return _antwort(d, zugang, termin_id)


@router.delete("/v1/termine/{termin_id}")
async def loeschen(request: Request, termin_id: IdPfad, zugang: InGilde) -> dict:
    """Loescht den Termin ganz, samt Anmeldungen und Post (nur Verwalter)."""
    d = dienste_von(request)
    with d.db.verbinden() as c:
        termine.verwalter_loeschen(d, c, zugang, termin_id)
    await termine.geaendert(d, zugang.gilde_id, termin_id, None)
    return {"ok": True}


# ------------------------------------------------------------------ Rueckblick


async def _bild(request: Request, daten: dict) -> bytes | None:
    """Das Glas-Bild des Rueckblicks aus dem Arbeitsprozess; None, wenn es nicht geht."""
    bildwerk = request.app.state.termin_schreiber.bildwerk
    if bildwerk is None:
        return None
    try:
        return await bildwerk.zeichnen("rueckblick", daten)
    except BildFehler as fehler:
        log.warning("Rueckblick: Bild fehlgeschlagen (%s)", fehler)
        return None


def _bild_daten(t, daten: dict, gilde: str, gilde_sprache: str) -> dict:
    datum = zeit_kurz(ortszeit(t["beginn"], t["zeitzone"]), gilde_sprache).split(" · ")[0]
    return rueckblick.bild_daten(daten, gilde, t["titel"], datum, gilde_sprache)


@router.put("/v1/termine/{termin_id}/rueckblick", response_model=RueckblickAntwort)
async def rueckblick_entwurf(
    request: Request, termin_id: IdPfad, entwurf: RueckblickEntwurf, zugang: InGilde
) -> dict:
    """Speichert die Zusammenfassung aus den Logs des Leads als Entwurf (Ersteller, Verwalter) und
    gibt die Vorschau zurueck: Textzeile, Alt-Text, Bild. Im Discord erscheint noch nichts.
    """
    d = dienste_von(request)
    if not d.begrenzer.erlaubt(
        "rueckblick", str(zugang.id), d.betrieb["termine"]["rueckblick_je_stunde"], 3600
    ):
        raise ApiFehler(429, "zu_viele_anfragen")
    daten = rueckblick.pruefen(entwurf)
    with d.db.verbinden() as c:
        t = termine.rueckblick_termin(c, zugang, termin_id)
        if t["rueckblick"] and json.loads(t["rueckblick"])["stand"] == "gepostet":
            raise ApiFehler(409, "schon_gepostet")
        termine.rueckblick_setzen(c, t, "entwurf", daten)
        gilde = termine.gilde_name(c, t["gilde_id"])
        ort = termine.rueckblick_ort(c, t["gilde_id"])
        # Die Vorschau zeigt, was der Bot postet: in der Sprache der Gilde.
        gilde_sprache = discord_sprache(d, c, t["gilde_id"])
    png = await _bild(request, _bild_daten(t, daten, gilde, gilde_sprache))
    return {
        "stand": "entwurf",
        "text": rueckblick.textzeile(daten, gilde_sprache),
        "alt": rueckblick.alt_text(daten, t["titel"], gilde_sprache),
        "bild_png": base64.b64encode(png).decode("ascii") if png else None,
        **ort,
    }


@router.post("/v1/termine/{termin_id}/rueckblick/posten", response_model=TerminAntwort)
async def rueckblick_posten(request: Request, termin_id: IdPfad, zugang: InGilde) -> dict:
    """Der Bot postet den Entwurf als Antwort auf den Termin-Post (ohne Ping; ohne Post als normale
    Nachricht im Termin-Kanal) oder, wenn die Gilde einen gewaehlt hat, in den Rueckblick-Kanal.
    Erst nach diesem Klick des Leads.
    """
    d = dienste_von(request)
    with d.db.verbinden() as c:
        t = termine.rueckblick_termin(c, zugang, termin_id)
        gespeichert = json.loads(t["rueckblick"]) if t["rueckblick"] else {"stand": "keiner"}
        if gespeichert["stand"] == "gepostet":
            raise ApiFehler(409, "schon_gepostet")
        if gespeichert["stand"] != "entwurf":
            raise ApiFehler(409, "kein_entwurf")
        ziel = termine.rueckblick_ziel(d, c, t)
        gilde_sprache = discord_sprache(d, c, t["gilde_id"])
    # Doppelklick oder zwei Geraete: hoechstens ein Versuch je Termin in 30 Sekunden.
    if not d.begrenzer.erlaubt("rueckblick_posten", str(termin_id), 1, 30):
        raise ApiFehler(429, "zu_viele_anfragen")
    daten = gespeichert["daten"]
    text = rueckblick.textzeile(daten, gilde_sprache)
    alt = rueckblick.alt_text(daten, t["titel"], gilde_sprache)
    bild_daten = _bild_daten(t, daten, ziel.gilde, gilde_sprache)
    png = await _bild(request, bild_daten)
    name = f"rueckblick-{t['id']}.png" if png else None
    bezug = f"{t['titel']} · {bild_daten['datum_kurz']}" if ziel.eigen else None
    inhalt = rueckblick.nachricht(text, alt, name, ziel.antwort_auf, gilde_sprache, bezug)
    schreiber = request.app.state.termin_schreiber
    try:
        status, antwort = await asyncio.to_thread(
            schreiber.senden,
            d.bot.konfig,
            "POST",
            f"/channels/{ziel.kanal}/messages",
            inhalt,
            (name, png) if png else None,
        )
    except httpx.HTTPError as fehler:
        raise ApiFehler(424, "discord_nicht_erreichbar") from fehler
    nummer = str((antwort or {}).get("id", ""))
    # Im eigenen Rueckblick-Kanal: fehlende Rechte und ein geloeschter Kanal bekommen eigene
    # Fehler, die Glocke geht auch an die Verwalter, die ihn neu waehlen koennen.
    if ziel.eigen and status in (403, 404):
        grund = "rueckblick_rechte" if status == 403 else "rueckblick_kanal_weg"
        await _nicht_gepostet(d, t, grund, grund)
    if status == 403:
        await _nicht_gepostet(d, t, "termin", "bot_rechte")
    if status == 404:
        raise ApiFehler(409, "kein_kanal")
    if status == 429:
        raise ApiFehler(429, "zu_viele_anfragen")
    if status >= 300 or not bot.NUMMER_MUSTER.fullmatch(nummer):
        log.warning("Rueckblick: Discord antwortet mit %s", status)
        raise ApiFehler(424, "discord_nicht_erreichbar")
    with d.db.verbinden() as c:
        t = termine.termin_laden(c, zugang.gilde_id, termin_id)
        termine.rueckblick_gepostet(c, t, nummer, ziel, zugang.id, zeit_text(d.uhr.jetzt()))
    await termine.geaendert(d, zugang.gilde_id, termin_id, t["version"])
    return _antwort(d, zugang, termin_id)


async def _nicht_gepostet(d: Dienste, t, grund: str, fehler: str) -> NoReturn:
    """Discord laesst den Bot nicht posten: Glocke an Ersteller und Verwalter (`grund` waehlt den
    Satz, `termine.BOT_RECHTE_SATZ`), dann 409 `fehler` an den Lead in der App."""
    jetzt = zeit_text(d.uhr.jetzt())
    with d.db.verbinden() as c:
        konten = termine.bot_rechte_melden(c, t["gilde_id"], t["id"], jetzt, grund)
    await termine.geaendert(d, t["gilde_id"], t["id"], None, konten)
    raise ApiFehler(409, fehler)


@router.delete("/v1/termine/{termin_id}/rueckblick", response_model=TerminAntwort)
async def rueckblick_verwerfen(request: Request, termin_id: IdPfad, zugang: InGilde) -> dict:
    """ "Nicht posten": der Entwurf bleibt ungepostet (Ersteller, Verwalter)."""
    d = dienste_von(request)
    with d.db.verbinden() as c:
        t = termine.rueckblick_termin(c, zugang, termin_id)
        if t["rueckblick"] and json.loads(t["rueckblick"])["stand"] == "gepostet":
            raise ApiFehler(409, "schon_gepostet")
        termine.rueckblick_setzen(c, t, "verworfen", None)
    return _antwort(d, zugang, termin_id)


# ------------------------------------------------------------------ Admin (Betreiber)


@admin_router.get("/termine", response_model=AdminTermine)
async def admin_liste(request: Request, gilde: IdAbfrage, ich: Betreiber) -> dict:
    """Alle Termine einer Gilde fuer den Betreiber: Kopf und Zahlen, keine Namen."""
    del ich
    if gilde is None:
        raise ApiFehler(422, "ungueltig")
    d = dienste_von(request)
    with d.db.verbinden() as c:
        return {"gilde_id": gilde, "termine": termine.admin_liste(d, c, gilde)}


@admin_router.post("/termine/{termin_id}/absagen")
async def admin_absagen(request: Request, termin_id: IdPfad, a: AdminGrund, ich: Betreiber) -> dict:
    """Der Betreiber sagt einen Termin ab (nur mit Grund; Ereignis beim Ersteller)."""
    d = dienste_von(request)
    with d.db.verbinden() as c:
        t = termine.admin_termin(c, termin_id)
        glocke_an = termine.admin_absagen(d, c, t, ich.id)
    await _admin_ereignis(d, t, "admin:termin_abgesagt", a.grund, ich.id)
    await termine.geaendert(d, t["gilde_id"], termin_id, t["version"] + 1, glocke_an)
    return {"ok": True}


@admin_router.delete("/termine/{termin_id}")
async def admin_loeschen(
    request: Request, termin_id: IdPfad, a: AdminGrund, ich: Betreiber
) -> dict:
    """Der Betreiber loescht einen Termin ganz (nur mit Grund; Ereignis beim Ersteller)."""
    d = dienste_von(request)
    with d.db.verbinden() as c:
        t = termine.admin_termin(c, termin_id)
        termine.loeschen(c, t, ich.id, zeit_text(d.uhr.jetzt()))
    await _admin_ereignis(d, t, "admin:termin_geloescht", a.grund, ich.id)
    await termine.geaendert(d, t["gilde_id"], termin_id, None)
    return {"ok": True}


async def _admin_ereignis(d: Dienste, t, art: str, grund: str, admin_id: int) -> None:
    """Pruefspur in der Zeitleiste des Erstellers (wie `admin:abend_beendet`), ohne Titel."""
    if t["ersteller_id"] is None:
        return
    daten = {"gilde_id": t["gilde_id"], "termin_id": t["id"], "admin_id": admin_id}
    daten["grund"] = text_bereinigen(grund, 200)
    await d.ereignisse.server_ereignis(t["ersteller_id"], art, daten)


@router.get("/v1/spezialisierungen", response_model=Spezialisierungen)
async def spezialisierungen(request: Request, konto: Angemeldet) -> dict:
    """Klassen und Spezialisierungen fuer die Auswahl ohne API-Schluessel (keine Gildendaten)."""
    del konto
    return dienste_von(request).spezialisierungen.als_dict()


# ------------------------------------------------------------------ Einstellungen der Gilde


def _einstellungen(d: Dienste, gilde_id: int, proben: dict | None = None) -> dict:
    with d.db.verbinden() as c:
        g = c.execute(
            "SELECT ohne_bot, zeitzone, termin_kanal_id, termin_kanal_name, termin_rollen, "
            "rueckblick_kanal_id, rueckblick_kanal_name FROM gilden WHERE id = ?",
            (gilde_id,),
        ).fetchone()
        gilde_sprache = discord_sprache(d, c, gilde_id)
    angeboten = sprache.angeboten(d.betrieb)
    return {
        "kanal_id": g["termin_kanal_id"],
        "kanal_name": g["termin_kanal_name"],
        "zeitzone": g["zeitzone"],
        "rollen": json.loads(g["termin_rollen"]),
        "ohne_bot": bool(g["ohne_bot"]),
        "rueckblick_kanal_id": g["rueckblick_kanal_id"],
        "rueckblick_kanal_name": g["rueckblick_kanal_name"],
        "sprache": gilde_sprache,
        "sprachen": [{"code": s, "name": sprache.t(s, "sprache.name")} for s in angeboten],
        **(proben or {}),
    }


@router.get("/v1/gilde/termine", response_model=EinstellungenAntwort)
async def einstellungen_lesen(request: Request, zugang: VerwalterInGilde) -> dict:
    """Kanal, Zeitzone, Discord-Rollen und Rueckblick-Kanal der Termine dieser Gilde
    (Verwalter)."""
    return _einstellungen(dienste_von(request), zugang.gilde_id)


def _kanal_name(d: Dienste, guild_id: str, kanal_id: str, feld: str) -> str | None:
    """Der Kanal gehoert zum Server der Gilde und ist ein Textkanal (sonst 422 mit `feld`); gibt
    seinen Namen zurueck (fuer die App). Laeuft in einem Thread (REST-Aufruf)."""
    status, kanal = bot.discord_anfrage(d.bot.konfig, "GET", f"/channels/{kanal_id}")
    if status >= 500 or status == 429:
        raise ApiFehler(424, "discord_nicht_erreichbar")
    if (
        status != 200
        or not isinstance(kanal, dict)
        or str(kanal.get("guild_id")) != guild_id
        or kanal.get("type") not in KANALTYPEN
    ):
        raise ApiFehler(422, "ungueltig", {"feld": feld})
    return text_bereinigen(kanal.get("name"), KANALNAME_MAX) or None


def _rollen_pruefen(d: Dienste, guild_id: str, rollen: list[str]) -> None:
    """Jede Rolle gibt es auf dem Server der Gilde (sonst 422). Laeuft in einem Thread."""
    status, vorhanden = bot.discord_anfrage(d.bot.konfig, "GET", f"/guilds/{guild_id}/roles")
    if status != 200 or not isinstance(vorhanden, list):
        raise ApiFehler(424, "discord_nicht_erreichbar")
    if not set(rollen) <= {str(r.get("id")) for r in vorhanden if isinstance(r, dict)}:
        raise ApiFehler(422, "ungueltig", {"feld": "rollen"})


def _probe_ergebnis(status: int, daten: object) -> tuple[str, str | None]:
    """Ergebnis einer Probe-Nachricht (`ok`, `rechte`, `fehlt`, `fehler`) und ihre Nummer."""
    nummer = str(daten.get("id", "")) if isinstance(daten, dict) else ""
    if status < 300:
        return "ok", nummer if bot.NUMMER_MUSTER.fullmatch(nummer) else None
    return {403: "rechte", 404: "fehlt"}.get(status, "fehler"), None


def _probe(d: Dienste, kanal_id: str, gilde_sprache: str) -> tuple[str, str | None]:
    """Probe-Nachricht in den Termin-Kanal: Ergebnis und Nummer der Nachricht."""
    text = sprache.t(gilde_sprache, "discord.probe.termine")
    status, daten = bot.discord_anfrage(
        d.bot.konfig,
        "POST",
        f"/channels/{kanal_id}/messages",
        {"content": text, "allowed_mentions": {"parse": []}},
    )
    return _probe_ergebnis(status, daten)


def _probe_rueckblick(
    request: Request, d: Dienste, kanal_id: str, gilde_sprache: str
) -> tuple[str, str | None]:
    """Probe-Nachricht mit Bild in den Rueckblick-Kanal, ueber denselben Weg wie der Rueckblick
    (multipart des Termin-Schreibers): ohne "Dateien anhaengen" lehnt Discord sie ab."""
    try:
        status, daten = request.app.state.termin_schreiber.senden(
            d.bot.konfig,
            "POST",
            f"/channels/{kanal_id}/messages",
            {
                "content": sprache.t(gilde_sprache, "discord.probe.rueckblick"),
                "allowed_mentions": {"parse": []},
                "attachments": [{"id": 0, "filename": PROBE_BILD}],
            },
            (PROBE_BILD, LOGO.read_bytes()),
        )
    except httpx.HTTPError:
        return "fehler", None
    return _probe_ergebnis(status, daten)


def _probe_merken(d: Dienste, nummer: str | None, kanal_id: str, gilde_id: int) -> None:
    """Wie jede Bot-Nachricht nach `bot.loeschen_nach_tage` wieder weg."""
    if nummer is None:
        return
    with d.db.verbinden() as c:
        c.execute(
            "INSERT OR IGNORE INTO bot_nachrichten (id, kanal, gesendet, art, gilde_id) "
            "VALUES (?, ?, ?, 'termin_antwort', ?)",
            (nummer, kanal_id, zeit_text(d.uhr.jetzt()), gilde_id),
        )


async def _ungepostete_umziehen(d: Dienste, gilde_id: int, kanal_id: str) -> None:
    """Offene Termine ohne Post kommen in `kanal_id`; ein alter Rechte-Fehler faellt weg. Ein Termin
    mit Post bleibt in seinem Kanal.
    """
    with d.db.verbinden() as c:
        ohne = in_gilde(
            c,
            "SELECT id, version FROM termine WHERE gilde_id = :gilde_id AND status = 'offen' "
            "AND nachricht_id IS NULL "
            "AND (kanal_id IS NULL OR kanal_id != :kanal OR post_fehler IS NOT NULL)",
            gilde_id,
            kanal=kanal_id,
        ).fetchall()
        in_gilde(
            c,
            "UPDATE termine SET kanal_id = :kanal, post_fehler = NULL "
            "WHERE gilde_id = :gilde_id AND status = 'offen' AND nachricht_id IS NULL "
            "AND (kanal_id IS NULL OR kanal_id != :kanal OR post_fehler IS NOT NULL)",
            gilde_id,
            kanal=kanal_id,
        )
    for t in ohne:
        await termine.geaendert(d, gilde_id, t["id"], t["version"])


def _posts_veraltet(c, gilde_id: int) -> list[int]:
    """Nach einem Sprachwechsel: offene Termine mit Post gelten als nicht gepostet, damit der
    Schreiber sie in der neuen Sprache neu baut (Knoepfe und Bild gleich mit). Gibt ihre Nummern."""
    ids = [
        z["id"]
        for z in in_gilde(
            c,
            "SELECT id FROM termine WHERE gilde_id = :gilde_id AND status = 'offen' "
            "AND nachricht_id IS NOT NULL",
            gilde_id,
        )
    ]
    in_gilde(
        c,
        "UPDATE termine SET gepostet_version = NULL WHERE gilde_id = :gilde_id "
        "AND status = 'offen' AND nachricht_id IS NOT NULL",
        gilde_id,
    )
    return ids


@router.put("/v1/gilde/termine", response_model=EinstellungenAntwort)
async def einstellungen_setzen(
    request: Request, e: TerminEinstellungen, zugang: VerwalterInGilde
) -> dict:
    """Setzt Kanal, Zeitzone, Rollen, Rueckblick-Kanal und Sprache (Verwalter), geprueft bei
    Discord. Eine neue Kanalwahl oder `probe` sendet eine Probe-Nachricht. Fehlende Felder
    (`rueckblick_kanal_id` bei App 1.0.1) lassen den Stand.
    """
    d = dienste_von(request)
    termine.zone_pruefen(e.zeitzone)
    if any(not NUMMER.fullmatch(r) for r in e.rollen):
        raise ApiFehler(422, "ungueltig", {"feld": "rollen"})
    if e.sprache is not None and e.sprache not in sprache.angeboten(d.betrieb):
        raise ApiFehler(422, "ungueltig", {"feld": "sprache"})
    with d.db.verbinden() as c:
        g = c.execute(
            "SELECT discord_guild_id, ohne_bot, termin_kanal_id, rueckblick_kanal_id, "
            "rueckblick_kanal_name, sprache FROM gilden WHERE id = ?",
            (zugang.gilde_id,),
        ).fetchone()
    rb_neu = "rueckblick_kanal_id" in e.model_fields_set
    rb_kanal = e.rueckblick_kanal_id if rb_neu else g["rueckblick_kanal_id"]
    rb_name = None if rb_neu else g["rueckblick_kanal_name"]
    discord = e.kanal_id is not None or bool(e.rollen) or (rb_neu and rb_kanal is not None)
    if discord and g["ohne_bot"]:
        raise ApiFehler(409, "braucht_bot")
    if discord and d.bot.konfig is None:
        raise ApiFehler(424, "discord_nicht_erreichbar")
    kanal_name = None
    guild = g["discord_guild_id"]
    if e.kanal_id is not None:
        kanal_name = await asyncio.to_thread(_kanal_name, d, guild, e.kanal_id, "kanal_id")
    if rb_neu and rb_kanal is not None:
        rb_name = await asyncio.to_thread(_kanal_name, d, guild, rb_kanal, "rueckblick_kanal_id")
    if e.rollen:
        await asyncio.to_thread(_rollen_pruefen, d, guild, e.rollen)
    with d.db.verbinden() as c:
        c.execute(
            "UPDATE gilden SET zeitzone = ?, termin_kanal_id = ?, termin_kanal_name = ?, "
            "termin_rollen = ?, rueckblick_kanal_id = ?, rueckblick_kanal_name = ? WHERE id = ?",
            (
                e.zeitzone,
                e.kanal_id,
                kanal_name,
                json.dumps(list(dict.fromkeys(e.rollen))),
                rb_kanal,
                rb_name,
                zugang.gilde_id,
            ),
        )
        neu_bauen = []
        if e.sprache is not None and e.sprache != g["sprache"]:
            c.execute("UPDATE gilden SET sprache = ? WHERE id = ?", (e.sprache, zugang.gilde_id))
            neu_bauen = _posts_veraltet(c, zugang.gilde_id)
        gilde_sprache = discord_sprache(d, c, zugang.gilde_id)
    for termin_id in neu_bauen:
        if d.termin_post is not None:
            d.termin_post(termin_id)
    if e.kanal_id is not None:
        await _ungepostete_umziehen(d, zugang.gilde_id, e.kanal_id)
    proben = {}
    if e.kanal_id is not None and (e.probe or e.kanal_id != g["termin_kanal_id"]):
        proben["probe"], nummer = await asyncio.to_thread(_probe, d, e.kanal_id, gilde_sprache)
        _probe_merken(d, nummer, e.kanal_id, zugang.gilde_id)
    if rb_kanal is not None and (e.rueckblick_probe or rb_kanal != g["rueckblick_kanal_id"]):
        ergebnis = await asyncio.to_thread(_probe_rueckblick, request, d, rb_kanal, gilde_sprache)
        proben["rueckblick_probe"] = ergebnis[0]
        _probe_merken(d, ergebnis[1], rb_kanal, zugang.gilde_id)
    return _einstellungen(d, zugang.gilde_id, proben)

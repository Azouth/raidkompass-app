"""Discord-Interaktionen per HTTP: Eingang, Pruefung und Weiche fuer alle Knoepfe des Bots.

Jeder Klick ist mit Ed25519 signiert; Signatur und Zeit werden geprueft, sonst 401. Die Weiche
leitet nach der Vorsilbe der `custom_id`. Klicks zaehlen nur von berechtigten Betreibern bzw.
freien Verwaltern. Kein Netzaufruf im Weg (Discord wartet 3 Sekunden).
"""

from __future__ import annotations

import inspect
import json
import re
from collections.abc import Awaitable, Callable

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from coach_server import gilden, gilden_verwaltung, sprache, termin_discord
from coach_server.admin import MitgliedAenderung, mitglied_aendern_durch
from coach_server.anmeldung import Mitglied, mitglied_aus
from coach_server.bot import KNOPF_MUSTER, entwerten
from coach_server.dienste import ApiFehler, Dienste, dienste_von
from coach_server.eingabe import absender
from coach_server.uhr import zeit_text

router = APIRouter()
GILDE_KNOPF = re.compile(r"gilde:(liste|frei|ablehnen):([0-9]{1,16})(?::([0-9]{1,16}))?")
LISTE_MAX = 5  # Discord: hoechstens 5 Reihen Knoepfe je Nachricht
PING, KNOPF, FENSTER = 1, 3, 5  # Arten eingehender Interaktionen (Typ 3 auch Auswahlmenues)
PONG, ANTWORT, BESTAETIGT, NACHRICHT_ERSETZEN = 1, 4, 6, 7  # Arten der Antwort
NUR_ICH = 64  # Antwort sieht nur, wer geklickt hat


def signatur_gueltig(
    schluessel_hex: str, signatur_hex: str, zeitstempel: str, koerper: bytes
) -> bool:
    """Ed25519-Pruefung nach Discord: signiert sind Zeitstempel und Koerper zusammen."""
    if len(signatur_hex) != 128:
        return False
    try:
        schluessel = Ed25519PublicKey.from_public_bytes(bytes.fromhex(schluessel_hex))
        schluessel.verify(bytes.fromhex(signatur_hex), zeitstempel.encode() + koerper)
    except (ValueError, InvalidSignature):
        return False
    return True


def _zeit_passt(d: Dienste, zeitstempel: str) -> bool:
    """Zeitstempel (Unix-Sekunden) liegt hoechstens `interaktion.zeit_toleranz_s` daneben."""
    if not zeitstempel.isascii() or not zeitstempel.isdigit() or len(zeitstempel) > 12:
        return False
    abstand = abs(d.uhr.jetzt().timestamp() - int(zeitstempel))
    return abstand <= d.betrieb["interaktion"]["zeit_toleranz_s"]


def _nur_ich(text: str) -> dict:
    """Antwort, die nur der Klickende sieht."""
    return {"type": ANTWORT, "data": {"content": text, "flags": NUR_ICH}}


def _dict(wert: object) -> dict:
    """Teil einer Nachricht als dict; alles andere (auch signierter Unsinn) wird zu {}."""
    return wert if isinstance(wert, dict) else {}


def _admin_zu(d: Dienste, discord_id: str) -> Mitglied | None:
    """Ungesperrter Betreiber mit dieser Discord-ID oder None. Die ID muss in `ADMIN_DISCORD_IDS`
    stehen: Wer dort gestrichen ist, entscheidet ueber Discord nichts mehr.
    """
    if discord_id not in d.konfig.admin_discord_ids:
        return None
    with d.db.verbinden() as c:
        zeile = c.execute("SELECT * FROM mitglieder WHERE discord_id = ?", (discord_id,)).fetchone()
    if zeile is None:
        return None
    konto = mitglied_aus(d, zeile, zeit_text(d.uhr.jetzt()))
    return konto if konto.status == "aktiv" and konto.betreiber else None


def _schon_entschieden(d: Dienste, mitglied_id: int, gilde_id: int) -> dict:
    """Doppelter Klick oder anderswo entschieden: Text sagt den Stand, Knoepfe weg."""
    with d.db.verbinden() as c:
        zeile = c.execute(
            "SELECT m.name, s.status FROM mitglieder m LEFT JOIN mitgliedschaften s "
            "ON s.mitglied_id = m.id AND s.gilde_id = ? WHERE m.id = ?",
            (gilde_id, mitglied_id),
        ).fetchone()
    wort = "freigeschaltet" if zeile["status"] == "frei" else "abgelehnt"
    text = f"{entwerten(zeile['name'])} ist schon {wort}."
    return {"type": NACHRICHT_ERSETZEN, "data": {"content": text, "components": []}}


def _knopf_alt(d: Dienste, daten: dict, gilde: str = sprache.STANDARD) -> dict:
    """ "Dieser Knopf geht nicht mehr." in der Sprache des Klickenden."""
    return _nur_ich(
        sprache.t(sprache.des_klicks(daten, d.betrieb, gilde), "discord.antwort.knopf_alt")
    )


def _gilden_liste(d: Dienste, gilde_id: int, ersetzen: bool, sp: str) -> dict:
    """Wartende Anmeldungen der Gilde nur fuer den Klickenden, je mit Freischalten und Ablehnen
    (`sp`: seine Sprache)."""
    with d.db.verbinden() as c:
        wartende = gilden_verwaltung.wartende(c, gilde_id, LISTE_MAX)
    reihen = [
        {
            "type": 1,
            "components": [
                {
                    "type": 2,
                    "style": 3,
                    "label": sprache.t(sp, "discord.knopf.freischalten", name=z["name"])[:80],
                    "custom_id": f"gilde:frei:{gilde_id}:{z['id']}",
                },
                {
                    "type": 2,
                    "style": 4,
                    "label": sprache.t(sp, "discord.knopf.ablehnen"),
                    "custom_id": f"gilde:ablehnen:{gilde_id}:{z['id']}",
                },
            ],
        }
        for z in wartende
    ]
    text = sprache.t(sp, "discord.gilde.liste" if wartende else "discord.gilde.liste_leer")
    daten = {"content": text, "components": reihen, "flags": NUR_ICH}
    return {"type": NACHRICHT_ERSETZEN if ersetzen else ANTWORT, "data": daten}


async def _gilden_knopf(d: Dienste, daten: dict) -> dict:
    """Klick auf einen Knopf im Gildenkanal oder in der Liste nur fuer den Verwalter."""
    treffer = GILDE_KNOPF.fullmatch(str(_dict(daten.get("data")).get("custom_id", "")))
    if treffer is None:
        return _knopf_alt(d, daten)
    was, gilde_id = treffer.group(1), int(treffer.group(2))
    with d.db.verbinden() as c:
        sp = sprache.des_klicks(daten, d.betrieb, gilden.discord_sprache(d, c, gilde_id))
    konto = gilden_verwaltung.knopf_pruefen(d, gilde_id, daten)
    if konto is None:
        return _nur_ich(sprache.t(sp, "discord.gilde.nur_verwalter"))
    if was == "liste":
        nachricht = str(_dict(daten.get("message")).get("id", ""))
        with d.db.verbinden() as c:
            gemerkt = c.execute(
                "SELECT 1 FROM bot_nachrichten WHERE id = ? AND art = 'gilde' AND gilde_id = ?",
                (nachricht, gilde_id),
            ).fetchone()
        if gemerkt is None:
            return _nur_ich(sprache.t(sp, "discord.antwort.knopf_alt"))
        return _gilden_liste(d, gilde_id, ersetzen=False, sp=sp)
    if treffer.group(3) is None:
        return _nur_ich(sprache.t(sp, "discord.antwort.knopf_alt"))
    status = "frei" if was == "frei" else "abgelehnt"
    anfrage = gilden_verwaltung.Verwalten(status=status)
    try:
        await gilden_verwaltung.verwalten(d, gilde_id, int(treffer.group(3)), anfrage, konto, "bot")
    except ApiFehler as fehler:
        if fehler.code not in ("schon_entschieden", "nicht_gefunden"):
            return _nur_ich(sprache.t(sp, "discord.gilde.fehler", code=fehler.code))
    return _gilden_liste(d, gilde_id, ersetzen=True, sp=sp)


async def _freischalten(d: Dienste, daten: dict) -> dict:
    """Wertet einen Klick auf "Freischalten" oder "Ablehnen" aus."""
    treffer = KNOPF_MUSTER.fullmatch(str(_dict(daten.get("data")).get("custom_id", "")))
    if treffer is None:
        return _nur_ich("Dieser Knopf geht nicht mehr.")
    nutzer = _dict(_dict(daten.get("member")).get("user")) or _dict(daten.get("user"))
    admin = _admin_zu(d, str(nutzer.get("id", "")))
    if admin is None:
        return _nur_ich("Das dürfen nur Admins.")
    entscheidung, mitglied_id = treffer.group(1), int(treffer.group(2))
    nachricht = str(_dict(daten.get("message")).get("id", ""))
    with d.db.verbinden() as c:
        # Der Knopf gilt nur zusammen mit genau der gemerkten Nachricht; die Gilde
        # kommt aus dieser Nachricht, nie aus dem Klick.
        gemerkt = c.execute(
            "SELECT b.gilde_id FROM bot_nachrichten b JOIN mitglieder m ON m.id = b.mitglied_id "
            "WHERE b.id = ? AND b.mitglied_id = ? AND b.art = 'anmeldung' "
            "AND b.gilde_id IS NOT NULL",
            (nachricht, mitglied_id),
        ).fetchone()
    if gemerkt is None:
        return _nur_ich("Die Anmeldung gibt es nicht mehr.")
    gilde_id = gemerkt["gilde_id"]
    status = "frei" if entscheidung == "frei" else "abgelehnt"
    aenderung = MitgliedAenderung(status=status, gilde_id=gilde_id)
    try:
        # `nur_wenn`: der Status wird in derselben Transaktion wie die Aenderung geprueft.
        await mitglied_aendern_durch(d, mitglied_id, aenderung, admin, "discord", nur_wenn="wartet")
    except ApiFehler as fehler:
        if fehler.code == "schon_entschieden":
            return _schon_entschieden(d, mitglied_id, gilde_id)
        return _nur_ich(f"Hat nicht geklappt ({fehler.code}).")
    return {"type": BESTAETIGT}


Auswertung = Callable[[Dienste, dict], "dict | Awaitable[dict]"]
# Vorsilbe der custom_id -> Auswertung. Neue Knoepfe: eigene Vorsilbe, ein Eintrag hier.
WEICHE: dict[str, Auswertung] = {
    "anmeldung": _freischalten,
    "gilde": _gilden_knopf,  # Gildenkanal und Liste fuer Verwalter
    termin_discord.VORSILBE: termin_discord.klick,  # Raid-Anmeldung
    "ticket": lambda d, daten: d.hilfe_tickets.klick(daten),
}


async def _weiterleiten(d: Dienste, daten: dict) -> dict:
    """Gibt den Klick an die Auswertung seiner Vorsilbe weiter."""
    knopf = str(_dict(daten.get("data")).get("custom_id", ""))
    auswertung = WEICHE.get(knopf.split(":", 1)[0])
    if auswertung is None:
        return _knopf_alt(d, daten)
    antwort = auswertung(d, daten)
    return await antwort if inspect.isawaitable(antwort) else antwort


@router.post("/discord/interaktion")
async def interaktion(request: Request) -> JSONResponse:
    """Eingang fuer Discord: Signatur und Zeit pruefen, PING beantworten, Knoepfe auswerten."""
    d = dienste_von(request)
    grenzen = d.betrieb["interaktion"]
    if not d.begrenzer.erlaubt("interaktion", absender(request), grenzen["je_min"], 60):
        return JSONResponse({"fehler": "zu_viele_anfragen"}, status_code=429)
    if d.bot.schluessel is None:
        # Ohne Bot oder solange der Schluessel fehlt, gibt es die Knoepfe nicht (wie /auth/test).
        return JSONResponse({"fehler": "nicht_gefunden"}, status_code=404)
    koerper = await request.body()
    signatur = request.headers.get("x-signature-ed25519", "")
    zeitstempel = request.headers.get("x-signature-timestamp", "")
    if (
        len(koerper) > grenzen["koerper_kb"] * 1024
        or not signatur_gueltig(d.bot.schluessel, signatur, zeitstempel, koerper)
        or not _zeit_passt(d, zeitstempel)
    ):
        return JSONResponse({"fehler": "signatur"}, status_code=401)
    try:
        daten = json.loads(koerper)
    except ValueError:
        daten = None
    if not isinstance(daten, dict):
        return JSONResponse({"fehler": "ungueltig"}, status_code=400)
    if daten.get("type") == PING:
        return JSONResponse({"type": PONG})
    if daten.get("type") in (KNOPF, FENSTER):
        return JSONResponse(await _weiterleiten(d, daten))
    return JSONResponse({"fehler": "ungueltig"}, status_code=400)

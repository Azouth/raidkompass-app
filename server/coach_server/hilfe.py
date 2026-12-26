"""Routen der Hilfesitzung: anfragen, anbieten, zusagen, beenden, Hinweis.

Fremde Sitzungen liefern 404 (keine Auflistung moeglich), verbotene Uebergaenge 409. Hinweise
gehen nur an das Mitglied einer aktiven Sitzung und werden nie gespeichert.
"""

from __future__ import annotations

import re
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from coach_server import gilden, sprache
from coach_server.anmeldung import mitglied_aus
from coach_server.dienste import ApiFehler, Dienste, dienste_von
from coach_server.eingabe import text_bereinigen
from coach_server.hilfe_daten import (
    beende_grund,
    beenden,
    melden,
    nachricht,
    offene_von,
    seite_von,
    sitzung_laden,
    uebergang,
)
from coach_server.uhr import zeit_text
from coach_server.zugriff import Angemeldet, IdPfad

router = APIRouter(prefix="/v1/hilfe")
ZIEL_MUSTER = re.compile(r"[a-z0-9_:-]{1,40}")


class HilfeStart(BaseModel):
    """Leer: das Mitglied fragt an. Mit `mitglied_id`: ein Admin bietet Hilfe an."""

    mitglied_id: int | None = Field(default=None, ge=1, le=2**53)


class Zusage(BaseModel):
    """Ja des Mitglieds mit der Version des Textes, den es vor Beginn gesehen hat (Nachweis)."""

    text_version: int | None = Field(default=None, ge=1, le=100000)


class Hinweis(BaseModel):
    """Hervorheben eines Elements (`ziel`) oder eine kurze Nachricht (`text`)."""

    art: Literal["hervorheben", "nachricht"]
    ziel: str | None = None
    text: str | None = None


def _laufzeit(d: Dienste, minuten_schluessel: str) -> str:
    """Ablaufzeitpunkt ab jetzt nach `betrieb.json` `hilfe.<schluessel>`."""
    minuten = d.betrieb["hilfe"][minuten_schluessel]
    return zeit_text(d.uhr.jetzt() + timedelta(minutes=minuten))


async def oeffnen(d: Dienste, mitglied_id: int, admin_id: int | None) -> int:
    """Legt eine Sitzung `angefragt` an (ohne `admin_id` vom Mitglied, sonst vom Admin); 409, wenn
    schon eine offen ist, 429 bei zu vielen.
    """
    wer = "admin" if admin_id is not None else "mitglied"
    schluessel = str(admin_id if admin_id is not None else mitglied_id)
    if not d.begrenzer.erlaubt("hilfe_neu", schluessel, d.betrieb["hilfe"]["je_stunde"], 3600):
        raise ApiFehler(429, "zu_viele_anfragen")
    with d.db.verbinden() as c:
        if offene_von(c, mitglied_id) is not None:
            raise ApiFehler(409, "hilfe_offen")
        if uebergang(None, None, "anfragen" if wer == "mitglied" else "anbieten", wer) is None:
            raise ApiFehler(409, "nicht_erlaubt")
        lauf = c.execute(
            "INSERT INTO hilfesitzungen (mitglied_id, admin_id, gestartet_von, status, "
            "angefragt_um, laeuft_ab) VALUES (?, ?, ?, 'angefragt', ?, ?)",
            (mitglied_id, admin_id, wer, zeit_text(d.uhr.jetzt()), _laufzeit(d, "anfrage_min")),
        )
        sitzung_id = lauf.lastrowid
    art = "hilfe:angefragt" if wer == "mitglied" else "hilfe:angeboten"
    await d.ereignisse.server_ereignis(mitglied_id, art, {})
    await melden(d, sitzung_id)
    return sitzung_id


def _eigene(d: Dienste, sitzung_id: int, ich) -> tuple:
    """Sitzung und meine Seite darin; fremde Sitzungen sind nicht vorhanden (404)."""
    with d.db.verbinden() as c:
        s = sitzung_laden(c, sitzung_id)
    seite = seite_von(s, ich.id, ich.betreiber) if s is not None else None
    if seite is None:
        raise ApiFehler(404, "nicht_gefunden")
    return s, seite


def _antwort(d: Dienste, sitzung_id: int) -> dict:
    """Stand der Sitzung wie in der Live-Nachricht (ohne `v` und `typ`)."""
    with d.db.verbinden() as c:
        stand = nachricht(sitzung_laden(c, sitzung_id))
    return {k: w for k, w in stand.items() if k not in ("v", "typ")}


@router.post("")
async def hilfe_starten(request: Request, anfrage: HilfeStart, ich: Angemeldet) -> dict:
    """Mitglied fragt an (leer) oder Admin bietet einem Mitglied Hilfe an (`mitglied_id`)."""
    d = dienste_von(request)
    if anfrage.mitglied_id is None:
        return _antwort(d, await oeffnen(d, ich.id, None))
    if not ich.betreiber:
        raise ApiFehler(403, "rolle_fehlt")
    if anfrage.mitglied_id == ich.id:
        raise ApiFehler(409, "nicht_erlaubt")
    with d.db.verbinden() as c:
        zeile = c.execute(
            "SELECT * FROM mitglieder WHERE id = ?", (anfrage.mitglied_id,)
        ).fetchone()
        if zeile is None:
            raise ApiFehler(404, "nicht_gefunden")
        ziel = mitglied_aus(d, zeile, zeit_text(d.uhr.jetzt()))
        if not gilden.hat_zugang(d, c, ziel):
            raise ApiFehler(409, "nicht_frei")
    return _antwort(d, await oeffnen(d, anfrage.mitglied_id, ich.id))


async def _helfer_binden(d: Dienste, s, admin_id: int) -> None:
    """Ein Admin sagt einer Anfrage zu: Sie bleibt `angefragt`, jetzt nur mit ihm; das Mitglied
    sieht den Dialog "{name} moechte dir helfen".
    """
    with d.db.verbinden() as c:
        geaendert = c.execute(
            "UPDATE hilfesitzungen SET admin_id = ?, laeuft_ab = ? "
            "WHERE id = ? AND status = 'angefragt' AND admin_id IS NULL",
            (admin_id, _laufzeit(d, "anfrage_min"), s["id"]),
        ).rowcount
    if not geaendert:
        raise ApiFehler(409, "nicht_erlaubt")
    await melden(d, s["id"])


@router.post("/{sitzung_id}/zusagen")
async def hilfe_zusagen(
    request: Request, sitzung_id: IdPfad, ich: Angemeldet, zusage: Zusage | None = None
) -> dict:
    """Admin: einer Anfrage zusagen (bindet ihn als Helfer). Mitglied: Ja zu genau diesem Helfer,
    mit Version und Sprache (`?sprache=`) des gezeigten Textes; erst das macht die Sitzung aktiv."""
    d = dienste_von(request)
    s, seite = _eigene(d, sitzung_id, ich)
    neu = uebergang(s["status"], s["gestartet_von"], "zusagen", seite, s["admin_id"] is not None)
    if neu is None:
        raise ApiFehler(409, "nicht_erlaubt")
    text_version = zusage.text_version if zusage is not None else None
    if seite == "mitglied" and text_version is None:
        raise ApiFehler(422, "ungueltig", {"felder": ["text_version"]})
    # Eine aktive Sitzung je Admin, vor dem Binden geprueft, damit ein beschaeftigter Admin keine
    # Anfrage festhaelt.
    admin_id = ich.id if seite == "admin" else s["admin_id"]
    with d.db.verbinden() as c:
        belegt = c.execute(
            "SELECT 1 FROM hilfesitzungen WHERE admin_id = ? AND status = 'aktiv'", (admin_id,)
        ).fetchone()
    if belegt:
        raise ApiFehler(409, "admin_belegt" if seite == "admin" else "admin_beschaeftigt")
    if neu == "angefragt":
        await _helfer_binden(d, s, ich.id)
        return _antwort(d, sitzung_id)
    with d.db.verbinden() as c:
        geaendert = c.execute(
            "UPDATE hilfesitzungen SET status = 'aktiv', begonnen_um = ?, laeuft_ab = ?, "
            "zustimmung_text = ?, zustimmung_sprache = ? "
            "WHERE id = ? AND status = 'angefragt' AND admin_id = ?",
            (
                zeit_text(d.uhr.jetzt()),
                _laufzeit(d, "dauer_max_min"),
                text_version,
                sprache.nachweis(request, d.betrieb) if text_version is not None else None,
                sitzung_id,
                admin_id,
            ),
        ).rowcount
        # Ein Ticket mit Live-Wunsch gilt als beantwortet, sobald jemand live hilft.
        c.execute(
            "UPDATE tickets SET live_status = 'beantwortet' WHERE mitglied_id = ? "
            "AND live_status = 'wartet'",
            (s["mitglied_id"],),
        )
    if not geaendert:
        raise ApiFehler(409, "nicht_erlaubt")
    await d.ereignisse.server_ereignis(s["mitglied_id"], "hilfe:begonnen", {})
    await melden(d, sitzung_id)
    return _antwort(d, sitzung_id)


@router.post("/{sitzung_id}/beenden")
async def hilfe_beenden(request: Request, sitzung_id: IdPfad, ich: Angemeldet) -> dict:
    """Beenden, Ablehnen oder Zurueckziehen; beide Seiten duerfen das."""
    d = dienste_von(request)
    s, seite = _eigene(d, sitzung_id, ich)
    if uebergang(s["status"], s["gestartet_von"], "beenden", seite) is None:
        raise ApiFehler(409, "nicht_erlaubt")
    await beenden(d, sitzung_id, beende_grund(s["status"], s["gestartet_von"], seite))
    return _antwort(d, sitzung_id)


@router.post("/{sitzung_id}/hinweis")
async def hilfe_hinweis(
    request: Request, sitzung_id: IdPfad, hinweis: Hinweis, ich: Angemeldet
) -> dict:
    """Hervorheben oder Nachricht an das Mitglied; nur der Admin einer aktiven Sitzung."""
    d = dienste_von(request)
    s, seite = _eigene(d, sitzung_id, ich)
    if uebergang(s["status"], s["gestartet_von"], "hinweis", seite) is None:
        raise ApiFehler(409, "nicht_erlaubt")
    if not d.begrenzer.erlaubt("hinweis", str(ich.id), d.betrieb["hilfe"]["hinweise_je_min"], 60):
        raise ApiFehler(429, "zu_viele_anfragen")
    weiter = {"v": 1, "typ": "hinweis", "id": sitzung_id, "art": hinweis.art}
    if hinweis.art == "hervorheben":
        if not isinstance(hinweis.ziel, str) or not ZIEL_MUSTER.fullmatch(hinweis.ziel):
            raise ApiFehler(422, "ungueltig")
        weiter["ziel"] = hinweis.ziel
    else:
        maximal = d.betrieb["grenzen"]["hinweis_zeichen"]
        text = text_bereinigen(hinweis.text, maximal + 1, mehrzeilig=True)
        if not text:
            raise ApiFehler(422, "text_leer")
        if len(text) > maximal:
            raise ApiFehler(422, "text_zu_lang")
        weiter["text"] = text
    await d.live.an_mitglied(s["mitglied_id"], weiter)
    return {"ok": True}

"""Nutzung ohne Gilde: Discord ist nur der Ausweis, es gibt keine Mitgliedschaft, also sieht keine
Gilde etwas von der Person.

Zugelassen wird nur, solange der Betreiber-Schalter "Anmeldung ohne Gilde" offen ist; wer
zugelassen ist, bleibt es. Nur Apps mit `X-Ohne-Gilde: 1` kennen das. Zeigt Discord ein
zugelassenes Konto spaeter in einer aktiven Gilde, entsteht ein Angebot statt einer
Mitgliedschaft.
"""

from __future__ import annotations

from sqlite3 import Connection, Row

from fastapi import APIRouter, Request
from pydantic import BaseModel, StrictBool

from coach_server import gilden, gilden_verwaltung
from coach_server.dienste import ApiFehler, Dienste, dienste_von
from coach_server.uhr import zeit_text
from coach_server.zugriff import Betreiber, IdPfad, Kontozugang, betreiber_noetig

router = APIRouter(prefix="/v1/gilden/angebote")
admin_router = APIRouter(prefix="/v1/admin/ohne-gilde", dependencies=[betreiber_noetig()])

SCHALTER = "ohne_gilde_offen"
KOPF = "x-ohne-gilde"


def app_kann(kopfzeilen) -> bool:
    """Ob die App die Nutzung ohne Gilde kennt (Kopfzeile `X-Ohne-Gilde: 1`)."""
    return kopfzeilen.get(KOPF) == "1"


# ------------------------------------------------------------------ Schalter und Zulassung


def offen(c: Connection) -> bool:
    """Schalter "Anmeldung ohne Gilde": offen oder (Standard) geschlossen."""
    zeile = c.execute("SELECT wert FROM schalter WHERE name = ?", (SCHALTER,)).fetchone()
    return zeile is not None and zeile["wert"] == 1


def schalter_lesen(c: Connection) -> dict:
    """Stand des Schalters fuer den Admin: offen, seit wann, wie viele Konten zugelassen sind."""
    zeile = c.execute("SELECT wert, geaendert FROM schalter WHERE name = ?", (SCHALTER,)).fetchone()
    konten = c.execute(
        "SELECT COUNT(*) FROM mitglieder WHERE ohne_gilde_seit IS NOT NULL"
    ).fetchone()[0]
    return {
        "offen": zeile is not None and zeile["wert"] == 1,
        "geaendert": zeile["geaendert"] if zeile else None,
        "konten": konten,
    }


def zulassen(d: Dienste, c: Connection, mitglied_id: int) -> bool:
    """Ob das Konto ohne Gilde arbeiten darf; ist der Schalter offen, wird es jetzt zugelassen."""
    if gilden.ohne_gilde_zugelassen(c, mitglied_id):
        return True
    if not offen(c):
        return False
    c.execute(
        "UPDATE mitglieder SET ohne_gilde_seit = ? WHERE id = ?",
        (zeit_text(d.uhr.jetzt()), mitglied_id),
    )
    return True


def ohne_treffer(c: Connection, konto: Row | None, app_kann_es: bool) -> str | None:
    """Anmeldung ohne Treffer in einer aktiven Gilde: None, wenn sie weitergeht, sonst der Grund der
    Ablehnung (`kein_mitglied` fuer alte Apps, `ohne_gilde_zu` bei geschlossenem Schalter fuer
    Konten, die noch nie zugelassen waren).
    """
    if not app_kann_es:
        return "kein_mitglied"
    if konto is not None and konto["ohne_gilde_seit"] is not None:
        return None
    return None if offen(c) else "ohne_gilde_zu"


# ------------------------------------------------------------------ Angebote


def _vorrecht(d: Dienste, c: Connection, gilde_id: int, discord_id: str) -> bool:
    """Wer eine Gilde fuehrt, wird dort ohne Angebot Mitglied: Betreiber und konfigurierter
    Verwalter in der Heimat, die vom Discord-Admin benannte Person in jeder anderen Gilde."""
    if gilde_id == gilden.heimat_id(d, c):
        return (
            discord_id in d.konfig.admin_discord_ids
            or discord_id == d.konfig.heimat.verwalter_discord_id
        )
    return (
        c.execute(
            "SELECT 1 FROM gilden_zustimmungen WHERE gilde_id = ? AND verwalter_discord_id = ? "
            "AND verwalter_seit IS NULL",
            (gilde_id, discord_id),
        ).fetchone()
        is not None
    )


def aufteilen(
    d: Dienste, c: Connection, mitglied_id: int, discord_id: str, treffer: list[int]
) -> tuple[list[int], list[int]]:
    """Treffer einer Anmeldung: (Mitgliedschaft wie bisher, Angebot).

    Angebote gibt es nur fuer zugelassene Konten und nur fuer Gilden, in denen sie noch keine
    laufende Mitgliedschaft haben (keine oder beendet).
    """
    if not gilden.ohne_gilde_zugelassen(c, mitglied_id):
        return list(treffer), []
    laufend = {
        z["gilde_id"] for z in gilden.mitgliedschaften(c, mitglied_id) if z["status"] != "beendet"
    }
    mitglied = [g for g in treffer if g in laufend or _vorrecht(d, c, g, discord_id)]
    return mitglied, [g for g in treffer if g not in mitglied]


def angebote_abgleichen(
    d: Dienste, c: Connection, mitglied_id: int, neu: list[int], ohne: list[int]
) -> None:
    """Nach einer Anmeldung: Angebote fuer `neu` anlegen oder ihre Discord-Bestaetigung
    erneuern (die Antwort "nein" bleibt), Angebote fuer `ohne` (laut Discord kein Mitglied) weg."""
    jetzt = zeit_text(d.uhr.jetzt())
    for gilde_id in neu:
        c.execute(
            "INSERT INTO gilden_angebote (mitglied_id, gilde_id, seit, discord_bestaetigt) "
            "VALUES (?1, ?2, ?3, ?3) ON CONFLICT (mitglied_id, gilde_id) "
            "DO UPDATE SET discord_bestaetigt = ?3",
            (mitglied_id, gilde_id, jetzt),
        )
    c.executemany(
        "DELETE FROM gilden_angebote WHERE mitglied_id = ? AND gilde_id = ?",
        [(mitglied_id, g) for g in ohne],
    )


def _gueltige(c: Connection, mitglied_id: int, gilde_id: int | None = None) -> list[Row]:
    """Gueltige Angebote des Kontos, mit `gilde_id` nur das dieser Gilde. Gueltig heisst: Gilde
    aktiv und dort (noch) keine laufende Mitgliedschaft; eine spaeter anders entstandene (Bot,
    Betreiber) verdraengt das Angebot.
    """
    return c.execute(
        "SELECT a.*, g.name FROM gilden_angebote a JOIN gilden g ON g.id = a.gilde_id "
        "WHERE a.mitglied_id = :ich AND (:gilde IS NULL OR a.gilde_id = :gilde) "
        "AND g.status = 'aktiv' AND NOT EXISTS (SELECT 1 FROM mitgliedschaften s WHERE "
        "s.gilde_id = a.gilde_id AND s.mitglied_id = a.mitglied_id AND s.status != 'beendet') "
        "ORDER BY a.gilde_id",
        {"ich": mitglied_id, "gilde": gilde_id},
    ).fetchall()


def fuer_app(c: Connection, mitglied_id: int) -> dict:
    """Was die App ohne freie Gilde braucht: Angebote und ob eine eigene Mitgliedschaft wartet. Den
    Namen einer Gilde, in der man nicht frei ist, nennt der Server nicht.
    """
    wartet = any(
        z["status"] == "wartet" and z["gilde_status"] == "aktiv"
        for z in gilden.mitgliedschaften(c, mitglied_id)
    )
    return {
        "angebote": [
            {"id": a["gilde_id"], "name": a["name"], "status": a["status"]}
            for a in _gueltige(c, mitglied_id)
        ],
        "wartet": wartet,
    }


def _angebot(c: Connection, mitglied_id: int, gilde_id: int) -> Row:
    """Das eigene, gueltige Angebot einer Gilde; sonst 404 (fremde Gilden bleiben unsichtbar)."""
    zeilen = _gueltige(c, mitglied_id, gilde_id)
    if not zeilen:
        raise ApiFehler(404, "nicht_gefunden")
    return zeilen[0]


@router.post("/{gilde_id}/beitreten")
async def beitreten(request: Request, gilde_id: IdPfad, ich: Kontozugang) -> dict:
    """ "Beitreten": aus dem Angebot wird eine Mitgliedschaft, nach denselben Regeln wie bei der
    Anmeldung (warten auf Freischaltung oder frei); die Bestaetigung durch Discord bleibt die vom
    Zeitpunkt des Angebots.
    """
    d = dienste_von(request)
    with d.db.verbinden() as c:
        angebot = _angebot(c, ich.id, gilde_id)
        c.execute(
            "DELETE FROM gilden_angebote WHERE mitglied_id = ? AND gilde_id = ?",
            (ich.id, gilde_id),
        )
        abgleich = gilden.anmeldung_abgleichen(
            d, c, ich.id, ich.discord_id, [gilde_id], bestaetigt=angebot["discord_bestaetigt"]
        )
    await d.ereignisse.server_ereignis(ich.id, "gilde:beitritt", {"gilde_id": gilde_id})
    if abgleich.neu_wartend:
        # Gilde mit "erst freischalten": die Verwalter bekommen die Anfrage in der Glocke, wie nach
        # einer Anmeldung (`auth.py`).
        await gilden_verwaltung.anfragen_neu(d, ich.id, abgleich.neu_wartend)
    await d.live.rechte_neu_lesen(ich.id)
    await d.live.an_mitglied(ich.id, {"v": 1, "typ": "zugang"})
    await d.live.mitglied_geaendert(ich.id)
    d.bot.anmeldungen_melden()  # wartet die neue Mitgliedschaft auf Freischaltung: Meldung
    return {"ok": True}


@router.post("/{gilde_id}/nein")
async def nicht_beitreten(request: Request, gilde_id: IdPfad, ich: Kontozugang) -> dict:
    """ "Nicht beitreten": die App fragt nicht mehr von selbst; beitreten geht spaeter trotzdem."""
    d = dienste_von(request)
    with d.db.verbinden() as c:
        _angebot(c, ich.id, gilde_id)
        c.execute(
            "UPDATE gilden_angebote SET status = 'nein' WHERE mitglied_id = ? AND gilde_id = ?",
            (ich.id, gilde_id),
        )
    return {"ok": True}


# ------------------------------------------------------------------ Betreiber


class SchalterWahl(BaseModel):
    """Neuer Stand des Schalters."""

    offen: StrictBool


@admin_router.get("")
async def schalter(request: Request) -> dict:
    """Stand des Schalters "Anmeldung ohne Gilde"."""
    d = dienste_von(request)
    with d.db.verbinden() as c:
        return schalter_lesen(c)


@admin_router.put("")
async def schalter_setzen(request: Request, wahl: SchalterWahl, ich: Betreiber) -> dict:
    """Oeffnet oder schliesst die Anmeldung ohne Gilde. Wer schon zugelassen ist, bleibt es; das
    Ereignis `admin:ohne_gilde` beim Betreiber haelt fest, wer wann was gewaehlt hat."""
    d = dienste_von(request)
    with d.db.verbinden() as c:
        c.execute(
            "INSERT INTO schalter (name, wert, geaendert) VALUES (?1, ?2, ?3) "
            "ON CONFLICT (name) DO UPDATE SET wert = ?2, geaendert = ?3",
            (SCHALTER, int(wahl.offen), zeit_text(d.uhr.jetzt())),
        )
        stand = schalter_lesen(c)
    await d.ereignisse.server_ereignis(ich.id, "admin:ohne_gilde", {"offen": wahl.offen})
    return stand

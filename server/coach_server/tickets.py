"""Hilfe-Tickets, Routen: Mitglied schreibt dem Team, Verlauf wie ein Chat, mit Live-Anfrage.

Support-Tickets liest nur der Betreiber, Raid-Lead-Fragen (`art = raidlead`, nur mit `gilden.an`)
die Leads der Gilde; sonst 404. Texte werden bereinigt gespeichert und nur als JSON ausgeliefert.
Ein pausiertes Recht ergibt 403 `recht_pausiert`; ohne Lead oder Verwalter ausser dem Fragenden
409 `keine_leads`.
"""

from __future__ import annotations

import json
from contextlib import suppress
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel

from coach_server import gilden, glocke, rechte
from coach_server.dienste import ApiFehler, dienste_von
from coach_server.hilfe import oeffnen as hilfe_oeffnen
from coach_server.ticket_daten import (
    benachrichtigen,
    darf_als_team,
    detail,
    kontext_pruefen,
    kopf,
    team_gilde,
    team_pruefen,
    text_pruefen,
    ticket_laden,
)
from coach_server.uhr import zeit_text
from coach_server.zugriff import Angemeldet, IdPfad, gilde_aus_kopf

router = APIRouter(prefix="/v1/tickets")


class NeuesTicket(BaseModel):
    """Anfrage: Art, Text, Wunsch nach Live-Hilfe, sichtbarer und abwaehlbarer Kontext."""

    art: Literal["support", "raidlead"] = "support"
    text: str
    live: bool = False
    kontext: dict | None = None


class NeueNachricht(BaseModel):
    """Eine weitere Nachricht im Ticket."""

    text: str


class TicketAenderung(BaseModel):
    """Neuer Status (nur Raid-Lead und Admin)."""

    status: Literal["offen", "in_arbeit", "erledigt"]


@router.post("")
async def ticket_anlegen(request: Request, anfrage: NeuesTicket, ich: Angemeldet) -> dict:
    """Legt ein Ticket an; mit `live` wartet es `hilfe.anfrage_min` Minuten auf eine Antwort."""
    d = dienste_von(request)
    t = d.betrieb["tickets"]
    text = text_pruefen(d, anfrage.text)
    if not d.begrenzer.erlaubt("ticket_neu", str(ich.id), t["je_stunde"], 3600):
        raise ApiFehler(429, "zu_viele_anfragen")
    jetzt = d.uhr.jetzt()
    raidlead = anfrage.art == "raidlead"
    if raidlead and not d.betrieb["gilden"]["an"]:
        raise ApiFehler(404, "nicht_gefunden")
    live = anfrage.live and not raidlead
    bis = zeit_text(jetzt + timedelta(minutes=d.betrieb["hilfe"]["anfrage_min"])) if live else None
    with d.db.verbinden() as c:
        gilde_id = None
        if raidlead:
            zugang = gilden.zugang(d, c, ich, gilde_aus_kopf(request), "mitglied")
            if zugang.rolle == "betreiber":  # ohne eigene Mitgliedschaft keine Frage an die Leads
                raise ApiFehler(404, "nicht_gefunden")
            gilde_id = zugang.gilde_id
            if not c.execute(
                "SELECT 1 FROM mitgliedschaften WHERE gilde_id = ? AND mitglied_id != ? "
                "AND status = 'frei' AND rolle IN ('raidlead', 'verwalter')",
                (gilde_id, ich.id),
            ).fetchone():
                raise ApiFehler(409, "keine_leads")
        recht = "fragen_an_lead" if raidlead else "hilfe_tickets"
        rechte.pruefen(c, ich.id, gilde_id, recht, zeit_text(jetzt))
        offen = c.execute(
            "SELECT COUNT(*) FROM tickets WHERE mitglied_id = ? AND status != 'erledigt'", (ich.id,)
        ).fetchone()[0]
        if offen >= t["offen_max"]:
            raise ApiFehler(409, "zu_viele_tickets")
        lauf = c.execute(
            "INSERT INTO tickets (mitglied_id, art, gilde_id, kontext, live_status, live_bis, "
            "erstellt, aktualisiert) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                ich.id,
                anfrage.art,
                gilde_id,
                "{}" if raidlead else json.dumps(kontext_pruefen(d, anfrage.kontext)),
                "wartet" if live else "keine",
                bis,
                zeit_text(jetzt),
                zeit_text(jetzt),
            ),
        )
        ticket_id = lauf.lastrowid
        c.execute(
            "INSERT INTO ticket_nachrichten (ticket_id, autor_id, von, text, zeit) VALUES (?, "
            "?, 'mitglied', ?, ?)",
            (ticket_id, ich.id, text, zeit_text(jetzt)),
        )
        antwort = detail(d, c, ticket_id, ich, gilde_id)
    await d.ereignisse.server_ereignis(
        ich.id, "ticket:erstellt", {"live": live, "art": anfrage.art}
    )
    await benachrichtigen(d, ticket_id, "neu", live=live, name=ich.name)
    if live:
        # Live-Wunsch heisst: ein Admin darf sofort beitreten (Zustimmung liegt im Haken).
        with suppress(ApiFehler):
            await hilfe_oeffnen(d, ich.id, None)
    if not raidlead:
        # Raid-Lead-Fragen meldet der Bot erst im Gildenkanal, nie im Leitstand.
        d.bot.neues_ticket(ich.name, ich.id)
    return antwort


@router.get("")
async def tickets_liste(request: Request, ich: Angemeldet, alle: bool = False) -> dict:
    """Eigene Tickets; mit `alle` (nur Teams) die, die ich als Team lese, offene zuerst. Offene und
    laufende kommen immer alle, von den erledigten nur die neuesten `liste_erledigt_max`, damit
    sie keine offenen verdraengen.
    """
    d = dienste_von(request)
    seite = "team" if alle else "mitglied"
    # Team: Support nur fuer den Betreiber, Raid-Lead-Fragen nur der Gilde, in der ich in dieser
    # Anfrage Lead bin (NULL: keine), und nur von Fragenden, die dort noch frei sind.
    abfrage = (
        "SELECT t.*, m.name AS name FROM tickets t JOIN mitglieder m ON m.id = t.mitglied_id "
        "WHERE (CASE WHEN :alle THEN (t.art = 'support' AND :betreiber) OR (t.art = 'raidlead' "
        "AND t.gilde_id = :gilde AND EXISTS (SELECT 1 FROM mitgliedschaften s WHERE "
        "s.gilde_id = t.gilde_id AND s.mitglied_id = t.mitglied_id AND s.status = 'frei')) "
        "ELSE t.mitglied_id = :ich END) "
        "AND (t.status = 'erledigt') = :erledigt "
        "ORDER BY t.aktualisiert DESC, t.id DESC LIMIT :grenze"
    )
    with d.db.verbinden() as c:
        gilde = None
        if alle:
            team_pruefen(d, c, ich)
            gilde = team_gilde(d, c, ich, gilde_aus_kopf(request))
        wer = {
            "alle": int(alle),
            "betreiber": int(ich.betreiber),
            "gilde": gilde,
            "ich": ich.id,
        }
        offen = c.execute(abfrage, {**wer, "erledigt": 0, "grenze": -1}).fetchall()
        erledigt = c.execute(
            abfrage,
            {**wer, "erledigt": 1, "grenze": d.betrieb["tickets"]["liste_erledigt_max"]},
        ).fetchall()
        return {"tickets": [kopf(c, z, seite) for z in [*offen, *erledigt]]}


@router.get("/{ticket_id}")
async def ticket_lesen(request: Request, ticket_id: IdPfad, ich: Angemeldet) -> dict:
    """Ticket mit Verlauf (Besitzer oder Team); Nachrichten der Gegenseite gelten als gelesen."""
    d = dienste_von(request)
    with d.db.verbinden() as c:
        return detail(d, c, ticket_id, ich, gilde_aus_kopf(request), lesen=True)


@router.post("/{ticket_id}/nachrichten")
async def nachricht_schreiben(
    request: Request,
    ticket_id: IdPfad,
    anfrage: NeueNachricht,
    ich: Angemeldet,
) -> dict:
    """Neue Nachricht. Eine Team-Antwort nimmt ein offenes Ticket in Arbeit und beantwortet die
    Live-Anfrage. Wer in der Gilde nicht mehr frei ist, schreibt ihren Leads nicht mehr (403),
    liest aber weiter.
    """
    d = dienste_von(request)
    text = text_pruefen(d, anfrage.text)
    je_stunde = d.betrieb["tickets"]["nachrichten_je_stunde"]
    if not d.begrenzer.erlaubt("ticket_nachricht", str(ich.id), je_stunde, 3600):
        raise ApiFehler(429, "zu_viele_anfragen")
    jetzt = zeit_text(d.uhr.jetzt())
    gewuenscht = gilde_aus_kopf(request)
    with d.db.verbinden() as c:
        zeile, besitzer = ticket_laden(d, c, ticket_id, ich, gewuenscht)
        if besitzer and zeile["art"] == "raidlead":
            # Eigenes Handeln in der Gilde: frei und bestaetigt wie bei jeder Gildenroute; die
            # Sicht der Leads (`fragender_frei`) haengt dagegen nur am Status.
            if zeile["gilde_id"] not in {z["gilde_id"] for z in gilden.freie(d, c, ich.id)}:
                raise ApiFehler(403, "nicht_freigegeben")
            if gilden.bedingungen_offen(d, c, ich):
                raise ApiFehler(403, "bedingungen_fehlen")
        if besitzer:
            recht = "fragen_an_lead" if zeile["art"] == "raidlead" else "hilfe_tickets"
            rechte.pruefen(c, ich.id, zeile["gilde_id"], recht, jetzt)
        if (
            c.execute(
                "SELECT COUNT(*) FROM ticket_nachrichten WHERE ticket_id = ?", (ticket_id,)
            ).fetchone()[0]
            >= d.betrieb["tickets"]["nachrichten_max"]
        ):
            raise ApiFehler(409, "ticket_voll")
        c.execute(
            "INSERT INTO ticket_nachrichten (ticket_id, autor_id, von, text, zeit) VALUES (?, "
            "?, ?, ?, ?)",
            (ticket_id, ich.id, "mitglied" if besitzer else "team", text, jetzt),
        )
        if besitzer and zeile["status"] == "erledigt":
            c.execute(
                "UPDATE tickets SET status = 'offen', erledigt_am = NULL WHERE id = ?", (ticket_id,)
            )
        if not besitzer:
            c.execute(
                "UPDATE tickets SET status = 'in_arbeit' WHERE id = ? AND status = 'offen'",
                (ticket_id,),
            )
            c.execute(
                "UPDATE tickets SET live_status = 'beantwortet' WHERE id = ? AND live_status = "
                "'wartet'",
                (ticket_id,),
            )
        c.execute("UPDATE tickets SET aktualisiert = ? WHERE id = ?", (jetzt, ticket_id))
        if not besitzer:
            _glocke_antwort(c, zeile, jetzt)
        antwort = detail(d, c, ticket_id, ich, gewuenscht)
    if besitzer:
        await benachrichtigen(d, ticket_id, "nachricht")
    else:
        await d.ereignisse.server_ereignis(zeile["mitglied_id"], "ticket:antwort")
        await benachrichtigen(d, ticket_id, "antwort")
        await glocke.melden(d, zeile["mitglied_id"])
    return antwort


def _glocke_antwort(c, zeile, jetzt: str) -> None:
    """Eintrag "Neue Antwort" in der Glocke des Fragenden; einer je Ticket, solange er ungelesen
    ist (viele Antworten hintereinander laeuten nicht jedes Mal)."""
    bezug = json.dumps({"ticket": zeile["id"]})
    if c.execute(
        "SELECT 1 FROM glocke WHERE mitglied_id = ? AND art = 'ticket_antwort' AND bezug = ? "
        "AND gelesen IS NULL",
        (zeile["mitglied_id"], bezug),
    ).fetchone():
        return
    werte = {"satz": "ticket_antwort_raidlead"} if zeile["art"] == "raidlead" else {}
    glocke.senden(
        c,
        zeile["mitglied_id"],
        zeile["gilde_id"],
        "ticket_antwort",
        werte,
        {"ticket": zeile["id"]},
        jetzt,
    )


@router.patch("/{ticket_id}")
async def ticket_aendern(
    request: Request,
    ticket_id: IdPfad,
    anfrage: TicketAenderung,
    ich: Angemeldet,
) -> dict:
    """Setzt den Status (nur das Team); jeder Statuswechsel beantwortet eine offene Live-Anfrage."""
    d = dienste_von(request)
    jetzt = zeit_text(d.uhr.jetzt())
    gewuenscht = gilde_aus_kopf(request)
    with d.db.verbinden() as c:
        team_pruefen(d, c, ich)
        zeile, besitzer = ticket_laden(d, c, ticket_id, ich, gewuenscht)
        if besitzer and not darf_als_team(d, c, zeile, ich, gewuenscht):
            # Den Status setzt nur das Team dieser Art; dass es das Ticket gibt, weiss er ja.
            raise ApiFehler(403, "rolle_fehlt")
        c.execute(
            "UPDATE tickets SET status = ?, aktualisiert = ?, erledigt_am = ? WHERE id = ?",
            (anfrage.status, jetzt, jetzt if anfrage.status == "erledigt" else None, ticket_id),
        )
        if anfrage.status != "offen":
            c.execute(
                "UPDATE tickets SET live_status = 'beantwortet' WHERE id = ? AND live_status = "
                "'wartet'",
                (ticket_id,),
            )
        antwort = detail(d, c, ticket_id, ich, gewuenscht)
    await d.ereignisse.server_ereignis(
        zeile["mitglied_id"], "ticket:status", {"status": anfrage.status}
    )
    await benachrichtigen(d, ticket_id, "status", status=anfrage.status)
    return antwort

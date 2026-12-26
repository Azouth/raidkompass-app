"""Gemeinsame Bausteine der Hilfe-Tickets: Pruefen, Laden, Benachrichtigen, Ablauf, Bereinigung.

Antwortet auf eine Live-Anfrage innerhalb von `hilfe.anfrage_min` niemand, laeuft sie ab, das
Ticket bleibt. `support` liest nur der Betreiber, `raidlead` die Leads und Verwalter der Gilde
der Frage; wer nicht lesen darf, bekommt 404. Ein Lead ist nur in der Gilde der Anfrage Team,
solange der Fragende dort frei ist.
"""

from __future__ import annotations

import json
import re
from datetime import timedelta
from sqlite3 import Connection, Row

from coach_server import gilden
from coach_server.anmeldung import Mitglied
from coach_server.dienste import ApiFehler, Dienste
from coach_server.eingabe import text_bereinigen, version_tupel
from coach_server.gilden import in_gilde
from coach_server.uhr import zeit_text

AMPELN = ("gruen", "gelb", "rot", "grau")
CODE = re.compile(r"[a-z0-9_]{1,40}")  # Code eines Punkts der Einrichtung, nie ein Wert


def text_pruefen(d: Dienste, wert: str) -> str:
    """Bereinigter Nachrichtentext; leer oder zu lang ist ein Fehler (422)."""
    maximal = d.betrieb["tickets"]["text_max"]
    text = text_bereinigen(wert, maximal + 1, mehrzeilig=True)
    if not text:
        raise ApiFehler(422, "text_leer")
    if len(text) > maximal:
        raise ApiFehler(422, "text_zu_lang")
    return text


def kontext_pruefen(d: Dienste, kontext: dict | None) -> dict:
    """Nur bekannte, geprueft Kontextfelder (Version, Ampel, alter Reiter bei Apps bis 0.1.4,
    Bereich, Seiten-ids aus `spiegel_seiten`, Codes der Einrichtung); passt die Seitenliste
    nicht, faellt sie ganz weg.
    """
    kontext = kontext if isinstance(kontext, dict) else {}
    sauber = {}
    if version_tupel(kontext.get("version")):
        sauber["version"] = kontext["version"]
    if reiter := text_bereinigen(kontext.get("reiter"), 30):
        sauber["reiter"] = reiter
    if kontext.get("ampel") in AMPELN:
        sauber["ampel"] = kontext["ampel"]
    bereich = kontext.get("bereich")
    if isinstance(bereich, str) and bereich in d.betrieb["tickets"]["bereiche"]:
        sauber["bereich"] = bereich
    seiten = kontext.get("seiten")
    if (
        isinstance(seiten, list)
        and 0 < len(seiten) <= d.betrieb["tickets"]["letzte_seiten"]
        and all(isinstance(s, str) and s in d.betrieb["spiegel_seiten"] for s in seiten)
    ):
        sauber["seiten"] = seiten
    codes = kontext.get("codes")
    if (
        isinstance(codes, list)
        and 0 < len(codes) <= d.betrieb["tickets"]["codes_max"]
        and all(isinstance(c, str) and CODE.fullmatch(c) for c in codes)
    ):
        sauber["codes"] = codes
    return sauber


def lead_gilden(d: Dienste, c: Connection, ich: Mitglied) -> list[int]:
    """Gilden, in denen `ich` jetzt Raid-Lead oder Verwalter bin und meine Regeln angenommen habe.
    Ist `gilden.an` aus oder fehlen die Nutzungsbedingungen, ist niemand Lead.
    """
    if ich.status != "aktiv" or not d.betrieb["gilden"]["an"]:
        return []
    if gilden.bedingungen_offen(d, c, ich):
        return []
    return [
        z["gilde_id"]
        for z in gilden.freie(d, c, ich.id)
        if z["rolle"] in gilden.LEAD_ROLLEN and not gilden.regeln_fehlen(z)
    ]


def ist_team(d: Dienste, c: Connection, ich: Mitglied) -> bool:
    """Ob `ich` irgendein Team bin: Betreiber (Support) oder Lead einer Gilde (Raid-Lead-Fragen)."""
    return (ich.betreiber and ich.status == "aktiv") or bool(lead_gilden(d, c, ich))


def team_pruefen(d: Dienste, c: Connection, ich: Mitglied) -> None:
    """Nur ein Team; sonst 403 `rolle_fehlt`."""
    if not ist_team(d, c, ich):
        raise ApiFehler(403, "rolle_fehlt")


def team_gilde(d: Dienste, c: Connection, ich: Mitglied, gewuenscht: int | None) -> int | None:
    """Gilde, deren Raid-Lead-Fragen ich in dieser Anfrage als Team lese, oder None. Gilde aus
    `X-Gilde`, sonst die Standardgilde; Team nur, wenn ich dort Lead bin.
    """
    leads = lead_gilden(d, c, ich)
    if not leads:
        return None
    gilde_id = gilden.zugang(d, c, ich, gewuenscht, "mitglied").gilde_id
    return gilde_id if gilde_id in leads else None


def fragender_frei(c: Connection, zeile: Row) -> bool:
    """Ob der Fragende in der Gilde seiner Raid-Lead-Frage jetzt frei ist."""
    z = c.execute(
        "SELECT status FROM mitgliedschaften WHERE gilde_id = ? AND mitglied_id = ?",
        (zeile["gilde_id"], zeile["mitglied_id"]),
    ).fetchone()
    return z is not None and z["status"] == "frei"


def darf_als_team(
    d: Dienste, c: Connection, zeile: Row, ich: Mitglied, gewuenscht: int | None
) -> bool:
    """Support: der Betreiber. Raid-Lead-Frage: Leads der Gilde der Frage, wenn die Anfrage in
    dieser Gilde laeuft und der Fragende dort noch frei ist."""
    if zeile["art"] == "support":
        return ich.betreiber and ich.status == "aktiv"
    return zeile["gilde_id"] == team_gilde(d, c, ich, gewuenscht) and fragender_frei(c, zeile)


def ticket_laden(
    d: Dienste, c: Connection, ticket_id: int, ich: Mitglied, gewuenscht: int | None
) -> tuple[Row, bool]:
    """Ticket und ob `ich` Besitzer bin. Fremde Tickets nur fuers Team dieser Art in der Gilde der
    Anfrage `gewuenscht` (sonst 404). Liest ein Lead eine Raid-Lead-Frage zum ersten Mal, steht
    das in der Lesespur.
    """
    zeile = c.execute(
        "SELECT t.*, m.name AS name FROM tickets t JOIN mitglieder m ON m.id = t.mitglied_id "
        "WHERE t.id = ?",
        (ticket_id,),
    ).fetchone()
    if zeile is None:
        raise ApiFehler(404, "nicht_gefunden")
    besitzer = zeile["mitglied_id"] == ich.id
    if not besitzer and not darf_als_team(d, c, zeile, ich, gewuenscht):
        raise ApiFehler(404, "nicht_gefunden")
    if not besitzer and zeile["art"] == "raidlead":
        rolle = {z["gilde_id"]: z["rolle"] for z in gilden.freie(d, c, ich.id)}[zeile["gilde_id"]]
        in_gilde(
            c,
            "INSERT OR IGNORE INTO ticket_lesungen (ticket_id, gilde_id, leser_id, rolle, zeit) "
            "SELECT :ticket, gilde_id, :leser, :rolle, :zeit FROM tickets "
            "WHERE id = :ticket AND gilde_id = :gilde_id",
            zeile["gilde_id"],
            ticket=ticket_id,
            leser=ich.id,
            rolle=rolle,
            zeit=zeit_text(d.uhr.jetzt()),
        )
    return zeile, besitzer


def lesespur(c: Connection, zeile: Row) -> list[dict]:
    """Wer eine Raid-Lead-Frage gelesen hat (Name leer, wenn das Konto geloescht ist)."""
    if zeile["art"] != "raidlead":
        return []
    return [
        dict(z)
        for z in in_gilde(
            c,
            "SELECT COALESCE(m.name, '') AS name, l.rolle, l.zeit FROM ticket_lesungen l "
            "LEFT JOIN mitglieder m ON m.id = l.leser_id "
            "WHERE l.ticket_id = :ticket AND l.gilde_id = :gilde_id ORDER BY l.zeit",
            zeile["gilde_id"],
            ticket=zeile["id"],
        )
    ]


def kopf(c: Connection, zeile: Row, seite: str) -> dict:
    """Ticket ohne Verlauf; `ungelesen` zaehlt Nachrichten der Gegenseite (`seite` = meine)."""
    gegen = "team" if seite == "mitglied" else "mitglied"
    ungelesen, vorschau = c.execute(
        "SELECT COALESCE(SUM(gelesen = 0), 0), "
        "(SELECT substr(text, 1, 80) FROM ticket_nachrichten WHERE ticket_id = ? ORDER BY id "
        "DESC LIMIT 1) "
        "FROM ticket_nachrichten WHERE ticket_id = ? AND von = ?",
        (zeile["id"], zeile["id"], gegen),
    ).fetchone()
    return {
        "id": zeile["id"],
        "art": zeile["art"],
        "gilde_id": zeile["gilde_id"],
        "mitglied_id": zeile["mitglied_id"],
        "name": zeile["name"],
        "status": zeile["status"],
        "live_status": zeile["live_status"],
        "live_bis": zeile["live_bis"],
        "erstellt": zeile["erstellt"],
        "aktualisiert": zeile["aktualisiert"],
        "kontext": json.loads(zeile["kontext"]),
        "ungelesen": ungelesen,
        "vorschau": vorschau or "",
    }


def verlauf(c: Connection, zeile: Row, ich_id: int) -> list[dict]:
    """Alle Nachrichten eines Tickets, aelteste zuerst. `eigen`: von mir; `entfernt`: nach Meldung
    entfernt (Text leer); `satz`: fester Serversatz, den die App uebersetzt (aeltere tragen ihn
    deutsch in `text`).
    """
    return [
        {**dict(n), "eigen": bool(n["eigen"])}
        for n in c.execute(
            "SELECT n.id, n.von, COALESCE(a.name, '') AS autor, n.text, n.zeit, n.gelesen, "
            "n.entfernt, n.satz, n.autor_id IS :ich AS eigen, (SELECT s.rolle "
            "FROM mitgliedschaften s WHERE s.gilde_id = :gilde AND s.mitglied_id = n.autor_id) "
            "AS rolle "
            "FROM ticket_nachrichten n LEFT JOIN mitglieder a "
            "ON a.id = n.autor_id WHERE n.ticket_id = :ticket ORDER BY n.id",
            {"ich": ich_id, "gilde": zeile["gilde_id"], "ticket": zeile["id"]},
        )
    ]


def detail(
    d: Dienste,
    c: Connection,
    ticket_id: int,
    ich: Mitglied,
    gewuenscht: int | None,
    lesen: bool = False,
) -> dict:
    """Ticket mit Verlauf (Gilde der Anfrage `gewuenscht`); mit `lesen` gelten die Nachrichten der
    Gegenseite als gelesen."""
    zeile, besitzer = ticket_laden(d, c, ticket_id, ich, gewuenscht)
    seite = "mitglied" if besitzer else "team"
    if lesen:
        c.execute(
            "UPDATE ticket_nachrichten SET gelesen = 1 WHERE ticket_id = ? AND von != ?",
            (ticket_id, seite),
        )
    antwort = {**kopf(c, zeile, seite), "nachrichten": verlauf(c, zeile, ich.id)}
    if besitzer and zeile["art"] == "raidlead":
        antwort["gelesen_von"] = lesespur(c, zeile)
    return antwort


async def benachrichtigen(d: Dienste, zeile_id: int, art: str, **zusatz) -> None:
    """Schickt `ticket`-Nachrichten: Antworten an den Besitzer, neue Beitraege an das Team. `seite`
    sagt der App, ob sie als Besitzer (`mitglied`) oder als Team (`team`) gemeint ist.
    """
    with d.db.verbinden() as c:
        z = c.execute(
            "SELECT id, mitglied_id, art, gilde_id FROM tickets WHERE id = ?", (zeile_id,)
        ).fetchone()
    nachricht = {"v": 1, "typ": "ticket", "art": art, "id": zeile_id, **zusatz}
    if art in ("antwort", "status", "live_abgelaufen"):
        await d.live.an_mitglied(z["mitglied_id"], {**nachricht, "seite": "mitglied"})
    if art not in ("antwort", "status"):
        team = {**nachricht, "seite": "team"}
        if z["art"] == "support":
            await d.live.an_betreiber(team, ausser=z["mitglied_id"])
        else:
            await d.live.an_gilde(z["gilde_id"], team, "raidlead", ausser=z["mitglied_id"])
    await d.live.mitglied_geaendert(z["mitglied_id"])


async def live_abgelaufene(d: Dienste) -> int:
    """Beendet Live-Anfragen ohne Antwort nach der Frist: das Ticket bleibt, das Mitglied wird
    benachrichtigt.
    """
    jetzt = zeit_text(d.uhr.jetzt())
    with d.db.verbinden() as c:
        faellig = [
            z["id"]
            for z in c.execute(
                "SELECT id FROM tickets WHERE live_status = 'wartet' AND live_bis <= ?", (jetzt,)
            ).fetchall()
        ]
        c.executemany(
            "UPDATE tickets SET live_status = 'abgelaufen', aktualisiert = ? WHERE id = ?",
            [(jetzt, i) for i in faellig],
        )
        besitzer = {
            i: c.execute("SELECT mitglied_id FROM tickets WHERE id = ?", (i,)).fetchone()[0]
            for i in faellig
        }
    for ticket_id, mitglied_id in besitzer.items():
        await d.ereignisse.server_ereignis(mitglied_id, "ticket:live_abgelaufen")
        await benachrichtigen(d, ticket_id, "live_abgelaufen")
    return len(faellig)


def vergessene_schliessen(d: Dienste) -> int:
    """Erledigt offene Tickets ohne Aktivitaet seit `tickets.offen_max_tage` mit einer
    Team-Nachricht; danach gilt fuer sie die Frist nach Erledigung. Die Nachricht traegt nur
    `satz` (Text leer): die App schreibt ihn in ihrer Sprache.
    """
    cfg = d.betrieb["tickets"]
    jetzt = d.uhr.jetzt()
    grenze = zeit_text(jetzt - timedelta(days=cfg["offen_max_tage"]))
    with d.db.verbinden() as c:
        alt = [
            z["id"]
            for z in c.execute(
                "SELECT id FROM tickets WHERE art = 'support' AND status != 'erledigt' "
                "AND aktualisiert < ?",
                (grenze,),
            ).fetchall()
        ]
        c.executemany(
            "INSERT INTO ticket_nachrichten (ticket_id, autor_id, von, text, satz, zeit) "
            "VALUES (?, NULL, 'team', '', 'auto_geschlossen', ?)",
            [(i, zeit_text(jetzt)) for i in alt],
        )
        c.executemany(
            "UPDATE tickets SET status = 'erledigt', live_status = CASE live_status "
            "WHEN 'wartet' THEN 'abgelaufen' ELSE live_status END, aktualisiert = ?, "
            "erledigt_am = ? WHERE id = ?",
            [(zeit_text(jetzt), zeit_text(jetzt), i) for i in alt],
        )
    return len(alt)


def erledigte_bereinigen(d: Dienste) -> int:
    """Loescht Tickets 90 Tage nach `erledigt` (Datenschutzhinweis)."""
    grenze = zeit_text(
        d.uhr.jetzt() - timedelta(days=d.betrieb["tickets"]["erledigt_aufbewahrung_tage"])
    )
    with d.db.verbinden() as c:
        return c.execute(
            "DELETE FROM tickets WHERE art = 'support' AND status = 'erledigt' AND erledigt_am < ?",
            (grenze,),
        ).rowcount

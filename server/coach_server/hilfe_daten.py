"""Hilfesitzung als Zustandsmaschine (reine Funktion), Beenden, Ablauf, Benachrichtigung; die Routen
stehen in `hilfe.py`.

Der Server ist die einzige Quelle, die Apps folgen nur seinen `hilfe`-Nachrichten. Je Mitglied
ist hoechstens eine Sitzung offen, je Admin hoechstens eine aktiv. Inhalte der Ansicht und
Hinweise werden nie gespeichert, nur weitergeleitet.
"""

from __future__ import annotations

from datetime import timedelta
from sqlite3 import Connection, Row

from coach_server.dienste import Dienste
from coach_server.uhr import text_zeit, zeit_text

OFFEN = ("angefragt", "aktiv")


def uebergang(
    status: str | None, gestartet_von: str | None, aktion: str, wer: str, mit_admin: bool = True
) -> str | None:
    """Neuer Zustand oder None (verboten); `status` None heisst: keine offene Sitzung. Aktiv macht
    sie nur das Ja des Mitglieds; sagt ein Admin zu, bleibt sie `angefragt`, jetzt mit ihm.
    """
    if status is None:
        erlaubt = {("anfragen", "mitglied"), ("anbieten", "admin")}
        return "angefragt" if (aktion, wer) in erlaubt else None
    if status == "angefragt":
        if aktion == "zusagen" and wer == "mitglied" and mit_admin:
            return "aktiv"
        if aktion == "zusagen" and wer == "admin" and gestartet_von == "mitglied" and not mit_admin:
            return "angefragt"
        return "beendet" if aktion == "beenden" else None
    if status == "aktiv":
        if aktion == "beenden":
            return "beendet"
        return "aktiv" if aktion == "hinweis" and wer == "admin" else None
    return None


def beende_grund(status: str, gestartet_von: str, wer: str) -> str:
    """Grund beim Beenden durch eine Seite: zurueckgezogen, abgelehnt oder wer beendet hat."""
    if status == "angefragt":
        return "zurueckgezogen" if wer == gestartet_von else "abgelehnt"
    return wer


def seite_von(sitzung: Row, mitglied_id: int, betreiber: bool) -> str | None:
    """`mitglied`, `admin` oder None (gehoert nicht dazu). Eine Anfrage ohne Admin darf jeder
    Betreiber annehmen oder ablehnen.
    """
    if sitzung["mitglied_id"] == mitglied_id:
        return "mitglied"
    if not betreiber:
        return None
    if sitzung["admin_id"] == mitglied_id:
        return "admin"
    ohne_admin = sitzung["admin_id"] is None and sitzung["status"] == "angefragt"
    return "admin" if ohne_admin else None


def sitzung_laden(c: Connection, sitzung_id: int) -> Row | None:
    """Sitzung mit den Namen beider Seiten."""
    return c.execute(
        "SELECT h.*, m.name AS mitglied_name, a.name AS admin_name FROM hilfesitzungen h "
        "JOIN mitglieder m ON m.id = h.mitglied_id LEFT JOIN mitglieder a ON a.id = h.admin_id "
        "WHERE h.id = ?",
        (sitzung_id,),
    ).fetchone()


def offene_von(c: Connection, mitglied_id: int) -> Row | None:
    """Offene Sitzung des Mitglieds (als Mitglied, nicht als Admin)."""
    return c.execute(
        "SELECT * FROM hilfesitzungen WHERE mitglied_id = ? AND status IN ('angefragt', 'aktiv')",
        (mitglied_id,),
    ).fetchone()


def nachricht(s: Row) -> dict:
    """Live-Nachricht `hilfe`: beide Seiten bekommen denselben Stand mit beiden Namen."""
    return {
        "v": 1,
        "typ": "hilfe",
        "id": s["id"],
        "status": s["status"],
        "gestartet_von": s["gestartet_von"],
        "mitglied_id": s["mitglied_id"],
        "mitglied": s["mitglied_name"],
        "admin_id": s["admin_id"],
        "partner": s["admin_name"],
        "laeuft_ab": s["laeuft_ab"],
        "begonnen_um": s["begonnen_um"],
        "grund": s["grund"],
    }


def offene_fuer_admin(c: Connection, admin_id: int) -> list[dict]:
    """Fuer `willkommen` eines Admins: Anfragen ohne Admin und die eigenen offenen Sitzungen."""
    zeilen = c.execute(
        "SELECT h.id FROM hilfesitzungen h WHERE h.status IN ('angefragt', 'aktiv') "
        "AND (h.admin_id = ? OR (h.admin_id IS NULL AND h.status = 'angefragt')) ORDER BY h.id",
        (admin_id,),
    ).fetchall()
    return [nachricht(sitzung_laden(c, z["id"])) for z in zeilen]


async def melden(d: Dienste, sitzung_id: int) -> None:
    """Schickt den Stand an das Mitglied und an alle verbundenen Admins; Leitstand-Karte neu."""
    with d.db.verbinden() as c:
        s = sitzung_laden(c, sitzung_id)
    if s is None:
        return
    text = nachricht(s)
    await d.live.an_mitglied(s["mitglied_id"], text)
    await d.live.an_betreiber(text, ausser=s["mitglied_id"])
    await d.live.mitglied_geaendert(s["mitglied_id"])


async def beenden(d: Dienste, sitzung_id: int, grund: str) -> bool:
    """Beendet eine offene Sitzung mit Grund und Ereignis; False, wenn sie schon zu war."""
    jetzt = d.uhr.jetzt()
    with d.db.verbinden() as c:
        s = c.execute("SELECT * FROM hilfesitzungen WHERE id = ?", (sitzung_id,)).fetchone()
        if s is None or s["status"] not in OFFEN:
            return False
        c.execute(
            "UPDATE hilfesitzungen SET status = 'beendet', grund = ?, beendet_um = ?, "
            "laeuft_ab = NULL WHERE id = ?",
            (grund, zeit_text(jetzt), sitzung_id),
        )
    beginn = text_zeit(s["begonnen_um"]) if s["begonnen_um"] else None
    dauer = int((jetzt - beginn).total_seconds()) if beginn else 0
    d.live.ansicht_setzen(s["mitglied_id"], None)
    await d.ereignisse.server_ereignis(
        s["mitglied_id"], "hilfe:beendet", {"grund": grund, "dauer_s": max(0, dauer)}
    )
    await melden(d, sitzung_id)
    return True


async def beenden_fuer(d: Dienste, mitglied_id: int, grund: str) -> int:
    """Beendet alle offenen Sitzungen, in denen das Mitglied Mitglied oder Admin ist."""
    with d.db.verbinden() as c:
        ids = [
            z["id"]
            for z in c.execute(
                "SELECT id FROM hilfesitzungen WHERE status IN ('angefragt', 'aktiv') "
                "AND (mitglied_id = ? OR admin_id = ?)",
                (mitglied_id, mitglied_id),
            ).fetchall()
        ]
    return sum([await beenden(d, i, grund) for i in ids])


def beim_start_beenden(d: Dienste) -> int:
    """Nach einem Neustart kennt der Server keine Verbindung mehr: Alles Offene endet."""
    with d.db.verbinden() as c:
        return c.execute(
            "UPDATE hilfesitzungen SET status = 'beendet', grund = 'neustart', beendet_um = ?, "
            "laeuft_ab = NULL WHERE status IN ('angefragt', 'aktiv')",
            (zeit_text(d.uhr.jetzt()),),
        ).rowcount


async def ablaufen(d: Dienste) -> int:
    """Takt: abgelaufene Anfragen und Sitzungen, und aktive mit zu lange getrennter Seite."""
    jetzt = d.uhr.jetzt()
    trennung = timedelta(seconds=d.betrieb["hilfe"]["trennung_s"])
    with d.db.verbinden() as c:
        offen = c.execute(
            "SELECT * FROM hilfesitzungen WHERE status IN ('angefragt', 'aktiv')"
        ).fetchall()
    faellig: list[tuple[int, str]] = []
    for s in offen:
        if s["laeuft_ab"] and s["laeuft_ab"] <= zeit_text(jetzt):
            faellig.append((s["id"], "abgelaufen" if s["status"] == "angefragt" else "zeit"))
        elif s["status"] == "aktiv":
            beginn = text_zeit(s["begonnen_um"]) or jetzt
            for seite in (s["mitglied_id"], s["admin_id"]):
                weg = d.live.getrennt_seit(seite, beginn) if seite is not None else beginn
                if weg is not None and jetzt - weg >= trennung:
                    faellig.append((s["id"], "verbindung"))
                    break
    return sum([await beenden(d, i, grund) for i, grund in faellig])

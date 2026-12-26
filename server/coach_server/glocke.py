"""Glocke oben rechts in der App: Eintraege gehoeren genau einer Person (Recht pausiert,
Ticket-Antwort, neue Anfragen, Nachricht der Leitung, entfernte Notiz). Gespeichert sind Art und
Werte, die App setzt den Satz in ihrer Sprache; nie ein Name von Meldenden.
"""

from __future__ import annotations

import json
from datetime import timedelta
from sqlite3 import Connection

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from coach_server.dienste import Dienste, dienste_von
from coach_server.uhr import zeit_text
from coach_server.zugriff import Kontozugang

ARTEN: tuple[str, ...] = (
    "notiz_entfernt",
    "beitrag_entfernt",  # gemeldete Frage an die Raid-Leads oder Antwort entfernt
    "nachricht_gildenleitung",
    "nachricht_betreiber",
    "recht_pausiert",
    "recht_wieder",
    "ticket_antwort",
    "anfrage_neu",
    "anfragen_liegen",
    "meldungen_liegen",
    "gilde_endet",
    "rolle",
    "freigeschaltet",
    "gesperrt",
    "verwalter_weg",  # Verwalter weg, auch der letzte
    "gilde_pausiert",  # Betreiber oder Bot entfernt
    "gilde_beendet",  # Betreiber hat die Gilde beendet, ohne Bezug zur geloeschten Gilde
    "bot_zurueck",  # Bot wieder auf dem Server einer pausierten Gilde, nur an Betreiber
    "kanal_oeffentlich",  # Kanal fuer Bot-Meldungen sieht jeder, Meldungen gestoppt
    "termin_nachgerueckt",  # Raid-Anmeldung: von Warteliste oder Ersatz dabei
    "termin_geaendert",  # Raid-Anmeldung: neue Zeit oder auf die Warteliste gerutscht
    "termin_abgesagt",  # Raid-Anmeldung: Termin abgesagt
    "termin_bot_rechte",  # Raid-Anmeldung: Bot darf im Termin-Kanal nicht posten
    "termin_rueckblick",  # Raid-Anmeldung: Rueckblick bereit, an den Lead des Abends
)
# Saetze der App (`glocke.text.<satz>`); ein Eintrag waehlt ihn mit `werte["satz"]`, ohne gilt der
# Satz mit dem Namen der Art. Arten mit mehreren Faellen nennen ihren Satz immer.
SAETZE: tuple[str, ...] = (
    "entfernt_gildenleitung",  # notiz_entfernt, beitrag_entfernt
    "entfernt_betreiber",
    "nachricht_gildenleitung",  # der Freitext als Wert `text`
    "nachricht_betreiber",
    "widerspruch_erfolg",  # Art nachricht_betreiber: Widerspruch gegen das Entfernen
    "recht_pausiert",  # mit Enddatum
    "recht_pausiert_offen",
    "recht_wieder",
    "ticket_antwort",  # Support
    "ticket_antwort_raidlead",
    "anfrage_neu",
    "anfragen_liegen",
    "meldungen_liegen",
    "gilde_endet",
    "rolle",
    "rolle_regeln",  # neue Rolle mit Regeln, die noch anzunehmen sind
    "freigeschaltet",
    "gesperrt",
    "verwalter_weg",
    "verwalter_weg_letzter",
    "gilde_pausiert",
    "gilde_pausiert_grund",  # Art gilde_pausiert: Pause durch den Betreiber mit Grund
    "gilde_fortgesetzt",  # Art gilde_pausiert
    "gilde_beendet",
    "gilde_beendet_leitung",  # Art gilde_beendet: an Betreiber und Discord-Admin
    "bot_entfernt",  # Art gilde_pausiert
    "bot_zurueck",
    "kanal_oeffentlich",
    "termin_nachgerueckt",
    "termin_geaendert",  # neue Zeit
    "termin_warteliste",  # Art termin_geaendert: weniger Plaetze
    "termin_abgesagt",
    "termin_bot_rechte",
    "rueckblick_rechte",  # Art termin_bot_rechte
    "rueckblick_kanal_weg",  # Art termin_bot_rechte
    "termin_rueckblick",
)
TEXT_MAX = 400  # Zeichen eines Textwerts (Freitext, Name, Titel)
WERTE_MAX = 8  # Werte je Eintrag
BEZUG_MAX = 400  # Zeichen des JSON-Bezugs (kleine Nummern und Kennungen)

router = APIRouter(prefix="/v1/glocke")


def senden(
    c: Connection,
    mitglied_id: int,
    gilde_id: int | None,
    art: str,
    werte: dict,
    bezug: dict | None,
    jetzt: str,
) -> int:
    """Legt einen Eintrag fuer genau diese Person an und gibt seine Nummer zurueck.

    `werte` sind die Platzhalter des Satzes, `bezug` ein kleines JSON fuer den Weg in der App.
    Falsche Werte sind ein Programmfehler (ValueError).
    """
    roh = json.dumps(bezug or {}, ensure_ascii=False)
    if art not in ARTEN or not _werte_gueltig(art, werte) or len(roh) > BEZUG_MAX:
        raise ValueError("Glocken-Eintrag ungueltig")
    lauf = c.execute(
        "INSERT INTO glocke (mitglied_id, gilde_id, art, text, werte, bezug, zeit) "
        "VALUES (?, ?, ?, '', ?, ?, ?)",
        (mitglied_id, gilde_id, art, json.dumps(werte, ensure_ascii=False), roh, jetzt),
    )
    return lauf.lastrowid


def _werte_gueltig(art: str, werte: object) -> bool:
    """Hoechstens `WERTE_MAX` Werte, jeder ein Text (bis `TEXT_MAX` Zeichen) oder eine ganze Zahl;
    `satz` (ohne: die Art) muss ein bekannter Satz sein."""
    if not isinstance(werte, dict) or len(werte) > WERTE_MAX:
        return False
    if werte.get("satz", art) not in SAETZE:
        return False
    return all(
        isinstance(name, str)
        and (
            (isinstance(wert, str) and len(wert) <= TEXT_MAX)
            or (isinstance(wert, int) and not isinstance(wert, bool))
        )
        for name, wert in werte.items()
    )


def ungelesen(c: Connection, mitglied_id: int) -> int:
    """Zahl der ungelesenen Eintraege."""
    return c.execute(
        "SELECT COUNT(*) FROM glocke WHERE mitglied_id = ? AND gelesen IS NULL", (mitglied_id,)
    ).fetchone()[0]


async def melden(d: Dienste, mitglied_id: int) -> None:
    """Nach dem Speichern: Push `{"v": 1, "typ": "glocke", "ungelesen": n}` an die Person."""
    with d.db.verbinden() as c:
        zahl = ungelesen(c, mitglied_id)
    await d.live.an_mitglied(mitglied_id, {"v": 1, "typ": "glocke", "ungelesen": zahl})


def liste(c: Connection, mitglied_id: int, grenze: int = 50) -> dict:
    """Die Eintraege der Person, neueste zuerst, mit der Zahl der ungelesenen. `werte` ist None nur
    bei alten Eintraegen mit fertigem Satz in `text`.
    """
    zeilen = c.execute(
        "SELECT e.*, g.name AS gilde_name FROM glocke e LEFT JOIN gilden g ON g.id = e.gilde_id "
        "WHERE e.mitglied_id = ? ORDER BY e.id DESC LIMIT ?",
        (mitglied_id, grenze),
    ).fetchall()
    return {
        "ungelesen": ungelesen(c, mitglied_id),
        "eintraege": [
            {
                "id": z["id"],
                "art": z["art"],
                "werte": json.loads(z["werte"]) if z["werte"] is not None else None,
                "text": z["text"],
                "bezug": json.loads(z["bezug"]),
                "zeit": z["zeit"],
                "gelesen": z["gelesen"] is not None,
                "gilde": z["gilde_name"],
            }
            for z in zeilen
        ],
    }


def gelesen(c: Connection, mitglied_id: int, bis_id: int, jetzt: str | None = None) -> None:
    """Markiert die eigenen Eintraege bis `bis_id` als gelesen (Zeitpunkt `jetzt`, ohne ihn die
    Zeit des Eintrags: die Frist fuer Gelesenes laeuft dann ab dem Eintrag)."""
    c.execute(
        "UPDATE glocke SET gelesen = COALESCE(?, zeit) WHERE mitglied_id = ? AND id <= ? "
        "AND gelesen IS NULL",
        (jetzt, mitglied_id, bis_id),
    )


def fristen(d: Dienste) -> int:
    """Aufraeumen (stuendlich): gelesene nach `gelesen_tage`, alle nach `max_tage`."""
    g = d.betrieb["glocke"]
    jetzt = d.uhr.jetzt()
    gelesen_grenze = zeit_text(jetzt - timedelta(days=g["gelesen_tage"]))
    max_grenze = zeit_text(jetzt - timedelta(days=g["max_tage"]))
    with d.db.verbinden() as c:
        return c.execute(
            "DELETE FROM glocke WHERE (gelesen IS NOT NULL AND gelesen < ?) OR zeit < ?",
            (gelesen_grenze, max_grenze),
        ).rowcount


class Gelesen(BaseModel):
    """Bis zu welcher Nummer die Eintraege gelesen sind."""

    model_config = ConfigDict(extra="forbid")
    bis_id: StrictInt = Field(ge=1, le=2**53)


@router.get("")
async def glocke_lesen(request: Request, ich: Kontozugang) -> dict:
    """Die eigenen Eintraege (neueste zuerst) und die Zahl der ungelesenen."""
    d = dienste_von(request)
    with d.db.verbinden() as c:
        return liste(c, ich.id, d.betrieb["glocke"]["liste_max"])


@router.post("/gelesen")
async def glocke_gelesen(request: Request, anfrage: Gelesen, ich: Kontozugang) -> dict:
    """Markiert die eigenen Eintraege bis `bis_id` als gelesen; Push an die anderen Geraete."""
    d = dienste_von(request)
    with d.db.verbinden() as c:
        gelesen(c, ich.id, anfrage.bis_id, zeit_text(d.uhr.jetzt()))
        ergebnis = liste(c, ich.id, d.betrieb["glocke"]["liste_max"])
    await melden(d, ich.id)
    return ergebnis

"""Stufen des Datenschutzes je Mitglied: die einzige Stelle, die sie liest, setzt und durchsetzt.

`betreiber_anzeige` ist an, bis das Mitglied widerspricht; `fehler` und `freiwillig` sind aus,
bis es einwilligt. Dazu `bedingungen` und `alter_18` als Nachweise. Schaltet ein Mitglied eine
Stufe aus, loescht `setzen` die Daten sofort. Die Zuordnung der Ereignisse steht in
`schema/ereignisse.json`.
"""

from __future__ import annotations

from sqlite3 import Connection

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field, StrictBool

from coach_server import sprache
from coach_server.dienste import ApiFehler, Dienste, dienste_von
from coach_server.loeschliste import eintragen
from coach_server.sprache import STANDARD as DEUTSCH
from coach_server.uhr import zeit_text
from coach_server.zugriff import Kontozugang

router = APIRouter(prefix="/v1/konto")

STANDARD = {"betreiber_anzeige": True, "fehler": False, "freiwillig": False}
ARTEN = (*STANDARD, "bedingungen", "alter_18")
# Nur annehmen, nicht ablehnen: Nein heisst, die Gildenfunktionen nicht zu nutzen.
NUR_JA = ("bedingungen", "alter_18")
# Erste Textversion der Nutzungsbedingungen mit "ab 18" (Nutzungsbedingungen 3, Textversion 5).
ALTER_18_AB = 5
# Annahmen, die nur die veroeffentlichte Fassung der Nutzungsbedingungen speichern; der 18-Haken
# traegt dieselbe Textversion wie die Bedingungen, mit denen die App ihn zeigt.
NUR_VEROEFFENTLICHT = ("bedingungen", "alter_18")


def veroeffentlicht() -> int:
    """Textversion der Nutzungsbedingungen, die App und Server gerade zeigen (`datenschutz.json`,
    `textversionen.bedingungen`; das Server-Paket bringt die Datei mit). Sie steht nur im
    deutschen Text und gilt fuer jede Sprache.
    """
    return sprache.rechtstext("datenschutz", DEUTSCH)[0]["textversionen"]["bedingungen"]


def alter_bestaetigt(c: Connection, mitglied_id: int) -> bool:
    """Ob das Konto bestaetigt hat, mindestens 18 zu sein (eigener Haken, nicht der Geraetewert)."""
    return (
        c.execute(
            "SELECT 1 FROM entscheidungen WHERE mitglied_id = ? AND art = 'alter_18' "
            "AND wert = 'an'",
            (mitglied_id,),
        ).fetchone()
        is not None
    )


def stufen(c: Connection, mitglied_id: int) -> dict[str, bool]:
    """Wirksame Stufen eines Mitglieds: eigene Wahl, sonst der Standard."""
    wirksam = dict(STANDARD)
    for zeile in c.execute(
        "SELECT art, wert FROM entscheidungen WHERE mitglied_id = ?", (mitglied_id,)
    ):
        if zeile["art"] in wirksam:
            wirksam[zeile["art"]] = zeile["wert"] == "an"
    return wirksam


def abgelehnt(c: Connection, mitglied_id: int, art: str) -> bool:
    """Ob das Mitglied die Stufe ausdruecklich ausgeschaltet hat; nie gewaehlt zaehlt nicht."""
    return (
        c.execute(
            "SELECT 1 FROM entscheidungen WHERE mitglied_id = ? AND art = ? AND wert = 'aus'",
            (mitglied_id, art),
        ).fetchone()
        is not None
    )


def freiwillig_neu(d: Dienste, c: Connection, mitglied_id: int) -> bool:
    """Ob die App "Mehr Infos" neu fragen soll. Der Server speichert weiter, was eine alte App
    schickt; ab App 1.2.1 sendet sie bis zur Antwort nichts.
    """
    zeile = c.execute(
        "SELECT text_version FROM entscheidungen WHERE mitglied_id = ? AND art = 'freiwillig' "
        "AND wert = 'an'",
        (mitglied_id,),
    ).fetchone()
    unter = d.betrieb["texte"]["freiwillig_fragen_unter"]
    return zeile is not None and (zeile["text_version"] or 0) < unter


def art_erlaubt(d: Dienste, wirksam: dict[str, bool], art: str) -> bool:
    """Ob eine Ereignis-Art der App bei diesen Stufen gespeichert werden darf."""
    stufe = d.ereignisse.schema.arten.get(art, {}).get("stufe")
    return bool(stufe) and wirksam.get(stufe, False)


def daten_loeschen(d: Dienste, c: Connection, mitglied_id: int, stufe: str) -> None:
    """Loescht alles, was der Server zu dieser Stufe ueber das Mitglied hat."""
    if stufe == "betreiber_anzeige":
        c.execute("UPDATE mitglieder SET letzte_version = NULL WHERE id = ?", (mitglied_id,))
        return
    if stufe == "freiwillig":
        c.execute(
            "UPDATE mitglieder SET einrichtung = NULL, einrichtung_hash = NULL, "
            "einrichtung_zeit = NULL, zuletzt_online = NULL, zuletzt_aktiv = NULL WHERE id = ?",
            (mitglied_id,),
        )
    arten = [a for a, b in d.ereignisse.schema.arten.items() if b.get("stufe") == stufe]
    c.executemany(
        "DELETE FROM ereignisse WHERE mitglied_id = ? AND art = ?",
        [(mitglied_id, art) for art in arten],
    )


def setzen(
    d: Dienste,
    c: Connection,
    mitglied_id: int,
    art: str,
    wert: bool,
    text_version: int | None,
    zeit: str | None = None,
    sprache: str = DEUTSCH,
) -> None:
    """Speichert die Wahl mit Zeit, Textversion und Sprache; "aus" loescht sofort die Daten der
    Stufe. Jede Wahl kommt auch in `wahl_verlauf`.
    """
    zeile = (
        mitglied_id,
        art,
        "an" if wert else "aus",
        text_version,
        sprache,
        zeit or zeit_text(d.uhr.jetzt()),
    )
    c.execute(
        "INSERT INTO entscheidungen (mitglied_id, art, wert, text_version, sprache, zeit) "
        "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (mitglied_id, art) DO UPDATE SET "
        "wert = excluded.wert, text_version = excluded.text_version, "
        "sprache = excluded.sprache, zeit = excluded.zeit",
        zeile,
    )
    c.execute(
        "INSERT INTO wahl_verlauf (mitglied_id, art, wert, text_version, sprache, zeit) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        zeile,
    )
    if not wert and art in STANDARD:
        daten_loeschen(d, c, mitglied_id, art)


def liste(c: Connection, mitglied_id: int) -> list[dict]:
    """Die gespeicherten Entscheidungen mit Zeit, Textversion und Sprache (Nachweis, Auskunft)."""
    return [
        dict(z)
        for z in c.execute(
            "SELECT art, wert, text_version, sprache, zeit FROM entscheidungen "
            "WHERE mitglied_id = ? "
            "ORDER BY art",
            (mitglied_id,),
        )
    ]


async def melden(d: Dienste, mitglied_id: int, wirksam: dict[str, bool]) -> None:
    """Schickt allen Verbindungen des Mitglieds den neuen Stand und dem Leitstand die neue Karte."""
    if not wirksam["freiwillig"]:
        d.live.aktiv_vergessen(mitglied_id)
    await d.live.an_mitglied(mitglied_id, {"v": 1, "typ": "stufen", "stufen": wirksam})
    await d.live.mitglied_geaendert(mitglied_id)


class Entscheidung(BaseModel):
    """Eine Wahl des Mitglieds; die Textversion nennt den Text, den es dabei gesehen hat."""

    art: str = Field(max_length=30)
    wert: StrictBool
    text_version: int | None = Field(default=None, ge=1, le=100000)


def _antwort(c: Connection, mitglied_id: int) -> dict:
    return {"stufen": stufen(c, mitglied_id), "entscheidungen": liste(c, mitglied_id)}


@router.get("/entscheidungen")
async def entscheidungen_lesen(request: Request, ich: Kontozugang) -> dict:
    """Die eigenen Stufen und Entscheidungen."""
    with dienste_von(request).db.verbinden() as c:
        return _antwort(c, ich.id)


@router.put("/entscheidungen")
async def entscheidung_setzen(request: Request, ich: Kontozugang, wahl: Entscheidung) -> dict:
    """Eigene Wahl speichern. Bedingungen und 18-Haken lassen sich nur annehmen, nur in der
    veroeffentlichten Fassung (sonst 409 `version_alt`); Bedingungen ab `ALTER_18_AB` verlangen
    vorher den Haken (422 `alter_fehlt`).
    """
    if wahl.art not in ARTEN:
        raise ApiFehler(422, "ungueltig", {"felder": ["art"]})
    if wahl.art != "betreiber_anzeige" and wahl.text_version is None:
        raise ApiFehler(422, "ungueltig", {"felder": ["text_version"]})
    if wahl.art in NUR_JA and not wahl.wert:
        raise ApiFehler(422, "ungueltig", {"felder": ["wert"]})
    if wahl.art in NUR_VEROEFFENTLICHT and wahl.text_version != veroeffentlicht():
        raise ApiFehler(409, "version_alt", {"text_version": veroeffentlicht()})
    d = dienste_von(request)
    gezeigt = sprache.nachweis(request, d.betrieb)
    with d.db.verbinden() as c:
        if (
            wahl.art == "bedingungen"
            and wahl.text_version >= ALTER_18_AB
            and not alter_bestaetigt(c, ich.id)
        ):
            raise ApiFehler(422, "alter_fehlt")
        setzen(d, c, ich.id, wahl.art, wahl.wert, wahl.text_version, sprache=gezeigt)
        if not wahl.wert and wahl.art in STANDARD:
            # gilt auch nach dem Zurueckspielen einer Sicherung, Textversion und Sprache als Beleg
            eintragen(d, c, ich.id, wahl.art, wahl.text_version, sprache=gezeigt)
        antwort = _antwort(c, ich.id)
    await melden(d, ich.id, antwort["stufen"])
    return antwort

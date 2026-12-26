"""Gilden-Verwaltung.

Verwalter verwalten nur ihre eigene Gilde, erst nach Annahme von Teil C der Vereinbarung:
freischalten, ablehnen, sperren, Lead und weitere Verwalter ernennen, Rechte pausieren, Zuordnung
einstellen. Der Betreiber darf das ueberall. Jede Aenderung schreibt ein Ereignis und eine
Glocke; fehlen Verwalter oder liegen Anmeldungen lange, wird gemeldet, ohne Namen.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from coach_server import (
    abende,
    gilden,
    gilden_antrag,
    glocke,
    loeschliste,
    rechte,
    sprache,
)
from coach_server.anmeldung import Mitglied
from coach_server.dienste import ApiFehler, Dienste, dienste_von
from coach_server.eingabe import text_bereinigen
from coach_server.uhr import text_zeit, zeit_text
from coach_server.zugriff import (
    Betreiber,
    IdPfad,
    InGildeRegeln,
    LeadRuecktritt,
    RaidLeadRegeln,
    VerwalterInGilde,
    betreiber_noetig,
)

log = logging.getLogger("coach_server")
router = APIRouter(prefix="/v1/gilde")
admin_router = APIRouter(prefix="/v1/admin", dependencies=[betreiber_noetig()])

DISCORD_NUMMER = r"^([0-9]{17,20})?$"  # leer heisst: Einstellung entfernen
DATUM = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
# Feste Texte je Einstellung (kein zusammengesetztes SQL).
EINSTELLUNG_SQL = {
    "zuordnung": "UPDATE gilden SET zuordnung = ? WHERE id = ?",
    "zugang_rolle_id": "UPDATE gilden SET zugang_rolle_id = ? WHERE id = ?",
    "raidlead_rolle_id": "UPDATE gilden SET raidlead_rolle_id = ? WHERE id = ?",
    "kanal_id": "UPDATE gilden SET kanal_id = ? WHERE id = ?",
    "anfragen_bot": "UPDATE gilden SET anfragen_bot = ? WHERE id = ?",
}


# ------------------------------------------------------------------ Eingaben


class Verwalten(BaseModel):
    """Status (frei, abgelehnt, gesperrt) oder Rolle einer Mitgliedschaft; genau eins von beiden."""

    model_config = ConfigDict(extra="forbid")
    status: Literal["frei", "gesperrt", "abgelehnt"] | None = None
    rolle: Literal["mitglied", "raidlead", "verwalter"] | None = None


class RechtSetzen(BaseModel):
    """Haken an (Pause aufheben) oder weg (Pause mit Grund, bis Datum oder unbefristet)."""

    model_config = ConfigDict(extra="forbid")
    recht: Literal[rechte.RECHTE]
    an: StrictBool
    bis: str | None = Field(default=None, max_length=10)  # Tag JJJJ-MM-TT, Pause endet danach
    grund: str | None = Field(default=None, max_length=rechte.GRUND_MAX * 2)
    gilde_id: StrictInt | None = Field(default=None, ge=1, le=2**53)  # nur Betreiber


# Grund fuer Pausieren und Beenden einer Gilde, so lang wie der einer Sperre (`admin.py`).
GRUND_MAX = 200


class GildeGrund(BaseModel):
    """Grund fuer Pausieren oder Beenden einer Gilde; Pflicht, Mitglieder und Discord-Admin lesen
    ihn (DSA Art. 17).
    """

    model_config = ConfigDict(extra="forbid")
    grund: str = Field(max_length=GRUND_MAX * 2)


class Einstellungen(BaseModel):
    """Zuordnung der Gilde; nur die mitgeschickten Felder aendern sich."""

    model_config = ConfigDict(extra="forbid")
    zuordnung: Literal["automatisch", "freischalten"] | None = None
    zugang_rolle_id: str | None = Field(default=None, pattern=DISCORD_NUMMER)
    raidlead_rolle_id: str | None = Field(default=None, pattern=DISCORD_NUMMER)
    kanal_id: str | None = Field(default=None, pattern=DISCORD_NUMMER)
    anfragen_bot: StrictBool | None = None


class Regeln(BaseModel):
    """Annahme der Regeln in der Version, die die App gezeigt hat."""

    model_config = ConfigDict(extra="forbid")
    version: StrictInt = Field(ge=1, le=1000)


class Nachricht(BaseModel):
    """Nachricht in die Glocke: an eine Person oder (ohne `mitglied_id`) an die ganze Gilde."""

    model_config = ConfigDict(extra="forbid")
    text: str = Field(max_length=glocke.TEXT_MAX * 2)
    mitglied_id: StrictInt | None = Field(default=None, ge=1, le=2**53)
    gilde_id: StrictInt | None = Field(default=None, ge=1, le=2**53)  # nur Betreiber


# ------------------------------------------------------------------ Bausteine


def _jetzt(d: Dienste) -> str:
    return zeit_text(d.uhr.jetzt())


def _an(d: Dienste) -> None:
    """Verwaltung gibt es nur mit eingeschalteten Gildenfunktionen."""
    if not d.betrieb["gilden"]["an"]:
        raise ApiFehler(404, "nicht_gefunden")


def _regeln_pruefen(c, gilde_id: int, mitglied_id: int) -> None:
    """403 `regeln_fehlen`, solange die Regeln der Rolle nicht angenommen sind."""
    if gilden.regeln_offen(c, gilde_id, mitglied_id):
        raise ApiFehler(403, "regeln_fehlen")


def _gilde(c, gilde_id: int):
    zeile = c.execute("SELECT * FROM gilden WHERE id = ?", (gilde_id,)).fetchone()
    if zeile is None:
        raise ApiFehler(404, "nicht_gefunden")
    return zeile


def _ist_betreiber(d: Dienste, discord_id: str) -> bool:
    return discord_id in d.konfig.admin_discord_ids


def _bis_aus_tag(d: Dienste, tag: str | None) -> str | None:
    """Ende einer Pause: Beginn des Tages nach `tag` (UTC); None heisst unbefristet. Der Tag liegt
    nach heute und hoechstens `gilden.rechte.bis_max_tage` voraus, sonst 422."""
    if tag is None:
        return None
    if not DATUM.fullmatch(tag):
        raise ApiFehler(422, "ungueltig")
    try:
        wert = date.fromisoformat(tag)
    except ValueError as fehler:
        raise ApiFehler(422, "ungueltig") from fehler
    heute = d.uhr.jetzt().astimezone(UTC).date()
    if not heute <= wert <= heute + timedelta(days=d.betrieb["gilden"]["rechte"]["bis_max_tage"]):
        raise ApiFehler(422, "ungueltig")
    return zeit_text(datetime.combine(wert + timedelta(days=1), time(), UTC))


def mitglieder(d: Dienste, c, gilde_id: int, fuer: Mitglied | None) -> list[dict]:
    """Mitgliederliste einer Gilde (wartende zuerst). Fuer Verwalter fehlen die Gruende der
    Betreiber-Pausen, `geschuetzt` nennt, wen er nicht aendern darf; der Betreiber sieht alles.
    """
    jetzt = _jetzt(d)
    pausen = rechte.pausen_der_gilde(c, gilde_id, jetzt)
    liste = []
    for z in c.execute(
        "SELECT s.*, m.name, m.discord_id FROM mitgliedschaften s "
        "JOIN mitglieder m ON m.id = s.mitglied_id WHERE s.gilde_id = ? AND s.status != 'beendet' "
        "ORDER BY s.status != 'wartet', m.name COLLATE NOCASE, m.id",
        (gilde_id,),
    ):
        eigene = {}
        for recht, p in pausen.get(z["mitglied_id"], {}).items():
            sichtbar = fuer is None or p["von"] == "gildenleitung"
            eigene[recht] = {
                "bis": p["bis"],
                "von": p["von"],
                **({"grund": p["grund"]} if sichtbar else {}),
            }
        eintrag = {
            "id": z["mitglied_id"],
            "name": z["name"],
            "status": z["status"],
            "rolle": z["rolle"],
            "seit": z["seit"],
            "ueber_discord": z["rolle_quelle"] == "discord",
            "regeln": None
            if gilden.regeln_version(z["rolle"]) is None
            else not gilden.regeln_fehlen(z),
            "pausen": eigene,
        }
        if fuer is not None:
            eintrag["ich"] = z["mitglied_id"] == fuer.id
            eintrag["geschuetzt"] = not eintrag["ich"] and (
                z["rolle"] == "verwalter" or _ist_betreiber(d, z["discord_id"])
            )
        liste.append(eintrag)
    return liste


def _ansicht(d: Dienste, c, gilde_id: int, fuer: Mitglied) -> dict:
    """Alles fuer die Seite "Gilde verwalten"."""
    g = _gilde(c, gilde_id)
    cfg = d.betrieb["gilden"]
    return {
        "gilde": {
            "id": g["id"],
            "name": g["name"],
            "ohne_bot": bool(g["ohne_bot"]),
            "zuordnung": g["zuordnung"],
            "zugang_rolle_id": g["zugang_rolle_id"],
            "raidlead_rolle_id": g["raidlead_rolle_id"],
            "kanal_id": g["kanal_id"],
            "anfragen_bot": bool(g["anfragen_bot"]),
        },
        "verwalter_max": cfg["verwalter_max"],
        "verwalter_empfohlen": cfg["verwalter_empfohlen"],
        "rechte": [
            {"recht": r, "rolle_min": rechte.ROLLE_MIN[r]}
            for r in rechte.RECHTE
            if r not in rechte.KONTO_RECHTE
        ],
        "mitglieder": mitglieder(d, c, gilde_id, fuer),
    }


async def _betreiber_und_admin(
    d: Dienste,
    gilde_id: int,
    art: str,
    werte: dict,
    dazu: list[int] | None = None,
    ausser=None,
    endet: bool = False,
) -> None:
    """Hinweis an Betreiber, Discord-Admin der Gilde (ohne Konto per Direktnachricht) und `dazu`,
    nie an `ausser`, ohne Namen. `endet`: Die Gilde wird gleich geloescht, die Glocke haengt dann
    nicht an ihr.
    """
    jetzt = _jetzt(d)
    bezug = None if endet else gilde_id
    with d.db.verbinden() as c:
        admin_discord, admin_konto = gilden.discord_admin(c, gilde_id)
        alle = [*(dazu or []), *([admin_konto] if admin_konto else []), *gilden.betreiber_ids(d, c)]
        empfaenger = [k for k in dict.fromkeys(alle) if k != ausser]
        for konto in empfaenger:
            glocke.senden(c, konto, bezug, art, werte, {"gilde": bezug} if bezug else {}, jetzt)
        gilde_sprache = gilden.discord_sprache(d, c, gilde_id)
    for konto in empfaenger:
        await glocke.melden(d, konto)
    schluessel = f"glocke.{werte.get('satz', art)}"
    d.bot.hinweis(sprache.t(sprache.STANDARD, schluessel, **werte))
    if admin_discord and admin_konto is None and d.bot_discord is not None:
        kanal = await asyncio.to_thread(d.bot_discord.direkt_kanal, admin_discord)
        if kanal:
            d.bot.an_kanal(kanal, sprache.t(gilde_sprache, schluessel, **werte), bezug)


# ------------------------------------------------------------------ Aenderungen


async def verwalten(
    d: Dienste, gilde_id: int, mitglied_id: int, anfrage: Verwalten, ich: Mitglied, durch: str
) -> None:
    """Die eine Aenderungslogik der Verwalter (App und Knopf im Gildenkanal): nur Mitgliedschaften
    dieser Gilde (sonst 404); sich selbst nur herabstufen, andere Verwalter und Betreiber nie
    (409).
    """
    if (anfrage.status is None) == (anfrage.rolle is None):
        raise ApiFehler(422, "ungueltig")
    jetzt = _jetzt(d)
    with d.db.verbinden() as c:
        ziel = c.execute(
            "SELECT s.status, s.rolle, m.discord_id, m.name, g.name AS gilde "
            "FROM mitgliedschaften s JOIN mitglieder m ON m.id = s.mitglied_id "
            "JOIN gilden g ON g.id = s.gilde_id "
            "WHERE s.gilde_id = ? AND s.mitglied_id = ? AND s.status != 'beendet'",
            (gilde_id, mitglied_id),
        ).fetchone()
        if ziel is None:
            raise ApiFehler(404, "nicht_gefunden")
        if mitglied_id == ich.id:
            if anfrage.status or gilden.RANG[anfrage.rolle] >= gilden.RANG[ziel["rolle"]]:
                raise ApiFehler(409, "selbst_geschuetzt")
        elif _ist_betreiber(d, ziel["discord_id"]):
            raise ApiFehler(409, "admin_geschuetzt")
        elif ziel["rolle"] == "verwalter":
            raise ApiFehler(409, "verwalter_geschuetzt")
        erlaubt = {"frei": ("wartet", "gesperrt"), "abgelehnt": ("wartet",), "gesperrt": ("frei",)}
        if anfrage.status and ziel["status"] not in erlaubt[anfrage.status]:
            raise ApiFehler(409, "schon_entschieden")
        if anfrage.rolle and ziel["status"] != "frei":
            raise ApiFehler(409, "nicht_frei")
        neu = {"frei": "frei", "abgelehnt": "gesperrt", "gesperrt": "gesperrt"}
        aenderung = gilden.aendern(
            d,
            c,
            gilde_id,
            mitglied_id,
            status=neu.get(anfrage.status),
            rolle=anfrage.rolle,
            nur_wenn=ziel["status"],
        )
        werte = {"gilde": ziel["gilde"]}
        if anfrage.status == "frei":
            was = "entsperrt" if ziel["status"] == "gesperrt" else "frei"
            art = "freigeschaltet"
        elif anfrage.status:
            was, art = anfrage.status, "gesperrt"
        else:
            was, art = "rolle", "rolle"
            werte["rolle"] = anfrage.rolle
            if gilden.regeln_version(anfrage.rolle) is not None:
                werte["satz"] = "rolle_regeln"
        glocke.senden(c, mitglied_id, gilde_id, art, werte, {"gilde": gilde_id}, jetzt)
    daten = {"gilde_id": gilde_id, "von_id": ich.id, "was": was, "durch": durch}
    if anfrage.rolle:
        daten["rolle"] = anfrage.rolle
    await d.ereignisse.server_ereignis(mitglied_id, "gilde:verwaltung", daten)
    if ziel["status"] == "wartet" and anfrage.status:
        d.bot.anmeldung_entschieden(
            mitglied_id, gilde_id, ziel["name"], anfrage.status == "frei", ich.name
        )
    await gilden.nach_aenderung(d, aenderung)
    await glocke.melden(d, mitglied_id)


async def recht_setzen(
    d: Dienste,
    gilde_id: int | None,
    mitglied_id: int,
    anfrage: RechtSetzen,
    ich: Mitglied,
    von: str,
) -> None:
    """Setzt einen Rechte-Haken: weg heisst Pause mit Grund und Dauer, an hebt sie auf. Die
    Gildenleitung darf nur in der eigenen Gilde, nie bei Verwaltern, sich selbst oder Betreibern;
    Pruefspur, Entzugsliste und Glocke gehoeren dazu.
    """
    recht = anfrage.recht
    kontoweit = recht in rechte.KONTO_RECHTE
    if kontoweit:
        gilde_id = None
    if von == "gildenleitung" and kontoweit:
        raise ApiFehler(403, "rolle_fehlt")
    if not kontoweit and gilde_id is None:
        raise ApiFehler(422, "ungueltig")
    grund = text_bereinigen(anfrage.grund, rechte.GRUND_MAX)
    if not anfrage.an and not grund:
        raise ApiFehler(422, "grund_fehlt")
    bis = None if anfrage.an else _bis_aus_tag(d, anfrage.bis)
    jetzt = _jetzt(d)
    with d.db.verbinden() as c:
        ziel = c.execute(
            "SELECT id, discord_id FROM mitglieder WHERE id = ?", (mitglied_id,)
        ).fetchone()
        mitgliedschaft = None
        if gilde_id is not None:
            mitgliedschaft = c.execute(
                "SELECT s.rolle, g.name FROM mitgliedschaften s JOIN gilden g ON g.id = s.gilde_id "
                "WHERE s.gilde_id = ? AND s.mitglied_id = ? AND s.status != 'beendet'",
                (gilde_id, mitglied_id),
            ).fetchone()
        if ziel is None or (gilde_id is not None and mitgliedschaft is None):
            raise ApiFehler(404, "nicht_gefunden")
        if von == "gildenleitung":
            if mitglied_id == ich.id:
                raise ApiFehler(409, "selbst_geschuetzt")
            if _ist_betreiber(d, ziel["discord_id"]):
                raise ApiFehler(409, "admin_geschuetzt")
            if mitgliedschaft["rolle"] == "verwalter":
                raise ApiFehler(409, "verwalter_geschuetzt")
            alt = rechte.pause(c, mitglied_id, gilde_id, recht, jetzt)
            if (
                alt is not None
                and c.execute(
                    "SELECT von_rolle FROM rechte_pausen WHERE gilde_id = ? AND mitglied_id = ? "
                    "AND recht = ?",
                    (gilde_id, mitglied_id, recht),
                ).fetchone()["von_rolle"]
                == "betreiber"
            ):
                raise ApiFehler(409, "betreiber_pause")
        # Ohne Gildennamen im Text: die Glocke zeigt die Gilde im Kopf des Eintrags.
        if anfrage.an:
            if not rechte.freigeben(c, gilde_id, mitglied_id, recht, ich.id, jetzt):
                return  # galt keine Pause: nichts zu tun, keine Spur
            art, werte = "recht_wieder", {"recht": recht}
        else:
            rechte.pausieren(
                c, gilde_id, mitglied_id, recht, bis, grund, ich.id, jetzt, von_rolle=von
            )
            art, werte = "recht_pausiert", {"recht": recht, "grund": grund}
            if bis:
                # Der Tag, den die Person gewaehlt hat (gespeichert ist der Beginn des Folgetags).
                werte["bis"] = anfrage.bis
            else:
                werte["satz"] = "recht_pausiert_offen"
        glocke.senden(c, mitglied_id, gilde_id, art, werte, {"recht": recht}, jetzt)
        loeschliste.eintragen(
            d,
            c,
            mitglied_id,
            "recht",
            gilde_id=gilde_id,
            recht=recht,
            pausiert=not anfrage.an,
            bis=bis,
            von_rolle=von,
        )
    if anfrage.an:
        daten = {"recht": recht, "von_id": ich.id, "durch": von}
        await d.ereignisse.server_ereignis(
            mitglied_id,
            "recht:freigegeben",
            {**daten, **({"gilde_id": gilde_id} if gilde_id else {})},
        )
    else:
        daten = {"recht": recht, "von_id": ich.id, "von": von, "grund": grund}
        if bis:
            daten["bis"] = bis
        if gilde_id:
            daten["gilde_id"] = gilde_id
        await d.ereignisse.server_ereignis(mitglied_id, "recht:pausiert", daten)
    await d.live.rechte_neu_lesen(mitglied_id)
    await d.live.an_mitglied(mitglied_id, {"v": 1, "typ": "zugang"})
    await glocke.melden(d, mitglied_id)


async def pausen_ablaufen(d: Dienste) -> int:
    """Takt: abgelaufene Pausen entfernen; die Person erfaehrt es in der Glocke."""
    jetzt = _jetzt(d)
    with d.db.verbinden() as c:
        weg = rechte.abgelaufene_entfernen(c, jetzt)
        for p in weg:
            recht = {"recht": p["recht"]}  # Wert des Satzes und Bezug zugleich
            glocke.senden(c, p["mitglied_id"], p["gilde_id"], "recht_wieder", recht, recht, jetzt)
    for p in weg:
        daten = {"recht": p["recht"], "durch": "ablauf"}
        if p["gilde_id"]:
            daten["gilde_id"] = p["gilde_id"]
        await d.ereignisse.server_ereignis(p["mitglied_id"], "recht:freigegeben", daten)
        await d.live.rechte_neu_lesen(p["mitglied_id"])
        await d.live.an_mitglied(p["mitglied_id"], {"v": 1, "typ": "zugang"})
        await glocke.melden(d, p["mitglied_id"])
    return len(weg)


async def anfragen_neu(d: Dienste, mitglied_id: int, gilden_ids: list[int]) -> None:
    """Nach einer Anmeldung in Gilden mit "erst freischalten": Die Verwalter bekommen eine Glocke,
    ohne Verwalter der Discord-Admin, wenn er ein Konto hat.
    """
    jetzt = _jetzt(d)
    empfaenger: set[int] = set()
    with d.db.verbinden() as c:
        name = c.execute("SELECT name FROM mitglieder WHERE id = ?", (mitglied_id,)).fetchone()
        for gilde_id in gilden_ids:
            g = _gilde(c, gilde_id)
            ziele = gilden.verwalter_ids(c, gilde_id)
            if not ziele:
                ziele = [
                    z["id"]
                    for z in c.execute(
                        "SELECT m.id FROM gilden_zustimmungen z JOIN mitglieder m "
                        "ON m.discord_id = z.discord_id WHERE z.gilde_id = ? "
                        "AND m.status = 'aktiv'",
                        (gilde_id,),
                    )
                ]
            werte = {"name": name["name"], "gilde": g["name"]}
            for ziel in ziele:
                glocke.senden(
                    c,
                    ziel,
                    gilde_id,
                    "anfrage_neu",
                    werte,
                    {"gilde": gilde_id, "mitglied": mitglied_id},
                    jetzt,
                )
                empfaenger.add(ziel)
    for ziel in empfaenger:
        await glocke.melden(d, ziel)


async def verwalter_weg(d: Dienste, gilde_id: int, mitglied_id: int) -> None:
    """Nach dem Verlust einer Verwalter-Rolle erfahren es die uebrigen Verwalter, der Discord-Admin
    und der Betreiber, ohne Namen. Ohne Verwalter ruhen Freischaltungen.
    """
    if not d.betrieb["gilden"]["an"]:
        return
    with d.db.verbinden() as c:
        g = c.execute("SELECT name, status FROM gilden WHERE id = ?", (gilde_id,)).fetchone()
        if g is None or g["status"] != "aktiv":
            return
        uebrig = gilden.verwalter_ids(c, gilde_id)
        if not uebrig:
            c.execute(
                "UPDATE gilden SET hinweis_ohne_verwalter = ? WHERE id = ?", (_jetzt(d), gilde_id)
            )
    werte = {"gilde": g["name"]}
    if not uebrig:
        werte["satz"] = "verwalter_weg_letzter"
    await _betreiber_und_admin(d, gilde_id, "verwalter_weg", werte, uebrig, ausser=mitglied_id)


async def liegen_pruefen(d: Dienste) -> int:
    """Stuendlich: Warten in einer Gilde Anmeldungen laenger als `liegen_tage`, bekommen Betreiber
    und Discord-Admin einen Hinweis, hoechstens einmal je `liegen_tage`.
    """
    if not d.betrieb["gilden"]["an"]:
        return 0
    tage = d.betrieb["gilden"]["liegen_tage"]
    grenze = zeit_text(d.uhr.jetzt() - timedelta(days=tage))
    with d.db.verbinden() as c:
        faellig = c.execute(
            "SELECT g.id, g.name FROM gilden g WHERE g.status = 'aktiv' "
            "AND (g.hinweis_liegen IS NULL OR g.hinweis_liegen < :grenze) AND EXISTS (SELECT 1 "
            "FROM mitgliedschaften s WHERE s.gilde_id = g.id AND s.status = 'wartet' "
            "AND s.status_seit < :grenze)",
            {"grenze": grenze},
        ).fetchall()
        c.executemany(
            "UPDATE gilden SET hinweis_liegen = ? WHERE id = ?",
            [(_jetzt(d), g["id"]) for g in faellig],
        )
    for g in faellig:
        werte = {"gilde": g["name"], "tage": tage}
        await _betreiber_und_admin(d, g["id"], "anfragen_liegen", werte)
    return len(faellig)


async def ende_ankuendigen(d: Dienste) -> int:
    """Stuendlich: Eine pausierte Gilde endet nach `pausiert_max_tage`; `pausiert_hinweis_tage`
    vorher bekommen Verwalter und Betreiber einmal je Pause eine Glocke. Gibt die Zahl der Gilden
    an.
    """
    fristen = d.betrieb["gilden"]
    if not fristen["an"]:
        return 0
    max_tage = fristen["pausiert_max_tage"]
    vorher = zeit_text(d.uhr.jetzt() - timedelta(days=max_tage - fristen["pausiert_hinweis_tage"]))
    jetzt = _jetzt(d)
    with d.db.verbinden() as c:
        faellig = c.execute(
            "SELECT id, name, status_seit FROM gilden WHERE status = 'pausiert' "
            "AND status_seit < ? AND (hinweis_ende IS NULL OR hinweis_ende <= status_seit)",
            (vorher,),
        ).fetchall()
        empfaenger = set()
        for g in faellig:
            c.execute("UPDATE gilden SET hinweis_ende = ? WHERE id = ?", (jetzt, g["id"]))
            ende = text_zeit(g["status_seit"]) + timedelta(days=max_tage)
            werte = {"gilde": g["name"], "ende": ende.date().isoformat()}
            konten = dict.fromkeys([*gilden.verwalter_ids(c, g["id"]), *gilden.betreiber_ids(d, c)])
            for konto in konten:
                glocke.senden(c, konto, g["id"], "gilde_endet", werte, {"gilde": g["id"]}, jetzt)
            empfaenger.update(konten)
    for konto in sorted(empfaenger):
        await glocke.melden(d, konto)
    return len(faellig)


async def meldungen_liegen(d: Dienste, gilden_ids: Iterable[int]) -> int:
    """Erinnert, wenn eine Meldung ueber eine Notiz laenger als `liegen_tage` bei der Gildenleitung
    liegt: Glocke an die Betreiber, Nachricht an den Discord-Admin, ohne Inhalt und Namen.
    Hoechstens einmal je `liegen_tage`.
    """
    if not d.betrieb["gilden"]["an"]:
        return 0
    tage = d.betrieb["gilden"]["liegen_tage"]
    grenze = zeit_text(d.uhr.jetzt() - timedelta(days=tage))
    jetzt = _jetzt(d)
    with d.db.verbinden() as c:
        faellig = []
        for gilde_id in sorted(set(gilden_ids)):
            g = c.execute(
                "SELECT id, name, discord_guild_id, kanal_id, ohne_bot, sprache FROM gilden "
                "WHERE id = ? AND status = 'aktiv' "
                "AND (hinweis_meldungen IS NULL OR hinweis_meldungen < ?)",
                (gilde_id, grenze),
            ).fetchone()
            if g is not None:
                faellig.append((g, gilden.discord_admin(c, gilde_id)[0]))
        betreiber = gilden.betreiber_ids(d, c)
        for g, _ in faellig:
            c.execute("UPDATE gilden SET hinweis_meldungen = ? WHERE id = ?", (jetzt, g["id"]))
            werte = {"gilde": g["name"], "tage": tage}
            for konto in betreiber:
                glocke.senden(
                    c, konto, g["id"], "meldungen_liegen", werte, {"gilde": g["id"]}, jetzt
                )
    if not faellig:
        return 0
    for konto in betreiber:
        await glocke.melden(d, konto)
    for g, admin in faellig:
        gilde_sprache = sprache.der_gilde(g["sprache"], d.betrieb)
        text = sprache.t(gilde_sprache, "discord.gilde.meldung_wartet", tage=tage)
        await _admin_erinnern(d, g, admin, text)
    return len(faellig)


async def _admin_erinnern(d: Dienste, g, admin: str | None, text: str) -> None:
    """Nachricht des Bots an den Discord-Admin der Gilde: im privaten Gildenkanal mit Erwaehnung,
    sonst (kein Kanal, Kanal fuer alle sichtbar, Gilde ohne Bot) als Direktnachricht."""
    if not admin or d.bot_discord is None:
        return
    kanal = g["kanal_id"]
    if kanal and not g["ohne_bot"]:
        privat = await asyncio.to_thread(d.bot_discord.kanal_privat, g["discord_guild_id"], kanal)
        if privat:
            d.bot.an_kanal(kanal, f"<@{admin}> {text}", g["id"], pingen=[admin])
            return
    direkt = await asyncio.to_thread(d.bot_discord.direkt_kanal, admin)
    if direkt:
        d.bot.an_kanal(direkt, text, g["id"])


async def kanal_melden(d: Dienste) -> int:
    """Jede Minute: Meldung "Neue Anmeldungen warten" im Gildenkanal, gebuendelt nach
    `kanal_buendel_min`. Der Bot sendet nur, wenn @everyone den Kanal nicht sieht.
    """
    if not d.betrieb["gilden"]["an"] or d.bot_discord is None:
        return 0
    buendel = zeit_text(d.uhr.jetzt() - timedelta(minutes=d.betrieb["gilden"]["kanal_buendel_min"]))
    with d.db.verbinden() as c:
        faellig = c.execute(
            "SELECT g.id, g.discord_guild_id, g.kanal_id, g.sprache, (SELECT MAX(b.gesendet) FROM "
            "bot_nachrichten b WHERE b.art = 'gilde' AND b.gilde_id = g.id "
            "AND b.kanal = g.kanal_id) "
            "AS zuletzt FROM gilden g WHERE g.status = 'aktiv' AND g.anfragen_bot = 1 "
            "AND g.kanal_id IS NOT NULL AND g.ohne_bot = 0"
        ).fetchall()
        faellig = [
            g
            for g in faellig
            if (g["zuletzt"] is None or g["zuletzt"] < buendel)
            and c.execute(
                "SELECT 1 FROM mitgliedschaften WHERE gilde_id = ? AND status = 'wartet' "
                "AND status_seit > ?",
                (g["id"], g["zuletzt"] or ""),
            ).fetchone()
        ]
    gesendet = 0
    for g in faellig:
        privat = await asyncio.to_thread(
            d.bot_discord.kanal_privat, g["discord_guild_id"], g["kanal_id"]
        )
        if not privat:
            log.warning("Gilde %s: Kanal fuer Meldungen ist nicht privat, keine Meldung", g["id"])
            continue
        gilde_sprache = sprache.der_gilde(g["sprache"], d.betrieb)
        anzeigen = sprache.t(gilde_sprache, "discord.knopf.anzeigen")
        d.bot.an_kanal(
            g["kanal_id"],
            sprache.t(gilde_sprache, "discord.gilde.warten"),
            g["id"],
            [{"type": 2, "style": 1, "label": anzeigen, "custom_id": f"gilde:liste:{g['id']}"}],
        )
        gesendet += 1
    return gesendet


# ------------------------------------------------------------------ Routen der Verwalter


def _regeln_text(request: Request, d: Dienste) -> tuple[dict, str]:
    """Vereinbarung in der Sprache der App oder ganz auf Deutsch, dazu die Sprache, in der sie gilt.
    Lesen und Annehmen nutzen dieselbe Regel, damit der Nachweis die gezeigte Sprache nennt.
    """
    return sprache.rechtstext("gilden_vereinbarung", sprache.nachweis(request, d.betrieb))


@router.get("/regeln")
async def regeln_lesen(request: Request, zugang: InGildeRegeln) -> dict:
    """Die Regeln der eigenen Rolle in dieser Gilde und ob sie noch anzunehmen sind (Verwalter: Teil
    B und C, Raid-Lead: Regeln fuer Raid-Leads, Mitglied: keine). `sprache` ist die Sprache der
    Regeln.
    """
    d = dienste_von(request)
    if zugang.rolle == "betreiber":
        raise ApiFehler(403, "rolle_fehlt")
    v, gezeigt = _regeln_text(request, d)
    with d.db.verbinden() as c:
        offen = gilden.regeln_offen(c, zugang.gilde_id, zugang.id)
        zeile = gilden.regeln_zeile(c, zugang.gilde_id, zugang.id)
    if zugang.rolle == "verwalter":
        # Teil C verweist auf Teil B (Pflichten der Gilde): beide zusammen. `titel` und `punkte`
        # (nur Teil C) bleiben fuer Apps vor 1.0.3.
        teile = [gilden_antrag.vereinbarung_teil(v, b) for b in ("B", "C")]
        inhalt = {
            "titel": teile[1]["titel"],
            "punkte": teile[1]["punkte"],
            "abschnitte": [{"titel": a["titel"], "punkte": a["punkte"]} for a in teile],
            "version": v["version"],
        }
        # Neue Fassung fuer einen Verwalter, der eine aeltere angenommen hat: was neu ist (Schritt)
        inhalt["neu"] = v["neu"] if zeile is not None and gilden.vereinbarung_neu(zeile) else []
    elif zugang.rolle == "raidlead":
        r = v["raidlead_regeln"]
        inhalt = {"titel": r["titel"], "punkte": r["punkte"], "version": r["version"]}
    else:
        return {"rolle": zugang.rolle, "offen": False}
    return {"rolle": zugang.rolle, "offen": offen, "sprache": gezeigt, **inhalt}


@router.post("/regeln")
async def regeln_annehmen(request: Request, anfrage: Regeln, zugang: RaidLeadRegeln) -> dict:
    """Nimmt die Regeln der eigenen Rolle an (Version, Zeit und Sprache in der Mitgliedschaft; die
    Sprache nach derselben Regel wie beim Lesen).
    """
    d = dienste_von(request)
    gezeigt = _regeln_text(request, d)[1]
    with d.db.verbinden() as c:
        if anfrage.version != gilden.regeln_version(zugang.rolle):
            raise ApiFehler(409, "version_alt")
        c.execute(
            "UPDATE mitgliedschaften SET regeln_version = ?, regeln_am = ?, regeln_sprache = ? "
            "WHERE gilde_id = ? AND mitglied_id = ?",
            (anfrage.version, _jetzt(d), gezeigt, zugang.gilde_id, zugang.id),
        )
        if zugang.rolle == "verwalter":  # Die Gilde hat damit diese Fassung angenommen.
            gilden.vereinbarung_merken(c, zugang.gilde_id, anfrage.version)
    await d.ereignisse.server_ereignis(
        zugang.id,
        "gilde:verwaltung",
        {"gilde_id": zugang.gilde_id, "von_id": zugang.id, "was": "regeln", "rolle": zugang.rolle},
    )
    await d.live.rechte_neu_lesen(zugang.id)
    return {"ok": True}


@router.post("/amt_abgeben")
async def amt_abgeben(request: Request, zugang: LeadRuecktritt) -> dict:
    """Ein Raid-Lead gibt sein Amt selbst ab und bleibt Mitglied (wer aus der EU, dem EWR oder der
    Schweiz wegzieht, darf nicht Lead bleiben). Geht auch ohne angenommene Regeln; die
    Discord-Rolle macht ihn nicht wieder zum Lead.
    """
    d = dienste_von(request)
    if zugang.rolle != "raidlead":
        raise ApiFehler(409, "nur_raidlead")
    with d.db.verbinden() as c:
        aenderung = gilden.aendern(d, c, zugang.gilde_id, zugang.id, rolle="mitglied")
        c.execute(
            "UPDATE mitgliedschaften SET lead_abgegeben = ? WHERE gilde_id = ? AND mitglied_id = ?",
            (_jetzt(d), zugang.gilde_id, zugang.id),
        )
    daten = {"gilde_id": zugang.gilde_id, "von_id": zugang.id, "was": "rolle", "rolle": "mitglied"}
    await d.ereignisse.server_ereignis(zugang.id, "gilde:verwaltung", daten)
    await gilden.nach_aenderung(d, aenderung)
    return {"ok": True}


@router.get("/verwaltung")
async def verwaltung_lesen(request: Request, zugang: VerwalterInGilde) -> dict:
    """Seite "Gilde verwalten": Einstellungen, Rechte und die Mitgliederliste."""
    d = dienste_von(request)
    _an(d)
    with d.db.verbinden() as c:
        _regeln_pruefen(c, zugang.gilde_id, zugang.id)
        return _ansicht(d, c, zugang.gilde_id, zugang.mitglied)


@router.patch("/mitglieder/{mitglied_id}")
async def mitglied_verwalten(
    request: Request, mitglied_id: IdPfad, anfrage: Verwalten, zugang: VerwalterInGilde
) -> dict:
    """Freischalten, ablehnen, sperren oder Rolle setzen, nur in der eigenen Gilde."""
    d = dienste_von(request)
    _an(d)
    with d.db.verbinden() as c:
        _regeln_pruefen(c, zugang.gilde_id, zugang.id)
    await verwalten(d, zugang.gilde_id, mitglied_id, anfrage, zugang.mitglied, "verwaltung")
    with d.db.verbinden() as c:
        if gilden.regeln_offen(c, zugang.gilde_id, zugang.id):  # Amt abgegeben
            return {"ok": True, "verwalter": False}
        return {"ok": True, "verwalter": True, **_ansicht(d, c, zugang.gilde_id, zugang.mitglied)}


@router.put("/rechte/{mitglied_id}")
async def recht_verwalten(
    request: Request, mitglied_id: IdPfad, anfrage: RechtSetzen, zugang: VerwalterInGilde
) -> dict:
    """Haken eines Rechts in der eigenen Gilde setzen (Pause mit Dauer und Grund oder aufheben)."""
    d = dienste_von(request)
    _an(d)
    if anfrage.gilde_id is not None:
        raise ApiFehler(422, "ungueltig")
    with d.db.verbinden() as c:
        _regeln_pruefen(c, zugang.gilde_id, zugang.id)
    await recht_setzen(d, zugang.gilde_id, mitglied_id, anfrage, zugang.mitglied, "gildenleitung")
    with d.db.verbinden() as c:
        return _ansicht(d, c, zugang.gilde_id, zugang.mitglied)


@router.patch("/einstellungen")
async def einstellungen_aendern(
    request: Request, anfrage: Einstellungen, zugang: VerwalterInGilde
) -> dict:
    """Zuordnung der Gilde. Rollen und Kanal gibt es nur mit Bot; der Kanal muss zum Server gehoeren
    und vor @everyone verborgen sein.
    """
    d = dienste_von(request)
    _an(d)
    felder = {k: getattr(anfrage, k) for k in anfrage.model_fields_set}
    with d.db.verbinden() as c:
        _regeln_pruefen(c, zugang.gilde_id, zugang.id)
        g = _gilde(c, zugang.gilde_id)
    discord = {k: v for k, v in felder.items() if k.endswith("_id") and v}
    if discord:
        if g["ohne_bot"]:
            raise ApiFehler(409, "braucht_bot")
        if d.bot_discord is None:
            raise ApiFehler(424, "discord_nicht_erreichbar")
        rollen = await asyncio.to_thread(d.bot_discord.rollen, g["discord_guild_id"])
        kanaele = await asyncio.to_thread(d.bot_discord.kanaele, g["discord_guild_id"])
        if rollen is None or kanaele is None:
            raise ApiFehler(424, "discord_nicht_erreichbar")
        for feld in ("zugang_rolle_id", "raidlead_rolle_id"):
            if feld in discord and discord[feld] not in {r["id"] for r in rollen}:
                raise ApiFehler(422, "ungueltig", {"feld": feld})
        if "kanal_id" in discord:
            kanal = next((k for k in kanaele if k["id"] == discord["kanal_id"]), None)
            if kanal is None:
                raise ApiFehler(422, "ungueltig", {"feld": "kanal_id"})
            if not kanal["privat"]:
                raise ApiFehler(409, "kanal_oeffentlich")
    with d.db.verbinden() as c:
        for feld, wert in felder.items():
            if feld == "anfragen_bot":
                wert = None if wert is None else int(wert)
            elif feld.endswith("_id"):
                wert = wert or None
            if wert is None and feld in ("zuordnung", "anfragen_bot"):
                continue
            c.execute(EINSTELLUNG_SQL[feld], (wert, zugang.gilde_id))
        neu = _gilde(c, zugang.gilde_id)
        if neu["anfragen_bot"] and not neu["kanal_id"]:
            raise ApiFehler(409, "kanal_fehlt")  # bricht die Transaktion ab
        ansicht = _ansicht(d, c, zugang.gilde_id, zugang.mitglied)
    await d.ereignisse.server_ereignis(
        zugang.id,
        "gilde:verwaltung",
        {"gilde_id": zugang.gilde_id, "von_id": zugang.id, "was": "einstellungen"},
    )
    return ansicht


@router.get("/discord")
async def discord_lesen(request: Request, zugang: VerwalterInGilde) -> dict:
    """Rollen und Textkanaele des Discord-Servers der eigenen Gilde (zum Auswaehlen)."""
    d = dienste_von(request)
    _an(d)
    with d.db.verbinden() as c:
        _regeln_pruefen(c, zugang.gilde_id, zugang.id)
        g = _gilde(c, zugang.gilde_id)
    if g["ohne_bot"]:
        raise ApiFehler(409, "braucht_bot")
    if d.bot_discord is None:
        raise ApiFehler(424, "discord_nicht_erreichbar")
    rollen = await asyncio.to_thread(d.bot_discord.rollen, g["discord_guild_id"])
    kanaele = await asyncio.to_thread(d.bot_discord.kanaele, g["discord_guild_id"])
    if rollen is None or kanaele is None:
        raise ApiFehler(424, "discord_nicht_erreichbar")
    return {"rollen": rollen, "kanaele": kanaele}


@router.post("/nachricht")
async def nachricht_gilde(request: Request, anfrage: Nachricht, zugang: VerwalterInGilde) -> dict:
    """Nachricht der Gildenleitung in die Glocke: an ein Mitglied oder an alle Freien der Gilde."""
    d = dienste_von(request)
    _an(d)
    if anfrage.gilde_id is not None:
        raise ApiFehler(422, "ungueltig")
    with d.db.verbinden() as c:
        _regeln_pruefen(c, zugang.gilde_id, zugang.id)
    return await _nachricht(d, zugang.gilde_id, anfrage, zugang.mitglied, "nachricht_gildenleitung")


async def _nachricht(
    d: Dienste, gilde_id: int | None, anfrage: Nachricht, ich: Mitglied, art: str
) -> dict:
    """Legt die Nachricht in die Glocke der Empfaenger (nie an sich selbst)."""
    text = text_bereinigen(anfrage.text, glocke.TEXT_MAX)
    if not text:
        raise ApiFehler(422, "text_fehlt")
    grenze = d.betrieb["glocke"]["nachrichten_je_stunde"]
    if not d.begrenzer.erlaubt("glocke_nachricht", str(ich.id), grenze, 3600):
        raise ApiFehler(429, "zu_viele_anfragen")
    jetzt = _jetzt(d)
    with d.db.verbinden() as c:
        if anfrage.mitglied_id is not None and gilde_id is None:
            ziele = [
                z["id"]
                for z in c.execute("SELECT id FROM mitglieder WHERE id = ?", (anfrage.mitglied_id,))
            ]
        else:
            ziele = [
                z["mitglied_id"]
                for z in c.execute(
                    "SELECT mitglied_id FROM mitgliedschaften WHERE gilde_id = ? "
                    "AND status = 'frei' AND (? IS NULL OR mitglied_id = ?)",
                    (gilde_id, anfrage.mitglied_id, anfrage.mitglied_id),
                )
            ]
        ziele = [z for z in ziele if z != ich.id]
        if not ziele:
            raise ApiFehler(404, "nicht_gefunden")
        for ziel in ziele:
            glocke.senden(c, ziel, gilde_id, art, {"text": text}, {}, jetzt)
    for ziel in ziele:
        await glocke.melden(d, ziel)
    return {"ok": True, "empfaenger": len(ziele)}


# ------------------------------------------------------------------ Routen des Betreibers


@admin_router.put("/rechte/{mitglied_id}")
async def recht_betreiber(
    request: Request, mitglied_id: IdPfad, anfrage: RechtSetzen, ich: Betreiber
) -> dict:
    """Haken eines Rechts fuer jede Person in jeder Gilde (kontoweite Rechte ohne Gilde)."""
    d = dienste_von(request)
    await recht_setzen(d, anfrage.gilde_id, mitglied_id, anfrage, ich, "betreiber")
    with d.db.verbinden() as c:
        return {"pausen": rechte.eigene_pausen(c, mitglied_id, anfrage.gilde_id, _jetzt(d))}


@admin_router.post("/gilden/{gilde_id}/pausieren")
async def gilde_pausieren(
    request: Request, gilde_id: IdPfad, ich: Betreiber, anfrage: GildeGrund | None = None
) -> dict:
    """Pausiert eine aktive Gilde (nicht die Heimat): Mitglieder verlieren dort den Zugang, bis der
    Betreiber fortsetzt. Ohne Koerper ruft App 1.0.2 (kein Grund), mit Koerper ist der Grund
    Pflicht.
    """
    grund = _grund(anfrage) if anfrage is not None else None
    d = dienste_von(request)
    return await _gilde_status(d, gilde_id, ich, ("aktiv",), "pausiert", grund)


@admin_router.post("/gilden/{gilde_id}/fortsetzen")
async def gilde_fortsetzen(request: Request, gilde_id: IdPfad, ich: Betreiber) -> dict:
    """Setzt eine pausierte Gilde fort."""
    return await _gilde_status(dienste_von(request), gilde_id, ich, ("pausiert",), "aktiv")


@admin_router.post("/gilden/{gilde_id}/beenden")
async def gilde_beenden(
    request: Request, gilde_id: IdPfad, ich: Betreiber, anfrage: GildeGrund
) -> dict:
    """Beendet eine aktive oder pausierte Gilde (nicht die Heimat) mit Grund: Der Server loescht
    sofort alles bis auf die Nachweise, dann raeumt der Bot den Discord-Server und verlaesst ihn.
    """
    grund = _grund(anfrage)
    d = dienste_von(request)
    return await _gilde_status(d, gilde_id, ich, ("aktiv", "pausiert"), "beendet", grund)


def _grund(anfrage: GildeGrund) -> str:
    """Bereinigter Grund; leer heisst 422 `grund_fehlt`."""
    grund = text_bereinigen(anfrage.grund, GRUND_MAX)
    if not grund:
        raise ApiFehler(422, "grund_fehlt")
    return grund


# Art und Satz der Glocke je neuem Status (Saetze: `glocke.text` der App, `glocke` des Servers).
GLOCKE_JE_STATUS = {
    "pausiert": ("gilde_pausiert", "gilde_pausiert"),
    "aktiv": ("gilde_pausiert", "gilde_fortgesetzt"),
    "beendet": ("gilde_beendet", "gilde_beendet"),
}
EREIGNISSE = {
    "pausiert": "admin:gilde_pausiert",
    "aktiv": "admin:gilde_fortgesetzt",
    "beendet": "admin:gilde_beendet",
}


async def _gilde_status(
    d: Dienste,
    gilde_id: int,
    ich: Mitglied,
    von: tuple[str, ...],
    nach: str,
    grund: str | None = None,
) -> dict:
    """Wechselt den Status einer Gilde und sagt es Mitgliedern, Discord-Admin und Betreibern, mit
    `grund` in Glocke, Nachricht und Ereignis. Bei Beenden ohne Gildenbezug in der Glocke (das
    Loeschen naehme sie sonst mit).
    """
    jetzt = _jetzt(d)
    endet = nach == "beendet"
    art, satz = GLOCKE_JE_STATUS[nach]
    if grund and nach == "pausiert":  # Die App 1.0.2 pausiert ohne Grund.
        satz = "gilde_pausiert_grund"
    with d.db.verbinden() as c:
        g = _gilde(c, gilde_id)
        if g["id"] == gilden.heimat_id(d, c):
            raise ApiFehler(409, "heimat_geschuetzt")
        if g["status"] not in von:
            raise ApiFehler(409, "schon_entschieden")
        c.execute(
            "UPDATE gilden SET status = ?, status_seit = ? WHERE id = ?", (nach, jetzt, gilde_id)
        )
        betroffen = [
            z["mitglied_id"]
            for z in c.execute(
                "SELECT mitglied_id FROM mitgliedschaften WHERE gilde_id = ? AND status = 'frei'",
                (gilde_id,),
            )
        ]
        werte = {"gilde": g["name"], "satz": satz, **({"grund": grund} if grund else {})}
        bezug = None if endet else gilde_id
        for konto in betroffen:
            glocke.senden(c, konto, bezug, art, werte, {"gilde": bezug} if bezug else {}, jetzt)
        nachrichten = [
            z["id"]
            for z in c.execute("SELECT id FROM bot_nachrichten WHERE gilde_id = ?", (gilde_id,))
        ]
    daten = {"gilde_id": gilde_id, "admin_id": ich.id, **({"grund": grund} if grund else {})}
    await d.ereignisse.server_ereignis(ich.id, EREIGNISSE[nach], daten)
    # Betreiber und Discord-Admin lesen, was mit der beendeten Gilde passiert (ohne "Deine Daten").
    leitung = {**werte, "satz": "gilde_beendet_leitung"} if endet else werte
    await _betreiber_und_admin(d, gilde_id, art, leitung, endet=endet)
    if endet:
        gilden.fristen_anwenden(d)
        await abende.melden(d)
    for konto in betroffen:
        await gilden.zugang_neu(d, konto)
        await glocke.melden(d, konto)
    if endet:
        await _discord_verlassen(d, g["name"], g["discord_guild_id"], nachrichten)
    return gilden_antrag.uebersicht(d)


async def _discord_verlassen(d: Dienste, name: str, server: str, nachrichten: list[str]) -> None:
    """Nach dem Beenden: Der Bot loescht erst seine Nachrichten (danach fehlt ihm der Zugriff), dann
    verlaesst er den Server. Misslingt das Loeschen, vergisst der Server die Nummern, damit sie
    nichts blockieren.
    """
    if d.gilden_discord is None:
        return
    geloescht = await d.bot.nachrichten_loeschen(nachrichten)
    if not await asyncio.to_thread(d.gilden_discord.bot_entfernen, server):
        d.bot.hinweis(
            f"Der Bot konnte den Discord-Server von {name} nicht verlassen. "
            "Bitte den Discord-Admin, ihn zu entfernen."
        )
        return
    rest = len(nachrichten) - geloescht
    if rest:
        with d.db.verbinden() as c:
            c.executemany("DELETE FROM bot_nachrichten WHERE id = ?", [(n,) for n in nachrichten])
        d.bot.hinweis(
            f"Auf dem Discord-Server von {name} stehen noch Nachrichten des Bots ({rest}). "
            "Löschen kann sie dort nur ein Admin."
        )


@admin_router.post("/nachricht")
async def nachricht_betreiber(request: Request, anfrage: Nachricht, ich: Betreiber) -> dict:
    """Nachricht des Betreibers in die Glocke: an eine Person oder an alle Freien einer Gilde."""
    if (anfrage.mitglied_id is None) == (anfrage.gilde_id is None):
        raise ApiFehler(422, "ungueltig")
    return await _nachricht(
        dienste_von(request), anfrage.gilde_id, anfrage, ich, "nachricht_betreiber"
    )


# ------------------------------------------------------------------ Knopf im Gildenkanal


def knopf_pruefen(d: Dienste, gilde_id: int, daten: dict) -> Mitglied | None:
    """Klick auf einen Gilden-Knopf: Discord-Server und Kanal der Interaktion
    muessen zur Gilde passen, der Klickende muss dort freier Verwalter mit Regeln sein."""
    from coach_server.anmeldung import mitglied_aus

    # Nur im Server geklickt zaehlt (`member`); Direktnachrichten haben keinen.
    mitglied = daten.get("member")
    nutzer = mitglied.get("user") if isinstance(mitglied, dict) else None
    discord_id = str(nutzer.get("id", "")) if isinstance(nutzer, dict) else ""
    with d.db.verbinden() as c:
        g = c.execute("SELECT * FROM gilden WHERE id = ?", (gilde_id,)).fetchone()
        if (
            g is None
            or g["status"] != "aktiv"
            or str(daten.get("guild_id", "")) != g["discord_guild_id"]
            or str(daten.get("channel_id", "")) != (g["kanal_id"] or "")
        ):
            return None
        zeile = c.execute("SELECT * FROM mitglieder WHERE discord_id = ?", (discord_id,)).fetchone()
        if zeile is None:
            return None
        konto = mitglied_aus(d, zeile, _jetzt(d))
        if (
            konto.status != "aktiv"
            or konto.id not in gilden.verwalter_ids(c, gilde_id)
            or gilden.regeln_offen(c, gilde_id, konto.id)
            or gilden.bedingungen_offen(d, c, konto)
            or not any(z["gilde_id"] == gilde_id for z in gilden.freie(d, c, konto.id))
        ):
            return None
    return konto


def wartende(c, gilde_id: int, grenze: int = 10) -> list:
    """Wartende Anmeldungen einer Gilde (aelteste zuerst) fuer die Liste nur des Klickenden."""
    return c.execute(
        "SELECT m.id, m.name FROM mitgliedschaften s JOIN mitglieder m ON m.id = s.mitglied_id "
        "WHERE s.gilde_id = ? AND s.status = 'wartet' AND m.status = 'aktiv' "
        "ORDER BY s.status_seit, m.id LIMIT ?",
        (gilde_id, grenze),
    ).fetchall()

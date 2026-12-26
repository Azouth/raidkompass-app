"""Melden und Entfernen gesendeter Notizen, Fragen an die Raid-Leads und Antworten (DSA Art. 16 und
17).

Der Lead erfaehrt nie, wer gemeldet hat. Die Meldung speichert eine Kopie vom Meldezeitpunkt;
Entfernen nimmt die Fassung aus dem Plan und sperrt sie fuer erneutes Senden (`plan_entfernt`).
Der Betreiber sieht nur die Kopie des gemeldeten Beitrags.
"""

from __future__ import annotations

import json
from datetime import UTC, timedelta
from sqlite3 import Connection, Row
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from coach_server import abende, gilden, gilden_verwaltung, glocke, rechte
from coach_server.anmeldung import Mitglied
from coach_server.dienste import ApiFehler, Dienste, dienste_von
from coach_server.eingabe import text_bereinigen
from coach_server.gilden import Gildenzugang, in_gilde
from coach_server.gilden_verwaltung import RechtSetzen
from coach_server.guides import SlugPfad
from coach_server.ticket_daten import ticket_laden
from coach_server.uhr import zeit_text
from coach_server.zugriff import (
    Angemeldet,
    Betreiber,
    IdPfad,
    InGilde,
    Kontozugang,
    gilde_aus_kopf,
    gilde_noetig,
)
from raidkompass import lead_plan, lead_plan_meldung

router = APIRouter()

VerwalterInGilde = Annotated[Gildenzugang, Depends(gilde_noetig("verwalter"))]
GRUND_MAX = 200
NACHRICHT_MAX = 400
ID_MUSTER = lead_plan.regeln()["id_muster"]
BEITRAG = ("frage", "antwort")  # Meldungen zu Fragen an die Raid-Leads und Antworten darauf
# Rechte, die eine Meldung pausieren kann: wer eine Antwort schreibt, ist Lead (dafuer gibt es kein
# eigenes Recht, die Gildenleitung aendert dann die Rolle).
RECHTE_JE_ART = {
    "notiz": ("notizen_senden", "mitschauen"),
    "marker": ("notizen_senden", "mitschauen"),
    "zeichnung": ("notizen_senden", "mitschauen"),
    "frage": ("fragen_an_lead",),
    "antwort": (),
}

# Meldungen einer Gilde mit Lead; feste Abfrage traegt die Gildenbedingung. Die Gildenleitung
# bekommt `_GILDE` (ohne Meldende), der Betreiber `_BETREIBER` (mit Meldenden).
_AUSWAHL = (
    "SELECT p.id, p.gilde_id, p.abend_id, p.ticket_id, p.lead_id, p.slug, p.modus, p.art, "
    "p.eintrag_id, "
    "p.ort, p.kopie, p.grund, p.text, p.zeit, p.status, p.entschieden_von, p.entschieden_um, "
    "p.begruendung, p.entscheidung_nr, p.widerspruch_um, m.name AS lead_name, "
    "g.name AS gilde_name{zusatz}, "
    "CASE WHEN p.abend_id IS NULL AND p.ticket_id IS NULL THEN 1 ELSE "
    "(SELECT COUNT(*) FROM plan_meldungen q WHERE q.gilde_id = p.gilde_id "
    "AND q.abend_id IS p.abend_id AND q.ticket_id IS p.ticket_id AND q.slug IS p.slug "
    "AND q.modus IS p.modus AND q.art = p.art AND q.eintrag_id = p.eintrag_id) END AS anzahl, "
    "(SELECT s.rolle FROM mitgliedschaften s WHERE s.gilde_id = p.gilde_id "
    "AND s.mitglied_id = p.lead_id) AS lead_rolle "
    "FROM plan_meldungen p LEFT JOIN mitglieder m ON m.id = p.lead_id {join}"
    "JOIN gilden g ON g.id = p.gilde_id WHERE p.gilde_id = :gilde_id"
)
_GILDE = _AUSWAHL.format(zusatz="", join="")
_BETREIBER = _AUSWAHL.format(
    zusatz=", r.name AS melder_name", join="LEFT JOIN mitglieder r ON r.id = p.melder_id "
)


class MeldeGrund(BaseModel):
    """Warum gemeldet wird, optional ein kurzer Text (so meldet man eine Frage oder Antwort)."""

    model_config = ConfigDict(extra="forbid")

    grund: Literal["name", "beleidigend", "anderes"]
    text: str = Field("", max_length=GRUND_MAX)


class Meldung(MeldeGrund):
    """Eine Meldung zu einem Eintrag im Plan: welcher (bei `zeichnung` die Mechanik), warum,
    optional ein kurzer Text, und die Fassung, die das Mitglied gesehen hat
    (`lead_plan_meldung.kennung`). Aeltere Apps schicken sie nicht.
    """

    modus: Literal["normal", "cm", "lcm"]
    art: Literal["notiz", "marker", "zeichnung"]
    eintrag_id: str = Field(max_length=40, pattern=ID_MUSTER)
    fassung: str | None = Field(None, pattern="^[0-9a-f]{64}$")


class Entscheidung(BaseModel):
    """Entfernen (Grund Pflicht) oder Ablehnen."""

    model_config = ConfigDict(extra="forbid")

    entscheidung: Literal["entfernen", "ablehnen"]
    grund: str = Field("", max_length=GRUND_MAX)


class Nachricht(BaseModel):
    """Kurze Nachricht an den Lead (Glocke)."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=NACHRICHT_MAX)


class Pause(BaseModel):
    """Recht des Leads pausieren (`tage`: `notizen.pause_tage`, `offen`: bis zur Freigabe) oder
    die Pause aufheben."""

    model_config = ConfigDict(extra="forbid")

    recht: Literal["notizen_senden", "mitschauen", "fragen_an_lead"]
    dauer: Literal["tage", "offen", "aufheben"]
    grund: str = Field("", max_length=GRUND_MAX)


def _datum(zeit: str) -> str:
    """ "2026-12-24T20:00:00Z" als "24.12.2026" (Glockentext)."""
    jahr, monat, tag = zeit[:10].split("-")
    return f"{tag}.{monat}.{jahr}"


def _ort(plan: dict, art: str, eintrag_id: str) -> str:
    """Wo der Eintrag im Guide steht, als JSON-Text; die App macht daraus "Gorseval, Schritt 2"."""
    if art == "zeichnung":
        return json.dumps({"art": "eintrag", "id": eintrag_id}, ensure_ascii=False)
    eintrag = next(
        e for e in plan["notizen" if art == "notiz" else "marker"] if e["id"] == eintrag_id
    )
    if art == "notiz":
        return json.dumps(eintrag["anker"], ensure_ascii=False)
    if eintrag.get("anker") is not None:
        return json.dumps({"art": "eintrag", "id": eintrag["anker"]["eintrag"]}, ensure_ascii=False)
    return json.dumps({"art": "marker", "id": eintrag["schritt"]}, ensure_ascii=False)


@router.post("/v1/abende/{abend_id}/plan/{slug}/meldungen", status_code=201)
async def melden(
    request: Request, abend_id: IdPfad, slug: SlugPfad, daten: Meldung, zugang: InGilde
) -> dict:
    """Meldet einen gesendeten Eintrag des Abends; Eingangsbestaetigung ist die Antwort."""
    d = dienste_von(request)
    cfg = d.betrieb["notizen"]
    if not d.begrenzer.erlaubt("melden", str(zugang.id), cfg["meldungen_je_stunde"], 3600):
        raise ApiFehler(429, "zu_viele_anfragen")
    text = text_bereinigen(daten.text, cfg["meldung_text_max"], mehrzeilig=True)
    jetzt = zeit_text(d.uhr.jetzt())
    with d.db.verbinden() as c:
        # Zeichnungen gibt es erst ab Fassung 5 der Gilden-Vereinbarung.
        if daten.art == "zeichnung" and not gilden.s3_erlaubt(d, c, zugang.gilde_id):
            raise ApiFehler(403, "vereinbarung_s3")
        if daten.art == "zeichnung" and gilden.s3_alter_fehlt(d, c, zugang.mitglied):
            raise ApiFehler(403, "alter_fehlt")  # Nur mit 18-Haken.
        zeile = in_gilde(
            c,
            "SELECT a.lead_id, p.inhalt FROM abende a JOIN abend_plaene p ON p.abend_id = a.id "
            "WHERE a.gilde_id = :gilde_id AND a.id = :abend AND p.slug = :slug "
            "AND p.modus = :modus",
            zugang.gilde_id,
            abend=abend_id,
            slug=slug,
            modus=daten.modus,
        ).fetchone()
        plan = json.loads(zeile["inhalt"]) if zeile else None
        kopie = lead_plan_meldung.meldeinhalt(plan, daten.art, daten.eintrag_id) if plan else None
        # Nur gesendete Eintraege mit Inhalt; fremde Gilde, beendeter Abend: wie "gibt es nicht".
        if kopie is None:
            raise ApiFehler(404, "unbekannt")
        if zeile["lead_id"] == zugang.id:
            raise ApiFehler(403, "eigene_notiz")
        if daten.fassung is not None and daten.fassung != lead_plan_meldung.kennung(kopie):
            # Der Lead hat geaendert, waehrend der Dialog offen war: erst die neue Fassung ansehen.
            raise ApiFehler(409, "fassung_neu")
        doppelt = in_gilde(
            c,
            "SELECT 1 FROM plan_meldungen WHERE gilde_id = :gilde_id AND abend_id = :abend "
            "AND slug = :slug AND modus = :modus AND art = :art AND eintrag_id = :eintrag "
            "AND melder_id = :melder AND kopie = :kopie",
            zugang.gilde_id,
            abend=abend_id,
            slug=slug,
            modus=daten.modus,
            art=daten.art,
            eintrag=daten.eintrag_id,
            melder=zugang.id,
            kopie=kopie,
        ).fetchone()
        if doppelt:
            raise ApiFehler(409, "schon_gemeldet")
        nummer = c.execute(
            "INSERT INTO plan_meldungen (gilde_id, abend_id, lead_id, slug, modus, art, "
            "eintrag_id, ort, kopie, grund, text, melder_id, zeit) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                zugang.gilde_id,
                abend_id,
                zeile["lead_id"],
                slug,
                daten.modus,
                daten.art,
                daten.eintrag_id,
                _ort(plan, daten.art, daten.eintrag_id),
                kopie,
                daten.grund,
                text,
                zugang.id,
                jetzt,
            ),
        ).lastrowid
        lead_verwalter = abende.ist_verwalter(c, zeile["lead_id"], zugang.gilde_id)
    await _benachrichtigen(d, zugang.gilde_id, lead_verwalter)
    return {"nr": nummer, "nur_betreiber": lead_verwalter}


@router.post("/v1/tickets/{ticket_id}/nachrichten/{nachricht_id}/meldungen", status_code=201)
async def beitrag_melden(
    request: Request, ticket_id: IdPfad, nachricht_id: IdPfad, daten: MeldeGrund, ich: Angemeldet
) -> dict:
    """Meldet eine Frage an die Raid-Leads oder eine Antwort darauf. Melden kann, wer das Ticket
    sieht, nicht den eigenen Beitrag; sonst 404. Der Verfasser erfaehrt davon nichts.
    """
    d = dienste_von(request)
    cfg = d.betrieb["notizen"]
    if not d.begrenzer.erlaubt("melden", str(ich.id), cfg["meldungen_je_stunde"], 3600):
        raise ApiFehler(429, "zu_viele_anfragen")
    text = text_bereinigen(daten.text, cfg["meldung_text_max"], mehrzeilig=True)
    with d.db.verbinden() as c:
        zeile, _ = ticket_laden(d, c, ticket_id, ich, gilde_aus_kopf(request))
        n = c.execute(
            "SELECT id, autor_id, von, text FROM ticket_nachrichten WHERE id = ? AND ticket_id = ? "
            "AND entfernt IS NULL",
            (nachricht_id, ticket_id),
        ).fetchone()
        if zeile["art"] != "raidlead" or n is None:
            raise ApiFehler(404, "nicht_gefunden")
        if n["autor_id"] == ich.id:
            raise ApiFehler(403, "eigener_beitrag")
        doppelt = in_gilde(
            c,
            "SELECT 1 FROM plan_meldungen WHERE gilde_id = :gilde_id AND ticket_id = :ticket "
            "AND eintrag_id = :eintrag AND melder_id = :melder",
            zeile["gilde_id"],
            ticket=ticket_id,
            eintrag=str(nachricht_id),
            melder=ich.id,
        ).fetchone()
        if doppelt:
            raise ApiFehler(409, "schon_gemeldet")
        nummer = in_gilde(
            c,
            "INSERT INTO plan_meldungen (gilde_id, ticket_id, lead_id, art, eintrag_id, ort, "
            "kopie, grund, text, melder_id, zeit) VALUES (:gilde_id, :ticket, :autor, :art, "
            ":eintrag, '{}', :kopie, :grund, :text, :melder, :zeit)",
            zeile["gilde_id"],
            ticket=ticket_id,
            autor=n["autor_id"],
            art="frage" if n["von"] == "mitglied" else "antwort",
            eintrag=str(nachricht_id),
            kopie=n["text"],
            grund=daten.grund,
            text=text,
            melder=ich.id,
            zeit=zeit_text(d.uhr.jetzt()),
        ).lastrowid
        nur_betreiber = abende.ist_verwalter(c, n["autor_id"], zeile["gilde_id"])
    await _benachrichtigen(d, zeile["gilde_id"], nur_betreiber)
    return {"nr": nummer, "nur_betreiber": nur_betreiber}


async def _benachrichtigen(d: Dienste, gilde_id: int, nur_betreiber: bool) -> None:
    """Push `meldung` ohne Inhalt: an Verwalter der Gilde (nicht bei Notizen von Verwaltern) und
    an Betreiber mit offenem Leitstand. Sie holen die Liste danach selbst."""
    nachricht = {"v": 1, "typ": "meldung"}
    if not nur_betreiber:
        await d.live.an_gilde(gilde_id, nachricht, "verwalter")
    await d.live.an_admins(nachricht)


def _sicht(z: Row, betreiber: bool) -> dict:
    """Eine Meldung fuer die Ansicht; `melder` und `vorher` setzt nur der Betreiber dazu. Bei
    Fragen und Antworten nur die Kopie des gemeldeten Beitrags, keine Ticket-Nummer."""
    felder = (
        "id", "gilde_id", "abend_id", "slug", "modus", "art", "eintrag_id", "kopie", "grund",
        "text", "zeit", "status", "entschieden_von", "entschieden_um", "begruendung", "lead_name",
        "gilde_name", "anzahl",
    )  # fmt: skip
    sicht = {k: z[k] for k in felder}
    sicht["ort"] = json.loads(z["ort"])
    sicht["laeuft"] = z["abend_id"] is not None or z["ticket_id"] is not None
    if not betreiber:
        sicht.pop("gilde_id")
    return sicht


@router.get("/v1/gilde/meldungen")
async def gilde_liste(request: Request, zugang: VerwalterInGilde) -> dict:
    """Meldungen der eigenen Gilde fuer die Gildenleitung: ohne Meldende, ohne Meldungen ueber
    Notizen von Verwaltern dieser Gilde (Rolle beim Lesen geprueft), offene zuerst."""
    with dienste_von(request).db.verbinden() as c:
        zeilen = in_gilde(
            c, _GILDE + " ORDER BY p.status != 'offen', p.id DESC LIMIT 200", zugang.gilde_id
        ).fetchall()
    return {"meldungen": [_sicht(z, False) for z in zeilen if z["lead_rolle"] != "verwalter"]}


@router.get("/v1/admin/meldungen")
async def admin_liste(request: Request, ich: Betreiber) -> dict:
    """Alle Meldungen fuer den Betreiber, mit Meldenden und "Vorher" (entfernte Notizen des Leads
    in den letzten `notizen.meldung_tage` Tagen)."""
    d = dienste_von(request)
    del ich
    grenze = zeit_text(d.uhr.jetzt() - timedelta(days=d.betrieb["notizen"]["meldung_tage"]))
    ergebnis = []
    with d.db.verbinden() as c:
        for g in c.execute("SELECT id FROM gilden ORDER BY id").fetchall():
            for z in in_gilde(c, _BETREIBER + " ORDER BY p.id DESC LIMIT 200", g["id"]):
                sicht = {**_sicht(z, True), "melder": z["melder_name"]}
                sicht["vorher"] = c.execute(
                    "SELECT COUNT(DISTINCT IFNULL(slug, '') || IFNULL(modus, '') || art || "
                    "eintrag_id || IFNULL(abend_id, '') || '/' || IFNULL(ticket_id, '')) "
                    "FROM plan_meldungen WHERE lead_id = ? "
                    "AND status = 'entfernt' AND entschieden_um >= ?",
                    (z["lead_id"], grenze),
                ).fetchone()[0]
                ergebnis.append(sicht)
    ergebnis.sort(key=lambda m: (m["status"] != "offen", -m["id"]))
    return {"meldungen": ergebnis[:200]}


@router.get("/v1/konto/meldungen")
async def eigene(request: Request, ich: Kontozugang) -> dict:
    """Eigene Meldungen (DSA 16 Abs. 5): Boss oder Art (Frage, Antwort), Grund, Zeit, Ergebnis und
    dessen Begruendung; nichts ueber den Verfasser.
    """
    with dienste_von(request).db.verbinden() as c:
        zeilen = c.execute(
            "SELECT id, slug, modus, art, grund, zeit, status, entschieden_um, begruendung "
            "FROM plan_meldungen "
            "WHERE melder_id = ? ORDER BY id DESC LIMIT 100",
            (ich.id,),
        ).fetchall()
    return {"meldungen": [dict(z) for z in zeilen]}


def _meldung(c: Connection, nr: int, gilde_id: int | None) -> Row:
    """Die Meldung (Gildenleitung: nur aus ihrer Gilde und nicht ueber Verwalter); sonst 404."""
    if gilde_id is None:
        g = c.execute("SELECT gilde_id FROM plan_meldungen WHERE id = ?", (nr,)).fetchone()
        if g is None:
            raise ApiFehler(404, "unbekannt")
        return in_gilde(c, _GILDE + " AND p.id = :nr", g["gilde_id"], nr=nr).fetchone()
    z = in_gilde(c, _GILDE + " AND p.id = :nr", gilde_id, nr=nr).fetchone()
    if z is None or z["lead_rolle"] == "verwalter":
        raise ApiFehler(404, "unbekannt")
    return z


def _gleiche(
    c: Connection, z: Row, status: str, von: str, grund: str, jetzt: str, vorher: str = "offen"
) -> None:
    """Entscheidung fuer alle offenen Meldungen zum selben Eintrag in derselben Fassung; eine andere
    Fassung bleibt offen. Ohne verlaessliche Herkunft (Abend oder Ticket geloescht) gilt nur die
    gewaehlte Meldung.
    """
    in_gilde(
        c,
        "UPDATE plan_meldungen SET status = :status, entschieden_von = :von, "
        "entschieden_um = :jetzt, begruendung = :grund, entscheidung_nr = :nr "
        "WHERE gilde_id = :gilde_id "
        "AND status IN ('offen', :vorher) AND abend_id IS :abend AND ticket_id IS :ticket "
        "AND slug IS :slug "
        "AND modus IS :modus AND art = :art AND eintrag_id = :eintrag AND kopie = :kopie "
        "AND (id = :nr OR COALESCE(:abend, :ticket) IS NOT NULL)",
        z["gilde_id"],
        nr=z["id"],
        status=status,
        von=von,
        jetzt=jetzt,
        grund=grund,
        abend=z["abend_id"],
        ticket=z["ticket_id"],
        slug=z["slug"],
        modus=z["modus"],
        art=z["art"],
        eintrag=z["eintrag_id"],
        kopie=z["kopie"],
        vorher=vorher,
    )


def begruendung(art: str, melde_grund: str, von: str, grund: str) -> dict:
    """Begruendung an den Verfasser als Werte der Glocke: wer, Grund, Regel, was entfernt wurde, wie
    lange (DSA Art. 17). Den Satz setzt die App in ihrer Sprache.
    """
    return {
        "satz": f"entfernt_{von}",
        "grund": grund,
        "regel": melde_grund,
        "umfang": art,
        "dauer": "beitrag" if art in BEITRAG else "plan",
    }


def _aus_ticket_nehmen(c: Connection, z: Row, von: str) -> None:
    """Leert eine gemeldete Frage oder Antwort im Ticket (nur in der Gilde der Meldung); die
    Kopie bleibt in der Meldung. Ist die Frage schon geloescht, gibt es nichts zu tun."""
    in_gilde(
        c,
        "UPDATE ticket_nachrichten SET text = '', entfernt = :von WHERE id = :nachricht "
        "AND ticket_id IN (SELECT id FROM tickets WHERE gilde_id = :gilde_id AND id = :ticket)",
        z["gilde_id"],
        von=von,
        nachricht=int(z["eintrag_id"]),
        ticket=z["ticket_id"],
    )


def _bezug(z: Row) -> dict:
    """Bezug eines Glocken-Eintrags zur Meldung: die Frage (Ticket) oder die Stelle im Plan."""
    if z["art"] in BEITRAG:
        return {"ticket": z["ticket_id"]} if z["ticket_id"] is not None else {}
    return {"slug": z["slug"], "modus": z["modus"], "art": z["art"], "eintrag_id": z["eintrag_id"]}


def _plan_schreiben(c: Connection, z: Row, slug: str, modus: str, plan: dict) -> None:
    """Schreibt einen Plan des Abends der Meldung (kompakt, nur in der Gilde der Meldung)."""
    in_gilde(
        c,
        "UPDATE abend_plaene SET inhalt = :inhalt WHERE abend_id IN "
        "(SELECT id FROM abende WHERE gilde_id = :gilde_id AND id = :abend) "
        "AND slug = :slug AND modus = :modus",
        z["gilde_id"],
        inhalt=lead_plan.json_text(lead_plan.kompakt(plan)),
        abend=z["abend_id"],
        slug=slug,
        modus=modus,
    )


def _andere_plaene_bereinigen(c: Connection, z: Row, gesperrt: set[str]) -> None:
    """Gesperrte Formen gelten im ganzen Abend (`_senden_pruefen`) und verschwinden darum auch aus
    den anderen Plaenen des Abends; sonst lehnte das naechste Senden dort ab, was alle noch
    sehen.
    """
    andere = in_gilde(
        c,
        "SELECT p.slug, p.modus, p.inhalt FROM abend_plaene p JOIN abende a ON a.id = p.abend_id "
        "WHERE a.gilde_id = :gilde_id AND a.id = :abend "
        "AND NOT (p.slug = :slug AND p.modus = :modus)",
        z["gilde_id"],
        abend=z["abend_id"],
        slug=z["slug"],
        modus=z["modus"],
    ).fetchall()
    for zeile in andere:
        plan = json.loads(zeile["inhalt"])
        neu = lead_plan_meldung.striche_entfernen(plan, gesperrt)
        if neu["zeichnungen"] != plan.get("zeichnungen", []):
            _plan_schreiben(c, z, zeile["slug"], zeile["modus"], neu)


def _aus_plan_nehmen(c: Connection, z: Row, grund: str, von: str, jetzt: str) -> tuple[bool, bool]:
    """Nimmt die gemeldete Fassung aus dem gesendeten Plan, sperrt jeden gemeldeten Teil fuer diese
    Entscheidung und zaehlt die Version hoch. Gibt (Plan geaendert, inzwischen geaendert)
    zurueck.
    """
    if z["abend_id"] is None:
        return False, False
    zeile = in_gilde(
        c,
        "SELECT p.inhalt FROM abend_plaene p JOIN abende a ON a.id = p.abend_id "
        "WHERE a.gilde_id = :gilde_id AND a.id = :abend AND p.slug = :slug AND p.modus = :modus",
        z["gilde_id"],
        abend=z["abend_id"],
        slug=z["slug"],
        modus=z["modus"],
    ).fetchone()
    plan = json.loads(zeile["inhalt"]) if zeile is not None else lead_plan.leer()
    neu, sperren, inzwischen = lead_plan_meldung.aus_plan_nehmen(
        plan, z["art"], z["eintrag_id"], z["kopie"]
    )
    if zeile is not None:
        _plan_schreiben(c, z, z["slug"], z["modus"], neu)
    if z["art"] == "zeichnung":
        _andere_plaene_bereinigen(c, z, {s[2] for s in sperren})
    for art, eintrag_id, fingerabdruck in sperren:
        c.execute(
            "INSERT OR REPLACE INTO plan_entfernt (abend_id, slug, modus, art, eintrag_id, "
            "text_hash, entscheidung_nr, grund, von, zeit) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                z["abend_id"], z["slug"], z["modus"], art, eintrag_id, fingerabdruck, z["id"],
                grund, von, jetzt,
            ),
        )  # fmt: skip
    abende.version_erhoehen(c, z["gilde_id"], z["abend_id"])
    return True, inzwischen


async def entscheiden(
    d: Dienste, nr: int, gilde_id: int | None, daten: Entscheidung, ich_id: int
) -> dict:
    """Entfernen oder Ablehnen; `gilde_id` None heisst Betreiber. Der Betreiber darf eine abgelehnte
    Meldung nachtraeglich entfernen, damit er handeln kann, auch wenn die Gilde den Beitrag
    stehen liess.
    """
    von = "betreiber" if gilde_id is None else "gildenleitung"
    grund = text_bereinigen(daten.grund, GRUND_MAX)
    if daten.entscheidung == "entfernen" and not grund:
        raise ApiFehler(422, "grund_fehlt")
    jetzt = zeit_text(d.uhr.jetzt())
    with d.db.verbinden() as c:
        z = _meldung(c, nr, gilde_id)
        ueberstimmen = (
            gilde_id is None and z["status"] == "bleibt" and daten.entscheidung == "entfernen"
        )
        if z["status"] != "offen" and not ueberstimmen:
            raise ApiFehler(409, "schon_entschieden")
        lead_id, ziel_gilde = z["lead_id"], z["gilde_id"]
        beitrag = z["art"] in BEITRAG
        geaendert = inzwischen = False
        if daten.entscheidung == "ablehnen":
            _gleiche(c, z, "bleibt", von, grund, jetzt)
        else:
            if beitrag:
                _aus_ticket_nehmen(c, z, von)
            else:
                geaendert, inzwischen = _aus_plan_nehmen(c, z, grund, von, jetzt)
            _gleiche(c, z, "entfernt", von, grund, jetzt, "bleibt" if ueberstimmen else "offen")
            if lead_id is not None:
                bezug = _bezug(z) if beitrag else {**_bezug(z), "abend": z["abend_id"]}
                glocke.senden(
                    c, lead_id, ziel_gilde, "beitrag_entfernt" if beitrag else "notiz_entfernt",
                    begruendung(z["art"], z["grund"], von, grund), bezug, jetzt,
                )  # fmt: skip
    if daten.entscheidung == "entfernen" and lead_id is not None:
        art = "ticket:beitrag_entfernt" if beitrag else "plan:entfernt"
        await d.ereignisse.server_ereignis(
            lead_id, art, {"grund": grund, "von": von, "gilde_id": ziel_gilde}
        )
        await glocke.melden(d, lead_id)
    if daten.entscheidung == "ablehnen":
        await d.ereignisse.server_ereignis(
            ich_id, "meldung:abgelehnt", {"von": von, "gilde_id": ziel_gilde}
        )
    if geaendert:
        await abende.melden(d)
    if beitrag or daten.entscheidung == "ablehnen":
        return {"ok": True}
    # Die Karte sagt dann "Inzwischen geaendert. Gesperrt ist die gemeldete Fassung."
    return {"ok": True, "inzwischen_geaendert": inzwischen}


async def nachricht(d: Dienste, nr: int, gilde_id: int | None, daten: Nachricht) -> dict:
    """Nachricht an den Verfasser, als Glocken-Eintrag mit Bezug auf Notiz oder Frage."""
    von = "betreiber" if gilde_id is None else "gildenleitung"
    text = text_bereinigen(daten.text, NACHRICHT_MAX, mehrzeilig=True)
    if not text:
        raise ApiFehler(422, "ungueltig")
    art = "nachricht_betreiber" if gilde_id is None else "nachricht_gildenleitung"
    with d.db.verbinden() as c:
        z = _meldung(c, nr, gilde_id)
        if z["lead_id"] is None:
            raise ApiFehler(404, "unbekannt")
        glocke.senden(
            c, z["lead_id"], z["gilde_id"], art, {"text": text}, _bezug(z), zeit_text(d.uhr.jetzt())
        )
        lead_id, ziel_gilde = z["lead_id"], z["gilde_id"]
    await d.ereignisse.server_ereignis(
        lead_id, "meldung:nachricht", {"von": von, "gilde_id": ziel_gilde}
    )
    await glocke.melden(d, lead_id)
    return {"ok": True}


async def pausieren(
    d: Dienste, nr: int, ich: Mitglied, zugang: Gildenzugang | None, daten: Pause
) -> dict:
    """Pausiert oder gibt das zur Art passende Recht des Verfassers in der Gilde frei. Berechtigung,
    Pruefspur und Glocke erledigt `gilden_verwaltung.recht_setzen`.
    """
    gilde_id = zugang.gilde_id if zugang else None
    with d.db.verbinden() as c:
        z = _meldung(c, nr, gilde_id)
        if daten.recht not in RECHTE_JE_ART[z["art"]]:
            raise ApiFehler(422, "ungueltig")
        if zugang is not None and gilden.regeln_offen(c, zugang.gilde_id, zugang.id):
            raise ApiFehler(403, "regeln_fehlen")
    if z["lead_id"] is None:
        raise ApiFehler(404, "unbekannt")
    tag = None  # "7 Tage": die Pause gilt bis einschliesslich heute + `pause_tage`
    if daten.dauer == "tage":
        heute = d.uhr.jetzt().astimezone(UTC).date()
        tag = (heute + timedelta(days=d.betrieb["notizen"]["pause_tage"])).isoformat()
    anfrage = RechtSetzen(
        recht=daten.recht, an=daten.dauer == "aufheben", bis=tag, grund=daten.grund or None
    )
    von = "betreiber" if zugang is None else "gildenleitung"
    await gilden_verwaltung.recht_setzen(d, z["gilde_id"], z["lead_id"], anfrage, ich, von)
    with d.db.verbinden() as c:
        pause = rechte.pause(c, z["lead_id"], z["gilde_id"], daten.recht, zeit_text(d.uhr.jetzt()))
    return {"ok": True, "bis": pause["bis"] if pause else None}


@router.post("/v1/gilde/meldungen/{nr}/entscheiden")
async def gilde_entscheiden(
    request: Request, nr: IdPfad, daten: Entscheidung, zugang: VerwalterInGilde
) -> dict:
    """Gildenleitung entscheidet (nur ihre Gilde, nicht ueber Verwalter)."""
    return await entscheiden(dienste_von(request), nr, zugang.gilde_id, daten, zugang.id)


@router.post("/v1/gilde/meldungen/{nr}/nachricht")
async def gilde_nachricht(
    request: Request, nr: IdPfad, daten: Nachricht, zugang: VerwalterInGilde
) -> dict:
    """Gildenleitung schreibt dem Lead (Glocke)."""
    return await nachricht(dienste_von(request), nr, zugang.gilde_id, daten)


@router.post("/v1/gilde/meldungen/{nr}/pause")
async def gilde_pause(request: Request, nr: IdPfad, daten: Pause, zugang: VerwalterInGilde) -> dict:
    """Gildenleitung pausiert ein Recht des Leads in ihrer Gilde oder gibt es frei."""
    return await pausieren(dienste_von(request), nr, zugang.mitglied, zugang, daten)


@router.post("/v1/admin/meldungen/{nr}/entscheiden")
async def admin_entscheiden(
    request: Request, nr: IdPfad, daten: Entscheidung, ich: Betreiber
) -> dict:
    """Betreiber entscheidet (jede Gilde)."""
    return await entscheiden(dienste_von(request), nr, None, daten, ich.id)


@router.post("/v1/admin/meldungen/{nr}/nachricht")
async def admin_nachricht(request: Request, nr: IdPfad, daten: Nachricht, ich: Betreiber) -> dict:
    """Betreiber schreibt dem Lead (Glocke)."""
    del ich
    return await nachricht(dienste_von(request), nr, None, daten)


@router.post("/v1/admin/meldungen/{nr}/widerspruch")
async def admin_widerspruch(request: Request, nr: IdPfad, ich: Betreiber) -> dict:
    """Betreiber gibt einem Widerspruch gegen das Entfernen statt: die Sperren dieser Entscheidung
    fallen und der Lead darf erneut senden. Je Entscheidung einmal, sonst 409 `kein_widerspruch`.
    """
    d = dienste_von(request)
    jetzt = zeit_text(d.uhr.jetzt())
    frei = False
    with d.db.verbinden() as c:
        z = _meldung(c, nr, None)
        if z["status"] != "entfernt" or z["art"] in BEITRAG or z["widerspruch_um"] is not None:
            raise ApiFehler(409, "kein_widerspruch")
        entscheidung = z["entscheidung_nr"] if z["entscheidung_nr"] is not None else z["id"]
        in_gilde(
            c,
            "UPDATE plan_meldungen SET widerspruch_um = :jetzt WHERE gilde_id = :gilde_id "
            "AND (entscheidung_nr = :entscheidung OR id = :nr)",
            z["gilde_id"],
            jetzt=jetzt,
            entscheidung=entscheidung,
            nr=z["id"],
        )
        # Ein beendeter Abend ist geloescht (abend_id NULL), seine Sperren mit ihm.
        laeuft = z["abend_id"] is not None
        if laeuft:
            frei = _zuordnungen_aufheben(c, z, entscheidung)
        if z["lead_id"] is not None:
            glocke.senden(
                c, z["lead_id"], z["gilde_id"], "nachricht_betreiber",
                {"satz": "widerspruch_erfolg"}, {**_bezug(z), "abend": z["abend_id"]}, jetzt,
            )  # fmt: skip
    daten = {"von": "betreiber", "gilde_id": z["gilde_id"]}
    await d.ereignisse.server_ereignis(ich.id, "meldung:widerspruch", daten)
    if z["lead_id"] is not None:
        await glocke.melden(d, z["lead_id"])
    if frei:
        await abende.melden(d)
    return {"ok": True, "abend_laeuft": laeuft}


def _zuordnungen_aufheben(c: Connection, z: Row, entscheidung: int) -> bool:
    """Loescht die Sperren der Entscheidung im Abend der Meldung; gibt zurueck, ob dadurch eine
    Form ganz frei wurde (dann steigt die Planversion: der Lead sieht `entfernt` neu)."""

    def gesperrt() -> set[str]:
        return {
            r["text_hash"]
            for r in c.execute(
                "SELECT text_hash FROM plan_entfernt WHERE abend_id = ?", (z["abend_id"],)
            )
        }

    vorher = gesperrt()
    c.execute(
        "DELETE FROM plan_entfernt WHERE abend_id = ? AND entscheidung_nr = ?",
        (z["abend_id"], entscheidung),
    )
    if vorher == gesperrt():
        return False
    abende.version_erhoehen(c, z["gilde_id"], z["abend_id"])
    return True


@router.post("/v1/admin/meldungen/{nr}/pause")
async def admin_pause(request: Request, nr: IdPfad, daten: Pause, ich: Betreiber) -> dict:
    """Betreiber pausiert ein Recht des Leads oder gibt es frei."""
    return await pausieren(dienste_von(request), nr, ich, None, daten)


def liegen(d: Dienste) -> list[int]:
    """Gilden, in denen eine Meldung laenger als `gilden.liegen_tage` offen bei der Gildenleitung
    liegt. Meldungen ueber Notizen, Fragen und Antworten von Verwaltern sieht nur der Betreiber,
    sie zaehlen nicht.
    """
    grenze = zeit_text(d.uhr.jetzt() - timedelta(days=d.betrieb["gilden"]["liegen_tage"]))
    with d.db.verbinden() as c:
        return [
            z[0]
            for z in c.execute(
                "SELECT DISTINCT p.gilde_id FROM plan_meldungen p WHERE p.status = 'offen' "
                "AND p.zeit < ? AND COALESCE((SELECT s.rolle FROM mitgliedschaften s "
                "WHERE s.gilde_id = p.gilde_id AND s.mitglied_id = p.lead_id), '') != 'verwalter'",
                (grenze,),
            )
        ]


def fristen_anwenden(d: Dienste) -> dict:
    """Fristen aus `betrieb.json` `notizen`: Bestaetigungen, entschiedene und offene Meldungen.
    Glocke und abgelaufene Pausen raeumt der Takt.
    """
    cfg = d.betrieb["notizen"]
    jetzt = d.uhr.jetzt()

    def grenze(tage: int) -> str:
        return zeit_text(jetzt - timedelta(days=tage))

    with d.db.verbinden() as c:
        ergebnis = {
            "bestaetigungen": c.execute(
                "DELETE FROM plan_bestaetigungen WHERE zeit < ?",
                (grenze(cfg["bestaetigung_tage"]),),
            ).rowcount,
            "meldungen": c.execute(
                "DELETE FROM plan_meldungen WHERE (status != 'offen' AND entschieden_um < ?) "
                "OR zeit < ?",
                (grenze(cfg["meldung_tage"]), grenze(cfg["meldung_offen_max_tage"])),
            ).rowcount,
        }
    return ergebnis

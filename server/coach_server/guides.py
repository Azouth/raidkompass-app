"""Gruppentaktik je Boss-Guide auf dem Server, als Versionen (Entwurf, aktiv, alt). Lesen duerfen
die Freigeschalteten der Gilde, schreiben nur der Betreiber.

Der Inhalt ist fremde Eingabe: Er geht durch `raidkompass.guide_eigen.pruefen`, gespeichert wird
nur die bereinigte Fassung und nur ohne Fehler. Jede Route prueft die Rechte bei jeder Anfrage.
"""

from __future__ import annotations

import json
from sqlite3 import Connection
from typing import Annotated

from fastapi import APIRouter, Path, Request
from pydantic import BaseModel

from coach_server.dienste import ApiFehler, dienste_von
from coach_server.gilden import in_gilde
from coach_server.uhr import zeit_text
from coach_server.zugriff import BetreiberInGilde, IdPfad, InGilde
from raidkompass import guide_eigen

REGELN = guide_eigen.regeln()["eigen"]
# Hoechstzahl Meldungen in einer Ablehnung: genug zum Verbessern, nie eine riesige Antwort.
MELDUNGEN_MAX = 20

router = APIRouter(prefix="/v1/guides")
admin_router = APIRouter(prefix="/v1/admin/guides")
SlugPfad = Annotated[str, Path(max_length=REGELN["slug_max"], pattern=REGELN["slug_muster"])]


class Speichern(BaseModel):
    """Neue Version (Entwurf) mit dem ganzen Inhalt der Gruppentaktik eines Bosses."""

    inhalt: dict


def _uebersicht(c: Connection, gilde_id: int, slug: str) -> dict:
    """Versionen eines Bosses, neueste zuerst, und welche gerade aktiv ist."""
    zeilen = in_gilde(
        c,
        "SELECT g.version, g.status, g.zeit, g.veroeffentlicht, m.name AS autor "
        "FROM guide_eigen g LEFT JOIN mitglieder m ON m.id = g.autor_id "
        "WHERE g.gilde_id = :gilde_id AND g.slug = :slug ORDER BY g.version DESC",
        gilde_id,
        slug=slug,
    ).fetchall()
    versionen = [dict(z) for z in zeilen]
    aktiv = next((v["version"] for v in versionen if v["status"] == "aktiv"), None)
    return {"slug": slug, "aktiv": aktiv, "versionen": versionen}


def _version(c: Connection, gilde_id: int, slug: str, version: int) -> dict | None:
    """Eine Version der Gilde oder None."""
    zeile = in_gilde(
        c,
        "SELECT version, status, inhalt FROM guide_eigen "
        "WHERE gilde_id = :gilde_id AND slug = :slug AND version = :version",
        gilde_id,
        slug=slug,
        version=version,
    ).fetchone()
    if zeile is None:
        return None
    return {
        "version": zeile["version"],
        "status": zeile["status"],
        "inhalt": json.loads(zeile["inhalt"]),
    }


@router.get("/eigen")
async def eigen_lesen(request: Request, zugang: InGilde) -> dict:
    """Veroeffentlichte Gruppentaktik der eigenen Gilde: {"guides": {slug: {version, zeit,
    inhalt}}}."""
    with dienste_von(request).db.verbinden() as c:
        zeilen = in_gilde(
            c,
            "SELECT slug, version, veroeffentlicht, inhalt FROM guide_eigen "
            "WHERE gilde_id = :gilde_id AND status = 'aktiv' ORDER BY slug",
            zugang.gilde_id,
        ).fetchall()
    return {
        "guides": {
            z["slug"]: {
                "version": z["version"],
                "zeit": z["veroeffentlicht"],
                "inhalt": json.loads(z["inhalt"]),
            }
            for z in zeilen
        }
    }


@admin_router.get("/{slug}")
async def versionen_lesen(request: Request, slug: SlugPfad, zugang: BetreiberInGilde) -> dict:
    """Versionen des Bosses und der Inhalt der neuesten (fuer den Editor); ohne Version `null`."""
    with dienste_von(request).db.verbinden() as c:
        stand = _uebersicht(c, zugang.gilde_id, slug)
        neueste = stand["versionen"][0]["version"] if stand["versionen"] else None
        stand["neueste"] = _version(c, zugang.gilde_id, slug, neueste) if neueste else None
    return stand


@admin_router.get("/{slug}/{version}")
async def version_lesen(
    request: Request, slug: SlugPfad, version: IdPfad, zugang: BetreiberInGilde
) -> dict:
    """Inhalt einer Version (z. B. um eine alte in den Editor zu laden)."""
    with dienste_von(request).db.verbinden() as c:
        gefunden = _version(c, zugang.gilde_id, slug, version)
    if gefunden is None:
        raise ApiFehler(404, "nicht_gefunden")
    return gefunden


@admin_router.post("/{slug}")
async def speichern(
    request: Request, slug: SlugPfad, daten: Speichern, zugang: BetreiberInGilde
) -> dict:
    """Speichert den Inhalt als neue Version (Entwurf); 422 mit `meldungen`, wenn etwas fehlt."""
    sauber, fehler = guide_eigen.pruefen(daten.inhalt)
    if fehler:
        raise ApiFehler(422, "ungueltig", {"meldungen": fehler[:MELDUNGEN_MAX]})
    d = dienste_von(request)
    gilde_id = zugang.gilde_id
    with d.db.verbinden() as c:
        letzte = in_gilde(
            c,
            "SELECT COALESCE(MAX(version), 0) FROM guide_eigen "
            "WHERE gilde_id = :gilde_id AND slug = :slug",
            gilde_id,
            slug=slug,
        ).fetchone()[0]
        in_gilde(
            c,
            "INSERT INTO guide_eigen (gilde_id, slug, version, inhalt, autor_id, zeit) "
            "VALUES (:gilde_id, :slug, :version, :inhalt, :autor, :zeit)",
            gilde_id,
            slug=slug,
            version=letzte + 1,
            inhalt=json.dumps(sauber, ensure_ascii=False),
            autor=zugang.id,
            zeit=zeit_text(d.uhr.jetzt()),
        )
        # Aeltere Versionen ueber der Grenze fallen weg; die aktive bleibt immer.
        in_gilde(
            c,
            "DELETE FROM guide_eigen WHERE gilde_id = :gilde_id AND slug = :slug "
            "AND status != 'aktiv' AND version NOT IN (SELECT version FROM guide_eigen "
            "WHERE gilde_id = :gilde_id AND slug = :slug ORDER BY version DESC LIMIT :grenze)",
            gilde_id,
            slug=slug,
            grenze=REGELN["versionen_max"],
        )
        stand = _uebersicht(c, gilde_id, slug)
    return {**stand, "version": letzte + 1}


@admin_router.post("/{slug}/{version}/veroeffentlichen")
async def veroeffentlichen(
    request: Request, slug: SlugPfad, version: IdPfad, zugang: BetreiberInGilde
) -> dict:
    """Macht die Version fuer die Gilde sichtbar; die bisher aktive wird `alt`."""
    d = dienste_von(request)
    gilde_id = zugang.gilde_id
    with d.db.verbinden() as c:
        if _version(c, gilde_id, slug, version) is None:
            raise ApiFehler(404, "nicht_gefunden")
        _aktive_ablegen(c, gilde_id, slug)
        in_gilde(
            c,
            "UPDATE guide_eigen SET status = 'aktiv', veroeffentlicht = :zeit "
            "WHERE gilde_id = :gilde_id AND slug = :slug AND version = :version",
            gilde_id,
            zeit=zeit_text(d.uhr.jetzt()),
            slug=slug,
            version=version,
        )
        return _uebersicht(c, gilde_id, slug)


def _aktive_ablegen(c: Connection, gilde_id: int, slug: str) -> None:
    """Die aktive Version des Bosses wird `alt`."""
    in_gilde(
        c,
        "UPDATE guide_eigen SET status = 'alt' "
        "WHERE gilde_id = :gilde_id AND slug = :slug AND status = 'aktiv'",
        gilde_id,
        slug=slug,
    )


@admin_router.post("/{slug}/zuruecknehmen")
async def zuruecknehmen(request: Request, slug: SlugPfad, zugang: BetreiberInGilde) -> dict:
    """Nimmt die Veroeffentlichung zurueck: die Gilde sieht wieder nur den Standard-Guide."""
    with dienste_von(request).db.verbinden() as c:
        _aktive_ablegen(c, zugang.gilde_id, slug)
        return _uebersicht(c, zugang.gilde_id, slug)

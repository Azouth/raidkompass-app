"""Betreiber-Routen `/v1/admin/*` (Leitstand). Der Router verlangt bei jeder Anfrage den Betreiber
(`ADMIN_DISCORD_IDS`), nicht nur die Oberflaeche. Sperren betrifft das Konto, Freischalten und
Rolle die Mitgliedschaft in einer Gilde (`gilde_id`). Jede Aenderung wird als Ereignis `admin:*`
festgehalten und wirkt sofort auf offene Verbindungen und Abende.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field, StrictInt, StrictStr

from coach_server import abende, auskunft, gilden, loeschliste
from coach_server.anmeldung import Mitglied
from coach_server.dienste import ApiFehler, Dienste, dienste_von
from coach_server.eingabe import text_bereinigen
from coach_server.hilfe_daten import beenden_fuer
from coach_server.konto import mitglied_detail, zusammenfassung
from coach_server.uhr import text_zeit, zeit_text
from coach_server.zugriff import (
    Betreiber,
    IdAbfrage,
    IdPfad,
    SeiteAbfrage,
    TextAbfrage,
    betreiber_noetig,
)

router = APIRouter(prefix="/v1/admin", dependencies=[betreiber_noetig()])
# Rollennamen und -nummern vor Schema 12 und ihre Rolle in der Gilde; None: nur ueber die .env.
ROLLEN_ALT = {
    "anfaenger": "mitglied",
    "fortgeschritten": "mitglied",
    "mitglied": "mitglied",
    "raidlead": "raidlead",
    "verwalter": "verwalter",
    "admin": None,
    1: "mitglied",
    2: "mitglied",
    3: "raidlead",
    4: None,
}


class MitgliedAenderung(BaseModel):
    """Aenderung an einem Konto oder seiner Mitgliedschaft; alle Felder sind freiwillig."""

    # `abgelehnt`: eine wartende Anmeldung in der Gilde ablehnen (sperrt nur die Mitgliedschaft).
    status: Literal["frei", "gesperrt", "abgelehnt"] | None = None
    rolle: StrictStr | StrictInt | None = None
    gesperrt_bis: str | None = None
    grund: str | None = None
    gilde_id: StrictInt | None = Field(default=None, ge=1, le=2**53)


def _gilden_rolle(wert: str | int) -> str:
    """Rolle in der Gilde aus altem oder neuem Namen (oder Nummer 1 bis 4); sonst 422 oder 409."""
    if isinstance(wert, bool) or wert not in ROLLEN_ALT:
        raise ApiFehler(422, "ungueltig")
    rolle = ROLLEN_ALT[wert]
    if rolle is None:
        # Betreiber wird man nur ueber ADMIN_DISCORD_IDS in der .env
        raise ApiFehler(409, "admin_nur_konfig")
    return rolle


@router.get("/mitglieder")
async def mitglieder_liste(request: Request) -> dict:
    """Zusammenfassung aller Mitglieder fuer den Leitstand, dazu die Gilden mit ihrer Art: ohne Bot
    heisst Neuanmeldung alle `ohne_bot_tage` Tage. Nur lesend; die Art setzt nur die Migration.
    """
    d = dienste_von(request)
    with d.db.verbinden() as c:
        zeilen = c.execute("SELECT * FROM mitglieder ORDER BY name COLLATE NOCASE, id").fetchall()
        alle_gilden = c.execute(
            "SELECT id, name, status, ohne_bot FROM gilden ORDER BY id"
        ).fetchall()
        return {
            "mitglieder": [zusammenfassung(d, c, z) for z in zeilen],
            "stand": d.live.stand,
            "gilden": [
                {
                    "id": g["id"],
                    "name": g["name"],
                    "status": g["status"],
                    "ohne_bot": bool(g["ohne_bot"]),
                }
                for g in alle_gilden
            ],
            "ohne_bot_tage": d.betrieb["gilden"]["ohne_bot_tage"],
        }


@router.get("/mitglieder/{mitglied_id}")
async def mitglied_lesen(request: Request, mitglied_id: IdPfad, ich: Betreiber) -> dict:
    """Detail eines Mitglieds, dieselbe Funktion wie `GET /v1/konto`."""
    detail = mitglied_detail(dienste_von(request), mitglied_id, ich.id)
    if detail is None:
        raise ApiFehler(404, "nicht_gefunden")
    return detail


@router.get("/mitglieder/{mitglied_id}/export")
async def mitglied_export(request: Request, mitglied_id: IdPfad, ich: Betreiber) -> dict:
    """Auskunft fuer ein Mitglied, das per Mail fragt. Danach steht `admin:export` mit dem Admin in
    der Zeitleiste des Mitglieds (nicht Teil dieser Datei).
    """
    d = dienste_von(request)
    export = await auskunft.erstellen(d, mitglied_id)
    if export is None:
        raise ApiFehler(404, "nicht_gefunden")
    await d.ereignisse.server_ereignis(mitglied_id, "admin:export", {"admin_id": ich.id})
    return export


@router.patch("/mitglieder/{mitglied_id}")
async def mitglied_aendern(
    request: Request,
    mitglied_id: IdPfad,
    aenderung: MitgliedAenderung,
    ich: Betreiber,
) -> dict:
    """Gibt frei, setzt Rolle, sperrt oder entsperrt (Leitstand der App)."""
    d = dienste_von(request)
    return await mitglied_aendern_durch(d, mitglied_id, aenderung, ich, "leitstand")


async def mitglied_aendern_durch(
    d: Dienste,
    mitglied_id: int,
    aenderung: MitgliedAenderung,
    ich: Mitglied | None,
    durch: str,
    nur_wenn: str | None = None,
) -> dict:
    """Die eine Aenderungslogik fuer Leitstand, Discord und Server-Befehl. `nur_wenn` prueft den
    Status in derselben Transaktion (sonst 409 `schon_entschieden`), damit nie zweimal
    entschieden wird; `abgelehnt` sperrt nur die Mitgliedschaft.
    """
    neue_rolle = _gilden_rolle(aenderung.rolle) if aenderung.rolle is not None else None
    bis = None
    if aenderung.gesperrt_bis:
        zeit = text_zeit(aenderung.gesperrt_bis)
        if zeit is None or zeit <= d.uhr.jetzt():
            raise ApiFehler(422, "ungueltig")
        bis = zeit_text(zeit)
    with d.db.verbinden() as c:
        zeile = c.execute("SELECT * FROM mitglieder WHERE id = ?", (mitglied_id,)).fetchone()
        if zeile is None:
            raise ApiFehler(404, "nicht_gefunden")
        gilde_id = aenderung.gilde_id or gilden.heimat_id(d, c)
        mitgliedschaft = c.execute(
            "SELECT status, rolle FROM mitgliedschaften WHERE gilde_id = ? AND mitglied_id = ?",
            (gilde_id, mitglied_id),
        ).fetchone()
        alt_status = mitgliedschaft["status"] if mitgliedschaft else None
        if nur_wenn is not None and alt_status != nur_wenn:
            raise ApiFehler(409, "schon_entschieden")
        if ich is not None and mitglied_id == ich.id and (aenderung.status or neue_rolle):
            raise ApiFehler(409, "selbst_geschuetzt")
        if zeile["discord_id"] in d.konfig.admin_discord_ids and (aenderung.status or neue_rolle):
            raise ApiFehler(409, "admin_geschuetzt")
        if neue_rolle is not None and mitgliedschaft is None:
            raise ApiFehler(404, "nicht_gefunden")
        if aenderung.status == "abgelehnt" and alt_status != "wartet":
            raise ApiFehler(409, "schon_entschieden")
        ereignisse: list[tuple[str, dict]] = []
        aenderungen: list[gilden.Aenderung] = []
        if neue_rolle is not None and neue_rolle != mitgliedschaft["rolle"]:
            aenderungen.append(gilden.aendern(d, c, gilde_id, mitglied_id, rolle=neue_rolle))
            ereignisse.append(("admin:rolle", {"rolle": neue_rolle, "gilde_id": gilde_id}))
        if aenderung.status == "gesperrt":
            grund = text_bereinigen(aenderung.grund, 200)
            c.execute(
                "UPDATE mitglieder SET status = 'gesperrt', gesperrt_bis = ?, sperrgrund = ? "
                "WHERE id = ?",
                (bis, grund, mitglied_id),
            )
            c.execute("DELETE FROM sitzungen WHERE mitglied_id = ?", (mitglied_id,))
            loeschliste.eintragen(d, c, mitglied_id, "sperre", gesperrt=True, bis=bis)
            ereignisse.append(("admin:sperre", {"bis": bis} if bis else {}))
        elif aenderung.status == "abgelehnt":
            aenderungen.append(gilden.aendern(d, c, gilde_id, mitglied_id, status="gesperrt"))
            ereignisse.append(("admin:abgelehnt", {"gilde_id": gilde_id}))
        elif aenderung.status == "frei":
            if zeile["status"] == "gesperrt":
                c.execute(
                    "UPDATE mitglieder SET status = 'aktiv', gesperrt_bis = NULL, sperrgrund = '' "
                    "WHERE id = ?",
                    (mitglied_id,),
                )
                loeschliste.eintragen(d, c, mitglied_id, "sperre", gesperrt=False, bis=None)
                ereignisse.append(("admin:entsperrt", {}))
            if alt_status == "wartet":
                aenderungen.append(gilden.aendern(d, c, gilde_id, mitglied_id, status="frei"))
                rolle = neue_rolle or mitgliedschaft["rolle"]
                ereignisse.append(("admin:freigabe", {"rolle": rolle, "gilde_id": gilde_id}))
    wer = {"durch": durch, **({"admin_id": ich.id} if ich is not None else {})}
    for art, daten in ereignisse:
        await d.ereignisse.server_ereignis(mitglied_id, art, {**daten, **wer})
    if alt_status == "wartet" and aenderung.status:
        wer_name = ich.name if ich is not None else None
        d.bot.anmeldung_entschieden(
            mitglied_id, gilde_id, zeile["name"], aenderung.status == "frei", wer_name
        )
    if aenderung.status == "gesperrt":
        await beenden_fuer(d, mitglied_id, "sperre")
        # Ein gesperrter Lead fuehrt keinen Abend mehr, in keiner Gilde.
        await abende.beenden_fuer(d, mitglied_id)
    for eine in aenderungen:
        await gilden.nach_aenderung(d, eine)
    await d.live.an_mitglied(mitglied_id, {"v": 1, "typ": "zugang"})
    await d.live.rechte_neu_lesen(mitglied_id)
    await d.live.mitglied_geaendert(mitglied_id)
    return mitglied_detail(d, mitglied_id, ich.id if ich is not None else 0)


@router.get("/ereignisse")
async def ereignisse_lesen(
    request: Request,
    mitglied: IdAbfrage = None,
    art: TextAbfrage = None,
    seit: TextAbfrage = None,
    seite: SeiteAbfrage = 0,
) -> dict:
    """Zeitleiste mit freiwilligen Filtern Mitglied, Art, Beginn."""
    return dienste_von(request).ereignisse.abfragen(
        mitglied_id=mitglied, art=art, seit=seit, seite=seite
    )

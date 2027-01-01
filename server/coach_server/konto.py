"""Mitglieds-Daten: Zusammenfassung, Detail, eigene Zeitleiste, Konto loeschen.

`mitglied_detail` speist "Mein Konto" und die Admin-Detailansicht, damit das Mitglied sieht, was
der Betreiber sieht. Technik-Felder ohne Freigabe der Stufe sind None.
"""

from __future__ import annotations

import json
from sqlite3 import Connection, Row

from fastapi import APIRouter, Request

from coach_server import abende, auskunft, gilden, gilden_antrag, rechte, sprache, termine
from coach_server.anmeldung import geltender_status, mitglied_aus
from coach_server.dienste import Dienste, dienste_von
from coach_server.eingabe import version_tupel
from coach_server.entscheidungen import STANDARD, abgelehnt, setzen, stufen
from coach_server.hilfe_daten import beenden_fuer
from coach_server.loeschliste import eintragen, lesen, streuwert
from coach_server.uhr import text_zeit, zeit_text
from coach_server.zugriff import Kontozugang, SeiteAbfrage

router = APIRouter(prefix="/v1/konto")


def einrichtung_kurz(text: str | None) -> dict | None:
    """Ampel und Codes (ohne Einzelwerte) aus dem gespeicherten Check-Ergebnis."""
    if not text:
        return None
    daten = json.loads(text)
    punkte = daten.get("punkte", [])
    return {
        "ampel": daten.get("ampel", "grau"),
        "rot": [p["code"] for p in punkte if p.get("stufe") == "rot"],
        "gelb": [p["code"] for p in punkte if p.get("stufe") == "gelb"],
    }


def _letztes(c: Connection, mitglied_id: int, art: str) -> dict | None:
    """Neuestes Ereignis einer Art als {zeit, ...daten} oder None."""
    z = c.execute(
        "SELECT zeit, daten FROM ereignisse WHERE mitglied_id = ? AND art = ? "
        "ORDER BY zeit DESC, id DESC LIMIT 1",
        (mitglied_id, art),
    ).fetchone()
    return {"zeit": z["zeit"], **json.loads(z["daten"])} if z else None


def _einfuehrung(c: Connection, mitglied_id: int) -> dict | None:
    """Stand der ersten Einfuehrung aus dem letzten Ereignis `assistent`: fertig oder Schritt."""
    letztes = _letztes(c, mitglied_id, "assistent")
    if letztes is None:
        return None
    return {"fertig": letztes.get("fertig") is True, "schritt": letztes.get("schritt")}


def offene_sitzung(c: Connection, mitglied_id: int) -> Row | None:
    """Offene (angefragte oder aktive) Hilfesitzung des Mitglieds."""
    return c.execute(
        "SELECT * FROM hilfesitzungen WHERE mitglied_id = ? AND status IN ('angefragt', 'aktiv') "
        "ORDER BY id DESC LIMIT 1",
        (mitglied_id,),
    ).fetchone()


def _hilfe_wort(sitzung: Row | None) -> str | None:
    """Stand der offenen Hilfesitzung: angefragt, angeboten, aktiv oder None. "angeboten" trennt ein
    Admin-Angebot von einer Anfrage des Mitglieds.
    """
    if sitzung is None:
        return None
    if sitzung["status"] == "angefragt" and sitzung["gestartet_von"] == "admin":
        return "angeboten"
    return sitzung["status"]


def _zuletzt_da(d: Dienste, c: Connection, zeile: Row, a2: bool) -> str | None:
    """Tag des letzten Kontakts fuer den Betreiber, nur mit Stufe a2. Wer "Mehr Infos" abgelehnt
    hat, rechnet nicht damit, dass ein Teil davon ohne Frage kommt: sein Nein gilt als Widerspruch.
    Erst ab der App-Version, die den Hinweis dazu zeigt: Er muss vorher kommen (Art. 13 Abs. 3).
    """
    if not a2 or not zeile["letzter_kontakt"] or abgelehnt(c, zeile["id"], "freiwillig"):
        return None
    version = version_tupel(zeile["letzte_version"])
    if version is None or version < version_tupel(d.betrieb["texte"]["zuletzt_da_ab_version"]):
        return None
    return zeile["letzter_kontakt"][:10]


def zusammenfassung(d: Dienste, c: Connection, zeile: Row) -> dict:
    """Karte eines Mitglieds fuer den Leitstand. Freiwillige Felder ohne Freigabe sind None;
    Ablehnungen zeigt die Karte nicht, sonst entstuende Druck.
    """
    mid = zeile["id"]
    jetzt = zeit_text(d.uhr.jetzt())
    konto = mitglied_aus(d, zeile, jetzt)
    zustand = d.live.zustand(mid)
    sitzung = offene_sitzung(c, mid)
    a2, b, frei = (stufen(c, mid)[s] for s in ("betreiber_anzeige", "fehler", "freiwillig"))
    return {
        "id": mid,
        "name": zeile["name"],
        # `status` und `rolle` wie vor Schema 12 (Heimatgilde), damit alte Apps sie lesen;
        # `konto_status` und `gilden` sind der neue Stand.
        "status": _status_alt(d, c, konto),
        "rolle": gilden.rolle_konto(d, c, konto),
        "konto_status": geltender_status(zeile, jetzt),
        "ohne_gilde": _ohne_gilde(d, c, konto),
        "gilden": [
            {"gilde_id": g["gilde_id"], "status": g["status"], "rolle": g["rolle"]}
            for g in gilden.mitgliedschaften(c, mid)
        ],
        "version": zeile["letzte_version"] if a2 else None,
        "online": zustand["online"] if a2 else None,
        "zuletzt_da": _zuletzt_da(d, c, zeile, a2),
        "einrichtung": einrichtung_kurz(zeile["einrichtung"]) if frei else None,
        "aktiv": zustand["aktiv"] if frei else None,
        "online_seit": zustand["online_seit"] if frei else None,
        "erstellt": zeile["erstellt"],
        "zuletzt_online": zeile["zuletzt_online"] if frei else None,
        "zuletzt_aktiv": zeile["zuletzt_aktiv"] if frei else None,
        "einfuehrung": _einfuehrung(c, mid) if frei else None,
        "letzter_fehler": _letztes(c, mid, "fehler") if b else None,
        "tickets_offen": c.execute(
            "SELECT COUNT(*) FROM tickets WHERE mitglied_id = ? AND status != 'erledigt'", (mid,)
        ).fetchone()[0],
        "hilfe": _hilfe_wort(sitzung),
        "stand": d.live.stand,
    }


def _status_alt(d: Dienste, c: Connection, konto) -> str:
    """Status wie vor Schema 12: frei, wartet oder gesperrt. Ohne Gilde zugelassen und nirgends auf
    Freischaltung wartend heisst `frei`, denn niemand muss dieses Konto freischalten.
    """
    status = gilden.zugangsstatus(d, c, konto)
    if status == "wartet" and _ohne_gilde(d, c, konto):
        wartend = any(z["status"] == "wartet" for z in gilden.mitgliedschaften(c, konto.id))
        return "wartet" if wartend else "frei"
    return "frei" if status == "ok" else status


def _ohne_gilde(d: Dienste, c: Connection, konto) -> bool:
    """Arbeitet ohne freie Gilde, weil zugelassen (nicht Betreiber, Konto nicht gesperrt)."""
    return (
        not gilden.hat_gildenzugang(d, c, konto)
        and konto.status == "aktiv"
        and gilden.ohne_gilde_zugelassen(c, konto.id)
    )


def mitglied_detail(d: Dienste, mitglied_id: int, betrachter: int) -> dict | None:
    """Alles, was der Server ueber ein Mitglied zeigt (nie Logs, Pfade, IP-Adressen).

    Die weitergeleitete Ansicht bekommen nur das Mitglied selbst und der Helfer der aktiven
    Sitzung (`betrachter`); andere Admins sehen nur "in Hilfe".
    """
    with d.db.verbinden() as c:
        zeile = c.execute("SELECT * FROM mitglieder WHERE id = ?", (mitglied_id,)).fetchone()
        if zeile is None:
            return None
        detail = zusammenfassung(d, c, zeile)
        sitzung = c.execute(
            "SELECT admin_id FROM hilfesitzungen WHERE mitglied_id = ? AND status = 'aktiv'",
            (mitglied_id,),
        ).fetchone()
        sitzungen = c.execute(
            "SELECT id, gestartet_von, status, angefragt_um, begonnen_um, beendet_um "
            "FROM hilfesitzungen WHERE mitglied_id = ? ORDER BY id DESC LIMIT 20",
            (mitglied_id,),
        ).fetchall()
    darf_sehen = sitzung is not None and betrachter in (mitglied_id, sitzung["admin_id"])
    # Ohne Stufe `freiwillig` loescht `entscheidungen.setzen` die Einrichtung: leer heisst leer.
    punkte = json.loads(zeile["einrichtung"]).get("punkte", []) if zeile["einrichtung"] else []
    detail.update(
        {
            "gesperrt_bis": zeile["gesperrt_bis"],
            "sperrgrund": zeile["sperrgrund"],
            "letzte_anmeldung": zeile["letzte_anmeldung"],
            "einrichtung_zeit": zeile["einrichtung_zeit"],
            "einrichtung_punkte": punkte,
            "ansicht": d.live.ansicht(mitglied_id) if darf_sehen else None,
            "hilfesitzungen": [dict(s) for s in sitzungen],
        }
    )
    return detail


async def konto_loeschen(d: Dienste, mitglied_id: int) -> None:
    """Loescht das Mitglied mit allen Daten (Fremdschluessel). In fremden Raid-Lead-Fragen wird der
    Name leer; angenommene Verwalter-Regeln gehen vorher ins Nachweisarchiv.
    """
    # Sitzungen, in denen das Mitglied Admin war, bleiben sonst ohne Admin offen (SET NULL).
    await beenden_fuer(d, mitglied_id, "konto_geloescht")
    await abende.beenden_fuer(d, mitglied_id)  # sonst bliebe sein Abend fuer alle stehen
    d.bot.konto_geloescht(mitglied_id, d.betrieb["bot"]["loeschen_je_lauf"])
    await d.live.schliessen(mitglied_id, 4401)
    with d.db.verbinden() as c:
        gilden.nachweis_archivieren(c, mitglied_id, zeit_text(d.uhr.jetzt()))
        zeile = c.execute(
            "SELECT discord_id FROM mitglieder WHERE id = ?", (mitglied_id,)
        ).fetchone()
        betroffen = []
        if zeile is not None:
            gilden_antrag.konto_geloescht(c, zeile["discord_id"])
            betroffen = termine.person_loeschen(c, zeile["discord_id"], zeit_text(d.uhr.jetzt()))
        c.execute("DELETE FROM mitglieder WHERE id = ?", (mitglied_id,))
    d.live.vergessen(mitglied_id)
    await termine.nach_loeschen(d, betroffen)


async def loeschliste_anwenden(d: Dienste) -> int:
    """Beim Serverstart: wendet jede Zeile der Loeschliste erneut an und gibt die Zahl der wirksamen
    Zeilen zurueck. Entzogene Mitgliedschaften und Rollen kommen nicht zurueck, die Kontosperre
    folgt der juengsten Zeile.
    """
    eintraege = lesen(d)
    if not eintraege:
        return 0
    with d.db.verbinden() as c:
        mitglieder = {
            streuwert(d, z["discord_id"]): (z["id"], z["erstellt"])
            for z in c.execute("SELECT id, discord_id, erstellt FROM mitglieder")
        }
    wirksam = 0
    sperren: dict[int, dict] = {}
    pausen: dict[tuple, dict] = {}
    for e in eintraege:
        treffer = mitglieder.get(e["discord_mac"])
        if treffer is None:
            continue
        mitglied_id, erstellt = treffer
        if e["art"] == "sperre":
            sperren[mitglied_id] = e  # die Datei ist nach Zeit geordnet: die letzte gilt
            continue
        if e["art"] == "recht":
            pausen[(mitglied_id, e["gilde_id"], e["recht"])] = e  # ebenso: die letzte gilt
            continue
        # Gleiche Sekunde zaehlt als zurueckgespielt: neu anmelden dauert laenger.
        if e["art"] == "konto" and text_zeit(erstellt) <= text_zeit(e["zeit"]):
            await konto_loeschen(d, mitglied_id)
            mitglieder = {k: w for k, w in mitglieder.items() if w[0] != mitglied_id}
            wirksam += 1
        elif e["art"] in STANDARD:
            wirksam += _stufe_aus(d, mitglied_id, e)
        elif e["art"] == "mitgliedschaft":
            wirksam += await _entzug(d, mitglied_id, e)
    for mitglied_id, e in sperren.items():
        if mitglied_id in {w[0] for w in mitglieder.values()}:
            wirksam += await _sperre(d, mitglied_id, e)
    for (mitglied_id, _gilde, _recht), e in pausen.items():
        if mitglied_id in {w[0] for w in mitglieder.values()}:
            wirksam += _pause(d, mitglied_id, e)
    return wirksam


def _pause(d: Dienste, mitglied_id: int, e: dict) -> int:
    """Stellt eine Rechte-Pause nach der juengsten Zeile her, wenn die Datenbank nicht erst danach
    geaendert wurde. Den Grund kennt die Liste nicht (freier Text); er steht dann neutral da."""
    jetzt = zeit_text(d.uhr.jetzt())
    gilde_id, recht = e["gilde_id"], e["recht"]
    pausiert = e["pausiert"] and (e["bis"] is None or e["bis"] > jetzt)
    with d.db.verbinden() as c:
        zeile = c.execute(
            "SELECT zeit FROM rechte_pausen WHERE IFNULL(gilde_id, 0) = ? AND mitglied_id = ? "
            "AND recht = ?",
            (gilde_id or 0, mitglied_id, recht),
        ).fetchone()
        if zeile is not None and text_zeit(zeile["zeit"]) > text_zeit(e["zeit"]):
            return 0  # nach der Zeile neu gesetzt: dieser Stand gilt
        if pausiert == (rechte.pause(c, mitglied_id, gilde_id, recht, jetzt) is not None):
            return 0
        if (
            gilde_id is not None
            and not c.execute(
                "SELECT 1 FROM mitgliedschaften WHERE gilde_id = ? AND mitglied_id = ?",
                (gilde_id, mitglied_id),
            ).fetchone()
        ):
            return 0
        if pausiert:
            rechte.pausieren(
                c,
                gilde_id,
                mitglied_id,
                recht,
                e["bis"],
                rechte.GRUND_WIEDERHERGESTELLT,
                None,
                e["zeit"],
                von_rolle=e["von_rolle"],
            )
        else:
            rechte.freigeben(c, gilde_id, mitglied_id, recht, None, jetzt)
    return 1


async def _sperre(d: Dienste, mitglied_id: int, e: dict) -> int:
    """Stellt die Kontosperre nach der juengsten Zeile her. Sperren und Entsperren stehen beide in
    der Liste, die letzte Zeile ist also der Stand vor dem Zurueckspielen; eine abgelaufene
    befristete Sperre zaehlt als entsperrt.
    """
    bis = e["bis"]
    gesperrt = e["gesperrt"] and (bis is None or text_zeit(bis) > d.uhr.jetzt())
    with d.db.verbinden() as c:
        jetzt = c.execute("SELECT status FROM mitglieder WHERE id = ?", (mitglied_id,)).fetchone()
        if jetzt is None or gesperrt == (jetzt["status"] == "gesperrt"):
            return 0
        if gesperrt:
            c.execute(
                "UPDATE mitglieder SET status = 'gesperrt', gesperrt_bis = ? WHERE id = ?",
                (bis, mitglied_id),
            )
            c.execute("DELETE FROM sitzungen WHERE mitglied_id = ?", (mitglied_id,))
        else:
            c.execute(
                "UPDATE mitglieder SET status = 'aktiv', gesperrt_bis = NULL, sperrgrund = '' "
                "WHERE id = ?",
                (mitglied_id,),
            )
    if gesperrt:
        await beenden_fuer(d, mitglied_id, "sperre")
        await abende.beenden_fuer(d, mitglied_id)
    return 1


async def _entzug(d: Dienste, mitglied_id: int, e: dict) -> int:
    """Wiederholt einen Rechteentzug: Status beendet/gesperrt und kleinere Rolle, wenn der Stand
    in der Datenbank nicht erst nach der Zeile entstanden ist (dann gilt der neuere)."""
    zeit = text_zeit(e["zeit"])
    with d.db.verbinden() as c:
        z = c.execute(
            "SELECT status, rolle, status_seit, rolle_seit FROM mitgliedschaften "
            "WHERE gilde_id = ? AND mitglied_id = ?",
            (e["gilde_id"], mitglied_id),
        ).fetchone()
        if z is None:
            return 0
        status = None
        if e["status"] in ("gesperrt", "beendet") and z["status"] != e["status"]:
            status = e["status"] if text_zeit(z["status_seit"]) <= zeit else None
        rolle = None
        if gilden.RANG[z["rolle"]] > gilden.RANG[e["rolle"]] and text_zeit(z["rolle_seit"]) <= zeit:
            rolle = e["rolle"]
        if status is None and rolle is None:
            return 0
        # Zeit der echten Aenderung: die Frist danach beginnt nicht mit dem Zurueckspielen neu.
        aenderung = gilden.aendern(
            d, c, e["gilde_id"], mitglied_id, status=status, rolle=rolle, zeit=e["zeit"]
        )
    await gilden.nach_aenderung(d, aenderung)
    return 1


def _stufe_aus(d: Dienste, mitglied_id: int, e: dict) -> int:
    """Schaltet die Stufe aus, wenn sie an ist und nicht erst nach der Zeile eingeschaltet wurde."""
    with d.db.verbinden() as c:
        wahl = c.execute(
            "SELECT wert, zeit FROM entscheidungen WHERE mitglied_id = ? AND art = ?",
            (mitglied_id, e["art"]),
        ).fetchone()
        if wahl is None:
            an = STANDARD[e["art"]]
        else:
            an = wahl["wert"] == "an" and text_zeit(wahl["zeit"]) <= text_zeit(e["zeit"])
        if not an:
            return 0  # schon aus oder danach neu eingeschaltet: diese Wahl gilt
        # Zeit, Textversion und Sprache der echten Wahl, nicht die des Zurueckspielens. Zeilen von
        # vor Schema 23 haben keine Sprache, damals gab es nur Deutsch.
        gezeigt = e.get("sprache")
        if gezeigt not in sprache.vorhanden(d.betrieb):
            gezeigt = sprache.STANDARD
        setzen(d, c, mitglied_id, e["art"], False, e.get("text_version"), e["zeit"], gezeigt)
    return 1


@router.get("")
async def konto(request: Request, ich: Kontozugang) -> dict:
    """Die eigenen Daten, genau wie sie der Admin sieht."""
    return mitglied_detail(dienste_von(request), ich.id, ich.id)


@router.get("/export")
async def konto_export(request: Request, ich: Kontozugang) -> dict:
    """Alles, was der Server ueber mich hat (Auskunft und Export, `auskunft.py`)."""
    return await auskunft.erstellen(dienste_von(request), ich.id)


@router.get("/ereignisse")
async def konto_ereignisse(request: Request, ich: Kontozugang, seite: SeiteAbfrage = 0) -> dict:
    """Die eigene Zeitleiste."""
    return dienste_von(request).ereignisse.abfragen(mitglied_id=ich.id, seite=seite)


@router.delete("")
async def konto_loeschen_route(request: Request, ich: Kontozugang) -> dict:
    """Loescht das eigene Konto. Gesperrte koennen das nicht: sonst waere die Sperre umgehbar.
    Die Loeschliste haelt die Loeschung auch ueber das Zurueckspielen einer Sicherung."""
    d = dienste_von(request)
    with d.db.verbinden() as c:
        eintragen(d, c, ich.id, "konto")
    await konto_loeschen(d, ich.id)
    return {"ok": True}

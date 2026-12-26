"""WebSocket `/v1/live`: Anmeldung beim Aufbau, Nachrichten der App, Grenzen je Verbindung.

Schliesscodes: 4401 Anmeldung noetig, 4403 nicht freigegeben oder gesperrt, 4426 Update noetig,
4400 unbekannte Protokollversion, 1008 Grenzen verletzt. Die Verbindung wird erst nach dem Aufbau
geschlossen (nicht schon im Handshake), damit die App den Code lesen kann.
"""

from __future__ import annotations

import asyncio
import json
import math
import re

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from coach_server import abende, gilden, mitschauen
from coach_server.anmeldung import mitglied_aus
from coach_server.dienste import ApiFehler, Dienste, dienste_von
from coach_server.eingabe import json_begrenzen, kennung_pruefen, text_bereinigen, version_tupel
from coach_server.entscheidungen import stufen
from coach_server.hilfe_daten import offene_fuer_admin
from coach_server.live import Live, Verbindung
from coach_server.uhr import zeit_text
from coach_server.zugriff import gilde_aus_kopf

router = APIRouter()
CODE_MUSTER = re.compile(r"[a-z0-9_]{1,40}")
HASH_MUSTER = re.compile(r"[A-Za-z0-9]{1,64}")
STUFEN = ("gruen", "gelb", "rot", "grau")


class Grenze(Exception):
    """Die App hat eine Regel verletzt; die Verbindung wird mit `code` geschlossen."""

    def __init__(self, code: int = 1008):
        super().__init__(code)
        self.code = code


def _einrichtung_pruefen(nachricht: dict, maximal_kb: int) -> dict | None:
    """Bereinigtes Check-Ergebnis {hash, ampel, punkte} oder None (nur Codes und kleine Werte)."""
    if len(json.dumps(nachricht)) > maximal_kb * 1024:
        return None
    hash_, ampel, punkte = nachricht.get("hash"), nachricht.get("ampel"), nachricht.get("punkte")
    if not isinstance(hash_, str) or not HASH_MUSTER.fullmatch(hash_) or ampel not in STUFEN:
        return None
    if not isinstance(punkte, list) or len(punkte) > 40:
        return None
    sauber = []
    for p in punkte:
        if (
            not isinstance(p, dict)
            or not CODE_MUSTER.fullmatch(str(p.get("code", "")))
            or p.get("stufe") not in STUFEN + ("ok",)
        ):
            return None
        werte = p.get("werte") if isinstance(p.get("werte"), dict) else {}
        kurz = {}
        for k, w in list(werte.items())[:8]:
            schluessel = text_bereinigen(str(k), 30)
            if not schluessel:
                continue
            if isinstance(w, bool) or (isinstance(w, int) and abs(w) <= 2**53):
                kurz[schluessel] = w
            elif isinstance(w, float) and math.isfinite(w):
                kurz[schluessel] = w
            elif isinstance(w, str):
                kurz[schluessel] = text_bereinigen(w, 60)
        punkt = {"code": p["code"], "stufe": p["stufe"], "werte": kurz}
        # Bereich (seit Schritt 15, freiwillig): fester Name wie "healing", nie ein Pfad.
        if CODE_MUSTER.fullmatch(str(p.get("bereich", ""))):
            punkt["bereich"] = p["bereich"]
        sauber.append(punkt)
    return {"hash": hash_, "ampel": ampel, "punkte": sauber}


def _ansicht_pruefen(nachricht: dict) -> dict:
    """Ansichtsfelder mit festen Hoechstlaengen; alles andere faellt weg."""
    boss, guide = nachricht.get("boss_id"), nachricht.get("guide_id")
    return {
        "reiter": text_bereinigen(nachricht.get("reiter"), 30),
        "titel": text_bereinigen(nachricht.get("titel"), 80),
        "boss_id": boss if isinstance(boss, int) and not isinstance(boss, bool) else None,
        "guide_id": text_bereinigen(guide, 40) or None,
    }


def _inhalt_pruefen(inhalt: object, betrieb: dict) -> dict | None:
    """Seiteninhalt fuer den Admin: nur `{seite, daten}` einer Seite aus `spiegel_seiten`, mit
    festen Grenzen, denn der Admin zeichnet daraus eine Seite. Bei `spiegel_nur_ort`-Seiten geht
    nur die Seiten-id weiter, nie Daten.
    """
    if not isinstance(inhalt, dict) or set(inhalt) != {"seite", "daten"}:
        return None
    seite = inhalt["seite"]
    if seite not in betrieb["spiegel_seiten"] or not isinstance(inhalt["daten"], dict):
        return None
    if seite in betrieb["spiegel_nur_ort"]:
        return {"seite": seite, "daten": {}} if inhalt["daten"] == {} else None
    begrenzt = json_begrenzen(inhalt, betrieb["grenzen"]["inhalt"])
    return begrenzt if isinstance(begrenzt, dict) else None


def _hilfe_info(d: Dienste, mitglied_id: int) -> dict | None:
    """Offene Hilfesitzung des Mitglieds fuer `willkommen`; die Anzeige folgt nur diesem Zustand."""
    with d.db.verbinden() as c:
        s = c.execute(
            "SELECT h.id, h.status, h.gestartet_von, h.laeuft_ab, h.grund, a.name AS partner "
            "FROM hilfesitzungen h LEFT JOIN mitglieder a ON a.id = h.admin_id "
            "WHERE h.mitglied_id = ? AND h.status IN ('angefragt', 'aktiv') ORDER BY h.id DESC "
            "LIMIT 1",
            (mitglied_id,),
        ).fetchone()
    return dict(s) if s else None


async def _hallo(d: Dienste, live: Live, v: Verbindung, nachricht: dict) -> None:
    """Erste Nachricht: Geraet und Version, dann Aufnahme und `willkommen`. Dessen Inhalt und Recht
    liest der Server erst unmittelbar vor dem Senden: beendete Sitzung (4401) oder entzogener
    Zugang (4403) bekommt nichts.
    """
    if v.begruesst:
        raise Grenze()  # ein zweites `hallo` truege die Verbindung ein zweites Mal ein
    geraet = kennung_pruefen(nachricht.get("geraet"))
    version = nachricht.get("version")
    if geraet is None or version_tupel(version) is None:
        raise Grenze()
    if v.session_geraet and v.session_geraet != geraet:
        # Das Token gehoert zu einem anderen Geraet: wahrscheinlich kopiert. Neu anmelden lassen.
        raise Grenze(4401)
    v.geraet, v.version, v.begruesst = geraet, version, True
    with d.db.verbinden() as c:
        if stufen(c, v.mitglied_id)["betreiber_anzeige"]:
            c.execute(
                "UPDATE mitglieder SET letzte_version = ? WHERE id = ?", (version, v.mitglied_id)
            )
    await live.verbunden(v)
    jetzt = zeit_text(d.uhr.jetzt())
    with d.db.verbinden() as c:
        sitzung = c.execute(
            "SELECT m.* FROM sitzungen s JOIN mitglieder m ON m.id = s.mitglied_id "
            "WHERE s.token_hash = ? AND s.laeuft_ab > ?",
            (v.token_hash, jetzt),
        ).fetchone()
        if sitzung is None:
            raise Grenze(4401)
        konto = mitglied_aus(d, sitzung, jetzt)
        if not gilden.hat_zugang(d, c, konto):
            raise Grenze(4403)
        wirksam = stufen(c, v.mitglied_id)
        ungelesen = c.execute(
            "SELECT COUNT(*) FROM ticket_nachrichten n JOIN tickets t ON t.id = n.ticket_id "
            "WHERE t.mitglied_id = ? AND n.von = 'team' AND n.gelesen = 0",
            (v.mitglied_id,),
        ).fetchone()[0]
        # Admins sehen offene Anfragen und ihre eigene Sitzung auch nach einer Neuverbindung.
        team = offene_fuer_admin(c, v.mitglied_id) if konto.betreiber else []
        laufende = abende.liste(d, c, konto, v.gilde_id)
        funktionen = mitschauen.funktionen(d, c, konto, v.gilde_id)
    await v.senden(
        {
            "v": 1,
            "typ": "willkommen",
            "server_zeit": jetzt,
            "einrichtung_hash": sitzung["einrichtung_hash"],
            "stufen": wirksam,
            "hilfe": _hilfe_info(d, v.mitglied_id),
            "tickets_ungelesen": ungelesen,
            "hilfe_team": [{k: w for k, w in s.items() if k not in ("v", "typ")} for s in team],
            "abende": laufende,
            "funktionen": funktionen,
        }
    )


async def _ansicht(d: Dienste, live: Live, v: Verbindung, nachricht: dict) -> None:
    """Aktivitaet nur mit Stufe `freiwillig`; Reiter und Inhalt nur in aktiver Hilfesitzung (nur an
    deren Admin)."""
    with d.db.verbinden() as c:
        aktiv = nachricht.get("aktiv") if stufen(c, v.mitglied_id)["freiwillig"] else None
        wechsel = isinstance(aktiv, bool) and aktiv != v.aktiv
        if isinstance(aktiv, bool):
            v.aktiv = aktiv
        # Rolle und Status des Helfers jetzt, nicht beim Beitreten: wer inzwischen herabgestuft oder
        # gesperrt ist, bekommt keine Inhalte mehr.
        sitzung = c.execute(
            "SELECT admin_id FROM hilfesitzungen WHERE mitglied_id = ? AND status = 'aktiv'",
            (v.mitglied_id,),
        ).fetchone()
        helfer = None
        if sitzung is not None and sitzung["admin_id"] is not None:
            zeile = c.execute(
                "SELECT * FROM mitglieder WHERE id = ?", (sitzung["admin_id"],)
            ).fetchone()
            helfer = mitglied_aus(d, zeile, zeit_text(d.uhr.jetzt())) if zeile else None
    darf = helfer is not None and helfer.betreiber and helfer.status == "aktiv"
    if sitzung is None:
        live.ansicht_setzen(v.mitglied_id, None)
    else:
        ansicht = _ansicht_pruefen(nachricht)
        live.ansicht_setzen(v.mitglied_id, ansicht)
        if darf:
            weiter = {"v": 1, "typ": "hilfe_ansicht", "mitglied_id": v.mitglied_id, **ansicht}
            inhalt = _inhalt_pruefen(nachricht.get("inhalt"), d.betrieb)
            if inhalt is not None:
                weiter["inhalt"] = inhalt
            await live.an_mitglied(sitzung["admin_id"], weiter)
    if wechsel:
        await live.mitglied_geaendert(v.mitglied_id)


async def _einrichtung(d: Dienste, live: Live, v: Verbindung, nachricht: dict) -> None:
    """Speichert das Check-Ergebnis, wenn es neu ist (anderer Hash) und Stufe `freiwillig` an ist.
    Das zuletzt gemeldete gilt.
    """
    ergebnis = _einrichtung_pruefen(nachricht, d.betrieb["grenzen"]["einrichtung_kb"])
    if ergebnis is None:
        raise Grenze()
    with d.db.verbinden() as c:
        z = c.execute(
            "SELECT einrichtung_hash FROM mitglieder WHERE id = ?", (v.mitglied_id,)
        ).fetchone()
        # Ohne Einwilligung verwirft der Server das Ergebnis (Gurt fuer alte Apps, die es senden).
        if z is None or not stufen(c, v.mitglied_id)["freiwillig"]:
            return
        if z["einrichtung_hash"] == ergebnis["hash"]:
            return
        c.execute(
            "UPDATE mitglieder SET einrichtung = ?, einrichtung_hash = ?, einrichtung_zeit = ? "
            "WHERE id = ?",
            (json.dumps(ergebnis), ergebnis["hash"], zeit_text(d.uhr.jetzt()), v.mitglied_id),
        )
    await live.mitglied_geaendert(v.mitglied_id)


async def _ereignisse(d: Dienste, v: Verbindung, nachricht: dict) -> None:
    """Ereignisse annehmen; die Quittung kommt nach dem Speichern, bei nichts Gueltigem sofort."""
    grenzen = d.betrieb["grenzen"]
    if not d.begrenzer.erlaubt(
        "ereignisse", str(v.mitglied_id), grenzen["ereignis_nachrichten_je_stunde"], 3600
    ):
        raise Grenze()
    liste = nachricht.get("liste")
    if not isinstance(liste, list) or len(liste) > d.betrieb["grenzen"]["ereignisse_je_nachricht"]:
        raise Grenze()
    bis_nr, verworfen, gepuffert = d.ereignisse.annehmen(v.mitglied_id, v.geraet, liste, v)
    if not gepuffert:
        await v.senden({"v": 1, "typ": "quittung", "bis_nr": bis_nr, "verworfen": verworfen})


TYPEN = ("hallo", "ansicht", "einrichtung", "ereignisse", "abo", "zeigen", "folgen")


async def _verarbeiten(d: Dienste, v: Verbindung, nachricht: dict) -> None:
    """Verteilt eine Nachricht der App nach `typ` (`TYPEN`, Aufzaehlungstest
    `test_ms_live_angriff.py`); unbekannte Typen werden ignoriert."""
    typ, live = nachricht.get("typ"), d.live
    if typ == "hallo":
        await _hallo(d, live, v, nachricht)
    elif not v.begruesst:
        raise Grenze()
    elif typ == "ansicht":
        await _ansicht(d, live, v, nachricht)
    elif typ == "einrichtung":
        await _einrichtung(d, live, v, nachricht)
    elif typ == "ereignisse":
        await _ereignisse(d, v, nachricht)
    elif typ == "abo":
        # Jetzt pruefen, nicht beim Verbinden: wer aus ADMIN_DISCORD_IDS gestrichen ist, bekommt
        # auch auf einer alten Verbindung kein Abo mehr.
        if not live.ist_betreiber(v.mitglied_id):
            raise Grenze()
        v.abo = nachricht.get("an") is True
    elif typ in ("zeigen", "folgen"):
        # Mitschauen (`mitschauen.py`): Form falsch -> 1008, fehlendes Recht -> still verwerfen.
        try:
            await (mitschauen.zeigen if typ == "zeigen" else mitschauen.folgen)(d, v, nachricht)
        except mitschauen.Formfehler as fehler:
            raise Grenze() from fehler


def _begrenzen(d: Dienste, v: Verbindung, text: str) -> None:
    """Pruefen: Groesse je Nachricht und Zahl der Nachrichten je 10 Sekunden."""
    grenzen = d.betrieb["grenzen"]
    if len(text.encode()) > grenzen["nachricht_kb"] * 1024:
        raise Grenze()
    jetzt = d.uhr.jetzt().timestamp()
    while v.zeiten and v.zeiten[0] <= jetzt - 10:
        v.zeiten.popleft()
    if len(v.zeiten) >= grenzen["nachrichten_je_10s"]:
        raise Grenze()
    v.zeiten.append(jetzt)


@router.websocket("/v1/live")
async def live_kanal(ws: WebSocket) -> None:
    """Haelt die Live-Verbindung einer App, bis sie oder der Server sie beendet."""
    d = dienste_von(ws)
    await ws.accept()
    kopf = ws.headers.get("authorization", "")
    token = kopf[7:] if kopf.lower().startswith("bearer ") else None
    mitglied = d.anmeldung.mitglied_zu_token(token, ws.headers.get("x-geraet"))
    if mitglied is None:
        await ws.close(4401)
        return
    with d.db.verbinden() as c:
        zugang = gilden.hat_zugang(d, c, mitglied)
    if not zugang:
        await ws.close(4403)
        return
    version = version_tupel(ws.headers.get("x-client-version"))
    try:
        gilde_id = gilde_aus_kopf(ws)
    except ApiFehler:
        version = None  # unlesbares `X-Gilde`: Protokollfehler wie eine fehlende Version
    if version is None:
        await ws.close(4400)
        return
    if version < (version_tupel(d.konfig.min_version) or (0, 0, 0)):
        await ws.close(4426)
        return
    if gilde_id is not None:
        with d.db.verbinden() as c:
            lesbar = gilden.lesbar(d, c, mitglied, gilde_id)
        if not lesbar:
            # Fremde oder nicht (mehr) freie Gilde: wie fehlender Zugang, die App fragt hello neu.
            await ws.close(4403)
            return
    if not d.begrenzer.erlaubt("ws_aufbau", mitglied.token_hash, 20, 60):
        await ws.close(1008)
        return
    if d.live.anzahl_verbindungen(mitglied.id) >= d.betrieb["grenzen"]["verbindungen_je_mitglied"]:
        await ws.close(1008)  # sonst koennte ein Mitglied den Server mit Verbindungen fuellen
        return
    v = Verbindung(ws, mitglied, ".".join(map(str, version)), gilde_id)
    d.live.vormerken(v)
    try:
        while not v.zu:
            # Ohne `hallo` in der Frist ist die Verbindung nutzlos und hielte nur einen Platz.
            frist = None if v.begruesst else d.betrieb["grenzen"]["hallo_frist_s"]
            try:
                text = await asyncio.wait_for(ws.receive_text(), frist)
            except TimeoutError as fehler:
                raise Grenze() from fehler
            if v.zu:
                break
            _begrenzen(d, v, text)
            try:
                nachricht = json.loads(text)
            except ValueError as fehler:
                raise Grenze() from fehler
            if not isinstance(nachricht, dict) or nachricht.get("v") != 1:
                raise Grenze(4400 if isinstance(nachricht, dict) else 1008)
            await _verarbeiten(d, v, nachricht)
    except Grenze as grenze:
        await d.live.getrennt(v)
        await v.schliessen(grenze.code)
    except WebSocketDisconnect:
        pass
    finally:
        await d.live.getrennt(v)

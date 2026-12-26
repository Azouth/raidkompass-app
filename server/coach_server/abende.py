"""Raid-Abende live: ein Raid-Lead startet einen Abend und legt Plaene je Boss und Modus ab, die die
Guides der Gildenmitglieder zeigen. Der Server haelt das nur, solange der Abend laeuft. Rechte
prueft er bei jeder Anfrage, ein Abend einer anderen Gilde ist 404. Der Plan ist fremde Eingabe
und geht streng durch `lead_plan.pruefen`; `basis` verhindert, dass ein spaeter Sendeauftrag eine
neuere Fassung ueberschreibt.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
from datetime import timedelta
from sqlite3 import Connection, Row
from typing import Annotated

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from coach_server import gilden, mitschauen, rechte, sprache, termine
from coach_server.anmeldung import Mitglied
from coach_server.dienste import ApiFehler, Dienste, dienste_von
from coach_server.eingabe import text_bereinigen
from coach_server.gilden import Gildenzugang, in_gilde
from coach_server.guides import SlugPfad
from coach_server.uhr import zeit_text
from coach_server.zugriff import AbendStarten, IdPfad, InGilde, RaidLeadInGilde
from raidkompass import lead_plan, lead_plan_meldung

router = APIRouter(prefix="/v1/abende")

SALZ_BYTES = 16
KUERZEL_MUSTER = re.compile(r"[0-9a-f]{64}")
MODI = ("normal", "cm", "lcm")
ModusAbfrage = Annotated[str, Query(pattern="^(normal|cm|lcm)$")]
# Dazu kommt der Rahmen `{"modus": ..., "inhalt": ...}` um den Plan.
RAHMEN_BYTES = 512
# Hoechstzahl Meldungen in einer Ablehnung (wie bei der Gruppentaktik).
MELDUNGEN_MAX = 20


class Start(BaseModel):
    """Start eines Abends: Salz dieses Abends und freiwillig bis zu drei Kontokuerzel."""

    model_config = ConfigDict(extra="forbid")

    salz: str = Field(max_length=64)
    # Harte Obergrenze gegen riesige Listen; die eigentliche Grenze steht in `betrieb.json`.
    kuerzel: list[str] = Field(default_factory=list, max_length=32)
    # Raid-Abend aus einem Termin; ohne: ein Abend wie bisher.
    termin_id: int | None = Field(default=None, ge=1, le=2**53)


class Beenden(BaseModel):
    """Freiwilliger Koerper beim Beenden: der Grund (Pflicht fuer den Betreiber, fremder Abend)."""

    model_config = ConfigDict(extra="forbid")

    grund: str = Field(default="", max_length=400)


def _eintrag(z: Row) -> dict:
    """Ein Abend wie in Vertrag 4.2 (ohne Planinhalt)."""
    return {
        "id": z["id"],
        "lead_id": z["lead_id"],
        "lead_name": z["lead_name"],
        "start": z["start"],
        "auto_ende": z["auto_ende"],
        "plan_version": z["plan_version"],
        "salz": z["salz"],
        "kuerzel": json.loads(z["kuerzel"]),
        "termin_id": z["termin_id"],
        "termin_titel": z["termin_titel"],
        "ich_dabei": bool(z["ich_dabei"]),
    }


# `:ich` ist die Discord-ID des Betrachters ("" ohne): `ich_dabei` nur fuer seine eigene Zeile.
_ABEND = (
    "SELECT a.id, a.lead_id, m.name AS lead_name, a.start, a.auto_ende, a.plan_version, "
    "a.salz, a.kuerzel, t.id AS termin_id, t.titel AS termin_titel, EXISTS (SELECT 1 FROM "
    "termin_anmeldungen ta WHERE ta.gilde_id = a.gilde_id AND ta.termin_id = t.id "
    "AND ta.discord_id = :ich AND ta.status = 'dabei') AS ich_dabei "
    "FROM abende a JOIN mitglieder m ON m.id = a.lead_id "
    "LEFT JOIN termine t ON t.gilde_id = a.gilde_id AND t.abend_id = a.id "
    "WHERE a.gilde_id = :gilde_id"
)


def liste(d: Dienste, c: Connection, ich: Mitglied, gewuenscht: int | None) -> list[dict]:
    """Laufende Abende der Gilde `gewuenscht` (ohne Angabe die Standardgilde), aelteste Nummer
    zuerst; leer, wenn `ich` dort jetzt nichts sehen darf (dieselbe Pruefung wie REST)."""
    try:
        gilde_id = gilden.zugang(d, c, ich, gewuenscht, "mitglied").gilde_id
    except ApiFehler:
        return []
    return [
        _eintrag(z) for z in in_gilde(c, _ABEND + " ORDER BY a.id", gilde_id, ich=ich.discord_id)
    ]


def _abend(c: Connection, abend_id: int, gilde_id: int, ich: str = "") -> dict:
    """Der Abend in der Gilde der Anfrage; 404 `unbekannt`, wenn er beendet, nie gewesen oder in
    einer anderen Gilde ist (fremde Abende verraten nicht einmal ihr Dasein)."""
    z = in_gilde(c, _ABEND + " AND a.id = :abend", gilde_id, abend=abend_id, ich=ich).fetchone()
    if z is None:
        raise ApiFehler(404, "unbekannt")
    return _eintrag(z)


def stand(d: Dienste, c: Connection, ich: Mitglied, gewuenscht: int | None) -> dict:
    """Die Liste mit Serverzeit: Inhalt des Push `abend` und von `willkommen` (Vertrag 4.2), mit
    den Abenden der Gilde der Verbindung, die `ich` jetzt sehen darf."""
    return {"server_zeit": zeit_text(d.uhr.jetzt()), "abende": liste(d, c, ich, gewuenscht)}


async def melden(d: Dienste) -> None:
    """Push `abend`: jede Verbindung bekommt den Stand ihrer Gilde, den sie jetzt sehen darf.
    Danach vergisst Mitschauen beendete Abende (ihre Folgenden bekommen `stand: null`)."""
    await d.live.an_jeden(lambda c, ich, g: {"v": 1, "typ": "abend", **stand(d, c, ich, g)})
    await mitschauen.aufraeumen(d)


async def _nach_ende(d: Dienste) -> None:
    """Nach dem Ende von Abenden: Push `abend`, dann ihre Termine auf `vorbei`."""
    await melden(d)
    await termine.abende_beendet(d)


async def beenden_fuer(d: Dienste, lead_id: int, gilde_id: int | None = None) -> None:
    """Beendet die Abende eines Leads (alle oder nur in einer Gilde) und meldet es."""
    with d.db.verbinden() as c:
        if gilde_id is None:
            weg = c.execute("DELETE FROM abende WHERE lead_id = ?", (lead_id,)).rowcount
        else:
            weg = in_gilde(
                c,
                "DELETE FROM abende WHERE gilde_id = :gilde_id AND lead_id = :lead",
                gilde_id,
                lead=lead_id,
            ).rowcount
    if weg:
        await _nach_ende(d)


async def auto_beenden(d: Dienste) -> int:
    """Beendet Abende nach ihrer Frist (jede Minute, beim Serverstart); gibt ihre Zahl zurueck."""
    with d.db.verbinden() as c:
        weg = c.execute(
            "DELETE FROM abende WHERE auto_ende <= ?", (zeit_text(d.uhr.jetzt()),)
        ).rowcount
    if weg:
        await _nach_ende(d)
    return weg


def _salz_pruefen(salz: str) -> None:
    """Genau 16 Byte in kanonischem Base64; sonst 422."""
    try:
        roh = base64.b64decode(salz, validate=True)
    except (binascii.Error, ValueError) as fehler:
        raise ApiFehler(422, "ungueltig") from fehler
    if len(roh) != SALZ_BYTES or base64.b64encode(roh).decode() != salz:
        raise ApiFehler(422, "ungueltig")


def _kuerzel_pruefen(kuerzel: list[str], maximal: int) -> list[str]:
    """Nur 64 Hexzeichen (Kleinbuchstaben), hoechstens `maximal`, ohne Doppelte."""
    if len(kuerzel) > maximal or any(not KUERZEL_MUSTER.fullmatch(k) for k in kuerzel):
        raise ApiFehler(422, "ungueltig")
    return list(dict.fromkeys(kuerzel))


@router.post("", status_code=201)
async def starten(request: Request, daten: Start, zugang: AbendStarten) -> dict:
    """Startet den Abend des Leads in seiner Gilde; hat er dort schon einen, kommt 409
    `laeuft_schon`. Mit `termin_id` laeuft der Termin dann und die Anmeldung ist zu.
    """
    d = dienste_von(request)
    cfg = d.betrieb["abend"]
    if not d.begrenzer.erlaubt("abend_start", str(zugang.id), cfg["start_je_stunde"], 3600):
        raise ApiFehler(429, "zu_viele_anfragen")
    _salz_pruefen(daten.salz)
    kuerzel = _kuerzel_pruefen(daten.kuerzel, cfg["kuerzel_max"])
    jetzt = d.uhr.jetzt()
    ich = zugang.mitglied.discord_id
    version = None
    with d.db.verbinden() as c:
        termin = None
        if daten.termin_id is not None:
            termin = termine.abend_pruefen(d, c, zugang, daten.termin_id)
        laufende = in_gilde(
            c,
            _ABEND + " AND a.lead_id = :lead ORDER BY a.id",
            zugang.gilde_id,
            lead=zugang.id,
            ich=ich,
        ).fetchall()
        if len(laufende) >= cfg["abende_je_lead"]:
            raise ApiFehler(409, "laeuft_schon", {"abend": _eintrag(laufende[0])})
        nummer = in_gilde(
            c,
            "INSERT INTO abende (gilde_id, lead_id, start, auto_ende, salz, kuerzel) "
            "VALUES (:gilde_id, :lead, :start, :ende, :salz, :kuerzel)",
            zugang.gilde_id,
            lead=zugang.id,
            start=zeit_text(jetzt),
            ende=zeit_text(jetzt + timedelta(hours=cfg["auto_ende_h"])),
            salz=daten.salz,
            kuerzel=json.dumps(kuerzel),
        ).lastrowid
        if termin is not None:
            version = termine.abend_verknuepfen(d, c, termin, nummer, zugang.id)
        abend = _abend(c, nummer, zugang.gilde_id, ich)
    await melden(d)
    if termin is not None:
        await termine.geaendert(d, zugang.gilde_id, termin["id"], version)
    return {"abend": abend}


@router.get("")
async def lesen(request: Request, zugang: InGilde) -> dict:
    """Die laufenden Abende der Gilde der Anfrage; die Antwort auf einen verpassten Push."""
    d = dienste_von(request)
    with d.db.verbinden() as c:
        abende = [
            _eintrag(z)
            for z in in_gilde(
                c, _ABEND + " ORDER BY a.id", zugang.gilde_id, ich=zugang.mitglied.discord_id
            )
        ]
    return {"server_zeit": zeit_text(d.uhr.jetzt()), "abende": abende}


@router.post("/{abend_id}/beenden")
async def beenden(
    request: Request, abend_id: IdPfad, zugang: InGilde, anfrage: Beenden | None = None
) -> dict:
    """Beendet den Abend und loescht seine Plaene: sein Lead, sonst nur der Betreiber, und der nur
    mit Grund (sonst 403), der als `admin:abend_beendet` in der Zeitleiste des Leads steht.
    """
    d = dienste_von(request)
    grund = text_bereinigen(anfrage.grund if anfrage else "", 200)
    with d.db.verbinden() as c:
        lead_id = _abend(c, abend_id, zugang.gilde_id)["lead_id"]
        fremd = lead_id != zugang.id
        if fremd and not (zugang.mitglied.betreiber and grund):
            raise ApiFehler(403, "nicht_dein_abend")
        in_gilde(
            c,
            "DELETE FROM abende WHERE gilde_id = :gilde_id AND id = :abend",
            zugang.gilde_id,
            abend=abend_id,
        )
    if fremd:
        await d.ereignisse.server_ereignis(
            lead_id,
            "admin:abend_beendet",
            {"gilde_id": zugang.gilde_id, "grund": grund, "admin_id": zugang.id},
        )
    await _nach_ende(d)
    return {"ok": True}


async def _koerper_lesen(request: Request, maximal: int) -> object:
    """Liest den JSON-Koerper hoechstens `maximal` Byte weit; mehr ist 413, Unlesbares 422. Gezaehlt
    wird beim Lesen, damit ein riesiger Koerper nie ganz im Speicher landet.
    """
    laenge = request.headers.get("content-length", "")
    if laenge.isdigit() and int(laenge) > maximal:
        raise ApiFehler(413, "zu_gross")
    teile: list[bytes] = []
    gelesen = 0
    async for teil in request.stream():
        gelesen += len(teil)
        if gelesen > maximal:
            raise ApiFehler(413, "zu_gross")
        teile.append(teil)
    try:
        return lead_plan.json_lesen(b"".join(teile))
    except (ValueError, RecursionError) as fehler:  # Tiefe Verschachtelung wirft RecursionError
        raise ApiFehler(422, "ungueltig") from fehler


def _lead_des_abends(c: Connection, abend_id: int, zugang: Gildenzugang) -> None:
    """404, wenn es den Abend in der Gilde der Anfrage nicht gibt; 403, wenn er einem anderen
    Lead gehoert (auch dem Betreiber)."""
    if _abend(c, abend_id, zugang.gilde_id)["lead_id"] != zugang.id:
        raise ApiFehler(403, "nicht_dein_abend")


def _schreibzugang(d: Dienste, c: Connection, abend_id: int, ich: Gildenzugang) -> Gildenzugang:
    """Zugang erneut im Schreibblock, weil sich zwischen Routenpruefung und Schreiben (Koerper
    lesen) Konto, Rolle oder Gilde aendern koennen; dazu: der Abend gehoert diesem Lead. Gibt den
    frischen Zugang zurueck, sonst `ApiFehler`.
    """
    konto = d.live.konto_jetzt(c, ich.id)
    if konto is None or konto.status != "aktiv":
        raise ApiFehler(403, "gesperrt")
    jetzt = gilden.zugang(d, c, konto, ich.gilde_id, "raidlead")
    if jetzt.rolle == "betreiber":
        raise ApiFehler(403, "rolle_fehlt")
    _lead_des_abends(c, abend_id, jetzt)
    return jetzt


def _plan_rate(d: Dienste, ich: Gildenzugang) -> None:
    """Planaenderungen je Lead und Minute begrenzen."""
    if not d.begrenzer.erlaubt("abend_plan", str(ich.id), d.betrieb["abend"]["plan_je_min"], 60):
        raise ApiFehler(429, "zu_viele_anfragen")


def ist_verwalter(c: Connection, mitglied_id: int | None, gilde_id: int) -> bool:
    """Ob das Konto jetzt Verwalter dieser Gilde ist (Meldungen ueber seine Notizen sieht nur der
    Betreiber).
    """
    if mitglied_id is None:
        return False
    z = c.execute(
        "SELECT rolle FROM mitgliedschaften WHERE gilde_id = ? AND mitglied_id = ?",
        (gilde_id, mitglied_id),
    ).fetchone()
    return z is not None and z["rolle"] == "verwalter"


def _basis_pruefen(wert: object) -> int | None:
    """`basis` (Planversion, die die App zuletzt kannte) oder None ohne Feld; sonst 422."""
    if wert is None:
        return None
    if isinstance(wert, bool) or not isinstance(wert, int) or not 0 <= wert <= 2**53:
        raise ApiFehler(422, "ungueltig")
    return wert


def _version_pruefen(c: Connection, abend_id: int, gilde_id: int, basis: int | None) -> int:
    """Aktuelle Planversion; 409 `veraltet` mit ihr, wenn `basis` gesetzt ist und abweicht."""
    aktuell = _abend(c, abend_id, gilde_id)["plan_version"]
    if basis is not None and basis != aktuell:
        raise ApiFehler(409, "veraltet", {"plan_version": aktuell})
    return aktuell


def _gespeichert(c: Connection, gilde_id: int, abend_id: int, slug: str, modus: str) -> dict | None:
    """Der gespeicherte Plan fuer Boss und Modus (kompakte Form) oder None."""
    z = in_gilde(
        c,
        "SELECT inhalt FROM abend_plaene WHERE abend_id IN "
        "(SELECT id FROM abende WHERE gilde_id = :gilde_id AND id = :abend) "
        "AND slug = :slug AND modus = :modus",
        gilde_id,
        abend=abend_id,
        slug=slug,
        modus=modus,
    ).fetchone()
    return None if z is None else json.loads(z["inhalt"])


def _bestaetigt(c: Connection, abend_id: int, mitglied_id: int) -> int | None:
    """Textversion der Warnung, die der Lead fuer diesen Abend bestaetigt hat, oder None."""
    z = c.execute(
        "SELECT text_version FROM plan_bestaetigungen WHERE abend_id = ? AND mitglied_id = ?",
        (abend_id, mitglied_id),
    ).fetchone()
    return None if z is None else z["text_version"]


def _bestaetigung_pruefen(wert: object) -> int | None:
    """`bestaetigt: {"text": n}` (Textversion der Warnung vor dem Senden) oder None; sonst 422."""
    if wert is None:
        return None
    version = wert.get("text") if isinstance(wert, dict) and set(wert) == {"text"} else None
    if not isinstance(version, int) or isinstance(version, bool) or not 1 <= version <= 1000:
        raise ApiFehler(422, "ungueltig")
    return version


def _senden_pruefen(
    d: Dienste,
    c: Connection,
    abend_id: int,
    ich: Gildenzugang,
    version: int | None,
    plan: dict,
    mindestens: int,
) -> bool:
    """Regeln beim Senden, im selben DB-Block wie das Schreiben: Recht nicht pausiert (403),
    Bestaetigung vorhanden (422), kein entfernter Text oder Strich unveraendert neu (422). Gibt
    zurueck, ob die Bestaetigung neu einzutragen ist.
    """
    jetzt = zeit_text(d.uhr.jetzt())
    rechte.pruefen(c, ich.id, ich.gilde_id, "notizen_senden", jetzt)
    schon = _bestaetigt(c, abend_id, ich.id)
    gilt = schon is not None and schon >= mindestens
    if not gilt and (version is None or version < mindestens):
        raise ApiFehler(422, "bestaetigung_fehlt")
    gesperrt = {
        z["text_hash"]
        for z in c.execute("SELECT text_hash FROM plan_entfernt WHERE abend_id = ?", (abend_id,))
    }
    # Leere Beschriftungen haben keinen Fingerabdruck, den jemand gemeldet haben koennte.
    treffer = [
        e["id"]
        for art, e in lead_plan.eintraege(plan)
        if (art != "marker" or e["text"]) and lead_plan_meldung.fingerabdruck(art, e) in gesperrt
    ]
    if treffer:
        raise ApiFehler(422, "entfernt", {"eintraege": treffer[:MELDUNGEN_MAX]})
    return not gilt


@router.put("/{abend_id}/plan/{slug}")
async def plan_setzen(
    request: Request, abend_id: IdPfad, slug: SlugPfad, ich: RaidLeadInGilde
) -> dict:
    """Sendet den Plan fuer Boss und Modus an die Gruppe (ersetzt den alten), nur der Lead. Erstes
    Senden braucht die Bestaetigung der Warnung "Alle in deiner Gilde lesen mit"; Zeichnungen und
    Szenen-Marker Fassung 5 der Gilden-Vereinbarung.
    """
    d = dienste_von(request)
    cfg = d.betrieb["abend"]
    with d.db.verbinden() as c:
        _lead_des_abends(c, abend_id, ich)
    _plan_rate(d, ich)
    maximal = lead_plan.regeln()["inhalt_max_kb"] * 1024 + RAHMEN_BYTES
    daten = await _koerper_lesen(request, maximal)
    if (
        not isinstance(daten, dict)
        or not {"modus", "inhalt"} <= set(daten) <= {"modus", "inhalt", "bestaetigt", "basis"}
        or daten["modus"] not in MODI
    ):
        raise ApiFehler(422, "ungueltig")
    version = _bestaetigung_pruefen(daten.get("bestaetigt"))
    basis = _basis_pruefen(daten.get("basis"))
    if "basis" in daten and basis is None:
        raise ApiFehler(422, "ungueltig")
    plan, meldungen = lead_plan.pruefen(daten["inhalt"], streng=True)
    if meldungen:
        raise ApiFehler(422, "ungueltig", {"meldungen": meldungen[:MELDUNGEN_MAX]})
    if basis is None and lead_plan.hat_s3(plan):
        raise ApiFehler(422, "ungueltig", {"meldungen": ["basis"]})
    neu = lead_plan.kompakt(plan)
    mindestens = d.betrieb["notizen"]["text_mindestens"]
    with d.db.verbinden() as c:
        ich = _schreibzugang(d, c, abend_id, ich)
        # Zeichnungen und Szenen-Marker erst ab Fassung 5 der Gilden-Vereinbarung
        if lead_plan.hat_s3(plan) and not gilden.s3_erlaubt(d, c, ich.gilde_id):
            raise ApiFehler(403, "vereinbarung_s3")
        if lead_plan.hat_s3(plan) and gilden.s3_alter_fehlt(d, c, ich.mitglied):
            raise ApiFehler(403, "alter_fehlt")
        aktuell = _version_pruefen(c, abend_id, ich.gilde_id, basis)
        alt = _gespeichert(c, ich.gilde_id, abend_id, slug, daten["modus"])
        if basis is None and alt is not None and lead_plan.hat_s3(alt):
            raise ApiFehler(409, "plan_neuer")
        neu_bestaetigt = _senden_pruefen(d, c, abend_id, ich, version, plan, mindestens)
        if neu_bestaetigt:
            # UNIQUE (abend_id, mitglied_id): eine aeltere Textversion wird ersetzt.
            c.execute(
                "INSERT INTO plan_bestaetigungen (gilde_id, mitglied_id, abend_id, text_version, "
                "sprache, zeit) VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (abend_id, mitglied_id) "
                "DO UPDATE SET text_version = excluded.text_version, sprache = excluded.sprache, "
                "zeit = excluded.zeit",
                (
                    ich.gilde_id,
                    ich.id,
                    abend_id,
                    version,
                    sprache.nachweis(request, d.betrieb),
                    zeit_text(d.uhr.jetzt()),
                ),
            )
        vorhanden, belegt = in_gilde(
            c,
            "SELECT COUNT(*), COALESCE(SUM(LENGTH(CAST(inhalt AS BLOB))), 0) FROM abend_plaene "
            "WHERE abend_id IN (SELECT id FROM abende WHERE gilde_id = :gilde_id AND id = :abend) "
            "AND NOT (slug = :slug AND modus = :modus)",
            ich.gilde_id,
            abend=abend_id,
            slug=slug,
            modus=daten["modus"],
        ).fetchone()
        if vorhanden >= cfg["plaene_max"]:
            raise ApiFehler(422, "ungueltig", {"meldungen": ["plaene_max"]})
        if belegt + lead_plan.groesse(plan) > cfg["plaene_gesamt_kb"] * 1024:
            raise ApiFehler(422, "abend_voll")
        geaendert = alt != neu
        if geaendert:
            _plan_speichern(c, d, ich.gilde_id, abend_id, slug, daten["modus"], neu)
            aktuell = version_erhoehen(c, ich.gilde_id, abend_id)
    if neu_bestaetigt:
        await d.ereignisse.server_ereignis(
            ich.id,
            "plan:bestaetigt",
            {"abend_id": abend_id, "gilde_id": ich.gilde_id, "text_version": version},
        )
    if geaendert:
        await melden(d)
    return {"plan_version": aktuell}


def _plan_speichern(
    c: Connection, d: Dienste, gilde_id: int, abend_id: int, slug: str, modus: str, plan: dict
) -> None:
    """Schreibt den kompakten Plan ohne Leerzeichen: so ist `length(inhalt)` genau `groesse`."""
    in_gilde(
        c,
        "INSERT INTO abend_plaene (abend_id, slug, modus, inhalt, zeit) "
        "SELECT id, :slug, :modus, :inhalt, :zeit FROM abende "
        "WHERE gilde_id = :gilde_id AND id = :abend "
        "ON CONFLICT (abend_id, slug, modus) DO UPDATE SET inhalt = excluded.inhalt, "
        "zeit = excluded.zeit",
        gilde_id,
        abend=abend_id,
        slug=slug,
        modus=modus,
        inhalt=lead_plan.json_text(plan),
        zeit=zeit_text(d.uhr.jetzt()),
    )


def version_erhoehen(c: Connection, gilde_id: int, abend_id: int) -> int:
    """Zaehlt die Planversion des Abends hoch und gibt die neue zurueck."""
    in_gilde(
        c,
        "UPDATE abende SET plan_version = plan_version + 1 "
        "WHERE gilde_id = :gilde_id AND id = :abend",
        gilde_id,
        abend=abend_id,
    )
    return in_gilde(
        c,
        "SELECT plan_version FROM abende WHERE gilde_id = :gilde_id AND id = :abend",
        gilde_id,
        abend=abend_id,
    ).fetchone()[0]


@router.delete("/{abend_id}/plan/{slug}")
async def plan_loeschen(
    request: Request,
    abend_id: IdPfad,
    slug: SlugPfad,
    modus: ModusAbfrage,
    ich: RaidLeadInGilde,
    basis: Annotated[int | None, Query(ge=0, le=2**53)] = None,
) -> dict:
    """Nimmt den Plan fuer Boss und Modus weg; nur der Lead des Abends, Zugang frisch geprueft. Mit
    `basis` wie beim Senden: 409 `veraltet` bei geaenderter Planversion; Plaene mit Zeichnungen
    oder Szenen-Markern nur mit `basis`.
    """
    d = dienste_von(request)
    _plan_rate(d, ich)
    with d.db.verbinden() as c:
        ich = _schreibzugang(d, c, abend_id, ich)
        _version_pruefen(c, abend_id, ich.gilde_id, basis)
        alt = _gespeichert(c, ich.gilde_id, abend_id, slug, modus)
        if basis is None and alt is not None and lead_plan.hat_s3(alt):
            raise ApiFehler(409, "plan_neuer")
        in_gilde(
            c,
            "DELETE FROM abend_plaene WHERE abend_id IN "
            "(SELECT id FROM abende WHERE gilde_id = :gilde_id AND id = :abend) "
            "AND slug = :slug AND modus = :modus",
            ich.gilde_id,
            abend=abend_id,
            slug=slug,
            modus=modus,
        )
        version = version_erhoehen(c, ich.gilde_id, abend_id)
    await melden(d)
    return {"plan_version": version}


@router.get("/{abend_id}/plan")
async def plan_lesen(request: Request, abend_id: IdPfad, zugang: InGilde) -> dict:
    """Alle Plaene des Abends mit ihrer Version: {plan_version, plaene: {slug: {modus: Plan}}}. Nur
    der Lead bekommt zusaetzlich `entfernt` (mit Grund, nie der Name eines Meldenden) und
    `bestaetigt`; andere `meldung_nur_betreiber`.
    """
    gilde_id = zugang.gilde_id
    lead_zusatz: dict = {}
    with dienste_von(request).db.verbinden() as c:
        abend = _abend(c, abend_id, gilde_id)
        if abend["lead_id"] == zugang.id:
            entfernt = c.execute(
                "SELECT slug, modus, art, eintrag_id, grund, von, zeit, text_hash "
                "FROM plan_entfernt WHERE abend_id = ? ORDER BY zeit",
                (abend_id,),
            ).fetchall()
            # Wie beim Senden mit `basis`: erst die aktuelle Warnung zaehlt.
            bestaetigt = _bestaetigt(c, abend_id, zugang.id)
            mindestens = dienste_von(request).betrieb["notizen"]["text_mindestens"]
            lead_zusatz = {
                "entfernt": [dict(z) for z in entfernt],
                "bestaetigt": bestaetigt is not None and bestaetigt >= mindestens,
            }
        else:
            lead_zusatz = {"meldung_nur_betreiber": ist_verwalter(c, abend["lead_id"], gilde_id)}
        zeilen = in_gilde(
            c,
            "SELECT slug, modus, inhalt FROM abend_plaene WHERE abend_id IN "
            "(SELECT id FROM abende WHERE gilde_id = :gilde_id AND id = :abend) "
            "ORDER BY slug, modus",
            gilde_id,
            abend=abend_id,
        ).fetchall()
    plaene: dict[str, dict] = {}
    for z in zeilen:
        plaene.setdefault(z["slug"], {})[z["modus"]] = json.loads(z["inhalt"])
    return {"plan_version": abend["plan_version"], "plaene": plaene, **lead_zusatz}

"""Gruppe schaut mit: der Lead zeigt seiner Gruppe live, welchen Guide er offen hat.

Hinaus gehen nur Kennungen (Boss, Modus, Schritt, Mechanik) und ob der Guide offen ist, nie
Rolle, Seiteninhalt oder Notizen. Alles lebt nur im Speicher. Die Mechanik-Felder gibt es nur in
Gilden mit S3. Rechte und Gilde werden beim Versand je Verbindung erneut geprueft.
"""

from __future__ import annotations

import re
from sqlite3 import Connection
from typing import TYPE_CHECKING

from coach_server import gilden, rechte
from coach_server.anmeldung import Mitglied
from coach_server.dienste import ApiFehler, Dienste
from coach_server.gilden import in_gilde
from coach_server.uhr import zeit_text
from raidkompass import lead_plan

if TYPE_CHECKING:
    from coach_server.live import Verbindung

ZAHL_MAX = 2**53
# Was dieser Server ueber die Grundform hinaus kann; steht in jedem `willkommen`.
FUNKTIONEN = ("mitschauen_mechanik",)
GRUNDFELDER = {"v", "typ", "abend", "an", "offen", "slug", "modus", "schritt"}
MECHANIK_FELDER = lead_plan.MECHANIK_FELDER
_ABEND = "SELECT id, gilde_id, lead_id FROM abende WHERE gilde_id = :gilde_id AND id = :abend"


class Formfehler(Exception):
    """Die Nachricht hat nicht die erlaubte Form (der Live-Kanal schliesst mit 1008)."""


def _ganzzahl(wert: object) -> bool:
    return isinstance(wert, int) and not isinstance(wert, bool) and 1 <= wert <= ZAHL_MAX


def zeigen_pruefen(nachricht: dict) -> dict:
    """Form von `zeigen`: genau die erlaubten Felder je Fall, sonst `Formfehler`."""
    regeln = lead_plan.regeln()
    abend, an = nachricht.get("abend"), nachricht.get("an")
    if not _ganzzahl(abend) or not isinstance(an, bool):
        raise Formfehler
    if not an:
        if set(nachricht) != {"v", "typ", "abend", "an"}:
            raise Formfehler
        return {"abend": abend, "an": False}
    offen = nachricht.get("offen")
    if not isinstance(offen, bool):
        raise Formfehler
    if not offen:
        if set(nachricht) != {"v", "typ", "abend", "an", "offen"}:
            raise Formfehler
        return {"abend": abend, "an": True, "offen": False}
    if not GRUNDFELDER <= set(nachricht) <= GRUNDFELDER | set(MECHANIK_FELDER):
        raise Formfehler
    slug, modus, schritt = nachricht["slug"], nachricht["modus"], nachricht["schritt"]
    if not lead_plan.slug_gueltig(slug) or not lead_plan.modus_gueltig(modus):
        raise Formfehler
    if schritt is not None and (
        not isinstance(schritt, str) or re.fullmatch(regeln["id_muster"], schritt) is None
    ):
        raise Formfehler
    form = {"abend": abend, "an": True, "offen": True, "slug": slug, "modus": modus}
    return {**form, "schritt": schritt, **_mechanik_pruefen(nachricht)}


def _mechanik_pruefen(nachricht: dict) -> dict:
    """Mechanik, Variante und Szenenschritt (`lead_plan.mechanik_pruefen` wie in der App). Ohne
    Mechanik fehlen die Felder ganz: ein Feld mit null waere hier eine falsche Form.
    """
    werte = lead_plan.mechanik_pruefen(nachricht)
    if werte is None or (not werte and any(k in nachricht for k in MECHANIK_FELDER)):
        raise Formfehler
    return werte


def folgen_pruefen(nachricht: dict) -> int | None:
    """Form von `folgen`: Abend-Nummer oder null, keine weiteren Felder."""
    abend = nachricht.get("abend", 0)
    if set(nachricht) != {"v", "typ", "abend"} or not (abend is None or _ganzzahl(abend)):
        raise Formfehler
    return abend


def _gilde_der_verbindung(v: Verbindung) -> int | None:
    """Gilde aus `X-Gilde` an der Verbindung; ohne Angabe None."""
    return getattr(v, "gilde_id", None)


def funktionen(d: Dienste, c: Connection, konto: Mitglied, gewuenscht: int | None) -> list[str]:
    """`willkommen.funktionen` der Verbindung: die Mechanik-Felder nur, wenn ihre Gilde (`X-Gilde`,
    sonst die Standardgilde) S3 hat.
    """
    try:
        gilde_id = gilden.zugang(d, c, konto, gewuenscht, "mitglied").gilde_id
    except ApiFehler:
        return []
    return list(FUNKTIONEN) if gilden.s3_erlaubt(d, c, gilde_id) else []


def _abend_lesbar(d: Dienste, c: Connection, v: Verbindung, abend_id: int) -> dict | None:
    """Der Abend, wenn er in einer Gilde liegt, deren Daten das Konto jetzt lesen darf; sonst None.
    `s3`: ob die Gilde S3 hat. Nur innerhalb eines DB-Blocks rufen.
    """
    konto = d.live.konto_jetzt(c, v.mitglied_id)
    if konto is None or konto.status != "aktiv":
        return None
    gewuenscht = _gilde_der_verbindung(v)
    for z in gilden.freie(d, c, v.mitglied_id):
        if gewuenscht is not None and z["gilde_id"] != gewuenscht:
            continue
        abend = in_gilde(c, _ABEND, z["gilde_id"], abend=abend_id).fetchone()
        if abend is not None and gilden.lesbar(d, c, konto, z["gilde_id"]):
            return {
                "id": abend["id"],
                "gilde_id": abend["gilde_id"],
                "lead_id": abend["lead_id"],
                "rolle": z["rolle"],
                "s3": gilden.s3_erlaubt(d, c, z["gilde_id"]),
            }
    return None


def _stand(gezeigt: dict | None, s3: bool = True) -> dict | None:
    """Was Folgende ueber den gezeigten Guide erfahren (ohne Lead, Gilde, Rolle, Plan); die
    Mechanik-Felder nur mit `s3`.
    """
    if gezeigt is None or gezeigt.get("slug") is None:
        return None
    felder = ("slug", "modus", "schritt", "offen", "seit", "bis")
    # Ohne Mechanik bleibt der Stand, wie aeltere Apps ihn kennen.
    if s3 and gezeigt.get("eintrag") is not None:
        felder += MECHANIK_FELDER
    return {k: gezeigt[k] for k in felder}


def _nachricht(d: Dienste, abend_id: int, stand: dict | None) -> dict:
    return {
        "v": 1,
        "typ": "gezeigt",
        "abend": abend_id,
        "server_zeit": zeit_text(d.uhr.jetzt()),
        "stand": stand,
    }


async def an_folgende(d: Dienste, abend_id: int, gezeigt: dict | None) -> None:
    """`gezeigt` an alle Verbindungen, die diesem Abend folgen; Recht je Verbindung beim Versand
    (Konto aktiv, Gilde des Abends lesbar, Abend noch da), die Mechanik-Felder nur, wenn die
    Gilde jetzt S3 hat. Der Lead selbst bekommt nichts.
    """
    lead_id = (d.live.gezeigt.get(abend_id) or {}).get("lead_id")
    # Stand dieses Aufrufs, auch fuer Verbindungen, die erst spaeter an die Reihe kommen.
    gezeigt = dict(gezeigt) if gezeigt else None

    def bauen(c: Connection, v: Verbindung) -> dict | None:
        abend = _abend_lesbar(d, c, v, abend_id)
        if abend is None:
            return None
        return _nachricht(d, abend_id, _stand(gezeigt, abend["s3"]))

    await d.live.je_verbindung(
        bauen, nur=lambda v: v.folgt == abend_id and v.mitglied_id != lead_id
    )


def _folgende(d: Dienste, abend_id: int, lead_id: int) -> int:
    """Zahl der Konten (nicht Verbindungen), die dem Abend gerade folgen, ohne den Lead."""
    return len(
        {
            v.mitglied_id
            for v in d.live.alle_verbindungen()
            if v.folgt == abend_id and v.mitglied_id != lead_id
        }
    )


async def folgende_melden(d: Dienste, abend_id: int, sofort: bool = False) -> None:
    """Meldet dem Lead die Zahl der Folgenden, wenn sie sich geaendert hat und die letzte Meldung
    mindestens `folgende_alle_s` her ist (sonst holt der Takt es nach). Nur die Zahl.
    """
    gezeigt = d.live.gezeigt.get(abend_id)
    if gezeigt is None:
        return
    jetzt = d.uhr.jetzt().timestamp()
    zahl = _folgende(d, abend_id, gezeigt["lead_id"])
    alt, wann = d.live.folgende_gemeldet.get(abend_id, (None, 0.0))
    abstand = d.betrieb["mitschauen"]["folgende_alle_s"]
    if zahl == alt and not sofort:
        return
    if not sofort and jetzt - wann < abstand:
        return
    d.live.folgende_gemeldet[abend_id] = (zahl, jetzt)
    nachricht = {"v": 1, "typ": "gezeigt", "abend": abend_id, "folgende": zahl}
    await d.live.an_mitglied(gezeigt["lead_id"], nachricht)


async def zeigen(d: Dienste, v: Verbindung, nachricht: dict) -> None:
    """Nimmt `zeigen` des Leads an, wenn er jetzt Lead dieses Abends ist; sonst still verwerfen."""
    form = zeigen_pruefen(nachricht)  # Formfehler -> 1008 im Live-Kanal
    abend_id = form["abend"]
    jetzt = d.uhr.jetzt()
    with d.db.verbinden() as c:
        abend = _abend_lesbar(d, c, v, abend_id)
        erlaubt = (
            abend is not None
            and abend["lead_id"] == v.mitglied_id
            and gilden.RANG[abend["rolle"]] >= gilden.RANG["raidlead"]
            and rechte.darf(c, v.mitglied_id, abend["gilde_id"], "mitschauen", zeit_text(jetzt))
        )
    if not erlaubt:
        d.live.zaehler["zeigen_abgelehnt"] = d.live.zaehler.get("zeigen_abgelehnt", 0) + 1
        return
    if not abend["s3"]:  # Ohne S3 uebernimmt der Server keine Mechanik.
        form = {k: w for k, w in form.items() if k not in MECHANIK_FELDER}
    alt = d.live.gezeigt.get(abend_id)
    if not form["an"]:
        d.live.gezeigt.pop(abend_id, None)
        d.live.folgende_gemeldet.pop(abend_id, None)
        if alt:
            await an_folgende(d, abend_id, None)
        return
    neu = dict(alt) if alt else {"slug": None, "modus": None, "schritt": None, "seit": None}
    neu.update(gilde_id=abend["gilde_id"], lead_id=v.mitglied_id, offen=form["offen"], bis=None)
    if form["offen"]:
        ort = (form["slug"], form["modus"], form["schritt"])
        if ort != (neu["slug"], neu["modus"], neu["schritt"]) or not (alt or {}).get("offen"):
            neu["seit"] = zeit_text(jetzt)
        neu.update(slug=form["slug"], modus=form["modus"], schritt=form["schritt"])
        neu.update({k: form.get(k) for k in MECHANIK_FELDER})
    elif alt and alt.get("offen"):
        neu["bis"] = zeit_text(jetzt)
    elif alt:
        neu["bis"] = alt.get("bis")
    d.live.gezeigt[abend_id] = neu
    weiter = _stand(neu) != _stand(alt)
    grenze = d.betrieb["mitschauen"]["zeigen_je_10s"]
    # Ueber der Grenze bleibt der Zustand aktuell (neue Folgende bekommen ihn), nur die
    # Weitergabe faellt aus; die App sendet ohnehin hoechstens alle `zeigen_abstand_s`.
    if weiter and d.begrenzer.erlaubt("zeigen", str(v.mitglied_id), grenze, 10):
        await an_folgende(d, abend_id, neu)
    await folgende_melden(d, abend_id, sofort=alt is None)


async def folgen(d: Dienste, v: Verbindung, nachricht: dict) -> None:
    """Merkt, welchem Abend die Verbindung folgt, und antwortet mit dem jetzigen Stand."""
    abend_id = folgen_pruefen(nachricht)
    cfg = d.betrieb["mitschauen"]
    if not d.begrenzer.erlaubt("folgen", str(v.mitglied_id), cfg["folgen_je_min"], 60):
        return
    vorher = v.folgt
    with d.db.verbinden() as c:
        abend = _abend_lesbar(d, c, v, abend_id) if abend_id is not None else None
    v.folgt = abend["id"] if abend is not None else None
    stand = _stand(d.live.gezeigt.get(abend_id), abend["s3"]) if abend is not None else None
    if abend_id is not None:
        await v.senden(_nachricht(d, abend_id, stand))
    for nummer in {vorher, v.folgt} - {None}:
        await folgende_melden(d, nummer)


async def getrennt(d: Dienste, v: Verbindung, letzte: bool) -> None:
    """Eine Verbindung ist weg: Zahl der Folgenden neu; war es die letzte des Leads, gilt sein
    Guide als verlassen ("zuletzt gezeigt", `bis` jetzt)."""
    if v.folgt is not None:
        await folgende_melden(d, v.folgt)
    if not letzte:
        return
    for abend_id, gezeigt in list(d.live.gezeigt.items()):
        if gezeigt["lead_id"] != v.mitglied_id or not gezeigt.get("offen"):
            continue
        gezeigt.update(offen=False, bis=zeit_text(d.uhr.jetzt()))
        await an_folgende(d, abend_id, gezeigt)


def _ende(d: Dienste, c: Connection, v: Verbindung, abend_id: int) -> dict | None:
    """`stand: null` fuer einen beendeten Abend: den Abend gibt es nicht mehr, darum prueft der
    Versand nur das Konto (aktiv); die Nachricht verraet nichts ausser dem Ende."""
    konto = d.live.konto_jetzt(c, v.mitglied_id)
    return _nachricht(d, abend_id, None) if konto is not None and konto.status == "aktiv" else None


async def aufraeumen(d: Dienste) -> None:
    """Nach jedem Push `abend` (Start, Ende, Auto-Ende, Rolle weg): beendete Abende vergessen und
    ihren Folgenden `stand: null` schicken; Verbindungen folgen danach keinem mehr."""
    with d.db.verbinden() as c:
        laufend = {
            z["id"]
            for g in c.execute("SELECT id FROM gilden").fetchall()
            for z in in_gilde(c, "SELECT id FROM abende WHERE gilde_id = :gilde_id", g["id"])
        }
    folgend = {v.folgt for v in d.live.alle_verbindungen()} - {None}
    for abend_id in (set(d.live.gezeigt) | folgend) - laufend:
        d.live.gezeigt.pop(abend_id, None)
        d.live.folgende_gemeldet.pop(abend_id, None)
        await d.live.je_verbindung(
            lambda c, v, nr=abend_id: _ende(d, c, v, nr), nur=lambda v, nr=abend_id: v.folgt == nr
        )
        for v in d.live.alle_verbindungen():
            if v.folgt == abend_id:
                v.folgt = None


async def rechte_geaendert(d: Dienste, mitglied_id: int) -> None:
    """Austritt, Sperre, Rollenwechsel: die Verbindungen des Kontos folgen nur noch Abenden, die es
    jetzt lesen darf (der Versand prueft ohnehin je Verbindung neu)."""
    for v in d.live.verbindungen_von(mitglied_id):
        if v.folgt is None:
            continue
        with d.db.verbinden() as c:
            lesbar = _abend_lesbar(d, c, v, v.folgt) is not None
        if not lesbar:
            alt, v.folgt = v.folgt, None
            await folgende_melden(d, alt)


async def takt(d: Dienste) -> None:
    """Server-Takt: zurueckgehaltene Zahlen der Folgenden nachmelden."""
    for abend_id in list(d.live.gezeigt):
        await folgende_melden(d, abend_id)

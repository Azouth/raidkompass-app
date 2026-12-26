"""Raid-Anmeldung auf dem Server.

App und Discord laufen durch dieselben Dienstfunktionen in dieselbe Zeile. Die Platzvergabe ist
atomar (`BEGIN IMMEDIATE`); ein frei gewordener Platz bleibt frei, bis die Leitung nachruecken
laesst. Jede Aenderung erhoeht `version` und stoesst Push und Discord-Schreiber an. Der Betreiber
hat hier keine Sicht.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from functools import cache
from sqlite3 import Connection, Row
from zoneinfo import ZoneInfo, available_timezones

from coach_server import glocke, rechte
from coach_server.anmeldung import geltender_status, mitglied_aus
from coach_server.dienste import ApiFehler, Dienste
from coach_server.eingabe import text_bereinigen
from coach_server.gilden import Gildenzugang, bedingungen_offen, in_gilde, vereinbarung_fehlt
from coach_server.termine_modelle import GRUPPEN, ROLLE_GRUPPE, Anmeldung
from coach_server.uhr import text_zeit, zeit_text

NAME_MAX = 32  # Discord-Anzeigenamen
OFFEN = ("dabei", "warteliste", "ersatz")  # in der Aufstellung sichtbar
# Glocken-Eintraege, die den Titel nennen: sie gehen mit dem Termin (`takt`, `loeschen`).
GLOCKE_ARTEN = (
    "termin_nachgerueckt",
    "termin_geaendert",
    "termin_abgesagt",
    "termin_bot_rechte",
    "termin_rueckblick",
)

_TERMIN = (
    "SELECT t.*, m.name AS ersteller_name, m.discord_id AS ersteller_discord_id FROM termine t "
    "LEFT JOIN mitglieder m ON m.id = t.ersteller_id WHERE t.gilde_id = :gilde_id"
)
_ANMELDUNGEN = (
    "SELECT * FROM termin_anmeldungen WHERE gilde_id = :gilde_id AND termin_id = :termin "
    "ORDER BY reihe, id"
)


@dataclass(frozen=True)
class Person:
    """Wer sich anmeldet: Discord-ID, Anzeigename (aufgefrischt bei jedem Klick) und das App-Konto,
    wenn es eines mit freier Mitgliedschaft in der Gilde gibt."""

    discord_id: str
    name: str
    mitglied_id: int | None = None


@dataclass(frozen=True)
class Ergebnis:
    """Wo jemand nach der Anmeldung steht; `platz` in der Gruppe bzw. auf der Warteliste."""

    status: str
    gruppe: str
    platz: int | None
    version: int


@dataclass(frozen=True)
class RueckblickZiel:
    """Wohin der Rueckblick geht: Kanal, Termin-Post als Antwortziel (oder None) und Name der Gilde.
    `eigen`: der Rueckblick-Kanal der Gilde.
    """

    kanal: str
    antwort_auf: str | None
    gilde: str
    eigen: bool = False
    kanal_name: str | None = None


# Glocke an Ersteller und Verwalter, wenn der Bot nicht posten kann (`bot_rechte_melden`): der Satz
# je Grund (Termin-Kanal, Rueckblick-Kanal ohne Rechte oder weg).
BOT_RECHTE_SATZ = {
    "termin": "termin_bot_rechte",
    "rueckblick_rechte": "rueckblick_rechte",
    "rueckblick_kanal_weg": "rueckblick_kanal_weg",
}


def _cfg(d: Dienste) -> dict:
    return d.betrieb["termine"]


def _jetzt(d: Dienste) -> str:
    return zeit_text(d.uhr.jetzt())


# ------------------------------------------------------------------ Zeit


@cache
def _zonen() -> frozenset[str]:
    return frozenset(available_timezones())


def zone_pruefen(zone: str) -> str:
    """Eine IANA-Zeitzone (z. B. Europe/Berlin); sonst 422 `ungueltig` (Feld `zeitzone`)."""
    if zone not in _zonen():
        raise ApiFehler(422, "ungueltig", {"feld": "zeitzone"})
    return zone


def beginn_berechnen(datum: str, uhrzeit: str, zone: str) -> datetime:
    """Ortszeit in `zone` -> UTC. Eine Zeit, die es wegen der Zeitumstellung nicht gibt (02:30 am
    Tag der Sommerzeit), ist 422 `zeit_gibt_es_nicht`; eine doppelte (Winterzeit) gilt beim
    ersten Mal (Sommerzeit).
    """
    zi = ZoneInfo(zone_pruefen(zone))
    try:
        stunde, minute = (int(teil) for teil in uhrzeit.split(":"))
        ort = datetime.combine(date.fromisoformat(datum), time(stunde, minute), tzinfo=zi)
        utc = ort.astimezone(UTC)
        zurueck = utc.astimezone(zi)
    except (ValueError, OverflowError) as fehler:  # Z. B. 2026-02-30, Jahr 1 oder 9999.
        raise ApiFehler(422, "ungueltig", {"feld": "datum"}) from fehler
    if zurueck.replace(tzinfo=None) != ort.replace(tzinfo=None):
        raise ApiFehler(422, "zeit_gibt_es_nicht")
    return utc


def ortszeit(beginn: str, zone: str) -> dict:
    """Beginn (UTC-Text) in der Zone als Datum und Uhrzeit."""
    ort = text_zeit(beginn).astimezone(ZoneInfo(zone))
    return {"datum": ort.date().isoformat(), "uhrzeit": ort.strftime("%H:%M")}


def _glocke_werte(titel: str, beginn: str | None = None, zone: str | None = None) -> dict:
    """Werte eines Termin-Satzes der Glocke: Titel und (mit `beginn`) `wann` als Ortszeit der Gilde
    ohne Zone ("2026-12-19T20:00"); die App schreibt daraus "Sa 19.12. um 20:00".
    """
    werte = {"titel": titel}
    if beginn is not None:
        werte["wann"] = f"{text_zeit(beginn).astimezone(ZoneInfo(zone)):%Y-%m-%dT%H:%M}"
    return werte


def _beginn_pruefen(d: Dienste, beginn: datetime) -> None:
    """Beginn in der Zukunft und hoechstens `vorlauf_max_tage` voraus."""
    jetzt = d.uhr.jetzt()
    if beginn <= jetzt:
        raise ApiFehler(422, "zeit_vorbei")
    if beginn > jetzt + timedelta(days=_cfg(d)["vorlauf_max_tage"]):
        raise ApiFehler(422, "zu_weit_voraus")


def anmeldeschluss(d: Dienste, beginn: str, gestartet: str | None = None) -> str:
    """Anmeldeschluss: der Start des Raid-Abends aus dem Termin (`gestartet`), spaetestens Beginn +
    `anmeldeschluss_nach_beginn_h`.
    """
    stunden = _cfg(d)["anmeldeschluss_nach_beginn_h"]
    spaetestens = zeit_text(text_zeit(beginn) + timedelta(hours=stunden))
    return min(spaetestens, gestartet) if gestartet else spaetestens


def _loeschen_ab(d: Dienste, beginn: datetime) -> str:
    return zeit_text(beginn + timedelta(days=_cfg(d)["loeschen_nach_tage"]))


# ------------------------------------------------------------------ Laden und Darstellen


def termin_laden(c: Connection, gilde_id: int, termin_id: int) -> Row:
    """Der Termin in dieser Gilde; 404 `unbekannt`, wenn es ihn dort nicht gibt (fremde Termine
    verraten nicht einmal ihr Dasein)."""
    t = in_gilde(c, _TERMIN + " AND t.id = :termin", gilde_id, termin=termin_id).fetchone()
    if t is None:
        raise ApiFehler(404, "unbekannt")
    return t


def _anmeldungen(c: Connection, t: Row) -> list[Row]:
    return in_gilde(c, _ANMELDUNGEN, t["gilde_id"], termin=t["id"]).fetchall()


def _gilde(c: Connection, gilde_id: int) -> Row:
    return c.execute(
        "SELECT id, name, discord_guild_id, status, ohne_bot, zeitzone, termin_kanal_id, "
        "termin_kanal_name, termin_rollen, rueckblick_kanal_id, rueckblick_kanal_name, "
        "vereinbarung_version "
        "FROM gilden WHERE id = ?",
        (gilde_id,),
    ).fetchone()


def gilde_name(c: Connection, gilde_id: int) -> str:
    """Name der Gilde (fuer Bilder)."""
    return _gilde(c, gilde_id)["name"]


def _plaetze(rows: list[Row], gruppe: str, status: str = "dabei") -> list[Row]:
    return [z for z in rows if z["status"] == status and z["gruppe"] == gruppe]


def _platz(rows: list[Row], zeile: Row) -> int | None:
    """Stelle in der eigenen Gruppe (dabei) bzw. auf der Warteliste dieser Gruppe."""
    if zeile["status"] not in ("dabei", "warteliste"):
        return None
    reihe = [z["id"] for z in _plaetze(rows, zeile["gruppe"], zeile["status"])]
    return reihe.index(zeile["id"]) + 1


def _spez(d: Dienste, z: Row) -> str:
    return d.spezialisierungen.name(z["klasse"], z["spez_id"]) or z["klasse"]


def _zeile(d: Dienste, z: Row, ich: str | None, leitung: bool, lead: str | None) -> dict:
    zeile = {
        "nr": z["id"],
        "name": z["anzeigename"],
        "klasse": z["klasse"],
        "spez_id": z["spez_id"],
        "spez": _spez(d, z),
        "rolle": z["rolle"],
        "gruppe": z["gruppe"],
        "kann": json.loads(z["kann"]),
        "status": z["status"],
        "ich": z["discord_id"] == ich,
        "lead": z["discord_id"] == lead,
    }
    if leitung:
        zeile.update(weg=z["weg"], seit=z["angemeldet"])
    return zeile


def darf_verwalten(zugang: Gildenzugang, t: Row) -> bool:
    """Ersteller (solange er Raid-Lead ist) oder Verwalter der Gilde; Verwalter nur mit angenommener
    Gilden-Vereinbarung (`Gildenzugang.verwaltet`).
    """
    if zugang.verwaltet:
        return True
    return t["ersteller_id"] == zugang.id and zugang.mindestens("raidlead")


def _link(g: Row, t: Row) -> str | None:
    """Adresse des Posts im Discord (Server, Kanal, Nachricht), sonst None."""
    if g["ohne_bot"] or not (g["discord_guild_id"] and t["kanal_id"] and t["nachricht_id"]):
        return None
    return (
        f"https://discord.com/channels/{g['discord_guild_id']}/{t['kanal_id']}/{t['nachricht_id']}"
    )


def ansicht(
    d: Dienste,
    c: Connection,
    t: Row,
    ich: str | None,
    leitung: bool,
    ich_ersteller: bool = False,
    mit_aufstellung: bool = True,
) -> dict:
    """Ein Termin wie `TerminDetail` (oder `TerminKopf` ohne Aufstellung). `ich`: Discord-ID des
    Betrachters (None: Post, ohne eigene Zeile); `leitung`: Ersteller oder Verwalter (sieht
    `weg`, Zeiten, Abgemeldete und Entfernte).
    """
    rows = _anmeldungen(c, t)
    g = _gilde(c, t["gilde_id"])
    bedarf = json.loads(t["bedarf"])
    eigen = next((z for z in rows if z["discord_id"] == ich), None)
    schluss = anmeldeschluss(d, t["beginn"], t["gestartet"])
    kopf = {
        "id": t["id"],
        "titel": t["titel"],
        "hinweis": t["hinweis"],
        "beginn": t["beginn"],
        "zeitzone": t["zeitzone"],
        "ortszeit": ortszeit(t["beginn"], t["zeitzone"]),
        "anmeldeschluss": schluss,
        "status": t["status"],
        "anmelden_offen": t["status"] == "offen" and _jetzt(d) < schluss,
        "version": t["version"],
        "ersteller_name": t["ersteller_name"],
        "ich_ersteller": ich_ersteller,
        "darf_verwalten": leitung,
        "bedarf": {gr: bedarf[gr] for gr in GRUPPEN},
        "belegt": {gr: len(_plaetze(rows, gr)) for gr in GRUPPEN},
        "warteliste_zahl": sum(z["status"] == "warteliste" for z in rows),
        "ersatz_zahl": sum(z["status"] == "ersatz" for z in rows),
        "ich": None,
        "discord": {
            "kanal_id": t["kanal_id"],
            "kanal_name": g["termin_kanal_name"] if t["kanal_id"] == g["termin_kanal_id"] else None,
            "link": _link(g, t),
            "gepostet": t["nachricht_id"] is not None,
            "aktuell": t["gepostet_version"] == t["version"],
            "fehler": t["post_fehler"],
            "ohne_bot": bool(g["ohne_bot"]),
        },
        "abend_id": t["abend_id"],
        "laeuft_seit": t["gestartet"] if t["status"] == "laeuft" else None,
        "rueckblick": rueckblick_stand(g, t) if leitung else None,
    }
    if eigen is not None:
        kopf["ich"] = {
            "nr": eigen["id"],
            "status": eigen["status"],
            "gruppe": eigen["gruppe"],
            "rolle": eigen["rolle"],
            "klasse": eigen["klasse"],
            "spez_id": eigen["spez_id"],
            "spez": _spez(d, eigen),
            "kann": json.loads(eigen["kann"]),
            "platz": _platz(rows, eigen),
        }
    if not mit_aufstellung:
        return kopf
    weg = [z for z in rows if z["status"] in ("abgemeldet", "entfernt")]
    lead = t["ersteller_discord_id"]

    def zeilen(auswahl: list[Row]) -> list[dict]:
        return [_zeile(d, z, ich, leitung, lead) for z in auswahl]

    kopf["aufstellung"] = {
        "dabei": {gr: zeilen(_plaetze(rows, gr)) for gr in GRUPPEN},
        "warteliste": zeilen([z for z in rows if z["status"] == "warteliste"]),
        "ersatz": zeilen([z for z in rows if z["status"] == "ersatz"]),
        "abgemeldet_zahl": sum(z["status"] == "abgemeldet" for z in rows),
        "abgemeldet": None,
        "entfernt": None,
    }
    if leitung:
        for status in ("abgemeldet", "entfernt"):
            kopf["aufstellung"][status] = [
                {
                    "nr": z["id"],
                    "name": z["anzeigename"],
                    "seit": z["geaendert"],
                    "grund": z["grund"] if status == "entfernt" else None,
                }
                for z in weg
                if z["status"] == status
            ]
    return kopf


def fuer_app(d: Dienste, c: Connection, zugang: Gildenzugang, t: Row, aufstellung=True) -> dict:
    """Ansicht fuer den Betrachter einer App-Anfrage."""
    return ansicht(
        d,
        c,
        t,
        zugang.mitglied.discord_id,
        darf_verwalten(zugang, t),
        ich_ersteller=t["ersteller_id"] == zugang.id,
        mit_aufstellung=aufstellung,
    )


def liste(d: Dienste, c: Connection, zugang: Gildenzugang) -> list[dict]:
    """Kommende und laufende Termine plus die der letzten `liste_tage` Tage, nach Beginn."""
    grenze = zeit_text(d.uhr.jetzt() - timedelta(days=_cfg(d)["liste_tage"]))
    termine = in_gilde(
        c,
        _TERMIN + " AND (t.status IN ('offen', 'laeuft') OR t.beginn >= :grenze) "
        "ORDER BY t.beginn, t.id",
        zugang.gilde_id,
        grenze=grenze,
    ).fetchall()
    return [fuer_app(d, c, zugang, t, aufstellung=False) for t in termine]


def ort(c: Connection, zugang: Gildenzugang) -> dict | None:
    """Wohin neue Termine und Rueckblicke der Gilde gehen. Nur fuer alle, die Termine anlegen
    duerfen, sonst None, denn der Rueckblick-Kanal kann nur fuer die Leitung sein.
    """
    if not zugang.mindestens(rechte.ROLLE_MIN["termine_anlegen"] or "mitglied"):
        return None
    g = _gilde(c, zugang.gilde_id)
    kanal = g["termin_kanal_id"] is not None
    rueckblick = g["rueckblick_kanal_id"] is not None
    return {
        "ohne_bot": bool(g["ohne_bot"]),
        "kanal": kanal,
        "kanal_name": g["termin_kanal_name"] if kanal else None,
        "rueckblick_kanal": rueckblick,
        "rueckblick_kanal_name": g["rueckblick_kanal_name"] if rueckblick else None,
    }


# ------------------------------------------------------------------ Rechte


def kein_betreiber(zugang: Gildenzugang) -> None:
    """Der Betreiber ohne Mitgliedschaft hat keine Sicht auf Termine (nur im Admin)."""
    if zugang.rolle == "betreiber":
        raise ApiFehler(403, "rolle_fehlt")


def _recht(d: Dienste, c: Connection, zugang: Gildenzugang, recht: str) -> None:
    """Rolle aus `rechte.ROLLE_MIN` und keine Pause, in der Verbindung des Schreibens."""
    kein_betreiber(zugang)
    if not zugang.mindestens(rechte.ROLLE_MIN[recht] or "mitglied"):
        raise ApiFehler(403, "rolle_fehlt")
    rechte.pruefen(c, zugang.id, zugang.gilde_id, recht, _jetzt(d))


def _verwalten(zugang: Gildenzugang, t: Row, version: int | None) -> None:
    """Ersteller oder Verwalter, und der gesehene Stand stimmt noch."""
    kein_betreiber(zugang)
    if not darf_verwalten(zugang, t):
        raise ApiFehler(403, "nicht_dein_termin")
    if version is not None and version != t["version"]:
        raise ApiFehler(409, "veraltet", {"version": t["version"]})


def klick_erlaubt(d: Dienste, discord_id: str) -> bool:
    """Begrenzer je Discord-ID fuer An-, Um- und Abmelden (App und Discord zusammen)."""
    return d.begrenzer.erlaubt("termin_klick", discord_id, _cfg(d)["klicks_je_min"], 60)


# ------------------------------------------------------------------ Schreiben (in der Transaktion)


def _version_erhoehen(c: Connection, t: Row, jetzt: str) -> int:
    in_gilde(
        c,
        "UPDATE termine SET version = version + 1, geaendert = :jetzt "
        "WHERE gilde_id = :gilde_id AND id = :termin",
        t["gilde_id"],
        jetzt=jetzt,
        termin=t["id"],
    )
    return t["version"] + 1


def _spur(c: Connection, t: Row, art: str, von_id: int | None, jetzt: str, nr=None) -> None:
    in_gilde(
        c,
        "INSERT INTO termin_spur (gilde_id, termin_id, art, von_id, anmeldung_nr, zeit) "
        "VALUES (:gilde_id, :termin, :art, :von, :nr, :zeit)",
        t["gilde_id"],
        termin=t["id"],
        art=art,
        von=von_id,
        nr=nr,
        zeit=jetzt,
    )


def _glocke(
    c: Connection, t: Row, zeilen: list[Row], art: str, werte: dict, von_id: int, jetzt: str
) -> list[int]:
    """Glocke an die App-Konten unter `zeilen`, ohne `von_id` (wer handelt, weiss es). Wer nur im
    Discord ist, sieht es am Post. Gibt die Konten fuer `geaendert` zurueck.
    """
    konten = [k for k in dict.fromkeys(z["mitglied_id"] for z in zeilen) if k and k != von_id]
    for konto in konten:
        glocke.senden(c, konto, t["gilde_id"], art, werte, {"termin": t["id"]}, jetzt)
    return konten


def _naechste_reihe(c: Connection, t: Row) -> int:
    return in_gilde(
        c,
        "SELECT COALESCE(MAX(reihe), 0) + 1 FROM termin_anmeldungen "
        "WHERE gilde_id = :gilde_id AND termin_id = :termin",
        t["gilde_id"],
        termin=t["id"],
    ).fetchone()[0]


def _bedarf_pruefen(d: Dienste, bedarf: dict) -> str:
    summe = sum(bedarf[gr] for gr in GRUPPEN)
    if not 1 <= summe <= _cfg(d)["plaetze_max"]:
        raise ApiFehler(422, "ungueltig", {"feld": "bedarf"})
    return json.dumps({gr: bedarf[gr] for gr in GRUPPEN})


def _text(wert: str, maximal: int, feld: str, pflicht: bool) -> str:
    text = text_bereinigen(wert, maximal)
    if pflicht and not text:
        raise ApiFehler(422, "ungueltig", {"feld": feld})
    return text


def anlegen(d: Dienste, c: Connection, zugang: Gildenzugang, neu) -> Row:
    """Legt den Termin an (`TerminNeu`); Kanal und Zeitzone kommen aus der Gilde. Grenzen: offene
    Termine je Gilde, neue je Gilde und 24 Stunden."""
    cfg = _cfg(d)
    _recht(d, c, zugang, "termine_anlegen")
    g = _gilde(c, zugang.gilde_id)
    titel = _text(neu.titel, cfg["titel_max"], "titel", True)
    hinweis = _text(neu.hinweis, cfg["hinweis_max"], "hinweis", False)
    bedarf = _bedarf_pruefen(d, neu.bedarf.model_dump())
    beginn = beginn_berechnen(neu.datum, neu.uhrzeit, g["zeitzone"])
    _beginn_pruefen(d, beginn)
    offen = in_gilde(
        c,
        "SELECT COUNT(*) FROM termine WHERE gilde_id = :gilde_id AND status = 'offen'",
        zugang.gilde_id,
    ).fetchone()[0]
    if offen >= cfg["offen_je_gilde_max"]:
        raise ApiFehler(409, "zu_viele_offen")
    jetzt = _jetzt(d)
    heute = in_gilde(
        c,
        "SELECT COUNT(*) FROM termin_spur WHERE gilde_id = :gilde_id AND art = 'angelegt' "
        "AND zeit > :grenze",
        zugang.gilde_id,
        grenze=zeit_text(d.uhr.jetzt() - timedelta(days=1)),
    ).fetchone()[0]
    if heute >= cfg["neu_je_tag_max"]:
        raise ApiFehler(409, "zu_viele_neu")
    termin_id = in_gilde(
        c,
        "INSERT INTO termine (gilde_id, ersteller_id, titel, hinweis, beginn, zeitzone, bedarf, "
        "kanal_id, angelegt, geaendert, loeschen_ab) VALUES (:gilde_id, :ersteller, :titel, "
        ":hinweis, :beginn, :zone, :bedarf, :kanal, :jetzt, :jetzt, :loeschen)",
        zugang.gilde_id,
        ersteller=zugang.id,
        titel=titel,
        hinweis=hinweis,
        beginn=zeit_text(beginn),
        zone=g["zeitzone"],
        bedarf=bedarf,
        kanal=None if g["ohne_bot"] else g["termin_kanal_id"],
        jetzt=jetzt,
        loeschen=_loeschen_ab(d, beginn),
    ).lastrowid
    t = termin_laden(c, zugang.gilde_id, termin_id)
    _spur(c, t, "angelegt", zugang.id, jetzt)
    return t


def _verkleinern(c: Connection, t: Row, bedarf: dict) -> list[Row]:
    """Wer bei kleineren Plaetzen auf die Warteliste rutscht: je Gruppe die zuletzt Angemeldeten."""
    rows = _anmeldungen(c, t)
    weg = []
    for gr in GRUPPEN:
        dabei = _plaetze(rows, gr)
        weg += dabei[bedarf[gr] :]
    return weg


def aendern(
    d: Dienste, c: Connection, zugang: Gildenzugang, termin_id: int, a
) -> tuple[list[str], list[int]]:
    """Aendert Titel, Zeit, Plaetze oder Hinweis. Gibt zurueck, wer wegen kleinerer Plaetze auf die
    Warteliste rutscht, und die Konten mit neuem Glocken-Eintrag. `nur_pruefen`: nichts
    speichern.
    """
    cfg = _cfg(d)
    t = termin_laden(c, zugang.gilde_id, termin_id)
    _verwalten(zugang, t, a.version)
    if t["status"] != "offen":
        raise ApiFehler(409, "termin_zu")
    if (a.datum is None) != (a.uhrzeit is None):
        raise ApiFehler(422, "ungueltig", {"feld": "uhrzeit" if a.datum else "datum"})
    werte = {}
    if a.titel is not None:
        werte["titel"] = _text(a.titel, cfg["titel_max"], "titel", True)
    if a.hinweis is not None:
        werte["hinweis"] = _text(a.hinweis, cfg["hinweis_max"], "hinweis", False)
    if a.datum is not None:
        beginn = beginn_berechnen(a.datum, a.uhrzeit, t["zeitzone"])
        _beginn_pruefen(d, beginn)
        werte["beginn"] = zeit_text(beginn)
        werte["loeschen_ab"] = _loeschen_ab(d, beginn)
    verschoben: list[Row] = []
    if a.bedarf is not None:
        werte["bedarf"] = _bedarf_pruefen(d, a.bedarf.model_dump())
        verschoben = _verkleinern(c, t, json.loads(werte["bedarf"]))
    namen = [z["anzeigename"] for z in verschoben]
    if a.nur_pruefen:
        return namen, []
    jetzt = _jetzt(d)
    in_gilde(
        c,
        "UPDATE termine SET titel = COALESCE(:titel, titel), hinweis = COALESCE(:hinweis, "
        "hinweis), beginn = COALESCE(:beginn, beginn), loeschen_ab = COALESCE(:loeschen_ab, "
        "loeschen_ab), bedarf = COALESCE(:bedarf, bedarf) WHERE gilde_id = :gilde_id "
        "AND id = :termin",
        t["gilde_id"],
        termin=t["id"],
        **{k: werte.get(k) for k in ("titel", "hinweis", "beginn", "loeschen_ab", "bedarf")},
    )
    for z in verschoben:
        in_gilde(
            c,
            "UPDATE termin_anmeldungen SET status = 'warteliste', geaendert = :jetzt "
            "WHERE gilde_id = :gilde_id AND id = :nr",
            t["gilde_id"],
            jetzt=jetzt,
            nr=z["id"],
        )
    _version_erhoehen(c, t, jetzt)
    _spur(c, t, "geaendert", zugang.id, jetzt)
    titel = werte.get("titel", t["titel"])
    beginn = werte.get("beginn", t["beginn"])
    konten = []
    werte = _glocke_werte(titel, beginn, t["zeitzone"])
    if beginn != t["beginn"]:
        dran = [z for z in _anmeldungen(c, t) if z["status"] in OFFEN]
        konten += _glocke(c, t, dran, "termin_geaendert", werte, zugang.id, jetzt)
    warteliste = {**werte, "satz": "termin_warteliste"}
    konten += _glocke(c, t, verschoben, "termin_geaendert", warteliste, zugang.id, jetzt)
    return namen, list(dict.fromkeys(konten))


def absagen(d: Dienste, c: Connection, zugang: Gildenzugang, termin_id: int, version) -> list[int]:
    """Sagt einen offenen Termin ab; er bleibt bis zur Frist sichtbar (durchgestrichen). Glocke an
    alle Angemeldeten mit App; gibt deren Konten zurueck."""
    t = termin_laden(c, zugang.gilde_id, termin_id)
    _verwalten(zugang, t, version)
    if t["status"] != "offen":
        raise ApiFehler(409, "termin_zu")
    jetzt = _jetzt(d)
    in_gilde(
        c,
        "UPDATE termine SET status = 'abgesagt' WHERE gilde_id = :gilde_id AND id = :termin",
        t["gilde_id"],
        termin=t["id"],
    )
    _version_erhoehen(c, t, jetzt)
    _spur(c, t, "abgesagt", zugang.id, jetzt)
    dran = [z for z in _anmeldungen(c, t) if z["status"] in OFFEN]
    werte = _glocke_werte(t["titel"], t["beginn"], t["zeitzone"])
    return _glocke(c, t, dran, "termin_abgesagt", werte, zugang.id, jetzt)


def _anmeldung_laden(c: Connection, t: Row, nr: int) -> Row:
    z = in_gilde(
        c,
        "SELECT * FROM termin_anmeldungen WHERE gilde_id = :gilde_id AND termin_id = :termin "
        "AND id = :nr",
        t["gilde_id"],
        termin=t["id"],
        nr=nr,
    ).fetchone()
    if z is None:
        raise ApiFehler(404, "nicht_gefunden")
    return z


def nachruecken(
    d: Dienste, c: Connection, zugang: Gildenzugang, termin_id: int, nr: int, version: int
) -> list[int]:
    """Laesst jemanden von Warteliste oder Ersatz auf einen freien Platz seiner Gruppe. Mit App
    bekommt die Person eine Glocke (im Discord einen Ping); gibt ihr Konto zurueck.
    """
    t = termin_laden(c, zugang.gilde_id, termin_id)
    _verwalten(zugang, t, version)
    if t["status"] not in ("offen", "laeuft"):
        raise ApiFehler(409, "termin_zu")
    z = _anmeldung_laden(c, t, nr)
    if z["status"] not in ("warteliste", "ersatz"):
        raise ApiFehler(409, "nicht_wartend")
    bedarf = json.loads(t["bedarf"])
    if len(_plaetze(_anmeldungen(c, t), z["gruppe"])) >= bedarf[z["gruppe"]]:
        raise ApiFehler(409, "gruppe_voll", {"gruppe": z["gruppe"]})
    jetzt = _jetzt(d)
    in_gilde(
        c,
        "UPDATE termin_anmeldungen SET status = 'dabei', reihe = :reihe, geaendert = :jetzt "
        "WHERE gilde_id = :gilde_id AND id = :nr",
        t["gilde_id"],
        reihe=_naechste_reihe(c, t),
        jetzt=jetzt,
        nr=nr,
    )
    _version_erhoehen(c, t, jetzt)
    _spur(c, t, "nachgerueckt", zugang.id, jetzt, nr)
    werte = _glocke_werte(t["titel"], t["beginn"], t["zeitzone"])
    return _glocke(c, t, [z], "termin_nachgerueckt", werte, zugang.id, jetzt)


def entfernen(
    d: Dienste,
    c: Connection,
    zugang: Gildenzugang,
    termin_id: int,
    nr: int,
    version: int,
    grund: str,
) -> Row:
    """Nimmt jemanden von der Liste (Grund freiwillig, nur fuer die Leitung sichtbar); die Person
    kann sich fuer diesen Termin nicht neu anmelden."""
    t = termin_laden(c, zugang.gilde_id, termin_id)
    _verwalten(zugang, t, version)
    z = _anmeldung_laden(c, t, nr)
    if z["status"] == "entfernt":
        raise ApiFehler(409, "schon_entfernt")
    jetzt = _jetzt(d)
    in_gilde(
        c,
        "UPDATE termin_anmeldungen SET status = 'entfernt', grund = :grund, geaendert = :jetzt "
        "WHERE gilde_id = :gilde_id AND id = :nr",
        t["gilde_id"],
        grund=text_bereinigen(grund, 200),
        jetzt=jetzt,
        nr=nr,
    )
    _version_erhoehen(c, t, jetzt)
    _spur(c, t, "entfernt", zugang.id, jetzt, nr)
    return z


def neu_posten(d: Dienste, c: Connection, zugang: Gildenzugang, termin_id: int) -> Row:
    """Nach "Post fehlt" oder fehlenden Rechten: der Schreiber postet neu (ein fehlender Post wird
    neu angelegt). Ohne Bot oder Kanal 409 `kein_kanal`."""
    t = termin_laden(c, zugang.gilde_id, termin_id)
    _verwalten(zugang, t, None)
    g = _gilde(c, t["gilde_id"])
    kanal = t["kanal_id"] or g["termin_kanal_id"]
    if g["ohne_bot"] or not kanal:
        raise ApiFehler(409, "kein_kanal")
    jetzt = _jetzt(d)
    in_gilde(
        c,
        "UPDATE termine SET kanal_id = :kanal, post_fehler = NULL, gepostet_version = NULL, "
        "nachricht_id = CASE WHEN post_fehler = 'fehlt' THEN NULL ELSE nachricht_id END "
        "WHERE gilde_id = :gilde_id AND id = :termin",
        t["gilde_id"],
        kanal=kanal,
        termin=t["id"],
    )
    _spur(c, t, "neu_gepostet", zugang.id, jetzt)
    return t


# ------------------------------------------------------------------ Raid-Abend und Rueckblick


def abend_pruefen(d: Dienste, c: Connection, zugang: Gildenzugang, termin_id: int) -> Row:
    """Vor dem Start eines Abends aus dem Termin: Ersteller oder Verwalter, Termin offen und
    hoechstens `abend_start_vor_h` vor Beginn (sonst 409 `zu_frueh` mit `ab`).
    """
    t = termin_laden(c, zugang.gilde_id, termin_id)
    _verwalten(zugang, t, None)
    if t["status"] != "offen":
        raise ApiFehler(409, "termin_zu")
    ab = text_zeit(t["beginn"]) - timedelta(hours=_cfg(d)["abend_start_vor_h"])
    if d.uhr.jetzt() < ab:
        raise ApiFehler(409, "zu_frueh", {"ab": zeit_text(ab)})
    return t


def abend_verknuepfen(d: Dienste, c: Connection, t: Row, abend_id: int, von_id: int) -> int:
    """Der Abend laeuft (in der Transaktion des Starts): Status `laeuft`, Anmeldeschluss jetzt,
    Nummer des Abends fuer den Rueckblick. Gibt die neue Version zurueck.
    """
    jetzt = _jetzt(d)
    in_gilde(
        c,
        "UPDATE termine SET status = 'laeuft', abend_id = :abend, gestartet = :jetzt "
        "WHERE gilde_id = :gilde_id AND id = :termin",
        t["gilde_id"],
        abend=abend_id,
        jetzt=jetzt,
        termin=t["id"],
    )
    _spur(c, t, "abend_gestartet", von_id, jetzt)
    return _version_erhoehen(c, t, jetzt)


async def abende_beendet(d: Dienste) -> int:
    """Nach dem Ende von Abenden: laufende Termine ohne laufenden Abend sind `vorbei`, der Starter
    bekommt "Rueckblick bereit". Laeuft ueber alle Gilden, jede Zeile bleibt in ihrer Gilde.
    """
    jetzt = _jetzt(d)
    with d.db.verbinden() as c:
        fertig = c.execute(
            "SELECT t.id, t.gilde_id, t.version, t.titel, (SELECT s.von_id FROM termin_spur s "
            "WHERE s.gilde_id = t.gilde_id AND s.termin_id = t.id AND s.art = 'abend_gestartet' "
            "ORDER BY s.id DESC LIMIT 1) AS lead_id FROM termine t WHERE t.status = 'laeuft' "
            "AND NOT EXISTS (SELECT 1 FROM abende a WHERE a.id = t.abend_id "
            "AND a.gilde_id = t.gilde_id)"
        ).fetchall()
        for t in fertig:
            c.execute(
                "UPDATE termine SET status = 'vorbei', version = version + 1, geaendert = ? "
                "WHERE gilde_id = ? AND id = ?",
                (jetzt, t["gilde_id"], t["id"]),
            )
            if t["lead_id"] is not None:
                glocke.senden(
                    c,
                    t["lead_id"],
                    t["gilde_id"],
                    "termin_rueckblick",
                    _glocke_werte(t["titel"]),
                    {"termin": t["id"]},
                    jetzt,
                )
    for t in fertig:
        konten = [t["lead_id"]] if t["lead_id"] is not None else []
        await geaendert(d, t["gilde_id"], t["id"], t["version"] + 1, konten)
    return len(fertig)


def rueckblick_stand(g: Row, t: Row) -> dict | None:
    """Stand des Rueckblicks fuer die Leitung (`entwurf`, `gepostet` mit Link, `verworfen`) und
    wohin er geht: gepostet dorthin, wo er steht, sonst nach der Wahl der Gilde. None, solange es
    keinen gibt.
    """
    if not t["rueckblick"]:
        return None
    gespeichert = json.loads(t["rueckblick"])
    link = None
    nummer, kanal = t["rueckblick_nachricht_id"], gespeichert.get("kanal")
    if gespeichert["stand"] == "gepostet":
        eigen = gespeichert.get("eigen", False)
        name = gespeichert.get("kanal_name") if eigen else None
        ort = {"eigener_kanal": eigen, "kanal_name": name}
        if nummer and kanal and g["discord_guild_id"]:
            link = f"https://discord.com/channels/{g['discord_guild_id']}/{kanal}/{nummer}"
    else:
        ort = _ort(g)
    return {"stand": gespeichert["stand"], "link": link, **ort}


def _ort(g: Row) -> dict:
    """Ziel eines neuen Rueckblicks: `eigener_kanal` mit `kanal_name` oder unter den Termin-Post."""
    eigen = g["rueckblick_kanal_id"] is not None
    return {"eigener_kanal": eigen, "kanal_name": g["rueckblick_kanal_name"] if eigen else None}


def rueckblick_ort(c: Connection, gilde_id: int) -> dict:
    """`_ort` fuer die Gilde `gilde_id` (Vorschau des Entwurfs)."""
    return _ort(_gilde(c, gilde_id))


def rueckblick_termin(c: Connection, zugang: Gildenzugang, termin_id: int) -> Row:
    """Termin fuer Entwurf, Posten und Verwerfen: Ersteller oder Verwalter, Abend aus dem Termin
    gestartet (409 `kein_abend_termin`) und beendet (409 `laeuft_noch`).
    """
    t = termin_laden(c, zugang.gilde_id, termin_id)
    _verwalten(zugang, t, None)
    if t["abend_id"] is None:
        raise ApiFehler(409, "kein_abend_termin")
    if t["status"] == "laeuft":
        raise ApiFehler(409, "laeuft_noch")
    return t


def rueckblick_ziel(d: Dienste, c: Connection, t: Row) -> RueckblickZiel:
    """Wohin der Rueckblick geht: in den Rueckblick-Kanal der Gilde (ist er weg, meldet das Posten
    es, ohne stillen Rueckfall), sonst als Antwort auf den Termin-Post. Ohne Bot oder Kanal 409
    `kein_kanal`.
    """
    g = _gilde(c, t["gilde_id"])
    if d.bot.konfig is None or g["ohne_bot"]:
        raise ApiFehler(409, "kein_kanal")
    if g["rueckblick_kanal_id"]:
        return RueckblickZiel(
            g["rueckblick_kanal_id"], None, g["name"], True, g["rueckblick_kanal_name"]
        )
    kanal = t["kanal_id"] or g["termin_kanal_id"]
    if not kanal:
        raise ApiFehler(409, "kein_kanal")
    antwort_auf = t["nachricht_id"] if t["post_fehler"] is None else None
    return RueckblickZiel(kanal, antwort_auf, g["name"])


def rueckblick_setzen(c: Connection, t: Row, stand: str, daten: dict | None, **ort) -> None:
    """Speichert den Rueckblick (nur Zahlen, Ja/Nein und Boss-Slugs) mit seinem Stand. `ort` (beim
    Posten): `kanal`, im Rueckblick-Kanal dazu `eigen` und `kanal_name`.
    """
    alt = json.loads(t["rueckblick"]) if t["rueckblick"] else {}
    wert = {
        "stand": stand,
        "daten": daten if daten is not None else alt.get("daten"),
        "kanal": alt.get("kanal"),
        **ort,
    }
    in_gilde(
        c,
        "UPDATE termine SET rueckblick = :wert WHERE gilde_id = :gilde_id AND id = :termin",
        t["gilde_id"],
        wert=json.dumps(wert),
        termin=t["id"],
    )


def rueckblick_gepostet(
    c: Connection, t: Row, nummer: str, ziel: RueckblickZiel, von_id: int, jetzt: str
) -> None:
    """Nach dem Posten: Nummer der Nachricht, Stand und Ort, Eintrag in `bot_nachrichten` mit dem
    Kanal, in dem er steht (bleibt, bis die Gilde endet; dann loescht der Bot ihn dort) und
    Pruefspur.
    """
    ort = {"eigen": True, "kanal_name": ziel.kanal_name} if ziel.eigen else {}
    rueckblick_setzen(c, t, "gepostet", None, kanal=ziel.kanal, **ort)
    in_gilde(
        c,
        "UPDATE termine SET rueckblick_nachricht_id = :nummer WHERE gilde_id = :gilde_id "
        "AND id = :termin",
        t["gilde_id"],
        nummer=nummer,
        termin=t["id"],
    )
    c.execute(
        "INSERT OR IGNORE INTO bot_nachrichten (id, kanal, gesendet, art, gilde_id, termin_id) "
        "VALUES (?, ?, ?, 'rueckblick', ?, ?)",
        (nummer, ziel.kanal, jetzt, t["gilde_id"], t["id"]),
    )
    _spur(c, t, "rueckblick_gepostet", von_id, jetzt)


def _offen_pruefen(d: Dienste, t: Row) -> None:
    """Anmelden, aendern und abmelden nur bei offenem Termin vor dem Anmeldeschluss."""
    if t["status"] != "offen" or _jetzt(d) >= anmeldeschluss(d, t["beginn"], t["gestartet"]):
        raise ApiFehler(409, "anmeldung_zu")


def anmelden_in(
    d: Dienste, c: Connection, t: Row, person: Person, auswahl: Anmeldung, weg: str
) -> Ergebnis:
    """Platzvergabe in der laufenden Transaktion: neu anmelden, aendern oder Ersatz. Wer dafuer
    einen Platz aufgaebe, bekommt vorher 409 `rueckfrage`; Entfernte bleiben draussen (403).
    """
    _offen_pruefen(d, t)
    if d.spezialisierungen.name(auswahl.klasse, auswahl.spez_id) is None:
        raise ApiFehler(422, "ungueltig", {"feld": "spez_id"})
    gruppe = ROLLE_GRUPPE[auswahl.rolle]
    rows = _anmeldungen(c, t)
    alt = next((z for z in rows if z["discord_id"] == person.discord_id), None)
    if alt is not None and alt["status"] == "entfernt":
        raise ApiFehler(403, "entfernt")
    bleibt = alt is not None and alt["status"] in OFFEN and alt["gruppe"] == gruppe
    if auswahl.art == "ersatz":
        status = "ersatz"
    elif bleibt and alt["status"] in ("dabei", "warteliste"):
        status = alt["status"]
    else:
        andere = [z for z in rows if z["discord_id"] != person.discord_id]
        frei = json.loads(t["bedarf"])[gruppe] - len(_plaetze(andere, gruppe))
        wartet = _plaetze(andere, gruppe, "warteliste")
        status = "dabei" if frei > 0 and not wartet else "warteliste"
    if alt is not None and alt["status"] == "dabei" and status == "warteliste":
        if not auswahl.bestaetigt:
            raise ApiFehler(409, "rueckfrage", {"gruppe": gruppe, "frei_wird": alt["gruppe"]})
    jetzt = _jetzt(d)
    gleich = bleibt and alt["status"] == status
    in_gilde(
        c,
        "INSERT INTO termin_anmeldungen (termin_id, gilde_id, discord_id, mitglied_id, "
        "anzeigename, status, gruppe, klasse, spez_id, rolle, kann, weg, reihe, angemeldet, "
        "geaendert) VALUES (:termin, :gilde_id, :discord, :mitglied, :name, :status, :gruppe, "
        ":klasse, :spez, :rolle, :kann, :weg, :reihe, :jetzt, :jetzt) "
        "ON CONFLICT (termin_id, discord_id) DO UPDATE SET "
        "mitglied_id = COALESCE(excluded.mitglied_id, mitglied_id), "
        "anzeigename = excluded.anzeigename, status = excluded.status, gruppe = excluded.gruppe, "
        "klasse = excluded.klasse, spez_id = excluded.spez_id, rolle = excluded.rolle, "
        "kann = excluded.kann, weg = excluded.weg, geaendert = excluded.geaendert, "
        "reihe = CASE WHEN :gleich THEN reihe ELSE excluded.reihe END, "
        "angemeldet = CASE WHEN :gleich THEN angemeldet ELSE excluded.angemeldet END",
        t["gilde_id"],
        termin=t["id"],
        discord=person.discord_id,
        mitglied=person.mitglied_id,
        name=text_bereinigen(person.name, NAME_MAX) or "Unbekannt",
        status=status,
        gruppe=gruppe,
        klasse=auswahl.klasse,
        spez=auswahl.spez_id,
        rolle=auswahl.rolle,
        kann=json.dumps(list(dict.fromkeys(auswahl.kann))),
        weg=weg,
        reihe=_naechste_reihe(c, t),
        jetzt=jetzt,
        gleich=int(gleich),
    )
    version = _version_erhoehen(c, t, jetzt)
    rows = _anmeldungen(c, t)
    eigen = next(z for z in rows if z["discord_id"] == person.discord_id)
    return Ergebnis(status, gruppe, _platz(rows, eigen), version)


def abmelden_in(d: Dienste, c: Connection, t: Row, person: Person) -> Ergebnis:
    """Meldet ab; der Platz bleibt frei. Mit App-Konto bleibt die Zeile bis zur Frist (nur fuer die
    Leitung sichtbar), wer nur im Discord ist, ist ganz weg. Doppelklick aendert nichts.
    """
    _offen_pruefen(d, t)
    z = next((z for z in _anmeldungen(c, t) if z["discord_id"] == person.discord_id), None)
    if z is None:
        raise ApiFehler(409, "nicht_angemeldet")
    if z["status"] == "entfernt":
        raise ApiFehler(403, "entfernt")
    version = t["version"]
    if person.mitglied_id is None and z["mitglied_id"] is None:
        in_gilde(
            c,
            "DELETE FROM termin_anmeldungen WHERE gilde_id = :gilde_id AND id = :nr",
            t["gilde_id"],
            nr=z["id"],
        )
        version = _version_erhoehen(c, t, _jetzt(d))
    elif z["status"] != "abgemeldet":
        jetzt = _jetzt(d)
        in_gilde(
            c,
            "UPDATE termin_anmeldungen SET status = 'abgemeldet', anzeigename = :name, "
            "geaendert = :jetzt WHERE gilde_id = :gilde_id AND id = :nr",
            t["gilde_id"],
            name=text_bereinigen(person.name, NAME_MAX) or "Unbekannt",
            jetzt=jetzt,
            nr=z["id"],
        )
        version = _version_erhoehen(c, t, jetzt)
    return Ergebnis("abgemeldet", z["gruppe"], None, version)


def app_person(d: Dienste, c: Connection, zugang: Gildenzugang) -> Person:
    """Die Person einer App-Anfrage mit Recht `termine_anmelden`; der Name ist der Discord-Name aus
    dem Konto, nie ein Charaktername.
    """
    _recht(d, c, zugang, "termine_anmelden")
    return Person(zugang.mitglied.discord_id, zugang.mitglied.name, zugang.id)


# ------------------------------------------------------------------ Discord, ohne HTTP


def termin_zur_nachricht(
    c: Connection, discord_guild_id: str, nachricht_id: str
) -> tuple[int, int] | None:
    """(Gilde, Termin) zu einem Klick: die Gilde nur aus der signierten `guild_id`, der Termin nur
    ueber die gemerkte Nachricht. Gilde nicht aktiv oder ohne Bot: None.
    """
    z = c.execute(
        "SELECT t.id, t.gilde_id FROM termine t JOIN gilden g ON g.id = t.gilde_id "
        "WHERE g.discord_guild_id = ? AND g.status = 'aktiv' AND g.ohne_bot = 0 "
        "AND t.nachricht_id = ?",
        (discord_guild_id, nachricht_id),
    ).fetchone()
    return (z["gilde_id"], z["id"]) if z else None


def discord_person(
    d: Dienste, c: Connection, gilde_id: int, discord_id: str, name: str, rollen: list[str]
) -> Person:
    """Die Person eines Klicks im Discord: Gilde aktiv mit Bot, verlangte Rolle, nicht gesperrt,
    keine Pause von `termine_anmelden`. Ein Konto ohne angenommene Nutzungsbedingungen bucht
    nicht; Discord-IDs ohne Konto schon (Art. 6 Abs. 1 lit. f).
    """
    g = _gilde(c, gilde_id)
    if g is None or g["status"] != "aktiv" or g["ohne_bot"]:
        raise ApiFehler(404, "unbekannt")
    if vereinbarung_fehlt(d, g["vereinbarung_version"]):  # Gilden-Vereinbarung auch im Discord.
        raise ApiFehler(403, "vereinbarung_fehlt")
    verlangt = set(json.loads(g["termin_rollen"]))
    if verlangt and not verlangt & set(rollen):
        raise ApiFehler(403, "discord_rolle_fehlt")
    konto = c.execute(
        "SELECT id, discord_id, name, status, gesperrt_bis FROM mitglieder WHERE discord_id = ?",
        (discord_id,),
    ).fetchone()
    if konto is None:
        return Person(discord_id, name)
    if geltender_status(konto, _jetzt(d)) == "gesperrt":
        raise ApiFehler(403, "gesperrt")
    if bedingungen_offen(d, c, mitglied_aus(d, konto, _jetzt(d))):
        raise ApiFehler(403, "bedingungen_fehlen")
    mitgliedschaft = c.execute(
        "SELECT status FROM mitgliedschaften WHERE gilde_id = ? AND mitglied_id = ?",
        (gilde_id, konto["id"]),
    ).fetchone()
    if mitgliedschaft is not None and mitgliedschaft["status"] == "gesperrt":
        raise ApiFehler(403, "gesperrt")
    rechte.pruefen(c, konto["id"], gilde_id, "termine_anmelden", _jetzt(d))
    frei = mitgliedschaft is not None and mitgliedschaft["status"] == "frei"
    return Person(discord_id, name, konto["id"] if frei else None)


async def anmelden(
    d: Dienste,
    termin_id: int,
    gilde_id: int,
    discord_id: str,
    anzeigename: str,
    auswahl: Anmeldung,
    weg: str = "discord",
    rollen: list[str] | tuple[str, ...] = (),
) -> dict:
    """Anmelden, Aendern und "Als Ersatz" aus dem Discord, ohne HTTP: Pruefungen wie
    `discord_person`, Platzvergabe, Push und Schreiber. Fehler als `ApiFehler`, auch die
    Rueckfrage (409).
    """
    with d.db.verbinden() as c:
        person = discord_person(d, c, gilde_id, discord_id, anzeigename, list(rollen))
        t = termin_laden(c, gilde_id, termin_id)
        ergebnis = anmelden_in(d, c, t, person, auswahl, weg)
        termin = ansicht(d, c, termin_laden(c, gilde_id, termin_id), discord_id, False)
    await geaendert(d, gilde_id, termin_id, ergebnis.version)
    return antwort(ergebnis, termin)


async def abmelden(
    d: Dienste,
    termin_id: int,
    gilde_id: int,
    discord_id: str,
    anzeigename: str,
    weg: str = "discord",
    rollen: list[str] | tuple[str, ...] = (),
) -> dict:
    """Abmelden aus dem Discord, ohne HTTP; Antwort wie `anmelden` (Status `abgemeldet`). `weg`
    steht nur fuer die gleiche Form da: die Zeile behaelt den Weg der Anmeldung.
    """
    del weg
    with d.db.verbinden() as c:
        person = discord_person(d, c, gilde_id, discord_id, anzeigename, list(rollen))
        t = termin_laden(c, gilde_id, termin_id)
        ergebnis = abmelden_in(d, c, t, person)
        termin = ansicht(d, c, termin_laden(c, gilde_id, termin_id), discord_id, False)
    if ergebnis.version != t["version"]:
        await geaendert(d, gilde_id, termin_id, ergebnis.version)
    return antwort(ergebnis, termin)


def antwort(ergebnis: Ergebnis, termin: dict) -> dict:
    """`AnmeldeAntwort` aus Ergebnis und Termin."""
    return {
        "status": ergebnis.status,
        "gruppe": ergebnis.gruppe,
        "platz": ergebnis.platz,
        "termin": termin,
    }


def letzte_anmeldung(c: Connection, gilde_id: int, discord_id: str) -> dict | None:
    """Fuer "Wie letztes Mal": die juengste noch nicht geloeschte Anmeldung der Person in dieser
    (nie aus einer anderen Gilde).
    """
    z = in_gilde(
        c,
        "SELECT klasse, spez_id, rolle, kann FROM termin_anmeldungen WHERE gilde_id = :gilde_id "
        "AND discord_id = :discord AND status != 'entfernt' ORDER BY geaendert DESC, id DESC",
        gilde_id,
        discord=discord_id,
    ).fetchone()
    if z is None:
        return None
    return {**dict(z), "kann": json.loads(z["kann"])}


def detail(d: Dienste, termin_id: int, gilde_id: int, betrachter: str | None = None) -> dict:
    """Der Termin als `TerminDetail` ohne Leitungsfelder; `betrachter` (Discord-ID) markiert die
    eigene Zeile, None fuer den Post. 404 `unbekannt`, wenn er nicht zur Gilde gehoert.
    """
    with d.db.verbinden() as c:
        return ansicht(d, c, termin_laden(c, gilde_id, termin_id), betrachter, False)


# ------------------------------------------------------------------ Nach dem Speichern


async def geaendert(
    d: Dienste, gilde_id: int, termin_id: int, version: int | None, glocke_an: Iterable[int] = ()
) -> None:
    """Nach dem Speichern: Push `termin` an die freien Mitglieder der Gilde (Rechte beim Versand),
    Push `glocke` an die Konten mit neuem Glocken-Eintrag und Anstoss fuer den Discord-Schreiber.
    `version` None: der Termin ist geloescht.
    """
    nachricht = {"v": 1, "typ": "termin", "gilde": gilde_id, "termin": termin_id}
    await d.live.an_gilde(gilde_id, {**nachricht, "version": version}, "mitglied")
    for konto in glocke_an:
        await glocke.melden(d, konto)
    if d.termin_post is not None and version is not None:
        d.termin_post(termin_id)


async def gilde_melden(d: Dienste, gilde_id: int) -> None:
    """Push fuer alle offenen Termine einer Gilde (nach einem Austritt)."""
    with d.db.verbinden() as c:
        offen = in_gilde(
            c,
            "SELECT id, version FROM termine WHERE gilde_id = :gilde_id AND status = 'offen'",
            gilde_id,
        ).fetchall()
    for t in offen:
        await geaendert(d, gilde_id, t["id"], t["version"])


# ------------------------------------------------------------------ Fristen und Loeschwege


def austritt(c: Connection, gilde_id: int, discord_id: str, jetzt: str) -> int:
    """Austritt aus der Gilde: Anmeldungen der Person fuer offene Termine dieser Gilde weg (Plan
    10); vergangene bleiben bis zur Frist. Gibt die Zahl zurueck."""
    termine = in_gilde(
        c,
        "SELECT DISTINCT termin_id FROM termin_anmeldungen WHERE gilde_id = :gilde_id "
        "AND discord_id = :discord AND termin_id IN (SELECT id FROM termine "
        "WHERE gilde_id = :gilde_id AND status = 'offen')",
        gilde_id,
        discord=discord_id,
    ).fetchall()
    for z in termine:
        in_gilde(
            c,
            "DELETE FROM termin_anmeldungen WHERE gilde_id = :gilde_id AND termin_id = :termin "
            "AND discord_id = :discord",
            gilde_id,
            termin=z["termin_id"],
            discord=discord_id,
        )
        in_gilde(
            c,
            "UPDATE termine SET version = version + 1, geaendert = :jetzt "
            "WHERE gilde_id = :gilde_id AND id = :termin",
            gilde_id,
            jetzt=jetzt,
            termin=z["termin_id"],
        )
    return len(termine)


def person_loeschen(c: Connection, discord_id: str, jetzt: str) -> list[tuple[int, int]]:
    """Konto geloescht oder Loeschwunsch ohne App (Betreiber per Discord-ID): alle Anmeldungen
    dieser Discord-ID in allen Gilden weg. Gibt (Gilde, Termin) der betroffenen Termine zurueck
    (fuer Push und Schreiber).
    """
    betroffen = [
        (z["gilde_id"], z["termin_id"])
        for z in c.execute(
            "SELECT DISTINCT gilde_id, termin_id FROM termin_anmeldungen WHERE discord_id = ?",
            (discord_id,),
        )
    ]
    c.execute("DELETE FROM termin_anmeldungen WHERE discord_id = ?", (discord_id,))
    for gilde_id, termin_id in betroffen:
        in_gilde(
            c,
            "UPDATE termine SET version = version + 1, geaendert = :jetzt "
            "WHERE gilde_id = :gilde_id AND id = :termin",
            gilde_id,
            jetzt=jetzt,
            termin=termin_id,
        )
    return betroffen


def discord_eintraege(c: Connection, gilde_id: int, discord_id: str) -> int:
    """Zahl der Termine dieser Gilde mit einer Zeile dieser Discord-ID (fuer die Rueckfrage)."""
    return in_gilde(
        c,
        "SELECT COUNT(*) FROM termin_anmeldungen WHERE gilde_id = :gilde_id "
        "AND discord_id = :discord",
        gilde_id,
        discord=discord_id,
    ).fetchone()[0]


async def discord_daten_loeschen(d: Dienste, gilde_id: int, discord_id: str) -> int:
    """ "Meine Daten loeschen" im Discord: alle Zeilen dieser Discord-ID in den Terminen dieser
    Gilde, in jedem Status. Danach Push und neuer Post.
    """
    jetzt = _jetzt(d)
    with d.db.verbinden() as c:
        termine = [
            z["termin_id"]
            for z in in_gilde(
                c,
                "SELECT DISTINCT termin_id FROM termin_anmeldungen WHERE gilde_id = :gilde_id "
                "AND discord_id = :discord",
                gilde_id,
                discord=discord_id,
            )
        ]
        in_gilde(
            c,
            "DELETE FROM termin_anmeldungen WHERE gilde_id = :gilde_id AND discord_id = :discord",
            gilde_id,
            discord=discord_id,
        )
        for termin_id in termine:
            in_gilde(
                c,
                "UPDATE termine SET version = version + 1, geaendert = :jetzt "
                "WHERE gilde_id = :gilde_id AND id = :termin",
                gilde_id,
                jetzt=jetzt,
                termin=termin_id,
            )
    await nach_loeschen(d, [(gilde_id, termin_id) for termin_id in termine])
    return len(termine)


async def nach_loeschen(d: Dienste, betroffen: list[tuple[int, int]]) -> None:
    """Push und Schreiber fuer die Termine aus `person_loeschen` (nach dem Speichern)."""
    for gilde_id, termin_id in betroffen:
        with d.db.verbinden() as c:
            t = in_gilde(
                c,
                "SELECT version FROM termine WHERE gilde_id = :gilde_id AND id = :termin",
                gilde_id,
                termin=termin_id,
            ).fetchone()
        if t is not None:
            await geaendert(d, gilde_id, termin_id, t["version"])


async def takt(d: Dienste) -> dict:
    """Jede Minute: Termine ohne Abend nach der Frist `vorbei`; nach der Loeschfrist gehen Termin
    und Anmeldungen, der Rueckblick bleibt. Pruefspur nach `aufbewahrung_tage`.
    """
    cfg = _cfg(d)
    jetzt = d.uhr.jetzt()
    jetzt_text = zeit_text(jetzt)
    vorbei_grenze = zeit_text(jetzt - timedelta(hours=cfg["vorbei_nach_h"]))
    with d.db.verbinden() as c:
        vorbei = c.execute(
            "SELECT id, gilde_id, version FROM termine WHERE status = 'offen' AND beginn <= ?",
            (vorbei_grenze,),
        ).fetchall()
        c.executemany(
            "UPDATE termine SET status = 'vorbei', version = version + 1, geaendert = ? "
            "WHERE id = ?",
            [(jetzt_text, t["id"]) for t in vorbei],
        )
        weg = c.execute(
            "SELECT id, gilde_id FROM termine WHERE loeschen_ab <= ?", (jetzt_text,)
        ).fetchall()
        c.executemany(
            "UPDATE bot_nachrichten SET sofort = 1 WHERE termin_id = ? AND art != 'rueckblick'",
            [(t["id"],) for t in weg],
        )
        # Glocken-Eintraege nennen den Titel: sie gehen mit dem Termin, nicht erst nach
        # `glocke.max_tage`.
        for t in weg:
            _glocke_weg(c, t["gilde_id"], t["id"])
        c.executemany("DELETE FROM termine WHERE id = ?", [(t["id"],) for t in weg])
        grenze = zeit_text(jetzt - timedelta(days=d.betrieb["aufbewahrung_tage"]))
        spur = c.execute("DELETE FROM termin_spur WHERE zeit < ?", (grenze,)).rowcount
    for t in vorbei:
        await geaendert(d, t["gilde_id"], t["id"], t["version"] + 1)
    for t in weg:
        await geaendert(d, t["gilde_id"], t["id"], None)
    beendet = await abende_beendet(d)
    return {"vorbei": len(vorbei) + beendet, "geloescht": len(weg), "spur": spur}


def _glocke_weg(c: Connection, gilde_id: int, termin_id: int) -> None:
    """Glocken-Eintraege eines Termins (sie nennen den Titel) gehen mit ihm."""
    c.execute(
        "DELETE FROM glocke WHERE gilde_id = ? AND art IN (SELECT value FROM json_each(?)) "
        "AND json_extract(bezug, '$.termin') = ?",
        (gilde_id, json.dumps(GLOCKE_ARTEN), termin_id),
    )


# ------------------------------------------------------------------ Loeschen und Admin


def loeschen(c: Connection, t: Row, von_id: int, jetzt: str) -> None:
    """Loescht einen Termin ganz (Verwalter oder Betreiber mit Grund): Anmeldungen gehen mit, Post
    und Antworten werden zum Loeschen vorgemerkt, der Rueckblick bleibt. Die Pruefspur behaelt
    nur Nummern.
    """
    _spur(c, t, "geloescht", von_id, jetzt)
    c.execute(
        "UPDATE bot_nachrichten SET sofort = 1 WHERE gilde_id = ? AND termin_id = ? "
        "AND art != 'rueckblick'",
        (t["gilde_id"], t["id"]),
    )
    _glocke_weg(c, t["gilde_id"], t["id"])
    in_gilde(
        c,
        "DELETE FROM termine WHERE gilde_id = :gilde_id AND id = :termin",
        t["gilde_id"],
        termin=t["id"],
    )


def verwalter_loeschen(d: Dienste, c: Connection, zugang: Gildenzugang, termin_id: int) -> Row:
    """Ein Verwalter loescht einen Termin seiner Gilde (auch fremde); der Ersteller sagt ab."""
    kein_betreiber(zugang)
    t = termin_laden(c, zugang.gilde_id, termin_id)  # fremd: 404 vor jeder Rollenfrage
    if not zugang.verwaltet:
        raise ApiFehler(403, "regeln_fehlen" if zugang.rolle == "verwalter" else "rolle_fehlt")
    loeschen(c, t, zugang.id, _jetzt(d))
    return t


def admin_termin(c: Connection, termin_id: int) -> Row:
    """Ein Termin fuer den Betreiber (Admin, jede Gilde): erst die Gilde der Nummer, dann wie
    sonst in dieser Gilde (Ausnahme im Regeltest)."""
    z = c.execute("SELECT gilde_id FROM termine WHERE id = ?", (termin_id,)).fetchone()
    if z is None:
        raise ApiFehler(404, "unbekannt")
    return termin_laden(c, z["gilde_id"], termin_id)


def admin_liste(d: Dienste, c: Connection, gilde_id: int) -> list[dict]:
    """Termine einer Gilde fuer den Betreiber: Kopf und Zahlen, ohne Namen der Angemeldeten
    (Datensparsamkeit; das Loeschen braucht sie nicht)."""
    termine = in_gilde(c, _TERMIN + " ORDER BY t.beginn, t.id", gilde_id).fetchall()
    return [ansicht(d, c, t, None, False, mit_aufstellung=False) for t in termine]


def admin_absagen(d: Dienste, c: Connection, t: Row, von_id: int) -> list[int]:
    """Der Betreiber sagt einen offenen Termin ab (mit Grund, Ereignis im Aufrufer); Glocke an
    alle Angemeldeten mit App wie beim Absagen durch den Lead."""
    if t["status"] != "offen":
        raise ApiFehler(409, "termin_zu")
    jetzt = _jetzt(d)
    in_gilde(
        c,
        "UPDATE termine SET status = 'abgesagt' WHERE gilde_id = :gilde_id AND id = :termin",
        t["gilde_id"],
        termin=t["id"],
    )
    _version_erhoehen(c, t, jetzt)
    _spur(c, t, "abgesagt", von_id, jetzt)
    dran = [z for z in _anmeldungen(c, t) if z["status"] in OFFEN]
    werte = _glocke_werte(t["titel"], t["beginn"], t["zeitzone"])
    return _glocke(c, t, dran, "termin_abgesagt", werte, von_id, jetzt)


def bot_rechte_melden(
    c: Connection, gilde_id: int, termin_id: int, jetzt: str, grund: str = "termin"
) -> list[int]:
    """Glocke "Bot darf nicht posten" an den Ersteller und alle Verwalter; `grund` waehlt den Satz.
    Gibt die Konten zurueck.
    """
    t = termin_laden(c, gilde_id, termin_id)
    konten = [
        z["mitglied_id"]
        for z in in_gilde(
            c,
            "SELECT mitglied_id FROM mitgliedschaften WHERE gilde_id = :gilde_id "
            "AND status = 'frei' AND (rolle = 'verwalter' OR mitglied_id = :ersteller) "
            "ORDER BY mitglied_id",
            gilde_id,
            ersteller=t["ersteller_id"],
        )
    ]
    werte = {**_glocke_werte(t["titel"]), "satz": BOT_RECHTE_SATZ[grund]}
    for konto in konten:
        glocke.senden(c, konto, gilde_id, "termin_bot_rechte", werte, {"termin": t["id"]}, jetzt)
    return konten

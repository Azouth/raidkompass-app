"""Gilden und Mitgliedschaften.

Freischaltung und Rolle gelten je Gilde; das Konto kennt nur die Betreiber-Sperre. Gilde A sieht
nie etwas von Gilde B, auch nicht, dass es einen Eintrag gibt (404, nie 403). Mitgliedschaften
zaehlen nur, solange Discord sie bestaetigt (Bot-Gateway oder Anmeldung).
"""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import timedelta
from sqlite3 import Connection, Cursor, Row

from coach_server import gilden_antrag, sprache
from coach_server.anmeldung import Mitglied, konto_sperre
from coach_server.dienste import ApiFehler, Dienste
from coach_server.uhr import text_zeit, zeit_text

RANG = {"mitglied": 1, "raidlead": 2, "verwalter": 3}
LEAD_ROLLEN = ("raidlead", "verwalter")
STATI = ("wartet", "frei", "gesperrt", "beendet")
# Pflichtbestandteil jeder Abfrage ueber `in_gilde`.
GILDEN_BEDINGUNG = re.compile(r"\bgilde_id\s*=\s*:gilde_id\b")


@dataclass(frozen=True)
class Gildenzugang:
    """Ergebnis der Rechtepruefung: wer, in welcher Gilde, mit welcher Rolle. `rolle` kann
    `betreiber` sein (nur lesend).
    """

    mitglied: Mitglied
    gilde_id: int
    rolle: str
    regeln_offen: bool = False

    @property
    def id(self) -> int:
        """Nummer des Kontos."""
        return self.mitglied.id

    @property
    def verwaltet(self) -> bool:
        """Ob das Konto hier Verwalter-Funktionen hat: Verwalter mit angenommener
        Gilden-Vereinbarung in der geltenden Fassung; ohne Annahme laeuft die Gilde sonst weiter."""
        return self.rolle == "verwalter" and not self.regeln_offen

    def mindestens(self, rolle: str) -> bool:
        """Ob die Rolle in dieser Gilde mindestens `rolle` ist (Betreiber zaehlt nicht als Lead)."""
        return RANG.get(self.rolle, 0) >= RANG[rolle]


def in_gilde(c: Connection, sql: str, gilde_id: int, **werte) -> Cursor:
    """Fuehrt eine Abfrage auf gildenbezogene Tabellen aus; `gilde_id = :gilde_id` ist Pflicht (beim
    Einfuegen `:gilde_id` als Wert).

    Ohne diese Bedingung bricht der Aufruf ab, statt Zeilen aller Gilden zu liefern.
    """
    einfuegen = sql.lstrip().upper().startswith("INSERT") and ":gilde_id" in sql
    if not einfuegen and not GILDEN_BEDINGUNG.search(sql):
        raise ValueError("Abfrage ohne gilde_id = :gilde_id")
    return c.execute(sql, {**werte, "gilde_id": gilde_id})


def heimat_id(d: Dienste, c: Connection) -> int | None:
    """Nummer der Heimatgilde (`DISCORD_GUILD_ID`) oder None, wenn es sie nicht gibt."""
    zeile = c.execute(
        "SELECT id FROM gilden WHERE discord_guild_id = ?", (d.konfig.heimat.discord_guild_id,)
    ).fetchone()
    return zeile["id"] if zeile else None


def mitgliedschaften(c: Connection, mitglied_id: int) -> list[Row]:
    """Alle Mitgliedschaften eines Kontos mit Status, Name und Art der Gilde, nach Gildennummer."""
    return c.execute(
        "SELECT m.gilde_id, m.status, m.status_seit, m.rolle, m.discord_bestaetigt, "
        "m.regeln_version, g.status AS gilde_status, g.name AS gilde_name, g.ohne_bot, "
        "g.discord_guild_id, g.vereinbarung_version "
        "FROM mitgliedschaften m "
        "JOIN gilden g ON g.id = m.gilde_id WHERE m.mitglied_id = ? ORDER BY m.gilde_id",
        (mitglied_id,),
    ).fetchall()


# Fassung der Gilden-Vereinbarung, ab der Zeichnen, Plan uebernehmen und Zeichnungen melden (S3)
# gelten. Aeltere Gilden bekommen sie erst, wenn ein Verwalter Fassung 5 annimmt.
S3_AB = 5


def vereinbarung_fehlt(d: Dienste, version: int | None) -> bool:
    """Ob eine Gilde mit dieser angenommenen Fassung unter `gilden.vereinbarung_mindestens` liegt
    und ihre Mitglieder darum keine Gildenfunktionen haben. Nur mit `gilden.an`.
    """
    cfg = d.betrieb["gilden"]
    return cfg["an"] and (version or 0) < cfg["vereinbarung_mindestens"]


def s3_ab(d: Dienste, version: int | None) -> bool:
    """Ob eine Gilde mit dieser angenommenen Fassung S3 hat; ohne `gilden.an` immer."""
    return not d.betrieb["gilden"]["an"] or (version or 0) >= S3_AB


def s3_erlaubt(d: Dienste, c: Connection, gilde_id: int) -> bool:
    """Ob die Gilde S3 hat (Fassung `S3_AB` der Gilden-Vereinbarung angenommen, `s3_ab`)."""
    z = c.execute("SELECT vereinbarung_version FROM gilden WHERE id = ?", (gilde_id,)).fetchone()
    return z is not None and s3_ab(d, z["vereinbarung_version"])


def s3_alter_fehlt(d: Dienste, c: Connection, mitglied: Mitglied) -> bool:
    """Ob dem Konto fuer S3 der 18-Haken fehlt: S3 verlangt ihn immer, auch wenn
    `gilden.bedingungen_mindestens` noch unter `entscheidungen.ALTER_18_AB` steht. Wie die
    Nutzungsbedingungen nur mit `gilden.an` und nicht fuer den Betreiber.
    """
    from coach_server import entscheidungen

    if mitglied.betreiber or not d.betrieb["gilden"]["an"]:
        return False
    return not entscheidungen.alter_bestaetigt(c, mitglied.id)


def vereinbarung_merken(c: Connection, gilde_id: int, version: int) -> None:
    """Die Gilde hat diese Fassung angenommen (Verwalter); eine hoehere bleibt stehen."""
    c.execute(
        "UPDATE gilden SET vereinbarung_version = MAX(COALESCE(vereinbarung_version, 0), ?) "
        "WHERE id = ?",
        (version, gilde_id),
    )


def _bestaetigt(d: Dienste, z: Row) -> bool:
    """Ob Discord die Mitgliedschaft aktuell genug bestaetigt hat: ohne Bot durch eine Anmeldung,
    die hoechstens `ohne_bot_tage` alt ist, mit Bot durch das Gateway. Erst mit `gilden.an`.
    """
    if not d.betrieb["gilden"]["an"]:
        return True
    if not z["ohne_bot"]:
        return d.discord_stand.bestaetigt(z["discord_guild_id"])
    grenze = d.uhr.jetzt() - timedelta(days=d.betrieb["gilden"]["ohne_bot_tage"])
    return z["discord_bestaetigt"] is not None and z["discord_bestaetigt"] > zeit_text(grenze)


def _frei_aktiv(z: Row) -> bool:
    """Mitgliedschaft freigegeben und Gilde aktiv (ohne Blick auf die Bestaetigung)."""
    return z["status"] == "frei" and z["gilde_status"] == "aktiv"


def freie(d: Dienste, c: Connection, mitglied_id: int) -> list[Row]:
    """Freie, von Discord bestaetigte Mitgliedschaften in aktiven Gilden: nur sie geben Zugang zu
    Gildendaten."""
    return [z for z in mitgliedschaften(c, mitglied_id) if _frei_aktiv(z) and _bestaetigt(d, z)]


def bestaetigung_faellig(d: Dienste, c: Connection, mitglied_id: int) -> bool:
    """Ob eine freie Mitgliedschaft in einer Gilde ohne Bot nur noch an einer abgelaufenen
    Bestaetigung haengt: dann muss sich die Person neu mit Discord anmelden.
    """
    return any(
        _frei_aktiv(z) and z["ohne_bot"] and not _bestaetigt(d, z)
        for z in mitgliedschaften(c, mitglied_id)
    )


def discord_gestoert(d: Dienste, c: Connection, mitglied_id: int) -> bool:
    """Ob eine freie Mitgliedschaft in einer Gilde mit Bot gerade unbestaetigt ist, weil das
    Bot-Gateway ausfaellt oder noch abgleicht: Gildenfunktionen dort gesperrt, App offen.
    """
    return any(
        _frei_aktiv(z) and not z["ohne_bot"] and not _bestaetigt(d, z)
        for z in mitgliedschaften(c, mitglied_id)
    )


def hat_gildenzugang(d: Dienste, c: Connection, mitglied: Mitglied) -> bool:
    """Konto nicht gesperrt und Betreiber oder in mindestens einer Gilde frei.

    Zaehlt auch, wenn nur die Gateway-Bestaetigung fehlt: Der Ausfall liegt nicht beim Nutzer,
    eigene Daten und Support bleiben erreichbar.
    """
    if mitglied.status != "aktiv":
        return False
    return mitglied.betreiber or any(
        _frei_aktiv(z) and (not z["ohne_bot"] or _bestaetigt(d, z))
        for z in mitgliedschaften(c, mitglied.id)
    )


def ohne_gilde_zugelassen(c: Connection, mitglied_id: int) -> bool:
    """Ob das Konto ohne freie Gilde arbeiten darf (`ohne_gilde.py`)."""
    zeile = c.execute(
        "SELECT ohne_gilde_seit FROM mitglieder WHERE id = ?", (mitglied_id,)
    ).fetchone()
    return zeile is not None and zeile["ohne_gilde_seit"] is not None


def hat_zugang(d: Dienste, c: Connection, mitglied: Mitglied) -> bool:
    """App-Zugang (Konto, Support, Live): wie `hat_gildenzugang`, dazu Konten, die ohne Gilde
    zugelassen sind. Gildendaten prueft jede Gilden-Route trotzdem selbst (`zugang`)."""
    if hat_gildenzugang(d, c, mitglied):
        return True
    return mitglied.status == "aktiv" and ohne_gilde_zugelassen(c, mitglied.id)


def bedingungen_offen(d: Dienste, c: Connection, mitglied: Mitglied) -> bool:
    """Ob das Konto die Nutzungsbedingungen noch annehmen muss, bevor es Gilden nutzt (mindestens
    Fassung `gilden.bedingungen_mindestens`, ab `ALTER_18_AB` mit 18-Haken). Nur mit `gilden.an`,
    nie fuer den Betreiber.
    """
    from coach_server import entscheidungen

    if mitglied.betreiber or not d.betrieb["gilden"]["an"]:
        return False
    zeile = c.execute(
        "SELECT text_version FROM entscheidungen WHERE mitglied_id = ? AND art = 'bedingungen' "
        "AND wert = 'an'",
        (mitglied.id,),
    ).fetchone()
    noetig = d.betrieb["gilden"]["bedingungen_mindestens"]
    if zeile is None or (zeile["text_version"] or 0) < noetig:
        return True
    return noetig >= entscheidungen.ALTER_18_AB and not entscheidungen.alter_bestaetigt(
        c, mitglied.id
    )


def standard_gilde(d: Dienste, c: Connection, mitglied: Mitglied) -> int | None:
    """Gilde fuer Anfragen ohne `X-Gilde` (Apps bis 0.1.16): die Heimat, sonst die freie mit der
    kleinsten Nummer; ohne freie Mitgliedschaft fuer den Betreiber die Heimat.
    """
    heimat = heimat_id(d, c)
    frei = [z["gilde_id"] for z in freie(d, c, mitglied.id)]
    if frei:
        return heimat if heimat in frei else frei[0]
    return heimat if mitglied.betreiber else None


def login_grund(d: Dienste, c: Connection, mitglied: Mitglied) -> str | None:
    """Warum sich ein aktives Konto neu anmelden soll, sonst None: `discord_pruefen` (Bestaetigung
    einer Gilde ohne Bot abgelaufen) oder `verwalter` (Gilde nach Sitzungsbeginn freigeschaltet).
    """
    if bestaetigung_faellig(d, c, mitglied.id):
        return "discord_pruefen"
    if gilden_antrag.antritt_offen(c, mitglied):
        return "verwalter"
    return None


def zugangsstatus(d: Dienste, c: Connection, mitglied: Mitglied) -> str:
    """Zugangsstatus fuer `/v1/hello`: gesperrt, login, ok oder wartet. `login` geht vor `ok`; ob
    wartet oder gesperrt, entscheidet die Mitgliedschaft in der Heimat (sonst die erste).
    """
    if mitglied.status != "aktiv":
        return "gesperrt"
    if login_grund(d, c, mitglied) is not None:
        return "login"
    if hat_gildenzugang(d, c, mitglied):
        return "ok"
    bezug = _bezug(d, c, mitglied.id)
    return "gesperrt" if bezug is not None and bezug["status"] == "gesperrt" else "wartet"


def _bezug(d: Dienste, c: Connection, mitglied_id: int) -> Row | None:
    """Die Mitgliedschaft, nach der `zugangsstatus` wartet oder gesperrt meldet: die Heimat,
    sonst die erste."""
    alle = mitgliedschaften(c, mitglied_id)
    heimat = heimat_id(d, c)
    return next((z for z in alle if z["gilde_id"] == heimat), alle[0] if alle else None)


def sperre(d: Dienste, c: Connection, mitglied: Mitglied) -> dict:
    """Art, Grund und Ende der Sperre fuer `/v1/hello`. Konto gesperrt: Grund und Ende vom
    Betreiber. Gilde gesperrt: ohne Grund und hoechstens bis `gesperrt_max_tage`.
    """
    if mitglied.status != "aktiv":
        return konto_sperre(c, mitglied.id)
    seit = text_zeit(_bezug(d, c, mitglied.id)["status_seit"])
    ende = seit + timedelta(days=d.betrieb["gilden"]["gesperrt_max_tage"])
    return {"art": "gilde", "grund": None, "bis": zeit_text(ende)}


def rolle_alt(d: Dienste, c: Connection, mitglied: Mitglied) -> str:
    """Rollenname wie vor Schema 12: admin (Betreiber), raidlead (Lead oder Verwalter der
    Standardgilde), sonst anfaenger. So bleiben Leitstand und Raid-Abend in alten Apps richtig."""
    if mitglied.betreiber:
        return "admin"
    if bedingungen_offen(d, c, mitglied):
        return "anfaenger"  # ohne angenommene Nutzungsbedingungen keine Lead-Funktionen
    rolle = {z["gilde_id"]: z["rolle"] for z in freie(d, c, mitglied.id)}
    return "raidlead" if rolle.get(standard_gilde(d, c, mitglied)) in LEAD_ROLLEN else "anfaenger"


def fuer_app(d: Dienste, c: Connection, mitglied: Mitglied) -> list[dict]:
    """Die Gilden fuer die Gildenwahl der App: je freie, bestaetigte Mitgliedschaft Nummer, Name,
    Rolle und offene Regeln, Verwalter-Namen als Kontakt und ob S3 gilt. Fremde Gilden erscheinen
    nie, auch nicht fuer den Betreiber.
    """
    from coach_server import rechte

    if bedingungen_offen(d, c, mitglied):
        return []
    jetzt = zeit_text(d.uhr.jetzt())
    return [
        {
            "id": z["gilde_id"],
            "name": z["gilde_name"],
            "rolle": z["rolle"],
            "regeln_offen": regeln_fehlen(z),
            "vereinbarung_neu": vereinbarung_neu(z),
            "verwalter": verwalter_namen(c, z["gilde_id"]),
            "s3": s3_ab(d, z["vereinbarung_version"]) and not s3_alter_fehlt(d, c, mitglied),
            "vereinbarung_fehlt": vereinbarung_fehlt(d, z["vereinbarung_version"]),
            "pausen": {
                r: p
                for r, p in rechte.eigene_pausen(c, mitglied.id, z["gilde_id"], jetzt).items()
                if r not in rechte.KONTO_RECHTE
            },
        }
        for z in freie(d, c, mitglied.id)
    ]


def zugang(
    d: Dienste,
    c: Connection,
    mitglied: Mitglied,
    gewuenscht: int | None,
    rolle_min: str,
    vereinbarung_egal: bool = False,
    bedingungen_egal: bool = False,
) -> Gildenzugang:
    """Die Gilde einer Anfrage mit Pruefung; sonst `ApiFehler`.

    `X-Gilde` muss eine aktive Gilde sein, in der das Konto frei ist, sonst 404 (fremde Gilden
    werden nicht verraten). Der Betreiber liest jede, schreibt nur mit eigener Mitgliedschaft.
    """
    frei = {z["gilde_id"]: z for z in freie(d, c, mitglied.id)}
    if gewuenscht is None:
        gewuenscht = standard_gilde(d, c, mitglied)
    if gewuenscht is not None and gewuenscht in frei:
        z = frei[gewuenscht]
        ergebnis = Gildenzugang(mitglied, gewuenscht, z["rolle"], regeln_fehlen(z))
        fehlt = not vereinbarung_egal and vereinbarung_fehlt(d, z["vereinbarung_version"])
    elif gewuenscht is not None and mitglied.betreiber and _aktiv(c, gewuenscht):
        ergebnis, fehlt = Gildenzugang(mitglied, gewuenscht, "betreiber"), False
    elif gewuenscht is None:
        # Keine freie Mitgliedschaft und keine Gilde genannt: es geht nur um den eigenen Stand.
        raise ApiFehler(403, "nicht_freigegeben")
    elif not any(
        z["gilde_id"] == gewuenscht and z["gilde_status"] == "aktiv"
        for z in mitgliedschaften(c, mitglied.id)
    ):
        raise ApiFehler(404, "nicht_gefunden")
    else:
        raise ApiFehler(403, "nicht_freigegeben")
    if rolle_min != "mitglied" and not ergebnis.mindestens(rolle_min):
        raise ApiFehler(403, "rolle_fehlt")
    if not bedingungen_egal and bedingungen_offen(d, c, mitglied):
        raise ApiFehler(403, "bedingungen_fehlen")
    if fehlt:
        raise ApiFehler(403, "vereinbarung_fehlt")
    if rolle_min == "verwalter" and not ergebnis.verwaltet:
        raise ApiFehler(403, "regeln_fehlen")
    return ergebnis


def lesbar(d: Dienste, c: Connection, mitglied: Mitglied, gilde_id: int) -> bool:
    """Ob das Konto Daten dieser Gilde lesen darf (wie `zugang` mit Rolle `mitglied`); fuer den
    Live-Kanal, dessen Verbindung an eine Gilde gebunden ist."""
    try:
        zugang(d, c, mitglied, gilde_id, "mitglied")
    except ApiFehler:
        return False
    return True


def _aktiv(c: Connection, gilde_id: int) -> bool:
    """Ob es die Gilde gibt und sie aktiv ist."""
    zeile = c.execute("SELECT status FROM gilden WHERE id = ?", (gilde_id,)).fetchone()
    return zeile is not None and zeile["status"] == "aktiv"


def aktive_discord_ids(c: Connection) -> dict[str, int]:
    """Discord-Server-ID -> Nummer aller aktiven Gilden (Schnitt mit der Serverliste beim Login)."""
    return {
        z["discord_guild_id"]: z["id"]
        for z in c.execute("SELECT id, discord_guild_id FROM gilden WHERE status = 'aktiv'")
    }


def anmeldung_abgleichen(
    d: Dienste,
    c: Connection,
    mitglied_id: int,
    discord_id: str,
    treffer: list[int],
    lead: Collection[int] = (),
    rollen_bekannt: Collection[int] = (),
    bestaetigt: str | None = None,
) -> Abgleich:
    """Nach einer Anmeldung: Mitgliedschaft in jeder aktiven Gilde, in der Discord die Person
    gezeigt hat; neu `wartet`, beendete beginnen neu, gesperrte bleiben gesperrt.

    Der benannte Verwalter wird bei der ersten Anmeldung frei. Mit `gilden.an` wird bei
    `automatisch` sofort frei.
    """
    from coach_server import gilden_rollen  # gilden_rollen nutzt `aendern` aus diesem Modul

    jetzt = zeit_text(d.uhr.jetzt())
    heimat = heimat_id(d, c)
    an = d.betrieb["gilden"]["an"]
    ergebnis = Abgleich()
    for gilde_id in treffer:
        vorher = c.execute(
            "SELECT status FROM mitgliedschaften WHERE gilde_id = ? AND mitglied_id = ?",
            (gilde_id, mitglied_id),
        ).fetchone()
        c.execute(
            "INSERT INTO mitgliedschaften (gilde_id, mitglied_id, seit, status_seit, rolle_seit, "
            "discord_bestaetigt) VALUES (?1, ?2, ?3, ?3, ?3, ?4) "
            "ON CONFLICT (gilde_id, mitglied_id) DO UPDATE SET "
            "discord_bestaetigt = MAX(COALESCE(discord_bestaetigt, ?4), ?4), "
            "status = CASE WHEN status = 'beendet' THEN 'wartet' ELSE status END, "
            "rolle = CASE WHEN status = 'beendet' THEN 'mitglied' ELSE rolle END, "
            "seit = CASE WHEN status = 'beendet' THEN ?3 ELSE seit END, "
            "status_seit = CASE WHEN status = 'beendet' THEN ?3 ELSE status_seit END, "
            "rolle_seit = CASE WHEN status = 'beendet' THEN ?3 ELSE rolle_seit END",
            (gilde_id, mitglied_id, jetzt, bestaetigt or jetzt),
        )
        if gilde_id == heimat:
            _heimat_vorrechte(d, c, gilde_id, mitglied_id, discord_id, jetzt)
        elif gilden_antrag.verwalter_antritt(d, c, gilde_id, discord_id):
            # Vom Discord-Admin benannt: frei und Verwalter, einmal je Zustimmung.
            c.execute(
                "UPDATE mitgliedschaften SET status = 'frei', status_seit = ?1, "
                "rolle = 'verwalter', rolle_seit = ?1 WHERE gilde_id = ?2 AND mitglied_id = ?3",
                (jetzt, gilde_id, mitglied_id),
            )
        if not an:
            continue
        zuordnung = c.execute("SELECT zuordnung FROM gilden WHERE id = ?", (gilde_id,)).fetchone()[
            "zuordnung"
        ]
        if zuordnung == "automatisch":
            c.execute(
                "UPDATE mitgliedschaften SET status = 'frei', status_seit = ? "
                "WHERE gilde_id = ? AND mitglied_id = ? AND status = 'wartet'",
                (jetzt, gilde_id, mitglied_id),
            )
        elif (vorher is None or vorher["status"] == "beendet") and c.execute(
            "SELECT status FROM mitgliedschaften WHERE gilde_id = ? AND mitglied_id = ?",
            (gilde_id, mitglied_id),
        ).fetchone()["status"] == "wartet":
            ergebnis.neu_wartend.append(gilde_id)
        if gilde_id in rollen_bekannt:
            aenderung = gilden_rollen.lead_setzen(d, c, gilde_id, mitglied_id, gilde_id in lead)
            if aenderung is not None:
                ergebnis.aenderungen.append(aenderung)
    return ergebnis


def _heimat_vorrechte(
    d: Dienste, c: Connection, gilde_id: int, mitglied_id: int, discord_id: str, jetzt: str
) -> None:
    """Betreiber und der Verwalter aus der Konfiguration sind in der Heimat sofort frei."""
    verwalter = (
        discord_id == d.konfig.heimat.verwalter_discord_id
        and not c.execute(
            "SELECT 1 FROM mitgliedschaften WHERE gilde_id = ? AND rolle = 'verwalter'", (gilde_id,)
        ).fetchone()
    )
    if discord_id not in d.konfig.admin_discord_ids and not verwalter:
        return
    c.execute(
        "UPDATE mitgliedschaften SET status = 'frei', status_seit = ? "
        "WHERE gilde_id = ? AND mitglied_id = ? AND status != 'frei'",
        (jetzt, gilde_id, mitglied_id),
    )
    if verwalter:
        c.execute(
            "UPDATE mitgliedschaften SET rolle = 'verwalter', rolle_seit = ?, "
            "regeln_version = NULL, regeln_am = NULL, regeln_sprache = NULL "
            "WHERE gilde_id = ? AND mitglied_id = ?",
            (jetzt, gilde_id, mitglied_id),
        )


def regeln_version(rolle: str) -> int | None:
    """Version der Regeln, die eine Rolle annimmt: Verwalter Teil C der Vereinbarung, Raid-Lead die
    "Regeln fuer Raid-Leads"; Mitglieder keine.
    """
    v = gilden_antrag.vereinbarung()
    return {"verwalter": v["version"], "raidlead": v["raidlead_regeln"]["version"]}.get(rolle)


def regeln_fehlen(zeile: Row) -> bool:
    """Ob in dieser Mitgliedschaft (Zeile mit `rolle` und `regeln_version`) Regeln fehlen."""
    soll = regeln_version(zeile["rolle"])
    return soll is not None and zeile["regeln_version"] != soll


def vereinbarung_neu(zeile: Row) -> bool:
    """Ob ein Verwalter eine aeltere Fassung der Gilden-Vereinbarung angenommen hat und die neue
    noch annehmen muss (App: Schritt "Neue Gilden-Vereinbarung"); erstmals Benannte nicht."""
    return (
        zeile["rolle"] == "verwalter"
        and zeile["regeln_version"] is not None
        and regeln_fehlen(zeile)
    )


def regeln_zeile(c: Connection, gilde_id: int, mitglied_id: int) -> Row | None:
    """Rolle und angenommene Regel-Version der Mitgliedschaft (None ohne Mitgliedschaft)."""
    return c.execute(
        "SELECT rolle, regeln_version FROM mitgliedschaften WHERE gilde_id = ? AND mitglied_id = ?",
        (gilde_id, mitglied_id),
    ).fetchone()


def regeln_offen(c: Connection, gilde_id: int, mitglied_id: int) -> bool:
    """Ob die Person ihre Regeln fuer ihre jetzige Rolle in dieser Gilde noch annehmen muss."""
    z = regeln_zeile(c, gilde_id, mitglied_id)
    return z is None or regeln_fehlen(z)


def austritte(d: Dienste, c: Connection, mitglied_id: int, ohne: list[int]) -> list[Aenderung]:
    """Austritt beim Login: In Gilden, in denen Discord die Person sicher nicht mehr zeigt (`ohne`),
    endet eine wartende oder freie Mitgliedschaft. Eine gesperrte bleibt, sonst hoebe Austreten
    und Wiederkommen die Sperre auf.
    """
    ergebnis = []
    for gilde_id in ohne:
        zeile = c.execute(
            "SELECT status FROM mitgliedschaften WHERE gilde_id = ? AND mitglied_id = ?",
            (gilde_id, mitglied_id),
        ).fetchone()
        if zeile is not None and zeile["status"] in ("wartet", "frei"):
            ergebnis.append(aendern(d, c, gilde_id, mitglied_id, status="beendet"))
    return ergebnis


@dataclass(frozen=True)
class Aenderung:
    """Was `aendern` getan hat: alter und neuer Stand der Mitgliedschaft."""

    gilde_id: int
    mitglied_id: int
    status_alt: str
    status_neu: str
    rolle_alt: str
    rolle_neu: str

    @property
    def lead_verloren(self) -> bool:
        """Ob das Konto aufgehoert hat, in dieser Gilde ein freier Lead zu sein."""
        vorher = self.status_alt == "frei" and self.rolle_alt in LEAD_ROLLEN
        nachher = self.status_neu == "frei" and self.rolle_neu in LEAD_ROLLEN
        return vorher and not nachher

    @property
    def ausgeschieden(self) -> bool:
        """Ob das Konto die Gilde verlassen hat oder dort gesperrt wurde (Anmeldungen fuer offene
        Termine gehen dann mit, Plan Raid-Anmeldung 10)."""
        aus = ("gesperrt", "beendet")
        return self.status_neu in aus and self.status_alt not in aus

    @property
    def verwalter_verloren(self) -> bool:
        """Ob das Konto aufgehoert hat, in dieser Gilde freier Verwalter zu sein."""
        vorher = self.status_alt == "frei" and self.rolle_alt == "verwalter"
        return vorher and not (self.status_neu == "frei" and self.rolle_neu == "verwalter")

    @property
    def verringert(self) -> bool:
        """Ob Rechte weniger geworden sind oder eine Anmeldung abgelehnt ist (dann gehoert die
        Aenderung in die Entzugsliste: beendet oder gesperrt)."""
        status_weniger = self.status_alt in ("frei", "wartet") and self.status_neu in (
            "gesperrt",
            "beendet",
        )
        return status_weniger or RANG[self.rolle_neu] < RANG[self.rolle_alt]


@dataclass
class Abgleich:
    """Was `anmeldung_abgleichen` getan hat: Verringerungen (Wirkung nach dem Speichern) und
    Gilden, in denen die Person neu auf Freischaltung wartet (Glocke der Verwalter)."""

    aenderungen: list[Aenderung] = field(default_factory=list)
    neu_wartend: list[int] = field(default_factory=list)


def betreiber_ids(d: Dienste, c: Connection) -> list[int]:
    """Aktive Konten der Betreiber (`ADMIN_DISCORD_IDS`), nach Nummer."""
    ids = d.konfig.admin_discord_ids
    return [
        z["id"]
        for z in c.execute(
            "SELECT id, discord_id FROM mitglieder WHERE status = 'aktiv' ORDER BY id"
        )
        if z["discord_id"] in ids
    ]


def discord_sprache(d: Dienste, c: Connection, gilde_id: int) -> str:
    """Sprache der Gilde im Discord (Posts, Bilder, Nachrichten des Bots): `gilden.sprache`, solange
    sie angeboten ist, sonst Deutsch.
    """
    z = c.execute("SELECT sprache FROM gilden WHERE id = ?", (gilde_id,)).fetchone()
    return sprache.der_gilde(z["sprache"] if z else None, d.betrieb)


def discord_admin(c: Connection, gilde_id: int) -> tuple[str | None, int | None]:
    """Discord-ID des Admins, der der Anmeldung der Gilde zugestimmt hat, und sein aktives Konto
    (None, wenn er keins hat)."""
    z = c.execute(
        "SELECT z.discord_id, m.id FROM gilden_zustimmungen z LEFT JOIN mitglieder m "
        "ON m.discord_id = z.discord_id AND m.status = 'aktiv' WHERE z.gilde_id = ?",
        (gilde_id,),
    ).fetchone()
    return (z[0], z[1]) if z else (None, None)


def verwalter_namen(c: Connection, gilde_id: int) -> list[str]:
    """Discord-Namen der freien Verwalter der Gilde, nach Nummer (Kontakt der Gilde als
    Mitverantwortliche, Art. 26 Abs. 2 DSGVO).
    """
    return [
        z["name"]
        for z in c.execute(
            "SELECT m.name FROM mitgliedschaften s JOIN mitglieder m ON m.id = s.mitglied_id "
            "WHERE s.gilde_id = ? AND s.rolle = 'verwalter' AND s.status = 'frei' "
            "AND m.status = 'aktiv' ORDER BY s.mitglied_id",
            (gilde_id,),
        )
    ]


def verwalter_ids(c: Connection, gilde_id: int) -> list[int]:
    """Freie Verwalter der Gilde (nur sie koennen freischalten), nach Nummer."""
    return [
        z["mitglied_id"]
        for z in c.execute(
            "SELECT s.mitglied_id FROM mitgliedschaften s "
            "JOIN mitglieder m ON m.id = s.mitglied_id WHERE s.gilde_id = ? "
            "AND s.rolle = 'verwalter' AND s.status = 'frei' "
            "AND m.status = 'aktiv' ORDER BY s.mitglied_id",
            (gilde_id,),
        )
    ]


def aendern(
    d: Dienste,
    c: Connection,
    gilde_id: int,
    mitglied_id: int,
    status: str | None = None,
    rolle: str | None = None,
    nur_wenn: str | None = None,
    zeit: str | None = None,
) -> Aenderung:
    """Setzt Status und/oder Rolle einer Mitgliedschaft in der laufenden Transaktion; ohne
    Mitgliedschaft 404. `nur_wenn` prueft den Status in derselben Transaktion (sonst 409).
    Verringerungen kommen in die Entzugsliste.
    """
    from coach_server import loeschliste

    zeile = c.execute(
        "SELECT status, rolle FROM mitgliedschaften WHERE gilde_id = ? AND mitglied_id = ?",
        (gilde_id, mitglied_id),
    ).fetchone()
    if zeile is None:
        raise ApiFehler(404, "nicht_gefunden")
    if nur_wenn is not None and zeile["status"] != nur_wenn:
        raise ApiFehler(409, "schon_entschieden")
    neu_status = status or zeile["status"]
    neu_rolle = "mitglied" if neu_status == "beendet" else (rolle or zeile["rolle"])
    jetzt = zeit or zeit_text(d.uhr.jetzt())
    if neu_rolle == "verwalter" and zeile["rolle"] != "verwalter":
        # Mehrere Verwalter, aber nicht beliebig viele.
        anzahl = c.execute(
            "SELECT COUNT(*) FROM mitgliedschaften WHERE gilde_id = ? AND rolle = 'verwalter'",
            (gilde_id,),
        ).fetchone()[0]
        if anzahl >= d.betrieb["gilden"]["verwalter_max"]:
            raise ApiFehler(409, "zu_viele_verwalter")
    if neu_status != zeile["status"]:
        c.execute(
            "UPDATE mitgliedschaften SET status = ?, status_seit = ? "
            "WHERE gilde_id = ? AND mitglied_id = ?",
            (neu_status, jetzt, gilde_id, mitglied_id),
        )
    if neu_rolle != zeile["rolle"]:
        # Neue Rolle, neue Regeln: Wer Verwalter oder Raid-Lead wird, nimmt seine Regeln selbst an,
        # bevor die Rechte wirken.
        c.execute(
            "UPDATE mitgliedschaften SET rolle = ?, rolle_seit = ?, rolle_quelle = 'app', "
            "regeln_version = NULL, regeln_am = NULL, regeln_sprache = NULL, "
            "lead_abgegeben = NULL WHERE gilde_id = ? AND mitglied_id = ?",
            (neu_rolle, jetzt, gilde_id, mitglied_id),
        )
    ergebnis = Aenderung(
        gilde_id, mitglied_id, zeile["status"], neu_status, zeile["rolle"], neu_rolle
    )
    if ergebnis.ausgeschieden:
        from coach_server import termine

        person = c.execute(
            "SELECT discord_id FROM mitglieder WHERE id = ?", (mitglied_id,)
        ).fetchone()
        termine.austritt(c, gilde_id, person["discord_id"], jetzt)
    if ergebnis.verringert and zeit is None:
        loeschliste.eintragen(
            d,
            c,
            mitglied_id,
            "mitgliedschaft",
            gilde_id=gilde_id,
            status=neu_status,
            rolle=neu_rolle,
        )
    return ergebnis


async def nach_aenderung(d: Dienste, aenderung: Aenderung) -> None:
    """Wirkung nach dem Speichern: Abende eines Leads enden, Verbindungen lesen Rechte neu. Ein
    Lead, der seine Rolle oder Gilde verliert, beendet seinen Abend sofort.
    """
    from coach_server import abende, gilden_verwaltung, termine

    if aenderung.lead_verloren:
        await abende.beenden_fuer(d, aenderung.mitglied_id, aenderung.gilde_id)
    if aenderung.ausgeschieden:
        await termine.gilde_melden(d, aenderung.gilde_id)
    if aenderung.verwalter_verloren:
        await gilden_verwaltung.verwalter_weg(d, aenderung.gilde_id, aenderung.mitglied_id)
    await zugang_neu(d, aenderung.mitglied_id)


async def zugang_neu(d: Dienste, mitglied_id: int) -> None:
    """Nach einer gespeicherten Rechteaenderung: offene Verbindungen lesen die Rechte neu, die App
    fragt ihren Zugang neu ab, der Leitstand sieht den neuen Stand."""
    await d.live.rechte_neu_lesen(mitglied_id)
    await d.live.an_mitglied(mitglied_id, {"v": 1, "typ": "zugang"})
    await d.live.mitglied_geaendert(mitglied_id)


def _grenze(d: Dienste, tage: int) -> str:
    """Zeitpunkt `tage` vor jetzt als Text."""
    return zeit_text(d.uhr.jetzt() - timedelta(days=tage))


def fristen_anwenden(d: Dienste) -> dict:
    """Aufraeumlauf der Gildendaten nach den Fristen in `betrieb.json` `gilden`. Gilden werden samt
    allem geloescht, ihre Zustimmung vorher ins Nachweisarchiv.

    Konten mit nur wartenden Mitgliedschaften gehen mit, ausser sie sind ohne Gilde zugelassen.
    """
    g = d.betrieb["gilden"]
    jetzt = d.uhr.jetzt()
    jetzt_text = zeit_text(jetzt)
    ergebnis = {}
    with d.db.verbinden() as c:
        wartet = _grenze(d, g["wartet_tage"])
        # Wer nur wartete, verliert mit der Mitgliedschaft auch das Konto; die Meldung mit dem Namen
        # geht sofort. Wer ohne Gilde zugelassen ist, behaelt sein Konto.
        nur_wartend = (
            "SELECT m.id FROM mitglieder m WHERE m.erstellt < :grenze AND m.status = 'aktiv' "
            "AND m.ohne_gilde_seit IS NULL AND EXISTS (SELECT 1 FROM "
            "mitgliedschaften s WHERE s.mitglied_id = m.id AND s.status = 'wartet' AND "
            "s.status_seit < :grenze) AND NOT EXISTS (SELECT 1 FROM mitgliedschaften s WHERE "
            "s.mitglied_id = m.id AND NOT (s.status = 'wartet' AND s.status_seit < :grenze))"
        )
        konten = [
            z["id"]
            for z in c.execute(nur_wartend, {"grenze": wartet})
            if not _ist_betreiber(d, c, z["id"])
        ]
        c.executemany(
            "UPDATE bot_nachrichten SET sofort = 1 WHERE mitglied_id = ?", [(k,) for k in konten]
        )
        c.executemany("DELETE FROM mitglieder WHERE id = ?", [(k,) for k in konten])
        ergebnis["konten_wartend"] = len(konten)
        c.execute(
            "UPDATE bot_nachrichten SET sofort = 1 WHERE art = 'anmeldung' AND EXISTS (SELECT 1 "
            "FROM mitgliedschaften s WHERE s.mitglied_id = bot_nachrichten.mitglied_id AND "
            "s.gilde_id = bot_nachrichten.gilde_id AND s.status = 'wartet' AND s.status_seit < ?)",
            (wartet,),
        )
        weg = 0
        for status, tage in (
            ("wartet", g["wartet_tage"]),
            ("gesperrt", g["gesperrt_max_tage"]),
            ("beendet", g["beendet_tage"]),
        ):
            weg += c.execute(
                "DELETE FROM mitgliedschaften WHERE status = ? AND status_seit < ?",
                (status, _grenze(d, tage)),
            ).rowcount
        ergebnis["mitgliedschaften"] = weg
        r = g["raidlead"]
        c.execute(
            "UPDATE tickets SET status = 'erledigt', erledigt_am = ?, aktualisiert = ? "
            "WHERE art = 'raidlead' AND status != 'erledigt' AND aktualisiert < ?",
            (jetzt_text, jetzt_text, _grenze(d, r["offen_max_tage"])),
        )
        ergebnis["raidlead_fragen"] = c.execute(
            "DELETE FROM tickets WHERE art = 'raidlead' AND ((status = 'erledigt' AND "
            "erledigt_am < ?) OR erstellt < ?)",
            (_grenze(d, r["erledigt_tage"]), _grenze(d, r["max_tage"])),
        ).rowcount
        c.execute(
            "UPDATE gilden SET status = 'beendet', status_seit = ? "
            "WHERE status = 'pausiert' AND status_seit < ?",
            (jetzt_text, _grenze(d, g["pausiert_max_tage"])),
        )
        # Bot-Zeilen der Gilde: Nachricht sofort loeschen, Bezug zur Gilde loesen.
        c.execute(
            "UPDATE bot_nachrichten SET sofort = 1, gilde_id = NULL WHERE gilde_id IN "
            "(SELECT id FROM gilden WHERE status = 'beendet')"
        )
        ergebnis.update(gilden_antrag.fristen(d, c))
        c.execute(REGELN_ARCHIVIEREN + "g.status = 'beendet'", (jetzt_text,))
        ergebnis["gilden"] = c.execute("DELETE FROM gilden WHERE status = 'beendet'").rowcount
        # Ende im Jahr J: aufbewahrt bis 31.12. des Jahres J + nachweise_jahre.
        erstes_behalten = jetzt.year - g["nachweise_jahre"]
        ergebnis["nachweise"] = c.execute(
            "DELETE FROM nachweise WHERE ende < ?", (f"{erstes_behalten:04d}-01-01",)
        ).rowcount
    return ergebnis


def _ist_betreiber(d: Dienste, c: Connection, mitglied_id: int) -> bool:
    """Ob das Konto ein Betreiber ist (seine Anmeldung laeuft nie ab)."""
    zeile = c.execute("SELECT discord_id FROM mitglieder WHERE id = ?", (mitglied_id,)).fetchone()
    return zeile is not None and zeile["discord_id"] in d.konfig.admin_discord_ids


# Angenommene Verwalter-Regeln ins Nachweisarchiv; die Bedingung haengt der Aufrufer an.
REGELN_ARCHIVIEREN = (
    "INSERT INTO nachweise (art, discord_id, name, gilde_discord_id, gilde_name, version, "
    "sprache, beginn, ende) SELECT 'regeln_verwalter', m.discord_id, m.name, g.discord_guild_id, "
    "g.name, s.regeln_version, s.regeln_sprache, s.regeln_am, ? FROM mitgliedschaften s "
    "JOIN mitglieder m ON m.id = s.mitglied_id JOIN gilden g ON g.id = s.gilde_id "
    "WHERE s.rolle = 'verwalter' AND s.regeln_version IS NOT NULL AND "
)


def nachweis_archivieren(c: Connection, mitglied_id: int, ende: str) -> int:
    """Vor dem Loeschen eines Kontos: angenommene Verwalter-Regeln ins Nachweisarchiv."""
    return c.execute(REGELN_ARCHIVIEREN + "s.mitglied_id = ?", (ende, mitglied_id)).rowcount

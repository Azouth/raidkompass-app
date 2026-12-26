"""Gilde anmelden: Antrag, Zustimmung des Discord-Admins, Bestaetigung durch den Betreiber.

Der Admin bekommt einen Link (256 Bit, nur als Pruefsumme gespeichert), nimmt die Vereinbarung
an, benennt den Verwalter und fuegt den Bot hinzu. Die Gilde entsteht erst, wenn die
Token-Antwort genau diesen Server nennt; dann macht der Betreiber sie `aktiv`.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import timedelta
from sqlite3 import Connection, IntegrityError, Row
from typing import TYPE_CHECKING

from coach_server.anmeldung import Mitglied, hash_von
from coach_server.dienste import ApiFehler, Dienste
from coach_server.eingabe import name_bereinigen
from coach_server.sprache import STANDARD, rechtstext
from coach_server.uhr import zeit_text

if TYPE_CHECKING:
    # Nur fuer Typen: gilden_discord haengt ueber konfig an zugriff und damit an gilden.
    from coach_server.gilden_discord import Anmeldung


def vereinbarung() -> dict:
    """Die geltende (deutsche) Gilden-Vereinbarung mit ihrer Version, aus derselben Quelle wie die
    Seiten (`sprache.rechtstext`): so ist die gezeigte Fassung immer die gepruefte."""
    return rechtstext("gilden_vereinbarung", STANDARD)[0]


def _cfg(d: Dienste) -> dict:
    return d.betrieb["gilden"]["antrag"]


def _jetzt(d: Dienste) -> str:
    return zeit_text(d.uhr.jetzt())


def _spur(c: Connection, d: Dienste, art: str, antrag_id=None, gilde_id=None, betreiber=None):
    """Ein Eintrag der Pruefspur, nur Nummern."""
    c.execute(
        "INSERT INTO gilden_spur (art, antrag_id, gilde_id, betreiber_id, zeit) "
        "VALUES (?, ?, ?, ?, ?)",
        (art, antrag_id, gilde_id, betreiber, _jetzt(d)),
    )


def vereinbarung_teil(text: dict, buchstabe: str) -> dict:
    """Abschnitt "Teil <buchstabe>: ..." der Gilden-Vereinbarung (englisch "Part ...")."""
    return next(a for a in text["abschnitte"] if a["titel"].split(":")[0].split()[-1] == buchstabe)


# ------------------------------------------------------------------ Vorgaenge (Discord-Anmeldung)


def vorgang_anlegen(
    d: Dienste, art: str, antrag_id: int | None = None, sprache: str = STANDARD
) -> tuple[str, str]:
    """Neuer Vorgang fuer eine Discord-Anmeldung: (state, PKCE-Verifier). `sprache`: die der
    Seite, auf der er begann; der Rueckweg von Discord zeigt seine Seiten darin."""
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    bis = d.uhr.jetzt() + timedelta(minutes=_cfg(d)["vorgang_min"])
    with d.db.verbinden() as c:
        c.execute(
            "INSERT INTO gilden_vorgaenge (state_hash, art, pkce_verifier, antrag_id, laeuft_ab, "
            "sprache) VALUES (?, ?, ?, ?, ?, ?)",
            (hash_von(state), art, verifier, antrag_id, zeit_text(bis), sprache),
        )
    return state, verifier


def vorgang_zu_state(d: Dienste, state: str) -> Row | None:
    """Offener Vorgang zum OAuth-state; ein state gilt nur einmal (er wird hier verbraucht)."""
    with d.db.verbinden() as c:
        zeile = c.execute(
            "SELECT * FROM gilden_vorgaenge WHERE state_hash = ? AND laeuft_ab > ?",
            (hash_von(state or ""), _jetzt(d)),
        ).fetchone()
        if zeile is not None:
            # Neuer, unbekannter state: derselbe Rueckweg laesst sich nicht wiederholen.
            c.execute(
                "UPDATE gilden_vorgaenge SET state_hash = ? WHERE state_hash = ?",
                (hash_von(secrets.token_urlsafe(32)), zeile["state_hash"]),
            )
    return zeile


def vorgang_schritt(
    d: Dienste, vorgang: Row, discord_id: str, name: str, nachweis: str | None = None
) -> tuple[str, str]:
    """Haengt die Discord-Identitaet an den Vorgang; gibt (Formularwert, Server-Schluessel) zurueck.
    Der Formularwert steht nur in der naechsten Seite, der Schluessel nur auf dem Server.
    """
    schritt, schluessel = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    with d.db.verbinden() as c:
        c.execute(
            "UPDATE gilden_vorgaenge SET schritt_hash = ?, schluessel = ?, ident_discord_id = ?, "
            "ident_name = ?, nachweis = ? WHERE pkce_verifier = ?",
            (
                hash_von(schritt),
                schluessel,
                discord_id,
                name_bereinigen(name, d.betrieb["name_max"]),
                nachweis,
                vorgang["pkce_verifier"],
            ),
        )
    return schritt, schluessel


def vorgang_zu_schritt(d: Dienste, schritt: str, art: str) -> Row | None:
    """Vorgang zum Formularwert der Seite, nicht abgelaufen und von der erwarteten Art."""
    with d.db.verbinden() as c:
        return c.execute(
            "SELECT * FROM gilden_vorgaenge WHERE schritt_hash = ? AND art = ? AND laeuft_ab > ?",
            (hash_von(schritt or ""), art, _jetzt(d)),
        ).fetchone()


def vorgang_loeschen(d: Dienste, vorgang: Row) -> None:
    """Beendet einen Vorgang (einmal nutzbar)."""
    with d.db.verbinden() as c:
        c.execute(
            "DELETE FROM gilden_vorgaenge WHERE pkce_verifier = ?", (vorgang["pkce_verifier"],)
        )


def vorgang_zum_bot(d: Dienste, vorgang: Row, verwalter: str, fassung: int) -> tuple[str, str]:
    """Nach dem Zustimmungsformular: derselbe Vorgang wird der Bot-Schritt mit neuem state. Er merkt
    sich die Fassung der Vereinbarung, die der Admin bestaetigt hat.
    """
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    with d.db.verbinden() as c:
        c.execute(
            "UPDATE gilden_vorgaenge SET art = 'bot', state_hash = ?, pkce_verifier = ?, "
            "schritt_hash = NULL, verwalter = ?, fassung = ? WHERE pkce_verifier = ?",
            (hash_von(state), verifier, verwalter, fassung, vorgang["pkce_verifier"]),
        )
    return state, verifier


# ------------------------------------------------------------------ Antrag


def stempel(schluessel: str, server_id: str, name: str) -> str:
    """Beglaubigung einer angebotenen Wahl (Server und Name) mit dem Schluessel des Vorgangs."""
    return hmac.new(
        schluessel.encode(), f"{server_id}\n{name}".encode(), hashlib.sha256
    ).hexdigest()


def _belegt(c: Connection, jetzt: str) -> set[str]:
    """Server, die schon Gilde sind (jeder Status) oder einen gueltigen offenen Antrag haben."""
    return {z[0] for z in c.execute("SELECT discord_guild_id FROM gilden")} | {
        z[0]
        for z in c.execute(
            "SELECT discord_guild_id FROM gilden_antraege WHERE status = 'offen' AND "
            "link_ablauf > ?",
            (jetzt,),
        )
    }


def waehlbar(d: Dienste, anmeldung: Anmeldung) -> list[tuple[str, str, bool]]:
    """Server der Person, fuer die ein Antrag moeglich ist: (Nummer, Name, selbst Besitzer oder
    Admin). Die eigenen Admin-Server stehen vorn (wer selbst Admin ist, fuehrt es direkt zu
    Ende), sonst nach Name.
    """
    with d.db.verbinden() as c:
        belegt = _belegt(c, _jetzt(d))
    return sorted(
        (
            (s, info.name, info.nachweis is not None)
            for s, info in anmeldung.server.items()
            if s not in belegt
        ),
        key=lambda server: (not server[2], server[1].casefold(), server[0]),
    )


def antrag_anlegen(d: Dienste, vorgang: Row, server_id: str, name: str) -> str:
    """Legt den Antrag an und gibt den Link-Wert zurueck (steht nur in der Antwortseite).

    Fehler (`ApiFehler`): `zu_viele` (je Konto und Tag oder insgesamt offen), `belegt` (Server
    ist schon Gilde oder hat einen offenen Antrag).
    """
    cfg = _cfg(d)
    jetzt = _jetzt(d)
    link = secrets.token_urlsafe(32)
    tag = zeit_text(d.uhr.jetzt() - timedelta(days=1))
    with d.db.verbinden() as c:
        c.execute(
            "DELETE FROM gilden_vorgaenge WHERE pkce_verifier = ?", (vorgang["pkce_verifier"],)
        )
        eigene = c.execute(
            "SELECT COUNT(*) FROM gilden_antraege WHERE discord_id = ? AND erstellt > ?",
            (vorgang["ident_discord_id"], tag),
        ).fetchone()[0]
        offen = c.execute(
            "SELECT COUNT(*) FROM gilden_antraege WHERE status = 'offen' AND link_ablauf > ?",
            (jetzt,),
        ).fetchone()[0]
        if eigene >= cfg["je_tag"] or offen >= cfg["offen_max"]:
            raise ApiFehler(429, "zu_viele")
        if server_id in _belegt(c, jetzt):
            raise ApiFehler(409, "belegt")
        # Ein abgelaufener offener Antrag blockiert den Server nicht laenger.
        c.execute(
            "DELETE FROM gilden_antraege WHERE discord_guild_id = ? AND status = 'offen'",
            (server_id,),
        )
        bis = d.uhr.jetzt() + timedelta(days=cfg["link_tage"])
        lauf = c.execute(
            "INSERT INTO gilden_antraege (discord_guild_id, gilde_name, discord_id, name, "
            "erstellt, link_hash, link_ablauf) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                server_id,
                name_bereinigen(name, 100),
                vorgang["ident_discord_id"],
                vorgang["ident_name"],
                jetzt,
                hash_von(link),
                zeit_text(bis),
            ),
        )
        _spur(c, d, "angefragt", antrag_id=lauf.lastrowid)
    return link


def antrag_zu_link(d: Dienste, link: str) -> Row | None:
    """Offener Antrag mit gueltigem Link, sonst None (abgelaufen, schon zugestimmt, unbekannt)."""
    with d.db.verbinden() as c:
        zeile = c.execute(
            "SELECT * FROM gilden_antraege WHERE link_hash = ? AND status = 'offen' AND "
            "link_ablauf > ?",
            (hash_von(link or ""), _jetzt(d)),
        ).fetchone()
    return zeile


def antrag_lesen(d: Dienste, antrag_id: int) -> Row | None:
    """Offener Antrag nach Nummer, wenn sein Link noch gilt."""
    with d.db.verbinden() as c:
        return c.execute(
            "SELECT * FROM gilden_antraege WHERE id = ? AND status = 'offen' AND link_ablauf > ?",
            (antrag_id, _jetzt(d)),
        ).fetchone()


# ------------------------------------------------------------------ Zustimmung


def zustimmen(d: Dienste, vorgang: Row, anmeldung: Anmeldung) -> tuple[int, Row]:
    """Nach dem Bot-Schritt: legt die Gilde (`zugestimmt`) und die Zustimmung an, mit der Fassung,
    die der Admin bestaetigt hat. Gibt (Gildennummer, Antrag) zurueck, sonst `ApiFehler`.
    """
    antrag = antrag_lesen(d, vorgang["antrag_id"])
    if antrag is None:
        raise ApiFehler(410, "abgelaufen")
    fassung = vorgang["fassung"]
    if fassung != vereinbarung()["version"]:
        raise ApiFehler(409, "neue_fassung")
    if anmeldung.bot_server is None or anmeldung.bot_server[0] != antrag["discord_guild_id"]:
        raise ApiFehler(409, "falscher_server")
    if anmeldung.discord_id != vorgang["ident_discord_id"]:
        raise ApiFehler(403, "andere_person")
    server = anmeldung.server.get(antrag["discord_guild_id"])
    if server is None or server.nachweis is None:
        raise ApiFehler(403, "kein_admin")
    selbst = vorgang["verwalter"] == "selbst"
    verwalter = (
        (anmeldung.discord_id, vorgang["ident_name"])
        if selbst
        else (antrag["discord_id"], antrag["name"])
    )
    jetzt = _jetzt(d)
    name = name_bereinigen(anmeldung.bot_server[1] or antrag["gilde_name"], 100)
    try:
        with d.db.verbinden() as c:
            lauf = c.execute(
                # Neue Gilden schalten selbst frei (Art. 25 DSGVO): `automatisch` hiesse, jeder auf
                # dem Discord-Server saehe die Gildendaten. Discord der Gilde in der Sprache der
                # Zustimmungsseite.
                "INSERT INTO gilden (discord_guild_id, name, status, status_seit, zuordnung, "
                "vereinbarung_version, sprache) "
                "VALUES (?, ?, 'zugestimmt', ?, 'freischalten', ?, ?)",
                (antrag["discord_guild_id"], name, jetzt, fassung, vorgang["sprache"]),
            )
            gilde_id = lauf.lastrowid
            c.execute(
                "INSERT INTO gilden_zustimmungen (gilde_id, discord_id, name, zeit, version, "
                "sprache, nachweis, versichert, eu, verwalter_discord_id, verwalter_name) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 1, 1, ?, ?)",
                (
                    gilde_id,
                    anmeldung.discord_id,
                    vorgang["ident_name"],
                    jetzt,
                    fassung,
                    # Nachweis: die Sprache, in der die Zustimmungsseite die Vereinbarung zeigte.
                    rechtstext("gilden_vereinbarung", vorgang["sprache"])[1],
                    server.nachweis,
                    *verwalter,
                ),
            )
            c.execute(
                "UPDATE gilden_antraege SET status = 'zugestimmt', gilde_id = ? WHERE id = ?",
                (gilde_id, antrag["id"]),
            )
            c.execute(
                "DELETE FROM gilden_vorgaenge WHERE pkce_verifier = ?", (vorgang["pkce_verifier"],)
            )
            _spur(c, d, "zugestimmt", antrag_id=antrag["id"], gilde_id=gilde_id)
    except IntegrityError as fehler:
        raise ApiFehler(409, "belegt") from fehler
    return gilde_id, antrag


def verwalter_antritt(d: Dienste, c: Connection, gilde_id: int, discord_id: str) -> bool:
    """Bei der Anmeldung: tritt die benannte Person das Verwalteramt an? Nur einmal je Zustimmung
    und nur, solange die Gilde keinen Verwalter hat. Hat der Discord-Admin sich selbst benannt,
    gilt Teil C der Vereinbarung als angenommen.
    """
    zustimmung = c.execute(
        "SELECT * FROM gilden_zustimmungen WHERE gilde_id = ? AND verwalter_discord_id = ? AND "
        "verwalter_seit IS NULL",
        (gilde_id, discord_id),
    ).fetchone()
    if (
        zustimmung is None
        or c.execute(
            "SELECT 1 FROM mitgliedschaften WHERE gilde_id = ? AND rolle = 'verwalter'", (gilde_id,)
        ).fetchone()
    ):
        return False
    jetzt = _jetzt(d)
    c.execute(
        "UPDATE gilden_zustimmungen SET verwalter_seit = ? WHERE gilde_id = ?", (jetzt, gilde_id)
    )
    selbst = zustimmung["discord_id"] == discord_id
    c.execute(
        "UPDATE mitgliedschaften SET regeln_version = ?, regeln_am = ?, regeln_sprache = ? "
        "WHERE gilde_id = ? AND mitglied_id = (SELECT id FROM mitglieder WHERE discord_id = ?)",
        (
            zustimmung["version"] if selbst else None,
            zustimmung["zeit"] if selbst else None,
            zustimmung["sprache"] if selbst else None,
            gilde_id,
            discord_id,
        ),
    )
    return True


def antritt_offen(c: Connection, mitglied: Mitglied) -> bool:
    """Ob das Konto Verwalter einer aktiven Gilde ohne Verwalter ist, die der Betreiber erst nach
    Sitzungsbeginn bestaetigt hat. Dann muss es sich neu anmelden, weil erst die Anmeldung die
    Gilde zeigt und das Amt antritt.
    """
    return (
        c.execute(
            "SELECT 1 FROM gilden_zustimmungen z JOIN gilden g ON g.id = z.gilde_id "
            "JOIN sitzungen s ON s.token_hash = ? AND s.mitglied_id = ? "
            "WHERE z.verwalter_discord_id = ? AND z.verwalter_seit IS NULL "
            "AND g.status = 'aktiv' AND g.bestaetigt_am > s.erstellt AND NOT EXISTS "
            "(SELECT 1 FROM mitgliedschaften m WHERE m.gilde_id = g.id AND m.rolle = 'verwalter')",
            (mitglied.token_hash, mitglied.id, mitglied.discord_id),
        ).fetchone()
        is not None
    )


# ------------------------------------------------------------------ Betreiber


def uebersicht(d: Dienste) -> dict:
    """Admin-Uebersicht fuer den Betreiber: offene Antraege, jede Gilde mit Status, Zustimmung und
    App-Mitgliedern, dazu kontoweite Pausen.
    """
    jetzt = _jetzt(d)
    with d.db.verbinden() as c:
        antraege = [
            {
                "id": z["id"],
                "server": z["gilde_name"],
                "anfragender": z["name"],
                "erstellt": z["erstellt"],
                "link_ablauf": z["link_ablauf"],
            }
            for z in c.execute(
                "SELECT * FROM gilden_antraege WHERE status = 'offen' AND link_ablauf > ? "
                "ORDER BY erstellt",
                (jetzt,),
            )
        ]
        from coach_server import gilden_verwaltung, rechte

        heimat = c.execute(
            "SELECT id FROM gilden WHERE discord_guild_id = ?", (d.konfig.heimat.discord_guild_id,)
        ).fetchone()
        # Kontoweite Pausen (Hilfe und Tickets) je Person, fuer die Rechte im Admin-Reiter.
        konto_pausen: dict[int, dict] = {}
        for z in c.execute(
            "SELECT * FROM rechte_pausen WHERE gilde_id IS NULL AND (bis IS NULL OR bis > ?)",
            (jetzt,),
        ):
            konto_pausen.setdefault(z["mitglied_id"], {})[z["recht"]] = {
                "bis": z["bis"],
                "grund": z["grund"],
                "von": z["von_rolle"],
            }
        gilden = []
        for g in c.execute(
            "SELECT g.*, z.name AS zugestimmt_von, z.zeit AS zugestimmt_am, z.version, "
            "z.nachweis, z.verwalter_name, a.name AS anfragender FROM gilden g "
            "LEFT JOIN gilden_zustimmungen z ON z.gilde_id = g.id "
            "LEFT JOIN gilden_antraege a ON a.gilde_id = g.id "
            "ORDER BY g.status != 'zugestimmt', g.id"
        ):
            gilden.append(
                {
                    "id": g["id"],
                    "name": g["name"],
                    "status": g["status"],
                    "ohne_bot": bool(g["ohne_bot"]),
                    "bestaetigt_am": g["bestaetigt_am"],
                    "zustimmung": None
                    if g["zugestimmt_von"] is None
                    else {
                        "von": g["zugestimmt_von"],
                        "am": g["zugestimmt_am"],
                        "version": g["version"],
                        "nachweis": g["nachweis"],
                        "verwalter": g["verwalter_name"],
                        "anfragender": g["anfragender"],
                    },
                    "zuordnung": g["zuordnung"],
                    "heimat": heimat is not None and g["id"] == heimat["id"],
                    "mitglieder": gilden_verwaltung.mitglieder(d, c, g["id"], None),
                }
            )
    return {
        "antraege": antraege,
        "gilden": gilden,
        "konto_pausen": konto_pausen,
        "rechte": [{"recht": r, "rolle_min": rechte.ROLLE_MIN[r]} for r in rechte.RECHTE],
    }


def bestaetigen(d: Dienste, gilde_id: int, betreiber: Mitglied) -> None:
    """Betreiber bestaetigt eine zugestimmte Gilde: Sie wird aktiv (nur aus `zugestimmt`, nie
    `ohne_bot`). Der Antrag hat seinen Zweck erfuellt und geht.
    """
    jetzt = _jetzt(d)
    with d.db.verbinden() as c:
        # Lesen und Schreiben in einer Transaktion (BEGIN IMMEDIATE): dazwischen aendert niemand.
        zeile = c.execute(
            "SELECT g.ohne_bot FROM gilden g JOIN gilden_zustimmungen z ON z.gilde_id = g.id "
            "WHERE g.id = ? AND g.status = 'zugestimmt'",
            (gilde_id,),
        ).fetchone()
        if zeile is None or zeile["ohne_bot"]:
            raise ApiFehler(409, "schon_entschieden")
        c.execute(
            "UPDATE gilden SET status = 'aktiv', status_seit = ?, bestaetigt_am = ? WHERE id = ?",
            (jetzt, jetzt, gilde_id),
        )
        c.execute("DELETE FROM gilden_antraege WHERE gilde_id = ?", (gilde_id,))
        _spur(c, d, "bestaetigt", gilde_id=gilde_id, betreiber=betreiber.id)


def ablehnen(d: Dienste, gilde_id: int, betreiber: Mitglied) -> str:
    """Betreiber lehnt eine zugestimmte Gilde ab: alles zur Gilde geht sofort (Antrag, Zustimmung).

    Gibt die Discord-Server-Nummer zurueck, damit der Bot den Server verlaesst.
    """
    with d.db.verbinden() as c:
        zeile = c.execute(
            "SELECT discord_guild_id FROM gilden WHERE id = ? AND status = 'zugestimmt'",
            (gilde_id,),
        ).fetchone()
        if zeile is None:
            raise ApiFehler(409, "schon_entschieden")
        c.execute("DELETE FROM gilden WHERE id = ?", (gilde_id,))
        _spur(c, d, "abgelehnt", gilde_id=gilde_id, betreiber=betreiber.id)
    return zeile["discord_guild_id"]


def antrag_loeschen(d: Dienste, antrag_id: int, betreiber: Mitglied) -> None:
    """Betreiber loescht einen offenen Antrag (z. B. einen, der einen Server blockiert)."""
    with d.db.verbinden() as c:
        lauf = c.execute(
            "DELETE FROM gilden_antraege WHERE id = ? AND status = 'offen'", (antrag_id,)
        )
        if lauf.rowcount != 1:
            raise ApiFehler(409, "schon_entschieden")
        _spur(c, d, "antrag_geloescht", antrag_id=antrag_id, betreiber=betreiber.id)


# ------------------------------------------------------------------ Fristen und Loeschen


def fristen(d: Dienste, c: Connection) -> dict:
    """Aufraeumlauf (aus `gilden.fristen_anwenden`): abgelaufene Vorgaenge, offene Antraege nach
    `antrag_tage`, Pruefspur nach `aufbewahrung_tage`. Zustimmungen beendeter Gilden kommen
    vorher ins Nachweisarchiv.
    """
    jetzt = _jetzt(d)
    c.execute(
        "INSERT INTO nachweise (art, discord_id, name, gilde_discord_id, gilde_name, version, "
        "sprache, beginn, ende) SELECT 'zustimmung', z.discord_id, z.name, g.discord_guild_id, "
        "g.name, z.version, z.sprache, z.zeit, ? FROM gilden_zustimmungen z "
        "JOIN gilden g ON g.id = z.gilde_id "
        "WHERE g.status = 'beendet'",
        (jetzt,),
    )
    vorgaenge = c.execute("DELETE FROM gilden_vorgaenge WHERE laeuft_ab <= ?", (jetzt,)).rowcount
    grenze = zeit_text(d.uhr.jetzt() - timedelta(days=_cfg(d)["antrag_tage"]))
    antraege = c.execute(
        "DELETE FROM gilden_antraege WHERE status = 'offen' AND erstellt < ?", (grenze,)
    ).rowcount
    spur = zeit_text(d.uhr.jetzt() - timedelta(days=d.betrieb["aufbewahrung_tage"]))
    c.execute("DELETE FROM gilden_spur WHERE zeit < ?", (spur,))
    return {"vorgaenge": vorgaenge, "antraege": antraege}


def konto_geloescht(c: Connection, discord_id: str) -> None:
    """Konto geloescht: offene Antraege der Person gehen mit. Zustimmungen bleiben als Nachweis bei
    ihrer Gilde (Art. 17 Abs. 3 e DSGVO).
    """
    c.execute(
        "DELETE FROM gilden_antraege WHERE discord_id = ? AND status = 'offen'", (discord_id,)
    )

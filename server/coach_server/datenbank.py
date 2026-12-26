"""Server-Datenbank (SQLite, `PRAGMA user_version`); der Aufbau ergibt sich aus den
Schrittfunktionen `_schritt_N`.

Mit `DATENBANK_SCHLUESSEL` ist die Datei per SQLCipher verschluesselt. Alle Abfragen sind
parametrisiert. Nicht gespeichert werden IP-Adressen, Discord-Tokens, Avatare, Log-Inhalte,
Dateipfade und Inhalte von Ansichten.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

from kern import sqlite_schema

from coach_server import verschluesselung

TABELLEN_1 = [
    """CREATE TABLE mitglieder (
        id INTEGER PRIMARY KEY,
        discord_id TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'wartet' CHECK (status IN ('wartet', 'frei', 'gesperrt')),
        rolle INTEGER NOT NULL DEFAULT 1 CHECK (rolle BETWEEN 1 AND 4),
        gesperrt_bis TEXT,
        sperrgrund TEXT NOT NULL DEFAULT '',
        erstellt TEXT NOT NULL,
        letzte_anmeldung TEXT,
        letzter_kontakt TEXT,
        zuletzt_online TEXT,
        zuletzt_aktiv TEXT,
        letzte_version TEXT,
        einrichtung TEXT,
        einrichtung_hash TEXT,
        einrichtung_zeit TEXT
    )""",
    """CREATE TABLE sitzungen (
        token_hash TEXT PRIMARY KEY,
        mitglied_id INTEGER NOT NULL REFERENCES mitglieder (id) ON DELETE CASCADE,
        geraet TEXT,
        erstellt TEXT NOT NULL,
        laeuft_ab TEXT NOT NULL
    )""",
    """CREATE INDEX sitzungen_mitglied ON sitzungen (mitglied_id)""",
    # Anmelde-Tickets (Login ueber den Browser). Die Hilfe-Tickets weiter unten heissen `tickets`.
    """CREATE TABLE anmelde_tickets (
        ticket_hash TEXT PRIMARY KEY,
        code TEXT NOT NULL UNIQUE,
        state TEXT NOT NULL UNIQUE,
        pkce_verifier TEXT NOT NULL,
        geraet TEXT,
        status TEXT NOT NULL DEFAULT 'offen' CHECK (status IN ('offen', 'ok', 'abgelehnt')),
        mitglied_id INTEGER REFERENCES mitglieder (id) ON DELETE CASCADE,
        grund TEXT NOT NULL DEFAULT '',
        laeuft_ab TEXT NOT NULL
    )""",
    """CREATE TABLE ereignisse (
        id INTEGER PRIMARY KEY,
        mitglied_id INTEGER NOT NULL REFERENCES mitglieder (id) ON DELETE CASCADE,
        geraet TEXT NOT NULL DEFAULT '',
        nr INTEGER,
        zeit TEXT NOT NULL,
        empfangen TEXT NOT NULL,
        art TEXT NOT NULL,
        sv INTEGER NOT NULL DEFAULT 1,
        daten TEXT NOT NULL DEFAULT '{}',
        UNIQUE (mitglied_id, geraet, nr)
    )""",
    """CREATE INDEX ereignisse_mitglied ON ereignisse (mitglied_id, zeit)""",
    """CREATE INDEX ereignisse_art ON ereignisse (art, zeit)""",
    """CREATE TABLE hilfesitzungen (
        id INTEGER PRIMARY KEY,
        mitglied_id INTEGER NOT NULL REFERENCES mitglieder (id) ON DELETE CASCADE,
        admin_id INTEGER REFERENCES mitglieder (id) ON DELETE SET NULL,
        gestartet_von TEXT NOT NULL CHECK (gestartet_von IN ('mitglied', 'admin')),
        status TEXT NOT NULL CHECK (status IN ('angefragt', 'aktiv', 'beendet')),
        grund TEXT NOT NULL DEFAULT '',
        angefragt_um TEXT NOT NULL,
        begonnen_um TEXT,
        beendet_um TEXT,
        laeuft_ab TEXT
    )""",
    """CREATE INDEX hilfesitzungen_mitglied ON hilfesitzungen (mitglied_id, status)""",
    """CREATE TABLE tickets (
        id INTEGER PRIMARY KEY,
        mitglied_id INTEGER NOT NULL REFERENCES mitglieder (id) ON DELETE CASCADE,
        status TEXT NOT NULL DEFAULT 'offen' CHECK (status IN ('offen', 'in_arbeit', 'erledigt')),
        kontext TEXT NOT NULL DEFAULT '{}',
        live_status TEXT NOT NULL DEFAULT 'keine'
            CHECK (live_status IN ('keine', 'wartet', 'beantwortet', 'abgelaufen')),
        live_bis TEXT,
        erstellt TEXT NOT NULL,
        aktualisiert TEXT NOT NULL,
        erledigt_am TEXT
    )""",
    """CREATE INDEX tickets_mitglied ON tickets (mitglied_id, status)""",
    """CREATE INDEX tickets_live ON tickets (live_status, live_bis)""",
    """CREATE TABLE ticket_nachrichten (
        id INTEGER PRIMARY KEY,
        ticket_id INTEGER NOT NULL REFERENCES tickets (id) ON DELETE CASCADE,
        autor_id INTEGER REFERENCES mitglieder (id) ON DELETE SET NULL,
        von TEXT NOT NULL CHECK (von IN ('mitglied', 'team')),
        text TEXT NOT NULL,
        zeit TEXT NOT NULL,
        gelesen INTEGER NOT NULL DEFAULT 0
    )""",
    """CREATE INDEX ticket_nachrichten_ticket ON ticket_nachrichten (ticket_id, id)""",
]


def _schritt_1(verbindung: sqlite3.Connection) -> None:
    """Schema 1. Kein `executescript`: es wuerde die Transaktion der Migration beenden."""
    for anweisung in TABELLEN_1:
        verbindung.execute(anweisung)


TABELLEN_2 = [
    # Offene Anmelde-Tickets sind kurzlebig (5 Minuten) und werden neu angelegt statt umgebaut. Neu:
    # Pruefcode und Zustand `bestaetigen`.
    """DROP TABLE anmelde_tickets""",
    """CREATE TABLE anmelde_tickets (
        ticket_hash TEXT PRIMARY KEY,
        code TEXT NOT NULL UNIQUE,
        state TEXT NOT NULL UNIQUE,
        pkce_verifier TEXT NOT NULL,
        pruefcode TEXT NOT NULL,
        geraet TEXT,
        status TEXT NOT NULL DEFAULT 'offen'
            CHECK (status IN ('offen', 'bestaetigen', 'ok', 'abgelehnt')),
        ident_discord_id TEXT,
        ident_name TEXT,
        ident_mitglied INTEGER,
        bestaetigung TEXT,
        mitglied_id INTEGER REFERENCES mitglieder (id) ON DELETE CASCADE,
        grund TEXT NOT NULL DEFAULT '',
        laeuft_ab TEXT NOT NULL
    )""",
]


def _schritt_2(verbindung: sqlite3.Connection) -> None:
    """Schema 2: Anmelde-Tickets mit Pruefcode und Bestaetigungsschritt."""
    for anweisung in TABELLEN_2:
        verbindung.execute(anweisung)


def _schritt_3(verbindung: sqlite3.Connection) -> None:
    """Schema 3: Widerspruch gegen den Technik-Status (Art. 21 DSGVO). Mit `technik_aus` speichert
    der Server keine Technik-Daten des Mitglieds mehr.
    """
    verbindung.execute(
        "ALTER TABLE mitglieder ADD COLUMN technik_aus INTEGER NOT NULL DEFAULT 0 "
        "CHECK (technik_aus IN (0, 1))"
    )


def _schritt_4(verbindung: sqlite3.Connection) -> None:
    """Schema 4: eigene Nachrichten des Discord-Bots (nur Nummer, Kanal, Zeit).

    Der Bot merkt sich die Nummern, statt den Kanal zu lesen: So braucht er kein Leserecht und
    loescht nie fremde Nachrichten.
    """
    verbindung.execute(
        "CREATE TABLE bot_nachrichten "
        "(id TEXT PRIMARY KEY, kanal TEXT NOT NULL, gesendet TEXT NOT NULL)"
    )


def _schritt_5(verbindung: sqlite3.Connection) -> None:
    """Schema 5: zu jeder Bot-Nachricht das genannte Mitglied und `sofort` (Art. 17 DSGVO). Ohne
    Fremdschluessel, weil die Nummer das Konto ueberdauern muss.
    """
    verbindung.execute("ALTER TABLE bot_nachrichten ADD COLUMN mitglied_id INTEGER")
    verbindung.execute(
        "ALTER TABLE bot_nachrichten ADD COLUMN sofort INTEGER NOT NULL DEFAULT 0 "
        "CHECK (sofort IN (0, 1))"
    )


def _schritt_6(verbindung: sqlite3.Connection) -> None:
    """Schema 6: Gruppentaktik je Boss-Guide, eine Zeile je Version.

    Hoechstens eine Version je Boss ist `aktiv` (Index); Autor bleibt leer, wenn sein Konto weg
    ist.
    """
    verbindung.execute(
        """CREATE TABLE guide_eigen (
            slug TEXT NOT NULL,
            version INTEGER NOT NULL,
            inhalt TEXT NOT NULL,
            autor_id INTEGER REFERENCES mitglieder (id) ON DELETE SET NULL,
            zeit TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'entwurf' CHECK (status IN ('entwurf', 'aktiv', 'alt')),
            veroeffentlicht TEXT,
            PRIMARY KEY (slug, version)
        )"""
    )
    verbindung.execute(
        "CREATE UNIQUE INDEX guide_eigen_aktiv ON guide_eigen (slug) WHERE status = 'aktiv'"
    )


def _schritt_7(verbindung: sqlite3.Connection) -> None:
    """Schema 7: Art jeder Bot-Nachricht (`ticket` oder `anmeldung`); sie verhindert, dass eine
    Anmeldung zweimal gemeldet wird.
    """
    verbindung.execute(
        "ALTER TABLE bot_nachrichten ADD COLUMN art TEXT NOT NULL DEFAULT 'ticket' "
        "CHECK (art IN ('ticket', 'anmeldung'))"
    )


def _schritt_8(verbindung: sqlite3.Connection) -> None:
    """Schema 8: Statuskarte des Bots. `lebenszeichen` haelt je 5-Minuten-Abschnitt eine Zeile (30
    Tage), `server_werte` wenige feste Werte ohne Mitgliedsbezug.
    """
    verbindung.execute("CREATE TABLE lebenszeichen (abschnitt INTEGER PRIMARY KEY)")
    verbindung.execute("CREATE TABLE server_werte (name TEXT PRIMARY KEY, wert TEXT NOT NULL)")


# Arten der App, wie sie bei Schema 9 hiessen. Fest eingetragen statt aus `ereignisse.json` gelesen:
# Eine Migration muss auch dann noch dasselbe tun, wenn das Schema spaeter neue Arten bekommt.
APP_ARTEN_9 = (
    "app_start",
    "kampf",
    "import",
    "log_problem",
    "einrichtung",
    "spiel_update",
    "update",
    "fehler",
    "assistent",
    "arcdps_einrichtung",
)


def _schritt_9(verbindung: sqlite3.Connection) -> None:
    """Schema 9: Stufen des Datenschutzes. `entscheidungen` haelt je Mitglied und Art die Wahl mit
    Zeit und Textversion (Art. 7 Abs. 1 DSGVO). Alle bisherigen Technik-Daten werden geloescht,
    es gab keine Einwilligung.
    """
    jetzt = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    verbindung.execute(
        """CREATE TABLE entscheidungen (
            mitglied_id INTEGER NOT NULL REFERENCES mitglieder (id) ON DELETE CASCADE,
            art TEXT NOT NULL
                CHECK (art IN ('betreiber_anzeige', 'fehler', 'freiwillig', 'bedingungen')),
            wert TEXT NOT NULL CHECK (wert IN ('an', 'aus')),
            text_version INTEGER,
            zeit TEXT NOT NULL,
            PRIMARY KEY (mitglied_id, art)
        )"""
    )
    verbindung.execute("ALTER TABLE hilfesitzungen ADD COLUMN zustimmung_text INTEGER")
    verbindung.execute(
        "INSERT INTO entscheidungen (mitglied_id, art, wert, text_version, zeit) "
        "SELECT id, 'betreiber_anzeige', 'aus', NULL, ? FROM mitglieder WHERE technik_aus = 1",
        (jetzt,),
    )
    verbindung.executemany("DELETE FROM ereignisse WHERE art = ?", [(a,) for a in APP_ARTEN_9])
    verbindung.execute(
        "UPDATE mitglieder SET einrichtung = NULL, einrichtung_hash = NULL, "
        "einrichtung_zeit = NULL, zuletzt_online = NULL, zuletzt_aktiv = NULL, "
        "letzter_kontakt = substr(letzter_kontakt, 1, 10)"
    )
    # SQLite kann die Spalte samt ihrer eigenen CHECK-Bedingung entfernen (ab 3.35).
    verbindung.execute("ALTER TABLE mitglieder DROP COLUMN technik_aus")


def _schritt_10(verbindung: sqlite3.Connection) -> None:
    """Schema 10: `wahl_verlauf` haelt jede Wahl mit Zeit und Textversion, damit ein spaeteres Nein
    den Beleg eines frueheren Ja nicht ueberschreibt.
    """
    verbindung.execute(
        """CREATE TABLE wahl_verlauf (
            id INTEGER PRIMARY KEY,
            mitglied_id INTEGER NOT NULL REFERENCES mitglieder (id) ON DELETE CASCADE,
            art TEXT NOT NULL,
            wert TEXT NOT NULL CHECK (wert IN ('an', 'aus')),
            text_version INTEGER,
            zeit TEXT NOT NULL
        )"""
    )
    verbindung.execute("CREATE INDEX wahl_verlauf_mitglied ON wahl_verlauf (mitglied_id)")
    verbindung.execute(
        "INSERT INTO wahl_verlauf (mitglied_id, art, wert, text_version, zeit) "
        "SELECT mitglied_id, art, wert, text_version, zeit FROM entscheidungen ORDER BY zeit"
    )


def _schritt_11(verbindung: sqlite3.Connection) -> None:
    """Schema 11: laufende Raid-Abende und Plan-Kopien. AUTOINCREMENT, damit eine Nummer nie zu
    einem spaeteren Abend gehoert; beides wird beim Ende des Abends geloescht.
    """
    verbindung.execute(
        """CREATE TABLE abende (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lead_id INTEGER NOT NULL REFERENCES mitglieder (id) ON DELETE CASCADE,
            start TEXT NOT NULL,
            auto_ende TEXT NOT NULL,
            salz TEXT NOT NULL,
            kuerzel TEXT NOT NULL DEFAULT '[]',
            plan_version INTEGER NOT NULL DEFAULT 0
        )"""
    )
    verbindung.execute("CREATE INDEX abende_lead ON abende (lead_id)")
    verbindung.execute(
        """CREATE TABLE abend_plaene (
            abend_id INTEGER NOT NULL REFERENCES abende (id) ON DELETE CASCADE,
            slug TEXT NOT NULL,
            modus TEXT NOT NULL,
            inhalt TEXT NOT NULL,
            zeit TEXT NOT NULL,
            PRIMARY KEY (abend_id, slug, modus)
        )"""
    )


@dataclass(frozen=True)
class Heimatgilde:
    """Die Gilde, die es vor Schema 12 allein gab (Beispielgilde). Ohne passendes Konto bleibt sie
    ohne Verwalter, bis er sich anmeldet (`gilden.anmeldung_abgleichen`).
    """

    discord_guild_id: str
    name: str
    verwalter_discord_id: str | None = None


# Neue Tabellen von Schema 12. Keine Spalte fuer Tokens, Serverlisten, Rollen-IDs der Person,
# Spitznamen, Avatare oder einen Sperrgrund der Gilde.
TABELLEN_12 = [
    """CREATE TABLE gilden (
        id INTEGER PRIMARY KEY,
        discord_guild_id TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL,
        status TEXT NOT NULL
            CHECK (status IN ('angefragt', 'zugestimmt', 'aktiv', 'pausiert', 'beendet')),
        status_seit TEXT NOT NULL,
        raidlead_rolle_id TEXT,
        kanal_id TEXT,
        bestaetigt_am TEXT
    )""",
    """CREATE TABLE mitgliedschaften (
        gilde_id INTEGER NOT NULL REFERENCES gilden (id) ON DELETE CASCADE,
        mitglied_id INTEGER NOT NULL REFERENCES mitglieder (id) ON DELETE CASCADE,
        status TEXT NOT NULL DEFAULT 'wartet'
            CHECK (status IN ('wartet', 'frei', 'gesperrt', 'beendet')),
        rolle TEXT NOT NULL DEFAULT 'mitglied'
            CHECK (rolle IN ('mitglied', 'raidlead', 'verwalter')),
        seit TEXT NOT NULL,
        status_seit TEXT NOT NULL,
        rolle_seit TEXT NOT NULL,
        regeln_version INTEGER,
        regeln_am TEXT,
        discord_bestaetigt TEXT,
        PRIMARY KEY (gilde_id, mitglied_id)
    )""",
    "CREATE INDEX mitgliedschaften_mitglied ON mitgliedschaften (mitglied_id, status)",
    # Genau ein Verwalter je Gilde; beendete Mitgliedschaften verlieren die Rolle.
    "CREATE UNIQUE INDEX mitgliedschaften_verwalter ON mitgliedschaften (gilde_id) "
    "WHERE rolle = 'verwalter'",
    # Lesespur der Raid-Lead-Fragen: nur das erste Lesen je Person; Konto weg -> Name leer.
    """CREATE TABLE ticket_lesungen (
        ticket_id INTEGER NOT NULL,
        gilde_id INTEGER NOT NULL,
        leser_id INTEGER REFERENCES mitglieder (id) ON DELETE SET NULL,
        rolle TEXT NOT NULL CHECK (rolle IN ('raidlead', 'verwalter', 'betreiber')),
        grund TEXT NOT NULL DEFAULT '',
        zeit TEXT NOT NULL,
        UNIQUE (ticket_id, leser_id),
        FOREIGN KEY (ticket_id, gilde_id) REFERENCES tickets (id, gilde_id) ON DELETE CASCADE
    )""",
    # Nachweisarchiv: ohne Fremdschluessel, es ueberdauert Konto und Gilde.
    """CREATE TABLE nachweise (
        id INTEGER PRIMARY KEY,
        art TEXT NOT NULL CHECK (art IN ('zustimmung', 'regeln_verwalter', 'betreiber_sperre')),
        discord_id TEXT NOT NULL,
        name TEXT NOT NULL,
        gilde_discord_id TEXT,
        gilde_name TEXT,
        version INTEGER,
        beginn TEXT NOT NULL,
        ende TEXT NOT NULL
    )""",
]

# Umbauten bestehender Tabellen (SQLite kann Bedingungen und zusammengesetzte Fremdschluessel nicht
# nachtraeglich anhaengen): neue Tabelle, Daten kopieren, alte weg, neue umbenennen.
MITGLIEDER_12 = """CREATE TABLE mitglieder_neu (
        id INTEGER PRIMARY KEY,
        discord_id TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'aktiv' CHECK (status IN ('aktiv', 'gesperrt')),
        gesperrt_bis TEXT,
        sperrgrund TEXT NOT NULL DEFAULT '',
        erstellt TEXT NOT NULL,
        letzte_anmeldung TEXT,
        letzter_kontakt TEXT,
        zuletzt_online TEXT,
        zuletzt_aktiv TEXT,
        letzte_version TEXT,
        einrichtung TEXT,
        einrichtung_hash TEXT,
        einrichtung_zeit TEXT
    )"""
# Raid-Lead-Fragen gehoeren zu einer Mitgliedschaft (zusammengesetzter Fremdschluessel, 8.1);
# Support-Tickets haben keine Gilde. UNIQUE (id, gilde_id) ist das Ziel der Lesespur.
TICKETS_12 = """CREATE TABLE tickets_neu (
        id INTEGER PRIMARY KEY,
        mitglied_id INTEGER NOT NULL REFERENCES mitglieder (id) ON DELETE CASCADE,
        art TEXT NOT NULL DEFAULT 'support' CHECK (art IN ('support', 'raidlead')),
        gilde_id INTEGER,
        status TEXT NOT NULL DEFAULT 'offen' CHECK (status IN ('offen', 'in_arbeit', 'erledigt')),
        kontext TEXT NOT NULL DEFAULT '{}',
        live_status TEXT NOT NULL DEFAULT 'keine'
            CHECK (live_status IN ('keine', 'wartet', 'beantwortet', 'abgelaufen')),
        live_bis TEXT,
        erstellt TEXT NOT NULL,
        aktualisiert TEXT NOT NULL,
        erledigt_am TEXT,
        CHECK ((art = 'support') = (gilde_id IS NULL)),
        UNIQUE (id, gilde_id),
        FOREIGN KEY (gilde_id, mitglied_id) REFERENCES mitgliedschaften (gilde_id, mitglied_id)
            ON DELETE CASCADE
    )"""
ABENDE_12 = """CREATE TABLE abende_neu (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        gilde_id INTEGER NOT NULL,
        lead_id INTEGER NOT NULL REFERENCES mitglieder (id) ON DELETE CASCADE,
        start TEXT NOT NULL,
        auto_ende TEXT NOT NULL,
        salz TEXT NOT NULL,
        kuerzel TEXT NOT NULL DEFAULT '[]',
        plan_version INTEGER NOT NULL DEFAULT 0,
        FOREIGN KEY (gilde_id, lead_id) REFERENCES mitgliedschaften (gilde_id, mitglied_id)
            ON DELETE CASCADE
    )"""
GUIDE_EIGEN_12 = """CREATE TABLE guide_eigen_neu (
        gilde_id INTEGER NOT NULL REFERENCES gilden (id) ON DELETE CASCADE,
        slug TEXT NOT NULL,
        version INTEGER NOT NULL,
        inhalt TEXT NOT NULL,
        autor_id INTEGER REFERENCES mitglieder (id) ON DELETE SET NULL,
        zeit TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'entwurf' CHECK (status IN ('entwurf', 'aktiv', 'alt')),
        veroeffentlicht TEXT,
        PRIMARY KEY (gilde_id, slug, version)
    )"""
# Anmelde-Tickets nur mit Pruefsummen der Einmal-Geheimnisse. Der PKCE-Verifier bleibt im Klartext,
# weil Discord ihn beim Tausch des Codes braucht; er lebt hoechstens `login.gueltig_s`.
ANMELDE_TICKETS_12 = """CREATE TABLE anmelde_tickets (
        ticket_hash TEXT PRIMARY KEY,
        code_hash TEXT NOT NULL UNIQUE,
        state_hash TEXT UNIQUE,
        pkce_verifier TEXT NOT NULL,
        pruefcode TEXT NOT NULL,
        geraet TEXT,
        status TEXT NOT NULL DEFAULT 'offen'
            CHECK (status IN ('offen', 'bestaetigen', 'ok', 'abgelehnt')),
        ident_discord_id TEXT,
        ident_name TEXT,
        ident_mitglied INTEGER,
        bestaetigung_hash TEXT,
        mitglied_id INTEGER REFERENCES mitglieder (id) ON DELETE CASCADE,
        grund TEXT NOT NULL DEFAULT '',
        laeuft_ab TEXT NOT NULL
    )"""


def _umbauen(verbindung: sqlite3.Connection, tabelle: str, anlegen: str, kopieren: str) -> None:
    """Ersetzt `tabelle` durch `<tabelle>_neu` (angelegt mit `anlegen`, gefuellt mit `kopieren`)."""
    verbindung.execute(anlegen)
    verbindung.execute(kopieren)
    # Tabellennamen nehmen keine Parameter; `tabelle` ist in allen Aufrufen ein fester Name im Code.
    verbindung.execute(f"DROP TABLE {tabelle}")  # nosemgrep
    verbindung.execute(f"ALTER TABLE {tabelle}_neu RENAME TO {tabelle}")  # nosemgrep


def _schritt_12(heimat: Heimatgilde, verbindung: sqlite3.Connection) -> None:
    """Schema 12: Gilden. Die bisherige Gilde wird Gilde 1 mit einer Mitgliedschaft je Konto; die
    Betreiber-Sperre bleibt eine Kontosperre.

    Es gilt die Anlage des Kontos, nie der Migrationszeitpunkt, sonst stuende eine
    zurueckgespielte Sicherung ueber jedem Entzug.
    """
    jetzt = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    for anweisung in TABELLEN_12[:4]:
        verbindung.execute(anweisung)
    verbindung.execute(
        "INSERT INTO gilden (id, discord_guild_id, name, status, status_seit, bestaetigt_am) "
        "VALUES (1, ?, ?, 'aktiv', ?, ?)",
        (heimat.discord_guild_id, heimat.name, jetzt, jetzt),
    )
    verbindung.execute(
        "INSERT INTO mitgliedschaften (gilde_id, mitglied_id, status, rolle, seit, status_seit, "
        "rolle_seit) "
        "SELECT 1, id, CASE WHEN status = 'wartet' AND discord_id != :verwalter THEN 'wartet' "
        "ELSE 'frei' END, CASE WHEN discord_id = :verwalter THEN 'verwalter' "
        "WHEN rolle >= 3 THEN 'raidlead' ELSE 'mitglied' END, erstellt, erstellt, erstellt "
        "FROM mitglieder",
        {"verwalter": heimat.verwalter_discord_id or ""},
    )
    _umbauen(
        verbindung,
        "mitglieder",
        MITGLIEDER_12,
        "INSERT INTO mitglieder_neu (status, id, discord_id, name, gesperrt_bis, sperrgrund, "
        "erstellt, letzte_anmeldung, letzter_kontakt, zuletzt_online, zuletzt_aktiv, "
        "letzte_version, einrichtung, einrichtung_hash, einrichtung_zeit) "
        "SELECT CASE status WHEN 'gesperrt' THEN 'gesperrt' ELSE 'aktiv' END, id, discord_id, "
        "name, gesperrt_bis, sperrgrund, erstellt, letzte_anmeldung, letzter_kontakt, "
        "zuletzt_online, zuletzt_aktiv, letzte_version, einrichtung, einrichtung_hash, "
        "einrichtung_zeit FROM mitglieder",
    )
    _umbauen(
        verbindung,
        "tickets",
        TICKETS_12,
        "INSERT INTO tickets_neu (id, mitglied_id, status, kontext, live_status, live_bis, "
        "erstellt, aktualisiert, erledigt_am, art) SELECT id, mitglied_id, status, kontext, "
        "live_status, live_bis, erstellt, aktualisiert, erledigt_am, 'support' FROM tickets",
    )
    verbindung.execute("CREATE INDEX tickets_mitglied ON tickets (mitglied_id, status)")
    verbindung.execute("CREATE INDEX tickets_live ON tickets (live_status, live_bis)")
    verbindung.execute("CREATE INDEX tickets_gilde ON tickets (gilde_id, status)")
    # Nummern laufender Abende werden nie wieder vergeben (Apps behalten Plan-Kopien nach Nummer):
    # der Zaehler der alten Tabelle wird uebernommen.
    zaehler = verbindung.execute("SELECT seq FROM sqlite_sequence WHERE name = 'abende'").fetchone()
    _umbauen(
        verbindung,
        "abende",
        ABENDE_12,
        "INSERT INTO abende_neu (id, gilde_id, lead_id, start, auto_ende, salz, kuerzel, "
        "plan_version) SELECT id, 1, lead_id, start, auto_ende, salz, kuerzel, plan_version "
        "FROM abende",
    )
    if zaehler is not None:
        verbindung.execute("DELETE FROM sqlite_sequence WHERE name = 'abende'")
        verbindung.execute(
            "INSERT INTO sqlite_sequence (name, seq) VALUES ('abende', ?)", (zaehler[0],)
        )
    verbindung.execute("CREATE INDEX abende_lead ON abende (lead_id)")
    verbindung.execute("CREATE INDEX abende_gilde ON abende (gilde_id)")
    _umbauen(
        verbindung,
        "guide_eigen",
        GUIDE_EIGEN_12,
        "INSERT INTO guide_eigen_neu (gilde_id, slug, version, inhalt, autor_id, zeit, status, "
        "veroeffentlicht) SELECT 1, slug, version, inhalt, autor_id, zeit, status, "
        "veroeffentlicht FROM guide_eigen",
    )
    verbindung.execute(
        "CREATE UNIQUE INDEX guide_eigen_aktiv ON guide_eigen (gilde_id, slug) "
        "WHERE status = 'aktiv'"
    )
    verbindung.execute(
        "ALTER TABLE bot_nachrichten ADD COLUMN gilde_id INTEGER REFERENCES gilden (id)"
    )
    verbindung.execute("UPDATE bot_nachrichten SET gilde_id = 1 WHERE art = 'anmeldung'")
    verbindung.execute("DROP TABLE anmelde_tickets")
    verbindung.execute(ANMELDE_TICKETS_12)
    for anweisung in TABELLEN_12[4:]:
        verbindung.execute(anweisung)
    fehler = verbindung.execute("PRAGMA foreign_key_check").fetchall()
    if fehler:
        raise RuntimeError(f"Schema 12: {len(fehler)} Zeilen ohne gueltigen Bezug")


# Anmelde-Tickets ab Schema 13: die Gilden aus der Anmeldung als Nummern aktiver Gilden
# (`ident_gilden`, `ident_ohne`). Die Serverliste selbst steht nie in der Datenbank.
ANMELDE_TICKETS_13 = """CREATE TABLE anmelde_tickets (
        ticket_hash TEXT PRIMARY KEY,
        code_hash TEXT NOT NULL UNIQUE,
        state_hash TEXT UNIQUE,
        pkce_verifier TEXT NOT NULL,
        pruefcode TEXT NOT NULL,
        geraet TEXT,
        status TEXT NOT NULL DEFAULT 'offen'
            CHECK (status IN ('offen', 'bestaetigen', 'ok', 'abgelehnt')),
        ident_discord_id TEXT,
        ident_name TEXT,
        ident_gilden TEXT,
        ident_ohne TEXT,
        bestaetigung_hash TEXT,
        mitglied_id INTEGER REFERENCES mitglieder (id) ON DELETE CASCADE,
        grund TEXT NOT NULL DEFAULT '',
        laeuft_ab TEXT NOT NULL
    )"""


def _schritt_13(heimat: Heimatgilde, verbindung: sqlite3.Connection) -> None:
    """Schema 13: Gilden ohne Bot. Nur die Heimat bekommt den Bot nicht; ihre Mitgliedschaften
    gelten nur mit einer Discord-Bestaetigung, die hoechstens `gilden.ohne_bot_tage` alt ist. Die
    letzte Anmeldung dient als Nachweis.
    """
    verbindung.execute(
        "ALTER TABLE gilden ADD COLUMN ohne_bot INTEGER NOT NULL DEFAULT 0 "
        "CHECK (ohne_bot IN (0, 1))"
    )
    verbindung.execute(
        "UPDATE gilden SET ohne_bot = 1 WHERE discord_guild_id = ?", (heimat.discord_guild_id,)
    )
    verbindung.execute(
        "UPDATE mitgliedschaften SET discord_bestaetigt = (SELECT m.letzte_anmeldung FROM "
        "mitglieder m WHERE m.id = mitgliedschaften.mitglied_id) WHERE discord_bestaetigt IS NULL "
        "AND gilde_id IN (SELECT id FROM gilden WHERE discord_guild_id = ?)",
        (heimat.discord_guild_id,),
    )
    verbindung.execute("DROP TABLE anmelde_tickets")
    verbindung.execute(ANMELDE_TICKETS_13)


# Gilde anmelden (Schema 14). Kein Token, keine Serverliste, kein Klartext eines Links.
TABELLEN_14 = [
    # Antrag: Anfragender (Discord-ID und Name, ein Konto braucht er nicht), Server, Link nur als
    # Pruefsumme. Je Server hoechstens ein offener Antrag; nach der Zustimmung zeigt er auf die
    # Gilde.
    """CREATE TABLE gilden_antraege (
        id INTEGER PRIMARY KEY,
        discord_guild_id TEXT NOT NULL,
        gilde_name TEXT NOT NULL,
        discord_id TEXT NOT NULL,
        name TEXT NOT NULL,
        erstellt TEXT NOT NULL,
        link_hash TEXT NOT NULL UNIQUE,
        link_ablauf TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'offen' CHECK (status IN ('offen', 'zugestimmt')),
        gilde_id INTEGER UNIQUE REFERENCES gilden (id) ON DELETE CASCADE,
        CHECK ((status = 'zugestimmt') = (gilde_id IS NOT NULL))
    )""",
    "CREATE UNIQUE INDEX gilden_antraege_offen ON gilden_antraege (discord_guild_id) "
    "WHERE status = 'offen'",
    "CREATE INDEX gilden_antraege_person ON gilden_antraege (discord_id, erstellt)",
    # Zustimmung des Discord-Admins: wer, wann, welche Fassung, warum Admin, Vertretung, EU/EWR und
    # der benannte Verwalter. `verwalter_seit`: Amtsantritt bei der ersten Anmeldung, danach nie
    # wieder automatisch.
    """CREATE TABLE gilden_zustimmungen (
        gilde_id INTEGER PRIMARY KEY REFERENCES gilden (id) ON DELETE CASCADE,
        discord_id TEXT NOT NULL,
        name TEXT NOT NULL,
        zeit TEXT NOT NULL,
        version INTEGER NOT NULL,
        nachweis TEXT NOT NULL CHECK (nachweis IN ('besitzer', 'administrator')),
        versichert INTEGER NOT NULL CHECK (versichert = 1),
        eu INTEGER NOT NULL CHECK (eu = 1),
        verwalter_discord_id TEXT NOT NULL,
        verwalter_name TEXT NOT NULL,
        verwalter_seit TEXT
    )""",
    # Laufende Discord-Anmeldungen der Antragsseiten: state und Formularwert nur als Pruefsumme.
    # `schluessel` bleibt auf dem Server und beglaubigt die Serverauswahl, ohne die Liste zu
    # speichern.
    """CREATE TABLE gilden_vorgaenge (
        state_hash TEXT PRIMARY KEY,
        art TEXT NOT NULL CHECK (art IN ('antrag', 'zustimmung', 'bot')),
        pkce_verifier TEXT NOT NULL,
        antrag_id INTEGER REFERENCES gilden_antraege (id) ON DELETE CASCADE,
        schritt_hash TEXT UNIQUE,
        schluessel TEXT,
        ident_discord_id TEXT,
        ident_name TEXT,
        nachweis TEXT CHECK (nachweis IN ('besitzer', 'administrator')),
        verwalter TEXT CHECK (verwalter IN ('selbst', 'anfragender')),
        laeuft_ab TEXT NOT NULL,
        CHECK ((art = 'antrag') = (antrag_id IS NULL))
    )""",
    # Pruefspur der Anmeldung einer Gilde: nur Nummern, 30 Tage (`aufbewahrung_tage`).
    """CREATE TABLE gilden_spur (
        id INTEGER PRIMARY KEY,
        art TEXT NOT NULL CHECK (art IN ('angefragt', 'zugestimmt', 'bestaetigt', 'abgelehnt',
            'antrag_geloescht')),
        antrag_id INTEGER,
        gilde_id INTEGER,
        betreiber_id INTEGER REFERENCES mitglieder (id) ON DELETE SET NULL,
        zeit TEXT NOT NULL
    )""",
]


def _schritt_14(verbindung: sqlite3.Connection) -> None:
    """Schema 14: Gilde anmelden. Neue Tabellen, keine Aenderung an Bestandsdaten."""
    for anweisung in TABELLEN_14:
        verbindung.execute(anweisung)


# Gilden-Verwaltung (Schema 15). Rollen-IDs der Gilde (nicht der Person), keine Grund-Freitexte zu
# Gildensperren.
TABELLEN_15 = [
    # Pausen einzelner Rechte je Person: ein Haken weg = Pause bis `bis` (NULL: bis zur Freigabe).
    # `gilde_id` NULL heisst kontoweit. Austreten und Wiederkommen hebt sie nicht auf.
    """CREATE TABLE rechte_pausen (
        gilde_id INTEGER REFERENCES gilden (id) ON DELETE CASCADE,
        mitglied_id INTEGER NOT NULL REFERENCES mitglieder (id) ON DELETE CASCADE,
        recht TEXT NOT NULL,
        bis TEXT,
        grund TEXT NOT NULL,
        von_id INTEGER REFERENCES mitglieder (id) ON DELETE SET NULL,
        von_rolle TEXT NOT NULL CHECK (von_rolle IN ('gildenleitung', 'betreiber')),
        zeit TEXT NOT NULL,
        FOREIGN KEY (gilde_id, mitglied_id) REFERENCES mitgliedschaften (gilde_id, mitglied_id)
            ON DELETE CASCADE
    )""",
    "CREATE UNIQUE INDEX rechte_pausen_eindeutig ON rechte_pausen "
    "(IFNULL(gilde_id, 0), mitglied_id, recht)",
    # Nachrichten an genau eine Person (Recht pausiert, Antwort auf ein Ticket, neue Anfragen fuer
    # Verwalter, Nachricht der Gildenleitung oder des Betreibers). Ohne Namen von Meldenden; Fristen
    # in `betrieb.json` `glocke`.
    """CREATE TABLE glocke (
        id INTEGER PRIMARY KEY,
        mitglied_id INTEGER NOT NULL REFERENCES mitglieder (id) ON DELETE CASCADE,
        gilde_id INTEGER REFERENCES gilden (id) ON DELETE CASCADE,
        art TEXT NOT NULL,
        text TEXT NOT NULL,
        bezug TEXT NOT NULL DEFAULT '{}',
        zeit TEXT NOT NULL,
        gelesen TEXT
    )""",
    "CREATE INDEX glocke_mitglied ON glocke (mitglied_id, id)",
]


# Bot-Nachrichten im Kanal einer Gilde (Art `gilde`): ohne Namen, mit Gilde.
BOT_NACHRICHTEN_15 = """CREATE TABLE bot_nachrichten_neu (
        id TEXT PRIMARY KEY,
        kanal TEXT NOT NULL,
        gesendet TEXT NOT NULL,
        mitglied_id INTEGER,
        sofort INTEGER NOT NULL DEFAULT 0 CHECK (sofort IN (0, 1)),
        art TEXT NOT NULL DEFAULT 'ticket' CHECK (art IN ('ticket', 'anmeldung', 'gilde')),
        gilde_id INTEGER REFERENCES gilden (id)
    )"""


def _schritt_15(heimat: Heimatgilde, verbindung: sqlite3.Connection) -> None:
    """Schema 15: Gilden-Verwaltung. Mehrere Verwalter (Obergrenze `gilden.verwalter_max`),
    Zuordnung je Gilde (automatisch oder freischalten, Rollen fuer Zugang und Raid-Lead),
    `rolle_quelle`, Rechte-Pausen, Glocke.
    """
    verbindung.execute("DROP INDEX mitgliedschaften_verwalter")
    verbindung.execute(
        "CREATE INDEX mitgliedschaften_rolle ON mitgliedschaften (gilde_id, rolle, status)"
    )
    verbindung.execute(
        "ALTER TABLE gilden ADD COLUMN zuordnung TEXT NOT NULL DEFAULT 'automatisch' "
        "CHECK (zuordnung IN ('automatisch', 'freischalten'))"
    )
    verbindung.execute("ALTER TABLE gilden ADD COLUMN zugang_rolle_id TEXT")
    verbindung.execute(
        "ALTER TABLE gilden ADD COLUMN anfragen_bot INTEGER NOT NULL DEFAULT 0 "
        "CHECK (anfragen_bot IN (0, 1))"
    )
    verbindung.execute("ALTER TABLE gilden ADD COLUMN hinweis_liegen TEXT")
    verbindung.execute("ALTER TABLE gilden ADD COLUMN hinweis_meldungen TEXT")
    verbindung.execute("ALTER TABLE gilden ADD COLUMN hinweis_ende TEXT")
    verbindung.execute("ALTER TABLE gilden ADD COLUMN hinweis_ohne_verwalter TEXT")
    verbindung.execute(
        "UPDATE gilden SET zuordnung = 'freischalten' WHERE discord_guild_id = ?",
        (heimat.discord_guild_id,),
    )
    verbindung.execute(
        "ALTER TABLE mitgliedschaften ADD COLUMN rolle_quelle TEXT NOT NULL DEFAULT 'app' "
        "CHECK (rolle_quelle IN ('app', 'discord'))"
    )
    verbindung.execute(
        "ALTER TABLE anmelde_tickets ADD COLUMN ident_lead TEXT NOT NULL DEFAULT '[]'"
    )
    verbindung.execute(
        "ALTER TABLE anmelde_tickets ADD COLUMN ident_rollen_gilden TEXT NOT NULL DEFAULT '[]'"
    )
    _umbauen(
        verbindung,
        "bot_nachrichten",
        BOT_NACHRICHTEN_15,
        "INSERT INTO bot_nachrichten_neu (id, kanal, gesendet, mitglied_id, sofort, art, gilde_id) "
        "SELECT id, kanal, gesendet, mitglied_id, sofort, art, gilde_id FROM bot_nachrichten",
    )
    for anweisung in TABELLEN_15:
        verbindung.execute(anweisung)


# Nutzung ohne Gilde: `mitglieder.ohne_gilde_seit` (NULL: nie zugelassen), `gilden_angebote` (die
# Gilde sieht davon nichts) und `schalter` fuer Einstellungen des Betreibers.
TABELLEN_16 = [
    "ALTER TABLE mitglieder ADD COLUMN ohne_gilde_seit TEXT",
    "ALTER TABLE anmelde_tickets ADD COLUMN ohne_gilde INTEGER NOT NULL DEFAULT 0 "
    "CHECK (ohne_gilde IN (0, 1))",
    """CREATE TABLE gilden_angebote (
        mitglied_id INTEGER NOT NULL REFERENCES mitglieder (id) ON DELETE CASCADE,
        gilde_id INTEGER NOT NULL REFERENCES gilden (id) ON DELETE CASCADE,
        status TEXT NOT NULL DEFAULT 'offen' CHECK (status IN ('offen', 'nein')),
        seit TEXT NOT NULL,
        discord_bestaetigt TEXT NOT NULL,
        PRIMARY KEY (mitglied_id, gilde_id)
    )""",
    """CREATE TABLE schalter (
        name TEXT PRIMARY KEY,
        wert INTEGER NOT NULL CHECK (wert IN (0, 1)),
        geaendert TEXT NOT NULL
    )""",
]


def _schritt_16(verbindung: sqlite3.Connection) -> None:
    """Schema 16: Nutzung ohne Gilde. Neue Spalten und Tabellen, Bestandsdaten bleiben, wie sie
    sind: kein Konto ist danach ohne Gilde zugelassen, der Schalter steht auf geschlossen."""
    for anweisung in TABELLEN_16:
        verbindung.execute(anweisung)


MITSCHAUEN_TABELLEN = (
    # Bestaetigung "Alle in deiner Gilde lesen mit" vor dem ersten Senden: Nachweis mit Textversion
    # und Zeit, 30 Tage. `abend_id` ohne Fremdschluessel, weil der Abend beim Ende geloescht wird.
    """CREATE TABLE plan_bestaetigungen (
        id INTEGER PRIMARY KEY,
        gilde_id INTEGER NOT NULL REFERENCES gilden (id) ON DELETE CASCADE,
        mitglied_id INTEGER NOT NULL REFERENCES mitglieder (id) ON DELETE CASCADE,
        abend_id INTEGER NOT NULL,
        text_version INTEGER NOT NULL,
        zeit TEXT NOT NULL,
        UNIQUE (abend_id, mitglied_id)
    )""",
    # Von Gildenleitung oder Betreiber entfernte Eintraege eines laufenden Abends: derselbe Text
    # (Hash) laesst sich im Abend nicht unveraendert neu senden; der Lead liest hier den Grund.
    """CREATE TABLE plan_entfernt (
        abend_id INTEGER NOT NULL REFERENCES abende (id) ON DELETE CASCADE,
        slug TEXT NOT NULL,
        modus TEXT NOT NULL,
        art TEXT NOT NULL CHECK (art IN ('notiz', 'marker')),
        eintrag_id TEXT NOT NULL,
        text_hash TEXT NOT NULL,
        grund TEXT NOT NULL,
        von TEXT NOT NULL CHECK (von IN ('gildenleitung', 'betreiber')),
        zeit TEXT NOT NULL,
        PRIMARY KEY (abend_id, slug, modus, art, eintrag_id)
    )""",
    # Meldungen zu Notizen (DSA Art. 16), Raid-Lead-Fragen und Antworten: Kopie des Textes vom
    # Meldezeitpunkt, damit die Meldung nach dem Ende des Abends pruefbar bleibt.
    """CREATE TABLE plan_meldungen (
        id INTEGER PRIMARY KEY,
        gilde_id INTEGER NOT NULL REFERENCES gilden (id) ON DELETE CASCADE,
        abend_id INTEGER REFERENCES abende (id) ON DELETE SET NULL,
        ticket_id INTEGER REFERENCES tickets (id) ON DELETE SET NULL,
        lead_id INTEGER REFERENCES mitglieder (id) ON DELETE SET NULL,
        slug TEXT,
        modus TEXT,
        art TEXT NOT NULL CHECK (art IN ('notiz', 'marker', 'frage', 'antwort')),
        eintrag_id TEXT NOT NULL,
        ort TEXT NOT NULL,
        kopie TEXT NOT NULL,
        grund TEXT NOT NULL CHECK (grund IN ('name', 'beleidigend', 'anderes')),
        text TEXT NOT NULL DEFAULT '',
        melder_id INTEGER REFERENCES mitglieder (id) ON DELETE SET NULL,
        zeit TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'offen' CHECK (status IN ('offen', 'entfernt', 'bleibt')),
        entschieden_von TEXT CHECK (entschieden_von IN ('gildenleitung', 'betreiber')),
        entschieden_um TEXT,
        begruendung TEXT NOT NULL DEFAULT ''
    )""",
    "CREATE UNIQUE INDEX plan_meldungen_einmal ON plan_meldungen "
    "(abend_id, slug, modus, art, eintrag_id, melder_id)",
    "CREATE UNIQUE INDEX plan_meldungen_beitrag ON plan_meldungen "
    "(ticket_id, eintrag_id, melder_id) WHERE ticket_id IS NOT NULL",
    "CREATE INDEX plan_meldungen_gilde ON plan_meldungen (gilde_id, status)",
    # Entfernte Frage oder Antwort (Meldung): Text leer, wer entfernt hat; die Kopie liegt in der
    # Meldung.
    "ALTER TABLE ticket_nachrichten ADD COLUMN entfernt TEXT "
    "CHECK (entfernt IN ('gildenleitung', 'betreiber'))",
)


def _schritt_17(verbindung: sqlite3.Connection) -> None:
    """Schema 17: Mitschauen und Notizen. Eigene Tabellen, dazu die Spalte `entfernt` der
    Ticket-Nachrichten. Der Mitschau-Zustand lebt nur im Speicher.
    """
    for anweisung in MITSCHAUEN_TABELLEN:
        verbindung.execute(anweisung)


# Raid-Anmeldung (Schema 18). Je Anmeldung Discord-ID, Anzeigename, Status, Klasse/Spezialisierung,
# Rolle, "kann auch", Zeitpunkte, Weg; kein GW2-Charaktername, kein Account-Name, kein
# API-Schluessel.
TABELLEN_18 = [
    # Ein Termin gehoert zu einer Gilde; `version` zaehlt jede Aenderung, `beginn` ist UTC.
    # `abend_id` ohne Fremdschluessel, damit die Nummer das Ende des Abends ueberdauert. Der
    # Ersteller darf sein Konto loeschen (SET NULL).
    """CREATE TABLE termine (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        gilde_id INTEGER NOT NULL REFERENCES gilden (id) ON DELETE CASCADE,
        ersteller_id INTEGER REFERENCES mitglieder (id) ON DELETE SET NULL,
        titel TEXT NOT NULL,
        hinweis TEXT NOT NULL DEFAULT '',
        beginn TEXT NOT NULL,
        zeitzone TEXT NOT NULL,
        bedarf TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'offen'
            CHECK (status IN ('offen', 'laeuft', 'vorbei', 'abgesagt')),
        version INTEGER NOT NULL DEFAULT 1,
        kanal_id TEXT,
        nachricht_id TEXT,
        gepostet_version INTEGER,
        post_fehler TEXT CHECK (post_fehler IN ('fehlt', 'rechte')),
        abend_id INTEGER,
        gestartet TEXT,
        rueckblick TEXT,
        rueckblick_nachricht_id TEXT,
        angelegt TEXT NOT NULL,
        geaendert TEXT NOT NULL,
        loeschen_ab TEXT NOT NULL,
        UNIQUE (id, gilde_id)
    )""",
    "CREATE INDEX termine_gilde ON termine (gilde_id, beginn)",
    "CREATE INDEX termine_frist ON termine (loeschen_ab)",
    # Je Termin und Discord-ID hoechstens eine Zeile. `reihe` ordnet Gruppen und Warteliste
    # unabhaengig von gleichen Sekunden; `grund` sieht nur die Leitung.
    """CREATE TABLE termin_anmeldungen (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        termin_id INTEGER NOT NULL,
        gilde_id INTEGER NOT NULL,
        discord_id TEXT NOT NULL,
        mitglied_id INTEGER REFERENCES mitglieder (id) ON DELETE CASCADE,
        anzeigename TEXT NOT NULL,
        status TEXT NOT NULL
            CHECK (status IN ('dabei', 'warteliste', 'ersatz', 'abgemeldet', 'entfernt')),
        gruppe TEXT NOT NULL CHECK (gruppe IN ('heal', 'boon', 'dps')),
        klasse TEXT NOT NULL,
        spez_id INTEGER NOT NULL CHECK (spez_id >= 0),
        rolle TEXT NOT NULL CHECK (rolle IN ('dps', 'qdps', 'adps', 'hq', 'ha')),
        kann TEXT NOT NULL DEFAULT '[]',
        weg TEXT NOT NULL CHECK (weg IN ('discord', 'app')),
        grund TEXT NOT NULL DEFAULT '',
        reihe INTEGER NOT NULL,
        angemeldet TEXT NOT NULL,
        geaendert TEXT NOT NULL,
        UNIQUE (termin_id, discord_id),
        FOREIGN KEY (termin_id, gilde_id) REFERENCES termine (id, gilde_id) ON DELETE CASCADE
    )""",
    "CREATE INDEX termin_anmeldungen_termin ON termin_anmeldungen (termin_id, status, gruppe)",
    "CREATE INDEX termin_anmeldungen_person ON termin_anmeldungen (discord_id, gilde_id)",
    # Pruefspur der Termine: nur Nummern, `aufbewahrung_tage` (30). Ohne Fremdschluessel, damit sie
    # die Frist des Termins ueberdauert.
    """CREATE TABLE termin_spur (
        id INTEGER PRIMARY KEY,
        gilde_id INTEGER NOT NULL REFERENCES gilden (id) ON DELETE CASCADE,
        termin_id INTEGER NOT NULL,
        art TEXT NOT NULL CHECK (art IN ('angelegt', 'geaendert', 'abgesagt', 'nachgerueckt',
            'entfernt', 'neu_gepostet', 'abend_gestartet', 'rueckblick_gepostet', 'geloescht')),
        von_id INTEGER REFERENCES mitglieder (id) ON DELETE SET NULL,
        anmeldung_nr INTEGER,
        zeit TEXT NOT NULL
    )""",
    "CREATE INDEX termin_spur_gilde ON termin_spur (gilde_id, art, zeit)",
    # Einstellungen der Gilde (setzt der Verwalter): Zeitzone, Kanal der Posts (mit seinem Namen
    # beim Einrichten, fuer die App), Discord-Rollen zum Anmelden im Discord (JSON-Liste, leer: alle
    # im Kanal).
    "ALTER TABLE gilden ADD COLUMN zeitzone TEXT NOT NULL DEFAULT 'Europe/Berlin'",
    "ALTER TABLE gilden ADD COLUMN termin_kanal_id TEXT",
    "ALTER TABLE gilden ADD COLUMN termin_kanal_name TEXT",
    "ALTER TABLE gilden ADD COLUMN termin_rollen TEXT NOT NULL DEFAULT '[]'",
]
# Neue Arten der Bot-Nachrichten fuer Termine, ohne Fremdschluessel. Der Termin-Post geht mit der
# Frist des Termins, der Rueckblick bleibt; beide loescht der Takt nicht nach Alter.
BOT_NACHRICHTEN_18 = """CREATE TABLE bot_nachrichten_neu (
        id TEXT PRIMARY KEY,
        kanal TEXT NOT NULL,
        gesendet TEXT NOT NULL,
        mitglied_id INTEGER,
        sofort INTEGER NOT NULL DEFAULT 0 CHECK (sofort IN (0, 1)),
        art TEXT NOT NULL DEFAULT 'ticket' CHECK (art IN ('ticket', 'anmeldung', 'gilde',
            'termin', 'termin_antwort', 'rueckblick')),
        gilde_id INTEGER REFERENCES gilden (id),
        termin_id INTEGER
    )"""


def _schritt_18(verbindung: sqlite3.Connection) -> None:
    """Schema 18: Raid-Anmeldung. Neue Tabellen, neue Spalten der Gilden (Standard Europe/Berlin,
    kein Kanal, keine Rollen) und neue Arten der Bot-Nachrichten; Bestandsdaten bleiben, wie sie
    sind.
    """
    for anweisung in TABELLEN_18:
        verbindung.execute(anweisung)
    _umbauen(
        verbindung,
        "bot_nachrichten",
        BOT_NACHRICHTEN_18,
        "INSERT INTO bot_nachrichten_neu (id, kanal, gesendet, mitglied_id, sofort, art, gilde_id) "
        "SELECT id, kanal, gesendet, mitglied_id, sofort, art, gilde_id FROM bot_nachrichten",
    )
    verbindung.execute("CREATE INDEX bot_nachrichten_termin ON bot_nachrichten (termin_id)")
    fehler = verbindung.execute("PRAGMA foreign_key_check").fetchall()
    if fehler:
        raise RuntimeError(f"Schema 18: {len(fehler)} Zeilen ohne gueltigen Bezug")


def _schritt_19(verbindung: sqlite3.Connection) -> None:
    """Schema 19: eigener Kanal fuer die Rueckblicke. Leer (so stehen alle Gilden danach) heisst wie
    bisher: Der Bot antwortet unter dem Termin-Post. Der Name des Kanals beim Einrichten ist fuer
    die App, wie beim Termin-Kanal.
    """
    verbindung.execute("ALTER TABLE gilden ADD COLUMN rueckblick_kanal_id TEXT")
    verbindung.execute("ALTER TABLE gilden ADD COLUMN rueckblick_kanal_name TEXT")


PLAN_ENTFERNT_20 = """CREATE TABLE plan_entfernt_neu (
        abend_id INTEGER NOT NULL REFERENCES abende (id) ON DELETE CASCADE,
        slug TEXT NOT NULL,
        modus TEXT NOT NULL,
        art TEXT NOT NULL CHECK (art IN ('notiz', 'marker', 'zeichnung')),
        eintrag_id TEXT NOT NULL,
        text_hash TEXT NOT NULL,
        grund TEXT NOT NULL,
        von TEXT NOT NULL CHECK (von IN ('gildenleitung', 'betreiber')),
        zeit TEXT NOT NULL,
        PRIMARY KEY (abend_id, slug, modus, art, eintrag_id, text_hash)
    )"""
PLAN_MELDUNGEN_20 = """CREATE TABLE plan_meldungen_neu (
        id INTEGER PRIMARY KEY,
        gilde_id INTEGER NOT NULL REFERENCES gilden (id) ON DELETE CASCADE,
        abend_id INTEGER REFERENCES abende (id) ON DELETE SET NULL,
        ticket_id INTEGER REFERENCES tickets (id) ON DELETE SET NULL,
        lead_id INTEGER REFERENCES mitglieder (id) ON DELETE SET NULL,
        slug TEXT,
        modus TEXT,
        art TEXT NOT NULL
            CHECK (art IN ('notiz', 'marker', 'zeichnung', 'frage', 'antwort')),
        eintrag_id TEXT NOT NULL,
        ort TEXT NOT NULL,
        kopie TEXT NOT NULL,
        grund TEXT NOT NULL CHECK (grund IN ('name', 'beleidigend', 'anderes')),
        text TEXT NOT NULL DEFAULT '',
        melder_id INTEGER REFERENCES mitglieder (id) ON DELETE SET NULL,
        zeit TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'offen' CHECK (status IN ('offen', 'entfernt', 'bleibt')),
        entschieden_von TEXT CHECK (entschieden_von IN ('gildenleitung', 'betreiber')),
        entschieden_um TEXT,
        begruendung TEXT NOT NULL DEFAULT ''
    )"""


def _schritt_20(verbindung: sqlite3.Connection) -> None:
    """Schema 20: Zeichnungen melden und entfernen. Eine Sperre gilt je Fingerabdruck, eine Meldung
    je Fassung: Aendert der Lead den Eintrag, ist er neu meldbar.
    """
    _umbauen(
        verbindung,
        "plan_entfernt",
        PLAN_ENTFERNT_20,
        "INSERT INTO plan_entfernt_neu (abend_id, slug, modus, art, eintrag_id, text_hash, grund, "
        "von, zeit) SELECT abend_id, slug, modus, art, eintrag_id, text_hash, grund, von, zeit "
        "FROM plan_entfernt",
    )
    _umbauen(
        verbindung,
        "plan_meldungen",
        PLAN_MELDUNGEN_20,
        "INSERT INTO plan_meldungen_neu (id, gilde_id, abend_id, ticket_id, lead_id, slug, modus, "
        "art, eintrag_id, ort, kopie, grund, text, melder_id, zeit, status, entschieden_von, "
        "entschieden_um, begruendung) SELECT id, gilde_id, abend_id, ticket_id, lead_id, slug, "
        "modus, art, eintrag_id, ort, kopie, grund, text, melder_id, zeit, status, "
        "entschieden_von, entschieden_um, begruendung FROM plan_meldungen",
    )
    for anweisung in (
        "CREATE UNIQUE INDEX plan_meldungen_einmal ON plan_meldungen "
        "(abend_id, slug, modus, art, eintrag_id, melder_id, kopie)",
        "CREATE UNIQUE INDEX plan_meldungen_beitrag ON plan_meldungen "
        "(ticket_id, eintrag_id, melder_id) WHERE ticket_id IS NOT NULL",
        "CREATE INDEX plan_meldungen_gilde ON plan_meldungen (gilde_id, status)",
    ):
        verbindung.execute(anweisung)
    fehler = verbindung.execute("PRAGMA foreign_key_check").fetchall()
    if fehler:
        raise RuntimeError(f"Schema 20: {len(fehler)} Zeilen ohne gueltigen Bezug")


ENTSCHEIDUNGEN_21 = """CREATE TABLE entscheidungen_neu (
    mitglied_id INTEGER NOT NULL REFERENCES mitglieder (id) ON DELETE CASCADE,
    art TEXT NOT NULL CHECK (
        art IN ('betreiber_anzeige', 'fehler', 'freiwillig', 'bedingungen', 'alter_18')
    ),
    wert TEXT NOT NULL CHECK (wert IN ('an', 'aus')),
    text_version INTEGER,
    zeit TEXT NOT NULL,
    PRIMARY KEY (mitglied_id, art)
)"""


def _schritt_21(verbindung: sqlite3.Connection) -> None:
    """Schema 21: Rechtstexte. Neu die Art `alter_18`, `gilden.vereinbarung_version` (hoechste
    angenommene Fassung, bleibt auch ohne Verwalter) und `lead_abgegeben` (die Discord-Rolle
    macht ihn dann nicht wieder zum Lead).
    """
    _umbauen(
        verbindung,
        "entscheidungen",
        ENTSCHEIDUNGEN_21,
        "INSERT INTO entscheidungen_neu (mitglied_id, art, wert, text_version, zeit) "
        "SELECT mitglied_id, art, wert, text_version, zeit FROM entscheidungen",
    )
    verbindung.execute("ALTER TABLE gilden ADD COLUMN vereinbarung_version INTEGER")
    verbindung.execute("ALTER TABLE mitgliedschaften ADD COLUMN lead_abgegeben TEXT")
    verbindung.execute(
        "UPDATE gilden SET vereinbarung_version = NULLIF(MAX("
        "COALESCE((SELECT version FROM gilden_zustimmungen z WHERE z.gilde_id = gilden.id), 0), "
        "COALESCE((SELECT MAX(regeln_version) FROM mitgliedschaften m "
        "WHERE m.gilde_id = gilden.id AND m.rolle = 'verwalter'), 0)), 0)"
    )
    fehler = verbindung.execute("PRAGMA foreign_key_check").fetchall()
    if fehler:
        raise RuntimeError(f"Schema 21: {len(fehler)} Zeilen ohne gueltigen Bezug")


PLAN_ENTFERNT_22 = """CREATE TABLE plan_entfernt_neu (
        abend_id INTEGER NOT NULL REFERENCES abende (id) ON DELETE CASCADE,
        slug TEXT NOT NULL,
        modus TEXT NOT NULL,
        art TEXT NOT NULL CHECK (art IN ('notiz', 'marker', 'zeichnung')),
        eintrag_id TEXT NOT NULL,
        text_hash TEXT NOT NULL,
        entscheidung_nr INTEGER NOT NULL,
        grund TEXT NOT NULL,
        von TEXT NOT NULL CHECK (von IN ('gildenleitung', 'betreiber')),
        zeit TEXT NOT NULL,
        PRIMARY KEY (abend_id, slug, modus, art, eintrag_id, text_hash, entscheidung_nr)
    )"""


def _schritt_22(verbindung: sqlite3.Connection) -> None:
    """Schema 22: Entscheidungen zu Meldungen und Sperren. Eine Zeile je Fingerabdruck und
    Entscheidung, damit ein Widerspruch nur seine eigene Sperre aufhebt; Bestand ohne Zuordnung
    gilt bis zum Ende des Abends.
    """
    verbindung.execute("ALTER TABLE plan_meldungen ADD COLUMN entscheidung_nr INTEGER")
    verbindung.execute("ALTER TABLE plan_meldungen ADD COLUMN widerspruch_um TEXT")
    verbindung.execute(
        "UPDATE plan_meldungen SET entscheidung_nr = CASE "
        "WHEN abend_id IS NULL AND ticket_id IS NULL THEN id ELSE "
        "(SELECT MIN(q.id) FROM plan_meldungen q WHERE q.gilde_id = plan_meldungen.gilde_id "
        "AND q.status = plan_meldungen.status AND q.entschieden_um = plan_meldungen.entschieden_um "
        "AND q.abend_id IS plan_meldungen.abend_id AND q.ticket_id IS plan_meldungen.ticket_id "
        "AND q.slug IS plan_meldungen.slug AND q.modus IS plan_meldungen.modus "
        "AND q.art = plan_meldungen.art AND q.eintrag_id = plan_meldungen.eintrag_id "
        "AND q.kopie = plan_meldungen.kopie) END WHERE status != 'offen'"
    )
    _umbauen(
        verbindung,
        "plan_entfernt",
        PLAN_ENTFERNT_22,
        "INSERT INTO plan_entfernt_neu (abend_id, slug, modus, art, eintrag_id, text_hash, "
        "entscheidung_nr, grund, von, zeit) SELECT e.abend_id, e.slug, e.modus, e.art, "
        "e.eintrag_id, e.text_hash, COALESCE((SELECT MIN(p.entscheidung_nr) FROM plan_meldungen p "
        "WHERE p.abend_id = e.abend_id AND p.slug = e.slug AND p.modus = e.modus "
        "AND p.status = 'entfernt' AND p.entschieden_um = e.zeit), 0), e.grund, e.von, e.zeit "
        "FROM plan_entfernt e",
    )
    verbindung.execute(
        "CREATE INDEX plan_entfernt_entscheidung ON plan_entfernt (abend_id, entscheidung_nr)"
    )
    verbindung.execute("ALTER TABLE gilden_vorgaenge ADD COLUMN fassung INTEGER")
    fehler = verbindung.execute("PRAGMA foreign_key_check").fetchall()
    if fehler:
        raise RuntimeError(f"Schema 22: {len(fehler)} Zeilen ohne gueltigen Bezug")


# Schema 23: Spalten mit Vorgabe Deutsch. Bisher gab es nur deutsche Texte, darum gilt die Vorgabe
# fuer alle bestehenden Zeilen; Spalten ohne Vorgabe (NULL ohne Zustimmung) setzt Schritt 23 nach.
SPRACHE_23 = (
    # Nachweise einer Zustimmung (Art. 7 Abs. 1 DSGVO): Fassung plus Sprache.
    "ALTER TABLE entscheidungen ADD COLUMN sprache TEXT NOT NULL DEFAULT 'de'",
    "ALTER TABLE wahl_verlauf ADD COLUMN sprache TEXT NOT NULL DEFAULT 'de'",
    "ALTER TABLE plan_bestaetigungen ADD COLUMN sprache TEXT NOT NULL DEFAULT 'de'",
    "ALTER TABLE gilden_zustimmungen ADD COLUMN sprache TEXT NOT NULL DEFAULT 'de'",
    "ALTER TABLE mitgliedschaften ADD COLUMN regeln_sprache TEXT",
    "ALTER TABLE hilfesitzungen ADD COLUMN zustimmung_sprache TEXT",
    "ALTER TABLE nachweise ADD COLUMN sprache TEXT",
    # Laufende Anmeldungen im Browser: die Sprache der Seite, auf der sie begannen, fuer den
    # Rueckweg von Discord (der ohne `?sprache=` kommt).
    "ALTER TABLE anmelde_tickets ADD COLUMN sprache TEXT NOT NULL DEFAULT 'de'",
    "ALTER TABLE gilden_vorgaenge ADD COLUMN sprache TEXT NOT NULL DEFAULT 'de'",
    "UPDATE mitgliedschaften SET regeln_sprache = 'de' WHERE regeln_version IS NOT NULL",
    "UPDATE hilfesitzungen SET zustimmung_sprache = 'de' WHERE zustimmung_text IS NOT NULL",
    "UPDATE nachweise SET sprache = 'de' WHERE version IS NOT NULL",
)


def _schritt_23(verbindung: sqlite3.Connection) -> None:
    """Schema 23: Sprache in den Nachweisen und in laufenden Browser-Anmeldungen. Bestehende Zeilen
    bekommen Deutsch, sonst bleibt alles, wie es ist.
    """
    for anweisung in SPRACHE_23:
        verbindung.execute(anweisung)


def _schritt_24(verbindung: sqlite3.Connection) -> None:
    """Schema 24: Sprache der Gilde fuer Discord. Bestehende Gilden bleiben Deutsch, neue bekommen
    die Sprache der Zustimmungsseite.
    """
    verbindung.execute("ALTER TABLE gilden ADD COLUMN sprache TEXT NOT NULL DEFAULT 'de'")


def _schritt_25(verbindung: sqlite3.Connection) -> None:
    """Schema 25: Glocke und Ticket-Saetze ohne fertigen Text; die App setzt den Satz in ihrer
    Sprache. Alte Zeilen behalten ihren deutschen Text (`werte` bzw. `satz` NULL).
    """
    verbindung.execute("ALTER TABLE glocke ADD COLUMN werte TEXT")
    verbindung.execute(
        "ALTER TABLE ticket_nachrichten ADD COLUMN satz TEXT CHECK (satz IN ('auto_geschlossen'))"
    )


def schritte(heimat: Heimatgilde) -> list:
    """Alle Migrationsschritte; ab Schritt 12 brauchen sie die Heimatgilde aus der Konfiguration."""
    return [
        _schritt_1,
        _schritt_2,
        _schritt_3,
        _schritt_4,
        _schritt_5,
        _schritt_6,
        _schritt_7,
        _schritt_8,
        _schritt_9,
        _schritt_10,
        _schritt_11,
        partial(_schritt_12, heimat),
        partial(_schritt_13, heimat),
        _schritt_14,
        partial(_schritt_15, heimat),
        _schritt_16,
        _schritt_17,
        _schritt_18,
        _schritt_19,
        _schritt_20,
        _schritt_21,
        _schritt_22,
        _schritt_23,
        _schritt_24,
        _schritt_25,
    ]


SCHEMA = 25
# Ohne Konfiguration (Werkzeuge, Probeoeffnungen): Gilde mit Platzhalter-Kennung.
HEIMAT_LOKAL = Heimatgilde("0", "Gilde")


class Datenbank:
    """Zugriff auf die Server-Datenbank; jede Nutzung oeffnet ihre eigene Verbindung."""

    def __init__(
        self,
        pfad: str | Path,
        schluessel: str | None = None,
        heimat: Heimatgilde = HEIMAT_LOKAL,
        empfaenger: str | None = None,
        sicherung_ordner: Path | None = None,
    ):
        self.pfad = Path(pfad)
        # Arbeit, die erst nach dem Speichern einer Transaktion laufen darf (`nach_speichern`).
        self._nach_speichern: dict[int, list[Callable[[], None]]] = {}
        self.schluessel = verschluesselung.schluessel_pruefen(schluessel)
        self.empfaenger = verschluesselung.empfaenger_pruefen(empfaenger)
        self.pfad.parent.mkdir(parents=True, exist_ok=True)
        if self.schluessel is not None and verschluesselung.ist_klartext(self.pfad):
            verschluesselung.umschluesseln(self.pfad, self.schluessel, self.empfaenger)
        verbindung = verschluesselung.oeffnen(self.pfad, self.schluessel)
        try:
            verbindung.execute("PRAGMA journal_mode=WAL")
            alt = sqlite_schema.version(verbindung)
            alle = schritte(heimat)
            if 0 < alt < len(alle):
                # Selbst statt in kern: die Kopie muss denselben Schluessel tragen wie die Datei.
                verschluesselung.kopie_verpacken(
                    verbindung,
                    self.pfad.with_name(f"{self.pfad.stem}.v{alt}.bak"),
                    self.schluessel,
                    self.empfaenger,
                )
            sqlite_schema.migrieren(verbindung, alle)
        finally:
            verbindung.close()
        # Erst jetzt, nachdem die verschluesselte Datenbank geprueft aufgegangen und migriert ist.
        verschluesselung.klartext_kopien_loeschen(self.pfad, self.schluessel, sicherung_ordner)

    def oeffnen(self, **optionen) -> sqlite3.Connection:
        """Rohe Verbindung mit dem Schluessel dieser Datenbank (Werkzeuge, Tests, Sicherung)."""
        return verschluesselung.oeffnen(self.pfad, self.schluessel, **optionen)

    @contextmanager
    def verbinden(self):
        """Verbindung mit Zeilen als Mapping; die Transaktion wird bei Erfolg gespeichert."""
        verbindung = self.oeffnen(timeout=10, isolation_level=None)
        verbindung.row_factory = verschluesselung.zeilen_fabrik(self.schluessel)
        verbindung.execute("PRAGMA foreign_keys=ON")
        verbindung.execute("BEGIN IMMEDIATE")
        danach = self._nach_speichern.setdefault(id(verbindung), [])
        try:
            yield verbindung
        except BaseException:
            verbindung.execute("ROLLBACK")
            raise
        else:
            verbindung.execute("COMMIT")
            for arbeit in danach:
                arbeit()
        finally:
            self._nach_speichern.pop(id(verbindung), None)
            verbindung.close()

    def nach_speichern(self, verbindung: sqlite3.Connection, arbeit: Callable[[], None]) -> None:
        """Fuehrt `arbeit` aus, sobald die Transaktion von `verbindung` gespeichert ist; bei einem
        Abbruch nie. Fuer Dateien neben der Datenbank (Entzugsliste), die sonst einen Stand
        festhielten, den es nie gab.
        """
        self._nach_speichern[id(verbindung)].append(arbeit)

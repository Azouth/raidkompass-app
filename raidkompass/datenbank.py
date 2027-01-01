"""Lokale Datenbank `coach.db`: Logs, Kaempfe, eigene Werte, eigene Konten. Je Aufruf eine eigene
Verbindung, weil pywebview die Api aus mehreren Threads ruft und SQLite-Verbindungen nicht
geteilt werden duerfen; WAL erlaubt Lesen waehrend des Imports. Werte anderer Spieler werden
nicht gespeichert. Migrationen laufen ueber `kern.sqlite_schema` mit Sicherung.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from kern import sqlite_schema

from raidkompass import serverzeit
from raidkompass.kampf import EigeneWerte, Kampf

DATEINAME = "coach.db"
STATUS_WARTET, STATUS_FERTIG, STATUS_ABGELEHNT, STATUS_FEHLER = (
    "wartet",
    "fertig",
    "abgelehnt",
    "fehler",
)


TABELLEN_1 = [
    """CREATE TABLE logs (
        id INTEGER PRIMARY KEY,
        hash TEXT NOT NULL UNIQUE,
        pfad TEXT NOT NULL,
        groesse INTEGER NOT NULL,
        geaendert REAL NOT NULL,
        quelle TEXT NOT NULL CHECK (quelle IN ('ordner', 'hand')),
        status TEXT NOT NULL DEFAULT 'wartet'
            CHECK (status IN ('wartet', 'fertig', 'abgelehnt', 'fehler')),
        grund TEXT NOT NULL DEFAULT '',
        versuche INTEGER NOT NULL DEFAULT 0,
        prioritaet INTEGER NOT NULL DEFAULT 0,
        ei_version TEXT,
        json_datei TEXT,
        eingelesen TEXT
    )""",
    """CREATE INDEX logs_status ON logs (status, geaendert)""",
    """CREATE TABLE kaempfe (
        id INTEGER PRIMARY KEY,
        log_id INTEGER NOT NULL UNIQUE REFERENCES logs (id) ON DELETE CASCADE,
        boss_id INTEGER NOT NULL,
        boss_name TEXT NOT NULL,
        kategorie TEXT NOT NULL,
        modus TEXT NOT NULL CHECK (modus IN ('normal', 'cm', 'lcm')),
        erfolg INTEGER NOT NULL,
        start_utc TEXT NOT NULL,
        dauer_ms INTEGER NOT NULL,
        gw2_build INTEGER NOT NULL,
        arc_version TEXT NOT NULL,
        healing_daten INTEGER NOT NULL,
        spieler_anzahl INTEGER NOT NULL,
        aufzeichner_konto TEXT NOT NULL
    )""",
    """CREATE INDEX kaempfe_boss ON kaempfe (boss_id, modus, start_utc)""",
    """CREATE TABLE eigene_werte (
        kampf_id INTEGER PRIMARY KEY REFERENCES kaempfe (id) ON DELETE CASCADE,
        konto TEXT NOT NULL,
        spezialisierung TEXT NOT NULL,
        gruppe INTEGER NOT NULL,
        boss_dps INTEGER NOT NULL,
        boss_schaden INTEGER NOT NULL,
        squad_anteil REAL,
        quickness_gruppe REAL,
        alacrity_gruppe REAL,
        downs INTEGER NOT NULL,
        tode INTEGER NOT NULL
    )""",
    """CREATE TABLE eigene_konten (
        konto TEXT PRIMARY KEY,
        seit TEXT NOT NULL
    )""",
]


def _schritt_1(verbindung: sqlite3.Connection) -> None:
    """Schema 1: die Tabellen. Kein `executescript`: es beendet die offene Transaktion, in der
    `migrieren` die Versionsnummer mitschreibt.
    """
    for anweisung in TABELLEN_1:
        verbindung.execute(anweisung)


ROLLEN = ("dps", "quickness", "alacrity", "heiler")

TABELLEN_2 = [
    # Vorgabe 1: jeder aeltere Cache ist ohne Phasen entstanden.
    "ALTER TABLE logs ADD COLUMN cache_stand INTEGER NOT NULL DEFAULT 1",
    # Die Liste steht ausgeschrieben: ein Migrationsschritt darf sich spaeter nie mehr aendern.
    """CREATE TABLE rollen_bestaetigt (
        kampf_id INTEGER PRIMARY KEY REFERENCES kaempfe (id) ON DELETE CASCADE,
        rolle TEXT NOT NULL CHECK (rolle IN ('dps', 'quickness', 'alacrity', 'heiler')),
        zeit TEXT NOT NULL
    )""",
]


def _schritt_2(verbindung: sqlite3.Connection) -> None:
    """Schema 2: Cache-Stand je Log und die Rollen, die der Spieler selbst bestaetigt hat."""
    for anweisung in TABELLEN_2:
        verbindung.execute(anweisung)


TABELLEN_3 = [
    # NULL heisst: noch nicht ermittelt; das Aufbereiten traegt es aus dem Cache nach.
    "ALTER TABLE eigene_werte ADD COLUMN rolle TEXT",
    "ALTER TABLE eigene_werte ADD COLUMN massstab TEXT",
]


def _schritt_3(verbindung: sqlite3.Connection) -> None:
    """Schema 3: geschaetzte Rolle und Massstab je Kampf (Verlauf trennt Heiler und Schaden)."""
    for anweisung in TABELLEN_3:
        verbindung.execute(anweisung)


TABELLEN_4 = [
    """CREATE TABLE ich_gewaehlt (
        kampf_id INTEGER PRIMARY KEY REFERENCES kaempfe (id) ON DELETE CASCADE,
        konto TEXT NOT NULL,
        zeit TEXT NOT NULL
    )""",
]


def _schritt_4(verbindung: sqlite3.Connection) -> None:
    """Schema 4: selbst gewaehlte Figur je Kampf (wenn "ich" im Log nicht eindeutig ist)."""
    for anweisung in TABELLEN_4:
        verbindung.execute(anweisung)


def _schritt_5(verbindung: sqlite3.Connection) -> None:
    """Schema 5: unklare Rollen-Schaetzungen leeren, damit das Aufbereiten sie mit der neuen
    Schwelle neu schaetzt; das Nachtragen fasst sonst nur Kaempfe ohne Rolle an.
    """
    verbindung.execute(
        "UPDATE eigene_werte SET rolle = NULL, massstab = NULL WHERE massstab = 'unklar'"
    )


TABELLEN_6 = [
    # server_id: Nummer des Abends auf dem Server (None, solange er dort nicht bekannt ist).
    """CREATE TABLE abende (
        id INTEGER PRIMARY KEY,
        server_id INTEGER,
        start_utc TEXT NOT NULL,
        ende_utc TEXT,
        auto_ende_utc TEXT NOT NULL,
        kuerzel_an INTEGER NOT NULL DEFAULT 0
    )""",
]


def _schritt_6(verbindung: sqlite3.Connection) -> None:
    """Schema 6: gestartete Raid-Abende (Start, Ende, Auto-Ende, Kontokuerzel freigegeben)."""
    for anweisung in TABELLEN_6:
        verbindung.execute(anweisung)


SCHRITTE = [_schritt_1, _schritt_2, _schritt_3, _schritt_4, _schritt_5, _schritt_6]


_KAMPF_MIT_WERTEN = (
    "SELECT k.*, w.konto, w.spezialisierung, w.gruppe, w.boss_dps, w.boss_schaden, w.squad_anteil, "
    "w.quickness_gruppe, w.alacrity_gruppe, w.rolle, w.massstab "
    "FROM kaempfe k LEFT JOIN eigene_werte w ON w.kampf_id = k.id "
)


class Datenbank:
    """Zugriff auf `coach.db` im Datenordner. Jede Methode oeffnet ihre eigene Verbindung."""

    def __init__(self, ordner: str | Path):
        self.pfad = Path(ordner) / DATEINAME
        self.pfad.parent.mkdir(parents=True, exist_ok=True)
        verbindung = sqlite3.connect(self.pfad)
        try:
            verbindung.execute("PRAGMA journal_mode=WAL")
            alt = sqlite_schema.version(verbindung)
            sicherung = self.pfad.with_name(f"coach.v{alt}.bak")
            sqlite_schema.migrieren(verbindung, SCHRITTE, sicherung)
        finally:
            verbindung.close()

    def verbinden(self):
        """Verbindung zum Schreiben, Zeilen als Mapping; die Transaktion gilt erst bei Erfolg.
        Sie nimmt die Schreibsperre gleich zu Beginn, damit ein Lesen-dann-Schreiben nie an einem
        inzwischen veralteten Stand scheitert.
        """
        return self._transaktion("BEGIN IMMEDIATE")

    def lesen(self):
        """Verbindung nur zum Lesen: ein fester Stand ohne Schreibsperre. Mit WAL wartet sie nie
        auf einen laufenden Import, und der Import nie auf sie.
        """
        return self._transaktion("BEGIN")

    @contextmanager
    def _transaktion(self, beginn: str):
        verbindung = sqlite3.connect(self.pfad, timeout=10, isolation_level=None)
        verbindung.row_factory = sqlite3.Row
        verbindung.execute("PRAGMA foreign_keys=ON")
        verbindung.execute(beginn)
        try:
            yield verbindung
        except BaseException:
            verbindung.execute("ROLLBACK")
            raise
        else:
            verbindung.execute("COMMIT")
        finally:
            verbindung.close()

    # ---------------------------------------------------------------- Logs

    def log_hinzufuegen(
        self, hash_: str, pfad: str, groesse: int, geaendert: float, quelle: str
    ) -> tuple[int, bool]:
        """Merkt ein Log vor: (id, neu). Dasselbe Log (Hash) wird nie doppelt gefuehrt."""
        with self.verbinden() as db:
            zeile = db.execute("SELECT id FROM logs WHERE hash = ?", (hash_,)).fetchone()
            if zeile:
                return zeile["id"], False
            lauf = db.execute(
                "INSERT INTO logs (hash, pfad, groesse, geaendert, quelle) VALUES (?, ?, ?, ?, ?)",
                (hash_, pfad, groesse, geaendert, quelle),
            )
            return lauf.lastrowid, True

    def hash_bekannt(self, hash_: str) -> bool:
        """Ob ein Log mit diesem Hash schon gefuehrt wird (egal in welchem Status)."""
        with self.lesen() as db:
            return db.execute("SELECT 1 FROM logs WHERE hash = ?", (hash_,)).fetchone() is not None

    def logs_wartend(self, max_versuche: int, limit: int) -> list[dict]:
        """Wartende Logs: vorgezogene zuerst, dann neueste (nach Datei-Aenderungszeit)."""
        with self.lesen() as db:
            zeilen = db.execute(
                "SELECT * FROM logs WHERE status = 'wartet' AND versuche < ? "
                "ORDER BY prioritaet DESC, geaendert DESC, id DESC LIMIT ?",
                (max_versuche, limit),
            ).fetchall()
        return [dict(z) for z in zeilen]

    def log_vorziehen(self, log_id: int) -> None:
        """Zieht ein wartendes Log in der Warteschlange nach vorn (Klick auf einen Kampf)."""
        with self.verbinden() as db:
            db.execute(
                "UPDATE logs SET prioritaet = 1 WHERE id = ? AND status = 'wartet'", (log_id,)
            )

    def log_status(self, log_id: int) -> str | None:
        """Status eines Logs (`wartet`, `fertig`, `abgelehnt`, `fehler`); None, wenn unbekannt."""
        with self.lesen() as db:
            zeile = db.execute("SELECT status FROM logs WHERE id = ?", (log_id,)).fetchone()
        return zeile["status"] if zeile else None

    def bekannte_dateien(self) -> set[tuple[str, int, float]]:
        """(Pfad, Groesse, Zeit) aller gefuehrten Logs, damit der Waechter sie nicht neu liest."""
        with self.lesen() as db:
            return {
                (z["pfad"], z["groesse"], z["geaendert"])
                for z in db.execute("SELECT pfad, groesse, geaendert FROM logs")
            }

    def log_abgelehnt(self, log_id: int, grund: str, ei_version: str) -> None:
        """EI hat das Log abgelehnt (erwartet, wird nicht wiederholt)."""
        self._log_ende(log_id, STATUS_ABGELEHNT, grund, ei_version)

    def log_fehler(self, log_id: int, grund: str, ei_version: str, max_versuche: int) -> str:
        """Zaehlt einen Fehlversuch. Bis `max_versuche` bleibt das Log `wartet`, danach `fehler`."""
        with self.verbinden() as db:
            db.execute("UPDATE logs SET versuche = versuche + 1 WHERE id = ?", (log_id,))
            versuche = db.execute("SELECT versuche FROM logs WHERE id = ?", (log_id,)).fetchone()
            status = STATUS_FEHLER if versuche["versuche"] >= max_versuche else STATUS_WARTET
            db.execute(
                "UPDATE logs SET status = ?, grund = ?, ei_version = ? WHERE id = ?",
                (status, grund, ei_version, log_id),
            )
        return status

    def log_erneut(self, log_id: int) -> None:
        """Setzt ein abgelehntes oder fehlerhaftes Log fuer einen neuen Versuch zurueck."""
        with self.verbinden() as db:
            db.execute(
                "UPDATE logs SET status = 'wartet', grund = '', versuche = 0 "
                "WHERE id = ? AND status IN ('abgelehnt', 'fehler')",
                (log_id,),
            )

    def _log_ende(self, log_id: int, status: str, grund: str, ei_version: str) -> None:
        """Setzt Endstatus, Grund und EI-Version eines Logs."""
        with self.verbinden() as db:
            db.execute(
                "UPDATE logs SET status = ?, grund = ?, ei_version = ?, eingelesen = ? "
                "WHERE id = ?",
                (status, grund, ei_version, serverzeit.jetzt(), log_id),
            )

    # ---------------------------------------------------------------- Kaempfe

    def kampf_speichern(
        self,
        log_id: int,
        kampf: Kampf,
        werte: EigeneWerte | None,
        ei_version: str,
        json_datei: str,
        cache_stand: int = 1,
    ) -> int:
        """Speichert Kampf, eigene Werte und den Status `fertig` in einer Transaktion. Die Vorgabe
        `cache_stand` 1 ist die sichere Seite: ein Cache unbekannter Herkunft wird neu
        aufbereitet.
        """
        felder = asdict(kampf)
        felder["erfolg"], felder["healing_daten"] = int(kampf.erfolg), int(kampf.healing_daten)
        with self.verbinden() as db:
            db.execute("DELETE FROM kaempfe WHERE log_id = ?", (log_id,))
            lauf = db.execute(
                "INSERT INTO kaempfe (log_id, boss_id, boss_name, kategorie, modus, erfolg, "
                "start_utc, dauer_ms, gw2_build, arc_version, healing_daten, spieler_anzahl, "
                "aufzeichner_konto) VALUES (:log_id, :boss_id, :boss_name, :kategorie, :modus, "
                ":erfolg, :start_utc, :dauer_ms, :gw2_build, :arc_version, :healing_daten, "
                ":spieler_anzahl, :aufzeichner_konto)",
                {"log_id": log_id, **felder},
            )
            kampf_id = lauf.lastrowid
            if werte is not None:
                _werte_einfuegen(db, kampf_id, werte)
            db.execute(
                "UPDATE logs SET status = 'fertig', grund = '', ei_version = ?, json_datei = ?, "
                "eingelesen = ?, cache_stand = ? WHERE id = ?",
                (ei_version, json_datei, serverzeit.jetzt(), cache_stand, log_id),
            )
        return kampf_id

    def kaempfe_zeitraum(self, von_utc: str, bis_utc: str) -> list[dict]:
        """Kaempfe mit Beginn in [von_utc, bis_utc) samt meinen Werten, aelteste zuerst (Abend)."""
        with self.lesen() as db:
            zeilen = db.execute(
                _KAMPF_MIT_WERTEN + "WHERE k.start_utc >= ? AND k.start_utc < ? "
                "ORDER BY k.start_utc, k.id",
                (von_utc, bis_utc),
            ).fetchall()
        return [dict(z) for z in zeilen]

    def kampf(self, kampf_id: int | None = None) -> dict | None:
        """Ein Kampf mit meinen Werten; ohne Nummer der neueste Kampf, bei dem ich vorkomme."""
        with self.lesen() as db:
            return _kampf(db, kampf_id)

    def kaempfe(
        self,
        boss_id: int | None = None,
        nur_kills: bool = False,
        seite: int = 0,
        je_seite: int = 50,
    ) -> tuple[list[dict], int]:
        """Seite der Kampfliste (neueste zuerst) und die Gesamtzahl der Treffer."""
        filter_ = {"boss": boss_id, "kills": int(nur_kills)}
        wo = "WHERE (:boss IS NULL OR k.boss_id = :boss) AND (:kills = 0 OR k.erfolg = 1) "
        with self.lesen() as db:
            # `wo` ist ein festes SQL-Stueck; die Werte gehen als Parameter.
            gesamt = db.execute("SELECT COUNT(*) FROM kaempfe k " + wo, filter_).fetchone()[0]  # nosec B608
            zeilen = db.execute(
                _KAMPF_MIT_WERTEN + wo + "ORDER BY k.start_utc DESC, k.id DESC "
                "LIMIT :limit OFFSET :offset",
                {**filter_, "limit": je_seite, "offset": seite * je_seite},
            ).fetchall()
        return [dict(z) for z in zeilen], gesamt

    def problem_logs(self) -> list[dict]:
        """Abgelehnte und fehlerhafte Logs mit Grund, neueste zuerst."""
        with self.lesen() as db:
            zeilen = db.execute(
                "SELECT id, pfad, status, grund, versuche, geaendert FROM logs "
                "WHERE status IN ('abgelehnt', 'fehler') ORDER BY geaendert DESC"
            ).fetchall()
        return [dict(z) for z in zeilen]

    def zaehler(self) -> dict[str, int]:
        """Anzahl der Logs je Status (immer alle vier Schluessel)."""
        ergebnis = dict.fromkeys((STATUS_WARTET, STATUS_FERTIG, STATUS_ABGELEHNT, STATUS_FEHLER), 0)
        with self.lesen() as db:
            for zeile in db.execute("SELECT status, COUNT(*) AS n FROM logs GROUP BY status"):
                ergebnis[zeile["status"]] = zeile["n"]
        return ergebnis

    def letzte_auswertung(self) -> tuple[str, str] | None:
        """(Status, Grund) des zuletzt abgeschlossenen Logs, None wenn es noch keins gibt."""
        with self.lesen() as db:
            zeile = db.execute(
                "SELECT status, grund FROM logs WHERE status != ? "
                "ORDER BY eingelesen DESC, id DESC LIMIT 1",
                (STATUS_WARTET,),
            ).fetchone()
        return (zeile["status"], zeile["grund"]) if zeile else None

    # ---------------------------------------------------------------- Cache-Stand

    def logs_cache_alt(self, stand: int, n: int, ausser: Iterable[int] = ()) -> list[dict]:
        """Bis zu `n` ausgewertete Logs mit Cache unter `stand`, neueste zuerst; `ausser`: in dieser
        Sitzung aufgegebene Log-Nummern.
        """
        with self.lesen() as db:
            zeilen = db.execute(
                "SELECT * FROM logs WHERE status = 'fertig' AND cache_stand < ? "
                "AND id NOT IN (SELECT value FROM json_each(?)) "
                "ORDER BY geaendert DESC, id DESC LIMIT ?",
                (stand, json.dumps(list(ausser)), n),
            ).fetchall()
        return [dict(z) for z in zeilen]

    def cache_stand_setzen(self, log_id: int, stand: int) -> None:
        """Merkt den Stand des Caches eines Logs (nach dem Aufbereiten)."""
        with self.verbinden() as db:
            db.execute("UPDATE logs SET cache_stand = ? WHERE id = ?", (stand, log_id))

    def cache_stand_zahlen(self, stand: int) -> dict[str, int]:
        """Ausgewertete Logs gesamt und davon mit einem Cache unter `stand` (Fortschritt)."""
        with self.lesen() as db:
            zeile = db.execute(
                "SELECT COUNT(*) AS gesamt, COALESCE(SUM(cache_stand < ?), 0) AS alt "
                "FROM logs WHERE status = 'fertig'",
                (stand,),
            ).fetchone()
        return {"gesamt": zeile["gesamt"], "alt": zeile["alt"]}

    def kampf_ids_mit_stand(self, stand: int) -> list[int]:
        """Kaempfe, deren Cache mindestens `stand` hat, neueste zuerst (Berichte vorrechnen)."""
        with self.lesen() as db:
            zeilen = db.execute(
                "SELECT k.id FROM kaempfe k JOIN logs l ON l.id = k.log_id "
                "WHERE l.cache_stand >= ? ORDER BY k.start_utc DESC, k.id DESC",
                (stand,),
            ).fetchall()
        return [z["id"] for z in zeilen]

    # ---------------------------------------------------------------- Rollen

    def rolle_setzen(self, kampf_id: int, rolle: str) -> None:
        """Merkt die Rolle, die der Spieler fuer sich in einem Kampf bestaetigt hat."""
        if rolle not in ROLLEN:
            raise ValueError(f"unbekannte Rolle: {rolle!r}")
        with self.verbinden() as db:
            db.execute(
                "INSERT INTO rollen_bestaetigt (kampf_id, rolle, zeit) VALUES (?, ?, ?) "
                "ON CONFLICT (kampf_id) DO UPDATE SET rolle = excluded.rolle, zeit = excluded.zeit",
                # Mikrosekunden: der Vorschlag nimmt die neueste Antwort, auch zwei je Sekunde.
                (kampf_id, rolle, datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")),
            )

    def ich_setzen(self, kampf_id: int, konto: str, werte: EigeneWerte) -> None:
        """Merkt die selbst gewaehlte Figur eines Kampfes und ersetzt dessen eigene Werte."""
        with self.verbinden() as db:
            db.execute(
                "INSERT INTO ich_gewaehlt (kampf_id, konto, zeit) VALUES (?, ?, ?) "
                "ON CONFLICT (kampf_id) DO UPDATE SET konto = excluded.konto, zeit = excluded.zeit",
                (kampf_id, konto, serverzeit.jetzt()),
            )
            db.execute("DELETE FROM eigene_werte WHERE kampf_id = ?", (kampf_id,))
            _werte_einfuegen(db, kampf_id, werte)

    def ich_gewaehlt(self, kampf_id: int) -> str | None:
        """Das Konto, das der Spieler in diesem Kampf als "ich" gewaehlt hat; sonst None."""
        with self.lesen() as db:
            return _ich_gewaehlt(db, kampf_id)

    def rolle_lesen(self, kampf_id: int) -> str | None:
        """Die bestaetigte Rolle eines Kampfes; None, wenn nicht gefragt oder nicht beantwortet."""
        with self.lesen() as db:
            return _rolle(db, kampf_id)

    def kaempfe_ohne_rolle(self, n: int, ausser: Iterable[int] = ()) -> list[dict]:
        """Bis zu `n` eigene Kaempfe ohne geschaetzte Rolle, neueste zuerst; `ausser`: in dieser
        Sitzung aufgegebene Kampf-Nummern.
        """
        with self.lesen() as db:
            zeilen = db.execute(
                "SELECT k.id AS kampf_id, w.konto, l.json_datei FROM kaempfe k "
                "JOIN eigene_werte w ON w.kampf_id = k.id JOIN logs l ON l.id = k.log_id "
                "WHERE w.massstab IS NULL AND k.id NOT IN (SELECT value FROM json_each(?)) "
                "ORDER BY k.start_utc DESC, k.id DESC LIMIT ?",
                (json.dumps(list(ausser)), n),
            ).fetchall()
        return [dict(z) for z in zeilen]

    def rolle_schaetzung_setzen(self, kampf_id: int, rolle: str | None, massstab: str) -> None:
        """Merkt die geschaetzte Rolle eines Kampfes (nachgetragen aus dem Cache)."""
        with self.verbinden() as db:
            db.execute(
                "UPDATE eigene_werte SET rolle = ?, massstab = ? WHERE kampf_id = ?",
                (rolle, massstab, kampf_id),
            )

    def rolle_vorschlag(self, konto: str, spez: str) -> str | None:
        """Letzte bestaetigte Rolle zu Konto und Spezialisierung; sonst None."""
        with self.lesen() as db:
            return _rolle_vorschlag(db, konto, spez)

    def golem_bestwert(
        self,
        spezialisierung: str,
        kategorie: str,
        boss_ids: list[int],
        spieler: int,
        bruch: dict | None = None,
    ) -> dict | None:
        """Hoechster eigener DPS am Golem mit dieser Spezialisierung, sonst None. Nur Kills, nur an
        `boss_ids`; nach einem Bruch in `patches.json` nur Kaempfe ab ihm.
        """
        bruch = bruch or {}
        with self.lesen() as db:
            zeile = db.execute(
                "SELECT w.boss_dps AS dps, k.start_utc AS datum FROM kaempfe k "
                "JOIN eigene_werte w ON w.kampf_id = k.id "
                "WHERE w.spezialisierung = :spez AND k.kategorie = :kategorie AND k.erfolg = 1 "
                "AND k.spieler_anzahl = :spieler "
                "AND k.boss_id IN (SELECT value FROM json_each(:bosse)) "
                "AND (:datum IS NULL OR CASE WHEN :build IS NOT NULL AND k.gw2_build > 0 "
                "THEN k.gw2_build >= :build ELSE substr(k.start_utc, 1, 10) >= :datum END) "
                "ORDER BY w.boss_dps DESC, k.start_utc DESC LIMIT 1",
                {
                    "spez": spezialisierung,
                    "kategorie": kategorie,
                    "spieler": spieler,
                    "bosse": json.dumps(boss_ids),
                    "datum": bruch.get("datum"),
                    "build": bruch.get("build"),
                },
            ).fetchone()
        return dict(zeile) if zeile else None

    # ---------------------------------------------------------------- Eigene Konten

    def konto_merken(self, konto: str) -> None:
        """Merkt ein eigenes GW2-Konto (nur aus Logs des eigenen Ordners aufrufen)."""
        with self.verbinden() as db:
            db.execute(
                "INSERT OR IGNORE INTO eigene_konten (konto, seit) VALUES (?, ?)",
                (konto, serverzeit.jetzt()),
            )

    def abend_anlegen(
        self,
        start_utc: str,
        auto_ende_utc: str,
        server_id: int | None = None,
        kuerzel_an: bool = False,
    ) -> int:
        """Legt einen gestarteten Raid-Abend an und gibt seine lokale Nummer zurueck."""
        with self.verbinden() as db:
            zeiger = db.execute(
                "INSERT INTO abende (server_id, start_utc, auto_ende_utc, kuerzel_an) "
                "VALUES (?, ?, ?, ?)",
                (server_id, start_utc, auto_ende_utc, int(kuerzel_an)),
            )
            return int(zeiger.lastrowid)

    def abend_beenden(self, abend_id: int, ende_utc: str) -> None:
        """Setzt das Ende eines Abends; ein schon beendeter Abend behaelt sein erstes Ende."""
        with self.verbinden() as db:
            db.execute(
                "UPDATE abende SET ende_utc = ? WHERE id = ? AND ende_utc IS NULL",
                (ende_utc, abend_id),
            )

    def abende(self) -> list[dict]:
        """Alle gestarteten Abende, aeltester zuerst."""
        with self.lesen() as db:
            zeilen = db.execute("SELECT * FROM abende ORDER BY start_utc, id").fetchall()
        return [dict(z) for z in zeilen]

    def eigene_konten(self) -> set[str]:
        """Alle bekannten eigenen Konten."""
        with self.lesen() as db:
            return _eigene_konten(db)

    def bericht_stand(self, kampf_id: int) -> dict | None:
        """Was der Bericht eines Kampfes aus der Datenbank braucht, aus einem Stand: `log` (hash,
        json_datei, cache_stand), `kampf`, `bestaetigt`, `vorschlag`, `konten`, `gewaehlt`. None,
        wenn Kampf oder Cache-Datei fehlen.
        """
        with self.lesen() as db:
            log = db.execute(
                "SELECT l.hash, l.json_datei, l.cache_stand FROM logs l "
                "JOIN kaempfe k ON k.log_id = l.id WHERE k.id = ?",
                (kampf_id,),
            ).fetchone()
            kampf = _kampf(db, kampf_id)
            if log is None or not log["json_datei"] or kampf is None:
                return None
            return {
                "log": dict(log),
                "kampf": kampf,
                "bestaetigt": _rolle(db, kampf_id),
                "vorschlag": _rolle_vorschlag(db, kampf["konto"], kampf["spezialisierung"])
                if kampf.get("konto")
                else None,
                "konten": _eigene_konten(db),
                "gewaehlt": _ich_gewaehlt(db, kampf_id),
            }


def _kampf(db: sqlite3.Connection, kampf_id: int | None) -> dict | None:
    zeile = db.execute(
        _KAMPF_MIT_WERTEN + "WHERE (:id IS NULL AND w.kampf_id IS NOT NULL) OR k.id = :id "
        "ORDER BY k.start_utc DESC, k.id DESC LIMIT 1",
        {"id": kampf_id},
    ).fetchone()
    return dict(zeile) if zeile else None


def _ich_gewaehlt(db: sqlite3.Connection, kampf_id: int) -> str | None:
    zeile = db.execute("SELECT konto FROM ich_gewaehlt WHERE kampf_id = ?", (kampf_id,)).fetchone()
    return zeile["konto"] if zeile else None


def _rolle(db: sqlite3.Connection, kampf_id: int) -> str | None:
    zeile = db.execute(
        "SELECT rolle FROM rollen_bestaetigt WHERE kampf_id = ?", (kampf_id,)
    ).fetchone()
    return zeile["rolle"] if zeile else None


def _rolle_vorschlag(db: sqlite3.Connection, konto: str, spez: str) -> str | None:
    zeile = db.execute(
        "SELECT r.rolle FROM rollen_bestaetigt r "
        "JOIN eigene_werte w ON w.kampf_id = r.kampf_id "
        "WHERE w.konto = ? AND w.spezialisierung = ? "
        "ORDER BY r.zeit DESC, r.kampf_id DESC LIMIT 1",
        (konto, spez),
    ).fetchone()
    return zeile["rolle"] if zeile else None


def _eigene_konten(db: sqlite3.Connection) -> set[str]:
    return {z["konto"] for z in db.execute("SELECT konto FROM eigene_konten")}


def _werte_einfuegen(db: sqlite3.Connection, kampf_id: int, werte: EigeneWerte) -> None:
    """Schreibt meine Werte zu einem Kampf (eine Zeile je Kampf)."""
    db.execute(
        "INSERT INTO eigene_werte (kampf_id, konto, spezialisierung, gruppe, boss_dps, "
        "boss_schaden, squad_anteil, quickness_gruppe, alacrity_gruppe, downs, tode, "
        "rolle, massstab) "
        "VALUES (:kampf_id, :konto, :spezialisierung, :gruppe, :boss_dps, "
        ":boss_schaden, :squad_anteil, :quickness_gruppe, :alacrity_gruppe, :downs, "
        ":tode, :rolle, :massstab)",
        {"kampf_id": kampf_id, **asdict(werte)},
    )

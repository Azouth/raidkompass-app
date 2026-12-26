"""Rechte je Person mit Dauer und Grund.

Was jemand darf, kommt aus der Rolle (`ROLLE_MIN`). Gildenleitung (nur in ihrer Gilde) und
Betreiber koennen ein einzelnes Recht pausieren, bis `bis` oder zur Freigabe. Die Funktionen
laufen synchron in der Verbindung des Aufrufers, ohne `await`. Aenderungen durch Personen laufen
ueber `gilden_verwaltung.recht_setzen`.
"""

from __future__ import annotations

from sqlite3 import Connection, Row

from coach_server.dienste import ApiFehler

RECHTE: tuple[str, ...] = (
    "notizen_senden",
    "mitschauen",
    "abend_starten",
    "fragen_an_lead",
    "hilfe_tickets",
    "termine_anlegen",
    "termine_anmelden",
)
# Rechte, die nicht an einer Gilde haengen (Support an den Betreiber): nur der Betreiber pausiert.
KONTO_RECHTE: tuple[str, ...] = ("hilfe_tickets",)
# Kleinste Rolle in der Gilde, die das Recht mitbringt; None: jedes Konto mit App-Zugang.
ROLLE_MIN: dict[str, str | None] = {
    "notizen_senden": "raidlead",
    "mitschauen": "raidlead",
    "abend_starten": "raidlead",
    "fragen_an_lead": "mitglied",
    "hilfe_tickets": None,
    "termine_anlegen": "raidlead",
    "termine_anmelden": "mitglied",  # Raid-Anmeldung in App und Discord
}
VON_ROLLEN = ("gildenleitung", "betreiber")
GRUND_MAX = 200
# Grund einer Pause, die die Entzugsliste nach dem Zurueckspielen einer Sicherung wieder setzt
# (den echten Grund kennt die Liste nicht, er ist freier Text).
GRUND_WIEDERHERGESTELLT = "Nach einer Wiederherstellung des Servers erneut gesetzt."


def _zeile(c: Connection, mitglied_id: int, gilde_id: int | None, recht: str) -> Row | None:
    """Die gespeicherte Pause (auch abgelaufene) oder None."""
    return c.execute(
        "SELECT * FROM rechte_pausen WHERE IFNULL(gilde_id, 0) = ? AND mitglied_id = ? "
        "AND recht = ?",
        (gilde_id or 0, mitglied_id, recht),
    ).fetchone()


def _gilt(zeile: Row | None, jetzt: str) -> bool:
    """Ob eine Pause jetzt gilt (unbefristet oder `bis` noch nicht erreicht)."""
    return zeile is not None and (zeile["bis"] is None or zeile["bis"] > jetzt)


def _als_dict(zeile: Row) -> dict:
    return {"recht": zeile["recht"], "bis": zeile["bis"], "grund": zeile["grund"]}


def pause(
    c: Connection, mitglied_id: int, gilde_id: int | None, recht: str, jetzt: str
) -> dict | None:
    """Gilt jetzt eine Pause? `{"recht", "bis" (None: unbefristet), "grund"}` oder None.

    Fuer kontoweite Rechte (`KONTO_RECHTE`) zaehlt die Pause ohne Gilde, egal welche Gilde der
    Aufrufer nennt.
    """
    if recht in KONTO_RECHTE:
        gilde_id = None
    zeile = _zeile(c, mitglied_id, gilde_id, recht)
    return _als_dict(zeile) if _gilt(zeile, jetzt) else None


def darf(c: Connection, mitglied_id: int, gilde_id: int | None, recht: str, jetzt: str) -> bool:
    """True, wenn keine Pause gilt; die Rolle prueft der Aufrufer (`zugriff.recht_noetig`)."""
    return pause(c, mitglied_id, gilde_id, recht, jetzt) is None


def pausieren(
    c: Connection,
    gilde_id: int | None,
    mitglied_id: int,
    recht: str,
    bis: str | None,
    grund: str,
    von_id: int | None,
    jetzt: str,
    *,
    von_rolle: str = "gildenleitung",
) -> None:
    """Setzt oder ersetzt die Pause (Grund Pflicht, 1 bis 200 Zeichen; `bis` None: bis zur
    Freigabe). Ein unbekanntes Recht oder ein leerer Grund ist ein Programmfehler (ValueError):
    die Route prueft vorher und antwortet mit 422.
    """
    if recht not in RECHTE or von_rolle not in VON_ROLLEN or not 1 <= len(grund) <= GRUND_MAX:
        raise ValueError("Pause ungueltig")
    if recht in KONTO_RECHTE:
        gilde_id = None
    c.execute(
        "DELETE FROM rechte_pausen WHERE IFNULL(gilde_id, 0) = ? AND mitglied_id = ? AND recht = ?",
        (gilde_id or 0, mitglied_id, recht),
    )
    c.execute(
        "INSERT INTO rechte_pausen (gilde_id, mitglied_id, recht, bis, grund, von_id, von_rolle, "
        "zeit) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (gilde_id, mitglied_id, recht, bis, grund, von_id, von_rolle, jetzt),
    )


def freigeben(
    c: Connection,
    gilde_id: int | None,
    mitglied_id: int,
    recht: str,
    von_id: int | None,
    jetzt: str,
) -> bool:
    """Hebt eine Pause auf; False, wenn keine galt (eine abgelaufene wird dabei mit entfernt)."""
    if recht in KONTO_RECHTE:
        gilde_id = None
    galt = _gilt(_zeile(c, mitglied_id, gilde_id, recht), jetzt)
    c.execute(
        "DELETE FROM rechte_pausen WHERE IFNULL(gilde_id, 0) = ? AND mitglied_id = ? AND recht = ?",
        (gilde_id or 0, mitglied_id, recht),
    )
    return galt


def pausen_der_gilde(c: Connection, gilde_id: int, jetzt: str) -> dict[int, dict[str, dict]]:
    """Alle geltenden Pausen einer Gilde je Mitglied (Verwaltungsliste); kontoweite fehlen."""
    ergebnis: dict[int, dict[str, dict]] = {}
    for z in c.execute(
        "SELECT * FROM rechte_pausen WHERE gilde_id = ? AND (bis IS NULL OR bis > ?)",
        (gilde_id, jetzt),
    ):
        ergebnis.setdefault(z["mitglied_id"], {})[z["recht"]] = {
            "bis": z["bis"],
            "grund": z["grund"],
            "von": z["von_rolle"],
        }
    return ergebnis


def eigene_pausen(c: Connection, mitglied_id: int, gilde_id: int | None, jetzt: str) -> dict:
    """Geltende Pausen einer Person in einer Gilde plus die kontoweiten (`/v1/hello`)."""
    return {
        z["recht"]: {"bis": z["bis"], "grund": z["grund"]}
        for z in c.execute(
            "SELECT * FROM rechte_pausen WHERE mitglied_id = ? AND (bis IS NULL OR bis > ?) "
            "AND (gilde_id IS NULL OR gilde_id = ?)",
            (mitglied_id, jetzt, gilde_id or 0),
        )
    }


def abgelaufene_entfernen(c: Connection, jetzt: str) -> list[Row]:
    """Takt: Pausen, deren Ende erreicht ist, weg; gibt sie zurueck (fuer die Glocke)."""
    zeilen = c.execute(
        "SELECT * FROM rechte_pausen WHERE bis IS NOT NULL AND bis <= ?", (jetzt,)
    ).fetchall()
    c.execute("DELETE FROM rechte_pausen WHERE bis IS NOT NULL AND bis <= ?", (jetzt,))
    return zeilen


def pruefen(c: Connection, mitglied_id: int, gilde_id: int | None, recht: str, jetzt: str) -> None:
    """403 `recht_pausiert` mit `recht` und `bis`, wenn eine Pause gilt; sonst nichts."""
    p = pause(c, mitglied_id, gilde_id, recht, jetzt)
    if p is not None:
        raise ApiFehler(403, "recht_pausiert", {"recht": recht, "bis": p["bis"]})

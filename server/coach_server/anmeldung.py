"""Sitzungen (Token) und das angemeldete Mitglied einer Anfrage. Der Server speichert nur den
SHA-256 des Tokens. Eine Sitzung gilt `sitzung_tage` ab letzter Nutzung, hoechstens
`sitzung_max_tage` ab Erstellung (ein gestohlenes Token laeuft so irgendwann ab) und ist an das
Geraet gebunden. Rolle, Status und Mindestversion prueft der Server bei jeder Anfrage selbst.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import timedelta

from coach_server.dienste import Dienste
from coach_server.uhr import text_zeit, zeit_text


@dataclass(frozen=True)
class Mitglied:
    """Das angemeldete Konto einer Anfrage. `betreiber` folgt bei jeder Anfrage aus
    `ADMIN_DISCORD_IDS`: wer dort gestrichen ist, verliert die Rechte sofort.
    """

    id: int
    discord_id: str
    name: str
    status: str
    betreiber: bool = False
    token_hash: str = ""
    geraet: str | None = None


def hash_von(geheimnis: str) -> str:
    """SHA-256 (hex) eines Tokens oder Tickets; nur dieser Wert steht in der Datenbank."""
    return hashlib.sha256(geheimnis.encode()).hexdigest()


def geltender_status(zeile, jetzt_text: str) -> str:
    """Kontostatus; eine abgelaufene Betreiber-Sperre gilt als aufgehoben (aktiv)."""
    if zeile["status"] == "gesperrt":
        bis = zeile["gesperrt_bis"]
        if bis and bis <= jetzt_text:
            return "aktiv"
    return zeile["status"]


def konto_sperre(c, mitglied_id: int) -> dict:
    """Grund und Ende der Betreiber-Sperre fuer die gesperrte Person selbst. DSA Art. 17 verlangt
    Grund und Dauer; `bis` None heisst ohne Ende, ein leerer Grund wird None.
    """
    zeile = c.execute(
        "SELECT sperrgrund, gesperrt_bis FROM mitglieder WHERE id = ?", (mitglied_id,)
    ).fetchone()
    return {"art": "konto", "grund": zeile["sperrgrund"] or None, "bis": zeile["gesperrt_bis"]}


def mitglied_aus(d: Dienste, zeile, jetzt_text: str, **sitzung) -> Mitglied:
    """Konto-Objekt aus einer Zeile von `mitglieder` (Betreiber aus der Konfiguration)."""
    return Mitglied(
        id=zeile["id"],
        discord_id=zeile["discord_id"],
        name=zeile["name"],
        status=geltender_status(zeile, jetzt_text),
        betreiber=zeile["discord_id"] in d.konfig.admin_discord_ids,
        **sitzung,
    )


class Anmeldung:
    """Tickets und Sitzungen auf der Datenbank."""

    def __init__(self, d: Dienste):
        self._d = d

    # ------------------------------------------------------------ Sitzungen

    def mitglied_zu_token(self, token: str | None, geraet: str | None = None) -> Mitglied | None:
        """Mitglied zu einem Token; verlaengert die Sitzung, wenn sie mehr als einen Tag alt ist.
        Bei gebundenem Geraet muss `geraet` (`X-Geraet`) passen, sonst gilt das Token als
        ungueltig (kopiertes Token).
        """
        if not token or len(token) > 200:
            return None
        d = self._d
        jetzt = d.uhr.jetzt()
        jetzt_text = zeit_text(jetzt)
        h = hash_von(token)
        with d.db.verbinden() as c:
            zeile = c.execute(
                "SELECT s.laeuft_ab, s.geraet, s.erstellt, m.* FROM sitzungen s "
                "JOIN mitglieder m ON m.id = s.mitglied_id WHERE s.token_hash = ?",
                (h,),
            ).fetchone()
            if zeile is None or zeile["laeuft_ab"] <= jetzt_text:
                return None
            if zeile["geraet"] is not None and zeile["geraet"] != geraet:
                return None
            hoechstens = text_zeit(zeile["erstellt"]) + timedelta(
                days=d.betrieb["sitzung_max_tage"]
            )
            tage = d.betrieb["sitzung_tage"]
            neu = min(jetzt + timedelta(days=tage), hoechstens)
            if text_zeit(zeile["laeuft_ab"]) < neu - timedelta(days=1):
                c.execute(
                    "UPDATE sitzungen SET laeuft_ab = ? WHERE token_hash = ?", (zeit_text(neu), h)
                )
        return mitglied_aus(d, zeile, jetzt_text, token_hash=h, geraet=zeile["geraet"])

    def abmelden(self, token_hash: str) -> None:
        """Beendet genau diese Sitzung."""
        with self._d.db.verbinden() as c:
            c.execute("DELETE FROM sitzungen WHERE token_hash = ?", (token_hash,))

    def sitzungen_beenden(self, mitglied_id: int) -> None:
        """Beendet alle Sitzungen eines Mitglieds (Sperre)."""
        with self._d.db.verbinden() as c:
            c.execute("DELETE FROM sitzungen WHERE mitglied_id = ?", (mitglied_id,))

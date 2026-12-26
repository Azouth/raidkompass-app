"""Discord-Rollen einer Person auf ihre Mitgliedschaft anwenden, eine Regel fuer Login und Gateway.

Fehlt die verlangte Zugangsrolle, endet die Mitgliedschaft wie bei einem Austritt. Die
Raid-Lead-Rolle macht zum Lead; ohne sie verliert nur ein so ernannter das Amt. Rollen-IDs
bleiben im Speicher.
"""

from __future__ import annotations

from collections.abc import Collection
from sqlite3 import Connection
from typing import TYPE_CHECKING

from coach_server import gilden

if TYPE_CHECKING:
    from coach_server.dienste import Dienste
    from coach_server.gilden import Aenderung


def lead_setzen(
    d: Dienste, c: Connection, gilde_id: int, mitglied_id: int, hat_rolle: bool
) -> Aenderung | None:
    """Raid-Lead aus der Discord-Rolle setzen oder wieder nehmen; None, wenn sich nichts aendert.
    Wer sein Amt selbst abgegeben hat, wird es so nicht wieder.
    """
    z = c.execute(
        "SELECT rolle, rolle_quelle, lead_abgegeben FROM mitgliedschaften "
        "WHERE gilde_id = ? AND mitglied_id = ?",
        (gilde_id, mitglied_id),
    ).fetchone()
    if z is None:
        return None
    if hat_rolle and z["rolle"] == "mitglied" and z["lead_abgegeben"] is None:
        aenderung = gilden.aendern(d, c, gilde_id, mitglied_id, rolle="raidlead")
        c.execute(
            "UPDATE mitgliedschaften SET rolle_quelle = 'discord' "
            "WHERE gilde_id = ? AND mitglied_id = ?",
            (gilde_id, mitglied_id),
        )
        return aenderung
    if not hat_rolle and z["rolle"] == "raidlead" and z["rolle_quelle"] == "discord":
        return gilden.aendern(d, c, gilde_id, mitglied_id, rolle="mitglied")
    return None


def anwenden(
    d: Dienste, c: Connection, gilde_id: int, mitglied_id: int, rollen: Collection[str]
) -> Aenderung | None:
    """Rollenregeln der Gilde auf eine wartende oder freie Mitgliedschaft anwenden; `rollen` sind
    alle Rollen-IDs der Person. Ohne `gilden.an` gelten keine.
    """
    if not d.betrieb["gilden"]["an"]:
        return None
    g = c.execute(
        "SELECT zugang_rolle_id, raidlead_rolle_id FROM gilden WHERE id = ?", (gilde_id,)
    ).fetchone()
    if g is None:
        return None
    if g["zugang_rolle_id"] and g["zugang_rolle_id"] not in rollen:
        return gilden.aendern(d, c, gilde_id, mitglied_id, status="beendet")
    if g["raidlead_rolle_id"]:
        return lead_setzen(d, c, gilde_id, mitglied_id, g["raidlead_rolle_id"] in rollen)
    return None

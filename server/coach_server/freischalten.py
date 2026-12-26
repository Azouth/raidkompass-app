"""`python -m coach_server.freischalten`: wartende Anmeldung freischalten, nur auf ausdrueckliche
Ansage des Betreibers je Person.

Die Auswahl kommt als JSON ueber stdin, nie als Argument. Der Name muss genau eine wartende
Anmeldung treffen und darf keinem anderen Konto gehoeren, sonst aendert sich nichts.
"""

from __future__ import annotations

import asyncio
import json
import sys

from coach_server import gilden
from coach_server.admin import MitgliedAenderung, mitglied_aendern_durch
from coach_server.dienste import ApiFehler, Dienste
from coach_server.eingabe import text_bereinigen
from coach_server.konfig import KonfigFehler, konfig_laden
from coach_server.main import dienste_bauen

EINGABE_MAX_BYTE = 400


def _beschreiben(zeile) -> str:
    """Eindeutige Angabe eines Kontos fuer die Ausgabe."""
    return f"{zeile['name']} (Mitglied {zeile['id']}, Discord-ID {zeile['discord_id']})"


def _auswaehlen(d: Dienste, name: str | None, mitglied_id: int | None):
    """Die eine wartende Anmeldung der Heimatgilde zu Name oder Nummer: (Zeile, 0, "") oder
    (None, Code, Fehler). Andere Gilden schalten ihre Verwalter frei, nie dieser Befehl."""
    with d.db.verbinden() as c:
        heimat = gilden.heimat_id(d, c)
        abfrage = (
            "SELECT m.id, m.name, m.discord_id, m.status AS konto, s.status FROM mitglieder m "
            "LEFT JOIN mitgliedschaften s ON s.mitglied_id = m.id AND s.gilde_id = ? "
        )
        if mitglied_id is not None:
            zeile = c.execute(abfrage + "WHERE m.id = ?", (heimat, mitglied_id)).fetchone()
            if zeile is None or zeile["status"] != "wartet" or zeile["konto"] != "aktiv":
                return None, 1, f"FEHLER: Mitglied {mitglied_id} wartet nicht auf Freischaltung."
            return zeile, 0, ""
        gesucht = text_bereinigen(name, d.betrieb["name_max"]).casefold()
        if not gesucht:
            return None, 2, "FEHLER: kein Name angegeben."
        gleich = [
            z
            for z in c.execute(abfrage + "ORDER BY m.id", (heimat,)).fetchall()
            if z["name"].casefold() == gesucht
        ]
    wartend = [z for z in gleich if z["status"] == "wartet" and z["konto"] == "aktiv"]
    if not wartend:
        return None, 1, f"FEHLER: keine wartende Anmeldung mit dem Namen {name.strip()!r}."
    if len(gleich) > 1:
        liste = "; ".join(_beschreiben(z) + f" [{z['status'] or z['konto']}]" for z in gleich)
        return None, 1, f"FEHLER: {len(gleich)} Konten heissen so, bitte mit --id: {liste}"
    return wartend[0], 0, ""


async def freischalten(
    d: Dienste, name: str | None = None, mitglied_id: int | None = None
) -> tuple[int, str]:
    """Schaltet die ausgewaehlte wartende Anmeldung frei; (Exit-Code, Meldung)."""
    zeile, code, fehler = _auswaehlen(d, name, mitglied_id)
    if zeile is None:
        return code, fehler
    try:
        await mitglied_aendern_durch(
            d, zeile["id"], MitgliedAenderung(status="frei"), None, "befehl", nur_wenn="wartet"
        )
    except ApiFehler as ausnahme:
        return 1, f"FEHLER: nicht freigeschaltet ({ausnahme.code})."
    await d.bot.warten()  # die Discord-Meldung bearbeiten, bevor der Prozess endet
    return 0, f"Freigeschaltet: {_beschreiben(zeile)}."


def eingabe_lesen(roh: bytes) -> tuple[str | None, int | None]:
    """JSON von stdin: `{"name": "..."}` oder `{"id": 12}`; Unpassendes ergibt (None, None)."""
    try:
        daten = json.loads(roh.decode("utf-8", "replace"))
    except ValueError:
        return None, None
    if not isinstance(daten, dict):
        return None, None
    nummer = daten.get("id")
    if isinstance(nummer, int) and not isinstance(nummer, bool) and 1 <= nummer <= 2**53:
        return None, nummer
    name = daten.get("name")
    return (name if isinstance(name, str) else None), None


def main() -> int:
    """Liest die Auswahl von stdin, Konfiguration wie der Server aus der Umgebung."""
    name, nummer = eingabe_lesen(sys.stdin.buffer.read(EINGABE_MAX_BYTE))
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        d = dienste_bauen(konfig_laden(), None, None)
    except KonfigFehler as fehler:
        print(f"Konfigurationsfehler: {fehler}")
        return 2
    code, meldung = asyncio.run(freischalten(d, name or "", nummer))
    print(meldung)
    return code


if __name__ == "__main__":
    raise SystemExit(main())

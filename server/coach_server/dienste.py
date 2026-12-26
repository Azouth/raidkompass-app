"""Gemeinsamer Zustand des Servers und der einheitliche Fehler.

`Dienste` haelt, was alle Router brauchen (Konfiguration, Uhr, Datenbank, Anmeldung, Live-Kanal,
Ereignisse). Er haengt an `app.state.dienste`; so gibt es keine globalen Variablen, und Tests
bauen sich je Test einen eigenen Server.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from fastapi import Request, WebSocket

if TYPE_CHECKING:
    from coach_server.anmeldung import Anmeldung
    from coach_server.begrenzer import Begrenzer
    from coach_server.bot import LeitstandBot
    from coach_server.datenbank import Datenbank
    from coach_server.ereignisse import Ereignisse
    from coach_server.gateway import Gateway
    from coach_server.gilden_bot import DiscordStand, GildenBot
    from coach_server.gilden_discord import BotDiscord, GildenDiscord
    from coach_server.hilfe_tickets import HilfeTickets
    from coach_server.identitaet import Identitaet
    from coach_server.konfig import Konfig
    from coach_server.live import Live
    from coach_server.login_tickets import LoginTickets
    from coach_server.spezialisierungen import Spezialisierungen
    from coach_server.uhr import Uhr
    from coach_server.wingman_spiegel import WingmanSpiegel


class ApiFehler(Exception):
    """Fehler mit HTTP-Status und Code; die Antwort ist `{"fehler": "<code>", **zusatz}`.

    `zusatz` traegt Einzelheiten, die der Nutzer braucht (z. B. welche Felder nicht passen), nie
    Python-Fehlertexte.
    """

    def __init__(self, status: int, code: str, zusatz: dict | None = None):
        super().__init__(code)
        self.status = status
        self.code = code
        self.zusatz = zusatz or {}


class Dienste:
    """Alle gemeinsamen Bausteine eines laufenden Servers."""

    konfig: Konfig
    uhr: Uhr
    db: Datenbank
    begrenzer: Begrenzer
    anmeldung: Anmeldung
    login: LoginTickets
    identitaet: Identitaet
    ereignisse: Ereignisse
    live: Live
    bot: LeitstandBot
    hilfe_tickets: HilfeTickets
    wingman: WingmanSpiegel
    gilden_discord: GildenDiscord | None = None  # nur mit Discord (Gilde anmelden)
    spezialisierungen: Spezialisierungen  # GW2-Klassen fuer die Raid-Anmeldung
    # Stoesst den Discord-Schreiber eines Termins an (Nummer des Termins); setzt der Discord-Teil
    # der Raid-Anmeldung, bis dahin None. Muss sofort zurueckkehren.
    termin_post: Callable[[int], None] | None = None
    bot_discord: BotDiscord | None = None  # nur mit Bot (Rollen, Kanaele, Direktnachricht)
    discord_stand: DiscordStand  # Bestaetigung der Gilden mit Bot
    gilden_bot: GildenBot  # Ereignisse des Bot-Gateways und Abgleich
    gateway: Gateway | None = None  # laeuft nur mit `gilden.an` und Bot-Token
    arcdps_aktuell: str | None = None

    @property
    def betrieb(self) -> dict:
        """Fristen und Grenzen aus `betrieb.json`."""
        return self.konfig.betrieb


def dienste_von(quelle: Request | WebSocket) -> Dienste:
    """Holt die Dienste aus der Anfrage oder dem WebSocket."""
    return quelle.app.state.dienste

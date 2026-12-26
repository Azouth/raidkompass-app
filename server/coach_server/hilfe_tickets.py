"""Hilfe-Tickets im Discord: "Ticket öffnen" in #hilfe legt einen privaten Thread an, den nur die
Person und Leute mit "Threads verwalten" sehen.

Discord wartet 3 Sekunden: `klick` antwortet sofort, der Rest laeuft im Hintergrund. Nichts davon
steht in der Datenbank, den Text der Tickets liest der Server nie.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable, Coroutine, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

import httpx

from coach_server.bot import NUMMER_MUSTER, BotKonfig, discord_anfrage, entwerten, textkanal_suchen
from coach_server.dienste import Dienste

log = logging.getLogger("coach_server")
OEFFNEN, SCHLIESSEN = "ticket:oeffnen", "ticket:schliessen"
PRIVATER_THREAD = 12  # Kanaltyp bei Discord
ANTWORT, WARTEN, WARTEN_STILL = 4, 5, 6  # Antwort: neue Nachricht, "folgt", Klick bestaetigt
NUR_ICH = 64  # Antwort sieht nur, wer geklickt hat
# Das Token einer Interaktion steht im Pfad des Webhooks: nur harmlose Zeichen zulassen.
TOKEN_MUSTER = re.compile(r"[A-Za-z0-9_.\-]{1,500}")
STEUERZEICHEN = re.compile(r"[\x00-\x1f\x7f]")
THREADS_VERWALTEN = 1 << 34  # Recht MANAGE_THREADS (Rolle Kompassmeister in #hilfe)
SEITEN_MAX = 20  # Seiten zu je 100 archivierten Threads je Aufraeumen

TEXT_OFFEN = (
    "<@{nutzer}> Dein Ticket ist offen. Schreib hier, was los ist. Screenshots helfen.\n"
    "-# Das sehen nur du und das Team. Schick nie deinen GW2-API-Schlüssel.{admins}"
)
TEXT_GESCHLOSSEN = (
    "Ticket geschlossen von {name}. Neue Frage? In <#{hilfe}> geht ein neues Ticket auf."
)
KNOPF_ZU = {
    "type": 1,
    "components": [
        {
            "type": 2,
            "style": 2,
            "label": "Ticket schließen",
            "custom_id": SCHLIESSEN,
            "emoji": {"name": "🔒"},
        }
    ],
}
MELDUNG = {
    "fertig": "Dein Ticket ist offen: <#{thread}>",
    "schon_offen": "Du hast schon ein offenes Ticket: <#{thread}>",
    "laeuft": "Einen Moment, dein Ticket entsteht gerade.",
    "zu_oft": "Gerade geht kein neues Ticket. Versuch es in einer Stunde noch mal.",
    "klicks": "Nicht so schnell. Versuch es in einer Minute noch mal.",
    "zu_viele": "Gerade sind sehr viele Tickets offen. Versuch es später noch mal.",
    "falscher_ort": "Dieser Knopf geht hier nicht.",
    "schon_zu": "Das Ticket ist schon geschlossen.",
    "fehler": "Das hat nicht geklappt. Versuch es gleich noch mal.",
    "aus": "Tickets gehen gerade nicht. Schreib uns in der App über „Hilfe holen“.",
}


def _dict(wert: object) -> dict:
    """Teil einer Nachricht als dict; alles andere wird zu {}."""
    return wert if isinstance(wert, dict) else {}


def _nur_ich(schluessel: str) -> dict:
    """Sofortige Antwort, die nur der Klickende sieht."""
    return {"type": ANTWORT, "data": {"content": MELDUNG[schluessel], "flags": NUR_ICH}}


def _zeit(wert: object) -> datetime | None:
    """Zeitstempel von Discord (ISO 8601) als UTC-Zeit; None, wenn er fehlt oder kaputt ist."""
    try:
        zeit = datetime.fromisoformat(str(wert))
    except ValueError:
        return None
    return zeit if zeit.tzinfo else zeit.replace(tzinfo=UTC)


def anzeigename(daten: dict) -> str:
    """Name der klickenden Person (Server-Spitzname, sonst Anzeigename, sonst Nutzername)."""
    mitglied = _dict(daten.get("member"))
    nutzer = _dict(mitglied.get("user"))
    for wert in (mitglied.get("nick"), nutzer.get("global_name"), nutzer.get("username")):
        if isinstance(wert, str) and STEUERZEICHEN.sub("", wert).strip():
            return STEUERZEICHEN.sub("", wert).strip()[:80]
    return "unbekannt"


@dataclass(frozen=True)
class Klick:
    """Was der Server aus einem Klick braucht; alles kommt signiert von Discord.

    `moderator`: die Person hat im Kanal das Recht "Threads verwalten". `ziel`: Anwendung und
    Token des Webhooks fuer die Antwort.
    """

    nutzer: str
    name: str
    kanal: str
    nachricht: str
    ziel: tuple[str, str]
    moderator: bool


def klick_lesen(daten: dict) -> Klick | None:
    """Liest einen Klick; None, wenn Person, Kanal oder Webhook-Ziel nicht sauber sind."""
    mitglied = _dict(daten.get("member"))
    nutzer = str(_dict(mitglied.get("user")).get("id", ""))
    kanal = str(daten.get("channel_id", ""))
    nachricht = str(_dict(daten.get("message")).get("id", ""))
    ziel = (str(daten.get("application_id", "")), str(daten.get("token", "")))
    rechte = str(mitglied.get("permissions", "0"))
    # Nur Klicks in einem Server (member), mit sauberen Nummern und Webhook-Token.
    if not (
        all(NUMMER_MUSTER.fullmatch(n) for n in (nutzer, kanal, nachricht, ziel[0]))
        and TOKEN_MUSTER.fullmatch(ziel[1])
    ):
        return None
    moderator = rechte.isascii() and rechte.isdigit() and bool(int(rechte) & THREADS_VERWALTEN)
    return Klick(nutzer, anzeigename(daten), kanal, nachricht, ziel, moderator)


class HilfeTickets:
    """Knoepfe "Ticket öffnen" und "Ticket schließen"; ohne Bot antwortet er nur freundlich."""

    def __init__(
        self,
        d: Dienste,
        anfrage: Callable[..., tuple[int, object]] = discord_anfrage,
    ):
        self._d = d
        self._anfrage = anfrage
        self._kanal: str | None = None  # Nummer von #hilfe, sobald gefunden
        self._wartet: set[str] = set()  # Personen, deren Ticket gerade angelegt wird
        self._aufgaben: set[asyncio.Task] = set()

    @property
    def _cfg(self) -> dict:
        return self._d.betrieb["hilfe_tickets"]

    def klick(self, daten: dict) -> dict:
        """Wertet einen Klick aus, ohne auf Discord zu warten; gibt die sofortige Antwort."""
        knopf = str(_dict(daten.get("data")).get("custom_id", ""))
        konfig = self._d.bot.konfig
        if konfig is None:
            return _nur_ich("aus")
        k = klick_lesen(daten)
        if k is None:
            return _nur_ich("falscher_ort")
        if not self._d.begrenzer.erlaubt("hilfe_klick", k.nutzer, self._cfg["klicks_je_min"], 60):
            return _nur_ich("klicks")
        if knopf == OEFFNEN:
            if k.nutzer in self._wartet:
                return _nur_ich("laeuft")
            self._wartet.add(k.nutzer)
            self._planen(self._oeffnen(konfig, k))
            return {"type": WARTEN, "data": {"flags": NUR_ICH}}
        if knopf == SCHLIESSEN:
            self._planen(self._schliessen(konfig, k))
            return {"type": WARTEN_STILL}
        return _nur_ich("falscher_ort")

    async def _oeffnen(self, konfig: BotKonfig, k: Klick) -> None:
        """Hintergrund: Ticket anlegen und das Ergebnis per Webhook melden."""
        try:
            ergebnis, thread = await asyncio.to_thread(self.oeffnen, konfig, k)
        finally:
            self._wartet.discard(k.nutzer)
        text = MELDUNG[ergebnis].format(thread=thread)
        await self._melden(konfig, k.ziel, "PATCH", "/messages/@original", {"content": text})

    def oeffnen(self, konfig: BotKonfig, k: Klick) -> tuple[str, str]:
        """Legt ein Ticket an, wenn alles passt; gibt (Ergebnis, Thread-Nummer) zurueck."""
        try:
            hilfe = self._hilfe(konfig)
            if hilfe is None or hilfe != k.kanal:
                return "falscher_ort", ""
            status, info = self._anfrage(konfig, "GET", f"/channels/{hilfe}")
            gilde = str(_dict(info).get("guild_id", ""))
            if status != 200 or not NUMMER_MUSTER.fullmatch(gilde):
                return "fehler", ""
            status, aktiv = self._anfrage(konfig, "GET", f"/guilds/{gilde}/threads/active")
            if status != 200:
                return "fehler", ""
            offen = [
                str(t.get("id", ""))
                for t in _dict(aktiv).get("threads", []) or []
                if isinstance(t, dict)
                and str(t.get("parent_id", "")) == hilfe
                and t.get("type") == PRIVATER_THREAD
                and not _dict(t.get("thread_metadata")).get("archived")
                and NUMMER_MUSTER.fullmatch(str(t.get("id", "")))
            ]
            if len(offen) >= self._cfg["offen_max"]:
                return "zu_viele", ""
            for thread in offen:
                drin = self._mitglied(konfig, thread, k.nutzer)
                if drin is None:
                    return "fehler", ""
                if drin:
                    return "schon_offen", thread
            begrenzer = self._d.begrenzer
            if not begrenzer.erlaubt("hilfe_ticket", k.nutzer, self._cfg["je_person"], 3600):
                return "zu_oft", ""
            if not begrenzer.erlaubt("hilfe_ticket", "alle", self._cfg["je_stunde"], 3600):
                return "zu_viele", ""
            return self._anlegen(konfig, hilfe, k)
        except httpx.HTTPError as fehler:
            log.warning("Hilfe-Ticket: Discord nicht erreichbar (%s)", type(fehler).__name__)
            return "fehler", ""

    def _mitglied(self, konfig: BotKonfig, thread: str, nutzer: str) -> bool | None:
        """Ist `nutzer` Mitglied des Threads? None, wenn Discord es nicht sagt."""
        status, _ = self._anfrage(konfig, "GET", f"/channels/{thread}/thread-members/{nutzer}")
        return {200: True, 404: False}.get(status)

    def _anlegen(self, konfig: BotKonfig, hilfe: str, k: Klick) -> tuple[str, str]:
        """Privater Thread, Person hinein, erster Beitrag mit Knopf; raeumt bei Fehlern auf."""
        status, neu = self._anfrage(
            konfig,
            "POST",
            f"/channels/{hilfe}/threads",
            {
                "name": f"Ticket · {k.name}"[:100],
                "type": PRIVATER_THREAD,
                "invitable": False,  # Teilnehmer koennen niemanden dazuholen
                "auto_archive_duration": self._cfg["archiv_min"],
            },
        )
        thread = str(_dict(neu).get("id", ""))
        if status >= 300 or not NUMMER_MUSTER.fullmatch(thread):
            log.warning("Hilfe-Ticket: Thread nicht angelegt, Discord antwortet %s", status)
            return "fehler", ""
        admins = sorted(i for i in self._d.konfig.admin_discord_ids if NUMMER_MUSTER.fullmatch(i))
        hinzu, _ = self._anfrage(konfig, "PUT", f"/channels/{thread}/thread-members/{k.nutzer}")
        text = TEXT_OFFEN.format(nutzer=k.nutzer, admins="".join(f" <@{i}>" for i in admins))
        inhalt = {
            "content": text,
            "components": [KNOPF_ZU],
            "allowed_mentions": {"parse": [], "users": [k.nutzer, *admins][:100]},
        }
        gesendet = (
            self._anfrage(konfig, "POST", f"/channels/{thread}/messages", inhalt)[0]
            if hinzu < 300
            else hinzu
        )
        if hinzu >= 300 or gesendet >= 300:
            log.warning("Hilfe-Ticket: Einrichten scheitert (%s/%s), Thread weg", hinzu, gesendet)
            self._anfrage(konfig, "DELETE", f"/channels/{thread}")
            return "fehler", ""
        return "fertig", thread

    async def _schliessen(self, konfig: BotKonfig, k: Klick) -> None:
        """Hintergrund: Ticket schliessen; nur bei Problemen kommt eine Antwort."""
        ergebnis = await asyncio.to_thread(self.schliessen, konfig, k)
        if ergebnis != "fertig":
            inhalt = {"content": MELDUNG[ergebnis], "flags": NUR_ICH}
            await self._melden(konfig, k.ziel, "POST", "", inhalt)

    def schliessen(self, konfig: BotKonfig, k: Klick) -> str:
        """Knopf weg, Abschlusszeile, archivieren, sperren; nur private Threads von #hilfe und nur
        fuer Mitglieder des Threads oder Moderatoren (zweite Sicherung neben Discord)."""
        try:
            hilfe = self._hilfe(konfig)
            status, thread = self._anfrage(konfig, "GET", f"/channels/{k.kanal}")
            thread = _dict(thread)
            if (
                hilfe is None
                or status != 200
                or thread.get("type") != PRIVATER_THREAD
                or str(thread.get("parent_id", "")) != hilfe
            ):
                return "falscher_ort"
            zustand = _dict(thread.get("thread_metadata"))
            if zustand.get("locked") or zustand.get("archived"):
                return "schon_zu"
            if not k.moderator and not self._mitglied(konfig, k.kanal, k.nutzer):
                return "falscher_ort"
            self._anfrage(
                konfig,
                "PATCH",
                f"/channels/{k.kanal}/messages/{k.nachricht}",
                {"components": [], "allowed_mentions": {"parse": []}},
            )
            zeile = TEXT_GESCHLOSSEN.format(name=entwerten(k.name), hilfe=hilfe)
            self._anfrage(
                konfig,
                "POST",
                f"/channels/{k.kanal}/messages",
                {"content": zeile, "allowed_mentions": {"parse": []}},
            )
            status, _ = self._anfrage(
                konfig, "PATCH", f"/channels/{k.kanal}", {"archived": True, "locked": True}
            )
            return "fertig" if status < 300 else "fehler"
        except httpx.HTTPError as fehler:
            log.warning("Hilfe-Ticket: Schliessen scheitert (%s)", type(fehler).__name__)
            return "fehler"

    def aufraeumen_starten(self) -> None:
        """Startet `aufraeumen` im Hintergrund (Takt)."""
        self._planen(asyncio.to_thread(self.aufraeumen))

    def aufraeumen(self) -> int:
        """Loescht Ticket-Threads, die seit `loeschen_tage` Tagen archiviert sind; gibt ihre Zahl.
        Nur private Threads in #hilfe, die der Bot selbst angelegt hat.
        """
        konfig = self._d.bot.konfig
        if konfig is None or not self._cfg["loeschen_tage"]:
            return 0
        grenze = self._d.uhr.jetzt() - timedelta(days=self._cfg["loeschen_tage"])
        geloescht = 0
        try:
            for thread in self._alte_tickets(konfig, grenze):
                if geloescht >= self._cfg["loeschen_je_lauf"]:
                    break
                status, _ = self._anfrage(konfig, "DELETE", f"/channels/{thread}")
                if status >= 300:
                    log.warning("Hilfe-Tickets aufraeumen: Discord antwortet %s", status)
                    break
                geloescht += 1
        except httpx.HTTPError as fehler:
            log.warning(
                "Hilfe-Tickets aufraeumen: Discord nicht erreichbar (%s)", type(fehler).__name__
            )
        if geloescht:
            log.info("Hilfe-Tickets aufraeumen: %d alte Ticket-Threads geloescht", geloescht)
        return geloescht

    def _alte_tickets(self, konfig: BotKonfig, grenze: datetime) -> Iterator[str]:
        """Nummern der Ticket-Threads, die vor `grenze` archiviert wurden (Discord liefert sie
        neueste zuerst, bis 100 je Seite; braucht "Verlauf lesen" und "Threads verwalten").
        """
        hilfe = self._hilfe(konfig)
        status, ich = self._anfrage(konfig, "GET", "/users/@me")
        bot = str(_dict(ich).get("id", ""))
        if hilfe is None or status != 200 or not NUMMER_MUSTER.fullmatch(bot):
            log.warning("Hilfe-Tickets aufraeumen: #hilfe oder eigene Nummer nicht gefunden")
            return
        vor = grenze
        for _ in range(SEITEN_MAX):
            pfad = f"/channels/{hilfe}/threads/archived/private?before={quote(vor.isoformat())}"
            status, seite = self._anfrage(konfig, "GET", f"{pfad}&limit=100")
            if status != 200:
                log.warning(
                    "Hilfe-Tickets aufraeumen: Liste nicht lesbar, Discord antwortet %s", status
                )
                return
            zeiten = []
            for t in _dict(seite).get("threads", []) or []:
                t = _dict(t)
                zu = _zeit(_dict(t.get("thread_metadata")).get("archive_timestamp"))
                if zu is None:
                    continue
                zeiten.append(zu)
                eigenes = (
                    t.get("type") == PRIVATER_THREAD
                    and str(t.get("parent_id", "")) == hilfe
                    and str(t.get("owner_id", "")) == bot
                    and _dict(t.get("thread_metadata")).get("archived") is True
                )
                if eigenes and zu <= grenze and NUMMER_MUSTER.fullmatch(str(t.get("id", ""))):
                    yield str(t["id"])
            if not _dict(seite).get("has_more") or not zeiten or min(zeiten) >= vor:
                return
            vor = min(zeiten)

    def _hilfe(self, konfig: BotKonfig) -> str | None:
        """Nummer von #hilfe (erster Textkanal im Server von #tickets mit passendem Namensende)."""
        if self._kanal is None:
            self._kanal = textkanal_suchen(self._anfrage, konfig, self._cfg["kanal_endung"])
        return self._kanal

    async def _melden(
        self, konfig: BotKonfig, ziel: tuple[str, str], methode: str, pfad: str, inhalt: dict
    ) -> None:
        """Antwort ueber den Webhook der Interaktion; Fehler nur im Log."""
        inhalt = {**inhalt, "allowed_mentions": {"parse": []}}
        adresse = f"/webhooks/{ziel[0]}/{ziel[1]}{pfad}"
        try:
            status, _ = await asyncio.to_thread(self._anfrage, konfig, methode, adresse, inhalt)
        except httpx.HTTPError as fehler:
            log.warning("Hilfe-Ticket: Antwort nicht moeglich (%s)", type(fehler).__name__)
            return
        if status >= 300:
            log.warning("Hilfe-Ticket: Antwort nicht moeglich, Discord antwortet %s", status)

    def _planen(self, arbeit: Coroutine) -> None:
        """Startet `arbeit` im Hintergrund und haelt einen Verweis darauf."""
        aufgabe = asyncio.get_running_loop().create_task(arbeit)
        self._aufgaben.add(aufgabe)
        aufgabe.add_done_callback(self._aufgaben.discard)

    async def warten(self) -> None:
        """Wartet auf laufende Arbeit (Tests, Herunterfahren)."""
        if self._aufgaben:
            await asyncio.gather(*self._aufgaben, return_exceptions=True)

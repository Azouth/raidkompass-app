"""Discord-Bot fuer den Server "Raidkompass Leitstand": meldet Tickets (nie den Text) und wartende
Anmeldungen mit Knoepfen "Freischalten" und "Ablehnen".

Er braucht nur REST-Aufrufe und ist ohne `DISCORD_BOT_TOKEN` abgeschaltet. Nach
`bot.loeschen_nach_tage` loescht er seine Nachrichten, bei Kontoloeschung sofort (Art. 17 DSGVO).
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from datetime import timedelta

import httpx

from coach_server.begrenzer import Begrenzer
from coach_server.datenbank import Datenbank
from coach_server.uhr import Uhr, zeit_text

log = logging.getLogger("coach_server")
NUMMER_MUSTER = re.compile(r"[0-9]{15,25}")  # Discord-Nummern (Kanal, Nachricht)
# Zeichen, mit denen Discord Text formatiert; ein Name soll genau so erscheinen, wie er heisst.
MARKDOWN = re.compile(r"([\\*_~`|>#\[\]()<@:-])")
# Kennung der Knoepfe an einer Anmelde-Meldung: Entscheidung und Mitglieds-Nummer.
KNOPF_MUSTER = re.compile(r"anmeldung:(frei|ablehnen):([0-9]{1,15})")
SCHLUESSEL_MUSTER = re.compile(r"[0-9a-f]{64}")  # oeffentlicher Ed25519-Schluessel der Anwendung
TEXTKANAL = 0  # Kanaltyp bei Discord


@dataclass(frozen=True)
class BotKonfig:
    """Zugang des Bots (nur auf dem Server, nie im Client und nie im Repository)."""

    token: str = field(repr=False)
    kanal_id: str
    api_basis: str = "https://discord.com/api/v10"


def bot_konfig(token: str | None, kanal: str | None) -> BotKonfig | None:
    """Konfig aus der Umgebung; None (Bot aus), wenn etwas fehlt oder nicht passt."""
    token, kanal = (token or "").strip(), (kanal or "").strip()
    if not token and not kanal:
        return None
    if not token or any(z.isspace() for z in token) or not NUMMER_MUSTER.fullmatch(kanal):
        log.warning("Discord-Bot bleibt aus: DISCORD_BOT_TOKEN oder DISCORD_LEITSTAND_KANAL fehlt")
        return None
    return BotKonfig(token, kanal)


def entwerten(name: str) -> str:
    """Name mit entwerteten Formatierungszeichen."""
    return MARKDOWN.sub(r"\\\1", name)


def text_fuer_discord(name: str) -> str:
    """Die Ticket-Meldung."""
    return f"Neues Ticket von {entwerten(name)}"


def anmeldung_text(name: str) -> str:
    """Die Meldung einer wartenden Anmeldung."""
    return f"Neue Anmeldung wartet: {entwerten(name)}"


def anmeldung_knoepfe(mitglied_id: int) -> list[dict]:
    """Die Knoepfe "Freischalten" (gruen) und "Ablehnen" (rot) als Discord-Komponenten."""
    return [
        {
            "type": 1,
            "components": [
                {
                    "type": 2,
                    "style": 3,
                    "label": "Freischalten",
                    "custom_id": f"anmeldung:frei:{mitglied_id}",
                },
                {
                    "type": 2,
                    "style": 4,
                    "label": "Ablehnen",
                    "custom_id": f"anmeldung:ablehnen:{mitglied_id}",
                },
            ],
        }
    ]


def discord_senden(
    konfig: BotKonfig,
    text: str,
    knoepfe: list[dict] | None = None,
    pingen: list[str] | None = None,
    timeout_s: float = 10,
    kanal: str | None = None,
) -> tuple[int, str | None]:
    """Ein REST-Aufruf an Discord; angepingt werden hoechstens die Nutzer in `pingen`, nie Rollen
    oder @everyone, auch nicht per Text. Gibt Status und Nachrichtennummer zurueck (None, wenn
    keine kam).
    """
    erlaubt = {"parse": [], "users": pingen} if pingen else {"parse": []}
    inhalt = {"content": text, "allowed_mentions": erlaubt}
    if knoepfe:
        inhalt["components"] = knoepfe
    antwort = httpx.post(
        f"{konfig.api_basis}/channels/{kanal or konfig.kanal_id}/messages",
        headers={"Authorization": f"Bot {konfig.token}"},
        json=inhalt,
        timeout=timeout_s,
    )
    try:
        nummer = str(antwort.json().get("id")) if antwort.status_code < 300 else None
    except (ValueError, AttributeError):  # kein JSON-Objekt
        nummer = None
    return antwort.status_code, nummer if nummer and NUMMER_MUSTER.fullmatch(nummer) else None


def discord_loeschen(
    konfig: BotKonfig, kanal_id: str, nachricht_id: str, timeout_s: float = 10
) -> int:
    """Loescht eine eigene Nachricht des Bots; gibt den HTTP-Status zurueck."""
    antwort = httpx.delete(
        f"{konfig.api_basis}/channels/{kanal_id}/messages/{nachricht_id}",
        headers={"Authorization": f"Bot {konfig.token}"},
        timeout=timeout_s,
    )
    return antwort.status_code


def discord_bearbeiten(
    konfig: BotKonfig, kanal_id: str, nachricht_id: str, text: str, timeout_s: float = 10
) -> int:
    """Ersetzt den Text einer eigenen Nachricht, entfernt ihre Knoepfe; gibt den Status zurueck."""
    antwort = httpx.patch(
        f"{konfig.api_basis}/channels/{kanal_id}/messages/{nachricht_id}",
        headers={"Authorization": f"Bot {konfig.token}"},
        json={"content": text, "components": [], "allowed_mentions": {"parse": []}},
        timeout=timeout_s,
    )
    return antwort.status_code


def discord_anfrage(
    konfig: BotKonfig, methode: str, pfad: str, inhalt: dict | None = None, timeout_s: float = 10
) -> tuple[int, object]:
    """Beliebiger REST-Aufruf des Bots (Statuskarte); Status und JSON (None ohne JSON)."""
    antwort = httpx.request(
        methode,
        f"{konfig.api_basis}{pfad}",
        headers={"Authorization": f"Bot {konfig.token}"},
        json=inhalt,
        timeout=timeout_s,
    )
    try:
        return antwort.status_code, antwort.json()
    except ValueError:
        return antwort.status_code, None


def textkanal_suchen(
    anfrage: Callable[..., tuple[int, object]], konfig: BotKonfig, endung: str
) -> str | None:
    """Erster Textkanal in der Gilde des Leitstand-Kanals, dessen Name auf `endung` endet.

    Nach dem Namensende, weil die Kanaele ein Symbol davor tragen (`📊┊server-status`).
    """
    status, daten = anfrage(konfig, "GET", f"/channels/{konfig.kanal_id}")
    gilde = str(daten.get("guild_id", "")) if status == 200 and isinstance(daten, dict) else ""
    if not NUMMER_MUSTER.fullmatch(gilde):
        return None
    status, kanaele = anfrage(konfig, "GET", f"/guilds/{gilde}/channels")
    if status != 200 or not isinstance(kanaele, list):
        return None
    for kanal in kanaele:
        if not isinstance(kanal, dict) or kanal.get("type") != TEXTKANAL:
            continue
        nummer = str(kanal.get("id", ""))
        if str(kanal.get("name", "")).endswith(endung) and NUMMER_MUSTER.fullmatch(nummer):
            return nummer
    return None


def discord_schluessel(konfig: BotKonfig, timeout_s: float = 10) -> str | None:
    """Oeffentlicher Schluessel der Anwendung (`verify_key`), mit dem Discord Klicks signiert.

    Kein Geheimnis; der Server holt ihn selbst mit dem Bot-Token, damit ihn niemand eintragen
    muss.
    """
    antwort = httpx.get(
        f"{konfig.api_basis}/applications/@me",
        headers={"Authorization": f"Bot {konfig.token}"},
        timeout=timeout_s,
    )
    try:
        schluessel = antwort.json().get("verify_key") if antwort.status_code == 200 else None
    except (ValueError, AttributeError):
        return None
    return (
        schluessel
        if isinstance(schluessel, str) and SCHLUESSEL_MUSTER.fullmatch(schluessel)
        else None
    )


class LeitstandBot:
    """Meldet Tickets und Anmeldungen, bearbeitet und loescht Meldungen; ohne Konfig tut er nichts.

    `schluessel` ist der oeffentliche Schluessel der Anwendung (None, solange unbekannt).
    """

    def __init__(
        self,
        konfig: BotKonfig | None,
        begrenzer: Begrenzer,
        je_minute: int,
        db: Datenbank,
        uhr: Uhr,
        senden: Callable[..., tuple[int, str | None]] = discord_senden,
        loeschen: Callable[[BotKonfig, str, str], int] = discord_loeschen,
        bearbeiten: Callable[[BotKonfig, str, str, str], int] = discord_bearbeiten,
        schluessel_holen: Callable[[BotKonfig], str | None] = discord_schluessel,
        admins: frozenset[str] = frozenset(),
        heimat: str = "0",
    ):
        self._konfig = konfig
        self._begrenzer = begrenzer
        self._je_minute = je_minute
        self._db = db
        self._uhr = uhr
        self._senden = senden
        self._loeschen = loeschen
        self._bearbeiten = bearbeiten
        self._schluessel_holen = schluessel_holen
        # Admins aus ADMIN_DISCORD_IDS: die Anmelde-Meldung erwaehnt sie, damit ihr Handy klingelt.
        self._admins = sorted(i for i in admins if NUMMER_MUSTER.fullmatch(i))
        self._heimat = heimat  # Discord-Kennung der Heimatgilde
        self.schluessel: str | None = None
        self._zurueck = 0
        self._versucht: set[int] = set()  # Anmeldungen, die in diesem Lauf schon gemeldet wurden
        self._aufgaben: set[asyncio.Task] = set()

    @property
    def konfig(self) -> BotKonfig | None:
        """Zugang des Bots (None, wenn aus); die Statuskarte nutzt ihn mit."""
        return self._konfig

    @property
    def aktiv(self) -> bool:
        """Ob Token und Kanal eingetragen sind."""
        return self._konfig is not None

    def neues_ticket(self, name: str, mitglied_id: int) -> None:
        """Plant die Meldung "Neues Ticket von <Name>"; kehrt sofort zurueck."""
        if self._konfig is None:
            return
        if not self._begrenzer.erlaubt("bot", "leitstand", self._je_minute, 60):
            self._zurueck += 1
            return
        text = text_fuer_discord(name)
        if self._zurueck:
            text += f" (+{self._zurueck} weitere)"
            self._zurueck = 0
        self._planen(self._abschicken(text, mitglied_id))

    def nachmelden(self) -> None:
        """Vom Takt gerufen: ausgelassene Tickets melden, sobald die Grenze es wieder erlaubt."""
        if self._konfig is None or not self._zurueck:
            return
        if not self._begrenzer.erlaubt("bot", "leitstand", self._je_minute, 60):
            return
        anzahl, self._zurueck = self._zurueck, 0
        self._planen(self._abschicken(f"{anzahl} weitere neue Tickets"))

    def anmeldungen_melden(self) -> None:
        """Meldet jede wartende Anmeldung ohne Meldung; kehrt sofort zurueck.

        Ein Fehlschlag wird erst nach einem Neustart wiederholt, damit eine Stoerung bei Discord
        keine Dauerschleife ausloest.
        """
        if self._konfig is None:
            return
        # Nur Anmeldungen der Heimatgilde, deren Verwalter der Betreiber ist; andere Gilden bekommen
        # ihre Meldungen im eigenen Kanal, nie im Leitstand.
        with self._db.verbinden() as c:
            wartende = c.execute(
                "SELECT m.id, m.name, s.gilde_id FROM mitglieder m JOIN mitgliedschaften s "
                "ON s.mitglied_id = m.id JOIN gilden g ON g.id = s.gilde_id "
                "WHERE g.discord_guild_id = ? AND s.status = 'wartet' AND m.status = 'aktiv' "
                "AND NOT EXISTS (SELECT 1 FROM bot_nachrichten b WHERE b.mitglied_id = m.id "
                "AND b.gilde_id = s.gilde_id AND b.art = 'anmeldung') ORDER BY m.id",
                (self._heimat,),
            ).fetchall()
        erwaehnung = "".join(f"<@{i}> " for i in self._admins)
        for zeile in wartende:
            if zeile["id"] in self._versucht:
                continue
            if not self._begrenzer.erlaubt("bot", "leitstand", self._je_minute, 60):
                return
            self._versucht.add(zeile["id"])
            self._planen(
                self._abschicken(
                    erwaehnung + anmeldung_text(zeile["name"]),
                    zeile["id"],
                    "anmeldung",
                    anmeldung_knoepfe(zeile["id"]),
                    self._admins,
                    zeile["gilde_id"],
                )
            )

    def gilde_zugestimmt(self, gilde: str, anfragender: str, admin: str) -> None:
        """Meldung "Neue Gilde wartet" mit Erwaehnung der Betreiber; bestaetigt wird im Admin-Reiter
        der App.
        """
        if self._konfig is None:
            return
        if not self._begrenzer.erlaubt("bot", "leitstand", self._je_minute, 60):
            return
        erwaehnung = "".join(f"<@{i}> " for i in self._admins)
        text = (
            f"{erwaehnung}Neue Gilde wartet auf Bestätigung: {entwerten(gilde)} "
            f"(angefragt von {entwerten(anfragender)}, zugestimmt von {entwerten(admin)})"
        )
        self._planen(self._abschicken(text, pingen=self._admins))

    def an_kanal(
        self,
        kanal: str,
        text: str,
        gilde_id: int | None,
        knoepfe: list[dict] | None = None,
        pingen: list[str] | None = None,
    ) -> None:
        """Meldung in den Kanal einer Gilde oder als Direktnachricht, ohne Namen. Der Aufrufer
        prueft vorher, dass @everyone den Kanal nicht sieht. `pingen`: nur Nutzer, nie Rollen.
        """
        if self._konfig is None or not NUMMER_MUSTER.fullmatch(kanal):
            return
        if not self._begrenzer.erlaubt("bot", f"gilde:{gilde_id}", self._je_minute, 60):
            return
        self._planen(self._abschicken(text, None, "gilde", knoepfe, pingen, gilde_id, kanal=kanal))

    def hinweis(self, text: str) -> None:
        """Kurze Meldung ohne Personenbezug in den Leitstand-Kanal (z. B. Sicherung fehlt)."""
        if self._konfig is None:
            return
        if not self._begrenzer.erlaubt("bot", "leitstand", self._je_minute, 60):
            return
        self._planen(self._abschicken(text))

    def anmeldung_entschieden(
        self, mitglied_id: int, gilde_id: int, name: str, frei: bool, wer: str | None
    ) -> None:
        """Bearbeitet die Anmelde-Meldung dieser Gilde nach der Entscheidung und entfernt ihre
        Knoepfe; Meldungen anderer Gilden bleiben offen.

        `wer` ist der Name des Admins; None heisst Server-Befehl.
        """
        if self._konfig is None:
            return
        wort = "freigeschaltet" if frei else "abgelehnt"
        if wer is None:
            text = f"{entwerten(name)} ist per Befehl {wort}."
        else:
            text = f"{entwerten(wer)} hat {entwerten(name)} {wort}."
        with self._db.verbinden() as c:
            zeilen = c.execute(
                "SELECT id, kanal FROM bot_nachrichten WHERE mitglied_id = ? AND gilde_id = ? "
                "AND art = 'anmeldung'",
                (mitglied_id, gilde_id),
            ).fetchall()
        for zeile in zeilen:
            self._planen(self._aendern(zeile["kanal"], zeile["id"], text))

    async def _aendern(self, kanal: str, nummer: str, text: str) -> None:
        """Bearbeitet eine Nachricht in einem Thread; Fehler nur im Log."""
        try:
            status = await asyncio.to_thread(self._bearbeiten, self._konfig, kanal, nummer, text)
        except httpx.HTTPError as fehler:
            log.warning("Discord-Bot: Bearbeiten fehlgeschlagen (%s)", type(fehler).__name__)
            return
        if status >= 300:
            log.warning("Discord-Bot: Bearbeiten nicht moeglich, Discord antwortet mit %s", status)

    def schluessel_besorgen(self) -> None:
        """Holt den oeffentlichen Schluessel im Hintergrund, solange er fehlt (vom Takt gerufen)."""
        if self._konfig is None or self.schluessel is not None:
            return
        self._planen(self._schluessel_abrufen())

    async def _schluessel_abrufen(self) -> None:
        """Ein Abruf des Schluessels; Fehler nur im Log, der Takt versucht es wieder."""
        try:
            schluessel = await asyncio.to_thread(self._schluessel_holen, self._konfig)
        except httpx.HTTPError as fehler:
            log.warning("Discord-Bot: Schluessel nicht abrufbar (%s)", type(fehler).__name__)
            return
        if schluessel is None:
            log.warning("Discord-Bot: Discord liefert keinen oeffentlichen Schluessel")
        self.schluessel = schluessel or self.schluessel

    def konto_geloescht(self, mitglied_id: int, hoechstens: int) -> None:
        """Vor dem Loeschen eines Kontos: Nachrichten mit seinem Namen sofort bei Discord loeschen.

        Markiert sie auch ohne Token, damit sie nach einem spaeteren Einschalten nicht stehen
        bleiben. Das Loeschen laeuft im Hintergrund.
        """
        with self._db.verbinden() as c:
            c.execute("UPDATE bot_nachrichten SET sofort = 1 WHERE mitglied_id = ?", (mitglied_id,))
        if self._konfig is not None:
            self._planen(self.sofort_loeschen(hoechstens))

    def _planen(self, arbeit: Coroutine) -> None:
        """Startet `arbeit` im Hintergrund."""
        aufgabe = asyncio.get_running_loop().create_task(arbeit)
        # Ohne Verweis koennte Python die laufende Aufgabe vorzeitig aufraeumen.
        self._aufgaben.add(aufgabe)
        aufgabe.add_done_callback(self._aufgaben.discard)

    async def _abschicken(
        self,
        text: str,
        mitglied_id: int | None = None,
        art: str = "ticket",
        knoepfe: list[dict] | None = None,
        pingen: list[str] | None = None,
        gilde_id: int | None = None,
        kanal: str | None = None,
    ) -> None:
        """Sendet in einem Thread, merkt sich Nachricht, Kanal, Mitglied, Art und Gilde; Fehler
        nur im Log. Ohne `kanal` in den Leitstand."""
        extra = {"kanal": kanal} if kanal else {}
        try:
            status, nummer = await asyncio.to_thread(
                self._senden, self._konfig, text, knoepfe, pingen, **extra
            )
        except httpx.HTTPError as fehler:
            log.warning("Discord-Bot: Senden fehlgeschlagen (%s)", type(fehler).__name__)
            return
        if status >= 300:
            log.warning("Discord-Bot: Discord antwortet mit %s", status)
            return
        if not nummer:
            return
        with self._db.verbinden() as c:
            # Konto geloescht, waehrend Discord antwortete: die Nachricht ist gleich faellig.
            weg = (
                mitglied_id is not None
                and not c.execute(
                    "SELECT 1 FROM mitglieder WHERE id = ?", (mitglied_id,)
                ).fetchone()
            )
            c.execute(
                "INSERT OR IGNORE INTO bot_nachrichten (id, kanal, gesendet, mitglied_id, sofort, "
                "art, gilde_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    nummer,
                    kanal or self._konfig.kanal_id,
                    zeit_text(self._uhr.jetzt()),
                    mitglied_id,
                    int(weg),
                    art,
                    gilde_id,
                ),
            )
        if weg:
            await self._entfernen("SELECT id, kanal FROM bot_nachrichten WHERE id = ?", (nummer,))

    async def alte_loeschen(self, tage: int, hoechstens: int) -> int:
        """Loescht eigene Nachrichten aelter als `tage`, vorher alle zum sofortigen Loeschen; gibt
        die Zahl der erledigten zurueck.

        Termin-Posts gehen mit der Frist ihres Termins, Rueckblicke bleiben bis zum Ende der
        Gilde.
        """
        grenze = zeit_text(self._uhr.jetzt() - timedelta(days=tage))
        return await self._entfernen(
            "SELECT id, kanal FROM bot_nachrichten WHERE sofort = 1 OR (gesendet < ? "
            "AND art NOT IN ('termin', 'rueckblick')) ORDER BY sofort DESC, gesendet, id LIMIT ?",
            (grenze, hoechstens),
        )

    async def sofort_loeschen(self, hoechstens: int) -> int:
        """Loescht die Nachrichten geloeschter Konten (hoechstens `hoechstens`)."""
        return await self._entfernen(
            "SELECT id, kanal FROM bot_nachrichten WHERE sofort = 1 ORDER BY gesendet, id LIMIT ?",
            (hoechstens,),
        )

    async def nachrichten_loeschen(self, nummern: list[str]) -> int:
        """Loescht genau diese eigenen Nachrichten sofort (beendete Gilde, bevor der Bot ihren
        Server verlaesst); gibt die Zahl der erledigten zurueck."""
        erledigt = 0
        for nummer in nummern:
            erledigt += await self._entfernen(
                "SELECT id, kanal FROM bot_nachrichten WHERE id = ?", (nummer,)
            )
        return erledigt

    async def _entfernen(self, abfrage: str, werte: tuple) -> int:
        """Loescht die Nachrichten, die `abfrage` (fester Text) mit `werte` auswaehlt.

        Bei 403 sieht der Bot den Kanal nicht mehr: Die Nummer wird vergessen, damit sie die
        anderen nicht blockiert.
        """
        if self._konfig is None:
            return 0
        with self._db.verbinden() as c:
            alte = c.execute(abfrage, werte).fetchall()
        erledigt = 0
        for zeile in alte:
            try:
                status = await asyncio.to_thread(
                    self._loeschen, self._konfig, zeile["kanal"], zeile["id"]
                )
            except httpx.HTTPError as fehler:
                log.warning("Discord-Bot: Loeschen fehlgeschlagen (%s)", type(fehler).__name__)
                break
            if status == 403:
                log.warning("Discord-Bot: kein Zugriff mehr auf den Kanal, Nachricht vergessen")
                with self._db.verbinden() as c:
                    c.execute("DELETE FROM bot_nachrichten WHERE id = ?", (zeile["id"],))
                continue
            # 404: schon weg (z. B. von Hand geloescht), das Ziel ist erreicht.
            if status >= 300 and status != 404:
                log.warning(
                    "Discord-Bot: Loeschen nicht moeglich, Discord antwortet mit %s", status
                )
                break
            with self._db.verbinden() as c:
                c.execute("DELETE FROM bot_nachrichten WHERE id = ?", (zeile["id"],))
            erledigt += 1
        return erledigt

    @property
    def beschaeftigt(self) -> bool:
        """Ob noch Meldungen im Hintergrund laufen (Tests warten darauf)."""
        return bool(self._aufgaben)

    async def warten(self) -> None:
        """Wartet auf laufende Meldungen (Tests, Herunterfahren)."""
        if self._aufgaben:
            await asyncio.gather(*self._aufgaben, return_exceptions=True)

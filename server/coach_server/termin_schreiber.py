"""Schreiber der Termin-Posts im Gilden-Discord.

Je Termin laeuft hoechstens ein Hintergrund-Auftrag; zehn Klicks in einer Sekunde werden so zu
hoechstens zwei Bearbeitungen. Bei 429 wird gewartet, 404 und 403 werden als `post_fehler`
gemerkt, andere Fehler zweimal versucht, kein enges Wiederholen (Discord sperrt bei zu vielen
Fehlern). Scheitert das Bild, geht der Post als Text.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time

import httpx

from coach_server import sprache, termin_post, termine
from coach_server.bildwerk import BildFehler, BildWerk
from coach_server.bot import NUMMER_MUSTER, BotKonfig
from coach_server.dienste import Dienste
from coach_server.emojis import emojis_laden
from coach_server.gilden import in_gilde
from coach_server.uhr import zeit_text

log = logging.getLogger("coach_server")

FERTIG, NICHTS, FEHLER = "fertig", "nichts", "fehler"
VERSUCHE = 2  # je Anstoss bei Stoerungen; danach erst wieder beim Takt
WARTEN_MAX_S = 60.0  # laengstes `retry_after`, das der Auftrag selbst abwartet


def discord_post(
    konfig: BotKonfig,
    methode: str,
    pfad: str,
    inhalt: dict,
    bild: tuple[str, bytes] | None,
    timeout_s: float = 15,
) -> tuple[int, dict | None]:
    """Legt eine Nachricht an (POST) oder bearbeitet sie (PATCH); mit Bild als multipart.

    Gibt den HTTP-Status und die JSON-Antwort zurueck (None ohne JSON-Objekt). Blockiert, also im
    Thread rufen.
    """
    url = f"{konfig.api_basis}{pfad}"
    kopf = {"Authorization": f"Bot {konfig.token}"}
    if bild is None:
        antwort = httpx.request(methode, url, headers=kopf, json=inhalt, timeout=timeout_s)
    else:
        name, png = bild
        antwort = httpx.request(
            methode,
            url,
            headers=kopf,
            data={"payload_json": json.dumps(inhalt)},
            files={"files[0]": (name, png, "image/png")},
            timeout=timeout_s,
        )
    try:
        daten = antwort.json()
    except ValueError:
        daten = None
    return antwort.status_code, daten if isinstance(daten, dict) else None


def offen(d: Dienste) -> list[int]:
    """Termine aller Gilden, deren Post fehlt (nur offene Termine) oder nicht dem Stand entspricht
    (fuer den Takt)."""
    with d.db.verbinden() as c:
        zeilen = c.execute(
            "SELECT t.id FROM termine t JOIN gilden g ON g.id = t.gilde_id "
            "WHERE t.kanal_id IS NOT NULL AND t.post_fehler IS NULL AND g.ohne_bot = 0 "
            "AND g.status IN ('aktiv', 'pausiert') "
            "AND ((t.nachricht_id IS NULL AND t.status = 'offen') "
            "OR (t.nachricht_id IS NOT NULL AND COALESCE(t.gepostet_version, 0) < t.version))"
        ).fetchall()
    return [z["id"] for z in zeilen]


def nachholen(d: Dienste) -> int:
    """Jede Minute vom Takt: stoesst den Schreiber fuer alle offenen Unterschiede an."""
    if d.termin_post is None:
        return 0
    nummern = offen(d)
    for nummer in nummern:
        d.termin_post(nummer)
    return len(nummern)


class TerminSchreiber:
    """Ein Hintergrund-Auftrag je Termin; `anstossen` ist der Haken `Dienste.termin_post`."""

    def __init__(self, d: Dienste, bildwerk: BildWerk | None = None, senden=discord_post):
        self._d = d
        self.bildwerk = bildwerk
        self.senden = senden  # Tests: Attrappe
        self._auftraege: dict[int, asyncio.Task] = {}
        self._nochmal: set[int] = set()
        self._zuletzt: dict[int, float] = {}  # Termin -> Zeit der letzten Sendung (monoton)

    def anstossen(self, termin_id: int) -> None:
        """Merkt eine Aenderung vor; kehrt sofort zurueck (laeuft auf der Ereignisschleife)."""
        if self._d.bot.konfig is None:
            return
        if termin_id in self._auftraege:
            self._nochmal.add(termin_id)
            return
        self._auftraege[termin_id] = asyncio.get_running_loop().create_task(
            self._arbeiten(termin_id)
        )

    async def _arbeiten(self, termin_id: int) -> None:
        """Traegt sich im selben Schritt aus, in dem der Auftrag endet: kein Anstoss geht in der
        Luecke bis zu einem Done-Callback verloren, und `warten` sieht keinen fertigen Auftrag."""
        try:
            await self._senden_bis_ruhe(termin_id)
        finally:
            self._auftraege.pop(termin_id, None)

    async def _senden_bis_ruhe(self, termin_id: int) -> None:
        """Sendet, bis kein neuer Anstoss mehr wartet; Stoerungen hoechstens `VERSUCHE` mal."""
        stoerungen = 0
        while True:
            abstand = self._d.betrieb["termine"]["post_abstand_s"]
            rest = abstand - (time.monotonic() - self._zuletzt.get(termin_id, -abstand))
            if rest > 0:
                await asyncio.sleep(rest)
            self._nochmal.discard(termin_id)  # was bis hier kam, ist im neuen Stand
            try:
                ergebnis = await self._einmal(termin_id)
            except Exception:  # noqa: BLE001 - der Auftrag darf den Server nie stoeren
                log.exception("Termin-Post: Fehler beim Senden")
                ergebnis = FEHLER
            self._zuletzt[termin_id] = time.monotonic()
            if isinstance(ergebnis, float):  # 429: warten, dann der neueste Stand
                await asyncio.sleep(ergebnis)
                stoerungen += 1
                if stoerungen <= VERSUCHE:
                    continue
                return
            if ergebnis == FEHLER:
                stoerungen += 1
                if stoerungen < VERSUCHE:
                    continue
                return
            if termin_id not in self._nochmal:
                return

    async def _einmal(self, termin_id: int) -> str | float:
        """Ein Post: FERTIG, NICHTS (nichts zu tun), FEHLER oder die Wartezeit nach 429."""
        d = self._d
        konfig = d.bot.konfig
        with d.db.verbinden() as c:
            t = c.execute(
                "SELECT t.id, t.gilde_id, t.status, t.version, t.kanal_id, t.nachricht_id, "
                "t.gepostet_version, t.post_fehler, g.name AS gilde_name, "
                "g.status AS gilde_status, g.ohne_bot, g.sprache AS gilde_sprache "
                "FROM termine t JOIN gilden g ON g.id = t.gilde_id WHERE t.id = ?",
                (termin_id,),
            ).fetchone()
        if (
            konfig is None
            or t is None
            or t["kanal_id"] is None
            or t["post_fehler"] is not None
            or t["ohne_bot"]
            or t["gilde_status"] not in ("aktiv", "pausiert")
            or (t["nachricht_id"] is None and t["status"] != "offen")
            or (t["nachricht_id"] is not None and t["gepostet_version"] == t["version"])
        ):
            return NICHTS
        termin = termine.detail(d, termin_id, t["gilde_id"])
        # Immer aus der Gilde; nach einem Wechsel stoesst die Einstellung den Neubau an.
        gilde_sprache = sprache.der_gilde(t["gilde_sprache"], d.betrieb)
        bild = await self._bild(termin, t["gilde_name"], gilde_sprache)
        cfg = d.betrieb["termine"]
        inhalt = termin_post.post(
            termin,
            bild[0] if bild else None,
            emojis_laden(d.konfig.datenbank.parent),
            f"{d.konfig.oeffentliche_url}/datenschutz",
            cfg["loeschen_nach_tage"],
            cfg["zeilen_warteliste_max"],
            gilde_sprache,
        )
        if t["nachricht_id"] is None:
            methode, pfad = "POST", f"/channels/{t['kanal_id']}/messages"
        else:
            methode, pfad = "PATCH", f"/channels/{t['kanal_id']}/messages/{t['nachricht_id']}"
        try:
            status, antwort = await asyncio.to_thread(
                self.senden, konfig, methode, pfad, inhalt, bild
            )
        except httpx.HTTPError as fehler:
            log.warning("Termin-Post: Discord nicht erreichbar (%s)", type(fehler).__name__)
            return FEHLER
        if status < 300:
            await self._gesendet(t, termin["version"], methode, antwort)
            return FERTIG
        if status == 429:
            warten = (antwort or {}).get("retry_after", 1.0)
            return min(max(float(warten), 0.5), WARTEN_MAX_S) if _zahl(warten) else 1.0
        if status in (403, 404):
            await self._fehler_merken(t, "rechte" if status == 403 else "fehlt")
            return NICHTS
        nummer = (antwort or {}).get("code")  # Fehlernummer von Discord, kein Geheimnis
        log.warning("Termin-Post: Discord antwortet mit %s (Fehler %s)", status, nummer)
        return FEHLER

    async def _bild(
        self, termin: dict, gilde_name: str, gilde_sprache: str
    ) -> tuple[str, bytes] | None:
        """Das Glas-Bild als (Dateiname, PNG) oder None (Text-Post statt Bild)."""
        cfg = self._d.betrieb["termine"]
        if cfg["post_art"] != "bild" or self.bildwerk is None:
            return None
        jetzt = self._d.uhr.jetzt()
        bank = cfg["zeilen_warteliste_max"]
        daten = termin_post.bild_daten(termin, gilde_name, jetzt, bank, gilde_sprache)
        start = time.monotonic()
        try:
            png = await self.bildwerk.zeichnen("aufstellung", daten)
        except BildFehler as fehler:
            log.warning("Termin-Post: Bild fehlgeschlagen (%s), Post als Text", fehler)
            return None
        dauer = time.monotonic() - start  # Ueber 1 s ist ein Hinweis wert.
        (log.warning if dauer > 1 else log.info)("Termin-Post: Bild in %.2f s", dauer)
        return f"aufstellung-{termin['id']}-{termin['version']}.png", png

    async def _gesendet(self, t, version: int, methode: str, antwort: dict | None) -> None:
        """Merkt den gesendeten Stand; ein neuer Post bekommt seine Nummer und einen Eintrag in
        `bot_nachrichten` (geloescht mit der Frist des Termins)."""
        d = self._d
        jetzt = zeit_text(d.uhr.jetzt())
        nummer = str((antwort or {}).get("id", "")) if methode == "POST" else None
        if methode == "POST" and not NUMMER_MUSTER.fullmatch(nummer):
            log.warning("Termin-Post: Discord nennt keine Nachrichtennummer")
            return
        with d.db.verbinden() as c:
            if nummer is None:
                in_gilde(
                    c,
                    "UPDATE termine SET gepostet_version = :version "
                    "WHERE gilde_id = :gilde_id AND id = :termin",
                    t["gilde_id"],
                    version=version,
                    termin=t["id"],
                )
                return
            geaendert = in_gilde(
                c,
                "UPDATE termine SET nachricht_id = :nummer, gepostet_version = :version "
                "WHERE gilde_id = :gilde_id AND id = :termin AND nachricht_id IS NULL",
                t["gilde_id"],
                nummer=nummer,
                version=version,
                termin=t["id"],
            ).rowcount
            # Termin inzwischen geloescht (Frist): der neue Post geht gleich wieder weg.
            c.execute(
                "INSERT OR IGNORE INTO bot_nachrichten (id, kanal, gesendet, sofort, art, "
                "gilde_id, termin_id) VALUES (?, ?, ?, ?, 'termin', ?, ?)",
                (nummer, t["kanal_id"], jetzt, int(not geaendert), t["gilde_id"], t["id"]),
            )

    async def _fehler_merken(self, t, fehler: str) -> None:
        """404 oder 403: Post fehlt oder der Bot darf nicht schreiben. Bei 403 geht einmal je Fehler
        "Bot darf nicht posten" an Ersteller und Verwalter.
        """
        d = self._d
        log.warning("Termin-Post: %s (Termin %s)", fehler, t["id"])
        konten: list[int] = []
        with d.db.verbinden() as c:
            in_gilde(
                c,
                "UPDATE termine SET post_fehler = :fehler WHERE gilde_id = :gilde_id "
                "AND id = :termin",
                t["gilde_id"],
                fehler=fehler,
                termin=t["id"],
            )
            if fehler == "rechte":
                jetzt = zeit_text(d.uhr.jetzt())
                konten = termine.bot_rechte_melden(c, t["gilde_id"], t["id"], jetzt)
        await termine.geaendert(d, t["gilde_id"], t["id"], t["version"], konten)

    async def warten(self) -> None:
        """Wartet auf laufende Auftraege (Tests)."""
        # Nur offene Auftraege: `await` auf eine schon fertige Aufgabe gibt die Schleife nie ab.
        while offen := [a for a in self._auftraege.values() if not a.done()]:
            await asyncio.gather(*offen, return_exceptions=True)

    async def schliessen(self) -> None:
        """Beim Herunterfahren: Auftraege abbrechen (der Takt holt sie nach dem Start nach)."""
        for auftrag in list(self._auftraege.values()):
            auftrag.cancel()
        await asyncio.gather(*list(self._auftraege.values()), return_exceptions=True)
        if self.bildwerk is not None:
            await asyncio.to_thread(self.bildwerk.schliessen)


def _zahl(wert: object) -> bool:
    """Ob `wert` eine endliche Zahl ist (retry_after aus fremder Antwort)."""
    return isinstance(wert, int | float) and not isinstance(wert, bool) and wert == wert

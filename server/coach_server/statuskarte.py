"""Statuskarte des Bots in #server-status.

Eine Bot-Nachricht, die der Takt bearbeitet statt neu zu posten; ist sie geloescht, legt er eine
neue an. Den Kanal sehen auch Raid-Leads und Tester, darum nichts Vertrauliches (keine
Mitglieder, Tickets, Pfade, Adressen). Erreichbarkeit misst, ob der Server lief, nicht den Weg
dorthin.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

from coach_server.bot import NUMMER_MUSTER, discord_anfrage, textkanal_suchen
from coach_server.dienste import Dienste
from coach_server.gilden_bot import gateway_zustand
from coach_server.sicherung import MUSTER as SICHERUNG_MUSTER
from coach_server.uhr import zeit_text
from raidkompass.version import tupel

log = logging.getLogger("coach_server")
ABSCHNITT_S = 300
GRUEN, GELB, ROT = 0x2ECC71, 0xF1C40F, 0xE74C3C
KARTE_WERT = "statuskarte"  # Name in server_werte: "<kanal>:<nachricht>"
SICHERUNG_WERT = "sicherung_gemeldet"  # Tag der letzten Warnung in #tickets
GATEWAY_TEXT = {
    "verbunden": "steht",
    "verbindet": "verbindet neu",
    "weg": "weg",
    "fehler": "Fehler",
}
LOESCHUNG_WERT = "loeschung_gemeldet"  # Tag der letzten Warnung "Discord-Loeschung haengt"
VERSION_MUSTER = re.compile(r"[0-9]{1,6}(\.[0-9]{1,6}){1,3}")


@dataclass(frozen=True)
class Messwerte:
    """Alles, was auf der Karte steht; Prozentwerte 0 bis 100, None heisst unbekannt."""

    erreichbar: float | None
    cpu: float
    ram: float
    platte: float
    seit: datetime
    app_version: str | None
    min_version: str
    sicherung: str  # "ok", "fehlt" oder "keine" (noch nie gesichert)
    bot_offen: int  # ueberfaellige Discord-Nachrichten des Bots (`bot_ueberfaellig`)
    jetzt: datetime
    gateway: str = "aus"  # `gilden_bot.gateway_zustand`


def balken(prozent: float | None, breite: int = 10) -> str:
    """Balken als Text, z. B. `▰▰▰▰▰▰▰▰▱▱ 80 %`."""
    if prozent is None:
        return "noch keine Daten"
    # Erst die angezeigte Zahl, dann die Teile daraus: 99 % ist nie ein voller Balken.
    wert = round(max(0.0, min(100.0, prozent)))
    voll = wert * breite // 100
    return "▰" * voll + "▱" * (breite - voll) + f" {wert} %"


def _stufe(wert: float | None, gelb: float, rot: float, unten: bool = False) -> int:
    """0 gut, 1 gelb, 2 rot; `unten`: kleine Werte sind schlecht (Erreichbarkeit)."""
    if wert is None:
        return 0
    if unten:
        return 2 if wert < rot else 1 if wert < gelb else 0
    return 2 if wert >= rot else 1 if wert >= gelb else 0


def zustand(m: Messwerte, grenzen: dict) -> tuple[int, list[str]]:
    """Farbe (schlechteste Stufe) und kurze Hinweise zu allem, was nicht gruen ist."""
    gelb, rot = grenzen["gelb"], grenzen["rot"]
    stufen = [
        (
            "Server war öfter weg",
            _stufe(m.erreichbar, gelb["erreichbar_unter"], rot["erreichbar_unter"], unten=True),
        ),
        ("CPU am Limit", _stufe(m.cpu, gelb["cpu_ab"], rot["cpu_ab"])),
        ("Arbeitsspeicher fast voll", _stufe(m.ram, gelb["ram_ab"], rot["ram_ab"])),
        ("Festplatte fast voll", _stufe(m.platte, gelb["platte_ab"], rot["platte_ab"])),
        ("Sicherung fehlt", 1 if m.sicherung == "fehlt" else 0),
        ("Discord-Löschung hängt", 1 if m.bot_offen else 0),
        ("Discord-Verbindung weg, Gilden gesperrt", 2 if m.gateway in ("weg", "fehler") else 0),
    ]
    hoechste = max(stufe for _, stufe in stufen)
    return (GRUEN, GELB, ROT)[hoechste], [text for text, stufe in stufen if stufe]


def _zeit(zeit: datetime, art: str = "R") -> str:
    """Discord-Zeitstempel; jeder sieht ihn in seiner Zeitzone (`R`: "vor 5 Minuten")."""
    return f"<t:{int(zeit.timestamp())}:{art}>"


def karte(m: Messwerte, grenzen: dict) -> dict:
    """Das Embed der Statuskarte."""
    farbe, hinweise = zustand(m, grenzen)
    sicherung = {"ok": "ok", "fehlt": "fehlt", "keine": "noch keine"}[m.sicherung]
    felder = [
        ("Erreichbar (7 Tage)", balken(m.erreichbar), False),
        ("CPU", balken(m.cpu), False),
        ("Arbeitsspeicher", balken(m.ram), False),
        ("Festplatte", balken(m.platte), False),
        ("Läuft seit", _zeit(m.seit), True),
        ("Neueste App", m.app_version or "unbekannt", True),
        ("Mindestversion", m.min_version, True),
        ("Sicherung heute", sicherung, True),
        ("Discord-Löschung", f"{m.bot_offen} offen" if m.bot_offen else "ok", True),
    ]
    if m.gateway != "aus":
        felder.append(("Discord-Verbindung", GATEWAY_TEXT[m.gateway], True))
    felder.append(("Zuletzt geprüft", _zeit(m.jetzt), True))
    embed = {
        "title": "Raidkompass-Server: läuft",
        "color": farbe,
        "fields": [{"name": n, "value": w, "inline": i} for n, w, i in felder],
    }
    if hinweise:
        embed["description"] = "Achtung: " + ", ".join(hinweise) + "."
    return embed


def system_lesen(pfad: Path) -> tuple[float, float, float]:
    """CPU (seit dem letzten Aufruf), Arbeitsspeicher und Festplatte des Rechners in Prozent."""
    import psutil  # noqa: PLC0415 - nur hier gebraucht, die App laedt dieses Modul nie

    return (
        psutil.cpu_percent(interval=None),
        psutil.virtual_memory().percent,
        psutil.disk_usage(str(pfad)).percent,
    )


def version_tupel(version: str) -> tuple[int, ...] | None:
    """Version als Zahlen zum Vergleichen ("0.1.10" > "0.1.9"); None, wenn sie keine ist."""
    return tupel(version, VERSION_MUSTER)


def feed_adresse(d: Dienste) -> str:
    """Adresse der Feed-Datei des eigenen Update-Feeds (`status.feed_kanal`)."""
    kanal = d.betrieb["status"]["feed_kanal"]
    return f"{d.konfig.oeffentliche_url}/updates/{kanal}/releases.{kanal}.json"


def feed_eintraege(adresse: str, timeout_s: float = 10) -> list[dict] | None:
    """Die Pakete (`Assets`) im eigenen Update-Feed, nur mit gueltiger Version; None bei Fehler."""
    try:
        antwort = httpx.get(adresse, timeout=timeout_s)
        if antwort.status_code != 200:
            return None
        eintraege = json.loads(antwort.content)["Assets"]
        return [e for e in eintraege if version_tupel(str(e["Version"]))]
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return None


def feed_version(adresse: str, timeout_s: float = 10) -> str | None:
    """Hoechste Version im eigenen Update-Feed (`releases.<kanal>.json`), sonst None."""
    versionen = [str(e["Version"]) for e in feed_eintraege(adresse, timeout_s) or []]
    return max(versionen, key=version_tupel) if versionen else None


def server_wert(d: Dienste, name: str) -> str | None:
    """Ein fester Wert des Servers aus `server_werte` (z. B. Nummer der Statuskarte)."""
    with d.db.verbinden() as c:
        zeile = c.execute("SELECT wert FROM server_werte WHERE name = ?", (name,)).fetchone()
    return zeile["wert"] if zeile else None


def server_wert_setzen(d: Dienste, name: str, wert: str | None) -> None:
    """Setzt einen Wert in `server_werte`; None loescht ihn."""
    with d.db.verbinden() as c:
        if wert is None:
            c.execute("DELETE FROM server_werte WHERE name = ?", (name,))
        else:
            c.execute(
                "INSERT INTO server_werte (name, wert) VALUES (?, ?) "
                "ON CONFLICT (name) DO UPDATE SET wert = excluded.wert",
                (name, wert),
            )


def lebenszeichen(d: Dienste) -> None:
    """Vermerkt den laufenden 5-Minuten-Abschnitt (vom Takt jede Minute gerufen)."""
    abschnitt = int(d.uhr.jetzt().timestamp() // ABSCHNITT_S)
    with d.db.verbinden() as c:
        c.execute("INSERT OR IGNORE INTO lebenszeichen (abschnitt) VALUES (?)", (abschnitt,))


def lebenszeichen_bereinigen(d: Dienste) -> int:
    """Loescht Lebenszeichen aelter als `status.lebenszeichen_tage`."""
    tage = d.betrieb["status"]["lebenszeichen_tage"]
    grenze = int((d.uhr.jetzt() - timedelta(days=tage)).timestamp() // ABSCHNITT_S)
    with d.db.verbinden() as c:
        return c.execute("DELETE FROM lebenszeichen WHERE abschnitt < ?", (grenze,)).rowcount


def erreichbarkeit(d: Dienste) -> float | None:
    """Anteil der Abschnitte mit Lebenszeichen in den letzten `status.tage` Tagen (Prozent)."""
    jetzt = int(d.uhr.jetzt().timestamp() // ABSCHNITT_S)
    ab = jetzt - d.betrieb["status"]["tage"] * 86400 // ABSCHNITT_S + 1
    with d.db.verbinden() as c:
        erster, anzahl = c.execute(
            "SELECT MIN(abschnitt), COUNT(*) FROM lebenszeichen WHERE abschnitt BETWEEN ? AND ?",
            (ab, jetzt),
        ).fetchone()
    if not anzahl:
        return None
    return 100 * anzahl / (jetzt - max(ab, erster) + 1)


def sicherung_stand(d: Dienste) -> str:
    """Stand der Sicherung: ok (juenger als `status.sicherung_max_h`), fehlt oder keine."""
    ordner = d.konfig.datenbank.parent / d.betrieb["sicherung"]["ordner"]
    zeiten = [p.stat().st_mtime for p in ordner.glob(SICHERUNG_MUSTER)] if ordner.is_dir() else []
    if not zeiten:
        return "keine"
    neueste = datetime.fromtimestamp(max(zeiten), UTC)
    alter = d.uhr.jetzt() - neueste
    return "ok" if alter <= timedelta(hours=d.betrieb["status"]["sicherung_max_h"]) else "fehlt"


def bot_ueberfaellig(d: Dienste) -> int:
    """Discord-Nachrichten des Bots, die laengst weg sein sollten: markiert und aelter als
    `bot.ueberfaellig_nach_min`, oder aelter als `bot.loeschen_nach_tage` plus ein Tag.
    """
    bot, jetzt = d.betrieb["bot"], d.uhr.jetzt()
    frisch = zeit_text(jetzt - timedelta(minutes=bot["ueberfaellig_nach_min"]))
    frist = zeit_text(jetzt - timedelta(days=bot["loeschen_nach_tage"] + 1))
    with d.db.verbinden() as c:
        return c.execute(
            "SELECT COUNT(*) FROM bot_nachrichten "
            "WHERE (sofort = 1 AND gesendet < ?) OR gesendet < ?",
            (frisch, frist),
        ).fetchone()[0]


def loeschung_ueberwachen(d: Dienste) -> int:
    """Stuendlich nach dem Loeschlauf: haengen Nachrichten, geht hoechstens einmal am Tag ein
    Hinweis ohne Namen in den Leitstand. Gibt die Zahl der ueberfaelligen zurueck."""
    offen = bot_ueberfaellig(d)
    heute = zeit_text(d.uhr.jetzt())[:10]
    if offen and server_wert(d, LOESCHUNG_WERT) != heute:
        d.bot.hinweis(f"Discord-Löschung hängt: {offen} Nachrichten des Bots sind noch da.")
        server_wert_setzen(d, LOESCHUNG_WERT, heute)
    return offen


class Statuskarte:
    """Haelt die eine Statusnachricht aktuell; ohne Bot tut sie nichts."""

    def __init__(
        self,
        d: Dienste,
        anfrage: Callable[..., tuple[int, object]] = discord_anfrage,
        system: Callable[[Path], tuple[float, float, float]] = system_lesen,
        feed: Callable[[str], str | None] = feed_version,
    ):
        self._d = d
        self._anfrage = anfrage
        self._system = system
        self._feed = feed
        self._kanal: str | None = None
        self._seit = d.uhr.jetzt()
        self._aufgabe: asyncio.Task | None = None

    def starten(self) -> None:
        """Vom Takt gerufen: aktualisiert im Hintergrund, wenn kein Lauf mehr offen ist."""
        if self._aufgabe is None or self._aufgabe.done():
            self._aufgabe = asyncio.get_running_loop().create_task(self.aktualisieren())

    async def warten(self) -> None:
        """Wartet auf einen offenen Lauf (Tests, Herunterfahren)."""
        if self._aufgabe is not None:
            await asyncio.gather(self._aufgabe, return_exceptions=True)

    def messen(self) -> Messwerte:
        """Sammelt die Werte der Karte (blockiert kurz: Feed-Abruf, Systemwerte)."""
        d = self._d
        cpu, ram, platte = self._system(d.konfig.datenbank.parent)
        return Messwerte(
            erreichbar=erreichbarkeit(d),
            cpu=cpu,
            ram=ram,
            platte=platte,
            seit=self._seit,
            app_version=self._feed(feed_adresse(d)),
            min_version=d.konfig.min_version,
            sicherung=sicherung_stand(d),
            bot_offen=bot_ueberfaellig(d),
            jetzt=d.uhr.jetzt(),
            gateway=gateway_zustand(d),
        )

    async def aktualisieren(self) -> str:
        """Ein Lauf; gibt zurueck, was geschah: aus, kein_kanal, neu, bearbeitet, fehler."""
        d = self._d
        if d.bot.konfig is None:
            return "aus"
        messwerte = await asyncio.to_thread(self.messen)
        self._sicherung_melden(messwerte.sicherung)
        try:
            kanal = self._kanal or await asyncio.to_thread(
                textkanal_suchen, self._anfrage, d.bot.konfig, "server-status"
            )
            if kanal is None:
                log.warning("Statuskarte: kein Kanal, dessen Name auf server-status endet")
                return "kein_kanal"
            self._kanal = kanal
            return await asyncio.to_thread(
                self._senden, kanal, karte(messwerte, d.betrieb["status"])
            )
        except httpx.HTTPError as fehler:
            log.warning("Statuskarte: Discord nicht erreichbar (%s)", type(fehler).__name__)
            return "fehler"

    def _senden(self, kanal: str, embed: dict) -> str:
        """Bearbeitet die gemerkte Nachricht; ist sie weg, legt es eine neue an und merkt sie."""
        d, konfig = self._d, self._d.bot.konfig
        inhalt = {"embeds": [embed], "allowed_mentions": {"parse": []}}
        gemerkt = server_wert(d, KARTE_WERT) or ""
        alt_kanal, _, nummer = gemerkt.partition(":")
        if alt_kanal == kanal and NUMMER_MUSTER.fullmatch(nummer):
            status, _ = self._anfrage(
                konfig, "PATCH", f"/channels/{kanal}/messages/{nummer}", inhalt
            )
            if status == 200:
                return "bearbeitet"
            if status != 404:  # 429 und Stoerungen: naechster Lauf versucht es wieder
                log.warning("Statuskarte: Bearbeiten nicht moeglich, Discord antwortet %s", status)
                return "fehler"
        status, daten = self._anfrage(konfig, "POST", f"/channels/{kanal}/messages", inhalt)
        neu = str(daten.get("id", "")) if isinstance(daten, dict) else ""
        if status >= 300 or not NUMMER_MUSTER.fullmatch(neu):
            log.warning("Statuskarte: Senden nicht moeglich, Discord antwortet %s", status)
            if status == 404:
                self._kanal = None  # Kanal geloescht oder umbenannt: beim naechsten Lauf neu suchen
            return "fehler"
        server_wert_setzen(d, KARTE_WERT, f"{kanal}:{neu}")
        return "neu"

    def _sicherung_melden(self, stand: str) -> None:
        """Fehlt die Sicherung, geht hoechstens einmal am Tag ein Hinweis nach #tickets."""
        d = self._d
        heute = zeit_text(d.uhr.jetzt())[:10]
        if stand != "fehlt" or server_wert(d, SICHERUNG_WERT) == heute:
            return
        stunden = d.betrieb["status"]["sicherung_max_h"]
        d.bot.hinweis(f"Sicherung fehlt seit über {stunden} Stunden.")
        server_wert_setzen(d, SICHERUNG_WERT, heute)

"""Patchnotes jeder neuen App-Version in #ankündigungen, je Version genau einmal.

Beim ersten Lauf merkt sich der Server nur die neueste Version, damit nicht alle alten auf einmal
rausgehen. Vor dem Senden prueft er den Kanalverlauf auf einen eigenen Beitrag; ist er nicht
lesbar, sendet er nicht. Es geht nur der deutsche Abschnitt, nie Namen oder andere Daten.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable

import httpx

from coach_server.bot import NUMMER_MUSTER, BotKonfig, discord_anfrage, textkanal_suchen
from coach_server.dienste import Dienste
from coach_server.sprache import STANDARD
from coach_server.statuskarte import (
    feed_adresse,
    feed_eintraege,
    server_wert,
    server_wert_setzen,
    version_tupel,
)
from raidkompass.patchnotes import sprachteile

log = logging.getLogger("coach_server")
GEPOSTET_WERT = "patchnotes_bis"  # Name in server_werte: hoechste schon gepostete Version
ABSCHNITT = re.compile(r"##\s*Version\s+(\S+)")
MAX_ZEICHEN = 2000  # Grenze von Discord fuer den Text einer Nachricht
LEER = "0.0.0"  # Merkwert nach einem ersten Lauf mit leerem Feed: jede echte Version ist neuer


def abschnitt(markdown: str, version: str) -> list[str]:
    """Die deutschen Zeilen der Notizen zu `version`; ohne Abschnitte gehoert der ganze deutsche
    Text zu ihr."""
    markdown = sprachteile(markdown)[STANDARD]
    if not any(ABSCHNITT.fullmatch(z.strip()) for z in markdown.splitlines()):
        return [z.strip() for z in markdown.splitlines() if z.strip()]
    zeilen, drin = [], False
    for zeile in markdown.splitlines():
        treffer = ABSCHNITT.fullmatch(zeile.strip())
        if treffer:
            drin = treffer.group(1) == version
        elif drin and zeile.strip():
            zeilen.append(zeile.strip())
    return zeilen


def nachricht(version: str, zeilen: list[str]) -> dict:
    """Der Discord-Beitrag, niemand wird angepingt. Der `nonce` mit `enforce_nonce` verhindert
    Doppelposts, wenn eine Antwort von Discord verloren ging.
    """
    text = "\n".join([f"### Raidkompass {version}", *zeilen])
    if len(text) > MAX_ZEICHEN:
        text = text[: MAX_ZEICHEN - 3] + "..."
    return {
        "content": text,
        "allowed_mentions": {"parse": []},
        "nonce": f"patchnotes-{version}"[:25],
        "enforce_nonce": True,
    }


def schon_im_kanal(
    anfrage: Callable[..., tuple[int, object]],
    konfig: BotKonfig,
    kanal: str,
    version: str,
    anzahl: int,
) -> tuple[int, bool]:
    """Ob unter den letzten `anzahl` Nachrichten ein eigener Beitrag "Raidkompass <version>" steht,
    vom Bot selbst geschrieben, damit zitierter Text eines Menschen nicht zaehlt.
    """
    status, ich = anfrage(konfig, "GET", "/users/@me")
    eigene = str(ich.get("id", "")) if status == 200 and isinstance(ich, dict) else ""
    if not NUMMER_MUSTER.fullmatch(eigene):
        return (status if status != 200 else 502), False
    status, nachrichten = anfrage(konfig, "GET", f"/channels/{kanal}/messages?limit={anzahl}")
    if status != 200 or not isinstance(nachrichten, list):
        return (status if status != 200 else 502), False
    ueberschrift = f"Raidkompass {version}"
    for n in nachrichten:
        autor = n.get("author") if isinstance(n, dict) else None
        if not isinstance(autor, dict) or str(autor.get("id", "")) != eigene:
            continue
        if str(n.get("content") or "").split("\n", 1)[0].lstrip("#").strip() == ueberschrift:
            return 200, True
    return 200, False


def notizen_je_version(eintraege: list[dict]) -> dict[str, str]:
    """{Version: NotesMarkdown} aus dem Feed (Full und Delta tragen dieselben Notizen)."""
    notizen: dict[str, str] = {}
    for eintrag in eintraege:
        version, text = str(eintrag["Version"]), str(eintrag.get("NotesMarkdown") or "")
        if len(text) >= len(notizen.get(version, "")):
            notizen[version] = text
    return notizen


class Patchnotes:
    """Postet die Notizen neuer Versionen nach #updates; ohne Bot tut sie nichts."""

    def __init__(
        self,
        d: Dienste,
        anfrage: Callable[..., tuple[int, object]] = discord_anfrage,
        feed: Callable[[str], list[dict] | None] = feed_eintraege,
    ):
        self._d = d
        self._anfrage = anfrage
        self._feed = feed
        self._kanal: str | None = None
        self._aufgabe: asyncio.Task | None = None

    def starten(self) -> None:
        """Vom Takt gerufen: prueft im Hintergrund, wenn kein Lauf mehr offen ist."""
        if self._aufgabe is None or self._aufgabe.done():
            self._aufgabe = asyncio.get_running_loop().create_task(self.pruefen())

    async def warten(self) -> None:
        """Wartet auf einen offenen Lauf (Tests, Herunterfahren)."""
        if self._aufgabe is not None:
            await asyncio.gather(self._aufgabe, return_exceptions=True)

    async def pruefen(self) -> str:
        """Ein Lauf; Ergebnis: aus, fehler, erster_start, nichts_neu, kein_kanal, gepostet."""
        d = self._d
        if d.bot.konfig is None:
            return "aus"
        eintraege = await asyncio.to_thread(self._feed, feed_adresse(d))
        if eintraege is None:
            log.warning("Patchnotes: Update-Feed nicht lesbar")
            return "fehler"
        notizen = notizen_je_version(eintraege)
        gemerkt = version_tupel(server_wert(d, GEPOSTET_WERT) or "")
        if gemerkt is None:
            neueste = max(notizen, key=version_tupel) if notizen else LEER
            server_wert_setzen(d, GEPOSTET_WERT, neueste)
            log.info("Patchnotes: erster Lauf, %s gilt als schon gepostet", neueste)
            return "erster_start"
        neu = sorted((v for v in notizen if version_tupel(v) > gemerkt), key=version_tupel)
        if not neu:
            return "nichts_neu"
        try:
            kanal = self._kanal or await asyncio.to_thread(
                textkanal_suchen, self._anfrage, d.bot.konfig, d.betrieb["updates"]["kanal_endung"]
            )
            if kanal is None:
                log.warning(
                    "Patchnotes: kein Kanal, dessen Name auf %s endet",
                    d.betrieb["updates"]["kanal_endung"],
                )
                return "kein_kanal"
            self._kanal = kanal
            for version in neu:
                if not await asyncio.to_thread(self._posten, kanal, version, notizen[version]):
                    return "fehler"
        except httpx.HTTPError as fehler:
            log.warning("Patchnotes: Discord nicht erreichbar (%s)", type(fehler).__name__)
            return "fehler"
        return "gepostet"

    def _posten(self, kanal: str, version: str, markdown: str) -> bool:
        """Postet eine Version und merkt sie; False heisst: naechster Lauf versucht es wieder."""
        d = self._d
        zeilen = abschnitt(markdown, version)
        if not zeilen:
            log.warning("Patchnotes: im Feed stehen keine Notizen zu %s, nichts gepostet", version)
            server_wert_setzen(d, GEPOSTET_WERT, version)
            return True
        anzahl = d.betrieb["updates"]["verlauf_anzahl"]
        status, da = schon_im_kanal(self._anfrage, d.bot.konfig, kanal, version, anzahl)
        if status == 200 and da:
            log.info("Patchnotes: %s steht schon im Kanal, nicht noch einmal gepostet", version)
        elif status == 200:
            status, _ = self._anfrage(
                d.bot.konfig, "POST", f"/channels/{kanal}/messages", nachricht(version, zeilen)
            )
        if status >= 300:  # 429 und Stoerungen: naechster Lauf
            log.warning(
                "Patchnotes: Discord antwortet %s, naechster Lauf versucht es wieder", status
            )
            if status == 404:
                self._kanal = None  # Kanal geloescht oder umbenannt: neu suchen
            return False
        server_wert_setzen(d, GEPOSTET_WERT, version)
        return True

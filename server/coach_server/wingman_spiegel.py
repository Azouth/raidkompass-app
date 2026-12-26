"""Wingman ueber unseren Server: die App fragt nur noch uns, Wingman wird als Quelle genannt
(Abmachung mit dem Betreiber von gw2wingman).

Nur die vier genutzten Pfade, nur fuer freigeschaltete Mitglieder, kein offener Proxy. Top-Logs
nur fuer Links aus einer gemerkten Statistik, sonst koennte jeder die Platte fuellen. Antworten
werden gekuerzt, begrenzt und gecacht; je Mitglied und gesamt gibt es Abruf-Grenzen (429).
"""

from __future__ import annotations

import asyncio
import gzip
import json
import os
import re
import time
import zlib
from collections.abc import Callable, Mapping
from functools import cache
from pathlib import Path
from urllib.parse import quote, urlparse

import httpx
from fastapi import APIRouter, Query, Request
from fastapi.responses import Response

import raidkompass
from coach_server import wingman_kuerzen
from coach_server.anmeldung import Mitglied
from coach_server.dienste import ApiFehler, dienste_von
from coach_server.zugriff import Angemeldet
from raidkompass.abruf_fehler import AbrufFehler
from raidkompass.app.abruf_grenzen import holen
from raidkompass.version import VERSION

router = APIRouter(prefix="/v1/wingman/api")

# Was in Adressen und Dateinamen landet, muss harmlos sein (Regeln wie `raidkompass/wingman`).
ERA_ID = re.compile(r"[0-9A-Za-z][0-9A-Za-z._-]{0,19}")
KB = 1024
GZ = ".v2.json.gz"  # Format 2: gekuerzt, ohne Namen
SPERREN = 64
# Abruf(url, grenze_bytes, frist_s) -> Antwort, Fehler als AbrufFehler.
Abruf = Callable[[str, int, float], bytes]
# Kuerzen(Antwort als JSON) -> nur das, was die App liest (`wingman_kuerzen`).
Kuerzen = Callable[[object], object]


@cache
def wingman_konfig() -> dict:
    """`raidkompass/konfig/wingman.json`: dieselben Pfade und Grenzen wie in der App."""
    pfad = Path(raidkompass.__file__).parent / "konfig" / "wingman.json"
    return json.loads(pfad.read_text(encoding="utf8"))


def quelle_lesen(umgebung: Mapping[str, str], login_modus: str) -> str | None:
    """Adresse von Wingman fuer diesen Server, None heisst aus; ValueError bei fremder Adresse."""
    wert = umgebung.get("WINGMAN_QUELLE")
    if wert is None:
        return None if login_modus == "test" else wingman_konfig()["basis"].rstrip("/")
    if wert == "aus":
        return None
    teile = urlparse(wert)
    if teile.scheme != "http" or teile.hostname not in ("127.0.0.1", "localhost") or not teile.port:
        raise ValueError("WINGMAN_QUELLE: nur 'aus' oder http://127.0.0.1:<port> (Attrappe)")
    return wert.rstrip("/")


def abruf_bauen(http: httpx.Client | None = None) -> Abruf:
    """Der echte Abruf: ein httpx-Client fuer alle Anfragen, Kennung ohne Nutzerdaten."""
    http = http or httpx.Client()
    kopf = {"User-Agent": f"Raidkompass/{VERSION}"}
    return lambda url, grenze, frist: holen(http, url, grenze, frist, kopf)


class WingmanSpiegel:
    """Holt und merkt sich Wingman-Antworten; je Eintrag laeuft hoechstens ein Abruf zugleich."""

    def __init__(
        self,
        ordner: Path,
        quelle: str | None,
        betrieb: dict,
        abruf: Abruf | None = None,
        uhr: Callable[[], float] = time.time,
    ):
        self.ordner = ordner
        self.quelle = quelle
        self.kfg = wingman_konfig()
        self.werte = betrieb["wingman"]
        self._abruf = abruf or (abruf_bauen() if quelle else None)
        self._uhr = uhr
        # Feste Zahl von Sperren statt einer je Name: eine Liste je Name wuechse mit jeder Era und
        # jedem Link. Zwei Namen auf derselben Sperre warten nur kurz.
        self._sperren = [asyncio.Lock() for _ in range(SPERREN)]
        self._gleichzeitig = asyncio.Semaphore(self.werte["gleichzeitig"])
        self._links: dict[str, set[str]] | None = None
        self.angefragt: list[str] = []

    async def antwort(
        self,
        art: str,
        name: str,
        pfad: str,
        ttl_s: float,
        darf: Callable[[], bool],
        kuerzen: Kuerzen,
    ) -> bytes:
        """Antwort fuer `name` aus dem Speicher oder frisch von Wingman (`kuerzen` vor dem
        Speichern); ohne beides 502."""
        async with self._sperren[zlib.crc32(name.encode()) % SPERREN]:
            alt, alter = await asyncio.to_thread(self._lesen, name)
            if alt is not None and alter < ttl_s:
                return alt
            if self.quelle is None or self._gesperrt(name):
                return self._ersatz(name, alt)
            if not darf():
                if alt is not None:
                    return alt
                raise ApiFehler(429, "zu_viele_anfragen")
            url = self.quelle + pfad
            self.angefragt.append(url)
            grenze = int(self.kfg["max_kb"][art] * KB)
            try:
                async with self._gleichzeitig:
                    roh = await asyncio.to_thread(self._abruf, url, grenze, self.kfg["timeout_s"])
                    daten = await asyncio.to_thread(json.loads, roh)  # nur gueltiges JSON
            except (AbrufFehler, ValueError, RecursionError):
                self._fehler_merken(name, b"")
                return self._ersatz(name, alt)
            if isinstance(daten, dict) and "error" in daten:
                # Wingman kennt es nicht (oder gerade nicht): nur fuer die Fehlersperre merken,
                # sonst bliebe jede erfundene Era dauerhaft liegen.
                self._fehler_merken(name, roh)
                return alt if alt is not None else roh
            daten = await asyncio.to_thread(kuerzen, daten)
            roh = json.dumps(daten, ensure_ascii=False, separators=(",", ":")).encode("utf8")
            await asyncio.to_thread(self._schreiben, name, roh)
            if art == "boss" and self._links is not None:
                _vereinen(self._links, wingman_kuerzen.top_kuerzel(daten))
            return roh

    async def top_kuerzel(self, link: str) -> set[str] | None:
        """Kuerzel der Rekordspieler, die gemerkte Boss-Statistiken fuer diesen Link nennen; None,
        wenn keine den Link nennt und sein Log auch nicht schon hier liegt."""
        if self._links is None:
            self._links = await asyncio.to_thread(self._links_lesen)
        if link in self._links:
            return self._links[link]
        return set() if self._datei(f"top_{link}").exists() else None

    def era_zu(self, era: str) -> bool:
        """Ist die Era abgeschlossen (laut gemerkter Era-Liste)? Dann aendert sich ihre Statistik
        nicht mehr."""
        return era in self._abgeschlossen()

    def aufraeumen(self) -> int:
        """Loescht Nicht-Gebrauchtes (stuendlich vom Takt): alte Top-Logs und Statistiken,
        abgelaufene Fehlersperren, Zwischen- und fremde Dateien, dann die Groessengrenze. Gibt
        die Zahl der Dateien zurueck.
        """
        if not self.ordner.exists():
            return 0
        jetzt = self._uhr()
        alt = jetzt - self.werte["top_log_tage"] * 86400
        zu = self._abgeschlossen()
        weg = 0
        for datei in list(self.ordner.iterdir()):
            n, zeit = datei.name, datei.stat().st_mtime
            if n.endswith(".fehler"):
                loeschen = zeit < jetzt - self.kfg["fehler_ttl_min"] * 60
            elif n.endswith(".tmp"):
                loeschen = zeit < jetzt - 3600
            elif n.startswith("top_") and n.endswith(GZ):
                loeschen = zeit < alt
            elif n.startswith("boss_") and n.endswith(GZ):
                era = n.removesuffix(GZ).split("_", 2)[-1]
                loeschen = zeit < alt and era not in zu
            else:
                loeschen = n not in (f"patches{GZ}", f"bosse{GZ}")
            if loeschen:
                datei.unlink(missing_ok=True)
                weg += 1
        weg += self._platz_schaffen()
        self._links = None  # beim naechsten Top-Log neu aus den uebrigen Statistiken
        return weg

    def _abgeschlossen(self) -> set[str]:
        """Eras mit einem `until` vor heute laut gemerkter Era-Liste."""
        roh, _ = self._lesen("patches")
        try:
            patches = json.loads(roh)["patches"] if roh else []
        except (ValueError, KeyError, TypeError):
            return set()
        heute = time.strftime("%Y-%m-%d", time.gmtime(self._uhr()))
        return {
            p["id"]
            for p in (patches if isinstance(patches, list) else [])
            if isinstance(p, dict)
            and isinstance(p.get("id"), str)
            and isinstance(p.get("until"), str)
            and p["until"]
            and p["until"] < heute
        }

    def _links_lesen(self) -> dict[str, set[str]]:
        """Link -> Kuerzel aus allen gemerkten Boss-Statistiken (neben der Ereignisschleife)."""
        links: dict[str, set[str]] = {}
        for datei in self.ordner.glob(f"boss_*{GZ}") if self.ordner.exists() else []:
            roh, _ = self._lesen(datei.name.removesuffix(GZ))
            try:
                _vereinen(links, wingman_kuerzen.top_kuerzel(json.loads(roh)) if roh else {})
            except (ValueError, RecursionError):
                continue
        return links

    def _platz_schaffen(self) -> int:
        """Haelt den Ordner unter `ordner_max_mb`: die aeltesten Dateien gehen zuerst."""
        dateien = sorted(
            ((d.stat().st_mtime, d.stat().st_size, d) for d in self.ordner.glob(f"*{GZ}")),
            key=lambda e: e[0],
        )
        rest = sum(groesse for _, groesse, _ in dateien) - self.werte["ordner_max_mb"] * KB * KB
        weg = 0
        for _, groesse, datei in dateien:
            if rest <= 0:
                break
            datei.unlink(missing_ok=True)
            rest -= groesse
            weg += 1
        return weg

    def _datei(self, name: str, endung: str = GZ) -> Path:
        self.ordner.mkdir(parents=True, exist_ok=True)
        return self.ordner / f"{name}{endung}"

    def _lesen(self, name: str) -> tuple[bytes | None, float]:
        """(Antwort, Alter in s); eine kaputte Datei gilt als fehlend."""
        datei = self._datei(name)
        try:
            return gzip.decompress(datei.read_bytes()), self._uhr() - datei.stat().st_mtime
        except (OSError, EOFError, gzip.BadGzipFile):
            return None, 0.0

    def _schreiben(self, name: str, roh: bytes) -> None:
        """Atomar: erst eine Zwischendatei, dann umbenennen; danach die Groessengrenze."""
        ziel = self._datei(name)
        zwischen = ziel.with_suffix(".tmp")
        zwischen.write_bytes(gzip.compress(roh, compresslevel=6))
        zwischen.replace(ziel)
        self._stempeln(ziel)
        self._datei(name, ".fehler").unlink(missing_ok=True)
        self._platz_schaffen()

    def _fehler_merken(self, name: str, antwort: bytes) -> None:
        """Sperrt `name` fuer `fehler_ttl_min`; `antwort` ist Wingmans Fehlermeldung oder leer."""
        fehler = self._datei(name, ".fehler")
        fehler.write_bytes(antwort)
        self._stempeln(fehler)

    def _ersatz(self, name: str, alt: bytes | None) -> bytes:
        """Ohne frische Antwort: das Gemerkte, sonst Wingmans letzte Fehlermeldung, sonst 502."""
        if alt is not None:
            return alt  # veraltet ist besser als nichts
        try:
            gemerkt = self._datei(name, ".fehler").read_bytes()
        except OSError:
            gemerkt = b""
        if gemerkt:
            return gemerkt
        raise ApiFehler(502, "wingman_nicht_erreichbar")

    def _stempeln(self, datei: Path) -> None:
        """Aenderungszeit nach der Uhr des Servers: daran misst sich das Alter eines Eintrags."""
        jetzt = self._uhr()
        os.utime(datei, (jetzt, jetzt))

    def _gesperrt(self, name: str) -> bool:
        datei = self._datei(name, ".fehler")
        try:
            alter = self._uhr() - datei.stat().st_mtime
        except OSError:
            return False
        return alter < self.kfg["fehler_ttl_min"] * 60


def _vereinen(ziel: dict[str, set[str]], neu: dict[str, set[str]]) -> None:
    """Link -> Kuerzel: neue Eintraege dazu, bei gleichem Link die Kuerzel zusammen."""
    for link, kuerzel in neu.items():
        ziel.setdefault(link, set()).update(kuerzel)


def _spiegel(request: Request) -> WingmanSpiegel:
    return dienste_von(request).wingman


def _darf(request: Request, ich: Mitglied) -> Callable[[], bool]:
    """Zaehlt einen Abruf bei Wingman (nur, wenn wirklich geholt wird): je Mitglied und fuer den
    ganzen Server, damit auch viele Konten zusammen Wingman nicht ueberlasten."""
    d = dienste_von(request)
    w = d.betrieb["wingman"]
    return lambda: (
        d.begrenzer.erlaubt("wingman", str(ich.id), w["abrufe_je_stunde"], 3600)
        and d.begrenzer.erlaubt("wingman_gesamt", "server", w["abrufe_gesamt_je_stunde"], 3600)
    )


def _json(roh: bytes) -> Response:
    return Response(roh, media_type="application/json")


def _ttl() -> float:
    return wingman_konfig()["ttl_h"] * 3600


@router.get("/patches")
async def patches(request: Request, ich: Angemeldet) -> Response:
    """Wingmans Era-Liste."""
    pfad = wingman_konfig()["endpunkte"]["patches"]
    antwort = await _spiegel(request).antwort(
        "patches", "patches", pfad, _ttl(), _darf(request, ich), wingman_kuerzen.patches
    )
    return _json(antwort)


@router.get("/bosses")
async def bosse(request: Request, ich: Angemeldet) -> Response:
    """Wingmans Bossliste."""
    pfad = wingman_konfig()["endpunkte"]["bosse"]
    antwort = await _spiegel(request).antwort(
        "bosse", "bosse", pfad, _ttl(), _darf(request, ich), wingman_kuerzen.bosse
    )
    return _json(antwort)


@router.get("/boss")
async def boss(
    request: Request,
    ich: Angemeldet,
    era: str = Query(max_length=20),
    boss_id: int = Query(alias="bossID", ge=-(10**9), le=10**9),
) -> Response:
    """Statistik eines Bosses in einer Era; abgeschlossene Eras bleiben dauerhaft gemerkt."""
    # Die Era landet in der Adresse bei Wingman und im Dateinamen: nur die harmlose Form.
    if not ERA_ID.fullmatch(era):
        raise ApiFehler(422, "ungueltig", {"felder": ["era"]})
    spiegel = _spiegel(request)
    pfad = wingman_konfig()["endpunkte"]["boss"].format(era=quote(era, safe=""), boss_id=boss_id)
    ttl = float("inf") if spiegel.era_zu(era) else _ttl()
    name = f"boss_{boss_id}_{era}"
    antwort = await spiegel.antwort(
        "boss", name, pfad, ttl, _darf(request, ich), wingman_kuerzen.boss
    )
    return _json(antwort)


@router.get("/getJson/{link}")
async def top_log(request: Request, ich: Angemeldet, link: str) -> Response:
    """Ein Top-Log (EI-HTML-Daten); ein Log aendert sich nicht. Nur Links aus einer gemerkten
    Boss-Statistik, und je Mitglied `top_logs_je_stunde` (auch gemerkte zaehlen)."""
    if len(link) > wingman_konfig()["link_max"] or not wingman_kuerzen.LINK.fullmatch(link):
        raise ApiFehler(422, "ungueltig", {"felder": ["link"]})
    spiegel = _spiegel(request)
    gesucht = await spiegel.top_kuerzel(link)
    if gesucht is None:
        raise ApiFehler(404, "nicht_gefunden")
    d = dienste_von(request)
    grenze = d.betrieb["wingman"]["top_logs_je_stunde"]
    if not d.begrenzer.erlaubt("wingman_top", str(ich.id), grenze, 3600):
        raise ApiFehler(429, "zu_viele_anfragen")
    pfad = wingman_konfig()["endpunkte"]["top_log"].format(link=link)
    antwort = await spiegel.antwort(
        "top_log",
        f"top_{link}",
        pfad,
        float("inf"),
        _darf(request, ich),
        lambda daten: wingman_kuerzen.top_log(daten, link, gesucht),
    )
    return _json(antwort)

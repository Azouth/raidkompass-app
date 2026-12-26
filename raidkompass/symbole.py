"""Skill-Symbole als eingebettete Bilder: Python holt sie von render.guildwars2.com, legt sie in
`<daten>/cache/symbole/` ab und gibt `data:image/png;base64,...` weiter; die Seiten laden keine
fremden Bilder.

Netz blockiert nie: `daten_uris` liefert nur den Cache und merkt den Rest fuer den Hintergrund
vor; nur die Symbol-Adresse geht hinaus. Aus mit `GW2COACH_WINGMAN=aus`. Den Abruf reicht die App
hinein.
"""

from __future__ import annotations

import base64
import functools
import logging
import re
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

from raidkompass import build_referenz, guides, wingman
from raidkompass.dateien import atomar_schreiben
from raidkompass.konfig import konfig_datei

log = logging.getLogger("raidkompass")

PFAD = re.compile(r"^/file/([0-9A-Fa-f]{40})/(\d{1,12})\.png$")
SCHLUESSEL = re.compile(r"^([0-9A-F]{40})-(\d{1,12})$")
PNG_KOPF = b"\x89PNG\r\n\x1a\n"
DATEN_URI = "data:image/png;base64,"
KB = 1024
# Fehler, nach denen ein zweiter Versuch Sinn hat; ein 404 oder ein falsches Format bleibt falsch.
NOCHMAL = ("netz", "zu_langsam", "status_429")
# Ohne Netz hat das Vorladen keinen Sinn mehr: es hoert auf und wartet auf den naechsten Start.
KEIN_NETZ = ("netz", "zu_langsam")


@functools.cache
def _host() -> str:
    """Host der Symbole laut Konfig (render.guildwars2.com)."""
    return urlsplit(konfig_datei("rotation.json")["symbole"]["basis"]).netloc


def schluessel(url) -> str | None:
    """Schluessel eines Symbols von render.guildwars2.com, sonst None."""
    if not isinstance(url, str) or len(url) > 300:
        return None
    teile = urlsplit(url)
    if teile.scheme != "https" or teile.netloc != _host() or teile.query or teile.fragment:
        return None
    treffer = PFAD.match(teile.path)
    return f"{treffer[1].upper()}-{treffer[2]}" if treffer else None


def adresse(basis: str, schl: str) -> str:
    """Adresse eines Symbols aus seinem Schluessel."""
    signatur, datei = schl.split("-")
    return f"{basis}/file/{signatur}/{datei}.png"


def vorladen_liste(kfg: dict | None = None) -> list[str]:
    """Adressen zum Vorladen: Klassen der Raid-Builds, Boons, die Boons und Zustaende am
    Test-Golem (Reiter Addons, Plan Addons 9), dann die Symbole aller Builds."""
    kfg = kfg or konfig_datei("rotation.json")["symbole"]
    klassen = [k["icon"] for k in konfig_datei("raid_builds.json")["klassen"]]
    golem = guides.listen_symbole(guides.uebung_laden(guides.TEST_GOLEM))
    builds = [
        v["icon"] for b in build_referenz.laden() for v in b["anzeige"].values() if v.get("icon")
    ]
    return [*klassen, *kfg["vorladen_boons"].values(), *golem, *builds]


def mit_symbol(liste: list[dict]) -> list[dict]:
    """Eintraege einer Boon- oder Zustandsliste (Feld `icon`) mit `symbol`, dem Schluessel ihres
    Bilds; ueber ihn setzt die Seite fehlende Bilder nach (`teile/symbol_nachladen.js`)."""
    return [{**z, "symbol": schluessel(z.get("icon"))} for z in liste]


def _schluessel_von(eintraege: Iterable) -> list[str]:
    """Schluessel aus Schluesseln oder Adressen, ohne Doppelte, in der Reihenfolge der Eingabe."""
    gesucht = {}
    for e in eintraege:
        schl = e if isinstance(e, str) and SCHLUESSEL.match(e) else schluessel(e)
        if schl:
            gesucht[schl] = None
    return list(gesucht)


def _nochmal(code: str) -> bool:
    return code in NOCHMAL or code.startswith("status_5")


class Symbole:
    """Symbol-Cache mit Abruf im Hintergrund; `angefragt` nennt die angefragten Adressen."""

    def __init__(
        self,
        cache_ordner: str | Path,
        kfg: dict | None = None,
        umgebung: Mapping[str, str] | None = None,
        abruf: wingman.Abruf | None = None,
        uhr: Callable[[], float] = time.monotonic,
    ):
        self.kfg = kfg or konfig_datei("rotation.json")["symbole"]
        self.basis = wingman.basis(self.kfg["basis"], umgebung) if abruf else None
        self.ordner = Path(cache_ordner) / "symbole"
        self._abruf = abruf
        self._uhr = uhr
        self._sperre = threading.Condition()
        self._halt = threading.Event()
        self._seite: set[str] = set()  # von einer Seite angefragt, kommt zuerst
        self._vorladen: dict[str, None] = {}  # geordnete Menge, kommt danach
        self._in_arbeit: dict[str, bool] = {}  # Schluessel -> eine Seite wartet darauf
        self._arbeiter = 0
        self._vorlader = 0
        self._gescheitert: dict[str, float] = {}
        self._pool: ThreadPoolExecutor | None = None
        self.angefragt: deque[str] = deque(maxlen=50)

    def daten_uris(self, eintraege: Iterable[str]) -> dict[str, str]:
        """Schluessel -> `data:`-Adresse fuer alle Symbole im Cache; Fehlende kommen spaeter.

        `eintraege` sind Schluessel (aus `rotation.zeitleiste`) oder Adressen; was keins von
        beiden ist, wird uebergangen.
        """
        ergebnis, fehlend = {}, []
        for schl in sorted(_schluessel_von(eintraege)):
            roh = self._aus_cache(schl)
            if roh is None:
                fehlend.append(schl)
            else:
                ergebnis[schl] = DATEN_URI + base64.b64encode(roh).decode("ascii")
        if fehlend and self.basis:
            self._vormerken(fehlend, seite=True)
        return ergebnis

    def vorladen(self, eintraege: Iterable[str]) -> int:
        """Merkt fehlende Symbole mit niedriger Prioritaet vor; gibt ihre Zahl zurueck.

        Hoechstens `vorladen_max`, damit eine kaputte Liste den Server nicht flutet.
        """
        if not self.basis:
            return 0
        fehlend = [s for s in _schluessel_von(eintraege) if self._aus_cache(s) is None]
        return self._vormerken(fehlend[: self.kfg["vorladen_max"]], seite=False)

    def laedt(self) -> bool:
        """Holt der Abruf gerade Symbole, auf die eine Seite wartet? Dann lohnt das Nachfragen.

        Vorladen zaehlt nicht, gescheiterte Symbole auch nicht: sie warten `fehler_ttl_min`, die
        Seite fragt also nicht endlos nach.
        """
        with self._sperre:
            return bool(self._seite) or any(self._in_arbeit.values())

    def warten(self, timeout_s: float | None = None) -> bool:
        """Wartet, bis kein Abruf mehr laeuft (Tests); True, wenn alles fertig ist."""
        with self._sperre:
            return self._sperre.wait_for(lambda: self._arbeiter == 0, timeout_s)

    def stoppen(self) -> None:
        """Bricht alles Vorgemerkte ab (App-Ende); ein laufender Abruf endet nach seiner Frist."""
        self._halt.set()
        with self._sperre:
            self._seite.clear()
            self._vorladen.clear()
            pool = self._pool
        if pool is not None:
            pool.shutdown(wait=False, cancel_futures=True)

    def _aus_cache(self, schl: str) -> bytes | None:
        """PNG aus dem Cache; eine kaputte Datei wird geloescht und neu geholt."""
        datei = self.ordner / f"{schl}.png"
        try:
            roh = datei.read_bytes()
        except OSError:
            return None
        if roh.startswith(PNG_KOPF) and len(roh) <= self.kfg["max_kb"] * KB:
            return roh
        datei.unlink(missing_ok=True)
        return None

    def _vormerken(self, fehlend: list[str], seite: bool) -> int:
        """Merkt Fehlendes vor (Seite vor Vorladen) und startet freie Arbeiter."""
        jetzt = self._uhr()
        sperre_s = self.kfg["fehler_ttl_min"] * 60
        neu = 0
        with self._sperre:
            if self._halt.is_set():
                return 0
            for schl in fehlend:
                if schl in self._in_arbeit:
                    # Laeuft schon (z. B. beim Vorladen): nicht doppelt holen, aber darauf warten.
                    self._in_arbeit[schl] = self._in_arbeit[schl] or seite
                elif jetzt - self._gescheitert.get(schl, jetzt - sperre_s) < sperre_s:
                    continue
                elif seite and schl not in self._seite:
                    self._vorladen.pop(schl, None)
                    self._seite.add(schl)
                    neu += 1
                elif not seite and schl not in self._seite and schl not in self._vorladen:
                    self._vorladen[schl] = None
                    neu += 1
            self._arbeiter_starten()
        return neu

    def _arbeiter_starten(self) -> None:
        """Startet so viele Arbeiter, wie Arbeit da ist und `parallel` erlaubt (Sperre gehalten)."""
        parallel = self.kfg["parallel"]
        vorladen_frei = max(0, self.kfg["vorladen_parallel"] - self._vorlader)
        bedarf = len(self._seite) + min(len(self._vorladen), vorladen_frei)
        for _ in range(min(bedarf, parallel - self._arbeiter)):
            if self._pool is None:
                self._pool = ThreadPoolExecutor(parallel, thread_name_prefix="symbole")
            self._arbeiter += 1
            self._pool.submit(self._arbeiten).add_done_callback(self._abgesagt)

    def _abgesagt(self, auftrag: Future) -> None:
        """Ein beim Stoppen abgesagter Arbeiter zaehlt nicht mehr (sonst wartet `warten` ewig)."""
        if auftrag.cancelled():
            with self._sperre:
                self._arbeiter -= 1
                self._sperre.notify_all()

    def _naechster(self) -> tuple[str, bool] | None:
        """Naechstes Symbol (Seite zuerst) und ob es vorgeladen wird (Sperre gehalten)."""
        if self._halt.is_set():
            return None
        if self._seite:
            schl = min(self._seite)
            self._seite.discard(schl)
            self._in_arbeit[schl] = True
            return schl, False
        if self._vorladen and self._vorlader < self.kfg["vorladen_parallel"]:
            schl = next(iter(self._vorladen))
            del self._vorladen[schl]
            self._in_arbeit[schl] = False
            self._vorlader += 1
            return schl, True
        return None

    def _arbeiten(self) -> None:
        """Ein Arbeiter im Pool: holt, bis nichts mehr fuer ihn vorgemerkt ist."""
        while True:
            with self._sperre:
                naechster = self._naechster()
                if naechster is None:
                    self._arbeiter -= 1
                    self._sperre.notify_all()
                    return
            schl, vorladen = naechster
            try:
                fehler = self._holen(schl)
            except Exception:  # noqa: BLE001 (ein Symbol darf die App nie stoeren)
                log.exception("Symbol %s", schl)
                fehler = "ausnahme"
            with self._sperre:
                del self._in_arbeit[schl]
                if vorladen:
                    self._vorlader -= 1
                if fehler:
                    self._gescheitert[schl] = self._uhr()
                if vorladen and fehler in KEIN_NETZ and self._vorladen:
                    log.info("Vorladen der Symbole beendet (%s)", fehler)
                    self._vorladen.clear()

    def _holen(self, schl: str) -> str | None:
        """Holt ein Symbol in den Cache; None bei Erfolg, sonst der Fehlercode."""
        url = adresse(self.basis, schl)
        versuche = self.kfg["versuche"]
        for versuch in range(1, versuche + 1):
            self.angefragt.append(url)
            try:
                roh = self._abruf(url, self.kfg["max_kb"] * KB, self.kfg["timeout_s"])
            except wingman.AbrufFehler as fehler:
                letzter = versuch == versuche or not _nochmal(fehler.code)
                # Pause waechst mit jedem Versuch; `stoppen` beendet sie sofort.
                if letzter or self._halt.wait(self.kfg["pause_s"] * versuch):
                    log.info("Symbol %s scheitert (%s)", schl, fehler.code)
                    return fehler.code
                continue
            if not roh.startswith(PNG_KOPF):
                return "format"
            self.ordner.mkdir(parents=True, exist_ok=True)
            atomar_schreiben(self.ordner / f"{schl}.png", roh)
            return None
        return "versuche"

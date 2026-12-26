"""Downloads fuer die arcdps-Einrichtung; nur hier wird dafuer gefunkt. Nur HTTPS (im Testmodus HTTP
an diesem PC), Zertifikate gegen certifi, Weiterleitungen selbst verfolgt und nur zu erlaubten
Hosts, Groessengrenze auf gezaehlte Bytes (arcdps sendet keine Content-Length), Zeitlimits,
Kennung ohne Nutzerdaten.
"""

from __future__ import annotations

import json
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path

import httpx
from kern.windows import dateiversion

from raidkompass import arcdps_quellen
from raidkompass.app.server_verbindung import tls_kontext
from raidkompass.arcdps_quellen import PRUEFUNG, QUELLE_FEHLT, QuellFehler, QuellInfo
from raidkompass.konfig import LOKALE_NAMEN
from raidkompass.version import VERSION

WEITERLEITUNG = {301, 302, 303, 307, 308}
KB = 1024


class Lader:
    """Laedt Quellen und Dateien fuer die arcdps-Einrichtung. `version` liest die Versionsressource
    eines Downloads, `uhr` misst Fristen, `angefragt` nennt die zuletzt angefragten Adressen.
    """

    def __init__(
        self,
        kfg: dict | None = None,
        version: arcdps_quellen.VersionsLeser = dateiversion,
        http: httpx.Client | None = None,
        uhr: Callable[[], float] = time.monotonic,
    ):
        self.kfg = kfg or arcdps_quellen.konfig_laden()
        self.grenzen = self.kfg["grenzen"]
        self._version = version
        self._uhr = uhr
        zeiten = httpx.Timeout(self.grenzen["lesen_s"], connect=self.grenzen["verbinden_s"])
        self._http = http or httpx.Client(timeout=zeiten, verify=tls_kontext())
        # identity: die Grenzen zaehlen so die Bytes, die wirklich ueber die Leitung kommen.
        self._kopf = {"User-Agent": f"Raidkompass/{VERSION}", "Accept-Encoding": "identity"}
        self._gemerkt: dict[str, tuple[float, object]] = {}
        self.angefragt: deque[str] = deque(maxlen=50)

    # ---------------------------------------------------------------- Quellen

    def quelle(self, teil: str) -> QuellInfo:
        """Neuester Stand eines Teils laut Quelle; wirft `QuellFehler`, wenn sie unbrauchbar ist."""
        if teil == "arcdps":
            _, md5, version = arcdps_quellen.arcdps_adressen(self.kfg)
            return arcdps_quellen.arcdps_info(self.kfg, self._text(version), self._text(md5))
        api = arcdps_quellen.github_api(self.kfg, teil)
        return arcdps_quellen.github_info(self.kfg, teil, self._json(api))

    def quellen_lesen(self) -> dict[str, QuellInfo | None]:
        """Alle Teile; eine unbrauchbare Quelle ergibt None (ob das stoert, sagt der Plan)."""
        ergebnis: dict[str, QuellInfo | None] = {}
        for teil in arcdps_quellen.TEILE:
            try:
                ergebnis[teil] = self.quelle(teil)
            except QuellFehler:
                ergebnis[teil] = None
        return ergebnis

    def laden(self, info: QuellInfo, ordner: Path) -> Path:
        """Laedt die Datei eines Teils nach `ordner/<info.datei>` und prueft sie. Scheitert eins
        davon, ist die Datei weg; eine vorhandene gleichen Namens wird nie ueberschrieben
        (FileExistsError).
        """
        ziel = ordner / info.datei
        datei = ziel.open("xb")
        try:
            with datei:
                self._abrufen(info.url, info.max_bytes, PRUEFUNG, datei.write)
            arcdps_quellen.datei_pruefen(ziel, info, self._version)
        except BaseException:
            ziel.unlink(missing_ok=True)
            raise
        return ziel

    # ---------------------------------------------------------------- Abrufe

    def _text(self, url: str) -> str:
        """Kurzer Text (`.version`, `.md5sum`); nur ASCII, sonst ist die Antwort unbrauchbar."""
        roh = bytearray()
        self._abrufen(url, int(self.grenzen["text_kb"] * KB), QUELLE_FEHLT, roh.extend)
        try:
            return roh.decode("ascii")
        except UnicodeDecodeError as fehler:
            raise QuellFehler(QUELLE_FEHLT, "text") from fehler

    def _json(self, url: str):
        """JSON der GitHub-API; dieselbe Adresse wird `api_merken_s` lang nicht neu gefragt."""
        gemerkt = self._gemerkt.get(url)
        if gemerkt and self._uhr() - gemerkt[0] < self.grenzen["api_merken_s"]:
            return gemerkt[1]
        roh = bytearray()
        self._abrufen(url, int(self.grenzen["api_kb"] * KB), QUELLE_FEHLT, roh.extend)
        try:
            daten = json.loads(roh)
        except (ValueError, RecursionError) as fehler:
            raise QuellFehler(QUELLE_FEHLT, "json") from fehler
        self._gemerkt[url] = (self._uhr(), daten)
        return daten

    def _erlaubt(self, url: str | httpx.URL, basis: httpx.URL | None = None) -> httpx.URL:
        """Adresse pruefen, bevor sie gefragt wird: HTTPS (oder HTTP an diesem PC im Testmodus),
        Host in der Erlaubnisliste, keine Anmeldedaten. Geparst wird mit httpx selbst, damit
        Pruefung und Anfrage dieselbe Adresse sehen.
        """
        try:
            adresse = basis.join(url) if basis else httpx.URL(url)
        except (httpx.InvalidURL, TypeError) as fehler:
            raise QuellFehler(QUELLE_FEHLT, "adresse") from fehler
        lokal_http = adresse.scheme == "http" and adresse.host in LOKALE_NAMEN
        if adresse.scheme != "https" and not lokal_http:
            raise QuellFehler(QUELLE_FEHLT, "unsicher")
        if adresse.host not in self.kfg["erlaubte_hosts"] or adresse.userinfo:
            raise QuellFehler(QUELLE_FEHLT, "host")
        return adresse

    def _oeffnen(self, url: str, ende: float) -> httpx.Response:
        """Fragt an, folgt Weiterleitungen selbst; gibt die offene Antwort mit Status 200."""
        adresse = self._erlaubt(url)
        for _ in range(self.grenzen["weiterleitungen"] + 1):
            if self._uhr() > ende:
                raise QuellFehler(QUELLE_FEHLT, "zu_langsam")
            self.angefragt.append(str(adresse))
            anfrage = self._http.build_request("GET", adresse, headers=self._kopf)
            try:
                antwort = self._http.send(anfrage, stream=True, follow_redirects=False)
            except httpx.HTTPError as fehler:
                raise QuellFehler(QUELLE_FEHLT, "netz") from fehler
            if antwort.status_code in WEITERLEITUNG:
                weiter = antwort.headers.get("location")
                antwort.close()
                if not weiter:
                    raise QuellFehler(QUELLE_FEHLT, "weiterleitung_ohne_ziel")
                adresse = self._erlaubt(weiter, adresse)
                continue
            if antwort.status_code != 200:
                antwort.close()
                raise QuellFehler(QUELLE_FEHLT, f"status_{antwort.status_code}")
            return antwort
        raise QuellFehler(QUELLE_FEHLT, "zu_viele_weiterleitungen")

    def _abrufen(self, url: str, grenze: int, zu_gross: str, schreiben: Callable) -> None:
        """Holt eine Antwort stueckweise nach `schreiben`, hoechstens `grenze` Bytes. Die Frist
        `datei_s` gilt fuer den ganzen Abruf samt Weiterleitungen, auch bei tropfenweisem Senden.
        """
        ende = self._uhr() + self.grenzen["datei_s"]
        antwort = self._oeffnen(url, ende)
        try:
            laenge = antwort.headers.get("content-length")
            if laenge is not None and (not laenge.isdigit() or int(laenge) > grenze):
                raise QuellFehler(zu_gross, "content_length")
            gelesen = 0
            for stueck in antwort.iter_bytes():
                gelesen += len(stueck)
                if gelesen > grenze:
                    raise QuellFehler(zu_gross, "zu_gross")
                if self._uhr() > ende:
                    raise QuellFehler(QUELLE_FEHLT, "zu_langsam")
                schreiben(stueck)
        except httpx.HTTPError as fehler:
            raise QuellFehler(QUELLE_FEHLT, "netz") from fehler
        finally:
            antwort.close()

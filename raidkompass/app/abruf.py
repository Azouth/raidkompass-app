"""HTTP-Abruf fuer Wingman-Werte (ueber unseren Server) und Skill-Symbole. Die Logik-Module
`wingman` und `symbole` kennen kein httpx; sie bekommen einen `Abrufer` hineingereicht. `kopf`
gilt nur fuer einen Aufruf (GW2-API-Schluessel) und bleibt nirgends haengen.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

import httpx

from raidkompass.app.abruf_grenzen import holen
from raidkompass.app.server_verbindung import tls_kontext
from raidkompass.version import VERSION

KOPF = {"User-Agent": f"Raidkompass/{VERSION}"}


class Abrufer:
    """Holt Antworten ueber einen gemeinsamen httpx-Client (entsteht beim ersten Abruf)."""

    def __init__(
        self,
        http: httpx.Client | None = None,
        uhr: Callable[[], float] = time.monotonic,
        zusatz: Callable[[], dict[str, str]] | None = None,
    ):
        self._http = http
        self._uhr = uhr
        self._zusatz = zusatz
        self._sperre = threading.Lock()

    def __call__(
        self,
        url: str,
        grenze: int,
        frist_s: float,
        kopf: dict[str, str] | None = None,
        erlaubt: tuple[int, ...] = (200,),
    ) -> bytes:
        """Antwort mit Status aus `erlaubt`, hoechstens `grenze` Bytes in `frist_s` Sekunden. `kopf`
        ergaenzt die Kopfzeilen nur fuer diesen Aufruf (`holen`).
        """
        with self._sperre:  # mehrere Hintergrund-Abrufe teilen sich einen Client
            if self._http is None:
                self._http = httpx.Client(verify=tls_kontext())
        alle = {**KOPF, **(self._zusatz() if self._zusatz else {}), **(kopf or {})}
        return holen(self._http, url, grenze, frist_s, alle, self._uhr, erlaubt)

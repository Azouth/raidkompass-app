"""Begrenzter HTTP-Abruf fremder Antworten fuer App und Server: nur Status 200 (oder ausdruecklich
erlaubte), keine Weiterleitungen, Groessengrenze beim Lesen, Frist fuer den ganzen Abruf.
Gepackte Antworten werden abgelehnt (`Accept-Encoding: identity`), sonst entpackt httpx vor der
Grenze zu viele MB.
"""

from __future__ import annotations

import time
from collections.abc import Callable

import httpx

from raidkompass.abruf_fehler import AbrufFehler


def holen(
    http: httpx.Client,
    url: str,
    grenze: int,
    frist_s: float,
    kopf: dict[str, str],
    uhr: Callable[[], float] = time.monotonic,
    erlaubt: tuple[int, ...] = (200,),
) -> bytes:
    """Antwort mit Status aus `erlaubt`, hoechstens `grenze` Bytes in `frist_s` Sekunden. Fehler:
    `AbrufFehler` mit `status_<n>`, `zu_gross`, `zu_langsam`, `format` (gepackt) oder `netz`.
    """
    ende = uhr() + frist_s
    try:
        with http.stream(
            "GET",
            url,
            headers={**kopf, "Accept-Encoding": "identity"},
            follow_redirects=False,
            timeout=httpx.Timeout(frist_s),
        ) as antwort:
            if antwort.status_code not in erlaubt:
                raise AbrufFehler(f"status_{antwort.status_code}")
            if antwort.headers.get("content-encoding", "identity").lower() != "identity":
                raise AbrufFehler("format")
            laenge = antwort.headers.get("content-length")
            if laenge is not None and (not laenge.isdigit() or int(laenge) > grenze):
                raise AbrufFehler("zu_gross")
            roh = bytearray()
            for stueck in antwort.iter_raw():
                roh += stueck
                if len(roh) > grenze:
                    raise AbrufFehler("zu_gross")
                if uhr() > ende:
                    raise AbrufFehler("zu_langsam")
            return bytes(roh)
    except httpx.TimeoutException as fehler:
        raise AbrufFehler("zu_langsam") from fehler
    except httpx.HTTPError as fehler:
        raise AbrufFehler("netz") from fehler

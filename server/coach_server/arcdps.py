"""Holt die neueste arcdps-Version vom Hersteller (deltaconnected).

Die Datei `d3d11.dll.version` enthaelt eine Zeile wie `1.2026.1115.1802`. Jeder Fehler (kein
Netz, falsches Format) ergibt None ("unbekannt"), nie eine Ausnahme; der Einrichtungs-Check zeigt
dann grau statt rot.
"""

from __future__ import annotations

import re

import httpx

MAX_BYTE = 1024  # die Versionsdatei hat eine Zeile; alles Groessere ist nicht sie
VERSION_MUSTER = re.compile(r"1\.[0-9]{4}\.[0-9]{4}\.[0-9]{4}")


def version_holen(url: str, timeout_s: float = 5, http: httpx.Client | None = None) -> str | None:
    """Liest die Versionszeile; None, wenn sie fehlt oder nicht wie eine arcdps-Version aussieht."""
    try:
        if http is not None:
            antwort = http.get(url, timeout=timeout_s)
        else:
            with httpx.Client(timeout=timeout_s, follow_redirects=False) as client:
                antwort = client.get(url)
        if antwort.status_code != 200 or len(antwort.content) > MAX_BYTE:
            return None
        zeile = antwort.text.strip().splitlines()[0].strip() if antwort.text.strip() else ""
    except (httpx.HTTPError, ValueError):
        return None
    return zeile if VERSION_MUSTER.fullmatch(zeile) else None

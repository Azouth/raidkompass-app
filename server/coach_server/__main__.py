"""Startet den Server: `python -m coach_server` (lokal an 127.0.0.1, im Docker-Image an 0.0.0.0).
Genau ein Worker, weil der Zustand der Verbindungen im Speicher liegt. Kein Zugriffsprotokoll,
und jede Logzeile laeuft durch den Adressfilter (`protokoll.py`), damit keine IP-Adressen auf der
Platte landen. `.env` (oder `ENV_DATEI`) wird gelesen, echte Umgebungsvariablen haben Vorrang.
"""

from __future__ import annotations

import os

import uvicorn

from coach_server.konfig import KonfigFehler, konfig_laden, umgebung_aus_datei
from coach_server.main import app_bauen
from coach_server.protokoll import log_konfig


def main() -> int:
    """Liest die Konfiguration, prueft sie und startet uvicorn; Exit 2 bei Konfigurationsfehler."""
    umgebung = {**umgebung_aus_datei(os.environ.get("ENV_DATEI", ".env")), **os.environ}
    try:
        konfig = konfig_laden(umgebung)
    except KonfigFehler as fehler:
        print(f"Konfigurationsfehler: {fehler}")
        return 2
    betrieb = konfig.betrieb
    uvicorn.run(
        app_bauen(konfig),
        host=konfig.host,
        port=konfig.port,
        workers=1,
        proxy_headers=True,
        forwarded_allow_ips=umgebung.get("FORWARDED_ALLOW_IPS", "127.0.0.1"),
        access_log=False,
        log_config=log_konfig(),
        server_header=False,
        ws_max_size=betrieb["grenzen"]["nachricht_kb"] * 1024,
        ws_ping_interval=betrieb["herzschlag_s"],
        ws_ping_timeout=betrieb["herzschlag_s"],
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

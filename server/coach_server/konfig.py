"""Konfiguration des Servers: `.env` (Geheimnisse, Adressen, Modus) und `betrieb.json` (Fristen).

`LOGIN_MODUS=test` hat ein Formular ohne Passwort und startet nur gegen localhost. `aus` gilt,
solange die Discord-Werte fehlen. Mit `discord` sind `DATENBANK_SCHLUESSEL` (SQLCipher) und
`SICHERUNG_EMPFAENGER` (age) Pflicht: Daten liegen nur verschluesselt auf der Platte.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from coach_server.bot import BotKonfig, bot_konfig
from coach_server.datenbank import Heimatgilde
from coach_server.verschluesselung import SchluesselFehler, empfaenger_pruefen, schluessel_pruefen
from coach_server.wingman_spiegel import quelle_lesen

BETRIEB_PFAD = Path(__file__).with_name("betrieb.json")
LOKALE_NAMEN = {"localhost", "127.0.0.1", "::1"}
LOGIN_MODI = ("test", "discord", "aus")


class KonfigFehler(ValueError):
    """Die Konfiguration ist unvollstaendig oder gefaehrlich."""


@dataclass(frozen=True)
class DiscordKonfig:
    """Zugangsdaten der Discord-App (nur auf dem Server, nie im Client)."""

    client_id: str
    client_secret: str = field(repr=False)  # nie in Protokolle oder Fehlerbilder
    guild_id: str
    rolle_id: str | None = None
    api_basis: str = "https://discord.com/api/v10"
    authorize_url: str = "https://discord.com/oauth2/authorize"


@dataclass(frozen=True)
class Konfig:
    """Alle Werte, die der Server beim Start braucht."""

    login_modus: str
    oeffentliche_url: str
    datenbank: Path
    min_version: str
    admin_discord_ids: frozenset[str]
    discord: DiscordKonfig | None
    betrieb: dict
    host: str = "127.0.0.1"
    port: int = 8080
    bot: BotKonfig | None = None
    wingman_quelle: str | None = None  # None: Wingman aus (`wingman_spiegel.quelle_lesen`)
    # Geheimer Schluessel der Loeschliste (`loeschliste.py`); None nur ausserhalb von discord.
    loeschliste_schluessel: str | None = field(default=None, repr=False)
    # Die Gilde vor Schema 12 (DISCORD_GUILD_ID, Name aus betrieb.json).
    heimat: Heimatgilde = field(default_factory=lambda: Heimatgilde("0", "Gilde"))
    # SQLCipher-Schluessel der Datenbank und age-Empfaenger der Sicherungen; None nur lokal.
    datenbank_schluessel: str | None = field(default=None, repr=False)
    sicherung_empfaenger: str | None = None


def ist_lokale_url(url: str) -> bool:
    """True, wenn die Adresse auf den eigenen Rechner zeigt."""
    return (urlparse(url).hostname or "") in LOKALE_NAMEN


def umgebung_aus_datei(pfad: str | Path) -> dict[str, str]:
    """Liest eine `.env` (`SCHLUESSEL=wert`, `#` Kommentar); fehlt sie, ist das Ergebnis leer."""
    werte: dict[str, str] = {}
    datei = Path(pfad)
    if not datei.is_file():
        return werte
    for zeile in datei.read_text(encoding="utf-8").splitlines():
        zeile = zeile.strip()
        if not zeile or zeile.startswith("#") or "=" not in zeile:
            continue
        schluessel, _, wert = zeile.partition("=")
        werte[schluessel.strip()] = wert.strip().strip('"').strip("'")
    return werte


def betrieb_laden(pfad: str | Path = BETRIEB_PFAD) -> dict:
    """Liest `betrieb.json` (Fristen und Grenzen)."""
    return json.loads(Path(pfad).read_text(encoding="utf-8"))


def konfig_laden(umgebung: Mapping[str, str] | None = None, betrieb: dict | None = None) -> Konfig:
    """Baut die Konfiguration aus Umgebung und `betrieb.json` und prueft sie. `betrieb` ersetzt die
    Datei (Tests), `BETRIEB_DATEI` zeigt auf eine andere.
    """
    env = os.environ if umgebung is None else umgebung
    modus = env.get("LOGIN_MODUS", "test")
    if modus not in LOGIN_MODI:
        raise KonfigFehler(f"LOGIN_MODUS muss test, discord oder aus sein, nicht {modus!r}")
    url = env.get("OEFFENTLICHE_URL", "http://127.0.0.1:8080").rstrip("/")
    if modus == "test" and not ist_lokale_url(url):
        raise KonfigFehler("LOGIN_MODUS=test startet nur mit OEFFENTLICHE_URL auf localhost")
    if "*" in env.get("FORWARDED_ALLOW_IPS", ""):
        # Mit "*" glaubte der Server jedem Absender die Client-Adresse: die Mengengrenzen waeren
        # mit einer gefaelschten Kopfzeile auszuhebeln.
        raise KonfigFehler("FORWARDED_ALLOW_IPS darf kein * enthalten")
    host_offen = env.get("HOST", "127.0.0.1") not in LOKALE_NAMEN
    if modus == "test" and host_offen:
        # Das Testformular hat kein Passwort; im Netz erreichbar waere es ein offenes Tor.
        raise KonfigFehler("LOGIN_MODUS=test startet nur mit HOST=127.0.0.1")
    discord = None
    if modus == "discord":
        fehlend = [
            n
            for n in ("DISCORD_CLIENT_ID", "DISCORD_CLIENT_SECRET", "DISCORD_GUILD_ID")
            if not env.get(n)
        ]
        if fehlend:
            raise KonfigFehler(f"LOGIN_MODUS=discord braucht {', '.join(fehlend)}")
        if not url.startswith("https://") and not ist_lokale_url(url):
            raise KonfigFehler("OEFFENTLICHE_URL muss mit https:// beginnen")
        discord = DiscordKonfig(
            client_id=env["DISCORD_CLIENT_ID"],
            client_secret=env["DISCORD_CLIENT_SECRET"],
            guild_id=env["DISCORD_GUILD_ID"],
            rolle_id=env.get("DISCORD_ROLLE_ID") or None,
        )
    admins = frozenset(i.strip() for i in env.get("ADMIN_DISCORD_IDS", "").split(",") if i.strip())
    betrieb = (
        betrieb if betrieb is not None else betrieb_laden(env.get("BETRIEB_DATEI", BETRIEB_PFAD))
    )
    try:
        wingman_quelle = quelle_lesen(env, modus)
    except ValueError as fehler:
        raise KonfigFehler(str(fehler)) from fehler
    loeschschluessel = env.get("LOESCHLISTE_SCHLUESSEL") or None
    if modus == "discord" and len(loeschschluessel or "") < 32:
        # Ohne eigenen Schluessel laege er neben der Datenbank.
        raise KonfigFehler("LOGIN_MODUS=discord braucht LOESCHLISTE_SCHLUESSEL (ab 32 Zeichen)")
    try:
        db_schluessel = schluessel_pruefen(env.get("DATENBANK_SCHLUESSEL") or None)
        empfaenger = empfaenger_pruefen(env.get("SICHERUNG_EMPFAENGER") or None)
    except SchluesselFehler as fehler:
        raise KonfigFehler(str(fehler)) from fehler
    if modus == "discord" and (db_schluessel is None or empfaenger is None):
        raise KonfigFehler(
            "LOGIN_MODUS=discord braucht DATENBANK_SCHLUESSEL und SICHERUNG_EMPFAENGER"
        )
    try:
        port = int(env.get("PORT", "8080"))
    except ValueError as fehler:
        raise KonfigFehler("PORT muss eine Zahl sein") from fehler
    return Konfig(
        login_modus=modus,
        oeffentliche_url=url,
        datenbank=Path(env.get("DATENBANK", "daten/coach.db")),
        min_version=env.get("MIN_VERSION", "0.0.0"),
        admin_discord_ids=admins,
        discord=discord,
        betrieb=betrieb,
        host=env.get("HOST", "127.0.0.1"),
        port=port,
        bot=bot_konfig(env.get("DISCORD_BOT_TOKEN"), env.get("DISCORD_LEITSTAND_KANAL")),
        wingman_quelle=wingman_quelle,
        loeschliste_schluessel=loeschschluessel,
        heimat=heimat_lesen(env, admins, betrieb),
        datenbank_schluessel=db_schluessel,
        sicherung_empfaenger=empfaenger,
    )


def heimat_lesen(env: Mapping[str, str], admins: frozenset[str], betrieb: dict) -> Heimatgilde:
    """Heimatgilde aus `DISCORD_GUILD_ID` (lokal Platzhalter "0"). Verwalter ist
    `HEIMAT_VERWALTER_DISCORD_ID`, sonst der einzige Betreiber; bei mehreren ohne Angabe keiner.
    """
    verwalter = env.get("HEIMAT_VERWALTER_DISCORD_ID") or None
    if verwalter is None and len(admins) == 1:
        verwalter = next(iter(admins))
    return Heimatgilde(
        env.get("DISCORD_GUILD_ID") or "0",
        betrieb.get("gilden", {}).get("heimat_name", "Gilde"),
        verwalter,
    )

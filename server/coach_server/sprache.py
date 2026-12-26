"""Sprache des Servers: welche Sprache eine Anfrage bekommt, Texte, Rechtstexte.

Browser-Seiten: `?sprache=`, gemerkte Sprache, `Accept-Language`, `sprachen.browser_andere`,
sonst Deutsch; nur was `betrieb.json` anbietet. Discord: Posts in der Sprache der Gilde,
Antworten in der des Klickenden. Fehlt ein Text, gilt der deutsche; ein Rechtstext gilt nur ganz.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from functools import cache
from pathlib import Path

from starlette.requests import HTTPConnection

from raidkompass import uebersetzung
from raidkompass.pfade import PAKET

STANDARD = "de"
TEXTE = Path(__file__).with_name("texte")
# Pfade in `uebersetzung.json` gelten ab dem Paket raidkompass im Repo; im Server-Paket liegt
# coach_server aber neben raidkompass, nicht unter server/ (`aufspielen.py`).
EIGENER_ORDNER = "../server/coach_server/"
PLATZHALTER = re.compile(r"\{(\w+)\}")
# Accept-Language: nur der Anfang zaehlt; mehr liest kein Browser aus, und Unsinn bleibt billig.
KOPF_MAX = 200
EINTRAEGE_MAX = 12
SPRACHCODE = re.compile(r"[a-z]{2,3}")
GEWICHT = re.compile(r"q=([01](?:\.\d{0,3})?)")


def angeboten(betrieb: dict) -> tuple[str, ...]:
    """Sprachen, die Seiten, Discord und Gildeneinstellung zeigen duerfen; Deutsch immer."""
    liste = betrieb.get("sprachen", {}).get("angeboten", [])
    return (STANDARD, *(s for s in liste if s != STANDARD))


def vorhanden(betrieb: dict) -> tuple[str, ...]:
    """Sprachen mit Texten; nur sie stehen in einem Nachweis (auch noch nicht angebotene)."""
    liste = betrieb.get("sprachen", {}).get("vorhanden", [])
    return (STANDARD, *(s for s in liste if s != STANDARD))


def accept_language(kopf: str) -> list[str]:
    """Hauptsprachen aus `Accept-Language`, beste zuerst ("en-US,de;q=0.5" -> ["en", "de"])."""
    gefunden = []
    for platz, eintrag in enumerate(kopf[:KOPF_MAX].split(",")[:EINTRAEGE_MAX]):
        name, _, rest = eintrag.partition(";")
        gewicht = GEWICHT.fullmatch(rest.strip().replace(" ", "")) if rest else None
        if rest and gewicht is None:
            continue
        wert = float(gewicht[1]) if gewicht else 1.0
        code = name.strip().split("-")[0].lower()
        if wert > 0 and SPRACHCODE.fullmatch(code):
            gefunden.append((-wert, platz, code))
    return [code for _, _, code in sorted(gefunden)]


def der_anfrage(anfrage: HTTPConnection, betrieb: dict, gemerkt: str | None = None) -> str:
    """Sprache einer Browser-Seite: `?sprache=`, gemerkte, `Accept-Language`; nur angebotene. Nennt
    der Browser nur andere Sprachen (z. B. Franzoesisch), gilt `sprachen.browser_andere`; nennt
    er keine, Deutsch.
    """
    erlaubt = angeboten(betrieb)
    vom_browser = accept_language(anfrage.headers.get("accept-language", ""))
    andere = betrieb.get("sprachen", {}).get("browser_andere") if vom_browser else None
    for code in (anfrage.query_params.get("sprache"), gemerkt, *vom_browser, andere):
        if code in erlaubt:
            return code
    return STANDARD


def der_gilde(gespeichert: str | None, betrieb: dict) -> str:
    """Sprache einer Gilde fuer Discord: die gespeicherte, wenn sie angeboten ist, sonst Deutsch
    (vor dem Freischalten postet jede Gilde deutsch, auch mit `gilden.sprache` en)."""
    return gespeichert if gespeichert in angeboten(betrieb) else STANDARD


def des_klicks(daten: dict, betrieb: dict, gilde: str = STANDARD) -> str:
    """Sprache einer Antwort nur fuer den Klickenden: seine Discord-Sprache (`locale`, z. B. "de"
    oder "en-US"), sonst `sprachen.discord_klick`, sonst `gilde`; nur angebotene."""
    erlaubt = angeboten(betrieb)
    locale = daten.get("locale")
    code = locale.split("-")[0].lower() if isinstance(locale, str) else None
    for wahl in (code, betrieb.get("sprachen", {}).get("discord_klick"), gilde):
        if wahl in erlaubt:
            return wahl
    return STANDARD


def nachweis(anfrage: HTTPConnection, betrieb: dict) -> str:
    """Sprache fuer den Nachweis einer Zustimmung aus der App: `?sprache=` (die Sprache des
    gezeigten Texts), wenn es sie gibt, sonst Deutsch (alte Apps schicken nichts)."""
    code = anfrage.query_params.get("sprache")
    return code if code in vorhanden(betrieb) else STANDARD


@cache
def _baum(sprache: str) -> dict:
    """Textbaum `texte/<sprache>.json`; fehlt die Datei, ist er leer (Rueckfall auf Deutsch)."""
    if not SPRACHCODE.fullmatch(sprache):  # nur Sprachcodes, nie ein Pfad
        return {}
    try:
        return json.loads((TEXTE / f"{sprache}.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def _suchen(baum: dict, schluessel: str):
    wert = baum
    for teil in schluessel.split("."):
        if not isinstance(wert, dict) or teil not in wert:
            return None
        wert = wert[teil]
    return wert


def t(sprache: str, schluessel: str, **werte) -> str:
    """Text `schluessel` ("bereich.name") in `sprache`, sonst Deutsch, sonst der Schluessel;
    `{name}` wird durch `werte[name]` ersetzt (unbekannte bleiben stehen). Nicht escaped."""
    text = _suchen(_baum(sprache), schluessel)
    if not isinstance(text, str):
        text = _suchen(_baum(STANDARD), schluessel)
    if not isinstance(text, str):
        return schluessel
    return PLATZHALTER.sub(lambda m: str(werte.get(m[1], m[0])), text)


def bereich(sprache: str, schluessel: str) -> dict:
    """Ein Teilbaum ("datum.zonen") als dict: die Texte der Sprache ueber den deutschen."""
    de = _suchen(_baum(STANDARD), schluessel)
    eigen = _suchen(_baum(sprache), schluessel)
    return {
        **(de if isinstance(de, dict) else {}),
        **(eigen if isinstance(eigen, dict) else {}),
    }


# Bausteine von `datum.kurz_muster` (z. B. "WT TT.MM."): Wochentag, Tag mit und ohne Null, Monat als
# Zahl und als kurzer Name. So bleibt die Reihenfolge Sache der Textdatei.
KURZ_TEILE = re.compile(r"\b(WT|TT|T|MM|MON)\b")


def datum_kurz(zeit: datetime, sprache: str, mit_zone: bool = True) -> str:
    """Datum und Uhrzeit fuer Bilder: "Sa 19.12. · 20:00 MEZ" oder "Sat 19 Dec · 20:00 CET"; die
    Zone mit dem Kuerzel aus `datum.zonen`, sonst wie Python sie nennt."""
    teile = {
        "WT": t(sprache, f"datum.wochentage_kurz.{zeit.weekday()}"),
        "TT": f"{zeit:%d}",
        "T": str(zeit.day),
        "MM": f"{zeit:%m}",
        "MON": t(sprache, f"datum.monate_kurz.{zeit:%m}"),
    }
    datum_text = KURZ_TEILE.sub(lambda m: teile[m[1]], t(sprache, "datum.kurz_muster"))
    text = f"{datum_text} · {zeit:%H:%M}"
    if not mit_zone:
        return text
    name = zeit.tzname() or ""
    return f"{text} {bereich(sprache, 'datum.zonen').get(name, name)}"


def link(adresse: str, sprache: str) -> str:
    """Adresse einer Server-Seite fuer einen Link im Discord: mit `?sprache=` ausser Deutsch."""
    return adresse if sprache == STANDARD else f"{adresse}?sprache={sprache}"


def datum(iso: str, sprache: str) -> str:
    """Datum wie "2026-12-18" in `sprache` ("18. Dezember 2026"); anderer Text bleibt. Die App
    formatiert es mit `Intl` genauso.
    """
    try:
        tag = date.fromisoformat(iso.strip())
    except ValueError:
        return iso
    monat = t(sprache, f"datum.monate.{tag:%m}")
    return t(sprache, "datum.format", tag=str(tag.day), monat=monat, jahr=str(tag.year))


def _datei(pfad: str) -> Path:
    """Datei einer Quelle aus `uebersetzung.json`, im Repo wie im Server-Paket."""
    if pfad.startswith(EIGENER_ORDNER):
        return Path(__file__).parent / pfad.removeprefix(EIGENER_ORDNER)
    return PAKET / pfad


@cache
def _json(pfad: Path) -> dict:
    return json.loads(pfad.read_text(encoding="utf-8"))


def rechtstext(name: str, sprache: str) -> tuple[dict, str]:
    """Rechtstext `name` und die Sprache, in der er gilt: die gewollte, wenn sie zum deutschen Text
    passt (`_quelle.pruefsumme`), sonst ganz deutsch.
    """
    quelle = uebersetzung.einstellungen()["quellen"][name]
    de = _json(_datei(quelle["de"]))
    if sprache == STANDARD or sprache not in quelle:
        return de, STANDARD
    try:
        fassung = _json(_datei(quelle[sprache]))
    except (OSError, ValueError):
        return de, STANDARD
    if fassung.get("_quelle", {}).get("pruefsumme") != uebersetzung.recht_pruefsumme(de, quelle):
        return de, STANDARD
    deutsch_bleibt = {k: de[k] for k in quelle.get("weglassen", ()) if k in de}
    return {**deutsch_bleibt, **fassung}, sprache

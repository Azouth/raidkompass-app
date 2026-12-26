"""Zuschnitt der Seitendaten fuer die Spiegelansicht. Was ein Mitglied an den Admin schickt,
entsteht als NEUES Objekt nur aus erlaubten Feldern (Erlaubnisliste). Datenseiten: nur Felder aus
`konfig/spiegel_schema.json`, Konten leer, fremde Namen "Mitspieler N", Werte von Mitspielern
entfernt. Andere Seiten: nur feste Felder, nie Pfade oder Discord-Daten; manche nur die
Seiten-id.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from raidkompass import sprache
from raidkompass.app.api_admin import ROLLEN as VERGEBBARE_ROLLEN
from raidkompass.app.api_system import ERLAUBT
from raidkompass.app.spiegel_namen import (
    ersetzen,
    fremde_werte_leeren,
    namen_muster,
    namen_sammeln,
)
from raidkompass.kampf import MODI
from raidkompass.konfig import konfig_datei

DATEN_SEITEN = ("start", "kaempfe", "kampf", "verlauf", "abend")
KONTO_STATUS = ("frei", "wartet", "gesperrt")
# Kontorollen: die vergebbaren und Admin (den gibt nur der Server).
ROLLEN = (*VERGEBBARE_ROLLEN, "admin")
SCHALTER = ("animationen_reduzieren", "assistent_fertig", "tipps_schaden")
CODE = re.compile(r"[a-z0-9_]{1,40}")
KENNUNG = re.compile(r"[a-z0-9_-]{1,40}")
SLUG = re.compile(r"[a-z0-9-]{1,40}")
# Sicherheitsgurt: Pfade (Laufwerk, Benutzerordner) und Discord-IDs (17 bis 20 Ziffern).
# Laufwerk mit Rueck- oder Vorwaertsstrich ("C:\\", "C:/"); "https://" ist kein Laufwerk.
PFAD = re.compile(r":\\|(?<![a-z])[a-z]:/|\\users|/home/|/users/", re.IGNORECASE)
DISCORD_ID = re.compile(r"(?<!\d)\d{17,20}(?!\d)")
SCHRITTE_MAX = 20
STUFEN = ("gruen", "gelb", "rot", "grau")  # Ampel des Einrichtungs-Checks (`einrichtung.py`)


@dataclass(frozen=True)
class Kontext:
    """Was Python selbst zum Zuschnitt beitraegt (nie aus JavaScript)."""

    eigene_konten: frozenset[str] = frozenset()
    einrichtung: tuple[dict, ...] = ()  # Punkte des Einrichtungs-Checks
    guides: frozenset[str] = field(default_factory=frozenset)
    verbunden: bool | None = None


@dataclass
class Zuschnitt:
    """Ergebnis: neue Daten und die echten Namen und Konten, die nie hinausgehen duerfen."""

    daten: dict
    geheim: set[str] = field(default_factory=set)


def zuschneiden(seite: str, daten: object, kontext: Kontext) -> Zuschnitt | None:
    """Neues Objekt mit den erlaubten Feldern der Seite `seite`, oder None."""
    cfg = konfig_datei("app.json")["hilfe"]
    if seite not in cfg["spiegel_seiten"]:
        return None
    if seite in cfg["spiegel_nur_ort"]:
        return Zuschnitt({})
    if seite in DATEN_SEITEN:
        return _mit_namen(seite, daten, kontext, cfg)
    bauen = {
        "einstellungen": _einstellungen,
        "einfuehrung": _einfuehrung,
        "konto": _konto,
        "guides": _guide,
    }.get(seite)
    neu = bauen(daten, kontext) if bauen and isinstance(daten, dict) else None
    return Zuschnitt(neu) if neu is not None else None


def gurt_trifft(daten: object, geheim: set[str]) -> bool:
    """Steckt im fertigen Objekt ein Pfad, eine Discord-ID oder ein echter Name/Konto?"""
    muster = namen_muster(geheim)
    for wert in _blaetter(daten):
        # Auch als Kommazahl: JSON macht aus einer ID schnell 1.2e17.
        if isinstance(wert, int | float) and not isinstance(wert, bool) and abs(wert) >= 1e16:
            return True
        if not isinstance(wert, str):
            continue
        if PFAD.search(wert) or DISCORD_ID.search(wert) or (muster and muster.search(wert)):
            return True
    return False


# ------------------------------------------------------------------ Seiten mit Daten


def _mit_namen(seite: str, daten: object, kontext: Kontext, cfg: dict) -> Zuschnitt | None:
    """Daten nach Schema, Konten leer, fremde Namen ersetzt."""
    if not isinstance(daten, dict):
        return None
    schema = konfig_datei("spiegel_schema.json")
    neu = _nach_schema(daten, schema["seiten"][seite], schema["teile"])
    if not isinstance(neu, dict):
        return None
    entfernen = set(cfg["entfernen"])
    namen: dict[str, str] = {}
    geheim: set[str] = set()
    vorlage = sprache.t("hilfe.mitspieler")
    namen_sammeln(daten, entfernen, kontext.eigene_konten, namen, geheim, vorlage)
    muster = namen_muster(set(namen))
    ersetzt = ersetzen(neu, entfernen, namen, muster)
    fremde_werte_leeren(ersetzt, set(namen.values()), entfernen, cfg["fremd"])
    return Zuschnitt(ersetzt, geheim | set(namen))


def _nach_schema(wert: object, muster: object, teile: dict) -> object:
    """Kopie von `wert` mit genau den Feldern aus `muster`; falscher Typ wird None."""
    if isinstance(muster, str) and muster.startswith("@"):
        return _nach_schema(wert, teile[muster[1:]], teile)
    if wert is None:
        return None
    if isinstance(muster, str):
        ist_zahl = isinstance(wert, (int, float)) and not isinstance(wert, bool)
        passt = {
            "text": isinstance(wert, str),
            "zahl": ist_zahl,
            "bool": isinstance(wert, bool),
            "wert": isinstance(wert, (str, bool)) or ist_zahl,
            "leer": False,
        }[muster]
        return wert if passt else None
    if isinstance(wert, dict) and set(wert) == {"fehler"} and isinstance(wert["fehler"], str):
        return {"fehler": wert["fehler"]}  # Fehler einer Api-Methode steht anstelle der Daten
    if isinstance(muster, list):
        return [_nach_schema(w, muster[0], teile) for w in wert] if isinstance(wert, list) else None
    if not isinstance(wert, dict):
        return None
    neu = {}
    for schluessel, eintrag in wert.items():
        form = muster.get(schluessel)
        if form is None and "*" in muster and str(schluessel).isdigit():
            form = muster["*"]
        if form is not None:
            neu[schluessel] = _nach_schema(eintrag, form, teile)
    return neu


def _blaetter(wert: object) -> Iterator[object]:
    """Alle Werte und Schluessel eines JSON-Objekts."""
    if isinstance(wert, dict):
        for k, w in wert.items():
            yield k
            yield from _blaetter(w)
    elif isinstance(wert, list):
        for w in wert:
            yield from _blaetter(w)
    else:
        yield wert


# ------------------------------------------------------------------ Seiten mit festen Feldern


def _bool(wert: object) -> bool | None:
    return wert if isinstance(wert, bool) else None


def _zahl(wert: object, hoechst: int = 10**9) -> int | None:
    ganz = isinstance(wert, int) and not isinstance(wert, bool)
    return wert if ganz and 0 <= wert <= hoechst else None


def _aus(wert: object, erlaubt: tuple[str, ...]) -> str | None:
    return wert if isinstance(wert, str) and wert in erlaubt else None


def _code(wert: object, muster: re.Pattern = CODE) -> str | None:
    return wert if isinstance(wert, str) and muster.fullmatch(wert) else None


def _fehler(wert: object) -> dict | None:
    """`{fehler: code}` einer Api-Antwort, sonst None."""
    if isinstance(wert, dict) and "fehler" in wert:
        return {"fehler": _code(wert["fehler"]) or "unbekannt"}
    return None


def _punkte(kontext: Kontext) -> list[dict]:
    """Punkte des Einrichtungs-Checks als {id, zustand, bereich}: feste Codes, nie Werte."""
    punkte = []
    for p in kontext.einrichtung:
        if isinstance(p, dict) and _code(p.get("code")) and p.get("stufe") in STUFEN:
            punkte.append(
                {"id": p["code"], "zustand": p["stufe"], "bereich": _code(p.get("bereich"))}
            )
    return punkte


def _einstellungen(daten: dict, kontext: Kontext) -> dict | None:
    """Schalter, alte Logs, Log-Ordner als {gesetzt, gefunden, anzahl_logs}, Einrichtungspunkte."""
    d = daten.get("d")
    if not isinstance(d, dict):
        return None
    if fehler := _fehler(d):
        return fehler
    ordner = d.get("log_ordner") if isinstance(d.get("log_ordner"), dict) else {}
    alte = d.get("alte_logs")
    return {
        "schalter": {k: _bool(d.get(k)) for k in SCHALTER},
        "alte_logs": alte if isinstance(alte, str) and ERLAUBT["alte_logs"](alte) else None,
        "ordner": [
            {
                "art": "logs",
                "gesetzt": _bool(ordner.get("gewaehlt")),
                "gefunden": _bool(ordner.get("gefunden")),
                "anzahl_logs": _zahl(ordner.get("anzahl")),
            }
        ],
        "arcdps": _punkte(kontext),
    }


def _einfuehrung(daten: dict, kontext: Kontext) -> dict | None:
    """Schritt und Zahl der Schritte; die Punkte der Pruefung ergaenzt Python."""
    schritt, von = _zahl(daten.get("schritt"), SCHRITTE_MAX), _zahl(daten.get("von"), SCHRITTE_MAX)
    if not schritt or not von or schritt > von:
        return None
    return {"schritt": schritt, "von": von, "punkte": _punkte(kontext)}


def _konto(daten: dict, kontext: Kontext) -> dict | None:
    """Status, Verbindung, Rolle; nie Freigaben, Discord-Name, Geraet oder Zeitleiste."""
    detail = daten.get("detail")
    if not isinstance(detail, dict):
        return None
    if fehler := _fehler(detail):
        return fehler
    return {
        "status": _aus(detail.get("status"), KONTO_STATUS),
        "verbindung": kontext.verbunden,
        "rolle": _aus(detail.get("rolle"), ROLLEN),
    }


def _guide(daten: dict, kontext: Kontext) -> dict | None:
    """{slug, rolle, schritt, modus}; ein Slug ausserhalb der eingebauten Guides verwirft alles."""
    slug = daten.get("slug")
    if slug is not None and (_code(slug, SLUG) is None or slug not in kontext.guides):
        return None
    schritt = daten.get("schritt")
    return {
        "slug": slug,
        "rolle": _code(daten.get("rolle")),
        "schritt": _zahl(schritt, 999) if isinstance(schritt, int) else _code(schritt, KENNUNG),
        "modus": _aus(daten.get("modus"), MODI),
    }

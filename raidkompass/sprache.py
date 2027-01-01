"""Sprache der App: waehlen, Texte laden, Uebersetzungen anwenden. Bis `bestimmen` gelaufen ist,
gilt Deutsch. Reihenfolge (`waehlen`): `RAIDKOMPASS_SPRACHE` (nur Tests), Einstellung `sprache`,
Windows-Sprache, Deutsch; angeboten ist, was `konfig/app.json` `sprachen` nennt. Fehlende Texte
fallen auf Deutsch zurueck, ein Rechtstext gilt nur ganz. Nur Standardbibliothek.
"""

from __future__ import annotations

import ctypes
import functools
import json
import locale
import os
import re
from collections.abc import Callable, Mapping
from pathlib import Path
from urllib.parse import urlencode

from raidkompass import uebersetzung
from raidkompass.konfig import konfig_datei
from raidkompass.pfade import PAKET

STANDARD = "de"
UMGEBUNG = "RAIDKOMPASS_SPRACHE"
TEXTE = PAKET / "app" / "web" / "texte"
PLATZHALTER = re.compile(r"\{(\w+)\}")

_aktuell = STANDARD
# Sprache, deren Texte beim letzten `bestimmen` fehlten oder kaputt waren (dann gilt Deutsch).
_fehlt: str | None = None
# Zuletzt gemischter Baum: (Baum der Sprache, deutscher Baum, Ergebnis), siehe `texte`.
_gemischt: tuple[dict, dict, dict] | None = None


def _sprachen() -> dict:
    return konfig_datei("app.json")["sprachen"]


def vorhanden() -> list[str]:
    """Sprachen mit Textdateien (`app.json` `sprachen.vorhanden`), Deutsch zuerst."""
    return list(_sprachen()["vorhanden"])


def angeboten() -> list[str]:
    """Sprachen, die Spieler waehlen koennen; die Auswahl erscheint erst ab zwei."""
    da = vorhanden()
    return [s for s in _sprachen()["angeboten"] if s in da] or [STANDARD]


def namen() -> dict[str, str]:
    """Name jeder Sprache in ihr selbst ("Deutsch", "English"), fuer die Auswahl."""
    return dict(_sprachen()["namen"])


def windows() -> str | None:
    """Anzeigesprache von Windows als Code ("de", "en"), None ausserhalb von Windows oder
    unbekannt."""
    try:
        kennung = ctypes.windll.kernel32.GetUserDefaultUILanguage()
    except (AttributeError, OSError):
        return None
    # Unbekannte Unterart (z. B. Deutsch in Liechtenstein): die Hauptsprache mit Standard-Unterart.
    name = locale.windows_locale.get(kennung) or locale.windows_locale.get(
        0x400 | (kennung & 0x3FF)
    )
    return name.split("_")[0] if name else None


def waehlen(
    eingestellt: object,
    umgebung: Mapping[str, str] | None = None,
    windows_sprache: Callable[[], str | None] | None = None,
) -> str:
    """Sprache aus Umgebung, Einstellung und Windows; Reihenfolge siehe Modul. Eine Einstellung,
    die nicht (mehr) angeboten ist, zaehlt wie None (wie Windows)."""
    umgebung = os.environ if umgebung is None else umgebung
    if umgebung.get(UMGEBUNG) in vorhanden():
        return umgebung[UMGEBUNG]
    frei = angeboten()
    if eingestellt in frei:
        return str(eingestellt)
    system = (windows_sprache or windows)()
    return system if system in frei else STANDARD


def bisherige_behalten(daten: Mapping) -> dict | None:
    """Felder, die der erste Start mit mehreren Sprachen speichert; None ohne etwas zu tun.
    Bestehende Nutzer ohne Wahl behalten Deutsch und sehen einmal einen Hinweis, neue folgen
    Windows (`sprache_geklaert`).
    """
    if daten.get("sprache_geklaert") or len(angeboten()) < 2:
        return None
    felder: dict = {"sprache_geklaert": True}
    if daten.get("assistent_fertig") and daten.get("sprache") is None:
        felder |= {"sprache": STANDARD, "sprache_hinweis": True}
    return felder


def baum(sprache: str) -> dict | None:
    """Textbaum `texte/<sprache>.json`, wie ihn die Oberflaeche laedt; None, wenn er fehlt oder
    kaputt ist. Geteilt, darum nie veraendern."""
    if sprache not in vorhanden():
        return None
    pfad = TEXTE / f"{sprache}.json"
    try:
        return _baum_lesen(pfad, pfad.stat().st_mtime_ns)
    except (OSError, ValueError):
        return None


@functools.lru_cache(maxsize=8)
def _baum_lesen(pfad: Path, _stand: int) -> dict | None:
    """Liest eine Textdatei einmal je Stand: ein Guide braucht seine Texte Dutzende Male."""
    daten = json.loads(pfad.read_text(encoding="utf8"))
    return daten if isinstance(daten, dict) else None


def bestimmen(eingestellt: object) -> str:
    """Waehlt die Sprache (`waehlen`) und macht sie zur aktuellen.

    Sind ihre Texte nicht lesbar, gilt Deutsch, und `fehlt` nennt die gewollte Sprache (die
    Oberflaeche sagt es).
    """
    global _fehlt
    sprache = waehlen(eingestellt)
    _fehlt = None
    if sprache != STANDARD and baum(sprache) is None:
        _fehlt, sprache = sprache, STANDARD
    setzen(sprache)
    return sprache


def setzen(sprache: str) -> None:
    """Macht `sprache` zur aktuellen, ohne zu pruefen (Tests, `bestimmen`)."""
    global _aktuell
    _aktuell = sprache


def aktuell() -> str:
    """Die Sprache der App gerade (Deutsch, bis `bestimmen` lief)."""
    return _aktuell


def fehlt() -> str | None:
    """Sprache, deren Texte beim letzten `bestimmen` fehlten oder kaputt waren, sonst None."""
    return _fehlt


def _mischen(oben: object, unten: object) -> object:
    """`unten` (Deutsch) mit allem, was `oben` (andere Sprache) an gleicher Stelle mit gleichem Typ
    hat."""
    if isinstance(unten, dict):
        oben = oben if isinstance(oben, dict) else {}
        return {k: _mischen(oben.get(k), v) for k, v in unten.items()}
    return oben if type(oben) is type(unten) else unten


def texte(sprache: str | None = None) -> dict:
    """Ganzer Textbaum der Sprache (Vorgabe: aktuelle), fehlende Texte deutsch; fuer Python vor dem
    Fenster. Geteilt, darum nie veraendern.
    """
    global _gemischt
    deutsch = baum(STANDARD) or {}
    sprache = sprache or aktuell()
    if sprache == STANDARD:
        return deutsch
    oben = baum(sprache) or {}
    # Mischen dauert Millisekunden und `t` braucht den Baum fuer jeden Text: das Ergebnis gilt,
    # solange `baum` dieselben Objekte liefert (neue Objekte erst nach einer geaenderten Datei).
    merk = _gemischt
    if merk is None or merk[0] is not oben or merk[1] is not deutsch:
        merk = _gemischt = (oben, deutsch, _mischen(oben, deutsch))
    return merk[2]


def t(
    schluessel: str, werte: Mapping[str, object] | None = None, sprache: str | None = None
) -> str:
    """Text zu "bereich.name" wie `App.t`: Platzhalter {name} aus `werte`; fehlt er ganz, der
    Schluessel."""
    wert: object = texte(sprache)
    for teil in schluessel.split("."):
        wert = wert.get(teil) if isinstance(wert, dict) else None
    if not isinstance(wert, str):
        return schluessel
    werte = werte or {}
    return PLATZHALTER.sub(lambda m: str(werte[m[1]]) if m[1] in werte else m[0], wert)


@functools.cache
def _speicher(pfad: str) -> dict:
    """Uebersetzungsspeicher {deutscher Text: Uebersetzung}, einmal gelesen; {} wenn er fehlt oder
    kaputt ist."""
    try:
        daten = json.loads((PAKET / pfad).read_text(encoding="utf8"))
    except (OSError, ValueError):
        return {}
    return daten if isinstance(daten, dict) else {}


def ueberlagern(quelle: str, name: str, daten, sprache: str | None = None):
    """Konfig-Inhalt einer Quelle aus `konfig/uebersetzung.json` in der Sprache. Der Speicher
    ersetzt jeden Text, den er kennt; IDs, Orte, Zahlen und Texte ohne Eintrag bleiben. Deutsch
    oder ohne Speicher: `daten` unveraendert.
    """
    sprache = sprache or aktuell()
    q = uebersetzung.einstellungen()["quellen"][quelle]
    if sprache == STANDARD or sprache not in q:
        return daten
    speicher = _speicher(q[sprache].format(name=name))
    if not speicher:
        return daten
    return uebersetzung.anwenden(daten, speicher, q.get("felder"), q.get("ohne", ()))


def rechtstext_sprache(name: str, sprache: str | None = None) -> str:
    """Sprache, in der die App den Rechtstext `name` zeigt: die gewollte, wenn ihre Fassung zum
    deutschen Text passt (`_quelle.pruefsumme`), sonst Deutsch ganz. Gilt auch fuer den
    Zustimmungsnachweis: zugestimmt wird dem gesehenen Text.
    """
    sprache = sprache or aktuell()
    q = uebersetzung.einstellungen()["quellen"][name]
    if sprache == STANDARD or sprache not in q:
        return STANDARD
    try:
        de = json.loads((PAKET / q["de"]).read_text(encoding="utf8"))
        fassung = json.loads((PAKET / q[sprache]).read_text(encoding="utf8"))
    except (OSError, ValueError):
        return STANDARD
    quelle = fassung.get("_quelle") if isinstance(fassung, dict) else None
    soll = uebersetzung.recht_pruefsumme(de, q)
    return sprache if isinstance(quelle, dict) and quelle.get("pruefsumme") == soll else STANDARD


def rechtstext_fehlt(name: str, sprache: str | None = None) -> bool:
    """True, wenn eine andere Sprache als Deutsch gilt, ihr Rechtstext `name` aber fehlt oder
    veraltet ist: dann zeigt die App den deutschen ganz, mit einem Satz dazu.
    """
    sprache = sprache or aktuell()
    return sprache != STANDARD and rechtstext_sprache(name, sprache) == STANDARD


def rechtstext_datei(name: str, sprache: str | None = None) -> str:
    """Dateiname (ohne `.json`) des Rechtstexts unter `texte/`, wie die Oberflaeche ihn laedt
    (`rechtstext_sprache`)."""
    gezeigt = rechtstext_sprache(name, sprache)
    return name if gezeigt == STANDARD else f"{name}.{gezeigt}"


def link(adresse: str, sprache: str | None = None) -> str:
    """Adresse einer Server-Seite mit `sprache=<code>`, damit der Server sie in der Sprache der App
    zeigt.
    """
    trenner = "&" if "?" in adresse else "?"
    return f"{adresse}{trenner}{urlencode({'sprache': sprache or aktuell()})}"

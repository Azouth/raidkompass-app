"""Farbvorlagen fuer arcdps: Bloecke lesen, Vorschau rechnen, Aenderungen planen. Die Farben stehen
in `[session]` der `arcdps.ini` als Base64-Bloecke aus float32-RGBA; die fertigen Bloecke je
Vorlage liegen in `konfig/arcdps_farben.json`. Geschrieben wird nur, wenn die ini den Block schon
hat und er gleich lang ist; sonst wird der Schluessel ausgelassen und gemeldet.
"""

from __future__ import annotations

import base64
import binascii
import struct

from raidkompass import arcdps_ini
from raidkompass.konfig import konfig_datei

ABSCHNITT = "session"
NICHT_AENDERN = "nicht_aendern"
FARBE = struct.Struct("<4f")


def vorlagen(k: dict | None = None) -> list[str]:
    """Freigegebene Vorlagen in der Reihenfolge der Seite (ohne "Nicht aendern")."""
    k = k or konfig_datei("arcdps_farben.json")
    return [v for v in k["reihenfolge"] if v in k["freigegeben"] and v in k["vorlagen"]]


def dekodieren(text: str) -> list[tuple[float, float, float, float]] | None:
    """Base64-Block -> Liste von RGBA (0 bis 1); None, wenn er kein gueltiger Block ist."""
    if not isinstance(text, str) or not text.strip():
        return None
    rein = text.strip()
    try:
        roh = base64.b64decode(rein + "=" * (-len(rein) % 4), validate=True)
    except (binascii.Error, ValueError):
        return None
    if not roh or len(roh) % FARBE.size:
        return None
    return [FARBE.unpack_from(roh, i) for i in range(0, len(roh), FARBE.size)]


def kodieren(farben: list[tuple[float, float, float, float]]) -> str:
    """Liste von RGBA -> Base64-Block wie in der `arcdps.ini`."""
    return base64.b64encode(b"".join(FARBE.pack(*f) for f in farben)).decode("ascii")


def css(farbe: tuple[float, float, float, float]) -> str:
    """RGBA als `rgba(r,g,b,a)` fuer die Vorschau (Werte begrenzt, nie fremder Text)."""
    r, g, b = (round(min(1.0, max(0.0, x)) * 255) for x in farbe[:3])
    return f"rgba({r},{g},{b},{min(1.0, max(0.0, farbe[3])):.2f})"


def vorschau(vorlage: str, k: dict | None = None) -> dict:
    """Farben fuer das Mini-Fenster der Seite: {name: css} aus dem Block, den die Vorlage schreibt,
    dazu `berufe` (Balkenfarben, bleiben in jeder Vorlage)."""
    k = k or konfig_datei("arcdps_farben.json")
    block = dekodieren(k["vorlagen"][vorlage][k["vorschau_block"]])
    berufe = dekodieren(k["berufe"]) or []
    farben = {name: css(block[i]) for name, i in k["vorschau_index"].items()}
    return {**farben, "berufe": [css(f) for f in berufe]}


def aenderungen(vorlage: str, ini: dict | None, k: dict | None = None) -> tuple[tuple, list[str]]:
    """((abschnitt, schluessel, wert), ...) fuer eine Vorlage und die ausgelassenen Schluessel. Ein
    Block kommt nur, wenn die ini ihn hat und er gleich viele Farben hat.
    """
    k = k or konfig_datei("arcdps_farben.json")
    if vorlage == NICHT_AENDERN or ini is None:
        return (), []
    schritte, ausgelassen = [], []
    for schluessel, neu in k["vorlagen"][vorlage].items():
        jetzt = dekodieren(arcdps_ini.wert(ini, ABSCHNITT, schluessel) or "")
        soll = dekodieren(neu)
        if jetzt is None or soll is None or len(jetzt) != len(soll):
            ausgelassen.append(schluessel)
            continue
        schritte.append((ABSCHNITT, schluessel, neu))
    return tuple(schritte), ausgelassen


def aktuelle(ini: dict | None, k: dict | None = None) -> str | None:
    """Welche Vorlage die ini gerade hat (jeder Block, den die ini hat, gleich), sonst None."""
    k = k or konfig_datei("arcdps_farben.json")
    if ini is None:
        return None
    for name in vorlagen(k):
        bloecke = k["vorlagen"][name]
        jetzt = {s: dekodieren(arcdps_ini.wert(ini, ABSCHNITT, s) or "") for s in bloecke}
        vorhanden = {s: b for s, b in bloecke.items() if jetzt[s] is not None}
        if vorhanden and all(jetzt[s] == dekodieren(b) for s, b in vorhanden.items()):
            return name
    return None

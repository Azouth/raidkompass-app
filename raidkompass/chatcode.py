"""Build-Chatcodes des Spiels ([&DQ...]) lesen und schreiben, reine Logik ohne Netz. Aufbau laut
Wiki "Chat link format" und der C++-Struktur von ArenaNet. `schreiben(lesen(x)) == x` gilt dank
`mit_waffenteil` auch fuer aeltere Codes. Beim Widergaenger behalten die Paletten-Felder die
zuletzt eingestellte Legende (Legend8) auch ungewaehlt: nur lesen, wenn Legend8 gewaehlt ist.
"""

from __future__ import annotations

import base64
import binascii
import struct

KOPF = 0x0D
WALDLAEUFER = 4
WIDERGAENGER = 9
# Kopf, Beruf, 3 Spezialisierungen und 10 Paletten; der Berufsteil (16 Byte) folgt.
FESTER_TEIL = 28
BERUFSTEIL = 16
MIT_BERUFSTEIL = FESTER_TEIL + BERUFSTEIL


def _bytes(code: str) -> bytes:
    """Base64-Inhalt eines Chatcodes mit oder ohne `[&...]`."""
    text = code.strip()
    if text.startswith("[&") and text.endswith("]"):
        text = text[2:-1]
    try:
        return base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError) as fehler:
        raise ValueError("Chatcode ist kein gueltiges Base64") from fehler


def _wahl(byte: int) -> list[int]:
    """Trait-Wahl Adept, Meister, Grossmeister aus einem Byte."""
    return [byte & 3, (byte >> 2) & 3, (byte >> 4) & 3]


def lesen(code: str) -> dict:
    """Liest einen Build-Chatcode. Wirft `ValueError` bei kaputten Codes, nie etwas anderes. Codes
    ohne Berufsteil (28 Byte) liest es mit leerem Berufsteil; `schreiben` gibt immer die volle
    Form aus.
    """
    roh = _bytes(code)
    if len(roh) < FESTER_TEIL or roh[0] != KOPF:
        raise ValueError("kein Build-Chatcode (Kopf 0x0D fehlt oder zu kurz)")
    if FESTER_TEIL < len(roh) < MIT_BERUFSTEIL:
        raise ValueError("Berufsteil des Chatcodes ist abgeschnitten")
    beruf = roh[1]
    spez = [{"id": roh[2 + 2 * i], "wahl": _wahl(roh[3 + 2 * i])} for i in range(3)]
    paletten = list(struct.unpack_from("<10H", roh, 8))
    tiere: list[int] = []
    legenden: list[int] = []
    inaktive: list[int] = []
    if len(roh) >= MIT_BERUFSTEIL:
        vier = list(roh[FESTER_TEIL : FESTER_TEIL + 4])
        if beruf == WALDLAEUFER:
            tiere = vier
        elif beruf == WIDERGAENGER:
            legenden = vier
            inaktive = list(struct.unpack_from("<6H", roh, FESTER_TEIL + 4))
    waffen, overrides, mit_waffenteil = _waffenteil(roh[MIT_BERUFSTEIL:])
    return {
        "beruf_code": beruf,
        "spez": spez,
        "paletten": paletten,
        "tiere": tiere,
        "legenden": legenden,
        "inaktive_paletten": inaktive,
        "waffen": waffen,
        "overrides": overrides,
        "mit_waffenteil": mit_waffenteil,
    }


def _waffenteil(rest: bytes) -> tuple[list[int], list[int], bool]:
    """Waffen (u16) und Fertigkeits-Varianten (u32) hinter dem Berufsteil."""
    if not rest:
        return [], [], False
    pos = 0

    def liste(groesse: int, format_: str) -> list[int]:
        nonlocal pos
        if pos >= len(rest):
            raise ValueError("Chatcode endet vor einer Anzahl")
        anzahl = rest[pos]
        pos += 1
        ende = pos + anzahl * groesse
        if ende > len(rest):
            raise ValueError("Chatcode endet mitten in einer Liste")
        werte = list(struct.unpack_from(f"<{anzahl}{format_}", rest, pos))
        pos = ende
        return werte

    waffen = liste(2, "H")
    overrides = liste(4, "I")
    if pos != len(rest):
        raise ValueError("Chatcode hat Bytes nach den Fertigkeits-Varianten")
    return waffen, overrides, True


def schreiben(build: dict) -> str:
    """Schreibt einen Build-Chatcode `[&...]` aus der Form von `lesen`. Fehlende Teile gelten als
    leer, `mit_waffenteil` fehlt = True.
    """
    beruf = build["beruf_code"]
    roh = bytearray([KOPF, beruf])
    spez = (list(build.get("spez") or []) + [{"id": 0, "wahl": [0, 0, 0]}] * 3)[:3]
    for s in spez:
        a, m, g = (list(s.get("wahl") or []) + [0, 0, 0])[:3]
        roh += bytes([s["id"], a | (m << 2) | (g << 4)])
    roh += struct.pack("<10H", *(list(build.get("paletten") or []) + [0] * 10)[:10])
    berufsteil = bytearray(BERUFSTEIL)
    if beruf == WALDLAEUFER:
        berufsteil[:4] = bytes((list(build.get("tiere") or []) + [0] * 4)[:4])
    elif beruf == WIDERGAENGER:
        berufsteil[:4] = bytes((list(build.get("legenden") or []) + [0] * 4)[:4])
        inaktive = (list(build.get("inaktive_paletten") or []) + [0] * 6)[:6]
        berufsteil[4:] = struct.pack("<6H", *inaktive)
    roh += berufsteil
    waffen = list(build.get("waffen") or [])
    overrides = list(build.get("overrides") or [])
    if build.get("mit_waffenteil", True) or waffen or overrides:
        roh += bytes([len(waffen)]) + struct.pack(f"<{len(waffen)}H", *waffen)
        roh += bytes([len(overrides)]) + struct.pack(f"<{len(overrides)}I", *overrides)
    return "[&" + base64.b64encode(bytes(roh)).decode() + "]"


def land_paletten(build: dict) -> list[int]:
    """Paletten-IDs an Land: Heal, Utility 1 bis 3, Elite."""
    return list(build["paletten"][0::2])

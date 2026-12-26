"""Pruefen und Saeubern von Eingaben, die von aussen kommen (Namen, Texte, Versionen, Kennungen).

Der Server speichert Text immer nur als Text mit fester Hoechstlaenge und ohne Steuerzeichen. Ob
er spaeter sicher angezeigt wird, entscheidet die Oberflaeche (nur als Text einfuegen); der
Server liefert fremde Texte ausschliesslich als JSON aus.
"""

from __future__ import annotations

import ipaddress
import math
import re
import unicodedata

from raidkompass.version import tupel

VERSION_MUSTER = re.compile(r"[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}")
KENNUNG_MUSTER = re.compile(r"[A-Za-z0-9_-]{1,64}")


def version_tupel(text: str | None) -> tuple[int, ...] | None:
    """`x.y.z` als Zahlentupel; None, wenn das Format nicht stimmt (Logik in `version.py`)."""
    return tupel(text, VERSION_MUSTER)


def absender(request) -> str:
    """Adresse des Aufrufers, nur als Schluessel der Mengengrenze im Speicher (nie gespeichert).

    Hinter Caddy ist das die per `X-Forwarded-For` weitergereichte Adresse (`proxy_headers`).
    """
    return request.client.host if request.client else "unbekannt"


def absender_netz(adresse: str) -> str:
    """Schluessel "ein Absender" fuer Mengengrenzen: IPv4 wie sie ist, IPv6 als /64-Netz, weil ein
    Anschluss sonst mit immer neuen Adressen umgehen koennte. `::ffff:1.2.3.4` zaehlt als IPv4.
    """
    try:
        ip = ipaddress.ip_address(adresse)
    except ValueError:
        return adresse
    if ip.version == 6 and ip.ipv4_mapped is not None:
        return str(ip.ipv4_mapped)
    if ip.version == 6:
        return str(ipaddress.ip_network((ip, 64), strict=False))
    return str(ip)


def kennung_pruefen(wert: object) -> str | None:
    """Geraetekennung der App: nur Buchstaben, Ziffern, `_` und `-`, hoechstens 64 Zeichen."""
    return wert if isinstance(wert, str) and KENNUNG_MUSTER.fullmatch(wert) else None


def text_bereinigen(wert: object, maximal: int, mehrzeilig: bool = False) -> str:
    """Normalisiert (NFC), entfernt Steuerzeichen, kuerzt auf `maximal` und trimmt.

    Zeilenumbrueche bleiben nur mit `mehrzeilig`. Kein Text ergibt "".
    """
    if not isinstance(wert, str):
        return ""
    text = unicodedata.normalize("NFC", wert)
    erlaubt = "\n" if mehrzeilig else ""
    text = "".join(z for z in text if z in erlaubt or unicodedata.category(z)[0] != "C")
    return text.strip()[:maximal].strip()


def name_bereinigen(wert: object, maximal: int) -> str:
    """Anzeigename eines Mitglieds: einzeilig, begrenzt; leer wird zu "Unbekannt"."""
    return text_bereinigen(wert, maximal) or "Unbekannt"


SCHLUESSEL_MUSTER = re.compile(r"[a-z0-9_]{1,40}")


def json_begrenzen(wert: object, grenzen: dict, _tiefe: int = 0, _zaehler: list | None = None):
    """Kopie eines JSON-Werts mit Grenzen aus `grenzen` (`tiefe`, `knoten`, `liste`, `text`), oder
    `None`, wenn er sie verletzt. So kann niemand dem Admin riesige oder tief verschachtelte
    Daten unterschieben.
    """
    zaehler = _zaehler if _zaehler is not None else [0]
    zaehler[0] += 1
    if zaehler[0] > grenzen["knoten"] or _tiefe > grenzen["tiefe"]:
        return None
    if wert is None or isinstance(wert, bool):
        return wert
    if isinstance(wert, int):
        return wert if abs(wert) <= 2**53 else None
    if isinstance(wert, float):
        return wert if math.isfinite(wert) else None
    if isinstance(wert, str):
        return text_bereinigen(wert, grenzen["text"])
    if isinstance(wert, list):
        if len(wert) > grenzen["liste"]:
            return None
        teile = [json_begrenzen(e, grenzen, _tiefe + 1, zaehler) for e in wert]
        ungueltig = any(t is None and e is not None for t, e in zip(teile, wert, strict=True))
        return None if ungueltig else teile
    if isinstance(wert, dict):
        if len(wert) > grenzen["liste"]:
            return None
        ergebnis = {}
        for schluessel, eintrag in wert.items():
            if not isinstance(schluessel, str) or not SCHLUESSEL_MUSTER.fullmatch(schluessel):
                return None
            sauber = json_begrenzen(eintrag, grenzen, _tiefe + 1, zaehler)
            if sauber is None and eintrag is not None:
                return None
            ergebnis[schluessel] = sauber
        return ergebnis
    return None

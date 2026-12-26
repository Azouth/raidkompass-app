"""Liest die `arcdps.ini` und aendert einzelne Schluessel, zeilenweise statt mit ini-Parser, weil
die Dateien kein offizielles Schema haben und lange Base64-Zeilen enthalten. Namen werden klein
geschrieben verglichen, bei doppelten Schluesseln gilt der erste. Ein Abschnitt `[tables][0]`
heisst hier `tables][0`.
"""

from __future__ import annotations

from pathlib import Path

BOM = b"\xef\xbb\xbf"
VERGLEICHE = ("gleich", "hoechstens", "mindestens")


def lesen(ini: Path) -> dict[str, dict[str, str]] | None:
    """Alle Werte als {abschnitt: {schluessel: wert}}. None, wenn die Datei nicht lesbar ist."""
    try:
        roh = ini.read_bytes()
    except OSError:
        return None
    ergebnis: dict[str, dict[str, str]] = {}
    abschnitt = ""
    for zeile in roh.removeprefix(BOM).splitlines():
        art, name, inhalt = _zerlegen(zeile)
        if art == "abschnitt":
            abschnitt = _text(name)
        elif art == "schluessel":
            ergebnis.setdefault(abschnitt, {}).setdefault(_text(name), _text(inhalt))
    return ergebnis


def wert(daten: dict[str, dict[str, str]], abschnitt: str, schluessel: str) -> str | None:
    """Wert eines Schluessels oder None, wenn er fehlt."""
    return daten.get(abschnitt.lower(), {}).get(schluessel.lower())


def passt(ist: str, soll: str, vergleich: str) -> bool:
    """Vergleicht einen ini-Wert mit dem Soll: `gleich`, `hoechstens` oder `mindestens`. Texte
    (keine ganzen Zahlen) muessen gleich sein; ein unbekannter Vergleich ist ein Fehler.
    """
    if vergleich not in VERGLEICHE:
        raise ValueError(f"unbekannter Vergleich {vergleich!r}")
    try:
        a, b = int(ist), int(soll)
    except ValueError:
        return ist.strip().lower() == soll.strip().lower()
    return {"gleich": a == b, "hoechstens": a <= b, "mindestens": a >= b}[vergleich]


def _text(roh: bytes) -> str:
    """Bytes als Text; kaputte Bytes werden ersetzt statt abzubrechen."""
    return roh.decode("utf8", errors="replace")


def _zerlegen(zeile: bytes) -> tuple[str, bytes, bytes]:
    """Eine Zeile als (art, name, wert): art `abschnitt`, `schluessel` oder "" fuer den Rest. Der
    einzige Parser des Moduls, damit Lesen und Setzen dieselben Zeilen gleich verstehen.
    """
    rein = zeile.strip()
    if rein.startswith(b"[") and rein.endswith(b"]"):
        return "abschnitt", rein[1:-1].lower(), b""
    if b"=" in rein and not rein.startswith((b"#", b";")):
        name, inhalt = rein.split(b"=", 1)
        return "schluessel", name.strip().lower(), inhalt.strip()
    return "", b"", b""


def _wert_ersetzen(zeile: bytes, wert: bytes) -> bytes:
    """Tauscht nur den Wert; Leerzeichen um `=` und hinter dem Wert sowie das Zeilenende bleiben."""
    inhalt = zeile.rstrip(b"\r\n")
    ende = zeile[len(inhalt) :]
    kopf, rest = inhalt.split(b"=", 1)
    if not rest.strip():
        return kopf + b"=" + rest + wert + ende
    vorne = rest[: len(rest) - len(rest.lstrip())]
    hinten = rest[len(rest.rstrip()) :]
    return kopf + b"=" + vorne + wert + hinten + ende


def _name_ok(name: bytes) -> bool:
    """Der Name wird beim Lesen genau so erkannt: kein Rand, kein Kommentar, kein Abschnitt."""
    return name == name.strip() and not name.startswith((b";", b"#", b"["))


def setzen(roh: bytes, aenderungen: list[tuple[str, str, str]]) -> bytes:
    """Setzt Schluessel in einem ini-Inhalt und laesst alle anderen Bytes, wie sie sind; neue Zeilen
    uebernehmen Zeilenende und Schreibweise der Datei. Namen, die beim Lesen anders erkannt
    wuerden, ergeben ValueError.
    """
    offen: dict[tuple[bytes, bytes], tuple[bytes, bytes, bytes]] = {}
    for teile in aenderungen:
        abschnitt, schluessel, neu = (x.encode("utf8") for x in teile)
        if any(b"\r" in x or b"\n" in x for x in (abschnitt, schluessel, neu)):
            raise ValueError(f"Zeilenumbruch in der Aenderung {teile[:2]!r}")
        if (
            b"=" in schluessel
            or not schluessel
            or not _name_ok(abschnitt)
            or not _name_ok(schluessel)
        ):
            raise ValueError(f"ungueltiger Name in der Aenderung {teile[:2]!r}")
        offen[(abschnitt.lower(), schluessel.lower())] = (abschnitt, schluessel, neu)

    bom = BOM if roh.startswith(BOM) else b""
    zeilen = roh[len(bom) :].splitlines(keepends=True)
    enden = [z[len(z.rstrip(b"\r\n")) :] for z in zeilen]
    zeilenende = next((e for e in enden if e), b"\n")
    gleich = (
        b" = " if any(_zerlegen(z)[0] == "schluessel" and b" = " in z for z in zeilen) else b"="
    )

    # ende: letzte nicht leere Zeile je Abschnitt; der Kopf ohne Zeilen fuegt vor Zeile 0 ein
    ende, abschnitt, im_ersten = {b"": -1}, b"", True
    for i, zeile in enumerate(zeilen):
        art, name, _ = _zerlegen(zeile)
        if art == "abschnitt":
            abschnitt, im_ersten = name, name not in ende
            ende.setdefault(name, i)
            continue
        if art == "schluessel" and (abschnitt, name) in offen:
            zeilen[i] = _wert_ersetzen(zeile, offen.pop((abschnitt, name))[2])
        if im_ersten and zeile.strip():
            ende[abschnitt] = i

    einfuegen: dict[int, list[bytes]] = {}
    neue_abschnitte: dict[bytes, list[bytes]] = {}
    for (klein, _), (abschnitt, schluessel, neu) in offen.items():
        zeile = schluessel + gleich + neu + zeilenende
        if klein in ende:
            einfuegen.setdefault(ende[klein], []).append(zeile)
        else:
            kopf = b"[" + abschnitt + b"]" + zeilenende
            neue_abschnitte.setdefault(klein, [kopf]).append(zeile)
    for i in sorted(einfuegen, reverse=True):
        if i >= 0 and not enden[i]:
            zeilen[i] += zeilenende
        zeilen[i + 1 : i + 1] = einfuegen[i]
    if neue_abschnitte and zeilen and not zeilen[-1].endswith((b"\n", b"\r")):
        zeilen[-1] += zeilenende
    anhang = b"".join(b"".join(z) for z in neue_abschnitte.values())
    return bom + b"".join(zeilen) + anhang

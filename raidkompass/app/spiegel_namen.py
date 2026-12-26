"""Namen und Werte der Mitspieler im Spiegel: fremde Namen durch "Mitspieler N" ersetzen, Konten
leeren, Werte entfernen (`hilfe.fremd`). Der Ersatzname steht in der Sprache des Mitglieds; darum
erkennt nichts einen Mitspieler am Wortlaut, `fremde_werte_leeren` bekommt die vergebenen
Ersatznamen.
"""

from __future__ import annotations

import re
from collections.abc import Callable


def namen_sammeln(
    wert: object,
    entfernen: set[str],
    eigene: frozenset[str],
    namen: dict,
    geheim: set,
    vorlage: str,
) -> None:
    """Fremde Spielernamen und alle Konten finden. Spieler ist ein Objekt mit `name` und `konto`
    oder `ich` als Ja/Nein; alle ohne `ich: true` bekommen "Mitspieler N". Fruehere Charaktere
    desselben Kontos teilen die Nummer, sonst stuenden sie im Klartext.
    """
    if isinstance(wert, list):
        for w in wert:
            namen_sammeln(w, entfernen, eigene, namen, geheim, vorlage)
        return
    if not isinstance(wert, dict):
        return
    for schluessel in entfernen:
        if isinstance(wert.get(schluessel), str) and wert[schluessel]:
            geheim.add(wert[schluessel])
    name = wert.get("name")
    if isinstance(name, str) and name and ("konto" in wert or isinstance(wert.get("ich"), bool)):
        eigen = wert.get("ich") is True or wert.get("konto") in eigene
        if not eigen:
            alle = [name] + [n for n in wert.get("namen") or [] if isinstance(n, str) and n]
            ersatz = vorlage.replace("{n}", str(len(namen) + 1))
            nummer = next((namen[n] for n in alle if n in namen), ersatz)
            for n in alle:
                namen.setdefault(n, nummer)
    for w in wert.values():
        namen_sammeln(w, entfernen, eigene, namen, geheim, vorlage)


def namen_muster(namen: set[str]) -> re.Pattern | None:
    """Ein Muster fuer alle Namen als ganze Woerter, laengste zuerst ("Figur 10" vor "Figur 1")."""
    if not namen:
        return None
    teile = "|".join(re.escape(n) for n in sorted(namen, key=len, reverse=True))
    return re.compile(rf"(?<!\w)(?:{teile})(?!\w)")


def ersetzen(wert: object, entfernen: set[str], namen: dict, muster: re.Pattern | None) -> object:
    """Konten leer, fremde Namen in jedem Text und Schluessel durch "Mitspieler N" ersetzt.

    Konten werden geleert statt entfernt, damit die Seite beim Admin kein "undefined" zeichnet.
    """

    def text(t: str) -> str:
        return muster.sub(lambda m: namen[m.group(0)], t) if muster else t

    if isinstance(wert, list):
        return [ersetzen(w, entfernen, namen, muster) for w in wert]
    if isinstance(wert, str):
        return text(wert)
    if not isinstance(wert, dict):
        return wert
    return {
        text(str(k)): ""
        if k in entfernen and isinstance(w, str)
        else ersetzen(w, entfernen, namen, muster)
        for k, w in wert.items()
    }


def fremde_werte_leeren(
    daten: dict, mitspieler: set[str], entfernen: set[str], fremd: dict
) -> None:
    """Entfernt im neuen Objekt jeden Wert eines Mitspielers. Die Aufstellung behaelt Name, Nummer
    und Gruppe mit null-Werten, aus Listen je Spieler fallen fremde Eintraege weg, sonst
    zeichneten die Seiten null als 0.
    """
    fremde_nr: set[int] = set()
    _leeren(daten, mitspieler, set(fremd["behalten"]) | entfernen, fremde_nr)
    _ausduennen(daten, set(fremd["listen"]), set(fremd["nach_nr"]), mitspieler, fremde_nr)
    for pfad in fremd["immer_leer"]:
        _am_pfad(daten, pfad.split("."), _auf_null)


def _leeren(wert: object, mitspieler: set[str], behalten: set[str], fremde_nr: set[int]) -> None:
    """Setzt bei Objekten eines Mitspielers alles ausser `behalten` auf null; merkt ihre Nummern."""
    if isinstance(wert, list):
        for w in wert:
            _leeren(w, mitspieler, behalten, fremde_nr)
        return
    if not isinstance(wert, dict):
        return
    if wert.get("name") in mitspieler:
        for schluessel in wert:
            if schluessel not in behalten:
                wert[schluessel] = None
        # Nur die Aufstellung (`ich` als Ja/Nein) vergibt Spielernummern.
        if isinstance(wert.get("ich"), bool) and isinstance(wert.get("nr"), int):
            fremde_nr.add(wert["nr"])
    for w in wert.values():
        _leeren(w, mitspieler, behalten, fremde_nr)


def _ausduennen(
    wert: object, listen: set[str], nach_nr: set[str], mitspieler: set[str], fremde_nr: set[int]
) -> None:
    """Nimmt fremde Eintraege aus Listen je Spieler und aus Tabellen nach Spielernummer."""
    if isinstance(wert, list):
        for w in wert:
            _ausduennen(w, listen, nach_nr, mitspieler, fremde_nr)
        return
    if not isinstance(wert, dict):
        return
    for schluessel, w in wert.items():
        if schluessel in listen and isinstance(w, list):
            w[:] = [e for e in w if not _ist_fremd(e, mitspieler, fremde_nr)]
        elif schluessel in nach_nr and isinstance(w, dict):
            for nr in [k for k in w if str(k).isdigit() and int(k) in fremde_nr]:
                del w[nr]
        _ausduennen(w, listen, nach_nr, mitspieler, fremde_nr)


def _ist_fremd(e: object, mitspieler: set[str], fremde_nr: set[int]) -> bool:
    """Eintrag eines Mitspielers: nach Name, oder ohne Namen nach seiner Spielernummer."""
    if not isinstance(e, dict):
        return False
    return e.get("name") in mitspieler or ("name" not in e and e.get("nr") in fremde_nr)


def _auf_null(eltern: dict, schluessel: str) -> None:
    if schluessel in eltern:
        eltern[schluessel] = None


def _am_pfad(wert: object, teile: list[str], aendern: Callable[[dict, str], None]) -> None:
    """Ruft `aendern(eltern, letzter_schluessel)` an jedem Ort des Pfads; Listen je Eintrag."""
    if isinstance(wert, list):
        for w in wert:
            _am_pfad(w, teile, aendern)
    elif isinstance(wert, dict):
        if len(teile) == 1:
            aendern(wert, teile[0])
        else:
            _am_pfad(wert.get(teile[0]), teile[1:], aendern)

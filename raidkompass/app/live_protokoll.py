"""Regeln des Live-Kanals aus Sicht der App, ohne Netz und Thread: welche Nachrichten sie baut, was
sie mit eingehenden tut, wie lange sie wartet. Ansicht-Reiter und Titel gehen nur in einer
Hilfesitzung hinaus, die Nutzung nur mit Stufe `freiwillig`; Mechanik-Felder nur, wenn der Server
sie ankuendigt.
"""

from __future__ import annotations

import random
from collections.abc import Callable

from raidkompass import lead_plan

# 4401 Anmeldung noetig, 4403 nicht frei oder gesperrt, 4426 Update noetig, 4400 Protokollversion:
# Neu verbinden hilft hier nicht, die App fragt `/v1/hello` und zeigt das passende Overlay.
ZUGANG_CODES = frozenset({4400, 4401, 4403, 4426})
# 1008: Der Server lehnt eine Nachricht ab (Grenze verletzt). Schuld ist die zuletzt gesendete.
ABGELEHNT = 1008
# Nur diese Nachrichten sind bei wiederholter Ablehnung kaputt und werden verworfen. Ereignisse und
# `hallo` scheitern eher an Mengengrenzen, die von selbst vergehen: dort hilft nur laengeres Warten.
VERWERFBAR = frozenset({"einrichtung", "abo", "zeigen", "folgen"})
ANSICHT_FELDER = ("reiter", "titel", "boss_id", "guide_id")
# Nachrichten ueber Hilfesitzungen und Tickets; sie landen unveraendert in `hilfe_stand.py`.
STAND_TYPEN = frozenset({"hilfe", "hinweis", "ticket", "hilfe_ansicht"})
# Mitschauen folgt der Mechanik: Name der Funktion in `willkommen` und ihre Wahlfelder in `zeigen`.
FUNKTION_MECHANIK = "mitschauen_mechanik"
MECHANIK_FELDER = lead_plan.MECHANIK_FELDER


def wartezeit(
    versuch: int, stufen: list[float], streuung: float, zufall: Callable[[], float] = random.random
) -> float:
    """Wartezeit vor dem Versuch Nr. `versuch` (0 = erster), mit Zufallsstreuung.

    Die Streuung verteilt nach einem Server-Neustart die Neuverbindungen vieler Apps ueber
    Sekunden.
    """
    basis = stufen[min(versuch, len(stufen) - 1)]
    return basis * (1 - streuung + 2 * streuung * zufall())


def nach_schliessen(code: int | None) -> str:
    """`zugang` (Zugang pruefen), `abgelehnt` (Nachricht abgelehnt) oder `neu_verbinden`."""
    if code in ZUGANG_CODES:
        return "zugang"
    return "abgelehnt" if code == ABGELEHNT else "neu_verbinden"


def nach_ablehnung(art: str | None, gleiche_in_folge: int, grenze: int) -> str:
    """`verwerfen` (die Nachricht `art` ist dauerhaft kaputt) oder `warten` (laenger warten).

    `gleiche_in_folge` zaehlt die Ablehnungen hintereinander, bei denen zuletzt `art` hinausging.
    """
    return "verwerfen" if art in VERWERFBAR and gleiche_in_folge >= grenze else "warten"


def funktionen(willkommen: dict) -> frozenset[str]:
    """Was der Server dieser Verbindung ueber die Grundform hinaus anbietet (fehlt: nichts)."""
    liste = willkommen.get("funktionen")
    return (
        frozenset(f for f in liste if isinstance(f, str))
        if isinstance(liste, list)
        else frozenset()
    )


def erweitert(nachricht: dict | None) -> bool:
    """Ob ein `zeigen` Mechanik-Felder traegt (dann war eine 1008 darauf deren Schuld)."""
    return bool(nachricht) and any(k in nachricht for k in MECHANIK_FELDER)


def hallo(version: str, geraet: str) -> dict:
    """Erste Nachricht nach dem Aufbau."""
    return {"v": 1, "typ": "hallo", "version": version, "geraet": geraet}


def hilfe_aktiv(hilfe: dict | None) -> bool:
    """Laeuft gerade eine Hilfesitzung? Nur dann geht die Ansicht hinaus."""
    return bool(hilfe) and hilfe.get("status") == "aktiv"


def ansicht(aktiv: bool | None, gemeldet: dict | None, hilfe: dict | None) -> dict:
    """Nachricht `ansicht`: `aktiv` nur, wenn nicht None; Reiter, Titel und Inhalt nur in aktiver
    Hilfesitzung. `api_hilfe.inhalt_pruefen` hat den Inhalt vorher gekuerzt.
    """
    nachricht: dict = {"v": 1, "typ": "ansicht"}
    if aktiv is not None:
        nachricht["aktiv"] = aktiv
    if hilfe_aktiv(hilfe) and gemeldet:
        nachricht.update({k: gemeldet.get(k) for k in ANSICHT_FELDER})
        if gemeldet.get("inhalt") is not None:
            nachricht["inhalt"] = gemeldet["inhalt"]
    return nachricht


def einrichtung(ergebnis: dict) -> dict:
    """Nachricht `einrichtung`: Hash, Ampel und je Punkt Bereich, Code, Stufe, Werte (nie Pfade)."""
    return {
        "v": 1,
        "typ": "einrichtung",
        "hash": ergebnis["hash"],
        "ampel": ergebnis["ampel"],
        "punkte": [
            {
                "bereich": p["bereich"],
                "code": p["code"],
                "stufe": p["stufe"],
                "werte": p.get("werte") or {},
            }
            for p in ergebnis["punkte"]
        ],
    }


def abo(an: bool) -> dict:
    """Nachricht `abo`: der Leitstand ist offen (nur Admins); dann schickt der Server Karten."""
    return {"v": 1, "typ": "abo", "an": an}


def zeigen(abend: int, an: bool, ort: dict | None, mechanik: bool = False) -> dict:
    """Nachricht `zeigen`: Schalter aus, Guide zu oder Boss, Modus und Schritt des offenen Guides,
    mit `mechanik` auch Mechanik, Variante und Szenenschritt. Genau diese Felder, sonst schliesst
    der Server mit 1008.
    """
    if not an:
        return {"v": 1, "typ": "zeigen", "abend": abend, "an": False}
    if not ort or not ort.get("offen"):
        return {"v": 1, "typ": "zeigen", "abend": abend, "an": True, "offen": False}
    nachricht = {
        "v": 1,
        "typ": "zeigen",
        "abend": abend,
        "an": True,
        "offen": True,
        "slug": ort["slug"],
        "modus": ort["modus"],
        "schritt": ort["schritt"],
    }
    if mechanik and ort.get("eintrag") is not None:
        nachricht.update({k: ort.get(k) for k in MECHANIK_FELDER})
    return nachricht


def folgen(abend: int | None) -> dict:
    """Nachricht `folgen`: diese App folgt dem gezeigten Guide dieses Abends (None: keinem)."""
    return {"v": 1, "typ": "folgen", "abend": abend}


def ereignisse(liste: list[dict]) -> dict:
    """Nachricht `ereignisse` mit den Eintraegen der Warteschlange."""
    felder = ("nr", "art", "sv", "zeit", "daten")
    return {"v": 1, "typ": "ereignisse", "liste": [{k: e[k] for k in felder} for e in liste]}


def eingang(nachricht: object) -> tuple[str, object]:
    """Uebersetzt eine Nachricht des Servers in eine Aktion fuer `live.py`, z. B. `("quittung",
    bis_nr)`, `("willkommen", dict)`, `("abend", dict)` (immer die ganze Liste), `("meldung",
    dict)` (nur ein Anstoss) oder `("nichts", None)` fuer Unbekanntes.
    """
    if not isinstance(nachricht, dict) or nachricht.get("v") != 1:
        return "nichts", None
    typ = nachricht.get("typ")
    if typ == "quittung" and isinstance(nachricht.get("bis_nr"), int):
        return "quittung", nachricht["bis_nr"]
    if typ in ("zugang", "glocke"):
        # `glocke`: neue Zahl ungelesener; die App fragt hello neu, dort steht sie.
        return "zugang", None
    if typ in STAND_TYPEN:
        return typ, nachricht
    if typ == "willkommen":
        return "willkommen", nachricht
    if typ == "abend" and isinstance(nachricht.get("abende"), list):
        return "abend", nachricht
    if typ == "stufen" and isinstance(nachricht.get("stufen"), dict):
        return "stufen", nachricht["stufen"]
    if typ == "mitglied" and isinstance(nachricht.get("mitglied"), dict):
        return "mitglied", nachricht["mitglied"]
    if typ == "gezeigt" and isinstance(nachricht.get("abend"), int):
        return "gezeigt", nachricht
    if typ == "meldung":
        return "meldung", nachricht
    if typ == "termin":
        return "termin", nachricht
    return "nichts", None

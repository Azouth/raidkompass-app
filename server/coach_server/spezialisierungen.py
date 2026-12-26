"""Klassen und Spezialisierungen von Guild Wars 2 fuer die Raid-Anmeldung, nur Namen und IDs.

`auffrischen` holt sie taeglich aus der GW2-API; liefert die API Unsinn oder weniger Elite als
bisher, bleibt der alte Stand. Der Name eines Termins kommt immer aus dieser Liste.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from pathlib import Path

import httpx

log = logging.getLogger("coach_server")
SCHNAPPSCHUSS = Path(__file__).with_name("gw2_spezialisierungen.json")
DATEINAME = "gw2_spezialisierungen.json"  # aufgefrischter Stand neben der Datenbank
NAME_MAX = 40  # laengster erlaubte Name (heute 19 Zeichen)


class Spezialisierungen:
    """Die aktuelle Liste mit schnellem Nachschlagen (Klasse, ID) -> Name."""

    def __init__(self, daten: dict):
        self.ersetzen(daten)

    @classmethod
    def aus_datei(cls, pfad: Path = SCHNAPPSCHUSS) -> Spezialisierungen:
        """Liste aus dem Schnappschuss im Repo."""
        return cls(json.loads(pfad.read_text(encoding="utf-8")))

    def ersetzen(self, daten: dict) -> None:
        """Neue Liste (frisch aus der API); Form wie der Schnappschuss."""
        self.stand = str(daten["stand"])
        self.klassen = [
            {
                "id": k["id"],
                "name_de": k["name_de"],
                "spez": [
                    {"id": int(s["id"]), "name": s["name"], "name_de": s["name_de"]}
                    for s in k["spez"]
                ],
            }
            for k in daten["klassen"]
        ]
        self._namen = {(k["id"], s["id"]): s["name"] for k in self.klassen for s in k["spez"]}

    def name(self, klasse: str, spez_id: int) -> str | None:
        """Englischer Name der Spezialisierung (Core: Klassenname); None, wenn die Kombination
        nicht zur Liste passt."""
        return self._namen.get((klasse, spez_id))

    def als_dict(self) -> dict:
        """Die Liste fuer `GET /v1/spezialisierungen`."""
        return {"stand": self.stand, "klassen": self.klassen}


def api_holen(url: str, sprache: str) -> list:
    """Ein Abruf der GW2-API (oeffentlich, ohne Schluessel); `url` aus `betrieb.json`
    (`gw2_spezialisierungen_url`, mit Platzhalter `{sprache}`).
    """
    antwort = httpx.get(url.format(sprache=sprache), timeout=20)
    antwort.raise_for_status()
    return antwort.json()


def _stand_aus(alt: dict, englisch: list, deutsch: list, stand: str) -> dict:
    """Neue Liste aus den API-Antworten. ValueError, wenn sie nicht plausibel ist oder eine Klasse
    Elite-Spezialisierungen verlieren wuerde.
    """
    de = {int(s["id"]): str(s["name"]) for s in deutsch if isinstance(s, dict)}
    klassen = []
    for k in alt["klassen"]:
        elite = []
        for s in englisch:
            if s.get("profession") != k["id"] or s.get("elite") is not True:
                continue
            nummer, name = int(s["id"]), str(s["name"])
            if not 0 < nummer < 100000 or not name or len(name) > NAME_MAX:
                raise ValueError("Spezialisierung passt nicht")
            elite.append({"id": nummer, "name": name, "name_de": de.get(nummer, name)[:NAME_MAX]})
        core = [s for s in k["spez"] if s["id"] == 0]
        if len(elite) < len(k["spez"]) - len(core):
            raise ValueError("weniger Elite als vorher")
        klassen.append({**k, "spez": core + sorted(elite, key=lambda e: e["id"])})
    return {"stand": stand, "klassen": klassen}


def gespeichert_laden(liste: Spezialisierungen, ordner: Path) -> None:
    """Nach einem Neustart: den zuletzt aufgefrischten Stand nehmen, wenn er lesbar ist."""
    pfad = ordner / DATEINAME
    if not pfad.exists():
        return
    try:
        liste.ersetzen(json.loads(pfad.read_text(encoding="utf-8")))
    except (ValueError, KeyError, TypeError):
        log.warning("Spezialisierungen: gespeicherter Stand unlesbar, nehme den Schnappschuss")


def auffrischen(
    liste: Spezialisierungen,
    ordner: Path | None,
    stand: str,
    holen: Callable[[str], list],
) -> bool:
    """Holt die Liste neu; True bei Aenderung. Blockiert (Netz), im Thread rufen. Fehler stehen nur
    im Protokoll, die bisherige Liste bleibt.
    """
    try:
        neu = _stand_aus(liste.als_dict(), holen("en"), holen("de"), stand)
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as fehler:
        log.warning("Spezialisierungen: Auffrischen fehlgeschlagen (%s)", type(fehler).__name__)
        return False
    if neu["klassen"] == liste.klassen:
        return False
    liste.ersetzen(neu)
    if ordner is not None:
        (ordner / DATEINAME).write_text(json.dumps(neu, ensure_ascii=False, indent=1), "utf-8")
    log.info("Spezialisierungen: neuer Stand aus der GW2-API")
    return True

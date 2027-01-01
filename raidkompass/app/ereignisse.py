"""Grobe Ereignisse der App sammeln und bis zur Quittung des Servers aufbewahren, als Datei
`ereignisse.jsonl` (ueberlebt Neustart). Die Nummer `nr` steigt je Geraet; der Server speichert
jede nur einmal. Es gehen nur Arten und Felder aus dem Schema hinaus, ein Ereignis nur bei
eingeschalteter Stufe. `offen` gibt nur Eintraege des aktuellen Kontos heraus.
"""

from __future__ import annotations

import json
import re
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from raidkompass import einstellungen, serverzeit
from raidkompass.app.diagnose import bereinigen
from raidkompass.app.stufen import Stand
from raidkompass.dateien import atomar_schreiben
from raidkompass.konfig import konfig_datei
from raidkompass.pfade import ereignis_schema
from raidkompass.version import VERSION

DATEINAME = "ereignisse.jsonl"


def _jetzt() -> datetime:
    """Jetzt in UTC."""
    return datetime.now(UTC)


class Ereignisse:
    """Warteschlange der Ereignisse dieses Geraets."""

    def __init__(
        self,
        daten_ordner: Path,
        schema: dict | None = None,
        stufen: Stand | None = None,
        jetzt: Callable[[], datetime] = _jetzt,
        uhr: Callable[[], float] = time.monotonic,
    ):
        self._ordner = Path(daten_ordner)
        self._datei = self._ordner / DATEINAME
        self._schema = schema or json.loads(ereignis_schema().read_text(encoding="utf8"))
        self.stufen = stufen or Stand()
        self._jetzt = jetzt
        self._uhr = uhr
        self._sperre = threading.Lock()
        self._fehler: dict[tuple, list[float | int]] = {}
        cfg = konfig_datei("app.json")["ereignisse"]
        self._fehler_sperre_s = cfg["fehler_sperre_min"] * 60
        self._max_alter = timedelta(days=cfg["lokal_max_tage"])
        self.neu = threading.Event()

    def ereignis(self, art: str, **daten) -> dict | None:
        """Legt ein Ereignis an, wenn seine Stufe an ist (sonst None); fremde Felder fallen weg.

        Eine unbekannte Art oder eine Art des Servers ist ein Programmierfehler (ValueError).
        """
        definition = self._schema["arten"].get(art)
        if definition is None or definition["von"] != "app":
            raise ValueError(f"Unbekannte Ereignisart: {art}")
        konto = self.stufen.erlaubt(definition["stufe"])
        if konto is None:
            return None
        felder = {k: v for k, v in daten.items() if k in definition["felder"]}
        with self._sperre:
            nr = einstellungen.laden(self._ordner)["ereignis_nr"] + 1
            einstellungen.setzen(self._ordner, "ereignis_nr", nr)
            eintrag = {
                "nr": nr,
                "art": art,
                "sv": max(definition["sv"]),
                "zeit": self._jetzt().strftime(serverzeit.FORMAT),
                "daten": felder,
                "konto": konto,
            }
            self._ordner.mkdir(parents=True, exist_ok=True)
            with self._datei.open("a", encoding="utf8") as f:
                f.write(json.dumps(eintrag, ensure_ascii=False) + "\n")
        self.neu.set()
        return eintrag

    def feld(self, art: str, name: str) -> dict:
        """Beschreibung eines Felds im Schema (Typ und Grenzen)."""
        return self._schema["arten"][art]["felder"][name]

    def fehler(self, code: str, modul: str, zeile: int) -> dict | None:
        """Meldet eine Ausnahme, gedrosselt (Unterdrueckte zaehlen beim naechsten Mal mit, bei
        ausgeschalteter Stufe nicht). Code und Modul sind Kennungen; was nach Name, Pfad oder
        Adresse aussieht, wird "unbekannt".
        """
        if self.stufen.erlaubt(self._schema["arten"]["fehler"]["stufe"]) is None:
            return None
        schluessel = (_kennung(code), _kennung(modul), int(zeile))
        jetzt = self._uhr()
        zuletzt, unterdrueckt = self._fehler.get(schluessel, (None, 0))
        if zuletzt is not None and jetzt - zuletzt < self._fehler_sperre_s:
            self._fehler[schluessel] = [zuletzt, unterdrueckt + 1]
            return None
        self._fehler[schluessel] = [jetzt, 0]
        return self.ereignis(
            "fehler",
            code=schluessel[0],
            modul=schluessel[1],
            zeile=schluessel[2],
            anzahl=unterdrueckt + 1,
            version=VERSION,
        )

    def offen(self, grenze: int) -> list[dict]:
        """Die aeltesten nicht quittierten Ereignisse des aktuellen Kontos (hoechstens `grenze`).

        Raeumt dabei auf: ohne Konto, zu alt oder (bei bekanntem Konto) von einem anderen Konto.
        """
        konto = self.stufen.konto
        grenze_zeit = (self._jetzt() - self._max_alter).strftime(serverzeit.FORMAT)
        with self._sperre:
            alle = self._lesen()
            bleiben = [
                e
                for e in alle
                if type(e.get("konto")) is int
                and str(e.get("zeit", "")) >= grenze_zeit
                and (konto is None or e["konto"] == konto)
            ]
            if len(bleiben) != len(alle):
                self._schreiben(bleiben)
            return [e for e in bleiben if e["konto"] == konto][:grenze]

    def quittiert(self, bis_nr: int) -> None:
        """Entfernt alle Ereignisse bis einschliesslich `bis_nr`."""
        with self._sperre:
            self._schreiben([e for e in self._lesen() if e["nr"] > bis_nr])

    def stufe_leeren(self, stufe: str) -> None:
        """Wirft alle wartenden Ereignisse einer Stufe weg (die Stufe wurde abgeschaltet)."""
        arten = self._schema["arten"]
        with self._sperre:
            alle = self._lesen()
            rest = [e for e in alle if (arten.get(e.get("art")) or {}).get("stufe") != stufe]
            if len(rest) != len(alle):
                self._schreiben(rest)

    def leeren(self) -> None:
        """Wirft die ganze Warteschlange weg (Abmelden, Konto geloescht, anderes Konto)."""
        with self._sperre:
            self._schreiben([])

    def _schreiben(self, eintraege: list[dict]) -> None:
        """Ersetzt die Datei durch diese Eintraege (atomar)."""
        text = "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in eintraege)
        atomar_schreiben(self._datei, text.encode("utf8"))

    def _lesen(self) -> list[dict]:
        """Alle gueltigen Eintraege; Unlesbares (halbe Zeile nach Absturz, Muell) faellt weg. Die
        naechste Quittung schreibt die Datei ohne diese Zeilen neu, so heilt sie sich selbst.
        """
        try:
            zeilen = self._datei.read_text(encoding="utf8", errors="replace").splitlines()
        except FileNotFoundError:
            return []
        eintraege = []
        for zeile in zeilen:
            try:
                eintrag = json.loads(zeile)
            except ValueError:
                continue
            if isinstance(eintrag, dict) and type(eintrag.get("nr")) is int:
                eintraege.append(eintrag)
        return eintraege


KENNUNG = re.compile(r"[A-Za-z_][A-Za-z0-9_.\-]{0,39}")


def _kennung(wert: str) -> str:
    """Programmkennung (Ausnahme, Datei, Art) oder "unbekannt"; nie ein Name oder Pfad."""
    sauber = bereinigen(str(wert))[:40]
    return sauber if sauber == str(wert)[:40] and KENNUNG.fullmatch(sauber) else "unbekannt"

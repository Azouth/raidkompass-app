"""Verlauf: Kennzahlen ueber die Kaempfe einer Reihe (Boss, Modus, Spezialisierung, Massstab).

Aufruf von Hand: `python -m raidkompass.verlauf` rechnet ein Beispiel durch.

Der Aufrufer nimmt nur Kaempfe einer Rolle auf, weil Heiler- und Boon-Kills um das Sechsfache
auseinanderliegen. Nur Kills zaehlen; ein Bruch (`patches.json`) trennt die Reihe, gerechnet wird
mit dem neuesten Abschnitt.
"""

from __future__ import annotations

import statistics
from bisect import bisect_left
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from raidkompass.konfig import konfig_datei


@dataclass(frozen=True)
class Punkt:
    """Ein Kampf der Reihe. `datum` ist ISO-Text (UTC), `build` der gW2Build, falls bekannt."""

    datum: str
    wert: float
    erfolg: bool
    build: int | None = None


def grenzen() -> dict:
    """Die Grenzen aus `konfig/app.json` (Abschnitt `verlauf`)."""
    return konfig_datei("app.json")["verlauf"]


def patches_laden() -> list[dict]:
    """Die Marker aus `konfig/patches.json`."""
    return konfig_datei("patches.json")["patches"]


def _gilt_fuer(patch: dict, kategorie: str | None) -> bool:
    """Brueche gelten nur fuer die genannten Kategorien; Balance-Patches fuer alle."""
    if patch.get("art") != "bruch":
        return True
    return kategorie is not None and kategorie in patch.get("kategorien", [])


def _hinter(punkt: Punkt, bruch: dict) -> bool:
    """Liegt der Kampf ab dem Bruch? Der Build zaehlt, wenn beide ihn kennen, sonst das Datum."""
    if punkt.build is not None and bruch.get("build") is not None:
        return punkt.build >= bruch["build"]
    return punkt.datum[:10] >= bruch["datum"]


def abschnitt(punkt: Punkt, patches: Sequence[dict], kategorie: str | None) -> int:
    """Nummer des Abschnitts: wie viele Brueche dieser Kampf schon hinter sich hat."""
    return sum(
        1
        for p in patches
        if p.get("art") == "bruch" and _gilt_fuer(p, kategorie) and _hinter(punkt, p)
    )


def _mittel(werte: Sequence[float]) -> float:
    return statistics.median(werte)


def _trend(werte: Sequence[float], g: dict) -> dict | None:
    """Median der letzten k gegen die k davor (k = min(Fenster, n // 2)); None unter `trend_ab`."""
    n = len(werte)
    if n < g["trend_ab"]:
        return None
    k = min(g["trend_fenster_max"], n // 2)
    neu, alt = _mittel(werte[-k:]), _mittel(werte[-2 * k : -k])
    prozent = (neu - alt) / alt * 100 if alt else None
    if prozent is None or abs(prozent) <= g["trend_gleich_prozent"]:
        richtung = "gleich"
    else:
        richtung = "hoch" if prozent > 0 else "runter"
    return {"k": k, "neu": neu, "alt": alt, "prozent": prozent, "richtung": richtung}


def _band(werte: Sequence[float], g: dict) -> tuple[float, float] | None:
    """25. bis 75. Perzentil der letzten `band_letzte` Werte; None unter `band_ab` Werten."""
    letzte = list(werte[-g["band_letzte"] :])
    if len(letzte) < max(g["band_ab"], 2):
        return None
    viertel = statistics.quantiles(letzte, n=4, method="inclusive")
    return viertel[0], viertel[2]


def berechnen(
    punkte: Sequence[Punkt],
    patches: Sequence[dict] | None = None,
    kategorie: str | None = None,
    g: dict | None = None,
) -> dict:
    """Kennzahlen einer Reihe als JSON-faehiges dict: `punkte`, `anzahl`, `letzter`, `bester`,
    `median`, `band`, `trend`, `patches`, `bruch` (True, wenn Werte wegen eines Bruchs aus der
    Statistik fielen).
    """
    patches = patches_laden() if patches is None else list(patches)
    g = g or grenzen()
    reihe = sorted(punkte, key=lambda p: p.datum)
    nummern = [abschnitt(p, patches, kategorie) for p in reihe]
    neuester = max(nummern, default=0)
    zaehlt = [p.erfolg and n == neuester for p, n in zip(reihe, nummern, strict=True)]
    werte = [p.wert for p, z in zip(reihe, zaehlt, strict=True) if z]
    median_basis = werte[-g["median_letzte"] :]
    sichtbar = []
    if reihe:
        von, bis = reihe[0].datum[:10], reihe[-1].datum[:10]
        sichtbar = [
            {k: p[k] for k in ("datum", "name", "art")}
            for p in patches
            if von <= p["datum"] <= bis and _gilt_fuer(p, kategorie)
        ]
    return {
        "punkte": [
            {"datum": p.datum, "wert": p.wert, "erfolg": p.erfolg, "zaehlt": z, "abschnitt": n}
            for p, z, n in zip(reihe, zaehlt, nummern, strict=True)
        ],
        "anzahl": len(werte),
        "letzter": werte[-1] if werte else None,
        "bester": max(werte) if werte else None,
        "median": _mittel(median_basis) if median_basis else None,
        "band": _band(werte, g),
        "trend": _trend(werte, g),
        "patches": sichtbar,
        "bruch": any(p.erfolg and n < neuester for p, n in zip(reihe, nummern, strict=True)),
    }


class MedianBasis:
    """Vergleichsbasis "gegen Median" fuer viele Kaempfe einer Reihe. Die Kills werden einmal je
    Abschnitt nach Datum sortiert; sonst ginge jeder Kampf die ganze Reihe durch (quadratisch).
    """

    def __init__(
        self,
        punkte: Sequence[Punkt],
        patches: Sequence[dict] | None = None,
        kategorie: str | None = None,
        g: dict | None = None,
    ) -> None:
        self._patches = patches_laden() if patches is None else list(patches)
        self._kategorie = kategorie
        self._g = g or grenzen()
        self._kills: dict[int, list[Punkt]] = defaultdict(list)
        for p in sorted((p for p in punkte if p.erfolg), key=lambda p: p.datum):
            self._kills[abschnitt(p, self._patches, kategorie)].append(p)
        self._daten = {n: [p.datum for p in reihe] for n, reihe in self._kills.items()}

    def vor(self, aktuell: Punkt) -> tuple[float, int] | None:
        """Median der Kills vor einem Kampf und ihre Zahl. Nur Kills im selben Abschnitt mit
        frueherem Datum, hoechstens `median_letzte`; unter `vergleich_min` None.
        """
        nummer = abschnitt(aktuell, self._patches, self._kategorie)
        reihe = self._kills.get(nummer, [])
        bis = bisect_left(self._daten.get(nummer, []), aktuell.datum)
        werte = [p.wert for p in reihe[max(bis - self._g["median_letzte"], 0) : bis]]
        if len(werte) < self._g["vergleich_min"]:
            return None
        return _mittel(werte), len(werte)

    def gegen(self, aktuell: Punkt) -> float | None:
        """Wert des Kampfes in Prozent des Medians der Kills vor ihm (100 = gleich), sonst None."""
        basis = self.vor(aktuell)
        if basis is None or not basis[0]:
            return None
        return aktuell.wert / basis[0] * 100


def median_vor(
    punkte: Sequence[Punkt],
    aktuell: Punkt,
    patches: Sequence[dict] | None = None,
    kategorie: str | None = None,
    g: dict | None = None,
) -> tuple[float, int] | None:
    """`MedianBasis.vor` fuer einen einzelnen Kampf."""
    return MedianBasis(punkte, patches, kategorie, g).vor(aktuell)


def gegen_median(
    punkte: Sequence[Punkt],
    aktuell: Punkt,
    patches: Sequence[dict] | None = None,
    kategorie: str | None = None,
    g: dict | None = None,
) -> float | None:
    """`MedianBasis.gegen` fuer einen einzelnen Kampf."""
    return MedianBasis(punkte, patches, kategorie, g).gegen(aktuell)


def main() -> int:
    """Rechnet eine Beispielreihe durch und druckt das Ergebnis."""
    import json

    punkte = [
        Punkt(f"2026-11-{tag:02d}T20:00:00Z", 30000 + tag * 100, True) for tag in range(1, 12)
    ]
    print(json.dumps(berechnen(punkte, kategorie="Raid"), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

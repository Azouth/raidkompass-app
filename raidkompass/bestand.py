"""Fundorte eines Teils im ganzen Konto, reine Logik ohne Netz: andere Tabs, andere Charaktere,
Bank, Taschen, Ruestkammer. Ein seelengebundenes Teil zaehlt nur fuer den Charakter, an den es
gebunden ist; `bound_to` steht nie in einem Ergebnis. Ein nicht gelesener Ort ist `None`, dann
ist jedes "fehlt" nur "unklar".
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

ORTE = ("tab", "charakter", "bank", "tasche", "armory")
SEELE = "Character"


@dataclass(frozen=True)
class Fundort:
    """Wo ein passendes Teil liegt. `charakter` ist ein Name und gehoert nie in Protokolle."""

    ort: str
    charakter: str | None = None
    tab: int | None = None
    gebunden: bool = False

    def als_dict(self) -> dict:
        """Form im Abgleich-Ergebnis (Vertrag 5, `fundorte`)."""
        return {
            "ort": self.ort,
            "charakter": self.charakter,
            "tab": self.tab,
            "gebunden": self.gebunden,
        }


@dataclass(frozen=True)
class Eintrag:
    """Ein Teil an einem Ort: Eintrag aus `equipment` oder ein belegter Platz (`Stapel`)."""

    teil: dict
    charakter: str | None = None
    tab: int | None = None


@dataclass
class Bestand:
    """Alles, was das Konto hat, je Ort; `None` je Ort heisst nicht gelesen.
    `items`: Item-ID -> Item (fuer "Werte noch waehlbar").
    """

    orte: dict[str, list[Eintrag] | None] = field(default_factory=dict)
    gruende: dict[str, str] = field(default_factory=dict)
    items: Mapping[int, dict] = field(default_factory=dict)

    @property
    def gelesen(self) -> list[str]:
        """Orte, die vollstaendig gelesen sind."""
        return [o for o in ORTE if self.orte.get(o) is not None]

    @property
    def fehlt(self) -> dict[str, str]:
        """Nicht gelesene Orte mit Grund (`recht_fehlt`, `nicht_gelesen`)."""
        return {o: self.gruende.get(o, "nicht_gelesen") for o in ORTE if self.orte.get(o) is None}

    def suchen(self, bedingung: Callable[[dict], bool]) -> list[Fundort]:
        """Fundorte aller Teile, fuer die `bedingung(teil)` gilt, ohne Doppelte."""
        gefunden: list[Fundort] = []
        for ort in ORTE:
            for e in self.orte.get(ort) or []:
                if not bedingung(e.teil):
                    continue
                if ort != "armory" and werte_waehlbar(e.teil, self.items):
                    ort_name = "werte_waehlbar"
                else:
                    ort_name = ort
                fund = Fundort(ort_name, e.charakter, e.tab, e.teil.get("binding") == SEELE)
                if fund not in gefunden:
                    gefunden.append(fund)
        return gefunden


def werte_waehlbar(teil: dict, items: Mapping[int, dict]) -> bool:
    """Ob das Teil noch keine Werte hat, sein Item aber welche zur Wahl anbietet."""
    details = (items.get(teil["id"]) or {}).get("details") or {}
    return bool(details.get("stat_choices")) and not teil.get("stats")


def aus_orten(
    orte: Mapping[str, list[Eintrag] | None], gruende: Mapping[str, str] | None = None
) -> Bestand:
    """Bestand aus fertigen Eintraegen je Ort (`None` = nicht gelesen) und den Gruenden dafuer."""
    return Bestand(dict(orte), dict(gruende or {}))


def _fuer(teil: dict | None, name: str) -> bool:
    """Darf `name` das Teil benutzen? Seelengebunden nur der Charakter, an den es gebunden ist."""
    return teil is not None and (teil.get("binding") != SEELE or teil.get("bound_to") == name)


def _ohne_bound_to(teil: dict) -> dict:
    """Das Teil ohne `bound_to`: der Name eines Charakters gehoert in kein Ergebnis."""
    return {k: v for k, v in teil.items() if k != "bound_to"}


def _plaetze(stapel: list | None, name: str, charakter: str | None) -> list[Eintrag] | None:
    """Belegte Plaetze, die `name` benutzen darf."""
    if stapel is None:
        return None
    return [Eintrag(_ohne_bound_to(s), charakter) for s in stapel if _fuer(s, name)]


def taschen_plaetze(inventar: dict | None) -> list | None:
    """Alle Plaetze aller Taschen eines Inventars (leere Taschen und Plaetze sind null)."""
    if inventar is None:
        return None
    return [s for t in inventar.get("bags") or [] if t for s in t.get("inventory") or []]


def einlesen(
    name: str,
    *,
    vorlagen: list[dict] | None,
    gewaehlt: int | None,
    andere: Mapping[str, list[dict] | None] | None,
    taschen: Mapping[str, dict | None] | None,
    bank: list | None,
    gemeinsam: list | None,
    armory: list[dict] | None,
    items: Mapping[int, dict],
    gruende: Mapping[str, str] | None = None,
) -> Bestand:
    """Bestand fuer den Charakter `name` aus den Antworten der GW2-API (`None` = nicht gelesen). Der
    gewaehlte Tab in `vorlagen` ist kein Fundort, er wird verglichen; `gruende` nennt je
    fehlendem Ort den Grund.
    """
    orte: dict[str, list[Eintrag] | None] = {}
    if vorlagen is None:
        orte["tab"] = None
    else:
        orte["tab"] = [
            Eintrag(_ohne_bound_to(t), name, v["tab"])
            for v in vorlagen
            if v["tab"] != gewaehlt
            for t in v["equipment"]
        ]
    if andere is None or any(v is None for v in andere.values()):
        orte["charakter"] = None
    else:
        # Seelengebunden in der Vorlage eines anderen heisst: an ihn gebunden.
        orte["charakter"] = [
            Eintrag(_ohne_bound_to(t), wer, v["tab"])
            for wer, liste in andere.items()
            for v in liste
            for t in v["equipment"]
            if t.get("binding") != SEELE
        ]
    orte["bank"] = _plaetze(bank, name, None)
    inhalt = (
        None if taschen is None else {wer: taschen_plaetze(inv) for wer, inv in taschen.items()}
    )
    if inhalt is None or gemeinsam is None or any(v is None for v in inhalt.values()):
        orte["tasche"] = None
    else:
        orte["tasche"] = [e for wer, s in inhalt.items() for e in _plaetze(s, name, wer)]
        orte["tasche"] += _plaetze(gemeinsam, name, None)
    orte["armory"] = None if armory is None else [Eintrag({"id": a["id"]}) for a in armory]
    return Bestand(orte, dict(gruende or {}), items)

"""arcdps-Teil der Api: prueft, was aus JavaScript kommt, und reicht es an `ArcdpsAblauf` weiter.
Alles andere als bekannte Werte ist `ungueltig`.
"""

from __future__ import annotations

from raidkompass import arcdps_einrichten
from raidkompass.app.arcdps_ablauf import ArcdpsAblauf, wahl_ok
from raidkompass.app.betrieb import Betrieb, ohne_ausnahme

UNGUELTIG = {"fehler": "ungueltig"}


def _kennung_ok(lauf: object) -> bool:
    """Nur die feste Form einer Laufkennung (Ordnername) kommt aus JavaScript herein."""
    return isinstance(lauf, str) and bool(arcdps_einrichten.LAUFNAME.fullmatch(lauf))


class ArcdpsApi:
    """Mixin; die nutzende Klasse setzt `_betrieb` und `_arcdps`. Der Ablauf entsteht beim Anlegen
    der Api, nicht beim ersten Aufruf: pywebview startet jeden Aufruf in eigenem Thread, sonst
    gaebe es zwei Ablaeufe mit je eigener Sperre.
    """

    _betrieb: Betrieb
    _arcdps: ArcdpsAblauf

    def _arcdps_takt(self) -> None:
        """Aufgabe des Hintergrund-Takts: die Automatik des aktuellen Ablaufs (austauschbar)."""
        self._arcdps.automatik()

    @ohne_ausnahme
    def arcdps_plan(self, anzeige=None, profil=None, online=False) -> dict:
        """Plan fuer "Fuer mich einrichten"; ohne `anzeige` gilt die Vorauswahl. `online` True fragt
        die Quellen (nur nach einem Klick oder in der Einfuehrung).
        """
        if not wahl_ok(anzeige, profil, anzeige_noetig=False) or not isinstance(online, bool):
            return UNGUELTIG
        return self._arcdps.plan(anzeige, profil, online)

    @ohne_ausnahme
    def arcdps_einstellungen_uebernehmen(self) -> dict:
        """Empfohlene arcdps-Einstellungen uebernehmen, ohne Download (Reiter Addons)."""
        return self._arcdps.einstellungen_uebernehmen()

    @ohne_ausnahme
    def arcdps_einrichten(self, anzeige, profil=None) -> dict:
        """Startet die Einrichtung mit der Wahl der Boon-Tabelle; Stand ueber `arcdps_stand`."""
        if not wahl_ok(anzeige, profil, anzeige_noetig=True):
            return UNGUELTIG
        return self._arcdps.einrichten(anzeige, profil)

    @ohne_ausnahme
    def arcdps_stand(self) -> dict:
        """Laufende Phase oder Ergebnis der letzten Einrichtung."""
        return self._arcdps.stand()

    @ohne_ausnahme
    def arcdps_rueckgaengig(self, lauf, bestaetigt=False) -> dict:
        """Neuesten Lauf `lauf` (Kennung) zuruecknehmen; `bestaetigt` nach der Rueckfrage."""
        if not _kennung_ok(lauf) or not isinstance(bestaetigt, bool):
            return UNGUELTIG
        return self._arcdps.rueckgaengig(lauf, bestaetigt)

    @ohne_ausnahme
    def arcdps_alles_zurueck(self, lauf, bestaetigt=False) -> dict:
        """Nimmt alle Laeufe zurueck (Stand vor der Einrichtung); `lauf` = Kennung des neuesten.
        Ohne `bestaetigt` nur die Vorschau; nichts wird geschrieben.
        """
        if not _kennung_ok(lauf) or not isinstance(bestaetigt, bool):
            return UNGUELTIG
        return self._arcdps.rueckgaengig(lauf, bestaetigt, alle=True)

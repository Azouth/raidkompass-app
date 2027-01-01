"""Reiter Addons: Spielordner, gemeinsamer Log-Ordner, Aussehen im Spiel. Schreiben in eine
`arcdps.ini` geht nur ueber `ArcdpsAblauf.ini_aendern` (je Ordner Sicherung und Rueckgaengig, nie
bei laufendem Spiel). JavaScript schickt nur Kennungen, die einzige Pfad-Eingabe ist der
Speicherort; zurueck gehen gekuerzte Pfade.
"""

from __future__ import annotations

import threading
from pathlib import Path

from raidkompass import (
    arcdps_farben,
    arcdps_ini,
    arcdps_plan,
    einstellungen,
    guides,
    gw2_ordner,
    log_ordner,
    symbole,
)
from raidkompass.app.arcdps_ablauf import EINSTELLUNG, LOG_SCHLUESSEL, ArcdpsAblauf, pfad_anzeige
from raidkompass.app.betrieb import Betrieb, ohne_ausnahme
from raidkompass.arcdps_einrichten import schreibprobe
from raidkompass.gw2_ordner import Spielordner, normiert, ordner_id
from raidkompass.konfig import Konfig, konfig_datei
from raidkompass.log_waechter import log_dateien

UNGUELTIG = {"fehler": "ungueltig"}
FARBEN = "arcdps_farben"


def _kennung_ok(wert: object) -> bool:
    """Nur die feste Form einer Ordner-Kennung kommt aus JavaScript herein."""
    return isinstance(wert, str) and bool(gw2_ordner.KENNUNG.fullmatch(wert))


def _log_pfad(wert: str):
    """Wunsch fuer `ArcdpsAblauf.ini_aendern`: nur der Log-Pfad in `[session]`."""
    return lambda o, inis: (("session", LOG_SCHLUESSEL, wert),)


class AddonsApi:
    """Mixin; die nutzende Klasse setzt `_konfig`, `_betrieb`, `_arcdps`, `_dienst` und `_fenster`
    und hat `_spiel_dialog`, `_ordner_dialog`, `_neu_abtasten` (`SystemApi`) und
    `_symbole_zugang` (`BewertungApi`).
    """

    _konfig: Konfig
    _betrieb: Betrieb
    _arcdps: ArcdpsAblauf

    # ---------------------------------------------------------------- Stand

    @ohne_ausnahme
    def addons_stand(self) -> dict:
        """Log-Ordner und Aussehen (Vorlagen mit Vorschau, aktuelle Wahl) fuer den Reiter Addons.
        Die Ordnerzeilen liefert `arcdps_plan`, weil sie am Plan haengen.
        """
        liste = self._arcdps.spielordner()
        return {
            "log": self._log_anzeige(liste),
            "aussehen": self._aussehen(liste),
            "golem": self._golem(),
        }

    def _golem(self) -> dict:
        """Boons und Zustaende fuer den Test-Golem, je mit `symbol`; `symbole` sind die Bilder aus
        dem Cache (Schluessel -> data:-Adresse), Fehlendes fragt die Seite nach.
        """
        uebung = guides.uebung_laden(guides.TEST_GOLEM)
        listen = {s["id"]: symbole.mit_symbol(s.get("liste", [])) for s in uebung["schritte"]}
        return {
            "slug": guides.TEST_GOLEM,
            "boons": listen.get("boons", []),
            "zustaende": listen.get("zustaende", []),
            "symbole": self._symbole_zugang().daten_uris(guides.listen_symbole(uebung)),
        }

    def _log_anzeige(self, liste: list[Spielordner]) -> dict:
        """Speicherort (gekuerzt), ob Standard, Zahl der Logs; abweichende Ordner und Ordner ohne
        ini je mit Kennung und Art."""
        stand = self._arcdps.log_stand(liste)
        unterordner = konfig_datei("app.json")["spiel"]["logs_unterordner"]
        logs = stand.basis / unterordner if stand.basis else None
        nach_id = {o.id: o for o in liste}
        return {
            "pfad": pfad_anzeige(stand.basis) if stand.basis else None,
            "endung": unterordner,
            "standard": stand.ist_standard,
            "gewaehlt": stand.woher == "einstellung",
            "anzahl": len(log_dateien(logs)) if logs and logs.is_dir() else 0,
            "abweichend": [
                {"id": i, "art": nach_id[i].art, "pfad": pfad_anzeige(nach_id[i].pfad)}
                for i in stand.abweichend
            ],
            "ohne_ini": [
                {"id": o.id, "art": o.art}
                for o in liste
                if o.aktiv and o.da and stand.je_ordner.get(o.id) is None
            ],
        }

    def _aussehen(self, liste: list[Spielordner]) -> dict:
        """Farbvorlagen mit Vorschau, die Vorlage im zuletzt gespielten Ordner, Boon-Table-Wahl."""
        kfg = konfig_datei("arcdps_farben.json")
        ziele = [o for o in liste if o.aktiv and o.da]
        ini = None
        if ziele and (pfad := gw2_ordner.ini_von(ziele[0].pfad)):
            ini = arcdps_ini.lesen(pfad)
        eingestellt = einstellungen.laden(self._konfig.daten_ordner)
        anzeige = eingestellt.get(EINSTELLUNG)
        return {
            "vorlagen": [
                {"id": v, "vorschau": arcdps_farben.vorschau(v, kfg)}
                for v in arcdps_farben.vorlagen(kfg)
            ],
            "aktuell": arcdps_farben.aktuelle(ini, kfg),
            "gewaehlt": eingestellt.get(FARBEN),
            "anzeige": anzeige if anzeige in arcdps_plan.ANZEIGEN else None,
        }

    # ---------------------------------------------------------------- Spielordner

    @ohne_ausnahme
    def spielordner_hinzufuegen(self) -> dict:
        """Nimmt einen Spielordner von Hand dazu: gewaehlt wird die Programmdatei, weil ein
        Ordnerdialog keine Dateien zeigt. Anderer Dateiname: `kein_spiel`. Gibt nur Kennung und
        "schon bekannt" zurueck, keinen Pfad.
        """
        if self._fenster is None:
            return {"fehler": "nicht_verfuegbar"}
        datei = self._spiel_dialog()
        if datei is None:
            return {"ok": False, "grund": "abgebrochen"}
        exe = konfig_datei("app.json")["spiel"]["exe"]
        if datei.name.lower() != exe.lower() or not datei.is_file():
            return {"ok": False, "grund": "kein_spiel"}
        pfad = datei.parent
        daten = self._konfig.daten_ordner
        eingestellt = einstellungen.laden(daten)
        schon_da = any(o.id == ordner_id(pfad) for o in self._arcdps.spielordner())
        hand = [w for w in eingestellt.get("spiele_hand") or [] if normiert(w) != normiert(pfad)]
        aus = [w for w in eingestellt.get("spiele_aus") or [] if normiert(w) != normiert(pfad)]
        einstellungen.setzen(daten, "spiele_hand", [*hand, str(pfad)])
        einstellungen.setzen(daten, "spiele_aus", aus)
        self._neu_abtasten()
        return {"ok": True, "id": ordner_id(pfad), "schon_da": schon_da}

    def _spielordner(self, kennung: str) -> Spielordner | None:
        """Der Spielordner mit dieser Kennung aus der Liste, sonst None."""
        return next((o for o in self._arcdps.spielordner() if o.id == kennung), None)

    @ohne_ausnahme
    def spielordner_umschalten(self, kennung, an) -> dict:
        """Haken "Einrichten" eines Ordners setzen oder entfernen (`spiele_aus`)."""
        if not _kennung_ok(kennung) or not isinstance(an, bool):
            return UNGUELTIG
        ordner = self._spielordner(kennung)
        if ordner is None:
            return {"fehler": "unbekannt"}
        daten = self._konfig.daten_ordner
        aus = [
            w
            for w in einstellungen.laden(daten).get("spiele_aus") or []
            if isinstance(w, str) and normiert(w) != normiert(ordner.pfad)
        ]
        einstellungen.setzen(daten, "spiele_aus", aus if an else [*aus, str(ordner.pfad)])
        self._neu_abtasten()
        return {"ok": True}

    @ohne_ausnahme
    def spielordner_entfernen(self, kennung) -> dict:
        """Einen von Hand hinzugefuegten Ordner wieder aus der Liste nehmen (nur `hand`)."""
        if not _kennung_ok(kennung):
            return UNGUELTIG
        ordner = self._spielordner(kennung)
        if ordner is None or ordner.quelle != gw2_ordner.EINSTELLUNG:
            return {"fehler": "unbekannt"}
        daten = self._konfig.daten_ordner
        hand = [
            w
            for w in einstellungen.laden(daten).get("spiele_hand") or []
            if isinstance(w, str) and normiert(w) != normiert(ordner.pfad)
        ]
        einstellungen.setzen(daten, "spiele_hand", hand)
        self._neu_abtasten()
        return {"ok": True}

    # ---------------------------------------------------------------- Log-Ordner

    @ohne_ausnahme
    def log_ordner_durchsuchen(self) -> dict:
        """Ordner-Dialog fuer den Speicherort; gibt den Pfad gekuerzt fuers Eingabefeld zurueck.
        Geschrieben wird erst mit "Uebernehmen" (`log_ordner_setzen`).
        """
        if self._fenster is None:
            return {"fehler": "nicht_verfuegbar"}
        pfad = self._ordner_dialog()
        if pfad is None:
            return {"ok": False, "grund": "abgebrochen"}
        return {"ok": True, "pfad": pfad_anzeige(log_ordner.ohne_unterordner(pfad))}

    @ohne_ausnahme
    def log_ordner_setzen(self, text) -> dict:
        """Prueft den Speicherort aus dem Eingabefeld und schreibt ihn in alle angehakten Ordner.
        Fehler als Code (`pfad_ungueltig`, `pfad_netz`, `pfad_im_spiel`, `ordner_fehlt`,
        `keine_schreibrechte`); `hinweise` kann `onedrive` enthalten.
        """
        liste = self._arcdps.spielordner()
        try:
            basis, hinweise = log_ordner.pruefen(text, Path.home(), [o.pfad for o in liste])
            log_ordner.beschreibbar(basis, schreibprobe)
        except log_ordner.PfadFehler as fehler:
            return {"fehler": fehler.code}
        stand = self._arcdps.log_stand(liste)
        if log_ordner.gleich(basis, stand.standard):
            return self._log_schreiben(liste, None) | {"hinweise": hinweise}
        return self._log_schreiben(liste, basis) | {"hinweise": hinweise}

    @ohne_ausnahme
    def log_ordner_standard(self) -> dict:
        """Speicherort zurueck auf den Standard unter Dokumente (Wert in der ini leer)."""
        return self._log_schreiben(self._arcdps.spielordner(), None)

    @ohne_ausnahme
    def log_ordner_angleichen(self) -> dict:
        """Abweichende Ordner auf den gemeinsamen Speicherort stellen ("Beide hier speichern")."""
        liste = self._arcdps.spielordner()
        stand = self._arcdps.log_stand(liste)
        if stand.basis is None:
            return {"fehler": log_ordner.FEHLT}
        wert = log_ordner.ini_wert(stand.basis, stand.standard)
        ziele = [o for o in liste if o.id in stand.abweichend]
        antwort = self._arcdps.ini_aendern(ziele, _log_pfad(wert))
        if "fehler" not in antwort:
            self._alte_einlesen(stand, set(antwort["geaendert"]))
            self._neu_abtasten()
        return antwort

    def _log_schreiben(self, liste: list[Spielordner], basis: Path | None) -> dict:
        """Schreibt den Speicherort (None = Standard) in alle angehakten Ordner und merkt ihn.
        Ordner vor dem ersten Spielstart haben noch keine ini und folgen beim Einrichten.
        """
        stand = self._arcdps.log_stand(liste)
        wert = "" if basis is None else log_ordner.ini_wert(basis, stand.standard)
        ziele = [o for o in liste if o.aktiv and o.da]
        antwort = self._arcdps.ini_aendern(ziele, _log_pfad(wert))
        if "fehler" in antwort or antwort.get("fehler_code"):
            return antwort
        einstellungen.setzen(
            self._konfig.daten_ordner, "log_ordner", str(basis) if basis is not None else None
        )
        self._alte_einlesen(stand, set(antwort["geaendert"]))
        self._neu_abtasten()
        return antwort

    def _alte_einlesen(self, stand: log_ordner.LogStand, geaendert: set[str]) -> None:
        """Liest Logs aus Ordnern, die bisher woanders speicherten, einmal im Hintergrund ein. Der
        bisher gelesene Ordner ist schon eingelesen; Dateien werden nie verschoben.
        """
        if self._dienst is None:
            return
        unterordner = konfig_datei("app.json")["spiel"]["logs_unterordner"]
        alte = {
            normiert(b): b
            for i, b in stand.je_ordner.items()
            if i in geaendert and i in stand.abweichend and b is not None
        }
        for basis in alte.values():
            ordner = basis / unterordner
            if ordner.is_dir():
                threading.Thread(
                    target=self._dienst.ordner_einlesen, args=(ordner,), daemon=True
                ).start()

    # ---------------------------------------------------------------- Aussehen

    @ohne_ausnahme
    def aussehen_uebernehmen(self, farbe, anzeige) -> dict:
        """Schreibt Farbvorlage und Boon-Table-Anzeige in alle angehakten Ordner. `ausgelassen`
        zaehlt Farbbloecke, die fehlen oder eine andere Laenge haben (andere arcdps-Fassung).
        """
        kfg = konfig_datei("arcdps_farben.json")
        erlaubt = [*arcdps_farben.vorlagen(kfg), arcdps_farben.NICHT_AENDERN]
        if farbe not in erlaubt or anzeige not in arcdps_plan.ANZEIGEN:
            return UNGUELTIG
        daten = self._konfig.daten_ordner
        einstellungen.setzen(daten, FARBEN, farbe)
        einstellungen.setzen(daten, EINSTELLUNG, anzeige)
        ausgelassen: list[str] = []

        def wunsch(o: Spielordner, inis: dict) -> tuple:
            schritte, fehlt = arcdps_farben.aenderungen(farbe, inis.get("arcdps"), kfg)
            ausgelassen.extend(fehlt)
            return schritte

        ziele = [o for o in self._arcdps.spielordner() if o.aktiv and o.da]
        antwort = self._arcdps.ini_aendern(ziele, wunsch, anzeige)
        return antwort | {"ausgelassen": len(ausgelassen)}

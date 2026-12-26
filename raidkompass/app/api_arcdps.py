"""arcdps-Teil der Api: zeigen, einrichten, zuruecknehmen, je Spielordner mit eigenem Lauf. Pfade
gehen nie nach JavaScript, Ausnahmen nur als Code `unerwartet`. Quellen fragt die App erst nach
bewusster Aktion; meldet der Server `arcdps_einrichten: false`, startet nichts (Rueckgaengig geht
immer). Die Automatik schreibt nach dem ersten Spielstart die ini hoechstens einmal.
"""

from __future__ import annotations

import dataclasses
import re
import threading
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from kern.windows import dateiversion

from raidkompass import (
    arcdps_einrichten,
    arcdps_ini,
    arcdps_lage,
    arcdps_plan,
    einrichtung,
    einstellungen,
    gw2_ordner,
    log_ordner,
)
from raidkompass.app.arcdps_laden import Lader
from raidkompass.app.betrieb import UNERWARTET, Betrieb, ohne_ausnahme
from raidkompass.arcdps_lage import VersionsLeser
from raidkompass.arcdps_quellen import QuellInfo, konfig_laden
from raidkompass.gw2_ordner import Spielordner
from raidkompass.konfig import konfig_datei

EINSTELLUNG = "arcdps_anzeige"
AUTOMATIK = "arcdps_automatik"
INI_FEHLT = "ini_fehlt"
LAEUFT_SCHON = "laeuft_schon"
ABGESCHALTET = arcdps_einrichten.ABGESCHALTET
AUTOMATIK_LAEUFT = "automatik_laeuft"
VERALTET = "veraltet"
UNGUELTIG = {"fehler": "ungueltig"}
UNVERAENDERT = "unveraendert"
LOG_SCHLUESSEL = "boss_encounter_path"
# Zustand je Ordnerzeile (Pill auf der Seite, Texte `arcdps.ordner_stand.<zustand>`).
AUS, ORDNER_FEHLT, FEHLT, UPDATE, OFFEN, FAST, FERTIG, NEXUS, WOANDERS, ABGELEHNT = (
    "aus",
    "ordner_fehlt",
    "fehlt",
    "update",
    "offen",
    "fast",
    "eingerichtet",
    "nexus",
    "woanders",
    "abgelehnt",
)
# Versionen kommen aus fremden DLLs und Release-Tags; nach JavaScript geht nur diese Form.
VERSION = re.compile(r"v?\d[\d.]{0,30}")
# Zeit eines gesicherten Laufs, wie `arcdps_einrichten` sie ins Protokoll schreibt.
ZEIT = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d")


def _version(text: str | None) -> str | None:
    """Version fuer die Oberflaeche oder None (nie ein beliebiger Text aus einer fremden Datei)."""
    return text if isinstance(text, str) and VERSION.fullmatch(text) else None


def _schritte(schritte) -> list[dict]:
    """Teil, Art und Versionen je Schritt; das Ziel (ein Pfad) bleibt in Python."""
    return [
        {"teil": s.teil, "art": s.art, "alt": _version(s.alt), "neu": _version(s.neu)}
        for s in schritte
    ]


def pfad_anzeige(pfad: Path) -> str:
    """Pfad fuer die Anzeige; der eigene Benutzerordner wird zu "Benutzerordner", damit kein
    Windows-Name in Bildschirmfotos landet."""
    try:
        return str(Path(log_ordner.ANZEIGE_BENUTZER) / pfad.relative_to(Path.home()))
    except ValueError:
        return str(pfad)


def _datum(zeit: float) -> str | None:
    """Zeitstempel als Datum (JJJJ-MM-TT) fuer "Zuletzt gespielt"; 0 heisst unbekannt."""
    return datetime.fromtimestamp(zeit).strftime("%Y-%m-%d") if zeit > 0 else None


def einmal_laden(laden: Callable[[QuellInfo, Path], Path]) -> Callable[[QuellInfo, Path], Path]:
    """Lader, der jeden Teil (gleicher Hash) nur einmal aus dem Netz holt. Fuer den naechsten Ordner
    legt er die gemerkten Bytes in dessen Ladeordner; die Einrichtung prueft sie dort wie jeden
    Download erneut gegen den Hash.
    """
    gemerkt: dict[tuple[str, str], bytes] = {}

    def huelle(info: QuellInfo, ordner: Path) -> Path:
        schluessel = (info.teil, info.hash)
        if schluessel in gemerkt:
            ziel = ordner / info.datei
            ziel.write_bytes(gemerkt[schluessel])
            return ziel
        pfad = laden(info, ordner)
        gemerkt[schluessel] = pfad.read_bytes()
        return pfad

    return huelle


def _kein_laden(info: QuellInfo, ordner: Path) -> Path:
    """Lader fuer Plaene ohne Downloads (`nur_ini`); ein Aufruf waere ein Programmfehler."""
    raise RuntimeError("nur_ini plant keine Downloads")


def profile() -> tuple[str, dict]:
    """(Standardprofil, Profile) aus `arcdps_vorlage.json`; ein neues Profil ist nur Konfig."""
    vorlage = konfig_datei("arcdps_vorlage.json")
    return vorlage["standard_profil"], vorlage["profile"]


class ArcdpsAblauf:
    """Plan, Einrichten (im Thread), Stand und Rueckgaengig fuer eine App. `lader`, `version`,
    `spiel_laeuft` und andere sind fuer Tests austauschbar.
    """

    def __init__(
        self,
        daten: Path,
        betrieb: Betrieb,
        lader: Lader | None = None,
        version: VersionsLeser = dateiversion,
        spiel_laeuft: Callable[[], bool] | None = None,
        umgebung: dict | None = None,
        alle: Callable[[dict], list[Spielordner]] = gw2_ordner.alle,
        dokumente: Callable[[], Path | None] = gw2_ordner.dokumente_ordner,
    ):
        self._daten = Path(daten)
        self._betrieb = betrieb
        self._lader_obj = lader
        self._version = version
        self._spiel_laeuft = spiel_laeuft
        self._umgebung = umgebung
        # Die Konfig aendert sich zur Laufzeit nicht; einmal gelesen und geprueft reicht.
        self._kfg = konfig_laden(umgebung)
        self._alle = alle
        self._dokumente = dokumente
        # Eine Sperre fuer Stand und Vormerkung, auch ueber verschachtelte Aufrufe hinweg
        # (`rueckgaengig` vergisst die Vormerkung, waehrend es die Sperre haelt).
        self._sperre = threading.RLock()
        self._stand: dict = {"laeuft": False}
        # Beendete Laeufe der Automatik: die Komponente sieht am Zaehler, dass sie neu planen soll;
        # die Meldung eines Erfolgs holt der Puls einmal ab.
        self._automatik_laeufe = 0
        self._automatik_meldung = False

    # ---------------------------------------------------------------- Bausteine

    def _lader(self) -> Lader:
        """Der Lader; erst beim ersten Bedarf angelegt (er haelt die GitHub-Antworten 10 min)."""
        if self._lader_obj is None:
            self._lader_obj = Lader(self._kfg, self._version)
        return self._lader_obj

    def spielordner(self) -> list[Spielordner]:
        """Alle Spielordner (zuletzt gespielter zuerst) mit Haken und ob sie da sind."""
        return self._alle(einstellungen.laden(self._daten))

    def _ordner(self, o: Spielordner) -> gw2_ordner.Ordner:
        """Orte eines Spielordners; den Ordner selbst nur, wenn das Einrichten dort schreiben darf,
        damit der Plan zeigt, was der Knopf tut.
        """
        ordner = gw2_ordner.ordner_fuer(o)
        return dataclasses.replace(
            ordner, spiel=arcdps_einrichten.spielordner(ordner, self._umgebung)
        )

    def _ziele(self, liste: list[Spielordner] | None = None) -> list[Spielordner]:
        """Angehakte, vorhandene Spielordner: dort plant und richtet "Jetzt einrichten" ein."""
        return [o for o in (self.spielordner() if liste is None else liste) if o.aktiv and o.da]

    def log_stand(self, liste: list[Spielordner] | None = None) -> log_ordner.LogStand:
        """Gemeinsamer Log-Ordner und wie jeder Spielordner dazu steht (nur lesend)."""
        liste = self.spielordner() if liste is None else liste
        return log_ordner.lesen(liste, einstellungen.laden(self._daten), self._dokumente())

    def _log_wunsch(self, o: Spielordner, stand: log_ordner.LogStand) -> tuple:
        """Log-Pfad, den das Einrichten in `o` mitschreibt, sonst (). Nur bei eigenem Speicherort
        und wenn alle anderen Ordner mit ini schon dort speichern.
        """
        if stand.basis is None or stand.ist_standard or set(stand.abweichend) - {o.id}:
            return ()
        return (("session", LOG_SCHLUESSEL, log_ordner.ini_wert(stand.basis, stand.standard)),)

    def _plan(self, o, anzeige, profil, quellen, stand) -> arcdps_plan.Plan:
        """Plan fuer einen Spielordner, mit dem Log-Pfad als Wunsch, wo er mitgeht."""
        return arcdps_plan.fuer_ordner(
            self._ordner(o),
            quellen,
            anzeige,
            self._version,
            self._kfg,
            profil,
            wunsch=self._log_wunsch(o, stand),
        )

    def _vorauswahl(self, ziele: list[Spielordner]) -> str:
        """Letzte Wahl des Mitglieds, sonst der zuletzt gespielte Ordner."""
        gemerkt = einstellungen.laden(self._daten).get(EINSTELLUNG)
        if gemerkt in arcdps_plan.ANZEIGEN:
            return gemerkt
        if not ziele:
            return UNVERAENDERT
        return arcdps_plan.anzeige_vorauswahl(arcdps_lage.ini_inhalte(self._ordner(ziele[0])))

    def _alt_id(self) -> str | None:
        """Ordner der alten Laeufe ohne `spiel_id` (Schema 1), einmal gemerkt: der von Hand
        gewaehlte, sonst der zuletzt gespielte aktive.
        """
        eingestellt = einstellungen.laden(self._daten)
        gemerkt = eingestellt.get("arcdps_alt_spiel_id")
        if gemerkt:
            return gemerkt
        alte = [
            lauf
            for lauf in arcdps_einrichten.laeufe(self._daten, self._kfg)
            if lauf["spiel_id"] is None and lauf["status"] != arcdps_einrichten.DEFEKT
        ]
        ziele = self._ziele(self._alle(eingestellt))
        if not alte or not ziele:
            return None
        einstellungen.setzen(self._daten, "arcdps_alt_spiel_id", ziele[0].id)
        return ziele[0].id

    def laeufe(self) -> dict:
        """{letzter_lauf, laeufe}: zuruecknehmbare Laeufe, neuester zuerst, ohne Pfade. `kennung`
        ist der Ordnername (Mikrosekunden plus Zufall), damit die Seite beim Zuruecknehmen genau
        ihren Lauf nennt.
        """
        laeufe = [
            {
                "kennung": lauf["name"],
                "zeit": lauf["zeit"] if lauf["zeit"] and ZEIT.fullmatch(lauf["zeit"]) else None,
                "status": lauf["status"],
                "teile": lauf["teile"],
                "ordner": lauf["spiel_id"],
            }
            for lauf in arcdps_einrichten.laeufe(self._daten, self._kfg, alt_id=self._alt_id())
        ]
        return {"letzter_lauf": laeufe[0] if laeufe else None, "laeufe": laeufe}

    @staticmethod
    def _logs_an(ordner: gw2_ordner.Ordner) -> bool:
        """Ist der Log-Schalter der `arcdps.ini` an? Die Seite zeigt "Fertig" nur dann."""
        ini = ordner.arcdps_konfig
        daten = arcdps_ini.lesen(ini) if ini else None
        return einrichtung.log_schalter(daten, konfig_datei("einrichtung.json")) is True

    def _melden(self, ergebnis: str, grund: str | None) -> None:
        """Check neu pruefen lassen und das Ereignis `arcdps_einrichtung` anlegen."""
        self._betrieb.einrichtung_faellig()
        daten = {"ergebnis": ergebnis} | ({"grund": grund} if grund else {})
        self._betrieb.ereignisse.ereignis("arcdps_einrichtung", **daten)

    # ---------------------------------------------------------------- Ablauf

    def _zeile(self, o: Spielordner, plan: arcdps_plan.Plan | None, online: bool, stand) -> dict:
        """Ordnerzeile fuer die Seite: Kennung, Art, gekuerzter Pfad, Daten, Zustand, Code."""
        zeile = {
            "id": o.id,
            "art": o.art,
            "pfad": pfad_anzeige(o.pfad),
            "zuletzt": _datum(o.zuletzt),
            "aktiv": o.aktiv,
            "version": _version(plan.arcdps_version) if plan else None,
            "zustand": AUS,
            "code": None,
        }
        if not o.da:
            zeile["zustand"] = ORDNER_FEHLT
        elif plan is None:
            zeile["zustand"] = AUS
        elif plan.abgelehnt:
            zeile |= {"zustand": ABGELEHNT, "code": plan.abgelehnt}
        else:
            zeile["zustand"] = self._zustand(o, plan, online, stand)
        return zeile

    def _zustand(self, o: Spielordner, plan: arcdps_plan.Plan, online: bool, stand) -> str:
        """Zustand eines angehakten Ordners ohne Ablehnung (Plan Addons 4, Pill der Zeile)."""
        if "nexus_bibliothek" in plan.hinweise:
            return NEXUS
        if not plan.arcdps_version:
            return FEHLT
        if online and any(s.art != arcdps_plan.INI for s in plan.schritte):
            return UPDATE
        logs_an = self._logs_an(self._ordner(o))
        if INI_FEHLT in plan.hinweise and not logs_an:
            return FAST
        if not logs_an or (online and plan.schritte):
            return OFFEN
        return WOANDERS if o.id in stand.abweichend else FERTIG

    def _lokal(self, o: Spielordner, plan: arcdps_plan.Plan) -> arcdps_plan.Plan:
        """Stand auf dem PC ohne Quellen: Hinweise und Version, keine Schritte. `quelle_fehlt` ist
        hier keine Ablehnung.
        """
        if plan.abgelehnt not in (None, arcdps_plan.QUELLE_FEHLT):
            return plan
        lage = arcdps_lage.lesen(o.pfad, self._version)
        version = lage.arcdps_kopien[0][1] if lage.arcdps_kopien else None
        return arcdps_plan.Plan(hinweise=plan.hinweise, arcdps_version=version)

    def plan(self, anzeige: str | None, profil: str | None, online: bool = False) -> dict:
        """Was "Fuer mich einrichten" jetzt taete (nur lesend; `online` laedt die Quellenangaben).
        Je Spielordner eine Zeile in `ordner`; ohne `online` steht `lokal` True und es gibt keine
        Schritte. Abgeschaltet gilt `online` als False.
        """
        if online and not self._betrieb.zugang.arcdps_einrichten:
            return {**self.plan(anzeige, profil), "lokal": False, "abgelehnt": ABGESCHALTET}
        liste = self.spielordner()
        ziele = self._ziele(liste)
        anzeige = anzeige or self._vorauswahl(ziele)
        standard, alle_profile = profile()
        stand = self.log_stand(liste)
        quellen = self._lader().quellen_lesen() if online and ziele else {}
        plaene = {o.id: self._plan(o, anzeige, profil, quellen, stand) for o in ziele}
        if not online:
            plaene = {o.id: self._lokal(o, plaene[o.id]) for o in ziele}
        gut = [(o, plaene[o.id]) for o in ziele if not plaene[o.id].abgelehnt]
        abgelehnt = None
        if not ziele:
            abgelehnt = arcdps_einrichten.SPIEL_FEHLT
        elif not gut:
            abgelehnt = plaene[ziele[0].id].abgelehnt
        lokal = not online and abgelehnt is None
        schritte = [s for _, p in gut for s in p.schritte]
        # Die Automatik verspricht die Karte nur, wenn sie jeden wartenden Ordner uebernimmt.
        gemerkt = self._vorgemerkt()
        warten = [o for o, p in gut if INI_FEHLT in p.hinweise]
        return {
            "lokal": lokal,
            "abgelehnt": abgelehnt,
            "hinweise": list(dict.fromkeys(h for _, p in gut for h in p.hinweise)),
            "schritte": list({tuple(d.values()): d for d in _schritte(schritte)}.values()),
            "log_mit": any(_log_mit(s) for s in schritte),
            "arcdps_version": _version(gut[0][1].arcdps_version) if gut else None,
            "anzeige": anzeige,
            "profil": profil or standard,
            "profile": list(alle_profile),
            "laeuft": self.stand()["laeuft"],
            "logs_an": bool(gut) and all(self._logs_an(self._ordner(o)) for o, _ in gut),
            "einstellungen": self._einstellungen([o for o, _ in gut]),
            "automatik": bool(warten) and all(o.id in gemerkt for o in warten),
            "automatik_laeufe": self.stand()["automatik_laeufe"],
            "ordner": [self._zeile(o, plaene.get(o.id), online, stand) for o in liste],
            **self.laeufe(),
        }

    def einrichten(self, anzeige: str, profil: str | None) -> dict:
        """Startet die Einrichtung im Hintergrund; ein zweiter Start ergibt `laeuft_schon` (die
        Seite schaut dann dem laufenden zu, auch einem der Automatik). Abgeschaltet startet
        nichts (Modultext).
        """
        if not self._betrieb.zugang.arcdps_einrichten:
            return {"fehler": ABGESCHALTET}
        if self._belegen({"phase": "pruefen", "teil": None, "prozent": 0}) is None:
            return {"fehler": LAEUFT_SCHON}
        einstellungen.setzen(self._daten, EINSTELLUNG, anzeige)
        threading.Thread(
            target=self._lauf, args=(anzeige, profil), name="arcdps-einrichten", daemon=True
        ).start()
        return {"ok": True}

    def _belegen(self, stand: dict) -> dict | None:
        """Belegt den Ablauf (Stand "laeuft" mit `stand`) und gibt den vorigen Stand zurueck; None,
        wenn schon etwas schreibt. Nur ein Klick oder die Automatik schreibt zur Zeit."""
        with self._sperre:
            if self._stand["laeuft"]:
                return None
            vorher, self._stand = self._stand, {"laeuft": True, **stand}
            return vorher

    def _freigabe(self) -> bool:
        """Der Abschalter des Servers, hoechstens `zugang.arcdps_frisch_s` alt."""
        return self._betrieb.zugang.arcdps_frisch()

    def _ini_einrichten(self, plan: arcdps_plan.Plan, ordner) -> arcdps_einrichten.Ergebnis:
        """Schreibt einen Plan aus ini-Schritten, ohne etwas zu laden (Reiter Addons, Automatik);
        beide fragen vor dem Schreiben den Abschalter.
        """
        return arcdps_einrichten.einrichten(
            plan,
            ordner,
            self._daten,
            {},
            _kein_laden,
            spiel_laeuft=self._spiel_laeuft,
            version=self._version,
            kfg=self._kfg,
            umgebung=self._umgebung,
            freigabe=self._freigabe,
        )

    def _lauf(self, anzeige: str, profil: str | None) -> None:
        """Der Thread: je angehaktem Ordner den Plan neu bilden, dann einrichten, nacheinander. Das
        Ende traegt Ergebnis, Grund (erster Fehler, sonst `ok`), `ordner_fehler` und die Laeufe,
        damit "Rueckgaengig" den neuesten findet.
        """
        try:
            ende = self._alle_einrichten(anzeige, profil)
            ende |= self.laeufe()
        except Exception as fehler:  # noqa: BLE001 - der Thread darf nie still sterben
            self._betrieb.fehler_melden(fehler)
            self._melden(arcdps_einrichten.FEHLER, UNERWARTET)
            ende = {"ergebnis": arcdps_einrichten.FEHLER, "grund": UNERWARTET, "ordner_fehler": {}}
            ende |= {"letzter_lauf": None, "laeufe": []}
        with self._sperre:
            self._stand = {"laeuft": False, **ende}

    def _alle_einrichten(self, anzeige: str, profil: str | None) -> dict:
        """Richtet jeden angehakten Ordner ein. Ein abgelehnter Ordner (Nexus fremd, zwei arcdps)
        wird uebersprungen, jeder andere Fehler haelt an; schon eingerichtete bleiben es.
        """
        liste = self.spielordner()
        ziele = self._ziele(liste)
        stand = self.log_stand(liste)
        quellen = self._lader().quellen_lesen() if ziele else {}
        laden = einmal_laden(self._lader().laden)
        fehler: dict[str, str] = {}
        if not ziele:
            self._melden(arcdps_einrichten.ABGELEHNT, arcdps_einrichten.SPIEL_FEHLT)
            return {
                "ergebnis": arcdps_einrichten.ABGELEHNT,
                "grund": arcdps_einrichten.SPIEL_FEHLT,
                "ordner_fehler": fehler,
            }
        abgelehnt = []
        for nr, o in enumerate(ziele):
            plan = self._plan(o, anzeige, profil, quellen, stand)
            with self._sperre:
                self._stand |= {"ordner_nr": nr + 1, "ordner_gesamt": len(ziele)}
            ergebnis = arcdps_einrichten.einrichten(
                plan,
                self._ordner(o),
                self._daten,
                quellen,
                laden,
                spiel_laeuft=self._spiel_laeuft,
                version=self._version,
                fortschritt=self._fortschritt,
                kfg=self._kfg,
                umgebung=self._umgebung,
                freigabe=self._freigabe,
            )
            self._melden(ergebnis.ergebnis, ergebnis.grund)
            if ergebnis.ergebnis == arcdps_einrichten.OK:
                if ergebnis.schritte:
                    self._vormerken(o, anzeige, profil, stand)
                continue
            fehler[o.id] = ergebnis.grund
            if not plan.abgelehnt:
                return {
                    "ergebnis": ergebnis.ergebnis,
                    "grund": ergebnis.grund,
                    "ordner_fehler": fehler,
                }
            abgelehnt.append(ergebnis)
        if len(abgelehnt) == len(ziele):
            erstes = abgelehnt[0]
            return {"ergebnis": erstes.ergebnis, "grund": erstes.grund, "ordner_fehler": fehler}
        return {"ergebnis": arcdps_einrichten.OK, "grund": None, "ordner_fehler": fehler}

    def ini_aendern(
        self,
        ziele: list[Spielordner],
        wunsch,
        anzeige: str = UNVERAENDERT,
        mit_vorlage: bool = False,
    ) -> dict:
        """Nur ini-Schritte (Farben, Boon Table, Log-Pfad) in den Ordnern `ziele`, nacheinander, je
        Ordner ein Lauf mit Sicherung. Der erste Fehler haelt an; `ohne_ini` sind Ordner vor dem
        ersten Spielstart.
        """
        if self._belegen({"phase": "einrichten", "teil": None, "prozent": 0}) is None:
            return {"fehler": LAEUFT_SCHON}
        geaendert, ohne_ini, fehler = [], [], {}
        try:
            for o in ziele:
                ordner = self._ordner(o)
                inis = arcdps_lage.ini_inhalte(ordner)
                lage = arcdps_lage.lesen(ordner.spiel, self._version) if ordner.spiel else None
                plan = arcdps_plan.nur_ini(
                    lage, inis, anzeige, wunsch(o, inis), self._kfg, mit_vorlage=mit_vorlage
                )
                if plan.abgelehnt:
                    fehler[o.id] = plan.abgelehnt
                    continue
                if INI_FEHLT in plan.hinweise:
                    ohne_ini.append(o.id)
                if not plan.schritte:
                    continue
                ergebnis = self._ini_einrichten(plan, ordner)
                self._melden(ergebnis.ergebnis, ergebnis.grund)
                if ergebnis.ergebnis != arcdps_einrichten.OK:
                    fehler[o.id] = ergebnis.grund
                    break
                geaendert.append(o.id)
        finally:
            with self._sperre:
                self._stand = {"laeuft": False}
        antwort = {"geaendert": geaendert, "ohne_ini": ohne_ini, "ordner_fehler": fehler}
        if fehler:
            antwort["fehler_code"] = next(iter(fehler.values()))
        return antwort

    def _einstellungen(self, ziele: list[Spielordner]) -> list[str]:
        """Codes der empfohlenen Werte, die in `ziele` noch fehlen. Geplant ohne Quellen, damit Mein
        Konto und der Reiter Addons dasselbe zeigen.
        """
        codes: list[str] = []
        for o in ziele:
            ordner = self._ordner(o)
            lage = arcdps_lage.lesen(ordner.spiel, self._version) if ordner.spiel else None
            inis = arcdps_lage.ini_inhalte(ordner)
            plan = arcdps_plan.nur_ini(lage, inis, UNVERAENDERT, (), self._kfg, mit_vorlage=True)
            codes += [c for c in arcdps_plan.einstellungen(plan) if c not in codes]
        return sorted(codes, key=lambda c: c != einrichtung.LOG_SPEICHERN_AUS)

    def einstellungen_uebernehmen(self) -> dict:
        """Schreibt die empfohlenen Werte und den Log-Schalter in die angehakten Ordner, nur die
        `arcdps.ini`: kein Download, keine Quelle, mit Sicherung und Rueckgaengig."""
        return self.ini_aendern(self._ziele(), lambda _o, _inis: (), mit_vorlage=True)

    # ---------------------------------------------------------------- Automatik

    def _vorgemerkt(self) -> dict:
        """Ordner, die auf die Automatik warten ({Kennung: {lauf, anzeige, profil}})."""
        with self._sperre:
            wert = einstellungen.laden(self._daten).get(AUTOMATIK)
        return wert if isinstance(wert, dict) else {}

    def _vergessen(self, spiel_id: str | None = None) -> None:
        """Die Automatik vergisst einen Ordner (ohne Kennung: alle)."""
        with self._sperre:
            gemerkt = self._vorgemerkt()
            if spiel_id is None or spiel_id in gemerkt:
                rest = {k: v for k, v in gemerkt.items() if spiel_id is not None and k != spiel_id}
                einstellungen.setzen(self._daten, AUTOMATIK, rest)

    def _vormerken(self, o: Spielordner, anzeige: str, profil: str | None, stand) -> None:
        """Nach einem Lauf, der in `o` geschrieben hat: fehlt dort noch eine ini, uebernimmt die
        Automatik den Rest; sonst gibt es nichts mehr zu tun."""
        rest = self._plan(o, anzeige, profil, {}, stand)
        eigene = arcdps_einrichten.laeufe(self._daten, self._kfg, spiel_id=o.id)
        if INI_FEHLT not in rest.hinweise or not eigene:
            self._vergessen(o.id)
            return
        eintrag = {"lauf": eigene[0]["name"], "anzeige": anzeige, "profil": profil}
        with self._sperre:
            einstellungen.setzen(self._daten, AUTOMATIK, self._vorgemerkt() | {o.id: eintrag})

    def automatik(self) -> None:
        """Hintergrund-Takt: schaltet nach dem ersten Spielstart die Log-Speicherung ein, je
        vorgemerktem Ordner, sobald seine `arcdps.ini` da und das Spiel zu ist. Ohne Vormerkung
        kostet es nur das Lesen der Einstellungen.
        """
        gemerkt = self._vorgemerkt()
        if not gemerkt or not self._freigabe():
            return  # abgeschaltet: die Vormerkung bleibt fuer spaeter
        liste = self.spielordner()
        for o in self._ziele(liste):
            ordner = self._ordner(o)
            if o.id not in gemerkt or ordner.spiel is None:
                continue
            if arcdps_lage.ini_inhalte(ordner)["arcdps"] is None:
                continue  # das Spiel lief noch nie mit arcdps
            if arcdps_einrichten.spiel_offen(self._spiel_laeuft, self._kfg):
                return
            self._automatik_ordner(o, ordner, liste)

    def _automatik_ordner(self, o: Spielordner, ordner, liste) -> None:
        """Schreibt in einem Ordner die ini-Schritte des zweiten Klicks, hoechstens einmal; Pruefen
        und Belegen geschehen unter der Sperre. Eine Ausnahme beendet die Automatik dort wie ein
        Fehler, damit sie nicht alle 5 s neu meldet.
        """
        belegt = False
        try:
            with self._sperre:
                plan = None if self._stand["laeuft"] else self._automatik_plan(o, liste)
                if plan is None:
                    return  # warten, vergessen oder ein Klick schreibt gerade
                neu = {"phase": "einrichten", "teil": "ini", "prozent": 0, "automatik": True}
                vorher = self._belegen(neu)
                belegt = True
            ergebnis = self._ini_einrichten(plan, ordner)
        except Exception as fehler:  # noqa: BLE001 - der Hintergrund-Takt darf nicht still scheitern
            self._betrieb.fehler_melden(fehler)
            ergebnis = arcdps_einrichten.Ergebnis(arcdps_einrichten.FEHLER, UNERWARTET)
        if ergebnis.grund in (arcdps_einrichten.SPIEL_LAEUFT, ABGESCHALTET):
            with self._sperre:
                self._stand = vorher  # gerade gestartet: nichts geschrieben, der naechste Takt
            return
        # Startet das Spiel genau waehrend des Schreibens, liest arcdps womoeglich die alte ini und
        # schreibt sie beim Beenden zurueck: dann bleibt die Vormerkung, und der naechste Takt
        # prueft nach dem Spiel, ob noch etwas fehlt.
        ok = ergebnis.ergebnis == arcdps_einrichten.OK
        if not (ok and arcdps_einrichten.spiel_offen(self._spiel_laeuft, self._kfg)):
            self._vergessen(o.id)
        self._melden(ergebnis.ergebnis, ergebnis.grund)
        ende = {"laeuft": False, "ergebnis": ergebnis.ergebnis, "grund": ergebnis.grund}
        ende |= {"ordner_fehler": {}} | self.laeufe()
        with self._sperre:
            # Das Ende zeigt die Automatik, ausser ein Klick hat inzwischen belegt.
            if belegt or not self._stand["laeuft"]:
                self._stand = ende
            self._automatik_laeufe += 1
            self._automatik_meldung |= ok

    def _automatik_plan(self, o: Spielordner, liste) -> arcdps_plan.Plan | None:
        """Plan der Automatik oder None (warten oder den Ordner vergessen), unter der Sperre.
        Geschrieben wird nur, solange "Jetzt einrichten" nicht zurueckgenommen ist und der Plan
        nur ini-Schritte hat.
        """
        eintrag = self._vorgemerkt().get(o.id)
        if eintrag is None:
            return None
        offen = arcdps_einrichten.laeufe(self._daten, self._kfg, spiel_id=o.id)
        gueltig = isinstance(eintrag, dict) and _wahl_ok(
            eintrag.get("anzeige"), eintrag.get("profil"), anzeige_noetig=True
        )
        lauf_offen = gueltig and any(
            x["name"] == eintrag.get("lauf") and x["status"] == arcdps_einrichten.FERTIG
            for x in offen
        )
        if not lauf_offen:
            self._vergessen(o.id)
            return None
        stand = self.log_stand(liste)
        plan = self._plan(o, eintrag["anzeige"], eintrag["profil"], {}, stand)
        if INI_FEHLT in plan.hinweise and not plan.abgelehnt:
            return None  # die Boon Table hat ihre ini noch nicht angelegt
        nur_ini = all(s.art == arcdps_plan.INI for s in plan.schritte)
        if plan.abgelehnt or not plan.schritte or not nur_ini:
            self._vergessen(o.id)
            return None
        return plan

    def meldung_abholen(self) -> bool:
        """True genau einmal nach einem Erfolg der Automatik (der Puls zeigt dann die Meldung)."""
        with self._sperre:
            neu, self._automatik_meldung = self._automatik_meldung, False
            return neu

    def _fortschritt(self, phase: str, teil: str | None, prozent: int) -> None:
        """Rueckruf von `arcdps_einrichten.einrichten`: Phase, Teil und Prozent fuer `stand`."""
        with self._sperre:
            self._stand = {**self._stand, "phase": phase, "teil": teil, "prozent": prozent}

    def stand(self) -> dict:
        """Laufende Phase mit Teil, Prozent und Ordner (Nummer von Gesamt), sonst das Ergebnis des
        letzten Laufs; `automatik_laeufe` zaehlt die beendeten Laeufe der Automatik seit dem
        Start, `automatik` steht, waehrend sie schreibt.
        """
        with self._sperre:
            return {**self._stand, "automatik_laeufe": self._automatik_laeufe}

    def rueckgaengig(self, lauf: str, bestaetigt: bool, alle: bool = False) -> dict:
        """Nimmt den neuesten Lauf eines Spielordners zurueck, mit `alle` alle. `lauf` ist die
        Kennung des Laufs, den die Seite zeigt; ist inzwischen ein anderer neuester, kommt
        `veraltet` und nichts passiert. Nie waehrend einer Einrichtung.
        """
        with self._sperre:
            if self._stand["laeuft"]:
                # Schreibt gerade die Automatik, hat das Mitglied nichts gestartet: eigener Text.
                return {
                    "fehler": AUTOMATIK_LAEUFT if self._stand.get("automatik") else LAEUFT_SCHON
                }
            alt_id = self._alt_id()
            offen = arcdps_einrichten.laeufe(self._daten, self._kfg, alt_id=alt_id)
            gemeint = next((x for x in offen if x["name"] == lauf), None)
            spiel_id = gemeint["spiel_id"] if gemeint else None
            eigene = [x for x in offen if x["spiel_id"] == spiel_id] if spiel_id else offen[:1]
            if gemeint is None or eigene[0]["name"] != lauf:
                return {"fehler": VERALTET, **self.laeufe()}
            liste = self.spielordner()
            if spiel_id is None:
                treffer = self._ziele(liste)[:1]
            else:
                treffer = [o for o in liste if o.id == spiel_id and o.da]
            ordner = self._ordner(treffer[0]) if treffer else gw2_ordner.Ordner(None, None, None)
            # Wer zuruecknimmt, will keine Automatik mehr in diesem Ordner: schon mit der Vorschau
            # von "Alles auf Anfang" und auch, wenn das Zuruecknehmen gleich scheitert (Spiel
            # laeuft) oder erst nachfragt.
            self._vergessen(spiel_id)
            if alle and not bestaetigt:
                vorschau = arcdps_einrichten.vorschau_alles(
                    ordner, self._daten, self._kfg, self._umgebung, alt_id
                )
                return {
                    "ergebnis": vorschau.ergebnis,
                    "grund": vorschau.grund,
                    "teile": list(vorschau.teile),
                    "veraendert": list(vorschau.veraendert),
                    **self.laeufe(),
                }
            teile: list[str] = []
            for _ in range(len(eigene) if alle else 1):
                ergebnis = arcdps_einrichten.rueckgaengig(
                    ordner,
                    self._daten,
                    bestaetigt,
                    self._spiel_laeuft,
                    self._kfg,
                    self._umgebung,
                    alt_id,
                )
                if ergebnis.grund != arcdps_einrichten.VERAENDERT:
                    self._melden(ergebnis.ergebnis, ergebnis.grund)
                if ergebnis.ergebnis != arcdps_einrichten.RUECKGAENGIG:
                    teile = list(ergebnis.teile)
                    break
                teile += ergebnis.teile
            return {
                "ergebnis": ergebnis.ergebnis,
                "grund": ergebnis.grund,
                "teile": list(dict.fromkeys(teile)),
                "veraendert": list(ergebnis.veraendert),
                "ordner": spiel_id,
                **self.laeufe(),
            }


def _log_mit(schritt: arcdps_plan.Schritt) -> bool:
    """Schreibt der Schritt den Log-Pfad mit (Satz im Angebot, Plan Addons 7.2)?"""
    return any(a[1].lower() == LOG_SCHLUESSEL for a in schritt.aenderungen or ())


def _wahl_ok(anzeige: object, profil: object, anzeige_noetig: bool) -> bool:
    """Nur bekannte Anzeigen und Profile (Texte); alles andere aus JavaScript ist `ungueltig`."""
    if anzeige is None:
        anzeige_gut = not anzeige_noetig
    else:
        anzeige_gut = isinstance(anzeige, str) and anzeige in arcdps_plan.ANZEIGEN
    profil_gut = profil is None or (isinstance(profil, str) and profil in profile()[1])
    return anzeige_gut and profil_gut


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
        if not _wahl_ok(anzeige, profil, anzeige_noetig=False) or not isinstance(online, bool):
            return UNGUELTIG
        return self._arcdps.plan(anzeige, profil, online)

    @ohne_ausnahme
    def arcdps_einstellungen_uebernehmen(self) -> dict:
        """Empfohlene arcdps-Einstellungen uebernehmen, ohne Download (Reiter Addons)."""
        return self._arcdps.einstellungen_uebernehmen()

    @ohne_ausnahme
    def arcdps_einrichten(self, anzeige, profil=None) -> dict:
        """Startet die Einrichtung mit der Wahl der Boon-Tabelle; Stand ueber `arcdps_stand`."""
        if not _wahl_ok(anzeige, profil, anzeige_noetig=True):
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

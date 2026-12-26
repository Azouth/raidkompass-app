"""Was die Ein-Klick-Einrichtung tun wuerde: Entscheidungstabelle und Endzustand. Aufruf von Hand:
`python -m raidkompass.arcdps_plan` (nur lesend, ohne Downloads) Der Plan rechnet seinen
Endzustand nach: nie zwei Lader, nie ein Schritt auf eine Nexus- oder fremde Lader-Datei; unter
Nexus legt die App arcdps nicht selbst ab. Besteht er das nicht, ist es ein Programmfehler
(`plan_fehler`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from kern.windows import Dateiversion, dateiversion

from raidkompass import arcdps_ini, arcdps_lage, einrichtung
from raidkompass.arcdps_lage import SpielLage, VersionsLeser, ist_nexus, lader_einordnen
from raidkompass.arcdps_quellen import GITHUB_TEILE, QUELLE_FEHLT, QuellInfo, aelter, konfig_laden
from raidkompass.gw2_ordner import Ordner
from raidkompass.konfig import konfig_datei

LADER_UNBEKANNT = "lader_unbekannt"  # derselbe Code wie im Einrichtungs-Check
ANZEIGEN = ("eigene", "gruppe", "unveraendert")
NEU, ERSETZEN, INI = "neu", "ersetzen", "ini"


@dataclass(frozen=True)
class Schritt:
    """Ein geplanter Schreibschritt; `ziel` ist relativ zum Spielordner. `teil` ist `arcdps`,
    `healing`, `boon_table` (Dateien) oder `ini` / `table_ini` (mit `aenderungen` fuer
    `arcdps_ini.setzen`).
    """

    teil: str
    ziel: str
    art: str
    alt: str | None = None
    neu: str | None = None
    aenderungen: tuple[tuple[str, str, str], ...] = ()


@dataclass(frozen=True)
class Plan:
    """Ergebnis der Planung: Schritte, Hinweise (Codes) und ggf. der Grund der Ablehnung; ein
    abgelehnter Plan hat nie Schritte. `arcdps_version` ist die schon vorhandene Version (None,
    wenn keine).
    """

    schritte: tuple[Schritt, ...] = ()
    hinweise: tuple[str, ...] = ()
    abgelehnt: str | None = None
    arcdps_version: str | None = None

    @property
    def downloads(self) -> tuple[str, ...]:
        """Teile, fuer die eine Datei geladen wird (Art `neu` oder `ersetzen`)."""
        return tuple(s.teil for s in self.schritte if s.art in (NEU, ERSETZEN))


@dataclass
class _Sammler:
    """Sammelt Schritte und Hinweise eines Laufs und merkt sich, ob eine noetige Quelle fehlt."""

    schritte: list[Schritt] = field(default_factory=list)
    hinweise: list[str] = field(default_factory=list)
    quelle_fehlt: bool = False

    def hinweis(self, code: str) -> None:
        """Fuegt einen Hinweis einmal hinzu."""
        if code not in self.hinweise:
            self.hinweise.append(code)

    def neu(self, teil: str, ziel: str, info: QuellInfo | None) -> None:
        """Eine neue Datei; ohne Quelle geht es nicht (der ganze Plan wird `quelle_fehlt`)."""
        if info is None:
            self.quelle_fehlt = True
        else:
            self.schritte.append(Schritt(teil, ziel, NEU, None, info.version))

    def ersetzen_wenn_aelter(
        self, teil: str, rel: str, version: str | None, info: QuellInfo | None
    ):
        """Ersetzt am selben Ort, wenn die Quelle neuer ist; unbekannte Versionen bleiben."""
        if info is not None and aelter(version, info.version):
            self.schritte.append(Schritt(teil, rel, ERSETZEN, version, info.version))


def _pfad(ort: str, name: str) -> str:
    """Relativer Pfad wie in der `SpielLage` (Backslash, Hauptordner ohne Vorsatz)."""
    return f"{ort}\\{name}" if ort else name


def _ort(rel: str) -> str:
    """Ordner eines relativen Pfads ("" fuer den Hauptordner)."""
    return rel.rpartition("\\")[0]


def _arcdps(s: _Sammler, lage: SpielLage, info: QuellInfo | None, kfg: dict) -> None:
    """Zeilen 1 bis 6 der Tabelle: standalone, Nexus oder frisch."""
    if lage.lader == "standalone":
        if lage.update_wartet:
            s.hinweis("update_wartet")
            return
        rel, version = lage.arcdps_kopien[0]
        s.ersetzen_wenn_aelter("arcdps", rel, version, info)
    elif lage.lader == "nexus":
        if lage.arcdps_kopien:
            return  # Nexus aktualisiert arcdps selbst.
        if kfg["nexus_arcdps_ablegen"]:
            s.neu("arcdps", kfg["ziele"]["nexus"], info)
        else:
            s.hinweis("nexus_bibliothek")
    else:
        s.neu("arcdps", kfg["ziele"]["standalone"], info)


def _erweiterung(s: _Sammler, lage: SpielLage, teil: str, info: QuellInfo | None, kfg: dict):
    """Healing Stats oder Boon Table: neu im Hauptordner, am selben Ort ersetzen oder nichts. Neu
    immer nur im Hauptordner, unter `bin64` und anderen Orten nur Ersatz.
    """
    gefunden = lage.erweiterungen[teil]
    if not gefunden:
        s.neu(teil, kfg["quellen"][teil]["asset"], info)
    elif len(gefunden) > 1:
        s.hinweis(f"{teil}_doppelt")
    elif _ort(gefunden[0][0]) in kfg["ziele"]["ersetzen_in"]:
        s.ersetzen_wenn_aelter(teil, *gefunden[0], info)
    # In `addons` verwaltet die Nexus-Bibliothek die Erweiterung: nichts tun.


def _ini_aenderungen(daten: dict, eintraege: list[dict], verboten: set[str]) -> tuple:
    """(abschnitt, schluessel, soll) fuer jeden Eintrag, dessen Wert fehlt oder nicht passt."""
    aenderungen: dict[tuple[str, str], tuple[str, str, str]] = {}
    for e in eintraege:
        if e["schluessel"].lower() in verboten:
            raise ValueError(f"Schluessel {e['schluessel']!r} schreibt die Vorlage nie")
        if not isinstance(e["soll"], str):
            if e["soll"] is None:
                continue
            raise ValueError(f"Sollwert von {e['schluessel']!r} muss Text sein")
        ist = arcdps_ini.wert(daten, e["abschnitt"], e["schluessel"])
        if ist is None or not arcdps_ini.passt(ist, e["soll"], e["vergleich"]):
            schluessel = (e["abschnitt"].lower(), e["schluessel"].lower())
            aenderungen[schluessel] = (e["abschnitt"], e["schluessel"], e["soll"])
    return tuple(aenderungen.values())


def profil_anzeige(vorlage: dict, profil: str | None = None) -> dict:
    """Anzeige-Varianten (`gruppe`, `eigene`) eines Profils der Vorlage, sonst leer. Nur die
    Boon-Table-Anzeige unterscheidet sich je Profil; ein weiteres Profil ist ein Eintrag in
    `arcdps_vorlage.json`.
    """
    profil = vorlage.get("profile", {}).get(profil or vorlage.get("standard_profil"), {})
    anzeige = profil.get("anzeige", {}) if isinstance(profil, dict) else {}
    return anzeige if isinstance(anzeige, dict) else {}


def _wunsch_eintraege(wunsch, kfg: dict) -> list[dict]:
    """Eintraege aus `wunsch` ((abschnitt, schluessel, wert), ...); nur `ini.nur_auf_wunsch`. Ein
    anderer Schluessel oder ein Wert, der kein Text ist, ist ein Fehler des Aufrufers.
    """
    erlaubt = {k.lower() for k in kfg["ini"]["nur_auf_wunsch"]}
    eintraege = []
    for abschnitt, schluessel, wert in wunsch:
        if schluessel.lower() not in erlaubt or not isinstance(wert, str):
            raise ValueError(f"Wunsch {schluessel!r} nicht erlaubt")
        eintraege.append(
            {"abschnitt": abschnitt, "schluessel": schluessel, "soll": wert, "vergleich": "gleich"}
        )
    return eintraege


def _inis(
    s: _Sammler,
    inis: dict,
    vorlage: dict,
    anzeige: str,
    profil: str | None,
    kfg: dict,
    erkennung: dict,
    spiel: dict,
    wunsch: tuple = (),
    mit_vorlage: bool = True,
):
    """Zeilen `arcdps.ini` und `arcdps_table.ini`; fehlt eine noetige ini, ist Phase 2 offen.
    `mit_vorlage` False laesst Vorlage und Log-Schalter weg (nur Wunsch und Anzeige, `nur_ini`).
    """
    verboten = {k.lower() for k in kfg["ini"]["nur_auf_wunsch"]}
    regel = erkennung["log_speichern"]
    log_speichern = {**regel, "vergleich": "gleich"}
    arc = inis.get("arcdps")
    eintraege = [*vorlage.get("eintraege", []), log_speichern] if mit_vorlage else []
    if arc is None:
        if eintraege or wunsch:
            s.hinweis("ini_fehlt")
    else:
        aenderungen = _ini_aenderungen(arc, eintraege, verboten)
        aenderungen += _ini_aenderungen(arc, _wunsch_eintraege(wunsch, kfg), set())
        if aenderungen:
            s.schritte.append(Schritt("ini", spiel["arcdps_ini"], INI, aenderungen=aenderungen))

    if anzeige == "unveraendert":
        return
    variante = profil_anzeige(vorlage, profil).get(anzeige)
    if not isinstance(variante, dict):
        raise ValueError(f"arcdps_vorlage.json ohne Anzeige-Variante {anzeige!r}")
    table = inis.get("table")
    if table is None:
        s.hinweis("ini_fehlt")
        return
    tabelle = kfg["ini"]["tabelle"]
    eintraege = [
        {"abschnitt": tabelle, "schluessel": k, "soll": v, "vergleich": "gleich"}
        for k, v in variante.items()
    ]
    aenderungen = _ini_aenderungen(table, eintraege, verboten)
    if aenderungen:
        ziel = erkennung["arcdps"]["table_ini"]
        s.schritte.append(Schritt("table_ini", ziel, INI, aenderungen=aenderungen))


def _regeln(
    kfg: dict | None, erkennung: dict | None, spiel: dict | None
) -> tuple[dict, dict, dict]:
    """(kfg, erkennung, spiel); was nicht uebergeben ist, kommt aus den echten Konfig-Dateien."""
    return (
        kfg or konfig_laden(),
        erkennung or konfig_datei("einrichtung.json"),
        spiel or konfig_datei("app.json")["spiel"],
    )


def planen(
    lage: SpielLage | None,
    quellen: dict[str, QuellInfo | None],
    vorlage: dict,
    anzeige: str,
    inis: dict[str, dict | None],
    kfg: dict | None = None,
    erkennung: dict | None = None,
    spiel: dict | None = None,
    profil: str | None = None,
    wunsch: tuple = (),
) -> Plan:
    """Bildet den Plan; `lage` None heisst: Spiel nicht gefunden. `inis` sind die gelesenen
    ini-Inhalte (None fuer eine fehlende Datei), `wunsch` ausdrueckliche Aenderungen an der
    `arcdps.ini`.
    """
    if anzeige not in ANZEIGEN:
        raise ValueError(f"unbekannte Anzeige {anzeige!r}")
    kfg, erkennung, spiel = _regeln(kfg, erkennung, spiel)
    if abgelehnt := _ablehnung(lage):
        return abgelehnt

    s = _Sammler()
    _arcdps(s, lage, quellen.get("arcdps"), kfg)
    for teil in GITHUB_TEILE:
        _erweiterung(s, lage, teil, quellen.get(teil), kfg)
    if s.quelle_fehlt:
        return Plan(hinweise=tuple(s.hinweise), abgelehnt=QUELLE_FEHLT)
    _inis(s, inis, vorlage, anzeige, profil, kfg, erkennung, spiel, wunsch)
    return _fertig(s, lage, kfg, erkennung, spiel)


def _ablehnung(lage: SpielLage | None) -> Plan | None:
    """Abgelehnter Plan, wenn in diesem Spielordner nichts geplant werden darf (Tabelle 21.5)."""
    if lage is None:
        return Plan(abgelehnt="spiel_fehlt")
    if len(lage.arcdps_kopien) > 1:
        return Plan(abgelehnt="arcdps_doppelt")
    if lage.lader is None and lage.fremd:
        return Plan(abgelehnt="fremder_lader")
    if lage.lader is None and lage.arcdps_kopien:
        # arcdps liegt da, aber kein bekannter Lader laedt es (Nexus entfernt) oder Nexus und ein
        # standalone-arcdps laden zugleich: nicht raten, Tabelle 21.5 hat dafuer keine Zeile.
        return Plan(abgelehnt=LADER_UNBEKANNT)
    return None


def _fertig(s: _Sammler, lage: SpielLage, kfg: dict, erkennung: dict, spiel: dict) -> Plan:
    """Plan aus dem Sammler, mit nachgerechnetem Endzustand (sonst `plan_fehler`)."""
    version = lage.arcdps_kopien[0][1] if lage.arcdps_kopien else None
    plan = Plan(tuple(s.schritte), tuple(s.hinweise), arcdps_version=version)
    if not endzustand_ok(lage, plan.schritte, kfg, erkennung, spiel):
        # Die Tabelle oben darf so einen Plan nie bilden: Fehler im Programm, nicht in der Lage.
        return Plan(hinweise=plan.hinweise, abgelehnt="plan_fehler")
    return plan


def nur_ini(
    lage: SpielLage | None,
    inis: dict[str, dict | None],
    anzeige: str,
    wunsch: tuple = (),
    kfg: dict | None = None,
    erkennung: dict | None = None,
    spiel: dict | None = None,
    profil: str | None = None,
    mit_vorlage: bool = False,
) -> Plan:
    """Plan nur aus ini-Schritten (Wunsch, Boon-Table-Anzeige), ohne Downloads. Fehlt eine noetige
    ini oder arcdps, steht `ini_fehlt` bei den Hinweisen und es gibt keinen Schritt.
    """
    if anzeige not in ANZEIGEN:
        raise ValueError(f"unbekannte Anzeige {anzeige!r}")
    kfg, erkennung, spiel = _regeln(kfg, erkennung, spiel)
    if abgelehnt := _ablehnung(lage):
        return abgelehnt
    if not lage.arcdps_kopien:
        return Plan(hinweise=("ini_fehlt",))
    s = _Sammler()
    vorlage = konfig_datei("arcdps_vorlage.json")
    _inis(s, inis, vorlage, anzeige, profil, kfg, erkennung, spiel, wunsch, mit_vorlage)
    return _fertig(s, lage, kfg, erkennung, spiel)


def einstellungen(plan: Plan, erkennung: dict | None = None) -> list[str]:
    """Codes des Einrichtungs-Checks, die der Schritt fuer die `arcdps.ini` behebt.
    Wunsch-Schluessel (Log-Pfad, Farben) zaehlen nicht.
    """
    erkennung = erkennung or konfig_datei("einrichtung.json")
    regel = erkennung["log_speichern"]
    codes = {
        (e["abschnitt"].lower(), e["schluessel"].lower()): e["code"]
        for e in konfig_datei("arcdps_vorlage.json").get("eintraege", [])
    }
    # Kein eigener Grossname hier: die gelten in den Tests als Codes des Plans.
    log = einrichtung.LOG_SPEICHERN_AUS
    codes[(regel["abschnitt"].lower(), regel["schluessel"].lower())] = log
    gefunden: list[str] = []
    for schritt in plan.schritte:
        if schritt.teil != "ini":
            continue
        for abschnitt, schluessel, _ in schritt.aenderungen:
            code = codes.get((abschnitt.lower(), schluessel.lower()))
            if code and code not in gefunden:
                gefunden.append(code)
    return sorted(gefunden, key=lambda c: c != log)


def _neue_ziele(kfg: dict) -> set[str]:
    """Alle Ziele, an denen eine Datei neu angelegt werden darf (klein geschrieben)."""
    erweiterungen = {kfg["quellen"][teil]["asset"] for teil in GITHUB_TEILE}
    return {z.lower() for z in {kfg["ziele"]["standalone"], kfg["ziele"]["nexus"], *erweiterungen}}


def erlaubte_ziele(
    kfg: dict | None = None, erkennung: dict | None = None, spiel: dict | None = None
) -> dict[str, set[str]]:
    """Je Teil die relativen Pfade (klein geschrieben), die je geschrieben werden duerfen. Alles
    andere, etwa `Gw2-64.exe`, lehnen Endzustand und Protokollpruefung ab.
    """
    kfg, erkennung, spiel = _regeln(kfg, erkennung, spiel)
    orte = {"", *kfg["ziele"]["ersetzen_in"]}
    erlaubt = {
        "arcdps": set(erkennung["arcdps"]["dateien"]),
        "ini": {spiel["arcdps_ini"]},
        "table_ini": {erkennung["arcdps"]["table_ini"]},
    }
    for teil, namen in erkennung["erweiterungen"]["dateien"].items():
        erlaubt[teil] = {_pfad(ort, name) for ort in orte for name in namen}
    return {teil: {rel.lower() for rel in ziele} for teil, ziele in erlaubt.items()}


def endzustand_ok(
    lage: SpielLage,
    schritte,
    kfg: dict | None = None,
    erkennung: dict | None = None,
    spiel: dict | None = None,
) -> bool:
    """Rechnet den Zustand nach den Schritten mit derselben Erkennung nach (nie zwei Lader). Wahr
    nur, wenn jeder Schritt ein erlaubtes Ziel hat, keine fremde Lader-Datei trifft und `neu` nie
    eine vorhandene Datei ersetzt.
    """
    kfg, erkennung, spiel = _regeln(kfg, erkennung, spiel)
    arc = erkennung["arcdps"]
    erlaubt = erlaubte_ziele(kfg, erkennung, spiel)
    neue_ziele = _neue_ziele(kfg)
    ersatz_orte = {o.lower() for o in kfg["ziele"]["ersetzen_in"]}
    tabu = {rel.lower() for rel in lage.fremd}
    if ist_nexus(lage.dateien, arc):
        tabu.add(arc["nexus_datei"].lower())
    vorhanden = {rel.lower() for rel in lage.dateien}
    arcdps_orte = {rel.lower(): rel for rel in arc["dateien"]}
    lader_orte = set(arcdps_orte) | {rel.lower() for rel in arc["lader_dateien"]}
    nachher = dict(lage.dateien)
    for schritt in schritte:
        ziel = schritt.ziel.lower()
        if ziel not in erlaubt.get(schritt.teil, ()):
            return False
        if ziel in tabu or (schritt.art == NEU and (ziel in vorhanden or ziel not in neue_ziele)):
            return False
        if schritt.teil != "arcdps":
            if ziel in lader_orte:
                return False
            if schritt.art == ERSETZEN and _ort(ziel) not in ersatz_orte:
                return False
            continue
        gueltig = re.match(arc["versionsmuster"], schritt.neu or "")
        if ziel not in arcdps_orte or not gueltig:
            return False
        nachher[arcdps_orte[ziel]] = Dateiversion(schritt.neu, "arcdps", "")
    lader, kopien, _ = lader_einordnen(nachher, arc)
    return (lader == "standalone" and len(kopien) == 1) or (lader == "nexus" and len(kopien) <= 1)


def anzeige_vorauswahl(inis: dict[str, dict | None]) -> str:
    """`eigene`, wenn es noch keine `arcdps_table.ini` gibt; sonst `unveraendert`."""
    return "eigene" if inis.get("table") is None else "unveraendert"


def fuer_ordner(
    ordner: Ordner,
    quellen: dict[str, QuellInfo | None],
    anzeige: str,
    version: VersionsLeser = dateiversion,
    kfg: dict | None = None,
    profil: str | None = None,
    wunsch: tuple = (),
) -> Plan:
    """Plan fuer gefundene Orte (`gw2_ordner.finden`): Lage und ini-Inhalte lesen, dann `planen`.
    Die eine Stelle, an der Api, Einrichten und Kommandozeile den Plan bilden; nur lesend.
    """
    lage = arcdps_lage.lesen(ordner.spiel, version) if ordner.spiel else None
    inis = arcdps_lage.ini_inhalte(ordner)
    vorlage = konfig_datei("arcdps_vorlage.json")
    return planen(lage, quellen, vorlage, anzeige, inis, kfg, profil=profil, wunsch=wunsch)


def main() -> int:
    """Kommandozeile: Plan fuer diesen PC ohne Quellen (nur lesend, kein Netz, kein Schreiben)."""
    from raidkompass.gw2_ordner import finden

    plan = fuer_ordner(finden(), {}, "unveraendert")
    print(f"Ohne Quellen geplant. Abgelehnt: {plan.abgelehnt}, Hinweise: {list(plan.hinweise)}")
    for s in plan.schritte:
        print(f"  {s.teil:10} {s.art:9} {s.ziel} {s.alt} -> {s.neu} {s.aenderungen}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

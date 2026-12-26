"""Nutzereinstellungen als JSON-Datei im Datenordner, immer ueber Zwischendatei und `replace`
geschrieben. Unbekannte Schluessel bleiben erhalten, auch bei neuerem Schema; die Datei wird nie
herabgestuft. Aeltere Schemata werden migriert, vorher entsteht eine Sicherung
`einstellungen.v<alt>.bak`.
"""

from __future__ import annotations

import json
import shutil
import threading
import uuid
from collections.abc import Callable
from pathlib import Path

from raidkompass.dateien import atomar_schreiben
from raidkompass.gw2_ordner import ordner_id
from raidkompass.konfig import konfig_datei
from raidkompass.lokale_daten import beiseitelegen

SCHEMA = 2
DATEINAME = "einstellungen.json"

# Werte ab Werk. `None` heisst "automatisch" bzw. "noch nie gesetzt".
STANDARD: dict = {
    "log_ordner": None,
    # Plan Addons 5 (Schema 2): vom Nutzer hinzugefuegte Spielordner und abgehakte Ordner
    # (normierte Pfade, `gw2_ordner.normiert`); vorher ein einziger `spiel_ordner`.
    "spiele_hand": [],
    "spiele_aus": [],
    # Zu welchem Spielordner (`gw2_ordner.ordner_id`) gehoeren arcdps-Laeufe ohne `spiel_id`
    # (Schema 1 des Protokolls)? Einmal gemerkt, Plan Addons 6.
    "arcdps_alt_spiel_id": None,
    # Letzte Wahl der arcdps-Farben im Reiter Addons (`arcdps_vorlage.json` farben.vorlagen).
    "arcdps_farben": None,
    "assistent_fertig": False,
    "animationen_reduzieren": False,
    "alte_logs": "alle",
    "letzter_kontakt": None,
    "kulanz_stunden": None,
    "hoechste_serverzeit": None,
    "letzte_rolle": None,
    "geraet_id": None,
    "ereignis_nr": 0,
    "letzter_spiel_build": None,
    "gw2_exe_stand": None,
    "einrichtung_hash": None,
    "erste_abtastung": None,
    "raidbeginn": None,
    # Abschalter des Servers fuer "Fuer mich einrichten": True, seit hello `false` meldete, bis es
    # ausdruecklich `true` meldet.
    "arcdps_stopp": False,
    "app_version": None,
    "arcdps_anzeige": None,  # letzte Wahl der Boon-Tabelle beim Einrichten
    # Spielordner (Kennung), in denen "Jetzt einrichten" Dateien abgelegt hat und die noch auf ihre
    # ini warten; die Automatik schaltet dort nach dem ersten Spielstart die Log-Speicherung ein.
    "arcdps_automatik": {},
    # Tipps zur Schadensverbesserung: None = nie gefragt, die Kampfseite fragt.
    "tipps_schaden": None,
    # Zuletzt gesehene Kurzinfo zum Datenschutz (app.json datenschutz.kurzinfo_version) und eine
    # Antwort, die den Server noch nicht erreicht hat.
    "datenschutz_gesehen": 0,
    "datenschutz_ausstehend": None,
    # Raid-Abend live: Nummer des Server-Abends, dessen Plan die Guides zeigen (bis zum Ende).
    "abend_gewaehlt": None,
    # Raid-Abend live, Lead: Haken "Konten zuordnen" beim Start; ab Werk aus.
    "abend_kuerzel": False,
    # Seitenleiste eingeklappt (kern, App.starten): None = nach Fensterbreite, sonst die Wahl.
    "navigation_eingeklappt": None,
    # Gruppe schaut mit: letzte Wahl des Schalters, ab Werk aus.
    "mitschauen_an": False,
    # Mitschau-Karte zugeklappt je laufendem Abend ({"<abend_id>": bool}).
    "mitschau_zu": {},
    # Zuletzt gewaehlte Gilde (Nummer), bis Abmelden.
    "gilde": None,
    # Aussehen (kern App.aussehen): "dunkel" (ab Werk), "hell" oder "system" (wie Windows).
    "aussehen": "dunkel",
    # None = wie Windows, sonst ein Code aus `app.json` sprachen.
    "sprache": None,
    # Erster Start mit mehreren angebotenen Sprachen erledigt (`sprache.bisherige_behalten`):
    # bisherige Nutzer behalten Deutsch, neue folgen Windows.
    "sprache_geklaert": False,
    # Einmaliger Hinweis "jetzt auch auf Englisch" fuer bisherige Nutzer, True = noch zeigen.
    "sprache_hinweis": False,
    # Alte Kopien im Anmeldespeicher einmal bereinigt (`tresor.altlasten_entfernen`).
    "tresor_bereinigt": False,
}

# Oberflaeche und Hintergrund-Thread greifen aus verschiedenen Threads zu. Auch das Lesen nimmt die
# Sperre: unter Windows laesst eine zum Lesen offene Datei das Ersetzen mit "Zugriff verweigert"
# scheitern (`dateien.ersetzen`).
_SPERRE = threading.RLock()


def _v1_zu_v2(daten: dict) -> dict:
    """Schema 1 -> 2: ein gewaehlter `spiel_ordner` wird ein hinzugefuegter Spielordner; seine alten
    arcdps-Laeufe gehoeren zu ihm (`arcdps_alt_spiel_id`).
    """
    neu = dict(daten)
    alt = neu.pop("spiel_ordner", None)
    if isinstance(alt, str) and alt:
        neu["spiele_hand"] = [alt]
        neu["arcdps_alt_spiel_id"] = ordner_id(alt)
    return neu


# MIGRATIONEN[i] hebt Schema i+1 auf i+2.
MIGRATIONEN: list[Callable[[dict], dict]] = [_v1_zu_v2]


def _lesen(pfad: Path) -> dict | None:
    """Rohinhalt der Datei oder None, wenn sie fehlt, defekt oder kein Objekt ist. `ValueError`
    umfasst kaputtes JSON und Nicht-UTF-8-Bytes (Muell nach einem Absturz).
    """
    try:
        daten = json.loads(pfad.read_text(encoding="utf8"))
    except (FileNotFoundError, ValueError):
        return None
    return daten if isinstance(daten, dict) else None


def lesbar(pfad: Path) -> bool:
    """Ob die Datei eine gueltige Einstellungsdatei ist (ein JSON-Objekt in UTF-8)."""
    return _lesen(pfad) is not None


def laden(ordner: str | Path) -> dict:
    """Liest die Einstellungen samt Standardwerten und migriert alte Schemata. Eine defekte Datei
    wird beiseitegelegt (`einstellungen.defekt-<zeit>.json`), damit das naechste Speichern sie
    nicht vernichtet.
    """
    pfad = Path(ordner) / DATEINAME
    with _SPERRE:
        daten = _lesen(pfad)
        if daten is None:
            if pfad.exists():
                beiseitelegen(pfad)
            return {**STANDARD, "schema": SCHEMA}
        version = daten.get("schema")
        if not isinstance(version, int) or version < 1:
            version = daten["schema"] = 1
        if version < SCHEMA:
            shutil.copy2(pfad, pfad.with_name(f"einstellungen.v{version}.bak"))
            for schritt in MIGRATIONEN[version - 1 : SCHEMA - 1]:
                daten = schritt(daten)
            daten["schema"] = SCHEMA
            speichern(ordner, {**STANDARD, **daten})
    return {**STANDARD, **daten}


def speichern(ordner: str | Path, daten: dict) -> None:
    """Schreibt die Einstellungen atomar."""
    ordner = Path(ordner)
    ordner.mkdir(parents=True, exist_ok=True)
    inhalt = json.dumps(daten, ensure_ascii=False, indent=2).encode("utf8")
    with _SPERRE:
        atomar_schreiben(ordner / DATEINAME, inhalt)


def setzen(ordner: str | Path, schluessel: str, wert) -> dict:
    """Aendert einen Schluessel und gibt die gespeicherten Einstellungen zurueck."""
    with _SPERRE:
        daten = laden(ordner)
        daten[schluessel] = wert
        speichern(ordner, daten)
    return daten


def kurzinfo_version() -> int:
    """Version des Fensters "Kurz zum Datenschutz" (app.json); eine Stelle fuer alle Leser."""
    return konfig_datei("app.json")["datenschutz"]["kurzinfo_version"]


def einfuehrung_fertig(ordner: str | Path, **felder) -> None:
    """Die Einfuehrung ist durch; wer sie kennt, kennt auch den aktuellen Datenschutz und die
    Sprachwahl, die entsprechenden Hinweise kommen nicht noch einmal. `felder` fuer
    Pruefwerkzeuge, etwa `sprache="de"`.
    """
    fertig = {
        "assistent_fertig": True,
        "datenschutz_gesehen": kurzinfo_version(),
        "sprache_geklaert": True,
    }
    with _SPERRE:
        speichern(ordner, {**laden(ordner), **fertig, **felder})


def geraet_id(ordner: str | Path) -> str:
    """Zufallskennung dieser Installation, beim ersten Aufruf erzeugt (keine Hardware-Kennung)."""
    with _SPERRE:
        daten = laden(ordner)
        if not daten.get("geraet_id"):
            daten = setzen(ordner, "geraet_id", uuid.uuid4().hex)
    return daten["geraet_id"]

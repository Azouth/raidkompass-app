"""Reiter "Mein Charakter": Schluessel, Rechte, Charakter- und Vorlagenwahl. Abrufe laufen nur, wenn
die Seite `charakter` sie aufruft. Der GW2-API-Schluessel liegt nur im Windows-Anmeldespeicher
und geht nie zurueck an JavaScript; `geheim_abfangen` ersetzt `fehler_abfangen`, weil der
Schluessel Parameter ist und kern den Ausnahmetext weitergaebe.
"""

from __future__ import annotations

import functools
import json
import logging
import threading
from collections.abc import Callable
from pathlib import Path

from raidkompass import ausruestung, gw2api, tresor
from raidkompass.app.abruf import Abrufer
from raidkompass.dateien import atomar_schreiben
from raidkompass.gw2api import Antwort, Gw2Api
from raidkompass.konfig import Konfig

log = logging.getLogger("raidkompass")
_ZUGANG = threading.Lock()
AUSWAHL = "auswahl.json"


def geheim_abfangen(methode):
    """Wie `fehler_abfangen`, aber ohne Ausnahme-Text: nur die Art geht an Seite und Protokoll."""

    @functools.wraps(methode)
    def huelle(*args, **kwargs):
        try:
            return methode(*args, **kwargs)
        except Exception as fehler:  # noqa: BLE001 - die Seite zeigt "hat nicht geklappt"
            art = type(fehler).__name__
            log.warning("Mein Charakter: %s scheitert (%s)", methode.__name__, art)
            return {"fehler": art}

    return huelle


def seitendaten(antwort: Antwort, **daten) -> dict:
    """Gemeinsame Form der Seitendaten (`status`, `stand`, `alt`, `fehlende_rechte`) plus die Daten
    des Teils.
    """
    return {
        "status": antwort.status,
        "stand": antwort.stand,
        "alt": antwort.alt,
        "fehlende_rechte": list(antwort.fehlende_rechte),
        **daten,
    }


class CharakterApi:
    """Mixin; die nutzende Klasse setzt `_konfig` und `_browser`."""

    _konfig: Konfig
    _browser: Callable[[str], object]

    # ------------------------------------------------------------ Zugang

    def _gw2_zugang(self) -> Gw2Api:
        """Ein Client je Api: Takt, Sperren und Rechte gelten fuer alle Unterreiter."""
        with _ZUGANG:
            if getattr(self, "_gw2_obj", None) is None:
                self._gw2_obj = Gw2Api(
                    self._konfig.daten_ordner / "cache", self._gw2_schluessel, abruf=Abrufer()
                )
            return self._gw2_obj

    def _gw2_schluessel(self) -> str | None:
        """Gespeicherter Schluessel; ein kaputter Anmeldespeicher gilt als "kein Schluessel"."""
        try:
            return tresor.lesen(self._konfig.keyring_dienst, tresor.GW2_NAME)
        except Exception as fehler:  # noqa: BLE001 - Tresor-Fehler duerfen den Reiter nicht sprengen
            log.warning("Mein Charakter: Tresor nicht lesbar (%s)", type(fehler).__name__)
            return None

    def _auswahl_datei(self) -> Path:
        return self._gw2_zugang().ordner / AUSWAHL

    def _auswahl(self) -> dict:
        """Gemerkte Auswahl `{"name", "vorlage"}`; fehlt oder kaputt: leer."""
        try:
            daten = json.loads(self._auswahl_datei().read_text(encoding="utf8"))
        except (OSError, ValueError, RecursionError):
            return {}
        if not isinstance(daten, dict):
            return {}
        name, vorlage = daten.get("name"), daten.get("vorlage")
        try:
            gw2api.pruefen_gegen(gw2api.Name, name)
        except gw2api.AbrufFehler:
            return {}
        return {"name": name, "vorlage": vorlage if _vorlage_gueltig(vorlage) else None}

    # ------------------------------------------------------------ Schluessel

    @geheim_abfangen
    def gw2_stand(self) -> dict:
        """Zustand beim Oeffnen des Reiters: eingerichtet, Rechte, Kontoname, Schluessel-Info und
        ArenaNet-Pflichthinweis. Fragt nur bei gespeichertem Schluessel.
        """
        gw2 = self._gw2_zugang()
        kfg = gw2.kfg
        grund = {
            "eingerichtet": False,
            "an": gw2.basis is not None,
            "nachladen_ms": kfg["nachladen_ms"],
            "rechte_liste": kfg["rechte"],
        }
        if gw2.basis is None or not self._gw2_schluessel():
            return {**seitendaten(Antwort("aus")), **grund}
        rechte = gw2.rechte()
        grund["eingerichtet"] = True
        if rechte.status != "ok":
            return {**seitendaten(rechte), **grund}
        konto = gw2.hole("konto", gw2api.Konto)
        info = gw2.info() or {}
        return {
            **seitendaten(konto),
            **grund,
            "konto": (konto.daten or {}).get("name"),
            "rechte": rechte_bewerten(rechte.daten, kfg["rechte"]),
            "schluessel_name": info.get("name"),
            "geprueft": info.get("geprueft"),
        }

    @geheim_abfangen
    def gw2_schluessel_pruefen(self, schluessel: str) -> dict:
        """Prueft einen neuen Schluessel bei ArenaNet und speichert ihn nur mit allen
        Pflichtrechten. `status`: ok, rechte_fehlen, muster (nichts gesendet), ungueltig, aus,
        nicht_erreichbar, zu_viele, format, reste. Der Schluessel steht in keiner Antwort.
        """
        if not isinstance(schluessel, str):
            return {"status": "muster"}
        gw2 = self._gw2_zugang()
        ergebnis = gw2.pruefen(schluessel)
        if ergebnis["status"] != "ok":
            return {"status": ergebnis["status"]}
        bewertung = rechte_bewerten(ergebnis["rechte"], gw2.kfg["rechte"])
        if bewertung["fehlend_pflicht"]:
            return {"status": "rechte_fehlen", "rechte": bewertung}
        # Erst loeschen: keyring legt beim Ueberschreiben sonst eine Kopie des alten Schluessels
        # unter "gw2_api@<dienst>" an, die kein "Entfernen" mehr findet.
        reste = self._alles_loeschen(ergebnis["rechte"], ergebnis["name"])
        if reste:
            return {"status": "reste", "reste": reste}
        tresor.schreiben(self._konfig.keyring_dienst, tresor.GW2_NAME, schluessel.strip())
        log.info("Mein Charakter: Schluessel eingerichtet")
        return {"status": "ok", "rechte": bewertung, "schluessel_name": ergebnis["name"]}

    @geheim_abfangen
    def gw2_schluessel_entfernen(self) -> dict:
        """Loescht Schluessel im Tresor, Zwischenspeicher und Auswahl. `{"ok": True}` nur nach der
        Kontrolle, sonst `{"ok": False, "reste": n}`.
        """
        reste = self._alles_loeschen()
        if reste:
            return {"ok": False, "reste": reste}
        log.info("Mein Charakter: Schluessel entfernt")
        return {"ok": True}

    def _alles_loeschen(self, rechte: list[str] | None = None, name: str | None = None) -> int:
        """Loescht Tresor-Eintrag, Zwischenspeicher und Auswahl und prueft nach. Gibt die Zahl der
        Reste zurueck: nicht geloeschte Dateien und ein noch lesbarer Schluessel.
        """
        dienst = self._konfig.keyring_dienst
        tresor.loeschen(dienst, tresor.GW2_NAME)
        reste = len(self._gw2_zugang().zuruecksetzen(rechte, name))
        reste += tresor.lesen(dienst, tresor.GW2_NAME) is not None
        if reste:
            log.warning("Mein Charakter: Loeschen unvollstaendig (%d Reste)", reste)
        return reste

    @geheim_abfangen
    def gw2_eingerichtet(self) -> dict:
        """Ob ein GW2-Schluessel gespeichert ist (nur Tresor, kein Abruf); der Satz "Schick uns
        niemals deinen GW2-API-Schluessel." am Ticketfeld erscheint nur dann.
        """
        return {"eingerichtet": bool(self._gw2_schluessel())}

    @geheim_abfangen
    def gw2_aktualisieren(self) -> dict:
        """Knopf "Aktualisieren": Kontodaten gelten als veraltet; die Seite laedt danach neu."""
        self._gw2_zugang().veraltet_markieren()
        return {"ok": True}

    @geheim_abfangen
    def gw2_seite_oeffnen(self) -> dict:
        """Oeffnet die ArenaNet-Seite zum Anlegen eines Schluessels (Adresse nur aus der Konfig)."""
        self._browser(self._gw2_zugang().kfg["seite_erstellen"])
        return {"ok": True}

    # ------------------------------------------------------------ Charakter und Vorlage

    def _charakter_unbekannt(self, name: str) -> dict | None:
        """Seitendaten, wenn `name` nicht in der Charakterliste steht, sonst None. Nur Namen aus der
        Liste kommen in eine Adresse, nie "." oder "..", die auf einen anderen Endpunkt zeigten.
        """
        namen = self._gw2_zugang().hole("charaktere", gw2api.CHARAKTERE)
        if namen.daten is None:
            return seitendaten(namen)
        return None if name in namen.daten else seitendaten(Antwort("nicht_da"))

    @geheim_abfangen
    def charaktere(self) -> dict:
        """Charaktere der Stufe 80 (Name, Klasse), die Auswahl und die Vorlagen des gewaehlten.
        Charaktere darunter werden gezaehlt (`unter_80`), nicht still weggelassen.
        """
        gw2 = self._gw2_zugang()
        stufe_min = ausruestung.regeln_laden()["stufe_min"]
        namen = gw2.hole("charaktere", gw2api.CHARAKTERE)
        if namen.daten is None:
            return seitendaten(namen, charaktere=[], unter_80=0, auswahl={}, vorlagen=[])
        kerne = [gw2.hole("kern", gw2api.Kern, pfad={"name": n}) for n in namen.daten]
        fertig = [k.daten for k in kerne if k.daten is not None]
        liste = [
            {"name": k["name"], "klasse": k["profession"]}
            for k in fertig
            if k["level"] >= stufe_min
        ]
        auswahl = self._auswahl()
        if auswahl.get("name") not in {c["name"] for c in liste}:
            auswahl = {"name": liste[0]["name"], "vorlage": None} if liste else {}
        vorlagen = Antwort("ok", [])
        if auswahl:
            vorlagen = gw2.hole("vorlagen", gw2api.VORLAGEN, pfad={"name": auswahl["name"]})
            if vorlagen.daten:
                auswahl["vorlage"] = vorlage_waehlen(vorlagen.daten, auswahl["vorlage"])["tab"]
        gesamt = gw2api.zusammen([namen, *kerne, vorlagen], lambda _: None)
        return seitendaten(
            gesamt,
            charaktere=liste,
            unter_80=sum(k["level"] < stufe_min for k in fertig),
            auswahl=auswahl,
            vorlagen=[
                {"tab": v["tab"], "name": v["name"], "aktiv": v["is_active"]}
                for v in vorlagen.daten or []
            ],
        )

    @geheim_abfangen
    def charakter_waehlen(self, name: str, vorlage: int | None = None) -> dict:
        """Merkt Charakter und Vorlage (bleibt nach Neustart); nur bekannte Charaktere."""
        namen = self._gw2_zugang().hole("charaktere", gw2api.CHARAKTERE)
        if not isinstance(name, str) or name not in (namen.daten or []):
            return {"ok": False}
        if vorlage is not None and not _vorlage_gueltig(vorlage):
            return {"ok": False}
        datei = self._auswahl_datei()
        datei.parent.mkdir(parents=True, exist_ok=True)
        inhalt = json.dumps({"name": name, "vorlage": vorlage}, ensure_ascii=False)
        atomar_schreiben(datei, inhalt.encode("utf8"))
        return {"ok": True}


def vorlage_waehlen(vorlagen: list[dict], tab: object) -> dict | None:
    """Gewaehlte Vorlage, sonst die aktive, sonst die erste; None ohne Vorlagen. Eine gemerkte
    Nummer, die es nicht mehr gibt, faellt ueberall gleich auf die aktive zurueck.
    """
    for v in vorlagen:
        if v["tab"] == tab:
            return v
    return next((v for v in vorlagen if v["is_active"]), vorlagen[0] if vorlagen else None)


def _vorlage_gueltig(vorlage: object) -> bool:
    """Nummer einer Ausruestungsvorlage (1 bis 100, wie `gw2api.Vorlage.tab`)."""
    return isinstance(vorlage, int) and not isinstance(vorlage, bool) and 1 <= vorlage <= 100


def rechte_bewerten(vorhanden: list[str], liste: dict) -> dict:
    """Rechte je Gruppe mit "da" oder nicht; `zu_viel` nennt jedes vorhandene Recht, das die App
    nicht nutzt, auch eines, das ArenaNet erst spaeter einfuehrt (Datenschutz-Faktencheck #21)."""
    da = set(vorhanden)
    genutzt = {*liste["pflicht"], *liste["empfohlen"]}
    return {
        "pflicht": [{"recht": r, "da": r in da} for r in liste["pflicht"]],
        "empfohlen": [{"recht": r, "da": r in da} for r in liste["empfohlen"]],
        "zu_viel": [r for r in dict.fromkeys(vorhanden) if r not in genutzt],
        "fehlend_pflicht": [r for r in liste["pflicht"] if r not in da],
    }

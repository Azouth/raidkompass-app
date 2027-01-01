"""Client fuer die GW2-API (Reiter "Mein Charakter"): liest nur, und nur, wenn der Reiter es
verlangt. Der Schluessel steht nur in der Kopfzeile `Authorization`, nie in Adresse, Datei,
Protokoll oder Meldung; Fehler werden zu `AbrufFehler(<code>)` ohne Eingabewerte. Antworten
kommen aus dem Zwischenspeicher, Fehlendes holt ein Hintergrund-Thread.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import shutil
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

from raidkompass import arcdps_quellen, eingabe, sprache
from raidkompass.abruf_fehler import AbrufFehler

# Modelle stehen in gw2modelle; `X as X` gibt sie fuer die bisherigen Aufrufer weiter.
from raidkompass.gw2modelle import BRIEFTASCHE as BRIEFTASCHE
from raidkompass.gw2modelle import CHARAKTERE as CHARAKTERE
from raidkompass.gw2modelle import KONTO_ANGEBOTE as KONTO_ANGEBOTE
from raidkompass.gw2modelle import MEISTERSCHAFTEN as MEISTERSCHAFTEN
from raidkompass.gw2modelle import (
    VORLAGEN,
    Item,
    Name,
    Tokeninfo,
    Werte,
    pruefen_gegen,
)
from raidkompass.gw2modelle import Basis as Basis
from raidkompass.gw2modelle import Charakter as Charakter
from raidkompass.gw2modelle import Id as Id
from raidkompass.gw2modelle import ItemDetails as ItemDetails
from raidkompass.gw2modelle import Kern as Kern
from raidkompass.gw2modelle import Konto as Konto
from raidkompass.gw2modelle import Kurz as Kurz
from raidkompass.gw2modelle import Preis as Preis
from raidkompass.gw2modelle import Text as Text
from raidkompass.gw2modelle import VaultAngebot as VaultAngebot
from raidkompass.gw2modelle import Vorlage as Vorlage
from raidkompass.konfig import konfig_datei
from raidkompass.zwischenspeicher import Zwischenspeicher

log = logging.getLogger("raidkompass")

UMGEBUNG = "GW2COACH_GW2API"
AUS = "aus"
KB = 1024
# Abruf(url, grenze, frist_s, kopf, erlaubt) -> Antwort; Fehler als AbrufFehler (app/abruf.py).
Abruf = Callable[..., bytes]

# ---------------------------------------------------------------- Pruefung und Antwort


def _gueltig(modell: Any) -> Callable[[object], bool]:
    """Pruefung fuer den Zwischenspeicher: ein veraenderter Eintrag gilt als fehlend."""

    def gueltig(daten: object) -> bool:
        try:
            pruefen_gegen(modell, daten)
        except AbrufFehler:
            return False
        return True

    return gueltig


@dataclass
class Antwort:
    """Ergebnis eines Abrufs: `daten` als einfaches JSON, `stand` als Zeit des Abrufs; `nicht_da`
    heisst, den Charakter gibt es nicht mehr (404).
    """

    status: str
    daten: Any = None
    stand: float | None = None
    alt: bool = False
    fehlende_rechte: list[str] = field(default_factory=list)


def basis(standard: str, umgebung: Mapping[str, str] | None = None) -> str | None:
    """Adresse fuer Abrufe: ArenaNet, die Attrappe an diesem PC, oder None (abgeschaltet)."""
    umgebung = os.environ if umgebung is None else umgebung
    wert = umgebung.get(UMGEBUNG)
    if not wert:
        return standard.rstrip("/")
    if wert == AUS:
        return None
    # Gleiche Regel wie die arcdps-Testquelle: nur HTTP an diesem PC mit Port, sonst aus.
    return arcdps_quellen.testbasis({arcdps_quellen.TESTQUELLE: wert})


def _cache_name(endpunkt: str, pfad: Mapping, params: Mapping) -> str:
    """Dateiname ohne Klartext (Charakternamen sind personenbezogen): SHA-256 der Anfrage."""
    roh = json.dumps([endpunkt, dict(pfad), dict(params)], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(roh.encode("utf8")).hexdigest()[:32]


# ---------------------------------------------------------------- Client


class Gw2Api:
    """Liest die GW2-API ueber Zwischenspeicher, Rechte-Pruefung und Takt. `angefragt` nennt die
    zuletzt angefragten Adressen ohne Schluessel (Tests und Protokoll).
    """

    def __init__(
        self,
        cache_ordner: str | Path,
        schluessel: Callable[[], str | None],
        abruf: Abruf | None = None,
        kfg: dict | None = None,
        umgebung: Mapping[str, str] | None = None,
        uhr: Callable[[], float] = time.time,
        takt_uhr: Callable[[], float] = time.monotonic,
        schlafen: Callable[[float], None] = time.sleep,
    ):
        # Eigene flache Kopie: Abstaende und Fristen lassen sich je Instanz umstellen (Tests).
        self.kfg = dict(kfg or konfig_datei("gw2api.json"))
        self.basis = basis(self.kfg["basis"], umgebung) if abruf else None
        self.ordner = Path(cache_ordner) / "gw2api"
        self._speicher = Zwischenspeicher(
            self.ordner, self.kfg["fehler_ttl_min"] * 60, uhr, art="GW2"
        )
        self._schluessel = schluessel
        self._abruf = abruf
        self._uhr = uhr
        self._takt_uhr = takt_uhr
        self._schlafen = schlafen
        self._takt = threading.Lock()
        self._letzte = -math.inf
        self._gesperrt_bis = -math.inf
        self._zustand = threading.Lock()
        # Rechte des Schluessels nur im Speicher; None = noch nicht gefragt.
        self._rechte: frozenset[str] | None = None
        # Name des Schluessels bei ArenaNet und Zeit der letzten erfolgreichen Pruefung.
        self._info: dict | None = None
        self._rechte_fehler: str | None = None
        self._rechte_versucht = -math.inf
        self._abgelehnt_seit: float | None = None
        self._ungueltig = False
        # Knopf "Aktualisieren": Kontodaten von vorher gelten als veraltet.
        self._veraltet_ab = -math.inf
        self.angefragt: deque[str] = deque(maxlen=100)

    # ------------------------------------------------------------ Schluessel und Rechte

    def muster_passt(self, schluessel: str) -> bool:
        """Ob der Text wie ein API-Schluessel aussieht (Tippfehler-Schutz)."""
        return bool(re.fullmatch(self.kfg["schluessel_muster"], schluessel))

    def pruefen(self, schluessel: str) -> dict:
        """Fragt `tokeninfo` mit einem neuen Schluessel (wartet, fuer die Einrichtung). Der
        Schluessel steht in keinem Ergebnis; `muster` heisst, dass nichts gesendet wurde.
        """
        schluessel = schluessel.strip()
        if self.basis is None:
            return {"status": "aus"}
        if not self.muster_passt(schluessel):
            return {"status": "muster"}
        for versuch in range(2):
            try:
                info = self._tokeninfo(schluessel)
            except AbrufFehler as fehler:
                if fehler.code in ("status_401", "status_403") and versuch == 0:
                    self._schlafen(self.kfg["wiederholen_s"])
                    continue
                status = "ungueltig" if fehler.code in ("status_401", "status_403") else None
                return {"status": status or self._status(fehler.code)}
            return {"status": "ok", "name": info["name"], "rechte": sorted(info["permissions"])}
        return {"status": "ungueltig"}

    def zuruecksetzen(self, rechte: list[str] | None = None, name: str | None = None) -> list[str]:
        """Neuer oder entfernter Schluessel: Zustand und Zwischenspeicher verwerfen. Abrufe mit dem
        alten Schluessel schreiben danach nichts mehr; die Sicherheit haengt am
        Generationszaehler, nicht am Warten. Gibt die noch vorhandenen Dateien zurueck.
        """
        self._speicher.neu_beginnen()
        with self._zustand:
            self._rechte = frozenset(rechte) if rechte is not None else None
            self._info = {"name": name, "geprueft": self._uhr()} if rechte is not None else None
            self._rechte_fehler = None
            self._rechte_versucht = -math.inf
            self._abgelehnt_seit = None
            self._ungueltig = False
        # Die Adressen enthalten Charakternamen; nach dem Entfernen bleibt davon nichts (#74).
        self.angefragt.clear()
        return self._ordner_leeren()

    def _ordner_leeren(self) -> list[str]:
        """Loescht den Zwischenspeicher; eine gesperrte Datei (Virenscanner, Explorer) bekommt
        weitere Versuche. Gibt die Dateien zurueck, die danach noch da sind."""
        for versuch in range(self.kfg["loeschen_versuche"]):
            if versuch:
                self._schlafen(self.kfg["loeschen_pause_s"])
            shutil.rmtree(self.ordner, ignore_errors=True)
            if not self.ordner.exists():
                return []
        return sorted(
            str(p.relative_to(self.ordner)) for p in self.ordner.rglob("*") if p.is_file()
        )

    def veraltet_markieren(self) -> None:
        """Knopf "Aktualisieren": Kontodaten (Frist bis `aktualisieren_bis_ttl_s`) beim naechsten
        Lesen neu holen, auch nach einem Fehler; bis dahin bleiben die alten sichtbar."""
        self._veraltet_ab = self._uhr()

    def info(self) -> dict | None:
        """Name des Schluessels bei ArenaNet und Zeit der letzten Pruefung (nur im Speicher)."""
        with self._zustand:
            return dict(self._info) if self._info else None

    def rechte(self) -> Antwort:
        """Rechte des gespeicherten Schluessels; der erste Aufruf je Start holt sie nebenher."""
        if self.basis is None or not self._schluessel():
            return Antwort("aus")
        with self._zustand:
            rechte, fehler, versucht = self._rechte, self._rechte_fehler, self._rechte_versucht
        if rechte is not None:
            return Antwort("ok", sorted(rechte))
        # Nach einem Fehlschlag nicht bei jedem Aufruf neu fragen, erst nach `fehler_ttl_min`.
        if fehler is not None and self._uhr() - versucht < self.kfg["fehler_ttl_min"] * 60:
            return Antwort(self._status(fehler))
        self._speicher.im_hintergrund("tokeninfo", self._rechte_holen)
        return Antwort("laedt")

    def _rechte_holen(self) -> None:
        """Hintergrund: tokeninfo mit dem gespeicherten Schluessel, Ergebnis nur im Speicher. Lief
        inzwischen `zuruecksetzen`, wird die Antwort verworfen.
        """
        stand = self._speicher.generation
        schluessel = self._schluessel()
        if not schluessel:
            return
        try:
            info = self._tokeninfo(schluessel)
        except AbrufFehler as fehler:
            if fehler.code in ("status_401", "status_403"):
                self._abgelehnt(stand)
            with self._zustand:
                if self._speicher.generation == stand:
                    self._rechte_fehler, self._rechte_versucht = fehler.code, self._uhr()
            return
        with self._zustand:
            if self._speicher.generation != stand:
                return
            self._rechte = frozenset(info["permissions"])
            self._info = {"name": info["name"], "geprueft": self._uhr()}
            self._rechte_fehler = None
            self._abgelehnt_seit, self._ungueltig = None, False

    def _tokeninfo(self, schluessel: str) -> dict:
        """tokeninfo ohne das Feld `id`; wird nie gespeichert."""
        e = self.kfg["endpunkte"]["tokeninfo"]
        url = self._adresse(e, {}, {})
        roh = self._anfrage(
            "tokeninfo", url, e["max_kb"], {"Authorization": f"Bearer {schluessel}"}, (200,)
        )
        daten = _json(roh)
        if isinstance(daten, dict):
            daten.pop("id", None)
        return pruefen_gegen(Tokeninfo, daten)

    # ------------------------------------------------------------ Abrufe

    def hole(
        self,
        name: str,
        modell: Any,
        *,
        pfad: Mapping[str, str | int] | None = None,
        params: Mapping[str, str] | None = None,
    ) -> Antwort:
        """Antwort des Endpunkts `name` aus `gw2api.json`, ohne zu warten; Fehlendes oder Veraltetes
        laedt im Hintergrund. `pfad` fuellt Platzhalter wie `{name}` (nur gepruefter `Name`).
        """
        e = self.kfg["endpunkte"][name]
        vorab = self._vorab(e)
        if vorab is not None:
            return vorab
        pfad = dict(pfad or {})
        if not all(_pfadwert_gueltig(w) for w in pfad.values()):
            return Antwort("format")
        params = dict(params or {})
        # Namen in der Sprache der App: eine andere als die Grundsprache steht in den Parametern und
        # damit im Dateinamen, damit nach dem Umschalten kein Name der alten Sprache aus dem
        # Zwischenspeicher kommt.
        if sprache.aktuell() != self.kfg["sprache"]:
            params.setdefault("lang", sprache.aktuell())
        cname = _cache_name(name, pfad, params)
        gueltig = _gueltig(modell)
        eintrag = self._speicher.lesen(cname, gueltig)
        # Feste Daten (Items, Werte, Raids) haben lange Fristen und frischt der Knopf nicht auf.
        frisch_ab = -math.inf
        if e["ttl_s"] <= self.kfg["aktualisieren_bis_ttl_s"]:
            frisch_ab = self._veraltet_ab
        daten, abruf, fehler = self._speicher.bewerten(eintrag, e["ttl_s"], frisch_ab)
        if abruf:
            # Stand beim Anstossen: wechselt der Schluessel vorher, verfaellt dieser Abruf.
            stand = self._speicher.generation

            def auffrischen() -> None:
                self._speicher.auffrischen(
                    cname,
                    e["ttl_s"],
                    lambda: self._holen(name, modell, pfad, params, stand),
                    gueltig,
                    frisch_ab,
                    stand,
                )

            self._speicher.im_hintergrund(cname, auffrischen)
        return self._antwort(eintrag, daten, abruf, fehler)

    def _ohne_fremde_felder(self, e: dict, daten: object) -> object:
        """Felder, fuer die dem Schluessel ein Recht fehlt, auf None. Das geschieht vor dem
        Speichern, damit der Wert auch nicht in der Datei steht, selbst wenn die Antwort ihn
        enthielt.
        """
        felder = e.get("felder_rechte")
        if not felder or not isinstance(daten, dict):
            return daten
        with self._zustand:
            rechte = self._rechte or frozenset()
        fremd = {f for f, noetig in felder.items() if not set(noetig) <= rechte}
        return {k: (None if k in fremd else v) for k, v in daten.items()}

    def hole_ids(self, name: str, ids, modell: Any) -> Antwort:
        """Sammelabruf `ids=` in Paketen zu `ids_max`; `daten` ist die Liste der gefundenen.
        Unbekannte IDs fehlen (206 und 404 sind kein Fehler).
        """
        ids = sorted({i for i in ids if eingabe.ganz(i, 0)})
        if not ids:
            return Antwort("ok", [])
        groesse = self.kfg["ids_max"]
        teile = [
            self.hole(
                name,
                list[modell],
                params={"ids": ",".join(map(str, ids[i : i + groesse]))},
            )
            for i in range(0, len(ids), groesse)
        ]
        return zusammen(teile, lambda listen: [x for liste in listen for x in liste])

    def ausruestung_laden(self, charakter: str) -> Antwort:
        """Vorlagen eines Charakters mit allen Items und Werten, inklusive fest eingebauter Runen
        und Sigille. Solange ein Teil fehlt, ist der Status `laedt`.
        """
        vorlagen = self.hole("vorlagen", VORLAGEN, pfad={"name": charakter})
        if vorlagen.daten is None:
            return vorlagen
        teile = [t for v in vorlagen.daten for t in v["equipment"]]
        ids = {i for t in teile for i in (t["id"], *t["upgrades"], *t["infusions"])}
        items = self.hole_ids("items", ids, Item)
        if items.daten is None:
            return zusammen([vorlagen, items], lambda _: None)
        bekannt = {i["id"]: i for i in items.daten}
        fest = {
            i["details"][feld]
            for i in bekannt.values()
            for feld in ("suffix_item_id", "secondary_suffix_item_id")
            if i["details"] and i["details"][feld] is not None
        }
        runen = self.hole_ids("items", fest - set(bekannt), Item)
        werte_ids = {t["stats"]["id"] for t in teile if t["stats"]} | {
            i["details"]["infix_upgrade"]["id"]
            for i in bekannt.values()
            if i["details"] and i["details"]["infix_upgrade"]
        }
        werte = self.hole_ids("werte", werte_ids, Werte)
        alle = [vorlagen, items, runen, werte]
        if any(a.daten is None for a in alle):
            return zusammen(alle, lambda _: None)
        bekannt |= {i["id"]: i for i in runen.daten}
        return zusammen(
            alle,
            lambda _: {
                "vorlagen": vorlagen.daten,
                "items": bekannt,
                "werte": {w["id"]: w for w in werte.daten},
            },
        )

    def warten(self, timeout_s: float | None = None) -> None:
        """Wartet, bis alle Hintergrund-Abrufe fertig sind (Tests und Kommandozeile)."""
        self._speicher.warten(timeout_s)

    # ------------------------------------------------------------ intern

    def _vorab(self, e: dict) -> Antwort | None:
        """Antwort ohne Abruf: aus, Rechte unbekannt oder ein Recht fehlt. Ohne gespeicherten
        Schluessel fragt der Client gar nichts, auch nichts Oeffentliches.
        """
        if self.basis is None or not self._schluessel():
            return Antwort("aus")
        if e["rechte"] is None:
            return None
        rechte = self.rechte()
        if rechte.status != "ok":
            return rechte
        fehlend = [r for r in e["rechte"] if r not in rechte.daten]
        return Antwort("recht_fehlt", fehlende_rechte=fehlend) if fehlend else None

    def _holen(self, name: str, modell: Any, pfad: dict, params: dict, stand: int) -> object:
        """Ein Abruf mit Pruefung; Fehler als AbrufFehler mit Code. Die Antwort eines alten
        Schluessels (`stand`) aendert den Zustand des neuen nicht.
        """
        e = self.kfg["endpunkte"][name]
        kopf = None
        if e["rechte"] is not None:
            schluessel = self._schluessel()
            if not schluessel:
                raise AbrufFehler("kein_schluessel")
            kopf = {"Authorization": f"Bearer {schluessel}"}
        sammel = "ids" in params
        try:
            roh = self._anfrage(name, self._adresse(e, pfad, params), e["max_kb"], kopf, (200, 206))
        except AbrufFehler as fehler:
            if sammel and fehler.code == "status_404":
                return []  # alle IDs unbekannt
            if kopf and fehler.code in ("status_401", "status_403"):
                self._abgelehnt(stand)
            log.info("GW2-API: %s scheitert (%s)", name, fehler.code)
            raise
        if kopf:
            with self._zustand:
                if self._speicher.generation == stand:
                    self._abgelehnt_seit, self._ungueltig = None, False
        try:
            return self._ohne_fremde_felder(e, pruefen_gegen(modell, _json(roh)))
        except AbrufFehler as fehler:
            log.info("GW2-API: %s scheitert (%s)", name, fehler.code)
            raise

    def _adresse(self, e: dict, pfad: dict, params: dict) -> str:
        """Volle Adresse; Platzhalter kodiert (`quote(..., safe="")`), Schema und Sprache dazu
        (Grundsprache, wenn `params` keine `lang` nennt)."""
        weg = e["pfad"].format(**{k: quote(str(v), safe="") for k, v in pfad.items()})
        anfrage = {
            **e.get("params", {}),
            "lang": self.kfg["sprache"],
            **params,
            # Ein Endpunkt kann ein eigenes Schema verlangen (Relikt nur mit `latest`).
            "v": e.get("schema", self.kfg["schema"]),
        }
        return f"{self.basis}{weg}?{urlencode(anfrage)}"

    def _anfrage(
        self, name: str, url: str, max_kb: int, kopf: dict | None, erlaubt: tuple[int, ...]
    ) -> bytes:
        """Ein Abruf im Takt und ausserhalb einer 429-Sperre. `abstand_ms` gilt ab Beginn und ab
        Ende der vorigen Anfrage, weil der erste Abruf lange dauern kann.
        """
        with self._takt:
            jetzt = self._takt_uhr()
            if jetzt < self._gesperrt_bis:
                raise AbrufFehler("gesperrt")
            pause = self._letzte + self.kfg["abstand_ms"] / 1000 - jetzt
            if pause > 0:
                self._schlafen(pause)
            self._letzte = self._takt_uhr()
        self.angefragt.append(url.removeprefix(self.basis or ""))
        frist_s = self.kfg["endpunkte"][name].get("timeout_s", self.kfg["timeout_s"])
        try:
            return self._abruf(url, max_kb * KB, frist_s, kopf, erlaubt)
        except AbrufFehler as fehler:
            if fehler.code == "status_429":
                with self._takt:
                    self._gesperrt_bis = self._takt_uhr() + self.kfg["sperre_429_s"]
            raise AbrufFehler(fehler.code) from None
        finally:
            with self._takt:
                self._letzte = max(self._letzte, self._takt_uhr())

    def _abgelehnt(self, stand: int) -> None:
        """401/403: erst die zweite Ablehnung nach `ungueltig_nach_s` heisst ungueltig; ein alter
        Schluessel zaehlt nicht.
        """
        jetzt = self._uhr()
        with self._zustand:
            if self._speicher.generation != stand:
                return
            if self._abgelehnt_seit is None:
                self._abgelehnt_seit = jetzt
            elif jetzt - self._abgelehnt_seit >= self.kfg["ungueltig_nach_s"]:
                self._ungueltig = True

    def _status(self, code: str | None) -> str:
        """Status zu einem Fehlercode."""
        if code in ("status_401", "status_403"):
            return "ungueltig" if self._ungueltig else "nicht_erreichbar"
        if code == "status_404":
            return "nicht_da"
        if code in ("status_429", "gesperrt"):
            return "zu_viele"
        if code in ("json", "format", "zu_gross"):
            return "format"
        if code == "kein_schluessel":
            return "aus"
        return "nicht_erreichbar"

    def _antwort(self, eintrag: dict | None, daten, abruf: bool, fehler: str | None) -> Antwort:
        """Antwort aus einem bewerteten Cache-Eintrag."""
        stand = eintrag["geholt"] if eintrag and "daten" in eintrag else None
        if daten is not None:
            status = self._status(fehler) if fehler and not abruf else "ok"
            return Antwort(status, daten, stand, alt=abruf or bool(fehler))
        if abruf:
            return Antwort("laedt")
        return Antwort(self._status(fehler))


def _json(roh: bytes) -> object:
    """JSON einer Antwort; Fehler ohne Inhalt."""
    try:
        return json.loads(roh)
    except (ValueError, RecursionError):
        raise AbrufFehler("json") from None


def _pfadwert_gueltig(wert: object) -> bool:
    """Platzhalter in einer Adresse: gepruefter Name oder nicht negative Zahl. "." und ".." nie:
    beim Normalisieren (RFC 3986) wuerde daraus ein anderer Pfad.
    """
    if isinstance(wert, int) and not isinstance(wert, bool):
        return wert >= 0
    if wert in (".", ".."):
        return False
    try:
        pruefen_gegen(Name, wert)
    except AbrufFehler:
        return False
    return True


# Reihenfolge, in der ein Status einen anderen beim Zusammenfassen ueberstimmt.
_VORRANG = (
    "aus",
    "ungueltig",
    "recht_fehlt",
    "nicht_da",
    "laedt",
    "zu_viele",
    "format",
    "nicht_erreichbar",
)


def zusammen(teile: list[Antwort], bauen: Callable[[list], object]) -> Antwort:
    """Fasst Teilantworten zusammen: wichtigster Status, aeltester Stand, Daten nur wenn alle da."""
    status = next((s for s in _VORRANG if any(t.status == s for t in teile)), "ok")
    fehlend = sorted({r for t in teile for r in t.fehlende_rechte})
    if any(t.daten is None for t in teile):
        return Antwort(status, fehlende_rechte=fehlend)
    staende = [t.stand for t in teile if t.stand is not None]
    return Antwort(
        status,
        bauen([t.daten for t in teile]),
        min(staende) if staende else None,
        alt=any(t.alt for t in teile),
        fehlende_rechte=fehlend,
    )

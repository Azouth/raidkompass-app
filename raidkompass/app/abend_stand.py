"""Stand der laufenden Raid-Abende in der App aus `willkommen.abende`, dem Push `abend` und `GET
/v1/abende` (Rueckfall); ein aelterer Stand ueberschreibt nie einen neueren. Zum gewaehlten Abend
liegt eine Kopie der Plaene im Cache, neu geholt bei anderer `plan_version`. Zum Server geht ein
Plan nur mit "An Gruppe senden".
"""

from __future__ import annotations

import base64
import json
import logging
import re
import secrets
import sqlite3
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from raidkompass import einstellungen, guide_eigen
from raidkompass.abend_zuordnung import epoche
from raidkompass.app.server_verbindung import ServerNichtErreichbar, ServerVerbindung
from raidkompass.dateien import atomar_schreiben
from raidkompass.datenbank import Datenbank
from raidkompass.konfig import konfig_datei

log = logging.getLogger(__name__)

ZEIT_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
MODI = ("normal", "cm", "lcm")
HEX64 = re.compile(r"[0-9a-f]{64}")
CACHE_NAME = re.compile(r"abend_(\d+)\.json")
# Fehlercodes des Servers, die die Oberflaeche kennt; alles andere wird `unerwartet`.
BEKANNTE_FEHLER = frozenset(
    {
        "anmeldung_noetig",
        "abend_voll",
        "bestaetigung_fehlt",
        "entfernt",
        "gesperrt",
        "nicht_dein_abend",
        "nicht_freigegeben",
        "plan_neuer",
        "recht_pausiert",
        "rolle_fehlt",
        "termin_zu",
        "unbekannt",
        "update_noetig",
        "ungueltig",
        "zu_frueh",
        "zu_gross",
        "zu_viele_anfragen",
    }
)
OEFFENTLICH = (
    "id",
    "lead_id",
    "lead_name",
    "start",
    "auto_ende",
    "plan_version",
    "termin_id",
    "termin_titel",
)


def _ganzzahl(wert: object) -> bool:
    """Ganze Zahl, aber kein Wahrheitswert."""
    return isinstance(wert, int) and not isinstance(wert, bool)


def _eintrag(roh: object) -> dict | None:
    """Ein Abend aus einer Server-Nachricht (Vertrag 4.2) oder None, wenn etwas nicht stimmt."""
    if not isinstance(roh, dict):
        return None
    zahlen = [roh.get(k) for k in ("id", "lead_id", "plan_version")]
    texte = [roh.get(k) for k in ("lead_name", "start", "auto_ende", "salz")]
    kuerzel = roh.get("kuerzel")
    if not all(_ganzzahl(z) for z in zahlen) or zahlen[0] < 1 or zahlen[2] < 0:
        return None
    if (
        not all(isinstance(t, str) for t in texte)
        or epoche(texte[1]) is None
        or epoche(texte[2]) is None
    ):
        return None
    if not isinstance(kuerzel, list) or len(kuerzel) > 3:
        return None
    if not all(isinstance(k, str) and HEX64.fullmatch(k) for k in kuerzel):
        return None
    # Termin; ein aelterer Server schickt die Felder nicht, dann ohne Termin.
    termin_id, titel = roh.get("termin_id"), roh.get("termin_titel")
    if termin_id is not None and (not _ganzzahl(termin_id) or termin_id < 1):
        return None
    if titel is not None and not isinstance(titel, str):
        return None
    return {
        "id": zahlen[0],
        "lead_id": zahlen[1],
        "lead_name": texte[0][:80],
        "start": texte[1],
        "auto_ende": texte[2],
        "plan_version": zahlen[2],
        "salz": texte[3][:64],
        "kuerzel": kuerzel,
        "termin_id": termin_id,
        "termin_titel": titel[:120] if titel is not None and termin_id is not None else None,
        "ich_dabei": roh.get("ich_dabei") is True and termin_id is not None,
    }


def _oeffentlich(eintrag: dict) -> dict:
    """Der Abend ohne Salz und Kuerzel: das braucht die Oberflaeche nie."""
    return {k: eintrag[k] for k in OEFFENTLICH}


def _plaene_pruefen(roh: object) -> dict | None:
    """`{slug: {modus: Plan}}` ohne Unbrauchbares; None, wenn es gar keine Form hat."""
    if not isinstance(roh, dict):
        return None
    sauber: dict[str, dict] = {}
    for slug, je_modus in roh.items():
        if not guide_eigen.slug_gueltig(slug) or not isinstance(je_modus, dict):
            continue
        plaene = {m: p for m, p in je_modus.items() if m in MODI and isinstance(p, dict)}
        if plaene:
            sauber[slug] = plaene
    return sauber


ENTFERNT_FELDER = ("slug", "modus", "art", "eintrag_id", "grund", "von", "zeit", "text_hash")


def _entfernt_pruefen(roh: object) -> list[dict]:
    """Vom Server entfernte Eintraege des eigenen Abends (nur der Lead bekommt sie), nur Texte."""
    if not isinstance(roh, list):
        return []
    return [
        {k: e[k][:200] for k in ENTFERNT_FELDER}
        for e in roh[:200]
        if isinstance(e, dict) and all(isinstance(e.get(k), str) for k in ENTFERNT_FELDER)
    ]


def _jetzt_utc() -> str:
    return datetime.now(UTC).strftime(ZEIT_FORMAT)


class AbendStand:
    """Abende des Servers, wie diese App sie kennt (Nummern der Server-Abende, Vertrag 4.2)."""

    def __init__(
        self,
        ordner: Path,
        server: ServerVerbindung | None,
        db: Datenbank | None = None,
        ich_id: Callable[[], int | None] = lambda: None,
        live_verbunden: Callable[[], bool] = lambda: False,
        kuerzel_rechnen: Callable[[str], list[str]] = lambda salz: [],
        uhr: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ordner = Path(ordner)
        self._server = server
        self._db = db
        self._ich_id = ich_id
        self._live_verbunden = live_verbunden
        self._kuerzel_rechnen = kuerzel_rechnen
        self._uhr = uhr
        self._cfg = konfig_datei("app.json")["abend_live"]
        self._sperre = threading.RLock()
        self._abende: list[dict] = []
        self._kennt = True  # False: der Server antwortet nicht auf /v1/abende (alte Version)
        self._stand_epoche: float | None = None
        self._versatz = 0.0
        self._letzte_abfrage: float | None = None
        self._abfrage_angefordert = False
        self._plan_pause_bis: dict[int, float] = {}
        # Laufende Plan-Abrufe je Abend; True: waehrenddessen kam eine Frage, danach noch einmal.
        self._abruf: dict[int, bool] = {}
        # Meldet das Ende eines Abrufs (samt Folgeabruf); darauf wartet der Sendeweg nach 409.
        self._abruf_fertig = threading.Condition(self._sperre)
        self._kopien: dict[int, dict] = {}
        wahl = einstellungen.laden(self._ordner).get("abend_gewaehlt")
        self._gewaehlt: int | None = wahl if _ganzzahl(wahl) else None

    # ------------------------------------------------------------ Lesen

    def liste(self) -> list[dict]:
        """Laufende Abende wie `abende[]` in Vertrag 4.2, ohne `salz` und `kuerzel`."""
        with self._sperre:
            return [_oeffentlich(a) for a in self._abende]

    def kennung(self) -> list[str]:
        """Wer welchen Abend seit wann leitet, ohne Plan-Stand. Aendert sich nur bei Start, Ende und
        neuem Lead; der Puls reicht das an die Oberflaeche, ein neuer Plan-Stand soll die Seite
        nicht neu zeichnen.
        """
        with self._sperre:
            return [f"{a['id']}:{a['lead_id']}:{a['start']}" for a in self._abende]

    def roh(self) -> list[dict]:
        """Laufende Abende mit Salz und Kuerzeln (Zuordnung, Spur Z); nie zur Oberflaeche."""
        with self._sperre:
            return [dict(a) for a in self._abende]

    def versatz_s(self) -> float:
        """Serverzeit minus Zeit dieses PCs in Sekunden, aus dem letzten Stand."""
        with self._sperre:
            return self._versatz

    def server_kennt_abende(self) -> bool:
        """False, wenn der Server `/v1/abende` nicht kennt (alte Version); das ist kein Fehler."""
        with self._sperre:
            return self._kennt

    def gewaehlt(self) -> int | None:
        """Server-Nummer des Abends, den das Mitglied gewaehlt hat; None ohne Wahl."""
        with self._sperre:
            return self._gewaehlt

    def kuerzel_vorgabe(self) -> bool:
        """Ob der Haken "Konten zuordnen" gesetzt ist; ab Werk aus, weil die Zuordnung freiwillig
        ist.
        """
        return einstellungen.laden(self._ordner).get("abend_kuerzel") is True

    def kuerzel_merken(self, an: bool) -> None:
        """Merkt die Wahl des Hakens ueber Neustarts hinweg."""
        einstellungen.setzen(self._ordner, "abend_kuerzel", bool(an))

    def eigener(self) -> dict | None:
        """Der laufende Abend dieses Leads (Eintrag wie in 4.2 plus `kuerzel_an`); None ohne."""
        ich = self._ich_id()
        with self._sperre:
            for a in self._abende:
                if ich is not None and a["lead_id"] == ich:
                    return {**_oeffentlich(a), "kuerzel_an": bool(a["kuerzel"])}
        return None

    def plan(self, slug: str, modus: str) -> dict | None:
        """Plan (Format 4.4) des gewaehlten Abends fuer Boss und Modus aus der Kopie; None ohne."""
        with self._sperre:
            nummer = self._gewaehlt
            kopie = self._kopie(nummer) if nummer is not None else None
        if kopie is None:
            return None
        return kopie["plaene"].get(slug, {}).get(modus)

    def nur_betreiber(self) -> bool:
        """Ob eine Meldung ueber den gewaehlten Abend nur an den Betreiber geht (der Lead ist
        Gildenleitung); der Melden-Dialog sagt es vorher.
        """
        with self._sperre:
            nummer = self._gewaehlt
            kopie = self._kopie(nummer) if nummer is not None else None
        return bool(kopie and kopie["nur_betreiber"])

    def gesendet(self) -> dict | None:
        """Kopie des eigenen laufenden Abends: {plan_version, plaene, entfernt, bestaetigt}, also
        was die Gruppe sieht; None ohne eigenen Abend oder bevor die Kopie da ist."""
        eigener = self.eigener()
        if eigener is None:
            return None
        with self._sperre:
            fehlt = self._kopie(eigener["id"]) is None
        if fehlt and self._server is not None:
            self._kopie_holen(eigener["id"], self._uhr())  # gleich holen, mit Pause nach Fehlern
        with self._sperre:
            kopie = self._kopie(eigener["id"])
            return json.loads(json.dumps(kopie)) if kopie is not None else None

    # ------------------------------------------------------------ Wahl

    def waehlen(self, abend_id: int | None) -> bool:
        """Merkt die Wahl (None: keiner); False, wenn es den Abend nicht (mehr) gibt."""
        with self._sperre:
            if abend_id is not None and abend_id not in {a["id"] for a in self._abende}:
                return False
            self._wahl_setzen(abend_id)
            return True

    def _wahl_setzen(self, abend_id: int | None) -> None:
        """Wahl im Speicher und in der Einstellungsdatei (Sperre gehalten)."""
        if self._gewaehlt != abend_id:
            self._gewaehlt = abend_id
            einstellungen.setzen(self._ordner, "abend_gewaehlt", abend_id)
            self._plan_pause_bis.clear()

    # ------------------------------------------------------------ Stand aufnehmen

    def aufnehmen(self, nachricht: object) -> None:
        """Nimmt `willkommen` oder den Push `abend` auf. Ohne Feld `abende` (Server ohne
        Raid-Abende) gibt es keinen Abend und keinen Fehler; Unbrauchbares wird ignoriert, der
        naechste Stand heilt es.
        """
        if not isinstance(nachricht, dict):
            return
        if nachricht.get("typ") == "willkommen":
            # Eine neue Verbindung ist massgebend, auch wenn die Serveruhr sprang.
            with self._sperre:
                self._stand_epoche = None
        if "abende" in nachricht:
            self._uebernehmen(nachricht["abende"], nachricht.get("server_zeit"))
        elif nachricht.get("typ") == "willkommen":
            self._uebernehmen([], nachricht.get("server_zeit"), kennt=False)

    def _uebernehmen(self, roh: object, zeit: object, kennt: bool = True) -> None:
        """Setzt die Liste, wenn der Stand nicht aelter ist als der bekannte."""
        if not isinstance(roh, list):
            return
        abende = [e for e in map(_eintrag, roh[: self._cfg["abende_max"]]) if e]
        serverzeit = epoche(zeit)
        with self._sperre:
            if (
                serverzeit is not None
                and self._stand_epoche is not None
                and serverzeit < self._stand_epoche
            ):
                return
            if serverzeit is not None:
                self._stand_epoche = serverzeit
                self._versatz = serverzeit - time.time()
            self._abende = abende
            self._kennt = kennt
            nummern = {a["id"] for a in abende}
            if self._gewaehlt is not None and self._gewaehlt not in nummern:
                self._wahl_setzen(None)
            self._automatisch_waehlen(abende)
            self._kopien_aufraeumen(nummern)
        if kennt:
            self._lokal_abgleichen(abende)

    def _automatisch_waehlen(self, abende: list[dict]) -> None:
        """Abend aus einem Termin, fuer den das Mitglied "dabei" ist: von selbst waehlen, wenn
        keiner gewaehlt ist, je Abend nur einmal (Plan Raid-Anmeldung 3.5; Sperre gehalten)."""
        if self._gewaehlt is not None:
            return
        zuletzt = einstellungen.laden(self._ordner).get("abend_auto_zuletzt")
        for a in abende:
            if a["ich_dabei"] and a["id"] != zuletzt:
                self._wahl_setzen(a["id"])
                einstellungen.setzen(self._ordner, "abend_auto_zuletzt", a["id"])
                return

    def _kopien_aufraeumen(self, nummern: set[int]) -> None:
        """Loescht Plan-Kopien von Abenden, die nicht (mehr) laufen (Sperre gehalten)."""
        for nummer in [n for n in self._kopien if n not in nummern]:
            del self._kopien[nummer]
        ordner = self._ordner / "cache"
        if not ordner.is_dir():
            return
        for datei in ordner.glob("abend_*"):
            treffer = CACHE_NAME.fullmatch(datei.name)
            if treffer is None or int(treffer[1]) not in nummern:
                datei.unlink(missing_ok=True)

    def leeren(self) -> None:
        """Abmelden oder Konto geloescht: Liste, Wahl und alle Plan-Kopien vergessen."""
        with self._sperre:
            self._abende, self._stand_epoche = [], None
            self._wahl_setzen(None)
            self._kopien_aufraeumen(set())

    # ------------------------------------------------------------ App-Datenbank des Leads

    def _lokal_abgleichen(self, abende: list[dict]) -> None:
        """Haelt die Abende des Leads in der App-Datenbank mit dem Server zusammen: ein laufender
        Abend ohne Zeile (auf anderem PC gestartet) bekommt eine, eine Zeile ohne laufenden Abend
        endet.
        """
        if self._db is None:
            return
        ich = self._ich_id()
        laufend = {a["id"] for a in abende}
        try:
            zeilen = self._db.abende()
            bekannt = {z["server_id"] for z in zeilen if z["server_id"] is not None}
            for z in zeilen:
                offen = z["server_id"] is not None and z["ende_utc"] is None
                if offen and z["server_id"] not in laufend:
                    self._db.abend_beenden(z["id"], _jetzt_utc())
            for a in abende:
                if ich is not None and a["lead_id"] == ich and a["id"] not in bekannt:
                    self._db.abend_anlegen(a["start"], a["auto_ende"], a["id"], bool(a["kuerzel"]))
        except sqlite3.Error:
            # Der Live-Thread ruft das auf: eine gesperrte Datenbank darf ihn nicht beenden; der
            # naechste Stand gleicht es aus.
            log.warning("Abend in der App-Datenbank nicht abgeglichen")

    # ------------------------------------------------------------ Hintergrund

    def oeffnen(self) -> None:
        """Ein Guide oder die Abend-Wahl geht auf: der naechste Takt fragt, wenn Abende laufen."""
        with self._sperre:
            frisch = self._letzte_abfrage is not None and (
                self._uhr() - self._letzte_abfrage < self._cfg["oeffnen_min_s"]
            )
            if self._abende and not frisch:
                self._abfrage_angefordert = True

    def takt(self) -> None:
        """Ein Hintergrund-Takt (`Betrieb.takt`, nur bei freiem Zugang): Abfragen und Plan holen."""
        if self._server is None:
            return
        jetzt = self._uhr()
        with self._sperre:
            fragen = self._abfrage_angefordert or (
                (bool(self._abende) or not self._live_verbunden())
                and (
                    self._letzte_abfrage is None
                    or jetzt - self._letzte_abfrage >= self._cfg["abfrage_s"]
                )
            )
        if fragen:
            self._abfragen(jetzt)
        self._plan_holen(jetzt)

    def _abfragen(self, jetzt: float) -> None:
        """`GET /v1/abende`; ohne Netz oder bei unbekannter Adresse bleibt der Stand, wie er ist."""
        with self._sperre:
            self._letzte_abfrage, self._abfrage_angefordert = jetzt, False
        try:
            antwort = self._server.abende()  # type: ignore[union-attr]
        except ServerNichtErreichbar:
            return
        if antwort.get("fehler") == "nicht_gefunden":
            self._uebernehmen([], None, kennt=False)
        elif "abende" in antwort:
            self._uebernehmen(antwort["abende"], antwort.get("server_zeit"))

    def plan_auffrischen(self, warten: bool = False) -> None:
        """Holt die Plan-Kopie des gewaehlten Abends sofort, wenn sie nicht zur Liste passt. Mit
        `warten` kehrt es erst nach laufendem Abruf samt Folgeabruf zurueck, damit der Sendeweg
        nach 409 nicht mit alter `basis` rechnet.
        """
        if self._server is not None:
            self._plan_holen(self._uhr(), warten)

    def _plan_holen(self, jetzt: float, warten: bool = False) -> None:
        """Holt die Plaene des gewaehlten und des eigenen Abends, wenn die Kopie nicht zur
        Listenversion passt."""
        eigener = self.eigener()
        with self._sperre:
            nummern = {self._gewaehlt, eigener["id"] if eigener else None} - {None}
        for nummer in sorted(nummern):
            self._kopie_holen(nummer, jetzt, warten)

    def _kopie_holen(self, nummer: int, jetzt: float, warten: bool = False) -> None:
        """Holt die Kopie, hoechstens ein Abruf je Abend gleichzeitig; wer waehrenddessen fragt,
        bekommt danach genau einen weiteren. Der Abruf laeuft im Thread des ersten Fragenden.
        """
        with self._sperre:
            if nummer in self._abruf:
                self._abruf[nummer] = True
                if warten:
                    self._abruf_fertig.wait_for(
                        lambda: nummer not in self._abruf, self._cfg["plan_warten_s"]
                    )
                return
            self._abruf[nummer] = False
        try:
            while True:
                self._einmal_holen(nummer, jetzt)
                with self._sperre:
                    if not self._abruf[nummer]:
                        del self._abruf[nummer]
                        self._abruf_fertig.notify_all()
                        return
                    self._abruf[nummer] = False
                jetzt = self._uhr()
        except BaseException:
            with self._sperre:
                self._abruf.pop(nummer, None)
                self._abruf_fertig.notify_all()
            raise

    def _einmal_holen(self, nummer: int, jetzt: float) -> None:
        """Eine Kopie holen (`GET /v1/abende/<nr>/plan`); nach einem Fehler erst nach der Pause."""
        with self._sperre:
            abend = next((a for a in self._abende if a["id"] == nummer), None)
            if abend is None or jetzt < self._plan_pause_bis.get(nummer, 0.0):
                return
            kopie = self._kopie(nummer)
            if kopie is not None and kopie["plan_version"] == abend["plan_version"]:
                return
            self._plan_pause_bis[nummer] = jetzt + self._cfg["plan_wiederholen_s"]
        try:
            antwort = self._server.abend_plaene(nummer)  # type: ignore[union-attr]
        except ServerNichtErreichbar:
            return
        plaene = _plaene_pruefen(antwort.get("plaene"))
        if plaene is None or not _ganzzahl(antwort.get("plan_version")):
            if antwort.get("fehler") == "unbekannt":
                with self._sperre:  # der Abend ist weg: die Liste gleich neu holen
                    self._letzte_abfrage = None
            return
        kopie = {
            "abend_id": nummer,
            "plan_version": antwort["plan_version"],
            "plaene": plaene,
            "entfernt": _entfernt_pruefen(antwort.get("entfernt")),
            "bestaetigt": antwort.get("bestaetigt") is True,
            "nur_betreiber": antwort.get("meldung_nur_betreiber") is True,
        }
        with self._sperre:
            self._kopie_schreiben(kopie)
            self._plan_pause_bis.pop(nummer, None)

    # ------------------------------------------------------------ Plan-Kopien auf der Platte

    def _kopie_pfad(self, nummer: int) -> Path:
        return self._ordner / "cache" / f"abend_{nummer}.json"

    def _kopie(self, nummer: int) -> dict | None:
        """Kopie eines Abends aus dem Speicher oder von der Platte; Kaputtes wird verworfen."""
        if nummer in self._kopien:
            return self._kopien[nummer]
        pfad = self._kopie_pfad(nummer)
        try:
            if pfad.stat().st_size > self._cfg["cache_max_kb"] * 1024:
                raise ValueError("zu gross")
            daten = json.loads(pfad.read_text(encoding="utf8"))
            plaene = _plaene_pruefen(daten.get("plaene")) if isinstance(daten, dict) else None
            if (
                plaene is None
                or daten.get("abend_id") != nummer
                or not _ganzzahl(daten.get("plan_version"))
            ):
                raise ValueError("falsche Form")
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            log.warning("Plan-Kopie des Abends verworfen (kaputt oder zu gross)")
            pfad.unlink(missing_ok=True)
            return None
        self._kopien[nummer] = {
            **daten,
            "plaene": plaene,
            "entfernt": _entfernt_pruefen(daten.get("entfernt")),
            "bestaetigt": daten.get("bestaetigt") is True,
            "nur_betreiber": daten.get("nur_betreiber") is True,
        }
        return self._kopien[nummer]

    def _kopie_schreiben(self, kopie: dict) -> None:
        """Schreibt die Kopie atomar und merkt sie im Speicher (Sperre gehalten)."""
        pfad = self._kopie_pfad(kopie["abend_id"])
        inhalt = json.dumps(kopie, ensure_ascii=False).encode("utf8")
        if len(inhalt) > self._cfg["cache_max_kb"] * 1024:
            return
        pfad.parent.mkdir(parents=True, exist_ok=True)
        atomar_schreiben(pfad, inhalt)
        self._kopien[kopie["abend_id"]] = kopie

    # ------------------------------------------------------------ Aktionen des Leads

    @staticmethod
    def _fehler(antwort: dict) -> dict:
        """Fehlerantwort fuer die Oberflaeche: bekannte Codes, sonst `unerwartet`."""
        code = antwort.get("fehler")
        if code == "nicht_gefunden":
            return {"fehler": "server_kennt_abende_nicht"}
        if code not in BEKANNTE_FEHLER:
            return {"fehler": "unerwartet"}
        ab = antwort.get("ab")
        if code == "zu_frueh" and isinstance(ab, str) and epoche(ab) is not None:
            return {"fehler": code, "ab": ab[:20]}  # Start aus dem Termin erst ab dieser Zeit
        meldungen = antwort.get("meldungen")
        if isinstance(meldungen, list):
            return {"fehler": code, "meldungen": [str(m)[:60] for m in meldungen[:20]]}
        if code == "recht_pausiert":
            bis = antwort.get("bis")
            return {"fehler": code, "bis": bis[:20] if isinstance(bis, str) else None}
        if code == "entfernt" and isinstance(antwort.get("eintraege"), list):
            return {"fehler": code, "eintraege": [str(e)[:60] for e in antwort["eintraege"][:20]]}
        return {"fehler": code}

    def _einfuegen(self, abend: dict) -> None:
        """Nimmt einen neuen Abend (Antwort auf Start) in die Liste auf."""
        with self._sperre:
            self._abende = [a for a in self._abende if a["id"] != abend["id"]] + [abend]
            self._abende.sort(key=lambda a: a["id"])
        self._lokal_abgleichen(self.roh())

    def starten(self, kuerzel_an: bool, termin_id: int | None = None) -> dict:
        """Startet den Abend des Leads; mit `kuerzel_an` gehen Kontokuerzel mit, mit `termin_id` aus
        einem Raid-Termin. Plaene gehen nicht mit. Laeuft schon einer: `{fehler: "laeuft_schon",
        abend}`.
        """
        if self._server is None:
            return {"fehler": "kein_server"}
        salz = base64.b64encode(secrets.token_bytes(16)).decode()
        kuerzel = self._kuerzel_rechnen(salz)[:3] if kuerzel_an else []
        try:
            antwort = self._server.abend_starten(salz, kuerzel, termin_id)
        except ServerNichtErreichbar as fehler:
            return {"fehler": fehler.code}
        abend = _eintrag(antwort.get("abend"))
        if abend is None:
            return self._fehler(antwort)
        self._einfuegen(abend)
        gemeldet = {"abend": {**_oeffentlich(abend), "kuerzel_an": bool(abend["kuerzel"])}}
        if kuerzel_an and not abend["kuerzel"]:
            # Ohne ein bekanntes Konto (noch kein Log eingelesen) laeuft der Abend ohne Zuordnung.
            gemeldet["kuerzel_leer"] = True
        return {"fehler": "laeuft_schon", **gemeldet} if antwort.get("fehler") else gemeldet

    def beenden(self) -> dict:
        """Beendet den eigenen laufenden Abend; `{ok: True}` auch, wenn er schon zu Ende war."""
        if self._server is None:
            return {"fehler": "kein_server"}
        eigener = self.eigener()
        if eigener is None:
            return {"fehler": "kein_abend"}
        try:
            antwort = self._server.abend_beenden(eigener["id"])
        except ServerNichtErreichbar as fehler:
            return {"fehler": fehler.code}
        if not antwort.get("ok") and antwort.get("fehler") != "unbekannt":
            return self._fehler(antwort)
        with self._sperre:
            self._abende = [a for a in self._abende if a["id"] != eigener["id"]]
            if self._gewaehlt == eigener["id"]:
                self._wahl_setzen(None)
            self._kopien_aufraeumen({a["id"] for a in self._abende})
        self._lokal_abgleichen(self.roh())
        return {"ok": True}

    def plan_senden(
        self,
        slug: str,
        modus: str,
        inhalt: dict | None,
        bestaetigt: int | None = None,
        basis: int | None = None,
        abend_id: int | None = None,
    ) -> dict:
        """Sendet den Plan fuer Boss und Modus an die Gruppe des laufenden Abends (None: loeschen).
        Das erste Senden braucht die bestaetigte Warnung; bei veralteter `basis` kommt `{fehler:
        "veraltet"}`, bei Abendwechsel `{fehler: "wechsel"}`.
        """
        if self._server is None:
            return {"fehler": "kein_server"}
        if not guide_eigen.slug_gueltig(slug) or modus not in MODI:
            return {"fehler": "ungueltig"}
        if inhalt is not None and not isinstance(inhalt, dict):
            return {"fehler": "ungueltig"}
        eigener = self.eigener()
        if eigener is None:
            return {"fehler": "kein_abend"}
        if abend_id is not None and eigener["id"] != abend_id:
            return {"fehler": "wechsel"}
        try:
            if inhalt is None:
                antwort = self._server.abend_plan_loeschen(eigener["id"], slug, modus, basis)
            else:
                antwort = self._server.abend_plan_setzen(
                    eigener["id"], slug, modus, inhalt, bestaetigt, basis
                )
        except ServerNichtErreichbar as fehler:
            return {"fehler": fehler.code}
        if antwort.get("fehler") == "veraltet":
            self._version_merken(eigener["id"], antwort.get("plan_version"))
            return {"fehler": "veraltet"}
        if not _ganzzahl(antwort.get("plan_version")):
            return self._fehler(antwort)
        with self._sperre:
            version = antwort["plan_version"]
            for a in self._abende:
                if a["id"] == eigener["id"]:
                    a["plan_version"] = max(a["plan_version"], version)
            self._kopie_nachtragen(eigener["id"], slug, modus, inhalt, version, bestaetigt)
        return {"plan_version": antwort["plan_version"]}

    def _version_merken(self, nummer: int, version: object) -> None:
        """Eine neuere Planversion als die der Liste (aus einer 409-Antwort) gilt sofort."""
        if not _ganzzahl(version):
            return
        with self._sperre:
            for a in self._abende:
                if a["id"] == nummer:
                    a["plan_version"] = max(a["plan_version"], version)
            self._plan_pause_bis.pop(nummer, None)

    def _kopie_nachtragen(
        self,
        nummer: int,
        slug: str,
        modus: str,
        inhalt: dict | None,
        version: int,
        bestaetigt: int | None,
    ) -> None:
        """Traegt das Gesendete in die Kopie des eigenen Abends ein (Sperre gehalten). Fehlt die
        Kopie oder ist sie aelter als eine Version davor, holt der Takt sie ganz."""
        kopie = self._kopie(nummer)
        if kopie is None or kopie["plan_version"] != version - 1:
            self._plan_pause_bis.pop(nummer, None)
            return
        plaene = kopie["plaene"]
        if inhalt is None:
            plaene.get(slug, {}).pop(modus, None)
            if slug in plaene and not plaene[slug]:
                del plaene[slug]
        else:
            plaene.setdefault(slug, {})[modus] = inhalt
        kopie["plan_version"] = version
        kopie["bestaetigt"] = kopie["bestaetigt"] or bestaetigt is not None
        self._kopie_schreiben(kopie)

"""Bewertungs-Teil der Api: die Spieler-Kampfseite. `kampf_bewertung` liefert alles, was Kampf- und
Startseite zeichnen. Das Netz blockiert nie: Wingman, Top-Log und Skill-Symbole kommen nur aus
dem Cache, Fehlendes holt ein Hintergrund-Thread (`nachladen`). Wingman-Werte holt `/v1/wingman`
mit der Anmeldung der App, nie gw2wingman direkt. Top-Log, Waffen und Rotationen nur mit
`tipps_schaden`.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from urllib.parse import urlsplit

from kern.ui.api_basis import fehler_abfangen

from raidkompass import (
    abend,
    bericht,
    dps_vergleich,
    ei,
    einstellungen,
    guides,
    katalog,
    rotation,
    squad,
    zusammenfassung,
)
from raidkompass.ansichten import Ansichten
from raidkompass.app.abruf import Abrufer
from raidkompass.app.api_lead import gestartete
from raidkompass.app.betrieb import Betrieb
from raidkompass.datenbank import ROLLEN, Datenbank
from raidkompass.konfig import Konfig, adresse_sicher, konfig_datei
from raidkompass.symbole import SCHLUESSEL, Symbole
from raidkompass.wingman import Wingman

log = logging.getLogger("raidkompass")

UMFAENGE = ("voll", "kurz")
TEXT_MAX = 40
# GW2-Kontonamen sind kurz ("Name.1234"); laengere Texte sind keine Figur dieses Kampfes.
KONTO_MAX = 64
# Lesefehler eines beschaedigten oder unerwarteten EI-JSON: die Seite meldet `bericht_fehler`.
LESEFEHLER = (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError)
_ZUGANG = threading.Lock()
# Unser Server spiegelt Wingmans Pfade (`/api/...`) hierunter (coach_server/wingman_spiegel.py).
WINGMAN_PFAD = "/v1/wingman"
# So viele Symbole zeigt keine Seite; mehr ist keine Anfrage der Oberflaeche.
SYMBOLE_MAX = 300


def _ganzzahl(wert) -> bool:
    return isinstance(wert, int) and not isinstance(wert, bool) and 0 < wert < 2**53


class BewertungApi:
    """Mixin fuer die Kampfseite; die nutzende Klasse setzt `_konfig`, `_db`, `_ansichten`,
    `_browser`, `_betrieb`."""

    _konfig: Konfig
    _db: Datenbank
    _ansichten: Ansichten
    _browser: Callable[[str], object]
    _betrieb: Betrieb

    # ------------------------------------------------------------ Zugaenge mit Cache

    def _wingman_zugang(self) -> Wingman:
        """Ein Wingman-Zugang je Api: Abrufe und Fehlersperren gelten fuer alle Seiten."""
        with _ZUGANG:
            if getattr(self, "_wingman_obj", None) is None:
                server = self._betrieb.server
                self._wingman_obj = Wingman(
                    self._konfig.daten_ordner / "cache",
                    abruf=Abrufer(zusatz=server.kopfzeilen) if server else Abrufer(),
                    quelle=server.basis + WINGMAN_PFAD if server else None,
                    bereit=(lambda: server.token() is not None) if server else (lambda: False),
                )
            return self._wingman_obj

    def _symbole_zugang(self) -> Symbole:
        """Der eine Symbol-Cache der App; der Betrieb laedt vor und stoppt ihn am Ende."""
        return self._betrieb.symbole

    # ------------------------------------------------------------ oeffentlich

    @fehler_abfangen
    def symbole_uris(self, schluessel: list) -> dict:
        """Symbole, die beim Zeichnen noch fehlten: `symbole` (Schluessel -> data-URI aus dem
        Cache), `laedt` und `ms` bis zur naechsten Frage. Nur Schluessel, nie Adressen.
        """
        if not isinstance(schluessel, list) or len(schluessel) > SYMBOLE_MAX:
            return {"fehler": "ungueltig"}
        gesucht = [s for s in schluessel if isinstance(s, str) and SCHLUESSEL.match(s)]
        zugang = self._symbole_zugang()
        return {
            "symbole": zugang.daten_uris(gesucht),
            "laedt": zugang.laedt(),
            "ms": zugang.kfg["nachladen_ms"],
        }

    @fehler_abfangen
    def kampf_bewertung(self, kampf_id: int | None = None, umfang: str = "voll") -> dict:
        """Bewertung eines Kampfes fuer mich; ohne Nummer der neueste eigene. `umfang` "kurz"
        (Startseite) liest das EI-JSON nicht und passt in die Spiegelansicht; "voll" ist die
        Kampfseite. `{"kampf": None}` heisst: noch kein Kampf.
        """
        if (kampf_id is not None and not _ganzzahl(kampf_id)) or umfang not in UMFAENGE:
            return {"fehler": "ungueltig"}
        ansicht = self._ansichten.kampf(kampf_id)
        if not ansicht:
            if kampf_id is not None:
                return {"fehler": "kampf_unbekannt"}
            return {"kampf_id": None} if umfang == "kurz" else {"kampf": None}
        kampf = ansicht["kampf"]
        try:
            b = bericht.bericht_fuer(self._konfig.daten_ordner, kampf["id"], self._db)
        except bericht.BerichtFehler as fehler:
            return {"fehler": fehler.code}
        except LESEFEHLER:
            log.exception("Bericht fuer Kampf %s nicht moeglich", kampf["id"])
            return {"fehler": "bericht_fehler"}
        ich = next((s for s in b["spieler"] if s["ich"]), None)
        cm = b["modus"] != "normal"
        zeile = self._db.kampf(kampf["id"])
        eingestellt = einstellungen.laden(self._konfig.daten_ordner)
        wingman = self._wingman_zugang()
        vergleich = dps_vergleich.vergleich(zeile, b, {}, False, wingman=wingman)
        if umfang == "kurz":
            return {
                "kampf_id": kampf["id"],
                "bereiche": zusammenfassung.bereiche(b, ich, vergleich) if ich else [],
                "downs": ich["downs"] if ich else None,
                "tode": ich["tode"] if ich else None,
            }
        werte = ansicht["werte"] or {}
        tipps_an = eingestellt.get("tipps_schaden")
        ergebnis = {
            "kampf": {**kampf, "spezialisierung": werte.get("spezialisierung")},
            "ich_nr": ich["nr"] if ich else None,
            "rolle_quelle": ich["rolle_quelle"] if ich else None,
            "kopf": zusammenfassung.kopf(b, ich, vergleich, cm),
            "bereiche": zusammenfassung.bereiche(b, ich, vergleich) if ich else [],
            "vergleich": vergleich,
            "tipps_schaden": tipps_an,
            "perspektive": b["perspektive"],
            "nachladen": None,
            "versuch": self._versuch(kampf),
        }
        warten = vergleich["status"] == "laedt"
        was = zusammenfassung.namen(_katalog_boss(b), lambda e: katalog.text(e, "was"))
        kurz = zusammenfassung.namen(_katalog_boss(b), katalog.kurzname)
        original = zusammenfassung.namen(_katalog_boss(b), lambda e: katalog.text(e, "ei_voll"))
        nur_cm = zusammenfassung.nur_cm(_katalog_boss(b))
        boss_id = int(b["boss_id"])
        rolle = guides.rolle_fuer(boss_id, ich)
        # Erster eigener Treffer je Mechanik: steht sie in mehreren Schritten, entscheidet seine
        # Zeit (Phase, sonst Boss-Leben), welcher Schritt im Guide aufgeht.
        erster = {m["ei_name"]: min(m["zeiten_ms"]) for m in (ich or {}).get("mechaniken", [])}
        ergebnis.update(
            bericht=b,
            # Als Liste statt {ei_name: Name}: EI-Kuerzel wie "Shck.Wv Ctr" sind keine gueltigen
            # Schluessel fuer die Spiegelansicht (Server erlaubt nur [a-z0-9_]). `guide` ist das
            # Sprungziel (None ohne Guide), `nur_cm` markiert Challenge Mode.
            namen=[
                {
                    "ei_name": k,
                    "name": v,
                    "kurz": kurz.get(k, v),
                    "original": original.get(k, v),
                    "was": was.get(k, ""),
                    "nur_cm": k in nur_cm,
                    "guide": guides.ziel(
                        boss_id, b["modus"], k, rolle, erster.get(k), b["phasen"], b["boss_leben"]
                    ),
                }
                for k, v in zusammenfassung.namen(_katalog_boss(b)).items()
            ],
            # Begriffe des Boss-Guides (Guldhem, Nische): die Seite setzt im Tipp ein "?" daran.
            begriffe=_guide_begriffe(boss_id),
            hinweise=zusammenfassung.hinweise(b, ich, cm),
            ausgeklammert=zusammenfassung.ausgeklammert(b, ich),
            hinweise_offen=konfig_datei("bewertung.json")["kampfseite"]["hinweise_offen"],
            tipps=None,
            phasen=None,
            rotation=None,
            eroeffnung=None,
            symbole={},
        )
        if tipps_an is True and bericht.ist_schadensrolle(ich):
            warten = self._tipps(ergebnis, kampf["id"], zeile, b, ich, wingman) or warten
        if warten:
            kfg = wingman.kfg
            ergebnis["nachladen"] = {"s": kfg["nachladen_s"], "max": kfg["nachladen_max"]}
        return ergebnis

    def _versuch(self, kampf: dict) -> dict | None:
        """Der wievielte Versuch am Boss der Kampf an seinem Abend war: {nr, von} oder None;
        gezaehlt wie auf der Seite Raid-Abend.
        """
        cfg = abend.einstellungen()
        gestartet = gestartete(self._db)
        fenster = abend.fenster_fuer(
            abend.abend_id_von(kampf.get("start_utc") or "", gestartet, cfg), gestartet, cfg
        )
        if fenster is None:
            return None
        kaempfe = self._db.kaempfe_zeitraum(
            abend.utc_text(fenster.von), abend.utc_text(fenster.bis)
        )
        return abend.versuch_nr(kaempfe, kampf["id"], cfg, gestartet)

    def _tipps(
        self, ergebnis: dict, kampf_id: int, zeile: dict, b: dict, ich: dict, wingman: Wingman
    ) -> bool:
        """Fuellt Tipps, Phasen, Rotation, Eroeffnung, Symbole; True, wenn noch etwas nachkommt."""
        name = self._ansichten.cache_name(kampf_id)
        if name is None:
            return False
        try:
            d = ei.json_lesen(self._konfig.daten_ordner / "cache" / name)
        except LESEFEHLER:
            log.exception("EI-JSON fuer die Tipps zu Kampf %s nicht lesbar", kampf_id)
            return False
        mit_top = dps_vergleich.vergleich(zeile, b, d, True, wingman=wingman)
        eigener = dps_vergleich.eigener_spieler(d, ich)
        rot_ich = rotation.zeitleiste(d, eigener) if eigener else None
        top = mit_top["top"]
        rot_top = top["rotation"] if top else None
        ergebnis["tipps"] = {
            "status": mit_top["status"],
            "grund": mit_top["grund"],
            "top_grund": mit_top["top_grund"],
            "spez": mit_top["spez"],
            "art": mit_top["art"],
            "gruende": mit_top["gruende"],
            "top": {"waffen": top["waffen"], "skills": top["skills"]} if top else None,
            "eigene_waffen": mit_top["eigene_waffen"],
            "snowcrows": mit_top["snowcrows"],
        }
        ergebnis["phasen"] = (
            dps_vergleich.phasen(d, eigener, top.get("phasen_dps") if top else None)
            if eigener
            else []
        )
        ergebnis["rotation"] = {"ich": rot_ich, "top": rot_top}
        bis_s = konfig_datei("bewertung.json")["kampfseite"]["eroeffnung_s"]
        ergebnis["eroeffnung"] = {
            "s": bis_s,
            "ich": rotation.anfang(rot_ich, bis_s * 1000) if rot_ich else None,
            "top": rotation.anfang(rot_top, bis_s * 1000) if rot_top else None,
        }
        gesucht = {
            s["symbol"]
            for r in (rot_ich, rot_top)
            if r
            for s in r["skills"].values()
            if s["symbol"]
        }
        symbole = self._symbole_zugang()
        ergebnis["symbole"] = symbole.daten_uris(gesucht)
        fehlen = symbole.basis is not None and len(ergebnis["symbole"]) < len(gesucht)
        return mit_top["status"] == "laedt" or fehlen

    @fehler_abfangen
    def rolle_bestaetigen(self, kampf_id: int, rolle: str) -> dict:
        """Merkt meine Rolle in einem Kampf (dps, quickness, alacrity, heiler); gilt auch als
        Vorschlag fuer weitere Kaempfe mit Konto und Spezialisierung.
        """
        if not _ganzzahl(kampf_id) or rolle not in ROLLEN:
            return {"fehler": "ungueltig"}
        zeile = self._db.kampf(kampf_id)
        if zeile is None:
            return {"fehler": "kampf_unbekannt"}
        self._db.rolle_setzen(kampf_id, rolle)
        return {"ok": True}

    @fehler_abfangen
    def ich_waehlen(self, kampf_id: int, konto: str) -> dict:
        """Merkt, welche Figur ich in diesem Kampf bin, wenn das Log es nicht eindeutig sagt. Gilt
        nur fuer diesen Kampf; `konto` muss eine Figur des Kampfes sein.
        """
        if not _ganzzahl(kampf_id) or not isinstance(konto, str) or not 0 < len(konto) <= KONTO_MAX:
            return {"fehler": "ungueltig"}
        if self._db.kampf(kampf_id) is None:
            return {"fehler": "kampf_unbekannt"}
        name = self._ansichten.cache_name(kampf_id)
        if name is None:
            return {"fehler": "cache_fehlt"}
        try:
            d = ei.json_lesen(self._konfig.daten_ordner / "cache" / name)
        except LESEFEHLER:
            log.exception("EI-JSON fuer die Figurenwahl zu Kampf %s nicht lesbar", kampf_id)
            return {"fehler": "bericht_fehler"}
        _, werte = squad.kampf_und_werte(d, {konto})
        if werte is None or werte.konto != konto:
            return {"fehler": "ungueltig"}
        self._db.ich_setzen(kampf_id, konto, werte)
        return {"ok": True}

    @fehler_abfangen
    def tipps_schaden_setzen(self, an: bool) -> dict:
        """Schaltet die Tipps zur Schadensverbesserung ein oder aus (gilt auch nach Neustart)."""
        if not isinstance(an, bool):
            return {"fehler": "ungueltig"}
        einstellungen.setzen(self._konfig.daten_ordner, "tipps_schaden", an)
        return {"ok": True}

    @fehler_abfangen
    def snowcrows_oeffnen(self, spez: str | None, art: str | None) -> dict:
        """Oeffnet die Snow-Crows-Seite der Spec im Browser, nie im App-Fenster. Die Adresse kommt
        nur aus `konfig/snowcrows.json` und muss auf deren Host zeigen.
        """
        if not all(w is None or (isinstance(w, str) and len(w) <= TEXT_MAX) for w in (spez, art)):
            return {"fehler": "ungueltig"}
        adresse = dps_vergleich.snowcrows_adresse(spez, art)
        host = konfig_datei("snowcrows.json")["host"]
        if (
            not adresse_sicher(adresse)
            or not adresse.startswith("https://")
            or urlsplit(adresse).hostname != host
        ):
            return {"fehler": "ungueltig"}
        self._browser(adresse)
        return {"ok": True}


def _guide_begriffe(boss_id: int) -> list[dict]:
    """Fachwoerter des Boss-Guides als [{wort, erklaerung}]; ohne Guide eine leere Liste."""
    guide = guides.fuer_boss(boss_id) or {}
    return [{"wort": b["wort"], "erklaerung": b["erklaerung"]} for b in guide.get("begriffe") or []]


def _katalog_boss(b: dict) -> dict | None:
    return katalog.boss(int(b["boss_id"])) if b["katalog"] != katalog.KEIN_KATALOG else None

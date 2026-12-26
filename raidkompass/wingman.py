"""Wingman-Statistik und Top-Log-Auszug.

Aufruf von Hand (fragt wirklich, sparsam): `python -m raidkompass.werkzeuge.wingman_abfrage
<bossID> <normal|cm|lcm> <start_utc> [build]`.

Die App fragt unseren Server (`quelle`), nicht Wingman; hinaus gehen nur bossID, Era und
Log-Link. Account-Namen fremder Spieler bleiben nirgends liegen, nur ein `kuerzel`. Netz
blockiert nie: Cache, Fehlendes holt ein Hintergrund-Thread.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import time
from collections import deque
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

from raidkompass import arcdps_quellen
from raidkompass.abruf_fehler import AbrufFehler
from raidkompass.kampf import MODI
from raidkompass.konfig import konfig_datei
from raidkompass.wingman_kuerzel import KUERZEL, kuerzel
from raidkompass.zwischenspeicher import Zwischenspeicher

log = logging.getLogger("raidkompass")

UMGEBUNG = "GW2COACH_WINGMAN"
AUS = "aus"
KB = 1024
# Abruf(url, grenze_bytes, frist_s) -> Antwort; Fehler als AbrufFehler (app/abruf.py).
Abruf = Callable[[str, int, float], bytes]
# Was in Adressen und Dateinamen landet, muss harmlos sein: Era-IDs wie "26-11", Log-Links wie
# "577c5-20261112-141036_sam_kill".
ERA_ID = re.compile(r"^[0-9A-Za-z][0-9A-Za-z._-]{0,19}$")
LINK = re.compile(r"^[0-9A-Za-z][0-9A-Za-z_-]*$")
DATUM = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TEXT_MAX = 200
# EI-Status eines Casts im HTML-Format (CastEvent.AnimationStatus): 2 = abgebrochen.
ABGEBROCHEN = 2
UNBEKANNT = "Unknown"
ZWEIHAND = "2Hand"


# ---------------------------------------------------------------- Netz


def basis(standard: str | None, umgebung: Mapping[str, str] | None = None) -> str | None:
    """Adresse fuer Abrufe: der Standard (fuer Wingman unser Server), die Attrappe an diesem PC,
    oder None (abgeschaltet)."""
    umgebung = os.environ if umgebung is None else umgebung
    wert = umgebung.get(UMGEBUNG)
    if not wert:
        return standard.rstrip("/") if standard else None
    if wert == AUS:
        return None
    # Gleiche Regeln wie die arcdps-Testquelle: nur HTTP an diesem PC mit Port, sonst aus.
    return arcdps_quellen.testbasis({arcdps_quellen.TESTQUELLE: wert})


def json_aus(roh: bytes):
    """JSON einer Wingman-Antwort; `{"error": ...}` (kommt mit HTTP 200) ist ein Fehler."""
    try:
        daten = json.loads(roh)
    except (ValueError, RecursionError) as fehler:
        raise AbrufFehler("json") from fehler
    if isinstance(daten, dict) and "error" in daten:
        raise AbrufFehler("antwort_fehler")
    return daten


# ---------------------------------------------------------------- Antworten pruefen


def _zahl(wert) -> float | None:
    """Endliche Zahl >= 0 (kein bool), sonst None."""
    if isinstance(wert, bool) or not isinstance(wert, (int, float)):
        return None
    return float(wert) if math.isfinite(wert) and wert >= 0 else None


def _text(wert, laenge: int = TEXT_MAX) -> str | None:
    """Nicht leerer Text bis `laenge` Zeichen, sonst None."""
    return wert if isinstance(wert, str) and 0 < len(wert) <= laenge else None


def _zahlen(d) -> dict[str, float]:
    """Spec -> Zahl; ungueltige Eintraege fallen weg."""
    if not isinstance(d, dict):
        return {}
    return {k: z for k, v in d.items() if _text(k, 40) and (z := _zahl(v)) is not None}


def _texte(d) -> dict[str, str]:
    """Spec -> Text; ungueltige Eintraege fallen weg."""
    if not isinstance(d, dict):
        return {}
    return {k: t for k, v in d.items() if _text(k, 40) and (t := _text(v))}


def patches_lesen(roh) -> list[dict]:
    """Eras aus `/api/patches`: `{"id","von","bis","build"}`, ohne die Sammel-Era "all"."""
    liste = roh.get("patches") if isinstance(roh, dict) else None
    if not isinstance(liste, list):
        raise AbrufFehler("format")
    eras = []
    for p in liste:
        if not isinstance(p, dict):
            continue
        era, von, bis = p.get("id"), p.get("from"), p.get("until")
        build = p.get("minGameBuild")
        if not (isinstance(era, str) and ERA_ID.match(era)) or era == "all":
            continue
        if not (isinstance(von, str) and DATUM.match(von)):
            continue
        if not (bis == "" or (isinstance(bis, str) and DATUM.match(bis))):
            continue
        build = int(build) if isinstance(build, int) and not isinstance(build, bool) else 0
        eras.append({"id": era, "von": von, "bis": bis, "build": max(build, 0)})
    if not eras:
        raise AbrufFehler("format")
    return eras


def bosse_lesen(roh) -> dict[str, dict]:
    """Bossliste aus `/api/bosses`: bossID -> welche Modi Wingman fuehrt."""
    if not isinstance(roh, dict):
        raise AbrufFehler("format")
    bosse = {}
    for schluessel, b in roh.items():
        if (
            isinstance(schluessel, str)
            and re.fullmatch(r"-?\d{1,9}", schluessel)
            and isinstance(b, dict)
        ):
            bosse[schluessel] = {
                "cm": b.get("hasCM") is True,
                "lcm": b.get("hasLCM") is True,
                "nur_cm": b.get("onlyCM") is True,
            }
    if not bosse:
        raise AbrufFehler("format")
    return bosse


def statistik_gueltig(stat: object) -> bool:
    """Statistik aus dem Cache: nur mit Kuerzeln statt Namen (aeltere werden neu geholt)."""
    namen = stat.get("top_namen") if isinstance(stat, dict) else None
    return isinstance(namen, dict) and all(
        isinstance(n, str) and KUERZEL.match(n) for n in namen.values()
    )


def statistik_lesen(roh, wingman_id: int) -> dict:
    """Das Noetige aus `/api/boss`: Mitte und Bestwert je Block, Top-Link und -Kuerzel je Spec. Der
    Link steht nur oben und gehoert zum hoeheren Bestwert, darum der Vergleich mit `gesamt_top`.
    """
    # Wingman schickt die bossID als Text ("17188"); eine Zahl wird ebenso angenommen.
    boss = roh.get("bossID") if isinstance(roh, dict) else None
    if isinstance(boss, bool) or not isinstance(boss, (int, str)) or str(boss) != str(wingman_id):
        raise AbrufFehler("format")
    era = roh.get("era")
    bloecke = {}
    for art, name in (("power", "powerDPS"), ("condi", "conditionDPS")):
        block = roh.get(name) if isinstance(roh.get(name), dict) else {}
        bloecke[art] = {
            "median": _zahlen(block.get("professions_med")),
            "top": _zahlen(block.get("professions_top")),
        }
    links = {k: v for k, v in _texte(roh.get("professions_top_Links")).items() if link_gueltig(v)}
    return {
        "era": era if isinstance(era, str) and ERA_ID.match(era) else None,
        "stand": _text(roh.get("lastUpdated"), 40),
        "bloecke": bloecke,
        "gesamt_top": _zahlen(roh.get("professions_top")),
        "top_links": links,
        "top_namen": {
            k: kuerzel(links[k], v)
            for k, v in _texte(roh.get("professions_top_Names")).items()
            if k in links
        },
    }


def link_gueltig(link, laenge: int | None = None) -> bool:
    """Ein Log-Link, der unveraendert in einen Adresspfad darf."""
    laenge = laenge or konfig_datei("wingman.json")["link_max"]
    return isinstance(link, str) and len(link) <= laenge and bool(LINK.match(link))


def eras_gueltig(eras: object) -> bool:
    """Eras aus dem Cache: nur eine Liste mit harmlosen IDs gilt, sonst koennte eine veraenderte
    Cache-Datei eine Era-ID wie `..\\x` in einen Dateinamen bringen; dann wird alles neu geholt.
    """
    return isinstance(eras, list) and all(
        isinstance(e, dict)
        and isinstance(e.get("id"), str)
        and ERA_ID.match(e["id"])
        and isinstance(e.get("von"), str)
        and DATUM.match(e["von"])
        and isinstance(e.get("bis"), str)
        and (e["bis"] == "" or DATUM.match(e["bis"]))
        and type(e.get("build")) is int
        for e in eras
    )


# ---------------------------------------------------------------- Era und Modus


def era_fuer(eras: list[dict], start_utc: str, build: int | None = None) -> dict | None:
    """Era eines Logs; None, wenn keine passt. Zuerst nach Spielstand: die neueste Era, deren
    `minGameBuild` der Log erreicht (das Era-Datum liegt teils vor dem Patch). Ohne Spielstand
    (0) gilt das Datum.
    """
    mit_build = [e for e in eras if e["build"]]
    if build and mit_build:
        erreicht = [e for e in mit_build if e["build"] <= build]
        return max(erreicht, key=lambda e: e["build"]) if erreicht else None
    datum = (start_utc or "")[:10]
    if not DATUM.match(datum):
        return None
    for era in eras:
        if era["von"] <= datum and (not era["bis"] or datum < era["bis"]):
            return era
    return None


def wingman_id(boss_id: int, modus: str) -> int:
    """bossID fuer Wingman: positiv = normal, negativ = Challenge Mode."""
    return -abs(boss_id) if modus != "normal" else abs(boss_id)


def modus_passt(eintrag: dict | None, modus: str) -> bool:
    """Fuehrt Wingman diesen Boss in diesem Modus? LCM hat keine eigene bossID und ob Wingman es
    unter CM mischt, ist offen, darum gibt es fuer LCM keinen Vergleich.
    """
    if eintrag is None or modus not in MODI:
        return False
    if modus == "normal":
        return not eintrag["nur_cm"]
    return modus == "cm" and eintrag["cm"]


# ---------------------------------------------------------------- Top-Log (EI-HTML-Format)


def _ganzzahl(wert) -> int | None:
    """Ganze Zahl aus int oder float (kein bool, endlich), sonst None."""
    if isinstance(wert, bool) or not isinstance(wert, (int, float)) or not math.isfinite(wert):
        return None
    return int(wert)


def _waffensatz(teil) -> list[str]:
    """Waffen eines Satzes als zwei Plaetze wie im EI-JSON (Zweihaender: "2Hand")."""
    namen = [w for w in teil if _text(w, 40)][:2] if isinstance(teil, list) else []
    if not namen:
        return [UNBEKANNT, UNBEKANNT]
    return namen if len(namen) == 2 else [namen[0], ZWEIHAND]


def _phasen(roh: list, nr: int) -> tuple[list[dict], dict[str, int]]:
    """Phasen in ms (EI-JSON-Form) und der Schaden je Sekunde des Spielers `nr` je Phase."""
    phasen, phasen_dps = [], {}
    for p in roh:
        if not isinstance(p, dict):
            continue
        start, ende = _zahl(p.get("start")), _zahl(p.get("end"))
        name = _text(p.get("name"), 80)
        if start is None or ende is None or name is None or ende < start:
            continue
        phasen.append(
            {
                "name": name,
                "start": round(start * 1000),
                "end": round(ende * 1000),
                "breakbarPhase": p.get("breakbarPhase") is True,
            }
        )
        # dpsStatsTargets[spieler][ziel der Phase] = [Schaden, Power, Condi, Breakbar] (EI PhaseDto)
        dauer = _zahl(p.get("duration"))
        werte = p.get("dpsStatsTargets")
        if dauer and isinstance(werte, list) and nr < len(werte) and isinstance(werte[nr], list):
            schaden = sum(_zahl(z[0]) or 0 for z in werte[nr] if isinstance(z, list) and z)
            phasen_dps.setdefault(name, round(schaden * 1000 / dauer))
    return phasen, phasen_dps


def _casts(roh: list, versatz_ms: int) -> dict[int, list[dict]]:
    """Casts des ganzen Kampfes je Skill in EI-JSON-Form. HTML-Form je Cast (EI SkillCastDto):
    [Start in s ab Phase, Skill-ID, Dauer ms, Status, ...].
    """
    je_skill: dict[int, list[dict]] = {}
    for eintrag in roh:
        if not isinstance(eintrag, list) or len(eintrag) < 4:
            continue
        t, dauer = _zahl(eintrag[0]), _zahl(eintrag[2])
        skill, status = _ganzzahl(eintrag[1]), _ganzzahl(eintrag[3])
        if t is None or skill is None or dauer is None or status is None:
            continue
        dauer = round(dauer)
        je_skill.setdefault(skill, []).append(
            {
                "castTime": round(t * 1000) + versatz_ms,
                "duration": dauer,
                "timeGained": -dauer if status == ABGEBROCHEN else 0,
            }
        )
    return je_skill


def _skill_karte(karte, ids) -> dict[str, dict]:
    """Die benutzten Skills aus der HTML-`skillMap` mit den Feldnamen des EI-JSON."""
    karte = karte if isinstance(karte, dict) else {}
    ergebnis = {}
    for skill in ids:
        roh = karte.get(f"s{skill}")
        roh = roh if isinstance(roh, dict) else {}
        ergebnis[f"s{skill}"] = {
            "name": _text(roh.get("name"), 100) or str(skill),
            "icon": _text(roh.get("icon"), 300) or "",
            "autoAttack": roh.get("aa") is True,
            "isTraitProc": roh.get("traitProc") is True,
            "isGearProc": roh.get("gearProc") is True,
            "isUnconditionalProc": roh.get("unconditionalProc") is True,
        }
    return ergebnis


def top_log_auszug(d, link: str, konto: str, spez: str) -> dict | None:
    """Auszug des Rekordspielers aus einem Top-Log im EI-HTML-Format; None, wenn unklar (genau einer
    muss Konto und Spec haben, mit Rotation). Form eines kleinen EI-JSON-Logs; das Konto bleibt
    draussen.
    """
    if not isinstance(d, dict) or not isinstance(d.get("players"), list):
        raise AbrufFehler("format")
    gesucht = kuerzel(link, konto) if _text(konto) else None
    treffer = [
        (i, p)
        for i, p in enumerate(d["players"])
        if isinstance(p, dict)
        and gesucht
        and isinstance(p.get("acc"), str)
        and kuerzel(link, p["acc"]) == gesucht
        and p.get("profession") == spez
        and not p.get("isFake")
        and not p.get("notInSquad")
    ]
    if len(treffer) != 1:
        return None
    nr, spieler = treffer[0]
    phasen, phasen_dps = _phasen(d.get("phases") if isinstance(d.get("phases"), list) else [], nr)
    details = spieler.get("details") if isinstance(spieler.get("details"), dict) else {}
    rotationen = details.get("rotation")
    if not phasen or not isinstance(rotationen, list) or not rotationen:
        return None
    # Rotation[0] gehoert zu Phase 0 (ganzer Kampf); ihre Zeiten zaehlen ab deren Beginn.
    je_skill = _casts(rotationen[0] if isinstance(rotationen[0], list) else [], phasen[0]["start"])
    if not je_skill:
        return None
    saetze = spieler.get("weaponSets") if isinstance(spieler.get("weaponSets"), list) else []
    waffen = [
        {"weapons": _waffensatz(s.get("l1Set")) + _waffensatz(s.get("l2Set")) + [UNBEKANNT] * 4}
        for s in saetze
        if isinstance(s, dict)
    ]
    return {
        "log": {
            "phases": phasen,
            "players": [
                {
                    "profession": spez,
                    "weaponSets": waffen,
                    "rotation": [{"id": k, "skills": v} for k, v in je_skill.items()],
                }
            ],
            "skillMap": _skill_karte(d.get("skillMap"), je_skill),
        },
        "phasen_dps": phasen_dps,
        "dauer_ms": phasen[0]["end"] - phasen[0]["start"],
    }


# ---------------------------------------------------------------- Cache und Abrufe


class Wingman:
    """Liest Wingman-Statistik und Top-Log-Auszuege aus dem Cache und holt Fehlendes im Hintergrund.
    Ohne `quelle` (und Attrappe) ist der Vergleich aus; bei `bereit` False gilt nur der Cache.
    """

    def __init__(
        self,
        cache_ordner: str | Path,
        kfg: dict | None = None,
        umgebung: Mapping[str, str] | None = None,
        abruf: Abruf | None = None,
        uhr: Callable[[], float] = time.time,
        quelle: str | None = None,
        bereit: Callable[[], bool] = lambda: True,
    ):
        self.kfg = kfg or konfig_datei("wingman.json")
        self.basis = basis(quelle, umgebung) if abruf else None
        self.ordner = Path(cache_ordner) / "wingman"
        self._abruf = abruf
        # Die Attrappe an diesem PC braucht keine Anmeldung.
        umgelenkt = (os.environ if umgebung is None else umgebung).get(UMGEBUNG)
        self._bereit = (lambda: True) if umgelenkt else bereit
        self._uhr = uhr
        self._speicher = Zwischenspeicher(
            self.ordner, self.kfg["fehler_ttl_min"] * 60, uhr, art="Wingman"
        )
        self.angefragt: deque[str] = deque(maxlen=50)

    # ------------------------------------------------------------ oeffentlich

    def statistik(self, boss_id: int, modus: str, start_utc: str, build: int | None = None) -> dict:
        """Wingman-Statistik fuer einen Kampf, ohne zu warten. `status`: `ok` (mit Daten),
        `kein_vergleich` (`grund` era oder modus), `laedt`, `nicht_erreichbar` oder `aus`.
        """
        if self.basis is None:
            return {"status": "aus"}
        ergebnis, abruf = self._statistik_aus_cache(boss_id, modus, start_utc, build)
        if abruf and not self._bereit():
            return self._ohne_abruf(ergebnis)
        if abruf:
            self._speicher.im_hintergrund(
                f"statistik_{boss_id}_{modus}_{start_utc[:10]}_{build}",
                lambda: self._statistik_holen(boss_id, modus, start_utc, build),
            )
        return ergebnis

    def top_auszug(self, link: str, konto: str, spez: str) -> dict:
        """Auszug des Rekordspielers aus dem Top-Log, ohne zu warten. `status`: `ok` (mit `auszug`),
        `top_unklar`, `top_fehlt` (Wingman hat das Log nicht mehr), sonst wie bei `statistik`.
        """
        if self.basis is None:
            return {"status": "aus"}
        if not link_gueltig(link, self.kfg["link_max"]) or not _text(konto) or not _text(spez, 40):
            return {"status": "top_unklar"}
        name = "top_" + hashlib.sha256(f"{link}|{konto}|{spez}".encode()).hexdigest()[:24]
        daten, abruf, fehler = self._speicher.bewerten(self._speicher.lesen(name), math.inf)
        if daten is not None:
            return (
                {"status": "ok", "auszug": daten} if daten.get("log") else {"status": "top_unklar"}
            )
        if abruf and not self._bereit():
            return self._ohne_abruf({"status": "laedt"})
        if abruf:
            self._speicher.im_hintergrund(name, lambda: self._top_holen(name, link, konto, spez))
            return {"status": "laedt"}
        if fehler == "keine_daten":
            return {"status": "top_fehlt"}
        return {"status": "nicht_erreichbar", "grund": "fehler"}

    def warten(self, timeout_s: float | None = None) -> None:
        """Wartet, bis alle Hintergrund-Abrufe fertig sind (Tests und Kommandozeile)."""
        self._speicher.warten(timeout_s)

    # ------------------------------------------------------------ Statistik

    def _statistik_aus_cache(
        self, boss_id: int, modus: str, start_utc: str, build: int | None
    ) -> tuple[dict, bool]:
        """(Ergebnis, Abruf noetig) nur aus dem Cache."""
        ttl = self.kfg["ttl_h"] * 3600
        eras, abruf_eras, fehler = self._speicher.bewerten(
            self._speicher.lesen("patches", eras_gueltig), ttl
        )
        if eras is None:
            return self._offen(fehler, abruf_eras), abruf_eras
        era = era_fuer(eras, start_utc, build)
        if era is None:
            return {"status": "kein_vergleich", "grund": "era"}, abruf_eras
        bosse, abruf_bosse, fehler = self._speicher.bewerten(self._speicher.lesen("bosse"), ttl)
        if bosse is None:
            return self._offen(fehler, abruf_bosse), abruf_eras or abruf_bosse
        abruf = abruf_eras or abruf_bosse
        boss_id = self._wingman_boss(boss_id)
        if not modus_passt(bosse.get(str(boss_id)), modus):
            return {"status": "kein_vergleich", "grund": "modus"}, abruf
        dauer = math.inf if self._era_zu(era) else ttl
        name = f"boss_{wingman_id(boss_id, modus)}_{era['id']}"
        stat, abruf_stat, fehler = self._speicher.bewerten(
            self._speicher.lesen(name, statistik_gueltig), dauer
        )
        abruf = abruf or abruf_stat
        if stat is None:
            if fehler == "keine_daten":
                return {"status": "kein_vergleich", "grund": "era"}, abruf
            return self._offen(fehler, abruf_stat), abruf
        if stat["era"] != era["id"]:
            return {"status": "kein_vergleich", "grund": "era"}, abruf
        return {"status": "ok", **stat}, abruf

    def _statistik_holen(self, boss_id: int, modus: str, start_utc: str, build: int | None) -> None:
        """Holt der Reihe nach, was fuer die Statistik fehlt oder veraltet ist."""
        ttl = self.kfg["ttl_h"] * 3600
        e = self.kfg["endpunkte"]
        eras = self._auffrischen(
            "patches", "patches", e["patches"], ttl, patches_lesen, gueltig=eras_gueltig
        )
        if eras is None:
            return
        era = era_fuer(eras, start_utc, build)
        bosse = self._auffrischen("bosse", "bosse", e["bosse"], ttl, bosse_lesen)
        boss_id = self._wingman_boss(boss_id)
        if era is None or bosse is None or not modus_passt(bosse.get(str(boss_id)), modus):
            return
        wid = wingman_id(boss_id, modus)
        pfad = e["boss"].format(era=quote(era["id"], safe=""), boss_id=wid)
        self._auffrischen(
            "boss",
            f"boss_{wid}_{era['id']}",
            pfad,
            math.inf if self._era_zu(era) else ttl,
            lambda roh: statistik_lesen(roh, wid),
            keine_daten=True,
            gueltig=statistik_gueltig,
        )

    def _wingman_boss(self, boss_id: int) -> int:
        """bossID, unter der Wingman den Boss fuehrt (positiv): `wingman_boss_ids`, sonst dieselbe.
        EI und Wingman nennen nicht immer dasselbe Ziel als Boss (Eyes: Log 19844, Wingman
        19651).
        """
        return int(self.kfg["wingman_boss_ids"].get(str(abs(boss_id)), abs(boss_id)))

    def _era_zu(self, era: dict) -> bool:
        """Abgeschlossene Era: ihre Statistik aendert sich nicht mehr."""
        heute = datetime.fromtimestamp(self._uhr(), UTC).strftime("%Y-%m-%d")
        return bool(era["bis"]) and era["bis"] < heute

    # ------------------------------------------------------------ Top-Log

    def _top_holen(self, name: str, link: str, konto: str, spez: str) -> None:
        """Holt das Top-Log und speichert nur den Auszug (oder die Angabe "nicht eindeutig")."""
        pfad = self.kfg["endpunkte"]["top_log"].format(link=quote(link, safe=""))
        self._auffrischen(
            "top_log",
            name,
            pfad,
            math.inf,
            lambda roh: top_log_auszug(roh, link, konto, spez) or {},
            keine_daten=True,
        )

    # ------------------------------------------------------------ Cache

    @staticmethod
    def _ohne_abruf(ergebnis: dict) -> dict:
        """Nicht angemeldet: was der Cache hat, gilt; "laedt" waere hier ein leeres Versprechen."""
        return (
            {"status": "nicht_erreichbar", "grund": "fehler"}
            if ergebnis["status"] == "laedt"
            else ergebnis
        )

    @staticmethod
    def _offen(fehler: str | None, abruf: bool) -> dict:
        """Ohne Daten: gesperrt nach Fehler heisst nicht erreichbar, sonst wird (neu) geladen."""
        if fehler and not abruf:
            return {"status": "nicht_erreichbar", "grund": "fehler"}
        return {"status": "laedt"}

    def _auffrischen(
        self,
        art: str,
        name: str,
        pfad: str,
        ttl_s: float,
        lesen: Callable[[object], object],
        keine_daten: bool = False,
        gueltig: Callable[[object], bool] | None = None,
    ):
        """Holt einen Eintrag neu, wenn noetig; gibt die alten oder neuen Daten oder None.
        `keine_daten`: `{"error": ...}` heisst hier "Wingman hat dazu nichts" und ist kein
        Ausfall.
        """

        def holen():
            url = self.basis + pfad
            self.angefragt.append(url)
            try:
                roh = self._abruf(url, int(self.kfg["max_kb"][art] * KB), self.kfg["timeout_s"])
                return lesen(json_aus(roh))
            except AbrufFehler as fehler:
                code = fehler.code
                if keine_daten and code == "antwort_fehler":
                    code = "keine_daten"
                log.info("Wingman: %s scheitert (%s)", pfad.split("?")[0], code)
                raise AbrufFehler(code) from fehler

        return self._speicher.auffrischen(name, ttl_s, holen, gueltig)

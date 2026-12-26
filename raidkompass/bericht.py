"""Kampfbericht: abgeleitete Fakten eines Kampfes fuer alle Spieler, ohne Netz. Setzt zusammen, was
andere Module liefern (Rolle, Episoden, Mechaniken, Aufgaben, Noten), und rechnet Phasen,
Breakbar-Fenster, Rest-Leben und den DPS wie Wingman. "ich" gibt es nur bei eindeutiger Zuordnung
oder eigener Wahl. Ergebnisse liegen im Datei-Cache. Aufruf von Hand: `python -m
raidkompass.bericht <json oder json.gz> [Konto ...]`
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import sys
from collections.abc import Collection
from pathlib import Path

from raidkompass import aufgaben, ei, katalog, mechaniken, noten, squad, tode
from raidkompass.aufbereiten import BERICHTE_ORDNER
from raidkompass.dateien import atomar_schreiben
from raidkompass.datenbank import Datenbank
from raidkompass.kampf import (
    KATEGORIE_GOLEM,
    Kampf,
    boss_ziele,
    gruppenmittel,
    ich_und_quelle,
    kampf_aus_json,
    modus_aus_json,
)
from raidkompass.konfig import konfig_datei

BERICHT_STAND = 6
KAMPF_UNBEKANNT, CACHE_FEHLT = "kampf_unbekannt", "cache_fehlt"
# Bestaetigte Rolle (datenbank.ROLLEN) -> (rolle, massstab, boons); None = Boons wie geschaetzt.
BESTAETIGT = {
    "dps": ("dps", "dps", ""),
    "quickness": ("boon", "support", "quickness"),
    "alacrity": ("boon", "support", "alacrity"),
    "heiler": ("heiler", "heiler", None),
}
VORSCHLAG_SUPPORT = ("quickness", "alacrity", "heiler")


class BerichtFehler(Exception):
    """Bericht nicht moeglich; `code` ist `kampf_unbekannt` oder `cache_fehlt`."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def bericht_aus_json(
    d: dict,
    kampf: Kampf,
    eigene_konten: Collection[str],
    katalog_boss: dict | None,
    bestaetigt: str | None,
    vorschlag: str | None = None,
    phasen_da: bool = True,
    gewaehlt: str | None = None,
) -> dict:
    """Bericht nach `kampfbericht.schema.json` aus einem EI-JSON. `phasen_da` False (alter Cache
    ohne Phasen) laesst Phasen und Breakbar-Fenster leer. Downs und Tode zaehlen aus den
    Episoden, nicht aus `defenses`: dort fehlen Downs oder stehen welche, die es nicht gab.
    """
    cfg = konfig_datei("bewertung.json")
    d = {**d, "players": mechaniken.spieler_liste(d)}
    roh = d["players"]
    if not roh:
        raise ValueError("Log ohne Spieler")
    aufgaben_je = aufgaben.erkennen(d, kampf.boss_id, cfg)
    episoden = tode.episoden(d, katalog_boss, aufgaben_je, cfg)
    mechaniken_je = mechaniken.je_spieler(d, katalog_boss, aufgaben_je, cfg)
    konten = (gewaehlt,) if gewaehlt else tuple(eigene_konten)
    zeilen = {(z["konto"], z["name"]): z for z in squad.squad_aus_json(d, konten)["spieler"]}
    verbrauch = _verbrauch(roh, d.get("buffMap") or {}, cfg["verbrauch"])
    wingman_kfg = konfig_datei("wingman.json")
    condi_ab = wingman_kfg["condi_ab"]
    ziele = boss_ziele(d)
    regel = wingman_regel(d, wingman_kfg["wingman_dps"])
    wingman_sicher = regel is not None and regel["sicher"]
    # Power oder Condi nach denselben Zielen und Phasenwerten wie der DPS, den Wingman vergleicht;
    # ohne Regel oder ohne Werte nach Phase 0 dieser Ziele.
    art_ziele = regel["ziele"] if regel else ziele
    ich_p, ich_quelle = ich_und_quelle(d, konten)
    if gewaehlt and ich_p is not None:
        ich_quelle = "gewaehlt"
    spieler = []
    for nr, p in enumerate(roh):
        z = zeilen[(p.get("account") or "", p.get("name") or "")]
        rolle, massstab, boons, quelle = wirksame_rolle(
            z, bestaetigt if z["ich"] else None, vorschlag if z["ich"] else None
        )
        defense = (p.get("defenses") or [{}])[0]
        support = (p.get("support") or [{}])[0]
        breakbar = (p.get("dpsAll") or [{}])[0].get("breakbarDamage")
        spieler.append(
            {
                "nr": nr,
                "name": z["name"],
                "konto": z["konto"],
                "ich": z["ich"],
                "gruppe": z["gruppe"],
                "spez": z["klasse"],
                "rolle": rolle,
                "massstab": massstab,
                "boons": boons,
                "rolle_quelle": quelle,
                "boss_dps": z["boss_dps"],
                "wingman_dps": wingman_dps(p, regel) if wingman_sicher else None,
                "dps_teile": _dps_teile(p, ziele),
                "schadensart": _schadensart(p, regel, art_ziele, condi_ab),
                "zeit_tot_ms": _zeit_tot_ms(defense, nr, episoden, kampf.dauer_ms),
                "zeit_down_ms": int(defense.get("downDuration") or 0),
                "abgabe": {"quickness": z["quickness_abgabe"], "alacrity": z["alacrity_abgabe"]},
                "abgabe_bezug": z["abgabe_bezug"],
                "downs": sum(e["nr"] == nr and e["art"] == "down" for e in episoden),
                "tode": sum(e["nr"] == nr and e["art"] == "tod" for e in episoden),
                "mechaniken": mechaniken_je.get(nr, []),
                "aufgaben": aufgaben_je.get(nr, []),
                "cc": None if breakbar is None else float(breakbar),
                "wiederbelebt": support.get("resurrects"),
                "verbrauch": verbrauch[nr],
            }
        )
    bewerten = kampf.kategorie != KATEGORIE_GOLEM
    gruppen = _gruppen(roh, spieler, cfg, bewerten, kampf.boss_id)
    je_gruppe = {g["gruppe"]: g for g in gruppen}
    wipe_ab_ms = noten.wipe_ab(kampf.erfolg, episoden)
    rest_je_ziel = _boss_rest_je_ziel(d, cfg["boss_rest"])
    phasen = _phasen(d) if phasen_da else []
    for s in spieler:
        s["noten"] = noten.personen_noten(
            s,
            je_gruppe.get(s["gruppe"]),
            episoden,
            katalog_boss,
            cfg,
            bewerten,
            wipe_ab_ms,
            dauer_ms=kampf.dauer_ms,
        )
    return {
        "stand": BERICHT_STAND,
        "boss_id": kampf.boss_id,
        "modus": kampf.modus,
        "erfolg": kampf.erfolg,
        "dauer_ms": kampf.dauer_ms,
        "phasen_da": phasen_da,
        "katalog": katalog.stand(katalog_boss),
        "perspektive": {
            "quelle": ich_quelle,
            "aufgezeichnet_von_mir": ich_p is not None
            and ich_p.get("account") == d.get("recordedAccountBy"),
            "auswahl": [] if ich_p is not None else _auswahl(roh, eigene_konten),
        },
        "phasen": phasen,
        "erreichte_phase": _erreichte_phase(phasen, kampf.dauer_ms),
        "spieler": spieler,
        "gruppen": gruppen,
        "episoden": episoden,
        "breakbar": _breakbar(d, roh, katalog_boss, cfg["breakbar"]) if phasen_da else [],
        "boss_rest": _boss_rest(d, rest_je_ziel),
        "boss_rest_je_ziel": rest_je_ziel,
        "boss_leben": _boss_leben(d, cfg["boss_leben"]),
        "wipe_ab_ms": wipe_ab_ms,
        "wipe_beginn": _wipe_beginn(episoden, wipe_ab_ms),
        "gegner_mechaniken": mechaniken.gegner(d, katalog_boss, cfg),
        "wingman_ziele": wingman_ziele(d, regel, wingman_kfg["wingman_dps"]),
    }


def _auswahl(roh: list[dict], eigene_konten: Collection[str]) -> list[int]:
    """Figuren fuer "Wer bist du in diesem Log?": mehrere eigene Konten im Log, sonst alle."""
    eigene = [nr for nr, p in enumerate(roh) if p.get("account") in eigene_konten]
    return eigene if len(eigene) > 1 else list(range(len(roh)))


def ist_schadensrolle(spieler: dict | None) -> bool:
    """Spieler mit Rolle und Massstab `dps`: nur fuer ihn gibt es Schadensnote und Tipps."""
    return bool(spieler) and spieler.get("rolle") == "dps" and spieler.get("massstab") == "dps"


def _dps_teile(p: dict, ziele: list[int]) -> dict[str, float]:
    """Kraft- und Zustandsanteil des Boss-DPS (Summe ueber die Ziele des ganzen Kampfes). Nur die
    Aufteilung von `boss_dps`. Wingman vergleicht nicht diese Teile, sondern den Gesamt-DPS auf
    den Boss (`wingman_dps`).
    """
    teile = {"power": 0.0, "condi": 0.0}
    liste = p.get("dpsTargets") or []
    for t in ziele:
        if t < len(liste) and liste[t]:
            teile["power"] += float(liste[t][0].get("powerDps") or 0)
            teile["condi"] += float(liste[t][0].get("condiDps") or 0)
    return teile


def _phasen_ziele(phase: dict) -> set[int]:
    """Haupt- und Nebenziele einer EI-Phase; die Top-Logs von Wingman (EI-HTML) fuehren beide
    zusammen unter `targets`."""
    return {
        t
        for t in (phase.get("targets") or []) + (phase.get("secondaryTargets") or [])
        if isinstance(t, int)
    }


def _ms(phase: dict, feld: str) -> int | None:
    """Zeit einer EI-Phase in ms; None, wenn sie fehlt oder keine Zahl ist (nie still 0)."""
    wert = phase.get(feld)
    return int(wert) if isinstance(wert, (int, float)) and not isinstance(wert, bool) else None


def wingman_regel(d: dict, cfg: dict) -> dict | None:
    """Ziele und Zeitbasis der Wingman-Regel fuer ein EI-JSON; `sicher` nur fuer Bosse unter
    `geprueft` und Schwierigkeiten unter `modi`, dort ist nachgewiesen, dass Wingman so rechnet.
    None, wenn NPC-ID, Startphase oder Zeiten fehlen.
    """
    phasen = d.get("phases") or []
    alle = d.get("targets") or []
    ganz = phasen[0] if phasen else {}
    haupt = next(iter(ganz.get("targets") or []), None)
    # Ohne NPC-ID ist nicht zu sagen, ob ein Ziel mitzaehlt: dann lieber keine Regel.
    if not isinstance(haupt, int) or not 0 <= haupt < len(alle):
        return None
    if not all(isinstance(z.get("id"), int) for z in alle):
        return None
    eintrag = cfg["geprueft"].get(str(alle[haupt]["id"]))
    zaehlen = {alle[haupt]["id"]} | {int(n) for n in (eintrag or {}).get("zusatzziele") or {}}
    ziele = [t for t, z in enumerate(alle) if z["id"] in zaehlen]
    beginn, ende = _ms(ganz, "start"), _ms(ganz, "end")
    start_phase = (eintrag or {}).get("start_phase")
    if start_phase:
        starts = [
            _ms(p, "start")
            for p in phasen[1:]
            if p.get("name") == start_phase and haupt in _phasen_ziele(p)
        ]
        start = None if not starts or None in starts else min(starts)
    else:
        start = beginn
    if beginn is None or ende is None or start is None or not beginn <= start < ende:
        return None
    return {
        "ziele": ziele,
        "phase0": sorted(_phasen_ziele(ganz) & set(ziele)),
        "start_ms": start,
        "ende_ms": ende,
        "sicher": eintrag is not None and modus_aus_json(d) in (eintrag.get("modi") or ()),
        "haupt": alle[haupt]["id"],
    }


def wingman_ziele(d: dict, regel: dict | None, cfg: dict) -> list[str]:
    """Namen der Ziele, die Wingman zaehlt, zum Anzeigen ("17.890 DPS auf Samarog und Guldhem");
    deutsch, wenn `bosse.json` die NPC-ID kennt. Ohne gepruefte Regel leer.
    """
    eintrag = cfg["geprueft"].get(str(regel["haupt"])) if regel else None
    if eintrag is None:
        return []
    bosse = konfig_datei("bosse.json")["bosse"]
    im_log = {(d.get("targets") or [])[t].get("id") for t in regel["ziele"]}
    namen = {str(regel["haupt"]): eintrag["boss"], **(eintrag.get("zusatzziele") or {})}
    return [
        (bosse.get(npc) or {}).get("name_de") or name
        for npc, name in namen.items()
        if int(npc) in im_log
    ]


def _schaden(eintrag) -> int | float | None:
    """`damage` eines `dpsTargets`-Eintrags; None, wenn er fehlt oder keine Zahl ist."""
    wert = eintrag.get("damage") if isinstance(eintrag, dict) else None
    return wert if isinstance(wert, (int, float)) and not isinstance(wert, bool) else None


def wingman_dps(p: dict, regel: dict | None) -> float | None:
    """Schaden je Sekunde eines Spielers nach der Wingman-Regel, gerundet wie EI. Ziele aus Phase 0
    zaehlen mit dem Wert von Phase 0, die anderen mit dem hoechsten ihrer Phasen. None ohne Regel
    oder bei fehlendem Schadenswert (eine echte 0 zaehlt).
    """
    eintraege = None if regel is None else _regel_eintraege(p, regel)
    if eintraege is None:
        return None
    schaden = sum(_schaden(e) for e in eintraege)
    return float(round(schaden * 1000 / (regel["ende_ms"] - regel["start_ms"])))


def _regel_eintraege(p: dict, regel: dict) -> list[dict] | None:
    """Je Ziel der Wingman-Regel der `dpsTargets`-Eintrag, der zaehlt: Phase 0 fuer Ziele aus Phase
    0, sonst die Phase mit dem meisten Schaden. None, wenn ein Schadenswert fehlt.
    """
    liste = p.get("dpsTargets") or []
    eintraege = []
    for t in regel["ziele"]:
        phasen = (liste[t] or []) if t < len(liste) else []
        kandidaten = phasen[:1] if t in regel["phase0"] else phasen[1:]
        if not kandidaten or any(_schaden(e) is None for e in kandidaten):
            return None
        eintraege.append(max(kandidaten, key=_schaden))
    return eintraege


def _zeit_tot_ms(defense: dict, nr: int, episoden: list[dict], dauer_ms: int) -> int:
    """Wie lange der Spieler tot war: `deadDuration` von EI, fehlt es, aus den Todesepisoden. Ohne
    Ersatz zaehlte ein fehlender Wert als 0 ms, und ein lange Toter bekam doch eine Schaden-Note.
    """
    if defense.get("deadDuration") is not None:
        return int(defense["deadDuration"])
    return sum(
        max(0, (dauer_ms if e["ende_ms"] is None else min(e["ende_ms"], dauer_ms)) - e["zeit_ms"])
        for e in episoden
        if e["nr"] == nr and e["art"] == tode.TOD
    )


def _erreichte_phase(phasen: list[dict], dauer_ms: int) -> dict | None:
    """Letzte begonnene Phase ohne Breakbar-Fenster: Name und Nummer (1 = erste); ohne Phasen None.
    EI fuehrt in einem Log nur die Phasen, die der Kampf erreicht hat.
    """
    echte = [ph for ph in phasen if not ph["breakbar"] and ph["start_ms"] <= dauer_ms]
    if not echte:
        return None
    return {"name": echte[-1]["name"], "nr": len(echte)}


def _wipe_beginn(episoden: list[dict], wipe_ab_ms: int | None) -> dict | None:
    """Geschaetzter Wipe-Beginn mit Ausloeser: die erste Folgetod-Episode."""
    if wipe_ab_ms is None:
        return None
    erste = next(e for e in episoden if e["folgetod"])
    return {
        "zeit_ms": erste["zeit_ms"],
        "nr": erste["nr"],
        "art": erste["art"],
        "grund": erste["folgetod_grund"],
        "ausgefallen": tode.ausgefallen(episoden, erste["nr"], erste["zeit_ms"]),
    }


def _boss_rest_je_ziel(d: dict, cfg: dict) -> list[dict] | None:
    """Rest-Leben je Haupt-Ziel bei Bossen mit mehreren (`boss_rest.ziele`, Twin Largos). Andere
    Bosse: None. Je Ziel-ID genau ein Ziel mit Wert, sonst None (lieber unbekannt).
    """
    ids = cfg["ziele"].get(str(d.get("triggerID")))
    if not ids:
        return None
    ergebnis = []
    for ziel_id in ids:
        treffer = [t for t in d.get("targets") or [] if t.get("id") == ziel_id]
        if len(treffer) != 1 or treffer[0].get("healthPercentBurned") is None:
            return None
        rest = _prozent_rest(treffer[0]["healthPercentBurned"])
        ergebnis.append({"name": str(treffer[0].get("name") or ""), "rest": rest})
    return ergebnis


def _prozent_rest(verbrannt) -> float:
    return round(min(max(100 - float(verbrannt), 0.0), 100.0), 2)


def _boss_leben(d: dict, cfg: dict) -> list[list]:
    """Duenner Lebensverlauf des Haupt-Bosses [[ms, Prozent], ...], leer ohne eindeutigen Boss. Der
    Guide-Link ordnet damit einen Treffer dem Kampfabschnitt zu; ein Punkt kommt nur bei
    mindestens `schritt_prozent` Aenderung.
    """
    bosse = [t for t in d.get("targets") or [] if t.get("id") == d.get("triggerID")]
    verlauf = bosse[0].get("healthPercents") if len(bosse) == 1 else None
    punkte = [(int(z), round(float(w), 2)) for z, w in verlauf or []]
    if not punkte:
        return []
    aus = [list(punkte[0])]
    for zeit, wert in punkte[1:]:
        if abs(wert - aus[-1][1]) >= cfg["schritt_prozent"]:
            aus.append([zeit, wert])
    if aus[-1] != list(punkte[-1]):
        aus.append(list(punkte[-1]))
    return aus


def _boss_rest(d: dict, je_ziel: list[dict] | None) -> float | None:
    """Rest-Leben des Bosses in Prozent; None, wenn nicht eindeutig. Haupt-Boss ist das einzige Ziel
    mit `id` gleich triggerID, nie einfach das erste. Bei Zwillingen das Mittel beider.
    """
    if je_ziel:
        return round(sum(z["rest"] for z in je_ziel) / len(je_ziel), 2)
    bosse = [t for t in d.get("targets") or [] if t.get("id") == d.get("triggerID")]
    if len(bosse) != 1 or bosse[0].get("healthPercentBurned") is None:
        return None
    return _prozent_rest(bosse[0]["healthPercentBurned"])


def wirksame_rolle(
    zeile: dict, bestaetigt: str | None, vorschlag: str | None
) -> tuple[str, str, str, str]:
    """(rolle, massstab, boons, rolle_quelle) aus Schaetzung, Bestaetigung und Vorschlag. Auch der
    Verlauf nimmt sie, damit Bericht und Reihe dieselbe Rolle sehen.
    """
    if bestaetigt in BESTAETIGT:
        rolle, massstab, boons = BESTAETIGT[bestaetigt]
        return rolle, massstab, zeile["boons"] if boons is None else boons, "bestaetigt"
    massstab = zeile["massstab"]
    if massstab == squad.MASSSTAB_DPS and vorschlag in VORSCHLAG_SUPPORT:
        massstab = squad.MASSSTAB_UNKLAR
    return zeile["rolle"], massstab, zeile["boons"], "geschaetzt"


def _schadensart(p: dict, regel: dict | None, ziele: list[int], condi_ab: float) -> str:
    """`condi` ab dem Condi-Anteil `condi_ab` am Schaden (wie die Wingman-Bloecke). Mit
    Wingman-Regel auf denselben Eintraegen wie `wingman_dps` (Adinas Haende zaehlen nur in ihren
    Phasen), sonst auf Phase 0 der `ziele`.
    """
    liste = p.get("dpsTargets") or []
    eintraege = (_regel_eintraege(p, regel) if regel else None) or [
        liste[t][0] for t in ziele if t < len(liste) and liste[t]
    ]
    schaden = sum(e.get("damage", 0) for e in eintraege)
    condi = sum(e.get("condiDamage", 0) for e in eintraege)
    return "condi" if schaden > 0 and condi / schaden >= condi_ab else "power"


def _verbrauch(spieler: list[dict], buff_map: dict, cfg: dict) -> list[dict]:
    """Essen und Utility je Spieler: `ja`, `nein` oder `unbekannt`. "nein" nur, wenn das Log fuer
    genug andere Spieler Verbrauchsgueter kennt; sonst koennte es auch an der Aufzeichnung
    liegen. EI laesst eine leere Liste ganz weg.
    """
    ausgenommen = set(cfg["ausgenommen"])

    def klassen(p: dict) -> set[str]:
        return {
            (buff_map.get(f"b{c.get('id')}") or {}).get("classification") or ""
            for c in p.get("consumables") or []
            if c.get("id") not in ausgenommen
        }

    alle = [klassen(p) for p in spieler]
    erfasst = [bool(p.get("consumables")) for p in spieler]
    ergebnis = []
    for nr, eigene in enumerate(alle):
        andere = sum(erfasst) - erfasst[nr]
        leer = "nein" if andere >= cfg["andere_min"] else "unbekannt"
        ergebnis.append(
            {art: "ja" if eigene & set(cfg[art]) else leer for art in ("essen", "utility")}
        )
    return ergebnis


def _gruppen(
    roh: list[dict], spieler: list[dict], cfg: dict, bewerten: bool, boss_id: int
) -> list[dict]:
    """Untergruppen mit empfangener Abdeckung (aktiv gewichtet), Gebern und Boon-Noten."""
    boon_ids = konfig_datei("app.json")["boons"]
    gruppen = []
    for nummer in sorted({s["gruppe"] for s in spieler}):
        mitglieder = [s["nr"] for s in spieler if s["gruppe"] == nummer]
        abdeckung = {
            b: gruppenmittel([roh[nr] for nr in mitglieder], boon_ids[b], aktiv=True)
            for b in noten.BOONS
        }
        geber = {
            b: [nr for nr in mitglieder if b in noten.gegebene_boons(spieler[nr]["boons"])]
            for b in noten.BOONS
        }
        gruppen.append(
            {
                "gruppe": nummer,
                "mitglieder": mitglieder,
                "abdeckung": abdeckung,
                "geber": geber,
                "noten": noten.gruppen_noten(abdeckung, geber, cfg, bewerten, boss_id),
            }
        )
    return gruppen


def _phasen(d: dict) -> list[dict]:
    """Phasen ohne den ganzen Kampf (EI-Phase 0)."""
    return [
        {
            "name": ph.get("name") or "",
            "start_ms": max(int(ph.get("start") or 0), 0),
            "ende_ms": max(int(ph.get("end") or 0), 0),
            "breakbar": bool(ph.get("breakbarPhase")),
        }
        for ph in (d.get("phases") or [])[1:]
    ]


def _breakbar(d: dict, roh: list[dict], katalog_boss: dict | None, cfg: dict) -> list[dict]:
    """Breakbar-Fenster mit Zielen, Beitrag je Spieler (EI `dpsAll[phase].breakbarDamage`) und
    Ergebnis `gebrochen`, `verpasst` oder `unbekannt` (`_breakbar_ergebnis`)."""
    zeiten: dict[str, list[int]] = {}
    for m in d.get("mechanics") or []:
        zeiten.setdefault(m.get("name") or "", []).extend(
            int(x["time"]) for x in m.get("mechanicsData") or [] if isinstance(x.get("time"), int)
        )
    im_katalog = {m["ei_name"] for m in (katalog_boss or {}).get("mechaniken") or []}
    dauer = int(d.get("durationMS") or 0)
    fenster = []
    for i, ph in enumerate(d.get("phases") or []):
        if i == 0 or not ph.get("breakbarPhase"):
            continue
        beitrag = {}
        for nr, p in enumerate(roh):
            liste = p.get("dpsAll") or []
            wert = (liste[i] or {}).get("breakbarDamage", 0) if i < len(liste) else 0
            if wert > 0:
                beitrag[str(nr)] = float(wert)
        ende = max(int(ph.get("end") or 0), 0)
        fenster.append(
            {
                "start_ms": max(int(ph.get("start") or 0), 0),
                "ende_ms": ende,
                "ziele": ziel_namen(d, ph),
                "beitrag": beitrag,
                "ergebnis": _breakbar_ergebnis(ende, dauer, zeiten, im_katalog, cfg),
            }
        )
    return fenster


def _breakbar_ergebnis(
    ende: int, dauer: int, zeiten: dict[str, list[int]], im_katalog: set[str], cfg: dict
) -> str:
    """Wie ein Fenster endete: ein Ereignis aus `verpasst` oder `gebrochen` am Fensterende. Ohne
    Ereignis gilt es als gebrochen, wenn der Boss eine verpasst-Mechanik kennt; sonst unbekannt.
    """
    toleranz = cfg["toleranz_ms"]

    def am_ende(namen: list[str]) -> bool:
        return any(abs(t - ende) <= toleranz for n in namen for t in zeiten.get(n, []))

    if am_ende(cfg["verpasst"]):
        return "verpasst"
    if am_ende(cfg["gebrochen"]):
        return "gebrochen"
    if ende < dauer - toleranz and im_katalog & set(cfg["verpasst"]):
        return "gebrochen"
    return "unbekannt"


def ziel_namen(d: dict, phase: dict) -> list[str]:
    """Namen der Ziele einer EI-Phase (Index in `targets`), ohne Doppel."""
    ziele = d.get("targets") or []
    namen = [
        str(ziele[t].get("name") or "")
        for t in phase.get("targets") or []
        if isinstance(t, int) and 0 <= t < len(ziele)
    ]
    return list(dict.fromkeys(n for n in namen if n))


# ---------------------------------------------------------------- Datei-Cache


def _log_zu_kampf(db: Datenbank, kampf_id: int) -> dict | None:
    """Hash, Cache-Datei und Cache-Stand des Logs zu einem Kampf."""
    with db.verbinden() as verbindung:
        zeile = verbindung.execute(
            "SELECT l.hash, l.json_datei, l.cache_stand FROM logs l "
            "JOIN kaempfe k ON k.log_id = l.id WHERE k.id = ?",
            (kampf_id,),
        ).fetchone()
    return dict(zeile) if zeile and zeile["json_datei"] else None


def bericht_fuer(daten_ordner: Path, kampf_id: int, db: Datenbank) -> dict:
    """Bericht eines gespeicherten Kampfes, aus dem Datei-Cache oder neu gerechnet. Wirft
    `BerichtFehler`; andere Ausnahmen heissen, dass das EI-JSON nicht auswertbar ist.
    """
    log = _log_zu_kampf(db, kampf_id)
    kampf_zeile = db.kampf(kampf_id)
    if log is None or kampf_zeile is None:
        raise BerichtFehler(KAMPF_UNBEKANNT)
    cache = Path(daten_ordner) / "cache"
    quelle = cache / Path(log["json_datei"]).name
    if not quelle.is_file():
        raise BerichtFehler(CACHE_FEHLT)
    eingaben = {
        "stand": BERICHT_STAND,
        "cache_stand": log["cache_stand"],
        "datei": quelle.name,
        "bestaetigt": db.rolle_lesen(kampf_id),
        "vorschlag": db.rolle_vorschlag(kampf_zeile["konto"], kampf_zeile["spezialisierung"])
        if kampf_zeile.get("konto")
        else None,
        "konten": sorted(db.eigene_konten()),
        "gewaehlt": db.ich_gewaehlt(kampf_id),
        "katalog": katalog.boss(int(kampf_zeile["boss_id"])),
        "bewertung": konfig_datei("bewertung.json"),
        # Schwellen der Rollenschaetzung (boon_unklar_ab, heil_stufe): aendern sie sich, gilt die
        # gespeicherte Rolle nicht mehr.
        "squad": konfig_datei("app.json")["squad"],
        # Die Liste gepruefter Bosse waechst und condi_ab bestimmt die Schadensart: aendert sich
        # eins davon, sollen alte Berichte neu gerechnet werden.
        "wingman": {k: konfig_datei("wingman.json")[k] for k in ("wingman_dps", "condi_ab")},
    }
    schluessel = hashlib.sha256(json.dumps(eingaben, sort_keys=True).encode()).hexdigest()
    ordner = cache / BERICHTE_ORDNER
    ziel = ordner / f"{log['hash']}.b{BERICHT_STAND}.json"
    with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
        gespeichert = json.loads(ziel.read_text(encoding="utf8"))
        if gespeichert["schluessel"] == schluessel:
            return gespeichert["bericht"]
    d = ei.json_lesen(quelle)
    bericht = bericht_aus_json(
        d,
        kampf_aus_json(d),
        eingaben["konten"],
        eingaben["katalog"],
        eingaben["bestaetigt"],
        eingaben["vorschlag"],
        phasen_da=log["cache_stand"] >= ei.CACHE_STAND,
        gewaehlt=eingaben["gewaehlt"],
    )
    inhalt = json.dumps({"schluessel": schluessel, "bericht": bericht}, ensure_ascii=False)
    # Ein gesperrter Ordner darf den Bericht nie verhindern; beim naechsten Mal neu rechnen.
    with contextlib.suppress(OSError):
        ordner.mkdir(parents=True, exist_ok=True)
        atomar_schreiben(ziel, inhalt.encode("utf8"))
        # Berichte eines frueheren Stands liest niemand mehr.
        for alt in ordner.glob(f"{log['hash']}.b*.json"):
            if alt != ziel:
                alt.unlink(missing_ok=True)
    return bericht


def main(argv: list[str] | None = None) -> int:
    """Kommandozeile: Bericht zu einer EI-JSON-Datei (ohne Rolle aus der Datenbank)."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print("Aufruf: python -m raidkompass.bericht <json> [Konto ...]")
        return 2
    d = ei.json_lesen(Path(argv[0]))
    kampf = kampf_aus_json(d)
    bericht = bericht_aus_json(d, kampf, argv[1:], katalog.boss(kampf.boss_id), None)
    print(json.dumps(bericht, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

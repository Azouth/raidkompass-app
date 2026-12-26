"""Vergleicht alle Kaempfe eines Abends je Boss, rein rechnend ohne Datenbank und Netz. Ein Abend
ist ein vom Lead gestartetes Zeitfenster oder ein Tag (`t:<datum>`, verschoben um `grenze_h`,
damit Mitternacht ihn nicht teilt). Doppelte Aufzeichnungen eines Versuchs zaehlen einmal;
Treffer nach Wipe-Beginn zaehlen nicht.

Aufruf von Hand: `python -m raidkompass.abend`.
"""

from __future__ import annotations

import functools
import re
import statistics
import sys
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, tzinfo

from raidkompass import katalog, noten, tode
from raidkompass.konfig import konfig_datei
from raidkompass.tode import UNBEKANNT

EintragZu = Callable[[str], dict | None]
MS_JE_MIN = 60_000
BREAKBAR_ERGEBNISSE = ("gebrochen", "verpasst")
TAG, GESTARTET = "tag", "gestartet"
_ID = re.compile(r"t:(\d{4}-\d{2}-\d{2})|s:([1-9]\d{0,17})")


@dataclass(frozen=True)
class Fenster:
    """Zeitfenster eines Abends [von, bis) in UTC. `ende_utc` ist None, solange er laeuft; `von`
    liegt beim gestarteten Abend um den Vorlauf vor dem Start.
    """

    id: str
    art: str
    datum: str
    von: datetime
    bis: datetime
    start_utc: str
    ende_utc: str | None
    auto_ende_utc: str | None = None
    laeuft: bool = False

    def enthaelt(self, zeit: datetime) -> bool:
        """Ob ein Versuch, der um `zeit` beginnt, zu diesem Abend gehoert."""
        return self.von <= zeit < self.bis


def einstellungen() -> dict:
    """Der Abschnitt `abend` aus `konfig/bewertung.json`."""
    return konfig_datei("bewertung.json")["abend"]


def _zone() -> tzinfo | None:
    """Zeitzone fuer das lokale Datum; None heisst die des PCs (Tests setzen eine feste)."""
    return None


def _als_utc(text: str) -> datetime | None:
    """`YYYY-MM-DDTHH:MM:SSZ` als Zeitpunkt; None bei leerem oder kaputtem Text."""
    try:
        zeit = datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None
    return zeit if zeit.tzinfo else None


def _datum(zeit: datetime, cfg: Mapping) -> str:
    """Lokales Datum nach Verschiebung um `grenze_h`, damit 1 Uhr nachts zum Vorabend zaehlt."""
    return (zeit.astimezone(_zone()) - timedelta(hours=cfg["grenze_h"])).date().isoformat()


def abend_datum(start_utc: str, cfg: Mapping | None = None) -> str | None:
    """Datum des Abends, zu dem ein Kampfbeginn gehoert; None ohne gueltige Zeit."""
    zeit = _als_utc(start_utc)
    return None if zeit is None else _datum(zeit, einstellungen() if cfg is None else cfg)


def utc_text(zeit: datetime) -> str:
    """Zeitpunkt als `YYYY-MM-DDTHH:MM:SSZ` (Form der Datenbank)."""
    return zeit.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def zeitraum(datum: str, cfg: Mapping | None = None) -> tuple[str, str]:
    """UTC-Grenzen [von, bis) eines Tag-Abends fuer `Datenbank.kaempfe_zeitraum`."""
    cfg = einstellungen() if cfg is None else cfg
    tag = date.fromisoformat(datum)

    def grenze(t: date) -> str:
        wand = datetime(t.year, t.month, t.day, int(cfg["grenze_h"]))
        zone = _zone()
        lokal = wand.replace(tzinfo=zone) if zone else wand.astimezone()
        return utc_text(lokal)

    return grenze(tag), grenze(tag + timedelta(days=1))


def tag_fenster(datum: str, cfg: Mapping | None = None) -> Fenster:
    """Fenster des Tag-Abends `t:<datum>` (wirft ValueError bei ungueltigem Datum)."""
    von, bis = zeitraum(datum, cfg)
    return Fenster(
        id=f"t:{datum}",
        art=TAG,
        datum=datum,
        von=datetime.fromisoformat(von),
        bis=datetime.fromisoformat(bis),
        start_utc=von,
        ende_utc=bis,
    )


def gestartete_fenster(
    zeilen: Iterable[Mapping], jetzt: datetime, vorlauf_min: float, cfg: Mapping | None = None
) -> list[Fenster]:
    """Fenster der gestarteten Abende, aeltester zuerst. Ein Abend beginnt `vorlauf_min` vor dem
    Start-Klick, nie vor dem Ende des vorigen, und endet beim Beenden oder Auto-Ende.
    """
    cfg = einstellungen() if cfg is None else cfg
    gueltig = []
    for z in zeilen:
        start = _als_utc(z.get("start_utc") or "")
        auto = _als_utc(z.get("auto_ende_utc") or "")
        if start is not None and auto is not None and isinstance(z.get("id"), int):
            gueltig.append((start, z["id"], auto, _als_utc(z.get("ende_utc") or "")))
    liste: list[Fenster] = []
    for start, nr, auto, ende in sorted(gueltig, key=lambda g: (g[0], g[1])):
        bis = min(ende, auto) if ende else auto
        von = start - timedelta(minutes=vorlauf_min)
        if liste:
            von = max(von, liste[-1].bis)
        if bis <= von:
            continue
        laeuft = ende is None and jetzt < auto
        liste.append(
            Fenster(
                id=f"s:{nr}",
                art=GESTARTET,
                datum=_datum(start, cfg),
                von=von,
                bis=bis,
                start_utc=utc_text(start),
                ende_utc=None if laeuft else utc_text(bis),
                auto_ende_utc=utc_text(auto),
                laeuft=laeuft,
            )
        )
    return liste


def fenster_fuer(
    abend_id: object, gestartet: Sequence[Fenster] = (), cfg: Mapping | None = None
) -> Fenster | None:
    """Das Fenster zur Abend-ID; None bei ungueltiger ID oder unbekanntem gestartetem Abend."""
    treffer = _ID.fullmatch(abend_id) if isinstance(abend_id, str) else None
    if treffer is None:
        return None
    if treffer[1] is None:
        return next((f for f in gestartet if f.id == abend_id), None)
    try:
        return tag_fenster(treffer[1], cfg)
    except ValueError:
        return None


def _abend_id(start: datetime, gestartet: Sequence[Fenster], cfg: Mapping) -> str:
    """Der gestartete Abend, in dessen Fenster ein Versuch beginnt, sonst sein Tag-Abend."""
    return next((f.id for f in gestartet if f.enthaelt(start)), None) or f"t:{_datum(start, cfg)}"


def abend_id_von(
    start_utc: str, gestartet: Sequence[Fenster] = (), cfg: Mapping | None = None
) -> str | None:
    """Abend-ID, zu der ein Kampfbeginn gehoert; None ohne gueltige Zeit."""
    zeit = _als_utc(start_utc)
    return (
        None
        if zeit is None
        else _abend_id(zeit, gestartet, einstellungen() if cfg is None else cfg)
    )


def _versuchsgruppen(
    kaempfe: Iterable[dict], cfg: Mapping, gestartet: Sequence[Fenster] = ()
) -> dict[str, list[list[dict]]]:
    """Kaempfe je Abend-ID als Versuche, nach Beginn sortiert; ein Versuch ist eine Liste von
    Aufzeichnungen. Kaempfe ohne Zeit oder aus `ohne_kategorien` fallen weg.
    """
    toleranz = timedelta(seconds=cfg["doppelt_toleranz_s"])
    je_reihe: dict[tuple, list[tuple[datetime, datetime, dict]]] = defaultdict(list)
    for k in kaempfe:
        start = _als_utc(k.get("start_utc") or "")
        if start is None or k.get("kategorie") in cfg["ohne_kategorien"]:
            continue
        ende = start + timedelta(milliseconds=k.get("dauer_ms") or 0)
        je_reihe[(k.get("boss_id"), k.get("modus"))].append((start, ende, k))

    versuche: list[tuple[datetime, list[dict]]] = []
    for reihe in je_reihe.values():
        reihe.sort(key=lambda e: (e[0], e[2].get("id") or 0))
        gruppe_ende = None
        for start, ende, k in reihe:
            if gruppe_ende is not None and start <= gruppe_ende + toleranz:
                versuche[-1][1].append(k)
                gruppe_ende = max(gruppe_ende, ende)
            else:
                versuche.append((start, [k]))
                gruppe_ende = ende

    je_abend: dict[str, list[list[dict]]] = defaultdict(list)
    for start, gruppe in sorted(versuche, key=lambda v: (v[0], v[1][0].get("id") or 0)):
        je_abend[_abend_id(start, gestartet, cfg)].append(gruppe)
    return je_abend


def versuche_von(
    kaempfe: Iterable[dict], abend_id: str, cfg: Mapping | None = None, gestartet=()
) -> list[list[dict]]:
    """Die Versuche eines Abends (je Versuch seine Aufzeichnungen), nach Beginn; fuer den
    Rueckblick (`raidkompass.rueckblick`)."""
    cfg = einstellungen() if cfg is None else cfg
    return _versuchsgruppen(kaempfe, cfg, gestartet).get(abend_id, [])


def abende(
    kaempfe: Iterable[dict], cfg: Mapping | None = None, gestartet: Sequence[Fenster] = ()
) -> list[dict]:
    """Liste der Abende, neuester Beginn zuerst: je Abend ID, Art, Datum, Zeiten, ob er laeuft,
    Bossnamen in Reihenfolge und Zahl der Versuche. Ein laufender gestarteter Abend steht auch
    ohne Versuch in der Liste.
    """
    cfg = einstellungen() if cfg is None else cfg
    je_abend = _versuchsgruppen(kaempfe, cfg, gestartet)
    fenster = {f.id: f for f in gestartet}
    for f in gestartet:
        if f.laeuft:
            je_abend.setdefault(f.id, [])
    liste = []
    for abend_id, versuche in je_abend.items():
        f = fenster.get(abend_id) or fenster_fuer(abend_id, cfg=cfg)
        liste.append(
            {
                "id": f.id,
                "art": f.art,
                "datum": f.datum,
                "start_utc": f.start_utc,
                "ende_utc": f.ende_utc,
                "auto_ende_utc": f.auto_ende_utc,
                "laeuft": f.laeuft,
                "bosse": list(dict.fromkeys(g[0].get("boss_name") or "" for g in versuche)),
                "versuche": len(versuche),
            }
        )
    return sorted(liste, key=lambda a: (a["start_utc"], a["id"]), reverse=True)


def versuch_nr(
    kaempfe: Iterable[dict],
    kampf_id: int,
    cfg: Mapping | None = None,
    gestartet: Sequence[Fenster] = (),
) -> dict | None:
    """Der wievielte Versuch am Boss (gleicher Modus) der Kampf an seinem Abend war: {nr, von};
    doppelte Aufzeichnungen zaehlen einmal. None bei ungueltiger Zeit oder Kategorie aus
    `ohne_kategorien`.
    """
    cfg = einstellungen() if cfg is None else cfg
    for versuche in _versuchsgruppen(kaempfe, cfg, gestartet).values():
        for gruppe in versuche:
            if not any(k.get("id") == kampf_id for k in gruppe):
                continue
            reihe = (gruppe[0].get("boss_id"), gruppe[0].get("modus"))
            gleiche = [g for g in versuche if (g[0].get("boss_id"), g[0].get("modus")) == reihe]
            return {"nr": gleiche.index(gruppe) + 1, "von": len(gleiche)}
    return None


def _vertreter(gruppe: list[dict], berichte: Mapping) -> dict:
    """Die vollstaendigste Aufzeichnung eines Versuchs: mit Bericht, mehr Spieler, laenger."""
    return max(
        gruppe,
        key=lambda k: (
            k.get("id") in berichte,
            k.get("spieler_anzahl") or 0,
            k.get("dauer_ms") or 0,
            -(k.get("id") or 0),
        ),
    )


def _spieler_schluessel(s: Mapping) -> str:
    """Wer ein Spieler ueber Versuche hinweg ist: das Konto, ohne Konto der Name."""
    return s.get("konto") or s.get("name") or ""


def _zahl(wert: object) -> bool:
    """Echte Zahl (keine Wahrheitswerte)."""
    return isinstance(wert, int | float) and not isinstance(wert, bool)


def _rest(bericht: Mapping) -> float | None:
    """Rest-Leben des Bosses in Prozent laut Bericht; None, wenn es unbekannt ist."""
    wert = bericht.get("boss_rest")
    return float(wert) if _zahl(wert) and 0 <= wert <= 100 else None


def _wipe_ab(bericht: Mapping) -> int | None:
    """Beginn des verlorenen Rests eines Wipes laut Bericht; None bei Kill oder unbekannt."""
    wert = bericht.get("wipe_ab_ms")
    return int(wert) if _zahl(wert) and wert >= 0 else None


def _fehler(bericht: Mapping) -> Iterator[tuple[Mapping | None, Mapping]]:
    """Fehler-Mechaniken eines Berichts als (Spieler, Mechanik); am Gegner ist der Spieler None."""
    for s in bericht.get("spieler") or []:
        for m in s.get("mechaniken") or []:
            if m.get("art") == "fehler" and m.get("ei_name"):
                yield s, m
    for m in bericht.get("gegner_mechaniken") or []:
        if m.get("art") == "fehler" and m.get("ei_name"):
            yield None, m


def _versuch(
    kampf: dict, nr: int, bericht: Mapping, bewertung: Mapping, eintrag_zu: EintragZu
) -> dict:
    """Ein Versuch fuer den Vergleich: Zahlen, Fortschritt, Episoden mit Namen, erster Tod."""
    namen = {s.get("nr"): s.get("name") or "" for s in bericht.get("spieler") or []}
    episoden = sorted(
        (
            {
                **e,
                "ursache": e.get("ursache") or dict(UNBEKANNT),
                "name": namen.get(e.get("nr"), ""),
            }
            for e in bericht.get("episoden") or []
        ),
        key=lambda e: (e.get("zeit_ms") or 0, e.get("nr") or 0),
    )
    tode = [e for e in episoden if e.get("art") == "tod"]
    erster = tode[0] if tode else None
    wipe_ab = _wipe_ab(bericht)
    vor_wipe = [e for e in episoden if wipe_ab is None or (e.get("zeit_ms") or 0) < wipe_ab]
    einzeln, gruppe, nach_wipe = 0, 0, 0
    for _, m in _fehler(bericht):
        vor, nach = noten.vor_und_nach_wipe(m, bewertung, wipe_ab)
        nach_wipe += nach
        # Gruppenthemen (z. B. Black Goo) sind kein Fehler Einzelner: sie stehen in Top-Mechaniken
        # und Merkzettel, nicht in der Fehlerzahl; Gruppen-Fails gehoeren der Gruppe.
        if m.get("gruppenthema"):
            gruppe += vor
        elif not katalog.gruppen_fail(eintrag_zu(m["ei_name"])):
            einzeln += vor
    erfolg = bool(kampf.get("erfolg"))
    dauer_ms = int(kampf.get("dauer_ms") or 0)
    gewertet_ms = wipe_ab if wipe_ab is not None and not erfolg else dauer_ms
    rest = _rest(bericht)
    boon_noten = {}
    for g in bericht.get("gruppen") or []:
        n = g.get("noten") or {}
        boon_noten[str(g.get("gruppe"))] = {b: (n.get(b) or {}).get("stufe") for b in noten.BOONS}
    return {
        "kampf_id": kampf["id"],
        "nr": nr,
        "start_utc": kampf.get("start_utc") or "",
        "dauer_ms": dauer_ms,
        "erfolg": erfolg,
        "boss_rest": rest,
        "boss_rest_je_ziel": _rest_je_ziel(bericht),
        "fortschritt": 100.0 if erfolg else (None if rest is None else round(100 - rest, 2)),
        "phase": _phase(bericht),
        "downs": sum(1 for e in episoden if e.get("art") == "down"),
        "tode": len(tode),
        "downs_vor_wipe": sum(1 for e in vor_wipe if e.get("art") == "down"),
        "tode_vor_wipe": sum(1 for e in vor_wipe if e.get("art") == "tod"),
        "fehler": einzeln,
        "gruppenthemen": gruppe,
        "gewertet_ms": gewertet_ms,
        "fehler_je_min": round(einzeln * MS_JE_MIN / gewertet_ms, 2) if gewertet_ms > 0 else None,
        "wipe_ab_ms": wipe_ab,
        "nach_wipe": nach_wipe,
        "erster_tod": (
            {
                "name": erster["name"],
                "zeit_ms": erster.get("zeit_ms") or 0,
                "ursache": erster["ursache"],
                "wertung": _wertung(erster),
            }
            if erster
            else None
        ),
        "episoden": episoden,
        "breakbar": _breakbar_fenster(bericht),
        "boon_noten": boon_noten,
    }


def _wertung(e: Mapping) -> str:
    """Wie eine Episode zaehlt: `zaehlt`, `folgetod` (Folge des Wipes) oder `aufgabe`."""
    if e.get("zaehlt"):
        return "zaehlt"
    return "folgetod" if e.get("folgetod") else "aufgabe"


def _rest_je_ziel(bericht: Mapping) -> list[dict] | None:
    """Rest-Leben je Ziel bei Zwillingen (Twin Largos) laut Bericht, sonst None."""
    liste = bericht.get("boss_rest_je_ziel")
    if not isinstance(liste, list):
        return None
    return [
        {"name": str(z.get("name") or ""), "rest": float(z["rest"])}
        for z in liste
        if isinstance(z, Mapping) and _zahl(z.get("rest"))
    ]


def _phase(bericht: Mapping) -> dict | None:
    """Erreichte Phase laut Bericht (Name und Nummer); None ohne Phasen."""
    phase = bericht.get("erreichte_phase")
    if not isinstance(phase, Mapping) or not _zahl(phase.get("nr")):
        return None
    return {"name": str(phase.get("name") or ""), "nr": int(phase["nr"])}


def _breakbar_fenster(bericht: Mapping) -> list[dict]:
    """Breakbar-Fenster eines Versuchs: Beginn, Ziele, Dauer, CC-Summe und Ergebnis (`gebrochen`,
    `verpasst`, sonst `unbekannt`).
    """
    liste = []
    for f in bericht.get("breakbar") or []:
        start, ende = f.get("start_ms"), f.get("ende_ms")
        if not (_zahl(start) and _zahl(ende)):
            continue
        beitrag = f.get("beitrag") or {}
        ergebnis = f.get("ergebnis")
        liste.append(
            {
                "start_ms": int(start),
                "dauer_ms": max(int(ende) - int(start), 0),
                "ziele": [str(z) for z in f.get("ziele") or []],
                "summe": round(sum(float(v) for v in beitrag.values() if _zahl(v)), 1),
                "ergebnis": ergebnis if ergebnis in BREAKBAR_ERGEBNISSE else "unbekannt",
            }
        )
    return liste


def _mechaniken(
    berichte: Sequence[Mapping],
    eintrag_zu: EintragZu,
    bewertung: Mapping,
    boss_katalog: dict | None,
) -> list[dict]:
    """Fehler-Mechaniken des Bosses ueber alle Versuche, teuerste zuerst. "x von y" zaehlt je
    Versuch und Konto statt je Treffer. `downs` sind Downs oder Tode mit dieser Mechanik als
    vermuteter Ursache.
    """
    n = len(berichte)
    summen: dict[tuple[str, str], dict] = {}
    downs: dict[str, int] = defaultdict(int)
    kosten = _kosten(berichte, bewertung, boss_katalog)

    for i, bericht in enumerate(berichte):
        wipe_ab = _wipe_ab(bericht)
        episoden = bericht.get("episoden") or []
        for e in episoden:
            ursache = e.get("ursache") or {}
            if (
                e.get("zaehlt")
                and ursache.get("art") == "mechanik"
                and tode.beginnt_ausfall(e, episoden)
            ):
                downs[ursache.get("ei_name")] += 1
        for s, m in _fehler(bericht):
            betrifft = "gegner" if s is None else "spieler"
            z = summen.setdefault(
                (betrifft, m["ei_name"]),
                {
                    "ei_name": m["ei_name"],
                    "betrifft": betrifft,
                    "je_versuch": [0] * n,
                    "konten": [set() for _ in range(n)],
                    "nach_wipe": 0,
                    "spieler": {},
                    "gruppenthema": False,
                    "vorlaeufig": False,
                },
            )
            vor, nach = noten.vor_und_nach_wipe(m, bewertung, wipe_ab)
            z["je_versuch"][i] += vor
            z["nach_wipe"] += nach
            z["vorlaeufig"] |= bool(m.get("vorlaeufig"))
            z["gruppenthema"] |= bool(m.get("gruppenthema"))
            if s is not None and vor:
                schluessel = _spieler_schluessel(s)
                z["konten"][i].add(schluessel)
                wer = z["spieler"].setdefault(schluessel, {"anzahl": 0, "je_versuch": [0] * n})
                wer.update(name=s.get("name") or "", konto=s.get("konto") or "")
                wer["anzahl"] += vor
                wer["je_versuch"][i] += vor

    teilnahme = _teilnahme(berichte)
    liste = []
    for z in summen.values():
        eintrag = eintrag_zu(z["ei_name"])
        summe = sum(z["je_versuch"])
        je_spieler = sorted(
            (
                {
                    "name": w["name"],
                    "konto": w["konto"],
                    "anzahl": w["anzahl"],
                    "versuche_getroffen": sum(1 for x in w["je_versuch"] if x),
                    "je_versuch": w["je_versuch"],
                    "teilnahme": teilnahme.get(schluessel, 0),
                }
                for schluessel, w in z["spieler"].items()
            ),
            key=lambda w: (-w["anzahl"], w["name"]),
        )
        liste.append(
            {
                "ei_name": z["ei_name"],
                "name": katalog.anzeigename(eintrag) if eintrag else z["ei_name"],
                "was": katalog.text(eintrag, "was") if eintrag else "",
                "betrifft": z["betrifft"],
                "summe": summe,
                "downs": downs.get(z["ei_name"], 0) if z["betrifft"] == "spieler" else 0,
                "gruppenthema": z["gruppenthema"],
                "betroffen": len(je_spieler),
                "je_versuch": z["je_versuch"],
                "versuche_mit": sum(1 for x in z["je_versuch"] if x),
                "je_versuch_konten": [len(k) for k in z["konten"]],
                "nach_wipe": z["nach_wipe"],
                "je_spieler": je_spieler,
                "kosten": float(kosten.get((z["betrifft"], z["ei_name"]), 0.0)),
                "vorlaeufig": z["vorlaeufig"] or bool(eintrag and katalog.vorlaeufig(eintrag)),
            }
        )
    return sorted(liste, key=lambda m: (-m["kosten"], -m["summe"], m["ei_name"]))


def _kosten(
    berichte: Iterable[Mapping], bewertung: Mapping, boss_katalog: dict | None
) -> dict[tuple[str, str], float]:
    """Punkte je (betrifft, Mechanik) ueber alle Versuche, gerechnet wie die Mechanik-Note: je
    Spieler persoenliche Fehler und Gruppenthemen als eigene Reihe, Gegner-Mechaniken als eine
    Reihe ohne Folgen.
    """
    summe: dict[tuple[str, str], float] = defaultdict(float)
    for bericht in berichte:
        wipe_ab = _wipe_ab(bericht)
        episoden = bericht.get("episoden") or []
        reihen = [
            ("spieler", s.get("nr"), s.get("mechaniken") or [], episoden, gruppenthema)
            for s in bericht.get("spieler") or []
            for gruppenthema in (False, True)
        ]
        reihen.append(("gegner", None, bericht.get("gegner_mechaniken") or [], [], False))
        for betrifft, nr, mechaniken, eigene, gruppenthema in reihen:
            punkte = noten.punkte_je_mechanik(
                nr, mechaniken, eigene, boss_katalog, bewertung, wipe_ab, gruppenthema
            )
            for name, wert in punkte.items():
                summe[(betrifft, name)] += wert
    return summe


def _teilnahme(berichte: Iterable[Mapping]) -> dict[str, int]:
    """In wie vielen Versuchen jeder Spieler dabei war (Nenner fuer seine Treffer)."""
    zaehler: dict[str, int] = defaultdict(int)
    for bericht in berichte:
        for schluessel in {_spieler_schluessel(s) for s in bericht.get("spieler") or []}:
            zaehler[schluessel] += 1
    return dict(zaehler)


def _merkzettel(mechaniken: Sequence[dict], eintrag_zu: EintragZu, cfg: Mapping) -> list[dict]:
    """Die teuersten Fehler-Mechaniken mit Lead-Satz und Ausweich-Tipp aus dem Katalog; ohne Eintrag
    kein Tipp. Mechaniken mit gleichem Kurznamen sind ein Punkt (Zahl und Kosten summiert).
    """
    punkte: dict[str, tuple[float, dict]] = {}
    for m in mechaniken:
        eintrag = eintrag_zu(m["ei_name"])
        if m["kosten"] <= 0 or eintrag is None:
            continue
        kurz = katalog.kurzname(eintrag)
        if kurz in punkte:
            kosten, zettel = punkte[kurz]
            zettel["zahl"] += m["summe"]
            zettel["vorlaeufig"] = zettel["vorlaeufig"] or m["vorlaeufig"]
            punkte[kurz] = (kosten + m["kosten"], zettel)
            continue
        satz, ausweichen = katalog.text(eintrag, "fuer_lead"), katalog.text(eintrag, "ausweichen")
        zettel = {
            "ei_name": m["ei_name"],
            "name": m["name"],
            "zahl": m["summe"],
            "satz": satz,
            "ausweichen": ""
            if _wiederholt(ausweichen, satz, cfg["merkzettel_gleich_ab"])
            else ausweichen,
            "vorlaeufig": m["vorlaeufig"],
        }
        punkte[kurz] = (m["kosten"], zettel)
    # sorted ist stabil: bei gleichen Kosten bleibt die Reihenfolge der Mechaniken-Liste.
    reihe = sorted(punkte.values(), key=lambda p: -p[0])
    return [zettel for _, zettel in reihe[: cfg["merkzettel"]]]


def _wiederholt(text: str, vorlage: str, ab_anteil: float) -> bool:
    """Ob `text` vor allem Woerter aus `vorlage` hat (Stamm: erste 5 Buchstaben, ab 4 Zeichen)."""
    staemme = [w[:5] for w in re.findall(r"\w{4,}", text.lower())]
    if not staemme:
        return True
    vorhanden = {w[:5] for w in re.findall(r"\w{4,}", vorlage.lower())}
    return sum(s in vorhanden for s in staemme) / len(staemme) >= ab_anteil


def _cc(berichte: Iterable[Mapping]) -> list[dict]:
    """Breakbar-Schaden je Spieler ueber alle Versuche; Spieler ohne erfassten Wert fehlen."""
    je: dict[str, dict] = {}
    for bericht in berichte:
        for s in bericht.get("spieler") or []:
            wert = s.get("cc")
            if wert is None:
                continue
            z = je.setdefault(_spieler_schluessel(s), {"breakbar": 0.0})
            z.update(name=s.get("name") or "", konto=s.get("konto") or "")
            z["breakbar"] += float(wert)
    gesamt = sum(z["breakbar"] for z in je.values())
    liste = [
        {
            "name": z["name"],
            "konto": z["konto"],
            "breakbar": round(z["breakbar"], 1),
            "anteil": round(100 * z["breakbar"] / gesamt, 1) if gesamt else 0.0,
        }
        for z in je.values()
    ]
    return sorted(liste, key=lambda z: (-z["breakbar"], z["name"]))


def _spieler(berichte: Sequence[Mapping]) -> list[dict]:
    """Alle Spieler des Bosses am Abend nach Gruppe und Name (kein DPS-Rennen). `namen` sind alle
    Charakternamen des Kontos, damit die Hilfesitzung auch fruehere Charaktere ersetzt.
    """
    teilnahme = _teilnahme(berichte)
    je: dict[str, dict] = {}
    for bericht in berichte:
        for s in bericht.get("spieler") or []:
            gruppe = s.get("gruppe")
            schluessel = _spieler_schluessel(s)
            namen = je[schluessel]["namen"] if schluessel in je else []
            if s.get("name") and s["name"] not in namen:
                namen.append(s["name"])
            je[schluessel] = {
                "name": s.get("name") or "",
                "namen": namen,
                "konto": s.get("konto") or "",
                "gruppe": gruppe
                if isinstance(gruppe, int) and not isinstance(gruppe, bool)
                else None,
                "versuche": teilnahme[schluessel],
            }
    return sorted(je.values(), key=lambda s: (s["gruppe"] is None, s["gruppe"] or 0, s["name"]))


def _ueberleben_punkte(bericht: Mapping) -> float:
    """Summe der Ueberleben-Punkte aller Spieler eines Versuchs, direkt aus den Noten: ein Down, der
    im Tod endet, zaehlt einmal, Gruppen-Fails nicht, lange Totzeit mit Zuschlag, genau wie auf
    der Kampfseite.
    """
    return sum(
        ((s.get("noten") or {}).get("ueberleben") or {}).get("wert") or 0
        for s in bericht.get("spieler") or []
    )


def _punkte(versuch: Mapping, cfg: Mapping) -> float:
    """Fehlerpunkte eines Versuchs: Ueberleben-Punkte aller Spieler (`u4`) und Fehler."""
    return versuch["u4"] + cfg["trend"]["fehler"] * versuch["fehler"]


def _je_min(versuch: Mapping, cfg: Mapping) -> float:
    """Fehlerpunkte je Minute gewerteter Kampfzeit (mindestens eine Minute, kurze Wipes ehrlich)."""
    minuten = max(versuch["gewertet_ms"], MS_JE_MIN) / MS_JE_MIN
    return _punkte(versuch, cfg) / minuten


def _trend(versuche: Sequence[Mapping], cfg: Mapping) -> tuple[str, str | None]:
    """Wird die Gruppe besser? Letzter Versuch gegen den Schnitt davor: Kill vor Wipe, dann
    erreichte Phase, dann verbranntes Boss-Leben, zuletzt Fehlerpunkte je Minute.
    """
    if len(versuche) < 2:
        return "offen", None
    letzter, davor = versuche[-1], versuche[:-1]
    kills = [v for v in davor if v["erfolg"]]
    if letzter["erfolg"] != bool(kills):
        return ("besser" if letzter["erfolg"] else "schlechter"), "kill"
    if letzter["erfolg"]:
        return _trend_fehler(letzter, kills, cfg)
    for wert, grenze, grund in (
        (_phase_nr, cfg["trend"]["phase_stufen"], "phase"),
        (lambda v: v["fortschritt"], cfg["trend"]["fortschritt_punkte"], "fortschritt"),
    ):
        frueher = [wert(v) for v in davor if wert(v) is not None]
        if wert(letzter) is not None and frueher:
            unterschied = wert(letzter) - statistics.fmean(frueher)
            if abs(unterschied) >= grenze:
                return ("besser" if unterschied > 0 else "schlechter"), grund
    return _trend_fehler(letzter, davor, cfg)


def _phase_nr(versuch: Mapping) -> int | None:
    """Nummer der erreichten Phase eines Versuchs; None ohne Phasen."""
    return versuch["phase"]["nr"] if versuch["phase"] else None


def _trend_fehler(letzter: Mapping, davor: Sequence[Mapping], cfg: Mapping) -> tuple[str, str]:
    """Fehlerpunkte je Minute des letzten Versuchs gegen den Schnitt von `davor`."""
    schnitt = statistics.fmean(_je_min(v, cfg) for v in davor)
    unterschied = _je_min(letzter, cfg) - schnitt
    if abs(unterschied) <= cfg["trend"]["gleich_anteil"] * schnitt:
        return "gleich", "fehler"
    return ("besser" if unterschied < 0 else "schlechter"), "fehler"


def _boss(
    gruppen: Sequence[list[dict]],
    berichte: Mapping,
    katalog_boss: Callable[[int], dict | None],
    cfg: Mapping,
) -> dict | None:
    """Auswertung eines Bosses (ein Modus) am Abend; None, wenn kein Versuch einen Bericht hat."""
    bewertung = konfig_datei("bewertung.json")
    gewertet = []
    for nr, gruppe in enumerate(gruppen, start=1):
        kampf = _vertreter(gruppe, berichte)
        bericht = berichte.get(kampf.get("id"))
        if bericht is not None:
            gewertet.append((nr, gruppe, kampf, bericht))
    if not gewertet:
        return None

    ihre_berichte = [bericht for *_, bericht in gewertet]
    erster = gruppen[0][0]
    stand = ihre_berichte[0].get("katalog") or katalog.KEIN_KATALOG
    # Der Stand kommt aus dem Bericht: wurde er ohne Katalog gerechnet, gibt es auch keine Texte.
    boss_katalog = katalog_boss(erster.get("boss_id")) if stand != katalog.KEIN_KATALOG else None
    cm = erster.get("modus") in ("cm", "lcm")
    eintrag_zu = functools.partial(katalog.in_boss, boss_katalog, cm=cm)
    # Mehrere Aufzeichnungen desselben Versuchs (mehrere Spieler loggen) zaehlen einmal.
    versuche = [
        {**_versuch(kampf, nr, bericht, bewertung, eintrag_zu), "aufzeichnungen": len(gruppe)}
        for nr, gruppe, kampf, bericht in gewertet
    ]
    mechaniken = _mechaniken(ihre_berichte, eintrag_zu, bewertung, boss_katalog)
    # `u4` nur fuer den Trend: die Ueberleben-Punkte des Versuchs, nicht Teil der Ausgabe.
    trend, trend_grund = _trend(
        [{**v, "u4": _ueberleben_punkte(b)} for v, (*_, b) in zip(versuche, gewertet, strict=True)],
        cfg,
    )
    return {
        "boss_id": erster.get("boss_id"),
        "name": erster.get("boss_name") or "",
        "modus": erster.get("modus"),
        "katalog": stand,
        "versuche": versuche,
        "reihen": {
            "tode": [v["tode"] for v in versuche],
            "downs": [v["downs"] for v in versuche],
            "tode_vor_wipe": [v["tode_vor_wipe"] for v in versuche],
            "downs_vor_wipe": [v["downs_vor_wipe"] for v in versuche],
            "fehler": [v["fehler"] for v in versuche],
            "fehler_je_min": [v["fehler_je_min"] for v in versuche],
            "fortschritt": [v["fortschritt"] for v in versuche],
            "dauer_s": [round(v["dauer_ms"] / 1000, 1) for v in versuche],
        },
        "trend": trend,
        "trend_grund": trend_grund,
        "mechaniken": mechaniken,
        "spieler": _spieler(ihre_berichte),
        "cc": _cc(ihre_berichte),
        "merkzettel": _merkzettel(mechaniken, eintrag_zu, cfg),
    }


def abend(
    kaempfe: Iterable[dict],
    berichte: Mapping[int, Mapping],
    katalog_boss: Callable[[int], dict | None] = katalog.boss,
    abend_id: str | None = None,
    cfg: Mapping | None = None,
    gestartet: Sequence[Fenster] = (),
) -> dict:
    """Der Abend `abend_id` (ohne Angabe der neueste) je Boss und Modus: {id, datum, bosse}, Bosse
    in Reihenfolge des ersten Versuchs. Wirft ValueError bei ungueltiger oder unbekannter ID.
    """
    cfg = einstellungen() if cfg is None else cfg
    if abend_id is None:
        liste = abende(kaempfe, cfg, gestartet)
        if not liste:
            raise ValueError("Kein Kampf mit gueltiger Zeit und kein Abend angegeben.")
        abend_id = liste[0]["id"]
    fenster = fenster_fuer(abend_id, gestartet, cfg)
    if fenster is None:
        raise ValueError(f"Unbekannter Abend: {abend_id!r}")
    je_boss: dict[tuple, list[list[dict]]] = defaultdict(list)
    for gruppe in _versuchsgruppen(kaempfe, cfg, gestartet).get(fenster.id, []):
        je_boss[(gruppe[0].get("boss_id"), gruppe[0].get("modus"))].append(gruppe)
    bosse = [_boss(gruppen, berichte, katalog_boss, cfg) for gruppen in je_boss.values()]
    return {
        "id": fenster.id,
        "datum": fenster.datum,
        "bosse": [b for b in bosse if b is not None],
    }


def main(argv: list[str] | None = None) -> int:
    """Kommandozeile: rechnet einen Beispielabend aus den V1-Beispielen (Samarog, Wipe und Kill)."""
    import json  # noqa: PLC0415

    from raidkompass.pfade import PAKET  # noqa: PLC0415

    del argv  # keine Argumente
    beispiele = PAKET.parent / "tests" / "daten" / "gw2" / "e3" / "beispiele"
    wipe = json.loads((beispiele / "kampfbericht_wipe_folgetode.json").read_text(encoding="utf8"))
    kill = json.loads((beispiele / "kampfbericht_normal.json").read_text(encoding="utf8"))
    samarog = {"boss_id": 17188, "boss_name": "Samarog", "kategorie": "Raid", "modus": "normal"}
    beispiel = [
        {**samarog, "id": 1, "erfolg": 0, "start_utc": "2026-12-11T19:10:00Z", "dauer_ms": 182000},
        {**samarog, "id": 2, "erfolg": 1, "start_utc": "2026-12-11T19:20:00Z", "dauer_ms": 380000},
    ]
    ergebnis = abend(beispiel, {1: wipe, 2: kill})
    sys.stdout.reconfigure(encoding="utf8")
    print(json.dumps(ergebnis, ensure_ascii=False, indent=1)[:3000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Noten S bis D fuer Schaden, Boons, Ueberleben und Mechaniken.

Aufruf von Hand: `python -m raidkompass.noten <bereich> <wert> [boon]` druckt die Note.

Grenzen stehen in `konfig/bewertung.json`, Abschnitt `noten`. Bewertet wird der gerundete Wert,
damit Anzeige und Stufe nie auseinanderfallen. Folgetode, Aufgaben, Gruppenthemen und
Gruppenfehler sind keine persoenlichen Fehler.
"""

from __future__ import annotations

import json
import math
import sys
from collections import Counter

from raidkompass import katalog, tode
from raidkompass.konfig import konfig_datei

STUFEN = ("S", "A", "B", "C")
STUFE_REST = "D"
BOONS = ("quickness", "alacrity")
EINHEIT = {"schaden": "prozent", "boons": "prozent", "ueberleben": "punkte", "mechaniken": "punkte"}
NACHKOMMA = {"prozent": 1, "punkte": 1}
MASSSTAB_MIT_BOONS = ("support", "heiler")


def gegebene_boons(boons: str | None) -> tuple[str, ...]:
    """Boons, die ein Spieler gibt: "beide" heisst beide, ein Boon-Name nur dieser, sonst keiner.

    Einzige Stelle fuer diese Zuordnung (Noten, Kampfbericht, Zusammenfassung, Noten-Verlauf).
    """
    if boons == "beide":
        return BOONS
    return (boons,) if boons in BOONS else ()


def boon_stufen(cfg: dict, boon: str, boss_id: int | None = None) -> dict[str, float]:
    """Grenzen S, A, B, C eines Boons; `stufen_je_boss` ueberschreibt sie fuer einzelne Bosse.

    Ein unbekannter Boon ist ein Fehler im Aufrufer und wird nicht still benotet.
    """
    if boon not in BOONS:
        raise ValueError(f"unbekannter Boon: {boon!r}")
    abschnitt = cfg["noten"]["boons"]
    je_boss = abschnitt["stufen_je_boss"].get(str(boss_id)) or {}
    return dict(je_boss.get("stufen") or abschnitt["stufen"])


def grenzen(
    bereich: str, cfg: dict, boon: str | None = None, boss_id: int | None = None
) -> dict[str, float]:
    """Grenzen S, A, B, C eines Bereichs; bei Boons je Boss (`boon_stufen`)."""
    abschnitt = cfg["noten"][bereich]
    if bereich == "boons":
        return boon_stufen(cfg, boon, boss_id)
    return dict(abschnitt["grenzen"])


def stufe(
    bereich: str, wert: float, cfg: dict, boon: str | None = None, boss_id: int | None = None
) -> str:
    """Stufe S bis D fuer einen Wert; `boon` und `boss_id` nur im Bereich `boons`."""
    hoch = cfg["noten"][bereich]["besser"] == "hoch"
    for name, grenze in grenzen(bereich, cfg, boon, boss_id).items():
        if (wert >= grenze) if hoch else (wert <= grenze):
            return name
    return STUFE_REST


def note(
    bereich: str,
    wert: float,
    cfg: dict,
    boon: str | None = None,
    vorlaeufig: bool = False,
    boss_id: int | None = None,
) -> dict:
    """Note nach Schema (`stufe`, `wert`, `einheit`, `vorlaeufig`, `s_ab`, `hoechst`)."""
    einheit = EINHEIT[bereich]
    gerundet = round(float(wert), NACHKOMMA[einheit])
    boons = bereich == "boons"
    return {
        "stufe": stufe(bereich, gerundet, cfg, boon, boss_id),
        "wert": gerundet,
        "einheit": einheit,
        "vorlaeufig": vorlaeufig,
        "s_ab": boon_stufen(cfg, boon, boss_id)["S"] if boons else None,
        "hoechst": cfg["noten"]["boons"]["hoechst"] if boons else None,
    }


def schaden(ich: float, median: float, bestwert: float, cfg: dict) -> dict | None:
    """Schadensnote: `wert` ist der DPS in Prozent der Wingman-Mitte der Spec. Die Stufe kommt aus
    den Grenzen als DPS (`schaden_grenzen_dps`), damit Note und angezeigte Grenze nie
    auseinanderfallen. None ohne Mitte oder Bestwert.
    """
    if median <= 0 or bestwert <= 0:
        return None
    n = note("schaden", ich / median * 100, cfg)
    erreicht = [
        g["stufe"] for g in schaden_grenzen_dps(median, bestwert, cfg) if ich >= g["ab_dps"]
    ]
    return {**n, "stufe": erreicht[0] if erreicht else STUFE_REST}


def schaden_grenzen_dps(median: float, bestwert: float, cfg: dict) -> list[dict]:
    """Die Notengrenzen S bis C als DPS: Mitte mal Grenze in Prozent, aufgerundet und hoechstens der
    Bestwert. Liste `[{"stufe", "ab_dps"}]` von S abwaerts (der Hilfe-Server erlaubt nur
    kleingeschriebene Schluessel).
    """
    return [
        {"stufe": s, "ab_dps": float(min(math.ceil(median * prozent / 100), bestwert))}
        for s, prozent in grenzen("schaden", cfg).items()
    ]


def zu_lange_tot(zeit_tot_ms: int, dauer_ms: int, cfg: dict) -> bool:
    """Mehr als `tot_max_anteil` des Kampfes tot: keine Schaden-Note, das bewertet Ueberleben.

    Die Schaden-Note gibt es nur bei Kills; die gewertete Zeit ist dort wie beim Ueberleben das
    Kampfende (`dauer_ms`).
    """
    return dauer_ms > 0 and zeit_tot_ms / dauer_ms > cfg["noten"]["schaden"]["tot_max_anteil"]


def naechste_stufe(ich: float, grenzen_dps: list[dict]) -> dict | None:
    """Naechstbessere Stufe und wie viel Schaden je Sekunde dorthin fehlt; None ab S."""
    erreicht = [i for i, g in enumerate(grenzen_dps) if ich >= g["ab_dps"]]
    if erreicht and erreicht[0] == 0:
        return None
    ziel = grenzen_dps[erreicht[0] - 1] if erreicht else grenzen_dps[-1]
    return {"stufe": ziel["stufe"], "fehlt_dps": round(ziel["ab_dps"] - ich, 1)}


def _schlechteste(noten: list[dict]) -> dict | None:
    """Die Note mit der schlechtesten Stufe (bei "beide" zaehlt der schwaechere Boon)."""
    reihe = (*STUFEN, STUFE_REST)
    return max(noten, key=lambda n: reihe.index(n["stufe"]), default=None)


def gruppen_noten(
    abdeckung: dict, geber: dict, cfg: dict, bewerten: bool = True, boss_id: int | None = None
) -> dict:
    """Boon-Noten einer Untergruppe aus der empfangenen Abdeckung, je Boon nur mit eigenem Geber."""
    return {
        b: note("boons", abdeckung[b], cfg, boon=b, boss_id=boss_id)
        if bewerten and geber.get(b) and abdeckung.get(b) is not None
        else None
        for b in BOONS
    }


def personen_noten(
    spieler: dict,
    gruppe: dict | None,
    episoden: list[dict],
    katalog_boss: dict | None,
    cfg: dict,
    bewerten: bool = True,
    wipe_ab_ms: int | None = None,
    *,
    dauer_ms: int,
) -> dict:
    """Noten eines Spielers: `boons`, `ueberleben`, `mechaniken` (je Note oder None). `bewerten`
    False (Golem allein) heisst: keine Noten.
    """
    if not bewerten:
        return {"boons": None, "ueberleben": None, "mechaniken": None}
    mechaniken = spieler["mechaniken"]
    return {
        "boons": _boon_note(spieler, gruppe),
        "ueberleben": _ueberleben(
            spieler["nr"], episoden, mechaniken, katalog_boss, cfg, wipe_ab_ms or dauer_ms
        ),
        "mechaniken": _mechaniken(
            spieler["nr"], mechaniken, episoden, katalog_boss, cfg, wipe_ab_ms
        ),
    }


def wipe_ab(erfolg: bool, episoden: list[dict]) -> int | None:
    """Beginn des verlorenen Rests eines Wipes: Zeit der ersten Folgetod-Episode; bei Kill None."""
    if erfolg:
        return None
    return min((e["zeit_ms"] for e in episoden if e["folgetod"]), default=None)


def _boon_note(spieler: dict, gruppe: dict | None) -> dict | None:
    """Abdeckung der eigenen Gruppe in den Boons, die der Spieler gibt (nur Boon-Geber)."""
    if spieler["massstab"] not in MASSSTAB_MIT_BOONS or not spieler["boons"] or gruppe is None:
        return None
    gegeben = gegebene_boons(spieler["boons"])
    return _schlechteste([n for b in gegeben if (n := gruppe["noten"][b]) is not None])


def ausfaelle(
    nr: int, episoden: list[dict], mechaniken: list[dict], katalog_boss: dict | None, cfg: dict
) -> dict[str, list[dict]]:
    """Eigene Downs und Tode, wie die Ueberleben-Note sie sieht. `gruppe_downs` und `gruppe_tode`
    stammen von Gruppen-Fails und zaehlen nicht; ein Down, der im Tod endet, gehoert zum Tod.
    Folgetod und Aufgabe fehlen.
    """
    fenster = cfg["noten"]["ueberleben"]["gruppen_fail_fenster_ms"]
    eigene = [e for e in episoden if e["nr"] == nr and e["zaehlt"]]
    tode_bei = {e["zeit_ms"] for e in eigene if e["art"] == tode.TOD}
    fails = _gruppen_fail_zeiten(mechaniken, katalog_boss)
    listen: dict[str, list[dict]] = {"downs": [], "tode": [], "gruppe_downs": [], "gruppe_tode": []}
    for e in eigene:
        if e["art"] == tode.DOWN and e["ausgang"] == "tot" and e["ende_ms"] in tode_bei:
            continue
        art = "tode" if e["art"] == tode.TOD else "downs"
        fremd = any(abs(e["zeit_ms"] - t) <= fenster for t in fails)
        listen[f"gruppe_{art}" if fremd else art].append(e)
    return listen


def _ueberleben(
    nr: int,
    episoden: list[dict],
    mechaniken: list[dict],
    katalog_boss: dict | None,
    cfg: dict,
    bezug_ms: int,
) -> dict:
    """Ueberleben: Down 1, Tod 3, lange tot mehr (`ausfaelle`).

    `bezug_ms` ist die gewertete Kampfzeit (Wipe-Beginn, sonst Kampfende): wer ab
    `lange_tot.ab_anteil` davon tot war, bekommt `lange_tot.punkte` dazu.
    """
    regel = cfg["noten"]["ueberleben"]
    gewertet = ausfaelle(nr, episoden, mechaniken, katalog_boss, cfg)
    summe = regel["punkte"]["down"] * len(gewertet["downs"])
    for e in gewertet["tode"]:
        summe += regel["punkte"]["tod"]
        if _tot_anteil(e, bezug_ms) >= regel["lange_tot"]["ab_anteil"]:
            summe += regel["lange_tot"]["punkte"]
    return note("ueberleben", summe, cfg)


def _tot_anteil(tod: dict, bezug_ms: int) -> float:
    """Anteil der gewerteten Kampfzeit, den der Spieler nach diesem Tod tot war."""
    ende = bezug_ms if tod["ende_ms"] is None else min(tod["ende_ms"], bezug_ms)
    return max(0, ende - tod["zeit_ms"]) / max(bezug_ms, 1)


def _gruppen_fail_zeiten(mechaniken: list[dict], katalog_boss: dict | None) -> list[int]:
    """Zeiten eigener Treffer von Mechaniken mit `gruppen_fail` (EI stempelt sie auf den Tod)."""
    eintraege = {m["ei_name"]: m for m in (katalog_boss or {}).get("mechaniken") or []}
    return [
        t
        for m in mechaniken
        if katalog.gruppen_fail(eintraege.get(m.get("ei_name")))
        for t in m.get("zeiten_ms") or []
    ]


def vor_und_nach_wipe(mechanik: dict, cfg: dict, wipe_ab_ms: int | None) -> tuple[int, int]:
    """Episoden einer Mechanik vor und ab dem geschaetzten Wipe-Beginn. Ab `wipe_ab_ms` ist der
    Versuch verloren; solange `nach_wipe_zaehlt` aus ist, zaehlen diese Episoden fuer niemanden.
    """
    anzahl = mechanik.get("episoden") or 0
    zeiten = mechanik.get("zeiten_ms")
    if cfg["noten"]["mechaniken"]["nach_wipe_zaehlt"] or wipe_ab_ms is None or not zeiten:
        return anzahl, 0
    nach = sum(1 for t in zeiten if t >= wipe_ab_ms)
    return max(anzahl - nach, 0), nach


def _ist_fehler(m: dict, eintraege: dict, gruppenthema: bool) -> bool:
    """Fehler-Mechanik der gewuenschten Sorte (persoenlich oder Gruppenthema), kein Gruppen-Fail.

    Ohne Namen ist es kein Fehler (unvollstaendige Berichte auf der Raid-Abend-Seite).
    """
    return (
        m.get("art") == "fehler"
        and bool(m.get("ei_name"))
        and bool(m.get("gruppenthema")) == gruppenthema
        and not katalog.gruppen_fail(eintraege.get(m["ei_name"]))
    )


def zaehlende_fehler(
    nr: int,
    mechaniken: list[dict],
    episoden: list[dict],
    katalog_boss: dict | None,
    cfg: dict,
    wipe_ab_ms: int | None,
) -> list[tuple[dict, int, float]]:
    """Persoenliche Fehler eines Spielers, die zaehlen: (Mechanik, Episoden, Punkte der Note).
    Gruppenthemen, Gruppen-Fails und Episoden nach Wipe-Beginn zaehlen nicht; ohne Katalog gibt
    es keine Fehler.
    """
    if not katalog_boss:
        return []
    eintraege = {m["ei_name"]: m for m in katalog_boss.get("mechaniken") or []}
    punkte = punkte_je_mechanik(nr, mechaniken, episoden, katalog_boss, cfg, wipe_ab_ms)
    ergebnis = []
    for m in mechaniken:
        if not _ist_fehler(m, eintraege, gruppenthema=False):
            continue
        anzahl, _ = vor_und_nach_wipe(m, cfg, wipe_ab_ms)
        if anzahl:
            ergebnis.append((m, anzahl, punkte.get(m["ei_name"], 0.0)))
    return ergebnis


def punkte_je_mechanik(
    nr: int | None,
    mechaniken: list[dict],
    episoden: list[dict],
    katalog_boss: dict | None,
    cfg: dict,
    wipe_ab_ms: int | None,
    gruppenthema: bool = False,
) -> dict[str, float]:
    """Punkte je Mechanik: jeder Treffer nach seiner Folge. Schwer ist ein Treffer mit eigenem Down
    oder Tod kurz danach (je frueherem schweren Mal teurer), leicht sind die ersten `leicht.frei`
    frei. Gruppen-Fails zaehlen nie.
    """
    if not katalog_boss:
        return {}
    eintraege = {m["ei_name"]: m for m in katalog_boss.get("mechaniken") or []}
    regel = cfg["noten"]["mechaniken"]
    alle_zaehlen = regel["nach_wipe_zaehlt"] or wipe_ab_ms is None
    treffer = sorted(
        (t, m["ei_name"])
        for m in mechaniken
        if _ist_fehler(m, eintraege, gruppenthema)
        for t in m.get("zeiten_ms") or []
        if alle_zaehlen or t < wipe_ab_ms
    )
    eigene = _ohne_gruppen_ausfaelle(nr, episoden, mechaniken, katalog_boss, cfg)
    folgen = _folgen([t for t, _ in treffer], nr, eigene, regel["folge"]["fenster_ms"])
    punkte: dict[str, float] = {}
    leichte = 0
    je_name: Counter = Counter()
    schwere: Counter = Counter()
    for i, (_, name) in enumerate(treffer):
        je_name[name] += 1
        if i in folgen:
            p = regel["folge"][folgen[i]] + regel["folge"]["je_frueheres_mal"] * schwere[name]
            schwere[name] += 1
        elif (eintraege.get(name) or {}).get("folge") == "gruppe":
            p = regel["folge"]["gruppe"]
        else:
            leichte += 1
            oft = je_name[name] >= regel["leicht"]["dieselbe_ab"]
            frei = leichte <= regel["leicht"]["frei"]
            p = 0 if frei else regel["leicht"]["dieselbe_punkte" if oft else "punkte"]
        punkte[name] = punkte.get(name, 0) + p
    return punkte


def _mechaniken(
    nr: int,
    mechaniken: list[dict],
    episoden: list[dict],
    katalog_boss: dict | None,
    cfg: dict,
    wipe_ab_ms: int | None,
) -> dict | None:
    """Mechanik-Note: Summe der Punkte aus `zaehlende_fehler`, sonst None."""
    if not katalog_boss:
        return None
    gezaehlt = zaehlende_fehler(nr, mechaniken, episoden, katalog_boss, cfg, wipe_ab_ms)
    vorlaeufig = katalog.stand(katalog_boss) != "geprueft" or any(
        m["vorlaeufig"] for m, _, _ in gezaehlt
    )
    return note("mechaniken", sum(p for _, _, p in gezaehlt), cfg, vorlaeufig=vorlaeufig)


def _ohne_gruppen_ausfaelle(
    nr: int | None, episoden: list[dict], mechaniken: list[dict], katalog_boss: dict, cfg: dict
) -> list[dict]:
    """Episoden ohne die Ausfaelle des Spielers durch Gruppen-Fails: sie waren nicht seine Schuld
    und sollen keinen eigenen Treffer davor zur schweren Folge machen.
    """
    if nr is None:
        return episoden
    fremd = ausfaelle(nr, episoden, mechaniken, katalog_boss, cfg)
    tode_fremd = {e["zeit_ms"] for e in fremd["gruppe_tode"]}
    raus = {id(e) for e in fremd["gruppe_downs"] + fremd["gruppe_tode"]}
    return [
        e
        for e in episoden
        if id(e) not in raus
        and not (
            e["nr"] == nr
            and e["art"] == tode.DOWN
            and e["ausgang"] == "tot"
            and e["ende_ms"] in tode_fremd
        )
    ]


def _folgen(
    zeiten: list[int], nr: int | None, episoden: list[dict], fenster_ms: int
) -> dict[int, str]:
    """Treffer (Index in `zeiten`) mit eigener Folge: "down" oder "tod". Jeder Ausfall gehoert zum
    letzten Treffer 0 bis `fenster_ms` davor, nie zu einem spaeteren; bei mehreren Ausfaellen am
    selben Treffer gilt der schwerste.
    """
    folgen: dict[int, str] = {}
    for e in episoden:
        if e["nr"] != nr or e["folgetod"] or not tode.beginnt_ausfall(e, episoden):
            continue
        davor = [i for i, t in enumerate(zeiten) if 0 <= e["zeit_ms"] - t <= fenster_ms]
        if not davor:
            continue
        i = max(davor, key=lambda j: zeiten[j])
        art = "tod" if _endet_im_tod(e, episoden) else "down"
        if folgen.get(i) != "tod":
            folgen[i] = art
    return folgen


def _endet_im_tod(e: dict, episoden: list[dict]) -> bool:
    """Tod, oder Down, der in einen Tod uebergeht, der selbst kein Folgetod ist."""
    if e["art"] == tode.TOD:
        return True
    return e["ausgang"] == "tot" and any(
        x["art"] == tode.TOD
        and x["nr"] == e["nr"]
        and x["zeit_ms"] == e["ende_ms"]
        and not x["folgetod"]
        for x in episoden
    )


def main(argv: list[str] | None = None) -> int:
    """Kommandozeile: Note fuer einen Bereich und Wert."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) < 2 or argv[0] not in EINHEIT:
        print(
            "Aufruf: python -m raidkompass.noten schaden|boons|ueberleben|mechaniken <wert> [boon]"
        )
        return 2
    boon = argv[2] if len(argv) > 2 else None
    print(json.dumps(note(argv[0], float(argv[1]), konfig_datei("bewertung.json"), boon=boon)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

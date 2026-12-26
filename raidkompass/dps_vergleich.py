"""Schaden gegen Wingman-Mitte und -Bestwert der Spec. "ok" nur, wenn Boss, Modus, Rolle und
Massstab passen, der DPS wie bei Wingman gerechnet ist und die Wingman-Mitte der Spec nicht
gemischt ist; sonst `kein_vergleich` mit Grund. Das Netz blockiert nie (`laedt`,
`nicht_erreichbar`, `aus`). Verglichen wird mit dem staerkeren Block der Spec, nicht mit dem
eigenen Build.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping

from raidkompass import noten, rotation
from raidkompass.bericht import ist_schadensrolle, ziel_namen
from raidkompass.konfig import konfig_datei
from raidkompass.mechaniken import spieler_liste
from raidkompass.wingman import Wingman

ARTEN = ("power", "condi")


def _leer() -> dict:
    return {
        "status": "kein_vergleich",
        "grund": None,
        "spez": None,
        "art": None,
        "bezug_block": None,
        "bezug_anders": False,
        "era": None,
        "stand": None,
        "ich": None,
        "median": None,
        "bestwert": None,
        "note": None,
        "ich_gesamt": None,
        "grob": False,
        "zu_lange_tot": False,
        "grenzen_dps": None,
        "naechste": None,
        "top_grund": None,
        "gruende": [],
        "top": None,
        "eigene_waffen": [],
        "snowcrows": False,
    }


def snowcrows_adresse(spez: str | None, art: str | None) -> str:
    """Snow-Crows-Seite fuer Spec und Art, sonst die Uebersicht; nur Adressen aus der Konfig."""
    sc = konfig_datei("snowcrows.json")
    return (sc["builds"].get(spez) or {}).get(art) or sc["rueckfall"]


def _hat_snowcrows(spez: str | None, art: str | None) -> bool:
    return art in (konfig_datei("snowcrows.json")["builds"].get(spez) or {})


def gemischt(mitten: Mapping[str, float], spez: str, anteil: float) -> bool:
    """Ist die Wingman-Mitte der Spec gemischt (viele Supporter, Heiler oder Kiter)? Ja, wenn sie
    unter `anteil` mal der Mitte aller Specs liegt oder diese fehlt; der Bestwert taugt nicht,
    weil er bei manchen Bossen ein Ausreisser ist.
    """
    alle, eigene = mitten.get("*"), mitten.get(spez)
    return not alle or not eigene or eigene < anteil * alle


def bezug(bloecke: Mapping, spez: str, art: str, anteil: float) -> dict:
    """Vergleichsgruppe der Spec: der Wingman-Block mit ihrem hoeheren Bestwert, Mitte aus ihm; auf
    einem Power-Boss ist der Condi-Block oft duenn. `grund`: `spec` (fehlt bei Wingman), `median`
    (gemischt), sonst None.
    """
    tops = {a: ((bloecke.get(a) or {}).get("top") or {}).get(spez) or 0 for a in ARTEN}
    block = max(ARTEN, key=lambda a: (tops[a], a == art))
    mitten = (bloecke.get(block) or {}).get("median") or {}
    erg = {"block": block, "median": mitten.get(spez), "bestwert": tops[block], "grund": None}
    if not erg["median"] or not erg["bestwert"]:
        return {**erg, "grund": "spec"}
    if gemischt(mitten, spez, anteil):
        return {**erg, "grund": "median"}
    return erg


def eigener_spieler(d: dict, ich: dict) -> dict | None:
    """Der Spieler des Berichts im eigenen EI-JSON: Nummer `nr`, zur Sicherheit Konto und Spec."""
    liste = spieler_liste(d)
    nr = ich.get("nr")
    if not isinstance(nr, int) or not 0 <= nr < len(liste):
        return None
    p = liste[nr]
    passt = p.get("account") == ich.get("konto") and p.get("profession") == ich.get("spez")
    return p if passt else None


def vergleich(
    kampf: Mapping,
    bericht: dict,
    d_eigen: dict,
    mit_top: bool,
    *,
    wingman: Wingman,
) -> dict:
    """DPS-Vergleich fuer mich in einem Kampf; `mit_top` ist das Opt-in fuer Top-Log und Gruende."""
    erg = _leer()
    ich = next((s for s in bericht.get("spieler") or [] if s.get("ich")), None)
    if ich is None:
        return {**erg, "grund": "rolle"}
    eigener = eigener_spieler(d_eigen, ich)
    spez, art = ich.get("spez"), ich.get("schadensart")
    erg.update(
        spez=spez,
        art=art if art in ARTEN else None,
        eigene_waffen=rotation.waffen(eigener) if eigener else [],
        snowcrows=_hat_snowcrows(spez, art),
    )
    if wingman.basis is None:
        return {**erg, "status": "aus", "grund": None}
    if not ist_schadensrolle(ich) or art not in ARTEN:
        return {**erg, "grund": "rolle"}
    if ich.get("wingman_dps") is None:
        return {**erg, "grund": "boss_ungeprueft"}

    stat = wingman.statistik(
        kampf["boss_id"], kampf["modus"], kampf["start_utc"], kampf.get("gw2_build")
    )
    if stat["status"] != "ok":
        return {**erg, "status": stat["status"], "grund": stat.get("grund")}
    erg.update(era=stat["era"], stand=stat["stand"])
    b = bezug(stat["bloecke"], spez, art, wingman.kfg["median_min_anteil"])
    if b["grund"]:
        return {**erg, "grund": b["grund"]}
    median, bestwert = b["median"], b["bestwert"]
    cfg = konfig_datei("bewertung.json")
    wert = float(ich["wingman_dps"])
    note = noten.schaden(wert, median, bestwert, cfg)
    if note is None:
        return {**erg, "grund": "median"}
    grob = not bericht.get("erfolg") and cfg["noten"]["schaden"]["nur_kill"]
    # Wer lange tot war, hat wenig Schaden: das bewertet schon Ueberleben.
    tot = noten.zu_lange_tot(ich.get("zeit_tot_ms") or 0, bericht.get("dauer_ms") or 0, cfg)
    ohne_note = grob or tot
    grenzen_dps = noten.schaden_grenzen_dps(median, bestwert, cfg)
    erg.update(
        status="ok",
        ich=wert,
        bezug_block=b["block"],
        bezug_anders=b["block"] != art,
        ich_gesamt=float(ich["boss_dps"]),
        median=median,
        bestwert=bestwert,
        note=None if ohne_note else note,
        grob=grob,
        zu_lange_tot=tot,
        grenzen_dps=grenzen_dps,
        naechste=None if ohne_note else noten.naechste_stufe(wert, grenzen_dps),
    )
    if not mit_top:
        return erg
    return _mit_top(erg, stat, ich, bericht, d_eigen, eigener, wingman)


def _mit_top(
    erg: dict,
    stat: dict,
    ich: dict,
    bericht: dict,
    d_eigen: dict,
    eigener: dict | None,
    wingman: Wingman,
) -> dict:
    """Ergaenzt Top-Spieler und Gruende; laedt das Top-Log noch, heisst der ganze Vergleich so."""
    spez = erg["spez"]
    link, name = stat["top_links"].get(spez), stat["top_namen"].get(spez)
    if not link or not name:
        return {**erg, "grund": "top_unklar", "top_grund": "kein_link"}
    if stat["gesamt_top"].get(spez) != erg["bestwert"]:
        # Wingman nennt Link und Namen zu einem eigenen Gesamt-Bestwert (statistik_lesen), der nicht
        # immer dem Bestwert eines Blocks gleicht (Samarog, Antiquary: 23.329 gegen 24.412).
        return {**erg, "grund": "top_unklar", "top_grund": "anderer_block"}
    top = wingman.top_auszug(link, name, spez)
    if top["status"] == "top_unklar":
        return {**erg, "grund": "top_unklar", "top_grund": "nicht_eindeutig"}
    if top["status"] == "laedt":
        return {**erg, "status": "laedt", "note": None, "grob": False, "naechste": None}
    if top["status"] != "ok":
        # Top-Log fehlt bei Wingman oder ist nicht erreichbar: der Vergleich steht trotzdem.
        grund = "top_fehlt" if top["status"] == "top_fehlt" else "nicht_erreichbar"
        return {**erg, "top_grund": grund}
    auszug = top["auszug"]
    top_spieler = auszug["log"]["players"][0]
    # Manche Top-Logs nennen Symbole als Wiki-Pfade; die Skill-ID im eigenen Log hat meist eins.
    top_rot = rotation.symbole_ergaenzen(
        rotation.zeitleiste(auszug["log"], top_spieler), d_eigen.get("skillMap") or {}
    )
    erg["top_grund"] = "ok"
    erg["top"] = {
        "waffen": rotation.waffen(top_spieler),
        "skills": _haeufigste_skills(top_rot, wingman.kfg["top_skills_max"]),
        "rotation": top_rot,
        "phasen_dps": auszug["phasen_dps"],
    }
    eigene_rot = rotation.zeitleiste(d_eigen, eigener) if eigener else None
    erg["gruende"] = gruende(ich, bericht, d_eigen, eigener, eigene_rot, auszug, top_rot)
    return erg


def _haeufigste_skills(rot: dict, anzahl: int) -> list[dict]:
    """Die meistbenutzten Skills ohne Autoangriffe und Sonderaktionen (negative IDs)."""
    zaehler = Counter(c["id"] for c in rot["casts"] if not c["auto"] and c["id"] > 0)
    return [
        {"id": skill, "name": rot["skills"][str(skill)]["name"]}
        for skill, _ in zaehler.most_common(anzahl)
    ]


def phasen(d_eigen: dict, eigener: dict, top_phasen_dps: Mapping | None) -> list[dict]:
    """Schaden je Phase auf die Phasenziele: meiner und, wenn sein Log da ist, der des Besten. Ohne
    die erste Phase und ohne Breakbar-Phasen (kurze CC-Fenster). Alter Cache ohne Phasen: leere
    Liste.
    """
    meine = _eigene_phasen_dps(d_eigen, eigener)
    seine = top_phasen_dps or {}
    ergebnis, gesehen = [], set()
    for p in (d_eigen.get("phases") or [])[1:]:
        name = p.get("name")
        if not name or name in gesehen or name not in meine or p.get("breakbarPhase") is True:
            continue
        gesehen.add(name)
        dauer = max(int(p.get("end") or 0) - int(p.get("start") or 0), 0)
        ergebnis.append(
            {
                "name": name,
                "ich": meine[name],
                "bester": seine.get(name),
                "dauer_ms": dauer,
                "ziele": ziel_namen(d_eigen, p),
            }
        )
    return ergebnis


def _eigene_phasen_dps(d: dict, spieler: dict) -> dict[str, float]:
    """Schaden je Sekunde je Phase auf die Phasenziele (EI-JSON `dpsTargets`)."""
    ergebnis = {}
    ziele = spieler.get("dpsTargets") or []
    for i, phase in enumerate(d.get("phases") or []):
        dps = 0
        for t in phase.get("targets") or []:
            if isinstance(t, int) and t < len(ziele) and i < len(ziele[t] or []):
                dps += (ziele[t][i] or {}).get("dps", 0)
        if phase.get("name"):
            ergebnis.setdefault(phase["name"], dps)
    return ergebnis


def gruende(
    ich: dict,
    bericht: dict,
    d_eigen: dict,
    eigener: dict | None,
    eigene_rot: dict | None,
    auszug: dict,
    top_rot: dict,
) -> list[dict]:
    """Beobachtungen gegen den Top-Spieler; nur deutliche Abstaende (Schwellen in der Konfig)."""
    g = konfig_datei("wingman.json")["gruende"]
    ergebnis = []
    if eigene_rot is not None and auszug["dauer_ms"] > 0:
        meine, seine = rotation.abbrueche(eigene_rot), rotation.abbrueche(top_rot)
        # Gleiche Zeitbasis: seine Abbrueche auf die Dauer meines Kampfes umgerechnet.
        erwartet = round(seine * bericht.get("dauer_ms", 0) / auszug["dauer_ms"])
        if (
            meine >= erwartet + g["abbrueche_mehr_min"]
            and meine >= erwartet * g["abbrueche_faktor"]
        ):
            ergebnis.append(_grund("abbrueche", meine, erwartet, "anzahl"))
    for art_grund, feld in (("zeit_tot", "zeit_tot_ms"), ("zeit_down", "zeit_down_ms")):
        wert = ich.get(feld) or 0
        if wert >= g["zeit_min_ms"]:
            ergebnis.append(_grund(art_grund, wert, None, "ms"))
    if eigener is not None:
        ergebnis += _phasen_gruende(d_eigen, eigener, auszug, g)
    return ergebnis


def _phasen_gruende(d_eigen: dict, eigener: dict, auszug: dict, g: dict) -> list[dict]:
    """Phasen, in denen ich deutlich unter dem Top-Spieler lag (ohne ganzen Kampf und Breakbar)."""
    breakbar = {p["name"] for p in auszug["log"]["phases"] if p.get("breakbarPhase")}
    breakbar |= {p.get("name") for p in d_eigen.get("phases") or [] if p.get("breakbarPhase")}
    ganz = {p["name"] for p in auszug["log"]["phases"][:1]}
    meine = _eigene_phasen_dps(d_eigen, eigener)
    kandidaten = []
    for name, seine in auszug["phasen_dps"].items():
        if name in breakbar or name in ganz or name not in meine or seine <= 0:
            continue
        anteil = meine[name] / seine
        if anteil < g["phase_anteil_max"]:
            kandidaten.append((anteil, name, meine[name], seine))
    kandidaten.sort()
    return [_grund("phase", m, s, "dps", n) for _, n, m, s in kandidaten[: g["phasen_max"]]]


def _grund(art: str, wert, vergleich, einheit: str, phase: str | None = None) -> dict:
    return {"art": art, "wert": wert, "vergleich": vergleich, "einheit": einheit, "phase": phase}

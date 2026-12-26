"""Was vom Entwurf des Leads zur Gruppe geht. Reine Funktionen: sie vergleichen den Entwurf mit der
gesendeten Fassung des Abends. Je Eintrag sagt die Lage `neu`, `geaendert`, `gesendet` oder
`entfernt` (von Gildenleitung oder Betreiber); ein entfernter Eintrag geht erst nach einer
Aenderung wieder hinaus.
"""

from __future__ import annotations

from raidkompass import lead_plan, lead_plan_meldung
from raidkompass.abend_zuordnung import epoche
from raidkompass.lead_plan import ARTEN


def voll(plan: dict | None) -> dict | None:
    """Plan in voller Form (defensiv geprueft), None bleibt None."""
    return None if plan is None else lead_plan.pruefen(plan, streng=False)[0]


def gleich(a: dict | None, b: dict | None) -> bool:
    """Ob zwei Plaene inhaltlich gleich sind (beide normalisiert; None und leer zaehlen gleich)."""
    leer = lead_plan.leer()
    return lead_plan.kompakt(voll(a) or leer) == lead_plan.kompakt(voll(b) or leer)


def unterschied(entwurf: dict, gesendet: dict | None) -> dict[str, list[str]]:
    """Was der Entwurf gegenueber der gesendeten Fassung aendert, je Eintrag-id: `neu`, `geaendert`,
    `entfernt`. Die Schluessel tragen die Art davor ("notiz:n1").
    """
    alt = voll(gesendet) or lead_plan.leer()
    jetzt_plan = voll(entwurf)
    ergebnis: dict[str, list[str]] = {"neu": [], "geaendert": [], "entfernt": []}
    for art, liste in ARTEN:
        vorher = {e["id"]: e for e in alt[liste]}
        jetzt = {e["id"]: e for e in jetzt_plan[liste]}
        for kennung, eintrag in jetzt.items():
            if kennung not in vorher:
                ergebnis["neu"].append(f"{art}:{kennung}")
            elif eintrag != vorher[kennung]:
                ergebnis["geaendert"].append(f"{art}:{kennung}")
        ergebnis["entfernt"] += [f"{art}:{k}" for k in vorher if k not in jetzt]
    return ergebnis


def ohne_platz(plan: dict, anker: dict[str, set[str]]) -> list[dict]:
    """Notizen, deren Anker es im Guide nicht (mehr) gibt; `anker` je Art die vorhandenen ids."""
    return [n for n in plan["notizen"] if n["anker"]["id"] not in anker.get(n["anker"]["art"], ())]


def zaehlen(datei: dict) -> dict:
    """Bosse, Marker, Notizen und Zeichnungen einer (geprueften) Plan-Datei, fuer die Rueckfrage
    beim Import und beim Uebernehmen."""
    plaene = [p for modi in datei["bosse"].values() for p in modi.values()]
    return {"bosse": len(datei["bosse"])} | {
        liste: sum(len(p.get(liste, [])) for p in plaene) for _, liste in ARTEN
    }


def moderiert(entwurf: dict, entfernt: list[dict], slug: str, modus: str) -> dict[str, dict]:
    """Eintraege des Entwurfs, die Gildenleitung oder Betreiber entfernt haben und die noch
    dieselben sind (gleicher Fingerabdruck: Text, bei Zeichnungen Art und Punkte): {"notiz:n1":
    {grund, von}}. Sie gehen nicht wieder hinaus.
    """
    abdruecke = {
        f"{art}:{e['id']}": lead_plan_meldung.fingerabdruck(art, e)
        for art, e in lead_plan.eintraege(entwurf)
        if art == "zeichnung" or e["text"]
    }
    ergebnis = {}
    for e in entfernt:
        schluessel = f"{e['art']}:{e['eintrag_id']}"
        if (
            e["slug"] == slug
            and e["modus"] == modus
            and abdruecke.get(schluessel) == e["text_hash"]
        ):
            ergebnis[schluessel] = {"grund": e["grund"], "von": e["von"]}
    return ergebnis


def sendbar(entwurf: dict, gesperrt: dict[str, dict]) -> dict:
    """Die Fassung, die hinausgeht: ohne entfernte Notizen und Zeichnungen, entfernte
    Beschriftungen leer."""
    return {
        **entwurf,
        "notizen": [n for n in entwurf["notizen"] if f"notiz:{n['id']}" not in gesperrt],
        "marker": [
            {**m, "text": ""} if f"marker:{m['id']}" in gesperrt else m for m in entwurf["marker"]
        ],
        "zeichnungen": [
            z for z in entwurf["zeichnungen"] if f"zeichnung:{z['id']}" not in gesperrt
        ],
    }


def sofort_fassung(raus: dict, gesendet: dict | None) -> dict:
    """Was "Gruppe schaut mit" ohne Knopf sendet: Zeichnungen und Marker, Marker aber mit dem schon
    gesendeten Text. So geht nie ein Text hinaus, der nicht mit dem Knopf gesendet wurde.
    """
    alt = voll(gesendet) or lead_plan.leer()
    texte = {m["id"]: m["text"] for m in alt["marker"]}
    return {
        **raus,
        "marker": [{**m, "text": texte.get(m["id"], "")} for m in raus["marker"]],
        "notizen": alt["notizen"],
    }


def senden_lage(entwurf: dict, kopie: dict | None, slug: str, modus: str) -> dict:
    """Stand je Eintrag und was beim Senden hinausginge, fuer einen Boss und Modus: `stand`, `alt`,
    `entfernt_grund`, `unterschied`, `zahl`, `raus` und `gesendet`.
    """
    gesendet = voll((kopie or {}).get("plaene", {}).get(slug, {}).get(modus))
    gesperrt = moderiert(entwurf, (kopie or {}).get("entfernt", []), slug, modus)
    raus = sendbar(entwurf, gesperrt)
    unterschied_ = unterschied(raus, gesendet)
    stand = {f"{art}:{e['id']}": "gesendet" for art, e in lead_plan.eintraege(entwurf)}
    for schluessel in unterschied_["neu"]:
        stand[schluessel] = "neu"
    for schluessel in unterschied_["geaendert"]:
        stand[schluessel] = "geaendert"
    for schluessel in gesperrt:
        stand[schluessel] = "entfernt"
    vorher = {n["id"]: n["text"] for n in (gesendet or lead_plan.leer())["notizen"]}
    alt = {
        s: vorher[s.split(":", 1)[1]]
        for s in unterschied_["geaendert"]
        if s.startswith("notiz:") and s.split(":", 1)[1] in vorher
    }
    zahl = sum(len(v) for v in unterschied_.values())
    return {
        "stand": stand,
        "alt": alt,
        "entfernt_grund": gesperrt,
        "unterschied": {k: len(v) for k, v in unterschied_.items()},
        "zahl": zahl if kopie is not None else 0,
        "raus": raus,
        "gesendet": gesendet,
    }


def offene(datei: dict, kopie: dict | None) -> list[tuple[str, str, dict]]:
    """(slug, modus, Lage) fuer jeden Boss und Modus mit ungesendeten Aenderungen. Bosse, die nur
    noch auf dem Server stehen, zaehlen mit, weil Senden sie dort loescht.
    """
    paare = {(s, m) for s, modi in datei["bosse"].items() for m in modi}
    paare |= {(s, m) for s, modi in (kopie or {}).get("plaene", {}).items() for m in modi}
    ergebnis = []
    for slug, modus in sorted(paare):
        entwurf = datei["bosse"].get(slug, {}).get(modus) or lead_plan.leer()
        lage = senden_lage(entwurf, kopie or {"plaene": {}, "entfernt": []}, slug, modus)
        if lage["zahl"]:
            ergebnis.append((slug, modus, lage))
    return ergebnis


def ungesendet_zahlen(liste: list[tuple[str, str, dict]], namen: dict[str, str]) -> dict:
    """Summen ueber `offene`: {neu, geaendert, entfernt, zahl, bosse} mit Namen je Boss."""
    summe = {"neu": 0, "geaendert": 0, "entfernt": 0}
    je_boss: dict[str, dict] = {}
    for slug, _, lage in liste:
        eintrag = je_boss.setdefault(
            slug, {"name": namen.get(slug, slug), **dict.fromkeys(summe, 0)}
        )
        for k in summe:
            summe[k] += lage["unterschied"][k]
            eintrag[k] += lage["unterschied"][k]
    return {**summe, "zahl": sum(summe.values()), "bosse": list(je_boss.values())}


def texte_zahl(datei: dict) -> int:
    """Notizen und beschriftete Marker im ganzen Entwurf (fuer den Satz vor dem Senden)."""
    return sum(
        len(p["notizen"]) + sum(1 for m in p["marker"] if m["text"])
        for modi in datei["bosse"].values()
        for p in modi.values()
    )


def senden_pause(mitglied: dict, jetzt: float) -> dict | None:
    """Pause des Rechts "Notizen an Gruppe senden" in der aktiven Gilde: {bis} oder None (bis zur
    Freigabe). Eine abgelaufene oder unlesbare Frist zaehlt nicht.
    """
    gilde = next((g for g in mitglied.get("gilden") or [] if g["id"] == mitglied["gilde"]), {})
    pause = gilde.get("pausen", {}).get("notizen_senden")
    if pause is None:
        return None
    bis = pause.get("bis")
    ende = epoche(bis) if isinstance(bis, str) else None
    if bis is not None and (ende is None or ende <= jetzt):
        return None
    return {"bis": bis}


# Gruende, warum die aktive Gilde einen Plan-Weg sperrt; dieselben Codes nennt der Server.
GILDE_SPERREN = ("vereinbarung_fehlt", "vereinbarung_s3")


def gilde_sperre(mitglied: dict, art: str) -> str | None:
    """Warum die aktive Gilde einen Plan-Weg sperrt, oder None. `vereinbarung_fehlt`: Gilde unter
    der Mindestfassung (alle Wege); `vereinbarung_s3`: Zeichnen und Uebernehmen erst ab Fassung
    5. Ohne Gildenwahl entscheidet der Server.
    """
    gilde = next(
        (g for g in mitglied.get("gilden") or [] if g["id"] == mitglied.get("gilde")), None
    )
    if gilde is None:
        return None
    if gilde.get("vereinbarung_fehlt") is True:
        return "vereinbarung_fehlt"
    if art != "senden" and gilde.get("s3") is not True:
        return "vereinbarung_s3"
    return None

"""Wochenplan fuer den Reiter "Mein Charakter": reine Logik ohne Netz, aus GW2-API-Antworten und
`konfig/wochenplan.json`. Ein Teil ohne Daten (Recht fehlt, ArenaNet antwortet nicht) kommt als
None herein und geht als None hinaus; Unbekanntes wird gezaehlt und gezeigt, nie still
weggelassen und nie als 0.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

from raidkompass.konfig import geteilt


def _regeln() -> dict:
    """`wochenplan.json`, geteilt (`konfig.geteilt`), darum nie veraendern."""
    return geteilt("wochenplan.json")


def _bosse() -> dict:
    """Bosse aus `bosse.json`, geteilt."""
    return geteilt("bosse.json")["bosse"]


def _zeitpunkt(jetzt: datetime, uhrzeit: str) -> datetime:
    """`jetzt` mit der Uhrzeit "HH:MM" (UTC), Sekunden auf 0."""
    stunde, minute = (int(x) for x in uhrzeit.split(":"))
    return jetzt.replace(hour=stunde, minute=minute, second=0, microsecond=0)


def reset(jetzt: datetime, regeln: dict | None = None) -> dict:
    """Letzter und naechster Tages- und Wochenreset als Sekunden seit 1970. `jetzt` braucht eine
    Zeitzone; genau im Reset-Moment gilt der Reset als gerade gewesen.
    """
    r = (regeln or _regeln())["reset"]
    jetzt = jetzt.astimezone(UTC)
    tag = _zeitpunkt(jetzt, r["tag_utc"])
    if tag > jetzt:
        tag -= timedelta(days=1)
    woche = _zeitpunkt(jetzt, r["woche_utc"]) - timedelta(
        days=jetzt.isoweekday() - r["woche_wochentag"]
    )
    if woche > jetzt:
        woche -= timedelta(days=7)
    return {
        "tag_letzter": tag.timestamp(),
        "tag_naechster": (tag + timedelta(days=1)).timestamp(),
        "woche_letzter": woche.timestamp(),
        "woche_naechster": (woche + timedelta(days=7)).timestamp(),
    }


def vor_reset(stand: float | None, letzter_reset: float) -> bool:
    """Ob Daten aus dem Zwischenspeicher noch vom Zeitraum vor dem letzten Reset stammen."""
    return stand is not None and stand < letzter_reset


def raids(
    aufbau: list[dict] | None,
    erledigt: list[str] | None,
    regeln: dict | None = None,
    bosse: dict | None = None,
) -> dict | None:
    """Raid-Fluegel mit Bossen und "erledigt" aus `/v2/raids` und `/v2/account/raids`.
    `nicht_zugeordnet` nennt Begegnungen ohne Konfig-Eintrag; fehlt `aufbau`, kommen die Fluegel
    aus der Konfig und `ohne_aufbau` steht.
    """
    if erledigt is None:
        return None
    r = (regeln or _regeln())["raids"]
    bosse = bosse or _bosse()
    ohne_aufbau = aufbau is None
    if ohne_aufbau:
        aufbau = _aufbau_aus_konfig(r["begegnungen"], bosse)
    zuordnung, ohne_kampf = r["begegnungen"], set(r["ohne_kampf"])
    fertig = set(erledigt)
    gesehen: set[str] = set()
    fluegel, unbekannt = [], []
    for raid in aufbau:
        for teil in raid["wings"]:
            zeilen, nummer = [], None
            for ereignis in teil["events"]:
                slug = ereignis["id"]
                gesehen.add(slug)
                if slug in ohne_kampf:
                    continue
                ids = [i for i in zuordnung.get(slug, []) if str(i) in bosse]
                if not ids:
                    unbekannt.append({"id": slug, "erledigt": slug in fertig})
                    continue
                nummer = nummer or bosse[str(ids[0])]["wing"]
                namen = " / ".join(bosse[str(i)]["name_de"] for i in ids)
                zeilen.append({"name": namen, "erledigt": slug in fertig})
            if zeilen:
                fluegel.append(
                    {
                        "nr": nummer,
                        "bosse": zeilen,
                        "erledigt": sum(z["erledigt"] for z in zeilen),
                        "gesamt": len(zeilen),
                    }
                )
    unbekannt += [{"id": s, "erledigt": True} for s in sorted(fertig - gesehen)]
    fluegel.sort(key=lambda f: f["nr"])
    return {
        "fluegel": fluegel,
        "erledigt": sum(f["erledigt"] for f in fluegel),
        "gesamt": sum(f["gesamt"] for f in fluegel),
        "nicht_zugeordnet": unbekannt,
        "ohne_aufbau": ohne_aufbau,
    }


def _aufbau_aus_konfig(zuordnung: dict, bosse: dict) -> list[dict]:
    """Ersatz fuer `/v2/raids`: Fluegel nach `bosse.json`, Reihenfolge wie in der Konfig."""
    fluegel: dict[int, list[dict]] = {}
    for slug, ids in zuordnung.items():
        bekannt = [i for i in ids if str(i) in bosse]
        if bekannt:
            fluegel.setdefault(bosse[str(bekannt[0])]["wing"], []).append({"id": slug})
    return [{"wings": [{"events": e} for _, e in sorted(fluegel.items())]}]


def _fortschritt(daten: dict | None) -> dict | None:
    """Fortschritt eines Vault-Zeitraums (Tag oder Woche)."""
    if daten is None:
        return None
    von = daten["meta_progress_complete"]
    return {
        "fertig": min(daten["meta_progress_current"], von),
        "von": von,
        "ruhm": daten["meta_reward_astral"],
        "abgeholt": daten["meta_reward_claimed"],
    }


def vault(tag: dict | None, woche: dict | None, regeln: dict | None = None) -> dict:
    """Wizard's Vault: Aufgaben des Tages und der Woche und die festen Grenzen aus der Konfig."""
    v = (regeln or _regeln())["vault"]
    return {
        "tag": _fortschritt(tag),
        "woche": _fortschritt(woche),
        "woche_max": v["woche_max"],
        "woche_mit_tagen_max": v["woche_mit_tagen_max"],
        "truhe_aufgaben": v["truhe_aufgaben"],
        "ruhm_obergrenze": v["ruhm_obergrenze"],
        "stand": v["stand"],
    }


def _iso_zeit(text: str | None) -> float | None:
    """ISO-Zeit der API ("2027-04-13T16:00:00Z") als Sekunden seit 1970; unlesbar: None."""
    try:
        zeit = datetime.fromisoformat(text or "")
    except ValueError:
        return None
    return zeit.timestamp() if zeit.tzinfo else None


def angebote(
    oeffentlich: list[dict] | None,
    konto: list[dict] | None,
    items: list[dict] | None,
    saison: dict | None,
    regeln: dict | None = None,
) -> dict | None:
    """Angebote aus der Konfig mit Preis, Name und (mit Recht progression) wie oft noch kaufbar;
    ohne das Recht bleibt `rest` None.
    """
    if oeffentlich is None:
        return None
    gewuenscht = (regeln or _regeln())["vault"]["angebote"]
    preise = {a["id"]: a for a in oeffentlich}
    eigene = {a["id"]: a for a in konto or []}
    namen = {i["id"]: i["name"] for i in items or []}
    liste = []
    for nummer in gewuenscht:
        angebot = preise.get(nummer)
        if angebot is None:
            continue
        eigen = eigene.get(nummer, {})
        gekauft, grenze = eigen.get("purchased"), eigen.get("purchase_limit")
        liste.append(
            {
                "name": namen.get(angebot["item_id"]),
                "anzahl": angebot["item_count"],
                "kosten": angebot["cost"],
                "gekauft": gekauft,
                "grenze": grenze,
                "rest": max(grenze - gekauft, 0) if None not in (gekauft, grenze) else None,
            }
        )
    return {
        "liste": liste,
        "nicht_im_angebot": len(gewuenscht) - len(liste),
        "saison_ende": _iso_zeit((saison or {}).get("end")),
    }


def fraktale(
    heute: list[dict] | None, stufe: int | None, regeln: dict | None = None
) -> dict | None:
    """Tagesfraktale (Kategorie 88): empfohlene Stufen, je Fraktal der hoechste passende Rang.
    `stufe` ist die Fraktalstufe des Kontos (None ohne Recht progression: nichts markiert);
    unpassende Namen stehen in `unbekannt`.
    """
    if heute is None:
        return None
    f = (regeln or _regeln())["fraktale"]
    empfohlen_muster, rang_muster = re.compile(f["empfohlen_muster"]), re.compile(f["rang_muster"])
    empfohlen, raenge, unbekannt = [], {}, []
    for erfolg in heute:
        name = erfolg["name"]
        if (treffer := rang_muster.search(name)) and treffer.group(2) in f["rang_ab_stufe"]:
            ab = f["rang_ab_stufe"][treffer.group(2)]
            raenge.setdefault(treffer.group(1), []).append((int(treffer.group(2)), ab))
        elif treffer := empfohlen_muster.search(name):
            wert = int(treffer.group(1))
            empfohlen.append({"stufe": wert, "passt": None if stufe is None else wert <= stufe})
        else:
            unbekannt.append(name)
    liste = []
    for name, eintraege in sorted(raenge.items()):
        eintraege.sort()
        passend = [n for n, ab in eintraege if stufe is not None and ab <= stufe]
        naechster = next(((n, ab) for n, ab in eintraege if n not in passend), None)
        liste.append(
            {
                "name": name,
                "passt_bis": max(passend) if passend else None,
                "naechster": {"rang": naechster[0], "ab": naechster[1]} if naechster else None,
            }
        )
    return {
        "stufe": stufe,
        "empfohlen": sorted(empfohlen, key=lambda e: e["stufe"]),
        "fraktale": liste,
        "unbekannt": sorted(unbekannt),
    }


def kontostand(brieftasche: list[dict] | None, regeln: dict | None = None) -> dict | None:
    """Kontostaende der Waehrungen aus der Konfig; fehlt eine in der Brieftasche, hast du 0."""
    if brieftasche is None:
        return None
    r = regeln or _regeln()
    werte = {g["id"]: g["value"] for g in brieftasche}
    ids = geteilt("waehrungen.json")["ids"]
    stand = {name: werte.get(ids[name], 0) for name in r["kontostand"]}
    return {**stand, "magnetit_wochenlimit": r["magnetit_wochenlimit"]}


def magnetit_woche(erledigt: list[str] | None, regeln: dict | None = None) -> dict | None:
    """Grob geschaetzte Magnetitscherben dieser Woche: je erledigter Begegnung der Grundwert aus der
    Konfig, daher nur "etwa" (Wiederholungen, Strikes, CM-Zuschlag und Erfolge kennt die API
    nicht). None ohne Raid-Daten.
    """
    if erledigt is None:
        return None
    werte = (regeln or _regeln())["magnetit_je_begegnung"]
    fertig = set(erledigt)
    return {
        "grundwert": sum(werte[slug] for slug in fertig if slug in werte),
        "unbekannt": sum(slug not in werte for slug in fertig),
    }

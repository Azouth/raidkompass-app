"""Melden und Sperren im Lead-Plan. Eine Meldung haelt eine Kopie der gemeldeten Fassung fest;
entfernt wird nur, was ihr noch entspricht, gesperrt immer alles Gemeldete. Sperren vergleichen
Fingerabdruecke: Text bei Notiz und Marker, Form (ohne Farbe) bei Zeichnungen. Laeuft in App und
Server gleich, darum nur Standardbibliothek.
"""

from __future__ import annotations

import hashlib

from raidkompass.lead_plan import ARTEN, id_gueltig, json_lesen, json_text, punkte_pruefen, regeln


def fingerabdruck(art: str, eintrag: dict) -> str:
    """sha256 des Texts (Notiz, Marker) oder der Form (Zeichnung: Art und Punkte, ohne Farbe). Fuer
    Texte gleich `abende.text_hash`; ohne Farbe, sonst liesse sich ein entfernter Strich
    umgefaerbt neu senden.
    """
    if art == "zeichnung":
        text = json_text({"art": eintrag["art"], "punkte": eintrag["punkte"]})
    else:
        text = eintrag["text"]
    return hashlib.sha256(text.encode("utf8")).hexdigest()


def meldeinhalt(plan: dict, art: str, eintrag_id: str) -> str | None:
    """Kopie fuer eine Meldung oder None. Notiz und Marker: der Text. Zeichnung: die nach id
    sortierte JSON-Liste aller Striche der Mechanik (mit Farbe und Variante), damit dieselbe
    Fassung dieselbe Kopie ergibt.
    """
    if art == "zeichnung":
        striche = sorted(
            (z for z in plan.get("zeichnungen", []) if z["anker"]["eintrag"] == eintrag_id),
            key=lambda z: z["id"],
        )
        liste = [
            {
                "id": z["id"],
                "art": z["art"],
                "farbe": z["farbe"],
                "variante": z["anker"]["variante"],
                "punkte": z["punkte"],
            }
            for z in striche
        ]
        return json_text(liste) if liste else None
    liste = dict(ARTEN).get(art)
    if liste is None:
        return None
    for eintrag in plan.get(liste, []):
        if eintrag["id"] == eintrag_id:
            return eintrag["text"] or None
    return None


def aus_plan_nehmen(
    plan: dict, art: str, eintrag_id: str, kopie: str
) -> tuple[dict, list[tuple[str, str, str]], bool]:
    """Nimmt die gemeldete Fassung aus dem Plan; gibt (Plan neu, Sperren, geaendert) zurueck.
    Entfernt wird nur, was der Kopie noch entspricht; gesperrt wird immer alles Gemeldete, damit
    es nicht erneut hinausgeht. Wirft nie.
    """
    neu = {**plan}
    geaendert = meldeinhalt(plan, art, eintrag_id) != kopie
    if art == "zeichnung":
        striche = _kopie_striche(kopie)
        sperren = [(art, z["id"], fingerabdruck(art, z)) for z in striche]
        return striche_entfernen(plan, {s[2] for s in sperren}), sperren, geaendert
    sperren = [(art, eintrag_id, fingerabdruck(art, {"text": kopie}))]
    if art == "notiz":
        neu["notizen"] = [
            n for n in plan["notizen"] if not (n["id"] == eintrag_id and n["text"] == kopie)
        ]
    elif art == "marker":
        neu["marker"] = [
            {**m, "text": ""} if m["id"] == eintrag_id and m["text"] == kopie else m
            for m in plan["marker"]
        ]
    return neu, sperren, geaendert


def striche_entfernen(plan: dict, gesperrt: set[str]) -> dict:
    """Der Plan ohne die Striche, deren Form (`fingerabdruck`) gesperrt ist, gleich in welcher
    Mechanik, Variante oder Farbe; das Original bleibt unveraendert."""
    return {
        **plan,
        "zeichnungen": [
            z for z in plan.get("zeichnungen", []) if fingerabdruck("zeichnung", z) not in gesperrt
        ],
    }


def kennung(kopie: str) -> str:
    """Kennung einer gemeldeten Fassung: sha256 der Kopie (`meldeinhalt`). Die App schickt sie mit
    der Meldung, der Server vergleicht sie mit der jetzigen Fassung.
    """
    return hashlib.sha256(kopie.encode("utf8")).hexdigest()


def kennungen(plan: dict) -> dict[str, str]:
    """`kennung` je meldbarem Eintrag eines Plans: `"notiz:n1"`, `"marker:m1"` (nur mit Text) und
    `"zeichnung:<Mechanik>"`, damit der Meldedialog die gesehene Fassung mitschicken kann."""
    ziele = [
        (art, e["id"]) for art, liste in ARTEN if art != "zeichnung" for e in plan.get(liste, [])
    ]
    ziele += sorted({("zeichnung", z["anker"]["eintrag"]) for z in plan.get("zeichnungen", [])})
    ergebnis = {}
    for art, eintrag_id in ziele:
        kopie = meldeinhalt(plan, art, eintrag_id)
        if kopie is not None:
            ergebnis[f"{art}:{eintrag_id}"] = kennung(kopie)
    return ergebnis


def _kopie_striche(kopie: str) -> list[dict]:
    """Striche einer Meldungskopie mit id und gueltiger Form; Kaputtes faellt weg."""
    try:
        liste = json_lesen(kopie)
    except (ValueError, RecursionError):
        return []
    if not isinstance(liste, list):
        return []
    striche = []
    for roh in liste[: regeln()["zeichnungen_max"]]:
        form = form_pruefen(roh)
        if form is not None and id_gueltig(roh.get("id")):
            striche.append({"id": roh["id"], **form})
    return striche


def form_pruefen(wert: object) -> dict | None:
    """`{art, punkte}` eines Strichs ohne Anker oder None; defensiv, fuer die Vorschau in Meldungen.
    Dazu `farbe` und `variante`, wenn gueltig; weitere Felder fallen weg.
    """
    r = regeln()
    if not isinstance(wert, dict) or wert.get("art") not in r["zeichnung_arten"]:
        return None
    punkte = punkte_pruefen(wert.get("punkte"), wert["art"])
    if punkte is None:
        return None
    form = {"art": wert["art"], "punkte": punkte}
    if wert.get("farbe") in r["farben"]:
        form["farbe"] = wert["farbe"]
    if id_gueltig(wert.get("variante")):
        form["variante"] = wert["variante"]
    return form

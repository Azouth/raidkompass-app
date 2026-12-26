"""Das Wichtigste eines Kampfes fuer mich: drei Kopfsaetze, Noten je Bereich, Hinweise.

Aufruf von Hand: `python -m raidkompass.zusammenfassung <json oder json.gz> [Konto ...]` (ohne
Wingman-Vergleich).

Python liefert nur Text-Schluessel mit Werten, nie fertige Saetze; die Texte stehen in `de.json`.
Folgetode, Aufgaben und Gruppenthemen sind nie persoenliche Fehler. Was nicht sicher ist, bekommt
keinen Tipp.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from collections.abc import Callable, Mapping
from pathlib import Path

from raidkompass import katalog, noten, tode
from raidkompass.bericht import ist_schadensrolle
from raidkompass.konfig import konfig_datei

BEREICHE = ("schaden", "boons", "ueberleben", "mechaniken")
# Bei gleicher Stufe gilt die Reihenfolge von BEREICHE (Schaden zuerst).
STUFEN = (*noten.STUFEN, noten.STUFE_REST)
LOB_AB = "B"


def _satz(schluessel: str, **werte) -> dict:
    return {"schluessel": schluessel, "werte": werte}


def namen(
    katalog_boss: dict | None, wert: Callable[[dict], str] = katalog.anzeigename
) -> dict[str, str]:
    """EI-Kurzname -> Text aller Mechaniken des Bosses und der allgemeinen. `wert` macht aus einem
    Katalog-Eintrag den Text, Vorgabe der Anzeigename.
    """
    eintraege = [
        *(katalog_boss or {}).get("mechaniken", []),
        *(katalog.laden().get("allgemein") or []),
    ]
    ergebnis: dict[str, str] = {}
    for e in eintraege:
        ergebnis.setdefault(e["ei_name"], wert(e))
    return ergebnis


def nur_cm(katalog_boss: dict | None) -> set[str]:
    """EI-Kurznamen der Mechaniken des Bosses, die es nur im Challenge Mode gibt ("nur CM")."""
    return {
        e["ei_name"] for e in (katalog_boss or {}).get("mechaniken", []) if e.get("nur_cm") is True
    }


def _eintrag(katalog_boss: dict | None, ei_name: str | None, cm: bool) -> dict | None:
    return katalog.in_boss(katalog_boss, ei_name, cm) if ei_name else None


def _name(katalog_boss: dict | None, ei_name: str, cm: bool) -> str:
    eintrag = _eintrag(katalog_boss, ei_name, cm)
    return katalog.anzeigename(eintrag) if eintrag else ei_name


def _eigene(bericht: Mapping, nr: int) -> list[dict]:
    return [e for e in bericht.get("episoden") or [] if e["nr"] == nr]


# ---------------------------------------------------------------- Bereiche und Noten


def bereiche(bericht: Mapping, ich: Mapping, vergleich: Mapping) -> list[dict]:
    """Die Bereiche, die zu meiner Rolle passen, je mit Note (oder None) und kurzem Satz: Schaden
    nur fuer die Schadensrolle, Boons nur fuer Boon-Geber (nie bei unklarer Rolle), Ueberleben
    und Mechaniken nur, wenn benotet.
    """
    ergebnis = []
    noten_ich = ich.get("noten") or {}
    if ist_schadensrolle(ich):
        ergebnis.append(
            {"bereich": "schaden", "note": vergleich.get("note"), "satz": _satz_schaden(vergleich)}
        )
    if noten_ich.get("boons") is not None:
        gruppe = _gruppe(bericht, ich)
        ergebnis.append(
            {
                "bereich": "boons",
                "note": noten_ich["boons"],
                "satz": _satz_boons(gruppe, ich),
                "abgabe": dict(ich.get("abgabe") or {}),
                "abdeckung": dict((gruppe or {}).get("abdeckung") or {}),
            }
        )
    if noten_ich.get("ueberleben") is not None:
        ausfaelle = noten.ausfaelle(
            ich["nr"],
            bericht.get("episoden") or [],
            ich.get("mechaniken") or [],
            katalog.boss(int(bericht["boss_id"])),
            konfig_datei("bewertung.json"),
        )
        zahlen = {art: len(liste) for art, liste in ausfaelle.items()}
        satz = (
            _satz("satz.ueberleben", **zahlen)
            if any(zahlen.values())
            else _satz("satz.ueberleben_null")
        )
        ergebnis.append({"bereich": "ueberleben", "note": noten_ich["ueberleben"], "satz": satz})
    if noten_ich.get("mechaniken") is not None:
        fehler = _fehler(bericht, ich)
        anzahl = sum(n for _, n, _ in fehler)
        satz = _satz("satz.mechaniken", n=anzahl) if anzahl else _satz("satz.mechaniken_null")
        ergebnis.append(
            {
                "bereich": "mechaniken",
                "note": noten_ich["mechaniken"],
                "satz": satz,
                "fehler": [{"ei_name": m["ei_name"], "n": n, "punkte": p} for m, n, p in fehler],
            }
        )
    return ergebnis


def _satz_schaden(v: Mapping) -> dict:
    if v.get("status") == "ok" and v.get("bestwert") and v.get("grob"):
        # Wipe: Wingman-Werte stammen aus Kills, deshalb nur die Zahl, keine Note.
        prozent = round(v["ich"] / v["bestwert"] * 100)
        return _satz("satz.schaden_grob", prozent=prozent, spez=v.get("spez") or "")
    if v.get("status") == "ok" and v.get("zu_lange_tot"):
        # Wer lange tot war, hat wenig Schaden; das bewertet Ueberleben.
        return _satz("satz.schaden_zu_lange_tot")
    if v.get("status") == "ok" and v.get("bestwert"):
        prozent = round(v["ich"] / v["bestwert"] * 100)
        # Ueber dem Bestwert (wenige Logs bei Wingman): "149 % vom Besten" klaenge falsch.
        schluessel = "satz.schaden_ueber_best" if v["ich"] > v["bestwert"] else "satz.schaden_ok"
        return _satz(schluessel, prozent=prozent, spez=v.get("spez") or "")
    if v.get("status") in ("laedt", "nicht_erreichbar", "aus"):
        return _satz(f"satz.schaden_{v['status']}")
    return _satz("satz.schaden_kein")


def _gruppe(bericht: Mapping, ich: Mapping) -> dict | None:
    return next((g for g in bericht.get("gruppen") or [] if g["gruppe"] == ich["gruppe"]), None)


def _satz_boons(gruppe: Mapping | None, ich: Mapping) -> dict:
    abdeckung = (gruppe or {}).get("abdeckung") or {}
    werte = {b: abdeckung.get(b) for b in noten.gegebene_boons(ich.get("boons"))}
    if len(werte) == 2:
        return _satz("satz.boons_beide", gruppe=ich["gruppe"], **werte)
    boon, wert = next(iter(werte.items()))
    note = ((gruppe or {}).get("noten") or {}).get(boon) or {}
    return _satz(f"satz.boons_{boon}", gruppe=ich["gruppe"], wert=wert, hoechst=note.get("hoechst"))


def _fehler(bericht: Mapping, ich: Mapping) -> list[tuple[dict, int, float]]:
    """Zaehlende eigene Fehler-Mechaniken (Mechanik, Episoden, Punkte der Note), teuerste zuerst."""
    katalog_boss = katalog.boss(int(bericht["boss_id"]))
    cfg = konfig_datei("bewertung.json")
    fehler = noten.zaehlende_fehler(
        ich["nr"],
        ich.get("mechaniken") or [],
        bericht.get("episoden") or [],
        katalog_boss,
        cfg,
        bericht.get("wipe_ab_ms"),
    )
    return sorted(fehler, key=lambda f: (-f[2], -f[1], f[0]["ei_name"]))


# ---------------------------------------------------------------- Kopfsaetze


def kopf(bericht: Mapping, ich: Mapping | None, vergleich: Mapping, cm: bool) -> list[dict]:
    """ "Das Wichtigste in 3 Saetzen": Ergebnis, bestes Lob, die eine wichtigste Sache."""
    erste = _satz_ergebnis(bericht)
    if ich is None:
        # Mit Figuren zur Auswahl ist "du warst nicht dabei" falsch: die App weiss es nicht.
        unklar = (bericht.get("perspektive") or {}).get("auswahl")
        return [erste, _satz("kopf.wer_unklar" if unklar else "kopf.ohne_mich")]
    return [erste, _satz_lob(bereiche(bericht, ich, vergleich)), _satz_wichtig(bericht, ich, cm)]


def _satz_ergebnis(bericht: Mapping) -> dict:
    if bericht.get("erfolg"):
        return _satz("kopf.kill", dauer_ms=bericht["dauer_ms"])
    rest = bericht.get("boss_rest")
    if rest is None:
        return _satz("kopf.wipe", dauer_ms=bericht["dauer_ms"])
    return _satz("kopf.wipe_rest", dauer_ms=bericht["dauer_ms"], rest=rest)


def _satz_lob(liste: list[dict]) -> dict:
    benotet = [b for b in liste if b["note"] is not None]
    if not benotet:
        return _satz("kopf.lob_ohne")
    beste = min(benotet, key=lambda b: STUFEN.index(b["note"]["stufe"]))
    stufe = beste["note"]["stufe"]
    if STUFEN.index(stufe) > STUFEN.index(LOB_AB):
        return _satz("kopf.lob_keins")
    return _satz(f"kopf.lob_{beste['bereich']}", stufe=stufe)


def _satz_wichtig(bericht: Mapping, ich: Mapping, cm: bool) -> dict:
    """Die eine Sache, die am meisten bringt, in fester Reihenfolge (sicherste Ursache zuerst)."""
    if ich.get("massstab") == "unklar":
        return _satz("kopf.rolle_frage")
    katalog_boss = katalog.boss(int(bericht["boss_id"]))
    eigene = _eigene(bericht, ich["nr"])
    # Nur Treffer davor (oder gleichzeitig) koennen den Down ausgeloest haben; spaetere stehen nur
    # im Detail. Ein Down mit anschliessendem Tod ist ein Ausfall.
    ursachen = Counter(
        e["ursache"]["ei_name"]
        for e in eigene
        if e["zaehlt"]
        and e["ursache"]["art"] == "mechanik"
        and e["ursache"]["ei_name"]
        and (e["ursache"]["abstand_ms"] or 0) <= 0
        and tode.beginnt_ausfall(e, eigene)
    )
    if ursachen:
        ei_name, anzahl = sorted(ursachen.items(), key=lambda x: (-x[1], x[0]))[0]
        return _satz("kopf.wichtig_down", name=_name(katalog_boss, ei_name, cm), n=anzahl)
    fehler = _fehler(bericht, ich)
    if fehler:
        m, anzahl, _ = fehler[0]
        return _satz("kopf.wichtig_fehler", name=_name(katalog_boss, m["ei_name"], cm), n=anzahl)
    boons = (ich.get("noten") or {}).get("boons")
    if boons is not None and STUFEN.index(boons["stufe"]) > STUFEN.index(LOB_AB):
        return _satz("kopf.wichtig_boons", gruppe=ich["gruppe"])
    verbrauch = ich.get("verbrauch") or {}
    fehlt = [art for art in ("essen", "utility") if verbrauch.get(art) == "nein"]
    if fehlt:
        return _satz(f"kopf.wichtig_{'_'.join(fehlt)}")
    return _satz("kopf.wichtig_nichts")


# ---------------------------------------------------------------- Hinweise


def hinweise(bericht: Mapping, ich: Mapping | None, cm: bool) -> list[dict]:
    """Hinweise fuer mich: Downs und Tode je Ursache, getroffene Mechaniken, Essen und Utility.
    Jeder Hinweis hat `art`, `schluessel`, `werte` und `zeit_ms` (erstes Ereignis oder None; die
    Seite markiert damit die Zeitachse).
    """
    if ich is None:
        return []
    katalog_boss = katalog.boss(int(bericht["boss_id"]))
    eigene = _eigene(bericht, ich["nr"])
    liste = _hinweise_episoden(eigene, katalog_boss, cm)
    gemeldet = {h["ei_name"] for h in liste if h.get("ei_name")}
    for m, anzahl, _ in _fehler(bericht, ich):
        if m["ei_name"] in gemeldet:
            continue
        eintrag = _eintrag(katalog_boss, m["ei_name"], cm)
        liste.append(
            _hinweis(
                "fehler",
                "hinweis.getroffen",
                min(m["zeiten_ms"], default=None),
                ei_name=m["ei_name"],
                name=_name(katalog_boss, m["ei_name"], cm),
                n=anzahl,
                ausweichen=katalog.text(eintrag, "ausweichen") if eintrag else "",
                vorlaeufig=bool(m.get("vorlaeufig")),
            )
        )
    liste += _hinweis_gruppenthema(ich, katalog_boss, cm)
    verbrauch = ich.get("verbrauch") or {}
    fehlt = [art for art in ("essen", "utility") if verbrauch.get(art) == "nein"]
    if fehlt:
        liste.append(_hinweis("verbrauch", f"hinweis.{'_'.join(fehlt)}", None))
    if not any(h["art"] in ("mechanik", "treffer", "unbekannt", "fehler") for h in liste):
        liste.insert(0, _hinweis("gut", "hinweis.alles_gut", None))
    return liste


def ausgeklammert(bericht: Mapping, ich: Mapping | None) -> list[dict]:
    """Meine Ereignisse, die nicht in die Noten zaehlen, je mit `grund`: bei Episoden `folgetod`
    oder `aufgabe`, bei Mechaniken `gruppenthema` oder `nach_wipe`. Namen nur als `ei_name`.
    """
    if ich is None:
        return []
    liste = []
    for e in _eigene(bericht, ich["nr"]):
        if e["zaehlt"]:
            continue
        liste.append(
            {
                "art": "episode",
                "grund": "folgetod" if e["folgetod"] else "aufgabe",
                "folgetod_grund": e.get("folgetod_grund"),
                "episode": e["art"],
                "ei_name": e["ursache"].get("ei_name"),
                "anzahl": 1,
                "zeit_ms": e["zeit_ms"],
            }
        )
    cfg = konfig_datei("bewertung.json")
    for m in ich.get("mechaniken") or []:
        if m["art"] != "fehler":
            continue
        _, nach = noten.vor_und_nach_wipe(m, cfg, bericht.get("wipe_ab_ms"))
        grund, anzahl = (
            ("gruppenthema", m["episoden"]) if m["gruppenthema"] else ("nach_wipe", nach)
        )
        if anzahl:
            liste.append(
                {
                    "art": "mechanik",
                    "grund": grund,
                    "folgetod_grund": None,
                    "episode": None,
                    "ei_name": m["ei_name"],
                    "anzahl": anzahl,
                    "zeit_ms": min(m["zeiten_ms"], default=None),
                }
            )
    return sorted(liste, key=lambda a: (a["zeit_ms"] is None, a["zeit_ms"] or 0, a["art"]))


def _form(basis: str, downs: int, tode: int) -> str:
    """Schluessel je nach Ereignissen: `<basis>_down`, `<basis>_tod` oder `<basis>_beide`."""
    return f"{basis}_{'beide' if downs and tode else 'down' if downs else 'tod'}"


def _hinweis(art: str, schluessel: str, zeit_ms: int | None, **werte) -> dict:
    ei_name = werte.pop("ei_name", None)
    return {
        "art": art,
        "schluessel": schluessel,
        "werte": werte,
        "zeit_ms": zeit_ms,
        "ei_name": ei_name,
    }


def _hinweis_gruppenthema(ich: dict, katalog_boss: dict | None, cm: bool) -> list[dict]:
    """Ein grauer Satz fuer alles, was fast den ganzen Squad traf: hoechstens `namen_max` Namen
    (meiste Treffer zuerst), der Rest als Zahl. Harvest Temple hat davon ueber zehn."""
    themen = [m for m in ich.get("mechaniken") or [] if m["gruppenthema"]]
    treffer = {m["ei_name"]: m["episoden"] for m in themen}
    if not treffer:
        return []
    namen_max = konfig_datei("bewertung.json")["gruppenthema"]["namen_max"]
    reihe = sorted(treffer, key=lambda name: (-treffer[name], name))
    namen = ", ".join(_name(katalog_boss, name, cm) for name in reihe[:namen_max])
    rest = len(reihe) - namen_max
    if rest > 0:
        schluessel = "gruppenthema_rest_eins" if rest == 1 else "gruppenthema_rest"
        return [_hinweis("grau", f"hinweis.{schluessel}", None, namen=namen, n=rest)]
    schluessel = "gruppenthema" if len(reihe) == 1 else "gruppenthema_viele"
    return [_hinweis("grau", f"hinweis.{schluessel}", None, namen=namen)]


def _hinweise_episoden(eigene: list[dict], katalog_boss: dict | None, cm: bool) -> list[dict]:
    """Eigene Downs und Tode, gebuendelt nach Ursache; Folgetode und Aufgaben grau."""
    liste = []
    je_mechanik: dict[str, list[dict]] = {}
    for e in eigene:
        if e["zaehlt"] and e["ursache"]["art"] == "mechanik" and e["ursache"]["ei_name"]:
            je_mechanik.setdefault(e["ursache"]["ei_name"], []).append(e)
    for ei_name, episoden in sorted(je_mechanik.items(), key=lambda x: (-len(x[1]), x[0])):
        eintrag = _eintrag(katalog_boss, ei_name, cm)
        downs = sum(e["art"] == "down" for e in episoden)
        liste.append(
            _hinweis(
                "mechanik",
                _form("hinweis.episoden_mechanik", downs, len(episoden) - downs),
                episoden[0]["zeit_ms"],
                ei_name=ei_name,
                name=_name(katalog_boss, ei_name, cm),
                downs=downs,
                tode=len(episoden) - downs,
                ausweichen=katalog.text(eintrag, "ausweichen") if eintrag else "",
                vorlaeufig=bool(eintrag and katalog.vorlaeufig(eintrag)),
            )
        )
    for e in eigene:
        if e["zaehlt"] and e["art"] == "tod" and e["ursache"]["art"] == "treffer":
            skill = e["ursache"]["skill"] or ""
            liste.append(_hinweis("treffer", "hinweis.tod_treffer", e["zeit_ms"], skill=skill))
    unklar = [e for e in eigene if e["zaehlt"] and e["ursache"]["art"] == "unbekannt"]
    if unklar:
        downs = sum(e["art"] == "down" for e in unklar)
        liste.append(
            _hinweis(
                "unbekannt",
                _form("hinweis.ohne_ursache", downs, len(unklar) - downs),
                unklar[0]["zeit_ms"],
                downs=downs,
                tode=len(unklar) - downs,
            )
        )
    for art, feld in (("folgetod", "folgetod"), ("aufgabe", "aufgabe")):
        grau = [e for e in eigene if e[feld] and not e["zaehlt"]]
        if art == "aufgabe":
            grau = [e for e in grau if not e["folgetod"]]
        if grau:
            downs = sum(e["art"] == "down" for e in grau)
            liste.append(
                _hinweis(
                    "grau",
                    _form(f"hinweis.{art}", downs, len(grau) - downs),
                    grau[0]["zeit_ms"],
                    downs=downs,
                    tode=len(grau) - downs,
                )
            )
    return liste


def main(argv: list[str] | None = None) -> int:
    """Kommandozeile: Kopfsaetze, Bereiche und Hinweise eines EI-JSON (ohne Wingman)."""
    from raidkompass import bericht as bericht_modul  # noqa: PLC0415
    from raidkompass.ei import json_lesen  # noqa: PLC0415
    from raidkompass.kampf import kampf_aus_json  # noqa: PLC0415

    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print("Aufruf: python -m raidkompass.zusammenfassung <json> [Konto ...]")
        return 2
    d = json_lesen(Path(argv[0]))
    kampf = kampf_aus_json(d)
    b = bericht_modul.bericht_aus_json(d, kampf, argv[1:], katalog.boss(kampf.boss_id), None)
    ich = next((s for s in b["spieler"] if s["ich"]), None)
    cm = kampf.modus != "normal"
    vergleich = {"status": "aus"}
    sys.stdout.reconfigure(encoding="utf8")
    print(
        json.dumps(
            {
                "kopf": kopf(b, ich, vergleich, cm),
                "bereiche": bereiche(b, ich, vergleich) if ich else [],
                "hinweise": hinweise(b, ich, cm),
            },
            ensure_ascii=False,
            indent=1,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Reiter "Raid-Builds": Uebersicht, Build-Seite und Abgleich. Ohne GW2-API-Schluessel fragt er
ArenaNet nichts; mit Schluessel nutzt er den von "Mein Charakter". Fehlt ein Recht fuer einen Ort
des Bestands, bleibt der Status `ok` und die Zeilen sagen `unklar` (`fehlende_rechte`).
Charakternamen gehen nur an die Seite, nie ins Protokoll.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date

from raidkompass import (
    bestand,
    bezugswege,
    build_abgleich,
    build_referenz,
    gw2api,
    snowcrows_links,
    symbole,
    verlauf,
)
from raidkompass.app.api_ausruestung import _wege_ids
from raidkompass.app.api_charakter import (
    _vorlage_gueltig,
    geheim_abfangen,
    seitendaten,
    vorlage_waehlen,
)
from raidkompass.gw2api import Antwort
from raidkompass.gw2modelle import ABLAGE, BAUPLAENE, LEGENDAER, Inventar, Skill, Trait

SEITEN_FELDER = ("status", "stand", "alt", "fehlende_rechte")
# Links, die die Build-Seite im Browser oeffnen darf: Art -> (Bereich, Feld) in der Build-Datei.
# Die Lizenz-Adresse kommt nicht aus der Datei, sondern aus `build_quellen.json` (eigene Art).
LINKS = {"rotation": ("links", "rotation"), "quelle": ("quelle", "url")}
LIZENZ = "lizenz"


class BuildsApi:
    """Mixin; nutzt `_gw2_zugang`, `_gw2_schluessel`, `charaktere`, `_ausruestung_bild`,
    `_symbole_zugang`, `_db` und `_browser`.
    """

    _browser: Callable[[str], object]

    def _mit_schluessel(self) -> bool:
        """Ein Schluessel ist gespeichert und die GW2-API nicht abgeschaltet (sonst kein Abruf)."""
        return self._gw2_zugang().basis is not None and bool(self._gw2_schluessel())

    def _eigene_charaktere(self) -> dict | None:
        """Charaktere der Stufe 80 je Klasse (nur mit Schluessel), sonst None."""
        if not self._mit_schluessel():
            return None
        liste = self.charaktere()
        if liste.get("fehler"):
            return None
        return {
            "seite": {k: liste[k] for k in SEITEN_FELDER},
            "je_klasse": _je_klasse(liste["charaktere"]),
        }

    @geheim_abfangen
    def builds_uebersicht(self) -> dict:
        """Klassen, Rollen, Fragen und je Klasse die Builds; mit Schluessel die eigenen Charaktere
        je Klasse ("Du hast: <Name>"). Kommen sie noch, laedt die Seite nach `nachladen_ms` neu."""
        builds = build_referenz.laden()
        termine = build_referenz.balance_termine()
        uebersicht = build_referenz.uebersicht(builds, termine, date.today())
        eigene = self._eigene_charaktere()
        symbol = self._symbole_zugang().daten_uris(k["icon"] for k in uebersicht["klassen"])
        for k in uebersicht["klassen"]:
            k["symbol"] = symbole.schluessel(k["icon"])
            k["eigene"] = (eigene or {}).get("je_klasse", {}).get(k["id"], [])
        # Ohne Schluessel ist die Uebersicht vollstaendig (nur lokale Daten), also "ok".
        seite = eigene["seite"] if eigene else seitendaten(Antwort("ok"))
        return {
            **seite,
            **uebersicht,
            "eingerichtet": eigene is not None,
            "symbole": symbol,
            "nachladen_ms": self._gw2_zugang().kfg["nachladen_ms"],
        }

    @geheim_abfangen
    def build(self, build_id: str) -> dict:
        """Ein Build mit allen Feldern, `wird_geprueft`, `empfohlen`, `quelle_alt` (Datum des
        Patches, den die Quelle nicht kennt) und Symbolen; `golem_bestwert` fehlt ohne eigene
        Golem-Kaempfe, nie 0.
        """
        b = build_referenz.finden(build_referenz.laden(), build_id)
        if b is None:
            return {"fehler": "unbekannt"}
        termine = build_referenz.balance_termine()
        heute = date.today()
        geprueft = build_referenz.wird_geprueft(b, termine, heute)
        anzeige = {
            k: {**v, "symbol": symbole.schluessel(v.get("icon"))} for k, v in b["anzeige"].items()
        }
        symbol = self._symbole_zugang().daten_uris(
            v["icon"] for v in anzeige.values() if "icon" in v
        )
        return {
            **b,
            "ausruestung": {**b["ausruestung"], "werte": build_abgleich.wertegruppen(b)},
            "anzeige": anzeige,
            "wird_geprueft": geprueft,
            "empfohlen": b["empfohlen"] and not geprueft,
            "quelle_alt": build_referenz.quelle_alt_seit(b, termine, heute),
            "quelle_info": build_referenz.quelle_info(b),
            "sonderwerte": build_referenz.sonderwerte(b),
            "ersatz": build_referenz.ersatz(b),
            "snowcrows_platz": build_referenz.snowcrows_platz(b),
            "symbole": symbol,
            **self._golem_bestwert(b["spezialisierung"]),
        }

    def _golem_bestwert(self, spezialisierung: str) -> dict:
        """`{"golem_bestwert": {...}}` aus den lokalen Kaempfen, sonst `{}`. Ob alle Boons gesetzt
        waren, speichert die Datenbank nicht; es zaehlen Kills am Standard-Golem nach dem letzten
        Golem-Bruch.
        """
        regel = build_abgleich.regeln_laden()["golem"]
        brueche = [
            p
            for p in verlauf.patches_laden()
            if p.get("art") == "bruch" and regel["kategorie"] in p.get("kategorien", [])
        ]
        bruch = max(brueche, key=lambda p: p["datum"], default=None)
        wert = self._db.golem_bestwert(
            spezialisierung, regel["kategorie"], regel["boss_ids"], regel["spieler"], bruch
        )
        return {"golem_bestwert": wert} if wert else {}

    @geheim_abfangen
    def build_abgleich(
        self,
        build_id: str,
        name: str | None = None,
        build_tab: int | None = None,
        ausruestung_tab: int | None = None,
    ) -> dict:
        """Abgleich mit Charakter `name` (sonst dem besten der Klasse), Build-Tab und
        Ausruestungs-Tab. Ohne Schluessel nur `eingerichtet: False` ohne Abruf; ein Charakter
        anderen Berufs ergibt `andere_klasse`.
        """
        b = build_referenz.finden(build_referenz.laden(), build_id)
        if b is None:
            return {"fehler": "unbekannt"}
        eigene = self._eigene_charaktere()
        if eigene is None:
            return {**seitendaten(Antwort("aus")), "eingerichtet": False, "build": build_id}
        geprueft = build_referenz.wird_geprueft(b, build_referenz.balance_termine(), date.today())
        klasse_von = {n: k for k, namen in eigene["je_klasse"].items() for n in namen}
        if name in klasse_von and klasse_von[name] != b["klasse"]:
            charakter = {"name": name, "klasse": klasse_von[name], "stufe": 80}
            ergebnis = build_abgleich.abgleichen(b, charakter=charakter, wird_geprueft=geprueft)
            return {**eigene["seite"], "eingerichtet": True, **ergebnis}
        wahl = self._bester(b, eigene["je_klasse"], name)
        if wahl["name"] is None:
            ergebnis = build_abgleich.abgleichen(b, wird_geprueft=geprueft)
            return {**eigene["seite"], **wahl["seite"], "eingerichtet": True, **ergebnis}
        return self._abgleich_laden(
            b, wahl["name"], klasse_von, build_tab, ausruestung_tab, geprueft
        )

    @geheim_abfangen
    def bester_charakter(self, build_id: str) -> dict:
        """Vorschlag: der Charakter der Klasse, dessen bester Build-Tab am besten passt
        (`build_abgleich.bau_wertung`); solange Build-Tabs laden, der erste der Klasse."""
        b = build_referenz.finden(build_referenz.laden(), build_id)
        if b is None:
            return {"fehler": "unbekannt"}
        eigene = self._eigene_charaktere()
        if eigene is None:
            return {**seitendaten(Antwort("aus")), "name": None}
        wahl = self._bester(b, eigene["je_klasse"], None)
        return {**eigene["seite"], **wahl["seite"], "name": wahl["name"]}

    def _bester(self, b: dict, je_klasse: dict[str, list[str]], name: str | None) -> dict:
        """Gewaehlter Name der Klasse, sonst der mit der besten Wertung; mit Seitendaten der
        Build-Tabs (laedt, Rechte)."""
        passende = je_klasse.get(b["klasse"], [])
        if name in passende or len(passende) < 2:
            return {"name": _waehlen(je_klasse, b["klasse"], name), "seite": {}}
        gw2, regeln = self._gw2_zugang(), build_abgleich.regeln_laden()
        tabs = {n: gw2.hole("bauplaene", BAUPLAENE, pfad={"name": n}) for n in passende}
        seite = seitendaten(gw2api.zusammen(list(tabs.values()), lambda _: None))
        seite = {k: seite[k] for k in ("status", "fehlende_rechte")}
        if any(t.daten is None for t in tabs.values()):
            return {"name": passende[0], "seite": seite}

        def wertung(n: str) -> tuple:
            return max(
                (build_abgleich.bau_wertung(b, t, regeln) for t in tabs[n].daten), default=()
            )

        return {"name": max(passende, key=wertung), "seite": {}}

    def _abgleich_laden(
        self,
        b: dict,
        name: str,
        klasse_von: dict[str, str],
        build_tab: object,
        ausruestung_tab: object,
        geprueft: bool,
    ) -> dict:
        """Laedt alles fuer den Abgleich von `name` und vergleicht (Vertrag 5)."""
        gw2 = self._gw2_zugang()
        bauplaene = gw2.hole("bauplaene", BAUPLAENE, pfad={"name": name})
        geladen = gw2.ausruestung_laden(name)
        angelegt = gw2.hole("charakter", gw2api.Charakter, pfad={"name": name})
        haupt = gw2api.zusammen([bauplaene, geladen], lambda _: None)
        tabs_daten = bauplaene.daten or []
        vorschlag = build_abgleich.vorschlag_build(b, tabs_daten)
        # Ein Tab, den es nicht (mehr) gibt, faellt wie ein ungueltiger auf den Vorschlag zurueck.
        nummern = [t["tab"] for t in tabs_daten]
        gewaehlt_nr = (
            build_tab if _vorlage_gueltig(build_tab) and build_tab in nummern else vorschlag
        )
        gewaehlt = next((t for t in tabs_daten if t["tab"] == gewaehlt_nr), None)
        vorlagen = (geladen.daten or {}).get("vorlagen") or []
        tab_nr = ausruestung_tab if _vorlage_gueltig(ausruestung_tab) else None
        vorlage = vorlage_waehlen(vorlagen, tab_nr)
        aktiv = {
            "build": next((t["tab"] for t in tabs_daten if t["is_active"]), None),
            "ausruestung": next((v["tab"] for v in vorlagen if v["is_active"]), None),
        }
        tabs = {
            "build": (gewaehlt or {}).get("tab"),
            "ausruestung": (vorlage or {}).get("tab"),
            "vorschlag_build": vorschlag,
            "aktiv": aktiv,
        }
        teile = self._bestand_laden(name, klasse_von, geladen, vorlage)
        lage = self._lage_laden()
        ergebnis = build_abgleich.abgleichen(
            b,
            charakter={"name": name, "klasse": b["klasse"], "stufe": 80},
            build_tab=gewaehlt,
            bauplaene=tabs_daten,
            ausruestung=vorlage,
            items=teile["bestand"].items,
            werte=(geladen.daten or {}).get("werte") or {},
            angelegt=None if angelegt.daten is None else angelegt.daten["equipment"],
            bestand=teile["bestand"],
            tabs=tabs,
            wird_geprueft=geprueft,
            wege_fuer=lambda art, gruppe, werte: bezugswege.wege(art, _lage(lage, gruppe, werte)),
        )
        namen = self._namen_laden(b, ergebnis["zeilen"])
        bild, relikt = (
            self._ausruestung_bild(vorlage, teile["bestand"].items, angelegt)
            if vorlage
            else ({"getragen": {}, "symbole": {}}, None)
        )
        zugaben = [angelegt, *teile["antworten"], *lage.values(), *namen["antworten"]]
        zugaben += filter(None, [relikt])
        seite = seitendaten(haupt)
        if haupt.status == "ok" and any(t.status == "laedt" for t in zugaben):
            seite["status"] = "laedt"
        seite["fehlende_rechte"] = sorted({r for t in [haupt, *zugaben] for r in t.fehlende_rechte})
        return {
            **seite,
            "eingerichtet": True,
            **ergebnis,
            "anzeige": namen["anzeige"],
            "symbole": {**namen["symbole"], **bild["symbole"]},
            "getragen": bild["getragen"],
        }

    def _bestand_laden(
        self, name: str, klasse_von: dict[str, str], geladen: Antwort, vorlage: dict | None
    ) -> dict:
        """Bestand aller Orte; seine Items umfassen auch die des gewaehlten Charakters.
        `antworten` fuer Status und Rechte."""
        gw2 = self._gw2_zugang()
        andere = {
            n: gw2.hole("vorlagen", gw2api.VORLAGEN, pfad={"name": n})
            for n in klasse_von
            if n != name
        }
        taschen = {n: gw2.hole("inventar", Inventar, pfad={"name": n}) for n in klasse_von}
        orte = {
            "bank": gw2.hole("bank", ABLAGE),
            "gemeinsam": gw2.hole("gemeinsam", ABLAGE),
            "armory": gw2.hole("legendaer", LEGENDAER),
        }
        teile = [t for a in andere.values() for v in a.daten or [] for t in v["equipment"]]
        ids = {i for t in teile for i in (t["id"], *t["upgrades"], *t["infusions"])}
        plaetze = [s for a in taschen.values() for s in bestand.taschen_plaetze(a.daten) or []]
        plaetze += [*(orte["bank"].daten or []), *(orte["gemeinsam"].daten or [])]
        ids |= {s["id"] for s in plaetze if s} | {x["id"] for x in orte["armory"].daten or []}
        items = gw2.hole_ids("items", ids, gw2api.Item)
        eigene = geladen.daten or {}

        def daten(antwort: Antwort):
            # Ohne Items laesst sich nichts zuordnen: dann ist kein Ort gelesen.
            return None if items.daten is None else antwort.daten

        def grund(*teile: Antwort) -> str:
            schlecht = [t for t in (*teile, items) if t.daten is None]
            fehlt = any(t.status == "recht_fehlt" for t in schlecht)
            return "recht_fehlt" if fehlt else "nicht_gelesen"

        b = bestand.einlesen(
            name,
            vorlagen=None if items.daten is None else eigene.get("vorlagen"),
            gewaehlt=(vorlage or {}).get("tab"),
            andere={n: daten(a) for n, a in andere.items()},
            taschen={n: daten(a) for n, a in taschen.items()},
            bank=daten(orte["bank"]),
            gemeinsam=daten(orte["gemeinsam"]),
            armory=daten(orte["armory"]),
            items={**{i["id"]: i for i in items.daten or []}, **(eigene.get("items") or {})},
            gruende={
                "tab": grund(geladen),
                "charakter": grund(*andere.values()),
                "tasche": grund(*taschen.values(), orte["gemeinsam"]),
                "bank": grund(orte["bank"]),
                "armory": grund(orte["armory"]),
            },
        )
        return {
            "bestand": b,
            "antworten": [*andere.values(), *taschen.values(), *orte.values(), items],
        }

    def _lage_laden(self) -> dict[str, Antwort]:
        """Lage fuer die Wege der Befund-Arten des Abgleichs, wie im Unterreiter Ausruestung."""
        gw2 = self._gw2_zugang()
        preis_ids, vault_ids = _wege_ids(set(build_abgleich.regeln_laden()["arten"]))
        return {
            "konto": gw2.hole("konto", gw2api.Konto),
            "brieftasche": gw2.hole("brieftasche", gw2api.BRIEFTASCHE),
            "preise": gw2.hole_ids("preise", preis_ids, gw2api.Preis),
            "vault_angebote": gw2.hole_ids("vault_angebote", vault_ids, gw2api.VaultAngebot),
            "vault_konto": gw2.hole("vault_konto_angebote", gw2api.KONTO_ANGEBOTE),
        }

    def _namen_laden(self, b: dict, zeilen: list[dict]) -> dict:
        """Name und Symbol der Traits und Skills, die nicht im Build stehen (oeffentlich)."""
        gw2 = self._gw2_zugang()
        abfragen = {}
        for teil, art, modell in (("traits", "trait", Trait), ("skills", "skill", Skill)):
            ids = {
                i
                for z in zeilen
                if z["teil"] == teil and z["ist"]
                for i in z["ist"]["ids"]
                if i and f"{art}:{i}" not in b["anzeige"]
            }
            abfragen[art] = gw2.hole_ids(teil, ids, modell)
        anzeige = {
            f"{art}:{x['id']}": {"name": x["name"], "symbol": symbole.schluessel(x["icon"])}
            for art, antwort in abfragen.items()
            for x in antwort.daten or []
        }
        icons = [x["icon"] for a in abfragen.values() for x in a.daten or [] if x["icon"]]
        return {
            "anzeige": anzeige,
            "symbole": self._symbole_zugang().daten_uris(icons),
            "antworten": list(abfragen.values()),
        }

    @geheim_abfangen
    def build_link_oeffnen(self, build_id: str, art: str) -> dict:
        """Oeffnet Rotation (`links.rotation`), Quelle (`quelle.url`) oder die Lizenz der Quelle
        (`build_quellen.json`) eines Builds im Browser, nie im App-Fenster. `art` waehlt nur aus;
        die Adresse kommt aus Build-Datei oder Konfig."""
        if (art not in LINKS and art != LIZENZ) or not isinstance(build_id, str):
            return {"fehler": "ungueltig"}
        b = build_referenz.finden(build_referenz.laden(), build_id)
        if b is None:
            return {"fehler": "unbekannt"}
        if art == LIZENZ:
            lizenz = build_referenz.quellen()["arten"][b["quelle"]["art"]]["lizenz"]
            adresse = lizenz["url"] if lizenz else None
        else:
            bereich, feld = LINKS[art]
            adresse = b[bereich][feld]
        return self._https_oeffnen(adresse)

    def _https_oeffnen(self, adresse: object) -> dict:
        """Oeffnet eine Adresse aus Datei oder Konfig im Browser, nur mit https."""
        # Das Schema verlangt https schon; die App prueft es trotzdem, bevor sie etwas oeffnet.
        if not isinstance(adresse, str) or not adresse.startswith("https://"):
            return {"fehler": "ungueltig"}
        self._browser(adresse)
        return {"ok": True}

    @geheim_abfangen
    def snowcrows_platz_oeffnen(self, platz_id: str) -> dict:
        """Oeffnet die Benchmark-Variante eines Raid-Platzes bei Snow Crows im Browser. Die Adresse
        kommt nur aus `snowcrows.json` und muss auf deren Host zeigen."""
        adresse = snowcrows_links.platz_adresse(platz_id) if isinstance(platz_id, str) else None
        if not snowcrows_links.erlaubt(adresse):
            return {"fehler": "ungueltig"}
        self._browser(adresse)
        return {"ok": True}

    @geheim_abfangen
    def builds_kanal_oeffnen(self, name: str) -> dict:
        """Oeffnet den Kanal eines Erstellers aus der Danke-Liste (`build_quellen.json`) im
        Browser; `name` waehlt nur aus der Liste."""
        kanal = next(
            (d["kanal"] for d in build_referenz.quellen()["danke"] if d["name"] == name), None
        )
        if kanal is None:
            return {"fehler": "ungueltig"}
        return self._https_oeffnen(kanal)


def _lage(teile: dict[str, Antwort], gruppe: str | None, werte: str | None) -> bezugswege.Lage:
    """Lage fuer `bezugswege.wege` aus den geladenen Teilen (fehlende bleiben unbekannt)."""
    return bezugswege.lage_aus_api(
        gruppe=gruppe,
        werte=werte,
        konto=teile["konto"].daten,
        brieftasche=teile["brieftasche"].daten,
        preise=teile["preise"].daten,
        preise_zeit=teile["preise"].stand,
        vault_angebote=teile["vault_angebote"].daten,
        vault_konto=teile["vault_konto"].daten,
    )


def _je_klasse(charaktere: list[dict]) -> dict[str, list[str]]:
    """Namen der Charaktere je Klasse, in der Reihenfolge der API."""
    aus: dict[str, list[str]] = {}
    for c in charaktere:
        aus.setdefault(c["klasse"], []).append(c["name"])
    return aus


def _waehlen(je_klasse: dict[str, list[str]], klasse: str, name: str | None) -> str | None:
    """Gewaehlter Name, wenn er zur Klasse gehoert, sonst der erste der Klasse."""
    passende = je_klasse.get(klasse, [])
    return name if name in passende else (passende[0] if passende else None)

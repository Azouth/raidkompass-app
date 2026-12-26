"""Noten-Verlauf "Werde ich besser?": Ueberleben, Mechaniken und Rollenleistung ueber die Zeit.

Aufruf von Hand: `python -m raidkompass.verlauf_noten <datenordner> [boss_id]` druckt die
Zusammenfassung als JSON.

Gelesen wird nur der zwischengespeicherte Kampfbericht, ohne neu zu rechnen (das dauert Minuten);
fehlt er, zaehlt der Kampf als `ohne_bericht`, nie still weg.
"""

from __future__ import annotations

import json
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

from raidkompass import guides, katalog, noten
from raidkompass.ansichten import REIHEN_MASSSTAEBE, Ansichten, rolle_und_massstab
from raidkompass.aufbereiten import BERICHTE_ORDNER
from raidkompass.bericht import BERICHT_STAND
from raidkompass.datenbank import Datenbank
from raidkompass.dps_vergleich import bezug
from raidkompass.kampf import KATEGORIE_GOLEM
from raidkompass.konfig import konfig_datei

# Rollenleistung je Massstab: (art, besser, einheit); besser None = ohne Wertung
ROLLE_ART = {
    "dps": ("bestwert", "hoch", "prozent"),
    "support": ("boons", "hoch", "prozent"),
    "heiler": ("wiederbelebt", None, "anzahl"),
}

_SQL = (
    "SELECT k.id, k.boss_id, k.boss_name, k.kategorie, k.modus, k.erfolg, k.start_utc, "
    "k.gw2_build, w.konto, w.spezialisierung, w.rolle, w.massstab, r.rolle AS bestaetigt, "
    "l.hash FROM kaempfe k JOIN eigene_werte w ON w.kampf_id = k.id "
    "JOIN logs l ON l.id = k.log_id LEFT JOIN rollen_bestaetigt r ON r.kampf_id = k.id "
    "ORDER BY k.start_utc, k.id"
)


def _zeit(text: str) -> datetime:
    """UTC-Zeit aus dem Datenbanktext (`2026-11-08T20:00:00Z`, auch mit Bruchteilen)."""
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _klar(kampf: dict) -> bool:
    return kampf["massstab"] in REIHEN_MASSSTAEBE


def _zaehlen(kaempfe: list[dict]) -> dict:
    """`kaempfe` und `ohne_rolle` einer Teilmenge."""
    return {
        "kaempfe": len(kaempfe),
        "ohne_rolle": sum(not _klar(k) for k in kaempfe),
    }


class NotenVerlauf:
    """Rechnet den Noten-Verlauf aus Datenbank und Bericht-Cache; ohne eigenen Zustand."""

    def __init__(self, db: Datenbank, daten_ordner: str | Path, wingman=None):
        self._db = db
        self._berichte = Path(daten_ordner) / "cache" / BERICHTE_ORDNER
        self._wingman = wingman
        self._cfg = konfig_datei("app.json")["verlauf"]["noten"]
        self._bewertung = konfig_datei("bewertung.json")
        # Wingman-Statistik je (Boss, Modus, Build) fuer einen Aufruf von `auswerten`
        self._statistiken: dict[tuple, dict] = {}

    # ---------------------------------------------------------------- Auswahl

    def _alle(self) -> list[dict]:
        """Alle eigenen Kaempfe mit wirksamem Massstab, aelteste zuerst."""
        with self._db.verbinden() as db:
            zeilen = [dict(z) for z in db.execute(_SQL).fetchall()]
        vorschlaege: dict = {}
        for z in zeilen:
            z["massstab"] = rolle_und_massstab(self._db, z, vorschlaege)[1]
        return zeilen

    def auswerten(
        self, boss_id: int | None = None, spez: str | None = None, massstab: str | None = None
    ) -> dict:
        """Noten-Verlauf fuer Boss, Spezialisierung (None: alle) und Rolle; ohne passende Rolle die
        mit den meisten Kaempfen. `zaehlung` erfuellt immer `gezaehlt + andere_rolle + ohne_rolle
        == kaempfe`.
        """
        zeilen = self._alle()
        uebungen = sum(k["kategorie"] == KATEGORIE_GOLEM for k in zeilen)
        alle = [k for k in zeilen if k["kategorie"] != KATEGORIE_GOLEM]
        bosse = self._bosse(alle)
        if boss_id not in {b["boss_id"] for b in bosse}:
            boss_id = None
        im_boss = [k for k in alle if boss_id is None or k["boss_id"] == boss_id]
        spezen = self._spezen(im_boss)
        if spez not in {s["spez"] for s in spezen}:
            spez = None
        auswahl = [k for k in im_boss if spez is None or k["spezialisierung"] == spez]
        rollen = Counter(k["massstab"] for k in auswahl if _klar(k))
        if massstab not in rollen:
            neueste = {
                m: max(k["start_utc"] for k in auswahl if k["massstab"] == m) for m in rollen
            }
            massstab = max(rollen, key=lambda m: (rollen[m], neueste[m]), default=None)
        gezaehlt = [k for k in auswahl if massstab is not None and k["massstab"] == massstab]
        ergebnis = {
            "auswahl": {"boss_id": boss_id, "spez": spez, "massstab": massstab},
            "bosse": bosse,
            "spezen": spezen,
            "rollen": [{"massstab": m, "kaempfe": n} for m, n in rollen.most_common()],
            "ohne_rolle": self._ohne_rolle(auswahl, zeilen),
            "uebungen": uebungen,
            # Fuer Saetze wie "je Boss mindestens 3 Kaempfe": die Seite kennt die Konfig nicht.
            "mindest": self._cfg["min_kaempfe"],
            # So viele neueste Punkte je Reihe gehen in die Spiegelansicht (`app.json`).
            "spiegel_punkte": self._cfg["spiegel_punkte"],
        }
        berichte = {k["id"]: self._bericht(k) for k in gezaehlt}
        mit_bericht = [k for k in gezaehlt if berichte[k["id"]] is not None]
        ergebnis["zaehlung"] = {
            **_zaehlen(auswahl),
            "gezaehlt": len(gezaehlt),
            "andere_rolle": len(auswahl) - len(gezaehlt) - _zaehlen(auswahl)["ohne_rolle"],
            "ohne_bericht": len(gezaehlt) - len(mit_bericht),
        }
        zeitraum = self._zeitraum(mit_bericht)
        ergebnis["zeitraum"] = zeitraum and {k: v.isoformat() for k, v in zeitraum.items()}
        werte, nachladen = self._werte(mit_bericht, berichte, massstab)
        ergebnis["bereiche"] = [
            self._bereich(name, punkte, zeitraum, massstab, boss_id, fehlend)
            for name, (punkte, fehlend) in werte.items()
        ]
        ergebnis["kacheln"] = self._kacheln(gezaehlt, werte.get("rolle"), massstab)
        ergebnis["mechaniken"] = self._mechanik_trends(mit_bericht, berichte, zeitraum)
        ergebnis["nachladen"] = nachladen
        return ergebnis

    def ohne_rolle_ids(self, boss_id: int | None, spez: str) -> list[int]:
        """Kampf-Nummern ohne klare Rolle zu Boss (None: alle) und Spez ("Rolle waehlen")."""
        return [
            k["id"]
            for k in self._alle()
            if not _klar(k)
            and k["kategorie"] != KATEGORIE_GOLEM
            and k["spezialisierung"] == spez
            and (boss_id is None or k["boss_id"] == boss_id)
        ]

    def _bosse(self, alle: list[dict]) -> list[dict]:
        """Bosse fuer die Auswahl mit Zahl aller Kaempfe und der ohne Rolle."""
        je_boss: dict[int, list[dict]] = defaultdict(list)
        for k in alle:
            je_boss[k["boss_id"]].append(k)
        liste = [
            {
                "boss_id": b,
                "name": max(k["boss_name"] for k in ks),
                "kategorie": ks[0]["kategorie"],
                **_zaehlen(ks),
            }
            for b, ks in je_boss.items()
        ]
        return sorted(liste, key=Ansichten(self._db).boss_rang)

    @staticmethod
    def _spezen(kaempfe: list[dict]) -> list[dict]:
        """Spezialisierungen mit Zahl aller Kaempfe (auch ohne Rolle), meistgespielte zuerst."""
        je_spez: dict[str, list[dict]] = defaultdict(list)
        for k in kaempfe:
            je_spez[k["spezialisierung"]].append(k)
        liste = [{"spez": s, **_zaehlen(ks)} for s, ks in je_spez.items()]
        return sorted(liste, key=lambda s: (-s["kaempfe"], s["spez"]))

    def _ohne_rolle(self, kaempfe: list[dict], zeilen: list[dict]) -> list[dict]:
        """Kaempfe ohne Rolle je Spezialisierung, mit Rollenvorschlag aus vielen Kaempfen. `zeilen`
        sind alle Kaempfe aus `_alle`, ueber die der Vorschlag zaehlt.
        """
        je_spez: dict[str, Counter] = defaultdict(Counter)
        for k in kaempfe:
            if not _klar(k):
                je_spez[k["spezialisierung"]][k["konto"]] += 1
        return [
            {
                "spez": spez,
                "anzahl": sum(konten.values()),
                "vorschlag": self._vorschlag(zeilen, konten.most_common(1)[0][0], spez),
            }
            for spez, konten in sorted(je_spez.items(), key=lambda e: -sum(e[1].values()))
        ]

    def _vorschlag(self, zeilen: list[dict], konto: str, spez: str) -> dict | None:
        """Haeufigste klare Rolle zu Konto und Spez mit Zahl und Anteil; None bei zu wenig Daten.
        Eine Rolle ergibt sich nie aus einem Kampf: erst ab `vorschlag_min` Kaempfen und Mehrheit
        ab `vorschlag_anteil`.
        """
        zahlen = Counter(
            k["massstab"]
            for k in zeilen
            if k["konto"] == konto and k["spezialisierung"] == spez and _klar(k)
        )
        von = sum(zahlen.values())
        if von < self._cfg["vorschlag_min"]:
            return None
        massstab, anzahl = zahlen.most_common(1)[0]
        anteil = anzahl / von
        if anteil < self._cfg["vorschlag_anteil"]:
            return None
        return {"massstab": massstab, "anzahl": anzahl, "von": von, "anteil": round(anteil, 2)}

    # ---------------------------------------------------------------- Werte

    def _bericht(self, kampf: dict) -> dict | None:
        """Eigener Eintrag und Bericht aus dem Cache; None ohne Bericht oder ohne "ich"."""
        datei = self._berichte / f"{kampf['hash']}.b{BERICHT_STAND}.json"
        try:
            bericht = json.loads(datei.read_text(encoding="utf8"))["bericht"]
        except (OSError, ValueError, KeyError, TypeError):
            return None
        ich = next((s for s in bericht.get("spieler") or [] if s.get("ich")), None)
        return None if ich is None else {"bericht": bericht, "ich": ich}

    def _zeitraum(self, kaempfe: list[dict]) -> dict | None:
        """Vergleichszeitraeume: `jetzt_ab` bis `ende` (neuester Kampf) und `vorher_ab` davor."""
        if not kaempfe:
            return None
        ende = _zeit(kaempfe[-1]["start_utc"])
        tage = timedelta(days=self._cfg["fenster_tage"])
        return {"vorher_ab": ende - 2 * tage, "jetzt_ab": ende - tage, "ende": ende}

    def _werte(self, kaempfe: list[dict], berichte: dict, massstab: str | None) -> tuple:
        """Punkte je Bereich `{name: (punkte, fehlend)}` und ob Wingman-Werte nachkommen."""
        ueberleben, mechaniken, rolle = [], [], []
        fehlend = {"ueberleben": Counter(), "mechaniken": Counter(), "rolle": Counter()}
        self._statistiken = {}
        nachladen = False
        for k in kaempfe:
            b = berichte[k["id"]]
            for name, liste in (("ueberleben", ueberleben), ("mechaniken", mechaniken)):
                note = (b["ich"].get("noten") or {}).get(name)
                if note is None:
                    fehlend[name]["ohne_note"] += 1
                else:
                    liste.append(_punkt(k, note["wert"], note["stufe"]))
            wert, stufe, grund = self._rollenwert(k, b, massstab)
            if wert is None:
                fehlend["rolle"][grund] += 1
                nachladen = nachladen or grund == "laedt"
            else:
                rolle.append(_punkt(k, wert, stufe))
        werte = {
            "ueberleben": (ueberleben, fehlend["ueberleben"]),
            "mechaniken": (mechaniken, fehlend["mechaniken"]),
        }
        # Heiler ohne Messwert: keine Reihe statt einer Reihe aus Nullen.
        if massstab in ROLLE_ART and (rolle or massstab != "heiler"):
            werte["rolle"] = (rolle, fehlend["rolle"])
        return werte, nachladen

    def _rollenwert(self, k: dict, b: dict, massstab: str | None) -> tuple:
        """(Wert, Stufe, Grund ohne Wert) der Rollenleistung eines Kampfes."""
        ich, bericht = b["ich"], b["bericht"]
        if massstab == "support":
            # Eine bestaetigte Boon-Rolle gilt vor den Boons, mit denen der Bericht gerechnet wurde.
            boons = noten.gegebene_boons(k["bestaetigt"]) or noten.gegebene_boons(ich.get("boons"))
            gruppe = next((g for g in bericht["gruppen"] if g["gruppe"] == ich["gruppe"]), None)
            gruppen_noten = [(gruppe or {}).get("noten", {}).get(boon) for boon in boons]
            gruppen_noten = [n for n in gruppen_noten if n is not None]
            if not gruppen_noten:
                return None, None, "ohne_note"
            schwaechste = min(gruppen_noten, key=lambda n: n["wert"])
            return schwaechste["wert"], schwaechste["stufe"], None
        if massstab == "heiler":
            wert = ich.get("wiederbelebt")
            return (None, None, "ohne_wert") if wert is None else (float(wert), None, None)
        if not k["erfolg"]:
            return None, None, "wipe"
        return self._bestwert_anteil(k, ich, bericht)

    def _bestwert_anteil(self, k: dict, ich: dict, bericht: dict) -> tuple:
        """Schaden in Prozent vom Wingman-Bestwert der Spezialisierung (nur Kills, `bezug`). Wer zu
        lange tot war, hat keine Schaden-Note und zaehlt als `ohne_note`.
        """
        if self._wingman is None or self._wingman.basis is None:
            return None, None, "wingman_aus"
        # Wingman-DPS gibt es nur, wo nachgewiesen ist, wie Wingman rechnet.
        eigen = ich.get("wingman_dps")
        if eigen is None:
            return None, None, "kein_vergleich"
        if noten.zu_lange_tot(
            ich.get("zeit_tot_ms") or 0, bericht.get("dauer_ms") or 0, self._bewertung
        ):
            return None, None, "ohne_note"
        # Die Era folgt dem Spielstand: eine Statistik je Boss, Modus und Build reicht (jede Datei
        # lesen kostete bei 500 Kills ueber 2 s). Ohne Spielstand (0) waehlt das Datum die Era, dann
        # gehoert es in den Schluessel.
        build = k["gw2_build"]
        schluessel = (k["boss_id"], k["modus"], build, None if build else k["start_utc"][:10])
        if schluessel not in self._statistiken:
            laedt = sum(s["status"] == "laedt" for s in self._statistiken.values())
            if laedt >= self._cfg["wingman_abrufe_max"]:
                return None, None, "laedt"
            self._statistiken[schluessel] = self._wingman.statistik(
                k["boss_id"], k["modus"], k["start_utc"], k["gw2_build"]
            )
        stat = self._statistiken[schluessel]
        if stat["status"] == "laedt":
            return None, None, "laedt"
        if stat["status"] != "ok":
            return None, None, "kein_vergleich"
        # Dieselbe Vergleichsgruppe wie die Schaden-Note des Kampfes (staerkerer Block der Spec).
        b = bezug(
            stat["bloecke"],
            ich.get("spez"),
            ich.get("schadensart"),
            self._wingman.kfg["median_min_anteil"],
        )
        if b["grund"]:
            return None, None, "kein_vergleich"
        note = noten.schaden(eigen, b["median"], b["bestwert"], self._bewertung)
        return round(eigen / b["bestwert"] * 100, 1), note and note["stufe"], None

    # ---------------------------------------------------------------- Reihen

    def _bereich(
        self,
        name: str,
        punkte: list[dict],
        zeitraum: dict | None,
        massstab: str | None,
        boss_id: int | None,
        fehlend: Counter,
    ) -> dict:
        """Ein Bereich: Punkte, Monatsmittel, Vergleich der Zeitraeume, Notenstufen fuer Baender."""
        if name == "rolle":
            art, besser, einheit = ROLLE_ART[massstab]
        else:
            art, besser, einheit = name, "niedrig", "punkte"
        return {
            "bereich": name,
            "art": art,
            "besser": besser,
            "einheit": einheit,
            "stufen": self._stufen(art, boss_id),
            "punkte": punkte,
            "monate": _monate(punkte),
            "vergleich": self._vergleich(punkte, zeitraum, besser, einheit),
            "fehlend": dict(fehlend),
        }

    def _kacheln(self, gezaehlt: list[dict], rolle: tuple | None, massstab: str | None) -> dict:
        """Kennzahlen der gewaehlten Rolle: Versuche, Kills, Bestwert, letzte N gegen die N davor.
        `n_jetzt`/`n_vorher` unter `letzte_n` heisst kleine Stichprobe.
        """
        punkte = rolle[0] if rolle else []
        n = self._cfg["letzte_n"]
        werte = [p["wert"] for p in punkte]
        jetzt, vorher = werte[-n:], werte[-2 * n : -n] if len(werte) > n else []
        art, besser, einheit = ROLLE_ART.get(massstab, (None, "hoch", None))
        letzte = None
        if jetzt:
            letzte = {
                "jetzt": round(statistics.fmean(jetzt), 1),
                "n_jetzt": len(jetzt),
                "n_vorher": len(vorher),
                "soll": n,
                **(self._aenderung(vorher, jetzt, besser, einheit) if vorher else {}),
            }
        bester = max(punkte, key=lambda p: p["wert"], default=None)
        return {
            "versuche": len(gezaehlt),
            "kills": sum(bool(k["erfolg"]) for k in gezaehlt),
            "art": art,
            "einheit": einheit,
            "bestwert": bester and {k: bester[k] for k in ("wert", "datum", "kampf_id", "boss_id")},
            "letzte": letzte,
        }

    def _stufen(self, art: str, boss_id: int | None) -> list | None:
        """Notengrenzen [S, A, B, C] fuer die Baender; None, wo es keine feste Skala gibt. Als
        Liste, weil der Server in Mitschau-Daten nur kleingeschriebene Schluessel durchlaesst.
        """
        if art in ("ueberleben", "mechaniken"):
            grenzen = noten.grenzen(art, self._bewertung)
        elif art == "boons":
            # Ueber alle Bosse die normalen Stufen; Slothasor/Xera/Deimos haben eigene.
            grenzen = noten.boon_stufen(self._bewertung, "quickness", boss_id)
        else:
            return None
        return [grenzen[s] for s in ("S", "A", "B", "C")]

    def _vergleich(
        self, punkte: list[dict], zeitraum: dict | None, besser: str, einheit: str
    ) -> dict | None:
        """Mittel jetzt gegen vorher; None bei zu wenigen Kaempfen in einem der Zeitraeume."""
        if zeitraum is None:
            return None
        vorher = [p["wert"] for p in punkte if _im(p, zeitraum["vorher_ab"], zeitraum["jetzt_ab"])]
        jetzt = [p["wert"] for p in punkte if _zeit(p["datum"]) >= zeitraum["jetzt_ab"]]
        mindest = self._cfg["min_kaempfe"]
        if len(vorher) < mindest or len(jetzt) < mindest:
            return None
        return {
            "n_vorher": len(vorher),
            "n_jetzt": len(jetzt),
            **self._aenderung(vorher, jetzt, besser, einheit),
        }

    def _aenderung(
        self, vorher: list[float], jetzt: list[float], besser: str, einheit: str
    ) -> dict:
        """Mittel vorher und jetzt mit Richtung (hoch, runter, gleich) und Wertung."""
        alt, neu = statistics.fmean(vorher), statistics.fmean(jetzt)
        prozent = (neu - alt) / alt * 100 if alt else None
        if einheit == "prozent":
            gleich = abs(neu - alt) < self._cfg["gleich_prozentpunkte"]
        else:
            gleich = neu == alt if prozent is None else abs(prozent) < self._cfg["gleich_prozent"]
        richtung = "gleich" if gleich else ("hoch" if neu > alt else "runter")
        if besser is None:
            wertung = None
        elif gleich:
            wertung = "gleich"
        else:
            wertung = "besser" if (neu > alt) == (besser == "hoch") else "schlechter"
        return {
            "vorher": round(alt, 1),
            "jetzt": round(neu, 1),
            "prozent": None if prozent is None else round(prozent),
            "richtung": richtung,
            "wertung": wertung,
        }

    # ---------------------------------------------------------------- Mechaniken

    def _mechanik_trends(self, kaempfe: list[dict], berichte: dict, zeitraum: dict | None) -> dict:
        """Persoenliche Fehler, die weniger wurden, und die, die bleiben (je hoechstens Top N).
        Verglichen wird die Rate je Kampf in beiden Zeitraeumen; Bosse mit weniger als
        `min_kaempfe` zaehlen als `zu_wenig`.
        """
        leer = {"weniger": [], "bleibt": [], "bosse": 0, "zu_wenig": 0}
        if zeitraum is None:
            return leer
        zahl: dict[tuple, Counter] = defaultdict(Counter)
        kaempfe_je: dict[int, Counter] = defaultdict(Counter)
        modus_je: dict[int, Counter] = defaultdict(Counter)
        for k in kaempfe:
            if _im({"datum": k["start_utc"]}, zeitraum["vorher_ab"], zeitraum["jetzt_ab"]):
                teil = "vorher"
            elif _zeit(k["start_utc"]) >= zeitraum["jetzt_ab"]:
                teil = "jetzt"
            else:
                continue
            kaempfe_je[k["boss_id"]][teil] += 1
            modus_je[k["boss_id"]][k["modus"]] += 1
            b = berichte[k["id"]]
            # Punkte wie in der Mechanik-Note, keine eigene Gewichtung.
            for m, anzahl, punkte in noten.zaehlende_fehler(
                b["ich"]["nr"],
                b["ich"].get("mechaniken") or [],
                b["bericht"].get("episoden") or [],
                katalog.boss(k["boss_id"]),
                self._bewertung,
                b["bericht"].get("wipe_ab_ms"),
            ):
                zahl[(k["boss_id"], m["ei_name"])][teil] += anzahl
                zahl[(k["boss_id"], m["ei_name"])][f"punkte_{teil}"] += punkte
        mindest = self._cfg["min_kaempfe"]
        genug = {b for b, n in kaempfe_je.items() if min(n["vorher"], n["jetzt"]) >= mindest}
        weniger, bleibt = [], []
        for (boss_id, ei_name), z in zahl.items():
            if boss_id not in genug:
                continue
            n = kaempfe_je[boss_id]
            rate_vorher, rate_jetzt = z["vorher"] / n["vorher"], z["jetzt"] / n["jetzt"]
            eintrag = self._mechanik(boss_id, ei_name, modus_je[boss_id], z, n)
            gesunken = (
                rate_vorher > 0
                and (rate_vorher - rate_jetzt) / rate_vorher * 100 >= (self._cfg["gleich_prozent"])
            )
            if gesunken:
                gewicht = z["punkte_vorher"] / z["vorher"]
                weniger.append(((rate_vorher - rate_jetzt) * gewicht, eintrag))
            elif z["jetzt"]:
                bleibt.append((z["punkte_jetzt"] / n["jetzt"], eintrag))
        top = self._cfg["mechaniken_top"]
        return {
            "weniger": [e for _, e in sorted(weniger, key=lambda e: -e[0])[:top]],
            "bleibt": [e for _, e in sorted(bleibt, key=lambda e: -e[0])[:top]],
            "bosse": len(genug),
            "zu_wenig": len(kaempfe_je) - len(genug),
        }

    @staticmethod
    def _mechanik(boss_id: int, ei_name: str, modi: Counter, z: Counter, n: Counter) -> dict:
        """Eine Mechanik fuer die Liste: Kurzname, Original, Zahlen, Sprungziel im Guide."""
        eintrag = katalog.in_boss(katalog.boss(boss_id), ei_name, False)
        modus = modi.most_common(1)[0][0]
        return {
            "boss_id": boss_id,
            "ei_name": ei_name,
            "kurz": katalog.kurzname(eintrag) if eintrag else ei_name,
            "original": eintrag["ei_voll"] if eintrag else ei_name,
            "vorher": z["vorher"],
            "jetzt": z["jetzt"],
            "n_vorher": n["vorher"],
            "n_jetzt": n["jetzt"],
            "neu": z["vorher"] == 0,
            "guide": guides.ziel(boss_id, modus, ei_name),
        }


def _punkt(k: dict, wert: float, stufe: str | None) -> dict:
    return {
        "datum": k["start_utc"],
        "wert": wert,
        "stufe": stufe,
        "kampf_id": k["id"],
        "erfolg": bool(k["erfolg"]),
        "boss_id": k["boss_id"],
    }


def _im(punkt: dict, ab: datetime, bis: datetime) -> bool:
    """Liegt der Punkt in [ab, bis)?"""
    return ab <= _zeit(punkt["datum"]) < bis


def _monate(punkte: list[dict]) -> list[dict]:
    """Mittel je Kalendermonat (`2026-11`), aelteste zuerst."""
    je_monat: dict[str, list[float]] = defaultdict(list)
    for p in punkte:
        je_monat[p["datum"][:7]].append(p["wert"])
    return [
        {"monat": m, "mittel": round(statistics.fmean(w), 1), "anzahl": len(w)}
        for m, w in sorted(je_monat.items())
    ]


def main(argv: list[str] | None = None) -> int:
    """Kommandozeile: Zusammenfassung des Noten-Verlaufs eines Datenordners (ohne Wingman)."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print("Aufruf: python -m raidkompass.verlauf_noten <datenordner> [boss_id]")
        return 2
    ordner = Path(argv[0])
    boss_id = int(argv[1]) if len(argv) > 1 else None
    ergebnis = NotenVerlauf(Datenbank(ordner), ordner).auswerten(boss_id)
    for b in ergebnis["bereiche"]:
        b["punkte"] = len(b["punkte"])
    ergebnis["bosse"] = len(ergebnis["bosse"])
    print(json.dumps(ergebnis, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Anzeigedaten aus der lokalen Datenbank (Kampf, Kampfliste, Verlauf, wartende Logs), ohne
Oberflaeche. Ein fehlender Wert bleibt None und erscheint als Strich, nie als 0. Eine Reihe ist
Boss, Modus, Spezialisierung und Massstab, weil derselbe Chronomancer je nach Abend heilt oder
Boons gibt. Kaempfe ohne Rolle zaehlen als `ohne_rolle`.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from raidkompass import bericht, squad, verlauf
from raidkompass.datenbank import Datenbank
from raidkompass.konfig import konfig_datei
from raidkompass.verlauf import Punkt

_DATEINAME_ZEIT = re.compile(r"(\d{8})-(\d{6})")
_SPALTEN = (
    "k.id, k.boss_id, k.boss_name, k.kategorie, k.modus, k.erfolg, k.start_utc, k.dauer_ms, "
    "k.gw2_build, k.spieler_anzahl, k.healing_daten, w.spezialisierung, w.gruppe, w.boss_dps, "
    "w.boss_schaden, w.squad_anteil, w.quickness_gruppe, w.alacrity_gruppe, "
    "w.konto, w.rolle, w.massstab, r.rolle AS bestaetigt "
)
_VON = (
    "FROM kaempfe k LEFT JOIN eigene_werte w ON w.kampf_id = k.id "
    "LEFT JOIN rollen_bestaetigt r ON r.kampf_id = k.id "
)
# Massstaebe, in denen eine Reihe rechnet; `unklar` und unbekannt (None) zaehlen nie.
REIHEN_MASSSTAEBE = (squad.MASSSTAB_DPS, squad.MASSSTAB_SUPPORT, squad.MASSSTAB_HEILER)


def _wing(boss_id: int, bosse: dict) -> int | None:
    """Wing eines Bosses aus `bosse.json`; None bei Strikes, Fraktalen, Golems, Unbekanntem."""
    return (bosse.get(str(boss_id)) or {}).get("wing")


def _punkt(zeile: dict) -> Punkt:
    """Ein Kampf als Punkt einer Verlaufsreihe (Wert = Boss-DPS)."""
    return Punkt(zeile["start_utc"], zeile["boss_dps"], bool(zeile["erfolg"]), zeile["gw2_build"])


def _grenzen() -> dict:
    """Die Grenzen, die die Oberflaeche in Texten nennt (z. B. "Trend ab 6 Kills")."""
    g = verlauf.grenzen()
    return {k: g[k] for k in ("median_letzte", "trend_ab", "vergleich_min", "trend_gleich_prozent")}


def rolle_und_massstab(db: Datenbank, z: dict, vorschlaege: dict) -> tuple[str | None, str | None]:
    """Wirksame (Rolle, Massstab) eines Kampfes; `vorschlaege` merkt sich je Konto und Spez. Ohne
    Konto (None, None). Huelle um `bericht.wirksame_rolle`.
    """
    if z["konto"] is None:
        return None, None
    schluessel = (z["konto"], z["spezialisierung"])
    if schluessel not in vorschlaege:
        vorschlaege[schluessel] = db.rolle_vorschlag(*schluessel)
    rolle, massstab, _, _ = bericht.wirksame_rolle(
        {"rolle": z["rolle"], "massstab": z["massstab"], "boons": None},
        z["bestaetigt"],
        vorschlaege[schluessel],
    )
    return rolle, massstab


def _kategorie_rang(name: str) -> int:
    """Platz einer Kategorie in der Anzeige (Reihenfolge aus `app.json`, Unbekanntes zuletzt)."""
    reihenfolge = konfig_datei("app.json")["anzeige"]["kategorien"]
    return reihenfolge.index(name) if name in reihenfolge else len(reihenfolge)


class Ansichten:
    """Liest fertige Anzeigedaten aus der Datenbank; hat keinen eigenen Zustand."""

    def __init__(self, db: Datenbank):
        self._db = db
        self._bosse = konfig_datei("bosse.json")["bosse"]
        self._rang = {int(k): i for i, k in enumerate(self._bosse)}

    # ---------------------------------------------------------------- Zeilen

    def _zeilen(self, wo: str, parameter: dict, ende: str = "") -> list[dict]:
        """Kaempfe mit eigenen Werten als dicts; `wo` und `ende` sind feste SQL-Stuecke."""
        with self._db.lesen() as db:
            # Nur feste SQL-Stuecke aus diesem Modul; alle Werte gehen als Parameter.
            sql = f"SELECT {_SPALTEN}{_VON}{wo} {ende}"
            return [dict(z) for z in db.execute(sql, parameter).fetchall()]

    def _reihe(self, boss_id: int, modus: str, spezialisierung: str) -> list[tuple[Punkt, str]]:
        """Alle Kaempfe einer Spezialisierung an Boss und Modus, je mit wirksamem Massstab."""
        zeilen = self._zeilen(
            "WHERE k.boss_id = :b AND k.modus = :m AND w.spezialisierung = :s",
            {"b": boss_id, "m": modus, "s": spezialisierung},
        )
        vorschlaege: dict = {}
        return [(_punkt(z), rolle_und_massstab(self._db, z, vorschlaege)[1]) for z in zeilen]

    # ---------------------------------------------------------------- Kampf

    def kampf(self, kampf_id: int | None = None) -> dict | None:
        """Ein Kampf mit meinen Prozentwerten und dem Verlauf seiner Reihe (None: gibt es nicht).
        Ohne Nummer der neueste Kampf, bei dem ich vorkomme (Startseite).
        """
        zeile = self._db.kampf(kampf_id)
        if zeile is None:
            return None
        kampf = {
            k: zeile[k]
            for k in (
                "id",
                "boss_id",
                "boss_name",
                "kategorie",
                "modus",
                "start_utc",
                "dauer_ms",
                "spieler_anzahl",
                "healing_daten",
            )
        }
        kampf["erfolg"] = bool(zeile["erfolg"])
        kampf["wing"] = _wing(zeile["boss_id"], self._bosse)
        if zeile["konto"] is None:
            return {"kampf": kampf, "werte": None, "verlauf": None, "grenzen": _grenzen()}
        rolle, massstab = rolle_und_massstab(
            self._db, {**zeile, "bestaetigt": self._db.rolle_lesen(kampf["id"])}, {}
        )
        punkte = _nur(
            self._reihe(kampf["boss_id"], kampf["modus"], zeile["spezialisierung"]), massstab
        )
        aktuell = Punkt(zeile["start_utc"], zeile["boss_dps"], kampf["erfolg"], zeile["gw2_build"])
        spieler = zeile["spieler_anzahl"]
        median = verlauf.MedianBasis(punkte, kategorie=zeile["kategorie"])
        basis = median.vor(aktuell)
        werte = {
            "spezialisierung": zeile["spezialisierung"],
            # Die Rolle entscheidet, ob der Anteil am Squad-Schaden ein sinnvoller Vergleich ist.
            "rolle": rolle,
            "massstab": massstab,
            "gruppe": zeile["gruppe"],
            "boss_dps": zeile["boss_dps"],
            "boss_schaden": zeile["boss_schaden"],
            "squad_anteil": zeile["squad_anteil"],
            "fairer_anteil": round(100 / spieler, 3) if spieler > 1 else None,
            "quickness": zeile["quickness_gruppe"],
            "alacrity": zeile["alacrity_gruppe"],
            # Downs/Tode nicht hier: die aus `defenses` sind unzuverlaessig; die Seiten zeigen die
            # aus den Episoden des Kampfberichts (`kampf_bewertung`).
            "gegen_median": median.gegen(aktuell),
            # Die Zahl hinter "gegen_median", damit die Oberflaeche dieselbe Basis ueberall nennt.
            "median_basis": basis[0] if basis else None,
            "median_basis_n": basis[1] if basis else None,
        }
        reihe = verlauf.berechnen(punkte, kategorie=zeile["kategorie"])
        reihe["massstab"] = massstab
        return {"kampf": kampf, "werte": werte, "verlauf": reihe, "grenzen": _grenzen()}

    def letzte(self, anzahl: int) -> list[dict]:
        """Die neuesten Kaempfe (alle, nicht nur meine) fuer die Startseite."""
        zeilen = self._zeilen("", {"n": anzahl}, "ORDER BY k.start_utc DESC, k.id DESC LIMIT :n")
        return [self._liste_zeile(z) for z in zeilen]

    @staticmethod
    def _liste_zeile(
        z: dict, gegen_median: float | None = None, massstab: str | None = None
    ) -> dict:
        """Zeile der Kampfliste; `massstab` "unklar" zaehlt erst nach Bestaetigen im Verlauf."""
        return {
            "id": z["id"],
            "boss_id": z["boss_id"],
            "boss_name": z["boss_name"],
            "modus": z["modus"],
            "erfolg": bool(z["erfolg"]),
            "start_utc": z["start_utc"],
            "dauer_ms": z["dauer_ms"],
            "spezialisierung": z["spezialisierung"],
            "boss_dps": z["boss_dps"],
            "gegen_median": gegen_median,
            "massstab": massstab,
        }

    # ---------------------------------------------------------------- Kampfliste

    def bosse(self, nur_kills: bool = False, punkte_max: int = 0) -> dict:
        """Bosse nach Kategorie und Wing gruppiert, mit Versuchen und Kills. `ergebnisse` sind die
        letzten `punkte_max` Versuche (true = Kill). Einzelne Versuche holt erst `boss_kaempfe`
        beim Aufklappen, nicht alle auf einmal.
        """
        with self._db.lesen() as db:
            zeilen = db.execute(
                "SELECT boss_id, MAX(boss_name) AS name, kategorie, COUNT(*) AS versuche, "
                "SUM(erfolg) AS kills, MAX(start_utc) AS letzter FROM kaempfe "
                "WHERE (:kills = 0 OR erfolg = 1) GROUP BY boss_id, kategorie",
                {"kills": int(nur_kills)},
            ).fetchall()
            letzte = db.execute(
                "SELECT boss_id, kategorie, erfolg FROM (SELECT boss_id, kategorie, erfolg, "
                "start_utc, id, ROW_NUMBER() OVER (PARTITION BY boss_id, kategorie "
                "ORDER BY start_utc DESC, id DESC) AS nr FROM kaempfe "
                "WHERE (:kills = 0 OR erfolg = 1)) WHERE nr <= :n ORDER BY start_utc, id",
                {"kills": int(nur_kills), "n": punkte_max},
            ).fetchall()
        ergebnisse: dict[tuple, list[bool]] = defaultdict(list)
        for z in letzte:
            ergebnisse[(z["boss_id"], z["kategorie"])].append(bool(z["erfolg"]))
        baum: dict[str, dict[int | None, list[dict]]] = defaultdict(lambda: defaultdict(list))
        for z in zeilen:
            baum[z["kategorie"]][_wing(z["boss_id"], self._bosse)].append(
                {
                    "boss_id": z["boss_id"],
                    "name": (self._bosse.get(str(z["boss_id"])) or {}).get("name_de") or z["name"],
                    "versuche": z["versuche"],
                    "kills": z["kills"],
                    "letzter": z["letzter"],
                    "ergebnisse": ergebnisse[(z["boss_id"], z["kategorie"])],
                }
            )
        kategorien = []
        for name in sorted(baum, key=_kategorie_rang):
            wings = []
            for wing in sorted(baum[name], key=lambda w: (w is None, w or 0)):
                liste = sorted(
                    baum[name][wing],
                    key=lambda b: (self._rang.get(b["boss_id"], 10_000), b["name"]),
                )
                wings.append({"wing": wing, "bosse": liste})
            kategorien.append(
                {
                    "name": name,
                    "versuche": sum(b["versuche"] for w in wings for b in w["bosse"]),
                    "wings": wings,
                }
            )
        return {"kategorien": kategorien}

    def boss_kaempfe(self, boss_id: int, nur_kills: bool = False, limit: int = 200) -> dict:
        """Versuche an einem Boss, neueste zuerst, mit Boss-DPS gegen meinen Median. `gesamt` ist
        die Zahl aller passenden Versuche, `zeilen` hoechstens `limit` davon.
        """
        zeilen = self._zeilen("WHERE k.boss_id = :b", {"b": boss_id}, "ORDER BY k.start_utc, k.id")
        vorschlaege: dict = {}
        schluessel = {
            z["id"]: (
                z["modus"],
                z["spezialisierung"],
                rolle_und_massstab(self._db, z, vorschlaege)[1],
            )
            for z in zeilen
        }
        reihen: dict[tuple, list[Punkt]] = defaultdict(list)
        for z in zeilen:
            if z["boss_dps"] is not None and schluessel[z["id"]][2] in REIHEN_MASSSTAEBE:
                reihen[schluessel[z["id"]]].append(_punkt(z))
        patches = verlauf.patches_laden()
        grenzen = verlauf.grenzen()
        basen: dict[tuple, verlauf.MedianBasis] = {}
        ergebnis = []
        for z in zeilen:
            if nur_kills and not z["erfolg"]:
                continue
            median = None
            if z["boss_dps"] is not None and schluessel[z["id"]][2] in REIHEN_MASSSTAEBE:
                reihe = schluessel[z["id"]]
                if reihe not in basen:
                    basen[reihe] = verlauf.MedianBasis(
                        reihen[reihe], patches, z["kategorie"], grenzen
                    )
                median = basen[reihe].gegen(_punkt(z))
            ergebnis.append(self._liste_zeile(z, median, schluessel[z["id"]][2]))
        ergebnis.reverse()
        return {"gesamt": len(ergebnis), "zeilen": ergebnis[:limit]}

    # ---------------------------------------------------------------- Verlauf

    def boss_rang(self, boss: dict) -> tuple:
        """Sortierschluessel eines Bosses (`boss_id`, `name`, `kategorie`) wie in der Bossliste."""
        return (
            _kategorie_rang(boss["kategorie"]),
            self._rang.get(boss["boss_id"], 10_000),
            boss["name"],
        )

    def cache_name(self, kampf_id: int) -> str | None:
        """Dateiname des zwischengespeicherten EI-Ergebnisses eines Kampfes (ohne Ordner)."""
        with self._db.lesen() as db:
            zeile = db.execute(
                "SELECT l.json_datei FROM logs l JOIN kaempfe k ON k.log_id = l.id WHERE k.id = ?",
                (kampf_id,),
            ).fetchone()
        return Path(zeile["json_datei"]).name if zeile and zeile["json_datei"] else None

    # ---------------------------------------------------------------- Warteschlange

    def wartende(self, anzahl: int) -> list[dict]:
        """Die naechsten wartenden Logs (Boss-Ordner, Zeit aus dem Dateinamen), ohne Pfade."""
        with self._db.lesen() as db:
            zeilen = db.execute(
                "SELECT id, pfad, geaendert, prioritaet FROM logs WHERE status = 'wartet' "
                "ORDER BY prioritaet DESC, geaendert DESC, id DESC LIMIT :n",
                {"n": anzahl},
            ).fetchall()
        return [
            {
                "id": z["id"],
                "ordner": Path(z["pfad"]).parent.name,
                "zeit": _zeit_aus_log(z["pfad"], z["geaendert"]),
                "vorgezogen": bool(z["prioritaet"]),
            }
            for z in zeilen
        ]


def _nur(reihe: list[tuple[Punkt, str]], massstab: str | None) -> list[Punkt]:
    """Die Punkte eines Massstabs; bei unklarem oder unbekanntem Massstab keine."""
    if massstab not in REIHEN_MASSSTAEBE:
        return []
    return [p for p, m in reihe if m == massstab]


def _zeit_aus_log(pfad: str, geaendert: float) -> str:
    """Zeit eines Logs als lokaler ISO-Text: aus dem Dateinamen (arcdps), sonst Aenderungszeit."""
    treffer = _DATEINAME_ZEIT.search(Path(pfad).name)
    if treffer:
        try:
            return datetime.strptime("".join(treffer.groups()), "%Y%m%d%H%M%S").isoformat()
        except ValueError:
            pass
    return datetime.fromtimestamp(geaendert).isoformat(timespec="seconds")


def main() -> int:
    """Kommandozeile: druckt die Boss-Uebersicht des Datenordners als JSON."""
    from raidkompass import konfig

    db = Datenbank(konfig.laden().daten_ordner)
    print(json.dumps(Ansichten(db).bosse(), ensure_ascii=False, indent=1)[:3000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

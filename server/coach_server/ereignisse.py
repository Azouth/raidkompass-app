"""Ereignisse pruefen, in einem Takt sammeln und speichern, fuer die Zeitleiste abfragen.

`schema/ereignisse.json` ist die einzige Quelle. Der Server nimmt nur Arten mit `von: app` an und
verwirft alles andere. Die Quittung geht erst nach dem Speichern an die App.
"""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

from coach_server.dienste import Dienste
from coach_server.eingabe import text_bereinigen
from coach_server.entscheidungen import art_erlaubt, stufen
from coach_server.uhr import text_zeit, zeit_text

SCHEMA_PFAD = Path(__file__).with_name("schema") / "ereignisse.json"
# Arten, die in der Karte des Leitstands stehen (Einfuehrung, letzter Fehler): Nach dem Speichern
# bekommt der Leitstand die ganze neue Karte, damit er nichts selbst zusammenrechnet.
KARTEN_ARTEN = frozenset({"assistent", "fehler"})


class Schema:
    """Das geladene Ereignis-Schema."""

    def __init__(self, pfad: str | Path = SCHEMA_PFAD):
        self.daten = json.loads(Path(pfad).read_text(encoding="utf-8"))
        self.arten: dict = self.daten["arten"]
        self.entfernt: list[str] = self.daten["entfernt"]

    def pruefen(self, art: object, sv: object, daten: object, von: str = "app") -> dict | None:
        """Gibt die bereinigten Daten zurueck oder None, wenn Art, `sv` oder ein Wert nicht passt.

        Felder ausserhalb des Schemas fallen weg. Fehlende Felder sind erlaubt.
        """
        beschreibung = self.arten.get(art) if isinstance(art, str) else None
        if beschreibung is None or beschreibung["von"] != von:
            return None
        if isinstance(sv, bool) or sv not in beschreibung["sv"] or not isinstance(daten, dict):
            return None
        sauber = {}
        for name, feld in beschreibung["felder"].items():
            if name not in daten:
                continue
            wert = _feld_pruefen(feld, daten[name])
            if wert is None:
                return None
            sauber[name] = wert[0]
        return sauber


def _feld_pruefen(feld: dict, wert: object) -> tuple | None:
    """Prueft einen Wert gegen die Feldbeschreibung; ein 1-Tupel mit dem Wert oder None."""
    typ = feld["typ"]
    if typ == "text":
        return (text_bereinigen(wert, feld["max"]),) if isinstance(wert, str) else None
    if typ == "zahl":
        if isinstance(wert, bool) or not isinstance(wert, int | float):
            return None
        return (wert,) if feld["min"] <= wert <= feld["max"] else None
    if typ == "ja_nein":
        return (wert,) if isinstance(wert, bool) else None
    if typ == "wahl":
        return (wert,) if wert in feld["werte"] else None
    if typ == "liste":
        if not isinstance(wert, list) or len(wert) > feld["max"]:
            return None
        if not all(isinstance(e, str) and 0 < len(e) <= feld["text_max"] for e in wert):
            return None
        sauber = [text_bereinigen(e, feld["text_max"]) for e in wert]
        return (sauber,) if all(sauber) else None
    return None


class Ereignisse:
    """Annahme, Speichern und Abfragen der Ereignisse."""

    def __init__(self, d: Dienste, schema: Schema | None = None):
        self._d = d
        self.schema = schema or Schema()
        self._puffer: list[dict] = []
        self._quittungen: list[tuple] = []

    def annehmen(
        self, mitglied_id: int, geraet: str, liste: object, verbindung
    ) -> tuple[int, int, bool]:
        """Prueft Ereignisse aus dem Netz und legt gueltige in den Puffer; gibt (hoechste Nummer,
        Zahl verworfener, ob gepuffert wird) zurueck. Ohne Puffer sendet der Aufrufer die
        Quittung sofort.
        """
        grenzen = self._d.betrieb["grenzen"]
        jetzt = self._d.uhr.jetzt()
        bis_nr, verworfen, gueltig = 0, 0, []
        for eintrag in liste if isinstance(liste, list) else []:
            nr = eintrag.get("nr") if isinstance(eintrag, dict) else None
            if isinstance(nr, bool) or not isinstance(nr, int) or nr < 0:
                verworfen += 1
                continue
            bis_nr = max(bis_nr, nr)
            daten = self.schema.pruefen(eintrag.get("art"), eintrag.get("sv"), eintrag.get("daten"))
            if daten is None or len(json.dumps(daten)) > grenzen["daten_kb"] * 1024:
                verworfen += 1
                continue
            zeit = text_zeit(eintrag.get("zeit")) or jetzt
            zeit = min(zeit, jetzt + timedelta(minutes=1))
            gueltig.append(
                {
                    "mitglied_id": mitglied_id,
                    "geraet": geraet,
                    "nr": nr,
                    "zeit": zeit_text(zeit),
                    "art": eintrag["art"],
                    "sv": eintrag["sv"],
                    "daten": daten,
                }
            )
        self._puffer.extend(gueltig)
        if gueltig:
            self._quittungen.append((verbindung, bis_nr, verworfen))
        return bis_nr, verworfen, bool(gueltig)

    async def schreiben(self) -> int:
        """Schreibt den Puffer in einer Transaktion, meldet Neues den Admins, quittiert."""
        puffer, quittungen = self._puffer, self._quittungen
        self._puffer, self._quittungen = [], []
        neue = []
        if puffer:
            jetzt = zeit_text(self._d.uhr.jetzt())
            with self._d.db.verbinden() as c:
                wirksam: dict[int, dict] = {}
                for e in puffer:
                    # Der Puffer haelt nur Ereignisse der App. Ohne die Stufe der Art werden sie
                    # quittiert, aber nicht gespeichert: Gurt fuer alte Apps, die alles senden.
                    mid = e["mitglied_id"]
                    if mid not in wirksam:
                        wirksam[mid] = stufen(c, mid)
                    if not art_erlaubt(self._d, wirksam[mid], e["art"]):
                        continue
                    lauf = c.execute(
                        "INSERT OR IGNORE INTO ereignisse (mitglied_id, geraet, nr, zeit, "
                        "empfangen, art, sv, daten) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            e["mitglied_id"],
                            e["geraet"],
                            e["nr"],
                            e["zeit"],
                            jetzt,
                            e["art"],
                            e["sv"],
                            json.dumps(e["daten"]),
                        ),
                    )
                    if lauf.rowcount:
                        neue.append({**e, "id": lauf.lastrowid})
        for verbindung, bis_nr, verworfen in quittungen:
            await verbindung.senden(
                {"v": 1, "typ": "quittung", "bis_nr": bis_nr, "verworfen": verworfen}
            )
        for e in neue:
            await self._d.live.ereignis_an_admins(e)
        for mitglied_id in sorted({e["mitglied_id"] for e in neue if e["art"] in KARTEN_ARTEN}):
            await self._d.live.mitglied_geaendert(mitglied_id)
        return len(neue)

    async def server_ereignis(self, mitglied_id: int, art: str, daten: dict | None = None) -> None:
        """Schreibt sofort ein Server-Ereignis (Anmeldung, Admin, Ticket) und meldet es Admins."""
        sauber = self.schema.pruefen(art, 1, daten or {}, von="server")
        if sauber is None:
            raise ValueError(f"Ereignis {art!r} passt nicht zum Schema")
        jetzt = zeit_text(self._d.uhr.jetzt())
        with self._d.db.verbinden() as c:
            lauf = c.execute(
                "INSERT INTO ereignisse (mitglied_id, geraet, nr, zeit, empfangen, art, sv, daten) "
                "VALUES (?, '', NULL, ?, ?, ?, 1, ?)",
                (mitglied_id, jetzt, jetzt, art, json.dumps(sauber)),
            )
        await self._d.live.ereignis_an_admins(
            {
                "id": lauf.lastrowid,
                "mitglied_id": mitglied_id,
                "zeit": jetzt,
                "art": art,
                "sv": 1,
                "daten": sauber,
            }
        )

    def abfragen(
        self,
        mitglied_id: int | None = None,
        art: str | None = None,
        seit: str | None = None,
        seite: int = 0,
    ) -> dict:
        """Zeitleiste, neueste zuerst, seitenweise; alle Filter sind freiwillig."""
        filter_ = (mitglied_id, mitglied_id, art or None, art or None, seit or None, seit or None)
        groesse = self._d.betrieb["ereignisse_seite"]
        seite = max(0, seite)
        with self._d.db.verbinden() as c:
            gesamt = c.execute(
                "SELECT COUNT(*) FROM ereignisse WHERE (? IS NULL OR mitglied_id = ?) "
                "AND (? IS NULL OR art = ?) AND (? IS NULL OR zeit >= ?)",
                filter_,
            ).fetchone()[0]
            zeilen = c.execute(
                "SELECT id, mitglied_id, zeit, art, sv, daten FROM ereignisse WHERE "
                "(? IS NULL OR mitglied_id = ?) AND (? IS NULL OR art = ?) AND (? IS NULL OR "
                "zeit >= ?) "
                "ORDER BY zeit DESC, id DESC LIMIT ? OFFSET ?",
                (*filter_, groesse, seite * groesse),
            ).fetchall()
        eintraege = [{**dict(z), "daten": json.loads(z["daten"])} for z in zeilen]
        return {"eintraege": eintraege, "gesamt": gesamt, "seite": seite}

    def bereinigen(self) -> int:
        """Loescht Ereignisse, die aelter sind als die Aufbewahrungsfrist (30 Tage), und alle
        Ereignisse entfernter Arten: Sie gehoeren zu keiner Stufe mehr, darum loeschte sie
        sonst auch ein Nein nicht.
        """
        grenze = zeit_text(
            self._d.uhr.jetzt() - timedelta(days=self._d.betrieb["aufbewahrung_tage"])
        )
        with self._d.db.verbinden() as c:
            alt = c.execute("DELETE FROM ereignisse WHERE empfangen < ?", (grenze,)).rowcount
            weg = c.executemany(
                "DELETE FROM ereignisse WHERE art = ?", [(art,) for art in self.schema.entfernt]
            ).rowcount
            return alt + weg

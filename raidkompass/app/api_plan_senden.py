"""Den Lead-Plan zur Gruppe schicken: "An Gruppe senden" mit Texten nach der Warnung, mit "Gruppe
schaut mit" `plan_sofort` ohne Texte. Jeder Auftrag haelt Konto, Gilde und Abend fest und bricht
bei Wechsel ab. Nach 409 wird nur wiederholt, wenn nichts Fremdes geaendert wurde, sonst
`konflikt`.
"""

from __future__ import annotations

import threading
import time

from kern.ui.api_basis import fehler_abfangen

from raidkompass import lead_plan
from raidkompass.app import plan_datei, plan_lage
from raidkompass.app.api_guides import boss_namen
from raidkompass.app.api_lead import KEIN_LEAD
from raidkompass.app.plan_datei import eigene_lesen
from raidkompass.app.stufen import textversionen

# Fehler des Servers, die Sofort-Senden als eigenen Grund nennt (die Leiste sagt dazu einen Satz).
SOFORT_GRUND = {"recht_pausiert": "pause", "bestaetigung_fehlt": "bestaetigung_fehlt"}
# Gruende, die die Leiste schon vor dem ersten Strich nennt, solange "Gruppe schaut mit" an ist.
SOFORT_ANZEIGE = ("pause", "bestaetigung_fehlt", *plan_lage.GILDE_SPERREN)


class PlanSendenApi:
    """Mixin; die nutzende Klasse setzt `_betrieb`, `_konfig` und hat `_ist_lead`."""

    # Je App laeuft nur ein Schreibvorgang zum Server gleichzeitig (Knopf und Sofort): ein spaeter
    # Sofort-Auftrag darf keine eben gesendete neuere Fassung ueberschreiben.
    _senden_sperre = threading.Lock()

    def _eigener_abend(self) -> dict | None:
        return self._betrieb.abend.eigener()

    def _auftrag(self, abend_id: object) -> tuple:
        """Konto, aktive Gilde und Abend, an die ein Sendeauftrag gebunden ist."""
        mitglied = self._betrieb.zugang.stand().get("mitglied") or {}
        return mitglied.get("id"), mitglied.get("gilde"), abend_id

    def _auftrag_gilt(self, auftrag: tuple) -> bool:
        """Ob Konto, Gilde und eigener laufender Abend noch die des Auftrags sind."""
        eigener = self._eigener_abend()
        return eigener is not None and self._auftrag(eigener.get("id")) == auftrag

    def _gilde_sperre(self, art: str) -> str | None:
        """Sperrgrund der aktiven Gilde fuer `art` (`plan_lage.gilde_sperre`) oder None."""
        return plan_lage.gilde_sperre(self._betrieb.zugang.stand().get("mitglied") or {}, art)

    def _offene(self) -> list[tuple[str, str, dict]]:
        """(slug, modus, Lage) fuer jeden Boss und Modus mit ungesendeten Aenderungen."""
        datei, _ = eigene_lesen(self._konfig.daten_ordner)
        return plan_lage.offene(datei, self._betrieb.abend.gesendet())

    @fehler_abfangen
    def plan_ungesendet(self) -> dict:
        """Was noch nicht bei der Gruppe ist, ueber alle Bosse: Zahlen je Boss, Textzahl,
        `bestaetigt`, `pause` und `sperre` (Grund der Gilde oder None).
        """
        if not self._ist_lead():
            return dict(KEIN_LEAD)
        kopie = self._betrieb.abend.gesendet() if self._eigener_abend() else None
        datei, _ = eigene_lesen(self._konfig.daten_ordner)
        return {
            "abend": self._eigener_abend() is not None,
            "abend_bereit": kopie is not None,
            **plan_lage.ungesendet_zahlen(self._offene(), boss_namen()),
            "texte": plan_lage.texte_zahl(datei),
            "bestaetigt": bool(kopie and kopie["bestaetigt"]),
            "pause": self._senden_pause(),
            "sperre": self._gilde_sperre("senden"),
        }

    def _senden_pause(self) -> dict | None:
        """Pause des Senderechts (`plan_lage.senden_pause`); `/v1/hello` fragt die App nach jedem
        Glocken-Anstoss neu."""
        mitglied = self._betrieb.zugang.stand().get("mitglied") or {}
        return plan_lage.senden_pause(mitglied, time.time())

    def _lage(self, slug: str, modus: str, abend_id: int) -> tuple[dict | None, dict]:
        """Gesendete Kopie des Abends `abend_id` (None ohne oder wenn er nicht mehr der eigene
        ist) und die Lage fuer Boss und Modus."""
        eigener = self._eigener_abend()
        kopie = (
            self._betrieb.abend.gesendet() if eigener and eigener.get("id") == abend_id else None
        )
        if kopie is not None and kopie.get("abend_id", abend_id) != abend_id:
            kopie = None
        datei, _ = eigene_lesen(self._konfig.daten_ordner)
        entwurf = datei["bosse"].get(slug, {}).get(modus) or lead_plan.leer()
        return kopie, plan_lage.senden_lage(entwurf, kopie, slug, modus)

    def _senden(
        self, slug: str, modus: str, plan: dict, version: int | None, basis: int, abend_id: int
    ) -> dict:
        """Ein Boss und Modus hinaus an den Abend `abend_id`; ein leerer Plan loescht auf dem
        Server. Bei `veraltet` holt die App die Kopie neu, bei Pause fragt sie `/v1/hello` neu.
        """
        inhalt = None if lead_plan.ist_leer(plan) else lead_plan.kompakt(plan)
        antwort = self._betrieb.abend.plan_senden(
            slug, modus, inhalt, version, basis, abend_id=abend_id
        )
        if antwort.get("fehler") == "recht_pausiert":
            self._betrieb.zugang.markieren()
        if antwort.get("fehler") == "veraltet":
            self._betrieb.abend.plan_auffrischen(warten=True)
        return antwort

    def _boss_senden(self, slug: str, modus: str, bestaetigt: bool, auftrag: tuple) -> dict:
        """Knopf "An Gruppe senden" fuer einen Boss und Modus. Bei 409 `veraltet` rechnet die App
        mit der neuen Kopie und sendet einmal erneut, sonst `plan_veraltet`; gilt `auftrag` nicht
        mehr: `wechsel`.
        """
        version = textversionen()["notizen_senden"] if bestaetigt else None
        for _ in range(2):
            if not self._auftrag_gilt(auftrag):
                return {"fehler": "wechsel"}
            kopie, lage = self._lage(slug, modus, auftrag[2])
            if kopie is None:
                return {"fehler": "kein_abend"}
            if not lage["zahl"]:
                return {"ok": True, "gesendet": 0}
            antwort = self._senden(
                slug, modus, lage["raus"], version, kopie["plan_version"], auftrag[2]
            )
            if antwort.get("fehler") != "veraltet":
                return antwort if "fehler" in antwort else {"ok": True, "gesendet": lage["zahl"]}
        return {"fehler": "plan_veraltet"}

    def _senden_erlaubt(self, bestaetigt: object) -> dict | None:
        """Fehler vor dem Senden mit dem Knopf (ohne Netz) oder None."""
        if not isinstance(bestaetigt, bool):
            return {"fehler": "ungueltig"}
        sperre = self._gilde_sperre("senden")
        if sperre:
            return {"fehler": sperre}
        kopie = self._betrieb.abend.gesendet() if self._eigener_abend() else None
        if kopie is None:
            return {"fehler": "kein_abend"}
        if not kopie["bestaetigt"] and not bestaetigt:
            return {"fehler": "bestaetigung_fehlt"}
        return None

    @fehler_abfangen
    def plan_senden(self, slug: str, modus: str, bestaetigt: bool) -> dict:
        """Sendet den Entwurf eines Bosses an die Gruppe des eigenen Abends. Vor dem ersten Senden
        eines Abends muss die Seite die Warnung zeigen und mit `bestaetigt` True wiederkommen,
        sonst `bestaetigung_fehlt`.
        """
        if not self._ist_lead():
            return dict(KEIN_LEAD)
        if not lead_plan.slug_gueltig(slug) or not lead_plan.modus_gueltig(modus):
            return {"fehler": "ungueltig"}
        with self._senden_sperre:
            fehler = self._senden_erlaubt(bestaetigt)
            if fehler:
                return fehler
            auftrag = self._auftrag((self._eigener_abend() or {}).get("id"))
            return self._boss_senden(slug, modus, bestaetigt, auftrag)

    @fehler_abfangen
    def plan_alle_senden(self, bestaetigt: bool) -> dict:
        """Sendet alle Bosse mit Aenderungen; haelt beim ersten Fehler an ({fehler, gesendet})."""
        if not self._ist_lead():
            return dict(KEIN_LEAD)
        with self._senden_sperre:
            fehler = self._senden_erlaubt(bestaetigt)
            if fehler:
                return fehler
            auftrag = self._auftrag((self._eigener_abend() or {}).get("id"))
            gesendet = 0
            for slug, modus, _ in self._offene():
                antwort = self._boss_senden(slug, modus, bestaetigt, auftrag)
                if "fehler" in antwort:
                    return {**antwort, "gesendet": gesendet}
                gesendet += antwort["gesendet"]
            return {"ok": True, "gesendet": gesendet}

    @fehler_abfangen
    def plan_sofort(self, slug: str, modus: str, abend_id: int) -> dict:
        """Mit "Gruppe schaut mit": Zeichnungen und Marker gehen ohne Knopf hinaus, Texte nie. Nur
        fuer den Lead mit laufendem Abend, bestaetigter Warnung, ohne Pause und Sperre.
        `konflikt`: jemand anders hat den Plan geaendert.
        """
        if not self._ist_lead():
            return dict(KEIN_LEAD)
        if not lead_plan.slug_gueltig(slug) or not lead_plan.modus_gueltig(modus):
            return {"fehler": "ungueltig"}
        if not isinstance(abend_id, int) or isinstance(abend_id, bool):
            return {"fehler": "ungueltig"}
        with self._senden_sperre:
            grund = self._sofort_hindernis(abend_id)
            if grund:
                return {"ok": False, "grund": grund}
            antwort = self._sofort_senden(slug, modus, self._auftrag(abend_id))
        if "grund" in antwort:
            return {"ok": False, "grund": antwort["grund"]}
        if "fehler" in antwort:
            return {"ok": False, "grund": SOFORT_GRUND.get(antwort["fehler"], antwort["fehler"])}
        return {"ok": True, "gesendet": antwort["gesendet"]}

    def _sofort_senden(self, slug: str, modus: str, auftrag: tuple) -> dict:
        """Sendet die Sofort-Fassung. Nach 409 einmal neu, wenn nur die Version weiter war; sonst
        `konflikt`, weil der Entwurf fremde Aenderungen als eigene Loeschungen senden wuerde.
        """
        basis = None
        antwort: dict = {}
        for versuch in range(2):
            if not self._auftrag_gilt(auftrag):
                return {"grund": "wechsel"}
            kopie, lage = self._lage(slug, modus, auftrag[2])
            if kopie is None:
                return {"grund": "kein_abend"}
            if versuch and not plan_lage.gleich(lage["gesendet"], basis):
                return {"grund": "konflikt"}
            basis = lage["gesendet"]
            fassung = plan_lage.sofort_fassung(lage["raus"], lage["gesendet"])
            if plan_lage.gleich(fassung, lage["gesendet"]):
                return {"gesendet": 0}
            antwort = self._senden(slug, modus, fassung, None, kopie["plan_version"], auftrag[2])
            if antwort.get("fehler") != "veraltet":
                break
        return antwort if "fehler" in antwort else {"gesendet": 1}

    @fehler_abfangen
    def plan_gruppe_laden(self, slug: str, modus: str, abend_id: int) -> dict:
        """Nach `konflikt`: Zeichnungen und Marker dieses Bosses werden die der Gruppe. Notizen und
        Marker-Beschriftungen bleiben (Texte gehen nie live hinaus).
        """
        if not self._ist_lead():
            return dict(KEIN_LEAD)
        if not lead_plan.slug_gueltig(slug) or not lead_plan.modus_gueltig(modus):
            return {"fehler": "ungueltig"}
        if not isinstance(abend_id, int) or isinstance(abend_id, bool):
            return {"fehler": "ungueltig"}
        self._betrieb.abend.plan_auffrischen(warten=True)
        kopie, lage = self._lage(slug, modus, abend_id)
        if kopie is None:
            return {"ok": False, "grund": "wechsel"}
        gruppe = lage["gesendet"] or lead_plan.leer()
        auftrag = self._auftrag(abend_id)

        def einsetzen(datei: dict) -> dict:
            entwurf = datei["bosse"].get(slug, {}).get(modus) or lead_plan.leer()
            texte = {m["id"]: m["text"] for m in entwurf["marker"]}
            neu = {
                **entwurf,
                "zeichnungen": gruppe["zeichnungen"],
                "marker": [{**m, "text": texte.get(m["id"], m["text"])} for m in gruppe["marker"]],
            }
            modi = datei["bosse"].setdefault(slug, {})
            if lead_plan.ist_leer(neu):
                modi.pop(modus, None)
            else:
                modi[modus] = neu
            if not modi:
                datei["bosse"].pop(slug)
            return datei

        def gilt(_: dict) -> str | None:
            return None if self._auftrag_gilt(auftrag) else "wechsel"

        antwort = plan_datei.aendern(
            self._konfig.daten_ordner, plan_datei.EIGENE, einsetzen, bedingung=gilt
        )
        return {"ok": True} if antwort.get("ok") else antwort

    def _sofort_lage(self, eigener: dict | None) -> dict:
        """Fuer die Leiste: `live` nur, wenn Sofort-Senden jetzt ginge, und `sofort_grund`, wenn
        "Gruppe schaut mit" an ist, Sofort aber ruht (Pause, Warnung noch nicht bestaetigt,
        Sperre der Gilde); dieselbe Pruefung wie `plan_sofort`.
        """
        grund = self._sofort_hindernis(eigener["id"]) if eigener else "kein_abend"
        return {"live": grund is None, "sofort_grund": grund if grund in SOFORT_ANZEIGE else None}

    def _sofort_hindernis(self, abend_id: int) -> str | None:
        """Warum Sofort-Senden gerade ruht, oder None."""
        eigener = self._eigener_abend()
        if eigener is None:
            return "kein_abend"
        if eigener.get("id") != abend_id:
            return "wechsel"
        if not self._betrieb.mitschau.an():
            return "aus"
        sperre = self._gilde_sperre("sofort")
        if sperre:
            return sperre
        if self._senden_pause() is not None:
            return "pause"
        kopie = self._betrieb.abend.gesendet()
        if kopie is None:
            return "kein_abend"
        return None if kopie["bestaetigt"] else "bestaetigung_fehlt"

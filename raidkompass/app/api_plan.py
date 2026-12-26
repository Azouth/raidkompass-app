"""Bruecke fuer den Lead-Plan. Der Entwurf liegt als Datei auf dem PC (`plan_datei.py`) und geht nur
mit "An Gruppe senden" zur Gruppe; was hinausgeht, rechnet `plan_lage.py`. Ob jemand Lead ist,
entscheidet Python (`LeadApi._ist_lead`), nie die Seite. Export und Import:
`api_plan_austausch.py`.
"""

from __future__ import annotations

import re

from kern.ui.api_basis import fehler_abfangen

from raidkompass import guide_ansicht, guides, lead_plan, lead_plan_meldung
from raidkompass.app import plan_datei, plan_lage
from raidkompass.app.api_guides import MELDUNGEN_MAX
from raidkompass.app.api_lead import KEIN_LEAD
from raidkompass.app.api_plan_austausch import PlanAustauschApi
from raidkompass.app.api_plan_senden import PlanSendenApi
from raidkompass.app.plan_datei import eigene_lesen
from raidkompass.app.server_verbindung import ServerNichtErreichbar

KENNUNG = re.compile("[0-9a-f]{64}")  # `lead_plan_meldung.kennung`, wie der Server sie prueft
KEIN_PLAN = {"quelle": None, "plan": None, "ohne_platz": [], "bearbeiten": False}
# Grenzen, die die Seite fuer Zaehler, Saetze und Zeitgeber braucht (aus konfig/lead_plan.json).
SEITEN_REGELN = (
    "marker_max",
    "marker_text_max",
    "notiz_max",
    "notizen_max",
    "zeichen",
    "buendeln_ms",
    "abfrage_s",
    "aktualisiert_ms",
    "zeichnungen_max",
    "punkte_max",
    "nr_max",
    "zeichnung_arten",
    "farben",
    "stift",
)


def anker_im_guide(slug: str, modus: str) -> dict[str, set[str]] | None:
    """Anker, die der Guide im Modus hat (wie die Seite sie zeigt); None ohne Guide."""
    try:
        inhalt = guides.laden(slug)
    except KeyError:
        return None
    ansicht = guide_ansicht.bauen(inhalt, guide_ansicht.katalog_texte(inhalt), guides.regeln())
    rollen = ansicht["rollen"]
    mechaniken = ansicht["mechaniken"]
    # Rotationsgruppen sind auch Rollen, die die Seite waehlen kann (`zustandPruefen` in guide.js).
    gruppen = {(r.get("rotation") or {}).get("gruppe") for r in rollen} - {None}
    return {
        "boss": {"boss"},
        "schritt": {s["id"] for s in ansicht["modi"].get(modus, [])},
        "rolle": {r["id"] for r in rollen} | gruppen,
        "mechanik": {m["schluessel"] for m in mechaniken if m.get("schluessel")},
        "ei_name": {m["log"] for m in mechaniken if m.get("log")},
    }


# Fehler, nach denen vom Plan nichts Brauchbares uebrig ist (kein Objekt, falsches Format, keine
# Liste, zu gross): dann wird nichts gespeichert. Alle anderen betreffen einzelne Eintraege.
GANZER_PLAN = {"plan", "format", "liste", "inhalt_max_kb"}


class PlanApi(PlanAustauschApi, PlanSendenApi):
    """Mixin; die nutzende Klasse setzt `_betrieb`, `_konfig`, `_fenster` und hat `_ist_lead`."""

    def _plan_regeln(self) -> dict:
        r = lead_plan.regeln()
        return {k: r[k] for k in SEITEN_REGELN}

    @fehler_abfangen
    def plan_fuer_guide(self, slug: str, modus: str) -> dict:
        """Was der Guide zeigt: eigener Plan (Lead), Plan des gewaehlten Abends, uebernommener Plan
        (Mitglieder) oder nichts. `regeln` steht immer dabei, damit ein neuer Abend ohne Neuladen
        erscheint.
        """
        if not lead_plan.slug_gueltig(slug) or not lead_plan.modus_gueltig(modus):
            return {"fehler": "ungueltig"}
        stand = self._betrieb.abend
        eigener = self._eigener_abend() if self._ist_lead() else None
        gewaehlt = stand.gewaehlt()
        fremd = gewaehlt is not None and (eigener is None or gewaehlt != eigener.get("id"))
        if self._ist_lead() and not fremd:
            return self._eigener_plan(slug, modus, eigener)
        abend = next((a for a in stand.liste() if a.get("id") == gewaehlt), None)
        if abend is not None:
            stand.plan_auffrischen()
        roh = stand.plan(slug, modus) if abend is not None else None
        kopie = None if self._ist_lead() else self._uebernommen(slug)
        if roh is None:
            if kopie is None or modus not in kopie["modi"]:
                return {**KEIN_PLAN, "regeln": self._plan_regeln()}
            plan = kopie["modi"][modus]
            return {
                **KEIN_PLAN,
                "quelle": "uebernommen",
                "lead_name": kopie["herkunft"]["lead"],
                "herkunft": kopie["herkunft"],
                "melden": None,
                "plan": plan,
                "ohne_platz": self._ohne_platz(plan, slug, modus),
                "regeln": self._plan_regeln(),
            }
        plan = lead_plan.pruefen(roh, streng=False)[0]
        gleich = kopie is not None and kopie["herkunft"]["abend"] == gewaehlt
        return {
            "quelle": "abend",
            "lead_name": abend.get("lead_name"),
            "abend_id": gewaehlt,
            "version": abend.get("plan_version"),
            "bearbeiten": False,
            # Je meldbarem Eintrag die Kennung der Fassung, die die Seite zeigt.
            "melden": {
                "nur_betreiber": stand.nur_betreiber(),
                "kennungen": lead_plan_meldung.kennungen(plan),
            },
            "uebernommen_version": kopie["herkunft"]["version"] if gleich else None,
            # Ein Lead uebernimmt in seinen Entwurf, ein Mitglied in eine Kopie (Knopftext).
            "uebernehmen": "entwurf" if self._ist_lead() else "kopie",
            "plan": plan,
            "ohne_platz": self._ohne_platz(plan, slug, modus),
            "regeln": self._plan_regeln(),
        }

    def _uebernommen(self, slug: str) -> dict | None:
        """Uebernommene Kopie eines Bosses ({herkunft, modi}), nur die des angemeldeten Kontos."""
        konto = self._konto()
        if not isinstance(konto, int):
            return None
        datei, _ = plan_datei.lesen(self._konfig.daten_ordner, plan_datei.uebernommen(konto))
        boss = datei["bosse"].get(slug)
        return boss if boss is not None and boss["herkunft"]["konto"] == konto else None

    def _eigener_plan(self, slug: str, modus: str, eigener: dict | None) -> dict:
        datei, kaputt = eigene_lesen(self._konfig.daten_ordner)
        plan = datei["bosse"].get(slug, {}).get(modus) or lead_plan.leer()
        kopie = self._betrieb.abend.gesendet() if eigener else None
        lage = plan_lage.senden_lage(plan, kopie, slug, modus)
        del lage["raus"], lage["gesendet"]
        return {
            "senden": {
                **lage,
                "bestaetigt": bool(kopie and kopie["bestaetigt"]),
                "pause": self._senden_pause(),
                "abend_bereit": kopie is not None,
                # "Gruppe schaut mit": `live` nur, wenn `plan_sofort` jetzt senden wuerde, sonst
                # nennt `sofort_grund` den Grund.
                **self._sofort_lage(eigener),
            },
            "quelle": "eigen",
            "lead_name": None,
            "abend_id": eigener.get("id") if eigener else None,
            "version": eigener.get("plan_version") if eigener else None,
            "bearbeiten": True,
            "abend_laeuft": eigener is not None,
            "plan": plan,
            "ohne_platz": self._ohne_platz(plan, slug, modus),
            "regeln": self._plan_regeln(),
            "meldung": "datei_kaputt" if kaputt else None,
        }

    @staticmethod
    def _ohne_platz(plan: dict, slug: str, modus: str) -> list[dict]:
        anker = anker_im_guide(slug, modus)
        return plan_lage.ohne_platz(plan, anker) if anker is not None else list(plan["notizen"])

    @fehler_abfangen
    def plan_speichern(self, slug: str, modus: str, inhalt: dict | None) -> dict:
        """Speichert den Entwurf eines Bosses auf dem PC (None oder leer: loeschen); nur Leads und
        Admins. Zur Gruppe geht nichts. Ungueltige Eintraege werden verworfen und gemeldet, sonst
        schluege jedes Speichern fehl.
        """
        if not self._ist_lead():
            return dict(KEIN_LEAD)
        if not lead_plan.slug_gueltig(slug) or not lead_plan.modus_gueltig(modus):
            return {"fehler": "ungueltig"}
        plan, fehler = None, []
        if inhalt is not None:
            plan, fehler = lead_plan.pruefen(inhalt, streng=False)
            if set(fehler) & GANZER_PLAN:
                return {"fehler": "ungueltig", "meldungen": fehler[:MELDUNGEN_MAX]}

        def einsetzen(datei: dict) -> dict:
            modi = datei["bosse"].setdefault(slug, {})
            if plan is None or lead_plan.ist_leer(plan):
                modi.pop(modus, None)
            else:
                modi[modus] = plan
            if not modi:
                datei["bosse"].pop(slug)
            return datei

        antwort = plan_datei.aendern(self._konfig.daten_ordner, plan_datei.EIGENE, einsetzen)
        if not antwort.get("ok"):
            return antwort
        if fehler:
            return {"ok": True, "verworfen": fehler[:MELDUNGEN_MAX], "plan": plan}
        return {"ok": True}

    @fehler_abfangen
    def notiz_melden(
        self,
        slug: str,
        modus: str,
        art: str,
        eintrag_id: str,
        grund: str,
        text: str,
        abend_id: object = None,
        fassung: object = None,
    ) -> dict:
        """Meldet eine gesendete Notiz, Marker-Beschriftung oder Mechanik-Zeichnung des gewaehlten,
        fremden Abends. Der Dialog bindet Abend und Fassung; bei Wechsel oder neuer Fassung geht
        nichts hinaus.
        """
        gruende = ("name", "beleidigend", "anderes")
        if not lead_plan.slug_gueltig(slug) or not lead_plan.modus_gueltig(modus):
            return {"fehler": "ungueltig"}
        if art not in ("notiz", "marker", "zeichnung") or not lead_plan.id_gueltig(eintrag_id):
            return {"fehler": "ungueltig"}
        if grund not in gruende or not isinstance(text, str):
            return {"fehler": "ungueltig"}
        if fassung is not None and not (isinstance(fassung, str) and KENNUNG.fullmatch(fassung)):
            return {"fehler": "ungueltig"}
        stand = self._betrieb.abend
        gewaehlt = stand.gewaehlt()
        eigener = self._eigener_abend()
        if gewaehlt is None or (eigener is not None and eigener.get("id") == gewaehlt):
            return {"fehler": "kein_abend"}
        if abend_id is not None and abend_id != gewaehlt:
            return {"fehler": "wechsel"}
        if self._betrieb.server is None:
            return {"fehler": "kein_server"}
        meldung = {
            "modus": modus,
            "art": art,
            "eintrag_id": eintrag_id,
            "grund": grund,
            "text": text.strip()[: lead_plan.regeln()["meldung_text_max"]],
        }
        if fassung is not None:
            meldung["fassung"] = fassung
        try:
            antwort = self._betrieb.server.notiz_melden(gewaehlt, slug, meldung)
        except ServerNichtErreichbar as fehler:
            # 429 ist hier die Grenze je Stunde, kein Netzproblem.
            return {"fehler": fehler.code}
        if not isinstance(antwort.get("nr"), int):
            return {"fehler": str(antwort.get("fehler") or "unbekannt")[:40]}
        return {"ok": True, "nur_betreiber": antwort.get("nur_betreiber") is True}

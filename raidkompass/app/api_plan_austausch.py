"""Plaene austauschen: Export und Import des Leads, Plan des Leads uebernehmen. Dateidialoge von
Windows, kein Pfad aus JavaScript; ein Import ersetzt je Boss erst nach Rueckfrage und lehnt
fremde oder kaputte Dateien ganz ab. Wechseln Konto, Gilde oder Abend waehrend des Vorgangs,
bleibt die Datei, wie sie war.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

from kern.ui.api_basis import fehler_abfangen

from raidkompass import lead_plan, sprache
from raidkompass.app import plan_datei, plan_lage
from raidkompass.app.api_guides import MELDUNGEN_MAX
from raidkompass.app.api_lead import KEIN_LEAD
from raidkompass.app.plan_datei import (
    KaputteDatei,
    datei_lesen,
    datei_text,
    eigene_lesen,
)
from raidkompass.app.server_verbindung import ServerNichtErreichbar
from raidkompass.app.speichern import datei_speichern


class PlanAustauschApi:
    """Mixin; die nutzende Klasse setzt `_betrieb`, `_konfig`, `_fenster` und hat `_ist_lead`."""

    @fehler_abfangen
    def plan_exportieren(self) -> dict:
        """Alle eigenen Plaene als Datei (`*.rkplan`) ueber den Speichern-Dialog."""
        if not self._ist_lead():
            return dict(KEIN_LEAD)
        datei, _ = eigene_lesen(self._konfig.daten_ordner)
        if not datei["bosse"]:
            return {"ok": False, "grund": "leer"}
        endung = lead_plan.regeln()["datei_endung"]
        inhalt = datei_text(datei) + "\n"
        name = f"raidkompass-plan-{date.today().isoformat()}.{endung}"
        antwort = datei_speichern(
            self._fenster, inhalt, name, sprache.t("dateidialog.plan", {"endung": endung})
        )
        return {**antwort, **plan_lage.zaehlen(datei)} if antwort.get("ok") else antwort

    @fehler_abfangen
    def plan_importieren(self) -> dict:
        """Plaene aus einer Datei ueber den Oeffnen-Dialog; ersetzt je Boss erst nach Rueckfrage mit
        Zahlen. Eine fremde oder kaputte Datei wird ganz abgelehnt.
        """
        if not self._ist_lead():
            return dict(KEIN_LEAD)
        if self._fenster is None:
            return {"fehler": "nicht_verfuegbar"}
        import webview

        endung = lead_plan.regeln()["datei_endung"]
        wahl = self._fenster.create_file_dialog(
            webview.FileDialog.OPEN, file_types=(sprache.t("dateidialog.plan", {"endung": endung}),)
        )
        if not wahl:
            return {"ok": False, "grund": "abgebrochen"}
        try:
            roh = datei_lesen(Path(wahl[0]))
        except KaputteDatei as fehler:
            return {"fehler": "datei_ungueltig", "meldungen": [str(fehler)]}
        neu, fehler = lead_plan.datei_pruefen(roh, streng=True)
        if fehler:
            return {"fehler": "datei_ungueltig", "meldungen": fehler[:MELDUNGEN_MAX]}
        if not neu["bosse"]:
            return {"ok": False, "grund": "leer"}
        return self._einspielen(plan_datei.EIGENE, neu["bosse"], _texte()["import"])

    def _einspielen(
        self, art: plan_datei.Art, bosse: dict, texte: dict, kontext: tuple | None = None
    ) -> dict:
        """Ersetzt je Boss die Eintraege in der Datei `art`, nach Rueckfrage mit Zahlen. Hat sich
        die Datei oder der `kontext` seit dem Lesen geaendert, bleibt sie unveraendert
        (`plan_datei.aendern` prueft unter der Sperre).
        """
        ordner = self._konfig.daten_ordner
        datei, vorher, _ = plan_datei.lesen_mit_fassung(ordner, art)
        mitglied = art is not plan_datei.EIGENE
        modi = {s: b["modi"] if mitglied else b for s, b in bosse.items()}
        zahlen = plan_lage.zaehlen({"bosse": modi})
        ersetzt = sum(1 for slug in bosse if slug in datei["bosse"])
        if art is plan_datei.EIGENE or ersetzt:
            if self._fenster is None:
                return {"fehler": "nicht_verfuegbar"}
            if not self._fenster.create_confirmation_dialog(*_rueckfrage(texte, zahlen, ersetzt)):
                return {"ok": False, "grund": "abgebrochen"}

        def ersetzen(aktuell: dict) -> dict:
            return {**aktuell, "bosse": {**aktuell["bosse"], **bosse}}

        def gilt(_: dict) -> str | None:
            return "wechsel" if kontext is not None and self._kontext() != kontext else None

        antwort = plan_datei.aendern(
            ordner,
            art,
            ersetzen,
            erwartet=vorher,
            sichern=True,
            besitzer=self._konto(),
            bedingung=gilt,
        )
        return {"ok": True, "ersetzt": ersetzt, **zahlen} if antwort.get("ok") else antwort

    def _konto(self) -> int | None:
        """Mitglied-id des angemeldeten Kontos; an sie ist die uebernommene Kopie gebunden."""
        return (self._betrieb.zugang.stand().get("mitglied") or {}).get("id")

    def _kontext(self) -> tuple[int, object, int] | None:
        """(Konto, aktive Gilde, gewaehlter Abend) fuer Uebernehmen; None ohne Konto, ohne Wahl oder
        wenn der gewaehlte Abend der eigene ist (den hat der Lead schon als Entwurf).
        """
        mitglied = self._betrieb.zugang.stand().get("mitglied") or {}
        gewaehlt = self._betrieb.abend.gewaehlt()
        konto = mitglied.get("id")
        if not isinstance(konto, int) or gewaehlt is None:
            return None
        eigener = self._betrieb.abend.eigener()
        if eigener is not None and eigener.get("id") == gewaehlt:
            return None
        return konto, mitglied.get("gilde"), gewaehlt

    @fehler_abfangen
    def plan_uebernehmen(self) -> dict:
        """Holt die Plaene des gewaehlten Abends frisch vom Server und prueft sie defensiv. Ein Lead
        spielt sie in seinen Entwurf ein, ein Mitglied in die Datei uebernommener Plaene.
        """
        kontext = self._kontext()
        if kontext is None:
            return {"fehler": "kein_abend"}
        if self._betrieb.server is None:
            return {"fehler": "kein_server"}
        # Mindestfassung der Gilde: S3 erst ab Fassung 5.
        sperre = plan_lage.gilde_sperre(
            self._betrieb.zugang.stand().get("mitglied") or {}, "uebernehmen"
        )
        if sperre:
            return {"fehler": sperre}
        try:
            antwort = self._betrieb.server.abend_plaene(kontext[2])
        except ServerNichtErreichbar as fehler:
            return {"fehler": fehler.code}
        version = antwort.get("plan_version")
        abend = next((a for a in self._betrieb.abend.liste() if a.get("id") == kontext[2]), None)
        if not isinstance(version, int) or isinstance(version, bool) or abend is None:
            return {"fehler": "unbekannt"}
        # Eine Antwort, die erst nach einem Wechsel ankommt, gehoert nicht mehr zur Wahl.
        if self._kontext() != kontext:
            return {"ok": False, "grund": "wechsel"}
        roh = {**lead_plan.leere_datei(), "bosse": antwort.get("plaene")}
        plaene = lead_plan.datei_pruefen(roh, streng=False)[0]["bosse"]
        if not plaene:
            return {"ok": False, "grund": "leer"}
        if self._ist_lead():
            return self._einspielen(
                plan_datei.EIGENE, plaene, _texte()["uebernehmen"]["lead"], kontext
            )
        herkunft = {
            "lead": str(abend.get("lead_name") or "")[: lead_plan.regeln()["herkunft_text_max"]]
            or "?",
            "abend": kontext[2],
            "version": version,
            "zeit": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "konto": kontext[0],
        }
        bosse = {slug: {"herkunft": herkunft, "modi": modi} for slug, modi in plaene.items()}
        art = plan_datei.uebernommen(kontext[0])
        return self._einspielen(art, bosse, _texte()["uebernehmen"]["mitglied"], kontext)

    def _eigene_art(self) -> plan_datei.Art | None:
        """Die Datei, in die dieses Konto uebernimmt: Entwurf (Lead) oder die uebernommenen Plaene
        des Kontos; None ohne angemeldetes Mitglied.
        """
        if self._ist_lead():
            return plan_datei.EIGENE
        konto = self._konto()
        return plan_datei.uebernommen(konto) if isinstance(konto, int) else None

    @fehler_abfangen
    def plan_rueckgaengig(self) -> dict:
        """Nimmt das letzte Uebernehmen oder den letzten Import zurueck (`plan_datei.rueckgaengig`):
        nur fuer das Konto, das uebernommen hat, und nur solange die Datei genau so ist, wie das
        Uebernehmen sie geschrieben hat.
        """
        art = self._eigene_art()
        if art is None:
            return {"ok": False, "grund": "nichts"}
        return plan_datei.rueckgaengig(self._konfig.daten_ordner, art, self._konto())

    @fehler_abfangen
    def uebernommen_entfernen(self, slug: str, abend: int, version: int) -> dict:
        """Entfernt die uebernommene Kopie eines Bosses (Herkunft `abend` und `version`); geprueft
        unter der Sperre, bei neuerer Fassung bleibt sie.
        """
        zahlen = (abend, version)
        if not lead_plan.slug_gueltig(slug) or not all(
            isinstance(z, int) and not isinstance(z, bool) for z in zahlen
        ):
            return {"fehler": "ungueltig"}
        konto = self._konto()
        if not isinstance(konto, int):
            return {"ok": False, "grund": "nichts"}

        def boss_da(datei: dict) -> bool:
            h = (datei["bosse"].get(slug) or {}).get("herkunft") or {}
            return h.get("konto") == konto and (h.get("abend"), h.get("version")) == zahlen

        art = plan_datei.uebernommen(konto)
        datei, _ = plan_datei.lesen(self._konfig.daten_ordner, art)
        if slug not in datei["bosse"]:
            return {"ok": False, "grund": "nichts"}

        def ohne(aktuell: dict) -> dict:
            return {**aktuell, "bosse": {s: b for s, b in aktuell["bosse"].items() if s != slug}}

        def gilt(aktuell: dict) -> str | None:
            if self._konto() != konto:
                return "wechsel"
            return None if boss_da(aktuell) else "geaendert"

        antwort = plan_datei.aendern(self._konfig.daten_ordner, art, ohne, bedingung=gilt)
        return {"ok": True} if antwort.get("ok") else antwort


def _texte() -> dict:
    """Texte des Lead-Plans aus `de.json` (Abschnitt `lead_plan`)."""
    from raidkompass.app.start import _texte as alle

    return alle()["lead_plan"]


def _rueckfrage(t: dict, zahlen: dict, ersetzt: int) -> tuple[str, str]:
    """Titel und Satz der Rueckfrage vor dem Einspielen; `t` mit titel, frage, frage_eins und
    ersetzt (Platzhalter aus `plan_lage.zaehlen`)."""
    satz = t["frage" if zahlen["bosse"] > 1 else "frage_eins"].format(**zahlen)
    if ersetzt:
        satz += " " + t["ersetzt"].format(n=ersetzt)
    return t["titel"], satz

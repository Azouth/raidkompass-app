"""Hintergrund-Takt des Servers: Puffer schreiben, Anfragen ablaufen lassen, aufraeumen.

Laeuft alle 5 Sekunden, jede Minute, nach `status.alle_min` und `updates.alle_min` sowie
stuendlich (Bereinigung nach den Fristen, inaktive Konten nach 12 Monaten). Die Schritte sind
eigene Methoden, damit Tests sie mit der Fake-Uhr direkt aufrufen.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from functools import partial

from coach_server import (
    abende,
    gilden,
    gilden_verwaltung,
    glocke,
    meldungen,
    mitschauen,
    spezialisierungen,
    termin_schreiber,
    termine,
)
from coach_server.dienste import Dienste
from coach_server.hilfe_daten import ablaufen
from coach_server.patchnotes import Patchnotes
from coach_server.statuskarte import (
    Statuskarte,
    lebenszeichen,
    lebenszeichen_bereinigen,
    loeschung_ueberwachen,
)
from coach_server.ticket_daten import erledigte_bereinigen, live_abgelaufene, vergessene_schliessen
from coach_server.uhr import zeit_text


class Takt:
    """Periodische Arbeit auf der Ereignisschleife."""

    def __init__(self, d: Dienste, arcdps_abruf: Callable[[], str | None] | None = None):
        self._d = d
        self._arcdps = arcdps_abruf
        self._letzte_minute: datetime | None = None
        self._letzte_stunde: datetime | None = None
        self._letzter_arcdps: datetime | None = None
        self._letzte_karte: datetime | None = None
        self._letzte_patchnotes: datetime | None = None
        # Zahl der beendeten Durchlaeufe: Tests warten darauf statt auf eine feste Zeit.
        self.durchlaeufe = 0
        self._letzte_spezialisierungen: datetime | None = None
        self._spezialisierungen: asyncio.Task | None = None  # laufendes Auffrischen
        self._letztes_aufraeumen: datetime | None = None
        self.statuskarte = Statuskarte(d)
        self.patchnotes = Patchnotes(d)

    async def tick(self) -> None:
        """Ein Durchlauf; die langsameren Schritte laufen nur, wenn ihre Zeit um ist."""
        d = self._d
        jetzt = d.uhr.jetzt()
        await d.ereignisse.schreiben()
        await live_abgelaufene(d)
        await ablaufen(d)
        await mitschauen.takt(d)
        d.bot.nachmelden()
        if self._faellig(self._letzte_minute, jetzt, timedelta(minutes=1)):
            self._letzte_minute = jetzt
            d.live.zeiten_sichern(jetzt)
            # Der erste Durchlauf ist der Start: wartende Anmeldungen nachholen, Schluessel holen.
            d.bot.schluessel_besorgen()
            d.bot.anmeldungen_melden()
            lebenszeichen(d)
            await abende.auto_beenden(d)
            await termine.takt(d)  # Termine vorbei, nach der Frist geloescht
            termin_schreiber.nachholen(d)  # Posts, die Discord noch nicht hat (auch nach Neustart)
            await d.live.rechte_alle_pruefen()  # Abgelaufene Discord-Bestaetigungen.
            await gilden_verwaltung.pausen_ablaufen(d)
            await gilden_verwaltung.kanal_melden(d)
            d.gilden_bot.takt()
        karte = timedelta(minutes=d.betrieb["status"]["alle_min"])
        if karte and self._faellig(self._letzte_karte, jetzt, karte):  # 0 Minuten: Karte aus
            self._letzte_karte = jetzt
            self.statuskarte.starten()
        notizen = timedelta(minutes=d.betrieb["updates"]["alle_min"])
        if notizen and self._faellig(self._letzte_patchnotes, jetzt, notizen):  # 0: aus
            self._letzte_patchnotes = jetzt
            self.patchnotes.starten()
        aufraeumen = timedelta(hours=d.betrieb["hilfe_tickets"]["aufraeumen_h"])
        if aufraeumen and self._faellig(self._letztes_aufraeumen, jetzt, aufraeumen):  # 0: aus
            self._letztes_aufraeumen = jetzt
            d.hilfe_tickets.aufraeumen_starten()
        if self._faellig(self._letzte_stunde, jetzt, timedelta(hours=1)):
            self._letzte_stunde = jetzt
            self.bereinigen()
            bot = d.betrieb["bot"]
            await d.bot.alte_loeschen(bot["loeschen_nach_tage"], bot["loeschen_je_lauf"])
            loeschung_ueberwachen(d)
            await gilden_verwaltung.liegen_pruefen(d)
            await gilden_verwaltung.ende_ankuendigen(d)
            await gilden_verwaltung.meldungen_liegen(d, meldungen.liegen(d))
        url = d.betrieb.get("gw2_spezialisierungen_url")
        if url and self._faellig(self._letzte_spezialisierungen, jetzt, timedelta(days=1)):
            self._letzte_spezialisierungen = jetzt
            # Beim Start und taeglich (Plan Raid-Anmeldung 5.1); bis 2 x 20 s im Netz: im Thread
            # und ohne den Takt aufzuhalten.
            self._spezialisierungen = asyncio.create_task(
                asyncio.to_thread(
                    spezialisierungen.auffrischen,
                    d.spezialisierungen,
                    d.konfig.datenbank.parent,
                    jetzt.date().isoformat(),
                    partial(spezialisierungen.api_holen, url),
                )
            )
        abruf = timedelta(minutes=d.betrieb["arcdps_abruf_min"])
        if self._arcdps and self._faellig(self._letzter_arcdps, jetzt, abruf):
            self._letzter_arcdps = jetzt
            # Der Abruf blockiert bis zu `arcdps_timeout_s`; in einem Thread stoert er die
            # Verbindungen nicht.
            d.arcdps_aktuell = await asyncio.to_thread(self._arcdps)

    @staticmethod
    def _faellig(zuletzt: datetime | None, jetzt: datetime, abstand: timedelta) -> bool:
        """Ob der Abstand seit dem letzten Lauf um ist (erster Lauf immer)."""
        return zuletzt is None or jetzt - zuletzt >= abstand

    def bereinigen(self) -> dict:
        """Loescht Abgelaufenes; gibt die Zahl je Art zurueck (fuer Tests und Protokoll)."""
        d = self._d
        jetzt = d.uhr.jetzt()
        grenze = zeit_text(jetzt - timedelta(days=d.betrieb["aufbewahrung_tage"]))
        # `letzter_kontakt` ist ein Tagesdatum, die Ersatzwerte Zeiten: Tag gegen Tag vergleichen.
        inaktiv = (jetzt - timedelta(days=d.betrieb["konto_inaktiv_tage"])).date().isoformat()
        with d.db.verbinden() as c:
            # Loescht samt Sitzungen, Ereignissen, Tickets und Hilfesitzungen (Fremdschluessel).
            konten = c.execute(
                "DELETE FROM mitglieder "
                "WHERE substr(COALESCE(letzter_kontakt, letzte_anmeldung, erstellt), 1, 10) < ?",
                (inaktiv,),
            ).rowcount
            sitzungen = c.execute(
                "DELETE FROM hilfesitzungen WHERE status = 'beendet' AND beendet_um < ?", (grenze,)
            ).rowcount
            c.execute("DELETE FROM anmelde_tickets WHERE laeuft_ab <= ?", (zeit_text(jetzt),))
            c.execute("DELETE FROM sitzungen WHERE laeuft_ab <= ?", (zeit_text(jetzt),))
        d.begrenzer.aufraeumen()
        lebenszeichen_bereinigen(d)
        # Anmeldungen, ueber die niemand entschieden hat, werden nicht ein Jahr aufgehoben, sondern
        # nach den Fristen je Gilde (`gilden.wartet_tage`).
        fristen = gilden.fristen_anwenden(d)
        return {
            "notizen": meldungen.fristen_anwenden(d),
            "ereignisse": d.ereignisse.bereinigen(),
            "hilfesitzungen": sitzungen,
            "tickets_geschlossen": vergessene_schliessen(d),
            "tickets": erledigte_bereinigen(d),
            "konten": konten,
            "wartende": fristen["konten_wartend"],
            "gilden": fristen,
            "wingman_dateien": d.wingman.aufraeumen(),
            "glocke": glocke.fristen(d),
        }

    async def schleife(self) -> None:
        """Laeuft bis zum Abbruch; ein Fehler in einem Durchlauf beendet den Takt nicht."""
        while True:
            try:
                await self.tick()
            except Exception:  # noqa: BLE001 - der Takt darf nie sterben; der Fehler steht im Protokoll
                logging.getLogger("coach_server").exception("Takt: Fehler im Durchlauf")
            self.durchlaeufe += 1
            await asyncio.sleep(self._d.betrieb["schreiben_s"])

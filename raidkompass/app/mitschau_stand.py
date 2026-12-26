"""Gruppe schaut mit, Seite der App. Der Lead schaltet ein (`mitschauen_an`, ab Werk aus); waehrend
sein Abend laeuft, meldet die Guide-Seite ihren Ort und der Live-Thread schickt `zeigen`,
gedrosselt, der letzte Stand immer. Mitglieder folgen dem gewaehlten Abend (`folgen`). Nach jedem
Neuaufbau gehen beide neu hinaus. Lehnt der Server Mechanik-Felder ab, bleibt es bis zum Neustart
bei den Grundfeldern.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from raidkompass import einstellungen, lead_plan
from raidkompass.app import live_protokoll as protokoll
from raidkompass.konfig import konfig_datei

UNGESENDET = object()  # noch nichts in dieser Verbindung gesendet
ZEIT_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def _zeit(text: object) -> float | None:
    """Sekunden seit 1970 aus einer Serverzeit oder None."""
    if not isinstance(text, str):
        return None
    try:
        return datetime.strptime(text, ZEIT_FORMAT).replace(tzinfo=UTC).timestamp()
    except ValueError:
        return None


def ort_pruefen(ort: object) -> dict | None:
    """Ort der Guide-Seite `{offen, slug, modus, schritt}` (geschlossen: `{offen: False}`), mit
    Mechanik dazu `eintrag, variante, szenenschritt`, oder None, wenn er nicht passt. Nie mehr
    Felder: die Rolle bleibt auf dem PC.
    """
    if not isinstance(ort, dict) or not isinstance(ort.get("offen"), bool):
        return None
    if not ort["offen"]:
        return {"offen": False}
    schritt = ort.get("schritt")
    if not lead_plan.slug_gueltig(ort.get("slug")) or not lead_plan.modus_gueltig(ort.get("modus")):
        return None
    if schritt is not None and not lead_plan.id_gueltig(schritt):
        return None
    mechanik = lead_plan.mechanik_pruefen(ort)
    if mechanik is None:
        return None
    return {
        "offen": True,
        "slug": ort["slug"],
        "modus": ort["modus"],
        "schritt": schritt,
        **mechanik,
    }


class MitschauStand:
    """Schalter, eigener Ort und empfangener Stand des Mitschauens."""

    def __init__(
        self,
        ordner: Path,
        eigener_abend: Callable[[], int | None],
        gewaehlter_abend: Callable[[], int | None],
        uhr: Callable[[], float] = time.monotonic,
        wanduhr: Callable[[], float] = time.time,
    ) -> None:
        self._ordner = Path(ordner)
        self._eigener = eigener_abend
        self._gewaehlt = gewaehlter_abend
        self._uhr = uhr
        self._wanduhr = wanduhr
        self._abstand = konfig_datei("app.json")["live"]["zeigen_abstand_s"]
        self._sperre = threading.Lock()
        self._an = einstellungen.laden(self._ordner).get("mitschauen_an") is True
        self._ort: dict | None = None
        self._gesendet_zeigen: object = UNGESENDET
        self._zeigen_um = float("-inf")
        self._gesendet_folgen: object = UNGESENDET
        self._gezeigt: dict[int, dict] = {}
        self._folgende: dict[int, int] = {}
        self._nummer = 0
        # Funktionen des Servers je Verbindung (vor dem ersten `willkommen` keine) und der Rueckfall
        # nach einer Ablehnung, der bis zum Neustart gilt.
        self._funktionen: frozenset[str] = frozenset()
        self._erweiterung_aus = False

    # ------------------------------------------------------------ Bruecke (Lead)

    def an(self) -> bool:
        """Ob "Gruppe schaut mit" eingeschaltet ist."""
        with self._sperre:
            return self._an

    def schalten(self, an: bool) -> None:
        """Schalter umlegen und merken (gilt auch nach dem Neustart)."""
        with self._sperre:
            self._an = bool(an)
        einstellungen.setzen(self._ordner, "mitschauen_an", bool(an))

    def ort_melden(self, ort: object) -> bool:
        """Neuer Ort des Guides beim Lead (oder geschlossen); False, wenn er nicht passt."""
        sauber = ort_pruefen(ort)
        if sauber is None:
            return False
        with self._sperre:
            self._ort = sauber
        return True

    def folgende(self, abend_id: int | None) -> int:
        """Zahl der Konten, die dem eigenen Abend gerade folgen (nur die Zahl)."""
        with self._sperre:
            return self._folgende.get(abend_id, 0) if abend_id is not None else 0

    # ------------------------------------------------------------ Bruecke (Mitglied)

    def ziel(self) -> int | None:
        """Abend, dem diese App folgt: der gewaehlte, wenn es nicht der eigene ist."""
        gewaehlt = self._gewaehlt()
        return gewaehlt if gewaehlt is not None and gewaehlt != self._eigener() else None

    def gezeigt(self, abend_id: int | None) -> dict | None:
        """Was der Lead dieses Abends zuletzt zeigte, mit `bis_vor_s` (Sekunden seit dem Verlassen,
        in Serverzeit), `aus` (er zeigt nicht mehr mit, der letzte Stand bleibt) und `nummer`
        (steigt mit jedem neuen Stand); None ohne Stand.
        """
        with self._sperre:
            eintrag = self._gezeigt.get(abend_id) if abend_id is not None else None
            if eintrag is None or eintrag["stand"] is None:
                return None
            stand = dict(eintrag["stand"])
            jetzt_server = self._wanduhr() + eintrag["versatz"]
        bis = _zeit(stand.get("bis"))
        stand["bis_vor_s"] = max(0, round(jetzt_server - bis)) if bis is not None else None
        stand["nummer"] = eintrag["nummer"]
        stand["aus"] = eintrag["aus"]
        return stand

    # ------------------------------------------------------------ Live-Thread

    def verbunden(self, funktionen: frozenset[str] = frozenset()) -> None:
        """Neue Verbindung: `folgen` und `zeigen` gehen noch einmal hinaus, mit den Funktionen, die
        dieser Server in `willkommen` ankuendigt."""
        with self._sperre:
            self._funktionen = funktionen
            self._gesendet_zeigen = UNGESENDET
            self._gesendet_folgen = UNGESENDET
            self._zeigen_um = float("-inf")
            self._folgende.clear()

    def nachrichten(self) -> list[dict]:
        """Was jetzt hinaus muss: `folgen` bei neuem Ziel, `zeigen` bei neuem Ort, wenn der
        Abstand um ist (sonst beim naechsten Aufruf; so kommt der letzte Stand immer an)."""
        ziel, eigener = self.ziel(), self._eigener()
        jetzt = self._uhr()
        raus = []
        with self._sperre:
            if ziel != self._gesendet_folgen and not (
                ziel is None and self._gesendet_folgen is UNGESENDET
            ):
                raus.append(protokoll.folgen(ziel))
                self._gesendet_folgen = ziel
            if eigener is None:
                return raus
            mechanik = protokoll.FUNKTION_MECHANIK in self._funktionen
            gewuenscht = protokoll.zeigen(
                eigener, self._an, self._ort, mechanik and not self._erweiterung_aus
            )
            neu = gewuenscht != self._gesendet_zeigen
            erstes_aus = not self._an and self._gesendet_zeigen is UNGESENDET
            if neu and not erstes_aus and jetzt - self._zeigen_um >= self._abstand:
                raus.append(gewuenscht)
                self._gesendet_zeigen = gewuenscht
                self._zeigen_um = jetzt
        return raus

    def verwerfen(self) -> None:
        """Der Server lehnt `zeigen` dauerhaft ab: den Ort vergessen, nichts mehr senden."""
        with self._sperre:
            self._ort = None
            self._gesendet_zeigen = protokoll.zeigen(self._eigener() or 0, self._an, None)

    def erweiterung_aus(self) -> None:
        """Der Server lehnt `zeigen` mit Mechanik ab: bis zum Neustart nur die Grundfelder."""
        with self._sperre:
            self._erweiterung_aus = True

    def aufnehmen(self, nachricht: dict) -> None:
        """`gezeigt` vom Server: Zahl der Folgenden (Lead) oder Stand des Abends (Mitglied)."""
        abend = nachricht.get("abend")
        if not isinstance(abend, int) or isinstance(abend, bool):
            return
        with self._sperre:
            if isinstance(nachricht.get("folgende"), int):
                self._folgende[abend] = max(0, nachricht["folgende"])
                return
            stand = _stand_pruefen(nachricht.get("stand"))
            server = _zeit(nachricht.get("server_zeit"))
            versatz = server - self._wanduhr() if server is not None else 0.0
            alt = self._gezeigt.get(abend)
            aus = stand is None and alt is not None and alt["stand"] is not None
            self._nummer += 1
            self._gezeigt[abend] = {
                # Schalter aus: der letzte Guide bleibt mit einem Satz stehen.
                "stand": alt["stand"] if aus else stand,
                "aus": aus,
                "versatz": versatz,
                "nummer": self._nummer,
            }

    def abende_behalten(self, nummern: set[int]) -> None:
        """Vergisst Staende beendeter Abende (nach jedem neuen Stand der Abend-Liste)."""
        with self._sperre:
            for alt in set(self._gezeigt) - nummern:
                del self._gezeigt[alt]


def _stand_pruefen(stand: object) -> dict | None:
    """Stand aus `gezeigt` (fremde Eingabe): nur die erwarteten Felder in erwarteter Form."""
    if not isinstance(stand, dict):
        return None
    ort = ort_pruefen({**stand, "offen": True})
    if ort is None or not isinstance(stand.get("offen"), bool):
        return None
    zeiten = {k: stand.get(k) if _zeit(stand.get(k)) is not None else None for k in ("seit", "bis")}
    return {**ort, "offen": stand["offen"], **zeiten}

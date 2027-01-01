"""Boss-Guide-Teil der Api: `guide_liste`, `guide` (mit Katalog-Texten und fertiger Ansicht),
`video_oeffnen` und `quelle_oeffnen` (Browser, nie App-Fenster). Die Gruppentaktik vom Server
liegt in `<daten>/cache/` und gilt nur nach `guide_eigen.pruefen`; Editor-Methoden schreiben nur
fuer Admins (Server entscheidet). Bosse mit Guide stehen nur in `guide_liste.json`.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from kern.ui.api_basis import fehler_abfangen

from raidkompass import eingabe, einstellungen, guide_ansicht, guide_eigen, guides, symbole
from raidkompass.app.server_verbindung import ServerNichtErreichbar
from raidkompass.dateien import atomar_schreiben
from raidkompass.konfig import Konfig, adresse_sicher, konfig_datei

# Felder aus guide_regeln.json, die die Seite und der Editor der Gruppentaktik brauchen.
REGEL_FELDER = (
    "grundrollen",
    "farben",
    "begriffe",
    "textlaengen",
    "legende_max",
    "eigen",
    "skizze",
    "endungen",
    "szene",
)
# Hoechstzahl Videos je Guide, die video_oeffnen annimmt (Schutz gegen unsinnige Nummern).
VIDEO_NR_MAX = 1000
# Antworten des Servers, nach denen die Gruppentaktik nicht mehr auf dem PC bleiben darf.
OHNE_ZUGANG = ("anmeldung_noetig", "gesperrt", "nicht_freigegeben")
# Hoechstzahl Meldungen, die der Editor anzeigt (wie der Server).
MELDUNGEN_MAX = 20
HERKUENFTE = ("standard", "eigen")
# Was ein Guide zeigt: alle Mechaniken oder nur die eigene Rolle (Einstellung `guide_ansicht`).
GUIDE_ANSICHTEN = ("szenen", "rollen")
ROLLE_MUSTER = re.compile(r"[a-z][a-z0-9_]{0,39}")


def guide_rolle_gueltig(wert: object) -> bool:
    """Ob `wert` die Kennung einer Guide-Rolle sein kann (Einstellung `guide_rolle`). Ob ein Boss
    die Rolle hat, prueft die Seite; fehlt sie dort, gilt DPS."""
    return isinstance(wert, str) and ROLLE_MUSTER.fullmatch(wert) is not None


def _guide_wahl(eingestellt: dict) -> dict:
    """Gemerkte Ansicht und Rolle fuer alle Guides; Unbekanntes gilt als nicht gewaehlt."""
    ansicht, rolle = eingestellt.get("guide_ansicht"), eingestellt.get("guide_rolle")
    return {
        "guide_ansicht": ansicht if ansicht in GUIDE_ANSICHTEN else None,
        "guide_rolle": rolle if guide_rolle_gueltig(rolle) else None,
    }


def eigen_pfad(daten_ordner: Path) -> Path:
    """Zwischenspeicher der Gruppentaktik im Datenordner."""
    return Path(daten_ordner) / "cache" / konfig_datei("app.json")["guides"]["eigen_datei"]


def gruppentaktik_vergessen(daten_ordner: Path) -> None:
    """Gildenwechsel: die Gruppentaktik gehoert der alten Gilde und bleibt nicht auf dem PC."""
    eigen_pfad(daten_ordner).unlink(missing_ok=True)


def _eigen_roh(daten_ordner: Path) -> dict:
    """Inhalt des Zwischenspeichers wie vom Server; fehlt er oder ist er beschaedigt: leer."""
    try:
        daten = json.loads(eigen_pfad(daten_ordner).read_text(encoding="utf8"))
    except (OSError, ValueError):
        return {}
    return daten if isinstance(daten, dict) else {}


def eigen_lesen(daten_ordner: Path) -> dict:
    """Gruppentaktik je Boss aus dem Zwischenspeicher: {slug: {version, zeit, inhalt}}. Ungueltiges
    faellt weg, Beschaedigtes gilt als nicht vorhanden; der naechste Abgleich schreibt die Datei
    neu.
    """
    aus = {}
    for slug, eintrag in _eigen_roh(daten_ordner).items():
        if not guide_eigen.slug_gueltig(slug) or not isinstance(eintrag, dict):
            continue
        zeit = eintrag.get("zeit")
        aus[slug] = {
            "version": eingabe.nummer(eintrag.get("version")),
            "zeit": zeit if isinstance(zeit, str) and len(zeit) <= 30 else None,
            "inhalt": guide_eigen.pruefen(eintrag.get("inhalt"))[0],
        }
    return aus


def _eigen_schreiben(daten_ordner: Path, eigen: dict) -> None:
    pfad = eigen_pfad(daten_ordner)
    pfad.parent.mkdir(parents=True, exist_ok=True)
    atomar_schreiben(pfad, json.dumps(eigen, ensure_ascii=False).encode("utf8"))


def _bosse() -> list[dict]:
    """Alle Guide-Bosse in Spielreihenfolge: {slug, trigger_id, name, wing, gruppe}. Ein Raid
    Encounter hat keinen Wing (None), dafuer eine `gruppe`.
    """
    namen = konfig_datei("bosse.json")["bosse"]
    aus = []
    for slug, eintrag in guides.eintraege().items():
        ids = eintrag["trigger_ids"]
        # Nicht jede triggerID eines Kampfes steht in bosse.json (Bandit Trio: drei Bosse).
        bekannt = next(namen[str(t)] for t in ids if str(t) in namen)
        name, wing = bekannt["name_de"], bekannt["wing"]
        aus.append(
            {
                "slug": slug,
                "trigger_id": ids[0],
                "name": name,
                "wing": wing,
                "gruppe": eintrag.get("gruppe"),
            }
        )
    return aus


def boss_namen() -> dict[str, str]:
    """Deutscher Name je Guide-Slug (fuer Saetze wie "Das geht raus: Gorseval, Sabetha")."""
    return {b["slug"]: b["name"] for b in _bosse()}


def video_adresse(video: dict) -> str | None:
    """Adresse eines Guide-Videos mit Zeitmarke (`t=<s>`); None, wenn nicht erlaubt: nur HTTPS auf
    den `video_hosts` aus `guide_regeln.json`, ohne Zugangsdaten vor dem Host.
    """
    url = video.get("url") if isinstance(video, dict) else None
    if not isinstance(url, str) or not url.startswith("https://") or not adresse_sicher(url):
        return None
    teile = urlsplit(url)
    # Zugangsdaten in der Adresse ("name@host") verschleiern, wohin sie wirklich fuehrt.
    if teile.hostname not in guides.regeln()["video_hosts"] or "@" in teile.netloc:
        return None
    sekunde = video.get("zeitmarke_s")
    if eingabe.ganz(sekunde, 1):
        abfrage = [(k, v) for k, v in parse_qsl(teile.query) if k != "t"] + [("t", str(sekunde))]
        teile = teile._replace(query=urlencode(abfrage))
    return urlunsplit(teile)


class GuideApi:
    """Mixin; die nutzende Klasse setzt `_browser`, `_betrieb` und `_konfig` in `__init__` und
    bringt `_admin_server` und `_admin_aufruf` mit (`AdminApi`)."""

    _browser: Callable[[str], object]
    _konfig: Konfig
    _betrieb: object
    _admin_server: Callable[[], object]
    _admin_aufruf: Callable[[Callable], dict]
    # Zeitpunkt (time.monotonic) des letzten Abgleichs der Gruppentaktik mit dem Server.
    _eigen_abgleich_um: float | None = None

    @fehler_abfangen
    def guide_liste(self) -> dict:
        """Uebungen und Bosse je Wing. `stand` ist `sicherheit` des Guides (entwurf, geprueft,
        gruppe) oder None ohne Guide-Datei; `schwierigkeit` 1 bis 5 ist geschaetzt oder None;
        `wahl` ist die gemerkte Ansicht und Rolle (`_guide_wahl`).
        """
        staende = guides.sicherheit()
        schwer = guides.schwierigkeit()
        wings: dict[int, list] = {}
        encounter: dict[str, list] = {}
        for b in _bosse():
            stand = staende.get(b["slug"])
            block, wo = (encounter, b["gruppe"]) if b["gruppe"] else (wings, b["wing"])
            block.setdefault(wo, []).append(
                {
                    "slug": b["slug"],
                    "name": b["name"],
                    "stand": stand,
                    "schwierigkeit": schwer.get(b["slug"]),
                }
            )
        uebungen = [{"slug": s, "name": guides.uebung_laden(s)["titel"]} for s in guides.uebungen()]
        return {
            "wahl": _guide_wahl(einstellungen.laden(self._konfig.daten_ordner)),
            "uebungen": uebungen,
            "wings": [{"wing": w, "bosse": wings[w]} for w in sorted(wings)],
            "encounter": [{"gruppe": g, "bosse": b} for g, b in encounter.items()],
        }

    @fehler_abfangen
    def guide(self, slug: str) -> dict:
        """Ein Guide zum Zeichnen: Guide-Datei, fertige Ansicht, Boss, Bilder, Katalog-Texte,
        Regeln, naechster Boss. Fehlende Symbole fragt die Seite ueber `symbole_uris`. Fehler:
        `unbekannt` (kein Boss mit dem Slug), `in_arbeit` (keine Guide-Datei).
        """
        if slug in guides.uebungen():
            regeln = guides.regeln()
            uebung = guides.uebung_laden(slug)
            for schritt in uebung.get("schritte", []):
                if "liste" in schritt:
                    schritt["liste"] = symbole.mit_symbol(schritt["liste"])
            return {
                "uebung": uebung,
                "begriffe": guide_ansicht.begriffe(uebung, regeln),
                "regeln": {k: regeln[k] for k in REGEL_FELDER},
                "symbole": self._symbole_zugang().daten_uris(guides.listen_symbole(uebung)),
            }
        bosse = _bosse()
        nr = next((i for i, b in enumerate(bosse) if b["slug"] == slug), None)
        if nr is None:
            return {"fehler": "unbekannt"}
        boss = {k: bosse[nr][k] for k in ("slug", "name", "wing", "gruppe")}
        try:
            inhalt = guides.laden(slug)
        except KeyError:
            return {"fehler": "in_arbeit", "boss": boss}
        naechster = bosse[nr + 1] if nr + 1 < len(bosse) else None
        regeln = guides.regeln()
        texte = guide_ansicht.katalog_texte(inhalt)
        return {
            "guide": inhalt,
            "ansicht": guide_ansicht.bauen(inhalt, texte, regeln),
            "boss": boss,
            "bossbild": guides.bossbild(boss["slug"]),
            "katalog": texte,
            "regeln": {k: regeln[k] for k in REGEL_FELDER},
            "naechster": {k: naechster[k] for k in ("slug", "name")} if naechster else None,
            "eigen": eigen_lesen(self._konfig.daten_ordner).get(slug),
            "editor": self._admin_server() is not None,
        }

    @fehler_abfangen
    def guide_eigen_abgleichen(self) -> dict:
        """Holt die Gruppentaktik vom Server in den Zwischenspeicher: {geaendert, offline}.
        Hoechstens alle `guides.eigen_abgleich_s` Sekunden, damit Seitenwechsel den Server nicht
        belasten.
        """
        if self._betrieb.server is None:
            return {"geaendert": False, "offline": True}
        abstand = konfig_datei("app.json")["guides"]["eigen_abgleich_s"]
        zuletzt = self._eigen_abgleich_um
        if zuletzt is not None and time.monotonic() - zuletzt < abstand:
            return {"geaendert": False, "offline": False}
        return self._eigen_holen()

    def _eigen_holen(self) -> dict:
        """Abgleich ohne Drossel, z. B. direkt nach dem Veroeffentlichen."""
        server = self._betrieb.server
        if server is None:
            return {"geaendert": False, "offline": True}
        try:
            antwort = server.guides_eigen()
        except ServerNichtErreichbar:
            return {"geaendert": False, "offline": True}
        self._eigen_abgleich_um = time.monotonic()
        if isinstance(antwort.get("guides"), dict):
            neu = antwort["guides"]
        elif antwort.get("fehler") in OHNE_ZUGANG:
            neu = {}
        else:
            return {"geaendert": False, "offline": False, "fehler": "unerwartet"}
        ordner = self._konfig.daten_ordner
        geaendert = neu != _eigen_roh(ordner)
        if geaendert:
            _eigen_schreiben(ordner, neu)
        return {"geaendert": geaendert, "offline": False}

    def _editor_aufruf(self, slug: str, aufruf: Callable) -> dict:
        """Serveraufruf des Editors fuer einen Boss mit eingebautem Guide (nur Admins)."""
        if not guide_eigen.slug_gueltig(slug) or slug not in guides.liste():
            return {"fehler": "ungueltig"}
        return self._admin_aufruf(aufruf)

    @fehler_abfangen
    def guide_editor(self, slug: str, version: int | None = None) -> dict:
        """Versionen der Gruppentaktik eines Bosses samt der neuesten, oder eine bestimmte."""
        nummer = None if version is None else eingabe.nummer(version)
        if version is not None and nummer is None:
            return {"fehler": "ungueltig"}
        return self._editor_aufruf(slug, lambda s: s.admin_guide(slug, nummer))

    @fehler_abfangen
    def guide_editor_speichern(self, slug: str, inhalt: dict) -> dict:
        """Speichert als neue Version (Entwurf). Passt etwas nicht: `ungueltig` mit `meldungen`."""
        sauber, fehler = guide_eigen.pruefen(inhalt)
        if fehler:
            return {"fehler": "ungueltig", "meldungen": fehler[:MELDUNGEN_MAX]}
        return self._editor_aufruf(slug, lambda s: s.admin_guide_speichern(slug, sauber))

    @fehler_abfangen
    def guide_editor_veroeffentlichen(self, slug: str, version: int) -> dict:
        """Macht eine Version fuer alle sichtbar (auch eine alte) und holt sie gleich selbst."""
        nummer = eingabe.nummer(version)
        if nummer is None:
            return {"fehler": "ungueltig"}
        antwort = self._editor_aufruf(slug, lambda s: s.admin_guide_veroeffentlichen(slug, nummer))
        if "versionen" in antwort:
            self._eigen_holen()
        return antwort

    @fehler_abfangen
    def guide_editor_zuruecknehmen(self, slug: str) -> dict:
        """Nimmt die Veroeffentlichung zurueck: alle sehen wieder den Standard-Guide."""
        antwort = self._editor_aufruf(slug, lambda s: s.admin_guide_zuruecknehmen(slug))
        if "versionen" in antwort:
            self._eigen_holen()
        return antwort

    @fehler_abfangen
    def video_oeffnen(self, slug: str, nr: int, herkunft: str = "standard") -> dict:
        """Oeffnet Video `nr` des Guides `slug` oder der Gruppentaktik (`herkunft` "eigen") im
        Browser. Die Adresse kommt nur aus der Guide-Datei oder dem geprueften Zwischenspeicher,
        nie aus der Oberflaeche; der Host muss erlaubt sein.
        """
        if not isinstance(nr, int) or isinstance(nr, bool) or not 0 <= nr < VIDEO_NR_MAX:
            return {"fehler": "ungueltig"}
        if herkunft not in HERKUENFTE:
            return {"fehler": "ungueltig"}
        try:
            if herkunft == "eigen":
                eigen = eigen_lesen(self._konfig.daten_ordner).get(slug) or {}
                videos = eigen.get("inhalt", {}).get("videos") or []
            else:
                videos = guides.laden(slug).get("videos") or []
        except KeyError:
            return {"fehler": "ungueltig"}
        adresse = video_adresse(videos[nr]) if nr < len(videos) else None
        if adresse is None:
            return {"fehler": "ungueltig"}
        self._browser(adresse)
        return {"ok": True}

    @fehler_abfangen
    def quelle_oeffnen(self, slug: str, kuerzel: str) -> dict:
        """Oeffnet den Link `kuerzel` (etwa "Q1") der Zeile "Mehr zum Boss" im Browser. Die
        Adresse kommt nur aus der Guide-Datei und nur fuer Quellen, die `mehr_zum_boss` zeigt."""
        try:
            guide = guides.laden(slug)
        except (KeyError, TypeError):
            return {"fehler": "ungueltig"}
        treffer = [m for m in guide_ansicht.mehr_zum_boss(guide) if m["quelle"] == kuerzel]
        if not treffer or not adresse_sicher(treffer[0]["url"]):
            return {"fehler": "ungueltig"}
        self._browser(treffer[0]["url"])
        return {"ok": True}

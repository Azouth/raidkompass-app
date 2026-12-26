"""Vertrag der Raid-Anmeldung: Anfragen und Antworten als Pydantic-Modelle, dazu die festen Werte.

Die Routen pruefen ihre Antworten dagegen (`response_model`), damit Server, Discord-Teil und App
dieselbe Form sehen. Zeiten sind UTC-Texte wie `2026-12-19T19:00:00Z`.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# Gruppen der Aufstellung und ihre Reihenfolge im Post und in der App.
GRUPPEN = ("heal", "boon", "dps")
# Rollen und die Gruppe, deren Plaetze sie belegen: hq = Heal-Quick, ha = Heal-Alac.
ROLLE_GRUPPE = {"dps": "dps", "qdps": "boon", "adps": "boon", "hq": "heal", "ha": "heal"}
ROLLEN = tuple(ROLLE_GRUPPE)
# "Kann auch": die fuenf Rollen plus Tank und Kite, ohne Pruefung, hoechstens drei.
KANN = (*ROLLEN, "tank", "kite")
KANN_MAX = 3
STATUS_TERMIN = ("offen", "laeuft", "vorbei", "abgesagt")
# dabei/warteliste/ersatz stehen in der Aufstellung; abgemeldet und entfernt sieht nur die Leitung.
STATUS_ANMELDUNG = ("dabei", "warteliste", "ersatz", "abgemeldet", "entfernt")
WEGE = ("discord", "app")
POST_FEHLER = ("fehlt", "rechte")
# Discord-Nummern (Kanal, Rolle, Nachricht, Person).
DISCORD_NUMMER = r"^[0-9]{15,25}$"

Rolle = Literal["dps", "qdps", "adps", "hq", "ha"]
Kann = Literal["dps", "qdps", "adps", "hq", "ha", "tank", "kite"]
Gruppe = Literal["heal", "boon", "dps"]
TerminStatus = Literal["offen", "laeuft", "vorbei", "abgesagt"]
AnmeldeStatus = Literal["dabei", "warteliste", "ersatz", "abgemeldet", "entfernt"]


class _Streng(BaseModel):
    """Anfragen: unbekannte Felder sind ein Fehler (422), nichts wird still verworfen."""

    model_config = ConfigDict(extra="forbid")


# ------------------------------------------------------------------ Anfragen


class Bedarf(_Streng):
    """Plaetze je Gruppe (Vorlage "Standard 10er": 2 Heal, 2 Boon-DPS, 6 DPS). Zusammen 1 bis
    `termine.plaetze_max` (prueft der Server)."""

    heal: int = Field(ge=0, le=20)
    boon: int = Field(ge=0, le=20)
    dps: int = Field(ge=0, le=20)


class TerminNeu(_Streng):
    """`POST /v1/termine`: Datum und Uhrzeit in der Zeitzone der Gilde (der Server rechnet in UTC
    um; eine Zeit, die es wegen der Zeitumstellung nicht gibt, ist 422 `zeit_gibt_es_nicht`)."""

    titel: str = Field(min_length=1, max_length=80)
    datum: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$", examples=["2026-12-19"])
    uhrzeit: str = Field(pattern=r"^[0-9]{2}:[0-9]{2}$", examples=["20:00"])
    bedarf: Bedarf
    hinweis: str = Field(default="", max_length=200)


class TerminAendern(_Streng):
    """`PATCH /v1/termine/{id}`: nur genannte Felder aendern sich, `datum` und `uhrzeit` nur
    zusammen. `version` ist der gesehene Stand (sonst 409 `veraltet`). `nur_pruefen` zeigt nur,
    wer auf die Warteliste rutschte.
    """

    version: int = Field(ge=0, le=2**53)
    titel: str | None = Field(default=None, min_length=1, max_length=80)
    datum: str | None = Field(default=None, pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    uhrzeit: str | None = Field(default=None, pattern=r"^[0-9]{2}:[0-9]{2}$")
    bedarf: Bedarf | None = None
    hinweis: str | None = Field(default=None, max_length=200)
    nur_pruefen: bool = False


class Absagen(_Streng):
    """`POST /v1/termine/{id}/absagen`: freiwillig mit dem gesehenen Stand."""

    version: int | None = Field(default=None, ge=0, le=2**53)


class Anmeldung(_Streng):
    """`PUT /v1/termine/{id}/anmeldung` und die Discord-Auswahl: neu anmelden, aendern und "Als
    Ersatz" sind derselbe Aufruf. Wechsel in eine volle Gruppe: 409 `rueckfrage`, mit
    `bestaetigt` auf die Warteliste.
    """

    klasse: str = Field(min_length=1, max_length=20, examples=["Necromancer"])
    spez_id: int = Field(ge=0, le=100000, examples=[76])
    rolle: Rolle
    kann: list[Kann] = Field(default_factory=list, max_length=KANN_MAX)
    art: Literal["dabei", "ersatz"] = "dabei"
    bestaetigt: bool = False


class LeadAktion(_Streng):
    """Nachruecken lassen: mit dem gesehenen Stand (zwei Leads gleichzeitig: einer bekommt 409)."""

    version: int = Field(ge=0, le=2**53)


class Entfernen(_Streng):
    """Von der Liste nehmen: Grund freiwillig, sichtbar nur fuer Ersteller und Verwalter."""

    version: int = Field(ge=0, le=2**53)
    grund: str = Field(default="", max_length=200)


class TerminEinstellungen(_Streng):
    """`PUT /v1/gilde/termine` (Verwalter): Post-Kanal, Zeitzone (IANA), Discord-Rollen zum
    Anmelden, Rueckblick-Kanal, Sprache. Fehlt `rueckblick_kanal_id` (App 1.0.1) oder `sprache`,
    bleibt die bisherige Wahl.
    """

    kanal_id: str | None = Field(default=None, pattern=DISCORD_NUMMER)
    zeitzone: str = Field(default="Europe/Berlin", min_length=1, max_length=64)
    rollen: list[str] = Field(default_factory=list, max_length=10)
    probe: bool = False
    rueckblick_kanal_id: str | None = Field(default=None, pattern=DISCORD_NUMMER)
    rueckblick_probe: bool = False
    sprache: str | None = Field(default=None, pattern=r"^[a-z]{2,3}$")


# ------------------------------------------------------------------ Antworten


class Plaetze(BaseModel):
    """Zahl je Gruppe (Bedarf oder belegt)."""

    heal: int
    boon: int
    dps: int


class Ortszeit(BaseModel):
    """Beginn in der Zeitzone der Gilde (zum Bearbeiten in der App)."""

    datum: str
    uhrzeit: str


class Zeile(BaseModel):
    """Eine Anmeldung in der Aufstellung. `name` ist der Discord-Anzeigename, nie der
    GW2-Charaktername; `spez` der englische Name. `weg` und `seit` nur fuer Ersteller und
    Verwalter.
    """

    nr: int
    name: str
    klasse: str
    spez_id: int
    spez: str
    rolle: Rolle
    gruppe: Gruppe
    kann: list[Kann]
    status: AnmeldeStatus
    ich: bool
    lead: bool
    weg: Literal["discord", "app"] | None = None
    seit: str | None = None


class Abgemeldet(BaseModel):
    """Abgemeldete und Entfernte, nur fuer Ersteller und Verwalter (im Post nur die Zahl)."""

    nr: int
    name: str
    seit: str
    grund: str | None = None


class Aufstellung(BaseModel):
    """Dieselbe Gliederung wie der Post: je Gruppe die belegten Plaetze in der Reihenfolge der
    Anmeldung, dann Warteliste und Ersatz. `abgemeldet` und `entfernt` sind fuer Mitglieder None
    (nur die Zahl).
    """

    dabei: dict[Gruppe, list[Zeile]]
    warteliste: list[Zeile]
    ersatz: list[Zeile]
    abgemeldet_zahl: int
    abgemeldet: list[Abgemeldet] | None = None
    entfernt: list[Abgemeldet] | None = None


class EigeneAnmeldung(BaseModel):
    """Die eigene Anmeldung; `platz` ist die Stelle in der Gruppe (dabei) bzw. auf der
    Warteliste, sonst None. Entfernt: nur `status`, neu anmelden geht nicht."""

    nr: int
    status: AnmeldeStatus
    gruppe: Gruppe
    rolle: Rolle
    klasse: str
    spez_id: int
    spez: str
    kann: list[Kann]
    platz: int | None = None


class DiscordStand(BaseModel):
    """Stand des Posts: Kanal, gepostet und aktuell, Fehler (`fehlt`: Post geloescht, `rechte`: Bot
    darf nicht schreiben), `ohne_bot`: Gilde ohne Bot, kein Post.
    """

    kanal_id: str | None
    kanal_name: str | None
    link: str | None
    gepostet: bool
    aktuell: bool
    fehler: Literal["fehlt", "rechte"] | None
    ohne_bot: bool


class RueckblickStand(BaseModel):
    """Rueckblick fuer die Leitung: Entwurf, gepostet (mit Link) oder verworfen. `eigener_kanal`:
    eigener Rueckblick-Kanal der Gilde, sonst Antwort unter dem Termin-Post.
    """

    stand: Literal["entwurf", "gepostet", "verworfen"]
    link: str | None
    eigener_kanal: bool = False
    kanal_name: str | None = None


class TerminKopf(BaseModel):
    """Ein Termin in der Liste: Kopf, Zahlen und die eigene Anmeldung."""

    id: int
    titel: str
    hinweis: str
    beginn: str
    zeitzone: str
    ortszeit: Ortszeit
    anmeldeschluss: str
    status: TerminStatus
    anmelden_offen: bool
    version: int
    ersteller_name: str | None
    ich_ersteller: bool
    darf_verwalten: bool
    bedarf: Plaetze
    belegt: Plaetze
    warteliste_zahl: int
    ersatz_zahl: int
    ich: EigeneAnmeldung | None
    discord: DiscordStand
    abend_id: int | None
    laeuft_seit: str | None  # Start des Raid-Abends aus dem Termin, nur bei `laeuft`.
    rueckblick: RueckblickStand | None  # nur fuer die Leitung


class TerminDetail(TerminKopf):
    """Ein Termin mit Aufstellung (`GET /v1/termine/{id}` und jede Schreib-Route)."""

    aufstellung: Aufstellung


class AdminTermin(BaseModel):
    """Ein Termin in der Admin-Ansicht des Betreibers: Kopf und Zahlen, keine Namen."""

    id: int
    titel: str
    beginn: str
    zeitzone: str
    ortszeit: Ortszeit
    status: TerminStatus
    version: int
    ersteller_name: str | None
    bedarf: Plaetze
    belegt: Plaetze
    warteliste_zahl: int
    ersatz_zahl: int
    discord: DiscordStand


class AdminTermine(BaseModel):
    """`GET /v1/admin/termine?gilde=`: alle Termine einer Gilde, nach Beginn."""

    gilde_id: int
    termine: list[AdminTermin]


class AdminGrund(_Streng):
    """Betreiber sagt ab oder loescht: nur mit Grund."""

    grund: str = Field(min_length=3, max_length=200)


class TerminOrt(BaseModel):
    """Wohin neue Termine und Rueckblicke der Gilde gehen: ob ein Termin-Kanal gesetzt ist und ob
    Rueckblicke in einen eigenen Kanal gehen. `ohne_bot`: kein Discord-Post.
    """

    ohne_bot: bool
    kanal: bool
    kanal_name: str | None
    rueckblick_kanal: bool
    rueckblick_kanal_name: str | None


class TerminListe(BaseModel):
    """`GET /v1/termine`: kommende und laufende Termine plus die letzten 7 Tage, nach Beginn. `ort`
    nur fuer alle, die Termine anlegen duerfen (sonst None); aeltere Apps lesen es nicht.
    """

    server_zeit: str
    termine: list[TerminKopf]
    ort: TerminOrt | None = None


class TerminAntwort(BaseModel):
    """Antwort der Schreib-Routen. `verschoben`: Namen, die (bei `nur_pruefen`: wuerden) wegen
    kleinerer Plaetze auf die Warteliste rutschen."""

    termin: TerminDetail
    verschoben: list[str] = Field(default_factory=list)


class AnmeldeAntwort(BaseModel):
    """Ergebnis einer Anmeldung: wo man steht (`platz` in der Gruppe bzw. auf der Warteliste)."""

    status: AnmeldeStatus
    gruppe: Gruppe
    platz: int | None
    termin: TerminDetail


class Spezialisierung(BaseModel):
    """Eine Spezialisierung: GW2-ID (0 = Core), englischer und deutscher Name."""

    id: int
    name: str
    name_de: str


class Klasse(BaseModel):
    """Eine Klasse mit Core und Elite-Spezialisierungen."""

    id: str
    name_de: str
    spez: list[Spezialisierung]


class Spezialisierungen(BaseModel):
    """`GET /v1/spezialisierungen`: fuer die Auswahl ohne API-Schluessel (wie im Discord)."""

    stand: str
    klassen: list[Klasse]


ProbeErgebnis = Literal["ok", "rechte", "fehlt", "fehler"]


class SpracheWahl(BaseModel):
    """Eine Sprache zur Auswahl: Code und Name in ihr selbst ("English")."""

    code: str
    name: str


class EinstellungenAntwort(BaseModel):
    """`GET/PUT /v1/gilde/termine`. `probe` und `rueckblick_probe`: Ergebnis der Probe-Nachricht
    (`ok`, `rechte`, `fehlt`, `fehler`) oder None. `sprachen`: angebotene Sprachen, die App zeigt
    die Auswahl erst ab zwei.
    """

    kanal_id: str | None
    kanal_name: str | None
    zeitzone: str
    rollen: list[str]
    ohne_bot: bool
    rueckblick_kanal_id: str | None
    rueckblick_kanal_name: str | None
    sprache: str = "de"
    sprachen: list[SpracheWahl] = []
    probe: ProbeErgebnis | None = None
    rueckblick_probe: ProbeErgebnis | None = None


class TerminPush(BaseModel):
    """Live-Push `termin` an die freien Mitglieder der Gilde: nur Nummern. `version` None: der
    Termin ist geloescht (Frist).
    """

    v: Literal[1] = 1
    typ: Literal["termin"] = "termin"
    gilde: int
    termin: int
    version: int | None

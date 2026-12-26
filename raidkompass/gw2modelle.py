"""Pydantic-Modelle der GW2-API-Antworten, reine Logik ohne Netz.

Jedes Modell nimmt nur die Felder, die die App nutzt (`Basis`: unbekannte Felder fallen weg).
`pruefen_gegen` prueft streng und meldet Fehler als `AbrufFehler("format")` ohne Eingabewerte.

`bound_to` ist ein Charaktername: er dient nur dem Vergleich "an diesen Charakter gebunden" und
gehoert nie in Ausgaben oder Protokolle.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Annotated, Any

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    TypeAdapter,
    ValidationError,
    model_validator,
)

from raidkompass.abruf_fehler import AbrufFehler

# ---------------------------------------------------------------- Bausteine fuer Modelle

_STEUERZEICHEN = re.compile(r"[\x00-\x1f\x7f]")


def _ohne_steuerzeichen(wert: str) -> str:
    """Text ohne Steuerzeichen (Zeilenumbruch, Escape): sonst gilt die Antwort als kaputt."""
    if _STEUERZEICHEN.search(wert):
        raise ValueError("steuerzeichen")
    return wert


# Charaktername (GW2 erlaubt 3 bis 19 Zeichen; 40 laesst Luft fuer Sonderfaelle).
Name = Annotated[
    str, StringConstraints(min_length=1, max_length=40), AfterValidator(_ohne_steuerzeichen)
]
# Kurze Kennungen (Platz, Typ, Seltenheit, Recht).
Kurz = Annotated[str, StringConstraints(max_length=60), AfterValidator(_ohne_steuerzeichen)]
# Namen von Items, Vorlagen, Werten.
Text = Annotated[str, StringConstraints(max_length=200), AfterValidator(_ohne_steuerzeichen)]
Id = Annotated[int, Field(ge=0, le=2_147_483_647)]


def _id_aus_text(wert: object) -> object:
    """Item-ID, die die API als Text sendet: "" heisst keine, "24548" ist die Zahl.

    `secondary_suffix_item_id` kommt immer als Text. Andere Texte bleiben Text und scheitern
    danach an der strengen Pruefung (`format`).
    """
    if wert == "":
        return None
    if isinstance(wert, str) and wert.isascii() and wert.isdigit():
        return int(wert)
    return wert


# Optionale Item-ID, die als Zahl, als Zahl-Text oder als "" (keine) kommt.
IdOderLeer = Annotated[Id | None, BeforeValidator(_id_aus_text)]


class Basis(BaseModel):
    """Grundmodell: unbekannte Felder fallen weg (z. B. Beschreibungen, die wir nie speichern)."""

    model_config = ConfigDict(extra="ignore")


class Tokeninfo(Basis):
    """`/v2/tokeninfo` ohne `id` (Schluessel-ID, wird vor der Pruefung entfernt)."""

    name: Text
    permissions: Annotated[list[Kurz], Field(max_length=30)]


class Konto(Basis):
    """`/v2/account`: Kontoname; Fraktalstufe nur mit Recht progression; ob es eine Gilde gibt.
    Gespeichert wird nur, was die App nutzt: keine Erweiterungen, statt Gilden-IDs nur ja/nein in
    `bezugswege`.
    """

    name: Kurz
    fractal_level: Annotated[int, Field(ge=0, le=1000)] | None = None
    gilde: bool = False

    @model_validator(mode="before")
    @classmethod
    def _gilde_statt_ids(cls, daten: object) -> object:
        """`guilds` (Liste von IDs) wird zu `gilde` (ja/nein), bevor etwas gespeichert wird."""
        if not isinstance(daten, dict) or "guilds" not in daten:
            return daten
        gilden = daten["guilds"]
        if not isinstance(gilden, list):
            raise ValueError("guilds")
        return {**{k: v for k, v in daten.items() if k != "guilds"}, "gilde": bool(gilden)}


class Kern(Basis):
    """`/v2/characters/{name}/core`: Name, Klasse, Stufe."""

    name: Name
    profession: Kurz
    level: Annotated[int, Field(ge=0, le=80)]


class Werteauswahl(Basis):
    """Gewaehlte Werte an einem Teil (`stats`)."""

    id: Id
    attributes: dict[Kurz, int] = {}


class Teil(Basis):
    """Ein Eintrag in `equipment` einer Ausruestungsvorlage."""

    id: Id
    slot: Kurz | None = None
    upgrades: Annotated[list[Id], Field(max_length=10)] = []
    infusions: Annotated[list[Id], Field(max_length=10)] = []
    stats: Werteauswahl | None = None
    location: Kurz | None = None
    binding: Kurz | None = None


class Vorlage(Basis):
    """Eine Ausruestungsvorlage (`equipmenttabs`)."""

    tab: Annotated[int, Field(ge=1, le=100)]
    name: Text = ""
    is_active: bool = False
    equipment: Annotated[list[Teil], Field(max_length=100)] = []


class Infusionsplatz(Basis):
    """Infusionsplatz eines Items."""

    flags: Annotated[list[Kurz], Field(max_length=10)] = []
    item_id: Id | None = None


class Attribut(Basis):
    """Ein Wert in `infix_upgrade.attributes`."""

    attribute: Kurz
    modifier: int


class Infix(Basis):
    """Feste Werte eines Items (`details.infix_upgrade`)."""

    id: Id
    attributes: Annotated[list[Attribut], Field(max_length=20)] = []


class ItemDetails(Basis):
    """Was wir aus `details` brauchen; Beschreibungen fallen weg."""

    type: Kurz | None = None
    weight_class: Kurz | None = None
    infusion_slots: Annotated[list[Infusionsplatz], Field(max_length=10)] = []
    infix_upgrade: Infix | None = None
    suffix_item_id: IdOderLeer = None
    secondary_suffix_item_id: IdOderLeer = None
    stat_choices: Annotated[list[Id], Field(max_length=200)] = []
    infusion_upgrade_flags: Annotated[list[Kurz], Field(max_length=10)] = []


class Item(Basis):
    """`/v2/items`: Name, Typ, Seltenheit, Stufe, Flags (z. B. Attuned, Infused), Details und
    Symbol-Adresse (die Build-Seiten zeigen Rune, Sigill und Relikt mit Symbol)."""

    id: Id
    name: Text
    type: Kurz
    rarity: Kurz
    level: Annotated[int, Field(ge=0, le=100)]
    flags: Annotated[list[Kurz], Field(max_length=30)] = []
    details: ItemDetails | None = None
    icon: Text | None = None


class WerteAttribut(Basis):
    """Ein Attribut einer Werte-Kombination."""

    attribute: Kurz
    multiplier: float
    value: int


class Werte(Basis):
    """`/v2/itemstats`: Werte-Kombination (z. B. Berserker)."""

    id: Id
    name: Text
    attributes: Annotated[list[WerteAttribut], Field(max_length=20)] = []


class Angebot(Basis):
    """Kauf- oder Verkaufsseite eines Preises."""

    quantity: Annotated[int, Field(ge=0)]
    unit_price: Annotated[int, Field(ge=0)]


class Preis(Basis):
    """`/v2/commerce/prices`: Preise in Kupfer."""

    id: Id
    buys: Angebot
    sells: Angebot


class Charakter(Basis):
    """`/v2/characters/{name}` mit `v=latest`: nur die angelegte Ausruestung.

    Nur hier steht das Relikt (`slot` "Relic"); in den Vorlagen fehlt es. Taschen, Rezepte und
    alles andere fallen weg.
    """

    equipment: Annotated[list[Teil], Field(max_length=100)] = []


class Waehrung(Basis):
    """Ein Eintrag der Brieftasche (`/v2/account/wallet`); Gold steht in Kupfer."""

    id: Id
    value: Annotated[int, Field(ge=0)]


class Meisterschaft(Basis):
    """Ein Eintrag aus `/v2/account/masteries`."""

    id: Id
    level: Annotated[int, Field(ge=0, le=100)]


class VaultAngebot(Basis):
    """Angebot aus `/v2/wizardsvault/listings` (Preis in Astralem Ruhm)."""

    id: Id
    item_id: Id
    item_count: Annotated[int, Field(ge=0)] = 1
    cost: Annotated[int, Field(ge=0)]


class KontoAngebot(VaultAngebot):
    """Angebot aus `/v2/account/wizardsvault/listings` mit Kaufzaehler.

    2 von 103 echten Angeboten hatten keinen Zaehler: dann bleibt er None (unbekannt).
    """

    purchased: Annotated[int, Field(ge=0)] | None = None
    purchase_limit: Annotated[int, Field(ge=0)] | None = None


ANZAHL = Annotated[int, Field(ge=0, le=1_000_000)]


class Stapel(Basis):
    """Ein belegter Platz in Bank, gemeinsamem Inventar oder Tasche (leere Plaetze sind null) oder
    ein Materiallager-Eintrag. `bound_to` steht nur bei `binding: Character`.
    """

    id: Id
    count: ANZAHL
    binding: Kurz | None = None
    bound_to: Name | None = None
    stats: Werteauswahl | None = None
    upgrades: Annotated[list[Id], Field(max_length=10)] = []
    infusions: Annotated[list[Id], Field(max_length=10)] = []


class Tasche(Basis):
    """Eine Tasche im Inventar eines Charakters."""

    inventory: Annotated[list[Stapel | None], Field(max_length=200)] = []


class Inventar(Basis):
    """`/v2/characters/{name}/inventory`."""

    bags: Annotated[list[Tasche | None], Field(max_length=20)] = []


class BauSpez(Basis):
    """Eine Linie im Build-Tab: Spezialisierung und die drei gewaehlten Trait-IDs (null = keine)."""

    id: Id
    traits: Annotated[list[Id | None], Field(max_length=3)] = []


def _leere_linie(wert: object) -> object:
    """Eine nie belegte Linie sendet die API als `{"id": null, ...}`; sie wird hier wie jede leere
    Linie zu `null`, damit alle Leser nur eine Form kennen.
    """
    if isinstance(wert, dict) and "id" in wert and wert["id"] is None:
        return None
    return wert


Linie = Annotated[BauSpez | None, BeforeValidator(_leere_linie)]


class BauSkills(Basis):
    """Heal, drei Utilities und Elite eines Build-Tabs (null = leer)."""

    heal: Id | None = None
    utilities: Annotated[list[Id | None], Field(max_length=3)] = []
    elite: Id | None = None


class BauTiere(Basis):
    """Tiere des Waldlaeufers je Land und Wasser."""

    terrestrial: Annotated[list[Id | None], Field(max_length=2)] = []
    aquatic: Annotated[list[Id | None], Field(max_length=2)] = []


class Build(Basis):
    """Inhalt eines Build-Tabs.

    Beim Widergaenger bestimmen `legends` die Fertigkeiten; `skills` zeigt dort die zuletzt
    eingestellte Auswahl der Entitaets-Legende, auch wenn sie nicht gewaehlt ist.
    """

    name: Text = ""
    profession: Kurz
    specializations: Annotated[list[Linie], Field(max_length=3)] = []
    skills: BauSkills = BauSkills()
    aquatic_skills: BauSkills | None = None
    legends: Annotated[list[Kurz | None], Field(max_length=2)] = []
    aquatic_legends: Annotated[list[Kurz | None], Field(max_length=2)] = []
    pets: BauTiere | None = None


class Bauplan(Basis):
    """Ein Build-Tab aus `/v2/characters/{name}/buildtabs?tabs=all`."""

    tab: Annotated[int, Field(ge=1, le=100)]
    is_active: bool = False
    build: Build


class Legendaer(Basis):
    """Eintrag der Legendaeren Ruestkammer.

    `count` ist keine Obergrenze je Vorlage.
    """

    id: Id
    count: Annotated[int, Field(ge=0, le=100)]


class Spezialisierung(Basis):
    """`/v2/specializations`: Name, Beruf, Elite ja/nein, Traits und Symbol-Adressen."""

    id: Id
    name: Text
    profession: Kurz
    elite: bool = False
    minor_traits: Annotated[list[Id], Field(max_length=3)] = []
    major_traits: Annotated[list[Id], Field(max_length=9)] = []
    icon: Text | None = None
    background: Text | None = None
    profession_icon: Text | None = None
    profession_icon_big: Text | None = None


class Trait(Basis):
    """`/v2/traits`: nur Name, Symbol und Lage (keine Beschreibung, keine Fakten)."""

    id: Id
    name: Text
    icon: Text | None = None
    specialization: Id | None = None
    tier: Annotated[int, Field(ge=0, le=3)] | None = None
    order: Annotated[int, Field(ge=0, le=2)] | None = None
    slot: Kurz | None = None


class Skill(Basis):
    """`/v2/skills`: nur id, Name, Symbol, Platz und Typ."""

    id: Id
    name: Text
    icon: Text | None = None
    slot: Kurz | None = None
    type: Kurz | None = None


class Waffe(Basis):
    """Eine Waffe eines Berufs in `/v2/professions` (ohne Fertigkeiten)."""

    flags: Annotated[list[Kurz], Field(max_length=10)] = []
    specialization: Id | None = None


class Beruf(Basis):
    """`/v2/professions` mit `v=latest`: Chatcode-Nummer, Paletten, Waffen, Symbole.

    Nur fuer das Pflegewerkzeug; die App fragt Berufe nicht ab.
    """

    id: Kurz
    name: Text
    code: Annotated[int, Field(ge=0, le=255)] | None = None
    icon: Text | None = None
    icon_big: Text | None = None
    skills_by_palette: Annotated[
        list[Annotated[list[Id], Field(min_length=2, max_length=2)]], Field(max_length=2000)
    ] = []
    weapons: dict[Kurz, Waffe] = {}


class Legende(Basis):
    """`/v2/legends` mit `v=latest`: Chatcode-Nummer und Fertigkeiten einer Widergaenger-Legende."""

    id: Kurz
    code: Annotated[int, Field(ge=0, le=255)] | None = None
    swap: Id | None = None
    heal: Id | None = None
    elite: Id | None = None
    utilities: Annotated[list[Id], Field(max_length=3)] = []


CHARAKTERE = Annotated[list[Name], Field(max_length=200)]
VORLAGEN = Annotated[list[Vorlage], Field(max_length=20)]
BAUPLAENE = Annotated[list[Bauplan], Field(max_length=20)]
LEGENDAER = Annotated[list[Legendaer], Field(max_length=2000)]
BRIEFTASCHE = Annotated[list[Waehrung], Field(max_length=500)]
MEISTERSCHAFTEN = Annotated[list[Meisterschaft], Field(max_length=500)]
KONTO_ANGEBOTE = Annotated[list[KontoAngebot], Field(max_length=500)]
ABLAGE = Annotated[list[Stapel | None], Field(max_length=5000)]
MATERIAL = Annotated[list[Stapel], Field(max_length=5000)]


@lru_cache(maxsize=64)
def _adapter(modell: Any) -> TypeAdapter:
    """Ein TypeAdapter je Modell (Bau kostet Zeit, darum einmal)."""
    return TypeAdapter(modell)


def pruefen_gegen(modell: Any, daten: object) -> object:
    """Prueft `daten` streng gegen `modell` und gibt sie als einfaches JSON zurueck.

    Fehler: `AbrufFehler("format")` ohne die Pydantic-Meldung (sie enthielte die Eingabe).
    """
    adapter = _adapter(modell)
    try:
        geprueft = adapter.validate_python(daten, strict=True)
    except (ValidationError, RecursionError, ValueError, TypeError):
        raise AbrufFehler("format") from None
    return adapter.dump_python(geprueft, mode="json")

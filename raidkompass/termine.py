"""Raid-Termine aus Sicht der App. Der Server ist die Quelle; was er schickt, ist fremde Eingabe,
darum lesen die Modelle nur die gezeigten Felder mit festen Typen und Laengen, und eine
unpassende Antwort zeigt "unerwartet".

Dazu: Eingaben vor dem Senden pruefen (nie ein Charaktername), Spezialisierung aus dem aktiven
Build-Tab vorbelegen, naechsten Termin fuer die Startkachel finden.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from raidkompass import eingabe, serverzeit
from raidkompass.konfig import konfig_datei

Rolle = Literal["dps", "qdps", "adps", "hq", "ha"]
Kann = Literal["dps", "qdps", "adps", "hq", "ha", "tank", "kite"]
Gruppe = Literal["heal", "boon", "dps"]
TerminStatus = Literal["offen", "laeuft", "vorbei", "abgesagt"]
AnmeldeStatus = Literal["dabei", "warteliste", "ersatz", "abgemeldet", "entfernt"]

# Laengen grosszuegig ueber denen des Servers: sie halten nur Muell ab, kuerzen nichts.
Name = Annotated[str, StringConstraints(max_length=100)]
Kurz = Annotated[str, StringConstraints(max_length=40)]
Titel = Annotated[str, StringConstraints(max_length=120)]
Lang = Annotated[str, StringConstraints(max_length=400)]
Zahl = Annotated[int, Field(ge=0, le=2**53)]
Zeit = Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")]
DATUM = re.compile(r"^\d{4}-\d{2}-\d{2}$")
UHRZEIT = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
DISCORD_NUMMER = re.compile(r"^[0-9]{15,25}$")
# Link zum Post: nur https auf discord.com mit drei Nummern (Server, Kanal, Nachricht).
DISCORD_LINK = re.compile(r"^https://discord\.com/channels/[0-9]{1,25}/[0-9]{1,25}/[0-9]{1,25}$")


class _Lesen(BaseModel):
    """Antworten des Servers: unbekannte Felder fallen weg, bekannte muessen passen."""

    model_config = ConfigDict(extra="ignore", strict=True)


class Plaetze(_Lesen):
    heal: Annotated[int, Field(ge=0, le=99)]
    boon: Annotated[int, Field(ge=0, le=99)]
    dps: Annotated[int, Field(ge=0, le=99)]


class Ortszeit(_Lesen):
    datum: Annotated[str, StringConstraints(pattern=DATUM.pattern)]
    uhrzeit: Annotated[str, StringConstraints(pattern=r"^\d{2}:\d{2}$")]


class Zeile(_Lesen):
    """Eine Anmeldung in der Aufstellung (Name = Discord-Anzeigename)."""

    nr: Zahl
    name: Name
    klasse: Kurz
    spez_id: Zahl
    spez: Kurz
    rolle: Rolle
    gruppe: Gruppe
    kann: Annotated[list[Kann], Field(max_length=7)]
    status: AnmeldeStatus
    ich: bool
    lead: bool = False
    weg: Literal["discord", "app"] | None = None
    seit: Zeit | None = None


class Abgemeldet(_Lesen):
    nr: Zahl
    name: Name
    seit: Zeit
    grund: Lang | None = None


class Aufstellung(_Lesen):
    dabei: dict[Gruppe, Annotated[list[Zeile], Field(max_length=99)]]
    warteliste: Annotated[list[Zeile], Field(max_length=500)]
    ersatz: Annotated[list[Zeile], Field(max_length=500)]
    abgemeldet_zahl: Zahl
    abgemeldet: Annotated[list[Abgemeldet], Field(max_length=500)] | None = None
    entfernt: Annotated[list[Abgemeldet], Field(max_length=500)] | None = None


class EigeneAnmeldung(_Lesen):
    nr: Zahl
    status: AnmeldeStatus
    gruppe: Gruppe
    rolle: Rolle
    klasse: Kurz
    spez_id: Zahl
    spez: Kurz
    kann: Annotated[list[Kann], Field(max_length=7)]
    platz: Zahl | None = None


class DiscordStand(_Lesen):
    kanal_id: Annotated[str, StringConstraints(pattern=DISCORD_NUMMER.pattern)] | None
    kanal_name: Name | None
    link: Annotated[str, StringConstraints(pattern=DISCORD_LINK.pattern)] | None
    gepostet: bool
    aktuell: bool
    fehler: Literal["fehlt", "rechte"] | None
    ohne_bot: bool


class RueckblickStand(_Lesen):
    """`eigener_kanal`: Rueckblick-Kanal der Gilde (`kanal_name`) statt Antwort unter dem Termin;
    ein Server vor 1.0.2 schickt beides nicht (dann unter dem Termin)."""

    stand: Literal["entwurf", "gepostet", "verworfen"]
    link: Annotated[str, StringConstraints(pattern=DISCORD_LINK.pattern)] | None
    eigener_kanal: bool = False
    kanal_name: Name | None = None


class TerminKopf(_Lesen):
    id: Zahl
    titel: Titel
    hinweis: Lang
    beginn: Zeit
    zeitzone: Kurz
    ortszeit: Ortszeit
    anmeldeschluss: Zeit
    status: TerminStatus
    anmelden_offen: bool
    version: Zahl
    ersteller_name: Name | None
    ich_ersteller: bool
    darf_verwalten: bool
    bedarf: Plaetze
    belegt: Plaetze
    warteliste_zahl: Zahl
    ersatz_zahl: Zahl
    ich: EigeneAnmeldung | None
    discord: DiscordStand
    abend_id: Zahl | None
    # Ein aelterer Server schickt beide nicht (dann None).
    laeuft_seit: Zeit | None = None
    rueckblick: RueckblickStand | None = None


class TerminDetail(TerminKopf):
    aufstellung: Aufstellung


class TerminOrt(_Lesen):
    """Wohin neue Termine und Rueckblicke der Gilde gehen (nur fuer die Leitung)."""

    ohne_bot: bool
    kanal: bool
    kanal_name: Name | None
    rueckblick_kanal: bool
    rueckblick_kanal_name: Name | None


class TerminListe(_Lesen):
    server_zeit: Zeit
    termine: Annotated[list[TerminKopf], Field(max_length=500)]
    # Ein Server vor 1.0.3 schickt `ort` nicht (dann None, die Seite zeigt den Ort nicht).
    ort: TerminOrt | None = None


class TerminAntwort(_Lesen):
    termin: TerminDetail
    verschoben: Annotated[list[Name], Field(max_length=99)] = []


class AnmeldeAntwort(_Lesen):
    status: AnmeldeStatus
    gruppe: Gruppe
    platz: Zahl | None
    termin: TerminDetail


class Ok(_Lesen):
    """Antwort ohne Inhalt (Loeschen)."""

    ok: Literal[True]


class RueckblickVorschau(_Lesen):
    """Antwort auf den Entwurf: Stand, Textzeile, Alt-Text, Bild als PNG in Base64."""

    stand: Literal["entwurf", "gepostet", "verworfen"]
    text: Lang
    alt: Annotated[str, StringConstraints(max_length=1100)]
    bild_png: (
        Annotated[str, StringConstraints(max_length=12_000_000, pattern=r"^[A-Za-z0-9+/=]*$")]
        | None
    )
    eigener_kanal: bool = False  # wie RueckblickStand
    kanal_name: Name | None = None


class AdminTermin(_Lesen):
    """Ein Termin im Admin: Kopf und Zahlen, keine Namen der Angemeldeten."""

    id: Zahl
    titel: Titel
    beginn: Zeit
    zeitzone: Kurz
    ortszeit: Ortszeit
    status: TerminStatus
    version: Zahl
    ersteller_name: Name | None
    bedarf: Plaetze
    belegt: Plaetze
    warteliste_zahl: Zahl
    ersatz_zahl: Zahl
    discord: DiscordStand


class AdminTermine(_Lesen):
    gilde_id: Zahl
    termine: Annotated[list[AdminTermin], Field(max_length=500)]


class Spezialisierung(_Lesen):
    id: Zahl
    name: Kurz
    name_de: Kurz


class Klasse(_Lesen):
    id: Kurz
    name_de: Kurz
    spez: Annotated[list[Spezialisierung], Field(max_length=20)]


class Spezialisierungen(_Lesen):
    stand: Kurz
    klassen: Annotated[list[Klasse], Field(max_length=20)]


def lesen(modell: type[BaseModel], roh: object) -> dict | None:
    """Antwort `roh` als einfache Daten, wenn sie zu `modell` passt, sonst None."""
    try:
        return modell.model_validate(roh).model_dump()
    except ValidationError:
        return None


def regeln() -> dict:
    """Abschnitt `termine` aus `app.json` (Grenzen, Vorlage, Rollen)."""
    return konfig_datei("app.json")["termine"]


def termin_eingabe(daten: object, aendern: bool = False) -> dict | None:
    """Neuer oder geaenderter Termin aus der Oberflaeche, bereinigt fuer den Server; None, wenn
    etwas nicht passt. Beim Aendern sind `version` Pflicht und `nur_pruefen` erlaubt."""
    if not isinstance(daten, dict):
        return None
    r = regeln()
    titel = daten.get("titel")
    hinweis = daten.get("hinweis", "")
    bedarf = daten.get("bedarf")
    if not isinstance(titel, str) or not isinstance(hinweis, str) or not isinstance(bedarf, dict):
        return None
    titel, hinweis = titel.strip(), hinweis.strip()
    if not 1 <= len(titel) <= r["titel_max"] or len(hinweis) > r["hinweis_max"]:
        return None
    if set(bedarf) != set(r["gruppen"]) or not all(eingabe.ganz(bedarf[g]) for g in bedarf):
        return None
    if min(bedarf.values()) < 0 or not 1 <= sum(bedarf.values()) <= r["plaetze_max"]:
        return None
    datum, uhrzeit = daten.get("datum"), daten.get("uhrzeit")
    if not isinstance(datum, str) or not DATUM.match(datum):
        return None
    if not isinstance(uhrzeit, str) or not UHRZEIT.match(uhrzeit):
        return None
    ergebnis = {
        "titel": titel,
        "datum": datum,
        "uhrzeit": uhrzeit,
        "bedarf": {g: bedarf[g] for g in r["gruppen"]},
        "hinweis": hinweis,
    }
    if aendern:
        version = daten.get("version")
        if not eingabe.ganz(version) or version < 0:
            return None
        ergebnis["version"] = version
        ergebnis["nur_pruefen"] = daten.get("nur_pruefen") is True
    return ergebnis


def anmelde_eingabe(daten: object) -> dict | None:
    """Anmeldung aus der Oberflaeche: nur Klasse, Spezialisierungs-ID, Rolle, "kann auch", Art und
    Bestaetigung gehen hinaus; ein Charaktername oder andere Felder fallen weg.
    """
    if not isinstance(daten, dict):
        return None
    r = regeln()
    klasse, spez_id, rolle = daten.get("klasse"), daten.get("spez_id"), daten.get("rolle")
    kann, art = daten.get("kann", []), daten.get("art", "dabei")
    if not isinstance(klasse, str) or not 1 <= len(klasse) <= 20:
        return None
    if not eingabe.ganz(spez_id) or not 0 <= spez_id <= 100000:
        return None
    if rolle not in r["rolle_gruppe"] or art not in ("dabei", "ersatz"):
        return None
    if not isinstance(kann, list) or len(kann) > r["kann_max"]:
        return None
    if any(k not in r["kann"] or k == rolle for k in kann) or len(set(kann)) != len(kann):
        return None
    return {
        "klasse": klasse,
        "spez_id": spez_id,
        "rolle": rolle,
        "kann": list(kann),
        "art": art,
        "bestaetigt": daten.get("bestaetigt") is True,
    }


def vorbelegung(klasse: str, spez_ids: list[int], spezialisierungen: dict | None) -> int:
    """Elite-Spezialisierung aus den Linien des aktiven Build-Tabs, sonst 0 (Core). Die Serverliste
    sagt, welche IDs Elite sind; ohne Liste bleibt es bei Core.
    """
    if not spezialisierungen:
        return 0
    klassen = {k["id"]: k for k in spezialisierungen["klassen"]}
    elite = {s["id"] for s in klassen.get(klasse, {}).get("spez", []) if s["id"] != 0}
    return next((i for i in spez_ids if i in elite), 0)


def _epoche(text: str) -> float:
    """Sekunden aus einer Serverzeit; eine unmoegliche (13. Monat) ist ein Fehler."""
    sekunden = serverzeit.sekunden(text)
    if sekunden is None:
        raise ValueError(f"keine Serverzeit: {text!r}")
    return sekunden


def naechster(termine: list[dict], jetzt: datetime | None = None) -> dict | None:
    """Der Termin fuer die Startkachel: ein laufender, sonst der naechste offene, dessen
    Anmeldeschluss noch nicht vorbei ist (abgesagte und vorbei nie)."""
    jetzt_s = (jetzt or datetime.now(UTC)).timestamp()
    laufend = [t for t in termine if t["status"] == "laeuft"]
    if laufend:
        return min(laufend, key=lambda t: t["beginn"])
    kommend = [
        t for t in termine if t["status"] == "offen" and _epoche(t["anmeldeschluss"]) >= jetzt_s
    ]
    return min(kommend, key=lambda t: t["beginn"]) if kommend else None

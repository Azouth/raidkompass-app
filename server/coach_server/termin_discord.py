"""Knoepfe und Auswahl der Raid-Anmeldung im Discord.

Die Auswahl erscheint nur fuer den Klickenden. Der Server merkt sich zwischen Klicks nichts, der
Zustand steckt in der `custom_id` (`ra1:<aktion>:<termin>:...`, hoechstens 100 Zeichen). Jede ID
ist fremde Eingabe und wird streng geprueft. Eigene Daten loeschen geht immer, auch fuer
Gesperrte.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from pydantic import ValidationError

from coach_server import sprache as sp
from coach_server import termine
from coach_server.dienste import ApiFehler, Dienste
from coach_server.emojis import emojis_laden
from coach_server.spezialisierungen import Spezialisierungen
from coach_server.termin_anzeige import (
    GRUPPEN,
    ROLLEN,
    emoji_klasse,
    emoji_symbol,
    gruppe_name,
    rolle_name,
    rolle_text,
)
from coach_server.termin_post import (
    AKZENT,
    NUR_ICH,
    V2,
    als_text,
    datenschutz_zeile,
    sauber,
    stempel,
)
from coach_server.termine_modelle import KANN, KANN_MAX, ROLLE_GRUPPE, Anmeldung

VORSILBE = "ra1"
KURZ = re.compile(r"ra1:(an|ersatz|um|ab|txt|weg|dl|dlok):([0-9]{1,12})")
LANG = re.compile(
    r"ra1:(v|k|s|r|z|ok|voll):([0-9]{1,12}):([de]):([a-z]{1,20}|x):([0-9]{1,6}|x)"
    r":([a-z]{2,4}|x):([0-9]{1,3})"
)
PERSON_MUSTER = re.compile(r"[0-9]{1,25}")
GESEHEN_S = 900  # so lange gilt eine Interaktions-ID als schon gesehen
ANTWORT, BESTAETIGT, ERSETZEN = 4, 6, 7
# Arten der Bausteine (Components V2)
REIHE, KNOPF, MENUE, TEXT, LINIE, KASTEN = 1, 2, 3, 10, 14, 17
GRUEN, GRAU, BLAU, ROT = 3, 2, 1, 4

# Fehlercodes aus `termine` mit eigenem Satz (`discord.fehler.<code>`); andere: "hat nicht geklappt"
FEHLER = (
    "unbekannt",
    "anmeldung_zu",
    "entfernt",
    "discord_rolle_fehlt",
    "gesperrt",
    "recht_pausiert",
    "ungueltig",
    "nicht_angemeldet",
    "bedingungen_fehlen",
    "vereinbarung_fehlt",
)
ZU = ("abgesagt", "laeuft", "vorbei")  # Stand eines geschlossenen Termins (`discord.zu.<stand>`)


def _t(sprache: str, schluessel: str, **werte) -> str:
    """Text unter `discord.` in `sprache`."""
    return sp.t(sprache, f"discord.{schluessel}", **werte)


def _fehler_text(code: str, sprache: str) -> str:
    """Satz zu einem Fehlercode aus `termine`."""
    return _t(sprache, f"fehler.{code}" if code in FEHLER else "antwort.fehler")


@dataclass(frozen=True)
class Wahl:
    """Was jemand in der Auswahl schon gewaehlt hat; steckt ganz in der custom_id."""

    art: str = "d"  # d: dabei, e: Ersatz
    klasse: str | None = None  # Klassen-ID wie in der Liste ("Necromancer")
    spez: int | None = None  # 0 = Core
    rolle: str | None = None
    kann: tuple[str, ...] = ()

    def id(self, aktion: str, termin: int) -> str:
        """Die custom_id fuer einen Knopf oder ein Menue mit diesem Zustand."""
        teile = [
            VORSILBE,
            aktion,
            str(termin),
            self.art,
            (self.klasse or "x").lower(),
            "x" if self.spez is None else str(self.spez),
            self.rolle or "x",
            str(sum(1 << KANN.index(k) for k in self.kann)),
        ]
        return ":".join(teile)

    @property
    def fertig(self) -> bool:
        """Klasse, Spezialisierung und Rolle sind gewaehlt."""
        return self.klasse is not None and self.spez is not None and self.rolle is not None


@dataclass(frozen=True)
class Klick:
    """Ein geprueft gelesener Klick: Aktion, Termin, Zustand der Auswahl (nur bei langen IDs)."""

    aktion: str
    termin: int
    wahl: Wahl | None = None


def _klassen(liste: Spezialisierungen) -> dict[str, dict]:
    """Klassen-ID klein -> Klasse aus der Liste."""
    return {k["id"].lower(): k for k in liste.klassen}


def kann_aus(maske: int) -> tuple[str, ...] | None:
    """Bitmaske -> "kann auch"; None bei unbekannten Bits oder mehr als `KANN_MAX`."""
    if maske >= 1 << len(KANN):
        return None
    kann = tuple(k for i, k in enumerate(KANN) if maske >> i & 1)
    return kann if len(kann) <= KANN_MAX else None


def lesen(custom_id: str, liste: Spezialisierungen) -> Klick | None:
    """Liest und prueft eine custom_id; None, wenn sie nicht passt."""
    if len(custom_id) > 100:
        return None
    kurz = KURZ.fullmatch(custom_id)
    if kurz:
        return Klick(kurz.group(1), int(kurz.group(2)))
    lang = LANG.fullmatch(custom_id)
    if lang is None:
        return None
    aktion, termin, art, klasse, spez, rolle, maske = lang.groups()
    klassen = _klassen(liste)
    if klasse != "x" and klasse not in klassen:
        return None
    klasse_id = klassen[klasse]["id"] if klasse != "x" else None
    spez_id = None if spez == "x" else int(spez)
    if spez_id is not None and (klasse_id is None or liste.name(klasse_id, spez_id) is None):
        return None
    if rolle != "x" and rolle not in ROLLE_GRUPPE:
        return None
    kann = kann_aus(int(maske))
    if kann is None:
        return None
    wahl = Wahl(art, klasse_id, spez_id, None if rolle == "x" else rolle, kann)
    return Klick(aktion, int(termin), wahl)


def _dict(wert: object) -> dict:
    """Teil der Interaktion als dict; alles andere wird zu {}."""
    return wert if isinstance(wert, dict) else {}


def _person(daten: dict) -> tuple[str, str, list[str]] | None:
    """(Discord-ID, Anzeigename in der Gilde, Discord-Rollen) des Klickenden."""
    mitglied = _dict(daten.get("member"))
    nutzer = _dict(mitglied.get("user"))
    discord_id = str(nutzer.get("id", ""))
    if not PERSON_MUSTER.fullmatch(discord_id):
        return None
    name = next(
        (
            str(n)
            for n in (mitglied.get("nick"), nutzer.get("global_name"), nutzer.get("username"))
            if isinstance(n, str) and n.strip()
        ),
        "Unbekannt",
    )
    rollen = mitglied.get("roles")
    rollen = (
        [str(r) for r in rollen if isinstance(r, str | int)] if isinstance(rollen, list) else []
    )
    return discord_id, name, rollen


# ------------------------------------------------------------------ Bausteine der Antworten


def _text(inhalt: str) -> dict:
    return {"type": TEXT, "content": inhalt}


def _knopf(name: str, custom_id: str, stil: int = GRAU, aus: bool = False) -> dict:
    knopf = {"type": KNOPF, "style": stil, "label": name, "custom_id": custom_id}
    if aus:
        knopf["disabled"] = True
    return knopf


def _reihe(*bausteine: dict) -> dict:
    return {"type": REIHE, "components": list(bausteine)}


def _emoji(emojis: dict[str, str], name: str) -> dict:
    """Emoji fuer eine Menue-Option; leer, wenn es nicht hochgeladen ist."""
    return {"emoji": {"id": emojis[name], "name": name}} if name in emojis else {}


def _menue(custom_id: str, platzhalter: str, optionen: list[dict], mehr: int = 1) -> dict:
    menue = {
        "type": MENUE,
        "custom_id": custom_id,
        "placeholder": platzhalter,
        "options": optionen,
    }
    if mehr > 1:
        menue.update(min_values=0, max_values=min(mehr, len(optionen)))
    return menue


def _antwort(art: int, bausteine: list[dict]) -> dict:
    """Antwort nur fuer den Klickenden in einem Glas-Kasten (Components V2)."""
    return {
        "type": art,
        "data": {
            "flags": V2 | NUR_ICH,
            "components": [{"type": KASTEN, "accent_color": AKZENT, "components": bausteine}],
            "allowed_mentions": {"parse": []},
        },
    }


def hinweis(inhalt: str, art: int, *reihen: dict) -> dict:
    """Kurzer Satz nur fuer den Klickenden, optional mit Knoepfen."""
    return _antwort(art, [_text(inhalt), *reihen])


def _spez_name(liste: Spezialisierungen, klasse: str, spez: int) -> str:
    return liste.name(klasse, spez) or klasse


def _kurz(liste: Spezialisierungen, wahl: Wahl, sprache: str) -> str:
    """ "Ritualist · DPS" fuer Knoepfe und Bestaetigung."""
    return f"{_spez_name(liste, wahl.klasse, wahl.spez)} · {rolle_name(wahl.rolle, sprache)}"


def _stand(ich: dict, termin: dict, sprache: str) -> str:
    """Wo jemand steht: "dabei, Platz 3 von 6 bei DPS" / "Warteliste, Platz 1" / "Ersatz"."""
    gruppe = gruppe_name(ich["gruppe"], sprache)
    if ich["status"] == "dabei":
        bedarf = termin["bedarf"][ich["gruppe"]]
        return _t(sprache, "auswahl.stand_dabei", platz=ich["platz"], bedarf=bedarf, gruppe=gruppe)
    if ich["status"] == "warteliste":
        return _t(sprache, "auswahl.stand_warteliste", gruppe=gruppe, platz=ich["platz"])
    return _t(sprache, "bank.ersatz")


def _beschreibung(eintrag: dict, sprache: str) -> dict:
    """Zweite Zeile einer Klasse oder Spezialisierung im Menue: ihr Name im Spiel der Sprache
    (`name_de`); die Liste kennt Namen sonst nur englisch wie im Label, dann bleibt sie weg."""
    name = eintrag.get(f"name_{sprache}")
    return {"description": name} if name else {}


def _angemeldet(termin: dict) -> dict | None:
    """Die eigene Anmeldung, wenn sie in der Aufstellung steht (dabei, Warteliste, Ersatz)."""
    ich = termin.get("ich")
    return ich if ich and ich["status"] in termine.OFFEN else None


def auswahl(
    d: Dienste, termin: dict, wahl: Wahl, letzte: Wahl | None, art: int, sprache: str
) -> dict:
    """Die Auswahl: erst Klasse, dann Spezialisierung, Rolle, "kann auch" und die Knoepfe. `letzte`:
    "Wie letztes Mal" (nur ohne aktuelle Anmeldung).
    """
    liste = d.spezialisierungen
    emojis = emojis_laden(d.konfig.datenbank.parent)
    t = termin["id"]
    ich = _angemeldet(termin)
    titel = sauber(termin["titel"])
    if ich:
        rolle = rolle_name(ich["rolle"], sprache)
        jetzt = f"{_spez_name(liste, ich['klasse'], ich['spez_id'])} · {rolle}"
        stand = _stand(ich, termin, sprache)
        kopf = _t(sprache, "auswahl.deine", titel=titel, jetzt=jetzt, stand=stand)
    else:
        kopf = _t(sprache, "auswahl.ersatz" if wahl.art == "e" else "auswahl.anmelden", titel=titel)
    bausteine = [_text(f"{kopf}\n{stempel(termin['beginn'], 'F')}")]
    if letzte is not None and ich is None and wahl.klasse is None:
        name = _t(sprache, "auswahl.wie_letztes_mal", wahl=_kurz(liste, letzte, sprache))
        bausteine.append(_reihe(_knopf(name[:80], replace(letzte, art=wahl.art).id("ok", t), BLAU)))
    klassen = [
        {
            "label": k["id"],
            "value": k["id"].lower(),
            **_beschreibung(k, sprache),
            "default": k["id"] == wahl.klasse,
            **_emoji(emojis, emoji_klasse(k["id"])),
        }
        for k in liste.klassen
    ]
    bausteine.append(_reihe(_menue(wahl.id("k", t), _t(sprache, "auswahl.klasse"), klassen)))
    if wahl.klasse is not None:
        klasse = _klassen(liste)[wahl.klasse.lower()]
        core = {"description": _t(sprache, "auswahl.core_text")}
        spez = [
            {
                "label": _t(sprache, "core") if s["id"] == 0 else s["name"],
                "value": str(s["id"]),
                **(core if s["id"] == 0 else _beschreibung(s, sprache)),
                "default": s["id"] == wahl.spez,
            }
            for s in klasse["spez"]
        ]
        rollen = [
            {
                "label": rolle_name(r, sprache),
                "value": r,
                "description": rolle_text(r, sprache),
                "default": r == wahl.rolle,
                **_emoji(emojis, emoji_symbol(ROLLEN[r])),
            }
            for r in ROLLE_GRUPPE
        ]
        kann = [
            {
                "label": rolle_name(k, sprache),
                "value": k,
                "description": rolle_text(k, sprache),
                "default": k in wahl.kann,
            }
            for k in KANN
            if k != wahl.rolle
        ]
        bereit = not wahl.fertig
        bausteine += [
            _reihe(_menue(wahl.id("s", t), _t(sprache, "auswahl.spez"), spez)),
            _reihe(_menue(wahl.id("r", t), _t(sprache, "auswahl.rolle"), rollen)),
            _reihe(_menue(wahl.id("z", t), _t(sprache, "auswahl.kann"), kann, KANN_MAX)),
            _reihe(
                _knopf(
                    _t(sprache, "knopf.anmelden"), replace(wahl, art="d").id("ok", t), GRUEN, bereit
                ),
                _knopf(
                    _t(sprache, "knopf.ersatz"), replace(wahl, art="e").id("ok", t), GRAU, bereit
                ),
                _knopf(_t(sprache, "knopf.abbrechen"), f"{VORSILBE}:weg:{t}"),
            ),
        ]
    tage = d.betrieb["termine"]["loeschen_nach_tage"]
    url = f"{d.konfig.oeffentliche_url}/datenschutz"
    bausteine.append(_text(datenschutz_zeile(url, tage, sprache)))
    return _antwort(art, bausteine)


def _gewaehlt(d: Dienste, klick: Klick, werte: list) -> Wahl | None:
    """Neuer Zustand nach einem Menue (k, s, r, z); None, wenn ein Wert nicht passt."""
    wahl = klick.wahl
    werte = [str(w) for w in werte if isinstance(w, str)]
    if klick.aktion == "v":
        return wahl
    if klick.aktion == "z":
        if len(werte) > KANN_MAX or any(w not in KANN or w == wahl.rolle for w in werte):
            return None
        return replace(wahl, kann=tuple(k for k in KANN if k in werte))
    if len(werte) != 1:
        return None
    wert = werte[0]
    if klick.aktion == "k":
        klasse = _klassen(d.spezialisierungen).get(wert)
        if klasse is None:
            return None
        if klasse["id"] == wahl.klasse:
            return wahl
        return replace(wahl, klasse=klasse["id"], spez=None)
    if klick.aktion == "s":
        if not wert.isdigit() or d.spezialisierungen.name(wahl.klasse or "", int(wert)) is None:
            return None
        return replace(wahl, spez=int(wert))
    if wert not in ROLLE_GRUPPE:  # r
        return None
    return replace(wahl, rolle=wert, kann=tuple(k for k in wahl.kann if k != wert))


def _letzte(d: Dienste, gilde_id: int, discord_id: str) -> Wahl | None:
    """ "Wie letztes Mal": die juengste Anmeldung in dieser Gilde, wenn es sie noch gibt."""
    with d.db.verbinden() as c:
        z = termine.letzte_anmeldung(c, gilde_id, discord_id)
    if z is None or d.spezialisierungen.name(z["klasse"], z["spez_id"]) is None:
        return None
    kann = tuple(k for k in KANN if k in z["kann"] and k != z["rolle"])[:KANN_MAX]
    return Wahl("d", z["klasse"], z["spez_id"], z["rolle"], kann)


def _vorbelegt(termin: dict, art: str) -> Wahl:
    """Die Auswahl, vorbelegt mit der eigenen Anmeldung (Aendern)."""
    ich = _angemeldet(termin)
    if ich is None:
        return Wahl(art)
    kann = tuple(k for k in KANN if k in ich["kann"] and k != ich["rolle"])[:KANN_MAX]
    return Wahl(art, ich["klasse"], ich["spez_id"], ich["rolle"], kann)


def _bestaetigung(d: Dienste, ergebnis: dict, wahl: Wahl, art: int, sprache: str) -> dict:
    """Nach dem Anmelden: wo du stehst, Knoepfe Aendern und Abmelden."""
    termin = ergebnis["termin"]
    t = termin["id"]
    gruppe = gruppe_name(ergebnis["gruppe"], sprache)
    was = _kurz(d.spezialisierungen, wahl, sprache)
    platz = ergebnis["platz"]
    if ergebnis["status"] == "dabei":
        bedarf = termin["bedarf"][ergebnis["gruppe"]]
        satz = _t(sprache, "antwort.dabei", was=was, platz=platz, bedarf=bedarf, gruppe=gruppe)
    elif ergebnis["status"] == "warteliste":
        satz = _t(sprache, "antwort.warteliste", gruppe=gruppe, platz=platz)
    else:
        satz = _t(sprache, "antwort.ersatz", was=was)
    bild = d.betrieb["termine"]["post_art"] == "bild"
    satz += "\n" + _t(sprache, "antwort.bild_gleich" if bild else "antwort.post_gleich")
    knoepfe = _reihe(
        _knopf(_t(sprache, "knopf.aendern"), f"{VORSILBE}:um:{t}"),
        _knopf(_t(sprache, "knopf.abmelden"), f"{VORSILBE}:ab:{t}"),
    )
    return hinweis(satz, art, knoepfe)


def _gruppe_oder(gruppe: object, ersatz: str, sprache: str) -> str:
    """Name einer Gruppe aus dem Zusatz eines Fehlers; unbekannt: `ersatz` (Textschluessel)."""
    if gruppe in GRUPPEN:
        return gruppe_name(gruppe, sprache)
    return _t(sprache, ersatz)


def _rueckfrage(fehler: ApiFehler, klick: Klick, art: int, sprache: str) -> dict:
    """Rueckfrage beim Wechsel aus einem Platz in eine volle Gruppe."""
    zusatz = fehler.zusatz or {}
    neu = _gruppe_oder(zusatz.get("gruppe"), "antwort.rueckfrage_gruppe", sprache)
    alt = _gruppe_oder(zusatz.get("frei_wird"), "antwort.rueckfrage_platz", sprache)
    satz = _t(sprache, "antwort.rueckfrage", neu=neu, alt=alt)
    knoepfe = _reihe(
        _knopf(_t(sprache, "knopf.bestaetigen"), klick.wahl.id("voll", klick.termin), BLAU),
        _knopf(_t(sprache, "knopf.zurueck"), klick.wahl.id("v", klick.termin)),
    )
    return hinweis(satz, art, knoepfe)


def _fehler(fehler: ApiFehler, art: int, sprache: str) -> dict:
    """Ein ApiFehler aus `termine` als Satz fuer den Klickenden."""
    return hinweis(_fehler_text(fehler.code, sprache), art)


def _daten_knopf(termin_id: int, sprache: str) -> dict:
    """Knopf "Meine Daten löschen": fragt erst nach, dann loescht `dlok`."""
    return _knopf(_t(sprache, "knopf.daten_loeschen"), f"{VORSILBE}:dl:{termin_id}")


async def _ohne_anmeldung(
    d: Dienste, k: Klick, gilde_id: int, discord_id: str, termin: dict, art: int, sprache: str
) -> dict:
    """Als Text, Nichts aendern und Meine Daten loeschen: auch bei geschlossenem Termin."""
    t = k.termin
    if k.aktion == "txt":
        bank = d.betrieb["termine"]["zeilen_warteliste_max"]
        antwort = als_text(termin, emojis_laden(d.konfig.datenbank.parent), bank, sprache)
        antwort["data"]["components"][0]["components"].append(_reihe(_daten_knopf(t, sprache)))
        return antwort
    if k.aktion == "weg":
        return hinweis(_t(sprache, "antwort.nichts_geaendert"), art)
    if k.aktion == "dl":
        with d.db.verbinden() as c:
            zahl = termine.discord_eintraege(c, gilde_id, discord_id)
        if not zahl:
            return hinweis(_t(sprache, "antwort.nichts_gespeichert"), art)
        wo = (
            _t(sprache, "antwort.ein_termin")
            if zahl == 1
            else _t(sprache, "antwort.termine", zahl=zahl)
        )
        knoepfe = _reihe(
            _knopf(_t(sprache, "knopf.ja_loeschen"), f"{VORSILBE}:dlok:{t}", ROT),
            _knopf(_t(sprache, "knopf.abbrechen"), f"{VORSILBE}:weg:{t}"),
        )
        return hinweis(_t(sprache, "antwort.loeschen_frage", wo=wo), art, knoepfe)
    zahl = await termine.discord_daten_loeschen(d, gilde_id, discord_id)
    if not zahl:
        return hinweis(_t(sprache, "antwort.nichts_mehr"), art)
    return hinweis(_t(sprache, "antwort.geloescht"), art)


# ------------------------------------------------------------------ Eingang


async def klick(d: Dienste, daten: dict) -> dict:
    """Auswertung fuer die Weiche: prueft den Klick (7.2) und antwortet in einem Schritt."""
    eingabe = _dict(daten.get("data"))
    k = lesen(str(eingabe.get("custom_id", "")), d.spezialisierungen)
    sprache = sp.des_klicks(daten, d.betrieb)  # die Gilde ist noch unbekannt
    if k is None:
        return hinweis(_t(sprache, "antwort.knopf_alt"), ANTWORT)
    if not d.begrenzer.erlaubt("termin_interaktion", str(daten.get("id", "")), 1, GESEHEN_S):
        return {"type": BESTAETIGT}  # dieselbe Interaktion noch einmal: nichts tun
    nachricht = _dict(daten.get("message"))
    flags = nachricht.get("flags")
    fluechtig = isinstance(flags, int) and bool(flags & NUR_ICH)  # Antwort nur fuer dich
    art = ERSETZEN if fluechtig else ANTWORT
    guild = str(daten.get("guild_id") or "")
    person = _person(daten)
    if not guild or person is None:
        return hinweis(_t(sprache, "antwort.nur_server"), art)
    discord_id, name, rollen = person
    with d.db.verbinden() as c:
        g = c.execute(
            "SELECT id, status, ohne_bot, sprache FROM gilden WHERE discord_guild_id = ?", (guild,)
        ).fetchone()
        if g is not None:
            sprache = sp.des_klicks(daten, d.betrieb, sp.der_gilde(g["sprache"], d.betrieb))
        if g is not None and g["status"] == "pausiert" and not g["ohne_bot"]:
            return hinweis(_t(sprache, "antwort.pausiert"), art)
        if g is None or g["status"] != "aktiv" or g["ohne_bot"]:
            return hinweis(_fehler_text("unbekannt", sprache), art)
        am_post = termine.termin_zur_nachricht(c, guild, str(nachricht.get("id", "")))
    gilde_id = g["id"]
    weg = _fehler_text("unbekannt", sprache)
    if not fluechtig and am_post != (gilde_id, k.termin):
        return hinweis(weg, art)
    try:
        termin = termine.detail(d, k.termin, gilde_id, discord_id)
    except ApiFehler:
        return hinweis(weg, art)
    kanal = str(daten.get("channel_id") or _dict(daten.get("channel")).get("id", ""))
    if fluechtig and termin["discord"]["kanal_id"] != kanal:
        return hinweis(weg, art)
    if not termine.klick_erlaubt(d, discord_id):
        return hinweis(_t(sprache, "antwort.zu_viele"), art)
    if k.aktion in ("txt", "weg", "dl", "dlok"):
        return await _ohne_anmeldung(d, k, gilde_id, discord_id, termin, art, sprache)
    if not termin["anmelden_offen"]:
        zu = termin["status"]
        satz = _t(sprache, f"zu.{zu}") if zu in ZU else _fehler_text("anmeldung_zu", sprache)
        return hinweis(satz, art)
    try:
        with d.db.verbinden() as c:
            termine.discord_person(d, c, gilde_id, discord_id, name, rollen)
    except ApiFehler as fehler:
        return _fehler(fehler, art, sprache)
    if (termin.get("ich") or {}).get("status") == "entfernt":
        return hinweis(_fehler_text("entfernt", sprache), art)
    return await _handeln(d, k, termin, gilde_id, person, eingabe, art, sprache)


async def _handeln(
    d: Dienste,
    k: Klick,
    termin: dict,
    gilde_id: int,
    person: tuple[str, str, list[str]],
    eingabe: dict,
    art: int,
    sprache: str,
) -> dict:
    """Die eigentliche Aktion, nachdem alle Pruefungen bestanden sind."""
    discord_id, name, rollen = person
    if k.aktion in ("an", "ersatz", "um"):
        ich = _angemeldet(termin)
        ersatz = k.aktion == "ersatz" or (k.aktion == "um" and ich and ich["status"] == "ersatz")
        wahl_art = "e" if ersatz else "d"
        letzte = None if ich else _letzte(d, gilde_id, discord_id)
        return auswahl(d, termin, _vorbelegt(termin, wahl_art), letzte, art, sprache)
    if k.aktion == "ab":
        try:
            await termine.abmelden(d, k.termin, gilde_id, discord_id, name, rollen=rollen)
        except ApiFehler as fehler:
            if fehler.code != "nicht_angemeldet":
                return _fehler(fehler, art, sprache)
            anmelden = _knopf(_t(sprache, "knopf.anmelden"), f"{VORSILBE}:an:{k.termin}", GRUEN)
            return hinweis(_fehler_text("nicht_angemeldet", sprache), art, _reihe(anmelden))
        knopf = _knopf(_t(sprache, "knopf.wieder_anmelden"), f"{VORSILBE}:an:{k.termin}")
        daten_knopf = _daten_knopf(k.termin, sprache)
        return hinweis(_t(sprache, "antwort.abgemeldet"), art, _reihe(knopf, daten_knopf))
    if k.aktion in ("v", "k", "s", "r", "z"):
        wahl = _gewaehlt(d, k, eingabe.get("values") if k.aktion != "v" else [])
        if wahl is None:
            return hinweis(_fehler_text("ungueltig", sprache), art)
        return auswahl(d, termin, wahl, None, art, sprache)
    # ok / voll
    wahl = k.wahl
    if not wahl.fertig:
        return hinweis(_fehler_text("ungueltig", sprache), art)
    try:
        auswahl_neu = Anmeldung(
            klasse=wahl.klasse,
            spez_id=wahl.spez,
            rolle=wahl.rolle,
            kann=list(wahl.kann),
            art="ersatz" if wahl.art == "e" else "dabei",
            bestaetigt=k.aktion == "voll",
        )
    except ValidationError:
        return hinweis(_fehler_text("ungueltig", sprache), art)
    try:
        ergebnis = await termine.anmelden(
            d, k.termin, gilde_id, discord_id, name, auswahl_neu, rollen=rollen
        )
    except ApiFehler as fehler:
        if fehler.code == "rueckfrage":
            return _rueckfrage(fehler, k, art, sprache)
        return _fehler(fehler, art, sprache)
    return _bestaetigung(d, ergebnis, wahl, art, sprache)

"""Der Termin-Post im Gilden-Discord: Inhalt aus dem Termin bauen, immer ganz aus der Datenbank.

Namen kommen als Text, nie als Erwaehnung; Titel, Hinweis und Namen sind fremde Eingaben und
werden entwertet, `allowed_mentions` ist leer. Uhrzeiten sind Discord-Zeitstempel.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from coach_server import sprache as sp
from coach_server.bot import entwerten
from coach_server.termin_anzeige import (
    BANK,
    GRUPPEN,
    bank_info,
    bank_name,
    emoji_klasse,
    emoji_symbol,
    gruppe_name,
    gruppe_von,
    rolle_name,
)
from coach_server.uhr import text_zeit

V2 = 1 << 15  # IS_COMPONENTS_V2
NUR_ICH = 1 << 6  # EPHEMERAL
AKZENT = 0xB678E0  # Violett
TEXT_MAX = 4000  # Alle Textbausteine einer V2-Nachricht zusammen.
BAUSTEINE_MAX = 40
ALT_MAX = 1024


def sauber(text: str) -> str:
    """Eine Zeile ohne Zeilenumbrueche und Steuerzeichen, Formatierung entwertet."""
    return entwerten(" ".join(str(text).split()))


def ortszeit(utc_text: str, zone: str) -> datetime:
    """UTC-Text (`uhr.zeit_text`) in der Zeitzone der Gilde."""
    return text_zeit(utc_text).astimezone(ZoneInfo(zone))


def zeit_kurz(zeit: datetime, sprache: str, mit_zone: bool = True) -> str:
    """Gildenzeit fuer das Bild, z. B. "Sa 19.12. · 20:00 MEZ" (Leser-Zone unbekannt)."""
    return sp.datum_kurz(zeit, sprache, mit_zone)


def stempel(utc_text: str, stil: str) -> str:
    """Discord-Zeitstempel `<t:UNIX:STIL>`: jeder Leser sieht ihn in seiner Zeitzone."""
    return f"<t:{int(text_zeit(utc_text).timestamp())}:{stil}>"


def emoji(emojis: dict[str, str], name: str) -> str:
    """App-Emoji als Text `<:name:id> ` oder leer, wenn es (noch) nicht hochgeladen ist."""
    nummer = emojis.get(name)
    return f"<:{name}:{nummer}> " if nummer else ""


def _alle_dabei(t: dict) -> list[dict]:
    """Alle belegten Plaetze in der Reihenfolge Heal, Boon-DPS, DPS."""
    return [z for g in GRUPPEN for z in t["aufstellung"]["dabei"].get(g, [])]


def _person(z: dict) -> dict:
    """Eine Zeile fuer das Bild."""
    return {
        "name": z["name"],
        "klasse": z["klasse"],
        "spez": z["spez"],
        "rolle": z["rolle"],
        "gruppe": z["gruppe"],
        "kann": list(z["kann"]),
        "lead": bool(z.get("lead")),
    }


def status_text(t: dict, sprache: str) -> str:
    """Kurzer Stand fuer Bild und Text, wenn der Termin nicht mehr offen ist."""
    if t["status"] not in ("laeuft", "vorbei", "abgesagt"):
        return ""
    return sp.t(sprache, f"discord.status.{t['status']}")


def bild_daten(t: dict, gilde: str, jetzt: datetime, bank_max: int, sprache: str) -> dict:
    """Daten fuer `glas_bild.aufstellung` (Aufbau dort im Modultext)."""
    a = t["aufstellung"]
    zone = t["zeitzone"]
    return {
        "sprache": sprache,
        "gilde": gilde,
        "titel": t["titel"],
        "zeit": zeit_kurz(ortszeit(t["beginn"], zone), sprache),
        "lead": t.get("ersteller_name") or None,  # Konto des Erstellers geloescht: kein "Lead"
        "status": t["status"],
        "status_text": status_text(t, sprache),
        "bedarf": dict(t["bedarf"]),
        "dabei": [_person(z) for z in _alle_dabei(t)],
        "warteliste": [_person(z) for z in a["warteliste"]],
        "ersatz": [_person(z) for z in a["ersatz"]],
        "abgemeldet": a["abgemeldet_zahl"],
        "stand": zeit_kurz(jetzt.astimezone(ZoneInfo(zone)), sprache, False).replace(" ·", ""),
        "bank_max": bank_max,
    }


def zaehlzeile(t: dict, sprache: str) -> str:
    """ "**9/10** · Heal 2/2 · Boon-DPS 1/2 · DPS 6/6 · Warteliste 1 · Ersatz 1" (Gruppen ohne
    Plaetze fallen weg)."""
    bedarf, belegt = t["bedarf"], t["belegt"]
    teile = [f"**{sum(belegt.values())}/{sum(bedarf.values())}**"]
    teile += [f"{gruppe_name(g, sprache)} {belegt[g]}/{bedarf[g]}" for g in GRUPPEN if bedarf[g]]
    teile += [f"{bank_name(art, sprache)} {t[f'{art}_zahl']}" for art in BANK]
    return " · ".join(teile)


def _kurz(z: dict, sprache: str) -> str:
    """ "Ritualist, DPS" fuer den Alt-Text."""
    return f"{z['spez']}, {rolle_name(z['rolle'], sprache)}"


def alt_text(t: dict, sprache: str) -> str:
    """Alt-Text des Bildes mit der ganzen Aufstellung (Screenreader, Handy; hoechstens 1024)."""
    a = t["aufstellung"]
    bedarf = t["bedarf"]
    titel = " ".join(t["titel"].split())
    belegt, plaetze = sum(t["belegt"].values()), sum(bedarf.values())
    teile = [sp.t(sprache, "discord.alt.kopf", titel=titel, belegt=belegt, plaetze=plaetze)]
    if t["status"] != "offen":
        teile.append(f"{status_text(t, sprache)}.")
    for g in GRUPPEN:
        if not bedarf[g]:
            continue
        drin = a["dabei"].get(g, [])
        namen = "; ".join(f"{' '.join(z['name'].split())} ({_kurz(z, sprache)})" for z in drin)
        frei = bedarf[g] - len(drin)
        rest = sp.t(sprache, "discord.alt.frei", frei=frei) if frei > 0 else ""
        teile.append(
            sp.t(
                sprache,
                "discord.alt.gruppe",
                name=gruppe_name(g, sprache),
                drin=len(drin),
                bedarf=bedarf[g],
                namen=namen or sp.t(sprache, "discord.niemand"),
                rest=rest,
            )
        )
    for art in BANK:
        if a[art]:
            namen = "; ".join(
                f"{' '.join(z['name'].split())} ({_kurz(z, sprache)})" for z in a[art]
            )
            teile.append(f"{bank_name(art, sprache)}: {namen}.")
    ganz = " ".join(teile)
    return ganz if len(ganz) <= ALT_MAX else ganz[: ALT_MAX - 2] + " …"


def _zeile(
    z: dict, emojis: dict[str, str], sprache: str, platz: int | None = None, kurz: bool = False
) -> str:
    """Eine Zeile der Text-Aufstellung: Emoji, Name, Spezialisierung, Rolle, kann auch (`kurz`:
    ohne "kann auch")."""
    teile = [f"**{sauber(z['name'])}**", sauber(z["spez"])]
    if gruppe_von(z["rolle"]) != "dps":
        teile.append(rolle_name(z["rolle"], sprache))
    if z.get("lead"):
        teile.append(sp.t(sprache, "discord.lead"))
    if z["kann"] and not kurz:
        kann = ", ".join(rolle_name(k, sprache) for k in z["kann"])
        teile.append(f"*{sp.t(sprache, 'discord.kann')} {kann}*")
    vorne = f"{platz}. " if platz else ""
    return f"{vorne}{emoji(emojis, emoji_klasse(z['klasse']))}" + " · ".join(teile)


def aufstellung_text(
    t: dict, emojis: dict[str, str], bank_max: int, sprache: str, kurz: bool = False
) -> str:
    """Die Aufstellung als Text (Markdown). `kurz`: ohne Emojis und "kann auch", falls die volle
    Fassung 4000 Zeichen sprengt.
    """
    if kurz:
        emojis = {}
    a, bedarf = t["aufstellung"], t["bedarf"]
    zeilen = []
    for g, symbol in GRUPPEN.items():
        if not bedarf[g]:
            continue
        drin = a["dabei"].get(g, [])
        frei = bedarf[g] - len(drin)
        kopf = "discord.post.gruppe_offen" if frei > 0 else "discord.post.gruppe_voll"
        zeilen.append(
            sp.t(
                sprache,
                kopf,
                emoji=emoji(emojis, emoji_symbol(symbol)),
                name=gruppe_name(g, sprache),
                drin=len(drin),
                bedarf=bedarf[g],
            )
        )
        zeilen += [_zeile(z, emojis, sprache, kurz=kurz) for z in drin]
        frei_zeile = sp.t(sprache, "discord.post.frei", emoji=emoji(emojis, "rk_frei"))
        zeilen += [frei_zeile] * max(0, frei)
    for art in BANK:
        leute = a[art]
        if not leute:
            continue
        zeilen.append(f"**{bank_name(art, sprache)} · {len(leute)}** · {bank_info(art, sprache)}")
        nummer = art == "warteliste"  # die Reihenfolge zaehlt nur beim Nachruecken
        zeilen += [
            _zeile(z, emojis, sprache, i + 1 if nummer else None, kurz)
            for i, z in enumerate(leute[:bank_max])
        ]
        if len(leute) > bank_max:
            zeilen.append(sp.t(sprache, "discord.post.weitere", n=len(leute) - bank_max))
    if a["abgemeldet_zahl"]:
        zeilen.append(sp.t(sprache, "discord.post.abgemeldet", n=a["abgemeldet_zahl"]))
    return "\n".join(zeilen)


def knoepfe(termin_id: int, sprache: str, nur_text: bool = False) -> dict:
    """Knopfzeile des Posts: Anmelden, Als Ersatz, Aendern, Abmelden, Als Text."""
    liste = (
        []
        if nur_text
        else [
            ("anmelden", 3, "an"),
            ("ersatz", 2, "ersatz"),
            ("aendern", 2, "um"),
            ("abmelden", 2, "ab"),
        ]
    )
    liste.append(("als_text", 2, "txt"))
    return {
        "type": 1,
        "components": [
            {
                "type": 2,
                "style": stil,
                "label": sp.t(sprache, f"discord.knopf.{name}"),
                "custom_id": f"ra1:{kurz}:{termin_id}",
            }
            for name, stil, kurz in liste
        ],
    }


def datenschutz_zeile(url: str, tage: int, sprache: str) -> str:
    """Information beim Erheben der Daten, klein unter dem Post und in der Auswahl; der Link oeffnet
    den Hinweis in derselben Sprache.
    """
    return sp.t(sprache, "discord.post.datenschutz", tage=tage, url=sp.link(url, sprache))


# Kopfzeile je Stand eines Termins, der nicht (mehr) offen ist
KOPF = {"abgesagt": "kopf_abgesagt", "laeuft": "kopf_laeuft", "vorbei": "kopf_vorbei"}


def _kopf(t: dict, sprache: str) -> str:
    """Zeit (Discord-Zeitstempel) und Stand, Zaehlzeile, Hinweis des Leads."""
    zeit = f"{stempel(t['beginn'], 'F')} · {stempel(t['beginn'], 'R')}"
    if t["status"] in KOPF:
        zeilen = [sp.t(sprache, f"discord.post.{KOPF[t['status']]}", zeit=zeit)]
    elif not t["anmelden_offen"]:
        zeilen = [sp.t(sprache, "discord.post.kopf_zu", zeit=zeit)]
    else:
        zeilen = [zeit]
    zeilen.append(zaehlzeile(t, sprache))
    if t["hinweis"].strip():
        zeilen.append(f"> {sauber(t['hinweis'])}")
    return "\n".join(zeilen)


def post(
    t: dict,
    bild_name: str | None,
    emojis: dict[str, str],
    datenschutz_url: str,
    frist_tage: int,
    bank_max: int,
    sprache: str,
) -> dict:
    """Die ganze Nachricht: Container mit Bild (oder Text-Aufstellung als Rueckfall), Zeit,
    Zaehlzeile, Hinweis, Knoepfe und Datenschutz-Zeile. `attachments` nennt nur das neue Bild
    (ohne Bild: leer, das alte faellt weg).
    """
    inhalt: list[dict] = []
    alt = alt_text(t, sprache)
    if bild_name:
        inhalt.append(
            {
                "type": 12,
                "items": [{"media": {"url": f"attachment://{bild_name}"}, "description": alt}],
            }
        )
    else:
        inhalt += [
            {"type": 10, "content": f"## {sauber(t['titel'])}"},
            {"type": 10, "content": ""},  # die Aufstellung, unten passend eingesetzt
            {"type": 14, "divider": True, "spacing": 1},
        ]
    inhalt.append({"type": 10, "content": _kopf(t, sprache)})
    if t["status"] in ("offen", "laeuft"):
        inhalt.append(knoepfe(t["id"], sprache, nur_text=not t["anmelden_offen"]))
    if t["status"] == "offen":
        zeile = datenschutz_zeile(datenschutz_url, frist_tage, sprache)
        inhalt.append({"type": 10, "content": zeile})
    if not bild_name:
        inhalt[1]["content"] = _passend(t, emojis, bank_max, textlaenge(inhalt), sprache)
    nachricht = {
        "flags": V2,
        "components": [{"type": 17, "accent_color": AKZENT, "components": inhalt}],
        "allowed_mentions": {"parse": []},
        "attachments": [],
    }
    if bild_name:
        nachricht["attachments"] = [{"id": 0, "filename": bild_name, "description": alt}]
    return nachricht


def _passend(t: dict, emojis: dict[str, str], bank_max: int, rest: int, sprache: str) -> str:
    """Die Aufstellung als Text, die mit `rest` Zeichen der uebrigen Texte unter 4000 bleibt."""
    voll = aufstellung_text(t, emojis, bank_max, sprache)
    if rest + len(voll) <= TEXT_MAX:
        return voll
    return aufstellung_text(t, emojis, bank_max, sprache, True)


def als_text(t: dict, emojis: dict[str, str], bank_max: int, sprache: str) -> dict:
    """Antwort auf "Als Text": die Aufstellung als Text, nur fuer den Klickenden (Typ 4)."""
    kopf = f"**{sauber(t['titel'])}** · {stempel(t['beginn'], 'F')}"
    if t["status"] != "offen":
        kopf += f" · {status_text(t, sprache)}"
    return {
        "type": 4,
        "data": {
            "flags": V2 | NUR_ICH,
            "components": [
                {
                    "type": 17,
                    "accent_color": AKZENT,
                    "components": [
                        {"type": 10, "content": kopf},
                        {"type": 14, "divider": True, "spacing": 1},
                        {
                            "type": 10,
                            "content": _passend(t, emojis, bank_max, len(kopf), sprache),
                        },
                    ],
                }
            ],
            "allowed_mentions": {"parse": []},
        },
    }


def bausteine(komponenten: list[dict]) -> int:
    """Zahl aller Bausteine, verschachtelte mitgezaehlt (Grenze 40)."""
    return sum(1 + bausteine(k.get("components", [])) for k in komponenten)


def textlaenge(komponenten: list[dict]) -> int:
    """Zeichen aller Textbausteine zusammen (Grenze 4000)."""
    return sum(
        len(k.get("content", "")) if k.get("type") == 10 else textlaenge(k.get("components", []))
        for k in komponenten
    )

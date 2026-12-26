"""Wie Rollen und Gruppen der Raid-Anmeldung im Discord heissen. Schluessel und Regeln stehen in
`termine_modelle.py`, die Namen je Sprache in `texte/<sprache>.json`; ein Test prueft, dass beide
Seiten dieselben Schluessel kennen.
"""

from __future__ import annotations

from coach_server.sprache import t
from coach_server.termine_modelle import ROLLE_GRUPPE

# Rolle -> Symbol. Tank und Kite gibt es nur als "kann auch".
ROLLEN = {
    "dps": "schwert",
    "qdps": "sanduhr",
    "adps": "sanduhr",
    "hq": "herz",
    "ha": "herz",
    "tank": "schild",
    "kite": "pfeil",
}
# Gruppe -> Symbol, in der Reihenfolge von Post und Bild
GRUPPEN = {"heal": "herz", "boon": "sanduhr", "dps": "schwert"}
# Kuerzel je Klasse (Bild und App-Emoji `rk_<kuerzel>`); eine neue Klasse aus der API bekommt ihre
# ersten zwei Buchstaben.
KLASSEN_KURZ = {
    "Guardian": "GU",
    "Warrior": "WA",
    "Revenant": "RE",
    "Ranger": "RA",
    "Thief": "TH",
    "Engineer": "EN",
    "Elementalist": "EL",
    "Mesmer": "ME",
    "Necromancer": "NE",
}
BANK = ("warteliste", "ersatz")  # Reihenfolge in Post und Bild


def rolle_name(rolle: str, sprache: str) -> str:
    """Name einer Rolle wie in der Szene ("Heal-Quick")."""
    return t(sprache, f"discord.rolle.{rolle}")


def rolle_text(rolle: str, sprache: str) -> str:
    """Kurze Erklaerung einer Rolle fuer das Auswahlmenue."""
    return t(sprache, f"discord.rolle_text.{rolle}")


def gruppe_name(gruppe: str, sprache: str) -> str:
    """Name einer Platzgruppe ("Boon-DPS")."""
    return t(sprache, f"discord.gruppe.{gruppe}")


def bank_name(art: str, sprache: str) -> str:
    """Name von Warteliste oder Ersatz."""
    return t(sprache, f"discord.bank.{art}")


def bank_info(art: str, sprache: str) -> str:
    """Was Warteliste oder Ersatz bedeutet ("rückt nach, wenn ein Platz frei wird")."""
    return t(sprache, f"discord.bank_info.{art}")


def gruppe_von(rolle: str) -> str:
    """Platzgruppe einer Rolle (heal, boon, dps)."""
    return ROLLE_GRUPPE[rolle]


def klassen_kurz(klasse: str) -> str:
    """Kuerzel einer Klasse ("NE"); unbekannte Klassen: die ersten zwei Buchstaben."""
    return KLASSEN_KURZ.get(klasse, klasse[:2].upper())


def emoji_klasse(klasse: str) -> str:
    """Name des App-Emojis einer Klasse ("rk_ne")."""
    return f"rk_{klassen_kurz(klasse).lower()}"


def emoji_symbol(symbol: str) -> str:
    """Name des App-Emojis eines Rollen-Symbols ("rk_herz")."""
    return f"rk_{symbol}"

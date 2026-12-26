"""Loesch- und Entzugsliste: Loeschungen und Rechteentzuege ueberleben das Zurueckspielen einer
Sicherung.

`loeschliste.jsonl` liegt neben der Datenbank (nicht in der Sicherung), beim Start wendet
`konto.loeschliste_anwenden` sie erneut an. Die Discord-ID steht nur als HMAC-SHA256 mit eigenem
Schluessel (`LOESCHLISTE_SCHLUESSEL`, nie im Repository); ein reiner SHA-256 liesse sich
nachrechnen.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
from datetime import timedelta
from pathlib import Path
from sqlite3 import Connection

from coach_server.dienste import Dienste
from coach_server.uhr import text_zeit, zeit_text

DATEI = "loeschliste.jsonl"


SCHLUESSEL_DATEI = "loeschliste.schluessel"
MAC = re.compile(r"[0-9a-f]{64}")


def _pfad(d: Dienste) -> Path:
    return d.db.pfad.with_name(DATEI)


def _schluessel(d: Dienste) -> bytes:
    """Geheimer Schluessel: aus der Konfig (.env), lokal sonst aus der Datei (einmal angelegt)."""
    if d.konfig.loeschliste_schluessel:
        return d.konfig.loeschliste_schluessel.encode()
    datei = d.db.pfad.with_name(SCHLUESSEL_DATEI)
    if not datei.exists():
        datei.write_text(secrets.token_hex(32), encoding="utf-8")
        datei.chmod(0o600)
    return datei.read_text(encoding="utf-8").strip().encode()


def streuwert(d: Dienste, discord_id: str) -> str:
    """HMAC-SHA256 der Discord-ID mit dem geheimen Schluessel: so steht sie in der Datei."""
    return hmac.new(_schluessel(d), discord_id.encode(), hashlib.sha256).hexdigest()


def eintragen(
    d: Dienste,
    c: Connection,
    mitglied_id: int,
    art: str,
    text_version: int | None = None,
    **zusatz,
) -> None:
    """Merkt eine Loeschung (`art`: "konto", eine Stufe oder "mitgliedschaft") vor; in die Datei
    kommt sie erst, wenn die Transaktion von `c` gespeichert ist.
    """
    zeile = c.execute("SELECT discord_id FROM mitglieder WHERE id = ?", (mitglied_id,)).fetchone()
    if zeile is None:
        return
    eintrag = {
        "art": art,
        "discord_mac": streuwert(d, zeile[0]),
        "zeit": zeit_text(d.uhr.jetzt()),
        "text_version": text_version,
        **zusatz,
    }

    def schreiben() -> None:
        with _pfad(d).open("a", encoding="utf-8") as datei:
            datei.write(json.dumps(eintrag) + "\n")

    # Erst nach dem Speichern: bricht die Transaktion ab, wuerde eine Zeile sonst beim naechsten
    # Start eine Loeschung oder einen Entzug wiederholen, den es nie gab.
    d.db.nach_speichern(c, schreiben)


def lesen(d: Dienste) -> list[dict]:
    """Gueltige, nicht zu alte Zeilen; schreibt die Datei ohne die alten neu."""
    pfad = _pfad(d)
    if not pfad.exists():
        return []
    grenze = d.uhr.jetzt() - timedelta(days=d.betrieb["sicherung"]["tage"] + 1)
    eintraege = []
    for zeile in pfad.read_text(encoding="utf-8").splitlines():
        try:
            e = json.loads(zeile)
            if _gueltig(e) and text_zeit(e["zeit"]) >= grenze:
                eintraege.append(e)
        except (ValueError, KeyError, TypeError, AttributeError):
            continue  # halb geschriebene Zeile nach einem Absturz
    # Atomar: ein Absturz beim Schreiben darf die Liste nicht halb leeren.
    zwischen = pfad.with_suffix(".tmp")
    zwischen.write_text("".join(json.dumps(e) + "\n" for e in eintraege), encoding="utf-8")
    zwischen.replace(pfad)
    return eintraege


def _ganzzahl(wert: object) -> bool:
    """Echte Ganzzahl (bool zaehlt in Python als int, hier nicht)."""
    return isinstance(wert, int) and not isinstance(wert, bool)


def _gueltig(e: dict) -> bool:
    """Prueft eine Zeile auf Form und erlaubte Werte je Art. Unbekannte Arten bleiben ohne Wirkung
    (`konto.loeschliste_anwenden`).
    """
    from coach_server.gilden import RANG, STATI

    version = e.get("text_version")
    grundform = (
        isinstance(e.get("art"), str)
        and isinstance(e.get("discord_mac"), str)
        and bool(MAC.fullmatch(e["discord_mac"]))
        and (version is None or _ganzzahl(version))
    )
    if not grundform or e["art"] not in ("mitgliedschaft", "sperre", "recht"):
        return grundform
    if e["art"] == "recht":
        from coach_server.rechte import RECHTE, VON_ROLLEN

        bis, gilde = e.get("bis"), e.get("gilde_id")
        return (
            (gilde is None or _ganzzahl(gilde))
            and e.get("recht") in RECHTE
            and isinstance(e.get("pausiert"), bool)
            and e.get("von_rolle") in VON_ROLLEN
            and (bis is None or text_zeit(bis) is not None)
        )
    if e["art"] == "sperre":
        bis = e.get("bis")
        return isinstance(e.get("gesperrt"), bool) and (bis is None or text_zeit(bis) is not None)
    return _ganzzahl(e.get("gilde_id")) and e.get("status") in STATI and e.get("rolle") in RANG

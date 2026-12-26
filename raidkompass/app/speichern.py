"""Datei ueber den Speichern-Dialog von Windows ablegen.

Die App schickt Export und Diagnose nirgendwohin: das Mitglied waehlt selbst, wo die Datei liegt,
und gibt sie weiter, wenn es will. Ohne Fenster (Tests, Browser-Vorschau) meldet die Funktion
`nicht_verfuegbar` statt still etwas zu schreiben.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path


def datei_speichern(fenster, inhalt: str, name: str, typ: str) -> dict:
    """Fragt nach dem Ort (Vorschlag `name`, Dateityp `typ` wie "JSON (*.json)") und schreibt
    `inhalt` als UTF-8. Antwort: {ok, datei} mit dem Dateinamen ohne Ordner, oder abgebrochen.
    """
    if fenster is None:
        return {"fehler": "nicht_verfuegbar"}
    import webview

    wahl = fenster.create_file_dialog(
        webview.FileDialog.SAVE, save_filename=name, file_types=(typ,)
    )
    if not wahl:
        return {"ok": False, "grund": "abgebrochen"}
    ziel = Path(wahl[0] if isinstance(wahl, list | tuple) else wahl)
    ziel.write_text(inhalt, encoding="utf-8")
    return {"ok": True, "datei": ziel.name}


def export_speichern(fenster, export: dict, name: str) -> dict:
    """Export des Servers als lesbares JSON, Vorschlag `<name>-<Datum>.json`."""
    inhalt = json.dumps(export, ensure_ascii=False, indent=2) + "\n"
    return datei_speichern(
        fenster, inhalt, f"{name}-{date.today().isoformat()}.json", "JSON (*.json)"
    )

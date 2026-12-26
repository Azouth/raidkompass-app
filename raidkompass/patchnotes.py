"""Aufbau der gebuendelten Patchnotes im Update-Feed: Deutsch zuerst ("## Version x.y.z"), danach je
Sprache ein Teil ("## Sprache <code>", Versionen als "### Version x.y.z"). Gemeinsam fuer Bau,
Updater und Server.

Apps bis 1.1.0 erkennen nur "## Version <Zahl>"; fuer sie gehoert der Rest zur aeltesten Version,
die sie nie zeigen. Nur Standardbibliothek.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

STANDARD = "de"
_SPRACHE = re.compile(r"##\s+Sprache\s+([a-z]{2,3})\s*")


def buendeln(deutsch: Mapping[str, str], andere: Mapping[str, Mapping[str, str]]) -> str:
    """Ein Text aus den Notizen {version: text}, neueste zuerst, und {sprache: {version: text}}."""
    teile = [f"## Version {version}\n\n{text.strip()}\n" for version, text in deutsch.items()]
    for code, notizen in andere.items():
        if notizen:
            teile.append(f"## Sprache {code}\n")
        teile += [f"### Version {version}\n\n{text.strip()}\n" for version, text in notizen.items()]
    return "\n".join(teile)


def sprachteile(text: str) -> dict[str, str]:
    """{sprache: Notizen}, jede mit "## Version x.y.z" je Abschnitt; Deutsch ist immer da."""
    teile: dict[str, list[str]] = {STANDARD: []}
    code = STANDARD
    for zeile in text.splitlines():
        marke = _SPRACHE.fullmatch(zeile.strip())
        if marke:
            code = marke[1]
            teile.setdefault(code, [])
            continue
        if code != STANDARD:
            zeile = re.sub(r"^\s*###\s+Version", "## Version", zeile)
        teile[code].append(zeile)
    return {code: "\n".join(zeilen) for code, zeilen in teile.items()}

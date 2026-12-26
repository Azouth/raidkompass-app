"""Server-Protokoll ohne IP-Adressen.

uvicorn schreibt Adressen auch ohne Zugriffsprotokoll (z. B. bei WebSockets). Darum filtert jede
Zeile IPv4- und IPv6-Adressen weg, auch der Wurzel-Logger, damit Warnungen nicht am Filter vorbei
auf stderr gehen.
"""

from __future__ import annotations

import copy
import logging
import re

from uvicorn.config import LOGGING_CONFIG

ERSATZ = "<adresse>"
_HEX = r"[0-9A-Fa-f]{1,4}"
# IPv4; Ziffern davor oder danach gehoeren zu einer laengeren Zahl, keine Adresse.
_IPV4 = r"(?<!\d)(?:\d{1,3}\.){3}\d{1,3}(?!\d)"
# IPv6 voll (8 Gruppen) oder gekuerzt mit "::". Uhrzeiten wie 20:15:00 haben weder 7 Doppelpunkte
# noch "::" und bleiben stehen.
_IPV6 = (
    rf"(?<![\w:])(?:(?:{_HEX}:){{7}}{_HEX}"
    rf"|(?:{_HEX}(?::{_HEX})*)?::(?:{_HEX}(?::{_HEX})*)?)(?![\w:]|\.\d)"
)
IPV4, IPV6 = re.compile(_IPV4), re.compile(_IPV6)


def ohne_adressen(text: str) -> str:
    """Text mit ersetzten IPv4- und IPv6-Adressen."""
    # IPv4 zuerst und fuer sich: sonst naehme IPv6 von "::ffff:192.0.2.1" nur "::ffff:192" und
    # liesse "0.2.1" stehen. Uebrig bleibt "::ffff:<adresse>".
    return IPV6.sub(ERSATZ, IPV4.sub(ERSATZ, text))


class AdressFilter(logging.Filter):
    """Ersetzt Adressen in Nachricht, Traceback und Stack; laesst jede Logzeile durch."""

    def filter(self, record: logging.LogRecord) -> bool:
        """Schreibt die fertige Nachricht ohne Adressen zurueck (Argumente sind dann eingesetzt)."""
        record.msg, record.args = ohne_adressen(record.getMessage()), None
        if record.exc_info and not record.exc_text:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = ohne_adressen(record.exc_text)
        if record.stack_info:
            record.stack_info = ohne_adressen(record.stack_info)
        return True


def log_konfig() -> dict:
    """Logging-Konfiguration fuer `uvicorn.run`: die von uvicorn plus Adressfilter an jedem Ausgang,
    dazu ein gefilterter Ausgang fuer alle uebrigen Logger (Warnungen, `coach_server` ab INFO).
    """
    konfig = copy.deepcopy(LOGGING_CONFIG)
    konfig["filters"] = {"ohne_adressen": {"()": AdressFilter}}
    konfig["handlers"]["default"]["filters"] = ["ohne_adressen"]
    # Der Zugriffs-Ausgang von uvicorn braucht die rohen Argumente (Adresse als erstes); er ist
    # aus (`access_log=False`), und sollte er je an sein, laeuft er ueber den gefilterten Ausgang.
    del konfig["handlers"]["access"], konfig["formatters"]["access"]
    konfig["loggers"]["uvicorn.access"]["handlers"] = ["default"]
    konfig["root"] = {"handlers": ["default"], "level": "WARNING"}
    konfig["loggers"]["coach_server"] = {"level": "INFO"}
    return konfig

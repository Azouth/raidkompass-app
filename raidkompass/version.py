"""Die Programmversion des Raidkompass, einzige Quelle (Bau und Anzeige lesen sie hier)."""

import re

VERSION = "1.4.0"


# Ziffern mit Punkten, Leerraum am Rand ist erlaubt (`int` ignoriert ihn).
ZAHLEN_MUSTER = re.compile(r"\s*\d+(\.\d+)*\s*")


def tupel(text: str | None, muster: re.Pattern[str] = ZAHLEN_MUSTER) -> tuple[int, ...] | None:
    """`0.1.10` als Zahlentupel (0, 1, 10), damit Versionen als Zahlen verglichen werden. Der
    einzige Versionsvergleich von App und Server; was nicht ganz auf `muster` passt, ergibt None.
    """
    if not isinstance(text, str) or not muster.fullmatch(text):
        return None
    return tuple(int(teil) for teil in text.split("."))

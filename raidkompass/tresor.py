"""Geheimnisse (Anmelde-Token, GW2-API-Schluessel) im Windows-Anmeldespeicher, nie in Dateien. Das
Windows-Backend ist fest gesetzt, weil die Suche per Entry-Point in der PyInstaller-Exe
unzuverlaessig ist; Persistenz "local machine", damit nichts mit einem Roaming-Profil wandert.

`altlasten_entfernen` raeumt alte "enterprise"-Kopien auf; vorher wird der Wert lokal gesichert,
damit ein Abbruch ihn nie verliert.
"""

from __future__ import annotations

import contextlib

import keyring
from keyring.backends.Windows import WinVaultKeyring
from keyring.errors import PasswordDeleteError

# Name des Anmelde-Tokens im Anmeldespeicher (Server-Verbindung, Deinstallation).
TOKEN_NAME = "token"
# Name des GW2-API-Schluessels; bleibt nur auf diesem PC.
GW2_NAME = "gw2_api"
# Persistenz der Eintraege (win32cred CRED_PERSIST_LOCAL_MACHINE).
PERSISTENZ = "local machine"
# Hilfsziel ohne Inhalt: Schreiben und sofortiges Loeschen laedt einen Teil des Speichers neu.
NEULADEN_ZIEL = "RaidkompassNeuladen"
# Vorsatz der Sicherung einer alten Kopie (`<vorsatz>@<ziel>`); der Dienst bleibt der des Ziels,
# damit das Aufraeumen der Testreste (`werkzeuge/anmeldespeicher.py`) auch Sicherungen findet.
SICHERUNG = "RaidkompassSicherung"
NICHT_GEFUNDEN = 1168  # ERROR_NOT_FOUND
ENTERPRISE, LOKAL, _GENERISCH = 3, 2, 1  # CRED_PERSIST_*, CRED_TYPE_GENERIC
_gesetzt = False


def _backend() -> None:
    """Setzt das Windows-Backend einmal pro Prozess."""
    global _gesetzt
    if not _gesetzt:
        ring = WinVaultKeyring()
        ring.persist = PERSISTENZ
        keyring.set_keyring(ring)
        _gesetzt = True


def lesen(dienst: str, name: str) -> str | None:
    """Gibt den gespeicherten Wert oder None zurueck."""
    _backend()
    return keyring.get_password(dienst, name)


def schreiben(dienst: str, name: str, wert: str) -> None:
    """Speichert einen Wert."""
    _backend()
    keyring.set_password(dienst, name, wert)


def loeschen(dienst: str, name: str) -> None:
    """Entfernt einen Wert; ein fehlender Eintrag ist kein Fehler."""
    _backend()
    try:
        keyring.delete_password(dienst, name)
    except PasswordDeleteError:
        return


def echter_speicher() -> bool:
    """True, wenn der Windows-Anmeldespeicher dahinter steht (nicht der Ersatz der Tests)."""
    _backend()
    return isinstance(keyring.get_keyring(), WinVaultKeyring)


def _cred():
    """win32cred und pywintypes, dieselbe Bibliothek, die keyring unter Windows nutzt."""
    from win32ctypes.pywin32 import pywintypes, win32cred  # noqa: PLC0415 - nur unter Windows

    return win32cred, pywintypes


class Unvollstaendig(RuntimeError):
    """Ein Ziel liess sich nicht sicher bereinigen; der naechste Start versucht es erneut."""


def _kopie(ziel: str) -> dict | None:
    """Die sichtbare Kopie eines Ziels; None nur, wenn Windows "nicht gefunden" meldet."""
    win32cred, pywintypes = _cred()
    try:
        return win32cred.CredRead(ziel, _GENERISCH)
    except pywintypes.error as fehler:
        if fehler.winerror == NICHT_GEFUNDEN:
            return None
        raise


def _inhalt(kopie: dict) -> tuple[str, str]:
    """Benutzer und Wert einer Kopie."""
    return kopie["UserName"], kopie["CredentialBlob"].decode("utf-16-le")


def _lokal_schreiben(ziel: str, benutzer: str, wert: str) -> None:
    win32cred, _ = _cred()
    eintrag = {"Type": _GENERISCH, "TargetName": ziel, "UserName": benutzer}
    win32cred.CredWrite({**eintrag, "CredentialBlob": wert, "Persist": LOKAL}, 0)


def neu_laden(persistenz: int) -> None:
    """Laedt einen Teil des Speichers neu; danach ist seine Kopie eines doppelten Ziels sichtbar."""
    win32cred, pywintypes = _cred()
    eintrag = {"Type": _GENERISCH, "TargetName": NEULADEN_ZIEL, "UserName": "neuladen"}
    try:
        win32cred.CredWrite({**eintrag, "CredentialBlob": "-", "Persist": persistenz}, 0)
    finally:
        with contextlib.suppress(pywintypes.error):
            win32cred.CredDelete(NEULADEN_ZIEL, _GENERISCH)


def _ziel_bereinigen(ziel: str) -> bool:
    """Bereinigt ein Ziel; True, wenn es eine alte Kopie oder offene Sicherung gab. Reihenfolge,
    damit ein Abbruch nie den einzigen Wert verliert: Sicherung schreiben, enterprise-Kopie
    loeschen, lokale pruefen, Sicherung loeschen.
    """
    win32cred, _ = _cred()
    sicherung = f"{SICHERUNG}@{ziel}"
    neu_laden(ENTERPRISE)
    alt = _kopie(ziel)
    if alt is not None and alt["Persist"] == ENTERPRISE:
        _lokal_schreiben(sicherung, *_inhalt(alt))
        gesichert = _kopie(sicherung)
        if gesichert is None or _inhalt(gesichert) != _inhalt(alt):
            raise Unvollstaendig("Sicherung nicht lesbar")
        # Das Schreiben der Sicherung hat den lokalen Teil geladen: vor dem Loeschen neu laden.
        neu_laden(ENTERPRISE)
        alt = _kopie(ziel)
        if alt is not None and alt["Persist"] == ENTERPRISE:
            win32cred.CredDelete(ziel, _GENERISCH)
    gesichert = _kopie(sicherung)
    if gesichert is None:
        return False
    neu_laden(LOKAL)
    lokal = _kopie(ziel)
    if lokal is None:
        _lokal_schreiben(ziel, *_inhalt(gesichert))
        lokal = _kopie(ziel)
    if lokal is None or lokal["Persist"] != LOKAL:
        raise Unvollstaendig("lokale Kopie fehlt")
    win32cred.CredDelete(sicherung, _GENERISCH)
    return True


def altlasten_entfernen(dienst: str) -> int:
    """Entfernt enterprise-Kopien aelterer Versionen; gibt die Zahl bereinigter Ziele zurueck. Eine
    lokale Kopie ist neuer und gilt; bei einem Lesefehler bleibt das Ziel liegen, am Ende kommt
    `Unvollstaendig`.
    """
    if not echter_speicher():
        return 0
    _, pywintypes = _cred()
    bereinigt, offen = 0, 0
    try:
        for ziel in (dienst, f"{TOKEN_NAME}@{dienst}", f"{GW2_NAME}@{dienst}"):
            try:
                bereinigt += _ziel_bereinigen(ziel)
            except (pywintypes.error, Unvollstaendig):
                offen += 1
    finally:
        neu_laden(LOKAL)
    if offen:
        raise Unvollstaendig(f"{offen} Ziele offen")
    return bereinigt

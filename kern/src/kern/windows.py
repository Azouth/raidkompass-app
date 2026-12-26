"""Allgemeine Windows-Helfer: Einzelinstanz, Dateiversion, Unterprozesse ohne Fenster, Prozessliste.
Unter anderen Systemen als Windows liefern die Funktionen harmlose Ersatzwerte, damit Importe nie
scheitern.
"""

from __future__ import annotations

import ctypes
import sys
from collections.abc import Iterable
from ctypes import wintypes
from dataclasses import dataclass

CREATE_NO_WINDOW = 0x08000000
BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
ERROR_ALREADY_EXISTS = 183
ERROR_NO_MORE_FILES = 18
TH32CS_SNAPPROCESS = 0x00000002
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
MAX_PATH = 260

# Mutexe muessen so lange leben wie der Prozess, sonst gibt Windows den Namen wieder frei.
_gehalten: dict[str, int] = {}


@dataclass(frozen=True)
class Dateiversion:
    """Felder der Versionsressource einer Datei. Fehlende Teile sind leere Texte."""

    datei: str = ""
    beschreibung: str = ""
    produkt: str = ""


def ohne_fenster(niedrige_prioritaet: bool = True) -> int:
    """Startflags fuer `subprocess`: kein Konsolenfenster, auf Wunsch niedrige Prioritaet. Ein
    Konsolenprogramm aus einem Prozess ohne Konsole oeffnet sonst kurz ein Fenster.
    """
    if sys.platform != "win32":
        return 0  # die Flags gibt es nur unter Windows; anderswo waeren sie ein ungueltiger Wert
    flags = CREATE_NO_WINDOW
    if niedrige_prioritaet:
        flags |= BELOW_NORMAL_PRIORITY_CLASS
    return flags


def einzelinstanz(name: str) -> bool:
    """Belegt einen benannten Mutex. True = erster Prozess, False = es laeuft schon einer."""
    if sys.platform != "win32":
        return True
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    handle = kernel.CreateMutexW(None, False, "Local\\" + name)
    if not handle:
        return True
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        kernel.CloseHandle(handle)
        return False
    _gehalten[name] = handle
    return True


def dateiversion(pfad: str) -> Dateiversion | None:
    """Liest FileVersion, FileDescription, ProductName. None ohne Versionsressource."""
    if sys.platform != "win32":
        return None
    version = ctypes.WinDLL("version", use_last_error=True)
    version.GetFileVersionInfoSizeW.argtypes = [wintypes.LPCWSTR, wintypes.LPVOID]
    version.GetFileVersionInfoSizeW.restype = wintypes.DWORD
    version.GetFileVersionInfoW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
    ]
    version.GetFileVersionInfoW.restype = wintypes.BOOL
    version.VerQueryValueW.argtypes = [
        wintypes.LPCVOID,
        wintypes.LPCWSTR,
        ctypes.POINTER(wintypes.LPVOID),
        ctypes.POINTER(wintypes.UINT),
    ]
    version.VerQueryValueW.restype = wintypes.BOOL

    groesse = version.GetFileVersionInfoSizeW(pfad, None)
    if not groesse:
        return None
    puffer = ctypes.create_string_buffer(groesse)
    if not version.GetFileVersionInfoW(pfad, 0, groesse, puffer):
        return None

    # Sprache und Zeichensatz der ersten Uebersetzung bestimmen den Pfad der Textfelder.
    zeiger = wintypes.LPVOID()
    laenge = wintypes.UINT()
    if not version.VerQueryValueW(
        puffer, "\\VarFileInfo\\Translation", ctypes.byref(zeiger), ctypes.byref(laenge)
    ):
        return None
    sprache, zeichensatz = ctypes.cast(zeiger, ctypes.POINTER(wintypes.WORD * 2)).contents
    basis = f"\\StringFileInfo\\{sprache:04x}{zeichensatz:04x}\\"

    def feld(name: str) -> str:
        wert = wintypes.LPVOID()
        n = wintypes.UINT()
        if version.VerQueryValueW(puffer, basis + name, ctypes.byref(wert), ctypes.byref(n)):
            return ctypes.wstring_at(wert.value, max(n.value - 1, 0))
        return ""

    return Dateiversion(
        datei=feld("FileVersion"),
        beschreibung=feld("FileDescription"),
        produkt=feld("ProductName"),
    )


class _Prozesseintrag(ctypes.Structure):
    """PROCESSENTRY32W aus der Toolhelp-API (nur `szExeFile` wird gelesen)."""

    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * MAX_PATH),
    ]


def prozess_laeuft(namen: Iterable[str]) -> bool:
    """True, wenn ein Prozess mit einem der Programmnamen laeuft (ohne Gross/Klein). Toolhelp per
    ctypes statt `tasklist`, damit kein Fenster aufgeht; scheitert es, kommt OSError. Ein
    einzelner Text statt Liste ist ein TypeError.
    """
    if isinstance(namen, str):
        raise TypeError("prozess_laeuft erwartet eine Liste von Namen, keinen einzelnen Text")
    gesucht = {n.lower() for n in namen}
    if sys.platform != "win32" or not gesucht:
        return False
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    eintrag_zeiger = ctypes.POINTER(_Prozesseintrag)
    for name in ("Process32FirstW", "Process32NextW"):
        getattr(kernel, name).argtypes = [wintypes.HANDLE, eintrag_zeiger]
        getattr(kernel, name).restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]

    schnappschuss = kernel.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not schnappschuss or schnappschuss == INVALID_HANDLE_VALUE:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        eintrag = _Prozesseintrag()
        eintrag.dwSize = ctypes.sizeof(_Prozesseintrag)
        weiter = kernel.Process32FirstW(schnappschuss, ctypes.byref(eintrag))
        while weiter:
            if eintrag.szExeFile.lower() in gesucht:
                return True
            weiter = kernel.Process32NextW(schnappschuss, ctypes.byref(eintrag))
        fehler = ctypes.get_last_error()
        if fehler != ERROR_NO_MORE_FILES:
            raise ctypes.WinError(fehler)
        return False
    finally:
        kernel.CloseHandle(schnappschuss)

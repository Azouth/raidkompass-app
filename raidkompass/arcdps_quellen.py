"""Antworten der arcdps-Quellen lesen und heruntergeladene Dateien pruefen; rein, ohne Netz (geladen
wird in `app/arcdps_laden.py`). Fehler sind `QuellFehler` mit `quelle_fehlt` oder
`pruefung_fehlgeschlagen`. Eigenheiten der Quellen: `.md5sum` ist `<md5>  d3d11.dll`, die Boon
Table meldet ihre Version mit "v", die arcdps-Beschreibung endet mit NUL.
"""

from __future__ import annotations

import copy
import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from raidkompass.arcdps_lage import VersionsLeser, versionstext
from raidkompass.konfig import LOKALE_NAMEN, konfig_datei
from raidkompass.version import tupel

QUELLE_FEHLT = "quelle_fehlt"
PRUEFUNG = "pruefung_fehlgeschlagen"
TEILE = ("arcdps", "healing", "boon_table")
GITHUB_TEILE = ("healing", "boon_table")
TESTQUELLE = "GW2COACH_QUELLEN"
MB = 1024 * 1024

# Kopf einer Windows-DLL (PE-Format): nur 64-Bit (PE32+, AMD64) mit DLL-Merkmal.
KOPF_LESEN = 4096
AMD64 = 0x8664
PE32_PLUS = 0x20B
DLL_MERKMAL = 0x2000

TAG = re.compile(r"v?\d+(\.\d+){0,3}")
REPO = re.compile(r"[A-Za-z0-9_.\-]+/[A-Za-z0-9_.\-]+")
TEIL_DES_PFADS = re.compile(r"[A-Za-z0-9_.\-]+")
# Geraetenamen von Windows: eine Datei "NUL.dll" waere kein normaler Dateiname.
GERAETE = {"CON", "PRN", "AUX", "NUL"} | {f"{n}{i}" for n in ("COM", "LPT") for i in range(10)}
GRENZEN = ("text_kb", "api_kb", "weiterleitungen", "verbinden_s", "lesen_s", "datei_s")


class QuellFehler(Exception):
    """Quelle oder Download unbrauchbar. `code` geht in die Oberflaeche, `grund` nicht."""

    def __init__(self, code: str, grund: str):
        super().__init__(f"{code}: {grund}")
        self.code = code
        self.grund = grund


@dataclass(frozen=True)
class QuellInfo:
    """Was eine Quelle ueber den neuesten Stand eines Teils sagt. `datei` ist der feste Name aus der
    Konfig, nie vom Server; `groesse` ist bei arcdps None, weil sie nicht genannt wird.
    """

    teil: str
    version: str
    url: str
    datei: str
    hash_art: str
    hash: str
    groesse: int | None
    max_bytes: int
    beschreibung: str
    versionsvergleich: str


def rel_sicher(rel: str) -> bool:
    """Relativer Pfad ohne Ausweg: kein `..`, Laufwerk, UNC oder `:`. Teile nur aus
    `[A-Za-z0-9_.-]`, ohne Punkt am Ende (Windows kuerzt `d3d11.dll.` stillschweigend) und ohne
    Geraetenamen; Verknuepfungen prueft erst das Einrichten.
    """
    if not isinstance(rel, str) or not rel:
        return False
    for teil in rel.split("\\"):
        if not TEIL_DES_PFADS.fullmatch(teil) or teil.endswith("."):
            return False
        if teil.split(".")[0].upper() in GERAETE:
            return False
    return True


def _pruefen(bedingung: bool, meldung: str) -> None:
    """Konfig-Fehler sind Programmfehler: laut abbrechen statt mit falschen Werten zu laden."""
    if not bedingung:
        raise ValueError(f"arcdps_einrichten.json: {meldung}")


def _zahl(wert) -> bool:
    """Eine positive Zahl (bool zaehlt nicht als Zahl)."""
    return isinstance(wert, int | float) and not isinstance(wert, bool) and wert > 0


def _konfig_pruefen(kfg: dict) -> None:
    """Prueft Schema, Adressen, Namen, Ziele und Grenzen der Konfig."""
    _pruefen(kfg.get("schema") == 1, "Schema muss 1 sein")
    hosts = kfg.get("erlaubte_hosts")
    _pruefen(isinstance(hosts, list) and all(isinstance(h, str) for h in hosts), "erlaubte_hosts")
    basis = kfg.get("basis")
    namen = {"deltaconnected", "github_api", "github"}
    _pruefen(isinstance(basis, dict) and set(basis) == namen, "basis: falsche Eintraege")
    for name, url in basis.items():
        teile = urlparse(url) if isinstance(url, str) else None
        sicher = teile is not None and teile.scheme == "https" and teile.path == ""
        _pruefen(sicher and teile.hostname in hosts, f"basis {name}: HTTPS ohne Pfad, Host erlaubt")

    quellen = kfg.get("quellen")
    _pruefen(isinstance(quellen, dict) and set(quellen) == set(TEILE), "quellen: falsche Teile")
    for teil in TEILE:
        q = quellen[teil]
        _pruefen(isinstance(q, dict), f"quellen.{teil}")
        name = q.get("datei") if teil == "arcdps" else q.get("asset")
        _pruefen(rel_sicher(name) and "\\" not in name, f"{teil}: Dateiname {name!r} unsicher")
        _pruefen(
            isinstance(q.get("beschreibung"), str) and q["beschreibung"], f"{teil}: beschreibung"
        )
        _pruefen(_zahl(q.get("max_mb")), f"{teil}: max_mb")
        if teil in GITHUB_TEILE:
            repo = q.get("repo")
            _pruefen(
                isinstance(repo, str) and REPO.fullmatch(repo) and ".." not in repo, f"{teil}: repo"
            )
        else:
            for art in ("dll", "md5sum", "version"):
                _pruefen(_pfad_ok(q.get(art)), f"quellen.arcdps.{art}: Pfad ab /")

    github = kfg.get("github")
    _pruefen(isinstance(github, dict), "github")
    for art in ("latest", "download"):
        _pruefen(_pfad_ok(github.get(art)) and "{repo}" in github[art], f"github.{art}")
    _pruefen(github["download"].endswith("/"), "github.download endet mit /")

    ziele = kfg.get("ziele")
    _pruefen(isinstance(ziele, dict), "ziele")
    for art in ("standalone", "nexus"):
        _pruefen(rel_sicher(ziele.get(art)), f"ziele.{art}: unsicherer Pfad")
    orte = ziele.get("ersetzen_in")
    _pruefen(isinstance(orte, list), "ziele.ersetzen_in")
    for ort in orte:
        _pruefen(ort == "" or rel_sicher(ort), f"ziele: unsicherer Ordner {ort!r}")
    _pruefen(isinstance(kfg.get("nexus_arcdps_ablegen"), bool), "nexus_arcdps_ablegen")
    prozesse = kfg.get("spiel_prozesse")
    _pruefen(
        isinstance(prozesse, list)
        and prozesse
        and all(rel_sicher(p) and "\\" not in p for p in prozesse),
        "spiel_prozesse: Liste von Programmnamen",
    )
    behalten = kfg.get("sicherungen_behalten")
    _pruefen(isinstance(behalten, int) and _zahl(behalten), "sicherungen_behalten")
    ini = kfg.get("ini")
    _pruefen(isinstance(ini, dict) and isinstance(ini.get("tabelle"), str), "ini.tabelle")
    verboten = ini.get("nur_auf_wunsch")
    _pruefen(isinstance(verboten, list) and all(isinstance(k, str) for k in verboten), "ini")
    _anzeige_pruefen(kfg, {k.lower() for k in verboten})

    grenzen = kfg.get("grenzen")
    _pruefen(isinstance(grenzen, dict), "grenzen")
    _pruefen(all(_zahl(grenzen.get(n)) for n in GRENZEN), "grenzen: positive Zahlen")
    merken = grenzen.get("api_merken_s")
    _pruefen(_zahl(merken) or merken == 0, "grenzen.api_merken_s")


def _anzeige_pruefen(kfg: dict, verboten: set[str]) -> None:
    """Erlaubnisliste, Wertmuster und Ueberschreibungen der Boon-Table-Varianten."""
    schluessel = kfg.get("anzeige_schluessel")
    _pruefen(
        isinstance(schluessel, list)
        and schluessel
        and all(isinstance(k, str) and k.lower() not in verboten for k in schluessel),
        "anzeige_schluessel: Liste von Schluesseln, keiner aus ini.nur_auf_wunsch",
    )
    muster = kfg.get("anzeige_wertmuster")
    try:
        gueltig = isinstance(muster, str) and re.compile(muster) is not None
    except re.error:
        gueltig = False
    _pruefen(gueltig, "anzeige_wertmuster")
    for name in ("gruppe_ueberschreiben", "eigene_ueberschreiben"):
        werte = kfg.get(name)
        _pruefen(isinstance(werte, dict), name)
        for k, v in werte.items():
            _pruefen(k in schluessel, f"{name}: {k!r} fehlt in anzeige_schluessel")
            _pruefen(isinstance(v, str) and re.fullmatch(muster, v), f"{name}: Wert {k!r}")


def _pfad_ok(pfad) -> bool:
    """Ein Adresspfad ab `/` ohne `..`, Anfrage oder Anker."""
    return (
        isinstance(pfad, str)
        and pfad.startswith("/")
        and ".." not in pfad
        and not any(z in pfad for z in "?#\\")
    )


def testbasis(umgebung: dict | None = None) -> str | None:
    """Adresse aus `GW2COACH_QUELLEN`, wenn sie ein Server an diesem PC ist, sonst None. Nur HTTP an
    einen lokalen Namen mit Port, ohne Pfad und Anmeldedaten; jeder andere Wert wirkt nicht,
    damit nie eine fremde Quelle eingeschleust wird.
    """
    umgebung = os.environ if umgebung is None else umgebung
    wert = umgebung.get(TESTQUELLE)
    if not wert:
        return None
    teile = urlparse(wert)
    try:
        port = teile.port
    except ValueError:
        return None
    if (
        teile.scheme != "http"
        or teile.hostname not in LOKALE_NAMEN
        or port is None
        or teile.path not in ("", "/")
        or teile.query
        or teile.fragment
        or teile.username
        or teile.password
    ):
        return None
    host = f"[{teile.hostname}]" if ":" in teile.hostname else teile.hostname
    return f"http://{host}:{port}"


def konfig_laden(umgebung: dict | None = None, roh: dict | None = None) -> dict:
    """Liest und prueft `arcdps_einrichten.json`; mit gueltigem Testhaken zeigt alles dorthin. `roh`
    ersetzt die Datei (Tests). Im Testmodus ist nur noch der Host des Testservers erlaubt.
    """
    kfg = copy.deepcopy(roh) if roh is not None else konfig_datei("arcdps_einrichten.json")
    _konfig_pruefen(kfg)
    basis = testbasis(umgebung)
    if basis:
        kfg["basis"] = {name: basis for name in kfg["basis"]}
        kfg["erlaubte_hosts"] = [urlparse(basis).hostname]
    return kfg


def arcdps_adressen(kfg: dict) -> tuple[str, str, str]:
    """Adressen von DLL, `.md5sum` und `.version` bei deltaconnected."""
    arc, basis = kfg["quellen"]["arcdps"], kfg["basis"]["deltaconnected"]
    return basis + arc["dll"], basis + arc["md5sum"], basis + arc["version"]


def github_api(kfg: dict, teil: str) -> str:
    """Adresse von `releases/latest` eines Plugins."""
    return kfg["basis"]["github_api"] + kfg["github"]["latest"].format(
        repo=kfg["quellen"][teil]["repo"]
    )


def github_download(kfg: dict, teil: str) -> str:
    """Erlaubter Anfang der Download-Adresse eines Plugins (`.../<repo>/releases/download/`)."""
    return kfg["basis"]["github"] + kfg["github"]["download"].format(
        repo=kfg["quellen"][teil]["repo"]
    )


def arcdps_info(
    kfg: dict, version_text: str, md5_text: str, muster: str | None = None
) -> QuellInfo:
    """QuellInfo von arcdps aus den Texten von `.version` und `.md5sum`. `.md5sum` darf `<md5>` oder
    `<md5>  <name>` sein (auch `*<name>`); ein anderer Name als die erwartete Datei macht die
    Antwort unbrauchbar.
    """
    arc = kfg["quellen"]["arcdps"]
    muster = muster or konfig_datei("einrichtung.json")["arcdps"]["versionsmuster"]
    version = version_text.strip()
    if not re.match(muster, version):
        raise QuellFehler(QUELLE_FEHLT, "version")
    teile = md5_text.split()
    if not 1 <= len(teile) <= 2 or not re.fullmatch(r"[0-9a-fA-F]{32}", teile[0]):
        raise QuellFehler(QUELLE_FEHLT, "md5sum")
    if len(teile) == 2 and teile[1].lstrip("*") != arc["datei"]:
        raise QuellFehler(QUELLE_FEHLT, "md5sum_name")
    return QuellInfo(
        teil="arcdps",
        version=version,
        url=arcdps_adressen(kfg)[0],
        datei=arc["datei"],
        hash_art="md5",
        hash=teile[0].lower(),
        groesse=None,
        max_bytes=int(arc["max_mb"] * MB),
        beschreibung=arc["beschreibung"],
        versionsvergleich="gleich",
    )


def github_info(kfg: dict, teil: str, daten) -> QuellInfo:
    """QuellInfo eines Plugins aus `releases/latest`. Verlangt genau ein Asset mit dem Namen aus der
    Konfig, `size` bis zur Grenze, `digest` (`sha256:...`) und die Adresse
    `<download><tag>/<asset>`.
    """
    q = kfg["quellen"][teil]
    if not isinstance(daten, dict):
        raise QuellFehler(QUELLE_FEHLT, "kein_objekt")
    tag = daten.get("tag_name")
    if not isinstance(tag, str) or not TAG.fullmatch(tag):
        raise QuellFehler(QUELLE_FEHLT, "tag")
    assets = daten.get("assets")
    if not isinstance(assets, list):
        raise QuellFehler(QUELLE_FEHLT, "assets")
    passend = [a for a in assets if isinstance(a, dict) and a.get("name") == q["asset"]]
    if len(passend) != 1:
        raise QuellFehler(QUELLE_FEHLT, "asset")
    asset = passend[0]
    groesse, max_bytes = asset.get("size"), int(q["max_mb"] * MB)
    if not isinstance(groesse, int) or isinstance(groesse, bool) or groesse <= 0:
        raise QuellFehler(QUELLE_FEHLT, "size")
    if groesse > max_bytes:
        raise QuellFehler(QUELLE_FEHLT, "zu_gross")
    digest = asset.get("digest")
    treffer = re.fullmatch(r"sha256:([0-9a-fA-F]{64})", digest) if isinstance(digest, str) else None
    if not treffer:
        raise QuellFehler(QUELLE_FEHLT, "digest")
    url = asset.get("browser_download_url")
    if url != f"{github_download(kfg, teil)}{tag}/{q['asset']}":
        raise QuellFehler(QUELLE_FEHLT, "adresse")
    return QuellInfo(
        teil=teil,
        version=tag,
        url=url,
        datei=q["asset"],
        hash_art="sha256",
        hash=treffer.group(1).lower(),
        groesse=groesse,
        max_bytes=max_bytes,
        beschreibung=q["beschreibung"],
        versionsvergleich="beginnt",
    )


def ohne_v(version: str) -> str:
    """Version ohne fuehrendes "v" (die Boon Table schreibt `v3.2.1.0`, ihr Tag heisst `v3.2.1`)."""
    return version[1:] if version[:1] in ("v", "V") else version


def aelter(installiert: str | None, release: str) -> bool | None:
    """Ist die installierte Version aelter als das Release? None, wenn eine nicht lesbar ist.
    Verglichen werden nur so viele Stellen, wie das Release hat: `2.20.1.1` ist nicht aelter als
    `v2.20.1`. Bei arcdps haben beide vier Stellen.
    """
    alt = tupel(ohne_v(installiert)) if installiert else None
    neu = tupel(ohne_v(release))
    if alt is None or neu is None:
        return None
    return alt[: len(neu)] < neu


def pe_grund(kopf: bytes) -> str | None:
    """Warum der Dateikopf keine 64-Bit-DLL ist; None, wenn er passt (MZ, PE32+, AMD64, DLL)."""
    if len(kopf) < 0x40 or kopf[:2] != b"MZ":
        return "kein_pe"
    pe = int.from_bytes(kopf[0x3C:0x40], "little")
    if len(kopf) < pe + 26 or kopf[pe : pe + 4] != b"PE\0\0":
        return "kein_pe"
    maschine = int.from_bytes(kopf[pe + 4 : pe + 6], "little")
    merkmale = int.from_bytes(kopf[pe + 22 : pe + 24], "little")
    magie = int.from_bytes(kopf[pe + 24 : pe + 26], "little")
    if maschine != AMD64 or magie != PE32_PLUS:
        return "nicht_64_bit"
    if not merkmale & DLL_MERKMAL:
        return "keine_dll"
    return None


def _version_passt(datei: str, info: QuellInfo) -> bool:
    """Dateiversion gegen Quelle: gleich (arcdps) oder beginnt mit dem Tag an einer Punktgrenze."""
    if info.versionsvergleich == "gleich":
        return datei == info.version
    datei, tag = ohne_v(datei), ohne_v(info.version)
    return datei == tag or datei.startswith(tag + ".")


def datei_pruefen(pfad: Path, info: QuellInfo, version: VersionsLeser) -> None:
    """Prueft einen Download: Groesse, Hash, PE-Kopf und Versionsressource. Liest die Datei nur (die
    Versionsressource ueber Windows, ohne sie zu laden). Wirft
    `QuellFehler(pruefung_fehlgeschlagen, grund)`, wenn etwas nicht passt.
    """
    groesse = pfad.stat().st_size
    if groesse > info.max_bytes:
        raise QuellFehler(PRUEFUNG, "zu_gross")
    if info.groesse is not None and groesse != info.groesse:
        raise QuellFehler(PRUEFUNG, "groesse")
    rechner = hashlib.new(info.hash_art)
    with pfad.open("rb") as f:
        kopf = f.read(KOPF_LESEN)
        rechner.update(kopf)
        for stueck in iter(lambda: f.read(MB), b""):
            rechner.update(stueck)
    if rechner.hexdigest() != info.hash:
        raise QuellFehler(PRUEFUNG, "hash")
    grund = pe_grund(kopf)
    if grund:
        raise QuellFehler(PRUEFUNG, grund)
    gelesen = version(str(pfad))
    if gelesen is None:
        raise QuellFehler(PRUEFUNG, "keine_version")
    if versionstext(gelesen.beschreibung) != info.beschreibung:
        raise QuellFehler(PRUEFUNG, "beschreibung")
    if not _version_passt(versionstext(gelesen.datei), info):
        raise QuellFehler(PRUEFUNG, "version")

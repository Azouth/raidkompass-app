"""Oeffentliche HTML-Seiten: Datenschutz, Nutzungsbedingungen, Download, Gilden-Vereinbarung und der
gemeinsame Seitenbaustein.

Die Texte kommen aus denselben Dateien wie in der App. Alles wird escaped, die Seiten laden
nichts nach (strenge CSP). Sprache der Anfrage, Rechtstexte nur ganz.
"""

from __future__ import annotations

import base64
import html
import json
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from urllib.parse import urlencode

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from starlette.requests import HTTPConnection

import raidkompass
from coach_server import sprache as sprache_modul
from coach_server.dienste import dienste_von

router = APIRouter()
APP_JSON = Path(raidkompass.__file__).parent / "konfig" / "app.json"
GW2API_JSON = APP_JSON.with_name("gw2api.json")
# Streng: kein Skript, nichts von aussen. `base-uri` und `frame-ancestors` erben nicht von
# `default-src` und stehen deshalb ausdruecklich da. Gilt per `main.SICHERHEITSKOEPFE` fuer jede
# Antwort ohne eigene CSP.
SEITEN_KOPF = {
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'unsafe-inline'; img-src data:; form-action 'self'; "
        "base-uri 'none'; frame-ancestors 'none'"
    ),
    "Cache-Control": "no-store",
}
# Angaben der Adresse, die der Sprachwechsel in der Fusszeile behaelt (`ansicht`): der Link der
# Zustimmungsseite, gekuerzt wie dort.
WECHSEL_BEHAELT = ("link",)
WERT_MAX = 100
PLATZHALTER = re.compile(r"\{(verantwortlicher|anschrift|email|stand|arenanet)\}")
_LOGO = base64.b64encode((Path(__file__).parent / "logo-128.png").read_bytes()).decode()
_STIL = (
    "body{margin:0;min-height:100vh;display:grid;place-items:center;background:#0b0910;"
    "background-image:radial-gradient(circle at 50% 0,#2a1640 0,#0b0910 70%);color:#ece6f2;"
    "font:16px/1.5 'Segoe UI',system-ui,sans-serif}"
    ".karte{width:min(30rem,90vw);margin:2rem 0 1rem;padding:2rem;border:1px solid #2e2340;"
    "border-radius:16px;background:#15121b;box-shadow:0 20px 60px rgba(0,0,0,.5);text-align:center}"
    ".karte.breit{width:min(52rem,92vw);text-align:left}"
    ".marke{display:flex;align-items:center;justify-content:center;gap:.6rem;color:#e9c27a;"
    "font-weight:600;letter-spacing:.04em}.logo{width:44px;height:44px;border-radius:50%;background:center/cover}"
    "h1{font-size:1.5rem;margin:1.2rem 0 .4rem}h2{font-size:1.1rem;margin:1.6rem 0 .4rem}"
    "p,li{color:#c9bfd6}p{margin:.6rem 0}"
    "table{width:100%;border-collapse:collapse;font-size:.9rem}th,td{padding:.4rem;"
    "border-bottom:1px solid #2e2340;vertical-align:top;text-align:left}th{color:#e9c27a}"
    ".code{margin:1.2rem 0;padding:1rem;border:1px solid #3a2b52;border-radius:12px;"
    "background:#0f0c14;font:700 2.2rem/1 Consolas,monospace;letter-spacing:.25em;color:#ff8fd8}"
    "button,.knopf{display:inline-block;margin-top:.6rem;padding:.8rem 1.6rem;border:0;"
    "border-radius:10px;cursor:pointer;font:600 1rem 'Segoe UI',sans-serif;color:#1a0f12;"
    "text-decoration:none;background:linear-gradient(#f3d28f,#d9a95a)}"
    "button:hover,.knopf:hover{filter:brightness(1.08)}"
    "button:focus-visible,a:focus-visible{outline:3px solid #ff8fd8;outline-offset:3px}"
    ".hinweis{font-size:.9rem;color:#a99bbb}a{color:#ff8fd8}"
    "textarea{width:100%;box-sizing:border-box;padding:.8rem;border:1px solid #3a2b52;"
    "border-radius:12px;background:#0f0c14;color:#c9bfd6;font:.95rem/1.45 'Segoe UI',sans-serif}"
    "footer{margin:0 0 2rem;font-size:.9rem;color:#a99bbb;text-align:center}"
)


def _e(wert: object) -> str:
    return html.escape(str(wert), quote=True)


@dataclass(frozen=True)
class Ansicht:
    """Sprache einer Browser-Seite und was Adressen und Fusszeile dazu brauchen. `wechsel`: Sprache
    und Adresse je anderer angebotener Sprache; leer, wo sich die Seite nicht neu laden laesst.
    """

    sprache: str = sprache_modul.STANDARD
    angeboten: tuple[str, ...] = (sprache_modul.STANDARD,)
    wechsel: tuple[tuple[str, str], ...] = ()

    def t(self, schluessel: str, **werte) -> str:
        """Text in der Sprache der Seite (nicht escaped)."""
        return sprache_modul.t(self.sprache, schluessel, **werte)

    def link(self, pfad: str) -> str:
        """Eigene Adresse, die die Sprache behaelt; mit nur einer angebotenen Sprache wie sie
        ist."""
        if len(self.angeboten) < 2:
            return pfad
        trenner = "&" if "?" in pfad else "?"
        return f"{pfad}{trenner}{urlencode({'sprache': self.sprache})}"


def ansicht(
    anfrage: HTTPConnection, betrieb: dict, gemerkt: str | None = None, wechsel: bool = False
) -> Ansicht:
    """Ansicht in der Sprache der Anfrage. Der Sprachlink behaelt nur Angaben aus `WECHSEL_BEHAELT`,
    damit nichts Fremdes in die Seite kommt.
    """
    code = sprache_modul.der_anfrage(anfrage, betrieb, gemerkt)
    erlaubt = sprache_modul.angeboten(betrieb)
    links: tuple[tuple[str, str], ...] = ()
    if wechsel:
        rest = [
            (k, v[:WERT_MAX]) for k, v in anfrage.query_params.multi_items() if k in WECHSEL_BEHAELT
        ][:1]
        links = tuple(
            (s, f"{anfrage.url.path}?{urlencode([*rest, ('sprache', s)])}")
            for s in erlaubt
            if s != code
        )
    return Ansicht(code, erlaubt, links)


@cache
def _json(pfad: Path) -> dict:
    return json.loads(pfad.read_text(encoding="utf-8"))


def angaben() -> dict:
    """Verantwortlicher, Anschrift, E-Mail, Stand und Impressum-Link aus der App-Konfig, dazu der
    ArenaNet-Pflichthinweis (`arenanet`, nur in `gw2api.json`, wie `datenschutz` in der App)."""
    app = _json(APP_JSON)
    arenanet = _json(GW2API_JSON)["pflichthinweis"]
    return {**app["datenschutz"], "impressum": app["impressum"], "arenanet": arenanet}


def fuellen(satz: str, sprache: str = sprache_modul.STANDARD) -> str:
    """Setzt die Angaben des Verantwortlichen ein (wie `Datenschutz.fuellen` in der App); den
    Stand als Datum in `sprache`."""
    werte = angaben()
    werte["stand"] = sprache_modul.datum(str(werte.get("stand") or ""), sprache)
    return PLATZHALTER.sub(lambda m: str(werte.get(m.group(1)) or "–"), satz)


def _fuss(a: Ansicht) -> str:
    teile = [
        f"<a href='{_e(a.link('/datenschutz'))}'>{_e(a.t('seite.fuss_datenschutz'))}</a>",
        f"<a href='{_e(a.link('/nutzung'))}'>{_e(a.t('seite.fuss_nutzung'))}</a>",
        f"<a href='{_e(angaben()['impressum'])}' rel='noopener'>"
        f"{_e(a.t('seite.fuss_impressum'))}</a>",
        *(
            f"<a href='{_e(adresse)}' hreflang='{_e(code)}' lang='{_e(code)}'>"
            f"{_e(sprache_modul.t(code, 'sprache.name'))}</a>"
            for code, adresse in a.wechsel
        ),
    ]
    return f"<footer>{' · '.join(teile)}</footer>"


def dokument(
    a: Ansicht, titel: str, inhalt: str, status: int = 200, breit: bool = False
) -> HTMLResponse:
    """HTML-Seite im Raidkompass-Stil mit Fusszeile; `inhalt` ist schon escaptes HTML."""
    koerper = (
        f"<!doctype html><html lang='{_e(a.sprache)}'><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{html.escape(titel)} - Raidkompass</title><style>{_STIL}</style><body><div>"
        f"<main class='karte{' breit' if breit else ''}'><div class='marke'><span class='logo' "
        f'style="background-image:url(data:image/png;base64,{_LOGO})"></span>'
        f"Raidkompass</div><h1>{html.escape(titel)}</h1>{inhalt}</main>{_fuss(a)}</div>"
        "</body></html>"
    )
    return HTMLResponse(koerper, status_code=status, headers=SEITEN_KOPF)


def seite(a: Ansicht, titel: str, text: str, status: int = 200, formular: str = "") -> HTMLResponse:
    """Kleine feste Seite (Anmeldung, Fehler): Titel und Text werden escaped."""
    return dokument(a, titel, f"<p>{html.escape(text)}</p>{formular}", status)


def nicht_gefunden(a: Ansicht) -> HTMLResponse:
    """Seite "Nicht gefunden" (404) in der Sprache der Ansicht."""
    return seite(a, a.t("seite.nicht_gefunden_titel"), a.t("seite.nicht_gefunden_text"), 404)


def _absatz(text: str, sprache: str) -> str:
    return f"<p>{html.escape(fuellen(text, sprache))}</p>"


def rechtstext(a: Ansicht, name: str) -> tuple[dict, str, str]:
    """Rechtstext in der Sprache der Ansicht oder ganz auf Deutsch: (Text, Sprache, Vorspann). Der
    Vorspann erklaert, dass es den Text nur deutsch gibt; `rechtstext_ende` schliesst sein
    Element.
    """
    text, gezeigt = sprache_modul.rechtstext(name, a.sprache)
    if gezeigt == a.sprache:
        return text, gezeigt, ""
    hinweis = f"<p class='hinweis'>{html.escape(a.t('recht.nur_deutsch'))}</p>"
    return text, gezeigt, f"{hinweis}<div lang='{_e(gezeigt)}'>"


def rechtstext_ende(vorspann: str) -> str:
    """Schliesst das Element, das `rechtstext` im Vorspann geoeffnet hat."""
    return "</div>" if vorspann else ""


def _abschnitte(t: dict, sprache: str) -> str:
    """Abschnitte mit Absaetzen, Punkten und der Tabelle aus `daten` (wie in der App)."""
    teile = []
    for a in t["abschnitte"]:
        teile.append(f"<h2>{html.escape(a['titel'])}</h2>")
        teile += [_absatz(s, sprache) for s in a.get("absaetze", [])]
        if a.get("punkte"):
            punkte = "".join(f"<li>{html.escape(fuellen(p, sprache))}</li>" for p in a["punkte"])
            teile.append(f"<ul>{punkte}</ul>")
        # Wie in der App: Rechtsgrundlagen je Nummer unter "Rechtliches im Detail".
        if a.get("daten"):
            teile.append(_tabelle(t, ("nr", "was", "wozu", "wer", "wie_lange"), sprache))
        if a.get("rechtliches"):
            teile.append(_tabelle(t, ("nr", "name", "grundlage"), sprache))
    return "".join(teile)


def _tabelle(t: dict, spalten: tuple[str, ...], sprache: str) -> str:
    """Tabelle aus `daten`; "nr" ist die laufende Nummer, die beide Tabellen verbindet."""
    kopf = "".join(f"<th>{html.escape(t['daten_kopf'][s])}</th>" for s in spalten)
    zeilen = "".join(
        "<tr>"
        + "".join(
            f"<td>{nr}</td>"
            if s == "nr"
            else f"<td>{html.escape(fuellen(e.get(s) or '–', sprache))}</td>"
            for s in spalten
        )
        for nr, e in enumerate(t["daten"], start=1)
    )
    return f"<table><thead><tr>{kopf}</tr></thead><tbody>{zeilen}</tbody></table>"


def datenschutz_seite(a: Ansicht) -> HTMLResponse:
    """Der Datenschutzhinweis der App, dazu der Abschnitt fuer Mitspieler ohne Raidkompass."""
    t, gezeigt, vorspann = rechtstext(a, "datenschutz")
    kurz = "".join(f"<li>{html.escape(fuellen(s, gezeigt))}</li>" for s in t.get("kurz", []))
    mitspieler = t["mitspieler"]
    inhalt = (
        f"{vorspann}<p class='hinweis'>{html.escape(fuellen(t['stand'], gezeigt))}</p>"
        f"<h2>{html.escape(t['kurz_titel'])}</h2><ul>{kurz}</ul>"
        f"<h2>{html.escape(mitspieler['titel'])}</h2>"
        + "".join(_absatz(s, gezeigt) for s in mitspieler["absaetze"])
        + _abschnitte(t, gezeigt)
        + rechtstext_ende(vorspann)
    )
    return dokument(a, t["titel"], inhalt, breit=True)


def nutzung_seite(a: Ansicht) -> HTMLResponse:
    """Die Nutzungsbedingungen der App."""
    t, gezeigt, vorspann = rechtstext(a, "nutzung")
    inhalt = (
        f"{vorspann}<p class='hinweis'>{html.escape(fuellen(t['stand'], gezeigt))}</p>"
        + _abschnitte(t, gezeigt)
        + rechtstext_ende(vorspann)
    )
    return dokument(a, t["titel"], inhalt, breit=True)


@router.get("/datenschutz")
async def datenschutz(request: Request) -> HTMLResponse:
    """Der Datenschutzhinweis in der Sprache der Anfrage."""
    return datenschutz_seite(ansicht(request, dienste_von(request).betrieb, wechsel=True))


@router.get("/nutzung")
async def nutzung(request: Request) -> HTMLResponse:
    """Die Nutzungsbedingungen in der Sprache der Anfrage."""
    return nutzung_seite(ansicht(request, dienste_von(request).betrieb, wechsel=True))


@router.get("/vereinbarung")
async def vereinbarung(request: Request) -> HTMLResponse:
    """Die geltende Gilden-Vereinbarung ohne Namen einer Gilde, dazu der Hinweis zum Anheften
    (Art. 26 Abs. 2: das Wesentliche fuer alle lesbar; Link aus dem Schritt in der App)."""
    d = dienste_von(request)
    a = ansicht(request, d.betrieb, wechsel=True)
    v, gezeigt, vorspann = rechtstext(a, "gilden_vereinbarung")
    einleitung = (
        v["einleitung"]
        .replace('"{server}"', sprache_modul.t(gezeigt, "recht.name_des_servers"))
        .replace("{name}", sprache_modul.t(gezeigt, "recht.ein_admin"))
    )
    abschnitte = "".join(
        f"<h2>{html.escape(teil['titel'])}</h2><ol>"
        + "".join(f"<li>{html.escape(fuellen(p, gezeigt))}</li>" for p in teil["punkte"])
        + "</ol>"
        for teil in v["abschnitte"]
    )
    adresse = f"{d.konfig.oeffentliche_url}/datenschutz"
    hinweis = (
        v["serverhinweis"]
        .replace("{datenschutz}", adresse)
        .replace("{gilde}", sprache_modul.t(gezeigt, "recht.name_der_gilde"))
        .replace("{verwalter}", sprache_modul.t(gezeigt, "recht.namen_der_verwalter"))
    )
    fassung = sprache_modul.t(gezeigt, "recht.fassung", version=v["version"])
    titel = sprache_modul.t(gezeigt, "recht.serverhinweis_titel")
    inhalt = (
        f"{vorspann}<p class='hinweis'>{html.escape(fassung)}</p>{_absatz(einleitung, gezeigt)}"
        f"{abschnitte}<h2>{html.escape(titel)}</h2>{_absatz(hinweis, gezeigt)}"
        + rechtstext_ende(vorspann)
    )
    return dokument(a, v["titel"], inhalt, breit=True)


@router.get("/download")
async def download(request: Request) -> HTMLResponse:
    """Link auf das Setup im Update-Feed, dazu Datenschutz und Nutzungsbedingungen."""
    d = dienste_von(request)
    a = ansicht(request, d.betrieb, wechsel=True)
    setup = html.escape(d.betrieb["seiten"]["setup"], quote=True)
    inhalt = (
        f"<p>{html.escape(a.t('download.text'))}</p>"
        f"<a class='knopf' href='{setup}'>{html.escape(a.t('download.knopf'))}</a>"
        f"<p class='hinweis'>{html.escape(a.t('download.hinweis'))}</p>"
    )
    return dokument(a, a.t("download.titel"), inhalt)

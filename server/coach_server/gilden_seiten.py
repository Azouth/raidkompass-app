"""Browser-Seiten "Gilde anmelden" und Betreiber-Routen dazu (Ablauf in `gilden_antrag.py`).

Nur mit `gilden.an` und Discord; sonst zeigen `/gilde/anfragen*` "Bald geöffnet", alle anderen
"Nicht gefunden". Jede Seite: Mengengrenze je Adresse, alles escaped, keine Cookies, Formulare
nur an den eigenen Server und Discord (CSP `form-action`).
"""

from __future__ import annotations

import asyncio
import hmac
import html
from urllib.parse import urlencode

from fastapi import APIRouter, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse

from coach_server import gilden_antrag
from coach_server.auth import formular_felder
from coach_server.dienste import ApiFehler, Dienste, dienste_von
from coach_server.eingabe import absender
from coach_server.gilden_discord import DiscordFehler
from coach_server.seiten import (
    SEITEN_KOPF,
    Ansicht,
    ansicht,
    dokument,
    fuellen,
    nicht_gefunden,
    rechtstext,
    rechtstext_ende,
)
from coach_server.zugriff import Betreiber, IdPfad, betreiber_noetig

router = APIRouter(prefix="/gilde")
admin_router = APIRouter(prefix="/v1/admin/gilden", dependencies=[betreiber_noetig()])


def _kopf(d: Dienste) -> dict:
    """CSP der Seiten: Formulare duerfen zum eigenen Server und weiter zur Discord-Anmeldung."""
    discord = f" {d.gilden_discord.anmeldeseite}" if d.gilden_discord else ""
    csp = SEITEN_KOPF["Content-Security-Policy"].replace(
        "form-action 'self'", f"form-action 'self'{discord}"
    )
    return {**SEITEN_KOPF, "Content-Security-Policy": csp}


def _seite(
    d: Dienste, a: Ansicht, titel: str, inhalt: str, status: int = 200, breit: bool = False
) -> HTMLResponse:
    antwort = dokument(a, titel, inhalt, status, breit)
    antwort.headers.update(_kopf(d))
    return antwort


def _text(
    d: Dienste, a: Ansicht, titel_schluessel: str, text: str, status: int = 200, rest: str = ""
) -> HTMLResponse:
    """Kleine Seite: Titel aus dem Text `titel_schluessel`, darunter `text` (fertig, wird
    escaped) und `rest` (schon escaptes HTML)."""
    return _seite(d, a, a.t(titel_schluessel), f"<p>{html.escape(text)}</p>{rest}", status)


def _e(wert: object) -> str:
    return html.escape(str(wert), quote=True)


def _gesperrt(request: Request, a: Ansicht, antrag: bool = False) -> HTMLResponse | None:
    """Antwortseite, wenn die Funktion aus ist oder die Adresse zu oft fragt; sonst None. Die
    Antragsseite zeigt dann "Bald geöffnet" mit 200, nicht 503: Es ist ein geplanter Zustand,
    kein Ausfall.
    """
    d = dienste_von(request)
    if not d.betrieb["gilden"]["an"] or d.gilden_discord is None:
        if antrag:
            return _text(d, a, "gilde.bald_titel", a.t("gilde.bald_text"))
        return nicht_gefunden(a)
    grenze = d.betrieb["gilden"]["antrag"]["seiten_je_min"]
    if not d.begrenzer.erlaubt("gilde_seite", absender(request), grenze, 60):
        return _text(d, a, "seite.zu_viele_versuche", a.t("seite.warte_kurz"), 429)
    return None


def _ansicht(request: Request, gemerkt: str | None = None, wechsel: bool = False) -> Ansicht:
    return ansicht(request, dienste_von(request).betrieb, gemerkt, wechsel)


def _weiter(d: Dienste, adresse: str) -> RedirectResponse:
    return RedirectResponse(adresse, status_code=303, headers=_kopf(d))


def _knopf_formular(a: Ansicht, ziel: str, felder: dict, knopf: str) -> str:
    versteckt = "".join(
        f"<input type='hidden' name='{_e(k)}' value='{_e(v)}'>" for k, v in felder.items()
    )
    return (
        f"<form method='post' action='{_e(a.link(ziel))}'>{versteckt}"
        f"<button>{_e(knopf)}</button></form>"
    )


# ------------------------------------------------------------------ Antrag


@router.get("/anfragen")
async def anfragen(request: Request) -> Response:
    """Startseite des Antrags."""
    a = _ansicht(request, wechsel=True)
    if (sperre := _gesperrt(request, a, antrag=True)) is not None:
        return sperre
    d = dienste_von(request)
    rest = _knopf_formular(a, "/gilde/anfragen", {}, a.t("seite.mit_discord_anmelden")) + (
        f"<p class='hinweis'>{_e(a.t('gilde.anfragen_hinweis'))}</p>"
    )
    return _text(d, a, "gilde.anfragen_titel", a.t("gilde.anfragen_text"), rest=rest)


@router.post("/anfragen")
async def anfragen_start(request: Request) -> Response:
    """Startet die Discord-Anmeldung des Anfragenden; die Sprache reist im Vorgang mit."""
    a = _ansicht(request)
    if (sperre := _gesperrt(request, a, antrag=True)) is not None:
        return sperre
    d = dienste_von(request)
    state, verifier = gilden_antrag.vorgang_anlegen(d, "antrag", sprache=a.sprache)
    return _weiter(d, d.gilden_discord.login_url(state, verifier))


@router.post("/anfragen/server")
async def anfragen_server(request: Request) -> Response:
    """Nimmt die Wahl des Servers an und zeigt den Link fuer den Discord-Admin."""
    a = _ansicht(request)
    if (sperre := _gesperrt(request, a, antrag=True)) is not None:
        return sperre
    d = dienste_von(request)
    felder = await formular_felder(request)
    vorgang = gilden_antrag.vorgang_zu_schritt(d, felder.get("schritt", ""), "antrag")
    server, name = felder.get("server", ""), felder.get("name", "")
    if vorgang is None or not hmac.compare_digest(
        gilden_antrag.stempel(vorgang["schluessel"], server, name), felder.get("stempel", "")
    ):
        return _text(d, a, "seite.link_abgelaufen", a.t("gilde.neu_anfangen"), 400)
    try:
        link = gilden_antrag.antrag_anlegen(d, vorgang, server, name)
    except ApiFehler as fehler:
        text = a.t(f"gilde.antrag_fehler.{fehler.code}")
        return _text(d, a, "gilde.antrag_fehler_titel", text, fehler.status)
    # Ohne Sprache: die Seite fuer den Discord-Admin richtet sich nach dessen Browser.
    adresse = f"{d.konfig.oeffentliche_url}/gilde/zustimmen?{urlencode({'link': link})}"
    tage = d.betrieb["gilden"]["antrag"]["link_tage"]
    # Wer selbst Besitzer oder Admin ist, stimmt gleich selbst zu (Discord prueft es).
    selbst = _e(a.t("gilde.selbst_zustimmen")).replace(
        "{link}", f"<a href='{_e(adresse)}'>{_e(a.t('gilde.selbst_zustimmen_link'))}</a>"
    )
    rest = (
        f"<p class='code' style='font-size:1rem;letter-spacing:0;word-break:break-all'>"
        f"{_e(adresse)}</p><p class='hinweis'>{_e(a.t('gilde.gestellt_hinweis'))}</p>"
        f"<p>{selbst}</p>"
    )
    text = a.t("gilde.gestellt_text", name=name, tage=tage)
    return _text(d, a, "gilde.gestellt_titel", text, rest=rest)


def _serverwahl(d: Dienste, a: Ansicht, vorgang, anmeldung) -> HTMLResponse:
    """Seite mit den Servern, fuer die ein Antrag geht; jede Wahl ist beglaubigt."""
    liste = gilden_antrag.waehlbar(d, anmeldung)
    if not liste:
        gilden_antrag.vorgang_loeschen(d, vorgang)
        return _text(d, a, "gilde.kein_server_titel", a.t("gilde.kein_server_text"))
    schritt, schluessel = gilden_antrag.vorgang_schritt(
        d, vorgang, anmeldung.discord_id, anmeldung.name
    )
    knoepfe = "".join(
        _knopf_formular(
            a,
            "/gilde/anfragen/server",
            {
                "schritt": schritt,
                "server": s,
                "name": n,
                "stempel": gilden_antrag.stempel(schluessel, s, n),
            },
            a.t("gilde.server_admin", name=n or s) if admin else n or s,
        )
        for s, n, admin in liste
    )
    return _text(d, a, "gilde.serverwahl_titel", a.t("gilde.serverwahl_text"), rest=knoepfe)


# ------------------------------------------------------------------ Zustimmung


@router.get("/zustimmen")
async def zustimmen(request: Request, link: str = "") -> Response:
    """Seite fuer den Discord-Admin; Namen erst nach der Discord-Anmeldung."""
    a = _ansicht(request, wechsel=True)
    if (sperre := _gesperrt(request, a)) is not None:
        return sperre
    d = dienste_von(request)
    if gilden_antrag.antrag_zu_link(d, link[:100]) is None:
        return _abgelaufen(d, a)
    rest = _knopf_formular(a, "/gilde/zustimmen", {"link": link}, a.t("seite.mit_discord_anmelden"))
    return _text(d, a, "gilde.zustimmen_titel", a.t("gilde.zustimmen_text"), rest=rest)


def _abgelaufen(d: Dienste, a: Ansicht) -> HTMLResponse:
    tage = d.betrieb["gilden"]["antrag"]["link_tage"]
    return _text(d, a, "gilde.abgelaufen_titel", a.t("gilde.abgelaufen_text", tage=tage), 410)


@router.post("/zustimmen")
async def zustimmen_start(request: Request) -> Response:
    """Startet die Discord-Anmeldung des Discord-Admins; die Sprache reist im Vorgang mit."""
    a = _ansicht(request)
    if (sperre := _gesperrt(request, a)) is not None:
        return sperre
    d = dienste_von(request)
    antrag = gilden_antrag.antrag_zu_link(d, (await formular_felder(request)).get("link", "")[:100])
    if antrag is None:
        return _abgelaufen(d, a)
    state, verifier = gilden_antrag.vorgang_anlegen(d, "zustimmung", antrag["id"], a.sprache)
    return _weiter(d, d.gilden_discord.login_url(state, verifier))


def _lang(a: Ansicht, gezeigt: str) -> str:
    """`lang`-Angabe fuer einen Rechtstext, der auf dieser Seite nur deutsch steht."""
    return f" lang='{_e(gezeigt)}'" if gezeigt != a.sprache else ""


def _zustimmungsseite(
    d: Dienste, a: Ansicht, antrag, vorgang, schritt: str, meldung: str = ""
) -> HTMLResponse:
    """Zustimmungsseite mit Text, Vereinbarung, Verwalter und Haken. Die Vereinbarung steht in der
    Sprache der Seite oder ganz auf Deutsch (`seiten.rechtstext`).
    """
    v, gezeigt, vorspann = rechtstext(a, "gilden_vereinbarung")
    einleitung = (
        fuellen(v["einleitung"], gezeigt)
        .replace("{server}", antrag["gilde_name"])
        .replace("{name}", vorgang["ident_name"])
    )
    abschnitte = "".join(
        f"<h2>{_e(teil['titel'])}</h2><ol>"
        + "".join(f"<li>{_e(fuellen(p, gezeigt))}</li>" for p in teil["punkte"])
        + "</ol>"
        for teil in v["abschnitte"]
    )
    vereinbarung = (
        f"<details><summary>{_e(a.t('gilde.vereinbarung_lesen', version=v['version']))}</summary>"
        f"{vorspann}<h2>{_e(v['titel'])}</h2><p>{_e(einleitung)}</p>"
        f"{abschnitte}{rechtstext_ende(vorspann)}</details>"
    )
    # Teil C direkt am Haken des Verwalters: Er sieht, was er persoenlich annimmt.
    teil_c = gilden_antrag.vereinbarung_teil(v, "C")
    teil_c_html = (
        f"<details><summary>{_e(a.t('gilde.teil_lesen', titel=teil_c['titel']))}</summary>"
        f"<ol{_lang(a, gezeigt)}>"
        + "".join(f"<li>{_e(fuellen(p, gezeigt))}</li>" for p in teil_c["punkte"])
        + "</ol></details>"
    )
    wahl = (
        "<p><label><input type='radio' name='verwalter' value='selbst' checked> "
        f"{_e(a.t('gilde.ich_selbst'))}</label>"
    )
    if antrag["discord_id"] != vorgang["ident_discord_id"]:
        wahl += (
            "<br><label><input type='radio' name='verwalter' value='anfragender'> "
            f"{_e(a.t('gilde.fragt_an', name=antrag['name']))}</label>"
        )
    wahl += "</p>"
    fehler = f"<p class='hinweis' role='alert'>{_e(meldung)}</p>" if meldung else ""
    formular = (
        f"<form method='post' action='{_e(a.link('/gilde/zustimmen/weiter'))}'>"
        f"<input type='hidden' name='schritt' value='{_e(schritt)}'>"
        f"<input type='hidden' name='fassung' value='{v['version']}'>"
        f"<h2>{_e(a.t('gilde.wer_verwaltet'))}</h2>"
        f"<p class='hinweis'>{_e(a.t('gilde.verwalter_hinweis'))}</p>"
        f"{wahl}{fehler}"
        "<p><label><input type='checkbox' name='versichert' value='ja'> "
        f"{_e(a.t('gilde.haken_annehmen'))}</label></p>"
        "<p><label><input type='checkbox' name='eu' value='ja'> "
        f"{_e(a.t('gilde.haken_eu'))}</label></p>"
        "<p><label><input type='checkbox' name='persoenlich' value='ja'> "
        f"{_e(a.t('gilde.haken_persoenlich'))}</label></p>{teil_c_html}"
        f"<button>{_e(a.t('gilde.zustimmen_knopf'))}</button></form>"
    )
    punkte = (
        "<ol>"
        + "".join(
            f"<li>{_e(a.t(f'gilde.{punkt}'))}</li>"
            for punkt in ("punkt_bot", "punkt_vereinbarung", "punkt_verwalter", "punkt_anheften")
        )
        + f"</ol><p class='hinweis'>{_e(a.t('gilde.gespeichert'))}</p>"
    )
    text = a.t("gilde.moechte_anmelden", name=antrag["name"], server=antrag["gilde_name"])
    inhalt = f"<p>{_e(text)}</p>{punkte}{vereinbarung}{formular}"
    return _seite(d, a, a.t("gilde.zustimmen_titel"), inhalt, breit=True)


@router.post("/zustimmen/weiter")
async def zustimmen_weiter(request: Request) -> Response:
    """Nimmt Haken und Verwalter an und schickt den Admin zum Bot-Dialog von Discord."""
    a = _ansicht(request)
    if (sperre := _gesperrt(request, a)) is not None:
        return sperre
    d = dienste_von(request)
    felder = await formular_felder(request)
    vorgang = gilden_antrag.vorgang_zu_schritt(d, felder.get("schritt", ""), "zustimmung")
    antrag = gilden_antrag.antrag_lesen(d, vorgang["antrag_id"]) if vorgang else None
    if vorgang is None or antrag is None:
        return _abgelaufen(d, a)
    if felder.get("fassung") != str(gilden_antrag.vereinbarung()["version"]):
        # Gespeichert wird die Fassung, die der Admin gelesen hat.
        meldung = a.t("gilde.neue_fassung")
        return _zustimmungsseite(d, a, antrag, vorgang, felder["schritt"], meldung)
    if felder.get("versichert") != "ja" or felder.get("eu") != "ja":
        meldung = a.t("gilde.beide_haken")
        return _zustimmungsseite(d, a, antrag, vorgang, felder["schritt"], meldung)
    verwalter = "anfragender" if felder.get("verwalter") == "anfragender" else "selbst"
    if antrag["discord_id"] == vorgang["ident_discord_id"]:
        verwalter = "selbst"
    if verwalter == "selbst" and felder.get("persoenlich") != "ja":
        meldung = a.t("gilde.persoenlich_fehlt")
        return _zustimmungsseite(d, a, antrag, vorgang, felder["schritt"], meldung)
    # Die im Formular bestaetigte Fassung (oben mit der geltenden verglichen) reist mit.
    fassung = int(felder["fassung"])
    state, verifier = gilden_antrag.vorgang_zum_bot(d, vorgang, verwalter, fassung)
    rechte = d.betrieb["gilden"]["antrag"]["bot_rechte"]
    return _weiter(d, d.gilden_discord.bot_url(state, verifier, antrag["discord_guild_id"], rechte))


# ------------------------------------------------------------------ Rueckweg von Discord


@router.get("/discord")
async def rueckweg(request: Request, code: str = "", state: str = "", error: str = "") -> Response:
    """Rueckkehr von Discord fuer Antrag, Admin-Nachweis und Bot (Sprache aus dem Vorgang)."""
    if (sperre := _gesperrt(request, _ansicht(request))) is not None:
        return sperre
    d = dienste_von(request)
    vorgang = gilden_antrag.vorgang_zu_state(d, state[:100])
    a = _ansicht(request, vorgang["sprache"] if vorgang else None)
    if vorgang is None or error or not code:
        return _text(d, a, "seite.anmeldung_nicht_moeglich", a.t("gilde.von_vorn"), 400)
    try:
        anmeldung = await asyncio.to_thread(
            d.gilden_discord.ermitteln, code[:200], vorgang["pkce_verifier"]
        )
    except DiscordFehler:
        gilden_antrag.vorgang_loeschen(d, vorgang)
        text = a.t("seite.discord_nicht_bestaetigt")
        return _text(d, a, "seite.anmeldung_nicht_moeglich", text, 400)
    if vorgang["art"] == "antrag":
        return _serverwahl(d, a, vorgang, anmeldung)
    if vorgang["art"] == "zustimmung":
        return _admin_pruefen(d, a, vorgang, anmeldung)
    return await _bot_fertig(d, a, vorgang, anmeldung)


def _admin_pruefen(d: Dienste, a: Ansicht, vorgang, anmeldung) -> HTMLResponse:
    """Nur Besitzer oder Recht ADMINISTRATOR fuer genau diesen Server kommen weiter."""
    antrag = gilden_antrag.antrag_lesen(d, vorgang["antrag_id"])
    if antrag is None:
        gilden_antrag.vorgang_loeschen(d, vorgang)
        return _abgelaufen(d, a)
    server = anmeldung.server.get(antrag["discord_guild_id"])
    if server is None or server.nachweis is None:
        gilden_antrag.vorgang_loeschen(d, vorgang)
        return _text(d, a, "gilde.nur_admins_titel", a.t("gilde.nur_admins_text"), 403)
    schritt, _ = gilden_antrag.vorgang_schritt(
        d, vorgang, anmeldung.discord_id, anmeldung.name, server.nachweis
    )
    return _zustimmungsseite(
        d, a, antrag, gilden_antrag.vorgang_zu_schritt(d, schritt, "zustimmung"), schritt
    )


async def _bot_fertig(d: Dienste, a: Ansicht, vorgang, anmeldung) -> HTMLResponse:
    """Nach dem Bot-Dialog: Gilde anlegen oder den Bot wieder abziehen."""
    try:
        gilde_id, antrag = gilden_antrag.zustimmen(d, vorgang, anmeldung)
    except ApiFehler as fehler:
        gilden_antrag.vorgang_loeschen(d, vorgang)
        await _bot_abziehen(d, anmeldung)
        text = a.t(f"gilde.fehler.{fehler.code}")
        return _text(d, a, "gilde.fehler_titel", text, fehler.status)
    d.bot.gilde_zugestimmt(antrag["gilde_name"], antrag["name"], vorgang["ident_name"])
    v, gezeigt, _ = rechtstext(a, "gilden_vereinbarung")
    anders = _lang(a, gezeigt)
    with d.db.verbinden() as c:
        # Gilde und Kontakt fuer Mitglieder ohne App (Art. 26 Abs. 2 DSGVO)
        gilde = c.execute(
            "SELECT g.name, z.verwalter_name FROM gilden g "
            "JOIN gilden_zustimmungen z ON z.gilde_id = g.id WHERE g.id = ?",
            (gilde_id,),
        ).fetchone()
    hinweis = (
        fuellen(v["serverhinweis"], gezeigt)
        .replace("{datenschutz}", f"{d.konfig.oeffentliche_url}/datenschutz")
        .replace("{gilde}", gilde["name"])
        .replace("{verwalter}", gilde["verwalter_name"])
    )
    rest = (
        f"<h2>{_e(a.t('gilde.anheften_titel'))}</h2>"
        f"<p class='hinweis'>{_e(a.t('gilde.anheften_hinweis'))}</p>"
        f"<textarea readonly rows='9'{anders}>{_e(hinweis)}</textarea>"
    )
    return _text(d, a, "gilde.fertig_titel", a.t("gilde.fertig_text"), rest=rest)


async def _bot_abziehen(d: Dienste, anmeldung) -> None:
    """Kam der Bot auf einen Server, der keine Gilde ist, verlaesst er ihn wieder."""
    if anmeldung.bot_server is None:
        return
    nummer = anmeldung.bot_server[0]
    with d.db.verbinden() as c:
        gilde = c.execute("SELECT 1 FROM gilden WHERE discord_guild_id = ?", (nummer,)).fetchone()
    if gilde is None:
        await asyncio.to_thread(d.gilden_discord.bot_entfernen, nummer)


# ------------------------------------------------------------------ Betreiber


@admin_router.get("")
async def gilden_uebersicht(request: Request) -> dict:
    """Alle Gilden mit Status und Mitgliedern, offene Antraege (Admin-Reiter)."""
    d = dienste_von(request)
    return {**gilden_antrag.uebersicht(d), "an": d.betrieb["gilden"]["an"]}


@admin_router.post("/{gilde_id}/bestaetigen")
async def gilde_bestaetigen(request: Request, gilde_id: IdPfad, ich: Betreiber) -> dict:
    """Betreiber macht eine zugestimmte Gilde aktiv; erst dann melden sich Mitglieder an."""
    d = dienste_von(request)
    gilden_antrag.bestaetigen(d, gilde_id, ich)
    return gilden_antrag.uebersicht(d)


@admin_router.post("/{gilde_id}/ablehnen")
async def gilde_ablehnen(request: Request, gilde_id: IdPfad, ich: Betreiber) -> dict:
    """Betreiber lehnt eine zugestimmte Gilde ab; der Bot verlaesst den Server."""
    d = dienste_von(request)
    server = gilden_antrag.ablehnen(d, gilde_id, ich)
    if d.gilden_discord is not None:
        await asyncio.to_thread(d.gilden_discord.bot_entfernen, server)
    return gilden_antrag.uebersicht(d)


@admin_router.delete("/antraege/{antrag_id}")
async def antrag_loeschen(request: Request, antrag_id: IdPfad, ich: Betreiber) -> dict:
    """Betreiber loescht einen offenen Antrag."""
    d = dienste_von(request)
    gilden_antrag.antrag_loeschen(d, antrag_id, ich)
    return gilden_antrag.uebersicht(d)

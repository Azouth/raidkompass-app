"""Anmelde-Tickets: Login ueber den Browser mit Pruefcode und Bestaetigung.

Erst die Bestaetigung per Knopf schlaegt die Identitaet dem Ticket zu; sonst koennte jemand
seinen Login-Link einem Opfer schicken und dessen Anmeldung abholen. Von allen
Einmal-Geheimnissen steht nur der SHA-256 in der Datenbank. Das Ticket haelt nur Gildennummern,
nie die Serverliste oder Rollen-IDs.
"""

from __future__ import annotations

import hmac
import json
import secrets
from datetime import timedelta

from coach_server import gilden, ohne_gilde
from coach_server.anmeldung import geltender_status, hash_von, konto_sperre, mitglied_aus
from coach_server.dienste import Dienste
from coach_server.eingabe import kennung_pruefen, name_bereinigen
from coach_server.identitaet import Identitaet
from coach_server.sprache import STANDARD
from coach_server.uhr import zeit_text

# Ohne leicht verwechselbare Zeichen (0/O, 1/I): der Code wird abgelesen und verglichen.
PRUEFCODE_ZEICHEN = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


class LoginTickets:
    """Anlegen, Bestaetigen und Abfragen der Anmelde-Tickets."""

    def __init__(self, d: Dienste):
        self._d = d

    def ticket_anlegen(
        self, geraet: object = None, ohne_gilde_ok: bool = False
    ) -> tuple[str, str, str]:
        """Neues Ticket: (geheimes Ticket, oeffentlicher Code, Pruefcode), kurz gueltig.
        `ohne_gilde_ok`: die App kennt die Nutzung ohne Gilde."""
        d = self._d
        geheim, code = secrets.token_urlsafe(32), secrets.token_urlsafe(16)
        laenge = d.betrieb["login"]["pruefcode_laenge"]
        zeichen = [secrets.choice(PRUEFCODE_ZEICHEN) for _ in range(laenge)]
        pruefcode = "".join(zeichen[: laenge // 2]) + "-" + "".join(zeichen[laenge // 2 :])
        bis = d.uhr.jetzt() + timedelta(seconds=d.betrieb["login"]["gueltig_s"])
        with d.db.verbinden() as c:
            c.execute(
                "INSERT INTO anmelde_tickets (ticket_hash, code_hash, pkce_verifier, pruefcode, "
                "geraet, laeuft_ab, ohne_gilde) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    hash_von(geheim),
                    hash_von(code),
                    secrets.token_urlsafe(48),
                    pruefcode,
                    kennung_pruefen(geraet),
                    zeit_text(bis),
                    int(ohne_gilde_ok),
                ),
            )
        return geheim, code, pruefcode

    def offenes_ticket(self, *, code: str | None = None, state: str | None = None):
        """Offenes, nicht abgelaufenes Ticket zu Code oder State (Zeile) oder None."""
        jetzt = zeit_text(self._d.uhr.jetzt())
        with self._d.db.verbinden() as c:
            if code is not None:
                zeile = c.execute(
                    "SELECT * FROM anmelde_tickets WHERE code_hash = ? AND status = 'offen' AND "
                    "laeuft_ab > ?",
                    (hash_von(code), jetzt),
                ).fetchone()
            else:
                zeile = c.execute(
                    "SELECT * FROM anmelde_tickets WHERE state_hash = ? AND status = 'offen' AND "
                    "laeuft_ab > ?",
                    (hash_von(state or ""), jetzt),
                ).fetchone()
        return zeile

    def state_vergeben(self, ticket, sprache: str = STANDARD) -> str:
        """Neuer OAuth-state fuer dieses Ticket (jeder Aufruf von `/auth/login` ersetzt ihn), dazu
        die Sprache der Anmeldeseite fuer die Seiten nach dem Rueckweg von Discord."""
        state = secrets.token_urlsafe(32)
        with self._d.db.verbinden() as c:
            c.execute(
                "UPDATE anmelde_tickets SET state_hash = ?, sprache = ? WHERE ticket_hash = ?",
                (hash_von(state), sprache, ticket["ticket_hash"]),
            )
        return state

    def identitaet_vormerken(self, ticket, identitaet: Identitaet) -> dict | None:
        """Haengt die ermittelte Identitaet an ein offenes Ticket, ohne es abzuschliessen; None,
        wenn es nicht mehr offen ist. Der Schluessel steht nur in der Bestaetigungsseite und
        schuetzt gegen Formulare fremder Seiten.
        """
        d = self._d
        schluessel = secrets.token_urlsafe(16)
        name = name_bereinigen(identitaet.name, d.betrieb["name_max"])
        with d.db.verbinden() as c:
            nummer = gilden.aktive_discord_ids(c)
            regeln = {
                z["discord_guild_id"]: z
                for z in c.execute(
                    "SELECT discord_guild_id, zugang_rolle_id, raidlead_rolle_id FROM gilden "
                    "WHERE status = 'aktiv'"
                )
            }
            gilden_treffer, gilden_ohne = set(identitaet.gilden), set(identitaet.ohne)
            lead = set()
            for g in identitaet.gilden & set(regeln):
                zugang_rolle = regeln[g]["zugang_rolle_id"]
                bekannt = g in identitaet.rollen_bekannt
                if zugang_rolle and d.betrieb["gilden"]["an"]:
                    if not bekannt:
                        gilden_treffer.discard(
                            g
                        )  # Discord sagte nichts: weder Treffer noch Austritt
                    elif (g, zugang_rolle) not in identitaet.rollen:
                        gilden_treffer.discard(g)
                        gilden_ohne.add(g)
                if (g, regeln[g]["raidlead_rolle_id"]) in identitaet.rollen:
                    lead.add(g)
            rollen_gilden = [
                nummer[g]
                for g in identitaet.rollen_bekannt
                if g in nummer and regeln[g]["raidlead_rolle_id"]
            ]
            treffer = sorted(nummer[g] for g in gilden_treffer if g in nummer)
            ohne = sorted(nummer[g] for g in gilden_ohne if g in nummer)
            lauf = c.execute(
                "UPDATE anmelde_tickets SET status = 'bestaetigen', ident_discord_id = ?, "
                "ident_name = ?, ident_gilden = ?, ident_ohne = ?, ident_lead = ?, "
                "ident_rollen_gilden = ?, bestaetigung_hash = ? "
                "WHERE ticket_hash = ? AND status = 'offen' AND laeuft_ab > ?",
                (
                    identitaet.discord_id,
                    name,
                    json.dumps(treffer),
                    json.dumps(ohne),
                    json.dumps(sorted(nummer[g] for g in lead if g in nummer)),
                    json.dumps(sorted(rollen_gilden)),
                    hash_von(schluessel),
                    ticket["ticket_hash"],
                    zeit_text(d.uhr.jetzt()),
                ),
            )
            if lauf.rowcount != 1:
                return None
            zeile = c.execute(
                "SELECT pruefcode FROM anmelde_tickets WHERE ticket_hash = ?",
                (ticket["ticket_hash"],),
            ).fetchone()
        return {"pruefcode": zeile["pruefcode"], "bestaetigung": schluessel, "name": name}

    def bestaetigen(
        self, schluessel: str
    ) -> tuple[str, int | None, list[gilden.Aenderung], gilden.Abgleich] | None:
        """Schliesst nach der Bestaetigung ab; None, wenn der Schluessel nicht passt. Folgen der
        Austritte und die Glocke kommen nach dem Speichern beim Aufrufer.
        """
        d = self._d
        pruefsumme = hash_von(schluessel)
        with d.db.verbinden() as c:
            zeile = c.execute(
                "SELECT * FROM anmelde_tickets WHERE bestaetigung_hash = ? "
                "AND status = 'bestaetigen' AND laeuft_ab > ?",
                (pruefsumme, zeit_text(d.uhr.jetzt())),
            ).fetchone()
        if zeile is None or not hmac.compare_digest(
            zeile["bestaetigung_hash"].encode(), pruefsumme.encode()
        ):
            return None
        return self._abschliessen(
            zeile["ticket_hash"],
            zeile["ident_discord_id"],
            zeile["ident_name"],
            json.loads(zeile["ident_gilden"]),
            json.loads(zeile["ident_ohne"]),
            json.loads(zeile["ident_lead"]),
            json.loads(zeile["ident_rollen_gilden"]),
            zeile["ohne_gilde"] == 1,
        )

    def _abschliessen(
        self,
        ticket_hash: str,
        discord_id: str,
        name: str,
        treffer: list[int],
        ohne: list[int],
        lead: list[int],
        rollen_gilden: list[int],
        app_kann: bool = False,
    ) -> tuple[str, int | None, list[gilden.Aenderung], gilden.Abgleich]:
        """Schliesst ein Ticket ab. Wer in keiner aktiven Gilde ist, wird abgelehnt (ausser Nutzung
        ohne Gilde ist erlaubt). Die Sperre haengt an der Discord-ID, ein neues Spielkonto hilft
        nicht.
        """
        d = self._d
        jetzt = zeit_text(d.uhr.jetzt())
        name = name_bereinigen(name, d.betrieb["name_max"])
        with d.db.verbinden() as c:
            zeile = c.execute(
                "SELECT * FROM mitglieder WHERE discord_id = ?", (discord_id,)
            ).fetchone()
            aenderungen = []
            if zeile is not None:
                aenderungen = gilden.austritte(d, c, zeile["id"], ohne)
                ohne_gilde.angebote_abgleichen(d, c, zeile["id"], [], ohne)
            grund = ohne_gilde.ohne_treffer(c, zeile, app_kann) if not treffer else None
            if grund is not None:
                c.execute(
                    "UPDATE anmelde_tickets SET status = 'abgelehnt', grund = ? "
                    "WHERE ticket_hash = ?",
                    (grund, ticket_hash),
                )
                return "abgelehnt", None, aenderungen, gilden.Abgleich()
            if zeile is None:
                lauf = c.execute(
                    "INSERT INTO mitglieder (discord_id, name, erstellt, letzte_anmeldung) "
                    "VALUES (?, ?, ?, ?)",
                    (discord_id, name, jetzt, jetzt),
                )
                mitglied_id = lauf.lastrowid
            else:
                mitglied_id = zeile["id"]
                c.execute(
                    "UPDATE mitglieder SET name = ?, letzte_anmeldung = ? WHERE id = ?",
                    (name, jetzt, mitglied_id),
                )
            if discord_id in d.konfig.admin_discord_ids:
                # Betreiber sperrt niemand aus (wie vor Schema 12 der Admin aus der .env).
                c.execute(
                    "UPDATE mitglieder SET status = 'aktiv', gesperrt_bis = NULL WHERE id = ?",
                    (mitglied_id,),
                )
            mitglied_treffer, angebote = ohne_gilde.aufteilen(
                d, c, mitglied_id, discord_id, treffer
            )
            abgleich = gilden.anmeldung_abgleichen(
                d, c, mitglied_id, discord_id, mitglied_treffer, lead, rollen_gilden
            )
            ohne_gilde.angebote_abgleichen(d, c, mitglied_id, angebote, [])
            zeile = c.execute("SELECT * FROM mitglieder WHERE id = ?", (mitglied_id,)).fetchone()
            if geltender_status(zeile, jetzt) == "gesperrt":
                c.execute(
                    "UPDATE anmelde_tickets SET status = 'abgelehnt', grund = 'gesperrt', "
                    "mitglied_id = ? WHERE ticket_hash = ?",
                    (mitglied_id, ticket_hash),
                )
                return "abgelehnt", mitglied_id, aenderungen, abgleich
            if not treffer:
                ohne_gilde.zulassen(d, c, mitglied_id)  # erlaubt laut `ohne_treffer`
            c.execute(
                "UPDATE anmelde_tickets SET status = 'ok', mitglied_id = ? WHERE ticket_hash = ?",
                (mitglied_id, ticket_hash),
            )
        return "ok", mitglied_id, aenderungen, abgleich

    def abfragen(self, geheimnis: str) -> dict:
        """Antwort auf `auth/poll`: wartet, ok (Token genau einmal), abgelehnt oder abgelaufen."""
        d = self._d
        jetzt = zeit_text(d.uhr.jetzt())
        with d.db.verbinden() as c:
            ticket = c.execute(
                "SELECT * FROM anmelde_tickets WHERE ticket_hash = ?", (hash_von(geheimnis),)
            ).fetchone()
            if ticket is None or ticket["laeuft_ab"] <= jetzt:
                if ticket is not None:
                    c.execute(
                        "DELETE FROM anmelde_tickets WHERE ticket_hash = ?",
                        (ticket["ticket_hash"],),
                    )
                return {"status": "abgelaufen"}
            if ticket["status"] in ("offen", "bestaetigen"):
                return {"status": "wartet"}
            c.execute("DELETE FROM anmelde_tickets WHERE ticket_hash = ?", (ticket["ticket_hash"],))
            if ticket["status"] == "abgelehnt":
                antwort = {"status": "abgelehnt", "grund": ticket["grund"]}
                # Eine Kontosperre beendet alle Sitzungen, `/v1/hello` sieht die Person also nie
                # mehr: Grund und Ende erfaehrt sie hier, beim naechsten Anmeldeversuch.
                if ticket["grund"] == "gesperrt" and ticket["mitglied_id"] is not None:
                    antwort["sperre"] = konto_sperre(c, ticket["mitglied_id"])
                return antwort
            mitglied = c.execute(
                "SELECT * FROM mitglieder WHERE id = ?", (ticket["mitglied_id"],)
            ).fetchone()
            rolle = gilden.rolle_konto(d, c, mitglied_aus(d, mitglied, jetzt))
            token = secrets.token_urlsafe(32)
            ende = d.uhr.jetzt() + timedelta(days=d.betrieb["sitzung_tage"])
            c.execute(
                "INSERT INTO sitzungen (token_hash, mitglied_id, geraet, erstellt, laeuft_ab) "
                "VALUES (?, ?, ?, ?, ?)",
                (hash_von(token), mitglied["id"], ticket["geraet"], jetzt, zeit_text(ende)),
            )
        return {
            "status": "ok",
            "token": token,
            "mitglied": {
                "id": mitglied["id"],
                "name": mitglied["name"],
                "rolle": rolle,
            },
        }

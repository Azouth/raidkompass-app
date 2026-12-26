"""Auskunft (Art. 15 DSGVO) und Export (Art. 20): alles, was der Server ueber ein Mitglied hat.
Geheimnisse der Anmeldung fehlen, Nummern anderer Mitglieder werden leer; aus fremden Gilden
steht nichts darin.
"""

from __future__ import annotations

from coach_server.dienste import Dienste
from coach_server.uhr import zeit_text

# Spalten, die nie hinausgehen: damit liesse sich eine Sitzung oder Anmeldung uebernehmen.
GEHEIM = {
    "sitzungen": {"token_hash"},
    "anmelde_tickets": {
        "ticket_hash",
        "code_hash",
        "state_hash",
        "pkce_verifier",
        "pruefcode",
        "bestaetigung_hash",
    },
    "gilden_antraege": {"link_hash"},
    "gilden_vorgaenge": {"state_hash", "pkce_verifier", "schritt_hash", "schluessel"},
}
# Je Tabelle mit Mitgliedsbezug: Abfrage und Spalten mit Mitgliedsnummern. Ein Test wird rot, wenn
# eine Tabelle oder Spalte mit Mitgliedsbezug hier fehlt.
ABFRAGEN = {
    "abende": ("SELECT * FROM abende WHERE lead_id = ? ORDER BY id", ("lead_id",)),
    # Die Plaene gehoeren zum laufenden Abend des Leads, zeigen aber nur ueber `abende` auf ihn.
    "abend_plaene": (
        "SELECT p.* FROM abend_plaene p JOIN abende a ON a.id = p.abend_id WHERE a.lead_id = ? "
        "ORDER BY p.abend_id, p.slug, p.modus",
        (),
    ),
    "anmelde_tickets": ("SELECT * FROM anmelde_tickets WHERE mitglied_id = ?", ("mitglied_id",)),
    "bot_nachrichten": ("SELECT * FROM bot_nachrichten WHERE mitglied_id = ?", ("mitglied_id",)),
    "entscheidungen": ("SELECT * FROM entscheidungen WHERE mitglied_id = ?", ("mitglied_id",)),
    "wahl_verlauf": (
        "SELECT * FROM wahl_verlauf WHERE mitglied_id = ? ORDER BY id",
        ("mitglied_id",),
    ),
    "ereignisse": ("SELECT * FROM ereignisse WHERE mitglied_id = ? ORDER BY id", ("mitglied_id",)),
    "guide_eigen": ("SELECT * FROM guide_eigen WHERE autor_id = ?", ("autor_id",)),
    "gilden_angebote": (
        "SELECT * FROM gilden_angebote WHERE mitglied_id = ? ORDER BY gilde_id",
        ("mitglied_id",),
    ),
    "mitgliedschaften": (
        "SELECT * FROM mitgliedschaften WHERE mitglied_id = ? ORDER BY gilde_id",
        ("mitglied_id",),
    ),
    # Ohne Fremdschluessel, ueber die Discord-ID (das Archiv ueberdauert das Konto).
    "nachweise": (
        "SELECT * FROM nachweise WHERE discord_id = "
        "(SELECT discord_id FROM mitglieder WHERE id = ?) ORDER BY id",
        (),
    ),
    # Eigenes Lesen und das Lesen der eigenen Fragen; fremde Leser bleiben ohne Nummer.
    "ticket_lesungen": (
        "SELECT * FROM ticket_lesungen WHERE leser_id = ?1 OR ticket_id IN "
        "(SELECT id FROM tickets WHERE mitglied_id = ?1) ORDER BY ticket_id, zeit",
        ("leser_id",),
    ),
    # Gilde anmelden: eigene Antraege, eigene Zustimmungen als Discord-Admin und Benennungen als
    # Verwalter; die Discord-ID der jeweils anderen Person bleibt leer.
    "gilden_antraege": (
        "SELECT * FROM gilden_antraege WHERE discord_id = "
        "(SELECT discord_id FROM mitglieder WHERE id = ?) ORDER BY id",
        (),
    ),
    "gilden_zustimmungen": (
        "SELECT z.gilde_id, CASE WHEN z.discord_id = m.discord_id THEN z.discord_id END "
        "AS discord_id, z.name, z.zeit, z.version, z.sprache, z.nachweis, z.versichert, z.eu, "
        "CASE WHEN z.verwalter_discord_id = m.discord_id THEN z.verwalter_discord_id END "
        "AS verwalter_discord_id, z.verwalter_name, z.verwalter_seit "
        "FROM gilden_zustimmungen z JOIN mitglieder m ON m.id = ? "
        "WHERE z.discord_id = m.discord_id OR z.verwalter_discord_id = m.discord_id "
        "ORDER BY z.gilde_id",
        (),
    ),
    # Laufende Discord-Anmeldung auf den Gilden-Seiten (hoechstens `vorgang_min` Minuten).
    "gilden_vorgaenge": (
        "SELECT * FROM gilden_vorgaenge WHERE ident_discord_id = "
        "(SELECT discord_id FROM mitglieder WHERE id = ?) ORDER BY laeuft_ab",
        (),
    ),
    "gilden_spur": (
        "SELECT * FROM gilden_spur WHERE betreiber_id = ? ORDER BY id",
        ("betreiber_id",),
    ),
    # Eigene Rechte-Pausen (wer sie gesetzt hat, bleibt leer, ausser man selbst) und die eigene
    # Glocke; Pausen, die man fuer andere gesetzt hat, gehoeren denen.
    "rechte_pausen": (
        "SELECT * FROM rechte_pausen WHERE mitglied_id = ? ORDER BY gilde_id, recht",
        ("mitglied_id", "von_id"),
    ),
    "glocke": ("SELECT * FROM glocke WHERE mitglied_id = ? ORDER BY id", ("mitglied_id",)),
    "hilfesitzungen": (
        "SELECT * FROM hilfesitzungen WHERE mitglied_id = ?1 OR admin_id = ?1 ORDER BY id",
        ("mitglied_id", "admin_id"),
    ),
    "sitzungen": ("SELECT * FROM sitzungen WHERE mitglied_id = ?", ("mitglied_id",)),
    # Eigene Bestaetigungen, entfernte Eintraege im eigenen Abend, eigene Meldungen und Meldungen
    # ueber eigene Notizen. Wer gemeldet hat und was er dazu schrieb, bleibt beim Lead leer.
    "plan_bestaetigungen": (
        "SELECT * FROM plan_bestaetigungen WHERE mitglied_id = ? ORDER BY id",
        ("mitglied_id",),
    ),
    "plan_entfernt": (
        "SELECT e.* FROM plan_entfernt e JOIN abende a ON a.id = e.abend_id WHERE a.lead_id = ? "
        "ORDER BY e.zeit",
        (),
    ),
    "plan_meldungen": (
        "SELECT id, gilde_id, abend_id, ticket_id, lead_id, slug, modus, art, eintrag_id, ort, "
        "kopie, grund, "
        "CASE WHEN melder_id = ?1 THEN text ELSE '' END AS text, melder_id, zeit, status, "
        "entschieden_von, entschieden_um, begruendung FROM plan_meldungen "
        "WHERE melder_id = ?1 OR lead_id = ?1 ORDER BY id",
        ("melder_id", "lead_id"),
    ),
    # Raid-Anmeldung (Schema 18): eigene Anmeldungen ueber die Discord-ID (auch die aus dem
    # Discord ohne App), selbst angelegte Termine und die eigenen Eintraege der Pruefspur.
    "termin_anmeldungen": (
        "SELECT * FROM termin_anmeldungen WHERE discord_id = "
        "(SELECT discord_id FROM mitglieder WHERE id = ?) ORDER BY id",
        ("mitglied_id",),
    ),
    "termine": ("SELECT * FROM termine WHERE ersteller_id = ? ORDER BY id", ("ersteller_id",)),
    "termin_spur": ("SELECT * FROM termin_spur WHERE von_id = ? ORDER BY id", ("von_id",)),
    "tickets": ("SELECT * FROM tickets WHERE mitglied_id = ? ORDER BY id", ("mitglied_id",)),
    # Eigene Nachrichten und die Antworten des Teams in den eigenen Tickets.
    "ticket_nachrichten": (
        "SELECT * FROM ticket_nachrichten WHERE autor_id = ?1 OR ticket_id IN "
        "(SELECT id FROM tickets WHERE mitglied_id = ?1) ORDER BY id",
        ("autor_id",),
    ),
}


def _bereinigt(tabelle: str, zeile: dict, spalten: tuple[str, ...], mitglied_id: int) -> dict:
    """Ohne Geheimnisse; Nummern anderer Mitglieder werden leer."""
    for spalte in GEHEIM.get(tabelle, ()):
        zeile.pop(spalte, None)
    for spalte in spalten:
        if zeile.get(spalte) != mitglied_id:
            zeile[spalte] = None
    return zeile


async def erstellen(d: Dienste, mitglied_id: int) -> dict | None:
    """Der Export als JSON-faehiges Dict; None, wenn es das Mitglied nicht gibt."""
    await d.ereignisse.schreiben()  # auch was noch im Puffer liegt, gehoert dazu
    with d.db.verbinden() as c:
        mitglied = c.execute("SELECT * FROM mitglieder WHERE id = ?", (mitglied_id,)).fetchone()
        if mitglied is None:
            return None
        tabellen = {
            tabelle: [
                _bereinigt(tabelle, dict(z), spalten, mitglied_id)
                for z in c.execute(abfrage, (mitglied_id,))
            ]
            for tabelle, (abfrage, spalten) in ABFRAGEN.items()
        }
    return {
        "format": 1,
        "stand": zeit_text(d.uhr.jetzt()),
        "mitglied": dict(mitglied),
        "tabellen": tabellen,
    }

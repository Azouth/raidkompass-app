/* Nutzung ohne Gilde: Der Zugangsstand liefert `ohne_gilde`, Angebote aktiver Gilden und `wartet`. Die Startseite
   erklaert fehlende Gruppenfunktionen in einer Karte, Angebote stehen dort oder einmal je Start als Meldung, nie
   beides. Gildennamen von Discord nur als Text. */

const OhneGilde = (() => {
  const { el, mit, knopf, karte } = Dom;
  const t = (schluessel, werte) => App.t(`ohne_gilde.${schluessel}`, werte);
  // Angebote, die in diesem Start schon als Meldung kamen (sonst fragte jeder Puls erneut).
  const gefragt = new Set();

  const mitglied = () => (Zugang.stand() || {}).mitglied || null;

  /** Arbeitet ohne freie Gilde: Gruppenfunktionen sind aus. */
  function aktiv() {
    const m = mitglied();
    return Boolean(m && m.ohne_gilde);
  }

  /** Antwort auf ein Angebot; danach gilt der neue Zugang (beigetreten: die Gilde schaltet frei). */
  async function antworten(angebot, beitreten, knopfEl) {
    knopfEl.disabled = true;
    const antwort = await App.api("gilde_angebot", angebot.id, beitreten);
    const gruppe = `angebot:${angebot.id}`;
    if (!antwort || antwort.fehler) {
      knopfEl.disabled = false;
      Hilfe.meldung(Darstellung.fehlerText(antwort ? antwort.fehler : "unerwartet"), { gruppe });
      return;
    }
    Hilfe.meldung(t(beitreten ? "beigetreten" : "nein_gemerkt", { name: angebot.name }), { gruppe });
    Zugang.aktualisieren(antwort.zugang);
    App.aktualisieren();
  }

  /** Knoepfe "Beitreten" und "Nicht beitreten" zu einem Angebot ("Nicht beitreten" nur, solange es offen ist). */
  function antwortKnoepfe(angebot) {
    const ja = knopf(t("beitreten"), () => antworten(angebot, true, ja), true);
    if (angebot.status !== "offen") return [ja];
    const nein = knopf(t("nicht_beitreten"), () => antworten(angebot, false, nein));
    return [ja, nein];
  }

  /**
   * Neuer Zugangsstand: Mit Gilde erscheint jedes offene Angebot einmal je Start als Meldung, bis zur Antwort oder
   * zum Schliessen. Ohne Gilde fragt die Karte der Startseite, sonst stuende dieselbe Frage zweimal im Bild.
   */
  function neuerStand(stand) {
    if (!stand || !["ok", "offline"].includes(stand.zugang) || !stand.mitglied || stand.mitglied.ohne_gilde) return;
    for (const angebot of stand.mitglied.angebote || []) {
      if (angebot.status !== "offen" || gefragt.has(angebot.id)) continue;
      gefragt.add(angebot.id);
      Hilfe.meldung(t("angebot", { name: angebot.name }), {
        knoepfe: antwortKnoepfe(angebot), bleibt: true, gruppe: `angebot:${angebot.id}`,
      });
    }
  }

  /**
   * "Meine Gilde anmelden" mit dem Satz, wer zustimmen kann; kennt der Server die Seiten noch nicht, steht nur ein
   * Satz da.
   */
  function anmelden(eigeneKarte = false) {
    const stand = Zugang.stand() || {};
    const klasse = eigeneKarte ? "og-anmelden allein" : "og-anmelden";
    if (!stand.gilde_anmelden) return mit("div", klasse, el("p", "klein", t("anmelden_bald")));
    const rueckmeldung = el("p", "klein og-rueckmeldung");
    rueckmeldung.setAttribute("role", "status");
    const los = knopf(t("anmelden_knopf"), async () => {
      const antwort = await App.api("gilde_anmelden");
      rueckmeldung.textContent = antwort && !antwort.fehler ? t("anmelden_offen") : Darstellung.fehlerText(antwort ? antwort.fehler : "unerwartet");
    });
    return mit("div", klasse, el("p", "", t("anmelden_text")), el("p", "klein", t("anmelden_admin")),
      mit("div", "knoepfe", los), rueckmeldung);
  }

  /** Je Angebot eine Zeile "X nutzt Raidkompass. Beitreten?" mit den Knoepfen. */
  const angebotZeilen = (m) => (m.angebote || []).map((angebot) =>
    mit("div", "og-angebot", el("p", "", t("angebot", { name: angebot.name })), mit("div", "knoepfe", ...antwortKnoepfe(angebot))));

  /**
   * Karte "Gilden" fuer Mein Konto (jeder Angemeldete, auch mit Gilde): Angebote und "Meine Gilde anmelden". Ohne
   * Angebot und ohne Seiten fuer die Gilden-Anmeldung fehlt sie, damit Bestandsnutzer nichts Neues sehen.
   */
  function kontoKarte() {
    const m = mitglied();
    const zeilen = m ? angebotZeilen(m) : [];
    if (!m || (!zeilen.length && !(Zugang.stand() || {}).gilde_anmelden)) return null;
    const k = karte(t("konto_titel"), ...zeilen, anmelden(zeilen.length === 0));
    k.id = "og-konto";
    return k;
  }

  /** Karte der Startseite ohne Gilde: Leitsatz, was mit Gilde dazukommt, Angebote, Freischaltung, Gilde anmelden. */
  function startKarte() {
    const m = mitglied();
    if (!m || !m.ohne_gilde) return null;
    const k = karte(t("titel"), el("p", "og-leitsatz", t("leitsatz")), el("p", "klein", t("gruppe")));
    k.id = "og-start";
    if (m.wartet) k.append(el("p", "og-wartet", t("wartet")));
    k.append(...angebotZeilen(m), anmelden());
    return k;
  }

  /** Karte der Seite Raid-Abend ohne Gilde: was es dort gibt und der Weg zur eigenen Gilde. */
  function abendKarte() {
    const k = karte(t("abend_titel"), el("p", "", t("abend_text")), anmelden());
    k.id = "og-abend";
    return k;
  }

  return { aktiv, neuerStand, startKarte, kontoKarte, abendKarte };
})();

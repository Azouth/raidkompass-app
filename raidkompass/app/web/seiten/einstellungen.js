/* Einstellungen: Hinweis auf den Reiter Addons (arcdps und Log-Ordner sind dorthin umgezogen, Plan Addons
   10), alte Logs, alten Ordner einmal einlesen, Sprache (erst ab zwei angebotenen), Animationen reduzieren, Einfuehrung noch einmal, Tipps zur
   Schadensverbesserung, Lizenzen (zugeklappt), lokale Daten loeschen, Version.
   Jede Aenderung speichert sofort (einstellungen.json) und gilt auch nach einem Neustart. */

(() => {
  const { el, mit, knopf, karte } = Dom;

  /** Kurze Rueckmeldung unter einer Aktion ("Gespeichert."), fuer Bildschirmleser angesagt. */
  function meldung() {
    const m = el("p", "einst-meldung");
    m.setAttribute("aria-live", "polite");
    return m;
  }

  /** arcdps und Log-Ordner stehen im Reiter Addons (ein Ort je Schalter); diese Karte zeigt den Weg dorthin. */
  function addonsKarte() {
    const k = karte(App.t("einstellungen.addons_titel"), el("p", "klein", App.t("einstellungen.addons_text")),
      mit("div", "knoepfe", knopf(App.t("einstellungen.addons_knopf"), () => App.oeffnen("addons"))));
    k.classList.add("einst-addons");
    return k;
  }

  function alteKarte(wert) {
    const rueck = meldung();
    const gruppe = mit("div", "auswahl-gruppe");
    gruppe.setAttribute("role", "radiogroup");
    gruppe.setAttribute("aria-label", App.t("einstellungen.alte_titel"));
    for (const w of ["alle", "90_tage", "keine"]) {
      const eingabe = el("input");
      eingabe.type = "radio";
      eingabe.name = "einst-alte";
      eingabe.id = `einst-alte-${w}`;
      eingabe.checked = w === wert;
      eingabe.addEventListener("change", async () => {
        const antwort = await App.api("einstellung_setzen", "alte_logs", w);
        rueck.textContent = antwort.fehler ? Darstellung.fehlerText(antwort.fehler) : App.t("einstellungen.gespeichert");
      });
      const label = mit("label", "auswahl", eingabe, el("span", "", App.t(`einstellungen.alte_${w}`)));
      label.htmlFor = eingabe.id;
      gruppe.append(label);
    }
    const einRueck = meldung();
    const einlesen = knopf(App.t("einstellungen.einlesen_knopf"), async () => {
      const antwort = await App.api("ordner_einlesen");
      if (antwort.fehler) einRueck.textContent = Darstellung.fehlerText(antwort.fehler);
      else if (antwort.ok) einRueck.textContent = App.t(Darstellung.jeZahl("einstellungen.eingelesen", antwort.neu), { neu: App.zahl(antwort.neu), bekannt: App.zahl(antwort.bekannt) });
    });
    return karte(App.t("einstellungen.alte_titel"), el("p", "klein", App.t("einstellungen.alte_text")), gruppe, rueck,
      mit("div", "einst-abschnitt", el("div", "einst-unter", App.t("einstellungen.einlesen_titel")),
        el("p", "klein", App.t("einstellungen.einlesen_text")), mit("div", "knoepfe", einlesen), einRueck));
  }

  function darstellungKarte(d) {
    const haken = el("input");
    haken.type = "checkbox";
    haken.id = "einst-animationen";
    haken.checked = d.animationen_reduzieren;
    const rueck = meldung();
    haken.addEventListener("change", async () => {
      await App.api("einstellung_setzen", "animationen_reduzieren", haken.checked);
      document.body.classList.toggle("ruhig", haken.checked); // gilt sofort, nicht erst nach Neustart
      rueck.textContent = App.t("einstellungen.gespeichert");
    });
    const label = mit("label", "zugang-haken", haken, el("span", "", App.t("einstellungen.animationen")));
    label.htmlFor = haken.id;
    // Auswahl kommt aus kern (App.aussehenWahl) und wirkt sofort; gemerkt wird hier.
    const aussehenRueck = meldung();
    const aussehen = App.aussehenWahl(async (wahl) => {
      const antwort = await App.api("einstellung_setzen", "aussehen", wahl);
      aussehenRueck.textContent = antwort.fehler ? Darstellung.fehlerText(antwort.fehler) : App.t("einstellungen.gespeichert");
    });
    const aussehenTeil = mit("div", "einst-aussehen", el("div", "einst-unter", App.t("einstellungen.aussehen")),
      el("p", "klein", App.t("einstellungen.aussehen_text")), aussehen, aussehenRueck);
    const assistent = knopf(App.t("einstellungen.assistent_knopf"), () => Assistent.starten(Zugang.stand()));
    return [
      karte(App.t("einstellungen.darstellung_titel"), aussehenTeil,
        mit("div", "einst-abschnitt", label, el("p", "klein", App.t("einstellungen.animationen_text")), rueck)),
      karte(App.t("einstellungen.assistent_titel"), el("p", "klein", App.t("einstellungen.assistent_text")), mit("div", "knoepfe", assistent)),
    ];
  }

  function lizenzKarte(l) {
    if (l.fehler) return karte(App.t("einstellungen.lizenzen_titel"), el("p", "klein", Darstellung.fehlerText(l.fehler)));
    /** Tabelle Name, Wofuer, Lizenz; `erste` ist die Ueberschrift der ersten Spalte. */
    const tabelle = (erste, liste) => {
      const kopf = mit("tr", "", ...[erste, "lizenz_zweck", "lizenz_lizenz"].map((k) => el("th", "", App.t(`einstellungen.${k}`))));
      const zeilen = liste.map((p) => mit("tr", "", el("td", "", p.name), el("td", "", p.zweck), el("td", "", p.lizenz)));
      return mit("div", "quer", mit("table", "tabelle dicht", mit("thead", "", kopf), mit("tbody", "", ...zeilen)));
    };
    const text = el("pre", "einst-lizenztext", l.ei_text || App.t("einstellungen.ei_text_fehlt"));
    text.hidden = true;
    const zeigen = knopf(App.t("einstellungen.ei_text_knopf"), () => { text.hidden = !text.hidden; });
    zeigen.setAttribute("aria-expanded", "false");
    zeigen.addEventListener("click", () => zeigen.setAttribute("aria-expanded", String(!text.hidden)));
    // Zugeklappt, weil die Liste kaum jemand braucht und sie sonst der laengste Block der Seite waere.
    return Mitglied.karteOderZu(App.t("einstellungen.lizenzen_titel"), true, el("p", "klein", App.t("einstellungen.lizenzen_text")),
      tabelle("lizenz_name", l.programme), mit("div", "knoepfe", zeigen), text,
      el("h3", "einst-inhalte-titel", App.t("einstellungen.inhalte_titel")), el("p", "klein", App.t("einstellungen.inhalte_text")),
      tabelle("inhalt_name", l.inhalte));
  }

  function loeschenKarte() {
    const knoepfe = mit("div", "knoepfe");
    const rueck = el("p", "zugang-meldung");
    rueck.hidden = true;
    rueck.setAttribute("role", "alert");
    const normal = () => {
      const los = knopf(App.t("einstellungen.loeschen_knopf"), frage);
      los.classList.add("gefahr");
      knoepfe.replaceChildren(los);
    };
    function frage() {
      const ja = knopf(App.t("einstellungen.loeschen_ja"), async () => {
        ja.disabled = true;
        const antwort = await App.api("lokale_daten_loeschen");
        rueck.hidden = false;
        rueck.textContent = antwort.fehler ? Darstellung.fehlerText(antwort.fehler) : App.t("einstellungen.loeschen_spaeter");
        normal();
      });
      ja.classList.add("gefahr");
      const nein = knopf(App.t("konto.abbrechen"), normal);
      knoepfe.replaceChildren(mit("p", "konto-warnung", App.t("einstellungen.loeschen_frage")), ja, nein);
      nein.focus(); // zweimal Enter soll nicht versehentlich loeschen
    }
    normal();
    const text = el("p", "klein", App.t("einstellungen.loeschen_text"));
    Dom.begriffe(text, Dom.begriffNamen(["zwischenspeicher"])); // Gross/klein egal: "Cache" trifft "cache"
    return karte(App.t("einstellungen.loeschen_titel"), text, knoepfe, rueck);
  }

  /**
   * Sprache: Chips "Wie Windows (...)" und je angebotene Sprache in ihrem eigenen Namen, nur ab zwei angebotenen
   * Sprachen (sonst null). Bei echtem Wechsel laedt die Oberflaeche neu (kein Neustart).
   */
  function spracheKarte(s) {
    const rueck = meldung();
    const gruppe = Sprachwahl.chips(s, rueck, "einstellungen");
    if (!gruppe) return null;
    const k = karte(App.t("einstellungen.sprache_titel"), el("p", "klein", App.t("einstellungen.sprache_text")), gruppe, rueck);
    k.classList.add("einst-sprache");
    return k;
  }

  /** Tipps zur Schadensverbesserung: die Antwort aus der Kampfseite, hier jederzeit aenderbar. */
  function tippsKarte(d) {
    const haken = el("input");
    haken.type = "checkbox";
    haken.id = "einst-tipps";
    haken.checked = d.tipps_schaden === true;
    const rueck = meldung();
    const offen = d.tipps_schaden === null || d.tipps_schaden === undefined;
    const nochNicht = el("p", "klein", offen ? App.t("bewertung.einstellung.noch_nicht") : "");
    haken.addEventListener("change", async () => {
      const antwort = await App.api("tipps_schaden_setzen", haken.checked);
      if (!antwort.fehler) nochNicht.textContent = "";
      rueck.textContent = antwort.fehler ? Darstellung.fehlerText(antwort.fehler) : App.t("einstellungen.gespeichert");
    });
    const label = mit("label", "zugang-haken", haken, el("span", "", App.t("bewertung.einstellung.haken")));
    label.htmlFor = haken.id;
    return karte(App.t("bewertung.einstellung.titel"), label, el("p", "klein", App.t("bewertung.einstellung.text")), nochNicht, rueck);
  }

  App.seite({
    id: "einstellungen",
    titelSchluessel: "nav.einstellungen",
    icon: "einstellungen",
    async laden() {
      const [d, lizenzen, info] = await Promise.all([App.api("einstellungen"), App.api("lizenzen"), App.api("app_info")]);
      return { d, lizenzen, info };
    },
    zeichnen(ziel, seite, { d, lizenzen, info }) {
      ziel.innerHTML = App.titelzeile(App.t("nav.einstellungen"), App.t("einstellungen.unter"));
      if (d.fehler) {
        ziel.append(el("section", "karte fehler", Darstellung.fehlerText(d.fehler)));
        return;
      }
      const version = karte(App.t("einstellungen.version_titel"), el("p", "einst-wert", info.version || "–"),
        el("p", "klein", App.t("einstellungen.ki_hinweis")));
      // Die Freigaben stehen nur unter "Mein Konto" (ein Ort je Schalter); hier der Weg dorthin.
      const datenschutz = karte(App.t("einstellungen.datenschutz_titel"), el("p", "klein", App.t("einstellungen.datenschutz_text")),
        mit("div", "knoepfe", knopf(App.t("einstellungen.datenschutz_knopf"), () => App.oeffnen("konto"))));
      ziel.append(
        mit("div", "spalten", mit("div", "spalte", spracheKarte(d.sprache), addonsKarte(), alteKarte(d.alte_logs)),
          mit("div", "spalte", ...darstellungKarte(d), datenschutz, tippsKarte(d), loeschenKarte(), version)),
        lizenzKarte(lizenzen),
      );
    },
  });
})();

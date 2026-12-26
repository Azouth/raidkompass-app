/* Update-Fenster: neue Version mit Patchnotes, Fortschritt, "Jetzt aktualisieren" und "Spaeter". Freiwillig als
   Fenster ueber der App oder als Karte im Zugang-Overlay (die Suche startet schon vor der Huelle, damit auch wer
   in der Einfuehrung festhaengt das Update bekommt); Pflicht im Zugang-Overlay mit Rueckfall auf die
   Download-Seite. Notizen nur als Text. */

const Update = (() => {
  const { el, mit, knopf } = Dom;
  const BESCHAEFTIGT = ["laedt", "bereit", "startet"];
  let fenster = null; // eigenes Overlay fuer das freiwillige Update
  let status = null; // letzter Zustand aus Python
  let verschoben = null; // Version, fuer die "Spaeter" gewaehlt wurde (bis zum naechsten Start)
  let laeuft = false; // ein Update laeuft gerade (Fenster bleibt offen, kein neues Pruefen)
  // So lange darf das Schliessen nach der Uebergabe an Velopack dauern (app.json, kommt mit app_info).
  let schliessenMaxS = 30;

  const warten = (ms) => new Promise((weiter) => setTimeout(weiter, ms));

  /** "48 Megabyte" (ausgeschrieben, ohne Kuerzel). */
  function groesse(bytes) {
    if (!bytes) return null;
    const mb = bytes / 1048576;
    return App.t("update.megabyte", { zahl: mb.toLocaleString(App.sprache(), { maximumFractionDigits: mb < 10 ? 1 : 0 }) });
  }

  /** Ueberschrift und Liste einer Version (nur Text). */
  function abschnitt(a) {
    return [
      el("p", "update-version", App.t("update.version_titel", { version: a.version })),
      mit("ul", "update-punkte", ...a.punkte.map((p) => el("li", "", p))),
    ];
  }

  /**
   * Patchnotes: die neueste Version offen, aeltere eingeklappt. Geht der Inhalt weiter unten weiter, blendet der
   * Kasten unten aus und darunter steht ein Hinweis, denn der Rand sah sonst wie das Ende aus.
   */
  function notizen(liste) {
    const box = el("div", "update-notizen");
    box.tabIndex = 0; // lange Notizen lassen sich mit der Tastatur rollen
    box.setAttribute("aria-label", App.t("update.neu_titel"));
    const mehr = el("p", "update-mehr", App.t("update.mehr"));
    mehr.hidden = true;
    const [neueste, ...aeltere] = liste || [];
    if (!neueste) box.append(el("p", "zugang-text klein", App.t("update.keine_notizen")));
    else box.append(...abschnitt(neueste));
    if (aeltere.length) {
      const klappe = mit("details", "update-aeltere", el("summary", "", App.t("update.aeltere")), ...aeltere.flatMap(abschnitt));
      box.append(klappe);
      klappe.addEventListener("toggle", () => pruefen());
    }
    Dom.begriffe(box, Dom.begriffNamen(["arcdps", "log"])); // eigene Texte aus dem Feed, bleiben Text
    const rahmen = mit("div", "update-notizen-rahmen", box);
    const pruefen = () => {
      const amEnde = box.scrollTop + box.clientHeight >= box.scrollHeight - 4;
      mehr.hidden = amEnde;
      rahmen.classList.toggle("am-ende", amEnde);
    };
    box.addEventListener("scroll", pruefen, { passive: true });
    // Im naechsten Bild: "mehr" ein- oder ausblenden aendert die Hoehe der Box selbst, sonst meldet der Browser
    // "ResizeObserver loop" als Fehler ohne Ort.
    new ResizeObserver(() => requestAnimationFrame(pruefen)).observe(box);
    return mit("div", "update-neu", el("p", "zugang-unter", App.t("update.neu_titel")), rahmen, mehr);
  }

  /**
   * Inhalt der Karte fuer den Zustand verfuegbar. `pflicht`: ohne "Spaeter"; `stand`: Zugang mit download_url fuer
   * den Rueckfall; `zurueck`: "Zurueck" statt "Spaeter".
   */
  function teile(s, pflicht, stand, erneut = null, zurueck = null) {
    const ziel = s.version;
    let einleitung = App.t("update.pflicht_grund");
    if (ziel && pflicht) einleitung = App.t("update.pflicht_text", { version: ziel });
    else if (ziel) einleitung = App.t(s.aktuell ? "update.text" : "update.text_ohne_aktuell", { version: ziel, aktuell: s.aktuell });
    const meldung = el("p", "zugang-warten");
    meldung.setAttribute("aria-live", "polite");
    meldung.hidden = true;
    const spur = el("div", "fortschritt-spur update-spur");
    const fuellung = el("div", "fortschritt-fuellung");
    spur.append(fuellung);
    spur.hidden = true;
    const bitteWarten = el("p", "zugang-text", App.t("update.warte"));
    bitteWarten.hidden = true;
    const knoepfe = el("div", "zugang-knoepfe");
    const los = knopf(App.t("update.knopf"), () => ablauf(), true);
    knoepfe.append(los);
    // Freiwillig: "Spaeter". Pflicht: wer nicht aktualisieren will, kann die App nur beenden (Fund 6).
    if (zurueck) knoepfe.append(knopf(App.t("assistent.zurueck"), zurueck));
    else if (!pflicht) knoepfe.append(knopf(App.t("update.spaeter"), spaeter));
    else knoepfe.append(knopf(App.t("update.beenden"), () => App.api("app_beenden")));
    const mb = groesse(s.groesse);
    const neu = ziel ? notizen(s.notizen) : null;

    async function ablauf() {
      if (!ziel && erneut) {
        erneut(); // die Suche war gescheitert: erst neu suchen, Laden ginge ohne gefundenes Paket nie
        return;
      }
      laeuft = true;
      los.disabled = true;
      knoepfe.querySelectorAll(".knopf").forEach((k) => { k.disabled = true; });
      teil.querySelectorAll(".zugang-rueckfall").forEach((alt) => alt.remove());
      if (neu) neu.hidden = false;
      meldung.hidden = false;
      meldung.textContent = App.t("update.laedt", { prozent: 0 });
      let z = await App.api("update_laden");
      spur.hidden = false;
      bitteWarten.hidden = false;
      while (z.zustand === "laedt") {
        meldung.textContent = App.t("update.laedt", { prozent: z.prozent });
        fuellung.style.width = `${Math.max(2, z.prozent)}%`;
        await warten(400);
        z = await App.api("update_status");
      }
      if (["bereit", "startet"].includes(z.zustand)) {
        fuellung.style.width = "100%";
        meldung.textContent = App.t("update.startet");
        z = await App.api("update_anwenden");
        // Velopack uebernimmt; das Fenster schliesst sich gleich. Bleibt es offen, hat etwas nicht geklappt.
        if (z.zustand === "startet") {
          await warten(schliessenMaxS * 1000);
        }
      }
      fehlgeschlagen(z.ursache);
    }

    /** Fehlerkasten mit Warnzeichen; `ursache` ("platz", "verbindung") macht die Meldung konkret. */
    function fehlgeschlagen(ursache) {
      laeuft = false;
      meldung.hidden = true;
      spur.hidden = true;
      bitteWarten.hidden = true;
      // Die Notizen waren schon zu sehen; im kleinen Fenster braucht der Rueckfall ihren Platz.
      if (neu) neu.hidden = true;
      const rueckfall = el("div", "zugang-rueckfall");
      rueckfall.setAttribute("role", "alert");
      const grund = ursache === "platz" || ursache === "verbindung" ? `update.fehler_${ursache}` : "update.fehlgeschlagen";
      rueckfall.append(mit("p", "zugang-meldung update-fehler", el("span", "warn-zeichen", "!"), el("span", "", App.t(grund))));
      if (pflicht) {
        // Die Adresse steht nicht als Text da: der Knopf oeffnet sie (Fund 8), ohne Adresse kein "null" (Fund 1).
        const adresse = stand && stand.download_url;
        rueckfall.append(el("p", "zugang-text", App.t(adresse ? "update.download" : "update.ohne_adresse")));
        if (adresse && !knoepfe.querySelector(".zugang-download")) {
          const laden = knopf(App.t("update.download_knopf"), () => App.api("update_download"));
          laden.classList.add("zugang-download");
          knoepfe.append(laden);
        }
      }
      knoepfe.before(rueckfall);
      los.textContent = App.t("update.nochmal");
      knoepfe.querySelectorAll(".knopf").forEach((k) => { k.disabled = false; });
    }

    const teil = mit(
      "div",
      "update-inhalt",
      el("p", "zugang-text", einleitung),
      neu,
      mit("div", "update-ruhe",
        el("p", "", App.t("update.daten_bleiben")),
        el("p", "", mb ? App.t("update.neustart_groesse", { groesse: mb }) : App.t("update.neustart"))),
      meldung,
      spur,
      bitteWarten,
      knoepfe,
    );
    if (s.zustand === "fehler") fehlgeschlagen(s.ursache);
    return [teil];
  }

  /* ---------- Freiwilliges Update: eigenes Fenster ---------- */

  /** Gibt es eine neue Version, die man jetzt laden kann (auch nach einem gescheiterten Versuch)? */
  function verfuegbar() {
    return Boolean(status && status.version && ["verfuegbar", "fehler"].includes(status.zustand));
  }

  function zeigen() {
    if (!verfuegbar()) return;
    if (!fenster) {
      fenster = el("div", "zugang-overlay update-overlay");
      fenster.setAttribute("role", "dialog");
      fenster.setAttribute("aria-modal", "true");
      fenster.setAttribute("aria-labelledby", "update-titel");
      document.body.appendChild(fenster);
      // Tastenkuerzel der Huelle (Reiter wechseln) duerfen hinter dem Fenster nicht wirken; Esc heisst "Spaeter".
      document.addEventListener("keydown", (e) => {
        if (!offen()) return;
        // Liegt ein anderer Dialog darueber (Hilfe-Angebot) und hat den Fokus, gehoert die Taste ihm.
        const anderer = e.target.closest && e.target.closest("[role=dialog]");
        if (anderer && !fenster.contains(anderer)) return;
        if (e.key === "Escape" && !laeuft) spaeter();
        e.stopImmediatePropagation();
      }, true);
    }
    const karte = el("div", "zugang-karte update-karte");
    const marke = el("div", "zugang-marke");
    marke.append(Dom.logo(28), el("span", "", App.t("zugang.marke")));
    const h = el("h1", "", App.t("update.titel"));
    h.id = "update-titel";
    karte.append(marke, h, ...teile(status, false, null));
    fenster.replaceChildren(karte);
    fenster.hidden = false;
    const huelle = document.querySelector(".huelle");
    if (huelle) huelle.inert = true;
    // Fokus auf die Karte, nicht auf "Jetzt aktualisieren": das Fenster kann waehrend einer Eingabe
    // aufspringen, ein Enter fuer die App darf dann kein Update starten.
    karte.tabIndex = -1;
    karte.focus({ preventScroll: true });
    kopfKnopf();
  }

  function offen() {
    return fenster !== null && !fenster.hidden;
  }

  function spaeter() {
    verschoben = status && status.version;
    if (fenster) fenster.hidden = true;
    const huelle = document.querySelector(".huelle");
    if (huelle && !Zugang.offen()) huelle.inert = false;
    kopfKnopf();
  }

  /** Knopf "Neue Version" oben rechts, solange ein verschobenes Update wartet. */
  function kopfKnopf() {
    const rechts = document.querySelector(".kopf .rechts");
    if (!rechts) return;
    let k = document.getElementById("kopf-update");
    const sichtbar = verfuegbar() && !offen();
    if (!sichtbar) {
      if (k) k.remove();
      return;
    }
    if (!k) {
      k = knopf(App.t("update.kopf_knopf"), zeigen, true);
      k.id = "kopf-update";
      k.classList.add("kopf-update");
      rechts.prepend(k);
    }
    k.title = App.t("update.kopf_tipp", { version: status.version });
  }

  /**
   * Fragt Python nach einer neuen Version, aber nicht, solange ein Update zu sehen ist: Python wuerde sonst das Ziel
   * unter dem gezeigten Dialog austauschen.
   */
  async function pruefen() {
    if (laeuft || offen() || Zugang.zeigtUpdate()) return;
    const s = await App.api("update_pruefen");
    // Fehler bei der Suche (kein Netz) sind kein Grund fuer ein Fenster; die naechste Suche versucht es erneut.
    if (!s.zustand || s.zustand === "fehler") return;
    status = s;
    if (s.zustand === "verfuegbar" && s.version !== verschoben) bereitZeigen();
    kopfKnopf();
    angebotFuellen();
  }

  /** Zeigt das Fenster, sobald kein Zugang-Overlay (Anmeldung, Einfuehrung) mehr offen ist. */
  function bereitZeigen() {
    if (Zugang.offen()) {
      setTimeout(bereitZeigen, 2000);
      return;
    }
    if (!offen() && status && status.version !== verschoben) zeigen();
  }

  /**
   * Nach dem ersten Zugangsstand (nicht erst mit der Huelle): einmal suchen, dann alle
   * `update_pruefen_min` Minuten (aus app_info).
   */
  function starten(anzeige) {
    schliessenMaxS = anzeige.update_schliessen_max_s || schliessenMaxS;
    pruefen();
    setInterval(pruefen, Math.max(5, anzeige.update_pruefen_min || 60) * 60000);
  }

  /* ---------- Freiwilliges Update im Zugang-Overlay ---------- */

  let angebotPlatz = null; // Hinweis in der zuletzt gezeichneten Zugang-Karte

  /** Platz fuer den Hinweis "Neue Version" oben in einer Zugang-Karte; bleibt leer, solange keine da ist. */
  function angebot() {
    angebotPlatz = el("div", "update-angebot");
    angebotPlatz.setAttribute("role", "status");
    angebotFuellen();
    return angebotPlatz;
  }

  function angebotFuellen() {
    if (!angebotPlatz) return;
    angebotPlatz.hidden = !verfuegbar();
    if (angebotPlatz.hidden) {
      angebotPlatz.replaceChildren();
      return;
    }
    angebotPlatz.replaceChildren(
      el("p", "", App.t("update.angebot_text", { version: status.version })),
      // Zweitrangig: die Hauptaktion der Karte (Weiter, Anmelden) bleibt der eine hervorgehobene Knopf.
      knopf(App.t("update.angebot_knopf"), () => Zugang.updateZeigen()),
    );
  }

  /**
   * Das Update als Karte im Zugang-Overlay. "Zurueck" zaehlt wie "Spaeter": nach der Einfuehrung springt das Fenster
   * dann nicht noch einmal auf, oben rechts bleibt der Knopf "Neue Version".
   */
  function angebotZeigen(zeigenIm, zurueck) {
    if (fenster) fenster.hidden = true; // ein Fenster genuegt
    const ziel = status.version;
    zeigenIm(App.t("update.titel"), teile(status, false, null, null, () => {
      verschoben = ziel;
      kopfKnopf();
      zurueck();
    }));
  }

  /* ---------- Pflicht-Update im Zugang-Overlay ---------- */

  /**
   * Teile fuer das Overlay "Neue Version noetig" (zugang.js zeigt sie mit seiner Karte). Sucht die neue
   * Version selbst; findet es keine, erscheint gleich der Rueckfall.
   */
  function pflichtZeigen(zeigenIm, stand) {
    if (fenster) fenster.hidden = true; // ein Fenster genuegt; der Fortschritt laeuft in Python weiter
    const suche = el("p", "zugang-warten", App.t("update.sucht"));
    suche.setAttribute("aria-live", "polite");
    zeigenIm(App.t("update.pflicht_titel"), [el("p", "zugang-text", App.t("update.pflicht_grund")), suche]);
    (async () => {
      let s = await App.api("update_pruefen");
      if (BESCHAEFTIGT.includes(s.zustand)) s = { ...s, zustand: "verfuegbar" };
      if (s.zustand !== "verfuegbar") s = { ...s, zustand: "fehler", version: s.version || null };
      // Steht die Suchanzeige nicht mehr im Overlay (Datenschutz geoeffnet, anderer Zustand), nicht ueberzeichnen.
      if (suche.isConnected) {
        zeigenIm(App.t("update.pflicht_titel"), teile(s, true, stand, () => pflichtZeigen(zeigenIm, stand)));
      }
    })();
  }

  return { starten, pruefen, pflichtZeigen, angebot, angebotZeigen, offen };
})();

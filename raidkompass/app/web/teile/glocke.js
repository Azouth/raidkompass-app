/* Glocke oben rechts: Zahl ungelesener Eintraege (aus /v1/hello), Klick klappt die Liste auf und markiert alles
   als gelesen. Der Server schickt Art und Werte, den Satz baut die App in ihrer Sprache; Freitexte nur per Dom.el. */

const Glocke = (() => {
  const { el, mit } = Dom;
  let feld = null;

  /**
   * Teile eines Datums ("2026-12-19") oder einer Gilden-Ortszeit ("2026-12-19T20:00"); null bei anderem Format. Keine
   * Zeitzonen-Umrechnung, der Server hat sie schon angewandt.
   */
  function zeitTeile(wert) {
    const m = /^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2}))?$/.exec(String(wert));
    if (!m) return null;
    const [, jjjj, mm, tt, stunde, minute] = m;
    const tag = new Date(Date.UTC(+jjjj, +mm - 1, +tt));
    const wt = (tag.getUTCDay() + 6) % 7; // 0 = Montag wie beim Server
    // Monat wie ueberall in der App: Zahl im Deutschen, Wort im Englischen (App.datum).
    const monat = App.datum(tag, { month: "2-digit", timeZone: "UTC" });
    return { wt: App.t(`glocke.wochentage.${wt}`), tt, mm: monat, jjjj, uhr: stunde ? `${stunde}:${minute}` : "" };
  }

  const zeitText = (muster) => (wert) => {
    const teile = zeitTeile(wert);
    return teile ? App.t(muster, teile) : String(wert);
  };

  // Werte, die vor dem Einsetzen zu Text der App-Sprache werden; alle anderen stehen, wie sie kommen.
  const FORMEN = {
    recht: (w) => App.t(`glocke.recht.${w}`),
    rolle: (w) => App.t(`rolle.${w}`),
    regel: (w) => App.t(`glocke.regel.${w}`), // Begruendung beim Entfernen (DSA Art. 17)
    umfang: (w) => App.t(`glocke.umfang.${w}`),
    dauer: (w) => App.t(`glocke.dauer.${w}`),
    bis: zeitText("glocke.datum"),
    ende: zeitText("glocke.datum"),
    wann: zeitText("glocke.wann"),
  };

  /**
   * Satz eines Eintrags aus Art und Werten. Alte Eintraege ohne Werte zeigen ihren deutschen `text`, bis sie nach
   * `glocke.max_tage` geloescht werden.
   */
  function satz(e) {
    const werte = e.werte;
    if (!werte || typeof werte !== "object" || Array.isArray(werte)) return String(e.text || "");
    const fertig = {};
    for (const [name, wert] of Object.entries(werte)) {
      fertig[name] = Object.hasOwn(FORMEN, name) ? FORMEN[name](wert) : String(wert);
    }
    return App.t(`glocke.text.${werte.satz || e.art}`, fertig);
  }

  /** Ziel eines Eintrags (Seite und Parameter) oder null. */
  function ziel(e) {
    const bezug = e.bezug || {};
    // Antwort, entfernte Nachricht oder Nachricht der Gildenleitung zu einer Frage: die Frage oeffnen.
    if (Number.isInteger(bezug.ticket) && bezug.ticket > 0) return ["ticket", { id: bezug.ticket }];
    if (["anfrage_neu", "anfragen_liegen"].includes(e.art)) return ["gilde", null];
    if (["rolle", "kanal_oeffentlich"].includes(e.art)) return ["gilde", null];
    if (e.art === "bot_zurueck") return ["admin", null]; // nur Betreiber: dort "Gilde fortsetzen"
    if (e.art === "meldungen_liegen") return ["admin_meldungen", null]; // nur Betreiber
    // Raid-Anmeldung: den Termin oeffnen. Liegt er in einer anderen Gilde, zeigt die Seite die Termine der aktiven.
    if (e.art.startsWith("termin_") && Number.isInteger(bezug.termin)) return ["termine", { id: bezug.termin }];
    return null;
  }

  /** Entscheidungen ueber Inhalte und Rechte nennen den Weg zum Widerspruch (DSA Art. 17). */
  const MIT_WIDERSPRUCH = ["notiz_entfernt", "beitrag_entfernt", "recht_pausiert"];

  function eintrag(e, email) {
    const weg = ziel(e);
    const kopf = mit("div", "glocke-kopf",
      el("span", "glocke-art", Mitglied.tOder(`glocke.art.${e.art}`, App.t("glocke.art.sonst"))),
      e.gilde ? el("span", "klein grau", e.gilde) : null,
      el("span", "klein grau glocke-zeit", Mitglied.zeitText(e.zeit)));
    const inhalt = [kopf, el("p", "glocke-text", satz(e))];
    if (MIT_WIDERSPRUCH.includes(e.art)) inhalt.push(el("p", "klein grau", App.t("zugang.widerspruch", { email })));
    if (!weg) return mit("li", e.gelesen ? "glocke-eintrag" : "glocke-eintrag neu", ...inhalt);
    const k = mit("button", "glocke-ziel", ...inhalt);
    k.type = "button";
    k.addEventListener("click", () => {
      schliessen();
      App.oeffnen(weg[0], weg[1] || undefined);
    });
    return mit("li", e.gelesen ? "glocke-eintrag" : "glocke-eintrag neu", k);
  }

  function schliessen() {
    if (!feld) return;
    feld.remove();
    feld = null;
    document.getElementById("glocke-knopf")?.setAttribute("aria-expanded", "false");
  }

  async function oeffnen(knopf) {
    if (feld) return schliessen();
    feld = mit("div", "glocke-feld", el("div", "karte-titel", App.t("glocke.titel")), el("p", "klein grau", App.t("glocke.laedt")));
    feld.id = "glocke-feld";
    feld.setAttribute("role", "dialog");
    feld.setAttribute("aria-label", App.t("glocke.titel"));
    knopf.setAttribute("aria-expanded", "true");
    knopf.parentElement.append(feld);
    const offen = feld;
    const [antwort, angaben] = await Promise.all([App.api("glocke"), App.api("datenschutz")]);
    if (feld !== offen) return;
    const email = angaben.email || "–";
    const liste = antwort.fehler ? [] : antwort.eintraege || [];
    const teile = [el("div", "karte-titel", App.t("glocke.titel"))];
    if (antwort.fehler) teile.push(el("p", "zugang-meldung", Darstellung.fehlerText(antwort.fehler)));
    else if (!liste.length) teile.push(el("p", "klein grau", App.t("glocke.leer")));
    else teile.push(mit("ul", "glocke-liste", ...liste.map((e) => eintrag(e, email))));
    feld.replaceChildren(...teile);
    feld.dataset.fertig = "1";
    if (liste.some((e) => !e.gelesen)) App.api("glocke_gelesen", liste[0].id);
  }

  /** Die Glocke fuer die Kopfzeile: immer dasselbe Element, damit eine offene Liste einen Neubau uebersteht. */
  let huelle = null;
  function element() {
    if (huelle) return huelle;
    const k = el("button", "glocke-knopf");
    k.type = "button";
    k.id = "glocke-knopf";
    k.setAttribute("aria-haspopup", "dialog");
    k.setAttribute("aria-expanded", "false");
    k.innerHTML = App.icon("glocke"); // festes SVG aus coach.js, kein fremder Text
    k.append(el("span", "glocke-zahl kopf-zahl"));
    k.addEventListener("click", () => oeffnen(k));
    huelle = mit("span", "glocke", k);
    zahl(0);
    return huelle;
  }

  /** Setzt die Zahl der ungelesenen (0: kein Abzeichen). */
  function zahl(n) {
    const k = element().querySelector(".glocke-knopf");
    const name = n ? App.t("glocke.tipp_neu", { n }) : App.t("glocke.tipp");
    k.title = name;
    k.setAttribute("aria-label", name);
    const abzeichen = k.querySelector(".glocke-zahl");
    abzeichen.textContent = n > 99 ? "99+" : String(n);
    abzeichen.hidden = !n;
  }

  document.addEventListener("click", (e) => {
    if (feld && !e.target.closest(".glocke")) schliessen();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && feld) schliessen();
  });

  return { element, zahl, schliessen, satz };
})();

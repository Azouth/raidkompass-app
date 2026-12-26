/* Gruppe schaut mit, Senden und Melden: `leiste()` (Karte des Leads), `sendenFragen(offen)` (Warnung vor dem
   ersten Senden je Abend), `melden(...)` (Dialog "Notiz melden"), `ort(o)`, `karteEinbauen(platz)` (Mitschau-Karte
   im Raid-Abend) und `eigeneMeldungen()`. Alles Fremde nur per textContent. */

const Mitschauen = (() => {
  const { el, mit, pill } = Dom;
  const t = (schluessel, werte) => App.t(`mitschauen.${schluessel}`, werte);
  const istObjekt = (x) => x !== null && typeof x === "object" && !Array.isArray(x);
  const zahl = (x) => (Number.isInteger(x) && x >= 0 ? x : 0);
  const text = (x) => (typeof x === "string" ? x : "");
  const anzeige = { mitschau_ms: 500, hinweis_ms: 4000 };
  const leisten = new Set();

  function knopf(klasse, inhalt, aktion) {
    const k = mit("button", klasse, ...(Array.isArray(inhalt) ? inhalt : [inhalt]));
    k.type = "button";
    if (aktion) k.addEventListener("click", aktion);
    return k;
  }

  /** Uhrzeit "19:02" aus einem UTC-Text des Servers; ohne gueltigen Text "–". */
  function uhrzeit(utc) {
    const d = new Date(typeof utc === "string" && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/.test(utc) ? utc : "");
    return Number.isNaN(d.getTime()) ? "–" : App.datum(d, { hour: "2-digit", minute: "2-digit" });
  }

  /** Datum "24.12." aus einem UTC-Text. */
  function tag(utc) {
    const d = new Date(typeof utc === "string" ? utc : "");
    return Number.isNaN(d.getTime()) ? "" : App.datum(d, { day: "2-digit", month: "2-digit" });
  }

  /** "vor 2 Minuten" aus Sekunden (ausgeschrieben: die Kurzform endet auf einen Punkt, der Satz danach auch). */
  function vorZeit(sekunden) {
    const s = zahl(sekunden);
    const format = new Intl.RelativeTimeFormat(App.sprache(), { style: "long" });
    if (s < 60) return format.format(-Math.max(1, s), "second");
    if (s < 3600) return format.format(-Math.round(s / 60), "minute");
    return format.format(-Math.round(s / 3600), "hour");
  }

  /** "3 neu, 1 geändert" aus Zaehlern {neu, geaendert, entfernt}. */
  function teile(z, gruppe = "offen_teile") {
    return ["neu", "geaendert", "entfernt"].filter((k) => zahl(z[k]) > 0)
      .map((k) => t(`${gruppe}.${k}`, { n: App.zahl(zahl(z[k])) })).join(", ");
  }

  /* ---------------------------------------------------------------- Schalter */

  /** Schalter "Gruppe schaut mit"; `aus`: abgeschaltet (kein eigener Abend). */
  function schalter(an, aus, beiKlick) {
    const wort = el("span", "ms-wort", an ? t("an") : t("aus"));
    const k = knopf("ms-schalter", [el("span", "ms-spur"), el("span", "", t("schalter")), wort], beiKlick);
    k.setAttribute("role", "switch");
    k.setAttribute("aria-checked", String(Boolean(an)));
    k.dataset.fokus = "ms-schalter";
    k.disabled = Boolean(aus);
    return k;
  }

  /* ---------------------------------------------------------------- Leiste des Leads */

  /** Neue Leiste; sie fuellt sich selbst und frischt sich mit jedem Puls auf, solange sie im DOM steht. */
  function leiste() {
    const karte = mit("section", "karte ms-leiste");
    karte.setAttribute("aria-label", t("leiste_name"));
    karte.dataset.ms = "leiste";
    const status = el("p", "ms-meldung-satz");
    status.setAttribute("role", "status");
    const lage = { gezeichnet: "", status, laeuft: false };
    karte.aktualisieren = () => leisteFuellen(karte, lage);
    leisten.add(karte);
    karte.aktualisieren();
    return karte;
  }

  async function leisteFuellen(karte, lage) {
    if (lage.laeuft) return;
    lage.laeuft = true;
    try {
      const [stand, offen] = await Promise.all([App.api("mitschau_stand"), App.api("plan_ungesendet")]);
      if (!istObjekt(stand) || stand.fehler || !istObjekt(offen) || offen.fehler) {
        karte.replaceChildren();
        karte.hidden = true;
        return;
      }
      karte.hidden = false;
      const neu = JSON.stringify([stand.lead, offen]);
      if (neu === lage.gezeichnet && karte.childElementCount) return;
      lage.gezeichnet = neu;
      leisteZeichnen(karte, lage, istObjekt(stand.lead) ? stand.lead : null, offen);
    } finally {
      lage.laeuft = false;
    }
  }

  function leisteZeichnen(karte, lage, lead, offen) {
    const fokus = karte.contains(document.activeElement) ? document.activeElement.dataset.fokus : null;
    const an = Boolean(lead && lead.an);
    const schauen = zahl(lead && lead.folgende);
    const zeile = mit("div", "ms-zeile", schalter(an, !lead, async () => {
      await App.api("mitschau_schalten", !an);
      lage.gezeichnet = "";
      karte.aktualisieren();
    }));
    if (lead && an) {
      zeile.append(pill(schauen === 0 ? t("schauen_0") : schauen === 1 ? t("schauen_1") : t("schauen_n", { n: App.zahl(schauen) })));
    }
    const links = mit("div", "ms-leiste-links", zeile, el("p", "ms-klein", lead ? t("sieht") : t("ohne_abend")));
    const rechts = mit("div", "ms-leiste-rechts");
    const n = zahl(offen.zahl);
    const senden = knopf("knopf akzent", n ? t("senden_n", { n: App.zahl(n) }) : t("senden"), () => sendenKlick(karte, lage, offen, senden));
    senden.dataset.fokus = "ms-senden";
    if (!offen.abend) {
      senden.disabled = true;
      rechts.append(senden, el("p", "ms-klein", t("senden_ohne_abend")));
    } else if (typeof offen.sperre === "string") {
      // Dieselbe Sperre der Gilde, die Python beim Senden prueft.
      senden.disabled = true;
      rechts.append(senden, el("p", "ms-klein", Darstellung.fehlerText(offen.sperre)));
    } else if (istObjekt(offen.pause)) {
      senden.disabled = true;
      // Der Server speichert den Beginn des Folgetags in UTC: Der gewaehlte Tag ist der UTC-Tag eine Millisekunde
      // davor.
      const ende = new Date(typeof offen.pause.bis === "string" ? new Date(offen.pause.bis).getTime() - 1 : NaN);
      const datum = Number.isNaN(ende.getTime()) ? "" : App.datum(ende, { day: "2-digit", month: "2-digit", timeZone: "UTC" });
      const bis = datum ? t("pause_bis", { datum }) : t("pause_offen");
      rechts.append(mit("p", "ms-offen", el("b", "", `${bis} `), el("span", "", t("pause_grund"))), senden, el("p", "ms-klein", t("pause_entwuerfe")));
    } else if (!n) {
      senden.textContent = t("alles_gesendet");
      senden.className = "knopf";
      senden.disabled = true;
      rechts.append(senden, el("p", "ms-klein", t("wer_liest")));
    } else if (!offen.bestaetigt) {
      rechts.append(el("p", "ms-offen", n === 1 ? t("erstes_mal_1") : t("erstes_mal_n", { n: App.zahl(n) })), senden);
    } else {
      rechts.append(mit("p", "ms-offen", el("span", "", t("offen")), el("b", "", teile(offen))), senden, el("p", "ms-klein", t("wer_liest")));
    }
    rechts.append(lage.status);
    karte.replaceChildren(links, rechts);
    if (fokus) karte.querySelector(`[data-fokus="${fokus}"]`)?.focus({ preventScroll: true });
  }

  async function sendenKlick(karte, lage, offen, senden) {
    senden.disabled = true;
    lage.status.textContent = "";
    // Der Entwurf auf dem PC ist, was hinausgeht: Ging das Speichern nicht, geht nichts hinaus.
    if (!(await LeadPlan.sichern())) {
      senden.disabled = false;
      lage.status.textContent = App.t("lead_plan.speichern_fehler");
      return;
    }
    let bestaetigt = false;
    if (!offen.bestaetigt) {
      const aktuell = await App.api("plan_ungesendet");
      bestaetigt = await sendenFragen(istObjekt(aktuell) && !aktuell.fehler ? aktuell : offen);
      if (!bestaetigt) {
        senden.disabled = false;
        return;
      }
    }
    let antwort = await App.api("plan_alle_senden", bestaetigt);
    if (antwort.fehler === "bestaetigung_fehlt" && (await sendenFragen(offen))) antwort = await App.api("plan_alle_senden", true);
    lage.gezeichnet = "";
    lage.status.textContent = antwort.ok ? t("gesendet_ok") : t("senden_fehler");
    await karte.aktualisieren();
    LeadPlan.nachSenden();
  }

  /** Alle sichtbaren Leisten neu fuellen (Puls, nach dem Speichern eines Entwurfs). */
  function geaendert() {
    for (const k of [...leisten]) {
      if (!k.isConnected) leisten.delete(k);
      else k.aktualisieren();
    }
  }

  /* ---------------------------------------------------------------- Warnung vor dem Senden */

  /** Natives <dialog>; `fertig(wert)` schliesst und entfernt es. */
  function dialogAnlegen(name) {
    document.querySelector(`dialog.ms-dialog[data-ms="${name}"]`)?.remove();
    const d = el("dialog", "ms-dialog");
    d.dataset.ms = name;
    return d;
  }

  /** Einmal je Abend vor dem Senden: alle in der Gilde lesen mit. Promise<true> nur mit Haken und Klick. */
  function sendenFragen(offen) {
    return new Promise((fertig) => {
      const d = dialogAnlegen("senden");
      let wert = false;
      const ende = (ja) => {
        wert = ja;
        d.close();
      };
      d.addEventListener("close", () => {
        d.remove();
        fertig(wert);
      });
      const haken = el("input");
      haken.type = "checkbox";
      haken.id = "ms-verstanden";
      const label = mit("label", "ms-haken", haken, el("span", "", t("senden_haken")));
      label.htmlFor = haken.id;
      const ja = knopf("knopf akzent", t("senden"), () => ende(true));
      ja.disabled = true;
      haken.addEventListener("change", () => { ja.disabled = !haken.checked; });
      const bosse = (Array.isArray(offen.bosse) ? offen.bosse : []).filter(istObjekt);
      const titel = el("h2", "", t("senden_titel"));
      titel.id = "ms-senden-titel";
      d.setAttribute("aria-labelledby", titel.id);
      const raus = bosse.length
        ? [el("p", "ms-klein", t("senden_raus")), mit("ul", "", ...bosse.map((b) => el("li", "", `${text(b.name)}: ${teile(b, "raus_teile")}`)))]
        : [];
      d.append(titel, el("p", "", t("senden_satz")), el("p", "", t("senden_kopie")), el("p", "", t("senden_regel")), ...raus,
        label, el("p", "ms-klein", t("senden_einmal")),
        mit("div", "ms-knoepfe", knopf("knopf", t("senden_abbrechen"), () => ende(false)), ja));
      document.body.append(d);
      d.showModal();
      haken.focus();
    });
  }

  /* ---------------------------------------------------------------- Melden */

  /**
   * Dialog "Notiz melden". `senden(grund, text)` ruft die Bruecke. `nurBetreiber`: Verfasser ist Gildenleitung, nur
   * der Betreiber sieht die Meldung. Bei `fassung_neu` oder `wechsel` bleibt "Melden" gesperrt.
   */
  function melden({ zitat, lead, nurBetreiber, senden, art = "notiz" }) {
    const d = dialogAnlegen("melden");
    d.addEventListener("close", () => d.remove());
    const was = t(`melden_was.${["frage", "antwort", "zeichnung", "marker"].includes(art) ? art : "notiz"}`);
    const titel = el("h2", "", t("melden_titel", { was }));
    titel.id = "ms-melden-titel";
    d.setAttribute("aria-labelledby", titel.id);
    const gruppe = mit("fieldset", "ms-wahl", mit("legend", "ms-klein", t("melden_grund")),
      ...["name", "beleidigend", "anderes"].map((grund, i) => {
        const r = el("input");
        Object.assign(r, { type: "radio", name: "ms-grund", value: grund, checked: i === 0 });
        return mit("label", "", r, el("span", "", t(`gruende.${grund}`)));
      }));
    const frei = el("textarea");
    frei.maxLength = 200;
    frei.placeholder = t("melden_frei");
    frei.setAttribute("aria-label", t("melden_frei"));
    const rueck = el("p", "ms-klein");
    rueck.setAttribute("role", "status");
    const name = text(lead) || "?";
    const abbrechen = knopf("knopf", t("senden_abbrechen"), () => d.close());
    const los = knopf("knopf akzent", t("melden_knopf"), async () => {
      los.disabled = true;
      const grund = d.querySelector('input[name="ms-grund"]:checked')?.value || "anderes";
      const antwort = await senden(grund, frei.value);
      if (antwort && antwort.ok) {
        const zu = knopf("knopf akzent", t("schliessen"), () => d.close());
        d.replaceChildren(el("h2", "", t("melden_titel", { was })), el("p", "", t("melden_ok")), mit("div", "ms-knoepfe", zu));
        zu.focus();
        return;
      }
      los.disabled = ["fassung_neu", "wechsel"].includes(antwort && antwort.fehler);
      if (los.disabled) {
        // Ein gesperrter Knopf gleicht auf der Dialogflaeche "Abbrechen" und laedt zum Klicken ein. Darum
        // verschwindet "Melden", und der Ausweg "Schliessen" wird die Hauptaktion.
        los.hidden = true;
        abbrechen.className = "knopf akzent";
        abbrechen.textContent = t("schliessen");
        abbrechen.focus();
      }
      const eigener = antwort && App.t(`mitschauen.melden_fehler.${antwort.fehler}`, { was });
      rueck.className = "ms-klein ms-fehler";
      rueck.textContent = eigener && !eigener.startsWith("mitschauen.") ? eigener : Darstellung.fehlerText(antwort && antwort.fehler);
    });
    d.append(titel, mit("p", "ms-zitat", el("span", "", App.t("meldungen.zitat", { text: text(zitat) }))), gruppe, frei,
      el("p", "ms-klein", nurBetreiber ? t("melden_wer_betreiber", { lead: name }) : t("melden_wer", { lead: name })),
      rueck, mit("div", "ms-knoepfe", abbrechen, los));
    document.body.append(d);
    d.showModal();
    d.querySelector('input[name="ms-grund"]').focus();
  }

  let meldungZahl = 0; // Zaehler der Pushes `meldung` (neue Meldung), aus dem Puls

  /**
   * Haken fuer coach.js mit jedem Puls: laedt bei neuer Meldung die Seite Meldungen neu (sofern kein Formular offen
   * ist), frischt Leisten auf und meldet "kein Guide offen".
   */
  function puls(anstoesse) {
    const meldungen = istObjekt(anstoesse) ? zahl(anstoesse.meldung) : 0;
    if (meldungen !== meldungZahl) {
      meldungZahl = meldungen;
      if (App.aktiveSeite()?.id === "admin_meldungen" && !document.querySelector(".ms-m-form")) App.aktualisieren();
    }
    if (App.aktiveSeite()?.id !== "guides") ort({ offen: false });
    if (!document.hidden) geaendert();
  }

  /* ---------------------------------------------------------------- Ort der Guide-Seite */

  let ortGemeldet = "";

  /**
   * Boss, Modus und Schritt der Guide-Seite (oder {offen: false}); nur Aenderungen gehen an die Bruecke. Ein Guide im
   * Spiegel der Hilfesitzung ist die Ansicht eines anderen und geht nie als eigener Ort an die Gruppe.
   */
  function ort(o) {
    if (o.offen && App.aktiveSeite()?.id === "hilfe_spiegel") return;
    const neu = JSON.stringify(o);
    if (neu === ortGemeldet) return;
    ortGemeldet = neu;
    App.api("mitschau_ort", o);
  }

  /* ---------------------------------------------------------------- Mitschau-Karte (Reiter Raid-Abend) */

  const karte = {
    element: null, guide: null, ansicht: null, kopf: null, timer: null, nummer: null, abend: null,
    selbst: false, hinweis: "", hinweisBis: 0, stand: null, zu: null, laedt: false,
  };

  function karteAnlegen() {
    const element = mit("section", "ms-karte");
    element.dataset.ms = "karte";
    karte.kopf = mit("div", "");
    karte.guide = mit("div", "ms-guide");
    element.append(karte.kopf, karte.guide);
    karte.element = element;
  }

  /** Haken fuer seiten/abend.js: Platz `data-platz="mitschauen"` fuellen (im Spiegel einer Hilfesitzung nichts). */
  function karteEinbauen(platz) {
    if (!platz) return;
    if (platz.closest(".spiegel-flaeche")) {
      platz.replaceChildren();
      return;
    }
    if (!karte.element) karteAnlegen();
    platz.replaceChildren(karte.element);
    if (!karte.timer) karte.timer = setInterval(karteTakt, anzeige.mitschau_ms);
    karteTakt();
  }

  async function karteTakt() {
    if (!karte.element || !karte.element.isConnected) {
      clearInterval(karte.timer);
      karte.timer = null;
      return;
    }
    if (karte.laedt || document.hidden) return;
    karte.laedt = true;
    try {
      const stand = await App.api("mitschau_stand");
      const folgen = istObjekt(stand) && istObjekt(stand.folgen) ? stand.folgen : null;
      karte.element.hidden = !folgen;
      if (!folgen) {
        karte.abend = null;
        return;
      }
      if (folgen.abend_id !== karte.abend) {
        Object.assign(karte, { abend: folgen.abend_id, nummer: null, selbst: false, hinweis: "", zu: Boolean(folgen.zu), ansicht: null });
        karte.guide.replaceChildren();
      }
      karte.stand = { folgen, verbunden: stand.verbunden === true };
      await folgenSync(folgen);
      karteZeichnen();
    } finally {
      karte.laedt = false;
    }
  }

  /** Springt mit, wenn der Lead etwas Neues zeigt (neue `nummer`); dazwischen darf das Mitglied selbst klicken. */
  async function folgenSync(folgen) {
    const g = istObjekt(folgen.gezeigt) ? folgen.gezeigt : null;
    if (!g) {
      karte.nummer = null;
      if (karte.ansicht) {
        karte.ansicht = null;
        karte.guide.replaceChildren();
      }
      return;
    }
    if (g.nummer === karte.nummer) return;
    const z = karte.ansicht ? karte.ansicht.zustand : null;
    const vorher = z ? { slug: z.slug, schritt: z.schritt, eintrag: z.eintrag } : null;
    karte.nummer = g.nummer;
    if (g.aus || !g.offen) {
      // Der letzte Guide bleibt stehen; wer die Seite erst danach oeffnet, sieht ihn auch.
      if (!karte.ansicht && g.slug) await zuLead(g);
      return;
    }
    await zuLead(g);
    const lead = text(folgen.lead_name) || "?";
    const lage = istObjekt(g.schritt_lage) ? g.schritt_lage : {};
    const name = text(g.eintrag_name);
    if (vorher && vorher.slug !== g.slug) hinweisSetzen(t("hinweis_boss", { lead, boss: text(g.boss) }));
    else if (vorher && name && vorher.eintrag !== g.eintrag) hinweisSetzen(t("mechanik.hinweis", { lead, eintrag: name }));
    else if (vorher && vorher.schritt !== g.schritt && lage.nr) hinweisSetzen(t("hinweis_schritt", { lead, nr: App.zahl(lage.nr), titel: text(lage.titel) }));
  }

  function hinweisSetzen(satz) {
    karte.hinweis = satz;
    karte.hinweisBis = Date.now() + anzeige.hinweis_ms;
  }

  /** Mechanik des Leads ({eintrag, variante, szenenschritt}), wenn der eigene Guide sie kennt; sonst {} (kein Sprung). */
  function mechanikVon(g) {
    if (!text(g.eintrag_name) || !text(g.eintrag)) return {};
    return { eintrag: g.eintrag, variante: text(g.variante) || null, szenenschritt: text(g.szenenschritt) || null };
  }

  /** Ob das Mitglied eine andere Mechanik offen hat als die, die der Lead zeigt (nur wenn es sie kennt). */
  const andereMechanik = (z, lead) => Boolean(lead && mechanikVon(lead).eintrag && z.eintrag !== lead.eintrag);

  /**
   * Bringt den eingebetteten Guide auf Boss, Modus, Schritt und Mechanik des Leads; die Rolle des Mitglieds bleibt.
   * Mit `szenenschritt` haelt die Szene dort an, wie beim Lead; ohne laeuft der eigene Player weiter.
   */
  async function zuLead(g) {
    karte.selbst = false;
    const rolle = karte.ansicht ? karte.ansicht.zustand.rolle : null;
    const mechanik = mechanikVon(g);
    const zustand = { slug: g.slug, modus: g.modus, schritt: g.schritt, ...mechanik, ...(rolle ? { rolle } : {}) };
    if (karte.ansicht && karte.ansicht.zustand.slug === g.slug && karte.ansicht.bereich.isConnected) {
      karte.ansicht.setzen({ modus: g.modus, ...(g.schritt ? { schritt: g.schritt } : {}), ...mechanik }, { alles: g.schritt === null });
      // Gleiche Mechanik: die Szene behaelt ihre Zeit, darum den Schritt des Leads ausdruecklich waehlen.
      if (mechanik.szenenschritt && karte.ansicht.player) karte.ansicht.player.schrittWaehlen(mechanik.szenenschritt);
      return;
    }
    karte.ansicht = await GuideAnsicht.einbetten(karte.guide, zustand, {
      alles: g.schritt === null,
      beiAenderung: (ansicht) => {
        const z = ansicht.zustand;
        const lead = karte.stand && istObjekt(karte.stand.folgen.gezeigt) ? karte.stand.folgen.gezeigt : null;
        const schritt = ansicht.alles ? null : z.schritt;
        karte.selbst = Boolean(lead && (z.slug !== lead.slug || schritt !== lead.schritt || z.modus !== lead.modus || andereMechanik(z, lead)));
        karteZeichnen();
      },
    });
  }

  function klappKnopf(zu) {
    const k = knopf("knopf ms-klapp", [el("span", "", zu ? t("aufklappen") : t("zuklappen")), el("span", "ms-winkel", zu ? "▾" : "▴")], async () => {
      karte.zu = !karte.zu;
      karteZeichnen();
      karte.kopf.querySelector(".ms-klapp")?.focus();
      if (karte.abend) await App.api("mitschau_zuklappen", karte.abend, karte.zu);
    });
    k.setAttribute("aria-expanded", String(!zu));
    k.dataset.fokus = "ms-klapp";
    return k;
  }

  /** Zeichnet den Kopf der Karte; der Guide darunter bleibt stehen. */
  function karteZeichnen() {
    if (!karte.stand) return;
    const { folgen, verbunden } = karte.stand;
    const lead = text(folgen.lead_name) || "?";
    const g = istObjekt(folgen.gezeigt) ? folgen.gezeigt : null;
    const lage = g && istObjekt(g.schritt_lage) ? g.schritt_lage : {};
    const zustand = !g ? "nichts" : g.aus || !g.offen || !verbunden ? "zuletzt" : karte.selbst ? "selbst" : "zeigt";
    const schrittText = g ? ortText(g, lage, false) : "";
    const live = zustand === "zeigt" || zustand === "selbst" ? pill(t("live"), "gruen ms-live") : pill(t("nicht_live"));
    if (Date.now() > karte.hinweisBis) karte.hinweis = "";
    karte.guide.hidden = karte.zu || !g;
    const kopf = karte.zu ? kopfZu(lead, g, zustand, lage, live) : kopfOffen(lead, g, zustand, schrittText, lage, live, folgen, verbunden);
    const fokus = karte.kopf.contains(document.activeElement) ? document.activeElement.dataset.fokus : null;
    karte.kopf.replaceChildren(kopf);
    if (fokus) karte.kopf.querySelector(`[data-fokus="${fokus}"]`)?.focus({ preventScroll: true });
  }

  /**
   * Wo der Lead ist, fuer den Kopf der Karte: die Mechanik, wenn er eine zeigt, die der eigene Guide kennt (in der
   * Szenen-Ansicht gibt es keinen Schritt), sonst der Schritt oder "Ganzer Kampf". `kurz` fuer die zugeklappte Karte.
   */
  function ortText(g, lage, kurz) {
    if (text(g.eintrag_name)) return t("mechanik.kopf", { eintrag: text(g.eintrag_name) });
    if (g.schritt === null) return t("ohne_schritt");
    if (!lage.nr) return "";
    return kurz ? t("schritt_kurz", { nr: App.zahl(lage.nr) })
      : t("schritt", { nr: App.zahl(lage.nr), von: App.zahl(zahl(lage.von)), titel: text(lage.titel) });
  }

  function kopfZu(lead, g, zustand, lage, live) {
    const satz = mit("p", "ms-zu-text");
    if (!g) satz.append(el("span", "", t("karte_nichts", { lead })));
    else {
      satz.append(el("span", "", zustand === "zuletzt" ? t("zu_zuletzt", { lead }) : t("zu_zeigt", { lead })), el("b", "ms-boss", text(g.boss)),
        el("span", "ms-zu-schritt", ` · ${ortText(g, lage, true)}`));
    }
    const k = mit("div", "karte ms-kopf ms-zu", satz, mit("div", "ms-zeile", live, klappKnopf(true)));
    k.setAttribute("aria-live", "polite");
    return k;
  }

  function kopfOffen(lead, g, zustand, schrittText, lage, live, folgen, verbunden) {
    const titel = el("h2", "ms-kopf-titel");
    let unter;
    if (!g) {
      titel.textContent = t("karte_nichts", { lead });
      unter = t("karte_nichts_satz", { lead });
    } else {
      titel.append(el("span", "", zustand === "zuletzt" ? t("karte_zuletzt", { lead }) : t("karte_titel", { lead })), el("span", "ms-boss", text(g.boss)));
      if (zustand === "selbst" && karte.ansicht && andereMechanik(karte.ansicht.zustand, g)) {
        unter = t("mechanik.selbst", { lead, eintrag: text(g.eintrag_name) });
      } else if (zustand === "selbst") {
        const du = karte.ansicht ? karte.ansicht.schritte.findIndex((s) => s.id === karte.ansicht.zustand.schritt) + 1 : 0;
        unter = t("selbst", { du: App.zahl(Math.max(du, 1)), lead, lead_nr: App.zahl(zahl(lage.nr)) });
      } else if (zustand === "zuletzt") {
        unter = g.aus ? t("aus_satz", { lead }) : !verbunden ? t("getrennt_satz") : t("zuletzt_satz", { schritt: schrittText, wann: vorZeit(g.bis_vor_s) });
      } else {
        const rolle = karte.ansicht ? karte.ansicht.a.rollen.find((r) => r.id === karte.ansicht.zustand.rolle) : null;
        unter = rolle ? `${schrittText} · ${t("rolle_bleibt", { rolle: text(rolle.name) })}` : schrittText;
      }
    }
    const links = mit("div", "", titel, el("p", "ms-kopf-unter", unter));
    const rechts = mit("div", "ms-kopf-rechts", mit("div", "ms-zeile", live, klappKnopf(false)),
      el("span", "", t("abend_von", { lead, zeit: uhrzeit(folgen.start) })));
    const k = mit("div", `karte anim ms-kopf${zustand === "zeigt" || zustand === "selbst" ? "" : " ms-still"}`, links, rechts);
    if (zustand === "selbst") {
      k.append(mit("p", "ms-hinweis ms-neutral", el("span", "", t("selbst_hinweis")),
        knopf("knopf", t("springen", { lead }), async () => {
          await zuLead(g);
          karteZeichnen();
        })));
    }
    if (karte.hinweis) k.append(mit("p", "ms-hinweis", el("span", "ms-pfeil", "→"), el("span", "", karte.hinweis)));
    k.setAttribute("aria-live", "polite");
    return k;
  }

  /* ---------------------------------------------------------------- Mein Konto: eigene Meldungen */

  /** Karte "Deine Meldungen" (DSA 17: Meldende erfahren das Ergebnis); ohne Meldungen null. */
  async function eigeneMeldungen() {
    const [antwort, angaben] = await Promise.all([App.api("meine_meldungen"), App.api("datenschutz")]);
    const liste = istObjekt(antwort) && Array.isArray(antwort.meldungen) ? antwort.meldungen.filter(istObjekt) : [];
    if (!liste.length) return null;
    const m = (s, w) => App.t(`meldungen.${s}`, w);
    // Ist entschieden, steht die Begruendung der Entscheidung dabei (DSA Art. 17).
    const begruendung = (x) => (x.status !== "offen" && text(x.begruendung)
      ? el("span", "ms-klein ms-eigene-begruendung", m("eigene_begruendung", { begruendung: text(x.begruendung) })) : null);
    const zeilen = liste.map((x) => mit("li", "", pill(m(`status.${text(x.status)}`), x.status === "offen" ? "gelb" : "grau"),
      el("span", "", m("eigene_zeile", { boss: text(x.boss) || text(x.slug) || App.t(`meldungen.wo_${x.art === "antwort" ? "antwort" : "frage"}`), datum: tag(x.zeit), grund: t(`gruende.${text(x.grund)}`) })),
      begruendung(x)));
    const k = mit("section", "karte anim", mit("div", "karte-titel", el("span", "", m("eigene_titel"))), el("p", "ms-klein", m("eigene_unter")), mit("ul", "ms-eigene", ...zeilen));
    // Ist eine Meldung entschieden, steht der Weg zum Widerspruch dabei (DSA Art. 20).
    if (liste.some((x) => x.status !== "offen")) {
      k.append(el("p", "ms-klein", App.t("zugang.widerspruch", { email: (istObjekt(angaben) && angaben.email) || "–" })));
    }
    k.dataset.ms = "eigene-meldungen";
    return k;
  }

  /** Grenzen aus app_info (`anzeige.mitschau_ms`, `anzeige.mitschau_hinweis_ms`). */
  function einstellen(werte) {
    if (istObjekt(werte) && Number.isInteger(werte.mitschau_ms) && werte.mitschau_ms > 0) anzeige.mitschau_ms = werte.mitschau_ms;
    if (istObjekt(werte) && Number.isInteger(werte.mitschau_hinweis_ms) && werte.mitschau_hinweis_ms > 0) anzeige.hinweis_ms = werte.mitschau_hinweis_ms;
  }

  return { leiste, geaendert, melden, ort, puls, karteEinbauen, eigeneMeldungen, einstellen };
})();

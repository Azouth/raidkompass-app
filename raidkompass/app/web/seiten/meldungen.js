/* Meldungen: gemeldete Notizen, Zeichnungen, Fragen an die Raid-Leads und Antworten, je Eintrag eine Karte mit
   Zitat, Ort, Gruenden und Aktionen. Der Betreiber sieht die Namen der Meldenden, die Gildenleitung ihre Liste
   ohne Namen. Was erlaubt ist, entscheidet der Server. Inhalte sind fremde Eingabe: nur textContent. */

const Meldungen = (() => {
  const { el, mit, pill } = Dom;
  const t = (schluessel, werte) => App.t(`meldungen.${schluessel}`, werte);
  const istObjekt = (x) => x !== null && typeof x === "object" && !Array.isArray(x);
  const text = (x) => (typeof x === "string" ? x : "");
  const zahl = (x) => (Number.isInteger(x) && x >= 0 ? x : 0);
  const ENTFERN_GRUENDE = ["name", "beleidigend", "anderes"];
  const beitrag = (m) => m.art === "frage" || m.art === "antwort";
  const zeichnung = (m) => m.art === "zeichnung";
  /** "Notiz", "Frage", "Antwort" oder "Zeichnungen" fuer die Knopf- und Formulartexte. */
  const was = (m) => (zeichnung(m) ? App.t("lead_plan.stift.was") : App.t(`mitschauen.melden_was.${beitrag(m) ? m.art : "notiz"}`));
  let zurueckZiel = "admin";

  function knopf(inhalt, klasse, aktion) {
    const k = el("button", klasse, inhalt);
    k.type = "button";
    k.addEventListener("click", aktion);
    return k;
  }

  function wann(utc) {
    const d = new Date(typeof utc === "string" ? utc : "");
    return Number.isNaN(d.getTime()) ? "–" : App.datum(d, { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
  }

  /** "Gorseval, Notiz zum Schritt „Erster Split“". */
  function wo(m) {
    if (beitrag(m)) return t(`wo_${m.art}`);
    const ort = istObjekt(m.ort) ? m.ort : {};
    if (zeichnung(m)) return t("wo_notiz", { boss: text(m.boss) || text(m.slug), anker: App.t("lead_plan.stift.melde_wo", { id: text(m.eintrag_name) || text(ort.id) }) });
    const art = m.art === "marker" ? "marker" : text(ort.art) || "boss";
    const id = art === "schritt" && text(m.schritt_titel) ? text(m.schritt_titel) : text(ort.id);
    return t("wo_notiz", { boss: text(m.boss) || text(m.slug), anker: t(`anker.${art}`, { id }) });
  }

  function gruende(m) {
    const liste = [...new Set((Array.isArray(m.gruende) ? m.gruende : []).map(text))];
    return liste.map((g) => App.t(`mitschauen.gruende.${g}`)).join(" · ");
  }

  /** Antwort einer Aktion in die Meldezeile; bei Erfolg die Seite neu laden. */
  async function ausfuehren(zeile, knopfEl, nr, aktion, daten, erfolg) {
    knopfEl.disabled = true;
    const antwort = await App.api("meldung_aktion", nr, aktion, daten);
    if (antwort && !antwort.fehler && antwort.inzwischen_geaendert === true) {
      // Der Lead hat seit der Meldung geaendert: gesperrt ist nur die gemeldete Fassung. Die Seite bleibt
      // stehen, damit der Satz lesbar ist; die Knoepfe der Karte sind erledigt.
      zeile.className = "ms-klein";
      zeile.textContent = `${erfolg} ${t("inzwischen")}`;
      knopfEl.closest(".ms-meldung")?.querySelectorAll("button").forEach((b) => { b.disabled = true; });
      return;
    }
    if (antwort && !antwort.fehler) {
      zeile.className = "ms-klein";
      zeile.textContent = erfolg;
      setTimeout(() => App.aktualisieren(), 900);
      return;
    }
    knopfEl.disabled = false;
    const code = antwort && antwort.fehler;
    const eigener = t(`fehler.${code}`);
    zeile.className = "ms-klein ms-fehler";
    zeile.textContent = eigener === `meldungen.fehler.${code}` ? Darstellung.fehlerText(code) : eigener;
  }

  function wahl(name, werte, texte) {
    return mit("fieldset", "ms-wahl", ...werte.map((wert, i) => {
      const r = el("input");
      Object.assign(r, { type: "radio", name, value: wert, checked: i === 0 });
      return mit("label", "", r, el("span", "", texte[i]));
    }));
  }

  function textFeld(platzhalter, max, mehrzeilig = false) {
    const f = el(mehrzeilig ? "textarea" : "input", "ms-m-feld");
    if (!mehrzeilig) f.type = "text";
    f.maxLength = max;
    f.placeholder = platzhalter;
    f.setAttribute("aria-label", platzhalter);
    return f;
  }

  /** Formular unter den Knoepfen; nur eines je Karte offen. */
  function formular(karte, ...inhalt) {
    karte.querySelector(".ms-m-form")?.remove();
    const form = mit("div", "ms-m-form", ...inhalt);
    karte.append(form);
    form.querySelector("input, textarea, select")?.focus();
    return form;
  }

  function entfernenForm(karte, m, lead, nr) {
    const name = `grund-${nr}`;
    const frei = textFeld(t("grund_frei"), 200);
    const zeile = el("p", "ms-klein");
    zeile.setAttribute("role", "status");
    const ja = knopf(t("entfernen_ja"), "knopf akzent", () => {
      const gewaehlt = karte.querySelector(`input[name="${name}"]:checked`)?.value;
      const grund = frei.value.trim() || (gewaehlt && gewaehlt !== "anderes" ? App.t(`mitschauen.gruende.${gewaehlt}`) : "");
      ausfuehren(zeile, ja, nr, "entscheiden", { entscheidung: "entfernen", grund }, t("status.entfernt"));
    });
    formular(karte, el("p", "ms-m-titel", t("entfernen_frage", { was: was(m) })),
      wahl(name, ENTFERN_GRUENDE, ENTFERN_GRUENDE.map((g) => (g === "anderes" ? t("grund_anderes") : App.t(`mitschauen.gruende.${g}`)))),
      frei, el("p", "ms-klein", t(beitrag(m) ? "entfernen_folge_beitrag" : "entfernen_folge", { lead })),
      mit("div", "ms-zeile", knopf(t("abbrechen"), "knopf", () => karte.querySelector(".ms-m-form")?.remove()), ja), zeile);
  }

  function nachrichtForm(karte, lead, nr) {
    const feld = textFeld(t("nachricht_feld", { lead }), 400, true);
    const zeile = el("p", "ms-klein");
    zeile.setAttribute("role", "status");
    const ja = knopf(t("nachricht_ja"), "knopf akzent", () => ausfuehren(zeile, ja, nr, "nachricht", { text: feld.value }, t("nachricht_ok", { lead })));
    formular(karte, el("p", "ms-m-titel", t("nachricht_feld", { lead })), feld,
      mit("div", "ms-zeile", knopf(t("abbrechen"), "knopf", () => karte.querySelector(".ms-m-form")?.remove()), ja), zeile);
  }

  /** Pause des Rechts, das zur Meldung passt: Notiz "Notizen senden", Frage "Fragen an die Raid-Leads". */
  function pauseForm(karte, lead, nr, recht) {
    const frage = recht === "fragen_an_lead";
    const dauer = el("select", "ms-m-feld");
    dauer.setAttribute("aria-label", t("dauer"));
    for (const [wert, name] of [["tage", t("dauer_tage")], ["offen", t("dauer_offen")]]) {
      const o = el("option", "", name);
      o.value = wert;
      dauer.append(o);
    }
    const grund = textFeld(t("pause_grund"), 200);
    const zeile = el("p", "ms-klein");
    zeile.setAttribute("role", "status");
    const ja = knopf(t("pausieren"), "knopf akzent", () =>
      ausfuehren(zeile, ja, nr, "pause", { recht, dauer: dauer.value, grund: grund.value }, t("pause_ok")));
    const frei = knopf(t("freigeben"), "knopf", () =>
      ausfuehren(zeile, frei, nr, "pause", { recht, dauer: "aufheben", grund: "" }, t("frei_ok")));
    formular(karte, el("p", "ms-m-titel", t(frage ? "pause_titel_fragen" : "pause_titel")),
      el("p", "ms-klein", t(frage ? "pause_satz_fragen" : "pause_satz", { lead })),
      mit("div", "ms-zeile", dauer, grund), mit("div", "ms-zeile", ja, frei), zeile);
  }

  /**
   * Was gemeldet wurde: das Zitat, bei Zeichnungen alle Striche der Mechanik in einem Bild (`vorschau` aus Python).
   * Ohne Vorschau steht ein Satz statt der Rohdaten.
   */
  function gemeldet(m) {
    if (!zeichnung(m)) return mit("p", "ms-zitat", el("span", "", t("zitat", { text: text(m.kopie) })));
    const bild = PlanZeichnung.vorschau(m.vorschau);
    return bild ? mit("div", "ms-zitat pz-gemeldet", bild) : el("p", "ms-zitat", App.t("lead_plan.stift.vorschau_fehlt"));
  }

  /** Karte einer offenen oder erledigten Meldung (mehrere Meldungen zum selben Eintrag zusammengefasst). */
  function meldungKarte(m, betreiber) {
    const nr = Array.isArray(m.nummern) && Number.isInteger(m.nummern[0]) ? m.nummern[0] : m.id;
    const offen = m.status === "offen";
    const lead = text(m.lead_name) || "?";
    const anzahl = Array.isArray(m.nummern) ? m.nummern.length : 1;
    const kopf = mit("div", "ms-m-kopf", pill(t(`status.${text(m.status)}`), offen ? "gelb" : m.status === "entfernt" ? "rot" : "grau"),
      el("b", "", gruende(m)), el("span", "ms-klein", wann(m.zeit)));
    const meta = mit("dl", "ms-m-meta", el("dt", "", t("verfasst")), el("dd", "", lead),
      el("dt", "", t("gilde")), el("dd", "", text(m.gilde_name)), el("dt", "", t("wo")), el("dd", "", wo(m)),
      el("dt", "", t("gemeldet_von")),
      el("dd", "", betreiber && Array.isArray(m.melder) && m.melder.length
        ? `${anzahl === 1 ? t("anzahl_1") : t("anzahl_n", { n: App.zahl(anzahl) })}: ${m.melder.map(text).join(", ")}`
        : anzahl === 1 ? t("anzahl_1") : t("anzahl_n", { n: App.zahl(anzahl) })));
    if (betreiber && Number.isInteger(m.vorher)) {
      const v = zahl(m.vorher);
      meta.append(el("dt", "", t("vorher")), el("dd", "", v === 0 ? t("vorher_0") : v === 1 ? t("vorher_1") : t("vorher_n", { n: App.zahl(v) })));
    }
    const zusaetze = (Array.isArray(m.zusaetze) ? m.zusaetze : []).map(text).filter(Boolean);
    if (zusaetze.length) meta.append(el("dt", "", t("zusatz")), el("dd", "", zusaetze.join(" · ")));
    if (!offen && text(m.begruendung)) meta.append(el("dt", "", t("begruendung")), el("dd", "", text(m.begruendung)));
    const karte = mit("section", "karte anim ms-meldung", kopf, gemeldet(m), meta);
    karte.dataset.meldung = String(nr);
    if (offen) {
      const zeile = el("p", "ms-klein");
      zeile.setAttribute("role", "status");
      const ablehnen = knopf(t("ablehnen"), "knopf", () => ausfuehren(zeile, ablehnen, nr, "entscheiden", { entscheidung: "ablehnen", grund: "" }, t("status.bleibt")));
      // Pausieren nur mit passendem Recht: Notiz "Notizen senden", Frage "Fragen an die Raid-Leads", Antwort keins.
      const recht = m.art === "frage" ? "fragen_an_lead" : m.art === "antwort" ? null : "notizen_senden";
      karte.append(mit("div", "ms-zeile", knopf(t("entfernen", { was: was(m) }), "knopf akzent", () => entfernenForm(karte, m, lead, nr)), ablehnen,
        knopf(t("nachricht", { lead }), "knopf", () => nachrichtForm(karte, lead, nr)),
        recht ? knopf(t(recht === "fragen_an_lead" ? "pause_knopf_fragen" : "pause_knopf"), "knopf", () => pauseForm(karte, lead, nr, recht)) : null), zeile);
    } else if (betreiber && m.status === "bleibt") {
      // Der Betreiber darf eine abgelehnte Meldung nachtraeglich entfernen.
      karte.append(mit("div", "ms-zeile", knopf(t("entfernen", { was: was(m) }), "knopf akzent", () => entfernenForm(karte, m, lead, nr))));
    } else if (betreiber && m.status === "entfernt" && m.art !== "frage" && m.art !== "antwort") {
      // Widerspruch kommt per E-Mail an den Betreiber; stattgeben hebt die Sperre im Abend auf.
      const zeile = el("p", "ms-klein");
      zeile.setAttribute("role", "status");
      const ja = knopf(t("widerspruch_knopf"), "knopf", () => ausfuehren(zeile, ja, nr, "widerspruch", {}, t("widerspruch_ok")));
      karte.append(el("p", "ms-klein", t("widerspruch_hinweis")), mit("div", "ms-zeile", ja), zeile);
    }
    return karte;
  }

  App.seite({
    id: "admin_meldungen",
    titelSchluessel: "meldungen.titel",
    icon: "admin",
    menue: false,
    elter: "admin",
    // Zurueck: Betreiber zum Admin-Reiter, Gildenleitung zu "Gilde verwalten" (von dort kommt sie).
    tasten: { escape: () => App.oeffnen(zurueckZiel) },
    async laden() {
      return App.api("meldungen");
    },
    zeichnen(ziel, seite, d) {
      const betreiber = istObjekt(d) && d.betreiber === true;
      zurueckZiel = betreiber ? "admin" : "gilde";
      const zurueck = `<button class="knopf" type="button" id="ms-zurueck">${betreiber ? App.th("leitstand.zurueck") : App.th("meldungen.zurueck_gilde")}</button>`;
      ziel.innerHTML = App.titelzeile(t("titel"), betreiber ? t("unter_betreiber") : t("unter_gilde"), zurueck);
      ziel.querySelector("#ms-zurueck").addEventListener("click", () => App.oeffnen(zurueckZiel));
      if (!istObjekt(d) || d.fehler) {
        ziel.append(el("section", "karte fehler", Darstellung.fehlerText(istObjekt(d) ? d.fehler : "unbekannt")));
        return;
      }
      const alle = (Array.isArray(d.meldungen) ? d.meldungen : []).filter(istObjekt);
      const offen = alle.filter((m) => m.status === "offen");
      const erledigt = alle.filter((m) => m.status !== "offen");
      const teile = [];
      if (betreiber) teile.push(mit("p", "ms-hinweis ms-neutral", el("span", "", t("hinweis_betreiber"))));
      teile.push(el("p", "ms-bogen-titel", t("offen_titel", { n: App.zahl(offen.length) })));
      teile.push(...(offen.length ? offen.map((m) => meldungKarte(m, betreiber)) : [el("section", "karte anim klein", t("leer"))]));
      if (erledigt.length) {
        teile.push(el("p", "ms-bogen-titel", t("erledigt_titel", { n: App.zahl(erledigt.length) })), ...erledigt.map((m) => meldungKarte(m, betreiber)));
      }
      // Ganze Gilden pausiert nur der Betreiber (Reiter "Gilden"); die Gildenleitung sieht nur die Frist.
      teile.push(el("p", "ms-klein", betreiber ? `${t("frist")} ${t("gilde_pause")}` : t("frist")));
      ziel.append(mit("div", "gitter ms-meldungen", ...teile));
    },
  });

  /**
   * Knopf "Meldungen" in einer Kopfzeile; die Zahl der offenen kommt nach. Im Spiegel der Hilfesitzung fehlt er: dort
   * zaehlte er die eigenen Meldungen, nicht die der gespiegelten Person.
   */
  async function meldungenKnopf(rechts, id) {
    if (!rechts || App.aktiveSeite()?.id === "hilfe_spiegel") return;
    const k = knopf(t("link"), "knopf", () => App.oeffnen("admin_meldungen"));
    k.id = id;
    rechts.prepend(k);
    const antwort = await App.api("meldungen");
    const offen = istObjekt(antwort) && Array.isArray(antwort.meldungen) ? antwort.meldungen.filter((m) => istObjekt(m) && m.status === "offen").length : 0;
    if (offen) k.textContent = t("link_offen", { n: App.zahl(offen) });
  }

  return { knopf: meldungenKnopf };
})();

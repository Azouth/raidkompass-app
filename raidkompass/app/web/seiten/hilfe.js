/* Seiten "Hilfe holen" und "Ticket". Fragen anderer Mitglieder stehen hier nie, die Uebersicht hat nur der Admin
   im Reiter Admin. Mit Gilden geht die Frage wahlweise an den Support oder an die Raid-Leads (nur Text). Texte von
   Mitgliedern nur per textContent. */

(() => {
  const { el, mit, knopf, pill, karte, link } = Dom;
  const STATUS = ["offen", "in_arbeit", "erledigt"];
  const statusPill = (status) => Hilfe.statusPill(status);
  /** Team-Sicht auf ein Ticket: Betreiber (Support) oder Raid-Lead, aber nie auf die eigene Frage. */
  const team = (t) => (Hilfe.ticketTeam() || Hilfe.leadFragen()) && t.mitglied_id !== Hilfe.ich();

  /** Fehlermeldung unter einem Formular (oder leer). */
  function meldungFeld() {
    const p = el("p", "zugang-meldung");
    p.setAttribute("role", "alert");
    p.hidden = true;
    return p;
  }
  function zeigen(p, fehler) {
    p.hidden = !fehler;
    p.textContent = fehler ? Darstellung.fehlerText(fehler) : "";
  }

  /**
   * Warnt davor, den GW2-API-Schluessel zu schicken, nur wenn einer gespeichert ist. Senden mit Schluessel sperrt
   * Python immer. Im Spiegel einer Hilfesitzung fragt die Seite nicht: dort zaehlte der Schluessel des Helfers.
   */
  function schluesselHinweis() {
    const p = el("p", "klein grau hilfe-kein-schluessel", App.t("hilfe.kein_schluessel"));
    p.hidden = true;
    if (App.aktiveSeite()?.id !== "hilfe_spiegel") App.api("gw2_eingerichtet").then((r) => { p.hidden = !r.eingerichtet; });
    return p;
  }

  /** Textfeld mit Zaehler "noch N Zeichen" (Grenze aus app.json). */
  function textfeld(id, platzhalter, maximal, zeilen = 4) {
    const feld = el("textarea", "hilfe-feld");
    feld.id = id;
    feld.rows = zeilen;
    feld.maxLength = maximal;
    feld.placeholder = platzhalter;
    const zaehler = el("span", "klein grau hilfe-zaehler");
    const neu = () => { zaehler.textContent = App.t("hilfe.zeichen_frei", { n: maximal - feld.value.length }); };
    feld.addEventListener("input", neu);
    neu();
    return { feld, zaehler };
  }

  /** Namen der Seiten aus de.json ("Kampf, Verlauf"); unbekannte ids bleiben als Text stehen. */
  const seitenNamen = (ids) => (Array.isArray(ids) ? ids : []).map((s) => Mitglied.tOder(`hilfe.seiten.${s}`, String(s))).join(", ");

  /** Titel der Einrichtungs-Punkte zu ihren Codes ("Healing Stats fehlt"); unbekannte Codes bleiben stehen. */
  const codeNamen = (codes) => (Array.isArray(codes) ? codes : []).map((c) => Mitglied.tOder(`einrichtung.code.${c}.titel`, String(c))).join(", ");

  /** Kontext eines Tickets als lesbarer Text je Teil (Werte vom Server, nur als Text). */
  function kontextText(k, w) {
    if (k === "ampel") return Mitglied.tOder(`hilfe.ampel.${w}`, String(w));
    if (k === "codes") return codeNamen(w);
    if (k === "bereich") return Mitglied.tOder(`hilfe.bereich.${w}`, String(w));
    if (k === "seiten") return seitenNamen(w);
    return String(w);
  }

  /** Auswahl "Wo hakt es?" mit allen Bereichen, vorbelegt mit dem Vorschlag aus Python. */
  function bereichWahl(kontext) {
    const wahl = el("select", "hilfe-bereich");
    wahl.id = "hilfe-bereich";
    for (const b of kontext.bereiche || []) {
      const option = el("option", "", App.t(`hilfe.bereich.${b}`));
      option.value = b;
      option.selected = b === kontext.bereich;
      wahl.append(option);
    }
    const label = el("label", "label", App.t("hilfe.bereich_label"));
    label.htmlFor = wahl.id;
    return { wahl, label };
  }

  /** Haken mit Beschriftung; `wert` steht in grau dahinter (was genau mitgeht). */
  function haken(id, text, wert, an = true) {
    const box = el("input");
    box.type = "checkbox";
    box.id = id;
    box.checked = an;
    const label = mit("label", "zugang-haken", box, el("span", "", text), wert ? el("span", "klein grau", ` ${wert}`) : null);
    label.htmlFor = id;
    return { box, label };
  }

  function formular(kontext) {
    const grenze = Hilfe.grenzen().text_max || 1000;
    const { feld, zaehler } = textfeld("hilfe-text", App.t("hilfe.text_platzhalter"), grenze);
    // Ein Haken, von Haus aus aus; darunter steht genau, was dann mitgeht.
    const einrichtung = [kontext.ampel ? App.t(`hilfe.ampel.${kontext.ampel}`) : "", codeNamen(kontext.codes)].filter(Boolean);
    const zeilen = [
      [App.t("hilfe.kontext_version"), kontext.version],
      [App.t("hilfe.kontext_ampel"), einrichtung.join(": ")],
      [App.t("hilfe.kontext_seiten"), kontext.seiten && kontext.seiten.length ? seitenNamen(kontext.seiten) : ""],
    ].filter(([, w]) => w);
    const technik = haken("hilfe-technik", App.t("hilfe.technik_haken"), null, false);
    const bereich = bereichWahl(kontext);
    const live = haken("hilfe-live", App.t("hilfe.live_haken"), null, false);
    const meldung = meldungFeld();
    const ziel = zielWahl();
    const senden = knopf(App.t("hilfe.absenden"), async () => {
      senden.disabled = true;
      const antwort = ziel && ziel.wahl.value === "raidlead"
        ? await App.api("frage_an_leads", feld.value)
        : await App.api("ticket_anlegen", feld.value, live.box.checked, technik.box.checked, bereich.wahl.value || null);
      senden.disabled = false;
      zeigen(meldung, antwort.fehler);
      if (!antwort.fehler) App.oeffnen("ticket", { id: antwort.id });
    }, true);
    const textLabel = el("label", "label", App.t("hilfe.text_label"));
    textLabel.htmlFor = feld.id;
    const liste = mit("ul", "hilfe-kontext-liste", ...zeilen.map(([k, w]) => mit("li", "", el("span", "", `${k}: `), el("span", "klein grau", w))));
    // Nur fuer den Support: Bereich, Technik und Live-Hilfe. Eine Frage an die Raid-Leads ist nur Text.
    const nurSupport = [
      bereich.wahl.options.length ? mit("div", "hilfe-bereich-zeile", bereich.label, bereich.wahl) : null,
      zeilen.length ? mit("div", "hilfe-kontext", technik.label, el("p", "klein", App.t("hilfe.kontext_titel")), liste) : null,
      live.label, el("p", "klein grau", App.t("hilfe.live_text")),
    ].filter(Boolean);
    const leadHinweis = el("p", "klein grau", ziel ? App.t("hilfe.ziel_raidlead_text", { gilde: ziel.gilde }) : "");
    const umschalten = () => {
      const lead = Boolean(ziel) && ziel.wahl.value === "raidlead";
      for (const teil of nurSupport) teil.hidden = lead;
      leadHinweis.hidden = !lead;
    };
    if (ziel) ziel.wahl.addEventListener("change", umschalten);
    umschalten();
    return karte(App.t("hilfe.neu_titel"),
      ziel ? mit("div", "hilfe-bereich-zeile", ziel.label, ziel.wahl) : null, leadHinweis,
      nurSupport[0] && nurSupport[0].classList.contains("hilfe-bereich-zeile") ? nurSupport[0] : null,
      textLabel, feld, zaehler, el("p", "klein grau", App.t("hilfe.keine_namen")), schluesselHinweis(),
      ...nurSupport.filter((teil) => !teil.classList.contains("hilfe-bereich-zeile")),
      mit("div", "knoepfe", senden), meldung);
  }

  /** "An wen geht deine Frage?": nur mit eingeschalteten Gilden und einer aktiven Gilde, sonst null. */
  function zielWahl() {
    const m = Zugang.stand()?.mitglied; // aktueller Stand, auch direkt nach einem Gildenwechsel
    const gilde = m && m.gilden_an && Array.isArray(m.gilden) ? m.gilden.find((g) => g.id === m.gilde) : null;
    if (!gilde) return null;
    const wahl = el("select", "hilfe-bereich");
    wahl.id = "hilfe-ziel";
    for (const art of ["support", "raidlead"]) {
      const option = el("option", "", App.t(`hilfe.ziel.${art}`, { gilde: gilde.name }));
      option.value = art;
      wahl.append(option);
    }
    const label = el("label", "label", App.t("hilfe.ziel_label"));
    label.htmlFor = wahl.id;
    return { wahl, label, gilde: gilde.name };
  }

  /**
   * Diagnose fuer den Support: erst ansehen, dann auf Klick speichern. Python ersetzt Namen, Ordner und Adressen; die
   * App verschickt die Datei nie, das Mitglied haengt sie selbst an.
   */
  function diagnoseKarte() {
    const meldung = meldungFeld();
    const vorschau = el("pre", "diagnose-vorschau");
    vorschau.hidden = true;
    const speichern = knopf(App.t("hilfe.diagnose_speichern"), async () => {
      const antwort = await App.api("diagnose_speichern");
      if (antwort.ok === false) return; // Dialog abgebrochen
      meldung.hidden = false;
      meldung.textContent = antwort.ok ? App.t("konto.export_gespeichert", { datei: antwort.datei })
        : Darstellung.fehlerText(antwort.fehler);
    });
    speichern.hidden = true;
    const ansehen = knopf(App.t("hilfe.diagnose_ansehen"), async () => {
      const antwort = await App.api("diagnose_vorschau");
      if (antwort.fehler) return zeigen(meldung, antwort.fehler);
      vorschau.textContent = antwort.text;
      vorschau.hidden = false;
      speichern.hidden = false;
      ansehen.hidden = true;
    });
    return karte(App.t("hilfe.diagnose_titel"), el("p", "klein", App.t("hilfe.diagnose_text")), vorschau,
      mit("div", "knoepfe", ansehen, speichern), meldung);
  }

  App.seite({
    id: "hilfe",
    titelSchluessel: "hilfe.titel",
    icon: "konto",
    menue: false,
    elter: "konto",
    async laden() {
      // Raid-Leads lesen hier die Fragen ihrer Gilde; der Betreiber liest alle in der Kommandozentrale.
      const lead = Hilfe.leadFragen() && !Hilfe.ticketTeam();
      const [kontext, eigene, gilde] = await Promise.all([
        App.api("hilfe_kontext"), App.api("tickets", false), lead ? App.api("tickets", true) : null,
      ]);
      return { kontext, eigene, gilde };
    },
    zeichnen(ziel, seite, d) {
      ziel.innerHTML = App.titelzeile(App.t("hilfe.titel"), App.t("hilfe.unter"));
      ziel.append(mit("div", "spalten", formular(d.kontext.fehler ? {} : d.kontext),
        mit("div", "stapel",
          d.gilde ? Hilfe.ticketListe(App.t("hilfe.lead_titel"), d.gilde, true, App.t("hilfe.lead_leer")) : null,
          Hilfe.ticketListe(App.t("hilfe.eigene_titel"), d.eigene, false, App.t("hilfe.eigene_leer")),
          diagnoseKarte())));
    },
  });

  /* ---------- Ein Ticket ---------- */

  /** Knopf "Melden" an einer fremden, nicht entfernten Nachricht einer Frage an die Raid-Leads (sonst null). */
  function meldenKnopf(t, n) {
    if (t.art !== "raidlead" || n.eigen !== false || n.entfernt || !Number.isInteger(n.id)) return null;
    const art = n.von === "team" ? "antwort" : "frage";
    const k = link(App.t("hilfe.melden"), () => Mitschauen.melden({
      zitat: n.text, lead: n.autor, nurBetreiber: n.rolle === "verwalter", art,
      senden: (grund, text) => App.api("beitrag_melden", t.id, n.id, grund, text),
    }));
    k.classList.add("ticket-melden");
    k.setAttribute("aria-label", App.t("hilfe.melden_label", { was: App.t(`mitschauen.melden_was.${art}`), name: n.autor || "-" }));
    return k;
  }

  /**
   * Pille an einer Antwort: im Support "Admin" (Betreiber), bei Fragen an die Raid-Leads die Rolle des Verfassers in
   * der Gilde ("Gildenleitung" fuer Verwalter, sonst "Raid-Lead", auch wenn er die Rolle inzwischen abgegeben hat).
   */
  function teamPille(t, n) {
    if (n.von !== "team") return null;
    if (t.art !== "raidlead") return pill(App.t("hilfe.vom_team"), "akzent");
    return pill(App.t(n.rolle === "verwalter" ? "hilfe.rolle_verwalter" : "hilfe.rolle_raidlead"), "akzent");
  }

  // Feste Saetze, die der Server in ein Ticket schreibt (nur `satz`, Text leer): die App setzt sie in ihrer Sprache.
  // Aeltere Nachrichten tragen den deutschen Satz noch im Text.
  const SERVER_SAETZE = ["auto_geschlossen"];

  function nachricht(t, n) {
    const entfernt = ["gildenleitung", "betreiber"].includes(n.entfernt);
    const text = SERVER_SAETZE.includes(n.satz) ? App.t(`hilfe.satz.${n.satz}`) : n.text;
    return mit("div", `ticket-nachricht ${n.von === "team" ? "team" : "mitglied"}`,
      mit("div", "ticket-kopf", el("strong", "", n.autor || "-"), teamPille(t, n),
        el("span", "klein grau", Mitglied.zeitText(n.zeit)), meldenKnopf(t, n)),
      entfernt ? el("p", "ticket-text grau", App.t(`hilfe.entfernt_${n.entfernt}`)) : el("p", "ticket-text", text));
  }

  function teamAktionen(t, meldung) {
    const zeileEl = mit("div", "steuerleiste");
    for (const s of STATUS) {
      // Der aktuelle Stand ist gefuellt und traegt einen Haken ("Jetzt: In Arbeit"), nicht nur ausgegraut.
      const jetzt = t.status === s;
      const k = knopf(jetzt ? App.t("hilfe.status_jetzt", { status: App.t(`hilfe.status.${s}`) }) : App.t(`hilfe.status_setzen.${s}`), async () => {
        k.disabled = true;
        const antwort = await App.api("ticket_status", t.id, s);
        zeigen(meldung, antwort.fehler);
        if (antwort.fehler) k.disabled = false; else App.aktualisieren();
      }, false);
      if (jetzt) {
        k.prepend(el("span", "zeichen", "✓"), " ");
        k.classList.add("status-jetzt");
        k.setAttribute("aria-pressed", "true");
      }
      k.disabled = jetzt;
      zeileEl.append(k);
    }
    if (Hilfe.rolle() === "admin") zeileEl.append(Hilfe.knopfFuer({ id: t.mitglied_id, name: t.name, status: "frei" }));
    return karte(App.t("hilfe.team_aktionen"), zeileEl, meldung);
  }

  App.seite({
    id: "ticket",
    titelSchluessel: "hilfe.titel",
    icon: "konto",
    menue: false,
    elter: "konto",
    tasten: { escape: () => App.oeffnen(Hilfe.fragenSeite()) },
    async laden(seite, parameter) {
      return App.api("ticket", parameter && parameter.id);
    },
    zeichnen(ziel, seite, t) {
      const zurueck = `<button class="knopf" type="button" id="ticket-zurueck">${App.th("hilfe.zurueck")}</button>`;
      ziel.innerHTML = App.titelzeile(App.t("hilfe.ticket_titel"), "", zurueck);
      ziel.querySelector("#ticket-zurueck").addEventListener("click", () => App.oeffnen(Hilfe.fragenSeite()));
      if (t.fehler) {
        ziel.append(el("section", "karte fehler", Darstellung.fehlerText(t.fehler)));
        return;
      }
      ziel.querySelector(".titelzeile .unter")?.remove();
      ziel.querySelector(".titelzeile > div").append(mit("div", "unter", App.t("hilfe.ticket_unter", { name: t.name, zeit: Mitglied.zeitText(t.erstellt) }), " ", statusPill(t.status)));
      const kontext = Object.entries(t.kontext || {}).map(([k, w]) => `${Mitglied.tOder(`hilfe.kontext_${k}`, k)}: ${kontextText(k, w)}`);
      const grenze = Hilfe.grenzen().text_max || 1000;
      const { feld, zaehler } = textfeld("ticket-antwort", App.t("hilfe.antwort_platzhalter"), grenze, 3);
      const meldung = meldungFeld();
      const senden = knopf(App.t("hilfe.antworten"), async () => {
        senden.disabled = true;
        const antwort = await App.api("ticket_antworten", t.id, feld.value);
        senden.disabled = false;
        zeigen(meldung, antwort.fehler);
        if (!antwort.fehler) App.aktualisieren();
      }, true);
      const label = el("label", "label", App.t("hilfe.antwort_label"));
      label.htmlFor = feld.id;
      ziel.append(...[
        team(t) ? teamAktionen(t, meldungFeld()) : null,
        karte(App.t("hilfe.verlauf_titel"),
          ["wartet", "abgelaufen"].includes(t.live_status) ? el("p", "hilfe-live-stand", App.t(`hilfe.live_${t.live_status}`)) : null,
          kontext.length ? el("p", "klein grau", `${App.t("hilfe.kontext_mit")} ${kontext.join(" · ")}`) : null,
          mit("div", "ticket-verlauf", ...(t.nachrichten || []).map((n) => nachricht(t, n))),
          label, feld, zaehler, schluesselHinweis(), mit("div", "knoepfe", senden), meldung),
      ].filter(Boolean));
      feld.focus({ preventScroll: true });
    },
  });
})();

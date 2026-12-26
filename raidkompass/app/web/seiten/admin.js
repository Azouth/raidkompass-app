/* Leitstand fuer Admins: wer auf Freischaltung wartet, wer online ist, wo die Technik hakt. Karten kommen aus
   `admin_leitstand`; die Seite fragt jede Sekunde nach Aenderungen und zeichnet dann nur das Gitter neu, damit
   Filter und Eingaben bleiben. Eine neue Frage oder Nachricht laesst `hilfe.js` die Seite neu laden. Namen und
   Gruende kommen von Discord bzw. vom Admin, deshalb nur per textContent (teile/dom.js). */

(() => {
  const { el, mit, knopf, karte, pill } = Dom;
  const FILTER = ["alle", "online", "probleme", "wartet", "hilfe"];
  // Rollen, die die App vergeben darf (`anfaenger` steht als "Mitglied" da); Admin wird man nur ueber die Server-Einstellungen.
  const ROLLEN = ["anfaenger", "raidlead"];
  let filter = "alle";
  let stand = null;
  let daten = null;
  let zeitgeber = null;

  const passt = {
    alle: () => true,
    online: (m) => m.online,
    probleme: (m) => m.probleme.length > 0,
    wartet: (m) => m.status === "wartet",
    hilfe: (m) => m.probleme.includes("hilfe_angefragt"),
  };

  /** Wartet auf Freischaltung oder hat Hilfe angefragt: diese Karten stehen ganz oben. */
  const brauchtDich = (m) => m.status === "wartet" || m.probleme.includes("hilfe_angefragt");

  /** Problem-Pill: rot bei Fehlern und roter Einrichtung, sonst gelb; immer mit Zeichen und Wort. */
  function problemPill(code) {
    const rot = ["einrichtung_rot", "fehler", "version_alt", "hilfe_angefragt"].includes(code);
    return pill(App.t(`leitstand.problem.${code}`), rot ? "rot" : "gelb", rot ? "!" : "•");
  }

  async function freischalten(m, knopfEl) {
    knopfEl.disabled = true;
    const antwort = await App.api("admin_mitglied_aendern", m.id, { status: "frei" });
    if (antwort.fehler) knopfEl.textContent = Darstellung.fehlerText(antwort.fehler);
    else neuZeichnen(true);
  }

  /** Karte eines Mitglieds im Gitter. */
  function mitgliedKarte(m) {
    const kopf = mit("div", "mk-kopf", el("span", "mk-name", m.name), Mitglied.wortPill(m.statuswort));
    const technik = mit("div", "pillen",
      pill(m.version ? App.t("leitstand.version", { version: m.version }) : App.t("leitstand.version_unbekannt"),
        m.probleme.includes("version_alt") ? "rot" : "grau", m.probleme.includes("version_alt") ? "!" : ""),
      Mitglied.ampelPill((m.einrichtung && m.einrichtung.ampel) || "grau", App.t("mitglied.einrichtung")));
    const zeile = (label, wert) => mit("div", "", el("span", "label", label), el("span", "", wert));
    const zeilen = mit("div", "mk-zeilen",
      zeile(App.t("mitglied.rolle"), Mitglied.rolleVon(m)),
      zeile(App.t("leitstand.letzter_kampf"), Mitglied.letzterKampf(m.letzter_kampf)),
      zeile(App.t("leitstand.zuletzt_aktiv"), Mitglied.zuletztAktiv(m)));
    const probleme = m.probleme.length ? mit("div", "pillen", ...m.probleme.map(problemPill)) : null;
    // Die Probleme tragen Zeichen und Wort; ein farbiger Rand allein sagte nichts (nie nur Farbe).
    const k = mit("article", "mitglied-karte anim", kopf, technik, zeilen, probleme);
    const fuss = mit("div", "mk-fuss");
    if (m.status === "wartet") {
      const frei = knopf(App.t("leitstand.freischalten"), (e) => { e.stopPropagation(); freischalten(m, frei); }, true);
      fuss.append(frei, el("span", "klein", App.t("leitstand.wartet_seit", { zeit: Mitglied.zeitText(m.erstellt) })));
    }
    fuss.append(Hilfe.knopfFuer(m), el("span", "mk-details", `${App.t("leitstand.details")} ›`));
    k.append(fuss);
    k.tabIndex = 0;
    k.setAttribute("role", "button");
    k.setAttribute("aria-label", App.t("leitstand.oeffnen", { name: m.name }));
    const oeffnen = () => App.oeffnen("admin_mitglied", { id: m.id });
    k.addEventListener("click", oeffnen);
    k.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); oeffnen(); } });
    return k;
  }

  function chips() {
    return mit("div", "chips", ...FILTER.flatMap((f) => {
      const anzahl = daten.mitglieder.filter(passt[f]).length;
      const c = el("div", `chip${f === filter ? " an" : ""}`, `${App.t(`leitstand.filter.${f}`)} ${anzahl}`);
      // "Braucht Hilfe" sagt nicht, was zaehlt: das "?" steht direkt im Chip. Ein Klick darauf oeffnet nur die
      // Erklaerung (shell.js haelt ihn an), ein Klick auf den Rest des Chips filtert.
      if (f === "probleme") c.append(" ", Dom.begriff("handlungsbedarf", ""));
      c.tabIndex = 0;
      c.setAttribute("role", "button");
      c.dataset.filter = f;
      const waehlen = () => { filter = f; gitterZeichnen(); };
      c.addEventListener("click", waehlen);
      c.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); waehlen(); } });
      return [c];
    }));
  }

  /** Feld Raidbeginn: automatisch (erster eigener Raid-Kampf heute) oder von Hand. */
  function raidbeginn() {
    // Textfeld statt type="time": das Zeitfeld des WebView2 folgt der Windows-Sprache und zeigte "--:-- --" (12 Stunden).
    const eingabe = el("input");
    eingabe.type = "text";
    eingabe.inputMode = "numeric";
    eingabe.maxLength = 5;
    eingabe.placeholder = App.t("leitstand.raidbeginn_beispiel");
    eingabe.id = "ls-raidbeginn";
    // Immer "20:00" (24 Stunden), in jeder Sprache: so liest die Eingabe sie auch zurueck.
    if (daten.raidbeginn) eingabe.value = App.datum(daten.raidbeginn, { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
    const falsch = el("div", "klein ls-raidbeginn-falsch", App.t("leitstand.raidbeginn_falsch"));
    falsch.hidden = true;
    eingabe.addEventListener("change", async () => {
      const wert = eingabe.value.trim();
      const gueltig = wert === "" || /^([01]?\d|2[0-3]):[0-5]\d$/.test(wert);
      falsch.hidden = gueltig;
      if (!gueltig) return;
      await App.api("admin_raidbeginn", wert || null);
      neuZeichnen(true);
    });
    const auto = knopf(App.t("leitstand.raidbeginn_auto"), async () => { await App.api("admin_raidbeginn", null); neuZeichnen(true); });
    auto.hidden = daten.raidbeginn_quelle !== "hand";
    const label = el("label", "label", App.t("leitstand.raidbeginn"));
    label.htmlFor = eingabe.id;
    return mit("div", "feld", label,
      el("div", "klein", App.t("leitstand.raidbeginn_warnung", { minuten: daten.raid_puffer_min })),
      mit("div", "ls-raidbeginn", eingabe, auto),
      falsch,
      el("div", "klein", App.t(`leitstand.raidbeginn_${daten.raidbeginn_quelle}`)));
  }

  /**
   * Aktive Gilden mit ihrer Art; "ohne Bot" heisst Neuanmeldung bei Discord nach einer Frist. Namen sind fremde
   * Eingabe (nur Text). Ohne Gilden (aelterer Server) nichts.
   */
  function gilden() {
    if (!daten.gilden || !daten.gilden.length) return null;
    const tipp = App.t("leitstand.gilde_ohne_bot_tipp", { tage: daten.ohne_bot_tage ?? "?" });
    // Text statt Pills: Gildennamen sind beliebig lang, Pills tragen hoechstens drei Woerter.
    const zeile = el("p", "ls-gilden", daten.gilden
      .map((g) => (g.ohne_bot ? App.t("leitstand.gilde_ohne_bot", { name: g.name }) : g.name)).join(" · "));
    if (daten.gilden.some((g) => g.ohne_bot)) zeile.title = tipp;
    return mit("div", "feld", el("div", "label", App.t("leitstand.gilden")), zeile);
  }

  /* ---------- Anmeldung ohne Gilde ---------- */

  /**
   * "Geschlossen" gilt nur fuer neue Anmeldungen; wer schon ohne Gilde dabei ist, bleibt es. Die Antwort des Servers
   * ist der neue Stand.
   */
  function ohneGildeKarte(stand) {
    const t = (s, w) => App.t(`leitstand.og.${s}`, w);
    const meldung = el("p", "zugang-meldung");
    meldung.hidden = true;
    meldung.setAttribute("role", "alert");
    const zahl = el("p", "klein", t(stand.konten === 1 ? "konten_1" : "konten_n", { n: App.zahl(stand.konten) }));
    const wahl = mit("div", "chips og-schalter");
    wahl.setAttribute("role", "group");
    wahl.setAttribute("aria-label", t("titel"));
    const setzen = async (offen) => {
      if (offen === stand.offen) return;
      wahl.querySelectorAll("button").forEach((b) => { b.disabled = true; });
      const neu = await App.api("admin_ohne_gilde", offen);
      if (!neu || neu.fehler) {
        meldung.hidden = false;
        meldung.textContent = Darstellung.fehlerText(neu ? neu.fehler : "unerwartet");
        wahl.querySelectorAll("button").forEach((b) => { b.disabled = false; });
        return;
      }
      document.getElementById("ls-ohne-gilde").replaceWith(ohneGildeKarte(neu));
    };
    for (const offen of [true, false]) {
      // Haken, damit nicht nur die Farbe die Auswahl zeigt.
      const chip = el("button", `chip${stand.offen === offen ? " an" : ""}`, `${stand.offen === offen ? "\u2713 " : ""}${t(offen ? "offen" : "zu")}`);
      chip.type = "button";
      chip.setAttribute("aria-pressed", String(stand.offen === offen));
      chip.addEventListener("click", () => setzen(offen));
      wahl.append(chip);
    }
    const k = karte(t("titel"), el("p", "klein", t("text")), wahl, zahl, meldung);
    k.id = "ls-ohne-gilde";
    return k;
  }

  /* ---------- Gilden ---------- */

  const KONTO_RECHTE = ["hilfe_tickets"]; // gelten fuer das Konto, nicht fuer eine Gilde
  let offenesRecht = null; // "gilde:mitglied", dessen Rechte im Admin-Reiter aufgeklappt sind
  const offeneGilden = new Set(); // aufgeklappte Gilden, bleiben nach dem Neuzeichnen offen
  const GILDE_STATUS = { zugestimmt: ["gelb", "!"], aktiv: ["gruen", "✓"], pausiert: ["grau", "‖"], beendet: ["rot", "×"] };

  /** Offene Antraege oben, darunter jede Gilde mit Status und App-Nutzern. Namen kommen von Discord: nur als Text. */
  function gildenKarte(u, erledigt = null) {
    const meldung = el("p", "zugang-meldung");
    meldung.hidden = true;
    meldung.setAttribute("role", "alert");
    const karteEl = karte(App.t("leitstand.gl.titel"), el("p", "klein", App.t("leitstand.gl.unter")),
      erledigt ? el("p", "gl-erledigt", `✓ ${erledigt}`) : null);
    karteEl.id = "ls-gildenliste";
    // `fertig`: Rueckmeldung nach der Aktion, sonst sieht man nach "Ablehnen" nur eine Gilde weniger.
    const aktion = async (knopfEl, fertig, name, ...werte) => {
      knopfEl.disabled = true;
      const neu = await App.api(name, ...werte);
      if (neu.fehler) {
        meldung.hidden = false;
        meldung.textContent = Darstellung.fehlerText(neu.fehler);
        knopfEl.disabled = false;
        return;
      }
      karteEl.replaceWith(gildenKarte({ ...neu, an: u.an }, fertig));
    };
    if (u.antraege.length) {
      karteEl.append(el("h3", "gl-ueber", App.t("leitstand.gl.antraege")),
        ...u.antraege.map((a) => {
          const loeschen = knopf(App.t("leitstand.gl.antrag_loeschen"),
            () => aktion(loeschen, App.t("leitstand.gl.fertig_geloescht", { name: a.server }), "admin_antrag_loeschen", a.id));
          return mit("div", "gl-zeile",
            mit("div", "gl-text", el("strong", "", a.server),
              el("div", "klein", App.t("leitstand.gl.antrag_text", { name: a.anfragender, datum: Darstellung.tag(a.erstellt), bis: Darstellung.tag(a.link_ablauf) }))),
            loeschen);
        }));
    }
    // Nach dem Speichern die Uebersicht neu holen; das offene Feld bleibt offen.
    const rechtSpeichern = async (knopfEl, gilde, m, recht, an, bis, grund) => {
      knopfEl.disabled = true;
      const antwort = await App.api("admin_recht", m.id, KONTO_RECHTE.includes(recht) ? null : gilde.id, recht, an, bis, grund);
      const neu = antwort.fehler ? antwort : await App.api("admin_gilden");
      if (neu.fehler) {
        meldung.hidden = false;
        meldung.textContent = Darstellung.fehlerText(neu.fehler);
        knopfEl.disabled = false;
        return;
      }
      karteEl.replaceWith(gildenKarte({ ...neu, an: u.an }, App.t(an ? "leitstand.gl.fertig_recht_an" : "leitstand.gl.fertig_recht_aus",
        { recht: Rechte.name(recht), name: m.name })));
    };
    karteEl.append(...u.gilden.map((g) => gildeBlock(g, aktion, u, rechtSpeichern)), meldung);
    return karteEl;
  }

  /** "Ohne Bot" mit derselben Erklaerung wie im Leitstand. */
  function ohneBot() {
    const p = pill(App.t("leitstand.gl.ohne_bot"), "grau");
    p.title = App.t("leitstand.gilde_ohne_bot_tipp", { tage: (daten && daten.ohne_bot_tage) ?? "?" });
    return p;
  }

  /**
   * Pflichtfeld "Grund" in der Rueckfrage zu Pausieren und Beenden (DSA Art. 17): Mitglieder und Discord-Admin lesen
   * ihn in Glocke und Nachricht. `los` bleibt gesperrt, bis ein Grund dasteht.
   */
  function grundFeld(g, art, los, grenzen) {
    const eingabe = el("input");
    eingabe.id = `gl-grund-${art}-${g.id}`;
    eingabe.maxLength = grenzen.grund_max || 200;
    eingabe.placeholder = App.t("leitstand.gl.grund_beispiel");
    const label = el("label", "label", App.t("leitstand.gl.grund"));
    label.htmlFor = eingabe.id;
    los.disabled = true;
    eingabe.addEventListener("input", () => { los.disabled = !eingabe.value.trim(); });
    setTimeout(() => eingabe.focus(), 0);
    return { eingabe, feld: mit("div", "feld breit", label, eingabe) };
  }

  /** Gilde pausieren (nicht die Heimat) oder fortsetzen; eine pausierte Gilde endet nach 30 Tagen (Rueckfrage). */
  function pauseKnopf(g, block, aktion, grenzen) {
    if (g.heimat || !["aktiv", "pausiert"].includes(g.status)) return null;
    if (g.status === "pausiert") {
      const weiter = knopf(App.t("leitstand.gl.fortsetzen"),
        () => aktion(weiter, App.t("leitstand.gl.fertig_fortgesetzt", { name: g.name }), "admin_gilde_pause", g.id, false), true);
      return weiter;
    }
    const pause = knopf(App.t("leitstand.gl.pausieren"), () => {
      if (block.querySelector(".gl-ablehnen")) return;
      const los = knopf(App.t("leitstand.gl.pausieren_ja"),
        () => aktion(los, App.t("leitstand.gl.fertig_pausiert", { name: g.name }), "admin_gilde_pause", g.id, true, grund.eingabe.value.trim()));
      los.classList.add("gefahr");
      const grund = grundFeld(g, "pause", los, grenzen);
      const frage = mit("div", "gl-ablehnen", el("p", "konto-warnung", App.t("leitstand.gl.pausieren_hinweis", { name: g.name })),
        grund.feld, mit("div", "knoepfe", los, knopf(App.t("konto.abbrechen"), () => frage.remove())));
      block.append(frage);
    });
    return pause;
  }

  /**
   * Gilde beenden (nicht die Heimat): zweistufig wie "Ablehnen", die Rueckfrage nennt, was der Server sofort loescht.
   * Eine offene Rueckfrage zum Pausieren weicht ihr, damit immer nur eine gefaehrliche Frage offen ist.
   */
  function beendenKnopf(g, block, aktion, grenzen) {
    if (g.heimat || !["aktiv", "pausiert"].includes(g.status)) return null;
    const beenden = knopf(App.t("leitstand.gl.beenden"), () => {
      if (block.querySelector(".gl-beenden")) return;
      block.querySelector(".gl-ablehnen")?.remove();
      const los = knopf(App.t("leitstand.gl.beenden_ja"),
        () => aktion(los, App.t("leitstand.gl.fertig_beendet", { name: g.name }), "admin_gilde_beenden", g.id, grund.eingabe.value.trim()));
      los.classList.add("gefahr");
      const grund = grundFeld(g, "beenden", los, grenzen);
      const frage = mit("div", "gl-ablehnen gl-beenden", el("p", "konto-warnung", App.t("leitstand.gl.beenden_hinweis", { name: g.name })),
        grund.feld, mit("div", "knoepfe", los, knopf(App.t("konto.abbrechen"), () => frage.remove())));
      // Direkt unter die Knopfreihe, nicht ans Ende: dort laege die Frage unter der ganzen Mitgliederliste.
      beenden.closest(".knoepfe").after(frage);
    });
    beenden.classList.add("gefahr");
    return beenden;
  }

  /** Nachricht des Betreibers an alle Mitglieder einer Gilde (landet in ihrer Glocke). */
  function nachrichtFeld(g, grenzen) {
    const feld = el("input", "gl-nachricht");
    feld.id = `gl-nachricht-${g.id}`;
    feld.maxLength = grenzen.nachricht_max || 400;
    feld.placeholder = App.t("leitstand.gl.nachricht_beispiel");
    const label = el("label", "label", App.t("leitstand.gl.nachricht_label"));
    label.htmlFor = feld.id;
    const rueck = el("span", "klein");
    const senden = knopf(App.t("leitstand.gl.nachricht_senden"), async () => {
      senden.disabled = true;
      const antwort = await App.api("admin_nachricht", feld.value, null, g.id);
      senden.disabled = false;
      rueck.textContent = antwort.fehler ? Darstellung.fehlerText(antwort.fehler) : `✓ ${App.t("gilde.nachricht_fertig", { n: antwort.empfaenger })}`;
      if (!antwort.fehler) feld.value = "";
    });
    return mit("div", "steuerleiste gl-nachricht-zeile", mit("div", "feld breit", label, feld), senden, rueck);
  }

  function gildeBlock(g, aktion, u, rechtSpeichern) {
    const [farbe, zeichen] = GILDE_STATUS[g.status] || GILDE_STATUS.aktiv;
    const kopf = mit("summary", "gl-kopf", el("strong", "gl-name", g.name),
      pill(App.t(`leitstand.gl.status.${g.status}`), farbe, zeichen),
      g.ohne_bot ? ohneBot() : null,
      el("span", "klein", App.t("leitstand.gl.anzahl", { n: g.mitglieder.length })));
    const block = mit("details", "gl-gilde", kopf);
    // Was wartet, ist offen; aktive Gilden bleiben zu, damit die Liste kurz bleibt.
    // Wer eine Gilde aufklappt, findet sie nach einer Aktion (Rechte, Nachricht) wieder offen vor.
    block.open = g.status === "zugestimmt" || offeneGilden.has(g.id);
    block.addEventListener("toggle", () => (block.open ? offeneGilden.add(g.id) : offeneGilden.delete(g.id)));
    const z = g.zustimmung;
    if (z) {
      block.append(el("p", "klein", App.t("leitstand.gl.zustimmung", {
        von: z.von, datum: Darstellung.tag(z.am), nachweis: App.t(`leitstand.gl.nachweis.${z.nachweis}`),
        anfragender: z.anfragender || "–", verwalter: z.verwalter,
      })));
    }
    if (g.status === "zugestimmt") {
      const ja = knopf(App.t("leitstand.gl.bestaetigen"),
        () => aktion(ja, App.t("leitstand.gl.fertig_bestaetigt", { name: g.name }), "admin_gilde_entscheiden", g.id, true), true);
      const nein = knopf(App.t("leitstand.gl.ablehnen"), () => {
        if (block.querySelector(".gl-ablehnen")) return;
        const los = knopf(App.t("leitstand.gl.ablehnen_ja"),
          () => aktion(los, App.t("leitstand.gl.fertig_abgelehnt", { name: g.name }), "admin_gilde_entscheiden", g.id, false));
        los.classList.add("gefahr");
        block.append(mit("div", "gl-ablehnen", el("p", "konto-warnung", App.t("leitstand.gl.ablehnen_hinweis", { name: g.name })),
          mit("div", "knoepfe", los, knopf(App.t("konto.abbrechen"), () => block.querySelector(".gl-ablehnen").remove()))));
      });
      block.append(el("p", "klein", App.t("leitstand.gl.bestaetigen_hinweis")), mit("div", "knoepfe", ja, nein));
    }
    const steuer = pauseKnopf(g, block, aktion, u.grenzen || {});
    const ende = beendenKnopf(g, block, aktion, u.grenzen || {});
    // Termine der Gilde absagen oder loeschen, nur mit Grund; der Knopf steht neben "Pausieren".
    const termine = ["aktiv", "pausiert"].includes(g.status) ? TermineVerwalten.aufklappen(g) : null;
    if (steuer || termine) block.append(mit("div", "knoepfe", steuer, termine && termine.knopf, ende));
    if (termine) block.append(termine.platz);
    if (g.status === "pausiert") block.append(el("p", "konto-warnung", App.t("leitstand.gl.pausiert_hinweis")));
    if (!g.mitglieder.length) {
      block.append(el("p", "klein", App.t("leitstand.gl.keine_mitglieder")));
      return block;
    }
    const zeilen = [];
    for (const m of g.mitglieder) {
      // Kontoweite Pausen (Hilfe-Tickets) gelten in jeder Gilde der Person.
      const pausen = { ...m.pausen, ...((u.konto_pausen || {})[m.id] || {}) };
      const schluessel = `${g.id}:${m.id}`;
      const auf = offenesRecht === schluessel;
      const rechteKnopf = knopf(App.t(auf ? "gilde.rechte_zu" : "gilde.rechte"), () => {
        offenesRecht = auf ? null : schluessel;
        block.replaceWith(gildeBlock(g, aktion, u, rechtSpeichern));
      });
      rechteKnopf.setAttribute("aria-expanded", String(auf));
      zeilen.push(mit("tr", "", el("td", "", m.name), el("td", "", Mitglied.rolleText(m.rolle)),
        mit("td", "", Mitglied.statusPill(m.status)), el("td", "", Darstellung.tag(m.seit)),
        mit("td", "", mit("div", "gilde-pausen", ...Rechte.pills(pausen))), mit("td", "", m.status === "frei" ? rechteKnopf : null)));
      if (auf) {
        const person = { ...m, pausen };
        const zelle = mit("td", "", Rechte.haken(person, u.rechte || [], (k, recht, an, bis, grund) => rechtSpeichern(k, g, m, recht, an, bis, grund),
          (u.grenzen || {}).grund_max || 200, () => false));
        zelle.colSpan = 6;
        zeilen.push(mit("tr", "gilde-rechte-zeile", zelle));
      }
    }
    const titel = mit("tr", "", ...["name", "rolle", "status", "seit", "rechte", "aktion"].map((s) => el("th", "", App.t(`leitstand.gl.spalte.${s}`))));
    block.append(mit("div", "quer", mit("table", "tabelle dicht gl-tabelle", mit("thead", "", titel), mit("tbody", "", ...zeilen))));
    if (g.status === "aktiv") block.append(nachrichtFeld(g, u.grenzen || {}));
    return block;
  }

  function gitterZeichnen() {
    const steuer = document.getElementById("ls-steuer");
    const gitter = document.getElementById("ls-gitter");
    if (!steuer || !gitter || !daten) return;
    steuer.replaceChildren(mit("div", "steuerleiste", mit("div", "feld", el("div", "label", App.t("leitstand.zeigen")), chips()), raidbeginn(), gilden()));
    const liste = daten.mitglieder.filter(passt[filter]);
    if (!liste.length) {
      gitter.replaceChildren(el("p", "leer", App.t(daten.mitglieder.length ? "leitstand.leer_filter" : "leitstand.leer")));
    } else {
      // Die Reihenfolge kommt aus Python (leitstand.py: Hilfe, wartet, Probleme, online, Rest).
      const jetzt = liste.filter(brauchtDich);
      const rest = liste.filter((m) => !brauchtDich(m));
      const gruppe = (titel, text, karten) => (karten.length ? [
        mit("div", "ls-gruppe", el("h2", "", titel), text ? el("span", "klein", text) : null),
        mit("div", "mitglieder-gitter", ...karten.map(mitgliedKarte)),
      ] : []);
      gitter.replaceChildren(
        ...gruppe(App.t("leitstand.gruppe_jetzt"), App.t("leitstand.gruppe_jetzt_text"), jetzt),
        ...(jetzt.length ? gruppe(App.t("leitstand.gruppe_rest"), null, rest) : rest.length ? [mit("div", "mitglieder-gitter", ...rest.map(mitgliedKarte))] : []),
      );
    }
    const live = document.getElementById("ls-live");
    if (live) live.replaceChildren(pill(App.t(daten.live ? "leitstand.live_an" : "leitstand.live_aus"), daten.live ? "gruen" : "gelb", daten.live ? "●" : "!"));
  }

  /** Fragt nach Aenderungen; `erzwingen` zeichnet auch ohne Aenderung neu (nach eigener Aktion). */
  async function neuZeichnen(erzwingen = false) {
    const neu = await App.api("admin_leitstand", erzwingen ? null : stand);
    if (!neu || neu.fehler) return;
    daten = neu;
    stand = neu.stand;
    gitterZeichnen();
  }

  function stoppen() {
    if (zeitgeber) {
      clearInterval(zeitgeber);
      zeitgeber = null;
      App.api("admin_abo", false);
    }
  }

  // Leitstand verlassen: Abo und Abfrage beenden (das Detail gehoert noch dazu).
  App.beiAnsicht(({ seite }) => { if (seite.id !== "admin" && seite.id !== "admin_mitglied") stoppen(); });

  App.seite({
    id: "admin",
    titelSchluessel: "nav.admin",
    icon: "admin",
    menue: false, // coach.js schaltet den Reiter nur fuer Admins ein
    async laden() {
      const abo = await App.api("admin_abo", true);
      if (abo.fehler) return abo;
      const [neu, fragen, gildenliste, ohneGilde] = await Promise.all([
        App.api("admin_leitstand", null), Hilfe.ticketTeam() ? App.api("tickets", true) : null, App.api("admin_gilden"),
        App.api("admin_ohne_gilde"),
      ]);
      if (!neu.fehler) stand = neu.stand;
      // Ein aelterer Server kennt die Liste nicht (Fehler): dann fehlt die Karte. Der Schalter ohne Gilde fehlt bei
      // einem Server vor Schema 16.
      return neu.fehler ? neu : {
        ...neu, fragen, gildenliste: gildenliste.fehler ? null : gildenliste,
        ohneGilde: ohneGilde.fehler ? null : ohneGilde,
      };
    },
    zeichnen(ziel, seite, d) {
      ziel.innerHTML = App.titelzeile(App.t("nav.admin"), App.t("leitstand.unter"), '<span id="ls-live"></span>');
      if (d.fehler) {
        ziel.append(el("section", "karte fehler", Darstellung.fehlerText(d.fehler)));
        return;
      }
      Meldungen.knopf(ziel.querySelector(".titelzeile .rechts"), "ls-meldungen");
      daten = d;
      const steuer = el("section", "karte anim");
      steuer.id = "ls-steuer";
      const gitter = el("div", "ls-gruppen");
      gitter.id = "ls-gitter";
      const fragen = d.fragen ? Hilfe.ticketListe(App.t("hilfe.team_titel"), d.fragen, true, App.t("hilfe.team_leer")) : null;
      if (fragen) fragen.id = "ls-fragen";
      ziel.append(...[steuer, fragen, d.gildenliste ? gildenKarte(d.gildenliste) : null,
        d.ohneGilde ? ohneGildeKarte(d.ohneGilde) : null, gitter].filter(Boolean));
      gitterZeichnen();
      if (!zeitgeber) zeitgeber = setInterval(() => neuZeichnen(), d.abfrage_ms || 1000);
    },
  });

  /* ---------- Detail eines Mitglieds ---------- */

  function aktionen(d) {
    const meldung = el("p", "zugang-meldung");
    meldung.hidden = true;
    meldung.setAttribute("role", "alert");
    const aendern = async (aenderung, knopfEl) => {
      knopfEl.disabled = true;
      const antwort = await App.api("admin_mitglied_aendern", d.id, aenderung);
      if (antwort.fehler) {
        meldung.hidden = false;
        meldung.textContent = Darstellung.fehlerText(antwort.fehler);
        knopfEl.disabled = false;
        return;
      }
      App.aktualisieren();
    };
    const rolle = el("select");
    rolle.id = "lm-rolle";
    // Ein bestehender Admin steht als gesperrte Wahl da; herabstufen geht, ernennen nicht.
    for (const r of d.rolle === "admin" ? [...ROLLEN, "admin"] : ROLLEN) {
      const o = el("option", "", Mitglied.rolleText(r));
      o.value = r;
      o.selected = r === d.rolle;
      o.disabled = r === "admin";
      rolle.append(o);
    }
    const rolleLabel = el("label", "label", App.t("leitstand.rolle"));
    rolleLabel.htmlFor = rolle.id;
    const zeile = mit("div", "steuerleiste");
    if (d.status === "wartet") {
      const frei = knopf(App.t("leitstand.freischalten"), () => aendern({ status: "frei", rolle: rolle.value }, frei), true);
      zeile.append(mit("div", "feld", rolleLabel, rolle), frei);
    } else if (d.status === "gesperrt") {
      const ent = knopf(App.t("leitstand.entsperren"), () => aendern({ status: "frei" }, ent), true);
      zeile.append(ent);
    } else {
      const speichern = knopf(App.t("leitstand.rolle_speichern"), () => (rolle.value === d.rolle ? null : aendern({ rolle: rolle.value }, speichern)));
      const sperren = knopf(App.t("leitstand.sperren"), () => sperrFormular(d, karteEl, aendern));
      sperren.classList.add("gefahr");
      zeile.append(mit("div", "feld", rolleLabel, rolle), speichern, sperren, Hilfe.knopfFuer(d));
    }
    // Auskunft fuer ein Mitglied, das per Mail fragt; Python fragt nach dem Ort.
    const auskunft = knopf(App.t("leitstand.auskunft"), async () => {
      const antwort = await App.api("admin_export", d.id);
      if (antwort.ok === false) return;
      meldung.hidden = false;
      meldung.textContent = antwort.ok ? App.t("konto.export_gespeichert", { datei: antwort.datei })
        : Darstellung.fehlerText(antwort.fehler);
    });
    zeile.append(auskunft);
    const karteEl = karte(App.t("leitstand.aktionen"), zeile, meldung);
    return karteEl;
  }

  /** Sperren mit Pflichtgrund (die Person sieht ihn beim naechsten Anmelden) und freiwilligem Ende. */
  function sperrFormular(d, karteEl, aendern) {
    if (karteEl.querySelector(".sperr-formular")) return;
    const grund = el("input");
    grund.id = "lm-grund";
    grund.maxLength = 200;
    grund.placeholder = App.t("leitstand.sperrgrund_beispiel");
    const bis = el("input");
    bis.id = "lm-bis";
    bis.type = "date";
    const feld = (eingabe, text) => { const l = el("label", "label", text); l.htmlFor = eingabe.id; return mit("div", "feld breit", l, eingabe); };
    const los = knopf(App.t("leitstand.sperren_ja"), () => {
      const ende = bis.value ? new Date(`${bis.value}T23:59:00`).toISOString() : null;
      aendern({ status: "gesperrt", grund: grund.value.trim(), gesperrt_bis: ende }, los);
    }, true);
    los.classList.add("gefahr");
    // Der Knopf nennt das Ende, damit ein leeres Datum nicht versehentlich unbefristet sperrt.
    const beschriften = () => {
      los.textContent = bis.value
        ? App.t("leitstand.sperren_bis_ja", { datum: App.datum(`${bis.value}T12:00:00`) })
        : App.t("leitstand.sperren_ja");
    };
    bis.addEventListener("input", beschriften);
    beschriften();
    // Ohne Grund keine Sperre: die Person erfaehrt ihn (Nutzungsbedingungen, DSA Art. 17), und er ist die Pruefspur.
    los.disabled = true;
    grund.addEventListener("input", () => { los.disabled = !grund.value.trim(); });
    const formular = mit("div", "sperr-formular",
      el("p", "konto-warnung", App.t("leitstand.sperren_hinweis", { name: d.name })),
      mit("div", "steuerleiste", feld(grund, App.t("leitstand.sperrgrund")), feld(bis, App.t("leitstand.sperre_bis")),
        mit("div", "knoepfe", los, knopf(App.t("konto.abbrechen"), () => formular.remove()))));
    karteEl.append(formular);
    grund.focus();
  }

  App.seite({
    id: "admin_mitglied",
    titelSchluessel: "nav.admin",
    icon: "admin",
    menue: false,
    elter: "admin",
    tasten: { escape: () => App.oeffnen("admin") },
    async laden(seite, parameter) {
      const id = parameter && parameter.id;
      const [detail, ereignisse] = await Promise.all([App.api("admin_mitglied", id), App.api("admin_ereignisse", id, 0)]);
      return { id, detail, ereignisse };
    },
    zeichnen(ziel, seite, d) {
      const zurueck = `<button class="knopf" type="button" id="lm-zurueck">${App.th("leitstand.zurueck")}</button>`;
      ziel.innerHTML = App.titelzeile(App.t("leitstand.detail_titel"), App.t("leitstand.detail_unter"), zurueck);
      ziel.querySelector("#lm-zurueck").addEventListener("click", () => App.oeffnen("admin"));
      if (d.detail.fehler) {
        ziel.append(el("section", "karte fehler", Darstellung.fehlerText(d.detail.fehler)));
        return;
      }
      ziel.querySelector(".titelzeile h1").textContent = d.detail.name;
      ziel.append(
        aktionen(d.detail),
        mit("div", "spalten", Mitglied.steckbrief(d.detail, App.t("leitstand.steckbrief_titel")), Mitglied.einrichtung(d.detail)),
        Mitglied.zeitleiste(d.ereignisse, (n) => App.api("admin_ereignisse", d.id, n)),
        Mitglied.hilfesitzungen(d.detail),
      );
    },
  });
})();

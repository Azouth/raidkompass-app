/* Startseite: letzter Kampf mit Noten-Abzeichen, deine Werte, dein Verlauf auf dem Boss, letzte Kaempfe. Ohne
   Kampf der Weg zum Test-Golem; bei genau einem Kampf "Dein erstes Log ist da". */

(() => {
  // Uebung "Test-Golem" der Boss-Guides (konfig/uebungen/test-golem.json): Wegmarke und Anleitung kommen von dort.
  const GOLEM = "test-golem";
  const WEGMARKE = /^\[&[A-Za-z0-9+/=]{4,40}\]$/;
  /** Eine Zeile "Deine Werte": Beschriftung, Spur mit Fuellung und optionaler Marke (nur mit Wert), Wert, Hinweis. */
  function wertZeile({ label, spur, marke, wert, hinweis }) {
    // Ohne Vergleichswert keine leere Spur: ein grauer Balken ohne Fuellung sagt nichts.
    const spurHtml = spur === null || spur === undefined
      ? ""
      : `<div class="spur"><u data-breite="${Math.max(0, Math.min(100, spur)).toFixed(1)}"></u>${marke ? `<s style="left:${marke}%"></s>` : ""}</div>`;
    return `<div class="wert-zeile">
      <div class="wert-label">${label}</div>
      <div>${spurHtml}${hinweis ? `<div class="klein wert-hinweis">${hinweis}</div>` : ""}</div>
      <div class="wert-zahl mono">${wert}</div>
    </div>`;
  }

  /**
   * Karte "Deine Werte" aus den Prozentwerten eines Kampfes; nur die Einordnung steht als Text. Zeilen ohne Wert
   * (allein, ohne Gruppe) fallen weg.
   */
  function werteKarte(w, spielerAnzahl, g, b) {
    const hatBasis = w.gegen_median !== null && w.median_basis !== null;
    const dps = wertZeile({
      label: App.begriff("boss_dps", App.t("werte.boss_dps")),
      spur: hatBasis ? (w.gegen_median / 150) * 100 : null,
      marke: hatBasis ? 66.7 : null,
      wert: `<span data-zahl="${App.esc(w.boss_dps)}">${App.zahl(w.boss_dps)}</span>`,
      hinweis: hatBasis ? `<strong class="einordnung">${Darstellung.dpsEinordnung(w, g)}</strong><br>${Darstellung.dpsBasis(w)}` : "",
    });
    const nurSchaden = w.massstab === "dps" && w.fairer_anteil;
    const anteil = w.squad_anteil === null ? "" : wertZeile({
      label: App.begriff("anteil"),
      spur: w.fairer_anteil ? (w.squad_anteil / (2 * w.fairer_anteil)) * 100 : null,
      marke: nurSchaden ? 50 : null,
      wert: `<span data-zahl="${App.esc(w.squad_anteil)}" data-stellen="1" data-suffix="${App.t("einheit.prozent")}">${Darstellung.prozent(w.squad_anteil, 1)}</span>`,
      hinweis: nurSchaden ? Darstellung.anteilHinweis(w, spielerAnzahl) : "",
    });
    const boon = (schluessel, wert) => (wert === null ? "" : wertZeile({
      label: App.begriff(schluessel, App.t(`werte.${schluessel}`)),
      spur: wert,
      wert: `<span data-zahl="${App.esc(wert)}" data-stellen="0" data-suffix="${App.t("einheit.prozent")}">${Darstellung.prozent(wert)}</span>`,
      hinweis: "",
    }));
    const tode = `<div class="wert-zeile"><div class="wert-label">${App.begriff("down", App.t("werte.downs_tode"))}</div>
      <div></div>
      <div class="wert-zahl">${b ? Darstellung.downsTode(b.downs, b.tode) : "–"}</div></div>`;
    return `<section class="karte anim">
      <div class="karte-titel"><span>${App.th("start.deine_werte")}</span><span class="pill grau">${App.th("start.werte_hinweis")}</span></div>
      ${dps}${anteil}${boon("quickness", w.quickness)}${boon("alacrity", w.alacrity)}${tode}
    </section>`;
  }

  /** Karte "Dein Verlauf auf <Boss>" mit Mini-Diagramm, Knopf zum Noten-Verlauf; die Vergleichszahl ist dieselbe wie bei "Deine Werte". */
  function verlaufKarte(k, w, v) {
    const g = v.grenzen;
    const basis = w.median_basis !== null && w.median_basis !== undefined
      ? `${App.th("start.median_basis", { n: w.median_basis_n })}: ${App.zahl(w.median_basis)}`
      : v.median !== null ? `${App.th("start.median_letzte", { n: g.median_letzte })}: ${App.zahl(v.median)}` : App.th("start.kills_zaehlen", { n: v.anzahl });
    const trend = v.trend ? `<div class="klein">${App.th("start.trend_basis", { k: v.trend.k })}</div>` : "";
    const stand = v.anzahl
      ? `<div class="label">${App.th("start.letzter_wert")}</div>
         <div class="mono verlauf-zahl">${App.zahl(v.letzter)}</div>
         <div class="klein">${basis}</div>${trend}`
      : `<div class="klein">${App.th(w.massstab === "unklar" ? "start.reihe_rolle_unklar" : w.massstab === null ? "start.reihe_rolle_offen" : "start.reihe_leer")}</div>`;
    // Die Reihe gilt nur fuer eine Rolle (Schaden, Boon-Geber, Heiler); der Titel nennt sie.
    const rolle = ["dps", "support", "heiler"].includes(v.massstab) ? v.massstab : null;
    const titel = rolle ? App.th("start.verlauf_titel_rolle", { boss: k.boss_name, rolle: App.t(`rolle_massstab.${rolle}`) })
      : App.th("start.verlauf_titel", { boss: k.boss_name });
    return `<section class="karte anim">
      <div class="karte-titel"><span>${titel}</span>${Darstellung.trendPill(v.trend, v.anzahl, g.trend_ab)}</div>
      <div class="mini">${Darstellung.diagramm(v)}<div>${stand}</div></div>
      <div style="margin-top:10px"><button class="knopf" data-aktion="verlauf">${App.th("start.verlauf_oeffnen")}</button></div>
    </section>`;
  }

  /** Karte "Letzte Kaempfe" (anklickbare Zeilen). */
  function letzteKarte(letzte) {
    const zeilen = letzte.map((z) => `<tr class="klick" data-kampf="${App.esc(z.id)}" tabindex="0">
      <td class="mono">${Darstellung.datum(z.start_utc)}</td><td>${App.esc(z.boss_name)}</td>
      <td>${Darstellung.ergebnisPill(z.erfolg, false)}</td><td class="mono r">${Darstellung.dauer(z.dauer_ms)}</td></tr>`).join("");
    return `<section class="karte anim">
      <div class="karte-titel"><span>${App.th("start.letzte_titel")}</span></div>
      <table class="tabelle dicht"><tbody>${zeilen}</tbody></table>
    </section>`;
  }

  /** Noten-Abzeichen des letzten Kampfes je Bereich; ohne Bewertung (z. B. Cache fehlt) nichts. */
  function abzeichenZeile(b) {
    const bereiche = b && Array.isArray(b.bereiche) ? b.bereiche.filter((x) => x && x.note) : [];
    if (!bereiche.length) return "";
    return `<div class="start-noten"><div class="label">${App.th("bewertung.start.noten")}</div><div class="start-noten-liste">
      ${bereiche.map((x) => `<span class="start-note"><span class="klein">${App.th(`bewertung.bereich.${x.bereich}`)}</span>${Grafik.abzeichen(x.note)}</span>`).join("")}</div></div>`;
  }

  /**
   * Weg zum Test-Golem als Du-Schritte mit Wegmarke zum Kopieren. Fehlt die Uebung (aeltere Daten), steht der Ort
   * ohne Code da.
   */
  function golemSchritte(golem) {
    const wegmarke = golem
      ? `<div class="knoepfe start-wegmarke"><span class="pill grau mono">${App.esc(golem.code)}</span><button type="button" class="knopf" data-aktion="kopieren">${App.th("start.kopieren")}</button></div>`
      : "";
    return `<ol class="schritte"><li>${App.th("start.leer_schritt1")}</li>
      <li>${golem ? App.th("start.leer_schritt2", { name: golem.name }) : App.th("start.leer_schritt2_ohne")}${wegmarke}</li>
      <li>${App.th("start.leer_schritt3")}</li></ol>
      <div class="knoepfe"><button class="knopf akzent" data-aktion="golem">${App.th("start.golem_anleitung")}</button></div>`;
  }

  /**
   * Leere Startseite. Fehlt der Log-Ordner, stehen "Log-Ordner waehlen" und "Log-Datei waehlen" hier, sonst der Weg
   * zum Test-Golem; darunter immer der Weg zu Raid-Builds.
   */
  function leereSeite(status, golem) {
    const ohneOrdner = status && status.hinweis === "log_ordner_fehlt";
    const inhalt = ohneOrdner ? `<div class="leer-text">${App.th("start.ordner_text")}</div>
      <div class="knoepfe"><button class="knopf akzent" data-aktion="ordner">${App.th("start.ordner_waehlen")}</button>
        <button class="knopf" data-aktion="datei">${App.th("start.datei_waehlen")}</button></div>
      <ol class="schritte">${["ordner_schritt1", "leer_schritt1", "ordner_schritt3"].map((s) => `<li>${App.th(`start.${s}`)}</li>`).join("")}</ol>`
      : golemSchritte(golem);
    return `<section class="karte anim"><div class="karte-titel"><span>${App.th(ohneOrdner ? "start.ordner_titel" : "start.leer_titel")}</span></div>
      ${inhalt}<p class="klein start-meldung" role="status"></p>
      <p class="start-builds">${App.th("start.leer_builds")} <button type="button" class="text-link" data-aktion="builds">${App.th("start.leer_builds_link")}</button></p></section>`;
  }

  /**
   * Kachel "Naechster Termin": Titel, Zeit, eigener Stand. Ohne Termin sehen nur Raid-Leads die Kachel; ohne Gilde
   * oder Server fehlt sie.
   */
  function terminKarte(n) {
    if (!n || n.fehler || (!n.termin && !n.darf_anlegen)) return "";
    const kopf = `<div class="label">${App.th("termine.start.titel")}</div>`;
    if (!n.termin) {
      return `<section class="karte anim tm-start">${kopf}<p class="klein">${App.th("termine.start.keiner")}</p>
        <div class="knoepfe"><button type="button" class="knopf" data-aktion="termin">${App.th("termine.start.anlegen")}</button></div></section>`;
    }
    const t = n.termin;
    const frei = TerminTeile.frei(t).reduce((s, x) => s + x.n, 0);
    const ich = t.ich && ["dabei", "warteliste", "ersatz"].includes(t.ich.status) ? t.ich.status : null;
    const stand = t.status === "laeuft" ? App.th("termine.start.laeuft")
      : ich ? App.th(`termine.start.${ich}`)
        : frei ? App.th("termine.start.offen", { frei }) : App.th("termine.start.voll");
    const relativ = TerminTeile.relativ(t.beginn);
    return `<section class="karte anim tm-start">${kopf}<div class="boss">${App.esc(t.titel)}</div>
      <div class="pillen"><span class="pill">${App.esc(TerminTeile.zeit(t.beginn))}</span>${relativ ? `<span class="pill">${App.esc(relativ)}</span>` : ""}
        <span class="pill ${ich === "dabei" ? "gruen" : "grau"}">${stand}</span></div>
      <div class="knoepfe"><button type="button" class="knopf" data-aktion="termin" data-id="${Number.isInteger(t.id) ? t.id : ""}">${App.th("termine.start.oeffnen")}</button></div></section>`;
  }

  function terminVerdrahten(el) {
    const k = el.querySelector('[data-aktion="termin"]');
    if (k) k.addEventListener("click", () => App.oeffnen("termine", k.dataset.id ? { id: Number(k.dataset.id) } : null));
  }

  /** Knoepfe der leeren Startseite: Ordner oder Datei waehlen, Wegmarke kopieren, Golem-Anleitung oeffnen. */
  function leerVerdrahten(el, golem) {
    const meldung = (text) => { const m = el.querySelector(".start-meldung"); if (m) m.textContent = text; };
    const kopieren = el.querySelector('[data-aktion="kopieren"]');
    if (kopieren && golem) kopieren.addEventListener("click", async () => {
      meldung(App.t((await Dom.kopieren(golem.code)) ? "start.kopiert" : "start.kopier_fehler"));
    });
    const anleitung = el.querySelector('[data-aktion="golem"]');
    if (anleitung) anleitung.addEventListener("click", () => App.oeffnen("guides", { slug: GOLEM }));
    // Neulinge ohne Kampf finden so den Reiter Raid-Builds.
    el.querySelector('[data-aktion="builds"]').addEventListener("click", () => App.oeffnen("builds"));
    const ordner = el.querySelector('[data-aktion="ordner"]');
    if (ordner) ordner.addEventListener("click", async () => {
      const r = await App.api("log_ordner_waehlen");
      if (r.fehler) meldung(Darstellung.fehlerText(r.fehler));
      else if (r.ok) App.aktualisieren();
    });
    const datei = el.querySelector('[data-aktion="datei"]');
    if (datei) datei.addEventListener("click", async () => {
      const r = await App.api("log_datei_waehlen");
      if (r.ok) meldung(App.t(r.status === "fertig" ? "kaempfe.datei_schon" : "kaempfe.datei_ok"));
      else if (r.grund === "kein_log") meldung(App.t("kaempfe.datei_kein_log"));
      else if (r.fehler) meldung(Darstellung.fehlerText(r.fehler));
    });
  }

  /**
   * Ohne Gilde: Karte mit Angeboten und "Meine Gilde anmelden"; sind neue Nutzungsbedingungen offen, steht dort der
   * Weg zur Annahme.
   */
  function ohneGilde(ziel) {
    const k = Bedingungen.hinweisKarte() || Vereinbarung.fehltKarte() || OhneGilde.startKarte();
    if (k && ziel) ziel.append(k);
  }

  /** Erste Wegmarke der Golem-Uebung als {name, code} oder null (fehlt, Fehler, Code passt nicht zum Chat-Link). */
  function golemAus(antwort) {
    const w = antwort && antwort.uebung && Array.isArray(antwort.uebung.wegmarken) ? antwort.uebung.wegmarken[0] : null;
    return w && typeof w.name === "string" && typeof w.code === "string" && WEGMARKE.test(w.code) ? { name: w.name, code: w.code } : null;
  }

  App.seite({
    id: "start",
    titelSchluessel: "nav.start",
    icon: "start",
    aktualisieren: true,
    async laden() {
      const [k, letzte, status, bewertung, termin] = await Promise.all([
        App.api("kampf"), App.api("letzte_kaempfe"), App.api("import_status"), App.api("kampf_bewertung", null, "kurz"),
        App.api("termin_naechster"),
      ]);
      // Wegmarke zum Golem nur, solange noch kein Kampf da ist (erste Wegmarke der Uebung, Code gegen Muster geprueft).
      const golem = k && !k.fehler && !k.kampf ? golemAus(await App.api("guide", GOLEM)) : null;
      return { k, letzte, status, bewertung, golem, termin };
    },
    zeichnen(el, seite, d) {
      if (d.k.fehler) {
        el.innerHTML = App.titelzeile(App.t("nav.start"), App.t("start.unter")) + Darstellung.fehlerKarte(d.k.fehler);
        return;
      }
      const kopf = App.titelzeile(App.t("nav.start"), App.t("start.unter"));
      const oben = Darstellung.hinweisKarte(d.status) + Darstellung.auswertungsKarte(d.status);
      const k = d.k.kampf;
      if (!k) {
        // Ohne Ordner sagt die leere Seite selbst, was fehlt; der rote Hinweis darueber waere doppelt.
        const ohneOrdner = d.status && d.status.hinweis === "log_ordner_fehlt";
        const golem = d.golem ? golemAus({ uebung: { wegmarken: [d.golem] } }) : null;
        el.innerHTML = `${kopf}<div class="gitter">${ohneOrdner ? Darstellung.auswertungsKarte(d.status) : oben}${terminKarte(d.termin)}${leereSeite(d.status, golem)}</div>`;
        leerVerdrahten(el, golem);
        terminVerdrahten(el);
        ohneGilde(el.querySelector(".gitter"));
        return;
      }
      const w = d.k.werte;
      // Nur die Bewertung genau dieses Kampfes zaehlt (zwischen den Aufrufen kann ein neuer eingelesen sein).
      const b = d.bewertung && !d.bewertung.fehler && d.bewertung.kampf_id === k.id ? d.bewertung : null;
      const held = `<section class="karte anim held-karte thema-dunkel">
        <div>
          <div class="label">${App.th(Array.isArray(d.letzte) && d.letzte.length === 1 ? "start.erstes_log" : "start.letzter_kampf")}</div>
          <div class="boss">${App.esc(k.boss_name)}</div>
          <div class="pillen">${Darstellung.ergebnisPill(k.erfolg)}${Darstellung.modusPill(k.modus)}
            <span class="pill">${App.esc(Darstellung.kategorieText(k.kategorie, k.wing))}</span>
            <span class="pill grau">${Darstellung.datum(k.start_utc)}</span></div>
          ${abzeichenZeile(b)}
          <div class="knoepfe"><button class="knopf akzent" data-aktion="auswertung">${App.th("start.auswertung_oeffnen")} <span class="taste">A</span></button>
            <button class="knopf" data-aktion="kaempfe">${App.th("start.alle_kaempfe")}</button></div>
        </div>
        <div class="neben">
          <div><div class="label">${App.th("start.dauer")}</div><div class="wert mono">${Darstellung.dauer(k.dauer_ms)}</div></div>
          ${w ? `<div><div class="label">${App.begriff("spezialisierung", App.t("start.spezialisierung"))}</div><div style="font-size:16px;font-weight:600">${App.esc(w.spezialisierung)}</div></div>` : ""}
        </div>
      </section>`;
      const links = w ? werteKarte(w, k.spieler_anzahl, d.k.grenzen, b) : `<section class="karte anim"><div class="karte-titel"><span>${App.th("start.ohne_werte_titel")}</span></div><div class="klein">${App.th("start.ohne_werte_text")}</div></section>`;
      const verlauf = w && d.k.verlauf ? verlaufKarte(k, w, { ...d.k.verlauf, grenzen: d.k.grenzen }) : "";
      el.innerHTML = `${kopf}${oben ? `<div class="gitter" style="margin-bottom:14px">${oben}</div>` : ""}
        <div class="spalten"><div class="spalte">${held}${links}</div><div class="spalte">${terminKarte(d.termin)}${verlauf}${letzteKarte(d.letzte)}</div></div>`;
      terminVerdrahten(el);
      ohneGilde(el.querySelectorAll(".spalte")[1]);

      const auswertung = () => App.oeffnen("kampf", { kampf_id: k.id });
      el.querySelector('[data-aktion="auswertung"]').addEventListener("click", auswertung);
      el.querySelector('[data-aktion="kaempfe"]').addEventListener("click", () => App.oeffnen("kaempfe"));
      const nachVerlauf = el.querySelector('[data-aktion="verlauf"]');
      if (nachVerlauf) nachVerlauf.addEventListener("click", () => App.oeffnen("verlauf", { boss_id: k.boss_id, spez: w.spezialisierung }));
      el.querySelectorAll("tr[data-kampf]").forEach((zeile) => {
        const gehen = () => App.oeffnen("kampf", { kampf_id: Number(zeile.dataset.kampf) });
        zeile.addEventListener("click", gehen);
        zeile.addEventListener("keydown", (e) => { if (e.key === "Enter") gehen(); });
      });
      seite.tasten = { a: auswertung };
    },
  });
})();

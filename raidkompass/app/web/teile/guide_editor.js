/* Editor der Gruppentaktik, Seitenleiste der Guide-Seite fuer Admins; ob jemand schreiben darf, prueft der Server
   bei jeder Anfrage. Bearbeitet werden nur Texte. Entwurf speichern, fuer alle veroeffentlichen, aeltere Versionen
   laden oder zuruecknehmen. Fremde Texte nur per textContent oder value. */

const GuideEditor = (() => {
  const { el, mit } = Dom;
  const { istObjekt, text } = Grafik;
  const { eigen, liste } = ArenaGrund.pruefen;
  const t = (schluessel, werte) => App.t(`guides.eigen.${schluessel}`, werte);
  const MODI = ["normal", "cm", "lcm"];
  const ARTEN = ["erklaerung", "pov", "rekord"];
  const LISTEN = ["taktik", "cheese", "videos"];
  // Vorschau erst, wenn das Tippen kurz ruht: die Skizze neu zu zeichnen kostet Zeit.
  const VORSCHAU_MS = 250;
  // Ungespeicherte Entwuerfe je Boss (nur im Speicher).
  const offen = new Map();

  const kopie = (wert) => JSON.parse(JSON.stringify(istObjekt(wert) ? wert : {}));

  /** Eintrag ohne leere Felder: Texte getrimmt, Listen ohne leere Zeilen, Zahlen nur ganz. */
  function ohneLeeres(eintrag) {
    const aus = {};
    for (const [feld, wert] of Object.entries(istObjekt(eintrag) ? eintrag : {})) {
      if (typeof wert === "string" && wert.trim()) aus[feld] = wert.trim();
      else if (Array.isArray(wert)) {
        const zeilen = wert.map((z) => text(z).trim()).filter(Boolean);
        if (zeilen.length) aus[feld] = zeilen;
      } else if (Number.isInteger(wert)) aus[feld] = wert;
    }
    return aus;
  }

  /** Entwurf, wie er zum Speichern geht: ohne leere Felder, Rollen, Schritte und Eintraege. */
  function aufraeumen(entwurf) {
    const aus = { format: 1 };
    const schritte = {};
    for (const [schritt, je] of Object.entries(istObjekt(entwurf.schritte) ? entwurf.schritte : {})) {
      const rollen = {};
      for (const [rolle, szene] of Object.entries(istObjekt(je) ? je : {})) {
        const teile = ohneLeeres(szene);
        if (Object.keys(teile).length) rollen[rolle] = teile;
      }
      if (Object.keys(rollen).length) schritte[schritt] = rollen;
    }
    if (Object.keys(schritte).length) aus.schritte = schritte;
    for (const name of LISTEN) {
      const eintraege = liste(entwurf[name]).map(ohneLeeres).filter((e) => Object.keys(e).length);
      if (eintraege.length) aus[name] = eintraege;
    }
    return aus;
  }

  /** "13.12.2026, 20:15" aus der Serverzeit (UTC); Unlesbares bleibt leer. */
  function zeitText(wert) {
    const zeit = new Date(text(wert));
    return Number.isNaN(zeit.getTime()) ? "" : App.datum(zeit, { dateStyle: "medium", timeStyle: "short" });
  }

  function knopf(inhalt, aktion, klasse = "knopf", name = "") {
    const k = el("button", klasse, inhalt);
    k.type = "button";
    if (name) k.dataset.gde = name;
    k.addEventListener("click", aktion);
    return k;
  }

  /** Eingabe mit Beschriftung; `zeilen` > 1 gibt ein mehrzeiliges Feld. */
  function eingabe(beschriftung, wert, maximal, aendern, { zeilen = 1, platzhalter = "", art = "text" } = {}) {
    const feld = el(zeilen > 1 ? "textarea" : "input", "hilfe-feld gde-eingabe");
    if (zeilen > 1) feld.rows = zeilen;
    else feld.type = art;
    if (Number.isInteger(maximal)) feld.maxLength = maximal;
    feld.value = wert === undefined || wert === null ? "" : String(wert);
    feld.placeholder = platzhalter;
    feld.addEventListener("input", () => aendern(feld.value));
    return mit("label", "gde-feld", el("span", "label", beschriftung), feld);
  }

  function auswahl(beschriftung, wert, optionen, aendern) {
    const feld = el("select", "hilfe-feld gde-eingabe");
    for (const [schluessel, anzeige] of optionen) {
      const o = el("option", "", anzeige);
      o.value = schluessel;
      feld.append(o);
    }
    feld.value = optionen.some(([s]) => s === wert) ? wert : optionen[0][0];
    feld.addEventListener("change", () => aendern(feld.value));
    return mit("label", "gde-feld", el("span", "label", beschriftung), feld);
  }

  /**
   * Legt den Editor fuer die Ansicht der Guide-Seite an; `umgebung` liefert `zeichnen()`, `verwaiste()` und
   * `eigenNeu()`.
   */
  function anlegen(ansicht, umgebung) {
    const slug = ansicht.zustand.slug;
    const laengen = eigen(ansicht.regeln, "textlaengen");
    const anzahl = eigen(eigen(ansicht.regeln, "eigen"), "anzahl_max");
    const max = (feld) => (Number.isInteger(eigen(laengen, feld)) ? laengen[feld] : undefined);
    const veroeffentlicht = eigen(eigen(ansicht.daten, "eigen"), "inhalt");
    const ed = {
      element: el("aside", "gde"),
      entwurf: offen.has(slug) ? offen.get(slug) : kopie(veroeffentlicht),
      zustandGeaendert: () => schrittZeichnen(),
      fokus: () => titel.focus(),
    };
    ed.element.setAttribute("aria-label", t("editor_titel"));
    let ungespeichert = offen.has(slug);
    let stand = null;
    let takt = null;

    const titel = el("h2", "gde-titel", t("editor_titel"));
    titel.tabIndex = -1;
    const status = el("div", "gde-status");
    const schrittBox = el("section", "gde-abschnitt");
    const verwaistBox = el("section", "gde-abschnitt");
    const meldung = el("div", "gde-meldung");
    meldung.setAttribute("aria-live", "polite");
    const versionenBox = el("ol", "gde-versionen");

    function geaendert() {
      ungespeichert = true;
      offen.set(slug, ed.entwurf);
      statusZeichnen();
      clearTimeout(takt);
      takt = setTimeout(umgebung.zeichnen, VORSCHAU_MS);
    }

    function melden(inhalt, fehler = false) {
      meldung.className = `gde-meldung${fehler ? " fehler" : ""}`;
      meldung.replaceChildren(...[].concat(inhalt));
    }

    function fehlerMelden(antwort) {
      const zeilen = liste(eigen(antwort, "meldungen")).map((m) => el("li", "", text(m)));
      melden([el("p", "", Darstellung.fehlerText(text(eigen(antwort, "fehler")) || "unerwartet")), zeilen.length ? mit("ul", "", ...zeilen) : null].filter(Boolean), true);
    }

    function statusZeichnen() {
      const aktiv = eigen(stand, "aktiv");
      status.replaceChildren(
        el("span", "", Number.isInteger(aktiv) ? t("status_aktiv", { version: App.zahl(aktiv) }) : t("status_keins")),
        ungespeichert ? Dom.pill(t("ungespeichert"), "gelb", "!") : Dom.pill(t("gespeichert_pill"), "gruen", "✓"));
      zuruecknehmen.disabled = !Number.isInteger(aktiv);
      // Ohne Aenderung gaebe Speichern nur eine doppelte Version.
      speichernKnopf.disabled = !ungespeichert;
    }

    /* ------------------------------------------------ Satz und Notiz fuer den gezeigten Schritt und die Rolle */

    function setzen(schritt, rolle, feld, wert) {
      if (!istObjekt(ed.entwurf.schritte)) ed.entwurf.schritte = {};
      const schritte = ed.entwurf.schritte;
      if (!istObjekt(schritte[schritt])) schritte[schritt] = {};
      if (!istObjekt(schritte[schritt][rolle])) schritte[schritt][rolle] = {};
      schritte[schritt][rolle][feld] = wert;
      geaendert();
    }

    function schrittZeichnen() {
      const { zustand } = ansicht;
      const kopf = el("h3", "", t("abschnitt_schritt"));
      const rolle = ansicht.a.rollen.find((r) => r.id === zustand.rolle);
      if (ansicht.alles) {
        schrittBox.replaceChildren(kopf, el("p", "gde-hinweis", t("alles_hinweis")));
      } else if (!rolle) {
        // Rotationsgruppe ohne Platz (Sprungziel): Saetze gehoeren zu einem Platz, nicht zur Gruppe.
        schrittBox.replaceChildren(kopf, el("p", "gde-hinweis", App.t("guides.rotation_platz_waehlen")));
      } else {
        const schritt = ansicht.schritte.find((s) => text(s.id) === zustand.schritt);
        // Standardsatz der Rolle fertig aus der Ansicht (gekuerzt, Rotationsgruppe aufgeloest).
        const standard = schritt.szenen[zustand.rolle].satz;
        const szene = eigen(eigen(eigen(ed.entwurf, "schritte"), zustand.schritt), zustand.rolle);
        schrittBox.replaceChildren(kopf,
          el("p", "gde-hinweis", t("schritt_rolle", { schritt: text(eigen(schritt, "titel")) || zustand.schritt, rolle: text(rolle.name) || zustand.rolle })),
          eingabe(t("satz"), eigen(szene, "satz"), max("satz"), (v) => setzen(zustand.schritt, zustand.rolle, "satz", v), { zeilen: 3, platzhalter: text(standard) }),
          el("p", "gde-hinweis", t("satz_hinweis")),
          eingabe(t("notiz"), eigen(szene, "notiz"), max("notiz"), (v) => setzen(zustand.schritt, zustand.rolle, "notiz", v), { zeilen: 3 }));
        schrittBox.dataset.gde = "schritt";
      }
      verwaistZeichnen();
    }

    function verwaistZeichnen() {
      const eintraege = umgebung.verwaiste();
      verwaistBox.hidden = !eintraege.length;
      verwaistBox.replaceChildren(el("h3", "", t("verwaist_titel")), el("p", "gde-hinweis", t("verwaist_editor")),
        ...eintraege.map((e) => mit("div", "gde-eintrag",
          el("b", "", t("verwaist_eintrag", { schritt: e.schritt, rolle: e.rolle })),
          ...[e.satz, e.notiz].filter(Boolean).map((x) => el("p", "gde-mehrzeilig", x)),
          knopf(t("entfernen"), () => {
            delete ed.entwurf.schritte[e.schritt][e.rolle];
            geaendert();
            verwaistZeichnen();
          }, "knopf gde-klein"))));
    }

    /* ------------------------------------------------ Listen: Taktik-Punkte, Tricks, Videos */

    function listenAbschnitt(name, neu, felder) {
      const box = el("div", "gde-liste");
      const plus = knopf(t(`neu.${name}`), () => {
        eintraege().push(neu());
        geaendert();
        zeichnen();
        const letzte = box.lastElementChild && box.lastElementChild.querySelector("input, textarea");
        if (letzte) letzte.focus();
      }, "knopf", `neu-${name}`);
      const eintraege = () => {
        if (!Array.isArray(ed.entwurf[name])) ed.entwurf[name] = [];
        return ed.entwurf[name];
      };
      function zeichnen() {
        const alle = eintraege();
        box.replaceChildren(...alle.map((e, i) => {
          if (!istObjekt(e)) alle[i] = {};
          return mit("div", "gde-eintrag", ...felder(alle[i]), knopf(t("entfernen"), () => {
            alle.splice(i, 1);
            geaendert();
            zeichnen();
          }, "knopf gde-klein"));
        }));
        plus.disabled = Number.isInteger(eigen(anzahl, name)) && alle.length >= anzahl[name];
      }
      zeichnen();
      const bereich = mit("section", "gde-abschnitt", el("h3", "", t(`liste.${name}`)), el("p", "gde-hinweis", t(`liste_hinweis.${name}`)), box, plus);
      bereich.dataset.gde = name;
      return { bereich, zeichnen };
    }

    const feldText = (e, feld, beschriftung, optionen = {}) => eingabe(beschriftung, eigen(e, feld), max(feld), (v) => { e[feld] = v; geaendert(); }, optionen);
    const modusWahl = (e, mitAlle) => auswahl(t("modus"), text(eigen(e, "modus")), [...(mitAlle ? [["", t("alle_modi")]] : []), ...MODI.map((m) => [m, App.t(`begriffe.${m}.name`)])], (v) => {
      if (v) e.modus = v;
      else delete e.modus;
      geaendert();
    });

    const taktik = listenAbschnitt("taktik", () => ({ thema: "", text: "" }), (e) => [
      feldText(e, "thema", t("thema")), feldText(e, "text", t("text"), { zeilen: 3 })]);
    const cheese = listenAbschnitt("cheese", () => ({ titel: "", text: "", voraussetzungen: [], rueckfall: "" }), (e) => [
      feldText(e, "titel", t("titel")), feldText(e, "text", t("text"), { zeilen: 3 }),
      eingabe(t("voraussetzungen"), liste(eigen(e, "voraussetzungen")).map(text).join("\n"), undefined, (v) => { e.voraussetzungen = v.split("\n"); geaendert(); }, { zeilen: 3, platzhalter: t("voraussetzungen_platzhalter") }),
      feldText(e, "rueckfall", t("rueckfall"), { zeilen: 2 }), feldText(e, "wer", t("wer")), feldText(e, "risiko", t("risiko"), { zeilen: 2 }),
      modusWahl(e, true)]);
    const videos = listenAbschnitt("videos", () => ({ titel: "", url: "", art: "erklaerung", modus: "normal" }), (e) => [
      feldText(e, "titel", t("titel")), feldText(e, "url", t("url"), { platzhalter: "https://www.youtube.com/watch?v=..." }),
      feldText(e, "kanal", t("kanal")),
      auswahl(t("art"), text(eigen(e, "art")), ARTEN.map((a) => [a, App.t(`guides.video_art.${a}`)]), (v) => { e.art = v; geaendert(); }),
      modusWahl(e, false),
      eingabe(t("zeitmarke"), eigen(e, "zeitmarke_s"), undefined, (v) => {
        const zahl = Number(v);
        if (v !== "" && Number.isInteger(zahl)) e.zeitmarke_s = zahl;
        else delete e.zeitmarke_s;
        geaendert();
      }, { art: "number" }),
      eingabe(t("datum"), eigen(e, "datum"), undefined, (v) => { e.datum = v; geaendert(); }, { art: "date" })]);

    function allesNeu() {
      schrittZeichnen();
      for (const l of [taktik, cheese, videos]) l.zeichnen();
      statusZeichnen();
      umgebung.zeichnen();
    }

    /* ------------------------------------------------ Server: Versionen, Speichern, Veroeffentlichen */

    function beschaeftigt(an) {
      for (const k of ed.element.querySelectorAll(".gde-aktionen button, .gde-versionen button")) k.disabled = an;
      if (!an) statusZeichnen();
    }

    function versionenZeichnen() {
      const versionen = liste(eigen(stand, "versionen")).filter(istObjekt);
      versionenBox.replaceChildren(...versionen.map((v) => {
        const nr = eigen(v, "version");
        if (!Number.isInteger(nr)) return null;
        const zustand = ["entwurf", "aktiv", "alt"].includes(v.status) ? v.status : "entwurf";
        const zeile = mit("li", "gde-version",
          mit("div", "gde-version-kopf", el("b", "", t("version", { version: App.zahl(nr) })), Dom.pill(t(`status.${zustand}`), zustand === "aktiv" ? "gruen" : "grau")),
          el("span", "gde-zeit", [zeitText(eigen(v, "zeit")), text(eigen(v, "autor"))].filter(Boolean).join(" · ")),
          mit("div", "gde-version-knoepfe",
            knopf(t("laden"), () => laden(nr), "knopf gde-klein", `laden-${nr}`),
            zustand === "aktiv" ? null : knopf(zustand === "alt" ? t("zurueck_auf") : t("veroeffentlichen_kurz"), () => veroeffentlichen(nr), "knopf gde-klein", `veroeffentlichen-${nr}`)));
        return zeile;
      }).filter(Boolean));
      if (!versionenBox.children.length) versionenBox.append(el("li", "gde-hinweis", t("keine_versionen")));
    }

    async function aufruf(methode, ...argumente) {
      beschaeftigt(true);
      try {
        return await App.api(methode, ...argumente);
      } finally {
        beschaeftigt(false);
      }
    }

    function standSetzen(antwort) {
      stand = antwort;
      versionenZeichnen();
      statusZeichnen();
    }

    async function versionenLaden() {
      const antwort = await aufruf("guide_editor", slug);
      if (eigen(antwort, "fehler")) return fehlerMelden(antwort);
      standSetzen(antwort);
    }

    async function speichern() {
      const antwort = await aufruf("guide_editor_speichern", slug, aufraeumen(ed.entwurf));
      if (eigen(antwort, "fehler")) {
        fehlerMelden(antwort);
        return null;
      }
      ungespeichert = false;
      offen.delete(slug);
      standSetzen(antwort);
      melden(el("p", "", t("gespeichert", { version: App.zahl(antwort.version) })));
      return antwort.version;
    }

    async function veroeffentlichen(version) {
      const antwort = await aufruf("guide_editor_veroeffentlichen", slug, version);
      if (eigen(antwort, "fehler")) return fehlerMelden(antwort);
      standSetzen(antwort);
      melden(el("p", "", t("veroeffentlicht", { version: App.zahl(version) })));
      await umgebung.eigenNeu();
    }

    async function laden(version) {
      const antwort = await aufruf("guide_editor", slug, version);
      if (eigen(antwort, "fehler")) return fehlerMelden(antwort);
      ed.entwurf = kopie(eigen(antwort, "inhalt"));
      offen.delete(slug);
      ungespeichert = false;
      melden(el("p", "", t("geladen", { version: App.zahl(version) })));
      allesNeu();
    }

    const zuruecknehmen = knopf(t("zuruecknehmen"), async () => {
      const antwort = await aufruf("guide_editor_zuruecknehmen", slug);
      if (eigen(antwort, "fehler")) return fehlerMelden(antwort);
      standSetzen(antwort);
      melden(el("p", "", t("zurueckgenommen")));
      await umgebung.eigenNeu();
    }, "knopf", "zuruecknehmen");

    const speichernKnopf = knopf(t("speichern"), speichern, "knopf", "speichern");
    const aktionen = mit("div", "gde-aktionen",
      speichernKnopf,
      knopf(t("veroeffentlichen"), async () => {
        // Ungespeichertes zuerst als neue Version; sonst die neueste Version.
        const neueste = liste(eigen(stand, "versionen")).map((v) => eigen(v, "version")).find(Number.isInteger);
        const version = ungespeichert || !neueste ? await speichern() : neueste;
        if (version) await veroeffentlichen(version);
      }, "knopf akzent", "veroeffentlichen"),
      zuruecknehmen);

    ed.element.append(
      mit("div", "gde-kopf", titel, knopf(t("schliessen"), () => ansicht.editorUmschalten(), "knopf gde-klein", "schliessen")),
      el("p", "gde-hinweis", t("einleitung")),
      status, aktionen, meldung,
      schrittBox, taktik.bereich, cheese.bereich, videos.bereich, verwaistBox,
      mit("section", "gde-abschnitt", el("h3", "", t("versionen")), el("p", "gde-hinweis", t("versionen_hinweis")), versionenBox));
    if (ungespeichert) melden(el("p", "", t("entwurf_von_vorhin")));
    schrittZeichnen();
    statusZeichnen();
    versionenZeichnen();
    versionenLaden();
    return ed;
  }

  return { anlegen, aufraeumen };
})();

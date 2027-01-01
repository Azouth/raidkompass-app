/* Zeichen-Engine der Boss-Guides, Teil 4: Nordpfeil und Legende einer Szene (Bilder und Texte je Eintrag,
   Reihenfolge, Kurzlegende). Laedt nach arena_teile.js und nutzt dessen Zeichenhilfen (`ArenaTeile.intern`);
   es gelten die Regeln aus arena_grund.js. */

const ArenaLegende = (() => {
  const { el, polar, kreisPfad, vieleckPfad } = ArenaGrund;
  const { eigen, liste, regelText } = ArenaGrund.pruefen;
  const {
    BODEN_FARBE,
    HILFEN,
    KOPF_HOEHE,
    KOPF_SYMBOLE,
    LEGENDE,
    SYMBOLE,
    SYMBOL_ZEICHNUNGEN,
    WICHTIG,
    addGestalt,
    bahnTeile,
    bewegungsSpur,
    blickPfad,
    bodenTeile,
    bossGestalt,
    drehPfeilPfad,
    duBild,
    eingangBild,
    eisbrockenTeile,
    fadenPfad,
    gruppenBild,
    haken,
    hindernis,
    nadelBild,
    offeneSpitze,
    ortSaum,
    portalTeile,
    radial,
    spitze,
    symbolKlasse,
    verbuendetGestalt,
    verlauf,
    zielFahne,
  } = ArenaTeile.intern;
  const t = (schluessel, werte) => App.t(`arena.${schluessel}`, werte);

  /** Nordpfeil in seiner Ecke (`ArenaGrund.nordEcke`). */
  function nordpfeil(lw, ecke) {
    const fs = lw.fs;
    const groesse = Math.max(3, fs * 1.1);
    const x = ecke.endsWith("links") ? groesse + 0.6 : lw.proj.breite - groesse - 0.6;
    const y = ecke.startsWith("oben") ? groesse + 0.6 : lw.proj.hoehe - groesse - fs * 1.3 - 0.6;
    const w = lw.proj.winkel(90);
    const g = el(
      "g",
      { class: "nordpfeil", "data-art": "nordpfeil" },
      el("circle", { cx: x, cy: y, r: groesse, class: "nord-kreis" }),
      el("circle", { cx: x, cy: y, r: groesse * .85, fill: "none", class: "nord-innenring", "stroke-width": .06 }),
    );
    for (const a of [0, 90, 180, 270]) {
      const spitze = polar(x, y, groesse * 1.1, w + a);
      const links = polar(x, y, groesse * .16, w + a - 90);
      const rechts = polar(x, y, groesse * .16, w + a + 90);
      g.append(el("path", { d: vieleckPfad([links, spitze, rechts, [x, y]]), class: a ? "nord-zacke" : "nord-zacke nord-norden", "stroke-width": .1 }));
    }
    g.append(el("circle", { cx: x, cy: y, r: groesse * .14, class: "nord-mitte", "stroke-width": .16 }));
    const n = el("text", { x, y: y + groesse + fs * 0.65, "font-size": fs, "text-anchor": "middle", class: "arena-text nord-text" });
    n.textContent = t("norden");
    g.append(n);
    lw.ebene.texte.append(g);
    hindernis(lw, x, y + fs * 0.6, groesse * 2.2, groesse * 2 + fs * 1.4, g);
  }

  /** Umriss einer Flaeche im Legendenbild (10 x 10) nach ihrer Gestalt ({d, regel}); null ohne eigene Form (Quadrat). */
  function legendenForm(gestalt) {
    if (["kreis", "wechsel"].includes(gestalt)) return { d: kreisPfad(5, 5, 3.9) };
    if (gestalt === "vieleck") return { d: "M2.2 1.6L8.4 2.6 9 7 4.6 9 1 6.2Z" };
    if (gestalt === "ring") return { d: kreisPfad(5, 5, 4.1) + kreisPfad(5, 5, 2.1), regel: "evenodd" };
    if (["kegel", "keile"].includes(gestalt)) return { d: "M5 9.2L1.1 2.4A7.8 7.8 0 0 1 8.9 2.4Z" };
    if (gestalt === "strahl") return { d: "M.5 7L7 .5 9.5 3 3 9.5Z" };
    return null;
  }

  /** Kleines Bild fuer die Legende: dieselben Formen und Muster wie in der Skizze. */
  function legendenBild(lw, schluessel) {
    // 28 px: kleiner waren Muster und Zeichen im Kaestchen kaum zu unterscheiden.
    const svg = el("svg", { viewBox: "0 0 10 10", width: 28, height: 28, class: "legende-bild", "aria-hidden": "true" });
    const defs = el("defs");
    svg.append(defs);
    const ziel = ArenaGrund.musterZiel(defs);
    const flaecheD = "M1 1H9V9H1Z";
    if (schluessel === "sog") {
     svg.append(el("circle", { cx: 5, cy: 5, r: 4, class: "legende-sog", "stroke-width": .65, "stroke-dasharray": ".85 .35" }),
       el("path", { d: "M5 5Q6 3 7 5C8 8 2 9 2.5 4Q3 2 5 2", fill: "none", class: "legende-weiss", "stroke-width": .65 }));
   } else if (schluessel.startsWith("anzeige:")) {
      const art = schluessel.split(":")[1];
      if (["springen", "ausweichen"].includes(art)) {
        // Wie in der Szene: Spur an der Figur unten links, das Zeichen klein darueber.
        svg.append(el("g", { transform: "translate(7 8.2) scale(.62)" }, ...bewegungsSpur(art, 1, 0)),
          duBild(7, 8.2, .55),
          el("g", { transform: "translate(6.6 3.6) scale(.68)" }, ...SYMBOL_ZEICHNUNGEN[art]("", 0)));
      } else if (["flug", "seele", "hochgezogen", "ei"].includes(art)) {
        svg.append(el("path", { d: "M3 5L0 2 3 3 5 1 7 3 10 2 7 5 5 9Z", class: "aura-zeichen" }));
      } else {
        const d = art === "stapel" ? "M2 3H8M2 7H8M4 1L3 9M7 1L6 9" : "M1 3H9V7H1ZM2 5H6";
        svg.append(el("path", { d, fill: "none", class: "legende-weiss", "stroke-width": 1 }));
      }
    } else if (schluessel.startsWith("zustand:")) {
      // Wie das Zustandsbild auf der Karte (ArenaGrund.formZustaende): Stoff oder Farbe, Warnung gestrichelt.
      const [, art, farbe] = schluessel.split(":");
      const stoff = { lava: "lava", sinkt: "wasser", weg: "abgrund" }[art];
      svg.append(el("path", { d: flaecheD, class: stoff ? "zustand-stoff" : `zustand-farbe form-farbe f-${farbe}`, fill: stoff ? ArenaGrund.materialMuster(ziel, stoff) : null,
        "stroke-width": .6, "stroke-dasharray": art === "warnung" ? "1.2 .5" : null }));
    } else if (schluessel.startsWith("material:")) {
      const [, material, farbton, gestalt] = schluessel.split(":");
      const form = legendenForm(gestalt) || { d: material === "feuer" ? "M.5 7L7 .5 9.5 3 3 9.5Z" : material === "magie" ? kreisPfad(5, 5, 4) : flaecheD };
      const d = form.d;
      if (farbton) svg.append(el("path", { d, class: `form-farbe f-${farbton}`, style: "fill-opacity:.9", "fill-rule": form.regel }));
      svg.append(el("path", { d, fill: ArenaGrund.materialMuster(ziel, material, 0, farbton), "stroke-width": .45,
        "fill-rule": form.regel, class: `material-feld material-saum stoff-${material}` }));
      if (material === "feuer" && !legendenForm(gestalt)) svg.append(el("path", { d: "M2 8L8 2", class: "feuer-funke", "stroke-width": 1 }));
    } else if (schluessel.startsWith("farbe:")) {
      // Ohne Gestalt im Schluessel (Farbe ohne Namen): die Form, wenn alle Flaechen dieser Farbe gleich geformt sind.
      const [, f, gestalt, fuellung] = schluessel.split(":");
      const formen = lw.farbFormen?.get(f);
      const { d, regel } = legendenForm(gestalt || (formen?.size === 1 ? [...formen][0] : null)) || { d: flaecheD };
      if (fuellung !== "umriss") {
        svg.append(el("path", { d, class: `legende-farbe f-${f}`, "fill-rule": regel }));
        const m = lw.farben.get(f).muster;
        if (m) svg.append(el("path", { d, fill: ArenaGrund.muster(ziel, m, f), class: "farb-muster", "fill-rule": regel }));
      }
      svg.append(el("path", { d, class: `telegraph-rand${fuellung === "umriss" ? " dick" : ""} f-${f}`, "fill-rule": regel }));
    } else if (schluessel.startsWith("portal:")) {
      svg.append(...portalTeile(5, 5, 4.2), el("circle", { cx: 5, cy: 5, r: 4.2, class: `telegraph-rand f-${schluessel.slice(7)}` }));
    } else if (schluessel === "gefressen") {
      svg.append(...SYMBOL_ZEICHNUNGEN.pilz("f-rot").map((e) => el("g", { transform: "translate(5 5)" }, e)),
        haken(5, 5, 1.15));
    } else if (schluessel === "gefahr" || schluessel === "rand:lava") {
      svg.append(el("path", { d: flaecheD, fill: ArenaGrund.muster(ziel, "gefahr", schluessel === "gefahr" ? "rot" : "orange") }));
      if (schluessel === "gefahr") svg.append(el("path", { d: "M5 2.2L8 7.6H2Z", class: "warn-dreieck" }));
    } else if (schluessel === "sicher") {
      svg.append(el("path", { d: flaecheD, class: "schild" }), el("path", { d: "M2.6 5.2L4.4 7L7.6 3", class: "haken" }));
    } else if (schluessel === "ungefaehr") {
      svg.append(ortSaum(5, 5, 4), el("circle", { cx: 5, cy: 5, r: 2.7, class: "legende-rand" }));
    } else if (schluessel === "waechst" || schluessel === "schrumpft") {
      svg.append(el("circle", { cx: 5, cy: 5, r: 2.2, class: "legende-rand" }), radial(5, 5, 3.7, schluessel === "schrumpft"));
    } else if (schluessel === "wechsel") {
      svg.append(el("circle", { cx: 2.5, cy: 5, r: 2, class: "marker-form" }), el("circle", { cx: 7.5, cy: 5, r: 1.7, class: "wechsel-ring" }));
    } else if (schluessel === "laeuft") {
      svg.append(el("rect", { x: 3, y: 1.5, width: 4, height: 7, class: "legende-rand" }), el("path", { d: `M1.5 5L8.5 5${offeneSpitze([1.5, 5], [8.5, 5])}`, class: "lauf-pfeil" }));
    } else if (schluessel === "dreht") {
      svg.append(el("path", { d: "M5 5L8.4 5", class: "legende-rand" }), el("path", { d: drehPfeilPfad({ x: 5, y: 5 }, 3.4, 0, 1, 200), class: "dreh-pfeil" }));
    } else if (schluessel === "wandert") {
      svg.append(el("circle", { cx: 2, cy: 8, r: 1.6, class: "kugel-kern f-rot" }), el("path", { d: "M3 7L8 2H5M8 2V5", class: "pfeil-linie pfeil-gegner" }));
    } else if (schluessel === "marker") {
      svg.append(el("circle", { cx: 5, cy: 5, r: 3.9, class: "marker-grund" }), el("path", { d: vieleckPfad(Array.from({ length: 10 }, (_, i) => polar(5, 5, i % 2 ? 1.2 : 2.7, 90 + i * 36))), class: "marker-form" }));
    } else if (schluessel === "boss") {
      svg.append(el("g", { transform: "translate(5 5) scale(0.49)" }, ...bossGestalt().teile));
    } else if (schluessel === "verbuendet") {
      svg.append(el("g", { transform: "translate(5 5) scale(0.5)" }, ...verbuendetGestalt().teile));
    } else if (schluessel === "geschosse") {
      svg.append(...[[2.4, 6.6], [5, 3.4], [7.6, 6.6]].map(([cx, cy]) => el("circle", { cx, cy, r: 1.2, class: "geschoss" })));
    } else if (schluessel === "blick") {
      svg.append(el("circle", { cx: 2.4, cy: 5, r: 1.6, class: "du-punkt" }), el("path", { d: "M7 5L9.6 5", class: "blick-linie" }), el("path", { d: blickPfad(2.4, 5, 2.4, 0), class: "blick-pfeil" }));
    } else if (schluessel === "eisbrocken") {
      svg.append(el("g", { transform: "translate(5 8.6) scale(1.6) translate(-5 -8.6)" }, ...eisbrockenTeile(5, 8.6)));
    } else if (schluessel === "breakbar") {
      svg.append(el("rect", { x: 1, y: 3.8, width: 8, height: 2.4, rx: 1.2, class: "breakbar-grund" }), el("rect", { x: 1, y: 3.8, width: 5, height: 2.4, rx: 1.2, class: "breakbar-fuellung" }));
    } else if (schluessel === "gruppe") {
      svg.append(...gruppenBild(5, 5, 1.29));
    } else if (schluessel === "spieler") {
      svg.append(el("circle", { cx: 5, cy: 5, r: 2.6, class: "spieler-punkt" }));
    } else if (schluessel === "flugbahn") {
      svg.append(...bahnTeile("M1 8L9 2", "flug", "gelb"));
    } else if (schluessel === "gefahrenbahn") {
      svg.append(...bahnTeile("M1 8L9 2", "gefahr", "rot"));
    } else if (schluessel === "wegvorschau") {
      svg.append(el("path", { d: "M1.5 8.5L8.5 1.5", class: "pfeil-linie pfeil-laufweg weg-vorschau-linie" }), el("path", { d: "M8.7 1.3L5.9 2.4L7.6 4.1Z", class: "weg-vorschau-spitze" }));
    } else if (schluessel === "du") {
      svg.append(duBild(5, 5, 1.95));
    } else if (schluessel === "ziel") {
      svg.append(...zielFahne(3.8, 8, 2.2));
    } else if (schluessel.startsWith("faden:")) {
      const [, f, bahn] = schluessel.split(":");
      svg.append(...bahnTeile(fadenPfad({ x: 1, y: 8.5 }, { x: 9, y: 1.5 }, 0, bahn), bahn, f));
    } else if (schluessel.startsWith("pfeil")) {
      const art = schluessel === "pfeil" ? "laufweg" : schluessel.slice(6);
      svg.append(el("path", { d: "M1.5 8.5L7.5 2.5", class: `pfeil-linie pfeil-${art}`, "marker-end": spitze(ziel, (n) => `${ziel.vorsatz}-${n}`, art) }));
    } else if (schluessel === "eingang") {
      svg.append(eingangBild("translate(5 6) scale(1.38)"));
    } else if (schluessel === "merkpunkt") {
      svg.append(nadelBild("translate(5 9) scale(1.4)"));
    } else if (schluessel === "ausschnitt") {
      svg.append(el("path", { d: flaecheD, class: "boden-flaeche" }), el("path", { d: "M3 3H7V7H3Z", class: "ausschnitt-rahmen" }));
    } else if (schluessel.startsWith("boden:")) {
      // "hinein" ist ein Teilkreis fuer genau einen Spieler: gleiches Bild, eine Spielermarke statt zwei.
      const [, typ, farbton] = schluessel.split(":");
      const einer = typ === "hinein";
      const art = einer ? "teilen" : typ;
      const f = farbton || BODEN_FARBE[art];
      const hilfe = { verlauf: (a) => verlauf(ziel, a, f), gefahr: () => ArenaGrund.muster(ziel, "gefahr", f), muster: null, saat: 7 };
      // Leuchtender Boden: Strahlen aussen am Rand, darum ein kleinerer Kreis, damit sie im Bild bleiben.
      const r = art === "leuchtend" ? 3 : 3.9;
      svg.append(...bodenTeile(art, { d: kreisPfad(5, 5, r), x: 5, y: 5, r, rund: true }, f, hilfe));
      if (art === "teilen") svg.append(...(einer ? [5] : [3.6, 6.4]).map((cx) => el("circle", { cx, cy: 4.6, r: 0.75, class: "boden-spieler" })));
    } else if (schluessel === "rand:dornen") {
      svg.append(el("path", { d: "M1.5 9L2.5 6L3.5 9ZM4 9L5 6L6 9ZM6.5 9L7.5 6L8.5 9Z", class: "rand-dornen" }));
    } else {
      svg.append(el("path", { d: "M1 6H9V9H1Z", class: "boden-flaeche" }), el("path", { d: "M1 6H9", class: schluessel.replace(":", "-") }));
    }
    return svg;
  }

  /**
   * Bild rechts auf einer Mechanik-Karte, dieselbe Zeichnung wie in Skizze und Legende: ein Symbol (`symbol`, Farbe
   * `farbe`) oder ein Legenden-Zeichen (`legende`). Farben der Legende braucht die Karte nicht, daher ohne Palette.
   */
  /** Gegner-Silhouette in einer Spielfarbe als kleines Legendenbild. */
  function gegnerBild(silhouette, f) {
    const svg = el("svg", { viewBox: "-10 -11 20 20", class: "legende-bild", "aria-hidden": "true" });
    svg.append(...addGestalt(silhouette, /^[a-z]+$/.test(f) ? f : "grau").teile.filter(Boolean));
    return svg;
  }

  /** Verbuendete in ihrer Gestalt als kleines Legendenbild. */
  function verbuendetBild(silhouette) {
    const svg = el("svg", { viewBox: "-10 -11 20 20", class: "legende-bild", "aria-hidden": "true" });
    svg.append(...verbuendetGestalt(silhouette).teile.filter(Boolean));
    return svg;
  }

  function kartenBild(symbol, schluessel, farbe) {
    if (SYMBOLE.includes(symbol)) {
      const oben = KOPF_SYMBOLE.includes(symbol) ? -5 - KOPF_HOEHE : -5;
      const svg = el("svg", { viewBox: `-5 ${oben} 10 10`, class: "legende-bild", "aria-hidden": "true" });
      // Nur ein Wort wie in der Palette (guide.css .f-<name>), nie ein fremder Klassen-Text.
      const eigene = typeof farbe === "string" && /^[a-z]+$/.test(farbe) ? farbe : null;
      svg.append(...SYMBOL_ZEICHNUNGEN[symbol](`symbol-farbe ${symbolKlasse(symbol, eigene, "grau")}`));
      return svg;
    }
    if (!LEGENDE.includes(schluessel) && schluessel !== "marker") return null;
    return legendenBild({ farben: new Map() }, schluessel);
  }

  /** Text eines Legenden-Eintrags; `kurz` (Szene) nimmt das kurze Wort, wo es eins gibt. */
  function legendenText(lw, schluessel, kurz = false) {
    const name = schluessel.replace(":", "_");
    // App.t gibt bei fehlendem Text den Schluessel zurueck: dann gilt der lange Text.
    const kurzText = kurz ? t(`legende_kurz.${name}`) : null;
    if (kurzText && kurzText !== `arena.legende_kurz.${name}`) return kurzText;
    if (!schluessel.startsWith("farbe:")) return t(`legende.${name}`);
    const { wort, muster } = lw.farben.get(schluessel.slice(6));
    return t("legende.farbe", { farbe: wort, muster: t(`muster.${muster}`) });
  }

  /**
   * Legende als DOM: Satz, dann jedes benutzte Zeichen mit Bild und Wort; Farben nur mit Muster, ein blosses Farbwort
   * erklaert nichts. Mit `max` steht der Rest hinter "Weitere Zeichen"; `kurz` (Szene) ohne Satz.
   */
  function legende(lw, arena, satzModus, laengen, max, kurz = false) {
    const kasten_ = document.createElement("div");
    kasten_.className = kurz ? "arena-legende kurz" : "arena-legende";
    const satz = kurz ? "" : regelText(satzModus || eigen(arena, "legende"), "legende", laengen);
    if (satz) {
      const absatz = document.createElement("p");
      absatz.textContent = satz;
      kasten_.append(absatz);
    }
    const farben = [...lw.farben.keys()]
      .filter((f) => lw.legende.has(`farbe:${f}`) && lw.farben.get(f).muster && (!kurz || lw.freieFarben.has(f)))
      .map((f) => `farbe:${f}`);
    const schluessel = [...LEGENDE.filter((s) => lw.legende.has(s)), ...farben];
    const eintrag = (s, bild, inhalt) => {
      const li = document.createElement("li");
      li.dataset.legende = s;
      const teile = lw.legendeTeile.get(s);
      if (teile) li.dataset.teile = [...teile].join(" ");
      if (lw.farbtoene.has(s)) li.dataset.farbton = lw.farbtoene.get(s);
      const wort = document.createElement("span");
      wort.textContent = inhalt;
      li.append(bild, wort);
      return li;
    };
    const eintraege = [];
    // 28 px wie legendenBild: die volle Legende (Skizze) setzt keine Groesse per CSS, ohne Angabe wurden die Figuren bis
    // 150 px hoch. Kurzlegende und Karten setzen ihre Groesse weiter per CSS.
    const figurBild = ({ art, f, silhouette }) => {
      const svg = art === "add" ? gegnerBild(silhouette, f) : art === "verbuendet" ? verbuendetBild(silhouette) : kartenBild(art, null, f);
      svg.setAttribute("width", 28);
      svg.setAttribute("height", 28);
      return svg;
    };
    const symbole = [...lw.symbole].map(([s, e]) => eintrag(s, figurBild(e), e.wort));
    symbole.push(...[...lw.namen].map(([s, { bild, form, wort, text: standard }]) => eintrag(s, form ? ArenaGrund.formBild(lw, form) : legendenBild(lw, bild), wort || t(standard))));
    if (kurz) {
      const figuren = ["boss", "du", "gruppe", "spieler"].filter((s) => schluessel.includes(s));
      eintraege.push(...figuren.map((s) => eintrag(s, legendenBild(lw, s), legendenText(lw, s, true))), ...symbole);
    }
    for (const s of WICHTIG) {
      if (s !== "anzahl") {
        if (schluessel.includes(s) && !(kurz && s === "du")) eintraege.push(eintrag(s, legendenBild(lw, s), legendenText(lw, s, kurz)));
        continue;
      }
      // Anzahl-Pillen: die Pille selbst als Bild, damit "4 Spieler" und "4+ Spieler" genau so aussehen wie in der Skizze.
      const pillen = [...lw.anzahlen].map(([wort, erklaerung]) => {
        const pille = document.createElement("span");
        pille.className = "legende-pille";
        pille.textContent = wort;
        return { wort, erklaerung, pille, teile: lw.legendeTeile.get(`anzahl:${wort}`) };
      });
      if (!kurz || pillen.length < 2) {
        for (const { wort, erklaerung, pille } of pillen) eintraege.push(eintrag(`anzahl:${wort}`, pille, erklaerung));
        continue;
      }
      // Kurzlegende: alle Pillen in einem Eintrag, sonst standen "ab 4x", "ab 2x" und "ab 1x" als drei Eintraege da.
      // Der Player blendet die aus, deren Teile im Schritt fehlen.
      const bild = document.createElement("span");
      bild.className = "legende-pillen";
      for (const { pille, teile } of pillen) {
        if (teile) pille.dataset.teile = [...teile].join(" ");
        bild.append(pille);
      }
      const li = eintrag("anzahl", bild, t("legende.anzahl_mehrere"));
      if (pillen.every((x) => x.teile)) li.dataset.teile = [...new Set(pillen.flatMap((x) => [...x.teile]))].join(" ");
      eintraege.push(li);
    }
    const rest = schluessel.filter((s) => !WICHTIG.includes(s) && !(kurz && ["boss", "gruppe", "spieler"].includes(s)));
    eintraege.push(...rest.map((s) => eintrag(s, legendenBild(lw, s), legendenText(lw, s, kurz))));
    if (!kurz) eintraege.push(...symbole);
    // Zeichen der Karte (Formen und feste Objekte, `kartenteil`): in der Kurzlegende klein in der Zeile "Karte: ...";
    // der Player zeigt nur, was im Bild liegt.
    const karte = kurz ? new Set([...lw.svg.querySelectorAll("[data-karte]")].flatMap((e) => e.dataset.karte.split("|"))) : new Set();
    // Ein Wort steht genau einmal da: eine Gift-Flaeche namens "Giftboden" stand sonst auch als Bodenart mit
    // demselben Wort darin. Der Name der Flaeche gewinnt, sein Bild ist ihres.
    const jeWort = new Map();
    for (const li of eintraege) {
      const wort = li.textContent.trim().toLowerCase();
      const alt = jeWort.get(wort);
      if (!alt) {
        jeWort.set(wort, li);
        continue;
      }
      const behalten = li.dataset.legende.startsWith("name:") && !alt.dataset.legende.startsWith("symbol:") ? li : alt;
      const [mit, ohne] = [[alt, li].find((x) => x.dataset.teile), [alt, li].find((x) => !x.dataset.teile)];
      if (!ohne) behalten.dataset.teile = [...new Set(`${alt.dataset.teile} ${li.dataset.teile}`.split(" "))].join(" ");
      else if (mit && karte.has(ohne.dataset.legende)) Object.assign(behalten.dataset, { teile: mit.dataset.teile, karte: ohne.dataset.legende });
      else delete behalten.dataset.teile;
      jeWort.set(wort, behalten);
    }
    // Kurzlegende: Eine Bodenart, die nur benannte Flaechen tragen, erklaert schon deren Name mit demselben Bild,
    // sonst waeren es zwei Eintraege fuer ein Ding.
    if (kurz) {
      const benannt = new Set([...jeWort.values()].filter((li) => li.dataset.legende.startsWith("name:") && li.dataset.teile)
        .flatMap((li) => li.dataset.teile.split(" ")));
      for (const [wort, li] of jeWort) {
        if (li.dataset.legende.startsWith("boden:") && li.dataset.teile?.split(" ").every((id) => benannt.has(id))) jeWort.delete(wort);
      }
    }
    const istKarte = (li) => !li.dataset.teile && (karte.has(li.dataset.legende) || (kurz && li.dataset.legende === "ausschnitt"));
    const istHilfe = (li) => kurz && HILFEN.includes(li.dataset.legende);
    const kartenzeile = [...jeWort.values()].filter(istKarte);
    const hilfenzeile = [...jeWort.values()].filter(istHilfe);
    eintraege.splice(0, eintraege.length, ...[...jeWort.values()].filter((li) => !istKarte(li) && !istHilfe(li)));
    const offen = !kurz && Number.isInteger(max) && max > 0 ? max : eintraege.length;
    const liste_ = (teil) => {
      const ul = document.createElement("ul");
      ul.append(...teil);
      return ul;
    };
    if (eintraege.length) kasten_.append(liste_(eintraege.slice(0, offen)));
    if (eintraege.length > offen) {
      const mehr = document.createElement("details");
      mehr.className = "legende-mehr";
      const kopf = document.createElement("summary");
      kopf.textContent = t("legende_mehr", { n: eintraege.length - offen });
      mehr.append(kopf, liste_(eintraege.slice(offen)));
      kasten_.append(mehr);
    }
    // Die Zeilen "Hilfen:" und "Karte:" teilen ein Raster (guide.css): Woerter und Eintraege stehen untereinander.
    const zeilen = document.createElement("div");
    zeilen.className = "legende-zeilen";
    for (const [art, teil] of [["hilfen", hilfenzeile], ["karte", kartenzeile]]) {
      if (!teil.length) continue;
      const zeile = document.createElement("div");
      zeile.className = `legende-zeile legende-${art}`;
      const wort = document.createElement("span");
      wort.className = "legende-zeile-wort";
      wort.textContent = t(`legende_${art}`);
      zeile.append(wort, liste_(teil));
      zeilen.append(zeile);
    }
    if (zeilen.children.length) kasten_.append(zeilen);
    return kasten_;
  }

  /** Einschuebe (Nebenkarten), in denen kein Objekt der Szene liegt: sie und ihre Formen werden nicht gezeichnet. */
  function leereEinschuebe(lw, objekte) {
    const benutzt = new Set();
    for (const o of objekte) {
      for (const feld of ["ort", "von", "nach", "um"]) {
        const e = lw.proj.einschubVon(eigen(o, feld));
        if (e) benutzt.add(e);
      }
      for (const punkt of liste(eigen(o, "punkte"))) {
        const e = lw.proj.einschubVon(punkt);
        if (e) benutzt.add(e);
      }
    }
    return lw.proj.einschuebe.filter((e) => !benutzt.has(e));
  }

  return { nordpfeil, legende, legendenBild, legendenText, kartenBild, leereEinschuebe };
})();

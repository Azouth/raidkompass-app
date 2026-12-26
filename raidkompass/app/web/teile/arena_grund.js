/* Zeichen-Engine der Boss-Guides, Teil 1: rechnet EI-Weltkoordinaten in SVG-Einheiten um und zeichnet die Arena;
   Figuren und Legende liegen in arena_teile.js. Guide-Dateien sind fremde Eingabe: SVG nur per DOM, Zahlen vor
   jedem Attribut geprueft, fehlerhafte Teile werden ausgelassen. Winkel: 0 = Osten, 90 = Norden, gegen den
   Uhrzeigersinn. */

const ArenaGrund = (() => {
  const NS = "http://www.w3.org/2000/svg";
  const BREITE = 100;
  // Rand um das Kartenrechteck: Platz fuer Dinge knapp ausserhalb der Plattform (Pylone bei 1,07 r samt Symbol).
  const RAND = 8;
  const WELT_MAX = 1e6;
  const SCHRIFT_PX = 15;
  // Punkte naeher als das (EI-Einheiten) an einer Seite des Arena-Rechtecks liegen auf ihr. Klein, weil echte Waende
  // knapp am Rechteck liegen duerfen (8 Einheiten daneben kommt vor).
  const SCHNITT_TOLERANZ = 4;
  // Tiefe des Ausblendens an einer Schnittkante als Anteil der kurzen Bildseite.
  const AUSBLENDEN = 0.07;
  /** Radius eines Einschubs im Bild (er ist bewusst nicht massstabsgetreu). */
  const EINSCHUB_R = 12;
  /**
   * Zeichenreihenfolge von unten nach oben. `zeichnung` bleibt fuer den Stift des Leads frei. `du` liegt ueber allem,
   * sonst verschwaende die eigene Raute unter Markern und Pillen.
   */
  const EBENEN = ["gelaende", "boden", "zonen", "gefahr", "telegraphen", "objekte", "figuren", "koepfe", "pfeile", "zeichnung", "texte", "du"];
  const MUSTER = ["punkte", "waagerecht", "senkrecht", "kreuz", "schraeg", "ringe", "gitter", "wellen", "rauten", "dreiecke"];
  const BODEN_MUSTER = ["platten", "ringe", "gitter", "sechseck", "ornament", "blatt", "speichen", "domino", "rune"];
  const RAENDER = ["kante", "dornen", "lava", "abgrund", "wand"];
  const ECKEN = ["oben_links", "oben_rechts", "unten_links", "unten_rechts"];
  const FORM_ARTEN = ["kreis", "ring", "vieleck", "rechteck", "raster", "sichel", "sektoren", "einschub", "weg"];
  const ID = /^[a-z][a-z0-9_]*$/;

  /* ------------------------------------------------------------ Pruefung fremder Werte */

  const istZahl = (v) => typeof v === "number" && Number.isFinite(v);
  const istObjekt = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
  /** Eigener Schluessel eines Objekts ("__proto__" und Co. zaehlen nicht). */
  const eigen = (objekt, schluessel) => (istObjekt(objekt) && Object.hasOwn(objekt, schluessel) ? objekt[schluessel] : undefined);
  /** Zahl im Bereich oder null. */
  const zahl = (v, min = -WELT_MAX, max = WELT_MAX) => (istZahl(v) && v >= min && v <= max ? v : null);
  const kuerzen = (v, max) => (typeof v === "string" ? v.slice(0, max) : istZahl(v) ? String(v) : "");
  /**
   * Text aus fremden Daten: nur Zeichenketten und Zahlen, gekuerzt. Nur ein Argument, weil `text` auch als Rueckruf
   * an `map` geht (dort waere der Index die Laenge).
   */
  const text = (v) => kuerzen(v, 160);
  /**
   * Laengen fuer Satz, Kurztext, Ablauf und Legende aus `guide_regeln.json` `textlaengen`. Ohne Regeln bleibt der
   * Text ganz (bereits gepruefte Datei).
   */
  const regelText = (v, feld, laengen) => kuerzen(v, zahl(eigen(laengen, feld), 1) ?? Infinity);
  const liste = (v) => (Array.isArray(v) ? v : []);
  /** Wert nur, wenn er in der festen Liste steht (Klassen und Verzweigungen kommen nie direkt aus den Daten). */
  const auswahl = (v, erlaubt) => (typeof v === "string" && erlaubt.includes(v) ? v : null);
  const rund = (n) => Math.round(n * 100) / 100;
  const bogenmass = (grad) => (grad * Math.PI) / 180;
  /** Spanne von a0 nach a1 gegen den Uhrzeigersinn in (0, 360]. */
  const spanneVon = (a0, a1) => (((a1 - a0) % 360) + 360) % 360 || 360;

  /* ------------------------------------------------------------ SVG per DOM */

  /** SVG-Element; Zahlen werden gerundet, leere Werte ausgelassen. Kinder sind Elemente. */
  function el(tag, attribute = {}, ...kinder) {
    const e = document.createElementNS(NS, tag);
    for (const [name, wert] of Object.entries(attribute)) {
      if (wert === null || wert === undefined || wert === false) continue;
      e.setAttribute(name, typeof wert === "number" ? String(rund(wert)) : wert);
    }
    e.append(...kinder.filter(Boolean));
    return e;
  }

  /** Punkt um (x, y) im Abstand r und Bildwinkel w (Grad, mathematisch; Y zeigt im Bild nach unten). */
  const polar = (x, y, r, w) => [x + r * Math.cos(bogenmass(w)), y - r * Math.sin(bogenmass(w))];
  const p = ([x, y]) => `${rund(x)} ${rund(y)}`;

  /** Pfad eines Kreises (als Pfad, damit Ausschnitte und Ringe dieselbe Form benutzen). */
  const kreisPfad = (x, y, r) => `M${p([x + r, y])}A${rund(r)} ${rund(r)} 0 1 0 ${p([x - r, y])}A${rund(r)} ${rund(r)} 0 1 0 ${p([x + r, y])}Z`;
  /** Kreisausschnitt von Bildwinkel a0 nach a1 (gegen den Uhrzeigersinn, auch ueber 0 Grad hinweg). */
  function kegelPfad(x, y, r, a0, a1, ri = 0) {
    // Mit Innenradius ein Ringstueck: der Armschlag reicht nicht bis in die Grube um den Boss.
    if (ri > 0) return sichelPfad(x, y, r, ri, a0, a1);
    const spanne = spanneVon(a0, a1);
    if (spanne >= 359.9) return kreisPfad(x, y, r);
    return `M${p([x, y])}L${p(polar(x, y, r, a0))}A${rund(r)} ${rund(r)} 0 ${spanne > 180 ? 1 : 0} 0 ${p(polar(x, y, r, a0 + spanne))}Z`;
  }
  /** Bogen (ohne Fuellung) von a0 um `spanne` Grad; positiv gegen, negativ mit dem Uhrzeigersinn. */
  function bogenPfad(x, y, r, a0, spanne) {
    const s = Math.max(-359, Math.min(359, spanne));
    return `M${p(polar(x, y, r, a0))}A${rund(r)} ${rund(r)} 0 ${Math.abs(s) > 180 ? 1 : 0} ${s > 0 ? 0 : 1} ${p(polar(x, y, r, a0 + s))}`;
  }
  /** Ringstueck zwischen ri und r von a0 nach a1 (gegen den Uhrzeigersinn). */
  function sichelPfad(x, y, r, ri, a0, a1) {
    const spanne = Math.min(spanneVon(a0, a1), 359.9);
    const gross = spanne > 180 ? 1 : 0;
    return `M${p(polar(x, y, r, a0))}A${rund(r)} ${rund(r)} 0 ${gross} 0 ${p(polar(x, y, r, a0 + spanne))}L${p(polar(x, y, ri, a0 + spanne))}A${rund(ri)} ${rund(ri)} 0 ${gross} 1 ${p(polar(x, y, ri, a0))}Z`;
  }
  const vieleckPfad = (punkte) => `M${punkte.map(p).join("L")}Z`;

  /** Fester Zufall (mulberry32): das Bodenmuster sieht bei jedem Laden gleich aus. */
  function zufall(start) {
    let s = start;
    return () => {
      s = (s + 0x6d2b79f5) | 0;
      let t = Math.imul(s ^ (s >>> 15), 1 | s);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  /* ------------------------------------------------------------ Projektion EI -> Bild */

  /** Weltpunkt [x, y] mit gueltigen Zahlen oder null (alles andere hat guide_ansicht nicht aufloesen koennen). */
  function weltVon(angabe) {
    const xy = Array.isArray(angabe) && angabe.length === 2 ? angabe.map((v) => zahl(v)) : null;
    return xy && !xy.includes(null) ? xy : null;
  }

  function rechteckVon(angabe) {
    const r = liste(angabe).map((v) => zahl(v));
    return r.length === 4 && !r.includes(null) && r[2] - r[0] >= 1 && r[3] - r[1] >= 1 ? r : null;
  }

  /**
   * Umrechnung fuer eine Arena: `rechteck` [x_min, y_min, x_max, y_max] in EI-Einheiten (Y nach Norden), `drehung` in
   * Grad gegen den Uhrzeigersinn. Orte in einem Einschub landen in dessen Ecke.
   */
  function projektion(arena, probleme, ausschnitt, faktor = 1) {
    let r = rechteckVon(eigen(arena, "rechteck"));
    if (!r) {
      probleme.push("arena.rechteck: fehlt oder ungueltig, Ersatz 0..1000");
      r = [0, 0, 1000, 1000];
    }
    const zuschnitt = rechteckVon(ausschnitt);
    // Ohne Ausschnitt (null aus guide_ansicht oder gar keiner) gilt die ganze Arena.
    if (ausschnitt !== undefined && ausschnitt !== null && !zuschnitt) probleme.push("ausschnitt: ungueltiges Rechteck");
    const [x1, y1, x2, y2] = zuschnitt || r;
    const drehung = zahl(eigen(arena, "drehung"), -360, 360) ?? 0;
    const [cos, sin] = [Math.cos(bogenmass(drehung)), Math.sin(bogenmass(drehung))];
    const [w0, h0] = [x2 - x1, y2 - y1];
    const wr = Math.abs(w0 * cos) + Math.abs(h0 * sin);
    const hr = Math.abs(w0 * sin) + Math.abs(h0 * cos);
    const massstab = (BREITE - 2 * RAND) / Math.max(wr, hr);
    // Seitlich mehr Umgebung, Massstab und Mitte des Ausschnitts bleiben gleich.
    const breite = rund((wr * massstab + 2 * RAND) * faktor);
    const hoehe = rund(hr * massstab + 2 * RAND);
    const [cx, cy] = [(x1 + x2) / 2, (y1 + y2) / 2];
    const welt = (x, y) => {
      const [dx, dy] = [x - cx, y - cy];
      return [breite / 2 + (dx * cos - dy * sin) * massstab, hoehe / 2 - (dx * sin + dy * cos) * massstab];
    };
    let mitteWelt = weltVon(eigen(arena, "mitte"));
    if (!mitteWelt) {
      probleme.push("arena.orte.mitte: fehlt, Ersatz Rechteckmitte");
      mitteWelt = [(r[0] + r[2]) / 2, (r[1] + r[3]) / 2];
    }
    let radius = zahl(eigen(arena, "r"), 1);
    if (radius === null) {
      probleme.push("arena.r: fehlt, Ersatz halbe kurze Seite");
      radius = Math.min(r[2] - r[0], r[3] - r[1]) / 2;
    }

    // Einschuebe: Weltkreis (mitte, r) -> Kreis in einer Bildecke.
    const einschuebe = [];
    for (const f of liste(eigen(arena, "formen"))) {
      if (eigen(f, "art") !== "einschub") continue;
      const wm = weltVon(eigen(f, "mitte"));
      const wr_ = zahl(eigen(f, "r"), 1);
      const ecke = auswahl(eigen(f, "ecke"), ECKEN);
      if (!wm || wr_ === null || !ecke || einschuebe.some((e) => e.ecke === ecke)) continue;
      const abstand = EINSCHUB_R + 1.5;
      const bx = ecke.endsWith("links") ? abstand : breite - abstand;
      const by = ecke.startsWith("oben") ? abstand : hoehe - abstand;
      einschuebe.push({ form: f, wm, wr: wr_, ecke, x: bx, y: by, r: EINSCHUB_R });
    }
    /** Einschub, in dessen Weltkreis der Punkt liegt, sonst null. */
    const einschubBei = ([x, y]) => einschuebe.find((e) => Math.hypot(x - e.wm[0], y - e.wm[1]) <= e.wr) || null;
    /** Weltpunkt -> Bild; im Kreis eines Einschubs in dessen Ecke (ohne Drehung, Norden oben). */
    const bild = ([x, y], e) => {
      if (e) return [e.x + ((x - e.wm[0]) / e.wr) * e.r, e.y - ((y - e.wm[1]) / e.wr) * e.r];
      return welt(x, y);
    };
    /** Weltpunkt [x, y] (aus guide_ansicht) -> {x, y, einschub} im Bild oder null. */
    function ort(o) {
      const xy = weltVon(o);
      if (!xy) return null;
      const einschub = einschubBei(xy);
      const [x, y] = bild(xy, einschub);
      return { x, y, einschub };
    }
    /**
     * Bildpunkt -> Weltpunkt [x, y], Umkehrung von `ort`. null ausserhalb des Bildes und wo die Welt im Einschub
     * steht.
     */
    function zurueck(bx, by) {
      if (!Number.isFinite(bx) || !Number.isFinite(by) || bx < 0 || by < 0 || bx > breite || by > hoehe) return null;
      const e = einschuebe.find((k) => Math.hypot(bx - k.x, by - k.y) <= k.r);
      if (e) return [e.wm[0] + ((bx - e.x) / e.r) * e.wr, e.wm[1] - ((by - e.y) / e.r) * e.wr];
      const xy = hauptkarte(bx, by);
      return einschubBei(xy) ? null : xy;
    }
    /** Bildpunkt -> Weltpunkt der Hauptkarte (ohne Einschuebe und ohne Grenzen): Umkehrung von `welt`. */
    function hauptkarte(bx, by) {
      const [u, v] = [(bx - breite / 2) / massstab, (hoehe / 2 - by) / massstab];
      return [cx + u * cos + v * sin, cy - u * sin + v * cos];
    }
    const [mx, my] = welt(...mitteWelt);
    return {
      breite,
      hoehe,
      zuschnitt: zuschnitt !== null,
      einschuebe,
      ort,
      zurueck,
      /** Weltpunkt [x, y] -> Bildpunkt [x, y] der Hauptkarte, auch wo ein Einschub den Ort anders zeigt. */
      hauptbild: ([x, y]) => welt(x, y),
      /**
       * Weltrechteck [x_min, y_min, x_max, y_max], das das ganze Bild der Hauptkarte abdeckt (mit Drehung das
       * umschliessende Rechteck); Grundlage fuer das Gelaendebild (teile/gelaende.js).
       */
      rechteckWelt() {
        const ecken = [[0, 0], [breite, 0], [0, hoehe], [breite, hoehe]].map(([x, y]) => hauptkarte(x, y));
        const xs = ecken.map((e) => e[0]);
        const ys = ecken.map((e) => e[1]);
        return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
      },
      /** Einschub, in dem ein Weltpunkt liegt (sonst null); Unaufgeloestes liegt in keinem. */
      einschubVon: (o) => {
        const w = weltVon(o);
        return w ? einschubBei(w) : null;
      },
      /** Laenge in EI-Einheiten -> Bild. */
      laenge: (e) => e * massstab,
      /** Richtung in der Welt (Grad) -> Bildwinkel. */
      winkel: (w) => w + drehung,
      mitte: { x: mx, y: my, r: radius * massstab },
    };
  }

  /* ------------------------------------------------------------ Leinwand, Ebenen, Muster */

  let zaehler = 0;

  /** Ziel fuer Muster: jedes SVG hat eigene defs und eigene ids (mehrere Skizzen auf einer Seite). */
  function musterZiel(defs) {
    zaehler += 1;
    return { defs, vorsatz: `arena${zaehler}`, cache: new Map(), zaehler: 0 };
  }

  // Grundton, Licht, Fuge, Glanz und Linien der Kachel (8 x 8).
  const MATERIAL = {
   miasma: ["#140825", "#61306f", "#130a1a", "#de97ff", "M0 4Q2 1 4 4T8 4M2 7Q5 4 7 6"],
   schatz: ["#4c3019", "#ce9c39", "#5a3013", "#ffe795", "M1 3Q4 1 7 3Q4 6 1 3M2 6H5"],
    gras: ["#294839", "#456140", "#162a1c", "#b2cb78", "M0 5L1 7 2 4M4 1L5 3 6 0M3 5L4 6 4 4M6 6L7 7 8 4"],
    blitz: ["#263553", "#5777ab", "#102054", "#edfbff", "M4 0L1 4 4 3 2 8M6 1L5 4 7 4 6 7"],
    stein: ["#313949", "#5a6371", "#222735", "#c5cdcf", "M0 0H8M0 4H8M1 0L1.3 4M5 4L4.8 8"],
    moos: ["#22353a", "#54705a", "#122529", "#aac197", "M0 2L4 1 8 2M4 1L5 5 1 6 0 5M5 5L8 5M1 6L2 8"],
    metall: ["#283849", "#728392", "#0c202a", "#cde8ed", "M0 0H8V8H0ZM1 1L2 2H6L7 1M1 7L2 6H6L7 7"],
    holz: ["#65442e", "#956849", "#271a16", "#ffcf8a", "M0 0H8M0 2H8M0 4H8M0 6H8M2 0V2M6 4V6"],
    sand: ["#80593a", "#bc925e", "#614332", "#ffe4af", "M0 2C3 2 3 0 8 2M0 5Q2 6 4 5T8 5M4 7Q5 6 7 7"],
    wasser: ["#0e3547", "#27768c", "#0c314a", "#9eeaff", "M0 2Q2 1 4 2T8 2M1 3H3M4 6Q6 5 8 6M0 6Q1 7 3 6M6 4H7"],
    eis: ["#36536c", "#87b6c8", "#274157", "#ecffff", "M3 0L5 3 4 4 6 6 3 8M4 4L2 4 0 2M8 2L5 3M6 6L7 5"],
    gift: ["#364914", "#88b825", "#213808", "#ebff8a", "M0 1Q2 0 4 1T8 1M0 1.6Q2 .6 4 1.6T8 1.6M1 5Q4 7 6 5"],
    magie: ["#115845", "#199361", "#063831", "#cdffd0", "M4 1L7 4 4 7 1 4ZM3 3L4 2 5 3M3 5L4 6 5 5"],
    abgrund: ["#070914", "#111b26", "#090e18", "#3b485b", "M1 2L3 1M6 6L7 5"],
    lava: ["#471529", "#772627", "#140e1b", "#ffac40", "M2 0L3 2 2 4 5 7 2 8M3 2L6 3 8 2M0 2L3 2M2 4L0 6M8 6L5 7"],
    feuer: ["#ce3011", "#ff991d", "#9c200a", "#ffffaa", "M0 6L2 2 2 5 4 1 4 5 6 3 6 6 8 2"],
    wind: ["#243e58", "#5296af", "#21334a", "#c7f7ff", "M0 3H5C8 3 7 0 5 1M1 4H7M0 5H4C6 5 6 7 4 7"],
    dampf: ["#445663", "#96afb1", "#31434f", "#fffbe1", "M2 8C5 5 0 3 3 0M5 7C8 4 4 3 6 1"],
    oel: ["#080818", "#292034", "#070713", "#bb94cb", "M0 5C2 4 2 2 5 2S7 4 8 5M2 5C5 1 9 6 5 6Q3 6 4 5"],
  };

  /** Oberflaeche einer Form oder einer Mechanik, unabhaengig vom Farbmuster. */
  function materialVon(o, stil = null) {
    if (o.material === "keins" || o.boden === "warnung" || o.fuellung === "umriss") return null;
    if (Object.hasOwn(MATERIAL, o.material)) return o.material;
    if (stil !== null) return null;
    if (o.boden === "gift") return "gift";
    if (o.boden === "teilen" || o.farbe === "gruen" && o.anzahl) return "magie";
    if (o.boden === "pfuetze" || o.farbe === "schwarz") return "oel";
    if (o.art === "strahl" && o.farbe === "rot" && o.dreht) return "feuer";
    return null;
  }

  /** Kachel und Verlauf einmal je SVG, auch fuer die Legendenprobe. */
  function materialMuster(ziel, art, winkel = 0, farbe = null) {
    if (!Object.hasOwn(MATERIAL, art)) return "#535660";
    const key = `stoff-${art}-${winkel}-${farbe || "natur"}`;
    if (ziel.cache.has(key)) return ziel.cache.get(key);
    const id = `${ziel.vorsatz}-${key}`;
    const [grund, licht, fuge, glanz, d] = MATERIAL[art];
    const g = el("linearGradient", { id: id + "-licht", x2: "0%", y2: "100%" },
      el("stop", { "stop-color": grund }), el("stop", { offset: .48, "stop-color": licht }),
      el("stop", { offset: 1, "stop-color": grund }));
    const stark = art === "lava" || art === "feuer";
    const kachel = el("pattern", { id, width: 8, height: 8, patternUnits: "userSpaceOnUse",
      patternTransform: `rotate(${winkel}) scale(${art === "feuer" ? .33 : 1})` },
      el("rect", { width: 8, height: 8, fill: `url(#${id}-licht)` }),
      el("path", { d, fill: "none", stroke: fuge, "stroke-width": stark ? .85 : .22 }),
      el("path", { d, fill: "none", stroke: glanz, "stroke-width": stark ? .41 : .11,
        opacity: stark ? 1 : .55, transform: "translate(0 .12)" }));
    if (["holz", "metall", "gift", "oel"].includes(art)) {
      for (let i = 0; i < 4; i++) {
        const x = art === "holz" ? .55 : 1 + (i * 3.5) % 6;
        const y = i * 2 + 1;
        const r = art === "gift" || art === "oel" ? .27 + i * .08 : .16;
        kachel.append(el("circle", { cx: x, cy: y, r, fill: fuge, stroke: licht, "stroke-width": .09 }),
          el("circle", { cx: x - r * .3, cy: y - r * .36, r: r * .36, fill: glanz }));
      }
    }
    if (farbe) {
      // Der Farbton kommt vom Feld. Vom Material bleiben nur Fugen und Glanz.
      kachel.firstElementChild.remove();
      for (const linie of kachel.children) {
        if (linie.hasAttribute("stroke")) linie.setAttribute("stroke", linie.hasAttribute("transform") ? "#fff" : "#0a0a13");
        if (linie.hasAttribute("fill") && linie.getAttribute("fill") !== "none") linie.setAttribute("fill", "#fff");
      }
    }
    ziel.defs.append(g, kachel);
    ziel.cache.set(key, `url(#${id})`);
    return ziel.cache.get(key);
  }

  /** Zeichen eines Farbmusters im Feld 0..g (Klasse f-<farbe> setzt die Farbe). */
  function musterZeichen(art, farbe, g) {
    const m = g / 2;
    const k = `f-${farbe}`;
    const strich = (d) => el("path", { d, class: `mz-strich ${k}` });
    if (art === "punkte") return [el("circle", { cx: m, cy: m, r: g * 0.18, class: `mz-punkt ${k}` })];
    if (art === "waagerecht") return [strich(`M0 ${m}H${g}`)];
    if (art === "senkrecht" || art === "schraeg") return [strich(`M${m} 0V${g}`)];
    if (art === "gitter") return [strich(`M0 ${m}H${g}M${m} 0V${g}`)];
    if (art === "kreuz") return [strich(`M${m - g * 0.2} ${m - g * 0.2}L${m + g * 0.2} ${m + g * 0.2}M${m + g * 0.2} ${m - g * 0.2}L${m - g * 0.2} ${m + g * 0.2}`)];
    if (art === "ringe") return [el("circle", { cx: m, cy: m, r: g * 0.26, class: `mz-strich ${k}` })];
    if (art === "wellen") return [strich(`M0 ${m}Q${g / 4} ${m - g * 0.3} ${m} ${m}T${g} ${m}`)];
    if (art === "rauten") return [strich(`M${m} ${m - g * 0.3}L${m + g * 0.3} ${m}L${m} ${m + g * 0.3}L${m - g * 0.3} ${m}Z`)];
    if (art === "dreiecke") return [strich(`M${m} ${m - g * 0.28}L${m + g * 0.28} ${m + g * 0.22}H${m - g * 0.28}Z`)];
    return [];
  }

  /**
   * Muster als "url(#id)", einmal je SVG angelegt. `art` ist ein Farbmuster (punkte, waagerecht ...) oder "gefahr"
   * (breite Schraffur in der Farbe). Null, wenn es kein Muster gibt.
   */
  function muster(ziel, art, farbe) {
    const schluessel = `${art}-${farbe}`;
    if (ziel.cache.has(schluessel)) return ziel.cache.get(schluessel);
    const id = `${ziel.vorsatz}-${schluessel}`;
    let knoten = null;
    if (art === "gefahr") {
      const g = 2.6;
      knoten = el(
        "pattern",
        { id, width: g, height: g, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" },
        el("rect", { width: g, height: g, class: `gefahr-grund f-${farbe}` }),
        el("rect", { width: g * 0.45, height: g, class: `gefahr-streifen f-${farbe}` }),
      );
    } else if (MUSTER.includes(art)) {
      const g = 2.4;
      knoten = el("pattern", { id, width: g, height: g, patternUnits: "userSpaceOnUse", patternTransform: art === "schraeg" ? "rotate(45)" : null }, ...musterZeichen(art, farbe, g));
    }
    const url = knoten ? `url(#${id})` : null;
    if (knoten) ziel.defs.append(knoten);
    ziel.cache.set(schluessel, url);
    return url;
  }

  /**
   * Neue Skizze: SVG mit Titel, defs und allen Ebenen. `px` ist die Breite auf dem Bildschirm (bestimmt die
   * Schriftgroesse), `titel` der Text fuer Screenreader, `farben` die Palette aus guide_regeln.json.
   */
  function leinwand(arena, optionen = {}) {
    const probleme = [];
    const faktor = zahl(eigen(optionen, "breitenfaktor"), 1, 3) ?? 1;
    const proj = projektion(arena, probleme, eigen(optionen, "ausschnitt"), faktor);
    const px = zahl(eigen(optionen, "px"), 160, 4000) ?? 500;
    const svg = el("svg", {
      viewBox: `0 0 ${proj.breite} ${proj.hoehe}`,
      width: px,
      height: rund((px * proj.hoehe) / proj.breite),
      class: "arena-svg",
      role: "img",
    });
    const titel = el("title");
    titel.textContent = text(eigen(optionen, "titel")) || App.t("arena.titel");
    const defs = el("defs");
    svg.append(titel, defs);
    const ebene = {};
    for (const name of EBENEN) {
      ebene[name] = el("g", { "data-ebene": name });
      svg.append(ebene[name]);
    }
    const ziel = musterZiel(defs);
    const palette = eigen(optionen, "farben");
    const lw = {
      svg,
      freistellungen: eigen(optionen, "freistellungen") || [],
      masken: new Map(),
      stil: eigen(eigen(arena, "gelaende"), "stil") || "",
      siegel: liste(eigen(arena, "objekte")).filter((o) => eigen(o, "symbol") === "statue" && eigen(o, "nummer"))
        .map((o) => proj.ort(o.ort)).filter(Boolean),
      ebene,
      proj,
      /** Arena-Rechteck in Weltkoordinaten (Schema `rechteck`) oder null: an seinem Rand ist die Karte abgeschnitten. */
      rechteck: rechteckVon(eigen(arena, "rechteck")),
      /** Titel der kleinen Uebersicht statt "Arenaübersicht" (Teilkarte: "Uebersicht des Lampen-Raums") oder null. */
      uebersicht: text(eigen(arena, "uebersicht")) || null,
      probleme,
      ziel,
      /** Schriftgroesse in Bild-Einheiten fuer mindestens SCHRIFT_PX auf dem Bildschirm. */
      fs: (SCHRIFT_PX * proj.breite) / px,
      /**
       * Rechtecke von Figuren, die Beschriftungen nicht verdecken duerfen: {x0, y0, x1, y1, von}. `nurEigen`: gilt
       * nur fuer den Namen des Objekts `von`. `weich`: meidet nur eine Anzahl-Pille, zaehlt nie als Ueberdeckung.
       */
      hindernisse: [],
      /** Beschriftungen, die arena_teile.js am Ende ohne Ueberlappung setzt. */
      beschriftungen: [],
      /** Kaesten der Nummern an Symbolen (arena_teile.js `abzeichen`): Marken grosser Symbole meiden sie. */
      nummern: [],
      /** Marken grosser Symbole mit Nummer, die arena_teile.js `markenSetzen` nach allen Nummern setzt. */
      marken: [],
      /** Raender je gezeichneter Form ({anschluss, d, regel, raender}) fuer `anschluesseOeffnen`. */
      formRaender: [],
      /** Schluessel fuer die Legende (z. B. "farbe:gruen", "gefahr", "geschaetzt"). */
      legende: new Set(),
      /** Farben, deren Muster nicht nur im Boden einer Bodenart liegt (`farbMuster`). */
      freieFarben: new Set(),
      /** Namen nach Funktion: "name:<wort>" -> {bild, wort} aus `legende` einer Flaeche (Sapper Bomb, Kette). */
      namen: new Map(),
      /** Legenden-Schluessel -> Menge der Szenenteile, die ihn zeigen; null: ein festes Objekt (arena_teile.js). */
      legendeTeile: new Map(),
      /** Legenden-Schluessel -> Farbe einer Stufe im Farbwechsel (arena_teile.js `farbstufenMerken`). */
      farbtoene: new Map(),
      /** Palette: Name -> {wort, muster}; nur Namen, die als Klasse taugen. */
      farben: new Map(
        (istObjekt(palette) ? Object.keys(palette) : [])
          .filter((n) => ID.test(n))
          .map((n) => [n, { wort: text(eigen(eigen(palette, n), "wort")) || n, muster: auswahl(eigen(eigen(palette, n), "muster"), MUSTER) }]),
      ),
      muster: (art, farbe) => muster(ziel, art, farbe),
      /** Neue, eindeutige id fuer defs dieser Skizze (nie aus den Daten). */
      neueId: (name) => {
        ziel.zaehler += 1;
        return `${ziel.vorsatz}-${name}${ziel.zaehler}`;
      },
      /** Problem merken; gibt null zurueck, damit Bausteine mit `return lw.problem(...)` enden koennen. */
      problem: (wo, was) => {
        probleme.push(`${wo}: ${was}`);
        return null;
      },
    };
    /** Farbe aus der Palette (oder `standard`, wenn es sie gibt), sonst null. */
    lw.farbe = (wert, standard = null) => (typeof wert === "string" && lw.farben.has(wert) ? wert : standard && lw.farben.has(standard) ? standard : null);
    /**
     * Musterfuellung einer Palettenfarbe ("url(#...)") oder null; merkt die Farbe fuer die Legende. Nur Flaechen mit
     * Muster fragen hier, sonst erklaerte die Legende ein Muster, das niemand sieht.
     */
    lw.farbMuster = (farbe, imBoden = false) => {
      const url = lw.musterVon(farbe);
      if (!url) return null;
      lw.legende.add(`farbe:${farbe}`);
      // Im Muster einer Bodenart erklaert deren Eintrag die Flaeche; die Kurzlegende (Szene) zeigt nur die anderen Farben.
      if (!imBoden) lw.freieFarben.add(farbe);
      return url;
    };
    /** Musterfuellung einer Palettenfarbe ohne Legenden-Eintrag (eine benannte Form erklaert ihre Farbe selbst). */
    lw.musterVon = (farbe) => {
      const m = farbe && lw.farben.get(farbe).muster;
      return m ? lw.muster(m, farbe) : null;
    };
    const um = arena?.gelaende;
    if (um?.umgebung_legende) formNameMerken(lw, um.umgebung_legende, {
      gestalt: "vieleck", material: ({ treibsand: "sand", kristalle: "eis", seelenstrom: "wasser", wolken: "dampf" })[um.umgebung] || um.umgebung
    });
    return lw;
  }

  /* ------------------------------------------------------------ Formen */

  /** Liste von Ortsangaben -> Bildpunkte; null, wenn einer fehlt. */
  function punkteVon(lw, orte) {
    const punkte = liste(orte).map((o) => lw.proj.ort(o));
    return punkte.length && !punkte.includes(null) ? punkte : null;
  }

  /** Bildwinkel einer Richtung: `richtung` (Grad in der Welt) oder `nach` (Ort). Null, wenn beides fehlt. */
  function richtungVon(lw, objekt, von) {
    const w = zahl(eigen(objekt, "richtung"), -720, 720);
    if (w !== null) return lw.proj.winkel(w);
    const ziel = lw.proj.ort(eigen(objekt, "nach"));
    if (!ziel || (ziel.x === von.x && ziel.y === von.y)) return null;
    return (Math.atan2(-(ziel.y - von.y), ziel.x - von.x) * 180) / Math.PI;
  }

  /**
   * Umriss einer Form als {d, x, y, r, regel} (Pfad, Mittelpunkt, ungefaehrer Radius im Bild) oder null. `gestalt`:
   * kreis, ring, vieleck, rechteck, sichel oder kegel.
   */
  function umriss(lw, gestalt, form) {
    if (gestalt === "vieleck") {
      const punkte = punkteVon(lw, eigen(form, "punkte"));
      if (!punkte || punkte.length < 3) return null;
      const xs = punkte.map((q) => q.x);
      const ys = punkte.map((q) => q.y);
      const [x, y] = [xs.reduce((a, b) => a + b) / xs.length, ys.reduce((a, b) => a + b) / ys.length];
      const ecken = punkte.map((q) => [q.x, q.y]);
      return { d: vieleckPfad(ecken), ecken, x, y, r: Math.max(...punkte.map((q) => Math.hypot(q.x - x, q.y - y))) };
    }
    const m = lw.proj.ort(eigen(form, "mitte") ?? eigen(form, "ort"));
    if (!m) return null;
    if (gestalt === "rechteck" || gestalt === "raster") {
      const raster = gestalt === "raster";
      const spalten = raster ? zahl(eigen(form, "spalten"), 1, 40) : 1;
      const zeilen = raster ? zahl(eigen(form, "zeilen"), 1, 40) : 1;
      const kachel = raster ? zahl(eigen(form, "kachel"), 1) : null;
      if (raster && (!Number.isInteger(zeilen) || !Number.isInteger(spalten) || kachel === null)) return null;
      const b = raster ? spalten * kachel : zahl(eigen(form, "breite"), 1);
      const h = raster ? zeilen * kachel : zahl(eigen(form, "hoehe"), 1);
      if (b === null || h === null) return null;
      const w = lw.proj.winkel(zahl(eigen(form, "winkel"), -720, 720) ?? 0);
      const [c, n] = [Math.cos(bogenmass(w)), Math.sin(bogenmass(w))];
      const projiziere = (dx, dy) => {
        const [ex, ey] = [lw.proj.laenge(dx), lw.proj.laenge(dy)];
        return [m.x + ex * c - ey * n, m.y - (ex * n + ey * c)];
      };
      const ecken = [[-b / 2, -h / 2], [b / 2, -h / 2], [b / 2, h / 2], [-b / 2, h / 2]].map(([x, y]) => projiziere(x, y));
      let fugen = "";
      for (let i = 1; i < spalten; i++) {
        const x = i * kachel - b / 2;
        fugen += `M${p(projiziere(x, -h / 2))}L${p(projiziere(x, h / 2))}`;
      }
      for (let i = 1; i < zeilen; i++) {
        const y = i * kachel - h / 2;
        fugen += `M${p(projiziere(-b / 2, y))}L${p(projiziere(b / 2, y))}`;
      }
      return { d: vieleckPfad(ecken), ecken, fugen, x: m.x, y: m.y, r: lw.proj.laenge(Math.hypot(b, h) / 2) };
    }
    const r = zahl(eigen(form, "r"), 1);
    if (r === null) return null;
    const rb = lw.proj.laenge(r);
    if (gestalt === "kreis") return { d: kreisPfad(m.x, m.y, rb), x: m.x, y: m.y, r: rb };
    if (gestalt === "kegel") {
      const breite = zahl(eigen(form, "breite"), 0.1, 360);
      const richtung = richtungVon(lw, form, m);
      if (breite === null || richtung === null) return null;
      const [mx, my] = polar(m.x, m.y, rb * 0.6, richtung);
      const rib = lw.proj.laenge(zahl(eigen(form, "r_innen"), 0, r - 0.001) ?? 0);
      return { d: kegelPfad(m.x, m.y, rb, richtung - breite / 2, richtung + breite / 2, rib), x: mx, y: my, r: rb * 0.3 };
    }
    const ri = zahl(eigen(form, "r_innen"), 0, r - 0.001);
    if (ri === null) return null;
    const rib = lw.proj.laenge(ri);
    if (gestalt === "ring") return { d: kreisPfad(m.x, m.y, rb) + kreisPfad(m.x, m.y, rib), x: m.x, y: m.y - (rb + rib) / 2, r: (rb - rib) / 2, regel: "evenodd" };
    if (gestalt === "sichel") {
      const von = zahl(eigen(form, "von"), -720, 720);
      const bis = zahl(eigen(form, "bis"), -720, 720);
      if (von === null || bis === null) return null;
      const [a0, a1] = [lw.proj.winkel(von), lw.proj.winkel(bis)];
      const [x, y] = polar(m.x, m.y, (rb + rib) / 2, a0 + spanneVon(a0, a1) / 2);
      return { d: sichelPfad(m.x, m.y, rb, rib, a0, a1), x, y, r: (rb - rib) / 2 };
    }
    return null;
  }

  /** Bodenmuster einer Form (Platten, Ringe, Gitter) um den Mittelpunkt u, auf die Form zugeschnitten. */
  function bodenmuster(art, u, start, ruine = false) {
    const z = zufall(start);
    let d = "";
    if (art === "platten" || art === "ringe") {
      // Konzentrische, gebrochene Plattenringe mit Fugen (Steinboden); "ringe" ohne Bruch und Fugen.
      const stufen = ruine ? [.14, .28, .42, .56, .71, .86, 1] : [0.13, 0.25, 0.37, 0.49, 0.6, 0.71, 0.82, 0.91, 1];
      stufen.forEach((anteil, i) => {
        const rr = anteil * u.r;
        if (art === "ringe") {
          d += kreisPfad(u.x, u.y, rr);
          return;
        }
        const ri = (i ? stufen[i - 1] : 0.12) * u.r;
        let a = z() * 360;
        const ende = a + 360;
        while (a < ende) {
          const b = Math.min(a + 40 + z() * 90, ende);
          if (z() > 0.1) d += bogenPfad(u.x, u.y, rr, a, b - a);
          a = b + (z() < 0.5 ? 0 : 5 + z() * 10);
        }
        if (!i) return;
        const fugen = Math.round((Math.PI * (ri + rr)) / ((u.r * (5 + z() * 3)) / 40));
        for (let k = 0; k < fugen; k++) {
          if (z() < 0.2) continue;
          const w = (k * 360) / fugen + z() * 8;
          const mitte = ri + (rr - ri) * (0.3 + 0.4 * z());
          const versatz = (z() - 0.5) * 10;
          d += `M${p(polar(u.x, u.y, ri, w))}L${p(polar(u.x, u.y, mitte, w))}L${p(polar(u.x, u.y, mitte, w + versatz))}L${p(polar(u.x, u.y, rr, w + versatz))}`;
        }
      });
    } else {
      const g = Math.max(2, u.r / 8);
      for (let v = -u.r; v <= u.r; v += g) d += `M${p([u.x - u.r, u.y + v])}H${rund(u.x + u.r)}M${p([u.x + v, u.y - u.r])}V${rund(u.y + u.r)}`;
    }
    return el("path", { d, class: `boden-muster boden-${art}` });
  }

  /** Rand einer Form: dunkle Kante, Abgrund, Wand, Lava (Gefahr, schraffiert) oder Dornen (Kreis, Vieleck, Rechteck, Raster). */
  function randZeichnen(lw, rand, u, gestalt, wo, stoff, breite) {
    if (rand === "dornen" && gestalt !== "kreis" && !u.ecken) return lw.problem(wo, "Dornen gibt es nur an Kreis, Vieleck, Rechteck und Raster");
    lw.legende.add(`rand:${rand}`);
    // Ohne Schnittkanten (u.offen) waere der Rand auch dort gezeichnet, wo die Karte nur abgeschnitten ist.
    const linie = u.offen || u.d;
    if (rand === "lava") return el("path", { d: linie, class: "rand-lava", stroke: lw.muster("gefahr", "orange"), "fill-rule": u.regel });
    if (rand !== "dornen") {
      const holz = stoff === "holz" && u.ecken;
      const ton = ["gold", "augen"].includes(stoff) ? "#ffd986" : holz ? "#ffc575" : "#d6ece7";
      if (rand === "kante" && stoff === "gold") return el("path", { d: linie, fill: "none", stroke: ton, "stroke-width": .36 });
      const tief = rand === "abgrund" || (rand === "kante" && lw.stil === "festung");
      const saum = el("g", { fill: "none", "stroke-linejoin": "round" },
        el("path", { d: linie, stroke: "#030810", "stroke-width": 2.2, transform: "translate(0 .55)" }),
        el("path", { d: linie, class: `rand-${rand}` }),
        el("path", { d: linie, stroke: ton, "stroke-width": .24 }));
      if (tief) {
        for (const [breite, dy, farbe] of [[3, 1, "#161c29"], [4, 1.5, "#03050bd0"], [6, 2, "#05041660"]]) {
          saum.prepend(el("path", { d: linie, stroke: farbe, "stroke-width": breite, transform: "translate(0 " + dy + ")" }));
        }
        saum.append(el("path", { d: linie, stroke: ton, "stroke-width": .55, "stroke-dasharray": ".12 2.8" }));
      }
      if (stoff === "barriere" || stoff === "palisade") {
        saum.append(el("path", { d: linie, "stroke-width": 1.65, "stroke-dasharray": ".55 .15",
          stroke: stoff === "barriere" ? "#ff5226" : "#cf9356" }));
      }
      if (stoff === "augen" && u.mr) {
        saum.append(el("path", { d: linie, stroke: ton, "stroke-width": .4 }));
        for (let i = 0; i < 8; i++) {
          const [cx, cy] = polar(u.mx, u.my, u.mr - 1.3, i * 45);
          saum.append(el("circle", { cx, cy, r: .88, fill: "#44cfff", stroke: "#152650", "stroke-width": .42 }));
        }
      }
      if (holz) {
        const clip = lw.neueId("bohlen");
        lw.ziel.defs.append(el("clipPath", { id: clip }, el("path", { d: u.d })));
        const rahmen = el("g", { "clip-path": `url(#${clip})` });
        u.ecken.forEach(([x, y], i) => {
          const [a, b] = u.ecken[(i + 1) % u.ecken.length];
          const w = Math.atan2(b - y, a - x) * 180 / Math.PI;
          rahmen.append(el("path", { d: `M${x} ${y}L${a} ${b}`, stroke: materialMuster(lw.ziel, "holz", rund(w + 90)), "stroke-width": 5.6 }));
        });
        saum.prepend(rahmen);
      }
      return saum;
    }
    if (u.ecken) {
      const h = breite ? lw.proj.laenge(breite) : 1.6;
      const speere = el("g", {}, el("path", { d: dornenAnKanten(u.ecken, [u.x, u.y], h), class: "rand-dornen" }));
      if (breite) speere.append(el("path", { d: linie, fill: "none", stroke: "#ffc376", "stroke-width": .55 }));
      return speere;
    }
    const n = Math.max(12, Math.round((2 * Math.PI * u.r) / 3));
    let d = "";
    for (let k = 0; k < n; k++) {
      const w = (k * 360) / n;
      d += `M${p(polar(u.x, u.y, u.r, w - 120 / n))}L${p(polar(u.x, u.y, u.r + 1.6, w))}L${p(polar(u.x, u.y, u.r, w + 120 / n))}Z`;
    }
    return el("path", { d, class: "rand-dornen" });
  }

  /**
   * Dornen entlang jeder Kante eines Vielecks (Bildpunkte), Spitzen von der Mitte weg; gleicher Abstand und gleiche
   * Hoehe wie am Kreis (etwa alle 3 Einheiten, 1,6 hoch).
   */
  function dornenAnKanten(ecken, mitte, hoehe) {
    let d = "";
    ecken.forEach((a, i) => {
      const b = ecken[(i + 1) % ecken.length];
      const laenge = Math.hypot(b[0] - a[0], b[1] - a[1]);
      if (laenge < 1e-6) return;
      const [ux, uy] = [(b[0] - a[0]) / laenge, (b[1] - a[1]) / laenge];
      const aussen = ((a[0] + b[0]) / 2 - mitte[0]) * uy - ((a[1] + b[1]) / 2 - mitte[1]) * ux >= 0 ? 1 : -1;
      const [nx, ny] = [uy * aussen, -ux * aussen];
      const n = Math.max(1, Math.round(laenge / 3));
      const halb = laenge / n / 3;
      for (let k = 0; k < n; k++) {
        const t = ((k + 0.5) * laenge) / n;
        const [mx, my] = [a[0] + ux * t, a[1] + uy * t];
        d += `M${p([mx - ux * halb, my - uy * halb])}L${p([mx + nx * hoehe, my + ny * hoehe])}L${p([mx + ux * halb, my + uy * halb])}Z`;
      }
    });
    return d;
  }

  /** Gefahr-Ueberlagerung einer Flaeche (Schraffur in ihrer Farbe, sonst rot) und Warnschild an (x, y). */
  function gefahrZeichnen(lw, d, regel, farbe, name, x, y) {
    lw.ebene.gefahr.append(el("path", { d, fill: lw.muster("gefahr", farbe || "rot"), class: "gefahr-flaeche", "fill-rule": regel }));
    lw.legende.add("gefahr");
    lw.beschriftungen.push({ text: name, x, y, r: 0, fest: true, art: "gefahr" });
  }

  /**
   * Kanten eines Vielecks auf dem Rand des Arena-Rechtecks: dort ist die Karte nur abgeschnitten, keine Wand. Nur
   * Vielecke; ein Rechteck dort ist die echte Begrenzung. Ergebnis [a, b, seite].
   */
  function schnittKanten(lw, gestalt, ecken) {
    if (gestalt !== "vieleck" || !lw.rechteck) return [];
    const [x0, y0, x1, y1] = lw.rechteck;
    const ecke = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]].map((w) => lw.proj.hauptbild(w));
    const seiten = ecke.map((a, i) => [a, ecke[(i + 1) % 4]]);
    // Abstand eines Bildpunkts zur Geraden durch eine Rechteckseite (Bild-Einheiten).
    const abstand = ([px, py], [[ax, ay], [bx, by]]) => Math.abs((bx - ax) * (ay - py) - (ax - px) * (by - ay)) / Math.hypot(bx - ax, by - ay);
    const toleranz = lw.proj.laenge(SCHNITT_TOLERANZ);
    const auf = (q, seite) => abstand(q, seite) < toleranz;
    return ecken
      .map((a, i) => [a, ecken[(i + 1) % ecken.length], seiten.findIndex((seite) => auf(a, seite) && auf(ecken[(i + 1) % ecken.length], seite))])
      .filter(([, , seite]) => seite >= 0);
  }

  /** Umriss ohne die Schnittkanten als offener Pfad (fuer Rand und Umrisslinie); null, wenn es keine gibt. */
  function offenerPfad(ecken, schnitte) {
    if (!schnitte.length) return null;
    const n = ecken.length;
    const geschnitten = new Set(schnitte.map(([a]) => a));
    const start = (ecken.indexOf(schnitte[schnitte.length - 1][0]) + 1) % n;
    let d = "";
    let offen = false;
    for (let k = 0; k < n; k++) {
      const a = ecken[(start + k) % n];
      if (geschnitten.has(a)) {
        offen = false;
        continue;
      }
      d += `${offen ? "" : `M${p(a)}`}L${p(ecken[(start + k + 1) % n])}`;
      offen = true;
    }
    return d;
  }

  /** Weg vom Punkt q in Richtung n bis zum Rand des Bildes (viewBox 0 0 breite hoehe), mindestens 0. */
  function bisZumBildrand(lw, q, n) {
    const wege = [[q[0], n[0], lw.proj.breite], [q[1], n[1], lw.proj.hoehe]]
      .filter(([, r]) => Math.abs(r) > 1e-9).map(([w, r, ende]) => ((r > 0 ? ende : 0) - w) / r);
    return Math.max(0, Math.min(...wege));
  }

  /**
   * An den Schnittkanten blendet die Karte mit einem Verlauf zur Farbe der Buehne aus. Eine feste Flaeche nur hinter
   * den Schnittkanten stand sonst als Fremdkoerper im Bild, wenn es ueber das Rechteck hinausreicht.
   */
  function ausblenden(lw, ziel, schnitte, mitte) {
    const tiefe = AUSBLENDEN * Math.min(lw.proj.breite, lw.proj.hoehe);
    const weit = lw.proj.breite + lw.proj.hoehe;
    for (const seite of new Set(schnitte.map(([, , s]) => s))) {
      const punkte = schnitte.filter(([, , s]) => s === seite).flatMap(([a, b]) => [a, b]);
      // Aeusserste Punkte entlang der Seite: das Band reicht ueber alle Schnittkanten dieser Seite.
      const [r0, r1] = [punkte[0], punkte[punkte.length - 1]];
      const richtung = [r1[0] - r0[0], r1[1] - r0[1]];
      const entlang = (q) => (q[0] - r0[0]) * richtung[0] + (q[1] - r0[1]) * richtung[1];
      const sortiert = [...punkte].sort((x, y) => entlang(x) - entlang(y));
      const [a, b] = [sortiert[0], sortiert[sortiert.length - 1]];
      const laenge = Math.hypot(b[0] - a[0], b[1] - a[1]);
      if (laenge < 1e-6) continue;
      let [nx, ny] = [(b[1] - a[1]) / laenge, -(b[0] - a[0]) / laenge];
      // Normale nach aussen: weg von der Mitte der Form.
      if ((a[0] - mitte[0]) * nx + (a[1] - mitte[1]) * ny < 0) [nx, ny] = [-nx, -ny];
      const versetzt = (q, f) => [q[0] + nx * f, q[1] + ny * f];
      const [ex, ey] = [(b[0] - a[0]) / laenge, (b[1] - a[1]) / laenge];
      const quer = (q, f) => [q[0] + ex * f, q[1] + ey * f];
      const id = lw.neueId("ausblenden");
      const [innen, rand] = [versetzt(a, -tiefe), versetzt(a, bisZumBildrand(lw, a, [nx, ny]))];
      lw.ziel.defs.append(el("linearGradient", { id, gradientUnits: "userSpaceOnUse", x1: innen[0], y1: innen[1], x2: rand[0], y2: rand[1] },
        el("stop", { offset: 0, class: "ausblenden-0" }), el("stop", { offset: 1, class: "ausblenden-1" })));
      const band = [quer(versetzt(a, -tiefe), -weit), quer(versetzt(b, -tiefe), weit), quer(versetzt(b, weit), weit), quer(versetzt(a, weit), -weit)];
      ziel.append(el("path", { d: vieleckPfad(band), fill: `url(#${id})`, class: "ausblenden" }));
    }
  }

  /**
   * Name einer Form (`legende`, Rune, Thron) fuer die Legende: ein Eintrag je Name mit dem Bild der ersten Form. Eine
   * Form gehoert zur Arena, nicht zu einem Schritt.
   */
  function formNameMerken(lw, wort, bild) {
    const schluessel = `name:${wort}`;
    if (!lw.namen.has(schluessel)) lw.namen.set(schluessel, { form: bild, wort });
    lw.legende.add(schluessel);
    lw.legendeTeile.set(schluessel, null);
  }

  /** Schwarze Kreise nehmen Material weg. Ueberlappende Loecher bleiben gemeinsam frei. */
  function deckeZeichnen(lw, g, decke, pfad) {
    if (!decke || !Object.hasOwn(MATERIAL, decke.material)) return;
    const teile = lw.freistellungen.filter((f) => f.objekt.mechanik === decke.mechanik);
    const id = lw.neueId("decke");
    const feld = { x: 0, y: 0, width: lw.proj.breite, height: lw.proj.hoehe };
    const maske = el("mask", { id, maskUnits: "userSpaceOnUse", ...feld }, el("rect", { ...feld, fill: "white" }));
    const rand = el("radialGradient", { id: id + "-rand" },
      ...[0, .87, 1].map((offset) => el("stop", { offset, "stop-color": "black", "stop-opacity": offset === 1 ? 0 : 1 })));
    lw.ziel.defs.append(maske, rand, el("clipPath", { id: id + "-form" }, pfad));
    // Die Decke liegt ueber der ganzen Arena: Grundton deckend, die Kachel nur schwach, sonst wiederholten sich helle
    // Lichtstreifen alle 8 Einheiten. In der Szene ersetzt das Gelaende-Bild den Inhalt.
    const schicht = el("g", { class: `decke-${decke.material}${decke.material === "gift" ? " gelaende-gift" : ""}`,
      mask: `url(#${id})`, "clip-path": `url(#${id}-form)` },
      el("rect", { ...feld, fill: MATERIAL[decke.material][0] }),
      el("rect", { ...feld, fill: materialMuster(lw.ziel, decke.material), opacity: .3 }));
    g.append(schicht);
    for (const f of teile) {
      const q = lw.proj.ort([f.x, f.y]);
      if (!q) continue;
      const kreis = el("circle", { cx: q.x, cy: q.y, r: 0, fill: `url(#${id}-rand)` });
      maske.append(kreis);
      if (!lw.masken.has(f.id)) lw.masken.set(f.id, []);
      lw.masken.get(f.id).push({ kreis, schicht });
    }
    formNameMerken(lw, decke.legende, { gestalt: "vieleck", material: decke.material });
  }

  /** Gravuren folgen dem Radius der Bodenform und den gemessenen Siegelorten. */
  function gravur(art, u, siegel = []) {
    const g = el("g", { transform: `translate(${u.x} ${u.y}) scale(${u.r / 100})`,
      fill: "none", stroke: "#d4c396", "stroke-width": .55, "stroke-linejoin": "round" });
    if (art === "thron") {
      g.append(el("circle", { r: 99, fill: "#142b30", stroke: "#d8efe0", "stroke-width": 5 }),
        el("path", { d: "M-57 -36L-24 -17L0 -58L24 -17L57 -36L49 39H-49ZM-49 20H49", fill: "#74ccc2", stroke: "#081618", "stroke-width": 6 }));
    } else if (art === "rune") {
      g.append(el("circle", { r: 98, fill: "#132e28", stroke: "#060f12", "stroke-width": 3 }),
        el("circle", { r: 94, stroke: "#7fb68b", "stroke-width": 1.6 }));
      for (let i = 0; i < 4; i++) {
        const blatt = el("g", { transform: `rotate(${i * 90})`, stroke: "#061511", "stroke-width": 2 });
        for (const seite of [-1, 1]) blatt.append(el("path", {
          d: "M0 -14Q-4 -46 0 -89Q19 -74 13 -48Q16 -67 34 -74Q33 -44 12 -32Q27 -43 34 -40Q27 -19 0 -14Z",
          fill: "#4b9963", transform: `scale(${seite} 1)`
        }), el("path", { d: "M0 -18Q9 -37 28 -63M3 -28L2 -77", stroke: "#98cf80", "stroke-width": 1.4, transform: `scale(${seite} 1)` }));
        g.append(blatt, el("path", {
          d: "M0 -94L3 -80L2 -32H10L12 -28H2V-16H-2V-28H-12L-10 -32H-2L-3 -80ZM0 -84V-34",
          transform: `rotate(${i * 90 + 45})`, fill: "#a7e790", stroke: "#07170f", "stroke-width": 1.5 }));
      }
    } else if (art === "halle") {
      for (let i = 0; i < 28; i++) g.append(el("path", {
        d: "M-10 -99V-107H10V-99ZM-7 -101V-105H7V-101M-2 -99V-93H0",
        transform: `rotate(${i * 360 / 28})`, fill: "#112b2b", stroke: "#41635f", opacity: .75 }));
      const winkel = (q) => Math.atan2(q.y - u.y, q.x - u.x);
      const spitzen = [...siegel].sort((a, b) => winkel(a) - winkel(b));
      const stern = spitzen.flatMap((q, i) => {
        const a = winkel(q), b = winkel(spitzen[(i + 1) % spitzen.length]);
        const w = (a + b) / 2 + (b < a ? Math.PI : 0);
        return [[100 * (q.x - u.x) / u.r, 100 * (q.y - u.y) / u.r], [36 * Math.cos(w), 36 * Math.sin(w)]];
      });
      if (stern.length >= 6) g.append(el("path", { d: vieleckPfad(stern), stroke: "#629084", fill: "#103330", opacity: .62 }));
    }
    return g;
  }

  /** Raster und Einzelkacheln teilen sich die Mitte und die projizierte Feldbreite. */
  function raster(lw, form, u) {
    const b = lw.proj.laenge(form.feldbreite || 120), h = b / Math.sqrt(3);
    const mitte = (j, i) => [(u.mx ?? u.x) + (j + Math.abs(i % 2) / 2) * b, (u.my ?? u.y) + i * 1.5 * h];
    return { b, h, mitte };
  }

  function relief(lw, bm, u, form, start) {
    const x = u.mx ?? u.x, y = u.my ?? u.y, r = u.mr ?? u.r;
    if (bm === "sechseck") {
      const { b, h, mitte } = raster(lw, form, u);
      // Bei winzigen Feldern keine dichte Schraffur. Die Zustandsbilder bleiben masshaltig.
      if (b < .35 || r / b > 64) return el("g");
      let d = "";
      const n = Math.ceil(r / (1.5 * h)) + 1;
      for (let i = -n; i <= n; i++) for (let j = -n - 1; j <= n; j++) {
        const [a, t] = mitte(j, i);
        d += `M${p([a - b / 2, t + h / 2])}v${-h}l${b / 2} ${-h / 2}l${b / 2} ${h / 2}`;
      }
      return el("path", { d, fill: "none", stroke: "#ffe6b7", "stroke-width": .12, opacity: .46 });
    }
    if (bm === "domino") {
      const g = el("g");
      for (const [a, b] of [...u.ecken, [x, y]]) g.append(el("circle", {
        cx: (a + x) / 2, cy: (b + y) / 2, r: r / 9, fill: "#101421", stroke: "#e5d9bb", "stroke-width": .18 }));
      return g;
    }
    if (!["blatt", "ornament", "speichen"].includes(bm)) return bodenmuster(bm, { x, y, r }, start, lw.stil === "ruine");
    const g = el("g", { transform: `translate(${x} ${y}) scale(${r / 100})`,
      fill: "none", class: bm === "blatt" ? "f-gelb" : "f-blau", stroke: "var(--f)", "stroke-width": .65, opacity: .24 });
    const n = bm === "speichen" ? 12 : 18;
    for (let i = 0; i < n; i++) g.append(el("path", { transform: `rotate(${i * 360 / n})`,
      d: bm === "blatt" ? "M0 -72Q-9 -79 0 -86Q9 -79 0 -72V-83" :
        bm === "speichen" ? "M0 -66V-97M-4 -80L0 -87 4 -80" : "M0 -66L6 -73 0 -80 -6 -73Z" }));
    g.append(el("circle", { r: bm === "ornament" ? 66 : 71 }));
    return g;
  }

  // Stoff eines Zustandsbilds (Lava, versinkt im Wasser, weg in den Abgrund); die anderen Zustaende tragen eine Farbe.
  const ZUSTAND_STOFF = { lava: "lava", sinkt: "wasser", weg: "abgrund" };

  /**
   * Standardwort eines Plattform-Zustands fuer die Legende, als Schluessel in `arena.zustand`; eine Warnung nennt,
   * was nach ihr kommt. "normal" hat keins.
   */
  function zustandStandard(folge, i) {
    const art = folge[i].art;
    if (art !== "warnung") return ["lava", "weg", "sinkt", "aktiv"].includes(art) ? art : null;
    const danach = folge.slice(i + 1).find((x) => x.art !== "halten")?.art;
    return `warnung_${Object.hasOwn(ZUSTAND_STOFF, danach) ? danach : "sonst"}`;
  }

  /**
   * Zustandsbilder einmal aufbauen; der Player blendet nach Kampfzeit um. Jedes Bild mit Wort traegt seinen
   * Legenden-Schluessel (`data-legende`, "zustand:<wort>").
   */
  function formZustaende(lw, g, form, u, index = 0) {
    if (!form.zustaende) return;
    const folge = el("g", { "data-folge": index });
    g.append(folge);
    for (const [i, z] of form.zustaende.entries()) {
      if (z.art === "halten") continue;
      const bild = el("g", { "data-zustand": i, opacity: 0 });
      const stoff = ZUSTAND_STOFF[z.art] || null;
      const farbe = lw.farbe(z.farbe, z.art === "warnung" ? "orange" : "gelb");
      // Wort aus `legende` des Zustands, sonst das Standardwort (`text`: Schluessel unter arena.zustand).
      const wort = text(eigen(z, "legende"));
      const standard = wort ? null : zustandStandard(form.zustaende, i);
      if (wort || standard) {
        const schluessel = `zustand:${wort || standard}`;
        if (!lw.namen.has(schluessel)) lw.namen.set(schluessel, { wort, text: standard && `zustand.${standard}`, bild: `zustand:${z.art}:${farbe}` });
        lw.legende.add(schluessel);
        lw.legendeTeile.set(schluessel, null);
        bild.dataset.legende = schluessel;
      }
      if (stoff || z.farbe || z.art !== "normal") bild.append(el("path", {
        d: u.d, "fill-rule": u.regel, class: stoff ? null : `form-farbe f-${farbe}`,
        fill: stoff ? materialMuster(lw.ziel, stoff) : null, stroke: stoff ? "#030714" : "#fff3c2",
        "stroke-width": .48, "stroke-dasharray": z.art === "warnung" ? ".8 .35" : null }));
      // Mulden nur an Formen mit Ecken (Kreis: keine).
      if (z.mulden && form.muster === "domino" && u.ecken) {
        for (const [a, b] of [...u.ecken, [u.x, u.y]].slice(0, z.mulden)) bild.append(el("circle", {
          cx: (a + u.x) / 2, cy: (b + u.y) / 2, r: u.r / 10, fill: "#ffe97c", stroke: "#161120", "stroke-width": .2 }));
      }
      folge.append(bild);
    }
  }

  function kachelnZeichnen(lw, g, form, u) {
    const { b, h, mitte } = raster(lw, form, u);
    form.kacheln.forEach((k, i) => {
      const [x, y] = mitte(k.spalte, k.reihe);
      const d = vieleckPfad(Array.from({ length: 6 }, (_, j) => polar(x, y, h, 90 + j * 60)));
      formZustaende(lw, g, k, { d }, i + 1);
    });
  }

  function flaeche(lw, ziel, gestalt, form, u, start, wo, gefahr) {
    const farbe = lw.farbe(eigen(form, "farbe"));
    const wort = text(eigen(form, "legende"));
    const geschaetzt = eigen(form, "quelle") === "geschaetzt";
    const g = el("g", { class: `arena-form form-${gestalt}${geschaetzt ? " geschaetzt" : ""}`, "data-art": gestalt });
    const regel = u.regel || null;
    g.append(el("path", { d: u.d, class: farbe ? `form-farbe f-${farbe}` : "boden-flaeche", "fill-rule": regel }));
    const material = materialVon(form, lw.stil);
    const belag = material;
    if (belag) g.append(el("path", { d: u.d, "fill-rule": regel,
      class: "material-boden", fill: materialMuster(lw.ziel, material, 0, farbe),
      opacity: farbe ? .42 : material === "stein" ? .16 : .55 }));
    const url = wort ? lw.musterVon(farbe) : lw.farbMuster(farbe);
    if (url) g.append(el("path", { d: u.d, fill: url, class: "farb-muster", "fill-rule": regel }));
    const bm = auswahl(eigen(form, "muster"), BODEN_MUSTER);
    const motiv = gestalt !== "kreis" ? null : form.id === "thron" ? "thron" :
      lw.stil === "halle" && form.rand && lw.siegel.length ? "halle" : bm === "rune" ? "rune" : null;
    if (wort) formNameMerken(lw, wort, { gestalt, farbe, muster: bm, material: belag, motiv });
    let clipId;
    if (["blatt", "ornament", "speichen"].includes(bm)) g.classList.add("plattform-relief");
    if (bm && bm !== "rune" && (bm !== "domino" || u.ecken)) {
      clipId = lw.neueId("clip");
      lw.ziel.defs.append(el("clipPath", { id: clipId }, el("path", { d: u.d, "clip-rule": regel })));
      g.append(el("g", { "clip-path": `url(#${clipId})` }, relief(lw, bm, u, form, start)));
    }
    if (motiv) g.append(gravur(motiv, u, lw.siegel));
    if (lw.stil === "ruine" && bm === "platten") g.classList.add("steinringe");
    deckeZeichnen(lw, g, form.decke, el("path", { d: u.d, "clip-rule": regel }));
    const schnitte = u.ecken ? schnittKanten(lw, gestalt, u.ecken) : [];
    u.offen = offenerPfad(u.ecken, schnitte);
    const formRand = el("path", { d: u.offen || u.d, class: "form-rand", "fill-rule": regel });
    g.append(formRand);
    if (u.fugen) g.append(el("path", { d: u.fugen, class: "fuge" }));
    const rand = auswahl(eigen(form, "rand"), RAENDER);
    const randBild = rand ? randZeichnen(lw, rand, u, gestalt, wo, form.rand_material, form.rand_breite) : null;
    if (randBild) {
      // Der Rand traegt sein Zeichen selbst: der Player nennt "Wand" nur, wenn ein Stueck der Linie im Bild liegt.
      randBild.dataset.karte = `rand:${rand}`;
      g.append(randBild);
    }
    lw.formRaender.push({ anschluss: eigen(form, "anschluss") === true, d: u.d, regel, raender: [formRand, randBild].filter(Boolean) });
    if (form.zeitfenster) g.prepend(el("path", { d: u.d, "fill-rule": regel, fill: "#464452" }));
    if (form.zustaende || form.kacheln || form.zeitfenster) {
      g.dataset.formZeit = start - 1;
      formZustaende(lw, g, form, u);
      if (form.kacheln && bm === "sechseck") {
        const felder = el("g", { "clip-path": `url(#${clipId})` });
        kachelnZeichnen(lw, felder, form, u);
        g.append(felder);
      }
    }
    ausblenden(lw, g, schnitte, [u.x, u.y]);
    if (geschaetzt) lw.legende.add("geschaetzt");
    ziel.append(g);
    const titel = text(eigen(form, "titel"));
    const id = text(eigen(form, "id"));
    if (id && gefahr.has(id)) gefahrZeichnen(lw, u.d, regel, farbe, titel, u.x, u.y);
    else if (titel) lw.beschriftungen.push({ text: geschaetzt ? `≈ ${titel}` : titel, x: u.x, y: u.y, r: motiv ? u.r : 0, fest: !motiv, art: "name", flaeche_r: u.r, formZeit: g.dataset.formZeit });
  }

  // Ausweichorte eines Sektor-Namens: [Anteil des Radius, Anteil der Spanne], der erste ist der Standardplatz.
  const SEKTOR_NAME_ORTE = [[0.62, 0.5], [0.45, 0.5], [0.8, 0.3], [0.8, 0.7], [0.62, 0.3], [0.62, 0.7], [0.92, 0.5]];

  /**
   * Sektoren: Kreis in benannte Stuecke geteilt; Gefahr kommt aus der Szene. Der Name steht auf 0,8 r in der
   * Stueckmitte, liegt dort eine Figur, weicht er auf `SEKTOR_NAME_ORTE` aus.
   */
  function sektorenZeichnen(lw, form, wo, gefahr, ebene) {
    const m = lw.proj.ort(eigen(form, "mitte"));
    const r = zahl(eigen(form, "r"), 1);
    if (!m || r === null) return lw.problem(wo, "Mitte oder Radius fehlt");
    const rb = lw.proj.laenge(r);
    const teile = liste(eigen(form, "teile")).filter(istObjekt);
    const mitGefahr = teile.some((t) => gefahr.has(text(eigen(t, "id"))));
    teile.forEach((t, i) => {
      const von = zahl(eigen(t, "von"), -720, 720);
      const bis = zahl(eigen(t, "bis"), -720, 720);
      if (von === null || bis === null) return lw.problem(`${wo}.teile[${i}]`, "von/bis fehlt");
      const farbe = lw.farbe(eigen(t, "farbe"), "grau");
      const [a0, a1] = [lw.proj.winkel(von), lw.proj.winkel(bis)];
      const spanne = spanneVon(a0, a1);
      const d = kegelPfad(m.x, m.y, rb, a0, a1);
      const g = el("g", { class: "sektor", "data-art": "sektor" }, el("path", { d, class: farbe ? `sektor-flaeche f-${farbe}` : "sektor-flaeche" }));
      if (Object.hasOwn(MATERIAL, form.material)) g.append(el("path", { d, fill: materialMuster(lw.ziel, form.material), opacity: .42 }));
      if (farbe) g.append(el("path", { d: bogenPfad(m.x, m.y, rb, a0 + 2, spanne - 4), class: `sektor-bogen f-${farbe}` }));
      ebene.append(g);
      const name = text(eigen(t, "name"));
      const istGefahr = gefahr.has(text(eigen(t, "id")));
      const [x, y] = polar(m.x, m.y, rb * (istGefahr ? 0.62 : 0.8), a0 + spanne / 2);
      if (istGefahr) return gefahrZeichnen(lw, d, null, farbe, name, x, y);
      if (mitGefahr) lw.legende.add("sicher");
      const orte = SEKTOR_NAME_ORTE.map(([f, w]) => polar(m.x, m.y, rb * f, a0 + spanne * w));
      if (name || mitGefahr) lw.beschriftungen.push({ text: name, x, y, r: 0, fest: true, art: mitGefahr ? "sicher" : "name", orte });
    });
    // Fugen zuletzt, damit sie ueber den Flaechen liegen.
    for (const t of teile) {
      const von = zahl(eigen(t, "von"), -720, 720);
      if (von !== null) ebene.append(el("path", { d: `M${p([m.x, m.y])}L${p(polar(m.x, m.y, rb, lw.proj.winkel(von)))}`, class: "fuge" }));
    }
  }

  /** Weg mit Wegpunkten (z. B. Escort): breites Band, gestrichelte Mittellinie, auf Wunsch mit Rand (Wand ...). */
  function wegZeichnen(lw, form, wo, ebene, gefahr) {
    const punkte = punkteVon(lw, eigen(form, "punkte"));
    if (!punkte || punkte.length < 2) return lw.problem(wo, "mindestens zwei Wegpunkte noetig");
    const d = `M${punkte.map((q) => p([q.x, q.y])).join("L")}`;
    const breite = lw.proj.laenge(zahl(eigen(form, "breite"), 1) ?? 200);
    const geschaetzt = eigen(form, "quelle") === "geschaetzt";
    const g = el("g", { class: `arena-form form-weg${geschaetzt ? " geschaetzt" : ""}`, "data-art": "weg" });
    const rand = auswahl(eigen(form, "rand"), RAENDER.filter((r) => r !== "dornen"));
    if (rand) {
      lw.legende.add(`rand:${rand}`);
      g.append(el("path", { d, class: `weg-rand weg-${rand}`, "stroke-width": breite + 1.4, stroke: rand === "lava" ? lw.muster("gefahr", "orange") : null, "data-karte": `rand:${rand}` }));
    }
    const material = materialVon(form, lw.stil);
    const w = Math.atan2(punkte[1].y - punkte[0].y, punkte[1].x - punkte[0].x) * 180 / Math.PI;
    const band = el("path", { d, class: "weg-band", "stroke-width": breite });
    if (material) band.style.stroke = materialMuster(lw.ziel, material, rund(w + 90));
    g.append(band);
    if (form.decke) {
      const bandPfad = punkte.slice(1).map((b, i) => {
        const a = punkte[i];
        const w = Math.atan2(b.y - a.y, b.x - a.x);
        const dx = Math.sin(w) * breite / 2, dy = Math.cos(w) * breite / 2;
        return vieleckPfad([[a.x + dx, a.y - dy], [b.x + dx, b.y - dy], [b.x - dx, b.y + dy], [a.x - dx, a.y + dy]]);
      }).join("");
      deckeZeichnen(lw, g, form.decke, el("path", { d: bandPfad + punkte.map((q) => kreisPfad(q.x, q.y, breite / 2)).join("") }));
    }
    // Keine Wellenstriche quer zum Wasser: in einer engen Kurve faecherten sie innen zu einem hellen Keil, der wie
    // ein Gefahrenkegel aussah. Das Wasser zeigt sein Muster im Band.
   if (!material) g.append(el("path", { d, class: "weg-mitte" }));
    const wort = text(eigen(form, "legende"));
    if (wort) formNameMerken(lw, wort, { gestalt: "weg", material });
    if (geschaetzt) lw.legende.add("geschaetzt");
    ebene.append(g);
    const titel = text(eigen(form, "titel"));
    const mitte = punkte[Math.floor((punkte.length - 1) / 2)];
    const id = text(eigen(form, "id"));
    if (id && gefahr.has(id)) {
      lw.ebene.gefahr.append(el("path", { d, class: "gefahr-weg", stroke: lw.muster("gefahr", "rot"), "stroke-width": breite }));
      lw.legende.add("gefahr");
      lw.beschriftungen.push({ text: titel, x: mitte.x, y: mitte.y, r: 0, fest: true, art: "gefahr" });
    } else if (titel) lw.beschriftungen.push({ text: titel, x: mitte.x, y: mitte.y, r: breite / 2, art: "name" });
  }

  /** Einschub: Rahmen in seiner Bildecke, Boden darin, Titel daneben. Orte im Weltkreis landen hier (projektion). */
  function einschubZeichnen(lw, form, wo, ebene, start, gefahr) {
    const e = lw.proj.einschuebe.find((x) => x.form === form);
    if (!e) return lw.problem(wo, "Mitte, Radius oder Ecke fehlt (oder Ecke doppelt)");
    const u = { d: kreisPfad(e.x, e.y, e.r), x: e.x, y: e.y, r: e.r };
    ebene.append(el("path", { d: kreisPfad(e.x, e.y, e.r + 1.1), class: "einschub-grund" }));
    flaeche(lw, ebene, "kreis", { ...form, titel: null }, u, start, wo, gefahr);
    ebene.append(el("path", { d: kreisPfad(e.x, e.y, e.r + 1.1), class: "einschub-rahmen" }));
    lw.hindernisse.push({ x0: e.x - e.r - 1.2, y0: e.y - e.r - 1.2, x1: e.x + e.r + 1.2, y1: e.y + e.r + 1.2, von: form, einschub: e });
    const titel = text(eigen(form, "titel"));
    if (titel) lw.beschriftungen.push({ text: titel, x: e.x, y: e.y, r: e.r + 1.2, art: "name", seite: e.ecke.startsWith("oben") ? "unten" : "oben", von: form });
  }

  /**
   * Eine Arena-Form zeichnen. `gefahr` ist die Menge der ids (Sektor-Teile oder Formen), die in dieser Szene Schaden
   * machen. Unvollstaendige Formen werden ausgelassen und gemeldet.
   */
  function formZeichnen(lw, form, wo, gefahr = new Set(), start = 1) {
    const art = auswahl(eigen(form, "art"), FORM_ARTEN);
    if (!art) return lw.problem(wo, "unbekannte Form");
    const ebene = lw.ebene[auswahl(eigen(form, "ebene"), ["boden", "zonen"]) || "boden"];
    if (art === "sektoren") return sektorenZeichnen(lw, form, wo, gefahr, ebene);
    if (art === "weg") return wegZeichnen(lw, form, wo, ebene, gefahr);
    if (art === "einschub") return einschubZeichnen(lw, form, wo, ebene, start, gefahr);
    const u = umriss(lw, art, form);
    if (!u) return lw.problem(wo, "Angaben fehlen oder ungueltig");
    // Bodenmuster eines Rings oder einer Sichel liegt um die Mitte der ganzen Form, nicht um den Beschriftungspunkt.
    const m = lw.proj.ort(eigen(form, "mitte"));
    const r = zahl(eigen(form, "r"), 1);
    if (m && r !== null) Object.assign(u, { mx: m.x, my: m.y, mr: lw.proj.laenge(r) });
    flaeche(lw, ebene, art, form, u, start, wo, gefahr);
  }

  /**
   * Eine Form mit `anschluss` (Nische an einer Speerwand) geht offen in die beruehrten Formen ueber: Masken nehmen
   * den Rand dazwischen weg, die Partnerform bekommt dafuer einen schmalen Saum.
   */
  function anschluesseOeffnen(lw) {
    const alle = lw.formRaender;
    for (const a of alle) {
      const partner = a.anschluss ? alle.filter((b) => b !== a) : alle.filter((b) => b.anschluss && b !== a);
      if (!partner.length || !a.raender.length) continue;
      const id = lw.neueId("anschluss");
      lw.ziel.defs.append(el("mask", { id, maskUnits: "userSpaceOnUse", x: -1e4, y: -1e4, width: 2e4, height: 2e4 },
        el("rect", { x: -1e4, y: -1e4, width: 2e4, height: 2e4, fill: "white" }),
        ...partner.map((b) => el("path", { d: b.d, "fill-rule": b.regel, fill: "black", stroke: "black", "stroke-width": 1.4 }))));
      for (const e of a.raender) e.setAttribute("mask", `url(#${id})`);
    }
  }

  /**
   * Im Ausschnitt eines Schritts ragen Formen ueber den Bildrand: jede wird am Rahmen abgeschnitten, damit das SVG
   * nur zeigt, was im Ausschnitt liegt (auch fuer getBBox).
   */
  function zuschneiden(lw) {
    if (!lw.proj.zuschnitt) return;
    const id = lw.neueId("ausschnitt");
    lw.ziel.defs.append(el("clipPath", { id }, el("rect", { x: 0, y: 0, width: lw.proj.breite, height: lw.proj.hoehe })));
    for (const name of ["boden", "zonen", "gefahr"]) {
      for (const g of lw.ebene[name].querySelectorAll("[data-art]")) g.setAttribute("clip-path", `url(#${id})`);
    }
  }

  /**
   * Legendenbild einer benannten Form (`formNameMerken`): Kreis, Ring, Band (Weg) oder Feld in ihrer Farbe mit Muster,
   * ihr Bodenmuster und ihr Umriss, dieselben Klassen wie in der Skizze.
   */
  function formBild(lw, { gestalt, farbe, muster: bm, material, motiv }) {
    const svg = el("svg", { viewBox: "0 0 10 10", width: 28, height: 28, class: "legende-bild", "aria-hidden": "true" });
    const defs = el("defs");
    svg.append(defs);
    if (gestalt === "weg") {
      svg.append(el("path", { d: "M2 9L8 1", stroke: materialMuster(musterZiel(defs), material, 37), "stroke-width": 4 }));
      return svg;
    }
    // Ring und Sichel als Ring, Kreis als Kreis, alle eckigen Formen (Vieleck, Rechteck, Raster) als Feld.
    const ring = ["ring", "sichel"].includes(gestalt);
    const d = ring ? kreisPfad(5, 5, 4) + kreisPfad(5, 5, 2.2) : gestalt === "kreis" ? kreisPfad(5, 5, 4) : "M1 1H9V9H1Z";
    const regel = ring ? "evenodd" : null;
    const ziel = musterZiel(defs);
    const f = farbe && lw.farben.has(farbe) ? farbe : null;
    svg.append(el("path", { d, class: f ? `form-farbe f-${f}` : "boden-flaeche", "fill-rule": regel }));
    if (material) svg.append(el("path", { d, "fill-rule": regel, fill: materialMuster(ziel, material, 0, f), opacity: f ? .48 : 1 }));
    if (f) svg.children[1].style.fillOpacity = ".86";
    const m = f && lw.farben.get(f).muster;
    if (m) svg.append(el("path", { d, fill: muster(ziel, m, f), class: "farb-muster", "fill-rule": regel }));
    if (bm && BODEN_MUSTER.slice(0, 3).includes(bm)) {
      const id = `${ziel.vorsatz}-formbild`;
      defs.append(el("clipPath", { id }, el("path", { d, "clip-rule": regel })));
      svg.append(el("g", { "clip-path": `url(#${id})` }, bodenmuster(bm, { x: 5, y: 5, r: 4 }, 1)));
    }
    if (motiv) svg.append(gravur(motiv, { x: 5, y: 5, r: 4 }));
    svg.append(el("path", { d, class: "form-rand", "fill-rule": regel, "stroke-width": 0.5 }));
    return svg;
  }

  /* ---------- Nordpfeil und Uebersicht ---------- */

  /** Ecke des Nordpfeils: die erste, in der kein Einschub steht (`proj.einschuebe`). */
  function nordEcke(lw) {
    return ECKEN.find((e) => !lw.proj.einschuebe.some((x) => x.ecke === e)) || ECKEN[0];
  }

  // Punkte der Uebersicht in Bild-Einheiten der Skizze: Figuren gross genug zum Erkennen, Rest kleiner.
  const UEBERSICHT_PUNKT = { du: [1.4, "du-punkt"], boss: [1.5, "boss-koerper"], add: [1.1, "boss-koerper"], eingang: [1.3, "eingang-punkt"], merkpunkt: [1, "merkpunkt-punkt"] };
  const UEBERSICHT_REST = [0.9, "gruppe-punkt"];

  /**
   * Kleine Uebersicht der ganzen Arena, wenn die Skizze einen Ausschnitt zeigt: eigenes svg ausserhalb der Szene, im
   * Massstab der Skizze, mit dem Ausschnitt als Rahmen. `eintraege`: [{welt: [x, y], art, r, farbe, szene}].
   */
  function uebersichtZeichnen(lw, arena, eintraege, ausschnitt, anteil) {
    const ohneEinschub = { ...arena, formen: liste(eigen(arena, "formen")).filter((f) => eigen(f, "art") !== "einschub") };
    const klein = leinwand(ohneEinschub, { px: 160 });
    liste(ohneEinschub.formen).forEach((f, i) => formZeichnen(klein, f, `uebersicht.formen[${i}]`));
    const b = lw.proj.breite * anteil;
    const s = b / klein.proj.breite;
    const h = klein.proj.hoehe * s;
    const bild = (q) => [q.x * s, q.y * s];
    // Hochkant (halbe Plattform) passt sie in ein Quadrat dieser Breite: sonst schoebe sie die Schritte weit nach unten.
    const breite = Number(lw.svg.getAttribute("width")) * anteil * Math.min(1, b / h);
    const g = el("svg", { viewBox: `0 0 ${rund(b)} ${rund(h)}`, width: Math.round(breite), class: "arena-uebersicht", "data-art": "uebersicht", "aria-hidden": "true" });
    g.append(el("rect", { width: b, height: h, class: "einschub-grund" }));
    const grund = el("g", { transform: `scale(${rund(s)})` });
    grund.append(klein.svg.querySelector("defs"), ...["boden", "zonen"].map((name) => klein.ebene[name]));
    g.append(grund);
    for (const e of eintraege) {
      const q = klein.proj.ort(e.welt);
      if (!q) continue;
      const [x, y] = bild(q);
      const r = zahl(e.r, 1);
      if (r !== null) {
        const farbe = lw.farbe(e.farbe, "orange");
        g.append(el("circle", { cx: x, cy: y, r: Math.max(0.6, klein.proj.laenge(r) * s), class: `telegraph-flaeche${farbe ? ` f-${farbe}` : ""}`, "data-uebersicht-szene": e.szene }));
        continue;
      }
      const [pr, klasse] = UEBERSICHT_PUNKT[e.art] || UEBERSICHT_REST;
      g.append(el("circle", { cx: x, cy: y, r: pr, class: klasse, "data-uebersicht-szene": e.szene }));
    }
    const rahmen = rechteckVon(ausschnitt)?.slice();
    if (rahmen) {
      if (!arena.drehung) {
        const [links, , rechts] = lw.proj.rechteckWelt();
        const rand = (rechts - links) * RAND / lw.proj.breite;
        rahmen[0] = links + rand;
        rahmen[2] = rechts - rand;
      }
      const ecken = [[rahmen[0], rahmen[1]], [rahmen[2], rahmen[1]], [rahmen[2], rahmen[3]], [rahmen[0], rahmen[3]]];
      g.append(el("path", { d: vieleckPfad(ecken.map((w) => bild(klein.proj.ort(w)))), class: "ausschnitt-rahmen" }));
    }
    g.append(el("rect", { width: b, height: h, class: "einschub-rahmen" }));
    return g;
  }

  return {
    BREITE,
    SCHRIFT_PX,
    EBENEN,
    ECKEN,
    MUSTER,
    el,
    polar,
    kreisPfad,
    kegelPfad,
    sichelPfad,
    bogenPfad,
    vieleckPfad,
    zufall,
    leinwand,
    musterZiel,
    materialVon,
    materialMuster,
    muster,
    umriss,
    richtungVon,
    formZeichnen,
    anschluesseOeffnen,
    formBild,
    zuschneiden,
    nordEcke,
    uebersichtZeichnen,
    pruefen: { istZahl, istObjekt, eigen, zahl, text, regelText, liste, auswahl, rund },
  };
})();

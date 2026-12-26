/* Zeichen-Engine der Boss-Guides, Teil 2: zeichnet Figuren, Telegraphen, Bewegung und Texte einer Szene auf die
   Leinwand aus arena_grund.js, setzt die Beschriftungen ueberlappungsfrei und baut Nordpfeil und Legende.
   Einstieg: `ArenaTeile.zeichnen(arena, szene, {px, titel, farben, bossname, bossbild})` -> {svg, legende,
   probleme}. Es gelten die Regeln aus arena_grund.js. */

const ArenaTeile = (() => {
  const { el, polar, kreisPfad, kegelPfad, bogenPfad, vieleckPfad, zufall, pruefen } = ArenaGrund;
  const { istObjekt, eigen, zahl, text, regelText, liste, auswahl, rund } = pruefen;
  const t = (schluessel, werte) => App.t(`arena.${schluessel}`, werte);
  // Obergrenzen gegen riesige fremde Dateien: mehr zeichnet keine sinnvolle Skizze.
  const MAX_OBJEKTE = 200;
  const MAX_FORMEN = 100;
  const MARKER = ["pfeil", "kreis", "herz", "quadrat", "stern", "dreieck", "spirale", "x"];
  const SILHOUETTEN = ["humanoid", "konstrukt", "bestie", "geist", "klein", "wurm", "pawn", "pride", "saul", "enforcer", "enervator", "golem", "jotun", "hydra", "wyvern", "flamme", "spinne"];
  const FUELLUNGEN = ["gefuellt", "umriss", "laedt"];
  const verhalten = (o) => eigen(eigen(o, "verhalten"), "art");
  const SEITEN = ["unten", "oben", "rechts", "links"];
  /**
   * Reihenfolge der Legende (Farben folgen danach). Offen vorn stehen die wichtigsten (`WICHTIG`); bei `legende_max`
   * nur so viele, der Rest dahinter.
   */
  const LEGENDE = ["boss", "du", "gruppe", "spieler", "gefressen", "verbuendet", "breakbar", "blick", "geschosse", "wegvorschau", "gefahrenbahn", "flugbahn", "marker", "gefahr", "sicher", "pfeil", "pfeil:gegner", "pfeil:teleport", "pfeil:stoss", "ziel", "waechst", "schrumpft", "wandert", "laeuft", "dreht", "wechsel", "geschaetzt", "ungefaehr", "boden:teilen", "boden:hinein", "boden:teleport", "boden:warnung", "boden:pfuetze", "boden:gift", "boden:leuchtend", "rand:lava", "rand:dornen", "rand:abgrund", "rand:wand", "ausschnitt", "eingang", "merkpunkt", "eisbrocken"];
  // Was ein Anfaenger zuerst verstehen muss: Gefahr, wo er steht und hinlaeuft, wo er hinein muss und mit wie vielen,
  // dann der Rest. Figuren und Pfeile mit festem Legendenwort, das `legende` am Akteur ersetzt.
  const FIGUR_WORT = ["boss", "gruppe", "spieler", "verbuendet", "pfeil"];
  // Zeichen, die die Zeichnung selbst erklaeren (kein Ding im Spiel): in der Kurzlegende klein in der Zeile "Hilfen:"
  // unter den Eintraegen der Szene (hoechstens 8 Haupteintraege je Schritt).
  const HILFEN = ["ziel", "wegvorschau", "ungefaehr", "geschaetzt", "blick", "gefahrenbahn", "flugbahn"];
  const WICHTIG = ["gefahr", "du", "pfeil", "waechst", "schrumpft", "wandert", "laeuft", "dreht", "wechsel", "boden:teilen", "boden:hinein", "anzahl", "sicher", "ziel", "pfeil:gegner", "boden:warnung", "boden:leuchtend", "boden:gift", "boden:pfuetze", "boden:teleport", "pfeil:teleport", "marker"];
  // Bodenarten (Schema objekt.boden) mit ihrer Spielfarbe, wenn das Objekt und seine Mechanik keine nennen.
  const BODEN_FARBE = { teilen: "gruen", teleport: "blau", warnung: "orange", pfuetze: "schwarz", gift: "gruen", leuchtend: "rot" };
  const BODEN = Object.keys(BODEN_FARBE);
  // Bildadresse relativ zur Seite (z. B. bilder/bosse/deimos_marke.webp): kein Schema, kein "..", keine Wurzel.
  const BILD = /^[a-z0-9_-]+(\/[a-z0-9_-]+)*\.webp$/;
  /** Adresse eines mitgelieferten Bildes oder null (fremde Werte werden nie zur Adresse). */
  const bildAdresse = (v) => (typeof v === "string" && BILD.test(v) ? v : null);
  // Pfeilarten (Schema objekt.bewegung): eigener Laufweg, Weg eines Gegners, Sprung ohne Laufweg.
  const BEWEGUNGEN = ["laufweg", "gegner", "teleport", "stoss"];
  // Kugel-Schweif in Schriftgroessen: Laenge hinter dem Hof, Ueberstand ueber den Schadensring, halbe Breite am Kern.
  const SCHWEIF = { laenge: 2, ueber_ring: 1.2, halbe_breite: 0.45 };

  const p = ([x, y]) => `${rund(x)} ${rund(y)}`;

  /** Rechteck fuer die Ueberlappungspruefung. */
  const kasten = (x, y, b, h, von = null) => ({ x0: x - b / 2, y0: y - h / 2, x1: x + b / 2, y1: y + h / 2, von });
  const flaecheVon = (a, b) => Math.max(0, Math.min(a.x1, b.x1) - Math.max(a.x0, b.x0)) * Math.max(0, Math.min(a.y1, b.y1) - Math.max(a.y0, b.y0));
  /** Figur als Hindernis fuer Beschriftungen merken; den Kasten traegt auch das Element (Messung in sichtpruefung_guide). */
  function hindernis(lw, x, y, b, h, von) {
    const k = kasten(x, y, b, h, von);
    lw.hindernisse.push(k);
    von.setAttribute("data-kasten", [k.x0, k.y0, k.x1, k.y1].map(rund).join(" "));
  }

  /**
   * Koerper einer Figur oder eines Symbols merken (`data-koerper`, x0 y0 x1 y1 im Bild), ohne Breakbar, Leuchten und
   * Kopfzeichen, die `data-kasten` spaeter ueberschreiben koennen.
   */
  function koerper(lw, x, y, b, h, g) {
    hindernis(lw, x, y, b, h, g);
    g.setAttribute("data-koerper", g.getAttribute("data-kasten"));
  }

  // Radius und Farbe stehen schon am Objekt: guide_ansicht.py setzt die der Mechanik ein, wenn das Objekt keine hat.
  const radius = (o) => zahl(eigen(o, "r"), 1);
  /**
   * Spielfarbe des Objekts oder `standard`. Die erste je Objekt merkt sich `lw.farbeVon`: ein Farbwechsel
   * (`farbfolge`) beginnt in der gezeichneten Farbe, auch ohne eigene `farbe`.
   */
  function farbe(lw, o, standard) {
    const f = lw.farbe(eigen(o, "farbe"), standard);
    if (f && lw.farbeVon && !lw.farbeVon.has(o)) lw.farbeVon.set(o, f);
    return f;
  }

  /** Flaeche in einer Spielfarbe: Grundton plus eigenes Muster (nie nur Farbe). */
  function farbFlaeche(lw, o, d, f, klasse, regel = null) {
    if (o.fuellung === "umriss") return [];
    const teile = [el("path", { d, class: `${klasse}${f ? ` f-${f}` : ""}`, "fill-rule": regel })];
    const material = ArenaGrund.materialVon(o);
    if (material) {
      teile.push(el("path", { d, class: `material-feld stoff-${material}`, "fill-rule": regel, fill: ArenaGrund.materialMuster(lw.ziel, material, 0, f) }));
    } else if (o.art === "strahl" && f === "orange") {
      teile.push(el("path", { d, class: "material-feld", fill: lw.muster("gefahr", f) }));
    }
    const url = lw.farbMuster(f);
    if (url) {
      teile.push(el("path", { d, fill: url, class: "farb-muster", "fill-rule": regel }));
      // Gestalten je Farbe: hat eine Farbe nur eine (alles Kreise), zeigt ihr Legendenbild diese Form (legendenForm).
      if (!lw.farbFormen.has(f)) lw.farbFormen.set(f, new Set());
      lw.farbFormen.get(f).add(gestaltVon(o, o.art));
    }
    return teile;
  }

  /**
   * Form fuer das Legendenbild (`legendenForm`): ein Bodenfeld ohne Punkte ist ein Kreis, mit Punkten ein Vieleck.
   */
  function gestaltVon(o, art) {
    if (art !== "bodenfeld") return art;
    return Array.isArray(eigen(o, "punkte")) ? "vieleck" : "kreis";
  }

  /**
   * Wirbel eines Portals (`effekt: portal`): dunkler Grund mit Sternen in einer Spirale. Skizze und Legende zeichnen
   * ihn gleich.
   */
  function portalTeile(x, y, r) {
    return [el("circle", { cx: x, cy: y, r: r * .92, class: "portal-grund" }), ...Array.from({ length: 13 }, (_, i) => {
      const [cx, cy] = polar(x, y, r * (.19 + .05 * i), 137 * i);
      return el("circle", { cx, cy, r: r * .034, class: "portal-stern" });
    })];
  }
  const fk = (f) => (f ? ` f-${f}` : "");

  /* ------------------------------------------------------------ Figuren */

  // Silhouetten werden rechts gezeichnet und gespiegelt, damit sie sicher symmetrisch bleiben.
  const spiegel = (rechts) => {
    const links = rechts.slice(1, -1).reverse().map(([x, y]) => [-x, y]);
    return `M${[...rechts, ...links].map(([x, y]) => `${x} ${y}`).join("L")}Z`;
  };
  /** Silhouetten der Adds im Feld etwa -4..4 x -8..8 (Mitte = Ort). */
  const ADD_FORMEN = {
    humanoid: spiegel([[0, -7.6], [0.8, -7.2], [2.6, -6.5], [3.7, -2.6], [4, 1.1], [3.1, 1.3], [2.5, -1.8], [1.9, -0.6], [1.5, 2.2], [2.1, 3.4], [2.1, 8.2], [0.5, 8.2], [0.4, 3.8]]),
    konstrukt: spiegel([[0, -8], [1.8, -8], [1.8, -5.6], [4.4, -5.6], [4.4, 1.4], [3, 1.4], [3, 3], [3.2, 8], [0.8, 8], [0.8, 3.4]]),
    bestie: spiegel([[0, -3.4], [2.6, -3.8], [4, -6.4], [4.6, -3], [5.2, 0.6], [4.4, 5.6], [3.2, 5.6], [3, 2.4], [1, 2.8]]),
    geist: spiegel([[0, -8], [2.4, -7.2], [3.6, -4.2], [3.8, 4], [4.2, 7.6], [2.8, 6.4], [1.4, 7.8], [0, 6.4]]),
    klein: spiegel([[0, -3.2], [1.4, -3.6], [2.4, -5.2], [2.8, -2.6], [3.2, 0.8], [2.4, 3.8], [0, 4.2]]),
    // Wurm, der aus dem Boden ragt (Fleischwurm): Leib senkrecht, oben nach rechts gebogen, Maul offen nach rechts
    // unten, unten breiter Fuss. Nicht gespiegelt: ein symmetrischer Kopf las sich wie Ohren.
    pawn: "M-4 7L-2 4 -1 -1C-7 -8 7 -8 1 -1L2 4 4 7Z",
    pride: "M0 -9L3 -6 2 -3 5 -5 3 1 4 7 0 5 -4 7 -3 1 -5 -5 -2 -3 -3 -6Z",
    saul: "M-3 -6L0 -9 3 -6 2 -4 5 -2 3 4 1 2 3 7H-3L-1 2 -3 4 -5 -2 -2 -4Z",
    enforcer: "M-5 -8L-1 -5 0 -9 1 -5 5 -8 4 0 2 -1 3 8 0 5 -3 8 -2 -1 -4 0Z",
    enervator: "M-4 6L-1 1 -5 -5 -3 -8 0 -5 3 -8 5 -5 1 1 4 6 0 8Z",
    golem: "M-4 7L-3 1 -5 3 -6 -3 -2 -6 0 -8 2 -6 6 -3 5 3 3 1 4 7 0 4Z",
    jotun: "M-5 7L-2 0 -5 -1 -4 -6 -2 -5 0 -8 3 -5 5 -5 5 0 3 1 4 7 0 3Z",
    hydra: "M-3 7L-2 0 -6 -5 -4 -7 -1 -3 0 -9 2 -7 1 -2 5 -7 6 -4 2 1 3 7Z",
    wyvern: "M0 8L-2 0 -6 2 -5 -6 -1 -2 0 -8 1 -2 5 -6 6 2 2 0Z",
    flamme: "M0 8Q-7 6 -4 -5L-2 -1 1 -9 3 -2 5 -4Q7 6 0 8Z",
    spinne: "M-1 -5L1 -5 2 -2 5 -6 3 -1 6 1 3 1 5 6 2 4 0 7 -2 4 -5 6 -3 1 -6 1 -3 -1 -5 -6 -2 -2Z",
    wurm: "M-3.8 8L-2.2 6.6L-1.7 3L-1.6 -1L-1.4 -4.6L-0.6 -6.8L0.8 -7.9L2.6 -7.6L3.8 -6.2L4.4 -4.2L2.8 -4.6L3.9 -2.9L2.4 -3L1.4 -3.8L1.4 -1L1.6 3L2.2 6.6L3.8 8Z",
  };

  // Groesse von Boss und Adds (Schema `groesse`) als Faktor auf die feste Figur; normal = wie bisher.
  const GROESSEN = { klein: 0.7, normal: 1, gross: 1.45, riesig: 2 };
  const groesse = (o) => GROESSEN[auswahl(eigen(o, "groesse"), Object.keys(GROESSEN)) || "normal"];

  /**
   * Gestalt einer Figur: Zeichnung im eigenen Feld um (0, 0) und ihr Kasten {b, h, dy, r} (Hindernis und Abstand des
   * Namens). Hier entscheidet sich, WIE eine Figur aussieht; Ort, Groesse und Name regelt `figur`.
   */
  // Boss und Einzelmarke sind rund und teilen einen Kasten, damit Namen und Kopfzeichen mit und ohne Bild am selben
  // Platz stehen. guide_regeln.json `skizze.figuren` haelt dieselben Masse fuer guide_zoom.py.
  const BOSS_KASTEN = { b: 19, h: 19, dy: 0, r: 9.5 };
  // Massstab der Boss-Figur: in einer Szene kleiner (dort zaehlen Wege und Flaechen), auf der Karte wie die Marke.
  const BOSS_MASS = { szene: 0.39, szene_marke: 0.45, karte: 0.55 };
  const ADD_KASTEN = { b: 9, h: 19, dy: -0.5, r: 8.5 };

  // Kern des Bosses: Krone mit zwei Hoernern. Ein Totenkopf las sich als "tot" und bedeutet in der Szene Gift.
  const BOSS_KRONE = {
    hoerner: "M-2.3 -.2C-4.3 -.9 -5.2 -2.9 -4.6 -5.3C-4 -3.6 -3.1 -2.6 -1.5 -2.1ZM2.3 -.2C4.3 -.9 5.2 -2.9 4.6 -5.3C4 -3.6 3.1 -2.6 1.5 -2.1Z",
    krone: "M-3.1 3.9V-.4L-1.5 1.2 0 -2.6 1.5 1.2 3.1 -.4V3.9Z",
    band: "M-3.1 2.4H3.1",
  };

  function bossGestalt() {
    return {
      teile: [
        el("circle", { r: 8, class: "boss-koerper" }),
        el("circle", { r: 6.9, stroke: "#ffad7d", "stroke-width": .42, fill: "#681f29" }),
        ...[0, 90, 180, 270].map((w) => el("path", { d: "M-1.3 -7.3L0 -9.4 1.3 -7.3 0 -6.5Z", fill: "#ffe1aa", transform: `rotate(${w})` })),
        el("path", { d: BOSS_KRONE.hoerner, class: "boss-kern boss-horn" }),
        el("path", { d: BOSS_KRONE.krone, class: "boss-kern" }),
        el("path", { d: BOSS_KRONE.band, class: "boss-krone-band" }),
      ],
      kasten: BOSS_KASTEN,
    };
  }

  /** Zackenring am Boden (x-Radius rx, y-Radius ry, Mitte cy): Fuss eines Gegners, rund ist der der Verbuendeten. */
  function zackenring(cy, rx, ry, n = 12) {
    return vieleckPfad(Array.from({ length: n * 2 }, (_, i) => {
      const w = (i * Math.PI) / n;
      const s = i % 2 ? 0.62 : 1;
      return [rx * s * Math.cos(w), cy + ry * s * Math.sin(w)];
    }));
  }

  /**
   * Gegner (Add): Silhouette ueber einem Zackenring. Verbuendete stehen in einem hellen Oval mit Plus-Abzeichen,
   * damit die Form sie trennt, nicht nur die Farbe.
   */
  function addGestalt(art, f) {
    return {
      teile: [
        el("path", { d: zackenring(7.6, 5, 1.5), class: `add-zacken${fk(f)}` }),
        art === "humanoid" ? el("circle", { cy: -9.2, r: 1.4, class: `add-koerper${fk(f)}` }) : null,
        el("path", { d: ADD_FORMEN[art], class: `add-koerper${fk(f)}` }),
        el("path", { d: "M0 -4.4L0.9 -2.6L0 -0.8L-0.9 -2.6Z", class: "add-kern" }),
      ],
      kasten: ADD_KASTEN,
    };
  }

  /**
   * Verbuendete Figur (NPC, den die Gruppe begleitet oder schuetzt): Silhouette wie ein Gegner, aber hell, im Oval
   * mit Ring am Boden und Plus-Abzeichen. Eine verbuendete Kreatur traegt die Silhouette ihrer Gestalt.
   */
  function verbuendetGestalt(art = "humanoid") {
    return {
      teile: [
        el("ellipse", { cy: -.9, rx: 6.2, ry: 9.8, class: "verbuendet-hof" }),
        el("ellipse", { cy: 7.8, rx: 4.4, ry: 1.3, class: "verbuendet-ring" }),
        art === "humanoid" ? el("circle", { cy: -9.2, r: 1.4, class: "verbuendet-koerper" }) : null,
        el("path", { d: ADD_FORMEN[art], class: "verbuendet-koerper" }),
        el("circle", { cx: 4.2, cy: -6.4, r: 2.3, class: "verbuendet-abzeichen" }),
        el("path", { d: "M4.2 -7.8V-5M2.8 -6.4H5.6", class: "verbuendet-plus" }),
      ],
      kasten: ADD_KASTEN,
    };
  }

  /** Runde Chibi-Marke des Bosses (mitgelieferte Datei, Adresse aus `bildAdresse`) mit dunklem Grund darunter. */
  function markeGestalt(adresse) {
    return {
      teile: [
        el("circle", { r: 8, class: "boss-marke-grund" }),
        el("image", { href: adresse, x: -7.6, y: -7.6, width: 15.2, height: 15.2, class: "boss-marke" }),
      ],
      // Derselbe Kasten wie die Silhouette (die Marke passt ganz hinein): Namen stehen mit und ohne Bild am selben
      // Platz.
      kasten: BOSS_KASTEN,
    };
  }

  /** Teil einer Guide-Szene (szene_player.js)? Dann setzt der Player je Bild Lage und Groesse, die Engine zeichnet einmal. */
  const inSzene = (o) => Boolean(text(eigen(o, "szene_id")));

  /**
   * Leuchten unter Boss oder Du oder unter einem Symbol mit Nummer: Kreis mit radialem Verlauf (einmal je Skizze in
   * defs). Kein SVG-Filter, weil Filter auf bewegten Teilen jedes Bild neu gerechnet werden. `f`: Spielfarbe.
   */
  function leuchten(lw, q, r, art, f = null) {
    const schluessel = f ? `leuchten-${art}-${f}` : `leuchten-${art}`;
    if (!lw.ziel.cache.has(schluessel)) {
      const id = lw.neueId(schluessel);
      const stopps = [0, 0.55, 1].map((stelle, i) => el("stop", { offset: stelle, class: `leuchten-${art}-${i}` }));
      lw.ziel.defs.append(el("radialGradient", { id, class: f ? `f-${f}` : null }, ...stopps));
      lw.ziel.cache.set(schluessel, `url(#${id})`);
    }
    return el("circle", { cx: q.x, cy: q.y, r, fill: lw.ziel.cache.get(schluessel), class: "leuchten" });
  }

  /**
   * Figur am Ort q im Massstab s: Gestalt zeichnen, als Hindernis merken; gibt den Abstand fuer den Namen zurueck. Ein
   * Gegner einer Szene mit `breakbar` bekommt den Balken ueber dem Kasten.
   */
  function figur(lw, q, g, gestalt, s, o = null) {
    g.append(el("g", { transform: `translate(${rund(q.x)} ${rund(q.y)}) scale(${rund(s)})` }, ...gestalt.teile));
    const { b, h, dy, r } = gestalt.kasten;
    koerper(lw, q.x, q.y + dy * s, b * s, h * s, g);
    if (o && inSzene(o) && eigen(o, "breakbar") === true) breakbar(lw, q.x, q.y + (dy - h / 2) * s, b * s, g);
    return r * s;
  }

  /** Pfeilspitze der Blickrichtung um (x, y): Spitze im Abstand r + 2,4 im Bildwinkel w, Fuss im Abstand r. */
  const blickPfad = (x, y, r, w) => vieleckPfad([polar(x, y, r + 2.4, w), polar(x, y, r, w + 24), polar(x, y, r + 0.7, w), polar(x, y, r, w - 24)]);

  /**
   * Blickrichtung einer Figur (`blick`, Grad in der Welt): Pfeilspitze am Rand der Figur. Der Player dreht die Gruppe
   * `.blick` je Bild um den Ort der Figur und blendet sie ohne Blick aus.
   */
  function blickZeichnen(lw, o, q, g, r, art) {
    const w = zahl(eigen(o, "blick"), -720, 720);
    if (w === null || !inSzene(o)) return;
    // `data-spitze`: Abstand der Spitze von der Mitte, dort beginnt im Player die Blicklinie zum Ziel.
    const blick = el("g", { class: "blick", "data-blick": w, "data-spitze": rund((r ?? 3.3) + 2.4) }, el("path", { d: blickPfad(q.x, q.y, r ?? 3.3, lw.proj.winkel(w)), class: "blick-pfeil" }));
    // Spieler und Dinge mit Blick bekommen einen hellen, gestrichelten Sichtkegel, damit er sich nicht wie eine
    // Schadensflaeche liest. Gegner nicht: bei ihnen hiesse ein Kegel Angriff. Er dreht im Player mit dem Pfeil.
    if (["du", "spieler", "objekt"].includes(art)) {
      const [a, b, l] = [lw.proj.winkel(w) - 25, lw.proj.winkel(w) + 25, (r ?? 3.3) + 11];
      const rand = (x) => polar(q.x, q.y, l, x);
      blick.prepend(el("path", { d: `M${p([q.x, q.y])}L${p(rand(a))}A${rund(l)} ${rund(l)} 0 0 0 ${p(rand(b))}Z`, class: "blick-kegel" }));
    }
    g.append(blick);
    lw.legende.add("blick");
  }

  // Breakbar wie im Spiel: schmaler Balken, mindestens so breit wie `breite_min`, `abstand` ueber der Figur (Bild-Einheiten).
  const BREAKBAR = { hoehe: 1.3, abstand: 0.6, breite_min: 9 };

  /**
   * Breakbar ueber der Figur (Mitte x, Oberkante `oben`, Breite `breite`): Grund und Fuellung. Der Player setzt je
   * Bild die Breite der Fuellung und blendet den Balken ein und aus.
   */
  function breakbar(lw, x, oben, breite, g) {
    const b = Math.max(BREAKBAR.breite_min, breite);
    const y = oben - BREAKBAR.abstand - BREAKBAR.hoehe;
    const balken = { x: rund(x - b / 2), y: rund(y), width: rund(b), height: BREAKBAR.hoehe, rx: BREAKBAR.hoehe / 2 };
    g.append(el("g", { class: "breakbar" }, el("rect", { ...balken, class: "breakbar-grund" }), el("rect", { ...balken, class: "breakbar-fuellung" })));
    hindernis(lw, x, y + BREAKBAR.hoehe / 2, b, BREAKBAR.hoehe, g);
    lw.legende.add("breakbar");
  }

  /**
   * Einzelmarke eines Gegners (`marke`): nur ein Name, fuer den die Seite eine Adresse liefert
   * (guides.bossbild.einzeln); die Adresse geht noch einmal durch `bildAdresse`. Sonst null.
   */
  function einzelmarke(lw, o) {
    const name = text(eigen(o, "marke"));
    return name && Object.hasOwn(lw.bossbild.einzeln, name) ? bildAdresse(lw.bossbild.einzeln[name]) : null;
  }

  /** Runde Marke statt Figur zeichnen (gleicher Massstab wie der Boss, damit Namen wie bei der Silhouette stehen). */
  function markeFigur(lw, o, q, g, adresse) {
    g.setAttribute("data-bild", "marke");
    return figur(lw, q, g, markeGestalt(adresse), BOSS_MASS.karte * groesse(o), o);
  }

  /**
   * Boss: Chibi-Marke, wenn es ein Bild gibt, sonst dunkle Silhouette mit Stachelring. Ein einzeln benannter Gegner
   * bleibt Silhouette, ausser er waehlt mit `marke` seine Einzelmarke; fehlt deren Datei, nie die Marke aller Gegner.
   */
  function boss(lw, o, q, g, k) {
    const eigenerName = text(eigen(o, "text"));
    k.name = eigenerName || k.bossname;
    const gemeinsam = lw.bossbild.mehrere && eigenerName ? null : lw.bossbild.marke;
    const marke = eigen(o, "marke") !== undefined ? einzelmarke(lw, o) : gemeinsam;
    if (inSzene(o)) {
      g.append(leuchten(lw, q, 5 * groesse(o), "boss"));
      // Mehrere Bosse zugleich: jeder zeigt sein eigenes Bild statt der gemeinsamen Krone. Sein Name steht daneben, die
      // Legende braucht darum keinen Eintrag "Boss".
      const einzeln = eigen(o, "marke") !== undefined ? einzelmarke(lw, o) : null;
      if (einzeln) {
        g.setAttribute("data-bild", "marke");
        return figur(lw, q, g, markeGestalt(einzeln), BOSS_MASS.szene_marke * groesse(o), o);
      }
      lw.legende.add("boss");
      return figur(lw, q, g, bossGestalt(), BOSS_MASS.szene * groesse(o), o);
    }
    return marke ? markeFigur(lw, o, q, g, marke) : figur(lw, q, g, bossGestalt(), BOSS_MASS.karte * groesse(o), o);
  }

  /**
   * Gegner, Objekt oder Verbuendete mit Namen in der Legende: ein Eintrag je Name, mit dem Bild der ersten Figur. Ein
   * Schluessel aus Gestalt und Farbe fasste verschiedene Namen zusammen.
   */
  function figurMerken(lw, wort, bild) {
    const schluessel = `symbol:${wort}`;
    if (!lw.symbole.has(schluessel)) lw.symbole.set(schluessel, { ...bild, wort });
    lw.legende.add(schluessel);
  }

  /** Add (kleiner Gegner) mit Silhouette, auf Wunsch in einer Spielfarbe; mit `marke` als Einzelmarke. */
  function add(lw, o, q, g) {
    const marke = einzelmarke(lw, o);
    if (marke) return markeFigur(lw, o, q, g, marke);
    const art = auswahl(eigen(o, "silhouette"), SILHOUETTEN) || "humanoid";
    const f = farbe(lw, o, "grau");
    // Gegner mit Symbol (Warg im Escort): das Symbol gross im Stil eines Gegners, mit Schatten und Kasten wie ein Add.
    const symbol = auswahl(eigen(o, "symbol"), Object.keys(SYMBOL_ZEICHNUNGEN).filter((s) => !KOPF_SYMBOLE.includes(s)));
    const wort = text(eigen(o, "legende"));
    if (symbol) {
      g.setAttribute("data-symbol", symbol);
      // Legende und Karte waehlen die Farbe gleich (symbolKlasse): eigene Farbe, sonst Grundton, sonst Grau.
      const eigene = lw.farbe(eigen(o, "farbe"));
      if (wort) figurMerken(lw, wort, { art: symbol, f: eigene });
      const gestalt = { teile: [el("ellipse", { cy: 7.8, rx: 4.4, ry: 1.3, class: `add-schatten${fk(f)}` }), el("g", { transform: "scale(2.2)" }, ...SYMBOL_ZEICHNUNGEN[symbol](`add-koerper ${symbolKlasse(symbol, eigene, f)}`))], kasten: ADD_KASTEN };
      return figur(lw, q, g, gestalt, 0.75 * groesse(o), o);
    }
    // Ein Gegner in eigener Farbe (Szene) steht mit seinem Wort in der Legende, nie nur ueber die Farbe.
    if (wort) figurMerken(lw, wort, { art: "add", silhouette: art, f });
    return figur(lw, q, g, addGestalt(art, f), (art === "klein" ? 0.55 : 0.75) * groesse(o), o);
  }

  /**
   * Verbuendete Figur (Begleit-NPC wie Desmina), Name aus `text`, Gestalt aus `silhouette`. Mit Namen steht sie als
   * "Desmina: Verbündete" in der Legende.
   */
  function verbuendet(lw, o, q, g) {
    const art = auswahl(eigen(o, "silhouette"), SILHOUETTEN) || "humanoid";
    const name = text(eigen(o, "text"));
    // Mit eigenem Wort (`legende`) heisst der feste Eintrag so (objektZeichnen benennt "verbuendet" um).
    if (name && !text(eigen(o, "legende"))) figurMerken(lw, t("legende.verbuendet_name", { name }), { art: "verbuendet", silhouette: art });
    else lw.legende.add("verbuendet");
    // Etwas kleiner als ein Gegner-Add: Desmina deckte Du und die Gruppe zu.
    return figur(lw, q, g, verbuendetGestalt(art), (art === "klein" ? 0.5 : 0.62) * groesse(o), o);
  }

  /** Du: Punkt im Akzent mit Ring, Beschriftung "Du" (oder `text`) als Pille. */
  function duBild(x, y, s = 1) {
    return el("g", { transform: `translate(${x} ${y}) scale(${s})` },
      el("circle", { r: 2, class: "du-grund", fill: "#261631" }),
      el("circle", { r: 2, class: "du-ring" }),
      el("path", { d: "M0 -1.6L1.55 0 0 1.6 -1.55 0Z", class: "du-punkt" }));
  }

  function du(lw, o, q, g) {
    if (inSzene(o)) g.append(leuchten(lw, q, 3.8, "du"));
    g.append(duBild(q.x, q.y));
    koerper(lw, q.x, q.y, 5, 5, g);
    lw.legende.add("du");
    lw.beschriftungen.push({ text: text(eigen(o, "text")) || t("du"), x: q.x, y: q.y, r: 2.8, art: "du", von: g });
    return null;
  }

  // Marke ueber dem Kopf eines Spielers (Totenkopf fuer Gift, Stern fuer Verfolgen): Hoehe ueber seinem Ort.
  const KOPF_HOEHE = 6;
  // Abstand von der Oberkante einer Figur bis zur Mitte des Kopfzeichens darueber: halbe Hoehe eines Folge-Zeichens
  // (Saum 4,15) und eine kleine Luecke, damit es den Kopf nicht beruehrt.
  const KOPF_ABSTAND = 4.4;
  // Halbe Hoehe der Spielerfiguren (Kasten in `du`, `gruppe`, `spieler`).
  const SPIELER_OBEN = { du: 2.5, gruppe: 3.3, spieler: 1.2 };

  /**
   * Hoehe eines Kopfzeichens ueber dem Ort seines Traegers (`traeger`: art, groesse, silhouette, marke); mindestens
   * KOPF_HOEHE, auch ohne Traeger.
   */
  function kopfHoehe(o) {
    const t = eigen(o, "traeger");
    if (!istObjekt(t)) return KOPF_HOEHE;
    const art = text(eigen(t, "art"));
    const s = groesse(t);
    const ueber = (kasten, m) => Math.max(KOPF_HOEHE, (kasten.h / 2 - kasten.dy) * m + KOPF_ABSTAND);
    // Kopfzeichen gibt es nur in Szenen: der Boss steht dort im Szenen-Massstab, ein Gegner mit Marke wie auf der Karte.
    if (art === "boss") return ueber(BOSS_KASTEN, BOSS_MASS.szene * s);
    if (art === "add" && eigen(t, "marke") === true) return ueber(BOSS_KASTEN, BOSS_MASS.karte * s);
    if (art === "add" || art === "verbuendet") return ueber(ADD_KASTEN, (eigen(t, "silhouette") === "klein" ? 0.55 : 0.75) * s);
    // Ein Symbol ist hoechstens 8 Einheiten hoch (Hindernis in `objekt`).
    if (art === "objekt") return Math.max(KOPF_HOEHE, 4 * s + KOPF_ABSTAND);
    return Math.max(KOPF_HOEHE, (SPIELER_OBEN[art] || 0) + KOPF_ABSTAND);
  }
  /** Fuenfzackiger Stern um (x, y) mit Aussenradius r (Squad-Marker und Marke ueber dem Kopf). */
  const sternPfad = (x, y, r) => vieleckPfad(Array.from({ length: 10 }, (_, i) => polar(x, y, i % 2 ? r * 0.45 : r, 90 + i * 36)));
  // Totenkopf (Gift) als Zeichnung um (0, 0).
  const totenkopfTeile = (c) => [
    el("path", { d: "M-1.6 1.2C-4 0 -3 -3 0 -3S4 0 1.6 1.2V2.6H-1.6Z", class: c }),
    ...[-1, 1].map((cx) => el("circle", { cx, cy: -0.5, r: 0.72, class: "gift-auge" })),
    el("path", { d: "M-0.6 1.5V2.6M0.6 1.5V2.6", class: "gift-zahn" }),
  ];

  /** Spieler: ein Punkt wie ein Mitglied der Gruppe. */
  function spieler(lw, o, q, g, k) {
    // Eine Markierung, die dem Spieler folgt, sitzt im Spiel ueber dem Kopf (Totenkopf), nicht am Boden.
    if (verhalten(o) === "folgt") {
      const y = q.y - KOPF_HOEHE;
      g.append(el("g", { transform: `translate(${rund(q.x)} ${rund(y)})`, class: "gift-marke" }, ...totenkopfTeile(`symbol-farbe${fk(farbe(lw, o, "gruen"))}`)));
      hindernis(lw, q.x, y, 6, 6, g);
      k.anker = { x: q.x, y };
      return 3;
    }
    if (inSzene(o)) lw.legende.add("spieler");
    g.append(el("circle", { cx: q.x, cy: q.y, r: .92, class: "spieler-punkt" }));
    koerper(lw, q.x, q.y, 2.4, 2.4, g);
    return 1.4;
  }

  /** Orte der fuenf Punkte einer Gruppe um (x, y): ein offener Kranz laesst am gemeinsamen Ort die eigene Raute frei. */
  const gruppenPunkte = (x, y, s = 1) => Array.from({ length: 5 }, (_, i) => polar(x, y, 2.53 * s, 90 + 72 * i));

  /** Die Gruppe als fuenf Punkte (gruppenPunkte). */
  function gruppenBild(x, y, s = 1) {
    return gruppenPunkte(x, y, s).map(([cx, cy]) => el("circle", { cx, cy, r: .74 * s, class: "gruppe-punkt" }));
  }

  function gruppe(lw, o, q, g) {
    if (inSzene(o)) lw.legende.add("gruppe");
    // Unsichtbare Scheibe: auch die freie Mitte des Kranzes zeigt die Erklaerung (Du liegt darueber, siehe zeichnen).
    g.append(el("circle", { cx: q.x, cy: q.y, r: 3.3, fill: "transparent", class: "gruppe-flaeche" }), ...gruppenBild(q.x, q.y));
    koerper(lw, q.x, q.y, 6.6, 6.6, g);
    return 3.3;
  }

  /** Spielmarker wie im Squad (Pfeil, Kreis, Herz, Quadrat, Stern, Dreieck, Spirale, X): Form statt Farbe. */
  function marker(lw, o, q, g, k) {
    const art = auswahl(eigen(o, "zeichen"), MARKER);
    if (!art) return lw.problem(k.wo, "unbekannter Marker");
    const r = 2;
    const formen = {
      pfeil: `M${p([q.x, q.y - r])}L${p([q.x + r, q.y])}H${rund(q.x + r * 0.4)}V${rund(q.y + r)}H${rund(q.x - r * 0.4)}V${rund(q.y)}H${rund(q.x - r)}Z`,
      kreis: kreisPfad(q.x, q.y, r * 0.9),
      herz: `M${p([q.x, q.y + r])}C${p([q.x - r * 1.6, q.y - r * 0.2])} ${p([q.x - r * 0.6, q.y - r * 1.4])} ${p([q.x, q.y - r * 0.4])}C${p([q.x + r * 0.6, q.y - r * 1.4])} ${p([q.x + r * 1.6, q.y - r * 0.2])} ${p([q.x, q.y + r])}Z`,
      quadrat: vieleckPfad([[q.x - r * 0.8, q.y - r * 0.8], [q.x + r * 0.8, q.y - r * 0.8], [q.x + r * 0.8, q.y + r * 0.8], [q.x - r * 0.8, q.y + r * 0.8]]),
      stern: sternPfad(q.x, q.y, r),
      dreieck: vieleckPfad([[q.x, q.y - r], [q.x + r, q.y + r * 0.8], [q.x - r, q.y + r * 0.8]]),
      spirale: `M${p([q.x, q.y])}${[0.3, 0.55, 0.8, 1].map((f, i) => `A${rund(r * f)} ${rund(r * f)} 0 0 1 ${p([q.x + (i % 2 ? -1 : 1) * r * f, q.y])}`).join("")}`,
      x: `M${p([q.x - r * 0.8, q.y - r * 0.8])}L${p([q.x + r * 0.8, q.y + r * 0.8])}M${p([q.x + r * 0.8, q.y - r * 0.8])}L${p([q.x - r * 0.8, q.y + r * 0.8])}`,
    };
    g.append(el("circle", { cx: q.x, cy: q.y, r: r * 1.35, class: "marker-grund" }), el("path", { d: formen[art], class: `marker-form marker-${art}` }));
    hindernis(lw, q.x, q.y, r * 2.7, r * 2.7, g);
    // Ein Herz im Kreis las sich ohne Erklaerung wie ein Leben.
    lw.legende.add("marker");
    return r * 1.35;
  }

  /** Ein Marker allein als kleines Bild (Zeichenwahl im Lead-Plan), mit demselben Baustein wie in der Skizze. */
  function markerBild(art) {
    const svg = el("svg", { viewBox: "-3.5 -3.5 7 7", width: 22, height: 22, class: "marker-bild", "aria-hidden": "true" });
    marker({ hindernisse: [], legende: new Set(), problem: () => null }, { zeichen: art }, { x: 0, y: 0 }, svg, {});
    return svg;
  }

  /** Heller Haken mit dunkler Unterlage, ueber der gefressenen Kappe. */
  function haken(x, y, s) {
    const d = "M-3 -.2L-.9 2 3.3 -2.7";
    return el("g", { transform: `translate(${x} ${y}) scale(${s})`, fill: "none", "stroke-linejoin": "round", "stroke-linecap": "round" },
      el("path", { d, stroke: "#131222", "stroke-width": 2.1 }),
      el("path", { d, stroke: "#fffbde", "stroke-width": 1.08 }));
  }

  /** Rundes Zeichen in der Farbe der letzten Klasse von `c` (Spielfarbe `f-<name>` oder Grundton `ton-<name>`,
   * siehe symbolKlasse); Grund und Toene stehen in arena_bild.css. */
  function plakette(c, d, kopf = 0) {
    const farbe = c.split(" ").at(-1);
    return [el("g", { transform: `translate(0 ${-kopf})` },
      el("circle", { r: 3.75, stroke: "var(--f)", "stroke-width": .35, class: `plakette-grund ${farbe}` }),
      el("path", { d, fill: "none", stroke: "var(--f)", class: farbe,
        "stroke-width": .82, "stroke-linecap": "round", "stroke-linejoin": "round" }))];
  }

  /** Grundtoene einzelner Zeichen, wenn ihr Objekt keine eigene Farbe hat (Klasse `ton-<name>` in arena_bild.css). */
  const SYMBOL_TON = { brunnen: "wasser", mine: "mine" };

  /**
   * Folge-Zeichen: was einer Figur passiert (getroffen, tot, gestuerzt ...), ueberall in fester Farbe (`folge-<art>`
   * in arena_bild.css) und Form, unabhaengig von der Mechanik. `voll`: gefuellte Form, sonst Strich.
   */
  const FOLGEN = {
    getroffen: { d: "M-3 -3L-.5 -1 1 -3 1 -1 3 -1.6 1.6 .4 3 2.7 .5 1.5 -1 3 -1 1 -3 1.5 -1.6 -.4Z", voll: true },
    tot: { d: "M-2.2 -2.2L2.2 2.2M-2.2 2.2L2.2 -2.2" },
    erledigt: { d: "M-2.3 .1L-.6 1.8 2.4 -1.6" },
    gestuerzt: { d: "M-2.4 -2.8L0 -.6 2.4 -2.8M-2.4 0L0 2.4 2.4 0" },
    niedergeschlagen: { d: "M-2 -2.2L0 -.2 2 -2.2M-2.8 1.8H2.8" },
    betaeubt: { d: "M-2 -2C3 -4 4 0 0 0C-4 0 -3 3 1 2" },
    festgehalten: { d: "M-1.7 -.2V-1.2A1.7 1.7 0 0 1 1.7 -1.2V-.2M-2.3 -.2H2.3V2.5H-2.3Z" },
    furcht: { d: "M-2 -1.2L-.9 -.6M2 -1.2L.9 -.6M-1.6 2Q0 -.6 1.6 2" },
    eingefroren: { d: "M0 -2.8V2.8M-2.4 1.4L2.4 -1.4M-2.4 -1.4L2.4 1.4M-.9 -2L0 -1.1 .9 -2M-.9 2L0 1.1 .9 2" },
    gebrochen: { d: "M-3 -1.1H-.5L.2 0 -.5 1.1H-3ZM3 -1.1H1.2L.5 0 1.2 1.1H3ZM-.1 -2.6L.5 -1.7M.4 1.7L-.2 2.6" },
    teleport: { d: "M-1 -2.6Q-3.8 0 -1 2.6M1 -2.6Q3.8 0 1 2.6M-1.8 0H1.8M.3 -1.3L1.8 0 .3 1.3" },
    springen: { d: "M-2.8 2Q0 -6 2.8 2M.8 .9L2.8 2 3 -.4" },
    ausweichen: { d: "M-2.8 -1.8L-.6 0 -2.8 1.8M.4 -1.8L2.6 0 .4 1.8" },
    aufwind: { d: "M-2 2.8V-.8M2 2.8V-.8M-2 -.8L0 -2.8 2 -.8M0 -2.8V1" },
    gestaerkt: { d: "M-2.4 0L0 -2.4 2.4 0M-2.4 2.4L0 0 2.4 2.4" },
    // Barriere, Schutz oder Stabilitaet: der Traeger nimmt gerade keinen Schaden oder faellt nicht um.
    geschuetzt: { d: "M0 -2.9L2.5 -1.9V.2C2.5 1.7 1.3 2.6 0 3.1C-1.3 2.6 -2.5 1.7 -2.5 .2V-1.9Z" },
  };

  /** Folge-Zeichen `art` in Kopfhoehe `kopf`: dunkler Saum, Scheibe in der festen Farbe mit heller Kontur, weisses Bild. */
  function folgeZeichen(art, kopf) {
    const { d, voll } = FOLGEN[art];
    return [el("g", { transform: `translate(0 ${-kopf})`, class: `folge folge-${art}`, "data-folge": art },
      el("circle", { r: 4.15, class: "folge-saum" }),
      el("circle", { r: 3.55, class: "folge-grund" }),
      el("path", { d, class: voll ? "folge-bild voll" : "folge-bild" }))];
  }

  /**
   * Spur einer Bewegung an der Figur (0, 0) in Richtung (dx, dy): Sprung als gestrichelter Bogen, Ausweichen als drei
   * Tempostriche. So ist die Bewegung auch im Standbild zu sehen.
   */
  function bewegungsSpur(art, dx = 1, dy = 0) {
    // Punkt a Einheiten hinter der Figur, n seitlich davon.
    const pt = (a, n = 0) => `${rund(-dx * a - dy * n)} ${rund(-dy * a + dx * n)}`;
    const d = art === "springen" ? `M${pt(9)}Q${rund(-dx * 4.5)} ${rund(-dy * 4.5 - 7)} ${pt(1.8)}` :
      [-1.8, 0, 1.8].map((n) => `M${pt(3.4, n)}L${pt(n ? 6.6 : 8.2, n)}`).join("");
    return [el("path", { d, class: "spur-unterzug" }), el("path", { d, class: `spur spur-${art}` })];
  }

  /** Farbklasse eines Zeichens: die eigene Farbe des Objekts, sonst der Grundton des Zeichens, sonst `standard`. */
  function symbolKlasse(art, eigeneFarbe, standard) {
    if (eigeneFarbe) return `f-${eigeneFarbe}`;
    return SYMBOL_TON[art] ? `ton-${SYMBOL_TON[art]}` : standard ? `f-${standard}` : "";
  }

  const SYMBOL_ZEICHNUNGEN = {
    kugel_strich: (c) => plakette(c, "M0 -2.5V2.5"),
    kugel_ring: (c) => plakette(c, "M0 -2A2 2 0 1 0 .01 -2Z"),
    ei: (c) => [el("ellipse", { rx: 3.7, ry: 5, fill: "#ffc97333", stroke: "#fff1bd", "stroke-width": .6 }),
      el("path", { d: "M-3 -2L-1 -3 0 -2 2 -3M-3 2L0 3 3 2", fill: "none", stroke: "#ffcd76", "stroke-width": .4 })],
    tafel: (c) => plakette(c, "M-3 -2H3V2H-3ZM-1 -1H1M-1 0H1M0 2V3"),
    rune: (c) => plakette(c, "M0 3V-3L2 0 -2 2V-2L2 2"),
    tor: (c) => plakette(c, "M-3 3V0A3 3 0 0 1 3 0V3H1.5V0A1.5 1.5 0 0 0 -1.5 0V3Z"),
    glocke: (c) => plakette(c, "M-3 1Q-2 0 -2 -1A2 2 0 0 1 2 -1Q2 0 3 1ZM-1 2Q0 3.5 1 2"),
    oel: (c) => plakette(c, "M-3 0Q-2 -1 0 -1T3 0Q4 2 0 2T-3 0M0 -3L.5 -2H-.5Z"),
    seeker: (c) => plakette(c, "M0 -3L1 -1 3 0 1 1 0 3 -1 1 -3 0 -1 -1ZM-3 -3L-2 -2M3 -3L2 -2"),
    lampe: (c) => plakette(c, "M-3 0Q-1 4 2 1L3 -1 1 0ZM-1 -1Q-2 -2 0 -3M-1 3H1"),
    fackel: (c) => plakette(c, "M0 3V0M0 0Q-3 -1 0 -3Q3 -1 0 0Z"),
    mine: (c) => plakette(c, "M0 -3L2.6 -1.5V1.5L0 3 -2.6 1.5V-1.5ZM0 -1.5V.3M0 1V1.2"),
    portal: (c) => plakette(c, "M-2.9 2V0A2.9 2.9 0 1 1 2.9 0V2M-2 2H2M-1 0Q0 -2 1 0T0 .7"),
    brunnen: (c) => plakette(c, "M-3 0Q0 2 3 0L2 2Q0 3 -2 2ZM0 .1Q-3 -1 0 -3Q3 -1 0 .1"),
    traeger: (c, h = KOPF_HOEHE) => plakette(c, "M0 -3L2 0 0 3 -2 0ZM0 -3V3", h),
    farbe: (c, h = KOPF_HOEHE) => plakette(c, "M-2 -2H2V2H-2Z", h),
    ...Object.fromEntries(Object.keys(FOLGEN).map((art) => [art, (c, h = KOPF_HOEHE) => folgeZeichen(art, h)])),

    pylon: (c) => [
      el("path", { d: "M-1.7 2.2L-1 -2.8L0 -4L1 -2.8L1.7 2.2Z", fill: "#263343", stroke: "#d9d4c3", "stroke-width": .27 }),
      el("path", { d: "M0 -3.5L1.36 -1.6L0 .4L-1.36 -1.6Z M-2.4 2.1H2.4V3.5H-2.4Z", class: c }),
      el("path", { d: "M0 -2.7V-.5M0 .6V2", stroke: "#fff2bc", "stroke-width": .34 })],
    kanone: (c) => [el("circle", { r: 1.9, class: "symbol-stein" }), el("rect", { x: 0, y: -0.7, width: 3.4, height: 1.4, rx: 0.3, class: c })],
    // Moerser (Geschuetz, das im Bogen wirft): kurzes, weites Rohr steil nach oben auf einer flachen Bettung, die sein Ende
    // abdeckt; die Kanone liegt waagerecht auf einem runden Stein.
    moerser: (c) => [
      el("g", { transform: "rotate(30 0 1.6)" }, el("rect", { x: -1.3, y: -3.2, width: 2.6, height: 4.8, rx: 0.4, class: c }), el("rect", { x: -1.7, y: -3.6, width: 3.4, height: 1, rx: 0.4, class: c })),
      el("path", { d: "M-3 3.4L-2.2 1.2H2.2L3 3.4Z", class: "symbol-stein" }),
    ],
    statue: () => [
      el("path", { d: "M-3.1 3L-2  -2Q-1.5 -3.4 0 -4.1Q1.5 -3.4 2 -2L3.1 3 0 4Z", fill: "#8cebd9", stroke: "#071820", "stroke-width": .55 }),
      el("path", { d: "M-2.1 2.5L-1.4 -1.7L0 -3 1.4 -1.7 2.1 2.5 0 3.2Z", fill: "#102636", stroke: "#fff7cd", "stroke-width": .22 }),
    ],
    saeule: (c) => [el("rect", { x: -1.3, y: -3.2, width: 2.6, height: 6.4, rx: 0.3, class: "symbol-stein" }), el("rect", { x: -1.9, y: -3.8, width: 3.8, height: 1, class: c })],
    knopf: (c) => [el("circle", { r: 2.2, class: "symbol-stein" }), el("circle", { r: 1.2, class: c })],
    kiste: () => [el("rect", { x: -2, y: -2, width: 4, height: 4, rx: 0.3, class: "symbol-stein" }), el("path", { d: "M-2 -2L2 2M2 -2L-2 2", class: "symbol-strich" })],
    banner: (c) => [el("path", { d: "M-1.6 3.6V-3.8", class: "symbol-strich" }), el("path", { d: "M-1.4 -3.6H2.4L1.4 -2.1L2.4 -0.6H-1.4Z", class: c })],
    kugel: (c) => [el("circle", { r: 2.1, class: c }), el("circle", { cx: -0.7, cy: -0.7, r: 0.6, class: "symbol-glanz" })],
    sprungplatte: (c) => [el("path", { d: "M-2.7 2L-1.7 0.8H1.7L2.7 2V3H-2.7Z", class: "symbol-stein" }), el("path", { d: "M0 -3.8L2.2 -1.2H0.8V0.6H-0.8V-1.2H-2.2Z", class: c })],
    kaefig: (c) => [el("path", { d: "M-2.5 2.8V-1.6L0 -3.5L2.5 -1.6V2.8Z", class: c }), el("path", { d: "M-1 -1.9V2.3M0 -2.6V2.3M1 -1.9V2.3", class: "symbol-gitter" })],
    warg: (c) => [el("path", { d: "M-2.6 -3.4L-1 -1.9H1L2.6 -3.4L2.35 0.6L0.8 2.8H-0.8L-2.35 0.6Z", class: c }), el("path", { d: "M-1.5 -0.1L-0.7 0.35M1.5 -0.1L0.7 0.35M-0.5 1.65H0.5", class: "symbol-gitter" })],
    turm: (c) => [el("path", { d: "M-2.1 3.1L-1.5 -0.5H-2.5V-3.1H-1.4V-2H-0.6V-3.1H0.6V-2H1.4V-3.1H2.5V-0.5H1.5L2.1 3.1Z", class: c }), el("path", { d: "M-0.65 3.1V1H0.65V3.1Z", class: "symbol-loch" })],
    bombe: (c) => [el("path", { d: "M0 -2L0.4 -3.3L1.6 -3.8L2.6 -3", class: "symbol-strich" }), el("circle", { cy: 0.65, r: 2.3, class: c })],
    // Wegmarke wie auf der Spielkarte: Raute mit hellem Kern (Wegskizze einer Uebung).
    wegmarke: (c) => [el("path", { d: "M0 -3.4L2.5 0L0 3.4L-2.5 0Z", class: c }), el("circle", { r: 0.9, class: "symbol-glanz" })],
    // Pilz: Hut mit hellen Tupfen auf hellem Stiel, damit er sich von Kugeln und Knoepfen unterscheidet. Totenkopf
    // (Gift-Marke): sitzt ueber dem Kopf des Spielers, an dessen Ort das Objekt steht (Szenen: `an`).
    totenkopf: (c, kopf = KOPF_HOEHE) => [el("g", { transform: `translate(0 ${-kopf})`, class: "gift-marke" }, ...totenkopfTeile(c))],
    // Stern ueber dem Kopf: der Spieler wird verfolgt (im Spiel ein lila Stern).
    stern: (c, kopf = KOPF_HOEHE) => [el("path", { d: sternPfad(0, -kopf, 2.6), class: c })],
    // Zustaende ueber dem Kopf wie Totenkopf und Stern: Auge (dreh dich weg), Furcht (Geist: laeuft weg), Aegis (Schild).
    auge: (c, kopf = KOPF_HOEHE) => [el("g", { transform: `translate(0 ${-kopf})` }, el("path", { d: "M-3.2 0Q0 -2.9 3.2 0Q0 2.9 -3.2 0Z", class: c }), el("circle", { r: 1.05, class: "symbol-loch" }), el("circle", { cx: -0.35, cy: -0.35, r: 0.35, class: "symbol-glanz" }))],
    aegis: (c, kopf = KOPF_HOEHE) => [el("g", { transform: `translate(0 ${-kopf})` }, el("path", { d: "M0 -3L2.6 -2V0.3Q2.6 2.3 0 3.3Q-2.6 2.3 -2.6 0.3V-2Z", class: c }), el("path", { d: "M0 -1.9V2.1M-1.5 -0.2H1.5", class: "symbol-gitter" }))],
    // Sense: drei gebogene Klingen um eine Nabe (drehende, nicht zu zerstoerende Sensen). Eine einzelne Sense mit
    // Stiel las sich in Legendengroesse als Ziffer "7" oder "1".
    sense: (c) => [...[0, 120, 240].map((w) => el("path", { d: "M.6 -.9C2.6 -1.4 4.1 -2.9 3.8 -4.3C3.1 -2.8 1.8 -2.2 -.3 -2.1Z",
      transform: `rotate(${w})`, class: c })), el("circle", { r: 1.1, class: "symbol-strich" })],
    // Wirbel: runde Flaeche mit Spirale (folgt Spielern, ist keine Figur).
    wirbel: (c) => [el("circle", { r: 2.7, class: c }), el("path", { d: "M0 0C0.9 -0.4 1.2 0.8 0.3 1.2C-1.1 1.6 -1.7 -0.4 -0.6 -1.3C0.8 -2.3 2.6 -1.1 2.3 0.9", class: "symbol-wirbel" })],
    // Fass mit zwei Reifen (Oelfass, Bienenkorb).
    fass: (c) => [el("rect", { x: -2.2, y: -2.9, width: 4.4, height: 5.8, rx: 1.3, class: c }), el("path", { d: "M-2.2 -1.1H2.2M-2.2 1.1H2.2", class: "symbol-gitter" })],
    // Hand: Gegner, der nur eine Hand ist (Hand of Erosion, Adinas Haende), kein Mensch. Finger zuerst, die Handflaeche
    // deckt ihre Enden ab.
    hand: (c) => [
      ...[[-1.95, -3.2], [-0.95, -3.7], [0.05, -3.5], [1.05, -2.9]].map(([x, y]) => el("rect", { x, y, width: 0.9, height: -0.3 - y, rx: 0.45, class: c })),
      el("rect", { x: -3.3, y: -1.5, width: 0.9, height: 2.8, rx: 0.45, transform: "rotate(-35 -2.85 -0.1)", class: c }),
      el("rect", { x: -2.1, y: -0.9, width: 4.2, height: 4, rx: 1, class: c }),
    ],
    // Krabbe: breiter Panzer, zwei grosse Scheren nach vorn, Beine an den Seiten (Executor of Waves).
    krabbe: (c) => [
      el("path", { d: "M-2.4 .6L-4 -.1M-2.5 1.5L-4.1 1.6M-2 2.3L-3.4 3.3M2.4 .6L4 -.1M2.5 1.5L4.1 1.6M2 2.3L3.4 3.3M-1.8 -.4L-2.6 -1.6M1.8 -.4L2.6 -1.6", class: "symbol-strich" }),
      ...[-1, 1].map((s) => el("path", { d: "M1.9 -1.3Q1.2 -3.4 2.9 -4.1L2.8 -2.7L4.2 -3.4Q4.4 -1.7 2.9 -1.1Z", transform: `scale(${s} 1)`, class: c })),
      el("ellipse", { cy: 1.2, rx: 2.8, ry: 2, class: c }),
      ...[-0.9, 0.9].map((cx) => el("circle", { cx, cy: .3, r: .42, class: "symbol-loch" })),
    ],
    // Krokodil von oben: lange Schnauze, vier Beine, Schwanz im Bogen; unverwechselbar neben Warg und Krabbe.
    krokodil: (c) => [
      el("path", { d: "M-1.3 -.7L-2.9 -1.5M1.3 -.7L2.9 -1.5M-1.3 1.3L-2.8 2.1M1.3 1.3L2.8 2.1", class: "symbol-strich" }),
      el("path", { d: "M-.7 -4.4Q0 -4.9 .7 -4.4L.8 -2.7Q1.5 -2 1.4 -.6Q1.8 .8 1 2.1Q.9 3.3 2.7 4Q.6 4.9 -.4 3.5L-1 2.1Q-1.8 .8 -1.4 -.6Q-1.5 -2 -.8 -2.7Z", class: c }),
      ...[-0.62, 0.62].map((cx) => el("circle", { cx, cy: -2, r: .33, class: "symbol-loch" })),
      el("path", { d: "M0 -.9V-.3M0 .3V.9M0 1.5V2.1", class: "symbol-gitter" }),
    ],
    // Gefrorenes Herz: Herz mit Eiskante und Glanz.
    herz: (c) => [
      el("path", { d: "M0 3.8C-4.6 .6 -4.3 -3.2 -1.9 -3.4C-.8 -3.5 -.2 -2.8 0 -2.1C.2 -2.8 .8 -3.5 1.9 -3.4C4.3 -3.2 4.6 .6 0 3.8Z", class: c }),
      el("path", { d: "M-2 -.9L-.6 .5L-1 1.7M1.9 -1.6L1 -.3L1.7 .9", class: "symbol-gitter" }),
      el("circle", { cx: -1.7, cy: -2.1, r: .55, class: "symbol-glanz" })],
    // Haufen Schneebaelle zum Aufheben: zwei unten, einer oben.
    schneehaufen: (c) => [[-1.5, 1.3], [1.5, 1.3], [0, -1.1]].flatMap(([cx, cy]) => [
      el("circle", { cx, cy, r: 1.75, class: c }), el("circle", { cx: cx - .5, cy: cy - .5, r: .42, class: "symbol-glanz" })]),
    // Schwert, das allein durch die Luft fliegt (Echoing Blade): schraeg, damit es nicht wie ein Pfeil liest.
    schwert: (c) => [el("g", { transform: "rotate(45)" },
      el("path", { d: "M0 -4.9L1 -3.5V1.2H-1V-3.5Z", class: c }),
      el("path", { d: "M0 -3.6V.8", class: "symbol-gitter" }),
      el("path", { d: "M-2.3 1.2H2.3V2.2H.6V4.2H-.6V2.2H-2.3Z", class: "symbol-stein" }))],
    // Geysir: Wasser- oder Dampfsaeule aus einem Loch im Boden, mit zwei Tropfen.
    geysir: (c) => [
      el("ellipse", { cy: 2.7, rx: 2.9, ry: 0.9, class: "symbol-stein" }),
      el("path", { d: "M-0.9 2.5L-0.6 -1.3Q-2.4 -1.7 -2.2 -3.2Q-1 -2.4 0 -3.9Q1 -2.4 2.2 -3.2Q2.4 -1.7 0.6 -1.3L0.9 2.5Z", class: c }),
      ...[-2.6, 2.6].map((cx) => el("circle", { cx, cy: -0.6, r: 0.45, class: c })),
    ],
    pilz: (c) => {
      const blau = c.includes("f-blau");
      return [
        el("path", { d: "M-1 0H1Q1 2 1.6 3Q0 3.9 -1.6 3Q-1 2 -1 0Z", fill: blau ? "#c9edff" : "#ffd3bc", stroke: "#141322", "stroke-width": .56 }),
        // Die Klasse nennt die Spielfarbe (Legende, Pruefungen); der Ton des Huts steht im Stil, er geht vor CSS.
        el("path", { d: "M-3.65 .6C-3.7 -4.8 3.7 -4.8 3.65 .6Q0 2 -3.65 .6Z", class: c,
          style: `fill:${blau ? "#1886da" : "#cf3659"};stroke:#180e20;stroke-width:.56;paint-order:normal` }),
        el("path", { d: "M-3.1 -.2Q-2.1 -4.5 2.55 -1.5Q0 -2 -3.1 -.2", fill: blau ? "#6eeafa" : "#ff9bb2" }),
        ...[[-2, -.55], [0, -2.22], [2, -.7]].map(([cx, cy]) => el("circle", { cx, cy, r: .54, fill: "#fffae9" })),
        blau && el("path", { d: "M0 -1.4L1.3 0 0 1.4 -1.3 0Z", fill: "white", stroke: "#265179", "stroke-width": .23 }),
      ].filter(Boolean);
    },
  };
  const SYMBOLE = Object.keys(SYMBOL_ZEICHNUNGEN);
  // Symbole ueber dem Kopf des Traegers: ihr Bild in Legende und Karte rueckt um KOPF_HOEHE mit, sonst laege es halb
  // ausserhalb des Kaestchens.
  const KOPF_SYMBOLE = ["totenkopf", "stern", "auge", "aegis", "traeger", "farbe", ...Object.keys(FOLGEN)];

  const amKopf = (o) => KOPF_SYMBOLE.includes(eigen(o, "symbol")) || (o.gegnerzahl && o.traeger);

  // Ab diesem Faktor (Schema `groesse`) traegt ein Symbol seine Nummer als runde Marke daneben statt auf sich.
  const MARKE_AB = 1.2;
  // Schrift einer Nummer in Schriftgroessen (lw.fs = 15 px): 14 px, die kleinste Schrift der App (Sichtpruefung).
  const ZAHL_SCHRIFT = 0.94;
  // Lagen der runden Marke um ein grosses Symbol (Symbol-Einheiten, mal Groesse), in dieser Reihenfolge versucht:
  // erst die vier Ecken, dann die Seiten, dann weiter aussen.
  const MARKEN_LAGEN = [[3.4, -3.2], [-3.4, -3.2], [3.4, 3.2], [-3.4, 3.2], [4.6, 0], [-4.6, 0], [0, -5], [0, 5.2],
    [5, -4.6], [-5, -4.6], [5, 4.6], [-5, 4.6]];

  /**
   * Objekt-Symbol am Ort q. Mit `nummer` laesst es sich ansagen ("Pilz 27"): kleine Symbole tragen sie auf sich,
   * grosse als runde Marke daneben, dann ohne Namen. Ein Ring zeigt es als Wegziel (`sz-ziel`).
   */
  function objekt(lw, o, q, g, k) {
    const art = auswahl(eigen(o, "symbol"), SYMBOLE);
    if (!art) return lw.problem(k.wo, "unbekanntes Symbol");
    const f = farbe(lw, o, "grau");
    const s = groesse(o);
    // Normbreite des Symbolkastens. Der Kaefig ist schmaler (Aussenstaebe bei +/-2.5). Minen sind kleiner als
    // Figuren, sonst decken die vielen am Boden Du und den Weg zu.
    const mass = o.welt_breite ? lw.proj.laenge(o.welt_breite) / (art === "kaefig" ? 5 : 7.6) :
      o.bild_radius ? Math.min(s, lw.proj.laenge(o.bild_radius) / 3.8) : art === "pilz" ? (f === "blau" ? .62 : .43) : art === "statue" ? .76 :
      art === "wirbel" ? .56 * s : art === "ei" ? 1.2 : art === "mine" ? .62 * s : s;
    const nummer = text(eigen(o, "nummer"));
    g.setAttribute("data-symbol", art);
    if (nummer) {
      Object.assign(g.dataset, { nummer, ort: `${rund(q.x)} ${rund(q.y)}` });
      const r = 4.6 * mass + .48;
      g.append(el("circle", { cx: q.x, cy: q.y, r, class: "ziel-ring-grund" }),
        el("circle", { cx: q.x, cy: q.y, r, class: "ziel-ring" }), leuchten(lw, q, 6 * mass, "farbe", f));
      if (art === "pilz" && lw.freistellungen.some((t) => t.x === o.ort[0] && t.y === o.ort[1])) {
        const zeichen = haken(q.x, q.y, mass);
        zeichen.setAttribute("class", "gefressen");
        zeichen.setAttribute("opacity", 0);
        g.append(zeichen);
        lw.legende.add("gefressen");
      }
    }
    // Ein Kopfzeichen steht ueber seinem Traeger: dort ist es Hindernis fuer Namen, nicht an dessen Fuessen.
    const kopf = amKopf(o) ? kopfHoehe(o) : 0;
    const y = q.y - kopf * mass;
    const bild = el("g", { transform: `translate(${rund(q.x)} ${rund(y)}) scale(${rund(mass)})`, class: "symbol-bild" },
      ...SYMBOL_ZEICHNUNGEN[art](`symbol-farbe ${symbolKlasse(art, lw.farbe(eigen(o, "farbe")), f)}`, 0));
    // Folge an einer Gruppe: ein Ring in der Farbe der Folge um jeden ihrer Punkte, damit sie sichtbar alle trifft.
    // Die Ringe bleiben an der Gruppe, wenn der Player das Zeichen zur Seite rueckt.
    if (FOLGEN[art] && text(eigen(eigen(o, "traeger"), "art")) === "gruppe") {
      g.append(el("g", { "data-szene-innen": "" }, bild), el("g", { class: `folge-ringe folge-${art}` },
        ...gruppenPunkte(q.x, q.y).map(([cx, cy]) => el("circle", { cx, cy, r: 1.3, class: "folge-ring" }))));
    } else g.append(bild);
    if (o.gegnerzahl) {
      lw.beschriftungen.push({ text: `${o.gegnerzahl}×`, x: q.x, y, r: 4 * mass, art: "anzahl", von: g, seite: "rechts" });
    }
    if (kopf) hindernis(lw, q.x, y, 8.4 * mass, 8.4 * mass, g);
    else koerper(lw, q.x, q.y, 7.6 * mass, 8 * mass, g);
    const gegessen = g.querySelector(".gefressen");
    if (gegessen) g.append(gegessen);
    if (nummer) abzeichen(lw, g, q, o.welt_breite ? mass : s, nummer, f, art);
    const wort = text(eigen(o, "legende"));
    // Wort am Symbol mit Nummer: der Player nennt damit die Ziele einer Variante ("Siegel 1 und 4").
    if (nummer && wort) g.dataset.wort = wort;
    // Legende wie die Karte (symbolKlasse): eigene Farbe, sonst Grundton des Zeichens, sonst Grau. Ein Folge-Zeichen
    // steht immer mit seinem festen Wort darin, auch ohne `legende` in den Daten.
    if (FOLGEN[art]) figurMerken(lw, t(`folge.${art}`), { art });
    else if (wort) figurMerken(lw, wort, { art, f: lw.farbe(eigen(o, "farbe")) });
    return nummer ? null : 4 * (o.welt_breite ? mass : s);
  }

  /**
   * Nummer eines Symbols in der Textebene (ueber allen Figuren), in einer Gruppe mit dem `data-szene` des Symbols.
   * Klein auf seiner Flaeche; ab MARKE_AB als runde Marke an einer Ecke, die `markenSetzen` waehlt.
   */
  function abzeichen(lw, g, q, s, nummer, f, art) {
    const n = el("g", { class: "nummer", "data-szene": g.getAttribute("data-szene") });
    lw.ebene.texte.append(n);
    lw.marken.push({ n, g, q, s, nummer, f, art });
  }

  // Gewicht einer Nummer gegenueber einem Symbol beim Platz einer Nummer (Flaeche der Ueberdeckung).
  const NUMMER_VOR_SYMBOL = 1000;

  /**
   * Erst die runden Marken grosser Symbole, dann die kleinen Nummern: die haben neben ihrem Pilz sechs Plaetze und
   * weichen aus, sonst fand die Marke von Pilz 1 im kleinen Fenster keinen Platz.
   */
  function markenSetzen(lw) {
    const schrift = lw.fs * (lw.dicht ? 1 : ZAHL_SCHRIFT);
    const r = lw.fs * .87;
    const luft = lw.fs * .2;
    const bild = kasten(lw.proj.breite / 2, lw.proj.hoehe / 2, lw.proj.breite, lw.proj.hoehe);
    const symbole = lw.hindernisse.filter((h) => h.von?.dataset?.nummer);
    lw.marken.sort((a, b) => b.s - a.s);
    for (const { n, g, q, s, nummer, f, art } of lw.marken) {
      const gross = s >= MARKE_AB;
      const b = gross ? 2 * r : textBreite(nummer, schrift) + schrift * .23;
      const h = gross ? 2 * r : schrift * 1.25;
      const dx = 1.85 + b / 2, dy = 1.85 + h / 2;
      const lagen = gross ? MARKEN_LAGEN.map(([a, b]) => [a * s, b * s]) :
        art === "pilz" ? [[0, dy], [-dx, 0], [dx, 0], [0, -dy], [-dx, dy], [dx, dy]] : [[0, 0]];
      let kosten = Infinity, platz;
      for (const [a, b0] of lagen) {
        const x = Math.min(Math.max(q.x + a, b / 2), bild.x1 - b / 2);
        const y = Math.min(Math.max(q.y + b0, h / 2), bild.y1 - h / 2);
        const k = kasten(x, y, b, h);
        // Eine Nummer auf einer anderen wiegt mehr als jedes Symbol darunter: zwei Zahlen uebereinander liest keiner.
        // Mit etwas Luft, denn der Browser setzt die Schrift nicht genau in die Mitte des geschaetzten Kastens.
        const mitLuft = kasten(x, y, b + luft, h + luft);
        let wert = lw.nummern.reduce((summe, h) => summe + NUMMER_VOR_SYMBOL * flaecheVon(mitLuft, h), 0);
        for (const symbol of symbole) if (symbol.von !== g || art === "pilz") wert += flaecheVon(k, symbol);
        if (wert < kosten - 1e-9) {
          kosten = wert;
          platz = { x, y, k };
          if (!wert) break;
        }
      }
      const { x, y, k } = platz;
      const zahl_ = el("text", { x, y, "font-size": rund(schrift), class: gross ? "abzeichen-zahl" : "abzeichen-klein" });
      zahl_.textContent = nummer;
      if (gross) n.append(el("circle", { cx: x, cy: y, r, class: `abzeichen${fk(f)}` }));
      n.append(zahl_);
      lw.nummern.push(k);
      hindernis(lw, x, y, b, h, n);
      if (lw.dicht && !gross && art === "pilz") {
        const ort = lw.hindernisse.at(-1);
        ort.ursprung = k;
        ort.lagen = [...lagen, [-dx, -dy], [dx, -dy]].map(([a, v]) => kasten(q.x + a, q.y + v, b, h))
          .filter((k) => k.x0 >= 0 && k.x1 <= bild.x1 && k.y0 >= 0 && k.y1 <= bild.y1);
      }
    }
  }

  /* ---------- Orientierung ---------- */

  // Torbogen und Pfeil, nach oben gezeichnet: oben ist "draussen", der Pfeil zeigt herein auf die Schwelle (0, 0).
  const EINGANG = {
    tor: "M-2.4 1.6V-0.6A2.4 2.4 0 0 1 2.4 -0.6V1.6",
    pfeil: "M0 -2.6V1.6M-1.25 .35L0 1.65L1.25 .35",
  };
  // Stecknadel: Spitze auf dem Ort (0, 0), Kopf darueber.
  const NADEL = { d: "M0 0C-0.7 -1.5 -2.1 -2.5 -2.1 -4.2A2.1 2.1 0 1 1 2.1 -4.2C2.1 -2.5 0.7 -1.5 0 0Z", kopf: -4.2 };

  /** Torbogen mit Pfeil bzw. Stecknadel als Gruppe mit `transform` (Karte und Legende zeichnen dasselbe). */
  const eingangBild = (transform) => el("g", { transform, class: "eingang" },
    el("path", { d: EINGANG.tor, class: "eingang-tor" }), el("path", { d: EINGANG.pfeil, class: "eingang-pfeil" }));
  const nadelBild = (transform) => el("g", { transform, class: "merkpunkt" },
    el("path", { d: NADEL.d, class: "merkpunkt-nadel" }), el("circle", { cy: NADEL.kopf, r: 0.8, class: "merkpunkt-kopf" }));

  /**
   * Eingang der Arena: Torbogen an der Schwelle, Pfeil von dort herein, woher der Weg kommt (`richtung`, Grad wie EI,
   * 0 = Osten). Neutral gezeichnet, Name aus `text`, sonst "Eingang".
   */
  function eingang(lw, o, q, g, k) {
    const { w, mitte } = eingangLage(lw, o, q);
    g.append(eingangBild(`translate(${rund(q.x)} ${rund(q.y)}) rotate(${rund(90 - w)})`));
    const [mx, my] = mitte;
    hindernis(lw, mx, my, 7, 7, g);
    k.name = k.name || t("eingang");
    k.anker = { x: mx, y: my };
    lw.legende.add("eingang");
    return 4;
  }

  /** Lage des Eingangszeichens im Bild: Winkel nach draussen, Mitte (Anker des Namens) und Pfeilende [x, y]. */
  function eingangLage(lw, o, q) {
    const w = lw.proj.winkel(zahl(eigen(o, "richtung"), -720, 720) ?? 90);
    return { w, mitte: polar(q.x, q.y, .6, w), ende: polar(q.x, q.y, 3.4, w) };
  }

  /** Merkpunkt: fester, im Spiel gut sichtbarer Ort zum Zurechtfinden; Stecknadel oder das Symbol aus `symbol`. */
  function merkpunkt(lw, o, q, g, k) {
    if (auswahl(eigen(o, "symbol"), SYMBOLE)) return objekt(lw, o, q, g, k);
    g.append(nadelBild(`translate(${rund(q.x)} ${rund(q.y)})`));
    hindernis(lw, q.x, q.y + NADEL.kopf / 2, 4.6, 6.6, g);
    k.anker = { x: q.x, y: q.y + NADEL.kopf };
    lw.legende.add("merkpunkt");
    return 2.6;
  }

  /* ------------------------------------------------------------ Verhalten */

  /** Helle Klammern ausserhalb des Zeichens lassen die Linie im Inneren unveraendert. */
  function ortSaum(x, y, r) {
    const b = Math.min(42, 150 / r);
    const d = [0, 180].map((w) => bogenPfad(x, y, r, w - b, 2 * b)).join("");
    return el("path", { d, class: "ort-saum" });
  }

  /** Vier kurze Pfeile zeigen die Richtung auch ohne Bewegung. */
  function radial(x, y, r, innen) {
    const g = el("g", { transform: `translate(${rund(x)} ${rund(y)})`, class: "radial" });
    for (const w of [45, 135, 225, 315]) {
      const transform = `rotate(${w}) translate(${rund(r)} 0) rotate(${innen ? 180 : 0})`;
      g.append(el("path", { transform, d: "M-1.6 0H1.5M0 -1.2L1.5 0L0 1.2" }));
    }
    return g;
  }

  /**
   * Nur die Flaeche skaliert. Kugelkern, Anzahl und Endlinie bleiben stehen; beim Schrumpfen auch der Startrand, denn
   * die Grenze des Felds bleibt im Spiel fest, nur die Fuellung zieht sich zusammen.
   */
  function groesseAendern(lw, o, q, g, rb) {
    const art = verhalten(o);
    if (!rb || !["waechst", "schrumpft"].includes(art)) return;
    const innen = art === "schrumpft";
    const ende = zahl(eigen(o, "r_ende"), 1);
    lw.legende.add(art);
    // In einer Szene setzt der Player den Radius je Bild (Gruppe `data-szene-innen`); Start- und Endlinie bleiben stehen.
    if (inSzene(o)) {
      const feld = el("g", { "data-szene-innen": "" }, ...g.childNodes);
      const teilen = innen && g.classList.contains("green");
      if (teilen) {
        g.append(el("circle", { cx: q.x, cy: q.y, r: rb, fill: "#0a352f" }));
      }
      g.append(feld);
      const schild = feld.querySelector(".warnschild");
      if (schild) g.append(schild);
      if (teilen) g.append(...feld.querySelectorAll(".green-kante, .green-winkel"));
      else if (innen) g.append(el("circle", { cx: q.x, cy: q.y, r: rb, class: "startlinie" }));
      if (ende) {
        g.append(el("circle", { cx: q.x, cy: q.y, r: lw.proj.laenge(ende), class: "endlinie" }));
        // Die duenne Linie allein liess offen, wofuer sie steht ("bis zum grossen Kreis" im Text): beschriftet.
        if (!innen) lw.beschriftungen.push({ text: t("endgroesse"), ringtitel: true, x: q.x, y: q.y, r: lw.proj.laenge(ende), art: "name", von: g });
      }
      return;
    }
    const faktor = ende ? ende / radius(o) : (innen ? 1 / lw.faktor : lw.faktor);
    const feld = el("g", { class: `radius-${art}${ende ? "" : " schematisch"}` }, ...g.childNodes);
    feld.style.transformOrigin = `${q.x}px ${q.y}px`;
    feld.style.setProperty("--faktor", faktor);
    g.append(feld);
    if (innen) g.append(el("circle", { cx: q.x, cy: q.y, r: rb, class: "startlinie" }));
    if (ende) g.append(el("circle", { cx: q.x, cy: q.y, r: lw.proj.laenge(ende), class: "endlinie" }));
    g.append(radial(q.x, q.y, rb + 1.6, innen));
  }

  /** Eine gemeinsame Uhr fuer alle Phasen. Der Ring laesst die Mitte frei (evenodd). */
  function wechsel(lw, o, q, g, k) {
    const phasen = liste(eigen(o, "phasen"));
    if (phasen.length < 2 || phasen.length > MAX_OBJEKTE) return lw.problem(k.wo, "Phasen fehlen oder zu viele");
    const f = farbe(lw, o, "schwarz");
    const folge = el("g", { class: "wechsel" });
    folge.style.setProperty("--phasen", phasen.length);
    let aussen = 0;
    for (const [i, phase] of phasen.entries()) {
      const r = radius(phase);
      const innen = zahl(eigen(phase, "r_innen"), 0);
      if (!r || innen === null || innen >= r) return lw.problem(k.wo, "Radien der Phase ungueltig");
      const rb = lw.proj.laenge(r);
      aussen = Math.max(aussen, rb);
      const d = kreisPfad(q.x, q.y, rb) + (innen ? kreisPfad(q.x, q.y, lw.proj.laenge(innen)) : "");
      const muster = lw.muster(i % 2 ? "schraeg" : "punkte", "weiss");
      const teil = el("g", { class: "wechsel-phase" },
        el("path", { d, "fill-rule": "evenodd", class: `wechsel-feld${fk(f)}` }),
        el("path", { d, "fill-rule": "evenodd", class: "wechsel-muster", fill: muster }));
      teil.style.setProperty("--index", i);
      folge.append(teil);
    }
    g.append(folge);
    lw.legende.add("wechsel");
    return aussen;
  }

  /** Teil auf den Weg (dx, dy) schicken: die Animation `arena-bewegt` liest die Verschiebung aus den Variablen. */
  function aufDenWeg(e, weg) {
    e.classList.add("wandert");
    e.style.setProperty("--dx", `${weg.dx}px`);
    e.style.setProperty("--dy", `${weg.dy}px`);
  }

  /**
   * Weg eines bewegten Objekts, im Standbild als Pfeil. Gibt den Weg zurueck, wenn das Objekt selbst wandert (nicht
   * nur die Spitze eines Pfeils), damit sein Name mitlaufen kann.
   */
  function wandern(lw, o, q, g) {
    const ziel = lw.proj.ort(eigen(o, "nach"));
    if (!ziel || !["bewegt", "folgt"].includes(verhalten(o))) return null;
    const weg = { dx: ziel.x - q.x, dy: ziel.y - q.y };
    const start = o.art === "pfeil" ? el("circle", { cx: q.x, cy: q.y, r: 1.2, class: "pfeil-spitze pfeil-gegner" })
      : el("g", {}, ...g.childNodes);
    aufDenWeg(start, weg);
    if (o.art !== "pfeil") {
      const d = `M${p([q.x, q.y])}L${p([ziel.x, ziel.y])}`;
      g.append(el("path", { d, class: "weg-standbild pfeil-linie pfeil-gegner", "marker-end": spitze(lw.ziel, lw.neueId, "gegner") }));
    }
    g.append(start);
    lw.legende.add("wandert");
    return o.art === "pfeil" ? null : weg;
  }

  /* ------------------------------------------------------------ Telegraphen */

  /**
   * Kreis: mit `boden` wie im Spiel (bodenTeile), sonst gefuellt, Umriss oder ladend. Ein Kreis fuer genau einen
   * Spieler ohne `boden: teilen` ist ein Ausweich-Kreis (Zeitbombe): ohne Anzahl, denn "allein" saehe nach
   * Hineingehen aus.
   */
  function kreis(lw, o, q, g, k) {
    const r = radius(o);
    if (r === null) return lw.problem(k.wo, "Radius fehlt (auch in der Mechanik)");
    const rb = lw.proj.laenge(r);
    const d = kreisPfad(q.x, q.y, rb);
    const art = auswahl(eigen(o, "boden"), BODEN);
    const anzahl = anzahlVon(lw, o);
    const green = ArenaGrund.materialVon(o) === "magie" && (art === "teilen" || o.farbe === "gruen" && anzahl);
    if (green) g.classList.add("green");
    if (art && o.fuellung !== "umriss") {
      const legende = art === "teilen" && anzahl?.einer ? "hinein" : art;
      bodenZeichnen(lw, o, art, { d, x: q.x, y: q.y, r: rb, rund: true }, g, legende);
    } else {
      const f = farbe(lw, o, "orange");
      const fuellung = auswahl(eigen(o, "fuellung"), FUELLUNGEN) || "gefuellt";
      if (fuellung !== "umriss") g.append(...farbFlaeche(lw, o, d, f, "telegraph-flaeche"));
      g.append(el("path", { d, class: `telegraph-rand${fuellung === "umriss" ? " dick" : ""}${fk(f)}` }));
    }
    const laden = ["laedt", "leert"].includes(verhalten(o)) || eigen(o, "fuellung") === "laedt";
    if (laden && !g.querySelector(".boden-kern")) {
      g.append(el("circle", { cx: q.x, cy: q.y, r: rb * 0.6, class: `telegraph-kern laedt${verhalten(o) === "leert" ? " leert" : ""}${fk(farbe(lw, o, "orange"))}` }));
    }
    if (green) {
      const kern = g.querySelector(".telegraph-kern");
      if (kern) kern.style.fill = verlauf(lw.ziel, "teilen", "gruen");
      const rand = el("path", { d, class: "green-kante" });
      g.append(rand);
      // Dunkler Saum aussen um den Rand: auf gruenem Arenaboden war das Green sonst nur ein duenner Ring. Er liegt
      // unter der Flaeche, sichtbar bleibt nur die aeussere Haelfte.
      g.prepend(el("path", { d, class: "green-saum" }));
      if (rb > 2.8) {
        const winkel = [45, 135, 225, 315].map((w) =>
          `M${p(polar(q.x, q.y, rb * .92, w - 5))}L${p(polar(q.x, q.y, rb * .81, w))}L${p(polar(q.x, q.y, rb * .92, w + 5))}`);
        g.append(el("path", { d: winkel.join(""), class: "green-winkel" }));
      }
    }
    if (o.effekt === "sog") g.append(el("circle", {
     cx: q.x, cy: q.y, r: rb, stroke: "#fff6ac", fill: "none", "stroke-width": .45, "stroke-dasharray": ".65 .26" }));
   if (o.effekt === "portal") g.append(...portalTeile(q.x, q.y, rb));
    if (["kern", "licht"].includes(o.effekt)) g.append(el("circle", {
      cx: q.x, cy: q.y, r: rb * .45, fill: "#fffcee", opacity: .8 }));
    if (o.effekt === "blase") g.append(el("circle", { cx: q.x, cy: q.y, r: rb, stroke: "#d1faff", fill: "#51cfff55", "stroke-width": .55 }));
    if (o.effekt === "saeule") g.append(el("path", { d: `M${q.x} ${q.y}v${-rb * 2}`, stroke: "#9affcb", "stroke-width": rb * .5, opacity: .52 }));
    // Der Brocken schwebt ueber dem Green und sinkt mit der Fuellung; `data-schwebt` sagt der Sichtpruefung, dass er
    // senkrecht ueber der Flaeche steht. Zackig, denn als glatte hellblaue Raute sah er aus wie die Du-Raute.
    if (o.effekt === "eisbrocken") {
      g.append(el("g", { class: "eisbrocken", "data-schwebt": "1" }, ...eisbrockenTeile(q.x, q.y)));
      lw.legende.add("eisbrocken");
    }
    groesseAendern(lw, o, q, g, rb);
    if (anzahl && (green || art === "teilen" || !anzahl.einer)) anzahlZeigen(lw, anzahl, q, rb, g);
    flaeche(lw, q.x, q.y, rb, g);
    return rb;
  }

  /* ------------------------------------------------------------ Bodenarten (Schema objekt.boden) */

  // Radiale Verlaeufe je Bodenart: Stellen der Farbstopps (Farbe und Deckkraft je Stopp in guide.css, Klasse vl-<art>-<i>).
  const VERLAEUFE = { teilen: [0, 0.8, 1], teleport: [0, 1], warnung: [0, 1], pfuetze: [0, 0.35, 1], gift: [0, 0.7, 1] };

  /** Radialer Verlauf einer Bodenart in einer Spielfarbe als "url(#id)", einmal je Skizze angelegt. */
  function verlauf(ziel, art, f) {
    const schluessel = `verlauf-${art}-${f || "ohne"}`;
    if (ziel.cache.has(schluessel)) return ziel.cache.get(schluessel);
    const id = `${ziel.vorsatz}-${schluessel}`;
    // Der Glanz einer Pfuetze sitzt oben links, darum liegt ihr Verlauf nicht mittig.
    const versatz = art === "pfuetze" ? { cx: 0.4, cy: 0.35 } : {};
    ziel.defs.append(el("radialGradient", { id, ...versatz }, ...VERLAEUFE[art].map((offset, i) => el("stop", { offset, class: `vl-${art}-${i}${fk(f)}` }))));
    ziel.cache.set(schluessel, `url(#${id})`);
    return `url(#${id})`;
  }

  /** Unregelmaessige, weiche Lache im Kreis (x, y, r); fester Zufall aus `saat`, damit sie bei jedem Laden gleich aussieht. */
  function lache(x, y, r, saat) {
    const z = zufall(saat);
    const punkte = Array.from({ length: 10 }, (_, i) => polar(x, y, r * (0.8 + z() * 0.2), i * 36 + z() * 14));
    const mitte = (a, b) => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
    let d = `M${p(mitte(punkte[9], punkte[0]))}`;
    punkte.forEach((pk, i) => {
      d += `Q${p(pk)} ${p(mitte(pk, punkte[(i + 1) % 10]))}`;
    });
    return `${d}Z`;
  }

  /** Kleine Blasen in einer Lache (Kreise um x, y bis 0,55 r), fest verteilt. */
  function blasen(x, y, r, saat, klasse, zahl_) {
    const z = zufall(saat + 1);
    return Array.from({ length: zahl_ }, () => {
      const [bx, by] = polar(x, y, r * 0.55 * z(), z() * 360);
      return el("circle", { cx: bx, cy: by, r: Math.max(0.35, r * (0.05 + z() * 0.05)), class: klasse });
    });
  }

  /** Eisbrocken mit der unteren Spitze bei (x, y): zackiger Splitter mit Bruchkante. */
  const eisbrockenTeile = (x, y) => [
    el("path", { d: `M${p([x, y])}l-2 -1.9 .5 -1.9 1.2 .5 .9 -1.3 1.3 2Z`, class: "eisbrocken-koerper" }),
    el("path", { d: `M${p([x, y])}l-.2 -2.4 .8 -.6`, class: "eisbrocken-kante" }),
  ];

  /** Warndreieck mit Ausrufezeichen um (x, y), halbe Hoehe a. */
  function warndreieck(x, y, a) {
    return [
      el("path", { d: `M${p([x, y - a])}L${p([x + a * 0.95, y + a * 0.7])}H${rund(x - a * 0.95)}Z`, class: "warn-dreieck" }),
      el("path", { d: `M${p([x, y - a * 0.4])}V${rund(y + a * 0.15)}M${p([x, y + a * 0.42])}v.01`, class: "warn-zeichen boden-zeichen" }),
    ];
  }

  /**
   * Strahlenkranz (leuchtender Boden): acht kurze Strahlen. Bei Kreisen aussen am Rand, damit sie auch bei kleinem
   * Kreis sichtbar bleiben und sich vom Warndreieck unterscheiden; bei Vielecken als Sonne in der Mitte.
   */
  function strahlen(x, y, r, l, rund, c) {
    const innen = rund ? r + l * 0.2 : l * 0.45;
    const aussen = rund ? r + l : l * 1.25;
    const kern = rund ? [] : [el("circle", { cx: x, cy: y, r: l * 0.3, class: `boden-sonne${c}` })];
    return [...kern, ...Array.from({ length: 8 }, (_, i) => el("path", { d: `M${p(polar(x, y, innen, i * 45 + 22.5))}L${p(polar(x, y, aussen, i * 45 + 22.5))}`, class: `boden-strahl${c}` }))];
  }

  /**
   * Teile einer Bodenart fuer den Umriss u in Farbe f. `hilfe` liefert Verlauf, Schraffur, Farbmuster und die Saat
   * fuer Lachen; die Legende zeichnet damit ihr kleines Bild. Das Zeichen traegt die Bedeutung, nie nur Farbe.
   */
  function bodenTeile(art, u, f, hilfe) {
    const c = fk(f);
    const { x, y, r } = u;
    const lachenform = (art === "pfuetze" || art === "gift") && u.rund;
    const d = lachenform ? lache(x, y, r, hilfe.saat) : u.d;
    const pfad = (klasse, extra = {}) => el("path", { d, class: `${klasse}${c}`, "fill-rule": u.regel, ...extra });
    const muster = hilfe.muster ? [el("path", { d, fill: hilfe.muster, class: "farb-muster boden-farbmuster", "fill-rule": u.regel })] : [];
    // Fuellung, die von innen bis zum Rand waechst (Uhr des Spiels); bei Vielecken nur die Flaeche.
    const kern = (anteil) => (u.rund ? [el("circle", { cx: x, cy: y, r: r * anteil, class: `boden-kern${c}`, fill: hilfe.verlauf(art) })] : []);
    const a = Math.max(1, Math.min(3.2, r * 0.38));
    if (art === "teilen") {
      const uhr = u.rund ? [el("path", { d: kreisPfad(x, y, r * 0.86), class: `boden-innenring${c}` }), el("path", { d: bogenPfad(x, y, r * 0.86, 90, -110), class: "boden-uhr" })] : [];
      return [pfad("boden-flaeche-verlauf", { fill: hilfe.verlauf(art) }), ...muster, pfad("boden-glut"), pfad("boden-rand-hell"), ...uhr];
    }
    if (art === "teleport") {
      const s = u.rund ? r : r * 0.5;
      const wirbel = [0.2, 0.4, 0.64].map((anteil) => {
        const ri = s * anteil;
        return el("path", { d: `M${p([x, y - ri])}A${rund(ri)} ${rund(ri)} 0 1 1 ${p([x - ri, y])}`, class: "boden-wirbel" });
      });
      return [pfad("boden-flaeche-verlauf", { fill: hilfe.verlauf(art) }), ...muster, ...kern(0.55), pfad("boden-rand-hell"), ...wirbel];
    }
    if (art === "warnung") {
      const innen = u.rund ? [el("circle", { cx: x, cy: y, r: r * 0.6, class: `boden-innenring-voll${c}` })] : [];
      return [pfad("boden-warn-aussen"), ...muster, ...kern(0.6), pfad("boden-rand-dick"), ...innen, ...warndreieck(x, y, a)];
    }
    if (art === "pfuetze") {
      const glanz = el("ellipse", { cx: x - r * 0.2, cy: y - r * 0.38, rx: r * 0.32, ry: r * 0.11, class: "boden-glanz" });
      return [pfad("boden-pfuetze", { fill: hilfe.verlauf(art) }), ...muster, pfad("boden-pfuetze-rand"), glanz, ...blasen(x, y, r, hilfe.saat, `boden-blase${c}`, 3)];
    }
    if (art === "gift") {
      return [pfad("boden-gift", { fill: hilfe.verlauf(art) }), ...muster, pfad("boden-gift-rand"), ...blasen(x, y, r, hilfe.saat, `boden-blase-voll${c}`, 5)];
    }
    return [pfad("boden-schraffur", { fill: hilfe.gefahr() }), pfad("boden-glut"), pfad("boden-rand-hell"), ...strahlen(x, y, r, Math.max(1.1, Math.min(3, r * 0.3)), u.rund, c)];
  }

  /**
   * Bodenart eines Kreises oder Bodenfelds zeichnen und in die Legende eintragen (`legende`: Schluessel des Eintrags,
   * wenn er von der Art abweicht, z. B. hinein statt teilen).
   */
  function bodenZeichnen(lw, o, art, u, g, legende = art) {
    const f = farbe(lw, o, BODEN_FARBE[art]);
    const hilfe = {
      verlauf: (a) => verlauf(lw.ziel, a, f),
      gefahr: () => lw.muster("gefahr", f || "rot"),
      muster: lw.farbMuster(f, true),
      saat: (Math.round(u.x * 31 + u.y * 17) | 0) + 1,
    };
    const material = ArenaGrund.materialVon(o);
    const teile = bodenTeile(art, u, f, hilfe);
    if (art === "warnung") {
      teile.splice(-2);
      teile.push(el("g", { class: "warnschild" }, ...warndreieck(u.x, u.y, lw.fs * .98)));
    }
    if (material) teile.splice(1, 0, el("path", { d: u.d, "fill-rule": u.regel,
      class: `material-feld stoff-${material}`, fill: ArenaGrund.materialMuster(lw.ziel, material, 0, f) }));
    g.append(...teile);
    if (!verhalten(o) || ["laedt", "leert"].includes(verhalten(o))) {
      const kern = g.querySelector(".boden-kern");
      kern?.classList.add("laedt");
      if (verhalten(o) === "leert") kern?.classList.add("leert");
    }
    lw.legende.add(`boden:${legende}`);
  }

  /**
   * Anzahl eines Kreises als {n, einer, wort, legende}: n = so viele muessen mindestens hinein, einer = genau ein
   * Spieler, wort = Text der Pille ("4 Spieler", "allein"), legende = ihre Erklaerung; null ohne gueltige Anzahl.
   */
  function anzahlVon(lw, o) {
    const anzahl = eigen(o, "anzahl");
    if (anzahl === "jeder") return { n: 1, einer: true, wort: t("anzahl_allein"), legende: t("legende.anzahl_einer") };
    const min = istObjekt(anzahl) ? zahl(eigen(anzahl, "min"), 1, 10) : null;
    if (min === null) return null;
    const ohneMax = eigen(anzahl, "max") === undefined;
    const max = ohneMax ? null : zahl(eigen(anzahl, "max"), 1, 10);
    if (!ohneMax && max === null) return null;
    if (ohneMax) return { n: min, einer: false, wort: t("anzahl_ab", { n: min }), legende: t(min === 1 ? "legende.anzahl_ab_einer" : "legende.anzahl_ab", { n: min }) };
    if (min !== max) return { n: min, einer: false, wort: t("anzahl_bereich", { min, max }), legende: t("legende.anzahl_bereich", { min, max }) };
    if (max === 1) return { n: 1, einer: true, wort: t("anzahl_allein"), legende: t("legende.anzahl_einer") };
    return { n: min, einer: false, wort: t("anzahl", { n: min }), legende: t("legende.anzahl_genau", { n: min }) };
  }

  /**
   * Anzahl als Pille und, wenn der Kreis gross genug ist, bis zu 6 Spielermarken. Passt die Pille in den Kreis, steht
   * sie in der Mitte, sonst weicht sie wie ein Name am Kreis aus. Sie kommt vor dem Namen des Kreises dran.
   */
  function anzahlZeigen(lw, anzahl, q, rb, g) {
    // Die Legende erklaert jede gezeigte Pille ("ab 4x": mindestens 4 stehende Spieler, du zaehlst mit).
    lw.anzahlen.set(anzahl.wort, anzahl.legende);
    legendeMerken(lw, [`anzahl:${anzahl.wort}`], g.getAttribute("data-szene"));
    const rm = Math.max(0.55, Math.min(1.3, rb * 0.12));
    const marken = Math.min(anzahl.n, 6);
    // Nur wenn die Reihe in den Kreis passt; sonst steht die Zahl allein da.
    if (marken * rm * 2.6 <= rb * 1.5) {
      lw.hindernisse.push(kasten(q.x, q.y - rb * .62, marken * rm * 2.6, rm * 2));
      for (let i = 0; i < marken; i++) g.append(el("circle", { cx: q.x + (i - (marken - 1) / 2) * rm * 2.6, cy: q.y - rb * .62, r: rm, class: "boden-spieler" }));
    }
    const { breite, hoehe } = auspraegung(lw, { art: "anzahl", text: anzahl.wort });
    const passt = breite <= rb * 1.6 && hoehe <= rb * 0.9;
    if (passt) lw.beschriftungen.push({ text: anzahl.wort, x: q.x, y: q.y + rb * 0.15, r: 0, fest: true, art: "anzahl", von: g, kreis: { y: q.y, r: rb } });
    else lw.beschriftungen.push({ text: anzahl.wort, x: q.x, y: q.y, r: rb, art: "anzahl", von: g, seite: "oben" });
  }

  /** Telegraph aus einer Form von arena_grund (ring, kegel, vieleck) in einer Spielfarbe. */
  function formTelegraph(lw, o, g, k, gestalt, standard = "orange") {
    const u = ArenaGrund.umriss(lw, gestalt, o);
    if (!u) return lw.problem(k.wo, "Angaben fehlen oder ungueltig");
    const f = farbe(lw, o, standard);
    g.append(...farbFlaeche(lw, o, u.d, f, "telegraph-flaeche", u.regel), el("path", { d: u.d, class: `telegraph-rand${fk(f)}`, "fill-rule": u.regel }));
    return u;
  }
  /**
   * Ring; mit `waende` (Kaefig aus Wandstuecken) nur die Stuecke: `anzahl` gleich verteilt ab Osten, je `laenge`
   * (Welt, entlang der Ringmitte), hoechstens 90 % ihres Abschnitts, damit Luecken bleiben.
   */
  function ring(lw, o, q, g, k) {
    const waende = eigen(o, "waende");
    if (waende === undefined) {
      const u = formTelegraph(lw, o, g, k, "ring");
      for (let i = 1; u && i < o.wellen; i++) g.append(el("circle", {
        cx: q.x, cy: q.y, r: lw.proj.laenge(o.r) * (1 - i / o.wellen),
        class: `telegraph-rand${fk(farbe(lw, o, "orange"))}` }));
      // Laden oder Leeren in der Szene: ein Kern zwischen Innen- und Aussenradius, den der Player je Bild auf den
      // Fuellstand legt. Die Skizze zeigt keinen.
      const laden = ["laedt", "leert"].includes(verhalten(o)) || eigen(o, "fuellung") === "laedt";
      if (u && laden && text(eigen(o, "szene_id"))) {
        const [aussen, innen] = [lw.proj.laenge(o.r), lw.proj.laenge(zahl(eigen(o, "r_innen"), 0) ?? 0)];
        g.append(el("path", { d: ringKernPfad(q, innen, aussen, 0.6), "fill-rule": "evenodd",
          class: `telegraph-kern${fk(farbe(lw, o, "orange"))}`, "data-kern-ring": `${rund(innen)} ${rund(aussen)}` }));
      }
      return u?.r ?? null;
    }
    const [r, ri] = [radius(o), zahl(eigen(o, "r_innen"), 0)];
    const anzahl = zahl(eigen(waende, "anzahl"), 2, 36);
    const laenge = zahl(eigen(waende, "laenge"), 1);
    if (r === null || ri === null || ri >= r || anzahl === null || laenge === null) return lw.problem(k.wo, "Ring oder Waende ungueltig");
    const abschnitt = 360 / Math.floor(anzahl);
    const spanne = Math.min(0.9 * abschnitt, ((2 * laenge) / (r + ri)) * (180 / Math.PI));
    const start = lw.proj.winkel(0) - spanne / 2;
    const [rb, rib] = [lw.proj.laenge(r), lw.proj.laenge(ri)];
    const d = Array.from({ length: Math.floor(anzahl) }, (_, i) => ArenaGrund.sichelPfad(q.x, q.y, rb, rib, start + i * abschnitt, start + i * abschnitt + spanne)).join("");
    const f = farbe(lw, o, "orange");
    g.append(...farbFlaeche(lw, o, d, f, "telegraph-flaeche"), el("path", { d, class: `telegraph-rand${fk(f)}` }));
    return (rb - rib) / 2;
  }
  /** Kegel; `text` steht an seiner Mitte (in der Flaeche, sonst knapp daneben). */
  function kegel(lw, o, q, g, k) {
    const u = formTelegraph(lw, o, g, k, "kegel");
    if (!u) return null;
    k.anker = { x: u.x, y: u.y };
    const breite = zahl(eigen(o, "breite"), 0.1, 360) ?? 0;
    const sinn = drehSinn(o);
    const w = ArenaGrund.richtungVon(lw, o, q);
    if (sinn && w !== null) drehPfeil(lw, g, drehPfeilPfad(q, lw.proj.laenge(radius(o)), w + (sinn * breite) / 2, sinn));
    return u.r;
  }

  /** Drehrichtung einer Flaeche mit `dreht` (+1 gegen den Uhrzeigersinn, -1 mit ihm), ohne Drehung 0. */
  const drehSinn = (o) => Math.sign(zahl(eigen(o, "dreht")) ?? 0);

  // Bogenpfeil an drehenden Flaechen: Laenge des Bogens und der Spitze in Bildeinheiten, hoechster Bogen in Grad,
  // Abstand vom Rand der Flaeche bis zum Bogenanfang.
  const DREHPFEIL = { laenge: 9, spitze: 1.5, bogen_max: 70, abstand: 0.8 };

  /**
   * Pfad des Drehpfeils: Bogen um die Mitte m im Abstand r ab Bildwinkel w in Drehrichtung `sinn`, mit offener
   * Spitze; zeigt im Standbild, wohin Strahl oder Kegel weiterlaufen. `bogen` (Grad) ersetzt die feste Laenge.
   */
  function drehPfeilPfad(m, r, w, sinn, bogen = null) {
    if (!(r > DREHPFEIL.spitze) || !sinn) return "";
    const grad = (l) => (l / r) * (180 / Math.PI);
    const w0 = w + sinn * grad(DREHPFEIL.abstand);
    bogen ??= Math.min(DREHPFEIL.bogen_max, grad(DREHPFEIL.laenge));
    const punkte = Array.from({ length: 9 }, (_, i) => polar(m.x, m.y, r, w0 + (sinn * bogen * i) / 8));
    return `M${punkte.map(p).join("L")}${offeneSpitze(...punkte.slice(-2))}`;
  }

  /** Offene Spitze (zwei Schenkel) am Ende der Strecke a -> b, Bildpunkte als [x, y]. */
  function offeneSpitze(a, b) {
    const l = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1;
    const [ux, uy] = [(b[0] - a[0]) / l, (b[1] - a[1]) / l];
    const s = DREHPFEIL.spitze;
    const schenkel = (seite) => [b[0] - ux * s - seite * uy * s * 0.7, b[1] - uy * s + seite * ux * s * 0.7];
    return `M${p(schenkel(1))}L${p(b)}L${p(schenkel(-1))}`;
  }

  // Laenge des Laufpfeils auf einer wandernden Flaeche in Bildeinheiten.
  const LAUFPFEIL = 8;

  /**
   * Laufrichtung einer wandernden Flaeche: kurzer Pfeil durch ihre Mitte q in Richtung `laufrichtung` (Grad in der
   * Welt). Er wandert mit der Flaeche, so zeigt auch das Standbild, wohin sie laeuft.
   */
  function laufPfeil(lw, o, q, g) {
    const w = zahl(eigen(o, "laufrichtung"), -720, 720);
    if (w === null || !q) return;
    const [a, b] = [-1, 1].map((s) => polar(q.x, q.y, (s * LAUFPFEIL) / 2, lw.proj.winkel(w)));
    g.append(el("path", { d: `M${p(a)}L${p(b)}${offeneSpitze(a, b)}`, class: "lauf-pfeil" }));
    lw.legende.add("laeuft");
  }

  /** Drehpfeil in die Gruppe einer Flaeche; er steht als "dreht" in der Legende. */
  /** Drehpfeil mit Pfad `d`; `leer` legt ihn auch ohne Pfad an (Szene: der Player setzt ihn, sobald er passt). */
  function drehPfeil(lw, g, d, leer = false) {
    if (!d && !leer) return;
    g.append(el("path", { d, class: "dreh-pfeil" }));
    lw.legende.add("dreht");
  }

  /**
   * Flaeche eines Kreises oder Bodenfelds als weiches Hindernis: fremde Anzahl-Pillen meiden sie, wo sie koennen
   * ("allein" in einer Gefahrenflaeche liest sich wie deren Anzahl). Nie eine Ueberdeckung.
   */
  function flaeche(lw, x, y, r, g) {
    lw.hindernisse.push({ ...kasten(x, y, r * 2, r * 2, g), weich: true });
  }

  /** Bodenfeld (z. B. Oel, Gift): Kreis um `ort` mit `r` oder Vieleck aus `punkte`; mit `boden` wie im Spiel. */
  function bodenfeld(lw, o, q, g, k) {
    const gestalt = Array.isArray(eigen(o, "punkte")) ? "vieleck" : "kreis";
    const art = auswahl(eigen(o, "boden"), BODEN);
    if (art) {
      const u = ArenaGrund.umriss(lw, gestalt, o);
      if (!u) return lw.problem(k.wo, "Angaben fehlen oder ungueltig");
      bodenZeichnen(lw, o, art, { ...u, rund: gestalt === "kreis" }, g);
      flaeche(lw, u.x, u.y, u.r, g);
      laufPfeil(lw, o, q, g);
      return u.r;
    }
    const u = formTelegraph(lw, o, g, k, gestalt, "grau");
    if (u) {
      g.firstChild.classList.add("bodenfeld");
      flaeche(lw, u.x, u.y, u.r, g);
      laufPfeil(lw, o, q, g);
    }
    return u ? u.r : null;
  }

  /** Keile ("Pizza"): `zahl` gleich verteilte Kegel ab `start` Grad, Breite sonst halb so gross wie der Abstand; `text` am ersten Keil. */
  function keile(lw, o, q, g, k) {
    const r = radius(o);
    const n = zahl(eigen(o, "zahl"), 1, 36);
    if (r === null || n === null) return lw.problem(k.wo, "Radius oder Zahl fehlt");
    const rb = lw.proj.laenge(r);
    const f = farbe(lw, o, "orange");
    const abstand = 360 / Math.floor(n);
    const breite = zahl(eigen(o, "breite"), 0.1, abstand) ?? abstand / 2;
    const start = lw.proj.winkel(zahl(eigen(o, "start"), -720, 720) ?? 90);
    for (let i = 0; i < Math.floor(n); i++) {
      const mitte = start + i * abstand;
      const d = kegelPfad(q.x, q.y, rb, mitte - breite / 2, mitte + breite / 2);
      g.append(...farbFlaeche(lw, o, d, f, "telegraph-flaeche"), el("path", { d, class: `telegraph-rand${fk(f)}` }));
    }
    // Wie beim Kegel: Mitte des ersten Keils, nicht die Mitte aller Keile (dort steht meist der Boss).
    const [ax, ay] = polar(q.x, q.y, rb * 0.6, start);
    k.anker = { x: ax, y: ay };
    return rb * 0.3;
  }

  /** Ziel eines Objekts mit `nach`; meldet ein Problem, wenn es fehlt. */
  function zielVon(lw, o, k) {
    const ziel = lw.proj.ort(eigen(o, "nach"));
    if (!ziel) lw.problem(k.wo, "Ziel (nach) fehlt oder unbekannt");
    return ziel;
  }

  /** Strahl: Band von `von` nach `nach`, Breite in EI-Einheiten; `text` steht neben der Mitte des Bands. */
  /** Halbe Breite eines Strahls im Bild (`breite` in Welteinheiten, ohne Angabe 100). */
  const strahlHalb = (proj, o) => proj.laenge(zahl(eigen(o, "breite"), 1) ?? 100) / 2;

  /** Band von q bis ziel (Bildpunkte) mit halber Breite b als Pfad; zu kurz: Leerstring. */
  function bandPfad(q, ziel, b) {
    const laenge = Math.hypot(ziel.x - q.x, ziel.y - q.y);
    if (laenge < 1e-6) return "";
    const [nx, ny] = [(-(ziel.y - q.y) / laenge) * b, ((ziel.x - q.x) / laenge) * b];
    return vieleckPfad([[q.x + nx, q.y + ny], [ziel.x + nx, ziel.y + ny], [ziel.x - nx, ziel.y - ny], [q.x - nx, q.y - ny]]);
  }

  /**
   * Rand eines Bands wie `bandPfad`, aber ohne die Enden in `offen` ("anfang", "ende"): dort stoesst ein sichtbares
   * Stueck derselben Karte an, ein Rand quer zeigte sonst Naehte.
   */
  function randPfad(q, ziel, b, offen = []) {
    const laenge = Math.hypot(ziel.x - q.x, ziel.y - q.y);
    if (laenge < 1e-6) return "";
    const [nx, ny] = [(-(ziel.y - q.y) / laenge) * b, ((ziel.x - q.x) / laenge) * b];
    const [a1, b1, b2, a2] = [[q.x + nx, q.y + ny], [ziel.x + nx, ziel.y + ny], [ziel.x - nx, ziel.y - ny], [q.x - nx, q.y - ny]];
    const zu = (ende, punkt) => `${offen.includes(ende) ? "M" : "L"}${p(punkt)}`;
    return `M${p(a2)}${zu("anfang", a1)}L${p(b1)}${zu("ende", b2)}L${p(a2)}`;
  }

  /** Gefuellter Teil eines Rings um q: von `innen` nach aussen bis zum Anteil `f` der Breite (leer bei 0). */
  function ringKernPfad(q, innen, aussen, f) {
    const bis = innen + (aussen - innen) * Math.max(0, Math.min(1, f));
    return bis - innen < 1e-3 ? "" : kreisPfad(q.x, q.y, bis) + (innen > 0 ? kreisPfad(q.x, q.y, innen) : "");
  }

  /** Bildwinkel (Grad, gegen den Uhrzeigersinn) von q nach ziel. */
  const strahlWinkel = (q, ziel) => (Math.atan2(-(ziel.y - q.y), ziel.x - q.x) * 180) / Math.PI;

  /** Drehpfeil an der Spitze eines Strahls von q nach ziel (halbe Breite b): der Bogen beginnt neben dem Band. */
  function strahlDrehPfad(q, ziel, b, sinn) {
    const laenge = Math.hypot(ziel.x - q.x, ziel.y - q.y);
    if (!(laenge > b)) return "";
    return drehPfeilPfad(q, laenge, strahlWinkel(q, ziel) + (sinn * Math.asin(b / laenge) * 180) / Math.PI, sinn);
  }

  function strahl(lw, o, q, g, k) {
    const ziel = zielVon(lw, o, k);
    if (!ziel) return null;
    const laenge = Math.hypot(ziel.x - q.x, ziel.y - q.y);
    // In einer Szene legt der Player den Umriss je Bild neu: ein Strahl, dessen Zielweg am Ursprung beginnt, bekommt
    // seine Pfade trotzdem, anfangs leer. In der Skizze bleibt er ein Fehler.
    const szene = Boolean(text(eigen(o, "szene_id")));
    if (laenge < 0.5 && !szene) return lw.problem(k.wo, "Strahl ohne Laenge");
    const b = strahlHalb(lw.proj, o);
    const d = bandPfad(q, ziel, b);
    const f = farbe(lw, o, "orange");
    const feuer = ArenaGrund.materialVon(o) === "feuer";
    if (feuer) {
      for (const [breite, farbe, deckkraft] of [[4.5, "#ff3b0a", .12], [2, "#ff6218", .28]]) {
        g.append(el("path", { d, class: "feuersaum", fill: "none", stroke: farbe, "stroke-width": breite, opacity: deckkraft }));
      }
    }
    g.append(...farbFlaeche(lw, o, d, f, "telegraph-flaeche"), el("path", { d, class: `telegraph-rand${fk(f)}` }));
    if (feuer) g.append(el("path", { d: bandPfad(q, ziel, b * .27), class: "feuerkern" }));
    const sinn = drehSinn(o);
    if (sinn) drehPfeil(lw, g, strahlDrehPfad(q, ziel, b, sinn), szene);
    k.anker = { x: (q.x + ziel.x) / 2, y: (q.y + ziel.y) / 2 };
    return Math.max(b, 1.2);
  }

  /** Wand von `von` nach `nach`: schraffiertes Band (Gefahr, nicht durchlaufen). */
  function wand(lw, o, q, g, k) {
    const ziel = zielVon(lw, o, k);
    if (!ziel) return null;
    const d = `M${p([q.x, q.y])}L${p([ziel.x, ziel.y])}`;
    g.append(el("path", { d, class: "wand-grund" }), el("path", { d, class: "wand", stroke: lw.muster("gefahr", farbe(lw, o, "rot") || "rot") }));
    lw.legende.add("gefahr");
    return null;
  }

  /**
   * Pfad `d` der Zickzacklinie eines Fadens von q nach ziel (Bildkoordinaten). Der Player legt ihn je Bild neu, da
   * gestreckt der Zickzack wie eine Treppe aussaehe. Mit `luecke` (Anteil der Laenge) ist er gerissen.
   */
  function fadenPfad(q, ziel, luecke = 0, bahn = null) {
    const laenge = Math.hypot(ziel.x - q.x, ziel.y - q.y);
    if (laenge < 0.5) return "";
    if (bahn && !luecke) return `M${p([q.x, q.y])}L${p([ziel.x, ziel.y])}`;
    const n = Math.max(2, Math.round(laenge / 1.6));
    const [ux, uy] = [(ziel.x - q.x) / laenge, (ziel.y - q.y) / laenge];
    const punkt = (i) => {
      const versatz = i === 0 || i === n ? 0 : i % 2 ? 0.6 : -0.6;
      return p([q.x + (ziel.x - q.x) * (i / n) - uy * versatz, q.y + (ziel.y - q.y) * (i / n) + ux * versatz]);
    };
    const alle = Array.from({ length: n + 1 }, (_, i) => i);
    if (!(luecke > 0)) return `M${alle.map(punkt).join("L")}`;
    // Gerissen: die Mitte (Anteil `luecke`) fehlt, zwei Stuecke bleiben an den Enden haengen.
    const [a, b] = [Math.floor((n * (1 - luecke)) / 2), Math.ceil((n * (1 + luecke)) / 2)];
    return `M${alle.slice(0, a + 1).map(punkt).join("L")}M${alle.slice(b).map(punkt).join("L")}`;
  }

  /** Faden zwischen zwei Orten (z. B. Verbindung Spieler-Gegner): Zickzacklinie; `text` an der Mitte wie am Pfeil. */
  function bahnTeile(d, bahn, f) {
    const linie = (zusatz) => el("path", { d, class: `faden${fk(f)} ${zusatz}` });
    return bahn ? [linie(`bahn-${bahn} unterzug`), linie(`bahn-${bahn}`)] : [linie("")];
  }

  function faden(lw, o, q, g, k) {
    const ziel = zielVon(lw, o, k);
    if (!ziel) return null;
    const d = fadenPfad(q, ziel, 0, o.bahn);
    if (!d && !inSzene(o)) return lw.problem(k.wo, "Faden ohne Laenge");
    g.append(...bahnTeile(d, o.bahn, farbe(lw, o, "lila")));
    k.anker = { x: (q.x + ziel.x) / 2, y: (q.y + ziel.y) / 2 };
    return 1.2;
  }

  /**
   * Kugel (z. B. ein Verfolger): leuchtender Kern, Schadensring `r`, Schweif entgegen dem Driftziel `nach`. Der
   * Schweif misst in Bildpixeln, sonst waere er in grossen Arenen nur ein Punkt.
   */
  /**
   * Winkel (Grad in der Welt) der Geschosse einer Gruppe: `stueck` gleichmaessig rundum ab `richtung`, mit `breite`
   * (Faecher unter 360 Grad) gleichmaessig von Rand zu Rand um `richtung`.
   */
  function geschossWinkel(stueck, richtung, breite) {
    const w0 = typeof richtung === "number" ? richtung : 0;
    if (typeof breite !== "number" || breite >= 360 || stueck < 2) return Array.from({ length: stueck }, (_, i) => w0 + (i * 360) / stueck);
    return Array.from({ length: stueck }, (_, i) => w0 - breite / 2 + (i * breite) / (stueck - 1));
  }

  /**
   * Gruppe kleiner Geschosse (Szene, `art: "geschosse"`): `stueck` Punkte im Abstand `r` um den Ort (kleine Blobs,
   * Splitter). Der Player setzt je Bild Abstand und Winkel jedes Punkts.
   */
  function geschosse(lw, o, q, g, k) {
    const stueck = zahl(eigen(o, "stueck"), 1, 60);
    if (stueck === null) return lw.problem(k.wo, "stueck fehlt oder ungueltig");
    const f = farbe(lw, o, "rot");
    const rb = lw.proj.laenge(zahl(eigen(o, "r"), 0) ?? 0);
    for (const w of geschossWinkel(Math.round(stueck), zahl(eigen(o, "richtung"), -720, 720), zahl(eigen(o, "breite"), 0.1, 360))) {
      const [cx, cy] = polar(q.x, q.y, rb, lw.proj.winkel(w));
      g.append(el("circle", { cx: rund(cx), cy: rund(cy), r: 1.1, class: `geschoss${fk(f)}` }));
    }
    lw.legende.add("geschosse");
    return Math.max(rb, 2.6);
  }

  function kugel(lw, o, q, g, k) {
    const f = farbe(lw, o, "rot");
    const r = radius(o);
    const rb = r === null ? 0 : lw.proj.laenge(r);
    if (r !== null) {
      const d = kreisPfad(q.x, q.y, rb);
      g.append(...farbFlaeche(lw, o, d, f, "kugel-feld"), el("path", { d, class: `kugel-ring${fk(f)}` }));
    }
    groesseAendern(lw, o, q, g, rb);
    const ziel = verhalten(o) ? null : lw.proj.ort(eigen(o, "nach"));
    if (ziel && Math.hypot(ziel.x - q.x, ziel.y - q.y) > 0.5) {
      const w = (Math.atan2(-(ziel.y - q.y), ziel.x - q.x) * 180) / Math.PI;
      const laenge = Math.max(6, 2.6 + SCHWEIF.laenge * lw.fs, rb + SCHWEIF.ueber_ring * lw.fs);
      const halb = Math.max(1.1, SCHWEIF.halbe_breite * lw.fs);
      g.append(el("path", { d: vieleckPfad([polar(q.x, q.y, halb, w + 90), polar(q.x, q.y, laenge, w + 180), polar(q.x, q.y, halb, w - 90)]), class: `kugel-schweif${fk(f)}` }));
      // Der eigene Name darf den Schweif nicht verdecken (er zeigt die Richtung); fuer andere Namen bleibt er frei,
      // sonst finden sie in vollen Szenen keinen Platz.
      const ende = polar(q.x, q.y, laenge, w + 180);
      const vorher = lw.hindernisse.length;
      linieAlsHindernis(lw, [polar(q.x, q.y, 2.6, w + 180), ende], g);
      for (const h of lw.hindernisse.slice(vorher)) h.nurEigen = true;
    }
    g.append(el("circle", { cx: q.x, cy: q.y, r: 2.6, class: `kugel-hof${fk(f)}` }), el("circle", { cx: q.x, cy: q.y, r: 1.35, class: `kugel-kern${fk(f)}` }));
    hindernis(lw, q.x, q.y, 3.2, 3.2, g);
    return r === null ? 2.6 : Math.max(2.6, lw.proj.laenge(r));
  }

  /* ------------------------------------------------------------ Bewegung und Text */

  /** Pfeilspitze einmal je Skizze und Pfeilart (die Spitze traegt die Farbe der Art). */
  function spitze(ziel, neueId, bewegung = "laufweg") {
    const schluessel = `spitze-${bewegung}`;
    if (ziel.cache.has(schluessel)) return ziel.cache.get(schluessel);
    const id = neueId(schluessel);
    ziel.defs.append(el("marker", { id, viewBox: "0 0 6 6", refX: 4.5, refY: 3, markerWidth: 4, markerHeight: 4, orient: "auto" }, el("path", { d: "M0 0L6 3L0 6Z", class: `pfeil-spitze pfeil-${bewegung}` })));
    ziel.cache.set(schluessel, `url(#${id})`);
    return `url(#${id})`;
  }

  /** Pfeilart eines Objekts (ohne Angabe: eigener Laufweg) und ihr Legenden-Schluessel. */
  function bewegungVon(o) {
    const art = auswahl(eigen(o, "bewegung"), BEWEGUNGEN) || "laufweg";
    return { art, klasse: `pfeil-linie pfeil-${art}`, legende: art === "laufweg" ? "pfeil" : `pfeil:${art}` };
  }

  /** Hindernisse entlang einer Linie, damit keine Beschriftung auf dem Laufweg liegt. */
  function linieAlsHindernis(lw, punkte, g) {
    for (let i = 1; i < punkte.length; i++) {
      const [a, b] = [punkte[i - 1], punkte[i]];
      const n = Math.max(1, Math.ceil(Math.hypot(b[0] - a[0], b[1] - a[1]) / 2));
      for (let j = 0; j <= n; j++) hindernis(lw, a[0] + ((b[0] - a[0]) * j) / n, a[1] + ((b[1] - a[1]) * j) / n, 1.6, 1.6, g);
    }
  }

  /** Pfeil von `von` nach `nach`; die Enden halten Abstand zu den Figuren, `text` steht an der Mitte. */
  function pfeil(lw, o, q, g, k) {
    const ziel = zielVon(lw, o, k);
    if (!ziel) return null;
    const laenge = Math.hypot(ziel.x - q.x, ziel.y - q.y);
    if (!laenge || (laenge < 8 && o.bewegung !== "stoss")) return lw.problem(k.wo, "Pfeil zu kurz");
    const luecke = Math.min(3.6, laenge * .18);
    const [ux, uy] = [(ziel.x - q.x) / laenge, (ziel.y - q.y) / laenge];
    const a = [q.x + ux * luecke, q.y + uy * luecke];
    const b = [ziel.x - ux * luecke, ziel.y - uy * luecke];
    const bewegung = bewegungVon(o);
    g.append(el("path", { d: `M${p(a)}L${p(b)}`, class: bewegung.klasse, "marker-end": spitze(lw.ziel, lw.neueId, bewegung.art) }));
    linieAlsHindernis(lw, [a, b], g);
    lw.legende.add(bewegung.legende);
    k.anker = { x: (a[0] + b[0]) / 2, y: (a[1] + b[1]) / 2 };
    return 1.2;
  }

  /** Bogen um `um` (Ort, sonst Arenamitte) im Abstand `anteil * arena.r` von Winkel `von` nach `nach` (kurzer Weg). */
  function bogen(lw, o, q, g, k) {
    const anteil = zahl(eigen(o, "anteil"), 0.02, 3);
    const von = zahl(eigen(o, "von"), -720, 720);
    const nach = zahl(eigen(o, "nach"), -720, 720);
    if (anteil === null || von === null || nach === null) return lw.problem(k.wo, "Anteil oder Winkel fehlt");
    // Kuerzester Weg: von 336 nach 303 laeuft im Uhrzeigersinn, von 350 nach 10 gegen ihn.
    const spanne = ((((nach - von) % 360) + 540) % 360) - 180;
    if (Math.abs(spanne) < 3) return lw.problem(k.wo, "Bogen zu kurz");
    const r = anteil * lw.proj.mitte.r;
    const a0 = lw.proj.winkel(von);
    const bewegung = bewegungVon(o);
    g.append(el("path", { d: bogenPfad(q.x, q.y, r, a0, spanne), class: bewegung.klasse, "marker-end": spitze(lw.ziel, lw.neueId, bewegung.art) }));
    const schritte = Math.max(2, Math.ceil(Math.abs(spanne) / 6));
    linieAlsHindernis(lw, Array.from({ length: schritte + 1 }, (_, j) => polar(q.x, q.y, r, a0 + (spanne * j) / schritte)), g);
    lw.legende.add(bewegung.legende);
    const [ax, ay] = polar(q.x, q.y, r, a0 + spanne / 2);
    k.anker = { x: ax, y: ay };
    return 1.2;
  }

  /**
   * Fahne auf einem Ring am Boden (Mitte x, y; Ring-Radius r): hell mit dunklem Rand, so hebt sie sich von jeder
   * Gefahrenfarbe ab, auch in Graustufen und bei Rot-Gruen-Schwaeche. Ein lila Kreis mit Kreuz sah wie Du aus.
   */
  function zielFahne(x, y, r) {
    const ring = `M${p([x - r, y])}A${rund(r)} ${rund(r * 0.45)} 0 1 0 ${p([x + r, y])}A${rund(r)} ${rund(r * 0.45)} 0 1 0 ${p([x - r, y])}Z`;
    const fahne = `M${p([x, y])}V${rund(y - 2.6 * r)}L${p([x + 1.7 * r, y - 2.15 * r])}L${p([x, y - 1.7 * r])}`;
    return [[ring, "ziel-strich"], [fahne, "ziel-strich ziel-fahne"]].flatMap(([d, c]) => [el("path", { d, class: "ziel-halo" }), el("path", { d, class: c })]);
  }

  /**
   * Ziel: Fahne am Zielplatz ("hierhin laufen", sicherer Punkt). Sie steht neben dem Punkt; Name und Klammern
   * "ungefaehr" richten sich nach ihrem Fuss (`k.anker`), sonst lag die rechte Klammer unter dem Fahnenring.
   */
  function ziel(lw, o, q, g, k) {
    const r = 2.2 * groesse(o);
    const dx = q.x > lw.proj.breite - 9 ? -4.7 : 3.2;
    g.append(el("path", { d: `M${q.x} ${q.y}h${dx}`, stroke: "#fff5bc", "stroke-width": .22 }),
      ...zielFahne(q.x + dx, q.y, r));
    k.anker = { x: q.x + dx, y: q.y };
    // Hindernis ist nur das Tuch (zielFahne: 0 bis 1,7 r breit, -2,6 r bis -1,7 r hoch): mit Ring und Stange
    // verdraengte es in vollen Skizzen andere Namen, und dort liest man die Fahne noch.
    hindernis(lw, q.x + dx + 0.85 * r, q.y - 2.15 * r, 1.7 * r, 0.9 * r, g);
    lw.legende.add("ziel");
    return 2.6;
  }

  /** Freie Beschriftung an einem Ort (bleibt moeglichst genau dort). */
  function beschriftung(lw, o, q, g, k) {
    const inhalt = text(eigen(o, "text"));
    if (!inhalt) return lw.problem(k.wo, "Text fehlt");
    lw.beschriftungen.push({ text: inhalt, x: q.x, y: q.y, r: 0, fest: true, art: "name", von: g });
    return null;
  }

  /** Warnschild an einem Ort: Warndreieck und Text auf dunklem Schild (der Text steht so da, wie er im Guide steht). */
  function warnung(lw, o, q, g) {
    lw.beschriftungen.push({ text: text(eigen(o, "text")), x: q.x, y: q.y, r: 0, fest: true, art: "warnung", von: g });
    lw.legende.add("gefahr");
    return null;
  }

  /** Bausteine: Art -> [Ebene, Zeichenfunktion, Feld fuer den Ort, Standardort]. Die Funktion gibt den Abstand fuer `text` zurueck. */
  const BAUSTEINE = {
    boss: ["figuren", boss, "ort"],
    add: ["figuren", add, "ort"],
    verbuendet: ["figuren", verbuendet, "ort"],
    du: ["du", du, "ort"],
    spieler: ["figuren", spieler, "ort"],
    gruppe: ["figuren", gruppe, "ort"],
    objekt: ["objekte", objekt, "ort"],
    // Squad-Marker liegen am Boden unter Gefahrflaechen und Zielen (ein Marker verdeckte eine Bombe).
    marker: ["zonen", marker, "ort"],
    eingang: ["objekte", eingang, "ort"],
    merkpunkt: ["objekte", merkpunkt, "ort"],
    kreis: ["telegraphen", kreis, "ort"],
    wechsel: ["telegraphen", wechsel, "ort"],
    ring: ["telegraphen", ring, "ort"],
    kegel: ["telegraphen", kegel, "ort"],
    keile: ["telegraphen", keile, "ort"],
    strahl: ["telegraphen", strahl, "von"],
    wand: ["objekte", wand, "von"],
    bodenfeld: ["telegraphen", bodenfeld, "ort"],
    faden: ["telegraphen", faden, "von"],
    kugel: ["objekte", kugel, "ort"],
    geschosse: ["objekte", geschosse, "ort"],
    pfeil: ["pfeile", pfeil, "von"],
    bogen: ["pfeile", bogen, "um"],
    // Unter den Figuren: die Fahne markiert den Boden, Du steht davor (Abnahme E-D).
    ziel: ["objekte", ziel, "ort"],
    beschriftung: ["texte", beschriftung, "ort"],
    warnung: ["texte", warnung, "ort"],
  };

  /** Liegt der Punkt q im Bild, mit `rand` Bildeinheiten Spielraum (Reichweite einer Flaeche um ihren Ort)? */
  const imBild = (lw, q, rand = 0) => q.x >= -rand && q.y >= -rand && q.x <= lw.proj.breite + rand && q.y <= lw.proj.hoehe + rand;
  /**
   * Schneidet der Kreis um (x, y) mit Radius r das Bild? Nein, wenn das Bild ganz in ihm liegt oder er ganz neben dem
   * Bild liegt.
   */
  const kreisImBild = (lw, { x, y, r }) => {
    const [b, h] = [lw.proj.breite, lw.proj.hoehe];
    const nah = Math.hypot(Math.max(0, -x, x - b), Math.max(0, -y, y - h));
    const fern = Math.hypot(Math.max(x, b - x), Math.max(y, h - y));
    return nah < r && r < fern;
  };
  /** Ort, an dem ein Objekt steht (Feld aus BAUSTEINE); ein Bodenfeld aus Punkten steht am ersten Punkt. */
  const ankerVon = (o, art) => eigen(o, BAUSTEINE[art][2]) ?? (art === "bodenfeld" ? liste(eigen(o, "punkte"))[0] : undefined);

  /* ---------- Erklaerung je Objekt ---------- */

  // Arten, die selbst nur Text sind: ihr Text steht schon da, eine Erklaerung wiederholte ihn.
  const OHNE_ERKLAERUNG = ["beschriftung", "warnung"];
  // Legenden-Eintraege, die ein Objekt nicht erklaeren (Farbwort, Zeichenstil, Bildausschnitt, Uebersicht).
  const KEIN_ERKLAERSATZ = (s) => s.startsWith("farbe:") || ["geschaetzt", "ungefaehr", "ausschnitt", "boss", "gruppe", "wegvorschau", "breakbar", "blick"].includes(s);

  /** Fuehrt `zeichne` aus und merkt, welche Legenden-Eintraege es setzt: [Ergebnis, Eintraege]. */
  /**
   * Woher ein Legenden-Eintrag kommt (`lw.legendeTeile`): Szenenteile (`szene_id`) als Menge, ein festes Objekt als
   * null (gilt immer). Der Player zeigt einen Eintrag nur, solange eines seiner Teile im Schritt zu sehen ist.
   */
  function legendeMerken(lw, schluessel, szeneId) {
    for (const s of schluessel) {
      const bisher = lw.legendeTeile.get(s);
      if (bisher === null) continue;
      lw.legendeTeile.set(s, szeneId ? new Set([...(bisher || []), szeneId]) : null);
    }
  }

  /**
   * Farbwechsel einer benannten Flaeche (`farbfolge`): jede weitere Farbe bekommt einen Eintrag mit ihrem Wort.
   * `lw.farbtoene` merkt die Farbe je Eintrag; der Player zeigt ihn nur, wenn die Flaeche im Schritt so gefaerbt ist.
   */
  function farbstufenMerken(lw, o, wort, szeneId, start) {
    lw.farbtoene.set(`name:${wort}`, start);
    for (const stufe of o.farbfolge) {
      if (stufe.farbe === start) continue;
      const farbwort = (lw.farben.get(stufe.farbe)?.wort || stufe.farbe).toLowerCase();
      const eigenes = text(eigen(stufe, "legende")) || `${wort} (${farbwort})`;
      const s = `name:${eigenes}`;
      if (!lw.namen.has(s)) lw.namen.set(s, { bild: `farbe:${stufe.farbe}`, wort: eigenes });
      lw.legende.add(s);
      lw.farbtoene.set(s, stufe.farbe);
      legendeMerken(lw, [s], szeneId);
    }
  }

  /**
   * Name nach Funktion: eine Flaeche mit `legende` steht mit diesem Wort und ihrem Bild in der Legende; ihre Farbe
   * braucht dann keinen eigenen Eintrag. Heisst eine Arena-Form gleich, zeigt der Eintrag das Bild der Flaeche.
   */
  function namenMerken(lw, o, art, wort, legende, freiVorher) {
    const schluessel = `name:${wort}`;
    if (!lw.namen.has(schluessel) || lw.namen.get(schluessel).form) lw.namen.set(schluessel, { bild: namensBild(lw, o, art, [...legende]), wort });
    for (const f of lw.freieFarben) if (!freiVorher.has(f)) lw.freieFarben.delete(f);
    for (const s of [...legende]) if (s.startsWith("farbe:") || ["boden:warnung", "boden:pfuetze"].includes(s)) legende.delete(s);
    legende.add(schluessel);
  }

  /**
   * Legendenbild eines Namens: Bodenart, sonst das Material, ein Faden in seiner Farbe, sonst die Farbe der Flaeche
   * oder ihr Zeichen. Farbe und Material tragen die Gestalt mit (`:kreis`, `:kegel` ...), nicht immer ein Quadrat.
   */
  function namensBild(lw, o, art, eigene) {
    if (o.effekt === "sog") return "sog";
    if (o.effekt === "portal") return `portal:${lw.farbeVon.get(o) || lw.farbe(eigen(o, "farbe"), "orange")}`;
    const boden = eigene.find((s) => s.startsWith("boden:"));
    if (boden) return o.farbe ? boden + ":" + o.farbe : boden;
    const material = ArenaGrund.materialVon(o);
    const gestalt = gestaltVon(o, art);
    if (material) return `material:${material}:${o.farbe || ""}:${gestalt}`;
    if (art === "faden") return `faden:${lw.farbe(eigen(o, "farbe"), "lila")}:${o.bahn || ""}`;
    // Ohne Muster-Eintrag die Farbe, in der die Flaeche wirklich steht (`farbeVon`): ein Bodenfeld ohne Farbe ist grau,
    // die Legende zeigte es orange schraffiert.
    const zeichen = eigene.find((s) => s.startsWith("farbe:")) || eigene.find((s) => LEGENDE.includes(s)) ||
      `farbe:${lw.farbeVon.get(o) || lw.farbe(eigen(o, "farbe"), "orange")}`;
    // Nur der Rand gezeichnet (`fuellung: umriss`): die Legende zeigt auch nur den Rand (Agony).
    const umriss = eigen(o, "fuellung") === "umriss" ? ":umriss" : "";
    return zeichen.startsWith("farbe:") ? `${zeichen}:${gestalt}${umriss}` : zeichen;
  }

  /**
   * Zeichnet ein Stueck der Karte (eine Form) und schreibt seine Legenden-Schluessel an jedes neue Element
   * (`data-karte`, getrennt mit "|"). Der Player zeigt sie in der Zeile "Karte: ..." nur, wenn eines davon im Bild
   * liegt.
   */
  function kartenteil(lw, zeichne) {
    const ebenen = Object.values(lw.ebene);
    const vorher = new Set(ebenen.flatMap((g) => [...g.children]));
    const [, eigene] = mitLegende(lw, zeichne);
    const schluessel = [...eigene].map((s) => (s === "geschaetzt" ? "ungefaehr" : s)).filter((s) => !s.startsWith("zustand:"));
    for (const e of ebenen.flatMap((g) => [...g.children]).filter((x) => !vorher.has(x))) {
      const innen = new Set([...e.querySelectorAll("[data-karte]")].flatMap((x) => x.dataset.karte.split("|")));
      const rest = schluessel.filter((s) => !innen.has(s));
      if (rest.length) e.dataset.karte = rest.join("|");
    }
  }

  function mitLegende(lw, zeichne, umbenennen = {}) {
    const gesamt = lw.legende;
    const eigene = new Set();
    const name = (s) => (Object.hasOwn(umbenennen, s) ? umbenennen[s] : s);
    lw.legende = { add: (s) => { eigene.add(name(s)); gesamt.add(name(s)); }, has: (s) => gesamt.has(name(s)) };
    try {
      return [zeichne(), eigene];
    } finally {
      lw.legende = gesamt;
    }
  }

  /**
   * Begriff zu einer Beschriftung: der laengste Begriff, mit dem sie als ganzes Wort beginnt ("Flak: meiden" -> Flak,
   * "Kanonen-Kreis" nicht -> Kanone). Gross/klein egal.
   */
  function begriffAm(lw, titel) {
    const klein = titel.toLowerCase();
    let treffer = null;
    for (const [wort, erklaerung] of lw.begriffe) {
      const w = wort.toLowerCase();
      const danach = klein.charAt(w.length);
      if (klein.startsWith(w) && !/[\p{L}\p{N}]/u.test(danach) && (!treffer || w.length > treffer.wort.length)) treffer = { wort: w, erklaerung };
    }
    return treffer?.erklaerung || "";
  }

  /**
   * Satz der Erklaerung aus genau einer Quelle, in fester Folge: Begriff, Mechanik-Text ueber `mechanik`,
   * Legenden-Eintrag der Art. Ergebnis {satz, quelle}; ohne Quelle beides leer (dann zeigt die Erklaerung nur den
   * Namen).
   */
  function erklaerSatz(lw, o, titel, legende) {
    const verweis = text(eigen(o, "begriff"));
    const begriff = verweis ? lw.begriffe.get(verweis) || "" : begriffAm(lw, titel);
    if (begriff) return { satz: begriff, quelle: "begriff" };
    // Der Boss ohne eigenen Namen ist die Figur der Boss-Mechanik (Form boss), auch ohne Verweis.
    const verweisM = text(eigen(o, "mechanik")) || (eigen(o, "art") === "boss" && !text(eigen(o, "text")) ? lw.bossMechanik : "");
    const mechanik = text(lw.mechanikTexte.get(verweisM));
    if (mechanik) return { satz: mechanik, quelle: "mechanik" };
    const reihe = [...WICHTIG, ...LEGENDE].filter((s) => legende.has(s) && !KEIN_ERKLAERSATZ(s));
    return reihe.length ? { satz: legendenText(lw, reihe[0]), quelle: "legende" } : { satz: "", quelle: "" };
  }

  /** Erklaerung (kern `App.erklaeren`) an die Gruppe eines beschrifteten Objekts: Titel = Beschriftung. */
  function erklaeren(lw, art, o, g, k, legende) {
    if (OHNE_ERKLAERUNG.includes(art)) return;
    const titel = art === "du" ? text(eigen(o, "text")) || t("du") : k.name;
    if (!titel) return;
    const { satz, quelle } = erklaerSatz(lw, o, titel, legende);
    App.erklaeren(g, titel, satz);
    g.setAttribute("data-erklaer-quelle", quelle);
  }

  /**
   * Ein Objekt der Szene zeichnen; Fehler werden als Problem gemeldet, nie geworfen. `fest`: festes Arena-Objekt, das
   * ausserhalb eines Ausschnitts still entfaellt.
   */
  function objektZeichnen(lw, o, wo, bossname, fest) {
    const art = typeof eigen(o, "art") === "string" && Object.hasOwn(BAUSTEINE, o.art) ? o.art : null;
    if (!art) return lw.problem(wo, "unbekannte Art");
    const [boden, zeichne, feld] = BAUSTEINE[art];
    // Kopfzeichen ueber allen Figuren, sonst verdeckt "Du" neben dem Boss das Auge ueber seinem Kopf. Marker des
    // Lead-Plans (zusatz) bleiben oben, man klickt und zieht sie; die der Guides liegen am Boden.
    const ebene = art === "objekt" && amKopf(o) ? "koepfe" : art === "marker" && fest === "zusatz" ? "objekte" : boden;
    const q = lw.proj.ort(ankerVon(o, art));
    if (!q) return lw.problem(wo, `Ort (${feld}) fehlt oder unbekannt`);
    // Eine Flaeche (Kegel, Ring, Strahl) zaehlt, solange sie ins Bild reicht, auch wenn ihr Ort draussen liegt, sonst
    // fehlte z. B. der Armschlag-Kegel am Boss, wenn der Ausschnitt den Boss nicht zeigt.
    const reichweite = lw.proj.laenge(Math.max(Number(eigen(o, "r")) || 0, Number(eigen(o, "laenge")) || 0));
    // Ein Boss der Szene darf draussen stehen: der Player zeigt ihn dann als Pfeil am Rand mit Namen.
    if (!imBild(lw, q, reichweite) && !(art === "boss" && text(eigen(o, "szene_id")))) {
      if (fest === "zusatz" || (lw.proj.zuschnitt && fest)) return;
      return lw.problem(wo, "liegt ausserhalb der Skizze");
    }
    // Das Eingangszeichen zeigt nach draussen: an der Kante eines Ausschnitts ragte es halb hinaus, die Mitte seiner
    // Gruppe lag ausserhalb, und die Erklaerung schloss sofort wieder. Fest entfaellt es dann.
    if (art === "eingang" && lw.proj.zuschnitt && fest) {
      const [x, y] = eingangLage(lw, o, q).ende;
      if (!imBild(lw, { x, y })) return;
    }
    const szeneId = text(eigen(o, "szene_id"));
    const g = el("g", { class: `teil teil-${art}`, "data-art": art, "data-objekt": wo, "data-szene": szeneId || null });
    if (fest === "zusatz") g.classList.add("teil-plan");
    // In einer Szene bewegt der Player die Teile; die CSS-Bewegung der Skizze liefe sonst gegen ihn.
    if (eigen(o, "rang") === "neben" || szeneId) g.classList.add("ohne-animation");
    lw.ebene[ebene].append(g);
    const k = { wo, bossname, name: text(eigen(o, "text")), anker: null };
    const ersteBeschriftung = lw.beschriftungen.length;
    const erstesHindernis = lw.hindernisse.length;
    let weg = null;
    const freiVorher = new Set(lw.freieFarben);
    if (o.farbfolge?.length && o.farbfolge[0].t <= 0) o = { ...o, farbe: o.farbfolge[0].farbe };
    // Boss, Gruppe, Spieler, Verbuendete und Pfeile mit eigenem Wort (`legende`): ihr Eintrag zeigt das feste Bild
    // mit diesem Wort statt des festen Worts.
    const festerEintrag = !FIGUR_WORT.includes(art) ? null : art === "pfeil" ? bewegungVon(o).legende : art;
    const figurWort = festerEintrag ? text(eigen(o, "legende")) : "";
    if (figurWort && !lw.namen.has(`name:${figurWort}`)) lw.namen.set(`name:${figurWort}`, { bild: festerEintrag, wort: figurWort });
    const [abstand, legende] = mitLegende(lw, () => {
      const r = zeichne(lw, o, q, g, k);
      if (o.effekt === "stacheln") {
        const b = lw.proj.laenge(o.rechteck?.[0] || 1) / 5;
        let d = "";
        for (let y = -1; y <= 1; y++) for (let x = -1; x <= 1; x++) {
          d += `M${q.x + (x - .3) * b} ${q.y + (y + .4) * b}l${b * .3} ${-b}l${b * .3} ${b}Z`;
        }
        g.append(el("path", { d, class: "spitzen", fill: "#ffe59d", stroke: "#260d16", "stroke-width": .19 }));
      }
      if (o.effekt === "stabilitaet") g.append(el("g", { transform: `translate(${q.x} ${q.y})` }, ...SYMBOL_ZEICHNUNGEN.aegis("symbol-farbe f-gelb", 0)));
      if (o.effekt === "blase") g.classList.add("vorne");
      if (o.effekt === "licht") {
        const licht = el("g", { "pointer-events": "none", "data-szene": szeneId });
        for (const r of [7, 5, 3]) licht.append(el("circle", { cx: q.x, cy: q.y, r, fill: "#fff49632" }));
        licht.append(el("path", { d: kreisPfad(q.x, q.y, 4), fill: "none", stroke: "#fffbd5", "stroke-width": .42, "stroke-dasharray": ".65 1.45" }));
        lw.ebene.gefahr.append(licht);
      }
      if (o.zeitfenster) g.dataset.fenster = JSON.stringify(o.zeitfenster);
      if (o.koerper_r && szeneId) {
        const radius = lw.proj.laenge(o.koerper_r);
        lw.ebene.zonen.append(el("g", { "data-szene": szeneId, "pointer-events": "none" },
          el("circle", { cx: q.x, cy: q.y, r: radius, stroke: "#ffc77b", "stroke-width": .42, fill: "#66251070" }),
          el("circle", { cx: q.x, cy: q.y, r: radius * .93, stroke: "#ffe3aa", "stroke-width": .65, "stroke-dasharray": ".22 1", fill: "none" })));
      }
      if (!g.childNodes.length) return r;
      if (szeneId && o.breakbar && ["du", "spieler"].includes(art)) breakbar(lw, q.x, q.y - 2.5, 6, g);
      blickZeichnen(lw, o, q, g, r, art);
      if (["bodenfeld", "ring"].includes(art)) groesseAendern(lw, o, q, g, r);
      if (eigen(o, "herkunft") === "ungefaehr") {
        const a = k.anker || q;
        const ende = zahl(eigen(o, "r_ende"), 1);
        const feld = ende ? g : g.querySelector(".radius-waechst, .radius-schrumpft") || g;
        const rand = Math.max(r ?? 3.3, ende ? lw.proj.laenge(ende) : 0);
        feld.append(ortSaum(a.x, a.y, rand + 0.9));
        lw.legende.add("ungefaehr");
      }
      // Farbwechsel vorbereiten: je Farbe eine Kopie, im Film ist nur die des Farbtons da (`display`, nicht
      // Deckkraft: CSS-Regeln wie `.farb-muster { opacity }` schlagen das Attribut, alle Muster lagen sonst
      // uebereinander).
      const start = o.farbfolge?.length && lw.farbeVon.get(o);
      if (start) {
        g.dataset.startfarbe = start;
        const farben = [...new Set([start, ...o.farbfolge.map((a) => a.farbe)])];
        for (const e of g.querySelectorAll(`.f-${start}, .farb-muster`)) {
          for (const f of farben) {
            const bild = f === start ? e : e.cloneNode(true);
            if (bild !== e) {
              bild.classList.replace(`f-${start}`, `f-${f}`);
              if (bild.classList.contains("farb-muster")) bild.setAttribute("fill", lw.farbMuster(f) || "none");
              e.before(bild);
            }
            bild.dataset.farbton = f;
            if (bild !== e) bild.setAttribute("display", "none");
          }
        }
      }
      if (["kugel", "add", "boss", "pfeil"].includes(art)) weg = wandern(lw, o, q, g);
      if (szeneId && !g.querySelector("[data-szene-innen]")) g.append(el("g", { "data-szene-innen": "" }, ...g.childNodes));
      return r;
    }, figurWort ? { [festerEintrag]: `name:${figurWort}` } : {});
    if (!g.childNodes.length) g.remove();
    else erklaeren(lw, art, o, g, k, legende);
    // Objekt und Gegner stehen mit ihrem Symbol in der Legende, Ziel hat einen festen Eintrag.
    const wort = ["objekt", "add", "ziel", ...FIGUR_WORT].includes(art) ? "" : text(eigen(o, "legende"));
    if (wort && g.childNodes.length) namenMerken(lw, o, art, wort, legende, freiVorher);
    legendeMerken(lw, legende, szeneId);
    if (wort && szeneId && g.dataset.startfarbe) farbstufenMerken(lw, o, wort, szeneId, g.dataset.startfarbe);
    // Ein festes Objekt der Arena (Tor, Eingang, Merkpunkt) ist ein Zeichen der Karte wie eine Form (`kartenteil`).
    if (fest === true && !szeneId && g.childNodes.length && legende.size) g.dataset.karte = [...legende].join("|");
    if (o.stoss) {
      lw.legende.add("pfeil:stoss");
      legendeMerken(lw, ["pfeil:stoss"], szeneId);
    }
    for (const a of o.anzeige || []) {
      // Ohne eigenes Wort ein Standardwort je Art; das Schema verlangt `legende`, die Engine bleibt robust.
      const wort = text(eigen(a, "legende")) || t(["zeit", "laden", "stapel"].includes(a.art) ? `legende_kurz.anzeige_${a.art}` : "legende_kurz.anzeige");
      const id = `anzeige:${wort}`;
      lw.namen.set(id, { wort, bild: `anzeige:${a.art}` });
      lw.legende.add(id);
      legendeMerken(lw, [id], szeneId);
    }
    if (k.name && abstand !== null && abstand !== undefined) {
      const a = k.anker || q;
      lw.beschriftungen.push({ text: k.name, x: a.x, y: a.y, r: abstand, art: "name", figur: art, von: g, seite: auswahl(eigen(o, "seite"), SEITEN) });
    }
    // Der Name laeuft mit dem wandernden Objekt mit, sonst bliebe er an dessen Startpunkt stehen.
    for (const b of lw.beschriftungen.slice(ersteBeschriftung)) Object.assign(b, { einschub: q.einschub, weg, plan: fest === "zusatz" });
    if (fest === "zusatz") for (const h of lw.hindernisse.slice(erstesHindernis)) h.plan = true;
  }

  /* ------------------------------------------------------------ Beschriftung ohne Ueberlappung */

  // Breite in der echten Schrift messen (Canvas, ohne das SVG anzuhaengen); eine feste Schaetzung je Zeichen war
  // ein Drittel zu breit und schob Namen unnoetig weg.
  let messer = null;
  /** Breite eines Texts in Bild-Einheiten bei Schriftgroesse fs (halbfett, etwas Luft). */
  function textBreite(inhalt, fs) {
    if (!messer) {
      messer = document.createElement("canvas").getContext("2d");
      const familie = getComputedStyle(document.documentElement).getPropertyValue("--schrift").trim() || "sans-serif";
      messer.font = `600 100px ${familie}`;
    }
    return ((messer.measureText(inhalt).width / 100) * fs + fs * 0.1) * 1.04;
  }
  const MIT_SCHILD = ["gefahr", "warnung", "sicher"];

  /** Text und Masse einer Beschriftung je Art. */
  function auspraegung(lw, b) {
    const fs = lw.fs;
    if (MIT_SCHILD.includes(b.art)) {
      const inhalt = b.art === "warnung" || (b.text && lw.fs >= 4) ? b.text : b.text ? t(b.art, { name: b.text }) : t(`${b.art}_allein`);
      return { inhalt, breite: textBreite(inhalt, fs) + fs * 2, hoehe: fs * 1.6 };
    }
    if (b.art === "du" || b.art === "anzahl") return { inhalt: b.text, breite: textBreite(b.text, fs) + fs * 1.2, hoehe: fs * 1.45 };
    return { inhalt: b.text, breite: textBreite(b.text, fs) + fs * .86, hoehe: fs * 1.49 };
  }

  /**
   * Kandidaten fuer die Mitte der Beschriftung, bevorzugte Seite zuerst, Ring um Ring weiter weg (16 Richtungen mit
   * gleichem Spalt zum Objekt). Eine feste Beschriftung weicht nur wenig aus, erst um ihren Ort, dann auf `orte`.
   */
  function kandidaten(lw, b, breite, hoehe) {
    if (b.fest) {
      const schritte = [[0, 0], [0, hoehe], [0, -hoehe], [breite / 3, 0], [-breite / 3, 0], [0, 2 * hoehe], [0, -2 * hoehe], [breite / 2, hoehe], [-breite / 2, hoehe], [breite / 2, -hoehe], [-breite / 2, -hoehe]];
      const orte = [[b.x, b.y], ...(b.orte || [])].flatMap(([x, y]) => schritte.map(([dx, dy]) => [x + dx, y + dy]));
      const rand = (wert, mass, ende) => Math.min(ende - mass / 2 - .35, Math.max(mass / 2 + .35, wert));
      // Zwischen den groben Lagen suchen, auch buendig am Bildrand.
      for (let i = 1; i <= (b.art === "name" ? 22 : 8); i++) for (let j = 0; j < 24; j++) {
        const [x, y] = polar(b.x, b.y, hoehe * i / 3, 15 * j);
        orte.push([rand(x, breite, lw.proj.breite), rand(y, hoehe, lw.proj.hoehe)]);
      }
      if (lw.fs >= 4) {
        for (let i = 1; i < lw.proj.hoehe * 2; i++) for (const vor of [-1, 1]) {
          const y = rand(b.y + vor * i / 2, hoehe, lw.proj.hoehe);
          for (const x of [b.x, lw.proj.breite / 2, 0, lw.proj.breite]) orte.push([rand(x, breite, lw.proj.breite), y]);
        }
      }
      return orte;
    }
    const luft = lw.fs * 0.25;
    const reihe = b.seite ? [b.seite, ...SEITEN.filter((s) => s !== b.seite)] : SEITEN;
    const liste_ = [];
    // Mitte in Richtung (c, n), so weit draussen, dass die naechste Stelle des Kastens `spalt` vom Anker entfernt ist.
    const lage = (c, n, spalt) => {
      let [innen, aussen] = [0, spalt + breite + hoehe];
      for (let i = 0; i < 24; i++) {
        const t = (innen + aussen) / 2;
        const luecke = Math.hypot(Math.max(0, Math.abs(c * t) - breite / 2), Math.max(0, Math.abs(n * t) - hoehe / 2));
        [innen, aussen] = luecke < spalt ? [t, aussen] : [innen, t];
      }
      return [c * aussen, n * aussen];
    };
    const seiten = { unten: [0, 1], oben: [0, -1], rechts: [1, 0], links: [-1, 0] };
    const schraeg = [45, 135, 225, 315, 22.5, 67.5, 112.5, 157.5, 202.5, 247.5, 292.5, 337.5].map((w) => [Math.cos((w * Math.PI) / 180), Math.sin((w * Math.PI) / 180)]);
    for (const faktor of [1, 1.2, 1.4, 1.6, 1.8, 2, 2.3, 2.6, 2.9, 3.2, 3.6, 4, 4.6]) {
      const spalt = b.r * faktor + (faktor - 1) * lw.fs + luft;
      liste_.push(...[...reihe.map((s) => seiten[s]), ...schraeg].map(([c, n]) => lage(c, n, spalt)));
    }
    return liste_.map(([dx, dy]) => [b.x + dx, b.y + dy]);
  }

  /** Eine Beschriftung zeichnen (Mitte x, y); gibt ihre Gruppe zurueck. */
  function beschriftungZeichnen(lw, b, form, x, y) {
    const fs = lw.fs;
    const g = el("g", { class: `beschriftung beschriftung-${b.art}${b.plan ? " beschriftung-plan" : ""}`, "data-art": "beschriftung", "font-size": fs });
    const schrift = (inhalt, tx, klasse, anker = "middle") => {
      const e = el("text", { x: tx, y, "font-size": fs, "text-anchor": anker, class: klasse });
      e.textContent = inhalt;
      return e;
    };
    if (MIT_SCHILD.includes(b.art)) {
      const x0 = x - form.breite / 2;
      const ix = x0 + fs * 0.85;
      g.append(el("rect", { x: x0, y: y - form.hoehe / 2, width: form.breite, height: form.hoehe, rx: fs * 0.45, class: "schild" }));
      if (b.art === "sicher") {
        g.append(el("path", { d: `M${p([ix - fs * 0.45, y])}L${p([ix - fs * 0.1, y + fs * 0.35])}L${p([ix + fs * 0.5, y - fs * 0.4])}`, class: "haken" }));
      } else {
        g.append(
          el("path", { d: `M${p([ix, y - fs * 0.6])}L${p([ix + fs * 0.62, y + fs * 0.45])}H${rund(ix - fs * 0.62)}Z`, class: "warn-dreieck" }),
          el("path", { d: `M${p([ix, y - fs * 0.25])}V${rund(y + fs * 0.1)}M${p([ix, y + fs * 0.26])}v.01`, class: "warn-zeichen" }),
        );
      }
      g.append(schrift(form.inhalt, ix + fs * 0.85, "schild-text", "start"));
    } else if (b.art === "du" || b.art === "anzahl") {
      g.append(el("rect", { x: x - form.breite / 2, y: y - form.hoehe / 2, width: form.breite, height: form.hoehe, rx: b.art === "du" ? fs * .38 : form.hoehe / 2, class: `${b.art}-pille` }), schrift(form.inhalt, x, `${b.art}-text`));
    } else {
      if (b.figur) g.dataset.figur = b.figur;
      g.append(el("rect", { x: x - form.breite / 2, y: y - form.hoehe / 2, width: form.breite, height: form.hoehe,
        rx: fs * .38, class: "namensschild" }), schrift(form.inhalt, x, "arena-text"));
    }
    // Die Maus ueber dem Namen zeigt dieselbe Erklaerung wie das Objekt; per Tab erreichbar bleibt nur das Objekt.
    if (b.von?.hasAttribute?.("data-erklaert")) {
      App.erklaeren(g, b.von.getAttribute("data-erklaerung-titel"), b.von.getAttribute("data-erklaerung-satz"));
      for (const name of ["tabindex", "role", "aria-label", "aria-expanded"]) g.removeAttribute(name);
    }
    lw.ebene.texte.append(g);
    return g;
  }

  /** Naechster Punkt des Kastens k zum Anker der Beschriftung b und sein Abstand zum Anker. */
  function naechster(b, k) {
    const nx = Math.max(k.x0, Math.min(b.x, k.x1));
    const ny = Math.max(k.y0, Math.min(b.y, k.y1));
    return { nx, ny, abstand: Math.hypot(nx - b.x, ny - b.y) };
  }

  /** Duenne Linie von der Figur zur Beschriftung, wenn diese weiter ausweichen musste (Zuordnung bleibt klar). */
  function leitlinie(lw, b, k) {
    const { nx, ny, abstand } = naechster(b, k);
    if (b.fest || abstand < b.r + lw.fs * 0.9) return null;
    const [ax, ay] = [b.x + ((nx - b.x) / abstand) * b.r, b.y + ((ny - b.y) / abstand) * b.r];
    return lw.ebene.texte.appendChild(el("path", { d: `M${p([ax, ay])}L${p([nx, ny])}`, class: "leitlinie" }));
  }

  /** Zwischen dicht stehenden Symbolen auch schmale freie Streifen finden. */
  function zwischenraum(lw, b, form, sperren) {
    const [w, h] = [form.breite / 2, form.hoehe / 2];
    let platz, abstand = Infinity;
    const min = b.r + lw.fs * .24;
    const kandidaten = [b.y, b.y + min + h, b.y - min - h];
    for (const k of sperren) kandidaten.push(k.y0 - h - .02, k.y1 + h + .02);
    for (const y of kandidaten) {
      if (y < h + .3 || y > lw.proj.hoehe - h - .3 || Math.abs(y - b.y) > h + abstand) continue;
      const dy = Math.max(0, Math.abs(y - b.y) - h);
      const innen = Math.sqrt(Math.max(0, min * min - dy * dy));
      const frei = sperren.filter((k) => y - h < k.y1 && y + h > k.y0).sort((a, b) => a.x0 - b.x0);
      let links = .31;
      for (const k of [...frei, { x0: lw.proj.breite - .31 }]) {
        const rechts = k.x0 - .01;
        if (rechts - links >= 2 * w) {
          for (const richtung of [1, -1]) {
            const ziel = b.x + richtung * (innen ? w + innen : 0);
            const x = Math.max(links + w, Math.min(ziel, rechts - w));
            const dist = Math.hypot(Math.max(0, Math.abs(x - b.x) - w), dy);
            if (dist >= min - .001 && dist < abstand) {
              abstand = dist;
              platz = { x, y, k: kasten(x, y, 2 * w, 2 * h), ueberlappung: 0 };
            }
          }
        }
        links = Math.max(links, k.x1 + .01);
      }
    }
    return platz;
  }

  /** Kleine Nummern duerfen die Seite wechseln, wenn alle danach weiterhin frei sind. */
  function platzSchaffen(lw, schild, belegt) {
    const umzug = lw.hindernisse.filter((h) => h.lagen && flaecheVon(schild, h));
    const frei = [...belegt, schild];
    for (const h of umzug) {
      const k = h.lagen.find((k) => frei.every((b) => !flaecheVon(k, b)) &&
        lw.hindernisse.every((b) => b === h || b.weich || b.plan || !flaecheVon(k, b)));
      if (!k) return false;
      frei.push(k);
    }
    umzug.forEach((h, i) => {
      const k = frei[belegt.length + 1 + i];
      h.von.setAttribute("transform", `translate(${k.x0 - h.ursprung.x0} ${k.y0 - h.ursprung.y0})`);
      h.von.setAttribute("data-kasten", [k.x0, k.y0, k.x1, k.y1].map(rund).join(" "));
      Object.assign(h, k, { von: h.von });
    });
    return true;
  }

  /**
   * Alle Beschriftungen setzen: feste zuerst, dann "Du", dann Namen. `data-abstand` traegt die Luecke zum Objekt
   * (Schriftgroessen); findet ein Nebenname keinen Platz, faellt er weg (`verzichtbar`).
   */
  function beschriftungenSetzen(lw) {
    // Titel einer Form steht in ihrer Mitte; nimmt er mehr als ihre halbe Breite ein (kleiner Kreis), deckte er sie zu:
    // dann steht er daneben wie der Name eines Objekts.
    for (const b of lw.beschriftungen) {
      if (b.fest && b.flaeche_r !== undefined && textBreite(b.text, lw.fs) > b.flaeche_r) Object.assign(b, { fest: false, r: b.flaeche_r });
    }
    // Marker eines Lead-Plans (`zusatz`) verschieben keine Beschriftung des Guides: der bleibt wie geprueft, die Namen
    // der Marker kommen zuletzt und suchen sich den Platz, der uebrig ist.
    const rang = (b) => (b.plan ? 5 : b.fest ? (b.art === "warnung" ? -1 : MIT_SCHILD.includes(b.art) ? 0 : 1) : b.art === "du" ? 2 : b.zuletzt ? 4 : 3);
    const reihe = [...lw.beschriftungen].sort((a, b) => rang(a) - rang(b));
    const gesetzt = [];
    const rahmen = { x0: 0.3, y0: 0.3, x1: lw.proj.breite - 0.3, y1: lw.proj.hoehe - 0.3 };
    // Bei Platzmangel ist ein Name ueber einem anderen schlechter als keiner. Du, der Boss und feste Texte bleiben;
    // in einer Szene legt der Player die Namen je Schritt neu.
    const verzichtbar = (b) => b.art === "name" && !b.fest && b.figur !== "boss" && !b.von?.getAttribute?.("data-szene");
    // Der Name eines Bosses der Szene entsteht auch, wenn der Boss draussen beginnt: der Player legt ihn je Schritt
    // neu und blendet ihn aus, solange der Boss draussen steht.
    const szeneBoss = (b) => b.figur === "boss" && Boolean(b.von?.getAttribute?.("data-szene"));
    for (const b of reihe) {
      if (lw.proj.zuschnitt && !imBild(lw, b) && !szeneBoss(b)) continue;
      // "Endgröße" benennt den Endring; liegt er ganz ausserhalb (die Welle waechst ueber das Bild hinaus), gibt es
      // nichts zu benennen.
      if (b.ringtitel && !kreisImBild(lw, b)) continue;
      const form = auspraegung(lw, b);
      if (!form.inhalt) continue;
      const bahnen = b.fest || b.ringtitel || b.formZeit !== undefined ? lw.bahnen : [];
      let beste = null;
      for (const [x, y] of kandidaten(lw, b, form.breite, form.hoehe)) {
        const k = kasten(x, y, form.breite, form.hoehe);
        if (k.x0 < rahmen.x0 || k.y0 < rahmen.y0 || k.x1 > rahmen.x1 || k.y1 > rahmen.y1) continue;
        // Beschriftungen duerfen sich nie ueberlappen (doppelt gewichtet), Figuren anderer Objekte moeglichst nicht;
        // eine Anzahl-Pille meidet zusaetzlich fremde Kreisflaechen (weich).
        const hindernisse = lw.hindernisse.filter((h) => (h.nurEigen ? h.von === b.von : h.von !== b.von) && !(h.einschub && h.einschub === b.einschub)
          && (b.plan || !h.plan));
        const hart = hindernisse.filter((h) => !h.weich);
        const ueberlappung = gesetzt.reduce((s, h) => s + 2 * flaecheVon(k, h), 0) + hart.reduce((s, h) => s + flaecheVon(k, h), 0);
        const sanft = b.art === "anzahl" ? hindernisse.filter((h) => h.weich) : bahnen;
        const weich = sanft.reduce((s, h) => s + flaecheVon(k, h), 0);
        const besser = !beste || ueberlappung < beste.ueberlappung - 1e-9 || (ueberlappung < beste.ueberlappung + 1e-9 && weich < beste.weich - 1e-9);
        if (besser) beste = { x, y, k, ueberlappung, weich };
        if (ueberlappung === 0 && weich === 0) break;
      }
      if (lw.dicht && !b.fest && !b.plan && (!beste || naechster(b, beste.k).abstand > b.r + lw.fs)) {
        const sperren = lw.hindernisse.filter((h) => !h.weich && !h.plan && h.von !== b.von);
        let nah = zwischenraum(lw, b, form, [...sperren, ...gesetzt]);
        if (!nah || naechster(b, nah.k).abstand > b.r + 3 * lw.fs) {
          const fest = [...sperren.filter((k) => !k.lagen), ...gesetzt];
          for (let i = 0; i < 6; i++) {
            const hier = zwischenraum(lw, b, form, fest);
            if (!hier || (nah && naechster(b, hier.k).abstand >= naechster(b, nah.k).abstand)) break;
            if (platzSchaffen(lw, hier.k, gesetzt)) {
              nah = hier;
              break;
            }
            const imWeg = sperren.find((h) => h.lagen && flaecheVon(hier.k, h));
            if (!imWeg) break;
            fest.push(imWeg);
          }
        }
        if (nah && (!beste || beste.ueberlappung || naechster(b, nah.k).abstand < naechster(b, beste.k).abstand)) beste = nah;
      }
      if (b.kreis && (!beste || beste.ueberlappung > 0)) {
        reihe.push({ ...b, fest: false, y: b.kreis.y, r: b.kreis.r, zuletzt: true, kreis: null });
        continue;
      }
      if ((!beste || beste.ueberlappung > 0) && verzichtbar(b)) continue;
      if (!beste && szeneBoss(b)) beste = { x: b.x, y: b.y, k: kasten(b.x, b.y, form.breite, form.hoehe), ueberlappung: 0 };
      if (!beste) {
        lw.problem("beschriftung", `passt nicht in die Skizze: ${form.inhalt}`);
        continue;
      }
      if (beste.ueberlappung > 0) lw.problem("beschriftung", `ueberdeckt etwas: ${form.inhalt}`);
      gesetzt.push(beste.k);
      const linie = leitlinie(lw, b, beste.k);
      const g = beschriftungZeichnen(lw, b, form, beste.x, beste.y);
      if (b.weg) for (const e of [g, linie].filter(Boolean)) aufDenWeg(e, b.weg);
      for (const e of [g, linie].filter(Boolean)) {
        if (b.von?.dataset?.fenster) e.dataset.fenster = b.von.dataset.fenster;
        if (b.formZeit !== undefined) e.dataset.formTitel = b.formZeit;
      }
      const szeneId = b.von?.getAttribute?.("data-szene");
      if (szeneId) for (const e of [g, linie].filter(Boolean)) e.setAttribute("data-szene", szeneId);
      if (!b.fest) g.setAttribute("data-abstand", rund(Math.max(0, naechster(b, beste.k).abstand - b.r) / lw.fs));
    }
  }

  /* ------------------------------------------------------------ Nordpfeil und Legende */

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
      el("circle", { cx: x, cy: y, r: groesse * .85, fill: "none", stroke: "#d4b989", "stroke-width": .06 }),
    );
    for (const a of [0, 90, 180, 270]) {
      const spitze = polar(x, y, groesse * 1.1, w + a);
      const links = polar(x, y, groesse * .16, w + a - 90);
      const rechts = polar(x, y, groesse * .16, w + a + 90);
      g.append(el("path", { d: vieleckPfad([links, spitze, rechts, [x, y]]), fill: a ? "#8f7358" : "#ffda88", stroke: "#ffdeaa", "stroke-width": .1 }));
    }
    g.append(el("circle", { cx: x, cy: y, r: groesse * .14, fill: "#101522", stroke: "#ffda88", "stroke-width": .16 }));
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
     svg.append(el("circle", { cx: 5, cy: 5, r: 4, fill: "#943518", stroke: "#fff6ac", "stroke-width": .65, "stroke-dasharray": ".85 .35" }),
       el("path", { d: "M5 5Q6 3 7 5C8 8 2 9 2.5 4Q3 2 5 2", fill: "none", stroke: "#fff", "stroke-width": .65 }));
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
        svg.append(el("path", { d, fill: "none", stroke: "#fff", "stroke-width": 1 }));
      }
    } else if (schluessel.startsWith("zustand:")) {
      // Wie das Zustandsbild auf der Karte (ArenaGrund.formZustaende): Stoff oder Farbe, Warnung gestrichelt.
      const [, art, farbe] = schluessel.split(":");
      const stoff = { lava: "lava", sinkt: "wasser", weg: "abgrund" }[art];
      svg.append(el("path", { d: flaecheD, class: stoff ? null : `form-farbe f-${farbe}`, fill: stoff ? ArenaGrund.materialMuster(ziel, stoff) : null,
        stroke: stoff ? "#030714" : "#fff3c2", "stroke-width": .6, "stroke-dasharray": art === "warnung" ? "1.2 .5" : null }));
    } else if (schluessel.startsWith("material:")) {
      const [, material, farbton, gestalt] = schluessel.split(":");
      const form = legendenForm(gestalt) || { d: material === "feuer" ? "M.5 7L7 .5 9.5 3 3 9.5Z" : material === "magie" ? kreisPfad(5, 5, 4) : flaecheD };
      const d = form.d;
      if (farbton) svg.append(el("path", { d, class: `form-farbe f-${farbton}`, style: "fill-opacity:.9", "fill-rule": form.regel }));
      svg.append(el("path", { d, fill: ArenaGrund.materialMuster(ziel, material, 0, farbton), stroke: "#fff2cd", "stroke-width": .45,
        "fill-rule": form.regel, class: `material-feld stoff-${material}` }));
      if (material === "feuer" && !legendenForm(gestalt)) svg.append(el("path", { d: "M2 8L8 2", stroke: "#fffbab", "stroke-width": 1 }));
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

  /* ---------- Rang und Uebersicht ---------- */

  /**
   * Nebenobjekt: wie jedes Objekt gezeichnet, aber gedaempft (Attribut `opacity`), ohne Beschriftung, Anzahl-Pille
   * und Legenden-Eintrag ausser seinem Legendenwort und der Zeichenart Squad-Marker; die Erklaerung per Maus bleibt.
   */
  function nebenZeichnen(lw, o, wo, bossname, fest, deckkraft) {
    const vorher = new Map(Object.values(lw.ebene).map((e) => [e, e.childElementCount]));
    const [beschriftungen, legende, anzahlen] = [lw.beschriftungen.length, lw.legende, new Map(lw.anzahlen)];
    const eigene = new Set();
    lw.legende = eigene;
    try {
      objektZeichnen(lw, o, wo, bossname, fest);
    } finally {
      lw.legende = legende;
    }
    // "Squad-Marker" erklaert die Zeichenart, nicht das einzelne Objekt: ohne den Eintrag las sich ein Herz im Kreis
    // wie ein Leben, auch bei Nebenobjekten.
    for (const key of ["marker", "gefressen"]) if (eigene.has(key)) legende.add(key);
    lw.beschriftungen.length = beschriftungen;
    lw.anzahlen = anzahlen;
    for (const [ebene, n] of vorher) {
      for (const g of [...ebene.children].slice(n)) {
        // Ein Symbol mit Nummer wird angesagt ("Pilz 27") und bleibt darum voll lesbar; ruhig ist es durch seine Groesse.
        if (!g.dataset.nummer && !g.classList.contains("nummer")) g.setAttribute("opacity", deckkraft);
        g.setAttribute("data-rang", "neben");
      }
    }
  }

  // In der Uebersicht stehen Figuren, Symbole und Flaechen; Linien, Pfeile und Texte nicht.
  const IN_UEBERSICHT = ["boss", "add", "verbuendet", "du", "spieler", "gruppe", "objekt", "marker", "kreis", "ring", "kegel", "keile", "bodenfeld", "kugel", "ziel", "eingang", "merkpunkt"];
  const MIT_FLAECHE = ["kreis", "ring", "kugel", "bodenfeld"];

  /**
   * Uebersicht, wenn die Skizze einen Ausschnitt zeigt und `skizze.uebersicht_anteil` gilt: ausserhalb der Szene
   * ueber der Legende, damit sie nie etwas verdeckt. Szenenteile tragen `data-uebersicht-szene`. Ergebnis: Element
   * oder null.
   */
  function uebersichtBauen(lw, arena, szene, objekte, skizze) {
    const anteil = zahl(eigen(skizze, "uebersicht_anteil"), 0.05, 0.5);
    if (!lw.proj.zuschnitt || anteil === null) return null;
    const eintraege = [];
    for (const [o] of objekte) {
      const art = istObjekt(o) && typeof eigen(o, "art") === "string" && Object.hasOwn(BAUSTEINE, o.art) ? o.art : null;
      if (!art || !IN_UEBERSICHT.includes(art)) continue;
      const r = MIT_FLAECHE.includes(art) && eigen(o, "punkte") === undefined ? radius(o) : null;
      eintraege.push({ welt: ankerVon(o, art), art, r, farbe: eigen(o, "farbe"), szene: eigen(o, "szene_id") });
    }
    const kasten = document.createElement("figure");
    kasten.className = "uebersicht-kasten";
    const titel = document.createElement("figcaption");
    titel.textContent = lw.uebersicht || t("uebersicht_titel");
    const rahmen = document.createElement("p");
    rahmen.className = "uebersicht-rahmen";
    rahmen.append(legendenBild(lw, "ausschnitt"), t("uebersicht_rahmen"));
    kasten.append(titel, ArenaGrund.uebersichtZeichnen(lw, arena, eintraege, eigen(szene, "ausschnitt"), anteil), rahmen);
    return kasten;
  }

  /* ------------------------------------------------------------ Einstieg */

  /**
   * Skizze einer Szene mit Arena-Formen, Objekten, Beschriftungen, Nordpfeil und Legende; `arena` und `szene` kommen
   * aus guide_ansicht.py. `zusatz` bringt die Marker des Lead-Plans. Ergebnis: {svg, legende, probleme}.
   */
  function zeichnen(arena, szene, optionen = {}) {
    const lw = ArenaGrund.leinwand(arena, { ...optionen, ausschnitt: eigen(szene, "ausschnitt") });
    lw.dicht = !optionen.legende_kurz && liste(eigen(arena, "objekte")).filter((o) => o?.nummer).length >= 20;
    if (lw.dicht) lw.fs *= .95;
    lw.bahnen = (optionen.bahnen || []).map((p) => lw.proj.ort([p.x, p.y])).filter(Boolean)
      .map((q) => kasten(q.x, q.y, 6, 6));
    const anim = eigen(arena, "anim");
    lw.faktor = zahl(eigen(anim, "wachsen_faktor"), 1) ?? 1.6;
    const dauer = zahl(eigen(anim, "dauer_s"), 0.1);
    if (dauer) lw.svg.style.setProperty("--dauer", `${dauer}s`);
    const bild = eigen(optionen, "bossbild");
    lw.bossbild = { marke: bildAdresse(eigen(bild, "marke")), mehrere: eigen(bild, "mehrere") === true, einzeln: istObjekt(eigen(bild, "einzeln")) ? bild.einzeln : {} };
    lw.anzahlen = new Map();
    lw.symbole = new Map();
    lw.farbFormen = new Map();
    lw.farbeVon = new WeakMap();
    // Der Szenen-Player zeichnet den Beispielweg selbst (wegvorschau); die Legende erklaert ihn trotzdem hier.
    if (optionen.flugbahn) lw.legende.add("flugbahn");
    if (optionen.gefahrenbahn) lw.legende.add("gefahrenbahn");
    if (eigen(optionen, "wegvorschau") === true) lw.legende.add("wegvorschau");
    const erkl = eigen(optionen, "erklaerungen");
    lw.begriffe = new Map(liste(eigen(erkl, "begriffe")).map((b) => [text(eigen(b, "wort")).trim(), text(eigen(b, "erklaerung"))]).filter(([w, e]) => w && e));
    lw.mechanikTexte = new Map(Object.entries(istObjekt(eigen(erkl, "mechaniken")) ? erkl.mechaniken : {}));
    lw.bossMechanik = text(eigen(erkl, "boss_mechanik"));
    const gefahr = new Set(liste(eigen(szene, "gefahr")).map(text).filter(Boolean));
    const formen = liste(eigen(arena, "formen"));
    // Feste Objekte der Arena (z. B. Pylone) stehen in jeder Szene, unter den Objekten der Szene.
    const zusatz = eigen(optionen, "zusatz");
    const objekte = [
      ...liste(eigen(arena, "objekte")).filter((o) => !o?.szenen || o.szenen.includes(optionen.szene)).map((o, i) => [o, `arena.objekte[${i}]`, true]),
      ...liste(eigen(szene, "objekte")).map((o, i) => [o, `objekte[${i}]`]),
      ...liste(eigen(zusatz, "objekte")).map((o, i) => [o, `zusatz[${i}]`, "zusatz"]),
    ];
    if (formen.length > MAX_FORMEN) lw.problem("arena.formen", `mehr als ${MAX_FORMEN}, Rest ausgelassen`);
    if (objekte.length > MAX_OBJEKTE) lw.problem("objekte", `mehr als ${MAX_OBJEKTE}, Rest ausgelassen`);
    const auswahl_ = objekte.slice(0, MAX_OBJEKTE);
    // Eine leere Nebenkarte lenkt ab: weg mit ihr und allem, was nur in ihr liegt; der Nordpfeil darf dann in ihre
    // Ecke.
    const leer = leereEinschuebe(lw, auswahl_.map(([o]) => o));
    const inLeerem = (f) => leer.some((e) => e.form === f || lw.proj.einschubVon(eigen(f, "mitte")) === e);
    formen.slice(0, MAX_FORMEN).forEach((f, i) => {
      if (!inLeerem(f)) kartenteil(lw, () => ArenaGrund.formZeichnen(lw, f, `formen[${i}]`, gefahr, i + 1));
    });
    ArenaGrund.anschluesseOeffnen(lw);
    if (lw.legende.delete("geschaetzt")) lw.legende.add("ungefaehr");
    ArenaGrund.zuschneiden(lw);
    lw.proj.einschuebe = lw.proj.einschuebe.filter((e) => !leer.includes(e));
    const bossname = text(eigen(optionen, "bossname"));
    const skizze = eigen(optionen, "skizze");
    const deckkraft = zahl(eigen(skizze, "neben_deckkraft"), 0, 1) ?? 1;
    const uebersicht = uebersichtBauen(lw, arena, szene, auswahl_, skizze);
    // Rang aus guide_ansicht/guide_zoom: Haupt voll, Neben gedaempft, "uebersicht" nur in der Uebersicht.
    for (const [o, wo, fest] of auswahl_) {
      if (!istObjekt(o)) lw.problem(wo, "kein Objekt");
      else if (eigen(o, "rang") === "neben") nebenZeichnen(lw, o, wo, bossname, fest, deckkraft);
      else if (eigen(o, "rang") !== "uebersicht") objektZeichnen(lw, o, wo, bossname, fest);
    }
    for (const ebene of [lw.ebene.telegraphen, lw.ebene.gefahr, lw.ebene.zonen]) {
      ebene.append(...ebene.querySelectorAll(":scope > .vorne"));
    }
    // Boss, Adds und Verbuendete unter Gruppe und Spieler; Du liegt in einer eigenen Ebene ganz oben, sonst verdeckte
    // eine Verbuendete oder ein Mitspieler den eigenen Punkt.
    lw.ebene.figuren.prepend(...lw.ebene.figuren.querySelectorAll(":scope > .teil-boss, :scope > .teil-add, :scope > .teil-verbuendet"));
    // Ein Ausschnitt ohne Uebersicht wirkt sonst wie die ganze Flaeche.
    if (lw.proj.zuschnitt && !uebersicht) lw.legende.add("ausschnitt");
    const nord = ArenaGrund.nordEcke(lw);
    nordpfeil(lw, nord);
    markenSetzen(lw);
    beschriftungenSetzen(lw);
    const fertig = eigen(zusatz, "fertig");
    if (typeof fertig === "function") fertig(lw.svg, lw.proj);
    // Belegte Ecken (Nordpfeil, Einschuebe): der Szenen-Player legt seine Lupe in eine freie.
    const belegt = [nord, ...lw.proj.einschuebe.map((e) => e.ecke)];
    const kasten_ = legende(lw, arena, eigen(optionen, "legende"), eigen(optionen, "textlaengen"), eigen(optionen, "legende_max"), eigen(optionen, "legende_kurz") === true);
    if (uebersicht) kasten_.prepend(uebersicht);
    return { svg: lw.svg, proj: lw.proj, masken: lw.masken, ecken: belegt, legende: kasten_, probleme: lw.probleme };
  }

  /**
   * Wegvorschau einer Szene: gestrichelte Linie durch Bildpunkte, Pfeilspitzen in festen Abstaenden. `stuecke` ist
   * eine Liste von Teilwegen [{x, y}, ...] (ein Sprung trennt sie). Gibt eine Gruppe zurueck.
   */
  /**
   * Sprung oder Flug von a nach b (Bildpunkte) in der Wegvorschau: gestrichelter Bogen mit Spitze am Ziel, damit er
   * sich vom Laufweg abhebt.
   */
  function sprungbahn(a, b) {
    const laenge = Math.hypot(b.x - a.x, b.y - a.y);
    if (laenge < 1) return [];
    // Kontrollpunkt ueber der Mitte, knapp ein Fuenftel der Laenge seitlich (Du fliegt gerade, der Bogen bleibt nah
    // daran); die Spitze folgt der Tangente am Ende.
    const k = { x: (a.x + b.x) / 2 + (b.y - a.y) * .18, y: (a.y + b.y) / 2 - (b.x - a.x) * .18 };
    const tl = Math.hypot(b.x - k.x, b.y - k.y);
    const [ux, uy] = [(b.x - k.x) / tl, (b.y - k.y) / tl];
    const spitze = `M${p([b.x, b.y])}L${p([b.x - ux * 1.8 - uy * 1, b.y - uy * 1.8 + ux * 1])}L${p([b.x - ux * 1.8 + uy * 1, b.y - uy * 1.8 - ux * 1])}Z`;
    return [...bahnTeile(`M${p([a.x, a.y])}Q${p([k.x, k.y])} ${p([b.x, b.y])}`, "flug", "gelb"),
      el("path", { d: spitze, class: "sprung-spitze f-gelb" })];
  }

  function wegvorschau(stuecke, abstand = 7, gefahr = false) {
    const g = el("g", { class: "weg-vorschau", "data-art": "wegvorschau" });
    for (const punkte of liste(stuecke)) {
      if (punkte.length < 2) continue;
      const d = `M${punkte.map((q) => p([q.x, q.y])).join("L")}`;
      if (gefahr) g.append(...bahnTeile(d, "gefahr", "rot"));
      else g.append(el("path", { d, class: "weg-unterlage" }), el("path", { d, class: "pfeil-linie pfeil-laufweg weg-vorschau-linie" }));
      // Abstand vom Anfang des Teilstuecks bis zur naechsten Spitze; er laeuft ueber die Knicke weiter.
      let naechste = abstand / 2;
      for (let i = 1; i < punkte.length; i++) {
        const [a, b] = [punkte[i - 1], punkte[i]];
        const laenge = Math.hypot(b.x - a.x, b.y - a.y);
        const [ux, uy] = laenge > 1e-6 ? [(b.x - a.x) / laenge, (b.y - a.y) / laenge] : [0, 0];
        let s = naechste;
        for (; s <= laenge; s += abstand) {
          const [x, y] = [a.x + ux * s, a.y + uy * s];
          g.append(el("path", { d: `M${p([x + ux * 1.2, y + uy * 1.2])}L${p([x - ux * 0.6 - uy * 0.9, y - uy * 0.6 + ux * 0.9])}L${p([x - ux * 0.6 + uy * 0.9, y - uy * 0.6 - ux * 0.9])}Z`, class: gefahr ? "gefahr-spitze" : "weg-vorschau-spitze" }));
        }
        naechste = s - laenge;
      }
    }
    return g;
  }

  return { zeichnen, wegvorschau, sprungbahn, bahnTeile, bewegungsSpur, KOPF_ABSTAND, kopfzeichen: (art, farbe = null) => SYMBOL_ZEICHNUNGEN[art](symbolKlasse(art, farbe, "weiss"), 0), fadenPfad, bandPfad, randPfad, ringKernPfad, strahlHalb, strahlDrehPfad, drehPfeilPfad, drehSinn, geschossWinkel, kartenBild, markerBild, bildAdresse, BAUSTEINE: Object.keys(BAUSTEINE), MARKER, SYMBOLE, FOLGEN: Object.keys(FOLGEN), SILHOUETTEN, GROESSEN: Object.keys(GROESSEN), BODEN };
})();

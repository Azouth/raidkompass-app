/* Player der Guide-Szenen: eine Mechanik als kurze Szene auf der Arena. Gezeichnet wird einmal mit der Engine
   (ArenaTeile.zeichnen), je Bild setzt der Player nur Attribute. Wo was steht, rechnet SzeneZeit aus den
   Schluesselbildern von Python; Spielwerte gibt es hier nicht.

   Einstieg: `SzenePlayer.einbauen(ziel, {arena, eintrag, variante, optionen})` liefert den Player. Kein Autostart;
   bei reduzierter Bewegung (App.ruhig) starten Standbilder, "Bewegung abspielen" bleibt waehlbar. */

const SzenePlayer = (() => {
  const { el, mit } = Dom;
  const t = (schluessel, werte) => App.t(`guide_szenen.${schluessel}`, werte);
  // Ebenen, die die Lupe spiegelt: alles Gezeichnete ohne Texte (Namen waeren dort riesig).
  const LUPE_EBENEN = ["gelaende", "boden", "zonen", "gefahr", "telegraphen", "objekte", "figuren", "koepfe", "pfeile", "du"];
  // Groesster Zeitschritt je Bild (wie die Vorlage): nach einem Tab-Wechsel springt die Szene nicht ans Ende.
  const SCHRITT_MAX_MS = 320;
  // So viele Bildabstaende haelt die Messung.
  const MESSUNG_MAX = 600;
  // Ein Wegpunkt naeher als das (Bild-Einheiten, Engine rundet Orte) an einem Symbol mit Nummer zielt auf dieses.
  const ZIEL_ABSTAND = 0.5;
  // Ein Schritt wird in diesem Takt (ms Szenenzeit, hoechstens PROBEN_MAX Bilder) abgetastet: was ist zu sehen, wo laufen
  // die Akteure (Legende und Lage der Ansage je Schritt).
  const PROBEN_TAKT = 250;
  const PROBEN_MAX = 400;
  // Mindestzahl Schritte der Schrittliste, wenn sie im niedrigen Fenster selbst rollt.
  const LISTE_MIN = 2;
  // Hoehe der ausgeblendeten Kante einer rollenden Spalte (guide_seite.css `mehr-oben`/`mehr-unten`) plus 4 px Luft.
  const RAHMEN_KANTE = 40;
  // Richtungen, in die ein Name neben seine Figur ruecken kann; acht reichten im kleinen Bild nicht.
  const NAMEN_RICHTUNGEN = 16;
  // Abstand der Ringe dieser Richtungen vom Kasten der Figur in Namenshoehen. Der aeussere zaehlt nur, wenn innen
  // jede Lage einen Fehler hat.
  const NAMEN_RINGE = [0.2, 1.2, 2.4];
  // Text auf Text zaehlt im Standbild erst ab so vielen Pixeln als Fehler, wie in der Sichtpruefung.
  const NAMEN_SPUERBAR_PX = 2;
  // Kosten eines Namensplatzes nach Bildrand und Fehlern des Standbilds; harte Fehler (`text`, `hart`) wiegen weit
  // mehr als weiche (`ring`, `ding`, `gefahr`, `weg`). Ein weiterer Ring lohnt sich, wenn er in mehr als der Haelfte
  // der Bilder einen Weg frei macht.
  const NAMEN_KOSTEN = { text: 60, hart: 20, fels: 4, ring: 0.5, ding: 1, gefahr: 0.6, weg: 1, naehe: 4 };
  // So viel ihrer Breite und Hoehe rueckt der Kasten einer fremden Figur je Seite ein, bevor ein Name auf ihr als Fehler
  // zaehlt: der Kasten ist eckig, die Figur rund.
  const FIGUR_EINZUG = 0.12;

  // Die Blicklinie endet so viele Bildeinheiten vor der Mitte ihres Ziels: am Rand der Figur "Du", nicht darauf.
  const BLICK_ZIEL_ABSTAND = 4.5;

  // Mindestabstand (px) zwischen zwei Schrittmarken oder zwei Zeitspruengen auf der Schiene.
  const LEISTE_LUECKE = 4;

  /**
   * Mitten (px) fuer Kaesten der Breiten `breiten` an Wunschlagen auf einer Strecke, ohne Ueberlappung: zu nahe nach
   * rechts, am Ende zurueck nach links.
   */
  function verteilen(lagen, breiten, laenge) {
    const aus = [...lagen];
    const abstand = (i) => (breiten[i - 1] + breiten[i]) / 2 + LEISTE_LUECKE;
    for (let i = 1; i < aus.length; i++) aus[i] = Math.max(aus[i], aus[i - 1] + abstand(i));
    if (aus.length) aus[aus.length - 1] = Math.min(aus[aus.length - 1], laenge);
    for (let i = aus.length - 2; i >= 0; i--) aus[i] = Math.min(aus[i], aus[i + 1] - abstand(i + 1));
    return aus;
  }

  /** Liegt der Punkt (x, y) im Vieleck `punkte` ([[x, y], ...])? Strahl nach rechts, Kanten zaehlen. */
  function imVieleck(punkte, x, y) {
    let drin = false;
    for (let i = 0, j = punkte.length - 1; i < punkte.length; j = i++) {
      const [[xi, yi], [xj, yj]] = [punkte[i], punkte[j]];
      if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) drin = !drin;
    }
    return drin;
  }

  /** Kampfzeit in ms als "m:ss". */
  function uhrText(ms) {
    const s = Math.max(0, Math.floor(ms / 1000));
    return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  }

  /** Dauer eines Zeitsprungs als Wort ("53 s", "4 min"), weil "+0:53" wie eine Restzeit wirkte. */
  function dauerText(ms) {
    const s = Math.round(ms / 1000);
    return s < 100 ? t("sekunden", { n: s }) : t("minuten", { n: Math.round(s / 60) });
  }

  /**
   * Engine-Objekt eines Teils an seiner ersten Lage, mit `szene_id`. Eine Flaeche der Art `giftboden` zeichnet und
   * erklaert die Engine als Giftboden, nicht nur ueber die Farbe.
   */
  function teilObjekt(teil, x, y, r) {
    const objekt = { ...(teil.objekt || {}), ort: [x, y], szene_id: teil.id };
    if (teil.art === "giftboden" && objekt.art === "kreis" && !objekt.boden) objekt.boden = "gift";
    if (r !== null && r !== undefined) objekt.r = r;
    return objekt;
  }

  /** Erste Lage eines Teils: Akteur am ersten Wegpunkt, Flaeche an ihrem Ort oder am ersten Punkt ihres Traegers. */
  function ersteLage(szene, teil) {
    if (Array.isArray(teil.weg)) return SzeneZeit.position(teil.weg, -Infinity);
    if (typeof teil.an === "string") {
      const traeger = (szene.akteure || []).find((a) => a.id === teil.an);
      return traeger ? SzeneZeit.position(traeger.weg, typeof teil.von === "number" ? teil.von : 0) : null;
    }
    return typeof teil.x === "number" && typeof teil.y === "number" ? { x: teil.x, y: teil.y } : null;
  }

  /**
   * Versatz [dx, dy] fuer ein Kopfzeichen: die billigste Lage dicht am Traeger. Kosten sind ueberdeckte Flaeche mal
   * Gewicht; liegt es naeher an einer fremden Figur (`nah`) als am Traeger, gilt es als verdeckt.
   */
  function kopfPlatz(box, traeger, hindernisse, bild) {
    const { x, y, width: b, height: h } = box;
    const flaeche = (u, v, a) => Math.max(0, Math.min(u + b, a.x + a.width) - Math.max(u, a.x)) *
      Math.max(0, Math.min(v + h, a.y + a.height) - Math.max(v, a.y));
    const luecke = (u, v, a) => Math.hypot(Math.max(0, a.x - u - b, u - a.x - a.width), Math.max(0, a.y - v - h, v - a.y - a.height));
    const mitte = traeger.x + traeger.width / 2 - (x + b / 2);
    const neben = traeger.width / 2 + b / 2 + .3;
    const kopf = traeger.y - (y + h / 2);
    const lagen = [[0, 0], [b * .55, 0], [-b * .55, 0], [mitte + neben, kopf], [mitte - neben, kopf], [0, -h * .6],
      [b * .55, -h * .6], [-b * .55, -h * .6], [mitte, traeger.y + traeger.height + .3 - y]];
    const kosten = ([dx, dy], i) => {
      const [u, v] = [x + dx, y + dy];
      const draussen = b * h - flaeche(u, v, { x: 0, y: 0, width: bild.breite, height: bild.hoehe });
      const eigen = luecke(u, v, traeger);
      const falsch = hindernisse.some((a) => a.nah && luecke(u, v, a) < eigen) ? 4 * b * h : 0;
      return 50 * draussen + falsch + hindernisse.reduce((n, a) => n + a.w * flaeche(u, v, a), 0) + i * .015 * b * h;
    };
    return lagen.map((l, i) => [l, kosten(l, i)]).reduce((a, c) => (c[1] < a[1] ? c : a))[0];
  }

  /** Anteil (0 bis 1) des Kastens `b`, der auf runden Gefahrflaechen liegt, geschaetzt an 3x3 Punkten. */
  function gefahrAnteil(formen, b) {
    const drin = (f, x, y) => {
      const d = Math.hypot(x - f.x, y - f.y);
      if (d > f.r || d < f.innen) return false;
      if (!f.kegel) return true;
      const w = (Math.atan2(-(y - f.y), x - f.x) * 180) / Math.PI;
      return Math.abs((((w - f.kegel.w) % 360) + 540) % 360 - 180) <= f.kegel.breite / 2;
    };
    let n = 0;
    for (const fx of [0.1, 0.5, 0.9]) {
      for (const fy of [0.15, 0.5, 0.85]) {
        const [x, y] = [b.x0 + fx * (b.x1 - b.x0), b.y0 + fy * (b.y1 - b.y0)];
        if (formen.some((f) => drin(f, x, y))) n++;
      }
    }
    return n / 9;
  }

  /** Radius, mit dem die Engine eine Flaeche zeichnet: der der Karte (`objekt.r`), sonst das erste Schluesselbild. */
  function grundRadius(teil) {
    const r = teil.objekt && typeof teil.objekt.r === "number" ? teil.objekt.r : null;
    return r ?? SzeneZeit.wertBei(teil.r, -Infinity);
  }

  /** Ausschnitt nur, wenn er kleiner als die Arena ist: sonst zeigte die Engine eine Uebersicht, die nichts zeigt. */
  function ausschnittVon(arena, ausschnitt) {
    const r = arena && Array.isArray(arena.rechteck) ? arena.rechteck : null;
    if (!Array.isArray(ausschnitt) || ausschnitt.length !== 4 || !r) return ausschnitt;
    const deckt = ausschnitt[0] <= r[0] && ausschnitt[1] <= r[1] && ausschnitt[2] >= r[2] && ausschnitt[3] >= r[3];
    return deckt ? undefined : ausschnitt;
  }

  function knopf(klasse, inhalt, aktion, titel) {
    const k = mit("button", klasse, ...inhalt);
    k.type = "button";
    if (titel) {
      k.title = titel;
      k.setAttribute("aria-label", titel);
    }
    k.addEventListener("click", aktion);
    return k;
  }

  function einbauen(ziel, { arena, eintrag, variante, optionen = {} }) {
    const szene = eintrag.szene;
    const dauer = szene.dauer;
    // Ohne Zeitachse (`kampfzeit: false`, szene.py) gibt es keine echte Kampfzeit: weder Uhr noch Zeiten der Schritte.
    const mitKampfzeit = szene.kampfzeit !== false;
    const lage = {
      t: 0, variante: variante ?? SzeneZeit.standardVariante(szene), laeuft: false, tempo: 1, schleife: false,
      standbild: App.ruhig(), schritt: null, uhr: () => performance.now(), letztes: null, rahmen: null,
      abstaende: [], kennzeichen: { raffung: null, sprung: null },
    };
    const wurzel = el("div", "sz-szene");
    const platz = ziel.classList.contains("sz-platz") && !arena.drehung ? ziel.clientWidth : 0;
    const px = Math.max(optionen.px, Math.min(platz, optionen.px * 2.4));
    wurzel.style.width = `${px}px`;
    // Das Gelaende ist in beiden Themen dunkel, daher nimmt die Buehne die dunklen Farben, sonst stuenden helle
    // Zeichen dunkel auf dunklem Grund.
    const buehne = el("div", "sz-buehne thema-dunkel");
    const ansage = el("p", "sz-ansage");
    ansage.setAttribute("aria-live", "polite");
    const kennzeichen = el("p", "sz-kennzeichen");
    // Szene mit richtiger und falscher Variante: Ein Band ueber dem Bild nennt die laufende ("✕ Falsch: so nicht"),
    // dazu ein roter Rahmen. Der Platz bleibt gleich, damit das Bild nicht springt.
    const band = (szene.varianten || []).some((v) => v && ["richtig", "falsch"].includes(v.art)) ? el("p", "sz-band") : null;
    wurzel.append(...[band, ansage, buehne].filter(Boolean));

    /* ------------------------------------------------------------ einmal zeichnen */

    const teile = [...(szene.akteure || []), ...(szene.flaechen || [])].filter((x) => x && typeof x.id === "string");
    const erste = new Map(teile.map((x) => [x.id, ersteLage(szene, x)]));
    // Giftboden zeichnet bei vorhandenem Gelaende die Maske ueber dem Giftbild, sonst die Engine als Bodenkreis.
    const freistellungen = (szene.flaechen || []).filter((f) => f.objekt?.freistellen &&
      arena.formen?.some((form) => form.decke?.mechanik === f.objekt.mechanik));
    const giftboden = (szene.flaechen || []).filter((f) => f.art === "giftboden" && !freistellungen.includes(f));
    const objekte = teile
      .filter((x) => erste.get(x.id) && !freistellungen.includes(x))
      .map((x) => teilObjekt(x, erste.get(x.id).x, erste.get(x.id).y, Array.isArray(x.weg) ? null : grundRadius(x)));
    for (const f of szene.flaechen) {
     if (f.an && f.objekt.effekt === "sog") {
       const traeger = objekte.find((o) => o.szene_id === f.an);
       if (traeger) traeger.bild_radius = grundRadius(f);
     }
   }
   /**
    * Teilwege eines Akteurs fuer die Vorschau: Boss und Adds ganz als Gefahrenbahn, sonst nur Stoss- oder
    * Sturzabschnitte rot, der Rest Laufweg.
    */
   const wegTeile = (a) => {
     if (["boss", "add"].includes(a.art)) return [{ gefahr: true, weg: a.weg }];
     const teile = [];
     a.weg.forEach((p, i) => {
       if (!i) return;
       const gefahr = ["stoss", "sturz"].includes(p.art);
       if (teile.at(-1)?.gefahr === gefahr) teile.at(-1).weg.push(p);
       else teile.push({ gefahr, weg: [{ ...a.weg[i - 1], art: null }, p] });
     });
     return teile;
   };
   const gezeigt = szene.akteure.filter((a) => a.zeige_weg).flatMap(wegTeile);
    const ergebnis = ArenaTeile.zeichnen(arena, { ausschnitt: ausschnittVon(arena, szene.ausschnitt), objekte }, {
      // Flugbahn in der Legende: fliegende Teile (Geschosse mit Bahn) und Spruenge oder Fluege in einem gezeigten Weg.
      szene: eintrag.id, flugbahn: szene.akteure.some((a) => a.objekt.flugbahn) ||
        gezeigt.some(({ weg }) => weg.some((p, i) => i && ["sprung", "flug"].includes(p.art))),
      px, breitenfaktor: px / optionen.px, farben: optionen.farben, bossname: optionen.bossname, bossbild: optionen.bossbild,
      titel: t("szene_titel", { name: eintrag.name }), textlaengen: optionen.textlaengen, legende_max: optionen.legende_max,
      erklaerungen: optionen.erklaerungen, skizze: optionen.skizze, zusatz: optionen.zusatz,
      // Feste Titel meiden auch den Weg zwischen zwei Standbildern.
      bahnen: szene.akteure.flatMap((a) => a.weg.flatMap((p, i) => {
        if (!i || p.art === "sprung") return [p];
        const vor = a.weg[i - 1];
        return [p, ...[.25, .5, .75].map((t) => ({ x: vor.x + t * (p.x - vor.x), y: vor.y + t * (p.y - vor.y) }))];
      })),
      freistellungen, legende_kurz: true, wegvorschau: gezeigt.some((x) => !x.gefahr), gefahrenbahn: gezeigt.some((x) => x.gefahr),
    });
    const { svg, proj, masken } = ergebnis;
    const messungen = new WeakMap();
    // Je Bild ausblendbare Schilder (`schilderSetzen`): Randpfeile der Bosse und Gruppen gleicher Schilder.
    let randpfeile = [], gleicheSchilder = [];
    svg.classList.add("sz-svg");
    buehne.append(svg);
    wurzel.dataset.probleme = String(ergebnis.probleme.length);

    /**
     * Umriss eines Kegels oder Strahls, den der Player je Bild neu legt. Ueber `d` statt transform, damit Muster
     * gerade und unverzerrt bleiben.
     */
    function umrissVon(teil, innen, gruppen) {
      if (teil.art === "geschosse" && teil.objekt) return { kugeln: innen.flatMap((g) => [...g.querySelectorAll("circle.geschoss")]), breite: teil.objekt.breite };
      if (teil.art === "welle") return welleBauen(teil, innen.length ? innen : gruppen);
      if (!["kegel", "strahl"].includes(teil.art) || !teil.objekt) return null;
      const pfade = innen.flatMap((g) => [...g.querySelectorAll("path.telegraph-flaeche, path.farb-muster, path.telegraph-rand, path.material-feld, path.feuersaum, path.feuerkern")]);
      const dreh = innen.flatMap((g) => [...g.querySelectorAll("path.dreh-pfeil")]);
      return { pfade, dreh, sinn: ArenaTeile.drehSinn(teil.objekt), halb: ArenaTeile.strahlHalb(proj, teil.objekt), breite: teil.objekt.breite };
    }

    /**
     * Welle: Ihr Band legt der Player je Bild neu, mindestens `welle_band_px` breit und nach innen gemessen, damit es
     * auch bei kleinem Radius sichtbar bleibt. Ein dunkler Saum hebt die Kanten ab.
     */
    function welleBauen(teil, orte) {
      const o = teil.objekt;
      if (!o || typeof o.r_innen !== "number" || !(o.r > 0)) return null;
      const pfade = orte.flatMap((g) => [...g.querySelectorAll("path.telegraph-flaeche, path.farb-muster, path.telegraph-rand, path.material-feld")]);
      const rand = pfade.find((e) => e.classList.contains("telegraph-rand"));
      if (rand) {
        const saum = rand.cloneNode();
        saum.setAttribute("class", "welle-saum");
        pfade[0].before(saum);
        pfade.push(saum);
      }
      for (const e of pfade) e.closest(".teil")?.classList.add("welle");
      const band = Number(optionen.skizze && optionen.skizze.welle_band_px) || 0;
      return { pfade, dreh: [], welle: { anteil: o.r_innen / o.r, band: (band * proj.breite) / px } };
    }

    /** Innenradius einer Welle (`welleBauen`) mit Aussenradius `aussen` im Bild. */
    const welleInnen = (welle, aussen) => Math.max(0, aussen - Math.max(aussen * (1 - welle.anteil), welle.band));

    /** Je Teil: Gruppen (Figur, Beschriftung), innere Gruppen, Mitte im Bild beim Zeichnen, Grundradius. */
    const knoten = new Map();
    for (const teil of teile) {
      const start = erste.get(teil.id);
      const q0 = start ? proj.ort([start.x, start.y]) : null;
      const gruppen = [...svg.querySelectorAll(`[data-szene="${CSS.escape(teil.id)}"]`)];
      const innen = gruppen.flatMap((g) => [...g.querySelectorAll(":scope > [data-szene-innen]")]);
      knoten.set(teil.id, {
        raute: gruppen.map((g) => g.querySelector(".du-punkt")).find(Boolean),
        ring: gruppen.map((g) => g.querySelector(".du-ring")).find(Boolean),
        grund: gruppen.map((g) => g.querySelector(".du-grund")).find(Boolean),
        schild: gruppen.map((g) => g.querySelector(".warnschild")).find(Boolean),
        eis: gruppen.map((g) => g.querySelector(".eisbrocken")).find(Boolean),
        farben: gruppen.flatMap((g) => [...g.querySelectorAll("[data-farbton]")]),
        startfarbe: gruppen.map((g) => g.dataset.startfarbe).find(Boolean),
        spitzen: gruppen.map((g) => g.querySelector(".spitzen")).find(Boolean),
        teil, q0, gruppen, innen, umriss: umrissVon(teil, innen, gruppen),
        // Linie (Strahl, Faden): Ende beim Zeichnen; folgt es einem Akteur, streckt der Player die innere Gruppe.
        ende0: teil.objekt && Array.isArray(teil.objekt.nach) ? proj.ort(teil.objekt.nach) : null,
        faden: gruppen.flatMap((g) => [...g.querySelectorAll("path.faden")]),
        kern: gruppen.flatMap((g) => [...g.querySelectorAll(".telegraph-kern, .boden-kern.laedt")]).map((e) => ({
          e, r: Number(e.getAttribute("r")), ring: e.dataset.kernRing?.split(" ").map(Number) })),
        r0: Array.isArray(teil.weg) ? null : grundRadius(teil),
        // Name eines Akteurs: kann je Schritt an eine andere Stelle neben der Figur (`namenLegen`).
        namen: gruppen.filter((g) => g.classList.contains("beschriftung")),
        versatz: [0, 0], lage: [0, 0],
        zuletzt: "",
        // Blickpfeil (Engine `blickZeichnen`): gezeichnet im Winkel `data-blick`, je Bild um die Mitte gedreht.
        blick: gruppen.flatMap((g) => [...g.querySelectorAll(".blick")]).map((e) => ({ e, w0: Number(e.dataset.blick), spitze: Number(e.dataset.spitze), zuletzt: undefined })),
        balken: gruppen.flatMap((g) => [...g.querySelectorAll(".breakbar")]).map((e) => {
          const f = e.querySelector(".breakbar-fuellung");
          return { e, f, breite: Number(f.getAttribute("width")), zuletzt: undefined };
        }),
      });
    }
    // Kreis an einer Figur (`an`): mindestens so gross, dass ihr Koerper mit Rand hineinpasst. Eine Flaeche an Du
    // bekommt `am-du` (heller, dicker Rand), damit man den eigenen Kreis unter vielen findet.
    for (const k of knoten.values()) {
      const an = typeof k.teil.an === "string" && knoten.get(k.teil.an);
      if (an && an.teil.art === "du" && k.teil.art !== "marke") for (const g of k.gruppen) g.classList.add("am-du");
      const traeger = k.teil.art === "kreis" && an;
      const g = traeger && traeger.gruppen.find((e) => e.dataset.koerper);
      if (!g) continue;
      const [x0, y0, x1, y1] = g.dataset.koerper.split(" ").map(Number);
      k.rMin = (Math.max(x1 - x0, y1 - y0) / 2 + 1) / proj.laenge(1);
    }
    for (const k of knoten.values()) k.muster = k.r0 && !k.umriss && !k.ende0 ? eigeneMuster(k) : [];
    bodenBegrenzen();
    const lupe = lupeBauen(szene.lupe);
    // Symbole mit Nummer (Giftpilz 27): das am naechsten Wegpunkt eines Beispielwegs ist gerade Ziel (Ring).
    const nummern = [...svg.querySelectorAll("[data-nummer]")].map((g) => {
      const [x, y] = g.dataset.ort.split(" ").map(Number);
      return { g, x, y, wort: g.dataset.wort || "" };
    });
    const haken = nummern.filter((n) => n.g.querySelector(".gefressen")).map((n) => ({
      zeichen: n.g.querySelector(".gefressen"), bild: n.g.querySelector(".symbol-bild"),
      ausloeser: freistellungen.filter((f) => {
        const q = proj.ort([f.x, f.y]);
        return q && Math.hypot(n.x - q.x, n.y - q.y) < .02;
      }),
    }));
    const gegenstaende = szene.akteure.filter((a) => a.art === "objekt");
    let ziel_ = null;
    const vorschau = ArenaGrund.el("g", { class: "sz-vorschau" });
    svg.querySelector('[data-ebene="objekte"]').prepend(vorschau);
    let giftKreise = new Map();

    /**
     * Flaechen am Boden liegen nur auf dem Boden der Arena; was in den Fels ragt, schneidet ein clipPath ab
     * (Vereinigung aller Bodenflaechen). Er sitzt an einer Huelle ohne Transform, sonst wanderte er mit.
     */
    function bodenBegrenzen() {
      // Nur Boden, den es in der Szene gibt: Eine inzwischen versunkene Plattform trug sonst einen Halbmond der
      // Warnflaeche ueber den Abgrund. Zeitfenster in Kampfzeit.
      const [anfang, ende] = [SzeneZeit.wertBei(szene.uhr, 0), SzeneZeit.wertBei(szene.uhr, dauer)];
      const da = (f) => !f?.zeitfenster || ((f.zeitfenster.von ?? -Infinity) < ende && (f.zeitfenster.bis ?? Infinity) > anfang);
      const formen = Array.isArray(arena.formen) ? arena.formen.filter(da) : arena.formen;
      const boden = Gelaende.flaechenVon({ ...arena, formen }).filter((v) => v.length >= 3);
      const amBoden = (szene.flaechen || []).filter((f) => f && (f.art === "giftboden" || (f.objekt && (f.objekt.boden || f.objekt.bis_wand))));
      if (!boden.length || !amBoden.length) return;
      const id = `sz-boden-${Math.random().toString(36).slice(2)}`;
      const pfad = (v) => `M${v.map((w) => proj.hauptbild(w).map((x) => Math.round(x * 100) / 100).join(" ")).join("L")}Z`;
      svg.querySelector("defs").append(ArenaGrund.el("clipPath", { id }, ...boden.map((v) => ArenaGrund.el("path", { d: pfad(v) }))));
      for (const f of amBoden) {
        for (const g of (knoten.get(f.id) || { gruppen: [] }).gruppen.filter((x) => x.classList.contains("teil"))) {
          const huelle = ArenaGrund.el("g", { "clip-path": `url(#${id})` });
          g.replaceWith(huelle);
          huelle.append(g);
        }
      }
    }

    /**
     * Lupe: ein runder Einschub in der am weitesten entfernten freien Ecke zeigt den Kreis r um den Ort vergroessert;
     * ein gestrichelter Kreis am Ort markiert den Ausschnitt. Ohne freie Ecke keine Lupe.
     */
    function lupeBauen(daten) {
      const q = daten ? proj.ort([daten.x, daten.y]) : null;
      const anteil = Number(optionen.skizze && optionen.skizze.lupe_anteil) || 0;
      if (!q || !(daten.r > 0) || !anteil) return null;
      const [b, h] = [proj.breite, proj.hoehe];
      const gross = Math.min(b, h) * anteil;
      const rand = gross + 3;
      const frei = ArenaGrund.ECKEN.filter((e) => !ergebnis.ecken.includes(e))
        .map((e) => [e.endsWith("links") ? rand : b - rand, e.startsWith("oben") ? rand : h - rand]);
      if (!frei.length) {
        ergebnis.probleme.push("lupe: keine freie Ecke");
        return null;
      }
      const [cx, cy] = frei.reduce((beste, e) => (Math.hypot(e[0] - q.x, e[1] - q.y) > Math.hypot(beste[0] - q.x, beste[1] - q.y) ? e : beste));
      const klein = proj.laenge(daten.r);
      const id = `sz-lupe-${Math.random().toString(36).slice(2)}`;
      svg.querySelector("defs").append(ArenaGrund.el("clipPath", { id }, ArenaGrund.el("circle", { cx, cy, r: gross })));
      const rund = (v) => Math.round(v * 100) / 100;
      const bild = ArenaGrund.el("g", { transform: `translate(${rund(cx)} ${rund(cy)}) scale(${rund(gross / klein)}) translate(${rund(-q.x)} ${rund(-q.y)})` });
      // Schrift wie alle Beschriftungen (15 px auf dem Schirm); feste Einheiten waren im kleinen Fenster zu klein.
      const fs = (ArenaGrund.SCHRIFT_PX * proj.breite) / px;
      const wort = ArenaGrund.el("text", { x: rund(cx), y: rund(cy + gross - fs * 0.6), "font-size": rund(fs), "text-anchor": "middle", class: "arena-text sz-lupe-text" });
      wort.textContent = t("lupe");
      const g = ArenaGrund.el("g", { class: "sz-lupe", "aria-hidden": "true" },
        ArenaGrund.el("circle", { cx: rund(q.x), cy: rund(q.y), r: rund(klein), class: "sz-lupe-quelle" }),
        ArenaGrund.el("g", { "clip-path": `url(#${id})` }, ArenaGrund.el("circle", { cx, cy, r: gross, class: "sz-lupe-grund" }), bild),
        ArenaGrund.el("circle", { cx, cy, r: gross, class: "sz-lupe-rand" }), wort);
      g.style.display = "none";
      svg.append(g);
      // Kopiert wird nur eine Ebene, die sich seit der letzten Kopie geaendert hat (MutationObserver). Ein Spiegel
      // ueber <use> verlor die Stile der Karte, weil `.sz-svg ...` im Schatten nicht greift.
      const quellen = LUPE_EBENEN.map((name) => svg.querySelector(`[data-ebene="${name}"]`));
      const geaendert = new Set(quellen);
      const merken = (liste) => { for (const m of liste) geaendert.add(quellen.find((e) => e.contains(m.target))); };
      const beobachter = new MutationObserver(merken);
      for (const e of quellen) beobachter.observe(e, { subtree: true, attributes: true, childList: true, characterData: true });
      return { g, bild, von: daten.von, bis: daten.bis, quellen, kopien: [], geaendert, merken, beobachter };
    }

    /* ------------------------------------------------------------ Bedienung */

    const play = knopf("sz-play", [], () => (lage.laeuft ? anhalten() : abspielen()));
    const schiene = el("div", "sz-schiene");
    const fuellung = el("div", "sz-schiene-fuellung");
    schiene.append(fuellung);
    schiene.addEventListener("click", (e) => {
      if (e.target.closest(".sz-marke")) return;
      const r = schiene.getBoundingClientRect();
      anhalten();
      zeitSetzen(((e.clientX - r.left) / r.width) * dauer);
    });
    const uhr = el("span", "sz-uhr mono");
    const schleifeKnopf = knopf("chip sz-schleife", [t("schleife")], () => schleife(!lage.schleife));
    // Ein Knopf schaltet die Tempi der Reihe nach durch (wie die Vorlage): die Leiste bleibt einzeilig.
    const tempi = (optionen.tempi || [1]).filter((x) => typeof x === "number" && x > 0);
    const tempoKnopf = knopf("chip sz-tempo", [], () => tempoSetzen(tempi[(tempi.indexOf(lage.tempo) + 1) % tempi.length]));
    // Kennzeichen ("10x schneller") neben der Kampfzeit: auf der Karte verdeckte es Beschriftungen.
    const leiste = mit("div", "sz-bedien", play, schiene, mit("div", "sz-zeit", uhr, kennzeichen), schleifeKnopf, tempoKnopf);
    // Die Zeichen bleiben unter der Karte, die Uebersicht hat rechts mehr Platz.
    ergebnis.legende.classList.add("sz-legende");
    // Die Buehne ist in beiden Themen dunkel: die Bilder der Legende tragen ihre Farben (thema-dunkel), sonst saehe
    // Rot im hellen Thema in der Legende anders aus als auf der Buehne.
    for (const bild of ergebnis.legende.querySelectorAll(".legende-bild, .arena-uebersicht")) bild.classList.add("thema-dunkel");
    // Mit `legendeRechts` (Szene neben der rechten Spalte, guide_szenen.js) steht die ganze Legende dort.
    const uebersicht = ergebnis.legende.querySelector(".uebersicht-kasten");
    if (optionen.legendeZiel && optionen.legendeRechts) {
      optionen.legendeZiel.append(ergebnis.legende);
      wurzel.append(leiste);
    } else {
      if (optionen.legendeZiel && uebersicht) optionen.legendeZiel.append(uebersicht);
      wurzel.append(ergebnis.legende, leiste);
    }
    uebersichtFiltern();

    // Erklaerkasten: Varianten, Text des Schritts, nummerierte Schritte, Quellen. Der Text steht ueber der Liste und
    // bleibt ganz sichtbar, auch wenn die Liste rollt.
    const kasten = el("div", "sz-kasten");
    const schrittListe = el("ol", "sz-schritte");
    const schrittText = el("p", "sz-schritt-text");
    schrittText.setAttribute("aria-live", "polite");
    const variantenWahl = el("div", "sz-varianten");
    const quellen = quellenZeichnen(szene.belege);
    // Unter den Knoepfen der Varianten: welche Ziele mit Nummer zu jeder gehoeren ("Green 1: Siegel 1 und 4").
    const variantenZiele = el("p", "sz-varianten-ziele");
    kasten.append(variantenWahl, variantenZiele, schrittText, schrittListe, quellen);

    function schritteJetzt() {
      return SzeneZeit.schritte(szene, lage.variante);
    }

    /** Schrittliste und Schrittmarken neu (bei Variantenwechsel): je Schritt ein Knopf mit Nummer und Ansage. */
    function schritteZeichnen() {
      const reihe = schritteJetzt();
      schrittListe.replaceChildren(...reihe.map((s, i) => {
        const k = knopf("sz-schritt", [el("span", "sz-nr", App.zahl(i + 1)), el("span", "", s.ansage || s.id)], () => schrittWaehlen(s.id));
        const kampfzeit = SzeneZeit.wertBei(szene.uhr, s.t);
        if (mitKampfzeit && typeof kampfzeit === "number") {
          const zeit = el("time", "", uhrText(kampfzeit));
          zeit.dateTime = `PT${Math.floor(kampfzeit / 1000)}S`;
          k.append(zeit);
        }
        k.dataset.schritt = s.id;
        return mit("li", "", k);
      }));
      for (const m of schiene.querySelectorAll(".sz-marke, .sz-sprung")) m.remove();
      reihe.forEach((s, i) => {
        const m = knopf("sz-marke", [el("span", "", App.zahl(i + 1))], () => schrittWaehlen(s.id), t("zum_schritt", { nr: App.zahl(i + 1), ansage: s.ansage || s.id }));
        m.dataset.schritt = s.id;
        m.style.left = `${(100 * s.t) / dauer}%`;
        schiene.append(m);
      });
      // Mehrere Spruenge zwischen denselben zwei Schritten zaehlen zusammen: eine Marke mit der ganzen uebersprungenen Zeit.
      const luecken = new Map();
      for (const s of szene.spruenge || []) {
        // Ein Sprung nach dem letzten Schritt der Variante gehoert zu einer anderen ("53 s spaeter" stand
        // in der Falsch-Variante, die vorher endet).
        if (!reihe.some((x) => x.t >= s.bei)) continue;
        const nach = reihe.filter((x) => x.t < s.bei).length;
        const l = luecken.get(nach) || { bei: s.bei, ms: 0 };
        luecken.set(nach, { bei: Math.max(l.bei, s.bei), ms: l.ms + s.ms });
      }
      for (const l of luecken.values()) {
        const m = el("span", "sz-sprung", t("spaeter", { dauer: dauerText(l.ms) }));
        // Der Bezugspunkt: ab welcher Kampfzeit der Film springt, sonst las man die Zahl als Wartezeit ab dem Schritt.
        const vor = SzeneZeit.zustand(szene, Math.max(0, l.bei - 1), lage.variante).uhr_ms;
        m.title = typeof vor === "number"
          ? t("sprung_titel", { dauer: dauerText(l.ms), von: uhrText(vor), bis: uhrText(vor + l.ms) })
          : t("sprung_titel_kurz", { dauer: dauerText(l.ms) });
        m.style.left = `${(100 * l.bei) / dauer}%`;
        m.dataset.t = String(l.bei);
        schiene.append(m);
      }
      leisteVerteilen();
      variantenZeichnen();
      if (kasten.isConnected) kastenEinpassen();
    }

    // Element um Legende und Kasten (`optionen.kastenRahmen`), solange es rollt; sonst null.
    let rahmen = null;

    /**
     * Passt den Erklaerkasten ins Fenster: Der Text bekommt die Hoehe des laengsten, damit die Liste nicht springt.
     * Ragt der Kasten unter `optionen.kastenGrenze()`, rollt die Schrittliste (mindestens LISTE_MIN), reicht das
     * nicht, der Rahmen.
     */
    function kastenEinpassen() {
      if (!kasten.isConnected) return;
      textReservieren();
      schrittListe.style.maxHeight = "";
      const huelle = optionen.kastenRahmen ? optionen.kastenRahmen() : null;
      if (huelle) {
        huelle.style.maxHeight = "";
        huelle.classList.remove("sz-rahmen-rollt", "mehr-oben", "mehr-unten");
      }
      rahmen = null;
      const grenze = optionen.kastenGrenze ? optionen.kastenGrenze() : null;
      const ueber = () => (typeof grenze === "number" ? kasten.getBoundingClientRect().bottom - grenze : 0);
      const zeilen = schrittListe.children;
      if (ueber() > 0 && zeilen.length > LISTE_MIN) {
        const oben = schrittListe.getBoundingClientRect().top;
        const mindestens = zeilen[LISTE_MIN - 1].getBoundingClientRect().bottom - oben;
        schrittListe.style.maxHeight = `${Math.ceil(Math.max(mindestens, schrittListe.offsetHeight - ueber()))}px`;
      }
      const rest = ueber();
      if (huelle && rest > 1) {
        huelle.style.maxHeight = `${Math.floor(huelle.getBoundingClientRect().height - rest)}px`;
        huelle.classList.add("sz-rahmen-rollt");
        // Zuweisen statt addEventListener: die Seite behaelt den Rahmen, wenn sie die Szene neu zeichnet.
        huelle.onscroll = () => kantenZeigen(huelle);
        rahmen = huelle;
      }
      schrittZeigen(false);
    }

    /** Mindesthoehe des Schritt-Texts: der hoechste Text aller Schritte (mit den "?" der Begriffe). */
    function textReservieren() {
      schrittText.style.minHeight = "";
      const texte = new Set();
      const befehle = new Set();
      for (const v of (szene.varianten || []).length ? szene.varianten.map((x) => x.id) : [lage.variante]) {
        for (const s of SzeneZeit.schritte(szene, v)) {
          if (s.text) texte.add(s.text);
          befehle.add(s.befehl || "");
        }
      }
      // Die fette Befehlszeile wechselt je Schritt; die rechte Spalte darunter passt kastenEinpassen einmal ans
      // Fenster an.
      if (optionen.befehlReservieren) optionen.befehlReservieren([...befehle]);
      const jetzt = [...schrittText.childNodes];
      let hoehe = 0;
      for (const text of texte) {
        schrittText.textContent = text;
        if (optionen.begriffe) optionen.begriffe(schrittText);
        hoehe = Math.max(hoehe, schrittText.offsetHeight);
      }
      schrittText.replaceChildren(...jetzt);
      if (hoehe) schrittText.style.minHeight = `${hoehe}px`;
    }

    /**
     * Rollt die Liste, steht der laufende Schritt oben darin, ein halber Schritt davor. Die Seite rollt nie; die
     * Kanten blenden aus, wo noch etwas steht.
     */
    function schrittZeigen(weich = true) {
      const an = schrittListe.querySelector(".sz-schritt.an")?.parentElement;
      const frei = schrittListe.scrollHeight - schrittListe.clientHeight;
      const art = weich && !lage.standbild ? "smooth" : "auto";
      let ziel = schrittListe.scrollTop;
      if (an && frei > 1) {
        ziel = Math.round(Math.min(frei, Math.max(0, an.offsetTop - an.offsetHeight / 2)));
        if (Math.abs(ziel - schrittListe.scrollTop) > 1) schrittListe.scrollTo({ top: ziel, behavior: art });
      }
      if (an && rahmen) {
        // Lage der Zeile im Rahmen, wenn die Liste fertig gerollt ist (sie rollt vielleicht noch weich).
        const r = rahmen.getBoundingClientRect();
        const oben = schrittListe.getBoundingClientRect().top + an.offsetTop - ziel - r.top + rahmen.scrollTop;
        const unten = oben + an.offsetHeight;
        let soll = rahmen.scrollTop;
        // Abstand wie die ausgeblendete Kante (guide_seite.css, 36 px): die Zeile steht ganz klar da.
        if (unten > soll + rahmen.clientHeight - RAHMEN_KANTE) soll = unten - rahmen.clientHeight + RAHMEN_KANTE;
        if (oben < soll + RAHMEN_KANTE) soll = oben - RAHMEN_KANTE;
        soll = Math.max(0, Math.round(soll));
        if (Math.abs(soll - rahmen.scrollTop) > 1) rahmen.scrollTo({ top: soll, behavior: art });
        kantenZeigen(rahmen);
      }
      kantenZeigen(schrittListe);
    }

    function kantenZeigen(e) {
      const { scrollTop, scrollHeight, clientHeight } = e;
      e.classList.toggle("mehr-oben", scrollTop > 1);
      e.classList.toggle("mehr-unten", scrollTop + clientHeight < scrollHeight - 1);
    }
    schrittListe.addEventListener("scroll", () => kantenZeigen(schrittListe), { passive: true });

    /**
     * Setzt Marken auf der Schiene so, dass sich keine beruehren. Ein Zeitsprung steht mittig zwischen seinen Marken;
     * passt er nicht, fehlt er. Ohne Layout bleiben die Prozentlagen.
     */
    function leisteVerteilen(voll = false) {
      leiste.classList.toggle("sz-bedien-voll", voll);
      const laenge = schiene.clientWidth;
      if (!laenge) return;
      const reihe = schritteJetzt();
      const marken = [...schiene.querySelectorAll(".sz-marke")]
        .map((m) => ({ m, x: (reihe.find((s) => s.id === m.dataset.schritt).t / dauer) * laenge, b: m.offsetWidth }))
        .sort((a, b) => a.x - b.x);
      const mitten = verteilen(marken.map((e) => e.x), marken.map((e) => e.b), laenge);
      marken.forEach((e, i) => { e.m.style.left = `${Math.round(mitten[i] * 10) / 10}px`; });
      // Kanten der Luecken zwischen den Marken (Anfang und Ende der Schiene zaehlen mit).
      const kanten = [{ t: -Infinity, rechts: 0 }, ...marken.map((e, i) => ({
        t: reihe.find((s) => s.id === e.m.dataset.schritt).t, links: mitten[i] - e.b / 2, rechts: mitten[i] + e.b / 2,
      })), { t: Infinity, links: laenge }];
      for (const m of schiene.querySelectorAll(".sz-sprung")) {
        const bei = Number(m.dataset.t);
        const nach = kanten.findIndex((k) => k.t >= bei);
        const [a, b] = [kanten[nach - 1].rechts, kanten[nach].links];
        m.hidden = false;
        m.style.left = `${Math.round(((a + b) / 2) * 10) / 10}px`;
        m.hidden = m.offsetWidth + 2 * LEISTE_LUECKE > b - a;
      }
      // Neben den Knoepfen ist die Schiene kuerzer: passt dort ein Zeitsprung nicht in seine Luecke, bekommt sie eine
      // eigene Zeile ueber die ganze Breite (guide_seite.css `sz-bedien-voll`).
      if (!voll && [...schiene.querySelectorAll(".sz-sprung")].some((m) => m.hidden)) leisteVerteilen(true);
    }

    function variantenZeichnen() {
      const varianten = (szene.varianten || []).filter((v) => v && typeof v.id === "string");
      const art = (varianten.find((v) => v.id === lage.variante) || {}).art;
      wurzel.classList.toggle("falsch", art === "falsch");
      if (band) {
        band.className = `sz-band${art === "falsch" ? " falsch" : art === "richtig" ? " richtig" : ""}`;
        band.textContent = art === "falsch" ? t("band_falsch") : art === "richtig" ? t("band_richtig") : "";
      }
      variantenWahl.hidden = varianten.length < 2;
      variantenWahl.replaceChildren(...varianten.map((v) => {
        const an = v.id === lage.variante;
        const k = knopf(`chip sz-variante art-${["richtig", "falsch", "wahl"].includes(v.art) ? v.art : "wahl"}${an ? " an" : ""}`,
          [v.art === "falsch" ? el("span", "sz-zeichen", "✕") : v.art === "richtig" ? el("span", "sz-zeichen", "✓") : null, v.name || v.id],
          () => varianteWaehlen(v.id));
        k.setAttribute("aria-pressed", String(an));
        k.dataset.variante = v.id;
        return k;
      }));
      const ziele = varianten.length < 2 ? [] : varianten.map((v) => [v.name || v.id, zieleText(v.id)]).filter(([, z]) => z);
      variantenZiele.textContent = ziele.map(([name, z]) => t("variante_ziele", { name, ziele: z })).join(" · ");
      variantenZiele.hidden = !ziele.length;
    }

    /** Ziele mit Nummer, die Du in einer Variante anlaeuft, in ihrer Reihenfolge ("Siegel 1 und 4"); leer ohne. */
    function zieleText(variante) {
      const treffer = [];
      for (const a of szene.akteure || []) {
        if (!a.zeige_weg || !Array.isArray(a.weg) || !SzeneZeit.inVariante(a, variante)) continue;
        for (const w of a.weg) {
          const q = proj.ort([w.x, w.y]);
          const n = q ? nummern.find((x) => Math.hypot(x.x - q.x, x.y - q.y) < ZIEL_ABSTAND) : null;
          if (n && !treffer.includes(n)) treffer.push(n);
        }
      }
      const und = new Intl.ListFormat(App.sprache(), { type: "conjunction" });
      return [...new Set(treffer.map((n) => n.wort))]
        .map((wort) => `${wort} ${und.format(treffer.filter((n) => n.wort === wort).map((n) => n.g.dataset.nummer))}`.trim()).join(", ");
    }

    /** Knopf "Quellen" mit der Liste aus Python (was, Quelle, Titel); leer ohne Belege. */
    function quellenZeichnen(belege) {
      const liste = (Array.isArray(belege) ? belege : []).filter((b) => b && typeof b === "object");
      if (!liste.length) return el("span");
      return mit("details", "aufklapp sz-quellen", el("summary", "", t("quellen")),
        mit("ul", "gd-liste-punkte", ...liste.map((b) => mit("li", "", el("b", "", String(b.was ?? "")), el("span", "gd-quelle", ` ${String(b.titel ?? b.quelle ?? "")}`)))));
    }

    /* ------------------------------------------------------------ je Bild */

    /** Transform einer inneren Gruppe: um ihre Mitte q0 auf den Faktor s skalieren. */
    const skaliert = (q, s) => `translate(${q.x} ${q.y}) scale(${s}) translate(${-q.x} ${-q.y})`;

    /**
     * Muster einer wachsenden Flaeche bleiben in Bildschirmpixeln gleich fein: je Teil eine Kopie des Musters, deren
     * patternTransform die Skalierung der inneren Gruppe aufhebt.
     */
    function eigeneMuster(k) {
      const kopien = new Map();
      for (const e of k.innen.flatMap((g) => [...g.querySelectorAll("[fill^='url(#']")])) {
        const id = /^url\(#(.+)\)$/.exec(e.getAttribute("fill"))?.[1];
        const quelle = id && svg.getElementById(id);
        if (!quelle || quelle.tagName !== "pattern") continue;
        if (!kopien.has(id)) {
          const kopie = quelle.cloneNode(true);
          kopie.id = `${id}-${k.teil.id}`;
          quelle.after(kopie);
          kopien.set(id, { e: kopie, basis: quelle.getAttribute("patternTransform") || "" });
        }
        e.setAttribute("fill", `url(#${kopien.get(id).e.id})`);
      }
      return [...kopien.values()];
    }

    /** Muster eines Teils zur Groesse s (Faktor der inneren Gruppe): die Kachel schrumpft um 1/s um die Mitte. */
    function musterSetzen(k, s) {
      if (k.musterS === s) return;
      k.musterS = s;
      for (const m of k.muster) m.e.setAttribute("patternTransform", `${s === 1 ? "" : skaliert(k.q0, 1 / s)} ${m.basis}`.trim());
    }

    /** Gruppe eines Teils an seine Lage schieben; sein Name zusaetzlich um `versatz` (andere Seite der Figur). */
    function verschieben(k, g) {
      const [dx, dy] = k.namen.includes(g) ? [k.lage[0] + k.versatz[0], k.lage[1] + k.versatz[1]] : k.lage;
      g.setAttribute("transform", `translate(${Math.round(dx * 100) / 100} ${Math.round(dy * 100) / 100})`);
    }

    function teilSetzen(k, sichtbar, x, y, r, fuell, ende = null, richtung = null, offen = [], luecke = 0) {
      const q = sichtbar && k.q0 ? proj.ort([x, y]) : null;
      const zeigen = Boolean(q);
      if (zeigen) k.lage = [Math.round((q.x - k.q0.x) * 100) / 100, Math.round((q.y - k.q0.y) * 100) / 100];
      const s = zeigen && k.r0 && typeof r === "number" ? Math.round((r / k.r0) * 1e4) / 1e4 : 1;
      const f = zeigen && typeof fuell === "number" ? Math.round(fuell * 1e4) / 1e4 : null;
      const e = zeigen && k.ende0 && ende ? proj.ort([ende.x, ende.y]) : null;
      // Ende einer Linie in der Lage der verschobenen Gruppe: Faden, Strahl und Kegel legt der Player je Bild neu.
      const e1 = e ? { x: e.x - q.x + k.q0.x, y: e.y - q.y + k.q0.y } : null;
      const faden = e1 && k.faden.length ? ArenaTeile.fadenPfad(k.q0, e1, luecke, k.teil.objekt.bahn) : "";
      const umriss = zeigen && k.umriss ? umrissPfade(k, e1, r, f, richtung, offen) : null;
      // Innere Gruppe: Groesse und Zusatz einer Figur in einer Transformation, sonst loescht ein Schritt den Hub, der
      // nur bei geaendertem Wert neu kam.
      const innen = [s === 1 ? "" : skaliert(k.q0, s), k.zusatz || ""].filter(Boolean).join(" ");
      const schluessel = `${zeigen}|${k.lage}|${k.versatz}|${innen}|${f}|${faden}|${umriss && umriss.join("|")}`;
      if (schluessel === k.zuletzt) return;
      k.zuletzt = schluessel;
      for (const g of k.gruppen) {
        if (k.zeigt !== zeigen) g.style.display = zeigen ? "" : "none";
        if (zeigen) verschieben(k, g);
      }
      k.zeigt = zeigen;
      if (!zeigen) return;
      if (!k.umriss && !k.ende0) for (const g of k.innen) g.setAttribute("transform", innen);
      if (k.muster.length) musterSetzen(k, s);
      if (e1) for (const pfad of k.faden) pfad.setAttribute("d", faden);
      if (umriss && k.umriss.kugeln) {
        k.umriss.kugeln.forEach((e, i) => {
          const [x, y] = umriss[i].split(" ");
          e.setAttribute("cx", x);
          e.setAttribute("cy", y);
        });
      } else if (umriss) {
        for (const pfad of k.umriss.pfade) pfad.setAttribute("d", umriss[pfad.classList.contains("telegraph-rand") ? 0 : pfad.classList.contains("feuerkern") ? 3 : 1] ?? umriss[0]);
        for (const pfad of k.umriss.dreh) pfad.setAttribute("d", umriss[2] || "");
      }
      // Laden: Der innere Kern waechst ueber seinen Radius, nicht ueber transform, weil guide.css am Kern
      // transform-origin fuer die Animation setzt. Ein Ring fuellt sich vom Innen- zum Aussenradius.
      for (const kern of k.kern) {
        if (kern.ring) kern.e.setAttribute("d", ArenaTeile.ringKernPfad(k.q0, ...kern.ring, f ?? 0.6));
        else kern.e.setAttribute("r", f === null ? kern.r : Math.round((kern.r * f * 1e4) / 0.6) / 1e4);
      }
    }

    /**
     * Umriss eines Kegels oder Strahls zur Zeit: [Rand, Fuellung] als `d`. Ein laufender Strahl fuellt nur den Anteil
     * f, `offen` laesst Randenden an Nachbarstuecken frei. Geschosse: je Punkt "x y". Ohne Ende oder Werte null.
     */
    function umrissPfade(k, e1, r, f, richtung, offen = []) {
      if (k.umriss.welle) {
        if (typeof r !== "number") return null;
        const aussen = proj.laenge(r);
        return [ArenaGrund.kreisPfad(k.q0.x, k.q0.y, aussen) + ArenaGrund.kreisPfad(k.q0.x, k.q0.y, welleInnen(k.umriss.welle, aussen))];
      }
      if (k.teil.art === "strahl") {
        if (!e1) return null;
        const teil = f === null ? null : { x: k.q0.x + (e1.x - k.q0.x) * f, y: k.q0.y + (e1.y - k.q0.y) * f };
        const dreh = k.umriss.dreh.length ? ArenaTeile.strahlDrehPfad(k.q0, e1, k.umriss.halb, k.umriss.sinn) : "";
        return [ArenaTeile.randPfad(k.q0, e1, k.umriss.halb, offen), ArenaTeile.bandPfad(k.q0, teil || e1, k.umriss.halb), dreh, ArenaTeile.bandPfad(k.q0, teil || e1, k.umriss.halb * .27)];
      }
      if (k.umriss.kugeln) {
        if (typeof r !== "number") return null;
        const winkel = ArenaTeile.geschossWinkel(k.umriss.kugeln.length, richtung, k.umriss.breite);
        return winkel.map((w) => ArenaGrund.polar(k.q0.x, k.q0.y, proj.laenge(r), proj.winkel(w)).map((v) => Math.round(v * 100) / 100).join(" "));
      }
      if (typeof r !== "number" || typeof richtung !== "number" || typeof k.umriss.breite !== "number") return null;
      const w = proj.winkel(richtung);
      // Innenradius waechst wie beim Ring im selben Verhaeltnis wie r (szene_pruefen._getroffen).
      const o = k.teil.objekt;
      const innen = typeof o.r_innen === "number" && typeof o.r === "number" && o.r > 0 ? proj.laenge((o.r_innen * r) / o.r) : 0;
      const kante = w + (k.umriss.sinn * k.umriss.breite) / 2;
      const dreh = k.umriss.dreh.length ? ArenaTeile.drehPfeilPfad(k.q0, proj.laenge(r), kante, k.umriss.sinn) : "";
      return [ArenaGrund.kegelPfad(k.q0.x, k.q0.y, proj.laenge(r), w - k.umriss.breite / 2, w + k.umriss.breite / 2, innen), undefined, dreh];
    }

    /** Breakbar eines Akteurs: Fuellung 1 bis 0 als Breite (links fest), ohne Wert ausgeblendet. */
    function balkenSetzen(k, fuell) {
      for (const b of k.balken) {
        const wert = typeof fuell === "number" ? Math.round(Math.max(0, Math.min(1, fuell)) * 1e4) / 1e4 : null;
        if (wert === b.zuletzt) continue;
        b.zuletzt = wert;
        b.e.style.display = wert === null ? "none" : "";
        if (wert !== null) b.f.setAttribute("width", Math.round(b.breite * wert * 100) / 100);
      }
    }

    /**
     * Blickpfeil in Richtung `a.blick` (Grad in der Welt) drehen, ohne Richtung ausgeblendet. Die Blicklinie liegt in
     * der Pfeil-Ebene, damit der Kasten der Figur klein bleibt.
     */
    function blickSetzen(k, a) {
      const w = a.blick;
      let linie = "";
      for (const b of k.blick) {
        const wert = typeof w === "number" && k.q0 ? Math.round((w - b.w0) * 10) / 10 : null;
        if (wert !== b.zuletzt) {
          b.zuletzt = wert;
          b.e.style.display = wert === null ? "none" : "";
          if (wert !== null) b.e.setAttribute("transform", `rotate(${-wert} ${k.q0.x} ${k.q0.y})`);
        }
        const q = wert !== null && typeof a.blick_weite === "number" ? proj.ort([a.x, a.y]) : null;
        const ende = q ? proj.laenge(a.blick_weite) - BLICK_ZIEL_ABSTAND : 0;
        if (q && ende > b.spitze + 1) {
          const [p0, p1] = [b.spitze, ende].map((r) => ArenaGrund.polar(q.x, q.y, r, proj.winkel(w)).map((v) => Math.round(v * 100) / 100).join(" "));
          linie = `M${p0}L${p1}`;
        }
      }
      if (!k.blickLinie && linie) {
        k.blickLinie = ArenaGrund.el("path", { class: "blick-linie", "data-szene-blick": k.teil.id });
        svg.querySelector('[data-ebene="pfeile"]').append(k.blickLinie);
      }
      if (k.blickLinie && k.blickLinie.getAttribute("d") !== linie) k.blickLinie.setAttribute("d", linie);
    }

    /** bis und wieder sind bereits ueber die Kampfuhr auf die Szene abgebildet. */
    function freiBei(f, t) {
      return SzeneZeit.inVariante(f, lage.variante) && t >= f.bis && (f.wieder == null || t < f.wieder);
    }

    function freistellen(z) {
      for (const f of freistellungen) {
        const r = freiBei(f, z.t) ? proj.laenge(z.flaechen[f.id].r) : 0;
        for (const { kreis } of masken.get(f.id) || []) {
          if (kreis.getAttribute("r") !== String(r)) kreis.setAttribute("r", r);
        }
      }
      for (const h of haken) {
        const frei = h.ausloeser.some((f) => freiBei(f, z.t));
        if (h.frei === frei) continue;
        h.frei = frei;
        h.zeichen.setAttribute("opacity", frei ? 1 : 0);
        h.bild.setAttribute("opacity", frei ? .48 : 1);
      }
    }

    // Der Impuls sitzt hinter der Figur und weist in Stossrichtung, auch ohne Wegvorschau.
    const stoesse = [];
    for (const a of szene.akteure) {
      a.weg.forEach((p, i) => {
        if (!i || p.art !== "stoss") return;
        const vor = a.weg[i - 1];
        const start = proj.ort([vor.x, vor.y]), ziel = proj.ort([p.x, p.y]);
        if (!start || !ziel) return;
        const grad = Math.atan2(ziel.y - start.y, ziel.x - start.x) * 180 / Math.PI;
        const e = ArenaGrund.el("path", { class: "stoss-impuls", d: "M-9 -2.4L-6.6 0 -9 2.4M-6 -2.4L-3.6 0 -6 2.4" });
        svg.querySelector('[data-ebene="pfeile"]').append(e);
        stoesse.push({ e, grad, id: a.id, von: vor.t, bis: p.t });
      });
    }

    const fenster = [...svg.querySelectorAll("[data-fenster]")].map((e) => [e, JSON.parse(e.dataset.fenster)]);
    const formzeiten = [...svg.querySelectorAll("[data-form-zeit]")].map((g) => {
      const form = arena.formen[g.dataset.formZeit];
      const folgen = [form, ...(form.kacheln || [])].map((teil, i) => ({
        folge: teil.zustaende || [], bilder: [...g.querySelectorAll(`[data-folge="${i}"] > [data-zustand]`)]
      }));
      const titel = [...svg.querySelectorAll("[data-form-titel]")].filter((t) => t.dataset.formTitel === g.dataset.formZeit);
      return { g, form, folgen, titel };
    });
    const imFenster = (zeit, f) => zeit >= (f?.von ?? 0) && zeit < (f?.bis ?? Infinity);
    // Kampfzeit der Form-Zustaende: fest mit dem Feld `zustand` der Zeitachse (szene.py `zustand_fest`), sonst die laufende.
    const zustandsZeit = (zeit) => (typeof szene.zustand_fest === "number" ? szene.zustand_fest : zeit);
    // Zeichen der Karte: alle Schluessel an Elementen und die im Bild mit ihren Zeitfenstern (`kartenMessen`, beim Start).
    const kartenAlle = new Set([...svg.querySelectorAll("[data-karte]")].flatMap((e) => e.dataset.karte.split("|")));
    let kartenImBild = new Map();

    // Zuletzt gesetzte Deckkraft je Element: Geschrieben wird nur eine Aenderung, sonst ueber 100 Attribute je Bild.
    const deckkraft = new WeakMap();
    function deckkraftSetzen(e, wert) {
      if (deckkraft.get(e) === wert) return;
      deckkraft.set(e, wert);
      e.setAttribute("opacity", wert);
      // Unsichtbar heisst auch: kein Fokus, keine Maus, nicht vorgelesen.
      if (wert) e.removeAttribute("visibility");
      else e.setAttribute("visibility", "hidden");
    }

    function bodenBei(zeit) {
      for (const [e, f] of fenster) deckkraftSetzen(e, imFenster(zeit, f) ? 1 : 0);
      for (const { g, form, folgen, titel } of formzeiten) {
        const sichtbar = imFenster(zeit, form.zeitfenster);
        deckkraftSetzen(g, sichtbar ? 1 : 0);
        folgen.forEach(({ folge, bilder }, index) => {
          const { i, anteil, weg } = SzeneZeit.formBei(folge, zustandsZeit(zeit));
          if (!index) for (const e of titel) deckkraftSetzen(e, sichtbar && !weg ? 1 : 0);
          for (const e of bilder) deckkraftSetzen(e, i === +e.dataset.zustand ? anteil : 0);
        });
      }
    }

    /**
     * Kopfzeichen je Traeger {id, g, y0}. Eine Kopfanzeige desselben Traegers steht darueber (`zeichenOben`), damit
     * Restzeit nicht auf einem Betaeubt-Zeichen liegt.
     */
    const kopfzeichen = new Map();
    for (const k of knoten.values()) {
      const g = k.gruppen.find((x) => x.closest('[data-ebene="koepfe"]'));
      if (!k.teil.objekt?.traeger || typeof k.teil.an !== "string" || !g || !k.q0) continue;
      kopfzeichen.set(k.teil.an, [...(kopfzeichen.get(k.teil.an) || []), { id: k.teil.id, g, y0: k.q0.y }]);
    }
    /**
     * Lage jedes sichtbaren Kopfzeichens im Bild `z` (`kopfPlatz`), einmal je Bild und ohne Layout-Lesen.
     * Hindernisgewichte: Du 8, gesetzte Kopfzeichen 6, Koerper 4, feste Texte 2, Marker und Symbole 1.
     */
    const kopfmarken = [...kopfzeichen.values()].flat().map((x) => knoten.get(x.id)).filter((k) => k.innen.length);
    const versetzt = (b, q, q0) => ({ x: b.x + q.x - q0.x, y: b.y + q.y - q0.y, width: b.width, height: b.height });
    const koerperKasten = (k, z) => {
      const a = z.akteure[k.teil.id];
      const g = k.gruppen.find((e) => e.dataset.koerper);
      if (!a?.sichtbar || !g || !k.q0) return null;
      const [x0, y0, x1, y1] = g.dataset.koerper.split(" ").map(Number);
      return versetzt({ x: x0, y: y0, width: x1 - x0, height: y1 - y0 }, proj.ort([a.x, a.y]), k.q0);
    };
    const kopfTexte = [...svg.querySelectorAll('[data-ebene="texte"] > :not([data-szene], .leitlinie)')];
    const kopfDinge = [...svg.querySelectorAll('[data-ebene="zonen"] > .teil-marker, [data-ebene="objekte"] > .teil:not([data-szene])')];
    // Gemessene Kaesten der Elemente `liste` mit Gewicht w. Messungen sind SVGRect: ihre Werte sind Getter, ein `...`
    // kopierte sie nicht.
    const kaesten = (liste, w) => liste.filter((e) => messungen.has(e)).map((e) => {
      const { x, y, width, height } = messungen.get(e);
      return { x, y, width, height, w };
    });
    const plaetze = new WeakMap();
    function kopfBei(z) {
      if (plaetze.has(z)) return plaetze.get(z);
      const aus = new Map();
      plaetze.set(z, aus);
      const sichtbar = kopfmarken.filter((k) => z.flaechen[k.teil.id]?.sichtbar && messungen.has(k.innen[0]) && k.q0);
      if (!sichtbar.length) return aus;
      const figuren = [...knoten.values()].map((k) => ({ k, b: koerperKasten(k, z) })).filter((x) => x.b);
      const belegt = [...kaesten(kopfTexte, 2), ...kaesten(kopfDinge, 1)];
      for (const k of sichtbar) {
        const f = z.flaechen[k.teil.id];
        const box = versetzt(messungen.get(k.innen[0]), proj.ort([f.x, f.y]), k.q0);
        const traeger = figuren.find((x) => x.k.teil.id === k.teil.an)?.b;
        const hindernisse = [...belegt, ...figuren.map(({ k: andere, b }) =>
          ({ ...b, w: andere.teil.art === "du" && andere.teil.id !== k.teil.an ? 8 : 4, nah: andere.teil.id !== k.teil.an }))];
        const [dx, dy] = traeger ? kopfPlatz(box, traeger, hindernisse, proj) : [0, 0];
        belegt.push({ ...box, x: box.x + dx, y: box.y + dy, w: 6 });
        aus.set(k.teil.id, [Math.round(dx * 100) / 100, Math.round(dy * 100) / 100]);
      }
      return aus;
    }

    /**
     * Versatz eines Sprung- oder Ausweichzeichens an seiner Figur: wie ein Kopfzeichen meidet es fremde Figuren (Du
     * 8, andere 4), feste Texte und Symbole.
     */
    function zeichenVersatz(anzeige, z, x, y) {
      const b = messungen.get(anzeige.e);
      const traeger = koerperKasten(anzeige.k, z);
      if (!b || !traeger) return [0, 0];
      const fremde = [...knoten.values()].filter((k) => k !== anzeige.k).map((k) => ({ k, b: koerperKasten(k, z) }))
        .filter((f) => f.b).map(({ k, b: f }) => ({ ...f, w: k.teil.art === "du" ? 8 : 4, nah: true }));
      const box = { x: x + b.x, y: y + b.y, width: b.width, height: b.height };
      return kopfPlatz(box, traeger, [...fremde, ...kaesten(kopfTexte, 2), ...kaesten(kopfDinge, 1)], proj);
    }

    /** Abstand von der Mitte des Traegers bis zur Oberkante seiner sichtbaren Kopfzeichen im Bild `z` (gemessen beim Start). */
    const zeichenOben = (id, z) => Math.max(0, ...(kopfzeichen.get(id) || []).filter((x) => z.flaechen[x.id]?.sichtbar)
      .map((x) => (messungen.has(x.g) ? x.y0 - messungen.get(x.g).y - (kopfBei(z).get(x.id)?.[1] || 0) : 0)));

    /**
     * Anzeigen entstehen einmal; die Uhr folgt auch bei Raffung. Kasten und Zahl haben Bildschirmmass, die Zahl steht
     * in jeder Arena mit 15 px.
     */
    const anzeigen = [];
    for (const k of knoten.values()) {
      if (!k.q0) continue;
      for (const a of k.teil.objekt?.anzeige || []) {
        const e = ArenaGrund.el("g", { class: `anzeige f-${a.farbe || "weiss"}`, "pointer-events": "none" });
        const aura = ["seele", "flug", "hochgezogen", "ei"].includes(a.art);
        const s = proj.breite / px;
        let balken;
        const zeichen = ["springen", "ausweichen"].includes(a.art);
        let zahl = null;
        let spur = null;
        if (zeichen) {
          // Sprung und Ausweichen: Folge-Zeichen ueber dem Kopf und eine Spur an der Figur in Laufrichtung, sonst sah
          // man im Standbild kaum etwas.
          e.append(...ArenaTeile.kopfzeichen(a.art));
          spur = ArenaGrund.el("g", { class: "anzeige-spur", "pointer-events": "none" }, ...ArenaTeile.bewegungsSpur(a.art, ...laufRichtung(k, a)));
          svg.querySelector('[data-ebene="koepfe"]').append(spur);
        } else if (aura) {
          e.append(ArenaGrund.el("ellipse", { rx: 3.4, ry: 4.4, class: "aura-hof", "stroke-width": .33 }),
            ArenaGrund.el("path", { d: a.art === "ei" ? "M-3 -2L0 -3 3 -2" : "M-2 2Q-7 0 -7 -3L-2 -1M2 2Q7 0 7 -3L2 -1M-2 3L0 6 2 3", class: "aura-zeichen" }));
        } else {
          e.append(ArenaGrund.el("rect", { x: -19, y: -11, width: 38, height: 22, rx: 7, class: "anzeige-kasten", stroke: "var(--f)" }));
          if (a.art !== "stapel" || a.maximum) {
            balken = ArenaGrund.el("path", { d: a.art === "laden" ? "M-15 0H15" : "M-15 8H15",
              stroke: "var(--f)", "stroke-width": a.art === "laden" ? 5 : 2 });
            e.append(balken);
          }
          if (a.art !== "laden") {
            zahl = ArenaGrund.el("text", { "text-anchor": "middle", y: 5, "font-size": 15, class: "anzeige-zahl",
              "font-weight": a.art === "stapel" ? 700 : null });
            e.append(zahl);
          }
        }
        svg.querySelector('[data-ebene="koepfe"]').append(e);
        anzeigen.push({ a, e, k, s, aura, balken, zeichen, zahl, spur, kopf: zeichen ? kopfUeber(k) : 0 });
      }
    }

    /**
     * Laufrichtung einer Figur waehrend einer Anzeige (Einheitsvektor im Bild, von `von` bis `bis` ihres Wegs); steht sie
     * still, nach rechts.
     */
    function laufRichtung(k, a) {
      const [p0, p1] = [a.von, a.bis].map((t) => SzeneZeit.position(k.teil.weg, t ?? 0));
      const [q0, q1] = [p0, p1].map((p) => p && proj.ort([p.x, p.y]));
      const [dx, dy] = q0 && q1 ? [q1.x - q0.x, q1.y - q0.y] : [0, 0];
      const n = Math.hypot(dx, dy);
      return n > .5 ? [dx / n, dy / n] : [1, 0];
    }

    /** Hoehe eines Kopfzeichens ueber der Mitte der Figur `k` (Oberkante ihres Koerpers plus Abstand, wie die Engine). */
    function kopfUeber(k) {
      const g = k.gruppen.find((e) => e.dataset.koerper);
      const oben = g && k.q0 ? k.q0.y - Number(g.dataset.koerper.split(" ")[1]) : 0;
      return Math.max(6, oben + ArenaTeile.KOPF_ABSTAND);
    }

    /**
     * Ort einer Anzeige im Bild `z`: Punkt ueber der Figur, Fuss, Streckung m, Anteil t, Hub und Restzeit in ms;
     * null, solange sie nicht zu sehen ist.
     */
    function anzeigeOrt(anzeige, z) {
      const { a, k, s, aura, zeichen } = anzeige;
      const figur = z.akteure[k.teil.id];
      const stand = figur?.sichtbar && SzeneZeit.anzeigeBei(a, szene, z, lage.variante);
      const q = stand && proj.ort([figur.x, figur.y]);
      if (!q) return null;
      const { t } = stand;
      const hub = a.art === "hochgezogen" ? 4 * Math.min(1, t * 3) : a.art === "springen" ? 2 * Math.sin(t * Math.PI) : 0;
      // Ein Kasten steht ueber einem sichtbaren Kopfzeichen desselben Traegers und ueber den Kaesten, die er schon
      // zeigt, damit sich Restzeit und Stapel nicht verdecken.
      const darunter = aura || zeichen ? 0 : anzeigen.slice(0, anzeigen.indexOf(anzeige)).filter((x) =>
        x.k === k && !x.aura && !x.zeichen && SzeneZeit.anzeigeBei(x.a, szene, z, lage.variante)).length;
      const kastenY = Math.min(q.y - 4 - 13 * s, q.y - zeichenOben(k.teil.id, z) - 12 * s) - darunter * 24 * s;
      // Sprung- und Ausweichzeichen in Kopfhoehe wie ein Folge-Zeichen, ueber einem sichtbaren Kopfzeichen desselben Traegers.
      const zeichenY = Math.min(q.y - anzeige.kopf, q.y - zeichenOben(k.teil.id, z) - ArenaTeile.KOPF_ABSTAND) - hub;
      const y = aura ? q.y - hub : zeichen ? zeichenY : kastenY;
      const [dx, dy] = zeichen ? zeichenVersatz(anzeige, z, q.x, y) : [0, 0];
      return { x: q.x + dx, y: y + dy, fuss: q.x, boden: q.y, m: aura || zeichen ? 1 : s, hub, ...stand };
    }

    function anzeigenBei(z) {
      for (const anzeige of anzeigen) {
        const { a, e, k, balken, zahl, spur } = anzeige;
        const ort = anzeigeOrt(anzeige, z);
        // Ausgeblendet statt durchsichtig: Eine Anzeige ausserhalb ihrer Zeit hat so keinen Kasten im Bild,
        // durchsichtige zaehlten in den Pruefungen mit.
        e.setAttribute("display", ort ? "inline" : "none");
        spur?.setAttribute("display", ort ? "inline" : "none");
        if (!ort) continue;
        spur?.setAttribute("transform", `translate(${ort.fuss} ${ort.boden})`);
        k.hub = Math.max(k.hub, ort.hub);
        if (zahl && zahl.textContent !== String(ort.wert)) zahl.textContent = String(ort.wert);
        if (anzeige.ton !== ort.ton) {
          e.setAttribute("class", `anzeige f-${ort.ton}`);
          anzeige.ton = ort.ton;
        }
        e.setAttribute("transform", `translate(${ort.x} ${ort.y}) scale(${ort.m})`);
        if (balken) {
          const anteil = a.art === "stapel" ? ort.wert / a.maximum : a.art === "laden" ? ort.t : 1 - ort.t;
          balken.setAttribute("transform", `translate(-15 0) scale(${anteil} 1) translate(15 0)`);
        }
      }
    }

    /**
     * Zusatz zur inneren Gruppe einer Figur zur Zeit: Sturz (sie wird bis auf 30 % kleiner) und Hub einer Anzeige
     * (`k.hub`, hochgezogen oder Sprung, aus `anzeigenBei`); leer ohne beides.
     */
    function figurZusatz(k, jetzt) {
      const teile = [];
      if (k.teil.weg.some((p) => p.art === "sturz")) {
        const i = k.teil.weg.findIndex((p) => p.art === "sturz" && p.t >= jetzt);
        const vor = k.teil.weg[i - 1];
        const t = vor && jetzt >= vor.t ? (jetzt - vor.t) / (k.teil.weg[i].t - vor.t) :
          k.teil.weg.at(-1).art === "sturz" && jetzt >= k.teil.weg.at(-1).t ? 1 : 0;
        if (t) teile.push(skaliert(k.q0, Math.round((1 - .7 * t) * 1e4) / 1e4));
      }
      if (k.hub) teile.push(`translate(0 ${-Math.round(k.hub * 100) / 100})`);
      return teile.join(" ");
    }

    function zeichnenBei(jetzt) {
      const z = SzeneZeit.zustand(szene, jetzt, lage.variante);
      bodenBei(z.uhr_ms);
      for (const { e, grad, id, von, bis } of stoesse) {
        const a = z.akteure[id];
        const q = a.sichtbar && jetzt >= von && jetzt < bis && proj.ort([a.x, a.y]);
        e.setAttribute("display", q ? "inline" : "none");
        if (q) e.setAttribute("transform", `translate(${q.x} ${q.y}) rotate(${grad})`);
      }
      for (const { k } of anzeigen) k.hub = 0;
      anzeigenBei(z);
      const gewarnt = new Set();
      for (const [id, a] of Object.entries(z.akteure)) {
        const k = knoten.get(id);
        if (a.sichtbar && k?.raute) {
          const ort = proj.ort([a.x, a.y]);
          const nah = (n) => n && Math.hypot(n.x - ort.x, n.y - ort.y) < 2.4;
          const belegt = !!ort && (nummern.some(nah) || gegenstaende.some((o) => {
            const p = z.akteure[o.id];
            return p.sichtbar && nah(proj.ort([p.x, p.y]));
          }));
          if (k.gemeinsam !== belegt) {
            k.gemeinsam = belegt;
            k.raute.setAttribute("transform", belegt ? "translate(-3.35 0) scale(.8)" : "");
            k.ring.setAttribute("r", belegt ? 3.35 : 2);
            k.grund.setAttribute("opacity", belegt ? 0 : 1);
          }
        }
        if (k) {
          k.zusatz = figurZusatz(k, jetzt);
          teilSetzen(k, a.sichtbar, a.x, a.y, null, null);
          balkenSetzen(k, a.breakbar);
          blickSetzen(k, a);
        }
      }
      if (freistellungen.length) freistellen(z);
      for (const [id, f] of Object.entries(z.flaechen)) {
        if (masken.has(id)) continue;
        const k = knoten.get(id);
        if (k) {
          const r = k.rMin && typeof f.r === "number" ? Math.max(f.r, k.rMin) : f.r;
          teilSetzen(k, f.sichtbar, f.x, f.y, r, f.fuellung, f.ende, f.richtung, f.offen, f.luecke);
          // Kopfzeichen: Versatz je Bild (`kopfBei`), auch zurueck auf 0, wenn der Platz ueber dem Kopf wieder frei ist.
          const platz = kopfBei(z).get(id);
          const lage_ = platz && `translate(${platz.join(" ")})`;
          if (lage_) for (const e of k.innen) if (e.getAttribute("transform") !== lage_) e.setAttribute("transform", lage_);
        }
        if (k && f.sichtbar) {
          const o = k.teil.objekt;
          if (k.schild) {
            // Ein Kreis an einer Figur (`an`) zeigt kein Warnschild, sonst wirkten Mitspieler wie Warnschilder. Der
            // Ring sagt "trifft gleich" schon.
            const gruppe = o.warn_gruppe;
            const an = typeof k.teil.an === "string" && knoten.has(k.teil.an);
            k.schild.setAttribute("opacity", an || (gruppe && gewarnt.has(gruppe)) ? 0 : 1);
            if (gruppe) gewarnt.add(gruppe);
          }
          if (k.eis) {
           const fortschritt = f.fuellung ?? 0;
           const hoehe = k.teil.fuellung?.[0][1] === 1 ? fortschritt : 1 - fortschritt;
           k.eis.setAttribute("transform", `translate(0 ${-6 * hoehe})`);
         }
          if (o.farbfolge?.length) {
            const ton = o.farbfolge.findLast((v) => v.t <= jetzt)?.farbe || k.startfarbe;
            if (ton !== k.ton) {
              for (const e of k.farben) e.setAttribute("display", e.dataset.farbton === ton ? "inline" : "none");
              if (k.spitzen) k.spitzen.setAttribute("opacity", ton === o.farbfolge.at(-1).farbe ? 1 : 0);
              k.ton = ton;
            }
          }
        }
        const kreis = giftKreise.get(id);
        const mitte = kreis && f.sichtbar && typeof f.r === "number" ? proj.ort([f.x, f.y]) : null;
        if (kreis) {
          const r = mitte ? Math.round(proj.laenge(f.r) * 100) / 100 : 0;
          if (kreis.getAttribute("r") !== String(r)) kreis.setAttribute("r", r);
          if (mitte) {
            const lage = `translate(${mitte.x - k.q0.x} ${mitte.y - k.q0.y})`;
            if (kreis.getAttribute("transform") !== lage) kreis.setAttribute("transform", lage);
          }
        }
      }
      if (z.schritt !== lage.schritt) schrittGewechselt(z.schritt);
      else legendeBis(jetzt);
      schilderSetzen(z);
      zielSetzen(jetzt);
      const ganz = Math.round(jetzt);
      wurzel.dataset.t = String(ganz);
      fuellung.style.transform = `scaleX(${jetzt / dauer})`;
      const zeittext = mitKampfzeit && typeof z.uhr_ms === "number" ? t("kampfzeit", { zeit: uhrText(z.uhr_ms) }) : "";
      if (uhr.textContent !== zeittext) uhr.textContent = zeittext;
      const s = schritteJetzt().find((x) => x.id === lage.schritt);
      const sprung = s ? SzeneZeit.sprungIm(szene, s.t, jetzt) : null;
      lage.kennzeichen = { raffung: z.raffung, sprung };
      kennzeichenZeigen();
      lupeSetzen(jetzt);
    }

    /**
     * Lupe zur Zeit zeigen: Kopien der Ebenen im jetzigen Stand. Kopien statt `use`, weil CSS-Regeln mit Vorfahren
     * nicht in den Schattenbaum reichen. Ids und `data-szene` fallen weg, Muster bleiben in `defs`.
     */
    function lupeSetzen(jetzt) {
      if (!lupe) return;
      const an = jetzt >= lupe.von && jetzt < lupe.bis;
      if (lupe.an !== an) lupe.g.style.display = an ? "" : "none";
      lupe.an = an;
      if (!an) return;
      lupe.merken(lupe.beobachter.takeRecords());
      lupe.quellen.forEach((quelle, i) => {
        if (!lupe.geaendert.has(quelle)) return;
        const kopie = quelle.cloneNode(true);
        for (const e of [kopie, ...kopie.querySelectorAll("[id], [data-szene]")]) {
          e.removeAttribute("id");
          e.removeAttribute("data-szene");
        }
        if (lupe.kopien[i]) lupe.kopien[i].replaceWith(kopie);
        else lupe.bild.append(kopie);
        lupe.kopien[i] = kopie;
      });
      lupe.geaendert.clear();
    }

    /** "Film 3x schneller" oder "Zeitlupe" nur, solange der Film laeuft (im Standbild stimmt es nicht); sonst ein Zeitsprung. */
    function kennzeichenZeigen() {
      const { raffung, sprung } = lage.kennzeichen;
      const tempo = !raffung ? "" : raffung.faktor < 1 ? t("zeitlupe", { n: App.zahl(Math.round(1 / raffung.faktor)) }) : t("schneller", { n: App.zahl(raffung.faktor) });
      const text = tempo && lage.laeuft ? tempo : sprung ? t("spaeter", { dauer: dauerText(sprung.ms) }) : "";
      if (kennzeichen.textContent !== text) kennzeichen.textContent = text;
      kennzeichen.hidden = !text;
    }

    /**
     * Ziel des Wegs: das Symbol mit Nummer am naechsten Wegpunkt (nach `jetzt`) eines Akteurs mit `zeige_weg` bekommt
     * die Klasse `sz-ziel` (Ring), solange er dorthin unterwegs ist.
     */
    function zielSetzen(jetzt) {
      let neu = null;
      for (const a of szene.akteure || []) {
        if (neu || !a.zeige_weg || !Array.isArray(a.weg) || !SzeneZeit.inVariante(a, lage.variante)) continue;
        const punkt = a.weg.find((w) => w.t > jetzt);
        if (punkt?.art === "sprung") continue;
        const q = punkt ? proj.ort([punkt.x, punkt.y]) : null;
        const treffer = q ? nummern.find((n) => Math.hypot(n.x - q.x, n.y - q.y) < ZIEL_ABSTAND) : null;
        neu = treffer ? treffer.g : null;
      }
      if (neu === ziel_) return;
      if (ziel_) ziel_.classList.remove("sz-ziel");
      if (neu) neu.classList.add("sz-ziel");
      ziel_ = neu;
      wurzel.dataset.ziel = neu ? neu.dataset.nummer : "";
    }

    /** Neuer Schritt: Ansage, Text, Markierung in Liste und Schiene, Wegvorschau aller Akteure mit `zeige_weg`. */
    function schrittGewechselt(id) {
      lage.schritt = id;
      wurzel.dataset.schritt = id || "";
      const reihe = schritteJetzt();
      const s = reihe.find((x) => x.id === id);
      // Eine falsche Variante sagt das Band ueber dem Bild; die Ansage traegt nur den Schritt, sonst stuende "Falsch"
      // doppelt da.
      ansage.textContent = s ? s.ansage || "" : "";
      ansage.hidden = !ansage.textContent;
      schrittText.textContent = s ? s.text || "" : "";
      if (optionen.begriffe) optionen.begriffe(schrittText);
      if (optionen.befehl) optionen.befehl(s ? s.befehl || "" : "");
      const proben = probenIm(s);
      const bahnen = bahnenIm(s);
      stufe = { proben, bahnen, n: 0 };
      legendeBis(lage.t);
      namenLegen(namenProben(s, proben), bahnen);
      for (const k of wurzel.querySelectorAll(".sz-marke")) k.classList.toggle("an", k.dataset.schritt === id);
      for (const k of kasten.querySelectorAll(".sz-schritt")) {
        k.classList.toggle("an", k.dataset.schritt === id);
        k.setAttribute("aria-pressed", String(k.dataset.schritt === id));
      }
      schrittZeigen();
      const { wege, gefahren, flug, mitWeg } = bahnen;
      vorschau.replaceChildren(...flug, ArenaTeile.wegvorschau(wege), ArenaTeile.wegvorschau(gefahren, 6, true));
      // Wessen Weg die Vorschau zeigt (Sichtpruefung: laeuft Du im Schritt, steht sein Weg im Bild).
      vorschau.dataset.akteure = [...mitWeg].join(" ");
      if (optionen.beiAenderung) optionen.beiAenderung(player);
    }

    // Proben und Bahnen des laufenden Schritts fuer `legendeBis`; n: so viele Proben zeigt die Legende gerade.
    let stufe = null;

    /**
     * Legende des Schritts bis zur Zeit t: nur, was seit Schrittbeginn zu sehen war, damit das Standbild nichts
     * nennt, was erst spaeter entsteht. Beim Abspielen wird nur bei neuer Probe neu gesetzt, angehalten immer.
     */
    function legendeBis(t) {
      if (!stufe) return;
      const { proben, bahnen } = stufe;
      const n = Math.max(1, proben.filter((z) => z.t <= t).length);
      if (n === stufe.n && lage.laeuft) return;
      stufe.n = n;
      const bis = proben.slice(0, n);
      if (t > bis.at(-1).t && t <= proben.at(-1).t) bis.push(SzeneZeit.zustand(szene, t, lage.variante));
      legendeZeigen(bis, bahnen);
    }

    /**
     * Hoehe der Legende im Schritt mit den meisten Eintraegen, ueber alle Varianten; danach steht wieder die Legende des
     * jetzigen Schritts da.
     */
    function hoechsteLegende() {
      const jetzt = lage.variante;
      let hoehe = 0;
      for (const v of (szene.varianten || []).length ? szene.varianten.map((x) => x.id) : [jetzt]) {
        lage.variante = v;
        for (const s of schritteJetzt()) {
          legendeZeigen(probenIm(s), bahnenIm(s));
          hoehe = Math.max(hoehe, ergebnis.legende.offsetHeight);
        }
      }
      lage.variante = jetzt;
      if (stufe) stufe.n = 0;
      legendeBis(lage.t);
      return hoehe;
    }

    /**
     * Bahnen der Vorschau im Schritt `s`: Beispielwege und rote Gefahrenbahnen (Bildpunkte je Stueck) der Akteure mit
     * `zeige_weg`, Flugbahnen (fertige Teile) und wessen Weg gezeigt wird.
     */
    function bahnenIm(s) {
      const wege = [], gefahren = [], flug = [], mitWeg = new Set();
      if (!s) return { wege, gefahren, flug, mitWeg };
      const bis = typeof s.bis === "number" ? s.bis : dauer;
      for (const a of szene.akteure || []) {
        if (!SzeneZeit.inVariante(a, lage.variante)) continue;
        if (a.objekt.flugbahn && a.weg[0].t < bis && a.weg.at(-1).t >= s.t) {
          const punkte = a.weg.map((p) => proj.ort([p.x, p.y])).filter(Boolean);
          const ziel = knoten.get(a.objekt.flugziel);
          if (ziel) {
            const ort = SzeneZeit.position(ziel.teil.weg, a.weg.at(-1).t);
            const ende = proj.ort([ort.x, ort.y]);
            if (ende) punkte.splice(1, punkte.length - 1, ende);
          }
          if (punkte.length > 1) flug.push(...ArenaTeile.bahnTeile("M" + punkte.map((p) => `${p.x} ${p.y}`).join("L"), "flug", "gelb"));
        }
        if (!a.zeige_weg) continue;
        for (const { gefahr, weg } of wegTeile(a)) {
          for (const stueck of SzeneZeit.wegStuecke(weg, s.t, bis)) {
            const bild = stueck.map((q) => proj.ort([q.x, q.y])).filter(Boolean);
            if (bild.length < 2) continue;
            (gefahr ? gefahren : wege).push(bild);
            mitWeg.add(a.id);
          }
          // Spruenge und Fluege: Bogen der Flugbahn statt Laufweg (Legende "Flugbahn").
          for (const { von, nach } of SzeneZeit.spruenge(weg, s.t, bis)) {
            const [p0, p1] = [proj.ort([von.x, von.y]), proj.ort([nach.x, nach.y])];
            if (p0 && p1) flug.push(...ArenaTeile.sprungbahn(p0, p1));
          }
        }
      }
      return { wege, gefahren, flug, mitWeg };
    }

    /**
     * Randpfeile: je benanntem Boss ein kleiner Pfeil mit Kopie seines Schilds, versteckt, solange der Boss im Bild
     * steht. In der Ebene pfeile und ohne `data-szene`, damit er nicht als Figur gilt.
     */
    function randpfeileBauen() {
      const ebene = svg.querySelector('[data-ebene="pfeile"]');
      if (!ebene) return [];
      return [...knoten.values()].filter((k) => k.teil.art === "boss" && k.q0 && messungen.has(k.namen[0])).map((k) => {
        const schild = k.namen[0].cloneNode(true);
        for (const name of ["data-szene", "transform", "opacity"]) schild.removeAttribute(name);
        schild.querySelector(":scope > .sz-fuehrung")?.remove();
        const spitze = ArenaGrund.el("path", { class: "randpfeil-spitze" });
        const e = ArenaGrund.el("g", { class: "randpfeil", "data-zu": k.teil.id, display: "none" }, spitze, schild);
        ebene.append(e);
        const schilder = k.gruppen.filter((g) => k.namen.includes(g) || g.classList.contains("leitlinie"));
        return { k, e, spitze, schild, schilder, m: messungen.get(k.namen[0]) };
      });
    }

    /** Gruppen von mindestens zwei Schildern mit gleichem Text (Ura: "Endgröße" an zwei wachsenden Kreisen). */
    function gleicheSchilderSuchen() {
      const nachText = new Map();
      for (const k of knoten.values()) {
        for (const g of k.namen) {
          const text = g.textContent.trim();
          if (text && messungen.has(g)) nachText.set(text, [...(nachText.get(text) || []), { k, g }]);
        }
      }
      return [...nachText.values()].filter((liste) => liste.length > 1);
    }

    /**
     * Schilder im Bild `z`: Steht ein Boss ausserhalb, zeigt ein Randpfeil seinen Namen und sein Schild ist aus. Sich
     * ueberdeckende gleiche Schilder stehen nur einmal. Aus heisst Deckkraft 0.
     */
    function schilderSetzen(z) {
      const aus = new Set();
      const vb = svg.viewBox.baseVal;
      for (const r of randpfeile) {
        const a = z.akteure[r.k.teil.id];
        const q = a?.sichtbar ? proj.ort([a.x, a.y]) : null;
        const draussen = q && (q.x < vb.x || q.y < vb.y || q.x > vb.x + vb.width || q.y > vb.y + vb.height);
        if (!draussen) {
          if (r.e.getAttribute("display") !== "none") r.e.setAttribute("display", "none");
          continue;
        }
        for (const g of r.schilder) aus.add(g);
        // Spitze am Rand (um eine halbe Schildhoehe eingerueckt) auf der Linie von der Bildmitte zum Boss, das Schild
        // dahinter zur Mitte hin, ganz im Bild.
        const h = r.m.height, [bx, by] = [r.m.width / 2, h / 2];
        const [mx, my] = [vb.x + vb.width / 2, vb.y + vb.height / 2];
        const [dx, dy] = [q.x - mx, q.y - my];
        const laenge = Math.hypot(dx, dy) || 1;
        const [ux, uy] = [dx / laenge, dy / laenge];
        const f = Math.min((vb.width / 2 - h / 2) / Math.abs(dx || 1e-9), (vb.height / 2 - h / 2) / Math.abs(dy || 1e-9));
        const [px, py] = [mx + dx * f, my + dy * f];
        const [lx, ly] = [px - ux * h * .9, py - uy * h * .9];
        const zahl = (v) => Math.round(v * 100) / 100;
        r.spitze.setAttribute("d", `M${zahl(px)} ${zahl(py)}L${zahl(lx - uy * h * .45)} ${zahl(ly + ux * h * .45)}`
          + `L${zahl(lx + uy * h * .45)} ${zahl(ly - ux * h * .45)}Z`);
        const abstand = h * .25 + Math.abs(ux) * bx + Math.abs(uy) * by;
        const sx = Math.min(vb.x + vb.width - bx, Math.max(vb.x + bx, lx - ux * abstand));
        const sy = Math.min(vb.y + vb.height - by, Math.max(vb.y + by, ly - uy * abstand));
        r.schild.setAttribute("transform", `translate(${zahl(sx - r.m.x - bx)} ${zahl(sy - r.m.y - by)})`);
        if (r.e.hasAttribute("display")) r.e.removeAttribute("display");
      }
      for (const liste of gleicheSchilder) {
        const gezeigt = [];
        for (const { k, g } of liste) {
          if (!k.zeigt || aus.has(g)) continue;
          const m = messungen.get(g);
          const [dx, dy] = [k.lage[0] + k.versatz[0], k.lage[1] + k.versatz[1]];
          const b = { x0: m.x + dx, y0: m.y + dy, x1: m.x + m.width + dx, y1: m.y + m.height + dy };
          if (gezeigt.some((h) => b.x0 < h.x1 && h.x0 < b.x1 && b.y0 < h.y1 && h.y0 < b.y1)) aus.add(g);
          else gezeigt.push(b);
        }
      }
      for (const g of [...randpfeile.flatMap((r) => r.schilder), ...gleicheSchilder.flat().map((x) => x.g)]) {
        if (aus.has(g)) {
          if (g.getAttribute("opacity") !== "0") g.setAttribute("opacity", 0);
        } else if (g.hasAttribute("opacity")) g.removeAttribute("opacity");
      }
    }

    /**
     * Zustaende ueber den Schritt `s` im Takt PROBEN_TAKT (ohne Schritt: ganze Szene). Der Schritt endet vor dem
     * naechsten, sonst stuende dessen Rueckstoss schon in der Legende.
     */
    function probenIm(s) {
      const [von, bis] = s ? [s.t, typeof s.bis === "number" ? s.bis : dauer] : [0, dauer];
      const ende = bis < dauer ? Math.max(von, bis - 1) : bis;
      const n = Math.min(PROBEN_MAX, Math.max(2, Math.ceil((ende - von) / PROBEN_TAKT) + 1));
      return Array.from({ length: n }, (_, i) => SzeneZeit.zustand(szene, von + ((ende - von) * i) / (n - 1), lage.variante));
    }

    /**
     * Zeichen der Karte (`data-karte`) im Bild: je Schluessel die Zeitfenster seiner Elemente, die im Ausschnitt
     * liegen (null: immer da). Einmal beim Einbauen gemessen, der Ausschnitt bleibt gleich.
     */
    function kartenMessen() {
      const v = svg.viewBox.baseVal;
      const wurzelCtm = svg.getScreenCTM();
      // Element-Koordinaten -> Bild-Koordinaten der Skizze (viewBox); getCTM allein enthielte die Streckung aufs Fenster.
      const inBild = (x) => (wurzelCtm && x.getScreenCTM() ? wurzelCtm.inverse().multiply(x.getScreenCTM()) : null);
      const drin = (m, x, y) => {
        const q = new DOMPoint(x, y).matrixTransform(m);
        return q.x >= v.x && q.x <= v.x + v.width && q.y >= v.y && q.y <= v.y + v.height;
      };
      const imBild = (e) => {
        const m = inBild(e);
        if (!m) return false;
        if (e.dataset.karte.split("|").every((k) => k.startsWith("rand:"))) {
          return [e, ...e.querySelectorAll("*")].some((x) => typeof x.getTotalLength === "function"
            && Array.from({ length: 41 }, (_, i) => x.getPointAtLength((x.getTotalLength() * i) / 40))
              .some((q) => drin(inBild(x) || m, q.x, q.y)));
        }
        const b = e.getBBox();
        const ecken = [[b.x, b.y], [b.x + b.width, b.y], [b.x, b.y + b.height], [b.x + b.width, b.y + b.height]]
          .map(([x, y]) => new DOMPoint(x, y).matrixTransform(m));
        const [xs, ys] = [ecken.map((q) => q.x), ecken.map((q) => q.y)];
        return Math.max(...xs) >= v.x && Math.min(...xs) <= v.x + v.width && Math.max(...ys) >= v.y && Math.min(...ys) <= v.y + v.height;
      };
      const aus = new Map();
      for (const e of svg.querySelectorAll("[data-karte]")) {
        if (!imBild(e)) continue;
        const form = e.closest("[data-form-zeit]");
        const fenster = form ? arena.formen[form.dataset.formZeit]?.zeitfenster || null : null;
        for (const k of e.dataset.karte.split("|")) aus.set(k, [...(aus.get(k) || []), fenster]);
      }
      return aus;
    }

    /**
     * Legende des Schritts: nur, was im Schritt zu sehen ist (Szenenteile in den `proben`, Karten-Formen, Bahnen).
     * Die Hoehe haelt `min-height`, damit die Bedienleiste beim Schrittwechsel nicht springt.
     */
    function legendeZeigen(proben, bahnen) {
      const kampf = proben.map((z) => z.uhr_ms).filter((x) => typeof x === "number");
      const imSchritt = (f) => !f || kampf.some((x) => imFenster(x, f));
      const karte = new Set([...kartenImBild].filter(([, fenster]) => fenster.some(imSchritt)).map(([k]) => k));
      // Ein Zeichen ohne Element auf der Karte (Ausschnitt) bleibt stehen.
      for (const li of ergebnis.legende.querySelectorAll(".legende-karte li")) {
        li.hidden = kartenAlle.has(li.dataset.legende) && !karte.has(li.dataset.legende);
      }
      for (const [schluessel, liste] of [["wegvorschau", bahnen.wege], ["gefahrenbahn", bahnen.gefahren], ["flugbahn", bahnen.flug]]) {
        const li = ergebnis.legende.querySelector(`[data-legende="${schluessel}"]`);
        if (li) li.hidden = !liste.length;
      }
      const zustaende = new Set();
      for (const { form, folgen } of formzeiten) {
        for (const { folge, bilder } of folgen) {
          for (const x of kampf) {
            if (!imFenster(x, form.zeitfenster)) continue;
            const { i, anteil } = SzeneZeit.formBei(folge, zustandsZeit(x));
            for (const e of bilder) if (e.dataset.legende && anteil > 0 && i === +e.dataset.zustand) zustaende.add(e.dataset.legende);
          }
        }
      }
      for (const li of ergebnis.legende.querySelectorAll('li[data-legende^="zustand:"]')) li.hidden = !zustaende.has(li.dataset.legende);
      const sichtbar = new Set();
      // Die Breakbar steht in der Legende nur, solange ein Balken zu sehen ist, nicht schon mit seiner Figur.
      const balken = new Set();
      const gefressen = ergebnis.legende.querySelector('[data-legende="gefressen"]');
      if (gefressen) gefressen.hidden = !haken.some((h) => h.ausloeser.some((f) =>
        freiBei(f, proben[0].t) || (f.bis > proben[0].t && f.bis < proben.at(-1).t && freiBei(f, f.bis))));
      // Farbe je Flaeche mit Farbwechsel ("id:farbe"), wie der Player sie zeichnet: Eintraege einer Stufe (`data-farbton`).
      const farbig = new Set();
      for (const z of proben) {
        for (const teile of [z.akteure, z.flaechen]) for (const [id, x] of Object.entries(teile)) if (x.sichtbar) sichtbar.add(id);
        for (const [id, a] of Object.entries(z.akteure)) if (typeof a.breakbar === "number") balken.add(id);
        for (const [id, f] of Object.entries(z.flaechen)) {
          const k = knoten.get(id);
          const folge = k?.teil.objekt?.farbfolge;
          if (f.sichtbar && folge?.length) farbig.add(`${id}:${folge.findLast((v) => v.t <= z.t)?.farbe || k.startfarbe}`);
        }
      }
      const zeigt = (li, id) => {
        if (!li.dataset.farbton || !knoten.get(id)?.teil.objekt?.farbfolge?.length) return sichtbar.has(id);
        return farbig.has(`${id}:${li.dataset.farbton}`);
      };
      for (const pille of ergebnis.legende.querySelectorAll(".legende-pillen > [data-teile]")) {
        pille.hidden = !pille.dataset.teile.split(" ").some((id) => sichtbar.has(id));
      }
      for (const li of ergebnis.legende.querySelectorAll("li[data-teile]")) {
        const da = li.dataset.legende === "breakbar" ? (id) => balken.has(id) : (id) => zeigt(li, id);
        li.hidden = !li.dataset.teile.split(" ").some(da) && !karte.has(li.dataset.karte);
        if (li.dataset.legende === "pfeil:stoss") li.hidden = !li.dataset.teile.split(" ").some((id) =>
          sichtbar.has(id) && (knoten.get(id)?.teil.art === "pfeil" || stoesse.some((s) =>
            s.id === id && s.von <= proben.at(-1).t && s.bis > proben[0].t)));
        if (li.dataset.legende.startsWith("anzeige:")) li.hidden = !anzeigen.some(({ a, k }) =>
          `anzeige:${a.legende}` === li.dataset.legende && SzeneZeit.inVariante(a, lage.variante) && proben.some((z) => z.akteure[k.teil.id]?.sichtbar && imFenster(z.t, a)));
      }
      for (const zeile of ergebnis.legende.querySelectorAll(".legende-zeile")) zeile.hidden = ![...zeile.querySelectorAll("li")].some((li) => !li.hidden);
    }

    /**
     * Bilder fuer `namenLegen` mit Gewicht: im Standbild nur das gezeigte, sonst alle `proben` des Schritts. `stand`
     * markiert das Standbild; nur dort ist ein Name nahe einer fremden Figur ein Fehler.
     */
    function namenProben(s, proben) {
      const jetzt = (t) => SzeneZeit.zustand(szene, t, lage.variante);
      if (lage.standbild) return [{ z: jetzt(lage.t), w: 1, stand: true }];
      const aus = proben.map((z) => ({ z, w: 1, stand: false }));
      if (s && typeof s.bild === "number") aus.push({ z: jetzt(s.bild), w: Math.max(1, proben.length), stand: true });
      return aus;
    }

    /**
     * Legt die Namen der Akteure ("Du", Bossname) so, dass sie in den gewichteten Bildern am wenigsten Text,
     * Flaechen, Breakbar, Blickkreis, andere Namen und Bildrand beruehren. Nie auf Du, fremder Figur oder
     * Folge-Marke. Direkt daneben ohne Leitlinie; ohne Layout bleibt alles wie von der Engine gesetzt.
     */
    function namenLegen(proben, bahnen = null) {
      if (!wurzel.isConnected) return;
      const masse = (e) => messungen.get(e) || { x: 0, y: 0, width: 0, height: 0 };
      const kasten = (b) => ({ x0: b.x, y0: b.y, x1: b.x + b.width, y1: b.y + b.height });
      const huelle = (boxen) => ({ x0: Math.min(...boxen.map((b) => b.x0)), y0: Math.min(...boxen.map((b) => b.y0)), x1: Math.max(...boxen.map((b) => b.x1)), y1: Math.max(...boxen.map((b) => b.y1)) });
      // Die Pruefung misst nur die Schrift (ohne Pille und Hof): `s` ist der Kasten der Texte eines Teils, fuer die Fehler
      // des Standbilds. Ohne Schrift (Fahne) null.
      const schieben = (b, dx, dy) => b && { x0: b.x0 + dx, y0: b.y0 + dy, x1: b.x1 + dx, y1: b.y1 + dy };
      const schrift = (gruppen) => {
        const t = gruppen.flatMap((g) => (g.tagName === "text" ? [g] : [...g.querySelectorAll("text")]));
        return t.length ? huelle(t.map((e) => kasten(masse(e)))) : null;
      };
      const feste = [...svg.querySelectorAll('[data-ebene="texte"] > :not([data-szene], .leitlinie)')].map((e) => ({ ...kasten(masse(e)), s: schrift([e]) }));
      // Feste Objekte ohne Schrift (Pilze, Symbole): das undurchsichtige Namensschild soll sie nicht verdecken.
      const dinge = [...svg.querySelectorAll('[data-ebene="objekte"] > .teil:not([data-szene]), [data-ebene="zonen"] > .teil-marker')].map((e) => kasten(masse(e)));
      const flaeche = (a, b) => Math.max(0, Math.min(a.x1, b.x1) - Math.max(a.x0, b.x0)) * Math.max(0, Math.min(a.y1, b.y1) - Math.max(a.y0, b.y0));
      // Laenge der Strecke [p, q] innerhalb des Kastens h (Liang-Barsky).
      const strecke = ([[px, py], [qx, qy]], h) => {
        const [dx, dy] = [qx - px, qy - py];
        let [t0, t1] = [0, 1];
        for (const [a, b] of [[-dx, px - h.x0], [dx, h.x1 - px], [-dy, py - h.y0], [dy, h.y1 - py]]) {
          if (Math.abs(a) < 1e-12) {
            if (b < 0) return 0;
            continue;
          }
          if (a < 0) t0 = Math.max(t0, b / a);
          else t1 = Math.min(t1, b / a);
          if (t0 >= t1) return 0;
        }
        return (t1 - t0) * Math.hypot(dx, dy);
      };
      const luecke = (a, b) => Math.hypot(Math.max(0, a.x0 - b.x1, b.x0 - a.x1), Math.max(0, a.y0 - b.y1, b.y0 - a.y1));
      const bild = { x0: 0, y0: 0, x1: proj.breite, y1: proj.hoehe };
      const aussen = (b) => (b.x1 - b.x0) * (b.y1 - b.y0) - flaeche(b, bild);
      // Bildeinheiten statt Pixel: die Skizze ist je nach Fenster verschieden gross gezeichnet.
      const toleranz = NAMEN_SPUERBAR_PX * proj.breite / px;
      // Ueberlappen sich zwei Kaesten spuerbar (in beiden Richtungen tiefer als die Toleranz)?
      const tief = (a, b) => Math.min(a.x1, b.x1) - Math.max(a.x0, b.x0) > toleranz && Math.min(a.y1, b.y1) - Math.max(a.y0, b.y0) > toleranz;
      // Ein Name ausserhalb der Arena (im Fels hinter der Wand) liest sich wie ein Ort draussen: zaehlt neben dem Bildrand
      // (siehe `kosten`). Geschaetzt an 3x3 Punkten des Kastens.
      const umriss = (Gelaende.umrissVon(arena) || []).map((w) => proj.hauptbild(w));
      const draussen = (b) => {
        if (umriss.length < 3) return 0;
        let n = 0;
        for (const fx of [0, 0.5, 1]) for (const fy of [0, 0.5, 1]) n += imVieleck(umriss, b.x0 + fx * (b.x1 - b.x0), b.y0 + fy * (b.y1 - b.y0)) ? 0 : 1;
        return ((b.x1 - b.x0) * (b.y1 - b.y0) * n) / 9;
      };
      // Gelegt wird nur der Name eines Akteurs mit Figur. Andere Texte stehen fest neben ihrem Teil und wandern mit
      // ihm.
      const istFigur = (g) => g.closest('[data-ebene="figuren"], [data-ebene="du"]');
      const gelegt = (k) => Array.isArray(k.teil.weg) && k.namen.length > 0 && k.gruppen.some(istFigur) && k.q0;
      // Je Bild die Kaesten der schon gelegten Namen, der uebrigen sichtbaren Texte, der Ziel-Fahne und der
      // Kopfanzeigen, damit Namen sie meiden. Eine Aura zaehlt nicht.
      const koepfe = (z) => anzeigen.filter((x) => !x.aura).flatMap((x) => {
        const o = anzeigeOrt(x, z);
        if (!o) return [];
        const b = kasten(masse(x.e));
        const h = { x0: o.x + b.x0 * o.m, y0: o.y + b.y0 * o.m, x1: o.x + b.x1 * o.m, y1: o.y + b.y1 * o.m };
        return [{ ...h, s: h }];
      });
      // Versatz eines Teils im Bild `z` gegenueber der Zeichnung, null wenn nicht zu sehen. Mit Kopfplatz nur fuer
      // das Zeichen selbst, sein Schild bleibt, wo die Engine es setzte.
      const versatzIn = (k, z, kopf = true) => {
        const f = z.akteure[k.teil.id] || z.flaechen[k.teil.id];
        if (!f || !f.sichtbar || !k.q0) return null;
        const q = proj.ort([f.x, f.y]);
        const [tx, ty] = (kopf && kopfBei(z).get(k.teil.id)) || [0, 0];
        return [q.x - k.q0.x + tx, q.y - k.q0.y + ty];
      };
      const belegt = proben.map(({ z }) => [...koepfe(z), ...[...knoten.values()].flatMap((k) => {
        const v = gelegt(k) ? null : versatzIn(k, z);
        if (!v) return [];
        const schild = versatzIn(k, z, false);
        const fahnen = k.gruppen.flatMap((g) => [...g.querySelectorAll(".ziel-fahne")]);
        // Kopfzeichen (Ebene koepfe: niedergeschlagen, Fixate-Stern) wie Texte: "Du" lag sonst auf dem Zeichen ueber
        // seinem eigenen Kopf (Keep Construct "Stehen bleiben").
        const texte = k.gruppen.filter((g) => g.closest('[data-ebene="texte"], [data-ebene="koepfe"]') && !g.classList.contains("leitlinie"));
        return [...texte, ...fahnen].map((g) => {
          const [dx, dy] = g.closest('[data-ebene="texte"]') ? schild : v;
          const b = kasten(masse(g));
          return { ...schieben(b, dx, dy), s: schieben(schrift([g]), dx, dy) };
        });
      })]);
      // Je Bild die Figuren aller Akteure an ihrer Lage: ein Name neben einer fremden Figur las sich als deren Name (Ura:
      // "Du" am Geysir, Abnahme E-D). Er meidet sie wie feste Texte.
      const figurKaesten = (k) => k.gruppen.filter(istFigur).map((g) => kasten(masse(g))).filter((b) => b.x1 > b.x0);
      const figuren = proben.map(({ z }) => [...knoten.values()].flatMap((k) => {
        const a = z.akteure[k.teil.id];
        if (!a || !a.sichtbar || !k.q0) return [];
        const q = proj.ort([a.x, a.y]);
        return figurKaesten(k).map((b) => ({ id: k.teil.id, du: k.teil.art === "du", x0: b.x0 + q.x - k.q0.x, y0: b.y0 + q.y - k.q0.y, x1: b.x1 + q.x - k.q0.x, y1: b.y1 + q.y - k.q0.y }));
      }));
      // Je Bild bewegte Dinge der Ebene objekte: Folge-Marken und Dinge mit eigenem Weg zaehlen hart wie eine Figur,
      // die uebrigen Marken weich.
      const bewegt = [...knoten.values()].filter((k) => !gelegt(k)).map((k) => ({ k, gruppen: k.gruppen.filter((g) => g.closest('[data-ebene="objekte"]')) }))
        .filter((x) => x.gruppen.length);
      const marken = proben.map(({ z }) => bewegt.flatMap(({ k, gruppen }) => {
        const v = versatzIn(k, z);
        const akteur = Array.isArray(k.teil.weg);
        return v ? gruppen.map((g) => ({ ...schieben(kasten(masse(g)), ...v), hart: akteur || !!g.querySelector("[data-folge]") })) : [];
      }));
      // Je Bild Gefahrflaechen (rund) und Linien (Strahl, Faden), dazu die Wege des Schritts, damit Namen nicht
      // darauf landen.
      const gefahrTeile = [...knoten.values()].filter((k) => !Array.isArray(k.teil.weg) && k.gruppen.some((g) => g.closest('[data-ebene="telegraphen"], [data-ebene="gefahr"], [data-ebene="pfeile"]')));
      const gefahren = proben.map(({ z }) => {
        const runde = [], linien = [], pfeile = [];
        for (const k of gefahrTeile) {
          const f = z.flaechen[k.teil.id];
          if (!f || !f.sichtbar) continue;
          const [q, o] = [proj.ort([f.x, f.y]), k.teil.objekt || {}];
          if (f.ende) {
            const e = proj.ort([f.ende.x, f.ende.y]);
            const linie = { strecke: [[q.x, q.y], [e.x, e.y]], halb: proj.laenge(typeof o.breite === "number" ? o.breite : 0) / 2 };
            (k.gruppen.some((g) => g.closest('[data-ebene="pfeile"]')) ? pfeile : linien).push(linie);
          } else if (typeof f.r === "number" && f.r > 0) {
            const anteil = typeof o.r_innen === "number" && k.r0 ? o.r_innen / k.r0 : 0;
            const kegel = k.teil.art === "kegel" && typeof f.richtung === "number" && typeof o.breite === "number" ? { w: proj.winkel(f.richtung), breite: o.breite } : null;
            const aussen = proj.laenge(f.r);
            runde.push({ x: q.x, y: q.y, r: aussen, innen: k.umriss?.welle ? welleInnen(k.umriss.welle, aussen) : aussen * anteil, kegel });
          }
        }
        return { runde, linien, pfeile };
      });
      const wegStrecken = bahnen ? [...bahnen.wege, ...bahnen.gefahren].flatMap((punkte) => punkte.slice(1).map((q, j) => [[punkte[j].x, punkte[j].y], [q.x, q.y]])) : [];
      // Laenge der Linien im Kasten b (um ihre halbe Breite erweitert).
      const linienIn = (linien, b) => linien.reduce((n, { strecke: st, halb }) => n + strecke(st, { x0: b.x0 - halb, y0: b.y0 - halb, x1: b.x1 + halb, y1: b.y1 + halb }), 0);
      const einzug = (h) => {
        const [ex, ey] = [(h.x1 - h.x0) * FIGUR_EINZUG, (h.y1 - h.y0) * FIGUR_EINZUG];
        return { x0: h.x0 + ex, y0: h.y0 + ey, x1: h.x1 - ex, y1: h.y1 - ey };
      };
      const gewicht = proben.reduce((n, { w }) => n + w, 0);
      const reihe = [...knoten.values()].filter(gelegt).sort((a, b) => Number(b.teil.art === "du") - Number(a.teil.art === "du"));
      for (const k of reihe) {
        const figur = k.gruppen.filter(istFigur);
        // Der Name ohne seine Fuehrungslinie (`fuehrungSetzen`): mit ihr reichte er bis an die eigene Figur.
        const teile = k.namen.flatMap((g) => [...g.children].filter((e) => !e.classList.contains("sz-fuehrung")));
        const [b0, s0] = [huelle(teile.map((e) => kasten(masse(e)))), schrift(teile)];
        // Breakbar aus ihren Attributen: ausgeblendet (display none) haette sie keinen Kasten, sie kommt aber im Schritt.
        const balken = k.balken.map(({ e }) => {
          const [x, y, width, height] = ["x", "y", "width", "height"].map((a) => Number(e.querySelector(".breakbar-grund").getAttribute(a)));
          return kasten({ x, y, width, height });
        });
        // Der Blickpfeil dreht sich im Schritt: der Name meidet den ganzen Kreis, den seine Spitze ueberstreichen kann.
        const kreis = k.blick.map(({ e }) => {
          const b = kasten(masse(e));
          const r = Math.max(...[b.x0, b.x1].map((x) => Math.abs(x - k.q0.x)), ...[b.y0, b.y1].map((y) => Math.abs(y - k.q0.y)));
          return { x0: k.q0.x - r, y0: k.q0.y - r, x1: k.q0.x + r, y1: k.q0.y + r };
        });
        const koerper = huelle(figur.map((g) => kasten(masse(g))));
        const f = huelle([koerper, ...balken, ...kreis]);
        const [mx, my, bw, bh] = [(b0.x0 + b0.x1) / 2, (b0.y0 + b0.y1) / 2, b0.x1 - b0.x0, b0.y1 - b0.y0];
        const lagen = [{ v: [0, 0], ring: 0 }, ...NAMEN_RINGE.flatMap((abstand, ring) => Array.from({ length: NAMEN_RICHTUNGEN }, (_, i) => {
          const w = (i * 2 * Math.PI) / NAMEN_RICHTUNGEN;
          const [c, n] = [Math.cos(w), Math.sin(w)];
          const [ax, ay] = [(f.x1 - f.x0 + bw) / 2 + bh * abstand, (f.y1 - f.y0 + bh) / 2 + bh * abstand];
          return { v: [(f.x0 + f.x1) / 2 + c * ax - mx, (f.y0 + f.y1) / 2 + n * ay - my], ring };
        }))];
        const wege = proben.map(({ z }) => {
          const a = z.akteure[k.teil.id];
          return a && a.sichtbar ? proj.ort([a.x, a.y]) : null;
        });
        const lage_ = (i, [ox, oy]) => {
          const [dx, dy] = [wege[i].x - k.q0.x + ox, wege[i].y - k.q0.y + oy];
          return { ...schieben(b0, dx, dy), s: schieben(s0, dx, dy) };
        };
        // Fuehrungslinie einer Lage wie `fuehrungSetzen`, im Bild ohne Bewegung: vom Kasten der Figur zum Namen.
        const naechster = (b, x, y) => [Math.max(b.x0, Math.min(x, b.x1)), Math.max(b.y0, Math.min(y, b.y1))];
        const fuehrung = ([vx, vy]) => (vx || vy ? [naechster(f, mx + vx, my + vy),
          naechster(schieben(b0, vx, vy), (f.x0 + f.x1) / 2, (f.y0 + f.y1) / 2)] : null);
        // Kosten einer Lage als [rand, stand, summe]. Erst Bildrand (in jedem Bild ein Fehler), dann Fehler des
        // Standbilds (Text auf Text, falsche Naehe), der Rest ist eine gewichtete Summe aus harten und weichen
        // Posten.
        const kosten = (v) => wege.reduce(([rand, standFehler, summe], q, i) => {
          if (!q) return [rand, standFehler, summe];
          const b = lage_(i, v);
          const [dx, dy] = [q.x - k.q0.x, q.y - k.q0.y];
          const linie = fuehrung(v)?.map(([x, y]) => [x + dx, y + dy]);
          const eigene = [...balken, ...kreis].map((h) => ({ x0: h.x0 + dx, y0: h.y0 + dy, x1: h.x1 + dx, y1: h.y1 + dy }));
          // Naeher an einer fremden Figur als an der eigenen liest man den Namen falsch. Ueberdeckt die fremde die
          // eigene, zaehlt sie nicht als falsche Naehe, nur ihr Koerper bleibt tabu. Ueberdecken erst ab
          // NAMEN_SPUERBAR_PX.
          const selbst = { x0: koerper.x0 + dx, y0: koerper.y0 + dy, x1: koerper.x1 + dx, y1: koerper.y1 + dy };
          const fremde = figuren[i].filter((h) => h.id !== k.teil.id && !tief(h, selbst));
          const falsch = fremde.some((h) => luecke(b, h) < luecke(b, selbst)) ? bw * bh : 0;
          const ueber = (kaesten) => kaesten.reduce((n, h) => n + flaeche(b, h), 0);
          // Am ganzen Kasten (Schild, Abzeichen), nicht nur an der Schrift: das Schild "Du" lag sonst mit der Ecke auf dem
          // Kasten der Pilznummer 12, als die Summe den Rest entschied.
          const spuerbar = (kaesten) => kaesten.reduce((n, h) => n + (tief(b, h) ? flaeche(b, h) : 0), 0);
          const { w, stand } = proben[i];
          const [fehler, hinweis] = stand ? [falsch, 0] : [0, falsch];
          // Die Raute von Du ist wie ein Text: ein fremder Name auf ihr ist ein harter Fehler ("Du immer frei").
          const texte = [...feste, ...belegt[i], ...eigene, ...figuren[i].filter((h) => h.du && h.id !== k.teil.id)];
          // Die eigene Fuehrungslinie ueber einem Text zaehlt wie ein Streifen in Namenshoehe darauf, gemessen am
          // ganzen Kasten.
          const gestrichen = linie ? [...feste, ...belegt[i]].reduce((n, h) => n + strecke(linie, h), 0) * bh : 0;
          // Fremde Figuren (ohne Du, das zaehlt oben wie Text) mit eingerueckten Kaesten, erst ab NAMEN_SPUERBAR_PX Tiefe:
          // ein Hauch an der Ecke des Kastens liegt nicht auf der runden Figur.
          const aufFigur = figuren[i].filter((h) => h.id !== k.teil.id && !h.du).map(einzug).filter((h) => tief(b, h));
          const { runde, linien, pfeile } = gefahren[i];
          const weg = linienIn(pfeile, b) + wegStrecken.reduce((n, st) => n + strecke(st, b), 0);
          // Ueber den Rand zaehlt die Schrift; das Namensschild darum nur hart. Text-auf-Text zaehlt dreifach in der
          // Summe, als Rang vorweg gab es mehr Hinweise.
          const text = aussen(b) + ueber(texte) + gestrichen;
          const hart = fehler + ueber(aufFigur) + ueber(marken[i].filter((h) => h.hart));
          const bild = NAMEN_KOSTEN.text * text + NAMEN_KOSTEN.hart * hart + NAMEN_KOSTEN.fels * draussen(b) + NAMEN_KOSTEN.naehe * hinweis
            + NAMEN_KOSTEN.ding * ueber([...dinge, ...marken[i].filter((h) => !h.hart)])
            + NAMEN_KOSTEN.gefahr * (gefahrAnteil(runde, b) * bw * bh + linienIn(linien, b) * bh) + NAMEN_KOSTEN.weg * weg * bh;
          return [rand + w * aussen(b.s || b), standFehler + (stand ? w * (fehler + spuerbar([...feste, ...belegt[i]])) : 0),
            summe + w * bild];
        }, [0, 0, 0]);
        // Rang [rand, stand, summe plus Ring]: Ein Ring weiter kostet je Bild NAMEN_KOSTEN.ring. Als harter Fehler
        // rueckte "Du" hinter die Wand oder mit langer Linie ueber eine Nummer.
        const bewertet = lagen.map(({ v, ring }) => {
          const [rand, standFehler, summe] = kosten(v);
          return [v, [rand, standFehler, summe + NAMEN_KOSTEN.ring * ring * gewicht * bw * bh]];
        });
        const besser = (a, b) => {
          for (let j = 0; j < a.length; j++) if (Math.abs(a[j] - b[j]) > 1e-6) return a[j] < b[j];
          return false;
        };
        k.versatz = bewertet.reduce((beste, x) => (besser(x[1], beste[1]) ? x : beste))[0];
        wege.forEach((q, i) => { if (q) belegt[i].push(lage_(i, k.versatz)); });
        for (const g of k.namen) verschieben(k, g);
        const gezeichnet = k.versatz[0] === 0 && k.versatz[1] === 0;
        for (const g of k.gruppen) if (g.classList.contains("leitlinie")) g.style.visibility = gezeichnet ? "" : "hidden";
        for (const g of k.namen) fuehrungSetzen(g, f, b0, gezeichnet ? null : k.versatz);
      }
    }

    /**
     * Kurze Fuehrungslinie eines verschobenen Namens zum naechsten Punkt seiner Figur. Ohne Versatz keine Linie, dort
     * setzt die Engine ihre.
     */
    function fuehrungSetzen(g, f, b0, versatz) {
      let linie = g.querySelector(":scope > .sz-fuehrung");
      if (!versatz) {
        if (linie) linie.remove();
        return;
      }
      const [vx, vy] = versatz;
      const naechster = (k, x, y) => [Math.max(k.x0, Math.min(x, k.x1)), Math.max(k.y0, Math.min(y, k.y1))];
      const [fx, fy] = naechster(f, (b0.x0 + b0.x1) / 2 + vx, (b0.y0 + b0.y1) / 2 + vy);
      const [nx, ny] = naechster(b0, (f.x0 + f.x1) / 2 - vx, (f.y0 + f.y1) / 2 - vy);
      if (!linie) {
        linie = ArenaGrund.el("path", { class: "leitlinie sz-fuehrung" });
        g.prepend(linie);
      }
      const r = (v) => Math.round(v * 100) / 100;
      linie.setAttribute("d", `M${r(fx - vx)} ${r(fy - vy)}L${r(nx)} ${r(ny)}`);
    }

    /* ------------------------------------------------------------ Takt */

    function takt() {
      if (!lage.laeuft) return;
      // Seite verlassen oder neu gezeichnet: kein Takt mehr fuer ein Element ausserhalb des Dokuments.
      if (!wurzel.isConnected) {
        anhalten();
        return;
      }
      const jetzt = lage.uhr();
      const abstand = lage.letztes === null ? 0 : jetzt - lage.letztes;
      lage.letztes = jetzt;
      if (abstand > 0) {
        lage.abstaende.push(abstand);
        if (lage.abstaende.length > MESSUNG_MAX) lage.abstaende.shift();
      }
      let neu = lage.t + Math.min(SCHRITT_MAX_MS, abstand) * lage.tempo;
      const s = schritteJetzt().find((x) => x.id === lage.schritt);
      const ende = lage.schleife && s && typeof s.bis === "number" ? s.bis : dauer;
      if (neu >= ende) {
        if (lage.schleife) neu = s ? s.t : 0;
        else {
          lage.t = dauer;
          zeichnenBei(dauer);
          anhalten();
          return;
        }
      }
      lage.t = neu;
      zeichnenBei(neu);
      lage.rahmen = requestAnimationFrame(takt);
    }

    function laufSetzen(an) {
      lage.laeuft = an;
      wurzel.dataset.laeuft = an ? "1" : "0";
      kennzeichenZeigen();
      play.classList.toggle("an", an);
      const text = an ? t("anhalten") : lage.standbild ? t("bewegung_abspielen") : t("abspielen");
      play.replaceChildren(el("span", `sz-play-zeichen${an ? " pause" : ""}`), el("span", "sz-play-text", text));
      play.setAttribute("aria-label", text);
      play.setAttribute("aria-pressed", String(an));
      if (optionen.beiAenderung) optionen.beiAenderung(player);
    }

    /* ------------------------------------------------------------ Methoden */

    function abspielen() {
      if (lage.laeuft) return;
      lage.standbild = false;
      if (lage.t >= dauer) zeitSetzen(0);
      lage.letztes = null;
      laufSetzen(true);
      lage.rahmen = requestAnimationFrame(takt);
    }

    function anhalten() {
      if (lage.rahmen !== null) cancelAnimationFrame(lage.rahmen);
      lage.rahmen = null;
      if (lage.laeuft) laufSetzen(false);
    }

    function zeitSetzen(ms) {
      lage.t = Math.max(0, Math.min(dauer, Number(ms) || 0));
      zeichnenBei(lage.t);
    }

    /** Zum Schritt: angehalten am Schrittbeginn; im Standbild-Modus sein Standbild (`bild`). */
    function schrittWaehlen(id) {
      const s = schritteJetzt().find((x) => x.id === id);
      if (!s) return;
      anhalten();
      lage.schritt = null;
      zeitSetzen(lage.standbild && typeof s.bild === "number" ? s.bild : s.t);
      schrittGewechselt(s.id);
    }

    /** Naechster (1) oder vorheriger (-1) Schritt (Tastatur Bild auf/ab). */
    function schrittWeiter(richtung) {
      const reihe = schritteJetzt();
      const i = reihe.findIndex((s) => s.id === lage.schritt) + richtung;
      if (i >= 0 && i < reihe.length) schrittWaehlen(reihe[i].id);
    }

    /** Um `ms` vor oder zurueck (Tastatur), angehalten. */
    function springen(ms) {
      anhalten();
      zeitSetzen(lage.t + ms);
    }

    /** Uebersicht: Punkte und Flaechen anderer Varianten aus. */
    function uebersichtFiltern() {
      for (const e of uebersicht?.querySelectorAll("[data-uebersicht-szene]") || []) {
        const teil = teile.find((x) => x.id === e.dataset.uebersichtSzene);
        e.style.display = teil && !SzeneZeit.inVariante(teil, lage.variante) ? "none" : "";
      }
    }

    function varianteWaehlen(id) {
      if (!(szene.varianten || []).some((v) => v.id === id)) return;
      anhalten();
      lage.variante = id;
      wurzel.dataset.variante = id;
      uebersichtFiltern();
      lage.schritt = null;
      for (const k of knoten.values()) k.zuletzt = "";
      schritteZeichnen();
      zeitSetzen(lage.t);
      if (lage.schritt === null) schrittGewechselt(null);
    }

    function tempoSetzen(f) {
      if (!tempi.includes(f)) return;
      lage.tempo = f;
      const wert = t("tempo_wert", { x: App.zahl(f, Number.isInteger(f) ? 0 : 1) });
      tempoKnopf.textContent = wert;
      tempoKnopf.dataset.tempo = String(f);
      tempoKnopf.setAttribute("aria-label", t("tempo_name", { wert }));
    }

    function schleife(an) {
      lage.schleife = Boolean(an);
      schleifeKnopf.classList.toggle("an", lage.schleife);
      schleifeKnopf.setAttribute("aria-pressed", String(lage.schleife));
    }

    /**
     * Reduzierte Bewegung an oder aus: an haelt die Szene an und zeigt Standbilder mit Hinweis, aus nimmt den Hinweis
     * weg; gestartet wird nichts.
     */
    function ruhigSetzen(an) {
      if (an) anhalten();
      lage.standbild = an;
      wurzel.classList.toggle("sz-standbild", an);
      kasten.querySelector(".sz-standbild-hinweis")?.remove();
      if (an) kasten.prepend(el("p", "sz-standbild-hinweis", t("standbild_hinweis")));
      laufSetzen(lage.laeuft);
      kastenEinpassen();
    }

    // Live: die Windows-Einstellung kann sich aendern, solange die Szene offen ist. Eine ersetzte Szene (neu
    // gezeichnet) haengt nicht mehr im Dokument und meldet sich beim naechsten Wechsel ab.
    const bewegung = matchMedia("(prefers-reduced-motion: reduce)");
    function bewegungGeaendert() {
      if (!wurzel.isConnected) bewegung.removeEventListener("change", bewegungGeaendert);
      else ruhigSetzen(App.ruhig());
    }
    bewegung.addEventListener("change", bewegungGeaendert);

    function abbauen() {
      anhalten();
      bewegung.removeEventListener("change", bewegungGeaendert);
      uebersicht?.remove();
      ergebnis.legende.remove();
      wurzel.remove();
    }

    /** Bildabstaende der letzten Wiedergabe: {n, p50, p95, max} in ms. */
    function messung() {
      const a = [...lage.abstaende].sort((x, y) => x - y);
      const stelle = (q) => (a.length ? Math.round(a[Math.min(a.length - 1, Math.floor(q * a.length))] * 10) / 10 : null);
      return { n: a.length, p50: stelle(0.5), p95: stelle(0.95), max: a.length ? Math.round(a[a.length - 1] * 10) / 10 : null };
    }

    /** Uhr von aussen (Tests): Tempo und Schleife ohne Wartezeit pruefen. */
    function uhrSetzen(fn) {
      lage.uhr = fn;
      lage.letztes = null;
    }

    const player = {
      element: wurzel, kasten, svg, proj, probleme: ergebnis.probleme, szene,
      abspielen, anhalten, zeitSetzen, schrittWaehlen, schrittWeiter, springen, varianteWaehlen, tempoSetzen, schleife, abbauen,
      kastenEinpassen, messung, uhrSetzen,
      get t() { return lage.t; },
      get variante() { return lage.variante; },
      get schritt() { return lage.schritt; },
      get laeuft() { return lage.laeuft; },
      get tempo() { return lage.tempo; },
      get schleifeAn() { return lage.schleife; },
      /** Takt eines Bildes von aussen (Tests mit gesetzter Uhr). */
      takt: () => { lage.rahmen = null; takt(); },
    };
    wurzel.player = player;

    /* ------------------------------------------------------------ Start */

    wurzel.dataset.variante = lage.variante || "";
    schritteZeichnen();
    tempoSetzen(tempi.includes(1) ? 1 : tempi[0]);
    schleife(false);
    ruhigSetzen(lage.standbild);
    // Anhaengen statt ersetzen: der Lead-Plan setzt waehrend des Zeichnens seine Leiste in dasselbe Ziel.
    ziel.append(wurzel);
    strichePixel();
    // Alle lokalen Kaesten vor der Wiedergabe messen, auch spaetere Akteure.
    for (const e of svg.querySelectorAll('[data-ebene="texte"] *, [data-ebene="figuren"] > *, [data-ebene="du"] > *, [data-ebene="objekte"] > .teil, [data-ebene="koepfe"] > .teil, [data-ebene="koepfe"] > .teil > [data-szene-innen], [data-ebene="zonen"] > .teil-marker, .ziel-fahne, .blick, .anzeige')) {
      if (typeof e.getBBox === "function") messungen.set(e, e.getBBox());
    }
    // Figuren ohne ihren Blickkegel messen, wie die Pruefung: Er gehoert zur Gruppe, ist aber kein Koerper und
    // verfaelschte sonst die Naehe.
    const kegel = [...svg.querySelectorAll(':is([data-ebene="figuren"], [data-ebene="du"]) > * .blick')];
    const vorher = kegel.map((e) => e.style.display);
    for (const e of kegel) e.style.display = "none";
    for (const g of new Set(kegel.map((e) => e.closest('[data-ebene] > *')))) messungen.set(g, g.getBBox());
    kegel.forEach((e, i) => { e.style.display = vorher[i]; });
    randpfeile = randpfeileBauen();
    gleicheSchilder = gleicheSchilderSuchen();
    kartenImBild = kartenMessen();
    const startbild = schritteJetzt()[0]?.bild;
    zeitSetzen(lage.standbild && typeof startbild === "number" ? startbild : 0);
    if (lage.schritt === null) schrittGewechselt(null);
    leisteVerteilen();
    // Hoehe der Legende im hoechsten Schritt (alle Varianten) festhalten, dann die des Schritts zeigen.
    ergebnis.legende.style.minHeight = `${hoechsteLegende()}px`;
    wurzel.dataset.fertig = "1";
    gelaendeSetzen();

    /**
     * Linien in skalierten Gruppen behalten beim Wachsen ihre Breite (non-scaling-stroke), die dann aber in
     * Bildschirmpixeln gilt. Daher einmal umrechnen, ohne die Skalierung, die der Player an der Gruppe setzt.
     */
    function strichePixel() {
      const massstab = (e) => {
        const m = e.getScreenCTM();
        return m ? Math.hypot(m.a, m.b) : 0;
      };
      for (const innen of svg.querySelectorAll("[data-szene-innen]")) {
        const eigen = massstab(innen) / (massstab(innen.parentNode) || 1);
        for (const e of innen.querySelectorAll("*")) {
          const stil = getComputedStyle(e);
          const faktor = massstab(e) / (eigen || 1);
          if (stil.stroke === "none" || !parseFloat(stil.strokeWidth) || !faktor) continue;
          const px = (wert) => `${Math.round(parseFloat(wert) * faktor * 100) / 100}px`;
          e.style.strokeWidth = px(stil.strokeWidth);
          if (stil.strokeDasharray !== "none") e.style.strokeDasharray = stil.strokeDasharray.split(",").map(px).join(" ");
        }
      }
    }

    /** Gelaende nachladen (Cache); die Szene steht vorher schon. Ergebnis in `data-gelaende`. */
    async function gelaendeSetzen() {
      wurzel.dataset.gelaende = "laedt";
      try {
        const bild = await Gelaende.holen(arena, proj, { px, schluessel: optionen.schluessel, gift: giftboden.length > 0 || !!svg.querySelector(".decke-gift") });
        if (!ziel.contains(wurzel)) return;
        if (!bild) {
          wurzel.dataset.gelaende = "aus";
          return;
        }
        const kreise = giftboden.map((f) => ({ id: f.id, ...(erste.get(f.id) || {}) })).filter((k) => typeof k.x === "number");
        giftKreise = Gelaende.einsetzen(svg, bild, proj, kreise, Gelaende.umrissVon(arena)).gift;
        for (const k of knoten.values()) if (giftKreise.has(k.teil.id)) for (const g of k.gruppen) g.classList.add("sz-gift-maske");
        zeichnenBei(lage.t);
        const geladen = svg.querySelector(".gelaende-grund");
        wurzel.dataset.gelaendeMs = String(bild.ms);
        wurzel.dataset.gelaendeCache = bild.aus_cache ? "1" : "0";
        wurzel.dataset.gelaende = geladen ? bild.herkunft : "aus";
      } catch {
        wurzel.dataset.gelaende = "fehler";
      }
    }

    return player;
  }

  return { einbauen, uhrText, kopfPlatz };
})();

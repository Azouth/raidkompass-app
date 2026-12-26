/* Zeichnungen des Lead-Plans in der Szene einer Mechanik: `inSzene`, `zeigen` (Striche in die Ebene `zeichnung`),
   `zeile` (Zeile unter der Szene) und `vorschau` (kleines SVG fuer die Meldungen-Seite). Zeichnungen sind fremde
   Eingabe: Hier entstehen nur `g`, `path` und `circle` mit Zahlen, nie Markup aus Daten. */

const PlanZeichnung = (() => {
  const { el } = ArenaGrund;
  // Genau `farben` und `zeichnung_arten` aus konfig/lead_plan.json (ein Test vergleicht); die Farbwerte stehen in
  // stift.css, die Formen hier.
  const FARBEN = ["gelb", "tuerkis", "pink"];
  const ARTEN = ["linie", "pfeil", "kreis"];
  // Pfeilspitze: Schenkel als Anteil der kuerzeren Bildseite und halber Oeffnungswinkel; feste Form wie die
  // anderen Zeichen der Arena (arena_teile.js).
  const SPITZE_ANTEIL = 0.035;
  const SPITZE_WINKEL = Math.PI / 7;
  const VORSCHAU = { breite: 200, hoehe: 150, rand: 8 };

  const zahl = (v) => Math.round(v * 10) / 10;
  const istPunkt = (p) => Array.isArray(p) && p.length === 2 && p.every(Number.isFinite);
  const pfad = (punkte) => `M${punkte.map((p) => p.map(zahl).join(" ")).join("L")}`;
  const ansichten = new WeakMap(); // ansicht -> {svg, proj, zeichnungen, optionen}

  /** Gehoert die Zeichnung zur gezeigten Szene {eintrag, variante}? Variante null im Anker heisst alle Varianten. */
  function inSzene(zeichnung, szene) {
    const anker = zeichnung.anker || {};
    return anker.eintrag === szene.eintrag && (anker.variante === null || anker.variante === szene.variante);
  }

  /** Zwei Schenkel am Ende b der Strecke a-b als Pfad-Stueck, oder "" bei einer Strecke ohne Laenge. */
  function spitze(a, b, laenge) {
    const winkel = Math.atan2(b[1] - a[1], b[0] - a[0]);
    if (a[0] === b[0] && a[1] === b[1]) return "";
    const schenkel = (w) => [b[0] - laenge * Math.cos(winkel + w), b[1] - laenge * Math.sin(winkel + w)];
    return `M${schenkel(SPITZE_WINKEL).map(zahl).join(" ")}L${b.map(zahl).join(" ")}L${schenkel(-SPITZE_WINKEL).map(zahl).join(" ")}`;
  }

  /**
   * SVG-Form einer Zeichnung aus Bildpunkten: Kreis von der Mitte zum Randpunkt, sonst ein Pfad, beim Pfeil mit Spitze
   * am Ende. null bei unbekannter Art oder weniger als 2 Punkten.
   */
  function form(art, punkte, spitzeLaenge) {
    if (!ARTEN.includes(art) || punkte.length < 2) return null;
    if (art === "kreis") {
      const [m, r] = punkte;
      return el("circle", { cx: zahl(m[0]), cy: zahl(m[1]), r: zahl(Math.hypot(r[0] - m[0], r[1] - m[1])) });
    }
    const d = pfad(punkte) + (art === "pfeil" ? spitze(punkte[punkte.length - 2], punkte[punkte.length - 1], spitzeLaenge) : "");
    return el("path", { d });
  }

  /** Klassen eines Strichs: Farbe (nur bekannte) und, was der Aufrufer dazugibt (z. B. Entwurf, entfernt). */
  function strich(element, farbe, mehr) {
    const klassen = ["pz-strich", FARBEN.includes(farbe) ? `st-${farbe}` : "st-gelb", ...mehr];
    element.setAttribute("class", klassen.join(" "));
    element.setAttribute("aria-hidden", "true");
    return element;
  }

  /** Bildpunkte einer Zeichnung auf der Hauptkarte; Punkte ohne Ort fallen weg. */
  function bildpunkte(z, proj) {
    return (Array.isArray(z.punkte) ? z.punkte : []).filter(istPunkt).map((p) => proj.ort(p)).filter(Boolean).map((q) => [q.x, q.y]);
  }

  function zeichnen(stand, szene) {
    const ebene = stand.svg.querySelector('[data-ebene="zeichnung"]');
    if (!ebene) return 0;
    // Das Gelaende bleibt in beiden Themen dunkel: die Striche nehmen die hellen Farben des dunklen Themas (kern).
    ebene.classList.add("thema-dunkel");
    for (const alt of ebene.querySelectorAll(".pz-strich")) alt.remove();
    const laenge = SPITZE_ANTEIL * Math.min(stand.proj.breite, stand.proj.hoehe);
    let gezeigt = 0;
    for (const z of stand.zeichnungen) {
      if (!inSzene(z, szene)) continue;
      const f = form(z.art, bildpunkte(z, stand.proj), laenge);
      if (!f) continue;
      const g = strich(f, z.farbe, stand.optionen.klassen ? stand.optionen.klassen(z) : []);
      g.dataset.zeichnung = String(z.id);
      if (stand.optionen.beschriften) stand.optionen.beschriften(z, g);
      ebene.append(g);
      gezeigt += 1;
    }
    return gezeigt;
  }

  /**
   * Striche der gezeigten Szene in die Ebene `zeichnung`. `optionen.klassen(z)`, `beschriften(z, element)` und
   * `gezeigt(zahl)` passen Klassen, Beschriftung und Zaehler an.
   */
  function zeigen(ansicht, svg, proj, zeichnungen, optionen = {}) {
    const stand = { svg, proj, zeichnungen: Array.isArray(zeichnungen) ? zeichnungen : [], optionen };
    ansichten.set(ansicht, stand);
    return neu(ansicht, stand);
  }

  function neu(ansicht, stand) {
    const zahl = zeichnen(stand, { eintrag: ansicht.zustand.eintrag, variante: ansicht.zustand.variante ?? null });
    if (stand.optionen.gezeigt) stand.optionen.gezeigt(zahl);
    return zahl;
  }

  /** Der Player hat die Variante gewechselt: nur die Ebene `zeichnung` zieht nach, die Szene laeuft weiter. */
  function varianteGewechselt(ansicht) {
    const stand = ansichten.get(ansicht);
    if (stand && stand.svg.isConnected) neu(ansicht, stand);
  }

  /** "1 Zeichnung von Lea" oder "3 Zeichnungen von Lea": fuer die Zeile und das Zitat im Meldedialog. */
  function satz(zahl, lead) {
    return App.t(zahl === 1 ? "lead_plan.stift.zeile_1" : "lead_plan.stift.zeile_n", { n: App.zahl(zahl), lead });
  }

  /** Zeile unter der Szene des Mitglieds: Zahl der Zeichnungen, wer sie gemacht hat, und der Melde-Knopf. */
  function zeile(zahl, lead, knopf) {
    return Dom.mit("p", "pz-zeile ms-klein", satz(zahl, lead), " · ", knopf);
  }

  /**
   * Alle Striche einer gemeldeten Mechanik in einem SVG von 200 x 150 px; viewBox aus den Grenzen der Punkte (Norden
   * oben wie in der Szene, ohne Drehung). null ohne zeichenbaren Strich.
   */
  function vorschau(liste) {
    const striche = (Array.isArray(liste) ? liste : [])
      .filter((s) => s && typeof s === "object")
      .map((s) => ({ art: s.art, punkte: (Array.isArray(s.punkte) ? s.punkte : []).filter(istPunkt).map(([x, y]) => [x, -y]) }))
      .filter((s) => s.punkte.length >= 2);
    if (!striche.length) return null;
    const alle = striche.flatMap((s) => (s.art === "kreis" ? kreisRahmen(s.punkte) : s.punkte));
    const xs = alle.map((p) => p[0]);
    const ys = alle.map((p) => p[1]);
    const [x0, y0] = [Math.min(...xs), Math.min(...ys)];
    // Ein Strich ohne Ausdehnung (alle Punkte gleich) bekommt eine kleine Flaeche, sonst waere die viewBox leer.
    const [b, h] = [Math.max(Math.max(...xs) - x0, 1), Math.max(Math.max(...ys) - y0, 1)];
    // Riesige Zahlen (Python laesst nur welt_max durch, hier ist es fremde Eingabe) ergaeben NaN im Bild.
    if (!Number.isFinite(b) || !Number.isFinite(h)) return null;
    const massstab = Math.min((VORSCHAU.breite - 2 * VORSCHAU.rand) / b, (VORSCHAU.hoehe - 2 * VORSCHAU.rand) / h);
    const bild = ([x, y]) => [VORSCHAU.rand + (x - x0) * massstab, VORSCHAU.rand + (y - y0) * massstab];
    const svg = el("svg", { viewBox: `0 0 ${VORSCHAU.breite} ${VORSCHAU.hoehe}`, width: VORSCHAU.breite, height: VORSCHAU.hoehe, class: "pz-vorschau" });
    svg.setAttribute("aria-hidden", "true");
    for (const s of striche) {
      const f = form(s.art, s.punkte.map(bild), SPITZE_ANTEIL * Math.min(VORSCHAU.breite, VORSCHAU.hoehe) * 2);
      if (f) svg.append(strich(f, "gelb", []));
    }
    return svg;
  }

  /** Umschliessende Punkte eines Kreises (Mitte, Randpunkt), damit die viewBox den ganzen Kreis zeigt. */
  function kreisRahmen([m, r]) {
    const radius = Math.hypot(r[0] - m[0], r[1] - m[1]);
    return [[m[0] - radius, m[1] - radius], [m[0] + radius, m[1] + radius]];
  }

  return { FARBEN, ARTEN, inSzene, zeigen, varianteGewechselt, satz, zeile, vorschau };
})();

/* Stift des Raid-Leads in der Szene: reine Teile ohne DOM (`vereinfachen`, `inWelt`, Verlauf fuer Rueckgaengig),
   `leiste(z, aktion)` und `anbinden(svg, proj, optionen)`. Ziehen ergibt Freihand, Klicks setzen Punkte (WCAG
   2.5.7), Esc bricht ab. Der Stift ruft keine Bruecke auf; was mit dem Strich geschieht, entscheidet
   `optionen.fertig`. */

const Stift = (() => {
  const { el } = ArenaGrund;

  /* ---------------------------------------------------------------- Vereinfachen */

  /** Abstand des Punkts p zur Strecke a-b. */
  function abstand(p, a, b) {
    const [dx, dy] = [b[0] - a[0], b[1] - a[1]];
    const laenge2 = dx * dx + dy * dy;
    if (!laenge2) return Math.hypot(p[0] - a[0], p[1] - a[1]);
    const t = Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / laenge2));
    return Math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy);
  }

  /** Weitester Punkt zwischen `von` und `bis` und sein Abstand zur Verbindung der beiden (-1 ohne Punkt dazwischen). */
  function weitester(punkte, von, bis) {
    const teil = { von, bis, abstand: -1, index: -1 };
    for (let i = von + 1; i < bis; i += 1) {
      const d = abstand(punkte[i], punkte[von], punkte[bis]);
      if (d > teil.abstand) Object.assign(teil, { abstand: d, index: i });
    }
    return teil;
  }

  /**
   * Ramer-Douglas-Peucker mit Obergrenze: Geteilt wird zuerst am weitesten Abweichenden, so bleiben bei der Grenze
   * die wichtigsten Knicke. Ohne Rekursion, da Freihand-Striche tausende Punkte haben koennen.
   */
  function vereinfachen(punkte, toleranz, max = Infinity) {
    if (punkte.length < 3) return punkte.slice();
    const behalten = new Set([0, punkte.length - 1]);
    const offen = [weitester(punkte, 0, punkte.length - 1)];
    while (offen.length && behalten.size < max) {
      const stelle = offen.reduce((beste, t, i) => (t.abstand > offen[beste].abstand ? i : beste), 0);
      const [teil] = offen.splice(stelle, 1);
      if (teil.abstand <= toleranz) break;
      behalten.add(teil.index);
      offen.push(weitester(punkte, teil.von, teil.index), weitester(punkte, teil.index, teil.bis));
    }
    return [...behalten].sort((x, y) => x - y).map((i) => punkte[i]);
  }

  /** Folgepunkte, die naeher als `toleranz` am vorigen liegen, fallen weg (Doppelklick setzt denselben Punkt zweimal). */
  function ohneDoppelte(punkte, toleranz) {
    return punkte.filter((p, i) => i === 0 || Math.hypot(p[0] - punkte[i - 1][0], p[1] - punkte[i - 1][1]) > toleranz);
  }

  /**
   * Punkte des SVG (viewBox) -> Weltpunkte, auf 0,1 gerundet. Was ausserhalb des Bildes, in einem Einschub oder in
   * einem der `sperren`-Rechtecke (kleine Uebersicht) liegt, faellt weg, denn dort zeigt die Karte einen anderen
   * Massstab.
   */
  function inWelt(punkte, proj, sperren = []) {
    const imEinschub = ([x, y]) => proj.einschuebe.some((e) => Math.hypot(x - e.x, y - e.y) <= e.r);
    const gesperrt = ([x, y]) => sperren.some((k) => x >= k.x && x <= k.x + k.width && y >= k.y && y <= k.y + k.height);
    return punkte
      .filter((p) => !imEinschub(p) && !gesperrt(p))
      .map(([x, y]) => proj.zurueck(x, y))
      .filter(Boolean)
      .map((w) => w.map((v) => Math.round(v * 10) / 10));
  }

  /* ---------------------------------------------------------------- Plan und Rueckgaengig */

  const zeichnungenVon = (plan) => (Array.isArray(plan.zeichnungen) ? plan.zeichnungen : []);
  const szeneSchluessel = (szene) => `${szene.eintrag}|${szene.variante ?? ""}`;

  /**
   * Leerer Verlauf fuer Rueckgaengig; je Szene hoechstens `max` Schritte (`stift.rueckgaengig_max`). Der Aufrufer
   * legt je geladenem Plan einen neuen an, denn ein Schritt passt nur zu dem Plan, an dem er entstand.
   */
  function verlauf(max) {
    return { max, schritte: new Map() };
  }

  /** Ids, die im Plan oder in einem Schritt des Verlaufs stehen; eine neue Zeichnung bekommt keine davon. */
  function vergebeneIds(plan, v) {
    const ids = new Set(zeichnungenVon(plan).map((z) => z.id));
    for (const schritte of v.schritte.values()) {
      for (const s of schritte) s.entfernt.forEach(([, z]) => ids.add(z.id));
    }
    return ids;
  }

  /** Aendert `plan.zeichnungen` (neu dazu, `weg` als ids heraus) und merkt die Umkehrung fuer die Szene. */
  function aendern(plan, v, szene, neu, weg) {
    const vorher = zeichnungenVon(plan);
    const entfernt = vorher.map((z, i) => [i, z]).filter(([, z]) => weg.includes(z.id));
    if (!neu.length && !entfernt.length) return;
    plan.zeichnungen = vorher.filter((z) => !weg.includes(z.id)).concat(neu);
    const schluessel = szeneSchluessel(szene);
    const schritte = v.schritte.get(schluessel) || [];
    schritte.push({ neu: neu.map((z) => z.id), entfernt });
    if (schritte.length > v.max) schritte.shift();
    v.schritte.set(schluessel, schritte);
  }

  /**
   * Neue Zeichnung {art, farbe, punkte, anker} in den Plan, mit freier id (`z1`, `z2`, ...). Gibt sie zurueck, oder
   * null, wenn `max` (`zeichnungen_max`) erreicht ist.
   */
  function hinzufuegen(plan, v, szene, strich, max) {
    if (zeichnungenVon(plan).length >= max) return null;
    const vergeben = vergebeneIds(plan, v);
    let nr = 1;
    while (vergeben.has(`z${nr}`)) nr += 1;
    const zeichnung = { id: `z${nr}`, art: strich.art, farbe: strich.farbe, punkte: strich.punkte, anker: strich.anker };
    aendern(plan, v, szene, [zeichnung], []);
    return zeichnung;
  }

  /** Loescht Zeichnungen (ids) als einen Schritt, auch "Zeichnungen loeschen"; Rueckgaengig holt sie alle zurueck. */
  function entfernen(plan, v, szene, ids) {
    aendern(plan, v, szene, [], ids);
  }

  /**
   * Nimmt die letzte Aenderung der Szene zurueck; false ohne Aenderung, null, wenn danach mehr als `max` Zeichnungen
   * im Plan waeren (die Grenze gilt fuer den ganzen Plan).
   */
  function rueckgaengig(plan, v, szene, max = Infinity) {
    const schritte = v.schritte.get(szeneSchluessel(szene));
    const schritt = schritte?.at(-1);
    if (!schritt) return false;
    const rest = zeichnungenVon(plan).filter((z) => !schritt.neu.includes(z.id));
    if (rest.length + schritt.entfernt.length > max) return null;
    schritte.pop();
    // An die alte Stelle, damit der Plan nach Loeschen und Rueckgaengig wieder gleich aussieht wie vorher.
    for (const [i, z] of schritt.entfernt) rest.splice(Math.min(i, rest.length), 0, z);
    plan.zeichnungen = rest;
    return true;
  }

  /* ---------------------------------------------------------------- Zeiger */

  // Eine Bindung zur Zeit: die Szene des Leads, die gerade zu sehen ist. Ein neues `anbinden` ersetzt sie.
  let bindung = null; // {svg, proj, optionen, zug}
  // zug: {art, punkte, massstab, druck: {start, spur, gezogen} | null}; Punkte im SVG (viewBox), `massstab` sind
  // Bildschirmpunkte je SVG-Einheit beim letzten Druck (Grenzen in px gelten fuer das, was der Lead sieht).

  const aktiv = (b) => b && b.svg.isConnected && (b.zug || b.optionen.werkzeug());
  const imFeld = (ziel) => ziel instanceof Element && ziel.closest("input, textarea, select, [contenteditable], dialog");

  /**
   * Umrechnung Bildschirm -> SVG (viewBox) fuer Zeigerereignisse, oder null. Misst bei jedem Ereignis neu, weil die
   * Seite zwischen zwei Klicks scrollen kann.
   */
  function umrechnung(svg) {
    const ctm = svg.getScreenCTM();
    if (!ctm) return null;
    const m = ctm.inverse();
    const punkt = (e) => {
      const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(m);
      return [p.x, p.y];
    };
    return { punkt, massstab: ctm.a };
  }

  function vorschauZeichnen(b, maus = null) {
    b.svg.querySelector(".st-vorschau")?.remove();
    const ebene = b.svg.querySelector('[data-ebene="zeichnung"]');
    if (!b.zug || !ebene) return;
    const bild = [...b.zug.punkte, ...(b.zug.druck ? b.zug.druck.spur : []), ...(maus ? [maus] : [])];
    if (!bild.length) return;
    const zahl = (v) => Math.round(v * 10) / 10;
    let form;
    if (b.zug.art === "kreis" && bild.length > 1) {
      const [m, r] = [bild[0], bild[bild.length - 1]];
      form = el("circle", { cx: zahl(m[0]), cy: zahl(m[1]), r: zahl(Math.hypot(r[0] - m[0], r[1] - m[1])) });
    } else {
      // Ein einzelner Punkt erscheint dank runder Enden als Tupfer.
      form = el("path", { d: `M${bild.map((p) => p.map(zahl).join(" ")).join("L")}${bild.length === 1 ? "l0 0" : ""}` });
    }
    form.setAttribute("class", `st-vorschau st-${b.optionen.farbe()}`);
    form.setAttribute("aria-hidden", "true");
    ebene.append(form);
  }

  function abbrechen(b) {
    b.zug = null;
    b.svg.querySelector(".st-vorschau")?.remove();
  }

  function abschliessen(b) {
    const { zug, optionen } = b;
    abbrechen(b);
    const toleranz = optionen.grenzen.vereinfachen_px / zug.massstab;
    let punkte = ohneDoppelte(zug.punkte, toleranz);
    punkte = zug.art === "kreis" ? [punkte[0], punkte[punkte.length - 1]] : vereinfachen(punkte, toleranz, optionen.grenzen.punkte_max);
    const uebersicht = [...b.svg.querySelectorAll(".arena-uebersicht")].map((g) => g.getBBox());
    const welt = ohneDoppelte(inWelt(punkte, b.proj, uebersicht), 0);
    const passt = zug.art === "kreis" ? welt.length === 2 : welt.length >= 2;
    if (passt) optionen.fertig(zug.art, welt);
    else optionen.nichts?.();
  }

  function zeigerRunter(ereignis) {
    const b = bindung;
    const art = b?.zug?.art || b?.optionen.werkzeug();
    const um = b && umrechnung(b.svg);
    if (!b || ereignis.currentTarget !== b.svg || !art || ereignis.button > 0 || !um) return;
    ereignis.preventDefault();
    b.optionen.anhalten?.();
    b.svg.setPointerCapture?.(ereignis.pointerId);
    const start = um.punkt(ereignis);
    b.zug = b.zug || { art, punkte: [] };
    Object.assign(b.zug, { massstab: um.massstab, druck: { start, spur: [start], gezogen: false } });
    vorschauZeichnen(b);
  }

  function zeigerBewegt(ereignis) {
    const b = bindung;
    const um = b?.zug && umrechnung(b.svg);
    if (!b || ereignis.currentTarget !== b.svg || !um) return;
    const p = um.punkt(ereignis);
    const druck = b.zug.druck;
    if (druck) {
      // Der Browser buendelt Bewegungen je Bild zu einem Ereignis; die Zwischenpunkte stehen in den gebuendelten.
      const einzeln = ereignis.getCoalescedEvents?.() || [];
      for (const e of einzeln.length ? einzeln : [ereignis]) druck.spur.push(um.punkt(e));
      const weg = Math.hypot(p[0] - druck.start[0], p[1] - druck.start[1]) * um.massstab;
      druck.gezogen ||= weg > b.optionen.grenzen.ziehen_px;
    }
    // Mit gesetzten Klickpunkten zeigt die Vorschau die Linie bis zum Zeiger.
    vorschauZeichnen(b, druck ? null : p);
  }

  function zeigerHoch(ereignis) {
    const b = bindung;
    if (!b || ereignis.currentTarget !== b.svg || !b.zug?.druck) return;
    const { druck } = b.zug;
    b.zug.druck = null;
    if (druck.gezogen && !b.zug.punkte.length) {
      // Freihand; beim Kreis zaehlen nur Mitte und Rand.
      b.zug.punkte = b.zug.art === "kreis" ? [druck.start, druck.spur[druck.spur.length - 1]] : druck.spur;
      abschliessen(b);
      return;
    }
    b.zug.punkte.push(druck.start);
    if (b.zug.art === "kreis" && b.zug.punkte.length === 2) abschliessen(b);
    else vorschauZeichnen(b);
  }

  function zeigerAbgebrochen(ereignis) {
    if (bindung && ereignis.currentTarget === bindung.svg) abbrechen(bindung);
  }

  /**
   * Bindet den Stift an das SVG der Szene. `optionen`: `werkzeug()`, `farbe()`, `grenzen`, `fertig(art, weltpunkte)`,
   * optional `nichts()`, `anhalten()`, `weglegen()`, `rueckgaengig()`, `loeschen()`.
   */
  function anbinden(svg, proj, optionen) {
    if (bindung && bindung.svg !== svg) abbrechen(bindung);
    bindung = { svg, proj, optionen, zug: null };
    svg.addEventListener("pointerdown", zeigerRunter);
    svg.addEventListener("pointermove", zeigerBewegt);
    svg.addEventListener("pointerup", zeigerHoch);
    svg.addEventListener("pointercancel", zeigerAbgebrochen);
    aktualisieren();
  }

  /** Gibt es in der Szene einen Schritt zum Zuruecknehmen? */
  function kannZurueck(v, szene) {
    return Boolean(v && v.schritte.get(szeneSchluessel(szene))?.length);
  }

  /**
   * Werkzeugleiste des Leads ueber der Szene: Linie, Pfeil, Kreis, Farben, Rueckgaengig, "Zeichnungen loeschen".
   * Texte aus `lead_plan.stift`.
   */
  function leiste(z, aktion) {
    const t = (schluessel) => App.t(`lead_plan.stift.${schluessel}`);
    const knopf = (klasse, text, tun, an = null) => {
      const k = Dom.el("button", klasse, text);
      k.type = "button";
      k.addEventListener("click", tun);
      if (an !== null) k.setAttribute("aria-pressed", String(an));
      return k;
    };
    const werkzeuge = z.arten.map((art) => {
      const an = z.werkzeug === art;
      const k = knopf(`chip st-werkzeug${an ? " an" : ""}`, t(`art.${art}`), () => aktion.werkzeug(an ? null : art), an);
      k.dataset.werkzeug = art;
      return k;
    });
    const farben = z.farben.map((f) => {
      const k = knopf(`chip st-farbe st-${f}${z.farbe === f ? " an" : ""}`, t(`farben.${f}`), () => aktion.farbe(f), z.farbe === f);
      k.dataset.farbe = f;
      return k;
    });
    const zurueck = knopf("text-link", t("rueckgaengig"), aktion.rueckgaengig);
    zurueck.disabled = !z.zurueck;
    const leeren = knopf("text-link", t("leeren"), aktion.leeren);
    leeren.disabled = !z.zahl;
    const gruppe = Dom.mit("div", "st-leiste", Dom.el("span", "label", t("zeichnen")), ...werkzeuge,
      Dom.el("span", "label", t("farbe")), ...farben, Dom.mit("span", "lp-knoepfe", zurueck, leeren));
    gruppe.setAttribute("role", "group");
    gruppe.setAttribute("aria-label", t("zeichnen"));
    return gruppe;
  }

  /** Nach einem Wechsel des Werkzeugs: Fadenkreuz an oder aus, ein halber Strich faellt weg. */
  function aktualisieren() {
    if (!bindung) return;
    abbrechen(bindung);
    bindung.svg.classList.toggle("st-aktiv", Boolean(bindung.optionen.werkzeug()));
  }

  // Die Huelle (kern shell.js) faengt Klicks auf erklaerte Teile der Karte schon in der Aufnahmephase am document ab.
  // Mit Stift gehoert der Klick dem Strich, darum hoert der Stift noch davor am window.
  for (const art of ["click", "dblclick"]) {
    window.addEventListener(art, (ereignis) => {
      const b = bindung;
      if (!aktiv(b) || !(ereignis.target instanceof Element) || !b.svg.contains(ereignis.target)) return;
      ereignis.stopImmediatePropagation();
      ereignis.preventDefault();
      if (art === "dblclick" && b.zug && b.zug.punkte.length >= 2) abschliessen(b);
    }, true);
  }

  // Esc, Enter, Strg+Z und Entf, solange die Szene des Leads zu sehen ist; Felder und Dialoge behalten ihre Tasten.
  document.addEventListener("keydown", (ereignis) => {
    const b = bindung;
    if (!b || !b.svg.isConnected || imFeld(ereignis.target)) return;
    const o = b.optionen;
    let erledigt = true;
    if (ereignis.key === "Escape" && b.zug) abbrechen(b);
    else if (ereignis.key === "Escape" && o.werkzeug() && o.weglegen) o.weglegen();
    else if (ereignis.key === "Enter" && b.zug && b.zug.punkte.length >= 2) abschliessen(b);
    else if (ereignis.key.toLowerCase() === "z" && (ereignis.ctrlKey || ereignis.metaKey)) erledigt = o.rueckgaengig?.() === true;
    else if (ereignis.key === "Delete") erledigt = o.loeschen?.() === true;
    else erledigt = false;
    if (erledigt) {
      ereignis.stopImmediatePropagation();
      ereignis.preventDefault();
    }
  }, true);

  return { vereinfachen, inWelt, verlauf, hinzufuegen, entfernen, rueckgaengig, kannZurueck, leiste, anbinden, aktualisieren };
})();

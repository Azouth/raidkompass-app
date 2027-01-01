/* Zeichen-Engine der Boss-Guides, Teil 3: setzt die Beschriftungen einer Szene ohne Ueberlappung (Platz rund um
   das Objekt, Leitlinie, Platz schaffen) und misst Textbreiten. Laedt nach arena_teile.js und nutzt dessen
   Zeichenhilfen (`ArenaTeile.intern`); es gelten die Regeln aus arena_grund.js. */

const ArenaBeschriftung = (() => {
  const { el, polar } = ArenaGrund;
  const { rund } = ArenaGrund.pruefen;
  const { SEITEN, aufDenWeg, flaecheVon, imBild, kasten, kreisImBild, p } = ArenaTeile.intern;
  const t = (schluessel, werte) => App.t(`arena.${schluessel}`, werte);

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

  return { textBreite, auspraegung, setzen: beschriftungenSetzen };
})();

/* Gelaende unter der Arena-Skizze, prozedural gemalt (Hoehle in Draufsicht, fester Startwert aus dem Slug) oder
   als eigenes Bild `gelaende/<slug>.webp`.
   - `holen(arena, proj, groesse)` liefert Promise<{grund, gift, rechteck, herkunft} | null>.
   - `einsetzen(svg, ergebnis, proj, giftKreise)` setzt das Bild in die Ebene `gelaende`.
   - `quelle(art)` erzwingt "prozedural" oder "bild". */

const Gelaende = (() => {
  "use strict";

  const TAU = Math.PI * 2;
  const STANDARD_BREITE = 2400;
  const RASTER = 4; // Abstandsfelder: eine Zelle sind 4 Bildpixel
  const GROB = 8; // grobe Rauschfelder: eine Zelle sind 8 Bildpixel
  const GRUND = 2; // Grundbild (Hoehe, Farbe, Licht): ein Pixel sind 2 Bildpixel

  // Richtung zum Licht: x nach rechts (Osten), y nach unten (Sueden), z nach oben. Licht von Nordwesten, etwa 36 Grad hoch.
  const LICHT = normiere3(-0.5, -0.62, 0.6);
  const LICHT_FLACH = normiere2(LICHT[0], LICHT[1]);
  const LICHT_STEIGUNG = LICHT[2] / Math.hypot(LICHT[0], LICHT[1]);

  // Stil fuer den laufenden Malvorgang (konfig/gelaende.json, Felder dort unter `_felder`). `malen` setzt ihn zu
  // Beginn; gemalt wird in einem Zug ohne Unterbrechung, daher sieht jeder Malschritt denselben Stil.
  let STIL = null;
  let FARBE = null;
  let FARN = null;
  let SPOREN = null;

  // ---------------------------------------------------------------------------------------------------------------
  // Kleine Helfer

  function normiere3(x, y, z) {
    const l = Math.hypot(x, y, z) || 1;
    return [x / l, y / l, z / l];
  }

  function normiere2(x, y) {
    const l = Math.hypot(x, y) || 1;
    return [x / l, y / l];
  }

  /** Weicher Uebergang von 0 (v <= a) nach 1 (v >= b). */
  function glatt(a, b, v) {
    const t = Math.min(1, Math.max(0, (v - a) / (b - a)));
    return t * t * (3 - 2 * t);
  }

  function rgb(c, hell = 1, alpha = 1) {
    const r = Math.max(0, Math.min(255, Math.round(c[0] * hell)));
    const g = Math.max(0, Math.min(255, Math.round(c[1] * hell)));
    const b = Math.max(0, Math.min(255, Math.round(c[2] * hell)));
    return alpha >= 1 ? `rgb(${r},${g},${b})` : `rgba(${r},${g},${b},${alpha.toFixed(3)})`;
  }

  function mische(a, b, t) {
    return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t];
  }

  function vieleckPfad(ctx, punkte) {
    ctx.moveTo(punkte[0][0], punkte[0][1]);
    for (let i = 1; i < punkte.length; i++) ctx.lineTo(punkte[i][0], punkte[i][1]);
    ctx.closePath();
  }

  function leinwand(breite, hoehe) {
    const c = document.createElement("canvas");
    c.width = breite;
    c.height = hoehe;
    return c;
  }

  // ---------------------------------------------------------------------------------------------------------------
  // Zufall und Rauschen (deterministisch)

  /** Zufallsgenerator mit festem Startwert (mulberry32): gleiche Zahl, gleiche Folge, Werte 0..1. */
  function zufallsquelle(startwert) {
    let a = startwert >>> 0;
    return () => {
      a = (a + 0x6d2b79f5) >>> 0;
      let t = a;
      t = Math.imul(t ^ (t >>> 15), t | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  /** Glattes Rauschen (Perlin-Art), Werte etwa -1..1. `fbm` legt mehrere Groessen uebereinander (grob bis fein). */
  function rauschquelle(zufall) {
    const reihe = Array.from({ length: 256 }, (_, i) => i);
    for (let i = 255; i > 0; i--) {
      const j = Math.floor(zufall() * (i + 1));
      [reihe[i], reihe[j]] = [reihe[j], reihe[i]];
    }
    const perm = new Uint8Array(512);
    for (let i = 0; i < 512; i++) perm[i] = reihe[i & 255];
    const gx = new Float32Array(256);
    const gy = new Float32Array(256);
    for (let i = 0; i < 256; i++) {
      const w = zufall() * TAU;
      gx[i] = Math.cos(w);
      gy[i] = Math.sin(w);
    }

    function rausch(x, y) {
      const xi = Math.floor(x);
      const yi = Math.floor(y);
      const fx = x - xi;
      const fy = y - yi;
      const a = perm[xi & 255] + (yi & 255);
      const b = perm[(xi + 1) & 255] + (yi & 255);
      const g00 = perm[a];
      const g01 = perm[a + 1];
      const g10 = perm[b];
      const g11 = perm[b + 1];
      const u = fx * fx * fx * (fx * (fx * 6 - 15) + 10);
      const v = fy * fy * fy * (fy * (fy * 6 - 15) + 10);
      const n00 = gx[g00] * fx + gy[g00] * fy;
      const n10 = gx[g10] * (fx - 1) + gy[g10] * fy;
      const n01 = gx[g01] * fx + gy[g01] * (fy - 1);
      const n11 = gx[g11] * (fx - 1) + gy[g11] * (fy - 1);
      const unten = n00 + u * (n10 - n00);
      const oben = n01 + u * (n11 - n01);
      return (unten + v * (oben - unten)) * 1.45;
    }

    function fbm(x, y, oktaven) {
      let summe = 0;
      let amp = 1;
      let norm = 0;
      for (let o = 0; o < oktaven; o++) {
        summe += amp * rausch(x + o * 17.31, y - o * 9.13);
        norm += amp;
        amp *= 0.5;
        x *= 2.03;
        y *= 2.03;
      }
      return summe / norm;
    }

    return { rausch, fbm };
  }

  /** Feld auf einem Gitter (Zelle = `zelle` Bildpixel), bilinear abgetastet. `ort` merkt sich die Gewichte, damit
      mehrere Felder am selben Punkt nur einmal gerechnet werden. */
  function gitter(breite, hoehe, zelle) {
    const gw = Math.ceil(breite / zelle) + 1;
    const gh = Math.ceil(hoehe / zelle) + 1;
    let o = 0;
    let u = 0;
    let v = 0;
    return {
      gw,
      gh,
      zelle,
      neu: () => new Float32Array(gw * gh),
      mitte: (i, j) => [(i + 0.5) * zelle, (j + 0.5) * zelle],
      ort(x, y) {
        let fx = x / zelle - 0.5;
        let fy = y / zelle - 0.5;
        fx = fx < 0 ? 0 : fx > gw - 1.001 ? gw - 1.001 : fx;
        fy = fy < 0 ? 0 : fy > gh - 1.001 ? gh - 1.001 : fy;
        const i = fx | 0;
        const j = fy | 0;
        u = fx - i;
        v = fy - j;
        o = j * gw + i;
      },
      wert(feld) {
        const a = feld[o] + (feld[o + 1] - feld[o]) * u;
        const b = feld[o + gw] + (feld[o + gw + 1] - feld[o + gw]) * u;
        return a + (b - a) * v;
      },
    };
  }

  // ---------------------------------------------------------------------------------------------------------------
  // Umriss, Gaenge und Abstandsfelder

  function punktVon(p) {
    return Array.isArray(p) ? [Number(p[0]), Number(p[1])] : [Number(p.x), Number(p.y)];
  }

  /** Bildrahmen: EI-Koordinaten (Y nach Norden) -> Pixel des Ausgabebilds (Y nach unten). */
  function rahmenVon(bild, breite) {
    const [x0, y0, x1, y1] = bild.rechteck.map(Number);
    const hoehe = Math.round((breite * Number(bild.hoehe)) / Number(bild.breite));
    const sx = breite / (x1 - x0);
    const sy = hoehe / (y1 - y0);
    return { breite, hoehe, proEinheit: (sx + sy) / 2, zuBild: ([x, y]) => [(x - x0) * sx, (y1 - y) * sy] };
  }

  /** Geschlossene, gleichmaessig abgetastete Kurve (zentripetale Catmull-Rom) durch die Punkte. */
  function glatteKurve(roh, abstand) {
    const p = roh.filter((q, i) => i === 0 || Math.hypot(q[0] - roh[i - 1][0], q[1] - roh[i - 1][1]) > 0.5);
    if (p.length > 2 && Math.hypot(p[0][0] - p.at(-1)[0], p[0][1] - p.at(-1)[1]) < 0.5) p.pop();
    const n = p.length;
    const aus = [];
    const abst = (a, b) => Math.sqrt(Math.hypot(b[0] - a[0], b[1] - a[1])) || 1e-4;
    for (let i = 0; i < n; i++) {
      const p0 = p[(i - 1 + n) % n];
      const p1 = p[i];
      const p2 = p[(i + 1) % n];
      const p3 = p[(i + 2) % n];
      const t01 = abst(p0, p1);
      const t12 = abst(p1, p2);
      const t23 = abst(p2, p3);
      const m1 = [0, 1].map(
        (d) => p2[d] - p1[d] + t12 * ((p1[d] - p0[d]) / t01 - (p2[d] - p0[d]) / (t01 + t12)),
      );
      const m2 = [0, 1].map(
        (d) => p2[d] - p1[d] + t12 * ((p3[d] - p2[d]) / t23 - (p3[d] - p1[d]) / (t12 + t23)),
      );
      const schritte = Math.max(1, Math.ceil(Math.hypot(p2[0] - p1[0], p2[1] - p1[1]) / abstand));
      for (let s = 0; s < schritte; s++) {
        const t = s / schritte;
        const t2 = t * t;
        const t3 = t2 * t;
        const h00 = 2 * t3 - 3 * t2 + 1;
        const h10 = t3 - 2 * t2 + t;
        const h01 = -2 * t3 + 3 * t2;
        const h11 = t3 - t2;
        aus.push([0, 1].map((d) => h00 * p1[d] + h10 * m1[d] + h01 * p2[d] + h11 * m2[d]));
      }
    }
    // Leicht glaetten, damit Stufen aus nachgezeichneten Vorlagen verschwinden.
    let kurve = aus;
    for (let durchgang = 0; durchgang < 2; durchgang++) {
      kurve = kurve.map((q, i) => {
        const a = kurve[(i - 1 + kurve.length) % kurve.length];
        const b = kurve[(i + 1) % kurve.length];
        return [(a[0] + 2 * q[0] + b[0]) / 4, (a[1] + 2 * q[1] + b[1]) / 4];
      });
    }
    return kurve;
  }

  /** Geschlossene Kurve aus geraden Stuecken (hoechstens `abstand` lang) durch die Punkte: Ecken bleiben Ecken. */
  function geradeKurve(roh, abstand) {
    const aus = [];
    roh.forEach((a, i) => {
      const b = roh[(i + 1) % roh.length];
      const schritte = Math.max(1, Math.ceil(Math.hypot(b[0] - a[0], b[1] - a[1]) / abstand));
      for (let s = 0; s < schritte; s++) aus.push([a[0] + ((b[0] - a[0]) * s) / schritte, a[1] + ((b[1] - a[1]) * s) / schritte]);
    });
    return aus;
  }

  function vorzeichenFlaeche(punkte) {
    let f = 0;
    for (let i = 0; i < punkte.length; i++) {
      const a = punkte[i];
      const b = punkte[(i + 1) % punkte.length];
      f += a[0] * b[1] - b[0] * a[1];
    }
    return f / 2;
  }

  /** Punkte entlang einer geschlossenen Kurve mit Aussennormale, etwa alle `abstand` Pixel. */
  function entlang(kurve, abstand, zufall, streuung = 0.4) {
    const aus = [];
    let rest = 0;
    for (let i = 0; i < kurve.length; i++) {
      const a = kurve[i];
      const b = kurve[(i + 1) % kurve.length];
      const l = Math.hypot(b[0] - a[0], b[1] - a[1]);
      if (l === 0) continue;
      const tx = (b[0] - a[0]) / l;
      const ty = (b[1] - a[1]) / l;
      let s = rest;
      while (s < l) {
        // Die Kurve laeuft im Uhrzeigersinn (Bildkoordinaten), darum zeigt (ty, -tx) nach aussen.
        aus.push({ x: a[0] + tx * s, y: a[1] + ty * s, nx: ty, ny: -tx });
        s += abstand * (1 - streuung / 2 + zufall() * streuung);
      }
      rest = s - l;
    }
    return aus;
  }

  /** Gang als Vieleck: vom Inneren der Hoehle durch die Wand bis aus dem Bild, mit Trichter an der Muendung. */
  function gangBauen(gang, rahmen, k, rq, index) {
    const mund = rahmen.zuBild(punktVon(gang.mitte));
    const w = (Number(gang.richtung ?? 90) * Math.PI) / 180;
    const d = [Math.cos(w), -Math.sin(w)];
    const q = [-d[1], d[0]];
    const halbe = (Number(gang.breite ?? 240) * rahmen.proEinheit) / 2;
    const laenge = Math.hypot(rahmen.breite, rahmen.hoehe);
    const links = [];
    const rechts = [];
    for (let s = -halbe * 1.4; s <= laenge; s += 8 * k) {
      const aussen = glatt(0, halbe * 3, s);
      const trichter = 1 + 0.5 * (1 - glatt(-halbe * 0.4, halbe * 1.6, s));
      const schwung = halbe * 0.45 * aussen * rq.rausch(s / (260 * k) + index * 7.7, 3.3);
      const hw = halbe * trichter * (1 + 0.12 * rq.rausch(s / (60 * k) + index * 3.1, 8.8));
      const c = [mund[0] + d[0] * s + q[0] * schwung, mund[1] + d[1] * s + q[1] * schwung];
      links.push([c[0] + q[0] * hw, c[1] + q[1] * hw]);
      rechts.push([c[0] - q[0] * hw, c[1] - q[1] * hw]);
    }
    const vieleck = [...links, ...[...rechts].reverse()];
    // Gleicher Drehsinn wie die Hoehle, sonst loeschen sich die Flaechen beim Fuellen gegenseitig aus.
    if (vorzeichenFlaeche(vieleck) < 0) vieleck.reverse();
    return { mund, d, q, halbe, links, rechts, vieleck };
  }

  /** Abstandstransformation (Felzenszwalb) in einer Zeile oder Spalte. */
  function abstand1d(f, n, d, v, z) {
    let k = 0;
    v[0] = 0;
    z[0] = -1e20;
    z[1] = 1e20;
    for (let q = 1; q < n; q++) {
      let s = (f[q] + q * q - (f[v[k]] + v[k] * v[k])) / (2 * q - 2 * v[k]);
      while (s <= z[k]) {
        k--;
        s = (f[q] + q * q - (f[v[k]] + v[k] * v[k])) / (2 * q - 2 * v[k]);
      }
      k++;
      v[k] = q;
      z[k] = s;
      z[k + 1] = 1e20;
    }
    k = 0;
    for (let q = 0; q < n; q++) {
      while (z[k + 1] < q) k++;
      d[q] = (q - v[k]) * (q - v[k]) + f[v[k]];
    }
  }

  /** Abstand jeder Rasterzelle zur naechsten Zelle mit maske == ziel (in Zellen). */
  function abstandZu(maske, gw, gh, ziel) {
    const g = new Float64Array(gw * gh);
    for (let i = 0; i < g.length; i++) g[i] = maske[i] === ziel ? 0 : 1e20;
    const n = Math.max(gw, gh);
    const f = new Float64Array(n);
    const d = new Float64Array(n);
    const v = new Int32Array(n);
    const z = new Float64Array(n + 1);
    for (let x = 0; x < gw; x++) {
      for (let y = 0; y < gh; y++) f[y] = g[y * gw + x];
      abstand1d(f, gh, d, v, z);
      for (let y = 0; y < gh; y++) g[y * gw + x] = d[y];
    }
    for (let y = 0; y < gh; y++) {
      for (let x = 0; x < gw; x++) f[x] = g[y * gw + x];
      abstand1d(f, gw, d, v, z);
      for (let x = 0; x < gw; x++) g[y * gw + x] = Math.sqrt(d[x]);
    }
    return g;
  }

  /** Vorzeichenbehafteter Abstand zur Kante der gefuellten Vielecke, in Bildpixeln: + innen, - aussen. */
  function abstandsfeld(vielecke, breite, hoehe) {
    const raster = gitter(breite, hoehe, RASTER);
    const { gw, gh } = raster;
    const c = leinwand(gw, gh);
    const ctx = c.getContext("2d", { willReadFrequently: true });
    ctx.scale(1 / RASTER, 1 / RASTER);
    ctx.fillStyle = "#fff";
    ctx.beginPath();
    for (const v of vielecke) vieleckPfad(ctx, v);
    ctx.fill("nonzero");
    const pixel = ctx.getImageData(0, 0, gw, gh).data;
    const maske = new Uint8Array(gw * gh);
    for (let i = 0; i < maske.length; i++) maske[i] = pixel[i * 4 + 3] > 127 ? 1 : 0;
    const zuInnen = abstandZu(maske, gw, gh, 1);
    const zuAussen = abstandZu(maske, gw, gh, 0);
    const feld = raster.neu();
    for (let i = 0; i < feld.length; i++) {
      feld[i] = (maske[i] ? zuAussen[i] - 0.5 : -(zuInnen[i] - 0.5)) * RASTER;
    }
    const lesen = (x, y) => {
      raster.ort(x, y);
      return raster.wert(feld);
    };
    return { feld, gw, gh, lesen };
  }

  // ---------------------------------------------------------------------------------------------------------------
  // Welt: alles, was die Malschritte gemeinsam brauchen

  function weltBauen(daten, optionen) {
    const breite = Math.round(optionen.breite ?? STANDARD_BREITE);
    const startwert = Number(optionen.startwert) >>> 0;
    const rahmen = rahmenVon(daten.bild, breite);
    const W = rahmen.breite;
    const H = rahmen.hoehe;
    // Groessen sind fuer 2400 Pixel auf 3960 Einheiten gewaehlt; mit `massstab` wachsen sie mit Pixeln je Einheit, damit
    // ein Fels in jedem Ausschnitt gleich gross in der Welt ist.
    const k = optionen.massstab ?? W / STANDARD_BREITE;
    const rq = rauschquelle(zufallsquelle(startwert ^ 0x5bd1e995));
    // Eigene Folge je Malschritt: Aendert sich ein Schritt, bleiben die anderen gleich.
    const zufall = (nr) => zufallsquelle((startwert + nr * 7919) >>> 0);

    // Jede Bodenflaeche als eigene Kurve, alle im selben Drehsinn, damit sie sich beim Fuellen vereinigen. Nur eine
    // Felswand wird geglaettet; gebaute Raender (Mauer, Kante) behalten ihre Ecken, sonst wuerde ein Sechseck rund.
    const kurveVon = STIL.rand === "fels" ? glatteKurve : geradeKurve;
    const kurven = daten.flaechen.map((f) => {
      const kurve = kurveVon(f.map(punktVon).map(rahmen.zuBild), 5 * k);
      return vorzeichenFlaeche(kurve) < 0 ? kurve.reverse() : kurve;
    });
    const gaenge = (daten.gaenge || []).map((g, i) => gangBauen(g, rahmen, k, rq, i));
    const hoehle = abstandsfeld(kurven, W, H);
    const alles = abstandsfeld([...kurven, ...gaenge.map((g) => g.vieleck)], W, H);

    // Grobe Rauschfelder (alles, was sich erst ueber 100 Pixel und mehr aendert), einmal auf dem 8-Pixel-Gitter.
    const grob = gitter(W, H, GROB);
    const feld = {};
    for (const name of ["kante", "uneben", "feucht", "moos", "fleck", "platten", "warm", "felsMoos", "grat"]) {
      feld[name] = grob.neu();
    }
    for (let j = 0; j < grob.gh; j++) {
      for (let i = 0; i < grob.gw; i++) {
        const [x, y] = grob.mitte(i, j);
        const o = j * grob.gw + i;
        feld.kante[o] = 15 * k * rq.fbm(x / (95 * k), y / (95 * k), 3);
        feld.uneben[o] = 9 * k * rq.fbm(x / (260 * k), y / (260 * k), 3) + 1.8 * k * rq.rausch(x / (55 * k) + 5.3, y / (55 * k) - 2.1);
        feld.feucht[o] = rq.fbm(x / (430 * k) + 3.1, y / (430 * k) - 8.4, 2);
        feld.moos[o] = rq.fbm(x / (230 * k) - 7.7, y / (230 * k) + 1.3, 3);
        feld.fleck[o] = rq.fbm(x / (130 * k) + 21.5, y / (130 * k) - 3.3, 2);
        feld.platten[o] = rq.fbm(x / (520 * k) + 40.4, y / (520 * k) - 17.7, 2);
        feld.warm[o] = rq.rausch(x / (160 * k) + 11.1, y / (160 * k) + 2.9);
        feld.felsMoos[o] = rq.fbm(x / (120 * k) - 3.3, y / (120 * k) - 9.9, 2);
        feld.grat[o] = 1 - Math.abs(rq.rausch(x / (75 * k) - 4.4, y / (75 * k) + 8.8));
      }
    }
    // Wandkante: wenige Pixel vor und zurueck, damit die Wand nach Fels aussieht und nicht nach gezogener Linie.
    const rauh = STIL.kante_rauh;
    const feinKante = (x, y) => rauh * 4.5 * k * rq.rausch(x / (19 * k) + 31.7, y / (19 * k) - 12.2);
    const wand = (x, y) => {
      const a = alles.lesen(x, y);
      grob.ort(x, y);
      return a + rauh * grob.wert(feld.kante) + feinKante(x, y);
    };
    const grobWert = (name, x, y) => {
      grob.ort(x, y);
      return grob.wert(feld[name]);
    };
    return { W, H, k, rq, zufall, kurven, gaenge, hoehle, alles, grob, feld, feinKante, wand, grobWert };
  }

  // ---------------------------------------------------------------------------------------------------------------
  // Schritt 3: Grundbild pro Pixel (Hoehe -> Licht, Farbe, Schatten)

  function grundbildMalen(ctx, welt) {
    const { W, H, k, rq, grob, feld, alles, feinKante } = welt;
    const B = STIL.boden;
    const bw = Math.ceil(W / GRUND);
    const bh = Math.ceil(H / GRUND);
    const n = bw * bh;
    const hoehe = new Float32Array(n);
    const wert = new Float32Array(n);
    const farbe = new Float32Array(n * 3);

    for (let j = 0; j < bh; j++) {
      const y = (j + 0.5) * GRUND;
      for (let i = 0; i < bw; i++) {
        const x = (i + 0.5) * GRUND;
        const o = j * bw + i;
        const abstand = alles.lesen(x, y);
        grob.ort(x, y);
        const w = abstand + STIL.kante_rauh * grob.wert(feld.kante) + feinKante(x, y);
        wert[o] = w;
        const fels = glatt(-4 * k, 7 * k, -w); // 0 Boden, 1 Fels
        let h = 0;
        let r = 0;
        let g = 0;
        let b = 0;
        if (fels < 1) {
          // Boden: sanfte Unebenheit, am Wandfuss ansteigender Geroellhang.
          const hang = 1 - glatt(0, 85 * k, w);
          const hb = grob.wert(feld.uneben) + B.hang * k * hang * hang;
          const feucht = glatt(0.2, 0.42, grob.wert(feld.feucht));
          const nah = 1 - glatt(30 * k, 320 * k, w);
          const moos = Math.min(1, glatt(0.02, 0.4, grob.wert(feld.moos)) * (0.2 + 0.95 * nah + 0.5 * feucht));
          const kies = Math.min(1, hang * (0.55 + 0.45 * rq.rausch(x / (28 * k) + 9.9, y / (28 * k) + 4.4)));
          const fleck = 0.5 + 0.5 * grob.wert(feld.fleck);
          const korn = 1 + B.korn * rq.rausch(x / (8 * k) + 0.7, y / (8 * k) + 0.3);
          // Farbe: Erde -> dunkle Flecken -> feucht -> Moos -> Kies am Wandfuss
          let cr = FARBE.erde[0];
          let cg = FARBE.erde[1];
          let cb = FARBE.erde[2];
          let t = fleck * B.fleck;
          cr += (FARBE.erdeDunkel[0] - cr) * t;
          cg += (FARBE.erdeDunkel[1] - cg) * t;
          cb += (FARBE.erdeDunkel[2] - cb) * t;
          t = feucht * B.feucht;
          cr += (FARBE.feucht[0] - cr) * t;
          cg += (FARBE.feucht[1] - cg) * t;
          cb += (FARBE.feucht[2] - cb) * t;
          t = moos * B.moos;
          cr += (FARBE.moos[0] - cr) * t;
          cg += (FARBE.moos[1] - cg) * t;
          cb += (FARBE.moos[2] - cb) * t;
          t = kies * B.kies;
          cr += (FARBE.kies[0] - cr) * t;
          cg += (FARBE.kies[1] - cg) * t;
          cb += (FARBE.kies[2] - cb) * t;
          t = 1 - fels;
          h += t * hb;
          r += t * cr * korn;
          g += t * cg * korn;
          b += t * cb * korn;
        }
        if (fels > 0 && STIL.aussen !== "fels") {
          const [ha, cr, cg, cb] = aussenPixel(welt, x, y, w);
          h += fels * ha;
          r += fels * cr;
          g += fels * cg;
          b += fels * cb;
        } else if (fels > 0) {
          // Fels: steile Wand, darueber zerkluefteter Grat.
          const grat = grob.wert(feld.grat);
          const grat2 = 1 - Math.abs(rq.rausch(x / (24 * k) + 2.2, y / (24 * k) - 6.6));
          const hf = 30 * k + 60 * k * glatt(0, 36 * k, -w) + 34 * k * grat * grat + 10 * k * grat2;
          const warm = 0.5 + 0.5 * grob.wert(feld.warm);
          const moos = glatt(0.25, 0.6, grob.wert(feld.felsMoos)) * grat * 0.7;
          const cr = FARBE.fels[0] + (FARBE.felsWarm[0] - FARBE.fels[0]) * warm;
          const cg = FARBE.fels[1] + (FARBE.felsWarm[1] - FARBE.fels[1]) * warm;
          const cb = FARBE.fels[2] + (FARBE.felsWarm[2] - FARBE.fels[2]) * warm;
          // Zwischen den Brocken soll der Fels wie eine dunkle Spalte wirken, nicht wie eine glatte Flaeche.
          const spalte = 0.5 + 0.32 * grat * grat2;
          h += fels * hf;
          r += fels * (cr + (FARBE.felsMoos[0] - cr) * moos) * spalte;
          g += fels * (cg + (FARBE.felsMoos[1] - cg) * moos) * spalte;
          b += fels * (cb + (FARBE.felsMoos[2] - cb) * moos) * spalte;
        }
        hoehe[o] = h;
        farbe[o * 3] = r;
        farbe[o * 3 + 1] = g;
        farbe[o * 3 + 2] = b;
      }
    }

    // Licht: Normale aus der Hoehe, dazu Umgebungsverdeckung am Wandfuss und Schlagschatten (Hoehenfeld abtasten).
    const bild = new ImageData(bw, bh);
    const px = bild.data;
    const schritte = [5, 12, 22, 36, 54, 78, 108, 144].map((s) => s * k);
    for (let j = 0; j < bh; j++) {
      for (let i = 0; i < bw; i++) {
        const o = j * bw + i;
        const il = i > 0 ? o - 1 : o;
        const ir = i < bw - 1 ? o + 1 : o;
        const jo = j > 0 ? o - bw : o;
        const ju = j < bh - 1 ? o + bw : o;
        const dx = (hoehe[ir] - hoehe[il]) / ((ir - il || 1) * GRUND);
        const dy = (hoehe[ju] - hoehe[jo]) / (((ju - jo) / bw || 1) * GRUND);
        const d = (-dx * LICHT[0] - dy * LICHT[1] + LICHT[2]) / Math.sqrt(dx * dx + dy * dy + 1);
        let schatten = 0;
        const h0 = hoehe[o];
        for (const s of schritte) {
          const si = Math.round(i + (LICHT_FLACH[0] * s) / GRUND);
          const sj = Math.round(j + (LICHT_FLACH[1] * s) / GRUND);
          if (si < 0 || sj < 0 || si >= bw || sj >= bh) break;
          const ueber = hoehe[sj * bw + si] - h0 - s * LICHT_STEIGUNG;
          if (ueber > 0) schatten = Math.max(schatten, Math.min(1, ueber / (10 * k)));
        }
        const w = wert[o];
        const verdeckung = w > 0 ? 1 - B.verdeckung + B.verdeckung * glatt(0, 140 * k, w) : 0.85 + 0.15 * glatt(0, 60 * k, -w);
        const licht = (0.36 + (0.64 * Math.max(0, d) * (1 - 0.75 * schatten)) / LICHT[2]) * verdeckung;
        // Schatten etwas kuehler, Licht etwas waermer.
        const kuehl = 1 - Math.min(1, licht);
        const q = o * 4;
        px[q] = farbe[o * 3] * licht * (1 - 0.08 * kuehl);
        px[q + 1] = farbe[o * 3 + 1] * licht * (1 - 0.02 * kuehl);
        px[q + 2] = farbe[o * 3 + 2] * licht * (1 + 0.1 * kuehl);
        px[q + 3] = 255;
      }
    }
    const klein = leinwand(bw, bh);
    klein.getContext("2d").putImageData(bild, 0, 0);
    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(klein, 0, 0, bw * GRUND, bh * GRUND);
  }

  /**
   * Umgebung ausserhalb der Arena: dunkelster und hellster Ton. Der hellste bleibt unter Leuchtdichte 0,07, damit
   * weisse Namen lesbar bleiben.
   */
  const UMGEBUNG = {
    miasma: [[9, 5, 23], [101, 51, 125]], wolken: [[15, 20, 36], [46, 54, 74]],
    treibsand: [[64, 33, 18], [97, 70, 33]], lava: [[45, 10, 21], [132, 47, 3]],
    wasser: [[4, 29, 55], [16, 82, 96]], seelenstrom: [[13, 14, 38], [47, 78, 100]],
    halle: [[13, 17, 26], [52, 59, 67]], moos: [[7, 19, 21], [54, 82, 44]],
    kristalle: [[11, 12, 31], [51, 38, 64]], schatz: [[30, 18, 19], [103, 67, 30]],
    abgrund: [[3, 5, 12], [27, 38, 59]], leere: [[2, 4, 14], [29, 26, 58]],
    sporen: [[16, 11, 27], [78, 46, 83]],
  };

  /**
   * Hoehe und Farbe ausserhalb des Bodens, wo kein Fels ist: eine Mauerkrone, dann tiefer Nebel oder Wasser. `w` ist
   * der Wandabstand (negativ draussen).
   */
  function aussenPixel(welt, x, y, w) {
    const { k, rq, grob, feld } = welt;
    const d = -w;
    const mauer = STIL.mauer;
    if (STIL.rand === "mauer" && d < mauer.breite * k) {
      // Mauerkrone: flache, leicht fleckige Steinlage; die Innenkante wirft den Schatten auf den Boden.
      const fleck = 0.92 + 0.08 * grob.wert(feld.fleck) + 0.05 * rq.rausch(x / (14 * k), y / (14 * k));
      return [mauer.hoehe * k, FARBE.mauer[0] * fleck, FARBE.mauer[1] * fleck, FARBE.mauer[2] * fleck];
    }
    const art = STIL.umgebung;
    if (Object.hasOwn(UMGEBUNG, art)) {
      const [unten, oben] = UMGEBUNG[art];
      const wolke = grob.wert(feld.feucht) + .55 * grob.wert(feld.fleck);
      const wellig = ["wasser", "seelenstrom", "treibsand"].includes(art);
      const fluss = wellig ? rq.rausch(x / (62 * k), y / (10 * k) + 2 * wolke) : 0;
      let t = glatt(-.48, .55, wolke + fluss * .44);
      if (art === "lava") t = .25 + .75 * (1 - glatt(.02, .38, Math.abs(wolke)));
      if (art === "halle") {
        const reihe = Math.floor(y / (48 * k));
        t *= (x / k + reihe * 48) % 96 < 2 || y / k % 48 < 2 ? .14 : .88;
      }
      const licht = .46 + .54 * glatt(0, 76 * k, d);
      const c = mische(unten, oben, t * licht);
      return [(-STIL.tiefe + 2 * fluss) * k, ...c];
    }
    if (STIL.aussen === "wasser") {
      // Kleine Wellen quer zum Licht, am Ufer ein heller Saum.
      const welle = 0.5 + 0.5 * rq.rausch(x / (34 * k) + 1.7, y / (13 * k) - 4.1);
      const saum = 1 - glatt(0, 9 * k, d);
      const c = mische(mische(FARBE.wasser, FARBE.wasserHell, welle * 0.6), FARBE.gischt, saum * 0.55);
      return [-6 * k + 2 * k * welle, c[0], c[1], c[2]];
    }
    const nebel = glatt(-0.25, 0.55, grob.wert(feld.feucht) + 0.6 * grob.wert(feld.fleck));
    const c = mische(FARBE.tiefe, FARBE.nebel, nebel);
    return [-STIL.tiefe * k, c[0], c[1], c[2]];
  }

  // ---------------------------------------------------------------------------------------------------------------
  // Schritt 4: Zeichnungen (Brocken, Farne, Bodenteile)

  /** Facettierter Felsbrocken, Licht von Nordwesten. Grosse Brocken haben einen zweiten Facettenring. */
  function brocken(ctx, x, y, r, zz, k, stil = {}) {
    const n = r < 9 * k ? 5 + Math.floor(zz() * 2) : 7 + Math.floor(zz() * 3);
    const dreh = zz() * TAU;
    const streck = 0.7 + zz() * 0.3;
    const ca = Math.cos(dreh);
    const sa = Math.sin(dreh);
    const aussen = [];
    for (let i = 0; i < n; i++) {
      const a = ((i + (zz() - 0.5) * 0.55) * TAU) / n;
      const rr = r * (0.8 + zz() * 0.28);
      const lx = Math.cos(a) * rr;
      const ly = Math.sin(a) * rr * streck;
      aussen.push([x + lx * ca - ly * sa, y + lx * sa + ly * ca, 0]);
    }
    const hoch = r * (0.55 + zz() * 0.35);
    const gipfel = [x + (zz() - 0.5) * r * 0.35, y + (zz() - 0.5) * r * 0.35, hoch];
    const ringe = r > 13 * k;
    const innen = ringe
      ? aussen.map((p) => [
          gipfel[0] + (p[0] - gipfel[0]) * 0.55 + (zz() - 0.5) * r * 0.12,
          gipfel[1] + (p[1] - gipfel[1]) * 0.55 + (zz() - 0.5) * r * 0.12,
          hoch * (0.6 + zz() * 0.22),
        ])
      : null;
    const grund = stil.farbe ?? mische(FARBE.fels, FARBE.felsWarm, zz());
    const hell = stil.hell ?? 1;
    const moos = stil.moos ?? 0;
    const fuge = Math.min(3.2 * k, r * 0.4);

    // Dunkle Fuge, wo der Brocken aufliegt, und eine mittlere Grundfarbe gegen Haarlinien zwischen den Facetten.
    ctx.beginPath();
    vieleckPfad(ctx, aussen);
    ctx.lineWidth = fuge;
    ctx.strokeStyle = "rgba(6,7,9,0.45)";
    ctx.stroke();
    ctx.fillStyle = rgb(grund, 0.62 * hell);
    ctx.fill();

    const facette = (a, b, c) => {
      const ux = b[0] - a[0];
      const uy = b[1] - a[1];
      const uz = b[2] - a[2];
      const vx = c[0] - a[0];
      const vy = c[1] - a[1];
      const vz = c[2] - a[2];
      let nx = uy * vz - uz * vy;
      let ny = uz * vx - ux * vz;
      let nz = ux * vy - uy * vx;
      if (nz < 0) {
        nx = -nx;
        ny = -ny;
        nz = -nz;
      }
      const l = Math.hypot(nx, ny, nz) || 1;
      const d = Math.max(0, (nx * LICHT[0] + ny * LICHT[1] + nz * LICHT[2]) / l);
      const f = (0.3 + (0.78 * d) / LICHT[2]) * hell * (0.94 + zz() * 0.12);
      let c0 = grund;
      if (moos > 0 && nz / l > 0.72) c0 = mische(grund, FARBE.felsMoos, Math.min(1, moos * (nz / l - 0.6) * 3));
      ctx.beginPath();
      ctx.moveTo(a[0], a[1]);
      ctx.lineTo(b[0], b[1]);
      ctx.lineTo(c[0], c[1]);
      ctx.closePath();
      ctx.fillStyle = rgb(c0, f);
      ctx.fill();
    };
    for (let i = 0; i < n; i++) {
      const j = (i + 1) % n;
      if (ringe) {
        facette(aussen[i], aussen[j], innen[j]);
        facette(aussen[i], innen[j], innen[i]);
        facette(innen[i], innen[j], gipfel);
      } else {
        facette(aussen[i], aussen[j], gipfel);
      }
    }
    if (r < 4 * k) return;
    // Feine Kontur, die Kanten zum Licht bekommen einen hellen Saum.
    ctx.beginPath();
    vieleckPfad(ctx, aussen);
    ctx.lineWidth = Math.min(1.1 * k, r * 0.15);
    ctx.strokeStyle = "rgba(8,10,12,0.55)";
    ctx.stroke();
    ctx.beginPath();
    for (let i = 0; i < n; i++) {
      const a = aussen[i];
      const b = aussen[(i + 1) % n];
      const ex = b[1] - a[1];
      const ey = -(b[0] - a[0]);
      const zumLicht = (ex * LICHT_FLACH[0] + ey * LICHT_FLACH[1]) / (Math.hypot(ex, ey) || 1);
      if (zumLicht > 0.35) {
        ctx.moveTo(a[0], a[1]);
        ctx.lineTo(b[0], b[1]);
      }
    }
    ctx.lineWidth = 1.1 * k;
    ctx.strokeStyle = `rgba(214,220,210,${(0.16 * hell).toFixed(3)})`;
    ctx.stroke();
  }

  /** Schatten eines Brockens (auf die Schattenebene, wird spaeter weichgezeichnet). */
  function brockenSchatten(ctx, x, y, r) {
    const s = r * 0.55;
    ctx.beginPath();
    ctx.ellipse(x - LICHT_FLACH[0] * s, y - LICHT_FLACH[1] * s, r * 1.05, r * 0.9, 0.6, 0, TAU);
    ctx.fill();
  }

  /** Farn von oben gesehen: Wedel strahlen aus der Mitte, jeder mit Fiederblaettchen. */
  function farn(ctx, x, y, laenge, zz, k, stil = {}) {
    if (!FARN.length) return; // Stil ohne Farne (Fels in Wueste oder Eis)
    const wedel = 6 + Math.floor(zz() * 5);
    const start = zz() * TAU;
    const hell = stil.hell ?? 1;
    const richtung = stil.richtung; // bevorzugte Wuchsrichtung (z. B. zur Hoehle hin), sonst rundum
    const lichtWinkel = Math.atan2(LICHT_FLACH[1], LICHT_FLACH[0]);
    const liste = [];
    for (let i = 0; i < wedel; i++) {
      let a = start + ((i + (zz() - 0.5) * 0.5) * TAU) / wedel;
      if (richtung !== undefined && i < wedel * 0.6) a = richtung + (zz() - 0.5) * 2.2;
      liste.push([a, laenge * (0.6 + zz() * 0.5), (zz() - 0.5) * 0.9, FARN[Math.floor(zz() * FARN.length)]]);
    }
    for (const [a, l, bieg, farbe] of liste) {
      wedelMalen(ctx, x, y, a, l, bieg, k, farbe, hell * (0.84 + 0.22 * Math.cos(a - lichtWinkel)));
    }
  }

  function wedelMalen(ctx, x, y, a, l, bieg, k, farbe, hell) {
    const schritte = 14;
    const rippe = [];
    let px = x;
    let py = y;
    let w = a;
    for (let s = 0; s <= schritte; s++) {
      rippe.push([px, py, w]);
      w += bieg / schritte;
      px += (Math.cos(w) * l) / schritte;
      py += (Math.sin(w) * l) / schritte;
    }
    const blaetter = (verschieben, farbeText) => {
      ctx.beginPath();
      for (let s = 2; s < schritte; s++) {
        const t = s / schritte;
        const [qx0, qy0, qw] = rippe[s];
        const qx = qx0 + verschieben;
        const qy = qy0 + verschieben;
        const lang = l * 0.3 * Math.pow(Math.sin(Math.PI * Math.min(1, t * 1.12)), 0.75) * (1 - 0.35 * t);
        if (lang < 1.2 * k) continue;
        for (const seite of [-1, 1]) {
          const bw = qw + seite * (1.05 - 0.3 * t);
          const tx = qx + Math.cos(bw) * lang;
          const ty = qy + Math.sin(bw) * lang;
          const breit = lang * 0.3;
          const mx = (qx + tx) / 2;
          const my = (qy + ty) / 2;
          const nx = -Math.sin(bw) * breit;
          const ny = Math.cos(bw) * breit;
          const vor = (l / schritte) * 0.8;
          ctx.moveTo(qx, qy);
          ctx.quadraticCurveTo(mx + nx, my + ny, tx, ty);
          ctx.quadraticCurveTo(mx - nx, my - ny, qx + Math.cos(qw) * vor, qy + Math.sin(qw) * vor);
        }
      }
      ctx.fillStyle = farbeText;
      ctx.fill();
    };
    blaetter(2.4 * k, "rgba(4,8,6,0.4)"); // Schatten des Wedels
    blaetter(0, rgb(farbe, hell));
    ctx.beginPath();
    ctx.moveTo(rippe[0][0], rippe[0][1]);
    for (const p of rippe) ctx.lineTo(p[0], p[1]);
    ctx.lineWidth = 1.1 * k;
    ctx.strokeStyle = rgb(mische(farbe, [150, 170, 120], 0.35), hell);
    ctx.stroke();
  }

  /** Feine Risse im Boden: verzweigte Linien, dunkel mit hellem Saum darunter (wirkt eingeritzt). */
  function riss(ctx, x, y, zz, k, staerke, glieder = 5 + Math.floor(zz() * 10)) {
    const linien = [];
    const wachsen = (sx, sy, a, n, tiefe) => {
      const p = [[sx, sy]];
      for (let i = 0; i < n; i++) {
        a += (zz() - 0.5) * 0.9;
        const l = (7 + zz() * 9) * k;
        sx += Math.cos(a) * l;
        sy += Math.sin(a) * l;
        p.push([sx, sy]);
        if (tiefe < 2 && zz() < 0.14) {
          wachsen(sx, sy, a + (zz() < 0.5 ? -1 : 1) * (0.6 + zz() * 0.6), 2 + Math.floor(zz() * 5), tiefe + 1);
        }
      }
      linien.push(p);
    };
    wachsen(x, y, zz() * TAU, glieder, 0);
    for (const [versatz, farbe, breite] of [
      [0.9 * k, `rgba(230,220,200,${(0.07 * staerke).toFixed(3)})`, 1.4 * k],
      [0, `rgba(14,12,10,${(0.4 * staerke).toFixed(3)})`, 1.4 * k],
    ]) {
      ctx.beginPath();
      for (const p of linien) {
        ctx.moveTo(p[0][0] + versatz, p[0][1] + versatz);
        for (const q of p) ctx.lineTo(q[0] + versatz, q[1] + versatz);
      }
      ctx.lineWidth = breite;
      ctx.strokeStyle = farbe;
      ctx.stroke();
    }
  }

  /** Feuchte Stelle mit flacher Pfuetze: dunkler, kuehler, mit Glanzkante auf der dem Licht abgewandten Seite. */
  function pfuetze(ctx, x, y, r, zz, rq, k) {
    const punkte = [];
    const versatz = zz() * 50;
    for (let i = 0; i < 48; i++) {
      const a = (i / 48) * TAU;
      const rr = r * (1 + 0.32 * rq.rausch(Math.cos(a) * 1.2 + versatz, Math.sin(a) * 1.2 + versatz));
      punkte.push([x + Math.cos(a) * rr, y + Math.sin(a) * rr * 0.72]);
    }
    const nasserRand = punkte.map(([px, py]) => [x + (px - x) * 1.5, y + (py - y) * 1.5]);
    ctx.beginPath();
    vieleckPfad(ctx, nasserRand);
    ctx.fillStyle = "rgba(16,18,20,0.2)";
    ctx.fill();
    ctx.beginPath();
    vieleckPfad(ctx, punkte);
    const verlauf = ctx.createRadialGradient(x + r * 0.35, y + r * 0.25, r * 0.1, x, y, r * 1.3);
    verlauf.addColorStop(0, "rgba(72,82,88,0.7)");
    verlauf.addColorStop(1, "rgba(20,25,29,0.78)");
    ctx.fillStyle = verlauf;
    ctx.fill();
    ctx.beginPath();
    let an = false;
    for (let i = 0; i <= punkte.length; i++) {
      const a = (i / punkte.length) * TAU;
      const p = punkte[i % punkte.length];
      if (Math.cos(a - 0.85) > 0.35) {
        if (!an) ctx.moveTo(p[0], p[1]);
        else ctx.lineTo(p[0], p[1]);
        an = true;
      } else an = false;
    }
    ctx.lineWidth = 1.6 * k;
    ctx.strokeStyle = "rgba(176,192,196,0.3)";
    ctx.stroke();
    for (let i = 0; i < 3; i++) {
      ctx.beginPath();
      const rx = r * (0.12 + zz() * 0.16);
      ctx.ellipse(x + (zz() - 0.3) * r * 0.6, y + (zz() - 0.3) * r * 0.4, rx, 1.1 * k, -0.25, 0, TAU);
      ctx.fillStyle = "rgba(190,205,210,0.14)";
      ctx.fill();
    }
  }

  /** Schneidet ein Vieleck an der Mittelsenkrechten zwischen s und n ab; uebrig bleibt die Seite von s (Voronoi). */
  function halbebene(vieleck, sx, sy, nx, ny) {
    const mx = (sx + nx) / 2;
    const my = (sy + ny) / 2;
    const dx = nx - sx;
    const dy = ny - sy;
    const seite = (p) => (p[0] - mx) * dx + (p[1] - my) * dy; // <= 0: Seite von s
    const aus = [];
    for (let i = 0; i < vieleck.length; i++) {
      const a = vieleck[i];
      const b = vieleck[(i + 1) % vieleck.length];
      const sa = seite(a);
      const sb = seite(b);
      if (sa <= 0) aus.push(a);
      if ((sa <= 0) !== (sb <= 0)) {
        const t = sa / (sa - sb);
        aus.push([a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]);
      }
    }
    return aus;
  }

  /**
   * Eine Steinplatte: leicht erhaben (Schatten nach Suedosten), Kanten zum Licht hell, abgewandte dunkel, dazu Poren
   * und manchmal ein Sprung. `ton` ist die Grundfarbe, `staerke` blendet am Gruppenrand aus.
   */
  function platteMalen(ctx, punkte, zz, k, ton, staerke, moos) {
    // Ecken leicht verrundet (verwittert): Kurven durch die Kantenmitten, die Punkte sind Kontrollpunkte.
    const pfad = new Path2D();
    const n = punkte.length;
    const mitte = (i) => [(punkte[i % n][0] + punkte[(i + 1) % n][0]) / 2, (punkte[i % n][1] + punkte[(i + 1) % n][1]) / 2];
    const start = mitte(n - 1);
    pfad.moveTo(start[0], start[1]);
    for (let i = 0; i < n; i++) {
      const m = mitte(i);
      pfad.quadraticCurveTo(punkte[i][0], punkte[i][1], m[0], m[1]);
    }
    pfad.closePath();
    let minX = Infinity;
    let minY = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;
    for (const [x, y] of punkte) {
      minX = Math.min(minX, x);
      minY = Math.min(minY, y);
      maxX = Math.max(maxX, x);
      maxY = Math.max(maxY, y);
    }
    if (moos > 0.05) {
      ctx.lineWidth = 7 * k;
      ctx.strokeStyle = `rgba(66,80,46,${(0.55 * moos * staerke).toFixed(3)})`;
      ctx.stroke(pfad);
    }
    ctx.save();
    ctx.translate(-LICHT_FLACH[0] * 2 * k, -LICHT_FLACH[1] * 2 * k);
    ctx.fillStyle = `rgba(10,9,8,${(0.4 * staerke).toFixed(3)})`;
    ctx.fill(pfad);
    ctx.restore();
    const verlauf = ctx.createLinearGradient(minX, minY, maxX, maxY);
    verlauf.addColorStop(0, rgb(ton, 1.1, 0.93 * staerke));
    verlauf.addColorStop(1, rgb(ton, 0.86, 0.93 * staerke));
    ctx.fillStyle = verlauf;
    ctx.fill(pfad);
    // Poren und Flecken, nur innerhalb der Platte
    ctx.save();
    ctx.clip(pfad);
    const flaeche = (maxX - minX) * (maxY - minY);
    // Poren nicht kleiner als `detail_k_min` erlaubt: winzige Poren sieht niemand, sie kosten in grossen Arenen aber
    // Hunderttausende Kreise.
    const kp = Math.max(k, STIL.detail_k_min);
    const poren = Math.round(flaeche / (55 * kp * kp));
    ctx.beginPath();
    for (let i = 0; i < poren; i++) {
      const x = minX + zz() * (maxX - minX);
      const y = minY + zz() * (maxY - minY);
      const r = (0.5 + zz() * 1.2) * kp;
      ctx.moveTo(x + r, y);
      ctx.arc(x, y, r, 0, TAU);
    }
    ctx.fillStyle = `rgba(30,28,26,${(0.3 * staerke).toFixed(3)})`;
    ctx.fill();
    for (let i = 0; i < 2; i++) {
      const x = minX + zz() * (maxX - minX);
      const y = minY + zz() * (maxY - minY);
      ctx.beginPath();
      ctx.ellipse(x, y, (6 + zz() * 14) * k, (4 + zz() * 8) * k, zz() * TAU, 0, TAU);
      ctx.fillStyle = zz() < 0.5 ? `rgba(0,0,0,${(0.08 * staerke).toFixed(3)})` : `rgba(255,248,230,${(0.05 * staerke).toFixed(3)})`;
      ctx.fill();
    }
    if (zz() < 0.3) riss(ctx, minX + zz() * (maxX - minX), minY + zz() * (maxY - minY), zz, k, 0.9 * staerke, 3);
    ctx.restore();
    // Kanten: zum Licht hell, abgewandt dunkel
    const hell = new Path2D();
    const dunkel = new Path2D();
    for (let i = 0; i < punkte.length; i++) {
      const a = punkte[i];
      const b = punkte[(i + 1) % punkte.length];
      const ex = b[1] - a[1];
      const ey = -(b[0] - a[0]);
      const zumLicht = (ex * LICHT_FLACH[0] + ey * LICHT_FLACH[1]) / (Math.hypot(ex, ey) || 1);
      const ziel = zumLicht > 0.1 ? hell : zumLicht < -0.1 ? dunkel : null;
      if (!ziel) continue;
      ziel.moveTo(a[0], a[1]);
      ziel.lineTo(b[0], b[1]);
    }
    ctx.lineWidth = 1.4 * k;
    ctx.strokeStyle = `rgba(232,226,212,${(0.26 * staerke).toFixed(3)})`;
    ctx.stroke(hell);
    ctx.strokeStyle = `rgba(12,11,10,${(0.42 * staerke).toFixed(3)})`;
    ctx.stroke(dunkel);
  }

  /** Feines Korn in voller Aufloesung (gekachelt, zwei Kachelgroessen gegen sichtbare Wiederholung). */
  function kornMuster(ctx, zz, k, kachel) {
    const n = Math.round(kachel / 2);
    const roh = leinwand(n, n);
    const daten = new ImageData(n, n);
    for (let i = 0; i < n * n; i++) {
      let v = 128 + (zz() - 0.5) * 70;
      if (zz() < 0.03) v -= 55;
      if (zz() < 0.02) v += 45;
      daten.data[i * 4] = v;
      daten.data[i * 4 + 1] = v;
      daten.data[i * 4 + 2] = v;
      daten.data[i * 4 + 3] = 255;
    }
    roh.getContext("2d").putImageData(daten, 0, 0);
    const groesse = Math.round(n * 2 * k);
    const fertig = leinwand(groesse, groesse);
    const fctx = fertig.getContext("2d");
    fctx.imageSmoothingEnabled = true;
    fctx.drawImage(roh, 0, 0, groesse, groesse);
    return ctx.createPattern(fertig, "repeat");
  }

  /** Viele kleine Punkte in wenigen Farben, je Farbe ein einziger Pfad (schnell). */
  function tupfen(ctx, punkte, farben) {
    const pfade = farben.map(() => new Path2D());
    for (const [x, y, r, f] of punkte) {
      pfade[f].moveTo(x + r, y);
      pfade[f].arc(x, y, r, 0, TAU);
    }
    farben.forEach((farbe, i) => {
      ctx.fillStyle = farbe;
      ctx.fill(pfade[i]);
    });
  }

  // ---------------------------------------------------------------------------------------------------------------
  // Malschritte

  /**
   * Steinplatten als Voronoi-Zellen in Gruppen; am Gruppenrand fehlen Platten, dort deckt Erde. Mit `deckung` 1
   * liegen sie dicht an dicht wie ein gelegter Boden.
   */
  function plattenMalen(ctx, welt) {
    const { W, H, k, wand, grobWert } = welt;
    const P = STIL.platten;
    const voll = P.deckung >= 1;
    const zz = welt.zufall(4);
    // In weitlaeufigen Arenen (kleines k) wuerden die Platten zu Koernern: unruhig und teuer. Darum eine Mindestgroesse.
    const g = Math.max(P.zelle * k, STIL.platte_min_px);
    const gw = Math.ceil(W / g) + 4;
    const gh = Math.ceil(H / g) + 4;
    const orte = [];
    for (let j = 0; j < gh; j++) {
      for (let i = 0; i < gw; i++) orte.push([(i - 2 + 0.1 + 0.8 * zz()) * g, (j - 2 + 0.1 + 0.8 * zz()) * g]);
    }
    for (let j = 2; j < gh - 2; j++) {
      for (let i = 2; i < gw - 2; i++) {
        const [sx, sy] = orte[j * gw + i];
        const w = wand(sx, sy);
        if (w < P.rand_frei * k) continue;
        const moos = glatt(0.1, 0.45, grobWert("moos", sx, sy)) * P.moos;
        const feld = voll ? 1 : glatt(0.06, 0.34, grobWert("platten", sx, sy)) * glatt(P.rand_frei * k, (P.rand_frei + 70) * k, w) * (1 - 0.5 * moos);
        const wahl = zz();
        if (!voll && (feld < 0.03 || wahl > feld * 0.8)) continue;
        let vieleck = [
          [sx - 2 * g, sy - 2 * g],
          [sx + 2 * g, sy - 2 * g],
          [sx + 2 * g, sy + 2 * g],
          [sx - 2 * g, sy + 2 * g],
        ];
        for (let dj = -2; dj <= 2; dj++) {
          for (let di = -2; di <= 2; di++) {
            if (di === 0 && dj === 0) continue;
            const [nx, ny] = orte[(j + dj) * gw + i + di];
            vieleck = halbebene(vieleck, sx, sy, nx, ny);
          }
        }
        // Fuge und Bruchstuecke: zur Mitte hin schrumpfen, am Gruppenrand staerker.
        const bruch = voll ? 1 : feld < 0.6 && zz() < 0.6 ? 0.42 + 0.38 * zz() : 0.72 + 0.24 * zz();
        const luecke = voll ? P.fuge * k : (3 + 3 * (1 - feld)) * k;
        const punkte = [];
        const ecken = vieleck.map(([x, y]) => {
          const dx = x - sx;
          const dy = y - sy;
          const l = Math.hypot(dx, dy) || 1;
          const f = Math.max(0.2, (l * bruch - luecke) / l);
          return [sx + dx * f, sy + dy * f];
        });
        // Kanten unruhig machen: in Stuecke teilen und quer leicht versetzen.
        for (let e = 0; e < ecken.length; e++) {
          const a = ecken[e];
          const b = ecken[(e + 1) % ecken.length];
          const l = Math.hypot(b[0] - a[0], b[1] - a[1]);
          const stuecke = Math.max(1, Math.round(l / (9 * Math.max(k, STIL.detail_k_min))));
          for (let s = 0; s < stuecke; s++) {
            const t = s / stuecke;
            const q = s === 0 ? 0 : (zz() - 0.5) * 3.2 * k;
            punkte.push([a[0] + (b[0] - a[0]) * t + ((b[1] - a[1]) / (l || 1)) * q, a[1] + (b[1] - a[1]) * t - ((b[0] - a[0]) / (l || 1)) * q]);
          }
        }
        if (punkte.length < 3) continue;
        // Helligkeit je Platte um 0,94 streuen; `kontrast` unter 1 macht den Boden ruhiger.
        const grau = 0.94 + (zz() * 0.24 - 0.12) * P.kontrast;
        const ton = mische(mische(FARBE.platte, zz() < 0.5 ? FARBE.felsWarm : FARBE.fels, zz() * 0.6), FARBE.erde, 0.25).map((v) => v * grau);
        platteMalen(ctx, punkte, zz, k, ton, (0.45 + 0.35 * glatt(0.05, 0.5, feld)) * P.kanten, moos);
      }
    }
  }

  /**
   * Boden: Pfuetzen, Risse, Steinplatten, Korn, Moos- und Erdtupfen, Kiesel, je mit Menge aus `STIL.teile` (0 laesst
   * den Teil weg). Zur Mitte hin ruhiger, damit Symbole gut lesbar bleiben.
   */
  function bodenMalen(ctx, welt) {
    const { W, H, k, rq, wand, grobWert, hoehle } = welt;
    const T = STIL.teile;
    const zz = welt.zufall(1);
    const ruhe = (w) => 0.35 + 0.65 * (1 - glatt(60 * k, 420 * k, w)); // 1 am Rand, 0,35 in der Mitte
    const ziehen = (anzahl, pruefe) => {
      const aus = [];
      for (let i = 0; i < anzahl; i++) {
        const x = zz() * W;
        const y = zz() * H;
        const w = wand(x, y);
        if (pruefe(x, y, w)) aus.push([x, y, w]);
      }
      return aus;
    };

    // Feuchte Stellen mit kleinen Pfuetzen
    if (T.pfuetzen > 0) {
      const feucht = ziehen(300, (x, y, w) => w > 70 * k && hoehle.lesen(x, y) > 0 && grobWert("feucht", x, y) > 0.3);
      for (const [x, y] of feucht) if (zz() < 0.35 * T.pfuetzen) pfuetze(ctx, x, y, (14 + zz() * 26) * k, zz, rq, k);
    }
    // Risse
    if (T.risse > 0) {
      for (const [x, y, w] of ziehen(1600, (x, y, w) => w > 30 * k)) {
        if (zz() < 0.06 * T.risse * (0.4 + ruhe(w))) riss(ctx, x, y, zz, k, ruhe(w));
      }
    }
    if (STIL.platten) plattenMalen(ctx, welt);
    // Feines Korn in voller Aufloesung (sonst wirkt die Erde in Originalgroesse weich).
    ctx.save();
    ctx.globalCompositeOperation = "overlay";
    for (const [kachel, alpha] of [[256, 0.32], [202, 0.22]]) {
      ctx.globalAlpha = alpha * T.korn;
      ctx.fillStyle = kornMuster(ctx, zz, k, kachel);
      ctx.fillRect(0, 0, W, H);
    }
    ctx.restore();
    // Tupfen: Moospolster (dicht, wo das Moosfeld hoch ist, am meisten am Wandfuss), dazu Erdkruemel ueberall.
    if (T.moos > 0 || T.kruemel > 0) {
      const punkte = [];
      for (const [x, y, w] of ziehen(Math.round(150000 * k * k), (x, y, w) => w > -2 * k)) {
        const moos = glatt(0.05, 0.42, grobWert("moos", x, y)) * (0.25 + 0.75 * (1 - glatt(10 * k, 280 * k, w)));
        if (zz() < moos * 0.85 * T.moos) {
          const r = (1.2 + zz() * zz() * 3.6) * k;
          const f = zz();
          punkte.push([x, y, r, f < 0.45 ? 0 : f < 0.8 ? 1 : 2]);
        } else if (zz() < 0.16 * T.kruemel * ruhe(w)) {
          punkte.push([x, y, (0.7 + zz() * zz() * 2) * k, zz() < 0.55 ? 3 : 4]);
        }
      }
      // Drei Moostoene, dunkle Kruemel, helle Kruemel.
      tupfen(ctx, punkte, STIL.tupfen.map(([r, g, b, a]) => `rgba(${r},${g},${b},${a})`));
    }
    // Kiesel: dicht am Wandfuss, vereinzelt im Raum
    for (const [x, y, w] of T.kiesel > 0 ? ziehen(Math.round(30000 * k * k), (x, y, w) => w > 2 * k) : []) {
      const nah = 1 - glatt(0, 120 * k, w);
      if (zz() > (0.01 + 0.26 * nah * nah) * T.kiesel) continue;
      const r = (1.8 + zz() * zz() * (4 + 8 * nah)) * k;
      brocken(ctx, x, y, r, zz, k, { hell: 1.08, farbe: mische(FARBE.kies, FARBE.felsWarm, zz() * 0.7) });
    }
  }

  /** Fels ausserhalb der Hoehle planen: dichte Brocken (Schatten gleich auf die Schattenebene), malen spaeter. */
  function aussenPlanen(schatten, welt) {
    const { W, H, k, hoehle, wand } = welt;
    const zz = welt.zufall(2);
    const teile = [];
    for (let i = 0; i < Math.round(3800 * k * k); i++) {
      const x = zz() * (W + 80 * k) - 40 * k;
      const y = zz() * (H + 80 * k) - 40 * k;
      const d = -hoehle.lesen(x, y);
      if (d < 75 * k || d > 340 * k || wand(x, y) > -45 * k) continue;
      teile.push([x, y, (16 + zz() * 46) * k]);
    }
    // Groesste zuerst, damit kleine darueber liegen.
    teile.sort((a, b) => b[2] - a[2]);
    schatten.fillStyle = "rgba(0,0,0,0.55)";
    for (const [x, y, r] of teile) brockenSchatten(schatten, x, y, r);
    return { teile, zz };
  }

  /** Fels ausserhalb der Hoehle malen: Brocken mit Moos, dazwischen Farne; die Dunkelheit kommt spaeter darueber. */
  function aussenMalen(ctx, welt, aussen) {
    const { k } = welt;
    const zz = aussen.zz;
    for (const [x, y, r] of aussen.teile) {
      brocken(ctx, x, y, r, zz, k, { hell: 0.82, moos: zz() * 0.9 });
      const fx = x + (zz() - 0.5) * r;
      const fy = y + (zz() - 0.5) * r;
      const laenge = (26 + zz() * 34) * k;
      if (zz() < 0.45 && -welt.hoehle.lesen(fx, fy) < 260 * k) farn(ctx, fx, fy, laenge, zz, k, { hell: 0.8 });
    }
  }

  /** Rand der Hoehle planen: Brocken auf der Wandkrone, Geroell am Fuss, Farne in den Spalten, Muendungen frei. */
  function randPlanen(schatten, welt) {
    const { k, kurven, alles, wand } = welt;
    const zz = welt.zufall(3);
    const kanten = kurven.map((kurve) => entlang(kurve, 16 * k, zz));
    for (const g of welt.gaenge) {
      // Gangwaende: links liegt auf der Seite +q, rechts auf -q; dorthin zeigt jeweils "aussen".
      const seite = (linie, vz) =>
        linie.filter((_, i) => i % 2 === 0).map((p) => ({ x: p[0], y: p[1], nx: vz * g.q[0], ny: vz * g.q[1] }));
      kanten.push(seite(g.links, 1), seite(g.rechts, -1));
    }
    const brockenListe = [];
    const farne = [];
    for (const punkte of kanten) {
      for (const p of punkte) {
        const { nx, ny } = p;
        // Nur dort, wo hinter dem Punkt wirklich Fels ist (nicht in einer Gangmuendung).
        if (alles.lesen(p.x + nx * 30 * k, p.y + ny * 30 * k) > -8 * k) continue;
        // Brocken auf der Wandkrone: liegen hinter der Kante und ragen hoechstens wenige Pixel in den Boden.
        const r = (8 + zz() * zz() * 30) * k;
        const ab = r * 0.75 + zz() * 20 * k;
        brockenListe.push([p.x + nx * ab, p.y + ny * ab, r]);
        if (zz() < 0.4) {
          const r2 = (22 + zz() * 34) * k;
          const ab2 = 45 * k + zz() * 60 * k;
          brockenListe.push([p.x + nx * ab2, p.y + ny * ab2, r2]);
        }
        // Geroellsaum: kleine Brocken direkt hinter der Kante, damit keine glatte Wandflaeche durchscheint.
        for (let i = 0; i < 2; i++) {
          const r4 = (5 + zz() * 9) * k;
          const ab5 = r4 * 0.5 + zz() * 16 * k;
          const quer = (zz() - 0.5) * 14 * k;
          brockenListe.push([p.x + nx * ab5 - ny * quer, p.y + ny * ab5 + nx * quer, r4]);
        }
        // Geroell am Wandfuss (klein, flach, auf dem Boden)
        for (let i = 0; i < 2; i++) {
          if (zz() < 0.5) continue;
          const ab3 = -(2 + zz() * 22) * k;
          const sx = p.x + nx * ab3 + (zz() - 0.5) * 12 * k;
          const sy = p.y + ny * ab3 + (zz() - 0.5) * 12 * k;
          if (wand(sx, sy) > 0) brockenListe.push([sx, sy, (2 + zz() * 5) * k]);
        }
        if (zz() < 0.48) {
          const ab4 = (14 + zz() * 46) * k;
          farne.push([p.x + nx * ab4, p.y + ny * ab4, (48 + zz() * 52) * k, Math.atan2(-ny, -nx)]);
        }
      }
    }
    // Weiter aussen zuerst, damit die vorderen Brocken darueber liegen.
    brockenListe.sort((a, b) => alles.lesen(a[0], a[1]) - alles.lesen(b[0], b[1]));
    schatten.fillStyle = "rgba(0,0,0,0.62)";
    for (const [x, y, r] of brockenListe) brockenSchatten(schatten, x, y, r);
    schatten.fillStyle = "rgba(0,0,0,0.5)";
    for (const [x, y, l] of farne) {
      schatten.beginPath();
      schatten.arc(x - LICHT_FLACH[0] * l * 0.25, y - LICHT_FLACH[1] * l * 0.25, l * 0.75, 0, TAU);
      schatten.fill();
    }
    return { brockenListe, farne, zz };
  }

  function randMalen(ctx, welt, rand) {
    const { k } = welt;
    const zz = rand.zz;
    for (const [x, y, r] of rand.brockenListe) brocken(ctx, x, y, r, zz, k, { moos: zz() < 0.45 ? 0.6 + zz() * 0.4 : 0 });
    for (const [x, y, l, richtung] of rand.farne) {
      farn(ctx, x, y, l, zz, k, { hell: 1.05, richtung: zz() < 0.7 ? richtung : undefined });
    }
  }

  /** Dunkelheit: ausserhalb der Hoehle immer dunkler (auch die Gaenge laufen so ins Schwarze), Bildrand etwas dunkler. */
  function dunkelheitMalen(ctx, welt) {
    const { W, H, k, hoehle, alles } = welt;
    const { gw, gh, feld } = hoehle;
    const bild = new ImageData(gw, gh);
    const px = bild.data;
    for (let j = 0; j < gh; j++) {
      for (let i = 0; i < gw; i++) {
        const o = j * gw + i;
        const x = (i + 0.5) * RASTER;
        const y = (j + 0.5) * RASTER;
        const d = -feld[o];
        // Im Gang (Boden ausserhalb der Hoehle) langsamer, damit die Oeffnung bis zum Bildrand zu sehen ist.
        const imGang = d > 0 && alles.lesen(x, y) > 6 * k;
        const D = STIL.dunkel;
        let a = imGang ? 0.62 * glatt(0, 480 * k, d) : D.max * glatt(D.von * k, D.bis * k, d);
        const rand = Math.min(x, y, W - x, H - y);
        if (d > 0) a = Math.max(a, 0.55 * (1 - glatt(0, 140 * k, rand)));
        const q = o * 4;
        px[q] = FARBE.nacht[0];
        px[q + 1] = FARBE.nacht[1];
        px[q + 2] = FARBE.nacht[2];
        px[q + 3] = Math.round(255 * Math.min(0.96, a));
      }
    }
    const klein = leinwand(gw, gh);
    klein.getContext("2d").putImageData(bild, 0, 0);
    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(klein, 0, 0, gw * RASTER, gh * RASTER);
  }

  /** Aussen liegende Details bleiben mit dem Grundbild im Cache. */
  function aussendetails(ctx, welt) {
    const { W, H, alles } = welt;
    const art = STIL.umgebung, z = welt.zufall(78);
    const s = Math.min(W, H) / 720;
    if (art === "leere") return leuchtenMalen(ctx, welt);
    if (!["schatz", "kristalle", "moos", "sporen", "halle", "miasma"].includes(art)) return;
    ctx.save();
    for (let i = 0; i < (art === "schatz" ? 3800 : 680); i++) {
      const x = W * z(), y = H * z(), d = -alles.lesen(x, y) / s;
      if (d < 5 || (art === "sporen" || art === "moos") && d > 85) continue;
      ctx.save();
      ctx.translate(x, y);
      ctx.scale(s, s);
      ctx.rotate(z() * 1.4 - .7);
      const r = Math.min(d - 2, 4 + z() * 20);
      ctx.beginPath();
      if (art === "kristalle") {
        ctx.moveTo(-r * .33, 0); ctx.lineTo(-r * .24, -r * .67);
        ctx.lineTo(0, -r); ctx.lineTo(r * .27, -r * .66); ctx.lineTo(r * .3, 0);
        ctx.fillStyle = i % 2 ? "#5c406d" : "#25515d";
        ctx.fill();
        ctx.lineTo(0, -r * .54); ctx.lineTo(0, -r);
        ctx.strokeStyle = "#7d9fb355"; ctx.stroke();
      } else if (art === "miasma") {
        ctx.scale(1, .32);
        const licht = ctx.createRadialGradient(0, 0, 0, 0, 0, r);
        licht.addColorStop(0, "#db97ff28"); licht.addColorStop(1, "#8142ae00");
        ctx.fillStyle = licht; ctx.fillRect(-r, -r, 2 * r, 2 * r);
      } else {
        const blatt = art === "moos" || art === "sporen";
        const farben = blatt ? (art === "moos" ? ["#31532d", "#4a6234"] : ["#643c6a", "#6a5824"]) :
          art === "halle" ? ["#5c472b", "#6d5428"] : ["#694218", "#6f5520"];
        const a = blatt ? r * .42 : art === "halle" ? 1 : 2 + 3 * z();
        ctx.ellipse(0, 0, a, a * .53, 0, 0, TAU);
        ctx.fillStyle = farben[i % 2]; ctx.fill();
        ctx.strokeStyle = "#130e1d88"; ctx.stroke();
      }
      ctx.restore();
    }
    ctx.restore();
  }

  /**
   * Leuchtsporen auf dem Fels draussen: kleine warme Gruppen, schwach, nie auf dem Boden oder in den Gaengen. Warm
   * statt gruen oder blau, damit sie nicht mit Gift, Spielern oder Pilzen verwechselt werden.
   */
  function leuchtenMalen(ctx, welt) {
    const { W, H, k, hoehle, alles } = welt;
    const zz = welt.zufall(5);
    const farbe = SPOREN || (STIL.aussen === "wasser" ? [121, 218, 238] : [255, 187, 116]);
    const mass = Math.min(W, H) / 720;
    for (let gruppe = 0; gruppe < 340; gruppe++) {
      const gx = zz() * W;
      const gy = zz() * H;
      const d = -hoehle.lesen(gx, gy);
      if (d < 20 * mass || alles.lesen(gx, gy) > -20 * mass) continue;
      const anzahl = zz() > .83 ? 3 : 1;
      for (let i = 0; i < anzahl; i++) {
        const x = gx + (zz() - 0.5) * 50 * k;
        const y = gy + (zz() - 0.5) * 50 * k;
        if (alles.lesen(x, y) > -12 * mass) continue;
        const r = (4 + zz() * 13) * mass;
        const schein = ctx.createRadialGradient(x, y, 0, x, y, r);
        schein.addColorStop(0, rgb(farbe, 1, 0.24));
        schein.addColorStop(1, rgb(farbe, 1, 0));
        ctx.fillStyle = schein;
        ctx.beginPath();
        ctx.arc(x, y, r, 0, TAU);
        ctx.fill();
        ctx.fillStyle = "rgba(255,238,190,0.5)";
        ctx.beginPath();
        ctx.arc(x, y, (0.5 + zz() * 0.65) * mass, 0, TAU);
        ctx.fill();
      }
    }
  }

  /** Fels aussen und am Rand: erst planen und alle Schatten sammeln, einmal weichzeichnen, dann Brocken und Farne. */
  function felsMalen(ctx, welt) {
    const schattenEbene = leinwand(Math.ceil(welt.W / 2), Math.ceil(welt.H / 2));
    const sctx = schattenEbene.getContext("2d");
    sctx.scale(0.5, 0.5);
    const aussen = STIL.aussen === "fels" ? aussenPlanen(sctx, welt) : null;
    const rand = STIL.rand === "fels" ? randPlanen(sctx, welt) : null;
    // Weichzeichnen in halber Aufloesung (viermal weniger Pixel), dann hochgezogen.
    const weich = leinwand(schattenEbene.width, schattenEbene.height);
    const wctx = weich.getContext("2d");
    wctx.filter = `blur(${(2 * welt.k).toFixed(1)}px)`;
    wctx.drawImage(schattenEbene, 0, 0);
    ctx.save();
    ctx.globalAlpha = 0.85;
    ctx.drawImage(weich, 0, 0, welt.W, welt.H);
    ctx.restore();
    if (aussen) aussenMalen(ctx, welt, aussen);
    if (rand) randMalen(ctx, welt, rand);
  }

  // ---------------------------------------------------------------------------------------------------------------
  // Einstieg

  /**
   * Erzeugt das Gelaendebild als Leinwand (Canvas) in Ausgabegroesse; `leinwand.zeiten` nennt die Dauer je Schritt.
   * `optionen.stil` ist der Stil aus konfig/gelaende.json, `massstab` der Faktor k.
   */
  function malen(daten, optionen) {
    const umgebung = optionen.umgebung || ({ wolken: "wolken", saal: "halle", halle: "halle",
      wasser: "wasser", wiese: "moos", festung: "abgrund" })[optionen.thema] || (optionen.stil.aussen === "fels" ? "fels" : "abgrund");
    STIL = { tiefe: 90, ...optionen.stil, umgebung };
    if (umgebung !== "fels") {
      STIL.aussen = "tiefe";
      if (STIL.rand === "fels") STIL.rand = "kante";
    }
    ({ farbe: FARBE, farn: FARN, sporen: SPOREN } = STIL);
    if (optionen.neutral) FARBE = { ...FARBE, erde: [77, 78, 84], erdeDunkel: [62, 65, 72],
      feucht: [60, 62, 69], moos: [69, 72, 81], platte: [91, 94, 99], kies: [91, 94, 99] };
    const zeiten = {};
    let t = performance.now();
    const messen = (name) => {
      const jetzt = performance.now();
      zeiten[name] = Math.round(jetzt - t);
      t = jetzt;
    };
    const welt = weltBauen(daten, optionen);
    messen("felder");
    const ziel = leinwand(welt.W, welt.H);
    const ctx = ziel.getContext("2d");
    ctx.lineJoin = "round";
    ctx.lineCap = "round";
    grundbildMalen(ctx, welt);
    messen("grundbild");

    // Bodenteile nur innerhalb von Hoehle und Gaengen.
    ctx.save();
    ctx.beginPath();
    for (const kurve of welt.kurven) vieleckPfad(ctx, kurve);
    for (const g of welt.gaenge) vieleckPfad(ctx, g.vieleck);
    ctx.clip("nonzero");
    bodenMalen(ctx, welt);
    const warm = !optionen.neutral && optionen.thema === "festung";
    const jade = !optionen.neutral && optionen.thema === "halle";
    const licht = (x, y, radius, innen, aussen) => {
      const verlauf = ctx.createRadialGradient(x, y, 0, x, y, radius);
      verlauf.addColorStop(0, innen);
      verlauf.addColorStop(1, aussen);
      ctx.fillStyle = verlauf;
      ctx.fillRect(0, 0, welt.W, welt.H);
    };
    const kurz = Math.min(welt.W, welt.H);
    ctx.fillStyle = jade ? "#073a37aa" : warm ? "#66473166" : "#11223733";
    ctx.fillRect(0, 0, welt.W, welt.H);
    licht(welt.W * .32, welt.H * .34, kurz * .31, warm ? "#ffcd841e" : "#80d9c51c", "transparent");
    licht(welt.W * .69, welt.H * .65, kurz * .24, "#fed38b20", "transparent");
    licht(welt.W / 2, welt.H / 2, kurz * .66, "transparent", "#020c1a70");
    ctx.restore();
    messen("boden");

    // Brocken und Farne gibt es nur an Felswaenden; Kanten, Mauern, Tiefe und Wasser malt schon das Grundbild.
    if (STIL.rand === "fels" || STIL.aussen === "fels") felsMalen(ctx, welt);
    messen("rand");
    if (umgebung === "fels" || umgebung === "leere") dunkelheitMalen(ctx, welt);
    aussendetails(ctx, welt);
    messen("dunkelheit");
    ziel.zeiten = zeiten;
    return ziel;
  }

  // ---------------------------------------------------------------- Giftboden: zweites Bild gleicher Lage, sichtbar
  // nur unter den Kreisen der Maske

  /** Giftboden als Leinwand: dunkles, fleckiges Gruen mit hellen Schlieren und Blasen (`farben.gift`). */
  function giftMalen(breite, hoehe, startwert, k, farben) {
    const ziel = leinwand(breite, hoehe);
    const ctx = ziel.getContext("2d");
    const rq = rauschquelle(zufallsquelle((startwert ^ 0x2c1b3c6d) >>> 0));
    const { dunkel, hell, schaum } = farben.gift;
    const bw = Math.ceil(breite / GRUND);
    const bh = Math.ceil(hoehe / GRUND);
    const bild = ctx.createImageData(bw, bh);
    for (let j = 0; j < bh; j++) {
      for (let i = 0; i < bw; i++) {
        const [x, y] = [(i * GRUND) / k, (j * GRUND) / k];
        const fleck = glatt(-0.46, 0.45, rq.fbm(x / 410, y / 410, 4));
        const linie = Math.max(0, Math.cos(130 * rq.rausch(x / 360, y / 360)));
        const c = mische(mische(dunkel, hell, fleck), schaum, fleck * .29 + linie ** 6 * .14);
        c[0] *= 1.16;
        c[2] *= .66;
        const o = (j * bw + i) * 4;
        bild.data[o] = c[0];
        bild.data[o + 1] = c[1];
        bild.data[o + 2] = c[2];
        bild.data[o + 3] = 255;
      }
    }
    const klein = leinwand(bw, bh);
    klein.getContext("2d").putImageData(bild, 0, 0);
    ctx.imageSmoothingEnabled = true;
    ctx.drawImage(klein, 0, 0, breite, hoehe);
    const zz = zufallsquelle((startwert + 4242) >>> 0);
    const mass = Math.min(breite, hoehe) / 720;
    for (let n = 0; n < 820; n++) {
      const [x, y, r] = [zz() * breite, zz() * hoehe, (.65 + zz() ** 3 * 3.2) * mass];
      ctx.fillStyle = "rgba(12,30,4,.48)";
      ctx.strokeStyle = rgb(schaum, 1, .41);
      ctx.lineWidth = mass * .65;
      ctx.beginPath();
      ctx.arc(x, y, r, 0, TAU);
      ctx.fill();
      ctx.stroke();
      ctx.beginPath();
      ctx.fillStyle = "#ecffa9ae";
      ctx.arc(x - r * .28, y - r * .32, .3 * r, 0, TAU);
      ctx.fill();
    }
    return ziel;
  }

  // ---------------------------------------------------------------------------------------------------------------
  // Schnittstelle: holen, einsetzen, Quelle waehlen, Cache

  const istObjekt = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
  const istZahl = (v) => typeof v === "number" && Number.isFinite(v);
  const cache = new Map();
  let erzwungen = null;

  /** Startwert aus einem Text (FNV-1a, 32 Bit): gleicher Slug, gleiches Gelaende. */
  function hash(text) {
    let h = 0x811c9dc5;
    for (const z of String(text)) h = Math.imul(h ^ z.codePointAt(0), 0x01000193) >>> 0;
    return h;
  }

  /** Flaeche eines Vielecks [[x, y], ...] (Betrag). */
  const flaecheVon = (punkte) => Math.abs(vorzeichenFlaeche(punkte));

  /**
   * Umriss des Bodens in Weltkoordinaten: die groesste Form der Ebene `boden` (Vieleck, Kreis oder Rechteck ohne
   * Drehung). Einschuebe bekommen kein Gelaende. Ohne passende Form null.
   */
  function umrissVon(arena) {
    const kandidaten = [];
    for (const f of Array.isArray(arena.formen) ? arena.formen : []) {
      if (!istObjekt(f) || (f.ebene && f.ebene !== "boden")) continue;
      if (f.art === "vieleck" && Array.isArray(f.punkte)) {
        const punkte = f.punkte.filter((q) => Array.isArray(q) && istZahl(q[0]) && istZahl(q[1]));
        if (punkte.length >= 3) kandidaten.push(punkte);
      } else if (f.art === "kreis" && Array.isArray(f.mitte) && istZahl(f.r)) {
        kandidaten.push(Array.from({ length: 96 }, (_, i) => [f.mitte[0] + f.r * Math.cos((i * TAU) / 96), f.mitte[1] + f.r * Math.sin((i * TAU) / 96)]));
      } else if (f.art === "rechteck" && Array.isArray(f.mitte) && istZahl(f.breite) && istZahl(f.hoehe) && !f.winkel) {
        const [x, y, b, h] = [f.mitte[0], f.mitte[1], f.breite / 2, f.hoehe / 2];
        kandidaten.push([[x - b, y - h], [x + b, y - h], [x + b, y + h], [x - b, y + h]]);
      }
    }
    return kandidaten.sort((a, b) => flaecheVon(b) - flaecheVon(a))[0] || null;
  }

  /**
   * Alle Bodenflaechen der Arena als Vielecke in Weltkoordinaten (jede Form der Ebene `boden`). Einschuebe haben ein
   * eigenes Bild, Ringe markieren nur.
   */
  function flaechenVon(arena) {
    const istOrt = (q) => Array.isArray(q) && istZahl(q[0]) && istZahl(q[1]);
    const bogen = ([mx, my], r, von, spanne, n) =>
      Array.from({ length: n + 1 }, (_, i) => {
        const w = ((von + (spanne * i) / n) * Math.PI) / 180;
        return [mx + r * Math.cos(w), my + r * Math.sin(w)];
      });
    const aus = [];
    for (const f of Array.isArray(arena.formen) ? arena.formen : []) {
      if (!istObjekt(f) || (f.ebene && f.ebene !== "boden")) continue;
      const m = istOrt(f.mitte) ? f.mitte : null;
      if (f.art === "vieleck" && Array.isArray(f.punkte)) {
        const punkte = f.punkte.filter(istOrt);
        if (punkte.length >= 3) aus.push(punkte);
      } else if (f.art === "kreis" && m && istZahl(f.r)) {
        aus.push(bogen(m, f.r, 0, 360, 96).slice(0, -1));
      } else if ((f.art === "rechteck" || f.art === "raster") && m) {
        const b = f.art === "raster" ? f.spalten * f.kachel : f.breite;
        const h = f.art === "raster" ? f.zeilen * f.kachel : f.hoehe;
        if (!istZahl(b) || !istZahl(h)) continue;
        const w = ((istZahl(f.winkel) ? f.winkel : 0) * Math.PI) / 180;
        const [c, n] = [Math.cos(w), Math.sin(w)];
        aus.push([[-b / 2, -h / 2], [b / 2, -h / 2], [b / 2, h / 2], [-b / 2, h / 2]].map(([x, y]) => [m[0] + x * c - y * n, m[1] + x * n + y * c]));
      } else if (f.art === "sichel" && m && istZahl(f.r) && istZahl(f.r_innen) && istZahl(f.von) && istZahl(f.bis)) {
        // Wie die Engine: von `von` gegen den Uhrzeigersinn bis `bis`, aussen hin und innen zurueck.
        const spanne = Math.min(((((f.bis - f.von) % 360) + 360) % 360) || 360, 359.9);
        aus.push([...bogen(m, f.r, f.von, spanne, 64), ...bogen(m, f.r_innen, f.von, spanne, 64).reverse()]);
      } else if (f.art === "weg" && Array.isArray(f.punkte) && istZahl(f.breite)) {
        const punkte = f.punkte.filter(istOrt);
        const h = f.breite / 2;
        punkte.forEach((a, i) => {
          aus.push(bogen(a, h, 0, 360, 24).slice(0, -1));
          const b = punkte[i + 1];
          const l = b && Math.hypot(b[0] - a[0], b[1] - a[1]);
          if (!l) return;
          const [qx, qy] = [(-(b[1] - a[1]) / l) * h, ((b[0] - a[0]) / l) * h];
          aus.push([[a[0] + qx, a[1] + qy], [b[0] + qx, b[1] + qy], [b[0] - qx, b[1] - qy], [a[0] - qx, a[1] - qy]]);
        });
      }
    }
    return aus;
  }

  /** Gaenge aus dem Eingang der Arena (festes Objekt `eingang` mit Ort und Richtung nach draussen). */
  function gaengeVon(arena, breite) {
    return (Array.isArray(arena.objekte) ? arena.objekte : [])
      .filter((o) => istObjekt(o) && o.art === "eingang" && Array.isArray(o.ort) && istZahl(o.ort[0]) && istZahl(o.ort[1]))
      .map((o) => ({ mitte: o.ort, richtung: istZahl(o.richtung) ? o.richtung : 90, breite }));
  }

  /** Bildadresse eines vorgerenderten Gelaendes (nur mitgelieferte Dateien, gleiche Regel wie die Engine). */
  const adresse = (v) => ArenaTeile.bildAdresse(v);

  /** Aus einer Leinwand eine Bildadresse (WebP, Qualitaet aus der Konfig). */
  const alsAdresse = (leinwand_, qualitaet) => leinwand_.toDataURL("image/webp", qualitaet);

  /** Prozedurales Gelaende fuer das Rechteck: {grund, gift, rechteck, herkunft, ms}. */
  function prozedural(arena, werte, rechteck, groesse, breite) {
    // Zeitweise Plattformen liegen auf der Umgebung und bringen ihren Boden selbst mit.
    const alle = Array.isArray(arena.formen) ? arena.formen : [];
    const formen = alle.filter((f) => !f?.zeitfenster);
    const flaechen = flaechenVon({ ...arena, formen });
    if (!flaechen.length && formen.length === alle.length) return null;
    const [x0, y0, x1, y1] = rechteck;
    const hoehe = Math.round((breite * (y1 - y0)) / (x1 - x0));
    const massstab = breite / (x1 - x0) / werte.referenz_px_je_einheit;
    const startwert = hash(groesse.schluessel || "");
    const start = performance.now();
    const daten = { flaechen, gaenge: arena.gelaende.stil === "hoehle" ? gaengeVon(arena, werte.gang_breite) : [], bild: { breite, hoehe, rechteck } };
    const grund = alsAdresse(malen(daten, { breite, startwert, massstab, stil: werte, thema: arena.gelaende.stil, neutral: !alle[0]?.material, umgebung: arena.gelaende.umgebung }), werte.webp_qualitaet);
    const gift = groesse.gift ? alsAdresse(giftMalen(breite, hoehe, startwert, massstab, werte), werte.webp_qualitaet) : null;
    return { grund, gift, rechteck, herkunft: "prozedural", ms: Math.round(performance.now() - start) };
  }

  /** Vorgerendertes Bild aus `gelaende.bild` {adresse, gift, rechteck}; ohne gueltige Angaben null. */
  function vorgerendert(bild) {
    const grund = adresse(istObjekt(bild) ? bild.adresse : null);
    const r = istObjekt(bild) && Array.isArray(bild.rechteck) && bild.rechteck.length === 4 && bild.rechteck.every(istZahl) ? bild.rechteck : null;
    if (!grund || !r) return null;
    return { grund, gift: adresse(bild.gift), rechteck: r, herkunft: "bild", ms: 0 };
  }

  /**
   * Gelaende fuer eine Skizze holen (Cache je Slug, Ausschnitt, Breitenstufe und Pixeldichte). Die Erzeugung laeuft
   * nach einer Pause des Takts, damit die Skizze vorher schon steht. Ergebnis siehe Kopf, mit `aus_cache`.
   */
  async function holen(arena, proj, groesse) {
    const g = istObjekt(arena) && istObjekt(arena.gelaende) ? arena.gelaende : null;
    const werte = g && istObjekt(g.werte) ? g.werte : null;
    const art = erzwungen || (g ? g.art : null);
    if (!werte || !["prozedural", "bild"].includes(art)) return null;
    if (art === "bild") return vorgerendert(g.bild);
    const rechteck = proj.rechteckWelt().map((v) => Math.round(v));
    // `arena.schluessel` trennt Teilkarten und Lagen bewegter Formen; der Startwert bleibt der Slug (gleiches Muster).
    const stufe = werte.breite_stufe_px;
    const breite = Math.min(werte.breite_max_px, Math.max(stufe, Math.ceil(groesse.px * (window.devicePixelRatio || 1) / stufe) * stufe));
    const schluessel = JSON.stringify([2, groesse.schluessel, arena.schluessel, arena.formen, g.stil, g.umgebung, rechteck, breite, !!groesse.gift]);
    if (cache.has(schluessel)) {
      const vorhanden = await cache.get(schluessel);
      return vorhanden && { ...vorhanden, aus_cache: true };
    }
    const bild = new Promise((weiter) => setTimeout(weiter, 0))
      .then(() => prozedural(arena, werte, rechteck, groesse, breite));
    if (cache.size >= 24) cache.delete(cache.keys().next().value);
    cache.set(schluessel, bild);
    try {
      const ergebnis = await bild;
      return ergebnis && { ...ergebnis, aus_cache: false };
    } catch (fehler) {
      cache.delete(schluessel);
      throw fehler;
    }
  }

  /** SVG-Element im Namensraum von SVG. */
  function svgEl(tag, attribute = {}) {
    const e = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [name, wert] of Object.entries(attribute)) e.setAttribute(name, String(wert));
    return e;
  }

  /** Matrix, die das Einheitsquadrat auf das Weltrechteck im Bild legt (links oben = Nordwesten). */
  function matrixVon(rechteck, proj) {
    const [x0, y0, x1, y1] = rechteck;
    const [a, b, c] = [proj.hauptbild([x0, y1]), proj.hauptbild([x1, y1]), proj.hauptbild([x0, y0])];
    return `matrix(${[b[0] - a[0], b[1] - a[1], c[0] - a[0], c[1] - a[1], a[0], a[1]].map((v) => Math.round(v * 1e4) / 1e4).join(" ")})`;
  }

  /**
   * Setzt das Bild in die Ebene `gelaende`; mit `giftKreise` ([{id, x, y}]) eine Giftmaske, mit `umriss` auf den
   * Boden beschnitten. Gibt {gift: Map(id -> Kreis)} zurueck, `r` setzt erst der Player.
   */
  function einsetzen(svg, ergebnis, proj, giftKreise = [], umriss = null) {
    const ebene = svg.querySelector('[data-ebene="gelaende"]');
    const kreise = new Map();
    if (!ebene || !ergebnis) return { gift: kreise };
    const lage = matrixVon(ergebnis.rechteck, proj);
    const bild = (href, klasse) => svgEl("image", { href, x: 0, y: 0, width: 1, height: 1, preserveAspectRatio: "none", transform: lage, class: klasse });
    ebene.replaceChildren(bild(ergebnis.grund, "gelaende-grund"));
    svg.classList.add("mit-gelaende");
    svg.dataset.gelaende = ergebnis.herkunft;
    if (ergebnis.gift) {
      for (const decke of svg.querySelectorAll(".decke-gift")) decke.replaceChildren(bild(ergebnis.gift, ""));
    }
    if (ergebnis.gift && giftKreise.length) {
      const id = `gelaende-gift-${Math.random().toString(36).slice(2)}`;
      // Weicher Rand: der Kreis der Maske laeuft nach aussen aus, wie eine Pfuetze.
      const verlauf = svgEl("radialGradient", { id: `${id}-rand` });
      for (const [stelle, deckkraft] of [[0, 1], [0.82, 1], [1, 0]]) verlauf.append(svgEl("stop", { offset: stelle, "stop-color": "#fff", "stop-opacity": deckkraft }));
      const maske = svgEl("mask", { id, maskUnits: "userSpaceOnUse", x: 0, y: 0, width: proj.breite, height: proj.hoehe });
      for (const k of giftKreise) {
        const q = proj.ort([k.x, k.y]);
        if (!q) continue;
        const kreis = svgEl("circle", { cx: q.x, cy: q.y, r: 0, fill: `url(#${id}-rand)` });
        kreise.set(k.id, kreis);
        maske.append(kreis);
      }
      // Maske an einer Gruppe ohne Transform: so liegen ihre Kreise in den Koordinaten der Skizze, nicht des Bildes.
      const gift = svgEl("g", { mask: `url(#${id})`, class: "gelaende-gift" });
      gift.append(bild(ergebnis.gift, ""));
      const defs = svgEl("defs");
      defs.append(verlauf, maske);
      // Gift liegt auf dem Boden: was ueber den Umriss in den Fels ragt, wird abgeschnitten.
      if (Array.isArray(umriss) && umriss.length >= 3) {
        const d = `M${umriss.map((w) => proj.hauptbild(w).map((v) => Math.round(v * 100) / 100).join(" ")).join("L")}Z`;
        const boden = svgEl("clipPath", { id: `${id}-boden` });
        boden.append(svgEl("path", { d }));
        defs.append(boden);
        gift.setAttribute("clip-path", `url(#${id}-boden)`);
      }
      ebene.append(defs, gift);
    }
    return { gift: kreise };
  }

  /** Quelle fuer alle Skizzen erzwingen ("prozedural", "bild") oder mit null wieder der Arena ueberlassen. */
  function quelle(art) {
    erzwungen = ["prozedural", "bild"].includes(art) ? art : null;
  }

  /** Cache leeren (Tests: zweimal frisch erzeugen und vergleichen). */
  function leeren() {
    cache.clear();
  }

  return { holen, einsetzen, quelle, leeren, umrissVon, flaechenVon };
})();

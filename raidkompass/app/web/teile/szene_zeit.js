/* Zeitfunktion der Guide-Szenen: wo steht was zur Szenenzeit t? Die Szene kommt aufgeloest aus Python (Wege als
   Schluesselbilder, Radien und Uhr als [t, wert]-Paare); hier wird nur linear dazwischen gerechnet. Rein und ohne
   DOM, damit Player, Tests und Kreuztest gegen Python dieselbe Rechnung nutzen.

   `lauf` und `flug` laufen gleichmaessig, `sprung` haelt den vorigen Ort bis zum Zeitpunkt des Punkts. `von` und
   `bis` begrenzen die Anwesenheit, `nur_in` zeigt ein Teil nur in genannten Varianten. */

const SzeneZeit = (() => {
  const istZahl = (v) => typeof v === "number" && Number.isFinite(v);
  const liste = (v) => (Array.isArray(v) ? v : []);

  /** Gilt ein Teil mit `nur_in` in der Variante? Ohne `nur_in` gilt es immer. */
  function inVariante(teil, variante) {
    // Leere Liste wie in Python (szene.py `sichtbar`): in jeder Variante.
    const nur = teil && Array.isArray(teil.nur_in) && teil.nur_in.length ? teil.nur_in : null;
    return !nur || variante === null || variante === undefined || nur.includes(variante);
  }

  /**
   * Index des letzten Paars mit Zeit <= t (bei gleichen Zeiten das spaetere, so wird ein Sprung der Uhr zum neuen Wert),
   * -1 vor dem ersten. `zeit` liest die Zeit eines Eintrags.
   */
  function letzterBis(eintraege, t, zeit) {
    let i = -1;
    for (let k = 0; k < eintraege.length; k++) {
      if (zeit(eintraege[k]) <= t) i = k;
      else break;
    }
    return i;
  }

  /** Wert aus [t, wert]-Paaren, linear dazwischen, vor dem ersten der erste, nach dem letzten der letzte; ohne Paare null. */
  function wertBei(paare, t) {
    const p = liste(paare).filter((x) => Array.isArray(x) && istZahl(x[0]) && istZahl(x[1]));
    if (!p.length) return null;
    const i = letzterBis(p, t, (x) => x[0]);
    if (i < 0) return p[0][1];
    if (i === p.length - 1) return p[i][1];
    const [t0, w0] = p[i];
    const [t1, w1] = p[i + 1];
    return w0 + ((w1 - w0) * (t - t0)) / (t1 - t0);
  }

  /**
   * Blickrichtung (Grad, gegen den Uhrzeigersinn ab Osten) aus den Eintraegen: der letzte ab seiner Zeit; `zu` zielt
   * auf einen sichtbaren Akteur oder Punkt. Ohne gueltigen Eintrag null.
   */
  function blickBei(eintraege, selbst, akteure, t) {
    const p = liste(eintraege).filter((x) => x && istZahl(x.t));
    const i = letzterBis(p, t, (x) => x.t);
    if (i < 0) return null;
    const e = p[i];
    if (istZahl(e.richtung)) return e.richtung;
    const ziel = typeof e.zu === "string" ? akteure[e.zu] : e;
    if (!ziel || (typeof e.zu === "string" && !ziel.sichtbar) || !istZahl(ziel.x) || !istZahl(ziel.y)) return null;
    if (ziel.x === selbst.x && ziel.y === selbst.y) return null;
    return Math.round((Math.atan2(ziel.y - selbst.y, ziel.x - selbst.x) * 1800) / Math.PI) / 10;
  }

  /**
   * Abstand (Welt) zum Akteur, den eine Figur gerade ansieht; bei fester Richtung, Punkt oder unsichtbarem Ziel null.
   */
  function blickWeite(eintraege, selbst, akteure, t) {
    const p = liste(eintraege).filter((x) => x && istZahl(x.t));
    const i = letzterBis(p, t, (x) => x.t);
    const ziel = i >= 0 && typeof p[i].zu === "string" ? akteure[p[i].zu] : null;
    if (!ziel || !ziel.sichtbar || !istZahl(ziel.x) || !istZahl(ziel.y)) return null;
    return Math.hypot(ziel.x - selbst.x, ziel.y - selbst.y);
  }

  /** Punkt p um (x, y) um `grad` gegen den Uhrzeigersinn gedreht (Strahl mit `dreht`); ohne Drehung p selbst. */
  function gedreht(p, x, y, grad) {
    if (!p || !grad || !istZahl(x) || !istZahl(y)) return p;
    const [c, s] = [Math.cos((grad * Math.PI) / 180), Math.sin((grad * Math.PI) / 180)];
    return { x: x + (p.x - x) * c - (p.y - y) * s, y: y + (p.x - x) * s + (p.y - y) * c };
  }

  /** Lage {x, y} auf einem Weg [{t, x, y, art}] zur Zeit t; ohne gueltige Punkte null. */
  function position(weg, t) {
    const p = liste(weg).filter((x) => x && istZahl(x.t) && istZahl(x.x) && istZahl(x.y));
    if (!p.length) return null;
    const i = letzterBis(p, t, (x) => x.t);
    if (i < 0) return { x: p[0].x, y: p[0].y };
    if (i === p.length - 1) return { x: p[i].x, y: p[i].y };
    const [a, b] = [p[i], p[i + 1]];
    if (b.art === "sprung" || b.t === a.t) return { x: a.x, y: a.y };
    const f = (t - a.t) / (b.t - a.t);
    return { x: a.x + (b.x - a.x) * f, y: a.y + (b.y - a.y) * f };
  }

  /** Aktives Zustandsbild in Kampfzeit. Auch beim Zurueckspulen gilt der Pegel beim Halt. */
  function formBei(folge, zeit) {
    let i = letzterBis(folge, zeit, (z) => z.t);
    if (folge[i]?.art === "halten") zeit = folge[i--].t;
    const z = folge[i];
    const anteil = z?.art === "sinkt" && z.dauer ? Math.min(1, (zeit - z.t) / z.dauer) : 1;
    return { i, anteil, weg: z?.art === "weg" };
  }

  /**
   * Kampfzeit auf Tausendstel Millisekunden gerundet: Raffung rechnet mit Kommazahlen, und 6999.999999999998 ms
   * waeren sonst 6 statt 7 Stapel.
   */
  const glatt = (ms) => Math.round(ms * 1000) / 1000;

  /** Anzeigen in Szenenzeit, Takt und Restzeit in Kampfzeit. Nach Szenenende gilt einfaches Tempo. */
  function anzeigeBei(a, szene, z, variante) {
    if (!inVariante(a, variante) || z.t < a.von || z.t >= a.bis) return null;
    const von = wertBei(szene.uhr, a.von);
    const bis = wertBei(szene.uhr, a.bis) + Math.max(0, a.bis - szene.dauer);
    const vergangen = glatt(Math.max(0, z.uhr_ms - von));
    const t = Math.min(1, vergangen / Math.max(1, bis - von));
    const rest = glatt(Math.max(0, bis - z.uhr_ms));
    const wert = a.art === "stapel" ? a.wert ?? Math.max(0, Math.min(a.maximum ?? 999,
      a.start + Math.floor(vergangen / a.takt) * a.schritt)) : Math.ceil(rest / 1000);
    const ton = a.stufen?.findLast((s) => wert >= s.ab)?.ton || a.farbe || "weiss";
    return { t, rest, wert, ton };
  }

  /** Schritte der Variante in Zeitreihenfolge. */
  function schritte(szene, variante) {
    return liste(szene && szene.schritte).filter((s) => inVariante(s, variante) && istZahl(s.t)).sort((a, b) => a.t - b.t);
  }

  /** Schritt der Variante zur Zeit t (der letzte, der schon begonnen hat), sonst null. */
  function schrittBei(szene, t, variante) {
    const reihe = schritte(szene, variante);
    const i = letzterBis(reihe, t, (s) => s.t);
    return i < 0 ? null : reihe[i];
  }

  /** Raffung zur Zeit t ({von, bis, faktor}) oder null. */
  function raffungBei(szene, t) {
    return liste(szene && szene.raffung).find((r) => r && istZahl(r.von) && istZahl(r.bis) && t >= r.von && t < r.bis) || null;
  }

  /** Letzter Sprung der Kampfzeit ({bei, ms}) im Schritt, der bei `von` beginnt und bis t laeuft, sonst null. */
  function sprungIm(szene, von, t) {
    const treffer = liste(szene && szene.spruenge).filter((s) => s && istZahl(s.bei) && istZahl(s.ms) && s.bei >= von && s.bei <= t);
    return treffer.length ? treffer[treffer.length - 1] : null;
  }

  /** Erste gueltige Variante: die richtige, sonst die erste; ohne Varianten null. */
  function standardVariante(szene) {
    const v = liste(szene && szene.varianten).filter((x) => x && typeof x.id === "string");
    return (v.find((x) => x.art === "richtig") || v[0] || { id: null }).id;
  }

  /**
   * Zustand der Szene zur Zeit t in Weltkoordinaten: {t, uhr_ms, raffung, schritt, akteure, flaechen}. `breakbar` ist
   * die Balkenfuellung (1 voll, 0 gebrochen) oder null; `ende` ist das Linienende (Strahl, Faden) oder null. Mit
   * `drehung` dreht sich ein Kegel.
   */
  /** Ende einer Linie von (x, y) zum Ziel; mit `laenge` (Strahl fester Laenge) zeigt sie nur dorthin (szene.linien_ende). */
  function festeLaenge(x, y, ziel, laenge) {
    const abstand = Math.hypot(ziel.x - x, ziel.y - y);
    if (!istZahl(laenge) || laenge <= 0 || abstand < 1e-6) return { x: ziel.x, y: ziel.y };
    return { x: x + ((ziel.x - x) * laenge) / abstand, y: y + ((ziel.y - y) * laenge) / abstand };
  }

  function zustand(szene, t, variante) {
    const dauer = istZahl(szene && szene.dauer) ? szene.dauer : 0;
    const jetzt = Math.max(0, Math.min(dauer, istZahl(t) ? t : 0));
    const akteure = {};
    for (const a of liste(szene && szene.akteure)) {
      if (!a || typeof a.id !== "string") continue;
      const lage = position(a.weg, jetzt);
      const erstes = liste(a.weg)[0];
      // `bis` je Variante (szene.py `_bis`): ohne Eintrag fuer diese Variante bleibt der Akteur.
      const bis = a.bis && typeof a.bis === "object" ? a.bis[variante] : a.bis;
      const imZeitraum = (!istZahl(a.von) || jetzt >= a.von) && (!istZahl(bis) || jetzt < bis);
      const da = Boolean(lage) && inVariante(a, variante) && imZeitraum && (!erstes || !istZahl(erstes.t) || jetzt >= erstes.t);
      const b = a.breakbar;
      const balken = da && b && istZahl(b.von) && istZahl(b.bis) && jetzt >= b.von && jetzt < b.bis ? wertBei(b.fuellung, jetzt) : null;
      akteure[a.id] = { x: lage ? lage.x : null, y: lage ? lage.y : null, sichtbar: da, breakbar: balken, blick: null, blick_weite: null };
    }
    for (const a of liste(szene && szene.akteure)) {
      const selbst = a && akteure[a.id];
      if (!selbst || !selbst.sichtbar) continue;
      selbst.blick = blickBei(a.blick, selbst, akteure, jetzt);
      selbst.blick_weite = blickWeite(a.blick, selbst, akteure, jetzt);
    }
    const flaechen = {};
    for (const f of liste(szene && szene.flaechen)) {
      if (!f || typeof f.id !== "string") continue;
      const traeger = typeof f.an === "string" ? akteure[f.an] : null;
      // Ein wanderndes Rechteck hat einen eigenen Weg wie ein Akteur.
      const lage = Array.isArray(f.weg) && f.weg.length ? position(f.weg, jetzt) : null;
      const [x, y] = traeger ? [traeger.x, traeger.y] : lage ? [lage.x, lage.y] : [f.x, f.y];
      const ziel = f.zielweg ? position(f.zielweg, jetzt) : typeof f.zu === "string" ? akteure[f.zu] : null;
      const nach = f.objekt && Array.isArray(f.objekt.nach) ? f.objekt.nach : null;
      const dreh = wertBei(f.drehung, jetzt);
      const ende = gedreht(ziel ? festeLaenge(x, y, ziel, f.objekt && f.objekt.laenge) : nach ? { x: nach[0], y: nach[1] } : null, x, y, dreh);
      // Nachwachsen: ab `wieder` liegt die Flaeche erneut da.
      const imZeitraum = (jetzt >= (istZahl(f.von) ? f.von : 0) && (!istZahl(f.bis) || jetzt < f.bis)) || (istZahl(f.wieder) && jetzt >= f.wieder);
      const da = inVariante(f, variante) && imZeitraum && (!traeger || traeger.sichtbar) && (!ziel || f.zielweg !== undefined || ziel.sichtbar) && istZahl(x) && istZahl(y);
      flaechen[f.id] = {
        x, y, r: wertBei(f.r, jetzt), fuellung: wertBei(f.fuellung, jetzt), richtung: istZahl(f.richtung) ? f.richtung + (dreh ?? 0) : null, ende, sichtbar: da,
        // Gerissener Faden (szene.py `_riss`): ab `bei` fehlt die Mitte.
        luecke: f.reisst && istZahl(f.reisst.bei) && jetzt >= f.reisst.bei ? f.reisst.luecke : 0,
      };
    }
    // Naht zu einem sichtbaren Nachbarstueck (szene.py `_naehte`): dort zeichnet der Player keinen Rand.
    for (const f of liste(szene && szene.flaechen)) {
      const nachbarn = f && f.objekt && f.objekt.nachbarn;
      if (nachbarn && flaechen[f.id]) flaechen[f.id].offen = ["anfang", "ende"].filter((e) => liste(nachbarn[e]).some((id) => flaechen[id] && flaechen[id].sichtbar));
    }
    const schritt = schrittBei(szene, jetzt, variante);
    return { t: jetzt, uhr_ms: wertBei(szene && szene.uhr, jetzt), raffung: raffungBei(szene, jetzt), schritt: schritt ? schritt.id : null, akteure, flaechen };
  }

  /**
   * Weg von `von` bis `bis` fuer die Wegvorschau: `stuecke` sind gelaufene Teilwege, ein Sprung oder Flug trennt sie
   * und steht in `spruenge`. Ein Sprung genau an der Grenze gehoert zum Schritt, der mit ihm beginnt.
   */
  function wegZerlegen(weg, von, bis) {
    const p = liste(weg).filter((x) => x && istZahl(x.t) && istZahl(x.x) && istZahl(x.y));
    const stuecke = [], spruenge = [];
    // Lage kurz vor `t`: steht genau dort ein Sprung, noch der Absprungort.
    const davor = (t) => position(p, p.some((q) => q.art === "sprung" && q.t === t) ? t - 0.001 : t);
    let aktuell = [davor(von)];
    for (const [i, punkt] of p.entries()) {
      const vorher = i ? p[i - 1].t : von;
      // Ein Sprung geschieht im Augenblick seines Punkts; ein Flug dauert vom vorigen Punkt bis zu seinem und zaehlt,
      // sobald er in den Schritt faellt.
      const flug = punkt.art === "flug" && vorher < bis && punkt.t > von;
      const sprung = punkt.art === "sprung" && punkt.t >= von && punkt.t < bis;
      if (!flug && !sprung) {
        if (punkt.t > von && punkt.t < bis) aktuell.push({ x: punkt.x, y: punkt.y });
        continue;
      }
      // Absprung: Ort kurz vor dem Sprung; beim Flug Ort am vorigen Punkt, hoechstens ab `von`.
      const ab = sprung ? davor(punkt.t) : position(p, Math.max(vorher, von));
      aktuell.push(ab);
      stuecke.push(aktuell);
      if (ab && (ab.x !== punkt.x || ab.y !== punkt.y)) spruenge.push({ von: ab, nach: { x: punkt.x, y: punkt.y } });
      aktuell = [{ x: punkt.x, y: punkt.y }];
      // Landet der Flug erst nach dem Schritt, zeigt der Bogen schon die Landung; ein Laufweg folgt in diesem Schritt nicht.
      if (punkt.t >= bis) {
        aktuell = null;
        break;
      }
    }
    if (aktuell) {
      aktuell.push(davor(bis));
      stuecke.push(aktuell);
    }
    return {
      stuecke: stuecke
        .map((s) => s.filter((q, i) => q && (i === 0 || q.x !== s[i - 1]?.x || q.y !== s[i - 1]?.y)))
        .filter((s) => s.length >= 2),
      spruenge,
    };
  }

  /** Gelaufene Teilwege von `von` bis `bis` (siehe `wegZerlegen`). */
  const wegStuecke = (weg, von, bis) => wegZerlegen(weg, von, bis).stuecke;
  /** Spruenge und Fluege von `von` bis `bis` als {von, nach} (siehe `wegZerlegen`). */
  const spruenge = (weg, von, bis) => wegZerlegen(weg, von, bis).spruenge;

  return { zustand, position, wertBei, formBei, anzeigeBei, schritte, schrittBei, raffungBei, sprungIm, standardVariante, inVariante, wegStuecke, spruenge };
})();

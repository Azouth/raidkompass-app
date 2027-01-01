/* Reine Funktionen von Daten zu escaptem HTML/SVG. Jeder Datenwert geht durch App.esc, denn die Spiegelansicht
   zeigt Daten anderer Nutzer. Nie nur Farbe: Zustaende tragen Zeichen und Wort. Fehlen Daten, steht ein Satz da.
   `Grafik.verdrahten(wurzel)` haengt nach dem Zeichnen Zeitpunkt, Pfeiltasten, Zoom und Kopieren an. */

const Grafik = (() => {
  const esc = (x) => App.esc(x);
  const t = (schluessel, werte) => App.t(`grafik.${schluessel}`, werte);
  const th = (schluessel, werte) => App.th(`grafik.${schluessel}`, werte);
  const istZahl = (v) => typeof v === "number" && Number.isFinite(v);
  const istObjekt = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
  const liste = (v) => (Array.isArray(v) ? v.filter(istObjekt) : []);
  /** Text aus fremden Daten: nur Zeichenketten und Zahlen, alles andere wird leer. */
  const text = (v) => (typeof v === "string" || istZahl(v) ? String(v) : "");
  /** Eigener Schluessel eines Objekts aus fremden Daten ("__proto__" und Co. zaehlen nicht). */
  const eigen = (objekt, schluessel) => (istObjekt(objekt) && Object.hasOwn(objekt, schluessel) ? objekt[schluessel] : undefined);
  /** Zahl aus fremden Daten, sonst 0 (fuer Summen und Sortieren). */
  const zahl = (v) => (istZahl(v) ? v : 0);
  /** Anzahl aus fremden Daten: ganze Zahl ab 0, sonst 0. */
  const anzahl = (v) => (Number.isInteger(v) && v >= 0 ? v : 0);
  /** Prozentwert fuer style="left/width", auf 0 bis 100 begrenzt. */
  const pos = (v) => Math.max(0, Math.min(100, v)).toFixed(2);
  /** Anteil von `wert` an `max` in Prozent fuer style="left/width", auf 0 bis 100 begrenzt. */
  const anteil = (wert, max) => pos(max > 0 ? (wert / max) * 100 : 0);
  const zeit = (ms) => Darstellung.dauer(Math.max(0, ms));
  const sekunden = (ms) => `${App.zahl(ms / 1000, 1)}\u00a0s`;
  /** Zeit mit Zehntelsekunde und Vorzeichen fuer die Rotation ("-0:00,2", "1:05,4"). */
  const zeitGenau = (ms) => {
    const z = Math.round(Math.abs(ms) / 100);
    const s = (z % 600) / 10;
    return `${ms < 0 ? "-" : ""}${Math.floor(z / 600)}:${s < 10 ? "0" : ""}${App.zahl(s, 1)}`;
  };
  const leer = (inhalt, klasse = "") => `<p class="grafik-leer${klasse ? ` ${klasse}` : ""}">${inhalt}</p>`;
  const sr = (inhalt) => `<span class="grafik-sr">${inhalt}</span>`;
  const alsTabelle = (kopf, zeilen) => `<details class="als-tabelle"><summary>${th("als_tabelle")}</summary><div class="quer">
    <table class="tabelle dicht"><thead><tr>${kopf.map((k) => `<th scope="col">${esc(k)}</th>`).join("")}</tr></thead>
    <tbody>${zeilen.map((z) => `<tr>${z.map((zelle) => `<td>${esc(zelle)}</td>`).join("")}</tr>`).join("")}</tbody></table></div></details>`;

  /**
   * "Alle n zeigen": klappt Elemente der Klasse `mehr-extra` im Vorfahren mit `data-mehr-bereich` auf und zu; die
   * Seite setzt dort `hidden`.
   */
  const mehrKnopf = (n, klasse = "") => `<button type="button" class="knopf grafik-mehr${klasse ? ` ${klasse}` : ""}" data-grafik="mehr" data-n="${esc(n)}" aria-expanded="false">${th("mehr_zeigen", { n: App.zahl(n) })}</button>`;

  /** Ein Zeichensatz fuer alle Bausteine; die Legenden zeigen dieselben Zeichen. */
  const ZEICHEN = { erreicht: "✓", knapp: "▾", weit: "!", down: "▲", tod: "✕", auf: "○", keine: "–", unsicher: "?", vorlaeufig: "~" };

  /* ---------------------------------------------------------------- Noten */

  // Form je Stufe: die Stufe ist auch in Graustufen erkennbar (Raute oben, Kreis Mitte, offener Kreis D).
  const FORMEN = { S: "◆", A: "◆", B: "●", C: "●", D: "○" };
  /** Die Notenstufen von der besten zur schwaechsten. */
  const STUFEN = Object.keys(FORMEN);
  const stufeVon = (note) => {
    const stufe = eigen(note, "stufe");
    return typeof stufe === "string" && Object.hasOwn(FORMEN, stufe) ? stufe : null;
  };

  /**
   * Noten-Abzeichen aus Form, Buchstabe und Wort; D ist grau, nie rot. Vorlaeufige Noten haben "?" und gestrichelten
   * Rand, `note` null ergibt "Keine Note". `kurz` zeigt nur den Buchstaben, `stumm` laesst den Vorlesetext weg.
   */
  function abzeichen(note, { gross = false, kurz = false, stumm = false } = {}) {
    const stufe = stufeVon(note);
    const groesse = `${gross ? " gross" : ""}${kurz ? " kurz" : ""}`;
    const vorlesen = (inhalt) => (stumm ? "" : sr(inhalt));
    const versteckt = stumm ? ' aria-hidden="true"' : "";
    if (!stufe) {
      return `<span class="abzeichen keine${groesse}"${versteckt}><span class="form" aria-hidden="true">${ZEICHEN.keine}</span>${kurz ? vorlesen(th("note.keine")) : `<span class="wort">${th("note.keine")}</span>`}</span>`;
    }
    const unsicher = note.vorlaeufig === true;
    const titel = unsicher ? ` title="${th("note.vorlaeufig_titel")}"` : "";
    // "~" vor dem Buchstaben, weil "?" auf der Seite schon "Erklaerung" und "Ursache unbekannt" heisst.
    const zeichen = unsicher ? `<span class="vorlaeufig-zeichen" aria-hidden="true">${ZEICHEN.vorlaeufig}</span>` : "";
    const zusatz = unsicher ? sr(`, ${th("note.vorlaeufig")}`) : "";
    const wort = th(`note.stufe.${stufe}`);
    const form = kurz ? "" : `<span class="form" aria-hidden="true">${FORMEN[stufe]}</span>`;
    // Kurz steht die Note in einer Kachel oder Zelle, deren Titel schon "Note" sagt: vorgelesen wird nur die Stufe.
    return `<span class="abzeichen stufe-${stufe.toLowerCase()}${unsicher ? " vorlaeufig" : ""}${groesse}"${titel}${versteckt}>${kurz ? "" : sr(`${th("note.note")} `)}`
      + `${form}${zeichen}<b class="buchstabe">${stufe}</b>${kurz ? vorlesen(` ${wort}`) : `<span class="wort">${wort}</span>`}${zusatz}</span>`;
  }

  /* ---------------------------------------------------------------- Schaden: Bullet und Balken */

  const VERGLEICH_ZUSTAENDE = ["laedt", "nicht_erreichbar", "aus"];
  const VERGLEICH_GRUENDE = ["rolle", "spec", "modus", "era", "median", "boss_ungeprueft", "top_unklar", "fehler"];

  /**
   * Bullet-Chart des eigenen Boss-DPS gegen Wingman-Mitte und Bestwert; Skala bis zum groesseren Wert x 1,05.
   * Darunter Zahlen und Grenzen des Vergleichs; ohne Vergleich steht der Grund da.
   */
  function bullet(v, { zahl = true, modus = null } = {}) {
    const status = eigen(v, "status");
    if (status !== "ok" || ![v.ich, v.median, v.bestwert].every(istZahl) || v.bestwert <= 0) {
      if (VERGLEICH_ZUSTAENDE.includes(status)) return leer(th(`bullet.${status}`), status === "laedt" ? "laedt" : "");
      const grund = VERGLEICH_GRUENDE.includes(eigen(v, "grund")) ? v.grund : "fehler";
      // "Fuer diesen Boss gibt es noch keinen Wingman-Vergleich." ist schon ein ganzer Satz; mit der Vorlage stuende es doppelt.
      const satz = grund === "boss_ungeprueft" ? th(`bullet.grund.${grund}`) : th("bullet.kein_vergleich", { grund: t(`bullet.grund.${grund}`) });
      return leer(`${ZEICHEN.keine} ${satz}`);
    }
    const max = Math.max(v.bestwert, v.ich) * 1.05;
    const richtung = v.ich > v.median ? "hoch" : v.ich < v.median ? "runter" : "gleich";
    const wort = v.ich > v.bestwert ? "ueber_best" : { hoch: "ueber", runter: "unter", gleich: "gleich" }[richtung];
    const grenzen = [
      esc(text(v.spez) || "–"),
      // Der Block, mit dem verglichen wird (Weg A: der staerkere der Spec), nicht die eigene Schadensart.
      ["power", "condi"].includes(v.bezug_block) ? App.begriff(`art_${v.bezug_block}`, t(`bullet.art.${v.bezug_block}`), false, true) : "",
      ["normal", "cm", "lcm"].includes(modus) ? App.th(`begriffe.${modus}.name`) : "",
      App.begriff("spielstand", t("bullet.spielstand", { era: text(v.era) || "–" }), false, true),
    ].filter(Boolean).join(" · ");
    const aria = t("bullet.aria", { ich: App.zahl(v.ich), mitte: App.zahl(v.median), best: App.zahl(v.bestwert) });
    return `<div class="bullet">
      <div class="bullet-kopf">${zahl ? `<span class="bullet-wert mono">${App.zahl(v.ich)}</span><span class="label">${th("bullet.titel")}</span>` : ""}
        ${App.pfeilPill(richtung, t(`bullet.${wort}`), richtung === "hoch" ? "gruen" : "grau")}</div>
      <div class="spur bullet-spur" role="img" aria-label="${esc(aria)}"><u style="width:${anteil(v.ich, max)}%"></u>
        <s class="mitte" style="left:${anteil(v.median, max)}%"></s><s class="best" style="left:${anteil(v.bestwert, max)}%"></s></div>
      <div class="legende bullet-legende">
        <span><i class="lg-du" aria-hidden="true"></i>${th("bullet.du")} <b class="mono">${App.zahl(v.ich)}</b></span>
        <span><i class="lg-mitte" aria-hidden="true"></i>${App.begriff("gr_wingman_mitte", t("bullet.mitte"))} <b class="mono">${App.zahl(v.median)}</b></span>
        <span><i class="lg-best" aria-hidden="true"></i>${App.begriff("gr_bestwert", t("bullet.best"))} <b class="mono">${App.zahl(v.bestwert)}</b></span></div>
      <div class="klein bullet-grenzen">${App.begriff("wingman", App.t("grafik.bullet.grenzen"), false, true)} ${grenzen}</div></div>`;
  }

  /**
   * Kleiner Balken in einer Tabellenzelle, relativ zu `max`; ohne Wert "–". `mitte` setzt die Mitte-Linie, `sAb` die
   * S-Grenze.
   */
  function inlineBalken(wert, max, { stellen = 0, nachsatz = "", mitte = null, mitteText = "", sAb = null } = {}) {
    if (!istZahl(wert)) return `<span class="inline-balken"><span class="mono">–</span></span>`;
    const gueltig = istZahl(max) && max > 0;
    const breite = gueltig ? anteil(wert, max) : "0.00";
    const titel = mitteText ? `<span>${esc(mitteText)}</span>` : "";
    const marke = gueltig && istZahl(mitte) ? `<s class="mitte" style="left:${anteil(mitte, max)}%">${titel}</s>` : "";
    const grenze = gueltig && istZahl(sAb) ? `<i class="s-grenze" style="left:${anteil(sAb, max)}%"><span>S</span></i>` : "";
    const beschriftet = titel || grenze ? " beschriftet" : "";
    return `<span class="inline-balken"><span class="mono">${App.zahl(wert, stellen)}${esc(nachsatz)}</span>`
      + `<span class="spur${beschriftet}" aria-hidden="true"><u style="width:${breite}%"></u>${marke}${grenze}</span></span>`;
  }

  /**
   * Schaden je Phase: Spur mit eigenem Wert und Marke des Besten; Phasen ohne angreifbaren Boss grau mit Satz.
   * Wingman kennt keine Mitte je Phase.
   */
  function phasenBalken(phasen) {
    const reihen = liste(phasen);
    if (!reihen.length) return leer(th("phase.leer"));
    const max = Math.max(1, ...reihen.flatMap((p) => [p.ich, p.bester]).filter(istZahl)) * 1.05;
    const zeilen = reihen.map((p) => {
      const name = text(p.name) || "–";
      // "Phase" und "Split" sind Fachwoerter: beim ersten Vorkommen mit "?".
      const art = /^split\b/i.test(name) ? "split" : /^phase\b/i.test(name) ? "phase" : null;
      const nameHtml = art ? App.begriff(art, name) : esc(name);
      if (p.breakbar === true) {
        return `<div class="phase-zeile breakbar"><span class="phase-name">${nameHtml}</span><span class="phase-hinweis klein">${ZEICHEN.keine} ${th("phase.breakbar")}</span></div>`;
      }
      const ich = istZahl(p.ich) ? p.ich : null;
      const bester = istZahl(p.bester) ? p.bester : null;
      const aria = t(bester === null ? "phase.aria_allein" : "phase.aria", { name, ich: App.zahl(ich), bester: App.zahl(bester) });
      // Dauer und Ziele der Phase: Ein Split-Balken zaehlt Schaden auf andere Gegner als den Boss.
      const ziele = Array.isArray(p.ziele) ? [...new Set(p.ziele.map(text).filter(Boolean))].join(", ") : "";
      const zusatz = [istZahl(p.dauer_ms) && p.dauer_ms > 0 ? t("phase.dauer", { dauer: zeit(p.dauer_ms) }) : "", ziele ? t("phase.ziele", { ziele }) : ""].filter(Boolean).join(" · ");
      const dauer = zusatz ? `<span class="phase-dauer">${App.esc(zusatz)}</span>` : "";
      return `<div class="phase-zeile"><span class="phase-name">${nameHtml}${dauer}</span>
        <div class="spur phase-spur" role="img" aria-label="${esc(aria)}"><u style="width:${ich === null ? "0.00" : anteil(ich, max)}%"></u>${bester === null ? "" : `<s class="best" style="left:${anteil(bester, max)}%"></s>`}</div>
        <span class="mono phase-wert">${App.zahl(ich)}</span><span class="klein phase-best">${bester === null ? "" : th("phase.bester", { wert: App.zahl(bester) })}</span></div>`;
    });
    return `<div class="phasen-balken">${zeilen.join("")}</div>`;
  }

  /* ---------------------------------------------------------------- Boons */

  const BOONS = ["quickness", "alacrity"];

  /** Skalenende einer Boon-Note (`hoechst` aus dem Kampfbericht); fehlt es in fremden Daten, 100. */
  const boonHoechst = (note) => (istObjekt(note) && istZahl(note.hoechst) && note.hoechst > 0 ? note.hoechst : 100);

  /**
   * Boon-Balken: Spur bis `hoechst`, ab `s_ab` S-Bereich mit Strich, daneben Wert und Note. Ohne Note "ohne Note" mit
   * "?" (niemand hatte den Boon als Aufgabe), ohne Wert "Keine Note". `name` steht nur im Vorlesetext.
   */
  function boonBalken({ wert = null, note = null, ich = false, name = "" } = {}) {
    if (!istZahl(wert)) return `<div class="boon-balken leer"><span class="boon-ohne">${th("note.keine")}</span></div>`;
    const stufe = stufeVon(note);
    const hoechst = boonHoechst(stufe ? note : null);
    const sAb = stufe && istZahl(note.s_ab) ? note.s_ab : null;
    const wertText = Darstellung.prozent(wert, 1);
    const aria = t(stufe ? "boon.aria" : "boon.aria_ohne", { boon: text(name), wert: wertText, hoechst: App.zahl(hoechst), stufe: stufe || "" });
    // Ein Strich mit "S" statt Schraffur: schraffiert heisst in der Zeitachse "Boss nicht angreifbar".
    const grenze = sAb === null ? "" : `<i class="s-grenze" style="left:${anteil(sAb, hoechst)}%"><span aria-hidden="true">S</span></i>`;
    const ende = stufe
      ? abzeichen(note, { kurz: true, stumm: true })
      : `<span class="boon-ohne">${th("boon.ohne_note")}${frage(t("boon.ohne_note"), t("boon.ohne_note_satz", { boon: text(name) || t("boon.der_boon") }))}</span>`;
    return `<div class="boon-balken${ich ? " ich" : ""}"><div class="boon-spur" role="img" aria-label="${esc(aria)}"><u style="width:${anteil(wert, hoechst)}%"></u>${grenze}</div>`
      + `<span class="boon-zahl"><span class="mono">${wertText}</span> <span class="boon-von">${th("boon.von", { hoechst: App.zahl(hoechst) })}</span></span>${ende}</div>`;
  }

  /**
   * Boon-Abdeckung je Untergruppe und Boon; gemessen wird, wie lange die Gruppe den Boon hatte, nicht wer ihn gab.
   * `ichGruppe` steht zuerst.
   */
  function boonRaster(gruppen, { boons = BOONS, ichGruppe = null } = {}) {
    const reihen = liste(gruppen);
    if (!reihen.length) return leer(th("boon.leer"));
    const arten = boons.filter((b) => BOONS.includes(b));
    const sortiert = [...reihen].sort((x, y) => Number(y.gruppe === ichGruppe) - Number(x.gruppe === ichGruppe) || (x.gruppe || 0) - (y.gruppe || 0));
    const grenzen = [...new Set(reihen.flatMap((g) => arten.map((b) => eigen(eigen(g, "noten"), b)))
      .filter((n) => stufeVon(n) && istZahl(n.s_ab)).map((n) => n.s_ab))].sort((x, y) => y - x);
    const kopf = arten.map((b) => `<span class="boon-kopf">${esc(App.t(`begriffe.${b}.name`))}</span>`).join("");
    const zeilen = sortiert.map((g) => {
      const ich = ichGruppe !== null && g.gruppe === ichGruppe;
      const name = t(ich ? "boon.deine" : "boon.gruppe", { n: istZahl(g.gruppe) ? g.gruppe : "?" });
      const zellen = arten.map((b) => boonBalken({ wert: eigen(eigen(g, "abdeckung"), b), note: eigen(eigen(g, "noten"), b), ich, name: App.t(`begriffe.${b}.name`) })).join("");
      return `<span class="boon-gruppe${ich ? " ich" : ""}">${esc(name)}</span>${zellen}`;
    }).join("");
    const legende = grenzen.length
      ? `<div class="legende grafik-legende"><span><i class="lg-s-grenze" aria-hidden="true"><span>S</span></i>${th("boon.legende_s", { grenze: grenzen.map((g) => App.zahl(g)).join(" / ") })}</span></div>` : "";
    return `<div class="boon-raster" style="grid-template-columns:max-content repeat(${arten.length}, minmax(0, 1fr))"><span></span>${kopf}${zeilen}</div>${legende}`;
  }

  /* ---------------------------------------------------------------- Ursache und Erklaerungen */

  /** Ursache einer Episode als Kurzwort (neben dem Zeichen) und Satz; `namen` uebersetzt EI-Kuerzel in Namen. */
  function ursache(u, namen) {
    const art = eigen(u, "art");
    if (art === "mechanik" && text(u.ei_name)) {
      const name = text(eigen(namen, u.ei_name)) || text(u.ei_name);
      // Mit Zeitabstand, weil die Zuordnung nur vermutet ist: "0,3 s davor" oder "0,2 s danach".
      const sekunden = istZahl(u.abstand_ms) ? { s: App.zahl(Math.abs(u.abstand_ms) / 1000, 1) } : null;
      const abstand = !sekunden ? "" : u.abstand_ms > 0 ? t("zeit.ursache.danach", sekunden) : t("zeit.ursache.davor", sekunden);
      return { kurz: name, satz: `${t("zeit.ursache.mechanik", { name })}${abstand ? `, ${abstand}` : ""}`, unsicher: false };
    }
    if (art === "treffer" && text(u.skill)) return { kurz: text(u.skill), satz: t("zeit.ursache.treffer", { name: text(u.skill) }), unsicher: false, englisch: true };
    return { kurz: ZEICHEN.unsicher, satz: t("zeit.ursache.unbekannt"), unsicher: true };
  }

  /** Einzelnes "?" mit Titel und Satz (kern `App.erklaerung`), z. B. hinter einem Link, der selbst schon klickbar ist. */
  function frage(titel, satz) {
    const attribute = App.erklaerung(text(titel), text(satz));
    return attribute ? `<span class="frage" ${attribute}>?</span>` : "";
  }

  /**
   * Wort mit "?" und eigener Erklaerung (z. B. `was` einer Mechanik aus dem Katalog). Gleiches Markup wie
   * App.begriff, damit Klick, Tastatur und Schliessen aus kern gelten; ohne Erklaerung nur das Wort.
   */
  function erklaert(anzeige, erklaerung) {
    const roh = App.esc(text(anzeige));
    if (!text(erklaerung)) return roh;
    const trenn = roh.lastIndexOf(" ") + 1;
    return `<span class="begriff mit-hilfe" tabindex="0" role="button" aria-expanded="false">${roh.slice(0, trenn)}<span class="nb">${roh.slice(trenn)}`
      + `<span class="hilfe" aria-hidden="true">?</span></span><span class="erklaerung">${App.esc(text(erklaerung))}</span></span>`;
  }

  /**
   * Textschluessel fuer den Trend eines Abends: zuerst nach dem Grund (Kill, Phase, Boss-Leben, Fehler je Minute),
   * ohne Grund der allgemeine Text. `vorsatz` ist der Ort in den Texten, z. B. "versuche.trend".
   */
  function trendSchluessel(boss, trend, vorsatz) {
    const grund = ["kill", "phase", "fortschritt", "fehler"].includes(eigen(boss, "trend_grund")) ? boss.trend_grund : null;
    return grund && trend !== "offen" ? `${vorsatz}_${grund}.${trend}` : `${vorsatz}.${trend}`;
  }

  /** Phasenname zum Anzeigen: EI nennt Zwischenphasen "Split N", auf Deutsch "Zwischenphase N". */
  function phasenName(name) {
    const split = /^Split (\d+)$/.exec(text(name));
    return split ? t("phase.split", { n: split[1] }) : text(name);
  }

  /* ---------------------------------------------------------------- Rotation */

  // Nur eingebettete Bilder (symbole.daten_uris), nie eine Adresse: das Fenster laedt nichts Fremdes nach.
  const SYMBOL = /^data:image\/(png|jpeg|webp|gif);base64,[A-Za-z0-9+/=]+$/;
  const STRICH_STUFEN = [1, 5, 10, 30, 60];
  const ZOOM = ["10", "20", "alles"];
  const ZOOM_START = "20";

  /**
   * Kurzname fuer den Kasten ohne Symbol: je Wort die ersten `n` Buchstaben ("Mirror Blade" -> "MB", mit n = 2 "MiBl"),
   * bei einem Wort die ersten n + 2 Zeichen.
   */
  function kurzname(name, n = 1) {
    const woerter = name.split(/[\s:\-]+/).filter(Boolean);
    if (woerter.length < 2) return name.slice(0, n + 2);
    return woerter.slice(0, 3).map((w) => w[0].toUpperCase() + w.slice(1, n)).join("");
  }

  /**
   * Eindeutige Kuerzel fuer Fertigkeitsnamen. Teilen sich zwei ein Kuerzel ("CS"), werden sie laenger ("ChSt",
   * "CoSh"), erst zuletzt kommt eine Ziffer.
   */
  function kurznamen(namen) {
    const karte = new Map();
    let offen = [...new Set(namen.map(text).filter(Boolean))].sort(App.sortieren);
    for (let n = 1; offen.length && n <= 3; n++) {
      const gruppen = new Map();
      for (const name of offen) gruppen.set(kurzname(name, n), [...(gruppen.get(kurzname(name, n)) || []), name]);
      offen = [];
      for (const [kurz, gleich] of gruppen) {
        if (gleich.length === 1 || n === 3) gleich.forEach((name, i) => karte.set(name, i ? `${kurz}${i + 1}` : kurz));
        else offen.push(...gleich);
      }
    }
    return karte;
  }

  /** Namen aller Fertigkeiten der Rotationen `reihen` (fuer kurznamen). */
  function skillNamen(...reihen) {
    return reihen.filter(istObjekt).flatMap((r) => (istObjekt(r.skills) ? Object.values(r.skills) : []).map((s) => text(eigen(s, "name"))));
  }

  function rotationsReihe(r, symbole, name, klasse, von, spanne, basis, tabelle, kuerzel, genutzt) {
    const casts = liste(r.casts).filter((c) => istZahl(c.t_ms));
    const skills = istObjekt(r.skills) ? r.skills : {};
    const x = (ms) => anteil(ms - von, spanne);
    const kaesten = casts.map((c) => {
      const skill = eigen(skills, String(c.id));
      const sname = text(eigen(skill, "name")) || t("rot.unbekannt");
      const schluessel = eigen(skill, "symbol");
      const bild = typeof schluessel === "string" ? eigen(symbole, schluessel) : undefined;
      const dauer = istZahl(c.dauer_ms) && c.dauer_ms > 0 ? c.dauer_ms : 0;
      const abgebrochen = c.abgebrochen === true, auto = c.auto === true;
      const hinweis = [abgebrochen ? t("rot.abgebrochen") : "", auto ? t("rot.auto") : ""].filter(Boolean).join(", ");
      const satz = t("rot.cast", { name: sname, zeit: zeitGenau(c.t_ms), dauer: sekunden(dauer) }) + (hinweis ? `, ${hinweis}` : "");
      tabelle.push([name, zeitGenau(c.t_ms), sname, sekunden(dauer), hinweis]);
      const mitBild = typeof bild === "string" && SYMBOL.test(bild);
      if (!mitBild) genutzt.set(sname, kuerzel.get(sname) || kurzname(sname));
      const inhalt = mitBild ? `<img src="${esc(bild)}" alt="">` : `<span class="kurz" aria-hidden="true">${esc(genutzt.get(sname))}</span>`;
      return `<span class="rot-cast${auto ? " auto" : ""}${abgebrochen ? " abgebrochen" : ""}" style="left:${x(c.t_ms)}%;width:${anteil(dauer, spanne)}%"`
        + ` role="button" tabindex="-1" data-zeit-ms="${Math.round(basis + c.t_ms)}" aria-label="${esc(satz)}" title="${esc(satz)}">`
        + `${inhalt}${abgebrochen ? `<span class="rot-x" aria-hidden="true">${ZEICHEN.tod}</span>` : ""}</span>`;
    }).join("");
    const luecken = liste(r.luecken).filter((l) => istZahl(l.t_ms) && istZahl(l.dauer_ms) && l.dauer_ms > 0).map((l) => {
      const satz = t("rot.luecke", { dauer: sekunden(l.dauer_ms) });
      return `<span class="rot-luecke" style="left:${x(l.t_ms)}%;width:${anteil(l.dauer_ms, spanne)}%" title="${esc(satz)}"><span class="rot-luecke-text">${sekunden(l.dauer_ms)}</span></span>`;
    }).join("");
    // Phasengrenzen dieses Logs: Beim Besten beginnen die Phasen zu anderen Zeiten als bei dir.
    const grenzen = liste(r.phasen).filter((ph) => istZahl(ph.t_ms) && ph.breakbar !== true && ph.t_ms > von && ph.t_ms < von + spanne)
      .map((ph) => `<span class="rot-grenze" style="left:${x(ph.t_ms)}%" title="${esc(t("rot.grenze", { name: text(ph.name), zeit: zeitGenau(ph.t_ms) }))}" aria-hidden="true"></span>`).join("");
    const inhalt = casts.length ? `${grenzen}${luecken}${kaesten}` : `<span class="rot-reihe-leer klein">${th("rot.reihe_leer")}</span>`;
    return `<div class="rot-reihe ${klasse}"><div class="rot-name" title="${esc(name)}">${esc(name)}</div><div class="rot-spur" data-roving>${inhalt}</div></div>`;
  }

  /**
   * Phasenbeginne des eigenen Logs als Kopfzeile der Rotation, denn gleiche Sekunde heisst nicht gleiche Phase.
   * `phasen` = [{name, start_ms}] in Log-Zeit; die Rotation zaehlt ab `basis` (Beginn der ersten Phase).
   */
  function rotationsPhasen(ich, phasen, von, spanne, basis) {
    // Bevorzugt die Phasen aus der eigenen Rotation (relativ zum Beginn), sonst die des Kampfberichts.
    const eigene = liste(eigen(ich, "phasen")).filter((p) => istZahl(p.t_ms) && p.breakbar !== true).map((p) => ({ name: text(p.name), t: p.t_ms }));
    const marken = (eigene.length ? eigene : liste(phasen).filter((p) => istZahl(p.start_ms) && p.breakbar !== true)
      .map((p) => ({ name: text(p.name), t: p.start_ms - basis }))).filter((p) => p.name && p.t >= von && p.t < von + spanne);
    if (!marken.length) return "";
    const html = marken.map((p) => `<span class="rot-phase" style="left:${anteil(p.t - von, spanne)}%" title="${esc(p.name)}">${esc(p.name)}</span>`).join("");
    return `<div class="rot-reihe rot-phasen"><div class="rot-name">${th("rot.phasen")}</div><div class="rot-spur">${html}</div></div>`;
  }

  /**
   * Rotation als Doppelreihe (deine oben, die des Besten darunter) im gleichen Zeitmassstab; Abbrueche mit ✕, Luecken
   * schraffiert, Zoom 10 s / 20 s / alles.
   */
  function rotation({ ich = null, top = null, symbole = {}, namen = {}, kuerzel = null, phasen = [] } = {}) {
    const reihen = [[ich, text(eigen(namen, "ich")) || t("rot.du"), "ich"], [top, text(eigen(namen, "top")) || t("rot.top"), "top"]]
      .filter(([r]) => istObjekt(r));
    const casts = reihen.flatMap(([r]) => liste(r.casts)).filter((c) => istZahl(c.t_ms));
    if (!casts.length) return leer(th("rot.leer"));
    const enden = reihen.flatMap(([r]) => liste(r.luecken)).filter((l) => istZahl(l.t_ms) && istZahl(l.dauer_ms)).map((l) => l.t_ms + l.dauer_ms);
    let von = 0, bis = 0;
    for (const c of casts) {
      von = Math.min(von, c.t_ms);
      bis = Math.max(bis, c.t_ms + (istZahl(c.dauer_ms) ? Math.max(0, c.dauer_ms) : 0));
    }
    for (const e of enden) bis = Math.max(bis, e);
    von = Math.floor(von / 1000) * 1000;
    bis = Math.ceil((bis + 500) / 1000) * 1000;
    const spanne = bis - von;
    // Ein Klick markiert die Zeit im eigenen Log: beide Reihen zaehlen ab Beginn der ersten Phase.
    const basis = istZahl(eigen(ich, "start_ms")) ? ich.start_ms : 0;
    const tabelle = [];
    const kurz = kuerzel instanceof Map ? kuerzel : kurznamen(skillNamen(ich, top));
    const genutzt = new Map();
    const zeilenHtml = reihen.map(([r, name, klasse]) => rotationsReihe(r, symbole, name, klasse, von, spanne, basis, tabelle, kurz, genutzt)).join("");
    // Kuerzel direkt unter dem Raster; nur Kaesten ohne Symbol.
    const kuerzelListe = genutzt.size ? `<p class="klein rot-kuerzel">${th("rot.kuerzel")} ${[...genutzt].sort((a, b) => App.sortieren(a[1], b[1]))
      .map(([name, k]) => `<span class="rot-kuerzel-eintrag"><b class="mono">${esc(k)}</b> ${esc(name)}</span>`).join(" · ")}</p>` : "";
    let achse = "";
    for (let s = Math.ceil(von / 1000); s * 1000 <= bis; s++) {
      const stufen = STRICH_STUFEN.filter((n) => s % n === 0).map((n) => ` s${n}`).join("");
      achse += `<span class="rot-strich${stufen}" style="left:${anteil(s * 1000 - von, spanne)}%">${esc(zeitGenau(s * 1000).replace(/,0$/, ""))}</span>`;
    }
    const luecken = reihen.reduce((n, [r]) => n + liste(r.luecken).length, 0);
    const aktionen = casts.filter((c) => c.auto !== true).length;
    const zoom = ZOOM.map((z) => `<button type="button" class="chip" data-zoom-wahl="${z}" aria-pressed="false">${z === "alles" ? th("rot.zoom_alles") : th("rot.zoom_s", { n: z })}</button>`).join("");
    const legende = `<div class="legende grafik-legende">
      <span><i class="lg-cast abgebrochen" aria-hidden="true">${ZEICHEN.tod}</i>${th("rot.legende_abgebrochen")}</span>
      <span><i class="lg-cast auto" aria-hidden="true"></i>${App.begriff("auto_angriff", t("rot.legende_auto"), false, true)}</span>
      <span><i class="lg-luecke" aria-hidden="true"></i>${App.begriff("gr_luecke", t("rot.legende_luecke"), false, true)}</span>
      <span><i class="lg-grenze" aria-hidden="true"></i>${th("rot.legende_grenze")}</span>
      <span>${th("rot.legende_achse")}</span></div>`;
    const spalten = ["reihe", "zeit", "skill", "dauer", "hinweis"].map((s) => t(`rot.spalte.${s}`));
    return `<div class="rotation" data-zoom="${ZOOM_START}" data-dauer-s="${spanne / 1000}" role="group" aria-label="${th("rot.aria", { casts: aktionen, luecken })}">
      <div class="chips rot-zoom" role="group" aria-label="${th("rot.zoom")}">${zoom}</div>
      <div class="quer rot-quer" data-quer-hinweis="grafik.rot.quer_hinweis"><div class="rot-bahnen">${rotationsPhasen(ich, phasen, von, spanne, basis)}${zeilenHtml}
        <div class="rot-reihe rot-achse" aria-hidden="true"><div class="rot-name"></div><div class="rot-spur">${achse}</div></div>
        <div class="rot-bahn" data-zeitbahn data-von-ms="${Math.round(basis + von)}" data-bis-ms="${Math.round(basis + bis)}" data-versatz-ms="${Math.round(basis)}"></div>
      </div></div><p class="klein rot-gewaehlt" role="status">${th("rot.gewaehlt_leer")}</p>${kuerzelListe}${legende}${alsTabelle(spalten, tabelle)}</div>`;
  }

  /* ---------------------------------------------------------------- Raid-Abend: kleine Vielfache, Raster, Merkzettel */

  /**
   * Sparkline: kleine Linie ueber die Versuche, letzter Punkt gefuellt. `min`/`max` setzen die
   * gemeinsame Skala einer Zeile; fehlende Werte unterbrechen die Linie.
   */
  function sparkline(werte, { min = null, max = null, breite = 72, hoehe = 24 } = {}) {
    const reihe = (Array.isArray(werte) ? werte : []).map((w) => (istZahl(w) ? w : null));
    const da = reihe.filter((w) => w !== null);
    const aria = t("sparkline", { werte: reihe.map((w) => App.zahl(w)).join(", ") || "–" });
    if (!da.length) return `<span class="sparkline leer" role="img" aria-label="${esc(aria)}">–</span>`;
    const svg = Darstellung.svg;
    const lo = istZahl(min) ? min : Math.min(...da);
    const hi = istZahl(max) && max > lo ? max : Math.max(lo + 1, ...da);
    const x = reihe.length === 1 ? () => breite / 2 : svg.skala(0, reihe.length - 1, 4, breite - 4);
    const y = svg.skala(lo, hi, hoehe - 4, 4);
    const punkt = (i) => [x(i).toFixed(1), y(reihe[i]).toFixed(1)];
    let inhalt = "", stueck = [];
    const abschliessen = () => {
      if (stueck.length > 1) inhalt += svg.pfad(stueck, 'class="sl-linie"');
      stueck = [];
    };
    reihe.forEach((w, i) => (w === null ? abschliessen() : stueck.push(punkt(i))));
    abschliessen();
    const letzter = reihe.length - 1 - [...reihe].reverse().findIndex((w) => w !== null);
    reihe.forEach((w, i) => {
      // Groessere Punkte, damit gleiche Werte nebeneinander als eigene Versuche zu sehen sind.
      if (w !== null) inhalt += svg.kreis(...punkt(i), i === letzter ? 3.6 : 2.8, ` class="${i === letzter ? "sl-letzter" : "sl-punkt"}"`);
    });
    return `<span class="sparkline">${svg.rahmen(breite, hoehe, aria, inhalt, hoehe)}</span>`;
  }

  // Tode und Downs nur bis zum geschaetzten Wipe-Beginn (sonst "Tode 10" bei einem Wipe); Schluessel in `reihen` ->
  // Zeilentext.
  const VERSUCH_REIHEN = [["tode_vor_wipe", "tode"], ["downs_vor_wipe", "downs"], ["fehler", "fehler"], ["dauer_s", "dauer_s"]];
  const TREND = { besser: ZEICHEN.erreicht, gleich: "≈", schlechter: ZEICHEN.weit, offen: ZEICHEN.keine };

  /**
   * Versuchsvergleich eines Bosses (kleine Vielfache): Zeile je Kennzahl, Spalte je Versuch, rechts eine Sparkline
   * mit gemeinsamer Skala der Zeile, darunter der Trend in Worten. `boss` aus abend().
   */
  function versuchsTabelle(boss) {
    const versuche = liste(eigen(boss, "versuche"));
    if (!versuche.length) return leer(th("versuche.leer"));
    const reihen = istObjekt(boss.reihen) ? boss.reihen : {};
    const kopf = versuche.map((v, i) => {
      const nr = istZahl(v.nr) ? v.nr : i + 1;
      const rest = v.erfolg !== true && istZahl(v.boss_rest) ? `<span class="klein vs-rest">${th("versuche.rest", { rest: App.zahl(v.boss_rest, 1) })}</span>` : "";
      return `<th scope="col" class="r vs-kopf"><span>${th("versuche.versuch", { n: nr })}</span>${Darstellung.ergebnisPill(v.erfolg === true, false)}${rest}</th>`;
    }).join("");
    const zeilenHtml = VERSUCH_REIHEN.map(([feld, art]) => {
      const roh = Array.isArray(reihen[feld]) ? reihen[feld] : versuche.map((v) => v[feld]);
      const werte = versuche.map((_, i) => (istZahl(roh[i]) ? roh[i] : null));
      const zellen = werte.map((w) => `<td class="r mono">${w === null ? "–" : art === "dauer_s" ? Darstellung.dauer(w * 1000) : App.zahl(w)}</td>`).join("");
      const da = werte.filter((w) => w !== null);
      const kopf = art === "fehler" ? App.begriff("einzelfehler", t("versuche.zeile.fehler"), false, true)
        : art === "dauer_s" ? th(`versuche.zeile.${art}`) : App.begriff("ab_nach_wipe", t(`versuche.zeile.${art}`), false, true);
      return `<tr><th scope="row">${kopf}</th>${zellen}<td>${sparkline(werte, { min: 0, max: da.length ? Math.max(...da) : null })}</td></tr>`;
    }).join("");
    const trend = Object.hasOwn(TREND, eigen(boss, "trend") ?? "") ? boss.trend : "offen";
    return `<div class="quer"><table class="tabelle dicht grafik-tabelle versuche"><thead><tr><th scope="col"></th>${kopf}<th scope="col">${th("versuche.verlauf")}</th></tr></thead>
      <tbody>${zeilenHtml}</tbody></table></div>
      <p class="klein vs-trend"><b class="zeichen" aria-hidden="true">${TREND[trend]}</b> ${th(trendSchluessel(boss, trend, "versuche.trend"))}</p>`;
  }

  /**
   * Merkzettel fuers Briefing: 1 bis 3 Punkte mit Haken, "Als Text kopieren" fuer Discord. Nur Abgehaktes wird
   * kopiert; `link(eintrag)` und das "?" aus `e.hilfe` stehen nie im Text.
   */
  function merkzettel(eintraege, { titel = "", leerText = null, link = () => "" } = {}) {
    const punkte = liste(eintraege);
    if (!punkte.length) return leer(leerText ? esc(leerText) : th("merk.leer"));
    const html = punkte.map((e) => {
      const unsicher = e.vorlaeufig === true;
      const name = text(e.name);
      return `<li class="mz-punkt${unsicher ? " unsicher" : ""}"><div class="mz-zeile">
        <label class="mz-haken"><input type="checkbox" checked><span class="mz-satz">${name ? `<b>${esc(name)}</b>${hilfe(e)}: ` : ""}${esc(text(e.satz))}</span></label>
        <span class="pill grau mono mz-zahl">${th("merk.mal", { n: App.zahl(e.zahl) })}</span>
        ${unsicher ? `<span class="pill grau mz-vorlaeufig" title="${th("note.vorlaeufig_titel")}">${ZEICHEN.vorlaeufig} ${th("note.vorlaeufig")}</span>` : ""}</div>
        ${text(e.ausweichen) ? `<div class="klein mz-ausweichen">${esc(text(e.ausweichen))}</div>` : ""}${link(e)}</li>`;
    }).join("");
    return `<div class="merkzettel" data-titel="${esc(text(titel))}"><p class="klein mz-erklaerung">${th("merk.haken")}</p><ol class="mz-liste">${html}</ol>
      <div class="mz-fuss"><button type="button" class="knopf mz-kopieren" data-grafik="kopieren">${th("merk.kopieren")}</button>
        <span class="klein mz-status" role="status"></span></div>
      <details class="mz-vorschau"><summary>${th("merk.vorschau")}</summary><pre class="mz-text"></pre></details></div>`;
  }

  /* ---------------------------------------------------------------- Interaktion */

  /**
   * Markiert `ms` (Zeit im eigenen Log) in allen Zeitgrafiken unter `wurzel`; `quelle` bekommt aria-pressed. Die
   * Beschriftung der Marke folgt der Achse ihrer Grafik (Rotation: ab Beginn der ersten Phase, data-versatz-ms).
   */
  function zeitMarkieren(wurzel, ms, quelle = null) {
    for (const bahn of wurzel.querySelectorAll("[data-zeitbahn]")) {
      const von = Number(bahn.dataset.vonMs), bis = Number(bahn.dataset.bisMs);
      const achse = ms - (Number(bahn.dataset.versatzMs) || 0);
      let marke = bahn.querySelector(".zeit-marke");
      if (!marke) {
        marke = document.createElement("span");
        marke.className = "zeit-marke";
        marke.setAttribute("aria-hidden", "true");
        bahn.append(marke);
      }
      const drin = bis > von && ms >= von && ms <= bis;
      marke.hidden = !drin;
      if (drin) {
        marke.style.left = `${anteil(ms - von, bis - von)}%`;
        const beschriftung = achse < 0 ? zeitGenau(achse) : zeit(achse);
        marke.dataset.zeit = beschriftung;
        marke.title = t("zeit.marke", { zeit: beschriftung });
      }
    }
    wurzel.querySelectorAll("[data-zeit-ms][aria-pressed]").forEach((e) => e.removeAttribute("aria-pressed"));
    if (quelle) quelle.setAttribute("aria-pressed", "true");
  }

  /** Zoom einer Rotation: sichtbare Sekunden auf die freie Breite verteilen, Striche und Dichte anpassen. */
  // Ab so vielen Pixeln je Sekunde haben Symbole und Kurznamen Platz (Casts liegen oft 0,9 s auseinander,
  // ein Kasten ist 26 px breit); darunter zeigt die Rotation nur duenne Striche.
  const PX_JE_S_SYMBOLE = 30;

  /** Freie Breite der Zeitspur einer Rotation in Pixeln. */
  function rotationsPlatz(r) {
    const box = r.querySelector(".rot-quer");
    const name = r.querySelector(".rot-name");
    const rand = parseFloat(getComputedStyle(r).getPropertyValue("--rot-rand")) || 0;
    return Math.max(200, box.clientWidth - (name ? name.offsetWidth : 0) - 2 * rand);
  }

  // Hoechstens so viele Zeilen je Reihe; was dann noch ueberlappt, liegt in der Zeile, die am fruehesten frei wird.
  const SPUREN_MAX = 5;

  /**
   * Verteilt Kaesten auf Zeilen ohne Ueberlappung; jeder ist mindestens so breit wie sein Kuerzel. Erst schreiben,
   * einmal messen, dann setzen, sonst misst der Browser je Kasten neu.
   */
  function spurenVerteilen(r, breite) {
    if (!r.getClientRects().length) return; // zugeklappt: der ResizeObserver ruft beim Aufklappen erneut
    const eng = r.classList.contains("eng");
    const spuren = [...r.querySelectorAll(".rot-reihe.ich .rot-spur, .rot-reihe.top .rot-spur")];
    const kaesten = spuren.map((spur) => [...spur.querySelectorAll(".rot-cast")]
      .sort((a, b) => parseFloat(a.style.left) - parseFloat(b.style.left)));
    for (const k of kaesten.flat()) {
      const kurz = k.querySelector(".kurz");
      k.style.minWidth = !eng && kurz ? `${kurz.scrollWidth + 8}px` : "";
    }
    const masse = kaesten.map((reihe) => reihe.map((k) => {
      const start = (parseFloat(k.style.left) / 100) * breite;
      return [start, start + Math.max(k.offsetWidth, (parseFloat(k.style.width) / 100) * breite)];
    }));
    spuren.forEach((spur, i) => {
      const enden = [];
      kaesten[i].forEach((k, j) => {
        const [start, ende] = masse[i][j];
        let zeile = eng ? 0 : enden.findIndex((e) => e <= start + 1);
        if (zeile < 0) zeile = enden.length < SPUREN_MAX ? enden.length : enden.indexOf(Math.min(...enden));
        enden[zeile] = Math.max(enden[zeile] || 0, ende);
        k.style.setProperty("--zeile", String(zeile));
      });
      spur.style.setProperty("--zeilen", String(Math.max(1, enden.length)));
    });
  }

  function zoomen(r, wahl) {
    const dauer = Number(r.dataset.dauerS) || 1;
    const platz = rotationsPlatz(r);
    const sichtbar = wahl === "alles" ? dauer : Math.min(dauer, Number(wahl) || Number(ZOOM_START));
    const proSekunde = platz / sichtbar;
    const breite = Math.round(proSekunde * dauer);
    r.style.setProperty("--rot-breite", `${breite}px`);
    r.dataset.zoom = ZOOM.includes(wahl) ? wahl : ZOOM_START;
    // Beschriftete Striche mindestens 60 px auseinander, damit sich die Zeiten nicht ueberlappen.
    r.dataset.striche = STRICH_STUFEN.find((s) => s * proSekunde >= 60) || 60;
    r.classList.toggle("eng", proSekunde < PX_JE_S_SYMBOLE);
    spurenVerteilen(r, breite);
    r.querySelectorAll("[data-zoom-wahl]").forEach((c) => {
      const an = c.dataset.zoomWahl === r.dataset.zoom;
      c.classList.toggle("an", an);
      c.setAttribute("aria-pressed", String(an));
    });
  }

  /** Klappt die Extra-Elemente eines "Alle n zeigen"-Knopfs auf (`alle`) oder wieder zu. */
  function mehrSetzen(knopf, alle) {
    const bereich = knopf.closest("[data-mehr-bereich]");
    if (!bereich) return;
    bereich.querySelectorAll(".mehr-extra").forEach((z) => { z.hidden = !alle; });
    knopf.setAttribute("aria-expanded", String(alle));
    knopf.textContent = alle ? t("weniger_zeigen") : knopf.dataset.zu || t("mehr_zeigen", { n: App.zahl(Number(knopf.dataset.n)) });
  }

  /** Text des Merkzettels fuer Discord: nur Punkte mit Haken, aus dem gezeichneten Inhalt (nur textContent). */
  // "?" am Namen eines Merkpunkts, wenn er `hilfe` {titel, satz} traegt.
  const hilfe = (e) => (istObjekt(e.hilfe) ? frage(e.hilfe.titel, e.hilfe.satz) : "");
  // Satz eines Merkpunkts ohne das "?" am Namen.
  const satzOhneFrage = (el) => [...el.childNodes].filter((n) => !(n.classList && n.classList.contains("frage"))).map((n) => n.textContent).join("");

  function merkText(box) {
    const gewaehlt = [...box.querySelectorAll(".mz-punkt")].filter((li) => li.querySelector(".mz-haken input").checked);
    const zeilen = gewaehlt.map((li, i) => {
      const ausweichen = li.querySelector(".mz-ausweichen");
      const vorlaeufig = li.classList.contains("unsicher") ? ` [${t("note.vorlaeufig")}]` : "";
      return `${i + 1}. ${satzOhneFrage(li.querySelector(".mz-satz"))}${vorlaeufig} (${li.querySelector(".mz-zahl").textContent})${ausweichen ? ` ${ausweichen.textContent}` : ""}`;
    });
    return [t("merk.kopf", { titel: box.dataset.titel || "" }).trim(), ...(zeilen.length ? zeilen : [t("merk.nichts")])].join("\n");
  }

  /** Vorschau eines Merkzettels auf den Stand der Haken bringen. */
  function vorschau(box) {
    box.querySelector(".mz-text").textContent = merkText(box);
  }

  /** Merkzettel als Text in die Zwischenablage (`Dom.kopieren`, mit Rueckfall fuer aeltere WebViews). */
  async function kopieren(box) {
    const geklappt = await Dom.kopieren(merkText(box));
    box.querySelector(".mz-status").textContent = t(geklappt ? "merk.kopiert" : "merk.fehler");
  }

  function klick(wurzel, e) {
    const ziel = e.target.closest("[data-zeit-ms], [data-grafik], [data-zoom-wahl]");
    if (!ziel || !wurzel.contains(ziel)) return;
    if (ziel.dataset.zoomWahl) zoomen(ziel.closest(".rotation"), ziel.dataset.zoomWahl);
    else if (ziel.dataset.grafik === "mehr") mehrSetzen(ziel, ziel.getAttribute("aria-expanded") !== "true");
    else if (ziel.dataset.grafik === "kopieren") kopieren(ziel.closest(".merkzettel"));
    else {
      zeitMarkieren(wurzel, Number(ziel.dataset.zeitMs), ziel);
      // Ohne Maus gibt es keinen Tooltip: der Name der gewaehlten Fertigkeit steht unter der Rotation.
      const gewaehlt = ziel.classList.contains("rot-cast") ? ziel.closest(".rotation").querySelector(".rot-gewaehlt") : null;
      if (gewaehlt) gewaehlt.textContent = ziel.getAttribute("aria-label");
    }
  }

  /** Pfeiltasten, Pos1 und Ende wandern in einer Gruppe [data-roving]; nur das aktive Element ist ein Tab-Halt. */
  function taste(e) {
    const el = e.target;
    if (!(el instanceof Element) || !el.matches("[data-zeit-ms]")) return;
    if ((e.key === "Enter" || e.key === " ") && el.tagName !== "BUTTON") {
      e.preventDefault();
      el.click();
      return;
    }
    const gruppe = el.closest("[data-roving]");
    if (!gruppe) return;
    const reihe = [...gruppe.querySelectorAll("[data-zeit-ms]")].filter((x) => x.getClientRects().length);
    const i = reihe.indexOf(el);
    const neu = { ArrowRight: i + 1, ArrowDown: i + 1, ArrowLeft: i - 1, ArrowUp: i - 1, Home: 0, End: reihe.length - 1 }[e.key];
    if (neu === undefined || i < 0) return;
    e.preventDefault();
    const ziel = reihe[Math.max(0, Math.min(reihe.length - 1, neu))];
    el.tabIndex = -1;
    ziel.tabIndex = 0;
    ziel.focus();
    ziel.scrollIntoView({ block: "nearest", inline: "nearest" });
  }

  /**
   * Haengt die Interaktion an `wurzel` (nach jedem Zeichnen erneut aufrufen): Zeitpunkt markieren, Pfeiltasten, Zoom,
   * "Mehr zeigen", Merkzettel kopieren.
   */
  function verdrahten(wurzel) {
    if (!wurzel.dataset.grafikVerdrahtet) {
      wurzel.dataset.grafikVerdrahtet = "1";
      wurzel.addEventListener("click", (e) => klick(wurzel, e));
      wurzel.addEventListener("keydown", taste);
      wurzel.addEventListener("change", (e) => {
        const box = e.target instanceof Element && e.target.matches(".mz-haken input") ? e.target.closest(".merkzettel") : null;
        if (box) vorschau(box);
      });
    }
    wurzel.querySelectorAll(".merkzettel").forEach(vorschau);
    for (const gruppe of wurzel.querySelectorAll("[data-roving]")) {
      const reihe = [...gruppe.querySelectorAll("[data-zeit-ms]")];
      if (reihe.length && !reihe.some((x) => x.tabIndex === 0)) reihe[0].tabIndex = 0;
    }
    for (const r of wurzel.querySelectorAll(".rotation:not([data-bereit])")) {
      r.dataset.bereit = "1";
      // Im kleinen Fenster haetten 20 s keinen Platz fuer Symbole: dann mit 10 s beginnen.
      zoomen(r, rotationsPlatz(r) / Number(ZOOM_START) < PX_JE_S_SYMBOLE ? "10" : r.dataset.zoom);
      // Im naechsten Bild: direkt im Beobachter aendert der Zoom die Groesse erneut ("ResizeObserver loop").
      new ResizeObserver(() => requestAnimationFrame(() => zoomen(r, r.dataset.zoom))).observe(r.querySelector(".rot-quer"));
    }
  }

  return {
    ZEICHEN, STUFEN, BOONS, VERGLEICH_GRUENDE, istZahl, istObjekt, liste, text, zahl, anzahl, pos, boonHoechst, ursache, erklaert, frage, phasenName, trendSchluessel, mehrKnopf, mehrSetzen,
    kurzname, kurznamen, skillNamen, abzeichen, bullet, inlineBalken, phasenBalken, boonBalken, boonRaster, rotation,
    sparkline, versuchsTabelle, merkzettel, zeitMarkieren, verdrahten,
  };
})();

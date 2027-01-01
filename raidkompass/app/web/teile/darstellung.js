/* Gemeinsame Bausteine der Raidkompass-Seiten: Formate, Pills, SVG-Helfer, Diagramm, Auswertungs-Karte. Texte
   kommen aus texte/de.json (App.t), fremde Zeichenketten gehen durch App.esc. */

const Darstellung = (() => {
  const esc = (x) => App.esc(x);
  const NUR_TAG = /^\d{4}-\d{2}-\d{2}$/;

  /** Dauer als m:ss. */
  function dauer(ms) {
    const s = Math.round(ms / 1000);
    return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  }

  /** Mittlere Breite eines Zeichens der Diagramm-Beschriftung (15 px Schrift) im viewBox-Mass, zum Vermeiden von Ueberlappung. */
  const ZEICHEN_PX = 8.5;

  /**
   * Datum und Uhrzeit in der Ortszeit, kurz ("11.12. 20:41") oder mit Jahr ("11.12.2026 20:41"), aus ISO-Text oder
   * Millisekunden; ohne gueltigen Wert "–".
   */
  function datum(iso, mitJahr = false) {
    // Getrennt formatiert, weil toLocaleString ein Komma hinter den Punkt setzt ("11.12., 20:41").
    const d = new Date(iso && (typeof iso === "string" || typeof iso === "number") ? iso : NaN);
    if (Number.isNaN(d.getTime())) return "–";
    const tagTeil = App.datum(d, { day: "2-digit", month: "2-digit", ...(mitJahr ? { year: "numeric" } : {}) });
    return `${tagTeil} ${App.datum(d, { hour: "2-digit", minute: "2-digit" })}`;
  }

  // Nur ein ISO-Zeitpunkt mit Uhrzeit gilt; Date() liest sonst auch Text wie "0" als Datum.
  const ISO_ZEIT = /^\d{4}-\d\d-\d\d[T ]\d\d:\d\d/;

  /** Uhrzeit "19:02" in Ortszeit aus einem ISO-Zeitpunkt (z. B. Serverzeit in UTC); ohne gueltigen Wert `leer`. */
  function uhrzeit(iso, leer = "–") {
    const d = new Date(typeof iso === "string" && ISO_ZEIT.test(iso) ? iso : "");
    return Number.isNaN(d.getTime()) ? leer : App.datum(d, { hour: "2-digit", minute: "2-digit" });
  }

  /**
   * Datum ohne Uhrzeit. Ein reiner Tag ("2026-12-14") gilt in Ortszeit: `new Date` nimmt ihn sonst als UTC, westlich
   * davon stuende der Vortag da.
   */
  function tag(iso) {
    const wert = NUR_TAG.test(String(iso)) ? `${iso}T00:00` : iso;
    return wert ? App.datum(wert, { day: "2-digit", month: "2-digit", year: "numeric" }) : "–";
  }

  /**
   * Reiner Tag ("2026-12-14") als Datum; andere Angaben (Era, fertiger Text) bleiben, wie sie sind, nichts wird
   * `leer`.
   */
  function tagOder(wert, leer = "") {
    return NUR_TAG.test(String(wert)) ? tag(wert) : String(wert ?? leer);
  }

  /** Text-Schluessel zur Zahl `n`: mit genau 1 die Einzahl `<schluessel>_eins`. */
  const jeZahl = (schluessel, n) => (Number(n) === 1 ? `${schluessel}_eins` : schluessel);

  /** Prozentwert mit Strich bei fehlendem Wert. */
  function prozent(wert, stellen = 0) {
    // Zeichen je Sprache (`einheit.prozent`), im Deutschen mit geschuetztem Leerzeichen: "76" und "%" stehen nie in zwei Zeilen.
    return wert === null || wert === undefined ? "–" : `${App.zahl(wert, stellen)}${App.t("einheit.prozent")}`;
  }

  /** Kill oder Wipe als Pill; in Listen `hilfe = false`, damit nicht nur die erste Zeile ein "?" traegt. */
  function ergebnisPill(erfolg, hilfe = null) {
    return erfolg
      ? `<span class="pill gruen">${App.begriff("kill", App.t("kampf.kill"), false, hilfe)}</span>`
      : `<span class="pill rot">${App.begriff("wipe", App.t("kampf.wipe"), false, hilfe)}</span>`;
  }

  /** Pill fuer den Modus; Normal bleibt unauffaellig, Challenge Mode ist ausgeschrieben. Beide mit Erklaerung. */
  function modusPill(modus, hilfe = null) {
    if (modus === "cm" || modus === "lcm") return `<span class="pill gelb">${App.begriff(modus, null, false, hilfe)}</span>`;
    return `<span class="pill grau">${App.begriff("normal", App.t("kampf.normal"), false, hilfe)}</span>`;
  }

  /**
   * Kleine Pille "nur CM" an einer Mechanik, die es nur im Challenge Mode gibt, in Farbe und "?" wie die CM-Pille des
   * Modus. In der Auswertung steht sie nur in CM-Kaempfen, im Guide an der Mechanik-Karte.
   */
  function nurCmPille(hilfe = null) {
    return `<span class="pill gelb nur-cm">${App.begriff("cm", App.t("kampf.nur_cm"), false, hilfe)}</span>`;
  }

  /** "1 Down, 2 Tode" als Text. */
  function downsTodeText(downs, tode) {
    const teil = (art, n) => App.t(`bewertung.anzahl.${art}_${Number(n) === 1 ? "1" : "n"}`, { n });
    return App.t("werte.downs_tode_titel", { downs: teil("down", downs), tode: teil("tod", tode) });
  }

  /**
   * Downs und Tode als Zahl mit Zeichen: "!" bei Downs, "x" bei Toden, nie nur Farbe.
   * Ohne Downs und Tode bleibt es eine ruhige Zahl.
   */
  function downsTode(downs, tode) {
    const text = App.th("werte.downs_tode_wert", { downs, tode });
    const titel = App.esc(downsTodeText(downs, tode));
    if (tode > 0) return `<span class="pill rot" title="${titel}"><span class="zeichen" aria-hidden="true">✕</span> ${text}</span>`;
    if (downs > 0) return `<span class="pill gelb" title="${titel}"><span class="zeichen" aria-hidden="true">!</span> ${text}</span>`;
    return `<span class="mono" title="${titel}">${text}</span>`;
  }

  /**
   * Einordnung des Boss-DPS gegen den eigenen Normalwert: Pfeil als Form plus Wort.
   * Leer, wenn es keine Vergleichsbasis gibt. `g` sind die Grenzen aus der Api.
   */
  function dpsEinordnung(w, g) {
    if (w.gegen_median === null || w.gegen_median === undefined) return "";
    const abstand = w.gegen_median - 100;
    const richtung = Math.abs(abstand) <= g.trend_gleich_prozent ? "gleich" : abstand > 0 ? "hoch" : "runter";
    return `${App.pfeil(richtung)} ${App.th(`werte.ein_${richtung}`)}`;
  }

  /** Die eine Vergleichsbasis des Boss-DPS in Worten: "108 % von 12.206 (Median deiner 5 Kills davor)". */
  function dpsBasis(w) {
    return `${App.th(jeZahl("werte.boss_dps_hinweis", w.median_basis_n), { prozent: App.zahl(w.gegen_median), median: App.zahl(w.median_basis), n: w.median_basis_n })} ${App.th("werte.boss_dps_rolle")}`;
  }

  /** Text zum Anteil am Squad-Schaden: nur Schadensrollen bekommen den Richtwert, andere einen Hinweis. */
  function anteilHinweis(w, spielerAnzahl) {
    if (w.squad_anteil === null || !w.fairer_anteil) return App.th("werte.anteil_ohne");
    if (w.massstab === "dps") return App.th("werte.anteil_hinweis", { spieler: spielerAnzahl, fair: App.zahl(w.fairer_anteil, 0) });
    return w.massstab ? App.th("werte.anteil_nicht_dps") : App.th("werte.anteil_rolle_offen");
  }

  /** "Raid, Wing 1" oder nur die Kategorie. */
  function kategorieText(kategorie, wing) {
    const name = App.t(`kaempfe.kategorie.${kategorie}`);
    return wing ? `${name}, ${App.t("kaempfe.wing", { n: wing })}` : name;
  }

  /** Karte mit Fortschritt der Auswertung (nur wenn noch Logs warten). */
  function auswertungsKarte(status) {
    if (!status || status.fehler || status.wartend + status.laeuft === 0) return "";
    const anteil = status.gesamt ? (status.erledigt / status.gesamt) * 100 : 0;
    return `<section class="karte anim" id="auswertung-karte">
      <div class="karte-titel"><span>${App.th("app.auswertung_titel")}</span>
        <span class="pill gelb">${App.th("app.auswertung_zeile", { erledigt: App.zahl(status.erledigt), gesamt: App.zahl(status.gesamt) })}</span></div>
      <div class="klein" style="margin-bottom:10px">${App.th("app.auswertung_text")}</div>
      <div class="spur"><u data-breite="${anteil.toFixed(1)}"></u></div>
    </section>`;
  }

  /** Hinweiskarte, wenn die Auswertung nicht laufen kann (Programm oder Ordner fehlt). */
  /** Roter Hinweis der Auswertung (z. B. Log-Ordner fehlt); lange Saetze brechen um. */
  function hinweisKarte(status) {
    if (!status || !status.hinweis) return "";
    return `<section class="karte anim"><span class="pill rot lang">${App.th("app." + status.hinweis)}</span></section>`;
  }

  /** Fehlerkarte; bekannte Codes haben einen Text unter "fehler.<code>". */
  /** Text zu einem Fehlercode der Api (`fehler.<code>` in de.json), sonst der Code selbst. */
  function fehlerText(fehler) {
    const text = App.t(`fehler.${fehler}`);
    return text === `fehler.${fehler}` ? String(fehler) : text;
  }

  function fehlerKarte(fehler) {
    return `<section class="karte fehler">${esc(fehlerText(fehler))}</section>`;
  }

  /**
   * Kleiner SVG-Helfer fuer Diagramm und Grafik-Bausteine. Zahlen kommen formatiert, fremde Texte gehen nur ueber
   * `aria` und `titel` hinein und werden hier escaped.
   */
  const svg = {
    /** Lineare Abbildung des Wertebereichs [lo, hi] auf die Strecke [a, b]; ein leerer Bereich zaehlt als 1. */
    skala: (lo, hi, a, b) => (v) => a + ((v - lo) / (hi - lo || 1)) * (b - a),
    /** Aeusseres <svg> mit viewBox, voller Breite, fester Hoehe (wenn `hoehePx`) und Kurztext `aria` (Text). */
    rahmen: (breite, hoehe, aria, inhalt, hoehePx = null) =>
      `<svg viewBox="0 0 ${breite} ${hoehe}" width="100%" ${hoehePx ? `height="${hoehePx}"` : ""} role="img" aria-label="${esc(aria)}">${inhalt}</svg>`,
    /** Linie; `titel` (Text) erscheint beim Darueberfahren. */
    linie: (x1, y1, x2, y2, attribute, titel = null) =>
      `<line x1="${x1}" x2="${x2}" y1="${y1}" y2="${y2}" ${attribute}${titel === null ? "/>" : `><title>${esc(titel)}</title></line>`}`,
    /** Senkrechte Marke bei `x` von `oben` bis `unten` (Patch, Zeitpunkt). */
    marke: (x, oben, unten, attribute, titel = null) => svg.linie(x, oben, x, unten, attribute, titel),
    /** Text; `inhalt` ist schon escaptes HTML. */
    text: (x, y, inhalt, attribute) => `<text x="${x}" y="${y}" ${attribute}>${inhalt}</text>`,
    /** Kreis; `titel` (Text) erscheint beim Darueberfahren. */
    kreis: (cx, cy, r, attribute, titel = null) =>
      `<circle cx="${cx}" cy="${cy}" r="${r}"${attribute}${titel === null ? "/>" : `><title>${esc(titel)}</title></circle>`}`,
    /** Linienzug durch [[x, y], ...] (Zahlen schon formatiert). */
    pfad: (punkte, attribute) => `<path d="${punkte.map(([x, y], n) => `${n ? "L" : "M"}${x} ${y}`).join(" ")}" ${attribute}/>`,
  };

  /**
   * Liniendiagramm der Boss-DPS einer Reihe als SVG-Text. `reihe` ist das Ergebnis von verlauf(): punkte, band,
   * median, patches. Optionen: breite, hoehe, gross (mit Achsen und Patch-Markern).
   */
  function diagramm(reihe, { breite = 380, hoehe = 96, gross = false } = {}) {
    const punkte = reihe.punkte;
    if (!punkte.length) return "";
    const links = gross ? 62 : 10, rechts = 14, oben = gross ? 16 : 10, unten = gross ? 34 : 10;
    const werte = punkte.map((p) => p.wert);
    if (reihe.band) werte.push(...reihe.band);
    let lo = Math.min(...werte), hi = Math.max(...werte);
    const luft = (hi - lo || hi || 1) * 0.12;
    lo = Math.max(0, lo - luft);
    hi += luft;
    const x = (i) => links + (punkte.length === 1 ? (breite - links - rechts) / 2 : (i * (breite - links - rechts)) / (punkte.length - 1));
    const y = svg.skala(lo, hi, hoehe - unten, oben);
    let inhalt = "";
    const striche = gross ? 4 : 2;
    for (let k = 0; k <= striche; k++) {
      const wert = lo + ((hi - lo) * k) / striche, yy = y(wert);
      inhalt += svg.linie(links, yy.toFixed(1), breite - rechts, yy.toFixed(1), 'style="stroke:var(--border)"');
      if (gross) inhalt += svg.text(links - 8, (yy + 4).toFixed(1), App.zahl(wert), 'font-size="15" style="fill:var(--label)" text-anchor="end"');
    }
    if (reihe.band) {
      const [b1, b2] = reihe.band;
      inhalt += `<rect x="${links}" width="${breite - links - rechts}" y="${y(b2).toFixed(1)}" height="${Math.max(2, y(b1) - y(b2)).toFixed(1)}" style="fill:color-mix(in srgb, var(--cyan) 13%, transparent)" data-einblenden/>`;
    }
    if (reihe.median !== null && reihe.median !== undefined) {
      const ym = y(reihe.median).toFixed(1);
      inhalt += svg.linie(links, ym, breite - rechts, ym, 'style="stroke:var(--cyan)" stroke-dasharray="5 4" data-einblenden');
    }
    if (gross) {
      // Bei dicht beieinander liegenden Updates ueberdeckten sich die Beschriftungen. Jede nimmt die erste freie von
      // zwei Zeilen; ist keine frei, bleibt nur die Linie mit ihrem Namen beim Darueberfahren.
      const belegt = [[], []];
      for (const patch of reihe.patches || []) {
        const j = punkte.findIndex((p) => p.datum.slice(0, 10) >= patch.datum);
        if (j < 0) continue;
        const px = x(Math.max(j - 0.5, 0));
        const farbe = patch.art === "bruch" ? "var(--rot)" : "var(--gelb)";
        inhalt += svg.marke(px.toFixed(1), oben, hoehe - unten, `style="stroke:${farbe}" stroke-dasharray="3 4" opacity=".8"`, patch.name);
        const rechtsRand = px > breite - 130;
        const schluessel = patch.art === "bruch" ? "verlauf.bruch_marke" : "verlauf.patch_marke";
        const tx = px + (rechtsRand ? -5 : 5), weite = App.t(schluessel).length * ZEICHEN_PX + 8;
        const von = rechtsRand ? tx - weite : tx, bis = rechtsRand ? tx : tx + weite;
        const zeile = belegt.findIndex((z) => z.every(([a, b]) => bis <= a || von >= b));
        if (zeile < 0) continue;
        belegt[zeile].push([von, bis]);
        inhalt += svg.text(tx.toFixed(1), oben + 12 + zeile * 17, App.th(schluessel), `font-size="15" style="fill:${farbe}" text-anchor="${rechtsRand ? "end" : "start"}" data-patch-marke`);
      }
    }
    const kills = punkte.map((p, i) => [p, i]).filter(([p]) => p.zaehlt);
    if (kills.length > 1) {
      const zug = kills.map(([p, i]) => [x(i).toFixed(1), y(p.wert).toFixed(1)]);
      inhalt += svg.pfad(zug, 'fill="none" style="stroke:var(--akzent-hell)" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round" data-linie');
    }
    punkte.forEach((p, i) => {
      const letzter = i === punkte.length - 1;
      // Farben ueber Variablen (style), damit das Diagramm im hellen Thema mitwechselt.
      const kopf = p.erfolg ? "" : ' style="fill:var(--panel);stroke:var(--rot)" stroke-width="2"';
      const farbe = p.zaehlt ? (letzter ? "var(--text)" : "var(--akzent)") : "var(--text-schwach)";
      const r = gross ? (letzter ? 5.5 : 4.2) : letzter ? 3.6 : 2.6;
      inhalt += svg.kreis(x(i).toFixed(1), y(p.wert).toFixed(1), r, `${kopf || ` style="fill:${farbe}"`} data-einblenden`, `${datum(p.datum)}: ${App.zahl(p.wert)}`);
    });
    if (gross) {
      const marken = [0, Math.floor((punkte.length - 1) / 2), punkte.length - 1].filter((v, i, a) => a.indexOf(v) === i);
      for (const i of marken) {
        const anker = i === 0 ? "start" : i === punkte.length - 1 ? "end" : "middle";
        inhalt += svg.text(x(i).toFixed(1), hoehe - 10, tag(punkte[i].datum), `font-size="14" style="fill:var(--label)" text-anchor="${anker}"`);
      }
    }
    return svg.rahmen(breite, hoehe, App.t("verlauf.diagramm_titel"), inhalt, gross ? null : hoehe);
  }

  /** Trend als Pill mit Pfeil (Richtung als Form, Farbe nur zusaetzlich, ohne Urteil ueber gut oder schlecht). */
  function trendPill(trend, anzahl, ab) {
    if (!trend) return `<span class="pill grau">${App.th("verlauf.trend_ab", { n: ab })}</span>`;
    const text = App.t(`verlauf.pill_${trend.richtung}`, { prozent: App.zahl(Math.abs(trend.prozent), 1) });
    return App.pfeilPill(trend.richtung, text, trend.richtung === "hoch" ? "gruen" : "grau");
  }

  /**
   * Breite Tabellen (`.quer`): Ist eine breiter als ihre Karte, steht darueber "nach rechts rollen", sonst wirkt eine
   * abgeschnittene Spalte wie das Tabellenende.
   */
  function querHinweise(wurzel) {
    for (const box of wurzel.querySelectorAll(".quer")) {
      const breiter = box.scrollWidth > box.clientWidth + 1;
      box.classList.toggle("rollt-hinweis", breiter);
      let hinweis = box.previousElementSibling && box.previousElementSibling.classList.contains("quer-hinweis") ? box.previousElementSibling : null;
      if (breiter && !hinweis) {
        hinweis = document.createElement("p");
        hinweis.className = "quer-hinweis";
        hinweis.textContent = App.t(box.dataset.querHinweis || "app.quer_hinweis");
        box.before(hinweis);
        box.addEventListener("scroll", () => box.classList.toggle("am-ende", box.scrollLeft + box.clientWidth >= box.scrollWidth - 2), { passive: true });
      }
      if (!breiter && hinweis) hinweis.remove();
    }
  }

  /* ---------------------------------------------------------------- Link in den Boss-Guide */

  const SLUG = /^[a-z0-9]+(-[a-z0-9]+)*$/;
  const ID = /^[a-z][a-z0-9_]*$/;
  const ABSCHNITTE = ["schritte", "mechaniken", "uebersicht"];

  /**
   * Sprungziel aus der Api (`guides.ziel`, Guide-Schema `$defs/ziel`) gepruefter Form, sonst null. Die Daten koennen
   * aus der Spiegelansicht eines anderen Mitglieds stammen: nur bekannte Felder, Werte nach Muster.
   */
  function guideZiel(z) {
    if (!z || typeof z !== "object" || typeof z.slug !== "string" || !SLUG.test(z.slug)) return null;
    const id = (w) => (typeof w === "string" && ID.test(w) ? w : null);
    return {
      slug: z.slug,
      modus: ["normal", "cm", "lcm"].includes(z.modus) ? z.modus : "normal",
      rolle: id(z.rolle) || "dps",
      abschnitt: ABSCHNITTE.includes(z.abschnitt) ? z.abschnitt : "uebersicht",
      schritt: id(z.schritt),
      mechanik: typeof z.mechanik === "string" ? z.mechanik : null,
    };
  }

  /**
   * "Im Guide ansehen" zu einem Sprungziel; ohne Guide (Ziel null) nichts. Klick: `guideVerdrahten`. `anzeige` (Text,
   * z. B. der Mechanikname) ersetzt "Im Guide ansehen", dann ist der Name selbst der Link.
   */
  function guideLink(z, anzeige = null) {
    const ziel = guideZiel(z);
    if (!ziel) return "";
    const inhalt = anzeige === null ? App.th("guide_link.text") : esc(anzeige);
    return `<button type="button" class="text-link guide-link" data-guide="${esc(JSON.stringify(ziel))}">${inhalt} <span aria-hidden="true">›</span></button>`;
  }

  /** Oeffnet die Guide-Seite an der Stelle, wenn ein Link unter `wurzel` geklickt wird (Ziel schon geprueft). */
  function guideVerdrahten(wurzel) {
    wurzel.querySelectorAll("[data-guide]").forEach((k) => k.addEventListener("click", () => App.oeffnen("guides", JSON.parse(k.dataset.guide))));
  }

  /* Stilles Nachladen: Solange ein stilles Neuzeichnen geplant ist oder laeuft, steht body[data-nachladen]. Tests
     warten darauf, sonst lesen sie einen Zwischenstand. */
  let nachladenTakt = null;
  let neuZeichnen = 0;

  function nachladenMarkieren() {
    document.body.toggleAttribute("data-nachladen", nachladenTakt !== null || neuZeichnen > 0);
  }

  /** Fuehrt das stille Neuzeichnen `zeichnen()` aus und markiert die Seite so lange (coach.js legt es um App.aktualisieren). */
  async function still(zeichnen) {
    neuZeichnen += 1;
    nachladenMarkieren();
    try {
      return await zeichnen();
    } finally {
      neuZeichnen -= 1;
      nachladenMarkieren();
    }
  }

  /** Zeichnet `seite` nach `ms` still neu, wenn sie dann noch offen ist und `weiter()` (falls angegeben) zustimmt. */
  function nachladen(seite, ms, weiter = null) {
    nachladenStoppen();
    nachladenTakt = setTimeout(async () => {
      nachladenTakt = null; // das Merkmal bleibt: App.aktualisieren zaehlt als stilles Neuzeichnen
      if (App.aktiveSeite() === seite && (!weiter || weiter())) await App.aktualisieren();
      nachladenMarkieren();
    }, ms);
    nachladenMarkieren();
  }

  /** Verwirft ein geplantes Nachladen; Seiten rufen das am Anfang von `zeichnen`. */
  function nachladenStoppen() {
    clearTimeout(nachladenTakt);
    nachladenTakt = null;
    nachladenMarkieren();
  }

  /**
   * Aufgeklapptes ueber ein Neuzeichnen retten: vor dem Leeren von `ziel` aufrufen, die Antwort nach dem Zeichnen.
   * `ansicht` nennt, was die Seite zeigt; war es vorher etwas anderes, bleibt alles, wie es gezeichnet wurde.
   */
  function klappenMerken(ziel, ansicht) {
    const name = (k) => `${k.className}|${k.querySelector("summary")?.textContent.replaceAll("?", "")}`;
    const alle = () => [...ziel.querySelectorAll("details")];
    const gleich = ziel.dataset.klappenAnsicht === ansicht;
    const offen = new Set(gleich ? alle().filter((k) => k.open).map(name) : []);
    const fokus = gleich && document.activeElement?.matches("summary") ? document.activeElement.closest("details") : null;
    const fokusName = fokus && ziel.contains(fokus) ? name(fokus) : null;
    ziel.dataset.klappenAnsicht = ansicht;
    return () => alle().forEach((k) => {
      if (offen.has(name(k))) k.open = true;
      if (name(k) === fokusName) k.querySelector("summary").focus({ preventScroll: true });
    });
  }

  return { klappenMerken, nachladen, nachladenStoppen, still, querHinweise, guideLink, guideVerdrahten, dauer, datum, uhrzeit, tag, tagOder, jeZahl, prozent, ergebnisPill, modusPill, nurCmPille, downsTode, downsTodeText, dpsEinordnung, dpsBasis, anteilHinweis, kategorieText, auswertungsKarte, hinweisKarte, fehlerText, fehlerKarte, svg, diagramm, trendPill };
})();

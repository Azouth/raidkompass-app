/* Bausteine der Raid-Anmeldung (Reiter Termine, Startkachel): Symbole, Klassen-Zeichen, Zeiten und die
   Aufstellung. Die Aufstellung entspricht dem Discord-Bild des Bots: links Heal und Boon-DPS, rechts DPS in zwei
   Spalten, darunter Warteliste und Ersatz. Namen, Titel und Hinweise stammen von anderen Spielern (Discord-Namen)
   und gehen nur escaped hinein; Zahlen nur, wenn sie wirklich Zahlen sind. */

const TerminTeile = (() => {
  const esc = (s) => App.esc(s);
  const GRUPPEN = ["heal", "boon", "dps"];
  const ROLLE_SYMBOL = { dps: "schwert", qdps: "sanduhr", adps: "sanduhr", hq: "herz", ha: "herz", tank: "schild", kite: "pfeil" };
  const GRUPPE_SYMBOL = { heal: "herz", boon: "sanduhr", dps: "schwert" };
  // Eigene Zeichnungen, Farbe ueber die Klasse aus dem Thema.
  const FORM = {
    herz: '<circle cx="11" cy="12.5" r="6.2"/><circle cx="21" cy="12.5" r="6.2"/><path d="M5.1 14.6 16 27 26.9 14.6Z"/>',
    schwert: '<g transform="rotate(45 16 16)"><rect x="13.4" y="3" width="5.2" height="17.5" rx="1.2"/>'
      + '<polygon points="13.4,3.2 16,-1 18.6,3.2"/><rect x="8.2" y="20" width="15.6" height="4" rx="1.6"/>'
      + '<rect x="14.2" y="23.6" width="3.6" height="6.8" rx="1.4"/></g>',
    sanduhr: '<rect x="7" y="3" width="18" height="3" rx="1.3"/><rect x="7" y="26" width="18" height="3" rx="1.3"/>'
      + '<path d="M9.5 6h13v2.2c0 3.8-3.6 6-5 7.8 1.4 1.8 5 4 5 7.8V26h-13v-2.2c0-3.8 3.6-6 5-7.8-1.4-1.8-5-4-5-7.8Z"/>',
    schild: '<path d="M16 2.8 27 6.8v8.4c0 6.6-4.6 11.6-11 14-6.4-2.4-11-7.4-11-14V6.8Z"/>',
    pfeil: '<path d="M5 26c2-9 8-15 17-16" fill="none" stroke="currentColor" stroke-width="4" stroke-linecap="round"/>'
      + '<polygon points="20,3.5 29,9.6 20.6,16"/>',
  };
  const FARBE = /^#[0-9a-fA-F]{6}$/;
  const zahl = (n) => Number.isInteger(n) ? n : 0;

  /** Rollen- oder Gruppen-Zeichen (Form plus Farbe; das Wort steht immer daneben). */
  function symbol(name, px = 18) {
    return `<svg class="tm-sym tm-sym-${name}" width="${px}" height="${px}" viewBox="0 0 32 32" fill="currentColor" aria-hidden="true">${FORM[name] || ""}</svg>`;
  }

  /** Klassen-Zeichen: Kuerzel in Klassenfarbe (aus app.json), Klassenname als Titel. */
  function token(klasse, klassen) {
    const k = klassen && klassen[klasse];
    const farbe = k && FARBE.test(k.farbe) ? k.farbe : "#9a96a3";
    const kurz = k ? k.kurz : "?";
    return `<span class="tm-token" style="--k:${farbe}" title="${esc(klassenName(klasse))}">${esc(kurz)}</span>`;
  }

  function klassenName(klasse) {
    const name = App.t(`charakter.klassen.${klasse}`);
    return name.startsWith("charakter.") ? String(klasse) : name;
  }

  const rolleName = (r) => App.t(`termine.rolle.${r}`);
  const gruppeName = (g) => App.t(`termine.gruppe.${g}`);

  /** Beginn (UTC) in Ortszeit dieses PCs: "Sa 19.12. · 20:00". */
  function zeit(beginn) {
    const d = new Date(beginn);
    if (Number.isNaN(d.getTime())) return "";
    const tag = App.datum(d, { weekday: "short", day: "2-digit", month: "2-digit" });
    const uhr = App.datum(d, { hour: "2-digit", minute: "2-digit" });
    return `${tag.replace(",", "")} · ${uhr}`;
  }

  /** Nur die Uhrzeit "19:02" (Ortszeit dieses PCs); kaputte Zeit: leer. */
  function uhr(iso) {
    const d = new Date(iso);
    return Number.isNaN(d.getTime()) ? "" : App.datum(d, { hour: "2-digit", minute: "2-digit" });
  }

  /** "heute", "morgen", "in 3 Tagen" (Kalendertage dieses PCs), danach leer. */
  function relativ(beginn, jetzt = new Date()) {
    const d = new Date(beginn);
    if (Number.isNaN(d.getTime())) return "";
    const tage = Math.round((new Date(d.getFullYear(), d.getMonth(), d.getDate()) - new Date(jetzt.getFullYear(), jetzt.getMonth(), jetzt.getDate())) / 86400000);
    if (tage < 0) return App.t("termine.kopf.vorbei");
    if (tage === 0) return App.t("termine.kopf.heute");
    if (tage === 1) return App.t("termine.kopf.morgen");
    return tage <= 14 ? App.t("termine.kopf.in_tagen", { n: tage }) : "";
  }

  const summe = (p) => GRUPPEN.reduce((s, g) => s + zahl(p[g]), 0);

  /** Freie Plaetze: [{gruppe, n}] der Gruppen mit Luecke. */
  function frei(t) {
    return GRUPPEN.map((g) => ({ gruppe: g, n: Math.max(0, zahl(t.bedarf[g]) - zahl(t.belegt[g])) })).filter((x) => x.n > 0);
  }

  /** "1 frei: Boon-DPS" oder "Alle Plaetze voll". */
  function freiText(t) {
    const f = frei(t);
    if (!f.length) return App.t("termine.kopf.voll");
    const n = f.reduce((s, x) => s + x.n, 0);
    return App.t("termine.kopf.frei", { n, gruppen: f.map((x) => gruppeName(x.gruppe)).join(", ") });
  }

  /** Zweite Zeile eines Platzes: Spezialisierung, Rolle (ausser DPS) und "kann ...". */
  function zeile2(z) {
    const rolle = z.gruppe === "dps" ? "" : ` · <span class="nw">${esc(rolleName(z.rolle))}</span>`;
    const kann = (z.kann || []).map((r) => ` · <span class="tm-kann nw">${App.th("termine.aufstellung.kann", { rolle: rolleName(r) })}</span>`).join("");
    return `${esc(z.spez)}${rolle}${kann}`;
  }

  /**
   * Ein belegter Platz. `opt.leitung`: Ersteller oder Verwalter (sieht den Weg, "Mehr" und "Nachruecken lassen");
   * `opt.rang`: Platz auf der Warteliste; `opt.nachruecken`: Knopf statt "Mehr"; `opt.offen`: Nummer mit offenem
   * Menue.
   */
  function slot(z, opt = {}) {
    let rechts = z.lead ? `<span class="tm-pille akzent">${App.th("termine.aufstellung.lead")}</span>` : "";
    if (opt.rang) rechts += `<span class="tm-pille">${App.th("termine.aufstellung.platz", { n: opt.rang })}</span>`;
    // "du" nur ohne "Lead": die eigene Zeile ist ohnehin hervorgehoben, und neben "Lead" wird es eng.
    if (z.ich && !z.lead) rechts += `<span class="tm-pille gruen">${App.th("termine.aufstellung.du")}</span>`;
    const nr = zahl(z.nr);
    if (opt.leitung) {
      if (z.weg) rechts += `<span class="tm-weg" title="${App.th(`termine.aufstellung.weg_titel_${z.weg}`)}">${App.th(`termine.aufstellung.weg_${z.weg}`)}</span>`;
      if (opt.nachruecken) rechts += `<button type="button" class="knopf klein" data-aktion="nachruecken" data-nr="${nr}">${App.th("termine.aufstellung.nachruecken")}</button>`;
      rechts += `<button type="button" class="tm-rund" data-aktion="mehr" data-nr="${nr}" aria-expanded="${opt.offen === nr}" aria-label="${esc(App.t("termine.aufstellung.mehr", { name: z.name }))}" title="${esc(App.t("termine.aufstellung.mehr", { name: z.name }))}">⋯</button>`;
    }
    const menue = opt.leitung && opt.offen === nr ? `<div class="tm-menue" data-nr="${nr}">
      <p class="tm-frage">${App.th("termine.aufstellung.entfernen_frage", { name: z.name })}</p>
      <label class="feld"><span class="label">${App.th("termine.aufstellung.grund")}</span><input type="text" data-feld="grund" maxlength="200"></label>
      <div class="knoepfe"><button type="button" class="knopf" data-aktion="entfernen" data-nr="${nr}">${App.th("termine.aufstellung.entfernen")}</button>
      <button type="button" class="knopf" data-aktion="mehr_zu">${App.th("termine.aufstellung.abbrechen")}</button></div></div>` : "";
    return `<div class="tm-slot${z.ich ? " ich" : ""}">${token(z.klasse, opt.klassen)}<div class="tm-text">
      <div class="tm-name">${esc(z.name)}</div><div class="tm-zeile2">${zeile2(z)}</div></div>
      <div class="tm-rechts">${rechts}</div></div>${menue}`;
  }

  function freierPlatz(g) {
    return `<div class="tm-slot frei"><span class="tm-plus" aria-hidden="true">+</span><div class="tm-text">
      <div class="tm-name">${App.th("termine.aufstellung.frei")}</div>
      <div class="tm-zeile2">${App.th("termine.aufstellung.gesucht", { gruppe: gruppeName(g) })}</div></div></div>`;
  }

  /** Eine Gruppe als Glaskarte: Kopf mit Zeichen und Zaehler, belegte und freie Plaetze. */
  function gruppe(t, g, spalten, opt) {
    const drin = t.aufstellung.dabei[g] || [];
    const bedarf = zahl(t.bedarf[g]);
    const offen = Math.max(0, bedarf - drin.length);
    const werte = { belegt: drin.length, bedarf, frei: offen };
    const pille = offen
      ? `<span class="tm-pille akzent">${App.th("termine.aufstellung.gruppe_frei", werte)}</span>`
      : `<span class="tm-pille gruen">${App.th("termine.aufstellung.gruppe_voll", werte)}</span>`;
    // Das "?" immer zeigen: die Seite zeichnet sich nach jeder Wahl neu, ohne dass kern die Begriffe zuruecksetzt.
    const name = g === "boon" ? App.begriff("boon_dps", null, false, true) : App.th(`termine.gruppe.${g}`);
    const leer = Array.from({ length: offen }, () => freierPlatz(g)).join("");
    return `<div class="tm-gruppe" data-gruppe="${g}"><div class="tm-kopf">${symbol(GRUPPE_SYMBOL[g], 16)}
      <span class="tm-titel">${name}</span>${pille}</div>
      <div class="tm-slots s${spalten}">${drin.map((z) => slot(z, opt)).join("")}${leer}</div></div>`;
  }

  /** Warteliste oder Ersatz: wer wartet, in Reihenfolge; die Leitung kann nachruecken lassen. */
  function bank(art, zeilen, opt) {
    const z = zeilen.map((x, i) => slot(x, { ...opt, nachruecken: opt.leitung, rang: art === "warteliste" ? i + 1 : 0 })).join("");
    return `<div class="tm-gruppe flach" data-gruppe="${art}"><div class="tm-kopf"><span class="tm-titel">${App.th(`termine.aufstellung.${art}`)} · ${zeilen.length}</span>
      <span class="tm-info">${App.th(`termine.aufstellung.${art}_info`)}</span></div>
      <div class="tm-slots s1">${z || `<div class="tm-leer">${App.th("termine.aufstellung.niemand")}</div>`}</div></div>`;
  }

  /** Die ganze Aufstellung eines Termins (TerminDetail). */
  function aufstellung(t, opt = {}) {
    const a = t.aufstellung;
    const namen = (liste) => liste.map((x) => x.name).join(", ");
    let weg = App.th("termine.aufstellung.abgemeldet", { n: zahl(a.abgemeldet_zahl) });
    if (opt.leitung && Array.isArray(a.abgemeldet) && a.abgemeldet.length) {
      weg = App.th("termine.aufstellung.abgemeldet_namen", { namen: namen(a.abgemeldet) });
    }
    const entfernt = opt.leitung && Array.isArray(a.entfernt) && a.entfernt.length
      ? `<div class="klein">${App.th("termine.aufstellung.entfernt_namen", { namen: namen(a.entfernt) })}</div>` : "";
    return `<div class="tm-raster${opt.leitung ? " leitung" : ""}">
      <div class="tm-links">${gruppe(t, "heal", 1, opt)}${gruppe(t, "boon", 1, opt)}</div>
      <div class="tm-rechts-spalte">${gruppe(t, "dps", 2, opt)}<div class="tm-bank">
        ${bank("warteliste", a.warteliste, opt)}${bank("ersatz", a.ersatz, opt)}</div></div></div>
      <div class="klein tm-weg-zeile">${weg}</div>${entfernt}`;
  }

  /** "Europe/Berlin" -> "Mitteleuropäische Zeit"; unbekannt oder alter Browser: die Kennung selbst. */
  function zoneName(zone) {
    if (!zone) return "";
    try {
      const teil = new Intl.DateTimeFormat(App.sprache(), { timeZone: zone, timeZoneName: "longGeneric" })
        .formatToParts(new Date()).find((x) => x.type === "timeZoneName");
      return teil ? teil.value : zone;
    } catch (_) {
      return zone;
    }
  }

  return { GRUPPEN, ROLLE_SYMBOL, symbol, token, klassenName, rolleName, gruppeName, zeit, zoneName, uhr, relativ, summe, frei, freiText, slot, aufstellung };
})();

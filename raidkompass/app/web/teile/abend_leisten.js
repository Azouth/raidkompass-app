/* Leisten des Raid-Abends: Sprungleiste, Boss-Leben je Versuch, Punkte fuer "Was hat gehapert", Breakbar-Fenster
   und Boons je Gruppe. Alle Daten sind fremd (Spiegelansicht): Text nur ueber App.esc, Zahlen nur nach istZahl,
   Positionen auf 0 bis 100 begrenzt. */

const AbendLeisten = (() => {
  const esc = (x) => App.esc(x);
  const t = (schluessel, werte) => App.t(`abend.${schluessel}`, werte);
  const th = (schluessel, werte) => App.th(`abend.${schluessel}`, werte);
  const { istZahl, istObjekt, liste, text, zahl, pos, ZEICHEN, STUFEN, BOONS } = Grafik;
  const leer = (inhalt) => `<p class="grafik-leer">${inhalt}</p>`;
  const vKurz = (v) => th("v_kurz", { n: App.zahl(zahl(v.nr)) });
  // Phasennamen ueber der Leiste nur mit so viel Abstand (Prozent der Breite), sonst stehen sie uebereinander
  // (Deimos hat neun Abschnitte). Ohne Namen bleibt der Strich mit seiner Erklaerung.
  const KOPF_ABSTAND = 12;

  /* ---------------------------------------------------------------- Sprungleiste */

  const ABSCHNITTE = ["versuche", "treffer", "raster", "tode", "gehapert", "cc", "boons"];

  /** Leiste oben mit einem Knopf je Abschnitt; sie bleibt beim Scrollen stehen (abend.css). */
  function sprung() {
    return `<nav class="ab-sprung" aria-label="${th("sprung_titel")}">${ABSCHNITTE.map((a) => `<button type="button" class="ab-sprung-ziel" data-sprung="${a}">${th(`sprung.${a}`)}</button>`).join("")}</nav>`;
  }

  /** Klick auf einen Knopf der Sprungleiste rollt zum Abschnitt `#ab-<name>`, klappt ihn auf und markiert den Knopf. */
  function sprungVerdrahten(wurzel) {
    wurzel.querySelectorAll("[data-sprung]").forEach((knopf) => knopf.addEventListener("click", () => {
      const ziel = wurzel.querySelector(`#ab-${knopf.dataset.sprung}`);
      if (!ziel) return;
      if (ziel.classList.contains("ab-zu")) ziel.querySelector(".ab-klapp")?.click();
      ziel.scrollIntoView({ block: "start" });
      wurzel.querySelectorAll("[data-sprung]").forEach((k) => k.classList.toggle("an", k === knopf));
    }));
  }

  /* ---------------------------------------------------------------- Versuche: Boss-Leben 100 -> 0 */

  const striche = (v) => liste(v.striche).filter((s) => istZahl(s.leben));

  /** Kopf ueber den Leisten: "Pull" links, "Boss tot" rechts, Phasennamen des Versuchs mit den meisten Wechseln. */
  function leistenKopf(versuche) {
    const meiste = versuche.reduce((b, v) => (striche(v).length > striche(b).length ? v : b), versuche[0]);
    let zuletzt = 0;
    const namen = striche(meiste).map((s) => ({ x: 100 - s.leben, name: text(s.name) })).sort((a, b) => a.x - b.x)
      .filter((s) => {
        if (!s.name || s.x - zuletzt < KOPF_ABSTAND || s.x > 100 - KOPF_ABSTAND) return false;
        zuletzt = s.x;
        return true;
      });
    return `<span></span><div class="ab-va-kopf" aria-hidden="true"><span class="links">${th("pull")}</span>
      ${namen.map((s) => `<span style="left:${pos(s.x)}%">${esc(s.name)}</span>`).join("")}<span class="rechts">${th("boss_tot")}</span></div><span></span>`;
  }

  /** Leiste eines Versuchs: gefuellt ist das geschaffte Boss-Leben, Striche an Phasenwechseln, Kreuz am ersten Tod. */
  function leiste(v, rest) {
    const marken = striche(v).map((s) => `<i class="ab-strich" style="left:${pos(100 - s.leben)}%" ${App.erklaerung(text(s.name), t("strich_satz", { leben: App.zahl(s.leben, 1) }))}></i>`).join("");
    const tod = istObjekt(v.erster_tod) && istZahl(v.tod_leben) ? `<b class="ab-tod" style="left:${pos(100 - v.tod_leben)}%" ${App.erklaerung(t("erster_tod"),
      t("tod_satz", { name: text(v.erster_tod.name) || "?", zeit: Darstellung.dauer(v.erster_tod.zeit_ms), leben: App.zahl(v.tod_leben, 1) }))}>${ZEICHEN.tod}</b>` : "";
    return `<div class="ab-leiste"><div class="ab-weg" style="width:${pos(100 - rest)}%"></div>${marken}${tod}</div>`;
  }

  /** Ende rechts neben der Leiste: "Kill" mit Dauer oder "57 % uebrig" mit Phase und Dauer. */
  function ende(v, rest) {
    const dauer = istZahl(v.dauer_ms) ? Darstellung.dauer(v.dauer_ms) : "–";
    if (v.erfolg === true) return `<div class="ab-ende"><span class="pill gruen">${App.begriff("kill", App.t("kampf.kill"))}</span><small>${dauer}</small></div>`;
    const phase = v.phase && text(v.phase.name) ? `${esc(text(v.phase.name))} · ` : "";
    const wert = rest === null ? "–" : `<b>${Darstellung.prozent(rest, 1)}</b> ${th("uebrig")}`;
    return `<div class="ab-ende"><span>${wert}</span><small>${App.begriff("wipe", App.t("kampf.wipe"))} · ${phase}${dauer}</small></div>`;
  }

  /**
   * Je Versuch eine Leiste Boss-Leben (V-A, "kommen wir weiter?"). Zwei Bosse (Twin Largos) haben keinen
   * gemeinsamen Lebensverlauf: dort steht der Rest je Boss als Text statt der Leiste.
   */
  function versuche(boss) {
    const reihen = liste(boss.versuche);
    if (!reihen.length) return leer(th("abend_leer"));
    const zeilen = reihen.map((v) => {
      const reste = liste(v.boss_rest_je_ziel).filter((z) => istZahl(z.rest));
      const rest = v.erfolg === true ? 0 : istZahl(v.boss_rest) ? Math.max(0, Math.min(100, v.boss_rest)) : null;
      const mitte = v.erfolg !== true && reste.length > 1
        ? `<span class="mono">${esc(reste.map((z) => `${text(z.name)} ${Darstellung.prozent(z.rest, 1)}`).join(" · "))}</span>`
        : leiste(v, rest ?? 100);
      return `<span class="ab-v">${vKurz(v)}</span>${mitte}${ende(v, rest)}`;
    }).join("");
    const legende = `<div class="ab-legende"><span><i class="lg-weg" aria-hidden="true"></i>${th("legende_weg")}</span>
      <span><i class="lg-strich" aria-hidden="true"></i>${th("legende_strich")}</span><span><b class="ab-rot" aria-hidden="true">${ZEICHEN.tod}</b>${th("erster_tod")}</span></div>`;
    return `<div class="ab-va">${leistenKopf(reihen)}${zeilen}</div>${legende}`;
  }

  /* ---------------------------------------------------------------- Was hat gehapert */

  /**
   * "Failed Green (grüner Kreis verfehlt)" -> { kurz: "Grüner Kreis verfehlt", original: "Failed Green" } wie
   * `katalog.kurzname`; ohne Klammer bleibt der Name und `original` ist leer.
   */
  function namensTeile(name) {
    const teile = /^(.*\S)\s*\(([^()]+)\)$/.exec(name);
    if (!teile) return { kurz: name, original: "" };
    return { kurz: teile[2].charAt(0).toUpperCase() + teile[2].slice(1), original: teile[1] };
  }

  /** Erster Satz (bis ". " oder "; "), mit Punkt am Ende. */
  function ersterSatz(satz) {
    const erster = text(satz).split(/(?<=[.;!?])\s+/)[0].replace(/[;,:]$/, "");
    return erster && !/[.!?]$/.test(erster) ? `${erster}.` : erster;
  }

  /**
   * Punkte fuer "Was hat gehapert": deutscher Kurzname und EIN Du-Satz (erster Satz von `ausweichen`, sonst `satz`),
   * damit nichts doppelt gesagt wird. Gilt auch fuer den Kopiertext.
   */
  function merkpunkte(boss) {
    return liste(boss.merkzettel).map((m) => ({
      ...m,
      name: namensTeile(text(m.name) || text(m.ei_name)).kurz,
      satz: ersterSatz(text(m.ausweichen) || text(m.satz)),
      ausweichen: "",
    }));
  }

  /* ---------------------------------------------------------------- Breakbar-Fenster */

  const ERGEBNISSE = ["gebrochen", "verpasst", "unbekannt"];
  const ergebnis = (f) => (ERGEBNISSE.includes(f.ergebnis) ? f.ergebnis : "unbekannt");

  /** Minutenmarken fuer die gemeinsame Zeitachse, hoechstens acht. */
  function minuten(maxMs) {
    const schritt = Math.max(1, Math.ceil(maxMs / 60000 / 8));
    const marken = [];
    for (let m = 0; m * 60000 <= maxMs; m += schritt) marken.push(m);
    return marken;
  }

  /**
   * Je Versuch eine Leiste der Breakbar-Fenster auf gemeinsamer Zeitachse: gefuellt gebrochen, hohl nicht gebrochen,
   * gestrichelt unbekannt.
   */
  function breakbar(boss) {
    const reihen = liste(boss.versuche).map((v) => ({ v, fenster: liste(v.breakbar).filter((f) => istZahl(f.start_ms) && istZahl(f.dauer_ms)) }));
    if (!reihen.some((r) => r.fenster.length)) return leer(th("cc_keine"));
    const maxMs = Math.max(1, ...reihen.map((r) => zahl(r.v.dauer_ms)), ...reihen.flatMap((r) => r.fenster.map((f) => f.start_ms + f.dauer_ms)));
    const x = (ms) => pos((100 * ms) / maxMs);
    const zeilen = reihen.map(({ v, fenster }) => {
      const balken = fenster.map((f) => `<i class="ab-bb ${ergebnis(f)}" style="left:${x(f.start_ms)}%;width:max(6px, ${x(f.dauer_ms)}%)" ${App.erklaerung(
        t("bb_titel", { zeit: Darstellung.dauer(f.start_ms) }), t("bb_satz", { dauer: App.zahl(f.dauer_ms / 1000, 1), ergebnis: t(`bb_ergebnis.${ergebnis(f)}`) }))}></i>`).join("");
      const gebrochen = fenster.filter((f) => ergebnis(f) === "gebrochen").length;
      const summe = fenster.length ? th("von", { n: App.zahl(gebrochen), gesamt: App.zahl(fenster.length) }) : "–";
      return `<span class="ab-v">${vKurz(v)}</span><div class="ab-cc-leiste">${balken}</div><span class="ab-cc-summe">${summe}</span>`;
    }).join("");
    const achse = minuten(maxMs).map((m) => `<span style="left:${x(m * 60000)}%">${m}:00</span>`).join("");
    const legende = ERGEBNISSE.map((e) => `<span><i class="ab-bb ${e}" aria-hidden="true"></i>${th(`bb_ergebnis.${e}`)}</span>`).join("");
    return `<div class="ab-cc">${zeilen}<span></span><div class="ab-cc-achse" aria-hidden="true">${achse}</div><span></span></div>
      <div class="ab-legende">${legende}</div>`;
  }

  /* ---------------------------------------------------------------- Boons je Gruppe */

  /** Note eines Boons oder null ohne Note (kein Geber); `hoechst` prueft Grafik.boonBalken. */
  function boonNote(b) {
    if (!istObjekt(b) || !STUFEN.includes(b.stufe)) return null;
    return { stufe: b.stufe, s_ab: istZahl(b.s_ab) ? b.s_ab : null, vorlaeufig: b.vorlaeufig === true, hoechst: b.hoechst };
  }

  /**
   * Boon-Abdeckung je Gruppe eines Versuchs mit Grafik.boonRaster, wie auf der Kampfseite. `v.boons` wird in die Form
   * der Gruppen des Kampfberichts gebracht; `duGruppe` steht zuerst.
   */
  function boons(v, duGruppe) {
    const daten = istObjekt(v.boons) ? v.boons : {};
    const gruppen = Object.keys(daten).filter((g) => /^[0-9]+$/.test(g) && istObjekt(daten[g])).map((g) => ({
      gruppe: Number(g),
      abdeckung: Object.fromEntries(BOONS.map((b) => [b, istObjekt(daten[g][b]) && istZahl(daten[g][b].wert) ? daten[g][b].wert : null])),
      noten: Object.fromEntries(BOONS.map((b) => [b, boonNote(daten[g][b])])),
    }));
    return gruppen.length ? Grafik.boonRaster(gruppen, { ichGruppe: duGruppe }) : leer(th("boons_leer"));
  }

  return { sprung, sprungVerdrahten, versuche, merkpunkte, namensTeile, breakbar, boons };
})();

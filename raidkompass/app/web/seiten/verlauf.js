/* Verlauf "Werde ich besser?": Antwortsatz, Kennzahl-Kacheln, drei Notenreihen auf gleicher Zeitachse und
   Mechanik-Trends. Kaempfe ohne Rolle zaehlen mit und lassen sich hier einer Rolle zuordnen. Daten: Api
   `verlauf_noten`. */

(() => {
  const { istZahl, istObjekt, liste, text } = Grafik;
  const esc = App.esc;
  const th = (s, w) => App.th(`verlauf.${s}`, w);
  const t = (s, w) => App.t(`verlauf.${s}`, w);
  // Letzte Auswahl, damit der Reiter beim Wiederoeffnen dort weitermacht; `offen` = Liste "Rolle waehlen".
  const auswahl = { boss_id: null, spez: null, massstab: null, offen: false };
  // Zahl der Kaempfe, denen eben eine Rolle gegeben wurde: einmal als Bestaetigung zeigen.
  let gespeichert = null;
  // Zuletzt geladene Daten fuer `spiegel()`.
  let geladen = null;
  const ARTEN = ["ueberleben", "mechaniken", "bestwert", "boons", "wiederbelebt"];
  const MASSSTAEBE = ["dps", "support", "heiler"];
  const ROLLEN = ["dps", "quickness", "alacrity", "heiler"];
  const FEHLGRUENDE = ["wingman_aus", "laedt", "kein_vergleich", "ohne_wert", "ohne_note", "wipe"];
  const STUFEN = ["S", "A", "B", "C"];
  // Kleinster Abstand zweier Monatsnamen auf der Achse in Pixeln ("Sept." ist bei 14 px etwa 36 px breit).
  const MONAT_ABSTAND = 48;

  const zahl = (w, einheit) => (einheit === "prozent" ? Darstellung.prozent(w) : App.zahl(w, 1));
  const art = (b) => (ARTEN.includes(b.art) ? b.art : null);
  // Wertung steht vorn und als Wort ("Besser:"), der Pfeil ist nur Zusatz.
  const wertungVorn = (w) => (["besser", "schlechter", "gleich", "ohne"].includes(w) ? `<b class="vl-wertung ${w}">${th(`wertung.${w}`)}:</b> ` : "");
  const PHRASEN = ["ueberleben", "mechaniken", "bestwert", "boons"];

  /** Liste als Text: "a", "a und b", "a, b und c". */
  function aufzaehlen(teile) {
    return teile.length < 2 ? teile.join("") : `${teile.slice(0, -1).join(", ")} ${t("antwort.und")} ${teile[teile.length - 1]}`;
  }

  /** Antwort auf "Werde ich besser?" aus den Vergleichen der letzten 30 Tage, ehrlich bei gemischtem Bild. */
  function antwort(bereiche) {
    const mit = bereiche.filter((b) => istObjekt(b.vergleich) && PHRASEN.includes(art(b)) && b.besser);
    const gut = mit.filter((b) => b.vergleich.wertung === "besser").map((b) => t(`antwort.besser.${art(b)}`));
    const schlecht = mit.filter((b) => b.vergleich.wertung === "schlechter").map((b) => t(`antwort.schlechter.${art(b)}`));
    let satz;
    if (!mit.length) satz = t("antwort.zu_wenig");
    else if (gut.length && schlecht.length) satz = t("antwort.teils", { gut: aufzaehlen(gut), schlecht: aufzaehlen(schlecht) });
    else if (gut.length) satz = t("antwort.ja", { teile: aufzaehlen(gut) });
    else if (schlecht.length) satz = t("antwort.nein", { teile: aufzaehlen(schlecht) });
    else satz = t("antwort.gleich");
    return `<p class="vl-antwort anim">${esc(satz)}</p>`;
  }

  /** Warum die Rollen-Reihe keinen Wert hat (haeufigster Grund; "nur Kills" nur, wenn es nichts anderes gibt). */
  function fehlGrund(b) {
    const fehlend = istObjekt(b && b.fehlend) ? b.fehlend : {};
    const gruende = FEHLGRUENDE.filter((g) => istZahl(fehlend[g]) && fehlend[g] > 0)
      .sort((x, y) => (x === "wipe") - (y === "wipe") || fehlend[y] - fehlend[x]);
    return gruende.length ? th(`fehlgrund.${gruende[0]}`) : th("kachel.kein_wert");
  }

  /** Grenzen [S, A, B, C] der Reihe, oder null, wenn sie fehlen oder kaputt sind (Spiegel). */
  const grenzenVon = (b) => (Array.isArray(b.stufen) && b.stufen.length === STUFEN.length && b.stufen.every(istZahl) ? b.stufen : null);

  /** Stufe eines Werts nach den Grenzen der Reihe (S bis D). */
  function stufeVon(b, wert) {
    const grenzen = grenzenVon(b);
    if (!grenzen || !istZahl(wert)) return null;
    const i = grenzen.findIndex((g) => (b.besser === "niedrig" ? wert <= g : wert >= g));
    return i < 0 ? "D" : STUFEN[i];
  }

  // ------------------------------------------------------------------ Auswahl und Zaehlung

  function auswahlKarte(d) {
    const z = istObjekt(d.zaehlung) ? d.zaehlung : {};
    const a = istObjekt(d.auswahl) ? d.auswahl : {};
    const bosse = liste(d.bosse).filter(istObjekt);
    const kategorien = [...new Set(bosse.map((b) => text(b.kategorie)))];
    const optionen = `<option value="">${th("alle_bosse")}</option>${kategorien.map((k) => `<optgroup label="${esc(App.t(`kaempfe.kategorie.${k}`))}">${bosse.filter((b) => text(b.kategorie) === k).map((b) =>
      `<option value="${esc(b.boss_id)}" ${b.boss_id === a.boss_id ? "selected" : ""}>${esc(text(b.name))}</option>`).join("")}</optgroup>`).join("")}`;
    const chip = (an, daten, inhalt, n) => `<div class="chip ${an ? "an" : ""}" tabindex="0" role="button" ${daten}>${inhalt}${istZahl(n) ? ` <span class="grau">${App.zahl(n)}</span>` : ""}</div>`;
    const spezen = liste(d.spezen).filter(istObjekt);
    const klasse = `${chip(!a.spez, 'data-spez=""', th("alle"))}${spezen.map((s) => chip(s.spez === a.spez, `data-spez="${esc(text(s.spez))}"`, esc(text(s.spez)), s.kaempfe)).join("")}`;
    const rollen = liste(d.rollen).filter((r) => istObjekt(r) && MASSSTAEBE.includes(r.massstab))
      .map((r) => chip(r.massstab === a.massstab, `data-massstab="${esc(r.massstab)}"`, App.th(`rolle_massstab.${r.massstab}`), r.kaempfe)).join("");
    const ohne = istZahl(z.ohne_rolle) && z.ohne_rolle > 0
      ? `, <b>${th("ohne_rolle", { n: App.zahl(z.ohne_rolle) })}</b> <button type="button" class="knopf klein" data-aktion="rolle" aria-expanded="${esc(auswahl.offen)}">${th("rolle_waehlen")}</button>${Grafik.frage(t("rolle_waehlen"), t("rolle_waehlen_satz"))}`
      : "";
    const rest = [
      istZahl(z.andere_rolle) && z.andere_rolle > 0 ? th("andere_rolle", { n: App.zahl(z.andere_rolle) }) : "",
      istZahl(d.uebungen) && d.uebungen > 0 && a.boss_id === null ? th("golem", { n: App.zahl(d.uebungen) }) : "",
      istZahl(z.ohne_bericht) && z.ohne_bericht > 0 ? th("ohne_bericht", { n: App.zahl(z.ohne_bericht) }) : "",
    ].filter(Boolean).join(", ");
    // Geschuetztes Leerzeichen vor dem Punkt: bricht die Zeile um, bleibt der Punkt hinten statt vorn (960 px).
    return `<section class="karte anim vl-auswahl"><div class="steuerleiste">
        <div class="feld"><div class="label">${th("boss")}</div><select id="vl-boss">${optionen}</select></div>
        <div class="feld"><div class="label">${th("klasse")}</div><div class="chips">${klasse}</div></div>
        ${rollen ? `<div class="feld"><div class="label">${th("rolle")}</div><div class="chips">${rollen}</div></div>` : ""}</div>
      <div class="vl-zahl">${th(Darstellung.jeZahl("kaempfe", z.kaempfe), { n: App.zahl(z.kaempfe) })}${ohne}${rest ? `<span class="leise">&nbsp;· ${rest}</span>` : ""}</div>
      ${gespeichert === null ? "" : `<div class="vl-gespeichert" role="status">${th(Darstellung.jeZahl("gespeichert", gespeichert), { n: App.zahl(gespeichert) })}</div>`}
      ${auswahl.offen ? rollenListe(d) : ""}</section>`;
  }

  /** Je Spezialisierung ohne Rolle: Vorschlag (nur markiert, nicht gewaehlt) und vier Rollenknoepfe. */
  function rollenListe(d) {
    const zeilen = liste(d.ohne_rolle).filter(istObjekt).map((o) => {
      const v = istObjekt(o.vorschlag) && MASSSTAEBE.includes(o.vorschlag.massstab) ? o.vorschlag : null;
      const vorschlagRolle = v && { dps: "dps", heiler: "heiler" }[v.massstab];
      const satz = v
        ? th("vorschlag", { rolle: vorschlagRolle ? t(`rollen.${vorschlagRolle}`) : App.t(`rolle_massstab.${v.massstab}`), n: App.zahl(v.anzahl), von: App.zahl(v.von) })
        : th("kein_vorschlag");
      const knoepfe = ROLLEN.map((r) => `<button type="button" class="knopf klein${r === vorschlagRolle ? " vorschlag" : ""}" data-rolle="${r}" data-spez="${esc(text(o.spez))}">${th(`rollen.${r}`)}</button>`).join("");
      return `<div class="vl-ohne"><span><b>${esc(text(o.spez))}</b> · ${th("ohne_rolle_zeile", { n: App.zahl(o.anzahl) })}</span>
        <span class="leise">${satz}</span><span class="vl-knoepfe">${knoepfe}</span></div>`;
    });
    // th() escapt auch eingesetzte Werte: die Fachbegriffe mit "?" stehen deshalb ausserhalb des Textes.
    const einleitung = `${th("rolle_frage")} ${th("rolle_boons")} ${App.begriff("quickness")} ${th("antwort.und")} ${App.begriff("alacrity")}.`;
    return zeilen.length ? `<div class="vl-ohne-liste"><div class="leise">${einleitung}</div>${zeilen.join("")}</div>` : "";
  }

  // ------------------------------------------------------------------ Kacheln und Satz

  function kacheln(d) {
    const k = istObjekt(d.kacheln) ? d.kacheln : {};
    const kArt = ARTEN.includes(k.art) ? k.art : null;
    // Ohne Wertung (Heiler: Wiederbelebungen) ist der hoechste Wert nicht "dein Bestes".
    const ohneWertung = kArt === "wiederbelebt";
    const rolle = liste(d.bereiche).find((b) => istObjekt(b) && b.bereich === "rolle");
    const boss = istObjekt(k.bestwert) && liste(d.bosse).find((b) => istObjekt(b) && b.boss_id === k.bestwert.boss_id);
    const bestText = istObjekt(k.bestwert)
      ? `${kArt ? th(`bereich.${kArt}`) : ""} · ${boss && d.auswahl && d.auswahl.boss_id === null ? `${esc(text(boss.name))}, ` : ""}${Darstellung.tag(text(k.bestwert.datum))}`
      : fehlGrund(rolle);
    const a = istObjekt(d.auswahl) ? d.auswahl : {};
    const inRolle = MASSSTAEBE.includes(a.massstab)
      ? `${th("kachel.in_rolle", { rolle: App.t(`rolle_massstab.${a.massstab}`) })}${typeof a.spez === "string" ? ` · ${esc(a.spez)}` : ""}`
      : "";
    let letzteName = th("kachel.letzte", { n: 5 });
    let letzte = `<div class="wert">–</div><div class="text">${fehlGrund(rolle)}</div>`;
    if (istObjekt(k.letzte) && istZahl(k.letzte.n_jetzt)) {
      const l = k.letzte;
      const soll = istZahl(l.soll) ? l.soll : 5;
      letzteName = th("kachel.letzte", { n: Math.min(l.n_jetzt, soll) });
      const klein = l.n_jetzt < soll
        ? `<span class="vl-klein">${l.n_jetzt === 1 ? th("kachel.erst_eins") : th("kachel.erst", { n: App.zahl(l.n_jetzt) })}</span>` : "";
      const vorher = istZahl(l.n_vorher) && l.n_vorher > 0
        ? `${wertungVorn(ohneWertung ? "ohne" : l.wertung)}${App.pfeil(l.richtung)} ${th("kachel.vorher", { wert: zahl(l.vorher, k.einheit) })}`
        : th("kachel.vergleich_ab", { n: App.zahl(2 * soll) });
      letzte = `<div class="wert">${zahl(l.jetzt, k.einheit)}</div><div class="text">${vorher}</div>${klein}`;
    }
    const kachel = (label, inhalt) => `<div class="vl-kachel anim"><div class="label">${label}</div>${inhalt}</div>`;
    const frage = kArt ? Grafik.frage(t(`bereich.${kArt}`), t(`bereich.${kArt}_satz`)) : "";
    return `<div class="vl-kacheln">
      ${kachel(th("kachel.versuche"), `<div class="wert">${App.zahl(k.versuche)}</div><div class="text">${inRolle}</div>`)}
      ${kachel(th("kachel.kills"), `<div class="wert">${App.zahl(k.kills)}</div><div class="text">${inRolle}</div>`)}
      ${kachel(`${ohneWertung ? th("kachel.hoechster") : th("kachel.bestes")}${frage}`, `<div class="wert akzent">${istObjekt(k.bestwert) ? zahl(k.bestwert.wert, k.einheit) : "–"}</div><div class="text">${bestText}</div>`)}
      ${kachel(`${letzteName}${Grafik.frage(App.t("verlauf.kachel.letzte", { n: 5 }), t("kachel.letzte_satz"))}`, letzte)}
    </div>`;
  }

  /** Ein Teil des Satzes "Seit letztem Monat": Wertung als Wort, Pfeil, Name, Aenderung. */
  function satzTeil(b) {
    const name = t(`bereich.${art(b)}`);
    const v = b.vergleich;
    // Ohne einen einzigen Wert ist nicht die Zahl der Kaempfe der Grund, sondern z. B. "Wingman aus".
    if (!istObjekt(v) && !liste(b.punkte).length) return `<span class="vl-teil vl-fehlt-wert">${esc(name)}: ${fehlGrund(b)}</span>`;
    if (!istObjekt(v)) return `<span class="vl-teil vl-fehlt-wert">${th("satz.zu_wenig", { name })}</span>`;
    let inhalt;
    if (v.richtung === "gleich") inhalt = esc(name);
    else if (b.einheit === "prozent" || !istZahl(v.prozent)) inhalt = `${esc(name)} ${zahl(v.vorher, b.einheit)} → ${zahl(v.jetzt, b.einheit)}`;
    else inhalt = `${esc(name)} ${v.prozent > 0 ? "+" : "−"}${Darstellung.prozent(Math.abs(v.prozent))}`;
    const wertung = !b.besser ? "ohne" : v.richtung === "gleich" ? "gleich" : v.wertung;
    return `<span class="vl-teil">${wertungVorn(wertung)}${App.pfeil(v.richtung)}${inhalt}</span>`;
  }

  function satz(d, bereiche) {
    if (!bereiche.length) return "";
    const ohneVergleich = bereiche.every((b) => !istObjekt(b.vergleich));
    return `<section class="karte anim vl-satz"><span class="vl-satz-start">${th("satz.start")}${Grafik.frage(t("satz.start"), t("satz.start_satz", { n: App.zahl(d.mindest) }))}:</span>
      ${ohneVergleich ? `<span class="vl-teil vl-fehlt-wert">${th("satz.alle_zu_wenig")}</span>` : bereiche.map(satzTeil).join("")}</section>`;
  }

  // ------------------------------------------------------------------ Reihen

  /** Wertebereich einer Reihe; Punkte-Reihen umgedreht, damit oben immer besser ist. */
  function skala(b, werte) {
    const sortiert = [...werte].sort((x, y) => x - y);
    const hoechst = sortiert.length ? sortiert[sortiert.length - 1] : 0;
    const q = (anteil) => (sortiert.length ? sortiert[Math.min(sortiert.length - 1, Math.floor(anteil * sortiert.length))] : 0);
    // Ausreisser bei Punkten (ein Kampf mit 20 Punkten) stauchten sonst alle anderen an den oberen Rand.
    if (b.besser === "niedrig") return { unten: Math.max(6, q(0.95)), oben: 0 };
    if (b.einheit === "prozent") return { unten: Math.min(art(b) === "boons" ? 60 : 40, q(0.05)), oben: Math.max(100, hoechst) };
    return { unten: 0, oben: Math.max(3, hoechst) };
  }

  /** Monatsmittel: Zeitpunkt = Mitte der Kaempfe dieses Monats (bei wenigen Kaempfen sonst neben den Punkten). */
  function monatsPunkte(b, punkte) {
    return liste(b.monate).filter((m) => istObjekt(m) && typeof m.monat === "string" && istZahl(m.mittel)).map((m) => {
      const zeiten = punkte.filter((p) => p.datum.startsWith(m.monat)).map((p) => p.zeit);
      const zeit = zeiten.length ? zeiten.reduce((s, z) => s + z, 0) / zeiten.length : Date.parse(`${m.monat}-15T12:00:00Z`);
      return { monat: m.monat, zeit, wert: m.mittel };
    }).filter((m) => Number.isFinite(m.zeit));
  }

  const monatsZahl = (monat) => {
    const [j, m] = monat.split("-").map(Number);
    return j * 12 + m;
  };

  /** Eine Reihe als SVG: Notenbaender, Punkte je Kampf, Monatsmittel, Monatsachse unter der letzten Reihe. */
  function reiheSvg(b, punkte, spanne, breite, mitAchse) {
    const h = 132, links = 48, rechts = 30, oben = 8, unten = mitAchse ? 26 : 8;
    const innen = h - oben - unten;
    const s = skala(b, punkte.map((p) => p.wert));
    const x = (zeit) => links + ((zeit - spanne.von) / (spanne.bis - spanne.von)) * (breite - links - rechts);
    const y = (w) => oben + Math.max(0, Math.min(1, (w - s.oben) / (s.unten - s.oben))) * innen;
    const f = (n) => n.toFixed(1);
    let teile = "";
    const grenzen = grenzenVon(b);
    if (grenzen) {
      // Buchstaben rechts nur mit Mindestabstand: schmale Baender (S, A bei Punkten) gaeben sonst "SA" uebereinander.
      let letzteY = -Infinity;
      ["S", "A", "B", "C", "D"].forEach((st, i) => {
        const y1 = y(i === 0 ? s.oben : grenzen[i - 1]), y2 = y(i < 4 ? grenzen[i] : s.unten);
        const hoehe = Math.abs(y2 - y1);
        teile += hoehe < 1
          ? `<line x1="${links}" x2="${breite - rechts}" y1="${f(y1)}" y2="${f(y1)}" class="vl-band-linie"/>`
          : `<rect x="${links}" y="${f(Math.min(y1, y2))}" width="${breite - links - rechts}" height="${f(hoehe)}" class="vl-band b${i % 2}"/>`;
        const yText = (y1 + y2) / 2 + 5;
        if (yText - letzteY >= 15) {
          teile += `<text x="${breite - rechts + 8}" y="${f(yText)}" class="vl-band-text">${st}</text>`;
          letzteY = yText;
        }
      });
    }
    if (art(b) === "bestwert") {
      teile += `<line x1="${links}" x2="${breite - rechts}" y1="${f(y(100))}" y2="${f(y(100))}" class="vl-linie-100"/><text x="${breite - rechts + 4}" y="${f(y(100) + 5)}" class="vl-band-text">100</text>`;
    }
    teile += `<text x="${links - 8}" y="${oben + 12}" class="vl-achse" text-anchor="end">${zahl(s.oben, b.einheit)}</text>`;
    teile += `<text x="${links - 8}" y="${oben + innen}" class="vl-achse" text-anchor="end">${zahl(s.unten, b.einheit)}</text>`;
    teile += punkte.map((p) => `<circle cx="${f(x(p.zeit))}" cy="${f(y(p.wert))}" r="3.2" class="vl-punkt"/>`).join("");
    const monate = monatsPunkte(b, punkte).map((m) => ({ ...m, zeit: Math.max(spanne.von, Math.min(spanne.bis, m.zeit)) }));
    // Monate ohne Kampf unterbrechen die Linie, sonst sieht eine Pause wie eine Entwicklung aus.
    monate.forEach((m, i) => {
      if (i > 0 && monatsZahl(m.monat) - monatsZahl(monate[i - 1].monat) === 1) {
        const v = monate[i - 1];
        teile += `<line class="vl-mittel" x1="${f(x(v.zeit))}" y1="${f(y(v.wert))}" x2="${f(x(m.zeit))}" y2="${f(y(m.wert))}"/>`;
      }
    });
    teile += monate.map((m) => `<circle cx="${f(x(m.zeit))}" cy="${f(y(m.wert))}" r="4" class="vl-mittel-punkt"/>`).join("");
    if (mitAchse) {
      // Nur ganze Monate bekommen einen Namen, und nur mit Mindestabstand, sonst stehen "Feb" und "Maer" ineinander.
      // Der Strich bleibt fuer jeden Monat.
      const start = new Date(spanne.von);
      let letzteX = -Infinity;
      for (let dt = new Date(Date.UTC(start.getUTCFullYear(), start.getUTCMonth() + 1, 1)); dt.getTime() <= spanne.bis; dt.setUTCMonth(dt.getUTCMonth() + 1)) {
        const xm = x(dt.getTime());
        teile += `<line x1="${f(xm)}" x2="${f(xm)}" y1="${oben}" y2="${oben + innen}" class="vl-monat"/>`;
        if (xm - letzteX < MONAT_ABSTAND || xm + MONAT_ABSTAND > breite) continue;
        const name = esc(App.datum(dt, { month: "short", timeZone: "UTC" }));
        teile += `<text x="${f(xm + 4)}" y="${h - 6}" class="vl-achse">${name}</text>`;
        letzteX = xm;
      }
    }
    return `<svg class="vl-reihe-svg" width="${breite}" height="${h}" viewBox="0 0 ${breite} ${h}" role="img" aria-label="${esc(t(`bereich.${art(b)}`))}">${teile}</svg>`;
  }

  /** Punkte einer Reihe mit Zeit; kaputte Eintraege (Spiegel) fallen weg. */
  function punkteVon(b) {
    return liste(b.punkte).filter((p) => istObjekt(p) && istZahl(p.wert) && typeof p.datum === "string")
      .map((p) => ({ datum: p.datum, wert: p.wert, zeit: Date.parse(p.datum) }))
      .filter((p) => Number.isFinite(p.zeit));
  }

  function reihenKopf(b) {
    const a = art(b);
    const v = istObjekt(b.vergleich) ? b.vergleich : null;
    const monate = liste(b.monate).filter((m) => istObjekt(m) && typeof m.monat === "string" && istZahl(m.mittel));
    const letzter = monate[monate.length - 1];
    // Gleicher Wert wie im Satz "Seit letztem Monat" (letzte 30 Tage), sonst das letzte Monatsmittel.
    const wert = v && istZahl(v.jetzt) ? v.jetzt : letzter ? letzter.mittel : null;
    const stufe = stufeVon(b, wert);
    const monat = letzter && App.datum(`${letzter.monat}-15T12:00:00Z`, { month: "short", year: "numeric", timeZone: "UTC" });
    const zeit = v ? th(Darstellung.jeZahl("letzte_30", v.n_jetzt), { n: App.zahl(v.n_jetzt) }) : letzter ? th("mittel_monat", { monat }) : "";
    const fehlend = Object.values(istObjekt(b.fehlend) ? b.fehlend : {}).filter(istZahl).reduce((s, n) => s + n, 0);
    const n = liste(b.punkte).length;
    const nurKills = istObjekt(b.fehlend) && b.fehlend.wipe;
    const gesamt = fehlend
      ? th(nurKills ? "nur_kills" : "gesamt_von", { n: App.zahl(n), von: App.zahl(n + fehlend) })
      : th(Darstellung.jeZahl("gesamt", n), { n: App.zahl(n) });
    return `<div class="vl-reihe-kopf"><div class="vl-reihe-name">${th(`bereich.${a}`)}${Grafik.frage(t(`bereich.${a}`), t(`bereich.${a}_satz`))}</div>
      <div class="vl-reihe-jetzt">${stufe ? Grafik.abzeichen({ stufe }, { kurz: true }) : ""}<span class="mono">${wert === null ? "–" : zahl(wert, b.einheit)}</span></div>
      ${zeit ? `<div class="leise">${zeit}</div>` : ""}<div class="leise">${gesamt}</div></div>`;
  }

  function reihenKarte(d, bereiche, heilerOhneWert) {
    const mitPunkten = bereiche.filter((b) => punkteVon(b).length);
    const fehlt = heilerOhneWert ? `<div class="leise vl-fehlt">${th("heiler_fehlt")}</div>` : "";
    if (!mitPunkten.length) {
      // Sind die Kaempfe noch nicht ausgewertet, ist "keine Kaempfe" falsch: sie kommen gleich.
      const z = d.zaehlung;
      const offen = istZahl(z.ohne_bericht) && z.ohne_bericht > 0 && z.ohne_bericht === z.gezaehlt;
      return `<section class="karte anim"><div class="leise">${th(offen ? "noch_offen" : "keine_kaempfe")}</div>${fehlt}</section>`;
    }
    return `<section class="karte anim vl-reihen">
      <div class="karte-titel"><span>${th("reihen_titel")}${Grafik.frage(t("reihen_titel"), t("reihen_satz"))}</span>
        <span class="legende"><span><i class="vl-leg-punkt"></i>${th("legende_kampf")}</span><span><i class="vl-leg-linie"></i>${th("legende_mittel")}${Grafik.frage(t("legende_mittel"), t("legende_mittel_satz"))}</span></span></div>
      ${mitPunkten.map((b, i) => `<div class="vl-reihe">${reihenKopf(b)}<div class="vl-platz" data-i="${bereiche.indexOf(b)}" data-achse="${i === mitPunkten.length - 1}"></div></div>`).join("")}${fehlt}
    </section>`;
  }

  // ------------------------------------------------------------------ Mechaniken

  function mechanikKarte(d) {
    const m = istObjekt(d.mechaniken) ? d.mechaniken : {};
    const bosse = liste(d.bosse).filter(istObjekt);
    const alleBosse = !(istObjekt(d.auswahl) && istZahl(d.auswahl.boss_id));
    // Je Kampf verglichen: 3x in 9 Kaempfen ist seltener als 2x in 3 Kaempfen. Drei Gruppen statt "bleibt".
    const gruppe = (e) => {
      if (e.neu === true) return "mehr";
      const vorher = e.vorher / e.n_vorher, jetzt = e.jetzt / e.n_jetzt;
      return jetzt < vorher ? "seltener" : jetzt > vorher ? "mehr" : "gleich";
    };
    const zeile = (e) => {
      const boss = alleBosse ? bosse.find((b) => b.boss_id === e.boss_id) : null;
      const name = Darstellung.guideLink(e.guide, text(e.kurz)) || `<span title="${esc(text(e.original))}">${esc(text(e.kurz))}</span>`;
      const werte = { vorher: App.zahl(e.vorher), n_vorher: App.zahl(e.n_vorher), jetzt: App.zahl(e.jetzt), n_jetzt: App.zahl(e.n_jetzt) };
      return `<div class="vl-mech">${name}${e.neu === true ? `<span class="vl-mech-wort">${th("mech.neu")}</span>` : ""}
        <span class="leise">${th("mech.zeile", werte)}${boss ? ` · ${esc(text(boss.name))}` : ""}</span></div>`;
    };
    const eintraege = [...liste(m.weniger), ...liste(m.bleibt)].filter((e) => istObjekt(e)
      && [e.vorher, e.n_vorher, e.jetzt, e.n_jetzt].every(istZahl) && e.n_vorher > 0 && e.n_jetzt > 0);
    const gruppen = ["seltener", "gleich", "mehr"].map((g) => [g, eintraege.filter((e) => gruppe(e) === g)]).filter(([, l]) => l.length);
    let inhalt;
    if (!(istZahl(m.bosse) && m.bosse > 0)) inhalt = `<div class="leise">${th("mech.zu_wenig", { n: App.zahl(d.mindest) })}</div>`;
    else if (!gruppen.length) inhalt = `<div class="leise">${th("mech.leer")}</div>`;
    else inhalt = `<div class="vl-mech-spalten">${gruppen.map(([g, l]) => `<div><div class="vl-mech-titel">${th(`mech.gruppe.${g}`)}</div>${l.map(zeile).join("")}</div>`).join("")}</div>`;
    return `<section class="karte anim"><div class="karte-titel"><span>${th("mech.titel")}${Grafik.frage(t("mech.titel"), t("mech.satz"))}</span></div>${inhalt}</section>`;
  }

  // ------------------------------------------------------------------ Seite

  /** Zeitachse aller Reihen (gleich fuer alle drei). */
  function zeitspanne(bereiche) {
    const zeiten = bereiche.flatMap((b) => punkteVon(b).map((p) => p.zeit));
    if (!zeiten.length) return null;
    const von = Math.min(...zeiten), bis = Math.max(...zeiten);
    return { von, bis: Math.max(bis, von + 86400000) };
  }

  App.seite({
    id: "verlauf",
    titelSchluessel: "nav.verlauf",
    icon: "verlauf",
    aktualisieren: true,
    async laden(seite, parameter) {
      const p = parameter || {};
      const wunsch = {
        boss_id: "boss_id" in p ? p.boss_id : auswahl.boss_id,
        spez: "spez" in p ? p.spez : auswahl.spez,
        massstab: "massstab" in p ? p.massstab : auswahl.massstab,
      };
      const d = await App.api("verlauf_noten", wunsch.boss_id ?? null, wunsch.spez ?? null, wunsch.massstab ?? null);
      geladen = d;
      if (istObjekt(d) && istObjekt(d.auswahl)) Object.assign(auswahl, { boss_id: d.auswahl.boss_id, spez: d.auswahl.spez, massstab: d.auswahl.massstab });
      return d;
    },
    spiegel() {
      if (!istObjekt(geladen) || !Array.isArray(geladen.bereiche)) return geladen;
      // Der Server laesst je Liste hoechstens 300 und insgesamt 6000 Eintraege durch; im Spiegel stehen je Reihe nur
      // die neuesten `spiegel_punkte` Kaempfe und je Punkt nur Datum und Wert.
      const bereiche = geladen.bereiche.map((b) => (istObjekt(b)
        ? { ...b, punkte: liste(b.punkte).slice(-geladen.spiegel_punkte).map((p) => (istObjekt(p) ? { datum: p.datum, wert: p.wert } : p)) }
        : b));
      return { ...geladen, bereiche };
    },
    zeichnen(el, seite, d) {
      const kopf = App.titelzeile(App.t("nav.verlauf"), t("unter"));
      if (!istObjekt(d) || d.fehler) {
        el.innerHTML = kopf + Darstellung.fehlerKarte(istObjekt(d) ? d.fehler : "unbekannt");
        return;
      }
      if (!istObjekt(d.zaehlung) || !istZahl(d.zaehlung.kaempfe) || d.zaehlung.kaempfe === 0) {
        el.innerHTML = `${kopf}<section class="karte anim klein">${th("leer")}</section>`;
        return;
      }
      const bereiche = liste(d.bereiche).filter((b) => istObjekt(b) && art(b));
      const heilerOhneWert = istObjekt(d.auswahl) && d.auswahl.massstab === "heiler" && !bereiche.some((b) => b.bereich === "rolle");
      const nachladen = d.nachladen === true ? `<div class="leise vl-nachladen">${th("nachladen")}</div>` : "";
      const karte = auswahlKarte(d);
      gespeichert = null;
      el.innerHTML = `${kopf}${antwort(bereiche)}<div class="gitter vl-seite">${karte}${kacheln(d)}${satz(d, bereiche)}${reihenKarte(d, bereiche, heilerOhneWert)}${nachladen}${mechanikKarte(d)}</div>`;

      // In der echten Breite zeichnen, auch nach jeder Groessenaenderung (sonst schrumpft die Schrift mit).
      const spanne = zeitspanne(bereiche);
      const plaetze = [...el.querySelectorAll(".vl-platz")];
      let gezeichnet = 0;
      const zeichnen = () => {
        if (!plaetze.length || !spanne) return;
        const breite = Math.max(300, Math.round(plaetze[0].clientWidth));
        if (breite === gezeichnet) return;
        gezeichnet = breite;
        plaetze.forEach((platz) => {
          const b = bereiche[Number(platz.dataset.i)];
          platz.innerHTML = reiheSvg(b, punkteVon(b), spanne, breite, platz.dataset.achse === "true");
        });
      };
      zeichnen();
      // Im naechsten Bild neu zeichnen: direkt im Beobachter meldet der Browser sonst "ResizeObserver loop".
      if (plaetze.length) new ResizeObserver(() => requestAnimationFrame(zeichnen)).observe(plaetze[0]);

      const neu = (teil) => App.oeffnen("verlauf", { boss_id: auswahl.boss_id, spez: auswahl.spez, massstab: auswahl.massstab, ...teil }, true);
      el.querySelector("#vl-boss").addEventListener("change", (e) => neu({ boss_id: e.target.value === "" ? null : Number(e.target.value), spez: null, massstab: null }));
      el.querySelectorAll(".chip[data-spez]").forEach((c) => c.addEventListener("click", () => neu({ spez: c.dataset.spez || null, massstab: null })));
      el.querySelectorAll(".chip[data-massstab]").forEach((c) => c.addEventListener("click", () => neu({ massstab: c.dataset.massstab })));
      el.querySelectorAll(".chip").forEach((c) => c.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); c.click(); } }));
      const rolleKnopf = el.querySelector('[data-aktion="rolle"]');
      if (rolleKnopf) rolleKnopf.addEventListener("click", () => { auswahl.offen = !auswahl.offen; neu({}); });
      el.querySelectorAll("button[data-rolle]").forEach((k) => k.addEventListener("click", async () => {
        const antwort = await App.api("verlauf_rolle_setzen", auswahl.boss_id, k.dataset.spez, k.dataset.rolle);
        if (antwort && antwort.ok) {
          gespeichert = antwort.anzahl;
          neu({});
        }
      }));
      Darstellung.guideVerdrahten(el);
    },
  });
})();

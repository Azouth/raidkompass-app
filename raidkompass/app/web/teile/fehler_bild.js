/* Fehler-Grafiken fuer Kampfseite und Raid-Abend: `treffer`, `spieler`, `zeitleiste` und `raster`. Im Spiegel
   fehlen Mitspielerwerte (`werte_bekannt: false`): sie stehen nie als 0 da. Daten gehen durch App.esc; Zahlen
   stehen immer neben Form oder Farbe. */

const FehlerBild = (() => {
  const { istZahl, istObjekt, liste, text, ZEICHEN } = Grafik;
  const esc = (x) => App.esc(x);
  const t = (schluessel, werte) => App.t(`fehler_bild.${schluessel}`, werte);
  const th = (schluessel, werte) => App.th(`fehler_bild.${schluessel}`, werte);
  const zeit = (ms) => Darstellung.dauer(Math.max(0, ms));
  const sekunden = (ms) => `${App.zahl(ms / 1000, 0)} s`;
  const anteil = (wert, max) => Grafik.pos(max > 0 ? (100 * wert) / max : 0);
  const anzahl = (schluessel, n) => t(`${schluessel}_${n === 1 ? "1" : "n"}`, { n: App.zahl(n) });
  const duName = (s) => (s.ich ? App.t("grafik.zeit.du", { name: s.name }) : s.name);
  const leer = (inhalt) => `<p class="grafik-leer">${inhalt}</p>`;

  // Mechaniken in "Was trifft uns am meisten?" und Namens-Chips je Mechanik, bevor "+n weitere" kommt.
  const MECHANIKEN = 5;
  const CHIPS = 5;
  // Zeilen der Ereignisliste unter der Zeitleiste, bevor "+n weitere" kommt (wie bisher "Wer zuerst").
  const ZEILEN = 6;
  // Platz einer Zeitmarke als Anteil der Kampfdauer, passend zur schmalsten Bahn. Was sich ueberlappt, rutscht in die
  // naechste Reihe, hoechstens REIHEN.
  const BREITE = { zeit: 0.075, grau: 0.05 };
  const REIHEN = 6;
  // Phasen schmaler als dieser Anteil bekommen keinen Namen im Band, nur den Titel.
  const PHASE_NAME_AB = 0.05;
  const BREAKBAR = { gebrochen: "◆", verpasst: "◇", unbekannt: ZEICHEN.unsicher };

  /* ---------------------------------------------------------------- Adapter */

  /** Down, Tod oder Breakbar fuer die Zeitleiste; Breakbar ohne Spieler. */
  function ereignisAusEpisode(e, schluessel) {
    const grau = e.folgetod === true || e.aufgabe === true || e.zaehlt === false;
    return {
      art: e.art, ms: e.zeit_ms, spieler: schluessel, ausgang: text(e.ausgang) || null,
      ende_ms: istZahl(e.ende_ms) ? e.ende_ms : null, zaehlt: !grau,
      folgetod: e.folgetod === true, aufgabe: e.aufgabe === true, ursache: istObjekt(e.ursache) ? e.ursache : null,
    };
  }

  function breakbarEreignis(start, dauer, ergebnis) {
    return { art: "breakbar", ms: start, dauer_ms: Math.max(0, dauer), ergebnis: Object.hasOwn(BREAKBAR, text(ergebnis)) ? ergebnis : "unbekannt" };
  }

  /** Zeitleiste aus Dauer, Phasen, Episoden und Breakbar-Fenstern; null ohne Dauer. */
  function zeitVon({ dauer, phasen, episoden, breakbar, schluesselVon, wipeAb, ohnePhasen }) {
    if (!istZahl(dauer) || dauer <= 0) return null;
    const abschnitte = liste(phasen).filter((p) => istZahl(p.start_ms) && istZahl(p.ende_ms))
      .map((p) => ({ name: text(p.name), start_ms: Math.max(0, p.start_ms), ende_ms: Math.min(dauer, p.ende_ms), breakbar: p.breakbar === true }))
      .filter((p) => p.ende_ms > p.start_ms);
    const ereignisse = [
      ...liste(episoden).filter((e) => ["down", "tod"].includes(e.art) && istZahl(e.zeit_ms)).map((e) => ereignisAusEpisode(e, schluesselVon(e))),
      ...breakbar,
    ].sort((a, b) => a.ms - b.ms);
    return {
      dauer_ms: dauer,
      phasen: abschnitte,
      // Breakbar-Phasen zeichnete schon die alte Zeitachse schraffiert als "Boss nicht angreifbar"; eine eigene Quelle
      // fuer Unverwundbarkeit gibt es im Bericht nicht.
      unangreifbar: abschnitte.filter((p) => p.breakbar).map((p) => [p.start_ms, p.ende_ms]),
      ereignisse,
      wipe_ab_ms: istZahl(wipeAb) ? wipeAb : null,
      ohne_phasen: ohnePhasen === true,
    };
  }

  /**
   * Bild aus einem Kampfbericht: alle Spieler, Fehler-Mechaniken mit Treffern, Zeitleiste. `namen`, `nurCm` und `was`
   * sind Karten {ei_name: Wert} (Kurzname, nur im Challenge Mode, Erklaerung).
   */
  function ausBericht(bericht, namen = {}, nurCm = {}, was = {}) {
    const karte = (k, schluessel) => (istObjekt(k) ? k[schluessel] : undefined);
    const roh = liste(istObjekt(bericht) ? bericht.spieler : []);
    const spieler = roh.map((s) => ({
      schluessel: `nr:${text(s.nr)}`, name: text(s.name) || "?", spez: text(s.spez), ich: s.ich === true,
      // Im Spiegel setzt der Zuschnitt die Mechaniken fremder Spieler auf null: unbekannt, nicht null Treffer.
      werte_bekannt: Array.isArray(s.mechaniken),
    }));
    const mechaniken = new Map();
    roh.forEach((s, i) => {
      for (const m of liste(s.mechaniken)) {
        const schluessel = text(m.ei_name);
        const n = istZahl(m.episoden) ? m.episoden : 0;
        if (m.art !== "fehler" || !schluessel || n <= 0) continue;
        if (!mechaniken.has(schluessel)) {
          mechaniken.set(schluessel, {
            schluessel, name: text(karte(namen, schluessel)) || schluessel, was: text(karte(was, schluessel)),
            nur_cm: karte(nurCm, schluessel) === true, vorlaeufig: false, gruppenthema: false, summe: 0, je_spieler: {},
          });
        }
        const x = mechaniken.get(schluessel);
        x.summe += n;
        x.je_spieler[spieler[i].schluessel] = (x.je_spieler[spieler[i].schluessel] || 0) + n;
        x.vorlaeufig ||= m.vorlaeufig === true;
        x.gruppenthema ||= m.gruppenthema === true;
      }
    });
    const b = istObjekt(bericht) ? bericht : {};
    const breakbar = liste(b.breakbar).filter((f) => istZahl(f.start_ms) && istZahl(f.ende_ms))
      .map((f) => breakbarEreignis(f.start_ms, f.ende_ms - f.start_ms, f.ergebnis));
    return {
      spieler,
      mechaniken: [...mechaniken.values()].sort((a, c) => c.summe - a.summe),
      zeit: zeitVon({
        dauer: b.dauer_ms, phasen: b.phasen, episoden: b.episoden, breakbar, wipeAb: b.wipe_ab_ms,
        ohnePhasen: b.phasen_da === false, schluesselVon: (e) => `nr:${text(e.nr)}`,
      }),
    };
  }

  /**
   * Bild aus einem Boss des Raid-Abends. Mit `versuchNr` zaehlt nur dieser Versuch samt Zeitleiste, sonst alle ohne
   * Zeitleiste. Zuordnung ueber das Konto, im Spiegel (Konto leer) ueber den Namen.
   */
  function ausAbend(boss, versuchNr = null) {
    const b = istObjekt(boss) ? boss : {};
    const versuche = liste(b.versuche);
    const i = versuchNr === null || versuchNr === undefined ? -1 : versuche.findIndex((v) => v.nr === versuchNr);
    const versuch = i >= 0 ? versuche[i] : null;
    const nachName = new Map();
    const spieler = liste(b.spieler).map((s) => {
      const name = text(s.name) || "?";
      const eintrag = {
        schluessel: text(s.konto) ? `k:${text(s.konto)}` : `n:${name}`, name, spez: text(s.spez), ich: s.ich === true,
        // Im Spiegel fehlt bei Mitspielern die Teilnahme (`versuche`): ihre Werte sind unbekannt.
        werte_bekannt: s.ich === true || istZahl(s.versuche),
      };
      for (const n of [name, ...(Array.isArray(s.namen) ? s.namen.map(text) : [])]) if (n && !nachName.has(n)) nachName.set(n, eintrag.schluessel);
      return eintrag;
    });
    const schluesselVon = (p) => (text(p.konto) ? `k:${text(p.konto)}` : nachName.get(text(p.name)) || `n:${text(p.name) || "?"}`);
    // Getroffene, die in der Aufstellung fehlen (aeltere Abende ohne `spieler`), kommen mit ihren Treffern dazu.
    const bekannt = new Set(spieler.map((s) => s.schluessel));
    for (const m of liste(b.mechaniken)) {
      for (const p of liste(m.je_spieler)) {
        const schluessel = schluesselVon(p);
        if (bekannt.has(schluessel)) continue;
        bekannt.add(schluessel);
        spieler.push({ schluessel, name: text(p.name) || "?", spez: "", ich: false, werte_bekannt: true });
      }
    }
    const treffer = (p) => {
      const n = i >= 0 ? (Array.isArray(p.je_versuch) ? p.je_versuch[i] : 0) : p.anzahl;
      return istZahl(n) ? n : 0;
    };
    const mechaniken = liste(b.mechaniken).filter((m) => text(m.ei_name) && m.betrifft !== "gegner").map((m) => {
      const { kurz, original } = AbendLeisten.namensTeile(text(m.name) || text(m.ei_name));
      const je = {};
      for (const p of liste(m.je_spieler)) {
        const n = treffer(p);
        if (n > 0) je[schluesselVon(p)] = (je[schluesselVon(p)] || 0) + n;
      }
      // Die Summe der Gruppe bleibt auch im Spiegel; sie kommt von Python, nicht aus den sichtbaren Spielern.
      const summe = i >= 0 ? (Array.isArray(m.je_versuch) && istZahl(m.je_versuch[i]) ? m.je_versuch[i] : 0) : (istZahl(m.summe) ? m.summe : 0);
      return {
        schluessel: text(m.ei_name), name: kurz, was: [original, text(m.was)].filter(Boolean).join(": "), nur_cm: m.nur_cm === true,
        vorlaeufig: m.vorlaeufig === true, gruppenthema: m.gruppenthema === true, summe, je_spieler: je,
      };
    }).filter((m) => m.summe > 0).sort((a, c) => c.summe - a.summe);
    const breakbar = versuch ? liste(versuch.breakbar).filter((f) => istZahl(f.start_ms) && istZahl(f.dauer_ms))
      .map((f) => breakbarEreignis(f.start_ms, f.dauer_ms, f.ergebnis)) : [];
    return {
      spieler,
      mechaniken,
      zeit: versuch ? zeitVon({
        dauer: versuch.dauer_ms, phasen: versuch.phasen, episoden: versuch.episoden, breakbar, wipeAb: versuch.wipe_ab_ms,
        schluesselVon: (e) => nachName.get(text(e.name)) || `n:${text(e.name) || "?"}`,
      }) : null,
    };
  }

  /* ---------------------------------------------------------------- Gemeinsames */

  const bildVon = (bild) => ({
    spieler: liste(istObjekt(bild) ? bild.spieler : []).filter((s) => text(s.schluessel)),
    mechaniken: liste(istObjekt(bild) ? bild.mechaniken : []).filter((m) => text(m.schluessel) && istZahl(m.summe) && m.summe > 0),
    zeit: istObjekt(bild) && istObjekt(bild.zeit) && istZahl(bild.zeit.dauer_ms) && bild.zeit.dauer_ms > 0 ? bild.zeit : null,
  });
  const treffer = (m, s) => {
    const n = istObjekt(m.je_spieler) && Object.hasOwn(m.je_spieler, s.schluessel) ? m.je_spieler[s.schluessel] : 0;
    return istZahl(n) ? n : 0;
  };

  /**
   * Ueberschrift als Frage, wahlweise als Zeile zum Aufklappen; `id` (data-id) laesst die Seite nach dem Neuzeichnen
   * wieder oeffnen, was offen war.
   */
  function block(klasse, titel, inhalt, zugeklappt = false, id = "") {
    if (zugeklappt) return `<details class="fehler-bild ${klasse} fb-klapp"${id ? ` data-id="${esc(id)}"` : ""}><summary><span class="fb-titel">${titel}</span></summary><div class="fb-klapp-inhalt">${inhalt}</div></details>`;
    return `<div class="fehler-bild ${klasse}"><div class="karte-titel"><span class="fb-titel">${titel}</span></div>${inhalt}</div>`;
  }

  /** Mechanik mit "?" (Erklaerung), dazu Pillen fuer nur CM und vorlaeufig. */
  function mechanikName(m) {
    const cm = m.nur_cm === true ? ` ${Darstellung.nurCmPille()}` : "";
    return `${Grafik.erklaert(text(m.name) || m.schluessel, text(m.was))}${cm}`;
  }

  const vorlaeufigPille = (m) => (m.vorlaeufig === true
    ? ` <span class="pill grau fb-pille" title="${App.th("grafik.note.vorlaeufig_titel")}">${ZEICHEN.vorlaeufig} ${App.th("grafik.note.vorlaeufig")}</span>` : "");

  /** Knopf "+n weitere"; Grafik.verdrahten klappt die `.mehr-extra` seines Bereichs auf und wieder zu. */
  const weitereKnopf = (n) => `<button type="button" class="fb-mehr" data-grafik="mehr" data-n="${esc(n)}" data-zu="${th("weitere", { n: App.zahl(n) })}" aria-expanded="false">${th("weitere", { n: App.zahl(n) })}</button>`;

  /* ---------------------------------------------------------------- Was trifft uns am meisten? */

  /**
   * Balken je Mechanik mit den Getroffenen als Chips (meiste zuerst, Rest hinter "+n weitere"). `name(m)` ersetzt die
   * Beschriftung; "vorlaeufig" steht immer dabei.
   */
  function trefferBild(bild, { name = mechanikName, zeilen: sichtbar = MECHANIKEN } = {}) {
    const { spieler, mechaniken } = bildVon(bild);
    const titel = `${th("treffer.titel")}${Grafik.frage(t("treffer.mechanik"), t("treffer.mechanik_satz"))}`;
    if (!mechaniken.length) return block("fb-treffer", titel, leer(`${ZEICHEN.erreicht} ${th("treffer.leer")}`));
    const bekannt = spieler.filter((s) => s.werte_bekannt === true);
    const alleBekannt = bekannt.length === spieler.length;
    const max = mechaniken[0].summe;
    const zeile = (m) => {
      const wer = bekannt.map((s) => ({ s, n: treffer(m, s) })).filter((x) => x.n > 0).sort((a, b) => b.n - a.n);
      const chips = wer.map(({ s, n }, i) => {
        const extra = i >= CHIPS;
        return `<span class="fb-chip${s.ich ? " du" : ""}${extra ? " mehr-extra" : ""}"${extra ? " hidden" : ""}>${esc(duName(s))} <b>×${App.zahl(n)}</b></span>`;
      }).join("");
      const unter = m.gruppenthema === true ? Grafik.erklaert(t("treffer.gruppe"), t("treffer.gruppe_satz"))
        : alleBekannt ? th("treffer.getroffen", { x: App.zahl(wer.length), y: App.zahl(spieler.length) }) : "";
      return `<div class="fb-mz" data-mechanik="${esc(m.schluessel)}">
        <div class="fb-mname">${name(m)}${vorlaeufigPille(m)}${unter ? `<small>${unter}</small>` : ""}</div>
        <div class="fb-balken"><div class="fb-spur" aria-hidden="true"><i style="width:${anteil(m.summe, max)}%"></i></div><b class="mono">${App.zahl(m.summe)}×</b></div>
        <div class="fb-wer" data-mehr-bereich>${chips}${wer.length > CHIPS ? weitereKnopf(wer.length - CHIPS) : ""}</div></div>`;
    };
    // Seltene Mechaniken in einem eigenen details: ein "+n weitere" ueber den Chips-Knoepfen klappte sonst auch deren
    // Chips mit auf (Grafik.mehrSetzen nimmt alle `.mehr-extra` des Bereichs).
    const selten = mechaniken.slice(sichtbar);
    const zeilen = mechaniken.slice(0, sichtbar).map(zeile).join("") + (selten.length
      ? `<details class="fb-selten"><summary>${th(Darstellung.jeZahl("treffer.weitere", selten.length), { n: App.zahl(selten.length) })}</summary>${selten.map(zeile).join("")}</details>` : "");
    const fehlen = spieler.length - bekannt.length;
    const hinweis = fehlen ? `<p class="klein fb-hinweis">${th(`ohne_werte_${fehlen === 1 ? "1" : "n"}`, { n: App.zahl(fehlen) })}</p>` : "";
    return block("fb-treffer", titel, `<p class="klein fb-satz">${th("treffer.satz")}</p>${hinweis}<div class="fb-mechaniken">${zeilen}</div>`);
  }

  /* ---------------------------------------------------------------- Wer hat was abbekommen? */

  /** Downs und Tode eines Spielers: mit Zeitleiste je Ereignis mit Uhrzeit, sonst nichts. */
  function bodenChips(s, zeitDaten) {
    if (!zeitDaten) return "";
    const eigene = liste(zeitDaten.ereignisse).filter((e) => e.spieler === s.schluessel && ["down", "tod"].includes(e.art) && e.zaehlt !== false);
    if (!eigene.length) return `<div class="fb-chips"><span class="fb-chip ok">${th("spieler.kein_boden")}</span></div>`;
    return `<div class="fb-chips">${eigene.map((e) => `<span class="fb-chip ${e.art}"><span class="fb-sym ${e.art}" aria-hidden="true">${ZEICHEN[e.art]}</span>${th(`zeit.art.${e.art}`)} <span class="mono">${zeit(e.ms)}</span></span>`).join("")}</div>`;
  }

  /** Die ganze Aufstellung zum Sortieren: Spieler, Treffer je Mechanik, Summe. */
  function spielerTabelle(spieler, mechaniken, id) {
    const kopf = mechaniken.map((m) => `<th scope="col" class="r" data-sort="zahl">${esc(text(m.name) || m.schluessel)}${m.nur_cm === true ? ` ${Darstellung.nurCmPille()}` : ""}</th>`).join("");
    const zeilen = spieler.map((s) => {
      const zellen = mechaniken.map((m) => {
        const n = treffer(m, s);
        return s.werte_bekannt ? `<td class="r mono" data-wert="${n}">${n ? App.zahl(n) : "–"}</td>` : `<td class="r mono" data-wert="-1">–</td>`;
      }).join("");
      const summe = mechaniken.reduce((x, m) => x + treffer(m, s), 0);
      return `<tr${s.ich ? ' class="ich"' : ""}><th scope="row" data-wert="${esc(s.name)}">${esc(duName(s))}</th>${zellen}<td class="r mono" data-wert="${s.werte_bekannt ? summe : -1}">${s.werte_bekannt ? App.zahl(summe) : "–"}</td></tr>`;
    }).join("");
    return `<details class="als-tabelle"><summary>${App.th("grafik.als_tabelle")}</summary><div class="quer"><table class="tabelle dicht grafik-tabelle fb-tabelle" data-sortierbar="${esc(id)}">
      <thead><tr><th scope="col" data-sort="text">${th("spieler.spalte_spieler")}</th>${kopf}<th scope="col" class="r" data-sort="zahl">${th("spieler.spalte_summe")}</th></tr></thead>
      <tbody>${zeilen}</tbody></table></div></details>`;
  }

  /**
   * Kaertchen je getroffenem Spieler mit Summe, Mini-Balken je Mechanik und Downs. Mitspieler ohne Werte (Spiegel)
   * nur als Zahl. `zugeklappt` macht den Block aufklappbar.
   */
  function spielerBild(bild, { zugeklappt = false, id = "fehler-bild" } = {}) {
    const { spieler, mechaniken, zeit: zeitDaten } = bildVon(bild);
    const titel = th("spieler.titel");
    if (!spieler.length || !mechaniken.length) return block("fb-spieler", titel, leer(`${ZEICHEN.erreicht} ${th("spieler.leer")}`), zugeklappt, id);
    const bekannt = spieler.map((s, i) => ({ s, i, summe: mechaniken.reduce((x, m) => x + treffer(m, s), 0) })).filter((r) => r.s.werte_bekannt === true);
    const max = Math.max(1, ...mechaniken.flatMap((m) => bekannt.map((r) => treffer(m, r.s))));
    const reihe = bekannt.filter((r) => r.summe > 0).sort((a, b) => b.summe - a.summe || a.i - b.i);
    // Bis CHIPS Mechaniken zeigt jedes Kaertchen alle (mit "–"), darueber nur, was traf: sonst wuerden die Karten
    // so lang wie die Liste der Mechaniken. Alles zusammen steht unter "Als Tabelle".
    const alle = mechaniken.length <= CHIPS;
    const karten = reihe.map(({ s, summe }) => {
      const zeilen = mechaniken.filter((m) => alle || treffer(m, s) > 0).map((m) => {
        const n = treffer(m, s);
        return `<div class="fb-mr"><div class="fb-z1"><span>${esc(text(m.name) || m.schluessel)}</span><span class="mono${n ? "" : " null"}">${n ? `${App.zahl(n)}×` : "–"}</span></div>
          <div class="fb-sp" aria-hidden="true"><i style="width:${anteil(n, max)}%"></i></div></div>`;
      }).join("");
      return `<div class="fb-karte${s.ich ? " du" : ""}"><div class="fb-kopf"><b>${esc(duName(s))}${s.spez ? `<small>${esc(s.spez)}</small>` : ""}</b>
        <div class="fb-sum mono">${App.zahl(summe)}×<small>${th("spieler.treffer")}</small></div></div>${zeilen}${bodenChips(s, zeitDaten)}</div>`;
    }).join("");
    const ohne = bekannt.filter((r) => r.summe === 0).map((r) => duName(r.s));
    const fehlen = spieler.length - bekannt.length;
    const zeilen = [
      ohne.length ? th("spieler.ohne", { namen: ohne.join(", ") }) : "",
      fehlen ? th(`ohne_werte_${fehlen === 1 ? "1" : "n"}`, { n: App.zahl(fehlen) }) : "",
    ].filter(Boolean).map((z) => `<p class="klein fb-ohne">${z}</p>`).join("");
    const boden = zeitDaten && liste(zeitDaten.ereignisse).some((e) => ["down", "tod"].includes(e.art) && e.zaehlt !== false);
    const legende = `<div class="legende grafik-legende fb-legende">${boden ? `<span><b class="fb-sym down" aria-hidden="true">${ZEICHEN.down}</b>${th("zeit.art.down")}</span><span><b class="fb-sym tod" aria-hidden="true">${ZEICHEN.tod}</b>${th("zeit.art.tod")}</span>` : ""}
      ${alle ? `<span><b class="mono" aria-hidden="true">–</b>${th("spieler.nicht")}</span>` : ""}</div>`;
    const inhalt = `<p class="klein fb-satz">${th("spieler.satz")}${alle ? "" : ` ${th("spieler.nur_getroffen")}`}</p>${karten ? `<div class="fb-karten">${karten}</div>` : ""}${zeilen}${legende}${spielerTabelle(spieler, mechaniken, id)}`;
    return block("fb-spieler", titel, inhalt, zugeklappt, id);
  }

  /* ---------------------------------------------------------------- Wann lag jemand am Boden? */

  /** Kurzname einer Phase im Band: "Phase 2" -> "P2", "Split 1" -> "Zw. 1", sonst der Name. */
  function phasenKurz(name) {
    const phase = /^Phase (\d+)$/.exec(name);
    if (phase) return { kurz: t("zeit.p", { n: phase[1] }), abk: true };
    const split = /^Split (\d+)$/.exec(name);
    if (split) return { kurz: t("zeit.zw", { n: split[1] }), abk: true };
    return { kurz: name, abk: false };
  }

  /**
   * Phasenband: Phasen ohne Breakbar, die sich nicht ueberlappen (EI verschachtelt "Main Fight" und Unterphasen;
   * genommen wird, was nicht in eine schon gezeichnete hineinragt).
   */
  function band(zeitDaten, schraffur) {
    const dauer = zeitDaten.dauer_ms;
    let frei = 0;
    let abk = false;
    const teile = liste(zeitDaten.phasen).filter((p) => p.breakbar !== true).sort((a, b) => a.start_ms - b.start_ms).filter((p) => {
      if (p.start_ms < frei) return false;
      frei = p.ende_ms;
      return true;
    }).map((p, i) => {
      const { kurz, abk: abgekuerzt } = phasenKurz(text(p.name));
      const platz = (p.ende_ms - p.start_ms) / dauer >= PHASE_NAME_AB;
      abk ||= platz && abgekuerzt;
      return `<div class="fb-pbk${i % 2 ? " b" : ""}" style="left:${anteil(p.start_ms, dauer)}%;width:${anteil(p.ende_ms - p.start_ms, dauer)}%" title="${esc(Grafik.phasenName(p.name))}">${platz ? esc(kurz) : ""}</div>`;
    }).join("");
    return { html: teile ? `<div class="fb-band">${teile}${schraffur}</div>` : "", abk, da: Boolean(teile) };
  }

  /** Reihe je Zeitmarke: die erste Reihe, in der sie nichts ueberdeckt; sind alle belegt, die am fruehesten freie. */
  function reihenVerteilen(punkte, dauer) {
    const enden = [];
    return punkte.map((p) => {
      const halb = ((p.zaehlt === false ? BREITE.grau : BREITE.zeit) * dauer) / 2;
      let r = enden.findIndex((e) => p.ms - halb >= e);
      if (r < 0) r = enden.length < REIHEN ? enden.length : enden.indexOf(Math.min(...enden));
      enden[r] = p.ms + halb;
      return r;
    });
  }

  /** Was in der Liste und im Titel einer Marke steht: "Down, nach 6 s wieder aufgestanden", "Breakbar gebrochen". */
  function wasText(e) {
    if (e.art === "breakbar") return t(`zeit.bb.${e.ergebnis}`) + (e.ergebnis === "gebrochen" && e.dauer_ms > 0 ? `, ${t("zeit.bb_dauer", { dauer: sekunden(e.dauer_ms) })}` : "");
    const teile = [t(`zeit.art.${e.art}`)];
    if (e.art === "down" && e.ausgang === "aufgestanden" && istZahl(e.ende_ms) && e.ende_ms > e.ms) teile.push(t("zeit.auf", { dauer: sekunden(e.ende_ms - e.ms) }));
    else if (e.art === "down" && e.ausgang === "offen") teile.push(t("zeit.offen"));
    else if (e.art === "down" && e.ausgang === "tot") teile.push(t("zeit.nicht_auf"));
    if (e.folgetod) teile.push(t("zeit.folgetod"));
    else if (e.aufgabe) teile.push(t("zeit.aufgabe"));
    return teile.join(", ");
  }

  const symbol = (e) => (e.art === "breakbar" ? BREAKBAR[e.ergebnis] : ZEICHEN[e.art]);
  const symbolKlasse = (e) => (e.art === "breakbar" ? `bb ${e.ergebnis}` : e.art);

  /** Ursache als Wort mit "?" ueber Grafik.ursache; `namen` uebersetzt EI-Kuerzel. */
  function ursacheStandard(namen) {
    return (e) => {
      const u = Grafik.ursache(e.ursache, namen);
      return u.unsicher ? `<span class="leise">${th("zeit.unbekannt")}</span>` : Grafik.erklaert(u.kurz, u.satz);
    };
  }

  /** Zeitmarke auf einer Bahn: Knopf mit Form, darunter die Uhrzeit (nicht bei grauen Ereignissen). */
  function marke(e, reihe, dauer, satz) {
    const x = e.ms / dauer;
    const rand = x < 0.04 ? " rand-l" : x > 0.95 ? " rand-r" : "";
    const grau = e.zaehlt === false;
    const zeichen = grau ? `(${symbol(e)})` : symbol(e);
    return `<button type="button" class="fb-mk ${symbolKlasse(e)}${grau ? " grau" : ""}${rand}" style="left:${anteil(e.ms, dauer)}%;--reihe:${reihe}" data-zeit-ms="${Math.round(e.ms)}" tabindex="-1" aria-label="${esc(satz)}" title="${esc(satz)}">`
      + `<span class="fb-sym ${symbolKlasse(e)}" aria-hidden="true">${zeichen}</span>${grau ? "" : `<small aria-hidden="true">${zeit(e.ms)}</small>`}</button>`;
  }

  function bahn(klasse, titel, ereignisse, dauer, schraffur, satzVon) {
    if (!ereignisse.length) return "";
    const reihen = reihenVerteilen(ereignisse, dauer);
    const hoehe = Math.max(...reihen) + 1;
    return `<span class="fb-rl">${titel}</span><div class="fb-bahn ${klasse}" style="--reihen:${hoehe}">${schraffur}${ereignisse.map((e, i) => marke(e, reihen[i], dauer, satzVon(e))).join("")}</div>`;
  }

  /** Zeitstriche: Schritt 30 s bis 10 min, hoechstens sechs Abschnitte. */
  function striche(dauer) {
    const schritt = [30, 60, 120, 300, 600].map((s) => s * 1000).find((s) => dauer / s <= 6) || 600000;
    const punkte = [];
    for (let ms = 0; ms <= dauer; ms += schritt) punkte.push(ms);
    return punkte.map((ms) => `<span class="${ms === 0 ? "anfang" : ms / dauer > 0.95 ? "ende" : ""}" style="left:${anteil(ms, dauer)}%">${zeit(ms)}</span>`).join("");
  }

  /** "3 Downs, 1 Tod, 2 Breakbars (1 gebrochen)": nur was zaehlt, nur was vorkommt. */
  function zusammenfassung(zaehlend, breakbars) {
    const downs = zaehlend.filter((e) => e.art === "down").length;
    const tode = zaehlend.filter((e) => e.art === "tod").length;
    const gebrochen = breakbars.filter((e) => e.ergebnis === "gebrochen").length;
    return [
      downs ? anzahl("zeit.downs", downs) : "",
      tode ? anzahl("zeit.tode", tode) : "",
      breakbars.length ? `${anzahl("zeit.breakbars", breakbars.length)} (${t("zeit.gebrochen", { n: App.zahl(gebrochen) })})` : "",
    ].filter(Boolean).join(", ");
  }

  /**
   * Liste unter der Zeitleiste: Zeit, Form, wer, was, woran. Sichtbar sind die ersten ZEILEN Downs und Tode, die
   * zaehlen; Breakbars (stehen mit Uhrzeit in ihrer Bahn), was nicht zaehlt und der Rest kommen mit "+n weitere"
   * dazu.
   */
  function ereignisListe(ereignisse, nachSchluessel, ursache) {
    const ersterTod = ereignisse.find((e) => e.art === "tod" && e.zaehlt !== false);
    let sichtbar = 0;
    const zeilen = ereignisse.map((e) => {
      const extra = e.art === "breakbar" || e.zaehlt === false || sichtbar >= ZEILEN;
      if (!extra) sichtbar += 1;
      const s = nachSchluessel.get(e.spieler);
      const wer = e.art === "breakbar" ? th("zeit.bahn.breakbar") : esc(s ? duName(s) : "?");
      const klassen = [e === ersterTod ? "erster" : "", e.zaehlt === false ? "grau" : "", s && s.ich ? "du" : "", extra ? "mehr-extra" : ""].filter(Boolean).join(" ");
      return `<tr${klassen ? ` class="${klassen}"` : ""}${extra ? " hidden" : ""}><td class="mono">${zeit(e.ms)}</td>
        <td><span class="fb-sym ${symbolKlasse(e)}" aria-hidden="true">${symbol(e)}</span></td><th scope="row">${wer}</th>
        <td>${esc(wasText(e))}</td><td>${e.art === "breakbar" ? "" : ursache(e)}</td></tr>`;
    }).join("");
    const versteckt = ereignisse.length - sichtbar;
    // Ohne zaehlenden Down oder Tod (Kill mit Breakbars) stuende sonst ein leerer Tabellenkopf ueber "+n weitere".
    const niemand = sichtbar ? "" : `<p class="klein leise fb-niemand">${th("zeit.leer")}</p>`;
    return `<div data-mehr-bereich>${niemand}<table class="fb-liste"><thead${sichtbar ? "" : ' class="mehr-extra" hidden'}><tr><th scope="col">${th("zeit.spalte.zeit")}</th><th scope="col"><span class="grafik-sr">${th("zeit.spalte.form")}</span></th>
      <th scope="col">${th("zeit.spalte.wer")}</th><th scope="col">${th("zeit.spalte.was")}</th><th scope="col">${th("zeit.spalte.ursache")}</th></tr></thead>
      <tbody>${zeilen}</tbody></table>${versteckt ? weitereKnopf(versteckt) : ""}</div>`;
  }

  /**
   * Legende nur mit dem, was vorkommt, in den echten Formen der Zeitleiste; hoechstens fuenf Eintraege: Down und Tod
   * teilen sich einen, die Breakbar-Formen auch.
   */
  function zeitLegende(ereignisse, { abk, schraffur }) {
    const da = (pruefen) => ereignisse.some(pruefen);
    const form = (klasse, zeichen, wort) => `<span class="fb-lg"><b class="fb-sym ${klasse}" aria-hidden="true">${zeichen}</b>${wort}</span>`;
    const eintrag = (teile) => (teile.some(Boolean) ? `<span>${teile.join("")}</span>` : "");
    return `<div class="legende grafik-legende fb-legende">${[
      eintrag([da((e) => e.art === "down") ? form("down", ZEICHEN.down, App.begriff("down", t("zeit.art.down"))) : "",
        da((e) => e.art === "tod") ? form("tod", ZEICHEN.tod, th("zeit.art.tod")) : ""]),
      da((e) => e.zaehlt === false) ? eintrag([form("grau", `(${ZEICHEN.tod})`, App.begriff("gr_folgetod", t("zeit.zaehlt_nicht"), false, true))]) : "",
      eintrag(["gebrochen", "verpasst", "unbekannt"].map((art) => (da((e) => e.art === "breakbar" && e.ergebnis === art) ? form(`bb ${art}`, BREAKBAR[art], th(`zeit.legende.${art}`)) : ""))),
      abk ? `<span>${th("zeit.legende.abk")}</span>` : "",
      schraffur ? `<span><i class="lg-schraffur" aria-hidden="true"></i>${th("zeit.legende.schraffur")}</span>` : "",
    ].join("")}</div>`;
  }

  /**
   * Zeitleiste eines Kampfes mit Phasenband, Bahn "Down und Tod", Bahn "Breakbar" und Liste. Klick, Enter und
   * Pfeiltasten markieren einen Zeitpunkt. `ursache(e)` ersetzt die Spalte "Woran".
   */
  function zeitleiste(bild, { ursache = null } = {}) {
    const { spieler, mechaniken, zeit: zeitDaten } = bildVon(bild);
    const titel = `${th("zeit.titel")}${Grafik.frage(t("zeit.titel_frage"), t("zeit.titel_satz"))}`;
    if (!zeitDaten) return block("fb-zeit", titel, leer(th("zeit.ohne")));
    const dauer = zeitDaten.dauer_ms;
    const ereignisse = liste(zeitDaten.ereignisse).filter((e) => ["down", "tod", "breakbar"].includes(e.art) && istZahl(e.ms))
      .map((e) => ({ ...e, ms: Math.max(0, Math.min(dauer, e.ms)) })).sort((a, b) => a.ms - b.ms);
    const ohnePhasen = zeitDaten.ohne_phasen === true
      ? `<p class="klein grafik-hinweis">${ZEICHEN.unsicher} ${App.th("grafik.zeit.ohne_phasen")} <span class="aufbereiten-stand" data-aufbereiten-stand></span></p>` : "";
    if (!ereignisse.length) return block("fb-zeit", titel, leer(`${ZEICHEN.erreicht} ${th("zeit.leer")}`) + ohnePhasen);
    const hell = (Array.isArray(zeitDaten.unangreifbar) ? zeitDaten.unangreifbar : []).filter((u) => Array.isArray(u) && istZahl(u[0]) && istZahl(u[1]) && u[1] > u[0])
      .map(([von, bis]) => `<div class="fb-hell" style="left:${anteil(von, dauer)}%;width:${anteil(Math.min(bis, dauer) - von, dauer)}%" aria-hidden="true"></div>`).join("");
    const nachSchluessel = new Map(spieler.map((s) => [s.schluessel, s]));
    const satzVon = (e) => {
      const s = nachSchluessel.get(e.spieler);
      return [t("zeit.ereignis", { was: wasText(e), name: e.art === "breakbar" ? t("zeit.boss") : s ? duName(s) : "?", zeit: zeit(e.ms) }),
        e.art === "breakbar" ? "" : Grafik.ursache(e.ursache, namenKarte(mechaniken)).satz].filter(Boolean).join(". ");
    };
    const phasen = band(zeitDaten, hell);
    const boden = ereignisse.filter((e) => e.art !== "breakbar");
    const breakbars = ereignisse.filter((e) => e.art === "breakbar");
    const zeilen = [
      phasen.da ? `<span class="fb-rl">${App.begriff("phase", t("zeit.bahn.phase"))}</span>${phasen.html}` : "",
      bahn("boden", App.begriff("down", t("zeit.bahn.boden")), boden, dauer, hell, satzVon),
      bahn("bb", Grafik.erklaert(t("zeit.bahn.breakbar"), t("zeit.breakbar_satz")), breakbars, dauer, hell, satzVon),
      `<span></span><div class="fb-achse" aria-hidden="true">${striche(dauer)}</div>`,
    ].join("");
    const zaehlend = boden.filter((e) => e.zaehlt !== false);
    const grau = boden.filter((e) => e.zaehlt === false);
    const satz = [zusammenfassung(zaehlend, breakbars), grau.length ? t("zeit.grau_satz", { was: zusammenfassung(grau, []) }) : ""].filter(Boolean).join(". ");
    const inhalt = `<p class="klein fb-satz">${esc(`${satz}.`)}</p>
      <div class="fb-zl" data-roving role="group" aria-label="${th("zeit.aria", { was: satz })}">${zeilen}
        <div class="fb-zeitbahn" data-zeitbahn data-von-ms="0" data-bis-ms="${Math.round(dauer)}"></div></div>
      ${ohnePhasen}${ereignisListe(ereignisse, nachSchluessel, ursache || ursacheStandard(namenKarte(mechaniken)))}
      ${zeitLegende(ereignisse, { abk: phasen.abk, schraffur: Boolean(hell) })}`;
    return block("fb-zeit", titel, inhalt);
  }

  /** {ei_name: Name} aus den Mechaniken des Bildes fuer Grafik.ursache. */
  function namenKarte(mechaniken) {
    const namen = Object.create(null);
    for (const m of mechaniken) namen[m.schluessel] = text(m.name) || m.schluessel;
    return namen;
  }

  /* ---------------------------------------------------------------- Raster Versuch x Mechanik */

  /**
   * Raster Versuch x Mechanik: je Zelle ein Punkt mit der Trefferzahl, leere Zelle gestrichelt mit "–". Der neueste
   * Versuch ist unterstrichen.
   */
  function raster(daten) {
    const versuche = liste(istObjekt(daten) ? daten.versuche : []).filter((v) => istZahl(v.nr));
    const titel = th("raster.titel");
    const reihen = liste(istObjekt(daten) ? daten.mechaniken : []).filter((m) => text(m.schluessel) && Array.isArray(m.je_versuch))
      .map((m) => ({ m, werte: versuche.map((_, i) => (istZahl(m.je_versuch[i]) && m.je_versuch[i] > 0 ? m.je_versuch[i] : 0)) }))
      .map((r) => ({ ...r, summe: r.werte.reduce((a, b) => a + b, 0) })).filter((r) => r.summe > 0)
      .sort((a, b) => b.summe - a.summe);
    if (!versuche.length || !reihen.length) return block("fb-raster", titel, leer(`${ZEICHEN.erreicht} ${th("raster.leer")}`));
    const max = Math.max(...reihen.flatMap((r) => r.werte));
    const neu = versuche.length - 1;
    const kopf = versuche.map((v, i) => {
      const kill = v.erfolg === true ? ` <span title="${th("raster.kill")}">${ZEICHEN.erreicht}</span><span class="grafik-sr">${th("raster.kill")}</span>` : "";
      return `<th scope="col" class="${i === neu ? "neu" : ""}">${th("raster.v", { n: App.zahl(v.nr) })}${kill}${i === neu ? `<span class="grafik-sr">${th("raster.neu")}</span>` : ""}</th>`;
    }).join("");
    const zeilen = reihen.map(({ m, werte }) => {
      const name = text(m.name) || m.schluessel;
      const zellen = werte.map((n, i) => {
        const titelZelle = esc(t("raster.zelle", { name, nr: App.zahl(versuche[i].nr), n: App.zahl(n) }));
        return n
          ? `<td title="${titelZelle}"><span class="fb-pk s${Math.max(1, Math.ceil((4 * n) / max))}">${App.zahl(n)}</span></td>`
          : `<td title="${titelZelle}"><span class="fb-pk null">–</span></td>`;
      }).join("");
      return `<tr><th scope="row">${esc(name)}</th>${zellen}</tr>`;
    }).join("");
    return block("fb-raster", titel, `<div class="quer"><table class="fb-raster-tabelle"><thead><tr><th scope="col" class="fb-r-titel">${th("raster.versuch")}</th>${kopf}</tr></thead>
      <tbody>${zeilen}</tbody></table></div>`);
  }

  return { ausBericht, ausAbend, treffer: trefferBild, spieler: spielerBild, zeitleiste, raster };
})();

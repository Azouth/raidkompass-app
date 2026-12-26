/* Oberer Teil der Kampfseite: Rolle, Kennzahlen, Lebensleiste beim Wipe, Notenkacheln, Tipp, Boons und Karte
   "Deine Gruppe". Alle Daten sind fremd (Spiegelansicht): Text nur ueber App.esc oder App.th, Zahlen nur nach
   istZahl. */

const KampfKopf = (() => {
  const { istZahl, istObjekt, liste, text, pos, STUFEN } = Grafik;
  const t = (schluessel, werte) => App.t(`bewertung.${schluessel}`, werte);
  const th = (schluessel, werte) => App.th(`bewertung.${schluessel}`, werte);
  // Phasennamen unter der Leiste nur mit so viel Abstand (Prozent der Breite), sonst stehen sie uebereinander.
  const NAMEN_ABSTAND = 12;
  // Platzhalter fuer HTML in einem uebersetzten Satz; App.esc laesst ihn stehen.
  const PLATZ = "\u0000";

  /* ---------------------------------------------------------------- Helfer fuer die ganze Seite */

  /** Werte eines Text-Schluessels zum Anzeigen: Dauern (`_ms`), Notenstufen, Zahlen im deutschen Format. */
  function werteZeigen(werte) {
    const aus = Object.create(null);
    if (!istObjekt(werte)) return aus;
    for (const [k, v] of Object.entries(werte)) {
      if (k.endsWith("_ms") && istZahl(v)) aus[k] = Darstellung.dauer(v);
      else if (k === "stufe" && STUFEN.includes(v)) aus[k] = App.t("bewertung.stufe", { stufe: v, wort: App.t(`grafik.note.stufe.${v}`) });
      else if (istZahl(v)) aus[k] = App.zahl(v, Number.isInteger(v) ? 0 : 1);
      else aus[k] = text(v);
    }
    return aus;
  }

  /** Satz aus Python ({schluessel, werte}) als Text; escapen muss der Aufrufer. */
  const satzText = (s) => App.t(`bewertung.${text(s && s.schluessel)}`, werteZeigen(s && s.werte));

  /** Ein Feld der Mechaniknamen als {ei_name: Wert}; die Api liefert eine Liste, weil EI-Kuerzel keine sicheren Schluessel sind. */
  function namenKarte(eintraege, feld = "name") {
    const karte = Object.create(null);
    for (const e of liste(eintraege)) if (typeof e.ei_name === "string" && Object.hasOwn(e, feld)) karte[e.ei_name] = e[feld];
    return karte;
  }

  /**
   * Alle Namensfelder einer Mechanik. Tragen mehrere denselben Kurznamen (Cairn: dreimal "im roten Kreis"), gilt der
   * volle Anzeigename.
   */
  function mechanikNamen(d) {
    const felder = ["name", "kurz", "original", "was", "guide", "nur_cm"];
    const m = Object.fromEntries(felder.map((f) => [f, namenKarte(d.namen, f)]));
    const anzahl = new Map();
    for (const k of Object.values(m.kurz)) anzahl.set(k, (anzahl.get(k) || 0) + 1);
    for (const [ei, k] of Object.entries(m.kurz)) if (anzahl.get(k) > 1 && text(m.name[ei])) m.kurz[ei] = m.name[ei];
    return m;
  }

  /**
   * Mechanik mit deutschem Kurznamen. Mit Guide ist der Name selbst der Link; das "?" daneben nennt den Originalnamen
   * aus Elite Insights und was die Mechanik tut, damit Guides und Logs auffindbar bleiben.
   */
  function mechanik(m, eiName) {
    const kurz = text(m.kurz[eiName]) || text(m.name[eiName]) || text(eiName);
    const link = Darstellung.guideLink(m.guide[eiName], kurz);
    const original = text(m.original[eiName]);
    const titel = original && original !== kurz ? t("mechanik.original", { name: original }) : kurz;
    const nurCm = m.nur_cm[eiName] === true ? ` ${Darstellung.nurCmPille()}` : "";
    return `${link || App.esc(kurz)}${Grafik.frage(titel, text(m.was[eiName]))}${nurCm}`;
  }

  /** Name eines Spielers ueber seine Nummer im Kampfbericht. */
  const spielerName = (b, nr) => text((liste(b.spieler).find((s) => s.nr === nr) || {}).name) || "?";

  /** "1 Down, 2 Tode" (Einzahl und Mehrzahl, nur was vorkommt). */
  function downsTode(downs, tode) {
    const teil = (art, n) => t(`anzahl.${art}_${n === 1 ? "1" : "n"}`, { n });
    return [downs ? teil("down", downs) : "", tode ? teil("tod", tode) : ""].filter(Boolean).join(", ");
  }

  /* ---------------------------------------------------------------- Rolle */

  /** Rolle des Spielers als Wahl fuer `rolle_bestaetigen` (dps, quickness, alacrity, heiler). */
  function rollenWahl(ich) {
    if (ich.rolle === "heiler" || ich.rolle === "hybrid") return "heiler";
    if (ich.rolle === "boon") return ich.boons === "alacrity" ? "alacrity" : "quickness";
    return "dps";
  }

  /** "Quickness-DPS", "Condi-DPS", "Heiler (Alacrity)": Rolle, Boon und Schadensart in einem Wort. */
  function rolleName(ich) {
    const boon = ["quickness", "alacrity"].includes(ich.boons) ? App.t(`kampf.boon_art.${ich.boons}`) : "";
    if (ich.rolle === "heiler" || ich.rolle === "hybrid") return t(`rolle_name.${ich.rolle}${boon ? "_boon" : ""}`, { boon });
    if (ich.rolle === "boon") return boon ? t("rolle_name.boon", { boon }) : t("rolle_name.boon_ohne");
    return t(ich.schadensart === "condi" ? "rolle_name.condi" : "rolle_name.power");
  }

  /** Rolle eines Mitspielers als HTML; unklar als graue Pill mit "?", damit niemand sie fuer eine Rolle haelt. */
  function rolleHtml(s) {
    if (s.massstab === "unklar") return `<span class="pill grau">${App.begriff("rolle_unklar", App.t("kampf.boon_geber_frage"), true)}</span>`;
    return App.esc(rolleName(s));
  }

  /** Auswahl der Rolle: bei unklarer Rolle offen, sonst hinter "Andere Rolle". Klicks verdrahtet `seiten/kampf.js`. */
  function rolleWahl(ich) {
    const frage = ich.massstab === "unklar";
    const knoepfe = ["dps", "quickness", "alacrity", "heiler"].map((r) => `<button type="button" class="knopf${!frage && rollenWahl(ich) === r ? " akzent" : ""}" data-rolle="${r}">${th(`rolle.${r}`)}</button>`).join("");
    return `<div class="rolle-karte"${frage ? "" : " hidden"}><p class="klein">${th(frage ? "rolle.text" : "rolle.text_aendern")}</p>
      <div class="knoepfe">${knoepfe}</div><p class="klein rolle-meldung" role="status"></p></div>`;
  }

  /**
   * "Deine Rolle: Quickness-DPS (geschaetzt)" mit Knopf "Andere Rolle". Steht vor den Noten, weil die Rolle bestimmt,
   * woran gemessen wird. Mit fremder oder selbst gewaehlter Figur sagt eine Zeile, wessen Sicht.
   */
  function rolle(d, ich) {
    const unklar = ich.massstab === "unklar";
    const art = unklar ? "unklar" : Object.hasOwn({ dps: 1, boon: 1, hybrid: 1, heiler: 1 }, ich.rolle) ? ich.rolle : "dps";
    const name = App.begriff(`rolle_${art}`, unklar ? t("rolle_name.unklar") : rolleName(ich), false, true);
    const quelle = unklar ? "" : `<span class="leise">${th(d.rolle_quelle === "bestaetigt" ? "kopf.rolle_angegeben" : "kopf.rolle_geschaetzt")}</span>`;
    const andere = unklar ? "" : `<button type="button" class="knopf klein" data-aktion="rolle-zeigen" aria-expanded="false">${th("kopf.andere_rolle")}</button>`;
    const p = d.perspektive || {};
    const gewaehlt = p.quelle === "gewaehlt";
    const sicht = gewaehlt || p.aufgezeichnet_von_mir === false
      ? `<p class="klein ks-sicht">${th("kopf.sicht", { name: text(ich.name), spez: text(ich.spez), gruppe: istZahl(ich.gruppe) ? ich.gruppe : "–" })}${p.aufgezeichnet_von_mir === false ? ` ${th("kopf.fremd")}` : ""}
        ${gewaehlt ? `<button type="button" class="text-link" data-aktion="ich-zeigen" aria-expanded="false">${th("kopf.andere_figur")}</button>` : ""}</p>` : "";
    return `<div class="ks-rolle">${th("kopf.deine_rolle")} <b>${name}</b>${quelle}${andere}</div>${sicht}${rolleWahl(ich)}`;
  }

  /* ---------------------------------------------------------------- Ergebnis */

  /** Boss-Leben zum Zeitpunkt `ms` aus [[ms, prozent], ...]; vor dem ersten Punkt der erste Wert. */
  function lebenBei(punkte, ms) {
    const vorher = punkte.filter(([zeit]) => zeit <= ms);
    return (vorher.length ? vorher[vorher.length - 1] : punkte[0])[1];
  }

  /**
   * Leiste 100 -> 0, nur beim Wipe: gefuellt ist das geschaffte Boss-Leben, Striche nur an Phasen. Bei zwei Bossen
   * steht der Rest je Boss als Text.
   */
  function lebensleiste(b) {
    const reste = liste(b.boss_rest_je_ziel).filter((z) => istZahl(z.rest));
    if (reste.length > 1) return `<p class="ks-reste">${th("kopf.wipe_reste", { liste: reste.map((z) => `${text(z.name)} ${Darstellung.prozent(z.rest)}`).join(", ") })}</p>`;
    if (!istZahl(b.boss_rest)) return "";
    const rest = b.boss_rest;
    const punkte = (Array.isArray(b.boss_leben) ? b.boss_leben : []).filter((p) => Array.isArray(p) && istZahl(p[0]) && istZahl(p[1]));
    let zuletzt = -NAMEN_ABSTAND;
    const striche = punkte.length ? liste(b.phasen).filter((p) => /^Phase /.test(text(p.name)) && istZahl(p.start_ms) && p.start_ms > 0).map((p) => {
      const leben = lebenBei(punkte, p.start_ms);
      const x = 100 - leben;
      const name = x - zuletzt >= NAMEN_ABSTAND ? `<span>${App.esc(text(p.name))}</span>` : "";
      if (name) zuletzt = x;
      return `<i class="ks-strich" style="left:${pos(x)}%" ${App.erklaerung(text(p.name), t("kopf.strich_satz", { leben: App.zahl(leben, 0) }))}>${name}</i>`;
    }).join("") : "";
    const weg = 100 - rest;
    const ende = th("kopf.boss_rest", { rest: App.zahl(rest, 0) });
    const schmal = rest < 20;
    return `<div class="ks-leben" role="img" aria-label="${ende}">
      <div class="ks-weg" style="width:${pos(weg)}%"></div>${striche}
      <span class="ks-ende${schmal ? " rechts" : ""}" style="left:${pos(schmal ? 100 : weg)}%" aria-hidden="true">${ende}</span></div>`;
  }

  /** Eine Kennzahl: grosse Zahl oder grosses Wort, darunter ein kleines Wort. */
  const zahl = (gross, klein, art = "") => `<div class="ks-zahl${art ? ` ${art}` : ""}"><b>${gross}</b><span>${klein}</span></div>`;

  /** Unterzeile von "Wipe": "bei 57 % in Phase 2", fehlt eins davon, nur das andere. */
  function wipeWo(b) {
    const phase = istObjekt(b.erreichte_phase) ? Grafik.phasenName(b.erreichte_phase.name) : "";
    const rest = istZahl(b.boss_rest) && liste(b.boss_rest_je_ziel).filter((z) => istZahl(z.rest)).length < 2 ? App.zahl(b.boss_rest, 0) : "";
    if (rest && phase) return th("kopf.bei_in", { rest, phase });
    if (rest) return th("kopf.bei", { rest });
    return phase ? th("kopf.in_phase", { phase }) : th("kopf.ergebnis");
  }

  /**
   * Rollen mit Kachel "Dein DPS"; Heiler und Supports messen sich an Boons und Heilung, bei unklarer Rolle fehlt sie
   * auch.
   */
  const SCHADENSROLLEN = ["dps", "boon"];

  /**
   * Kennzahl-Zeile: Dauer, Ergebnis (Kill, oder Wipe bei x % in Phase y), Versuch des Abends und dein DPS auf den
   * Boss; beim Wipe die Leiste.
   */
  function kennzahlen(d, ich) {
    const erfolg = d.kampf.erfolg === true;
    const v = istObjekt(d.versuch) && istZahl(d.versuch.nr) && istZahl(d.versuch.von) ? d.versuch : null;
    const ergebnis = App.begriff(erfolg ? "kill" : "wipe", App.t(erfolg ? "kampf.kill" : "kampf.wipe"), false, true);
    return `<div class="ks-zahlen">${zahl(App.esc(Darstellung.dauer(d.kampf.dauer_ms)), th("kopf.dauer"))}
      ${zahl(ergebnis, erfolg ? th("kopf.ergebnis") : wipeWo(d.bericht), erfolg ? "kill" : "wipe")}
      ${v ? zahl(App.zahl(v.nr), th(v.von > 1 ? "kopf.versuch_von" : "kopf.versuch", { von: App.zahl(v.von) })) : ""}
      ${ich && SCHADENSROLLEN.includes(ich.rolle) && ich.massstab !== "unklar" && istZahl(ich.boss_dps) ? zahl(App.zahl(ich.boss_dps), `${th("kopf.dein")} ${App.begriff("dps")} <span class="ks-zusatz">${th("kopf.alle_ziele")}</span>`, "dps") : ""}</div>
      ${erfolg ? "" : lebensleiste(d.bericht)}`;
  }

  /* ---------------------------------------------------------------- Noten */

  const REIHE = ["ueberleben", "mechaniken", "boons", "schaden"];

  /** Eigene Episoden, die nicht zaehlen, weil der Wipe schon lief: dann heisst "keiner" "keiner vor dem Wipe". */
  const folgetode = (d, ich) => liste(d.bericht.episoden).some((e) => e.nr === ich.nr && e.folgetod === true);

  /** Boon der Boon-Note aus dem Satzschluessel (`satz.boons_quickness`); "beide" ohne eigenen Namen. */
  function boonDerNote(bereich) {
    const art = text(bereich.satz && bereich.satz.schluessel).replace("satz.boons_", "");
    return ["quickness", "alacrity"].includes(art) ? art : null;
  }

  /**
   * Halbsatz (hoechstens 8 Woerter) und Mini-Balken einer Kachel: warum diese Note. Mechaniken mit Namen, weil ein
   * schwerer Fehler dieselbe Note geben kann wie drei leichte.
   */
  function kachelInhalt(d, ich, bereich, m) {
    const werte = istObjekt(bereich.satz) && istObjekt(bereich.satz.werte) ? bereich.satz.werte : {};
    if (bereich.bereich === "ueberleben") {
      // Gewertete und Ausfaelle durch Gruppenfehler getrennt (noten.ausfaelle), sonst steht bei S "1 Tod".
      const zahl = (k) => (istZahl(werte[k]) ? werte[k] : 0);
      const was = downsTode(zahl("downs"), zahl("tode"));
      const fremd = downsTode(zahl("gruppe_downs"), zahl("gruppe_tode"));
      const teile = [was ? App.esc(was) : "", fremd ? th("kachel.ueberleben.gruppe", { was: fremd }) : ""].filter(Boolean);
      return { halb: teile.length ? teile.join(" · ") : th(folgetode(d, ich) ? "kachel.ueberleben.keiner_vor_wipe" : "kachel.ueberleben.keiner") };
    }
    if (bereich.bereich === "mechaniken") {
      // Die gewerteten Fehler der Note (zusammenfassung.bereiche), nicht die Hinweise: Ein Fehler mit Down steht dort
      // als Down-Ursache, die Kachel saehe sonst "keine Fehler" neben einer A.
      const fehler = liste(bereich.fehler).filter((f) => istObjekt(f) && text(f.ei_name) && istZahl(f.n));
      const teile = fehler.slice(0, 2).map((f) => `${App.esc(text(m.kurz[f.ei_name]) || text(m.name[f.ei_name]) || f.ei_name)} ${App.zahl(f.n)}×`);
      // 0 Punkte trotz Treffer heisst: nur freie Treffer ohne Folge.
      const frei = teile.length && istObjekt(bereich.note) && bereich.note.wert === 0 ? ` · ${th("kachel.mechaniken.frei")}` : "";
      return { halb: teile.length ? teile.join(", ") + frei : th("kachel.mechaniken.keine") };
    }
    if (bereich.bereich === "boons") {
      const boon = boonDerNote(bereich);
      const note = istObjekt(bereich.note) ? bereich.note : {};
      const halb = th(boon ? "kachel.boons.halb" : "kachel.boons.halb_beide", { boon: boon ? App.t(`kampf.boon_art.${boon}`) : "", gruppe: istZahl(werte.gruppe) ? werte.gruppe : "–" });
      return { halb, mini: istZahl(note.wert) ? Grafik.inlineBalken(note.wert, Grafik.boonHoechst(note),{ stellen: 1, nachsatz: App.t("einheit.prozent") }) : "" };
    }
    const v = d.vergleich || {};
    if (!schadenOk(v)) return { halb: App.esc(satzText(bereich.satz)) };
    // Hauptangabe im Massstab der Note: Prozent der Wingman-Mitte; wird mit dem staerkeren Block der Spec verglichen,
    // nennt sie ihn. Zu lange tot: der Satz aus der Zusammenfassung.
    const prozent = Darstellung.prozent((v.ich / v.median) * 100);
    const bezug = v.bezug_anders === true && ["power", "condi"].includes(v.bezug_block) ? v.bezug_block : null;
    const halb = v.zu_lange_tot === true ? App.esc(satzText(bereich.satz))
      : bezug ? th(`kachel.schaden.halb_bezug.${bezug}`, { prozent, spez: text(v.spez) }) : th("kachel.schaden.halb", { prozent });
    // Bestwert immer direkt unter dem Balken; die naechste Note als DPS nur unter S.
    const grenzen = liste(v.grenzen_dps).filter((g) => istObjekt(g) && istZahl(g.ab_dps));
    const ziel = v.naechste ? grenzen.find((g) => g.stufe === v.naechste.stufe) : null;
    const s = grenzen.find((g) => g.stufe === "S");
    const grenze = istObjekt(v.note) && ziel && istZahl(v.naechste.fehlt_dps)
      ? th("kachel.schaden.naechste", { stufe: App.esc(ziel.stufe), fehlt: App.zahl(v.naechste.fehlt_dps) }) : "";
    const best = th(v.ich < v.bestwert ? "kachel.schaden.best_fehlt" : "kachel.schaden.best", { best: App.zahl(v.bestwert), fehlt: App.zahl(v.bestwert - v.ich) });
    const zeile = (html, art) => (html ? `<span class="klein ks-zeile ${art}">${html}</span>` : "");
    const ziele = zielText(d.bericht.wingman_ziele);
    const nachsatz = ziele ? t("kachel.schaden.auf", { ziele }) : t("kachel.schaden.auf_boss");
    const spur = Grafik.inlineBalken(v.ich, v.bestwert, { nachsatz, mitte: v.median, mitteText: t("kachel.schaden.mitte"), sAb: s ? s.ab_dps : null });
    // Wingman als Quelle nennen, wo seine Werte stehen (Abmachung mit dem Betreiber).
    return { halb, mini: spur + zeile(best, "ks-best") + zeile(grenze, "ks-grenze") + zeile(th("schaden.quelle"), "ks-quelle") };
  }

  /** Ziele, auf die Wingman zaehlt ("Samarog und Guldhem"); mehr als drei: "Vale Guardian und 3 Begleiter". */
  function zielText(namen) {
    const n = (Array.isArray(namen) ? namen : []).map((x) => text(x)).filter(Boolean);
    if (n.length > 3) return t("kachel.schaden.begleiter", { boss: n[0], n: n.length - 1 });
    return n.length > 1 ? t("kachel.schaden.und", { liste: n.slice(0, -1).join(", "), letztes: n[n.length - 1] }) : n[0] || "";
  }

  /** Vergleich mit Wingman, mit dem die Schaden-Kachel rechnen kann (Mitte und Bestwert ueber 0). */
  const schadenOk = (v) => v.status === "ok" && [v.ich, v.median, v.bestwert].every(istZahl) && v.median > 0 && v.bestwert > 0;

  /** Erklaerung hinter dem "?" am Titel: woran gemessen wird; bei Boons mit der S-Grenze dieses Bosses. */
  function kachelErklaerung(bereich, d) {
    if (bereich.bereich === "schaden") {
      // Was Wingman ist, woran gemessen wird, die Mitte als Zahl, warum mit dem anderen Block verglichen wird und
      // warum oben bei "Dein DPS" eine andere Zahl steht (Wingman zaehlt nur Boss und feste Begleiter ab dem
      // Bosskampf).
      const v = istObjekt(d.vergleich) ? d.vergleich : {};
      const ok = schadenOk(v);
      const teile = [t("kachel.schaden.wingman"), t("kachel.schaden.erklaerung")];
      if (ok) teile.push(t("kachel.schaden.mitte_zahl", { mitte: App.zahl(v.median) }));
      if (ok && v.bezug_anders === true && ["power", "condi"].includes(v.bezug_block)) teile.push(t(`kachel.schaden.bezug_grund.${v.bezug_block}`));
      if (ok && istZahl(v.ich_gesamt) && Math.abs(v.ich_gesamt - v.ich) >= 1) teile.push(t("kachel.schaden.nur_boss"));
      return teile.join(" ");
    }
    if (bereich.bereich !== "boons") return t(`kachel.${bereich.bereich}.erklaerung`);
    const boon = boonDerNote(bereich);
    const note = istObjekt(bereich.note) ? bereich.note : {};
    return t(istZahl(note.s_ab) ? "kachel.boons.erklaerung" : "kachel.boons.erklaerung_ohne", {
      boon: boon ? App.t(`kampf.boon_art.${boon}`) : t("kachel.boons.titel"), s_ab: istZahl(note.s_ab) ? App.zahl(note.s_ab) : "",
    });
  }

  /** Drei Kacheln (K-A): grosser Buchstabe, Bereich mit "?", Halbsatz und Wert. Ohne Note ein Strich statt Buchstabe. */
  function noten(d, ich, m) {
    const bereiche = liste(d.bereiche).filter((x) => REIHE.includes(x.bereich)).sort((x, y) => REIHE.indexOf(x.bereich) - REIHE.indexOf(y.bereich));
    if (!bereiche.length) return "";
    const kacheln = bereiche.map((x) => {
      const { halb, mini = "" } = kachelInhalt(d, ich, x, m);
      return `<div class="ks-kachel" data-bereich="${App.esc(x.bereich)}">${Grafik.abzeichen(istObjekt(x.note) ? x.note : null, { kurz: true, gross: true })}
        <div class="ks-kachel-text"><span class="ks-bereich">${Grafik.erklaert(t(`kachel.${x.bereich}.titel`), kachelErklaerung(x, d))}</span>
        <span class="ks-halb">${halb}</span>${mini}</div></div>`;
    }).join("");
    return `<div class="ks-noten-kopf">${th("kopf.noten")} <span class="leise">${th("kopf.noten_skala")}</span></div><div class="ks-noten">${kacheln}</div>`;
  }

  /* ---------------------------------------------------------------- Tipp */

  /** Der Hinweis zum wichtigsten Tipp: derselbe Mechanikname mit Ausweich-Text, sonst -1. */
  function tippHinweis(s, hinweise) {
    const name = s && istObjekt(s.werte) ? text(s.werte.name) : "";
    if (!name) return -1;
    return hinweise.findIndex((h) => istObjekt(h.werte) && text(h.werte.name) === name && text(h.werte.ausweichen) && text(h.ei_name));
  }

  /** Erster Satz eines Katalogtexts; der Rest steht im Guide. */
  const ersterSatz = (s) => text(s).split(/(?<=[.!?])\s/)[0];

  /**
   * Wichtigster Tipp in zwei Du-Saetzen: erst was zu tun ist, dann was passiert ist. Der Mechanikname fuehrt in den
   * Guide; ohne Mechanik bleibt der Satz aus Python.
   */
  function tipp(d, m) {
    const hinweise = liste(d.hinweise);
    const s = liste(d.kopf).find((x) => text(x.schluessel).startsWith("kopf.wichtig_") && x.schluessel !== "kopf.wichtig_nichts");
    if (!s) return "";
    const nr = tippHinweis(s, hinweise);
    // Titel nach der Mechanik-Note: Downs und Fehler unter S sind das "Naechste Ziel"; bei S waren es nur folgenlose
    // Treffer, dann "Tipp fuers naechste Mal". Tipps ohne Mechanik (Essen, Boons) bleiben "Tipp".
    const mech = liste(d.bereiche).find((x) => x.bereich === "mechaniken");
    const sNote = istObjekt(mech && mech.note) && mech.note.stufe === "S";
    const titel = s.schluessel === "kopf.wichtig_down" || (s.schluessel === "kopf.wichtig_fehler" && !sNote) ? "tipp.titel_ziel"
      : s.schluessel === "kopf.wichtig_fehler" ? "tipp.titel_naechstes_mal" : "tipp.titel";
    let inhalt = App.esc(satzText(s));
    if (nr >= 0) {
      const h = hinweise[nr];
      const n = istZahl(s.werte.n) ? s.werte.n : 1;
      const was = th(Darstellung.jeZahl(s.schluessel === "kopf.wichtig_down" ? "tipp.down" : "tipp.fehler", n), { boss: text(d.kampf.boss_name), n: App.zahl(n), name: PLATZ });
      inhalt = `${App.esc(ersterSatz(h.werte.ausweichen))} ${was.replace(PLATZ, mechanik(m, text(h.ei_name)))}`;
    }
    return `<div class="ks-tipp"><b>${th(titel)}</b><span>${inhalt}</span></div>`;
  }

  /* ---------------------------------------------------------------- Karte */

  /** Boons aller Gruppen mit `Grafik.boonRaster`, die eigene zuerst. */
  function boons(b, ich) {
    const titel = Grafik.erklaert(t("boons.titel"), t("boons.erklaerung"));
    return `<div class="ks-boons"><div class="ks-unter">${titel}</div>${Grafik.boonRaster(b.gruppen, { ichGruppe: ich && istZahl(ich.gruppe) ? ich.gruppe : null })}</div>`;
  }

  // Rangfolge der Stufen, schwaechste zuletzt; "schwaechste Note" eines Mitspielers ist die mit dem hoechsten Index.
  const RANG = ["S", "A", "B", "C", "D"];

  /** Schwaechste Note eines Spielers aus allen Bereichen; null, wenn er keine hat. */
  function schwaechste(s) {
    const alle = Object.values(istObjekt(s.noten) ? s.noten : {}).filter((n) => istObjekt(n) && RANG.includes(n.stufe));
    return alle.reduce((a, n) => (!a || RANG.indexOf(n.stufe) > RANG.indexOf(a.stufe) ? n : a), null);
  }

  /**
   * Was ein Spieler fuer seine Rolle leistet: bei Supports (Boon, Hybrid, Heiler) die Abgabe ihres Boons, sonst
   * Schaden auf den Boss. Ein Heiler ohne erkannten Boon zeigt den Boon, den er am meisten gab (Scourge: Alacrity 48
   * %).
   */
  function leistung(s, besteDps) {
    const abgabe = (b) => (istObjekt(s.abgabe) && istZahl(s.abgabe[b]) ? s.abgabe[b] : 0);
    const support = s.rolle !== "dps";
    const meist = ["quickness", "alacrity"].filter((b) => abgabe(b) >= 1).sort((x, y) => abgabe(y) - abgabe(x))[0] || null;
    const boon = ["quickness", "alacrity"].includes(s.boons) ? s.boons : support ? meist : null;
    const wert = boon ? abgabe(boon) : null;
    if (boon) {
      return `<span class="ks-gl-was">${th("gruppe.gibt", { boon: App.t(`kampf.boon_art.${boon}`) })}</span>${Grafik.inlineBalken(wert, 100, { nachsatz: App.t("einheit.prozent") })}`;
    }
    if (!istZahl(s.boss_dps)) return `<span class="grau">–</span>`;
    return `<span class="ks-gl-was">${th("kachel.dps")}</span>${Grafik.inlineBalken(s.boss_dps, besteDps)}`;
  }

  /**
   * Karte "Deine Gruppe": je Spieler deiner Untergruppe Note, Name, Rolle und Klasse und ein Balken fuer die
   * Rollenleistung. Die Namen sind die der Squad-Tabelle; die Spiegelansicht ersetzt sie dort wie hier.
   */
  function gruppe(b, ich) {
    if (!ich || !istZahl(ich.gruppe)) return "";
    const spieler = liste(b.spieler).filter((s) => s.gruppe === ich.gruppe);
    if (spieler.length < 2) return "";
    const besteDps = Math.max(1, ...liste(b.spieler).map((s) => (istZahl(s.boss_dps) ? s.boss_dps : 0)));
    const zeilen = spieler.map((s) => {
      const du = s.nr === ich.nr ? ` <span class="pill akzent klein">${App.th("kampf.du")}</span>` : "";
      return `<li class="ks-gl-zeile${s.nr === ich.nr ? " ich" : ""}">${Grafik.abzeichen(schwaechste(s), { kurz: true })}
        <div class="ks-gl-wer"><b>${App.esc(text(s.name))}</b>${du}<span class="leise">${rolleHtml(s)} · ${App.esc(text(s.spez))}</span></div>
        <div class="ks-gl-leistung">${leistung(s, besteDps)}</div></li>`;
    }).join("");
    const kopf = `<div class="ks-gl-kopf"><span>${Grafik.erklaert(t("gruppe.note"), t("gruppe.note_satz"))}</span><span></span>
      <span>${Grafik.erklaert(t("gruppe.beitrag"), t("gruppe.beitrag_satz"))}</span></div>`;
    return `<div class="ks-gruppe"><div class="ks-unter">${th("gruppe.titel", { n: App.zahl(ich.gruppe) })}</div>${kopf}<ol class="ks-gl">${zeilen}</ol></div>`;
  }

  /**
   * Die Kopfkarte. Ohne eigene Figur (nicht dabei oder noch nicht gewaehlt) bleiben Ergebnis, Satz aus Python und
   * Boons; Rolle und Noten gibt es erst mit Figur.
   */
  function karte(d, ich) {
    const m = mechanikNamen(d);
    const ohne = ich ? "" : liste(d.kopf).filter((s) => ["kopf.ohne_mich", "kopf.wer_unklar"].includes(s.schluessel)).map((s) => `<p class="ks-satz">${App.esc(satzText(s))}</p>`).join("");
    const inhalt = `${ich ? rolle(d, ich) : ""}${kennzahlen(d, ich)}${ohne}
      ${ich ? noten(d, ich, m) : ""}${tipp(d, m)}${boons(d.bericht, ich)}${gruppe(d.bericht, ich)}`;
    const vorlaeufig = inhalt.includes('class="vorlaeufig-zeichen"')
      ? `<p class="klein ks-legende"><b aria-hidden="true">${Grafik.ZEICHEN.vorlaeufig}</b> ${th("kopf.vorlaeufig_legende")}</p>` : "";
    return `<section class="karte anim kopf-karte">${inhalt}${vorlaeufig}</section>`;
  }

  return { karte, werteZeigen, satzText, mechanikNamen, mechanik, spielerName, downsTode, rolleName, rolleHtml };
})();

/* Auswertung eines Kampfes, Unterseite von "Kaempfe". Alle Daten kommen aus einem Aufruf (`kampf_bewertung`); nur
   Klicks rufen die Api. Jeder Wert aus den Daten geht durch App.esc oder App.th. */

(() => {
  const { istZahl, istObjekt, liste, text, STUFEN, BOONS } = Grafik;
  const { werteZeigen, satzText, mechanikNamen, mechanik, rolleHtml } = KampfKopf;
  const Z = Grafik.ZEICHEN;
  const th = (schluessel, werte) => App.th(`bewertung.${schluessel}`, werte);
  const satz = (s) => App.esc(satzText(s));
  // Mechaniken in "Was trifft uns am meisten?", bevor die selteneren aufklappen: ein Kampf braucht weniger als ein
  // ganzer Abend, und die Textmenge der Seite soll begrenzt bleiben.
  const MECHANIKEN = 3;
  // Platzhalter fuer den Namen; App.esc laesst ihn stehen, danach ersetzt ihn das Markup mit "?".
  const NAME_PLATZ = "\u0000";

  /**
   * Satz mit "?" direkt hinter dem Mechaniknamen. Kommt der Name im Satz nicht vor, steht "Was ist das?" dahinter.
   */
  function satzErklaert(s, was, eiName) {
    const name = s && s.werte ? text(s.werte.name) : "";
    const erklaerung = eiName ? text(was[eiName]) : "";
    if (name && erklaerung) {
      const roh = App.esc(App.t(`bewertung.${text(s.schluessel)}`, { ...werteZeigen(s.werte), name: NAME_PLATZ }));
      if (roh.includes(NAME_PLATZ)) return roh.replace(NAME_PLATZ, Grafik.erklaert(name, erklaerung));
    }
    return erklaerung ? `${satz(s)} <span class="klein ks-was">${Grafik.erklaert(App.t("bewertung.hinweis.was_ist"), erklaerung)}</span>` : satz(s);
  }

  /** Zugeklappter Block; nach dem Nachladen stellt `zeichnen` den vorigen Zustand wieder her. */
  function aufklapp(id, titel, inhalt, offen) {
    return `<details class="aufklapp" data-id="${id}"${offen ? " open" : ""}><summary>${titel}</summary><div class="aufklapp-inhalt">${inhalt}</div></details>`;
  }

  /* ---------------------------------------------------------------- Fuer Raid-Leads */

  /** Ursache einer Episode: Mechanik mit deutschem Namen und Guide-Link, sonst Treffer oder "Ursache unklar". */
  function ursacheHtml(e, m) {
    const u = e.ursache || {};
    if (u.art === "mechanik" && text(u.ei_name)) return mechanik(m, text(u.ei_name));
    const kurz = Grafik.ursache(u, m.kurz);
    // Treffer ohne Katalogeintrag tragen den englischen Namen aus dem Spiel; das "?" sagt es.
    const englisch = kurz.englisch ? Grafik.frage(App.t("bewertung.lead.englisch", { name: kurz.kurz }), App.t("bewertung.lead.englisch_satz")) : "";
    return `<span class="leise">${App.esc(kurz.unsicher ? App.t("grafik.zeit.legende_unsicher") : kurz.kurz)}</span>${englisch}`;
  }

  /**
   * Die drei Fehler-Grafiken: was trifft uns am meisten, wann lag jemand am Boden, wer hat was abbekommen. Die
   * Kaertchen sind zugeklappt, sonst sprengten sie die Textmenge der Seite.
   */
  function fehlerKarten(d, m) {
    const bild = FehlerBild.ausBericht(d.bericht, m.kurz, m.nur_cm, m.was);
    const treffer = FehlerBild.treffer(bild, { name: (x) => mechanik(m, x.schluessel), zeilen: MECHANIKEN });
    return `<section class="karte anim fb-treffer-karte">${treffer}</section>
      <section class="karte anim fb-zeit-karte">${FehlerBild.zeitleiste(bild, { ursache: (e) => ursacheHtml(e, m) })}</section>
      <section class="karte anim fb-spieler-karte">${FehlerBild.spieler(bild, { id: "kampf-mechaniken", zugeklappt: true })}</section>`;
  }

  /* ---------------------------------------------------------------- Squad */

  /** Bezugsgruppe einer Boon-Abgabe: Untergruppe oder ganze Squad. */
  function bezug(s, boon) {
    return s.abgabe_bezug && s.abgabe_bezug[boon] === "squad" ? "squad" : "gruppe";
  }

  /** Abgegebene Boons eines Spielers (Prozent der Kampfzeit fuer seine Gruppe); unter 1 % fehlt der Boon. */
  function abgabeZelle(s) {
    const werte = BOONS.map((boon) => [boon, s.abgabe && istZahl(s.abgabe[boon]) ? s.abgabe[boon] : 0]).filter(([, w]) => w >= 1);
    if (!werte.length) return `<td class="r grau" data-wert="0">–</td>`;
    const zeilen = werte.map(([boon, w]) => {
      const titel = th("squad.abgabe", { boon: App.t(`kampf.boon_art.${boon}`), prozent: App.zahl(w), bezug: App.t(`bewertung.squad.bezug.${bezug(s, boon)}`) });
      return `<div class="abgabe-zeile" title="${titel}"><span class="abgabe-boon">${App.th(`kampf.boon_art.${boon}`)}</span>${Grafik.inlineBalken(w, 100, { nachsatz: App.t("einheit.prozent") })}</div>`;
    }).join("");
    return `<td class="r" data-wert="${werte.reduce((n, [, w]) => n + w, 0)}">${zeilen}</td>`;
  }

  /**
   * Downs und Tode eines Spielers als Zeichen mit Zahl; was nicht zaehlt, in Klammern. Die Ursachen klappen auf,
   * damit die Zeile kurz bleibt.
   */
  function todZelle(episoden, m) {
    if (!episoden.length) return `<td class="r grau" data-wert="0">–</td>`;
    const zaehlt = episoden.filter((e) => e.zaehlt === true);
    const grau = episoden.filter((e) => e.zaehlt !== true);
    const anzahl = (eps, art) => eps.filter((e) => e.art === art).length;
    const downs = anzahl(zaehlt, "down"), tode = anzahl(zaehlt, "tod");
    const grauText = [anzahl(grau, "down") ? `${Z.down}${anzahl(grau, "down")}` : "", anzahl(grau, "tod") ? `${Z.tod}${anzahl(grau, "tod")}` : ""].filter(Boolean).join(" ");
    const zeichen = `${downs ? `<span class="tz down"><b aria-hidden="true">${Z.down}</b>${downs}</span>` : ""}${tode ? `<span class="tz tod"><b aria-hidden="true">${Z.tod}</b>${tode}</span>` : ""}`
      + `${grau.length ? `<span class="tz grau" title="${th("squad.folge")}"><span aria-hidden="true">(${grauText})</span></span>` : ""}`;
    const sr = `<span class="grafik-sr">${App.esc(Darstellung.downsTodeText(downs, tode))}</span>`;
    const ursachen = [...new Set(zaehlt.map((e) => ursacheHtml(e, m)))];
    const inhalt = ursachen.length
      ? `<details class="tz-mehr"><summary>${zeichen}</summary><div class="klein tz-ursache">${ursachen.join(", ")}</div></details>`
      : `<div class="tz-zeile">${zeichen}</div>`;
    return `<td class="r tod-zelle" data-wert="${tode * 100 + downs}">${sr}${inhalt}</td>`;
  }

  /**
   * Spez, Rolle und Gruppe unter dem Namen. Im Spiegel einer Hilfesitzung fehlen Spez und Rolle von Mitspielern: dann
   * steht nur die Gruppe da, statt einer geratenen Rolle.
   */
  function unterzeile(s) {
    const gruppe = th("squad.gruppe", { n: istZahl(s.gruppe) ? s.gruppe : "–" });
    const teile = s.spez || s.rolle || s.massstab ? [App.esc(text(s.spez)), rolleHtml(s)] : [];
    return [...teile.filter(Boolean), gruppe].join(" · ");
  }

  /**
   * Squad kompakt: eine Zeile je Spieler, nach Gruppe sortiert; Spez, geschaetzte Rolle und Gruppe unter dem Namen (keine
   * eigene Spalte, damit die Tabelle ins kleine Fenster passt), dazu Downs/Tode, Schaden und Boons.
   */
  function squadKarte(b, m) {
    const spieler = liste(b.spieler);
    const maxDps = Math.max(1, ...spieler.map((s) => (istZahl(s.boss_dps) ? s.boss_dps : 0)));
    const reihen = [...spieler].sort((x, y) => (x.gruppe || 0) - (y.gruppe || 0) || (y.boss_dps || 0) - (x.boss_dps || 0));
    const episoden = liste(b.episoden);
    // Erste Zeile jeder Gruppe bekommt eine Trennlinie mit "Gruppe n"; nur solange nach Gruppe sortiert ist, sonst
    // blendet coach.css sie aus.
    const zeilen = reihen.map((s, i) => {
      const start = i === 0 || reihen[i - 1].gruppe !== s.gruppe;
      const klassen = [s.ich === true ? "ich" : "", start ? "gruppe-start" : ""].filter(Boolean).join(" ");
      const titel = start ? ` data-gruppe-titel="${th("squad.gruppe", { n: istZahl(s.gruppe) ? s.gruppe : "–" })}"` : "";
      return `<tr class="${klassen}">
      <td data-wert="${App.esc(text(s.name))}"${titel}><div class="spieler-name">${App.esc(text(s.name))}${s.ich === true ? ` <span class="pill akzent">${App.th("kampf.du")}</span>` : ""}</div>
        <div class="klein spieler-unter">${unterzeile(s)}</div></td>
      ${todZelle(episoden.filter((e) => e.nr === s.nr), m)}
      <td class="r" data-wert="${istZahl(s.boss_dps) ? s.boss_dps : 0}">${Grafik.inlineBalken(s.boss_dps, maxDps)}</td>
      ${abgabeZelle(s)}</tr>`;
    }).join("");
    return `<section class="karte anim squad-karte">
      <div class="karte-titel"><span>${App.begriff("squad", App.t("bewertung.squad.titel"))}</span><span class="pill grau">${App.begriff("rolle_geschaetzt", App.t("kampf.squad_hinweis"), true)}</span></div>
      <div class="quer"><table class="tabelle dicht squad kampf-squad" data-sortierbar="kampf-squad"><thead><tr>
        <th data-sort="text">${th("squad.spalte_spieler")}</th>
        <th class="r" data-sort="zahl">${App.begriff("down", App.t("bewertung.squad.spalte_tod"), true, true)}</th>
        <th class="r" data-sort="zahl">${App.begriff("boss_dps", App.t("bewertung.squad.spalte_dps"), false, true)}</th>
        <th class="r" data-sort="zahl">${App.begriff("boon", App.t("bewertung.squad.spalte_boons"), true, true)}</th>
      </tr></thead><tbody>${zeilen}</tbody></table></div></section>`;
  }

  /* ---------------------------------------------------------------- Zugeklappt: Schaden und Hinweise */

  /**
   * Dein Schaden gegen den Wingman-Bestwert: Satz, naechste Notengrenze, Warnungen, Zahlen und Bullet-Chart. Die Note
   * steht oben in der Kachel; hier stehen die Details fuer Schadensspieler.
   */
  function schadenBlock(v, ich, modus) {
    const ok = v.status === "ok" && [v.ich, v.median, v.bestwert].every(istZahl) && v.median > 0 && v.bestwert > 0;
    const eigen = istZahl(v.ich) ? v.ich : ich && istZahl(ich.boss_dps) ? ich.boss_dps : null;
    // Bei einem Wipe ist der Vergleich nur grob (Wingman zaehlt Kills): der Satz sagt das "grob" selbst. Prozent der
    // Wingman-Mitte wie die Note und die Kachel oben.
    const grob = v.grob === true;
    const hauptsatz = ok
      ? th(grob ? "schaden.satz_grob" : "schaden.satz", { prozent: Darstellung.prozent((v.ich / v.median) * 100), spez: text(v.spez), du: App.zahl(v.ich), mitte: App.zahl(v.median) })
      : istZahl(eigen) ? th("schaden.satz_ohne", { du: App.zahl(eigen) }) : "";
    const naechste = ok && v.naechste && STUFEN.includes(v.naechste.stufe) && istZahl(v.naechste.fehlt_dps)
      ? `<p class="ks-satz">${th("schaden.naechste", { stufe: v.naechste.stufe, dps: App.zahl(v.naechste.fehlt_dps) })}</p>` : "";
    const warnung = (schluessel) => `<p class="klein ks-quelle">${Z.unsicher} ${th(schluessel)}</p>`;
    // Wingman zaehlt nur Boss und feste Begleiter ab dem Bosskampf (Samarog, Deimos): dann steht "Dein DPS" (alle Ziele des
    // Kampfes) darunter.
    const gesamt = ok && istZahl(v.ich_gesamt) && Math.abs(v.ich_gesamt - v.ich) >= 1
      ? `<p class="klein ks-quelle">${th("schaden.gesamt", { gesamt: App.zahl(v.ich_gesamt) })}</p>` : "";
    const stufen = liste(v.grenzen_dps).filter((g) => STUFEN.includes(g.stufe) && istZahl(g.ab_dps));
    const grenzen = ok && stufen.length ? `<p class="klein ks-grenzen">${App.begriff("gr_noten", App.t("bewertung.schaden.grenzen"), false, true)}: ${App.esc(stufen.map((g) => App.t("bewertung.schaden.grenze", { stufe: g.stufe, dps: App.zahl(g.ab_dps) })).join(" · "))}</p>` : "";
    // Wingman wird als Quelle genannt, wo seine Werte stehen.
    const quelle = ok ? `<p class="klein ks-quelle">${th("schaden.quelle")}</p>` : "";
    const zahlen = ok ? `<div class="ks-eins">
        <div><div class="label">${App.begriff("boss_dps", App.t("bewertung.schaden.du"), false, true)}</div><div class="ks-zahl akzent mono">${App.zahl(eigen)}</div></div>
        <div><div class="label">${App.begriff("gr_bestwert", App.t("bewertung.schaden.bester", { spez: text(v.spez) }), false, true)}</div><div class="ks-zahl mono">${App.zahl(v.bestwert)}</div></div>
      </div>` : "";
    return `<div class="ks-schaden">${hauptsatz ? `<p class="ks-satz ks-schaden-satz">${hauptsatz}</p>` : ""}${naechste}
      ${grob ? warnung("schaden.grob") : ""}${ok && v.ich > v.bestwert ? warnung("schaden.ueber_best") : ""}${zahlen}${gesamt}
      ${Grafik.bullet(v, { zahl: false, modus })}${grenzen}${quelle}</div>`;
  }

  const HINWEIS_ZEICHEN = { mechanik: Z.down, treffer: Z.tod, unbekannt: Z.unsicher, fehler: Z.weit, verbrauch: Z.weit, grau: Z.keine, gut: Z.erreicht };

  function hinweisZeile(h, nr, versteckt, m) {
    const art = Object.hasOwn(HINWEIS_ZEICHEN, h.art) ? h.art : "grau";
    const werte = h.werte || {};
    const ausweichen = text(werte.ausweichen);
    const guide = text(h.ei_name) ? Darstellung.guideLink(m.guide[text(h.ei_name)]) : "";
    const vorlaeufig = werte.vorlaeufig === true
      ? ` <span class="pill grau" title="${App.th("grafik.note.vorlaeufig_titel")}">${Z.unsicher} ${App.th("grafik.note.vorlaeufig")}</span>` : "";
    // Die ganze Zeile reagiert: mit Zeitpunkt markiert sie ihn, ein Gruppenthema springt zu den Mechaniken aller Spieler.
    const ziel = istZahl(h.zeit_ms)
      ? `<button type="button" class="text-link hw-ziel" data-zeit-ms="${Math.round(h.zeit_ms)}" aria-label="${th("hinweis.zeigen", { zeit: Darstellung.dauer(h.zeit_ms) })}">${Darstellung.dauer(h.zeit_ms)} <span aria-hidden="true">›</span></button>`
      : text(h.schluessel).startsWith("hinweis.gruppenthema")
        ? `<button type="button" class="text-link hw-ziel" data-aktion="zu-mechaniken">${th("hinweis.zu_mechaniken")} <span aria-hidden="true">›</span></button>` : "";
    return `<li class="hinweis hw-${art}${werte.vorlaeufig === true ? " unsicher" : ""}${ziel ? " klickbar" : ""}${versteckt ? " mehr-extra" : ""}" data-nr="${nr}"${versteckt ? " hidden" : ""}>
      <span class="hw-zeichen" aria-hidden="true">${HINWEIS_ZEICHEN[art]}</span>
      <div class="hw-text"><div>${satzErklaert(h, m.was, h.ei_name)}${vorlaeufig}</div>${ausweichen ? `<div class="hw-ausweichen">${th("hinweis.ausweichen", { text: ausweichen })}</div>` : ""}${guide ? `<div>${guide}</div>` : ""}</div>${ziel}</li>`;
  }

  /** Zugeklappte Bloecke: Schaden-Details (nur Schadensrolle) und deine Hinweise; ohne beides keine Karte. */
  function detailKarte(d, ich, m) {
    const hinweise = liste(d.hinweise);
    // Ohne Zahl aus der Konfig stehen alle Hinweise offen.
    const offen = istZahl(d.hinweise_offen) ? d.hinweise_offen : hinweise.length;
    const schaden = liste(d.bereiche).some((x) => x.bereich === "schaden")
      ? aufklapp("schaden", App.begriff("wingman", App.t("bewertung.schaden.titel"), false, true), schadenBlock(d.vergleich || {}, ich, d.kampf.modus), false) : "";
    const liste_ = hinweise.length ? `<p class="klein">${th("hinweis.unter")}</p><div data-mehr-bereich><ul class="hinweise">${hinweise.map((h, i) => hinweisZeile(h, i, i >= offen, m)).join("")}</ul>
      ${hinweise.length > offen ? Grafik.mehrKnopf(hinweise.length) : ""}</div>` : "";
    if (!schaden && !liste_) return "";
    return `<section class="karte anim detail-karte">${schaden}${liste_ ? aufklapp("hinweise", th("hinweis.titel"), liste_, false) : ""}</section>`;
  }

  /* ---------------------------------------------------------------- Figur waehlen */

  /**
   * "Wer bist du in diesem Log?": ohne eindeutige Zuordnung immer offen, nach eigener Wahl hinter "Andere Figur
   * waehlen". Knoepfe nur fuer Figuren aus `perspektive.auswahl`.
   */
  function ichKarte(d, ich) {
    const roh = d.perspektive && d.perspektive.auswahl;
    const auswahl = Array.isArray(roh) ? roh.filter(istZahl) : []; // liste() nimmt nur Objekte
    const spieler = liste(d.bericht.spieler).filter((s) => auswahl.includes(s.nr));
    const offen = !ich && spieler.length > 0;
    if (!offen && !(d.perspektive && d.perspektive.quelle === "gewaehlt")) return "";
    const alle = offen ? spieler : liste(d.bericht.spieler);
    const knoepfe = alle.map((s) => `<button type="button" class="knopf${s.ich === true ? " akzent" : ""}" data-ich="${App.esc(s.nr)}">${th("ich.knopf", {
      name: text(s.name), spez: text(s.spez), gruppe: istZahl(s.gruppe) ? s.gruppe : "–",
    })}</button>`).join("");
    return `<section class="karte anim ich-karte"${offen ? "" : " hidden"}>
      <div class="karte-titel"><span>${th("ich.titel")}</span></div>
      <p class="klein">${th("ich.text")}</p>
      <div class="knoepfe">${knoepfe}</div><p class="klein ich-meldung" role="status"></p></section>`;
  }

  /* ---------------------------------------------------------------- Tipps zur Schadensverbesserung (Opt-in) */

  function grundZeile(g) {
    const art = ["abbrueche", "zeit_tot", "zeit_down", "weit_weg", "phase", "eroeffnung"].includes(g.art) ? g.art : null;
    if (!art) return "";
    const zahl = (wert) => (!istZahl(wert) ? "–" : g.einheit === "ms" ? Darstellung.dauer(wert) : App.zahl(wert));
    return `<li>${th(art === "abbrueche" ? Darstellung.jeZahl(`tipps.grund.${art}`, g.wert) : `tipps.grund.${art}`, { wert: zahl(g.wert), vergleich: zahl(g.vergleich), phase: text(g.phase) })}</li>`;
  }

  function waffenText(saetze) {
    const s = Array.isArray(saetze) ? saetze.filter(Array.isArray).map((satzListe) => satzListe.map(text).filter(Boolean).join(" + ")).filter(Boolean) : [];
    return s.length ? App.esc(s.join(" / ")) : th("tipps.waffen_leer");
  }

  // Nur eingebettete Bilder aus Python, nie eine Adresse.
  const BILD = /^data:image\/png;base64,[A-Za-z0-9+/=]+$/;

  /** Eingebettetes Symbol einer Fertigkeit oder null. */
  function symbolVon(rot, symbole, id) {
    const skill = rot && rot.skills && Object.hasOwn(rot.skills, String(id)) ? rot.skills[String(id)] : null;
    const bild = skill && typeof skill.symbol === "string" && Object.hasOwn(symbole, skill.symbol) ? symbole[skill.symbol] : null;
    return typeof bild === "string" && BILD.test(bild) ? bild : null;
  }

  function waffenBlock(t, d) {
    const top = t.top;
    const symbole = d.symbole && typeof d.symbole === "object" ? d.symbole : {};
    const topRot = d.rotation ? d.rotation.top : null;
    const skills = top ? liste(top.skills).map((s) => {
      const bild = symbolVon(topRot, symbole, s.id);
      return `<li>${bild ? `<img class="skill-bild" src="${App.esc(bild)}" alt="">` : ""}<span>${App.esc(text(s.name))}</span></li>`;
    }).join("") : "";
    const sc = t.snowcrows === true ? "tipps.snowcrows" : "tipps.snowcrows_uebersicht";
    return `<div class="tp-waffen">
        <div><div class="label">${th("tipps.deine_waffen")}</div><div>${waffenText(t.eigene_waffen)}</div></div>
        ${top ? `<div><div class="label">${th("tipps.seine_waffen")}</div><div>${waffenText(top.waffen)}</div></div>` : ""}
      </div>
      ${skills ? `<div class="label tp-abstand">${th("tipps.skills_titel")}</div><ul class="tp-skills">${skills}</ul>` : ""}
      <div class="knoepfe tp-abstand"><button type="button" class="knopf" data-aktion="snowcrows">${th(sc)} <span aria-hidden="true">↗</span></button></div>
      <p class="klein">${th("tipps.snowcrows_hinweis")}</p><p class="klein tp-meldung" role="status"></p>`;
  }

  /**
   * Warum das Log des Besten fehlt, so genau wie die Daten es sagen: Wingman aus oder nicht erreichbar, kein
   * Vergleich mit Grund, Spieler nicht eindeutig, oder Wingman nennt kein Log.
   */
  function ohneTopText(t) {
    let detail;
    const topGruende = ["kein_link", "anderer_block", "nicht_eindeutig", "top_fehlt", "nicht_erreichbar"];
    if (topGruende.includes(t.top_grund)) detail = th(`tipps.top_grund.${t.top_grund}`);
    else if (t.status === "aus") detail = th("tipps.ohne_top_aus");
    else if (t.status === "nicht_erreichbar") detail = th("tipps.ohne_top_netz");
    else if (t.grund === "top_unklar") detail = th("tipps.ohne_top_unklar");
    else if (t.status !== "ok" && Grafik.VERGLEICH_GRUENDE.includes(t.grund)) detail = App.th(`grafik.bullet.grund.${t.grund}`);
    else detail = th("tipps.ohne_top_link");
    // Ist der Vergleich aus, wurde gar kein Referenzlog gesucht; "kein passendes" waere dann falsch.
    const titel = t.status === "aus" ? "" : `<b>${th("tipps.ohne_top")}</b> `;
    return `<p class="klein tp-stand">${Z.unsicher} ${titel}${detail} ${th("tipps.nur_eigene")}</p>`;
  }

  function tippsKarte(d) {
    const kopf = `<div class="karte-titel"><span>${th("tipps.titel")}</span></div>`;
    if (d.tipps_schaden === null || d.tipps_schaden === undefined) {
      return `<section class="karte anim tipps-karte tipps-frage">${kopf}<p>${th("tipps.frage")}</p>
        <div class="knoepfe"><button type="button" class="knopf akzent" data-tipps="ja">${th("tipps.ja")}</button>
        <button type="button" class="knopf" data-tipps="nein">${th("tipps.nein")}</button></div>
        <p class="klein">${th("tipps.einstellung")}</p></section>`;
    }
    if (d.tipps_schaden !== true || !d.tipps) {
      return `<section class="karte anim tipps-karte">${kopf}<p class="klein">${th("tipps.aus")}</p>
        <div class="knoepfe"><button type="button" class="knopf" data-tipps="ja">${th("tipps.einschalten")}</button></div></section>`;
    }
    const t = d.tipps;
    const rot = d.rotation || {};
    const eroeffnung = d.eroeffnung || {};
    const stand = t.status === "laedt" ? `<p class="grafik-leer laedt">${th("tipps.laedt")}</p>` : !t.top ? ohneTopText(t) : "";
    const gruende = liste(t.gruende).map(grundZeile).join("");
    const gruendeBlock = t.top ? `<div class="label">${th("tipps.gruende_titel")}</div>
      ${gruende ? `<ul class="tp-gruende">${gruende}</ul>` : `<p class="klein">${th("tipps.keine_gruende")}</p>`}
      <p class="klein">${th("tipps.gruende_hinweis")}</p>` : "";
    const ohnePhasen = d.bericht && d.bericht.phasen_da === false;
    const phasenText = ohnePhasen ? "tipps.phasen_ohne" : liste(d.phasen).some((p) => istZahl(p.bester)) ? "tipps.phasen_text" : "tipps.phasen_eigen";
    const phasenInhalt = `<p class="klein">${th(phasenText)}${ohnePhasen ? ' <span class="aufbereiten-stand" data-aufbereiten-stand></span>' : ""}</p>${ohnePhasen ? "" : Grafik.phasenBalken(d.phasen)}`;
    // Eine Rotation statt zwei (Fund: Eroeffnung und Rotation zeigten dieselben Daten, die Seite war ueber 4000 px
    // lang); die ersten Sekunden zeigt der Zoom, die Rotation selbst ist aufklappbar.
    const zaehle = (r) => liste(r && r.casts).filter((c) => c.auto !== true).length;
    const eroeffnungText = !istZahl(eroeffnung.s) ? ""
      : eroeffnung.top ? th("tipps.eroeffnung_text", { s: eroeffnung.s, ich: zaehle(eroeffnung.ich), top: zaehle(eroeffnung.top) })
        : th("tipps.eroeffnung_eigen", { s: eroeffnung.s, ich: zaehle(eroeffnung.ich) });
    const symbole = d.symbole || {};
    const kuerzel = Grafik.kurznamen(Grafik.skillNamen(rot.ich, rot.top));
    const namen = { ich: App.t("grafik.rot.du"), top: App.t("grafik.rot.top") };
    const rotInhalt = `${eroeffnungText ? `<p class="klein">${eroeffnungText}</p>` : ""}<p class="klein">${th("tipps.rotation_hinweis")}</p>
      ${Grafik.rotation({ ich: rot.ich, top: rot.top, symbole, namen, kuerzel, phasen: d.bericht ? d.bericht.phasen : [] })}`;
    return `<section class="karte anim tipps-karte">${kopf}${stand}${gruendeBlock}
      ${aufklapp("phasen", th("tipps.phasen_titel"), phasenInhalt, true)}
      ${aufklapp("waffen", th("tipps.waffen_titel"), waffenBlock(t, d), true)}
      ${aufklapp("rotation", th(rot.top ? "tipps.rotation_titel" : "tipps.rotation_eigen_titel"), rotInhalt, false)}
      <div class="knoepfe tp-abstand"><button type="button" class="text-link" data-tipps="nein">${th("tipps.ausschalten")}</button></div></section>`;
  }

  /* ---------------------------------------------------------------- Seite */

  /** Sprung von einem Gruppenthema zu "Wer hat was abbekommen?": aufklappen, hinrollen, Fokus auf die Zeile. */
  function zuMechaniken(el) {
    const details = el.querySelector("details.fb-spieler");
    details.open = true;
    details.scrollIntoView({ block: "start" });
    details.querySelector("summary").focus();
  }

  /** Knopf `aktion` blendet `karte` ein und aus und setzt aria-expanded; beim Oeffnen bekommt der erste Knopf den Fokus. */
  function umschalter(el, aktion, karte) {
    const knopf = el.querySelector(`[data-aktion="${aktion}"]`);
    if (knopf) knopf.addEventListener("click", () => {
      const ziel = el.querySelector(karte);
      ziel.hidden = !ziel.hidden;
      knopf.setAttribute("aria-expanded", String(!ziel.hidden));
      if (!ziel.hidden) ziel.querySelector("button").focus();
    });
  }

  function verdrahten(el, seite, d) {
    const kampfId = d.kampf.id;
    const neu = () => App.aktualisieren();
    el.querySelectorAll("[data-rolle]").forEach((k) => k.addEventListener("click", async () => {
      const antwort = await App.api("rolle_bestaetigen", kampfId, k.dataset.rolle);
      const meldung = el.querySelector(".rolle-meldung");
      if (antwort.fehler) meldung.textContent = Darstellung.fehlerText(antwort.fehler);
      else neu();
    }));
    el.querySelectorAll("[data-ich]").forEach((k) => k.addEventListener("click", async () => {
      const figur = liste(d.bericht.spieler).find((s) => s.nr === Number(k.dataset.ich));
      const antwort = figur ? await App.api("ich_waehlen", kampfId, figur.konto) : { fehler: "ungueltig" };
      if (antwort.fehler) el.querySelector(".ich-meldung").textContent = App.t("bewertung.ich.fehler");
      else neu();
    }));
    umschalter(el, "ich-zeigen", ".ich-karte");
    umschalter(el, "rolle-zeigen", ".rolle-karte");
    el.querySelectorAll("[data-tipps]").forEach((k) => k.addEventListener("click", async () => {
      await App.api("tipps_schaden_setzen", k.dataset.tipps === "ja");
      neu();
    }));
    const sc = el.querySelector('[data-aktion="snowcrows"]');
    if (sc) sc.addEventListener("click", async () => {
      const antwort = await App.api("snowcrows_oeffnen", d.tipps.spez, d.tipps.art);
      el.querySelector(".tp-meldung").textContent = antwort.fehler ? App.t("bewertung.tipps.snowcrows_fehler") : "";
    });
    el.querySelectorAll('[data-aktion="zu-mechaniken"]').forEach((k) => k.addEventListener("click", () => zuMechaniken(el)));
    el.querySelectorAll(".hinweis.klickbar").forEach((zeile) => zeile.addEventListener("click", (e) => {
      if (!e.target.closest("button, a, .begriff")) zeile.querySelector(".hw-ziel").click();
    }));
    el.querySelector('[data-aktion="zurueck"]').addEventListener("click", () => App.oeffnen("kaempfe"));
    Darstellung.guideVerdrahten(el);
    Grafik.verdrahten(el);
    // Namen aus den Begriffen des Boss-Guides (Guldhem, Nische) bekommen im Tipp ihr "?".
    const tipp = el.querySelector(".ks-tipp > span");
    const begriffe = new Map(liste(d.begriffe).filter((b) => text(b.wort) && text(b.erklaerung)).map((b) => [text(b.wort), { erklaerung: text(b.erklaerung) }]));
    if (tipp && begriffe.size) Dom.begriffe(tipp, begriffe, { ganzeWoerter: true });
    App.sortierbar(el);
  }

  /**
   * Fehlt noch etwas (Wingman, Top-Log, Symbole), laedt die Seite nach `s` Sekunden neu, hoechstens `max`-mal je
   * Besuch; jedes andere Laden beginnt von vorn.
   */
  function nachladenPlanen(seite, d) {
    const n = d.nachladen;
    if (!n || !istZahl(n.s) || !istZahl(n.max) || seite.nachladenMal >= n.max) return;
    Darstellung.nachladen(seite, n.s * 1000, () => {
      if (seite.angezeigt !== d.kampf.id) return false;
      seite.nachladenMal += 1;
      seite.ausNachladen = true;
      return true;
    });
  }

  App.seite({
    id: "kampf",
    elter: "kaempfe",
    menue: false,
    icon: "kaempfe",
    async laden(seite, parameter) {
      const kampfId = parameter && parameter.kampf_id;
      if (!seite.ausNachladen) seite.nachladenMal = 0;
      seite.ausNachladen = false;
      return App.api("kampf_bewertung", kampfId === undefined ? null : kampfId, "voll");
    },
    zeichnen(el, seite, d) {
      Darstellung.nachladenStoppen();
      const zurueck = `<button class="knopf" data-aktion="zurueck">${App.th("kampf.zurueck")} <span class="taste">Esc</span></button>`;
      seite.tasten = { escape: () => App.oeffnen("kaempfe") };
      if (d.fehler || !d.kampf) {
        el.innerHTML = App.titelzeile(App.t("nav.kaempfe"), "", zurueck) + Darstellung.fehlerKarte(d.fehler || "kampf_unbekannt");
        el.querySelector("[data-aktion]").addEventListener("click", () => App.oeffnen("kaempfe"));
        return;
      }
      // Nach dem Nachladen bleibt offen, was offen war.
      const offen = new Set([...el.querySelectorAll("details[data-id]")].filter((x) => x.open).map((x) => x.dataset.id));
      const zu = new Set([...el.querySelectorAll("details[data-id]")].filter((x) => !x.open).map((x) => x.dataset.id));
      const k = d.kampf;
      const b = d.bericht;
      const ich = istZahl(d.ich_nr) ? liste(b.spieler).find((s) => s.nr === d.ich_nr) || null : null;
      const m = mechanikNamen(d);
      const unter = [Darstellung.datum(k.start_utc, true), Darstellung.kategorieText(k.kategorie, k.wing), text(k.spezialisierung)].filter(Boolean).join(" · ");
      const schadensrolle = liste(d.bereiche).some((x) => x.bereich === "schaden");
      el.innerHTML = App.titelzeile(App.t("kampf.titel", { boss: text(k.boss_name) }), unter, Darstellung.modusPill(k.modus) + zurueck)
        + `<div class="gitter kampf-seite">${ichKarte(d, ich)}${KampfKopf.karte(d, ich)}`
        + `<div class="ks-trenner">${th("lead.trenner")}</div>${fehlerKarten(d, m)}${squadKarte(b, m)}${detailKarte(d, ich, m)}`
        + `${schadensrolle ? tippsKarte(d) : ""}</div>`;
      el.querySelectorAll("details[data-id]").forEach((x) => {
        if (offen.has(x.dataset.id)) x.open = true;
        if (zu.has(x.dataset.id)) x.open = false;
      });
      seite.angezeigt = k.id;
      verdrahten(el, seite, d);
      nachladenPlanen(seite, d);
    },
  });
})();

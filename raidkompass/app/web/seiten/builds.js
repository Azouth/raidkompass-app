/* Reiter "Raid-Builds": Einstieg mit Klassen, dann Klassenseite, dann Build-Seite mit drei Unterreitern. Der Ort
   steht im Parameter von App.oeffnen (null, {hilfe}, {klasse} oder {build}). Ohne GW2-Schluessel fragt die Seite
   nichts bei ArenaNet ab. Texte per textContent. */

(() => {
  const { el, mit, knopf, karte, pill, link } = Dom;
  const t = (s, w) => App.t(`builds.${s}`, w);
  const te = (s, w) => App.t(`builds_einstieg.${s}`, w);
  const UNTER = ["build", "abgleich", "ueben"];
  const TEILE = { build: BuildBild, abgleich: BuildAbgleich, ueben: BuildUeben };
  const { WENIG_TASTEN, WEISS_NICHT } = BuildHilfe;
  const ZIELE = ["schaden", "gruppe", "heilen", WENIG_TASTEN, WEISS_NICHT];
  const symbol = BuildBild.symbol;

  /** Englischer Suchbegriff mit dem Namen im deutschen Spiel, falls er abweicht. */
  const zweisprachig = (en, de) => de && de !== en && de !== "–" ? `${en} (${de})` : en;
  const klasseName = (id) => zweisprachig(id, CharakterWahl.klasse(id));

  /** Kurzform aus der Liste oder kompletter Build mit aufgeloester Elite-Linie. */
  function buildName(b) {
    const de = b.spez_de ?? BuildBild.name(b, "spez", b.build?.spez.at(-1).id);
    return b.anzeige_name.replace(b.spezialisierung, () => zweisprachig(b.spezialisierung, de));
  }

  let unter = "build"; // bleibt beim Wechsel zwischen Builds und zu anderen Seiten
  let lauf = 0; // Nummer des letzten Ladens: eine spaetere Antwort zu einer alten Wahl wird verworfen
  let hilfe = {}; // Antworten von "Hilf mir waehlen": {ziel, klasse}

  /** Fachwoerter des Reiters fuer Dom.begriffe: eigene Erklaerungen aus de.json, Golem und Spezialisierung aus begriffe. */
  function begriffe() {
    const liste = new Map();
    const namen = ["dps", "quickness", "alacrity", "boon", "power", "condi", "rotation", "kiter", "handkiter", "kits",
      "untergruppe", "linie", "trait", "chatcode", "werte", "li", "ausruestung"];
    for (const name of namen) {
      liste.set(t(`begriff.${name}.wort`), { erklaerung: t(`begriff.${name}.erklaerung`) });
    }
    // Rune, Sigill, Relikt und Exotisch erklaert die Seite wie das Bild der Ausruestung (eine Stelle).
    for (const [wort, name] of AusruestungBild.begriffe()) liste.set(wort, name);
    liste.set(App.t("begriffe.golem.name"), "golem");
    liste.set(App.t("begriffe.spezialisierung.name"), "spezialisierung");
    return liste;
  }

  /** Zeile als Knopf (Tastatur: Tab und Enter), rechts ein Pfeil wie bei den Zeilen in "Mein Charakter". */
  function zeile(inhalt, aktion) {
    const k = mit("button", "bd-zeile", ...inhalt, el("span", "bd-pfeil", "›"));
    k.type = "button";
    k.addEventListener("click", aktion);
    return k;
  }

  /** Grosse Kachel als Knopf (Klasse oder Antwort): Symbol (Antworten ohne), Name, kleine Zeile. */
  function kachel(bild, name, klein, aktion) {
    const k = mit("button", bild ? "bd-klasse" : "bd-klasse ohne-bild", bild,
      mit("span", "bd-klasse-text", el("span", "bd-klasse-name", name), klein ? el("span", "klein", klein) : null));
    k.type = "button";
    k.addEventListener("click", aktion);
    return k;
  }

  /**
   * Pills eines Builds: Empfohlen, Rolle, eigene Einstufung (wenig Tasten, einfache Rotation), eigene Ausruestung,
   * "in Pruefung" (Zeichen und Wort, nie nur Farbe). Mit `mitPruefung` false entfaellt "in Pruefung", weil die
   * Build-Seite es schon im Banner sagt.
   */
  function marken(b, mitPruefung = true) {
    return mit("span", "bd-marken",
      // `empfohlen` ist nie gesetzt, solange der Build geprueft wird.
      b.empfohlen ? pill(t("empfohlen"), "gruen", "✓") : null,
      pill(t(`rollen.${b.rolle}`), "akzent"),
      b.leicht ? pill(t(`leicht.${b.leicht}`), "gruen") : null,
      BuildLinks.ausruestungPill(b),
      mitPruefung && b.wird_geprueft ? pill(t("wird_geprueft"), "gelb", "!") : null);
  }

  /** Name und Kurztext eines Builds, links in einer Zeile. */
  function nameTeil(b, extra = null) {
    return mit("span", "bd-name-teil", el("span", "bd-name", buildName(b)), el("span", "klein", b.kurz), extra);
  }

  const zumBuild = (b) => App.oeffnen("builds", { build: b.id });

  /** Aufklappbar "Was ist eine Rolle?": je Rolle Name (Pill) und ein bis zwei Saetze. */
  function rollenErklaerung(d) {
    const zeilen = d.rollen.map((r) => mit("li", "bd-rolle", pill(t(`rollen.${r}`), "akzent"), el("span", "", te(`rollen.${r}`))));
    return mit("details", "bd-rollen karte anim", el("summary", "", te("rollen_titel")),
      el("p", "", te("rollen_satz")), mit("ul", "bd-rollen-liste", ...zeilen));
  }

  /** Einstieg: Satz mit "Hilf mir waehlen", die 9 Klassen als Kacheln (mit Schluessel "Du hast: ..."), die Rollen und
      der Dank an die Ersteller der Videos. */
  function einstieg(ziel, d) {
    const kacheln = d.klassen.map((k) => {
      const eigene = k.eigene.length ? te("du_hast", { liste: k.eigene.join(", ") }) : null;
      const kc = kachel(symbol(d.symbole, k.symbol, "bd-symbol"), klasseName(k.id), eigene, () => App.oeffnen("builds", { klasse: k.id }));
      kc.dataset.klasse = k.id;
      return kc;
    });
    const hilf = knopf(te("hilf_knopf"), () => { hilfe = {}; App.oeffnen("builds", { hilfe: true }); }, true);
    hilf.classList.add("bd-hilf-knopf");
    ziel.append(
      mit("div", "bd-kopf anim", mit("div", "", el("p", "bd-satz", te("satz")), el("p", "klein", te("hilf_frage"))), hilf),
      mit("div", "bd-klassen anim", ...kacheln),
      rollenErklaerung(d));
    const danke = BuildLinks.danke(d.danke);
    if (danke) ziel.append(danke);
  }

  /** "Hilf mir waehlen": Frage 1 (Ziel), Frage 2 (Klasse, eigene zuerst), dann genau ein Build mit "warum". */
  function hilfSeite(ziel, d) {
    ziel.append(mit("div", "knoepfe bd-zurueck", link(t("alle_klassen"), () => App.oeffnen("builds"))));
    const antworten = (frage, kacheln) => ziel.append(karte(frage, mit("div", "bd-klassen bd-antworten", ...kacheln)));
    const weiter = (wert) => { Object.assign(hilfe, wert); App.aktualisieren(); };
    if (!hilfe.ziel) {
      antworten(te("hilf.frage_ziel"), ZIELE.map((z) => {
        const k = kachel(null, te(`hilf.ziel.${z}`), te(`hilf.ziel_text.${z}`), () => weiter({ ziel: z }));
        k.dataset.ziel = z;
        return k;
      }));
      return;
    }
    if (!hilfe.klasse) {
      // Eigene Klassen zuerst, sonst feste Reihenfolge aus raid_builds.json.
      const klassen = [...d.klassen].sort((a, b) => (b.eigene.length ? 1 : 0) - (a.eigene.length ? 1 : 0));
      const kacheln = klassen.map((k) => {
        const eigene = k.eigene.length ? te("du_hast", { liste: k.eigene.join(", ") }) : null;
        const kc = kachel(symbol(d.symbole, k.symbol, "bd-symbol"), klasseName(k.id), eigene, () => weiter({ klasse: k.id }));
        kc.dataset.klasse = k.id;
        return kc;
      });
      const egal = kachel(null, te("hilf.klasse_weiss_nicht"), te("hilf.klasse_weiss_nicht_text"), () => weiter({ klasse: WEISS_NICHT }));
      egal.dataset.klasse = WEISS_NICHT;
      antworten(te("hilf.frage_klasse"), [...kacheln, egal]);
      ziel.append(mit("div", "knoepfe", link(te("hilf.zurueck"), () => weiter({ ziel: null }))));
      return;
    }
    const v = BuildHilfe.vorschlag(d, hilfe.ziel, hilfe.klasse);
    if (!v) {
      ziel.append(karte(null, el("p", "", t("keine_builds"))));
      return;
    }
    const gruende = v.gruende.map((g) => el("li", "", g));
    if (v.build.wird_geprueft) gruende.push(el("li", "", t("wird_geprueft_satz")));
    const ansehen = knopf(te("hilf.ansehen"), () => zumBuild(v.build), true);
    ansehen.classList.add("bd-ansehen");
    const neu = link(te("hilf.neu"), () => { hilfe = {}; App.aktualisieren(); });
    ziel.append(karte(te("hilf.ergebnis_titel"),
      zeile([nameTeil(v.build), marken(v.build)], () => zumBuild(v.build)),
      mit("ul", "bd-gruende", ...gruende), mit("div", "knoepfe", ansehen, neu)));
  }

  /** Klassenseite: "Fang hiermit an" (der empfohlene Build), Low Intensity (wenig Tasten zuerst), dann die uebrigen
      Builds nach Rollen, Sonderrollen zugeklappt, ganz unten die Benchmark-Varianten bei Snow Crows. */
  function klassenseite(ziel, d, id, bosse) {
    const k = d.klassen.find((x) => x.id === id);
    ziel.append(mit("div", "knoepfe bd-zurueck", link(t("alle_klassen"), () => App.oeffnen("builds"))));
    if (!k || !k.builds.length) {
      ziel.append(karte(null, el("p", "", t("keine_builds"))));
      return;
    }
    const empfohlen = k.builds.find((b) => b.id === k.empfohlen);
    if (empfohlen) {
      const start = karte(te("fang_an"), zeile([nameTeil(empfohlen), marken(empfohlen)], () => zumBuild(empfohlen)));
      start.classList.add("bd-start");
      ziel.append(start);
    }
    const reihenfolge = (b) => d.rollen.indexOf(b.rolle);
    const sortiert = [...k.builds].sort((a, b) => reihenfolge(a) - reihenfolge(b) || BuildHilfe.rangLeicht(a) - BuildHilfe.rangLeicht(b));
    const sonder = (b) => b.nur_bosse.length || d.sonderrollen.includes(b.rolle);
    // Der empfohlene Build steht schon oben; unten nur die weiteren.
    const uebrige = sortiert.filter((b) => !sonder(b) && b !== empfohlen);
    const alsZeile = (b) => zeile([nameTeil(b), marken(b)], () => zumBuild(b));
    const leichte = [...uebrige.filter((b) => b.leicht === WENIG_TASTEN), ...uebrige.filter((b) => b.leicht && b.leicht !== WENIG_TASTEN)].map(alsZeile);
    const normale = uebrige.filter((b) => !b.leicht).map(alsZeile);
    const besondere = sortiert.filter(sonder).map((b) => {
      const namen = b.nur_bosse.map((slug) => bosse.get(slug) || slug);
      const fuer = namen.length && !namen.every((name) => b.anzeige_name.includes(`(${name})`))
        ? el("span", "klein", t("nur_bosse_fuer", { liste: namen.join(", ") })) : null;
      return zeile([nameTeil(b, fuer), marken(b)], () => zumBuild(b));
    });
    if (leichte.length) {
      const block = karte(te("li_titel"), el("p", "klein", te("li_satz")), mit("div", "bd-liste", ...leichte));
      block.classList.add("bd-leicht");
      ziel.append(block);
    }
    if (normale.length) ziel.append(karte(empfohlen ? t("weitere") : null, mit("div", "bd-liste", ...normale)));
    if (besondere.length) {
      ziel.append(mit("details", "bd-sonder karte anim", el("summary", "", t("nur_bosse", { n: App.zahl(besondere.length) })),
        mit("div", "bd-liste", ...besondere)));
    }
    const sc = BuildLinks.snowcrowsKarte(k.snowcrows, d.klassen.flatMap((x) => x.builds), zumBuild);
    if (sc) ziel.append(sc);
  }

  /** Knopfreihe der Unterreiter; der aktive steht im Akzent. */
  function reiterReihe() {
    return mit("div", "reiter bd-reiter", ...UNTER.map((u) => {
      const k = knopf(t(`unterreiter.${u}`), () => { unter = u; App.aktualisieren(); }, u === unter);
      k.dataset.unter = u;
      k.setAttribute("aria-pressed", String(u === unter));
      return k;
    }));
  }

  /** Knopf im Fliesstext, der die Quelle eines Builds im Browser oeffnet; `meldung` sagt, wenn das nicht ging. */
  function quelleLink(b, text, meldung) {
    return link(text, async () => {
      const r = await App.api("build_link_oeffnen", b.id, "quelle");
      meldung.textContent = r.fehler ? App.t("builds_ueben.link_fehler") : "";
    });
  }

  /** Stand der Pruefung und Quelle in einer kleinen Zeile: "Gepruft am ..., passend zum Patch vom ... · Quelle: ...";
      bei Builds aus Videos "Build von <Ersteller>" als Link zum Video. */
  function standZeile(b) {
    const patch = Darstellung.tag(b.balance_stand);
    const geprueft = ["ok", "quelle_alt"].includes(b.pruefung.status);
    const stand = geprueft && b.pruefung.datum
      ? t("geprueft_am", { datum: Darstellung.tag(b.pruefung.datum), patch })
      : t("ungeprueft", { patch });
    if (b.quelle.ersteller) {
      const meldung = el("span", "", "");
      return mit("p", "klein bd-stand", `${stand} · `, quelleLink(b, t("ersteller", { name: b.quelle.ersteller }), meldung), " ", meldung);
    }
    return el("p", "klein bd-stand", `${stand} · ${t("quelle", { name: t(`quelle_art.${b.quelle.art}`) })}`);
  }

  /** Build-Seite: zurueck zur Klasse, Marken, eigene Ausruestung, Stand und Quelle, "in Pruefung"-Banner, Unterreiter,
      Snow-Crows-Zeile und Lizenz-Fusszeile. */
  function buildSeite(ziel, d) {
    const b = d.build;
    const klasse = klasseName(b.klasse);
    // Die Rolle in einem Satz: auf der Build-Seite landet man auch ohne den Einstieg (Link, Hilf mir waehlen).
    ziel.append(mit("div", "knoepfe bd-zurueck",
      link(t("zurueck_klasse", { klasse }), () => App.oeffnen("builds", { klasse: b.klasse }))), marken(b, false),
    el("p", "bd-rolle-satz", t(`aufgabe.${b.rolle}`)));
    const bezug = BuildLinks.ausruestung(b);
    if (bezug) ziel.append(bezug);
    ziel.append(standZeile(b));
    if (b.wird_geprueft) {
      ziel.append(mit("p", "bd-banner", pill(t("wird_geprueft"), "gelb", "!"), " ", t("wird_geprueft_satz")));
    } else if (b.quelle_alt) {
      // Bleibt empfohlen, sagt aber offen, dass die Quelle den Patch noch nicht kennt.
      const quelle = b.quelle.ersteller || t(`quelle_art.${b.quelle.art}`);
      const satz = b.quelle.ersteller ? "quelle_alt_video" : "quelle_alt";
      ziel.append(el("p", "bd-banner bd-quelle-alt", t(satz, { quelle, datum: Darstellung.tag(b.quelle_alt) })));
    }
    ziel.append(reiterReihe());
    const teil = mit("div", "bd-teil");
    TEILE[unter].zeichnen(teil, b, d.teil);
    ziel.append(teil, ...[BuildLinks.snowcrowsZeile(b.snowcrows_platz), BuildLinks.fusszeile(b)].filter(Boolean));
  }

  /** Kommen Daten noch (oder sind sie alt)? Dann nach `nachladen_ms` still neu zeichnen. Fehlende Symbole traegt
      SymbolNachladen ohne Neuzeichnen nach. */
  function nachladenPlanen(seite, u, ms) {
    if (!u || u.fehler || !(u.status === "laedt" || (u.status === "ok" && u.alt))) return;
    Darstellung.nachladen(seite, ms);
  }

  /** Namen der Bosse aus der Guide-Liste, nur wenn eine Klasse Builds fuer bestimmte Bosse hat. */
  async function bossNamen(uebersicht, klasse) {
    const k = (uebersicht.klassen || []).find((x) => x.id === klasse);
    if (!k || !k.builds.some((b) => b.nur_bosse.length)) return new Map();
    const liste = await App.api("guide_liste");
    return new Map([...(liste.wings || []), ...(liste.encounter || [])].flatMap((w) => w.bosse).map((b) => [b.slug, b.name]));
  }

  App.seite({
    id: "builds",
    titelSchluessel: "nav.builds",
    icon: "builds",
    async laden(_seite, p) {
      const nr = ++lauf;
      if (p && p.build) {
        const build = await App.api("build", p.build);
        const teil = !build.fehler && unter === "abgleich" ? await BuildAbgleich.laden(build) : null;
        return { nr, build, teil };
      }
      const uebersicht = await App.api("builds_uebersicht");
      const bosse = p && p.klasse && !uebersicht.fehler ? await bossNamen(uebersicht, p.klasse) : new Map();
      return { nr, uebersicht, bosse };
    },
    zeichnen(ziel, seite, d, p) {
      if (d.nr !== lauf) return;
      Darstellung.nachladenStoppen();
      const b = d.build;
      const titel = b && !b.fehler ? buildName(b)
        : p && p.klasse ? klasseName(p.klasse)
          : p && p.hilfe ? te("hilf_knopf") : App.t("nav.builds");
      const untertitel = b ? (b.fehler ? "" : b.texte.kurz) : p && (p.klasse || p.hilfe) ? "" : t("unter");
      const klappenZurueck = Darstellung.klappenMerken(ziel, JSON.stringify(["builds", p, unter]));
      ziel.innerHTML = App.titelzeile(titel, untertitel);
      const fehler = (b && b.fehler) || (d.uebersicht && d.uebersicht.fehler);
      if (fehler) {
        const text = fehler === "unbekannt" ? t("unbekannt") : t("fehler");
        ziel.append(karte(null, el("p", "", text), mit("div", "knoepfe", link(t("alle_klassen"), () => App.oeffnen("builds")))));
      } else if (b) {
        buildSeite(ziel, d);
      } else if (p && p.klasse) {
        klassenseite(ziel, d.uebersicht, p.klasse, d.bosse);
      } else if (p && p.hilfe) {
        hilfSeite(ziel, d.uebersicht);
      } else {
        einstieg(ziel, d.uebersicht);
      }
      Dom.begriffe(ziel, begriffe(), { ganzeWoerter: true });
      klappenZurueck();
      if (d.teil) nachladenPlanen(seite, d.teil.abgleich, d.teil.nachladen_ms);
      else nachladenPlanen(seite, d.uebersicht, d.uebersicht && d.uebersicht.nachladen_ms);
      SymbolNachladen.starten(ziel);
    },
  });
})();

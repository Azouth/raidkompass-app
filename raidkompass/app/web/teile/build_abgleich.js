/* Unterreiter "Mit meinem Charakter" der Build-Seite: vergleicht Charakter und Vorlagen, zeigt Kacheln je Stufe,
   Kosten und die Ausruestung als Bild. Ohne API-Schluessel nur ein Satz. Namen von ArenaNet oder aus der
   Build-Datei gehen nur per textContent hinein.
   - `BuildAbgleich.laden(build)`
   - `BuildAbgleich.zeichnen(ziel, build, daten)` */

const BuildAbgleich = (() => {
  const { el, mit, knopf, karte, pill } = Dom;
  const t = (s, w) => App.t(`builds.abgleich.${s}`, w);
  const STUFEN = ["muss", "soll", "fein"];
  const ZUSTAENDE = ["fehlt", "unklar", "woanders", "traegt"];
  // Zeichen und Farbe je Zustand: nie nur Farbe (Design-Regel).
  const ZEICHEN = { traegt: ["gruen", "✓"], woanders: ["akzent", "↔"], fehlt: ["rot", "✗"], unklar: ["grau", "?"] };
  const BEREIT = { ja: "✓", fast: "↔", nein: "✗", unbekannt: "?" };
  // Teile, deren IDs Items sind (Rune, Sigill, Relikt, ...); der Rest hat eine eigene Art in `anzeige`.
  const ART = { elite: "spez", traits: "trait", skills: "skill", werte: "werte" };
  // Zeilen, die das Bild der Ausruestung zeigt; die uebrigen stehen in der Liste darunter.
  const IM_BILD = new Set(["werte", "waffen", "sigille", "rune", "relikt"]);
  const WAFFEN = [{ satz: 1, plaetze: ["WeaponA1", "WeaponA2"] }, { satz: 2, plaetze: ["WeaponB1", "WeaponB2"] }];
  const SCHMUCK_RUESTUNG = ["Helm", "Shoulders", "Coat", "Gloves", "Leggings", "Boots", "Backpack", "Amulet", "Accessory1",
    "Accessory2", "Ring1", "Ring2"];
  const gewaehlt = new Map(); // Klasse -> gewaehlter Charakter, bleibt beim Wechsel zwischen Builds
  const offen = new Set(); // aufgeklappte Zeilen (Build|Zeile), bleiben beim Nachladen offen

  /** Abgleich fuer den Build und, mit Schluessel, die eigenen Charaktere der Klasse fuer die Auswahl. */
  async function laden(b) {
    const abgleich = await App.api("build_abgleich", b.id, gewaehlt.get(b.klasse) ?? null, null, null);
    if (abgleich.fehler || !abgleich.eingerichtet) return { abgleich, eigene: [], nachladen_ms: 0 };
    const u = await App.api("builds_uebersicht");
    const k = (u.klassen || []).find((x) => x.id === b.klasse);
    return { abgleich, eigene: k ? k.eigene : [], nachladen_ms: u.nachladen_ms };
  }

  /** Steuerleiste: Charakter dieser Klasse und darunter, welche Vorlagen verglichen wurden. */
  function steuerleiste(b, a, eigene) {
    const namen = eigene.includes(a.charakter.name) ? eigene : [a.charakter.name, ...eigene];
    const wahl = CharakterWahl.charakterFeld("bd-charakter", namen.map((name) => ({ name, klasse: b.klasse })), a.charakter.name,
      (name) => { gewaehlt.set(b.klasse, name); App.aktualisieren(); });
    const tabs = a.tabs || {};
    const saetze = [];
    if (tabs.build != null && tabs.ausruestung != null) {
      saetze.push(t("tabs", { build: App.zahl(tabs.build), ausruestung: App.zahl(tabs.ausruestung) }));
    }
    if (tabs.aktiv && tabs.aktiv.build != null && tabs.aktiv.build !== tabs.build) {
      saetze.push(t("tabs_aktiv", { build: App.zahl(tabs.aktiv.build) }));
    }
    return mit("section", "karte anim bd-steuer", mit("div", "steuerleiste", wahl), saetze.length ? el("p", "klein", saetze.join(" ")) : null);
  }

  /** Ergebnis-Satz zu `bereit`, mit Zeichen davor (nie nur Farbe). */
  function ergebnisSatz(a) {
    const bereit = a.zusammenfassung.bereit;
    const satz = mit("p", "bd-bereit", el("span", "zeichen", BEREIT[bereit] || "?"), " ", t(`bereit.${bereit}`));
    satz.dataset.bereit = bereit;
    return satz;
  }

  /** Stufe als Fachwort mit "?" und Erklaerung ("Wichtig", "Macht ihn rund", "Feinschliff"). */
  const stufeWort = (s) => Dom.begriffMitText(t(`stufe.${s}`), t(`stufe_erklaerung.${s}`));

  /** Drei Kacheln: je Stufe "n von gesamt" passen, darunter nur, was woanders liegt, fehlt oder unklar ist. */
  function kacheln(z) {
    return mit("div", "kacheln bd-kacheln", ...STUFEN.map((s) => {
      const n = z[s];
      const gesamt = ZUSTAENDE.reduce((summe, x) => summe + (n[x] || 0), 0);
      const rest = ["fehlt", "unklar", "woanders"].filter((x) => n[x]).map((x) => t(`kachel_teil.${x}`, { n: App.zahl(n[x]) }));
      const k = mit("div", "kachel", mit("div", "label", stufeWort(s)),
        el("div", "wert", t("kachel_wert", { n: App.zahl(n.traegt), gesamt: App.zahl(gesamt) })),
        el("div", "text", [t("kachel_passen"), ...rest].join(" · ")));
      k.dataset.stufe = s;
      return k;
    }));
  }

  /** Kosten fuer alles, was sicher fehlt: Gold, Waehrungen und Zeit in drei getrennten Feldern. */
  function kostenKarte(a) {
    const k = a.zusammenfassung.kosten;
    // Nur Teile mit Kaufweg kosten etwas; fehlen nur Traits oder Fertigkeiten, gibt es nichts zu bezahlen.
    const fehlt = a.zeilen.some((z) => z.zustand === "fehlt" && z.kosten);
    if (!k || !fehlt) return null;
    const gold = [Geld.summe(k.kupfer) || t("keine")];
    if (k.ohne_preis) gold.push(t("ohne_preis", { n: App.zahl(k.ohne_preis) }));
    const waehrungen = (k.waehrungen || []).map((w) => `${App.zahl(w.menge)} ${w.name}`);
    const feld = (name, wert) => { const f = Dom.feld(t(name), wert); f.dataset.kosten = name; return f; };
    return karte(t("kosten_titel"), mit("div", "bd-kosten",
      feld("gold", gold.join(" + ")),
      feld("waehrungen", waehrungen.join(", ") || t("keine")),
      feld("zeit", k.zeit ? t(`zeit_wert.${k.zeit}`) : "–")), el("p", "klein", t("kosten_satz")));
  }

  /** "1 Teil nicht geprueft: Waffen-Varianten" (nie still weglassen, Lesson "Ausgefilterte mitzaehlen"). */
  function nichtGeprueft(a) {
    const liste = a.nicht_geprueft || [];
    if (!liste.length) return null;
    const namen = liste.map((x) => { const de = t(`nicht_geprueft_teil.${x.teil}`); return de.startsWith("builds.") ? String(x.teil) : de; });
    return el("p", "klein bd-nicht-geprueft", t("nicht_geprueft", { n: App.anzahl(liste.length, t("teil_eins"), t("teil_mehr")), liste: namen.join(", ") }));
  }

  /** Teil und Platz einer Zeile als Name ("Werte: Kopf", "Traits: Bosheit", "Waffen, Satz 1"). */
  function zeilenName(b, z) {
    const nach = z.id.includes("|") ? z.id.split("|")[1] : "";
    const platz = z.platz ? App.t(`charakter_ausruestung.platz.${z.platz}`) : "";
    const text = t(`teil.${z.teil}`, { platz, n: nach, linie: BuildBild.name(b, "spez", nach) });
    return text.startsWith("builds.") ? String(z.teil) : text;
  }

  /** Namen zu IDs einer Zeile; null, wenn einer fehlt (dann sagt der Text nur "etwas anderes"). */
  function namen(b, z, ids) {
    const art = ART[z.teil] || "item";
    const liste = ids.map((id) => BuildBild.name(b, art, id));
    return liste.includes("–") ? null : liste.join(", ");
  }

  /** Kurzer Text unter dem Namen: was im Build steht (Waffen als Satz-Text). */
  function sollText(b, z) {
    if (z.teil === "waffen") {
      const satz = b.build.waffen.find((w) => String(w.satz) === z.id.split("|")[1]);
      return satz ? t("soll", { liste: BuildBild.waffenNamen(satz) }) : "";
    }
    const liste = namen(b, z, z.soll.ids);
    return liste ? t("soll", { liste }) : "";
  }

  /** Weg-Karten einer Zeile: bei `fehlt` "Wo bekomme ich das?", bei `unklar` "Falls es dir fehlt" (nie Kosten). */
  function wegeVon(a, z) {
    if (!z.wege || !["fehlt", "unklar"].includes(z.zustand)) return null;
    return { titel: t(z.zustand === "fehlt" ? "wo_bekommen" : "falls_fehlt"), element: Anleitung.wege((a.wege || {})[z.wege] || {}) };
  }

  /** Inhalt beim Aufklappen: je Zustand Fundorte, Grund, Abweichung; mit `mitWegen` auch die Weg-Karten. */
  function aufgeklappt(b, a, z, mitWegen = true) {
    const teile = [];
    if (z.zustand === "traegt") teile.push(el("p", "", z.alternative ? t("alternative") : t("traegt_satz")));
    if (z.zustand === "fehlt" && z.ist) {
      const ist = z.ist.ids.length ? namen(b, z, z.ist.ids) : null;
      teile.push(el("p", "", ist ? t("ist", { liste: ist }) : z.ist.ids.length ? t("ist_anders") : t("ist_leer")));
    }
    if (z.zustand === "woanders") {
      teile.push(el("div", "label", t("wo")), mit("ul", "bd-fundorte", ...z.fundorte.map((f) => el("li", "", fundortText(f)))));
    }
    if (z.zustand === "unklar" && z.grund) teile.push(el("p", "", t(`grund.${z.grund}`)));
    const wege = mitWegen ? wegeVon(a, z) : null;
    if (wege && z.zustand === "fehlt") teile.push(el("div", "label", wege.titel), wege.element);
    // Bei "unklar" kein Kauf: die Wege nur zugeklappt, falls es wirklich fehlt.
    if (wege && z.zustand === "unklar") teile.push(mit("details", "bd-falls", el("summary", "", wege.titel), wege.element));
    return teile;
  }

  /** "Build-Vorlage 1 von Rita", "in der Bank", ... */
  function fundortText(f) {
    const text = t(`fundort.${f.ort}`, { tab: App.zahl(f.tab), charakter: f.charakter ?? "" });
    return text.startsWith("builds.") ? String(f.ort) : text;
  }

  /** Klickbare Zeile (wie in "Mein Charakter"): Pfeil, Name, Soll-Text, Zustand als Pill mit Zeichen und Wort. */
  function zeile(b, a, z) {
    const schluessel = `${b.id}|${z.id}`;
    const [farbe, zeichen] = ZEICHEN[z.zustand] || ZEICHEN.unklar;
    const pfeil = el("span", "ch-aus-pfeil", "›");
    pfeil.setAttribute("aria-hidden", "true");
    const soll = sollText(b, z);
    const knopfZeile = mit("button", "ch-aus-zeile bd-abgleich-zeile", pfeil,
      mit("span", "", el("span", "ch-aus-name", zeilenName(b, z)), soll ? el("div", "klein", soll) : null),
      pill(t(`zustand.${z.zustand}`), farbe, zeichen));
    knopfZeile.type = "button";
    knopfZeile.dataset.zeile = z.id;
    knopfZeile.dataset.zustand = z.zustand;
    knopfZeile.dataset.stufe = z.stufe;
    const inhalt = mit("div", "karte", ...aufgeklappt(b, a, z));
    const zeigen = (auf) => {
      inhalt.hidden = !auf;
      pfeil.textContent = auf ? "⌄" : "›";
      knopfZeile.classList.toggle("offen", auf);
      knopfZeile.setAttribute("aria-expanded", String(auf));
      if (auf) offen.add(schluessel); else offen.delete(schluessel);
    };
    knopfZeile.addEventListener("click", () => zeigen(inhalt.hidden));
    zeigen(offen.has(schluessel));
    return mit("div", "ch-aus-block", knopfZeile, inhalt);
  }

  /**
   * Zeilen ohne Platz im Bild je Stufe mit Zwischenueberschrift, darin fehlt, unklar, woanders (stabil sortiert). Was
   * schon passt, steht am Ende zugeklappt, damit die Aufgaben oben nicht untergehen.
   */
  function zeilenListe(b, a) {
    const mitNamen = namenVon(b, a);
    const rang = (z) => ZUSTAENDE.indexOf(z.zustand);
    return mit("div", "stapel", ...STUFEN.flatMap((s) => {
      const liste = a.zeilen.filter((z) => z.stufe === s && !IM_BILD.has(z.teil)).sort((x, y) => rang(x) - rang(y));
      if (!liste.length) return [];
      const offenListe = liste.filter((z) => z.zustand !== "traegt").map((z) => zeile(mitNamen, a, z));
      const passt = liste.filter((z) => z.zustand === "traegt");
      const passtTeil = passt.length ? mit("details", "bd-passt", el("summary", "", t("passt_schon", { n: App.zahl(passt.length) })),
        mit("div", "stapel", ...passt.map((z) => zeile(mitNamen, a, z)))) : null;
      if (passtTeil) passtTeil.dataset.stufe = s;
      return [mit("div", "label ch-aus-gruppe", t(`stufe.${s}`)), ...offenListe, passtTeil].filter(Boolean);
    }));
  }

  /** Build mit allen Namen: abweichende Traits und Fertigkeiten stehen in der Antwort, die Referenz hat Vorrang. */
  function namenVon(b, a) {
    return { ...b, anzeige: { ...a.anzeige, ...b.anzeige } };
  }

  const zustandVon = (z) => (z.zustand === "traegt" ? "passt" : z.zustand);

  /** Kurzzeile am Kasten: wo es liegt ("in der Bank") oder der Zustand ("trägst du"). */
  function kurzVon(z, getragen) {
    // Wer ein Teil traegt und nur andere Werte braucht, liest sonst "fehlt" unter seinem eigenen Helm.
    if (z.zustand === "fehlt" && z.teil === "werte" && getragen) return t("andere_werte");
    if (z.zustand !== "woanders") return t(`zustand.${z.zustand}`);
    const ort = t(`ort_kurz.${z.fundorte[0].ort}`);
    return ort.startsWith("builds.") ? fundortText(z.fundorte[0]) : ort;
  }

  /** Symbol (data-URI) eines Items aus dem Build, z. B. der Rune; null ohne Symbol. */
  function sollSymbol(b, id) {
    const e = (b.anzeige || {})[`item:${id}`];
    return (e && e.symbol && (b.symbole || {})[e.symbol]) || null;
  }

  /**
   * Ein Kasten des Bilds aus den Zeilen eines Platzes; der schlechteste Zustand gilt. Name und Symbol zeigen, was der
   * Charakter traegt, sonst das Symbol aus dem Build (`ersatz`).
   */
  function kasten(b, a, platz, zeilen, extra = {}) {
    const da = zeilen.filter(Boolean);
    const zustand = da.length ? AusruestungBild.schlechtester(da.map(zustandVon)) : "unklar";
    const vorn = da.find((z) => zustandVon(z) === zustand);
    const teil = (a.getragen || {})[platz];
    const seltenheit = teil ? App.t(`charakter_ausruestung.seltenheit.${teil.seltenheit}`) : "";
    const { ersatz = null, ...rest } = extra;
    return {
      platz,
      titel: App.t(`charakter_ausruestung.platz.${platz}`),
      zustand,
      kurz: vorn ? kurzVon(vorn, teil) : App.t("ausruestung_bild.nicht_geprueft"),
      name: teil ? teil.name : null,
      unter: teil && !seltenheit.startsWith("charakter_") ? App.t("ausruestung_bild.seltenheit", { seltenheit }) : null,
      symbol: (teil && teil.symbol && (a.symbole || {})[teil.symbol]) || ersatz,
      nachladen: teil && teil.symbol && !(a.symbole || {})[teil.symbol] ? teil.symbol : null,
      zeilen: da.map((z) => ({ zustand: zustandVon(z), wort: t(`zustand.${z.zustand}`), titel: zeilenName(b, z), soll: sollText(b, z),
        inhalt: aufgeklappt(b, a, z, false), wege: wegeVon(a, z) })),
      ...rest,
    };
  }

  /** Freier Platz (Nebenhand bei Zweihandwaffe, zweiter Satz ohne Waffenwechsel) mit einem Satz dazu. */
  function frei(platz, titel, lang, kurz, text) {
    return { platz, titel, lang, zustand: "frei", kurz, name: null, unter: null, symbol: null,
      zeilen: [{ zustand: "frei", wort: App.t("ausruestung_bild.zustand.frei"), titel: text, inhalt: [] }] };
  }

  /**
   * Modell fuer `AusruestungBild`. Die Nebenhand bleibt frei, wenn der Build dort nichts hat (Zweihandwaffe), der
   * zweite Satz, wenn der Build ihn nicht nutzt.
   */
  function bildModell(b, a) {
    const mitNamen = namenVon(b, a);
    const zeilen = Object.fromEntries(a.zeilen.map((z) => [z.id, z]));
    const kaesten = {};
    SCHMUCK_RUESTUNG.forEach((p) => { kaesten[p] = kasten(mitNamen, a, p, [zeilen[`werte|${p}`]]); });
    WAFFEN.forEach((w) => {
      const [haupt, neben] = w.plaetze;
      const satz = (b.build.waffen || []).find((x) => x.satz === w.satz);
      const titel = (p, i) => [App.t(i ? "ausruestung_bild.nebenhand" : "ausruestung_bild.haupthand"),
        App.t(`charakter_ausruestung.platz.${p}`)];
      if (!satz && !zeilen[`waffen|${w.satz}`]) {
        w.plaetze.forEach((p, i) => {
          kaesten[p] = frei(p, ...titel(p, i), App.t("ausruestung_bild.zustand.frei"), t("nur_ein_satz"));
        });
        return;
      }
      const [ht, hl] = titel(haupt, 0);
      kaesten[haupt] = kasten(mitNamen, a, haupt, [zeilen[`waffen|${w.satz}`], zeilen[`werte|${haupt}`], zeilen[`sigille|${w.satz}`]],
        { titel: ht, lang: hl });
      const [nt, nl] = titel(neben, 1);
      kaesten[neben] = satz && !satz.neben
        ? frei(neben, nt, nl, App.t("ausruestung_bild.zweihand"), App.t("ausruestung_bild.zweihand_text"))
        : kasten(mitNamen, a, neben, [zeilen[`werte|${neben}`]], { titel: nt, lang: nl });
    });
    const extras = [];
    const rune = zeilen.rune;
    if (rune) {
      extras.push(kasten(mitNamen, a, "Rune", [rune], { titel: App.t("ausruestung_bild.rune"), lang: App.t("ausruestung_bild.rune_lang"),
        name: namen(mitNamen, rune, rune.soll.ids), ersatz: sollSymbol(b, rune.soll.ids[0]) }));
    }
    const relikt = zeilen.relikt;
    extras.push(kasten(mitNamen, a, "Relic", [relikt], relikt ? { ersatz: sollSymbol(b, relikt.soll.ids[0]) } : {}));
    return { titel: t("bild_titel"), kaesten, extras, notizen: [] };
  }

  /** Haengt Ergebnis oder Hinweis an `ziel`. */
  function zeichnen(ziel, b, d) {
    const a = d.abgleich;
    if (a.fehler) {
      ziel.append(karte(null, el("p", "", App.t("builds.fehler"))));
      return;
    }
    if (!a.eingerichtet) {
      const los = knopf(App.t("builds_abgleich.einrichten"), () => App.oeffnen("charakter"), true);
      ziel.append(karte(null, el("p", "", App.t("builds_abgleich.ohne_schluessel")), mit("div", "knoepfe", los)));
      return;
    }
    if (!a.charakter) {
      ziel.append(karte(null, el("p", "", a.status === "laedt" ? t("laedt") : App.t("builds_abgleich.keine_klasse"))));
      return;
    }
    ziel.append(steuerleiste(b, a, d.eigene));
    if (a.passt === "andere_klasse") {
      ziel.append(karte(null, el("p", "", t("andere_klasse", { klasse: CharakterWahl.klasse(b.klasse) }))));
      return;
    }
    if (a.status === "laedt" && !a.zeilen.length) {
      ziel.append(karte(null, el("p", "", t("laedt"))));
      return;
    }
    if ((a.fehlende_rechte || []).length) {
      ziel.append(mit("p", "ch-status bd-rechte", el("span", "zeichen", "! "), t("rechte_fehlen", { liste: CharakterRechte.liste(a.fehlende_rechte) })));
    }
    if (a.passt === "andere_spez") ziel.append(el("p", "bd-andere-spez", t("andere_spez", { name: a.charakter.name })));
    ziel.append(ergebnisSatz(a), kacheln(a.zusammenfassung));
    const kosten = kostenKarte(a);
    if (kosten) ziel.append(kosten);
    AusruestungBild.zeichnen(ziel, bildModell(b, a), "builds");
    ziel.append(karte(null, nichtGeprueft(a), zeilenListe(b, a)));
  }

  return { laden, zeichnen };
})();

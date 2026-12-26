/* Unterreiter "Build" der Build-Seite: Linien, Traits, Fertigkeiten, Waffen, Chatcode mit Kopierknopf und
   Ausruestung. Namen und Symbole stehen fertig im Build, fehlende Bilder traegt SymbolNachladen nach. Alle Texte
   per textContent.
   - `BuildBild.zeichnen(ziel, build)`
   - `BuildBild.symbol(symbole, schluessel, klasse)`
   - `BuildBild.name(build, art, id)`
   - `BuildBild.waffenNamen(satz)` */

const BuildBild = (() => {
  const { el, mit, karte, knopf } = Dom;
  const t = (s, w) => App.t(`builds.${s}`, w);
  const tb = (s, w) => t(`bild.${s}`, w);

  /** Symbol als Bild aus den eingebetteten Symbolen; fehlt es (noch), ein leerer Platz gleicher Groesse, den
      SymbolNachladen fuellt, sobald das Bild da ist. */
  function symbol(symbole, schl, klasse) {
    const quelle = schl && Object.hasOwn(symbole || {}, schl) ? symbole[schl] : null;
    if (!quelle) {
      const platz = el("span", `${klasse} bd-leer`);
      if (schl) Object.assign(platz.dataset, { symbol: schl, symbolKlasse: klasse });
      return platz;
    }
    const bild = el("img", klasse);
    bild.src = quelle;
    bild.alt = "";
    return bild;
  }

  /** Eintrag aus `anzeige` oder null. */
  function eintrag(b, art, id) {
    const schl = `${art}:${id}`;
    return Object.hasOwn(b.anzeige || {}, schl) ? b.anzeige[schl] : null;
  }

  /** Anzeigename aus `anzeige`, ohne Eintrag ein Gedankenstrich (Design-Regel: fehlend = "-"). */
  function name(b, art, id) {
    if (art === "skill" && id === null) return tb("frei");
    const e = eintrag(b, art, id);
    if (art === "werte" && e?.name.endsWith("-")) return tb("werte_praefix", { name: e.name });
    return e ? String(e.name) : "–";
  }

  /** Symbol und Name nebeneinander; `beschriftung` steht klein darueber (z. B. "Heilung"). */
  function teil(b, art, id, klasse, beschriftung = null) {
    const e = eintrag(b, art, id);
    return mit("div", `bd-teil-eintrag ${klasse}`, symbol(b.symbole, e && e.symbol, "bd-icon"),
      mit("span", "", beschriftung ? el("span", "label", beschriftung) : null, el("span", "bd-teil-name", name(b, art, id))));
  }

  /** Eine Linie: Spezialisierung links, die drei gewaehlten Traits rechts. */
  function linie(b, spez) {
    return mit("div", "bd-linie", teil(b, "spez", spez.id, "bd-spez"),
      mit("div", "bd-traits", ...spez.traits.map((id) => teil(b, "trait", id, "bd-trait"))));
  }

  /** Waffen eines Satzes auf Deutsch: "Großschwert" oder "Axt + Schild". */
  function waffenNamen(satz) {
    const waffe = (w) => { const de = t(`waffen.${w}`); return de.startsWith("builds.") ? String(w) : de; };
    return [satz.haupt, satz.neben].filter(Boolean).map(waffe).join(" + ");
  }

  /** Waffensatz als Pill-Text: "Satz 1: Großschwert". */
  const waffenText = (satz) => `${tb("satz", { n: App.zahl(satz.satz) })}: ${waffenNamen(satz)}`;

  /** Chatcode mit Kopierknopf; die Meldung sagt, ob es geklappt hat. */
  function chatcodeTeil(b) {
    const meldung = el("p", "klein bd-meldung", "");
    meldung.setAttribute("role", "status");
    const kopieren = knopf(tb("kopieren"), async () => {
      meldung.textContent = (await Dom.kopieren(b.chatcode)) ? tb("kopiert") : tb("kopier_fehler");
    }, true);
    kopieren.classList.add("bd-kopieren");
    return mit("div", "bd-chatcode-teil", el("p", "", tb("chatcode_satz")),
      mit("div", "bd-chatcode-reihe", el("code", "bd-chatcode", b.chatcode), kopieren), meldung);
  }

  /** "Kraft, Präzision, Wildheit" aus den Attributnamen eines Werte-Eintrags. */
  function attribute(e) {
    return (e && Array.isArray(e.attribute) ? e.attribute : []).map((a) => {
      const de = t(`attribute.${a}`);
      return de.startsWith("builds.") ? String(a) : de;
    }).join(", ");
  }

  /** Zeile der Ausruestungsliste: Beschriftung links, ein oder mehrere Teile rechts ("A oder B"). */
  function ausZeile(beschriftung, inhalt) {
    return mit("div", "bd-aus-zeile", el("div", "label", beschriftung), mit("div", "bd-aus-inhalt", ...inhalt));
  }

  /** Werte je Platzgruppe: Name, Attribute und die Plaetze ("alle Teile", wenn eine Gruppe alles abdeckt). */
  function werteZeilen(b) {
    const gruppen = b.ausruestung.werte;
    return gruppen.map((g) => {
      const plaetze = gruppen.length === 1 ? tb("alle_teile")
        : g.plaetze.map((p) => { const de = App.t(`charakter_ausruestung.platz.${p}`); return de.startsWith("charakter_") ? p : de; }).join(", ");
      const werte = g.erlaubt.map((id) => mit("span", "bd-werte", el("span", "bd-teil-name", name(b, "werte", id)),
        el("span", "klein", attribute(eintrag(b, "werte", id)))));
      return ausZeile(`${tb("werte")} (${plaetze})`, oder(werte));
    });
  }

  /** Teile mit " oder " dazwischen (mehrere erlaubte Werte, Runen, Relikte). */
  function oder(teile) {
    return teile.flatMap((x, i) => (i ? [el("span", "klein", tb("oder")), x] : [x]));
  }

  /** Ausruestungsliste: Werte, Rune, Sigille je Satz, Relikt; Feinschliff zugeklappt, Essen als Empfehlung. */
  function ausruestung(b) {
    const a = b.ausruestung;
    const items = (ids) => ids.map((id) => teil(b, "item", id, ""));
    const zeilen = [
      ...werteZeilen(b),
      a.rune.length ? ausZeile(tb("rune"), oder(items(a.rune))) : null,
      ...a.sigille.map((s) => ausZeile(tb("sigille", { n: App.zahl(s.satz) }), items(s.erlaubt))),
      a.relikt.length ? ausZeile(tb("relikt"), oder(items(a.relikt))) : null,
    ];
    const fein = [["infusionen", a.infusionen], ["verbrauch", a.verbrauch]].filter(([, ids]) => ids.length);
    const feinTeil = fein.length ? mit("details", "bd-fein", el("summary", "", tb("feinschliff")),
      ...fein.map(([art, ids]) => ausZeile(tb(art), items(ids)))) : null;
    const essen = a.essen.length ? mit("div", "bd-essen", el("p", "klein", tb("essen_satz")), ausZeile(tb("essen"), oder(items(a.essen)))) : null;
    return karte(tb("ausruestung"), mit("div", "bd-aus", ...zeilen.filter(Boolean)), feinTeil, essen);
  }

  /** Haengt das Bild des Builds an `ziel`. */
  function zeichnen(ziel, b) {
    const s = b.build;
    // Widergaenger: die beiden Legenden vor den Fertigkeiten der aktiven Legende.
    const skills = mit("div", "bd-skills",
      ...(s.legenden || []).map((id) => teil(b, "legende", id, "bd-skill", tb("legende"))),
      teil(b, "skill", s.heal, "bd-skill", tb("heal")),
      ...s.utilities.map((id) => teil(b, "skill", id, "bd-skill", tb("utility"))),
      teil(b, "skill", s.elite, "bd-skill", tb("elite")));
    const waffen = mit("div", "bd-marken", ...s.waffen.map((w) => Dom.pill(waffenText(w))));
    ziel.append(
      karte(tb("linien"), mit("div", "bd-linien", ...s.spez.map((spez) => linie(b, spez)))),
      karte(tb("fertigkeiten"), skills, el("div", "label bd-waffen-titel", tb("waffen")), waffen, chatcodeTeil(b)),
      ausruestung(b));
  }

  return { zeichnen, symbol, name, waffenNamen };
})();

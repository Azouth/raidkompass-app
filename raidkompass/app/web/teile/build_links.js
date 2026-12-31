/* Hinweise rund um einen Build, die nach aussen weisen oder die Ausruestung erklaeren: Danke-Karte (Einstieg),
   Snow-Crows-Karte (Klassenseite) und -Zeile (Build-Seite), Lizenz-Fusszeile und der Satz "Braucht eigene
   Ausruestung" samt Suchnamen im Handelsposten. Adressen kennt nur Python; die Seite schickt ids und Namen.
   Texte per textContent.
   - `BuildLinks.danke(namen)`, `BuildLinks.snowcrowsKarte(plaetze, alleBuilds, zumBuild)`,
     `BuildLinks.snowcrowsZeile(platzId)`, `BuildLinks.fusszeile(b)`, `BuildLinks.ausruestung(b)`,
     `BuildLinks.ausruestungPill(b)`. */

const BuildLinks = (() => {
  const { el, mit, karte, pill, link } = Dom;
  const t = (s, w) => App.t(`builds.${s}`, w);

  /** Knopf im Fliesstext, der `methode` mit `werte` aufruft; `meldung` sagt, wenn der Browser nicht aufging. */
  function aussenLink(text, methode, werte, meldung) {
    return link(`${text} ↗`, async () => {
      const r = await App.api(methode, ...werte);
      meldung.textContent = r.fehler ? App.t("builds_ueben.link_fehler") : "";
    });
  }

  const meldungsFeld = () => {
    const m = el("span", "klein bd-meldung", "");
    m.setAttribute("role", "status");
    return m;
  };

  /** Danke-Karte unter den Klassen: ein Satz und je Ersteller ein Link zu seinem Kanal. */
  function danke(namen) {
    if (!namen.length) return null;
    const meldung = meldungsFeld();
    const links = namen.map((n) => aussenLink(t("danke.kanal", { name: n }), "builds_kanal_oeffnen", [n], meldung));
    const k = karte(t("danke.titel"), el("p", "", t("danke.satz")), mit("div", "knoepfe", ...links), meldung);
    k.classList.add("bd-danke");
    return k;
  }

  /** Eine Zeile mit Link zur Snow-Crows-Seite eines Raid-Platzes; `kurz` fuer Zeilen unter dem Kartentitel, der
      Snow Crows schon nennt. */
  function snowcrowsZeile(platzId, kurz = false) {
    if (!platzId) return null;
    const meldung = meldungsFeld();
    const text = t(kurz ? "snowcrows.ansehen" : "snowcrows.link");
    return mit("p", "klein bd-sc-zeile", aussenLink(text, "snowcrows_platz_oeffnen", [platzId], meldung), " ", meldung);
  }

  /**
   * Karte ganz unten auf der Klassenseite: je Snow-Crows-Platz Rolle und Spezialisierung mit Link. Fehlt ein eigener
   * Build, steht das dabei, und `siehe` verweist auf unseren Build, der die Aufgabe auch uebernimmt.
   */
  function snowcrowsKarte(plaetze, alleBuilds, zumBuild) {
    if (!plaetze.length) return null;
    const zeilen = plaetze.map((p) => {
      const ersatz = p.siehe ? alleBuilds.find((b) => b.id === p.siehe) : null;
      const fehlt = p.eigener ? null : el("span", "klein", t("snowcrows.kein_eigener"));
      const siehe = ersatz ? mit("span", "klein", `${t("snowcrows.siehe")} `, link(ersatz.anzeige_name, () => zumBuild(ersatz))) : null;
      const z = mit("div", "bd-sc-platz", mit("span", "bd-marken", pill(t(`rollen.${p.rolle}`), "akzent"), el("span", "", p.spezialisierung)),
        snowcrowsZeile(p.id, true), fehlt, siehe);
      z.dataset.platz = p.id;
      return z;
    });
    const k = karte(t("snowcrows.titel"), el("p", "klein", t("snowcrows.satz")), mit("div", "bd-liste", ...zeilen));
    k.classList.add("bd-snowcrows");
    return k;
  }

  /** Fusszeile bei Builds mit Inhalts-Lizenz (MetaBattle, aw2): Namensnennung, Aenderungshinweis, Quelle, Lizenz. */
  function fusszeile(b) {
    const info = b.quelle_info;
    if (!info || !info.lizenz) return null;
    const meldung = meldungsFeld();
    return mit("p", "klein bd-lizenz", t("lizenz", { quelle: t(`quelle_art.${b.quelle.art}`) }), " ",
      aussenLink(t("lizenz_quelle"), "build_link_oeffnen", [b.id, "quelle"], meldung), " · ",
      aussenLink(t("lizenz_name", { lizenz: info.lizenz }), "build_link_oeffnen", [b.id, "lizenz"], meldung), " ", meldung);
  }

  /** Pill "Eigene Ausruestung" (Zeichen und Wort), wenn der Build Werte ausserhalb des Standards braucht. */
  function ausruestungPill(b) {
    return b.sonderwerte && b.sonderwerte.length ? pill(t("bezug.pill"), "grau", "◆") : null;
  }

  /** Anzeigename eines Sonderwerts: unser Name zur Werte-id, sonst der Name aus der Build-Datei. */
  const wertName = (w) => (w.bezug.id ? t(`bezug.name.${w.bezug.id}`) : w.name);

  /**
   * Block unter den Marken der Build-Seite: "Braucht eigene Ausruestung: ..." und je Gruppe der Suchname im
   * Handelsposten oder der Hinweis, das vorhandene Teil zu behalten; dazu ein erlaubter Standard-Ersatz.
   */
  function ausruestung(b) {
    if (!b.sonderwerte || !b.sonderwerte.length) return null;
    const und = new Intl.ListFormat(App.sprache(), { type: "conjunction" });
    const gruppe = (g) => t(`bezug.gruppe.${g.gruppe}`);
    const eintraege = b.sonderwerte.map((w) => {
      const teile = w.plaetze.length;
      return t(Darstellung.jeZahl("bezug.eintrag", teile), { name: wertName(w), gruppen: und.format(w.bezug.gruppen.map(gruppe)), teile: App.zahl(teile) });
    });
    // Nur Werte, deren Handelsposten-Lage wir geprueft haben (`bezug` in raid_builds.json); bei anderen wissen wir es nicht.
    const wege = b.sonderwerte.filter((w) => w.bezug.id).flatMap((w) => {
      const name = wertName(w);
      const kaufbar = w.bezug.gruppen.filter((g) => g.kaufbar).map((g) => el("li", "",
        t("bezug.suchen", { gruppe: gruppe(g), name, suche: t(`bezug.suche.${w.bezug.id}.${g.gruppe}`) })));
      // Was es nicht exotisch gibt, steht je Wert in einer Zeile ("Ruecken und Schmuck ...").
      const fehlt = w.bezug.gruppen.filter((g) => !g.kaufbar).map(gruppe);
      return fehlt.length ? [...kaufbar, el("li", "", t("bezug.nicht_kaufbar", { gruppe: und.format(fehlt), name }))] : kaufbar;
    });
    const ersatz = b.ersatz ? el("p", "klein", t(`bezug.ersatz.${b.ersatz}`)) : null;
    return mit("div", "bd-bezug", el("p", "", t("bezug.satz", { liste: eintraege.join(", ") })), wege.length ? mit("ul", "klein bd-bezug-wege", ...wege) : null, ersatz);
  }

  return { danke, snowcrowsKarte, snowcrowsZeile, fusszeile, ausruestung, ausruestungPill };
})();

/* Liste der Boons oder Zustaende fuer den Test-Golem: je Eintrag Symbol, englischer Name wie an der Arena-Konsole,
   darunter der deutsche Spielname (nur wo er abweicht) und rechts die Stapel. `symbole` sind Bilder als
   data:-Adressen aus Python. Fehlt eines noch, steht ein Platz mit den ersten zwei Buchstaben (als Chip
   unsichtbar), den SymbolNachladen fuellt. Alles per textContent. */

const BoonListe = (() => {
  const { el, mit } = Dom;

  /** Bild oder Platz fuer SymbolNachladen (BuildBild.symbol); in der Liste traegt der Platz den Kurznamen. */
  function symbol(eintrag, symbole, kompakt) {
    const schl = typeof eintrag.symbol === "string" ? eintrag.symbol : null;
    const bild = BuildBild.symbol(symbole, schl, kompakt ? "boon-symbol klein" : "boon-symbol");
    if (bild.tagName !== "IMG") {
      bild.setAttribute("aria-hidden", "true");
      if (!kompakt) bild.textContent = eintrag.name.slice(0, 2);
    }
    return bild;
  }

  /** Eine Zeile je Eintrag. `kompakt`: nur Symbol und Name (Chips im Reiter Addons). */
  function zeichnen(eintraege, symbole, { kompakt = false } = {}) {
    const liste = Array.isArray(eintraege) ? eintraege.filter((e) => e && typeof e.name === "string") : [];
    if (kompakt) return mit("ul", "boon-chips", ...liste.map((e) => mit("li", "boon-chip", symbol(e, symbole, true), el("span", "", e.name))));
    return mit("ul", "boon-liste", ...liste.map((e) => {
      // `de` ist der Name im Spiel in der Sprache der Oberflaeche (die Uebersetzung macht aus "Macht" wieder "Might").
      const imSpiel = typeof e.de === "string" && e.de !== e.name ? el("span", "boon-de", App.t("boonliste.deutsch", { name: e.de })) : null;
      const stapel = Number.isInteger(e.stapel) ? el("span", "pill grau boon-stapel", App.t("boonliste.stapel", { anzahl: e.stapel })) : null;
      return mit("li", "boon-zeile", symbol(e, symbole, false), mit("span", "boon-name", el("b", "", e.name), imSpiel), stapel);
    }));
  }

  return { zeichnen };
})();

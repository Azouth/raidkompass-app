/* Traegt Symbole still nach, die beim Zeichnen fehlten, ohne die Seite neu zu zeichnen. Ein Platzhalter hat
   `data-symbol` und `data-symbol-klasse`.
   - `SymbolNachladen.starten(wurzel, fertig)` fragt `symbole_uris` alle `ms` ab und endet, wenn nichts mehr fehlt,
     Python nichts mehr holt oder die Platzhalter verschwunden sind. Ein neuer Start beendet den vorigen ohne
     dessen `fertig`. Nur data-URIs von Python, nie eine Adresse (CSP `img-src 'self' data:`). */

const SymbolNachladen = (() => {
  let lauf = 0; // Nummer des letzten Starts: aeltere Laeufe hoeren still auf
  let takt = null;

  const offenePlaetze = (wurzel) => [...wurzel.querySelectorAll("[data-symbol]")].filter((p) => p.isConnected);

  function einsetzen(platz, quelle) {
    if (platz.tagName === "IMG") {
      platz.src = quelle;
      platz.removeAttribute("data-symbol");
      return;
    }
    const bild = document.createElement("img");
    bild.className = platz.dataset.symbolKlasse || "";
    bild.alt = "";
    bild.src = quelle;
    platz.replaceWith(bild);
  }

  function starten(wurzel, fertig = () => {}) {
    const nr = ++lauf;
    clearTimeout(takt);
    async function fragen() {
      const offen = offenePlaetze(wurzel);
      if (!offen.length) return fertig();
      const antwort = await App.api("symbole_uris", [...new Set(offen.map((p) => p.dataset.symbol))]);
      if (nr !== lauf) return;
      if (!antwort || antwort.fehler) return fertig();
      const symbole = antwort.symbole || {};
      for (const platz of offen) {
        if (Object.hasOwn(symbole, platz.dataset.symbol)) einsetzen(platz, symbole[platz.dataset.symbol]);
      }
      if (!antwort.laedt || !offenePlaetze(wurzel).length) return fertig();
      takt = setTimeout(() => { if (nr === lauf) fragen(); }, antwort.ms);
    }
    fragen();
  }

  return { starten };
})();

/* ArenaNet-Pflichthinweis (Content Use Policy II.5): ein Baustein fuer jede Seite mit Spielinhalten, nach jedem
   Zeichnen unten in den Inhalt gesetzt, wenn die Seite in SEITEN steht. Der Wortlaut kommt aus Python
   (konfig/gw2api.json), englisch und woertlich, und steht nur als Text im Dokument. */

const ArenaNet = (() => {
  const SEITEN = ["start", "guides", "builds", "charakter", "termine", "abend", "kaempfe", "kampf", "verlauf", "addons", "gilde"];
  let text = "";
  let geladen = null; // erst beim ersten Zeichnen fragen, damit der Start der App nicht wartet

  /** Die Fusszeile als Element; kommt der Text erst nach dem Zeichnen, traegt sie ihn nach. */
  function fuss() {
    const p = Dom.el("p", "ch-arenanet arenanet-fuss", text);
    if (!text) {
      geladen = geladen || App.api("pflichthinweis").then((a) => {
        text = a && typeof a.text === "string" ? a.text : "";
      });
      geladen.then(() => { p.textContent = text; });
    }
    return p;
  }

  App.beiAnsicht(({ seite }) => {
    if (!SEITEN.includes(seite.id)) return;
    const inhalt = document.getElementById("inhalt");
    if (!inhalt.querySelector(":scope > .arenanet-fuss")) inhalt.append(fuss());
  });

  return { SEITEN, fuss };
})();

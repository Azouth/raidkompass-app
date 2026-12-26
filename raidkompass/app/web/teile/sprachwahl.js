/* Sprachwahl fuer die Einstellungen und den ersten Schritt der Einfuehrung: Chips "Wie Windows (...)" und je
   angebotene Sprache in ihrem eigenen Namen, erst ab zwei angebotenen Sprachen. Daten aus der Api `einstellungen`
   (Feld `sprache`). Wechselt die Sprache wirklich, laedt die Oberflaeche neu (kein Neustart). */

const Sprachwahl = (() => {
  const { el, mit } = Dom;
  const SEITE = "seite_nach_sprachwechsel";

  /**
   * Chips fuer `s` = {angeboten: [{code, name}], wahl, windows}; null bei weniger als zwei Sprachen. `rueck` (ein
   * Absatz) bekommt Fehler und "Gespeichert". `seite`: Kennung der Seite, die nach dem Neuladen wieder offen sein
   * soll.
   */
  function chips(s, rueck, seite) {
    if (!s || !Array.isArray(s.angeboten) || s.angeboten.length < 2) return null;
    const gruppe = mit("div", "chips");
    gruppe.setAttribute("role", "radiogroup");
    gruppe.setAttribute("aria-label", App.t("einstellungen.sprache_titel"));
    const wahlen = [[null, App.t("einstellungen.sprache_windows", { name: s.windows || "–" })],
      ...s.angeboten.map((a) => [a.code, a.name])];
    for (const [code, name] of wahlen) {
      const chip = el("button", "chip", name);
      chip.type = "button";
      chip.setAttribute("role", "radio");
      const an = code === s.wahl;
      chip.classList.toggle("an", an);
      chip.setAttribute("aria-checked", String(an));
      chip.addEventListener("click", async () => {
        const antwort = await App.api("einstellung_setzen", "sprache", code);
        if (antwort.fehler) {
          rueck.textContent = Darstellung.fehlerText(antwort.fehler);
          return;
        }
        if (antwort.sprache !== App.sprache()) {
          if (seite) sessionStorage.setItem(SEITE, seite);
          location.reload();
          return;
        }
        for (const c of gruppe.children) {
          c.classList.toggle("an", c === chip);
          c.setAttribute("aria-checked", String(c === chip));
        }
        rueck.textContent = App.t("einstellungen.gespeichert");
      });
      gruppe.append(chip);
    }
    return gruppe;
  }

  /** Seite, auf der die Sprache gerade gewechselt wurde (einmal lesbar), sonst null. */
  function seiteDanach() {
    const seite = sessionStorage.getItem(SEITE);
    sessionStorage.removeItem(SEITE);
    return seite;
  }

  return { chips, seiteDanach };
})();

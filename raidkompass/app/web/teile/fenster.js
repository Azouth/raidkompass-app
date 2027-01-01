/* Gemeinsames Geruest fuer Fenster ueber der App (Zugang, Update, Hilfe-Angebot, Mitschauen): natives <dialog> mit
   showModal. Der Browser haelt Tab im Fenster und sperrt den Hintergrund, abgedunkelt wird ueber `--schleier`.
   Esc schliesst nur Fenster mit `beiEsc`; Zugang und Pflicht-Update haben keins. */

const Fenster = (() => {
  const angaben = new WeakMap();
  // Offene Fenster, das oberste zuletzt.
  const stapel = [];
  // Elemente, die ueber jedem Fenster sichtbar bleiben (dringende Meldungen), mit ihrem Rueckweg in die Seite.
  const mitgenommen = new Map();

  const oberstes = () => stapel.at(-1) || null;
  const rang = (d) => angaben.get(d).rang;

  /** Legt Mitgenommenes ins oberste Fenster oder, ohne Fenster, zurueck an seinen Platz in der Seite. */
  function mitnehmen() {
    const oben = oberstes();
    for (const [element, heim] of mitgenommen) {
      if (oben && element.parentNode !== oben) oben.prepend(element);
      else if (!oben && element.closest("dialog.fenster")) heim(element);
    }
  }

  /** Haengt `element` an jedes offene Fenster an; `heim(element)` setzt es danach zurueck in die Seite. */
  function obenHalten(element, heim) {
    mitgenommen.set(element, heim);
    mitnehmen();
  }

  function austragen(d) {
    const i = stapel.indexOf(d);
    if (i >= 0) stapel.splice(i, 1);
    d.hidden = true;
    const huelle = document.querySelector(".huelle");
    if (huelle) huelle.inert = stapel.length > 0;
    mitnehmen();
  }

  /**
   * Neues Fenster `<dialog class="fenster ...">` an <body>, noch zu. `rang`: ein hoeherer liegt immer oben (die
   * Anmeldung vor dem Update-Angebot). `beiEsc`: was Esc tut; ohne bleibt das Fenster offen.
   */
  function anlegen(klasse, { rang: r = 0, beiEsc = null, titel = "" } = {}) {
    const d = document.createElement("dialog");
    d.className = `fenster ${klasse}`;
    d.hidden = true;
    if (titel) d.setAttribute("aria-labelledby", titel);
    angaben.set(d, { rang: r, beiEsc });
    // Tasten im Fenster gehen an Felder und Knoepfe darin, nie an die Kuerzel der App dahinter.
    d.addEventListener("keydown", (e) => e.stopPropagation());
    // Ein Fenster, das jemand anderes schliesst (close()), gilt auch hier als zu; beim Umlegen ist es gleich wieder offen.
    d.addEventListener("close", () => { if (!d.open) austragen(d); });
    document.body.append(d);
    return d;
  }

  /** Oeffnet `d` (oder holt es nach oben); Fenster mit hoeherem Rang bleiben darueber. */
  function oeffnen(d) {
    const fokus = document.activeElement;
    d.hidden = false;
    if (!d.open) d.showModal();
    const i = stapel.indexOf(d);
    if (i >= 0) stapel.splice(i, 1);
    stapel.push(d);
    // showModal legt das neue Fenster immer obenauf; hoehere kommen per Schliessen und Oeffnen wieder darueber und
    // behalten ihren Fokus.
    const hoehere = stapel.filter((x) => rang(x) > rang(d));
    for (const hoeher of hoehere) {
      hoeher.close();
      hoeher.showModal();
      stapel.splice(stapel.indexOf(hoeher), 1);
      stapel.push(hoeher);
    }
    if (hoehere.some((x) => x.contains(fokus))) fokus.focus({ preventScroll: true });
    const huelle = document.querySelector(".huelle");
    if (huelle) huelle.inert = true;
    mitnehmen();
  }

  /** Schliesst `d`; es bleibt im Dokument und kann wieder geoeffnet werden. */
  function schliessen(d) {
    if (d.open) d.close();
    austragen(d);
  }

  /** Schliesst `d` und nimmt es aus dem Dokument (Fenster, die je Anlass neu entstehen). */
  function entfernen(d) {
    if (!d) return;
    schliessen(d);
    d.remove();
  }

  /** Ersetzt den Inhalt von `d`; Mitgenommenes bleibt dabei. */
  function inhalt(d, ...kinder) {
    d.replaceChildren(...kinder);
    mitnehmen();
  }

  const offen = (d) => Boolean(d) && stapel.includes(d);

  /** Ruft `fn` einmal, sobald `d` zu ist (gleich, wenn es das schon ist); Umlegen nach oben zaehlt nicht. */
  function nachZu(d, fn) {
    if (!offen(d)) {
      fn();
      return;
    }
    d.addEventListener("close", function warten() {
      if (offen(d)) return;
      d.removeEventListener("close", warten);
      fn();
    });
  }

  // Esc und Tasten, die bei offenem Fenster ausserhalb landen (Fokus auf <body> nach einem Klick auf den Schleier).
  document.addEventListener("keydown", (e) => {
    const oben = oberstes();
    if (!oben) return;
    if (e.key === "Escape") {
      // Ohne preventDefault schliesst Chromium das Fenster beim zweiten Esc selbst, auch wenn `cancel` abgefangen wird.
      e.preventDefault();
      e.stopImmediatePropagation();
      const { beiEsc } = angaben.get(oben);
      if (beiEsc) beiEsc();
      return;
    }
    if (!oben.contains(e.target)) e.stopImmediatePropagation();
  }, true);

  return { anlegen, oeffnen, schliessen, entfernen, inhalt, offen, nachZu, obenHalten };
})();

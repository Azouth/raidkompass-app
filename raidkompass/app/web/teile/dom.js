/* Kleine DOM-Bausteine fuer Seiten mit fremden Texten (Namen von Discord, Daten vom Server). Alles geht per
   textContent hinein, nie als HTML, damit ein Name wie "<img onerror=...>" nur als Text erscheint. */

const Dom = (() => {
  /** Element mit Klasse und Text (Text nur per textContent). */
  function el(tag, klasse = "", text = null) {
    const e = document.createElement(tag);
    if (klasse) e.className = klasse;
    if (text !== undefined && text !== null) e.textContent = text;
    return e;
  }

  /** Element mit Kindern (Elemente oder Texte). */
  function mit(tag, klasse, ...kinder) {
    const e = el(tag, klasse);
    e.append(...kinder.filter((k) => k !== null && k !== undefined && k !== false));
    return e;
  }

  /**
   * Knopf mit Aktion. `inhalt` ist ein Text, ein Element oder eine Liste davon. `art` ist true fuer die Hauptaktion
   * (akzent) oder { klasse (ganze Klasse, sonst "knopf"), titel (Tooltip und Vorlesename), daten (data-Felder) }.
   */
  function knopf(inhalt, aktion, art = false) {
    const { klasse = art === true ? "knopf akzent" : "knopf", titel = "", daten = {} } = art && art !== true ? art : {};
    const k = mit("button", klasse, ...[inhalt].flat());
    k.type = "button";
    if (titel) {
      k.title = titel;
      k.setAttribute("aria-label", titel);
    }
    Object.assign(k.dataset, daten);
    if (aktion) k.addEventListener("click", aktion);
    return k;
  }

  /** Leeres Meldungsfeld (Fehler oder Rueckmeldung unter einer Aktion), versteckt bis `melden`. */
  function meldung(klasse = "", tag = "p") {
    const m = el(tag, klasse ? `zugang-meldung ${klasse}` : "zugang-meldung");
    m.setAttribute("role", "alert");
    m.hidden = true;
    return m;
  }

  /** Zeigt `text` im Meldungsfeld; ohne Text wird es wieder versteckt. */
  function melden(feld, text) {
    feld.textContent = text || "";
    feld.hidden = !text;
  }

  /**
   * Rueckfrage in `platz` (ersetzt dessen Inhalt): `teile` (Satz, Felder), dann "Ja" und "Nein". `ja` und `nein` sind
   * [Text, Aktion]; die Ja-Aktion bekommt ihren Knopf. Der Fokus liegt auf `fokus` (z. B. einem Grundfeld) oder auf
   * "Nein", damit zweimal Enter nie entscheidet. `gefahr` faerbt "Ja" rot; `zeile` setzt beide Knoepfe in eine
   * eigene Zeile. Liefert den Ja-Knopf.
   */
  function rueckfrage(platz, teile, ja, nein, { gefahr = true, fokus = null, zeile = false } = {}) {
    const jaKnopf = knopf(ja[0], () => ja[1](jaKnopf));
    if (gefahr) jaKnopf.classList.add("gefahr");
    const neinKnopf = knopf(nein[0], nein[1]);
    const knoepfe = zeile ? [mit("div", "knoepfe", jaKnopf, neinKnopf)] : [jaKnopf, neinKnopf];
    platz.replaceChildren(...[teile].flat().filter(Boolean), ...knoepfe);
    (fokus || neinKnopf).focus();
    return jaKnopf;
  }

  /**
   * Logo des Raidkompass (dieselben Bilder wie in index.html) mit `px` Kantenlaenge; der Browser waehlt ueber `sizes`
   * die passende Bildgroesse je Bildschirmdichte.
   */
  function logo(px) {
    const bild = el("img", "logo");
    bild.src = "bilder/logo-34.png";
    bild.srcset = [34, 51, 68, 102].map((g) => `bilder/logo-${g}.png ${g}w`).join(", ");
    bild.sizes = `${px}px`;
    bild.width = px;
    bild.height = px;
    bild.alt = "";
    return bild;
  }

  /** Pill mit Farbe (gruen, gelb, rot, grau, akzent) und optionalem Zeichen davor (nie nur Farbe). */
  function pill(text, farbe = "grau", zeichen = "") {
    const p = el("span", `pill ${farbe}`);
    if (zeichen) p.append(el("span", "zeichen", zeichen), " ");
    p.append(text);
    return p;
  }

  /** Karte mit Ueberschrift und Inhalt; `anim` blendet sie wie die anderen Karten ein. */
  function karte(titel, ...inhalt) {
    return mit("section", "karte anim", titel ? el("div", "karte-titel", titel) : null, ...inhalt);
  }

  /** Zeile "Beschriftung: Wert" fuer Steckbriefe. */
  function feld(label, wert) {
    return mit("div", "steckbrief-feld", el("div", "label", label), wert instanceof Node ? wert : el("div", "wert", wert));
  }

  /** Knopf, der wie ein Link im Satz aussieht (z. B. "Datenschutz lesen"). */
  function link(text, aktion) {
    const k = knopf(text, aktion);
    k.className = "text-link";
    return k;
  }

  /**
   * Fachbegriff mit "?" als Element (App.begriff liefert festes, escaptes HTML aus de.json). Das "?" steht immer,
   * weil Overlays oft neu gezeichnet werden, ohne dass die Huelle sie als neue Seite kennt.
   */
  function begriff(name, anzeige = null) {
    const huelle = document.createElement("span");
    huelle.innerHTML = App.begriff(name, anzeige, false, true);
    return huelle.firstElementChild;
  }

  /**
   * Fachbegriff mit "?" und einer Erklaerung, die nicht in de.json steht (Begriffe aus Guide-Dateien). Aufbau wie
   * App.begriff, aber nur per textContent, weil Wort und Erklaerung Daten sind.
   */
  function begriffMitText(wort, erklaerung) {
    const b = el("span", "begriff mit-hilfe");
    b.tabIndex = 0;
    b.setAttribute("role", "button");
    b.setAttribute("aria-expanded", "false");
    const trenn = wort.lastIndexOf(" ") + 1;
    const hilfe = el("span", "hilfe", "?");
    hilfe.setAttribute("aria-hidden", "true");
    b.append(wort.slice(0, trenn), mit("span", "nb", wort.slice(trenn), hilfe), el("span", "erklaerung", erklaerung));
    return b;
  }

  /**
   * Text in die Zwischenablage; true, wenn es geklappt hat. Ohne Zugriff auf die Zwischenablage (aeltere WebView)
   * der klassische Weg ueber ein verstecktes Textfeld.
   */
  async function kopieren(inhalt) {
    try {
      await navigator.clipboard.writeText(inhalt);
      return true;
    } catch {
      const feld = document.createElement("textarea");
      feld.value = inhalt;
      feld.setAttribute("readonly", "");
      feld.style.position = "fixed";
      feld.style.opacity = "0";
      document.body.append(feld);
      feld.select();
      const geklappt = document.execCommand("copy");
      feld.remove();
      return geklappt;
    }
  }

  // Hier bekommt ein Wort nie ein "?": Knoepfe, Pills, Eingaben, schon erklaerte Begriffe, Grafiken (SVG) und Namen
  // wie "Springer 2" (`.ohne-begriff`), die ein "?" mitten im Namen zerreissen wuerde.
  const OHNE_BEGRIFF = "button, .pill, input, select, textarea, label, .begriff, .knopf, h1, svg, .ohne-begriff";

  // Zugelassene Endungen einer Wortform mit `ganzeWoerter` ("Pfeile", "stacked"), keine Zusammensetzungen. Derselbe
  // Wert steht in guide_regeln.json.
  const ENDUNGEN = "(?:e|n|en|s|es|d|ed|ing)?";

  /**
   * Setzt in fertigem Text beim ersten Vorkommen je Wort ein "?" mit Erklaerung. `liste` ist eine Map Wort ->
   * Schluessel oder {erklaerung}, damit Daten nie als Objektschluessel wie "__proto__" wirken.
   */
  function begriffe(wurzel, liste, { ganzeWoerter = false, endungen = ENDUNGEN } = {}) {
    const offen = new Map(liste instanceof Map ? liste : Object.entries(liste));
    const gehen = document.createTreeWalker(wurzel, NodeFilter.SHOW_TEXT, {
      acceptNode: (n) => (n.parentElement.closest(OHNE_BEGRIFF) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT),
    });
    const knoten = [];
    while (gehen.nextNode()) knoten.push(gehen.currentNode);
    // Zugeklappter Inhalt (<details> ohne open, ausser der Zeile summary) kommt zuletzt dran, damit das "?" dort
    // steht, wo man das Wort sieht.
    const zu = (n) => (n.parentElement.closest("details:not([open]) > :not(summary)") ? 1 : 0);
    knoten.sort((a, b) => zu(a) - zu(b));
    const maskiert = (wort) => wort.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const grenze = ganzeWoerter ? "(?![\\p{L}-])" : "[\\p{L}-]*";
    const ende = ganzeWoerter ? `${typeof endungen === "string" ? endungen : ENDUNGEN}${grenze}` : grenze;
    const muster = (wort) => {
      const formen = [`${maskiert(wort)}${ende}`];
      if (/e$/i.test(wort)) formen.push(`${maskiert(wort.slice(0, -1))}ing${grenze}`);
      return new RegExp(`(?<![\\p{L}-])(?:${formen.join("|")})`, "iu");
    };
    for (let n of knoten) {
      // Ein Absatz kann mehrere Begriffe tragen: jeweils den fruehesten nehmen, dann im Rest weitersuchen.
      while (n && offen.size) {
        let erster = null;
        for (const [wort, name] of offen) {
          const t = muster(wort).exec(n.textContent);
          if (t && (!erster || t.index < erster.t.index)) erster = { wort, name, t };
        }
        if (!erster) break;
        offen.delete(erster.wort);
        const rest = n.splitText(erster.t.index);
        rest.textContent = rest.textContent.slice(erster.t[0].length);
        const name = erster.name;
        rest.before(typeof name === "string" ? begriff(name, erster.t[0]) : begriffMitText(erster.t[0], String(name.erklaerung)));
        n = rest;
      }
    }
  }

  /**
   * Liste fuer begriffe() aus Namen in begriffe.*; trifft deutsche und englische Texte. Erst aufrufen, wenn die Texte
   * geladen sind.
   */
  function begriffNamen(namen) {
    return new Map(namen.map((name) => [App.t(`begriffe.${name}.name`), name]));
  }

  return { el, mit, knopf, meldung, melden, rueckfrage, logo, pill, karte, feld, link, begriff, begriffMitText, begriffe, begriffNamen, kopieren };
})();

/* App-Huelle: Seitenleiste, Navigation, Tastenkuerzel, Verbindung zu Python und kleine Bausteine. Eine Seite
   registriert sich mit App.seite({...}); Daten kommen ueber App.api("name", ...). Fertig gezeichnet heisst
   body[data-fertig="1"], darauf warten Sichtpruefung und Tests. */

const App = (() => {
  const seiten = [];
  const ansichtHaken = [];
  let aktiveSeite = null;
  let aktiveParameter = null;
  // Verlauf wie im Browser (Maustaste 4/5, Alt+Pfeil): je Richtung hoechstens VERLAUF_MAX Eintraege {seite, parameter}.
  const VERLAUF_MAX = 30;
  const verlaufZurueck = [];
  const verlaufVor = [];
  let tabelleTexte = {};
  let eigeneSymbole = {};
  // Begriffe, die beim aktuellen Zeichnen schon vorkamen: nur das erste Vorkommen bekommt das sichtbare "?".
  const begriffeGesehen = new Set();
  // Sortierung je Tabelle (Kennung aus data-sortierbar), damit sie ein Neuzeichnen ueberlebt.
  const sortZustand = {};

  /* ---------- Symbole (Linienstil, 24x24) ---------- */
  const ICONS = {
    marke: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"><polygon points="12 2 15 9 22 9.5 16.5 14 18.5 21 12 17 5.5 21 7.5 14 2 9.5 9 9"/><circle cx="12" cy="12" r="3"/></svg>',
    uebersicht: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></svg>',
    fortschritt: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg>',
    fahrplan: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="6" cy="18" r="2.5"/><circle cx="18" cy="6" r="2.5"/><path d="M8.5 18H13a4 4 0 0 0 4-4V8.5"/></svg>',
    simulation: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>',
    start: '<svg viewBox="0 0 24 24" fill="currentColor"><polygon points="7 4 20 12 7 20 7 4"/></svg>',
    neu: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a9 9 0 1 1-3-6.7L21 8"/><path d="M21 3v5h-5"/></svg>',
    einklappen: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="11 17 6 12 11 7"/><polyline points="18 17 13 12 18 7"/></svg>',
    ausklappen: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="13 17 18 12 13 7"/><polyline points="6 17 11 12 6 7"/></svg>',
  };

  function icon(name) {
    return eigeneSymbole[name] || ICONS[name] || "";
  }

  /** Symbole der App ergaenzen: {name: "<svg ...>"}. Eigene Namen gewinnen gegen die von kern. */
  function symbole(liste) {
    eigeneSymbole = { ...eigeneSymbole, ...liste };
  }

  /* ---------- Sprache und Texte (Oberflaechentexte kommen aus JSON-Dateien der App) ---------- */

  // Sprache -> Gebiet fuer Intl: Englisch mit 24 Stunden, "Sat 19 Dec" und Punkt als Dezimalzeichen (en-GB).
  const GEBIETE = { de: "de-DE", en: "en-GB" };
  // Sprachen, in denen ein Monat als Zahl zweideutig ist ("10/12" ist in den USA der 12. Oktober): dort steht er als Wort.
  const MONAT_ALS_WORT = ["en"];
  let sprachCode = "de";
  // Eigene Texte von kern unter "kern.*"; die App ueberschreibt sie mit demselben Schluessel in ihren Texten.
  const KERN_TEXTE = {
    de: { lade: "Lade ...", menue_ausklappen: "Menü ausklappen", menue_einklappen: "Menü einklappen",
      aussehen: "Aussehen", aussehen_dunkel: "Dunkel", aussehen_hell: "Hell", aussehen_system: "Wie Windows" },
    en: { lade: "Loading ...", menue_ausklappen: "Expand menu", menue_einklappen: "Collapse menu",
      aussehen: "Appearance", aussehen_dunkel: "Dark", aussehen_hell: "Light", aussehen_system: "Match Windows" },
  };
  let ersatzTexte = {};
  const ersatzGenutzt = new Set();

  /**
   * Setzt die Sprache "de" oder "en" (Unbekanntes gilt als "de"): lang, Zahlen, Datum, Sortierung, kern-Texte. Vor
   * App.starten aufrufen; ohne Wert gibt es die aktuelle zurueck.
   */
  function sprache(code) {
    if (code !== undefined) {
      sprachCode = Object.hasOwn(GEBIETE, code) ? code : "de";
      document.documentElement.lang = sprachCode;
    }
    return sprachCode;
  }

  /**
   * Setzt den Textbaum der App (verschachteltes Objekt, Zugriff per "bereich.name"). `ersatz` ist der Baum fuer
   * fehlende Schluessel (Englisch, sonst Deutsch, sonst der Schluessel); welche er liefern musste, sagt
   * App.ersatzGenutzt().
   */
  function texte(baum, ersatz = {}) {
    tabelleTexte = baum || {};
    ersatzTexte = ersatz || {};
    ersatzGenutzt.clear();
  }

  /** Text zu einem Schluessel, Platzhalter {name} werden ersetzt. Fehlt er, steht der Schluessel da. */
  function t(schluessel, werte = {}) {
    // Reihenfolge: Texte der App, kern-Texte der Sprache, Ersatz (Stelle 2 = Rueckfall).
    const quellen = [tabelleTexte, { kern: KERN_TEXTE[sprachCode] }, ersatzTexte];
    for (const [stelle, baum] of quellen.entries()) {
      const treffer = schluessel.split(".").reduce((b, teil) => (b == null ? b : b[teil]), baum);
      if (typeof treffer !== "string") continue;
      if (stelle === 2) ersatzGenutzt.add(schluessel);
      return treffer.replace(/\{(\w+)\}/g, (_, name) => (name in werte ? String(werte[name]) : `{${name}}`));
    }
    return schluessel;
  }

  /** Wie t(), aber fuer HTML escaped. */
  function th(schluessel, werte = {}) {
    return esc(t(schluessel, werte));
  }

  /**
   * Fachbegriff mit Erklaerung: beim ersten Vorkommen je Seite mit sichtbarem "?", danach nur beim Darueberfahren.
   * `hilfe` erzwingt oder verbietet das "?", `rechts` richtet die Erklaerung rechts aus.
   */
  function begriff(name, anzeige = null, rechts = false, hilfe = null) {
    const text = anzeige ?? t(`begriffe.${name}.name`);
    const mitHilfe = hilfe ?? !begriffeGesehen.has(name);
    begriffeGesehen.add(name);
    // Letztes Wort und "?" in einer Huelle ohne Umbruch: das "?" steht nie allein in einer neuen Zeile.
    const roh = esc(text);
    const trenn = roh.lastIndexOf(" ") + 1;
    const inhalt = mitHilfe
      ? `${roh.slice(0, trenn)}<span class="nb">${roh.slice(trenn)}<span class="hilfe" aria-hidden="true">?</span></span>`
      : roh;
    return `<span class="begriff${rechts ? " rechts" : ""}${mitHilfe ? " mit-hilfe" : ""}" tabindex="0" role="button" aria-expanded="false">${inhalt}<span class="erklaerung">${th(`begriffe.${name}.erklaerung`)}</span></span>`;
  }

  /** Attribute einer Erklaerung mit Titel und Satz; null, wenn beides leer ist. */
  function erklaerAttribute(titel, satz) {
    const kopf = String(titel ?? "").trim();
    const text = String(satz ?? "").trim();
    if (!kopf && !text) return null;
    return {
      "data-erklaert": "", "data-erklaerung-titel": kopf, "data-erklaerung-satz": text,
      tabindex: "0", role: "button", "aria-expanded": "false", "aria-label": kopf || text,
    };
  }

  /**
   * Gibt einem HTML- oder SVG-Element eine Erklaerung aus Titel und Satz (Hover, Fokus, Tippen; Klick haelt sie
   * fest). Der Text wird nur als Text gesetzt. Fuer Elemente ohne eigene Klick-Aktion.
   */
  function erklaeren(el, titel, satz = "") {
    Object.entries(erklaerAttribute(titel, satz) || {}).forEach(([name, wert]) => el.setAttribute(name, wert));
    return el;
  }

  /** Wie erklaeren(), aber als Attribut-Text fuer HTML-Vorlagen: `<g ${App.erklaerung(titel, satz)}>`. */
  function erklaerung(titel, satz = "") {
    return Object.entries(erklaerAttribute(titel, satz) || {}).map(([name, wert]) => `${name}="${esc(wert)}"`).join(" ");
  }

  /* Die Erklaerung liegt in einer einzigen Ebene an <body>, nie im Element: dort schnitte sie ein Kasten mit
     overflow ab und verdeckte sie ein Dialog mit z-index. Nur in einem offenen <dialog> haengt sie an ihm, sonst
     laege sie unter dem Fenster. Offen ist hoechstens eine; `fest` heisst per Klick oder Taste geoeffnet. */
  const ERKLAERT = ".begriff, [data-erklaert]";
  // Klickbare Huellen, in denen ein Begriff nur ueber sein "?" aufklappt.
  const IN_STEUERUNG = "button, a, summary, label, .chip, .knopf, [role='button'], th[data-sort], tr.klick";
  const istErklaert = (el) => !!(el && el.matches && el.matches(ERKLAERT));
  let ebene = null;
  let anker = null;
  let fest = false;

  /** Die Ebene fuer Erklaerungen zu Element `b`: an <body> oder an dem offenen Dialog, in dem `b` steht. */
  function erklaerungsEbene(b) {
    if (!ebene) {
      ebene = document.createElement("div");
      ebene.id = "erklaerung-ebene";
      ebene.className = "erklaerung-ebene";
      ebene.setAttribute("role", "tooltip");
      ebene.hidden = true;
    }
    const ziel = b.closest("dialog[open]") || document.body;
    if (ebene.parentNode !== ziel) ziel.appendChild(ebene);
    return ebene;
  }

  /** Das "?" des Begriffs, sonst der Begriff: daran richtet sich die Erklaerung aus. */
  function ankerPunkt(b) {
    return (b.querySelector(".hilfe") || b).getBoundingClientRect();
  }

  /**
   * Legt die Erklaerung unter das "?" oder, wenn unten weniger Platz ist, darueber, und klemmt sie an die
   * Fensterraender (Abstand 8 px).
   */
  function platzieren() {
    const a = ankerPunkt(anker);
    const e = ebene.getBoundingClientRect();
    const breite = document.documentElement.clientWidth;
    const hoehe = document.documentElement.clientHeight;
    const rand = 8;
    const klemmen = (wert, max) => Math.max(rand, Math.min(wert, max - rand));
    const x = anker.classList.contains("rechts") ? a.right - e.width : a.left + a.width / 2 - e.width / 2;
    const platzUnten = hoehe - a.bottom - rand;
    const platzOben = a.top - rand;
    const y = e.height + rand <= platzUnten || platzUnten >= platzOben ? a.bottom + rand : a.top - rand - e.height;
    ebene.style.left = `${Math.round(klemmen(x, breite - e.width))}px`;
    ebene.style.top = `${Math.round(klemmen(y, hoehe - e.height))}px`;
  }

  /** Liegt das "?" noch sichtbar obenauf? Nicht, wenn es weggerollt, verdeckt oder neu gezeichnet ist. */
  function ankerSichtbar() {
    if (!anker.isConnected) return false;
    const a = ankerPunkt(anker);
    const treffer = document.elementFromPoint(a.left + a.width / 2, a.top + a.height / 2);
    // In einer Skizze zaehlt die ganze Zeichnung: die Mitte eines Rings ist Hintergrund, aber nicht verdeckt.
    const flaeche = anker.ownerSVGElement || anker;
    return !!treffer && (flaeche.contains(treffer) || ebene.contains(treffer));
  }

  /** Wandert bei jedem Bild mit dem "?" mit (Scrollen, Fenstergroesse) und schliesst, wenn es weg ist. */
  function folgen() {
    if (!anker) return;
    if (!ankerSichtbar()) { hilfenSchliessen(); return; }
    platzieren();
    requestAnimationFrame(folgen);
  }

  /** Titel und Satz eines Elements. Ein Fachbegriff hat nur den Satz, sein Name steht ja schon da. */
  function erklaerungLesen(b) {
    if (b.matches(".begriff")) return { titel: "", satz: b.querySelector(".erklaerung")?.textContent ?? "" };
    return { titel: b.getAttribute("data-erklaerung-titel") || "", satz: b.getAttribute("data-erklaerung-satz") || "" };
  }

  /** Zeigt die Erklaerung von Element `b`; `festhalten` wie ein Klick (bleibt offen ohne Maus). */
  function erklaerungZeigen(b, festhalten) {
    const lief = anker !== null;
    hilfenSchliessen();
    const e = erklaerungsEbene(b);
    const { titel, satz } = erklaerungLesen(b);
    e.replaceChildren();
    if (titel) {
      const kopf = document.createElement("strong");
      kopf.className = "titel";
      kopf.textContent = titel;
      e.append(kopf);
    }
    if (satz) e.append(satz);
    e.hidden = false;
    anker = b;
    fest = festhalten;
    b.setAttribute("aria-describedby", e.id);
    if (festhalten) { b.classList.add("offen"); b.setAttribute("aria-expanded", "true"); }
    platzieren();
    if (!lief) requestAnimationFrame(folgen);
  }

  /** Schliesst die offene Erklaerung; gibt zurueck, ob sie per Klick oder Taste geoeffnet war. */
  function hilfenSchliessen() {
    const war = anker !== null && fest;
    if (!anker) return false;
    anker.classList.remove("offen");
    anker.setAttribute("aria-expanded", "false");
    anker.removeAttribute("aria-describedby");
    anker = null;
    fest = false;
    ebene.hidden = true;
    return war;
  }

  /** Klick oder Taste: festhalten, beim zweiten Mal schliessen. */
  function umschalten(b) {
    if (anker === b && fest) hilfenSchliessen();
    else erklaerungZeigen(b, true);
  }

  /**
   * Klick (auch Tippen), Enter und Leertaste auf ein erklaertes Element klappen die Erklaerung auf. Die Behandlung
   * laeuft in der Aufnahmephase und stoppt das Ereignis, damit ein Begriff in einer klickbaren Zeile diese nicht
   * ausloest.
   */
  function hilfenVerdrahten() {
    document.addEventListener("click", (e) => {
      const b = e.target.closest && e.target.closest(ERKLAERT);
      if (!b) { hilfenSchliessen(); return; }
      // In einem Knopf, Filter-Chip, Link oder sortierbaren Spaltenkopf loest ein Klick auf das Wort den Knopf aus;
      // nur das "?" klappt die Erklaerung auf, sonst verdeckte der Begriff den ganzen Knopf.
      if (b.parentElement && b.parentElement.closest(IN_STEUERUNG) && !e.target.closest(".hilfe")) { hilfenSchliessen(); return; }
      e.stopPropagation();
      e.preventDefault();
      umschalten(b);
    }, true);
    // Hover und Tastaturfokus zeigen die Erklaerung ebenfalls, solange keine festgehalten ist.
    document.addEventListener("mouseover", (e) => {
      const b = e.target.closest && e.target.closest(ERKLAERT);
      if (b && b !== anker && !fest) erklaerungZeigen(b, false);
    });
    document.addEventListener("mouseout", (e) => {
      const b = e.target.closest && e.target.closest(ERKLAERT);
      if (b && b === anker && !fest && !b.contains(e.relatedTarget) && b !== document.activeElement) hilfenSchliessen();
    });
    document.addEventListener("focusin", (e) => {
      const b = istErklaert(e.target) ? e.target : null;
      if (b && b !== anker && !fest && b.matches(":focus-visible")) erklaerungZeigen(b, false);
    });
    document.addEventListener("focusout", (e) => {
      if (e.target === anker && !fest) hilfenSchliessen();
    });
    document.addEventListener("keydown", (e) => {
      if ((e.key === "Enter" || e.key === " ") && istErklaert(e.target)) {
        e.stopPropagation();
        e.preventDefault();
        umschalten(e.target);
      } else if (e.key === "Escape") {
        // Den Fokus abgeben, sonst bleibt die Erklaerung per Tastaturfokus sichtbar.
        const fokus = istErklaert(document.activeElement) ? document.activeElement : null;
        const war = hilfenSchliessen() || !!fokus;
        if (fokus) fokus.blur();
        if (war) e.stopPropagation();
      }
    }, true);
  }

  /** Pfeil als Form (nie nur Farbe): "hoch", "runter" oder "gleich". */
  function pfeil(richtung) {
    // Klasse nur aus der festen Liste: ein fremder Wert koennte sonst vorhandene Klassen (z. B. eines
    // Vollbild-Overlays) setzen, Escaping allein verhindert das nicht.
    const zeichen = { hoch: "▲", runter: "▼", gleich: "≈" }[richtung];
    return zeichen ? `<span class="pfeil ${richtung}" aria-hidden="true">${zeichen}</span>` : "";
  }

  /** Pill mit Pfeil vor dem Text, damit hoeher und niedriger auch ohne Farbe erkennbar sind. */
  function pfeilPill(richtung, text, farbe = "grau") {
    return `<span class="pill ${esc(farbe)}">${pfeil(richtung)} ${esc(text)}</span>`;
  }

  /**
   * Macht Tabellen sortierbar (<table data-sortierbar>, <th data-sort="zahl|text">). Sortiert wird nach data-wert,
   * sonst nach dem Text; leere Werte stehen unten, Zahlen beginnen absteigend. Die Wahl bleibt beim Neuzeichnen.
   */
  function sortierbar(wurzel) {
    wurzel.querySelectorAll("table[data-sortierbar]").forEach((tabelle) => {
      const id = tabelle.dataset.sortierbar;
      const zeilen = [...tabelle.tBodies[0].rows];
      zeilen.forEach((z, i) => { z.dataset.pos = i; });
      const koepfe = [...tabelle.querySelectorAll("thead th[data-sort]")];
      const wert = (z, spalte, art) => {
        const roh = z.cells[spalte].dataset.wert ?? z.cells[spalte].textContent.trim();
        if (roh === "" || roh === "–") return null;
        if (art !== "zahl") return roh;
        const zahlenwert = Number(roh);
        return Number.isNaN(zahlenwert) ? null : zahlenwert;
      };
      const anwenden = () => {
        const zustand = sortZustand[id];
        koepfe.forEach((th) => {
          const aktiv = zustand && zustand.spalte === th.cellIndex;
          th.setAttribute("aria-sort", aktiv ? (zustand.absteigend ? "descending" : "ascending") : "none");
        });
        if (!zustand) return;
        const art = koepfe.find((th) => th.cellIndex === zustand.spalte).dataset.sort;
        const richtung = zustand.absteigend ? -1 : 1;
        const sortiert = [...zeilen].sort((a, b) => {
          const x = wert(a, zustand.spalte, art), y = wert(b, zustand.spalte, art);
          if (x === null || y === null) return x === y ? a.dataset.pos - b.dataset.pos : x === null ? 1 : -1;
          const vergleich = art === "zahl" ? x - y : sortieren(x, y);
          return vergleich * richtung || a.dataset.pos - b.dataset.pos;
        });
        sortiert.forEach((z) => tabelle.tBodies[0].appendChild(z));
      };
      koepfe.forEach((th) => {
        th.classList.add("sortierbar");
        th.tabIndex = 0;
        const waehlen = () => {
          const alt = sortZustand[id];
          const gleich = alt && alt.spalte === th.cellIndex;
          sortZustand[id] = { spalte: th.cellIndex, absteigend: gleich ? !alt.absteigend : th.dataset.sort === "zahl" };
          anwenden();
        };
        th.addEventListener("click", waehlen);
        th.addEventListener("keydown", (e) => {
          if (e.key === "Enter" || e.key === " ") { e.preventDefault(); waehlen(); }
        });
      });
      anwenden();
    });
  }

  /* ---------- Hilfen ---------- */

  /** Zahl im Format der Sprache, fehlende Werte und Nicht-Zahlen als Gedankenstrich (nie fremder Text). */
  function zahl(wert, stellen = 0) {
    if (wert === null || wert === undefined || wert === "" || !Number.isFinite(Number(wert))) return "–";
    return Number(wert).toLocaleString(GEBIETE[sprachCode], {
      minimumFractionDigits: stellen,
      maximumFractionDigits: stellen,
    });
  }

  /**
   * Datum und Uhrzeit im Format der Sprache; `optionen` wie bei Intl.DateTimeFormat (ohne: nur Datum). `wert`: Date,
   * Millisekunden oder ISO-Text; ungueltig ergibt einen Gedankenstrich.
   */
  function datum(wert, optionen = {}) {
    const d = new Date(wert ?? NaN);
    return Number.isNaN(d.getTime()) ? "–" : new Intl.DateTimeFormat(GEBIETE[sprachCode], ohneZahlMonat(optionen)).format(d);
  }

  /** Optionen fuer Intl.DateTimeFormat, in Sprachen aus MONAT_ALS_WORT ohne Monat als Zahl. */
  function ohneZahlMonat(optionen) {
    if (!MONAT_ALS_WORT.includes(sprachCode)) return optionen;
    if (optionen.dateStyle === "short") return { ...optionen, dateStyle: "medium" };
    const wort = { day: "numeric", month: "short" };
    if (!Object.keys(optionen).length) return { ...wort, year: "numeric" };
    return ["numeric", "2-digit"].includes(optionen.month) ? { ...optionen, ...(optionen.day ? wort : { month: "short" }) } : optionen;
  }

  /** Vergleich zweier Texte nach den Regeln der Sprache, fuer liste.sort(App.sortieren). */
  function sortieren(a, b) {
    return String(a).localeCompare(String(b), sprachCode);
  }

  /**
   * Macht Text sicher fuer HTML, als Inhalt und als Attributwert. Jeder Wert, der nicht fest im Code steht, geht hier
   * durch, auch Zahlen: Daten anderer Nutzer (Spiegelansicht) haben beliebige Typen.
   */
  function esc(text) {
    return String(text ?? "").replace(/[&<>"']/g, (z) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[z]));
  }

  /** Kleine Marke mit Text; `farbe` ist eine Klasse aus theme.css (grau, gruen, gelb, rot, akzent). */
  function pill(text, farbe = "grau") {
    return `<span class="pill ${esc(farbe)}">${esc(text)}</span>`;
  }

  /** Zahl mit passender Einzahl oder Mehrzahl: anzahl(1, "Spiel", "Spiele") -> "1 Spiel". */
  function anzahl(n, einzahl, mehrzahl) {
    return `${zahl(n)} ${n === 1 ? einzahl : mehrzahl}`;
  }

  /** Reihe kleiner Kennzahl-Kacheln: [{label, wert, text, akzent}] */
  function kacheln(liste) {
    return `<div class="kacheln">${liste.map((k) => `
      <div class="kachel">
        <div class="label">${esc(k.label)}</div>
        <div class="wert ${k.akzent ? "akzent" : ""}">${esc(k.wert)}</div>
        <div class="text">${esc(k.text || "")}</div>
      </div>`).join("")}</div>`;
  }

  /** Balkendiagramm: [{name, wert, text}], Farben Akzent, Cyan, Gruen. */
  function balken(liste) {
    const farben = ["var(--akzent-hell)", "var(--cyan)", "var(--gruen)"];
    const max = Math.max(...liste.map((b) => b.wert), 1);
    return `<div class="balken-liste">${liste.map((b, i) => {
      const farbe = farben[i % farben.length];
      const breite = Math.max(1, (b.wert / max) * 100);
      return `<div class="balken-zeile">
        <div class="balken-name"><span class="punkt" style="background:${farbe}"></span>${esc(b.name)}</div>
        <div class="balken-spur"><div class="balken-fuellung" style="width:${breite}%;background:${farbe}">${esc(b.text || "")}</div></div>
      </div>`;
    }).join("")}</div>`;
  }

  /** Seitentitel mit Symbol. */
  function titel(seite) {
    return `<h1 class="seiten-titel">${icon(seite.icon)}${esc(seitenname(seite))}</h1>`;
  }

  /* ---------- Verbindung zu Python ---------- */

  // pywebview legt window.pywebview.api erst leer an und haengt die Methoden spaeter an; fertig ist
  // die Bruecke erst mit "pywebviewready". Ein frueher Aufruf scheiterte sonst mit TypeError.
  let pythonFertig = false;
  window.addEventListener("pywebviewready", () => { pythonFertig = true; }, { once: true });

  function pythonBereit(methode) {
    const api = window.pywebview && window.pywebview.api;
    if (pythonFertig || (api && typeof api[methode] === "function")) return Promise.resolve();
    return new Promise((ok) => window.addEventListener("pywebviewready", ok, { once: true }));
  }

  /** Python-Methode aufrufen. Fehler kommen als {fehler: "..."} zurueck. */
  async function api(methode, ...argumente) {
    await pythonBereit(methode);
    try {
      return await window.pywebview.api[methode](...argumente);
    } catch (e) {
      return { fehler: String(e) };
    }
  }

  /* ---------- Bewegung ---------- */

  /** Bewegung aus? Windows-Einstellung oder Einstellung der App (Klasse "ruhig" am body). */
  function ruhig() {
    return document.body.classList.contains("ruhig") || matchMedia("(prefers-reduced-motion: reduce)").matches;
  }

  /** Zeit aus einer CSS-Variablen in Millisekunden ("50ms" oder "0.25s"); eine Quelle fuer CSS und JS. */
  function cssZeit(name, standard) {
    const roh = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    const zahlenwert = parseFloat(roh);
    if (Number.isNaN(zahlenwert)) return standard;
    return roh.endsWith("ms") ? zahlenwert : zahlenwert * 1000;
  }

  const weich = (t01) => 1 - Math.pow(1 - t01, 3);

  /** Laeuft von 0 bis 1 in `dauer` ms; bei ruhiger Bewegung sofort 1. */
  function lauf(verzoegerung, dauer, schritt, sofort = false) {
    if (sofort || ruhig()) { schritt(1); return; }
    setTimeout(() => {
      const start = performance.now();
      const takt = (jetzt) => {
        const t01 = Math.min(1, (jetzt - start) / dauer);
        schritt(weich(t01));
        if (t01 < 1) requestAnimationFrame(takt);
      };
      requestAnimationFrame(takt);
    }, verzoegerung);
  }

  /**
   * Blendet "anim"-Elemente gestaffelt ein und fuellt animierte Werte (data-zahl, data-breite, data-linie,
   * data-einblenden). Gibt ein Versprechen zurueck, das nach der letzten Bewegung erfuellt wird.
   */
  function animieren(wurzel, sofort = false) {
    const stumm = sofort || ruhig();
    const versatz = cssZeit("--anim-versatz", 50);
    const dauer = cssZeit("--anim-dauer", 250);
    const karten = [...wurzel.querySelectorAll(".anim")];
    karten.forEach((k, i) => k.style.setProperty("--i", i));
    const warte = (el) => (Number(el.closest(".anim")?.style.getPropertyValue("--i")) || 0) * versatz + dauer;
    wurzel.querySelectorAll("[data-zahl]").forEach((el) => {
      const ziel = Number(el.dataset.zahl);
      const stellen = Number(el.dataset.stellen || 0);
      const nach = el.dataset.suffix || "";
      lauf(warte(el), 800, (f) => { el.textContent = zahl(ziel * f, stellen) + nach; }, stumm);
    });
    wurzel.querySelectorAll("[data-breite]").forEach((el) => {
      const setzen = () => { el.style.width = `${el.dataset.breite}%`; };
      if (stumm) setzen(); else setTimeout(setzen, warte(el));
    });
    wurzel.querySelectorAll("[data-linie]").forEach((el) => {
      el.setAttribute("pathLength", 1);
      el.style.strokeDasharray = 1;
      lauf(warte(el), 900, (f) => { el.style.strokeDashoffset = 1 - f; }, stumm);
    });
    wurzel.querySelectorAll("[data-einblenden]").forEach((el) => {
      el.style.opacity = 0;
      lauf(warte(el), 900, (f) => { el.style.opacity = f; }, stumm);
    });
    const gesamt = stumm ? 0 : karten.length * versatz + dauer + 1000;
    return new Promise((fertig) => setTimeout(fertig, gesamt));
  }

  /** Haken, der nach jedem Zeichnen einer getrennten Seite aufgerufen wird: fn({seite, parameter}). */
  function beiAnsicht(fn) {
    ansichtHaken.push(fn);
  }

  /* ---------- Navigation ---------- */

  function seite(definition) {
    seiten.push(definition);
  }

  /** Seiten, die im Menue stehen (eine Seite mit `menue: false` ist nur ein Unterbild). */
  function menuepunkte() {
    return seiten.filter((s) => s.menue !== false);
  }

  /** Anzeigename einer Seite: `titelSchluessel` aus den App-Texten, sonst `titel`. */
  function seitenname(s) {
    return s.titelSchluessel ? t(s.titelSchluessel) : s.titel;
  }

  /** Seite zu einer Kennung (`id`) oder Seitenobjekt. */
  function finden(ziel) {
    return typeof ziel === "string" ? seiten.find((s) => s.id === ziel) : ziel;
  }

  function menueZeichnen() {
    const nav = document.getElementById("navigation");
    if (!nav) return;
    const hervorgehoben = aktiveSeite && (finden(aktiveSeite.elter) || aktiveSeite);
    tippSchliessen();
    // aria-label und data-tipp tragen den Namen auch, wenn die eingeklappte Leiste nur das Symbol zeigt.
    nav.innerHTML = menuepunkte().map((s, i) => `
      <div class="nav-punkt ${s === hervorgehoben ? "aktiv" : ""}" data-index="${i}" data-seite="${esc(s.id)}" tabindex="0" role="button"
        aria-label="${esc(seitenname(s))}" data-tipp="${esc(seitenname(s))}" data-taste="${i + 1}">
        ${icon(s.icon)}<span class="name">${esc(seitenname(s))}</span><span class="taste">${i + 1}</span>
      </div>`).join("");
    nav.querySelectorAll(".nav-punkt").forEach((el) => {
      const gehen = () => oeffnen(menuepunkte()[Number(el.dataset.index)]);
      el.addEventListener("click", gehen);
      el.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); gehen(); } });
    });
  }

  /* ---------- Aussehen: Dunkel, Hell oder wie Windows ---------- */

  /* Das helle Thema steht als data-thema="hell" an <html>, dunkel ist ohne Attribut. "system" folgt der
     Windows-Einstellung. Merken kann die Wahl nur die App; sie ruft App.aussehen frueh. */
  const AUSSEHEN = ["dunkel", "hell", "system"];
  const hellGewuenscht = matchMedia("(prefers-color-scheme: light)");
  let aussehenWahl = "dunkel";

  function aussehenAnwenden() {
    const hell = aussehenWahl === "hell" || (aussehenWahl === "system" && hellGewuenscht.matches);
    if (hell) document.documentElement.dataset.thema = "hell";
    else delete document.documentElement.dataset.thema;
  }
  hellGewuenscht.addEventListener("change", aussehenAnwenden);

  /** Aussehen setzen ("dunkel", "hell" oder "system", Unbekanntes gilt als "dunkel"), wirkt sofort; gibt die Wahl zurueck. */
  function aussehen(wahl) {
    aussehenWahl = AUSSEHEN.includes(wahl) ? wahl : "dunkel";
    aussehenAnwenden();
    return aussehenWahl;
  }

  /* Glas (Unschaerfe) kostet ohne Grafikbeschleunigung fast alles (17 statt 160 Bilder je Sekunde). "auto"
     schaltet es ab, wenn WebGL nur einen Software-Renderer meldet (Klasse ohne-glas). Die Sichtpruefung setzt
     window.kernGlasVorgabe. */
  const SOFTWARE_GRAFIK = /swiftshader|basic render|llvmpipe|software/i;

  function grafikOhneBeschleunigung() {
    try {
      const gl = document.createElement("canvas").getContext("webgl");
      if (!gl) return true;
      const info = gl.getExtension("WEBGL_debug_renderer_info");
      const name = info ? gl.getParameter(info.UNMASKED_RENDERER_WEBGL) : "";
      const verlieren = gl.getExtension("WEBGL_lose_context");
      if (verlieren) verlieren.loseContext();
      return SOFTWARE_GRAFIK.test(name);
    } catch {
      return true;
    }
  }

  /** Glas "auto" (aus ohne Grafikbeschleunigung), "an" oder "aus"; wirkt sofort, gibt zurueck, ob Glas an ist. */
  function glas(wahl) {
    const an = wahl === "an" || (wahl !== "aus" && !grafikOhneBeschleunigung());
    document.documentElement.classList.toggle("ohne-glas", !an);
    return an;
  }
  glas(window.kernGlasVorgabe || "auto");

  /** Auswahl Dunkel / Hell / Wie Windows als Chips fuer eine Einstellungsseite; `merken(wahl)` nach jedem Wechsel. */
  function aussehenWahlElement(merken) {
    const gruppe = document.createElement("div");
    gruppe.className = "chips";
    gruppe.setAttribute("role", "radiogroup");
    gruppe.setAttribute("aria-label", t("kern.aussehen"));
    const zeichnen = () => {
      for (const chip of gruppe.children) {
        const an = chip.dataset.wahl === aussehenWahl;
        chip.classList.toggle("an", an);
        chip.setAttribute("aria-checked", String(an));
      }
    };
    for (const wahl of AUSSEHEN) {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "chip";
      chip.dataset.wahl = wahl;
      chip.setAttribute("role", "radio");
      chip.textContent = t(`kern.aussehen_${wahl}`);
      chip.addEventListener("click", () => {
        aussehen(wahl);
        zeichnen();
        if (merken) merken(wahl);
      });
      gruppe.append(chip);
    }
    zeichnen();
    return gruppe;
  }

  /* ---------- Einklappbare Seitenleiste ---------- */

  /* Eingeklappt zeigt die Leiste nur Symbole (body.nav-zu). Ohne Wahl entscheidet die Fensterbreite
     (--nav-zu-unter); die Wahl merkt nur die App, weil der Browser im App-Fenster nichts ueber einen Neustart
     behaelt. */
  let navWahl = null;
  let navMerken = null;
  let navSchmal = null;
  let tipp = null;

  function navZu() {
    return navWahl ?? (navSchmal ? navSchmal.matches : false);
  }

  /** Zustand an body und Umschalter schreiben. */
  function navAnwenden() {
    const zu = navZu();
    document.body.classList.toggle("nav-zu", zu);
    const knopf = document.getElementById("nav-umschalter");
    if (knopf) {
      const text = t(zu ? "kern.menue_ausklappen" : "kern.menue_einklappen");
      knopf.innerHTML = `${icon(zu ? "ausklappen" : "einklappen")}<span class="name">${text}</span>`;
      knopf.setAttribute("aria-expanded", String(!zu));
      knopf.setAttribute("aria-label", text);
      knopf.dataset.tipp = text;
    }
    tippSchliessen();
  }

  /**
   * Legt den Umschalter vor #navigation an. `optionen.eingeklappt`: gemerkte Wahl (true, false oder null fuer "nach
   * Fensterbreite"); `optionen.merken(eingeklappt)` wird nach jedem Umschalten mit der neuen Wahl gerufen.
   */
  function navEinrichten(optionen = {}) {
    const nav = document.getElementById("navigation");
    if (!nav || document.getElementById("nav-umschalter")) return;
    navWahl = typeof optionen.eingeklappt === "boolean" ? optionen.eingeklappt : null;
    navMerken = typeof optionen.merken === "function" ? optionen.merken : null;
    const knopf = document.createElement("button");
    knopf.type = "button";
    knopf.id = "nav-umschalter";
    knopf.className = "nav-umschalter";
    knopf.setAttribute("aria-controls", "navigation");
    knopf.addEventListener("click", () => {
      navWahl = !navZu();
      navAnwenden();
      if (navMerken) navMerken(navWahl);
    });
    nav.before(knopf);
    const grenze = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--nav-zu-unter"));
    if (!Number.isNaN(grenze)) {
      navSchmal = matchMedia(`(width < ${grenze}px)`);
      navSchmal.addEventListener("change", navAnwenden);
    }
    navAnwenden();
  }

  /** Name (und Taste) eines Elements der eingeklappten Leiste rechts daneben zeigen. */
  function tippZeigen(el) {
    if (!document.body.classList.contains("nav-zu")) return;
    if (!tipp) {
      tipp = document.createElement("div");
      tipp.id = "nav-tipp";
      tipp.className = "nav-tipp";
      tipp.setAttribute("role", "tooltip");
      document.body.appendChild(tipp);
    }
    tipp.replaceChildren(el.dataset.tipp);
    if (el.dataset.taste) {
      const taste = document.createElement("span");
      taste.className = "taste";
      taste.textContent = el.dataset.taste;
      tipp.append(taste);
    }
    tipp.hidden = false;
    const r = el.getBoundingClientRect();
    const oben = r.top + r.height / 2 - tipp.offsetHeight / 2;
    // Neben die Leiste, nicht neben das Symbol: sonst ragt der Hinweis in die Leiste hinein.
    tipp.style.left = `${Math.round(el.closest(".sidebar").getBoundingClientRect().right + 8)}px`;
    tipp.style.top = `${Math.round(Math.max(8, Math.min(oben, innerHeight - tipp.offsetHeight - 8)))}px`;
  }

  function tippSchliessen() {
    if (tipp) tipp.hidden = true;
  }

  function tippVerdrahten() {
    const ziel = (e) => e.target.closest && e.target.closest(".sidebar [data-tipp]");
    document.addEventListener("mouseover", (e) => { const el = ziel(e); if (el) tippZeigen(el); });
    document.addEventListener("mouseout", (e) => { const el = ziel(e); if (el && !el.contains(e.relatedTarget)) tippSchliessen(); });
    document.addEventListener("focusin", (e) => { const el = ziel(e); if (el && el.matches(":focus-visible")) tippZeigen(el); });
    document.addEventListener("focusout", (e) => { if (ziel(e)) tippSchliessen(); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") tippSchliessen(); });
    // Jeder Klick schliesst ihn, auch einer, der den Fokus nicht verschiebt (Fachbegriff-"?" per Ereignis
    // in der Sichtpruefung). Aufnahmephase, weil die Erklaerung das Ereignis dort anhaelt.
    document.addEventListener("click", tippSchliessen, true);
  }

  /** Seitentitelzeile mit Untertitel und freiem Bereich rechts (fertiges HTML). */
  function titelzeile(titelText, unter = "", rechts = "") {
    return `<div class="titelzeile anim"><div><h1>${esc(titelText)}</h1>${unter ? `<div class="unter">${esc(unter)}</div>` : ""}</div>${rechts ? `<div class="rechts">${rechts}</div>` : ""}</div>`;
  }

  /**
   * Oeffnet eine Seite (Objekt oder Kennung); `parameter` geht an laden und zeichnen. Mit still = true wird ohne
   * "Lade ..." und Einblenden neu gezeichnet; nur nicht stille Wechsel kommen in den Verlauf.
   */
  async function oeffnen(ziel, parameter = null, still = false) {
    const s = finden(ziel);
    if (!s) return;
    if (!still && aktiveSeite && (s !== aktiveSeite || JSON.stringify(parameter) !== JSON.stringify(aktiveParameter))) {
      merken(verlaufZurueck);
      verlaufVor.length = 0;
    }
    return zeigen(s, parameter, still);
  }

  /** Legt die offene Seite auf `liste`; der aelteste Eintrag faellt bei VERLAUF_MAX heraus. */
  function merken(liste) {
    liste.push({ seite: aktiveSeite, parameter: aktiveParameter });
    if (liste.length > VERLAUF_MAX) liste.shift();
  }

  /** Oeffnet den juengsten Eintrag aus `von` und legt die offene Seite auf `nach`; leerer Verlauf: nichts. */
  function blaettern(von, nach) {
    const eintrag = von.pop();
    if (!eintrag) return;
    merken(nach);
    return zeigen(eintrag.seite, eintrag.parameter, false);
  }

  /** Zur vorher geoeffneten Seite zurueck, wie "Zurueck" im Browser (Maustaste 4, Alt+Pfeil links). */
  function zurueck() {
    return blaettern(verlaufZurueck, verlaufVor);
  }

  /** Nach App.zurueck wieder vor (Maustaste 5, Alt+Pfeil rechts); nach einem neuen Wechsel nichts. */
  function vor() {
    return blaettern(verlaufVor, verlaufZurueck);
  }

  /** Zeichnet Seite `s`, ohne den Verlauf anzufassen. */
  async function zeigen(s, parameter, still) {
    aktiveSeite = s;
    aktiveParameter = parameter;
    const inhalt = document.getElementById("inhalt");
    if (!still) {
      document.body.dataset.fertig = "0";
      menueZeichnen();
    }
    const getrennt = typeof s.laden === "function";
    try {
      if (getrennt) {
        const daten = await s.laden(s, parameter);
        if (s !== aktiveSeite) return;
        inhalt.classList.toggle("still", still);
        begriffeGesehen.clear();
        await s.zeichnen(inhalt, s, daten, parameter);
        ansichtHaken.forEach((fn) => fn({ seite: s, parameter }));
        if (!still) inhalt.scrollTo(0, 0);
        await animieren(inhalt, still);
      } else {
        inhalt.innerHTML = titel(s) + `<div class="leer">${th("kern.lade")}</div>`;
        begriffeGesehen.clear();
        await s.zeichnen(inhalt, s);
      }
    } catch (e) {
      inhalt.innerHTML = titel(s) + `<div class="karte fehler">${esc(e)}</div>`;
    }
    document.body.dataset.fertig = "1";
  }

  /** Aktuelle Seite mit frischen Daten neu zeichnen, ohne Einblenden (z. B. nach neuem Kampf). */
  function aktualisieren() {
    if (aktiveSeite) return oeffnen(aktiveSeite, aktiveParameter, true);
  }

  function tastenkuerzel(ereignis) {
    const ziel = ereignis.target.tagName;
    if (ziel === "INPUT" || ziel === "SELECT" || ziel === "TEXTAREA") return;
    const richtung = { ArrowLeft: zurueck, ArrowRight: vor }[ereignis.key];
    if (richtung && ereignis.altKey && !ereignis.ctrlKey && !ereignis.metaKey && !ereignis.shiftKey) {
      // Sonst fuehrt WebView2 die eigene Verlaufsnavigation des Fensters aus.
      ereignis.preventDefault();
      richtung();
      return;
    }
    if (ereignis.ctrlKey || ereignis.altKey || ereignis.metaKey) return;
    const nummer = Number(ereignis.key);
    const punkte = menuepunkte();
    if (nummer >= 1 && nummer <= punkte.length) {
      oeffnen(punkte[nummer - 1]);
      return;
    }
    if (aktiveSeite && aktiveSeite.tasten) {
      const aktion = aktiveSeite.tasten[ereignis.key.toLowerCase()];
      if (aktion) aktion();
    }
  }

  /** Maustaste 4 (button 3) geht zurueck, 5 (button 4) vor; Chromium navigiert beim Loslassen, darum mouseup. */
  function maustaste(ereignis) {
    const richtung = { 3: zurueck, 4: vor }[ereignis.button];
    if (!richtung) return;
    ereignis.preventDefault();
    richtung();
  }

  /** Setzt Text in ein Element der Huelle; fehlt das Element, wird es uebersprungen. */
  function textSetzen(id, text) {
    const el = document.getElementById(id);
    if (el) el.textContent = text;
  }

  /**
   * Startet die Huelle. `optionen.marke` waehlt das Marken-Symbol, `start` die erste Seite, `navigation` die gemerkte
   * Wahl der Leiste ({eingeklappt, merken}).
   */
  async function starten(optionen = {}) {
    navEinrichten(optionen.navigation);
    const marke = document.getElementById("marke-icon");
    if (marke) marke.innerHTML = icon(optionen.marke || "marke");
    const info = await api("app_info");
    if (!info.fehler) {
      document.title = info.name;
      textSetzen("marke-name", info.name);
      textSetzen("marke-sub", info.untertitel);
      textSetzen("sidebar-fuss", info.version);
    }
    document.addEventListener("keydown", tastenkuerzel);
    document.addEventListener("mouseup", maustaste);
    const erste = finden(optionen.start) || menuepunkte()[0];
    if (erste) oeffnen(erste);
  }

  // Gleich beim Laden: Fachbegriffe gibt es auch in Overlays, die vor App.starten() erscheinen (Anmeldung).
  hilfenVerdrahten();
  tippVerdrahten();

  return {
    seite, oeffnen, zurueck, vor, aktualisieren, starten, api, icon, symbole, zahl, datum, sortieren, anzahl, esc, pill, kacheln,
    balken, titel, titelzeile, seiten, sprache, texte, t, th, begriff, erklaeren, erklaerung, pfeil, pfeilPill, sortierbar, animieren, ruhig, beiAnsicht,
    ersatzGenutzt: () => [...ersatzGenutzt], aussehen, aussehenWahl: aussehenWahlElement, glas, aktiveSeite: () => aktiveSeite,
  };
})();

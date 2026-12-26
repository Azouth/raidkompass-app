/* Zeichnet Datenschutzhinweis und Nutzungsbedingungen aus texte/*.json fuer Overlay, Seite und "Mein Konto". Name
   und E-Mail des Verantwortlichen kommen aus der Konfig. Alles nur als Text eingesetzt. Passt die Fassung nicht
   zur App-Sprache, gilt der deutsche Text mit einem Satz davor. */

const Datenschutz = (() => {
  const { el, mit } = Dom;
  const texte = {};
  let dateien = {}; // Rechtstext -> Datei unter texte/ (app_info.rechtstexte)
  let nurDeutschListe = []; // Rechtstexte ohne Fassung in der App-Sprache (app_info.rechtstexte_nur_deutsch)

  /** Welche Fassung je Rechtstext gilt, aus `app_info`; coach.js setzt es beim Start. Ohne Aufruf: deutsch. */
  function einstellen(info) {
    dateien = (info && info.rechtstexte) || {};
    nurDeutschListe = (info && Array.isArray(info.rechtstexte_nur_deutsch) && info.rechtstexte_nur_deutsch) || [];
  }

  /** Rechtstext `name` ("datenschutz", "nutzung") in der Fassung, die gilt; `nurDeutsch`: die App-Sprache fehlt. */
  async function laden(name = "datenschutz") {
    const datei = dateien[name] || name;
    if (!texte[datei]) texte[datei] = await (await fetch(`texte/${datei}.json`)).json();
    const angaben = await App.api("datenschutz");
    const nurDeutsch = nurDeutschListe.includes(name);
    const roh = angaben.fehler ? {} : angaben;
    return { text: texte[datei], angaben: { ...roh, stand: standText(roh.stand) }, nurDeutsch };
  }

  /**
   * Stand der Rechtstexte ("2026-12-18" in app.json) in der Sprache der App: "18. Dezember 2026", "18 December 2026".
   * Ein anderer Wert bleibt, wie er ist.
   */
  function standText(iso) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(String(iso))) return iso;
    return App.datum(`${iso}T12:00:00`, { day: "numeric", month: "long", year: "numeric" });
  }

  /** Setzt {verantwortlicher}, {anschrift}, {email}, {stand} und {arenanet} ein; fehlt ein Wert, steht "-" da. */
  function fuellen(satz, angaben) {
    return satz.replace(/\{(verantwortlicher|anschrift|email|stand|arenanet)\}/g, (_, name) => angaben[name] || "–");
  }

  /**
   * Tabelle aus der Liste `daten` mit den Spalten `spalten` (Schluessel eines Eintrags; "stufe" als Name, "nr" als
   * laufende Nummer, die eine Zeile der Haupttabelle mit ihrer Rechtsgrundlage unter "Rechtliches im Detail"
   * verbindet).
   */
  function tabelle(t, spalten, angaben = {}) {
    const wert = (eintrag, s, i) => {
      if (s === "nr") return String(i + 1);
      if (s === "stufe") return t.stufen_namen[eintrag.stufe] || "–";
      return fuellen(eintrag[s] || "–", angaben);
    };
    const kopf = mit("tr", "", ...spalten.map((s) => el("th", "", t.daten_kopf[s])));
    const zeilen = t.daten.map((e, i) => mit("tr", "", ...spalten.map((s) => el("td", s === "nr" ? "nr" : "", wert(e, s, i)))));
    return mit("div", "quer", mit("table", "tabelle dicht datenschutz-tabelle", mit("thead", "", kopf), mit("tbody", "", ...zeilen)));
  }

  /** Kasten "Was an den Server geht" fuer Mein Konto: dieselbe Liste wie im Hinweis, mit der Spalte "Wann". */
  async function datenTabelle() {
    const { text: t } = await laden();
    return tabelle(t, ["was", "wozu", "wer", "wie_lange", "stufe"]);
  }

  /** Zeichnet den ganzen Text (`datei` "datenschutz" oder "nutzung") in `ziel` (ersetzt den Inhalt). */
  async function zeichnen(ziel, datei = "datenschutz") {
    const { text: t, angaben, nurDeutsch } = await laden(datei);
    const teile = [el("p", "datenschutz-stand", fuellen(t.stand, angaben))];
    if (t.kurz) {
      teile.push(
        mit("div", "datenschutz-kurz", el("div", "karte-titel", t.kurz_titel), mit("ul", "", ...t.kurz.map((s) => el("li", "", fuellen(s, angaben))))),
        el("p", "datenschutz-rest", t.kurz_ende));
    }
    // Mitspieler ohne Raidkompass (Art. 14): derselbe Abschnitt wie auf der Server-Seite /datenschutz.
    if (t.mitspieler) {
      teile.push(mit("section", "datenschutz-abschnitt", el("h2", "", t.mitspieler.titel),
        ...t.mitspieler.absaetze.map((s) => el("p", "", fuellen(s, angaben)))));
    }
    for (const a of t.abschnitte) {
      const abschnitt = mit("section", a.hervorheben ? "datenschutz-abschnitt hervor" : "datenschutz-abschnitt", el("h2", "", a.titel));
      for (const absatz of a.absaetze || []) abschnitt.append(el("p", "", fuellen(absatz, angaben)));
      if (a.punkte) abschnitt.append(mit("ul", "", ...a.punkte.map((p) => el("li", "", fuellen(p, angaben)))));
      // Rechtsgrundlagen stehen nicht in der Haupttabelle, sondern je Nummer unter "Rechtliches im Detail".
      if (a.daten) abschnitt.append(tabelle(t, ["nr", "was", "wozu", "wer", "wie_lange"], angaben));
      if (a.rechtliches) abschnitt.append(tabelle(t, ["nr", "name", "grundlage"], angaben));
      teile.push(abschnitt);
    }
    if (nurDeutsch) {
      for (const teil of teile) teil.lang = "de"; // Vorlesen auf Deutsch
      teile.unshift(el("p", "datenschutz-stand", App.t("sprache.rechtstext_nur_deutsch")));
    }
    ziel.replaceChildren(...teile);
    Dom.begriffe(ziel, t.begriffe || {});
  }

  /**
   * Impressum aus app.json, damit es offline lesbar ist; die Online-Fassung oeffnet ein Knopf. Ganz unten steht der
   * ArenaNet-Pflichthinweis, den die Online-Fassung nicht hat.
   */
  async function impressum(ziel) {
    const { angaben: a } = await laden();
    const zeilen = ["Raidkompass", a.verantwortlicher, ...(a.anschrift || "").split(", "), `E-Mail: ${a.email || "–"}`];
    const online = Dom.knopf(App.t("datenschutz.impressum_online"), () => App.api("impressum_oeffnen"));
    ziel.replaceChildren(
      el("p", "datenschutz-stand", App.t("datenschutz.impressum_gesetz")),
      mit("p", "impressum-adresse", ...zeilen.filter(Boolean).flatMap((z, i) => (i ? [el("br"), z] : [z]))),
      el("p", "", App.t("datenschutz.impressum_post")),
      mit("div", "knoepfe", online),
      el("p", "datenschutz-stand", App.t("datenschutz.impressum_online_hinweis")),
      a.arenanet ? el("p", "klein impressum-arenanet", a.arenanet) : "",
    );
  }

  /** Fachwoerter mit "?" fuer Seiten, die ueber den Datenschutz sprechen (Mein Konto). */
  async function begriffe() {
    return (await laden()).text.begriffe || {};
  }

  return { einstellen, zeichnen, impressum, begriffe, datenTabelle };
})();

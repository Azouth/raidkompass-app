/* Unterreiter "Ausrüstung" von Mein Charakter: Zusammenfassung, "Fang hier an" und die Ausruestung als Bild mit
   dem Zustand je Platz. Befunde nur fuer Fraktale stehen zugeklappt darunter, Mengen an Infusionen nennt nur der
   Planer. Item-Namen von ArenaNet nur per textContent. */

const CharakterAusruestung = (() => {
  const { el, mit, knopf, karte, pill, link } = Dom;
  const t = (schluessel, werte) => App.t(`charakter_ausruestung.${schluessel}`, werte);
  // Farbe und Zeichen je Schwere: nie nur Farbe (Design-Regel).
  const ZEICHEN = { fehlt: ["rot", "✗"], besser: ["gelb", "↑"], hinweis: ["grau", "i"] };
  const MEHRZAHL = new Set(["sigill_fehlt", "infusion_leer"]);
  // "Fang hier an": je Teil nur der schwerste Auftrag; kleiner Rang = zuerst.
  const FANG_RANG = { platz_leer: 0, seltenheit_niedrig: 1, seltenheit_exotisch: 1, werte_fehlen: 2, rune_fehlt: 3, sigill_fehlt: 3, relikt_fehlt: 3 };
  // Wird das Teil ersetzt, sind Rune und Sigille am neuen Teil erst danach dran.
  const ERSETZEN = new Set(["platz_leer", "seltenheit_niedrig", "seltenheit_exotisch"]);
  // Aufgeklappte Befunde; die Seite zeichnet beim Nachladen neu, offene Zeilen bleiben offen.
  const offen = new Set();
  // Plaetze im Bild: Ruestung, Waffen, Schmuck (Reihenfolge egal), dazu die Waffen-Saetze [Haupthand, Nebenhand].
  const PLAETZE = ["Helm", "Shoulders", "Coat", "Gloves", "Leggings", "Boots", "WeaponA1", "WeaponA2", "WeaponB1", "WeaponB2",
    "Backpack", "Amulet", "Accessory1", "Accessory2", "Ring1", "Ring2"];
  const WAFFEN = [["WeaponA1", "WeaponA2"], ["WeaponB1", "WeaponB2"]];

  /** Seitendaten fuer den gewaehlten Charakter und die gewaehlte Vorlage. */
  function laden(auswahl) {
    return App.api("ausruestung", auswahl.name, auswahl.vorlage);
  }

  /** Deutscher Name eines API-Werts (Platz, Seltenheit); Unbekanntes bleibt als Rohwert stehen. */
  function nachschlagen(bereich, wert) {
    const text = t(`${bereich}.${wert}`);
    return text.startsWith("charakter_ausruestung.") ? String(wert ?? "") : text;
  }

  function kachel(label, wert, text) {
    return mit("div", "kachel", mit("div", "label", label), el("div", "wert", wert), el("div", "text", text));
  }

  /** Vier Kennzahlen; die Fachwoerter tragen ein "?". Fehlende Aufwertungen zaehlen Zeilen wie die Liste. */
  function kacheln(z, qual) {
    const ohne = z.relikt_geprueft ? "" : "_ohne_relikt";
    const aufwertungen = t(z.aufwertungen_fehlen ? `kachel.aufwertungen_text${ohne}` : `kachel.aufwertungen_voll${ohne}`);
    return mit("div", "kacheln",
      kachel(Dom.begriffMitText(t("kachel.aufgestiegen"), t("begriff.aufgestiegen")),
        t("kachel.aufgestiegen_wert", { n: App.zahl(z.aufgestiegen), von: App.zahl(z.plaetze) }), t("kachel.aufgestiegen_text")),
      kachel(Dom.begriffMitText(t("kachel.aufwertungen"), t("begriff.aufwertungen")), App.zahl(z.aufwertungen_fehlen), aufwertungen),
      kachel(Dom.begriff("infusionsplatz", t("kachel.infusion")), App.zahl(z.infusion_frei), t("kachel.infusion_text")),
      qual ? kachel(Dom.begriff("qual_widerstand", t("kachel.qual")), App.zahl(qual.ar),
        t("kachel.qual_text", { stufe: App.zahl(qual.bereit_bis) })) : null);
  }

  /** Ein Satz je Befund, z. B. "Kopf: keine Rune" oder "Ring 1 kannst du einstimmen". */
  function befundText(b) {
    const w = b.werte || {};
    const anzahl = Number(w.anzahl) || 1;
    return t(`befund.${b.art}${MEHRZAHL.has(b.art) && anzahl > 1 ? "_mehr" : ""}`, {
      platz: nachschlagen("platz", b.platz),
      anzahl: App.zahl(anzahl),
      seltenheit: nachschlagen("seltenheit", w.seltenheit),
      liste: (w.zaehlung || []).map((z) => `${z.name} ${App.zahl(z.anzahl)}`).join(", "),
    });
  }

  /** Klickbare Zeile mit Pfeil, Schwere als Pill mit Zeichen und Wort, darunter der aufklappbare Teil. */
  function befundZeile(b, d) {
    const schluessel = `${b.art}|${b.platz}`;
    const [farbe, zeichen] = ZEICHEN[b.schwere] || ZEICHEN.hinweis;
    const teil = (d.plaetze || []).find((p) => p.platz === b.platz);
    const pfeil = el("span", "ch-aus-pfeil", "›");
    pfeil.setAttribute("aria-hidden", "true");
    const zeile = mit("button", "ch-aus-zeile", pfeil,
      mit("span", "", el("span", "ch-aus-name", befundText(b)), teil ? el("div", "klein", teil.name) : null),
      pill(t(`schwere.${b.schwere}`), farbe, zeichen));
    zeile.type = "button";
    zeile.dataset.schwere = b.schwere;
    zeile.dataset.art = b.art;
    const schliessen = knopf(App.t("charakter.schliessen"), () => {
      zeigen(false);
      zeile.scrollIntoView({ block: "nearest" });
      zeile.focus();
    });
    // Ohne Wege (`wege` null, Konfig zum_planer) rechnet der Planer, wie viele und welche Stufe; kein eigener Weg.
    const wege = b.wege ? [el("div", "label", t("wo")), Anleitung.wege((d.wege || {})[b.wege] || {})] : [];
    const inhalt = mit("div", "karte", el("p", "", t(`erklaerung.${b.art}`)), ...wege, mit("div", "knoepfe ch-aus-schliessen", schliessen));
    const zeigen = (auf) => {
      inhalt.hidden = !auf;
      pfeil.textContent = auf ? "⌄" : "›";
      zeile.classList.toggle("offen", auf);
      zeile.setAttribute("aria-expanded", String(auf));
      if (auf) offen.add(schluessel); else offen.delete(schluessel);
    };
    zeile.addEventListener("click", () => zeigen(inhalt.hidden));
    zeigen(offen.has(schluessel));
    const block = mit("div", "ch-aus-block", zeile, inhalt);
    block.oeffnen = () => { zeigen(true); zeile.scrollIntoView({ block: "start" }); zeile.focus(); };
    return block;
  }

  /**
   * "Fang hier an": hoechstens ein Auftrag je Teil, der schwerste zuerst; ersetzt er das Teil, kommt der Rest dieses
   * Teils als "dann ... pruefen" dazu. `oeffnen(i)` zeigt Befund i (im Bild oder als Zeile).
   */
  function fangAn(befunde, oeffnen, anzahl) {
    const jeTeil = new Map();
    befunde.forEach((b, i) => {
      const rang = FANG_RANG[b.art] ?? 9;
      const liste = jeTeil.get(b.platz) || [];
      liste.push({ b, i, rang });
      jeTeil.set(b.platz, liste);
    });
    const auftraege = [...jeTeil.values()].map((liste) => {
      const [erster, ...rest] = [...liste].sort((x, y) => x.rang - y.rang || x.i - y.i);
      const danach = ERSETZEN.has(erster.b.art) ? rest.filter((r) => r.b.art in FANG_RANG && !ERSETZEN.has(r.b.art)) : [];
      const was = danach.map((r) => t(`fang_an_was.${r.b.art}`)).join(", ");
      const text = was ? t("fang_an_dann", { befund: befundText(erster.b), was }) : befundText(erster.b);
      return { ...erster, text };
    }).sort((x, y) => x.rang - y.rang || x.i - y.i);
    const zeilen = auftraege.slice(0, anzahl).map((a) => mit("li", "", link(a.text, () => oeffnen(a.i))));
    return karte(t("fang_an_titel"), mit("ol", "ch-kann", ...zeilen), el("p", "", t("fang_an_raids")));
  }

  /** Befunde nur fuer Fraktale, zugeklappt, mit dem Weg zum Planer (gleicher Charakter, gleiche Vorlage). */
  function fraktalTeil(befunde, d, zu) {
    if (!befunde.length) return null;
    return mit("details", "ch-aus-fraktale", el("summary", "", t("nur_fraktale", { n: App.zahl(befunde.length) })),
      mit("p", "", link(t("planer"), () => zu("fraktale"))),
      mit("div", "stapel", ...befunde.map((b) => befundZeile(b, d))));
  }

  /**
   * Plaetze, die der TUeV nicht prueft (Unterwasser, Werkzeuge, Jadebot), mit ihren Namen, nie still weggelassen.
   * Sind es nur solche, steht dabei, dass sie fuer Raids egal sind; unbekannte zaehlen extra.
   */
  function nichtBewertet(nb) {
    if (!nb || !nb.anzahl) return null;
    const namen = (nb.plaetze || []).map((p) => nachschlagen("platz", p));
    const unbekannt = nb.gruende.unbekannt || 0;
    if (unbekannt) namen.push(t("nicht_bewertet_unbekannt", { n: App.zahl(unbekannt) }));
    const liste = unbekannt ? namen.join(", ") : `${namen.join(", ")} ${t("raids_egal")}`;
    const text = nb.anzahl === 1 ? t("nicht_bewertet_eins", { liste }) : t("nicht_bewertet", { n: App.zahl(nb.anzahl), liste });
    return el("p", "klein ch-aus-nicht", text);
  }

  /** Kurzzeile am Kasten, z. B. "keine Rune" (ohne den Platz davor). */
  function kurzText(b) {
    const w = b.werte || {};
    const mehr = MEHRZAHL.has(b.art) && Number(w.anzahl) > 1 ? "_mehr" : "";
    return t(`kurz.${b.art}${mehr}`, { anzahl: App.zahl(Number(w.anzahl) || 1), seltenheit: nachschlagen("seltenheit", w.seltenheit) });
  }

  /**
   * Ein Kasten des Bilds: Zustand aus den Befunden des Platzes (fehlt vor geht besser vor passt). Befunde nur fuer
   * Fraktale stehen im Detail, zaehlen aber nicht fuer den Zustand.
   */
  function kasten(d, platz, zu, extra = {}) {
    const teil = (d.getragen || {})[platz];
    const alle = (d.befunde || []).filter((b) => b.platz === platz);
    const wichtig = alle.filter((b) => b.wofuer !== "fraktale");
    const stufe = wichtig.some((b) => b.schwere === "fehlt") ? "fehlt" : wichtig.some((b) => b.schwere === "besser") ? "besser" : "passt";
    const erster = wichtig.find((b) => b.schwere === stufe);
    const seltenheit = teil ? nachschlagen("seltenheit", teil.seltenheit) : "";
    // Beim Relikt sagt die Seltenheit nichts; dort steht nur, dass eins angelegt ist.
    let kurz = erster ? kurzText(erster) : platz === "Relic" && teil ? t("relikt_da") : seltenheit;
    if (erster && wichtig.length > 1) kurz = App.t("ausruestung_bild.mehr", { text: kurz, n: App.zahl(wichtig.length - 1) });
    return {
      platz,
      titel: nachschlagen("platz", platz),
      zustand: !teil && !alle.length ? "frei" : stufe,
      kurz,
      name: teil ? teil.name : null,
      unter: teil ? App.t("ausruestung_bild.seltenheit", { seltenheit }) : null,
      symbol: teil && teil.symbol ? (d.symbole || {})[teil.symbol] || null : null,
      nachladen: teil && teil.symbol && !(d.symbole || {})[teil.symbol] ? teil.symbol : null,
      zeilen: alle.map((b) => ({
        zustand: b.schwere,
        wort: t(`schwere.${b.schwere}`),
        titel: b.wofuer === "fraktale" ? t("fraktale_zeile", { titel: befundText(b) }) : befundText(b),
        inhalt: [el("p", "", t(`erklaerung.${b.art}`)), ...(b.wege ? [] : [mit("p", "", link(t("planer"), () => zu("fraktale")))])],
        wege: b.wege ? { titel: t("wo"), element: Anleitung.wege((d.wege || {})[b.wege] || {}) } : null,
      })),
      ...extra,
    };
  }

  /**
   * Modell fuer `AusruestungBild`: 16 Plaetze und das Relikt. Die Nebenhand bleibt frei, wenn die Haupthand eine
   * Zweihandwaffe traegt (aus den Item-Daten) oder wenn dort weder Teil noch Befund ist.
   */
  function bildModell(d, zu, notizen) {
    const kaesten = {};
    PLAETZE.forEach((p) => { kaesten[p] = kasten(d, p, zu); });
    WAFFEN.forEach(([haupt, neben]) => {
      kaesten[haupt].titel = App.t("ausruestung_bild.haupthand");
      kaesten[haupt].lang = nachschlagen("platz", haupt);
      kaesten[neben].titel = App.t("ausruestung_bild.nebenhand");
      kaesten[neben].lang = nachschlagen("platz", neben);
      const zweihand = Boolean((d.getragen || {})[haupt] && d.getragen[haupt].zweihand);
      if (zweihand || kaesten[neben].zustand === "frei") {
        const text = App.t(zweihand ? "ausruestung_bild.zweihand_text" : "ausruestung_bild.frei_text");
        Object.assign(kaesten[neben], {
          zustand: "frei",
          kurz: App.t(zweihand ? "ausruestung_bild.zweihand" : "ausruestung_bild.zustand.frei"),
          zeilen: [{ zustand: "frei", wort: App.t("ausruestung_bild.zustand.frei"), titel: text, inhalt: [] }],
        });
      }
    });
    // Das Relikt sieht die App nur in der aktiven Vorlage; ohne Teil und ohne Befund ist es unklar.
    const relikt = kasten(d, "Relic", zu);
    if (relikt.zustand === "frei") {
      Object.assign(relikt, { zustand: "unklar", kurz: App.t("ausruestung_bild.nicht_geprueft"),
        zeilen: [{ zustand: "unklar", wort: App.t("ausruestung_bild.zustand.unklar"), titel: t("relikt_unklar"), inhalt: [] }] });
    }
    return { titel: t("titel"), kaesten, extras: [relikt], notizen };
  }

  /** Zeichnet die Ausruestung in `ziel`; `zu(unterreiter)` wechselt zum Planer. */
  function zeichnen(ziel, d, auswahl, zu) {
    if ((d.hinweise || []).includes("unter_80")) {
      ziel.append(karte(null, el("p", "", t("unter_80"))));
      return;
    }
    const befunde = d.befunde || [];
    const allgemein = befunde.filter((b) => b.wofuer !== "fraktale");
    // Befunde ohne Platz (Werte-Mischung) bleiben klickbare Zeilen unter dem Bild.
    const ohnePlatz = allgemein.filter((b) => !b.platz);
    const bloecke = new Map(ohnePlatz.map((b) => [b, befundZeile(b, d)]));
    const notizen = [allgemein.length ? null : el("p", "ch-ok", t("leer")), nichtBewertet(d.nicht_bewertet),
      bloecke.size ? mit("div", "stapel ch-aus-ohne-platz", ...bloecke.values()) : null].filter(Boolean);
    const vorn = new Set(allgemein.map((b) => b.platz)).size > d.fang_an;
    const platzhalter = el("div");
    ziel.append(kacheln(d.zusammenfassung, d.qual_widerstand), platzhalter);
    const bild = AusruestungBild.zeichnen(ziel, bildModell(d, zu, notizen), "charakter");
    const oeffnen = (i) => {
      const b = allgemein[i];
      if (b.platz && bild.hat(b.platz)) bild.waehlen(b.platz);
      else bloecke.get(b).oeffnen();
    };
    if (vorn) platzhalter.replaceWith(fangAn(allgemein, oeffnen, d.fang_an));
    else platzhalter.remove();
    const fraktale = fraktalTeil(befunde.filter((b) => b.wofuer === "fraktale"), d, zu);
    if (fraktale) ziel.append(karte(null, fraktale));
  }

  return { laden, zeichnen };
})();

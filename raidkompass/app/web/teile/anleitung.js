/* Weg-Karte "Wo bekomme ich das?" aus `bezugswege` (Python). `Anleitung.karte(weg)` zeichnet eine Karte,
   `Anleitung.wege(...)` laesst nur den guenstigsten Weg offen. Warnungen stehen mit "!" und Wort, nie nur als
   Farbe. Texte nur per textContent, auch Zahlen. */

const Anleitung = (() => {
  const { el, mit, pill } = Dom;
  const t = (s, w) => App.t(`anleitung.${s}`, w);
  const OFFEN = 1;

  function mengeText(menge, bis) {
    const n = App.zahl(menge);
    return bis ? t("spanne", { von: n, bis: App.zahl(bis) }) : n;
  }

  /**
   * Kostenzeilen: Gold, gebundene Waehrungen, Zutaten und Stand des Preises. Fehlt ein Preis (`kosten.offen`), steht
   * das in der Liste und die Summe heisst Teilsumme.
   */
  function kosten(weg) {
    const a = weg.anzeige;
    const zeilen = [];
    if (a.kupfer.bis > 0) zeilen.push(el("li", "", Geld.spanne(a.kupfer.von, a.kupfer.bis)));
    for (const w of a.waehrungen) {
      const text = `${mengeText(w.menge, w.bis)} ${w.name}`;
      zeilen.push(el("li", "", w.hast === null ? text : `${text} (${t("hast", { n: App.zahl(w.hast) })})`));
    }
    for (const z of a.zutaten) zeilen.push(el("li", "", `${App.zahl(z.menge)} ${z.name}`));
    const offen = (weg.kosten && weg.kosten.offen) || [];
    for (const name of offen) zeilen.push(el("li", "", t("offen", { name })));
    if (!zeilen.length) zeilen.push(el("li", "", t("kostenlos")));
    // Live-Preise tragen die Abrufzeit als Zeitstempel (Sekunden), Richtwerte ihr Datum.
    const stand = a.kupfer.bis > 0
      ? el("p", "klein", a.kupfer.live ? t("live", { stand: Darstellung.datum(a.kupfer.zeit * 1000, true) })
        : t("richtwert", { stand: Darstellung.tagOder(a.kupfer.stand) }))
      : null;
    return [el("div", "label", t(offen.length ? "kosten_teil" : "kosten")), mit("ul", "anl-kosten", ...zeilen), stand];
  }

  /** Saison, Ende und Rest eines Angebots im Gewoelbe des Zauberers. */
  function gewoelbe(v) {
    if (!v) return null;
    const rest = v.rest === null || v.rest === undefined
      ? t("vault_grenze", { grenze: App.zahl(v.grenze) })
      : t("vault_rest", { rest: App.zahl(v.rest), grenze: App.zahl(v.grenze) });
    return el("p", "klein anl-vault", `${t("vault", { saison: v.saison, ende: Darstellung.tagOder(v.saison_ende) })}. ${rest}`);
  }

  function marken(weg) {
    const a = weg.anzeige;
    const liste = [];
    if (a.aus_bestand) liste.push(pill(t("aus_bestand"), "gruen", "✓"));
    if (weg.teuer) liste.push(pill(t("teurer"), "gelb", "!"));
    for (const f of a.fehlt) liste.push(pill(t(`fehlt_${f}`), "grau", "–"));
    return liste.length ? mit("p", "anl-marken", ...liste.flatMap((p, i) => (i ? [" ", p] : [p]))) : null;
  }

  /**
   * Alle Quellen in einer Zeile, je Abrufdatum zusammengefasst, zugeklappt: die Namen sind oft englisch und fuer die
   * Anleitung nicht noetig.
   */
  function quellenZeile(quellen) {
    if (!quellen.length) return null;
    const jeDatum = new Map();
    for (const q of quellen) jeDatum.set(q.abgerufen, [...(jeDatum.get(q.abgerufen) || []), q.titel]);
    const teile = [...jeDatum].map(([tag, titel]) => t("quelle", { titel: titel.join(" · "), datum: Darstellung.tagOder(tag) }));
    return mit("details", "anl-quellen", el("summary", "klein", t("quellen")), el("p", "klein anl-quelle", teile.join("; ")));
  }

  /**
   * Eine Warnung als Satz mit "! Achtung:", mehrere als Liste unter "! Achtung". Die Reihenfolge kommt aus wege.json,
   * der Verlust steht zuerst.
   */
  function warnungenTeil(liste) {
    const zeichen = () => el("span", "zeichen", "!");
    if (liste.length === 1) return [mit("p", "anl-warnung", mit("strong", "", zeichen(), ` ${t("achtung")}: `), liste[0])];
    if (!liste.length) return [];
    return [mit("div", "anl-warnung anl-achtung", mit("strong", "", zeichen(), ` ${t("achtung")}`),
      mit("ul", "", ...liste.map((w) => el("li", "", w))))];
  }

  /** Karte zu einem Weg mit `anzeige` aus bezugswege; eigene Karte, damit sich Wege klar trennen. */
  function karte(weg) {
    const warnungen = warnungenTeil(weg.warnungen || []);
    const voraussetzungen = (weg.voraussetzungen || []).length
      ? [el("div", "label", t("voraussetzungen")), mit("ul", "anl-voraus", ...weg.voraussetzungen.map((v) => el("li", "", v.text)))]
      : [];
    const quellen = quellenZeile(weg.quellen || []);
    const karteEl = mit(
      "section",
      "karte anl-karte",
      el("div", "karte-titel", weg.titel),
      marken(weg),
      ...kosten(weg),
      gewoelbe(weg.anzeige.vault),
      ...voraussetzungen,
      ...warnungen,
      // Ort und Schritte als ein Abschnitt: der Ort ist der Anfang der Anleitung.
      el("div", "label", t("schritte")),
      el("p", "anl-ort", t("ort", { ort: weg.ort })),
      mit("ol", "anl-schritte", ...(weg.schritte || []).map((s) => el("li", "", s))),
      quellen,
    );
    karteEl.dataset.weg = String(weg.id);
    return karteEl;
  }

  /** Wege einer Art: die ersten OFFEN guenstigen offen (1), der Rest unter "Weitere Wege (n)". */
  function wege(ergebnis) {
    const guenstig = ergebnis.guenstig || [];
    const rest = [...guenstig.slice(OFFEN), ...(ergebnis.teurer || [])];
    const teile = guenstig.slice(0, OFFEN).map(karte);
    if (!guenstig.length && !rest.length) teile.push(el("p", "", t("keine")));
    if (rest.length) {
      teile.push(mit("details", "anl-weitere", el("summary", "", t("weitere", { n: rest.length })), ...rest.map(karte)));
    }
    if (ergebnis.ausgeblendet) teile.push(el("p", "klein", t("ausgeblendet", { n: ergebnis.ausgeblendet })));
    return mit("div", "anl-wege", ...teile);
  }

  return { karte, wege };
})();

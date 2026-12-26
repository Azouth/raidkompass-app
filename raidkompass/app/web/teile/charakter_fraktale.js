/* Unterreiter "Fraktale" von Mein Charakter: Qual-Widerstand-Planer mit empfohlenem Weg und, falls billiger, einer
   Mischung aus Kaufen, Herstellen und Relikten. Betraege kommen in ganzen Kupfer, `Geld.summe` und `Geld.genau`
   formatieren sie. Alle Texte per textContent. */

const CharakterFraktale = (() => {
  const { el, mit, knopf, karte, pill } = Dom;
  const T = "charakter_fraktale";
  const SCHMIEDE = new Set(["ring_einstimmen", "ring_infundieren", "ruecken_infundieren"]);
  // Fachwoerter mit "?" (Schluessel in begriffe.*, das Wort ist dort der Name), je Wort beim ersten Vorkommen.
  const BEGRIFFE = ["qual_infusion", "einstimmen", "infundieren", "relikte", "vorlage", "mischung"];
  let ziel = { name: null, stufe: null }; // gewaehlte Zielstufe gilt nur fuer diesen Charakter

  const t = (schluessel, werte) => App.t(`${T}.${schluessel}`, werte);

  /** Name eines Platzes ("Ring 1") wie im Unterreiter Ausruestung; unbekannte Plaetze wie geliefert. */
  function platz(slot) {
    const name = App.t(`charakter_ausruestung.platz.${slot}`);
    return name.startsWith("charakter_ausruestung.") ? slot : name;
  }

  /** "+5, +5" fuer eine Liste von Stufen. */
  const stufen = (liste) => liste.map((s) => `+${s}`).join(", ");

  /** "4 × +5, 1 × +7" fuer eine Liste von Stufen. */
  function gezaehlt(liste) {
    const anzahl = new Map();
    for (const s of liste) anzahl.set(s, (anzahl.get(s) || 0) + 1);
    return [...anzahl].map(([s, n]) => `${n} × +${s}`).join(", ");
  }

  /** Billigerer Preis eines Wegs: mit Herstellen, wenn das billiger ist (wie in Python). */
  const bester = (summe) => (summe.kupfer_herstellen == null ? summe.kupfer : summe.kupfer_herstellen);

  /** Kosten eines Schritts als Pills: Geld und Relikte getrennt, nie nur Farbe. */
  function kosten(kupfer, relikte) {
    const teile = [pill(Geld.summe(kupfer), "grau")];
    if (relikte) teile.push(pill(t("relikte", { wert: App.zahl(relikte) }), "akzent"));
    return teile;
  }

  /** Aufklappbare Anleitung zu einem Weg (fehlt der Weg noch, ein kurzer Satz). Unten "Schließen", das zur
      Ueberschrift zurueckspringt: im kleinen Fenster liegt sie nach dem Lesen weit oben. */
  function anleitung(weg, beschriftung = t("anleitung")) {
    if (!weg) return mit("details", "ch-fr-anleitung", el("summary", "", beschriftung), el("p", "klein", t("anleitung_fehlt")));
    const titel = el("summary", "", beschriftung);
    const auf = mit("details", "ch-fr-anleitung", titel, Anleitung.karte(weg));
    auf.append(mit("div", "knoepfe", knopf(App.t("charakter.schliessen"), () => {
      auf.open = false;
      titel.scrollIntoView({ block: "nearest" });
      titel.focus();
    })));
    return auf;
  }

  /** Titel eines Schritts. */
  function titel(s) {
    return t(`schritt.${s.art}`, { platz: platz(s.platz), anzahl: s.anzahl, stufe: s.stufe });
  }

  /** Woher die Infusionen einer Stufe kommen: "11 beschaffen, 2 vorhanden". Kaufen oder Herstellen
      entscheidet erst der Vergleich darunter; ist der Bestand nicht lesbar, steht das hier statt "0". */
  function herkunft(s, bestandUnbekannt) {
    const teile = [];
    if (s.kaufen) teile.push(t("herkunft_kaufen", { n: s.kaufen }));
    if (s.bestand) teile.push(t("herkunft_bestand", { n: s.bestand }));
    if (s.wieder) teile.push(t("herkunft_wieder", { n: s.wieder }));
    if (bestandUnbekannt) teile.push(t("herkunft_unbekannt"));
    return teile.join(", ");
  }

  /** Kaufen und Herstellen nebeneinander, der billigere Weg zuerst und markiert. */
  function zweiWege(s) {
    const kaufen = { name: t("weg_kaufen"), kupfer: s.kupfer, anleitung: s.anleitung, billiger: false, zutaten: null };
    const wege = [kaufen];
    if (s.herstellen) {
      const h = s.herstellen;
      const zutaten = t("herstellen_zutaten", { stufe: h.vorstufe, vorstufe: Geld.genau(h.vorstufe_kupfer), reagens: Geld.genau(h.reagens_kupfer) });
      wege.push({ name: t("weg_herstellen"), kupfer: h.kupfer, anleitung: h.anleitung, billiger: h.billiger, zutaten });
      kaufen.billiger = !h.billiger && h.kupfer > s.kupfer;
      if (h.billiger) wege.reverse();
    }
    return mit("div", "kacheln ch-fr-wege", ...wege.map((w) =>
      mit("div", "kachel ch-fr-weg",
        mit("div", "ch-recht", el("strong", "", w.name), pill(Geld.summe(w.kupfer), "grau"),
          w.billiger ? pill(t("billiger"), "gruen", "✓") : null),
        w.zutaten ? el("p", "klein", w.zutaten) : null,
        anleitung(w.anleitung, `${t("anleitung")}: ${w.name}`))));
  }

  /** Hervorgehobener Satz mit "!" davor (nie nur Farbe). */
  function warnung(text) {
    return mit("p", "ch-status ch-fr-warnung", el("span", "", "! "), text);
  }

  /** Plaetze mit unbekannter Infusion, die ein Weg ueberschreibt (Summe ueber alle Teile). */
  const unbekannt = (teile) => teile.reduce((n, x) => n + x.unbekannt, 0);

  /**
   * Kasten "Wichtig:" vor Schritt 1: welche eingesetzten Infusionen der Weg ueberschreibt. Teile stehen als Liste mit
   * Anzahl, weil Platznamen wie "Waffe 1, Haupthand" selbst ein Komma enthalten.
   */
  function ersetztKasten(ersetzt, teile) {
    if (!ersetzt.length && !unbekannt(teile)) return null;
    const bekannt = teile.filter((x) => x.anzahl).map((x) =>
      el("li", "", x.anzahl > 1 ? t("teil_anzahl", { platz: platz(x.platz), n: x.anzahl }) : platz(x.platz)));
    const fremd = teile.filter((x) => x.unbekannt).map((x) => {
      const text = t(x.unbekannt > 1 ? "ersetzt_unbekannt_n" : "ersetzt_unbekannt", { n: x.unbekannt, platz: platz(x.platz) });
      return el("li", "", ersetzt.length ? t("ersetzt_dazu", { text }) : text);
    });
    const satz = ersetzt.length ? t("ersetzt_wichtig", { liste: gezaehlt(ersetzt) }) : t("ersetzt_wichtig_unbekannt");
    const kasten = mit("div", "ch-fr-wichtig",
      mit("p", "", el("strong", "", `! ${t("wichtig")} `), satz), mit("ul", "", ...bekannt, ...fremd));
    kasten.setAttribute("role", "note");
    return kasten;
  }

  /** Nummerierte Schritte; die Schmiede-Warnung steht einmal darueber, nicht an jedem Schmiede-Schritt. */
  function schritteListe(schritte, d) {
    const schmiede = schritte.some((s) => SCHMIEDE.has(s.art)) ? warnung(t("warnung_schmiede")) : null;
    const unbekannt = d.hinweise.includes("bestand_unbekannt");
    return [schmiede, mit("div", "ch-fr-schritte", ...schritte.map((x, i) => schritt(x, i + 1, unbekannt)))];
  }

  /** Ein nummerierter Schritt mit Kosten, Pruefhinweisen und Anleitung. */
  function schritt(s, nr, bestandUnbekannt) {
    const kopf = mit("div", "ch-recht", el("span", "ch-schritt-titel", `${nr}. ${titel(s)}`));
    const inhalt = [];
    if (s.art === "infusion_kaufen") {
      if (s.teuer) kopf.append(pill(t("teuer"), "gelb", "!"));
      inhalt.push(el("p", "klein", herkunft(s, bestandUnbekannt)));
      if (s.kaufen) inhalt.push(zweiWege(s));
    } else {
      kopf.append(...kosten(s.kupfer, s.relikte));
    }
    if (s.verloren && s.verloren.length) {
      const schluessel = s.verloren.length === 1 ? "verloren" : "verloren_mehr";
      inhalt.push(el("p", "klein", t(schluessel, { liste: stufen(s.verloren), platz: platz(s.platz) })));
    }
    if (s.pruefen && s.pruefen.length) {
      const liste = s.pruefen.map((p) => t(`voraussetzung.${p}`)).join(", ");
      inhalt.push(el("p", "klein", t("pruefen", { liste })));
    }
    if (s.art !== "infusion_kaufen") inhalt.push(anleitung(s.anleitung));
    const block = mit("div", "ch-schritt", kopf, ...inhalt);
    block.dataset.art = s.art;
    return block;
  }

  /** Kopf: Kacheln und der Satz "Du hast X Qual-Widerstand. Das reicht bis Stufe Y." */
  function kopfKarte(d) {
    const kacheln = el("div");
    kacheln.innerHTML = App.kacheln([
      { label: t("kachel_ar"), wert: App.zahl(d.ar), akzent: true },
      { label: t("kachel_bereit"), wert: App.zahl(d.bereit_bis) },
      { label: t("kachel_stufe"), wert: d.fraktalstufe == null ? t("stufe_unbekannt") : App.zahl(d.fraktalstufe) },
      {
        label: t("kachel_plaetze"), wert: App.zahl(d.plaetze.jetzt),
        text: d.plaetze.danach > d.plaetze.jetzt ? t("kachel_plaetze_text", { n: d.plaetze.danach }) : "",
      },
    ]);
    const [vor, nach = ""] = t("satz_ar", { ar: App.zahl(d.ar), stufe: d.bereit_bis }).split("{begriff}");
    const satz = mit("p", "", vor, Dom.begriff("qual_widerstand"), nach);
    const unbekannt = d.nicht_bewertet ? el("p", "klein", d.nicht_bewertet === 1 ? t("nicht_bewertet_eins") : t("nicht_bewertet", { n: d.nicht_bewertet })) : null;
    return karte(null, kacheln.firstElementChild, satz, unbekannt);
  }

  /** Zielwahl: Fraktalstufe in den Grenzen aus Python (qualwiderstand.json ziel), Rechnen per Knopf oder Enter. */
  function zielKarte(d, auswahl) {
    const { min, max } = d.ziel_grenzen;
    const feld = el("input");
    feld.id = "ch-fr-ziel";
    feld.type = "number";
    feld.min = String(min);
    feld.max = String(max);
    feld.value = String(d.ziel);
    const label = el("label", "label", t("ziel_feld"));
    label.htmlFor = feld.id;
    const rechnen = () => {
      const wert = Math.round(Number(feld.value));
      if (!Number.isFinite(wert) || wert < min || wert > max) { feld.value = String(d.ziel); return; }
      ziel = { name: auswahl.name, stufe: wert };
      App.aktualisieren();
    };
    feld.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); rechnen(); } });
    const vorschlag = d.fraktalstufe == null ? t("ziel_standard_ohne", { stufe: d.ziel_standard })
      : t("ziel_standard", { stufe: d.ziel_standard });
    const leiste = mit("div", "steuerleiste", mit("div", "feld", label, feld), knopf(t("ziel_knopf"), rechnen, true));
    const bedarf = t("ziel_bedarf", { stufe: d.ziel, bedarf: App.zahl(d.bedarf) });
    const lage = d.fehlt === 0 ? t("erreicht") : d.erreichbar ? t("fehlt", { fehlt: App.zahl(d.fehlt) })
      : d.plaetze.danach === 0 && !d.leer.length && !d.nicht_aufgestiegen.length ? t("keine_plaetze") : t("nicht_erreichbar");
    const satz = mit("p", d.fehlt === 0 ? "ch-ok" : "ch-status", `${bedarf} ${lage}`);
    satz.setAttribute("role", "status");
    return karte(null, leiste, el("p", "klein", vorschlag), satz);
  }

  /**
   * Leere Plaetze (nichts angelegt) und Teile unter Aufgestiegen: beide haben keinen Infusionsplatz. Die Karte steht
   * vor dem Weg, weil Teile holen billiger ist als teure Infusionen (Python: `zuerst_besorgen`).
   */
  function leerKarte(d) {
    if (!d.leer.length && !d.nicht_aufgestiegen.length) return null;
    const folge = !d.zuerst_besorgen ? null
      : el("p", "ch-status", t(d.erreichbar ? "leer_zuerst_teuer" : "leer_zuerst_nicht"));
    const art = d.leer.length ? "leer" : "unter";
    // Semikolon, weil Platznamen selbst ein Komma haben ("Waffe 1, Haupthand").
    const liste = (schluessel, plaetze) => plaetze.length
      ? el("p", "", t(schluessel, { liste: plaetze.map(platz).join("; ") })) : null;
    return karte(t(d.zuerst_besorgen ? `${art}_titel_zuerst` : `${art}_titel`),
      liste("leer_liste", d.leer), liste("unter_liste", d.nicht_aufgestiegen),
      el("p", "", t(d.leer_bringt === 1 ? "leer_bringt_eins" : "leer_bringt", { n: App.zahl(d.leer_bringt) })), folge);
  }

  /** "+7 und +8" fuer eine Liste von Stufen. */
  function stufenUnd(liste) {
    const teile = liste.map((s) => `+${s}`);
    return teile.length < 2 ? teile.join("") : `${teile.slice(0, -1).join(", ")} ${t("und")} ${teile.at(-1)}`;
  }

  /** Geld und Relikte eines Wegs gleich gross nebeneinander ("24,15 Gold + 600 Relikte"). */
  function betrag(kupfer, relikte) {
    return [el("span", "", Geld.summe(kupfer)), relikte ? el("span", "", ` ${t("plus_relikte", { relikte: App.zahl(relikte) })}`) : null];
  }

  /** Summe des empfohlenen Wegs gross; darunter Kaufen und Herstellen, wenn Herstellen billiger ist. */
  function summeKachel(d) {
    const s = d.summe;
    const unbekannt = s.relikte && d.hinweise.includes("relikte_unbekannt") ? el("div", "text", t("vergleich_relikte_unbekannt")) : null;
    const wege = s.kupfer_herstellen == null ? [] : [el("div", "text", t("vergleich_kaufen", { gold: Geld.summe(s.kupfer) })),
      el("div", "text", t("vergleich_herstellen", { gold: Geld.summe(s.kupfer_herstellen) }))];
    return mit("div", "kachel ch-fr-summe", el("div", "label", t("summe_titel")),
      mit("div", "wert", ...betrag(bester(s), s.relikte)), ...wege, unbekannt);
  }

  /**
   * "13 Plaetze: 9 frei, 4 × +5 belegt. 13 × +9 = 117, du brauchst 115." Zeigt, warum auch belegte Plaetze neu
   * gefuellt werden. Frei und belegt rechnet Python nach den Schmiede-Schritten, zusammen ergeben sie die Plaetze.
   */
  function platzRechnung(d) {
    if (!d.belegung.length) return null;
    const p = d.plaetze;
    const belegt = [gezaehlt(p.belegt), p.unbekannt ? t("platz_unbekannt", { n: p.unbekannt }) : ""].filter(Boolean).join(", ");
    const werte = { plaetze: App.zahl(p.danach), frei: App.zahl(p.frei), belegt };
    const plaetze = t(belegt ? "platz_frei_belegt" : "platz_frei", werte);
    const summe = d.belegung.reduce((a, b) => a + b, 0);
    const rechnung = t("platz_summe", { rechnung: gezaehlt([...d.belegung].reverse()), summe: App.zahl(summe), bedarf: App.zahl(d.bedarf) });
    return el("p", "ch-fr-platz", `${plaetze} ${rechnung}`);
  }

  /**
   * Die Mischung klein unter der Empfehlung: Summe, Kaufpreis, Ersparnis; Schritte zugeklappt. +9 bleibt die
   * Empfehlung, die Mischung ist nur der billigere Notweg.
   */
  function mischung(d) {
    const m = d.mischung;
    if (!m) return null;
    const s = m.summe;
    const kauf = s.kupfer_herstellen == null ? null
      : mit("p", "klein", t("guenstiger_kauf", { summe: `${Geld.summe(s.kupfer)}${s.relikte ? ` ${t("plus_relikte", { relikte: App.zahl(s.relikte) })}` : ""}` }));
    // Ersetzt die Mischung dieselben Infusionen, genuegt der Verweis auf den Kasten oben.
    const gleich = gezaehlt(m.ersetzt) === gezaehlt(d.ersetzt) && unbekannt(m.ersetzt_teile) === unbekannt(d.ersetzt_teile);
    const verweis = m.ersetzt.length ? t("mischung_ersetzt", { liste: gezaehlt(m.ersetzt) }) : t("mischung_ersetzt_unbekannt");
    const ersetzt = !m.ersetzt.length && !unbekannt(m.ersetzt_teile) ? null : gleich ? el("p", "klein", verweis)
      : ersetztKasten(m.ersetzt, m.ersetzt_teile);
    const auf = mit("details", "ch-fr-mischung", el("summary", "", t("mischung_ansehen")), ersetzt, ...schritteListe(m.schritte, d));
    return mit("div", "ch-fr-guenstiger", el("p", "ch-status", t("guenstiger", { stufen: stufenUnd(m.stufen) })),
      mit("div", "ch-fr-guenstiger-wert", ...betrag(bester(s), s.relikte)), kauf,
      el("p", "", t("guenstiger_spart", { gold: Geld.summe(m.ersparnis) })), auf);
  }

  /** Empfohlener Weg: fuer wen, Summe, Platz-Rechnung, Preisstand, Kasten "Wichtig", Schritte; darunter klein die Mischung. */
  function wegKarte(d, auswahl) {
    const vorlage = d.vorlage_name || App.t("charakter.vorlage_ohne_name", { tab: d.vorlage });
    const preise = d.preise === "live"
      ? t("preise_live", { zeit: App.datum(d.preise_zeit * 1000, { hour: "2-digit", minute: "2-digit" }) })
      : t("preise_richtwert", { datum: App.datum(`${d.preise_stand}T12:00:00`) });
    const stufe = { stufe: d.empfehlung_stufe };
    // Hoehere Stufen noetig: der Satz "nur +9" stimmt dann nicht, also nur der ehrliche Satz.
    const regel = d.hinweise.includes("empfehlung_hoeher") ? el("p", "ch-status", t("empfehlung_hoeher", stufe))
      : el("p", "", t(d.hinweise.includes("empfehlung_aus") ? "empfehlung_aus" : "empfehlung", stufe));
    const kopf = mit("div", "", el("p", "klein ch-fr-fuer", t("weg_fuer", { name: auswahl.name || "", vorlage })), regel,
      summeKachel(d), platzRechnung(d), el("p", "klein", preise));
    const k = karte(t("weg_titel"), kopf, ersetztKasten(d.ersetzt, d.ersetzt_teile), ...schritteListe(d.schritte, d));
    k.classList.add("ch-fr-empfohlen");
    const teil = mischung(d);
    return teil ? mit("div", "ch-fr-wege-block", k, teil) : k;
  }

  /** Niedrige Infusionen im Bestand: je zwei gleiche ergeben eine Stufe hoeher (Weg mit Anleitung). */
  function zusammenlegenKarte(d) {
    if (!d.zusammenlegen.length) return null;
    const zeilen = d.zusammenlegen.map((z) => mit("div", "ch-schritt",
      mit("div", "ch-recht", el("span", "", t("zusammenlegen", { anzahl: z.anzahl, stufe: z.stufe, ergibt: z.ergibt })),
        pill(Geld.summe(z.kupfer), "grau")),
      anleitung(z.anleitung)));
    return karte(t("zusammenlegen_titel"), ...zeilen);
  }

  /** Was billiger waere, aber gerade nicht geht (Relikte, Meisterschaft). */
  function spaeterKarte(d) {
    if (!d.spaeter.length) return null;
    const zeilen = d.spaeter.map((s) => {
      const name = titel(s);
      const liste = s.grund.map((g) => t(`voraussetzung.${g}`)).join(", ");
      if (s.ersparnis == null) return el("li", "", t("spaeter_ohne_ersparnis", { schritt: name, liste }));
      if (s.grund.length === 1 && s.grund[0] === "relikte") {
        return el("li", "", t("spaeter_relikte", {
          schritt: name, gold: Geld.summe(s.ersparnis), noetig: App.zahl(s.relikte_noetig), da: App.zahl(s.relikte_da),
        }));
      }
      return el("li", "", t("spaeter_meisterschaft", { schritt: name, gold: Geld.summe(s.ersparnis), liste }));
    });
    return karte(t("spaeter_titel"), mit("ul", "ch-kann", ...zeilen));
  }

  /** Zweiter Waffensatz, Hinweise, gezaehlte Orte und was nicht eingerechnet ist. */
  function hinweisKarte(d) {
    const zeilen = [];
    const b = d.waffensatz_b;
    if (b) {
      // Ohne Preis nie "kostenlos": nicht kaufbare Stufen gibt es nur aus dem Bestand.
      const rest = !b.kaufen.length ? t("waffensatz_b_ok")
        : b.nicht_kaufbar.length ? t("waffensatz_b_nicht_kaufbar", { liste: stufen(b.kaufen), nicht: stufenUnd([...new Set(b.nicht_kaufbar)]) })
          : t("waffensatz_b_kaufen", { liste: stufen(b.kaufen), gold: Geld.summe(b.kupfer) });
      zeilen.push(el("li", "", `${t("waffensatz_b")} ${rest}`));
    }
    for (const h of d.hinweise) {
      if (!h.startsWith("empfehlung")) zeilen.push(el("li", "", t(`hinweis.${h}`)));  // stehen am Weg
    }
    if (d.bestand_orte.length) {
      zeilen.push(el("li", "", t("bestand_orte", { liste: d.bestand_orte.map((o) => t(`ort.${o}`)).join(", ") })));
    }
    zeilen.push(mit("li", "", Dom.begriffMitText(t("nicht_eingerechnet"), t("nicht_eingerechnet_text"))));
    return karte(t("hinweise_titel"), mit("ul", "ch-kann", ...zeilen));
  }

  /** Seitendaten fuer Charakter, Vorlage und das gewaehlte Ziel (nur fuer denselben Charakter). */
  function laden(auswahl) {
    const stufe = ziel.name === auswahl.name ? ziel.stufe : null;
    return App.api("fraktale", auswahl.name, auswahl.vorlage, stufe);
  }

  /** Zeichnet den Planer in `ziel`. */
  function zeichnen(wurzel, d, auswahl) {
    wurzel.append(kopfKarte(d), zielKarte(d, auswahl || {}));
    const leer = leerKarte(d);
    if (leer) wurzel.append(leer);
    if (d.schritte.length) wurzel.append(wegKarte(d, auswahl || {}));
    for (const teil of [zusammenlegenKarte(d), spaeterKarte(d)]) if (teil) wurzel.append(teil);
    wurzel.append(hinweisKarte(d));
    Dom.begriffe(wurzel, Dom.begriffNamen(BEGRIFFE));
  }

  return { laden, zeichnen };
})();

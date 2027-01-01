/* Einfuehrungs-Assistent: fuenf Schritte beim ersten Start, jederzeit wieder aufrufbar. Er nutzt das Overlay von
   teile/zugang.js und legt nur seinen Rahmen darum; Schritt 2 ist die Anmeldung, danach geht es von selbst weiter.
   Jeder Schrittwechsel geht als Zustand "einfuehrung" ans Mitschauen. Texte aus de.json, alles per textContent. */

const Assistent = (() => {
  const { el, mit, knopf, pill } = Dom;
  const GESAMT = 5;
  // Uebung der Boss-Guides (konfig/uebungen/test-golem.json), wie auf der leeren Startseite.
  const GOLEM = "test-golem";
  let schritt = 0; // 0 = aus
  let stand = null;
  let nochmal = false; // aus den Einstellungen gestartet: danach die Seite darunter neu melden
  let pruefung = null; // Ergebnis von Schritt 4, damit "Zurueck" nicht neu prueft
  let mehrInfos = false; // Schritt 2 zeigt nach "Kurz zum Datenschutz" die Frage nach "Mehr Infos"

  const aktiv = () => schritt > 0;
  const t = (name, werte) => App.t(`assistent.${name}`, werte);

  /**
   * Rahmen um jede Karte: Schrittanzeige oben, der Inhalt scrollt in der Mitte, unten bleiben
   * "Zurueck" und "Weiter" immer sichtbar. So passt jeder Schritt auch in ein kleines Fenster.
   */
  function rahmen(karte) {
    karte.classList.add("assistent-karte");
    const punkte = mit("div", "assistent-punkte", ...Array.from({ length: GESAMT }, (_, i) => el("span", i + 1 <= schritt ? "an" : "")));
    const h = karte.querySelector("h1");
    // Schrittanzeige in der Zeile der Marke: spart eine Zeile, damit der Pruefcode samt Knopf passt.
    karte.querySelector(".zugang-marke").append(mit("div", "assistent-kopf", el("span", "assistent-schritt", t("schritt", { n: schritt, gesamt: GESAMT })), punkte));
    const fuss = karte.querySelector(".zugang-fuss");
    const inhalt = el("div", "assistent-inhalt");
    while (h.nextSibling && h.nextSibling !== fuss) inhalt.append(h.nextSibling);
    h.after(inhalt);
    const hinweis = rollHinweis(inhalt);
    // Im Datenschutzhinweis fuehrt dessen eigener Knopf zurueck zum Schritt; ein zweites "Zurueck" verwirrt.
    if (karte.querySelector(".zugang-datenschutz")) return;
    // Der Hinweis steht in der Fusszeile: eine eigene Zeile haette im kleinen Fenster Platz gekostet.
    fuss.prepend(hinweis);
    if (schritt > 1) fuss.prepend(knopf(t("zurueck"), () => gehen(schritt - 1)));
    // Hauptknopf nach unten: "Weiter" oder, in der Anmeldung, "Mit Discord anmelden". Die zwei gleichwertigen
    // Antworten auf die Datenschutz-Frage ebenso: sie muessen auch im kleinen Fenster ohne Rollen sichtbar sein.
    const haupt = inhalt.querySelector(".assistent-weiter") || inhalt.querySelector(":scope > .knopf.akzent");
    if (haupt) {
      haupt.classList.add("assistent-weiter");
      fuss.append(haupt);
    }
    const wahl = inhalt.querySelector(".kurz-wahl");
    if (wahl) fuss.append(wahl);
  }

  /**
   * Hinweis "Mehr darunter" in der Fusszeile, solange unter dem scrollenden Inhalt noch etwas kommt. Fester kurzer
   * Text, weil eine Ueberschrift in der Fusszeile abgeschnitten wurde.
   */
  function rollHinweis(inhalt) {
    const hinweis = el("p", "assistent-weiter-unten", t("weiter_unten_mehr"));
    hinweis.setAttribute("aria-hidden", "true"); // nur ein Sehhinweis, der Inhalt selbst ist lesbar
    hinweis.hidden = true;
    const pruefen = () => {
      const mehr = inhalt.scrollTop + inhalt.clientHeight < inhalt.scrollHeight - 4;
      hinweis.hidden = !mehr;
      inhalt.classList.toggle("rollt", mehr);
    };
    inhalt.addEventListener("scroll", pruefen, { passive: true });
    new ResizeObserver(() => requestAnimationFrame(pruefen)).observe(inhalt); // naechstes Bild, wie update.js
    return hinweis;
  }

  /**
   * Knopf "Weiter" bzw. "Fertig" als Hauptaktion; der Rahmen setzt ihn in die Fusszeile. `haupt = false` zeichnet
   * ihn zweitrangig (dunkel), z. B. bei "Spaeter beheben".
   */
  function weiterZeile(text = null, haupt = true) {
    const letzter = schritt === GESAMT;
    const weiter = knopf(text || t(letzter ? "fertig" : "weiter"), () => (letzter ? abschliessen(weiter) : gehen(schritt + 1)), haupt);
    weiter.classList.add("assistent-weiter");
    return weiter;
  }

  /* ---------- Die Schritte ---------- */

  /** Schritt 1: was die App tut, gleich mit einem Beispiel der drei wichtigsten Werte (Namen wie auf der Startseite). */
  function s1() {
    const wert = (begriff, name, zahl, text) => mit("div", "assistent-wert",
      mit("div", "assistent-wert-kopf", Dom.begriff(begriff, name), el("strong", "mono", zahl)), el("p", "klein", text));
    const karte = mit("div", "assistent-beispiel",
      mit("div", "assistent-beispiel-kopf", pill(t("beispiel"), "akzent", "i")),
      wert("boss_dps", App.t("werte.boss_dps"), t("beispiel_dps"), t("beispiel_dps_text")),
      wert("anteil", App.t("werte.anteil"), t("beispiel_anteil"), t("beispiel_anteil_text")),
      wert("quickness", App.t("werte.quickness"), t("beispiel_quickness"), t("beispiel_quickness_text")));
    // Was man mitbringen muss, steht vorne, nicht erst mitten im Ablauf.
    const brauchst = stand && stand.mit_server === false ? [] : [el("p", "zugang-text klein", t("s1_brauchst"))];
    Zugang.zeigen(t("s1_titel"), [el("p", "zugang-text", t("s1_text")), karte, el("p", "zugang-text klein", t("s1_dauer")), ...brauchst, weiterZeile()]);
    if (!nochmal) sprachwahl();
  }

  /**
   * Beim ersten Start oben in Schritt 1: die Sprache waehlen, bevor man etwas liest. Mit nur einer angebotenen
   * Sprache bleibt der Schritt, wie er ist. Ein Wechsel laedt neu, die Einfuehrung beginnt dann in der Sprache.
   */
  async function sprachwahl() {
    const d = await App.api("einstellungen");
    const rueck = el("p", "zugang-meldung");
    const chips = d.fehler ? null : Sprachwahl.chips(d.sprache, rueck);
    const inhalt = document.querySelector(".assistent-inhalt");
    if (!chips || schritt !== 1 || !inhalt) return;
    inhalt.prepend(mit("div", "assistent-sprache", el("p", "zugang-text klein", App.t("einstellungen.sprache_titel")), chips, rueck));
  }

  /**
   * Schritt 2: die Anmeldung, danach "Kurz zum Datenschutz" und, wenn das Konto sie noch nie beantwortet hat, die
   * Frage nach "Mehr Infos". Jede Antwort fuehrt zu Schritt 3; ohne Konto (Server gerade weg) steht nur die Info mit
   * "Verstanden" da. Den Knopf "Datenschutz" ersetzen hier die Links im Text.
   */
  function s2() {
    if (stand && stand.zugang === "login") {
      Zugang.loginZeigen(null); // die Anmeldung selbst; nach Erfolg kommt `stand()` mit neuem Zustand
      return;
    }
    if (!stand || !stand.mit_server) {
      Zugang.zeigen(t("s2_titel"), [el("p", "zugang-text", t("s2_ohne_server")), weiterZeile()]);
      return;
    }
    if (mehrInfos) {
      mehrInfosFrage();
      return;
    }
    const teile = DatenschutzKurz.teile("neu", { mitKonto: Boolean(stand.mitglied), wartet: stand.zugang === "wartet", fertig: nachDatenschutz });
    Zugang.zeigen(DatenschutzKurz.titel("neu"), teile, false);
  }

  /** Nach "Kurz zum Datenschutz": die Frage nach "Mehr Infos" nur, wenn das Konto noch nie Ja oder Nein gesagt hat. */
  async function nachDatenschutz() {
    const mitglied = stand && stand.mitglied;
    let offen = false;
    if (mitglied && !mitglied.freiwillig_neu) {
      const d = await App.api("entscheidungen");
      offen = Boolean(d && !d.fehler && Array.isArray(d.entscheidungen) && !d.entscheidungen.some((e) => e.art === "freiwillig"));
    }
    if (schritt !== 2) return; // inzwischen weitergeklickt
    if (!offen) {
      gehen(3);
      return;
    }
    mehrInfos = true;
    zeichnen();
  }

  /**
   * Frage nach "Mehr Infos" (Einwilligung): zwei gleiche Knoepfe ohne Vorauswahl, "Was genau?" mit dem ganzen Text wie
   * unter "Mein Konto". "Ueberspringen" laesst die Stufe aus und nichts entschieden.
   */
  function mehrInfosFrage() {
    const meldung = Dom.meldung();
    const knoepfe = mit("div", "zugang-knoepfe kurz-wahl");
    async function antworten(ja) {
      for (const k of knoepfe.querySelectorAll("button")) k.disabled = true;
      const antwort = await App.api("entscheidung_setzen", "freiwillig", ja);
      if (!antwort || antwort.fehler) {
        for (const k of knoepfe.querySelectorAll("button")) k.disabled = false;
        Dom.melden(meldung, Darstellung.fehlerText(antwort ? antwort.fehler : "unerwartet"));
        return;
      }
      gehen(3);
    }
    knoepfe.append(knopf(t("s2_mehr_ja"), () => antworten(true)), knopf(t("s2_mehr_nein"), () => antworten(false)));
    knoepfe.dataset.fokusNeutral = "1"; // Fokus auf den Titel: Enter entscheidet nichts
    const genauer = mit("details", "assistent-genauer", el("summary", "", t("s2_mehr_was")),
      mit("div", "freigabe-zustimmung", ...FreiwilligNeu.zustimmung(), el("p", "", t("s2_mehr_dauer"))));
    Zugang.zeigen(t("s2_mehr_titel"), [el("p", "zugang-text", t("s2_mehr_frage")),
      el("p", "zugang-text klein", t("s2_mehr_gleich")), genauer, knoepfe, meldung,
      weiterZeile(t("s2_mehr_ueberspringen"), false)], false);
  }

  /** Bild aus drei Kaesten: Spiel mit arcdps, Log-Datei, Raidkompass (mit dem Logo). */
  function bild() {
    const kasten = (inhalt, text) => mit("div", "assistent-kasten", mit("span", "assistent-symbol", inhalt), el("span", "", text));
    const symbol = (name) => {
      const s = el("span");
      s.innerHTML = App.icon(name); // feste Symbole aus coach.js
      return s.firstElementChild;
    };
    const b = mit("div", "assistent-bild",
      kasten(symbol("spiel"), t("s3_bild_spiel")), el("span", "assistent-pfeil", "→"),
      kasten(symbol("logdatei"), t("s3_bild_log")), el("span", "assistent-pfeil", "→"),
      kasten(Dom.logo(34), t("s3_bild_app")));
    Dom.begriffe(b, Dom.begriffNamen(["log"]), { ganzeWoerter: true }); // "arcdps" erklaert die Komponente darunter
    return b;
  }

  /**
   * Schritt 3: Bild und arcdps-Komponente. Der Hauptknopf steht in der festen Fusszeile; "Weiter" heisst
   * "Ueberspringen", solange etwas fehlt, in Phase 1 ohne Automatik "Ohne Logs weiter". Waehrend der Einrichtung sind
   * die Knoepfe gesperrt.
   */
  function s3() {
    // Was hier eingerichtet wird, macht das alte Pruefergebnis von Schritt 4 ungueltig.
    pruefung = null;
    let komponente = null;
    // Enter soll einrichten, nicht ueberspringen: der erste Hauptknopf bekommt den Fokus.
    let fokusOffen = true;
    const erklaerung = bild();
    const bei = (zustand, haupt) => {
      erklaerung.hidden = ["laeuft", "phase1", "wartet"].includes(zustand);
      // Der erste Zustand kommt, bevor die Karte steht; die Fusszeile passt dann schon (Ueberspringen).
      const fuss = komponente && komponente.isConnected ? komponente.closest(".assistent-karte").querySelector(".zugang-fuss") : null;
      if (!fuss) return;
      const weiter = fuss.querySelector(".assistent-weiter");
      fuss.querySelectorAll(".assistent-arcdps").forEach((k) => k.remove());
      if (haupt) {
        haupt.classList.add("assistent-arcdps");
        weiter.before(haupt);
      }
      // Steht der Hauptknopf in der Karte (Spiel nicht gefunden: "Ordner hinzufuegen" beim Text), bekommt er den
      // Fokus.
      const ziel = haupt || komponente.querySelector(".knopf.akzent");
      if (ziel && fokusOffen && zustand !== "laeuft") {
        ziel.focus({ preventScroll: true });
        fokusOffen = false;
      }
      fuss.querySelectorAll(".knopf").forEach((k) => { k.disabled = zustand === "laeuft"; });
      const fertig = ["alles_da", "fertig", "aenderung", "wartet"].includes(zustand);
      weiter.textContent = fertig ? t("weiter") : zustand === "phase1" ? t("s4_ohne_logs") : App.t("arcdps.ueberspringen");
      weiter.classList.toggle("akzent", fertig && !haupt);
    };
    komponente = Arcdps.teil({ imAssistent: true, bei });
    // Wo Farben und Boon Table spaeter geaendert werden, sagt nur der Zustand "fertig"; als eigener Satz unter jedem
    // Zustand wirkte es wie ein Fremdkoerper.
    Zugang.zeigen(t("s3_titel"), [erklaerung, komponente, weiterZeile(App.t("arcdps.ueberspringen"), false)]);
  }

  /** "Neu pruefen" sitzt direkt beim Ergebnis, damit man es nach dem Beheben gleich findet. */
  const neuKnopf = () => knopf(t("s4_neu"), () => { pruefung = null; s4(); });

  /**
   * Der Zwischenstand nach "Jetzt einrichten": arcdps ist da, seine Einstellungen entstehen erst beim ersten
   * Spielstart. Diese Punkte sind dann kein Problem, sondern normal; Schritt 4 sagt es ruhig.
   */
  const WARTEN = { ini: "ini_fehlt", arcdps_geladen: "arcdps_nie_geladen" };

  /**
   * Ergebnis des Checks: Zusammenfassung und offene Punkte mit "So behebst du es"; die Zahl zaehlt genau die Zeilen
   * darunter. `automatik`: Raidkompass schaltet die Log-Speicherung nach dem ersten Spielstart selbst ein.
   */
  function pruefBlock(e, automatik) {
    const arcdpsDa = e.punkte.some((p) => p.bereich === "arcdps" && p.stufe === "gruen");
    const wartet = arcdpsDa && e.punkte.some((p) => p.bereich === "ini" && p.code === WARTEN.ini);
    const probleme = e.punkte.filter((p) => (p.stufe === "rot" || p.stufe === "gelb") && p.bereich !== "log_ordner"
      && !(wartet && WARTEN[p.bereich] === p.code));
    // Was die Ein-Klick-Einrichtung erledigt, ist nach dem Einrichten "noch offen" (gelb), kein Fehler; Rot nur fuer
    // echte Probleme. Die Pill nennt es direkt.
    const offen = (p) => p.stufe === "rot" && Arcdps.behebbar(p);
    const echte = probleme.filter((p) => p.stufe === "rot" && !offen(p)).length;
    const anzeige = probleme.map((p) => (offen(p) ? { ...p, stufe: "gelb", offen: true } : p));
    // "Noch offen" (muss) mit "!", ein Hinweis (kann) mit "i".
    const pillFuer = (p) => (p.offen ? { text: t("s4_punkt_offen"), zeichen: "!" } : p.stufe === "gelb" ? { text: t("s4_hinweis"), zeichen: "i" } : null);
    let ampel = Mitglied.ampelPill("gruen");
    if (echte) ampel = Mitglied.ampelPill("rot", "", t("s4_rot", { n: echte }));
    else if (probleme.length) ampel = Mitglied.ampelPill("gelb", "", pillText(probleme, offen));
    else if (wartet) ampel = pill(t("s4_wartet_pill"), "akzent", "i");
    const zusammen = probleme.length === 1 ? t("s4_offen_eins") : probleme.length ? t("s4_offen_zahl", { n: probleme.length }) : wartet ? null : t("s4_ok");
    const kopf = mit("div", "einrichtung-kopf", ampel, zusammen ? el("span", "klein", zusammen) : null);
    // Was die Ein-Klick-Einrichtung beheben kann, fuehrt zurueck zu Schritt 3. Kein Hauptknopf: "Weiter" ist schon
    // einer.
    const aktion = Arcdps.aktion(App.t("arcdps.zur_einrichtung"), () => gehen(3));
    const ruhig = wartet ? el("p", "zugang-text", t(automatik ? "s4_wartet_auto" : "s4_wartet_hand")) : null;
    const daten = { einrichtung: { ampel: e.ampel }, einrichtung_punkte: anzeige, einrichtung_zeit: new Date().toISOString() };
    const liste = Mitglied.einrichtung(daten, [], aktion, { pill: pillFuer, ohneBereich: true });
    // Nur die Liste der Probleme; Titel und Kopf der Karte zeigt der Assistent selbst.
    const punkte = probleme.length ? liste.querySelector(".einrichtung-liste") : null;
    if (punkte) Dom.begriffe(punkte, Dom.begriffNamen(["healing_stats", "logging", "boss_logs"]));
    return { block: mit("div", "assistent-pruefung", kopf, ruhig, punkte), offen: echte > 0 || probleme.some(offen) };
  }

  /** "Log-Speicherung aus · 1 optionaler Hinweis": was offen ist, ohne echte Probleme. */
  function pillText(probleme, offen) {
    const teile = [];
    const logsAus = probleme.some((p) => offen(p) && p.bereich === "log_speichern");
    const restOffen = probleme.filter((p) => offen(p) && p.bereich !== "log_speichern").length;
    const hinweise = probleme.filter((p) => p.stufe === "gelb").length;
    if (logsAus) teile.push(t("s4_logs_aus"));
    if (restOffen) teile.push(t("s4_offen_gelb", { n: restOffen }));
    if (hinweise) teile.push(hinweise === 1 ? t("s4_hinweis_eins") : t("s4_hinweise", { n: hinweise }));
    return teile.join(" · ");
  }

  function ordnerBlock(o) {
    // Ein leerer Ordner ist normal vor dem ersten Bosskampf; "(0 Logs)" klang wie ein Fehler.
    const gefunden = o.anzahl ? Darstellung.jeZahl("s4_ordner_gefunden", o.anzahl) : "s4_ordner_leer";
    const zeile = el("p", o.gefunden && o.pfad ? "zugang-text mit-pfad" : "zugang-text", o.gefunden
      ? t(gefunden, { name: o.name, anzahl: App.zahl(o.anzahl) })
      : t("s4_ordner_fehlt"));
    // Der Pfad zeigt, wo genau gesucht wird; der Benutzerordner ist schon gekuerzt.
    const pfad = o.gefunden && o.pfad ? [el("p", "zugang-text assistent-pfad", t("s4_ordner_pfad", { pfad: o.pfad }))] : [];
    const kopf = el("p", "zugang-unter", t("s4_schritt_ordner"));
    // Gefunden: der Ordner steht nur da; aendern geht unter Addons. Ein Knopf "Unter Addons aendern" wuerde die
    // Einfuehrung vor Schritt 5 beenden, darum nur ein Satz.
    const wozu = el("p", "zugang-text klein", t("s4_ordner_wozu"));
    if (o.gefunden) return [kopf, zeile, ...pfad, wozu, el("p", "zugang-text klein", t("s4_ordner_addons"))];
    // Nicht gefunden: von Hand waehlen bleibt die Hauptaktion (Logs liegen woanders, die App liest dann dort).
    const waehlen = knopf(t("s4_ordner_waehlen"), async () => {
      const antwort = await App.api("log_ordner_waehlen");
      if (antwort.ok) { pruefung = null; s4(); }
      else if (antwort.fehler) zeile.textContent = Darstellung.fehlerText(antwort.fehler);
    }, true);
    return [kopf, zeile, mit("div", "zugang-knoepfe", waehlen)];
  }

  /** Auswahl "alte Logs" als Optionsfelder; speichert sofort. */
  function alteLogs(wert) {
    const fehler = el("p", "zugang-meldung", t("speichern_fehler"));
    fehler.hidden = true;
    fehler.setAttribute("role", "alert");
    const gruppe = mit("div", "auswahl-gruppe");
    gruppe.setAttribute("role", "radiogroup");
    for (const w of ["alle", "90_tage", "keine"]) {
      const eingabe = el("input");
      eingabe.type = "radio";
      eingabe.name = "assistent-alte";
      eingabe.id = `assistent-alte-${w}`;
      eingabe.value = w;
      eingabe.checked = w === wert;
      eingabe.addEventListener("change", async () => {
        const antwort = await App.api("einstellung_setzen", "alte_logs", w);
        fehler.hidden = !antwort.fehler;
        // Gemerktes Ergebnis mitziehen, sonst zeigt "Zurueck" und wieder "Weiter" die alte Wahl.
        if (!antwort.fehler && pruefung) pruefung.eingestellt.alte_logs = w;
      });
      const label = mit("label", "auswahl", eingabe, el("span", "", App.t(`einstellungen.alte_${w}`)));
      label.htmlFor = eingabe.id;
      gruppe.append(label);
    }
    return [el("p", "zugang-unter", t("s4_alte_titel")), el("p", "zugang-text klein", t("s4_alte_text")), gruppe, fehler];
  }

  async function s4() {
    Zugang.zeigen(t("s4_titel"), [el("p", "zugang-text", t("s4_prueft")), el("div", "zugang-lader")]);
    if (!pruefung) {
      // Der Plan ohne Quellen sagt nur, ob die Automatik auf den ersten Spielstart wartet (kein Netz).
      const [ergebnis, eingestellt, plan] = await Promise.all([App.api("einrichtung", true), App.api("einstellungen"), App.api("arcdps_plan")]);
      pruefung = { ergebnis, eingestellt, automatik: Boolean(plan && plan.automatik) };
    }
    if (schritt !== 4) return; // inzwischen weitergeklickt
    const { ergebnis, eingestellt, automatik } = pruefung;
    // Der Ordner steht vor den Problemen: ohne ihn hilft der Rest nicht, und "Ordner waehlen" soll im kleinen Fenster
    // ohne Scrollen sichtbar sein.
    const ordner = eingestellt.fehler ? [] : ordnerBlock(eingestellt.log_ordner);
    const arcdps = ergebnis.fehler ? null : pruefBlock(ergebnis, automatik);
    const teile = ergebnis.fehler
      ? [el("p", "zugang-meldung", t("s4_fehlgeschlagen")), ...ordner, mit("div", "zugang-knoepfe", neuKnopf())]
      : [...ordner,
        mit("div", "assistent-abschnitt", el("p", "zugang-unter", t("s4_schritt_arcdps")), neuKnopf()), arcdps.block];
    // Alte Logs nur, wenn im Ordner schon welche liegen; sonst ist die Frage leer.
    if (!eingestellt.fehler && eingestellt.log_ordner.anzahl > 0) teile.push(...alteLogs(eingestellt.alte_logs));
    // Bei einem offenen Punkt heisst "Weiter" ehrlich "Spaeter beheben": so ist klar, dass noch etwas fehlt. Der Log-Ordner
    // zaehlt mit, wenn er fehlt (sein Abschnitt steht oben).
    const ordnerFehlt = !eingestellt.fehler && !eingestellt.log_ordner.gefunden;
    const offen = ergebnis.fehler || arcdps.offen || ordnerFehlt;
    // Ohne Log-Speicherung entsteht kein Log; der Knopf sagt das dann ausdruecklich.
    const ohneLogs = !ergebnis.fehler && ergebnis.punkte.some((p) => p.bereich === "log_speichern" && p.stufe === "rot");
    // Solange etwas offen ist, ist "Spaeter beheben" zweitrangig: der Blick soll zuerst auf das Beheben gehen.
    const weiterText = ohneLogs ? t("s4_ohne_logs") : offen ? t("s4_spaeter_beheben") : null;
    Zugang.zeigen(t("s4_titel"), [...teile, weiterZeile(weiterText, !offen)]);
  }

  /**
   * Schritt 5: Weg zum ersten Log am Test-Golem und Datenschutz in einem Satz. "Anleitung zum Test-Golem" schliesst
   * die Einfuehrung wie "Fertig" und oeffnet danach die Anleitung.
   */
  function s5() {
    const ohne = !stand || !stand.mit_server;
    const golem = knopf(t("s5_golem"), () => abschliessen(golem, GOLEM));
    const datenschutz = el("p", "zugang-text klein", t(ohne ? "s5_datenschutz_ohne_server" : "s5_datenschutz"));
    Zugang.zeigen(t("s5_titel"), [el("p", "zugang-text", t("s5_text")), datenschutz, mit("div", "zugang-knoepfe", golem), weiterZeile()]);
  }

  const SCHRITTE = [s1, s2, s3, s4, s5];

  /* ---------- Steuerung ---------- */

  function gehen(n) {
    Zugang.loginAbbrechen(); // "Zurueck" waehrend des Pruefcodes beendet die Anmeldung sauber
    mehrInfos = false;
    schritt = Math.max(1, Math.min(GESAMT, n));
    zeichnen();
  }

  /** Zeichnet den aktuellen Schritt (auch nach "Zurueck" aus dem Datenschutzhinweis). */
  function zeichnen() {
    if (!aktiv()) return;
    Zugang.rahmenSetzen(rahmen);
    SCHRITTE[schritt - 1]();
    // Nur Zahlen: welche Punkte der Pruefung offen sind, ergaenzt Python selbst (spiegel_zuschnitt).
    Hilfe.zustandGeaendert("einfuehrung", { schritt, von: GESAMT });
    // Python meldet den Schritt nur mit Ja zu "Mehr Infos" und nur beim ersten Durchgang.
    App.api("assistent_schritt", schritt);
  }

  /** "Fertig" (oder "Anleitung zum Test-Golem" mit `ziel`): merkt sich das Ende und zeigt danach die App bzw. die Uebung. */
  async function abschliessen(knopfEl, ziel = null) {
    knopfEl.disabled = true;
    const antwort = await App.api("assistent_abschliessen");
    if (antwort.fehler) {
      // Nicht gespeichert: der letzte Schritt bleibt offen, sonst kaeme die Einfuehrung beim naechsten Start wieder.
      knopfEl.disabled = false;
      const meldung = el("p", "zugang-meldung", t("speichern_fehler"));
      meldung.setAttribute("role", "alert");
      document.querySelector(".assistent-inhalt").append(meldung);
      return;
    }
    if (stand) stand.assistent_fertig = true;
    const seiteMelden = nochmal;
    beenden();
    // Die Huelle oeffnet beim ersten Start ihre erste Seite erst nach `app_info`; die Uebung danach oeffnen, sonst
    // ueberzeichnet die Startseite sie. Ohne Ziel meldet erst das Neuzeichnen die Seite wieder (Mitschauen).
    await Zugang.weiter();
    if (ziel) App.oeffnen("guides", { slug: ziel });
    else if (seiteMelden) App.aktualisieren();
  }

  function beenden() {
    schritt = 0;
    pruefung = null;
    mehrInfos = false;
    nochmal = false;
    Zugang.rahmenSetzen(null);
  }

  /** Startet bei Schritt 1 (erster Start oder "Einfuehrung noch einmal ansehen"). */
  function starten(neuerStand) {
    stand = neuerStand;
    nochmal = Boolean(neuerStand && neuerStand.assistent_fertig);
    gehen(1);
  }

  /**
   * Neuer Zugangsstand waehrend des Assistenten. Nach der Anmeldung zeigt Schritt 2, was jetzt gilt
   * (angemeldet, Freischaltung steht noch aus), statt still weiterzuspringen.
   */
  function standSetzen(neuerStand) {
    const vorher = stand;
    stand = neuerStand;
    if (schritt === 2 && vorher && vorher.zugang === "login" && neuerStand.zugang !== "login") zeichnen();
  }

  return { aktiv, starten, stand: standSetzen, zeichnen, abbrechen: beenden, gesamt: GESAMT };
})();

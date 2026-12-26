/* Ein-Klick-Einrichtung von arcdps fuer den Assistenten und den Reiter Addons, mit Pill fuer den echten Zustand.
   Mehrere Spielordner, Haken je Ordner, Pfade nur gekuerzt. Die Quellen (deltaconnected.com, GitHub) werden erst
   nach einer bewussten Aktion gefragt; vorher zeigt die Karte nur den Stand auf dem PC. Texte per textContent. */

const Arcdps = (() => {
  const { el, mit, knopf, pill } = Dom;
  const t = (name, werte) => App.t(`arcdps.${name}`, werte);
  const PHASEN = ["pruefen", "laden", "sicher_pruefen", "sichern", "einrichten"];
  // Nach diesen Fehlern eines Laufs startet "Nochmal versuchen" die Einrichtung direkt neu; sonst wird neu geprueft.
  const WIEDERHOLEN = ["spiel_laeuft", "quelle_fehlt", "schreiben_fehlgeschlagen", "datei_entfernt"];
  // Hinweise, die neben jedem Zustand stehen; `ini_fehlt` hat einen eigenen Zustand (Phase 1).
  const NEBEN = ["update_wartet", "nexus_bibliothek", "healing_doppelt", "boon_table_doppelt"];
  // Teile, die heruntergeladen werden; die beiden ini-Teile sind nur Einstellungen dieser Programme.
  const DOWNLOADS = ["arcdps", "healing", "boon_table"];
  // Pill je Zustand: Farbe und Zeichen (Text aus `arcdps.stand.<zustand>`); "prueft" zeigt keine.
  const STAND = {
    alles_da: ["gruen", "✓"], fertig: ["gruen", "✓"], angebot: ["gelb", "!"], phase1: ["gelb", "!"], wartet: ["akzent", "i"],
    nexus: ["gelb", "!"], abgelehnt: ["gelb", "!"], aenderung: ["gelb", "!"], fehler: ["rot", "✕"], unterbrochen: ["rot", "✕"],
    frage: ["gelb", "?"], laeuft: ["akzent", "…"], lokal_da: ["gruen", "✓"], lokal_fehlt: ["gelb", "!"],
    lokal_teils: ["gelb", "!"], einstellungen: ["gelb", "!"],
  };
  // Pill je Ordnerzeile (Text aus `arcdps.ordner_stand.<zustand>`); "aus" (nicht angehakt) zeigt keine.
  const ORDNER_STAND = {
    eingerichtet: ["gruen", "✓"], nexus: ["gruen", "✓"], fehlt: ["gelb", "!"], update: ["gelb", "!"], offen: ["gelb", "!"],
    fast: ["akzent", "i"], woanders: ["gelb", "!"], abgelehnt: ["gelb", "!"], ordner_fehlt: ["rot", "✕"],
  };
  // Fachwoerter mit "?" (erstes Vorkommen je Zustand). Fuer "boon" kommt das Wort aus arcdps.boons_wort statt des
  // Namens, der sonst mitten in "Boon Table" stuende.
  const BEGRIFFE = ["arcdps", "boon_table", "addon", "healing_stats", "logging", "squad", "untergruppe"];
  let konfig = null;

  /** Werte aus app.json (`einrichtung`, `spiel.exe`), von coach.js beim Start gesetzt. */
  function einstellen(anzeige) {
    konfig = {
      stand_ms: anzeige.arcdps_stand_ms, warten_ms: anzeige.arcdps_warten_ms, bereiche: anzeige.arcdps_bereiche,
      exe: anzeige.arcdps_spiel_exe,
    };
  }

  /** Gehoert ein Punkt des Einrichtungs-Checks zu dem, was die Einrichtung beheben kann ("Jetzt einrichten")? */
  const behebbar = (p) => (p.stufe === "rot" || p.stufe === "gelb") && konfig.bereiche.includes(p.bereich);

  /**
   * Fuer `Mitglied.einrichtung(d, knoepfe, aktion)`: {knopf} fuer jeden behebbaren Punkt, der Knopf aber nur beim
   * ersten, denn derselbe Ablauf behebt alle.
   */
  function aktion(text, beiKlick, haupt = false) {
    let gesetzt = false;
    return (p) => {
      if (!behebbar(p)) return null;
      const erster = !gesetzt;
      gesetzt = true;
      return { knopf: erster ? knopf(text, beiKlick, haupt) : null };
    };
  }

  /** Satz zu einem Code; `{exe}` ist der Name der Spieldatei aus app.json. */
  const codeText = (code) => Mitglied.tOder(`arcdps.code.${code}`, t("code.unerwartet"), { exe: konfig.exe });

  /** Name eines Spielordners nach seiner Art ("Steam-Version", "Von dir hinzugefügt"). */
  const ordnerName = (z) => Mitglied.tOder(`arcdps.ordner_art.${z.art}`, z.art);

  /** Datum und Uhrzeit eines Laufs ("12.12.2026, 14:03"); die Zeit ist lokal ohne Zone. */
  function laufZeit(zeit) {
    if (!zeit) return "–";
    const d = new Date(zeit);
    return `${App.datum(d, { day: "2-digit", month: "2-digit", year: "numeric" })}, ${App.datum(d, { hour: "2-digit", minute: "2-digit" })}`;
  }

  /** "A, B und C" aus einer Liste von Namen ("" fuer keine). */
  function undListe(namen) {
    if (namen.length < 2) return namen[0] || "";
    return `${namen.slice(0, -1).join(", ")} ${t("und")} ${namen[namen.length - 1]}`;
  }

  /** "arcdps, Healing Stats und die arcdps-Einstellungen" aus den Teilen eines Laufs. */
  function teileText(teile) {
    const namen = [...new Set(teile || [])].map((teil) => Mitglied.tOder(`arcdps.teil.${teil}`, teil));
    return undListe(namen) || t("teil.alles");
  }

  /** Codes der empfohlenen Werte, die in der arcdps.ini noch fehlen (Plan: `einstellungen`). */
  const offen = (p) => (Array.isArray(p.einstellungen) ? p.einstellungen : []);

  /** Text einer fehlenden Einstellung: `name`, `nutzen` oder `knopf` (de.json `arcdps.einstellung.<code>`). */
  const einstellung = (code, was, sonst = code) => Mitglied.tOder(`arcdps.einstellung.${code}.${was}`, sonst);

  /** "Ziel-Sperre" bzw. "Log-Speicherung und Ziel-Sperre". */
  const einstellungNamen = (codes) => undListe(codes.map((c) => einstellung(c, "name")));

  /**
   * Knopf fuer fehlende Werte. Ist die Log-Speicherung dabei, heisst er nach ihr, sonst bei einem Wert nach diesem
   * ("Ziel-Sperre einschalten").
   */
  function einstellungKnopf(codes) {
    if (codes.includes("log_speichern_aus")) return t("logs_einschalten");
    return codes.length === 1 ? einstellung(codes[0], "knopf", t("einstellungen_knopf")) : t("einstellungen_knopf");
  }

  /**
   * Knopf, der sich bis zum Ende seines Aufrufs sperrt: ein Doppelklick startet nichts zweimal (Review 21h).
   */
  function sperrKnopf(text, aufruf, akzent = false) {
    const k = knopf(text, async () => {
      if (k.disabled) return;
      k.disabled = true;
      try {
        await aufruf();
      } finally {
        k.disabled = false;
      }
    }, akzent);
    return k;
  }

  /**
   * Baut die Komponente. `imAssistent`: Hauptknopf in der festen Fusszeile, ohne "Hilfe holen", Ordner kompakt.
   * `bei(zustand, haupt)` meldet jeden Zustand an den Rahmen; `haupt` ist der Hauptknopf oder null.
   */
  function teil({ imAssistent = false, bei = () => {} } = {}) {
    const wurzel = el("div", "arcdps");
    const stand = el("div", "arcdps-stand");
    const meldung = el("div", "zugang-meldung arcdps-meldung");
    meldung.setAttribute("role", "status");
    meldung.hidden = true;
    const ordner = el("div", "arcdps-ordner");
    const inhalt = el("div", "arcdps-inhalt");
    // Erst der Zustand mit dem Hauptknopf, darunter die Ordner. Im Assistenten steht unten eine eigene Zeile, wen die
    // App fragt; neben der Pill las es sich wie ein Status.
    const quelle = imAssistent ? el("p", "zugang-text klein arcdps-quelle", t("quellen_kurz")) : null;
    wurzel.append(stand, meldung, inhalt, ordner, ...(quelle ? [quelle] : []));
    let anzeige = null;
    let profil = null;
    let laeufe = [];
    let zeilen = []; // Ordnerzeilen des letzten Plans
    let zurueck = null; // "Letzte Änderungen" des gezeigten Zustands, steht unter den Ordnern
    let haupt = null;
    let online = imAssistent; // nach dem ersten Klick bleibt es dabei, auch beim Neu-Planen nach einer Wahl
    let beobachter = 0; // Nummer der laufenden Beobachtung im Zustand "wartet"

    function zeigen(zustand, ...teile) {
      inhalt.replaceChildren(...teile.filter(Boolean));
      Dom.begriffe(inhalt, new Map([...Dom.begriffNamen(BEGRIFFE), [App.t("arcdps.boons_wort"), "boon"]]));
      ordnerZeichnen(zustand);
      wurzel.dataset.zustand = zustand;
      const [farbe, zeichen] = STAND[zustand] || [];
      stand.replaceChildren(farbe ? pill(t(`stand.${zustand}`), farbe, zeichen) : "");
      bei(zustand, haupt);
      haupt = null;
    }

    /**
     * Hauptknopf eines Zustands: in den Einstellungen im Inhalt, im Assistenten in der Fusszeile (dann null hier).
     */
    function hauptKnopf(text, aufruf) {
      const k = sperrKnopf(text, aufruf, true);
      if (!imAssistent) return k;
      haupt = k;
      return null;
    }

    /** Kurze Meldung ueber dem Inhalt; `gut` faerbt sie gruen, `nochmal` haengt einen Knopf an ([text, aufruf]). */
    function melden(text, { gut = false, nochmal = null } = {}) {
      meldung.hidden = !text;
      meldung.classList.toggle("gut", gut);
      meldung.replaceChildren(text ? el("span", "", text) : "", nochmal ? sperrKnopf(nochmal[0], nochmal[1]) : "");
    }

    /**
     * Je Spielordner eine Zeile. Der Haken "Einrichten" schaltet den Ordner fuer alle Aktionen an oder aus und plant
     * neu; waehrend einer Einrichtung ist er gesperrt.
     */
    function ordnerZeichnen(zustand) {
      const unten = zurueck;
      zurueck = null;
      ordner.hidden = !zeilen.length || zustand === "prueft";
      if (ordner.hidden) return;
      const gesperrt = zustand === "laeuft" || zustand === "frage";
      const liste = mit("ul", imAssistent ? "arcdps-ordnerliste kurz" : "arcdps-ordnerliste",
        ...zeilen.map((z, i) => (imAssistent ? ordnerKurz(z) : ordnerZeile(z, gesperrt, i === 0))));
      const neu = imAssistent ? null : mit("div", "arcdps-ordner-fuss", el("span", "zugang-text klein", t("ordner_fehlt_einer")),
        sperrKnopf(t("ordner_hinzufuegen"), ordnerHinzufuegen));
      ordner.replaceChildren(liste, neu || "", unten || "");
    }

    function ordnerPill(z) {
      const [farbe, zeichen] = ORDNER_STAND[z.zustand] || [];
      return farbe ? pill(t(`ordner_stand.${z.zustand}`), farbe, zeichen) : el("span", "klein arcdps-aus", t("ordner_stand.aus"));
    }

    const ordnerKurz = (z) => mit("li", "arcdps-ordnerzeile", el("span", "arcdps-ordnername", ordnerName(z)), ordnerPill(z));

    /** Eine Ordnerzeile; nur die erste erklaert den Haken mit "?". */
    function ordnerZeile(z, gesperrt, erste) {
      const haken = el("input");
      haken.type = "checkbox";
      haken.id = `arcdps-ordner-${z.id}`;
      haken.checked = z.aktiv;
      haken.disabled = gesperrt;
      haken.addEventListener("change", async () => {
        haken.disabled = true;
        const antwort = await App.api("spielordner_umschalten", z.id, haken.checked);
        if (antwort.fehler) melden(Darstellung.fehlerText(antwort.fehler));
        await planen();
      });
      const label = mit("label", "arcdps-haken-label", haken, el("span", "", t("ordner_einrichten")));
      label.htmlFor = haken.id;
      const daten = [t("ordner_zuletzt", { datum: Darstellung.tag(z.zuletzt) })];
      if (z.version) daten.push(t("ordner_version", { version: z.version }));
      const grund = z.zustand === "abgelehnt" && z.code ? el("p", "zugang-text klein", codeText(z.code)) : null;
      const weg = z.art === "hand" && !gesperrt ? sperrKnopf(t("ordner_entfernen"), async () => {
        const antwort = await App.api("spielordner_entfernen", z.id);
        if (antwort.fehler) melden(Darstellung.fehlerText(antwort.fehler));
        await planen();
      }) : null;
      const zeile = mit("li", z.aktiv ? "arcdps-ordnerzeile" : "arcdps-ordnerzeile aus",
        mit("div", "arcdps-ordner-haken", label, erste ? Dom.begriff("einrichten_haken", "") : null),
        mit("div", "arcdps-ordner-text", el("span", "arcdps-ordnername", ordnerName(z)), el("code", "arcdps-pfad", z.pfad),
          el("span", "klein arcdps-ordner-daten", daten.join(" · ")), grund),
        mit("div", "arcdps-ordner-stand", ordnerPill(z), weg));
      return zeile;
    }

    async function ordnerHinzufuegen() {
      const antwort = await App.api("spielordner_hinzufuegen");
      if (antwort.ok) {
        melden(antwort.schon_da ? t("ordner_schon_da") : null);
        await planen();
      } else if (antwort.fehler) melden(Darstellung.fehlerText(antwort.fehler));
      else if (antwort.grund === "kein_spiel") melden(t("kein_spiel", { exe: konfig.exe }));
    }

    const absatz = (text, klasse = "zugang-text") => el("p", klasse, text);
    const knoepfe = (...k) => mit("div", "zugang-knoepfe arcdps-knoepfe", ...k.filter(Boolean));
    const hinweis = (text) => mit("div", "arcdps-hinweis", el("span", "arcdps-hinweis-zeichen", "!"), el("span", "", text));
    const neben = (hinweise) => hinweise.filter((h) => NEBEN.includes(h)).map((h) => hinweis(codeText(h)));

    function anleitungKnopf() {
      return sperrKnopf(t("anleitung"), async () => {
        const antwort = await App.api("anleitung_oeffnen");
        if (antwort.fehler) melden(Darstellung.fehlerText(antwort.fehler));
        else melden(t("anleitung_offen"), { nochmal: [t("neu_pruefen"), planen] });
      });
    }

    const hilfeKnopf = () => (imAssistent ? null : knopf(t("hilfe"), () => App.oeffnen("hilfe")));

    /**
     * Rueckgaengig mit zwei Wegen: der letzte Schritt und alles auf den Stand vor der ersten Einrichtung. Der zweite
     * Weg erscheint nur bei Laeufen zu verschiedenen Zeiten.
     */
    function zurueckBereich() {
      if (!laeufe.length) return null;
      // Je Ordner die eigenen Laeufe, neueste zuerst (Plan Addons 6); ein unlesbarer Lauf hat keinen Ordner.
      const gruppen = new Map();
      for (const lauf of laeufe) {
        const schluessel = lauf.ordner || "";
        if (!gruppen.has(schluessel)) gruppen.set(schluessel, []);
        gruppen.get(schluessel).push(lauf);
      }
      const mehrere = gruppen.size > 1 || zeilen.length > 1;
      const bloecke = [...gruppen.entries()].map(([id, eigene]) => {
        const letzter = eigene[0];
        const erster = eigene[eigene.length - 1];
        const zeile = (text, knopfText, art) => mit("div", "arcdps-zurueck-zeile", el("span", "", text),
          sperrKnopf(knopfText, () => zuruecknehmen(art, false, letzter)));
        const teile = [zeile(t("zurueck_letzter", { teile: teileText(letzter.teile), zeit: laufZeit(letzter.zeit) }), t("rueckgaengig"), "letzter")];
        if (laufZeit(erster.zeit) !== laufZeit(letzter.zeit)) {
          teile.push(zeile(t("zurueck_alles", { zeit: laufZeit(erster.zeit) }), t("rueckgaengig_alles"), "alles"));
        }
        const z = zeilen.find((x) => x.id === id);
        return mit("div", "arcdps-zurueck-ordner", mehrere ? el("p", "arcdps-zurueck-titel", z ? ordnerName(z) : t("ordner_unbekannt")) : null, ...teile);
      });
      if (imAssistent) return mit("div", "arcdps-zurueck", ...bloecke);
      // Im Reiter Addons zugeklappt unter den Ordnern: "Letzte Änderungen" (Plan Addons 4).
      zurueck = mit("details", "arcdps-zurueck", el("summary", "", t("zurueck_titel")), ...bloecke);
      return null;
    }

    /** Logs an, aber die Boon Table hat ihre Einstellungen noch nicht angelegt: der offene Schritt bleibt sichtbar. */
    function logsUndBoon(hinweise) {
      const zeilen = [mit("li", "fertig", el("span", "arcdps-haken", "✓"), el("span", "", t("logs_an")))];
      if (hinweise.includes("ini_fehlt")) zeilen.push(mit("li", "offen", el("span", "arcdps-haken", "○"), el("span", "", t("boon_offen"))));
      return mit("ul", "arcdps-schrittliste", ...zeilen);
    }

    /* ---------- Plan ---------- */

    /**
     * Plan holen und den passenden Zustand zeigen. `frisch`: direkt nach einem erfolgreichen Lauf; dann steht
     * "Fertig" statt "Alles da", wenn der Log-Schalter wirklich an ist.
     */
    async function planen({ frisch = false } = {}) {
      zeigen("prueft", absatz(t("prueft")), el("div", "zugang-lader"));
      const p = await App.api("arcdps_plan", anzeige, profil, online);
      if (p.fehler) {
        ablehnung(null, Darstellung.fehlerText(p.fehler));
        return;
      }
      ({ anzeige, profil } = p);
      laeufe = p.laeufe || [];
      zeilen = p.ordner || [];
      if (p.laeuft) laufen();
      else if (laeufe.length && laeufe[0].status === "laeuft") unterbrochen();
      else if (p.abgelehnt) ablehnung(p.abgelehnt);
      else if (p.lokal) lokal(p);
      else if (p.schritte.length) angebot(p);
      else if (p.hinweise.includes("ini_fehlt") && !p.logs_an) p.automatik ? wartet(p.hinweise, p.automatik_laeufe) : phase1(p.hinweise);
      else if (frisch && p.logs_an) fertig(p.hinweise);
      else if (p.hinweise.includes("nexus_bibliothek")) zeigen("nexus", ...neben(p.hinweise), knoepfe(hauptKnopf(t("neu_pruefen"), planen), anleitungKnopf()));
      else allesDa(p);
    }

    /** Was ein Schritt bewirkt, in einem Satz (Teil, Art, Version; nie ein Pfad). */
    const schrittSatz = (s) => t(`passiert.${s.teil}_${s.art}`, { neu: s.neu || "–" });

    /** Plant der Plan nur die Anzeige der Boon Table um? */
    const nurAnzeige = (p) => p.schritte.every((s) => s.teil === "table_ini");

    /**
     * Der Knopf heisst wie das, was er tut: ohne Downloads "Log-Speicherung einschalten" bzw. "Auswahl uebernehmen",
     * sonst "Jetzt einrichten".
     */
    function knopfText(p) {
      if (nurAnzeige(p)) return t("anzeige_uebernehmen");
      const nurInis = p.schritte.every((s) => s.art === "ini");
      if (nurInis && offen(p).length) return einstellungKnopf(offen(p));
      return nurInis && !p.logs_an ? t("logs_einschalten") : t("einrichten");
    }

    /**
     * Was "Jetzt einrichten" tut, in einem Satz; Versionen und Quellen stehen hinter dem "?". Fehlt noch eine ini,
     * sagt ein Satz, dass die App den Rest nach dem ersten Spielstart selbst erledigt (der Klick ist die Zustimmung).
     */
    function passiert(p) {
      const laden = [...new Set(p.schritte.filter((s) => DOWNLOADS.includes(s.teil)).map((s) => s.teil))];
      // Plan Addons 7.2: schreibt der Plan den Log-Pfad mit, sagt es die Erklaerung vorher.
      const genau = [...p.schritte.map(schrittSatz), p.log_mit ? t("log_mit") : null, t("passiert.bleibt")].filter(Boolean).join(" ");
      const danach = p.hinweise.includes("ini_fehlt") ? t(laden.length ? "passiert_danach" : "passiert_danach_boon") : null;
      const rest = [danach, t("passiert.zurueck")].filter(Boolean).join(" ");
      if (laden.length) return mit("p", "zugang-text arcdps-passiert", Dom.begriffMitText(t("passiert_kurz", { teile: teileText(laden) }), genau), " ", rest);
      // Das "?" steht am Wort, das es erklaert. Der Satz nennt, was sich wirklich aendert, nicht immer
      // "Log-Speicherung", auch wenn nur die Ziel-Sperre fehlt.
      const satz = offen(p).length ? t("passiert_einstellungen", { liste: einstellungNamen(offen(p)) }) : t("passiert_logs");
      const wort = t("log_speicherung");
      const stelle = satz.indexOf(wort);
      if (stelle < 0) return mit("p", "zugang-text arcdps-passiert", Dom.begriffMitText(satz, genau), " ", rest);
      return mit("p", "zugang-text arcdps-passiert", satz.slice(0, stelle), Dom.begriffMitText(wort, genau),
        satz.slice(stelle + wort.length), " ", rest);
    }

    /**
     * Angebot: erst die Aussage, dann was der Knopf tut, dann das Risiko. Was danach kommt (erster Spielstart), zeigt
     * Phase 1 selbst.
     */
    function angebot(p) {
      if (nurAnzeige(p)) {
        aenderung(p);
        return;
      }
      const neu = p.schritte.some((s) => s.teil === "arcdps" && s.art === "neu");
      // Fehlt arcdps nur in einem Teil der Ordner, nennt der Satz sie (die anderen bleiben, wie sie sind).
      const ohne = zeilen.filter((z) => z.aktiv && z.zustand === "fehlt");
      const teils = neu && ohne.length && ohne.length < zeilen.filter((z) => z.aktiv).length;
      // Die Aussage als Ueberschrift: sie soll vor allem anderen auffallen, der Knopf folgt.
      const text = absatz(teils ? t("lokal_teils", { ordner: ohne.map(ordnerName).join(", ") }) : t(neu ? "angebot" : "angebot_rest"), "zugang-unter");
      // Ein Absatz statt drei Zeilen: so passt das Angebot im Assistenten auch bei 960x570 ohne Rollen.
      const vorher = mit("div", "arcdps-vorher", mit("p", "", el("strong", "", t("vorher_titel")), " ", t("vorher_spiel"), " ", t("vorher_risiko")));
      zeigen("angebot", text, passiert(p), vorher, ...neben(p.hinweise),
        // Im Assistenten geht es ums Einrichten; Rueckgaengig steht dort erst nach einem Lauf (kurze Karte).
        knoepfe(hauptKnopf(knopfText(p), einrichten), anleitungKnopf()),
        imAssistent ? null : zurueckBereich());
    }

    /**
     * Nur die Anzeige der Boon Table aendert sich: kein Risiko-Kasten, der Log-Status bleibt sichtbar, als Hinweis
     * nur "Spiel muss geschlossen sein".
     */
    function aenderung(p) {
      // Ohne eigene Wahl (Vorauswahl des Plans) gibt es nichts "noch nicht Uebernommenes", nur den Schritt selbst.
      zeigen("aenderung", absatz(t("passiert.table_ini_ini")), p.logs_an ? logsUndBoon([]) : null, hinweis(t("geschlossen")),
        ...neben(p.hinweise), knoepfe(hauptKnopf(knopfText(p), einrichten)), imAssistent ? null : zurueckBereich());
    }

    /**
     * Stand auf dem PC ohne Quellen: eingerichtet mit Version und Log-Status, oder noch nicht. Der Knopf fragt danach
     * deltaconnected.com und GitHub; der Satz darunter sagt das vorher.
     */
    function lokal(p) {
      const nachsehen = () => { online = true; melden(null); planen(); };
      const satz = absatz(t("quellen_satz"), "zugang-text klein");
      // Mehrere Ordner, aber nicht in allen arcdps: die Pill sagt "Noch offen" statt "Eingerichtet" (Plan Addons 4).
      const ohne = zeilen.filter((z) => z.aktiv && z.zustand === "fehlt");
      if (p.arcdps_version && ohne.length) {
        zeigen("lokal_teils", absatz(t("lokal_teils", { ordner: ohne.map(ordnerName).join(", ") }), "zugang-unter"),
          knoepfe(hauptKnopf(t("fuer_mich"), nachsehen), anleitungKnopf()), satz, zurueckBereich());
        return;
      }
      if (p.arcdps_version && offen(p).length) {
        einstellungenZeigen(p, nachsehen, satz);
        return;
      }
      if (p.arcdps_version) {
        zeigen("lokal_da", absatz(t("alles_da", { version: p.arcdps_version })), p.logs_an ? logsUndBoon(p.hinweise) : null,
          ...neben(p.hinweise), knoepfe(sperrKnopf(t("updates_suchen"), nachsehen)), satz, zurueckBereich());
        return;
      }
      zeigen("lokal_fehlt", absatz(t("lokal_fehlt"), "zugang-unter"), knoepfe(hauptKnopf(t("fuer_mich"), nachsehen), anleitungKnopf()),
        satz, zurueckBereich());
    }

    /**
     * arcdps ist da, aber in der arcdps.ini fehlen empfohlene Werte. Je Wert Name und Nutzen; der Knopf schreibt nur
     * die ini (kein Download, mit Rueckgaengig), "Nach Updates sehen" bleibt Nebenweg.
     */
    function einstellungenZeigen(p, nachsehen, quellenSatz) {
      const codes = offen(p);
      const liste = mit("ul", "arcdps-schrittliste arcdps-einstellungen", ...codes.map((c) => mit("li", "offen",
        el("span", "arcdps-haken", "○"), mit("span", "", el("strong", "", `${einstellung(c, "name")}:`), " ", einstellung(c, "nutzen", "")))));
      zeigen("einstellungen", absatz(t("einstellungen_titel"), "zugang-unter"), liste,
        absatz(`${t("einstellungen_text")} ${t("passiert.zurueck")}`, "zugang-text klein"), hinweis(t("geschlossen")),
        ...neben(p.hinweise), knoepfe(hauptKnopf(einstellungKnopf(codes), () => einstellungenUebernehmen(codes)),
          sperrKnopf(t("updates_suchen"), nachsehen)), quellenSatz, zurueckBereich());
    }

    /** Schreibt die fehlenden Werte (`arcdps_einstellungen_uebernehmen`), meldet und plant neu. */
    async function einstellungenUebernehmen(codes) {
      melden(null);
      const a = await App.api("arcdps_einstellungen_uebernehmen");
      const code = a.fehler || a.fehler_code;
      if (code) {
        const text = Mitglied.tOder(`addons.code.${code}`, codeText(code));
        melden(text, { nochmal: WIEDERHOLEN.includes(code) ? [t("nochmal"), () => einstellungenUebernehmen(codes)] : null });
        return;
      }
      melden(t("einstellungen_ok", { liste: einstellungNamen(codes) }), { gut: true });
      await planen();
    }

    function allesDa(p) {
      // "Eingerichtet" sagt schon die Pill; der Text nennt nur noch die Version.
      zeigen("alles_da", p.arcdps_version ? absatz(t("alles_da", { version: p.arcdps_version })) : null, logsUndBoon(p.hinweise),
        ...neben(p.hinweise), knoepfe(sperrKnopf(t("neu_pruefen"), planen)), zurueckBereich());
    }

    /**
     * "Es klappt nicht?", eingeklappt: kommt nach dem Spielstart nichts, liegt arcdps vielleicht in einem anderen
     * Ordner als dem, aus dem gespielt wird. Eingeklappt, damit es nicht mit dem Hauptweg konkurriert.
     */
    function klapptNicht(...knoepfeDazu) {
      const ordnerKnopf = imAssistent ? sperrKnopf(t("ordner_hinzufuegen"), ordnerHinzufuegen) : null;
      return mit("details", "arcdps-klappt-nicht", el("summary", "", t("klappt_nicht")),
        absatz(t("phase1_anderer_ordner", { exe: konfig.exe }), "zugang-text klein"), knoepfe(ordnerKnopf, ...knoepfeDazu));
    }

    /**
     * Phase 1 ohne Automatik (arcdps lag schon da): die arcdps.ini entsteht erst beim ersten Spielstart. Der offene
     * Schritt bleibt sichtbar, die Reihenfolge bis zum letzten Knopf steht vorab da.
     */
    function phase1(hinweise = []) {
      const liste = mit("ul", "arcdps-schrittliste",
        mit("li", "fertig", el("span", "arcdps-haken", "✓"), el("span", "", t("phase1_erledigt"))),
        mit("li", "offen", el("span", "arcdps-haken", "○"), el("span", "", t("phase1_offen"))));
      const reihenfolge = mit("ol", "arcdps-liste", ...[1, 2, 3, 4].map((n) => el("li", "", t(`phase1_schritt.${n}`, { knopf: t("logs_einschalten") }))));
      zeigen("phase1", liste, reihenfolge, ...neben(hinweise), knoepfe(hauptKnopf(t("neu_pruefen"), planen)), klapptNicht(),
        zurueckBereich());
    }

    /**
     * Phase 1 mit Automatik: das Mitglied muss nur spielen. Danach schaltet der Hintergrund-Takt die Log-Speicherung
     * ein; die Karte fragt alle `warten_ms` nach. `laeufe`: Zahl der beendeten Automatik-Laeufe beim Plan.
     */
    function wartet(hinweise, laeufe) {
      const liste = mit("ul", "arcdps-schrittliste",
        mit("li", "fertig", el("span", "arcdps-haken", "✓"), el("span", "", t("phase1_erledigt"))),
        mit("li", "offen", el("span", "arcdps-haken", "○"), el("span", "", t("wartet_offen"))));
      zeigen("wartet", liste, absatz(t(imAssistent ? "wartet_text" : "wartet_text_kurz")), ...neben(hinweise),
        klapptNicht(sperrKnopf(t("neu_pruefen"), planen)), zurueckBereich());
      beobachten(laeufe);
    }

    /**
     * Fragt im Zustand "wartet" nach dem Zaehler `automatik_laeufe` (Stand des Plans, so geht kein Lauf dazwischen
     * verloren); bei neuem Lauf neu planen. Endet, wenn die Karte weg ist.
     */
    function beobachten(vorher) {
      const nr = ++beobachter; // nur die neueste Beobachtung fragt weiter
      const aktuell = () => nr === beobachter && wurzel.isConnected && wurzel.dataset.zustand === "wartet";
      const schauen = async () => {
        if (!aktuell()) return;
        const s = await App.api("arcdps_stand");
        if (!aktuell()) return;
        if (s.fehler || s.laeuft || s.automatik_laeufe === vorher) {
          setTimeout(schauen, konfig.warten_ms);
          return;
        }
        await planen({ frisch: true });
        // Ein beendeter Lauf ohne Erfolg ist endgueltig (die Automatik vergisst den Ordner): der Grund steht ueber dem
        // neuen Zustand. Startet nur das Spiel, endet kein Lauf, die Karte wartet weiter.
        if (s.ergebnis && s.ergebnis !== "ok") melden(codeText(s.grund));
      };
      setTimeout(schauen, konfig.warten_ms);
    }

    function unterbrochen() {
      zeigen("unterbrochen", absatz(t("unterbrochen")),
        knoepfe(hauptKnopf(t("rueckgaengig"), () => zuruecknehmen("letzter", false)), sperrKnopf(t("nochmal_einrichten"), einrichten)));
    }

    /**
     * Ablehnung oder Fehler: Text zum Code und was jetzt hilft. `ausLauf`: der Code kam aus einem Lauf, "Nochmal
     * versuchen" startet dann bei voruebergehenden Fehlern neu. "fehler" (rot) nur nach einem Lauf.
     */
    function ablehnung(code, text = null, ausLauf = false, zustand = "abgelehnt", betrifft = null) {
      const fehlt = code === "spiel_fehlt";
      // Ordner da, aber keiner angehakt: der Haken hilft (er plant selbst neu), "Ordner hinzufuegen" steht darunter.
      const ohneHaken = fehlt && zeilen.length > 0 && !imAssistent;
      const nochmal = () => (ausLauf && WIEDERHOLEN.includes(code) ? einrichten() : planen());
      const zurueck = code === "zuruecksetzen_fehlgeschlagen" ? sperrKnopf(t("rueckgaengig"), () => zuruecknehmen("letzter", false)) : null;
      // Spiel nicht gefunden: der Knopf steht direkt unter Text und Tipp, auch im Assistenten; in der Fusszeile war
      // er zu weit weg vom Satz, der ihn nennt.
      let erster = fehlt ? sperrKnopf(t("ordner_hinzufuegen"), ordnerHinzufuegen, true) : hauptKnopf(t("nochmal"), nochmal);
      if (ohneHaken) erster = null;
      const tipp = fehlt && !ohneHaken ? absatz(t("spiel_fehlt_tipp"), "zugang-text klein") : null;
      zeigen(zustand, mit("p", "zugang-meldung arcdps-code", ohneHaken ? t("ohne_haken") : text || codeText(code)), tipp,
        betrifft ? absatz(t("betrifft", { ordner: betrifft }), "zugang-text klein") : null,
        knoepfe(erster, fehlt && !ohneHaken ? sperrKnopf(t("nochmal"), nochmal) : null, zurueck, anleitungKnopf(), hilfeKnopf()));
    }

    /* ---------- Einrichten ---------- */

    async function einrichten() {
      melden(null);
      const antwort = await App.api("arcdps_einrichten", anzeige || "unveraendert", profil);
      if (antwort.fehler && antwort.fehler !== "laeuft_schon") {
        // Abschalter des Servers: derselbe Text wie in der Planung.
        if (antwort.fehler === "abgeschaltet") ablehnung(antwort.fehler);
        else ablehnung(null, Darstellung.fehlerText(antwort.fehler));
        return;
      }
      laufen();
    }

    /** Zustand "Laeuft": Schrittliste mit Haken, Balken und was gerade passiert; fragt alle `stand_ms`. */
    function laufen() {
      const schritte = PHASEN.map((p) => mit("li", "", el("span", "arcdps-haken", "○"), el("span", "", t(`phase.${p}`))));
      const fuellung = el("div", "fortschritt-fuellung");
      const spur = mit("div", "fortschritt-spur arcdps-spur", fuellung);
      spur.setAttribute("role", "progressbar");
      spur.setAttribute("aria-valuemin", "0");
      spur.setAttribute("aria-valuemax", "100");
      const jetzt = absatz("", "zugang-text klein arcdps-jetzt");
      jetzt.setAttribute("aria-live", "polite");
      zeigen("laeuft", absatz(t("laeuft_text"), "zugang-text klein"),
        mit("ol", "arcdps-schritte", ...schritte), spur, jetzt);

      async function abfragen() {
        const s = await App.api("arcdps_stand");
        if (!wurzel.isConnected && s.laeuft) return; // Ansicht weg; die neue Komponente fragt selbst weiter
        if (s.fehler) {
          ablehnung(null, Darstellung.fehlerText(s.fehler));
          return;
        }
        if (!s.laeuft) {
          ergebnis(s);
          return;
        }
        const nr = Math.max(0, PHASEN.indexOf(s.phase));
        schritte.forEach((li, i) => {
          li.className = i < nr ? "fertig" : i === nr ? "jetzt" : "";
          li.firstChild.textContent = i < nr ? "✓" : i === nr ? "●" : "○";
        });
        // Gesamtbalken: jede Phase ein Fuenftel, innerhalb der Phase nach dem gemeldeten Prozent.
        const gesamt = Math.round(((nr + (Number(s.prozent) || 0) / 100) / PHASEN.length) * 100);
        fuellung.style.width = `${Math.max(2, gesamt)}%`;
        spur.setAttribute("aria-valuenow", String(gesamt));
        const teilName = s.teil ? t(`teil.${s.teil}`) : t("teil.arcdps");
        const welcher = s.ordner_gesamt > 1 ? `${t("ordner_nr", { nr: s.ordner_nr, gesamt: s.ordner_gesamt })} ` : "";
        jetzt.textContent = welcher + t(`jetzt.${PHASEN[nr]}`, { teil: teilName });
        setTimeout(abfragen, konfig.stand_ms);
      }
      abfragen();
    }

    /** Ende eines Laufs: ein Fehler steht sofort da, sonst entscheidet der neue Plan (Fertig, Phase 1, Rest). */
    function ergebnis(s) {
      laeufe = s.laeufe || laeufe;
      if (s.ergebnis !== "ok") {
        // Bei mehreren Ordnern sagt eine Zeile, welcher gescheitert ist (die anderen bleiben eingerichtet).
        const ids = Object.keys(s.ordner_fehler || {});
        const betrifft = zeilen.length > 1 ? zeilen.filter((z) => ids.includes(z.id)).map(ordnerName).join(", ") : "";
        ablehnung(s.grund || "unerwartet", null, true, s.ergebnis === "abgelehnt" ? "abgelehnt" : "fehler", betrifft || null);
        return;
      }
      planen({ frisch: true });
    }

    /**
     * Fertig. Fehlen noch Einstellungen der Boon Table, bleibt der Schritt mit "Neu pruefen" offen. Pill und Haken
     * sagen schon "fertig", ein eigener Satz waere doppelt.
     */
    function fertig(hinweise) {
      const boon = hinweise.includes("ini_fehlt");
      // Was die Boon Table jetzt zeigt, steht da, denn gewaehlt hat es der Neuling nie. Im Reiter Addons zeigt
      // "Aussehen im Spiel" die Wahl daneben.
      const anzeigeText = imAssistent && !boon && ["eigene", "gruppe"].includes(anzeige) ? absatz(t(`fertig_anzeige.${anzeige}`), "zugang-text klein") : null;
      zeigen("fertig", logsUndBoon(hinweise), absatz(t(boon ? "boon_spaeter" : "fertig_tasten"), "zugang-text klein"), anzeigeText,
        ...neben(hinweise), boon ? knoepfe(sperrKnopf(t("neu_pruefen"), planen)) : null, zurueckBereich());
    }

    /* ---------- Rueckgaengig ---------- */

    /**
     * `art` "letzter" nimmt den neuesten Lauf zurueck, "alles" alle. Beide nennen die Kennung des angezeigten Laufs,
     * sonst kommt `veraltet` (Doppelklick, zweites Fenster) und nichts wird zurueckgenommen.
     */
    async function zuruecknehmen(art, bestaetigt, gemeint = null) {
      melden(null);
      if (!laeufe.length) {
        await planen();
        return;
      }
      const lauf = gemeint || laeufe[0];
      const r = await App.api(art === "alles" ? "arcdps_alles_zurueck" : "arcdps_rueckgaengig", lauf.kennung, bestaetigt);
      if (r.fehler === "veraltet") {
        await planen();
        melden(codeText("veraltet"));
        return;
      }
      if (r.fehler) {
        melden(Darstellung.fehlerText(r.fehler));
        return;
      }
      laeufe = r.laeufe || [];
      if (r.ergebnis === "vorschau") {
        alleFragen(r, lauf);
        return;
      }
      if (r.grund === "veraendert") {
        const frageLauf = laeufe.find((x) => x.kennung === lauf.kennung) || lauf;
        const nein = sperrKnopf(t("abbrechen"), planen);
        const ja = sperrKnopf(t("trotzdem"), () => zuruecknehmen(art, true, lauf));
        ja.classList.add("gefahr");
        zeigen("frage", mit("p", "konto-warnung", t("frage_veraendert", { teile: teileText(r.veraendert), zeit: laufZeit(frageLauf.zeit) })), knoepfe(ja, nein));
        nein.focus(); // zweimal Enter soll nicht versehentlich zuruecksetzen
        return;
      }
      if (r.ergebnis === "rueckgaengig") {
        await planen();
        melden(t(art === "alles" ? "zurueckgesetzt_alles" : "zurueckgesetzt", { teile: teileText(r.teile) }), { gut: true });
        return;
      }
      await planen();
      melden(codeText(r.grund), { nochmal: [t("nochmal"), () => zuruecknehmen(art, bestaetigt, lauf)] });
    }

    /**
     * Rueckfrage vor "Alles auf den Stand vor der Einrichtung": Zielstand, betroffene Teile und was sich seitdem
     * geaendert hat. Abbrechen aendert nichts, die Vorschau hat nichts geschrieben.
     */
    function alleFragen(r, lauf) {
      const eigene = laeufe.filter((x) => x.ordner === lauf.ordner);
      const erster = eigene[eigene.length - 1] || laeufe[laeufe.length - 1];
      const nein = sperrKnopf(t("abbrechen"), planen);
      const ja = sperrKnopf(t("alles_zurueckstellen"), () => zuruecknehmen("alles", true, lauf));
      ja.classList.add("gefahr");
      const verlust = r.veraendert.length ? mit("p", "konto-warnung", t("frage_alles_verlust", { teile: teileText(r.veraendert) })) : null;
      zeigen("frage", absatz(t("frage_alles", { zeit: laufZeit(erster && erster.zeit), teile: teileText(r.teile) })), verlust, knoepfe(ja, nein));
      nein.focus(); // zweimal Enter soll nicht versehentlich zuruecksetzen
    }

    /** Erst nachsehen, ob schon eine Einrichtung laeuft (z. B. nach dem Neuzeichnen der Seite). */
    (async () => {
      zeigen("prueft", absatz(t("prueft")), el("div", "zugang-lader"));
      const s = await App.api("arcdps_stand");
      if (s.laeuft) laufen();
      else planen();
    })();
    return wurzel;
  }

  return { einstellen, teil, aktion, behebbar };
})();

/* Ein Mitglied, wie der Server es zeigt: Steckbrief, Einrichtung, Zeitleiste, Hilfesitzungen. Technik-Felder ohne
   Freigabe kommen als null und stehen als "–". "Mein Konto" und Leitstand nutzen denselben Baustein, damit das
   Mitglied sieht, was der Admin sieht. Alles per textContent. */

const Mitglied = (() => {
  const { el, mit, knopf, pill, karte, feld } = Dom;

  const STATUS = { frei: ["gruen", "✓"], wartet: ["gelb", "…"], gesperrt: ["rot", "✕"] };
  const AMPEL = { gruen: ["gruen", "✓"], gelb: ["gelb", "!"], rot: ["rot", "✕"], grau: ["grau", "?"] };
  const WORT = {
    online: ["gruen", "●"], untaetig: ["gelb", "◐"], offline: ["grau", "○"], wartet: ["gelb", "…"], gesperrt: ["rot", "✕"],
    keine_angabe: ["grau", "–"],
  };

  /** Datum und Uhrzeit ("11.12.2026 20:41", von heute "heute, 20:41") oder "-". */
  function zeitText(iso) {
    if (!iso) return "–";
    if (new Date(iso).toDateString() === new Date().toDateString()) return App.t("mitglied.heute", { uhr: Darstellung.uhrzeit(iso) });
    return Darstellung.datum(iso, true);
  }

  /** "vor 5 Min." / "vor 3 Std." / "vor 2 Tagen" (fuer "zuletzt aktiv"). */
  function vorText(iso) {
    if (!iso) return App.t("mitglied.nie");
    const minuten = Math.max(0, Math.round((Date.now() - new Date(iso)) / 60000));
    if (minuten < 60) return App.t("mitglied.vor_min", { n: minuten });
    if (minuten < 48 * 60) return App.t("mitglied.vor_std", { n: Math.round(minuten / 60) });
    return App.t("mitglied.vor_tage", { n: Math.round(minuten / 1440) });
  }

  /** Text aus de.json; fehlt der Schluessel (z. B. neuer Code vom Server), steht `ersatz` da. */
  function tOder(schluessel, ersatz, werte = {}) {
    const text = App.t(schluessel, werte);
    return text === schluessel ? ersatz : text;
  }

  const ROLLEN = ["mitglied", "raidlead", "verwalter", "admin", "ohne_gilde"];
  /** Name einer Rolle; der Server nennt ein Mitglied in Zugang und Leitstand noch `anfaenger` (Name vor Schema 12). */
  const rolleText = (rolle) => {
    const name = rolle === "anfaenger" ? "mitglied" : rolle;
    return App.t(`rolle.${ROLLEN.includes(name) ? name : "unbekannt"}`);
  };
  /** Rolle in der Gilde (Leitstand); wer ohne Gilde arbeitet, hat dort keine. */
  const rolleVon = (d) => rolleText(d.ohne_gilde ? "ohne_gilde" : d.rolle);
  /** "Mitverantwortlich fuer eure Gilde: <Name>, Kontakt: die Verwalter <Namen>" (DSGVO Art. 26). */
  const verantwortlich = (g) => (Array.isArray(g.verwalter) && g.verwalter.length
    ? App.t("gilde.verantwortlich", { gilde: g.name, verwalter: g.verwalter.join(", ") })
    : App.t("gilde.verantwortlich_ohne", { gilde: g.name }));
  const statusPill = (status) => pill(App.t(`mitglied.status_${status in STATUS ? status : "frei"}`), ...(STATUS[status] || STATUS.frei));
  /** Ampel als Pill; `vorne` (z. B. "Einrichtung") steht davor, wo kein Feldname dabeisteht. */
  function ampelPill(ampel, vorne = "", eigenerText = null) {
    const text = eigenerText || App.t(`einrichtung.ampel.${ampel in AMPEL ? ampel : "grau"}`);
    return pill(vorne ? `${vorne}: ${text}` : text, ...(AMPEL[ampel] || AMPEL.grau));
  }

  /** "jetzt" nur, wenn das Mitglied gerade online und aktiv ist; sonst "vor ..." (gespeicherter Stand). */
  function zuletztAktiv(d) {
    if (d.aktiv === null || d.aktiv === undefined) return "–"; // nicht freigegeben
    return d.online && d.aktiv ? App.t("leitstand.jetzt") : vorText(d.zuletzt_aktiv);
  }

  /** Statuswort des Leitstands (online, untaetig, offline, wartet, gesperrt, keine_angabe) als Pill mit Zeichen. */
  function wortPill(wort) {
    return pill(App.t(`leitstand.wort.${wort in WORT ? wort : "offline"}`), ...(WORT[wort] || WORT.offline));
  }

  /** Verbindung in Worten: "Online", "Online, aber gerade nicht am PC", "Offline, zuletzt online vor 3 Std.". */
  function verbindung(d) {
    if (d.online === null || d.online === undefined) return "–";
    if (d.online && d.aktiv === null) return App.t("mitglied.online_nur");
    if (d.online) return App.t(d.aktiv ? "mitglied.online" : "mitglied.untaetig");
    if (!d.zuletzt_online) return App.t("mitglied.offline");
    return App.t("mitglied.offline_seit", { vor: vorText(d.zuletzt_online) });
  }

  /**
   * Stand der ersten Einfuehrung: fertig, "Schritt 3 von 5 (arcdps einrichten)" oder, ohne Angabe, was das Konto selbst
   * zeigt: Schritt 2 (Anmeldung) ist geschafft.
   */
  function einfuehrung(e) {
    if (e && e.fertig) return App.t("mitglied.einfuehrung_fertig");
    if (e && Number.isInteger(e.schritt)) {
      const name = App.t(`assistent.s${e.schritt}_titel`);
      return App.t("mitglied.einfuehrung_schritt", { n: e.schritt, gesamt: Assistent.gesamt, name });
    }
    return App.t("mitglied.einfuehrung_angemeldet");
  }

  function letzterFehler(f) {
    if (!f) return "–";
    const code = f.code ? tOder(`fehlercode.${f.code}`, f.code) : "–";
    return App.t("mitglied.fehler_text", { code, modul: f.modul || "–", anzahl: f.anzahl || 1, zeit: zeitText(f.zeit) });
  }

  /** Karte "Steckbrief": Status, Rolle, Version und letzte Daten. `eigen`: das Mitglied liest ueber sich selbst. */
  function steckbrief(d, titel, eigen = false) {
    const rolle = mit("div", "wert", rolleText(d.rolle), el("div", "klein", App.t(eigen ? "mitglied.rolle_eigen" : "mitglied.rolle_admin")));
    // Ohne Gilde bestimmt die Rolle weiter die Tipps; dass keine Gilde dahintersteht, sagt der Status.
    const ohne = d.ohne_gilde ? el("div", "klein", App.t("rolle.ohne_gilde")) : null;
    const felder = mit("div", "steckbrief",
      feld(App.t("mitglied.status"), mit("div", "wert", statusPill(d.status), ohne)),
      feld(App.t("mitglied.rolle"), rolle),
      feld(App.t("mitglied.version"), d.version || "–"),
      feld(App.t("mitglied.verbindung"), verbindung(d)),
      feld(App.t("mitglied.zuletzt_da"), Darstellung.tag(d.zuletzt_da)),
      feld(App.t("mitglied.zuletzt_aktiv"), zuletztAktiv(d)),
      feld(App.t("mitglied.einfuehrung"), einfuehrung(d.einfuehrung)),
      feld(App.t("mitglied.einrichtung"), mit("div", "wert", ampelPill((d.einrichtung && d.einrichtung.ampel) || "grau"))),
      feld(App.t("mitglied.letzter_fehler"), letzterFehler(d.letzter_fehler)),
      feld(App.t("mitglied.seit"), Darstellung.tag(d.erstellt)),
      feld(App.t("mitglied.anmeldung"), zeitText(d.letzte_anmeldung)),
    );
    if (d.status === "gesperrt") {
      felder.append(feld(App.t("mitglied.gesperrt_bis"), d.gesperrt_bis ? zeitText(d.gesperrt_bis) : App.t("mitglied.unbefristet")));
      if (d.sperrgrund) felder.append(feld(App.t("mitglied.sperrgrund"), d.sperrgrund));
    }
    // Ein "?" fuer alle leeren Felder, ohne zu sagen, welches fehlt: sonst entstuende Druck auf das Mitglied.
    return karte(null, mit("div", "karte-titel", titel, " ", Dom.begriff("freigabe", "")), felder);
  }

  /**
   * Ein Punkt des Einrichtungs-Checks. `aktion(p)` gibt bei Punkten der Ein-Klick-Einrichtung {knopf} zurueck (nur
   * beim ersten); dort ersetzt der Knopf die Handanleitung.
   */
  function punkt(p, aktion, darstellung) {
    const code = p.code;
    // Die Stufe wird ein Klassenname: nur bekannte Werte, alles andere zaehlt als grau (Hinweis S, Spiegel).
    const stufe = typeof p.stufe === "string" && Object.hasOwn(AMPEL, p.stufe) ? p.stufe : "grau";
    // "In Ordnung" sagt schon die Pill; der Titel stuende dort nur ein zweites Mal.
    const titel = code === "ok" ? null : el("div", "einrichtung-titel", tOder(`einrichtung.code.${code}.titel`, code));
    const eigen = darstellung.pill ? darstellung.pill(p) : null;
    const ampel = eigen ? pill(eigen.text, AMPEL[stufe][0], eigen.zeichen || AMPEL[stufe][1]) : ampelPill(stufe);
    // Ohne Bereich, wo der Titel ihn schon nennt (Assistent: "HEALING STATS" ueber "Healing Stats fehlt").
    const bereich = darstellung.ohneBereich && titel ? null : el("div", "einrichtung-bereich", App.t(`einrichtung.bereich.${p.bereich}`));
    const zeile = mit("div", `einrichtung-punkt ${stufe}`, ampel, mit("div", "", bereich, titel));
    const mitEinheit = (k, w) => { const e = tOder(`einrichtung.einheit.${k}`, ""); return e ? `${w} ${e}` : w; };
    // Schalter der arcdps-ini (0/1) als "aus"/"an"; der technische Name der Einstellung bleibt im Tooltip.
    const roh = p.werte || {};
    const schalter = ["0", "1"].includes(String(roh.ist)) && ["0", "1"].includes(String(roh.soll));
    const lesbar = (k, w) => (schalter && (k === "ist" || k === "soll") ? App.t(`einrichtung.schalter_${w}`) : mitEinheit(k, w));
    const werte = Object.entries(roh).filter(([k, w]) => w !== null && w !== "" && !(schalter && k === "schluessel"))
      .map(([k, w]) => `${tOder(`einrichtung.wert.${k}`, k)}: ${lesbar(k, w)}`);
    if (werte.length) {
      const zeileWerte = el("div", "klein", werte.join(" · "));
      if (schalter && roh.schluessel) zeileWerte.title = `${App.t("einrichtung.wert.schluessel")}: ${roh.schluessel}`;
      zeile.lastChild.append(zeileWerte);
    }
    if (stufe === "rot" || stufe === "gelb") {
      const auto = aktion ? aktion(p) : null;
      // Steht der Knopf direkt hier, sagt er alles; der Satz "Das macht ..." stuende sonst doppelt darueber.
      if (auto && auto.knopf) zeile.lastChild.append(mit("div", "einrichtung-aktion", auto.knopf));
      else {
        const weg = auto ? App.t("einrichtung.beheben_automatisch") : App.t(`einrichtung.code.${code}.beheben`);
        zeile.lastChild.append(mit("div", "einrichtung-beheben", el("strong", "", App.t("einrichtung.beheben")), " ", weg));
      }
    }
    return zeile;
  }

  /**
   * Karte "Einrichtung": Probleme zuerst, dann was in Ordnung ist. `aktion(punkt)` kann einen Knopf setzen,
   * `darstellung.pill(punkt)` ersetzt Wort und Zeichen der Pill.
   */
  function einrichtung(d, knoepfe = [], aktion = null, darstellung = {}) {
    const punkte = d.einrichtung_punkte || [];
    const reihenfolge = { rot: 0, gelb: 1, grau: 2, gruen: 3 };
    const sortiert = [...punkte].sort((a, b) => (reihenfolge[a.stufe] ?? 9) - (reihenfolge[b.stufe] ?? 9));
    const kopf = mit("div", "einrichtung-kopf", ampelPill((d.einrichtung && d.einrichtung.ampel) || "grau"),
      el("span", "klein", d.einrichtung_zeit ? App.t("mitglied.geprueft_am", { zeit: zeitText(d.einrichtung_zeit) }) : App.t("mitglied.nie_geprueft")), ...knoepfe);
    const leer = App.t("mitglied.einrichtung_leer");
    const liste = punkte.length ? mit("div", "einrichtung-liste", ...sortiert.map((p) => punkt(p, aktion, darstellung))) : el("p", "klein", leer);
    return karte(App.t("mitglied.einrichtung_titel"), kopf, liste);
  }

  /** Text eines Ereignisses aus de.json (`ereignis.<art>.v<sv>`); unbekannte Arten mit ihrem Namen. */
  function ereignisText(e) {
    const d = e.daten || {};
    const werte = {
      ...d,
      rolle: d.rolle ? rolleText(d.rolle) : "–",
      grund: d.grund ? tOder(`gruende.${d.grund}`, d.grund) : "–",
      ampel: d.ampel ? App.t(`einrichtung.ampel.${d.ampel}`) : "–",
      einfuehrung: einfuehrung(d),
      dauer: d.dauer_s !== undefined ? Math.round(d.dauer_s / 60) : "–",
      bis: d.bis ? zeitText(d.bis) : App.t("mitglied.unbefristet"),
      // arcdps_einrichtung: "eingerichtet" oder "nicht begonnen (das Spiel lief)"
      arcdps_ausgang: d.ergebnis ? tOder(`arcdps.ausgang.${d.ergebnis}`, String(d.ergebnis)) : "–",
      arcdps_grund: d.grund ? ` (${tOder(`arcdps.kurz.${d.grund}`, String(d.grund))})` : "",
      // Was in der Gilden-Verwaltung geschah, welches Recht und durch wen (Wahl aus ereignisse.json)
      was: d.was ? tOder(`ereignis.was.${d.was}`, String(d.was)) : "–",
      recht: d.recht ? tOder(`gilde.recht.${d.recht}`, String(d.recht)) : "–",
      durch: d.durch ? tOder(`ereignis.durch.${d.durch}`, String(d.durch)) : "–",
    };
    return tOder(`ereignis.${e.art}.v${e.sv}`, e.art, werte);
  }

  /**
   * Karte mit Titel; `zu` zeigt sie zugeklappt (der Titel ist dann der Knopf zum Aufklappen, wie auf der Kampfseite).
   */
  function karteOderZu(titel, zu, ...inhalt) {
    if (!zu) return karte(titel, ...inhalt);
    // Kein "?" im Titel ("Hilfesitzungen"): ein Klick darauf klappte sonst die Karte statt der Erklaerung auf.
    return karte(null, mit("details", "aufklapp", el("summary", "ohne-begriff", titel), mit("div", "aufklapp-inhalt", ...inhalt)));
  }

  /** Karte "Zeitleiste" mit "Mehr laden"; `laden(seite)` liefert {eintraege, gesamt}; `zu` = zugeklappt. */
  function zeitleiste(erste, laden, zu = false) {
    const liste = el("ol", "zeitleiste");
    const mehr = knopf(App.t("mitglied.mehr"), async () => {
      mehr.disabled = true;
      seite += 1;
      zeigen(await laden(seite));
    });
    let seite = 0;
    let gezeigt = 0;
    function zeigen(antwort) {
      if (!antwort || antwort.fehler) return;
      for (const e of antwort.eintraege) liste.append(mit("li", "", el("span", "mono zeitleiste-zeit", zeitText(e.zeit)), el("span", "", ereignisText(e))));
      gezeigt += antwort.eintraege.length;
      mehr.hidden = gezeigt >= antwort.gesamt;
      mehr.disabled = false;
    }
    zeigen(erste);
    const leer = !erste || erste.fehler || !erste.eintraege.length ? el("p", "klein", App.t("mitglied.zeitleiste_leer")) : null;
    return karteOderZu(App.t("mitglied.zeitleiste_titel"), zu, el("p", "klein", App.t("mitglied.zeitleiste_hinweis")), leer, liste, mehr);
  }

  /** Karte "Hilfesitzungen": Beginn, Ende, Dauer, wer begonnen hat; `zu` = zugeklappt. */
  function hilfesitzungen(d, zu = false) {
    const s = d.hilfesitzungen || [];
    if (!s.length) return karteOderZu(App.t("mitglied.hilfe_titel"), zu, el("p", "klein", App.t("mitglied.hilfe_leer")));
    const kopf = mit("tr", "", ...["hilfe_beginn", "hilfe_ende", "hilfe_dauer", "hilfe_von"].map((k) => el("th", "", App.t(`mitglied.${k}`))));
    const zeilen = s.map((h) => {
      const beginn = h.begonnen_um || h.angefragt_um;
      const minuten = h.begonnen_um && h.beendet_um ? Math.round((new Date(h.beendet_um) - new Date(h.begonnen_um)) / 60000) : null;
      return mit("tr", "", el("td", "mono", zeitText(beginn)), el("td", "mono", zeitText(h.beendet_um)),
        el("td", "mono", minuten === null ? "–" : App.t("mitglied.minuten", { n: minuten })),
        el("td", "", App.t(h.gestartet_von === "admin" ? "mitglied.von_admin" : "mitglied.von_mitglied")));
    });
    return karteOderZu(App.t("mitglied.hilfe_titel"), zu, mit("div", "quer", mit("table", "tabelle dicht", mit("thead", "", kopf), mit("tbody", "", ...zeilen))));
  }

  return {
    steckbrief, einrichtung, zeitleiste, hilfesitzungen, karteOderZu, statusPill, ampelPill, wortPill, rolleText, rolleVon, zeitText,
    zuletztAktiv, einfuehrung, tOder, verantwortlich,
  };
})();

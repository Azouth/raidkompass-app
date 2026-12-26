/* Reiter Addons: Deine Guild-Wars-2-Ordner (arcdps einrichten, je Ordner ein Haken), Log-Ordner (ein Speicherort
   fuer alle), Aussehen im Spiel (Farbvorlage, Boon Table) und Am Golem testen; die letzten beiden zugeklappt.
   Pfade kommen nur gekuerzt und nur fuer den eigenen Bildschirm. Die einzige Pfad-Eingabe ist der Speicherort;
   Python prueft ihn (log_ordner.pruefen). Alles per textContent. */

(() => {
  const { el, mit, knopf, karte, pill } = Dom;
  const t = (name, werte) => App.t(`addons.${name}`, werte);
  // Ordnernamen (nach Art) und Boon-Table-Wahl kommen aus den arcdps-Texten, damit beide Stellen gleich heissen.
  const ordnerName = (o) => Mitglied.tOder(`arcdps.ordner_art.${o.art}`, o.art);
  const ANZEIGEN = ["eigene", "gruppe", "unveraendert"];
  const NICHT_AENDERN = "nicht_aendern";
  // Beispielzeilen der Vorschau: Spezialisierung und Beruf (Index der Berufsfarben in arcdps, 1 = Waechter).
  const BEISPIEL = [["Firebrand", 1, 31240, 100], ["Virtuoso", 7, 29880, 96], ["Berserker", 2, 28410, 91], ["Scourge", 8, 21950, 70], ["Herald", 9, 19620, 63]];
  let nachricht = null; // {karte, text, gut}: Rueckmeldung, die nach dem Neuzeichnen stehen bleibt
  let aussehenOffen = false;

  /** Rueckmeldung unter einer Aktion, fuer Bildschirmleser angesagt; `karte` sagt, wo sie nach dem Neuzeichnen steht. */
  function meldung(name) {
    const m = el("p", "einst-meldung addons-meldung");
    m.setAttribute("aria-live", "polite");
    if (nachricht && nachricht.karte === name) {
      m.textContent = nachricht.text;
      m.classList.toggle("gut", Boolean(nachricht.gut));
      nachricht = null;
    }
    return m;
  }

  /** Satz zu einem Code: erst die Addons-Texte, dann die der Einrichtung, sonst der allgemeine Fehlertext. */
  const codeText = (code) => Mitglied.tOder(`addons.code.${code}`, Mitglied.tOder(`arcdps.code.${code}`, Darstellung.fehlerText(code)));

  /**
   * Aktion, die in die arcdps.ini schreibt: Antwort auswerten, Seite neu zeichnen, Rueckmeldung zeigen. Fehler stehen
   * sofort da, sonst `erfolg(antwort)`.
   */
  async function schreiben(name, rueck, aufruf, erfolg) {
    rueck.textContent = "";
    const a = await aufruf();
    if (a.fehler || a.fehler_code) {
      rueck.textContent = codeText(a.fehler || a.fehler_code);
      rueck.classList.remove("gut");
      rueck.classList.add("fehler");
      return;
    }
    nachricht = { karte: name, text: erfolg(a), gut: true };
    App.aktualisieren();
  }

  /**
   * Satz nach dem Schreiben: wie viele Ordner, und mit `ohne` was mit Ordnern ohne arcdps.ini passiert (nur bei den
   * Farben; beim Log-Ordner sagt es die Karte ohnehin).
   */
  function geschrieben(a, ok, ohne = null) {
    const teile = [t(Darstellung.jeZahl(ok, a.geaendert.length), { anzahl: a.geaendert.length })];
    if (ohne && a.ohne_ini && a.ohne_ini.length) teile.push(t(ohne, { anzahl: a.ohne_ini.length }));
    return teile.join(" ");
  }

  /* ---------- Deine Guild-Wars-2-Ordner ---------- */

  function ordnerKarte() {
    const k = karte(t("ordner_titel"), Arcdps.teil());
    k.classList.add("addons-ordner");
    return k;
  }

  /* ---------- Log-Ordner ---------- */

  /**
   * Speicherort als Eingabe mit fester Endung `\arcdps.cbtlogs` (haengt arcdps selbst an), "Uebernehmen",
   * "Durchsuchen ..." und "Standard (Dokumente)". Weicht ein Ordner ab: gelber Hinweis mit "Hier speichern lassen".
   */
  function logKarte(log) {
    const rueck = meldung("log");
    const feld = el("input", "addons-pfad");
    feld.type = "text";
    feld.id = "addons-speicherort";
    feld.value = log.pfad || "";
    feld.spellcheck = false;
    feld.autocomplete = "off";
    feld.maxLength = 260;
    // Ueberschrift mit "?" ausserhalb eines <label>: ein Klick auf das "?" setzte sonst nur den Fokus ins Feld.
    const label = mit("div", "label addons-label", Dom.begriff("speicherort"));
    feld.setAttribute("aria-label", App.t("begriffe.speicherort.name"));
    const eingabe = mit("div", "addons-eingabe", feld, el("span", "addons-endung", `\\${log.endung}`));
    const uebernehmen = knopf(t("uebernehmen"), () => schreiben("log", rueck, () => App.api("log_ordner_setzen", feld.value), (a) => {
      const satz = geschrieben(a, "log_ok");
      return (a.hinweise || []).includes("onedrive") ? `${satz} ${t("onedrive")}` : satz;
    }), true);
    feld.addEventListener("keydown", (e) => { if (e.key === "Enter") uebernehmen.click(); });
    const durchsuchen = knopf(t("durchsuchen"), async () => {
      const a = await App.api("log_ordner_durchsuchen");
      if (a.ok) {
        feld.value = a.pfad;
        feld.focus();
        rueck.classList.remove("fehler");
        rueck.textContent = t("durchsucht");
      } else if (a.fehler) {
        rueck.textContent = codeText(a.fehler);
        rueck.classList.add("fehler");
      }
    });
    const standard = log.standard ? null : knopf(t("standard"), () => schreiben("log", rueck, () => App.api("log_ordner_standard"), (a) => geschrieben(a, "standard_ok")));
    const anzahl = el("p", "zugang-text", log.anzahl ? t(Darstellung.jeZahl("anzahl", log.anzahl), { anzahl: App.zahl(log.anzahl) }) : t("anzahl_leer"));
    let abweichend = null;
    if (log.abweichend.length) {
      const namen = log.abweichend.map(ordnerName).join(", ");
      const angleichen = knopf(t("angleichen"), () => schreiben("log", rueck, () => App.api("log_ordner_angleichen"), (a) => geschrieben(a, "angeglichen")));
      abweichend = mit("div", "arcdps-hinweis addons-abweichend", el("span", "arcdps-hinweis-zeichen", "!"),
        mit("div", "", el("p", "", t("abweichend", { ordner: namen, anzahl: log.abweichend.length })), mit("div", "knoepfe", angleichen)));
    }
    // Spielordner ohne arcdps.ini (arcdps fehlt oder das Spiel lief noch nicht): sie folgen beim Einrichten.
    const ohneIni = log.ohne_ini.length ? el("p", "zugang-text klein", t("log_ohne_ini", { ordner: log.ohne_ini.map(ordnerName).join(", ") })) : null;
    const text = el("p", "zugang-text", t("log_text"));
    const k = karte(t("log_titel"), text, label, eingabe,
      mit("div", "knoepfe", uebernehmen, durchsuchen, standard), anzahl, abweichend, ohneIni, rueck);
    k.classList.add("addons-log");
    Dom.begriffe(text, Dom.begriffNamen(["log"])); // im Satz ("Logs"), nicht im Titel "Log-Ordner"
    return k;
  }

  /* ---------- Aussehen im Spiel ---------- */

  /** Mini-Fenster wie in arcdps: Titel, fuenf Berufsbalken, Boon-Zeile. Farben aus dem Block, den die Vorlage schreibt. */
  function miniFenster(v) {
    const fenster = el("div", "addons-mini");
    fenster.setAttribute("aria-hidden", "true");
    const farben = { "--mini-fenster": v.fenster, "--mini-titel": v.titel, "--mini-text": v.text, "--mini-rahmen": v.rahmen, "--mini-grau": v.text_grau };
    for (const [name, wert] of Object.entries(farben)) if (typeof wert === "string") fenster.style.setProperty(name, wert);
    const zeilen = BEISPIEL.map(([name, beruf, dps, breite]) => {
      const balken = el("span", "addons-mini-balken");
      balken.style.width = `${breite}%`;
      if (typeof (v.berufe || [])[beruf] === "string") balken.style.background = v.berufe[beruf];
      return mit("div", "addons-mini-zeile", balken, el("span", "addons-mini-name", name), el("span", "addons-mini-zahl", App.zahl(dps)));
    });
    fenster.append(el("div", "addons-mini-titel", "Target DPS"), ...zeilen,
      mit("div", "addons-mini-boons", el("span", "", "Boons"), ...["25", "100", "100", "98", "100"].map((z) => el("span", "", z))));
    return mit("div", "addons-mini-grund", fenster);
  }

  function aussehenKarte(a) {
    const rueck = meldung("aussehen");
    let farbe = a.gewaehlt || a.aktuell || NICHT_AENDERN;
    if (farbe !== NICHT_AENDERN && !a.vorlagen.some((v) => v.id === farbe)) farbe = NICHT_AENDERN;
    let anzeige = a.anzeige || "unveraendert";
    const kurz = el("p", "zugang-text", t("aussehen_kurz", { farbe: t(`farbe.${a.aktuell || a.gewaehlt || NICHT_AENDERN}`), anzeige: App.t(`arcdps.anzeige.${a.anzeige || "unveraendert"}`) }));
    const voll = el("div", "addons-aussehen-voll");
    const umschalten = knopf(t(aussehenOffen ? "zuklappen" : "vorlage_waehlen"), () => {
      aussehenOffen = !aussehenOffen;
      App.aktualisieren();
    });
    umschalten.setAttribute("aria-expanded", String(aussehenOffen));
    const k = karte(t("aussehen_titel"), kurz, aussehenOffen ? null : el("p", "zugang-text klein", t("aussehen_gilt")), mit("div", "knoepfe", umschalten), voll, rueck);
    k.classList.add("addons-aussehen");
    k.classList.toggle("offen", aussehenOffen);
    if (!aussehenOffen) return k;

    const karten = mit("div", "addons-vorlagen");
    karten.setAttribute("role", "radiogroup");
    karten.setAttribute("aria-label", t("farben_titel"));
    const zeichnenVorlagen = () => karten.replaceChildren(...[...a.vorlagen, { id: NICHT_AENDERN }].map((v) => {
      const eingabe = el("input");
      eingabe.type = "radio";
      eingabe.name = "addons-farbe";
      eingabe.id = `addons-farbe-${v.id}`;
      eingabe.checked = v.id === farbe;
      eingabe.addEventListener("change", () => { farbe = v.id; zeichnenVorlagen(); });
      const marken = [];
      if (v.id === a.aktuell) marken.push(pill(t("aktuell"), "grau"));
      // Gewaehlt, aber die ini hat sie noch nicht: das sagt die gelbe Pill.
      if (v.id === farbe && farbe !== a.aktuell && farbe !== NICHT_AENDERN) marken.push(pill(t("nicht_uebernommen"), "gelb", "!"));
      const bild = v.vorschau ? miniFenster(v.vorschau) : el("div", "addons-mini-leer", t("farbe_text.nicht_aendern"));
      // Nur Knopf und Name sind das <label>; die ganze Karte waehlt per Klick mit (Vorschau ist kein Text zum Lesen).
      const kopf = mit("label", "addons-vorlage-kopf", eingabe, el("b", "", t(`farbe.${v.id}`)));
      kopf.htmlFor = eingabe.id;
      const vorlage = mit("div", v.id === farbe ? "addons-vorlage gewaehlt" : "addons-vorlage", kopf,
        mit("div", "addons-vorlage-marken", ...marken), bild, v.vorschau ? el("p", "zugang-text klein", t(`farbe_text.${v.id}`)) : null);
      vorlage.addEventListener("click", (e) => { if (!e.target.closest("label") && !eingabe.checked) eingabe.click(); });
      return vorlage;
    }));
    zeichnenVorlagen();

    const gruppe = mit("div", "auswahl-gruppe");
    gruppe.setAttribute("role", "radiogroup");
    gruppe.setAttribute("aria-label", App.t("arcdps.anzeige_titel"));
    for (const w of ANZEIGEN) {
      const eingabe = el("input");
      eingabe.type = "radio";
      eingabe.name = "addons-anzeige";
      eingabe.id = `addons-anzeige-${w}`;
      eingabe.checked = w === anzeige;
      eingabe.addEventListener("change", () => { anzeige = w; });
      const label = mit("label", "auswahl", eingabe, el("span", "", App.t(`arcdps.anzeige.${w}`)));
      label.htmlFor = eingabe.id;
      gruppe.append(label);
    }
    const uebernehmen = knopf(t("uebernehmen"), () => schreiben("aussehen", rueck, () => App.api("aussehen_uebernehmen", farbe, anzeige), (antwort) => {
      const satz = geschrieben(antwort, "aussehen_ok", "aussehen_ohne_ini");
      return antwort.ausgelassen ? `${satz} ${t("ausgelassen")}` : satz;
    }), true);
    voll.append(el("p", "zugang-unter", t("farben_titel")), karten, el("p", "zugang-unter", App.t("arcdps.anzeige_titel")), gruppe,
      el("p", "zugang-text klein", App.t("arcdps.anzeige_text")),
      mit("div", "arcdps-hinweis", el("span", "arcdps-hinweis-zeichen", "!"), el("span", "", App.t("arcdps.geschlossen"))),
      mit("div", "knoepfe", uebernehmen), el("p", "zugang-text klein", t("aussehen_gilt")));
    Dom.begriffe(voll, Dom.begriffNamen(["boon_table"]));
    return k;
  }

  /* ---------- Am Golem testen ---------- */

  function golemKarte(g, offen = false) {
    const k = karte(t("golem_titel"));
    k.classList.add("addons-golem");
    const zeichnen = (daten, auf) => {
      const liste = auf
        ? mit("div", "addons-golem-spalten",
          mit("div", "", el("p", "zugang-unter", t("golem_boons", { anzahl: daten.boons.length })), BoonListe.zeichnen(daten.boons, daten.symbole)),
          mit("div", "", el("p", "zugang-unter", t("golem_zustaende", { anzahl: daten.zustaende.length })), BoonListe.zeichnen(daten.zustaende, daten.symbole)))
        : BoonListe.zeichnen(daten.boons, daten.symbole, { kompakt: true });
      const ganz = knopf(t(auf ? "golem_weniger" : "golem_liste"), () => zeichnen(daten, !auf));
      ganz.setAttribute("aria-expanded", String(auf));
      const text = el("p", "zugang-text", t(auf ? "golem_text_voll" : "golem_text"));
      k.replaceChildren(el("div", "karte-titel", t("golem_titel")), text, liste,
        mit("div", "knoepfe", ganz, knopf(t("golem_anleitung"), () => App.oeffnen("guides", { slug: daten.slug }))));
      k.classList.toggle("offen", auf);
      // Nur im Satz: im Titel zerlegte das "?" die Zeile (Titel ist eine Flex-Zeile).
      Dom.begriffe(text, Dom.begriffNamen(["golem_boon", "zustand", "golem", "arena_konsole"]));
      // Fehlende Symbole (erster Start, Abruf im Hintergrund) setzt SymbolNachladen ein, ohne neu zu zeichnen; beim
      // ersten Zeichnen haengt die Karte noch nicht im Dokument, dann startet es die Seite.
      if (k.isConnected) SymbolNachladen.starten(k);
    };
    zeichnen(g, offen);
    return k;
  }

  App.seite({
    id: "addons",
    titelSchluessel: "nav.addons",
    icon: "addons",
    async laden() {
      return App.api("addons_stand");
    },
    zeichnen(ziel, seite, d) {
      ziel.innerHTML = App.titelzeile(App.t("nav.addons"), t("unter"));
      if (d.fehler) {
        ziel.append(el("section", "karte fehler", Darstellung.fehlerText(d.fehler)));
        return;
      }
      ziel.append(ordnerKarte(), logKarte(d.log), mit("div", "addons-unten", aussehenKarte(d.aussehen), golemKarte(d.golem)));
      SymbolNachladen.starten(ziel);
    },
  });
})();

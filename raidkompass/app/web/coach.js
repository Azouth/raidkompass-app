/* Einstieg des Raidkompass: Symbole und Texte laden, Zugang pruefen (teile/zugang.js), nach Updates suchen, Puls
   abfragen, Huelle starten, sobald der Zugang frei ist. Meldet Fensternutzung, offene Ansicht (nur in einer
   Hilfesitzung) und Skriptfehler. Eigene Datei, weil die Content-Security-Policy keine Inline-Skripte erlaubt. */

(async () => {
  // Stilles Neuzeichnen (kern) setzt data-fertig nicht zurueck; Darstellung markiert die Seite so lange als "laedt nach".
  const stillNeuZeichnen = App.aktualisieren;
  App.aktualisieren = () => Darstellung.still(stillNeuZeichnen);
  const linie = (pfade) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${pfade}</svg>`;
  App.symbole({
    start: linie('<path d="M3 11l9-7.5 9 7.5"/><path d="M5.5 9.5V20h13V9.5"/>'),
    kaempfe: linie('<path d="M5 19 19 5"/><path d="M14 5h5v5"/><path d="M5 5l14 14" opacity=".35"/>'),
    verlauf: linie('<path d="M3 17l5-6 4 3 8-9"/><path d="M15 5h5v5"/>'),
    // Mein Charakter: Helm mit Sichtschlitz
    charakter: linie('<path d="M5 12a7 7 0 0 1 14 0v7H5z"/><path d="M8 13h8"/><path d="M12 13v6"/>'),
    // Raid-Builds: Schild mit Schwert (Ausruestung und Spielweise)
    builds: linie('<path d="M12 3l7 3v5c0 4.5-3 8-7 10-4-2-7-5.5-7-10V6z"/><path d="M12 7v9M9.5 13.5h5"/>'),
    konto: linie('<circle cx="12" cy="8" r="3.6"/><path d="M4.5 20c1.2-3.6 4-5.4 7.5-5.4s6.3 1.8 7.5 5.4"/>'),
    // Addons: Puzzleteil (arcdps und Erweiterungen, die man ins Spiel steckt)
    addons: linie('<path d="M4 8h4a2 2 0 1 1 4 0h4v4a2 2 0 1 1 0 4v4H4v-4a2 2 0 1 0 0-4z"/>'),
    einstellungen: linie('<circle cx="12" cy="12" r="3"/><path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3M5.3 5.3l2.1 2.1M16.6 16.6l2.1 2.1M5.3 18.7l2.1-2.1M16.6 7.4l2.1-2.1"/>'),
    // Bild im Assistenten: Spiel (Schwert), Log-Datei (Blatt mit Zeilen)
    spiel: linie('<path d="M14.5 4.5 19.5 4.5 19.5 9.5 9 20 4 15z"/><path d="M7 13l4 4M4 20l2.5-2.5"/>'),
    logdatei: linie('<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4"/><path d="M9 12h6M9 15.5h6M9 19h4"/>'),
    admin: linie('<rect x="3" y="4" width="18" height="13" rx="2"/><path d="M8 21h8M12 17v4"/><path d="M7 13l3-3 2 2 4-4"/>'),
    // Raid-Abend: Mond ueber drei Balken (Versuche eines Abends)
    abend: linie('<path d="M19 4.5a5 5 0 1 1-6 6.2 4 4 0 0 0 6-6.2z"/><path d="M5 20v-4M9 20v-7M13 20v-3"/>'),
    // Termine (Raid-Anmeldung): Kalenderblatt mit Haken
    termine: linie('<rect x="3.5" y="5" width="17" height="15.5" rx="2.5"/><path d="M3.5 10h17M8 3v4M16 3v4"/><path d="M9 15l2 2 4-4"/>'),
    // Boss-Guides: aufgeschlagenes Buch
    guides: linie('<path d="M12 6.5C10.2 5 7.6 4.5 4 4.5v13c3.6 0 6.2.5 8 2 1.8-1.5 4.4-2 8-2v-13c-3.6 0-6.2.5-8 2z"/><path d="M12 6.5v13"/>'),
    // Glocke oben rechts und Gilde verwalten: Banner an einer Stange
    glocke: linie('<path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15z"/><path d="M10 20.5a2 2 0 0 0 4 0"/>'),
    gilde: linie('<path d="M6 21V3"/><path d="M6 4h12l-2.5 4L18 12H6"/>'),
  });

  /* Sprache: Python waehlt sie (sprache.py) und prueft ihre Textdatei; fehlende Schluessel kommen aus dem
     Deutschen (kern zaehlt sie in App.ersatzGenutzt). */
  const info = await App.api("app_info");
  const sprache = typeof info.sprache === "string" ? info.sprache : "de";
  try {
    const laden = async (name) => [name, await (await fetch(`texte/${name}.json`)).json()];
    const baeume = Object.fromEntries(await Promise.all([...new Set([sprache, "de"])].map(laden)));
    App.texte(baeume[sprache], baeume.de);
  } catch (e) {
    document.getElementById("inhalt").textContent = `Texte konnten nicht geladen werden: ${e}`;
    return;
  }
  App.sprache(sprache); // lang an <html>, Zahlen, Datum und Sortierung; vor App.starten
  Datenschutz.einstellen(info); // Rechtstexte in der Fassung der App-Sprache, sonst deutsch
  if (info.sprache_hinweis) {
    Hilfe.meldung(App.t("sprache.neu_hinweis"), { bleibt: true, klasse: "nachricht", gruppe: "sprache" });
    App.api("einstellung_setzen", "sprache_hinweis", false); // nur einmal (sprache.bisherige_behalten)
  }
  if (info.sprache_fehlt) Hilfe.meldung(App.t(`sprache.texte_fehlen_${info.sprache_fehlt}`), { bleibt: true, klasse: "dringend", gruppe: "sprache" });

  /* Skriptfehler als Ereignis: nur Art, Datei und Zeile, nie der Meldungstext (kann Daten enthalten) */
  const fehlerMelden = (art, datei, zeile) => App.api("js_fehler", String(art || "Error"), String(datei || "-"), Number(zeile) || 0);
  window.addEventListener("error", (e) => fehlerMelden(e.error && e.error.name, e.filename, e.lineno));
  window.addEventListener("unhandledrejection", (e) => fehlerMelden(e.reason && e.reason.name ? e.reason.name : "Promise", "-", 0));

  if (info.animationen_reduzieren) document.body.classList.add("ruhig");
  App.aussehen(info.aussehen); // vor Anmeldung und Einfuehrung, damit schon sie im gewaehlten Thema erscheinen
  /* Beim Start beiseitegelegte, beschaedigte Dateien: die Meldung bleibt, bis man sie schliesst, auch ueber
     Anmeldung und Einfuehrung. */
  const reparatur = { datenbank: "app.reparatur_datenbank", einstellungen: "app.reparatur_einstellungen" };
  for (const art of info.reparatur || []) {
    if (reparatur[art]) Hilfe.meldung(App.t(reparatur[art]), { bleibt: true, klasse: "dringend", gruppe: `reparatur-${art}` });
  }
  const anzeige = info.anzeige || { puls_ms: 2000, aktualisieren_min_s: 8, untaetig_nach_s: 300 };
  Arcdps.einstellen(anzeige); // vor dem Assistenten: Schritt 4 und 5 brauchen Abfragetakt und Bereiche
  Zugang.einstellen(anzeige);
  Mitschauen.einstellen(anzeige);

  /* Puls: Fortschritt der Auswertung im Kopf; bei neuen Ergebnissen die offene Seite auffrischen */
  const kopf = document.getElementById("kopf-import");
  /** Restdauer in Worten: unter einer Stunde in Minuten, darueber in halben Stunden ("1,5 Stunden"). */
  const restDauer = (minuten) => {
    if (minuten < 60) return App.t(minuten <= 1 ? "aufbereiten.minute" : "aufbereiten.minuten", { n: App.zahl(Math.max(1, minuten)) });
    const stunden = Math.round(minuten / 30) / 2;
    return App.t(stunden === 1 ? "aufbereiten.stunde" : "aufbereiten.stunden", { n: App.zahl(stunden, stunden % 1 ? 1 : 0) });
  };
  /* Seiten mit noch nicht aufbereiteten Kaempfen haben einen leeren Platz `data-aufbereiten-stand`; der Puls
     fuellt ihn mit Rest und Dauer, ohne dass sich die Seite erneuern muss. */
  const aufbereitenStand = (a) => {
    const offen = a && a.offen > 0;
    const text = !offen ? ""
      : App.t(Darstellung.jeZahl(a.pause ? "aufbereiten.stand_pause" : "aufbereiten.stand", a.offen), {
        offen: App.zahl(a.offen),
        dauer: Number.isFinite(a.minuten) ? restDauer(a.minuten) : "–",
      });
    for (const platz of document.querySelectorAll("[data-aufbereiten-stand]")) {
      if (platz.textContent !== text) platz.textContent = text;
    }
  };
  /* Messpunkte der Latenz-Messung (app/latenz.py): nur die Nummer des neuen Kampfes, die Seite und ob das Fenster
     sichtbar war; Python stempelt die Zeit. */
  const messen = (art, seite, kampfId) => {
    if (info.messung) App.api("latenz", art, seite, kampfId, !document.hidden);
  };
  let letzterKampf = null; // Nummer des neuesten Kampfes beim letzten Puls; null bis der erste Puls da war
  let kampfBekannt = false;
  let ungezeichnet = []; // neue Kaempfe, die noch kein Neuzeichnen der Seite gesehen hat
  /* Auffrischen hoechstens alle `aktualisieren_min_s`. Eine Aenderung waehrend der Sperre wird danach nachgeholt,
     sonst bliebe ein fertiger Kampf unsichtbar. */
  let letzterStand = null;
  let letzteAuffrischung = 0;
  let offen = false;
  let nachholTakt = null;
  function auffrischen() {
    nachholTakt = null;
    const seite = App.aktiveSeite();
    if (!offen || !seite || !seite.aktualisieren) {
      offen = false;
      return;
    }
    const rest = letzteAuffrischung + anzeige.aktualisieren_min_s * 1000 - Date.now();
    if (rest > 0) {
      nachholTakt = setTimeout(auffrischen, rest);
      return;
    }
    offen = false;
    letzteAuffrischung = Date.now();
    const gesehen = ungezeichnet;
    ungezeichnet = [];
    const gezeichnet = App.aktualisieren();
    if (gesehen.length) Promise.resolve(gezeichnet).then(() => gesehen.forEach((id) => messen("gezeichnet", seite.id, id)));
  }
  async function puls() {
    const p = await App.api("puls");
    if (p.fehler || !p.import) return;
    Zugang.aktualisieren(p.zugang, p.live);
    Hilfe.puls(p.hilfe, p.zugang); // hilfe.js: Kopfknopf, Leiste der Hilfesitzung, Hinweise, Meldungen
    LeadPlan.puls(p.plan); // lead_plan.js: neue Planversion des gewaehlten Abends gleich im Guide
    Mitschauen.puls(p.anstoesse); // mitschauen.js: Leisten des Leads, Nachrichten, Ort der Guide-Seite
    // Die arcdps-Automatik hat nach dem ersten Spielstart die Log-Speicherung eingeschaltet.
    if (p.arcdps_fertig) Hilfe.meldung(App.t("arcdps.automatik_fertig"), { gruppe: "arcdps" });
    const i = p.import;
    const laeuft = i.wartend + i.laeuft > 0;
    /* Neue Logs zuerst; danach das Aufbereiten alter Kaempfe (laeuft erst, wenn keine neuen warten) */
    const a = i.aufbereiten;
    const aufbereiten = !laeuft && a && a.offen > 0;
    kopf.hidden = !laeuft && !aufbereiten;
    let begriff = "auswertung";
    let text = "";
    if (laeuft) {
      text = App.t("app.auswertung_laeuft", { erledigt: App.zahl(i.erledigt), gesamt: App.zahl(i.gesamt) });
    } else if (aufbereiten) {
      begriff = "aufbereiten";
      const zahlen = { erledigt: App.zahl(a.erledigt), gesamt: App.zahl(a.gesamt) };
      text = a.pause ? App.t("aufbereiten.kopf_pause", zahlen) : App.t("aufbereiten.kopf", zahlen);
      if (Number.isFinite(a.minuten)) text += App.t("aufbereiten.kopf_rest", { dauer: restDauer(a.minuten) });
    }
    aufbereitenStand(a);
    // Eigener, fester Text mit "?" (App.begriff escapt); nur bei neuem Text neu setzen, sonst schloesse
    // der Puls eine offene Erklaerung.
    if (text && kopf.dataset.text !== text) {
      kopf.dataset.text = text;
      kopf.innerHTML = App.begriff(begriff, text, true, true);
    }
    const seite = App.aktiveSeite();
    const kampf = i.neuester_kampf_id;
    if (kampfBekannt && Number.isInteger(kampf) && kampf !== letzterKampf) {
      messen("erkannt", seite ? seite.id : "", kampf);
      ungezeichnet = [...ungezeichnet, kampf].slice(-10);
    }
    kampfBekannt = true;
    letzterKampf = kampf;
    // Der neueste Kampf gehoert dazu: ein ersetzter Kampf aendert die Zaehler nicht. Laufende Raid-Abende und
    // Raid-Termine (Pushes) kommen im Puls nur als Kennung; die offene Seite zeichnet dann mit derselben Sperre neu.
    const abende = Array.isArray(p.abende) ? p.abende.join(",") : "";
    const termine = typeof p.termine === "string" ? p.termine : "";
    const stand = `${i.fertig}|${i.abgelehnt}|${i.fehler}|${i.wartend > 0}|${i.neuester_kampf_id}|${abende}|${termine}`;
    if (letzterStand !== null && stand !== letzterStand) offen = true;
    letzterStand = stand;
    if (offen && nachholTakt === null) auffrischen();
  }
  /* Benutzt oder untaetig: untaetig nach `untaetig_nach_s` ohne Eingabe oder bei minimiertem Fenster.
     Python bekommt nur den Wechsel. */
  let letzteEingabe = Date.now();
  let gemeldetAktiv = true;
  const aktivPruefen = () => {
    const aktiv = !document.hidden && Date.now() - letzteEingabe < anzeige.untaetig_nach_s * 1000;
    if (aktiv !== gemeldetAktiv) {
      gemeldetAktiv = aktiv;
      App.api("aktivitaet", aktiv);
    }
  };
  for (const art of ["mousemove", "mousedown", "keydown", "wheel"]) {
    window.addEventListener(art, () => { letzteEingabe = Date.now(); if (!gemeldetAktiv) aktivPruefen(); }, { passive: true });
  }
  document.addEventListener("visibilitychange", aktivPruefen);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) messen("sichtbar", null, null); });
  setInterval(aktivPruefen, 10000);

  /* Ansicht: Reiter, Titel, Boss, in einer Hilfesitzung auch die Daten der Seite (Python entscheidet, was hinausgeht) */
  App.beiAnsicht(({ seite, parameter }) => {
    // "Normalwert" steht in Saetzen (Einordnung des Schadens): "?" beim ersten Vorkommen je Seite, im Wort der Sprache.
    Dom.begriffe(document.getElementById("inhalt"), Dom.begriffNamen(["normalwert"]));
    Hilfe.nummerieren(document.getElementById("inhalt")); // Ziele zum Hervorheben, vor jedem Umsortieren
    const titel = document.querySelector("#inhalt .titelzeile h1");
    const boss = parameter && Number.isInteger(parameter.boss_id) ? parameter.boss_id : null;
    App.api("ansicht_melden", {
      reiter: seite.elter || seite.id, titel: titel ? titel.textContent : "", boss_id: boss, inhalt: Hilfe.inhalt(seite),
    });
  });

  /* Breite Tabellen: Hinweis "nach rechts rollen", auch wenn eine Tabelle spaeter aufklappt oder das Fenster
     kleiner wird. Beobachtet werden nur neue Elemente, der Hinweis selbst loest nichts aus. */
  const inhalt = document.getElementById("inhalt");
  let querTakt = null;
  const querPruefen = () => {
    clearTimeout(querTakt);
    querTakt = setTimeout(() => Darstellung.querHinweise(inhalt), 100);
  };
  new MutationObserver(querPruefen).observe(inhalt, { childList: true, subtree: true });
  window.addEventListener("resize", querPruefen);

  /* Reiter "Admin" nur fuer Admins; "Raid-Abend" steht fuer alle da, die Lead-Teile zeigt die Seite nach der
     Rolle, die Python prueft. Der Server prueft jede Admin-Anfrage trotzdem selbst. "Termine" nur mit einer Gilde. */
  const adminSeite = App.seiten.find((s) => s.id === "admin");
  const termineSeite = App.seiten.find((s) => s.id === "termine");
  // "Gilde verwalten": Verwalter und Raid-Leads der aktiven Gilde, nur mit eingeschalteten Gilden.
  const gildeSeite = App.seiten.find((s) => s.id === "gilde");
  let rolle = null;
  function rolleSetzen(stand) {
    const m = stand && stand.mitglied;
    const aktiv = m && m.gilden_an && Array.isArray(m.gilden) ? m.gilden.find((g) => g.id === m.gilde) : null;
    const gildenRolle = aktiv && ["verwalter", "raidlead"].includes(aktiv.rolle) ? aktiv.rolle : "";
    // Die Gilde gehoert in den Schluessel: die Termine-Seite zeigt die Daten der aktiven Gilde.
    const neu = m ? `${m.rolle}|${gildenRolle}|${m.gilde ?? ""}` : null;
    if (neu === rolle) return;
    const vorher = rolle;
    rolle = neu;
    adminSeite.menue = Boolean(m) && m.rolle === "admin";
    gildeSeite.menue = Boolean(gildenRolle);
    termineSeite.menue = Boolean(m) && Number.isInteger(m.gilde);
    const offen = App.aktiveSeite();
    if (vorher === null || !offen) return;
    // Rolle oder Gilde hat sich im Betrieb geaendert: Menue und offene Seite neu zeichnen (Raid-Abend mit oder ohne
    // Lead-Teile), Seiten ohne passende Rolle oder ohne Gilde verlassen.
    const gesperrt = [adminSeite, gildeSeite, termineSeite].some((s) => !s.menue && (offen.id === s.id || offen.elter === s.id));
    App.oeffnen(gesperrt ? "start" : offen);
  }

  /* Rechtliche Links im Fuss der Leiste. Eingeklappt stehen sie hinter dem "§": ein Klick oeffnet sie als Liste
     rechts daneben, Esc, ein Klick daneben oder Fokus woanders schliesst sie. */
  const links = document.getElementById("sidebar-links");
  const recht = document.getElementById("sidebar-recht");
  // Offen haengt die Liste am body: in der Leiste schnitte deren Rollbereich sie ab, und mit Glas (backdrop-filter)
  // bezoege sich position: fixed auf die Leiste statt aufs Fenster.
  const linksPlatz = [links.parentElement, links.nextSibling];
  const rechtZu = () => {
    links.classList.remove("offen");
    recht.setAttribute("aria-expanded", "false");
    if (links.parentElement !== linksPlatz[0]) linksPlatz[0].insertBefore(links, linksPlatz[1]);
  };
  for (const [seite, schluessel] of [["datenschutz", "datenschutz.knopf"], ["nutzung", "datenschutz.nutzung"], ["impressum", "datenschutz.impressum"]]) {
    const link = document.getElementById(`sidebar-${seite}`);
    link.textContent = App.t(schluessel);
    link.addEventListener("click", () => { rechtZu(); App.oeffnen(seite); });
  }
  recht.dataset.tipp = App.t("datenschutz.leiste_kurz");
  recht.setAttribute("aria-label", recht.dataset.tipp);
  recht.addEventListener("click", () => {
    if (links.classList.contains("offen")) { rechtZu(); return; }
    links.classList.add("offen");
    recht.setAttribute("aria-expanded", "true");
    document.body.append(links);
    const r = recht.getBoundingClientRect();
    links.style.left = `${Math.round(recht.closest(".sidebar").getBoundingClientRect().right + 8)}px`;
    links.style.top = `${Math.round(Math.max(8, r.bottom - links.offsetHeight))}px`;
    links.querySelector("button").focus();
  });
  document.addEventListener("click", (e) => { if (!links.contains(e.target) && !recht.contains(e.target)) rechtZu(); });
  document.addEventListener("focusin", (e) => { if (!links.contains(e.target) && e.target !== recht) rechtZu(); });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && links.classList.contains("offen")) { rechtZu(); recht.focus(); }
  });

  setInterval(puls, anzeige.puls_ms);
  // Ein verdecktes Fenster drosselt die Takte; beim Wiederauftauchen sofort nachsehen statt bis zu einer Minute.
  document.addEventListener("visibilitychange", () => { if (!document.hidden) puls(); });
  Zugang.starten(() => {
    Hilfe.starten(anzeige); // vor App.starten: merkt sich die Daten der Seiten fuer die Spiegelansicht
    // Logo steht als Bild in index.html, nicht als Symbol. Die Wahl der Seitenleiste merkt sich die App
    // in ihren Einstellungen (das App-Fenster behaelt nichts ueber einen Neustart).
    return App.starten({
      start: Sprachwahl.seiteDanach() || "start", // nach dem Sprachwechsel zurueck in die Einstellungen
      navigation: {
        eingeklappt: info.navigation_eingeklappt,
        merken: (zu) => App.api("einstellung_setzen", "navigation_eingeklappt", zu),
      },
    });
  }, (stand) => {
    rolleSetzen(stand);
    OhneGilde.neuerStand(stand); // Angebote "Gilde X nutzt Raidkompass. Beitreten?"
  }).then(() => {
    // Nach dem ersten Zugangsstand, nicht erst mit der Huelle: wer in Einfuehrung oder Anmeldung haengt, soll das
    // Update trotzdem sehen. Nicht frueher: beim Pflicht-Update sucht dessen Karte selbst.
    Update.starten(anzeige);
  });
  App.api("start_fertig"); // die erste Ansicht ("Pruefen") steht: Startzeit ins Protokoll
})();

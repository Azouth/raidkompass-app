/* Hilfe im ganzen Fenster: Kopfknopf "Hilfe holen", Ticketliste, Leiste einer Hilfesitzung, Angebots-Dialog,
   Hinweise und Meldungen. Alles folgt dem Stand, den Python aus der Live-Verbindung meldet; der Server ist die
   einzige Quelle. Daten gehen nur in einer eigenen Sitzung hinaus, Python schneidet sie zu. Fremde Texte nur als
   Text. */

const Hilfe = (() => {
  const { el, mit, knopf, karte, pill } = Dom;
  const STATUS_FARBE = { offen: "gelb", in_arbeit: "akzent", erledigt: "gruen" };
  const STATUS_ZEICHEN = { offen: "!", in_arbeit: "…", erledigt: "✓" };
  // `.gd-boss`: Wing-Leisten und Boss-Kacheln (Kaempfe, Boss-Guides), damit der Admin auf einen Wing zeigen kann.
  const ZIELE = ".karte, tr, .pill, .knopf, .kachel, .gd-boss, h1";
  let stand = { eigen: null, team: [], ungelesen: { eigen: 0, team: 0 } };
  let leisteMerkmal = null;
  let dialogFuer = null; // Sitzung, fuer die der Angebots-Dialog offen ist
  let grenzen = {}; // text_max, hinweis_max, hervorheben_s, meldung_s, ... aus app.json
  let rolle = null; // eigene Rolle laut Zugang (Team-Ansichten; der Server prueft trotzdem)
  let ticketTeam = false; // Ticket-Verwaltung laut Server (`ticket_team`: der Betreiber)
  let leadFragen = false; // liest Fragen an die Raid-Leads seiner Gilden (`lead_fragen`)
  let ichId = null; // eigene Mitgliedsnummer laut Zugang: sich selbst kann ein Admin keine Hilfe anbieten
  let hinweis = null; // {seite, nummer} des Hinweises, den das Mitglied noch nicht weggeklickt hat
  let gestartet = false; // beiAnsicht nur einmal anmelden
  const angeboten = new Map(); // Mitglied -> Zeitpunkt des eigenen Angebots, bis der Server es meldet
  const plaetze = new WeakMap(); // Platz aus knopfFuer -> Mitglied, damit der Puls den Knopf auffrischen kann
  const daten = new Map(); // Seite -> zuletzt geladene Daten

  const sekunden = (name, standard) => (Number(grenzen[name]) || standard) * 1000;
  const partner = () => (stand.eigen && stand.eigen.partner) || "-";

  /** Umhuellt `laden` jeder Seite, damit ihre Daten fuer die Spiegelansicht bereitliegen. */
  function seitenBeobachten() {
    for (const s of App.seiten) {
      if (typeof s.laden !== "function" || s.ladenBeobachtet) continue;
      const original = s.laden;
      s.laden = async (...argumente) => {
        const ergebnis = await original(...argumente);
        daten.set(s.id, ergebnis);
        return ergebnis;
      };
      s.ladenBeobachtet = true;
    }
  }

  /** Zustand einer Seite fuer den Spiegel: `spiegel()` der Seite, sonst die zuletzt geladenen Daten. */
  function zustandVon(seite) {
    if (typeof seite.spiegel !== "function") return daten.get(seite.id);
    try {
      return seite.spiegel();
    } catch {
      return undefined;
    }
  }

  /** Inhalt fuer die Meldung der Ansicht: Daten nur mit offener eigener Sitzung (Python prueft noch einmal). */
  function inhalt(seite) {
    const zustand = stand.eigen ? zustandVon(seite) : undefined;
    return zustand === undefined ? { seite: seite.id } : { seite: seite.id, daten: zustand };
  }

  /**
   * Meldet einen neuen Zustand der Seite `seite` (Seiten-id) ohne neues `laden`, z. B. Guide-Schritt oder
   * Einfuehrungsschritt; `zustand` hat dasselbe Format wie `spiegel()` der Seite.
   */
  function zustandGeaendert(seite, zustand) {
    if (typeof seite !== "string") return;
    const meldung = stand.eigen ? { seite, daten: zustand } : { seite };
    App.api("ansicht_melden", { reiter: seite, titel: "", boss_id: null, inhalt: meldung });
  }

  /** Nummeriert die Ziele direkt nach dem Zeichnen; die Nummer wandert beim Sortieren mit dem Element. */
  function nummerieren(wurzel) {
    wurzel.querySelectorAll(ZIELE).forEach((e, i) => { e.dataset.hz = String(i); });
  }

  /** Das Ziel mit Nummer `nummer` in einem Bereich (gleiche Zaehlung bei Mitglied und Admin). */
  function ziel(wurzel, nummer) {
    return wurzel.querySelector(`[data-hz="${Number(nummer)}"]`);
  }

  /** Nummer eines angeklickten Elements als Ziel "e:<n>" oder null. */
  function zielVon(wurzel, element) {
    const treffer = element.closest("[data-hz]");
    return treffer && wurzel.contains(treffer) ? `e:${treffer.dataset.hz}` : null;
  }

  /** Leuchtrahmen fuer `hervorheben_s` Sekunden (Spiegelansicht des Admins; ohne Pulsieren bei ruhiger Bewegung). */
  function leuchten(element) {
    if (!element) return;
    element.scrollIntoView({ block: "nearest", behavior: App.ruhig() ? "auto" : "smooth" });
    element.classList.add("hilfe-leuchten");
    setTimeout(() => element.classList.remove("hilfe-leuchten"), sekunden("hervorheben_s", 6));
  }

  /* ---------- Hinweis beim Mitglied: bleibt, bis er weggeklickt wird ---------- */

  /** Kurzer Name eines Ziels fuer die Meldung: Kartentitel, erste Zelle einer Zeile oder sein Text. */
  function zielName(element) {
    const quelle = element.querySelector(".karte-titel, .gd-boss-name") || (element.tagName === "TR" ? element.cells[0] : null) || element;
    const kopie = quelle.cloneNode(true); // ohne die eigene Marke "Hier schauen" und versteckte Erklaerungen der Begriffe
    kopie.querySelectorAll(".hilfe-marke, .erklaerung").forEach((m) => m.remove());
    const text = (kopie.textContent || "").replace(/\?/g, " ").replace(/\s+/g, " ").trim();
    return text.length > 60 ? `${text.slice(0, 59)}…` : text;
  }

  /** Markiert das Ziel mit Rahmen, Zeichen und "Hier schauen" (nie nur Farbe). */
  function markieren(element, scrollen) {
    element.classList.add("hilfe-leuchten", "hilfe-hier");
    const marke = mit("span", "hilfe-marke", el("span", "zeichen", "→"), " ", App.t("hilfe.hier_schauen"));
    if (element.tagName === "TR") element.cells[0].prepend(marke);
    else if (element.matches(".karte, .kachel, .gd-boss")) element.prepend(marke);
    else element.before(marke);
    if (scrollen) element.scrollIntoView({ block: "center", behavior: App.ruhig() ? "auto" : "smooth" });
  }

  function hinweisEntfernen() {
    hinweis = null;
    document.querySelectorAll(".hilfe-hier").forEach((e) => e.classList.remove("hilfe-leuchten", "hilfe-hier"));
    document.querySelectorAll(".hilfe-marke").forEach((e) => e.remove());
    meldungenEntfernen("hinweis");
  }

  /** Hinweis "hier schauen" vom Admin: Ziel markieren und in der Meldung benennen. */
  function hinweisZeigen(nummer) {
    hinweisEntfernen();
    const element = ziel(document.getElementById("inhalt"), nummer);
    if (!element) {
      meldung(App.t("hilfe.hinweis_anderswo", { name: partner() }), { gruppe: "hinweis" });
      return;
    }
    hinweis = { seite: App.aktiveSeite() && App.aktiveSeite().id, nummer };
    markieren(element, true);
    const weg = knopf(App.t("hilfe.verstanden"), hinweisEntfernen, true);
    meldung(App.t("hilfe.hinweis_zeigt", { name: partner(), ziel: zielName(element) }), { knoepfe: [weg], bleibt: true, gruppe: "hinweis", klasse: "nachricht" });
  }

  /** Nach dem Neuzeichnen derselben Seite (neue Kaempfe) steht die Markierung wieder da. */
  function hinweisErneuern(seite) {
    if (!hinweis) return;
    if (!stand.eigen || hinweis.seite !== seite.id) { hinweisEntfernen(); return; }
    const element = ziel(document.getElementById("inhalt"), hinweis.nummer);
    if (element && !element.classList.contains("hilfe-hier")) markieren(element, false);
  }

  /* ---------- Ticketliste (Hilfe holen: eigene Fragen; Admin: Fragen der Gruppe) ---------- */

  const statusPill = (status) => pill(App.t(`hilfe.status.${status}`), STATUS_FARBE[status] || "grau", STATUS_ZEICHEN[status] || "");

  /** Eine Zeile der Ticketliste; Klick oeffnet das Ticket. */
  function ticketZeile(t, mitName) {
    const kopf = mit("div", "ticket-kopf",
      mitName ? el("strong", "", t.name) : null,
      statusPill(t.status),
      t.ungelesen ? pill(App.t("hilfe.neu_anzahl", { n: t.ungelesen }), "akzent", "●") : null,
      el("span", "klein grau", Mitglied.zeitText(t.aktualisiert)));
    const z = mit("button", "ticket-zeile", kopf, el("span", "ticket-vorschau", t.vorschau || ""));
    z.type = "button";
    z.addEventListener("click", () => App.oeffnen("ticket", { id: t.id }));
    return z;
  }

  /** Karte mit Tickets aus `tickets` (oder dessen Fehler); `mitName` zeigt, von wem die Frage ist. */
  function ticketListe(titel, antwort, mitName, leer) {
    if (antwort.fehler) return karte(titel, el("p", "", Darstellung.fehlerText(antwort.fehler)));
    const tickets = antwort.tickets || [];
    return karte(titel, tickets.length ? mit("div", "ticket-liste", ...tickets.map((t) => ticketZeile(t, mitName))) : el("p", "klein grau", leer));
  }

  /** Wo die Fragen stehen: fuer den Admin der Reiter Admin, fuer alle anderen "Hilfe holen". */
  const fragenSeite = () => (ticketTeam ? "admin" : "hilfe");

  /* ---------- Kopfknopf ---------- */

  function kopfKnopf() {
    let k = document.getElementById("kopf-hilfe");
    if (!k) {
      k = el("button", "knopf kopf-hilfe");
      k.type = "button";
      k.id = "kopf-hilfe";
      k.addEventListener("click", () => App.oeffnen(fragenSeite()));
      const rechts = document.querySelector(".kopf .rechts");
      if (rechts) rechts.prepend(k);
    }
    const seite = App.aktiveSeite();
    k.classList.toggle("aktiv", Boolean(seite && [fragenSeite(), "ticket"].includes(seite.id)));
    const istTeam = ticketTeam || leadFragen;
    // Wer nicht zum Team gehoert, sieht nie eine Zahl zu Fragen anderer, auch wenn eine kaeme.
    const neu = (stand.ungelesen.eigen || 0) + (istTeam ? stand.ungelesen.team || 0 : 0);
    const merkmal = `${neu}|${istTeam}`;
    if (k.dataset.merkmal === merkmal) return;
    k.dataset.merkmal = merkmal;
    k.replaceChildren(App.t(istTeam ? "hilfe.kopf_knopf_team" : "hilfe.kopf_knopf"));
    const art = istTeam ? "team" : "eigen";
    const titel = neu === 0 ? App.t("hilfe.kopf_titel_leer") : App.t(`hilfe.kopf_titel_${art}_${neu === 1 ? "1" : "n"}`, { n: neu });
    k.title = titel;
    k.setAttribute("aria-label", `${k.textContent}: ${titel}`);
    if (neu > 0) k.append(" ", el("span", "kopf-zahl", String(neu)));
  }

  /* ---------- Leiste oben (Sitzung, Anfrage, Angebot) ---------- */

  /** "seit 3 Minuten" oder "gerade eben" (als Text fuer die Leiste). */
  function seitText(iso) {
    const min = iso ? Math.max(0, Math.floor((Date.now() - new Date(iso)) / 60000)) : 0;
    return min < 1 ? App.t("hilfe.gerade_eben") : App.t(Darstellung.jeZahl("hilfe.seit_minuten", min), { n: min });
  }

  /** Name der offenen Seite, wie das Mitglied ihn oben sieht (z. B. "Auswertung: Cairn"). */
  function seitenName() {
    const h1 = document.querySelector("#inhalt h1");
    const s = App.aktiveSeite();
    return (h1 && h1.textContent.trim()) || (s && (s.titelSchluessel ? App.t(s.titelSchluessel) : s.titel)) || "-";
  }

  /** Ruft eine Hilfe-Aktion, true bei Erfolg; ein Fehler steht in `fehlerEl` (im Dialog) oder als Meldung. */
  async function aktion(name, id, knopfEl, fehlerEl = null) {
    const hatteFokus = knopfEl && document.activeElement === knopfEl;
    if (knopfEl) knopfEl.disabled = true;
    const antwort = await App.api(name, id);
    const text = antwort && antwort.fehler ? Darstellung.fehlerText(antwort.fehler) : "";
    if (fehlerEl) fehlerEl.textContent = text; else if (text) meldung(text);
    if (knopfEl) knopfEl.disabled = false;
    // Ein deaktivierter Knopf verliert den Fokus an body, sobald die Antwort etwas dauert; dann traf Esc nicht mehr
    // den Dialog, sondern das Fenster darunter (Update "Spaeter").
    const verloren = !document.activeElement || document.activeElement === document.body;
    if (hatteFokus && knopfEl.isConnected && verloren) knopfEl.focus({ preventScroll: true });
    return !text;
  }

  const spiegel = (s) => App.oeffnen("hilfe_spiegel", { sitzung: s.id, mitglied_id: s.mitglied_id });

  /** Grosser roter Knopf "x Hilfe beenden" (Mitglied und Admin): soll man nie suchen muessen. */
  function beendenKnopf(sitzung) {
    const k = knopf("", () => aktion("hilfe_beenden", sitzung.id, k));
    k.classList.add("hilfe-beenden");
    k.append(el("span", "zeichen", "✕"), " ", App.t("hilfe.hilfe_beenden"));
    return k;
  }

  /** Neu zeichnen nur, wenn dabei kein angefangener Text verloren geht. */
  function auffrischen() {
    const entwurf = [...document.querySelectorAll("#inhalt textarea")].some((t) => t.value.trim());
    if (App.aktiveSeite() && !entwurf) App.aktualisieren();
  }

  /** Zeilen der Leiste: was gerade laeuft, mit den passenden Knoepfen. */
  function leistenZeilen() {
    const zeilen = [];
    const e = stand.eigen;
    const seite = App.aktiveSeite();
    if (e && e.status === "aktiv") {
      // Bei Datenschutz, Impressum, Hilfe und Admin-Seiten sieht der Admin nur, wo du bist.
      const mitInhalt = seite && (grenzen.spiegel_seiten || []).includes(seite.id)
        && !(grenzen.spiegel_nur_ort || []).includes(seite.id);
      const text = App.t(mitInhalt ? "hilfe.leiste_aktiv" : "hilfe.leiste_aktiv_ohne_inhalt", { name: partner(), seite: seitenName() });
      zeilen.push(["aktiv", text, [beendenKnopf(e)]]);
    } else if (e && e.gestartet_von === "mitglied" && !e.admin_id) {
      const k = knopf(App.t("hilfe.zurueckziehen"), () => aktion("hilfe_beenden", e.id, k));
      zeilen.push(["wartet", App.t("hilfe.leiste_wartet"), [k]]);
    }
    const imSpiegel = seite && seite.id === "hilfe_spiegel";
    for (const s of stand.team) {
      if (s.status === "aktiv") {
        // "Ansicht oeffnen" nur, wenn sie zu ist; sonst stuende ein Knopf da, der nichts tut.
        const ansehen = imSpiegel ? null : knopf(App.t("hilfe.ansicht_oeffnen"), () => spiegel(s), true);
        zeilen.push(["aktiv", App.t("hilfe.leiste_admin_aktiv", { name: s.mitglied, seit: seitText(s.begonnen_um) }), [ansehen, beendenKnopf(s)].filter(Boolean)]);
      } else if (s.gestartet_von === "mitglied" && !s.admin_id) {
        // Zusagen bindet nur den Helfer; die Ansicht oeffnet sich erst nach dem Ja des Mitglieds.
        const bei = knopf(App.t("hilfe.beitreten"), () => aktion("hilfe_zusagen", s.id, bei), true);
        const nein = knopf(App.t("hilfe.ablehnen"), () => aktion("hilfe_beenden", s.id, nein));
        zeilen.push(["anfrage", App.t("hilfe.leiste_anfrage", { name: s.mitglied }), [bei, nein]]);
      } else {
        const zurueck = knopf(App.t("hilfe.zurueckziehen"), () => aktion("hilfe_beenden", s.id, zurueck));
        zeilen.push(["wartet", App.t("hilfe.leiste_angeboten", { name: s.mitglied }), [zurueck]]);
      }
    }
    return zeilen;
  }

  /** Setzt Leiste oder Meldungen an ihren Platz vor der App: Leiste, dann Meldungen, dann die App. */
  function einordnen(bereich) {
    const huelle = document.querySelector(".huelle");
    const stapel = document.getElementById("hilfe-meldungen");
    // Liegen die Meldungen gerade in einem Fenster, kommen sie spaeter direkt vor die App, also hinter die Leiste.
    if (bereich.id === "hilfe-leiste" && stapel && !stapel.closest("dialog")) stapel.before(bereich);
    else huelle.before(bereich);
  }

  /** Bereich oben (Leiste und Meldungen) vor der App anlegen; die App rueckt darunter. */
  function obenBereich(id, klasse) {
    let bereich = document.getElementById(id);
    if (!bereich) {
      bereich = el("div", klasse);
      bereich.id = id;
      einordnen(bereich);
      // Meldungen bleiben ueber jedem Fenster sichtbar (beschaedigte Daten auch ueber der Anmeldung).
      if (id === "hilfe-meldungen") Fenster.obenHalten(bereich, einordnen);
    }
    return bereich;
  }

  /** Die App rueckt unter Leiste und Meldungen, solange dort etwas steht. */
  function obenAnpassen() {
    const leiste = document.getElementById("hilfe-leiste");
    const stapel = document.getElementById("hilfe-meldungen");
    const belegt = (leiste && !leiste.hidden) || (stapel && stapel.children.length > 0);
    document.body.classList.toggle("mit-hilfe-leiste", Boolean(belegt));
  }

  function leisteZeichnen() {
    const seite = App.aktiveSeite();
    const merkmal = JSON.stringify([stand.eigen, stand.team, new Date().getMinutes(), seite && seite.id, seitenName()]);
    if (merkmal === leisteMerkmal) return;
    leisteMerkmal = merkmal;
    const leiste = obenBereich("hilfe-leiste", "hilfe-leiste");
    leiste.setAttribute("role", "status");
    const zeilen = leistenZeilen();
    leiste.hidden = !zeilen.length;
    leiste.replaceChildren(...zeilen.map(([art, text, knoepfe]) =>
      mit("div", `hilfe-zeile ${art}`, el("span", "hilfe-punkt"), el("span", "hilfe-text", text), mit("span", "knoepfe", ...knoepfe))));
    obenAnpassen();
  }

  /* ---------- Angebot des Admins: Dialog beim Mitglied ---------- */

  function dialogPruefen() {
    const e = stand.eigen;
    // Jede offene Sitzung mit Helfer braucht das Ja des Mitglieds: das Angebot eines Admins und die eigene Anfrage,
    // der ein Admin zugesagt hat.
    const angebot = e && e.status === "angefragt" && (e.gestartet_von === "admin" || e.admin_id) ? e : null;
    const offen = document.getElementById("hilfe-dialog");
    if (!angebot) {
      Fenster.entfernen(offen);
      dialogFuer = null;
      return;
    }
    if (dialogFuer === angebot.id && offen) return;
    Fenster.entfernen(offen);
    dialogFuer = angebot.id;
    meldungenEntfernen("sitzung"); // "Hilfesitzung beendet" gehoert zur alten Sitzung, nicht zum neuen Angebot
    // Ein Fehler beim Annehmen steht im Dialog selbst, nahe am Knopf.
    const fehler = el("p", "hilfe-dialog-fehler", "");
    fehler.setAttribute("role", "alert");
    const ja = knopf(App.t("hilfe.annehmen"), () => aktion("hilfe_zusagen", angebot.id, ja, fehler), true);
    const nein = knopf(App.t("hilfe.nein_danke"), () => aktion("hilfe_beenden", angebot.id, nein, fehler));
    const name = angebot.partner || "-";
    const titel = el("h2", "", App.t("hilfe.angebot_titel", { name }));
    titel.id = "hilfe-dialog-titel";
    const karte = mit("div", "hilfe-dialog-karte", titel,
      el("p", "", App.t("hilfe.zustimmung", { name })),
      fehler, mit("div", "knoepfe", ja, nein));
    // Esc lehnt ab.
    const dialog = Fenster.anlegen("hilfe-dialog flaeche", { rang: 1, titel: titel.id, beiEsc: () => nein.click() });
    dialog.id = "hilfe-dialog";
    Fenster.inhalt(dialog, karte);
    Fenster.oeffnen(dialog);
    // Fokus auf die Karte, nicht auf "Ja, gern": ein Enter, das der App galt, nimmt nichts an.
    karte.tabIndex = -1;
    karte.focus({ preventScroll: true });
  }

  /* ---------- Meldungen ---------- */

  /** Entfernt alle Meldungen der Gruppen (z. B. "sitzung", "ticket:3"). */
  function meldungenEntfernen(...gruppen) {
    document.querySelectorAll("#hilfe-meldungen > .hilfe-meldung").forEach((m) => {
      if (gruppen.includes(m.dataset.gruppe)) m.remove();
    });
    obenAnpassen();
  }

  /**
   * Kurze Meldung oben unter der Leiste. Optionen: `knoepfe`, `bleibt` (bis zum Schliessen), `klasse`, `gruppe`
   * (eine neue Meldung ersetzt aeltere derselben Gruppe).
   */
  function meldung(text, { knoepfe = [], bleibt = false, klasse = "", gruppe = "" } = {}) {
    const stapel = obenBereich("hilfe-meldungen", "hilfe-meldungen");
    stapel.setAttribute("aria-live", "polite");
    if (gruppe) meldungenEntfernen(gruppe);
    const box = mit("div", `hilfe-meldung ${klasse}`.trim(), el("p", "", text));
    box.dataset.gruppe = gruppe;
    const zu = knopf(App.t("hilfe.schliessen"), () => {
      box.remove();
      if (gruppe === "hinweis") hinweisEntfernen();
      obenAnpassen();
    });
    box.append(mit("div", "knoepfe", ...knoepfe, zu));
    stapel.append(box);
    // Mehr als zwei Meldungen schieben die Seite zu weit nach unten; die aelteste weicht.
    while (stapel.children.length > 2) stapel.firstElementChild.remove();
    obenAnpassen();
    if (!bleibt) setTimeout(() => { box.remove(); obenAnpassen(); }, sekunden("meldung_s", 8));
  }

  function meldungen(liste) {
    const seite = App.aktiveSeite();
    if ((liste || []).some((m) => m.art.startsWith("ticket_")) && seite && [fragenSeite(), "ticket"].includes(seite.id)) {
      auffrischen(); // offene Ticketseite zeigt die neue Nachricht gleich
    }
    for (const m of liste || []) {
      const ansehen = () => [knopf(App.t("hilfe.ansehen"), () => App.oeffnen("ticket", { id: m.id }), true)];
      if (m.art === "hinweis" && m.was === "hervorheben") {
        const nummer = Number(String(m.ziel || "").split(":")[1]);
        if (Number.isInteger(nummer)) hinweisZeigen(nummer);
      } else if (m.art === "hinweis" && m.was === "nachricht") {
        meldung(App.t("hilfe.nachricht_von", { name: partner(), text: m.text || "" }), { bleibt: true, klasse: "nachricht", gruppe: "sitzung" });
      } else if (m.art === "ticket_antwort") {
        meldung(App.t("hilfe.ticket_antwort"), { knoepfe: ansehen(), gruppe: `ticket:${m.id}` });
      } else if (m.art === "ticket_live_abgelaufen") {
        meldung(App.t("hilfe.niemand_da"), { gruppe: `ticket:${m.id}` });
      } else if (m.art === "ticket_neu" || m.art === "ticket_nachricht") {
        meldung(App.t(`hilfe.team_${m.art}`, { name: m.name || "-" }), { knoepfe: ansehen(), gruppe: `ticket:${m.id}` });
      } else if (m.art === "hilfe_beendet") {
        // Alte Nachrichten und Hinweise der Sitzung passen nicht mehr zu "beendet".
        hinweisEntfernen();
        meldungenEntfernen("sitzung");
        meldung(App.t(m.grund === "abgelehnt" ? "hilfe.sitzung_abgelehnt" : "hilfe.sitzung_beendet"), { gruppe: "sitzung" });
      }
    }
  }

  /** Nach jedem Zeichnen einer Seite: erledigte Meldungen weg, Leiste und Kopfknopf nachziehen. */
  function beiAnsicht({ seite, parameter }) {
    if (seite.id === "ticket" && parameter) meldungenEntfernen(`ticket:${parameter.id}`);
    hinweisErneuern(seite);
    kopfKnopf();
    leisteZeichnen();
  }

  /* ---------- Steuerung ---------- */

  /** Neuer Stand aus dem Puls (`p.hilfe`, `p.zugang`); null heisst: kein Server oder keine Live-Verbindung. */
  function puls(neu, zugang) {
    if (!document.querySelector(".huelle")) return;
    rolle = zugang && zugang.mitglied ? zugang.mitglied.rolle : null;
    ticketTeam = Boolean(zugang && zugang.mitglied && zugang.mitglied.ticket_team);
    leadFragen = Boolean(zugang && zugang.mitglied && zugang.mitglied.lead_fragen);
    ichId = zugang && zugang.mitglied ? zugang.mitglied.id : null;
    const vorher = stand.eigen;
    if (neu) stand = neu;
    kopfKnopf();
    leisteZeichnen();
    dialogPruefen();
    knoepfeAuffrischen();
    meldungen(neu && neu.meldungen);
    const jetztAktiv = stand.eigen && stand.eigen.status === "aktiv";
    if (jetztAktiv && !(vorher && vorher.status === "aktiv")) {
      meldungenEntfernen("sitzung"); // ein altes "beendet" passt nicht zur neuen Sitzung
      auffrischen(); // gerade angenommen: die offene Seite samt Inhalt noch einmal melden
    }
  }

  /** Nach dem Registrieren aller Seiten aufrufen (vor App.starten). */
  function starten(anzeige) {
    grenzen = anzeige || {};
    seitenBeobachten();
    if (!gestartet) App.beiAnsicht(beiAnsicht);
    gestartet = true;
    kopfKnopf();
  }

  /**
   * Knopf zu Mitglied `m` ("Hilfe starten", "Live-Hilfe starten", "Ansicht oeffnen" oder gesperrt). Null fuer
   * wartende oder gesperrte Mitglieder, die eigene Karte und vor dem ersten Puls.
   */
  function hilfeKnopf(m) {
    if (rolle !== "admin" || m.id === ichId || m.status === "wartet" || m.status === "gesperrt") return null;
    const s = stand.team.find((x) => x.mitglied_id === m.id); // offene Sitzung mit diesem Mitglied
    // Bis der Server das Angebot meldet (naechster Puls), merkt sich die App es selbst; sonst zeigte ein
    // Neuzeichnen kurz wieder "Hilfe starten".
    const gerade = Date.now() - (angeboten.get(m.id) || 0) < sekunden("angebot_merken_s", 10);
    let k;
    if (s && s.status === "aktiv") k = knopf(App.t("hilfe.ansicht_oeffnen"), () => spiegel(s), true);
    else if (s && s.gestartet_von === "mitglied" && !s.admin_id) {
      k = knopf(App.t("hilfe.beitreten"), () => aktion("hilfe_zusagen", s.id, k), true);
    } else {
      k = knopf(App.t(s || gerade ? "hilfe.angebot_gesendet" : "hilfe.starten"), async () => {
        // Schon beim Klick merken: neue Karten oder der Puls koennen waehrend der Anfrage neu zeichnen.
        angeboten.set(m.id, Date.now());
        if (!(await aktion("hilfe_anbieten", m.id, k))) {
          angeboten.delete(m.id);
          return;
        }
        k.textContent = App.t("hilfe.angebot_gesendet");
        k.disabled = true;
      });
      k.disabled = Boolean(s || gerade);
    }
    // Auf der Karte oeffnet ein Klick sonst das Detail; der Knopf soll nur seine eigene Aktion ausloesen.
    k.addEventListener("click", (e) => e.stopPropagation());
    k.setAttribute("aria-label", `${k.textContent}: ${m.name}`);
    return k;
  }

  /** Platz fuer den Hilfe-Knopf im Leitstand (Karte und Detail); der Puls haelt ihn aktuell. */
  function knopfFuer(m) {
    const platz = el("span", "hilfe-platz");
    plaetze.set(platz, m);
    platz.replaceChildren(...[hilfeKnopf(m)].filter(Boolean));
    return platz;
  }

  /**
   * Knoepfe folgen dem Puls. Der Leitstand zeichnet nur bei neuen Karten neu; ohne das zeigte eine Karte nach
   * Sitzungsende noch "Live-Hilfe starten". Ersetzt wird nur ein Knopf mit anderem Text, nie die Karte.
   */
  function knoepfeAuffrischen() {
    for (const platz of document.querySelectorAll(".hilfe-platz")) {
      const m = plaetze.get(platz);
      const alt = platz.firstElementChild;
      const neu = m && hilfeKnopf(m);
      if (!m || (alt ? alt.textContent : "") === (neu ? neu.textContent : "")) continue;
      const fokus = alt && document.activeElement === alt;
      platz.replaceChildren(...[neu].filter(Boolean));
      if (fokus && neu) neu.focus();
    }
  }

  return {
    starten, puls, inhalt, zustandGeaendert, nummerieren, ziel, zielVon, knopfFuer, leuchten, meldung,
    rolle: () => rolle, ticketTeam: () => ticketTeam, team: () => stand.team, grenzen: () => grenzen,
    leadFragen: () => leadFragen, ich: () => ichId,
    statusPill, ticketListe, fragenSeite,
  };
})();

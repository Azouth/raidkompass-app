/* Boss-Guides: Liste aller Raid-Bosse nach Wing, je Boss ein Guide mit Modus, Rollenwahl, Schritten und
   Arena-Skizze. Guide-Dateien sind fremde Eingabe: alles per DOM mit textContent, jeder Wert wird vor Gebrauch
   geprueft. Die Seite sucht und erbt nichts selbst, `guide(slug).ansicht` liefert alles aufgeloest. */

(() => {
  const { el, mit, knopf } = Dom;
  // Texte ohne Laengengrenze (Grafik.text); die Engine kuerzt ihre auf Beschriftungslaenge.
  const { istObjekt, text } = Grafik;
  const { eigen, liste } = ArenaGrund.pruefen;
  const t = (schluessel, werte) => App.t(`guides.${schluessel}`, werte);
  const MODI = ["normal", "cm", "lcm"];
  // Gezeigte Staende eines Guides. "entwurf" bleibt in den Daten, sagt dem Spieler aber nichts.
  const STAND = { geprueft: "gruen", gruppe: "gruen" };
  const OHNE_MARKE = "entwurf";
  // Arten der Mechanik-Karte (Schema mechanik.art) mit dem Legenden-Zeichen als Bild, wenn die Karte kein `symbol` hat.
  const KARTEN_ARTEN = { ausweichen: "gefahr", sicher: "sicher", teilen: "boden:teilen", raus: "pfeil", aufgabe: "marker", cc: "ziel", wissen: null };
  // Schwierigkeit der Guide-Kacheln: Stufen 1 bis SCHWER_MAX; die Legende zeigt SCHWER_BEISPIEL Punkte.
  const SCHWER_MAX = 5;
  const SCHWER_BEISPIEL = 3;

  const cache = { liste: null, guides: new Map() };
  let suche = "";
  // Die gerade gezeichnete Detailansicht (fuer Tastatur und Fenstergroesse); null in der Uebersicht.
  let aktiv = null;
  // Zustand der zuletzt gezeichneten Seite (auch Uebersicht und "in Arbeit"), fuer `spiegel()`.
  let gezeigt = null;

  /* ---------------------------------------------------------------- Daten */

  async function listeHolen() {
    if (!cache.liste) {
      const antwort = await App.api("guide_liste");
      if (antwort.fehler) return antwort;
      cache.liste = antwort;
    }
    return cache.liste;
  }

  async function guideHolen(slug) {
    if (!cache.guides.has(slug)) {
      const antwort = await App.api("guide", slug);
      if (antwort.fehler && antwort.fehler !== "in_arbeit") return antwort;
      cache.guides.set(slug, antwort);
    }
    return cache.guides.get(slug);
  }

  /* ---------------------------------------------------------------- kleine Bausteine */

  /** Karte mit Titel und kurzer Unterzeile rechts; `id` ist das Sprungziel eines Abschnitts. */
  function karte(id, titel, unter, ...inhalt) {
    const kopf = mit("div", "karte-titel", el("span", "", titel), unter ? el("span", "gd-unter", unter) : null);
    const k = mit("section", "karte anim", kopf, ...inhalt);
    if (id) k.dataset.abschnitt = id;
    return k;
  }

  // Auf- und zugeklappte Karten dieser Sitzung (id -> offen), ueber alle Bosse gleich.
  const geklappt = new Map();

  /**
   * Karte zum Auf- und Zuklappen. Anfangs gilt `offen`, danach die Wahl des Spielers. Eine Notiz des Leads oder der
   * Gruppe darin haelt sie beim ersten Mal offen, sonst saehe sie niemand.
   */
  function klappKarte(id, titel, unter, offen, ...inhalt) {
    const kopf = mit("summary", "karte-titel", el("span", "gd-klapp-titel", titel), unter ? el("span", "gd-unter", unter) : null);
    const k = mit("details", "karte anim gd-klapp", kopf, ...inhalt);
    k.dataset.abschnitt = id;
    k.open = geklappt.get(id) ?? (offen || Boolean(k.querySelector(".gd-bei-uns, .gd-unser, .gd-spalte-uns, .ms-notiz")));
    kopf.dataset.fokus = `klappe:${id}`;
    kopf.addEventListener("click", () => geklappt.set(id, !k.open));
    // Die Breite einer Tabelle ist erst im offenen Zustand messbar.
    k.addEventListener("toggle", () => { if (k.open) Darstellung.querHinweise(k); });
    return k;
  }

  /** Klappt die Karte um `ziel` auf (Sprung zu einer Stelle darin) und gibt `ziel` zurueck. */
  function aufklappen(ziel) {
    const k = ziel?.closest("details.gd-klapp");
    if (k) k.open = true;
    return ziel;
  }

  /** "2026-04-12" als Datum; anderes bleibt leer. */
  function datum(wert) {
    return /^\d{4}-\d{2}-\d{2}$/.test(text(wert)) ? Darstellung.tag(wert) : "";
  }

  /** Sekunden als "m:ss" (Kampfzeit, Spieluhr, Zeitmarke). */
  function mss(s) {
    return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  }

  function standPill(stand, kurz = false) {
    const farbe = STAND[stand];
    return Dom.pill(t(`stand${kurz ? "_kurz" : ""}.${farbe ? stand : "arbeit"}`), farbe || "grau");
  }

  function modusName(modus) {
    return App.t(`begriffe.${modus}.name`);
  }

  /* ---------------------------------------------------------------- Liste */

  /** Name und Slug eines Listeneintrags in Kleinschrift: darin sucht das Suchfeld. */
  const suchText = (b) => `${text(eigen(b, "name"))} ${text(eigen(b, "slug"))}`.toLowerCase();

  /**
   * Schwierigkeit 1 bis 5 als Punktreihe (Schaetzung aus `konfig/guide_schwierigkeit.json`); der Vorlesetext nennt
   * die Zahl, die Punkte zeigen sie. Ohne gueltigen Wert nichts.
   */
  function schwierigkeitZeichnen(punkte) {
    if (!Number.isInteger(punkte) || punkte < 1 || punkte > SCHWER_MAX) return null;
    const reihe = mit("span", "gd-schwer", ...Array.from({ length: SCHWER_MAX }, (_, i) => el("span", i < punkte ? "an" : "")));
    reihe.setAttribute("role", "img");
    reihe.setAttribute("aria-label", t("schwierigkeit.wert", { n: punkte, max: SCHWER_MAX }));
    return reihe;
  }

  /** Eine Gruppe der Uebersicht (Uebung oder Wing): Kopf, darunter je Eintrag eine Kachel mit Schwierigkeit. */
  function gruppeZeichnen(kopfText, eintraege) {
    const gruppe = mit("div", "gd-wing", mit("div", "gd-wing-kopf", el("span", "", kopfText)));
    for (const b of eintraege) {
      const bSlug = text(b.slug);
      const stand = eigen(b, "stand");
      // "in Arbeit" leise als Text, damit die fertigen Guides auffallen; Uebungen haben keinen Stand.
      const marke = STAND[stand] ? standPill(stand, true) : stand === OHNE_MARKE || stand === undefined ? null : el("span", "gd-arbeit", t("stand_kurz.arbeit"));
      const name = el("span", "gd-boss-name", text(eigen(b, "name")) || bSlug);
      const fuss = mit("span", "gd-boss-fuss", schwierigkeitZeichnen(eigen(b, "schwierigkeit")), marke);
      const zeile = knopf([name, fuss], () => App.oeffnen("guides", { slug: bSlug }), { klasse: "gd-boss" });
      zeile.dataset.slug = bSlug;
      zeile.dataset.suche = suchText(b);
      gruppe.append(zeile);
    }
    return gruppe;
  }

  /**
   * Uebersicht aller Guides ohne offenen Guide: Titel, Suche und Kacheln je Wing samt Schwierigkeit. Uebungen stehen
   * immer oben. Bei offenem Guide entfaellt die Liste, damit die Karte Platz hat; "Alle Bosse" fuehrt hierher
   * zurueck.
   */
  function listeZeichnen(daten) {
    const uebungen = liste(eigen(daten, "uebungen")).filter((b) => text(eigen(b, "slug")));
    const eingabe = el("input", "gd-suche");
    eingabe.type = "search";
    eingabe.placeholder = t("suche");
    eingabe.setAttribute("aria-label", t("suche"));
    eingabe.value = suche;
    const oben = el("div", "gd-wings gd-uebungen");
    const wings = el("div", "gd-wings");
    const encounter = el("div", "gd-wings gd-encounter");
    const leer = el("p", "gd-leer", t("suche_leer"));
    const filtern = () => {
      const s = suche.trim().toLowerCase();
      let treffer = 0;
      for (const gruppe of [...oben.children, ...wings.children, ...encounter.children]) {
        let passend = 0;
        for (const b of gruppe.querySelectorAll("[data-slug]")) {
          const passt = !s || b.dataset.suche.includes(s);
          b.hidden = !passt;
          passend += passt;
        }
        gruppe.hidden = !passend;
        treffer += passend;
      }
      // Findet die Suche in einem Block nichts, geht auch seine Ueberschrift weg.
      for (const block of [wings, encounter]) block.previousSibling.hidden = ![...block.children].some((g) => !g.hidden);
      leer.hidden = treffer > 0;
    };
    // Uebungen (Test-Golem) stehen immer ganz oben: dort fangen neue Spieler an.
    if (uebungen.length) oben.append(gruppeZeichnen(t("uebung_gruppe"), uebungen));
    for (const w of liste(eigen(daten, "wings"))) {
      const nr = text(eigen(w, "wing"));
      const bosse = liste(eigen(w, "bosse")).filter((b) => text(eigen(b, "slug")));
      wings.append(gruppeZeichnen(t("wing", { nr, name: t(`wing_namen.${nr}`) }), bosse));
    }
    for (const e of liste(eigen(daten, "encounter"))) {
      const bosse = liste(eigen(e, "bosse")).filter((b) => text(eigen(b, "slug")));
      encounter.append(gruppeZeichnen(t(`encounter_gruppen.${text(eigen(e, "gruppe"))}`), bosse));
    }
    eingabe.addEventListener("input", () => { suche = eingabe.value; filtern(); });
    const kopf = mit("div", "gd-kopf", mit("div", "", el("h1", "", t("titel")), el("p", "gd-einleitung", t("willkommen"))));
    const legende = mit("p", "gd-schwer-legende", schwierigkeitZeichnen(SCHWER_BEISPIEL), el("span", "", t("schwierigkeit.legende")));
    const huelle = mit("section", "gd-liste anim", kopf, mit("div", "gd-liste-leiste", eingabe, legende), oben,
      mit("div", "gd-gruppe", el("span", "", t("raid_wings"))), wings,
      mit("div", "gd-gruppe", el("span", "", t("raid_encounters"))), encounter, leer);
    filtern();
    huelle.setAttribute("aria-label", t("liste_titel"));
    // "geschaetzt" mit "?": woher die Punkte kommen, steht nur in der Erklaerung (Stilregel 5).
    Dom.begriffe(legende, new Map([[t("schwierigkeit.wort"), { erklaerung: t("schwierigkeit.erklaerung") }]]), { ganzeWoerter: true });
    return huelle;
  }

  function inArbeitZeichnen(boss, eingebettet = false) {
    return mit("section", "gd-detail",
      mit("div", "gd-kopf anim", mit("div", "", eingebettet ? null : zurueckZurListe(), el("h1", "", text(eigen(boss, "name")) || "–"))),
      karte(null, t("in_arbeit_titel"), "", el("p", "gd-text", t("in_arbeit"))));
  }

  /** Zurueck zur Uebersicht aller Guides (neben einem offenen Guide steht keine Liste). */
  function zurueckZurListe() {
    return knopf(t("alle_bosse"), () => App.oeffnen("guides", {}), { klasse: "knopf gd-zur-liste" });
  }

  /* ---------------------------------------------------------------- Detail: Zustand */

  /**
   * Gueltigen Zustand aus (fremden) Angaben: unbekannter Modus -> normal, Rolle -> dps, Schritt -> erster. Eine
   * Rotationsgruppe statt einer Rolle bleibt (Sprungziel, wenn das Log den Platz nicht verraet: `guides.rolle_fuer`).
   */
  function zustandPruefen(a, zustand) {
    const modus = MODI.includes(zustand.modus) && Array.isArray(eigen(eigen(a, "modi"), zustand.modus)) ? zustand.modus : "normal";
    const rollen = liste(eigen(a, "rollen")).map((r) => r.id);
    const gruppen = liste(eigen(a, "rollen")).map((r) => r.rotation?.gruppe).filter(Boolean);
    const bekannt = rollen.includes(zustand.rolle) || gruppen.includes(zustand.rolle);
    const rolle = bekannt ? zustand.rolle : rollen.includes("dps") ? "dps" : rollen[0] || "dps";
    const schritte = schritteIm(a, modus);
    const schritt = schritte.some((s) => text(s.id) === zustand.schritt) ? zustand.schritt : text(eigen(schritte[0], "id")) || null;
    Object.assign(zustand, { modus, rolle, schritt });
    GuideSzenen.zustandPruefen(a, zustand);
  }

  /** Schritte eines Modus aus der Ansicht (Schritte mit `nur_in` stehen nur in ihren Modi). */
  function schritteIm(a, modus) {
    return liste(eigen(eigen(a, "modi"), modus));
  }

  /** Fachwoerter der Ansicht ([{wort, erklaerung}], Guide vor allgemeinen) als Map fuer `Dom.begriffe`. */
  function begriffKarte(begriffe) {
    return new Map(liste(begriffe).map((b) => [b.wort, { erklaerung: b.erklaerung }]));
  }

  /* ---------------------------------------------------------------- Hinweis im Kopf */

  /**
   * Ruhiger Hinweis "(i) Work in progress ..." im Kopf jedes Guides; er ersetzt die einzelnen offenen Punkte. Bewusst
   * nicht gelb: Warnfarbe wirkte wie ein Fehler der Seite.
   */
  function wipHinweis() {
    const zeichen = el("span", "gd-wip-i", "i");
    zeichen.setAttribute("aria-hidden", "true");
    // Der Text in eigenem span: sonst wird jedes Stueck um ein Begriff-"?" ein eigenes Flex-Element.
    return mit("p", "gd-wip", zeichen, el("span", "gd-wip-text", t("wip")));
  }

  /* ---------------------------------------------------------------- Gruppentaktik ("Bei uns") */

  /** Inhalt der Gruppentaktik: im Editor der Entwurf (Vorschau), sonst die veroeffentlichte Fassung. */
  function eigenInhalt(ansicht) {
    return ansicht.editor ? ansicht.editor.entwurf : eigen(eigen(ansicht.daten, "eigen"), "inhalt");
  }

  /** {satz, notiz} der Gruppentaktik fuer Schritt und Rolle, sonst null. */
  function beiUns(ansicht, schritt, rolle) {
    const e = eigen(eigen(eigen(eigenInhalt(ansicht), "schritte"), schritt), rolle);
    return istObjekt(e) ? { satz: text(eigen(e, "satz")), notiz: text(eigen(e, "notiz")) } : null;
  }

  /** Eintraege zu Schritten oder Rollen, die der Standard-Guide nicht (mehr) hat: {schritt, rolle, satz, notiz}. */
  function verwaiste(ansicht) {
    const schritte = new Set(liste(eigen(ansicht.g, "schritte")).map((s) => text(eigen(s, "id"))));
    const rollen = new Set(liste(eigen(ansicht.g, "rollen")).map((r) => text(eigen(r, "id"))));
    const alle = eigen(eigenInhalt(ansicht), "schritte");
    const aus = [];
    for (const [schritt, je] of Object.entries(istObjekt(alle) ? alle : {})) {
      for (const [rolle, e] of Object.entries(istObjekt(je) ? je : {})) {
        if (!schritte.has(schritt) || !rollen.has(rolle)) aus.push({ schritt, rolle, satz: text(eigen(e, "satz")), notiz: text(eigen(e, "notiz")) });
      }
    }
    return aus;
  }

  /** "Stand 13.12.2026, Version 3" der veroeffentlichten Taktik; im Editor der Hinweis auf die Vorschau. */
  function eigenStand(ansicht) {
    if (ansicht.editor) return t("eigen.vorschau");
    const e = eigen(ansicht.daten, "eigen");
    const version = eigen(e, "version");
    const tag = datum(text(eigen(e, "zeit")).slice(0, 10));
    return Number.isInteger(version) && tag ? t("eigen.stand", { datum: tag, version: App.zahl(version) }) : t("eigen.bei_uns");
  }

  function beiUnsKasten(notiz) {
    return mit("div", "gd-bei-uns", el("span", "label", t("eigen.bei_uns")), el("p", "", notiz));
  }

  /* ---------------------------------------------------------------- Detail: Kopf und Arena */

  function kopfZeichnen(ansicht) {
    const { daten, g, zustand } = ansicht;
    const modusDaten = eigen(eigen(g, "modi"), zustand.modus);
    const fakten = [];
    const enrage = eigen(modusDaten, "enrage_s");
    if (enrage === null) fakten.push(t("kein_zeitlimit"));
    else if (Number.isInteger(enrage) && enrage > 0) {
      const minuten = enrage % 60 === 0 ? App.zahl(enrage / 60) : mss(enrage);
      fakten.push(t("enrage", { minuten }));
    }
    // Boss-Leben zeigt die Seite bewusst nicht (fuer Spieler unwichtig).
    const nr = eigen(g, "nr");
    const wing = text(eigen(eigen(daten, "boss"), "wing"));
    const gruppe = text(eigen(eigen(daten, "boss"), "gruppe"));
    // "Weitere" ist nur die Ueberschrift in der Uebersicht, keine Erweiterung.
    const ort = gruppe === "weitere" ? t("encounter_einzeln") : gruppe ? t("encounter_ort", { gruppe: t(`encounter_gruppen.${gruppe}`) }) : Number.isInteger(nr) ? t("wing_boss", { wing, nr: App.zahl(nr) }) : t("wing_kurz", { wing });
    const modi = MODI.filter((m) => istObjekt(eigen(eigen(g, "modi"), m)));
    const wahl = mit("div", "gd-modi", ...modi.map((m) => {
      const k = knopf(modusName(m), () => ansicht.setzen({ modus: m }), { klasse: `chip${m === zustand.modus ? " an" : ""}`, daten: { fokus: `modus:${m}` } });
      k.setAttribute("aria-pressed", String(m === zustand.modus));
      return k;
    }));
    // Encounter-Guides beschreiben jeden Modus, den es gibt: Fehlt der CM dort, hat der Kampf keinen.
    if (modi.length === 1) wahl.append(el("span", "gd-unter", t(gruppe ? "kein_cm" : "ohne_cm")));
    // Nur Admins sehen den Knopf; ob sie schreiben duerfen, prueft der Server trotzdem bei jeder Anfrage.
    if (eigen(daten, "editor") === true && !ansicht.eingebettet) {
      const bearbeiten = knopf(ansicht.editor ? t("eigen.bearbeiten_zu") : t("eigen.bearbeiten"), () => ansicht.editorUmschalten(), { klasse: `knopf${ansicht.editor ? " akzent" : ""}`, daten: { fokus: "bearbeiten" } });
      bearbeiten.setAttribute("aria-pressed", String(Boolean(ansicht.editor)));
      wahl.append(bearbeiten);
    }
    const einleitung = text(eigen(g, "einleitung"));
    const name = text(eigen(eigen(daten, "boss"), "name")) || "–";
    return mit("div", "gd-kopf anim",
      mit("div", "gd-kopf-links", bossbildZeichnen(daten, name),
        mit("div", "gd-kopf-text", ansicht.eingebettet ? null : zurueckZurListe(), el("div", "label gd-ort", ort), el("h1", "", name),
          einleitung ? el("p", "gd-einleitung", einleitung) : null,
          mit("div", "gd-fakten", STAND[eigen(g, "sicherheit")] ? standPill(eigen(g, "sicherheit")) : null, ...fakten.map((f) => el("span", "gd-fakt", f))),
          wipHinweis(), LeadPlan.notiz(ansicht, { art: "boss", id: "boss" }),
          ansicht.eingebettet ? null : AbendWahl.kopf(ansicht))),
      wahl);
  }

  /**
   * Auswahl ganz oben: der ganze Guide (Mechanik-Ansicht) oder nur die eigene Rolle (Rollen-Ansicht). Die Wahl gilt auch
   * fuer den naechsten Boss (`wahlMerken`).
   */
  function ansichtWahl(ansicht) {
    if (ansicht.eingebettet || !GuideSzenen.listeVon(ansicht.a)) return null;
    const teil = (art, name) => {
      const an = ansicht.zustand.ansicht === art;
      const k = knopf([el("b", "", t(`wahl.${name}`)), el("span", "", t(`wahl.${name}_unter`))], () => {
        ansicht.setzen({ ansicht: art });
        wahlMerken("guide_ansicht", art);
      }, { klasse: `gd-wahl-knopf${an ? " an" : ""}`, daten: { fokus: `${art}-ansicht` } });
      k.setAttribute("aria-pressed", String(an));
      return k;
    };
    const gruppe = mit("div", "gd-wahl", teil("szenen", "ganz"), teil("rollen", "rolle"));
    gruppe.setAttribute("role", "group");
    gruppe.setAttribute("aria-label", t("wahl.titel"));
    return gruppe;
  }

  /** Gemerkte Wahl (`guide_ansicht`, `guide_rolle`) hier und in den Einstellungen festhalten. */
  function wahlMerken(schluessel, wert) {
    if (cache.liste) cache.liste.wahl = { ...eigen(cache.liste, "wahl"), [schluessel]: wert };
    App.api("einstellung_setzen", schluessel, wert);
  }

  /** Chibi-Zeichnung des Bosses neben dem Titel; ohne mitgeliefertes Bild nichts. */
  function bossbildZeichnen(daten, name) {
    const adresse = ArenaTeile.bildAdresse(eigen(eigen(daten, "bossbild"), "gross"));
    if (!adresse) return null;
    const bild = el("img", "gd-bossbild");
    bild.src = adresse;
    bild.alt = t("bossbild_alt", { name });
    bild.width = 512;
    bild.height = 512;
    bild.decoding = "async";
    return bild;
  }

  /** Gruppen-Schluessel, wenn statt einer Rolle eine Rotationsgruppe ohne Platz gewaehlt ist (Sprungziel), sonst null. */
  function gruppeOhnePlatz(ansicht) {
    const { zustand } = ansicht;
    if (ansicht.alles || rolleVon(ansicht, zustand.rolle)) return null;
    return ansicht.a.rollen.some((r) => r.rotation?.gruppe === zustand.rolle) ? zustand.rolle : null;
  }

  /** Rolle der Ansicht zu einer id (oder undefined): {id, name, kurz, unter, rotation}. */
  function rolleVon(ansicht, id) {
    return ansicht.a.rollen.find((r) => r.id === id);
  }

  /**
   * Ordnungszahl als Wort bis 20 ("zweiten", "second"), darueber mit Ziffer ("21.", "21st"). Formen und Endungen
   * stehen in den Texten.
   */
  function ordnungszahl(nummer, artikel) {
    // Ein Text mit Leerzeichen, weil App.t nur Zeichenketten liefert.
    const stamm = t("ordnungszahl").split(" ")[nummer - 1];
    if (stamm) return t(`ordnungszahl_form.${artikel}`, { stamm });
    const art = new Intl.PluralRules(App.sprache(), { type: "ordinal" }).select(nummer);
    return t(`ordnungszahl_ziffer.${art}`, { n: App.zahl(nummer) });
  }

  /**
   * "Du nimmst den zweiten, fünften, achten Green und so weiter." fuer einen Rotationsplatz (Artikel aus
   * `rotation.artikel`), mit `einmal` nur "Du nimmst den zweiten Pilz.". Einsaetze einer Vertretung zaehlen nicht mit.
   */
  function rotationSatz(rotation) {
    const { wort, artikel } = rotation;
    const nummern = rotation.einsaetze.slice(0, rotation.einmal ? 1 : 3).map((e) => ordnungszahl(e.nummer, artikel));
    if (rotation.einmal) return el("p", "gd-rotation-satz", t(`rotation_einmal.${artikel}`, { nummer: nummern[0], wort }));
    return el("p", "gd-rotation-satz", t(`rotation_satz.${artikel}`, { liste: nummern.join(", "), wort }));
  }

  /**
   * Zeile oben im Schrittkasten fuer einen Rotationsplatz: "Du bist Green 2 (Platz 2 von 3): erster Einsatz 2:30,
   * danach 4:00 ...". Die Restzeit der Spieluhr steht hinter dem "?" von Kampfzeit. Ohne Platz null.
   */
  function rotationZeile(ansicht, rolle, rotation) {
    if (!rotation) return null;
    const name = text(eigen(rolle, "name")) || rotation.name;
    const kopf = el("b", "ohne-begriff", t("rotation_du", { name, platz: App.zahl(rotation.platz), von: App.zahl(rotation.von) }));
    const kopfZeile = mit("p", "gd-dran-kopf", kopf);
    const zeile = mit("div", "gd-dran", kopfZeile);
    const eigene = rotation.einsaetze.filter((e) => e.zeit);
    const zeitText = (z, s = z.s) => mss(s);
    if (eigene.length) {
      // Der erste eigene Einsatz steht vorn und hervorgehoben, auch wenn ein frueherer an eine Vertretung geht.
      const [erster, ...danach] = eigene.map(({ zeit }) => `${zeitText(zeit)}${zeit.wo ? ` ${zeit.wo}` : ""}`);
      const weiter = rotation.einmal ? "" : t("rotation_weiter");
      const folgt = danach.length ? t("rotation_danach", { zeiten: danach.join(", "), weiter }) : weiter;
      const limit = eigen(eigen(eigen(ansicht.g, "modi"), ansicht.zustand.modus), "enrage_s");
      const uhr = rotation.spieluhr && Number.isInteger(limit) && eigene.every((e) => e.zeit.s <= limit)
        ? ` ${t("rotation_spieluhr", { zeiten: eigene.map((e) => zeitText(e.zeit, limit - e.zeit.s)).join(", ") })}` : "";
      const erklaerung = `${t(`rotation_kampfzeit.${rotation.artikel}`, { wort: rotation.wort })}${uhr}`;
      kopfZeile.append(t(danach.length || weiter ? "rotation_erster" : "rotation_dran"), el("b", "gd-dran-erst", erster),
        `${folgt}${t("klammer_auf")}`, Dom.begriffMitText(rotation.zeitbasis ? `${t("kampfzeit")} ${rotation.zeitbasis}` : t("kampfzeit"), erklaerung),
        rotation.offen ? t("rotation_offen", { n: App.zahl(rotation.offen) }) : t("rotation_dran_ende"));
    }
    rotation.zeiten.forEach((z, k) => {
      if (!z.vertretung) return;
      const nummer = ordnungszahl(rotation.platz + k * rotation.von, rotation.artikel);
      zeile.append(el("p", "gd-dran-uhr", t(`rotation_vertretung.${rotation.artikel}`, { nummer, wort: rotation.wort, zeit: zeitText(z) })));
    });
    zeile.append(rotationSatz(rotation));
    return zeile;
  }

  /** Eine Reihe: Grundrollen, ihre Unterrollen eingerueckt dahinter, darunter der Tipp fuer Unsichere. */
  function rollenZeichnen(ansicht) {
    const { zustand } = ansicht;
    const offen = gruppeOhnePlatz(ansicht);
    const knoepfe = [];
    for (const r of ansicht.a.rollen) {
      const { id } = r;
      const an = !ansicht.alles && id === zustand.rolle;
      const k = knopf([el("b", "", text(r.name) || id), el("span", "", text(r.kurz))], () => {
        ansicht.setzen({ rolle: id }, { alles: false });
        if (!ansicht.eingebettet) wahlMerken("guide_rolle", id);
      }, { klasse: `gd-rolle${r.unter ? " gd-unterrolle" : ""}${an ? " an" : ""}`, daten: { fokus: `rolle:${id}` } });
      k.setAttribute("aria-pressed", String(an));
      // Plaetze einer Rotation in einen gemeinsamen Rahmen mit dem Namen der Gruppe.
      const rot = r.rotation;
      const letzte = knoepfe[knoepfe.length - 1];
      if (!rot) knoepfe.push(k);
      else if (letzte && letzte.dataset.rotation === rot.gruppe) letzte.append(k);
      else {
        // Gruppe ohne Platz (Sprungziel): der Rahmen ist gewaehlt, kein Platz darin.
        const rahmen = mit("div", `gd-rotation${offen === rot.gruppe ? " gewaehlt" : ""}`, el("span", "gd-rotation-name", t("rotation_gruppe", { gruppe: rot.name })), k);
        rahmen.dataset.rotation = rot.gruppe;
        rahmen.setAttribute("role", "group");
        rahmen.setAttribute("aria-label", rot.name);
        knoepfe.push(rahmen);
      }
    }
    // "Nimm DPS" allein passt nicht zu festen Plaetzen (Dhuum-Greens): die verteilt der Raid-Lead vorher.
    const namen = [...new Set(ansicht.a.rollen.map((r) => r.rotation?.name).filter(Boolean))];
    const tipp = namen.length ? `${t("rolle_tipp")} ${t("rolle_tipp_rotation", { namen: namen.join(", ") })}` : t("rolle_tipp");
    const gruppe = mit("div", "gd-rollenwahl", mit("div", "gd-rollen", ...knoepfe), el("p", "gd-rollen-tipp", tipp));
    gruppe.setAttribute("role", "group");
    gruppe.setAttribute("aria-label", t("rolle_waehlen"));
    return gruppe;
  }

  /**
   * Szene der Rolle im Schritt samt Satz, fertig aus der Ansicht; ein Rueckfall auf die DPS-Skizze wird genannt.
   * Rotationsplaetze haben eine Szene unter der eigenen id.
   */
  function szeneVon(ansicht) {
    const { zustand } = ansicht;
    const schritt = ansicht.schritte.find((s) => text(s.id) === zustand.schritt);
    if (ansicht.alles) {
      const szene = schritt.alles;
      return { szene, satz: szene.satz || t("alles_satz") };
    }
    const szene = schritt.szenen[zustand.rolle];
    return { szene, satz: szene.satz, rueckfall: szene.rueckfall };
  }

  /** Skizze mit genau einer Legende (die der Engine, Satz je Modus) und dem Hinweis auf Beispielaufstellungen. */
  function skizzeZeichnen(ansicht, huelle) {
    const { daten, g, regeln, zustand } = ansicht;
    const { szene } = szeneVon(ansicht);
    huelle.replaceChildren();
    try {
      const r = ArenaTeile.zeichnen(ansicht.a.arena, szene, {
        px: ansicht.px, farben: eigen(regeln, "farben"), bossname: text(eigen(eigen(daten, "boss"), "name")), bossbild: eigen(daten, "bossbild"),
        titel: t("skizze_titel", { name: text(eigen(eigen(daten, "boss"), "name")) }),
        legende: text(eigen(eigen(eigen(g, "modi"), zustand.modus), "legende")),
        textlaengen: eigen(regeln, "textlaengen"), legende_max: eigen(regeln, "legende_max"), erklaerungen: ansicht.a.erklaerungen,
        skizze: eigen(regeln, "skizze"), zusatz: LeadPlan.zusatz(ansicht),
      });
      huelle.dataset.probleme = String(r.probleme.length);
      huelle.append(r.svg);
      // Legende in eigenem Platz: im schmalen Fenster steht sie unter Schrittliste und "Weiter".
      ansicht.legendePlatz.replaceChildren(...(szene.beispiel ? [el("p", "gd-beispiel", t("beispiel_hinweis"))] : []), r.legende);
    } catch {
      huelle.dataset.probleme = "1";
      huelle.append(el("p", "gd-text", t("skizze_fehler")));
      ansicht.legendePlatz.replaceChildren();
    }
  }

  function arenaKarte(ansicht) {
    const { zustand, schritte } = ansicht;
    const index = schritte.findIndex((s) => text(s.id) === zustand.schritt);
    const { satz } = szeneVon(ansicht);
    const bei = ansicht.alles ? null : beiUns(ansicht, zustand.schritt, zustand.rolle);
    const unserSatz = bei && bei.satz && !ansicht.standardZeigen ? bei.satz : "";
    const bedien = mit("div", "gd-bedien", el("i", "", "1"), t("rolle_waehlen"), el("span", "gd-pfeil", "→"), el("i", "", "2"), t("schritte_klicken"));
    bedien.querySelector(".gd-pfeil").setAttribute("aria-hidden", "true");
    const rolle = rolleVon(ansicht, zustand.rolle);
    const rotation = ansicht.alles || !schritte[index].mit_rotation ? null : rolle?.rotation || null;
    const platzFrage = gruppeOhnePlatz(ansicht) ? el("p", "gd-rotation-satz", t("rotation_platz_waehlen")) : null;
    const satzKasten = mit("div", "gd-satz", rotationZeile(ansicht, rolle, rotation),
      unserSatz ? Dom.pill(t("eigen.bei_uns"), "akzent") : null, unserSatz || satz || t("ohne_satz"), platzFrage, GuideSzenen.rollenLinks(ansicht),
      bei && bei.satz ? knopf(ansicht.standardZeigen ? t("eigen.unser_satz") : t("eigen.standard_zeigen"), () => {
        ansicht.standardZeigen = !ansicht.standardZeigen;
        ansicht.setzen({});
      }, { klasse: "text-link gd-standard", daten: { fokus: "standard" } }) : null,
      bei && bei.notiz ? beiUnsKasten(bei.notiz) : null,
      LeadPlan.notiz(ansicht, { art: "schritt", id: zustand.schritt }), LeadPlan.notiz(ansicht, { art: "rolle", id: zustand.rolle }));
    satzKasten.setAttribute("aria-live", "polite");
    // Nur der Satz bleibt beim Rollen oben stehen; Rollen und Kopf rollen mit.
    const steuer = mit("div", "gd-steuer",
      mit("div", "gd-arena-kopf", mit("span", "gd-arena-titel", t("arena"), Dom.pill(t("fan_grafik"))), bedien),
      ansicht.herkunft ? mit("div", "gd-herkunft", mit("p", "", el("span", "label", t("aus_kampf")), el("b", "", ansicht.herkunft.name),
        ansicht.herkunft.log ? el("span", "gd-logname", t("im_log", { name: ansicht.herkunft.log })) : null),
        el("p", "gd-herkunft-satz", t("aus_kampf_satz"))) : null,
      rollenZeichnen(ansicht));

    const skizze = el("div", "gd-skizze");
    ansicht.skizze = skizze;
    ansicht.legendePlatz = el("div", "gd-legende-platz");
    const schrittListe = mit("div", "gd-schritte", ...schritte.map((s, i) => {
      const an = !ansicht.alles && i === index;
      const k = knopf([el("span", "gd-nr", App.zahl(i + 1)), mit("span", "", el("b", "", text(eigen(s, "titel")) || text(s.id)), el("span", "gd-hp", text(eigen(s, "hp"))))], () => ansicht.setzen({ schritt: text(s.id) }, { alles: false }), { klasse: `gd-schritt${an ? " an" : ""}`, daten: { fokus: `schritt:${text(s.id)}` } });
      k.setAttribute("aria-pressed", String(an));
      return k;
    }));
    const naechster = eigen(ansicht.daten, "naechster");
    const letzter = index === schritte.length - 1;
    const zurueck = knopf(t("zurueck"), () => ansicht.blaettern(-1), { daten: { fokus: "zurueck" } });
    zurueck.disabled = ansicht.alles || index <= 0;
    const weiterText = letzter && istObjekt(naechster) ? t("naechster_boss", { name: text(naechster.name) }) : t("weiter");
    const weiter = knopf(weiterText, () => ansicht.blaettern(1), { klasse: "knopf akzent", daten: { fokus: "weiter" } });
    weiter.disabled = ansicht.alles || (letzter && !istObjekt(naechster));
    const alles = knopf(ansicht.alles ? t("alles_zurueck") : t("alles"), () => ansicht.setzen({}, { alles: !ansicht.alles }), { klasse: `chip${ansicht.alles ? " an" : ""}`, daten: { fokus: "alles" } });
    alles.setAttribute("aria-pressed", String(ansicht.alles));
    const rechts = mit("div", "gd-rechts", schrittListe,
      mit("div", "gd-nav", zurueck, weiter),
      el("p", "gd-tasten", t("tasten")),
      mit("div", "gd-alles-zeile", el("span", "", ansicht.alles ? t("alles_hinweis_an") : t("alles_hinweis")), alles),
      el("p", "gd-fan", t("fan_hinweis")));
    return mit("section", "karte anim gd-arena", steuer, satzKasten, mit("div", "gd-buehne", skizze, rechts, ansicht.legendePlatz));
  }

  /* ---------------------------------------------------------------- Detail: Karten darunter */

  function cmKarte(ansicht) {
    const { g, zustand } = ansicht;
    if (zustand.modus === "normal") return null;
    const modus = eigen(eigen(g, "modi"), zustand.modus);
    const unterschiede = liste(eigen(modus, "unterschiede")).map(text).filter(Boolean);
    const entfaellt = liste(eigen(modus, "entfaellt")).map(text).filter(Boolean);
    if (!unterschiede.length && !entfaellt.length) return null;
    return klappKarte("cm", t("cm_titel", { modus: modusName(zustand.modus) }), "", true,
      unterschiede.length ? mit("ul", "gd-liste-punkte", ...unterschiede.map((u) => el("li", "", u))) : null,
      entfaellt.length ? el("p", "gd-entfaellt", t("entfaellt", { modus: modusName(zustand.modus), was: entfaellt.join(", ") })) : null);
  }

  function ablaufKarte(ansicht) {
    const { g, zustand, schritte } = ansicht;
    const spalten = ansicht.a.rollen;
    const kopf = mit("tr", "", el("th", "", t("spalte_abschnitt")), el("th", "", t("spalte_was")),
      ...spalten.map((r) => mit("th", "", el("span", "gd-rolle-name", text(r.name) || r.id))));
    const zeilen = schritte.map((s) => {
      const z = mit("tr", text(s.id) === zustand.schritt && !ansicht.alles ? "gd-zeile-an" : "",
        mit("td", "gd-abschnitt", text(eigen(s, "titel")), el("span", "gd-hp", text(eigen(s, "hp")))),
        el("td", "", s.was || "–"),
        ...spalten.map((r) => el("td", "", s.szenen[r.id].kurz || "–")));
      z.dataset.schritt = text(s.id);
      return z;
    });
    const sonder = text(eigen(g, "sonderaufgaben"));
    if (sonder) {
      const zelle = el("td", "", sonder);
      zelle.colSpan = spalten.length + 1;
      zeilen.push(mit("tr", "", el("td", "gd-abschnitt", t("sonderaufgaben")), zelle));
    }
    const tabelle = mit("table", "tabelle dicht gd-ablauf", mit("thead", "", kopf), mit("tbody", "", ...zeilen));
    return klappKarte("ablauf", t("ablauf_titel"), t("ablauf_unter"), false, mit("div", "quer", tabelle));
  }

  /** Knoepfe zu den Schritten (im Modus), in denen die Mechanik vorkommt: die Kachel sagt, wann sie kommt. */
  function schritteMit(ansicht, schluessel) {
    const treffer = ansicht.schritte.filter((s) => s.mechaniken.map(text).includes(schluessel));
    if (!treffer.length) return null;
    return mit("div", "gd-kachel-schritte", el("span", "label", t("kommt_in")), ...treffer.map((s) => knopf(text(eigen(s, "titel")) || text(s.id), () => {
      ansicht.setzen({ schritt: text(s.id) }, { alles: false });
      springen(ansicht, "schritte");
    }, { klasse: "text-link", daten: { fokus: `kachel-schritt:${schluessel}:${text(s.id)}` } })));
  }

  /** Pille "nur CM" als Element; Darstellung liefert sie als HTML, wie in der Auswertung (gleiche Pille an beiden Orten). */
  function nurCmPille() {
    const vorlage = document.createElement("template");
    vorlage.innerHTML = Darstellung.nurCmPille();
    return vorlage.content.firstElementChild;
  }

  /** Form und Farbe einer Mechanik wie in der Skizze ("Kreis · Orange (Muster: Streifen)"). */
  function merkmalText(m, farben) {
    const merkmale = [];
    const form = text(eigen(m, "form"));
    if (form) merkmale.push(t(`form.${form}`));
    const farbe = eigen(farben, text(eigen(m, "farbe")));
    if (istObjekt(farbe)) {
      // Farben ohne Muster (Weiss, Schwarz, Grau) stehen nur mit ihrem Wort da.
      const schluessel = `arena.muster.${text(farbe.muster)}`;
      const muster = App.t(schluessel);
      merkmale.push(muster === schluessel ? text(farbe.wort) : t("farbe", { wort: text(farbe.wort), muster }));
    }
    return merkmale.join(" · ");
  }

  /**
   * Mechanik-Karte: Streifen und Etikett je Art (das Wort traegt die Bedeutung, nicht nur die Farbe), Bild, Zeile
   * "was passiert" und fett "was du tust". Alles weitere steht im "?" am Namen.
   */
  function mechanikKachel(ansicht, mechanik) {
    const { schluessel, art } = mechanik;
    const kachel = art ? mechanikKarteMitArt(ansicht, mechanik) : mechanikKachelAlt(ansicht, mechanik);
    if (schluessel && schluessel === ansicht.leuchtet) kachel.classList.add("leuchtet");
    kachel.dataset.kachel = schluessel;
    const notizen = [LeadPlan.notiz(ansicht, { art: "mechanik", id: schluessel }), LeadPlan.notiz(ansicht, { art: "ei_name", id: mechanik.log })];
    kachel.append(...notizen.filter(Boolean));
    // Fuer Vorleser eine Liste gleich gebauter Eintraege; als div statt p/li, damit die Textpruefung die absichtlich
    // gleich gebauten Zeilen verschiedener Karten nicht als doppelte Aussage zaehlt.
    kachel.setAttribute("role", "listitem");
    return kachel;
  }

  /** Karte mit `art`: Kopf (Name, Etikett, "?"), Bild, Zeilen i und >, darunter zugeklappt "Mehr dazu". */
  function mechanikKarteMitArt(ansicht, mechanik) {
    const { schluessel, daten: m, name, log, art, info, tun, nur_cm: nurCm } = mechanik;
    const r = eigen(m, "r");
    const details = [
      log ? t("im_log", { name: log }) : "",
      merkmalText(m, eigen(ansicht.regeln, "farben")),
      ...teilenZeilen(m, false).map((z) => z.textContent),
      ansicht.alles && Number.isFinite(r) ? t("radius", { r: App.zahl(r) }) : "",
    ].filter(Boolean);
    const frage = details.length ? App.erklaeren(el("span", "frage gd-karte-frage", "?"), name, details.join(". ")) : null;
    const kopf = mit("div", "gd-karte-kopf", mit("div", "gd-karte-name", el("b", "", name || "–"), el("span", "gd-art", t(`art.${art}`)), nurCm === true ? nurCmPille() : null, frage));
    const bild = ArenaTeile.kartenBild(text(eigen(m, "symbol")), KARTEN_ARTEN[art], text(eigen(m, "farbe")));
    const mehr = schritteMit(ansicht, schluessel);
    return mit("div", `gd-kachel gd-karte art-${art}`, kopf, bild ? mit("div", "gd-karte-bild", bild) : null,
      mit("div", "gd-info", el("span", "gd-zeichen", "i"), el("span", "grafik-sr", t("art_info")), el("span", "", info)),
      mit("div", "gd-tun", el("span", "gd-zeichen", "›"), el("span", "grafik-sr", t("art_tun")), el("b", "", tun)),
      mehr ? mit("details", "aufklapp gd-karte-mehr", el("summary", "", t("karte_mehr")), mehr) : null);
  }

  /** Kachel ohne `art` (alte Guides): Text, Anzahl, Zuweisung, Folge, Merkmal und Schritte offen. */
  function mechanikKachelAlt(ansicht, mechanik) {
    const { schluessel, daten: m, name, log, text: inhalt, zusatz, nur_cm: nurCm } = mechanik;
    const r = eigen(m, "r");
    const merkmal = merkmalText(m, eigen(ansicht.regeln, "farben"));
    const kopf = mit("div", "gd-karte-kopf", mit("div", "gd-karte-name", el("b", "", name || "–"), nurCm === true ? nurCmPille() : null), log ? el("span", "gd-logname", t("im_log", { name: log })) : null);
    return mit("div", "gd-kachel", kopf, inhalt ? el("p", "", inhalt) : null, zusatz ? el("p", "", zusatz) : null,
      ...teilenZeilen(m, true), merkmal ? el("span", "gd-merkmal", merkmal) : null,
      ansicht.alles && Number.isFinite(r) ? el("span", "gd-merkmal mono", t("radius", { r: App.zahl(r) })) : null,
      schritteMit(ansicht, schluessel));
  }

  function mechanikKarte(ansicht, titel = t("mechaniken_titel")) {
    const kacheln = ansicht.a.mechaniken.map((m) => mechanikKachel(ansicht, m));
    if (!kacheln.length) return null;
    const huelle = mit("div", "gd-kacheln", ...kacheln);
    huelle.setAttribute("role", "list");
    // "Name wie in der Auswertung" gilt nur fuer alte Kacheln; Karten mit Art tragen den Namen im "?".
    const mitLogname = kacheln.some((k) => !k.classList.contains("gd-karte"));
    return klappKarte("mechaniken", `${titel} (${App.zahl(kacheln.length)})`, mitLogname ? t("mechaniken_unter") : "", false, huelle);
  }

  /**
   * Anzahl, Zuweisung und (mit `mitFolge`) Folge einer Teil- oder Fang-Mechanik als Zeilen der Kachel (fehlt etwas,
   * entfaellt die Zeile). Auf einer Karte steht die Folge in `info`.
   */
  function teilenZeilen(m, mitFolge) {
    const anzahl = eigen(m, "anzahl");
    const [min, max] = [eigen(anzahl, "min"), eigen(anzahl, "max")];
    let wie = "";
    if (anzahl === "jeder") wie = t("anzahl.jeder");
    else if (Number.isInteger(min) && max === undefined) wie = t("anzahl.mindestens", { n: App.zahl(min) });
    else if (Number.isInteger(min) && Number.isInteger(max)) wie = min === max ? t("anzahl.genau", { n: App.zahl(min) }) : t("anzahl.bereich", { min: App.zahl(min), max: App.zahl(max) });
    const zuweisung = eigen(m, "zuweisung");
    const wer = ["frei", "gruppe", "rotation", "zufall"].includes(zuweisung) ? t(`zuweisung.${zuweisung}`) : "";
    const folge = mitFolge ? text(eigen(m, "folge")) : "";
    return [wie, wer, folge ? t("folge", { text: folge }) : ""].filter(Boolean).map((z) => el("p", "gd-teilen", z));
  }

  /** Quelle als "Titel, Stand 12.04.2026" (Datum der Quelle, sonst Abrufdatum). */
  function quelleText(g, id) {
    const q = eigen(eigen(g, "quellen"), text(id));
    if (!istObjekt(q)) return "";
    const stand = datum(eigen(q, "datum")) || datum(eigen(q, "abruf"));
    return stand ? t("quelle_mit_stand", { titel: text(q.titel), stand }) : text(q.titel);
  }

  function geplantKarte(ansicht) {
    const { g } = ansicht;
    const gg = eigen(g, "geplant_gespielt");
    const taktik = liste(eigen(eigenInhalt(ansicht), "taktik")).filter(istObjekt);
    if (!istObjekt(gg) && !taktik.length) return null;
    const punkte = liste(eigen(gg, "punkte")).filter(istObjekt).map((p) => mit("li", "gd-punkt",
      el("b", "", text(eigen(p, "thema"))),
      el("p", "", text(eigen(p, "heute"))),
      el("span", "gd-quelle", quelleText(g, eigen(p, "quelle")))));
    const unsere = taktik.length ? mit("div", "gd-spalte-uns", el("h3", "", t("eigen.bei_uns")), mit("ul", "gd-punkte", ...taktik.map((p) =>
      mit("li", "gd-punkt", el("b", "", text(eigen(p, "thema"))), el("p", "gd-mehrzeilig", text(eigen(p, "text")))))),
    el("span", "gd-quelle", eigenStand(ansicht))) : null;
    const spalten = mit("div", "gd-zwei",
      istObjekt(gg) ? mit("div", "", el("h3", "", t("gedacht")), el("p", "", text(eigen(gg, "geplant")) || "–"), el("span", "gd-quelle", quelleText(g, eigen(gg, "quelle")))) : null,
      istObjekt(gg) ? mit("div", "", el("h3", "", t("heute")), punkte.length ? mit("ul", "gd-punkte", ...punkte) : el("p", "", "–")) : null,
      unsere);
    return klappKarte("geplant", t("geplant_titel"), t("geplant_unter"), false, spalten);
  }

  function cheeseKarte(ansicht) {
    const { g, zustand } = ansicht;
    const imModus = (c) => istObjekt(c) && (!c.modus || c.modus === zustand.modus);
    const tricks = liste(eigen(g, "cheese")).filter(imModus);
    const unsere = liste(eigen(eigenInhalt(ansicht), "cheese")).filter(imModus);
    if (!tricks.length && !unsere.length) return null;
    const feld = (schluessel, wert) => (wert ? mit("p", "gd-feld", el("span", "label", t(schluessel)), wert) : null);
    const trick = (c, unser) => mit("div", `gd-trick${unser ? " gd-unser" : ""}`,
      mit("div", "gd-punkt-kopf", el("b", "", text(eigen(c, "titel"))), unser ? Dom.pill(t("eigen.bei_uns"), "akzent") : null, Dom.pill(t("nicht_erster_kill"), "gelb", "!")),
      el("p", "gd-mehrzeilig", text(eigen(c, "text"))),
      feld("wer", text(eigen(c, "wer"))),
      mit("div", "gd-feld", el("span", "label", t("voraussetzungen")), mit("ul", "gd-liste-punkte", ...liste(eigen(c, "voraussetzungen")).map((v) => el("li", "", text(v))))),
      feld("ausloeser", text(eigen(c, "ausloeser"))),
      feld("abbruch", text(eigen(c, "abbruch"))),
      feld("risiko", text(eigen(c, "risiko"))),
      feld("rueckfall_feld", text(eigen(c, "rueckfall"))),
      el("span", "gd-quelle", unser ? eigenStand(ansicht) : quelleText(g, eigen(c, "quelle"))));
    return klappKarte("cheese", t("cheese_titel"), t("cheese_unter"), false, ...unsere.map((c) => trick(c, true)), ...tricks.map((c) => trick(c, false)));
  }

  function videoKarte(ansicht) {
    const videos = liste(eigen(ansicht.g, "videos"));
    const unsere = liste(eigen(eigenInhalt(ansicht), "videos"));
    if (!videos.length && !unsere.length) return null;
    const meldung = el("p", "gd-meldung");
    meldung.setAttribute("aria-live", "polite");
    // Die Nummer zaehlt in der Liste ihrer Quelle; Python holt die Adresse selbst (nie aus der Oberflaeche).
    const zeile = (herkunft) => (v, nr) => {
      if (!istObjekt(v)) return null;
      const s = eigen(v, "zeitmarke_s");
      const zeit = Number.isInteger(s) && s > 0 ? t("ab", { zeit: mss(s) }) : "";
      const art = text(eigen(v, "art"));
      const modus = text(eigen(v, "modus"));
      const angaben = [text(eigen(v, "kanal")), datum(eigen(v, "datum")), ["erklaerung", "pov", "rekord"].includes(art) ? t(`video_art.${art}`) : "",
        MODI.includes(modus) ? modusName(modus) : "", zeit].filter(Boolean).join(" · ");
      const unser = herkunft === "eigen";
      return knopf([mit("span", "", mit("b", "", unser ? Dom.pill(t("eigen.bei_uns"), "akzent") : null, text(eigen(v, "titel")) || "–"), el("span", "gd-quelle", angaben)), el("span", "gd-video-pfeil", "↗")], async () => {
        // Im Editor zeigt die Liste den Entwurf; seine Videos kennt Python erst nach dem Veroeffentlichen.
        if (unser && ansicht.editor) {
          meldung.textContent = t("eigen.video_entwurf");
          return;
        }
        const antwort = await App.api("video_oeffnen", ansicht.zustand.slug, nr, herkunft);
        meldung.textContent = antwort.fehler ? t("video_fehler") : t("video_offen");
      }, { klasse: "gd-video" });
    };
    const zeilen = [...unsere.map(zeile("eigen")), ...videos.map(zeile("standard"))].filter(Boolean);
    return klappKarte("videos", t("videos_titel"), t("videos_unter"), false, mit("div", "gd-videos", ...zeilen), meldung);
  }

  /** Kleine Zeile am Ende: Links zu Wiki, Hardstuck und Snow Crows; Python oeffnet die Adresse aus der Guide-Datei. */
  function mehrZeile(ansicht) {
    const links = liste(eigen(ansicht.a, "mehr_zum_boss")).filter(istObjekt);
    if (!links.length) return null;
    const meldung = el("span", "klein gd-meldung");
    meldung.setAttribute("role", "status");
    const knoepfe = links.map((m) => Dom.link(`${text(m.name)} ↗`, async () => {
      const antwort = await App.api("quelle_oeffnen", ansicht.zustand.slug, text(m.quelle));
      meldung.textContent = antwort.fehler ? t("mehr_fehler") : "";
    }));
    return mit("p", "klein gd-mehr", el("span", "", t("mehr_zum_boss")), ...knoepfe, meldung);
  }

  function verwaistKarte(ansicht) {
    const eintraege = verwaiste(ansicht);
    if (!eintraege.length) return null;
    return karte("verwaist", t("eigen.verwaist_titel"), t("eigen.verwaist_unter"),
      el("p", "gd-text", t("eigen.verwaist_erklaerung")),
      mit("ul", "gd-liste-punkte gd-verwaist", ...eintraege.map((e) => mit("li", "",
        el("b", "", t("eigen.verwaist_eintrag", { schritt: e.schritt, rolle: e.rolle })),
        ...[e.satz, e.notiz].filter(Boolean).map((x) => el("p", "gd-mehrzeilig", x))))));
  }

  /* ---------------------------------------------------------------- Detail: Aufbau */

  /** Bausteine dieser Seite fuer die Szenen-Ansicht (seiten/guide_szenen.js), damit Kopf und Karten gleich bleiben. */
  const BAUSTEINE = {
    klappKarte, aufklappen, beiUns, kopfZeichnen, ansichtWahl, cmKarte, mechanikKarte, geplantKarte, cheeseKarte, videoKarte, mehrZeile, verwaistKarte,
    kartenArt: (art) => KARTEN_ARTEN[art] ?? null,
  };

  /** Zeichnet die ganze Detailansicht in `bereich` neu; Fokus und Rollposition bleiben, wo sie waren. */
  function detailNeu(ansicht, erstesMal) {
    const fokus = document.activeElement && ansicht.bereich.contains(document.activeElement) ? document.activeElement.dataset.fokus : null;
    ansicht.schritte = schritteIm(ansicht.a, ansicht.zustand.modus);
    const szenen = ansicht.zustand.ansicht === "szenen";
    const teile = szenen ? GuideSzenen.teile(ansicht, BAUSTEINE) : [ansicht.eingebettet ? null : LeadPlan.leiste(ansicht), kopfZeichnen(ansicht), ansichtWahl(ansicht), arenaKarte(ansicht), cmKarte(ansicht), ablaufKarte(ansicht), mechanikKarte(ansicht),
      geplantKarte(ansicht), cheeseKarte(ansicht), videoKarte(ansicht), verwaistKarte(ansicht), LeadPlan.ohnePlatz(ansicht), mehrZeile(ansicht)].filter(Boolean);
    if (!szenen && ansicht.player) {
      ansicht.player.anhalten();
      ansicht.player = null;
    }
    ansicht.bereich.classList.toggle("still", !erstesMal);
    ansicht.bereich.replaceChildren(...teile);
    // Zuerst der Schrittkasten und die Info-Zeilen der Szene: wer direkt zu einem Schritt springt, liest dort ein
    // Fachwort zum ersten Mal, auch wenn es weiter oben schon erklaert ist. Danach das erste Vorkommen im Rest der
    // Seite.
    const wortart = { ganzeWoerter: true, endungen: eigen(ansicht.regeln, "endungen") };
    for (const teil of ansicht.bereich.querySelectorAll(".gd-satz, .sz-info")) Dom.begriffe(teil, ansicht.begriffe, wortart);
    Dom.begriffe(ansicht.bereich, ansicht.begriffe, wortart);
    if (szenen) GuideSzenen.szeneZeichnen(ansicht);
    else {
      if (platzMessen(ansicht, false) || !ansicht.px) ansicht.px = skizzeBreite(ansicht);
      skizzeZeichnen(ansicht, ansicht.skizze);
    }
    Darstellung.querHinweise(ansicht.bereich);
    if (ansicht.editor) ansicht.editor.zustandGeaendert();
    ansicht.leuchtet = "";
    if (fokus) {
      const ziel = [...ansicht.bereich.querySelectorAll("[data-fokus]")].find((e) => e.dataset.fokus === fokus);
      if (ziel) ziel.focus({ preventScroll: true });
    }
  }

  /**
   * Grenzen der Kartenbreite aus guide_regeln.json `skizze` als CSS-Variablen der Detailansicht; die Breite selbst
   * legt guide_seite.css fest (Spalte, Platz aus `platzMessen`), `skizzeBreite` liest sie ab.
   */
  function groesseSetzen(ansicht) {
    const groesse = eigen(ansicht.regeln, "skizze");
    for (const [variable, feld] of [["--gd-px-min", "px_min"], ["--gd-px-max", "px_max"]]) {
      ansicht.bereich.style.setProperty(variable, `${eigen(groesse, feld)}px`);
    }
  }

  /** Naechster rollende Vorfahr (Inhaltsbereich der App, sonst das Dokument): seine sichtbare Hoehe begrenzt die Karte. */
  function rollbereich(element) {
    for (let e = element.parentElement; e; e = e.parentElement) {
      if (/auto|scroll/.test(getComputedStyle(e).overflowY)) return e;
    }
    return document.scrollingElement || document.documentElement;
  }

  /**
   * Platz fuer die Karte neben der Schrittspalte: sichtbare Hoehe abzueglich Abstand zur Skizze. Ohne `neu` wird der
   * Platz nur kleiner, damit die Karte beim Durchklicken nicht springt. Gibt zurueck, ob er sich geaendert hat.
   */
  function platzMessen(ansicht, neu) {
    const arena = ansicht.bereich.querySelector(".gd-arena");
    if (!arena || !arena.isConnected || !ansicht.skizze) return false;
    const abstand = ansicht.skizze.getBoundingClientRect().top - arena.getBoundingClientRect().top;
    const rand = eigen(eigen(ansicht.regeln, "skizze"), "rand_unten");
    const gemessen = Math.floor(rollbereich(arena).clientHeight - abstand - rand);
    const platz = neu || !ansicht.platz ? gemessen : Math.min(ansicht.platz, gemessen);
    if (platz === ansicht.platz) return false;
    ansicht.platz = platz;
    ansicht.bereich.style.setProperty("--gd-karte-platz", `${platz}px`);
    return true;
  }

  /** Nach einer Groessenaenderung: Platz frisch messen, die Karte bei neuer Breite neu zeichnen. Uebungen haben keine Skizze. */
  function groesseNeu(ansicht) {
    if (!ansicht || !ansicht.skizze?.isConnected) return;
    if (ansicht.zustand.ansicht === "szenen") {
      const masse = [ansicht.bereich.clientWidth, window.innerWidth, window.innerHeight].join("/");
      if (ansicht.szenenMass === masse) return;
      ansicht.zeichneSkizze();
      return;
    }
    platzMessen(ansicht, true);
    const px = skizzeBreite(ansicht);
    if (px !== ansicht.px) { ansicht.px = px; ansicht.zeichneSkizze(); }
  }

  /**
   * Die Breite der Ansicht aendert sich auch ohne neues Fenstermass (Menue einklappen, Editor, eingebettet erst
   * spaeter im Dokument); dann brechen die Rollen anders um. Endet, wenn die Ansicht nicht mehr im Dokument steht.
   */
  function breiteBeobachten(ansicht) {
    // Die Breite der letzten Zeichnung: die erste Meldung nach `observe` kommt immer und wuerde sonst die eben
    // geoeffnete Szene neu zeichnen. Steht die Ansicht noch nicht im Dokument, ist sie 0.
    let breite = ansicht.bereich.clientWidth;
    let takt = null;
    const beobachter = new ResizeObserver(() => {
      if (!ansicht.bereich.isConnected) { beobachter.disconnect(); return; }
      if (ansicht.bereich.clientWidth === breite) return;
      breite = ansicht.bereich.clientWidth;
      clearTimeout(takt);
      takt = setTimeout(() => groesseNeu(ansicht), 150);
    });
    beobachter.observe(ansicht.bereich);
  }

  /** Breite der Skizze auf dem Bildschirm, begrenzt auf `skizze.px_min`/`px_max` aus guide_regeln.json. */
  function skizzeBreite(ansicht) {
    const groesse = eigen(ansicht.regeln, "skizze");
    const [min, max] = [eigen(groesse, "px_min"), eigen(groesse, "px_max")];
    const breite = ansicht.skizze.clientWidth || max;
    return Math.round(Math.min(max, Math.max(min, breite)));
  }

  /** Sprung an den Abschnitt des Ziels: Schritt (Arena), Mechanik-Kachel oder Kopf. */
  function springen(ansicht, abschnitt) {
    // In der Szenen-Ansicht zeigt ein aufgeloestes Ziel die Szene; sonst leuchtet die Karte in "Alle Mechaniken".
    const szene = ansicht.zustand.ansicht === "szenen" && (abschnitt === "schritte" || ansicht.szenenZiel) ? ansicht.bereich.querySelector(".sz-karte") : null;
    if (szene) {
      szene.scrollIntoView({ block: "start" });
      return;
    }
    const ziel = abschnitt === "mechaniken" && ansicht.mechanik
      ? [...ansicht.bereich.querySelectorAll("[data-kachel]")].find((k) => k.dataset.kachel === ansicht.mechanik)
      : abschnitt === "schritte" ? ansicht.bereich.querySelector(".gd-arena") : null;
    if (ziel) aufklappen(ziel).scrollIntoView({ block: abschnitt === "mechaniken" ? "center" : "start" });
  }

  /**
   * Detailansicht eines Guides in `wurzel`. `optionen.eingebettet` (Mitschau-Karte in einer anderen Seite) laesst
   * Editor, Abend-Wahl und Leiste des Leads weg; Aenderungen gehen dann an `optionen.beiAenderung(ansicht)`.
   */
  function detailAnlegen(wurzel, daten, zustand, parameter, optionen = {}) {
    const g = eigen(daten, "guide");
    const a = eigen(daten, "ansicht");
    const regeln = eigen(daten, "regeln");
    // `ansicht: "rollen"` im Ziel oeffnet die Rollen-Ansicht direkt (Tests, Links); `laden` reicht es nicht weiter,
    // in die Hilfesitzung gehen weiter nur vier Felder.
    if (text(eigen(parameter, "ansicht")) === "rollen") zustand.ansicht = "rollen";
    const rolleGegeben = typeof zustand.rolle === "string" && zustand.rolle !== "";
    zustandPruefen(a, zustand);
    const mechanik = text(eigen(parameter, "mechanik"));
    // Sprungziel in der Szenen-Ansicht ueber `rueck` (nur wenn das Ziel Rolle oder Mechanik nennt); die Rolle kommt
    // aus dem Ziel, nicht aus dem schon geprueften Zustand (der setzt ohne Rolle "dps").
    const zielRolle = text(eigen(parameter, "rolle"));
    const ziel = mechanik || zielRolle ? GuideSzenen.zielVon(a, { mechanik, rolle: zielRolle, schritt: text(eigen(parameter, "schritt")) || null }) : null;
    if (ziel && zustand.ansicht === "szenen") {
      Object.assign(zustand, ziel.schritt ? { schritt: ziel.schritt } : {}, { eintrag: ziel.eintrag, variante: ziel.variante, szenenschritt: ziel.szenenschritt });
      zustandPruefen(a, zustand);
    }
    // Ohne Rolle im Ziel gilt die Rolle aus `alt` des Eintrags: sie geht an Spiegel und Gruppentaktik.
    if (!rolleGegeben && zustand.ansicht === "szenen") GuideSzenen.rolleAusAlt(a, zustand);
    const ansicht = {
      daten, g, a, regeln, zustand, alles: Boolean(optionen.alles), px: 0, mechanik, editor: null, standardZeigen: false,
      // Hat die Mechanik einen Eintrag, zeigt die Szene sie; sonst leuchtet ihre Karte in "Alle Mechaniken".
      leuchtet: ziel && zustand.ansicht === "szenen" ? "" : mechanik,
      eingebettet: Boolean(optionen.eingebettet), szenenZiel: Boolean(ziel) && zustand.ansicht === "szenen",
      bereich: el("section", "gd-detail"),
      begriffe: begriffKarte(a.begriffe),
      herkunft: null,
      player: null,
      // Stift und Player melden den Ort neu (Werkzeug gewaehlt, angehalten, Variante); eingebettet meldet niemand.
      ortMelden: () => {
        if (!ansicht.eingebettet) ortMelden(ansicht);
      },
      zeichneSkizze: () => (ansicht.zustand.ansicht === "szenen" ? GuideSzenen.szeneZeichnen(ansicht) : skizzeZeichnen(ansicht, ansicht.skizze)),
      /**
       * Zustand aendern und neu zeichnen; `wahl.alles` schaltet die Gesamtansicht. Eingebettet meldet
       * `optionen.beiAenderung` jede Aenderung, sonst geht sie an Hilfe und Mitschauen.
       */
      setzen(neu, wahl = {}) {
        Object.assign(zustand, GuideSzenen.vorbereiten(a, zustand, neu));
        if ("alles" in wahl) ansicht.alles = wahl.alles;
        zustandPruefen(a, zustand);
        detailNeu(ansicht, false);
        if (ansicht.eingebettet) {
          if (optionen.beiAenderung) optionen.beiAenderung(ansicht);
          return;
        }
        Hilfe.zustandGeaendert("guides", spiegelZustand(zustand));
        ortMelden(ansicht);
      },
      blaettern(richtung) {
        if (zustand.ansicht === "szenen") {
          if (ansicht.player) ansicht.player.springen(richtung * (letzteTaste && letzteTaste.shiftKey ? 5000 : 1000));
          return;
        }
        if (ansicht.alles) return;
        const i = ansicht.schritte.findIndex((s) => text(s.id) === zustand.schritt) + richtung;
        if (i >= 0 && i < ansicht.schritte.length) ansicht.setzen({ schritt: text(ansicht.schritte[i].id) });
        else if (i >= ansicht.schritte.length && istObjekt(daten.naechster) && !ansicht.eingebettet) App.oeffnen("guides", { slug: text(daten.naechster.slug) });
      },
      /** Seitenleiste des Editors auf oder zu (nur Admins sehen den Knopf). */
      editorUmschalten() {
        const huelle = wurzel.closest(".gd-huelle");
        if (ansicht.editor) {
          ansicht.editor.element.remove();
          ansicht.editor = null;
        } else {
          ansicht.editor = GuideEditor.anlegen(ansicht, { zeichnen: () => detailNeu(ansicht, false), verwaiste: () => verwaiste(ansicht), eigenNeu: () => eigenNeu(ansicht) });
          wurzel.append(ansicht.editor.element);
        }
        if (huelle) huelle.classList.toggle("gd-mit-editor", Boolean(ansicht.editor));
        detailNeu(ansicht, false);
        if (ansicht.editor) ansicht.editor.fokus();
      },
    };
    if (mechanik) {
      const m = a.mechaniken.find((x) => text(eigen(x.daten, "ei_name")) === mechanik);
      const k = eigen(eigen(daten, "katalog"), mechanik);
      ansicht.herkunft = m || { name: (istObjekt(k) && text(k.name)) || mechanik, log: "" };
    }
    wurzel.append(ansicht.bereich);
    groesseSetzen(ansicht);
    detailNeu(ansicht, true);
    breiteBeobachten(ansicht);
    return ansicht;
  }

  /* ---------- Uebung ohne Bosskampf ---------- */

  /**
   * Wegmarken mit Chat-Code und Kopier-Knopf; der Code steht auch sichtbar da (zum Abtippen). Unter dem Namen einer
   * Rueckfall-Wegmarke steht, wofuer sie da ist, und ihr `hinweis` (wie es von dort weitergeht).
   */
  function wegmarkenZeichnen(u) {
    const zeilen = liste(eigen(u, "wegmarken")).filter(istObjekt).map((w, i) => {
      const code = text(eigen(w, "code"));
      const status = el("span", "gd-kopiert");
      status.setAttribute("aria-live", "polite");
      // Die erste Wegmarke ist der empfohlene Weg, darum hervorgehoben; eine Meldung gilt nur fuer den letzten Code.
      const k = knopf(t("uebung.kopieren"), async () => {
        for (const alt of status.closest(".gd-wegmarken")?.querySelectorAll(".gd-kopiert") || []) alt.textContent = "";
        status.textContent = (await Dom.kopieren(code)) ? t("uebung.kopiert") : t("uebung.kopier_fehler");
      }, { klasse: i === 0 ? "knopf akzent" : "knopf", daten: { fokus: `kopieren:${i}` } });
      k.setAttribute("aria-label", t("uebung.kopieren_name", { name: text(eigen(w, "name")) }));
      const hinweis = text(eigen(w, "hinweis"));
      return mit("div", "gd-wegmarke", mit("span", "gd-wegmarke-name ohne-begriff", el("b", "", text(eigen(w, "name"))),
        i > 0 ? el("span", "gd-unter", t("uebung.rueckfall")) : null, hinweis ? el("span", "gd-unter gd-wegmarke-hinweis", hinweis) : null),
      el("code", "gd-code", code), k, status);
    });
    return zeilen.length ? mit("div", "gd-wegmarken", ...zeilen) : null;
  }

  /** Kopf, Weg (Wegmarken und ein belegter Satz zum Ziel), Schritte und typische Fehler einer Uebung. */
  function uebungAnlegen(wurzel, daten, zustand) {
    const u = eigen(daten, "uebung");
    const regeln = eigen(daten, "regeln");
    const ansicht = { u, regeln, zustand, begriffe: begriffKarte(eigen(daten, "begriffe")), bereich: el("section", "gd-detail gd-uebung"), blaettern() {} };
    const einleitung = text(eigen(u, "einleitung"));
    const kopf = mit("div", "gd-kopf anim", mit("div", "gd-kopf-text", zurueckZurListe(), el("div", "label gd-ort", t("uebung_gruppe")),
      el("h1", "", text(eigen(u, "titel")) || "–"), einleitung ? el("p", "gd-einleitung", einleitung) : null));
    const wegSatz = text(eigen(eigen(u, "weg"), "satz"));
    const wegmarken = wegmarkenZeichnen(u);
    const weg = wegmarken || wegSatz ? karte("weg", t("uebung.weg_titel"), "", wegmarken, wegSatz ? el("p", "gd-text gd-weg-satz", wegSatz) : null) : null;
    const schritte = liste(eigen(u, "schritte")).filter(istObjekt);
    // Boons und Zustaende am Golem als Liste mit Symbol unter ihrem Schritt (Plan Addons 9).
    const symbole = eigen(daten, "symbole");
    const ablauf = karte("schritte", t("uebung.schritte_titel"), "", mit("ol", "gd-uebung-schritte", ...schritte.map((s) =>
      mit("li", "", el("b", "", text(eigen(s, "titel"))), el("p", "gd-text", text(eigen(s, "text"))),
        liste(eigen(s, "liste")).length ? BoonListe.zeichnen(liste(eigen(s, "liste")), symbole) : null))));
    const fehler = liste(eigen(u, "fehler")).filter(istObjekt);
    const tipps = fehler.length ? karte("fehler", t("uebung.fehler_titel"), "", mit("ul", "gd-uebung-fehler", ...fehler.map((f) =>
      mit("li", "", el("b", "", text(eigen(f, "titel"))), el("p", "gd-text", text(eigen(f, "text"))))))) : null;
    ansicht.bereich.append(...[kopf, weg, ablauf, tipps].filter(Boolean));
    wurzel.append(ansicht.bereich);
    // Fehlende Symbole der Boon-Listen kommen im Hintergrund und werden an ihrem Platz eingesetzt.
    SymbolNachladen.starten(ablauf);
    Dom.begriffe(ansicht.bereich, ansicht.begriffe, { ganzeWoerter: true, endungen: eigen(regeln, "endungen") });
    return ansicht;
  }

  /** Liest Guide und Gruppentaktik neu (nach dem Abgleich oder Veroeffentlichen) und zeichnet die Ansicht neu. */
  async function eigenNeu(ansicht) {
    const slug = ansicht.zustand.slug;
    cache.guides.delete(slug);
    const neu = await guideHolen(slug);
    if (aktiv !== ansicht || !istObjekt(neu) || neu.fehler) return;
    ansicht.daten.eigen = eigen(neu, "eigen");
    ansicht.daten.editor = eigen(neu, "editor");
    detailNeu(ansicht, false);
  }

  /** Einmal je geoeffnetem Guide: Gruppentaktik mit dem Server abgleichen (Python begrenzt die Haeufigkeit). */
  async function abgleichen(ansicht) {
    const antwort = await App.api("guide_eigen_abgleichen");
    if (istObjekt(antwort) && antwort.geaendert === true && aktiv === ansicht) await eigenNeu(ansicht);
  }

  /* ---------------------------------------------------------------- Seite */

  /** Was eine Hilfesitzung vom Guide sieht: nur {slug, modus, rolle, schritt} (Python schneidet noch einmal zu). */
  function spiegelZustand(zustand) {
    const { slug = null, modus = null, rolle = null, schritt = null } = istObjekt(zustand) ? zustand : {};
    return { slug, modus, rolle, schritt };
  }

  /**
   * Was der Lead der Gruppe zeigt (Mitschauen.ort): Boss, Modus und Schritt; in der Gesamtansicht kein Schritt. In
   * der Szenen-Ansicht dazu Mechanik und Variante, bei angehaltener Szene auch ihr Schritt.
   */
  function ortMelden(ansicht) {
    const { slug, modus, schritt, eintrag, variante, szenenschritt } = ansicht.zustand;
    if (!ansicht.daten || !ansicht.g) {
      Mitschauen.ort({ offen: false });
      return;
    }
    const ort = { offen: true, slug, modus, schritt: ansicht.alles ? null : schritt };
    if (ansicht.zustand.ansicht === "szenen" && eintrag) {
      const steht = ansicht.player && ansicht.player.element.dataset.laeuft !== "1";
      Object.assign(ort, { eintrag, variante: variante ?? null, szenenschritt: steht ? szenenschritt ?? null : null });
    }
    Mitschauen.ort(ort);
  }

  // Guide in der Mitschau-Karte (einbetten); wie `aktiv` fuer die Fenstergroesse.
  let eingebettet = null;

  let groesseTakt = null;
  window.addEventListener("resize", () => {
    clearTimeout(groesseTakt);
    groesseTakt = setTimeout(() => [aktiv, eingebettet].forEach(groesseNeu), 150);
  });

  /**
   * Guide fuer die Mitschau-Karte (teile/mitschauen.js): zeichnet Boss, Modus, Schritt und Rolle aus `zustand` in
   * `wurzel` und gibt die Ansicht zurueck, ohne gueltigen Guide null. Abend-Wahl und Editor fehlen.
   */
  async function einbetten(wurzel, zustand, optionen = {}) {
    const daten = await guideHolen(zustand.slug);
    const raster = el("div", "gd-raster");
    wurzel.replaceChildren(mit("div", "gd-huelle", raster));
    if (!istObjekt(daten) || daten.fehler || istObjekt(eigen(daten, "uebung"))) {
      if (istObjekt(daten)) raster.append(inArbeitZeichnen(eigen(daten, "boss"), true));
      eingebettet = null;
      return null;
    }
    const ansicht = detailAnlegen(raster, daten, { ...zustand }, null, { ...optionen, eingebettet: true });
    eingebettet = ansicht;
    LeadPlan.laden(ansicht);
    return ansicht;
  }
  window.GuideAnsicht = { einbetten };

  // Verlaesst der Lead die Guide-Seite, sieht die Gruppe den letzten Stand; der Puls prueft es noch einmal.
  App.beiAnsicht(({ seite }) => {
    if (seite.id !== "guides") Mitschauen.ort({ offen: false });
  });

  // Die Huelle reicht nur die Taste weiter, nicht das Ereignis; dieser Lauscher merkt sich Umschalt und Ziel. Er
  // laeuft vorher (capture) und verhindert in der Szenen-Ansicht das Rollen bei Leertaste und Bild auf/ab.
  let letzteTaste = null;
  const SZENEN_TASTEN = [" ", "PageUp", "PageDown", "ArrowLeft", "ArrowRight"];
  document.addEventListener("keydown", (e) => {
    letzteTaste = e;
    const feld = ["INPUT", "SELECT", "TEXTAREA"].includes(e.target.tagName);
    const knopfFokus = e.key === " " && e.target.tagName === "BUTTON";
    if (aktiv && aktiv.player && !feld && !knopfFokus && SZENEN_TASTEN.includes(e.key) && !e.ctrlKey && !e.altKey && !e.metaKey) e.preventDefault();
  }, true);

  /** Taste der Szenen-Ansicht an den Player; nicht in Eingabefeldern, die Leertaste nicht auf einem Knopf (der klickt selbst). */
  function szenenTaste(aktion) {
    const p = aktiv && aktiv.zustand && aktiv.zustand.ansicht === "szenen" ? aktiv.player : null;
    if (!p || (letzteTaste && letzteTaste.key === " " && letzteTaste.target.tagName === "BUTTON")) return;
    aktion(p);
  }

  App.seite({
    id: "guides",
    titelSchluessel: "guides.titel",
    icon: "guides",
    // Pfeiltasten blaettern die Schritte, in der Szenen-Ansicht springen sie in der Zeit (die Huelle reicht Tasten nicht
    // weiter, solange ein Eingabefeld den Fokus hat).
    tasten: {
      arrowright: () => aktiv && aktiv.blaettern(1),
      arrowleft: () => aktiv && aktiv.blaettern(-1),
      " ": () => szenenTaste((p) => (p.laeuft ? p.anhalten() : p.abspielen())),
      pageup: () => szenenTaste((p) => p.schrittWeiter(-1)),
      pagedown: () => szenenTaste((p) => p.schrittWeiter(1)),
    },
    async laden(seite, parameter) {
      const p = istObjekt(parameter) ? parameter : {};
      const wert = (feld) => (typeof p[feld] === "string" && p[feld] ? p[feld] : null);
      return { slug: wert("slug"), modus: wert("modus"), rolle: wert("rolle"), schritt: wert("schritt") };
    },
    // Zustand nach Schritt- oder Rollenwechsel (ohne neues laden); ohne offenen Guide der zuletzt geladene.
    spiegel() {
      return spiegelZustand(aktiv ? aktiv.zustand : gezeigt);
    },
    async zeichnen(wurzel, seite, daten, parameter) {
      aktiv = null;
      const zustand = istObjekt(daten) ? daten : {};
      gezeigt = zustand;
      const slug = typeof zustand.slug === "string" ? zustand.slug : null;
      const [listeDaten, guideDaten] = await Promise.all([listeHolen(), slug ? guideHolen(slug) : null]);
      const uebersicht = !slug || (guideDaten && guideDaten.fehler === "unbekannt");
      const raster = el("div", "gd-raster");
      wurzel.replaceChildren(mit("div", "gd-huelle", raster));
      if (listeDaten.fehler) {
        raster.append(mit("section", "karte fehler", Darstellung.fehlerText(listeDaten.fehler)));
        return;
      }
      const gueltig = istObjekt(guideDaten) && !guideDaten.fehler;
      // Ein unbekannter Slug zeigt die Uebersicht wie ohne Slug.
      if (uebersicht) {
        raster.append(listeZeichnen(listeDaten));
        Mitschauen.ort({ offen: false });
        return;
      }
      if (!gueltig || istObjekt(eigen(guideDaten, "uebung"))) Mitschauen.ort({ offen: false });
      if (gueltig && istObjekt(eigen(guideDaten, "uebung"))) {
        aktiv = uebungAnlegen(raster, guideDaten, zustand);
      } else if (!gueltig) {
        raster.append(inArbeitZeichnen(eigen(guideDaten, "boss")));
      } else {
        // Ohne Sprungziel gilt die gemerkte Ansicht und Rolle; ein Ziel (aus einem Kampf, der Suche) geht vor.
        const wahl = eigen(listeDaten, "wahl");
        if (!["ansicht", "rolle", "schritt", "mechanik", "abschnitt"].some((feld) => eigen(parameter, feld)) && text(eigen(wahl, "guide_ansicht")) === "rollen") {
          Object.assign(zustand, { ansicht: "rollen", rolle: text(eigen(wahl, "guide_rolle")) || zustand.rolle });
        }
        aktiv = detailAnlegen(raster, guideDaten, zustand, parameter);
        // Die Huelle rollt nach dem Zeichnen nach oben; der Sprung kommt danach.
        const ansicht = aktiv;
        const abschnitt = text(eigen(parameter, "abschnitt"));
        if (abschnitt) requestAnimationFrame(() => springen(ansicht, abschnitt));
        abgleichen(ansicht);
        LeadPlan.laden(ansicht);
        AbendWahl.laden(ansicht);
        ortMelden(ansicht);
      }
    },
  });
})();

/* Lead-Plan im Boss-Guide: Marker und Notizen an Boss, Schritt, Rolle und Mechanik. Der Lead schreibt direkt, das
   ist ein Entwurf auf seinem PC; zur Gruppe geht nur "An Gruppe senden" oder, bei "Gruppe schaut mit", Zeichnungen
   und Marker ohne Texte. Mitglieder sehen den Plan und koennen ihn melden, ausblenden oder uebernehmen. Plantexte
   nur per textContent. */

const LeadPlan = (() => {
  const { el, mit, pill, knopf } = Dom;
  const { istObjekt, eigen, liste } = ArenaGrund.pruefen;
  const t = (schluessel, werte) => App.t(`lead_plan.${schluessel}`, werte);

  let aktiv = null; // {ansicht, slug, modus, daten (Antwort der Bruecke), plan (Arbeitskopie), gespeichert (JSON)}
  let ladend = null; // laufendes laden(), damit ein Moduswechsel nur einmal nachlaedt
  let ausblenden = false; // Mitglied: "Ohne Lead-Plan", gilt bis zum Neustart der App
  let zeichen = null; // Zeichen der Stempel-Leiste; null: ein Klick auf die Karte erklaert wie sonst
  let gewaehlt = null; // id des Markers mit offenem Feld
  let hinweis = "";
  let timer = null;
  let abfrage = null;
  let pulsStand = null; // {abend, version} aus dem letzten Puls als Text, damit nur eine Aenderung nachfragt
  let leisteEl = null; // Leiste des Leads, ein Element ueber alle Neuzeichnungen
  const offen = new Set(); // Anker mit neu geoeffnetem Notizfeld ("art:id")
  // Stift des Leads in der Szene: Werkzeug (linie, pfeil, kreis oder null), Farbe, Verlauf fuer Rueckgaengig (je
  // geladenem Plan neu), gewaehlte Zeichnung, offene Frage "Zeichnungen loeschen" und die gebundene Szene {svg,
  // proj}.
  const stift = { werkzeug: null, farbe: "gelb", verlauf: null, auswahl: null, leeren: false, svg: null, proj: null };
  let sofort = null; // geplanter Sofort-Auftrag {timer, slug, modus, abend, generation, wiederholt}
  // Zaehlt jedes Laden hoch: Ein Sofort-Auftrag gilt nur fuer die Ansicht, in der er entstand, auch wenn ein
  // langsamer Wechsel oder eine schnelle Rueckkehr wieder dieselben Werte zeigt.
  let generation = 0;
  // Warum Sofort ruht ("pause", "bestaetigung_fehlt", "konflikt", "fehler"), bis zum naechsten Laden oder Senden.
  let sofortStopp = null;
  // Antwort des letzten Uebernehmens fuer die Zeile mit "Rueckgaengig", nur dort, wo es geschah: {antwort, wo}.
  let uebernahme = null;

  const imSpiegel = () => App.aktiveSeite()?.id === "hilfe_spiegel";
  const ankerSchluessel = (a) => `${a.art}:${a.id}`;
  const regel = (name) => eigen(eigen(aktiv?.daten, "regeln"), name);
  const eigenerPlan = (a) => a.daten.bearbeiten === true;
  const ausgeblendet = (a) => !eigenerPlan(a) && ausblenden;
  const darfMelden = (a) => istObjekt(a.daten.melden);
  const inSzenen = (ansicht) => ansicht.zustand.ansicht === "szenen";
  const szeneVon = (ansicht) => ({ eintrag: ansicht.zustand.eintrag, variante: ansicht.zustand.variante ?? null });
  const lage = (a) => (istObjekt(a.daten.senden) ? a.daten.senden : {});
  const textVon = (x) => (typeof x === "string" ? x : "");

  /** Stand eines Eintrags laut Python ("neu", "geaendert", "gesendet", "entfernt"); unbekannt heisst Entwurf. */
  function standVon(a, art, id) {
    const s = eigen(lage(a).stand, `${art}:${id}`);
    return ["neu", "geaendert", "gesendet", "entfernt"].includes(s) ? s : "neu";
  }

  /** Plan dieser Ansicht, wenn einer zu zeigen ist; ein Moduswechsel laedt den Plan des neuen Modus nach. */
  function fuer(ansicht) {
    if (!aktiv || aktiv.ansicht !== ansicht || imSpiegel()) return null;
    const { slug, modus } = ansicht.zustand;
    if (aktiv.slug !== slug || aktiv.modus !== modus) {
      if (!ladend) laden(ansicht);
      return null;
    }
    return aktiv.daten.quelle ? aktiv : null;
  }

  async function laden(ansicht) {
    if (imSpiegel()) return;
    const lauf = (async () => {
      sofortVerwerfen();
      sofortStopp = null;
      const { slug, modus } = ansicht.zustand;
      // Ging das Speichern nicht, bleibt die Arbeitskopie samt Fehlermeldung stehen, statt ersetzt zu werden:
      // Derselbe Boss zeigt sie in der neuen Ansicht weiter, ein anderer Boss laedt erst, wenn sie gespeichert ist.
      if (!(await sichern())) {
        if (aktiv && aktiv.slug === slug && aktiv.modus === modus && aktiv.ansicht !== ansicht) {
          aktiv.ansicht = ansicht;
          abfrageStarten(ansicht);
          ansicht.setzen({});
        }
        return;
      }
      const antwort = await App.api("plan_fuer_guide", slug, modus);
      if (!istObjekt(antwort) || antwort.fehler) return;
      if (!aktiv || aktiv.ansicht !== ansicht) {
        uebernahme = null;
        gewaehlt = null;
        zeichen = null;
        offen.clear();
        hinweis = "";
      }
      uebernehmen(ansicht, antwort);
      if (antwort.meldung === "datei_kaputt") hinweis = t("datei_kaputt");
      abfrageStarten(ansicht);
      if (antwort.quelle && ansicht.bereich.isConnected) ansicht.setzen({});
    })();
    ladend = lauf;
    try {
      await lauf;
    } finally {
      if (ladend === lauf) ladend = null;
    }
  }

  function uebernehmen(ansicht, daten) {
    const plan = istObjekt(daten.plan) ? daten.plan : { format: 1, marker: [], notizen: [] };
    const { slug, modus } = ansicht.zustand;
    aktiv = { ansicht, slug, modus, daten, plan: structuredClone(plan), gespeichert: JSON.stringify(plan) };
    if (!Array.isArray(aktiv.plan.zeichnungen)) aktiv.plan.zeichnungen = [];
    stift.verlauf = Stift.verlauf(Number(eigen(regel("stift"), "rueckgaengig_max")) || 0);
    stift.auswahl = null;
  }

  /** Fragt regelmaessig nach (nur die Bruecke, kein Netz): neue Version, neuer Abend, Ende. */
  function abfrageStarten(ansicht) {
    clearInterval(abfrage);
    const sekunden = Number(regel("abfrage_s"));
    if (!(sekunden > 0)) return;
    abfrage = setInterval(() => {
      if (!aktiv || aktiv.ansicht !== ansicht || !ansicht.bereich.isConnected) {
        clearInterval(abfrage);
        return;
      }
      nachfragen(ansicht);
    }, sekunden * 1000);
  }

  /** Haken fuer den Puls (coach.js): eine neue Planversion oder Wahl fragt sofort nach, statt auf die Abfrage zu warten. */
  function puls(stand) {
    if (!istObjekt(stand) || imSpiegel()) return;
    const neu = JSON.stringify([stand.abend, stand.version]);
    if (neu === pulsStand) return;
    pulsStand = neu;
    if (aktiv && aktiv.ansicht.bereich.isConnected) nachfragen(aktiv.ansicht);
  }

  async function nachfragen(ansicht) {
    if (ladend || !aktiv || aktiv.slug !== ansicht.zustand.slug || aktiv.modus !== ansicht.zustand.modus) return;
    const neu = await App.api("plan_fuer_guide", aktiv.slug, aktiv.modus);
    if (!istObjekt(neu) || neu.fehler || !aktiv || aktiv.ansicht !== ansicht) return;
    if (aktiv.daten.quelle === "eigen" && neu.quelle === "eigen") {
      // Den eigenen Plan aendert nur diese Seite; nachgezogen werden Abend und Stand je Eintrag, ohne Neuzeichnen.
      const vorher = [aktiv.daten.abend_laeuft, aktiv.daten.abend_id];
      for (const feld of ["abend_laeuft", "abend_id", "version", "senden", "ohne_platz"]) aktiv.daten[feld] = neu[feld];
      if (vorher[0] !== neu.abend_laeuft || vorher[1] !== neu.abend_id) ansicht.zeichneSkizze();
      standNachziehen(ansicht);
      return;
    }
    if (JSON.stringify(neu) === JSON.stringify(aktiv.daten)) return;
    if (aktiv.daten.quelle === "abend" && neu.quelle === "abend" && neu.abend_id === aktiv.daten.abend_id) {
      stillNachziehen(ansicht, neu);
      return;
    }
    if (!(await sichern())) return;
    uebernehmen(ansicht, neu);
    ansicht.setzen({});
  }

  /**
   * Neue Version des Plans, den das Mitglied schon sieht: nur Karte, Notizplaetze und "Ohne Platz" neu, der Rest des
   * Guides bleibt stehen. Ein Neuzeichnen koennte Schritt, Rollposition oder eine offene Erklaerung verlieren.
   */
  function stillNachziehen(ansicht, neu) {
    uebernehmen(ansicht, neu);
    const satz = t("aktualisiert");
    if (!ausgeblendet(aktiv)) hinweis = satz;
    ansicht.zeichneSkizze();
    for (const platz of ansicht.bereich.querySelectorAll(".lp-platz")) {
      const n = aktiv.plan.notizen.find((x) => ankerSchluessel(x.anker) === platz.dataset.anker);
      const leer = !platz.firstChild;
      platz.replaceChildren(...(n && !ausgeblendet(aktiv) ? [mitgliedNotiz(ansicht, aktiv, n)] : []));
      // Eine neue Notiz in einer zugeklappten Karte saehe sonst niemand.
      const klappe = leer && platz.firstChild ? platz.closest("details") : null;
      if (klappe) klappe.open = true;
    }
    ohnePlatzErsetzen(ansicht);
    setTimeout(() => {
      if (hinweis !== satz) return;
      hinweis = "";
      if (aktiv && aktiv.status) aktiv.status.textContent = aktiv.status.textContent.replace(satz, "").trim();
    }, Number(regel("aktualisiert_ms")) || 0);
  }

  function ohnePlatzErsetzen(ansicht) {
    const alt = ansicht.bereich.querySelector(".lp-ohne-platz");
    const karteNeu = ohnePlatz(ansicht);
    if (karteNeu) karteNeu.classList.remove("anim"); // nachgezogen, nicht eingeblendet
    if (alt && karteNeu) alt.replaceWith(karteNeu);
    else if (alt) alt.remove();
    else if (karteNeu) ansicht.bereich.append(karteNeu);
  }

  /** Stand je Notiz und Marker nach dem Speichern oder Senden an Ort und Stelle setzen (Fokus bleibt im Feld). */
  function standNachziehen(ansicht) {
    if (!aktiv || aktiv.ansicht !== ansicht) return;
    for (const box of ansicht.bereich.querySelectorAll(".ms-notiz[data-anker]")) {
      const [art, ...rest] = box.dataset.anker.split(":");
      standSetzen(box, aktiv, { art, id: rest.join(":") });
    }
    for (const g of ansicht.skizze?.querySelectorAll(".teil-plan[data-plan-id]") || []) {
      const s = standVon(aktiv, "marker", g.dataset.planId);
      g.classList.toggle("ms-marker-entwurf", s === "neu" || s === "geaendert");
    }
    const pop = ansicht.skizze?.querySelector(".ms-popover .ms-stand");
    if (pop && gewaehlt) standMarke(pop, standVon(aktiv, "marker", gewaehlt));
  }

  /* ---------------------------------------------------------------- Marker auf der Karte */

  /** Marker dieses Schritts: ohne `schritt`, mit dem gezeigten oder mit einem, den der Guide nicht mehr kennt. */
  function sichtbareMarker(a, ansicht) {
    const bekannt = new Set(ansicht.schritte.map((s) => s.id));
    // Szenen-Ansicht: Marker aller Abschnitte, in denen die gezeigte Mechanik vorkommt.
    const szene = GuideSzenen.markerSchritte(ansicht);
    const imSchritt = (m) => (szene ? szene.has(m.schritt) : !ansicht.alles && m.schritt === ansicht.zustand.schritt);
    // Ein Marker mit Anker gehoert zu einer Szene und steht nur dort.
    const passt = (m) => (m.anker ? inSzenen(ansicht) && PlanZeichnung.inSzene(m, szeneVon(ansicht)) : m.schritt === null || imSchritt(m) || !bekannt.has(m.schritt));
    return a.plan.marker.filter(passt);
  }

  /** Beschriftung am Zeichen: Nummer und Text ("2 Stack"). */
  const markerText = (m) => [Number.isInteger(m.nr) ? String(m.nr) : "", m.text].filter(Boolean).join(" ");

  function zusatz(ansicht) {
    const a = fuer(ansicht);
    if (!a) return null;
    const marker = ausgeblendet(a) ? [] : sichtbareMarker(a, ansicht);
    return {
      objekte: marker.map((m) => ({ art: "marker", zeichen: m.zeichen, ort: m.ort, text: markerText(m) })),
      fertig: (svg, proj) => nachZeichnen(ansicht, a, marker, svg, proj),
    };
  }

  /** Ein Schild des Guides ueber einem Marker laesst Klicks durch, sonst liesse sich der Marker nicht waehlen. */
  function schilderDurchlassen(svg) {
    const kaesten = [...svg.querySelectorAll(".teil-plan[data-kasten]")].map((g) => g.dataset.kasten.split(" ").map(Number));
    for (const rect of svg.querySelectorAll('[data-ebene="texte"] .namensschild')) {
      const [x, y, breit, hoch] = ["x", "y", "width", "height"].map((n) => Number(rect.getAttribute(n)));
      const darueber = kaesten.some(([x1, y1, x2, y2]) => x < x2 && x + breit > x1 && y < y2 && y + hoch > y1);
      rect.parentElement.classList.toggle("lp-durchlassen", darueber);
    }
  }

  function nachZeichnen(ansicht, a, marker, svg, proj) {
    // Ein gewaehlter Marker, den dieser Schritt nicht zeigt, ist nicht mehr gewaehlt.
    if (gewaehlt && !marker.some((m) => m.id === gewaehlt)) gewaehlt = null;
    for (const g of svg.querySelectorAll(".teil-plan")) {
      const nr = Number(/^zusatz\[(\d+)\]$/.exec(g.dataset.objekt || "")?.[1]);
      const m = marker[nr];
      if (!m) continue;
      g.dataset.planId = m.id;
      g.classList.toggle("lp-gewaehlt", m.id === gewaehlt);
      if (eigenerPlan(a)) {
        const s = standVon(a, "marker", m.id);
        g.classList.toggle("ms-marker-entwurf", s === "neu" || s === "geaendert");
      }
    }
    const ausserhalb = marker.filter((m) => {
      const q = proj.ort(m.ort);
      return !q || q.x < 0 || q.y < 0 || q.x > proj.breite || q.y > proj.hoehe;
    }).length;
    if (inSzenen(ansicht)) zeichnungenZeigen(ansicht, a, svg, proj);
    // Die Engine laeuft, nachdem guide.js die Huelle geleert hat: Leiste und Zeilen stehen so um die Karte.
    if (eigenerPlan(a)) {
      if (inSzenen(ansicht)) stiftAnbinden(ansicht, a, svg, proj);
      klicksAnnehmen(ansicht, a, svg, proj);
      schilderDurchlassen(svg);
      ansicht.skizze.classList.add("ms-kartenplatz");
      ansicht.skizze.prepend(stempelLeiste(ansicht, a));
      const m = a.plan.marker.find((x) => x.id === gewaehlt);
      if (m && marker.includes(m)) requestAnimationFrame(() => popoverSetzen(ansicht, a, m, svg));
    } else {
      ansicht.skizze.prepend(abendKopf(ansicht, a));
      const beschriftet = marker.filter((m) => m.text.trim() && darfMelden(a));
      if (beschriftet.length) ansicht.skizze.append(beschriftungen(ansicht, a, beschriftet));
    }
    ansicht.skizze.append(statusZeile(a, ausserhalb));
  }

  /**
   * Klicks auf die Karte des Leads setzen oder verschieben Marker. Die Huelle faengt Klicks auf erklaerte Teile schon
   * in der Aufnahmephase am document ab, daher hoert der Plan davor am window.
   */
  let karte = null; // {svg, aktion} der Karte des Leads
  window.addEventListener("click", (ereignis) => {
    const svg = ereignis.target instanceof Element ? ereignis.target.closest("svg") : null;
    if (!svg || !karte || karte.svg !== svg) return;
    if (karte.aktion(ereignis)) {
      ereignis.stopPropagation();
      ereignis.preventDefault();
    }
  }, true);

  // Esc legt das Zeichen weg oder schliesst das Feld am Marker (nicht in Notizfeldern und Dialogen, die haben ihr Esc).
  document.addEventListener("keydown", (ereignis) => {
    if (ereignis.key !== "Escape" || !aktiv || !aktiv.ansicht.bereich.isConnected || (!zeichen && !gewaehlt)) return;
    if (document.querySelector("dialog[open]") || ereignis.target.closest?.(".ms-notiz")) return;
    zeichen = null;
    gewaehlt = null;
    aktiv.ansicht.zeichneSkizze();
  }, true);

  function klicksAnnehmen(ansicht, a, svg, proj) {
    svg.classList.toggle("lp-bearbeiten", Boolean(zeichen || gewaehlt));
    karte = { svg, aktion: (ereignis) => {
      const ziel = ereignis.target;
      const strich = ziel.closest(".pz-strich");
      if (strich && !zeichen && !gewaehlt) {
        strichWaehlen(ansicht, a, strich.dataset.zeichnung);
        return true;
      }
      const teil = ziel.closest(".teil-plan");
      if (teil && teil.dataset.planId) {
        gewaehlt = gewaehlt === teil.dataset.planId ? null : teil.dataset.planId;
        zeichen = null;
        ansicht.zeichneSkizze();
        return true;
      }
      if (!zeichen && !gewaehlt) return false; // ohne Zeichen erklaert die Karte wie sonst
      const matrix = svg.getScreenCTM();
      if (!matrix) return true;
      const punkt = new DOMPoint(ereignis.clientX, ereignis.clientY).matrixTransform(matrix.inverse());
      const welt = proj.zurueck(punkt.x, punkt.y);
      if (!welt) return true;
      const ort = welt.map((v) => Math.round(v * 10) / 10);
      const vorhanden = a.plan.marker.find((m) => m.id === gewaehlt);
      if (vorhanden) {
        vorhanden.ort = ort;
      } else if (a.plan.marker.length >= Number(regel("marker_max"))) {
        hinweis = t("voll", { n: regel("marker_max") });
        zeichen = null;
        ansicht.zeichneSkizze();
        return true;
      } else {
        // In der Szene gilt ein neuer Marker zuerst nur dort ("Nur in dieser Szene").
        const anker = inSzenen(ansicht) ? { eintrag: ansicht.zustand.eintrag, variante: null } : null;
        const neu = { id: neueId(a.plan.marker, "m"), zeichen, ort, text: "", schritt: null, nr: null, anker };
        a.plan.marker.push(neu);
        gewaehlt = neu.id;
        zeichen = null; // ein Klick, ein Marker: danach ist das Feld am Marker offen
      }
      hinweis = "";
      geaendert();
      ansicht.zeichneSkizze();
      return true;
    } };
  }

  function neueId(eintraege, vorsatz) {
    const vergeben = new Set(eintraege.map((e) => e.id));
    let nr = 1;
    while (vergeben.has(`${vorsatz}${nr}`)) nr += 1;
    return `${vorsatz}${nr}`;
  }

  /* ---------------------------------------------------------------- Leisten ueber und unter der Karte */

  /** Lead: "Marker setzen" mit den Zeichen; ein gewaehltes Zeichen setzt mit dem naechsten Klick einen Marker. */
  function stempelLeiste(ansicht, a) {
    const chips = liste(regel("zeichen")).map((art) => {
      const an = art === zeichen;
      const k = knopf(ArenaTeile.markerBild(art), () => {
        zeichen = an ? null : art;
        gewaehlt = null;
        stift.werkzeug = null;
        ansicht.zeichneSkizze();
        ansicht.skizze.querySelector(`[data-zeichen="${art}"]`)?.focus({ preventScroll: true });
      }, { klasse: `chip${an ? " an" : ""}` });
      k.setAttribute("aria-label", t(`zeichen.${art}`));
      k.setAttribute("aria-pressed", String(an));
      k.title = t(`zeichen.${art}`);
      k.dataset.zeichen = art;
      return k;
    });
    const szene = inSzenen(ansicht);
    const satz = szene ? stiftSatz(ansicht, a) : el("p", `ms-stempel-satz${zeichen ? " ms-scharf" : ""}`,
      zeichen ? t("stempel_an", { zeichen: t(`zeichen.${zeichen}`) }) : t("stempel_aus"));
    const datei = mit("span", "lp-knoepfe", knopf(t("exportieren"), exportieren, { klasse: "text-link" }), knopf(t("importieren"), importieren, { klasse: "text-link" }));
    const leiste = mit("div", "ms-stempel", el("span", "label", t("stempel")), ...chips, datei,
      szene && Vereinbarung.s3() ? stiftLeiste(ansicht, a) : null, szene ? sofortHinweis(ansicht, a) : null, satz);
    leiste.setAttribute("role", "group");
    leiste.setAttribute("aria-label", t("stempel"));
    return leiste;
  }

  /** Mitglied: "Plan von ..." und "Ohne Lead-Plan". */
  function abendKopf(ansicht, a) {
    const name = textVon(a.daten.lead_name) || t("vom_lead");
    const schalter = knopf(t("ausblenden"), () => {
      ausblenden = !ausblenden;
      ansicht.setzen({});
    }, { klasse: `chip${ausblenden ? " an" : ""}` });
    schalter.setAttribute("aria-pressed", String(ausblenden));
    schalter.dataset.fokus = "lp-ausblenden";
    const kopie = a.daten.quelle === "uebernommen";
    // Die Kopie: kurze Pille, wer und wann steht als Satz daneben (Pillen haben hoechstens drei Woerter).
    const titel = pill(kopie ? t("uebernehmen.kopf") : t("pill_abend", { name }), "akzent");
    const woher = kopie ? el("span", "ms-klein lp-kopf-satz", t("uebernehmen.kopf_satz", { name, datum: datumVon(eigen(a.daten.herkunft, "zeit")) })) : null;
    const uebernahme = Vereinbarung.s3() ? uebernehmenKnopf(ansicht, a) : null; // Szenen-Plan erst ab Fassung 5 der Vereinbarung
    const kopf = mit("div", "lp-kopf", titel, woher, schalter, kopie ? entfernenKnopf(ansicht, a) : uebernahme);
    const zeile = uebernahmeZeile(ansicht, a);
    const satz = !kopie && a.daten.uebernehmen === "kopie" ? el("p", "ms-klein lp-uebernehmen-satz", t("uebernehmen.satz")) : null;
    return mit("div", "lp-leiste", kopf, satz, zeile);
  }

  /** "20.12.2026" aus einer UTC-Zeit; leer, wenn sie nicht lesbar ist. */
  function datumVon(utc) {
    const d = new Date(typeof utc === "string" ? utc : "");
    return Number.isNaN(d.getTime()) ? "" : App.datum(d, { day: "2-digit", month: "2-digit", year: "numeric" });
  }

  /* ---------------------------------------------------------------- Plan uebernehmen */

  /** "Plan uebernehmen" (Lead: "In meinen Plan uebernehmen"); mit Kopie derselben Version nur "Uebernommen". */
  function uebernehmenKnopf(ansicht, a) {
    const kopieVersion = a.daten.uebernommen_version;
    if (Number.isInteger(kopieVersion) && kopieVersion >= Number(a.daten.version)) return pill(t("uebernehmen.schon"), "grau");
    const text = Number.isInteger(kopieVersion) ? t("uebernehmen.knopf_neu")
      : a.daten.uebernehmen === "entwurf" ? t("uebernehmen.knopf_lead") : t("uebernehmen.knopf");
    const k = knopf(text, async () => {
      k.disabled = true;
      if (!(await sichern())) {
        k.disabled = false;
        return;
      }
      const antwort = await App.api("plan_uebernehmen");
      uebernahme = istObjekt(antwort) && antwort.grund === "abgebrochen" ? null : merken(a, antwort);
      await laden(ansicht);
      ansicht.setzen({});
    });
    k.dataset.fokus = "lp-uebernehmen";
    return k;
  }

  /** Kopf der uebernommenen Kopie: "Entfernen" (danach kein Rueckgaengig). */
  function entfernenKnopf(ansicht, a) {
    const k = knopf(t("uebernehmen.entfernen"), async () => {
      const h = istObjekt(a.daten.herkunft) ? a.daten.herkunft : {};
      // Die Fassung, die die Seite zeigt: Steht inzwischen eine andere in der Datei, bleibt sie.
      const antwort = await App.api("uebernommen_entfernen", a.slug, h.abend, h.version);
      uebernahme = merken(a, istObjekt(antwort) && antwort.ok ? { entfernt: true } : antwort);
      await laden(ansicht);
      ansicht.setzen({});
    }, { klasse: "text-link" });
    k.dataset.fokus = "lp-entfernen";
    return k;
  }

  /** Boss, Modus und Abend, an denen eine Antwort hing; anderswo gilt sie nicht (Rueckgaengig waere dort falsch). */
  const ortVon = (a) => `${a.slug}/${a.modus}/${a.daten.abend_id ?? ""}`;
  const merken = (a, antwort) => ({ antwort, wo: ortVon(a) });

  /** Ergebnis des letzten Uebernehmens als Satz, nach Erfolg mit "Rueckgaengig"; nur bei Boss, Modus und Abend dazu. */
  function uebernahmeZeile(ansicht, a) {
    if (!istObjekt(uebernahme) || uebernahme.wo !== ortVon(a)) {
      uebernahme = null;
      return null;
    }
    const u = istObjekt(uebernahme.antwort) ? uebernahme.antwort : {};
    const zeile = el("p", "ms-klein lp-uebernahme");
    zeile.setAttribute("role", "status");
    if (u.entfernt) zeile.textContent = t("uebernehmen.entfernt");
    else if (u.zurueck) zeile.textContent = t("uebernehmen.zurueck");
    else if (u.ok) {
      const zurueck = knopf(t("uebernehmen.rueckgaengig"), async () => {
        const antwort = await App.api("plan_rueckgaengig");
        uebernahme = merken(a, istObjekt(antwort) && antwort.ok ? { zurueck: true } : antwort);
        await laden(ansicht);
        ansicht.setzen({});
      }, { klasse: "text-link" });
      zeile.append(u.bosse === 1 ? t("uebernehmen.ok_eins") : t("uebernehmen.ok", { bosse: u.bosse }), " ", zurueck);
    } else if (typeof u.grund === "string") zeile.textContent = t(`uebernehmen.grund.${u.grund}`);
    else zeile.textContent = Darstellung.fehlerText(textVon(u.fehler) || "unbekannt");
    return zeile;
  }

  /* ---------------------------------------------------------------- Zeichnungen und Stift in der Szene */

  /** Zeichnungen der Szene; beim Lead waehlbar und mit Stand, beim Mitglied mit Meldezeile. */
  function zeichnungenZeigen(ansicht, a, svg, proj) {
    const eigenes = eigenerPlan(a);
    PlanZeichnung.zeigen(ansicht, svg, proj, ausgeblendet(a) ? [] : a.plan.zeichnungen, {
      klassen: (z) => (eigenes ? strichKlassen(a, z) : []),
      beschriften: eigenes ? (z, g) => {
        g.removeAttribute("aria-hidden");
        g.setAttribute("tabindex", "0");
        g.setAttribute("role", "img");
        g.setAttribute("aria-label", strichName(z));
        g.addEventListener("keydown", (e) => {
          if (e.key !== "Enter" || stift.werkzeug) return;
          e.preventDefault();
          strichWaehlen(ansicht, a, z.id);
        });
      } : null,
      gezeigt: (zahl) => meldezeile(ansicht, a, zahl),
    });
  }

  function strichKlassen(a, z) {
    // Ohne laufenden Abend ist alles nur auf dem PC: dann kein Entwurf-Strichmuster, die Striche bleiben gut lesbar.
    const s = a.daten.abend_laeuft === true ? standVon(a, "zeichnung", z.id) : "gesendet";
    return [s === "neu" || s === "geaendert" ? "ms-marker-entwurf" : "", s === "entfernt" ? "pz-entfernt" : "",
      z.id === stift.auswahl ? "pz-gewaehlt" : ""].filter(Boolean);
  }

  const strichName = (z) => App.t("lead_plan.stift.name", { art: App.t(`lead_plan.stift.art.${z.art}`), farbe: App.t(`lead_plan.stift.farben.${z.farbe}`) });

  /** Mitglied: "5 Zeichnungen von Lea · Zeichnungen melden" unter der Szene (Melde-Einheit ist die Mechanik). */
  function meldezeile(ansicht, a, zahl) {
    ansicht.skizze.querySelector(".pz-zeile")?.remove();
    if (eigenerPlan(a) || !zahl || !darfMelden(a) || !Vereinbarung.s3()) return;
    const lead = textVon(a.daten.lead_name) || t("vom_lead");
    const eintrag = { id: ansicht.zustand.eintrag, text: PlanZeichnung.satz(zahl, lead) };
    const k = meldenKnopf(a, lead, "zeichnung", eintrag, App.t("lead_plan.stift.melden"));
    const zeile = PlanZeichnung.zeile(zahl, lead, k);
    // Beim ersten Zeichnen steht die Szene erst nach dem Aufruf im Platz: dann ein Bild spaeter darunter setzen.
    // Jeder Aufruf raeumt vorher ab, damit zwei schnelle Aufrufe nicht zwei Zeilen hinterlassen.
    const setzen = () => {
      const szene = ansicht.skizze.querySelector(".sz-szene");
      if (!szene) return false;
      ansicht.skizze.querySelectorAll(".pz-zeile").forEach((alt) => alt.remove());
      szene.after(zeile);
      return true;
    };
    if (!setzen()) requestAnimationFrame(setzen);
  }

  /** Nach einer Aenderung der Zeichnungen: Striche, Leiste und Satz an Ort und Stelle (die Szene laeuft weiter). */
  function stiftNeu(ansicht, a) {
    if (stift.svg?.isConnected) zeichnungenZeigen(ansicht, a, stift.svg, stift.proj);
    ansicht.skizze.querySelector(".st-leiste")?.replaceWith(stiftLeiste(ansicht, a));
    ansicht.skizze.querySelector(".lp-sofort-hinweis")?.remove();
    const satz = ansicht.skizze.querySelector(".ms-stempel-satz");
    const zeile = sofortHinweis(ansicht, a);
    if (satz && zeile) satz.before(zeile);
    satz?.replaceWith(stiftSatz(ansicht, a));
    Stift.aktualisieren();
  }

  /** Der Player hat die Variante gewechselt: Auswahl und Frage "Zeichnungen loeschen" gehoerten zur alten. */
  function varianteGewechselt(ansicht) {
    if (!stift.auswahl && !stift.leeren) return;
    Object.assign(stift, { auswahl: null, leeren: false });
    if (aktiv && aktiv.ansicht === ansicht && eigenerPlan(aktiv)) stiftNeu(ansicht, aktiv);
  }

  function zeichnungenDerSzene(ansicht, a) {
    return a.plan.zeichnungen.filter((z) => PlanZeichnung.inSzene(z, szeneVon(ansicht)));
  }

  function stiftLeiste(ansicht, a) {
    const szene = szeneVon(ansicht);
    return Stift.leiste({
      werkzeug: stift.werkzeug, farbe: stift.farbe, arten: liste(regel("zeichnung_arten")), farben: liste(regel("farben")),
      zahl: zeichnungenDerSzene(ansicht, a).length, zurueck: Stift.kannZurueck(stift.verlauf, szene),
    }, {
      werkzeug: (w) => {
        stift.werkzeug = w;
        Object.assign(stift, { auswahl: null, leeren: false });
        zeichen = null;
        gewaehlt = null;
        // Zeichnen haelt die Szene an; die Mitschauenden sehen damit denselben Szenenschritt.
        if (w) ansicht.player?.anhalten();
        ansicht.ortMelden?.();
        ansicht.zeichneSkizze();
      },
      farbe: (f) => {
        stift.farbe = f;
        stiftNeu(ansicht, a);
      },
      rueckgaengig: () => zuruecknehmen(ansicht, a),
      leeren: () => {
        // Die Frage gehoert zur Szene, in der sie aufging.
        stift.leeren = JSON.stringify(szeneVon(ansicht));
        stiftNeu(ansicht, a);
      },
    });
  }

  /** Satzzeile unter der Leiste (role=status): Werkzeug, Auswahl, Grenze, Frage "Zeichnungen loeschen" oder Live-Stand. */
  function stiftSatz(ansicht, a) {
    const satz = el("p", `ms-stempel-satz${stift.werkzeug || zeichen ? " ms-scharf" : ""}`);
    satz.setAttribute("role", "status");
    const tz = (s, w) => App.t(`lead_plan.stift.${s}`, w);
    const farbe = tz(`farben.${stift.farbe}`);
    const gewaehlteZ = a.plan.zeichnungen.find((z) => z.id === stift.auswahl);
    if (stift.leeren) {
      const ids = zeichnungenDerSzene(ansicht, a).map((z) => z.id);
      const frage = stift.leeren;
      satz.append(tz(Darstellung.jeZahl("leeren_frage", ids.length), { n: App.zahl(ids.length) }), " ",
        knopf(tz("leeren_ja"), () => {
          stift.leeren = false;
          // Szene, Variante und gezeigte Menge muessen noch die der Frage sein, sonst loescht nichts.
          const jetzt = zeichnungenDerSzene(ansicht, a).map((z) => z.id);
          if (frage !== JSON.stringify(szeneVon(ansicht)) || JSON.stringify(jetzt) !== JSON.stringify(ids)) {
            stiftNeu(ansicht, a);
            return;
          }
          aendern(ansicht, a, () => Stift.entfernen(a.plan, stift.verlauf, szeneVon(ansicht), ids));
        }, true),
        knopf(tz("abbrechen"), () => {
          stift.leeren = false;
          stiftNeu(ansicht, a);
        }));
    } else if (gewaehlteZ) {
      satz.append(tz("gewaehlt", { name: strichName(gewaehlteZ) }), " ", knopf(tz("loeschen"), () => strichLoeschen(ansicht, a)));
    } else if (zeichen) {
      satz.textContent = t("stempel_an", { zeichen: t(`zeichen.${zeichen}`) });
    } else if (stift.werkzeug) {
      satz.textContent = tz(`satz_${stift.werkzeug}`, { farbe });
    } else {
      satz.textContent = tz("satz_aus");
    }
    if (hinweis) satz.append(" ", hinweis);
    // "Live" sagt Python mit derselben Pruefung wie plan_sofort; ruht Sofort, steht der Grund in `sofortHinweis`
    // ueber dieser Zeile, die nur Bedienhilfe ist.
    const live = eigen(lage(a), "live") === true;
    if (!sofortGrund(a) && a.daten.abend_laeuft === true) satz.append(" ", pill(live ? tz("live") : tz("nur_hier"), live ? "gruen" : "grau"));
    return satz;
  }

  const sofortGrund = (a) => textVon(eigen(lage(a), "sofort_grund")) || (eigen(lage(a), "live") === true ? sofortStopp : null);

  /**
   * Eigene Zeile ueber der Bedienhilfe, wenn Sofort ruht (Pause, Warnung, Sperre der Gilde, Konflikt), weil wer
   * zeichnet, den Grund sonst ueberliest. Bei `konflikt` mit "Neu laden": die Fassung der Gruppe kommt in den
   * Entwurf.
   */
  function sofortHinweis(ansicht, a) {
    const grund = sofortGrund(a);
    if (!grund) return null;
    const tz = (s) => App.t(`lead_plan.stift.sofort.${s}`);
    const zeile = mit("p", "lp-sofort-hinweis", pill(App.t("lead_plan.stift.live_aus"), "gelb"), " ");
    zeile.setAttribute("role", "status");
    if (grund === "konflikt") {
      const k = knopf(tz("neu_laden"), async () => {
        k.disabled = true;
        const antwort = await App.api("plan_gruppe_laden", a.slug, a.modus, a.daten.abend_id);
        if (!istObjekt(antwort) || !antwort.ok) {
          k.disabled = false;
          return;
        }
        await laden(ansicht);
      });
      k.dataset.fokus = "lp-neu-laden";
      zeile.append(tz("konflikt"), " ", k);
      return zeile;
    }
    const bekannt = ["pause", "bestaetigung_fehlt", "fehler"].includes(grund);
    zeile.append(bekannt ? tz(grund) : Darstellung.fehlerText(grund));
    return zeile;
  }

  /** Aenderung an den Zeichnungen: speichern (gebuendelt), Sofort planen und an Ort und Stelle neu zeichnen. */
  function aendern(ansicht, a, tun) {
    const ergebnis = tun();
    if (ergebnis === null || ergebnis === false) return false;
    geaendert();
    stiftNeu(ansicht, a);
    return true;
  }

  function stiftAnbinden(ansicht, a, svg, proj) {
    Object.assign(stift, { svg, proj });
    const grenzen = { ...regel("stift"), punkte_max: Number(regel("punkte_max")) };
    Stift.anbinden(svg, proj, {
      werkzeug: () => (eigenerPlan(a) ? stift.werkzeug : null),
      farbe: () => stift.farbe,
      grenzen,
      fertig: (art, punkte) => {
        const szene = szeneVon(ansicht);
        const max = Number(regel("zeichnungen_max"));
        const strich = { art, farbe: stift.farbe, punkte, anker: szene };
        hinweis = "";
        if (!aendern(ansicht, a, () => Stift.hinzufuegen(a.plan, stift.verlauf, szene, strich, max))) {
          hinweis = App.t("lead_plan.stift.grenze", { n: App.zahl(max) });
          stiftNeu(ansicht, a);
        }
      },
      nichts: () => {
        hinweis = App.t("lead_plan.stift.nichts");
        stiftNeu(ansicht, a);
      },
      anhalten: () => ansicht.player?.anhalten(),
      weglegen: () => {
        stift.werkzeug = null;
        ansicht.ortMelden?.();
        ansicht.zeichneSkizze();
      },
      rueckgaengig: () => zuruecknehmen(ansicht, a),
      loeschen: () => (stift.auswahl ? strichLoeschen(ansicht, a) : false),
    });
  }

  /** Strg+Z und "Rueckgaengig"; holte es mehr als `zeichnungen_max` zurueck, bleibt alles und die Leiste sagt warum. */
  function zuruecknehmen(ansicht, a) {
    hinweis = "";
    const max = Number(regel("zeichnungen_max"));
    let ergebnis = false;
    aendern(ansicht, a, () => (ergebnis = Stift.rueckgaengig(a.plan, stift.verlauf, szeneVon(ansicht), max)));
    if (ergebnis !== null) return ergebnis;
    hinweis = App.t("lead_plan.stift.grenze", { n: App.zahl(max) });
    stiftNeu(ansicht, a);
    return true;
  }

  function strichWaehlen(ansicht, a, id) {
    stift.auswahl = stift.auswahl === id ? null : id;
    stift.leeren = false;
    stiftNeu(ansicht, a);
    ansicht.skizze.querySelector(`.pz-strich[data-zeichnung="${CSS.escape(id)}"]`)?.focus({ preventScroll: true });
  }

  function strichLoeschen(ansicht, a) {
    const id = stift.auswahl;
    stift.auswahl = null;
    return aendern(ansicht, a, () => Stift.entfernen(a.plan, stift.verlauf, szeneVon(ansicht), [id]));
  }

  /** Mitglied: Beschriftungen der Marker als Text mit "Notiz melden" (auf der Karte selbst gibt es keinen Platz). */
  function beschriftungen(ansicht, a, marker) {
    const lead = textVon(a.daten.lead_name) || t("vom_lead");
    return mit("p", "ms-beschriftungen", el("span", "", t("beschriftungen")), ...marker.map((m) => mit("span", "",
      el("b", "", m.text), meldenKnopf(a, lead, "marker", m))));
  }

  function statusZeile(a, ausserhalb) {
    const status = el("p", "lp-status");
    status.setAttribute("role", "status");
    const saetze = [hinweis, ausserhalb ? (ausserhalb === 1 ? t("ausserhalb_eins") : t("ausserhalb", { n: ausserhalb })) : ""];
    status.textContent = saetze.filter(Boolean).join(" ");
    a.status = status;
    return status;
  }

  /** Feld am gewaehlten Marker: Beschriftung, "Nur in diesem Schritt", Loeschen, Fertig. */
  function popoverSetzen(ansicht, a, m, svg) {
    const g = svg.querySelector(`.teil-plan[data-plan-id="${CSS.escape(m.id)}"]`);
    if (!g || !ansicht.skizze.isConnected) return;
    ansicht.skizze.querySelector(".ms-popover")?.remove();
    const feld = el("input");
    Object.assign(feld, { type: "text", value: m.text, maxLength: Number(regel("marker_text_max")) });
    feld.setAttribute("aria-label", t("beschriftung"));
    feld.placeholder = t("beschriftung");
    feld.addEventListener("input", () => {
      m.text = feld.value;
      geaendert();
    });
    feld.addEventListener("keydown", (e) => {
      if (e.key === "Enter") fertig.click();
    });
    const szene = inSzenen(ansicht);
    const nurSchritt = el("input");
    Object.assign(nurSchritt, { type: "checkbox", checked: szene ? m.anker !== null : m.schritt !== null, disabled: !szene && ansicht.alles });
    nurSchritt.addEventListener("change", () => {
      // In der Szene gilt der Marker nur dort (Anker), in der Ablauf-Karte nur im gezeigten Schritt; beides zugleich
      // ist ungueltig (lead_plan._marker). Die Szene zeigt auch Marker mit Schritt, darum setzt jeder Haken das
      // andere zurueck.
      if (szene) m.anker = nurSchritt.checked ? { eintrag: ansicht.zustand.eintrag, variante: null } : null;
      else m.schritt = nurSchritt.checked ? ansicht.zustand.schritt : null;
      if (nurSchritt.checked && szene) m.schritt = null;
      else if (nurSchritt.checked) m.anker = null;
      geaendert();
    });
    const nummer = el("select");
    nummer.setAttribute("aria-label", App.t("lead_plan.stift.nummer"));
    nummer.append(new Option(App.t("lead_plan.stift.keine"), ""),
      ...Array.from({ length: Number(regel("nr_max")) || 0 }, (_, i) => new Option(String(i + 1), String(i + 1))));
    nummer.value = Number.isInteger(m.nr) ? String(m.nr) : "";
    nummer.addEventListener("change", () => {
      m.nr = nummer.value ? Number(nummer.value) : null;
      geaendert();
      ansicht.zeichneSkizze();
    });
    const loeschen = knopf(t("loeschen"), () => {
      a.plan.marker = a.plan.marker.filter((x) => x.id !== m.id);
      gewaehlt = null;
      geaendert();
      ansicht.zeichneSkizze();
    });
    const fertig = knopf(t("fertig"), () => {
      gewaehlt = null;
      ansicht.zeichneSkizze();
    }, true);
    const stand = el("span", "ms-stand");
    standMarke(stand, standVon(a, "marker", m.id));
    const pop = mit("div", "ms-popover", mit("div", "ms-notiz-kopf ohne-begriff", el("span", "", t("marker")), stand), feld,
      mit("label", "", el("span", "", App.t("lead_plan.stift.nummer")), nummer),
      mit("label", "", nurSchritt, el("span", "", szene ? App.t("lead_plan.stift.nur_szene") : t("nur_schritt"))), mit("div", "ms-knoepfe", loeschen, fertig),
      el("p", "ms-alt", t("verschieben")));
    pop.setAttribute("role", "group");
    pop.setAttribute("aria-label", t("marker"));
    ansicht.skizze.append(pop);
    const r = g.getBoundingClientRect();
    const h = ansicht.skizze.getBoundingClientRect();
    const breite = pop.offsetWidth;
    // Links neben dem Marker, wenn dort Platz ist, sonst rechts; immer innerhalb der Karte.
    const links = r.left - h.left - breite - 12 >= 0 ? r.left - h.left - breite - 12 : Math.min(r.right - h.left + 12, h.width - breite);
    pop.style.left = `${Math.max(0, links)}px`;
    pop.style.top = `${Math.max(0, Math.min(r.top - h.top - 20, h.height - pop.offsetHeight))}px`;
    feld.focus({ preventScroll: true });
  }

  /** Leiste des Leads (Schalter, Senden) fuer den Kopf der Guide-Seite; fuer Mitglieder null. */
  function leiste(ansicht) {
    const a = fuer(ansicht);
    if (!a || !eigenerPlan(a)) return null;
    if (!leisteEl) leisteEl = Mitschauen.leiste();
    else leisteEl.aktualisieren();
    return leisteEl;
  }

  /* ---------------------------------------------------------------- Notizen */

  function notiz(ansicht, anker) {
    const a = fuer(ansicht);
    if (!a || ausgeblendet(a) || !istObjekt(anker) || typeof anker.id !== "string" || !anker.id) return null;
    const vorhanden = a.plan.notizen.find((n) => n.anker.art === anker.art && n.anker.id === anker.id);
    if (eigenerPlan(a)) {
      if (vorhanden || offen.has(ankerSchluessel(anker))) return notizFeld(ansicht, a, anker, vorhanden);
      // ei_name-Anker setzt nur ein Import oder ein frueherer Plan; neue Notizen haengen an der Mechanik-id.
      return anker.art === "ei_name" ? null : plusKnopf(ansicht, a, anker);
    }
    // Plan eines Abends oder uebernommene Kopie: der Platz steht auch leer da, damit eine neue Version die Notiz ohne Neuzeichnen einsetzt.
    const platz = mit("div", "lp-platz", ...(vorhanden ? [mitgliedNotiz(ansicht, a, vorhanden)] : []));
    platz.dataset.anker = ankerSchluessel(anker);
    return platz;
  }

  /** Ueberschrift einer Notiz des Leads: "Notiz zum Boss", "Notiz zum Schritt", "Notiz für Heiler", "Notiz". */
  function notizTitel(ansicht, anker) {
    if (anker.art === "boss") return t("notiz_boss");
    if (anker.art === "schritt") return t("notiz_schritt");
    if (anker.art === "rolle") return t("notiz_rolle", { rolle: rollenName(ansicht, anker.id) });
    return t("notiz_mechanik");
  }

  function rollenName(ansicht, id) {
    const rolle = liste(eigen(ansicht.a, "rollen")).find((r) => r.id === id);
    return (rolle && textVon(rolle.name)) || id;
  }

  function plusKnopf(ansicht, a, anker) {
    const k = knopf(t("notiz_plus"), () => {
      offen.add(ankerSchluessel(anker));
      const feld = notizFeld(ansicht, a, anker, null);
      k.replaceWith(feld);
      feld.querySelector("textarea").focus();
    }, { klasse: "ms-plus" });
    k.setAttribute("aria-label", `${t("notiz_plus")}: ${notizTitel(ansicht, anker)}`);
    k.dataset.fokus = `lp-plus:${ankerSchluessel(anker)}`;
    return k;
  }

  /** Notiz des Leads: Feld direkt an der Stelle (waechst mit), Marke mit dem Stand, "x" loescht, Esc verwirft. */
  function notizFeld(ansicht, a, anker, vorhanden) {
    const schluessel = ankerSchluessel(anker);
    const titel = notizTitel(ansicht, anker);
    const max = Number(regel("notiz_max"));
    const feld = el("textarea");
    Object.assign(feld, { value: vorhanden ? vorhanden.text : "", maxLength: max, rows: 1, placeholder: t("notiz_platz") });
    feld.setAttribute("aria-label", titel);
    feld.dataset.fokus = `lp-notiz:${schluessel}`;
    const zaehler = el("span", "", t("zaehler", { n: feld.value.length, max }));
    const x = knopf("×", () => {
      notizSetzen(a, anker, "");
      offen.delete(schluessel);
      box.replaceWith(plusKnopf(ansicht, a, anker));
    }, { klasse: "ms-x" });
    x.setAttribute("aria-label", t("loeschen_name"));
    x.title = t("loeschen_name");
    const box = mit("div", "ms-notiz", mit("div", "ms-notiz-kopf ohne-begriff", el("span", "", titel), el("span", "ms-stand"), mit("span", "ms-rechts", x)),
      feld, mit("div", "ms-extra"), mit("div", "ms-notiz-fuss", el("span", "", t("fuss")), zaehler));
    box.dataset.anker = schluessel;
    let vorher = feld.value;
    feld.addEventListener("focus", () => { vorher = feld.value; });
    feld.addEventListener("input", () => {
      notizSetzen(a, anker, feld.value);
      zaehler.textContent = t("zaehler", { n: feld.value.length, max });
      // Bis Python nach dem Speichern den Stand meldet: eine gesendete Notiz ist jetzt geaendert.
      if (box.classList.contains("ms-gesendet")) standMarke(box.querySelector(".ms-stand"), "geaendert", box);
    });
    feld.addEventListener("keydown", (e) => {
      if (e.key !== "Escape") return;
      e.preventDefault();
      e.stopPropagation();
      feld.value = vorher;
      notizSetzen(a, anker, vorher);
      feld.blur();
    });
    // Ein leer verlassenes Feld wird wieder zu "+ Notiz", an Ort und Stelle (kein Neuzeichnen, das den Klick schluckt).
    feld.addEventListener("blur", () => {
      if (feld.value.trim() || !box.isConnected) return;
      offen.delete(schluessel);
      box.replaceWith(plusKnopf(ansicht, a, anker));
    });
    standSetzen(box, a, anker);
    return box;
  }

  /** Marke "Entwurf/Geaendert/Gesendet/Entfernt" setzen; mit `box` auch deren Rand. */
  function standMarke(marke, stand, box = null) {
    if (!marke) return;
    marke.className = `ms-stand ms-${stand}`;
    marke.textContent = t(`stand.${stand}`);
    if (box) box.className = `ms-notiz ms-${stand}`;
  }

  /** Stand einer Notiz des Leads aus Python mit der Zeile darunter (alter Text oder Grund der Entfernung). */
  function standSetzen(box, a, anker) {
    const n = a.plan.notizen.find((x) => x.anker.art === anker.art && x.anker.id === anker.id);
    const stand = n ? standVon(a, "notiz", n.id) : "neu";
    standMarke(box.querySelector(".ms-stand"), stand, box);
    const extra = box.querySelector(".ms-extra");
    if (!extra) return;
    const zeilen = [];
    const schluessel = n ? `notiz:${n.id}` : "";
    const alt = eigen(lage(a).alt, schluessel);
    if (stand === "geaendert" && typeof alt === "string") zeilen.push(el("p", "ms-alt", t("alt", { text: alt })));
    const entfernt = eigen(lage(a).entfernt_grund, schluessel);
    if (stand === "entfernt" && istObjekt(entfernt)) {
      const von = entfernt.von === "betreiber" ? "betreiber" : "gildenleitung";
      zeilen.push(el("p", "", t(`entfernt_von.${von}`, { grund: textVon(entfernt.grund) })), el("p", "ms-alt", t("entfernt_satz")));
    }
    extra.replaceChildren(...zeilen);
  }

  /** Notiz des Leads beim Mitglied: wer sie geschrieben hat, Text und "Notiz melden". */
  function mitgliedNotiz(ansicht, a, n) {
    const lead = textVon(a.daten.lead_name) || t("vom_lead");
    const art = n.anker.art;
    const etikett = art === "boss" ? t("lead_boss", { lead }) : art === "rolle" ? t("lead_rolle", { lead, rolle: rollenName(ansicht, n.anker.id) }) : lead;
    return mit("div", "ms-notiz", mit("div", "ms-notiz-kopf ohne-begriff", el("span", "", etikett), mit("span", "ms-rechts", darfMelden(a) ? meldenKnopf(a, lead, "notiz", n) : null)),
      el("p", "", n.text));
  }

  /**
   * Knopf "melden" fuer einen Eintrag. Der Dialog haelt Abend und Fassung fest, die beim Oeffnen zu sehen waren
   * (`melden.kennungen`): Aendert sich beides, waehrend er offen ist, meldet er nicht etwas anderes.
   */
  function meldenKnopf(a, lead, art, eintrag, beschriftung = t("melden")) {
    const k = knopf(beschriftung, () => {
      const abend = a.daten.abend_id;
      const fassung = eigen(eigen(a.daten.melden, "kennungen"), `${art}:${eintrag.id}`);
      Mitschauen.melden({
        art, zitat: eintrag.text, lead, nurBetreiber: eigen(a.daten.melden, "nur_betreiber") === true,
        senden: (grund, frei) => App.api("notiz_melden", a.slug, a.modus, art, eintrag.id, grund, frei, abend ?? null, fassung ?? null),
      });
    }, { klasse: "ms-melden" });
    k.dataset.fokus = `lp-melden:${art}:${eintrag.id}`;
    return k;
  }

  /** Text einer Notiz setzen; leer loescht sie (eine Notiz ohne Text ist kein gueltiger Plan). */
  function notizSetzen(a, anker, wert) {
    const text = wert.trim() ? wert : "";
    const i = a.plan.notizen.findIndex((n) => n.anker.art === anker.art && n.anker.id === anker.id);
    if (!text) {
      if (i >= 0) a.plan.notizen.splice(i, 1);
    } else if (i >= 0) {
      a.plan.notizen[i].text = text;
    } else {
      a.plan.notizen.push({ id: neueId(a.plan.notizen, "n"), anker: { art: anker.art, id: anker.id }, text });
    }
    geaendert();
  }

  function ohnePlatz(ansicht) {
    const a = fuer(ansicht);
    if (!a || ausgeblendet(a)) return null;
    const imPlan = new Set(a.plan.notizen.map((n) => n.id));
    const verwaist = liste(a.daten.ohne_platz).filter((n) => istObjekt(n) && imPlan.has(n.id));
    if (!verwaist.length) return null;
    const kopf = mit("div", "karte-titel", el("span", "", t("ohne_platz_titel")), el("span", "gd-unter", t("ohne_platz_unter")));
    const punkte = verwaist.map((n) => mit("li", "",
      el("b", "", t(`anker.${n.anker.art}`, { id: n.anker.id })),
      el("p", "gd-mehrzeilig", n.text),
      eigenerPlan(a) ? knopf(t("loeschen"), () => {
        a.plan.notizen = a.plan.notizen.filter((x) => x.id !== n.id);
        geaendert();
        ansicht.setzen({});
      }) : null));
    const k = mit("section", "karte anim lp-ohne-platz", kopf, mit("ul", "gd-liste-punkte", ...punkte));
    k.dataset.abschnitt = "ohne-platz";
    return k;
  }

  /* ---------------------------------------------------------------- Speichern und Datei */

  function geaendert() {
    clearTimeout(timer);
    timer = setTimeout(sichern, Number(regel("buendeln_ms")) || 0);
    sofortPlanen();
  }

  /**
   * Mit "Gruppe schaut mit" gehen Zeichnungen und Marker `stift.sofort_ms` nach der letzten Aenderung hinaus. Der
   * Auftrag gilt nur fuer Boss, Modus und Abend, in denen er entstand.
   */
  function sofortPlanen(frist = null, wiederholt = false) {
    const a = aktiv;
    sofortVerwerfen(false);
    if (!a || !eigenerPlan(a) || sofortStopp || eigen(lage(a), "live") !== true || !Number.isInteger(a.daten.abend_id)) return;
    const auftrag = { slug: a.slug, modus: a.modus, abend: a.daten.abend_id, generation, wiederholt };
    const ms = frist ?? (Number(eigen(regel("stift"), "sofort_ms")) || 0);
    auftrag.timer = setTimeout(async () => {
      if (sofort === auftrag) sofort = null;
      // Ging das Speichern nicht, rechnete Python aus der aelteren Datei: dann geht nichts hinaus.
      if (!(await sichern()) || !passt(auftrag)) return;
      sofortAuswerten(auftrag, await App.api("plan_sofort", auftrag.slug, auftrag.modus, auftrag.abend), ms);
    }, ms);
    sofort = auftrag;
  }

  /** Wirft den geplanten Sofort-Auftrag weg; `neu` (beim Laden) macht auch laufende Auftraege ungueltig. */
  function sofortVerwerfen(neu = true) {
    if (sofort) clearTimeout(sofort.timer);
    sofort = null;
    if (neu) generation += 1;
  }

  const passt = (auftrag) => auftrag.generation === generation && aktiv && aktiv.slug === auftrag.slug
    && aktiv.modus === auftrag.modus && aktiv.daten.abend_id === auftrag.abend;

  /**
   * Antwort von `plan_sofort`: `zu_viele_anfragen` wird einmal mit doppelter Frist wiederholt. `konflikt`, Pause und
   * andere Fehler halten Sofort an, die Leiste sagt es. Ueberholte Auftraege fallen weg.
   */
  function sofortAuswerten(auftrag, antwort, ms) {
    if (!istObjekt(antwort) || antwort.fehler || !passt(auftrag)) return;
    if (antwort.ok) {
      if (antwort.gesendet) nachSenden();
      return;
    }
    if (["wechsel", "kein_abend", "aus"].includes(antwort.grund)) return;
    if (antwort.grund === "zu_viele_anfragen" && !auftrag.wiederholt) {
      if (!sofort) sofortPlanen(2 * ms, true);
      return;
    }
    const bekannt = ["pause", "bestaetigung_fehlt", "konflikt", "vereinbarung_fehlt", "vereinbarung_s3"];
    sofortStopp = bekannt.includes(antwort.grund) ? antwort.grund : "fehler";
    if (aktiv.ansicht.bereich.isConnected) stiftNeu(aktiv.ansicht, aktiv);
  }

  /**
   * Speichert offene Aenderungen sofort als Entwurf auf dem PC; true, wenn die Datei danach den Stand der Seite hat.
   * Speichervorgaenge laufen nacheinander, damit kein spaeter Aufruf "nichts zu tun" meldet, solange ein frueherer
   * noch scheitern kann.
   */
  async function sichern() {
    clearTimeout(timer);
    timer = null;
    const a = aktiv;
    if (!a || !eigenerPlan(a)) return true;
    while (a.speichert) await a.speichert;
    const stand = JSON.stringify(a.plan);
    if (stand === a.gespeichert) return true;
    a.gespeichert = stand;
    a.speichert = App.api("plan_speichern", a.slug, a.modus, JSON.parse(stand));
    let antwort;
    try {
      antwort = await a.speichert;
    } finally {
      a.speichert = null;
    }
    if (!istObjekt(antwort) || antwort.fehler) {
      a.gespeichert = null;
      hinweis = t("speichern_fehler");
      if (a.status) a.status.textContent = hinweis;
      return false;
    }
    if (hinweis === t("speichern_fehler")) hinweis = "";
    // Die bereinigte Fassung gilt nur fuer den Stand, der gespeichert wurde. Kam waehrenddessen etwas dazu, bleibt
    // die Arbeitskopie; der naechste Speichervorgang (schon geplant) laesst den ungueltigen Eintrag erneut weg.
    if (Array.isArray(antwort.verworfen) && istObjekt(antwort.plan) && JSON.stringify(a.plan) === stand) bereinigt(a, antwort.plan);
    if (a.ansicht.bereich.isConnected) await nachfragen(a.ansicht);
    Mitschauen.geaendert();
    return true;
  }

  /** Python hat einen ungueltigen Eintrag weggelassen: die Seite arbeitet mit dem gespeicherten Plan weiter und sagt es. */
  function bereinigt(a, plan) {
    a.plan = structuredClone(plan);
    a.gespeichert = JSON.stringify(plan);
    if (a !== aktiv) return;
    stift.verlauf = Stift.verlauf(Number(eigen(regel("stift"), "rueckgaengig_max")) || 0);
    stift.auswahl = null;
    gewaehlt = null;
    hinweis = t("bereinigt");
    if (a.ansicht.bereich.isConnected) a.ansicht.setzen({});
  }

  /** Nach "An Gruppe senden": Stand je Eintrag neu holen. */
  function nachSenden() {
    sofortStopp = null;
    if (aktiv && aktiv.ansicht.bereich.isConnected) nachfragen(aktiv.ansicht);
  }

  async function exportieren() {
    if (!(await sichern())) return;
    const antwort = await App.api("plan_exportieren");
    hinweis = antwort.ok ? t("export_ok", { datei: antwort.datei }) : antwort.grund === "leer" ? t("export_leer")
      : antwort.grund === "abgebrochen" ? "" : antwort.fehler === "nicht_verfuegbar" ? t("nicht_verfuegbar") : t("speichern_fehler");
    if (aktiv?.status) aktiv.status.textContent = hinweis;
  }

  async function importieren() {
    if (!(await sichern())) return;
    const antwort = await App.api("plan_importieren");
    const ansicht = aktiv?.ansicht;
    if (antwort.ok && ansicht) {
      await laden(ansicht);
      hinweis = t("import_ok", { bosse: antwort.bosse, marker: antwort.marker, notizen: antwort.notizen });
      ansicht.setzen({});
      Mitschauen.geaendert();
      return;
    }
    hinweis = antwort.grund === "leer" ? t("import_leer") : antwort.grund === "abgebrochen" ? ""
      : antwort.fehler === "nicht_verfuegbar" ? t("nicht_verfuegbar") : t("import_fehler");
    if (aktiv?.status) aktiv.status.textContent = hinweis;
  }

  return { laden, puls, zusatz, notiz, leiste, ohnePlatz, sichern, nachSenden, varianteGewechselt };
})();

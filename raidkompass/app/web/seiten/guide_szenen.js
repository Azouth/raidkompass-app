/* Hauptansicht der Boss-Guides mit Szenen: Mechanik-Liste, darunter Ablauf-Leiste, Szene der gewaehlten Mechanik
   und die bisherigen Karten. guide.js zeichnet sie, wenn die Ansicht eine `mechanik_liste` hat und der Zustand
   nicht `ansicht: "rollen"` ist. Texte aus Daten nur per textContent. */

const GuideSzenen = (() => {
  const { el, mit, knopf } = Dom;
  const { istObjekt, text } = Grafik;
  const { eigen, liste } = ArenaGrund.pruefen;
  const t = (schluessel, werte) => App.t(`guide_szenen.${schluessel}`, werte);
  const tg = (schluessel, werte) => App.t(`guides.${schluessel}`, werte);

  /* ---------------------------------------------------------------- Daten der Liste */

  /** `mechanik_liste` der Ansicht, wenn sie mindestens einen Eintrag mit Szene hat, sonst null. */
  function listeVon(a) {
    const ml = eigen(a, "mechanik_liste");
    return istObjekt(ml) && eintraege(ml).some(hatSzene) ? ml : null;
  }

  /** Alle gueltigen Eintraege, auch ohne Szene: sie stehen als Zeile mit Text in der Liste (jede Mechanik ist auffindbar). */
  function eintraege(ml) {
    return liste(eigen(ml, "eintraege")).filter((e) => istObjekt(e) && typeof e.id === "string" && e.id);
  }

  const hatSzene = (e) => istObjekt(e.szene);

  const eintragVon = (ml, id) => eintraege(ml).find((e) => e.id === id) || null;
  /** Gibt es den Eintrag in diesem Modus? Ohne `modi` in allen (Daten und Python: `modi` des Eintrags). */
  const giltIm = (e, modus) => !Array.isArray(eigen(e, "modi")) || e.modi.includes(modus);
  /** Eintrag im Modus: er selbst, sonst sein Gegenstueck mit derselben Karte ("Green" statt "Green im CM"), sonst null. */
  function imModus(ml, e, modus) {
    if (!e || giltIm(e, modus)) return e;
    const karten = liste(e.karten);
    return eintraege(ml).find((x) => giltIm(x, modus) && liste(x.karten).some((k) => karten.includes(k))) || null;
  }
  const rueck = (ml) => (istObjekt(eigen(ml, "rueck")) ? ml.rueck : {});
  /** Eintraege eines Abschnitts im Ablauf (ids, gueltig). */
  const imAbschnitt = (ml, schritt) => liste(eigen(eigen(rueck(ml), "schritte"), schritt)).filter((id) => eintragVon(ml, id));

  /** Ablauf im Modus: nur Abschnitte, die der Modus kennt (`schritte` der Ansicht), in dessen Reihenfolge. */
  function ablaufIm(ml, schritte) {
    const ablauf = liste(eigen(ml, "ablauf")).filter((x) => istObjekt(x) && typeof x.schritt === "string");
    return schritte.map((s) => ablauf.find((x) => x.schritt === text(s.id))).filter(Boolean);
  }

  /**
   * Prueft den Zustand der neuen Ansicht: ohne Liste die Rollen-Ansicht; ein unbekannter Eintrag wird durch das
   * Gegenstueck derselben Karte oder den ersten mit Szene im Abschnitt ersetzt.
   */
  function zustandPruefen(a, zustand) {
    const ml = listeVon(a);
    zustand.ansicht = ml && zustand.ansicht !== "rollen" ? "szenen" : "rollen";
    if (!ml) return;
    const { modus } = zustand;
    const e = imModus(ml, eintragVon(ml, zustand.eintrag), modus)
      || imAbschnitt(ml, zustand.schritt).map((id) => eintragVon(ml, id)).find((x) => giltIm(x, modus) && hatSzene(x))
      || eintraege(ml).find((x) => hatSzene(x) && giltIm(x, modus)) || eintraege(ml).find(hatSzene);
    const szene = hatSzene(e) ? e.szene : {};
    const variante = liste(szene.varianten).some((v) => istObjekt(v) && v.id === zustand.variante) ? zustand.variante : null;
    const schritt = liste(szene.schritte).some((s) => istObjekt(s) && s.id === zustand.szenenschritt) ? zustand.szenenschritt : null;
    Object.assign(zustand, { eintrag: e.id, variante, szenenschritt: schritt });
  }

  /**
   * Vor `setzen`: ein neuer Abschnitt waehlt seinen ersten Eintrag, ein neuer Eintrag bringt Rolle und Abschnitt aus
   * `alt` mit, falls der gewaehlte Abschnitt ihn nicht enthaelt.
   */
  function vorbereiten(a, zustand, neu) {
    const ml = listeVon(a);
    if (!ml || zustand.ansicht === "rollen" || neu.ansicht === "rollen") return neu;
    const aus = { ...neu };
    if ("schritt" in aus && !("eintrag" in aus)) {
      const ids = imAbschnitt(ml, aus.schritt);
      if (ids.length && !ids.includes(zustand.eintrag)) aus.eintrag = ids[0];
    }
    if ("eintrag" in aus && aus.eintrag !== zustand.eintrag) {
      const e = eintragVon(ml, aus.eintrag);
      const alt = istObjekt(e && e.alt) ? e.alt : {};
      if (!("rolle" in aus) && typeof alt.rolle === "string") aus.rolle = alt.rolle;
      const abschnitt = "schritt" in aus ? aus.schritt : zustand.schritt;
      if (!imAbschnitt(ml, abschnitt).includes(aus.eintrag) && typeof alt.schritt === "string") aus.schritt = alt.schritt;
      if (!("variante" in aus)) aus.variante = null;
      if (!("szenenschritt" in aus)) aus.szenenschritt = null;
    }
    return aus;
  }

  /** Rolle aus `alt` des gewaehlten Eintrags (wenn er eine nennt): fuer Spiegel, Gruppentaktik und Rollen-Ansicht. */
  function rolleAusAlt(a, zustand) {
    const ml = listeVon(a);
    const e = ml ? eintragVon(ml, zustand.eintrag) : null;
    const rolle = e && istObjekt(e.alt) ? text(e.alt.rolle) : "";
    if (rolle) zustand.rolle = rolle;
  }

  /**
   * Sprungziel ({mechanik, rolle, schritt}) ueber `rueck`, gleiche Reihenfolge wie der Sollwert `eintrag_fuer` der Tests:
   * Karte, sonst Rolle, sonst Abschnitt, sonst null. Ergebnis {eintrag, variante, szenenschritt, schritt}.
   */
  function zielVon(a, ziel) {
    const ml = listeVon(a);
    if (!ml) return null;
    const r = rueck(ml);
    const rollen = liste(eigen(eigen(r, "rollen"), text(ziel.rolle))).filter((x) => istObjekt(x) && eintragVon(ml, x.eintrag));
    const aus = (x, schritt = null) => ({ eintrag: x.eintrag, variante: text(x.variante) || null, szenenschritt: text(x.schritt) || null, schritt });
    const karte = eigen(eigen(r, "karten"), text(ziel.mechanik));
    if (typeof karte === "string" && eintragVon(ml, karte)) return aus(rollen.find((x) => x.eintrag === karte) || { eintrag: karte });
    const imSchritt = ziel.schritt ? imAbschnitt(ml, ziel.schritt) : [];
    if (rollen.length) {
      const passend = rollen.find((x) => imSchritt.includes(x.eintrag));
      return aus(passend || rollen[0], passend ? ziel.schritt : null);
    }
    return imSchritt.length ? aus({ eintrag: imSchritt[0] }, ziel.schritt) : null;
  }

  /** Karten (Ansicht `mechaniken`) eines Eintrags, ueber Name im Log oder id. */
  function kartenVon(ansicht, e) {
    const namen = liste(e.karten).map(text);
    return ansicht.a.mechaniken.filter((m) => namen.includes(m.log) || namen.includes(m.schluessel));
  }

  /* ---------------------------------------------------------------- Ablauf */

  // Nur reine Lebensangaben ("100 bis 75 %", "bei 75 %") bekommen das Wort Boss-Leben davor, sonst fehlt, worauf sie
  // sich beziehen; freie Angaben wie "vor der Lebensleiste" stehen fuer sich.
  const NUR_LEBEN = /^(bei )?\d+( bis \d+)? %$/;

  /**
   * Was im gewaehlten Abschnitt kommt: seine uebrigen Eintraege als Links (ein Klick oeffnet die Szene), was passiert, "Bei uns"
   * (Gruppentaktik, je Rolle eine Zeile) und die Notiz des Leads.
   */
  function abschnittMehr(ansicht, b, ml, abschnitt) {
    const zeilen = ansicht.a.rollen.map((r) => {
      const bei = b.beiUns(ansicht, abschnitt.schritt, r.id);
      if (!bei || (!bei.satz && !bei.notiz)) return null;
      return mit("li", "", el("b", "", text(r.name) || r.id), ...[bei.satz, bei.notiz].filter(Boolean).map((x) => el("p", "gd-mehrzeilig", x)));
    }).filter(Boolean);
    const schritt = ansicht.schritte.find((s) => text(s.id) === abschnitt.schritt);
    // Die offene Szene fehlt: ihr Kopf steht direkt darunter, der Link wiederholte ihn nur.
    const ids = imAbschnitt(ml, abschnitt.schritt).filter((id) => giltIm(eintragVon(ml, id), ansicht.zustand.modus) && id !== ansicht.zustand.eintrag);
    const links = ids.length ? mit("p", "sz-ablauf-eintraege", el("span", "label", t("im_abschnitt")),
      ...ids.map((id) => knopf(text(eintragVon(ml, id).name) || id, () => eintragOeffnen(ansicht, id), { klasse: "text-link sz-ablauf-link", daten: { fokus: `ablauf-eintrag:${id}` } }))) : null;
    return mit("div", "sz-ablauf-mehr", links,
      schritt && schritt.was ? el("p", "gd-text", schritt.was) : null,
      zeilen.length ? mit("div", "gd-bei-uns", el("span", "label", tg("eigen.bei_uns")), mit("ul", "gd-liste-punkte", ...zeilen)) : null,
      LeadPlan.notiz(ansicht, { art: "schritt", id: abschnitt.schritt }));
  }

  /**
   * Schmale Leiste "Ablauf" unter der Mechanik-Liste: eine Zeile mit den Abschnitten (Titel, Boss-Leben); Klick
   * waehlt den Abschnitt, darunter steht, was in ihm kommt (`abschnittMehr`).
   */
  function ablaufKarte(ansicht, b, ml) {
    const reihe = ablaufIm(ml, ansicht.schritte);
    if (!reihe.length) return null;
    const knoepfe = reihe.map((x, i) => {
      const an = x.schritt === ansicht.zustand.schritt;
      const hp = text(x.hp);
      const k = knopf([el("span", "gd-nr", App.zahl(i + 1)),
        mit("span", "sz-abschnitt-text", el("b", "", text(x.titel)), el("span", "gd-hp", NUR_LEBEN.test(hp) ? t("boss_leben", { hp }) : hp))], () => ansicht.setzen({ schritt: x.schritt }), { klasse: `sz-abschnitt${an ? " an" : ""}`, daten: { fokus: `abschnitt:${x.schritt}` } });
      k.setAttribute("aria-pressed", String(an));
      return k;
    });
    const gruppe = mit("div", "sz-ablauf-reihe", ...knoepfe);
    gruppe.setAttribute("role", "group");
    gruppe.setAttribute("aria-label", t("ablauf"));
    const gewaehlt = reihe.find((x) => x.schritt === ansicht.zustand.schritt);
    return b.klappKarte("ablauf", t("ablauf"), t("ablauf_unter"), Boolean(ansicht.eingebettet), gruppe, gewaehlt ? abschnittMehr(ansicht, b, ml, gewaehlt) : null);
  }

  /* ---------------------------------------------------------------- Mechanik-Liste */

  /**
   * Symbol eines Eintrags: eigenes `symbol` oder das Bild der ersten Karte (wie in "Alle Mechaniken"). Eine reine
   * Wissens-Karte hat keins, dort steht das "i" der Info-Zeile.
   */
  function symbolVon(ansicht, b, e) {
    const m = kartenVon(ansicht, e)[0];
    if (!m) return null;
    return ArenaTeile.kartenBild(text(e.symbol) || text(eigen(m.daten, "symbol")), b.kartenArt(m.art), text(eigen(m.daten, "farbe"))) ?? el("span", "gd-zeichen", "i");
  }

  /**
   * Eintrag oeffnen (Liste oder Link im Ablauf). Danach steht die Karte der Szene oben im Bild: Titel, Bild, Legende
   * und Bedienleiste ganz zu sehen (die Groesse rechnet `breiteVon` dafuer aus), auch wenn die Liste lang ist.
   */
  function eintragOeffnen(ansicht, id, wahl = {}) {
    ansicht.setzen({ eintrag: id, ...wahl });
    ansicht.skizze?.closest(".sz-karte")?.scrollIntoView({ block: "start" });
  }

  /**
   * Rollen-Ansicht: Links zu den Szenen, die der gewaehlten Rolle in diesem Abschnitt gehoeren (Lampengeher bei der Hydra:
   * Lampe 1); null ohne solche. Der Klick oeffnet die Szene, die gemerkte Ansicht bleibt "Nur meine Rolle".
   */
  function rollenLinks(ansicht) {
    const ml = listeVon(ansicht.a);
    const { rolle, schritt, modus } = ansicht.zustand;
    if (!ml || ansicht.alles || ansicht.eingebettet) return null;
    const eigene = new Set(liste(eigen(eigen(rueck(ml), "rollen"), rolle)).map((x) => eigen(x, "eintrag")));
    const passend = imAbschnitt(ml, schritt).filter((id) => eigene.has(id)).map((id) => eintragVon(ml, id)).filter((e) => hatSzene(e) && giltIm(e, modus));
    if (!passend.length) return null;
    return mit("p", "gd-rollen-szenen", el("span", "label", t("als_szene")),
      ...passend.map((e) => knopf(text(e.name) || e.id, () => eintragOeffnen(ansicht, e.id, { ansicht: "szenen" }), { klasse: "text-link", daten: { fokus: `rollen-szene:${e.id}` } })));
  }

  /** Eine Zeile: Symbol, Name, `wann`, Pfeil; bei Wahl-Varianten deren Knoepfe direkt in der Zeile. */
  function zeile(ansicht, b, e) {
    const an = e.id === ansicht.zustand.eintrag;
    const oeffnen = (wahl = {}) => eintragOeffnen(ansicht, e.id, wahl);
    const bild = symbolVon(ansicht, b, e);
    if (bild) bild.setAttribute("aria-hidden", "true");
    const haupt = knopf([mit("span", "sz-zeile-bild", bild), el("b", "sz-zeile-name", text(e.name) || e.id),
      el("span", "sz-wann", text(e.wann)), el("span", "sz-pfeil", "›")], () => oeffnen(), { klasse: "sz-zeile-knopf", daten: { fokus: `eintrag:${e.id}` } });
    haupt.setAttribute("aria-pressed", String(an));
    const wahl = liste(hatSzene(e) ? e.szene.varianten : []).filter((v) => istObjekt(v) && v.art === "wahl" && typeof v.id === "string");
    const knoepfe = wahl.length ? mit("span", "sz-wahl", ...wahl.map((v) => {
      const gewaehlt = an && ansicht.zustand.variante === v.id;
      const k = knopf(text(v.name) || v.id, () => oeffnen({ variante: v.id }), { klasse: `chip sz-wahl-knopf${gewaehlt ? " an" : ""}`, daten: { fokus: `wahl:${e.id}:${v.id}` } });
      k.setAttribute("aria-pressed", String(gewaehlt));
      return k;
    })) : null;
    const z = mit("div", `sz-zeile${an ? " an" : ""}`, haupt, knoepfe);
    z.setAttribute("role", "listitem");
    z.dataset.eintrag = e.id;
    return z;
  }

  /**
   * Liste der Eintraege, die es im gewaehlten Modus gibt. Karten ohne Eintrag (`ohne_szene`) zaehlt eine Zeile
   * darunter mit Sprung zu "Alle Mechaniken": dort stehen sie, und kein Spieler haelt die Liste faelschlich fuer
   * vollstaendig.
   */
  function listeKarte(ansicht, b, ml) {
    const zeilen = mit("div", "sz-zeilen", ...eintraege(ml).filter((e) => giltIm(e, ansicht.zustand.modus)).map((e) => zeile(ansicht, b, e)));
    zeilen.setAttribute("role", "list");
    const n = liste(eigen(ml, "ohne_szene")).length;
    const weitere = n ? mit("p", "sz-weitere", knopf(t("weitere", { n: App.zahl(n) }), () => b.aufklappen(ansicht.bereich.querySelector('[data-abschnitt="mechaniken"]'))?.scrollIntoView({ block: "start" }), { klasse: "text-link", daten: { fokus: "weitere-mechaniken" } })) : null;
    return b.klappKarte("mechanik-liste", t("liste_titel"), t("liste_unter"), true, zeilen, weitere);
  }

  /* ---------------------------------------------------------------- Szene */

  /**
   * Karte des gewaehlten Eintrags: Titel, Info und Aufgabe, daneben die Szene. Ein Eintrag ohne Szene zeigt nur den Text
   * (kein Bild, keine Bedienleiste); ein laufender Player einer vorigen Szene haelt an.
   */
  function szeneKarte(ansicht, b, ml) {
    const e = eintragVon(ml, ansicht.zustand.eintrag);
    if (!hatSzene(e) && ansicht.player) {
      ansicht.player.anhalten();
      ansicht.player = null;
    }
    // Ohne "?" im Titel, weil es ihn zerriss ("Gift ? rausbringen"); die Begriffe erklaert der Text darunter. Die
    // Tasten erklaert ein "?" oben in der Karte: als Satz unter der Szene stand er unter dem Fensterrand.
    const tasten = Dom.begriffMitText(t("tasten_wort"), t("tasten"));
    tasten.classList.add("sz-tasten", "rechts");
    // Der Nordpfeil ist fuer Neulinge unerklaert; dasselbe "?" wie bei den Tasten.
    const nord = Dom.begriffMitText(t("nord_wort"), t("nord"));
    nord.classList.add("sz-tasten", "sz-nord-hilfe", "rechts");
    const kopf = mit("div", "karte-titel", mit("span", "sz-titel ohne-begriff", text(e.name) || e.id, hatSzene(e) ? Dom.pill(tg("fan_grafik")) : null),
      mit("span", "sz-kopf-rechts", hatSzene(e) ? nord : null, hatSzene(e) ? tasten : null));
    const info = text(e.info);
    const tun = text(e.tun);
    // Mit `befehl` je Schritt zeigt die fette Zeile den Befehl des laufenden Schritts (Player, Abnahme E-E).
    const befehle = hatSzene(e) && liste(e.szene.schritte).some((s) => s && text(s.befehl));
    const zeilen = mit("div", "sz-info",
      info ? mit("div", "gd-info", el("span", "gd-zeichen", "i"), el("span", "grafik-sr", tg("art_info")), el("span", "", info)) : null,
      tun || befehle ? mit("div", "gd-tun", el("span", "gd-zeichen", "›"), el("span", "grafik-sr", tg("art_tun")), el("b", "sz-befehl", tun)) : null);
    if (!hatSzene(e)) {
      ansicht.skizze = null;
      zeilen.append(el("p", "gd-text sz-ohne-szene", t("ohne_szene")));
      const k = mit("section", "karte anim sz-karte", kopf, zeilen);
      k.dataset.abschnitt = "szene";
      return k;
    }
    ansicht.skizze = el("div", "sz-platz");
    ansicht.kastenPlatz = el("div", "sz-kasten-platz");
    ansicht.szLegende = el("div", "sz-legende-platz");
    // Info und Legende stehen nebeneinander rechts vom Bild (CSS-Raster), so bekommt das Bild die ganze Hoehe.
    // Notizen des Leads an Mechaniken bleiben an ihren Karten in "Alle Mechaniken" (ein Anker, eine Stelle).
    const k = mit("section", "karte anim sz-karte", kopf,
      mit("div", "sz-raster", zeilen, ansicht.skizze,
        mit("div", "sz-seite", ansicht.szLegende, ansicht.kastenPlatz, LeadPlan.notiz(ansicht, { art: "rolle", id: ansicht.zustand.rolle }))));
    k.dataset.abschnitt = "szene";
    return k;
  }

  // So oft zeichnet szeneZeichnen die Szene hoechstens neu, bis sie ins Fenster passt.
  const NEU_MAX = 3;

  /** Naechster rollende Vorfahr (Inhaltsbereich der App, sonst das Dokument): seine Hoehe begrenzt die Szene. */
  function rollbereich(element) {
    for (let e = element.parentElement; e; e = e.parentElement) {
      if (/auto|scroll/.test(getComputedStyle(e).overflowY)) return e;
    }
    return document.scrollingElement || document.documentElement;
  }

  /**
   * Hoehe vom Bild der Szene bis zur Unterkante der Bedienleiste, mit der Legende, wenn sie dazwischen steht; 0 ohne
   * Szene. `ohneLegende`: die Legende steht beim naechsten Zeichnen rechts.
   */
  function unterHoehe(skizze, ohneLegende = false) {
    const buehne = skizze.querySelector(".sz-buehne");
    const bedien = skizze.querySelector(".sz-bedien");
    if (!buehne || !bedien) return 0;
    const legende = ohneLegende ? skizze.querySelector(".sz-legende") : null;
    return bedien.getBoundingClientRect().bottom - buehne.getBoundingClientRect().bottom - (legende ? legende.offsetHeight : 0);
  }

  /** Steht die Szene neben der rechten Spalte (Info, Legende, Schritte)? Darunter ist das Fenster zu schmal (CSS). */
  function nebeneinander(raster) {
    return getComputedStyle(raster).gridTemplateColumns.split(" ").length > 1;
  }

  /**
   * Kleinste Breite des Ausschnitts: `szene.px_min` gilt fuer die lange Seite, denn die Engine bildet sie immer
   * gleich ab. Sonst wuerde ein Hochformat zu hoch und die Bedienleiste unter den Fensterrand schieben.
   */
  function kleinsteBreite(ansicht, verhaeltnis) {
    return eigen(eigen(ansicht.regeln, "szene"), "px_min") / Math.max(1, verhaeltnis);
  }

  /**
   * Breite der Szene: Platz in der Spalte, begrenzt auf `kleinsteBreite` und `szene.px_max`, und so, dass Kopf der
   * Karte, Bild und Bedienleiste (darunter die Legende, wenn sie nicht rechts steht) in die sichtbare Hoehe passen.
   */
  function breiteVon(ansicht, verhaeltnis, unten) {
    const [min, max] = [kleinsteBreite(ansicht, verhaeltnis), eigen(eigen(ansicht.regeln, "szene"), "px_max")];
    // Die Spalte der Szene richtet sich nach ihrem Inhalt; frei ist die Rasterbreite ohne rechte Spalte und Abstand.
    const raster = ansicht.skizze.parentElement;
    const stil = getComputedStyle(raster);
    const spalte = nebeneinander(raster) ? raster.clientWidth - parseFloat(stil.getPropertyValue("--sz-seite")) - parseFloat(stil.columnGap) : raster.clientWidth || max;
    return Math.floor(Math.max(min, Math.min(max, spalte, freieHoehe(ansicht, unten) / verhaeltnis)));
  }

  /**
   * Unterkante (Bildschirm-y) fuer den Erklaerkasten der rechten Spalte, abzueglich dessen, was darunter steht.
   * Untereinander keine Grenze (null): dort rollt die Seite.
   */
  function kastenGrenze(ansicht) {
    const karte = ansicht.skizze.closest(".sz-karte");
    if (!karte || !nebeneinander(ansicht.skizze.parentElement)) return null;
    const darunter = ansicht.kastenPlatz.parentElement.getBoundingClientRect().bottom - ansicht.kastenPlatz.getBoundingClientRect().bottom;
    return karte.getBoundingClientRect().top + rollbereich(ansicht.skizze).clientHeight
      - eigen(eigen(ansicht.regeln, "skizze"), "rand_unten") - darunter;
  }

  /** Sichtbare Hoehe fuer das Bild: Rollbereich ohne Kopf der Karte, ohne `unten` und ohne `skizze.rand_unten`. */
  function freieHoehe(ansicht, unten) {
    const karte = ansicht.skizze.closest(".sz-karte");
    // Bis zur Oberkante des Bilds: ein Band der Variante (szene_player.js) steht darueber und zaehlt zum Kopf.
    const oben = (ansicht.skizze.querySelector(".sz-buehne") || ansicht.skizze).getBoundingClientRect().top;
    const kopf = karte ? oben - karte.getBoundingClientRect().top : 0;
    return rollbereich(ansicht.skizze).clientHeight - kopf - unten - eigen(eigen(ansicht.regeln, "skizze"), "rand_unten");
  }

  /**
   * Szene des gewaehlten Eintrags (neu) in `ansicht.skizze` bauen; Lage, Variante, Tempo und Schleife eines vorigen
   * Players bleiben (z. B. wenn der Lead einen Marker setzt). `versuch` zaehlt das Neuzeichnen, bis die Szene passt.
   */
  function szeneZeichnen(ansicht, versuch = 0) {
    const ml = listeVon(ansicht.a);
    if (!ml || !ansicht.skizze) return;
    const e = eintragVon(ml, ansicht.zustand.eintrag);
    if (!hatSzene(e)) return;
    const vorher = ansicht.player && ansicht.player.eintrag === e.id ? ansicht.player : null;
    if (ansicht.player) ansicht.player.anhalten();
    const { daten, regeln } = ansicht;
    // Eine Szene auf einer Teilkarte oder mit bewegten Formen bringt ihre eigene Arena mit (szene.py szenen_arena).
    const arena = e.szene.arena || ansicht.a.arena;
    const probe = ArenaGrund.leinwand(arena, { ausschnitt: e.szene.ausschnitt });
    // Nebeneinander steht die ganze Legende rechts, unabhaengig vom Seitenverhaeltnis der Szene; das Bild bekommt die
    // ganze Hoehe.
    const neben = nebeneinander(ansicht.skizze.parentElement);
    const unten = unterHoehe(ansicht.skizze, neben);
    const verhaeltnis = probe.proj.hoehe / probe.proj.breite;
    const px = breiteVon(ansicht, verhaeltnis, unten);
    ansicht.skizze.replaceChildren();
    ansicht.szLegende.replaceChildren();
    const optionen = {
      legendeZiel: neben ? ansicht.szLegende : null, legendeRechts: neben, kastenGrenze: () => kastenGrenze(ansicht),
      kastenRahmen: () => (neben ? ansicht.kastenPlatz.parentElement : null),
      px, farben: eigen(regeln, "farben"), bossname: text(eigen(eigen(daten, "boss"), "name")), bossbild: eigen(daten, "bossbild"),
      textlaengen: eigen(regeln, "textlaengen"), legende_max: eigen(regeln, "legende_max"), erklaerungen: ansicht.a.erklaerungen,
      skizze: eigen(regeln, "skizze"), zusatz: LeadPlan.zusatz(ansicht), schluessel: ansicht.zustand.slug,
      tempi: liste(eigen(eigen(regeln, "szene"), "tempi")),
      // Der Text wechselt je Schritt; die Seite hat ihre Begriffe vor der Szene erklaert (guide.js detailNeu).
      begriffe: (knoten) => Dom.begriffe(knoten, ansicht.begriffe, { ganzeWoerter: true, endungen: eigen(regeln, "endungen") }),
      // Fett steht der Befehl des Schritts, ohne ihn das `tun` des Eintrags.
      befehl: (satz) => {
        const fett = ansicht.skizze.closest(".sz-karte")?.querySelector(".sz-befehl");
        if (fett) fett.textContent = satz || text(e.tun);
      },
      // Die Zeile bekommt die Hoehe des laengsten Befehls, damit Spalte und Bild darunter nicht je Schritt springen.
      befehlReservieren: (saetze) => {
        const fett = ansicht.skizze.closest(".sz-karte")?.querySelector(".sz-befehl");
        const zeile = fett?.parentElement;
        if (!zeile) return;
        zeile.style.minHeight = "";
        const jetzt = fett.textContent;
        let hoehe = 0;
        for (const satz of saetze) {
          fett.textContent = satz || text(e.tun);
          hoehe = Math.max(hoehe, zeile.offsetHeight);
        }
        fett.textContent = jetzt;
        if (hoehe) zeile.style.minHeight = `${hoehe}px`;
      },
      beiAenderung: (p) => {
        if (ansicht.player !== p) return;
        const andereVariante = ansicht.zustand.variante !== p.variante;
        ansicht.zustand.variante = p.variante;
        ansicht.zustand.szenenschritt = p.schritt;
        ansicht.ortMelden?.();
        PlanZeichnung.varianteGewechselt(ansicht);
        if (andereVariante) LeadPlan.varianteGewechselt(ansicht);
      },
    };
    let player;
    try {
      player = SzenePlayer.einbauen(ansicht.skizze, { arena, eintrag: e, variante: ansicht.zustand.variante, optionen });
    } catch {
      ansicht.skizze.replaceChildren(el("p", "gd-text", tg("skizze_fehler")));
      ansicht.skizze.dataset.probleme = "1";
      return;
    }
    ansicht.szenenMass = [ansicht.bereich.clientWidth, window.innerWidth, window.innerHeight].join("/");
    player.eintrag = e.id;
    ansicht.player = player;
    ansicht.skizze.dataset.probleme = player.element.dataset.probleme;
    ansicht.kastenPlatz.replaceChildren(player.kasten);
    player.kastenEinpassen();
    if (vorher) {
      player.tempoSetzen(vorher.tempo);
      player.schleife(vorher.schleifeAn);
      player.zeitSetzen(vorher.t);
    } else if (ansicht.zustand.szenenschritt) player.schrittWaehlen(ansicht.zustand.szenenschritt);
    // Die Hoehe ist erst jetzt bekannt: passt die Szene nicht, wird sie kleiner gezeichnet (bis NEU_MAX Mal). Passt
    // sie auch bei kleinster Breite nicht, rueckt die Legende unter die Bedienleiste.
    if (player.element.querySelector(".sz-buehne").offsetHeight <= freieHoehe(ansicht, unterHoehe(ansicht.skizze)) + 1) return;
    if (px > Math.ceil(kleinsteBreite(ansicht, verhaeltnis)) && versuch < NEU_MAX) szeneZeichnen(ansicht, versuch + 1);
    else if (!neben) player.element.classList.add("sz-legende-unten");
  }

  /** Teile der neuen Ansicht in Reihenfolge (guide.js haengt sie ein und zeichnet danach die Szene). */
  function teile(ansicht, b) {
    const ml = listeVon(ansicht.a);
    return [ansicht.eingebettet ? null : LeadPlan.leiste(ansicht), b.kopfZeichnen(ansicht), b.ansichtWahl(ansicht), listeKarte(ansicht, b, ml), ablaufKarte(ansicht, b, ml),
      szeneKarte(ansicht, b, ml), b.cmKarte(ansicht), b.mechanikKarte(ansicht, t("alle_mechaniken")), b.geplantKarte(ansicht), b.cheeseKarte(ansicht),
      b.videoKarte(ansicht), b.verwaistKarte(ansicht), LeadPlan.ohnePlatz(ansicht), b.mehrZeile(ansicht)].filter(Boolean);
  }

  /**
   * Abschnitte, deren Lead-Marker die Szene zeigt: alle, in denen der gewaehlte Eintrag vorkommt (`rueck.schritte`);
   * null in der Rollen-Ansicht (dort gilt der gewaehlte Schritt).
   */
  function markerSchritte(ansicht) {
    const ml = listeVon(ansicht.a);
    if (!ml || ansicht.zustand.ansicht !== "szenen") return null;
    const r = eigen(rueck(ml), "schritte");
    return new Set(Object.keys(istObjekt(r) ? r : {}).filter((s) => imAbschnitt(ml, s).includes(ansicht.zustand.eintrag)));
  }

  return { listeVon, zustandPruefen, vorbereiten, rolleAusAlt, zielVon, rollenLinks, teile, szeneZeichnen, markerSchritte };
})();

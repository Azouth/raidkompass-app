/* Ausruestung als Bild fuer "Mein Charakter" und den Build-Abgleich: Heldenfenster, bei wenig Breite ein Raster.
   Jeder Kasten zeigt den Zustand mit Zeichen, Wort und Randart, nie nur mit Farbe. Namen von ArenaNet nur per
   textContent.

   Aufruf: `AusruestungBild.zeichnen(ziel, modell, id)` liefert `{ waehlen(platz), hat(platz) }`; `id` trennt die
   gemerkte Wahl je Seite. */

const AusruestungBild = (() => {
  const { el, mit, knopf } = Dom;
  const t = (s, w) => App.t(`ausruestung_bild.${s}`, w);

  // Zeichen je Zustand; `rang` fuer den schlechtesten Zustand eines Platzes (klein = schlechter).
  const ZUSTAND = {
    fehlt: { zeichen: "✗", rang: 0 },
    unklar: { zeichen: "?", rang: 1 },
    besser: { zeichen: "↑", rang: 2 },
    woanders: { zeichen: "↔", rang: 3 },
    passt: { zeichen: "✓", rang: 4 },
    frei: { zeichen: "–", rang: 5 },
    hinweis: { zeichen: "i", rang: 6 },
  };
  const LEGENDE = ["fehlt", "unklar", "besser", "woanders", "passt"];

  // Plaetze im Heldenfenster: `zone` ist der Koerperteil der Silhouette, `glyph` die Zeichnung ohne Symbol.
  const RUESTUNG = [
    { platz: "Helm", zone: "kopf", glyph: "kopf" },
    { platz: "Shoulders", zone: "schultern", glyph: "schultern" },
    { platz: "Coat", zone: "brust", glyph: "brust" },
    { platz: "Gloves", zone: "haende", glyph: "haende" },
    { platz: "Leggings", zone: "beine", glyph: "beine" },
    { platz: "Boots", zone: "fuesse", glyph: "fuesse" },
  ];
  const SCHMUCK = [
    { platz: "Accessory1", zone: "ohr", glyph: "accessoire" },
    { platz: "Accessory2", zone: "ohr", glyph: "accessoire" },
    { platz: "Amulet", zone: "hals", glyph: "amulett" },
    { platz: "Backpack", zone: "ruecken", glyph: "ruecken" },
    { platz: "Ring1", zone: "hand_r", glyph: "ring" },
    { platz: "Ring2", zone: "hand_r", glyph: "ring" },
  ];
  const WAFFEN = [
    { satz: 1, plaetze: ["WeaponA1", "WeaponA2"] },
    { satz: 2, plaetze: ["WeaponB1", "WeaponB2"] },
  ];
  const EXTRA_GLYPH = { Rune: "rune", Relic: "relikt" };

  // Eigene Strichzeichnungen als Platzhalter (keine Spielgrafik).
  const GLYPH = {
    kopf: "M5 15a7 7 0 0 1 14 0v4H5z M9 19v-3h6v3 M12 8V5",
    schultern: "M3 14c2-5 6-6 9-6s7 1 9 6l-3 2c-1-2-3-3-6-3s-5 1-6 3z",
    brust: "M8 4l4 2 4-2 4 4-3 2v10H7V10L4 8z",
    haende: "M7 21v-9M7 12V6.5a1.5 1.5 0 0 1 3 0V11M10 11V4.5a1.5 1.5 0 0 1 3 0V11M13 11V5.5a1.5 1.5 0 0 1 3 0V12M16 12v-3a1.5 1.5 0 0 1 3 0v5c0 4-3 7-7 7H7",
    beine: "M7 3h10l-1 18h-3.5L12 10l-.5 11H8z",
    fuesse: "M8 3h5v11l6 3v4H5v-6l3-2z",
    waffe: "M19 3h2v2L9 17l-2-2zM5 15l4 4M4 20l2-2",
    ring: "M12 9a6 6 0 1 0 0 12a6 6 0 0 0 0-12zM9 3h6l-3 6z",
    amulett: "M5 3c0 5 3 8 7 8s7-3 7-8M12 11l-3 4 3 5 3-5z",
    ruecken: "M7 3h10l3 18H4zM12 3v18",
    accessoire: "M12 3v4M12 7a3 3 0 1 1 0 6a3 3 0 0 1 0-6M10 15h4l-2 6z",
    relikt: "M12 2l9 5v10l-9 5-9-5V7zM12 8v8M8 12h8",
    rune: "M12 3l8 9-8 9-8-9zM12 8v8M9 12h6",
  };

  // Masse von Variante A in px. Passt `breite` nicht in die Flaeche, zeigt der Baustein Variante B.
  const A = { lbl: 188, box: 60, luecke: 12, zeile: 74, oben: 10, figB: 200, figAbstand: 46, figY: 18 };
  A.boxL = A.lbl + A.luecke;
  A.fig = A.boxL + A.box + A.figAbstand;
  A.boxR = A.fig + A.figB + A.figAbstand;
  A.lblR = A.boxR + A.box + A.luecke;
  A.breite = A.lblR + A.lbl;
  A.hoehe = A.oben + 6 * A.zeile;
  // Ankerpunkte der Linien auf der Silhouette (Koordinaten der Figur, 200 x 440).
  const ANKER = {
    kopf: [80, 40], schultern: [54, 98], brust: [80, 150], haende: [43, 262], beine: [86, 300], fuesse: [82, 404],
    ohr: [121, 44], hals: [108, 82], ruecken: [128, 128], hand_r: [157, 256],
  };

  const gewaehlt = new Map(); // id der Seite -> gewaehlter Platz, bleibt beim Nachladen
  const ansicht = new Map(); // id der Seite -> "a" oder "b", damit Nachladen nicht erst A und dann B zeigt

  /** Fachbegriffe mit "?" im Bild; auch die Build-Seite nimmt sie fuer ihre Texte. */
  function begriffe() {
    return Dom.begriffNamen(["rune", "sigill", "relikt", "exotisch"]);
  }

  /** Schlechtester Zustand einer Liste; leer heisst `leer`. */
  function schlechtester(liste, leer = "passt") {
    return liste.reduce((a, b) => (ZUSTAND[b].rang < ZUSTAND[a].rang ? b : a), leer);
  }

  const wort = (zustand) => t(`zustand.${zustand}`);

  function svg(tag, attr) {
    const e = document.createElementNS("http://www.w3.org/2000/svg", tag);
    Object.entries(attr || {}).forEach(([k, v]) => e.setAttribute(k, v));
    return e;
  }

  function glyph(name) {
    const s = svg("svg", { viewBox: "0 0 24 24", class: "ak-glyph", "aria-hidden": "true" });
    s.append(svg("path", { d: GLYPH[name] || GLYPH.waffe }));
    return s;
  }

  function zeichnen(ziel, modell, id) {
    const huelle = mit("div", "ak-huelle");
    const flaeche = el("div", "ak-flaeche");
    const alle = () => [...Object.values(modell.kaesten), ...modell.extras];
    const finden = (platz) => alle().find((k) => k.platz === platz) || null;

    /** Kasten als Knopf: Symbol oder Zeichnung, Marke mit Zeichen; Klick waehlt oder schliesst. */
    function kastenKnopf(k, glyphName, groesse, zone) {
      const z = ZUSTAND[k.zustand];
      const b = el("button", `ak-kasten ak-${groesse}`);
      b.type = "button";
      b.dataset.zustand = k.zustand;
      b.dataset.platz = k.platz;
      const zusatz = k.kurz && k.kurz !== wort(k.zustand) ? `, ${k.kurz}` : "";
      b.setAttribute("aria-label", `${k.titel}: ${wort(k.zustand)}${zusatz}`);
      b.setAttribute("aria-pressed", String(gewaehlt.get(id) === k.platz));
      let bild;
      if (k.symbol) {
        bild = el("img", "ak-symbol");
        bild.src = k.symbol;
        bild.alt = "";
      } else {
        bild = glyph(glyphName);
      }
      if (k.nachladen) Object.assign(bild.dataset, { symbol: k.nachladen, symbolKlasse: "ak-symbol" });
      b.append(bild);
      if (k.zustand !== "frei") b.append(el("span", "ak-marke", z.zeichen));
      b.addEventListener("click", () => waehlen(gewaehlt.get(id) === k.platz ? null : k.platz));
      if (zone) {
        b.addEventListener("mouseenter", () => { b.closest(".ak-a").dataset.zone = zone; });
        b.addEventListener("mouseleave", () => { b.closest(".ak-a").dataset.zone = zonenWahl(); });
      }
      return b;
    }

    /** Name und Kurzzeile am Kasten; das Zeichen steht auch hier (lesbar ohne Farbe). */
    function beschriftung(k, klasse) {
      const zeile = mit("div", "ak-kurz", el("span", "ak-zeichen", `${ZUSTAND[k.zustand].zeichen} `), k.kurz || wort(k.zustand));
      zeile.dataset.zustand = k.zustand;
      return mit("div", `ak-text ${klasse}`, el("div", "ak-titel", k.titel), zeile);
    }

    function legende() {
      const zahl = {};
      alle().forEach((k) => { zahl[k.zustand] = (zahl[k.zustand] || 0) + 1; });
      return mit("div", "ak-legende", ...LEGENDE.filter((s) => zahl[s]).map((s) => {
        const e = mit("span", "ak-leg", el("span", "ak-leg-kasten", ZUSTAND[s].zeichen), el("span", "", `${wort(s)}: ${App.zahl(zahl[s])}`));
        e.dataset.zustand = s;
        return e;
      }));
    }

    function detail() {
      const k = finden(gewaehlt.get(id));
      if (!k) return mit("section", "karte ak-detail ak-leer", el("p", "", t("detail_leer")));
      const pill = el("span", "pill ak-pill", `${ZUSTAND[k.zustand].zeichen} ${wort(k.zustand)}`);
      pill.dataset.zustand = k.zustand;
      const kopf = mit("div", "ak-detail-kopf",
        mit("div", "", el("div", "label", k.lang || k.titel), el("div", "ak-detail-name", k.name || t(k.zustand === "frei" ? "frei" : "nichts")),
          k.unter ? el("div", "klein", k.unter) : null),
        pill);
      const liste = k.zeilen || [];
      const zeilen = liste.map((r) => {
        const p = el("span", "pill ak-pill", `${ZUSTAND[r.zustand].zeichen} ${r.wort}`);
        p.dataset.zustand = r.zustand;
        let wege = null;
        if (r.wege) {
          wege = mit("details", "ak-wege", el("summary", "", r.wege.titel), r.wege.element);
          // Eine einzige Zeile zeigt ihre Wege gleich; bei mehreren bliebe das Detail sonst sehr lang.
          wege.open = liste.length === 1 && r.zustand !== "unklar";
        }
        const zeile = mit("div", "ak-zeile", p,
          mit("div", "ak-zeile-text", el("div", "ak-zeile-titel", r.titel), r.soll ? el("div", "klein", r.soll) : null, ...(r.inhalt || []), wege));
        zeile.dataset.zustand = r.zustand;
        return zeile;
      });
      const schliessen = knopf(App.t("charakter.schliessen"), () => {
        const platz = gewaehlt.get(id);
        waehlen(null);
        const kasten = huelle.querySelector(`.ak-kasten[data-platz="${CSS.escape(platz)}"]`);
        if (kasten) kasten.focus();
      });
      const d = mit("section", "karte ak-detail", kopf, ...(zeilen.length ? zeilen : [el("p", "", t("alles_passt"))]),
        mit("div", "knoepfe", schliessen));
      d.dataset.platz = k.platz;
      return d;
    }

    function zonenWahl() {
      const p = [...RUESTUNG, ...SCHMUCK].find((x) => x.platz === gewaehlt.get(id));
      return p ? p.zone : "";
    }

    /* ---------- Variante A: Silhouette mit Kaesten links und rechts ---------- */

    function figur() {
      const g = svg("g", { transform: `translate(${A.fig},${A.figY})` });
      const teil = (form, attr, zone) => g.append(svg(form, { ...attr, class: `ak-koerper${zone ? ` ak-zone-${zone}` : ""}` }));
      teil("path", { d: "M52 104 L40 200 L35 248 L50 250 L56 204 L68 122Z" });
      teil("path", { d: "M148 104 L160 200 L165 248 L150 250 L144 204 L132 122Z" });
      teil("rect", { x: 91, y: 62, width: 18, height: 22, rx: 5 }, "hals");
      teil("path", { d: "M74 86 L126 86 Q138 92 135 112 L128 198 L72 198 L65 112 Q62 92 74 86Z" }, "brust");
      teil("path", { d: "M128 112 Q140 120 138 150 L128 160Z" }, "ruecken");
      teil("ellipse", { cx: 66, cy: 98, rx: 19, ry: 13 }, "schultern");
      teil("ellipse", { cx: 134, cy: 98, rx: 19, ry: 13 }, "schultern");
      teil("ellipse", { cx: 100, cy: 40, rx: 22, ry: 26 }, "kopf");
      teil("ellipse", { cx: 122, cy: 44, rx: 3.5, ry: 6 }, "ohr");
      teil("ellipse", { cx: 43, cy: 263, rx: 10, ry: 15 }, "haende");
      teil("ellipse", { cx: 157, cy: 263, rx: 10, ry: 15 }, "hand_r");
      teil("path", { d: "M72 200 L128 200 L126 300 L121 386 L104 386 L101 252 L99 252 L96 386 L79 386 L74 300Z" }, "beine");
      teil("path", { d: "M79 388 L97 388 L99 408 Q99 416 91 416 L69 416 Q63 416 67 408Z" }, "fuesse");
      teil("path", { d: "M103 388 L121 388 L133 408 Q137 416 129 416 L109 416 Q101 416 101 408Z" }, "fuesse");
      return g;
    }

    function linie(links, i, zone, platz) {
      const [ax, ay] = ANKER[zone];
      const my = A.oben + i * A.zeile + A.box / 2;
      const sx = links ? A.boxL + A.box : A.boxR;
      const knick = links ? sx + 14 : sx - 14;
      const g = svg("g", { class: `ak-linie${gewaehlt.get(id) === platz ? " aktiv" : ""}` });
      g.append(svg("polyline", { points: `${sx},${my} ${knick},${my} ${A.fig + ax},${A.figY + ay}` }),
        svg("circle", { cx: A.fig + ax, cy: A.figY + ay, r: 3 }));
      return g;
    }

    function zelle(k, glyphName, groesse) {
      const text = beschriftung(k, "mitte");
      // Die Zellen unter Waffen und Extras sind schmal: ein "?" hinter "Exotisch" bricht die Kurzzeile um.
      // Das Fachwort steht mit "?" im Detail darunter.
      text.querySelector(".ak-kurz").classList.add("ohne-begriff");
      return mit("div", "ak-zelle", kastenKnopf(k, glyphName, groesse), text);
    }

    function varianteA() {
      const a = el("div", "ak-a");
      a.style.width = `${A.breite}px`;
      a.style.height = `${A.hoehe}px`;
      a.dataset.zone = zonenWahl();
      const bild = svg("svg", { width: A.breite, height: A.hoehe, class: "ak-a-svg", "aria-hidden": "true" });
      bild.append(figur());
      a.append(bild);
      const spalte = (liste, links) => liste.forEach((p, i) => {
        const k = modell.kaesten[p.platz];
        bild.append(linie(links, i, p.zone, p.platz));
        const kasten = kastenKnopf(k, p.glyph, "gross", p.zone);
        const oben = A.oben + i * A.zeile;
        kasten.style.cssText = `position:absolute;left:${links ? A.boxL : A.boxR}px;top:${oben}px`;
        const text = beschriftung(k, links ? "rechts" : "");
        text.style.cssText = `position:absolute;left:${links ? 0 : A.lblR}px;width:${A.lbl}px;top:${oben + 4}px`;
        a.append(kasten, text);
      });
      spalte(RUESTUNG, true);
      spalte(SCHMUCK, false);
      const kopf = mit("div", "ak-spaltenkopf", el("div", "label", t("ruestung")), el("div", "label", t("schmuck")));
      kopf.style.width = `${A.breite}px`;
      const satz = (w) => mit("div", "ak-satz", el("div", "label", t("satz", { n: App.zahl(w.satz) })),
        mit("div", "ak-satz-kaesten", ...w.plaetze.map((p) => zelle(modell.kaesten[p], "waffe", "gross"))));
      const extras = mit("div", "ak-satz", el("div", "label", t("extras")),
        mit("div", "ak-satz-kaesten", ...modell.extras.map((k) => zelle(k, EXTRA_GLYPH[k.platz], "gross"))));
      const waffen = mit("div", "ak-waffen", satz(WAFFEN[0]), extras, satz(WAFFEN[1]));
      waffen.style.width = `${A.breite}px`;
      return mit("div", "ak-buehne", kopf, a, waffen);
    }

    /* ---------- Variante B: kompakt fuer schmale Fenster ---------- */

    function varianteB() {
      const gruppe = (titel, zellen) => mit("div", "ak-gruppe", el("div", "label", titel), mit("div", "ak-raster", ...zellen));
      const zeile = (k, g) => mit("div", "ak-bzeile", kastenKnopf(k, g, "klein"), beschriftung(k, ""));
      const waffen = WAFFEN.flatMap((w) => w.plaetze.map((p, i) =>
        zeile({ ...modell.kaesten[p], titel: t(i ? "nebenhand_n" : "haupthand_n", { n: App.zahl(w.satz) }) }, "waffe")));
      return mit("div", "ak-b",
        gruppe(t("ruestung"), RUESTUNG.map((p) => zeile(modell.kaesten[p.platz], p.glyph))),
        gruppe(t("waffen_extras"), [...waffen, ...modell.extras.map((k) => zeile(k, EXTRA_GLYPH[k.platz]))]),
        gruppe(t("schmuck"), SCHMUCK.map((p) => zeile(modell.kaesten[p.platz], p.glyph))));
    }

    /** Zeichnet Bild und Detail neu (ohne Abruf); `ansicht` merkt, welche Variante in die Breite passt. */
    function neu() {
      const v = ansicht.get(id) || "a";
      flaeche.replaceChildren(v === "a" ? varianteA() : varianteB());
      karte.dataset.ansicht = v;
      karte.querySelector(".ak-legende").replaceWith(legende());
      huelle.querySelector(".ak-detail").replaceWith(detail());
      Dom.begriffe(huelle, begriffe(), { ganzeWoerter: true });
    }

    /** Waehlt einen Platz (null schliesst) und zeigt sein Detail; der Platz bleibt beim Nachladen gewaehlt. */
    function waehlen(platz) {
      const zuvor = document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.platz : null;
      if (platz && finden(platz)) gewaehlt.set(id, platz);
      else gewaehlt.delete(id);
      neu();
      // Nach dem Neuzeichnen bleibt der Fokus auf dem Kasten, den die Tastatur gerade bedient hat.
      if (zuvor) {
        const kasten = huelle.querySelector(`.ak-kasten[data-platz="${CSS.escape(zuvor)}"]`);
        if (kasten) kasten.focus();
      }
      const d = huelle.querySelector(".ak-detail");
      if (gewaehlt.has(id) && d) d.scrollIntoView({ block: "nearest" });
    }

    const kopf = mit("div", "ak-kopf", mit("div", "", modell.titel ? el("div", "karte-titel", modell.titel) : null,
      el("div", "klein", t("hinweis"))), el("div", "ak-legende"));
    const karte = mit("section", "karte anim ak-bild", kopf, flaeche, ...(modell.notizen || []));
    huelle.append(karte, el("section", "ak-detail"));
    if (gewaehlt.has(id) && !finden(gewaehlt.get(id))) gewaehlt.delete(id);
    neu();
    // Variante nach der echten Breite der Flaeche; im naechsten Bild, sonst meldet der Browser "ResizeObserver loop".
    const beobachter = new ResizeObserver(() => requestAnimationFrame(() => {
      if (!flaeche.isConnected) {
        beobachter.disconnect();
        return;
      }
      const breite = flaeche.clientWidth;
      if (!breite) return;
      const v = breite >= A.breite ? "a" : "b";
      ansicht.set(id, v);
      if (v !== karte.dataset.ansicht) neu();
      karte.dataset.gemessen = "1"; // Variante passt zur echten Breite (Tests warten darauf)
    }));
    beobachter.observe(flaeche);
    ziel.append(huelle);
    return { waehlen, hat: (platz) => Boolean(finden(platz)) };
  }

  return { zeichnen, begriffe, schlechtester, ZUSTAND };
})();

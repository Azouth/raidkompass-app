/* Lage-Kasten je Boss oben in "Dein Abend": `kasten(boss, lead)` liefert das HTML aus `boss.lage`,
   `verdrahten(platz, boss)` haengt "Ansage kopieren" an. Die Ansage fuer den Voice-Chat entsteht nur aus
   `ansage.werte` und enthaelt nie einen Namen. Die Lage sieht jeder nur in der eigenen App, nie im Spiegel einer
   Hilfesitzung. */

const AbendLage = (() => {
  const esc = (x) => App.esc(x);
  const t = (schluessel, werte) => App.t(`abend_lage.${schluessel}`, werte);
  const th = (schluessel, werte) => App.th(`abend_lage.${schluessel}`, werte);
  const { istZahl, istObjekt, liste, text, ZEICHEN } = Grafik;
  const ARTEN = ["mechanik_wiederholt", "erster_tod", "breakbar_dauer", "fortschritt", "downs_tode"];
  const ANSAGE_WERTE = ["mechanik", "tipp", "x", "y", "zahl", "phase"];
  // Wie ein Beleg je Versuch dasteht; der Schluessel kommt von Python (abend_lage.py).
  const BELEG = {
    je_versuch: (w) => App.zahl(w),
    zeit_ms: (w) => Darstellung.dauer(w),
    dauer_s: (w) => `${App.zahl(w)} s`,
    rest: (w, v) => (v && v.erfolg === true ? App.t("kampf.kill") : Darstellung.prozent(w)),
  };

  /**
   * Satz aus einer Vorlage: nur bekannte Schluessel, nur Text und Zahlen als Werte. Fehlt Vorlage oder Wert, kommt ""
   * zurueck und die Aussage faellt weg, statt halb dazustehen.
   */
  function satz(schluessel, werte, vorsatz, erlaubt = null) {
    if (typeof schluessel !== "string" || !schluessel.startsWith(vorsatz)) return "";
    const sauber = {};
    for (const [k, w] of Object.entries(istObjekt(werte) ? werte : {})) {
      if (erlaubt && !erlaubt.includes(k)) continue;
      if (typeof w === "string" || istZahl(w)) sauber[k] = istZahl(w) ? App.zahl(w) : w;
    }
    const ergebnis = App.t(schluessel, sauber);
    return ergebnis === schluessel || /\{\w+\}/.test(ergebnis) ? "" : ergebnis;
  }

  /** Die gueltigen Aussagen mit fertigem Satz; ohne Liste (Spiegel, Mitglied) null. */
  function aussagen(boss) {
    if (!istObjekt(boss) || !Array.isArray(boss.lage)) return null;
    return boss.lage.filter((a) => istObjekt(a) && ARTEN.includes(a.art))
      .map((a) => ({ a, satz: satz(a.schluessel, a.werte, "abend_lage.") })).filter((x) => x.satz);
  }

  /** Satz fuer die Ansage einer Aussage, ohne Namen; "" ohne Ansage. */
  function ansageVon(a) {
    return istObjekt(a.ansage) ? satz(a.ansage.schluessel, a.ansage.werte, "abend_lage.ansage.", ANSAGE_WERTE) : "";
  }

  /** "Je Versuch: V1 2  V2 –  V3 5" (HTML-Teile ohne Huelle), der neueste Versuch hervorgehoben. */
  function belegZeile(a, versuche) {
    const art = Object.keys(BELEG).find((k) => istObjekt(a.belege) && Array.isArray(a.belege[k]));
    if (!art) return "";
    const werte = a.belege[art];
    const teile = versuche.map((v, i) => {
      const w = werte[i];
      const wert = istZahl(w) ? BELEG[art](w, v) : "–";
      return `<span${i === versuche.length - 1 ? ' class="neu"' : ""}>${th("v", { n: App.zahl(istZahl(v.nr) ? v.nr : i + 1) })} <b>${esc(wert)}</b></span>`;
    }).join("");
    return `<span class="la-beleg-titel">${th("je_versuch")}</span>${teile}`;
  }

  /**
   * Namen als Chips mit Anzahl; du (eindeutiges eigenes Konto) umrandet. Die Beschriftung sagt, was die Zahl zaehlt:
   * je nach Aussage Versuche oder Downs.
   */
  function namenChips(a, ichName) {
    const chips = liste(a.namen).filter((n) => text(n.name)).map((n) => {
      const du = ichName && text(n.name) === ichName;
      const name = du ? App.t("grafik.zeit.du", { name: n.name }) : text(n.name);
      return `<span class="fb-chip${du ? " du" : ""}">${esc(name)}${istZahl(n.x) ? ` <b>×${App.zahl(n.x)}</b>` : ""}</span>`;
    }).join("");
    return chips ? `<div class="la-namen"><span class="klein la-namen-titel">${th(`namen.${a.art}`)}</span>${chips}</div>` : "";
  }

  function vorlaeufigPille(a) {
    return a.vorlaeufig === true
      ? ` <span class="pill grau" title="${App.th("grafik.note.vorlaeufig_titel")}">${ZEICHEN.vorlaeufig} ${App.th("grafik.note.vorlaeufig")}</span>` : "";
  }

  /** HTML des Kastens; "" ohne Lage (Spiegel, Daten ohne `lage`). Den Teil "Ansage" gibt es nur mit `lead`. */
  function kasten(boss, lead = false) {
    const liste_ = aussagen(boss);
    if (liste_ === null) return "";
    const versuche = liste(boss.versuche);
    const letzter = versuche[versuche.length - 1];
    const titel = Grafik.erklaert(t("titel", { n: App.zahl(letzter && istZahl(letzter.nr) ? letzter.nr : versuche.length) }), t("titel_satz"));
    const kopf = `<div class="karte-titel"><span>${titel}</span></div>`;
    if (!liste_.length) {
      return `<section class="karte anim la-kasten" id="ab-lage">${kopf}<p class="klein la-ruhig">${th(versuche.length < 2 ? "zu_wenig" : "ruhig")}</p></section>`;
    }
    const ich = liste(boss.spieler).find((s) => s.ich === true);
    const ichName = ich ? text(ich.name) : "";
    const punkte = liste_.map(({ a, satz: s }) => {
      const link = Darstellung.guideLink(a.guide);
      // Satz und Beleg als div: so zaehlt die Textpruefung sie zum Listenpunkt, gleich gebaute Punkte sind kein Doppel.
      const beleg = belegZeile(a, versuche);
      const unten = beleg || link ? `<div class="klein la-beleg">${beleg}${link ? `<span class="la-link">${link}</span>` : ""}</div>` : "";
      return `<li class="la-punkt" data-art="${esc(a.art)}"><div class="la-satz">${esc(s)}${vorlaeufigPille(a)}</div>${namenChips(a, ichName)}${unten}</li>`;
    }).join("");
    const ansage = liste_.map(({ a }) => ansageVon(a)).filter(Boolean);
    const ansageTeil = !lead ? "" : ansage.length
      ? `<div class="la-ansage"><div class="label">${Grafik.erklaert(t("ansage_titel"), t("ansage_satz"))}</div>
          <p class="la-ansage-text">${ansage.map(esc).join("<br>")}</p>
          <div class="knoepfe"><button type="button" class="knopf" data-lage="kopieren">${th("kopieren")}</button><span class="klein la-status" role="status"></span></div></div>`
      : `<p class="klein la-ruhig">${th("ansage_leer")}</p>`;
    return `<section class="karte anim la-kasten" id="ab-lage">${kopf}<ol class="la-liste">${punkte}</ol>${ansageTeil}</section>`;
  }

  /** "Ansage kopieren"; im Spiegel einer Hilfesitzung bleibt der Platz leer (die Lage ist nur fuer den Lead). */
  function verdrahten(platz, boss) {
    if (!platz) return;
    if (platz.closest(".spiegel-flaeche")) {
      platz.replaceChildren();
      return;
    }
    const knopf = platz.querySelector('[data-lage="kopieren"]');
    if (!knopf) return;
    const ansage = (aussagen(boss) || []).map(({ a }) => ansageVon(a)).filter(Boolean).join("\n");
    knopf.addEventListener("click", async () => {
      const geklappt = await Dom.kopieren(ansage);
      platz.querySelector(".la-status").textContent = t(geklappt ? "kopiert" : "fehler");
    });
  }

  return { kasten, verdrahten };
})();

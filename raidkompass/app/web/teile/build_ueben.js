/* Unterreiter "Spielen und ueben" der Build-Seite: eigene Spielsaetze aus der Build-Datei, Knopf zur Rotation im
   Browser (Snow Crows, sonst MetaBattle), Weg zum Test-Golem, Richtwert aus dem Raid (Wingman-Mitte mit Basis)
   und, falls vorhanden, der eigene beste Golem-Wert (`golem_bestwert` {dps, datum}). Alle Texte per textContent.
   - `BuildUeben.zeichnen(ziel, build)`. */

const BuildUeben = (() => {
  const { el, mit, knopf, karte } = Dom;
  const t = (s, w) => App.t(`builds_ueben.${s}`, w);
  const GOLEM = "test-golem";
  const HEILER = new Set(["quick_heal", "alac_heal"]);
  const QUELLEN = { "snowcrows.com": "snowcrows", "metabattle.com": "metabattle", "youtube.com": "video" };

  /** Welche Seite der Rotations-Link oeffnet (nur fuer die Beschriftung; Python prueft die Adresse selbst). */
  function quelle(url) {
    let host = "";
    try { host = new URL(url).hostname.replace(/^www\./, ""); } catch { host = ""; }
    return QUELLEN[host] || "andere";
  }

  /** "2026-12-01" als "01.12.2026"; andere Angaben (z. B. eine Era) bleiben, wie sie sind. */
  const datum = (wert) => Darstellung.tagOder(wert, "–");

  /** "So spielst du ihn": Saetze als Liste, darunter der Knopf zur Rotation im Browser. */
  function spielen(b) {
    const meldung = el("p", "klein bd-meldung", "");
    meldung.setAttribute("role", "status");
    const rotation = knopf(`${t(`rotation.${quelle(b.links.rotation)}`, { name: b.quelle.ersteller || "" })} ↗`, async () => {
      const r = await App.api("build_link_oeffnen", b.id, "rotation");
      meldung.textContent = r.fehler ? t("link_fehler") : "";
    });
    rotation.classList.add("bd-rotation");
    return karte(t("so_spielst_du"), mit("ol", "ch-kann bd-spielen", ...b.texte.so_spielst_du.map((s) => el("li", "", s))),
      mit("div", "knoepfe", rotation), el("p", "klein", t("browser_satz")), meldung);
  }

  /** Ueben am Golem: eigener Satz aus der Build-Datei, Weg zur Golem-Anleitung, eigener Bestwert. */
  function ueben(b) {
    const spez = b.spezialisierung;
    const golem = knopf(t("golem_knopf"), () => App.oeffnen("guides", { slug: GOLEM }), true);
    golem.classList.add("bd-golem");
    const best = b.golem_bestwert;
    const bestwert = best && Number.isFinite(Number(best.dps))
      ? t("golem_bestwert", { spez, dps: App.zahl(best.dps), datum: Darstellung.tag(best.datum) })
      : t("golem_keiner", { spez });
    return karte(t("ueben_titel"), el("p", "", b.texte.ueben), mit("div", "knoepfe", golem), el("p", "klein bd-bestwert", bestwert));
  }

  /** Richtwert mit Basis (Design-Regel "Eine Vergleichsbasis je Zahl"); Heiler ohne Richtwert. */
  function richtwert(b) {
    const r = b.richtwert;
    const inhalt = r
      ? [el("p", "", t("richtwert", { spez: b.spezialisierung, dps: App.zahl(r.mitte_raid) })),
        el("p", "klein", t("richtwert_stand", { bosse: App.zahl(r.bosse), stand: datum(r.stand) }))]
      : [el("p", "", HEILER.has(b.rolle) ? t("richtwert_heiler") : t("richtwert_fehlt"))];
    return karte(t("richtwert_titel"), ...inhalt);
  }

  /** Haengt den Unterreiter an `ziel`. */
  function zeichnen(ziel, b) {
    ziel.append(spielen(b), ueben(b), richtwert(b));
  }

  return { zeichnen };
})();

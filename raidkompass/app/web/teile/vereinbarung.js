/* Neue Gilden-Vereinbarung annehmen: Meldet der Server `vereinbarung_neu`, fragt die App einmal je Start im
   Overlay (was neu ist, ganze Vereinbarung lesen, Annehmen, Später). Bis zur Annahme hat der Verwalter keine
   Verwalter-Funktionen (Server: 403 `regeln_fehlen`); die Gilde laeuft weiter. Alles per textContent. */

const Vereinbarung = (() => {
  const { el, mit, knopf } = Dom;
  const t = (name) => App.t(`vereinbarung.${name}`);
  let beantwortet = false; // "Annehmen" oder "Später" in diesem Start: nicht wieder von selbst fragen

  /** Die aktive Gilde aus dem Zugangsstand, sonst null. */
  function aktive(stand) {
    const m = stand && stand.mitglied;
    if (!m || !Array.isArray(m.gilden)) return null;
    return m.gilden.find((g) => g.id === m.gilde) || null;
  }

  /** Ob der Schritt jetzt von selbst kommt: Server erreichbar, neue Fassung offen, in diesem Start keine Antwort. */
  function faellig(stand) {
    const g = aktive(stand);
    return Boolean(stand && stand.zugang === "ok" && g && g.vereinbarung_neu && !beantwortet);
  }

  /** Was neu ist und der Link auf den ganzen Text (auch fuer die Karte auf "Gilde verwalten"). */
  function neuTeile(regeln) {
    return [
      el("p", "zugang-text", t("text")),
      mit("ul", "zugang-schritte", ...(regeln.neu || []).map((p) => el("li", "", p))),
      mit("p", "zugang-text klein", Dom.link(t("ganz"), () => App.api("vereinbarung_oeffnen"))),
    ];
  }

  /**
   * Teile der Overlay-Karte zu den Regeln `regeln` (vom Server, mit `version` und `neu`); `fertig(zugang)` bekommt
   * nach "Annehmen" den neuen Zugang, nach "Später" null.
   */
  function teile(regeln, fertig) {
    const meldung = el("p", "zugang-meldung");
    meldung.hidden = true;
    meldung.setAttribute("role", "alert");
    const ja = knopf(t("annehmen"), async () => {
      ja.disabled = spaeter.disabled = true;
      const antwort = await App.api("gilde_regeln_annehmen", regeln.version);
      const zugang = antwort && !antwort.fehler ? await App.api("zustand", true) : null;
      ja.disabled = spaeter.disabled = false;
      if (!zugang) {
        meldung.textContent = Darstellung.fehlerText(antwort ? antwort.fehler : "unerwartet");
        meldung.hidden = false;
        return;
      }
      beantwortet = true;
      fertig(zugang);
    }, true);
    const spaeter = knopf(t("spaeter"), () => {
      beantwortet = true;
      fertig(null);
    });
    const knoepfe = mit("div", "zugang-knoepfe", ja, spaeter);
    knoepfe.dataset.fokusNeutral = "1"; // Fokus auf den Titel: Enter nimmt nichts versehentlich an
    return [...neuTeile(regeln), el("p", "zugang-text klein", t("ohne")), knoepfe, meldung];
  }

  /** Nicht von selbst fragen (z. B. wenn der Server keine neuen Punkte nennt). */
  function ueberspringen() {
    beantwortet = true;
  }

  /**
   * Karte fuer Startseite und Raid-Abend, solange die aktive Gilde unter der Mindestfassung der Vereinbarung liegt
   * (Server `vereinbarung_fehlt`): Gildenfunktionen sind dann aus, eigene Daten bleiben. Sonst null.
   */
  function fehltKarte() {
    const g = aktive(Zugang.stand());
    if (!g || g.vereinbarung_fehlt !== true) return null;
    // Der Verwalter kann es selbst loesen; Mitglieder koennen nur Bescheid sagen.
    const text = t(g.rolle === "verwalter" ? "fehlt_text_verwalter" : "fehlt_text");
    const k = mit("section", "karte anim", mit("div", "karte-titel", el("span", "", t("fehlt_titel"))), el("p", "", text));
    k.id = "vereinbarung-fehlt";
    return k;
  }

  /**
   * Ob S3 (Zeichnen, Plan uebernehmen, Zeichnungen melden) in der aktiven Gilde gilt; ohne Gilde bleibt alles auf dem
   * eigenen PC.
   */
  function s3() {
    const g = aktive(Zugang.stand());
    return !g || g.s3 === true;
  }

  return { faellig, neuTeile, teile, ueberspringen, fehltKarte, s3 };
})();

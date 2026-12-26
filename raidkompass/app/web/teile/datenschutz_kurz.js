/* Frage zum Datenschutz, einmal nach der Anmeldung ("neu") oder nach einem Update ("update"). Mit Konto zwei
   gleichwertige Knoepfe, keiner vorgewaehlt, kein Haken fuer Pflichtdaten. Die Antwort geht an Python
   (`datenschutz_antwort`). */

const DatenschutzKurz = (() => {
  const { el, mit, knopf } = Dom;
  const t = (name, werte) => App.t(`datenschutz_kurz.${name}`, werte);
  /**
   * Linkzeile "Datenschutz · Nutzungsbedingungen · Impressum"; `neu` setzt "(neu)" an die Bedingungen. Der Name des
   * Betreibers steht bewusst nur im Impressum und im Datenschutzhinweis.
   */
  function links(neu = false) {
    return mit("p", "zugang-text klein kurz-links",
      Dom.link(t("datenschutz"), () => Zugang.datenschutzZeigen()), " · ",
      Dom.link(t(neu ? "nutzung_neu" : "nutzung"), () => Zugang.nutzungZeigen()), " · ",
      Dom.link(t("impressum"), () => Zugang.impressumZeigen()));
  }

  /** Die eine Frage; `fertig(ja)` erst, wenn Python die Antwort gemerkt hat. */
  function frage(fertig) {
    const knoepfe = mit("div", "zugang-knoepfe kurz-wahl");
    const meldung = el("p", "zugang-meldung");
    meldung.hidden = true;
    meldung.setAttribute("role", "alert");
    async function antworten(ja) {
      for (const k of knoepfe.querySelectorAll("button")) k.disabled = true;
      const antwort = await App.api("datenschutz_antwort", ja);
      if (!antwort || antwort.fehler) {
        for (const k of knoepfe.querySelectorAll("button")) k.disabled = false;
        meldung.textContent = t("speichern_fehler");
        meldung.hidden = false;
        return;
      }
      fertig(ja);
    }
    knoepfe.append(knopf(t("ja"), () => antworten(true)), knopf(t("nein"), () => antworten(false)));
    const abschnitt = mit("section", "kurz-frage", el("h2", "", t("frage")), el("p", "zugang-text klein", t("frage_text")),
      el("p", "zugang-text klein", t("frage_wahl")), knoepfe, meldung);
    abschnitt.dataset.fokusNeutral = "1"; // Zugang.zeigen setzt den Fokus dann auf den Titel, nicht auf "Ja"
    return abschnitt;
  }

  /** Nur gelesen (ohne Konto): merkt sich das und geht weiter. */
  function verstanden(fertig) {
    const k = knopf(t("verstanden"), async () => {
      k.disabled = true;
      await App.api("datenschutz_antwort", null);
      fertig(null);
    }, true);
    return mit("div", "zugang-knoepfe", k);
  }

  /**
   * Teile der Karte fuer `art` ("neu" oder "update"). `mitKonto`: es gibt ein Server-Konto, also die Frage; `wartet`:
   * noch nicht freigeschaltet (Hinweis unter dem Titel).
   */
  function teile(art, { mitKonto, wartet, fertig }) {
    return [
      art === "neu" && wartet ? el("p", "zugang-text", t("wartet")) : null,
      el("p", "zugang-text", text(art, mitKonto)),
      links(art === "update"),
      mitKonto ? frage(fertig) : verstanden(fertig),
    ];
  }

  /**
   * Text unter dem Titel. Beim Update ohne Konto gibt es nichts zu loeschen und keine Frage: dort steht
   * nur, wo man es nach der Anmeldung einstellt.
   */
  function text(art, mitKonto) {
    if (art === "neu") return t("neu_text");
    return mitKonto ? `${t("update_text")} ${t("update_online")}` : t("update_ohne_konto");
  }

  function titel(art) {
    return t(art === "neu" ? "neu_titel" : "update_titel");
  }

  return { teile, titel, links };
})();

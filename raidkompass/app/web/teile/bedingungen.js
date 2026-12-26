/* Fragt einmal je Start im Overlay, ob neue Nutzungsbedingungen angenommen werden. Bis dahin nennt der Server
   keine Gilden. "Annehmen" geht nur mit dem Haken "Ich bin mindestens 18", der fuer das Konto gilt. Kennt die App
   die Fassung nicht, bringt erst ein Update sie. Texte aus de.json, per textContent. */

const Bedingungen = (() => {
  const { el, mit, knopf, karte } = Dom;
  const t = (name) => App.t(`bedingungen.${name}`);
  const NEU = ["sperre", "ende", "rechte", "aenderung", "haftung"];
  let beantwortet = false; // "Annehmen" oder "Später" in diesem Start: nicht wieder von selbst fragen

  /** Ob die Nutzungsbedingungen noch anzunehmen sind (dann sind die Gildenfunktionen aus). */
  function offen() {
    const m = (Zugang.stand() || {}).mitglied;
    return Boolean(m && m.bedingungen_offen);
  }

  /** Ob der Schritt jetzt von selbst kommt: Server erreichbar, Bedingungen offen, in diesem Start noch keine Antwort. */
  function faellig(stand) {
    return Boolean(stand && stand.zugang === "ok" && stand.mitglied && stand.mitglied.bedingungen_offen && !beantwortet);
  }

  /** Teile der Overlay-Karte; `fertig(zugang)` bekommt nach "Annehmen" den neuen Zugang, nach "Später" null. */
  function teile(fertig) {
    const meldung = el("p", "zugang-meldung");
    meldung.hidden = true;
    meldung.setAttribute("role", "alert");
    const melden = (text) => {
      meldung.textContent = text;
      meldung.hidden = false;
    };
    const haken = el("input");
    haken.type = "checkbox";
    haken.id = "bed-alter";
    const alter = el("label", "zugang-haken");
    alter.htmlFor = haken.id;
    alter.append(haken, mit("span", "", App.t("zugang.alter_haken"), el("span", "zugang-haken-grund", App.t("zugang.alter_grund"))));
    const ja = knopf(t("annehmen"), async () => {
      ja.disabled = spaeter.disabled = true;
      const antwort = await App.api("bedingungen_annehmen", haken.checked);
      ja.disabled = !haken.checked;
      spaeter.disabled = false;
      // Verlangt der Server eine neuere Fassung, als diese App zeigt, hilft nur das Update.
      if (antwort && antwort.fehler === "version_alt") return updateHolen(t("version_alt"));
      if (!antwort || antwort.fehler) return melden(Darstellung.fehlerText(antwort ? antwort.fehler : "unerwartet"));
      const m = antwort.zugang && antwort.zugang.mitglied;
      if (m && m.bedingungen_offen) return updateHolen(t("update_noetig"));
      beantwortet = true;
      return fertig(antwort.zugang);
    }, true);
    /** Sagt, warum es nur mit dem Update geht, und sucht es; gefunden steht "Update ansehen" oben in der Karte. */
    const updateHolen = (text) => {
      melden(text);
      Update.pruefen();
    };
    const spaeter = knopf(t("spaeter"), () => {
      beantwortet = true;
      fertig(null);
    });
    ja.disabled = true;
    haken.addEventListener("change", () => { ja.disabled = !haken.checked; });
    const knoepfe = mit("div", "zugang-knoepfe", ja, spaeter);
    knoepfe.dataset.fokusNeutral = "1"; // Fokus auf den Titel: Enter nimmt nichts versehentlich an
    return [
      el("p", "zugang-text", t("text")),
      mit("ul", "zugang-schritte", ...NEU.map((n) => el("li", "", t(`neu_${n}`)))),
      // Was seit der vorigen Fassung gilt: wer sie uebersprungen hat, erfaehrt es hier.
      el("p", "zugang-text klein", t("weiter")),
      el("p", "zugang-text klein", t("weiter_recht")),
      mit("p", "zugang-text klein", Dom.link(t("ganz"), () => Zugang.nutzungZeigen())),
      el("p", "zugang-text klein", t("ohne")),
      alter,
      knoepfe,
      meldung,
    ];
  }

  /** Den Schritt von Hand oeffnen (Knopf der Karte). */
  function oeffnen() {
    beantwortet = false;
    Zugang.weiter();
  }

  /** Karte fuer Startseite und Raid-Abend, solange die Bedingungen offen sind; sonst null. */
  function hinweisKarte() {
    if (!offen()) return null;
    const k = karte(t("karte_titel"), el("p", "", t("karte_text")), mit("div", "knoepfe", knopf(t("karte_knopf"), oeffnen, true)));
    k.id = "bed-karte";
    return k;
  }

  return { offen, faellig, teile, hinweisKarte };
})();

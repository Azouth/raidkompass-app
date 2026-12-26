/* Overlay ueber dem Fenster, solange die App nicht frei ist (pruefen, login, wartet, gesperrt, update_pflicht,
   keine_verbindung), plus Anzeige in der Kopfzeile. Jedes Overlay hat unten "Datenschutz", denn der Hinweis muss
   vor dem ersten Login lesbar sein. Die Huelle ist waehrenddessen `inert`. Texte vom Server nur per textContent,
   nie als HTML. */

const Zugang = (() => {
  const FREI = ["ok", "offline"];
  let overlay = null;
  // Schluessel des Stands, fuer den das Overlay zuletzt gezeichnet wurde. Login und Pruefcode lassen ihn
  // stehen: so ueberzeichnet der naechste Puls eine Meldung im Login-Overlay nicht.
  let gezeichnet = null;
  let login = null; // laufende Anmeldung: {zeitgeber, uhr}
  let huelle = null; // Start der Huelle (Promise), sobald der Zugang einmal frei war
  let huelleStarten = null;
  let beiStand = null; // Haken der App fuer jeden gueltigen Stand (z. B. Rolle -> Reiter Leitstand)
  let letzterStand = null; // fuer "Zurueck" aus dem Datenschutzhinweis und den Altershaken
  let rahmen = null; // Assistent: ergaenzt jede Overlay-Karte um Schrittanzeige und "Zurueck"
  // Zustaende, in denen der Assistent laufen darf; gesperrt und Pflicht-Update gehen immer vor.
  const ASSISTENT_BEI = ["login", "wartet", "ok", "offline"];
  // Kein Hinweis auf ein freiwilliges Update: die Sperre loest es nicht, das Pflicht-Update zeigt es schon selbst.
  const OHNE_ANGEBOT = ["gesperrt", "update_pflicht"];
  // "Verbindung wird geprueft": seit wann, und nach wie vielen Sekunden der Knopf "Erneut versuchen" erscheint
  // (app.json zugang.knopf_nach_s). Ohne Knopf hing die Karte dauerhaft.
  let pruefenSeit = null;
  let pruefenUhr = null;
  let knopfNachS = 20;
  const { el, mit, knopf } = Dom;

  /** Restzeit bis `iso` als "11 Std." oder "40 Min." (eine Uhrzeit wie "03:58" las sich wie heute frueh). */
  function restzeit(iso) {
    const minuten = Math.max(0, Math.floor((new Date(iso) - Date.now()) / 60000));
    return minuten >= 60
      ? App.t("zugang.dauer_std", { n: Math.floor(minuten / 60) })
      : App.t("zugang.dauer_min", { n: minuten });
  }

  function schluessel(stand) {
    const name = (stand.mitglied && stand.mitglied.name) || "";
    const sperre = JSON.stringify(stand.sperre || null);
    return [stand.zugang, stand.grund, stand.login_grund, name, stand.kulanz_stunden, stand.download_url, sperre].join("|");
  }

  /* ---------- Overlay ---------- */

  /** Overlay-Karte mit Titel und Teilen; `mitDatenschutz`: Knopf "Datenschutz" in der Fusszeile. */
  function zeigen(titel, teile, mitDatenschutz = true) {
    if (!overlay) {
      overlay = el("div", "zugang-overlay");
      overlay.setAttribute("role", "dialog");
      overlay.setAttribute("aria-modal", "true");
      overlay.setAttribute("aria-labelledby", "zugang-titel");
      document.body.appendChild(overlay);
    }
    const karte = el("div", "zugang-karte");
    const marke = el("div", "zugang-marke");
    marke.append(Dom.logo(28), el("span", "", App.t("zugang.marke")));
    const h = el("h1", "", titel);
    h.id = "zugang-titel";
    const fuss = el("div", "zugang-fuss");
    if (mitDatenschutz && !einschub) fuss.append(knopf(App.t("datenschutz.knopf"), datenschutzZeigen));
    karte.append(marke, h, ...teile.filter(Boolean), fuss);
    // Das Update-Angebot ist eine eigene Karte wie das Pflicht-Update, ohne Schrittanzeige des Assistenten.
    if (rahmen && einschub !== "update") rahmen(karte);
    overlay.replaceChildren(karte);
    overlay.hidden = false;
    const huelle = document.querySelector(".huelle");
    if (huelle) huelle.inert = true;
    // Enter fuehrt im Assistenten weiter, nie in den Datenschutz oder eine Installation. Bei einer Wahl ohne Vorgabe
    // (`data-fokus-neutral`) liegt der Fokus auf dem Titel, damit keine Antwort vorgewaehlt ist.
    const neutral = karte.querySelector("[data-fokus-neutral]") !== null;
    if (neutral) h.tabIndex = -1; // ein h1 ist sonst nicht fokussierbar
    const erster = neutral ? h : karte.querySelector(".assistent-weiter:not(:disabled)") || karte.querySelector("button");
    // Ohne preventScroll rollt ein Knopf weiter unten den Text darueber aus dem Bild.
    if (erster) erster.focus({ preventScroll: true });
    // Erst nach dem Fokus: Enter soll weiter zum naechsten Schritt fuehren, nicht ins Update.
    const zustand = letzterStand && letzterStand.zugang;
    if (!einschub && !OHNE_ANGEBOT.includes(zustand)) h.before(Update.angebot());
  }

  function schliessen() {
    if (overlay) overlay.hidden = true;
    const huelle = document.querySelector(".huelle");
    if (huelle) huelle.inert = false;
    gezeichnet = null;
  }

  function offen() {
    return overlay !== null && !overlay.hidden;
  }

  /* ---------- Einschub: Datenschutzhinweis oder Update-Angebot ueber dem aktuellen Zustand ---------- */

  // "datenschutz" (Text vor dem ersten Login) oder "update" (freiwilliges Update); "Zurueck" fuehrt zum Zustand.
  let einschub = null;

  /** Zurueck aus dem Einschub: der Schritt des Assistenten oder der aktuelle Zustand. */
  function einschubZurueck() {
    einschub = null;
    gezeichnet = null;
    if (Assistent.aktiv()) Assistent.zeichnen();
    else if (!letzterStand) loginZeigen(null);
    else aktualisieren(letzterStand);
  }

  /** Freiwilliges Update im Overlay (Knopf im Hinweis oben in der Karte). */
  function updateZeigen() {
    loginBeenden();
    einschub = "update";
    Update.angebotZeigen(zeigen, einschubZurueck);
  }

  /** Steht gerade ein Update im Overlay (Pflicht oder Angebot)? Dann sucht update.js nicht neu. */
  function zeigtUpdate() {
    return offen() && (einschub === "update" || Boolean(letzterStand && letzterStand.zugang === "update_pflicht"));
  }

  const TITEL = { datenschutz: "datenschutz.titel", nutzung: "datenschutz_kurz.nutzung", impressum: "datenschutz.impressum" };

  /** Ganzer Text im Overlay: `datei` "datenschutz" (Hinweis), "nutzung" (Nutzungsbedingungen) oder "impressum". */
  async function textZeigen(datei) {
    loginBeenden();
    einschub = "datenschutz";
    const text = el("div", "zugang-datenschutz");
    text.tabIndex = 0;
    const scrollen = el("p", "zugang-hinweis", App.t("datenschutz.scrollen"));
    scrollen.hidden = true; // erst sichtbar, wenn der Text wirklich laenger ist als der Platz
    zeigen(App.t(TITEL[datei]), [text, scrollen, el("div", "zugang-knoepfe")]);
    const imAssistent = Assistent.aktiv();
    overlay.querySelector(".zugang-knoepfe").append(knopf(App.t(imAssistent ? "assistent.zurueck" : "datenschutz.zurueck"), einschubZurueck, true));
    if (datei === "impressum") await Datenschutz.impressum(text);
    else await Datenschutz.zeichnen(text, datei);
    scrollen.hidden = text.scrollHeight <= text.clientHeight + 1;
  }

  const datenschutzZeigen = () => textZeigen("datenschutz");
  const nutzungZeigen = () => textZeigen("nutzung");
  const impressumZeigen = () => textZeigen("impressum");

  /* ---------- Zustaende ---------- */

  async function erneutPruefen(knopfEl) {
    const vorher = gezeichnet;
    if (knopfEl) knopfEl.disabled = true;
    const stand = await App.api("zustand", true);
    if (!stand || stand.fehler) {
      // Die Pruefung selbst ist gescheitert: Knopf wieder frei, der Hintergrund versucht es weiter.
      if (knopfEl) knopfEl.disabled = false;
      const knoepfe = overlay.querySelector(".zugang-knoepfe");
      if (knoepfe && !overlay.querySelector(".zugang-fehlschlag")) knoepfe.before(el("p", "zugang-text klein zugang-fehlschlag", App.t("zugang.pruefen_fehler")));
      return;
    }
    gezeichnet = null;
    aktualisieren(stand);
    // Ohne Rueckmeldung wirkte der Knopf kaputt, wenn sich am Zustand nichts geaendert hat.
    if (gezeichnet === vorher && !overlay.hidden) {
      const zeit = App.datum(new Date(), { hour: "2-digit", minute: "2-digit" });
      overlay.querySelector(".zugang-knoepfe").before(el("p", "zugang-text klein", App.t("zugang.geprueft", { zeit })));
    }
  }

  async function abmelden() {
    const antwort = await App.api("abmelden");
    gezeichnet = null;
    aktualisieren(antwort.zugang || (await App.api("zustand", true)));
  }

  function zeichnen(stand) {
    const z = stand.zugang;
    const pruefKnopf = (text) => {
      const k = knopf(text, () => erneutPruefen(k), true);
      return k;
    };
    if (z === "pruefen") {
      zeigen(App.t("zugang.pruefen_titel"), [el("p", "zugang-text", App.t("zugang.pruefen_text")), el("div", "zugang-lader")]);
      if (pruefenSeit === null) pruefenSeit = Date.now();
      clearTimeout(pruefenUhr);
      const rest = knopfNachS * 1000 - (Date.now() - pruefenSeit);
      // Sofort statt per Zeitgeber, wenn die Frist schon um ist: "Erneut versuchen" setzt seine Meldung
      // direkt danach vor die Knoepfe.
      if (rest <= 0) pruefenKnopfZeigen();
      else pruefenUhr = setTimeout(pruefenKnopfZeigen, rest);
    } else if (z === "login") {
      loginZeigen(null);
    } else if (z === "wartet") {
      const name = stand.mitglied && stand.mitglied.name ? stand.mitglied.name : "-";
      // Wer freischaltet: mit Gildenfunktionen die Gildenleitung, ohne sie nur der Betreiber (die Verwaltung der
      // Gilde antwortet dann nicht, `gilden_verwaltung._an`).
      const wer = stand.mitglied && stand.mitglied.gilden_an ? "zugang.wartet_gilde" : "zugang.wartet_betreiber";
      zeigen(App.t("zugang.wartet_titel"), [
        el("p", "zugang-text", App.t("zugang.wartet_text", { name })),
        el("p", "zugang-text", App.t(wer)),
        el("p", "zugang-text klein", App.t("zugang.wartet_auto")),
        el("div", "zugang-knoepfe", null),
      ]);
      overlay.querySelector(".zugang-knoepfe").append(
        pruefKnopf(App.t("zugang.erneut_pruefen")),
        knopf(App.t("zugang.anderes_konto"), abmelden),
      );
    } else if (z === "gesperrt") {
      zeigen(App.t("zugang.gesperrt_titel"), [...sperreTeile(stand.sperre || {}), el("div", "zugang-knoepfe")]);
      // Mit demselben Konto aendert sich meist nichts; der naheliegende Weg ist ein anderes Konto.
      const pruefen = knopf(App.t("zugang.erneut_pruefen"), () => erneutPruefen(pruefen));
      overlay.querySelector(".zugang-knoepfe").append(knopf(App.t("zugang.anderes_konto"), abmelden, true), pruefen);
    } else if (z === "update_pflicht") {
      Update.pflichtZeigen(zeigen, stand); // update.js: dasselbe Fenster wie das freiwillige Update
    } else {
      const grund = ["nie", "uhr", "kulanz_vorbei"].includes(stand.grund) ? stand.grund : "unbekannt";
      const stunden = stand.kulanz_stunden ?? 12;
      zeigen(App.t("zugang.keine_titel"), [el("p", "zugang-text", App.t(`zugang.keine_${grund}`, { stunden })), el("div", "zugang-knoepfe")]);
      overlay.querySelector(".zugang-knoepfe").append(pruefKnopf(App.t("zugang.erneut_versuchen")));
    }
  }

  /** Dauert "Verbindung wird geprueft" zu lange: Hinweis und Knopf "Erneut versuchen" unter den Ladekreis. */
  function pruefenKnopfZeigen() {
    if (!offen() || !letzterStand || letzterStand.zugang !== "pruefen" || overlay.querySelector(".zugang-knoepfe")) return;
    const knoepfe = el("div", "zugang-knoepfe");
    const k = knopf(App.t("zugang.erneut_versuchen"), () => erneutPruefen(k), true);
    knoepfe.append(k);
    overlay.querySelector(".zugang-lader").after(el("p", "zugang-text klein", App.t("zugang.pruefen_dauert")), knoepfe);
  }

  /** Zeile "Beschriftung: Wert" im Sperrfenster; der Wert (z. B. der Grund vom Betreiber) nur als Text. */
  function fakt(schluessel, wert) {
    return mit("p", "", el("strong", "", `${App.t(schluessel)}: `), wert);
  }

  /**
   * Inhalt des Sperrfensters: wer gesperrt hat, beim Konto Grund, Ende und Widerspruchsweg, bei der Gilde die
   * Hoechstdauer (ohne Grund). `sperre` kommt aus `sperre_lesen` in zugang.py.
   */
  function sperreTeile(sperre) {
    const email = sperre.kontakt || "";
    if (sperre.art === "gilde") {
      return [
        el("p", "zugang-text", App.t("zugang.sperre_gilde")),
        sperre.bis ? mit("div", "zugang-meldung zugang-sperre-fakten",
          fakt("zugang.sperre_ende", App.t("zugang.sperre_hoechstens", { datum: Darstellung.tag(sperre.bis) }))) : null,
        el("p", "zugang-text klein", App.t("zugang.sperre_gilde_weiter")),
      ];
    }
    // Weg zum Widerspruch bei jeder Entscheidung des Betreibers (DSA Art. 17 und 20).
    const widerspruch = el("p", "zugang-text klein", App.t("zugang.widerspruch", { email }));
    if (sperre.art !== "konto") return [el("p", "zugang-text", App.t("zugang.gesperrt_text")), widerspruch];
    const ende = sperre.bis ? Darstellung.datum(sperre.bis, true) : App.t("zugang.sperre_ohne_ende");
    return [
      el("p", "zugang-text", App.t("zugang.sperre_konto")),
      mit("div", "zugang-meldung zugang-sperre-fakten",
        sperre.grund ? fakt("zugang.sperre_grund", sperre.grund) : null, fakt("zugang.sperre_ende", ende)),
      widerspruch,
    ];
  }

  /* ---------- Anmeldung mit Pruefcode ---------- */

  function loginBeenden() {
    if (login) {
      clearInterval(login.zeitgeber);
      clearInterval(login.uhr);
    }
    login = null;
  }

  /**
   * Haken "mindestens 18" (je Anmeldevorgang); schaltet den Anmeldeknopf frei. Der Grund steht klein darunter, wie in
   * Datenschutzhinweis und Nutzungsbedingungen.
   */
  function alterHaken(start) {
    if (letzterStand && letzterStand.alter_bestaetigt) return null;
    const haken = el("input");
    haken.type = "checkbox";
    haken.id = "zugang-alter";
    const label = el("label", "zugang-haken");
    label.htmlFor = haken.id;
    label.append(haken, mit("span", "", App.t("zugang.alter_haken"), el("span", "zugang-haken-grund", App.t("zugang.alter_grund"))));
    start.disabled = true;
    haken.addEventListener("change", () => { start.disabled = !haken.checked; });
    return label;
  }

  /**
   * Datenschutz bei der Anmeldung: ein Satz direkt am Knopf (die Anmeldung gilt als Annahme der Nutzungsbedingungen)
   * und die Links zu beiden Texten.
   */
  function datenSatz() {
    return [el("p", "zugang-text klein", `${App.t("zugang.login_satz")} ${App.t("zugang.login_bedingungen")}`), DatenschutzKurz.links()];
  }

  /**
   * Login-Overlay; `sperre` (aus `login_pruefen`): das eben benutzte Konto ist gesperrt, das Fenster nennt Grund und
   * Ende, der Weg ist ein anderes Konto.
   */
  function loginZeigen(meldung, sperre = null) {
    const gesperrt = Boolean(sperre);
    loginBeenden();
    // Nach abgelaufener Discord-Bestaetigung oder neuer Gilde als Verwalter braucht, wer die App schon nutzt, den
    // Grund der neuen Anmeldung statt "Willkommen". Aus dem Stand statt als Parameter, damit es nach einem
    // Fehlversuch so bleibt.
    const grund = gesperrt ? null : letzterStand?.login_grund;
    const erneut = grund === "discord_pruefen" || grund === "verwalter";
    const hinweis = meldung ? el("p", "zugang-meldung", meldung) : null;
    if (hinweis) hinweis.setAttribute("role", "alert");
    const start = knopf(App.t(gesperrt ? "zugang.anderes_konto" : "zugang.login_knopf"), () => loginStarten(start), true);
    const haken = alterHaken(start);
    const titel = gesperrt ? "zugang.gesperrt_konto_titel" : erneut ? "zugang.erneut_titel" : "zugang.login_titel";
    zeigen(App.t(titel), [
      // Freischaltung als eigener Schluessel: aendert sich der Weg (Rolle im Discord statt Admin), dann nur dort. Bei
      // Anmeldung ohne Gilde ist keine Freischaltung noetig, das sagt der zweite Satz statt "ein Admin".
      ...(gesperrt ? sperreTeile(sperre) : [el("p", "zugang-text", erneut ? App.t(grund === "verwalter" ? "zugang.login_verwalter" : "zugang.login_pruefen")
        : `${App.t("zugang.login_text")} ${App.t(letzterStand?.ohne_gilde_offen ? "zugang.ohne_gilde" : "zugang.freischaltung")}`)]),
      gesperrt || erneut ? null : el("p", "zugang-text klein", App.t("zugang.ohne_discord")),
      hinweis,
      haken,
      start,
      ...(gesperrt ? [] : datenSatz()),
      el("p", "zugang-text klein", App.t("zugang.login_hinweis")),
    ], gesperrt); // die Links stehen schon am Knopf; nur ohne sie bleibt "Datenschutz" in der Fusszeile
    if (haken) {
      // Warum der Knopf gesperrt ist, steht direkt unter dem Haken, der ihn freigibt. Ueber der Fusszeile
      // des Assistenten kostete die Zeile Platz im Inhalt und schnitt dort einen Knopf halb ab.
      const sperre = el("p", "zugang-sperre", App.t("zugang.erst_haken"));
      haken.after(sperre);
      const eingabe = haken.querySelector("input");
      eingabe.addEventListener("change", () => { sperre.hidden = eingabe.checked; });
      // Der Fokus soll zuerst auf den Haken, nicht auf den (noch gesperrten) Knopf.
      eingabe.focus();
    }
  }

  async function loginStarten(knopfEl) {
    knopfEl.disabled = true;
    // Der Knopf ist erst nach dem Haken frei (oder der Haken gilt schon fuer diesen Versuch).
    await App.api("alter_bestaetigen", true);
    const start = await App.api("login_starten");
    // Der Haken gehoert zu diesem einen Versuch: "Neu starten" oder ein abgelaufener Code fragt ihn neu.
    if (letzterStand) letzterStand.alter_bestaetigt = false;
    if (start.fehler) {
      const text = App.t(`fehler.${start.fehler}`);
      loginZeigen(text.startsWith("fehler.") ? App.t("fehler.nicht_erreichbar") : text);
      return;
    }
    codeZeigen(start);
  }

  function codeZeigen(start) {
    const bis = Date.now() + start.gueltig_s * 1000;
    const rest = el("p", "zugang-text klein");
    const schritte = el("ol", "zugang-schritte");
    for (const n of [1, 2, 3]) schritte.appendChild(el("li", "", App.t(`zugang.code_schritt_${n}`)));
    const code = el("div", "zugang-code mono", start.pruefcode);
    code.setAttribute("aria-label", App.t("zugang.code_vorlesen", { code: start.pruefcode.split("").join(" ") }));
    const warten = el("p", "zugang-warten", App.t("zugang.code_wartet"));
    warten.setAttribute("aria-live", "polite");
    zeigen(App.t("zugang.code_titel"), [
      el("p", "zugang-text", App.t("zugang.code_text")),
      code,
      schritte,
      el("p", "zugang-warnung", App.t("zugang.code_warnung")),
      warten,
      rest,
      el("div", "zugang-knoepfe"),
    ], false); // Datenschutz hier nicht: Lesen wuerde die laufende Anmeldung unbemerkt abbrechen

    overlay.querySelector(".zugang-knoepfe").append(
      knopf(App.t("zugang.neu_starten"), () => loginZeigen(null)),
    );
    const uhrStellen = () => {
      const s = Math.max(0, Math.round((bis - Date.now()) / 1000));
      rest.textContent = App.t("zugang.code_gueltig", { zeit: `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}` });
    };
    uhrStellen();
    login = {
      uhr: setInterval(uhrStellen, 1000),
      zeitgeber: setInterval(async () => {
        const antwort = await App.api("login_pruefen");
        if (!login || antwort.status === "wartet") return;
        if (antwort.status === "ok") {
          loginBeenden();
          gezeichnet = null;
          aktualisieren(antwort.zugang);
        } else if (antwort.status === "abgelehnt" && antwort.grund === "gesperrt") {
          loginZeigen(null, antwort.sperre || {});
        } else if (antwort.status === "abgelehnt") {
          const grund = ["kein_mitglied", "ohne_gilde_zu"].includes(antwort.grund) ? antwort.grund : "sonst";
          loginZeigen(App.t(`zugang.abgelehnt_${grund}`));
        } else {
          loginZeigen(App.t("zugang.abgelaufen"));
        }
      }, Math.max(1, start.intervall_s) * 1000),
    };
  }

  /* ---------- Kopfzeile: Live, offline, Name ---------- */

  function kopf(stand, live) {
    const rechts = document.querySelector(".kopf .rechts");
    if (!rechts) return;
    let bereich = document.getElementById("kopf-zugang");
    if (!bereich) {
      bereich = el("div", "kopf-zugang");
      bereich.id = "kopf-zugang";
      rechts.appendChild(bereich);
    }
    const an = Boolean(live && live.verbunden);
    const offline = stand.zugang === "offline" && stand.offline_bis ? restzeit(stand.offline_bis) : null;
    const gilden = (stand.mitglied && Array.isArray(stand.mitglied.gilden)) ? stand.mitglied.gilden : [];
    const gildenMerkmal = gilden.map((g) => `${g.id}:${g.name}`).join(",") + `@${stand.mitglied && stand.mitglied.gilde}`;
    const glocke = stand.mitglied && stand.mit_server && FREI.includes(stand.zugang);
    Glocke.zahl(Number(stand.mitglied && stand.mitglied.glocke) || 0); // ohne Neubau: eine offene Liste bleibt offen
    const gestoert = Boolean(stand.discord_gestoert);
    const merkmal = [stand.zugang, offline, an, stand.mit_server, stand.mitglied && stand.mitglied.name, gildenMerkmal, glocke, gestoert].join("|");
    // Der Puls kommt oft; ein Neubau bei gleichem Inhalt wuerde eine offene Erklaerung schliessen.
    if (bereich.dataset.merkmal === merkmal) return;
    bereich.dataset.merkmal = merkmal;
    const teile = [];
    if (offline) {
      const pill = el("span", "pill gelb");
      // Eigener, fester Text aus de.json (kein Server-Text): App.begriff liefert das "?" samt Erklaerung.
      pill.innerHTML = App.begriff("offline", App.t("zugang.offline_pill", { dauer: offline }), true, true);
      teile.push(pill);
    } else if (stand.mit_server && stand.zugang === "ok") {
      const status = el("span", `live-status ${an ? "an" : "aus"}`);
      status.append(el("span", "live-punkt"), el("span", "", App.t(an ? "zugang.live_an" : "zugang.live_aus")));
      status.title = App.t(an ? "zugang.live_tipp_an" : "zugang.live_tipp_aus");
      teile.push(status);
    }
    if (gestoert) {
      // Discord bestaetigt die Gilde gerade nicht; fester Text samt Erklaerung ("?").
      const pill = el("span", "pill gelb");
      pill.id = "kopf-discord-gestoert";
      pill.innerHTML = App.begriff("discord_gestoert", null, true, true);
      teile.push(pill);
    }
    if (gilden.length > 1 && FREI.includes(stand.zugang)) teile.push(gildenWahl(stand.mitglied));
    if (glocke) teile.push(Glocke.element()); // Glocke mit den ungelesenen Eintraegen
    if (stand.mitglied && stand.mitglied.name) {
      const name = el("span", "pill akzent", stand.mitglied.name);
      name.title = App.t("zugang.mitglied_tipp", { name: stand.mitglied.name });
      teile.push(name);
    }
    bereich.replaceChildren(...teile);
  }

  /** Auswahl der aktiven Gilde in der Kopfzeile; ein Wechsel laedt die offene Seite mit den Daten der neuen Gilde. */
  function gildenWahl(m) {
    const wahl = el("select", "kopf-gilde");
    wahl.id = "kopf-gilde";
    wahl.title = App.t("zugang.gilde_tipp");
    for (const g of m.gilden) {
      const option = el("option", "", g.name);
      option.value = String(g.id);
      wahl.appendChild(option);
    }
    wahl.value = String(m.gilde);
    wahl.addEventListener("change", async () => {
      wahl.disabled = true;
      const antwort = await App.api("gilde_waehlen", Number(wahl.value));
      wahl.disabled = false;
      if (!antwort || antwort.fehler) {
        wahl.value = String(m.gilde);
        Hilfe.meldung(App.t(antwort && antwort.fehler === "abend_laeuft" ? "fehler.abend_laeuft" : "zugang.gilde_fehler"));
        return;
      }
      aktualisieren(antwort.zugang);
      // Gleiche Seite mit gleichen Parametern (z. B. derselbe Guide), jetzt mit den Daten der neuen Gilde.
      App.aktualisieren();
    });
    const label = el("label", "kopf-gilde-label", App.t("zugang.gilde_label"));
    label.htmlFor = wahl.id;
    return mit("span", "kopf-gilde-wahl", label, wahl);
  }

  /* ---------- Steuerung ---------- */

  /** Neuer Stand (aus zustand() oder puls()); `live` = {verbunden} aus dem Puls. */
  function aktualisieren(stand, live = null) {
    if (!stand || stand.fehler) return;
    letzterStand = stand;
    if (stand.zugang !== "pruefen") {
      pruefenSeit = null;
      clearTimeout(pruefenUhr);
    }
    if (beiStand) beiStand(stand);
    kopf(stand, live);
    // Das Update-Angebot bleibt bis "Zurueck" stehen: ein neuer Stand wuerde es sonst mitten im Laden wegzeichnen.
    if (einschub === "update") return;
    if (Assistent.aktiv()) {
      if (ASSISTENT_BEI.includes(stand.zugang)) {
        if (!einschub) Assistent.stand(stand);
        return;
      }
      Assistent.abbrechen(); // gesperrt, Pflicht-Update, keine Verbindung: das Overlay dazu geht vor
      gezeichnet = null;
    } else if (!stand.assistent_fertig && ASSISTENT_BEI.includes(stand.zugang) && !login && !einschub) {
      Assistent.starten(stand);
      return;
    }
    if (stand.datenschutz_kurz && ASSISTENT_BEI.includes(stand.zugang) && !login && !einschub) {
      kurzZeigen(stand);
      return;
    }
    if (Bedingungen.faellig(stand) && !login && !einschub) {
      bedingungenZeigen();
      return;
    }
    if (FreiwilligNeu.faellig(stand) && !login && !einschub) {
      freiwilligNeuZeigen();
      return;
    }
    if (Vereinbarung.faellig(stand) && !login && !einschub) {
      vereinbarungZeigen();
      return;
    }
    if (FREI.includes(stand.zugang)) {
      loginBeenden();
      einschub = null;
      if (offen()) schliessen();
      if (!huelle) huelle = Promise.resolve(huelleStarten());
      return;
    }
    // Laufende Anmeldung oder offener Datenschutzhinweis: ihr Overlay nicht ueberzeichnen.
    if (login || einschub) return;
    if (gezeichnet !== schluessel(stand)) {
      zeichnen(stand);
      gezeichnet = schluessel(stand);
    }
  }

  /** "Datenschutz verbessert" fuer Bestehende, einmal; danach geht es mit dem Zustand weiter wie sonst. */
  function kurzZeigen(stand) {
    if (gezeichnet === "kurz") return; // der Puls soll eine angefangene Antwort nicht ueberzeichnen
    gezeichnet = "kurz";
    const mitKonto = Boolean(stand.mit_server && stand.mitglied);
    const fertig = () => {
      if (letzterStand) letzterStand.datenschutz_kurz = null;
      gezeichnet = null;
      aktualisieren(letzterStand);
    };
    zeigen(DatenschutzKurz.titel("update"), DatenschutzKurz.teile("update", { mitKonto, wartet: false, fertig }), false);
  }

  /**
   * Neue Nutzungsbedingungen: eigener Schritt mit "Annehmen" und "Später". Nach der Annahme gilt der neue Zugang (mit
   * Gilden); laeuft die Huelle schon, zeichnet sie die offene Seite neu.
   */
  function bedingungenZeigen() {
    if (gezeichnet === "bedingungen") return; // der Puls soll eine angefangene Antwort nicht ueberzeichnen
    gezeichnet = "bedingungen";
    zeigen(App.t("bedingungen.titel"), Bedingungen.teile((neu) => {
      const lief = huelle !== null;
      gezeichnet = null;
      aktualisieren(neu || letzterStand);
      if (neu && lief) App.aktualisieren();
    }), false);
  }

  /** "Mehr Infos" mit altem Text eingeschaltet: einmal neu fragen (teile/freiwillig_neu.js). */
  function freiwilligNeuZeigen() {
    if (gezeichnet === "freiwillig_neu") return; // der Puls soll eine angefangene Antwort nicht ueberzeichnen
    gezeichnet = "freiwillig_neu";
    zeigen(App.t("freiwillig_neu.titel"), FreiwilligNeu.teile((neu) => {
      const lief = huelle !== null;
      gezeichnet = null;
      aktualisieren(neu || letzterStand);
      if (lief) App.aktualisieren();
    }), false);
  }

  /** "Neue Gilden-Vereinbarung" fuer Verwalter (teile/vereinbarung.js); die Punkte kommen vom Server. */
  async function vereinbarungZeigen() {
    if (gezeichnet === "vereinbarung") return; // der Puls soll eine angefangene Antwort nicht ueberzeichnen
    gezeichnet = "vereinbarung";
    const regeln = await App.api("gilde_regeln");
    if (gezeichnet !== "vereinbarung") return; // inzwischen zeigt das Overlay etwas anderes
    const weiter = (neu) => {
      const lief = huelle !== null;
      gezeichnet = null;
      aktualisieren(neu || letzterStand);
      if (neu && lief) App.aktualisieren();
    };
    if (!regeln || regeln.fehler || !regeln.offen || !(regeln.neu || []).length) {
      Vereinbarung.ueberspringen(); // nichts Neues zu zeigen: "Gilde verwalten" fragt wie bisher
      return weiter(null);
    }
    zeigen(App.t("vereinbarung.titel"), Vereinbarung.teile(regeln, weiter), false);
  }

  /**
   * Zeigt "Pruefen", fragt den Zugang und startet die Huelle (`start`), sobald er frei ist.
   * `haken(stand)` laeuft bei jedem gueltigen Stand, vor dem Start der Huelle.
   */
  async function starten(start, haken = null) {
    huelleStarten = start;
    beiStand = haken;
    // Tastenkuerzel der Huelle sind gesperrt, solange ein Overlay offen ist (Buttons gehen weiter).
    document.addEventListener("keydown", (e) => { if (offen()) e.stopImmediatePropagation(); }, true);
    aktualisieren({ zugang: "pruefen" });
    aktualisieren(await App.api("zustand"));
  }

  /** Werte aus `app_info().anzeige`: nach wie vielen Sekunden "Erneut versuchen" erscheint. */
  function einstellen(anzeige) {
    if (anzeige && Number(anzeige.zugang_knopf_nach_s) > 0) knopfNachS = Number(anzeige.zugang_knopf_nach_s);
  }

  /** Rahmen fuer jede Overlay-Karte setzen (Assistent) oder mit null entfernen. */
  function rahmenSetzen(fn) {
    rahmen = fn;
  }

  /**
   * Nach dem Assistenten den Zustand neu zeichnen (Overlay oder App). Das Ergebnis erfuellt sich, wenn die Huelle
   * ihre erste Seite geoeffnet hat; wer danach selbst eine Seite oeffnet, wird nicht mehr ueberzeichnet.
   */
  function weiter() {
    gezeichnet = null;
    if (letzterStand) aktualisieren(letzterStand);
    return huelle || Promise.resolve();
  }

  /** Die aktive Gilde aus dem letzten Stand (`/v1/hello`: Name, Rolle, Pausen) oder null. */
  function aktiveGilde() {
    const m = letzterStand && letzterStand.mitglied;
    return m && Array.isArray(m.gilden) ? m.gilden.find((g) => g.id === m.gilde) || null : null;
  }

  return {
    starten, einstellen, aktualisieren, datenschutzZeigen, nutzungZeigen, impressumZeigen, zeigen, loginZeigen, rahmenSetzen, weiter, offen,
    updateZeigen, zeigtUpdate, aktiveGilde,
    loginAbbrechen: loginBeenden,
    stand: () => letzterStand,
  };
})();

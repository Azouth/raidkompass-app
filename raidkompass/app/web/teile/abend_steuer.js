/* Start und Ende des eigenen Raid-Abends. Daten und Aktionen nur ueber die Bruecke; die Rolle prueft Python. Der
   Start schickt keinen Plan: Notizen gehen nur mit "An Gruppe senden" hinaus. Fremdes geht als Text in den DOM.
   Zeichnet zuerst den letzten Stand, damit Auffrischen nicht flackert. */

const AbendSteuer = (() => {
  const t = (schluessel, werte) => App.t(`abend_steuer.${schluessel}`, werte);

  // Letzter Stand ueber Auffrischen hinweg. `kuerzel_leer`: der Abend lief ohne bekanntes Konto an. `frage`: Nummer
  // des Abends mit offener Rueckfrage "Beenden?". `platz`: Ziel der Antworten, auch nach Neuaufbau der Seite.
  const merk = {
    stand: null, alt: false, kuerzel: false, leer: false, beendet: false, geholt: false, gezeichnet: "", leiste: null,
    frage: null, platz: null,
  };

  const zahl = (x) => (Number.isInteger(x) && x >= 0 ? x : 0);

  /** Uhrzeit "19:02" in Ortszeit aus einem UTC-Text; ohne gueltigen Text "–". */
  function uhrzeit(utc) {
    // Das Format ist fest; Date() las sonst auch Text wie "0" als Datum.
    const d = new Date(typeof utc === "string" && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/.test(utc) ? utc : "");
    return Number.isNaN(d.getTime()) ? "–" : App.datum(d, { hour: "2-digit", minute: "2-digit" });
  }

  /** Text zu einem Fehlercode: eigener Text, sonst der allgemeine (`fehler.<code>`). */
  function fehlerText(code) {
    const eigener = t(`fehler.${code}`);
    return eigener === `abend_steuer.fehler.${code}` ? Darstellung.fehlerText(code) : eigener;
  }

  function el(tag, klasse, text) {
    const e = document.createElement(tag);
    if (klasse) e.className = klasse;
    if (text !== undefined) e.textContent = text;
    return e;
  }

  function knopf(text, klasse, beiKlick) {
    const k = el("button", `knopf${klasse ? ` ${klasse}` : ""}`, text);
    k.type = "button";
    k.addEventListener("click", beiKlick);
    return k;
  }

  /** Meldungszeile, vom Screenreader gelesen. */
  const meldung = () => {
    const m = el("p", "klein");
    m.setAttribute("role", "status");
    return m;
  };

  function startAnsicht(karte) {
    const rueck = meldung();
    const haken = document.createElement("input");
    haken.type = "checkbox";
    haken.id = "abend-kuerzel";
    haken.checked = merk.kuerzel;
    haken.addEventListener("change", () => {
      merk.kuerzel = haken.checked;
      App.api("abend_kuerzel_merken", haken.checked);
    });
    const label = el("label", "zugang-haken");
    label.htmlFor = haken.id;
    label.append(haken, el("span", "", t("kuerzel")));
    // Das "?" steht neben dem Label, nicht darin: ein Klick im Label schaltet sonst auch den Haken und schliesst die
    // Erklaerung gleich wieder.
    const zeile = el("div", "ab-haken-zeile");
    zeile.append(label, App.erklaeren(el("span", "frage", "?"), t("kuerzel"), t("kuerzel_was")));
    const starten = knopf(t("start"), "akzent", async () => {
      starten.disabled = true;
      const antwort = await App.api("abend_starten", haken.checked);
      if (antwort.abend) {
        merk.stand = antwort.abend;
        merk.beendet = false;
        merk.leer = antwort.kuerzel_leer === true;
        zeichnen();
        return;
      }
      starten.disabled = false;
      rueck.textContent = fehlerText(antwort.fehler);
    });
    const reihe = el("div", "knoepfe");
    reihe.append(starten);
    karte.append(el("p", "", merk.beendet ? t("beendet") : t("leer")), el("p", "klein", t("sicht")), zeile, ortKasten(), reihe, rueck);
  }

  /** Vor dem Start: fuer welche Gilde der Abend laeuft (aktive Gilde der Kopfzeile) und dass ein Rueckblick nur aus
      einem Termin kommt. Wie der Kasten `tm-ort` im Reiter Termine. */
  function ortKasten() {
    const kasten = el("div", "tm-ort");
    const zeile = (label, wert) => {
      const w = el("span", "tm-ort-wert");
      w.append(wert);
      kasten.append(el("span", "label", App.t(`termine.ort.${label}`)), w);
    };
    const gilde = Zugang.aktiveGilde();
    if (gilde && gilde.name) zeile("abend_fuer", el("b", "", gilde.name));
    zeile("rueckblick", t("rueckblick_termin"));
    return kasten;
  }

  function laeuftAnsicht(karte, abend) {
    const rueck = meldung();
    const zeile = el("div", "knoepfe");
    zeile.style.alignItems = "center";
    zeile.append(el("span", "pill gruen", t("laeuft", { zeit: uhrzeit(abend.start) })));
    if (zahl(abend.plan_version) > 0) zeile.append(el("span", "pill grau", t("plan", { n: App.zahl(zahl(abend.plan_version)) })));
    if (abend.kuerzel_an === true) zeile.append(el("span", "pill grau", t("kuerzel_an")));
    const aktionen = el("div", "knoepfe");
    // Die Rueckfrage; gibt "Ja" zurueck, damit nur der Klick auf "Beenden" den Fokus setzt, nicht das Neuzeichnen.
    const fragen = () => {
      const ja = knopf(t("beenden_ja"), "akzent", async () => {
        ja.disabled = true;
        const antwort = await App.api("abend_beenden");
        if (antwort.ok) {
          Object.assign(merk, { stand: null, beendet: true, frage: null });
          zeichnen();
          return;
        }
        ja.disabled = false;
        rueck.textContent = fehlerText(antwort.fehler);
      });
      const nein = knopf(t("beenden_nein"), "", () => {
        merk.frage = null;
        zeichnen();
      });
      aktionen.replaceChildren(el("p", "", t("beenden_frage")), ja, nein);
      return ja;
    };
    aktionen.append(knopf(t("beenden"), "", () => {
      merk.frage = abend.id;
      fragen().focus();
    }));
    if (merk.frage === abend.id) fragen();
    karte.append(zeile, el("p", "klein", t("ende_spaet", { zeit: uhrzeit(abend.auto_ende) })));
    if (merk.leer && abend.kuerzel_an !== true) karte.append(el("p", "klein", t("kuerzel_leer")));
    karte.append(aktionen, rueck);
  }

  /** Zeichnet den Stand aus `merk.stand` in den aktuellen Platz (kein Abend: Start, sonst Laeuft). */
  function zeichnen() {
    const platz = merk.platz;
    if (!platz || !platz.isConnected) return;
    const karte = el("section", "karte anim");
    const titel = el("div", "karte-titel");
    titel.append(el("span", "", t("titel")), el("span", "pill akzent", App.t("abend.nur_lead")));
    karte.append(titel);
    if (merk.alt) karte.append(el("p", "", t("server_alt")));
    else if (merk.stand) laeuftAnsicht(karte, merk.stand);
    else startAnsicht(karte);
    platz.replaceChildren(karte);
    if (!merk.stand || merk.alt) return;
    if (merk.leiste) merk.leiste.aktualisieren();
    else merk.leiste = Mitschauen.leiste();
    platz.append(merk.leiste);
  }

  /** Haken fuer `seiten/abend.js`: Platz fuellen, erst mit dem letzten Stand, dann mit dem aktuellen. */
  async function einbauen(platz) {
    if (!platz) return;
    // Im Spiegel (der Admin sieht die Seite eines Mitglieds) gehoert die Leiste nicht dazu: sie zeigte den eigenen
    // Abend des Admins und liesse ihn dort starten.
    if (platz.closest(".spiegel-flaeche")) {
      platz.replaceChildren();
      return;
    }
    merk.platz = platz;
    if (merk.geholt) zeichnen();
    const antwort = await App.api("abend_eigener");
    if (antwort.fehler) {
      platz.replaceChildren();  // Mitglieder ohne Leadrolle sehen keine Leiste
      return;
    }
    const abend = antwort.abend && typeof antwort.abend === "object" ? antwort.abend : null;
    const alt = antwort.hinweis === "server_kennt_abende_nicht";
    const neu = JSON.stringify([abend, alt]);
    const geaendert = !merk.geholt || neu !== merk.gezeichnet;
    Object.assign(merk, { stand: abend, alt, geholt: true, gezeichnet: neu, kuerzel: antwort.kuerzel_vorgabe === true });
    if (abend) merk.beendet = false;
    else merk.leer = false;
    if (geaendert) zeichnen();
  }

  /**
   * Start aus einem Raid-Termin: derselbe Start wie hier mit dem gemerkten Haken. Antwort wie `abend_starten`
   * ({abend} oder {fehler, ab}).
   */
  async function ausTermin(terminId) {
    const eigener = await App.api("abend_eigener");
    if (eigener.fehler) return eigener;
    const antwort = await App.api("abend_starten", eigener.kuerzel_vorgabe === true, terminId);
    if (antwort.abend) {
      Object.assign(merk, { stand: antwort.abend, beendet: false, leer: antwort.kuerzel_leer === true, geholt: false });
    }
    return antwort;
  }

  return { einbauen, ausTermin, fehlerText };
})();

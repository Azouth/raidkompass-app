/* Reiter "Mein Charakter": Einrichtung des GW2-API-Schluessels, Unterreiter Ausruestung, Fraktale, Woche,
   Schluessel. Nur diese Seite und Raid-Builds rufen die gw2-Methoden der Api auf, ohne offenen Reiter keine
   Anfrage an ArenaNet. Der Schluessel geht nur einmal an Python und kommt nie zurueck. */

(() => {
  const { el, mit, knopf, karte, pill, link } = Dom;
  const UNTER = ["ausruestung", "fraktale", "woche", "schluessel"];
  const TEILE = { ausruestung: CharakterAusruestung, fraktale: CharakterFraktale, woche: CharakterWoche };
  const MIT_AUSWAHL = new Set(["ausruestung", "fraktale"]);

  let unter = "ausruestung"; // bleibt beim Neuzeichnen und beim Wechsel zu anderen Seiten
  let einrichten = false; // Einrichtung offen statt Einfuehrung oder Unterreiter
  let ergebnis = null; // letzte Antwort von gw2_schluessel_pruefen, fuer Schritt 3
  let lauf = 0; // Nummer des letzten Ladens: eine spaetere Antwort zu einer alten Wahl wird verworfen
  // "Schluessel entfernen" hat nicht alles geloescht: die Seite zeigt das, bis ein Versuch klappt, auch nach einem
  // Neuzeichnen (der Schluessel kann schon weg sein, die Dateien nicht).
  let reste = false;

  /** Text mit "{begriff}": der Platzhalter wird zum Fachbegriff mit "?" (`anzeige`: anderer Text dafuer). */
  function mitBegriff(tag, klasse, text, name, anzeige = null) {
    const [vor, nach = ""] = text.split("{begriff}");
    return mit(tag, klasse, vor, Dom.begriff(name, anzeige), nach);
  }

  /** Ein Satz zum Status einer Antwort; `fehler` kommt von geheim_abfangen. */
  function statusText(d) {
    if (d.fehler) return App.t("charakter.status.fehler");
    if (d.status === "laedt") return App.t("charakter.laedt");
    if (d.status === "recht_fehlt") {
      const liste = d.fehlende_rechte || [];
      return App.t(`charakter.status.${liste.length > 1 ? "recht_fehlt_mehr" : "recht_fehlt"}`, { liste: CharakterRechte.liste(liste) });
    }
    const text = App.t(`charakter.status.${d.status}`);
    return text.startsWith("charakter.") ? App.t("charakter.status.fehler") : text;
  }

  /** "Stand: vor 4 Min." zu einer Zeit in Sekunden seit 1970. */
  function standText(stand) {
    const min = Math.max(0, Math.round((Date.now() / 1000 - stand) / 60));
    if (min < 1) return App.t("charakter.stand_jetzt");
    return min < 120 ? App.t("charakter.stand_min", { min }) : App.t("charakter.stand_std", { std: Math.round(min / 60) });
  }

  /** Loescht Schluessel und Daten; geklappt hat es erst, wenn die App nachgesehen hat (`ok`). Sonst
      bleibt `reste` gesetzt und die Seite zeigt die Reste-Karte (Datenschutz-Faktencheck #50). */
  async function entfernen() {
    const r = await App.api("gw2_schluessel_entfernen");
    reste = !r.ok;
    if (r.ok) unter = "ausruestung";
    App.oeffnen("charakter");
  }

  /** Rote Karte: nicht alles geloescht, mit "Noch mal versuchen". */
  function resteKarte() {
    const satz = el("p", "ch-status", App.t("charakter.reste"));
    satz.setAttribute("role", "status");
    const nochmal = knopf(App.t("charakter.schluessel.entfernen_nochmal"), () => { nochmal.disabled = true; entfernen(); }, true);
    nochmal.classList.add("gefahr");
    return karte(null, satz, mit("div", "knoepfe", nochmal));
  }

  /** "Schlüssel entfernen" in `knoepfe`; `normal` zeichnet die Knoepfe davor (auch fuer "Abbrechen").
      Erst die Rueckfrage, dann `entfernen`. */
  function entfernenKnopf(knoepfe, normal) {
    function rueckfrage() {
      const frage = el("p", "ch-frage", App.t("charakter.schluessel.entfernen_frage"));
      const ja = knopf(App.t("charakter.schluessel.entfernen_ja"), () => { ja.disabled = true; entfernen(); });
      ja.classList.add("gefahr");
      const nein = knopf(App.t("charakter.abbrechen"), normal);
      knoepfe.replaceChildren(frage, ja, nein);
      nein.focus(); // zweimal Enter soll nicht versehentlich loeschen
    }
    return knopf(App.t("charakter.schluessel.entfernen"), rueckfrage);
  }

  /** Karte fuer eine Antwort ohne Daten: ein Satz und ein Weg weiter (abgeschaltet: der Grund).
      `entfernbar`: ein Schluessel ist gespeichert, also auch ohne geklappte Pruefung entfernen (#51). */
  function statusKarte(d, entfernbar = false) {
    const weiter = mit("div", "knoepfe");
    const grund = d.status === "aus" ? el("p", "", App.t("charakter.aus_weiter")) : null;
    const normal = () => {
      weiter.replaceChildren();
      if (d.status === "ungueltig" || d.status === "recht_fehlt") {
        weiter.append(knopf(App.t("charakter.neu_einrichten"), () => { einrichten = true; App.aktualisieren(); }, true));
      } else if (d.status !== "laedt" && d.status !== "aus") {
        weiter.append(knopf(App.t("charakter.nochmal"), () => App.aktualisieren()));
      }
      if (entfernbar) weiter.append(entfernenKnopf(weiter, normal));
    };
    normal();
    const satz = el("p", d.status === "laedt" ? "ch-laedt" : "ch-status", statusText(d));
    satz.setAttribute("role", "status");
    return karte(null, satz, grund, weiter.childElementCount ? weiter : null);
  }

  /** "Konto (account)": deutscher Name und der Haken, wie er auf der ArenaNet-Seite heisst. */
  function rechtName(recht) {
    const name = App.t(`charakter.recht_name.${recht}`);
    return mit("span", "ch-recht-name", name.startsWith("charakter.") ? "" : `${name} `, el("code", "", `(${recht})`));
  }

  /** Knopf, der die ArenaNet-Seite fuer Schluessel im Browser oeffnet. */
  function arenanetKnopf() {
    return knopf(App.t("charakter.seite_oeffnen"), () => App.api("gw2_seite_oeffnen"));
  }

  // Fehlender Haken je Art: Farbe, Zeichen und Wort ("fehlt (nötig)"), nie nur Farbe.
  const FEHLT = { pflicht: ["rot", "✗"], empfohlen: ["gelb", "!"] };

  /** Rechte als Liste mit Zeichen und Wort, fehlende (ausser Pflicht) mit ihrer Folge. */
  function rechteListe(bewertung) {
    const zeile = (eintrag, art) => {
      const [farbe, zeichen] = eintrag.da ? ["gruen", "✓"] : FEHLT[art];
      const wort = eintrag.da ? "da" : `fehlt_${art}`;
      const folge = !eintrag.da && art !== "pflicht" ? el("p", "klein", App.t(`charakter.recht_folge.${eintrag.recht}`)) : null;
      return mit("li", "", mit("div", "ch-recht", rechtName(eintrag.recht), pill(App.t(`charakter.recht.${wort}`), farbe, zeichen)), folge);
    };
    const liste = mit("ul", "ch-rechte",
      ...["pflicht", "empfohlen"].flatMap((art) => bewertung[art].map((e) => zeile(e, art))));
    const zuViel = bewertung.zu_viel.length
      ? mitBegriff("p", "ch-zu-viel", App.t("charakter.zu_viel", { liste: bewertung.zu_viel.join(", ") }), "rechte_zu_viel")
      : null;
    return mit("div", "", liste, zuViel);
  }

  /** Schritt 3: Satz zum Ergebnis, bei Erfolg und bei fehlenden Haken die Rechte. */
  function ergebnisTeil(antwort) {
    const status = antwort.fehler ? "fehler" : antwort.status;
    // "reste": Neu einrichten hat alte Daten nicht ganz geloescht, derselbe Satz wie beim Entfernen;
    // der neue Schluessel ist nicht gespeichert, "Prüfen" versucht es noch mal.
    const text = status === "ok" ? App.t("charakter.ergebnis.ok", { name: antwort.schluessel_name })
      : status === "reste" ? App.t("charakter.reste")
      : status === "rechte_fehlen" ? App.t("charakter.ergebnis.rechte_fehlen", { liste: CharakterRechte.liste(antwort.rechte.fehlend_pflicht) })
        : App.t(`charakter.ergebnis.${status}`);
    const satz = el("p", status === "ok" ? "ch-ok" : "ch-status", text.startsWith("charakter.") ? App.t("charakter.ergebnis.fehler") : text);
    let weiter = null;
    if (status === "ok") {
      weiter = mit("div", "knoepfe", knopf(App.t("charakter.weiter"), () => { einrichten = false; ergebnis = null; App.oeffnen("charakter"); }, true));
    } else if (status === "rechte_fehlen") {
      // Alle Pflicht-Haken nennen, nicht nur die fehlenden: ArenaNet uebernimmt beim neuen Schluessel keinen. Die
      // empfohlenen gleich mit, sonst fehlen sie beim naechsten Schluessel wieder.
      const namen = (gruppe) => CharakterRechte.liste(gruppe.map((e) => e.recht));
      weiter = mit("div", "", el("p", "", App.t("charakter.ergebnis.rechte_neu", { liste: namen(antwort.rechte.pflicht) })),
        antwort.rechte.empfohlen.length ? el("p", "", App.t("charakter.ergebnis.rechte_auch", { liste: namen(antwort.rechte.empfohlen) })) : null,
        mit("div", "knoepfe", arenanetKnopf()));
    }
    return mit("div", "ch-schritt", el("div", "ch-schritt-titel", App.t("charakter.schritt3")), satz,
      antwort.rechte ? rechteListe(antwort.rechte) : null, weiter);
  }

  /** Einfuehrung ohne Schluessel: drei Zeilen und "Einrichten". */
  function einfuehrung() {
    const zeilen = mit("ul", "ch-kann", ...["ausruestung", "fraktale", "woche"].map((k) => el("li", "", App.t(`charakter.einfuehrung.${k}`))));
    const los = knopf(App.t("charakter.einrichten"), () => { einrichten = true; App.aktualisieren(); }, true);
    return karte(App.t("charakter.einfuehrung_titel"), zeilen, mit("div", "knoepfe", los));
  }

  /** Einrichtung in drei Schritten auf einer Karte; nach Erfolg bleibt nur das Ergebnis mit "Weiter". */
  function einrichtung(stand) {
    if (ergebnis && ergebnis.status === "ok") return karte(null, ergebnisTeil(ergebnis));
    const liste = stand.rechte_liste;
    // Dieselben Arten wie im Ergebnis, damit kein Haken erst dort auftaucht.
    const haken = mit("ul", "ch-haken", ...["pflicht", "empfohlen"].flatMap((art) => liste[art].map((r) =>
      mit("li", "", mit("div", "ch-recht", rechtName(r), pill(App.t(`charakter.haken.${art}`), art === "pflicht" ? "akzent" : "grau")),
        el("p", "klein", App.t(`charakter.recht_satz.${r}`))))));
    const schritt1 = mit("div", "ch-schritt", el("div", "ch-schritt-titel", App.t("charakter.schritt1")),
      mit("div", "knoepfe", arenanetKnopf()),
      el("p", "", App.t("charakter.haken_titel")), haken, el("p", "klein", App.t("charakter.nur_lesen")));

    const feld = el("input");
    feld.id = "ch-schluessel";
    feld.type = "password";
    feld.autocomplete = "off";
    feld.spellcheck = false;
    feld.setAttribute("autocapitalize", "off");
    feld.setAttribute("autocorrect", "off");
    const beschriftung = el("label", "label", App.t("charakter.feld"));
    beschriftung.htmlFor = feld.id;
    const pruefen = knopf(App.t("charakter.pruefen"), los, true);
    feld.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); los(); } });
    const ausgabe = mit("div", "ch-ausgabe", ergebnis ? ergebnisTeil(ergebnis) : null);
    ausgabe.setAttribute("aria-live", "polite");
    async function los() {
      if (pruefen.disabled) return;
      pruefen.disabled = true;
      pruefen.textContent = App.t("charakter.prueft");
      ergebnis = await App.api("gw2_schluessel_pruefen", feld.value);
      pruefen.disabled = false;
      pruefen.textContent = App.t("charakter.pruefen");
      if (ergebnis.status === "ok") {
        feld.value = "";
        await App.aktualisieren();
        const weiter = document.querySelector(".ch-schritt .knopf.akzent");
        if (weiter) weiter.focus();
        return;
      }
      ausgabe.replaceChildren(ergebnisTeil(ergebnis));
      feld.focus();
      ausgabe.scrollIntoView({ block: "nearest" });
    }
    const kurz = mit("p", "klein ch-datenschutz", App.t("charakter.datenschutz_kurz"), " ",
      link(App.t("charakter.datenschutz_link"), () => App.oeffnen("datenschutz")));
    const schritt2 = mit("div", "ch-schritt", mitBegriff("div", "ch-schritt-titel", App.t("charakter.schritt2"), "api_schluessel",
      // "?" am Ende des Titels, nicht hinter "Schluessel" mitten im Satz.
      App.t("charakter.schritt2_begriff")),
      mit("div", "steuerleiste", mit("div", "feld breit", beschriftung, feld), pruefen), kurz);
    const abbrechen = knopf(App.t("charakter.abbrechen"), () => { einrichten = false; ergebnis = null; App.aktualisieren(); });
    return karte(null, schritt1, schritt2, ausgabe, mit("div", "knoepfe ch-abbrechen", abbrechen));
  }

  /** Knopfreihe der Unterreiter; der aktive steht im Akzent. */
  function reiterReihe() {
    return mit("div", "reiter ch-reiter", ...UNTER.map((u) => {
      const k = knopf(App.t(`charakter.unterreiter.${u}`), () => { unter = u; App.aktualisieren(); }, u === unter);
      k.dataset.unter = u;
      k.setAttribute("aria-pressed", String(u === unter));
      return k;
    }));
  }

  /** Knopf "Aktualisieren": Kontodaten gelten als veraltet, die Seite laedt sie im Hintergrund neu. */
  function aktualisierenKnopf() {
    const k = knopf(App.t("charakter.aktualisieren"), async () => {
      k.disabled = true;
      await App.api("gw2_aktualisieren");
      App.aktualisieren();
    });
    k.classList.add("ch-aktualisieren");
    return k;
  }

  /** Steuerleiste: Charakter (nur Stufe 80) und Vorlage; die Wahl bleibt nach Neustart (Python merkt sie). */
  function steuerleiste(liste) {
    const a = liste.auswahl;
    const unter80 = liste.unter_80 ? el("p", "klein", App.t("charakter.unter_80", { n: liste.unter_80 })) : null;
    if (!liste.charaktere.length) return karte(null, el("p", "", App.t("charakter.keine_80")), unter80);
    const waehlen = async (name, vorlage) => {
      // Bis die Daten zur neuen Wahl da sind, steht dort "Lädt", nie die Werte der alten Wahl.
      const teil = document.querySelector(".ch-teil");
      if (teil) teil.replaceChildren(statusKarte({ status: "laedt" }));
      await App.api("charakter_waehlen", name, vorlage);
      App.aktualisieren();
    };
    const charakter = CharakterWahl.charakterFeld("ch-charakter", liste.charaktere, a.name, (name) => waehlen(name, null));
    const vorlage = liste.vorlagen.length ? CharakterWahl.feld("ch-vorlage", App.t("charakter.vorlage_feld"),
      liste.vorlagen.map((v) => [v.tab, v.name || App.t("charakter.vorlage_ohne_name", { tab: v.tab })]), a.vorlage,
      (tab) => waehlen(a.name, Number(tab))) : null;
    return mit("section", "karte anim ch-steuer", mit("div", "steuerleiste", charakter, vorlage, aktualisierenKnopf()), unter80);
  }

  /** Unterreiter Schluessel: Konto, Name, Rechte, letzte Pruefung, Entfernen mit Rueckfrage. */
  function schluesselBereich(stand) {
    const geprueft = stand.geprueft ? App.datum(stand.geprueft * 1000, { dateStyle: "short", timeStyle: "short" }) : "–";
    const knoepfe = mit("div", "knoepfe");
    const normal = () => knoepfe.replaceChildren(
      knopf(App.t("charakter.neu_einrichten"), () => { einrichten = true; App.aktualisieren(); }),
      entfernenKnopf(knoepfe, normal));
    normal();
    return karte(null,
      mit("div", "ch-felder",
        Dom.feld(App.t("charakter.schluessel.konto"), stand.konto || "–"),
        Dom.feld(App.t("charakter.schluessel.name"), stand.schluessel_name || "–"),
        Dom.feld(App.t("charakter.schluessel.geprueft"), geprueft)),
      el("div", "label ch-rechte-titel", App.t("charakter.schluessel.rechte")), rechteListe(stand.rechte),
      knoepfe, el("p", "klein", App.t("charakter.schluessel.bei_arenanet")));
  }

  /** Wechselt den Unterreiter (z. B. von der Ausruestung zum Planer); Charakter und Vorlage bleiben. */
  function zu(name) {
    unter = name;
    App.aktualisieren();
  }

  /** Daten eines Unterreiters: mit Daten der Teil (davor Stand und fehlende Haken), sonst die Statuskarte. */
  function teilZeichnen(ziel, d, auswahl) {
    if (d.fehler || (d.status !== "ok" && d.stand == null)) {
      ziel.append(statusKarte(d));
      return;
    }
    const hinweise = [];
    if (d.status !== "ok") hinweise.push(statusText(d));
    if (d.stand != null && (d.alt || d.status !== "ok")) hinweise.push(standText(d.stand));
    if (hinweise.length) ziel.append(el("p", "klein ch-stand", hinweise.join(" ")));
    if (d.status === "ok" && d.fehlende_rechte.length) ziel.append(rechteKarte(d.fehlende_rechte));
    // Ohne Vorlage sagen alle Unterreiter dasselbe; die Teile zeichnen nur mit Vorlage.
    if (d.keine_vorlage) ziel.append(karte(null, el("p", "", App.t("charakter.keine_vorlage"))));
    else TEILE[unter].zeichnen(ziel, d, auswahl, zu);
  }

  /** Gelbe Karte: welche Haken diesem Teil fehlen, was das heisst, und der Weg zum neuen Schluessel. */
  function rechteKarte(fehlend) {
    const satz = mit("p", "ch-status", el("span", "", "! "), statusText({ status: "recht_fehlt", fehlende_rechte: fehlend }));
    const k = karte(null, satz, el("p", "", App.t("charakter.rechte_folge")),
      mit("div", "knoepfe", knopf(App.t("charakter.neuer_schluessel"), () => zu("schluessel"))));
    k.classList.add("ch-rechte-hinweis");
    return k;
  }

  /** Laeuft noch ein Abruf im Hintergrund? Dann nach `nachladen_ms` still neu zeichnen. Fehlende Symbole der
      Ausruestung traegt SymbolNachladen ohne Neuzeichnen nach. */
  function nachladenPlanen(seite, ziel, d) {
    const antworten = [d.stand, d.liste, d.daten].filter(Boolean);
    const offen = antworten.some((a) => a.status === "laedt" || (a.status === "ok" && a.alt));
    // Merkmal fuer Tests und Sichtpruefung: solange es steht, kommen noch Symbole (seite_warten.fertig wartet darauf);
    // das stille Neuzeichnen markiert Darstellung.nachladen mit data-nachladen.
    document.body.setAttribute("data-ch-nachladen", "");
    SymbolNachladen.starten(ziel, () => document.body.removeAttribute("data-ch-nachladen"));
    if (offen) Darstellung.nachladen(seite, d.stand.nachladen_ms);
  }

  App.seite({
    id: "charakter",
    titelSchluessel: "nav.charakter",
    icon: "charakter",
    async laden() {
      const nr = ++lauf;
      const stand = await App.api("gw2_stand");
      if (stand.fehler || !stand.eingerichtet || !stand.rechte || einrichten) return { stand, nr };
      const liste = await App.api("charaktere");
      const teil = TEILE[unter];
      const auswahl = liste.auswahl || {};
      const daten = teil && (!MIT_AUSWAHL.has(unter) || auswahl.name) ? await teil.laden(auswahl) : null;
      return { stand, liste, daten, nr };
    },
    zeichnen(ziel, seite, d) {
      // Ein neueres Laden laeuft schon (z. B. Charakter gewechselt): diese Antwort ist veraltet.
      if (d.nr !== lauf) return;
      Darstellung.nachladenStoppen();
      document.body.removeAttribute("data-ch-nachladen"); // Symbole: setzt nachladenPlanen bei Bedarf neu
      const klappenZurueck = Darstellung.klappenMerken(ziel, JSON.stringify(["charakter", unter, d.liste?.auswahl]));
      ziel.innerHTML = App.titelzeile(App.t("nav.charakter"), App.t("charakter.unter"));
      const s = d.stand;
      if (reste) {
        ziel.append(resteKarte());
        return;
      }
      if (s.fehler || !s.an) {
        ziel.append(statusKarte(s.fehler ? s : { status: "aus" }));
      } else if (einrichten) {
        ziel.append(einrichtung(s));
      } else if (!s.eingerichtet) {
        ziel.append(einfuehrung());
      } else if (!s.rechte) {
        ziel.append(statusKarte(s, true));
      } else {
        ziel.append(reiterReihe());
        if (unter === "schluessel") {
          ziel.append(schluesselBereich(s));
        } else if (d.liste.fehler || (d.liste.status !== "ok" && d.liste.stand == null)) {
          ziel.append(statusKarte(d.liste));
        } else {
          // Die Woche ist kontoweit: kein Charakter, nur der Knopf.
          ziel.append(MIT_AUSWAHL.has(unter) ? steuerleiste(d.liste) : mit("div", "knoepfe ch-knopfzeile", aktualisierenKnopf()));
          if (d.daten) {
            const teil = mit("div", "ch-teil");
            teilZeichnen(teil, d.daten, d.liste.auswahl);
            ziel.append(teil);
          }
        }
      }
      klappenZurueck();
      if (!s.fehler && s.eingerichtet && !einrichten) nachladenPlanen(seite, ziel, d);
    },
  });
})();

/* Spiegelansicht fuer den Admin in einer Hilfesitzung: zeigt die Seite des Mitglieds mit den Daten, die es
   geschickt hat (ohne Namen der Mitspieler, die Python ersetzt hat). Der Stand kommt aus der Live-Verbindung, hier
   wird nur alle `puls_ms` nachgesehen. Einstellungen und Konto erscheinen nur als Zusammenfassung, nie mit Pfaden. */

(() => {
  const { el, mit, knopf, karte } = Dom;
  let takt = null;

  /** Eine Zeile "Name: Wert" der Zusammenfassung. */
  const zeile = (name, wert) => mit("p", "spiegel-zeile", el("strong", "", `${name}: `), el("span", "", wert));
  const janein = (w) => App.t(w === true ? "hilfe.spiegel_ja" : w === false ? "hilfe.spiegel_nein" : "hilfe.spiegel_offen");

  const STUFEN = ["rot", "gelb", "grau", "gruen"]; // schlechteste zuerst

  /**
   * Punkte des Einrichtungs-Checks wie im Leitstand. Die Ampel ist der schlechteste Punkt; "Geprueft am" entfaellt,
   * weil die App keine Zeit mitschickt.
   */
  function einrichtungKarte(punkte) {
    // Der Inhalt kommt vom Mitglied: nur feste Stufen, denn `stufe` wird beim Zeichnen ein Klassenname.
    const stufe = (z) => (STUFEN.includes(z) ? z : "grau");
    const umgesetzt = (punkte || []).map((p) => ({ code: p.id, stufe: stufe(p.zustand), bereich: p.bereich }));
    const ampel = STUFEN.find((a) => umgesetzt.some((p) => p.stufe === a)) || "grau";
    const k = Mitglied.einrichtung({ einrichtung_punkte: umgesetzt, einrichtung: { ampel } });
    const zeit = k.querySelector(".einrichtung-kopf > .klein");
    if (zeit) zeit.textContent = App.t("hilfe.spiegel_einrichtung_stand");
    return k;
  }

  /** Seiten, deren Spiegel eine Zusammenfassung ist (sie senden nicht ihre Seitendaten). */
  const ZUSAMMENFASSUNG = {
    einstellungen(d) {
      const o = (d.ordner || [])[0] || {};
      const ordner = [
        App.t(o.gesetzt ? "hilfe.spiegel_ordner_gewaehlt" : "hilfe.spiegel_ordner_auto"),
        App.t(o.gefunden ? "hilfe.spiegel_ordner_gefunden" : "hilfe.spiegel_ordner_fehlt"),
        Number.isInteger(o.anzahl_logs) ? App.t(Darstellung.jeZahl("hilfe.spiegel_logs", o.anzahl_logs), { n: o.anzahl_logs }) : null,
      ].filter(Boolean).join(" · ");
      const alte = d.alte_logs ? Mitglied.tOder(`einstellungen.alte_${d.alte_logs}`, "–") : "–";
      const schalter = Object.entries(d.schalter || {}).map(([k, w]) => zeile(Mitglied.tOder(`hilfe.spiegel_schalter.${k}`, k), janein(w)));
      return [
        karte(App.t("nav.einstellungen"), zeile(App.t("hilfe.spiegel_log_ordner"), ordner),
          zeile(App.t("einstellungen.alte_titel"), alte), ...schalter),
        einrichtungKarte(d.arcdps),
      ];
    },
    einfuehrung(d) {
      return [
        karte(App.t("hilfe.spiegel_einfuehrung", { schritt: d.schritt, von: d.von })),
        einrichtungKarte(d.punkte),
      ];
    },
    konto(d) {
      if (d.fehler) return [karte(App.t("nav.konto"), el("p", "", Darstellung.fehlerText(d.fehler)))];
      const verbindung = App.t(d.verbindung ? "hilfe.spiegel_verbunden" : "hilfe.spiegel_getrennt");
      return [karte(App.t("nav.konto"),
        mit("p", "spiegel-zeile", el("strong", "", `${App.t("mitglied.status")}: `), Mitglied.statusPill(d.status)),
        zeile(App.t("hilfe.spiegel_verbindung"), verbindung),
        zeile(App.t("mitglied.rolle"), d.rolle ? Mitglied.rolleText(d.rolle) : "–"))];
    },
  };

  /** Zeichnet den Inhalt des Mitglieds in `rahmen` (oder einen Hinweis, wenn er fehlt). */
  async function spiegeln(rahmen, ansicht, name) {
    const inhalt = ansicht && ansicht.inhalt;
    // Nur Seiten aus der Erlaubnisliste: der Inhalt kommt von einem anderen Mitglied (Python prueft ihn auch).
    const erlaubt = inhalt && (Hilfe.grenzen().spiegel_seiten || []).includes(inhalt.seite);
    if (erlaubt && ansicht.nur_ort) {
      const wo = Mitglied.tOder(`hilfe.ort.${inhalt.seite}`, App.t("hilfe.ort.hilfe"));
      rahmen.replaceChildren(el("p", "leer spiegel-ort", App.t("hilfe.spiegel_ort", { name, wo })));
      return;
    }
    const zusammenfassung = erlaubt && Object.hasOwn(ZUSAMMENFASSUNG, inhalt.seite) ? ZUSAMMENFASSUNG[inhalt.seite] : null;
    if (zusammenfassung) {
      const flaeche = el("div", "spiegel-flaeche");
      try {
        // Ohne Nummern: beim Mitglied sieht die Seite anders aus, ein Klick traefe dort etwas anderes.
        flaeche.replaceChildren(...zusammenfassung(inhalt.daten || {}));
      } catch {
        flaeche.replaceChildren(el("p", "leer", App.t("hilfe.spiegel_fehler")));
      }
      rahmen.replaceChildren(flaeche);
      return;
    }
    const seite = erlaubt && App.seiten.find((s) => s.id === inhalt.seite);
    if (!seite) {
      const wo = ansicht && (ansicht.titel || ansicht.reiter);
      rahmen.replaceChildren(el("p", "leer", wo ? App.t("hilfe.spiegel_ohne_inhalt", { name, wo }) : App.t("hilfe.spiegel_wartet", { name })));
      return;
    }
    const flaeche = el("div", "spiegel-flaeche");
    try {
      await seite.zeichnen(flaeche, seite, inhalt.daten, null);
      Hilfe.nummerieren(flaeche);
    } catch {
      flaeche.replaceChildren(el("p", "leer", App.t("hilfe.spiegel_fehler")));
    }
    rahmen.replaceChildren(flaeche);
  }

  App.seite({
    id: "hilfe_spiegel",
    titelSchluessel: "hilfe.spiegel_titel",
    icon: "admin",
    menue: false,
    elter: "admin",
    async laden(seite, parameter) {
      return parameter || {};
    },
    zeichnen(ziel, seite, p) {
      clearInterval(takt);
      const sitzung = () => Hilfe.team().find((s) => s.id === p.sitzung) || null;
      const name = (sitzung() || {}).mitglied || "-";
      const zurueck = `<button class="knopf" type="button" id="spiegel-zurueck">${App.th("leitstand.zurueck")}</button>`;
      const unter = `${App.t("hilfe.spiegel_unter", { name })} ${App.t("hilfe.spiegel_weiter")}`;
      ziel.innerHTML = App.titelzeile(App.t("hilfe.spiegel_titel_name", { name }), unter, zurueck);
      ziel.querySelector("#spiegel-zurueck").addEventListener("click", () => App.oeffnen("admin"));
      const beenden = knopf("", async () => {
        beenden.disabled = true;
        await App.api("hilfe_beenden", p.sitzung);
        App.oeffnen("admin");
      });
      beenden.classList.add("hilfe-beenden");
      beenden.append(el("span", "zeichen", "✕"), " ", App.t("hilfe.hilfe_beenden"));
      ziel.querySelector(".titelzeile .rechts").prepend(beenden);

      const rahmen = mit("div", "spiegel-rahmen", el("p", "leer", App.t("hilfe.spiegel_wartet", { name })));
      rahmen.setAttribute("aria-label", App.t("hilfe.spiegel_titel_name", { name }));
      // Klicks im Spiegel loesen nichts aus (Capture-Phase), sie werden zum Hinweis "hier schauen".
      rahmen.addEventListener("click", (e) => {
        e.preventDefault();
        e.stopPropagation();
        const flaeche = rahmen.querySelector(".spiegel-flaeche");
        const zielNr = flaeche && Hilfe.zielVon(flaeche, e.target);
        if (!zielNr) return;
        App.api("hilfe_hinweis", p.sitzung, "hervorheben", zielNr);
        Hilfe.leuchten(Hilfe.ziel(flaeche, Number(zielNr.split(":")[1])));
      }, true);
      // Tasten und Auswahlfelder (z. B. Boss im Verlauf) duerfen die Seite des Admins nicht wechseln.
      const halt = (e) => { if (e.key !== "Tab") e.stopPropagation(); };
      for (const art of ["keydown", "change", "input"]) rahmen.addEventListener(art, halt, true);

      const grenze = Hilfe.grenzen().hinweis_max || 200;
      const feld = el("input", "hilfe-feld");
      feld.id = "spiegel-nachricht";
      feld.maxLength = grenze;
      feld.placeholder = App.t("hilfe.nachricht_platzhalter");
      const label = el("label", "label", App.t("hilfe.nachricht_label", { name }));
      label.htmlFor = feld.id;
      const meldung = el("p", "zugang-meldung");
      meldung.hidden = true;
      meldung.setAttribute("role", "alert");
      const senden = knopf(App.t("hilfe.senden"), async () => {
        senden.disabled = true;
        const antwort = await App.api("hilfe_hinweis", p.sitzung, "nachricht", feld.value);
        senden.disabled = false;
        meldung.hidden = !antwort.fehler;
        meldung.textContent = antwort.fehler ? Darstellung.fehlerText(antwort.fehler) : "";
        if (!antwort.fehler) feld.value = "";
      }, true);
      feld.addEventListener("keydown", (e) => { if (e.key === "Enter") senden.click(); });
      // "du" und "deine" in der gespiegelten Seite meinen das Mitglied, nicht den Admin, der sie ansieht.
      const streifen = el("p", "spiegel-streifen", App.t("hilfe.spiegel_gehoert", { name }));
      ziel.append(
        karte(App.t("hilfe.nachricht_titel"), label, mit("div", "steuerleiste", feld, senden), meldung,
          el("p", "klein grau", App.t("hilfe.spiegel_tipp", { name }))),
        streifen,
        rahmen,
      );

      let gezeigt = null;
      const nachsehen = async () => {
        if (App.aktiveSeite() !== seite) { clearInterval(takt); return; }
        if (!sitzung()) {
          clearInterval(takt);
          rahmen.replaceChildren(el("p", "leer", App.t("hilfe.spiegel_beendet", { name })));
          beenden.disabled = true;
          return;
        }
        const ansicht = await App.api("admin_hilfe_ansicht", p.mitglied_id, gezeigt);
        if (!ansicht || ansicht.fehler) return;
        gezeigt = ansicht.stand;
        await spiegeln(rahmen, ansicht, name);
      };
      nachsehen();
      takt = setInterval(nachsehen, Hilfe.grenzen().puls_ms || 2000);
    },
  });
})();

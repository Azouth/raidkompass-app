/* Mein Konto: genau die Daten, die Admins ueber mich sehen, "Was an den Server geht", die Freigaben, Abmelden,
   Konto loeschen und der Datenschutzhinweis. */

(() => {
  const { el, mit, knopf, karte } = Dom;
  const NIE = ["logs", "mitspieler", "ordner", "bilder", "passwort"];

  /** Kasten "Was an den Server geht": die Tabelle aus `daten`, darunter was nie hinausgeht. */
  function gemeldet(tabelle) {
    const nie = mit("div", "gemeldet-nie", el("strong", "", App.t("konto.nie_titel")),
      mit("ul", "", ...NIE.map((k) => el("li", "", App.t(`konto.nie.${k}`)))));
    return karte(App.t("konto.gemeldet_titel"), tabelle, nie);
  }

  /** Karte mit Meine Daten herunterladen, Abmelden, Konto loeschen (mit Rueckfrage) und Datenschutz. */
  function kontoKarte() {
    const meldung = el("p", "zugang-meldung");
    meldung.hidden = true;
    meldung.setAttribute("role", "alert");
    const knoepfe = mit("div", "knoepfe");
    const normal = () => knoepfe.replaceChildren(
      knopf(App.t("konto.export"), herunterladen),
      knopf(App.t("konto.abmelden"), async () => Zugang.aktualisieren((await App.api("abmelden")).zugang)),
      knopf(App.t("konto.loeschen"), rueckfrage),
      knopf(App.t("datenschutz.knopf"), () => App.oeffnen("datenschutz")),
    );
    /** Export vom Server; Python fragt nach dem Ort, die App schickt nichts weiter. */
    async function herunterladen() {
      const antwort = await App.api("konto_export");
      if (antwort.ok === false) return; // Dialog abgebrochen
      meldung.hidden = false;
      meldung.textContent = antwort.ok ? App.t("konto.export_gespeichert", { datei: antwort.datei })
        : Darstellung.fehlerText(antwort.fehler);
    }
    function rueckfrage() {
      const ja = knopf(App.t("konto.loeschen_ja"), async () => {
        ja.disabled = true;
        const antwort = await App.api("konto_loeschen");
        if (antwort.ok) {
          Zugang.aktualisieren(antwort.zugang);
          return;
        }
        meldung.hidden = false;
        meldung.textContent = Darstellung.fehlerText(antwort.fehler);
        normal();
      });
      ja.classList.add("gefahr");
      const nein = knopf(App.t("konto.abbrechen"), normal);
      knoepfe.replaceChildren(mit("p", "konto-warnung", App.t("konto.loeschen_frage"), " ", App.t("konto.loeschen_nachweis")), ja, nein);
      nein.focus(); // zweimal Enter soll nicht versehentlich loeschen
    }
    normal();
    const m = (Zugang.stand() || {}).mitglied;
    const gilden = m && Array.isArray(m.gilden) ? m.gilden : [];
    return karte(App.t("konto.konto_titel"), el("p", "klein", App.t("konto.konto_text")),
      ...gilden.map((g) => el("p", "klein", Mitglied.verantwortlich(g))), meldung, knoepfe);
  }

  /**
   * Karte "Deine Freigaben", ein Ort je Schalter. Die Textversion setzt Python, nie diese Seite. Abschalten loescht
   * beim Server sofort.
   */
  function freigabenKarte(stufen) {
    const meldung = el("p", "zugang-meldung");
    meldung.hidden = true;
    meldung.setAttribute("role", "alert");
    async function setzen(art, wert, knopfEl) {
      knopfEl.disabled = true;
      const antwort = await App.api("entscheidung_setzen", art, wert);
      if (antwort.fehler) {
        meldung.hidden = false;
        meldung.textContent = Darstellung.fehlerText(antwort.fehler);
        knopfEl.disabled = false;
        return;
      }
      App.aktualisieren();
    }
    /** Eine Zeile: Titel mit Zustand, Text, Knoepfe; `rueckfrage(knoepfe, normal)` ersetzt die Knoepfe bei Bedarf. */
    function zeile(art, an, text, einKnopf, ausKnopf, rueckfrage = null) {
      const knoepfe = mit("div", "knoepfe");
      const zustand = Dom.pill(App.t(an ? "konto.an" : "konto.aus"), an ? "gruen" : "grau", an ? "●" : "○");
      const normal = () => {
        const k = knopf(an ? ausKnopf : einKnopf, () => (rueckfrage && rueckfrage.wenn === an ? rueckfrage.zeigen(knoepfe, normal) : setzen(art, !an, k)));
        knoepfe.replaceChildren(k);
      };
      normal();
      return mit("div", `freigabe freigabe-${art}`, mit("div", "freigabe-kopf", el("strong", "", App.t(`konto.${art}_titel`)), zustand),
        el("p", "klein", text), knoepfe);
    }
    function frage(art, text, jaText, wert, gefahr) {
      return {
        wenn: !wert,
        zeigen(knoepfe, normal) {
          const ja = knopf(jaText, () => setzen(art, wert, ja));
          if (gefahr) ja.classList.add("gefahr");
          const nein = knopf(App.t("konto.abbrechen"), normal);
          knoepfe.replaceChildren(gefahr ? mit("p", "konto-warnung", text) : mit("div", "freigabe-zustimmung", ...text), ja, nein);
          nein.focus(); // zweimal Enter soll nichts entscheiden
        },
      };
    }
    return karte(App.t("konto.freigaben_titel"), meldung,
      zeile("fehler", stufen.fehler, App.t("konto.fehler_text"), App.t("konto.fehler_ein"), App.t("konto.fehler_aus")),
      zeile("freiwillig", stufen.freiwillig, App.t("konto.freiwillig_text"), App.t("konto.einschalten"), App.t("konto.abschalten"),
        frage("freiwillig", FreiwilligNeu.zustimmung(), App.t("konto.freiwillig_ja"), true, false)),
      zeile("betreiber_anzeige", stufen.betreiber_anzeige, App.t("konto.betreiber_anzeige_text"), App.t("konto.widerspruch_zurueck"),
        App.t("konto.widersprechen"), frage("betreiber_anzeige", App.t("konto.widerspruch_frage"), App.t("konto.widerspruch_ja"), false, true)));
  }

  /** "Fuer mich einrichten" springt zur Karte "Deine Guild-Wars-2-Ordner" im Reiter Addons. */
  function arcdpsAktion() {
    return Arcdps.aktion(App.t("konto.arcdps_knopf"), async () => {
      await App.oeffnen("addons");
      const ziel = document.querySelector(".addons-ordner");
      if (ziel) ziel.scrollIntoView({ block: "start" });
    }, true);
  }

  /** Knopf "Neu pruefen": prueft lokal; der Server bekommt das Ergebnis ueber die Live-Verbindung. */
  function neuPruefenKnopf() {
    const k = knopf(App.t("konto.neu_pruefen"), async () => {
      k.disabled = true;
      k.textContent = App.t("konto.prueft");
      await App.api("einrichtung", true);
      // Die Live-Verbindung schickt das neue Ergebnis in ihrem naechsten Takt; dann neu lesen.
      Darstellung.nachladen(App.aktiveSeite(), 2500);
    });
    return k;
  }

  App.seite({
    id: "konto",
    titelSchluessel: "nav.konto",
    icon: "konto",
    async laden() {
      const [detail, ereignisse, entscheidungen, begriffe, tabelle] = await Promise.all([App.api("konto"),
        App.api("konto_ereignisse", 0), App.api("entscheidungen"), Datenschutz.begriffe(), Datenschutz.datenTabelle()]);
      return { detail, ereignisse, entscheidungen, begriffe, tabelle };
    },
    zeichnen(ziel, seite, d) {
      // Ohne eingetragenen Server gibt es kein Konto: nur der Datenschutzhinweis bleibt sinnvoll, und der Untertitel
      // darf nicht sagen, dass jemand etwas sieht.
      const ohne = d.detail.fehler === "kein_server";
      ziel.innerHTML = App.titelzeile(App.t("nav.konto"), App.t(ohne ? "konto.unter_ohne_server" : "konto.unter"));
      if (d.detail.fehler) {
        // Ohne Server sagt der Untertitel schon alles; der Knopf fuehrt zum Datenschutzhinweis.
        const text = ohne ? null : el("p", "klein", App.t("konto.ohne_server"));
        const datenschutz = mit("div", "knoepfe", knopf(App.t("datenschutz.knopf"), () => App.oeffnen("datenschutz")));
        const hinweis = karte(null, el("p", "", Darstellung.fehlerText(d.detail.fehler)), text, ohne ? datenschutz : null);
        ziel.append(...(ohne ? [hinweis] : [hinweis, kontoKarte()]));
        return;
      }
      const stufen = d.entscheidungen.stufen || {};
      // Die Einrichtung geht nur mit "Mehr Infos" an den Server; ohne sie fuehrte "Neu pruefen" ins Leere.
      const pruefen = stufen.freiwillig ? [neuPruefenKnopf()] : [];
      const links = mit("div", "spalte", Mitglied.steckbrief(d.detail, App.t("konto.steckbrief_titel"), true), Mitglied.einrichtung(d.detail, pruefen, arcdpsAktion()));
      const freigaben = d.entscheidungen.fehler
        ? karte(App.t("konto.freigaben_titel"), el("p", "klein", Darstellung.fehlerText(d.entscheidungen.fehler)))
        : freigabenKarte(stufen);
      // "Meine Gilde anmelden" fuer jeden Angemeldeten, auch mit Gilde.
      const rechts = mit("div", "spalte", freigaben, kontoKarte(), OhneGilde.kontoKarte());
      // "Deine Meldungen" (gemeldete Notizen und was daraus wurde) nur, wenn es welche gibt; kommt vom Server nach.
      const meldungen = el("div");
      Mitschauen.eigeneMeldungen().then((k) => (k ? meldungen.replaceWith(k) : meldungen.remove()));
      ziel.append(
        mit("div", "spalten", links, rechts),
        gemeldet(d.tabelle),
        meldungen,
        // Zugeklappt: im ersten Blick stehen Status, Technik und Konto.
        Mitglied.zeitleiste(d.ereignisse, (n) => App.api("konto_ereignisse", n), true),
        Mitglied.hilfesitzungen(d.detail, true),
      );
      Dom.begriffe(ziel, d.begriffe);
    },
  });

  /* Datenschutzhinweis als eigene Seite (nicht im Menue; erreichbar ueber die Seitenleiste und Mein Konto). */
  App.seite({
    id: "datenschutz",
    titelSchluessel: "datenschutz.titel",
    icon: "konto",
    menue: false,
    laden: async () => null,
    async zeichnen(ziel) {
      ziel.innerHTML = App.titelzeile(App.t("datenschutz.titel"));
      const text = el("div", "datenschutz");
      ziel.append(karte(null, text));
      await Datenschutz.zeichnen(text);
    },
  });

  /* Nutzungsbedingungen als eigene Seite; derselbe Text wie im Login-Overlay und auf der Server-Seite /nutzung
     (texte/nutzung.json). */
  App.seite({
    id: "nutzung",
    titelSchluessel: "datenschutz.nutzung",
    icon: "konto",
    menue: false,
    laden: async () => null,
    async zeichnen(ziel) {
      ziel.innerHTML = App.titelzeile(App.t("datenschutz.nutzung"));
      const text = el("div", "datenschutz");
      ziel.append(karte(null, text));
      await Datenschutz.zeichnen(text, "nutzung");
    },
  });

  /* Impressum: steht in der App selbst, damit es auch ohne Internet lesbar ist (Inhalt: Datenschutz.impressum, derselbe
     wie im Login-Overlay). */
  App.seite({
    id: "impressum",
    titelSchluessel: "datenschutz.impressum",
    icon: "konto",
    menue: false,
    laden: async () => null,
    async zeichnen(ziel) {
      ziel.innerHTML = App.titelzeile(App.t("datenschutz.impressum"));
      const text = el("div", "datenschutz");
      ziel.append(karte(null, text));
      await Datenschutz.impressum(text);
    },
  });
})();

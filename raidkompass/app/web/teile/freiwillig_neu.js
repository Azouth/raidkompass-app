/* Fragt "Mehr Infos" neu, wenn jemand sie mit einem alten Text eingeschaltet hat (`freiwillig_neu`). Zwei
   gleichwertige Knoepfe, keiner vorgewaehlt; Nein loescht die Daten beim Server sofort. Bis zur Antwort meldet die
   App nichts davon. Texte per textContent. */

const FreiwilligNeu = (() => {
  const { el, mit, knopf } = Dom;
  const t = (name) => App.t(`freiwillig_neu.${name}`);

  /** Ob die Nachfrage jetzt kommt: Server erreichbar und "Mehr Infos" mit altem Text eingeschaltet. */
  function faellig(stand) {
    return Boolean(stand && stand.zugang === "ok" && stand.mitglied && stand.mitglied.freiwillig_neu);
  }

  /** Der ganze Zustimmungstext als Liste, gleich hier und unter "Mein Konto". */
  function zustimmung() {
    const punkte = ["app", "zuletzt", "zuvor", "einfuehrung", "einrichtung", "arcdps", "groesse", "logs"];
    return [
      el("p", "", App.t("konto.freiwillig_zustimmung")),
      mit("ul", "", ...punkte.map((p) => el("li", "", App.t(`konto.freiwillig_liste.${p}`)))),
      el("p", "", App.t("konto.freiwillig_ende")),
    ];
  }

  /** Teile der Overlay-Karte; `fertig(zugang)` bekommt nach der Antwort den neuen Zugang. */
  function teile(fertig) {
    const meldung = Dom.meldung();
    const knoepfe = mit("div", "zugang-knoepfe kurz-wahl");
    const sperren = (zu) => { for (const k of knoepfe.querySelectorAll("button")) k.disabled = zu; };
    async function antworten(ja) {
      sperren(true);
      const antwort = await App.api("entscheidung_setzen", "freiwillig", ja);
      if (!antwort || antwort.fehler) {
        sperren(false);
        Dom.melden(meldung, Darstellung.fehlerText(antwort ? antwort.fehler : "unerwartet"));
        return;
      }
      fertig(await App.api("zustand"));
    }
    knoepfe.append(knopf(t("ja"), () => antworten(true)), knopf(t("nein"), () => antworten(false)));
    knoepfe.dataset.fokusNeutral = "1"; // Fokus auf den Titel: Enter entscheidet nichts
    return [
      el("p", "zugang-text", t("text")),
      mit("div", "freigabe-zustimmung", ...zustimmung()),
      DatenschutzKurz.links(),
      el("h2", "", t("frage")),
      el("p", "zugang-text klein", t("wahl")),
      knoepfe,
      meldung,
    ];
  }

  return { faellig, teile, zustimmung };
})();

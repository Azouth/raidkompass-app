/* Termine einer Gilde verwalten: Verwalter in "Gilde verwalten", Betreiber im Admin je Gilde. Je Termin Titel,
   Zeit, Belegung, Lead und Status; Absagen und Loeschen mit Rueckfrage. Der Betreiber nennt immer einen Grund (3
   bis 200 Zeichen), den der Ersteller sieht. Ob etwas erlaubt ist, entscheidet der Server; fremde Texte nur per
   Dom.el. */

const TermineVerwalten = (() => {
  const { el, mit, knopf, karte, pill } = Dom;
  const T = TerminTeile;
  const t = (s, w) => App.t(`termine.verwalten.${s}`, w);
  const GRUND_MIN = 3;
  const GRUND_MAX = 200;
  const FARBE = { offen: "gruen", laeuft: "akzent", vorbei: "grau", abgesagt: "rot" };
  let erledigt = null; // Rueckmeldung des Verwalters ueber das Neuzeichnen der Seite hinweg

  function meldungFeld() {
    const p = el("p", "zugang-meldung");
    p.setAttribute("role", "alert");
    p.hidden = true;
    return p;
  }

  /** Eine Zeile je Termin. `aktion(art, termin, grund)` fuehrt aus und gibt die Antwort; `fertig(text)` danach. */
  function zeile(termin, opt, meldung) {
    const text = mit("div", "gl-text", el("strong", "", termin.titel),
      el("div", "klein", t("zeile", {
        zeit: T.zeit(termin.beginn), belegt: T.summe(termin.belegt), plaetze: T.summe(termin.bedarf),
        lead: termin.ersteller_name || "–",
      })));
    const block = mit("div", "tv-termin");
    const frage = (art) => {
      block.querySelector(".gl-ablehnen")?.remove();
      const teile = [el("p", "konto-warnung", t(`${art}_frage`, { titel: termin.titel }))];
      let grund = null;
      if (opt.mitGrund) {
        grund = el("input", "gl-nachricht");
        grund.id = `tv-grund-${termin.id}`;
        grund.maxLength = GRUND_MAX;
        grund.placeholder = t("grund_beispiel");
        const label = el("label", "label", t("grund"));
        label.htmlFor = grund.id;
        teile.push(mit("div", "feld breit", label, grund));
      }
      const los = knopf(t(`${art}_ja`), async () => {
        const g = grund ? grund.value.trim() : "";
        if (grund && g.length < GRUND_MIN) {
          meldung.hidden = false;
          meldung.textContent = t("grund_fehlt");
          grund.focus();
          return;
        }
        los.disabled = true;
        const r = await opt.aktion(art, termin, g);
        los.disabled = false;
        if (r.fehler) {
          meldung.hidden = false;
          meldung.textContent = Darstellung.fehlerText(r.fehler);
          return;
        }
        opt.fertig(t(`${art}_fertig`, { titel: termin.titel }));
      });
      los.classList.add("gefahr");
      const box = mit("div", "gl-ablehnen", ...teile, mit("div", "knoepfe", los, knopf(App.t("konto.abbrechen"), () => box.remove())));
      block.append(box);
      (grund || los).focus();
    };
    const knoepfe = mit("div", "knoepfe",
      termin.status === "offen" ? knopf(t("absagen"), () => frage("absagen")) : null,
      knopf(t("loeschen"), () => frage("loeschen")));
    block.append(mit("div", "gl-zeile", text, pill(App.t(`termine.status.${termin.status}`), FARBE[termin.status] || "grau"), knoepfe));
    return block;
  }

  /** Liste in einen Behaelter; `erledigt`: Rueckmeldung nach der letzten Aktion. */
  function liste(termine, opt, erledigt) {
    const meldung = meldungFeld();
    const teile = erledigt ? [el("p", "gl-erledigt", `✓ ${erledigt}`)] : [];
    if (!termine.length) teile.push(el("p", "klein", t("leer")));
    teile.push(...termine.map((x) => zeile(x, opt, meldung)), meldung);
    return teile;
  }

  /** Verwalter: Karte "Termine der Gilde" aus `termine` (dieselbe Liste wie im Reiter Termine). */
  function karte_(termine) {
    const opt = {
      mitGrund: false,
      aktion: (art, x) => (art === "absagen" ? App.api("termin_absagen", x.id, x.version) : App.api("termin_loeschen", x.id)),
      fertig: (text) => { erledigt = text; App.aktualisieren(); },
    };
    const teile = liste(termine, opt, erledigt);
    erledigt = null;
    return karte(t("titel"), el("p", "klein", t("text_verwalter")), ...teile);
  }

  /** Betreiber: Knopf "Termine ansehen" fuer eine Gilde und der Platz darunter ({knopf, platz}); laedt beim
      Aufklappen und nach jeder Aktion neu. */
  function aufklappen(gilde) {
    const platz = mit("div", "tv-admin");
    const fehler = meldungFeld();
    const laden = async (fertig) => {
      const r = await App.api("admin_termine", gilde.id);
      if (r.fehler) {
        fehler.hidden = false;
        fehler.textContent = Darstellung.fehlerText(r.fehler);
        platz.replaceChildren(fehler);
        return;
      }
      const opt = {
        mitGrund: true,
        aktion: (art, x, grund) => App.api("admin_termin", x.id, art, grund),
        fertig: (text) => laden(text),
      };
      platz.replaceChildren(el("p", "klein", t("text_betreiber")), ...liste(r.termine, opt, fertig));
    };
    const schalter = knopf(t("zeigen"), () => {
      const auf = schalter.getAttribute("aria-expanded") === "true";
      schalter.setAttribute("aria-expanded", String(!auf));
      schalter.textContent = t(auf ? "zeigen" : "verbergen");
      if (auf) platz.replaceChildren();
      else laden(null);
    });
    schalter.setAttribute("aria-expanded", "false");
    schalter.classList.add("tv-schalter");
    return { knopf: schalter, platz };
  }

  return { karte: karte_, aufklappen };
})();

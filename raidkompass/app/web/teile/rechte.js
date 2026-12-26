/* Rechte je Person fuer "Gilde verwalten" und den Admin-Reiter: Haken an heisst "darf", aus heisst "pausiert" mit
   Dauer und Pflicht-Grund. Pausen des Betreibers kann die Gildenleitung nicht aufheben (`nurLesen`). */

const Rechte = (() => {
  const { el, mit, knopf, pill } = Dom;
  const RANG = { mitglied: 0, raidlead: 1, verwalter: 2 };

  const name = (recht) => App.t(`gilde.recht.${recht}`);

  /**
   * Ende einer Pause als Text. Der Server speichert den Folgetag in UTC; gezeigt wird der gewaehlte Kalendertag, in
   * Ortszeit wuerde der Folgetag erscheinen.
   */
  function bisText(bis) {
    if (!bis) return App.t("gilde.unbefristet");
    const tag = new Date(new Date(bis).getTime() - 1).toISOString().slice(0, 10);
    return App.t("gilde.bis", { datum: Darstellung.tag(`${tag}T12:00:00`) });
  }

  /** Pills der pausierten Rechte; Dauer und Grund stehen im Tooltip (der Grund einer Betreiber-Pause fehlt fuer Verwalter). */
  function pills(pausen) {
    return Object.entries(pausen || {}).map(([recht, p]) => {
      const pi = pill(`${name(recht)}: ${App.t("gilde.pausiert_kurz")}`, "gelb", "‖");
      pi.title = [bisText(p.bis), p.grund ? App.t("gilde.grund_ist", { grund: p.grund }) : App.t("gilde.vom_team")].join(" · ");
      return pi;
    });
  }

  function pauseFormular(id, recht, box, speichern, grundMax, wer) {
    const bis = el("input");
    bis.type = "date";
    bis.id = `pause-bis-${id}-${recht}`;
    bis.min = new Date().toISOString().slice(0, 10);
    const grund = el("input");
    grund.id = `pause-grund-${id}-${recht}`;
    grund.maxLength = grundMax;
    grund.placeholder = App.t("gilde.grund_beispiel");
    const feld = (eingabe, text) => {
      const l = el("label", "label", text);
      l.htmlFor = eingabe.id;
      return mit("div", "feld", l, eingabe);
    };
    const los = knopf("", () => speichern(los, recht, false, bis.value || null, grund.value.trim()), true);
    // Der Knopf nennt das Ende, damit ein leeres Datum nicht versehentlich unbefristet pausiert.
    const beschriften = () => {
      los.textContent = bis.value
        ? App.t("gilde.pausieren_bis", { datum: App.datum(`${bis.value}T12:00:00`) })
        : App.t("gilde.pausieren_unbefristet");
      los.disabled = !grund.value.trim();
    };
    bis.addEventListener("input", beschriften);
    grund.addEventListener("input", beschriften);
    beschriften();
    const form = mit("div", "gilde-pause-form", feld(bis, App.t("gilde.pause_bis")), feld(grund, App.t("gilde.grund")),
      mit("div", "knoepfe", los, knopf(App.t("konto.abbrechen"), () => { box.checked = true; form.remove(); })),
      el("p", "klein grau", App.t("gilde.pause_hinweis", { name: wer })));
    setTimeout(() => grund.focus(), 0);
    return form;
  }

  /**
   * Haken je Recht fuer eine Person; `speichern(...)` schickt die Aenderung, `nurLesen(pause)` sperrt einen Haken.
   */
  function haken(m, liste, speichern, grundMax, nurLesen = (p) => p.von === "betreiber") {
    return mit("div", "gilde-rechte", ...liste.map(({ recht, rolle_min: min }) => {
      const passt = !min || (RANG[m.rolle] ?? -1) >= RANG[min];
      const pause = (m.pausen || {})[recht];
      const gesperrt = Boolean(pause) && nurLesen(pause);
      const box = el("input");
      box.type = "checkbox";
      box.id = `recht-${m.id}-${recht}`;
      box.checked = passt && !pause;
      box.disabled = !passt || gesperrt;
      const label = mit("label", "zugang-haken", box, el("span", "", name(recht)));
      label.htmlFor = box.id;
      let info = App.t(`gilde.recht_text.${recht}`);
      if (!passt) info = App.t("gilde.recht_ab", { rolle: Mitglied.rolleText(min) });
      else if (gesperrt) info = App.t("gilde.vom_team_bis", { bis: bisText(pause.bis) });
      else if (pause) info = `${App.t("gilde.pausiert_kurz")} ${bisText(pause.bis)}${pause.grund ? ` · ${pause.grund}` : ""}`;
      const zeile = mit("div", "gilde-recht", label, el("span", "klein grau", info));
      box.addEventListener("change", () => {
        zeile.querySelector(".gilde-pause-form")?.remove();
        if (box.checked) speichern(box, recht, true, null, null);
        else zeile.append(pauseFormular(m.id, recht, box, speichern, grundMax, m.name));
      });
      return zeile;
    }));
  }

  return { pills, haken, bisText, name };
})();

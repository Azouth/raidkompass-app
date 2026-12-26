/* Charakter- und Vorlagenwahl als Auswahlfelder fuer "Mein Charakter" und "Raid-Builds".
   - `CharakterWahl.feld(id, beschriftung, optionen, wert, wechsel)`
   - `CharakterWahl.charakterFeld(id, charaktere, name, wechsel)`
   - `CharakterWahl.klasse(id)`: deutscher Klassenname, sonst die ID. */

const CharakterWahl = (() => {
  const { el, mit } = Dom;

  /** Auswahlfeld mit Beschriftung. */
  function feld(id, beschriftung, optionen, wert, wechsel) {
    const wahl = el("select");
    wahl.id = id;
    wahl.append(...optionen.map(([w, text]) => { const o = el("option", "", text); o.value = String(w); return o; }));
    wahl.value = String(wert);
    // Lange Namen: der ganze Text steht auch im Tooltip, falls das Feld schmaler ist.
    wahl.title = wahl.selectedOptions[0] ? wahl.selectedOptions[0].textContent : "";
    wahl.addEventListener("change", () => wechsel(wahl.value));
    const label = el("label", "label", beschriftung);
    label.htmlFor = id;
    return mit("div", "feld", label, wahl);
  }

  /** Deutscher Klassenname aus de.json, ohne Eintrag die ID. */
  function klasse(k) {
    const de = App.t(`charakter.klassen.${k}`);
    return de.startsWith("charakter.") ? k : de;
  }

  /** Auswahl der Charaktere als "Name · Klasse". */
  function charakterFeld(id, charaktere, name, wechsel) {
    const optionen = charaktere.map((c) => [c.name, `${c.name} · ${klasse(c.klasse)}`]);
    return feld(id, App.t("charakter.charakter_feld"), optionen, name, wechsel);
  }

  return { feld, klasse, charakterFeld };
})();

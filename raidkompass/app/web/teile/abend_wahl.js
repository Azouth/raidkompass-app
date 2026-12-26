/* "Raid-Abend von ..." im Kopf des Boss-Guides waehlen. Das Element bleibt je Ansicht dasselbe und wird an Ort und
   Stelle gefuellt, damit der Guide nicht neu zeichnet. Der Vorschlag "Laut Log bist du bei ..." kommt aus Python;
   die Seite wechselt nie von selbst. Im Spiegel einer Hilfesitzung fehlt die Wahl: sie zeigte die Abende des
   Admins. */

const AbendWahl = (() => {
  const t = (schluessel, werte) => App.t(`abend_wahl.${schluessel}`, werte);

  // Je Ansicht ihr Element und was nach einer Wahl geschieht; Stand und abgelehnte Vorschlaege gelten fuer die ganze
  // Sitzung der App.
  const elemente = new WeakMap();
  const nachWahl = new WeakMap();
  const merk = { abende: [], gewaehlt: null, treffer: [], abgelehnt: new Set() };

  const el = (tag, klasse, text) => {
    const e = document.createElement(tag);
    if (klasse) e.className = klasse;
    if (text !== undefined) e.textContent = text;
    return e;
  };

  const imSpiegel = (ansicht) => Boolean(ansicht.bereich && ansicht.bereich.closest(".spiegel-flaeche"));

  /** Nummer und Name der Abende aus der Antwort; alles andere faellt weg. */
  function abendeAus(roh) {
    return (Array.isArray(roh) ? roh : [])
      .filter((a) => a && Number.isInteger(a.id) && typeof a.lead_name === "string")
      .map((a) => ({ id: a.id, name: a.lead_name }));
  }

  /** Wahl an Python melden; bei Erfolg zeichnet sich die Wahl neu und der Plan wird geholt. */
  async function waehlen(ansicht, id) {
    const antwort = await App.api("abend_waehlen", id);
    if (!antwort || antwort.ok !== true) return;
    merk.gewaehlt = id;
    merk.treffer = merk.treffer.filter((x) => x.id !== id);
    zeichnen(ansicht);
    nachWahl.get(ansicht)();
  }

  function auswahl(ansicht) {
    const feld = el("div", "feld");
    const beschriftung = el("label", "label", t("label"));
    beschriftung.htmlFor = "gd-abend-wahl";
    const liste = document.createElement("select");
    liste.id = "gd-abend-wahl";
    const keiner = el("option", "", t("keiner"));
    keiner.value = "";
    liste.append(keiner);
    for (const a of merk.abende) {
      const o = el("option", "", t("von", { name: a.name }));
      o.value = String(a.id);
      liste.append(o);
    }
    liste.value = merk.gewaehlt === null ? "" : String(merk.gewaehlt);
    liste.addEventListener("change", () => waehlen(ansicht, liste.value === "" ? null : Number(liste.value)));
    feld.append(beschriftung, liste);
    return feld;
  }

  function vorschlag(ansicht, treffer) {
    const zeile = el("p", "klein gd-abend-vorschlag");
    zeile.setAttribute("role", "status");
    zeile.append(el("span", "", t("vorschlag", { name: treffer.name })));
    const ja = el("button", "knopf akzent", t("wechseln"));
    ja.type = "button";
    ja.addEventListener("click", () => waehlen(ansicht, treffer.id));
    const nein = el("button", "knopf", t("nein"));
    nein.type = "button";
    nein.addEventListener("click", () => {
      merk.abgelehnt.add(treffer.id);
      merk.treffer = merk.treffer.filter((x) => x.id !== treffer.id);
      zeichnen(ansicht);
    });
    zeile.append(ja, nein);
    return zeile;
  }

  /** Fuellt das Element der Ansicht: nichts ohne laufenden Abend, sonst Auswahl und Vorschlaege. */
  function zeichnen(ansicht) {
    const huelle = elemente.get(ansicht);
    if (!huelle) return;
    if (imSpiegel(ansicht) || merk.abende.length === 0) {
      huelle.replaceChildren();
      return;
    }
    huelle.replaceChildren(auswahl(ansicht), ...merk.treffer.map((x) => vorschlag(ansicht, x)));
  }

  /** Haken fuer `seiten/guide.js`: Liste und Vorschlag holen, dann an Ort und Stelle neu zeichnen. */
  async function laden(ansicht) {
    if (imSpiegel(ansicht)) return;
    const liste = await App.api("abende");
    if (!liste || liste.fehler) return;
    merk.abende = abendeAus(liste.abende);
    merk.gewaehlt = Number.isInteger(liste.gewaehlt) ? liste.gewaehlt : null;
    merk.treffer = [];
    if (merk.abende.length) {
      const antwort = await App.api("abend_vorschlag");
      const treffer = antwort && Array.isArray(antwort.treffer) ? abendeAus(antwort.treffer.map((x) => ({ id: x && x.id, lead_name: x && x.lead_name }))) : [];
      merk.treffer = treffer.filter((x) => !merk.abgelehnt.has(x.id) && x.id !== merk.gewaehlt);
    }
    zeichnen(ansicht);
  }

  /**
   * Haken fuer den Kopf des Guides: das Element dieser Ansicht. `beiWahl` laeuft nach einer Wahl; im Guide laedt es
   * den Plan neu.
   */
  function kopf(ansicht, beiWahl = () => LeadPlan.laden(ansicht)) {
    if (!elemente.has(ansicht)) {
      elemente.set(ansicht, el("div", "gd-abend"));
      nachWahl.set(ansicht, beiWahl);
      zeichnen(ansicht);
    }
    return elemente.get(ansicht);
  }

  return { laden, kopf };
})();

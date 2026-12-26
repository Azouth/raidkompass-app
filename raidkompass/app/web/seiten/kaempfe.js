/* Kaempfe als aufklappbare Leisten je Raid-Wing, Kategorie und fuer wartende Logs. Aufgeklappt stehen die Bosse
   als Kacheln, ein Klick zeigt die Versuche, ein weiterer die Auswertung. Das Suchfeld filtert die Bosse und
   klappt Treffer auf. */

(() => {
  // Zustand bleibt beim Neuzeichnen und bei der Rueckkehr aus der Auswertung erhalten, nicht ueber einen Neustart.
  // `suchAuf`: von der Suche aufgeklappte Leisten, sie gehen beim Leeren der Suche wieder zu.
  const zustand = {
    kategorie: null, nurKills: false, offen: new Set(), auf: new Set(), suchAuf: new Set(), suche: "", sucheFokus: false, meldung: null,
  };
  const FILTER_BEGRIFFE = { Golem: "golem", Raid: "raid", "Raid Encounter": "raid_encounter", Fraktal: "fraktal" };
  const SUCHE_MS = 150; // Pause nach dem Tippen, bevor neu gezeichnet wird
  let letzte = []; // Bossgruppen der letzten Zeichnung: daraus findet die Suche ihre Treffer
  let tippen = null;

  /**
   * Punktstreifen der letzten Versuche, aeltester links: ● Kill, ○ Wipe. `ergebnisse` ist eine Liste von true/false;
   * fehlt sie oder ist sie leer, nichts.
   */
  function punkte(ergebnisse) {
    const reihe = Array.isArray(ergebnisse) ? ergebnisse.filter((e) => typeof e === "boolean") : [];
    if (!reihe.length) return "";
    const worte = reihe.map((e) => App.t(e ? "kaempfe.kill_wort" : "kaempfe.wipe_wort")).join(", ");
    return `<span class="mono kp-punkte" role="img" aria-label="${App.th("kaempfe.punkte", { liste: worte })}" title="${App.th("kaempfe.punkte", { liste: worte })}">${reihe.map((e) => (e ? "●" : "○")).join("")}</span>`;
  }

  /** "1 Versuch" oder "49 Versuche" */
  function versucheText(n) {
    return n === 1 ? App.t("kaempfe.versuch") : App.t("kaempfe.versuche", { n: App.zahl(n) });
  }

  /** "49 Versuche · 25 Kills" */
  function zahlen(versuche, kills) {
    return [versucheText(versuche), kills === 1 ? App.t("kaempfe.kill") : App.t("kaempfe.kills", { n: App.zahl(kills) })].join(" · ");
  }

  /** Anfangsbuchstaben ab zwei Woertern ("Qadim the Peerless" -> "qtp"): so schreiben Spieler die Bosse oft ab. */
  function kuerzel(name) {
    const woerter = String(name).split(/[\s-]+/).filter((w) => /^[a-z]/i.test(w));
    return woerter.length > 1 ? woerter.map((w) => w[0]).join("").toLowerCase() : "";
  }

  /** Passt der Boss `b` zur Suche `s` (klein geschrieben)? Name oder Kuerzel enthalten sie. */
  function passt(b, s) {
    return `${String(b.name).toLowerCase()} ${kuerzel(b.name)}`.includes(s);
  }

  /** Kachel eines Bosses wie in den Boss-Guides: Name, Zahlen, letzter Termin, unten der Punktstreifen. */
  function bossKachel(b, offen, treffer) {
    return `<button class="gd-boss boss-kachel ${offen ? "offen" : ""} ${treffer ? "treffer" : ""}" data-boss="${App.esc(b.boss_id)}" aria-expanded="${offen}">
      <span class="gd-boss-name">${App.esc(b.name)}</span>
      <span class="kp-kachel-text"><span>${App.esc(zahlen(b.versuche, b.kills))}</span>
      <span class="grau">${App.th("kaempfe.letzter", { datum: Darstellung.datum(b.letzter) })}</span></span>
      ${punkte(b.ergebnisse)}
    </button>`;
  }

  /** Kacheln einer Bossgruppe, darunter die Versuche jedes offenen Bosses mit seinem Namen. */
  function bossKacheln(bosse, versuche, offen, suche) {
    const kacheln = bosse.map((b) => bossKachel(b, offen.includes(b.boss_id), suche && passt(b, suche))).join("");
    const listen = bosse.filter((b) => offen.includes(b.boss_id))
      .map((b) => `<div class="kp-versuche"><div class="label">${App.esc(b.name)}</div>${versucheTabelle(versuche[b.boss_id])}</div>`).join("");
    return `<div class="gd-wing">${kacheln}</div>${listen}`;
  }

  /** Aufschrift einer Leiste: "Wing 1: Spirit Vale" (Namen aus den Boss-Guides), sonst "Wing 9", ohne Wing der Name
   * der Kategorie ("Fraktale") oder bei Raids "Weitere". */
  function gruppenName(kategorie, nr) {
    if (!nr) return kategorie === "Raid" ? App.t("kaempfe.ohne_wing") : App.t(`kaempfe.kategorie_titel.${kategorie}`);
    const schluessel = `guides.wing_namen.${nr}`;
    const name = App.t(schluessel);
    return name === schluessel ? App.t("kaempfe.wing", { n: nr }) : App.t("guides.wing", { nr, name });
  }

  /** Tabelle der Versuche an einem Boss; jede Spalte laesst sich sortieren. */
  function versucheTabelle(daten) {
    if (!daten || daten.fehler) return `<div class="klein" style="padding:8px 14px">${App.esc(daten ? daten.fehler : "")}</div>`;
    const zeilen = daten.zeilen.map((z) => `<tr class="klick" data-kampf="${App.esc(z.id)}" tabindex="0">
      <td class="mono" data-wert="${Date.parse(z.start_utc)}">${Darstellung.datum(z.start_utc, true)}</td><td>${Darstellung.modusPill(z.modus, false)}</td>
      <td>${Darstellung.ergebnisPill(z.erfolg, false)}</td><td class="mono r" data-wert="${App.esc(z.dauer_ms)}">${Darstellung.dauer(z.dauer_ms)}</td>
      <td>${App.esc(z.spezialisierung ?? "–")}</td>
      <td class="mono r" data-wert="${App.esc(z.boss_dps)}">${z.boss_dps === null ? "–" : App.zahl(z.boss_dps)}</td>
      <td class="mono r" data-wert="${App.esc(z.gegen_median)}">${z.massstab === "unklar"
        ? `<span class="pill grau">${App.begriff("rolle_unklar", App.t("kaempfe.rolle_unklar"), true, false)}</span>` : Darstellung.prozent(z.gegen_median)}</td></tr>`).join("");
    // Kaempfe mit unklarer Rolle zaehlen in keiner Verlaufsreihe; Bestaetigen auf der Kampfseite holt sie hinein.
    const unklar = daten.zeilen.filter((z) => z.massstab === "unklar").length;
    const hinweis = unklar ? `<div class="klein" style="padding:8px 14px">${App.th(Darstellung.jeZahl("kaempfe.rolle_unklar_hinweis", unklar), { n: App.zahl(unklar) })}</div>` : "";
    const mehr = daten.gesamt > daten.zeilen.length
      ? `<div class="klein" style="padding:8px 14px">${App.th(Darstellung.jeZahl("kaempfe.mehr", daten.gesamt - daten.zeilen.length), { n: App.zahl(daten.gesamt - daten.zeilen.length) })}</div>` : "";
    return `<div class="quer"><table class="tabelle dicht versuche" data-sortierbar="versuche"><thead><tr>
      <th data-sort="zahl">${App.th("kaempfe.spalte_datum")}</th><th data-sort="text">${App.begriff("modus", App.t("kaempfe.spalte_modus"), false, true)}</th>
      <th data-sort="text">${App.begriff("ergebnis", App.t("kaempfe.spalte_ergebnis"), false, true)}</th>
      <th class="r" data-sort="zahl">${App.th("kaempfe.spalte_dauer")}</th><th data-sort="text">${App.begriff("spezialisierung", App.t("kaempfe.spalte_spez"), false, true)}</th>
      <th class="r" data-sort="zahl">${App.begriff("boss_dps", App.t("kaempfe.spalte_dps"), true, true)}</th><th class="r" data-sort="zahl">${App.begriff("gegen_median", App.t("kaempfe.spalte_median"), true, true)}</th>
      </tr></thead><tbody>${zeilen}</tbody></table></div>${hinweis}${mehr}`;
  }

  /** Eine aufklappbare Leiste mit Kopf (`rechts`: Zahlen oder Pill) und Inhalt, der nur aufgeklappt im DOM steht. */
  function leiste(schluessel, titel, rechts, auf, inhalt) {
    return `<div class="wing"><button class="gd-boss wing-leiste ${auf ? "offen" : ""}" data-wing="${App.esc(schluessel)}" aria-expanded="${auf}">
      <span class="aufklapp" aria-hidden="true">›</span><span class="gd-boss-name">${App.esc(titel)}</span>${rechts}</button>
      ${auf ? `<div class="kp-inhalt">${inhalt()}</div>` : ""}</div>`;
  }

  /** Bossgruppen (je Kategorie und Wing) der sichtbaren Kategorien, in der Reihenfolge der Daten. */
  function gruppen(kategorien) {
    return kategorien.flatMap((k) => k.wings.map((w) => ({
      schluessel: `${k.name}|${w.wing ?? ""}`, kategorie: k.name, titel: gruppenName(k.name, w.wing), bosse: w.bosse,
    })));
  }

  /** Leiste einer Bossgruppe: Kopf mit Versuchen, Kills und letztem Termin, aufgeklappt die Kacheln. */
  function bossLeiste(g, versuche, offen, auf, suche) {
    const summe = (feld) => g.bosse.reduce((n, b) => n + (Number(b[feld]) || 0), 0);
    const letzter = g.bosse.map((b) => b.letzter).filter(Boolean).sort().pop();
    const rechts = `<span class="kp-kachel-text"><span>${App.esc(zahlen(summe("versuche"), summe("kills")))}</span>
      <span class="grau">${App.th("kaempfe.letzter", { datum: Darstellung.datum(letzter) })}</span></span>`;
    return leiste(g.schluessel, g.titel, rechts, auf, () => bossKacheln(g.bosse, versuche, offen, suche));
  }

  /** Leiste mit den naechsten wartenden Logs; ein Klick auf ein Log zieht es nach vorn. */
  function wartetLeiste(liste, status, auf) {
    if (!liste.length) return "";
    const inhalt = () => `<div class="klein" style="margin:10px 0 8px">${App.th("kaempfe.wartet_text")}</div>
      <table class="tabelle dicht"><tbody>${liste.map((l) => `<tr class="klick" data-vorziehen="${App.esc(l.id)}" tabindex="0"><td>${App.esc(l.ordner)}</td>
      <td class="mono">${Darstellung.datum(l.zeit, true)}</td>
      <td class="r">${l.vorgezogen ? `<span class="pill akzent">${App.th("kaempfe.vorgezogen")}</span>` : `<span class="klein grau">${App.th("kaempfe.vorziehen")}</span>`}</td></tr>`).join("")}</tbody></table>`;
    return leiste("logs|wartet", App.t("kaempfe.wartet_titel"), `<span class="pill gelb">${App.zahl(status.wartend + status.laeuft)}</span>`, auf, inhalt);
  }

  /** Leiste mit abgelehnten und fehlerhaften Logs; die Zahl steht rot im Kopf. */
  function problemLeiste(liste, auf) {
    if (!liste.length) return "";
    const inhalt = () => `<div class="klein" style="margin:10px 0 8px">${App.th("kaempfe.problem_text")}</div>
      <table class="tabelle dicht"><tbody>${liste.map((l) => `<tr><td>${App.esc(l.ordner)}</td><td class="mono klein">${App.esc(l.datei)}</td>
      <td>${App.esc(App.t(`gruende.${l.grund}`) === `gruende.${l.grund}` ? l.grund : App.t(`gruende.${l.grund}`))}</td>
      <td class="r"><button class="knopf" data-erneut="${App.esc(l.id)}">${App.th("kaempfe.erneut")}</button></td></tr>`).join("")}</tbody></table>`;
    return leiste("logs|probleme", App.t("kaempfe.problem_titel"), `<span class="pill rot">${App.zahl(liste.length)}</span>`, auf, inhalt);
  }

  /** Zeile ueber den Leisten: Suchfeld und, waehrend gesucht wird, die Zahl der Treffer. */
  function suchZeile(suche, treffer) {
    const text = !suche ? "" : !treffer ? App.th("kaempfe.kein_treffer")
      : App.th(treffer === 1 ? "kaempfe.treffer_eins" : "kaempfe.treffer", { n: App.zahl(treffer) });
    return `<div class="gd-liste-leiste"><input id="kp-suche" class="gd-suche" type="search" maxlength="40" value="${App.esc(suche)}"
      placeholder="${App.th("guides.suche")}" aria-label="${App.th("guides.suche")}"><span class="klein" aria-live="polite">${text}</span></div>`;
  }

  /**
   * Alle Leisten der Seite. `auf` ist null, wenn die Daten keine Auswahl mitbringen (Spiegelansicht eines Mitglieds
   * mit aelterer App): dann ist alles offen wie dort. Waehrend gesucht wird, stehen nur Gruppen mit Treffern da.
   */
  function leisten(d, kategorien, z) {
    const auf = Array.isArray(z.wings_auf) ? new Set(z.wings_auf) : null;
    const istAuf = (schluessel) => auf === null || auf.has(schluessel);
    const suche = String(z.suche || "").trim().toLowerCase();
    const alle = gruppen(kategorien);
    const sichtbar = suche ? alle.filter((g) => g.bosse.some((b) => passt(b, suche))) : alle;
    const treffer = sichtbar.reduce((n, g) => n + g.bosse.filter((b) => passt(b, suche)).length, 0);
    const teil = (liste) => liste.map((g) => bossLeiste(g, d.versuche, z.offen, istAuf(g.schluessel), suche)).join("");
    const raid = sichtbar.filter((g) => g.kategorie === "Raid");
    const weitere = sichtbar.filter((g) => g.kategorie !== "Raid");
    const logs = suche ? "" : wartetLeiste(d.wartende, d.status, istAuf("logs|wartet")) + problemLeiste(d.probleme, istAuf("logs|probleme"));
    const kopf = (text) => `<div class="gd-gruppe"><span>${text}</span></div>`;
    return (alle.length ? suchZeile(String(z.suche || ""), treffer) : "")
      // "Wing" erklaert das "?" an der Ueberschrift; neben einer Leiste machte es sie kuerzer als die anderen.
      + (raid.length ? kopf(App.begriff("wing", App.t("kaempfe.kategorie_titel.Raid"))) + teil(raid) : "")
      + (weitere.length ? kopf(App.th("kaempfe.weitere_titel")) + teil(weitere) : "")
      + (logs ? kopf(App.th("kaempfe.logs_titel")) + logs : "");
  }

  /** Klappt eine Leiste auf oder zu; zu schliesst auch die Bosse darin (sonst laedt jede Aktualisierung sie weiter). */
  function umschalten(schluessel, element) {
    if (zustand.auf.has(schluessel) || zustand.suchAuf.has(schluessel)) {
      zustand.auf.delete(schluessel);
      zustand.suchAuf.delete(schluessel);
      element.closest(".wing").querySelectorAll("[data-boss]").forEach((k) => zustand.offen.delete(Number(k.dataset.boss)));
    } else zustand.auf.add(schluessel);
  }

  /** Neue Suche: passende Gruppen klappen auf (nur solange gesucht wird). */
  function suchen(text) {
    zustand.suche = text;
    const s = text.trim().toLowerCase();
    zustand.suchAuf = new Set(s ? letzte.filter((g) => g.bosse.some((b) => passt(b, s))).map((g) => g.schluessel) : []);
  }

  App.seite({
    id: "kaempfe",
    titelSchluessel: "nav.kaempfe",
    icon: "kaempfe",
    aktualisieren: true,
    async laden() {
      const [bosse, status, probleme, wartende] = await Promise.all([
        App.api("kaempfe_bosse", zustand.nurKills), App.api("import_status"), App.api("problem_logs"), App.api("wartende_logs"),
      ]);
      const versuche = {};
      await Promise.all([...zustand.offen].map(async (id) => { versuche[id] = await App.api("kaempfe_boss", id, zustand.nurKills); }));
      // Filter und offene Bosse gehen mit den Daten: so zeichnet die Spiegelansicht des Admins dasselbe Bild
      // (Schluessel klein mit Unterstrich, der Server nimmt nur solche an).
      const ansicht = {
        kategorie: zustand.kategorie, nur_kills: zustand.nurKills, offen: [...zustand.offen],
        wings_auf: [...new Set([...zustand.auf, ...zustand.suchAuf])], suche: zustand.suche, meldung: zustand.meldung,
      };
      return { bosse, status, probleme, wartende, versuche, ansicht };
    },
    zeichnen(el, seite, d) {
      if (d.bosse.fehler) {
        el.innerHTML = App.titelzeile(App.t("nav.kaempfe"), App.t("kaempfe.unter")) + Darstellung.fehlerKarte(d.bosse.fehler);
        return;
      }
      const kategorien = d.bosse.kategorien;
      const z = d.ansicht;
      const chip = (name, an, daten) => `<div class="chip ${an ? "an" : ""}" tabindex="0" role="button" ${daten}>${name}</div>`;
      const rechts = [
        chip(App.th("kaempfe.alle"), z.kategorie === null, 'data-kategorie=""'),
        // Golem und Raid sind fuer Neue unklar: "?" mit Erklaerung (Funde anfaenger-pruefer Schritt 16).
        ...kategorien.map((k) => chip(FILTER_BEGRIFFE[k.name] ? App.begriff(FILTER_BEGRIFFE[k.name], App.t(`kaempfe.kategorie.${k.name}`)) : App.th(`kaempfe.kategorie.${k.name}`),
          z.kategorie === k.name, `data-kategorie="${App.esc(k.name)}"`)),
        chip(App.begriff("kill", App.t("kaempfe.nur_kills")), z.nur_kills, 'data-kills="1"'),
        `<button class="knopf" data-aktion="datei">${App.th("kaempfe.datei_waehlen")}</button>`,
      ].join("");
      const sichtbar = kategorien.filter((k) => z.kategorie === null || k.name === z.kategorie);
      letzte = gruppen(sichtbar);
      // Ganz ohne Kampf fuehrt ein Knopf zum Weg zum Test-Golem (Startseite), statt ihn hier zu wiederholen.
      const ersterLog = kategorien.length ? "" : `<div class="knoepfe"><button class="knopf akzent" data-aktion="erster">${App.th("kaempfe.erster_log")}</button></div>`;
      const leer = sichtbar.length ? "" : `<section class="karte anim klein">${App.th(kategorien.length ? "kaempfe.leer_filter" : "kaempfe.leer")}${ersterLog}</section>`;
      // Neuzeichnen (neues Log, Suche) ersetzt das Suchfeld: wer gerade tippt, bleibt darin.
      const fokus = zustand.sucheFokus || document.activeElement?.id === "kp-suche";
      zustand.sucheFokus = false;
      el.innerHTML = App.titelzeile(App.t("nav.kaempfe"), z.meldung || App.t("kaempfe.unter"), rechts)
        + `<div class="gitter">${Darstellung.hinweisKarte(d.status)}${Darstellung.auswertungsKarte(d.status)}${leer}
          <section class="kp-liste anim">${leisten(d, sichtbar, z)}</section></div>`;
      const feld = el.querySelector("#kp-suche");
      if (fokus && feld) {
        feld.focus();
        feld.setSelectionRange(feld.value.length, feld.value.length);
      }
      if (feld) {
        feld.oninput = () => {
          suchen(feld.value);
          clearTimeout(tippen);
          tippen = setTimeout(() => App.aktualisieren(), SUCHE_MS);
        };
        feld.onkeydown = (e) => {
          const s = feld.value.trim().toLowerCase();
          if (e.key === "Escape" && feld.value) {
            e.preventDefault();
            suchen("");
          } else if (e.key === "Enter" && s) {
            // Erster Treffer in der Reihenfolge der Seite: seine Leiste bleibt auch nach der Suche offen.
            const g = letzte.find((x) => x.bosse.some((b) => passt(b, s)));
            if (!g) return;
            zustand.auf.add(g.schluessel);
            zustand.offen.add(Number(g.bosse.find((b) => passt(b, s)).boss_id));
          } else return;
          clearTimeout(tippen);
          zustand.sucheFokus = true;
          App.aktualisieren();
        };
      }

      App.sortierbar(el);

      el.onclick = async (e) => {
        const ziel = e.target.closest("[data-wing],[data-boss],[data-kampf],[data-kategorie],[data-kills],[data-vorziehen],[data-erneut],[data-aktion]");
        if (!ziel) return;
        const ds = ziel.dataset;
        if (ds.aktion !== "datei") zustand.meldung = null;
        if (ds.aktion === "erster") {
          App.oeffnen("start");
          return;
        }
        if (ds.wing !== undefined) {
          umschalten(ds.wing, ziel);
          App.aktualisieren();
        } else if (ds.boss) {
          const id = Number(ds.boss);
          if (zustand.offen.has(id)) zustand.offen.delete(id); else zustand.offen.add(id);
          App.aktualisieren();
        } else if (ds.kampf) {
          App.oeffnen("kampf", { kampf_id: Number(ds.kampf) });
        } else if (ds.kategorie !== undefined) {
          zustand.kategorie = ds.kategorie || null;
          App.aktualisieren();
        } else if (ds.kills) {
          zustand.nurKills = !zustand.nurKills;
          App.aktualisieren();
        } else if (ds.vorziehen) {
          await App.api("log_vorziehen", Number(ds.vorziehen));
          App.aktualisieren();
        } else if (ds.erneut) {
          await App.api("log_erneut", Number(ds.erneut));
          App.aktualisieren();
        } else if (ds.aktion === "datei") {
          const r = await App.api("log_datei_waehlen");
          if (r.ok) zustand.meldung = App.t(r.status === "fertig" ? "kaempfe.datei_schon" : "kaempfe.datei_ok");
          else if (r.grund === "kein_log") zustand.meldung = App.t("kaempfe.datei_kein_log");
          else if (r.fehler) zustand.meldung = App.t(`fehler.${r.fehler}`);
          App.aktualisieren();
        }
      };
      el.onkeydown = (e) => {
        if (e.key === "Enter" || e.key === " ") {
          const ziel = e.target.closest("[data-kampf],[data-kategorie],[data-kills],[data-vorziehen]");
          if (ziel) { e.preventDefault(); ziel.click(); }
        }
      };
    },
  });
})();

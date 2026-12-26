/* Unterreiter "Woche" von Mein Charakter: Reset-Countdown, Raids, Gewoelbe des Zauberers, Tagesfraktale und
   Kontostaende aus `woche()`. Unbekanntes steht als Satz da, nie als 0; Werte von vor dem Reset tragen "Vorwoche".
   Namen von ArenaNet nur per textContent. */

const CharakterWoche = (() => {
  const { el, mit, karte, pill } = Dom;
  const t = (schluessel, werte) => App.t(`charakter_woche.${schluessel}`, werte);
  let uhr = null; // Zeitgeber des Countdowns, nur solange die Karte im Fenster steht

  /** Seitendaten der Woche (kontoweit). */
  function laden() {
    return App.api("woche");
  }

  /** Restzeit bis `ziel` (Sekunden seit 1970) als "5 Std. 12 Min." oder "2 T. 3 Std.". */
  function restzeit(ziel) {
    const min = Math.max(0, Math.floor((ziel - Date.now() / 1000) / 60));
    if (min < 1) return t("gleich");
    const std = Math.floor(min / 60);
    if (std >= 24) return t("tage_std", { tage: Math.floor(std / 24), std: std % 24 });
    return std ? t("std_min", { std, min: min % 60 }) : t("min", { min });
  }

  /** Wochentag und Uhrzeit in der Zeitzone des PCs, z. B. "Mo., 08:30". */
  function wann(sekunden) {
    return App.datum(sekunden * 1000, { weekday: "short", hour: "2-digit", minute: "2-digit" });
  }

  function datum(sekunden) {
    return App.datum(sekunden * 1000, { day: "2-digit", month: "2-digit", year: "numeric" });
  }

  /** Satz zum Status eines Teils ohne (oder mit veralteten) Daten; null, wenn alles gut ist. Fehlende Haken
      nur kurz: den ganzen Satz mit allen Haken sagt die Seite einmal oben. */
  function statusSatz(teil) {
    if (teil.status === "recht_fehlt") {
      return t(teil.fehlende_rechte.length > 1 ? "braucht_rechte" : "braucht_recht", { liste: CharakterRechte.liste(teil.fehlende_rechte) });
    }
    if (teil.status === "laedt") return App.t("charakter.laedt");
    if (teil.status !== "ok") {
      const text = App.t(`charakter.status.${teil.status}`);
      return text.startsWith("charakter.") ? App.t("charakter.status.fehler") : text;
    }
    return teil.vor_reset ? t("vor_reset") : null;
  }

  function satz(text, klasse = "klein") {
    return text ? el("p", klasse, text) : null;
  }

  /** Kartentitel mit "?" und Erklaerung. */
  function titelMitHilfe(wort, erklaerung) {
    return mit("div", "karte-titel", Dom.begriffMitText(wort, erklaerung));
  }

  /** Kachel; `bis` (Sekunden seit 1970) macht den Wert zum Countdown. */
  function kachel(label, wert, text, bis = null) {
    const w = el("div", "wert", wert);
    if (bis !== null) w.dataset.bis = String(bis);
    return mit("div", "kachel", el("div", "label", label), w, el("div", "text", text));
  }

  function resetKarte(reset) {
    return karte(t("reset_titel"), mit("div", "kacheln ch-wo-reset",
      kachel(t("tag"), restzeit(reset.tag_naechster), t("um", { wann: wann(reset.tag_naechster) }), reset.tag_naechster),
      kachel(t("woche"), restzeit(reset.woche_naechster), t("um", { wann: wann(reset.woche_naechster) }), reset.woche_naechster)));
  }

  /** Pill zum Stand eines Fluegels: Zeichen und Wort, nie nur Farbe. */
  function fluegelPill(f) {
    if (f.erledigt === f.gesamt) return pill(t("erledigt"), "gruen", "✓");
    if (f.erledigt === 0) return pill(t("offen"), "grau", "○");
    return pill(t("teils", { n: f.erledigt, von: f.gesamt }), "gelb", "◐");
  }

  function raidKarte(teil) {
    const d = teil.daten;
    const inhalt = [satz(statusSatz(teil))];
    if (teil.stand) inhalt.push(satz(t("raids_stand", { wann: wann(teil.stand) })));
    if (d) {
      const zeilen = d.fluegel.map((f) => {
        const offen = f.bosse.filter((b) => !b.erledigt).map((b) => b.name);
        return mit("tr", "", el("td", "", t("fluegel", { nr: f.nr })), mit("td", "", fluegelPill(f)),
          el("td", "klein", offen.length ? t("offen_liste", { liste: offen.join(", ") }) : "–"));
      });
      const vorwoche = teil.vor_reset ? pill(t("vorwoche"), "gelb", "!") : null;
      inhalt.push(mit("p", "ch-wo-summe", t("raids_summe", { n: d.erledigt, von: d.gesamt }), vorwoche ? " " : null, vorwoche),
        mit("table", "tabelle dicht ch-wo-raids", mit("tbody", "", ...zeilen)));
      if (d.ohne_aufbau) inhalt.push(satz(t("ohne_aufbau")));
      if (d.nicht_zugeordnet.length) {
        const liste = d.nicht_zugeordnet.map((u) => (u.erledigt ? t("id_erledigt", { id: u.id }) : u.id)).join(", ");
        inhalt.push(satz(t("nicht_zugeordnet", { n: d.nicht_zugeordnet.length, liste })));
      }
    }
    const strikes = satz(t("strikes"));
    Dom.begriffe(strikes, new Map([[t("strikes_wort"), { erklaerung: t("strikes_erklaerung") }]]));
    inhalt.push(strikes);
    return karte(t("raids_titel"), ...inhalt);
  }

  /** Fortschritt eines Vault-Zeitraums als Zeile mit Balken und Satz. */
  function vaultZeile(name, f, woche) {
    const spur = el("div", "fortschritt-spur");
    const fuellung = el("div", "fortschritt-fuellung");
    fuellung.style.width = `${f.von ? Math.round((f.fertig / f.von) * 100) : 0}%`;
    spur.append(fuellung);
    const fertig = f.fertig >= f.von;
    const zusatz = fertig ? t(f.abgeholt ? "truhe_abgeholt" : "truhe_bereit")
      : woche ? t("bis_truhe", { n: f.von - f.fertig }) : null;
    return mit("div", "ch-wo-vault-zeile", el("div", "label", name),
      el("div", "", t("aufgaben", { n: f.fertig, von: f.von })), spur, satz(zusatz));
  }

  function vaultKarte(vault, angebote, konto) {
    const v = vault.daten;
    const inhalt = [satz(statusSatz(vault))];
    const zeilen = [v.tag ? vaultZeile(t("heute"), v.tag, false) : null, v.woche ? vaultZeile(t("diese_woche"), v.woche, true) : null];
    if (v.tag || v.woche) inhalt.push(mit("div", "ch-felder", ...zeilen));
    if (konto.daten) {
      const ruhm = konto.daten.ruhm;
      inhalt.push(mit("p", "ch-wo-ruhm", Dom.begriffMitText(t("ruhm"), t("ruhm_erklaerung",
        { woche: App.zahl(v.woche_max), gesamt: App.zahl(v.woche_mit_tagen_max), truhe: v.truhe_aufgaben })),
      `: ${App.zahl(ruhm)}`));
      if (ruhm >= v.ruhm_obergrenze) inhalt.push(mit("p", "", pill(t("voll"), "gelb", "!"), " ", t("ruhm_voll", { grenze: App.zahl(v.ruhm_obergrenze) })));
    } else {
      inhalt.push(satz(t("ruhm_unbekannt", { satz: statusSatz(konto) || "" })));
    }
    inhalt.push(angeboteTeil(angebote, konto.daten ? konto.daten.ruhm : null));
    return karte(null, titelMitHilfe(t("vault_titel"), t("vault_erklaerung")), ...inhalt);
  }

  /** Wie viele davon dein Ruhm jetzt bezahlt, hoechstens so viele, wie die Saison noch erlaubt. */
  function bezahlbar(angebot, ruhm) {
    if (ruhm === null || !angebot.kosten) return "–";
    const n = Math.floor(ruhm / angebot.kosten);
    return App.zahl(angebot.rest === null ? n : Math.min(n, angebot.rest));
  }

  function angeboteTeil(teil, ruhm) {
    const d = teil.daten;
    const teile = [el("div", "label ch-wo-angebote-titel", t("angebote_titel"))];
    if (!d) return mit("div", "", ...teile, satz(statusSatz(teil)));
    const zeilen = d.liste.map((a) => mit("tr", "",
      el("td", "", a.name || t("unbekannter_name")),
      el("td", "r", t("kosten", { n: App.zahl(a.kosten) })),
      el("td", "r", a.rest === null ? "–" : t("rest", { n: a.rest, von: a.grenze })),
      el("td", "r", bezahlbar(a, ruhm))));
    const kopf = mit("tr", "", el("th", "", t("spalte_gegenstand")), el("th", "r", t("spalte_preis")), el("th", "r", t("spalte_rest")),
      el("th", "r", t("spalte_bezahlbar")));
    teile.push(mit("table", "tabelle dicht ch-wo-angebote", mit("thead", "", kopf), mit("tbody", "", ...zeilen)));
    if (teil.fehlende_rechte.includes("progression")) teile.push(satz(t("rest_ohne_recht", { recht: CharakterRechte.name("progression") })));
    if (d.nicht_im_angebot) teile.push(satz(t("nicht_im_angebot", { n: d.nicht_im_angebot })));
    const stand = [d.saison_ende ? t("saison_ende", { datum: datum(d.saison_ende) }) : null,
      teil.stand ? t("stand", { datum: datum(teil.stand) }) : null].filter(Boolean).join(" ");
    teile.push(satz(stand), satz(statusSatz(teil)));
    return mit("div", "", ...teile);
  }

  /** Satz unter den Tagesfraktalen: bis wohin der Qual-Widerstand des gewaehlten Charakters reicht. */
  function ausruestungSatz(a) {
    if (!a) return satz(t("ar_ungeprueft"));
    if (a.keine_vorlage) return satz(App.t("charakter.keine_vorlage"));
    const vorlage = a.vorlage_name || App.t("charakter.vorlage_ohne_name", { tab: a.vorlage });
    return satz(t("ar_grenze", { name: a.name, vorlage, n: App.zahl(a.bereit_bis) }), "");
  }

  function fraktalKarte(teil) {
    const d = teil.daten;
    const inhalt = [satz(statusSatz(teil))];
    if (d) {
      if (d.stufe !== null) inhalt.push(el("p", "", t("stufe", { n: d.stufe })));
      // Was die App nicht weiss, steht in einer Zeile; die Grenze des Charakters vor den Zeilen.
      const offen = [d.stufe === null ? t("stufe_unbekannt", { recht: CharakterRechte.name("progression") }) : null,
        d.unbekannt.length ? t("fraktale_unbekannt") : null].filter(Boolean);
      if (offen.length) inhalt.push(satz(offen.join(" ")));
      if (d.stufe !== null) inhalt.push(ausruestungSatz(d.ausruestung));
      const marke = (passt, ja) => (passt === null ? null : passt ? pill(ja, "gruen", "✓") : pill(t("zu_hoch"), "grau", "–"));
      // Die Kontostufe sagt nichts ueber die Ausruestung: reicht der Qual-Widerstand nicht, steht das daneben.
      const ar = (stufe) => (d.ausruestung && stufe > d.ausruestung.bereit_bis ? pill(t("ar_fehlt"), "gelb", "!") : null);
      const zeilen = [
        ...d.empfohlen.map((e) => mit("tr", "", el("td", "", t("empfohlen", { n: e.stufe })),
          mit("td", "", marke(e.passt, t("passt")), e.passt ? " " : null, e.passt ? ar(e.stufe) : null), el("td", "", ""))),
        ...d.fraktale.map((f) => mit("tr", "", el("td", "", f.name),
          mit("td", "", d.stufe === null ? null : marke(f.passt_bis !== null, t("bis_rang", { n: f.passt_bis }))),
          el("td", "klein", f.naechster && d.stufe !== null ? t("naechster_rang", f.naechster) : ""))),
      ];
      zeilen.push(...d.unbekannt.map((name) => mit("tr", "", el("td", "", name), el("td", "", ""), el("td", "", ""))));
      const tabelle = mit("table", "tabelle dicht ch-wo-fraktale", mit("tbody", "", ...zeilen));
      Dom.begriffe(tabelle, new Map([[t("rang_wort"), { erklaerung: t("rang_erklaerung") }]]), { ganzeWoerter: true });
      inhalt.push(tabelle);
    }
    return karte(null, titelMitHilfe(t("fraktale_titel"), t("fraktale_erklaerung")), ...inhalt);
  }

  function kontoKarte(teil) {
    const d = teil.daten;
    if (!d) return karte(t("konto_titel"), satz(statusSatz(teil)));
    const kacheln = mit("div", "kacheln ch-wo-konto", kachel(t("magnetit"), App.zahl(d.magnetit), t("magnetit_konto")),
      kachel(t("relikte"), App.zahl(d.relikte), ""), kachel(t("makellose_relikte"), App.zahl(d.makellose_relikte), ""));
    // Verdienst der Woche getrennt vom Kontostand: das Wochenlimit gilt nur fuer den Verdienst.
    const woche = d.magnetit_woche ? satz(t("magnetit_woche", { n: App.zahl(d.magnetit_woche.grundwert) }), "") : null;
    if (woche) Dom.begriffe(woche, new Map([[t("grundwert_wort"), { erklaerung: t("magnetit_erklaerung") }]]));
    const limit = satz(t("magnetit_limit", { n: App.zahl(d.magnetit_wochenlimit) }));
    return karte(t("konto_titel"), satz(statusSatz(teil)), kacheln, woche, limit);
  }

  /** Laesst die Countdowns weiterzaehlen, bis die Karte aus dem Fenster verschwindet. Ist ein Reset vorbei,
      laedt die Seite einmal neu: Python markiert dann die alten Werte als "Vorwoche". */
  function ticken(wurzel) {
    clearInterval(uhr);
    uhr = setInterval(() => {
      if (!wurzel.isConnected) { clearInterval(uhr); return; }
      const ziele = [...wurzel.querySelectorAll("[data-bis]")].map((w) => Number(w.dataset.bis));
      if (ziele.some((bis) => bis <= Date.now() / 1000)) { clearInterval(uhr); App.aktualisieren(); return; }
      wurzel.querySelectorAll("[data-bis]").forEach((w) => { w.textContent = restzeit(Number(w.dataset.bis)); });
    }, 30000);
  }

  /** Zeichnet den Wochenplan in `ziel`. */
  function zeichnen(ziel, d) {
    const teile = d.teile;
    const reset = resetKarte(d.reset);
    ziel.append(reset, mit("div", "spalten",
      mit("div", "spalte", raidKarte(teile.raids), fraktalKarte(teile.fraktale)),
      mit("div", "spalte", vaultKarte(teile.vault, teile.angebote, teile.konto), kontoKarte(teile.konto))));
    ticken(reset);
  }

  return { laden, zeichnen, restzeit };
})();

/* Raid-Abend: Leads und Admins steuern oben ihren eigenen Abend, alle anderen sehen die laufenden. "Dein Abend"
   fuer alle: Kaempfe je Boss aus den eigenen Logs, auch ohne Server. Die Rolle prueft Python (`lead`). Alles
   Fremde geht durch App.esc. Ohne eigene Wahl zeigt die Seite den Boss des neuesten Versuchs. Im Spiegel fehlen
   `lead`, Abende und Lage. */

(() => {
  const esc = (x) => App.esc(x);
  const t = (schluessel, werte) => App.t(`abend.${schluessel}`, werte);
  const th = (schluessel, werte) => App.th(`abend.${schluessel}`, werte);
  const { istZahl, istObjekt, liste, text, zahl } = Grafik;

  // Letzte Wahl, damit Auffrischen und Wiederoeffnen dort weitermachen. `neuKampf`: Kampf-Nummer des neuesten
  // Versuchs beim letzten Zeichnen; kommt ein neuer, gilt die eigene Bosswahl nicht mehr.
  const auswahl = { id: null, boss: null, versuch: {}, neuKampf: null };
  // Karten, die zugeklappt starten (Reihenfolge wie auf der Seite); `offenKarten` fuellt die erste Antwort von auswertung_abende.
  const KLAPPEN = ["raster", "tode", "gehapert", "cc", "boons"];
  let offenKarten = null;
  const bossSchluessel = (b) => `${text(b.boss_id)}:${text(b.modus)}`;

  /** Anzahl mit Einzahl/Mehrzahl aus abend.<schluessel>_1 und _n. */
  const anzahl = (schluessel, n) => th(`${schluessel}_${n === 1 ? "1" : "n"}`, { n: App.zahl(n) });

  /** Datum "2026-12-11" als "Do., 11.12.2026" (Ortszeit egal: es ist schon das Abenddatum). */
  function tagText(datum) {
    const [j, m, d] = text(datum).split("-").map(Number);
    if (!j || !m || !d) return "–";
    return App.datum(new Date(j, m - 1, d), { weekday: "short", day: "2-digit", month: "2-digit", year: "numeric" });
  }

  /** Uhrzeit "19:02" (Ortszeit) des Starts eines gestarteten Abends; Tag-Abende haben keine eigene Startzeit. */
  function startText(abend) {
    if (abend.art !== "gestartet") return "";
    const d = new Date(text(abend.start_utc));
    return Number.isNaN(d.getTime()) ? "" : ` ${App.datum(d, { hour: "2-digit", minute: "2-digit" })}`;
  }

  /** Karte mit Anker fuer die Sprungleiste; `rechts` steht neben dem Titel (z. B. die Versuchswahl). */
  const karte = (id, titel, inhalt, rechts = "") => `<section class="karte anim" id="ab-${id}"><div class="karte-titel"><span>${titel}</span>${rechts}</div>${inhalt}</section>`;
  const hinweis = (inhalt) => `<p class="klein ab-hinweis">${inhalt}</p>`;

  /** "Im Guide ansehen" unter einem Punkt von "Was hat gehapert"; ohne Guide nichts. */
  function guideZeile(eintrag) {
    const link = Darstellung.guideLink(eintrag.guide);
    return link ? `<div class="klein">${link}</div>` : "";
  }

  /* ---------------------------------------------------------------- Kopf und Versuche */

  function versucheKarte(boss) {
    const versuche = liste(boss.versuche);
    const kill = versuche.find((v) => v.erfolg === true);
    const trend = ["besser", "gleich", "schlechter", "offen"].includes(boss.trend) ? boss.trend : "offen";
    const richtung = { besser: "hoch", gleich: "gleich", schlechter: "runter", offen: "gleich" }[trend];
    const ergebnis = kill
      ? `<span class="pill gruen">${th("kill_in", { n: App.zahl(zahl(kill.nr)) })}</span>`
      : `<span class="pill grau">${th("kein_kill")}</span>`;
    // Mehrere Spieler loggen denselben Versuch; gezaehlt wird er einmal.
    const logs = versuche.reduce((n, v) => n + (istZahl(v.aufzeichnungen) ? v.aufzeichnungen : 1), 0);
    const doppelt = logs > versuche.length ? hinweis(th(Darstellung.jeZahl("zusammengefasst", versuche.length), { logs: App.zahl(logs), n: App.zahl(versuche.length) })) : "";
    const katalog = boss.katalog === "keiner" || boss.katalog === "entwurf" ? hinweis(`${Grafik.ZEICHEN.unsicher} ${th(`katalog_${boss.katalog}`)}`) : "";
    return `<section class="karte anim ab-kopf" id="ab-versuche"><div class="ab-kopf-zeile">
        <h2>${esc(text(boss.name) || "–")}</h2>${Darstellung.modusPill(boss.modus)}
        <span class="pill grau">${anzahl("versuche", versuche.length)}</span>${ergebnis}
        ${App.pfeilPill(richtung, App.t(`abend.${Grafik.trendSchluessel(boss, trend, "trend")}`), trend === "besser" ? "gruen" : "grau")}${App.begriff("ab_trend", t("trend_was"), false, true)}</div>
      ${AbendLeisten.versuche(boss)}${doppelt}${katalog}</section>`;
  }

  /* ---------------------------------------------------------------- Raster Versuch x Mechanik */

  /** Raster aus den Fehler-Mechaniken der Spieler: dieselbe Reihe `je_versuch`, auf der die Lage-Saetze beruhen. */
  function rasterKarte(boss) {
    const daten = {
      versuche: liste(boss.versuche).map((v) => ({ nr: v.nr, erfolg: v.erfolg === true })),
      mechaniken: liste(boss.mechaniken).filter((m) => text(m.ei_name) && m.betrifft !== "gegner").map((m) => ({
        schluessel: text(m.ei_name), name: AbendLeisten.namensTeile(text(m.name) || text(m.ei_name)).kurz, je_versuch: m.je_versuch,
      })),
    };
    return `<section class="karte anim" id="ab-raster">${FehlerBild.raster(daten)}</section>`;
  }

  /* ---------------------------------------------------------------- Versuchswahl: Zeitleiste und Boons */

  /** Gewaehlter Versuch: letzte Wahl, sonst der letzte mit Downs oder Toden (ein sauberer Kill zeigte nur "keine"). */
  function gewaehlterVersuch(boss) {
    const versuche = liste(boss.versuche);
    const mitEreignis = versuche.filter((v) => liste(v.episoden).length);
    return versuche.find((v) => v.nr === auswahl.versuch[bossSchluessel(boss)]) || mitEreignis[mitEreignis.length - 1] || versuche[versuche.length - 1];
  }

  /** Chips "V1 V2 V3": eine gemeinsame Wahl fuer Downs und Tode und fuer Boons. */
  function versuchChips(boss, gewaehlt) {
    const versuche = liste(boss.versuche);
    if (versuche.length < 2) return "";
    return `<div class="chips ab-chips" role="group" aria-label="${th("versuch_waehlen")}">${versuche.map((v) => {
      const an = v === gewaehlt;
      const art = App.t(v.erfolg === true ? "kampf.kill" : "kampf.wipe");
      return `<button type="button" class="chip${an ? " an" : ""}" data-versuch="${esc(zahl(v.nr))}" aria-pressed="${an}" title="${esc(art)}">${th("v_kurz", { n: App.zahl(zahl(v.nr)) })}</button>`;
    }).join("")}</div>`;
  }

  /** "Mehrfach zuerst gestorben: Figur 10 2-mal." ueber alle Versuche; sonst nichts. */
  function zuerstMehrfach(boss) {
    const zuerst = new Map();
    for (const v of liste(boss.versuche)) {
      if (!istObjekt(v.erster_tod)) continue;
      const name = text(v.erster_tod.name) || "?";
      zuerst.set(name, (zuerst.get(name) || 0) + 1);
    }
    const mehrfach = [...zuerst].filter(([, n]) => n > 1).sort((a, b) => b[1] - a[1] || App.sortieren(a[0], b[0]));
    return mehrfach.length ? hinweis(th("zuerst_mehrfach", { liste: mehrfach.map(([name, n]) => t("zuerst_mal", { name, n: App.zahl(n) })).join(", ") })) : "";
  }

  /** "Wann lag jemand am Boden?" fuer den gewaehlten Versuch; die Versuchswahl steht rechts im Titel. */
  function todeKarte(boss, gewaehlt) {
    const oeffnen = istZahl(gewaehlt.kampf_id)
      ? `<div class="ab-fuss"><button type="button" class="text-link" data-kampf="${esc(gewaehlt.kampf_id)}">${th("kampf_oeffnen")} <span aria-hidden="true">›</span></button></div>` : "";
    const zeit = FehlerBild.zeitleiste(FehlerBild.ausAbend(boss, gewaehlt.nr));
    return `<section class="karte anim" id="ab-tode">${zeit}${zuerstMehrfach(boss)}${oeffnen}</section>`;
  }

  /** Die Versuchswahl in den Titel der Zeitleiste setzen (der Titel kommt fertig aus FehlerBild). */
  function chipsInZeitleiste(ziel, boss, gewaehlt) {
    const titel = ziel.querySelector("#ab-tode .karte-titel");
    if (!titel) return;
    const vorlage = document.createElement("template");
    vorlage.innerHTML = versuchChips(boss, gewaehlt);
    titel.append(vorlage.content);
  }

  function boonsKarte(boss, gewaehlt) {
    // Die eigene Gruppe gilt je Versuch: wer zwischen den Versuchen die Gruppe wechselt, steht dort richtig.
    const duGruppe = istZahl(gewaehlt.ich_gruppe) ? gewaehlt.ich_gruppe : null;
    return karte("boons", th("karte.boons"), AbendLeisten.boons(gewaehlt, duGruppe), versuchChips(boss, gewaehlt));
  }

  /* ---------------------------------------------------------------- Treffer */

  /**
   * "Was trifft uns am meisten?" ueber alle Versuche, darunter "Wer hat was abbekommen?" zugeklappt. Ersetzt die
   * Tabelle Spieler x Mechanik.
   */
  function trefferKarte(boss, top) {
    const bild = FehlerBild.ausAbend(boss);
    const n = liste(boss.versuche).length;
    const umfang = n > 1 ? hinweis(th("treffer_umfang", { n: App.zahl(n) })) : "";
    return `<section class="karte anim" id="ab-treffer">${FehlerBild.treffer(bild, { zeilen: top })}${umfang}
      ${FehlerBild.spieler(bild, { zugeklappt: true, id: "abend-spieler" })}</section>`;
  }

  /* ---------------------------------------------------------------- CC je Spieler (aufgeklappt) */

  function ccTabelle(boss) {
    const cc = liste(boss.cc);
    if (!cc.length) return `<p class="grafik-leer">${th("cc_leer")}</p>`;
    const max = Math.max(...cc.map((z) => zahl(z.breakbar)));
    const zeilen = cc.map((z) => `<tr><th scope="row" data-wert="${esc(text(z.name))}">${esc(text(z.name) || "?")}</th>
        <td data-wert="${zahl(z.breakbar)}">${Grafik.inlineBalken(istZahl(z.breakbar) ? z.breakbar : null, max)}</td>
        <td class="r mono" data-wert="${zahl(z.anteil)}">${Darstellung.prozent(istZahl(z.anteil) ? z.anteil : null, 1)}</td></tr>`).join("");
    return `<div class="quer"><table class="tabelle dicht grafik-tabelle ab-cc-tabelle" data-sortierbar="abend-cc">
      <thead><tr><th scope="col" data-sort="text">${App.th("grafik.mechanik.spieler")}</th>
        <th scope="col" data-sort="zahl">${th("spalte.breakbar")}</th><th scope="col" class="r" data-sort="zahl">${th("spalte.anteil")}</th></tr></thead>
      <tbody>${zeilen}</tbody></table></div>`;
  }

  /* ---------------------------------------------------------------- Zusammenbau */

  function bossInhalt(boss, datum, top, lead) {
    const gewaehlt = gewaehlterVersuch(boss);
    // Ohne Katalog sagt das schon der Hinweis im Kopf; hier nur "Nichts zu zeigen" (jede Aussage einmal).
    const merkLeer = t(boss.katalog === "keiner" ? "nichts" : "merk_leer");
    return `<div data-platz="abend-lage">${AbendLage.kasten(boss, lead)}</div>${versucheKarte(boss)}${trefferKarte(boss, top)}
      ${rasterKarte(boss)}
      <div class="ab-versuch-teil">${gewaehlt ? todeKarte(boss, gewaehlt) : ""}</div>
      ${karte("gehapert", Grafik.erklaert(t("karte.gehapert"), t("gehapert_was")), Grafik.merkzettel(AbendLeisten.merkpunkte(boss), { titel: `${text(boss.name)} ${tagText(datum)}`, leerText: merkLeer, link: guideZeile }))}
      ${karte("cc", App.begriff("ab_cc", t("karte.cc"), false, true), AbendLeisten.breakbar(boss)
        + `<details class="ab-details"><summary>${th("cc_je_spieler")}</summary>${ccTabelle(boss)}</details>`)}
      <div class="ab-boon-teil">${gewaehlt ? boonsKarte(boss, gewaehlt) : ""}</div>`;
  }

  /** Knopf zum Auf- und Zuklappen einer Karte; die Karte selbst bleibt im Gitter (Sprungleiste, Anker). */
  function klappKnopf(karte, name) {
    const knopf = document.createElement("button");
    knopf.type = "button";
    knopf.className = "ab-klapp";
    const stellen = () => {
      const zu = karte.classList.contains("ab-zu");
      knopf.setAttribute("aria-expanded", String(!zu));
      knopf.setAttribute("aria-label", t(zu ? "klappe.auf" : "klappe.zu"));
    };
    knopf.addEventListener("click", () => {
      karte.classList.toggle("ab-zu");
      stellen();
      if (karte.classList.contains("ab-zu")) offenKarten.delete(name);
      else offenKarten.add(name);
      App.api("einstellung_setzen", "abend_offen", [...offenKarten]);
    });
    stellen();
    return knopf;
  }

  /**
   * Macht die Karten aus KLAPPEN klappbar: Knopf vorn im Titel, Klick auf eine freie Stelle klappt auch. Zugeklappt
   * bleibt nur der Titel (abend.css). Mehrfach aufrufbar.
   */
  function klappenVerdrahten(ziel) {
    for (const name of KLAPPEN) {
      const karte = ziel.querySelector(`#ab-${name}`);
      const titel = karte && karte.querySelector(".karte-titel");
      if (!titel || titel.querySelector(".ab-klapp")) continue;
      karte.classList.add("ab-klappe");
      karte.classList.toggle("ab-zu", !offenKarten.has(name));
      const knopf = klappKnopf(karte, name);
      titel.prepend(knopf);
      titel.addEventListener("click", (e) => {
        if (!e.target.closest("button, a, .begriff, .frage, [data-erklaert], .chip")) knopf.click();
      });
    }
  }

  /**
   * Zeichnet den gewaehlten Boss in `ziel` und haengt Sortieren, Grafik-Interaktion und die Versuchswahl an; `lead`:
   * die Lage zeigt die Ansage fuer den Voice-Chat.
   */
  function bossZeigen(ziel, wurzel, boss, datum, top, lead) {
    ziel.innerHTML = bossInhalt(boss, datum, top, lead);
    ziel.dataset.gezeichnet = bossSchluessel(boss);
    const gewaehlt = gewaehlterVersuch(boss);
    if (gewaehlt) chipsInZeitleiste(ziel, boss, gewaehlt);
    klappenVerdrahten(ziel);
    AbendLage.verdrahten(ziel.querySelector('[data-platz="abend-lage"]'), boss);
    App.sortierbar(ziel);
    Darstellung.guideVerdrahten(ziel);
    Grafik.verdrahten(wurzel);
    ziel.onclick = (e) => {
      const chip = e.target.closest("[data-versuch]");
      const kampf = e.target.closest("[data-kampf]");
      if (chip) {
        auswahl.versuch[bossSchluessel(boss)] = Number(chip.dataset.versuch);
        const gewaehlt = gewaehlterVersuch(boss);
        const karte = chip.closest(".karte");
        ziel.querySelector(".ab-versuch-teil").innerHTML = todeKarte(boss, gewaehlt);
        chipsInZeitleiste(ziel, boss, gewaehlt);
        ziel.querySelector(".ab-boon-teil").innerHTML = boonsKarte(boss, gewaehlt);
        klappenVerdrahten(ziel);
        Grafik.verdrahten(wurzel);
        // Fokus bleibt am gewaehlten Chip derselben Karte (Tastatur).
        ziel.querySelector(`#${karte.id} [data-versuch="${Number(chip.dataset.versuch)}"]`)?.focus();
      } else if (kampf) {
        App.oeffnen("kampf", { kampf_id: Number(kampf.dataset.kampf) });
      }
    };
  }

  /** Schluessel einer Klappe: Abschnitt (`#ab-...`) und Stelle darin; nach dem Neuzeichnen derselben Seite gleich. */
  function klappSchluessel(klappe) {
    const abschnitt = klappe.closest("[id^=ab-]");
    return abschnitt ? `${abschnitt.id}:${[...abschnitt.querySelectorAll("details")].indexOf(klappe)}` : "";
  }

  /** Offene Klappen des gezeichneten Bosses `boss` merken, damit ein Auffrischen sie nicht schliesst. */
  function offeneKlappen(el, boss) {
    const alt = el.querySelector(".ab-boss");
    if (!alt || alt.dataset.gezeichnet !== boss) return new Set();
    return new Set([...alt.querySelectorAll("details[open]")].map(klappSchluessel).filter(Boolean));
  }

  /** Boss: eigene Wahl, sonst der Boss des neuesten Versuchs, sonst der erste. */
  function bossWaehlen(bosse, neu) {
    const neuester = istObjekt(neu) ? `${text(neu.boss_id)}:${text(neu.modus)}` : null;
    return bosse.find((b) => bossSchluessel(b) === auswahl.boss) || bosse.find((b) => bossSchluessel(b) === neuester) || bosse[0];
  }

  /* ---------------------------------------------------------------- Oben: laufende Abende oder eigene Steuerung */

  const liste_ = (x) => (Array.isArray(x) ? x.filter(istObjekt) : []);

  /** Uhrzeit "19:02" (Ortszeit) aus einem UTC-Text des Servers; ohne gueltigen Text "–". */
  function uhrzeit(utc) {
    const d = new Date(typeof utc === "string" && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/.test(utc) ? utc : "");
    return Number.isNaN(d.getTime()) ? "–" : App.datum(d, { hour: "2-digit", minute: "2-digit" });
  }

  /** Laufende Abende fuer Mitglieder (`abende`); ein Fehler zeigt sich wie "keiner laeuft". */
  async function laufendeLaden() {
    const antwort = await App.api("abende");
    return { laufend: antwort.fehler ? [] : liste_(antwort.abende), hinweis: antwort.hinweis };
  }

  /** HTML-Platz oben: die Steuerung fuer Leads, die Karte der laufenden Abende fuer alle anderen. */
  function obenPlatz(d) {
    if (d.ohneGilde) return '<div data-platz="ohne-gilde"></div>';
    const mitschauen = '<div data-platz="mitschauen"></div>';
    return d.lead === true
      ? `<div data-platz="abend-steuer"></div>${mitschauen}`
      : `${mitschauen}<section class="karte anim ab-mitglied"><div class="karte-titel"><span>${th("mitglied.titel")}</span></div></section>`;
  }

  /** Fuellt den Platz oben, nachdem die Seite im DOM steht. */
  function obenFuellen(el, d) {
    if (d.ohneGilde) {
      el.querySelector('[data-platz="ohne-gilde"]').replaceWith(Bedingungen.hinweisKarte() || Vereinbarung.fehltKarte() || OhneGilde.abendKarte());
      return;
    }
    if (d.lead === true) AbendSteuer.einbauen(el.querySelector('[data-platz="abend-steuer"]'));
    else laufendFuellen(el.querySelector(".ab-mitglied"), d);
    Mitschauen.karteEinbauen(el.querySelector('[data-platz="mitschauen"]'));
  }

  /**
   * Laufende Abende als Zeilen, darunter Abend-Wahl und Weg in die Guides; ohne Abend oder ohne Server je ein eigener
   * Satz. Lead-Namen sind fremde Eingabe und gehen nur als Text in den DOM. Im Spiegel fehlen die Abende in den
   * Daten.
   */
  function laufendFuellen(karte, d) {
    const absatz = (klasse, text) => {
      const p = document.createElement("p");
      p.className = klasse;
      p.textContent = text;
      return p;
    };
    if (!Array.isArray(d.laufend)) {
      karte.append(absatz("klein", t("mitglied.spiegel")));
      return;
    }
    if (d.hinweis === "ohne_verbindung") {
      karte.append(absatz("", t("mitglied.ohne_verbindung")));
      return;
    }
    if (d.hinweis === "server_kennt_abende_nicht") {
      karte.append(absatz("", App.t("abend_steuer.server_alt")));
      return;
    }
    if (!d.laufend.length) {
      karte.append(absatz("", t("mitglied.leer")));
      return;
    }
    const zeilen = document.createElement("ul");
    zeilen.className = "ab-laufend";
    for (const a of d.laufend) {
      const zeile = document.createElement("li");
      zeile.textContent = t("mitglied.laeuft", { name: text(a.lead_name) || "?", zeit: uhrzeit(a.start) });
      zeilen.append(zeile);
    }
    // Die Abend-Wahl braucht nur ihren Bereich; nach einer Wahl gibt es hier keinen Plan nachzuladen.
    const ansicht = { bereich: karte };
    const link = document.createElement("button");
    link.type = "button";
    link.className = "text-link";
    link.textContent = `${t("mitglied.plan_link")} ›`;
    link.addEventListener("click", () => App.oeffnen("guides"));
    const fuss = document.createElement("div");
    fuss.className = "ab-fuss";
    fuss.append(link);
    karte.append(zeilen, AbendWahl.kopf(ansicht, () => {}), fuss);
    AbendWahl.laden(ansicht);
  }

  /** Titel der Karte "Dein Abend" mit "?": woher die Zahlen kommen. */
  const deinTitel = () => `<div class="karte-titel"><span>${Grafik.erklaert(t("dein.titel"), t("dein.was"))}</span></div>`;

  App.seite({
    id: "abend",
    titelSchluessel: "nav.abend",
    icon: "abend",
    menue: true, // fuer alle, auch ohne Rolle und offline: "Dein Abend" braucht nur die eigenen Logs
    aktualisieren: true,
    async laden(seite, parameter) {
      const liste = await App.api("auswertung_abende");
      if (liste.fehler) return { fehler: liste.fehler };
      // Leads sehen oben ihren eigenen Abend (AbendSteuer holt ihn selbst), alle anderen die laufenden Abende. Ohne
      // Gilde gibt es keine Abende einer Gilde: oben steht "gibt es mit Gilde", darunter "Dein Abend" aus den eigenen
      // Logs.
      const lead = liste.lead === true;
      // Neue Nutzungsbedingungen noch offen: ebenso keine Abende der Gilde, oben die Karte mit dem Weg zur Annahme.
      const ohneGilde = OhneGilde.aktiv() || Bedingungen.offen();
      const oben = ohneGilde ? { lead: false, ohneGilde } : lead ? { lead } : { lead, ...(await laufendeLaden()) };
      if (offenKarten === null) offenKarten = new Set(Array.isArray(liste.offen) ? liste.offen.filter((k) => KLAPPEN.includes(k)) : []);
      const abende = Array.isArray(liste.abende) ? liste.abende.filter(istObjekt) : [];
      if (!abende.length) return { ...oben, abende };
      const wunsch = (parameter && parameter.abend_id) || auswahl.id;
      const id = abende.some((a) => a.id === wunsch) ? wunsch : abende[0].id;
      return { ...oben, abende, id, abend: await App.api("auswertung_abend", id) };
    },
    zeichnen(el, seite, d) {
      if (offenKarten === null) offenKarten = new Set();
      const kopf = App.titelzeile(App.t("nav.abend"), t("unter"));
      if (d.fehler) {
        el.innerHTML = kopf + Darstellung.fehlerKarte(d.fehler);
        return;
      }
      const oben = obenPlatz(d);
      if (!Array.isArray(d.abende) || !d.abende.length) {
        el.innerHTML = `${kopf}<div class="gitter">${oben}<section class="karte anim">${deinTitel()}<p class="klein">${th("leer")}</p></section></div>`;
        obenFuellen(el, d);
        return;
      }
      if (!istObjekt(d.abend) || d.abend.fehler) {
        el.innerHTML = `${kopf}<div class="gitter">${oben}${Darstellung.fehlerKarte(istObjekt(d.abend) ? d.abend.fehler : "unbekannt")}</div>`;
        obenFuellen(el, d);
        return;
      }
      // Neuer Versuch oder anderer Abend: die eigene Bosswahl gilt nicht mehr, die Seite springt zum neuesten.
      const neu = istObjekt(d.abend.neuester_boss) ? d.abend.neuester_boss : null;
      const neuKampf = neu && istZahl(neu.kampf_id) ? neu.kampf_id : null;
      if (auswahl.id !== d.id || auswahl.neuKampf !== neuKampf) auswahl.boss = null;
      auswahl.id = d.id;
      auswahl.neuKampf = neuKampf;
      const top = istZahl(d.abend.top_mechaniken) && d.abend.top_mechaniken > 0 ? d.abend.top_mechaniken : Infinity;
      const bosse = liste(d.abend.bosse);
      const gewaehlt = bossWaehlen(bosse, neu);
      const offen = gewaehlt ? offeneKlappen(el, bossSchluessel(gewaehlt)) : new Set();
      const optionen = d.abende.map((a) => {
        const namen = (Array.isArray(a.bosse) ? a.bosse : []).map(text).filter(Boolean);
        const kurz = namen.length > 3 ? `${namen.slice(0, 3).join(", ")} ${t("und_mehr", { n: namen.length - 3 })}` : namen.join(", ");
        // Ein gerade gestarteter Abend hat noch keine Bosse: dann fehlt der Teil, statt "· ·" zu zeigen.
        const versuche = t(`versuche_${zahl(a.versuche) === 1 ? "1" : "n"}`, { n: App.zahl(zahl(a.versuche)) });
        const zeile = [`${tagText(a.datum)}${startText(a)}`, kurz, versuche].filter(Boolean).join(" · ");
        return `<option value="${esc(text(a.id))}"${a.id === d.id ? " selected" : ""}>${esc(zeile)}</option>`;
      }).join("");
      const chips = bosse.map((b) => {
        const an = b === gewaehlt;
        const versuche = liste(b.versuche);
        const kill = versuche.some((v) => v.erfolg === true);
        const modus = b.modus === "cm" || b.modus === "lcm" ? ` ${esc(App.t(`begriffe.${b.modus}.name`))}` : "";
        // Worte statt Zeichen (Fund Raid-Lead): "Samarog · 3 · Kill" ist ohne Legende lesbar.
        return `<button type="button" class="chip${an ? " an" : ""}" data-boss="${esc(bossSchluessel(b))}" aria-pressed="${an}">${esc(text(b.name) || "–")}${modus}`
          + ` <span class="grau">· ${App.zahl(versuche.length)} · ${App.th(kill ? "kampf.kill" : "kampf.wipe")}</span></button>`;
      }).join("");
      const ohne = zahl(d.abend.ohne_bericht);
      const steuer = `<section class="karte anim">${deinTitel()}<div class="steuerleiste">
          <div class="feld ab-feld-abend"><label class="label" for="ab-datum">${th("feld_abend")}</label><select id="ab-datum">${optionen}</select></div>
          ${bosse.length ? `<div class="feld ab-bosse"><div class="label">${th("feld_boss")}</div><div class="chips">${chips}</div></div>` : ""}</div>
          ${ohne ? hinweis(`${Grafik.ZEICHEN.unsicher} ${anzahl("ohne_bericht", ohne)}`) : ""}</section>`;
      const inhalt = gewaehlt ? `${AbendLeisten.sprung()}<div class="gitter ab-boss"></div>` : `<section class="karte anim klein">${th("abend_leer")}</section>`;
      el.innerHTML = `${kopf}<div class="gitter">${oben}${steuer}${inhalt}</div>`;
      obenFuellen(el, d);
      const ziel = el.querySelector(".ab-boss");
      if (gewaehlt) {
        bossZeigen(ziel, el, gewaehlt, d.abend.datum, top, d.lead === true);
        ziel.querySelectorAll("details").forEach((klappe) => {
          if (offen.has(klappSchluessel(klappe))) klappe.open = true;
        });
        AbendLeisten.sprungVerdrahten(el);
      }

      el.querySelector("#ab-datum").addEventListener("change", (e) => App.oeffnen("abend", { abend_id: e.target.value }));
      el.querySelectorAll("[data-boss]").forEach((chip) => chip.addEventListener("click", () => {
        auswahl.boss = chip.dataset.boss;
        const boss = bosse.find((b) => bossSchluessel(b) === auswahl.boss);
        el.querySelectorAll("[data-boss]").forEach((c) => {
          c.classList.toggle("an", c === chip);
          c.setAttribute("aria-pressed", String(c === chip));
        });
        bossZeigen(ziel, el, boss, d.abend.datum, top, d.lead === true);
        App.animieren(ziel, true);
      }));
    },
  });
})();

/* Seite "Gilde verwalten" fuer Verwalter und Raid-Leads der aktiven Gilde. Zuerst muessen die Regeln der eigenen
   Rolle angenommen werden, sonst antwortet der Server 403 `regeln_fehlen`. Ob jemand etwas darf, entscheidet
   allein der Server; Namen und Gruende stehen nur als Text im Dokument. */

(() => {
  const { el, mit, knopf, karte, pill } = Dom;
  const ROLLEN = ["mitglied", "raidlead", "verwalter"];
  let offenesRecht = null; // Mitglied, dessen Rechte aufgeklappt sind (bleibt beim Neuzeichnen offen)
  let grenzen = { grund_max: 200, nachricht_max: 400 }; // aus app.json (`gilde`), kommt mit der Verwaltung

  function meldungFeld() {
    const p = el("p", "zugang-meldung");
    p.setAttribute("role", "alert");
    p.hidden = true;
    return p;
  }
  function melden(p, fehler) {
    p.hidden = !fehler;
    p.textContent = fehler ? Darstellung.fehlerText(fehler) : "";
  }

  /** Fuehrt eine Aktion aus; bei Erfolg zeichnet die Seite mit den neuen Daten neu. */
  async function ausfuehren(knopfEl, meldung, name, ...werte) {
    knopfEl.disabled = true;
    const antwort = await App.api(name, ...werte);
    knopfEl.disabled = false;
    melden(meldung, antwort.fehler);
    if (!antwort.fehler) App.aktualisieren();
    return antwort;
  }

  const tag = (iso) => (iso ? Darstellung.tag(iso) : "");

  /* ---------- Regeln ---------- */

  function regelnKarte(r) {
    const meldung = meldungFeld();
    const neu = (r.neu || []).length > 0;
    const text = neu ? "vereinbarung.annehmen" : "gilde.regeln_annehmen";
    const ja = knopf(App.t(text), () => ausfuehren(ja, meldung, "gilde_regeln_annehmen", r.version), true);
    // Neue Fassung der Vereinbarung fuer einen Verwalter: was neu ist, wie im Schritt beim Start (teile/vereinbarung.js)
    if (neu) return karte(App.t("vereinbarung.titel"), ...Vereinbarung.neuTeile(r), mit("div", "knoepfe", ja), meldung);
    const liste = (punkte) => mit("ol", "gilde-regeln", ...(punkte || []).map((p) => el("li", "", p)));
    // Verwalter: Teil B und C der Vereinbarung je mit Ueberschrift (neuere Server), sonst nur die Punkte.
    const inhalt = Array.isArray(r.abschnitte)
      ? r.abschnitte.flatMap((a) => [el("h3", "gilde-regeln-teil", a.titel), liste(a.punkte)])
      : [liste(r.punkte)];
    const ganz = r.rolle === "verwalter"
      ? [mit("p", "klein", Dom.link(App.t("vereinbarung.ganz"), () => App.api("vereinbarung_oeffnen")))]
      : [];
    const titel = Array.isArray(r.abschnitte) ? App.t("gilde.regeln_titel_verwalter") : r.titel;
    // Raid-Lead, der die Regeln nicht mehr erfuellt (etwa Umzug aus der EU), kann das Amt hier abgeben.
    const knoepfe = r.rolle === "raidlead" ? [ja, leadAbgeben(meldung)] : [ja];
    return karte(titel, el("p", "", App.t(`gilde.regeln_vorab_${r.rolle}`)), ...inhalt, ...ganz,
      mit("div", "knoepfe", ...knoepfe), meldung);
  }

  /** Knopf "Amt abgeben" fuer Raid-Leads, mit Rueckfrage (zurueck nur ueber einen Verwalter). */
  function leadAbgeben(meldung) {
    const ab = knopf(App.t("gilde.lead_abgeben"), () => rueckfrage(ab.closest("section"), App.t("gilde.lead_abgeben_frage"),
      App.t("gilde.lead_abgeben_ja"), (los) => ausfuehren(los, meldung, "gilde_amt_abgeben")));
    return ab;
  }

  /* ---------- Wartende ---------- */

  function wartendeKarte(liste) {
    const meldung = meldungFeld();
    const zeilen = liste.map((m) => {
      const frei = knopf(App.t("gilde.freischalten"), () => ausfuehren(frei, meldung, "gilde_mitglied", m.id, "frei", null), true);
      const nein = knopf(App.t("gilde.ablehnen"), () => ausfuehren(nein, meldung, "gilde_mitglied", m.id, "abgelehnt", null));
      return mit("div", "gl-zeile", mit("div", "gl-text", el("strong", "", m.name),
        el("div", "klein", App.t("gilde.wartet_seit", { datum: tag(m.seit) }))), mit("div", "knoepfe", frei, nein));
    });
    return karte(App.t("gilde.wartende_titel"), el("p", "klein", App.t("gilde.wartende_text")), ...zeilen, meldung);
  }

  /* ---------- Mitglieder ---------- */

  /** Rueckfrage in der Karte statt eines Dialogfensters: Text, "Ja"-Knopf (Gefahr), Abbrechen. */
  function rueckfrage(platz, text, jaText, ja) {
    platz.querySelector(".gilde-rueckfrage")?.remove();
    const los = knopf(jaText, () => ja(los), true);
    los.classList.add("gefahr");
    const box = mit("div", "gilde-rueckfrage", el("p", "konto-warnung", text),
      mit("div", "knoepfe", los, knopf(App.t("konto.abbrechen"), () => box.remove())));
    platz.append(box);
    los.focus();
  }

  function rolleWahl(m, d, meldung) {
    if (m.ich && m.status === "frei" && m.rolle === "verwalter") {
      // Eigenes Amt abgeben; die Rueckfrage sorgt dafuer, dass die Gilde nie ohne Verwalter ist.
      const ab = knopf(App.t("gilde.amt_abgeben"), () => rueckfrage(ab.parentElement, App.t("gilde.amt_abgeben_frage"),
        App.t("gilde.amt_abgeben_ja"), (los) => ausfuehren(los, meldung, "gilde_mitglied", m.id, null, "raidlead")));
      return mit("div", "", el("span", "", Mitglied.rolleText(m.rolle)), " ", ab);
    }
    if (m.geschuetzt || m.ich || m.status !== "frei") return el("span", "", Mitglied.rolleText(m.rolle));
    const verwalter = d.mitglieder.filter((x) => x.rolle === "verwalter").length;
    const wahl = el("select", "gilde-rolle");
    wahl.id = `gilde-rolle-${m.id}`;
    wahl.setAttribute("aria-label", App.t("gilde.rolle_von", { name: m.name }));
    // Sich selbst nur herabstufen (Amt abgeben); einen weiteren Verwalter nur bis zur Hoechstzahl.
    for (const r of ROLLEN) {
      const o = el("option", "", Mitglied.rolleText(r));
      o.value = r;
      o.selected = r === m.rolle;
      o.disabled = r === "verwalter" && m.rolle !== "verwalter" && verwalter >= d.verwalter_max;
      wahl.append(o);
    }
    wahl.addEventListener("change", async () => {
      wahl.disabled = true;
      const antwort = await App.api("gilde_mitglied", m.id, null, wahl.value);
      wahl.disabled = false;
      melden(meldung, antwort.fehler);
      if (antwort.fehler) wahl.value = m.rolle;
      else App.aktualisieren();
    });
    return wahl;
  }

  function mitgliedZeile(m, d, meldung) {
    const name = mit("td", "", el("span", "", m.name), m.ich ? pill(App.t("gilde.du"), "akzent") : null,
      m.ueber_discord ? pill(App.t("gilde.ueber_discord"), "grau") : null,
      m.regeln === false ? pill(App.t("gilde.regeln_fehlen"), "gelb", "!") : null);
    const aktionen = mit("div", "gilde-aktionen");
    if (m.status === "frei" && !m.ich && !m.geschuetzt) {
      const auf = offenesRecht === m.id;
      const rechteKnopf = knopf(App.t(auf ? "gilde.rechte_zu" : "gilde.rechte"), () => {
        offenesRecht = auf ? null : m.id;
        App.aktualisieren();
      });
      rechteKnopf.setAttribute("aria-expanded", String(auf));
      const sperren = knopf(App.t("gilde.sperren"), () => rueckfrage(aktionen, App.t("gilde.sperren_frage", { name: m.name }),
        App.t("gilde.sperren_ja"), (los) => ausfuehren(los, meldung, "gilde_mitglied", m.id, "gesperrt", null)));
      sperren.classList.add("gefahr");
      aktionen.append(rechteKnopf, sperren);
    } else if (m.status === "gesperrt" && !m.geschuetzt) {
      const ent = knopf(App.t("gilde.entsperren"), () => ausfuehren(ent, meldung, "gilde_mitglied", m.id, "frei", null));
      aktionen.append(ent);
    }
    return mit("tr", m.ich ? "ich" : "", name, mit("td", "", rolleWahl(m, d, meldung)),
      mit("td", "", Mitglied.statusPill(m.status)), mit("td", "", mit("div", "gilde-pausen", ...Rechte.pills(m.pausen))),
      mit("td", "", aktionen));
  }

  function mitgliederKarte(d) {
    const meldung = meldungFeld();
    const liste = d.mitglieder.filter((m) => m.status !== "wartet");
    const verwalter = d.mitglieder.filter((m) => m.rolle === "verwalter" && m.status === "frei").length;
    const kopf = mit("tr", "", ...["name", "rolle", "status", "rechte", "aktion"].map((s) => el("th", "", App.t(`gilde.spalte.${s}`))));
    const zeilen = [];
    for (const m of liste) {
      zeilen.push(mitgliedZeile(m, d, meldung));
      if (offenesRecht === m.id) {
        const speichern = (knopfEl, recht, an, bis, grund) => ausfuehren(knopfEl, meldung, "gilde_recht", m.id, recht, an, bis, grund);
        const zelle = mit("td", "", Rechte.haken(m, d.rechte, speichern, grenzen.grund_max));
        zelle.colSpan = 5;
        zeilen.push(mit("tr", "gilde-rechte-zeile", zelle));
      }
    }
    const hinweis = verwalter < d.verwalter_empfohlen
      ? el("p", "konto-warnung", App.t(Darstellung.jeZahl("gilde.verwalter_empfohlen", verwalter), { n: verwalter, empfohlen: d.verwalter_empfohlen })) : null;
    // Teil B der Gilden-Vereinbarung: Verwalter und Raid-Leads nur aus EU/EWR und der Schweiz.
    return karte(App.t("gilde.mitglieder_titel"), el("p", "klein", App.t("gilde.mitglieder_text")),
      el("p", "klein", App.t("gilde.rolle_land")), hinweis,
      mit("div", "quer", mit("table", "tabelle dicht gilde-tabelle", mit("thead", "", kopf), mit("tbody", "", ...zeilen))), meldung);
  }

  /* ---------- Zuordnung ---------- */

  /** Auswahlliste aus `{id, name}`; `leer` ist der Text fuer "nichts gewaehlt" (null: ohne diese Zeile). */
  function auswahl(id, eintraege, wert, leer) {
    const s = el("select");
    s.id = id;
    if (leer !== null) {
      const o = el("option", "", leer);
      o.value = "";
      s.append(o);
    }
    for (const e of eintraege) {
      const opt = el("option", "", e.name);
      opt.value = e.id;
      opt.selected = e.id === wert;
      s.append(opt);
    }
    return s;
  }

  /** Eingabe mit Beschriftung darueber und kleinem Hinweis darunter. */
  function feld(eingabe, text, info) {
    const l = el("label", "label", text);
    l.htmlFor = eingabe.id;
    return mit("div", "feld breit", l, eingabe, el("span", "klein grau", info));
  }

  function zuordnungKarte(g, discord) {
    const meldung = meldungFeld();
    const radio = (wert) => {
      const r = el("input");
      r.type = "radio";
      r.name = "gilde-zuordnung";
      r.id = `zuordnung-${wert}`;
      r.value = wert;
      r.checked = g.zuordnung === wert;
      const l = mit("label", "zugang-haken", r, mit("span", "", el("strong", "", App.t(`gilde.zuordnung.${wert}`)), el("span", "klein grau", ` ${App.t(`gilde.zuordnung_text.${wert}`)}`)));
      l.htmlFor = r.id;
      return { r, l };
    };
    const auto = radio("automatisch");
    const frei = radio("freischalten");
    // Umstellen auf automatisch oeffnet die Gilde fuer den ganzen Discord-Server: vorher sagen.
    const warnung = el("p", "konto-warnung", App.t("gilde.zuordnung_warnung"));
    const warnen = () => { warnung.hidden = !(auto.r.checked && g.zuordnung !== "automatisch"); };
    for (const r of [auto.r, frei.r]) r.addEventListener("change", warnen);
    warnen();
    const teile = [auto.l, frei.l, warnung];
    let felder = null;
    if (g.ohne_bot) {
      teile.push(el("p", "klein grau", App.t("gilde.braucht_bot")));
    } else if (discord && !discord.fehler) {
      const rollen = discord.rollen || [];
      const kanaele = (discord.kanaele || []).filter((k) => k.privat);
      felder = {
        zugang_rolle_id: auswahl("gilde-zugang-rolle", rollen, g.zugang_rolle_id, App.t("gilde.keine_rolle")),
        raidlead_rolle_id: auswahl("gilde-lead-rolle", rollen, g.raidlead_rolle_id, App.t("gilde.keine_rolle")),
        kanal_id: auswahl("gilde-kanal", kanaele, g.kanal_id, App.t("gilde.kein_kanal")),
      };
      const bot = el("input");
      bot.type = "checkbox";
      bot.id = "gilde-anfragen-bot";
      bot.checked = g.anfragen_bot;
      felder.anfragen_bot = bot;
      const botLabel = mit("label", "zugang-haken", bot, el("span", "", App.t("gilde.anfragen_bot")));
      botLabel.htmlFor = bot.id;
      teile.push(feld(felder.zugang_rolle_id, App.t("gilde.zugang_rolle"), App.t("gilde.zugang_rolle_text")),
        feld(felder.raidlead_rolle_id, App.t("gilde.lead_rolle"), App.t("gilde.lead_rolle_text")),
        botLabel, feld(felder.kanal_id, App.t("gilde.kanal"), App.t("gilde.kanal_text")));
    } else {
      teile.push(el("p", "klein grau", Darstellung.fehlerText(discord ? discord.fehler : "nicht_erreichbar")));
    }
    const speichern = knopf(App.t("gilde.speichern"), () => {
      const neu = { zuordnung: frei.r.checked ? "freischalten" : "automatisch" };
      if (felder) {
        for (const name of ["zugang_rolle_id", "raidlead_rolle_id", "kanal_id"]) neu[name] = felder[name].value;
        neu.anfragen_bot = felder.anfragen_bot.checked;
      }
      ausfuehren(speichern, meldung, "gilde_einstellungen", neu);
    }, true);
    return karte(App.t("gilde.zuordnung_titel"), el("p", "klein", App.t("gilde.zuordnung_unter")), ...teile,
      mit("div", "knoepfe", speichern), meldung);
  }

  /* ---------- Raid-Termine (Server `/v1/gilde/termine`) ---------- */

  const tt = (s, w) => App.t(`gilde.termine.${s}`, w);
  let termineErgebnis = null; // Ergebnis des letzten Speicherns (Probe-Nachricht) ueber das Neuzeichnen hinweg
  let letzterSprung = null; // Parameter des letzten Sprungs zur Karte; Neuzeichnen mit demselben springt nicht neu

  /** "Mitteleuropäische Zeit (Berlin)": Name der Zone und Ort aus der IANA-Kennung. */
  function zoneText(zone) {
    const ort = zone.split("/").pop().replace(/_/g, " ");
    const name = TerminTeile.zoneName(zone);
    return name === zone || name === ort ? ort : `${name} (${ort})`;
  }

  /** Haken je Discord-Rolle (hoechstens `max`); `werte()` gibt die gewaehlten Nummern. */
  function rollenWahl(gewaehlt, rollen, max) {
    const haken = rollen.map((r) => {
      const i = el("input");
      i.type = "checkbox";
      i.id = `gilde-termin-rolle-${r.id}`;
      i.value = r.id;
      i.checked = gewaehlt.includes(r.id);
      const l = mit("label", "zugang-haken", i, el("span", "", r.name));
      l.htmlFor = i.id;
      return { i, l };
    });
    const sperren = () => {
      const voll = haken.filter((h) => h.i.checked).length >= max;
      haken.forEach((h) => { h.i.disabled = voll && !h.i.checked; });
    };
    haken.forEach((h) => h.i.addEventListener("change", sperren));
    sperren();
    const liste = haken.length ? mit("div", "gilde-termin-rollen", ...haken.map((h) => h.l)) : el("p", "klein", tt("rollen_keine"));
    const gruppe = mit("fieldset", "gilde-termin-feld", el("legend", "label", tt("rollen")), liste,
      el("span", "klein grau", tt("rollen_text", { n: max })));
    return { gruppe, werte: () => haken.filter((h) => h.i.checked).map((h) => h.i.value) };
  }

  /**
   * Eine Probe-Nachricht in #`kanal`; `ok` ist der Text-Schluessel fuer den Erfolg. Bei fehlenden Rechten oder Fehler
   * kommt "Nochmal prüfen", das die Probe erneut in denselben Kanal schickt.
   */
  function probeZeilen(probe, kanal, ok, nochmal) {
    if (probe !== "ok") {
      const p = el("p", "konto-warnung", tt(`probe_${probe}`, { kanal: kanal || "" }));
      p.setAttribute("role", "alert");
      if (probe === "fehlt") return [p];
      const k = knopf(tt("nochmal"), () => nochmal(k));
      return [p, mit("div", "knoepfe", k)];
    }
    const p = el("p", "klein gl-erledigt", `✓ ${tt(ok, { kanal: kanal || "" })}`);
    p.setAttribute("role", "status");
    return [p];
  }

  /** Rueckmeldung nach dem Speichern: Probe im Termin-Kanal, Probe im Rueckblick-Kanal oder nur gespeichert.
   *  `nochmal(knopf, art)` mit art "termin" oder "rueckblick". */
  function ergebnisZeilen(r, nochmal) {
    const zeilen = [];
    if (r.probe) zeilen.push(...probeZeilen(r.probe, r.kanal, "probe_ok", (k) => nochmal(k, "termin")));
    if (r.rueckblick_probe) {
      zeilen.push(...probeZeilen(r.rueckblick_probe, r.rueckblick_kanal, "probe_ok_rueckblick", (k) => nochmal(k, "rueckblick")));
    }
    if (zeilen.length) return zeilen;
    const p = el("p", "klein gl-erledigt", `✓ ${tt("gespeichert")}`);
    p.setAttribute("role", "status");
    return [p];
  }

  /** Kanalliste fuer eine Auswahl; ein gespeicherter Kanal, den es im Discord nicht mehr gibt, steht vorn. */
  function kanalListe(kanaele, id, name) {
    if (!id || kanaele.some((k) => k.id === id)) return kanaele;
    return [{ id, name: tt("kanal_weg", { name: name || id }) }, ...kanaele];
  }

  function termineKarte(e, discord) {
    const kopf = [tt("titel"), el("p", "klein", tt(e.ohne_bot ? "unter_ohne_bot" : "unter"))];
    if (e.fehler || typeof e.zeitzone !== "string") {
      return karte(...kopf, el("p", "klein grau", Darstellung.fehlerText(e.fehler || "unerwartet")));
    }
    const meldung = meldungFeld();
    const teile = [];
    let kanal = null;
    let rueckblick = null;
    let rollen = null;
    if (e.ohne_bot) {
      teile.push(el("p", "klein grau", tt("ohne_bot")));
    } else if (discord && !discord.fehler) {
      // Alle Textkanaele, nicht nur private: Termine sind fuer die ganze Gilde (der Hinweis sagt, wer sie sieht).
      const kanaele = (discord.kanaele || []).map((k) => ({ id: k.id, name: k.name }));
      kanal = auswahl("gilde-termin-kanal", kanalListe(kanaele, e.kanal_id, e.kanal_name), e.kanal_id, App.t("gilde.kein_kanal"));
      const kanalFeld = feld(kanal, tt("kanal"), "");
      const hinweis = kanalFeld.lastChild; // ohne Kanal: sagen, dass der Bot dann nichts postet
      const hinweisSetzen = () => { hinweis.textContent = tt(kanal.value ? "kanal_text" : "kanal_leer"); };
      kanal.addEventListener("change", hinweisSetzen);
      hinweisSetzen();
      // Rueckblicke: Vorgabe unter dem Termin-Post, sonst ein eigener Kanal.
      const rbListe = kanalListe(kanaele, e.rueckblick_kanal_id, e.rueckblick_kanal_name);
      rueckblick = auswahl("gilde-rueckblick-kanal", rbListe, e.rueckblick_kanal_id, tt("rueckblick_termin"));
      teile.push(kanalFeld, feld(rueckblick, tt("rueckblick"), tt("rueckblick_text")));
      rollen = rollenWahl(e.rollen || [], discord.rollen || [], e.rollen_max);
    } else {
      // Ohne Discord laesst sich nichts pruefen: der Server schaut bei jedem Speichern mit Kanal nach.
      return karte(...kopf, el("p", "klein grau", Darstellung.fehlerText(discord ? discord.fehler : "nicht_erreichbar")));
    }
    const zonen = e.zeitzonen.includes(e.zeitzone) ? e.zeitzonen : [e.zeitzone, ...e.zeitzonen];
    const zone = auswahl("gilde-zeitzone", zonen.map((z) => ({ id: z, name: zoneText(z) })), e.zeitzone, null);
    teile.push(feld(zone, tt("zeitzone"), tt("zeitzone_text")));
    // Sprache der Bot-Posts: erst zur Wahl, wenn der Server mehr als eine anbietet.
    const sprachen = (e.sprachen || []).map((s) => ({ id: s.code, name: s.name }));
    const sprache = sprachen.length > 1 ? auswahl("gilde-sprache", sprachen, e.sprache, null) : null;
    if (sprache) teile.push(feld(sprache, tt("sprache"), tt("sprache_text")));
    if (rollen) teile.push(rollen.gruppe);
    /** Speichern; `probe` ("termin", "rueckblick" oder null) schickt die Probe noch einmal in den gewaehlten Kanal. */
    const senden = async (knopfEl, probe) => {
      knopfEl.disabled = true;
      const wert = (auswahlFeld) => (auswahlFeld ? auswahlFeld.value || null : null);
      const werte = [wert(kanal), zone.value, rollen ? rollen.werte() : [], wert(rueckblick)];
      const antwort = await App.api("gilde_termine_setzen", ...werte, probe, wert(sprache));
      knopfEl.disabled = false;
      melden(meldung, antwort.fehler);
      // Kanal bei Discord nicht gefunden oder nicht sichtbar fuer den Bot (Server 422 mit Feld)
      const ungueltig = { kanal_id: "kanal_ungueltig", rueckblick_kanal_id: "rueckblick_ungueltig" }[antwort.feld];
      if (antwort.fehler === "ungueltig" && ungueltig) meldung.textContent = tt(ungueltig);
      if (antwort.fehler) return;
      termineErgebnis = {
        probe: antwort.probe,
        kanal: antwort.kanal_name,
        rueckblick_probe: antwort.rueckblick_probe,
        rueckblick_kanal: antwort.rueckblick_kanal_name,
      };
      App.aktualisieren();
    };
    const speichern = knopf(App.t("gilde.speichern"), () => senden(speichern, null), true);
    const ergebnis = termineErgebnis ? ergebnisZeilen(termineErgebnis, senden) : [];
    termineErgebnis = null;
    const k = karte(...kopf, ...teile, mit("div", "knoepfe", speichern), ...ergebnis, meldung);
    k.id = "gilde-termine";
    k.classList.add("gilde-termine");
    // Die Rueckmeldung liegt unter "Speichern": nach dem Neuzeichnen ganz ins Bild holen.
    if (ergebnis.length) requestAnimationFrame(() => ergebnis[ergebnis.length - 1].scrollIntoView({ block: "nearest" }));
    return k;
  }

  /* ---------- Nachricht an alle ---------- */

  function nachrichtKarte() {
    const meldung = meldungFeld();
    const feld = el("textarea", "hilfe-feld");
    feld.id = "gilde-nachricht";
    feld.rows = 3;
    feld.maxLength = grenzen.nachricht_max;
    feld.placeholder = App.t("gilde.nachricht_beispiel");
    const label = el("label", "label", App.t("gilde.nachricht_label"));
    label.htmlFor = feld.id;
    const fertig = el("p", "klein gl-erledigt");
    fertig.hidden = true;
    const senden = knopf(App.t("gilde.nachricht_senden"), async () => {
      senden.disabled = true;
      const antwort = await App.api("gilde_nachricht", feld.value, null);
      senden.disabled = false;
      melden(meldung, antwort.fehler);
      fertig.hidden = Boolean(antwort.fehler);
      if (!antwort.fehler) {
        fertig.textContent = `✓ ${App.t("gilde.nachricht_fertig", { n: antwort.empfaenger })}`;
        feld.value = "";
      }
    }, true);
    return karte(App.t("gilde.nachricht_titel"), el("p", "klein", App.t("gilde.nachricht_text")), label, feld,
      mit("div", "knoepfe", senden), fertig, meldung);
  }

  /* ---------- Seite ---------- */

  App.seite({
    id: "gilde",
    titelSchluessel: "gilde.titel",
    icon: "gilde",
    menue: false, // coach.js schaltet den Reiter fuer Verwalter und Raid-Leads ein
    async laden() {
      const regeln = await App.api("gilde_regeln");
      if (regeln.fehler || regeln.offen || regeln.rolle !== "verwalter") return { regeln };
      const verwaltung = await App.api("gilde_verwaltung");
      const discord = verwaltung.fehler || verwaltung.gilde.ohne_bot ? null : await App.api("gilde_discord");
      const termine = verwaltung.fehler ? null : await App.api("termine");
      const termineEinst = verwaltung.fehler ? null : await App.api("gilde_termine");
      return { regeln, verwaltung, discord, termine, termineEinst };
    },
    zeichnen(ziel, seite, d, parameter) {
      const gilde = Zugang.aktiveGilde(); // Stand aus /v1/hello: aktive Gilde und ihr Name
      // Verwalter: Knopf zu den Meldungen ihrer Gilde (seiten/meldungen.js, ohne Namen der Meldenden; Mitschauen).
      const verwalter = Boolean(d.verwaltung && !d.verwaltung.fehler);
      ziel.innerHTML = App.titelzeile(App.t("gilde.titel"), gilde ? App.t("gilde.unter", { gilde: gilde.name }) : "", verwalter ? " " : ""); // " ": Platz rechts
      if (verwalter) Meldungen.knopf(ziel.querySelector(".titelzeile .rechts"), "gd-meldungen");
      const teile = gilde ? [el("p", "klein gilde-verantwortlich", Mitglied.verantwortlich(gilde))] : [];
      if (d.regeln.fehler) teile.push(el("section", "karte fehler", Darstellung.fehlerText(d.regeln.fehler)));
      else if (d.regeln.offen) teile.push(regelnKarte(d.regeln));
      else if (d.regeln.rolle === "raidlead") {
        const fragen = knopf(App.t("gilde.zu_den_fragen"), () => App.oeffnen("hilfe"), true);
        const meldung = meldungFeld();
        teile.push(karte(App.t("gilde.lead_titel"), el("p", "", App.t("gilde.lead_text")),
          mit("div", "knoepfe", fragen, leadAbgeben(meldung)), meldung));
      } else if (d.verwaltung && d.verwaltung.fehler) {
        teile.push(el("section", "karte fehler", Darstellung.fehlerText(d.verwaltung.fehler)));
      } else if (d.verwaltung) {
        const v = d.verwaltung;
        if (v.grenzen) grenzen = v.grenzen;
        const wartende = v.mitglieder.filter((m) => m.status === "wartet");
        if (wartende.length) teile.push(wartendeKarte(wartende));
        teile.push(mitgliederKarte(v), mit("div", "spalten", zuordnungKarte(v.gilde, d.discord), nachrichtKarte()));
        if (d.termineEinst) teile.push(termineKarte(d.termineEinst, d.discord));
        // Termine der Gilde absagen oder ganz loeschen; bei einem aelteren Server ohne Termine fehlt die Karte.
        if (d.termine && !d.termine.fehler) teile.push(TermineVerwalten.karte(d.termine.termine));
      }
      ziel.append(...teile);
      ziel.dataset.fertig = "1";
      // Sprung aus dem Reiter Termine: nach dem Zeichnen (die Huelle rollt danach nach oben) zur Karte rollen.
      const sprungZiel = parameter && parameter.abschnitt === "termine" ? ziel.querySelector("#gilde-termine") : null;
      if (sprungZiel && parameter !== letzterSprung) {
        letzterSprung = parameter;
        requestAnimationFrame(() => sprungZiel.scrollIntoView({ block: "start", behavior: App.ruhig() ? "auto" : "smooth" }));
      }
    },
  });
})();

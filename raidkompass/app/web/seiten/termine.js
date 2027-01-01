/* Reiter "Termine": Liste der Termine der Gilde, darunter der gewaehlte mit Aufstellung, "Deine Anmeldung" und "Im
   Discord". Der Server schickt bei jeder Aenderung den Push `termin`; coach.js zeichnet still neu, deshalb stehen
   Eingaben in Modul-Variablen und ein fokussiertes Feld bekommt den Fokus zurueck. */

(() => {
  const esc = (s) => App.esc(s);
  const T = TerminTeile;
  let gewaehlt = null; // Nummer des gezeigten Termins
  let letzterParameter = null;
  let anmeldung = null; // {termin_id, charakter, klasse, spez_id, rolle, kann, aus_build}
  let formular = null; // {modus: "neu"|"bearbeiten", termin_id, version, titel, datum, uhrzeit, bedarf, hinweis, verschoben}
  let rueckfrage = null; // {art, gruppe, frei_wird} nach `fehler: rueckfrage`
  let absagenFrage = false;
  let mehrOffen = null; // Zeile mit offenem Menue (Leitung)
  let meldung = null; // {ort, text, art}
  let zuletzt = null; // {el, seite, d} fuer Neuzeichnen ohne Server
  let nachladen = null;
  let rbGross = false; // Rueckblick-Bild in voller Groesse

  const melden = (ort, text, art = "") => { meldung = { ort, text, art }; };
  const meldungHtml = (ort) => {
    const m = meldung && meldung.ort === ort ? meldung : null;
    return `<p class="klein tm-meldung${m && m.art ? ` ${m.art}` : ""}" role="status">${m ? esc(m.text) : ""}</p>`;
  };

  /** Fehlertext; "Gruppe voll" mit Namen der Gruppe. */
  function fehlerText(r) {
    if (r.fehler === "gruppe_voll" && r.gruppe) return App.t("termine.fehler_gruppe_voll", { gruppe: T.gruppeName(r.gruppe) });
    return Darstellung.fehlerText(r.fehler);
  }

  // ------------------------------------------------------------ Laden

  async function laden(seite, parameter) {
    if (parameter && parameter !== letzterParameter && Number.isInteger(parameter.id)) {
      gewaehlt = parameter.id;
      letzterParameter = parameter;
    }
    const liste = await App.api("termine");
    if (liste.fehler) return { fehler: liste.fehler };
    const ids = liste.termine.map((t) => t.id);
    if (!ids.includes(gewaehlt)) gewaehlt = standardTermin(liste.termine);
    // Nach einem Gildenwechsel gehoert ein offenes "Bearbeiten" zu einem Termin der anderen Gilde.
    if (formular && formular.modus === "bearbeiten" && !ids.includes(formular.termin_id)) formular = null;
    const [termin, spez, charaktere] = await Promise.all([
      gewaehlt === null ? null : App.api("termin", gewaehlt),
      App.api("spezialisierungen"),
      App.api("termin_charaktere"),
    ]);
    // Rueckblick: Python merkt die Vorschau je Termin, nur das erste Oeffnen rechnet aus den Logs.
    const rueckblick = termin && !termin.fehler && rueckblickOffen(termin) ? await App.api("termin_rueckblick", termin.id) : null;
    return { liste, termin, spez: spez && !spez.fehler ? spez : null, charaktere, rueckblick };
  }

  /** Leitung, Abend aus dem Termin ist vorbei, Rueckblick noch nicht gepostet oder verworfen. */
  function rueckblickOffen(t) {
    return t.darf_verwalten && t.status === "vorbei" && t.abend_id !== null && (!t.rueckblick || t.rueckblick.stand === "entwurf");
  }

  /** Ohne Wahl: der laufende oder naechste offene Termin, sonst der letzte der Liste. */
  function standardTermin(termine) {
    const laufend = termine.find((t) => t.status === "laeuft");
    if (laufend) return laufend.id;
    const offen = termine.find((t) => t.status === "offen" && t.anmelden_offen);
    if (offen) return offen.id;
    return termine.length ? termine[termine.length - 1].id : null;
  }

  // ------------------------------------------------------------ Teile

  function terminListe(d) {
    const kacheln = d.liste.termine.map((t) => {
      const zahlen = App.th("termine.liste_belegt", { belegt: T.summe(t.belegt), plaetze: T.summe(t.bedarf) });
      const unten = t.status === "abgesagt" || t.status === "vorbei" ? App.th(`termine.status.${t.status}`)
        : t.ich && t.ich.status === "dabei" ? App.th("termine.liste_dabei") : zahlen;
      return `<button type="button" class="tm-termin${t.id === gewaehlt ? " an" : ""}${t.status === "abgesagt" ? " aus" : ""}" data-aktion="waehlen" data-id="${esc(t.id)}" aria-pressed="${t.id === gewaehlt}">
        <b>${esc(t.titel)}</b><span>${esc(T.zeit(t.beginn))} · ${unten}</span></button>`;
    }).join("");
    const neu = d.liste.darf_anlegen ? `<button type="button" class="knopf akzent tm-neu" data-aktion="neu">+ ${App.th("termine.neu_knopf")}</button>` : "";
    return `<div class="tm-liste">${kacheln}${neu}</div>`;
  }

  function eigenerStatus(t) {
    const ich = t.ich;
    if (!ich) return "";
    if (ich.status === "dabei") {
      return `<span class="pill gruen">✓ ${App.th("termine.kopf.ich_dabei")}</span><span class="pill">${esc(ich.spez)} · ${esc(T.rolleName(ich.rolle))}</span>`;
    }
    if (ich.status === "warteliste") return `<span class="pill gelb">${App.th("termine.kopf.ich_warteliste", { platz: ich.platz ?? "" })}</span>`;
    if (ich.status === "ersatz") return `<span class="pill">${App.th("termine.kopf.ich_ersatz")}</span>`;
    if (ich.status === "entfernt") return `<span class="pill rot">${App.th("termine.kopf.ich_entfernt")}</span>`;
    return "";
  }

  function kopfKarte(t, d) {
    const naechster = standardTermin(d.liste.termine) === t.id;
    const label = t.ich_ersteller ? "dein" : naechster ? "naechster" : "termin";
    const relativ = T.relativ(t.beginn);
    const pillen = [
      `<span class="pill">${esc(T.zeit(t.beginn))}</span>`,
      relativ ? `<span class="pill">${esc(relativ)}</span>` : "",
      t.ersteller_name ? `<span class="pill">${App.th("termine.kopf.lead", { name: t.ersteller_name })}</span>` : "",
      t.status === "abgesagt" ? `<span class="pill rot">${App.th("termine.status.abgesagt")}</span>` : "",
      t.status === "vorbei" ? `<span class="pill grau">${App.th("termine.status.vorbei")}</span>` : "",
      t.status === "laeuft" ? `<span class="pill gruen">${t.laeuft_seit ? App.th("termine.kopf.laeuft_seit", { zeit: Darstellung.uhrzeit(t.laeuft_seit, "") }) : App.th("termine.status.laeuft")}</span>` : "",
      t.status === "offen" && !t.anmelden_offen ? `<span class="pill gelb">${App.th("termine.kopf.zu")}</span>` : "",
      eigenerStatus(t),
    ].join("");
    let unten = "";
    if (t.darf_verwalten && t.status === "offen") {
      unten = abendTeil(t, d) + (absagenFrage
        ? `<p class="tm-frage">${App.th("termine.kopf.absagen_frage")}</p><div class="knoepfe">
            <button type="button" class="knopf akzent" data-aktion="absagen_ja">${App.th("termine.kopf.absagen_ja")}</button>
            <button type="button" class="knopf" data-aktion="absagen_nein">${App.th("termine.kopf.nein")}</button></div>`
        : `<div class="knoepfe"><button type="button" class="knopf" data-aktion="bearbeiten">${App.th("termine.kopf.bearbeiten")}</button>
            <button type="button" class="knopf" data-aktion="absagen">${App.th("termine.kopf.absagen")}</button></div>`);
    } else if (t.darf_verwalten && t.status === "laeuft") {
      unten = `<p class="klein">${App.th("termine.kopf.laeuft_text")}</p><div class="knoepfe">
        <button type="button" class="knopf" data-aktion="zum_abend">${App.th("termine.kopf.zum_abend")}</button></div>`;
    }
    const hinweis = t.hinweis ? `<p class="tm-satz">${esc(t.hinweis)}</p>` : "";
    return `<section class="karte anim held-karte thema-dunkel tm-held">
      <div><div class="label">${App.th(`termine.kopf.${label}`)}</div>
        <div class="boss">${esc(t.titel)}</div>
        <div class="pillen">${pillen}</div>${hinweis}${unten}${meldungHtml("kopf")}</div>
      <div class="neben tm-zahl"><div><div class="label">${App.th("termine.kopf.plaetze")}</div>
        <div class="wert">${T.summe(t.belegt)}/${T.summe(t.bedarf)}</div>
        <div class="klein">${esc(T.freiText(t))}</div></div></div>
    </section>`;
  }

  /** "Raid-Abend starten" fuer die Leitung, sobald der Start erlaubt ist (wie der Server: `abend_start_vor_h`). */
  function abendTeil(t, d) {
    const ab = Date.parse(t.beginn) - (d.liste.abend_start_vor_h || 0) * 3600000;
    if (Number.isNaN(ab)) return "";
    if (Date.now() < ab) {
      const zeit = T.zeit(new Date(ab).toISOString());
      return `<p class="klein tm-abend-ab">${App.th("termine.kopf.abend_ab", { zeit })}</p>`;
    }
    return `<div class="tm-abend">${abendOrt(t, d)}<div class="knoepfe"><button type="button" class="knopf akzent" data-aktion="abend_starten">${App.th("termine.kopf.abend_starten")}</button></div>
      <p class="klein">${App.th("termine.kopf.abend_text")}</p>${meldungHtml("abend")}</div>`;
  }

  // ---------- Wohin es geht ---------- Wer in zwei Gilden ist, sieht vor dem Klick Gilde und Kanal. Kanaele kommen
  // vom Server (`ort` der Liste, nur fuer die Leitung; `discord` eines Termins); alles Fremde geht durch esc.

  /** Kasten `tm-ort` aus Zeilen [Schluessel unter termine.ort, Wert (schon escaped)]; Zeilen ohne Wert fallen weg. */
  function ortKasten(zeilen) {
    const html = zeilen.filter(([, wert]) => wert)
      .map(([label, wert]) => `<span class="label">${App.th(`termine.ort.${label}`)}</span><span class="tm-ort-wert">${wert}</span>`).join("");
    return html ? `<div class="tm-ort">${html}</div>` : "";
  }

  /** "<b>Gilde</b> · ziel" mit dem Namen der aktiven Gilde; `ziel` ist schon escaped. */
  function gildeUnd(ziel = "") {
    const g = Zugang.aktiveGilde();
    return [g && g.name ? `<b>${esc(g.name)}</b>` : "", ziel].filter(Boolean).join(" · ");
  }

  /** "#name", ohne bekannten Namen der Text `ohne` (Schluessel unter termine.ort). */
  const kanalText = (name, ohne) => (name ? App.th("termine.ort.kanal", { kanal: name }) : App.th(`termine.ort.${ohne}`));

  /** Wohin der Rueckblick des Termins geht, in der Reihenfolge von `termine.rueckblick_ziel` auf dem Server
      (Rueckblick-Kanal, sonst unter dem Termin-Post, sonst Termin-Kanal); ohne `ort` leer. */
  function rueckblickZiel(o, s) {
    if (!o) return "";
    if (o.ohne_bot || s.ohne_bot) return App.th("termine.ort.nur_app");
    if (o.rueckblick_kanal) return kanalText(o.rueckblick_kanal_name, "rueckblick_kanal");
    if (s.kanal_id) return s.kanal_name ? App.th("termine.ort.unter_termin", { kanal: s.kanal_name }) : App.th("termine.ort.unter_termin_ohne");
    if (o.kanal) return kanalText(o.kanal_name, "termin_kanal");
    return App.th("termine.ort.kein_kanal");
  }

  /** Vor "Raid-Abend starten": fuer welche Gilde der Abend laeuft und wohin der Rueckblick geht. */
  const abendOrt = (t, d) => ortKasten([["abend_fuer", gildeUnd()], ["rueckblick", rueckblickZiel(d.liste.ort, t.discord)]]);

  /**
   * Im Formular: wohin der Termin geht, neu nach `ort` der Gilde, beim Bearbeiten dorthin, wo sein Post steht. Ohne
   * `ort` (aelterer Server) postet der Bot, den Kanal legt der Verwalter fest.
   */
  function formularOrt(d, f) {
    const t = f.modus === "neu" ? null : d.liste.termine.find((x) => x.id === f.termin_id);
    const ziel = t ? { ohne_bot: t.discord.ohne_bot, kanal: Boolean(t.discord.kanal_id), kanal_name: t.discord.kanal_name } : d.liste.ort;
    if (!ziel) {
      return `${ortKasten([["termin_fuer", gildeUnd()]])}<p class="klein">${App.th("termine.formular.neu_text")} ${App.th("termine.formular.kanal")}</p>`;
    }
    if (ziel.ohne_bot) return `${ortKasten([["termin_fuer", gildeUnd()]])}<p class="klein">${App.th("termine.discord.ohne_bot")}</p>`;
    if (!ziel.kanal) {
      const verwalter = Zugang.aktiveGilde()?.rolle === "verwalter";
      const festlegen = verwalter
        ? `<div class="knoepfe"><button type="button" class="knopf" data-aktion="kanal_festlegen">${App.th("termine.discord.kanal_festlegen")}</button></div>` : "";
      return `${ortKasten([["termin_fuer", gildeUnd()]])}<p class="klein"><span class="pill gelb">!</span> ${App.th(verwalter ? "termine.discord.kein_kanal_verwalter" : "termine.discord.kein_kanal")}</p>${festlegen}`;
    }
    return ortKasten([["gepostet_in", gildeUnd(kanalText(ziel.kanal_name, "termin_kanal"))]]);
  }

  // ---------- Rueckblick ----------

  /**
   * Wohin der Rueckblick geht: `ort` ist der Stand am Termin, beim ersten Oeffnen die Vorschau. `art` "ziel" vor dem
   * Posten, "gepostet" danach.
   */
  function rueckblickOrt(ort, art) {
    if (!ort || !ort.eigener_kanal) return App.th(`termine.rueckblick.${art}`);
    if (!ort.kanal_name) return App.th(`termine.rueckblick.${art}_eigen`);
    return App.th(`termine.rueckblick.${art}_kanal`, { kanal: ort.kanal_name });
  }

  function rueckblickKarte(t, d) {
    if (!t.darf_verwalten || t.status !== "vorbei" || t.abend_id === null) return "";
    const r = t.rueckblick;
    const titel = (s) => `<div class="karte-titel"><span>${App.th(`termine.rueckblick.${s}`)}</span>
      <span class="pill akzent">${App.th("termine.rueckblick.nur_du")}</span></div>`;
    if (r && r.stand === "gepostet") {
      return `<section class="karte anim tm-voll tm-rueckblick">${titel("titel_gepostet")}
        <p><span class="pill gruen">✓</span> ${rueckblickOrt(r, "gepostet")}</p></section>`;
    }
    if (r && r.stand === "verworfen") {
      return `<section class="karte anim tm-voll tm-rueckblick">${titel("titel_verworfen")}
        <p class="klein">${App.th("termine.rueckblick.verworfen")}</p><div class="knoepfe">
        <button type="button" class="knopf" data-aktion="rueckblick_neu">${App.th("termine.rueckblick.doch")}</button></div>${meldungHtml("rueckblick")}</section>`;
    }
    const v = d.rueckblick;
    if (!v || v.fehler) {
      const code = v ? v.fehler : "unerwartet";
      const eigen = ["anderer_pc", "keine_kaempfe"].includes(code);
      const text = eigen ? App.th(`termine.rueckblick.${code}`) : esc(fehlerText({ fehler: code }));
      const neu = code === "anderer_pc" ? "" : `<div class="knoepfe"><button type="button" class="knopf" data-aktion="rueckblick_neu">${App.th("termine.rueckblick.neu")}</button></div>`;
      return `<section class="karte anim tm-voll tm-rueckblick">${titel("titel")}<p>${text}</p>${neu}${meldungHtml("rueckblick")}</section>`;
    }
    const bild = v.bild_png
      ? `<img class="tm-rb-bild" src="data:image/png;base64,${esc(v.bild_png)}" alt="${esc(v.alt)}">`
      : `<p class="klein">${App.th("termine.rueckblick.ohne_bild")}</p>`;
    return `<section class="karte anim tm-voll tm-rueckblick${rbGross ? " gross" : ""}">${titel("titel")}
      <div class="tm-rb">${bild}<div class="tm-rb-text"><p class="tm-rb-zeile">${esc(v.text)}</p>
        <p class="klein">${App.th("termine.rueckblick.satz")}</p>
        <p class="tm-rb-ziel">${rueckblickOrt(r || v, "ziel")}</p>
        <div class="knoepfe"><button type="button" class="knopf akzent" data-aktion="rueckblick_posten">${App.th("termine.rueckblick.posten")}</button>
          ${v.bild_png ? `<button type="button" class="knopf" data-aktion="rueckblick_gross" aria-pressed="${rbGross}">${App.th(rbGross ? "termine.rueckblick.klein" : "termine.rueckblick.ganz")}</button>` : ""}
          <button type="button" class="knopf" data-aktion="rueckblick_nicht">${App.th("termine.rueckblick.nicht")}</button></div>
        <p class="klein tm-rb-neu"><button type="button" class="knopf klein" data-aktion="rueckblick_neu">${App.th("termine.rueckblick.neu")}</button></p>
        ${meldungHtml("rueckblick")}</div></div></section>`;
  }

  function aufstellungKarte(t, d) {
    const opt = { leitung: t.darf_verwalten && t.status === "offen", offen: mehrOffen, klassen: d.liste.klassen };
    return `<section class="karte anim tm-voll"><div class="karte-titel"><span>${App.th("termine.aufstellung.titel")}</span>
      <span class="tm-live">${App.th("termine.aufstellung.live")}</span></div>
      <p class="klein">${App.th(opt.leitung ? "termine.aufstellung.text_lead" : "termine.aufstellung.text")}</p>
      ${T.aufstellung(t, opt)}${meldungHtml("aufstellung")}</section>`;
  }

  // ------------------------------------------------------------ Deine Anmeldung

  /** Startwerte der Anmeldung: die eigene, sonst leer (Klasse und Spezialisierung kommen mit dem Charakter). */
  function anmeldungBeginnen(t) {
    if (anmeldung && anmeldung.termin_id === t.id) return;
    const ich = t.ich && ["dabei", "warteliste", "ersatz"].includes(t.ich.status) ? t.ich : null;
    anmeldung = {
      termin_id: t.id, charakter: null, aus_build: false,
      klasse: ich ? ich.klasse : null, spez_id: ich ? ich.spez_id : 0,
      rolle: ich ? ich.rolle : "dps", kann: ich ? [...ich.kann] : [],
    };
    rueckfrage = null;
  }

  function spezListe(d, klasse) {
    const k = d.spez && d.spez.klassen.find((x) => x.id === klasse);
    return k ? k.spez : [];
  }

  function spezName(d, klasse, spezId) {
    const s = spezListe(d, klasse).find((x) => x.id === spezId);
    return s ? s.name : T.klassenName(klasse);
  }

  function charakterTeil(d) {
    const c = d.charaktere || {};
    if (c.fehler || c.status === "aus" || c.status === "recht_fehlt") {
      return `<p class="klein">${App.th("termine.anmeldung.ohne_schluessel")}</p>`;
    }
    if (!c.charaktere || !c.charaktere.length) {
      return c.status === "laedt" ? `<p class="klein">${App.th("termine.anmeldung.laedt")}</p>` : "";
    }
    const kacheln = c.charaktere.map((x) => `<button type="button" class="tm-char${anmeldung.charakter === x.name ? " an" : ""}" data-aktion="charakter" data-name="${esc(x.name)}" aria-pressed="${anmeldung.charakter === x.name}">
      ${T.token(x.klasse, d.liste.klassen)}<span><span class="tm-char-name">${esc(x.name)}</span><span class="klein">${esc(T.klassenName(x.klasse))}</span></span></button>`).join("");
    return `<div class="tm-feld"><span class="label">${App.th("termine.anmeldung.charakter")}</span><div class="tm-chars">${kacheln}</div></div>`;
  }

  function auswahlTeil(d) {
    const klassen = d.spez ? d.spez.klassen : [];
    const klasseOpt = [`<option value="">–</option>`, ...klassen.map((k) => `<option value="${esc(k.id)}"${k.id === anmeldung.klasse ? " selected" : ""}>${esc(T.klassenName(k.id))}</option>`)].join("");
    const spez = spezListe(d, anmeldung.klasse);
    const spezOpt = spez.map((s) => `<option value="${esc(s.id)}"${s.id === anmeldung.spez_id ? " selected" : ""}>${esc(s.name)}</option>`).join("");
    const herkunft = anmeldung.aus_build ? `<p class="klein">${App.th("termine.anmeldung.aktiver_build")}</p>` : "";
    return `<div class="tm-reihe">
      <label class="feld"><span class="label">${App.th("termine.anmeldung.klasse")}</span><select data-feld="klasse">${klasseOpt}</select></label>
      <label class="feld"><span class="label">${App.th("termine.anmeldung.spez")}</span><select data-feld="spez"${spez.length ? "" : " disabled"}>${spezOpt}</select></label></div>${herkunft}`;
  }

  function rollenTeil(d) {
    const rollen = Object.keys(d.liste.rolle_gruppe);
    const max = d.liste.grenzen.kann_max;
    const wahl = (r, an, art) => `<button type="button" class="tm-wahl${an ? " an" : ""}${art === "kann" && an ? " mehr" : ""}" data-aktion="${art}" data-rolle="${r}" aria-pressed="${an}">${an ? "✓ " : ""}${T.symbol(T.ROLLE_SYMBOL[r], 16)} ${App.th(`termine.rolle.${r}`)}</button>`;
    const kann = d.liste.kann.filter((r) => r !== anmeldung.rolle);
    return `<div class="tm-feld"><span class="label">${App.begriff("termin_rolle", App.t("termine.anmeldung.rolle"), false, true)}</span>
        <div class="tm-auswahl">${rollen.map((r) => wahl(r, r === anmeldung.rolle, "rolle")).join("")}</div></div>
      <div class="tm-feld"><span class="label">${App.th("termine.anmeldung.kann_auch", { n: max })}</span>
        <div class="tm-auswahl">${kann.map((r) => wahl(r, anmeldung.kann.includes(r), "kann")).join("")}</div></div>`;
  }

  function vorschau(d, t) {
    if (!anmeldung.klasse) return "";
    const z = {
      nr: 0, name: d.liste.ich_name || "", klasse: anmeldung.klasse, spez: spezName(d, anmeldung.klasse, anmeldung.spez_id),
      rolle: anmeldung.rolle, gruppe: d.liste.rolle_gruppe[anmeldung.rolle], kann: anmeldung.kann, ich: false,
      lead: t.ich_ersteller,
    };
    return `<div class="tm-vorschau"><div class="label">${App.th("termine.anmeldung.vorschau")}</div>${T.slot(z, { klassen: d.liste.klassen })}</div>`;
  }

  function anmeldeKarte(t, d) {
    const ich = t.ich && ["dabei", "warteliste", "ersatz"].includes(t.ich.status) ? t.ich : null;
    const titel = ich ? "titel" : "titel_neu";
    let inhalt;
    if (t.ich && t.ich.status === "entfernt") {
      inhalt = `<p class="klein">${App.th("termine.anmeldung.entfernt")}</p>`;
    } else if (t.status === "abgesagt") {
      inhalt = `<p class="klein">${App.th("termine.kopf.abgesagt")}</p>`;
    } else if (t.status !== "offen" || !t.anmelden_offen) {
      inhalt = `<p class="klein">${App.th("termine.anmeldung.zu")}</p>`;
    } else {
      anmeldungBeginnen(t);
      const text = ich ? `text_${ich.status}` : "text_neu";
      const knoepfe = ich
        ? `<button type="button" class="knopf akzent" data-aktion="senden" data-art="${ich.status === "ersatz" ? "ersatz" : "dabei"}">${App.th("termine.anmeldung.speichern")}</button>
           <button type="button" class="knopf" data-aktion="abmelden">${App.th("termine.anmeldung.abmelden")}</button>`
        : `<button type="button" class="knopf akzent" data-aktion="senden" data-art="dabei">${App.th("termine.anmeldung.anmelden")}</button>
           <button type="button" class="knopf" data-aktion="senden" data-art="ersatz">${App.th("termine.anmeldung.als_ersatz")}</button>`;
      const frage = rueckfrage ? `<p class="tm-frage">${App.th("termine.anmeldung.rueckfrage", { gruppe: T.gruppeName(rueckfrage.gruppe), frei_wird: T.gruppeName(rueckfrage.frei_wird) })}</p>
        <div class="knoepfe"><button type="button" class="knopf akzent" data-aktion="rueckfrage_ja">${App.th("termine.anmeldung.rueckfrage_ja")}</button>
        <button type="button" class="knopf" data-aktion="rueckfrage_nein">${App.th("termine.kopf.nein")}</button></div>` : "";
      inhalt = `<p class="klein">${App.th(`termine.anmeldung.${text}`)}</p>${charakterTeil(d)}${auswahlTeil(d)}${rollenTeil(d)}${vorschau(d, t)}
        <p class="klein tm-privat">${App.th("termine.anmeldung.privat")}</p>
        ${frage || `<div class="knoepfe">${knoepfe}</div>`}`;
    }
    return `<section class="karte anim tm-anmeldung"><div class="karte-titel"><span>${App.th(`termine.anmeldung.${titel}`)}</span></div>
      ${inhalt}${meldungHtml("anmeldung")}</section>`;
  }

  // ------------------------------------------------------------ Neuer Termin / Bearbeiten

  function formularKarte(d) {
    const f = formular;
    const g = d.liste.grenzen;
    const summe = T.summe(f.bedarf);
    const stufe = (gr) => `<div class="tm-stufe"><span>${T.symbol({ heal: "herz", boon: "sanduhr", dps: "schwert" }[gr], 18)} ${App.th(`termine.gruppe.${gr}`)}</span>
      <span class="tm-stufe-knoepfe"><button type="button" class="tm-rund" data-aktion="stufe" data-gruppe="${gr}" data-schritt="-1" aria-label="${esc(App.t("termine.formular.weniger", { gruppe: T.gruppeName(gr) }))}"${f.bedarf[gr] <= 0 ? " disabled" : ""}>−</button>
      <span class="mono tm-stufe-wert">${f.bedarf[gr]}</span>
      <button type="button" class="tm-rund" data-aktion="stufe" data-gruppe="${gr}" data-schritt="1" aria-label="${esc(App.t("termine.formular.mehr", { gruppe: T.gruppeName(gr) }))}"${summe >= g.plaetze_max ? " disabled" : ""}>+</button></span></div>`;
    const zone = T.zoneName((d.liste.termine.find((t) => t.zeitzone) || {}).zeitzone);
    const verschoben = f.verschoben && f.verschoben.length
      ? `<p class="tm-frage">${App.th("termine.formular.verschoben", { namen: f.verschoben.join(", ") })}</p>` : "";
    // Ohne Bot oder Kanal postet niemand: dann heisst der Knopf nur "Anlegen", passend zum Kasten darueber.
    const o = d.liste.ort;
    const anlegen = o && (o.ohne_bot || !o.kanal) ? "termine.formular.anlegen_ohne_post" : "termine.formular.anlegen";
    const haupt = f.verschoben && f.verschoben.length ? App.th("termine.formular.trotzdem")
      : App.th(f.modus === "neu" ? anlegen : "termine.formular.speichern");
    return `<section class="karte anim tm-formular"><div class="karte-titel"><span>${App.th(f.modus === "neu" ? "termine.formular.neu" : "termine.formular.bearbeiten")}</span></div>
      ${formularOrt(d, f)}
      <label class="feld tm-feld"><span class="label">${App.th("termine.formular.titel")}</span>
        <input type="text" data-feld="titel" maxlength="${esc(g.titel_max)}" value="${esc(f.titel)}" placeholder="${esc(App.t("termine.formular.titel_beispiel"))}"></label>
      <div class="tm-reihe tm-feld"><label class="feld"><span class="label">${App.th("termine.formular.datum")}</span><input type="date" data-feld="datum" value="${esc(f.datum)}"></label>
        <label class="feld"><span class="label">${App.th("termine.formular.uhrzeit")}</span><input type="time" data-feld="uhrzeit" value="${esc(f.uhrzeit)}"></label></div>
      <p class="klein">${zone ? App.th("termine.formular.zeit_hinweis", { zone }) : App.th("termine.formular.zeit_hinweis_ohne")}</p>
      <div class="tm-feld"><span class="label">${App.th("termine.formular.plaetze")}</span>${["heal", "boon", "dps"].map(stufe).join("")}
        <p class="klein">${App.th("termine.formular.zusammen", { n: summe })}</p></div>
      <label class="feld tm-feld"><span class="label">${App.th("termine.formular.hinweis")}</span>
        <input type="text" data-feld="hinweis" maxlength="${esc(g.hinweis_max)}" value="${esc(f.hinweis)}" placeholder="${esc(App.t("termine.formular.hinweis_beispiel"))}"></label>
      ${verschoben}<div class="knoepfe"><button type="button" class="knopf akzent" data-aktion="formular_senden">${haupt}</button>
        <button type="button" class="knopf" data-aktion="formular_zu">${App.th("termine.formular.abbrechen")}</button></div>
      ${meldungHtml("formular")}</section>`;
  }

  /** Morgen, 20:00 Uhr als Vorschlag fuer einen neuen Termin. */
  function neuesFormular(d) {
    const morgen = new Date(Date.now() + 86400000);
    const zwei = (n) => String(n).padStart(2, "0");
    return {
      modus: "neu", titel: "", datum: `${morgen.getFullYear()}-${zwei(morgen.getMonth() + 1)}-${zwei(morgen.getDate())}`,
      uhrzeit: "20:00", bedarf: { ...d.liste.vorlage }, hinweis: "", verschoben: null,
    };
  }

  // ------------------------------------------------------------ Im Discord

  function discordKarte(t) {
    const s = t.discord;
    let text = "aktuell";
    if (s.ohne_bot) text = "ohne_bot";
    // Ohne Kanal: Verwalter kommen mit einem Klick zur Einstellung ("Gilde verwalten", Karte Raid-Termine).
    else if (!s.kanal_id) text = Zugang.aktiveGilde()?.rolle === "verwalter" ? "kein_kanal_verwalter" : "kein_kanal";
    else if (s.fehler) text = s.fehler;
    else if (!s.gepostet) text = "noch_nicht";
    else if (!s.aktuell) text = "gleich";
    const neuPosten = t.darf_verwalten && s.fehler && t.status === "offen"
      ? `<div class="knoepfe"><button type="button" class="knopf" data-aktion="neu_posten">${App.th("termine.discord.neu_posten")}</button></div>` : "";
    const festlegen = text === "kein_kanal_verwalter"
      ? `<div class="knoepfe"><button type="button" class="knopf akzent" data-aktion="kanal_festlegen">${App.th("termine.discord.kanal_festlegen")}</button></div>` : "";
    const farbe = s.fehler ? "rot" : text === "aktuell" ? "gruen" : text === "kein_kanal_verwalter" ? "gelb" : "grau";
    const kanal = s.kanal_name && !s.ohne_bot ? `<p class="klein">${App.th("termine.discord.kanal", { name: s.kanal_name })}</p>` : "";
    const oeffnen = s.link && !s.fehler
      ? `<div class="knoepfe"><button type="button" class="knopf" data-aktion="discord_oeffnen">${App.th("termine.discord.oeffnen")}</button></div>` : "";
    return `<section class="karte anim tm-discord"><div class="karte-titel"><span>${App.th("termine.discord.titel")}</span></div>
      ${kanal}<p><span class="pill ${farbe}">${s.fehler || text.startsWith("kein_kanal") ? "!" : text === "aktuell" ? "✓" : "…"}</span> ${App.th(`termine.discord.${text}`)}</p>
      ${festlegen}${oeffnen}${neuPosten}${meldungHtml("discord")}</section>`;
  }

  // ------------------------------------------------------------ Zeichnen

  function zeichnen(el, seite, d) {
    zuletzt = { el, seite, d };
    const fokus = fokusMerken(el);
    const lead = d.liste && d.liste.darf_anlegen;
    const kopf = App.titelzeile(App.t("nav.termine"), App.t(lead ? "termine.unter_lead" : "termine.unter"));
    if (d.fehler) {
      el.innerHTML = kopf + Darstellung.fehlerKarte(d.fehler);
      return;
    }
    const t = d.termin && !d.termin.fehler ? d.termin : null;
    const form = formular ? formularKarte(d) : "";
    let inhalt;
    if (!d.liste.termine.length) {
      const leer = `<section class="karte anim"><div class="karte-titel"><span>${App.th("termine.leer_titel")}</span></div>
        <p class="klein">${App.th(lead ? "termine.leer_text_lead" : "termine.leer_text")}</p>
        ${lead && !formular ? `<div class="knoepfe"><button type="button" class="knopf akzent" data-aktion="neu">+ ${App.th("termine.neu_knopf")}</button></div>` : ""}</section>`;
      inhalt = `<div class="tm-raster-seite">${leer}${form}</div>`;
    } else if (!t) {
      inhalt = terminListe(d) + (d.termin && d.termin.fehler ? Darstellung.fehlerKarte(d.termin.fehler) : "") + form;
    } else {
      inhalt = `${terminListe(d)}<div class="tm-raster-seite">${kopfKarte(t, d)}${rueckblickKarte(t, d)}${aufstellungKarte(t, d)}
        <div class="spalte">${anmeldeKarte(t, d)}</div><div class="spalte">${form}${discordKarte(t)}</div></div>`;
    }
    el.innerHTML = kopf + inhalt;
    verdrahten(el, d, t);
    fokusZurueck(el, fokus);
    nachladenPlanen(d);
  }

  /** Fokus und Cursor eines Eingabefelds ueber das Neuzeichnen retten (Push waehrend der Eingabe). */
  function fokusMerken(el) {
    const a = document.activeElement;
    if (!a || !el.contains(a) || !a.dataset.feld) return null;
    return { feld: a.dataset.feld, start: a.selectionStart, ende: a.selectionEnd };
  }

  function fokusZurueck(el, fokus) {
    if (!fokus) return;
    const f = el.querySelector(`[data-feld="${CSS.escape(fokus.feld)}"]`);
    if (!f) return;
    f.focus();
    try { if (fokus.start !== null) f.setSelectionRange(fokus.start, fokus.ende); } catch (e) { /* Datum und Uhrzeit kennen keine Auswahl */ }
  }

  /** Kommen die Charaktere noch, nach `nachladen_ms` still neu laden. */
  function nachladenPlanen(d) {
    clearTimeout(nachladen);
    const c = d.charaktere;
    if (!c || c.status !== "laedt" || !Number.isInteger(c.nachladen_ms)) return;
    nachladen = setTimeout(() => { if (App.aktiveSeite() && App.aktiveSeite().id === "termine") App.aktualisieren(); }, c.nachladen_ms);
  }

  const malen = () => { if (zuletzt) zeichnen(zuletzt.el, zuletzt.seite, zuletzt.d); };

  /** Antwort mit Termin (TerminAntwort, AnmeldeAntwort) uebernehmen, ohne neu zu laden. */
  function uebernehmen(termin) {
    const d = zuletzt.d;
    d.termin = termin;
    gewaehlt = termin.id;
    const i = d.liste.termine.findIndex((x) => x.id === termin.id);
    const kopf = { ...termin };
    delete kopf.aufstellung;
    if (i >= 0) d.liste.termine[i] = kopf;
    else d.liste.termine.push(kopf);
  }

  // ------------------------------------------------------------ Aktionen

  async function senden(art, bestaetigt = false) {
    const a = anmeldung;
    if (!a || !a.klasse) {
      melden("anmeldung", App.t("termine.anmeldung.text_neu"), "rot");
      return malen();
    }
    const r = await App.api("termin_anmelden", a.termin_id, {
      klasse: a.klasse, spez_id: a.spez_id, rolle: a.rolle, kann: a.kann, art, bestaetigt,
    });
    if (r.fehler === "rueckfrage") {
      rueckfrage = { art, gruppe: r.gruppe, frei_wird: r.frei_wird };
      return malen();
    }
    rueckfrage = null;
    if (r.fehler) {
      melden("anmeldung", fehlerText(r), "rot");
      if (r.fehler === "veraltet") return App.aktualisieren();
      return malen();
    }
    uebernehmen(r.termin);
    anmeldung = null;
    const text = r.status === "warteliste" ? App.t("termine.anmeldung.ergebnis_warteliste", { gruppe: T.gruppeName(r.gruppe), platz: r.platz ?? "" })
      : App.t(r.status === "ersatz" ? "termine.anmeldung.ergebnis_ersatz" : "termine.anmeldung.ergebnis_dabei");
    melden("anmeldung", text, "gruen");
    malen();
  }

  async function formularSenden() {
    const f = formular;
    if (!f.titel.trim() || !f.datum || !f.uhrzeit) {
      melden("formular", App.t("termine.formular.fehlt"), "rot");
      return malen();
    }
    const daten = { titel: f.titel, datum: f.datum, uhrzeit: f.uhrzeit, bedarf: f.bedarf, hinweis: f.hinweis };
    let r;
    if (f.modus === "neu") {
      r = await App.api("termin_anlegen", daten);
    } else {
      // Erst fragen, wer auf die Warteliste rutschen wuerde; steht das schon da, gilt der Klick als "trotzdem".
      const pruefen = f.verschoben === null;
      r = await App.api("termin_aendern", f.termin_id, { ...daten, version: f.version, nur_pruefen: pruefen });
      if (!r.fehler && pruefen && r.verschoben.length) {
        f.verschoben = r.verschoben;
        return malen();
      }
      if (!r.fehler && pruefen) r = await App.api("termin_aendern", f.termin_id, { ...daten, version: f.version, nur_pruefen: false });
    }
    if (r.fehler) {
      melden("formular", fehlerText(r), "rot");
      if (r.fehler === "veraltet") { formular = null; return App.aktualisieren(); }
      return malen();
    }
    const neu = f.modus === "neu";
    formular = null;
    uebernehmen(r.termin);
    melden("kopf", App.t(neu ? "termine.formular.angelegt" : "termine.anmeldung.gespeichert"), "gruen");
    malen();
  }

  async function leitungAntwort(r, ort) {
    if (r.fehler) {
      melden(ort, fehlerText(r), "rot");
      if (r.fehler === "veraltet") return App.aktualisieren();
      return malen();
    }
    uebernehmen(r.termin);
    malen();
  }

  /**
   * Charakter gewaehlt: Klasse und Spezialisierung des aktiven Builds vorbelegen. Kommt der Build noch, nach
   * `nachladen_ms` erneut fragen (hoechstens fuenfmal).
   */
  async function charakterWaehlen(name, versuch) {
    if (!anmeldung) return;
    anmeldung.charakter = name;
    const r = await App.api("termin_charakter_spez", name);
    if (!anmeldung || anmeldung.charakter !== name) return;
    if (!r.fehler && r.klasse) {
      anmeldung.klasse = r.klasse;
      anmeldung.spez_id = r.spez_id;
      anmeldung.aus_build = r.status === "ok";
    }
    malen();
    if (!r.fehler && r.status === "laedt" && versuch < 5 && Number.isInteger(r.nachladen_ms)) {
      setTimeout(() => charakterWaehlen(name, versuch + 1), r.nachladen_ms);
    }
  }

  function verdrahten(el, d, t) {
    const klick = (aktion, fn) => el.querySelectorAll(`[data-aktion="${aktion}"]`).forEach((k) => k.addEventListener("click", () => fn(k)));
    const feld = (name, fn, art = "input") => el.querySelectorAll(`[data-feld="${name}"]`).forEach((f) => f.addEventListener(art, () => fn(f)));
    klick("waehlen", (k) => { gewaehlt = Number(k.dataset.id); anmeldung = null; absagenFrage = false; mehrOffen = null; meldung = null; App.aktualisieren(); });
    klick("neu", () => { formular = neuesFormular(d); meldung = null; malen(); const f = el.querySelector('[data-feld="titel"]'); if (f) { f.scrollIntoView({ block: "center" }); f.focus(); } });
    klick("formular_zu", () => { formular = null; meldung = null; malen(); });
    klick("formular_senden", formularSenden);
    klick("stufe", (k) => {
      const g = k.dataset.gruppe;
      formular.bedarf[g] = Math.max(0, formular.bedarf[g] + Number(k.dataset.schritt));
      formular.verschoben = null;
      malen();
    });
    for (const name of ["titel", "datum", "uhrzeit", "hinweis"]) feld(name, (f) => { formular[name] = f.value; formular.verschoben = null; });
    // Ohne Kanal (Karte "Im Discord" oder Formular): Verwalter kommen mit einem Klick zur Einstellung.
    klick("kanal_festlegen", () => App.oeffnen("gilde", { abschnitt: "termine" }));
    if (!t) return;
    // Kopf (Leitung)
    klick("bearbeiten", () => {
      formular = {
        modus: "bearbeiten", termin_id: t.id, version: t.version, titel: t.titel, datum: t.ortszeit.datum,
        uhrzeit: t.ortszeit.uhrzeit, bedarf: { ...t.bedarf }, hinweis: t.hinweis, verschoben: null,
      };
      meldung = null;
      malen();
      const f = el.querySelector('[data-feld="titel"]');
      if (f) f.scrollIntoView({ block: "center" });
    });
    klick("absagen", () => { absagenFrage = true; malen(); });
    klick("absagen_nein", () => { absagenFrage = false; malen(); });
    klick("absagen_ja", async () => { absagenFrage = false; leitungAntwort(await App.api("termin_absagen", t.id, t.version), "kopf"); });
    klick("neu_posten", async () => leitungAntwort(await App.api("termin_neu_posten", t.id), "discord"));
    // Start wie auf der Seite Raid-Abend; danach laeuft der Termin.
    klick("abend_starten", async (k) => {
      k.disabled = true;
      const r = await AbendSteuer.ausTermin(t.id);
      if (r.fehler) {
        const text = r.fehler === "zu_frueh" && r.ab ? App.t("termine.kopf.abend_ab", { zeit: T.zeit(r.ab) }) : AbendSteuer.fehlerText(r.fehler);
        melden("abend", text, "rot");
        return malen();
      }
      melden("kopf", App.t("termine.kopf.abend_gestartet"), "gruen");
      App.aktualisieren();
    });
    klick("zum_abend", () => App.oeffnen("abend"));
    // Rueckblick: posten erst auf Klick; "Nicht posten" laesst ihn liegen; neu rechnen nach neuen Logs.
    klick("rueckblick_gross", () => { rbGross = !rbGross; malen(); });
    klick("rueckblick_posten", async (k) => {
      k.disabled = true;
      const r = await App.api("termin_rueckblick_posten", t.id);
      if (r.fehler) { melden("rueckblick", fehlerText(r), "rot"); return malen(); }
      uebernehmen(r.termin);
      d.rueckblick = null;
      malen();
    });
    klick("rueckblick_nicht", async () => leitungAntwort(await App.api("termin_rueckblick_verwerfen", t.id), "rueckblick"));
    klick("rueckblick_neu", async (k) => {
      k.disabled = true;
      melden("rueckblick", App.t("termine.rueckblick.laedt"));
      malen();
      const r = await App.api("termin_rueckblick", t.id, true);
      if (r.fehler && !["anderer_pc", "keine_kaempfe"].includes(r.fehler)) { melden("rueckblick", fehlerText(r), "rot"); return malen(); }
      App.aktualisieren();
    });
    klick("discord_oeffnen", async () => {
      const r = await App.api("termin_discord_oeffnen", t.id);
      if (r && r.fehler) { melden("discord", fehlerText(r), "rot"); malen(); }
    });
    // Aufstellung (Leitung)
    klick("mehr", (k) => { const nr = Number(k.dataset.nr); mehrOffen = mehrOffen === nr ? null : nr; malen(); });
    klick("mehr_zu", () => { mehrOffen = null; malen(); });
    klick("nachruecken", async (k) => leitungAntwort(await App.api("termin_nachruecken", t.id, Number(k.dataset.nr), t.version), "aufstellung"));
    klick("entfernen", async (k) => {
      const grund = el.querySelector('[data-feld="grund"]');
      mehrOffen = null;
      leitungAntwort(await App.api("termin_entfernen", t.id, Number(k.dataset.nr), t.version, grund ? grund.value : ""), "aufstellung");
    });
    // Deine Anmeldung
    if (!anmeldung) return;
    klick("charakter", (k) => charakterWaehlen(k.dataset.name, 0));
    feld("klasse", (f) => { anmeldung.klasse = f.value || null; anmeldung.spez_id = 0; anmeldung.aus_build = false; malen(); }, "change");
    feld("spez", (f) => { anmeldung.spez_id = Number(f.value); anmeldung.aus_build = false; malen(); }, "change");
    klick("rolle", (k) => {
      anmeldung.rolle = k.dataset.rolle;
      anmeldung.kann = anmeldung.kann.filter((r) => r !== anmeldung.rolle);
      malen();
    });
    klick("kann", (k) => {
      const r = k.dataset.rolle;
      if (anmeldung.kann.includes(r)) anmeldung.kann = anmeldung.kann.filter((x) => x !== r);
      else if (anmeldung.kann.length < d.liste.grenzen.kann_max) anmeldung.kann = [...anmeldung.kann, r];
      malen();
    });
    klick("senden", (k) => senden(k.dataset.art));
    klick("rueckfrage_ja", () => senden(rueckfrage.art, true));
    klick("rueckfrage_nein", () => { rueckfrage = null; malen(); });
    klick("abmelden", async () => {
      const r = await App.api("termin_abmelden", t.id);
      if (r.fehler) { melden("anmeldung", fehlerText(r), "rot"); return malen(); }
      uebernehmen(r.termin);
      anmeldung = null;
      melden("anmeldung", App.t("termine.anmeldung.abgemeldet"), "gruen");
      malen();
    });
  }

  App.seite({
    id: "termine",
    titelSchluessel: "nav.termine",
    icon: "termine",
    aktualisieren: true,
    menue: false, // coach.js schaltet den Reiter ein, sobald eine Gilde gewaehlt ist
    laden,
    zeichnen(el, seite, d) {
      // Eine Meldung gilt fuer ein Zeichnen nach der Aktion; das naechste Neuladen (Push) loescht sie.
      zeichnen(el, seite, d);
      meldung = null;
    },
  });
})();

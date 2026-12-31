/* Auswahl-Logik der Builds-Seite ohne Zeichnen: welche Builds normal sind, welcher Build einer Liste der beste ist und
   welchen Build "Hilf mir waehlen" mit welchen Gruenden vorschlaegt.
   - `BuildHilfe.normaleBuilds(d, klasse)`, `BuildHilfe.bester(liste, bevorzugt)`, `BuildHilfe.vorschlag(d, ziel, klasse)`,
     `BuildHilfe.rangLeicht(b)`. */

const BuildHilfe = (() => {
  const te = (s, w) => App.t(`builds_einstieg.${s}`, w);
  const WENIG_TASTEN = "wenig_tasten"; // Wert von `leicht` und Antwort in "Hilf mir waehlen"
  const WEISS_NICHT = "weiss_nicht";
  const LEICHT_RANG = { [WENIG_TASTEN]: 0, einfache_rotation: 1 };

  /** Rang der Einstufung: wenig Tasten zuerst, dann einfache Rotation, dann ohne Einstufung. */
  const rangLeicht = (b) => LEICHT_RANG[b.leicht] ?? 2;

  /** Alle Builds ohne Sonderrolle (die passen nur zu bestimmten Bossen und werden nie vorgeschlagen). */
  function normaleBuilds(d, klasse = null) {
    return d.klassen.filter((k) => !klasse || k.id === klasse).flatMap((k) => k.builds)
      .filter((b) => !b.nur_bosse.length && !d.sonderrollen.includes(b.rolle));
  }

  /** Bester Build einer Liste: nicht in Pruefung, leicht, normale Ausruestung, bevorzugte Rolle (Power), empfohlen. */
  function bester(liste, bevorzugt) {
    const rang = (b) => [b.wird_geprueft ? 1 : 0, rangLeicht(b), b.sonderwerte.length ? 1 : 0, b.rolle === bevorzugt ? 0 : 1,
      b.empfohlen ? 0 : 1];
    const vergleich = (a, b) => { const x = rang(a); const y = rang(b); const i = x.findIndex((w, n) => w !== y[n]); return i < 0 ? 0 : x[i] - y[i]; };
    return [...liste].sort(vergleich)[0] || null;
  }

  /**
   * Genau ein Build fuer Ziel und Klasse samt Gruenden als Saetzen. Hat die Klasse nichts fuers Ziel, erst ein
   * anderer Build der Klasse, dann einer einer anderen Klasse.
   */
  function vorschlag(d, ziel, klasse) {
    const regeln = d.hilf_mir_waehlen;
    const rollen = regeln.ziel[ziel];
    const passt = (b) => rollen.includes(b.rolle) && (ziel !== WENIG_TASTEN || b.leicht === WENIG_TASTEN);
    const eigene = klasse === WEISS_NICHT ? null : klasse;
    const name = eigene ? CharakterWahl.klasse(eigene) : "";
    const wege = [
      [normaleBuilds(d, eigene).filter(passt), null],
      [eigene ? normaleBuilds(d, eigene) : [], te("hilf.warum.andere_rolle", { klasse: name })],
      [normaleBuilds(d).filter(passt), eigene ? te("hilf.warum.andere_klasse", { klasse: name }) : null],
      [normaleBuilds(d), null],
    ];
    for (const [liste, hinweis] of wege) {
      const b = bester(liste, regeln.bevorzugt);
      if (!b) continue;
      const gruende = [hinweis || te(`hilf.warum.${ziel}`)];
      if (b.rolle === regeln.bevorzugt && (ziel === "schaden" || ziel === WEISS_NICHT)) gruende.push(te("hilf.warum.kraft"));
      else if (b.leicht) gruende.push(te("hilf.warum.leicht"));
      if (!eigene) gruende.push(te("hilf.warum.alle_klassen"));
      return { build: b, gruende };
    }
    return null;
  }

  return { normaleBuilds, bester, vorschlag, rangLeicht, WENIG_TASTEN, WEISS_NICHT };
})();

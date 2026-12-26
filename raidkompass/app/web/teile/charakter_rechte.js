/* Namen der Haken eines GW2-API-Schluessels fuer alle Teile von "Mein Charakter". Ueberall gleich: Name in der
   Sprache der Oberflaeche, dahinter der Haken, wie er auf der ArenaNet-Seite heisst ("Fortschritt (progression)"). */
const CharakterRechte = (() => {
  /**
   * "Fortschritt (progression)" fuer einen Haken; heisst er schon so ("Account" fuer account), nur einmal.
   * Unbekannte Haken nur mit ihrem Namen.
   */
  function name(recht) {
    const anzeige = App.t(`charakter.recht_name.${recht}`);
    if (anzeige.startsWith("charakter.")) return recht;
    return anzeige.toLowerCase() === recht ? anzeige : `${anzeige} (${recht})`;
  }

  /** "Vorlagen (builds), Fortschritt (progression)" fuer eine Liste von Haken. */
  const liste = (rechte) => rechte.map(name).join(", ");

  return { name, liste };
})();

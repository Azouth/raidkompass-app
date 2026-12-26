/* Geld wie im Spiel; Python liefert nur ganze Kupfer, umgerechnet wird hier.
   - `summe(kupfer)`: auf Silber gerundet, "4,88 Gold"; ab 9.950 Kupfer "1,00 Gold".
   - `genau(kupfer)`: "2 Gold 58 Silber 91 Kupfer".
   - `spanne(von, bis)`: "15 bis 30 Gold". Unbekannt ergibt null, der Aufrufer entscheidet, denn "kostenlos" waere
     falsch. */

const Geld = (() => {
  const KUPFER_JE_SILBER = 100;
  const KUPFER_JE_GOLD = 10000;
  const t = (s, w) => App.t(`geld.${s}`, w);

  /** Ganze Kupfer oder null, wenn der Betrag unbekannt ist. */
  function kupfer(wert) {
    if (wert === null || wert === undefined || wert === "" || !Number.isFinite(Number(wert))) return null;
    return Math.round(Number(wert));
  }

  /** Summe auf Silber gerundet (halbe auf, wie `qualwiderstand.silber`); 0 heisst "kostenlos". */
  function summe(wert) {
    const k = kupfer(wert);
    if (k === null) return null;
    if (k === 0) return t("kostenlos");
    const silber = Math.round(k / KUPFER_JE_SILBER);
    const jeGold = KUPFER_JE_GOLD / KUPFER_JE_SILBER;
    if (silber >= jeGold) return t("gold", { n: App.zahl(silber / jeGold, 2) });
    if (silber >= 1) return t("silber", { n: App.zahl(silber) });
    return t("kupfer", { n: App.zahl(k) });
  }

  /** Kupfergenau: "2 Gold 58 Silber 91 Kupfer", Teile mit 0 fallen weg; 0 heisst "kostenlos". */
  function genau(wert) {
    const k = kupfer(wert);
    if (k === null) return null;
    if (k === 0) return t("kostenlos");
    const teile = [
      ["gold", Math.floor(k / KUPFER_JE_GOLD)],
      ["silber", Math.floor((k % KUPFER_JE_GOLD) / KUPFER_JE_SILBER)],
      ["kupfer", k % KUPFER_JE_SILBER],
    ];
    return teile.filter(([, n]) => n).map(([art, n]) => t(art, { n: App.zahl(n) })).join(" ");
  }

  /** Spanne von/bis: "15 bis 30 Gold", wenn beide glatte Goldbetraege sind, sonst genau. */
  function spanne(von, bis) {
    const [a, b] = [kupfer(von), kupfer(bis)];
    if (a === null || b === null) return null;
    if (a === b) return genau(a);
    if (a % KUPFER_JE_GOLD === 0 && b % KUPFER_JE_GOLD === 0) {
      return t("gold", { n: t("spanne", { von: App.zahl(a / KUPFER_JE_GOLD), bis: App.zahl(b / KUPFER_JE_GOLD) }) });
    }
    return t("spanne", { von: genau(a), bis: genau(b) });
  }

  return { summe, genau, spanne };
})();

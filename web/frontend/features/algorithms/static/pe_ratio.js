// P/E's own cell in the rated results table (templates/algorithms/layouts/rated.html, columns:
// methods/pe_ratio.html): where today's P/E falls in the stock's own history, and that history's
// median (backend: algorithms/pe_ratio.py). Words come from the results (data.texts.pe_range).
(function () {
  const { el, format } = window.slaptop;
  const { cells } = window.slaptop.algos;
  const ordinal = new Intl.PluralRules("en-US", { type: "ordinal" });

  // "18th percentile" over "median 24.1"; a young company: "new listing".
  cells.pe_range = (r, data) => {
    const words = data.texts.pe_range;
    if (r.young) return el("td", "muted", words.young);
    const pct = Math.round(r.pe_pct);
    const td = el("td", "", `${pct}${words.ordinals[ordinal.select(pct)]} ${words.percentile}`);
    td.appendChild(el("div", "algo-sub muted", `${words.median} ${format.num(r.pe_median)}`));
    return td;
  };
})();

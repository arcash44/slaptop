// Trend Template's own cells in the results table (columns: methods/trend_template.html):
// the base (tight and quiet, or not) and the eight rules (backend: algorithms/trend_template.py).
// Words come from the results (data.texts).
(function () {
  const { el, format } = window.slaptop;
  const { cells } = window.slaptop.algos;

  // "tight · volume drying" (decided by the server: tight, quiet_volume); the two ratios on hover.
  cells.base = (r, data) => {
    const words = data.texts.base;
    const volume = r.quiet_volume == null ? words.unknown : r.quiet_volume ? words.dry : words.busy;
    const td = el("td", "", `${r.tight ? words.tight : words.loose} · ${volume}`);
    td.title = `${words.atr_ratio}: ${format.num(r.atr_ratio, 2)}\n${words.volume_ratio}: ${format.num(r.volume_ratio, 2)}`;
    return td;
  };

  // "7/8"; the failing rules on hover.
  cells.rules = (r, data) => {
    const td = el("td", "", `${r.passed.length}/${Object.keys(data.texts.rules).length}`);
    td.title = r.failed.map((k) => data.texts.reasons[k]).join("\n") || data.texts.ratings[r.rating].text;
    return td;
  };
})();

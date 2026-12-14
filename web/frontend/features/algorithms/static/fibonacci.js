// Fibonacci's own cells in the results table (templates/algorithms/page.html,
// columns: methods/fibonacci.html). Each row: where the price is against the level's zone (its
// stage), the rally it's measured on, and the other support lined up with the level
// (confluence) (backend: algorithms/fibonacci.py). Words come from the results (data.texts).
(function () {
  const { el, format } = window.slaptop;
  const { cells, summaries } = window.slaptop.algos;

  // ---------------------------------------------------------------- Distance, Price → Level
  // The distance in percent, and in average daily ranges (signed: + above the level).
  cells.distance = (r, data) => {
    const td = el("td", "algo-distance", format.pct(r.distance_pct, 2));
    td.appendChild(el("div", "algo-sub muted", format.fill(data.texts.cells.distance_atr, { n: format.signed(r.distance_atr) })));
    return td;
  };

  // Today's price → the level, and the zone around it.
  cells.level = (r, data) => {
    const td = el("td");
    td.append(el("span", "", format.money(r.price)), el("span", "muted", " → "),
              el("span", "", format.money(r.level)));
    td.appendChild(el("div", "algo-sub muted", format.fill(data.texts.cells.zone,
                                                           { low: format.money(r.zone_low), high: format.money(r.zone_high) })));
    return td;
  };

  // ---------------------------------------------------------------- the Rally column
  // Whole calendar months from one ISO date ("2025-04-07") to a later one.
  function monthsBetween(fromIso, toIso) {
    const [y1, m1, d1] = fromIso.split("-").map(Number);
    const [y2, m2, d2] = toIso.split("-").map(Number);
    return (y2 - y1) * 12 + (m2 - m1) - (d2 < d1 ? 1 : 0);
  }

  // How long a rally took, from its low to its peak: months under a year, then years to one
  // decimal ("over 7 months", "over 1.5 years"). Rounded down, so "over" is always true.
  function rallyLength(fromIso, toIso, words) {
    const months = monthsBetween(fromIso, toIso);
    if (months < 1) return words.under_month;
    if (months < 12) return format.plural(months, words.months);
    return format.fill(words.years, { n: (Math.floor(months / 12 * 10) / 10).toFixed(1) });
  }

  // The rally the level is measured on. Line 1: its size, and how much of it today's price has
  // retraced (a share of the rally, on the run's scale, not the % drop). Line 2: its low and
  // peak, and how long it took. The exact dates on hover.
  cells.rally = (r, data) => {
    const words = data.texts.cells;
    const td = el("td");
    td.append(el("span", "algo-swing", format.fill(words.rally.gain, { n: format.num(r.gain_pct, 0) })),
              el("span", "muted", ` · ${format.fill(words.rally.retracement, { pct: format.pct(r.retrace * 100, 0) })}`));
    const length = rallyLength(r.swing_low_date, r.swing_high_date, words.rally_length);
    td.appendChild(el("div", "algo-sub muted", `${format.money(r.swing_low)} → ${format.money(r.swing_high)} · ${length}`));
    td.title = format.fill(words.rally.dates, { low: r.swing_low_date, high: r.swing_high_date });
    return td;
  };

  // ---------------------------------------------------------------- Stage, Support
  // The stage, and under it what confirms the setup: the price a bounce closed above (the touch
  // day's high), and a quiet pullback.
  cells.stage = (r, data) => {
    const td = el("td", `algo-stage algo-stage--${r.stage}`, data.texts.stage_labels[r.stage]);
    const words = data.texts.confirmations;
    const notes = [];
    if (r.stage === "bouncing") notes.push(`${words.closed_above} ${format.money(r.touch_high)}`);
    if (r.quiet_pullback) notes.push(words.quiet_pullback);
    if (notes.length) td.appendChild(el("div", "algo-sub muted", notes.join(" · ")));
    return td;
  };

  // Short labels for each kind of support at the level; the full sentences on hover.
  cells.support = (r, data) => {
    const td = el("td", "", format.text(r.confluence.map((k) => data.texts.confluence_labels[k]).join(" · ")));
    td.title = r.confluence.map((k) => data.texts.confluence[k]).join("\n");
    return td;
  };

  // ---------------------------------------------------------------- the summary line
  summaries.fibonacci = (data) => [
    format.fill(data.texts.cells.summary.bouncing, { n: data.stages.bouncing }),
    format.fill(data.texts.cells.summary.level, { ratio: format.pct(data.settings.ratio * 100) }),
  ];
})();

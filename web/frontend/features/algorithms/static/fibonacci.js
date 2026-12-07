// Fibonacci result layout (templates/algorithms/layouts/fibonacci.html): two tables.
//   near     companies within near_pct of their level (closest first)
//   closest  the rest within closest_pct, or the next closest_count closest
(function () {
  const { el, pct, money, companyCell, signalCell, fill, companies, leftOut, start } = window.SlaptopAlgos;

  function row(r) {
    const tr = el("tr");
    const dist = el("td", "algo-distance", pct(r.distance_pct));

    const levels = el("td", "algos__col-wide");
    levels.append(el("span", "", money(r.price)), el("span", "muted", " → "), el("span", "", money(r.level)));
    levels.appendChild(el("div", "algo-sub muted", r.breached ? "fell through the level" : `${r.side} the level`));

    const swing = el("td", "algos__col-wide");
    swing.append(el("span", "algo-swing", `▲ +${r.gain_pct.toFixed(0)}%`),
                 el("span", "muted", ` · gave back ${pct(r.retrace * 100, 0)}`));   // of the whole rally
    swing.appendChild(el("div", "algo-sub muted", `${money(r.swing_low)} → ${money(r.swing_high)}`));

    const trend = el("td", `algo-trend algo-trend--${r.trend}`,
      r.trend === "toward" ? "→ toward" : r.trend === "away" ? "← away" : "flat");

    tr.append(companyCell(r), dist, levels, swing, trend, signalCell(r));
    return tr;
  }

  function render(data, summary) {
    const s = data.settings, c = data.counts;
    summary.textContent =
      `${companies(c.checked)} checked · ${c.measured} fit the pattern ` +
      `(a clean ${s.min_gain_pct}%+ rally` +
      (s.min_retrace != null ? `, ${pct(s.min_retrace * 100, 1)}+ given back` : "") +
      `, intact; ${c.left_out} left out) · ${c.yes} YES · ${c.near} within ` +
      `${s.near_pct}% of the ${pct(s.ratio * 100, 1)} level`;
    // Why the rest were left out, one count per reason (hover the summary to see them).
    const why = Object.keys(data.reasons).filter((key) => c[key]);
    summary.title = why.map((key) => `${c[key]} left out: ${data.reasons[key]}`).join("\n");
    if (leftOut(data, ["near", "closest"], why.map((key) => data.reasons[key]))) return;

    const near = fill("near", data.near, row);
    near.hidden = data.near.length === 0;   // nothing within range: the closest list becomes the main one
    const closest = fill("closest", data.closest, row);
    closest.querySelector("[data-group-title]").textContent = s.closest_pct != null
      ? `Within ${s.closest_pct}%` + (data.near.length ? "" : ` (none within ${s.near_pct}%)`)
      : (data.near.length ? `The next ${s.closest_count} closest` : `The ${s.closest_count} closest (none within ${s.near_pct}%)`);
  }

  start("fibonacci", render);
})();

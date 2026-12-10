// Fibonacci result layout (templates/algorithms/layouts/fibonacci.html): one table, "top",
// best rating first. The server picks the stocks and their order (fibonacci.report: every
// stock rated always_show_rating or more, then the next best up to max_shown); only stocks
// that fit the pattern are listed, so every cell has a value.
// Each row: where the price is against the level's zone (its stage), the rally it's measured
// on, the other support lined up with the level (confluence), and its 1-5 rating
// (backend: algorithms/fibonacci.py, step 10). Labels come from the results (data.texts).
(function () {
  const { el, format } = window.slaptop;
  const { companyCell, signalCell, companies, start } = window.slaptop.algos;

  // ★★★★☆ and the rating's name, linked to its card in the Rating column guide
  // (templates/algorithms/guides/fibonacci/rating.html); what it means on hover.
  function ratingCell(r, section, data) {
    const td = el("td", `algo-rating algo-rating--${r.rating}`);
    const stars = el("span", "algo-rating__stars", "★".repeat(r.rating) + "☆".repeat(5 - r.rating));
    stars.setAttribute("aria-label", `Rated ${r.rating} of 5`);
    const name = el("a", "algo-rating__name", r.rating_label);
    name.href = `${section.dataset.ratingsUrl}#rating-${r.rating}`;
    const line = el("div", "algo-sub");
    line.appendChild(name);
    td.append(stars, line);
    td.title = data.texts.ratings[r.rating].text;
    return td;
  }

  // ---------------------------------------------------------------- Distance, Price → Level
  // The distance in percent, and in average daily ranges (signed: + above the level).
  function distanceCell(r) {
    const td = el("td", "algo-distance", format.pct(r.distance_pct, 2));
    td.appendChild(el("div", "algo-sub muted", `${format.signed(r.distance_atr)} ATR`));
    return td;
  }

  // Today's price → the level, and the zone around it.
  function levelCell(r) {
    const td = el("td", "algos__col-wide");
    td.append(el("span", "", format.money(r.price)), el("span", "muted", " → "),
              el("span", "", format.money(r.level)));
    td.appendChild(el("div", "algo-sub muted", `zone ${format.money(r.zone_low)}–${format.money(r.zone_high)}`));
    return td;
  }

  // ---------------------------------------------------------------- the Rally column
  // Whole calendar months from one ISO date ("2025-04-07") to a later one.
  function monthsBetween(fromIso, toIso) {
    const [y1, m1, d1] = fromIso.split("-").map(Number);
    const [y2, m2, d2] = toIso.split("-").map(Number);
    return (y2 - y1) * 12 + (m2 - m1) - (d2 < d1 ? 1 : 0);
  }

  // How long a rally took, from its low to its peak: months under a year, then years to one
  // decimal ("over 7 months", "over 1.5 years"). Rounded down, so "over" is always true.
  function rallyLength(fromIso, toIso) {
    const months = monthsBetween(fromIso, toIso);
    if (months < 1) return "under a month";
    if (months < 12) return `over ${months} month${months === 1 ? "" : "s"}`;
    return `over ${(Math.floor(months / 12 * 10) / 10).toFixed(1)} years`;
  }

  // The rally the level is measured on. Line 1: its size, and how much of it today's price has
  // retraced (a share of the rally, on the run's scale, not the % drop). Line 2: its low and
  // peak, and how long it took. The exact dates on hover.
  function rallyCell(r) {
    const td = el("td", "algos__col-wide");
    td.append(el("span", "algo-swing", `▲ +${format.num(r.gain_pct, 0)}%`),
              el("span", "muted", ` · retracement ${format.pct(r.retrace * 100, 0)}`));
    td.appendChild(el("div", "algo-sub muted",
      `${format.money(r.swing_low)} → ${format.money(r.swing_high)} · ${rallyLength(r.swing_low_date, r.swing_high_date)}`));
    td.title = `Rally from ${r.swing_low_date} to ${r.swing_high_date}`;
    return td;
  }

  // ---------------------------------------------------------------- Stage, Support
  function stageCell(r, data) {
    return el("td", `algo-stage algo-stage--${r.stage}`, data.texts.stage_labels[r.stage]);
  }

  // Short labels for each kind of support at the level; the full sentences on hover.
  function supportCell(r, data) {
    const labels = r.confluence.map((k) => data.texts.confluence_labels[k]);
    const td = el("td", "algos__col-wide", format.text(labels.join(" · ")));
    td.title = r.confluence.map((k) => data.texts.confluence[k]).join("\n");
    return td;
  }

  // ---------------------------------------------------------------- one row
  // One cell per column, in the table's order (templates/algorithms/layouts/fibonacci.html).
  function row(r, section, data) {
    const tr = el("tr");
    tr.append(companyCell(r), ratingCell(r, section, data), distanceCell(r), levelCell(r), rallyCell(r),
              stageCell(r, data), supportCell(r, data), signalCell(r));
    return tr;
  }

  start("fibonacci", {
    groups: { top: row },
    summary: (data) => [
      `${companies(data.counts.checked)} checked`,
      `${data.counts.measured} fit the pattern`,
      `${data.stages.bouncing} bouncing, ${data.counts.yes} YES`,
      `showing ${data.counts.shown} at the ${format.pct(data.settings.ratio * 100)} level`,
    ],
  });
})();

// Ranking result layout (templates/algorithms/layouts/ranking.html): two tables.
//   ranked     every company with a value, in order (#1 first)
//   unranked   the companies that couldn't be ranked, with the reason
// The number columns come from the table headers: <th data-metric="pe" data-format="num">,
// set per ranking in templates/algorithms/methods/<key>.html.
(function () {
  const { el, FORMATS, companyCell, fill, companies, start } = window.SlaptopAlgos;

  function rankedRow(r, section) {
    const tr = el("tr");
    tr.append(el("td", "algo-rank", String(r.rank)), companyCell(r));
    section.querySelectorAll("th[data-metric]").forEach((th) => {
      const format = FORMATS[th.dataset.format] || FORMATS.num;
      tr.appendChild(el("td", th.className, format(r.metrics[th.dataset.metric])));
    });
    return tr;
  }

  function unrankedRow(r) {
    const tr = el("tr");
    tr.append(companyCell(r), el("td", "muted", r.reason_text[0] || ""));
    return tr;
  }

  function render(data, summary) {
    const c = data.counts;
    summary.textContent =
      `${companies(c.checked)} checked · ${c.ranked} ranked` +
      (c.median != null ? ` · median ${c.median.toFixed(1)}` : "") +
      (c.unranked ? ` · ${c.unranked} not ranked` : "");
    // Why the rest weren't ranked, one count per reason (hover the summary to see them).
    summary.title = Object.keys(data.reasons)
      .filter((key) => c[key])
      .map((key) => `${c[key]}: ${data.reasons[key]}`)
      .join("\n");
    fill("ranked", data.ranked, rankedRow);
    const unranked = fill("unranked", data.unranked, unrankedRow);
    unranked.hidden = data.unranked.length === 0;
  }

  start("ranking", render);
})();

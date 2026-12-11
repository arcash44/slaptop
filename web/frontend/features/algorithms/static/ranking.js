// Ranking result layout (templates/algorithms/layouts/ranking.html): two tables.
//   ranked     every company with a value, in order (#1 first)
//   unranked   the companies that couldn't be ranked, with the reason (hidden when none)
// The number columns come from the table headers (methods/<key>.html columns()).
(function () {
  const { el, format } = window.slaptop;
  const { companyCell, columnCells, companies, start } = window.slaptop.algos;

  function rankedRow(r, section, data) {
    const tr = el("tr");
    tr.append(el("td", "algo-rank", String(r.rank)), companyCell(r), ...columnCells(r, section, data));
    return tr;
  }

  function unrankedRow(r) {
    const tr = el("tr");
    tr.append(companyCell(r), el("td", "muted", r.reason_text[0]));
    return tr;
  }

  start("ranking", {
    groups: { ranked: rankedRow, unranked: unrankedRow },
    summary: (data) => [
      `${companies(data.counts.checked)} checked`,
      `${data.counts.ranked} ranked`,
      data.counts.median != null && `median ${format.num(data.counts.median)}`,
      data.counts.unranked && `${data.counts.unranked} not ranked`,
    ],
  });
})();

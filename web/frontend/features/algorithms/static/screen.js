// Rule-based screen result layout (templates/algorithms/layouts/screen.html): two tables.
//   passed   companies that pass every rule, strongest first
//   closest  the next ones, by fewest rules failed
// The number columns come from the table headers (methods/<key>.html columns()).
(function () {
  const { el } = window.slaptop;
  const { companyCell, signalCell, columnCells, companies, start } = window.slaptop.algos;

  function row(r, section, data) {
    const tr = el("tr");
    const rules = el("td", "algo-rules", `${r.rules_passed}/${r.rules_total}`);
    rules.title = r.failed.length ? r.reason_text.join("\n") : "Passes every rule";
    tr.append(companyCell(r), ...columnCells(r, section, data), rules, signalCell(r));
    return tr;
  }

  start("screen", {
    groups: { passed: row, closest: row },
    summary: (data) => [
      `${companies(data.counts.checked)} checked`,
      `${data.counts.passed} pass all ${Object.keys(data.texts.rules).length} rules`,
    ],
  });
})();

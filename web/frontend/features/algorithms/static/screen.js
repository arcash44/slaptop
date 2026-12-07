// Rule-based screen result layout (templates/algorithms/layouts/screen.html): two tables.
//   passed   companies that pass every rule, strongest first
//   closest  the next ones, by fewest rules failed
// The number columns come from the table headers: <th data-metric="rsi" data-format="num">,
// set per screen in templates/algorithms/methods/<key>.html.
(function () {
  const { el, FORMATS, companyCell, signalCell, fill, companies, leftOut, start } = window.SlaptopAlgos;

  function row(r, section) {
    const tr = el("tr");
    tr.appendChild(companyCell(r));
    section.querySelectorAll("th[data-metric]").forEach((th) => {
      const format = FORMATS[th.dataset.format] || FORMATS.num;
      tr.appendChild(el("td", th.className, format(r.metrics[th.dataset.metric])));
    });
    const rules = el("td", "algo-rules", `${r.rules_passed}/${r.rules_total}`);
    rules.title = r.failed.length ? r.reason_text.join("\n") : "Passes every rule";
    tr.append(rules, signalCell(r));
    return tr;
  }

  function render(data, summary) {
    const c = data.counts;
    summary.textContent =
      `${companies(c.checked)} checked · ${c.passed} pass all ${Object.keys(data.rules).length} rules` +
      (c.not_enough_data ? ` · ${c.not_enough_data} without enough history` : "");
    if (leftOut(data, ["passed", "closest"], c.not_enough_data ? ["not enough price history"] : [])) return;
    fill("passed", data.passed, row);
    fill("closest", data.closest, row);
  }

  start("screen", render);
})();

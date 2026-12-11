// A rated algorithm's result layout (templates/algorithms/layouts/rated.html; backend
// algorithms/rated.py): one table, "top", best rating first. The server picks the stocks and
// their order (every stock rated always_show_rating or more, then the next best up to
// max_shown); only stocks that fit the algorithm's pattern are listed.
// Each row: the company, its 1-5 rating, the algorithm's own columns (columnCells: numbers, or
// cells its script registers in slaptop.algos.cells), then the signal. An algorithm may add parts
// to the summary line: slaptop.algos.summaries[<key>] = (data) => ["...", ...]. It starts once
// every script has loaded (they're deferred), so each algorithm's cells are registered first.
(function () {
  const { el } = window.slaptop;
  const algos = window.slaptop.algos;
  algos.summaries = {};

  // ★★★★☆ and the rating's name, linked to its card in the Rating column guide
  // (templates/algorithms/guides/<key>/rating.html); what it means on hover.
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

  function row(r, section, data) {
    const tr = el("tr");
    tr.append(algos.companyCell(r), ratingCell(r, section, data), ...algos.columnCells(r, section, data),
              algos.signalCell(r));
    return tr;
  }

  // "15 companies checked · 9 fit · 2 YES · showing 9", then the algorithm's own parts.
  function summary(data) {
    const extra = algos.summaries[data.algorithm];
    return [`${algos.companies(data.counts.checked)} checked`, `${data.counts.measured} fit`,
            `${data.counts.yes} YES`, `showing ${data.counts.shown}`, ...(extra ? extra(data) : [])];
  }

  document.addEventListener("DOMContentLoaded", () => algos.start("rated", { groups: { top: row }, summary }));
})();

// RSI(2)'s own cell in the rated results table (templates/algorithms/layouts/rated.html,
// columns: methods/rsi2_pullback.html): the price it was rated on, marked "intraday" while the
// market is open, since the rating can change by the close (backend: algorithms/rsi2_pullback.py).
(function () {
  const { el, format } = window.slaptop;
  const { cells } = window.slaptop.algos;

  cells.price = (r, data) => {
    const td = el("td", "", format.money(r.price));
    if (r.intraday) td.appendChild(el("div", "algo-sub muted", data.texts.intraday));
    return td;
  };
})();

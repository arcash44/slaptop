// Number formats for every page's tables and summaries: slaptop.format.money(12.5) -> "$12.50".
// Each gives "—" for a missing value. (The server formats its own numbers: templating.py.)
//   money(x)              $1,234.56
//   pct(x, digits = 1)    12.3%        (x is already a percentage)
//   num(x, digits = 1)    12.3
//   rank(x)               87
//   text(x)               as is ("" is missing too)
//   compact(x)            1.23M
//   signed(x, digits = 1) +1.2 / -1.2
(function () {
  const NONE = "—";
  const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
  const short = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 2 });
  const known = (f) => (x, ...more) => (x == null ? NONE : f(x, ...more));

  const format = {
    money: known((x) => usd.format(x)),
    pct: known((x, digits = 1) => `${x.toFixed(digits)}%`),
    num: known((x, digits = 1) => x.toFixed(digits)),
    rank: known((x) => String(Math.round(x))),
    text: (x) => (x == null || x === "" ? NONE : String(x)),
    compact: known((x) => short.format(x)),
    signed: known((x, digits = 1) => `${x >= 0 ? "+" : ""}${x.toFixed(digits)}`),
  };

  window.slaptop = Object.assign(window.slaptop || {}, { format });
})();

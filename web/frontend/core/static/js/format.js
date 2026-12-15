// Number formats for every page's tables and summaries: slaptop.format.money(12.5) -> "$12.50".
// Each gives "—" for a missing value. (The server formats its own numbers: templating.py.)
//   money(x)              $1,234.56
//   pct(x, digits = 1)    12.3%        (x is already a percentage)
//   num(x, digits = 1)    12.3
//   rank(x)               87
//   text(x)               as is ("" is missing too)
//   compact(x)            1.23M
//   signed(x, digits = 1) +1.2 / -1.2
//   signedPct(x, digits = 1)  +1.2% / -1.2%
//   ordinal(x)            18th
// And for the words the server sends (a page's data-texts, an API's texts; scripts never write
// their own): fill("{n} fit", {n: 9}) -> "9 fit"; plural(2, {one: "{n} company",
// other: "{n} companies"}) -> "2 companies" (n with thousands separators).
(function () {
  const NONE = "—";
  const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
  const short = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 2 });
  const known = (f) => (x, ...more) => (x == null ? NONE : f(x, ...more));
  const plurals = new Intl.PluralRules("en-US");
  const ordinals = new Intl.PluralRules("en-US", { type: "ordinal" });
  const SUFFIXES = { one: "st", two: "nd", few: "rd", other: "th" };
  const fill = (text, values) => text.replace(/\{(\w+)\}/g, (_, key) => values[key]);

  const format = {
    money: known((x) => usd.format(x)),
    pct: known((x, digits = 1) => `${x.toFixed(digits)}%`),
    num: known((x, digits = 1) => x.toFixed(digits)),
    rank: known((x) => String(Math.round(x))),
    text: (x) => (x == null || x === "" ? NONE : String(x)),
    compact: known((x) => short.format(x)),
    signed: known((x, digits = 1) => `${x >= 0 ? "+" : ""}${x.toFixed(digits)}`),
    signedPct: known((x, digits = 1) => `${x >= 0 ? "+" : ""}${x.toFixed(digits)}%`),
    ordinal: known((x) => `${Math.round(x)}${SUFFIXES[ordinals.select(Math.round(x))]}`),
    fill,
    plural: (n, forms) => fill(forms[plurals.select(n)], { n: n.toLocaleString() }),
  };

  window.slaptop = Object.assign(window.slaptop || {}, { format });
})();

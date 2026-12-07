// Shared by every algorithm page: fetch the results, and the pieces every table uses
// (company cell with logo, signal badge, number formats). Each result layout has its own
// renderer, <layout>.js (fibonacci.js, screen.js, ranking.js), which calls
// SlaptopAlgos.start(layout, render); only the one matching the page's data-algo-layout runs.
// The results are for a fund (data.kind "fund") or for a single stock ("stock").
window.SlaptopAlgos = (function () {
  const root = document.querySelector("[data-algo-results]");
  const LOGO_URL = root ? root.dataset.logoUrl || "" : "";
  const CHART_RANGE = root ? root.dataset.chartRange || "" : "";   // company links open this range
  const STOCK_BASE = root ? root.dataset.stockBase || "" : "";     // stock page path, + SYMBOL
  const POLL_MS = 2000;               // a long run answers 202 "still running": ask again this often
  const GIVE_UP_MS = 6 * 60 * 1000;   // ... until this long has passed

  const pct = (x, d = 2) => `${x.toFixed(d)}%`;
  const money = (x) => (x == null ? "—" : `$${x.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`);
  const FORMATS = {                                   // data-format on a column header
    money,
    pct: (x) => (x == null ? "—" : pct(x, 1)),
    num: (x) => (x == null ? "—" : x.toFixed(1)),
    rank: (x) => (x == null ? "—" : String(Math.round(x))),
    text: (x) => (x == null || x === "" ? "—" : String(x)),
  };

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null) node.textContent = text;   // textContent only: data comes from outside APIs
    return node;
  }

  // Logo with an initials fallback (no logo URL configured, or the image is missing).
  function logo(symbol) {
    const initials = el("span", "algo-logo algo-logo--initials", symbol.replace(/[^A-Z]/g, "").slice(0, 2));
    initials.setAttribute("aria-hidden", "true");
    if (!LOGO_URL) return initials;
    const img = el("img", "algo-logo");
    img.alt = "";
    img.loading = "lazy";
    img.src = LOGO_URL.replace("{symbol}", encodeURIComponent(symbol));
    img.addEventListener("error", () => img.replaceWith(initials), { once: true });
    return img;
  }

  function companyCell(r) {
    const td = el("td", "algo-company");
    const link = el("a", "algo-company__link");
    link.href = STOCK_BASE + encodeURIComponent(r.symbol) +
      (CHART_RANGE ? `?range=${encodeURIComponent(CHART_RANGE)}` : "");
    const text = el("span", "algo-company__text");
    text.append(el("span", "algo-company__symbol", r.symbol), el("span", "algo-company__name", r.name));
    link.append(logo(r.symbol), text);
    td.appendChild(link);
    return td;
  }

  // YES/NO badge; for NO, the first reason underneath and all of them on hover.
  function signalCell(r) {
    const td = el("td");
    const badge = el("span", `algo-badge algo-badge--${r.signal.toLowerCase()}`, r.signal);
    if (r.reason_text && r.reason_text.length) badge.title = r.reason_text.join("\n");
    td.appendChild(badge);
    if (r.signal === "NO" && r.reason_text.length) td.appendChild(el("div", "algo-sub muted", r.reason_text[0]));
    return td;
  }

  // Fill one results section's table (or show its "empty" message).
  function fill(group, rows, makeRow) {
    const section = root.querySelector(`[data-group="${group}"]`);
    const table = section.querySelector("[data-table]");
    const empty = section.querySelector("[data-empty]");
    section.querySelector("[data-rows]").replaceChildren(...rows.map((r) => makeRow(r, section)));
    table.hidden = rows.length === 0;
    if (empty) empty.hidden = rows.length > 0;
    return section;
  }

  // "1 company", "500 companies"
  const companies = (n) => `${n} ${n === 1 ? "company" : "companies"}`;

  // A run on one stock (?stock=) that the algorithm left out of every list: hide the empty
  // tables and say why (reasons: the texts for why it was left out). True if so.
  function leftOut(data, groups, reasons) {
    if (data.kind !== "stock" || groups.some((g) => data[g].length)) return false;
    root.querySelectorAll("[data-group]").forEach((section) => { section.hidden = true; });
    const note = root.querySelector("[data-algo-left-out]");
    note.textContent = `${data.stock.symbol} doesn't fit this algorithm` +
      (reasons.length ? `: ${reasons.join("; ")}.` : ".");
    note.hidden = false;
    return true;
  }

  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  // The results. A big scan runs in the background on the server: it answers 202 with how long
  // it has been running, and this asks again (showing the time on the spinner) until it's done.
  async function results() {
    const elapsedEl = root.querySelector("[data-algo-elapsed]");
    const started = Date.now();
    for (;;) {
      const { status, data } = await window.slaptop.fetchJSON(root.dataset.api);
      if (status !== 202) return data;
      if (Date.now() - started > GIVE_UP_MS) {
        throw new Error("This is taking much longer than usual. Try again in a few minutes.");
      }
      elapsedEl.textContent = `${Math.round(data.elapsed || (Date.now() - started) / 1000)}s so far, ` +
        "first runs on big funds can take a minute";
      elapsedEl.hidden = false;
      await sleep(POLL_MS);
    }
  }

  async function start(layout, render) {
    if (!root || root.dataset.algoLayout !== layout) return;
    const loading = root.querySelector("[data-algo-loading]");
    const errorEl = root.querySelector("[data-algo-error]");
    try {
      const data = await results();
      render(data, root.querySelector("[data-algo-summary]"));
      root.querySelector("[data-algo-stale]").hidden = !data.stale;
      root.querySelector("[data-algo-output]").hidden = false;
    } catch (e) {
      errorEl.textContent = e.message || "Couldn't run the algorithm.";
      errorEl.hidden = false;
    } finally {
      loading.hidden = true;
    }
  }

  return { root, el, pct, money, FORMATS, logo, companyCell, signalCell, fill, companies, leftOut, start };
})();

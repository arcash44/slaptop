// Shared by every algorithm page. Each result layout has its own script, <layout>.js
// (rated.js, screen.js, ranking.js), which gives start() what only it knows:
//   slaptop.algos.start(layout, {
//     groups: { top: row },                  // each result list and its row builder, row(r, section, data)
//     summary: (data) => ["...", "..."],     // the summary line's parts, joined with " · "
//   });
// Only the one matching the page's data-algo-layout runs. start() does the rest, the same way
// for every layout: asks the API again while a big scan runs, writes the summary (hover: why
// companies were left out, from data.texts.reasons), fills each list's table, hides an empty
// list marked data-hide-empty, says why when every list is empty, and shows the stale notice
// or the error. The results are for a fund (data.kind "fund") or for one stock ("stock").
window.slaptop.algos = (function () {
  const { el, format } = window.slaptop;
  const root = document.querySelector("[data-algo-results]");
  const LOGO_URL = root ? root.dataset.logoUrl || "" : "";
  const CHART_RANGE = root ? root.dataset.chartRange || "" : "";   // company links open this range
  const STOCK_BASE = root ? root.dataset.stockBase || "" : "";     // stock page path, + SYMBOL
  const POLL_MS = 2000;               // a long run answers 202 "still running": ask again this often
  const GIVE_UP_MS = 6 * 60 * 1000;   // ... until this long has passed

  // ---------------------------------------------------------------- cells every layout uses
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
    if (r.reason_text.length) badge.title = r.reason_text.join("\n");
    td.appendChild(badge);
    if (r.signal === "NO" && r.reason_text.length) td.appendChild(el("div", "algo-sub muted", r.reason_text[0]));
    return td;
  }

  // Renderers for cells with more than one value, registered by each algorithm's own script
  // (fibonacci.js, ...): cells.rally = (r, data) => td, for <th data-cell="rally">.
  const cells = {};

  // One cell per column header of the algorithm's own (templates/algorithms/_column.html), in
  // order: <th data-metric="pe" data-format="num"> is the number r.pe; <th data-cell="rally">
  // is drawn by cells.rally. A header's classes (a wide column's) go on its cells too.
  function columnCells(r, section, data) {
    return [...section.querySelectorAll("th[data-metric], th[data-cell]")].map((th) => {
      const td = th.dataset.cell ? cells[th.dataset.cell](r, data)
        : el("td", "", (format[th.dataset.format] || format.num)(r[th.dataset.metric]));
      td.classList.add(...th.classList);
      return td;
    });
  }

  // "1 company", "500 companies"
  const companies = (n) => `${n.toLocaleString()} ${n === 1 ? "company" : "companies"}`;

  // ---------------------------------------------------------------- the results
  // Why companies were left out or not ranked, with how many: [{text, count}], in the
  // algorithm's own order (TEXTS.reasons).
  function reasonCounts(data) {
    return Object.entries(data.texts.reasons)
      .filter(([key]) => data.counts[key])
      .map(([key, text]) => ({ text, count: data.counts[key] }));
  }

  // Fill one list's table (or show its "empty" message).
  function fill(group, rows, makeRow, data) {
    const section = root.querySelector(`[data-group="${group}"]`);
    section.querySelector("[data-rows]").replaceChildren(...rows.map((r) => makeRow(r, section, data)));
    section.querySelector("[data-table]").hidden = !rows.length;
    section.querySelector("[data-empty]").hidden = rows.length > 0;
    if ("hideEmpty" in section.dataset) section.hidden = !rows.length;
  }

  // Every list is empty (one stock, or a whole fund, that the algorithm left out): hide the
  // lists and say why, so the page reads as an answer, not as broken.
  function leftOut(data, reasons) {
    root.querySelectorAll("[data-group]").forEach((section) => { section.hidden = true; });
    const note = root.querySelector("[data-algo-left-out]");
    const who = data.kind === "stock"
      ? `${data.stock.symbol} doesn't fit this algorithm`
      : `None of the ${companies(data.counts.checked)} in ${data.fund.symbol} fit this algorithm right now`;
    const why = reasons.map(({ text, count }) => (data.kind === "stock" ? text : `${text} (${count})`));
    note.textContent = who + (why.length ? `: ${why.join("; ")}.` : ".");
    note.hidden = false;
  }

  function show(data, { groups, summary }) {
    const reasons = reasonCounts(data);
    const line = root.querySelector("[data-algo-summary]");
    line.textContent = summary(data).filter(Boolean).join(" · ");
    line.title = reasons.map(({ text, count }) => `${text}: ${count}`).join("\n");
    if (Object.keys(groups).every((group) => !data[group].length)) leftOut(data, reasons);
    else Object.entries(groups).forEach(([group, makeRow]) => fill(group, data[group], makeRow, data));
    root.querySelector("[data-algo-stale]").hidden = !data.stale;
    root.querySelector("[data-algo-output]").hidden = false;
  }

  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  // A big scan runs in the background on the server: it answers 202 with how long it has been
  // running, and this asks again (showing the time on the spinner) until it's done.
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

  async function start(layout, parts) {
    if (!root || root.dataset.algoLayout !== layout) return;
    const errorEl = root.querySelector("[data-algo-error]");
    try {
      show(await results(), parts);
    } catch (e) {
      errorEl.textContent = e.message || "Couldn't run the algorithm.";
      errorEl.hidden = false;
    } finally {
      root.querySelector("[data-algo-loading]").hidden = true;
    }
  }

  return { companyCell, signalCell, cells, columnCells, companies, start };
})();

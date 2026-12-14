// Every algorithm page's results (templates/algorithms/page.html; backend algorithms/rated.py):
// one table, best rating first. The server picks the stocks and their order (every stock rated
// always_show_rating or more, then the next best up to max_shown); only stocks that fit the
// algorithm's pattern are listed. Each row: the company, its 1-5 rating, the algorithm's own
// columns (methods/<key>.html: numbers, or cells its script registers in slaptop.algos.cells),
// then the signal. An algorithm may add parts to the summary line:
// slaptop.algos.summaries[<key>] = (data) => ["...", ...].
// This asks the API again while a big scan runs, writes the summary (hover: why companies were
// left out, from data.texts.reasons), fills the table, says why when no company fits, and shows
// the stale notice or the error. The results are for a fund (data.kind "fund") or for one stock
// ("stock"). It starts once every script has loaded (they're deferred), so each algorithm's
// cells are registered first. Its own words: data-texts (config.py RESULTS_TEXTS).
window.slaptop.algos = (function () {
  const { el, format } = window.slaptop;
  const root = document.querySelector("[data-algo-results]");
  const LOGO_URL = root ? root.dataset.logoUrl || "" : "";
  const CHART_RANGE = root ? root.dataset.chartRange || "" : "";   // company links open this range
  const STOCK_BASE = root ? root.dataset.stockBase || "" : "";     // stock page path, + SYMBOL
  const TEXTS = root ? JSON.parse(root.dataset.texts) : {};
  const POLL_MS = 2000;               // a long run answers 202 "still running": ask again this often
  const GIVE_UP_MS = 6 * 60 * 1000;   // ... until this long has passed

  // ---------------------------------------------------------------- cells every algorithm uses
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

  // Summary-line parts each algorithm adds (fibonacci.js, ...): summaries[<key>] = (data) => [...].
  const summaries = {};

  // ---------------------------------------------------------------- the results
  // Why companies were left out or didn't pass, with how many: [{text, count}], in the
  // algorithm's own order (TEXTS.reasons).
  function reasonCounts(data) {
    return Object.entries(data.texts.reasons)
      .filter(([key]) => data.counts[key])
      .map(([key, text]) => ({ text, count: data.counts[key] }));
  }

  // How the rating changed since the last scan: "↑ from 3", "↓ from 4", or "new" (not rated
  // then); nothing when unchanged, or when there's no earlier scan to compare with.
  function changeBadge(r, data) {
    if (!data.compared || r.previous_rating === r.rating) return null;
    if (r.previous_rating === null) return el("span", "algo-rating__change", TEXTS.change.new);
    const way = r.rating > r.previous_rating ? "up" : "down";
    return el("span", `algo-rating__change algo-rating__change--${way}`,
              format.fill(TEXTS.change[way], { n: r.previous_rating }));
  }

  // ★★★★☆ and the rating's name, linked to its card in the Rating column guide
  // (templates/algorithms/guides/<key>/rating.html), and how it changed; what it means on hover.
  function ratingCell(r, table, data) {
    const td = el("td", `algo-rating algo-rating--${r.rating}`);
    const stars = el("span", "algo-rating__stars", "★".repeat(r.rating) + "☆".repeat(5 - r.rating));
    stars.setAttribute("aria-label", format.fill(TEXTS.stars, { n: r.rating }));
    const name = el("a", "algo-rating__name", r.rating_label);
    name.href = `${table.dataset.ratingsUrl}#rating-${r.rating}`;
    const line = el("div", "algo-sub");
    line.appendChild(name);
    const change = changeBadge(r, data);
    if (change) line.append(" ", change);
    td.append(stars, line);
    td.title = data.texts.ratings[r.rating].text;
    return td;
  }

  function row(r, table, data) {
    const tr = el("tr");
    tr.append(companyCell(r), ratingCell(r, table, data), ...columnCells(r, table, data), signalCell(r));
    return tr;
  }

  // "15 companies checked · 9 fit · 2 YES · showing 9", then the algorithm's own parts.
  function summary(data) {
    const extra = summaries[data.algorithm];
    const words = TEXTS.summary;
    return [format.fill(words.checked, { companies: format.plural(data.counts.checked, TEXTS.companies) }),
            format.fill(words.fit, { n: data.counts.measured }), format.fill(words.yes, { n: data.counts.yes }),
            format.fill(words.shown, { n: data.counts.shown }), ...(extra ? extra(data) : [])];
  }

  // No company fits (one stock, or a whole fund, that the algorithm left out): hide the table
  // and say why, so the page reads as an answer, not as broken.
  function leftOut(data, reasons, table) {
    table.hidden = true;
    const note = root.querySelector("[data-algo-left-out]");
    const who = data.kind === "stock"
      ? format.fill(TEXTS.left_out.stock, { symbol: data.stock.symbol })
      : format.fill(TEXTS.left_out.fund, { companies: format.plural(data.counts.checked, TEXTS.companies),
                                           fund: data.fund.symbol });
    const why = reasons.map(({ text, count }) => (data.kind === "stock" ? text : `${text} (${count})`));
    note.textContent = who + (why.length ? `: ${why.join("; ")}.` : ".");
    note.hidden = false;
  }

  function show(data) {
    const reasons = reasonCounts(data);
    const line = root.querySelector("[data-algo-summary]");
    line.textContent = summary(data).filter(Boolean).join(" · ");
    line.title = reasons.map(({ text, count }) => `${text}: ${count}`).join("\n");
    const table = root.querySelector("[data-algo-table]");
    if (data.top.length) table.querySelector("[data-rows]").replaceChildren(...data.top.map((r) => row(r, table, data)));
    else leftOut(data, reasons, table);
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
        throw new Error(TEXTS.gave_up);
      }
      elapsedEl.textContent = format.fill(TEXTS.running,
                                          { seconds: Math.round(data.elapsed || (Date.now() - started) / 1000) });
      elapsedEl.hidden = false;
      await sleep(POLL_MS);
    }
  }

  async function start() {
    const errorEl = root.querySelector("[data-algo-error]");
    try {
      show(await results());
    } catch (e) {
      errorEl.textContent = e.message || TEXTS.failed;
      errorEl.hidden = false;
    } finally {
      root.querySelector("[data-algo-loading]").hidden = true;
    }
  }

  if (root) document.addEventListener("DOMContentLoaded", start);
  return { cells, summaries };
})();

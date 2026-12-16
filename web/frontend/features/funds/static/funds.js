// Funds page (templates/funds/page.html): the toggle bar switches funds; the panel shows today's
// move, the sectors, every company by weight (filter by text and by sector), and the rest
// (cash and other holdings). Data: /api/v1/funds/<F>/holdings and .../movers, from data-*
// URLs; words: the panel's data-texts (config.py HOLDINGS_TEXTS, MOVERS_TEXTS). Each fund's rows
// are built once and kept; filtering only hides rows.
(function () {
  const root = document.querySelector("[data-funds]");
  if (!root) return;
  const { el, format, cssVars, fetchJSON, urlState, refreshWhileOpen } = window.slaptop;
  const $ = (selector) => root.querySelector(selector);

  const panel = $("#fund-panel");
  const nameEl = $("[data-fund-name]");
  const metaEl = $("[data-fund-meta]");
  const stateEl = $("[data-fund-state]");
  const table = $("[data-fund-table]");
  const tbody = $("[data-fund-rows]");
  const filter = $("[data-fund-filter]");
  const sectorsEl = $("[data-fund-sectors]");
  const otherEl = $("[data-fund-other]");
  const moversEl = $("[data-fund-movers]");
  // Table options from backend/features/funds/config.py
  const showBars = panel.dataset.weightBars !== "false";
  const maxRows = parseInt(panel.dataset.maxRows, 10) || 0;   // 0 = all
  const { holdings: TEXTS, movers: MOVER_TEXTS } = JSON.parse(panel.dataset.texts);
  const HOLDINGS_API = root.dataset.holdingsApi;   // ".../funds/{symbol}/holdings", from the server
  const MOVERS_API = root.dataset.moversApi;       // ".../funds/{symbol}/movers"
  const MOVERS_SECONDS = Number(root.dataset.moversSeconds);   // the server's own cache time
  const STOCK_BASE = root.dataset.stockBase;       // stock page path, + SYMBOL
  const COLUMNS = JSON.parse(table.dataset.columns);   // config.py HOLDINGS_COLUMNS' keys, in order
  const api = (url, symbol) => url.replace("{symbol}", encodeURIComponent(symbol));

  const holdings = new Map();   // fund -> {data, rows}: rows built once, reattached on toggling back
  const movers = new Map();     // fund -> {data, at}: its movers answer, and when it came
  let current = root.dataset.selected;
  let sector = new URL(window.location).searchParams.get("sector") || "";

  // ---------------------------------------------------------------- movers
  // "Today · SPY about +0.84%", the holdings pushing it up and pulling it down, and how much of
  // the fund that covers. Loaded on its own: if it fails, the card shows the fund's last answer
  // (or stays hidden). An answer is reused for MOVERS_SECONDS, then asked again: on coming back to
  // the fund, and every MOVERS_SECONDS while the market is open and the page is in view
  // (market-refresh.js, which also retries a failed load).
  async function loadMovers() {
    const symbol = current;
    const kept = movers.get(symbol);
    if (!kept || Date.now() - kept.at >= MOVERS_SECONDS * 1000) {
      try {
        movers.set(symbol, { data: (await fetchJSON(api(MOVERS_API, symbol))).data, at: Date.now() });
      } catch (e) {
        if (kept && symbol === current) showMovers(kept.data);
        throw e;
      }
    }
    const { data } = movers.get(symbol);
    if (symbol === current) showMovers(data);
    return data;
  }

  function moverList(rows, direction) {
    return rows.map((m) => {
      const item = el("span", `funds__mover funds__mover--${direction}`, format.fill(MOVER_TEXTS.mover, {
        symbol: m.symbol, points: format.signed(m.points, 2), change: format.signed(m.change_pct) }));
      item.title = m.name;
      return item;
    });
  }

  function showMovers(data) {
    $("[data-movers-title]").textContent = format.fill(MOVER_TEXTS.title, {
      when: MOVER_TEXTS[data.session], fund: data.fund.symbol, move: format.signed(data.move_pct, 2) });
    $("[data-movers-up]").replaceChildren(...moverList(data.up, "up"));
    $("[data-movers-down]").replaceChildren(...moverList(data.down, "down"));
    const note = [format.fill(MOVER_TEXTS.covered, { weight: format.pct(data.covered_weight, 0) })];
    if (data.delayed) note.push(MOVER_TEXTS.delayed);
    $("[data-movers-note]").textContent = note.join(" ");
    moversEl.hidden = !(data.up.length || data.down.length);
  }

  const moversRefresh = refreshWhileOpen(loadMovers, MOVERS_SECONDS);

  // ---------------------------------------------------------------- toggle and URL state
  // Each fund switch is a real history entry (/funds?fund=DIA), so Back/Forward step through the
  // funds viewed; arrow keys replace the entry instead. The sector filter is kept in the URL too
  // (?sector=Energy), and a new fund starts with none. Back/Forward: one handler restores both.
  const sectorState = urlState("sector", { value: sector, fallback: "" });

  function selectFund(symbol) {
    current = symbol;
    filter.value = "";
    root.querySelectorAll("[data-fund-links]").forEach((p) => { p.hidden = p.dataset.fundLinks !== symbol; });
    load(symbol);
    moversRefresh.now();
  }

  const toggle = $("[data-funds-toggle]");
  const row = toggle && window.slaptop.toggle(toggle, {
    onSelect: (tab, how) => {
      if (tab.dataset.fund === current) return;
      fundState.set(tab.dataset.fund, how === "key" ? "replace" : "push");
      sectorState.set("", "replace");
      sector = "";
      panel.setAttribute("aria-labelledby", tab.id);
      selectFund(tab.dataset.fund);
    },
  });
  const fundState = toggle && urlState("fund", { value: current });

  // Back / Forward: the entry's sector, and its fund if that changed (a toggle page's ?fund=).
  window.addEventListener("popstate", () => {
    const params = new URL(window.location).searchParams;
    sector = params.get("sector") || "";
    const tab = row && (row.tabs.find((t) => t.dataset.fund === params.get("fund")) || row.tabs[0]);
    if (!tab || tab.dataset.fund === current) return applyFilters();
    row.select(tab);
    panel.setAttribute("aria-labelledby", tab.id);
    selectFund(tab.dataset.fund);
  });

  // ---------------------------------------------------------------- load
  // The state line: a message instead of the table (loading, an error), or a note above it.
  function setState(message, tableShown) {
    stateEl.textContent = message;
    stateEl.hidden = !message;
    stateEl.classList.toggle("funds__state--note", tableShown);
    table.hidden = !tableShown;
  }

  async function load(symbol) {
    nameEl.textContent = symbol;
    metaEl.replaceChildren();
    sectorsEl.hidden = otherEl.hidden = moversEl.hidden = true;
    if (holdings.has(symbol)) return render(holdings.get(symbol));
    tbody.replaceChildren();
    setState(TEXTS.loading, false);
    try {
      const { data } = await fetchJSON(api(HOLDINGS_API, symbol));
      holdings.set(symbol, { data, rows: data.holdings.map(companyRow) });
      if (symbol === current) render(holdings.get(symbol));
    } catch (e) {
      if (symbol === current) setState(e.message || TEXTS.failed, false);
    }
  }

  function render(entry) {
    const { data, rows } = entry;
    nameEl.textContent = `${data.fund.symbol} · ${data.fund.name}`;
    summary(data);
    sectors(data);
    tbody.replaceChildren(...rows);
    other(data);
    applyFilters();
  }

  // ---------------------------------------------------------------- the summary line
  // "503 companies · Largest: NVDA 7.9% · Top 10 = 36.2% · Behaves like 61 equal-weight stocks ·
  // As of 2026-12-09 · Source: State Street"; what "behaves like" means on hover.
  function summary(data) {
    const parts = [format.plural(data.count, TEXTS.companies)];
    if (data.largest) {
      parts.push(format.fill(TEXTS.largest, { symbol: data.largest.symbol, weight: format.pct(data.largest.weight) }));
    }
    parts.push(format.fill(TEXTS.top, { n: data.top_n, weight: format.pct(data.top_weight) }));
    const nodes = [parts.join(" · ")];
    if (data.effective_holdings != null) {
      const behaves = el("span", "funds__concentration",
                         format.fill(TEXTS.behaves_like, { n: Math.round(data.effective_holdings) }));
      behaves.title = TEXTS.behaves_like_hint;
      nodes.push(" · ", behaves);
    }
    const tail = [];
    if (data.as_of) tail.push(format.fill(TEXTS.as_of, { date: data.as_of }));
    if (data.stale) tail.push(TEXTS.stale);
    const link = el("a", "", data.source);
    link.href = data.source_url;
    link.target = "_blank";
    link.rel = "noopener";
    nodes.push(` · ${tail.concat(TEXTS.source).join(" · ")} `, link);
    metaEl.replaceChildren(...nodes);
  }

  // ---------------------------------------------------------------- sectors
  // One button per sector, largest first, with a weight bar; a click filters the table to it,
  // a second click clears it. Hidden for a fund in one sector.
  function sectors(data) {
    const max = data.sectors.length ? data.sectors[0].weight : 1;
    sectorsEl.replaceChildren(...data.sectors.map((s) => {
      const button = el("button", "funds__sector");
      button.type = "button";
      button.dataset.sector = s.name;
      button.append(el("span", "funds__sector-name", s.name), weightCell(s.weight, max));
      button.title = format.plural(s.count, TEXTS.companies);
      return button;
    }));
    cssVars.apply(sectorsEl);
    sectorsEl.hidden = data.sectors.length < 2;
  }

  sectorsEl.addEventListener("click", (event) => {
    const button = event.target.closest("[data-sector]");
    if (!button) return;
    sector = sector === button.dataset.sector ? "" : button.dataset.sector;
    sectorState.set(sector, "push");
    applyFilters();
  });

  // ---------------------------------------------------------------- rows and filters
  // A weight with a bar relative to `max` (the largest of its list).
  function weightCell(weight, max) {
    const box = el("span", "weight");
    if (showBars) {
      const fill = el("span", "weight__fill");
      fill.dataset.fill = String((weight / max) * 100);
      const bar = el("span", "weight__bar");
      bar.appendChild(fill);
      box.appendChild(bar);
    }
    box.appendChild(el("span", "weight__value", format.pct(weight, 2)));
    return box;
  }

  // Each column's cell for a holding (`max`: the largest weight), by HOLDINGS_COLUMNS key.
  const CELLS = {
    rank: (h) => el("td", "funds__rank", String(h.rank)),
    company: (h) => {
      const link = el("a", "", h.name);
      link.href = STOCK_BASE + encodeURIComponent(h.symbol);
      const cell = el("td", "funds__company");
      cell.appendChild(link);
      return cell;
    },
    symbol: (h) => el("td", "funds__symbol", h.symbol),
    weight: (h, max) => {
      const cell = el("td");
      cell.appendChild(weightCell(h.weight, max));
      return cell;
    },
  };

  function companyRow(h, i, all) {
    const tr = el("tr");
    tr.dataset.search = `${h.name} ${h.symbol}`.toLowerCase();
    tr.dataset.sector = h.sector;
    tr.title = h.sector;
    tr.append(...COLUMNS.map((key) => CELLS[key](h, all[0].weight)));
    cssVars.apply(tr);
    return tr;
  }

  // Show the rows matching the text and the sector (at most maxRows of them); say how many.
  function applyFilters() {
    const entry = holdings.get(current);
    if (!entry) return;
    const q = filter.value.trim().toLowerCase();
    let matching = 0;
    entry.rows.forEach((tr) => {
      const match = (!q || tr.dataset.search.includes(q)) && (!sector || tr.dataset.sector === sector);
      tr.hidden = !match || (maxRows > 0 && matching >= maxRows);
      if (match) matching += 1;
    });
    sectorsEl.querySelectorAll("[data-sector]").forEach((b) => {
      b.setAttribute("aria-pressed", String(b.dataset.sector === sector));
    });
    const total = entry.rows.length;
    if (!matching) setState(TEXTS.no_match, false);
    else if (q || sector) {
      setState(format.fill(TEXTS.showing, { shown: matching.toLocaleString(), total: total.toLocaleString() }), true);
    } else setState("", true);
  }

  filter.addEventListener("input", applyFilters);

  // ---------------------------------------------------------------- other
  // Cash, futures and holdings not listed in the US: not companies, so not counted or ranked.
  function other(data) {
    $("[data-other-weight]").textContent = format.pct(data.other_weight, 2);
    $("[data-other-rows]").replaceChildren(...data.other.map((o) => {
      const tr = el("tr");
      tr.append(el("td", "funds__company", o.name), el("td", "funds__symbol", format.text(o.symbol)),
                el("td", "funds__other-weight", format.pct(o.weight, 2)));
      return tr;
    }));
    otherEl.hidden = !data.other.length;
  }

  load(current);
})();

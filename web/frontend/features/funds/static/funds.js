// Funds page (templates/funds/page.html): the toggle bar switches funds; the panel shows today's
// move, the sectors, every company by weight (filter by text and by sector), and the rest
// (cash and other holdings). Data: /api/v1/funds/<F>/holdings and .../movers, from data-*
// URLs. Each fund's rows are built once and kept; filtering only hides rows.
(function () {
  const root = document.querySelector("[data-funds]");
  if (!root) return;
  const { el, format, cssVars, fetchJSON, urlState } = window.slaptop;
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
  const HOLDINGS_API = root.dataset.holdingsApi;   // ".../funds/{symbol}/holdings", from the server
  const MOVERS_API = root.dataset.moversApi;       // ".../funds/{symbol}/movers"
  const STOCK_BASE = root.dataset.stockBase;       // stock page path, + SYMBOL
  const api = (url, symbol) => url.replace("{symbol}", encodeURIComponent(symbol));

  const holdings = new Map();   // fund -> {data, rows}: rows built once, reattached on toggling back
  const movers = new Map();     // fund -> movers answer
  let current = root.dataset.selected;
  let sector = new URL(window.location).searchParams.get("sector") || "";

  // ---------------------------------------------------------------- toggle and URL state
  // Each fund switch is a real history entry (/funds?fund=DIA), so Back/Forward step through the
  // funds viewed; arrow keys replace the entry instead. The sector filter is kept in the URL too
  // (?sector=Energy), and a new fund starts with none.
  const sectorState = urlState("sector", {
    value: sector, fallback: "",
    onChange: (next) => { sector = next || ""; applyFilters(); },
  });

  function selectFund(symbol, nextSector) {
    if (symbol === current) return;
    current = symbol;
    sector = nextSector;
    filter.value = "";
    root.querySelectorAll("[data-fund-links]").forEach((p) => { p.hidden = p.dataset.fundLinks !== symbol; });
    load(symbol);
  }

  const toggle = $("[data-funds-toggle]");
  if (toggle) {
    const row = window.slaptop.toggle(toggle, {
      onSelect: (tab, how) => {
        fundState.set(tab.dataset.fund, how === "key" ? "replace" : "push");
        sectorState.set("", "replace");
        panel.setAttribute("aria-labelledby", tab.id);
        selectFund(tab.dataset.fund, "");
      },
    });
    const fundState = urlState("fund", {
      value: current,
      onChange: (fund) => {
        const tab = row.tabs.find((t) => t.dataset.fund === fund) || row.tabs[0];
        row.select(tab);
        panel.setAttribute("aria-labelledby", tab.id);
        selectFund(tab.dataset.fund, new URL(window.location).searchParams.get("sector") || "");
      },
    });
  }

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
    sectorsEl.hidden = otherEl.hidden = true;
    loadMovers(symbol);
    if (holdings.has(symbol)) return render(holdings.get(symbol));
    tbody.replaceChildren();
    setState("Loading holdings…", false);
    try {
      const { data } = await fetchJSON(api(HOLDINGS_API, symbol));
      holdings.set(symbol, { data, rows: data.holdings.map(companyRow) });
      if (symbol === current) render(holdings.get(symbol));
    } catch (e) {
      if (symbol === current) setState(e.message || "Couldn't load holdings.", false);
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
    const parts = [`${data.count.toLocaleString()} companies`];
    if (data.largest) parts.push(`Largest: ${data.largest.symbol} ${format.pct(data.largest.weight)}`);
    parts.push(`Top ${data.top_n} = ${format.pct(data.top_weight)}`);
    const nodes = [parts.join(" · ")];
    if (data.effective_holdings != null) {
      const behaves = el("span", "funds__concentration", `Behaves like ${Math.round(data.effective_holdings)} equal-weight stocks`);
      behaves.title = metaEl.dataset.concentrationHint;
      nodes.push(" · ", behaves);
    }
    const tail = [];
    if (data.as_of) tail.push(`As of ${data.as_of}`);
    if (data.stale) tail.push("Couldn't refresh today; showing the last copy");
    const link = el("a", "", data.source);
    link.href = data.source_url;
    link.target = "_blank";
    link.rel = "noopener";
    nodes.push(` · ${tail.concat("Source: ").join(" · ")}`, link);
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
      button.title = `${s.count} ${s.count === 1 ? "company" : "companies"}`;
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

  function companyRow(h, i, all) {
    const link = el("a", "", h.name);
    link.href = STOCK_BASE + encodeURIComponent(h.symbol);
    const company = el("td", "funds__company");
    company.appendChild(link);
    const weight = el("td");
    weight.appendChild(weightCell(h.weight, all[0].weight));
    const tr = el("tr");
    tr.dataset.search = `${h.name} ${h.symbol}`.toLowerCase();
    tr.dataset.sector = h.sector;
    tr.title = h.sector;
    tr.append(el("td", "funds__rank", String(h.rank)), company, el("td", "funds__symbol", h.symbol), weight);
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
    if (!matching) setState("No holdings match that filter.", false);
    else setState(q || sector ? `Showing ${matching.toLocaleString()} of ${total.toLocaleString()} companies` : "", true);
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

  // ---------------------------------------------------------------- movers
  // "Today · SPY about +0.84%", the holdings pushing it up and pulling it down, and how much of
  // the fund that covers. Loaded on its own: if it fails, the card stays hidden.
  async function loadMovers(symbol) {
    moversEl.hidden = true;
    try {
      if (!movers.has(symbol)) movers.set(symbol, (await fetchJSON(api(MOVERS_API, symbol))).data);
      if (symbol === current) showMovers(movers.get(symbol));
    } catch (e) {
      // the table doesn't depend on it
    }
  }

  function moverList(rows, direction) {
    return rows.map((m) => {
      const item = el("span", `funds__mover funds__mover--${direction}`,
        `${m.symbol} ${format.signed(m.points, 2)} pts (${format.signed(m.change_pct)}%)`);
      item.title = m.name;
      return item;
    });
  }

  function showMovers(data) {
    const when = data.session === "today" ? "Today" : "Last session";
    $("[data-movers-title]").textContent = `${when} · ${data.fund.symbol} about ${format.signed(data.move_pct, 2)}%`;
    $("[data-movers-up]").replaceChildren(...moverList(data.up, "up"));
    $("[data-movers-down]").replaceChildren(...moverList(data.down, "down"));
    const note = [`From its largest companies, ${format.pct(data.covered_weight, 0)} of the fund.`];
    if (data.delayed) note.push("Prices may be delayed up to 15 minutes.");
    $("[data-movers-note]").textContent = note.join(" ");
    moversEl.hidden = !(data.up.length || data.down.length);
  }

  load(current);
})();

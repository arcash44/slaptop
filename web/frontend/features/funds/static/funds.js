// Funds page: the toggle bar switches funds; the table shows every holding by weight.
(function () {
  const root = document.querySelector("[data-funds]");
  if (!root) return;
  const { el, format } = window.slaptop;

  // The toggle bar exists on the main funds page only; single-fund pages have just the panel.
  const toggle = root.querySelector("[data-funds-toggle]");
  const panel = root.querySelector("#fund-panel");
  const nameEl = root.querySelector("[data-fund-name]");
  const metaEl = root.querySelector("[data-fund-meta]");
  const stateEl = root.querySelector("[data-fund-state]");
  const table = root.querySelector("[data-fund-table]");
  const tbody = root.querySelector("[data-fund-rows]");
  const filter = root.querySelector("[data-fund-filter]");
  // Table options from backend/features/funds/config.py
  const showBars = panel.dataset.weightBars !== "false";
  const maxRows = parseInt(panel.dataset.maxRows, 10) || 0;   // 0 = all

  const cache = new Map();   // fund symbol -> holdings response (no refetch when toggling back)
  let current = root.dataset.selected;
  const HOLDINGS_API = root.dataset.holdingsApi;   // ".../funds/{symbol}/holdings", from the server
  const STOCK_BASE = root.dataset.stockBase;        // stock page path, + SYMBOL
  let currentData = null;

  // ---- toggle bar ------------------------------------------------------------
  // Each switch is a real history entry (/funds?fund=DIA), so Back/Forward step through the
  // funds you viewed and a reload or shared link opens the same fund. Arrow keys replace the
  // entry instead (no entry per keypress).
  function show(tab) {
    if (tab.dataset.fund === current) return;
    current = tab.dataset.fund;
    panel.setAttribute("aria-labelledby", tab.id);
    filter.value = "";
    load(current);
  }

  if (toggle) {
    const row = window.slaptop.toggle(toggle, {
      onSelect: (tab, how) => {
        state.set(tab.dataset.fund, how === "key" ? "replace" : "push");
        show(tab);
      },
    });
    const state = window.slaptop.urlState("fund", {
      value: current,
      onChange: (fund) => {
        const tab = row.tabs.find((t) => t.dataset.fund === fund) || row.tabs[0];
        row.select(tab);
        show(tab);
      },
    });
  }

  // ---- data ------------------------------------------------------------------
  function showState(msg) {
    stateEl.textContent = msg;
    stateEl.hidden = !msg;
    table.hidden = Boolean(msg);
  }

  async function load(symbol) {
    nameEl.textContent = symbol;
    metaEl.textContent = "";
    if (cache.has(symbol)) return render(cache.get(symbol));
    showState("Loading holdings…");
    try {
      const { data } = await window.slaptop.fetchJSON(HOLDINGS_API.replace("{symbol}", encodeURIComponent(symbol)));
      cache.set(symbol, data);
      if (symbol === current) render(data);
    } catch (e) {
      if (symbol === current) showState(e.message || "Couldn't load holdings.");
    }
  }

  function render(data) {
    currentData = data;
    nameEl.textContent = `${data.fund.symbol} · ${data.fund.name}`;
    const parts = [`${data.count.toLocaleString()} holdings`, `Top ${data.top_n} = ${format.pct(data.top_weight)}`];
    if (data.as_of) parts.push(`As of ${data.as_of}`);
    if (data.stale) parts.push("Couldn't refresh today; showing the last copy");
    const link = el("a", "", data.source);
    link.href = data.source_url;
    link.target = "_blank";
    link.rel = "noopener";
    metaEl.replaceChildren(parts.join(" · ") + " · Source: ", link);
    renderRows();
  }

  function renderRows() {
    if (!currentData) return;
    const q = filter.value.trim().toLowerCase();
    const matches = currentData.holdings.filter(
      (h) => !q || h.name.toLowerCase().includes(q) || h.symbol.toLowerCase().includes(q));
    const rows = maxRows ? matches.slice(0, maxRows) : matches;
    const max = currentData.holdings.length ? currentData.holdings[0].weight : 1;

    tbody.replaceChildren(...rows.map((h) => row(h, max)));
    showState(rows.length ? "" : "No holdings match that filter.");
  }

  function row(h, max) {
    const company = el("td", "funds__company", h.has_page ? null : h.name);
    if (h.has_page) {
      const link = el("a", "", h.name);
      link.href = STOCK_BASE + encodeURIComponent(h.symbol);
      company.appendChild(link);
    }
    const weight = el("div", "weight");
    if (showBars) {
      const fill = el("span", "weight__fill");
      fill.style.setProperty("--fill", `${Math.max(0, (h.weight / max) * 100)}%`);
      const bar = el("span", "weight__bar");
      bar.appendChild(fill);
      weight.appendChild(bar);
    }
    weight.appendChild(el("span", "weight__value", format.pct(h.weight, 2)));
    const weightCell = el("td");
    weightCell.appendChild(weight);
    const tr = el("tr");
    tr.append(el("td", "funds__rank", String(h.rank)), company,
              el("td", "funds__symbol", format.text(h.symbol)), weightCell);
    return tr;
  }

  filter.addEventListener("input", renderRows);

  load(current);
})();

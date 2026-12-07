// Funds page: the toggle bar switches funds; the table shows every holding by weight.
(function () {
  const root = document.querySelector("[data-funds]");
  if (!root) return;

  // The toggle bar exists on the main funds page only; single-fund pages have just the panel.
  const toggle = root.querySelector("[data-funds-toggle]");
  const tabs = toggle ? [...toggle.querySelectorAll("[data-fund]")] : [];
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
  // Each switch is a real history entry (/funds?fund=DIA), so Back/Forward step
  // through the funds you viewed and a reload or shared link opens the same fund.
  // history: "push" (click), "replace" (arrow keys: no entry per keypress), or null (Back/Forward)
  function select(tab, { focus = false, history: mode = "push" } = {}) {
    tabs.forEach((t) => {
      const on = t === tab;
      t.setAttribute("aria-selected", String(on));
      t.tabIndex = on ? 0 : -1;
    });
    toggle.style.setProperty("--index", tab.dataset.index);   // slides the thumb
    panel.setAttribute("aria-labelledby", tab.id);
    if (focus) tab.focus();
    if (tab.dataset.fund === current && mode) return;
    current = tab.dataset.fund;
    if (mode) {
      const url = new URL(window.location);
      url.searchParams.set("fund", current);
      history[mode === "push" ? "pushState" : "replaceState"]({ fund: current }, "", url);
    }
    filter.value = "";
    load(current);
  }

  if (toggle) {
    history.replaceState({ fund: current }, "");     // so Back can return to the first fund
    window.addEventListener("popstate", (e) => {
      const fund = (e.state && e.state.fund) || new URL(window.location).searchParams.get("fund");
      const tab = tabs.find((t) => t.dataset.fund === fund) || tabs[0];
      if (tab) select(tab, { history: null });
    });
  }

  tabs.forEach((tab) => tab.addEventListener("click", () => select(tab)));
  if (toggle) toggle.addEventListener("keydown", (e) => {
    const i = tabs.findIndex((t) => t.dataset.fund === current);
    const next = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 }[e.key];
    if (next === undefined) return;
    e.preventDefault();
    select(tabs[(next + tabs.length) % tabs.length], { focus: true, history: "replace" });
  });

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
    const parts = [`${data.count.toLocaleString()} holdings`, `Top ${data.top_n} = ${data.top_weight.toFixed(1)}%`];
    if (data.as_of) parts.push(`As of ${data.as_of}`);
    if (data.stale) parts.push("Couldn't refresh today; showing the last copy");
    metaEl.replaceChildren(document.createTextNode(parts.join(" · ") + " · Source: "));
    const link = document.createElement("a");
    link.href = data.source_url;
    link.textContent = data.source;
    link.target = "_blank";
    link.rel = "noopener";
    metaEl.appendChild(link);
    renderRows();
  }

  function renderRows() {
    if (!currentData) return;
    const q = filter.value.trim().toLowerCase();
    const matches = currentData.holdings.filter(
      (h) => !q || h.name.toLowerCase().includes(q) || h.symbol.toLowerCase().includes(q));
    const rows = maxRows ? matches.slice(0, maxRows) : matches;
    const max = currentData.holdings.length ? currentData.holdings[0].weight : 1;

    const frag = document.createDocumentFragment();
    rows.forEach((h) => {
      const tr = document.createElement("tr");

      const rank = cell("funds__rank", String(h.rank));
      const company = cell("funds__company", "");
      if (h.has_page) {
        const a = document.createElement("a");
        a.href = STOCK_BASE + encodeURIComponent(h.symbol);
        a.textContent = h.name;
        company.appendChild(a);
      } else {
        company.textContent = h.name;
      }
      const symbol = cell("funds__symbol", h.symbol || "—");

      const weight = cell("", "");
      const wrap = document.createElement("div");
      wrap.className = "weight";
      if (showBars) {
        const bar = document.createElement("span");
        bar.className = "weight__bar";
        const fill = document.createElement("span");
        fill.className = "weight__fill";
        fill.style.setProperty("--fill", `${Math.max(0, (h.weight / max) * 100)}%`);
        bar.appendChild(fill);
        wrap.appendChild(bar);
      }
      const value = document.createElement("span");
      value.className = "weight__value";
      value.textContent = `${h.weight.toFixed(2)}%`;
      wrap.appendChild(value);
      weight.appendChild(wrap);

      tr.append(rank, company, symbol, weight);
      frag.appendChild(tr);
    });
    tbody.replaceChildren(frag);
    showState(rows.length ? "" : "No holdings match that filter.");
  }

  function cell(className, text) {
    const td = document.createElement("td");
    if (className) td.className = className;
    td.textContent = text;
    return td;
  }

  filter.addEventListener("input", renderRows);

  load(current);
})();

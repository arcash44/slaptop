// Stock price chart. Fetches the chart API (data-chart-api, from the server) and draws it with
// Lightweight Charts. All colors come from theme.css variables, so the chart
// follows the theme (and re-colors on the "themechange" event).
(function () {
  const el = document.querySelector("[data-stock-chart]");
  if (!el || !window.LightweightCharts) return;

  const symbol = el.dataset.symbol;
  const CHART_API = el.dataset.chartApi.replace("{symbol}", encodeURIComponent(symbol));
  const canvas = el.querySelector("[data-chart-canvas]");
  const state = el.querySelector("[data-chart-state]");
  const tooltip = el.querySelector("[data-chart-tooltip]");
  const tipValue = el.querySelector("[data-tooltip-value]");
  const tipTime = el.querySelector("[data-tooltip-time]");
  const rangeChange = document.querySelector("[data-range-change]");
  const table = document.querySelector("[data-chart-table]");
  const rangeButtons = document.querySelectorAll("[data-range]:not([data-stock-chart])");

  const money = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
  const compact = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 2 });
  // Times arrive as New York wall-clock encoded as UTC, so format them in UTC.
  const timeFmt = new Intl.DateTimeFormat("en-US", {
    timeZone: "UTC", weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit",
  });
  const dateFmt = new Intl.DateTimeFormat("en-US", {
    timeZone: "UTC", weekday: "short", month: "short", day: "numeric", year: "numeric",
  });
  let intraday = true;   // set per range: intraday ranges show times, daily ranges dates

  // ---- theme ---------------------------------------------------------------
  function token(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }

  function themeOptions() {
    return {
      layout: {
        background: { type: "solid", color: token("--color-surface") },
        textColor: token("--chart-axis-text"),
        fontFamily: token("--font-sans"),
      },
      grid: { vertLines: { visible: false }, horzLines: { color: token("--chart-grid") } },
      crosshair: {
        vertLine: { color: token("--chart-crosshair"), labelVisible: false, style: 0, width: px("--chart-crosshair-width", 1) },
        horzLine: { color: token("--chart-crosshair"), labelBackgroundColor: token("--chart-line") },
      },
    };
  }

  function px(name, fallback) {      // a unitless number token from the theme, e.g. --chart-line-width: 2
    return Number(token(name)) || fallback;
  }

  function seriesOptions() {
    return { color: token("--chart-line"), lineWidth: px("--chart-line-width", 2),
             crosshairMarkerRadius: px("--chart-marker-radius", 4) };
  }

  // ---- chart ---------------------------------------------------------------
  const chart = LightweightCharts.createChart(canvas, {
    autoSize: true,
    ...themeOptions(),
    rightPriceScale: { borderVisible: false, scaleMargins: { top: 0.1, bottom: 0.08 } },
    timeScale: {
      borderVisible: false, timeVisible: true, secondsVisible: false,
      // Year ticks "2026", month ticks "Feb", day ticks "Feb 3", time ticks "1 PM" (or "3:59 PM").
      tickMarkFormatter: (time, type) => {
        const T = LightweightCharts.TickMarkType;
        const d = new Date(time * 1000);
        const timeOpts = d.getUTCMinutes() ? { hour: "numeric", minute: "2-digit" } : { hour: "numeric" };
        const opts = { [T.Year]: { year: "numeric" }, [T.Month]: { month: "short" },
                       [T.DayOfMonth]: { month: "short", day: "numeric" } }[type] || timeOpts;
        return new Intl.DateTimeFormat("en-US", { timeZone: "UTC", ...opts }).format(d);
      },
    },
    crosshair: { mode: LightweightCharts.CrosshairMode.Magnet, ...themeOptions().crosshair },
    handleScroll: false,
    handleScale: false,
  });
  const series = chart.addLineSeries({
    ...seriesOptions(),
    priceLineVisible: false,
    lastValueVisible: true,
    priceFormat: { type: "price", precision: 2, minMove: 0.01 },
  });

  window.addEventListener("themechange", () => {
    chart.applyOptions(themeOptions());
    series.applyOptions(seriesOptions());
  });

  // ---- tooltip (follows the crosshair, snaps to nearest point) --------------
  chart.subscribeCrosshairMove((param) => {
    const point = param.seriesData && param.seriesData.get(series);
    if (!param.point || !param.time || !point) { tooltip.hidden = true; return; }
    tipValue.textContent = money.format(point.value);
    const when = new Date(param.time * 1000);
    tipTime.textContent = intraday ? timeFmt.format(when) + " ET" : dateFmt.format(when);
    tooltip.hidden = false;
    const pad = px("--chart-tooltip-offset", 12);
    const w = tooltip.offsetWidth, h = tooltip.offsetHeight;
    let x = param.point.x + pad;
    if (x + w > el.clientWidth) x = param.point.x - w - pad;
    const y = Math.max(0, Math.min(param.point.y - h - pad, el.clientHeight - h));
    tooltip.style.setProperty("--tip-x", `${x}px`);    // position only; looks live in stocks.css
    tooltip.style.setProperty("--tip-y", `${y}px`);
  });

  // ---- data ------------------------------------------------------------------
  function showState(msg) { state.textContent = msg; state.hidden = !msg; }

  function renderRangeChange(summary, label) {
    rangeChange.replaceChildren();
    if (!summary) return;
    const up = summary.change >= 0;
    rangeChange.className = "chart-card__range-change " + (up ? "delta--up" : "delta--down");
    const sign = up ? "+" : "";
    rangeChange.textContent = `${up ? "▲" : "▼"} ${sign}${summary.change_pct.toFixed(2)}% (${label})`;
  }

  function renderTable(days) {
    table.replaceChildren();
    days.slice().reverse().forEach((d) => {
      const tr = document.createElement("tr");
      [d.date, money.format(d.open), money.format(d.high), money.format(d.low),
       money.format(d.close), compact.format(d.volume)].forEach((v) => {
        const td = document.createElement("td");
        td.textContent = v;
        tr.appendChild(td);
      });
      table.appendChild(tr);
    });
  }

  async function load(range) {
    showState("Loading chart…");
    try {
      const { data } = await window.slaptop.fetchJSON(`${CHART_API}?range=${encodeURIComponent(range)}`);
      if (range !== current) return;                     // a newer click won
      if (!data.points.length) { series.setData([]); showState("No price data for this period."); return; }
      intraday = data.range.intraday;
      chart.applyOptions({ timeScale: { timeVisible: intraday } });
      series.setData(data.points);
      chart.timeScale().fitContent();
      renderRangeChange(data.summary, data.range.label);
      renderTable(data.days);
      showState("");
    } catch (e) {
      console.error(e);
      showState("Couldn't load the chart. " + (e.message || ""));
    }
  }

  // ---- range buttons ---------------------------------------------------------
  // Each range is a history entry (/stock/AAPL?range=1m): Back/Forward step through
  // the ranges you viewed, and a reload or shared link opens the same range.
  const DEFAULT_RANGE = el.dataset.defaultRange;
  let current = el.dataset.range;

  function select(range, { push = true } = {}) {
    current = range;
    rangeButtons.forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.range === range)));
    if (push) {
      const url = new URL(window.location);
      if (range === DEFAULT_RANGE) url.searchParams.delete("range");
      else url.searchParams.set("range", range);
      history.pushState({ range }, "", url);
    }
    load(range);
  }

  rangeButtons.forEach((btn) => btn.addEventListener("click", () => {
    if (btn.dataset.range !== current) select(btn.dataset.range);
  }));
  history.replaceState({ range: current }, "");
  window.addEventListener("popstate", (e) => {
    const range = (e.state && e.state.range) || new URL(window.location).searchParams.get("range") || DEFAULT_RANGE;
    select(range, { push: false });
  });

  load(current);
})();

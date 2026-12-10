// Search autocomplete. Enhances every [data-search] box; without JS the form still submits.
// Each box sets its own endpoints (see partials/search.html):
//   data-search-api   autocomplete URL, called as <api>?q=<text>, returns {results: [{symbol, display_name, exchange}]}
//   data-result-base  where a picked suggestion goes: <base><SYMBOL>
// Both are always rendered by the server (partials/search.html), so URLs live in one place.
(function () {
  const DEBOUNCE_MS = 150;
  const { el } = window.slaptop;          // dom.js: text only, never HTML (names come from outside APIs)

  function setup(box) {
    const API = box.dataset.searchApi + "?q=";
    const RESULT_BASE = box.dataset.resultBase;
    const form = box.querySelector("form");
    const input = box.querySelector("input[name=q]");
    const list = box.querySelector("[role=listbox]");
    let results = [];
    let resultsFor = "";        // the text those results are for
    let active = -1;
    let timer = null;
    let controller = null;

    function close() {
      list.hidden = true;
      input.setAttribute("aria-expanded", "false");
      active = -1;
    }

    function highlight(i) {
      active = i;
      [...list.children].forEach((li, j) => li.setAttribute("aria-selected", String(j === i)));
      if (i >= 0) input.setAttribute("aria-activedescendant", list.children[i].id);
      else input.removeAttribute("aria-activedescendant");
    }

    function go(symbol) {
      window.location.href = RESULT_BASE + encodeURIComponent(symbol);
    }

    function render() {
      list.replaceChildren();
      results.forEach((r, i) => {
        const li = el("li", "search__option");
        li.id = list.id + "-opt-" + i;
        li.setAttribute("role", "option");
        li.setAttribute("aria-selected", "false");
        li.append(el("span", "search__symbol", r.symbol), el("span", "search__name", r.display_name),
                  el("span", "search__exchange", r.exchange || ""));
        li.addEventListener("mousedown", (e) => { e.preventDefault(); go(r.symbol); });
        list.appendChild(li);
      });
      list.hidden = results.length === 0;
      input.setAttribute("aria-expanded", String(results.length > 0));
      active = -1;
    }

    async function fetchResults(q) {
      if (controller) controller.abort();
      controller = new AbortController();
      try {
        const { data } = await window.slaptop.fetchJSON(API + encodeURIComponent(q),
                                                        { signal: controller.signal, timeout: 8000 });
        if (input.value.trim() === q) { results = data.results || []; resultsFor = q; render(); }
      } catch (e) {
        if (e.name !== "AbortError") console.warn("search failed", e);
      }
    }

    input.addEventListener("input", () => {
      const q = input.value.trim();
      clearTimeout(timer);
      if (!q) { results = []; resultsFor = ""; close(); return; }
      timer = setTimeout(() => fetchResults(q), DEBOUNCE_MS);
    });

    input.addEventListener("keydown", (e) => {
      if (list.hidden) return;
      if (e.key === "ArrowDown") { e.preventDefault(); highlight(Math.min(active + 1, results.length - 1)); }
      else if (e.key === "ArrowUp") { e.preventDefault(); highlight(Math.max(active - 1, -1)); }
      else if (e.key === "Escape") { close(); }
      else if (e.key === "Enter" && active >= 0) { e.preventDefault(); go(results[active].symbol); }
    });

    input.addEventListener("blur", () => setTimeout(close, 100));
    // Back in the box: show the last suggestions only if they're still for what's typed.
    input.addEventListener("focus", () => { if (results.length && input.value.trim() === resultsFor) render(); });
    form.addEventListener("submit", (e) => { if (!input.value.trim()) e.preventDefault(); });
  }

  document.querySelectorAll("[data-search]").forEach(setup);
})();

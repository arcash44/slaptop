// Data-driven CSS variables, set from data-* attributes (no inline style="" anywhere, so the
// Content-Security-Policy can forbid inline styles):
//   data-toggle-count / data-toggle-index   a toggle row's --count / --index (components/toggle.css)
//   data-accent="--tile-accent-funds"       --tile-accent: var(<that theme token>) (components/tiles.css)
//   data-fill="37.5"                        --fill: 37.5% (a bar's length, 0-100)
// Applied to the page once it loads; a script that adds such elements calls
// slaptop.cssVars.apply(newElement) on them.
(function () {
  const TOKEN = /^--[a-z0-9-]+$/;

  function apply(root) {
    const all = (selector) => [...(root.matches && root.matches(selector) ? [root] : []),
                                ...root.querySelectorAll(selector)];
    all("[data-toggle-count]").forEach((el) => {
      el.style.setProperty("--count", String(parseInt(el.dataset.toggleCount, 10) || 1));
      el.style.setProperty("--index", String(parseInt(el.dataset.toggleIndex, 10) || 0));
    });
    all("[data-accent]").forEach((el) => {
      if (TOKEN.test(el.dataset.accent)) el.style.setProperty("--tile-accent", `var(${el.dataset.accent})`);
    });
    all("[data-fill]").forEach((el) => {
      el.style.setProperty("--fill", `${Math.min(100, Math.max(0, parseFloat(el.dataset.fill) || 0))}%`);
    });
  }

  apply(document);
  window.slaptop = Object.assign(window.slaptop || {}, { cssVars: { apply } });
})();

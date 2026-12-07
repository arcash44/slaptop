// Data-driven CSS variables, set from data-* attributes (no inline style="" anywhere, so the
// Content-Security-Policy can forbid inline styles):
//   data-toggle-count / data-toggle-index   a toggle row's --count / --index (components/toggle.css)
//   data-accent="--tile-accent-funds"       --tile-accent: var(<that theme token>) (components/tiles.css)
(function () {
  const TOKEN = /^--[a-z0-9-]+$/;
  document.querySelectorAll("[data-toggle-count]").forEach((el) => {
    el.style.setProperty("--count", String(parseInt(el.dataset.toggleCount, 10) || 1));
    el.style.setProperty("--index", String(parseInt(el.dataset.toggleIndex, 10) || 0));
  });
  document.querySelectorAll("[data-accent]").forEach((el) => {
    if (TOKEN.test(el.dataset.accent)) el.style.setProperty("--tile-accent", `var(${el.dataset.accent})`);
  });
})();

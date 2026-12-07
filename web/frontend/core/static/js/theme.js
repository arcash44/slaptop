// Light/dark toggle. Saves the choice; other scripts listen for the "themechange" event.
// Also keeps <meta name="theme-color"> (the browser's toolbar color) on the theme's background.
(function () {
  const root = document.documentElement;
  const media = window.matchMedia("(prefers-color-scheme: dark)");

  function saved() {
    try { return window.localStorage.getItem("theme"); } catch (e) { return null; }
  }

  function save(theme) {
    try { window.localStorage.setItem("theme", theme); } catch (e) { /* storage unavailable */ }
  }

  function current() {
    return root.dataset.theme || (media.matches ? "dark" : "light");
  }

  function syncThemeColor() {
    const meta = document.querySelector('meta[name="theme-color"]');
    const bg = getComputedStyle(root).getPropertyValue("--color-bg").trim();
    if (meta && bg) meta.setAttribute("content", bg);
  }

  function apply(theme) {
    root.dataset.theme = theme;
    save(theme);
    syncThemeColor();
    window.dispatchEvent(new CustomEvent("themechange", { detail: { theme } }));
  }

  document.querySelectorAll("[data-theme-toggle]").forEach((btn) => {
    btn.addEventListener("click", () => apply(current() === "dark" ? "light" : "dark"));
  });

  // Follow OS changes when the visitor hasn't picked a theme.
  media.addEventListener("change", () => {
    if (!saved()) {
      syncThemeColor();
      window.dispatchEvent(new CustomEvent("themechange"));
    }
  });
  syncThemeColor();
})();

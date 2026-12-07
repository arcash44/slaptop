// Runs in <head>, before the page paints: applies the saved light/dark choice so the page
// never flashes the wrong theme. Storage can be blocked (privacy modes): then the OS setting wins.
(function () {
  try {
    var saved = window.localStorage.getItem("theme");
    if (saved === "light" || saved === "dark") document.documentElement.dataset.theme = saved;
  } catch (e) { /* storage unavailable */ }
})();

// One page setting kept in the URL, with real browser history (the only place that uses it):
//   const range = slaptop.urlState("range", { value: "1m", fallback: "5d", onChange: show });
//   range.set("1y", "push")       -> ?range=1y, a new history entry ("replace": no new entry)
// `value` is what the page opened with; `fallback` is the page's default, left out of the URL.
// Back / Forward call onChange(value) with the value in that entry's URL. A page with several
// settings leaves onChange out and listens for "popstate" once itself, so one handler restores
// them all in the right order (funds.js). Each entry carries
// its value in its URL (the first one too: it's written on load), so a reload or a shared link
// opens the same thing.
(function () {
  function urlState(param, { value, fallback = null, onChange = () => {} }) {
    let current = value;

    function write(method) {
      const url = new URL(window.location);
      if (current === fallback) url.searchParams.delete(param);
      else url.searchParams.set(param, current);
      history[method](null, "", url);
    }

    function set(next, mode) {
      if (next === current) return;
      current = next;
      write(mode === "replace" ? "replaceState" : "pushState");
    }

    write("replaceState");
    window.addEventListener("popstate", () => {
      current = new URL(window.location).searchParams.get(param) || fallback;
      onChange(current);
    });
    return { set };
  }

  window.slaptop = Object.assign(window.slaptop || {}, { urlState });
})();

// A toggle row (components/toggle.css) whose options act as tabs:
//   const row = slaptop.toggle(listEl, { onSelect(tab, how) { ... } });
// Keeps aria-selected, the roving tabIndex and the sliding thumb (--index) in step, and handles
// clicks and ArrowLeft / ArrowRight / Home / End. onSelect runs after each change; `how` is
// "click" or "key" (keys also move the focus). row.select(tab) marks a tab chosen elsewhere
// (e.g. Back / Forward) without calling onSelect.
(function () {
  function toggle(list, { onSelect }) {
    const tabs = [...list.querySelectorAll("[role=tab]")];

    function select(tab) {
      tabs.forEach((t) => {
        const on = t === tab;
        t.setAttribute("aria-selected", String(on));
        t.tabIndex = on ? 0 : -1;
      });
      list.style.setProperty("--index", String(tabs.indexOf(tab)));
    }

    function choose(tab, how) {
      select(tab);
      if (how === "key") tab.focus();
      onSelect(tab, how);
    }

    tabs.forEach((tab) => tab.addEventListener("click", () => choose(tab, "click")));
    list.addEventListener("keydown", (e) => {
      const i = tabs.findIndex((t) => t.getAttribute("aria-selected") === "true");
      const next = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 }[e.key];
      if (next === undefined) return;
      e.preventDefault();
      choose(tabs[(next + tabs.length) % tabs.length], "key");
    });
    return { tabs, select };
  }

  window.slaptop = Object.assign(window.slaptop || {}, { toggle });
})();

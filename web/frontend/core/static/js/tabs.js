// Tabs: a toggle row (components/toggle.css) that switches panels on the page. Enhances every
// [data-tabs] box: its [role=tab] buttons each name their [role=tabpanel] with aria-controls.
// The server marks the open tab (aria-selected) and hides the other panels, so the page is
// right before this runs. Switching only reveals choices (nothing is loaded), so it adds no
// history entry; picking a choice inside a panel is a normal link.
(function () {
  function setup(box) {
    const list = box.querySelector("[role=tablist]");
    const tabs = [...list.querySelectorAll("[role=tab]")];

    function select(tab, focus) {
      tabs.forEach((t) => {
        const on = t === tab;
        t.setAttribute("aria-selected", String(on));
        t.tabIndex = on ? 0 : -1;
        document.getElementById(t.getAttribute("aria-controls")).hidden = !on;
      });
      list.style.setProperty("--index", tabs.indexOf(tab));   // slides the thumb
      if (focus) tab.focus();
    }

    tabs.forEach((tab) => tab.addEventListener("click", () => select(tab, false)));
    list.addEventListener("keydown", (e) => {
      const i = tabs.indexOf(document.activeElement);
      const next = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 }[e.key];
      if (i < 0 || next === undefined) return;
      e.preventDefault();
      select(tabs[(next + tabs.length) % tabs.length], true);
    });
  }

  document.querySelectorAll("[data-tabs]").forEach(setup);
})();

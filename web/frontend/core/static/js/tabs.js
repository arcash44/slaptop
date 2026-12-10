// Tabs: a toggle row (components/toggle.css) that switches panels on the page. Enhances every
// [data-tabs] box: its [role=tab] buttons each name their [role=tabpanel] with aria-controls.
// The server marks the open tab (aria-selected) and hides the other panels, so the page is
// right before this runs. Switching only reveals choices (nothing is loaded), so it adds no
// history entry; picking a choice inside a panel is a normal link.
(function () {
  document.querySelectorAll("[data-tabs]").forEach((box) => {
    const row = window.slaptop.toggle(box.querySelector("[role=tablist]"), {
      onSelect: (tab) => row.tabs.forEach((t) => {
        document.getElementById(t.getAttribute("aria-controls")).hidden = t !== tab;
      }),
    });
  });
})();

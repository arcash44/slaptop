// Info buttons (partials/info.html). Hover and keyboard focus already show the panel (CSS);
// this adds click/tap to pin it open (touch screens have no hover), and closes it again
// with a second click, Escape, or a click anywhere else.
(function () {
  const boxes = [...document.querySelectorAll("[data-info]")];

  function setOpen(box, open) {
    box.toggleAttribute("data-open", open);
    box.querySelector(".info__button").setAttribute("aria-expanded", String(open));
  }

  boxes.forEach((box) => {
    box.querySelector(".info__button").addEventListener("click", () => setOpen(box, !box.hasAttribute("data-open")));
  });
  document.addEventListener("click", (e) => {
    boxes.forEach((box) => { if (!box.contains(e.target)) setOpen(box, false); });
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") boxes.forEach((box) => setOpen(box, false));
  });
})();

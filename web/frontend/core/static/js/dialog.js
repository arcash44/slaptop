// Dialogs (partials/dialog.html): opens each one marked data-dialog-open-on-load when the page
// loads, and closes one from any button inside it with data-dialog-close. The browser's <dialog>
// keeps focus inside and closes on Escape.
(function () {
  document.querySelectorAll("dialog[data-dialog-open-on-load]").forEach((d) => d.showModal());

  document.addEventListener("click", (e) => {
    const closer = e.target.closest("[data-dialog-close]");
    if (closer) closer.closest("dialog").close();
  });
})();

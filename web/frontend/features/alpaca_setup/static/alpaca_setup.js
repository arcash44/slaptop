// Alpaca setup wizard (templates/alpaca_setup/_wizard.html): shows one step at a time, sends the
// keys to the API, then shows the last step, or the API's reason in the form (keys Alpaca
// refused, a typo). The dialog itself opens and closes with core js/dialog.js.
(function () {
  const root = document.querySelector("[data-alpaca-setup]");
  if (!root) return;
  const steps = [...root.querySelectorAll("[data-step]")];
  const form = root.querySelector("form");
  const error = root.querySelector("[data-error]");
  const save = form.querySelector("[type=submit]");
  const saveLabel = save.textContent;
  const TEXTS = JSON.parse(root.dataset.texts);

  function show(name) {
    steps.forEach((step) => { step.hidden = step.dataset.step !== name; });
    const current = steps.find((step) => step.dataset.step === name);
    const first = current.querySelector("input, .btn--primary");
    if (first) first.focus();
  }

  function showError(message) {
    error.textContent = message;
    error.hidden = !message;
  }

  function setSaving(saving) {
    save.disabled = saving;
    save.setAttribute("aria-busy", saving);
    save.textContent = saving ? TEXTS.saving : saveLabel;
  }

  root.addEventListener("click", (e) => {
    const go = e.target.closest("[data-step-go]");
    if (go) show(go.dataset.stepGo);
    if (e.target.closest("[data-reload]")) window.location.reload();
  });

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    showError("");
    setSaving(true);
    try {
      await window.slaptop.fetchJSON(root.dataset.api, { body: Object.fromEntries(new FormData(form)) });
      form.reset();
      show("done");
    } catch (err) {
      showError(err.message);
    } finally {
      setSaving(false);
    }
  });
})();

// Quotes (core/templates/partials/quotes.html): fills each [data-quotes="<API URL>"] with its
// quotes and a note (the last session's moves, prices may be delayed: its data-texts), then asks
// again every data-quotes-seconds while the page is in view. A failed request keeps what was
// shown, and the next one tries again.
(function () {
  const { el, format, fetchJSON } = window.slaptop;

  function quote(q) {
    const direction = q.change_pct > 0 ? "up" : q.change_pct < 0 ? "down" : "flat";
    const item = el("li", `quote quote--${direction}`);
    item.append(el("span", "quote__name", q.name),
                el("span", "quote__change", format.signedPct(q.change_pct, 2)));
    return item;
  }

  document.querySelectorAll("[data-quotes]").forEach((root) => {
    const texts = JSON.parse(root.dataset.texts);
    const list = root.querySelector("[data-quotes-list]");
    const note = root.querySelector("[data-quotes-note]");

    async function load() {
      try {
        const { data } = await fetchJSON(root.dataset.quotes);
        list.replaceChildren(...data.quotes.map(quote));
        note.textContent = [data.session === "last" && texts.last, data.delayed && texts.delayed]
          .filter(Boolean).join(" ");
        note.hidden = !note.textContent;
      } catch (e) {
        // keeps what it showed
      }
    }
    load();
    setInterval(() => { if (!document.hidden) load(); }, Number(root.dataset.quotesSeconds) * 1000);
  });
})();

// Quotes (core/templates/partials/quotes.html): fills each <ul data-quotes="<API URL>"> with its
// quotes, then asks again every data-quotes-seconds while the page is in view. A failed request
// keeps what was shown, and the next one tries again.
(function () {
  const { el, format, fetchJSON } = window.slaptop;

  function quote(q) {
    const direction = q.change_pct > 0 ? "up" : q.change_pct < 0 ? "down" : "flat";
    const item = el("li", `quote quote--${direction}`);
    item.append(el("span", "quote__name", q.name),
                el("span", "quote__change", `${format.signed(q.change_pct, 2)}%`));
    return item;
  }

  document.querySelectorAll("[data-quotes]").forEach((list) => {
    async function load() {
      try {
        list.replaceChildren(...(await fetchJSON(list.dataset.quotes)).data.quotes.map(quote));
      } catch (e) {
        // keeps what it showed
      }
    }
    load();
    setInterval(() => { if (!document.hidden) load(); }, Number(list.dataset.quotesSeconds) * 1000);
  });
})();

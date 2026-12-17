// Keep prices up to date while the market is open, and stop asking while it's closed:
//   const refresh = slaptop.refreshWhileOpen(load, 60);   // loads at once, then every 60 s
//   refresh.now();                                        // load now (e.g. another fund was picked)
// `load()` asks the server and returns its answer's data, or throws. An answer's "refresh_in"
// (seconds: the market has closed and its delayed closing prices have arrived; backend
// funds/movers_service.py) waits that long instead, until the next open; null goes back to every
// `everySeconds`. Servers and pages reuse an answer for a while (a minute or two), so a page may
// resume up to a couple of minutes after the open. A failed load tries again after
// `everySeconds`, keeping what the page shows.
// Nothing is asked while the tab is hidden; coming back to it after the next load was due (the
// laptop slept, a long wait ended) loads at once. Used by quotes.js and the funds page.
(function () {
  const MAX_TIMEOUT_MS = 2 ** 31 - 1;   // ~24.8 days: browsers run a longer setTimeout at once

  function refreshWhileOpen(load, everySeconds) {
    let due = 0;          // when the next load is due (Date.now() milliseconds)
    let timer = null;
    let loading = 0;      // loads under way

    function waitFor(ms) {
      clearTimeout(timer);
      due = Date.now() + ms;
      timer = setTimeout(tick, Math.min(ms, MAX_TIMEOUT_MS));
    }

    async function now() {
      let seconds = everySeconds;
      loading += 1;
      try {
        const data = await load();
        if (data && data.refresh_in != null) seconds = data.refresh_in;
      } catch (e) {
        // keeps what the page shows; the usual interval tries again
      } finally {
        loading -= 1;
      }
      waitFor(seconds * 1000);
    }

    // The timer fired, or the tab came back into view.
    function tick() {
      if (document.hidden || loading) return;   // hidden: coming back into view ticks again
      if (Date.now() < due) waitFor(due - Date.now());   // early: a wait longer than one timer
      else now();
    }

    document.addEventListener("visibilitychange", tick);
    now();
    return { now };
  }

  window.slaptop = Object.assign(window.slaptop || {}, { refreshWhileOpen });
})();

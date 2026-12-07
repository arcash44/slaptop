// Shared JSON fetching for every page: slaptop.fetchJSON(url, options) -> {status, data}.
// Checks the status and that the answer really is JSON (a proxy timeout sends an HTML page),
// gives up after a timeout, and turns every failure into a sentence a visitor can read
// (error.message). Feature scripts use this instead of calling fetch() themselves.
(function () {
  const TIMEOUT_MS = 30000;

  class FetchError extends Error {
    constructor(message, status) { super(message); this.name = "FetchError"; this.status = status; }
  }

  function friendly(status, detail) {
    if (detail) return detail;
    if (status === 429) return "Too many requests in a short time. Wait a moment and try again.";
    if (status === 502 || status === 503) return "A data source didn't answer. Try again in a moment.";
    if (status === 504) return "This is taking longer than usual. Try again in a minute.";
    if (status >= 500) return "Something went wrong on our side. Try again in a moment.";
    return "That request didn't work.";
  }

  async function fetchJSON(url, options = {}) {
    const timeout = options.timeout || TIMEOUT_MS;
    const signals = [AbortSignal.timeout ? AbortSignal.timeout(timeout) : null, options.signal].filter(Boolean);
    const signal = signals.length > 1 && AbortSignal.any ? AbortSignal.any(signals) : signals[0];
    let res;
    try {
      res = await fetch(url, { headers: { Accept: "application/json" }, signal });
    } catch (e) {
      if (e.name === "AbortError" && options.signal && options.signal.aborted) throw e;   // caller cancelled
      if (e.name === "TimeoutError" || e.name === "AbortError") {
        throw new FetchError("This is taking longer than usual. Try again in a minute.", 0);
      }
      throw new FetchError("Couldn't reach the server. Check your connection and try again.", 0);
    }
    const isJSON = (res.headers.get("content-type") || "").includes("application/json");
    const data = isJSON ? await res.json().catch(() => null) : null;
    if (!res.ok) {
      const detail = data && typeof data.detail === "string" ? data.detail : "";
      throw new FetchError(friendly(res.status, detail), res.status);
    }
    if (data === null) throw new FetchError(friendly(502, ""), res.status);
    return { status: res.status, data, headers: res.headers };
  }

  window.slaptop = Object.assign(window.slaptop || {}, { fetchJSON, FetchError });
})();

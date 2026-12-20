// Shared JSON fetching for every page: slaptop.fetchJSON(url, options) -> {status, data}.
// A GET by default; options.body (any value) sends it as JSON in a POST.
// Checks the status and that the answer really is JSON (a proxy timeout sends an HTML page),
// gives up after a timeout, and turns every failure into a sentence a visitor can read
// (error.message): the answer's own, or one of <body data-request-messages> (core config.py).
// Feature scripts use this instead of calling fetch() themselves.
(function () {
  const TIMEOUT_MS = 30000;
  const MESSAGES = JSON.parse(document.body.dataset.requestMessages);

  class FetchError extends Error {
    constructor(message, status) { super(message); this.name = "FetchError"; this.status = status; }
  }

  function friendly(status, detail) {
    if (detail) return detail;
    if (status === 429) return MESSAGES.busy;
    if (status === 502 || status === 503) return MESSAGES.unavailable;
    if (status === 504) return MESSAGES.slow;
    if (status >= 500) return MESSAGES.failed;
    return MESSAGES.rejected;
  }

  function request(body, signal) {
    const headers = { Accept: "application/json" };
    if (body === undefined) return { headers, signal };
    headers["Content-Type"] = "application/json";
    return { method: "POST", headers, body: JSON.stringify(body), signal };
  }

  async function fetchJSON(url, options = {}) {
    const timeout = options.timeout || TIMEOUT_MS;
    const signals = [AbortSignal.timeout ? AbortSignal.timeout(timeout) : null, options.signal].filter(Boolean);
    const signal = signals.length > 1 && AbortSignal.any ? AbortSignal.any(signals) : signals[0];
    let res;
    try {
      res = await fetch(url, request(options.body, signal));
    } catch (e) {
      if (e.name === "AbortError" && options.signal && options.signal.aborted) throw e;   // caller cancelled
      if (e.name === "TimeoutError" || e.name === "AbortError") {
        throw new FetchError(MESSAGES.slow, 0);
      }
      throw new FetchError(MESSAGES.offline, 0);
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

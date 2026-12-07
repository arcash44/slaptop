# slaptop: code review

**Date:** 2026-12-06
**Scope:** the whole repository as it stands before the first push (192 files, about 13k lines): `web/backend`, `web/frontend`, `alpaca/data_stream`, `server/`, `cloud/`, tests, and docs.
**How it was checked:** I read every non-vendored source file, ran the test suite (372 passed, 100% coverage), probed the running app offline with the fake Alpaca client, and timed symbol search against the real 13.5k-symbol cache.

---

## Verdict

**It's safe to push.** No secrets get committed (`alpaca/.env` and `.env` are ignored), the tests pass, and the five rules in AGENTS.md are enforced by tests. The architecture is good. The URL-scheme adapters, the backend → server ← cloud split, the matched backend/frontend feature trees, the single error hierarchy, and the shared algorithm contract are a strong base for AWS.

The real gaps are in **running it under load on the public web**, not in the layout:

1. A single visitor can use up the whole Alpaca rate budget and stall every other page (no request coalescing, any-float params defeat the cache, and the rate limiter sleeps while holding a global lock).
2. Long scans (up to ~70s) run inside web requests, and a gateway timeout shows up as a raw JSON parse error.
3. If a shared service fails (Redis, S3, SEC, State Street), the page fails too, even when a slightly stale copy is sitting in storage.
4. The site is missing basic production hygiene: security headers, cache headers or fingerprinted static files, a friendly 500 page, a favicon, and a Docker signal-handling fix.

There are also a few spots where newer code was layered on without updating the older parts: stale comments, two ways to raise HTTP errors, two indicator libraries, and caching done in different layers. They're small, but they're what makes it read as patched rather than designed.

Severity: **High** = fix before going live on AWS. **Medium** = fix soon, it will bite. **Low** = polish, consistency, nits.

---

## Top 10, in order

| # | Sev | Finding | Where |
|---|---|---|---|
| 1 | High | Arbitrary `ratio=` values bypass the results cache, and price bars aren't cached apart from results, so each new value is a full re-download (cheap DoS on Alpaca) | [algorithms/__init__.py:69](web/backend/features/algorithms/algorithms/__init__.py#L69), [service.py:154](web/backend/features/algorithms/service.py#L154) |
| 2 | High | No request coalescing in `ttl_cache`: N concurrent cold requests mean N identical scans | [core/cache.py:80](web/backend/core/cache.py#L80) |
| 3 | High | Rate limiter sleeps while holding a lock shared per host, so one scan blocks every stock page's quote | [_ratelimit.py:41](alpaca/data_stream/_ratelimit.py#L41) |
| 4 | High | 15–70s scans run inside HTTP requests (App Runner cuts off at 120s), and the JS can't handle a non-JSON error | [algorithms.js:94](web/frontend/features/algorithms/static/algorithms.js#L94) |
| 5 | High | Unhandled exceptions return plain-text `Internal Server Error`: no friendly page, and no JSON for the API | [main.py:76](web/backend/main.py#L76) |
| 6 | High | Cache and storage failures aren't contained: if Redis goes down, every cached page returns 500 | [core/cache.py:83](web/backend/core/cache.py#L83) |
| 7 | High | Static files have no `Cache-Control` and no fingerprinting, so a CloudFront deploy will serve stale JS/CSS | [main.py:74](web/backend/main.py#L74), [collect_static.py](cloud/scripts/collect_static.py) |
| 8 | Medium | No security headers (CSP, nosniff, frame-ancestors, Referrer-Policy, HSTS) | [main.py:49](web/backend/main.py#L49) |
| 9 | Medium | Redirect URLs built by string concatenation without URL-encoding: `?fund=SPY%26ratio%3D0.5` → `?fund=SPY&RATIO=0.5` | [algorithms/pages.py:36](web/backend/features/algorithms/pages.py#L36) |
| 10 | Medium | Docker `CMD sh -c` without `exec`: uvicorn isn't PID 1, so SIGTERM on deploy isn't forwarded and shutdown isn't graceful | [Dockerfile:41](cloud/docker/Dockerfile#L41) |

---

## 1. AWS readiness: is the architecture easy to move?

Mostly yes. The URL-scheme registry (`core/backends.py`), the `server/app.py` join point, the env-only config, and the AGENTS checklist (enforced by a test) are exactly right. The issues below are what will hurt on the day you deploy.

### High: cache and storage failures take the page down
[core/cache.py:83-88](web/backend/core/cache.py#L83): `ttl_cache` calls `backend.get()` and `backend.set()` with no error handling. With `CACHE_URL=redis://`, an ElastiCache failover or network blip raises on every cached call (quotes, charts, holdings, scans), so the whole site returns 500 while Alpaca itself is fine.
**Fix:** treat the cache as optional. Wrap `get`/`set` in `try/except`, log at warning level (rate-limited), and fall through to calling `fn`. Give `RedisCache` short `socket_timeout`/`socket_connect_timeout` values so a dead Redis fails fast instead of hanging threads.

### High: no stale fallback when an outside source fails
[funds/service.py:140-159](web/backend/features/funds/service.py#L140) and [sec_edgar.py:138-144](web/backend/sources/sec_edgar.py#L138): when the stored copy is older than `max_age`, the code re-downloads, and if the download fails, the request fails. Yesterday's SPY holdings are still in storage and would be a far better answer than a 502.
**Fix:** one helper in `core/storage.py`, something like `cached_download(key, max_age, download)`. It returns the fresh copy if there is one. Otherwise it tries to download, and if that fails it serves the stale copy, marked stale and logged. Both sources then use it. This also fixes the inconsistency in §3 (caching done in two different places).

### High: long scans inside requests
[algorithms/config.py:15-18](web/backend/features/algorithms/config.py#L15) says a cold SPTM run takes about 70s. AGENTS.md already flags this under "Before launch". The issue is real, and it combines with #1–#3 above:
- each scan holds one of the 40 threadpool threads (sync `def` routes run in Starlette's threadpool) for the whole run;
- `load_daily_bars` for 1,500 symbols × 5 years is about 190 Alpaca calls, which is the entire per-minute budget;
- App Runner's 120s request limit returns a non-JSON 504, and [algorithms.js:95](web/frontend/features/algorithms/static/algorithms.js#L95) then shows `Unexpected token '<'…` to the visitor.

**Fix, in stages:**
1. Now: cache **bars** separately from results, keyed by `(symbol, lookback)` or better by fund, so changing the algorithm or ratio reuses them. Precompute the default funds on a schedule.
2. For AWS: move scans to a background job (an EventBridge-scheduled task or a small worker) that writes results to S3 or Redis. The page then reads precomputed results. That turns a 70s request into a 50ms one, and the per-process rate-limit problem goes away.

### Medium: per-process state multiplies with `WEB_WORKERS=2`
[Dockerfile:14](cloud/docker/Dockerfile#L14): each worker has its own memory cache (half the hit rate), its own symbol list (~3 MB plus derived keys), its own warm-up call to Alpaca at startup, its own rate limiter (hence the hand-split `ALPACA_RATE_BUDGET=95`), and its own SEC pacer. That's manageable, but it's the reason the AWS checklist needs so much manual arithmetic.
**Fix:** use Redis as soon as you're on AWS, even with a single container, and keep a shared rate-limit counter in Redis (AGENTS.md already suggests this). Or run one worker per container and scale with containers.

### Medium: Dockerfile details
- [Dockerfile:41](cloud/docker/Dockerfile#L41): `CMD ["sh", "-c", "uvicorn ..."]` runs uvicorn as a child of `sh`, and `sh` doesn't forward SIGTERM. ECS/App Runner then kill the container after the grace period, which drops in-flight requests. **Fix:** `"exec uvicorn ..."`.
- `--forwarded-allow-ips='*'` is fine behind App Runner or an ALB, but would let clients spoof their IP if the container were ever exposed directly. Add a comment saying so.
- No dependency lock: every requirement is `>=`. Builds aren't reproducible, and [_ratelimit.py:92](alpaca/data_stream/_ratelimit.py#L92) monkeypatches alpaca-py's **private** `client._session`, so a minor alpaca-py release could silently disable rate limiting. **Fix:** a lock file (`uv pip compile` or `pip-tools`) used by the Dockerfile, and pin `alpaca-py` to a tested minor version.
- Local runs use **Python 3.9.6** (macOS system Python, end-of-life since Oct 2025; [server/run.sh:10](server/run.sh#L10) runs `python3 -m venv`), while the image uses **3.12**. Tests pass on 3.9 but production is 3.12, so dev and prod differ. **Fix:** require 3.12 in `run.sh` (check the version, or use `python3.12`/`uv`), and add a `.python-version` file.

### Medium: logs aren't fully JSON on CloudWatch
[server/log_setup.py:23-28](server/log_setup.py#L23) replaces the root handlers, but uvicorn's `uvicorn.access` and `uvicorn.error` loggers have their own handlers and don't propagate, so access logs stay plain text. There's also no request ID or request duration in the logs.
**Fix:** reset the uvicorn loggers' handlers in `setup_logging` (or pass `--log-config`), and add a small middleware that logs method, path, status, duration and a request ID.

### Low
- `/api/docs` and `/api/openapi.json` are public in production ([main.py:52](web/backend/main.py#L52)). Disable them when `ENVIRONMENT=production`, or keep them on deliberately.
- [cloud/aws/redis_cache.py:23](cloud/aws/redis_cache.py#L23) uses `pickle`. Anyone who can write to that Redis can run code on the server. Fine inside a private VPC, but note it in `cloud/README.md`, or switch to JSON (the cached values are already JSON-ready dicts).
- `RedisCache.clear` deletes keys one at a time inside `scan_iter`. Batch them with a pipeline or `unlink`.
- `/healthz` is a liveness check only. Consider a `/readyz` that confirms the symbol list is loaded.
- `init_db` runs in every worker at startup. That's harmless now, but once Alembic arrives, migrations belong in a deploy step rather than in app startup.

---

## 2. Professional, clean organization

The strongest part of the codebase. Docstrings say *why*, configs are easy to find, and the architecture tests keep the structure honest. Remaining issues:

### Medium: the magic config lookup fails silently
[algorithms/service.py:48-59](web/backend/features/algorithms/service.py#L48): `settings_for` reads `<PREFIX>_<FIELD>`, then `<FIELD>`, then the dataclass default. A typo such as `FIB_TOLERENCE_PCT = 1.0` is silently ignored and the default `2.0` is used. Clever, but there's no safety net.
**Fix:** a startup check (or a test) that every `FIB_*`, `TT_*`, `RSI2_*` and `PE_*` name in `config.py` corresponds to a real field, a `_CHOICES` entry, `LOOKBACK_DAYS` or `CHART_RANGE`. Fail loudly on unknown names.

### Low
- [funds/service.py:20-21](web/backend/features/funds/service.py#L20): `from . import config` comes before `from ...sources import …`, which breaks the import order every other file uses.
- [funds/service.py:104](web/backend/features/funds/service.py#L104): `next((name for key, name in config.ISSUER_SOURCES …))` reuses `name`, which is already the fund name two lines above. It works (generator scope), but it reads like a bug. Rename it to `source_name`.
- [templating.py:21](web/backend/templating.py#L21) reads settings at import time, while every other module reads them late "so tests can change them" ([backends.py:27](web/backend/core/backends.py#L27)). Pick one approach.
- [algorithms/config.py:29](web/backend/features/algorithms/config.py#L29) is a 150-character comment line. Wrap it like the rest of the file.
- `range` shadows the builtin in [stocks/api.py:33](web/backend/features/stocks/api.py#L33) and [stocks/pages.py:24](web/backend/features/stocks/pages.py#L24). Use `range_: str = Query(None, alias="range")`.
- `text.txt` ("this is text") at the root will be committed. Delete it. `web/.coverage` is a stray file too (ignored, but clutter).
- [README.md:3](README.md#L3) still describes the site as "search a ticker… see its price and chart" (no mention of funds or algorithms), and [README.md:8](README.md#L8) hard-codes `cd ~/bucket/slaptop`.
- `alpaca/data_stream/testing.py` (397 lines of fakes) ships inside the production package and image. Consider moving it to `alpaca/tests/` or a `data_stream_testing` module that's excluded from the image.

---

## 3. One product, not patches

These are the places where newer code was added without updating what was already there.

### Medium: two ways to raise an HTTP error
`core/errors.py` says routes never map errors themselves, and there's even a test, `test_routes_leave_service_errors_to_the_app`. Yet:
- [algorithms/api.py:35](web/backend/features/algorithms/api.py#L35) raises `HTTPException(422)`;
- [stocks/api.py:37](web/backend/features/stocks/api.py#L37) raises `HTTPException(400)`;
- [stocks/pages.py:44-48](web/backend/features/stocks/pages.py#L44) uses a bare `except Exception`, while [stocks/api.py:28](web/backend/features/stocks/api.py#L28) uses the `service.market_data()` wrapper for the same call.

**Fix:** add `BadRequest(ServiceError)` (status 400/422) to `core/errors.py` and use it in both APIs. Have the stock page catch `UpstreamError` from `market_data()` instead of every `Exception`.

### Medium: caching for downloaded data lives in two different layers
[sources/__init__.py:14](web/backend/sources/__init__.py#L14) says "Downloads worth keeping go through core/storage". `SecEdgar` caches **inside the source** ([sec_edgar.py:138](web/backend/sources/sec_edgar.py#L138)), while `Ssga` doesn't, and the **funds service** caches its output instead ([funds/service.py:142-158](web/backend/features/funds/service.py#L142)). A third source could reasonably follow either pattern.
**Fix:** the `cached_download` helper from §1, used the same way by every source.

### Medium: two indicator libraries
`alpaca/data_stream/analysis.py` (235 lines, pandas: `sma`, `rsi`, `macd`…) and `features/algorithms/algorithms/indicators.py` (TA-Lib: `sma`, `rsi`…) both compute RSI and moving averages, with different implementations that may give different results. The web app only uses about 10 functions from `data_stream`; `analysis`, `live` and `events` are unused by the site.
**Fix:** pick one. Either make `data_stream.analysis` a thin wrapper over the same TA-Lib calls, or say plainly in `data_stream/__init__.py` that `analysis` is for notebooks and scripts and the site uses `indicators.py`.

### Low: comments and copy that no longer match the code
- [funds/config.py:28](web/backend/features/funds/config.py#L28) and [algorithms/config.py:30](web/backend/features/algorithms/config.py#L30) mention `ISSUER_PROVIDERS`. The setting is called `ISSUER_SOURCES`.
- [_notices.html:12](web/frontend/features/algorithms/templates/algorithms/_notices.html#L12) hard-codes "SPDR funds (SPY, DIA, XLK, ...) work today." This should come from `funds.supported_issuers()`, the way [funds/service.py:154](web/backend/features/funds/service.py#L154) builds the same message. Otherwise adding iShares leaves this text wrong.
- [base.html:45](web/frontend/core/templates/base.html#L45) hard-codes the footer's data notice, which duplicates `credits/config.py` (`DATA`, `DISCLAIMER`). Move it to settings or to the credits config.
- The home page's example tickers are hard-coded in [home.html:24-28](web/frontend/core/templates/home.html#L24). Every other piece of page copy lives in a `config.py`.

### Low: URLs written in more than one place
- The JS hard-codes API paths: [funds.js:79](web/frontend/features/funds/static/funds.js#L79) (`/api/v1/funds/…`) and [stock-chart.js:137](web/frontend/features/stocks/static/stock-chart.js#L137) (`/api/v1/stocks/…`). Algorithms does it properly: the server renders `data-api` ([page.html:38](web/frontend/features/algorithms/templates/algorithms/page.html#L38)). Use the algorithms pattern everywhere, so `API_PREFIX` lives in one place.
- Page paths such as `/stock/` are written in Python, Jinja and JS (`algorithms.js:44`, `funds.js:120`). That's acceptable for now. Down the line, a `url_for`-style helper exposed to templates would keep them in one place.

### Low: inline `style=` exceptions
[tile.html:5](web/frontend/core/templates/partials/tile.html#L5), [funds.html:13](web/frontend/features/funds/templates/funds/funds.html#L13) and [_run_on.html:9](web/frontend/features/algorithms/templates/algorithms/_run_on.html#L9) set CSS variables inline. The architecture test allows these, but AGENTS.md says "no inline styles", and they block a strict CSP (`style-src` without `'unsafe-inline'`). Either update AGENTS.md to say data-driven CSS variables are allowed, or move them to `data-*` attributes plus a small script or attribute selectors (e.g. `.tile[data-accent="funds"]`).

---

## 4. Navigation safety

What's already right: no open redirects (every redirect target starts with a fixed path prefix), Jinja autoescaping, `textContent` everywhere in the JS, `rel="noopener"` on external links, canonical redirects, and correct `pushState`/`popstate` handling.

### Medium: redirect URLs aren't URL-encoded
[algorithms/pages.py:36-39](web/backend/features/algorithms/pages.py#L36) (`_query`), [:62-63](web/backend/features/algorithms/pages.py#L62) (`_as_typed`) and [funds/pages.py:46](web/backend/features/funds/pages.py#L46) paste user input straight into `Location`. Verified:

```
/algorithms?fund=SPY%26ratio%3D0.5  ->  307  /algorithms/pe_ratio?fund=SPY&RATIO=0.5
/algorithms?fund=x%23y              ->  307  /algorithms/pe_ratio?fund=X#Y
/funds?fund=abc%3Fq%3D1             ->  303  /funds/ABC?Q=1
```

This isn't exploitable today (the paths are fixed), but it lets visitors inject parameters into canonical URLs. **Fix:** build every query with `urllib.parse.urlencode`, quote path segments with `quote(symbol, safe="")`, and validate tickers against `^[A-Z0-9.\-]{1,10}$` before redirecting, returning the friendly 404 when they don't match.

### Medium: no security headers
Response headers today are only `content-type`, `content-length`, `vary` and `content-encoding`.
**Fix:** one small middleware in `main.py`:
- `Content-Security-Policy: default-src 'self'; img-src 'self' https://financialmodelingprep.com data:; script-src 'self' 'sha256-<theme-snippet>'; style-src 'self' 'unsafe-inline'` (tighten `style-src` once the inline vars are gone);
- `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, `frame-ancestors 'none'`;
- `Strict-Transport-Security` when `ENVIRONMENT=production`.

### Medium: unhandled exceptions bypass the friendly error page
Verified: a route that raises `RuntimeError` returns `500 text/plain "Internal Server Error"`, for both browsers and `/api/`.
**Fix:** add `@app.exception_handler(Exception)` in [main.py](web/backend/main.py#L76). It should log the traceback and return `_error_response(request, 500, "Something went wrong.")`. Don't show the exception text.

### Low
- Redirect chains: `/stock/aapl?range=1M` → `/stock/aapl?range=1m` → `/stock/AAPL?range=1m` (two hops). [stocks/pages.py:27-31](web/backend/features/stocks/pages.py#L27) should resolve the company first and redirect once to the fully canonical URL.
- In-site links that redirect: [fund.html:11](web/frontend/features/funds/templates/funds/fund.html#L11) and [stock.html:14](web/frontend/features/stocks/templates/stocks/stock.html#L14) link to `/algorithms?fund=X`, which always 307-redirects. AGENTS.md says links should match where search lands, so link to the canonical `/algorithms/<default>?fund=X` (expose a helper to templates).
- [algorithms/pages.py:92](web/backend/features/algorithms/pages.py#L92): `service.resolve_fund(config.DEFAULT_FUND).symbol` raises `AttributeError` (a 500) if the symbol list didn't load or the default fund is missing. Guard it and show the notice instead.
- [algorithms/service.py:177](web/backend/features/algorithms/service.py#L177): if `EARNINGS_SOURCE` names a missing source, `source.bulk_facts` crashes with `AttributeError`. Raise `Unavailable` instead, the way the funds service handles a missing source.
- [base.html:9](web/frontend/core/templates/base.html#L9): `localStorage.getItem` throws when storage is blocked (some privacy modes or embedded contexts). Wrap it in `try/catch` (and in `theme.js` too).
- When accounts arrive, add CSRF protection for POST forms and `Secure; HttpOnly; SameSite=Lax` session cookies. Note it now in `features/accounts/`'s plan.

---

## 5. Data calls and APIs

Already right: one client per outside service, Alpaca isolated in `data_stream`, the SEC client is paced and identified, batched bar requests, and an architecture test that keeps HTTP calls in `sources/`.

### High: the parameter space defeats the cache
`Param.parse` accepts **any float strictly between 0 and 1** ([algorithms/__init__.py:69-77](web/backend/features/algorithms/algorithms/__init__.py#L69)). `run()` is cached per exact params, and `load_daily_bars` isn't cached at all ([service.py:154](web/backend/features/algorithms/service.py#L154)). So `?fund=SPTM&ratio=0.6181`, `0.6182`, … each trigger a full ~190-call Alpaca download. One script can use up the whole per-minute budget indefinitely, and every visitor gets stalled stock pages.
**Fix (all three):**
1. accept only values in `<PREFIX>_<NAME>_CHOICES` (the buttons already define them), and 422 anything else;
2. cache bars per fund and lookback, separately from algorithm settings, so changing the algorithm or ratio costs no Alpaca calls;
3. on AWS, put a per-IP rate limit on `/api/v1/algorithms/*` (WAF or a small middleware).

### High: no request coalescing
[core/cache.py:80-89](web/backend/core/cache.py#L80): on a miss, every concurrent caller runs `fn`. Two people opening the SPTM scan at the same moment means two 70s scans and double the Alpaca spend. Holdings and SEC downloads have the same problem.
**Fix:** a per-key lock (a `threading.Lock` per key locally; a short `SET NX` lock in Redis) so later callers wait for the first one's result.

### High: the rate limiter blocks everyone while it waits
[_ratelimit.py:41-57](alpaca/data_stream/_ratelimit.py#L41): `before_call` calls `time.sleep(wait)` **while holding `self._lock`**, and there's one limiter per host. The bars from a scan and the quote for `/stock/AAPL` both go to `data.alpaca.markets`, so a stock page queues behind the whole scan. Retries also sleep up to 20s per attempt ([:106](alpaca/data_stream/_ratelimit.py#L106)) inside a request.
**Fix:** compute the wait under the lock, reserve a slot, release the lock, then sleep. Longer term, give interactive calls priority over bulk scans (separate budgets, e.g. 150 for scans and 45 for pages), and cap total retry time below the request timeout.

### Medium: the in-memory symbol list never expires
[symbols.py:120-121](alpaca/data_stream/symbols.py#L120) returns the in-memory list whenever one is loaded, so the 24h `CACHE_MAX_AGE_SECONDS` only applies at process start. A container that runs for weeks never sees new IPOs or ticker changes.
**Fix:** record the load time and reload when it's older than the max age (or refresh on a background timer).

### Medium: autocomplete costs about 65ms of CPU per keystroke
Measured on the real 13,523-symbol list: `search_symbols("apple")` takes 68ms, and typo queries hit the `SequenceMatcher` fallback over every asset. The work holds the GIL, so a few concurrent typists can saturate a worker. Nothing is cached, and `is_fund` runs its regex over all 13k assets on every fund search ([symbols.py:218](alpaca/data_stream/symbols.py#L218)).
**Fix:** wrap `core.search.suggest` and `funds.search_funds` in `@ttl_cache(seconds=300)`, since queries repeat heavily. Precompute `_is_fund` and `_leveraged` in `load_assets`. If you need more, add a prefix index (dict of first 1–3 chars → candidates) before falling back to fuzzy matching.

### Medium: no shared HTTP session for outside sources
[ssga.py:26](web/backend/sources/ssga.py#L26) and [sec_edgar.py:157](web/backend/sources/sec_edgar.py#L157) each call `requests.get` directly: a new TLS connection per request (about 30 SEC frame calls per run), no retries, and separate User-Agent handling.
**Fix:** `sources/http.py` with one `requests.Session` per source (connection pooling, `urllib3.Retry` on 5xx and connection errors with backoff, a default timeout and a User-Agent). Every source uses it.

### Medium: P/E can be off by a split ratio (plausible, worth checking)
EPS comes from SEC filings as reported. If a company splits **after** its latest filed period ends, today's (post-split) price is divided by pre-split EPS until the next 10-Q, which makes P/E wrong by the split ratio (e.g. ×10 for NVDA in June 2024). The "ytd" method can also mix figures from before and after a restatement.
**Fix:** adjust EPS using splits from `data_stream.get_splits` (already in the data layer) for splits after `period_end`, or flag those companies as `stale_earnings`. Add a test.

### Low
- [algorithms/service.py:178](web/backend/features/algorithms/service.py#L178) uses `date.today()`, which is the server's time zone (UTC on AWS), not New York. Use the market zone consistently, as `stocks/service.py` does. `generated_at` ([stocks/service.py:232](web/backend/features/stocks/service.py#L232)) is also server-local.
- `BackendRegistry.get()` takes a lock on **every** cache access ([backends.py:42](web/backend/core/backends.py#L42)). Use double-checked locking: return `self._instance` if it's set, and only lock while building it.
- `MemoryBackend.set` sorts the whole dict under the lock when it's full ([cache.py:45](web/backend/core/cache.py#L45)). Fine at 4k items; just noting it.
- The P/E staleness rule uses the price date in `pe_ratio.check` but `today` in `service.load_earnings.current`. These are two slightly different definitions of "current".

---

## 6. Performance on the web, and looking professionally made

What's already right: the theme is fully tokenized (verified: no raw colors or sizes outside `themes/`), dark mode, `prefers-reduced-motion`, ARIA tabs, comboboxes and listboxes, a data-table alternative to the chart, gzip, lazy-loaded logos, and fallback states for empty, loading and error.

### High: static assets aren't cacheable
Static responses send `ETag`/`Last-Modified` but **no `Cache-Control`**, so browsers revalidate every file on every page view. The core layout loads **14 CSS files** ([core_styles.html:5](web/frontend/core/templates/partials/core_styles.html#L5)) plus 4 core JS files, plus the feature's own files (6 on algorithms pages), plus a 164 KB chart library.
On CloudFront it gets worse: `collect_static.py` keeps file names unchanged, so after a deploy CloudFront and browsers keep serving the **old** JS against the new HTML until the cache expires or is invalidated.
**Fix:**
1. fingerprint at collect time (`base.3f9a1c.css`) plus a manifest that `static_url` uses in templates, then serve with `Cache-Control: public, max-age=31536000, immutable`;
2. until then, at least append `?v=<git sha or build time>` to every asset URL;
3. combine the core CSS into one file at collect time (or `@import` it in a single entry file for local dev).

### Medium: error handling in the JS
[algorithms.js:94-96](web/frontend/features/algorithms/static/algorithms.js#L94), [funds.js:80-81](web/frontend/features/funds/static/funds.js#L80) and [stock-chart.js:138](web/frontend/features/stocks/static/stock-chart.js#L138) call `res.json()` before checking the content type. A proxy timeout or HTML error page shows `Unexpected token '<' …`.
**Fix:** a shared `fetchJSON(url)` in core JS that checks `res.ok` and the content type, applies a timeout (`AbortSignal.timeout`), and maps failures to readable messages ("This is taking longer than usual…" or "Couldn't reach the server"). For long scans, show elapsed time on the spinner.

### Medium: missing site basics
Verified: `/favicon.ico` and `/robots.txt` return the **full HTML 404 page** (every browser asks for the favicon). There's no `<meta name="description">`, no Open Graph or Twitter tags (shared links have no preview), no `<link rel="canonical">`, and no `theme-color`.
**Fix:** add a favicon (SVG plus `apple-touch-icon`), a `robots.txt`, and per-page `{% block description %}` and canonical tags in [base.html](web/frontend/core/templates/base.html). Page titles are already good.

### Low
- The chart library is loaded with `defer` on every stock page (164 KB). It's fine, but preload it, or check you're on the latest 4.x (v5 is smaller and tree-shakable if you ever bundle).
- Breakpoints are inconsistent: 640px in most places, 720px in [algorithms.css:87](web/frontend/features/algorithms/static/algorithms.css#L87). Custom properties can't be used in media queries, so document the breakpoints in a comment at the top of the theme.
- The dark palette is duplicated in two blocks of [default.css](web/frontend/core/static/css/themes/default.css) (`@media (prefers-color-scheme: dark)` and `[data-theme="dark"]`). Editing one and forgetting the other is likely. Consider CSS `light-dark()` (Baseline 2024), or a test that checks the two blocks match.
- `search.js` re-renders stale results on focus ([search.js:92](web/frontend/core/static/js/search.js#L92)) even when the input text has changed. Re-render only if `input.value.trim()` still matches the query those results came from.
- The theme toggle uses a `◐` glyph, which renders differently across fonts and platforms. An inline SVG icon (themed with `currentColor`) looks more polished.

---

## Strengths worth keeping

- **Architecture rules enforced as tests** (import directions, no styling outside themes, config in `config.py`, services as the only data callers, every env setting on the AWS checklist). This is rare and valuable. Keep adding to it.
- **URL-scheme backends**: moving to AWS really is a configuration change for cache, storage, DB and static files.
- **The algorithm contract** (`LAYOUT`/`GROUPS`/`NEEDS`/`Settings`/`Report`) with one route, one service function, and one page for every algorithm. The algorithms are pure functions with no I/O, and tested with made-up bars.
- **One error hierarchy** that maps to JSON for the API and HTML for browsers.
- **The offline fake Alpaca**: the full suite runs in ~7s with no network.
- **Docstrings that explain intent**, and config files that read like documentation.
- **Accessibility**: real ARIA patterns, keyboard support, and a tabular alternative to the chart.

---

## Suggested order of work

**Before going live on AWS**
1. Restrict `Param` values to `_CHOICES`; cache bars separately from results. (§5)
2. Per-key request coalescing in `ttl_cache`; fail-open cache. (§1, §5)
3. Rate limiter: don't sleep while holding the lock; give interactive calls priority. (§5)
4. Catch-all 500 handler; shared `fetchJSON` in the frontend. (§4, §6)
5. `exec` in the Docker CMD; lock file; pin alpaca-py; Python 3.12 locally. (§1)
6. Security-headers middleware. (§4)
7. Static fingerprinting plus `Cache-Control`. (§6)
8. Stale-on-error `cached_download` helper used by both sources. (§1, §3)

**Soon after**
9. Background job for scans with precomputed results. (§1)
10. URL-encode redirects and validate tickers. (§4)
11. `BadRequest` error class; remove `HTTPException` from routes. (§3)
12. Symbol list refresh; cache search suggestions. (§5)
13. Shared HTTP session with retries for sources. (§5)
14. Favicon, robots, meta and OG tags; JSON access logs with request IDs. (§1, §6)

**Polish**
15. Stale comments (`ISSUER_PROVIDERS`), hard-coded copy (SPDR notice, footer, home examples), README, `text.txt`. (§2, §3)
16. Choose one indicator implementation; move `testing.py` out of the shipped package. (§2, §3)
17. Validate algorithm config names at startup. (§2)
18. P/E split adjustment and test. (§5)

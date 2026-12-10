# slaptop: code review of the `algorithm-improve` branch

**Date:** 2026-12-09
**Branch goal:** refactor the backend around service classes, for readability and for clean
boundaries between features.
**Scope:** every changed or new file on the branch (79 files: about 2,700 lines added and 2,800
removed), plus the unchanged code it depends on (`server/`, `cloud/`, the Dockerfile).
**How it was checked:** I read all of `web/backend`, the frontend JS and the main templates, and
the test fixtures. I ran the suite (554 passed, 1 skipped, coverage 100%). Then I compared the
code with each rule in `AGENTS.md`, especially the new "How we write code" section.

Severity: **High** = fix before going live on AWS or adding more features. **Medium** = fix soon;
it will cause problems as the site grows. **Low** = cleanup and consistency.

---

## Verdict

The refactor works. The backend now has a recognizable pattern: each feature has a service
class with one shared instance, its dependencies are passed into the constructor, URLs come from
`core/navigation`, market time from `core/clock`, and Alpaca goes through `sources/market.py`. The
algorithms feature is the best example. Its tests build services from fakes, and its six
`<topic>_service.py` files each do one job.

The problems are mostly about consistency:

1. **The new rules are applied unevenly.** Algorithms follows them closely. Stocks and funds
   only partly do: their routes still hold logic, they still have pass-through methods, and
   their tests still patch module globals. Several services read `config` when the module is
   imported, which the new rules forbid.
2. **Some settings are defined twice.** Each algorithm's `Settings`/`Report` dataclass repeats
   the defaults that `config.py` already sets. So "where do I change this?" has two answers, and
   they can drift apart.
3. **The cache and dependency injection don't fit together.** `@ttl_cache` on a method ignores
   `self`, so two instances of a service built with different dependencies share one cache entry.
   This is invisible today because there is only one instance of each service, but it will hurt as
   soon as tests or features build their own instances.
4. **Scale gaps.** Background jobs live in one process while the cache and storage are shared, so
   polling across several AWS copies starts duplicate jobs. Blocking waits run in the request
   thread pool. The per-visitor limit can be bypassed with a forged `X-Forwarded-For` header.

None of these is a design flaw. They are leftovers of a refactor that was mostly finished, and
each one is easy to fix.

---

## Scorecard against AGENTS.md

| Rule | Status | Notes |
|---|---|---|
| Goal 1: localhost and AWS | ✅ | Unchanged; `./run.sh` works, URL-scheme adapters intact |
| Goal 2: separate trees, `core/` + `features/<name>/`, `config.py` / `service.py` | ✅ mostly | Mirrors hold. Two settings are defined in two places (findings M1, L9) |
| Goal 3: styling only in theme CSS | ✅ | Tests enforce it; nothing new found |
| Goal 4: one DB entry point, tables in a feature's `models.py` | ✅ | `algorithm_ratings` is done right. `core/db.py` comments mention a feature (L7) |
| Goal 5: server/cloud isolated | ✅ | Unchanged |
| Code 1: service classes with injected dependencies | ⚠️ | `RatingService` has no state (H1); config is read at import (H2); some methods only forward (M2) |
| Code 1: thin routes | ⚠️ | Stocks, funds and algorithms pages still branch and catch errors (M3, M4) |
| Code 1: shared code never copied | ⚠️ | Search fallback is duplicated (M5); so is the local rate-limit fallback (M8) |
| Code 2: replace, don't patch | ⚠️ | Stale docstring (L1); test-only methods kept in production code (L3) |
| Code 3: one file, one job | ✅ mostly | `Run` lives in `service.py`, so `view_service` imports the whole run machinery (M6) |
| Code 4: readability | ✅ | Docstrings are clear and say why. A few clever spots (L5) |
| Code 5: remove unnecessary code | ⚠️ | Dead setting, pass-throughs, double cleaning, duplicated docs (Low section) |
| Tests: fakes, not patched globals | ⚠️ | Algorithms tests: yes. Funds and stocks tests: no (T1) |

---

## High

### H1. `RatingService` is a class with no state or dependencies
[rating_service.py:17-39](web/backend/features/algorithms/rating_service.py#L17-L39)

It has no `__init__`. It calls the `db` and `clock` modules directly, so a test can't hand it a
fake database. That breaks two rules at once: "never a class with no state or dependencies just
to have a class", and "a service takes what it depends on as constructor arguments". It's also
the one service in the feature that tests can't build from fakes.

**Fix:** give it its dependency, `def __init__(self, session=db.session)`, and use
`self.session()`. That's one line, and then it's a real service. Also, `save(self, run, ...)`
has no type on `run` to avoid a circular import; M6 removes the reason.

### H2. Services read `config` at import time, against the new rule
The rule says: "Services read `config` when called, never copying values in `__init__`." These
read it once, when the module is imported:

| Where | What |
|---|---|
| [price_service.py:53-55](web/backend/features/algorithms/price_service.py#L53-L55) | `max_age` and `max_symbols` copied in `__init__` |
| [service.py:92](web/backend/features/algorithms/service.py#L92) | `@ttl_cache(seconds=config.RESULTS_MEMORY_SECONDS, wait=config.RUN_TIMEOUT_SECONDS)` |
| [input_service.py:81](web/backend/features/algorithms/input_service.py#L81) | `@ttl_cache(seconds=config.SPLITS_REFRESH_HOURS * 3600)` |
| [stocks/service.py:62, 88, 99, 172](web/backend/features/stocks/service.py#L62) | four `@ttl_cache(seconds=config.…)` |
| [funds/service.py:100-101, 122](web/backend/features/funds/service.py#L100-L101) | `@ttl_cache(seconds=config.…)`, and a default argument `limit=config.SEARCH_SUGGESTIONS` |

Effects: the injected `cfg` is ignored for these values, so a test service built with
`copy_config(...)` still uses the module's TTLs. Editing them takes a restart, not just a reload.
And the code says one thing (`self.cfg`) while doing another (`config`).

**Fix:** `ttl_cache` already accepts a callable for `seconds`. Use the lambda form for every
decorator listed (`@ttl_cache(seconds=lambda: config.QUOTE_CACHE_SECONDS)`); `wait` needs the same
treatment. For `PriceService`, read `self.cfg.BARS_CACHE_SECONDS` inside `_missing` / `_keep` and
take `cfg=config` like the other services. For `funds.search`, use `limit=None` → `limit or
self.cfg.SEARCH_SUGGESTIONS`. Add a test to `test_architecture.py` that fails on
`ttl_cache(seconds=config.` so this can't come back.

### H3. The cache key ignores `self`, which works against dependency injection
[core/cache.py:12-16](web/backend/core/cache.py#L12-L16), [cache.py:205-212](web/backend/core/cache.py#L205-L212),
pinned by [test_infrastructure.py:164](web/tests/test_infrastructure.py#L164)

This is deliberate: server copies must compute the same key, and the instance's memory address
would differ. But it means `FundsService(market=fake).holdings("SPY")` and
`funds.holdings("SPY")` share one entry. Today only `conftest`'s cache reset between tests
prevents wrong answers. As soon as a feature builds a second, differently configured instance
(a second market-data plan, a per-account service in `features/accounts/`), it will silently
get the other instance's cached results.

**Fix:** keep keys stable across copies, but let a service name its own cache scope. For
example, read an optional `cache_prefix` attribute from the instance (default: the class's
qualified name, as today). A test or second instance then sets
`cache_prefix="funds-test"`. That's a small change in `wrapper`; update the docstring and the
test that pins today's behavior.

### H4. The per-visitor limit can be bypassed with a forged header (existing code, now relied on)
[Dockerfile CMD](cloud/docker/Dockerfile), [core/throttle.py:26-28](web/backend/core/throttle.py#L26-L28)

uvicorn runs with `--forwarded-allow-ips='*'`. With that setting, uvicorn 0.55 takes the
**leftmost** `X-Forwarded-For` entry as the client (I checked
`_TrustedHosts.get_trusted_client_address`). The client chooses that value, and the ALB and
App Runner append to it rather than replace it. So a script that sends a new random
`X-Forwarded-For` on every request gets a fresh `NEW_RUNS_PER_MINUTE` budget each time. That's
the exact abuse the limit exists to stop, and on this branch the shared Alpaca budget depends on it.

**Fix:** set `--forwarded-allow-ips` to the load balancer's subnet (the VPC CIDR) on ECS. Then
uvicorn walks the list from the right and stops at the first untrusted host. Behind App Runner,
read the right-most entry yourself in `client_ip()`. Add this to the "Moving to AWS" checklist.

---

## Medium

### M1. Each algorithm setting has two defaults: one in its dataclass, one in `config.py`
[fibonacci.py:153-185](web/backend/features/algorithms/algorithms/fibonacci.py#L153-L185) vs
[config.py:99-149](web/backend/features/algorithms/config.py#L99-L149); the same in
[rsi2_pullback.py:37-41](web/backend/features/algorithms/algorithms/rsi2_pullback.py#L37-L41),
[trend_template.py:51-55](web/backend/features/algorithms/algorithms/trend_template.py#L51-L55),
[pe_ratio.py:45](web/backend/features/algorithms/algorithms/pe_ratio.py#L45) (`200`, also `EARNINGS_MAX_AGE_DAYS`),
[screen.py:35](web/backend/features/algorithms/algorithms/screen.py#L35) (`10`, also `CLOSEST_COUNT`)

About 30 values are written twice. `catalog.settings()` falls back to the dataclass default
when config doesn't define one, so deleting a line from `config.py` silently changes behavior
instead of failing. That works against goal 2 ("configurables easy to find") and code rule 5.

**Fix:** pick one source. The cleanest is to keep defaults in the dataclasses (pure logic stays
self-contained and testable). `config.py` then lists only what this site *changes*, or
everything with the dataclass fields made required (no defaults). If you choose the second,
`catalog.check()` already reports a missing name; extend it to require every field. Either way
there's one place per value.

### M2. Pass-through methods ("never a method that only forwards to another service")
- [stocks/service.py:54-59](web/backend/features/stocks/service.py#L54-L59):
  `StocksService.company` and `.require` only call `self.market.company` /
  `.require_company`. Routes can call `market` themselves, or (better) a page method can do the
  lookup (see M3).
- [core/search.py:65-67](web/backend/core/search.py#L65-L67): `best_symbol()` is just
  `ds.resolve_symbol`.
- [sources/sec_edgar.py:146-147](web/backend/sources/sec_edgar.py#L146-L147): `_cached` is
  `cached_download(...).value`. It also **drops the `stale` flag**, so a P/E page built on
  week-old SEC data never says so, unlike holdings and results. Either pass `stale` through to the
  run's result, or call `cached_download` directly and document that earnings staleness isn't shown.
- [sources/market.py:66-68, 92-95](web/backend/sources/market.py#L66-L68): `search_funds` and
  `bulk` only forward. They're tolerable here, because `market.py` is meant to be the only door to
  `data_stream`. But then make it truly the only door (M7).

### M3. Routes still contain logic (stocks, funds, algorithms pages)
- [stocks/pages.py:31-50](web/backend/features/stocks/pages.py#L31-L50): a search fallback, a
  canonical redirect, and a `try/except UpstreamError` around a service call. The last one
  contradicts the rule in [core/errors.py:3-5](web/backend/core/errors.py#L3-L5) ("no try/except
  around a service call").
- [funds/pages.py:33-52](web/backend/features/funds/pages.py#L33-L52): four branches choosing
  between default, unknown, redirect and render.
- [algorithms/pages.py:85-105](web/backend/features/algorithms/pages.py#L85-L105): five
  branches. Algorithms already has `ViewService` for exactly this, but the decision tree stayed in
  the route.

**Fix:** follow the pattern algorithms started. Each page route asks its service for a
`Page` result, either "redirect to X" or "render template T with context C", and only acts on it.
For stocks, `stocks.page(symbol, range)` would catch the quote failure itself and return
`quote=None, error=...`. That removes the `try/except` from the route and makes the degraded case
a tested service behavior.

### M4. The algorithms API route coordinates jobs, the visitor limit and the cache
[algorithms/api.py:43-49](web/backend/features/algorithms/api.py#L43-L49)

`peek` → `jobs.submit` → `before_start=new_runs.check(client_ip(...))` is the rule for running
an algorithm, and it lives in the route. If another feature ever starts long jobs, it will copy
this block. **Fix:** `runs.answer(run, client)` in `RunService`, with `new_runs` as an injected
dependency. That also lets the tests stop patching `api.new_runs` and reaching into
`new_runs._hits` ([conftest.py:45](web/tests/conftest.py#L45)).

### M5. The "search, else back to home" fallback is written twice
[core/pages.py:30-35](web/backend/core/pages.py#L30-L35) and
[stocks/pages.py:31-37](web/backend/features/stocks/pages.py#L31-L37) both resolve a search,
redirect on a match, and otherwise render `home.html` with the result. They already differ
slightly (status 404 in one, 200 in the other). **Fix:** have `/stock/<not-a-ticker>` redirect to
`/search?q=…` (one more redirect, same result). Or put one `search_or_home(request, text)`
in `core/pages.py` and call it from both routes.

### M6. `Run` lives in `service.py`, so everything imports everything
[view_service.py:18](web/backend/features/algorithms/view_service.py#L18) imports `Run` from
`service.py`, which imports every other algorithms service. `rating_service.save(run, …)` leaves
`run` untyped to avoid a cycle. **Fix:** move `Run` (a plain frozen dataclass, like `Target`) into
its own `run.py`, or into `target_service.py` next to `Target`. Then `view_service` and
`rating_service` import a small value type, not the runner.

### M7. `data_stream` is imported outside the one door
[sources/market.py:1-3](web/backend/sources/market.py#L1-L3) says it's "the only door from
features to data_stream". But [core/search.py:20](web/backend/core/search.py#L20) and
[core/budget.py:30](web/backend/core/budget.py#L30) import `data_stream` directly. Core is allowed
to, but then the symbol list has two entry points (`search` and `market.company`), and
`search.warm_up/ready` touch `ds.symbols` internals. **Fix:** have `search` use `market` (add
`market.search_symbols` / `market.resolve_symbol` there, replacing `best_symbol`). Then
`test_architecture` can assert that only `sources/market.py` and `core/budget.py` (rate-limit
wiring) import `data_stream`.

### M8. The "shared budget, else count locally" fallback is written three times
[core/throttle.py:40-57](web/backend/core/throttle.py#L40-L57),
[sources/sec_edgar.py:172-187](web/backend/sources/sec_edgar.py#L172-L187), and the Alpaca limiter in
`data_stream`. Each caller asks `budget.reserve()`, and when it gets `None`, runs its own
local counter. **Fix:** put the local fallback in `core/budget.py` itself (an in-process sliding
window per key), so `reserve()` always returns a wait and callers have one line. Related:
`budget.py` calls the private `cache._safe` and `cache._warn`
([budget.py:49, 59, 68](web/backend/core/budget.py#L49)). Make those public in `cache.py`, or
give `budget` its own fail-open helper.

### M9. The visitor limit counts results that are already finished
[algorithms/api.py:44-49](web/backend/features/algorithms/api.py#L44-L49)

`runs.peek()` only checks the 60-second memory cache (`RESULTS_MEMORY_SECONDS`). After that, a
finished result still in storage (15 minutes) goes through `jobs.submit` →
`before_start` → `new_runs.check`. A visitor reloading a page they've seen is charged a "new run",
contrary to the docstring ("finished results are free"). The same happens on every server copy
that hasn't seen the run. **Fix:** make the check "is it in storage and fresh?" (a
`storage.read_text(key, max_age)` probe) instead of the memory cache, or charge the limit only
inside `_compute`.

---

## Low (cleanup)

| # | What | Where | Fix |
|---|---|---|---|
| L1 | Stale docstring: "A run on one stock always shows it, whether it fits the pattern or not." `rank()` drops ineligible stocks, and `test_one_stock_that_doesnt_fit_is_counted_like_any_other` checks the opposite | [fibonacci.py:72-73](web/backend/features/algorithms/algorithms/fibonacci.py#L72-L73) | Delete the sentence |
| L2 | Dead setting `core_templates_dir`; `templating.py` says the folder is *not* a setting. Only a test uses it | [settings.py:62](web/backend/settings.py#L62) | Delete; point the test at `FRONTEND_DIR / "core" / "templates"` |
| L3 | Test-only API in production code: `PriceService.clear()`, `BackendRegistry.factories`. Tests also reach into `_registry` and `new_runs._hits` | [price_service.py:82](web/backend/features/algorithms/price_service.py#L82), [backends.py:36](web/backend/core/backends.py#L36) | Tests build a fresh `PriceService()` / registry instead |
| L4 | `trend_template` cleans every stock's bars twice (`check_watchlist`, then `check`) | [trend_template.py:69, 103](web/backend/features/algorithms/algorithms/trend_template.py#L69) | Clean once in `check_watchlist`; have `check` take clean bars (or follow README next step 1) |
| L5 | Exceptions built only for their message: `str(UnknownSymbol(...))` | [funds/pages.py:29](web/backend/features/funds/pages.py#L29), [algorithms/pages.py:99](web/backend/features/algorithms/pages.py#L99) | A `unknown_symbol_message(symbol, kind)` function in `errors.py`, used by the exception too |
| L6 | `RatingService.KEY` repeats the table's `UniqueConstraint` columns | [rating_service.py:14](web/backend/features/algorithms/rating_service.py#L14), [models.py:33](web/backend/features/algorithms/models.py#L33) | Define it once on the model (`AlgorithmRating.KEY`) and use it in both |
| L7 | `core/db.py` names a feature ("Used by: algorithms"), and `upsert`'s docstring does the arithmetic for one table's row count | [db.py:2, 102-104](web/backend/core/db.py#L2) | Core shouldn't know its callers. Say "chunk above N rows" generally, or add chunking (see S6) |
| L8 | `core/jobs.py` imports `fastapi.JSONResponse` (an HTTP reply in an infrastructure module) and `db.init_db` (startup duty) | [jobs.py:25-27, 99-131](web/backend/core/jobs.py#L25-L27) | Move `answer()` to the route side (or `RunService`, M4). Move `run_scheduled`'s `init_db` call into `server/warm.py` |
| L9 | The same fund buttons and labels in two configs (`FUNDS` and `SCAN_FUNDS`: "S&P 500", "Dow Jones", ...) | [funds/config.py:30-38](web/backend/features/funds/config.py#L30-L38), [algorithms/config.py:35-57](web/backend/features/algorithms/config.py#L35-L57) | Funds owns fund labels (`FUND_LABELS`); algorithms lists symbols and groups only, and asks `funds` for labels |
| L10 | Method citations written twice: credits `METHODS` and algorithms `METHOD_SOURCES` | [credits/config.py:102-115](web/backend/features/credits/config.py#L102-L115), [algorithms/config.py:219-246](web/backend/features/algorithms/config.py#L219-L246) | Credits reads them from `views`/`catalog` (feature-to-feature through a service), or drops its copy and links to each algorithm page |
| L11 | The algorithm contract and "Adding an algorithm" steps are written in both `README.md` and `algorithms/__init__.py` | [README.md](web/backend/features/algorithms/algorithms/README.md), [__init__.py:1-53](web/backend/features/algorithms/algorithms/__init__.py#L1-L53) | Keep one (the docstring, next to the code); the README links to it. Move "Next steps" to an issue tracker |
| L12 | A cross-feature template global: algorithms registers `algorithms_url`, and `stocks/stock.html` calls it | [algorithms/pages.py:41-47](web/backend/features/algorithms/pages.py#L41-L47), [stock.html:19](web/frontend/features/stocks/templates/stocks/stock.html#L19) | Works (guarded by `has_feature`), but it bypasses the services rule. Better: features expose links through `Feature` (e.g. `Feature.links_for(company)`), and core renders them |
| L13 | `funds.search` calls `self.resolve(m["symbol"]).available` with no `None` check, though `resolve` can return `None` | [funds/service.py:113](web/backend/features/funds/service.py#L113) | Safe only while `search_funds` and `is_fund` agree. Filter `None`, or have `market.search_funds` return `Company` |
| L14 | `search.js` builds its DOM by hand while every other script uses `slaptop.el` | [search.js:38-63](web/frontend/core/static/js/search.js#L38-L63) | Use `el()`; about 12 lines shorter |
| L15 | Two global JS namespaces: `window.slaptop` and `window.SlaptopAlgos` | [algorithms.js:12](web/frontend/features/algorithms/static/algorithms.js#L12) | `slaptop.algos` |
| L16 | Core CSS is bundled, but every page loads 10 separate core JS files | [base.html:69-78](web/frontend/core/templates/base.html#L69-L78) | Bundle like `core.css` (`assets.py` already has the pattern), or accept it under HTTP/2 |
| L17 | `new_feature.py` creates no test file, so a new feature fails the 100% coverage gate right away | [new_feature.py](web/scripts/new_feature.py) | Generate `web/tests/test_<name>.py` with one page test and one service test |

---

## Tests

**T1. The refactor's test style reached algorithms but not funds and stocks.** Algorithms tests
build `CatalogService(cfg=copy_config(...))`, `RunService(prices=fake, ...)` and so on. Funds and
stocks tests still `monkeypatch.setattr(config, "FUNDS", ...)`, patch `stocks.quote`, and
patch `market.ds.get_bars`
([test_funds.py:25-33, 67, 105](web/tests/test_funds.py#L25-L33),
[test_stocks.py:49-126](web/tests/test_stocks.py#L49),
[test_algorithm_runs.py:216-230](web/tests/test_algorithm_runs.py#L216-L230)). The rule says
"Tests build one with fakes instead of patching module globals." Converting these is
mechanical, and it will surface H2 (the module-level TTLs ignore `cfg`).

**T2. `conftest.fake_market` swaps entries in the global `SOURCES` dict for the whole session.**
That's fine for end-to-end tests through the app client. Unit tests of a service should pass
`sources={...}` instead, as `test_algorithm_inputs` does.

---

## Scale: AWS, many visitors, many features

These matter most for where the project is heading. S1–S3 are the ones to fix before running
more than one copy.

### S1. (High) Background jobs are per process, but polling goes to any copy
[core/jobs.py:55-96](web/backend/core/jobs.py#L55-L96)

The page polls every 2s, and the load balancer may send each poll to a different copy. A copy
that doesn't know the job starts a **new** one. That job blocks in `ttl_cache._wait_for` (up to
`RUN_TIMEOUT_SECONDS` = 300s) on the first copy's claim, and is charged against the visitor's
limit again. With `WORKERS = 2` per copy, a handful of cold scans polled across copies fills
every copy's job pool with threads waiting on each other. **Fix (pick one):**
- keep job status in the shared cache: `jobs:<key>` = running/started_at. A copy that sees a
  running job answers 202 without starting anything;
- or check fresh storage before starting (M9) and let `submit` only start when a claim
  can be taken (`cache.add`), else answer 202.

### S2. (High) Blocking waits fill the request thread pool
Sync routes run in AnyIO's thread pool (40 threads by default). `jobs.submit(wait=8)` keeps a
request thread for up to 8s, and `ttl_cache._wait_for` sleeps in request threads while another
copy computes. About 40 concurrent cold algorithm requests stall **every** route in that
process, including the sync `/healthz` ([server/health.py:21](server/health.py#L21)). App Runner
then marks the container unhealthy and restarts it mid-scan. **Fix:** make `/healthz` and
`/readyz` `async def` (they do no I/O). Lower `RUN_WAIT_SECONDS` to about 1–2s (the page polls
anyway). Size the thread pool on purpose (`anyio.to_thread.current_default_thread_limiter()`
at startup) and write the number down.

### S3. (High) Each precompute run starts cold and downloads every price again
[service.py:104-121](web/backend/features/algorithms/service.py#L104-L121),
[price_service.py](web/backend/features/algorithms/price_service.py)

`python -m server.warm` is a new process every 15 minutes, so `PriceService`'s memory is
empty each time. Every run downloads 5 years of daily bars for about 1,600 companies, plus SEC
frames. Then it runs 19 funds × 7 parameter sets = 133 scans one after another. Daily bars only
change once a day. **Fix:** keep daily bars in storage (S3) as one file per symbol and day,
through `cached_download`, so precompute and every web copy share them. The memory layer stays as a
cache on top. This also cuts the Alpaca cost of scaling out: today each new web copy downloads
its own bars. Separately, `RESULTS_CACHE_SECONDS = 900` matches the 15-minute schedule exactly,
so results expire just as the next precompute starts and visitors in that gap get a cold run. Make
the results TTL comfortably longer than the schedule interval (for example 1,800s).

### S4. (Medium) Each feature adds its own globals at import time, and they get harder to track
Several features do work or register things when imported: `catalog.check()` and
`inputs.check()` in [algorithms/__init__.py:41-42](web/backend/features/algorithms/__init__.py#L41-L42),
`add_global(...)` in pages modules, `SOURCES` instances created at import, `ttl_cache` TTLs
(H2). With 4 features this is manageable. With 20, import order and test isolation get
fragile. **Recommendation:** add a hook to `Feature`, `startup: Callable | None`, that
`create_app()` calls after discovery. Move feature startup checks and template globals there, so
importing a feature has no side effects.

### S5. (Medium) Memory per copy
`PriceService` keeps up to 2,000 symbols × 5 years (about 100 MB by its own estimate), and
`MemoryBackend` keeps up to 4,096 entries of any size (whole scan results, holdings).
Algorithms then turns the compact arrays back into about 2 million `Bar` objects per big
scan ([price_service.py:36-39](web/backend/features/algorithms/price_service.py#L36-L39)), which is
a short-lived spike of several hundred MB. On a 2 GB App Runner instance, two big scans at once
(`WORKERS = 2`) can run out of memory. README next step 1 (prices as arrays) is the real fix. Until
then, use 4 GB instances and alarm on memory.

### S6. (Medium) Ratings: one large `upsert` per scan, and no migrations yet
[core/db.py:100-110](web/backend/core/db.py#L100-L110)

A 1,600-row upsert of 9 columns is 14,400 parameters, close to SQLite's 32,766 limit and well
under Postgres's 65,535. Raising `MAX_TICKERS`, or adding columns, breaks SQLite first,
silently, because `RatingService.save` swallows every exception. Add chunking (for example 1,000
rows per statement) in `upsert` and stop doing the arithmetic in comments. The table also grows
by up to about 6,400 rows per market day (about 1,600 distinct stocks × 4 Fibonacci ratios),
around 1.6 million a year, and more with every rated algorithm added. Add a retention policy (or a
`scanned_on` partition) and the Alembic setup **before** the first column change, as AGENTS.md
already says.

### S7. (Medium) The template namespace is shared by every feature
All feature template folders are appended to one Jinja search path
([templating.py:43-46](web/backend/templating.py#L43-L46)), so a file like `partials/x.html` in one
feature can shadow another feature's. The `<name>/` subfolder convention prevents this today, but
nothing enforces it. Add a `test_architecture` check: every template under
`features/<name>/templates/` lives in `<name>/`.

### S8. (Low) `SOURCES` registry and feature-chosen sources
Sources are created when `sources/__init__.py` is imported (`Ssga()`, `SecEdgar()`, each with
its own HTTP session). As more sources are added (iShares, Vanguard, ...), every process pays
for all of them, and tests must replace dict entries. Build each source lazily
(`SOURCES = {"ssga": Ssga, ...}` plus a cached `source(name)` function), or keep the dict but
create sessions on first use.

### S9. (Low) Accounts later
When `features/accounts/` arrives, several current shortcuts need to change:
- `ttl_cache` keys and `PerClientLimit` keys are global or per IP. Anything per-user must
  include the user ID in the key (H3's scope fix helps here).
- Pages are not cacheable by CloudFront today, but if you add HTML caching, `Vary: Cookie` (or
  no caching for signed-in users) must come with it.
- `jobs` results are shared by key; per-user scans would need the user in `Run.key`.

---

## Suggested order

1. **H2, H1, M6.** Small and mechanical. They make the services match the new rules exactly.
2. **T1.** Convert the funds and stocks tests to injected fakes. This proves H2 is fixed.
3. **M2, M3, M5, L1–L6.** The route and pass-through cleanup. Each one makes the code smaller.
4. **M1.** Decide where algorithm defaults live, then delete the other copy.
5. **Before a second AWS copy:** H4, S1, S2, S3, M9.
6. **Before adding many features:** H3, S4, S7, L17, M7/M8.

The branch can be merged as it is: tests pass, nothing is broken, and it's a clear
improvement over `main`. Items 1–3 above are a short follow-up that brings stocks and funds up
to the standard algorithms already meets.

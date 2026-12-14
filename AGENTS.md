# slaptop: project goals and rules

Read this before changing anything. These goals come from the project owner and are
permanent. Every change must keep all five true, and the tests in `*/tests/` enforce them.

## The five goals

1. **Hosted on AWS eventually, always runnable on localhost.**
   `./run.sh` starts it at http://localhost:8000 with no cloud account and no Docker.
   The same code deploys to AWS unchanged; only environment variables differ.

2. **Frontend and backend totally separate, each organized as a tree of packages,
   with configurables easy to find.**
   - `web/backend/` is Python only. `web/frontend/` is HTML/CSS/JS only.
   - Both use the same tree: `core/` (the shell) and `features/<name>/`, one package
     per page or tile, with the same `<name>` in both halves.
   - Each feature keeps its settings in `config.py` at its package root, and its logic in
     `service.py` (bigger pure logic in a clearly named subfolder, e.g. `algorithms/`).
   - Every outside service (besides Alpaca) has one client in `web/backend/sources/`,
     shared by all features.

3. **Styling fully separated and editable at any time.**
   - Every color, font, size and spacing value is a CSS variable in
     `web/frontend/core/static/css/themes/<theme>.css`.
   - No raw colors anywhere else, no inline styles, and no styling in Python or JS.
     Data-driven CSS variables go in `data-*` attributes (`core/static/js/css-vars.js`).

4. **Database and user accounts on AWS later.**
   - `web/backend/core/db.py` is the single database entry point (SQLAlchemy). It uses
     SQLite locally; on RDS it's the same code with a different `DATABASE_URL`.
   - Features add tables in their own `models.py`.
   - User accounts will be a feature package (`features/accounts/`), not code spread
     through the core.

5. **Server and cloud code fully isolated from app code.**
   - `server/` is how the app runs: the ASGI entrypoint, logging, health check and
     the local run script.
   - `cloud/` is AWS only: S3 and Redis adapters, Docker, static-file upload, deploy notes.
   - The backend never imports `server/` or `cloud/`, and `cloud/` never imports the
     backend. Only `server/app.py` joins them.

## How we write code

These come from the project owner and apply to every change: features, fixes and refactors.

1. **Build with service classes.** Logic lives in services, not in routes or templates.
   - Each feature's main service is a class in its `service.py` (`FundsService`), with one
     shared instance under a short name (`funds = FundsService()`). A big feature splits into
     more `<topic>_service.py` files at the feature root (`target_service.py` →
     `TargetService` → `targets`). Never a `services/` folder.
   - A service takes what it depends on (market data, sources, other features' services,
     config) as constructor arguments, with the real ones as defaults. Tests build one with
     fakes instead of patching module globals. Services read `config` when called, never
     copying values in `__init__` or at import (`@ttl_cache(seconds=lambda self: self.cfg.X)`).
     A cached method's entries are shared by every instance of its class; an instance built
     with other dependencies sets `cache_scope` (`core/cache.py`).
   - Routes (`pages.py`, `api.py`) stay thin: read the request, call a service, render or
     return. A page route renders the `navigation.Page` its service decided on (a template
     and context, or a redirect). Another feature is used only through its `service.py`
     instance.
   - Code that several places need (URLs and redirects, market time, database sessions,
     Alpaca lookups) goes into one shared service in `core/` or `sources/` and is called
     from everywhere. It is never copied.
   - Not everything is a class. Pure logic (`algorithms/`, formatters), config, models and
     core infrastructure modules (cache, storage, jobs, db) stay plain functions and values.
     Never write a class with no state or dependencies just to have a class, and never a
     method that only forwards to another service.
2. **Replace, don't patch.** A new idea is written as if it had been the original design.
   Change the code it touches until it reads that way: delete the old function, path, flag,
   comment or test, and update every caller. No wrappers kept "for compatibility", no
   second way to do the same thing, no flags or special cases added beside the old logic.
   If a fix needs a workaround, fix the real cause.
3. **Organization and separation.** Each feature is as self-contained as possible: its own
   config, services, routes, templates, CSS and JS, and it talks to other features only
   through their services. One file does one job, and its name says what that job is.
   **Words live on the server.** Every word a visitor reads is in a template, a feature's
   `config.py` (page text, `*_TEXTS`) or an algorithm's `TEXTS`. Scripts never write their own: they
   get them from JSON the template renders on their root element (`data-texts='{{ cfg.X_TEXTS |
   tojson }}'`, in single quotes; fetch.js's from `<body data-request-messages>`) or from the API's
   `texts`, and fill in `{name}`s with `format.fill` and `format.plural` (`core/static/js/format.js`).
4. **Readability comes first.** Short functions with plain names, one way of doing each
   thing, docstrings that say why. When a clever version and a plain version both work,
   use the plain one.
5. **Remove repetitive and unnecessary code.** Before finishing any change, audit what you
   touched and what's around it. Remove duplicate logic (merge it into one service), dead
   code, unused settings, CSS, JS and parameters, pass-through wrappers, defensive checks
   for cases that can't happen, stale comments, and anything added "just in case". Leave
   the code smaller and simpler than you found it whenever the feature allows. Clean code
   matters as much as working code.

## Layout

```
slaptop/
├── AGENTS.md            this file
├── run.sh               start locally (delegates to server/run.sh)
├── alpaca/              DATA LAYER: package data_stream (Alpaca market data); no web code
├── web/
│   ├── backend/         APP LOGIC (Python): core/ + sources/ (outside services) + features/<name>/
│   ├── frontend/        UI (HTML/CSS/JS): core/ + features/<name>/
│   └── scripts/         developer tools (new_feature.py)
├── server/              RUNS THE APP: app.py (entrypoint), logging, /healthz, run.sh
└── cloud/               AWS ONLY: aws/ adapters, docker/, scripts/, deploy README
```

Dependencies only point this way:

```
frontend <- backend -> data_stream          server -> backend, cloud
             features -> sources -> core     (sources never import features)
```

## How things connect
- A request goes route (`pages.py` / `api.py`) → the feature's service (`service.py` or a
  `<topic>_service.py`) → `sources/market.py` (Alpaca, through `data_stream`) or
  `sources/<service>.py` (State Street, the SEC, ...).
- Only service files use a source; no feature imports `data_stream` (only `sources/market.py`,
  and in core the search bar and the call budgets, do). Only `sources/` makes HTTP requests. A
  feature names the source it uses in its `config.py` (e.g. `EARNINGS_SOURCE`); services look
  it up with `sources.source(name)`.
- Features meet only through services and the `Feature` registration (`core/features.py`):
  `startup` runs each feature's settings checks once the app is built (importing a feature
  does nothing else), and `link_for` lets a page link to another feature's page for a ticker
  (templates: `links_for(symbol)`) without naming that feature.
- Infrastructure is chosen by URL settings. The backend ships local implementations,
  and `server/app.py` registers the AWS ones from `cloud/` under their URL schemes:
  - `CACHE_URL`: memory → `redis://`
  - `STORAGE_URL`: file → `s3://`
  - `DATABASE_URL`: SQLite → Postgres
  - `STATIC_URL`: `/static` → CloudFront
- Pages have canonical URLs (redirect odd spellings) and real browser history: in-page
  toggles keep their setting in the URL (`core/static/js/url-state.js`), and links match
  where search lands.
- URLs live in one place. Python builds them with `core/navigation.path()` and redirects with
  its `to_canonical` / `to_result` / `to_default`. Templates build them with `path_for(route)`,
  `path_prefix(route)`, `api(path)` and `asset(file)` (versioned static URLs); scripts read
  them from `data-*` attributes the server renders. Typed text only goes into a redirect if
  it could be a ticker, always URL-encoded.
- Errors: routes raise `web/backend/core/errors.py` errors (never `HTTPException`); one handler
  answers JSON for `/api/` and the friendly page for browsers, including unexpected 500s.
- Outside data is kept through `core/storage.cached_download`: a fresh copy is reused, and if a
  download fails the last copy is served, marked stale. `core/cache.ttl_cache` computes each
  value once at a time (across copies too, with Redis), and a broken cache or storage never
  fails a page. Work too slow for one request runs in `core/jobs.py`, one job per key across
  every copy (the API answers 202, `core/replies.py`).
- Security: every response gets security headers and a strict Content-Security-Policy
  (`core/security.py`), so templates have no inline scripts or styles (tests check).

## Moving to AWS
The checklist for going live. Keep it current: whenever a change adds a setting, a secret,
an outside service, or something that behaves differently on AWS, add it here in the same
change (a test checks that every setting in `.env.example` is listed below).
Step-by-step deployment: `cloud/README.md`.

**Settings.** Locally these live in `alpaca/.env` (Alpaca keys) and `slaptop/.env` (the rest),
both git-ignored. On AWS, set them as environment variables on the service (App Runner / ECS);
secrets come from Secrets Manager, never baked into the image.

| Setting | On AWS | Notes |
|---|---|---|
| `APCA_API_KEY_ID`, `APCA_API_SECRET_KEY` | **secret** (Secrets Manager) | Alpaca keys; required |
| `ALPACA_PLAN` | only if upgraded | `plus` for paid real-time data |
| `ALPACA_RATE_BUDGET` | set it | calls/min. With `CACHE_URL=redis://` it's the budget for the **whole account** (every copy and the precompute task share it): keep 190. Without Redis it's per process, so processes × budget must stay under 200/min on the free plan |
| `SEC_USER_AGENT` | **required** for P/E | `"slaptop <contact email>"`; the SEC refuses requests without it. Locally in `slaptop/.env` |
| `DATABASE_URL` | RDS Postgres URL (**secret**) | `postgres://...` works; driver installed from `cloud/requirements.txt` |
| `CACHE_URL` | `redis://<elasticache>:6379/0` once there are 2+ copies (and on the precompute task) | shared cache so copies don't repeat Alpaca/SEC calls, and the shared call budgets (Alpaca, SEC, per-visitor scans; `web/backend/core/budget.py`). Redis 5+ |
| `STORAGE_URL` | `s3://<bucket>/cache` | fund holdings, SEC earnings (frames, per-company filings `sec/companies/<cik>/<concept>.json`, and one EPS index: `sec/eps-index.json`, rebuilt daily), scan results (`algorithms/results/v<RESULTS_FORMAT>/`: a new folder whenever the results' shape changes; old ones are never read again, so add an S3 lifecycle rule expiring them), the RS reference (`algorithms/strength/<fund>.json`) and earlier days' prices (`algorithms/prices/<series>/`, one file per company and series, rewritten daily); IAM role needs read/write on that prefix |
| `STATIC_URL` | `https://<cloudfront>/static` (optional) | after `cloud/scripts/collect_static.py` + `aws s3 sync` |
| `DATA_STREAM_CACHE_DIR` | Dockerfile: `/tmp/slaptop-cache` | daily symbol list; per container, rebuilt on start |
| `ENVIRONMENT` | `production` (Dockerfile) | shown by `/healthz` |
| `LOG_FORMAT`, `LOG_LEVEL` | `json` (Dockerfile), `info` | JSON lines for CloudWatch |
| `HOST`, `PORT`, `WEB_WORKERS` | Dockerfile: `0.0.0.0`, `8000`, `1` | scale with copies, not workers. Health checks: liveness `/healthz`, readiness `/readyz` |
| `TRUSTED_PROXIES` | **`1`** behind App Runner or an ALB (`2` with CloudFront in front) | how many proxies append to `X-Forwarded-For`; the visitor is that many entries from the right (`core/throttle.client_ip`). Wrong (or 0) behind a proxy: per-visitor limits count the proxy, or a forged header |
| `APP_NAME`, `THEME`, `DISABLED_FEATURES`, `SEARCH_SUGGESTION_LIMIT` | usually unset | same as local |

**Before launch.**
- Big scans run in the background (`web/backend/core/jobs.py`): the API answers 202 while one
  runs and the page checks back, so App Runner's 120s request limit never applies. A cold SPTM run
  (1,500 companies) still takes about 70s plus SEC downloads, so schedule the precompute:
  `python -m server.warm` as an EventBridge task every ~15 minutes in market hours, with the
  same image and settings (`cloud/README.md`). Its results land in S3 (`STORAGE_URL`) for every copy.
- Call budgets (`web/backend/core/budget.py`): with `CACHE_URL=redis://` every limit is counted
  once for the whole site, across all copies and the precompute task: Alpaca
  (`ALPACA_RATE_BUDGET`, with 25% kept free for visitors' quick calls while scans run), the SEC
  (9 requests/s; it counts per user, not per machine) and new scans per visitor
  (`NEW_RUNS_PER_MINUTE`). Without Redis, or while Redis is down, each process counts on its
  own (split `ALPACA_RATE_BUDGET` by hand then); Alpaca's own rate headers and 429 retries are
  the last guard. The funds page's "today's move" card costs at most 2 Alpaca calls (one snapshot
  batch, 1 on a paid plan) per fund every `MOVERS_CACHE_SECONDS` (60), however many visitors look,
  and asks only for companies no other fund asked about in that time: each stock's snapshot is
  shared by every fund it's in (`MarketData.snapshots`).
  To launch for many visitors, do all of these:
  - [ ] Set `CACHE_URL=redis://<elasticache>:6379/0` on **both** the web service and the
        precompute task (ElastiCache Redis 5 or newer: the shared counting uses a Lua script
        with `TIME`). Without it, budgets are per process and `ALPACA_RATE_BUDGET` must be
        split by hand.
  - [ ] Keep `ALPACA_RATE_BUDGET=190`. Don't lower it as copies are added; it's account-wide.
  - [ ] Add a CloudWatch alarm for when `/readyz` shows `"rate_limits": {"shared": false}`
        (Redis unreachable: every copy is counting on its own and could overspend together).
  - [ ] Add an AWS WAF web ACL with a rate-based rule on `/api/v1/*` (e.g. 100 requests per
        5 minutes per IP) against floods from many addresses.
  - [ ] Set `TRUSTED_PROXIES` to the number of proxies in front (1 for App Runner or an ALB).
        The visitor's address is read from the right of `X-Forwarded-For`; the left part is
        whatever the visitor sent, so trusting it would let a script dodge every limit.
- Several copies: with `CACHE_URL=redis://` a background scan runs once for the whole site (a
  copy that starts one leaves a marker; a poll reaching another copy answers 202 without
  starting it again), and earlier days' prices are shared through S3, so a new copy doesn't
  download 5 years of prices again. So is the Trend Template's RS reference (every
  `RS_REFERENCE_FUND` company's 12-month strength, `algorithms/strength/<fund>.json`, rebuilt
  hourly), so each copy doesn't score the S&P 500 again. Every file kept in storage
  (`core/storage.cached_download`: the RS reference, the SEC's EPS index, fund holdings, scan
  results) is downloaded or built by one copy at a time: the others wait for its file instead of
  building their own after a deploy. Without Redis each copy runs its own.
- Threads and health: sync routes share a pool of `REQUEST_THREADS` (80, `web/backend/main.py`);
  a scan request holds one for at most `RUN_WAIT_SECONDS` (2s). `/healthz` and `/readyz` are
  async, so a full pool never fails a health check (App Runner would restart a busy copy).
- Memory: a copy keeps up to 2,000 companies' prices and volume as arrays (~125 MB); a scan reads
  slices of them (`PriceSeries`), so even an SPTM scan adds only a few MB. Run 2 GB instances and
  add a CloudWatch memory alarm (e.g. at 80%).
- Database: tables are created at startup (`init_db`). The first real table is
  `algorithm_ratings` (`web/backend/features/algorithms/models.py`): every scan, including the
  precompute task, writes each stock's 1-5 rating, so the precompute task needs the same
  `DATABASE_URL` as the web service, and on AWS that must be RDS (each container's SQLite file is
  lost on restart). It grows by up to about 11,200 rows per market day (Fibonacci's 4 ratios, P/E,
  RSI(2) and Trend Template, ~1,600 companies each); ratings older than
  `RATINGS_KEEP_DAYS` (400) are deleted once per precompute run, so the precompute schedule is
  what keeps the table bounded. Add Alembic migrations before
  the first change to a table that already holds real data, and run them as a deploy step, not
  at startup (see `web/backend/core/db.py`).
- Accounts (`features/accounts/`, later): CSRF protection on every POST form, session cookies
  `Secure; HttpOnly; SameSite=Lax`, and secrets from Secrets Manager. Today's shared keys
  assume nothing is per user: anything per user needs the user in its key (`ttl_cache` keys or
  a per-user `cache_scope`, per-visitor limits, `Run.key` for per-user scans), and if pages are
  ever cached by CloudFront, signed-in pages must not be (or vary on the cookie).
- Images are built from `cloud/requirements.lock` (exact versions, matching what the tests run
  against). Regenerate it whenever a requirements file changes (command at its top).
- Outside sources the server must reach (outbound HTTPS): Alpaca (`*.alpaca.markets`), State
  Street (`www.ssga.com`), the SEC (`www.sec.gov`, `data.sec.gov`), company logos
  (`financialmodelingprep.com`, from visitors' browsers).

## Working rules
- Run all tests: `alpaca/.venv/bin/python -m pytest --cov`. The default run makes no
  network calls. Live checks against Alpaca and issuers: `pytest -m live`.
- Every module has tests, and coverage must stay at 100% (`fail_under` in `.coveragerc`).
  That covers the Python only: there's no JS test runner yet, so the tests check what the
  server renders for a script (its `data-*` attributes and words) but not what the script
  does. After changing a script, try it in the browser: on `/funds?fund=DIA`, switch funds,
  click a sector, then Back; on an algorithm page, watch the table fill after a long run.
  (Next step: a browser smoke test under its own marker, so the default run stays offline.)
- New feature: `python web/scripts/new_feature.py <name>` (creates both halves and its tests).
- Alpaca free plan limits: 200 REST calls per minute and one WebSocket.
  Batch requests and cache results.
- Production runs Python 3.15 (`.python-version`, the Dockerfile and the lock file agree; a test
  checks). `./run.sh` uses the newest Python it finds and says so if it's older than 3.15.
- Never paste API keys into chat or code. Keys live in `alpaca/.env` (git-ignored); other
  local settings (e.g. `SEC_USER_AGENT`) in `slaptop/.env` (git-ignored).
- New setting or outside service? Add it to `.env.example` AND the "Moving to AWS" checklist above.
- Don't commit or push unless asked.
- Code reviews: follow [docs/code-review.md](docs/code-review.md) (the owner's points of
  emphasis and the review file format). A review changes no code; it writes
  `docs/reviews/<branch>.md`.
- Addressing a code review (implementing the fixes in `docs/reviews/<branch>.md`):
  1. Follow every instruction in the review file, including its "Order of work".
  2. Address every finding, nits included. Skip nothing: each one ends fixed, or (only where
     the review itself says no change unless the owner asks) explicitly answered.
  3. Take your time. Every fix is written the best way, by the rules above, not the quickest.
  4. When every finding is addressed, do one final scan of the whole branch
     (`git diff master...HEAD`) against docs/code-review.md's points of emphasis.
  5. Run every check a merge needs: the full suite with coverage at 100%, plus anything else
     the change touches (lock file, `.env.example`, the AWS checklist).
  6. Leave the branch fully ready to merge to master and deploy: every change on it makes sense
     and agrees with the code around it.
  7. Commit all the review's changes in one final commit on the branch.
  8. Once the review is fully addressed and the branch is ready to merge, delete the review
     file (`docs/reviews/<branch>.md`), in that same final commit.
- Clean up when the task is done. Delete every temporary file you made: scratch scripts,
  timing runs, baselines and before/after output (keep those in the session scratchpad, never
  in the repo). Also delete a working document once its work is finished: an implementation
  plan once it's built, or a review file once all its findings are fixed. The finished state
  lives in the code, its docstrings and these docs, not in leftover notes. The permanent docs
  stay: AGENTS.md, CLAUDE.md, the READMEs and docs/code-review.md.

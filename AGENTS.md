# slaptop: project goals and rules

Read this before changing anything. These goals come from the project owner and are
permanent. Every change must keep all five true, and the tests in `*/tests/` enforce them.

> **Every agent, every task: write down future problems.** Whenever you notice something that
> isn't a problem today but will be later (a licence or terms issue, performance at scale, an
> AWS or deployment problem, security, cost, a dependency that may go away, anything), record
> it in **[docs/launch-readiness.md](docs/launch-readiness.md)** before you finish. That
> applies whether you are coding, reviewing, researching, planning or just answering a
> question, and whether or not you were asked to look. Details: "Working rules", "Write down
> future problems".

## The five goals

1. **Hosted on AWS eventually, always runnable on localhost.**
   `./run.sh` starts it at http://localhost:8000 with no cloud account and no Docker.
   The same code deploys to AWS unchanged; only environment variables differ.

2. **Frontend and backend totally separate, each organized as a tree of packages,
   with configurables easy to find.**
   - `web/backend/` is Python only. `web/frontend/` is HTML/CSS/JS only.
   - Both use the same tree: `core/` (the shell) and `features/<name>/`, one package
     per page, with the same `<name>` in both halves.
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

**Before any code change** (a feature, a fix, a refactor, review fixes), read
[docs/coding-standards.md](docs/coding-standards.md) and follow it: the project owner's rules
for writing code (service classes, replace don't patch, organization, readability, less code,
everything changeable in a config file, reusable UI components built once and reused)
and the checks every change passes before it's done.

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
├── cloud/               AWS ONLY: aws/ adapters, docker/, scripts/, deploy README
├── docs/                EVERY DOCUMENT FOR AGENTS: standing instructions, plans, research,
│                        reviews, notes ("Documents for agents" below), and
│                        launch-readiness.md: launch blockers and every future problem we know of
└── .claude/skills/      Claude Code project skills (/review-branch, /address-review)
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
  (templates: `links_for(symbol)`) without naming that feature. `overlay` draws a feature's
  popup over every page while it says so (the Alpaca setup wizard, while there are no keys).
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

> **STOP: LAUNCH BLOCKER. slaptop is private by the owner's decision (2026-12-15).**
> Alpaca's terms forbid showing its market data to anyone but the account holder ("you cannot
> redistribute Alpaca API data"), and every price, chart and rating here comes from Alpaca.
> **Never deploy, share or make public a copy that anyone but the owner can open** (no public
> App Runner URL, no domain, no "just for friends") while
> **[docs/launch-readiness.md](docs/launch-readiness.md)** has an open blocker. Its section 1
> lists the open blockers, and its section 3 says what moving to a licensed data provider takes
> (the usual way out). If asked to deploy,
> point the owner to that file first. Moving to AWS starts by resolving those blockers (a
> licensed data provider, or an owner-only, sign-in-only deployment), then the steps below.
> Anything new that will matter at launch goes in that file ("Working rules").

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
| `CONTACT_USER_AGENT` | **required** for P/E | `"slaptop <contact email>"`, sent to the SEC (which refuses requests without it) and to State Street (a courtesy; holdings work without it). On AWS a monitored project address (docs/launch-readiness.md F4). Locally in `slaptop/.env` |
| `DATABASE_URL` | RDS Postgres URL (**secret**) | `postgres://...` works; driver installed from `cloud/requirements.txt` |
| `CACHE_URL` | `redis://<elasticache>:6379/0` once there are 2+ copies (and on the precompute task) | shared cache so copies don't repeat Alpaca/SEC calls, and the shared call budgets (Alpaca, SEC, per-visitor scans and stock lookups; `web/backend/core/budget.py`). Redis 5+ |
| `STORAGE_URL` | `s3://<bucket>/cache` | fund holdings, SEC earnings (frames, per-company filings `sec/companies/<cik>/<concept>.json`, and one EPS index: `sec/eps-index.json`, rebuilt daily), scan results (`algorithms/results/v<RESULTS_FORMAT>/`: a new folder whenever the results' shape changes; old ones are never read again, so add an S3 lifecycle rule expiring them), the RS reference (`algorithms/strength/<fund>.json`) and earlier days' prices (`algorithms/prices/v<PRICES_FORMAT>/<series>/`, one file per company and series, extended each market day and downloaded again in full at least every `PRICES_APPEND_MAX_DAYS` days, and after any split or dividend since its last full download; the same lifecycle rule expires old versions' folders, after more than `PRICES_APPEND_MAX_DAYS`); IAM role needs read/write on that prefix |
| `STATIC_URL` | `https://<cloudfront>/static` (optional) | after `cloud/scripts/collect_static.py` + `aws s3 sync` |
| `DATA_STREAM_CACHE_DIR` | Dockerfile: `/tmp/slaptop-cache` | daily symbol list; per container, rebuilt on start |
| `ENVIRONMENT` | `production` (Dockerfile) | shown by `/healthz`. **Never `local` on a server:** `local` lets a browser at the same machine save Alpaca keys (`features/alpaca_setup`, docs/launch-readiness.md F15) |
| `LOG_FORMAT`, `LOG_LEVEL` | `json` (Dockerfile), `info` | JSON lines for CloudWatch |
| `HOST`, `PORT`, `WEB_WORKERS` | Dockerfile: `0.0.0.0`, `8000`, `1` | scale with copies, not workers. Health checks: liveness `/healthz`, readiness `/readyz` |
| `TRUSTED_PROXIES` | **`1`** behind App Runner or an ALB (`2` with CloudFront in front) | how many proxies append to `X-Forwarded-For`; the visitor is that many entries from the right (`core/throttle.client_ip`). Wrong (or 0) behind a proxy: per-visitor limits count the proxy, or a forged header |
| `THEME`, `DISABLED_FEATURES`, `SEARCH_SUGGESTION_LIMIT` | usually unset | same as local |

**Before launch.**
- Big scans run in the background (`web/backend/core/jobs.py`): the API answers 202 while one
  runs and the page checks back, so App Runner's 120s request limit never applies. A cold SPTM run
  (1,500 companies) still takes about 70s plus SEC downloads, so schedule the precompute:
  `python -m server.warm` as an EventBridge task every ~15 minutes in market hours, with the
  same image and settings (`cloud/README.md`). Its results land in S3 (`STORAGE_URL`) for every copy.
- Call budgets (`web/backend/core/budget.py`): with `CACHE_URL=redis://` every limit is counted
  once for the whole site, across all copies and the precompute task: Alpaca
  (`ALPACA_RATE_BUDGET`, with 25% kept free for visitors' quick calls while scans run), the SEC
  (9 requests/s; it counts per user, not per machine), new scans per visitor
  (`NEW_RUNS_PER_MINUTE`) and new stock quotes and charts per visitor (`NEW_LOOKUPS_PER_MINUTE`,
  `features/stocks/config.py`; cached ones are free). A visitor's quick Alpaca call waits at most
  `ALPACA_QUICK_MAX_WAIT_SECONDS` (5, `core/config.py`) for room, then answers 503 "busy", so a
  burst never holds request threads; scans wait in their own lane. Crawlers are kept off stock
  pages (`ROBOTS`). Without Redis, or while Redis is down, each process counts on its
  own (split `ALPACA_RATE_BUDGET` by hand then); Alpaca's own rate headers and 429 retries are
  the last guard. The funds page's "today's move" card costs at most 2 Alpaca calls (one snapshot
  batch, 1 on a paid plan) per fund every `MOVERS_CACHE_SECONDS` (60), however many visitors look
  (and nothing once the market has closed and its delayed prices have settled: pages wait for the
  next open, `CLOSE_SETTLE_MARGIN_MINUTES`),
  and asks only for companies no other fund asked about in that time: each stock's snapshot is
  shared by every fund it's in (`MarketData.snapshots`).
  To launch for many visitors, do all of these:
  - [ ] **First: every blocker in [docs/launch-readiness.md](docs/launch-readiness.md) is
        resolved** (data licensing above all), and its future problems each have a plan.
  - [ ] Set `CACHE_URL=redis://<elasticache>:6379/0` on **both** the web service and the
        precompute task (ElastiCache Redis 5 or newer: the shared counting uses a Lua script
        with `TIME`). Without it, budgets are per process and `ALPACA_RATE_BUDGET` must be
        split by hand.
  - [ ] Keep `ALPACA_RATE_BUDGET=190`. Don't lower it as copies are added; it's account-wide.
  - [ ] Add a CloudWatch alarm for when `/readyz` shows `"rate_limits": {"shared": false}`
        (Redis unreachable: every copy is counting on its own and could overspend together).
  - [ ] Add an AWS WAF web ACL with a rate-based rule on `/api/v1/*` **and `/stock/*`** (e.g.
        100 requests per 5 minutes per IP) against floods from many addresses: both call Alpaca
        on a cache miss.
  - [ ] Set `TRUSTED_PROXIES` to the number of proxies in front (1 for App Runner or an ALB).
        The visitor's address is read from the right of `X-Forwarded-For`; the left part is
        whatever the visitor sent, so trusting it would let a script dodge every limit.
- Several copies: with `CACHE_URL=redis://` a background scan runs once for the whole site (a
  copy that starts one leaves a marker; a poll reaching another copy answers 202 without
  starting it again), and earlier days' prices are shared through S3 and extended day by day,
  so neither a new copy nor the day's first precompute downloads 5 years of prices again (a
  stored history is downloaded again in full at least every `PRICES_APPEND_MAX_DAYS` days, and
  after any split or dividend since its last full download). So is the Trend Template's RS
  reference (every `RS_REFERENCE_FUND` company's 12-month strength,
  `algorithms/strength/<fund>.json`, rebuilt hourly), so each copy doesn't score the S&P 500
  again. Every file kept in storage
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
  Street (`www.ssga.com`), the SEC (`www.sec.gov`, `data.sec.gov`). Visitors' browsers contact
  no outside host (the CSP allows only our own origin and `STATIC_URL`).

## Documents for agents

**`docs/` is where every document for or by an agent goes.** That covers anything written to
plan, research, review, instruct, record or comment on work (not code). When the owner says
"draft a plan", "research this", "write up", "make notes on", "comment on", "review", "write
instructions for" or anything like them, the result is a Markdown file in the folder below for
its kind. It is not left only in chat, and not put in the repo root, next to the code, in a
scratch folder or in an outside document tool, unless the owner asks for that. Say in your reply
where the file is.

| The owner asks for... | It goes in | Kept until |
|---|---|---|
| Standing rules or instructions for agents ("from now on...", "write instructions for...") | `docs/<topic>.md`, e.g. `docs/coding-standards.md`, `docs/code-review.md` | permanent: edit it, don't add a second one on the same topic |
| Anything that isn't a problem now but will be later: going public, AWS, scale, licences, performance, security, cost, dependencies (found by anyone, during any task, asked or not) | an entry in **`docs/launch-readiness.md`** (one register, never a second file) | the file is permanent; each entry until it's resolved ("Working rules") |
| A plan ("draft a plan", "how would we build...", "plan out...") | `docs/plans/<topic>.md` | it's built: deleted in the commit that finishes it |
| Research ("research this", "look into", "compare options for...") | `docs/research/<topic>.md` | its decision is made and recorded in the code or a permanent doc, or the owner says it's done |
| A code review | `docs/reviews/<branch>.md` ([docs/code-review.md](docs/code-review.md)) | all its findings are fixed |
| Notes, comments or feedback on something ("make notes on", "comment on", "write up what you found") | `docs/notes/<topic>.md` | the owner says it's done, or it's acted on |

- `<topic>` is short and lowercase, with hyphens: `docs/plans/watchlist-feature.md`. Check the
  folder first: if a document on that topic already exists, update it rather than writing a
  second one.
- Each document starts with a title, the date (YYYY-MM-DD) and what was asked, then the
  content. Write it for the agent who'll act on it next: complete enough to act on without
  asking anything.
- A plan or research doc doesn't change code. Building from a plan, or acting on research, is a
  separate request.
- Writing a document doesn't commit it (the owner decides, "Working rules"). Working documents
  (`plans/`, `research/`, `reviews/`, `notes/`) are temporary, so they never pile up on
  `master`: the work that finishes one deletes it.
- Not documents: scratch scripts, timing runs and before/after output go in the session
  scratchpad, never the repo. User-facing docs (the READMEs, `cloud/README.md`) stay where they
  are.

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
  local settings (e.g. `CONTACT_USER_AGENT`) in `slaptop/.env` (git-ignored).
- New setting or outside service? Add it to `.env.example` AND the "Moving to AWS" checklist above.
- **Write down future problems.** slaptop is small and private today, and it will grow, move
  to AWS and go public later. Nothing that will hurt then may be forgotten now.
  - **When:** during **any** work: writing code, fixing a bug, a code review, addressing one,
    research, a plan, notes, or answering a question. It applies even when the problem is
    outside what you were asked to do, and even when you only suspect it.
  - **What:** anything that isn't a problem today but will or could be one later. For example:
    - **licences and terms:** what we may call, store, show or derive from an outside service
    - **performance and scale:** work per request, calls that grow with visitors, memory, slow
      paths, tables that grow
    - **AWS and deployment:** anything that only works on one machine or one process
    - **security and abuse:** crawlers, floods, privacy, what visitors' browsers send to third
      parties
    - **cost** that grows with traffic
    - **dependencies and outside data** that may change format or disappear
    - **maintainability:** something that will make the next features harder
    - **decisions the owner still has to make**
  - **Where:** an entry in **[docs/launch-readiness.md](docs/launch-readiness.md)** (its top
    says how to write one), in the same change or task that found it. That one file is the
    single list of future problems: never a second file, and never only in chat, a temporary
    doc (plans, research, reviews and notes get deleted) or a code comment. A temporary doc may
    also mention the problem, but the register entry is what lasts.
  - **Then:** tell the owner in your reply what you added. If you fix it in the same change
    instead, no entry is needed. When an entry is resolved later, remove it in the change that
    resolves it.
  - Not sure if it's worth an entry? Add it. A short entry the owner closes costs little; a
    forgotten problem found at launch costs a lot.
  - New settings, secrets and hosts still go in the "Moving to AWS" table above as well. Before
    any deployment work, read the register first.
- Adding an outside service (a new client in `web/backend/sources/`, a hotlinked image, a
  script or font from another host) needs its terms read first: may we call it automatically,
  may we show its data publicly, what are its limits. Record the answer in
  `docs/launch-readiness.md`. Never hotlink a third party into visitors' browsers.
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
  in the repo). Also delete a working document in `docs/plans/`, `docs/research/`,
  `docs/reviews/` or `docs/notes/` once its work is finished ("Documents for agents" says when).
  The finished state lives in the code, its docstrings and the permanent docs, not in leftover
  notes. The permanent docs stay: AGENTS.md, CLAUDE.md, the READMEs, the standing instructions in
  `docs/` (`docs/*.md`: coding-standards.md, code-review.md, launch-readiness.md, ...) and the project skills in
  `.claude/skills/`.

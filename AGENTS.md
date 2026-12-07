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
- A request goes route (`pages.py` / `api.py`) → `service.py` → `data_stream` (Alpaca) or
  `sources/<service>.py` (State Street, the SEC, ...).
- Only service modules call `data_stream` or a source. Only `sources/` makes HTTP requests.
  A feature names the source it uses in its `config.py` (e.g. `EARNINGS_SOURCE`).
- Infrastructure is chosen by URL settings. The backend ships local implementations,
  and `server/app.py` registers the AWS ones from `cloud/` under their URL schemes:
  - `CACHE_URL`: memory → `redis://`
  - `STORAGE_URL`: file → `s3://`
  - `DATABASE_URL`: SQLite → Postgres
  - `STATIC_URL`: `/static` → CloudFront
- Pages have canonical URLs (redirect odd spellings) and real browser history:
  in-page toggles use `pushState`, and links match where search lands.
- URLs live in one place. Templates build them with `path_for(route)`, `path_prefix(route)`,
  `api(path)` and `asset(file)` (versioned static URLs); scripts read them from `data-*`
  attributes the server renders. Typed text only goes into a redirect if it could be a ticker,
  always URL-encoded.
- Errors: routes raise `web/backend/core/errors.py` errors (never `HTTPException`); one handler
  answers JSON for `/api/` and the friendly page for browsers, including unexpected 500s.
- Outside data is kept through `core/storage.cached_download`: a fresh copy is reused, and if a
  download fails the last copy is served, marked stale. `core/cache.ttl_cache` computes each
  value once at a time (across copies too, with Redis), and a broken cache or storage never
  fails a page. Work too slow for one request runs in `core/jobs.py` (the API answers 202).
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
| `STORAGE_URL` | `s3://<bucket>/cache` | fund holdings and SEC earnings downloads; IAM role needs read/write on that prefix |
| `STATIC_URL` | `https://<cloudfront>/static` (optional) | after `cloud/scripts/collect_static.py` + `aws s3 sync` |
| `DATA_STREAM_CACHE_DIR` | Dockerfile: `/tmp/slaptop-cache` | daily symbol list; per container, rebuilt on start |
| `ENVIRONMENT` | `production` (Dockerfile) | shown by `/healthz` |
| `LOG_FORMAT`, `LOG_LEVEL` | `json` (Dockerfile), `info` | JSON lines for CloudWatch |
| `HOST`, `PORT`, `WEB_WORKERS` | Dockerfile: `0.0.0.0`, `8000`, `1` | scale with copies, not workers. Health checks: liveness `/healthz`, readiness `/readyz` |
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
  the last guard. To launch for many visitors, do all of these:
  - [ ] Set `CACHE_URL=redis://<elasticache>:6379/0` on **both** the web service and the
        precompute task (ElastiCache Redis 5 or newer: the shared counting uses a Lua script
        with `TIME`). Without it, budgets are per process and `ALPACA_RATE_BUDGET` must be
        split by hand.
  - [ ] Keep `ALPACA_RATE_BUDGET=190`. Don't lower it as copies are added; it's account-wide.
  - [ ] Add a CloudWatch alarm for when `/readyz` shows `"rate_limits": {"shared": false}`
        (Redis unreachable: every copy is counting on its own and could overspend together).
  - [ ] Add an AWS WAF web ACL with a rate-based rule on `/api/v1/*` (e.g. 100 requests per
        5 minutes per IP) against floods from many addresses.
- Database: tables are created at startup (`init_db`). Add Alembic migrations before the first
  change to a table that already holds real data, and run them as a deploy step, not at startup
  (see `web/backend/core/db.py`).
- Accounts (`features/accounts/`, later): CSRF protection on every POST form, session cookies
  `Secure; HttpOnly; SameSite=Lax`, and secrets from Secrets Manager.
- Images are built from `cloud/requirements.lock` (exact versions, matching what the tests run
  against). Regenerate it whenever a requirements file changes (command at its top).
- Outside sources the server must reach (outbound HTTPS): Alpaca (`*.alpaca.markets`), State
  Street (`www.ssga.com`), the SEC (`www.sec.gov`, `data.sec.gov`), company logos
  (`financialmodelingprep.com`, from visitors' browsers).

## Working rules
- Run all tests: `alpaca/.venv/bin/python -m pytest --cov`. The default run makes no
  network calls. Live checks against Alpaca and issuers: `pytest -m live`.
- Every module has tests, and coverage must stay at 100% (`fail_under` in `.coveragerc`).
- New feature: `python web/scripts/new_feature.py <name>` (creates both halves).
- Alpaca free plan limits: 200 REST calls per minute and one WebSocket.
  Batch requests and cache results.
- Production runs Python 3.15 (`.python-version`, the Dockerfile and the lock file agree; a test
  checks). `./run.sh` uses the newest Python it finds and says so if it's older than 3.15.
- Never paste API keys into chat or code. Keys live in `alpaca/.env` (git-ignored); other
  local settings (e.g. `SEC_USER_AGENT`) in `slaptop/.env` (git-ignored).
- New setting or outside service? Add it to `.env.example` AND the "Moving to AWS" checklist above.
- Don't commit or push unless asked.

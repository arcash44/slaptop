# cloud/: AWS only

Everything that exists only because the app runs on AWS. The app itself (`web/`) never
imports from here; `server/app.py` is the one place that plugs these adapters in.

```
cloud/
├── aws/
│   ├── redis_cache.py     CACHE_URL=redis://...   shared cache + call budgets (ElastiCache)
│   └── s3_storage.py      STORAGE_URL=s3://...    downloaded files (S3)
├── docker/
│   ├── Dockerfile         the production image (runs locally or on AWS)
│   └── docker-compose.yml run that image on your laptop (optional)
├── scripts/
│   └── collect_static.py  gather CSS/JS/icons into a versioned folder for S3 + CloudFront
├── requirements.txt       redis, boto3, psycopg (only needed on AWS)
├── requirements.lock      exact versions of everything, installed by the Dockerfile
└── tests/                 adapters tested with in-memory fakes (no AWS account)
```

Switching to an AWS service is a setting, not a code change:

| Setting | Local default | On AWS |
|---|---|---|
| `CACHE_URL` | `memory://` | `redis://<elasticache>:6379/0` |
| `STORAGE_URL` | `file://web/.cache` | `s3://<bucket>/cache` |
| `DATABASE_URL` | `sqlite:///web/.data/slaptop.db` | `postgresql+psycopg://user:pw@<rds>/slaptop` |
| `STATIC_URL` | `/static` | `https://<cloudfront>/static` |
| `LOG_FORMAT` | `text` | `json` (set in the Dockerfile; CloudWatch can filter fields) |

## Path to deployment (when you're ready)

0. **STOP: settle the launch blockers first.** slaptop is private by the owner's decision.
   Alpaca's terms forbid showing its market data to anyone but the account holder, and every
   price, chart and rating comes from Alpaca. Don't create a URL anyone else can open until
   every blocker in [docs/launch-readiness.md](../docs/launch-readiness.md) is resolved: a data
   provider licensed for public display, or an owner-only deployment behind sign-in. That file
   also lists the future problems to plan for (rate limits, other fund issuers, crawlers,
   contact identity).
1. **Install Docker Desktop** and test the production image locally:
   `docker compose -f cloud/docker/docker-compose.yml up --build` → http://localhost:8000
2. **Push the image to ECR** (Elastic Container Registry):
   `docker build -f cloud/docker/Dockerfile -t slaptop .` from the project root.
3. **Run it on App Runner** (HTTPS, scaling and a URL with no servers to manage).
   Set `APCA_API_KEY_ID` / `APCA_API_SECRET_KEY` and `CONTACT_USER_AGENT` from Secrets Manager,
   port `8000`, health check path `/readyz` (it answers 503 until the symbol list is loaded;
   `/healthz` is the plain liveness check). One worker per container: scale with containers.
   Set `TRUSTED_PROXIES=1` (App Runner adds one `X-Forwarded-For` entry; `2` with CloudFront
   in front), or per-visitor limits count the proxy instead of the visitor.
   Use 2 GB instances and a CloudWatch memory alarm (e.g. at 80%): a copy keeps up to ~125 MB
   of prices, and scans read slices of them rather than copies.
4. **Schedule the precompute** so visitors find the big scans done: an EventBridge Scheduler rule
   (e.g. every 15 minutes, 9:00-16:30 New York, weekdays) that runs the same image as an ECS
   Fargate task with the command `python -m server.warm` and the same settings. It needs
   `STORAGE_URL=s3://...` so the web copies read what it computed, and the same `DATABASE_URL`
   (it saves ratings). It exits 1 if any run failed.
   Earlier days' prices are kept in the bucket too (`<prefix>/algorithms/prices/v<N>/<series>/<SYMBOL>.json`,
   one file per company and series, `daily` or `weekly-split`, rewritten each market day). Each
   day's first run extends them with the new days instead of downloading 5 years again; a stored
   history is downloaded again in full at least every `PRICES_APPEND_MAX_DAYS` days, and after
   any split or dividend since its last full download. Add an S3 lifecycle rule
   expiring objects under `<prefix>/algorithms/` after ~14 days, so companies that left every
   fund, and folders of older file formats, don't linger. Keep it longer than
   `PRICES_APPEND_MAX_DAYS` (10, `features/algorithms/config.py`): an expired file just means
   one full download. SEC earnings are merged into one EPS index (`<prefix>/sec/eps-index.json`,
   rewritten in place each day), so it needs no rule.
5. **Custom domain** via Route 53 + App Runner's custom domain setting.
6. **Rate limits** (shared call budgets, `web/backend/core/budget.py`):
   - Set `CACHE_URL=redis://<elasticache>:6379/0` on **both** the web service and the precompute
     task (ElastiCache Redis 5 or newer). Without it, budgets are counted per process and
     `ALPACA_RATE_BUDGET` must be split by hand.
   - Keep `ALPACA_RATE_BUDGET=190`: with Redis it's the whole account's budget, so don't lower it
     as you add copies.
   - Add a CloudWatch alarm for when `/readyz` shows `"rate_limits": {"shared": false}` (Redis
     unreachable, each copy counting on its own).
   - Add an AWS WAF web ACL with a rate-based rule on `/api/v1/*` and `/stock/*` (e.g. 100
     requests per 5 minutes per IP) against floods: both call Alpaca on a cache miss. The app's
     own per-visitor limits (new scans, new stock lookups) are shared by all copies once
     `CACHE_URL=redis://`.

As it grows:
- **Static files on S3 + CloudFront**: every page links to `<STATIC_URL>/<version>/<file>`, where
  the version is a hash of all static files, so files can be cached forever:
  ```
  python cloud/scripts/collect_static.py        # -> build/static/<version>/...
  aws s3 sync build/static s3://<bucket>/static --cache-control "public, max-age=31536000, immutable"
  ```
  then set `STATIC_URL=https://<cloudfront>/static`. Upload before deploying the new app version,
  and don't use `--delete`: pages still open on the previous version keep loading its files.
  Locally the app serves the same versioned URLs itself (`?v=<version>`, cached for a year).
- **Several copies**: set `CACHE_URL=redis://...` (on the web service and the precompute task) so
  they share one cache, and a scan started by one copy is waited on by the others instead of
  repeated. Redis also keeps the call budgets for the whole site: `ALPACA_RATE_BUDGET` (keep 190)
  is shared by every copy and the precompute task, the SEC's 10/s is shared, and the per-visitor
  limits count a visitor's new scans and stock lookups on every copy. Values in Redis are JSON (never pickle), with
  short timeouts; if Redis fails, pages keep working uncached and each process falls back to
  counting on its own (`/readyz` shows `"rate_limits": {"shared": false}`; alarm on it).
- **User accounts**: set `DATABASE_URL` to RDS Postgres (`postgres://...` from the console works;
  the app switches it to its psycopg driver). The `features/accounts/` package adds its tables
  in `models.py`. Before changing a deployed table, add Alembic migrations (see `core/db.py`).
- **ECS Fargate** behind a load balancer if you need more control than App Runner.

## Rebuilding the lock file

The image installs `cloud/requirements.lock`, so every build gets the same versions. After
changing any requirements file (or `alpaca/pyproject.toml`), regenerate it with the command at
the top of the file (uses [uv](https://docs.astral.sh/uv/); pass `-c` with the versions in
`alpaca/.venv` so production runs exactly what the tests ran), rebuild, and run the tests.

# slaptop

Stock research website for US stocks and ETFs:

- **Stocks**: search any ticker or company name, see its latest price and an interactive chart.
- **Funds**: what's inside the big index and sector funds (SPY, DIA, XLK, ...), from the issuer's
  daily holdings file: how concentrated the fund is, its sector weights, today's biggest movers
  and what drove the fund's move, and links to every company.
- **Algorithms**: run a signal over every company in a fund, or on one stock: P/E ratio from SEC
  filings, a Fibonacci retracement of a big rally, Minervini's Trend Template, Connors' RSI(2)
  pullback. Each one explains its method and cites its sources.

## Run it locally

From the project folder:

```bash
./run.sh
```

Then open **http://localhost:8000**. The server reloads by itself when you edit any file. Ctrl+C stops it.

slaptop needs your own free Alpaca API keys (each person who runs it uses their own: Alpaca's data
is only for the account holder). The first time you open the site without them, a setup window
says how to get them and takes them in a form; they're checked with Alpaca, saved in `alpaca/.env`
(git-ignored) and used straight away. You can also fill in `alpaca/.env` yourself (see
`.env.example`). For the P/E algorithm (earnings from the SEC, free,
no key) add one line to `slaptop/.env`: `CONTACT_USER_AGENT="slaptop you@example.com"` (the SEC asks
every app for a contact email; State Street's holdings downloads send it too).

## Project layout

The project's permanent goals and rules are in `AGENTS.md`.

```
slaptop/
├── AGENTS.md               the five project goals + working rules
├── run.sh                  start the site locally (runs server/run.sh)
├── .env.example            every environment setting, documented
├── conftest.py, pytest.ini shared test setup (everything offline)
│
├── alpaca/                 DATA LAYER: no web code
│   ├── data_stream/          prices, history, streaming, analysis, symbol search
│   ├── data_stream_testing/  an offline fake Alpaca for tests (not shipped in the image)
│   └── tests/
│
├── web/                    THE APP
│   ├── backend/              PYTHON (FastAPI)
│   │   ├── main.py             create_app(): the core + every feature
│   │   ├── settings.py         app-wide settings, from environment variables
│   │   ├── templating.py       render() + template filters
│   │   ├── core/               THE SHELL: landing page, search, feature discovery, errors,
│   │   │                       cache / storage / database seams (local by default),
│   │   │                       background jobs, security headers, versioned static files
│   │   │                       config.py ← the app's name, site-wide text, the banner and home-page lists
│   │   ├── sources/            OUTSIDE DATA: one client per outside service (besides Alpaca)
│   │   │                       ssga.py (State Street holdings), sec_edgar.py (SEC filings),
│   │   │                       http.py (the shared HTTP session: timeouts, retries)
│   │   └── features/<name>/    ONE PACKAGE PER FEATURE: config.py ← its SETTINGS, pages.py
│   │       │                   (HTML), api.py (JSON), service.py (its logic + data access)
│   │       ├── stocks/           /stock/AAPL page: quote and chart
│   │       ├── funds/            "Funds" page: biggest ETFs and their holdings
│   │       ├── algorithms/       "Algorithms" page; algorithms/ (pure logic, one contract:
│   │       │                     pe_ratio, fibonacci, trend_template, rsi2_pullback; TA-Lib)
│   │       ├── credits/          /credits: open-source licenses, data sources, methods
│   │       └── alpaca_setup/     the setup window over every page while there are no Alpaca keys
│   ├── frontend/             HTML / CSS / JS (same core/ + features/<name>/ tree)
│   │   ├── core/static/css/themes/default.css  ← ALL colors, fonts, sizes
│   │   └── features/<name>/    templates/<name>/ and static/
│   ├── scripts/              new_feature.py (scaffold a feature, both halves)
│   └── tests/                pytest, including architecture rules
│
├── server/                 HOW IT RUNS: app.py (ASGI entrypoint), logging, /healthz + /readyz,
│                           warm.py (scheduled precompute), run.sh
├── cloud/                  AWS ONLY: Redis/S3 adapters, Docker, static upload (see cloud/README.md)
├── docs/                   FOR AGENTS: standing instructions (coding-standards.md, code-review.md),
│                           plus plans/, research/, reviews/, notes/ (see AGENTS.md)
└── tests/                  project-wide rules (which folder may import which)
```

How a request flows: **route (`pages.py` / `api.py`) → `service.py` → `data_stream` (Alpaca)
or `sources/` (other outside services).** Routes stay thin;
services return plain dicts, so pages and the JSON API always show the same data. When
something goes wrong a service raises an error from `core/errors.py` (`NotFound`,
`Unavailable`, `UpstreamError`, `BadRequest`, ...), and one handler answers with the right
status: JSON for the API, a friendly page for browsers (unexpected errors too).

Slow work doesn't block pages. Outside downloads (holdings, SEC filings) and algorithm results
are kept in storage, and if a refresh fails the last copy is shown, marked as not refreshed.
A big scan runs in the background: the page shows a spinner with the time so far and checks
back. Daily prices are kept in memory, so switching algorithm, ratio or fund costs no new
Alpaca calls. `python -m server.warm` precomputes every algorithm on every fund button.

Features can use each other's services. Algorithms uses the Funds service for funds,
stand-ins and holdings, so both pages always agree. Pages link across features through
canonical URLs (templates use `path_for(...)` and `algorithms_url(fund=...)`), and
`/algorithms?fund=SPY` (or `?stock=AAPL`) is a short entry URL that opens the default algorithm.

## Adding a new feature

    python web/scripts/new_feature.py <name> --title "My Page" --description "..."

This creates both halves (`web/backend/features/<name>/` and `web/frontend/features/<name>/`).
To give it a banner tab and a home-page panel, add its name to `BANNER_FEATURES` and
`HOME_PANELS` in `web/backend/core/config.py` (each list is shown in its order), then restart
the server. Turn a feature off with `DISABLED_FEATURES=<name>`.

## Common changes

| I want to... | Edit |
|---|---|
| Change colors, fonts, sizes, spacing, dark mode | `web/frontend/core/static/css/themes/default.css` |
| Restyle the home-page panels / the index ovals / the toggle switch | `components/panel.css` / `components/quotes.css` / `components/toggle.css` (values in the theme) |
| Rename the app | `APP_NAME` in `web/backend/core/config.py` |
| Choose the banner tabs / the home-page sections and panels / the footer links / the order of links between features' pages for a ticker | `BANNER_FEATURES` / `HOME_SECTIONS` and `HOME_PANELS` / `FOOTER_FEATURES` / `TICKER_LINKS` in `web/backend/core/config.py` |
| Change how search matches tickers | `alpaca/data_stream/symbols.py` (scoring documented at the top) |
| Change what counts as a "fund" | `is_fund` in `alpaca/data_stream/symbols.py` |
| Add a nickname ("google" → GOOGL) | `alpaca/data_stream/symbol_aliases.json` |
| Change the funds in the toggle, page text, table options, the movers card (`MOVERS_*`), the home page's index funds (`INDEX_*`) | `web/backend/features/funds/config.py` |
| Add a holdings source (Vanguard, iShares, ...) | a file in `web/backend/sources/` + a line in `SOURCES` there + a line in `ISSUER_SOURCES` (funds/config.py) |
| Add any other outside service | a file in `web/backend/sources/` (rules in `sources/__init__.py`), called from a feature's `service.py` |
| Change which fund stands in for VOO, QQQ, SOXX, ... (on every page) | `STAND_INS` in `web/backend/features/funds/config.py` |
| Change where companies' sectors come from when the issuer gives none (the Select Sector SPDR funds, MDY) | `SECTOR_FUNDS`, `SECTOR_GIVING_FUNDS` in `web/backend/features/funds/config.py` |
| Change the "Run on" tabs and fund buttons on the Algorithms page | `SCAN_FUNDS` (one tab per group), `STOCKS_TAB` in `web/backend/features/algorithms/config.py` |
| Change an algorithm's settings (Fibonacci ratio, RSI cut-off, ...), ticker cap, result sizes | `web/backend/features/algorithms/config.py` (`<PREFIX>_<SETTING>`) |
| Change how the Fibonacci check works | `web/backend/features/algorithms/algorithms/fibonacci.py` (tests: `web/tests/test_fibonacci.py`) |
| Add a new algorithm | a file in `algorithms/algorithms/` + a line in `ALGORITHMS` (steps in `algorithms/__init__.py`) |
| Change how P/E gets earnings (SEC tags, refresh, "out of date" cut-off) | `EARNINGS_*` in `web/backend/features/algorithms/config.py` |
| Change how twelve-month EPS is worked out | `web/backend/features/algorithms/algorithms/earnings.py` (tests: `web/tests/test_earnings.py`) |
| Change an algorithm's explanation or table columns | `web/frontend/features/algorithms/templates/algorithms/methods/<key>.html` |
| Change an algorithm's cited sources ("Method: ..." under its explanation) | `METHOD_SOURCES` in `web/backend/features/algorithms/config.py` |
| Add a dependency or data source | also list it in `web/backend/features/credits/config.py` (a test checks every package is credited) |
| Add a chart range, change cache times, the per-visitor limit on new stock lookups | `web/backend/features/stocks/config.py` (`RANGES`, `*_CACHE_SECONDS`, `NEW_LOOKUPS_PER_MINUTE`) |
| Change the footer notice, the home-page greetings and date format, the search box and error-page words, robots.txt, how long a visitor waits for Alpaca budget | `web/backend/core/config.py` (`ALPACA_QUICK_MAX_WAIT_SECONDS`) |
| Change how long scan results are kept, the per-visitor limit, what's precomputed | `RESULTS_*`, `NEW_RUNS_PER_MINUTE`, `PRECOMPUTE_FUNDS` in `web/backend/features/algorithms/config.py` |

API docs (auto-generated, interactive; turned off when `ENVIRONMENT=production`):
http://localhost:8000/api/docs

## Tests

    alpaca/.venv/bin/python -m pytest --cov     # everything, offline, ~10s; coverage must be 100%
    alpaca/.venv/bin/python -m pytest -m live   # real Alpaca, fund issuer and SEC checks (keys + network)

## Getting to AWS

The same code runs on AWS; only environment variables change. Docker, the AWS adapters
and the step-by-step deployment notes are in **`cloud/README.md`**.

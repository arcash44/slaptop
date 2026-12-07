# Algorithms

The algorithms themselves: pure math, kept apart from the page code.

| File | What it is |
|---|---|
| `__init__.py` | `ALGORITHMS`: the registry (picker order, URL key, config prefix, page-adjustable `Param`s) and the contract every algorithm follows |
| `bars.py` | `Bar`: the daily price data every algorithm takes |
| `earnings.py` | `EpsFact` (filed earnings per share) and `ttm_eps()`: trailing-twelve-month EPS |
| `indicators.py` | moving averages, RSI, % change, slope, percentile ranks (TA-Lib) |
| `screen.py` | what every rule-based screen shares: `ScreenResult`, `judge`, `rank`, `reporter` |
| `ranking.py` | what every ranking shares: `RankResult`, `reporter` (every company in order) |
| `fibonacci.py` | Fibonacci golden-ratio retracement of a giant rally |
| `trend_template.py` | Minervini Trend Template (8 rules) |
| `rsi2_pullback.py` | Connors RSI(2) pullback (3 rules) |
| `pe_ratio.py` | P/E on trailing-twelve-month EPS from SEC filings, every company ranked |

Rules for files in this folder:
- **No data fetching and no web code.** An algorithm takes `Bar`s and returns results.
  The feature's `service.py` loads real prices and runs every algorithm through one `run()`.
- **One contract for all.** Each module provides `LAYOUT`, `GROUPS`, `NEEDS`, `Settings`, `Report`,
  `check_watchlist()` and `report()` (details in `__init__.py`), so one page route, one API
  route and one page template serve every algorithm. A test checks each registered one.
- **Settings live in `../config.py`**, named `<PREFIX>_<FIELD>` (a shared `<FIELD>` is the
  fallback). A new field in `Settings` or `Report` is picked up from there automatically.
- **Data besides prices** (earnings, ...) is declared in `NEEDS`; the service loads it
  (`service.INPUTS`, from `backend/sources/`) and passes it in. Algorithms still never fetch.
- **Tested with made-up prices** (and filings) in `web/tests/test_<name>.py`.

## Adding an algorithm
The steps are in `__init__.py`. In short: write the module, add one `Algorithm(...)` line to
`ALGORITHMS`, add its settings to `../config.py`, write
`frontend/features/algorithms/templates/algorithms/methods/<name>.html`, and add tests.
A rule-based screen or a ranking needs nothing else. A new kind of result list needs a new layout:
`templates/algorithms/layouts/<layout>.html` plus `static/<layout>.js`.

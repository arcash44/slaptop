# Algorithms

The algorithms themselves: pure math, kept apart from the page code. What each file holds, the
contract every algorithm follows, and the steps for adding one are in `__init__.py` (next to
the registry, so they change together).

Rules for files in this folder:
- **No data fetching and no web code.** An algorithm takes `Bar`s and returns results.
  The feature's services load real prices and run every algorithm the same way (`../service.py`).
  A test checks the imports.
- **One contract for all**, so one page route, one API route and one page template serve every
  algorithm. A test checks each registered one.
- **Settings live in `../config.py`**, named `<PREFIX>_<FIELD>` (a shared `<FIELD>` is the
  fallback). The `Settings` and `Report` dataclasses have no defaults, so each value is written
  once, and a missing one stops the app at startup.
- **Data besides prices** (earnings, ...) is declared in `NEEDS`; the service loads it
  (`../input_service.py`, from `backend/sources/`) and passes it in. Algorithms still never fetch.
- **Tested with made-up prices** (and filings) in `web/tests/test_<name>.py`.

## Next steps
Improvements to make as separate changes, in order:
1. **Prices as arrays.** Cleaning prices (`clean_bars`) and turning them into `Bar`s is most of
   a warm scan's CPU, and the `Bar` objects of a big scan are its memory peak. Clean once when
   prices enter `../price_service.py` and hand algorithms a `PriceSeries` (dates +
   open/high/low/close arrays); `Bar` stays for building test data.
2. **Fibonacci speed.** One RSI call for the last `touch_days` values in `confluence()`, a
   vectorized `pivots()`, and the price arrays built once per `check()`.
3. **One measurement for every ratio** (only if the precompute's CPU still matters): split
   `fibonacci.check()` into `measure()` and `judge(measurement, ratio)`.
4. **HTTP caching** of finished API results (`Cache-Control: private`), never of a 202.
5. **In-page ratio switching**: the ratio chips use `slaptop.urlState` and a results cache.
6. **Column guides for the other algorithms**: a `COLUMN_GUIDES` entry plus one template each.
7. **A ratings reader** (`RatingService.latest()`) once a page needs saved ratings.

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
1. **Prices as arrays.** Prices are cleaned once, as they enter `../price_service.py`; turning
   them into `Bar`s is now most of a warm scan's CPU, and the `Bar` objects of a big scan (about
   1.9M for SPTM) are its memory peak. Hand algorithms a `PriceSeries` (dates +
   open/high/low/close/volume arrays) instead; `Bar` stays for building test data.
2. **HTTP caching** of finished API results (`Cache-Control: private`), never of a 202.
3. **In-page ratio switching**: the ratio chips use `slaptop.urlState` and a results cache.
4. **Column guides for the other algorithms**: a `COLUMN_GUIDES` entry plus one template each.
5. **A ratings reader** (`RatingService.latest()`) once a page needs saved ratings.

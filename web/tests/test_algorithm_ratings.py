"""
Each scan's 1-5 ratings, saved to the algorithm_ratings table (rating_service.py, models.py).
"""
from datetime import timedelta

import pytest
from sqlalchemy import select

from backend.core import clock, db
from backend.core.features import discover_features
from backend.features.algorithms import config
from backend.features.algorithms.algorithms import ALGORITHMS
from backend.features.algorithms.algorithms import fibonacci as fib
from backend.features.algorithms.catalog_service import CatalogService, catalog
from backend.features.algorithms.models import AlgorithmRating
from backend.features.algorithms.rating_service import RatingService
from backend.features.algorithms.run import Run
from backend.features.algorithms.service import RunService
from backend.features.algorithms.target_service import targets
from fakes import copy_config

ratings = RatingService()


@pytest.fixture
def ratings_db(temp_db):
    """An empty algorithm_ratings table in a throwaway database (created as at startup)."""
    db.init_db(discover_features())


def stored(algorithm="fibonacci"):
    with db.session() as s:
        return s.scalars(select(AlgorithmRating).where(AlgorithmRating.algorithm == algorithm)
                         .order_by(AlgorithmRating.symbol)).all()


def fib_run(**params):
    return Run.of(catalog.get("fibonacci"), targets.find("SPY"), params)


@pytest.mark.parametrize("key", list(ALGORITHMS))
def test_a_scan_saves_each_rated_stock(ratings_db, key):
    loose = copy_config(config, FIB_MIN_GAIN_PCT=20.0, FIB_MIN_RETRACE=None,   # the fake market's
                        FIB_MAX_RALLY_DIP=None, FIB_MAX_TIME_RATIO=None)          # swings are mild
    service = RunService(catalog=CatalogService(cfg=loose))
    algo = service.catalog.get(key)
    run = Run.of(algo, targets.find("SPY"), service.catalog.read_params(algo, {}))
    data = service.results(run)
    rows = stored(key)
    assert data["counts"]["measured"] > 0 and len(rows) == data["counts"]["measured"]
    shown = {r["symbol"]: r for r in data["top"]}
    for row in rows:
        assert row.params == run.params_text and row.scanned_on == clock.market_today()
        if row.symbol in shown:                                   # the page shows the same rating
            assert (row.rating, row.price) == (shown[row.symbol]["rating"], shown[row.symbol]["price"])


def test_a_pe_scan_saves_young_stocks_and_not_left_out_ones(ratings_db):
    data = RunService().results(Run.of(catalog.get("pe_ratio"), targets.find("SPY"), {}))
    rows = {row.symbol: row for row in stored("pe_ratio")}
    assert rows["GS"].rating == next(r["rating"] for r in data["top"] if r["symbol"] == "GS")   # young
    assert "TSLA" not in rows and rows["AAPL"].params == ""                  # left out: not saved


def test_a_rescan_the_same_day_replaces_the_rating(ratings_db):
    first = fib.FibResult("AAPL", eligible=True, rating=2, price=10.0)
    later = fib.FibResult("AAPL", eligible=True, rating=4, price=11.0)
    left_out = fib.FibResult("MSFT")                              # no rating: not saved
    assert ratings.save(fib_run(ratio=0.5), [first, left_out]) == 1
    assert ratings.save(fib_run(ratio=0.5), [later]) == 1
    assert ratings.save(fib_run(ratio=0.618), [first]) == 1      # other settings: own row
    assert sorted((r.params, r.rating, r.price) for r in stored()) == [
        ("ratio=0.5", 4, 11.0), ("ratio=0.618", 2, 10.0)]
    assert ratings.save(fib_run(), [left_out]) == 0


def test_a_broken_database_never_fails_a_scan(temp_db, caplog):
    """No table (as on a database nobody set up): the save fails, the scan still works."""
    rated = fib.FibResult("AAPL", eligible=True, rating=3)
    assert ratings.save(fib_run(), [rated]) == 0
    assert "Could not save fibonacci ratings" in caplog.text
    assert "counts" in RunService(ratings=ratings).results(fib_run(ratio=0.618))


def test_prune_drops_ratings_older_than_the_retention(ratings_db):
    rated = fib.FibResult("AAPL", eligible=True, rating=2, price=10.0)
    ratings.save(fib_run(ratio=0.5), [rated])
    with db.session() as s:                                       # pretend it was saved long ago
        s.query(AlgorithmRating).update({"scanned_on": clock.market_today() - timedelta(days=config.RATINGS_KEEP_DAYS + 1)})
    ratings.save(fib_run(ratio=0.618), [rated])
    assert len(stored()) == 2                                     # saving never deletes
    ratings.prune()
    assert [r.params for r in stored()] == ["ratio=0.618"]        # the old one is gone
    edge = clock.market_today() - timedelta(days=config.RATINGS_KEEP_DAYS)
    with db.session() as s:
        s.query(AlgorithmRating).update({"scanned_on": edge})     # exactly RATINGS_KEEP_DAYS old: kept
    ratings.prune()
    assert len(stored()) == 1


def test_prune_never_fails_the_precompute(temp_db, caplog):
    ratings.prune()                                               # no table
    assert "Could not delete old algorithm ratings" in caplog.text


def test_the_unique_key_leads_with_what_previous_narrows_by():
    """previous() asks by (algorithm, params) and a day range, then the day's symbols."""
    [unique] = [c for c in AlgorithmRating.__table__.constraints if c.__class__.__name__ == "UniqueConstraint"]
    assert [c.name for c in unique.columns] == ["algorithm", "params", "scanned_on", "symbol"]


# ---------------------------------------------------------------- the last scan's ratings
def saved_days_ago(days, run, **ratings_by_symbol):
    """Save these ratings for `run`, then date them `days` market days back."""
    ratings.save(run, [fib.FibResult(s, eligible=True, rating=n) for s, n in ratings_by_symbol.items()])
    with db.session() as s:
        s.query(AlgorithmRating).where(AlgorithmRating.scanned_on == clock.market_today()).update(
            {"scanned_on": clock.market_today() - timedelta(days=days)})


def test_previous_is_the_latest_earlier_day_of_the_same_run_only(ratings_db):
    run = fib_run(ratio=0.5)
    assert ratings.previous(run, ["AAPL"]) is None                          # never scanned before
    saved_days_ago(5, run, AAPL=1, MSFT=2)
    saved_days_ago(2, run, AAPL=3)                                          # the latest earlier day
    saved_days_ago(1, fib_run(ratio=0.618), AAPL=5)                         # other settings
    saved_days_ago(1, Run.of(catalog.get("rsi2_pullback"), targets.find("SPY"), {}), AAPL=4)   # other algorithm
    ratings.save(run, [fib.FibResult("AAPL", eligible=True, rating=4)])     # today's: not "before"
    assert ratings.previous(run, ["AAPL", "MSFT", "GS"]) == {"AAPL": 3}     # MSFT wasn't rated that day
    assert ratings.previous(run, ["GS"]) == {}


def test_previous_never_fails_a_scan(temp_db, caplog):
    assert ratings.previous(fib_run(), ["AAPL"]) is None                    # no table
    assert "Could not read earlier fibonacci ratings" in caplog.text


def test_rows_carry_the_rating_from_the_last_scan(ratings_db):
    run = Run.of(catalog.get("rsi2_pullback"), targets.find("SPY"), {})
    first = RunService().results(run)
    assert first["compared"] is False and all(r["previous_rating"] is None for r in first["top"])
    moved = first["top"][0]
    with db.session() as s:                                   # today's scan becomes yesterday's ...
        s.query(AlgorithmRating).update({"scanned_on": clock.market_today() - timedelta(days=1)})
        s.query(AlgorithmRating).where(AlgorithmRating.symbol == moved["symbol"]).update(
            {"rating": moved["rating"] % 5 + 1})              # ... with one stock rated differently
    RunService.results.cache_clear()                          # a new scan: nothing kept in memory ...
    again = RunService(cfg=copy_config(config, RESULTS_CACHE_SECONDS=0)).results(run)   # ... or storage
    assert again["compared"] is True
    assert {r["symbol"]: r["previous_rating"] for r in again["top"]} == {
        r["symbol"]: (moved["rating"] % 5 + 1 if r["symbol"] == moved["symbol"] else r["rating"]) for r in first["top"]}

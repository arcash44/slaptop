"""
Daily prices for the algorithms (price_service.py): batched downloads, kept in memory, and
downloads tracked per company so runs never wait for companies they don't need.
"""
import threading
from datetime import timedelta

import pandas as pd
import pytest

from backend.core import clock, storage
from backend.features.algorithms import config
from backend.features.algorithms.algorithms import ALGORITHMS
from backend.features.algorithms.catalog_service import catalog
from backend.features.algorithms.price_service import PriceService
from backend.features.algorithms.run import Run
from backend.features.algorithms.service import RunService
from backend.features.algorithms.target_service import targets
from backend.sources.market import market
from fakes import copy_config


class Market:
    """The fake Alpaca's market, counting bars() calls; a download of `gated` waits for `go`."""

    def __init__(self, gated=(), fail=False):
        self.calls, self.gated, self.fail = [], set(gated), fail
        self.started, self.go = threading.Event(), threading.Event()

    def bars(self, symbols, timeframe, start, end=None):
        self.calls.append(list(symbols))
        if self.gated & set(symbols):
            self.started.set()
            assert self.go.wait(5)
            if self.fail:
                raise RuntimeError("Alpaca down")
        return market.bars(symbols, timeframe, start, end)

    def __getattr__(self, name):
        return getattr(market, name)


def settings(max_age=60, max_symbols=3):
    return copy_config(config, BARS_CACHE_SECONDS=max_age, BARS_CACHE_MAX_SYMBOLS=max_symbols)


def in_thread(work):
    """Run work() in a thread; the thread's .result is what it returned or raised."""
    def target():
        try:
            thread.result = work()
        except Exception as e:               # noqa: BLE001 - handed back to the test
            thread.result = e
    thread = threading.Thread(target=target)
    thread.start()
    return thread


def test_download_reads_one_or_many_symbols():
    prices = PriceService()
    one = prices.daily_bars(["AAPL"], 30)                                  # single symbol: no symbol level
    assert set(one) == {"AAPL"} and one["AAPL"][0].close > 0
    many = prices.daily_bars(["MSFT", "NVDA", "ZZZZ"], 30)
    assert many["ZZZZ"] == [] and len(many["MSFT"]) == len(many["NVDA"]) > 10
    assert prices.daily_bars([], 30) == {}


def test_no_prices_at_all():
    class Empty(Market):
        def bars(self, *a, **k):
            return pd.DataFrame()
    assert PriceService(Empty()).daily_bars(["AAPL"], 30) == {"AAPL": []}


def test_keeps_the_longest_history_and_a_size_cap():
    alpaca = Market()
    prices = PriceService(alpaca, settings())
    short = prices.daily_bars(["AAPL", "MSFT"], 30)
    assert len(short["AAPL"]) > 10 and alpaca.calls == [["AAPL", "MSFT"]]
    longer = prices.daily_bars(["AAPL"], 90)                                # more history: reloaded
    assert len(longer["AAPL"]) > len(short["AAPL"]) and alpaca.calls[-1] == ["AAPL"]
    since = clock.market_today() - timedelta(days=30)
    sliced = prices.daily_bars(["AAPL"], 30)["AAPL"]                        # shorter: sliced, no download
    assert sliced == [b for b in longer["AAPL"] if b.date >= since] and len(alpaca.calls) == 2
    prices.daily_bars(["NVDA", "GS"], 30)                                   # 4 companies > cap of 3
    assert set(prices._prices) == {"AAPL", "NVDA", "GS"}                    # least recently used left
    prices.cfg = settings(max_age=0)                                        # everything kept is too old
    prices.daily_bars(["GS"], 30)
    assert alpaca.calls[-1] == ["GS"]
    assert PriceService(alpaca, settings(max_symbols=1)).daily_bars(["IPO", "ZZZZ"], 30)["ZZZZ"] == []   # over the cap: all returned


def test_earlier_days_are_shared_through_storage_for_the_day():
    """Another server copy (or the precompute) reads earlier days from storage and only asks
    Alpaca for today's bar; a longer history, or a new day, downloads again."""
    first = PriceService(Market())
    downloaded = first.daily_bars(["AAPL", "MSFT"], 30)
    kept = storage.read_json("algorithms/prices/AAPL.json")
    assert kept["day"] == clock.market_today().isoformat() and kept["days"] == 30
    assert all(d < clock.market_today().toordinal() for d, *_ in kept["bars"])   # earlier days only
    alpaca = Market()
    again = PriceService(alpaca).daily_bars(["AAPL", "MSFT"], 30)
    assert again == downloaded and alpaca.calls == [["AAPL", "MSFT"]]          # today's bar, one call
    PriceService(alpaca).daily_bars(["AAPL"], 90)                              # longer: stored copy too short
    assert storage.read_json("algorithms/prices/AAPL.json")["days"] == 90
    storage.write_json("algorithms/prices/MSFT.json", {**kept, "day": "2000-01-03"})
    PriceService(Market()).daily_bars(["MSFT"], 30)                               # yesterday's copy: downloaded
    assert storage.read_json("algorithms/prices/MSFT.json")["day"] == clock.market_today().isoformat()


def test_kept_prices_never_wait_for_another_download():
    alpaca = Market(gated={"MSFT"})
    prices = PriceService(alpaca)
    prices.daily_bars(["AAPL"], 30)
    big_scan = in_thread(lambda: prices.daily_bars(["MSFT"], 30))
    assert alpaca.started.wait(5)                                           # MSFT is downloading
    assert prices.daily_bars(["AAPL"], 30)["AAPL"]                          # answered meanwhile
    alpaca.go.set()
    big_scan.join(5)
    assert big_scan.result["MSFT"]


def test_two_runs_needing_one_company_download_it_once():
    alpaca = Market(gated={"AAPL"})
    prices = PriceService(alpaca)
    first = in_thread(lambda: prices.daily_bars(["AAPL"], 30))
    assert alpaca.started.wait(5)
    second = in_thread(lambda: prices.daily_bars(["AAPL", "MSFT"], 30))    # MSFT its own, AAPL theirs
    second.join(0.2)
    assert second.is_alive()                                                # waiting for the AAPL download
    alpaca.go.set()
    first.join(5), second.join(5)
    assert sorted(alpaca.calls) == [["AAPL"], ["MSFT"]]
    assert first.result["AAPL"] == second.result["AAPL"] and second.result["MSFT"]
    assert prices._loading == {}


def test_a_failed_download_fails_everyone_waiting_and_leaves_nothing_in_flight():
    alpaca = Market(gated={"AAPL"}, fail=True)
    prices = PriceService(alpaca)
    first = in_thread(lambda: prices.daily_bars(["AAPL"], 30))
    assert alpaca.started.wait(5)
    second = in_thread(lambda: prices.daily_bars(["AAPL"], 30))
    second.join(0.2)
    alpaca.go.set()
    first.join(5), second.join(5)
    assert all(isinstance(t.result, RuntimeError) for t in (first, second))
    assert prices._loading == {} and prices._prices == {}
    with pytest.raises(RuntimeError, match="Alpaca down"):                  # nothing kept: tried again
        prices.daily_bars(["AAPL"], 30)


def test_prices_are_downloaded_once_for_every_algorithm_ratio_and_fund():
    """Changing the algorithm, the ratio or the fund costs no new Alpaca calls."""
    alpaca = Market()
    runs = RunService(prices=PriceService(alpaca))
    spy, dia, xlk = (targets.find(s) for s in ("SPY", "DIA", "XLK"))
    runs.results(Run.of(ALGORITHMS["fibonacci"], spy, {"ratio": 0.618}))   # 5 years of prices
    assert len(alpaca.calls) == 1
    for algo, target, params in [("fibonacci", spy, {"ratio": 0.5}), ("trend_template", spy, {}),
                                 ("rsi2_pullback", dia, {}), ("pe_ratio", xlk, {})]:
        assert "counts" in runs.results(Run.of(catalog.get(algo), target, params))
    assert len(alpaca.calls) == 1                                           # all from memory

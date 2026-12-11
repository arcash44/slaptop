"""
Prices for the algorithms (price_service.py): batched downloads per series, cleaned once and
kept in memory, today's volume only once the session closes, and downloads tracked per company
so runs never wait for companies they don't need.
"""
import math
import threading
from datetime import timedelta

import pandas as pd
import pytest

from backend.core import clock, storage
from backend.features.algorithms import config
from backend.features.algorithms.algorithms import ALGORITHMS, Bar
from backend.features.algorithms.catalog_service import catalog
from backend.features.algorithms.price_service import DAILY, WEEKLY_SPLIT, PriceService, _Prices
from backend.features.algorithms.run import Run
from backend.features.algorithms.service import RunService
from backend.features.algorithms.target_service import targets
from backend.sources.market import market
from fakes import copy_config


class Market:
    """The fake Alpaca's market, counting bars() calls; a download of `gated` waits for `go`.
    The session is over (`closed`) unless told otherwise."""

    def __init__(self, gated=(), fail=False, closed=True):
        self.calls, self.asked, self.gated, self.fail, self.closed = [], [], set(gated), fail, closed
        self.started, self.go = threading.Event(), threading.Event()

    def bars(self, symbols, timeframe, start, end=None, adjust="all"):
        self.calls.append(list(symbols))
        self.asked.append((timeframe, adjust))
        if self.gated & set(symbols):
            self.started.set()
            assert self.go.wait(5)
            if self.fail:
                raise RuntimeError("Alpaca down")
        return market.bars(symbols, timeframe, start, end, adjust)

    def session_closed(self, day):
        return self.closed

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
    one = prices.bars(["AAPL"], 30)                                  # single symbol: no symbol level
    assert set(one) == {"AAPL"} and one["AAPL"][0].close > 0
    many = prices.bars(["MSFT", "NVDA", "ZZZZ"], 30)
    assert many["ZZZZ"] == [] and len(many["MSFT"]) == len(many["NVDA"]) > 10
    assert prices.bars([], 30) == {}


def test_bars_carry_volume_and_each_series_its_own_bars():
    alpaca = Market()
    prices = PriceService(alpaca)
    daily = prices.bars(["AAPL"], 60)["AAPL"]
    weekly = prices.bars(["AAPL"], 60, WEEKLY_SPLIT)["AAPL"]
    assert alpaca.asked == [("1Day", "all"), ("1Week", "split")]       # its timeframe and adjustment
    assert all(b.volume > 0 for b in daily) and len(weekly) < len(daily) / 3
    assert all(b.date.weekday() == 0 for b in weekly)                  # a week's bar is on its Monday
    assert prices.bars(["AAPL"], 60, DAILY)["AAPL"] == daily and len(alpaca.calls) == 2   # each kept
    assert set(prices._prices) == {("daily", "AAPL"), ("weekly-split", "AAPL")}
    assert storage.read_json("algorithms/prices/weekly-split/AAPL.json")["bars"]


@pytest.mark.parametrize("closed", [True, False])
def test_todays_volume_is_known_only_once_the_session_closes(closed):
    """While the market is open, today's volume covers part of the day (and its last minutes come
    from IEX alone): it's None until the close. Earlier days always have theirs."""
    today = clock.market_today()
    earlier, latest = Bar(today - timedelta(days=1), 10, 11, 9, 10, 500.0), Bar(today, 10, 11, 9, 10, 80.0)
    got = PriceService(Market(closed=closed))._partial_today({"AAPL": [earlier, latest]}, today)["AAPL"]
    assert got == [earlier, latest if closed else Bar(today, 10, 11, 9, 10, None)]
    downloaded = PriceService(Market(closed=closed)).bars(["AAPL"], 30)["AAPL"]   # every download does it
    assert all((b.volume is not None) is (closed or b.date < today) for b in downloaded)


def test_prices_are_cleaned_once_as_they_are_kept():
    """Algorithms get clean bars (oldest first, one per date, valid prices): the price service
    cleans them as it keeps them (bars.clean_bars)."""
    day = clock.market_today() - timedelta(days=5)
    good = Bar(day, 10, 11, 9, 10, 500.0)
    dirty = [Bar(day + timedelta(days=1), 10, 11, 9, 10, 100.0), good,
             Bar(day + timedelta(days=2), math.nan, 0, -1, 10, 1.0),    # missing and invalid prices
             Bar(day + timedelta(days=3), 10, 9, 11, 10, 1.0),          # high below low
             Bar(day + timedelta(days=4), 10, 11, 9, 10, -5.0),         # negative volume
             Bar(None, 1, 1, 1, 1, 1.0), None]
    kept = _Prices.pack(dirty, 30).bars(day)
    assert kept == [good, Bar(day + timedelta(days=1), 10, 11, 9, 10, 100.0)]
    unknown = Bar(day, 10, 11, 9, 10, None)                             # today's, while open: kept
    assert _Prices.pack([unknown], 30).bars(day) == [unknown]


def test_no_prices_at_all():
    class Empty(Market):
        def bars(self, *a, **k):
            return pd.DataFrame()
    assert PriceService(Empty()).bars(["AAPL"], 30) == {"AAPL": []}


def test_keeps_the_longest_history_and_a_size_cap():
    alpaca = Market()
    prices = PriceService(alpaca, settings())
    short = prices.bars(["AAPL", "MSFT"], 30)
    assert len(short["AAPL"]) > 10 and alpaca.calls == [["AAPL", "MSFT"]]
    longer = prices.bars(["AAPL"], 90)                                # more history: reloaded
    assert len(longer["AAPL"]) > len(short["AAPL"]) and alpaca.calls[-1] == ["AAPL"]
    since = clock.market_today() - timedelta(days=30)
    sliced = prices.bars(["AAPL"], 30)["AAPL"]                        # shorter: sliced, no download
    assert sliced == [b for b in longer["AAPL"] if b.date >= since] and len(alpaca.calls) == 2
    prices.bars(["NVDA", "GS"], 30)                                   # 4 companies > cap of 3
    assert set(prices._prices) == {("daily", s) for s in ("AAPL", "NVDA", "GS")}   # least recently used left
    prices.cfg = settings(max_age=0)                                        # everything kept is too old
    prices.bars(["GS"], 30)
    assert alpaca.calls[-1] == ["GS"]
    assert PriceService(alpaca, settings(max_symbols=1)).bars(["IPO", "ZZZZ"], 30)["ZZZZ"] == []   # over the cap: all returned


def test_earlier_days_are_shared_through_storage_for_the_day():
    """Another server copy (or the precompute) reads earlier days from storage and only asks
    Alpaca for today's bar; a longer history, or a new day, downloads again."""
    first = PriceService(Market())
    downloaded = first.bars(["AAPL", "MSFT"], 30)
    kept = storage.read_json("algorithms/prices/daily/AAPL.json")
    assert kept["day"] == clock.market_today().isoformat() and kept["days"] == 30
    assert all(d < clock.market_today().toordinal() for d, *_ in kept["bars"])   # earlier days only
    alpaca = Market()
    again = PriceService(alpaca).bars(["AAPL", "MSFT"], 30)
    assert again == downloaded and alpaca.calls == [["AAPL", "MSFT"]]          # today's bar, one call
    PriceService(alpaca).bars(["AAPL"], 90)                              # longer: stored copy too short
    assert storage.read_json("algorithms/prices/daily/AAPL.json")["days"] == 90
    storage.write_json("algorithms/prices/daily/MSFT.json", {**kept, "day": "2000-01-03"})
    PriceService(Market()).bars(["MSFT"], 30)                               # yesterday's copy: downloaded
    assert storage.read_json("algorithms/prices/daily/MSFT.json")["day"] == clock.market_today().isoformat()


def test_kept_prices_never_wait_for_another_download():
    alpaca = Market(gated={"MSFT"})
    prices = PriceService(alpaca)
    prices.bars(["AAPL"], 30)
    big_scan = in_thread(lambda: prices.bars(["MSFT"], 30))
    assert alpaca.started.wait(5)                                           # MSFT is downloading
    assert prices.bars(["AAPL"], 30)["AAPL"]                          # answered meanwhile
    alpaca.go.set()
    big_scan.join(5)
    assert big_scan.result["MSFT"]


def test_two_runs_needing_one_company_download_it_once():
    alpaca = Market(gated={"AAPL"})
    prices = PriceService(alpaca)
    first = in_thread(lambda: prices.bars(["AAPL"], 30))
    assert alpaca.started.wait(5)
    second = in_thread(lambda: prices.bars(["AAPL", "MSFT"], 30))    # MSFT its own, AAPL theirs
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
    first = in_thread(lambda: prices.bars(["AAPL"], 30))
    assert alpaca.started.wait(5)
    second = in_thread(lambda: prices.bars(["AAPL"], 30))
    second.join(0.2)
    alpaca.go.set()
    first.join(5), second.join(5)
    assert all(isinstance(t.result, RuntimeError) for t in (first, second))
    assert prices._loading == {} and prices._prices == {}
    with pytest.raises(RuntimeError, match="Alpaca down"):                  # nothing kept: tried again
        prices.bars(["AAPL"], 30)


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

"""sources/market.py: the web app's door to Alpaca market data (the fake Alpaca in tests)."""
import json
from datetime import timedelta

import numpy as np
import pandas as pd
import pytest

import data_stream as ds

from backend.core import clock

from backend.core.errors import NotFound, UnknownSymbol, UpstreamError
from backend.sources import Company, MarketData, market
from backend.sources.market import _plain


def test_company_from_the_symbol_list():
    assert market.company("aapl") == Company("AAPL", "Apple Inc.", "Apple Inc. Common Stock", "NASDAQ", False)
    spy = market.company("SPY")
    assert spy.is_fund and spy.name == "SPDR S&P 500 ETF Trust"
    assert market.company("ZZZZZZ") is None and market.company("") is None


@pytest.mark.parametrize("kind,message", [
    ("stock", "ZZZ isn't a stock we recognize."),
    ("fund", "ZZZ isn't a fund we recognize."),
    ("stock or fund", "ZZZ isn't a stock or fund we recognize."),
])
def test_an_unknown_ticker_is_one_error_with_its_kind(kind, message):
    with pytest.raises(UnknownSymbol, match=message) as e:
        market.require_company(" zzz ", kind)
    assert isinstance(e.value, NotFound) and e.value.status_code == 404
    assert str(UnknownSymbol("zzz")) == "ZZZ isn't a stock or fund we recognize."
    assert market.require_company("msft").symbol == "MSFT"


def test_fund_search_and_alpaca_calls():
    assert market.search_funds("spdr dow", limit=3)[0]["symbol"] == "DIA"
    assert market.snapshot("AAPL")["price"] > 0 and "is_open" in market.clock()
    assert not market.trading_days(start=pd.Timestamp.now().date() - pd.Timedelta(days=10),
                                   end=pd.Timestamp.now().date()).empty
    assert not market.bars(["AAPL", "MSFT"], "1Day", start="30d").empty
    assert isinstance(market.splits(start="30d"), pd.DataFrame)


def test_bars_are_adjusted_as_asked():
    asked = []

    class Recording:
        def get_bars(self, symbols, timeframe, start, end, adjust):
            asked.append((timeframe, adjust))
            return pd.DataFrame()
    m = MarketData(client=Recording())
    m.bars("AAPL", "1Day", "30d"), m.bars("AAPL", "1Week", "5y", adjust="split")
    assert asked == [("1Day", "all"), ("1Week", "split")]               # dividends too, unless told


class Snapshots:
    """The (fake) data_stream's snapshots, with every request recorded."""
    def __init__(self):
        self.asked = []

    def get_snapshots(self, symbols):
        self.asked.append(list(symbols))
        return ds.get_snapshots(symbols)


def test_snapshots_are_kept_per_stock_and_json_ready():
    m = MarketData(client=Snapshots())
    first = m.snapshots(["AAPL", "MSFT", "NOPE"], max_age=60)
    assert set(first) == {"AAPL", "MSFT"} and first["AAPL"]["price"] > 0       # unknown: left out
    assert json.loads(json.dumps(first)) == first                              # the shared cache holds JSON
    assert isinstance(first["AAPL"]["price_time"], str)
    again = m.snapshots(["MSFT", "NVDA", "NOPE"], max_age=60)                   # e.g. another fund
    assert again["MSFT"] == first["MSFT"] and set(again) == {"MSFT", "NVDA"}
    assert m.ds.asked == [["AAPL", "MSFT", "NOPE"], ["NVDA"]]                   # only what wasn't kept
    m.snapshots(["AAPL", "NVDA"], max_age=60)
    assert len(m.ds.asked) == 2                                                # all kept: no call


def test_a_snapshot_row_becomes_json_ready_values():
    row = pd.Series({"price": np.float64(1.5), "volume": np.int64(300), "bid": float("nan"), "ask": None,
                     "price_time": pd.Timestamp("2026-12-11 10:30", tz="America/New_York"),
                     "minute_time": pd.NaT, "price_source": "iex"})
    assert _plain(row) == {"price": 1.5, "volume": 300, "bid": None, "ask": None,
                          "price_time": "2026-12-11T10:30:00-05:00", "minute_time": None,
                          "price_source": "iex"}


class Clock:
    """A data_stream whose market clock says what a test needs."""
    def __init__(self, is_open, next_open_in_days):
        self.is_open, self.days, self.calls = is_open, next_open_in_days, 0

    def get_clock(self):
        self.calls += 1
        next_open = pd.Timestamp(clock.market_today() + timedelta(days=self.days)).tz_localize("America/New_York")
        return {"is_open": self.is_open, "next_open": next_open + pd.Timedelta(hours=9.5)}


@pytest.mark.parametrize("is_open,next_open_in_days,closed", [
    (True, 1, False),             # trading now
    (False, 0, False),            # before today's open: a pre-market bar isn't a finished day
    (False, 1, True),             # after the close (an early close too: the clock says so)
    (False, 3, True),             # Friday evening, or a holiday
])
def test_todays_session_is_closed_only_by_the_market_clock(is_open, next_open_in_days, closed):
    MarketData.session_closed.cache_clear()
    m = MarketData(client=Clock(is_open, next_open_in_days))
    assert m.session_closed(clock.market_today()) is closed
    assert m.session_closed(clock.market_today()) is closed and m.ds.calls == 1      # asked once a minute
    assert m.session_closed(clock.market_today() - timedelta(days=1)) is True     # earlier days: no call
    assert m.ds.calls == 1


class Broken:
    """A data_stream whose every Alpaca call fails."""
    def __getattr__(self, name):
        def fail(*args, **kwargs):
            raise ConnectionError("Alpaca down")
        return fail


@pytest.mark.parametrize("call", [
    lambda m: m.snapshot("AAPL"), lambda m: m.clock(), lambda m: m.trading_days("2026-01-01", "2026-02-01"),
    lambda m: m.bars("AAPL", "1Day", "30d"), lambda m: m.splits("30d"),
])
def test_a_failed_alpaca_call_is_an_upstream_error(call):
    with pytest.raises(UpstreamError, match="Market data provider error") as e:
        call(MarketData(client=Broken()))
    assert e.value.status_code == 502 and isinstance(e.value.__cause__, ConnectionError)


def test_our_own_errors_pass_through():
    class Refusing:
        def get_snapshot(self, symbol):
            raise NotFound("not here")
    with pytest.raises(NotFound, match="not here"):
        MarketData(client=Refusing()).snapshot("AAPL")


def test_bulk_uses_data_streams_own_budget_lane():
    entered = []

    class Recording:
        def bulk(self):
            entered.append(True)
            return "lane"
    assert MarketData(client=Recording()).bulk() == "lane" and entered == [True]

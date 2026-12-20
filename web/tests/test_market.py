"""sources/market.py: the web app's door to Alpaca market data (the fake Alpaca in tests)."""
import importlib
import json
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

import data_stream as ds

from backend.core import cache, clock
from backend.core import config as site

from backend.core.errors import MarketBusy, MarketNotSetUp, NotFound, UnknownSymbol, UpstreamError
from backend.sources import Company, MarketData, market
from backend.sources.market import _plain
from fakes import freeze_market_time

market_module = importlib.import_module("backend.sources.market")   # `sources.market` is the instance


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
    assert market.snapshots(["AAPL"], max_age=15)["AAPL"]["price"] > 0
    assert market.sessions(clock.market_today())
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


class Ticking:
    """time.time() for sources/market.py, moved forward by the test."""
    def __init__(self):
        self.now = 1_000_000.0

    def time(self):
        return self.now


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


def test_each_caller_decides_how_old_a_kept_snapshot_may_be(monkeypatch):
    ticking = Ticking()
    monkeypatch.setattr(market_module, "time", ticking)
    m = MarketData(client=Snapshots())
    m.snapshots(["AAPL"], max_age=60)                                          # e.g. the funds movers
    ticking.now += 30
    m.snapshots(["AAPL"], max_age=60)
    assert m.ds.asked == [["AAPL"]]                                            # 30 s old: fine for 60 s
    m.snapshots(["AAPL"], max_age=15)                                          # e.g. the stock quote
    assert m.ds.asked == [["AAPL"], ["AAPL"]]                                  # too old for 15 s: refetched
    ticking.now += 10
    m.snapshots(["AAPL"], max_age=60)
    assert len(m.ds.asked) == 2                                                # the refetched one is shared


def test_a_fetched_snapshot_is_kept_as_long_as_its_caller_accepts(monkeypatch):
    ticking = Ticking()
    monkeypatch.setattr(market_module, "time", ticking)
    m = MarketData(client=Snapshots())
    m.snapshots(["AAPL"], max_age=market_module.SNAPSHOT_KEEP_SECONDS * 2)
    ticking.now += market_module.SNAPSHOT_KEEP_SECONDS + 1
    m.snapshots(["AAPL"], max_age=market_module.SNAPSHOT_KEEP_SECONDS * 2)
    assert m.ds.asked == [["AAPL"]]                    # past the minimum, still within what it accepts


def test_entries_an_older_version_kept_are_never_read():
    old_key = "slaptop:snapshot:"                      # before the kept value held {"at", "row"}
    cache.put(old_key + "AAPL", {"price": 1.0}, 60)
    cache.put(old_key + "NOPE", None, 60)
    m = MarketData(client=Snapshots())
    fresh = m.snapshots(["AAPL", "NOPE"], max_age=60)
    assert set(fresh) == {"AAPL"} and fresh["AAPL"]["price"] != 1.0
    assert m.ds.asked == [["AAPL", "NOPE"]]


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
        return {"is_open": self.is_open, "timestamp": pd.Timestamp.now(tz="America/New_York"),
                "next_open": next_open + pd.Timedelta(hours=9.5), "next_close": next_open + pd.Timedelta(hours=16)}


def test_the_market_clock_is_json_ready_and_asked_once_a_minute():
    m = MarketData(client=Clock(False, 3))
    now = m.clock()
    assert now == json.loads(json.dumps(now))                                  # the shared cache holds JSON
    assert set(now) == {"is_open", "next_open", "next_close"} and now["is_open"] is False
    assert now["next_open"].endswith(("-05:00", "-04:00"))                     # New York time, offset kept
    assert m.clock() == now and m.ds.calls == 1


@pytest.mark.parametrize("is_open,next_open_in_days,closed", [
    (True, 1, False),             # trading now
    (False, 0, False),            # before today's open: a pre-market bar isn't a finished day
    (False, 1, True),             # after the close (an early close too: the clock says so)
    (False, 3, True),             # Friday evening, or a holiday
])
def test_todays_session_is_closed_only_by_the_market_clock(is_open, next_open_in_days, closed):
    m = MarketData(client=Clock(is_open, next_open_in_days))
    assert m.session_closed(clock.market_today()) is closed
    assert m.session_closed(clock.market_today()) is closed and m.ds.calls == 1      # the clock is cached
    assert m.session_closed(clock.market_today() - timedelta(days=1)) is True     # earlier days: no call
    assert m.ds.calls == 1


class Calendar:
    """data_stream's trading calendar: Thanksgiving week 2026 (Thursday off, Friday closes at 1 pm)."""
    DAYS = {date(2026, 11, 24): "16:00", date(2026, 11, 25): "16:00", date(2026, 11, 27): "13:00"}

    def __init__(self):
        self.asked = []

    def get_trading_days(self, start, end):
        self.asked.append((start, end))
        return pd.DataFrame([{"date": d, "open": pd.Timestamp(f"{d} 09:30"), "close": pd.Timestamp(f"{d} {close}")}
                             for d, close in self.DAYS.items() if start <= d <= end]).set_index("date")


def test_sessions_come_from_the_calendar_once_an_hour_in_new_york_time():
    m = MarketData(client=Calendar())
    friday = date(2026, 11, 27)
    sessions = m.sessions(friday)
    assert sessions == json.loads(json.dumps(sessions))                         # the shared cache holds JSON
    assert sessions[-1] == {"date": "2026-11-27", "open": "2026-11-27T09:30:00-05:00",
                            "close": "2026-11-27T13:00:00-05:00"}                # the early close
    assert m.sessions(friday) == sessions
    assert m.ds.asked == [(friday - timedelta(days=market_module.SESSIONS_LOOKBACK_DAYS), friday)]   # one call


@pytest.mark.parametrize("now,closed_at", [
    ("2026-11-27 14:00", "2026-11-27 13:00"),       # after Friday's early close
    ("2026-11-27 12:00", "2026-11-25 16:00"),       # Friday before its close: Wednesday's (Thursday's a holiday)
    ("2026-11-26 20:00", "2026-11-25 16:00"),       # the holiday itself
    ("2026-11-25 16:00", "2026-11-25 16:00"),       # the very moment of the close
])
def test_the_last_close_is_the_latest_session_that_has_ended(monkeypatch, now, closed_at):
    freeze_market_time(monkeypatch, now)
    assert MarketData(client=Calendar()).last_close() == pd.Timestamp(closed_at, tz=clock.MARKET_TZ)


def test_the_plans_price_delay():
    assert market.delay_minutes == ds.config.SIP_DELAY_MINUTES


class Actions:
    """data_stream's market-wide corporate actions, as get_corporate_actions shapes them."""
    def __init__(self):
        self.asked = []

    def get_corporate_actions(self, symbols, start, types):
        self.asked.append((symbols, start, types))
        return {
            "cash_dividends": pd.DataFrame({"symbol": ["AAPL", "MSFT"], "rate": [0.25, 0.8],
                                            "ex_date": [date(2026, 12, 10), date(2026, 12, 11)]}),
            "spin_offs": pd.DataFrame({"source_symbol": ["GE"], "new_symbol": ["GEV"],
                                       "ex_date": [date(2026, 12, 9)]}),
            "unit_splits": pd.DataFrame({"old_symbol": ["SPAC.U"], "new_symbol": ["SPAC"],
                                         "effective_date": [date(2026, 12, 8)]}),
            "forward_splits": pd.DataFrame({"symbol": ["AAPL"], "old_rate": [1], "new_rate": [4],
                                            "ex_date": [date(2026, 12, 14)]}),
        }


def test_adjustments_name_each_company_and_day_whatever_the_kind():
    m = MarketData(client=Actions())
    kinds = ("cash_dividend", "spin_off", "unit_split", "forward_split")
    found = m.adjustments_since(date(2026, 12, 5), kinds)
    assert found == {"AAPL": ["2026-12-10", "2026-12-14"], "MSFT": ["2026-12-11"],
                     "GE": ["2026-12-09"], "SPAC.U": ["2026-12-08"]}
    assert m.ds.asked == [(None, date(2026, 12, 5), list(kinds))]              # one market-wide request
    assert m.adjustments_since(date(2026, 12, 5), kinds) == found and len(m.ds.asked) == 1   # kept an hour
    assert json.loads(json.dumps(found)) == found


class Broken:
    """A data_stream whose every Alpaca call fails."""
    def __getattr__(self, name):
        def fail(*args, **kwargs):
            raise ConnectionError("Alpaca down")
        return fail


@pytest.mark.parametrize("call", [
    lambda m: m.snapshots(["AAPL"], 15), lambda m: m.clock(), lambda m: m.sessions(date(2026, 12, 15)),
    lambda m: m.bars("AAPL", "1Day", "30d"), lambda m: m.splits("30d"),
    lambda m: m.adjustments_since(date(2026, 12, 1), ("cash_dividend",)),
])
def test_a_failed_alpaca_call_is_an_upstream_error(call):
    with pytest.raises(UpstreamError, match=site.MARKET_TEXTS["failed"]) as e:
        call(MarketData(client=Broken()))
    assert e.value.status_code == 502 and isinstance(e.value.__cause__, ConnectionError)


def test_no_room_in_the_budget_is_market_busy():
    class Busy:
        def get_snapshots(self, symbols):
            raise ds.RateLimitBusy("no room for 40s")
    with pytest.raises(MarketBusy, match=site.MARKET_TEXTS["busy"]) as e:
        MarketData(client=Busy()).snapshots(["AAPL"], 15)
    assert isinstance(e.value, UpstreamError) and e.value.status_code == 503
    assert not e.value.log_traceback                            # expected under load, not a fault
    assert e.value.retry_after == site.ALPACA_QUICK_MAX_WAIT_SECONDS


def test_no_alpaca_keys_is_market_not_set_up():
    """A copy without keys answers 503 with words saying so, without a traceback in the log."""
    class NoKeys:
        def get_snapshots(self, symbols):
            raise ds.MissingKeys("Alpaca keys not found")
    with pytest.raises(MarketNotSetUp, match=site.MARKET_TEXTS["no_keys"]) as e:
        MarketData(client=NoKeys()).snapshots(["AAPL"], 15)
    assert isinstance(e.value, UpstreamError) and e.value.status_code == 503   # pages degrade as usual
    assert not e.value.log_traceback


class KeyStore:
    """data_stream's key functions: keys_work answers `answer` (or raises it)."""
    def __init__(self, answer):
        self.answer, self.saved = answer, None

    def has_keys(self):
        return self.saved is not None

    def keys_work(self, key, secret):
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def save_keys(self, key, secret):
        self.saved = (key, secret)


def test_alpaca_keys_are_checked_and_kept_through_data_stream():
    store = KeyStore(True)
    m = MarketData(client=store)
    assert not m.has_keys() and m.keys_work("PK", "secret")
    m.save_keys("PK", "secret")
    assert m.has_keys() and store.saved == ("PK", "secret")
    assert not MarketData(client=KeyStore(False)).keys_work("PK", "wrong")


def test_checking_keys_when_alpaca_fails_is_an_upstream_error():
    with pytest.raises(UpstreamError, match=site.MARKET_TEXTS["failed"]):
        MarketData(client=KeyStore(ConnectionError("Alpaca down"))).keys_work("PK", "secret")


class SymbolListLoad:
    """data_stream whose symbol list isn't loaded yet, and whose first load fails with `error`."""
    def __init__(self, error):
        self.error = error

    def get_company(self, symbol):
        raise self.error

    def search_funds(self, query, limit):
        raise self.error


@pytest.mark.parametrize("call", [lambda m: m.company("AAPL"), lambda m: m.search_funds("spdr", 3)])
def test_a_failed_symbol_list_load_is_a_market_error(call):
    """Startup's warm-up failed, so the first lookup loads the list: a failure maps like any
    Alpaca call, never a raw exception (a 500 on every stock, fund and search page)."""
    with pytest.raises(MarketBusy):
        call(MarketData(client=SymbolListLoad(ds.RateLimitBusy("no room"))))
    with pytest.raises(UpstreamError, match=site.MARKET_TEXTS["failed"]) as e:
        call(MarketData(client=SymbolListLoad(RuntimeError("asset list down"))))
    assert not isinstance(e.value, MarketBusy) and e.value.status_code == 502


def test_our_own_errors_pass_through():
    class Refusing:
        def get_snapshots(self, symbols):
            raise NotFound("not here")
    with pytest.raises(NotFound, match="not here"):
        MarketData(client=Refusing()).snapshots(["AAPL"], 15)


def test_bulk_uses_data_streams_own_budget_lane():
    entered = []

    class Recording:
        def bulk(self):
            entered.append(True)
            return "lane"
    assert MarketData(client=Recording()).bulk() == "lane" and entered == [True]

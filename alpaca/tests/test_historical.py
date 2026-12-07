"""data_stream.historical: bars stitched across SIP/IEX, prices at times, closes, ticks."""
from datetime import date, timedelta

import pandas as pd
import pytest

import data_stream as ds
from data_stream import _utils, config, historical
from data_stream_testing import price_at, trading_days


def last_weekday(back=7):
    return trading_days(date.today() - timedelta(days=back), date.today() - timedelta(days=1))[-1]


def test_daily_bars_single_and_multi():
    one = ds.get_bars("AAPL", "1Day", start="30d")
    assert one.index.name == "timestamp" and set(one["feed"]) <= {"sip", "iex"}
    assert {"open", "high", "low", "close", "volume"} <= set(one.columns)
    many = ds.get_daily(["AAPL", "MSFT"], 30)
    assert isinstance(many.index, pd.MultiIndex) and set(many.index.get_level_values(0)) == {"AAPL", "MSFT"}
    assert ds.get_bars("NOPE", "1Day").empty


def test_bars_across_the_iex_boundary_are_not_duplicated():
    df = ds.get_bars("SPY", "1Min", start="1d")
    assert not df.index.duplicated().any()


def test_limit_keeps_the_first_rows():
    df = ds.get_bars("AAPL", "1Day", start="30d", limit=3)
    assert len(df) == 3 and df.index.is_monotonic_increasing


def test_intraday_regular_hours_only():
    day = last_weekday()
    df = ds.get_intraday("AAPL", day, "15Min")
    mins = df.index.hour * 60 + df.index.minute
    assert len(df) == 26 and mins.min() == 570 and mins.max() < 960
    assert len(ds.get_intraday("AAPL", day, "15Min", regular_hours_only=False)) > 26
    multi = ds.get_intraday(["AAPL", "MSFT"], day, "1Hour")
    assert isinstance(multi.index, pd.MultiIndex)
    assert isinstance(ds.get_intraday("AAPL"), pd.DataFrame)       # today (may be empty on weekends)


def test_closes():
    one = ds.get_closes("AAPL", start="10d")
    assert list(one.columns) == ["AAPL"]
    many = ds.get_closes(["MSFT", "AAPL"], start="10d")
    assert list(many.columns) == ["AAPL", "MSFT"]
    assert ds.get_closes("NOPE").empty


def test_price_at_a_time():
    day = last_weekday()
    when = pd.Timestamp(f"{day} 10:30", tz="America/New_York")
    assert ds.get_price_at("AAPL", f"{day} 10:30") == price_at("AAPL", when.to_pydatetime())
    assert ds.get_price_at("NOPE", f"{day} 10:30") is None
    series = ds.get_prices_at("aapl", [f"{day} 10:00", f"{day} 11:00"])
    assert series.name == "AAPL" and series.notna().all()


def test_price_at_recent_time_reads_the_iex_tail(monkeypatch):
    monkeypatch.setattr(_utils, "sip_cutoff", lambda: _utils.now_utc() - timedelta(days=3))
    assert ds.get_price_at("AAPL", last_weekday().isoformat() + " 15:00") > 0


def test_close_on_a_weekend_uses_the_friday_before():
    day = last_weekday(14)
    saturday = day + timedelta(days=(5 - day.weekday()) % 7)
    friday = saturday - timedelta(days=1)
    assert ds.get_close_on("AAPL", saturday) == ds.get_close_on("AAPL", friday)
    assert ds.get_close_on("NOPE", friday) is None


def test_close_on_with_only_later_bars(monkeypatch):
    later = pd.DataFrame({"close": [1.0]}, index=pd.DatetimeIndex([pd.Timestamp("2030-01-02", tz="America/New_York")]))
    monkeypatch.setattr(historical, "get_bars", lambda *a, **k: later)
    assert ds.get_close_on("AAPL", "2025-01-02") is None


def test_change():
    day = last_weekday()
    c = ds.get_change("AAPL", f"{day} 10:00", f"{day} 15:00")
    assert c["change"] == pytest.approx(c["end_price"] - c["start_price"], abs=1e-3)
    assert ds.get_change("NOPE", "5d")["change"] is None


def test_ticks():
    day = last_weekday()
    trades = ds.get_trades("AAPL", f"{day} 10:00", f"{day} 11:00", limit=5)
    assert len(trades) == 5 and {"price", "size"} <= set(trades.columns)
    quotes = ds.get_quote_history(["AAPL", "MSFT"], f"{day} 10:00", f"{day} 10:30")
    assert {"bid_price", "ask_price"} <= set(quotes.columns) and isinstance(quotes.index, pd.MultiIndex)


def test_paid_plan_fetches_one_window(monkeypatch):
    monkeypatch.setattr(config, "IS_PAID", True)
    assert set(ds.get_bars("AAPL", "1Day", start="10d")["feed"]) == {"sip"}

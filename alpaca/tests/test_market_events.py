"""data_stream.market and data_stream.events: clock, calendar, assets, screeners, news, corporate actions."""
from datetime import date, timedelta

import pandas as pd

import data_stream as ds
from data_stream import config


def test_clock_and_calendar():
    clock = ds.get_clock()
    assert isinstance(ds.is_market_open(), bool) and clock["next_open"] > clock["timestamp"]
    days = ds.get_trading_days("2025-12-01", "2025-12-31")
    assert len(days) == 23 and list(days.columns) == ["open", "close"]
    assert len(ds.get_trading_days()) > 15                          # next 30 days from today


def test_assets():
    assert ds.get_asset("aapl")["name"].startswith("Apple")
    every = ds.list_symbols()
    assert "AAPL" in every and "DEAD" not in every and every == sorted(every)
    assert ds.list_symbols("arca") == ["DIA", "MDY", "SPSM", "SPTM", "SPY", "SPYG", "VOO", "XBI", "XLB", "XLC", "XLE",
                                       "XLF", "XLI", "XLK", "XLP", "XLRE", "XLU", "XLV", "XLY", "XSD"]


def test_screeners():
    assert len(ds.get_most_active(5)) == 5
    movers = ds.get_top_movers(3)
    assert len(movers["gainers"]) == 3 and (movers["losers"]["percent_change"] < 0).all()


def test_news():
    df = ds.get_news("NVDA", limit=2)
    assert len(df) == 2 and "content" not in df and str(df["created_at"].dt.tz) == "America/New_York"
    assert "content" in ds.get_news(start="2d", end="now", include_content=True)
    assert len(ds.get_news()) == 3                                  # whole market


def test_news_empty(monkeypatch):
    monkeypatch.setattr(config.news_client(), "get_news", lambda req: pd.DataFrame().pipe(
        lambda df: type("R", (), {"df": df})()))
    assert ds.get_news("AAPL").empty


def test_corporate_actions():
    acts = ds.get_corporate_actions("NVDA", end="now")
    assert list(acts["cash_dividends"]["rate"]) == [0.24, 0.25]     # sorted by ex_date
    assert "id" not in acts["cash_dividends"] and "spin_offs" not in acts
    assert "old_symbol" in acts["name_changes"]                     # no date column: left as is
    assert list(ds.get_dividends("NVDA")["rate"]) == [0.24, 0.25]
    splits = ds.get_splits(["NVDA"])
    assert list(splits["kind"]) == ["reverse_splits", "forward_splits"] and list(splits["ratio"]) == [0.1, 4.0]


def test_market_wide_splits_are_never_cut_short(fake_alpaca, monkeypatch):
    """Market-wide, thousands of splits come back over many pages: none is dropped (the client's
    default limit, 1,000, would keep only the oldest)."""
    monkeypatch.setattr(fake_alpaca.corporate_actions, "market_splits", [
        (f"S{i}", 1, 2, date(2020, 1, 1) + timedelta(days=i)) for i in range(1500)])
    splits = ds.get_splits(None, start="7y")
    assert len(splits) == 1500 and splits["symbol"].iloc[-1] == "S1499"


def test_no_splits(monkeypatch):
    monkeypatch.setattr(ds.events, "get_corporate_actions", lambda *a, **k: {})
    assert ds.get_splits("AAPL").empty

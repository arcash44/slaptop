"""
Live checks against the real Alpaca API (needs keys in alpaca/.env and a network).
Skipped by default; run with:   alpaca/.venv/bin/python -m pytest -m live
About 40 REST calls (well under the 200/min limit). Opens no WebSocket.
"""
import pandas as pd
import pytest

import data_stream as ds

pytestmark = pytest.mark.live
S = ["AAPL", "MSFT", "SPY"]


@pytest.mark.parametrize("name,call,ok", [
    # realtime
    ("get_price", lambda: ds.get_price("AAPL"), lambda x: x > 0),
    ("get_prices", lambda: ds.get_prices(S), lambda x: len(x) == 3),
    ("get_prices iex", lambda: ds.get_prices(S, source="iex"), lambda x: len(x) > 0),
    ("get_last_trades", lambda: ds.get_last_trades(S), lambda x: len(x) == 3),
    ("get_quote", lambda: ds.get_quote("AAPL"), lambda x: x["bid"] is not None),
    ("get_latest_bar", lambda: ds.get_latest_bar("AAPL"), lambda x: x["close"] > 0),
    ("get_snapshots", lambda: ds.get_snapshots(S), lambda x: len(x) == 3),
    # historical
    ("get_bars 1Day 1y", lambda: ds.get_bars("AAPL", "1Day", start="1y"), lambda x: len(x) > 240),
    ("get_bars multi 5Min", lambda: ds.get_bars(S, "5Min", start="3d"), lambda x: isinstance(x.index, pd.MultiIndex)),
    ("get_bars 1Week raw", lambda: ds.get_bars("AAPL", "1Week", start="6mo", adjust="raw"), lambda x: len(x) > 0),
    ("get_intraday past", lambda: ds.get_intraday("AAPL", "2025-11-03", "15Min"), lambda x: len(x) == 26),
    ("get_closes", lambda: ds.get_closes(S, start="90d"), lambda x: list(x.columns) == sorted(S)),
    ("get_price_at past", lambda: ds.get_price_at("AAPL", "2025-11-03 10:30"), lambda x: x > 0),
    ("get_close_on weekend", lambda: ds.get_close_on("AAPL", "2025-11-01"), lambda x: x > 0),
    ("get_trades", lambda: ds.get_trades("AAPL", "2025-11-03 10:00", "2025-11-03 10:01", limit=500), lambda x: len(x) > 0),
    # market
    ("get_clock", ds.get_clock, lambda x: "next_open" in x),
    ("get_trading_days", lambda: ds.get_trading_days("2025-12-20", "2026-01-05"), lambda x: len(x) > 5),
    ("get_asset", lambda: ds.get_asset("AAPL"), lambda x: x["tradable"]),
    ("list_symbols", ds.list_symbols, lambda x: len(x) > 5000),
    ("get_most_active", lambda: ds.get_most_active(5), lambda x: len(x) > 0),
    ("get_top_movers", lambda: ds.get_top_movers(5), lambda x: len(x["gainers"]) > 0),
    # events
    ("get_news", lambda: ds.get_news("AAPL", limit=5), lambda x: len(x) > 0),
    ("get_dividends", lambda: ds.get_dividends("AAPL", "3y"), lambda x: len(x) > 0),
    ("get_splits", lambda: ds.get_splits(["AAPL", "NVDA"], "10y"), lambda x: len(x) > 0),
    # search uses the real asset list
    ("resolve apple", lambda: ds.resolve_symbol("apple"), lambda x: x == "AAPL"),
    ("search_funds vanguard", lambda: ds.search_funds("vanguard s&p 500"), lambda x: x[0]["symbol"] == "VOO"),
])
def test_real_api(name, call, ok):
    assert ok(call()), name


def test_real_responses_feed_the_indicators():
    daily = ds.get_bars("AAPL", "1Day", start="1y")
    assert 0 < ds.summary(daily)["volatility"] < 2
    assert ds.add_indicators(daily)["rsi14"].iloc[-1] > 0

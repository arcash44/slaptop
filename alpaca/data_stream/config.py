"""
Keys, plan settings, and shared API clients.

Everything else in data_stream gets its clients from here, so this is the
only file that knows about credentials.

Keys are read from (first match wins):
  1. Environment variables APCA_API_KEY_ID / APCA_API_SECRET_KEY
  2. The .env file in the alpaca/ folder (one level above this package)

Tests swap the clients for an offline fake with use_clients() (see data_stream_testing, next to this package).

Plan:
  Set ALPACA_PLAN=plus in .env if you upgrade to Algo Trader Plus. Every
  function will then use full-market SIP data in real time automatically.
"""
from __future__ import annotations

import os
import threading
from pathlib import Path

from dotenv import load_dotenv

# ---------------------------------------------------------------- credentials
PACKAGE_DIR = Path(__file__).resolve().parent
ENV_FILE = PACKAGE_DIR.parent / ".env"
load_dotenv(ENV_FILE)  # does not override real environment variables


def _keys() -> tuple[str, str]:
    key, secret = os.getenv("APCA_API_KEY_ID"), os.getenv("APCA_API_SECRET_KEY")
    if not key or not secret:
        raise RuntimeError(
            f"Alpaca keys not found. Fill in APCA_API_KEY_ID and "
            f"APCA_API_SECRET_KEY in {ENV_FILE}"
        )
    return key, secret


# ---------------------------------------------------------------- plan limits
PLAN = os.getenv("ALPACA_PLAN", "basic").lower()  # "basic" (free) or "plus"
IS_PAID = PLAN in ("plus", "algo_trader_plus", "unlimited")

# Free plan: SIP (all exchanges) data must be at least this old.
SIP_DELAY_MINUTES = 0 if IS_PAID else 15
# Free plan: max symbols on one WebSocket connection, and REST calls per minute.
MAX_STREAM_SYMBOLS = None if IS_PAID else 30
REST_CALLS_PER_MINUTE = 10_000 if IS_PAID else 200

MARKET_TZ = "America/New_York"  # all returned timestamps are in this zone


# ---------------------------------------------------------------- clients
# Created once on first use and reused, so calling these repeatedly is free.
# Every client is rate limited (see _ratelimit.py).
# Calls per minute THIS process may make. Your account's limit is shared by every
# process using these keys, so when running several (e.g. 2 web workers), split it:
# ALPACA_RATE_BUDGET=95 each. Default: the whole limit minus a small safety margin.
_BUDGET = int(os.getenv("ALPACA_RATE_BUDGET", REST_CALLS_PER_MINUTE - 5))

_clients: dict = {}
_clients_lock = threading.Lock()


def _client(name: str, build):
    with _clients_lock:
        if name not in _clients:
            from ._ratelimit import install
            _clients[name] = install(build(), _BUDGET)
        return _clients[name]


def use_clients(**clients) -> None:
    """
    Swap API clients for stand-ins, e.g. use_clients(stock=fake, trading=fake).
    stream= takes a factory, called as stream(feed) for each new_stream().
    Used by tests (see data_stream_testing) to run everything offline.
    use_clients() with no arguments goes back to the real Alpaca clients.
    """
    with _clients_lock:
        if not clients:
            _clients.clear()
        _clients.update(clients)


def stock_client():
    """Historical + latest stock data (REST)."""
    from alpaca.data.historical import StockHistoricalDataClient
    return _client("stock", lambda: StockHistoricalDataClient(*_keys()))


def screener_client():
    """Most-active stocks and top movers."""
    from alpaca.data.historical.screener import ScreenerClient
    return _client("screener", lambda: ScreenerClient(*_keys()))


def news_client():
    """News articles (Benzinga), free on all plans."""
    from alpaca.data.historical.news import NewsClient
    return _client("news", lambda: NewsClient(*_keys()))


def corporate_actions_client():
    """Dividends, splits, mergers, spinoffs."""
    from alpaca.data.historical.corporate_actions import CorporateActionsClient
    return _client("corporate_actions", lambda: CorporateActionsClient(*_keys()))


def trading_client():
    """Market clock, calendar, asset list. Uses the paper account (no real money)."""
    from alpaca.trading.client import TradingClient
    return _client("trading", lambda: TradingClient(*_keys(), paper=True))


def new_stream(feed=None):
    """A new WebSocket stream. Not cached: you can only have one open at a time."""
    if "stream" in _clients:                       # a stand-in factory from use_clients(stream=...)
        return _clients["stream"](feed)
    from alpaca.data.live import StockDataStream
    from alpaca.data.enums import DataFeed
    feed = feed or (DataFeed.SIP if IS_PAID else DataFeed.IEX)
    return StockDataStream(*_keys(), feed=feed)

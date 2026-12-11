"""
Alpaca market data, as the web app uses it: the only door from features to data_stream.

Symbol-list lookups (company, search_funds) cost no API call. Every Alpaca call that fails
raises UpstreamError (HTTP 502, logged), so no feature maps market-data errors itself.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from typing import List, Optional

import pandas as pd

import data_stream as ds

from ..core import clock
from ..core.cache import ttl_cache
from ..core.errors import ServiceError, UnknownSymbol, UpstreamError

MARKET_DATA_ERROR = "Market data provider error. Try again shortly."


@dataclass(frozen=True)
class Company:
    """A listed company or fund, from the symbol list."""
    symbol: str
    display_name: str          # the short name pages show ("Apple Inc.")
    name: str                  # the listing's full name (how funds and issuers are recognized)
    exchange: Optional[str]
    is_fund: bool


@contextmanager
def _alpaca_call():
    """Any failure inside becomes UpstreamError; our own errors pass through as they are."""
    try:
        yield
    except ServiceError:
        raise
    except Exception as e:
        raise UpstreamError(MARKET_DATA_ERROR) from e


class MarketData:
    """Companies, prices and the market calendar from Alpaca (data_stream)."""

    def __init__(self, client=ds):
        self.ds = client

    # ---------------------------------------------------------------- the symbol list
    def company(self, symbol: str) -> Optional[Company]:
        """The company or fund with this ticker, or None ("" or unknown)."""
        found = self.ds.get_company(symbol) if symbol else None
        if found is None:
            return None
        name = found.get("name", "")
        return Company(found["symbol"], found["display_name"], name, found.get("exchange"),
                       self.ds.is_fund(name))

    def require_company(self, symbol: str, kind: str = "stock or fund") -> Company:
        """The company with this ticker. Raises UnknownSymbol (HTTP 404)."""
        company = self.company(symbol)
        if company is None:
            raise UnknownSymbol(symbol, kind)
        return company

    def search_funds(self, query: str, limit: int) -> List[dict]:
        """Funds matching typed text, best first: [{symbol, display_name, exchange, score, match}]."""
        return self.ds.search_funds(query, limit=limit)

    # ---------------------------------------------------------------- Alpaca calls
    def snapshot(self, symbol: str) -> dict:
        with _alpaca_call():
            return self.ds.get_snapshot(symbol)

    def snapshots(self, symbols: List[str]) -> pd.DataFrame:
        """Every symbol's latest price and change since the previous close, one row each (index:
        symbol; columns price, change_pct, price_time, ...). 2 Alpaca calls whatever the count."""
        with _alpaca_call():
            return self.ds.get_snapshots(symbols)

    @property
    def delayed(self) -> bool:
        """Whether prices may be delayed (up to 15 minutes) on this Alpaca plan."""
        return not self.ds.config.IS_PAID

    def clock(self) -> dict:
        with _alpaca_call():
            return self.ds.get_clock()

    @ttl_cache(seconds=60)
    def session_closed(self, day: date) -> bool:
        """Whether the trading session of `day` (a market date, New York) is over, from Alpaca's
        market clock, so early closes and holidays are right too. An earlier day is closed; today
        is closed once the market isn't open and its next open is on a later day (before the open,
        it's today: a pre-market bar counts as open). Asked once a minute at most."""
        if day < clock.market_today():
            return True
        now = self.clock()
        return not now["is_open"] and now["next_open"].date() > day

    def trading_days(self, start, end) -> pd.DataFrame:
        with _alpaca_call():
            return self.ds.get_trading_days(start=start, end=end)

    def bars(self, symbols, timeframe: str, start, end=None, adjust: str = "all") -> pd.DataFrame:
        """OHLCV bars; adjust: "all" (splits and dividends, what charts show) or "split" (splits only)."""
        with _alpaca_call():
            return self.ds.get_bars(symbols, timeframe, start=start, end=end, adjust=adjust)

    def splits(self, start) -> pd.DataFrame:
        """Every company's stock splits since `start`."""
        with _alpaca_call():
            return self.ds.get_splits(None, start=start)

    def bulk(self):
        """Calls made inside use their own share of the Alpaca budget (heavy scans), so pages,
        quick calls and other algorithm runs stay fast meanwhile."""
        return self.ds.bulk()


market = MarketData()

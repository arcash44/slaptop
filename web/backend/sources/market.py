"""
Alpaca market data, as the web app uses it: the only door from features to data_stream.

Symbol-list lookups (company, search_funds) cost no API call once the list is loaded; the first
one loads it if startup couldn't. Every Alpaca call, that first load included, runs inside
core/budget.py alpaca_call(): a failure raises UpstreamError (HTTP 502, logged), so no feature
maps market-data errors itself. Two subclasses aren't faults (HTTP 503, not logged): MarketBusy,
when a visitor's quick call found no room in the Alpaca budget in time ("try again in a few
seconds"), and MarketNotSetUp, when this copy has no Alpaca keys yet.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

import data_stream as ds

from ..core import cache, clock
from ..core.budget import alpaca_call
from ..core.cache import ttl_cache
from ..core.errors import UnknownSymbol

# How long Alpaca's market clock answer is reused (sources have no config.py): a session's
# close is known within a minute, at one Alpaca call a minute, for every caller and copy.
CLOCK_CACHE_SECONDS = 60
# The trading calendar (sessions): reused an hour (one Alpaca call an hour for every caller and
# copy), back this many days: enough for the longest intraday chart range (stocks config RANGES,
# 21 sessions) and the last close after any run of holidays. A source can't read a feature's
# config, so test_stocks.py test_the_calendar_lookback_covers_every_intraday_range keeps the two
# in step.
SESSIONS_CACHE_SECONDS = 3600
SESSIONS_LOOKBACK_DAYS = 45
# + SYMBOL: a stock's latest snapshot, shared by every caller and copy. Raise the version whenever
# the kept value's shape changes, so copies on different versions never read each other's entries.
SNAPSHOT_KEY = "slaptop:snapshot:v2:"
# The least time a fetched snapshot is kept: each is kept for the asking caller's max_age or this,
# whichever is longer, so what a 15 s asker fetches (the stock quote, the index row) can be reused
# by a caller accepting older ones (the funds movers, MOVERS_CACHE_SECONDS).
SNAPSHOT_KEEP_SECONDS = 60
# How long the market-wide list of recent corporate actions is reused (adjustments_since): one
# request an hour for every caller and copy; an action is announced well before it takes effect.
ADJUSTMENTS_CACHE_SECONDS = 3600
# Where a corporate action names its company and the day it takes effect (alpaca-py's models):
# most say symbol and ex_date; a spin-off or rights distribution names the parent source_symbol;
# a unit split has old_symbol and an effective_date.
ACTION_SYMBOL_FIELDS = ("symbol", "source_symbol", "old_symbol")
ACTION_DATE_FIELDS = ("ex_date", "effective_date")


@dataclass(frozen=True)
class Company:
    """A listed company or fund, from the symbol list."""
    symbol: str
    display_name: str          # the short name pages show ("Apple Inc.")
    name: str                  # the listing's full name (how funds and issuers are recognized)
    exchange: Optional[str]
    is_fund: bool


def _new_york(wall_clock) -> str:
    """A calendar time (New York wall clock, no zone) as ISO text with New York's offset."""
    return pd.Timestamp(wall_clock).tz_localize(clock.MARKET_TZ).isoformat()


def _plain(row: pd.Series) -> Dict[str, Any]:
    """A snapshot row as JSON-ready values (the shared cache holds JSON)."""
    return {column: _plain_value(value) for column, value in row.items()}


def _plain_value(value: Any) -> Any:
    """Missing (None, NaN, NaT) -> None; a time -> ISO text; a numpy number -> a Python one."""
    if pd.isna(value):
        return None
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    return value.item() if hasattr(value, "item") else value


class MarketData:
    """Companies, prices and the market calendar from Alpaca (data_stream)."""

    def __init__(self, client=ds):
        self.ds = client

    # ---------------------------------------------------------------- Alpaca keys
    def has_keys(self) -> bool:
        """Are there Alpaca keys to use? (No call: it doesn't check that Alpaca accepts them.)"""
        return self.ds.has_keys()

    def keys_work(self, key: str, secret: str) -> bool:
        """Does Alpaca accept these keys? One Alpaca call; False if it refuses them, and any other
        failure is UpstreamError (or MarketBusy), like every Alpaca call."""
        with alpaca_call():
            return self.ds.keys_work(key, secret)

    def save_keys(self, key: str, secret: str) -> None:
        """Keep the keys for this copy (alpaca/.env) and use them from now on, no restart needed."""
        self.ds.save_keys(key, secret)

    # ---------------------------------------------------------------- the symbol list
    def company(self, symbol: str) -> Optional[Company]:
        """The company or fund with this ticker, or None ("" or unknown)."""
        if not symbol:
            return None
        with alpaca_call():
            found = self.ds.get_company(symbol)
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
        with alpaca_call():
            return self.ds.search_funds(query, limit=limit)

    # ---------------------------------------------------------------- Alpaca calls
    def snapshots(self, symbols: List[str], max_age: float) -> Dict[str, dict]:
        """
        Each symbol's latest price and change since the previous close: {symbol: {price,
        change_pct, price_time (ISO, New York), ...}}, JSON-ready; symbols Alpaca doesn't know are
        left out. Each stock's snapshot is kept for every caller and copy (a stock in five funds
        and on its own page is asked for once), and each caller decides how old a kept one may be
        (max_age seconds), so Alpaca is asked only for the rest: 2 calls whatever the count, none
        when all are fresh enough.
        """
        rows, missing = {}, []
        for symbol in symbols:
            found, kept = cache.get(SNAPSHOT_KEY + symbol)
            # Wall-clock time on purpose: kept entries are shared across copies through Redis, and
            # monotonic clocks can't be compared between machines.
            if found and time.time() - kept["at"] <= max_age:
                rows[symbol] = kept["row"]
            else:
                missing.append(symbol)
        if missing:
            with alpaca_call():
                table = self.ds.get_snapshots(missing)
            fetched_at, keep = time.time(), max(max_age, SNAPSHOT_KEEP_SECONDS)
            for symbol in missing:                       # unknown ones are kept too (as None)
                rows[symbol] = _plain(table.loc[symbol]) if symbol in table.index else None
                cache.put(SNAPSHOT_KEY + symbol, {"at": fetched_at, "row": rows[symbol]}, keep)
        return {symbol: row for symbol, row in rows.items() if row is not None}

    @property
    def delayed(self) -> bool:
        """Whether prices may be delayed (up to 15 minutes) on this Alpaca plan."""
        return not self.ds.config.IS_PAID

    @property
    def delay_minutes(self) -> int:
        """How late full-market prices arrive on this Alpaca plan: 15 free, 0 paid."""
        return self.ds.config.SIP_DELAY_MINUTES

    @ttl_cache(seconds=CLOCK_CACHE_SECONDS, prefix="market.clock")
    def clock(self) -> dict:
        """Alpaca's market clock: {"is_open", "next_open", "next_close"} (times as ISO text, New
        York). The one copy every caller reads: one Alpaca call per CLOCK_CACHE_SECONDS at most."""
        with alpaca_call():
            now = self.ds.get_clock()
        return {"is_open": bool(now["is_open"]), "next_open": now["next_open"].isoformat(),
                "next_close": now["next_close"].isoformat()}

    def session_closed(self, day: date) -> bool:
        """Whether the trading session of `day` (a market date, New York) is over, from Alpaca's
        market clock, so early closes and holidays are right too. An earlier day is closed; today
        is closed once the market isn't open and its next open is on a later day (before the open,
        it's today: a pre-market bar counts as open). The ISO time keeps New York's offset, so its
        date is New York's."""
        if day < clock.market_today():
            return True
        now = self.clock()
        return not now["is_open"] and datetime.fromisoformat(now["next_open"]).date() > day

    @ttl_cache(seconds=SESSIONS_CACHE_SECONDS, prefix="market.sessions")
    def sessions(self, day: date) -> List[dict]:
        """
        The trading sessions of the SESSIONS_LOOKBACK_DAYS up to `day` (a market date), oldest
        first, `day`'s own included whether it has started or not: [{"date", "open", "close"}],
        times as ISO text with New York's offset. From Alpaca's calendar, so holidays and early
        closes are right. Kept SESSIONS_CACHE_SECONDS for every caller and copy; a new day is a
        new key.
        """
        with alpaca_call():
            days = self.ds.get_trading_days(start=day - timedelta(days=SESSIONS_LOOKBACK_DAYS), end=day)
        return [{"date": str(d), "open": _new_york(r["open"]), "close": _new_york(r["close"])}
                for d, r in days.iterrows()]

    def last_close(self) -> datetime:
        """When the latest session that has ended closed (New York), early closes included."""
        now = clock.market_now()
        closes = (datetime.fromisoformat(s["close"]) for s in self.sessions(now.date()))
        return max(close for close in closes if close <= now)

    def bars(self, symbols, timeframe: str, start, end=None, adjust: str = "all") -> pd.DataFrame:
        """OHLCV bars; adjust: "all" (splits and dividends, what charts show) or "split" (splits only)."""
        with alpaca_call():
            return self.ds.get_bars(symbols, timeframe, start=start, end=end, adjust=adjust)

    def splits(self, start) -> pd.DataFrame:
        """Every company's stock splits since `start`."""
        with alpaca_call():
            return self.ds.get_splits(None, start=start)

    @ttl_cache(seconds=ADJUSTMENTS_CACHE_SECONDS, prefix="market.adjustments")
    def adjustments_since(self, start: date, kinds: Tuple[str, ...]) -> Dict[str, List[str]]:
        """
        Every company with a corporate action of these kinds (alpaca-py CorporateActionsType
        values, e.g. "cash_dividend", "forward_split") taking effect on or after `start` (a market
        date), announced ones still to come included: {symbol: [effective date, ISO, ...]}. One
        market-wide request (1 call per 1,000 actions), kept ADJUSTMENTS_CACHE_SECONDS for every
        caller and copy.
        """
        with alpaca_call():
            groups = self.ds.get_corporate_actions(None, start=start, types=list(kinds))
        found: Dict[str, List[str]] = {}
        for table in groups.values():
            symbols = table[next(c for c in ACTION_SYMBOL_FIELDS if c in table)]
            days = table[next(c for c in ACTION_DATE_FIELDS if c in table)]
            for symbol, day in zip(symbols, days):
                found.setdefault(str(symbol), []).append(pd.Timestamp(day).date().isoformat())
        return found

    def bulk(self):
        """Calls made inside use their own share of the Alpaca budget (heavy scans), so pages,
        quick calls and other algorithm runs stay fast meanwhile."""
        return self.ds.bulk()


market = MarketData()

"""
Historical prices: "what was it at / between these times?"

Free plan handling (automatic):
  - Anything older than 15 minutes comes from SIP (all exchanges, most accurate).
  - The most recent 15 minutes comes from IEX and is stitched on the end.
  So you can ask for "the last 5 days up to right now" and it just works.
  Every result has a "feed" column ("sip" or "iex") so you can tell them apart:
  IEX rows have accurate prices but much lower volume. Drop them with
  df[df.feed == "sip"] if you need consistent volume.

Times can be datetimes, dates, strings like "2025-11-03 10:30" (New York time),
or relative strings like "30m", "2h", "5d", "3w", "now", "today".

All DataFrames are indexed by timestamp in New York time. With several symbols,
the index is (symbol, timestamp); use df.loc["AAPL"] to pick one.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Iterable, Optional

import pandas as pd
from alpaca.common.enums import Sort
from alpaca.data.enums import Adjustment
from alpaca.data.requests import StockBarsRequest, StockQuotesRequest, StockTradesRequest

from ._utils import (
    ET, TimeLike, Symbols, as_list, now_utc, parse_timeframe, tidy, time_windows, to_utc,
)
from .config import stock_client


# ---------------------------------------------------------------- core fetch
def _fetch(kind: str, symbols: Symbols, start, end, limit=None, sort=None, **extra) -> pd.DataFrame:
    """Fetch bars/trades/quotes across the SIP/IEX windows and stitch together."""
    syms = as_list(symbols)
    start_utc = to_utc(start)
    end_utc = to_utc(end) if end is not None else now_utc()
    request_cls, method = {
        "bars": (StockBarsRequest, stock_client().get_stock_bars),
        "trades": (StockTradesRequest, stock_client().get_stock_trades),
        "quotes": (StockQuotesRequest, stock_client().get_stock_quotes),
    }[kind]

    frames = []
    windows = time_windows(start_utc, end_utc)
    if sort == Sort.DESC:
        windows = windows[::-1]  # newest window first so `limit` keeps the newest rows
    for w_start, w_end, feed in windows:
        req = request_cls(symbol_or_symbols=syms, start=w_start, end=w_end,
                          feed=feed, limit=limit, sort=sort, **extra)
        df = method(req).df
        if not df.empty:
            df["feed"] = feed.value  # "sip" = all exchanges, "iex" = recent tail (IEX volume only)
            frames.append(df)
            if limit and sort == Sort.DESC and len(syms) == 1:
                break  # already have the newest `limit` rows
    if not frames:
        return pd.DataFrame()
    df = pd.concat(frames)
    if kind == "bars":  # a bar on the SIP/IEX boundary can appear twice; keep the SIP one
        df = df[~df.index.duplicated(keep="first")]
    df = tidy(df, single=len(syms) == 1)
    if limit and len(syms) == 1:
        df = df.tail(limit) if sort == Sort.DESC else df.head(limit)
    return df


# ---------------------------------------------------------------- bars (OHLCV)
def get_bars(
    symbols: Symbols,
    timeframe="1Day",
    start: TimeLike = "30d",
    end: Optional[TimeLike] = None,
    limit: Optional[int] = None,
    adjust: str = "all",
) -> pd.DataFrame:
    """
    OHLCV candles. The workhorse for trends and indicators.

    timeframe: "1Min", "5Min", "15Min", "30Min", "1Hour", "4Hour", "1Day", "1Week", "1Month"
    start/end: when (end defaults to now)
    adjust:    "all" (splits + dividends, best for analysis), "split", "dividend", or "raw"

    Columns: open, high, low, close, volume, trade_count, vwap, feed

    Cost: 1 API call per 10,000 bars (e.g. 1 year of daily bars = 1 call,
    1 year of 1-minute bars with extended hours = ~25 calls).

        get_bars("AAPL", "1Day", start="1y")
        get_bars(["AAPL", "MSFT"], "5Min", start="2025-11-03 09:30", end="2025-11-03 16:00")
    """
    return _fetch("bars", symbols, start, end, limit=limit,
                  timeframe=parse_timeframe(timeframe), adjustment=Adjustment(adjust))


def get_daily(symbols: Symbols, days: int = 30, adjust: str = "all") -> pd.DataFrame:
    """Daily candles for the last `days` calendar days."""
    return get_bars(symbols, "1Day", start=f"{days}d", adjust=adjust)


def get_intraday(symbols: Symbols, day: Optional[TimeLike] = None, timeframe="1Min",
                 regular_hours_only: bool = True) -> pd.DataFrame:
    """
    Intraday candles for a single trading day (default: today).
    regular_hours_only=True keeps 9:30am-4:00pm ET; False includes pre/after-market.
    """
    day_start = to_utc(pd.Timestamp(day).date() if day else datetime.now(ET).date())
    df = get_bars(symbols, timeframe, start=day_start, end=min(day_start + timedelta(days=1), now_utc()))
    if regular_hours_only and not df.empty:
        ts = df.index.get_level_values("timestamp") if isinstance(df.index, pd.MultiIndex) else df.index
        mins = ts.hour * 60 + ts.minute
        df = df[(mins >= 9 * 60 + 30) & (mins < 16 * 60)]
    return df


def get_closes(symbols: Symbols, timeframe="1Day", start: TimeLike = "1y", end=None) -> pd.DataFrame:
    """
    Just closing prices, one column per symbol. The easiest input for
    comparisons and correlation:  get_closes(["AAPL", "MSFT", "SPY"]).corr()
    """
    df = get_bars(symbols, timeframe, start=start, end=end)
    if df.empty:
        return df
    if not isinstance(df.index, pd.MultiIndex):
        return df[["close"]].rename(columns={"close": as_list(symbols)[0]})
    return df["close"].unstack(level="symbol")


# ---------------------------------------------------------------- price at a time
def get_price_at(symbol: str, when: TimeLike) -> Optional[float]:
    """
    Price of the last trade at or before `when`.
        get_price_at("AAPL", "2025-11-03 10:30")   # 10:30am New York time
        get_price_at("AAPL", "2h")                  # two hours ago
    Looks back up to 7 days, so weekends/holidays return the last trade before them.
    """
    when_utc = to_utc(when)
    df = _fetch("trades", symbol, when_utc - timedelta(days=7), when_utc, limit=1, sort=Sort.DESC)
    return float(df["price"].iloc[-1]) if not df.empty else None


def get_prices_at(symbol: str, times: Iterable[TimeLike]) -> pd.Series:
    """
    get_price_at for several times. Returns a Series indexed by the times you asked for.
    Costs 1 API call per time. For many evenly spaced times, get_bars() is far cheaper.
    """
    times = list(times)
    return pd.Series({t: get_price_at(symbol, t) for t in times}, name=symbol.upper())


def get_close_on(symbol: str, day: TimeLike) -> Optional[float]:
    """Official daily close for a date (or the last trading day before it)."""
    d = pd.Timestamp(day).date()
    df = get_bars(symbol, "1Day", start=to_utc(d) - timedelta(days=7), end=to_utc(d) + timedelta(days=1))
    if df.empty:
        return None
    df = df[df.index.date <= d]
    return float(df["close"].iloc[-1]) if not df.empty else None


def get_change(symbol: str, start: TimeLike, end: TimeLike = "now") -> dict:
    """
    How much a stock moved between two times.
    -> {"start_price", "end_price", "change", "change_pct"}
    """
    a, b = get_price_at(symbol, start), get_price_at(symbol, end)
    if a is None or b is None:
        return {"start_price": a, "end_price": b, "change": None, "change_pct": None}
    return {"start_price": a, "end_price": b, "change": round(b - a, 4),
            "change_pct": round((b / a - 1) * 100, 3)}


# ---------------------------------------------------------------- raw ticks
def get_trades(symbols: Symbols, start: TimeLike = "15m", end: Optional[TimeLike] = None,
               limit: Optional[int] = 10_000) -> pd.DataFrame:
    """
    Every individual trade (tick data). Columns: price, size, exchange, conditions, ...
    Can be huge for busy stocks, so `limit` defaults to 10,000. Pass None for all.
    """
    return _fetch("trades", symbols, start, end, limit=limit)


def get_quote_history(symbols: Symbols, start: TimeLike = "5m", end: Optional[TimeLike] = None,
                      limit: Optional[int] = 10_000) -> pd.DataFrame:
    """Every bid/ask update. Columns: bid_price, bid_size, ask_price, ask_size, ... Very high volume."""
    return _fetch("quotes", symbols, start, end, limit=limit)

"""
Internal helpers: time parsing, timeframe parsing, feed selection, and
DataFrame cleanup. You normally won't import from here directly.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Iterable, List, Union
from zoneinfo import ZoneInfo

import pandas as pd
from alpaca.data.enums import DataFeed
from alpaca.data.timeframe import TimeFrame, TimeFrameUnit

from . import config

ET = ZoneInfo(config.MARKET_TZ)

TimeLike = Union[datetime, date, str, pd.Timestamp]
Symbols = Union[str, Iterable[str]]


# ---------------------------------------------------------------- time
def to_utc(t: TimeLike) -> datetime:
    """
    Turn almost anything into a UTC datetime.

    Naive datetimes and strings are treated as US/Eastern (market time), so
    "2025-11-03 10:30" means 10:30am New York. A bare date means midnight ET.
    Strings can also be relative: "now", "today", "30m", "2h", "5d", "3w", "6mo", "1y".
    """
    if isinstance(t, str):
        s = t.strip().lower()
        if s == "now":
            return now_utc()
        if s == "today":
            return datetime.combine(datetime.now(ET).date(), datetime.min.time(), ET).astimezone(timezone.utc)
        num = "".join(c for c in s if c.isdigit())
        unit = s[len(num):] if num and s.startswith(num) else ""
        minutes_per = {"m": 1, "min": 1, "h": 60, "d": 1440, "w": 10080, "mo": 43200, "y": 525600}
        if unit in minutes_per:
            return now_utc() - timedelta(minutes=int(num) * minutes_per[unit])
        t = pd.Timestamp(t)
    if isinstance(t, pd.Timestamp):
        t = t.to_pydatetime()
    if isinstance(t, date) and not isinstance(t, datetime):
        t = datetime.combine(t, datetime.min.time())
    if t.tzinfo is None:
        t = t.replace(tzinfo=ET)
    return t.astimezone(timezone.utc)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def sip_cutoff() -> datetime:
    """Latest moment you're allowed to request SIP data for on your plan."""
    return now_utc() - timedelta(minutes=config.SIP_DELAY_MINUTES, seconds=30 if config.SIP_DELAY_MINUTES else 0)


# ---------------------------------------------------------------- timeframes
_TF_UNITS = {
    "min": TimeFrameUnit.Minute, "minute": TimeFrameUnit.Minute, "t": TimeFrameUnit.Minute,
    "h": TimeFrameUnit.Hour, "hour": TimeFrameUnit.Hour,
    "d": TimeFrameUnit.Day, "day": TimeFrameUnit.Day,
    "w": TimeFrameUnit.Week, "week": TimeFrameUnit.Week,
    "m": TimeFrameUnit.Minute, "mo": TimeFrameUnit.Month, "month": TimeFrameUnit.Month,
}


def parse_timeframe(tf: Union[str, TimeFrame]) -> TimeFrame:
    """'1Min', '5Min', '15Min', '1Hour', '4Hour', '1Day', '1Week', '1Month' -> TimeFrame."""
    if isinstance(tf, TimeFrame):
        return tf
    s = tf.strip().lower()
    num = "".join(c for c in s if c.isdigit()) or "1"
    unit = s[len(num):] if s.startswith(num) else s
    if unit not in _TF_UNITS:
        raise ValueError(f"Unknown timeframe {tf!r}. Try '1Min', '5Min', '1Hour', '1Day', '1Week', '1Month'.")
    return TimeFrame(int(num), _TF_UNITS[unit])


# ---------------------------------------------------------------- symbols / feeds
def as_list(symbols: Symbols) -> List[str]:
    if isinstance(symbols, str):
        return [s.strip().upper() for s in symbols.split(",") if s.strip()]
    return [s.upper() for s in symbols]


def realtime_feed() -> DataFeed:
    """Best feed for live data on your plan."""
    return DataFeed.SIP if config.IS_PAID else DataFeed.IEX


def time_windows(start: datetime, end: datetime):
    """
    Split [start, end] into (start, end, feed) pieces your plan allows:
    full-market SIP for anything older than the delay, IEX for the recent tail.
    """
    if config.IS_PAID:
        return [(start, end, DataFeed.SIP)]
    cutoff = sip_cutoff()
    if end <= cutoff:
        return [(start, end, DataFeed.SIP)]
    if start >= cutoff:
        return [(start, end, DataFeed.IEX)]
    return [(start, cutoff, DataFeed.SIP), (cutoff, end, DataFeed.IEX)]


# ---------------------------------------------------------------- dataframes
def tidy(df: pd.DataFrame, single: bool) -> pd.DataFrame:
    """Convert timestamps to Eastern time; drop the symbol level for one symbol."""
    if df is None or df.empty:
        return pd.DataFrame()
    if isinstance(df.index, pd.MultiIndex):
        ts = df.index.get_level_values("timestamp").tz_convert(ET)
        df.index = pd.MultiIndex.from_arrays([df.index.get_level_values("symbol"), ts], names=["symbol", "timestamp"])
        if single:
            df = df.droplevel("symbol")
    else:
        df.index = df.index.tz_convert(ET)
    return df.sort_index()


def model_to_dict(obj) -> dict:
    """Alpaca response object -> plain dict with ET timestamps."""
    if obj is None:
        return {}
    d = obj.model_dump() if hasattr(obj, "model_dump") else dict(obj)
    for k, v in d.items():
        if isinstance(v, datetime):
            d[k] = v.astimezone(ET)
    return d

"""
Stocks logic: the only file in this feature that calls the data layer (data_stream, Alpaca).
Returns plain dicts (JSON-ready), so the page and the API show exactly the same data.

    find_company(symbol)          company info (+ is_fund), or None if not a known ticker
    get_quote_summary(symbol)     the page header: price, change, market status
    get_chart(symbol, range_key)  chart series, per-day table and range summary
    RANGES, available_ranges()    the chart ranges (listed in config.py)
    market_data()                 turns a market-data failure into UpstreamError (HTTP 502)

Chart ranges: intraday ranges count trading sessions; daily ranges start from a date
("ytd" = Jan 1, "1y" = a year ago). The range change is measured from the close just BEFORE
the range starts, so the 1D change matches the "today" change in the page header.
"""
from __future__ import annotations

import re
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timedelta
from typing import Dict, List, Optional

import pandas as pd

import data_stream as ds

from ...core.cache import ttl_cache
from ...core.errors import UpstreamError
from . import config
from .config import ChartRange

MARKET_DATA_ERROR = "Market data provider error. Try again shortly."


# ---------------------------------------------------------------- companies and errors
def find_company(symbol: str) -> Optional[dict]:
    company = ds.get_company(symbol)
    return {**company, "is_fund": ds.is_fund(company.get("name", ""))} if company else None


@contextmanager
def market_data():
    """Wrap Alpaca calls: any failure becomes UpstreamError (logged, shown as a friendly 502)."""
    try:
        yield
    except Exception as e:
        raise UpstreamError(MARKET_DATA_ERROR) from e


# ---------------------------------------------------------------- quote (page header)
def _num(x) -> Optional[float]:
    try:
        return None if x is None or x != x else float(x)  # x != x catches NaN
    except (TypeError, ValueError):
        return None


@ttl_cache(seconds=config.CLOCK_CACHE_SECONDS)
def market_clock() -> dict:
    c = ds.get_clock()
    return {"is_open": c["is_open"], "next_open": c["next_open"].isoformat(),
            "next_close": c["next_close"].isoformat()}


def price_status(price_time: Optional[datetime], source: Optional[str], is_open: bool) -> str:
    """Human label for how current the price is: 'Live', 'After hours · delayed 15 min', ..."""
    if price_time is None:
        return ""
    minutes = price_time.hour * 60 + price_time.minute
    if is_open:
        session = "Live"
    elif minutes >= 16 * 60:
        session = "After hours"
    elif minutes < 9 * 60 + 30:
        session = "Pre-market"
    else:
        session = "At close"
    if source == "delayed_sip":
        session += " · delayed 15 min"
    elif source == "iex":
        session += " · IEX"
    return session


@ttl_cache(seconds=config.QUOTE_CACHE_SECONDS)
def get_quote_summary(symbol: str) -> dict:
    """Header data for one ticker. Costs 2 Alpaca calls, cached briefly."""
    company = ds.get_company(symbol) or {"symbol": symbol, "display_name": symbol, "exchange": None}
    snap = ds.get_snapshot(symbol)
    clock = market_clock()
    price_time = snap.get("price_time")
    if price_time is not None and price_time != price_time:  # NaT
        price_time = None
    return {
        "symbol": company["symbol"],
        "name": company["display_name"],
        "exchange": company.get("exchange"),
        "price": _num(snap.get("price")),
        "change": _num(snap.get("change")),
        "change_pct": _num(snap.get("change_pct")),
        "prev_close": _num(snap.get("prev_close")),
        "open": _num(snap.get("open")),
        "high": _num(snap.get("high")),
        "low": _num(snap.get("low")),
        "volume": _num(snap.get("volume")),
        "price_time": price_time.isoformat() if price_time else None,
        "price_source": snap.get("price_source"),
        "status": price_status(price_time, snap.get("price_source"), clock["is_open"]),
        "market_open": clock["is_open"],
    }


# ---------------------------------------------------------------- chart
MARKET_TZ = "America/New_York"


# Ranges by key, in button order. Edit the list in config.py.
RANGES: Dict[str, ChartRange] = {r.key: r for r in config.RANGES}


def _spec(r: ChartRange) -> dict:
    return {**asdict(r), "intraday": r.intraday}


def available_ranges() -> List[dict]:
    return [_spec(r) for r in RANGES.values()]


def recent_sessions(n: int) -> List[dict]:
    """The last n trading sessions that have started: [{date, open, close}] in New York time."""
    now = pd.Timestamp.now(tz=MARKET_TZ).tz_localize(None)
    return [{"date": s["date"], "open": pd.Timestamp(s["open"]), "close": pd.Timestamp(s["close"])}
            for s in _calendar(n) if pd.Timestamp(s["open"]) <= now]


@ttl_cache(seconds=config.CALENDAR_CACHE_SECONDS)
def _calendar(n: int) -> List[dict]:
    """The last n trading days up to today, times as ISO text (cached values stay JSON-ready)."""
    now = pd.Timestamp.now(tz=MARKET_TZ).tz_localize(None)
    days = ds.get_trading_days(start=(now - timedelta(days=n * 2 + 10)).date(), end=now.date())
    days = days[pd.to_datetime(days["open"]) <= now]
    return [{"date": str(d), "open": pd.Timestamp(r["open"]).isoformat(),
             "close": pd.Timestamp(r["close"]).isoformat()} for d, r in days.tail(n).iterrows()]


def _wall_clock_epoch(index: pd.DatetimeIndex) -> List[int]:
    """
    Seconds since epoch of the New York *wall-clock* time. The chart library shows
    times in UTC, so this makes 9:30 display as 9:30 regardless of the viewer's zone.
    """
    return index.tz_localize(None).as_unit("s").asi8.tolist()      # whole seconds, whatever unit pandas used


def _range_start(spec: ChartRange) -> Optional[pd.Timestamp]:
    """First moment of the range, in New York time (naive)."""
    if spec.intraday:
        sessions = recent_sessions(spec.sessions)
        return sessions[0]["open"] if sessions else None
    now = pd.Timestamp.now(tz=MARKET_TZ).tz_localize(None)
    if spec.start == "ytd":
        return pd.Timestamp(year=now.year, month=1, day=1)
    years = re.fullmatch(r"(\d+)y", spec.start)               # "1y", "5y", ...: N years back
    return now.normalize() - pd.DateOffset(years=int(years.group(1))) if years else None


def _add_official_closes(points: List[dict], sessions: List[dict], daily: pd.DataFrame) -> List[dict]:
    """
    End each finished session on its official closing price (the closing auction),
    which the last intraday bar misses. Keeps the line consistent with the range change.
    """
    closes = {str(ts.date()): float(c) for ts, c in zip(daily.index, daily["close"])}
    now = pd.Timestamp.now(tz=MARKET_TZ).tz_localize(None)
    extra = []
    for s in sessions:
        if s["close"] <= now and s["date"] in closes:
            t = int(s["close"].value // 10**9)        # wall-clock epoch (.value is always nanoseconds)
            extra.append({"time": t, "value": round(closes[s["date"]], 4)})
    merged = {p["time"]: p for p in points}
    merged.update({p["time"]: p for p in extra})
    return [merged[t] for t in sorted(merged)]


def _empty(symbol: str, spec: ChartRange) -> dict:
    return {"symbol": symbol, "range": _spec(spec), "points": [], "days": [], "summary": None}


@ttl_cache(seconds=config.CHART_CACHE_SECONDS)
def get_chart(symbol: str, range_key: str) -> dict:
    """Price series plus a per-day table and range summary for one ticker and range."""
    spec = RANGES[range_key]
    start = _range_start(spec)
    if start is None:
        return _empty(symbol, spec)

    # Official daily bars, from a little before the range so we know the prior close.
    daily = ds.get_bars(symbol, "1Day", start=(start.normalize() - pd.Timedelta(days=10)).to_pydatetime(), end="now")
    if daily.empty:
        return _empty(symbol, spec)
    day_dates = daily.index.tz_localize(None).normalize()
    before, inside = daily[day_dates < start.normalize()], daily[day_dates >= start.normalize()]
    if inside.empty:
        return _empty(symbol, spec)

    if spec.intraday:
        bars = ds.get_bars(symbol, spec.timeframe, start=start.to_pydatetime(), end="now")
        if bars.empty:
            return _empty(symbol, spec)
        # keep only bars inside each session's open/close (handles early closes)
        local = bars.index.tz_localize(None)
        keep = pd.Series(False, index=bars.index)
        for s in recent_sessions(spec.sessions):
            keep |= (local >= s["open"]) & (local < s["close"])
        bars = bars[keep.values]
    else:
        bars = inside
    if bars.empty:
        return _empty(symbol, spec)

    points = [{"time": t, "value": round(float(v), 4)}
              for t, v in zip(_wall_clock_epoch(bars.index), bars["close"])]
    if spec.intraday:
        points = _add_official_closes(points, recent_sessions(spec.sessions), inside)
    days = [{"date": str(ts.date()), **{k: round(float(row[k]), 4) for k in ("open", "high", "low", "close", "volume")}}
            for ts, row in inside.iterrows()]

    # Change: close before the range -> latest close (falls back to the first open).
    first = float(before["close"].iloc[-1]) if not before.empty else float(inside["open"].iloc[0])
    last = float(inside["close"].iloc[-1])
    return {
        "symbol": symbol,
        "range": _spec(spec),
        "points": points,
        "days": days,
        "summary": {
            "start": round(first, 4), "end": round(last, 4),
            "change": round(last - first, 4), "change_pct": round((last / first - 1) * 100, 3),
            "high": round(float(bars["high"].max()), 4), "low": round(float(bars["low"].min()), 4),
        },
        "generated_at": pd.Timestamp.now(tz=MARKET_TZ).isoformat(),
    }

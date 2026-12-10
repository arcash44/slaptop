"""
Stocks logic: a ticker's company, price header and chart, and what the stock page shows. Every
answer is JSON-ready, so the page and the API show exactly the same data. Market data comes
from sources/market.py, whose failures are already UpstreamError (HTTP 502).

Chart ranges (config.RANGES): intraday ranges count trading sessions; daily ranges start from a
date ("ytd" = Jan 1, "1y" = a year ago). The range change is measured from the close just BEFORE
the range starts, so the 1D change matches the "today" change in the page header.
"""
from __future__ import annotations

import logging
import re
from dataclasses import asdict
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple

import pandas as pd
from fastapi import Request

from ...core import clock, navigation
from ...core.cache import ttl_cache
from ...core.errors import BadRequest, UpstreamError
from ...core.navigation import Page
from ...sources import Company, MarketData, market
from . import config
from .config import ChartRange

log = logging.getLogger(__name__)


class StocksService:
    """A ticker's page data: company, price header, chart, and the page itself."""

    def __init__(self, market: MarketData = market, cfg=config):
        self.market, self.cfg = market, cfg

    # ---------------------------------------------------------------- chart ranges
    @property
    def ranges(self) -> Dict[str, ChartRange]:
        """The chart ranges by key, in button order (config.RANGES)."""
        return {r.key: r for r in self.cfg.RANGES}

    def range_options(self) -> List[dict]:
        return [_spec(r) for r in self.ranges.values()]

    def range(self, key: Optional[str]) -> ChartRange:
        """The range with this key (None: the default). Raises BadRequest for an unknown key."""
        key = key or self.cfg.DEFAULT_RANGE
        if key not in self.ranges:
            raise BadRequest(f"Unknown range {key!r}. Options: {', '.join(self.ranges)}")
        return self.ranges[key]

    def canonical_range(self, key: str) -> str:
        """The range as page URLs spell it: "" for the default or an unknown key (left out)."""
        return key if key in self.ranges and key != self.cfg.DEFAULT_RANGE else ""

    # ---------------------------------------------------------------- the page
    def page(self, request: Request, symbol: str, range_key: str) -> Optional[Page]:
        """
        /stock/<TICKER>?range=: name, price header and chart; None if it isn't a ticker (the
        route treats it as a search). Canonical: the ticker's own spelling, a known range in
        lowercase, the default left out. If the price can't be loaded the page still shows,
        with a message instead of the price.
        """
        company = self.market.company(symbol)
        if company is None:
            return None
        key = range_key.lower()
        canonical = navigation.path(request, "stock_page", symbol=company.symbol,
                                    query={"range": self.canonical_range(key)})
        redirect = navigation.canonical_redirect(request, canonical)
        if redirect:
            return Page.go(redirect)
        quote, error = None, None
        try:
            quote = self._quote(company)
        except UpstreamError:
            log.warning("Quote failed for %s", company.symbol, exc_info=True)
            error = self.cfg.QUOTE_ERROR
        return Page("stocks/stock.html", {
            "company": company,
            "quote": quote,
            "error": error,
            "ranges": self.range_options(),
            "default_range": self.cfg.DEFAULT_RANGE,
            "selected_range": key or self.cfg.DEFAULT_RANGE,
            "canonical": True,
        })

    def link(self, request: Request, symbol: str) -> Optional[Tuple[str, str]]:
        """Other pages' link to a ticker's price and chart (Feature.link_for)."""
        company = self.market.company(symbol)
        if company is None:
            return None
        return (navigation.path(request, "stock_page", symbol=company.symbol),
                self.cfg.LINK_TEXT.format(symbol=company.symbol))

    # ---------------------------------------------------------------- quote (page header)
    def quote(self, symbol: str) -> dict:
        """Header data for one company. Raises UnknownSymbol (HTTP 404)."""
        return self._quote(self.market.require_company(symbol))

    @ttl_cache(seconds=lambda self: self.cfg.QUOTE_CACHE_SECONDS)
    def _quote(self, company: Company) -> dict:
        """Costs 2 Alpaca calls, cached briefly."""
        snap = self.market.snapshot(company.symbol)
        is_open = self._clock()["is_open"]
        price_time = snap.get("price_time")
        if price_time is not None and price_time != price_time:  # NaT
            price_time = None
        return {
            "symbol": company.symbol,
            "name": company.display_name,
            "exchange": company.exchange,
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
            "status": price_status(price_time, snap.get("price_source"), is_open),
            "market_open": is_open,
        }

    @ttl_cache(seconds=lambda self: self.cfg.CLOCK_CACHE_SECONDS)
    def _clock(self) -> dict:
        c = self.market.clock()
        return {"is_open": c["is_open"], "next_open": c["next_open"].isoformat(),
                "next_close": c["next_close"].isoformat()}

    # ---------------------------------------------------------------- chart
    def chart(self, symbol: str, range_key: Optional[str]) -> dict:
        """Price series plus a per-day table and range summary. Raises UnknownSymbol (HTTP 404)
        or BadRequest (an unknown range)."""
        return self._chart(self.market.require_company(symbol).symbol, self.range(range_key).key)

    @ttl_cache(seconds=lambda self: self.cfg.CHART_CACHE_SECONDS)
    def _chart(self, symbol: str, range_key: str) -> dict:
        spec = self.ranges[range_key]
        start = self._range_start(spec)
        if start is None:
            return _empty(symbol, spec)

        # Official daily bars, from a little before the range so we know the prior close.
        daily = self.market.bars(symbol, "1Day", start=(start.normalize() - pd.Timedelta(days=10)).to_pydatetime(),
                                 end="now")
        if daily.empty:
            return _empty(symbol, spec)
        day_dates = daily.index.tz_localize(None).normalize()
        before, inside = daily[day_dates < start.normalize()], daily[day_dates >= start.normalize()]
        if inside.empty:
            return _empty(symbol, spec)

        if spec.intraday:
            sessions = self._recent_sessions(spec.sessions)
            bars = self.market.bars(symbol, spec.timeframe, start=start.to_pydatetime(), end="now")
            if bars.empty:
                return _empty(symbol, spec)
            # keep only bars inside each session's open/close (handles early closes)
            local = bars.index.tz_localize(None)
            keep = pd.Series(False, index=bars.index)
            for s in sessions:
                keep |= (local >= s["open"]) & (local < s["close"])
            bars = bars[keep.values]
        else:
            bars = inside
        if bars.empty:
            return _empty(symbol, spec)

        points = [{"time": t, "value": round(float(v), 4)}
                  for t, v in zip(_wall_clock_epoch(bars.index), bars["close"])]
        if spec.intraday:
            points = _add_official_closes(points, sessions, inside, clock.market_wall_clock())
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
            "generated_at": clock.market_now().isoformat(),
        }

    def _range_start(self, spec: ChartRange) -> Optional[pd.Timestamp]:
        """First moment of the range, in New York time (naive)."""
        if spec.intraday:
            sessions = self._recent_sessions(spec.sessions)
            return sessions[0]["open"] if sessions else None
        now = clock.market_wall_clock()
        if spec.start == "ytd":
            return pd.Timestamp(year=now.year, month=1, day=1)
        years = re.fullmatch(r"(\d+)y", spec.start)               # "1y", "5y", ...: N years back
        return now.normalize() - pd.DateOffset(years=int(years.group(1))) if years else None

    def _recent_sessions(self, n: int) -> List[dict]:
        """The last n trading sessions that have started: [{date, open, close}] in New York time."""
        now = clock.market_wall_clock()
        return [{"date": s["date"], "open": pd.Timestamp(s["open"]), "close": pd.Timestamp(s["close"])}
                for s in self._calendar(n) if pd.Timestamp(s["open"]) <= now]

    @ttl_cache(seconds=lambda self: self.cfg.CALENDAR_CACHE_SECONDS)
    def _calendar(self, n: int) -> List[dict]:
        """The last n trading days up to today, times as ISO text (cached values stay JSON-ready)."""
        now = clock.market_wall_clock()
        days = self.market.trading_days(start=(now - timedelta(days=n * 2 + 10)).date(), end=now.date())
        days = days[pd.to_datetime(days["open"]) <= now]
        return [{"date": str(d), "open": pd.Timestamp(r["open"]).isoformat(),
                 "close": pd.Timestamp(r["close"]).isoformat()} for d, r in days.tail(n).iterrows()]


stocks = StocksService()


# ---------------------------------------------------------------- pure helpers
def _num(x) -> Optional[float]:
    try:
        return None if x is None or x != x else float(x)  # x != x catches NaN
    except (TypeError, ValueError):
        return None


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


def _spec(r: ChartRange) -> dict:
    return {**asdict(r), "intraday": r.intraday}


def _empty(symbol: str, spec: ChartRange) -> dict:
    return {"symbol": symbol, "range": _spec(spec), "points": [], "days": [], "summary": None}


def _wall_clock_epoch(index: pd.DatetimeIndex) -> List[int]:
    """
    Seconds since epoch of the New York *wall-clock* time. The chart library shows
    times in UTC, so this makes 9:30 display as 9:30 regardless of the viewer's zone.
    """
    return index.tz_localize(None).as_unit("s").asi8.tolist()      # whole seconds, whatever unit pandas used


def _add_official_closes(points: List[dict], sessions: List[dict], daily: pd.DataFrame,
                         now: pd.Timestamp) -> List[dict]:
    """
    End each session finished by `now` on its official closing price (the closing auction),
    which the last intraday bar misses. Keeps the line consistent with the range change.
    """
    closes = {str(ts.date()): float(c) for ts, c in zip(daily.index, daily["close"])}
    extra = []
    for s in sessions:
        if s["close"] <= now and s["date"] in closes:
            t = int(s["close"].value // 10**9)        # wall-clock epoch (.value is always nanoseconds)
            extra.append({"time": t, "value": round(closes[s["date"]], 4)})
    merged = {p["time"]: p for p in points}
    merged.update({p["time"]: p for p in extra})
    return [merged[t] for t in sorted(merged)]

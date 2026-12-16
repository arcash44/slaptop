"""
An offline stand-in for Alpaca, for tests and demos. No keys, no network.

    from data_stream_testing import FakeAlpaca

    fake = FakeAlpaca().install()     # every data_stream function now uses fake data
    ds.get_price("AAPL")              # deterministic, made-up but realistic numbers
    fake.uninstall()                  # back to real Alpaca

Prices follow a smooth made-up curve per symbol (same symbol + time = same price),
over a real-looking calendar (weekdays, 9:30-16:00 New York). The fake implements
just the client methods data_stream calls; add more as data_stream grows.
"""
from __future__ import annotations

import asyncio
import math
import tempfile
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Iterable, List, Optional
from zoneinfo import ZoneInfo

import pandas as pd
from alpaca.data.enums import DataFeed
from alpaca.data.timeframe import TimeFrameUnit

from data_stream import config, symbols

ET = ZoneInfo("America/New_York")
EPOCH = datetime(2024, 1, 1, tzinfo=timezone.utc)
OPEN, CLOSE = time(9, 30), time(16, 0)

# A small, varied universe: common stocks, a dual-class ticker, funds (incl. leveraged),
# a warrant (secondary security), an OTC listing, and one untradable asset.
ASSETS: List[dict] = [
    {"symbol": "AAPL", "name": "Apple Inc. Common Stock", "exchange": "NASDAQ"},
    {"symbol": "MSFT", "name": "Microsoft Corporation Common Stock", "exchange": "NASDAQ"},
    {"symbol": "NVDA", "name": "NVIDIA Corporation Common Stock", "exchange": "NASDAQ"},
    {"symbol": "GOOGL", "name": "Alphabet Inc. Class A Common Stock", "exchange": "NASDAQ"},
    {"symbol": "GOOG", "name": "Alphabet Inc. Class C Capital Stock", "exchange": "NASDAQ"},
    {"symbol": "AMZN", "name": "Amazon.com, Inc. Common Stock", "exchange": "NASDAQ"},
    {"symbol": "META", "name": "Meta Platforms, Inc. Class A Common Stock", "exchange": "NASDAQ"},
    {"symbol": "TSLA", "name": "Tesla, Inc. Common Stock", "exchange": "NASDAQ"},
    {"symbol": "BRK.B", "name": "Berkshire Hathaway Inc. Class B", "exchange": "NYSE"},
    {"symbol": "JPM", "name": "JPMorgan Chase & Co. Common Stock", "exchange": "NYSE"},
    {"symbol": "GS", "name": "Goldman Sachs Group, Inc. (The) Common Stock", "exchange": "NYSE"},
    {"symbol": "CAT", "name": "Caterpillar, Inc. Common Stock", "exchange": "NYSE"},
    {"symbol": "ROST", "name": "Ross Stores, Inc. Common Stock", "exchange": "NASDAQ"},
    {"symbol": "XOM", "name": "Exxon Mobil Corporation Common Stock", "exchange": "NYSE"},
    {"symbol": "IPO", "name": "Brand New Listing Corp. Common Stock", "exchange": "NYSE"},
    {"symbol": "SPY", "name": "SPDR S&P 500 ETF Trust", "exchange": "ARCA"},
    {"symbol": "DIA", "name": "SPDR Dow Jones Industrial Average ETF Trust", "exchange": "ARCA"},
    {"symbol": "XLK", "name": "Technology Select Sector SPDR Fund", "exchange": "ARCA"},
    {"symbol": "XLF", "name": "Financial Select Sector SPDR Fund", "exchange": "ARCA"},
    {"symbol": "XLE", "name": "Energy Select Sector SPDR Fund", "exchange": "ARCA"},
    {"symbol": "XLB", "name": "Materials Select Sector SPDR Fund", "exchange": "ARCA"},
    {"symbol": "XLC", "name": "Communication Services Select Sector SPDR Fund", "exchange": "ARCA"},
    {"symbol": "XLI", "name": "Industrial Select Sector SPDR Fund", "exchange": "ARCA"},
    {"symbol": "XLP", "name": "Consumer Staples Select Sector SPDR Fund", "exchange": "ARCA"},
    {"symbol": "XLRE", "name": "Real Estate Select Sector SPDR Fund", "exchange": "ARCA"},
    {"symbol": "XLU", "name": "Utilities Select Sector SPDR Fund", "exchange": "ARCA"},
    {"symbol": "XLV", "name": "Health Care Select Sector SPDR Fund", "exchange": "ARCA"},
    {"symbol": "XLY", "name": "Consumer Discretionary Select Sector SPDR Fund", "exchange": "ARCA"},
    {"symbol": "MDY", "name": "SPDR S&P MidCap 400 ETF Trust", "exchange": "ARCA"},
    {"symbol": "SPTM", "name": "SPDR Portfolio S&P 1500 Composite Stock Market ETF", "exchange": "ARCA"},
    {"symbol": "SPYG", "name": "SPDR Portfolio S&P 500 Growth ETF", "exchange": "ARCA"},
    {"symbol": "SPSM", "name": "SPDR Portfolio S&P 600 Small Cap ETF", "exchange": "ARCA"},
    {"symbol": "XSD", "name": "SPDR S&P Semiconductor ETF", "exchange": "ARCA"},
    {"symbol": "XBI", "name": "SPDR S&P Biotech ETF", "exchange": "ARCA"},
    {"symbol": "QNDX", "name": "SPDR Series Trust State Street SPDR Portfolio Nasdaq 100 ETF", "exchange": "NASDAQ"},
    {"symbol": "QQQ", "name": "Invesco QQQ Trust, Series 1", "exchange": "NASDAQ"},
    {"symbol": "ONEQ", "name": "Fidelity Nasdaq Composite Index ETF", "exchange": "NASDAQ"},
    {"symbol": "SOXX", "name": "iShares Semiconductor ETF", "exchange": "NASDAQ"},
    {"symbol": "VOO", "name": "Vanguard S&P 500 ETF", "exchange": "ARCA"},
    {"symbol": "TQQQ", "name": "ProShares UltraPro QQQ 3x Shares", "exchange": "NASDAQ"},
    {"symbol": "APLEW", "name": "Apple Hospitality Warrants", "exchange": "NASDAQ"},
    {"symbol": "APPLX", "name": "Apple Valley Holdings Common Stock", "exchange": "OTC"},
    {"symbol": "DEAD", "name": "Delisted Example Inc.", "exchange": "NYSE", "tradable": False},
]
NEW_LISTINGS = {"IPO": 20}     # symbol -> trading days of history (too short for some checks)


class Obj(SimpleNamespace):
    """An attribute bag that also answers model_dump(), like alpaca-py's models."""

    def model_dump(self) -> dict:
        return dict(vars(self))


# ---------------------------------------------------------------- the price curve
def _seed(symbol: str) -> int:
    return sum(ord(c) * (i + 1) for i, c in enumerate(symbol))


def price_at(symbol: str, when: datetime) -> float:
    """The fake price of `symbol` at `when` (tz-aware). Smooth, positive, deterministic."""
    s = _seed(symbol)
    base, phase = 40 + s % 360, (s % 628) / 100
    days = (when - EPOCH).total_seconds() / 86400
    wave = 1 + 0.22 * math.sin(days / 45 + phase) + 0.06 * math.sin(days / 6 + 2 * phase)
    return round(base * wave * (1 + days / 2000), 2)


def _utc(t: datetime) -> datetime:
    """Request times arrive naive-UTC (alpaca-py strips the zone) or aware."""
    return t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t.astimezone(timezone.utc)


def trading_days(start: date, end: date) -> List[date]:
    days, d = [], start
    while d <= end:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


def _session(d: date):
    return datetime.combine(d, OPEN, ET), datetime.combine(d, CLOSE, ET)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _listed(symbol: str, d: date) -> bool:
    n = NEW_LISTINGS.get(symbol)
    return n is None or len(trading_days(d, _now().astimezone(ET).date())) <= n


def _bar(symbol: str, t0: datetime, t1: datetime, stamp: datetime) -> dict:
    """One bar; 1-6M shares, so every company trades like a big one (tens of $M a day)."""
    o, c = price_at(symbol, t0), price_at(symbol, t1)
    mid = price_at(symbol, t0 + (t1 - t0) / 2)
    return {"symbol": symbol, "timestamp": stamp, "open": o, "close": c,
            "high": round(max(o, c, mid) * 1.002, 2), "low": round(min(o, c, mid) * 0.998, 2),
            "volume": 1e6 + _seed(symbol) % 5000 * 1000, "trade_count": 100.0, "vwap": round((o + c) / 2, 2)}


def _frame(rows: List[dict]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    return df.set_index(["symbol", "timestamp"]).sort_index()


def _symbols(req) -> List[str]:
    s = req.symbol_or_symbols
    return [s] if isinstance(s, str) else list(s)


def _known(symbol: str) -> bool:
    return any(a["symbol"] == symbol for a in ASSETS)


# ---------------------------------------------------------------- fake clients
class FakeStockClient:
    """StockHistoricalDataClient stand-in: bars, trades, quotes, latest, snapshots."""

    def get_stock_bars(self, req):
        start, end = _utc(req.start), min(_utc(req.end) if req.end else _now(), _now())
        unit, amount = req.timeframe.unit_value, req.timeframe.amount_value
        if unit == TimeFrameUnit.Week:
            return SimpleNamespace(df=_frame(self._weekly(req, start, end)))
        rows = []
        for sym in filter(_known, _symbols(req)):
            for d in trading_days(start.astimezone(ET).date(), end.astimezone(ET).date()):
                if not _listed(sym, d):
                    continue
                o, c = _session(d)
                if unit == TimeFrameUnit.Day:
                    stamp = datetime.combine(d, time(), ET)
                    if start <= stamp.astimezone(timezone.utc) <= end and o <= end:
                        rows.append(_bar(sym, o, c, stamp))
                    continue
                step = timedelta(minutes=amount * {TimeFrameUnit.Minute: 1, TimeFrameUnit.Hour: 60}[unit])
                t = o - timedelta(minutes=30)                       # a little pre-market too
                while t < c + timedelta(minutes=30):                # ...and after-hours
                    if start <= t.astimezone(timezone.utc) < end:
                        rows.append(_bar(sym, t, t + step, t))
                    t += step
        return SimpleNamespace(df=_frame(rows))

    @staticmethod
    def _weekly(req, start: datetime, end: datetime) -> List[dict]:
        """One bar per week, stamped on its Monday (as Alpaca stamps weekly bars), for the weeks
        that start inside the range: first open to last close of its trading days so far."""
        first, last = start.astimezone(ET).date(), end.astimezone(ET).date()
        rows = []
        for sym in filter(_known, _symbols(req)):
            weeks = {}
            for d in trading_days(first - timedelta(days=first.weekday()), last):
                if _listed(sym, d) and _session(d)[0] <= end:
                    weeks.setdefault(d - timedelta(days=d.weekday()), []).append(d)
            for monday, days in weeks.items():
                if monday >= first:
                    rows.append(_bar(sym, _session(days[0])[0], _session(days[-1])[1],
                                     datetime.combine(monday, time(), ET)))
        return rows

    def _ticks(self, req, make):
        start, end = _utc(req.start), min(_utc(req.end) if req.end else _now(), _now())
        rows = []
        for sym in filter(_known, _symbols(req)):
            for d in trading_days(start.astimezone(ET).date(), end.astimezone(ET).date()):
                o, c = _session(d)
                t = o
                while t <= c:
                    if start <= t.astimezone(timezone.utc) <= end:
                        rows.append(make(sym, t))
                    t += timedelta(minutes=5)
        df = _frame(rows)
        if req.limit and not df.empty:
            desc = getattr(req.sort, "value", req.sort) == "desc"
            df = df.groupby(level="symbol", group_keys=False).apply(
                lambda g: g.tail(req.limit) if desc else g.head(req.limit))
        return SimpleNamespace(df=df)

    def get_stock_trades(self, req):
        return self._ticks(req, lambda s, t: {"symbol": s, "timestamp": t, "price": price_at(s, t),
                                              "size": 100.0, "exchange": "V"})

    def get_stock_quotes(self, req):
        return self._ticks(req, lambda s, t: {"symbol": s, "timestamp": t, "bid_price": price_at(s, t) - 0.01,
                                              "ask_price": price_at(s, t) + 0.01, "bid_size": 1.0, "ask_size": 1.0})

    @staticmethod
    def _feed_time(feed) -> datetime:
        """IEX is live; delayed SIP is 15 minutes behind."""
        return _now() - (timedelta(minutes=15) if feed == DataFeed.DELAYED_SIP else timedelta(seconds=5))

    def _latest(self, req, make):
        t = self._feed_time(req.feed)
        return {s: make(s, t) for s in filter(_known, _symbols(req))}

    def get_stock_latest_trade(self, req):
        return self._latest(req, lambda s, t: Obj(symbol=s, price=price_at(s, t), size=100.0,
                                                   exchange="V", timestamp=t))

    def get_stock_latest_quote(self, req):
        return self._latest(req, lambda s, t: Obj(symbol=s, bid_price=price_at(s, t) - 0.01,
                                                   ask_price=price_at(s, t) + 0.01, bid_size=2.0,
                                                   ask_size=3.0, timestamp=t))

    def get_stock_latest_bar(self, req):
        return self._latest(req, lambda s, t: Obj(**_bar(s, t - timedelta(minutes=1), t, t - timedelta(minutes=1))))

    def get_stock_snapshot(self, req):
        t = self._feed_time(req.feed)
        today = t.astimezone(ET).date()
        prev = trading_days(today - timedelta(days=7), today - timedelta(days=1))[-1]

        def day_bar(sym, d):
            o, c = _session(d)
            return Obj(**_bar(sym, o, c, o))

        out = {}
        for sym in filter(_known, _symbols(req)):
            out[sym] = Obj(
                latest_trade=Obj(price=price_at(sym, t), size=100.0, timestamp=t),
                latest_quote=Obj(bid_price=price_at(sym, t) - 0.01, ask_price=price_at(sym, t) + 0.01, timestamp=t),
                minute_bar=Obj(**_bar(sym, t - timedelta(minutes=1), t, t)),
                daily_bar=day_bar(sym, today if today.weekday() < 5 else prev),
                previous_daily_bar=day_bar(sym, prev),
            )
        return out


class FakeTradingClient:
    """TradingClient stand-in: asset list, one asset, clock, calendar."""

    def get(self, path: str, params: Optional[dict] = None):
        assert path == "/assets", path
        return [{"tradable": True, "fractionable": True, "shortable": True, "marginable": True,
                 "attributes": [], **a} for a in ASSETS]

    def get_asset(self, symbol: str):
        a = next(a for a in ASSETS if a["symbol"] == symbol)
        return Obj(tradable=a.get("tradable", True), **{k: v for k, v in a.items() if k != "tradable"})

    def get_clock(self):
        now = _now()
        local = now.astimezone(ET)
        o, c = _session(local.date())
        is_open = local.weekday() < 5 and o <= local < c
        upcoming = [d for d in trading_days(local.date(), local.date() + timedelta(days=7))
                    if _session(d)[0] > local]
        return Obj(is_open=is_open, timestamp=now, next_open=_session(upcoming[0])[0],
                   next_close=c if is_open else _session(upcoming[0])[1])

    def get_calendar(self, req):
        return [Obj(date=d, open=datetime.combine(d, OPEN), close=datetime.combine(d, CLOSE))
                for d in trading_days(req.start, req.end)]


class FakeScreenerClient:
    def get_most_actives(self, req):
        return Obj(most_actives=[Obj(symbol=a["symbol"], volume=1e6 - i, trade_count=1e4 - i)
                                 for i, a in enumerate(ASSETS[: req.top])])

    def get_market_movers(self, req):
        mover = lambda a, pct: Obj(symbol=a["symbol"], percent_change=pct, change=pct, price=price_at(a["symbol"], _now()))
        return Obj(gainers=[mover(a, 5.0) for a in ASSETS[: req.top]],
                   losers=[mover(a, -5.0) for a in ASSETS[: req.top]])


class FakeNewsClient:
    def get_news(self, req):
        now = _now()
        rows = [{"id": i, "headline": f"Headline {i}", "summary": "Summary", "source": "fake",
                 "author": "Reporter", "symbols": [req.symbols or "SPY"], "url": f"https://example.com/{i}",
                 "content": "Body", "created_at": now - timedelta(hours=i), "updated_at": now}
                for i in range(min(req.limit or 3, 3))]
        return SimpleNamespace(df=pd.DataFrame(rows))


class FakeCorporateActionsClient:
    def __init__(self):
        # what a market-wide request (no symbols) returns, each kept to the types and dates asked:
        self.market_splits = []        # (symbol, old_rate, new_rate, ex_date)
        self.market_dividends = []     # (symbol, rate, ex_date): cash dividends

    def get_corporate_actions(self, req):
        """Like Alpaca's: at most req.limit actions, oldest first (None = every one)."""
        if not req.symbols:
            return Obj(data=self._market_wide(req))
        sym = req.symbols[0]
        return Obj(data={
            "cash_dividends": [Obj(id="d2", symbol=sym, rate=0.25, ex_date=date(2025, 8, 1), special=False),
                               Obj(id="d1", symbol=sym, rate=0.24, ex_date=date(2025, 5, 1), special=False)],
            "forward_splits": [Obj(id="s1", symbol=sym, old_rate=1, new_rate=4, ex_date=date(2024, 6, 10))],
            "reverse_splits": [Obj(id="s2", symbol=sym, old_rate=10, new_rate=1, ex_date=date(2023, 1, 5))],
            "name_changes": [Obj(id="n1", old_symbol="OLD", new_symbol=sym)],
            "spin_offs": [],
        })

    def _market_wide(self, req) -> dict:
        """Every company's actions of the types asked (all if none), with an ex-date in range."""
        wanted = {getattr(t, "value", t) for t in req.types} if req.types else None
        splits = [Obj(id=f"m{i}", symbol=sym, old_rate=old, new_rate=new, ex_date=ex)
                  for i, (sym, old, new, ex) in enumerate(self.market_splits)]
        kinds = {
            "forward_splits": ("forward_split", [r for r in splits if r.new_rate >= r.old_rate]),
            "reverse_splits": ("reverse_split", [r for r in splits if r.new_rate < r.old_rate]),
            "cash_dividends": ("cash_dividend", [Obj(id=f"c{i}", symbol=sym, rate=rate, ex_date=ex, special=False)
                                                 for i, (sym, rate, ex) in enumerate(self.market_dividends)]),
        }
        in_range = lambda a: a.ex_date >= req.start and (req.end is None or a.ex_date <= req.end)
        return {plural: [a for a in actions if in_range(a)][:req.limit]
                for plural, (kind, actions) in kinds.items() if wanted is None or kind in wanted}


class FakeStream:
    """
    StockDataStream stand-in. On connect it sends one trade, quote and bar per subscribed
    symbol, then stays open until stop(). Each message in `errors` fails one connection
    attempt first (like Alpaca rejecting it); the stream retries, as the real one does.
    """

    def __init__(self, feed=None, errors: Optional[List[str]] = None):
        self.feed, self.errors = feed, errors if errors is not None else []
        self._handlers, self._symbols = {}, []
        self._running, self._should_run = False, True

    def _subscribe(self, kind, handler, symbols):
        self._handlers[kind] = handler
        self._symbols = list(symbols)

    def subscribe_trades(self, handler, *symbols):
        self._subscribe("trade", handler, symbols)

    def subscribe_quotes(self, handler, *symbols):
        self._subscribe("quote", handler, symbols)

    def subscribe_bars(self, handler, *symbols):
        self._subscribe("bar", handler, symbols)

    async def _start_ws(self):
        if self.errors:
            raise ValueError(self.errors.pop(0))
        self._running = True

    def run(self):
        asyncio.run(self._run())

    async def _run(self):
        while self._should_run:
            try:
                await self._start_ws()
            except ValueError:
                continue
            t = _now()
            for s in self._symbols:
                p = price_at(s, t)
                messages = {"trade": Obj(symbol=s, price=p, size=100.0, timestamp=t),
                            "quote": Obj(symbol=s, bid_price=p - 0.01, ask_price=p + 0.01,
                                         bid_size=1.0, ask_size=2.0, timestamp=t),
                            "bar": Obj(**_bar(s, t - timedelta(minutes=1), t, t))}
                for kind, handler in self._handlers.items():
                    await handler(messages[kind])
            while self._should_run:
                await asyncio.sleep(0.01)

    def stop(self):
        self._should_run = self._running = False


# ---------------------------------------------------------------- install / uninstall
class FakeAlpaca:
    """Point data_stream at the fakes above (and a throwaway symbol cache)."""

    def __init__(self):
        self.stock, self.trading = FakeStockClient(), FakeTradingClient()
        self.screener, self.news = FakeScreenerClient(), FakeNewsClient()
        self.corporate_actions = FakeCorporateActionsClient()
        self.stream_errors: List[str] = []         # e.g. ["auth failed"] to reject the next stream
        self.streams: List[FakeStream] = []        # every stream opened, newest last
        self._saved_cache_file: Optional[Path] = None

    def install(self) -> "FakeAlpaca":
        config.use_clients(stock=self.stock, trading=self.trading, screener=self.screener,
                           news=self.news, corporate_actions=self.corporate_actions,
                           stream=self._new_stream)
        self._saved_cache_file = symbols.CACHE_FILE
        symbols.CACHE_FILE = Path(tempfile.mkdtemp(prefix="ds-fake-")) / "assets.json"
        symbols._assets = None
        return self

    def _new_stream(self, feed=None) -> FakeStream:
        self.streams.append(FakeStream(feed, self.stream_errors))
        return self.streams[-1]

    def uninstall(self) -> None:
        config.use_clients()
        if self._saved_cache_file is not None:
            symbols.CACHE_FILE = self._saved_cache_file
        symbols._assets = None

    def __enter__(self) -> "FakeAlpaca":
        return self.install()

    def __exit__(self, *exc) -> None:
        self.uninstall()


def symbols_with_history() -> Iterable[str]:
    """Tradable fake symbols that have at least a year of prices."""
    return [a["symbol"] for a in ASSETS if a.get("tradable", True) and a["symbol"] not in NEW_LISTINGS]

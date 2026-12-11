"""
Prices for the algorithms, downloaded in batches from Alpaca and kept in this server's memory,
so another algorithm, ratio or fund over the same companies costs no new calls.

Each kind of bar is a Series: daily bars adjusted for splits and dividends (what the stock
page's charts show), or weekly bars adjusted for splits only (in the same shares as filed EPS).

Earlier periods' prices don't change during a day, so they are also kept in storage (S3 on AWS),
one file per company and series, for the rest of the market day: every server copy and the
scheduled precompute share them. Only today's bar (which moves while the market is open) is
asked of Alpaca again, about one call for a whole fund.

Bars are cleaned once, as they're kept (bars.clean_bars), so algorithms never clean them again.
Today's bar has no volume (None) until the session closes: its volume so far is partial.
"""
from __future__ import annotations

import math
import threading
import time
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Dict, List, Optional, Set, Tuple

import numpy as np

from ...core import clock, storage
from ...sources.market import MarketData, market
from . import config
from .algorithms import Bar, clean_bars

STORAGE_WORKERS = 16        # companies' stored prices read (or written) at once


@dataclass(frozen=True)
class Series:
    """A kind of bar the service keeps: its name (in memory and storage keys), Alpaca's timeframe,
    and which corporate actions the prices are adjusted for."""
    name: str
    timeframe: str
    adjust: str


DAILY = Series("daily", "1Day", "all")                    # splits + dividends: the stock page's charts
WEEKLY_SPLIT = Series("weekly-split", "1Week", "split")   # splits only: the same shares as filed EPS


@dataclass(frozen=True)
class _Prices:
    """One company's clean bars of one series, compact: day numbers and an (n, 5)
    open/high/low/close/volume array (NaN = volume not known)."""
    loaded: float                   # time.monotonic() when downloaded
    days: int                       # calendar days of history asked for
    ordinals: np.ndarray
    ohlcv: np.ndarray

    @classmethod
    def pack(cls, bars: List[Bar], days: int) -> "_Prices":
        bars = clean_bars(bars)
        rows = [[b.open, b.high, b.low, b.close, math.nan if b.volume is None else b.volume] for b in bars]
        return cls(time.monotonic(), days, np.array([b.date.toordinal() for b in bars], dtype=np.int32),
                   np.array(rows, dtype=np.float64).reshape(-1, 5))

    def bars(self, since: date) -> List[Bar]:
        first = int(np.searchsorted(self.ordinals, since.toordinal()))
        return [Bar(date.fromordinal(int(d)), float(o), float(h), float(l), float(c),
                    None if math.isnan(v) else float(v))
                for d, (o, h, l, c, v) in zip(self.ordinals[first:], self.ohlcv[first:])]


Key = Tuple[str, str]               # (series name, symbol)


class PriceService:
    """
    Prices per company and series, kept in this server's memory for BARS_CACHE_SECONDS. Each
    company is kept once per series, at the longest history asked for; shorter requests get the
    recent end of it. So after one Fibonacci run on SPTM (5 years), every other algorithm, ratio
    or fund among those 1,500 companies costs no Alpaca calls. Holds at most
    BARS_CACHE_MAX_SYMBOLS companies' series (the least recently used dropped).

    Downloads are tracked per company: a run waits only for the companies it needs that someone
    else is already downloading, so a one-stock run never waits behind a big scan.
    """

    def __init__(self, market: MarketData = market, cfg=config):
        self.market, self.cfg = market, cfg
        self._prices: "OrderedDict[Key, _Prices]" = OrderedDict()
        self._loading: Dict[Key, Future] = {}     # (series, symbol) -> the download it's part of
        self._lock = threading.Lock()             # guards _prices and _loading

    def bars(self, symbols: List[str], days: int, series: Series = DAILY) -> Dict[str, List[Bar]]:
        """Each company's bars of this series over the last `days` calendar days."""
        keys = [(series.name, s) for s in symbols]
        asked_at = time.monotonic()
        while True:
            with self._lock:
                missing = self._missing(keys, days, asked_at)
                if not missing:
                    kept = self._keep(keys)
                    break
                mine = [k for k in missing if k not in self._loading]
                theirs: Set[Future] = {self._loading[k] for k in missing if k in self._loading}
                if mine:
                    download: Future = Future()
                    self._loading.update(dict.fromkeys(mine, download))
            if mine:
                self._load(mine, days, series, download)
            for other in theirs:
                other.result()        # their failure is ours too; afterwards look again (they
                                      # may have downloaded fewer days than we need)
        since = clock.market_today() - timedelta(days=days)
        return {symbol: p.bars(since) for (_, symbol), p in kept.items()}

    def _missing(self, keys: List[Key], days: int, asked_at: float) -> List[Key]:
        """Prices not kept, kept with too little history, or older than BARS_CACHE_SECONDS when
        asked for (so a download made since always counts as fresh) (lock held)."""
        max_age = self.cfg.BARS_CACHE_SECONDS
        return [k for k in keys if k not in self._prices or self._prices[k].days < days
                or asked_at - self._prices[k].loaded > max_age]

    def _keep(self, keys: List[Key]) -> Dict[Key, _Prices]:
        """These prices, now the most recently used; the least recently used others are dropped
        beyond BARS_CACHE_MAX_SYMBOLS (lock held)."""
        for k in keys:
            self._prices.move_to_end(k)
        wanted = set(keys)
        extra = len(self._prices) - self.cfg.BARS_CACHE_MAX_SYMBOLS
        for k in [k for k in self._prices if k not in wanted][:max(0, extra)]:
            del self._prices[k]
        return {k: self._prices[k] for k in keys}

    def _load(self, keys: List[Key], days: int, series: Series, download: Future) -> None:
        """Download these companies (no lock held while waiting on Alpaca) and keep them. Anyone
        waiting on `download` learns how it went."""
        try:
            loaded = self._download([symbol for _, symbol in keys], days, series)
            with self._lock:
                for key in keys:
                    self._prices[key] = _Prices.pack(loaded.get(key[1], []), days)
            download.set_result(None)
        except BaseException as e:
            download.set_exception(e)
            raise
        finally:
            with self._lock:
                for key in keys:
                    del self._loading[key]

    def _download(self, symbols: List[str], days: int, series: Series) -> Dict[str, List[Bar]]:
        """Each company's bars over the last `days`: earlier ones from storage when kept there
        today, else from Alpaca (then kept); today's bar from Alpaca."""
        today = clock.market_today()
        kept = self._stored(symbols, days, today, series)
        new = [s for s in symbols if s not in kept]
        fetched = self._fetch(new, f"{days}d", series) if new else {}
        latest = self._fetch(list(kept), "today", series) if kept else {}
        self._store({s: [b for b in fetched[s] if b.date < today] for s in new}, days, today, series)
        loaded = {**{s: kept[s] + [b for b in latest[s] if b.date >= today] for s in kept}, **fetched}
        return self._partial_today(loaded, today)

    def _partial_today(self, loaded: Dict[str, List[Bar]], today: date) -> Dict[str, List[Bar]]:
        """Today's bar with no volume (None) while its session is open: the volume so far covers
        part of the day, and the latest minutes come from IEX alone (data_stream.historical)."""
        if self.market.session_closed(today):
            return loaded
        return {s: [replace(b, volume=None) if b.date >= today else b for b in bars]
                for s, bars in loaded.items()}

    def _fetch(self, symbols: List[str], start: str, series: Series) -> Dict[str, List[Bar]]:
        """Bars for many symbols in one batched request (about 1 API call per 40 stocks-years of
        daily bars)."""
        df = self.market.bars(symbols, series.timeframe, start=start, adjust=series.adjust)
        out: Dict[str, List[Bar]] = {s: [] for s in symbols}
        if df.empty:
            return out
        if "symbol" not in df.index.names:          # single symbol: no symbol level
            df = df.assign(symbol=symbols[0]).set_index("symbol", append=True).swaplevel()
        for (sym, ts), o, h, l, c, v in zip(df.index, df["open"], df["high"], df["low"], df["close"],
                                            df["volume"]):
            out.setdefault(sym, []).append(Bar(ts.date(), float(o), float(h), float(l), float(c), float(v)))
        return out

    # ---------------------------------------------------------------- earlier days, in storage
    @staticmethod
    def _key(symbol: str, series: Series) -> str:
        return f"algorithms/prices/{series.name}/{symbol}.json"

    def _stored(self, symbols: List[str], days: int, today: date, series: Series) -> Dict[str, List[Bar]]:
        """The companies whose earlier bars were stored today, with at least `days` of history."""
        def read(symbol: str) -> Optional[List[Bar]]:
            kept = storage.read_json(self._key(symbol, series))
            if not kept or kept["day"] != today.isoformat() or kept["days"] < days:
                return None
            return [Bar(date.fromordinal(d), o, h, l, c, v) for d, o, h, l, c, v in kept["bars"]]
        with ThreadPoolExecutor(STORAGE_WORKERS) as pool:
            found = dict(zip(symbols, pool.map(read, symbols)))
        return {s: bars for s, bars in found.items() if bars is not None}

    def _store(self, earlier: Dict[str, List[Bar]], days: int, today: date, series: Series) -> None:
        def write(item) -> None:
            symbol, bars = item
            storage.write_json(self._key(symbol, series), {
                "day": today.isoformat(), "days": days,
                "bars": [[b.date.toordinal(), b.open, b.high, b.low, b.close, b.volume] for b in bars]})
        with ThreadPoolExecutor(STORAGE_WORKERS) as pool:
            list(pool.map(write, earlier.items()))


prices = PriceService()

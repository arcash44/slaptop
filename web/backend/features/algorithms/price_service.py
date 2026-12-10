"""
Daily prices for the algorithms, downloaded in batches from Alpaca and kept in this server's
memory, so another algorithm, ratio or fund over the same companies costs no new calls.

Earlier days' prices don't change during a day, so they are also kept in storage (S3 on AWS),
one file per company, for the rest of the market day: every server copy and the scheduled
precompute share them. Only today's bar (which moves while the market is open) is asked of
Alpaca again, about one call for a whole fund.
"""
from __future__ import annotations

import threading
import time
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Dict, List, Optional, Set

import numpy as np

from ...core import clock, storage
from ...sources.market import MarketData, market
from . import config
from .algorithms import Bar

STORAGE_WORKERS = 16        # companies' stored prices read (or written) at once


@dataclass(frozen=True)
class _Prices:
    """One company's daily bars, compact: day numbers and an (n, 4) open/high/low/close array."""
    loaded: float                   # time.monotonic() when downloaded
    days: int                       # calendar days of history asked for
    ordinals: np.ndarray
    ohlc: np.ndarray

    @classmethod
    def pack(cls, bars: List[Bar], days: int) -> "_Prices":
        return cls(time.monotonic(), days, np.array([b.date.toordinal() for b in bars], dtype=np.int32),
                   np.array([[b.open, b.high, b.low, b.close] for b in bars], dtype=np.float64).reshape(-1, 4))

    def bars(self, since: date) -> List[Bar]:
        first = int(np.searchsorted(self.ordinals, since.toordinal()))
        return [Bar(date.fromordinal(int(d)), *map(float, row))
                for d, row in zip(self.ordinals[first:], self.ohlc[first:])]


class PriceService:
    """
    Daily prices per company, kept in this server's memory for BARS_CACHE_SECONDS. Each company
    is kept once, at the longest history asked for; shorter requests get the recent end of it.
    So after one Fibonacci run on SPTM (5 years), every other algorithm, ratio or fund among
    those 1,500 companies costs no Alpaca calls. Holds at most BARS_CACHE_MAX_SYMBOLS companies
    (the least recently used dropped).

    Downloads are tracked per company: a run waits only for the companies it needs that someone
    else is already downloading, so a one-stock run never waits behind a big scan.
    """

    def __init__(self, market: MarketData = market, cfg=config):
        self.market, self.cfg = market, cfg
        self._prices: "OrderedDict[str, _Prices]" = OrderedDict()
        self._loading: Dict[str, Future] = {}     # symbol -> the download it's part of
        self._lock = threading.Lock()             # guards _prices and _loading

    def daily_bars(self, symbols: List[str], days: int) -> Dict[str, List[Bar]]:
        """Each company's daily bars over the last `days` calendar days."""
        asked_at = time.monotonic()
        while True:
            with self._lock:
                missing = self._missing(symbols, days, asked_at)
                if not missing:
                    kept = self._keep(symbols)
                    break
                mine = [s for s in missing if s not in self._loading]
                theirs: Set[Future] = {self._loading[s] for s in missing if s in self._loading}
                if mine:
                    download: Future = Future()
                    self._loading.update(dict.fromkeys(mine, download))
            if mine:
                self._load(mine, days, download)
            for other in theirs:
                other.result()        # their failure is ours too; afterwards look again (they
                                      # may have downloaded fewer days than we need)
        since = clock.market_today() - timedelta(days=days)
        return {s: p.bars(since) for s, p in kept.items()}

    def _missing(self, symbols: List[str], days: int, asked_at: float) -> List[str]:
        """Companies not kept, kept with too little history, or older than BARS_CACHE_SECONDS when
        asked for (so a download made since always counts as fresh) (lock held)."""
        max_age = self.cfg.BARS_CACHE_SECONDS
        return [s for s in symbols if s not in self._prices or self._prices[s].days < days
                or asked_at - self._prices[s].loaded > max_age]

    def _keep(self, symbols: List[str]) -> Dict[str, _Prices]:
        """These companies' prices, now the most recently used; the least recently used others
        are dropped beyond BARS_CACHE_MAX_SYMBOLS (lock held)."""
        for s in symbols:
            self._prices.move_to_end(s)
        wanted = set(symbols)
        extra = len(self._prices) - self.cfg.BARS_CACHE_MAX_SYMBOLS
        for s in [s for s in self._prices if s not in wanted][:max(0, extra)]:
            del self._prices[s]
        return {s: self._prices[s] for s in symbols}

    def _load(self, symbols: List[str], days: int, download: Future) -> None:
        """Download these companies (no lock held while waiting on Alpaca) and keep them. Anyone
        waiting on `download` learns how it went."""
        try:
            loaded = self._download(symbols, days)
            with self._lock:
                for s in symbols:
                    self._prices[s] = _Prices.pack(loaded.get(s, []), days)
            download.set_result(None)
        except BaseException as e:
            download.set_exception(e)
            raise
        finally:
            with self._lock:
                for s in symbols:
                    del self._loading[s]

    def _download(self, symbols: List[str], days: int) -> Dict[str, List[Bar]]:
        """Each company's daily bars over the last `days`: earlier days from storage when kept
        there today, else from Alpaca (then kept); today's bar from Alpaca."""
        today = clock.market_today()
        kept = self._stored(symbols, days, today)
        new = [s for s in symbols if s not in kept]
        fetched = self._fetch(new, f"{days}d") if new else {}
        latest = self._fetch(list(kept), "today") if kept else {}
        self._store({s: [b for b in fetched[s] if b.date < today] for s in new}, days, today)
        return {**{s: kept[s] + [b for b in latest[s] if b.date >= today] for s in kept}, **fetched}

    def _fetch(self, symbols: List[str], start: str) -> Dict[str, List[Bar]]:
        """Daily bars for many symbols in one batched request (about 1 API call per 40 stocks-years)."""
        df = self.market.bars(symbols, "1Day", start=start)
        out: Dict[str, List[Bar]] = {s: [] for s in symbols}
        if df.empty:
            return out
        if "symbol" not in df.index.names:          # single symbol: no symbol level
            df = df.assign(symbol=symbols[0]).set_index("symbol", append=True).swaplevel()
        for (sym, ts), o, h, l, c in zip(df.index, df["open"], df["high"], df["low"], df["close"]):
            out.setdefault(sym, []).append(Bar(ts.date(), float(o), float(h), float(l), float(c)))
        return out

    # ---------------------------------------------------------------- earlier days, in storage
    @staticmethod
    def _key(symbol: str) -> str:
        return f"algorithms/prices/{symbol}.json"

    def _stored(self, symbols: List[str], days: int, today: date) -> Dict[str, List[Bar]]:
        """The companies whose earlier days were stored today, with at least `days` of history."""
        def read(symbol: str) -> Optional[List[Bar]]:
            kept = storage.read_json(self._key(symbol))
            if not kept or kept["day"] != today.isoformat() or kept["days"] < days:
                return None
            return [Bar(date.fromordinal(d), o, h, l, c) for d, o, h, l, c in kept["bars"]]
        with ThreadPoolExecutor(STORAGE_WORKERS) as pool:
            found = dict(zip(symbols, pool.map(read, symbols)))
        return {s: bars for s, bars in found.items() if bars is not None}

    def _store(self, earlier: Dict[str, List[Bar]], days: int, today: date) -> None:
        def write(item) -> None:
            symbol, bars = item
            storage.write_json(self._key(symbol), {
                "day": today.isoformat(), "days": days,
                "bars": [[b.date.toordinal(), b.open, b.high, b.low, b.close] for b in bars]})
        with ThreadPoolExecutor(STORAGE_WORKERS) as pool:
            list(pool.map(write, earlier.items()))


prices = PriceService()

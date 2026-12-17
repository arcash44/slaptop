"""
Prices for the algorithms, downloaded in batches from Alpaca and kept in this server's memory,
so another algorithm, ratio or fund over the same companies costs no new calls.

Each kind of bar is a Series: daily bars adjusted for splits and dividends (what the stock
page's charts show), or weekly bars adjusted for splits only (in the same shares as filed EPS).

Finished bars don't change, so they are also kept in storage (S3 on AWS), one file per company
and series: every server copy and the scheduled precompute share them, and they are extended
day by day, keeping the length first asked for. Only the bars since a copy was stored (the bar
still forming then, see Series.current_start, and every one after) are asked of Alpaca, about one
call for a whole fund. An adjusted history shifts when a split or dividend takes effect, so a
stored history is downloaded again in full at least every PRICES_APPEND_MAX_DAYS days, and after
any action since its last full download (Series.adjusted_by, MarketData.adjustments_since).

Each company's bars are kept as one bars.PriceSeries, built straight from Alpaca's table and
cleaned once, as it's kept (PriceSeries.clean), so algorithms never clean them again; a run gets
slices of it, never copies. The bar still forming has no volume (NaN) while its volume so far is
partial.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Dict, List, Optional, Set, Tuple, Union

import numpy as np
import pandas as pd

from ...core import clock, storage
from ...core.errors import UpstreamError
from ...sources.market import MarketData, market
from . import config
from .algorithms import PriceSeries

log = logging.getLogger(__name__)

STORAGE_WORKERS = 16        # companies' stored prices read (or written) at once
EPOCH_DAY = date(1970, 1, 1).toordinal()   # numpy counts days from here; PriceSeries from year 1
# The version of the stored files' shape ({"day", "start", "downloaded", "bars"}). Files are kept under it, so
# raise it whenever that shape changes: files written by older code are then never read (each
# company is downloaded in full once), and the storage lifecycle rule expires them.
PRICES_FORMAT = 3


@dataclass(frozen=True)
class Series:
    """A kind of bar the service keeps: its name (in memory and storage keys), Alpaca's timeframe
    (daily or weekly), which corporate actions the prices are adjusted for (Alpaca's `adjust`),
    and the kinds of action that therefore shift a company's whole history (alpaca-py
    CorporateActionsType values). Mergers, name changes and removals end or rename a listing
    rather than shift a surviving history: a renamed company has no stored file under its new
    symbol."""
    name: str
    timeframe: str
    adjust: str
    adjusted_by: Tuple[str, ...]

    @property
    def daily(self) -> bool:
        return self.timeframe == "1Day"

    def current_start(self, today: date) -> date:
        """The date of the bar still forming on `today` (Alpaca stamps a bar with its first day):
        today for daily bars, that week's Monday for weekly ones. Bars from it on aren't final."""
        return today if self.daily else today - timedelta(days=today.weekday())


SPLITS = ("forward_split", "reverse_split", "unit_split", "stock_dividend")
DAILY = Series("daily", "1Day", "all",                    # splits + dividends: the stock page's charts
               SPLITS + ("cash_dividend", "spin_off", "rights_distribution"))
WEEKLY_SPLIT = Series("weekly-split", "1Week", "split", SPLITS)   # splits only: the same shares as filed EPS


@dataclass(frozen=True)
class _Prices:
    """One company's bars of one series, as kept in memory."""
    loaded: float                   # time.monotonic() when downloaded
    days: int                       # calendar days of history asked for
    bars: PriceSeries


@dataclass(frozen=True)
class _Stored:
    """One company's finished bars of one series, as kept in storage."""
    day: date                       # the market day it was stored: its bars are those final that day
    start: date                     # its first date: the history asked for, moved forward as it's extended
    downloaded: date                # the market day its history was last downloaded in full
    bars: PriceSeries


NO_BARS = PriceSeries.clean([], [], [], [], [], [])     # a company Alpaca has no bars for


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

    def bars(self, symbols: List[str], days: int, series: Series = DAILY) -> Dict[str, PriceSeries]:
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
        return {symbol: p.bars.since(since) for (_, symbol), p in kept.items()}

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
                    self._prices[key] = _Prices(time.monotonic(), days, loaded[key[1]])
            download.set_result(None)
        except BaseException as e:
            download.set_exception(e)
            raise
        finally:
            with self._lock:
                for key in keys:
                    del self._loading[key]

    def _download(self, symbols: List[str], days: int, series: Series) -> Dict[str, PriceSeries]:
        """Each company's bars over the last `days`. A company kept in storage is extended with
        Alpaca's bars since its copy was stored (one batched request for all of them); the rest
        (no copy, too short, or due a full download: _extendable) are downloaded in full. Every
        copy not already stored today is then stored again: an extended one with its window
        moved forward to end today, so a copy never grows past the length first asked for."""
        today = clock.market_today()
        start = today - timedelta(days=days)
        kept = self._extendable(self._stored(symbols, start, series), today, series)
        new = [s for s in symbols if s not in kept]
        loaded = {**self._extend(kept, series), **(self._fetch(new, start, series) if new else {})}
        finished = series.current_start(today)
        copies = {s: _Stored(today, start, today, loaded[s].before(finished)) for s in new}
        for s, k in kept.items():
            if k.day < today:
                moved = k.start + (today - k.day)
                copies[s] = _Stored(today, moved, k.downloaded, loaded[s].since(moved).before(finished))
        self._store(copies, series)
        return self._partial({s: bars.since(start) for s, bars in loaded.items()}, today, series)

    def _extendable(self, stored: Dict[str, _Stored], today: date, series: Series) -> Dict[str, _Stored]:
        """
        The stored copies that can be extended rather than downloaded again: those stored today,
        and those stored on an earlier day whose history was last downloaded in full on a day D
        at most PRICES_APPEND_MAX_DAYS ago, and whose company had no corporate action shifting
        this series (its adjusted_by) take effect from D to today. So a stored history is
        downloaded again in full at least every PRICES_APPEND_MAX_DAYS days, and after any action
        since its last full download, however often it was extended in between: an action Alpaca
        records days after it took effect is still caught, and one it records only after a later
        full download is caught by the age limit. D itself counts (Alpaca may adjust the day's
        prices after that day's download), so an action on the day of a full download repeats it
        once, the next day. If the corporate actions can't be loaded, only today's copies are
        used: never extend without knowing.
        """
        oldest = today - timedelta(days=self.cfg.PRICES_APPEND_MAX_DAYS)
        fresh = {s: k for s, k in stored.items() if k.day == today}
        earlier = {s: k for s, k in stored.items() if k.day < today and k.downloaded >= oldest}
        if not earlier:
            return fresh
        try:
            actions = self.market.adjustments_since(oldest, series.adjusted_by)
        except UpstreamError:
            log.warning("Corporate actions unavailable: downloading %d companies' %s prices in full",
                        len(earlier), series.name, exc_info=True)
            return fresh
        shifted = {s for s, days in actions.items()
                   if s in earlier and any(earlier[s].downloaded <= date.fromisoformat(d) <= today for d in days)}
        return {**fresh, **{s: k for s, k in earlier.items() if s not in shifted}}

    def _extend(self, kept: Dict[str, _Stored], series: Series) -> Dict[str, PriceSeries]:
        """Each company's stored bars, then Alpaca's from the first bar that wasn't final when it
        was stored on (its day's, or for weekly bars its week's): one batched request from the
        earliest such bar, each company taking its own part, so no bar appears twice or goes
        missing. A company with no new bars (halted) keeps its history."""
        if not kept:
            return {}
        since = {s: series.current_start(k.day) for s, k in kept.items()}
        latest = self._fetch(list(kept), min(since.values()), series)
        return {s: k.bars.then(latest[s].since(since[s])) for s, k in kept.items()}

    def _partial(self, loaded: Dict[str, PriceSeries], today: date, series: Series) -> Dict[str, PriceSeries]:
        """The bar still forming with no volume (NaN): its volume so far covers part of the
        period, and the latest minutes come from IEX alone (data_stream.historical). A daily bar
        is complete once today's session closes; a weekly one only once its week is over."""
        if series.daily and self.market.session_closed(today):
            return loaded
        current = series.current_start(today)
        return {s: bars.forming_from(current) for s, bars in loaded.items()}

    def _fetch(self, symbols: List[str], start: Union[str, date], series: Series) -> Dict[str, PriceSeries]:
        """Bars for many symbols in one batched request (about 1 API call per 40 stocks-years of
        daily bars), each company's straight from the table's columns."""
        df = self.market.bars(symbols, series.timeframe, start=start, adjust=series.adjust)
        out = dict.fromkeys(symbols, NO_BARS)
        if df.empty:
            return out
        if "symbol" not in df.index.names:          # single symbol: no symbol level
            df = df.assign(symbol=symbols[0]).set_index("symbol", append=True).swaplevel()
        for symbol, rows in df.groupby(level="symbol", sort=False):
            out[symbol] = PriceSeries.clean(_day_numbers(rows.index.get_level_values(-1)), rows["open"],
                                            rows["high"], rows["low"], rows["close"], rows["volume"])
        return out

    # ---------------------------------------------------------------- earlier days, in storage
    @staticmethod
    def _key(symbol: str, series: Series) -> str:
        return f"algorithms/prices/v{PRICES_FORMAT}/{series.name}/{symbol}.json"

    def _stored(self, symbols: List[str], start: date, series: Series) -> Dict[str, _Stored]:
        """The companies whose stored copy reaches back to `start`."""
        def read(symbol: str) -> Optional[_Stored]:
            kept = storage.read_json(self._key(symbol, series))
            if not kept or date.fromisoformat(kept["start"]) > start:
                return None
            bars = PriceSeries.clean(*np.array(kept["bars"], dtype=np.float64).reshape(-1, 6).T)
            return _Stored(date.fromisoformat(kept["day"]), date.fromisoformat(kept["start"]),
                           date.fromisoformat(kept["downloaded"]), bars)
        with ThreadPoolExecutor(STORAGE_WORKERS) as pool:
            found = dict(zip(symbols, pool.map(read, symbols)))
        return {s: kept for s, kept in found.items() if kept is not None}

    def _store(self, copies: Dict[str, _Stored], series: Series) -> None:
        """Each company's finished bars, one row each: day number, open, high, low, close, volume."""
        def write(item) -> None:
            symbol, kept = item
            prices = np.column_stack(kept.bars.columns()[1:]).tolist()
            storage.write_json(self._key(symbol, series), {
                "day": kept.day.isoformat(), "start": kept.start.isoformat(),
                "downloaded": kept.downloaded.isoformat(),
                "bars": [[day, *row] for day, row in zip(kept.bars.days.tolist(), prices)]})
        with ThreadPoolExecutor(STORAGE_WORKERS) as pool:
            list(pool.map(write, copies.items()))


def _day_numbers(stamps: pd.DatetimeIndex) -> np.ndarray:
    """Each bar's date (as Alpaca stamped it, New York time) as a day number (date.toordinal)."""
    return stamps.tz_localize(None).values.astype("datetime64[D]").astype(np.int64) + EPOCH_DAY


prices = PriceService()

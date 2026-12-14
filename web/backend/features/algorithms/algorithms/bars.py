"""
The price data every algorithm takes: a PriceSeries, one company's bars as arrays.

Algorithms never fetch data themselves. The service (../price_service.py) builds each company's
series straight from Alpaca's table and cleans it once, as it's kept (PriceSeries.clean), so
algorithms never clean it again; every run then gets slices of it, not copies. Tests write
their bars by hand as Bars and turn them into a series (PriceSeries.of). That keeps every
algorithm testable with made-up prices.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Iterable, Optional, Tuple

import numpy as np


@dataclass(frozen=True)
class Bar:
    """One period's prices and the shares traded in it, as tests write them (PriceSeries.of).
    volume None: not known yet (the bar still forming)."""
    date: date
    open: float
    high: float
    low: float
    close: float
    volume: Optional[float]


@dataclass(frozen=True)
class PriceSeries:
    """
    One company's clean bars, oldest first, one per date: `days` holds each bar's date as a day
    number (date.toordinal), the others its prices and the shares traded.

    volume is NaN only on the bar still forming (today's while the session is open; this week's
    for weekly bars): its volume is partial, and comparing it with full periods would make every
    stock look quiet. The price service guarantees this (../price_service.py); Alpaca's
    historical bars always carry volume. Rules read volume only through indicators.avg_volume,
    which skips an unknown one.

    Loops that step through many bars one at a time (Fibonacci's swings) read a column as a list
    first (`high.tolist()`): a list is faster to index item by item than an array.
    """
    days: np.ndarray
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    volume: np.ndarray

    @classmethod
    def clean(cls, days, open, high, low, close, volume) -> "PriceSeries":
        """A series from raw columns (in any order, with repeats and bad rows): oldest first, one
        bar per date (a later one replaces an earlier), without bars with missing, zero or
        inconsistent prices or a negative volume (an unknown volume, NaN, is kept)."""
        days = np.asarray(days, dtype=np.int64)
        prices = np.array([open, high, low, close], dtype=np.float64).reshape(4, len(days))
        volume = np.asarray(volume, dtype=np.float64)
        ok = (np.isfinite(prices) & (prices > 0)).all(axis=0) & (prices[1] >= prices[2]) & ~(volume < 0)
        order = np.flatnonzero(ok)[np.argsort(days[ok], kind="stable")]   # by date, then as given
        dated = days[order]
        last = np.ones(len(order), dtype=bool)                            # the last of each date
        last[:-1] = dated[1:] != dated[:-1]
        keep = order[last]
        return cls(days[keep], *prices[:, keep], volume[keep])

    @classmethod
    def of(cls, bars: Iterable[Bar]) -> "PriceSeries":
        """A clean series from Bars (tests)."""
        bars = list(bars)
        return cls.clean([b.date.toordinal() for b in bars], [b.open for b in bars], [b.high for b in bars],
                         [b.low for b in bars], [b.close for b in bars],
                         [np.nan if b.volume is None else b.volume for b in bars])

    def __len__(self) -> int:
        return len(self.days)

    def __eq__(self, other) -> bool:
        """The same bars (an unknown volume equals an unknown one)."""
        return isinstance(other, PriceSeries) and all(
            np.array_equal(mine, theirs, equal_nan=True) for mine, theirs in zip(self.columns(), other.columns()))

    def __getitem__(self, part: slice) -> "PriceSeries":
        """Some of the bars (a slice: series[-252:]), sharing this series' arrays."""
        return PriceSeries(*(column[part] for column in self.columns()))

    def columns(self) -> Tuple[np.ndarray, ...]:
        """days, open, high, low, close and volume: clean()'s order."""
        return self.days, self.open, self.high, self.low, self.close, self.volume

    def date(self, i: int) -> date:
        """The date of bar i."""
        return date.fromordinal(int(self.days[i]))

    def since(self, day: date) -> "PriceSeries":
        """The bars dated `day` or later."""
        return self[int(np.searchsorted(self.days, day.toordinal())):]

    def before(self, day: date) -> "PriceSeries":
        """The bars dated before `day`."""
        return self[:int(np.searchsorted(self.days, day.toordinal()))]

    def forming_from(self, day: date) -> "PriceSeries":
        """The same bars, with the volume of those dated `day` or later unknown (still forming)."""
        volume = np.where(self.days >= day.toordinal(), np.nan, self.volume)
        return PriceSeries(self.days, self.open, self.high, self.low, self.close, volume)

    def then(self, later: "PriceSeries") -> "PriceSeries":
        """These bars, then `later`'s (a date in both: later's)."""
        return PriceSeries.clean(*(np.concatenate(pair) for pair in zip(self.columns(), later.columns())))

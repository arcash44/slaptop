"""
Indicators shared by every algorithm, computed with TA-Lib (https://ta-lib.org).

TA-Lib is the standard open-source technical-analysis library (BSD license, in use since
2001); its definitions match the textbook ones (e.g. Wilder's RSI). This file only adapts
it to plain lists of closes (oldest first) and returns None when there isn't enough data,
so callers can treat "not enough history" explicitly. Credited on the site's /credits page.

Volume is read only through avg_volume(), which skips today's bar while the session is open
(its volume is None: bars.Bar), so no rule compares a partial day with full ones.
"""
from __future__ import annotations

import math
from bisect import bisect_right
from typing import Dict, Optional, Sequence

import numpy as np
import pandas as pd
import talib

from .bars import Bar


def _last(values: np.ndarray, ago: int = 0) -> Optional[float]:
    """The value `ago` steps from the end, or None if TA-Lib had too little data (NaN)."""
    if ago < 0 or ago >= len(values):
        return None
    x = float(values[len(values) - 1 - ago])
    return None if math.isnan(x) else x


def _array(values: Sequence[float]) -> np.ndarray:
    return np.asarray(values, dtype=float)


def sma(values: Sequence[float], window: int, ago: int = 0) -> Optional[float]:
    """Simple moving average of the last `window` values, ending `ago` values back (TA-Lib SMA)."""
    if window < 1 or len(values) < window:
        return None
    if window == 1:                                  # TA-Lib needs 2+; the average of one value is itself
        return _last(_array(values), ago)
    return _last(talib.SMA(_array(values), timeperiod=window), ago)


def rsi_series(values: Sequence[float], period: int = 14) -> np.ndarray:
    """Wilder's Relative Strength Index (0-100) at every value, NaN until there's enough data
    (TA-Lib RSI): one call for a rule that reads several days."""
    if period < 2 or len(values) <= period:
        return np.full(len(values), np.nan)
    return talib.RSI(_array(values), timeperiod=period)


def rsi(values: Sequence[float], period: int = 14, ago: int = 0) -> Optional[float]:
    """Wilder's RSI `ago` values back from the latest; None without enough data."""
    return _last(rsi_series(values, period), ago)


def atr(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float],
        period: int = 14) -> Optional[float]:
    """Wilder's Average True Range of the latest bar, in price units (TA-Lib ATR)."""
    if period < 1 or len(closes) <= period:
        return None
    return _last(talib.ATR(_array(highs), _array(lows), _array(closes), timeperiod=period))


def pct_change(values: Sequence[float], periods: int) -> Optional[float]:
    """Percent change over the last `periods` values, 12.5 = +12.5% (TA-Lib ROC)."""
    if periods < 1 or len(values) <= periods:
        return None
    return _last(talib.ROC(_array(values), timeperiod=periods))


def slope(values: Sequence[float]) -> float:
    """Least-squares slope per step over all the values (TA-Lib LINEARREG_SLOPE); 0 if < 2."""
    if len(values) < 2:
        return 0.0
    return _last(talib.LINEARREG_SLOPE(_array(values), timeperiod=len(values)))


def down_streak(closes: Sequence[float]) -> int:
    """How many closes in a row, up to the latest, were lower than the one before."""
    n = 0
    while n + 1 < len(closes) and closes[-1 - n] < closes[-2 - n]:
        n += 1
    return n


def avg_volume(bars: Sequence[Bar], days: int, dollars: bool = False) -> Optional[float]:
    """Average shares traded a day (dollars=True: close x shares) over the last `days` bars whose
    volume is known (completed days); None if no bar's volume is known."""
    known = [b.volume * (b.close if dollars else 1) for b in bars if b.volume is not None]
    known = known[max(len(known) - days, 0):]
    return sum(known) / len(known) if known else None


def percentile(value: float, sorted_values: Sequence[float]) -> Optional[float]:
    """Where value falls among sorted_values (ascending), 0-100: the share of them at or below
    it (bisect). None if there are none."""
    if not sorted_values:
        return None
    return bisect_right(sorted_values, value) / len(sorted_values) * 100


def percentile_ranks(scores: Dict[str, float]) -> Dict[str, int]:
    """{key: score} -> {key: 1-99}, higher score = higher rank (like IBD's RS rating; pandas rank)."""
    if len(scores) == 1:
        return {k: 99 for k in scores}
    s = pd.Series(scores, dtype=float)
    ranks = (s.rank(method="first") - 1) / (len(s) - 1)
    return {k: int(round(1 + 98 * r)) for k, r in ranks.items()}

"""
The price data every algorithm takes: a plain list of daily Bars.

Algorithms never fetch data themselves. The service (../service.py) loads bars
from Alpaca and converts them; tests build them by hand. That keeps every
algorithm testable with made-up prices.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from typing import Iterable, List


@dataclass(frozen=True)
class Bar:
    date: date
    open: float
    high: float
    low: float
    close: float


def _ok(x) -> bool:
    return isinstance(x, (int, float)) and math.isfinite(x) and x > 0


def clean_bars(bars: Iterable[Bar]) -> List[Bar]:
    """Oldest first, one bar per date, dropping bars with missing/zero/inconsistent prices."""
    by_date = {}
    for b in bars:
        if b is None or b.date is None:
            continue
        if not all(_ok(v) for v in (b.open, b.high, b.low, b.close)) or b.high < b.low:
            continue
        by_date[b.date] = b          # a later duplicate replaces an earlier one
    return [by_date[d] for d in sorted(by_date)]

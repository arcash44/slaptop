"""
The price data every algorithm takes: a plain list of Bars.

Algorithms never fetch data themselves. The service (../price_service.py) loads bars from
Alpaca and cleans them once, as they're loaded (clean_bars); tests build them by hand. That
keeps every algorithm testable with made-up prices.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from typing import Iterable, List, Optional


@dataclass(frozen=True)
class Bar:
    """
    One period's prices and the shares traded in it.

    volume is None only on today's bar while the session is still open: that day's volume is
    partial, and comparing it with full days would make every stock look quiet. The price
    service guarantees this (../price_service.py); Alpaca's historical bars always carry volume.
    Rules read volume only through indicators.avg_volume, which skips an unknown one.
    """
    date: date
    open: float
    high: float
    low: float
    close: float
    volume: Optional[float]


def _ok(x) -> bool:
    return isinstance(x, (int, float)) and math.isfinite(x) and x > 0


def clean_bars(bars: Iterable[Bar]) -> List[Bar]:
    """Oldest first, one bar per date, dropping bars with missing/zero/inconsistent prices or a
    negative volume (an unknown volume, None, is kept)."""
    by_date = {}
    for b in bars:
        if b is None or b.date is None:
            continue
        if not all(_ok(v) for v in (b.open, b.high, b.low, b.close)) or b.high < b.low:
            continue
        if b.volume is not None and not b.volume >= 0:
            continue
        by_date[b.date] = b          # a later duplicate replaces an earlier one
    return [by_date[d] for d in sorted(by_date)]

"""
Connors RSI(2) pullback: a short, sharp dip inside a long-term uptrend.

From Larry Connors and Cesar Alvarez, "Short Term Trading Strategies That Work" (2008).
A stock passes when ALL three rules hold on its daily closes:

    1. uptrend      price above its `trend_sma`-day moving average (200): the long-term
                    trend is up, so the dip is a pullback, not a breakdown
    2. oversold     the `rsi_period`-day RSI (2) is at or below `max_rsi` (10). Connors' own
                    cut-off is 5; 10 gives more candidates
    3. still_down   price below its `exit_sma`-day average (5). The usual exit is a close
                    back above it, so a stock already above it has finished bouncing

Stronger setups have a lower RSI, so results rank by how oversold they are.
Pure logic: takes Bars, returns results (see screen.py). No data fetching, no web.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Mapping, Sequence

from .bars import Bar, clean_bars
from .indicators import rsi, sma
from .screen import GROUPS, LAYOUT, RATED, Report, ScreenResult, judge, rank, reporter, texts

NEEDS = ()                        # prices only

RULES = {
    "uptrend": "Above its 200-day average (long-term uptrend)",
    "oversold": "2-day RSI oversold",
    "still_down": "Still below its 5-day average (hasn't bounced yet)",
}
TEXTS = texts(RULES)


@dataclass(frozen=True)
class Settings:
    rsi_period: int               # RSI length: Connors uses 2 days
    max_rsi: float                # "oversold" at or below this (Connors: 5)
    trend_sma: int                # long-term trend filter
    exit_sma: int                 # short-term average the bounce usually reaches


def check(symbol: str, bars: Sequence[Bar], settings: Settings) -> ScreenResult:
    bars = clean_bars(bars)
    closes = [b.close for b in bars]
    res = ScreenResult(symbol)
    if len(closes) < max(settings.trend_sma, settings.exit_sma, settings.rsi_period + 1):
        res.eligible = False
        return res
    price = closes[-1]
    trend, exit_ma = sma(closes, settings.trend_sma), sma(closes, settings.exit_sma)
    value = rsi(closes, settings.rsi_period)
    res.metrics = {"price": price, "rsi": round(value, 2), "trend_sma": round(trend, 2),
                   "above_trend_pct": round((price / trend - 1) * 100, 2), "exit_sma": round(exit_ma, 2)}
    res.score = 100 - value                        # the more oversold, the stronger
    return judge(res, RULES, {
        "uptrend": price > trend,
        "oversold": value <= settings.max_rsi,
        "still_down": price < exit_ma,
    })


def check_watchlist(bars_by_symbol: Mapping[str, Sequence[Bar]],
                    settings: Settings) -> List[ScreenResult]:
    """Check every stock. Passing first, then closest to passing; most oversold first."""
    return rank([check(sym, bars, settings) for sym, bars in bars_by_symbol.items()])


report = reporter(RULES)

__all__ = ["LAYOUT", "GROUPS", "NEEDS", "RATED", "RULES", "TEXTS", "Settings", "Report", "report", "check", "check_watchlist"]

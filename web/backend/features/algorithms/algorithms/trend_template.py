"""
Minervini Trend Template: is the stock in a strong, established (Stage 2) uptrend?

From Mark Minervini's "Trade Like a Stock Market Wizard" (2013). A stock passes when
ALL eight rules hold on its daily closes:

    1. price_above_150_200   price above the 150-day and 200-day moving averages
    2. ma150_above_200       150-day average above the 200-day
    3. ma200_rising          200-day average higher than `rising_days` ago (about a month)
    4. ma50_above_150_200    50-day average above both the 150-day and 200-day
    5. price_above_50        price above the 50-day average
    6. above_52w_low         price at least `min_above_low_pct` (30%) above its 52-week low
    7. near_52w_high         price within `max_below_high_pct` (25%) of its 52-week high
    8. relative_strength     RS rating >= `min_rs` (70)

The RS rating is Investor's Business Daily's proprietary measure; this uses the common
open stand-in: 12-month performance weighted toward the latest quarter
(2 x 3-month + 6-month + 9-month + 12-month returns), ranked 1-99 against the other
stocks checked in the same run. So in a fund scan, RS 70 = beating 70% of the fund.

Pure logic: takes Bars, returns results (see screen.py). No data fetching, no web.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Mapping, Optional, Sequence

from .bars import Bar, clean_bars
from .indicators import pct_change, percentile_ranks, sma
from .screen import GROUPS, LAYOUT, Report, ScreenResult, judge, rank, reporter

NEEDS = ()                        # prices only

RULES = {
    "price_above_150_200": "Price above the 150- and 200-day averages",
    "ma150_above_200": "150-day average above the 200-day",
    "ma200_rising": "200-day average rising for a month",
    "ma50_above_150_200": "50-day average above the 150- and 200-day",
    "price_above_50": "Price above the 50-day average",
    "above_52w_low": "Well above its 52-week low",
    "near_52w_high": "Near its 52-week high",
    "relative_strength": "Stronger than most of the fund (RS rating)",
}

YEAR = 252          # trading days in a year
QUARTER = 63        # trading days in three months


@dataclass(frozen=True)
class Settings:
    min_above_low_pct: float = 30.0      # rule 6: at least this % above the 52-week low
    max_below_high_pct: float = 25.0     # rule 7: no more than this % below the 52-week high
    rising_days: int = 21                # rule 3: 200-day average higher than this many days ago
    min_rs: int = 70                     # rule 8: RS rating (1-99) at least this


def rs_score(closes: Sequence[float]) -> Optional[float]:
    """IBD-style 12-month strength: 2 x 3-month + 6-month + 9-month + 12-month % returns."""
    parts = [pct_change(closes, n) for n in (QUARTER, 2 * QUARTER, 3 * QUARTER, YEAR)]
    if any(p is None for p in parts):
        return None
    return 2 * parts[0] + parts[1] + parts[2] + parts[3]


def check(symbol: str, bars: Sequence[Bar], rs_rating: Optional[int],
          settings: Settings = Settings()) -> ScreenResult:
    """The eight rules for one stock. rs_rating comes from check_watchlist (None = unknown)."""
    bars = clean_bars(bars)
    closes = [b.close for b in bars]
    res = ScreenResult(symbol)
    if len(bars) < YEAR + 1:
        res.eligible = False
        return res
    year = bars[-YEAR:]
    price = closes[-1]
    ma50, ma150, ma200 = sma(closes, 50), sma(closes, 150), sma(closes, 200)
    ma200_before = sma(closes, 200, ago=settings.rising_days)
    low52, high52 = min(b.low for b in year), max(b.high for b in year)
    above_low = (price / low52 - 1) * 100
    below_high = (1 - price / high52) * 100

    res.metrics = {"price": price, "ma50": round(ma50, 2), "ma150": round(ma150, 2),
                   "ma200": round(ma200, 2), "low52": low52, "high52": high52,
                   "above_low_pct": round(above_low, 2), "below_high_pct": round(below_high, 2),
                   "rs_rating": rs_rating}
    res.score = rs_rating or 0
    return judge(res, RULES, {
        "price_above_150_200": price > ma150 and price > ma200,
        "ma150_above_200": ma150 > ma200,
        "ma200_rising": ma200 > ma200_before,
        "ma50_above_150_200": ma50 > ma150 and ma50 > ma200,
        "price_above_50": price > ma50,
        "above_52w_low": above_low >= settings.min_above_low_pct,
        "near_52w_high": below_high <= settings.max_below_high_pct,
        "relative_strength": rs_rating is not None and rs_rating >= settings.min_rs,
    })


def check_watchlist(bars_by_symbol: Mapping[str, Sequence[Bar]],
                    settings: Settings = Settings()) -> List[ScreenResult]:
    """Rank RS across all the stocks given, then check each one. Passing first."""
    cleaned = {s: clean_bars(b) for s, b in bars_by_symbol.items()}
    scores: Dict[str, float] = {}
    for sym, bars in cleaned.items():
        score = rs_score([b.close for b in bars])
        if score is not None:
            scores[sym] = score
    ratings = percentile_ranks(scores) if scores else {}
    return rank([check(sym, bars, ratings.get(sym), settings) for sym, bars in cleaned.items()])


report = reporter(RULES)

__all__ = ["LAYOUT", "GROUPS", "NEEDS", "RULES", "Settings", "Report", "report", "rs_score", "check", "check_watchlist"]

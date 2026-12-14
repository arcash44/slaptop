"""
Minervini Trend Template: is the stock in a strong, established (Stage 2) uptrend, and is it a
leader setting up a tight base? Rated 1-5.

From Mark Minervini's "Trade Like a Stock Market Wizard" (2013). The eight rules, on daily
closes:

    1. price_above_150_200   price above the 150-day and 200-day moving averages
    2. ma150_above_200       150-day average above the 200-day
    3. ma200_rising          200-day average higher than `rising_days` ago (about a month)
    4. ma50_above_150_200    50-day average above both the 150-day and 200-day
    5. price_above_50        price above the 50-day average
    6. above_52w_low         price at least `min_above_low_pct` (30%) above its 52-week low
    7. near_52w_high         price within `max_below_high_pct` (25%) of its 52-week high
    8. relative_strength     RS rating >= `min_rs` (70)

The RS rating is Investor's Business Daily's proprietary measure; this uses the common open
stand-in, rs_score(): 12-month performance weighted toward the latest quarter (2 x 3-month +
6-month + 9-month + 12-month returns), ranked 1-99 against one fixed reference universe (the
RS_REFERENCE_FUND companies, ../strength_service.py), so it's the same in every scan.

Fits the pattern: a year of prices and a close above the 200-day average (anything else is in
Stage 3 or 4, not a weak Stage 2: left out, EXCLUDED). rate(), the first rule that matches wins:

    5 Leader     all 8 rules, RS at least leader_rs, within leader_max_below_high_pct of the high,
                 the 200-day higher than leader_rising_days ago (~5 months), at most
                 max_extended_pct above the 50-day, and a tight, quiet base: ATR(10) / ATR(50)
                 at most tight_atr_ratio and 10-day / 50-day volume at most dry_volume_ratio
                 (unknown volume: never a 5)
    4 Stage 2    all 8 rules (a YES)
    3 Building   7 of 8, failing only one of near_miss_rules (a base, or early Stage 2)
    2 Forming    rule 1 holds and at least 5 rules pass
    1 Weak       anything else: above the 200-day, but the averages are out of order

report() lists them best rating first, then strongest RS. Pure logic: takes each stock's
PriceSeries (bars.py), returns results. No data fetching, no web.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Mapping, Optional, Sequence, Tuple

from . import rated
from .bars import PriceSeries
from .indicators import atr, avg_volume, pct_change, percentile, sma
from .rated import RatedResult, Report

NEEDS = ("rs_reference",)         # besides prices: the sorted RS scores the RS rating ranks against

RULES = {
    "price_above_150_200": "Price above the 150- and 200-day averages",
    "ma150_above_200": "150-day average above the 200-day",
    "ma200_rising": "200-day average rising for a month",
    "ma50_above_150_200": "50-day average above the 150- and 200-day",
    "price_above_50": "Price above the 50-day average",
    "above_52w_low": "Well above its 52-week low",
    "near_52w_high": "Near its 52-week high",
    "relative_strength": "Stronger than most stocks (RS rating)",
}
# Reason codes, with the text shown to people: the two that leave a stock out, then one per rule
# (a rated NO carries the rules it fails, in RULES order).
REASONS = {
    "not_enough_data": "Not enough price history",
    "below_200_day": "Below its 200-day average (not in an uptrend)",
    **{key: f"Fails: {text}" for key, text in RULES.items()},
}
EXCLUDED = ("not_enough_data", "below_200_day")

# Each rating's name and what it means, shown to people.
RATINGS = {
    5: ("Leader", "A strong Stage 2 leader near its high, in a tight, quiet base"),
    4: ("Stage 2", "Passes all eight rules: a strong, established uptrend"),
    3: ("Building", "Seven of eight, missing only the high, the RS or a month of rising 200-day"),
    2: ("Forming", "Above its 150- and 200-day averages, with at least five rules"),
    1: ("Weak", "Above its 200-day average, but the averages are out of order"),
}

# Every text the page and the column guides show (the algorithm contract).
TEXTS = rated.texts(REASONS, EXCLUDED, RATINGS, rules=RULES, base={
    "tight": "tight", "loose": "loose", "dry": "volume drying", "busy": "volume normal",
    "unknown": "volume unknown", "atr_ratio": "ATR(10) ÷ ATR(50)",
    "volume_ratio": "Volume 10-day ÷ 50-day"})

YEAR = 252          # trading days in a year
QUARTER = 63        # trading days in three months
BASE_DAYS = 10      # the latest stretch of the base: its ATR and volume ...
LONG_DAYS = 50      # ... against this longer stretch's


@dataclass(frozen=True)
class Settings:
    min_above_low_pct: float          # rule 6: at least this % above the 52-week low
    max_below_high_pct: float         # rule 7: no more than this % below the 52-week high
    rising_days: int                  # rule 3: 200-day average higher than this many days ago
    min_rs: int                       # rule 8: RS rating (1-99) at least this
    leader_rs: int                    # 5 stars: RS at least this ...
    leader_max_below_high_pct: float  # ... within this % of the 52-week high ...
    leader_rising_days: int           # ... the 200-day higher than this many days ago ...
    max_extended_pct: float           # ... at most this % above the 50-day ...
    tight_atr_ratio: float            # ... ATR(10) / ATR(50) at most this ...
    dry_volume_ratio: float           # ... and 10-day / 50-day volume at most this
    near_miss_rules: Tuple[str, ...]  # 3 stars: 7 of 8, failing only one of these

    def __post_init__(self):
        if not set(self.near_miss_rules) <= set(RULES):
            raise ValueError("trend_template Settings: near_miss_rules must be keys of RULES")
        if self.leader_rs < self.min_rs:
            raise ValueError("trend_template Settings: leader_rs must be at least min_rs")


@dataclass
class TtResult(RatedResult):
    REASONS = REASONS
    RATINGS = RATINGS
    ma50: Optional[float] = None
    ma150: Optional[float] = None
    ma200: Optional[float] = None
    low52: Optional[float] = None
    high52: Optional[float] = None
    above_low_pct: Optional[float] = None
    below_high_pct: Optional[float] = None
    rs_rating: Optional[int] = None           # 1-99 against the reference (None = unknown)
    extended_pct: Optional[float] = None      # close vs. the 50-day average, %
    rising_long: bool = False                 # 200-day higher than leader_rising_days ago
    atr_ratio: Optional[float] = None         # ATR(10) / ATR(50): below 1 = tightening
    volume_ratio: Optional[float] = None      # 10-day / 50-day average volume (None = unknown)
    tight: bool = False                       # atr_ratio at most tight_atr_ratio
    quiet_volume: Optional[bool] = None       # volume_ratio at most dry_volume_ratio (None = unknown)
    passed: List[str] = field(default_factory=list)   # RULES keys, in order
    failed: List[str] = field(default_factory=list)


def rs_score(closes: Sequence[float]) -> Optional[float]:
    """IBD-style 12-month strength: 2 x 3-month + 6-month + 9-month + 12-month % returns."""
    parts = [pct_change(closes, n) for n in (QUARTER, 2 * QUARTER, 3 * QUARTER, YEAR)]
    if any(p is None for p in parts):
        return None
    return 2 * parts[0] + parts[1] + parts[2] + parts[3]


def rs_rating(score: Optional[float], reference: Sequence[float]) -> Optional[int]:
    """1-99: where the score falls among the reference's (sorted) scores."""
    pct = percentile(score, reference) if score is not None else None
    return None if pct is None else 1 + round(98 * pct / 100)


def judge(res: TtResult, checks: Mapping[str, bool]) -> None:
    """Fill passed / failed from {rule_key: bool}, in RULES order."""
    for key in RULES:
        (res.passed if checks[key] else res.failed).append(key)


def is_leader(r: TtResult, s: Settings) -> bool:
    """The extra bar a Stage 2 stock must clear to be rated 5 (a tight, quiet base included)."""
    return (r.rs_rating >= s.leader_rs and r.below_high_pct <= s.leader_max_below_high_pct
            and r.rising_long and r.extended_pct <= s.max_extended_pct
            and r.tight and r.quiet_volume is True)


def rate(r: TtResult, s: Settings) -> int:
    """1-5 for a stock that fits the pattern (the rules: the module docstring)."""
    if not r.failed:
        return 5 if is_leader(r, s) else 4
    if len(r.failed) == 1 and r.failed[0] in s.near_miss_rules:
        return 3
    if "price_above_150_200" in r.passed and len(r.passed) >= 5:
        return 2
    return 1


def _ratio(a: Optional[float], b: Optional[float]) -> Optional[float]:
    return None if a is None or not b else round(a / b, 3)


def _rising(closes: Sequence[float], ma200: float, days: int) -> bool:
    """The 200-day average is higher than `days` ago (too little history to tell: not rising)."""
    before = sma(closes, 200, ago=days)
    return before is not None and ma200 > before


def check(symbol: str, bars: PriceSeries, rs: Optional[int], settings: Settings) -> TtResult:
    """The eight rules and the rating for one stock; rs is its RS rating (None = unknown)."""
    s, res = settings, TtResult(symbol)
    if len(bars) < YEAR + 1:
        res.reasons = ["not_enough_data"]
        return res
    closes, year = bars.close, bars[-YEAR:]
    price = float(closes[-1])
    ma50, ma150, ma200 = sma(closes, 50), sma(closes, 150), sma(closes, 200)
    res.price, res.price_date = price, bars.date(-1).isoformat()
    res.ma50, res.ma150, res.ma200 = round(ma50, 2), round(ma150, 2), round(ma200, 2)
    if price <= ma200:
        res.reasons = ["below_200_day"]
        return res

    low52, high52 = float(year.low.min()), float(year.high.max())
    above_low, below_high = (price / low52 - 1) * 100, (1 - price / high52) * 100
    res.eligible = True
    res.low52, res.high52, res.rs_rating = low52, high52, rs
    res.above_low_pct, res.below_high_pct = round(above_low, 2), round(below_high, 2)
    res.extended_pct = round((price / ma50 - 1) * 100, 2)
    res.rising_long = _rising(closes, ma200, s.leader_rising_days)
    res.atr_ratio = _ratio(atr(bars.high, bars.low, closes, BASE_DAYS),
                           atr(bars.high, bars.low, closes, LONG_DAYS))
    res.volume_ratio = _ratio(avg_volume(bars, BASE_DAYS), avg_volume(bars, LONG_DAYS))
    res.tight = res.atr_ratio is not None and res.atr_ratio <= s.tight_atr_ratio
    res.quiet_volume = None if res.volume_ratio is None else res.volume_ratio <= s.dry_volume_ratio
    judge(res, {
        "price_above_150_200": price > ma150 and price > ma200,
        "ma150_above_200": ma150 > ma200,
        "ma200_rising": _rising(closes, ma200, s.rising_days),
        "ma50_above_150_200": ma50 > ma150 and ma50 > ma200,
        "price_above_50": price > ma50,
        "above_52w_low": above_low >= s.min_above_low_pct,
        "near_52w_high": below_high <= s.max_below_high_pct,
        "relative_strength": rs is not None and rs >= s.min_rs,
    })
    res.rating = rate(res, s)
    res.reasons = list(res.failed)
    return res


def check_watchlist(bars_by_symbol: Mapping[str, PriceSeries], settings: Settings,
                    rs_reference: Sequence[float]) -> List[TtResult]:
    """check() every stock, its RS rated against rs_reference (sorted scores of the reference
    fund's companies), never against the other stocks given."""
    return [check(sym, bars, rs_rating(rs_score(bars.close), rs_reference), settings)
            for sym, bars in bars_by_symbol.items()]


report = rated.reporter(EXCLUDED, tiebreak=lambda r: -(r.rs_rating or 0))

__all__ = ["NEEDS", "RULES", "REASONS", "EXCLUDED", "RATINGS", "TEXTS",
           "YEAR", "QUARTER", "BASE_DAYS", "LONG_DAYS", "Settings", "Report", "TtResult", "rs_score",
           "rs_rating", "judge", "is_leader", "rate", "check", "check_watchlist", "report"]

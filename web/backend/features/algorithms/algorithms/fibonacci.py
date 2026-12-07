"""
Fibonacci golden-ratio retracement: after one giant, clean rally over the lookback
(5 years by default), has the stock seriously pulled back, toward the 61.8%
retracement level of that WHOLE rally (not just the latest leg of it)?

Pure logic: takes Bars (see bars.py), returns results. No data fetching, no web.
Every page and API that shows Fibonacci results calls check() / check_watchlist(),
so a change here shows up everywhere.

The rally ("the pattern") must pass every gate, or the stock is left out entirely:

    Step 1  find_rally()     the ABSOLUTE low and ABSOLUTE high of all the bars given (daily
                             lows/highs), with the low first. Measuring the biggest swing, not
                             a recent leg, is what keeps the levels meaningful. If the low came
                             after the high, the stock fell rather than rallied: left out
                             ("low_after_high").
    Step 2  big enough       gain = (high - low) / low * 100 >= min_gain_pct (e.g. 100%),
                             or left out ("small_rise"). No retracement is looked for.
    Step 3  clean rally      rally_dip(): the deepest drop INSIDE the rally, as a share of the
                             whole rally, must be <= max_rally_dip (e.g. 0.5). A rally that
                             already gave back half its gains on the way up isn't one clean
                             move: left out ("choppy_rally").
    Step 4  still intact     since the peak, no close below the invalidation level (the next
                             Fibonacci level past the one tested: 78.6% for 61.8%). Closing
                             through it means the pullback broke the pattern: left out
                             ("broke_down"). This is the usual retracement stop rule.
    Step 5  serious pullback retrace = (high - price) / (high - low): today's price must have given
                             back at least min_retrace of the whole rally (e.g. 0.382, the first
                             Fibonacci level). A stock just off its high is left out
                             ("shallow_pullback").

Then, for stocks that passed:

    Step 6  fib_level()      level = high - (high - low) * ratio   (61.8% = the golden ratio)
    Step 7  check()          YES only if ALL of:
                               - close:    |price - level| / level * 100 <= tolerance
                               - above:    still above the level, coming down toward it
                                           (below it by more than the tolerance = "breached")
                               - toward:   distance to the level shrinking over the last N days
                                           (linear-regression slope, not just first vs last)
                               - complete: the latest bar is after the peak
    check_watchlist()        check() over many stocks: YES first, then closest; left-out last
    report()                 the page's two lists: every stock within near_pct of its level,
                             then the next closest (within closest_pct, or the closest_count nearest)

Settings (the check) and Report (the lists) are dataclasses; the feature's values are
set in ../config.py. The algorithm contract this follows is in __init__.py.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import List, Mapping, Optional, Sequence

from .bars import Bar, clean_bars
from .indicators import slope

LAYOUT = "fibonacci"
GROUPS = ("near", "closest")
NEEDS = ()                        # prices only

# Reason codes for a NO, with the text shown to people.
REASONS = {
    "not_enough_data": "Not enough price history",
    "low_after_high": "Its lowest low came after its highest high (it fell, not rallied)",
    "small_rise": "No big enough rally",
    "choppy_rally": "The rally wasn't one clean move up",
    "broke_down": "The pullback already closed through the deeper level",
    "shallow_pullback": "Has barely pulled back from its high",
    "swing_not_complete": "Still at its peak (no pullback yet)",
    "not_close_enough": "Not close enough to the level",
    "wrong_side": "Just below the level",
    "breached": "Already fell through the level",
    "moving_away": "Not moving toward the level",
}
# Stocks with these reasons don't fit the pattern: never shown in the results lists.
EXCLUDED = ("not_enough_data", "low_after_high", "small_rise", "choppy_rally", "broke_down",
            "shallow_pullback")

LEVELS = (0.236, 0.382, 0.5, 0.618, 0.786, 1.0)   # the standard Fibonacci retracement levels


@dataclass(frozen=True)
class Settings:
    ratio: float = 0.618                      # retracement level: 0.382, 0.5, 0.618, 0.786, ...
    tolerance_pct: float = 2.0                # "close enough" distance from the level, in %
    min_gain_pct: float = 100.0               # rallies smaller than this are left out
    max_rally_dip: Optional[float] = 0.5      # deepest drop inside the rally, share of it (None = off)
    invalidation_ratio: Optional[float] = None  # close past this level = broken (None = next level)
    min_retrace: Optional[float] = 0.382      # must have given back this share of the rally (None = off)
    trend_days: int = 5                       # recent trading days used to judge direction
    min_days: int = 50                        # fewer trading days than this = "not enough data"


@dataclass(frozen=True)
class Report:
    near_pct: float = 3.0                     # list 1: every stock within this % of its level
    closest_pct: Optional[float] = None       # list 2: every other stock within this % ...
    closest_count: int = 10                   # ... or, when closest_pct is None, the next N closest


@dataclass(frozen=True)
class Rally:
    low: float
    low_date: object
    high: float
    high_date: object
    low_index: int = 0
    high_index: int = 0

    @property
    def range(self) -> float:
        return self.high - self.low

    @property
    def gain_pct(self) -> float:
        return self.range / self.low * 100


@dataclass
class FibResult:
    symbol: str
    signal: str = "NO"                    # "YES" or "NO"
    reasons: List[str] = field(default_factory=list)
    eligible: bool = False                # fits the pattern (False = left out of the lists)
    swing_low: Optional[float] = None
    swing_low_date: Optional[str] = None
    swing_high: Optional[float] = None
    swing_high_date: Optional[str] = None
    range: Optional[float] = None
    gain_pct: Optional[float] = None      # size of the rally, low -> high
    rally_dip: Optional[float] = None     # deepest drop inside the rally, share of the rally
    invalidation: Optional[float] = None  # price whose close-through breaks the pattern
    pullback_low: Optional[float] = None  # lowest close since the peak
    retrace: Optional[float] = None       # share of the rally given back so far (0.6 = 60%)
    ratio: Optional[float] = None
    level: Optional[float] = None
    price: Optional[float] = None
    price_date: Optional[str] = None
    distance_pct: Optional[float] = None  # |price - level| / level * 100
    side: Optional[str] = None            # "above" or "below" the level
    breached: bool = False
    trend: Optional[str] = None           # "toward", "away", or "flat"
    trend_slope: Optional[float] = None   # change in distance per day (negative = closing in)

    @property
    def is_yes(self) -> bool:
        return self.signal == "YES"

    def to_dict(self) -> dict:
        d = asdict(self)
        d["reason_text"] = [REASONS.get(r, r) for r in self.reasons]
        return d


# ---------------------------------------------------------------- step 1
def find_rally(bars: Sequence[Bar]) -> Optional[Rally]:
    """
    The absolute low and absolute high of all the bars (the first time each was reached).
    None if there's no data, or the low came on or after the high (the stock fell).
    """
    if not bars:
        return None
    lo = min(range(len(bars)), key=lambda i: bars[i].low)
    hi = max(range(len(bars)), key=lambda i: bars[i].high)
    if lo >= hi:
        return None
    return Rally(bars[lo].low, bars[lo].date, bars[hi].high, bars[hi].date, lo, hi)


# ---------------------------------------------------------------- step 3
def rally_dip(bars: Sequence[Bar], rally: Rally) -> float:
    """Deepest drop from a running high to a later low inside the rally, as a share of the rally."""
    peak, worst = bars[rally.low_index].high, 0.0
    for b in bars[rally.low_index:rally.high_index + 1]:
        worst = max(worst, peak - b.low)
        peak = max(peak, b.high)
    return worst / rally.range


# ---------------------------------------------------------------- step 4
def invalidation_ratio(ratio: float, setting: Optional[float] = None) -> float:
    """The level whose close-through breaks the pattern: the setting, or the next level past ratio."""
    if setting is not None and setting > ratio:
        return setting
    return next((lv for lv in LEVELS if lv > ratio), 1.0)


# ---------------------------------------------------------------- step 6
def fib_level(rally: Rally, ratio: float = 0.618) -> float:
    return rally.high - rally.range * ratio


# ---------------------------------------------------------------- step 7
def _iso(d) -> Optional[str]:
    return d.isoformat() if hasattr(d, "isoformat") else (str(d) if d is not None else None)


def check(symbol: str, bars: Sequence[Bar], settings: Settings = Settings()) -> FibResult:
    """Is this stock pulling back toward the golden-ratio level of a big rally? See the module docstring."""
    res = FibResult(symbol=symbol, ratio=settings.ratio)
    bars = clean_bars(bars)
    if len(bars) < settings.min_days:
        res.reasons = ["not_enough_data"]
        return res

    rally = find_rally(bars)
    if rally is None:                          # fell: unless it barely moved at all
        moved = (max(b.high for b in bars) - min(b.low for b in bars)) / min(b.low for b in bars) * 100
        res.reasons = ["small_rise" if moved < settings.min_gain_pct else "low_after_high"]
        return res
    res.swing_low, res.swing_low_date = rally.low, _iso(rally.low_date)
    res.swing_high, res.swing_high_date = rally.high, _iso(rally.high_date)
    res.range = round(rally.range, 4)
    res.gain_pct = round(rally.gain_pct, 2)
    if rally.gain_pct < settings.min_gain_pct:
        res.reasons = ["small_rise"]           # no big rally: don't look for a retracement
        return res
    dip = rally_dip(bars, rally)
    res.rally_dip = round(dip, 3)
    if settings.max_rally_dip is not None and dip > settings.max_rally_dip:
        res.reasons = ["choppy_rally"]
        return res
    breaks_at = fib_level(rally, invalidation_ratio(settings.ratio, settings.invalidation_ratio))
    after_peak = bars[rally.high_index + 1:]
    res.invalidation = round(breaks_at, 4)
    res.pullback_low = min((b.close for b in after_peak), default=None)
    if res.pullback_low is not None and res.pullback_low < breaks_at:
        res.reasons = ["broke_down"]
        return res
    res.retrace = round((rally.high - bars[-1].close) / rally.range, 3)
    if settings.min_retrace is not None and res.retrace < settings.min_retrace:
        res.reasons = ["shallow_pullback"]
        return res
    res.eligible = True

    level = fib_level(rally, settings.ratio)
    last = bars[-1]
    price = last.close
    distance = abs(price - level) / level * 100
    above = price >= level

    res.level = round(level, 4)
    res.price, res.price_date = price, _iso(last.date)
    res.distance_pct = round(distance, 3)
    res.side = "above" if above else "below"

    # Trend: distance to the level over the last N closes; negative slope = closing in.
    recent = bars[-max(settings.trend_days, 2):]
    s = slope([abs(b.close - level) for b in recent])
    res.trend_slope = round(s, 4)
    res.trend = "toward" if s < 0 else ("away" if s > 0 else "flat")

    reasons = []
    if not last.date > rally.high_date:
        reasons.append("swing_not_complete")
    if not above:
        if distance > settings.tolerance_pct:
            res.breached = True
            reasons.append("breached")
        else:
            reasons.append("wrong_side")
    elif distance > settings.tolerance_pct:
        reasons.append("not_close_enough")
    if res.trend != "toward":
        reasons.append("moving_away")

    res.reasons = reasons
    res.signal = "NO" if reasons else "YES"
    return res


def check_watchlist(bars_by_symbol: Mapping[str, Sequence[Bar]],
                    settings: Settings = Settings()) -> List[FibResult]:
    """check() every stock. YES first, then closest to the level; left-out stocks last."""
    results = [check(sym, bars, settings) for sym, bars in bars_by_symbol.items()]
    return sorted(results, key=lambda r: (not r.is_yes, not r.eligible,
                                          r.distance_pct or 0.0, r.symbol))


# ---------------------------------------------------------------- the page's lists
def report(results: List[FibResult], options: Report = Report()) -> dict:
    """
    Stocks that fit the pattern, in two lists (closest to the level first): "near", every
    one within near_pct; "closest", the rest within closest_pct (or the next closest_count).
    Stocks that don't fit the pattern are only counted, by reason.
    """
    measured = sorted((r for r in results if r.eligible), key=lambda r: r.distance_pct)
    near = [r for r in measured if r.distance_pct <= options.near_pct]
    rest = [r for r in measured if r.distance_pct > options.near_pct]
    if options.closest_pct is not None:
        closest = [r for r in rest if r.distance_pct <= options.closest_pct]
    else:
        closest = rest[:options.closest_count]
    return {
        "reasons": dict(REASONS),
        "counts": {
            "checked": len(results),
            "measured": len(measured),
            "yes": sum(r.is_yes for r in results),
            "near": len(near),
            "left_out": len(results) - len(measured),
            **{reason: sum(reason in r.reasons for r in results) for reason in EXCLUDED},
        },
        "near": [r.to_dict() for r in near],
        "closest": [r.to_dict() for r in closest],
    }


__all__ = ["LAYOUT", "GROUPS", "NEEDS", "Settings", "Report", "FibResult", "Rally", "REASONS", "EXCLUDED",
           "LEVELS", "find_rally", "rally_dip", "invalidation_ratio", "fib_level",
           "check", "check_watchlist", "report"]

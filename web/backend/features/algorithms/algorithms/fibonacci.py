"""
Fibonacci retracement, done the way the practitioner sources describe it: measure the
stock's latest major rally, find its golden-ratio (61.8%) retracement level, and say YES
when the price has pulled back to that level, held it, turned back up, and at least one
other kind of support sits at the same price.

Pure logic: takes each stock's PriceSeries (see bars.py), returns results. No data fetching,
no web.
Every page and API that shows Fibonacci results calls check() / check_watchlist(), so a
change here shows up everywhere. Sources: METHOD_SOURCES in ../config.py.

How each choice follows the sources:
  - The swing is the LATEST major rally (ZigZag-style), not the window's absolute low and
    high: a stock that peaked, crashed and rallied again is measured on the new rally, and a
    stock in a long climb is measured from its last real low (one that came after a fall of
    swing_fall_pct), not from whatever day the 5-year window happens to start on.
  - Levels are measured on a log scale by default: these rallies are 100%+, and on a
    straight-line scale a 61.8% retracement of $10 -> $100 is $44, on a log scale $24
    (equal percentage moves count the same, as on a log chart).
  - "At the level" is a zone one ATR (average true range) either side of it, so a jumpy
    stock and a calm one are held to the same standard, not a fixed 2%.
  - YES needs a confirmed bounce (a rejection day in the zone, then a close above that day's
    high), not just a stock still falling toward the level.
  - YES also needs confluence: another reason for support at the same price.

The rally ("the pattern", _pattern()) must pass every gate, or the stock is left out entirely:

    Step 1  find_rally()      the latest swing up of at least min_gain_pct. Every high not
                              exceeded since is a possible peak; each one's rally starts at its
                              swing_low(): walking back from the peak, the first low that came
                              after a fall of at least swing_fall_pct and is at least min_gain_pct
                              below the peak (if none, the lowest low since the previous higher
                              high). The most recent rally big enough is taken. None big
                              enough: left out ("small_rise").
    Step 2  rally_dip()       the deepest drop INSIDE the rally, as a share of it, must be
                              <= max_rally_dip, or it wasn't one clean move ("choppy_rally").
    Step 3  still intact      since the peak, no close below the next Fibonacci level past the
                              one tested (78.6% for 61.8%): the standard stop ("broke_down").
    Step 4  real pullback     at least min_retrace of the rally given back ("shallow_pullback").
    Step 5  not stale         the pullback has lasted no longer than max_time_ratio x the rally,
                              in trading days ("stale_pullback").

Then, for stocks that passed, _measure() (all distances on the chosen scale):

    Step 6  fib_level()       level = high - (high - low) x ratio; the zone is level +- tolerance_atr ATRs
    Step 7  the stage         breached     closed below the zone
                              bouncing     the touch bar (touch_bar(): the lowest low of the last
                                           touch_days) reached the zone, it isn't today, and
                                           today's close is above its high (touch_high)
                              testing      closing inside the zone, not turned up yet
                              approaching  above the zone, distance shrinking
                              above        above the zone, not heading toward it
    Step 8  confluence()      other support within confluence_atr ATRs of the level:
                              sma          the sma_days moving average
                              prior_high   a swing high inside the rally (old resistance)
                              fib_cluster  a Fibonacci level of a smaller swing inside the rally
                              rsi_washout  RSI(rsi_days) at or below rsi_max in the last touch_days
    Step 9  check()           YES = bouncing, with at least min_confluence kinds of support
    Step 10 rate()            1-5, how strong the setup is (RATINGS). Each stock is rated on its
                              own result, never against the others, so a rating means the same
                              on every scan, fund and day. The first rule that matches wins:
                              5 Strong    YES, with at least rating_min_support kinds of support,
                                          no dip inside the rally deeper than rating_max_dip of
                                          it, within rating_max_atr ATRs of the level, a quiet
                                          pullback (quiet_pullback(): volume since the peak at
                                          most quiet_pullback_ratio of the rally's; unknown
                                          volume: no 5) and the sma_days average higher than
                                          rating_trend_days ago (trend_rising)
                              4 Good      YES
                              3 Building  bouncing without enough support for a YES, or at
                                          the level (testing) with at least one kind of support
                              2 Watch     at the level with no support, or approaching
                              1 Weak      above and not heading toward it, or breached

    check_watchlist()         check() over many stocks
    report()                  the page's one list (rated.py): best rating first, then closest to
                              the level in ATRs; counts by reason, stage and rating

Settings (the check) is a dataclass with no defaults: every value is set in ../config.py, like
the shared rated.Report (the list). The algorithm contract this follows is in __init__.py.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date
from typing import Dict, List, Mapping, Optional, Sequence

import numpy as np

from . import rated
from .bars import PriceSeries
from .indicators import atr, avg_volume, rsi_series, slope, sma
from .rated import RatedResult, Report

NEEDS = ()                        # prices only

# Reason codes for a NO, with the text shown to people.
REASONS = {
    "not_enough_data": "Not enough price history",
    "small_rise": "No big enough rally",
    "choppy_rally": "The rally wasn't one clean move up",
    "broke_down": "The pullback already closed through the deeper level",
    "shallow_pullback": "Has barely pulled back from its high",
    "stale_pullback": "The pullback has lasted longer than the rally",
    "breached": "Fell through the level",
    "no_bounce_yet": "At the level, but hasn't turned up yet",
    "not_there_yet": "Coming down toward the level, not there yet",
    "moving_away": "Above the level and not heading toward it",
    "no_confluence": "Bouncing, but nothing else supports the level",
}
# Stocks with these reasons don't fit the pattern: never shown in the results lists.
EXCLUDED = ("not_enough_data", "small_rise", "choppy_rally", "broke_down", "shallow_pullback",
            "stale_pullback")

# Where a stock that fits the pattern is, relative to the level; the NO reason for each.
STAGES = {"bouncing": None, "testing": "no_bounce_yet", "approaching": "not_there_yet",
          "above": "moving_away", "breached": "breached"}
# Each stage's short name in the results table.
STAGE_LABELS = {"bouncing": "↗ bouncing", "testing": "at the level", "approaching": "↘ approaching",
                "above": "above", "breached": "fell through"}

# Kinds of support that can line up with the level (step 8), with the text shown to people.
CONFLUENCE = {
    "sma": "The long-term moving average is at the level",
    "prior_high": "An old high inside the rally (resistance turned support) is at the level",
    "fib_cluster": "A Fibonacci level of a smaller swing inside the rally is at the level",
    "rsi_washout": "Momentum (RSI) washed out on the pullback",
}
# Each kind's short name in the results table.
CONFLUENCE_LABELS = {"sma": "avg", "prior_high": "old high", "fib_cluster": "cluster", "rsi_washout": "RSI"}

# What confirms a setup, shown under its stage: the bounce's trigger, and a quiet pullback.
CONFIRMATIONS = {"closed_above": "closed above", "quiet_pullback": "quiet pullback"}

# The rest of the results table's words (fibonacci.js fills in each {name}): the Distance and
# Price → Level cells, the Rally cell (how long the rally took: rounded down, so "over" is true),
# and the algorithm's part of the summary line.
CELLS = {
    "distance_atr": "{n} ATR",
    "zone": "zone {low}–{high}",
    "rally": {"gain": "▲ +{n}%", "retracement": "retracement {pct}",
              "dates": "Rally from {low} to {high}"},
    "rally_length": {"under_month": "under a month",
                     "months": {"one": "over {n} month", "other": "over {n} months"},
                     "years": "over {n} years"},
    "summary": {"bouncing": "{n} bouncing", "level": "at the {ratio} level"},
}

# Each rating's name and what it means, shown to people (step 10).
RATINGS = {
    5: ("Strong", "Bounced off the level with plenty of support, after a clean rally, "
                  "on a quiet pullback in a rising trend"),
    4: ("Good", "Bounced off the level, with support"),
    3: ("Building", "Bouncing without enough support yet, or at the level with support"),
    2: ("Watch", "At the level without support, or coming down toward it"),
    1: ("Weak", "Above the level and not heading toward it, or fell through it"),
}

LEVELS = (0.236, 0.382, 0.5, 0.618, 0.786, 1.0)   # the standard Fibonacci retracement levels
CLUSTER_RATIOS = (0.382, 0.5, 0.618, 0.786)        # levels of smaller swings checked for a cluster

# Every text the page and the column guides show (the algorithm contract).
TEXTS = rated.texts(REASONS, EXCLUDED, RATINGS, stages=STAGES, stage_labels=STAGE_LABELS,
                    confluence=CONFLUENCE, confluence_labels=CONFLUENCE_LABELS,
                    confirmations=CONFIRMATIONS, cells=CELLS)


@dataclass(frozen=True)
class Settings:
    ratio: float                     # retracement level: 0.382, 0.5, 0.618, 0.786, ...
    log_scale: bool                  # measure on a log scale (False = straight-line)
    min_gain_pct: float              # rallies smaller than this are left out
    swing_fall_pct: float            # a rally starts at a low that came after a fall this big
    max_rally_dip: Optional[float]   # deepest drop inside the rally, share of it (None = off)
    min_retrace: Optional[float]     # must have given back this share of the rally (None = off)
    max_time_ratio: Optional[float]  # pullback days / rally days at most this (None = off)
    atr_days: int                    # average true range length
    tolerance_atr: float             # the zone: the level +- this many ATRs
    touch_days: int                  # the touch bar: the lowest low of this many recent days
    trend_days: int                  # recent trading days used to judge toward / away
    confluence_atr: float            # other support counts within this many ATRs
    min_confluence: int              # YES needs at least this many kinds of support
    sma_days: int                    # the moving average checked for confluence
    rsi_days: int                    # RSI length for the washout check
    rsi_max: float                   # RSI at or below this on the pullback = washed out
    pivot_bars: int                  # a swing high/low is the extreme of this many bars each side
    cluster_swings: int              # the latest N smaller swings checked for a cluster
    rating_min_support: int          # a 5 rating needs this many kinds of support ...
    rating_max_dip: float            # ... a rally with no dip deeper than this share of it ...
    rating_max_atr: float            # ... the price within this many ATRs of the level ...
    quiet_pullback_ratio: float      # ... volume since the peak at most this share of the rally's ...
    rating_trend_days: int           # ... and the sma_days average higher than this many days ago
    min_days: int                    # fewer trading days than this = "not enough data"

    def __post_init__(self):
        if self.touch_days < 1 or self.trend_days < 2:
            raise ValueError("fibonacci Settings: touch_days must be at least 1 and trend_days at least 2")


@dataclass(frozen=True)
class Rally:
    low: float
    low_date: date
    high: float
    high_date: date
    low_index: int                   # which bars the low and the high are
    high_index: int

    @property
    def gain_pct(self) -> float:
        return (self.high - self.low) / self.low * 100


@dataclass
class FibResult(RatedResult):
    REASONS = REASONS
    RATINGS = RATINGS
    scale: str = "log"                    # "log" or "linear"
    swing_low: Optional[float] = None
    swing_low_date: Optional[str] = None
    swing_high: Optional[float] = None
    swing_high_date: Optional[str] = None
    gain_pct: Optional[float] = None      # size of the rally, low -> high
    rally_dip: Optional[float] = None     # deepest drop inside the rally, share of the rally
    rally_days: Optional[int] = None      # trading days from the low to the peak
    pullback_days: Optional[int] = None   # trading days since the peak
    invalidation: Optional[float] = None  # price whose close-through breaks the pattern
    pullback_low: Optional[float] = None  # lowest close since the peak
    retrace: Optional[float] = None       # share of the rally given back so far (0.6 = 60%)
    ratio: Optional[float] = None
    level: Optional[float] = None
    zone_low: Optional[float] = None      # the level -+ tolerance_atr ATRs
    zone_high: Optional[float] = None
    atr: Optional[float] = None
    distance_pct: Optional[float] = None  # |price - level| / level * 100
    distance_atr: Optional[float] = None  # (price - level) / ATR: negative = below the level
    stage: Optional[str] = None           # one of STAGES
    touch_high: Optional[float] = None    # the touch bar's high: a close above it is the bounce
    quiet_pullback: Optional[bool] = None # lighter volume since the peak than in the rally (None = unknown)
    trend_rising: bool = False            # the sma_days average higher than rating_trend_days ago
    trend: Optional[str] = None           # distance to the level: "toward", "away", or "flat"
    trend_slope: Optional[float] = None   # change in distance per day (negative = closing in)
    confluence: List[str] = field(default_factory=list)   # keys of CONFLUENCE found


# ---------------------------------------------------------------- the scale
def _to(x: float, log: bool) -> float:
    return math.log(x) if log else x


def fib_level(high: float, low: float, ratio: float, log: bool) -> float:
    """The price `ratio` of the way back down a swing from low to high, on a log or
    straight-line scale."""
    hi, lo = _to(high, log), _to(low, log)
    y = hi - (hi - lo) * ratio
    return math.exp(y) if log else y


def retracement(high: float, low: float, price: float, log: bool) -> float:
    """How much of a swing from low to high `price` has given back: 0 = at the high, 1 = at the low."""
    hi, lo = _to(high, log), _to(low, log)
    return (hi - _to(price, log)) / (hi - lo)


# ---------------------------------------------------------------- step 1
def swing_low(highs: Sequence[float], lows: Sequence[float], start: int, peak: int, min_gain_pct: float,
              fall_pct: float) -> int:
    """
    Where the rally up to bar `peak` starts, as ZigZag finds it: walking back from the peak
    (no further than `start`), the first low that came after a fall of at least fall_pct
    (some earlier high is that much above it) and that the peak is at least min_gain_pct
    above. A low after a smaller fall is a dip inside the rally, not its start. If there's
    no such low, the lowest low from `start` on (the rally began before the window did).
    """
    lo, confirmed = None, False
    for i in range(peak - 1, start - 1, -1):
        if lo is None or lows[i] < lows[lo]:
            lo, confirmed = i, False                       # a new lowest low, going back
        elif not confirmed and lows[lo] <= highs[i] * (1 - fall_pct / 100):
            confirmed = True                               # it came after a real fall
            if (highs[peak] - lows[lo]) / lows[lo] * 100 >= min_gain_pct:
                return lo
    return lo


def find_rally(bars: PriceSeries, min_gain_pct: float, fall_pct: float) -> Optional[Rally]:
    """
    The latest major swing up. Every high that hasn't been exceeded since is a possible peak
    (scanning back from today, each one higher than the last); its rally starts at its
    swing_low() since the previous higher high. The most recent rally of at least
    min_gain_pct is returned; if none is that big, the biggest one (so its size can be shown);
    None if prices only ever fell. Of equal highs the latest is the peak: the pullback starts
    when the price last left the top.
    """
    highs, lows = bars.high.tolist(), bars.low.tolist()
    peaks, top = [], -math.inf
    for i in range(len(highs) - 1, -1, -1):
        if highs[i] > top:
            peaks.append(i)
            top = highs[i]
    biggest = None
    for n, hi in enumerate(peaks):
        start = peaks[n + 1] + 1 if n + 1 < len(peaks) else 0
        if start >= hi:
            continue
        lo = swing_low(highs, lows, start, hi, min_gain_pct, fall_pct)
        if lows[lo] >= highs[hi]:
            continue
        rally = Rally(lows[lo], bars.date(lo), highs[hi], bars.date(hi), lo, hi)
        if rally.gain_pct >= min_gain_pct:
            return rally
        if biggest is None or rally.gain_pct > biggest.gain_pct:
            biggest = rally
    return biggest


# ---------------------------------------------------------------- step 2
def rally_dip(bars: PriceSeries, rally: Rally, log: bool) -> float:
    """Deepest drop from a running high to a later low inside the rally, as a share of the rally."""
    inside = bars[rally.low_index:rally.high_index + 1]
    highs, lows = inside.high.tolist(), inside.low.tolist()
    peak, worst = _to(highs[0], log), 0.0
    for high, low in zip(highs, lows):
        worst = max(worst, peak - _to(low, log))
        peak = max(peak, _to(high, log))
    return worst / (_to(rally.high, log) - _to(rally.low, log))


# ---------------------------------------------------------------- step 3
def invalidation_ratio(ratio: float) -> float:
    """The level whose close-through breaks the pattern: the next standard level past ratio."""
    return next((lv for lv in LEVELS if lv > ratio), 1.0)


# ---------------------------------------------------------------- step 8
def pivots(bars: PriceSeries, start: int, end: int, k: int, kind: str) -> List[int]:
    """Indexes in [start, end) that are swing highs (kind "high") or swing lows ("low"):
    the highest high / lowest low of the k bars on each side and themselves."""
    values = bars.high.tolist() if kind == "high" else (-bars.low).tolist()
    return [i for i in range(max(start, k), min(end, len(values) - k))
            if values[i] == max(values[i - k:i + k + 1])]


def confluence(bars: PriceSeries, average: Optional[float], rally: Rally, level: float, reach: float,
               settings: Settings) -> List[str]:
    """The kinds of support (CONFLUENCE keys) found within `reach` (price units) of the level.
    `average` is the closes' sma_days average (None: too short)."""
    near = lambda price: abs(price - level) <= reach          # noqa: E731
    found = []
    if average is not None and near(average):
        found.append("sma")
    k = settings.pivot_bars
    if any(near(bars.high[i]) for i in pivots(bars, rally.low_index + 1, rally.high_index, k, "high")):
        found.append("prior_high")
    lows = pivots(bars, rally.low_index + 1, rally.high_index, k, "low")
    lows = lows[max(len(lows) - settings.cluster_swings, 0):]        # the latest N (0 = none):
    if any(near(fib_level(rally.high, bars.low[i], ratio, settings.log_scale))   # smaller swings,
           for i in lows for ratio in CLUSTER_RATIOS):                          # each up to the peak
        found.append("fib_cluster")
    momentum = rsi_series(bars.close, settings.rsi_days)[-settings.touch_days:]
    if any(m <= settings.rsi_max for m in momentum):                 # NaN (too early) is never <=
        found.append("rsi_washout")
    return found


# ---------------------------------------------------------------- step 7
def touch_bar(bars: PriceSeries, touch_days: int) -> int:
    """The index of the lowest low of the last touch_days bars (the latest, of equal lows):
    the rejection day, when sellers ran out."""
    lows = bars.low.tolist()
    start = max(len(lows) - touch_days, 0)
    return min(range(len(lows) - 1, start - 1, -1), key=lows.__getitem__)


def _stage(bars: PriceSeries, touch: Optional[int], zone_low: float, zone_high: float, trend: str) -> str:
    """Where the price is relative to the zone; touch is the touch bar if it reached the zone."""
    price = bars.close[-1]
    if price < zone_low:
        return "breached"
    if touch is not None and touch != len(bars) - 1 and price > bars.high[touch]:
        return "bouncing"
    if price <= zone_high:
        return "testing"
    return "approaching" if trend == "toward" else "above"


def quiet_pullback(bars: PriceSeries, rally: Rally, ratio: float) -> Optional[bool]:
    """Average volume since the peak at most `ratio` x the rally's (completed days only);
    None if either is unknown."""
    since = bars[rally.high_index + 1:]
    during = bars[rally.low_index:rally.high_index + 1]
    after, before = avg_volume(since, len(since)), avg_volume(during, len(during))
    if after is None or not before:
        return None
    return after <= ratio * before


# ---------------------------------------------------------------- the check
def check(symbol: str, bars: PriceSeries, settings: Settings) -> FibResult:
    """Has this stock pulled back to the golden-ratio level of its latest big rally and
    bounced, with support lined up? See the module docstring."""
    res = FibResult(symbol=symbol, ratio=settings.ratio, scale="log" if settings.log_scale else "linear")
    rally = _pattern(bars, settings, res)
    if rally is None:
        return res
    res.eligible = True
    _measure(bars, rally, settings, res)
    if res.stage != "bouncing":
        res.reasons = [STAGES[res.stage]]
    elif len(res.confluence) < settings.min_confluence:
        res.reasons = ["no_confluence"]
    res.rating = rate(res, settings)
    return res


def _pattern(bars: PriceSeries, settings: Settings, res: FibResult) -> Optional[Rally]:
    """Steps 1-5: the rally, if the stock fits the pattern; else None, with the reason it's
    left out in res.reasons. Records the rally's numbers on res as it goes."""
    log = settings.log_scale
    if len(bars) < max(settings.min_days, settings.atr_days + 1):
        res.reasons = ["not_enough_data"]
        return None
    rally = find_rally(bars, settings.min_gain_pct, settings.swing_fall_pct)
    if rally is None:
        res.reasons = ["small_rise"]
        return None
    res.swing_low, res.swing_low_date = rally.low, rally.low_date.isoformat()
    res.swing_high, res.swing_high_date = rally.high, rally.high_date.isoformat()
    res.gain_pct = round(rally.gain_pct, 2)
    if rally.gain_pct < settings.min_gain_pct:
        res.reasons = ["small_rise"]           # no big rally: don't look for a retracement
        return None
    dip = rally_dip(bars, rally, log)
    res.rally_dip = round(dip, 3)
    if settings.max_rally_dip is not None and dip > settings.max_rally_dip:
        res.reasons = ["choppy_rally"]
        return None
    breaks_at = fib_level(rally.high, rally.low, invalidation_ratio(settings.ratio), log)
    res.invalidation = round(breaks_at, 4)
    since_peak = bars.close[rally.high_index + 1:]
    res.pullback_low = float(since_peak.min()) if len(since_peak) else None
    if res.pullback_low is not None and res.pullback_low < breaks_at:
        res.reasons = ["broke_down"]
        return None
    res.retrace = round(retracement(rally.high, rally.low, float(bars.close[-1]), log), 3)
    if settings.min_retrace is not None and res.retrace < settings.min_retrace:
        res.reasons = ["shallow_pullback"]
        return None
    res.rally_days = rally.high_index - rally.low_index
    res.pullback_days = len(bars) - 1 - rally.high_index
    if settings.max_time_ratio is not None and res.pullback_days > res.rally_days * settings.max_time_ratio:
        res.reasons = ["stale_pullback"]
        return None
    return rally


def _measure(bars: PriceSeries, rally: Rally, settings: Settings, res: FibResult) -> None:
    """Steps 6-8 for a stock that fits the pattern: the level and its zone, the stage, and the
    support lined up there, onto res."""
    level = fib_level(rally.high, rally.low, settings.ratio, settings.log_scale)
    closes = bars.close
    true_range = atr(bars.high, bars.low, closes, settings.atr_days)
    band = true_range * settings.tolerance_atr
    price = float(closes[-1])
    res.level, res.atr = round(level, 4), round(true_range, 4)
    res.zone_low, res.zone_high = round(level - band, 4), round(level + band, 4)
    res.price, res.price_date = price, bars.date(-1).isoformat()
    res.distance_pct = round(abs(price - level) / level * 100, 3)
    res.distance_atr = round((price - level) / true_range, 2)

    # Trend: distance to the level over the last N closes; negative slope = closing in.
    s = slope(np.abs(closes[-settings.trend_days:] - level))
    res.trend_slope = round(s, 4)
    res.trend = "toward" if s < 0 else ("away" if s > 0 else "flat")
    touch = touch_bar(bars, settings.touch_days)
    touched = bars.low[touch] <= level + band
    res.touch_high = float(bars.high[touch]) if touched else None
    res.stage = _stage(bars, touch if touched else None, level - band, level + band, res.trend)
    res.quiet_pullback = quiet_pullback(bars, rally, settings.quiet_pullback_ratio)
    average = sma(closes, settings.sma_days)
    before = sma(closes, settings.sma_days, ago=settings.rating_trend_days)
    res.trend_rising = before is not None and average > before
    reach = true_range * settings.confluence_atr
    res.confluence = confluence(bars, average, rally, level, reach, settings)


def check_watchlist(bars_by_symbol: Mapping[str, PriceSeries], settings: Settings) -> List[FibResult]:
    """check() every stock, in the order given (report() decides what's shown, and in what order)."""
    return [check(sym, bars, settings) for sym, bars in bars_by_symbol.items()]


# ---------------------------------------------------------------- step 10
def is_strong(r: FibResult, s: Settings) -> bool:
    """The extra bar a YES must clear to be rated 5."""
    return (len(r.confluence) >= s.rating_min_support
            and r.rally_dip <= s.rating_max_dip
            and abs(r.distance_atr) <= s.rating_max_atr
            and r.quiet_pullback is True
            and r.trend_rising)


def rate(r: FibResult, s: Settings) -> int:
    """1-5 for a stock that fits the pattern (the rules: step 10 in the module docstring)."""
    if r.stage == "bouncing" and len(r.confluence) >= s.min_confluence:     # step 9: a YES
        return 5 if is_strong(r, s) else 4
    if r.stage == "bouncing" or (r.stage == "testing" and r.confluence):
        return 3
    if r.stage in ("testing", "approaching"):
        return 2
    return 1                                          # above and drifting, or breached


# ---------------------------------------------------------------- the page's list
def stage_counts(ranked: List[FibResult]) -> Dict[str, Dict[str, int]]:
    """How many of the stocks that fit the pattern are at each stage (the report's "stages")."""
    return {"stages": {stage: sum(r.stage == stage for r in ranked) for stage in STAGES}}


report = rated.reporter(EXCLUDED, tiebreak=lambda r: abs(r.distance_atr), extra_counts=stage_counts)


__all__ = ["NEEDS", "TEXTS", "Settings", "Report", "FibResult", "Rally",
           "REASONS", "EXCLUDED", "STAGES", "STAGE_LABELS", "CONFLUENCE", "CONFLUENCE_LABELS",
           "CONFIRMATIONS", "RATINGS", "LEVELS", "CLUSTER_RATIOS",
           "swing_low", "find_rally", "rally_dip", "invalidation_ratio", "fib_level", "retracement",
           "pivots", "confluence", "touch_bar", "quiet_pullback",
           "check", "check_watchlist", "is_strong", "rate", "stage_counts", "report"]

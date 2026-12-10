"""
Fibonacci retracement, done the way the practitioner sources describe it: measure the
stock's latest major rally, find its golden-ratio (61.8%) retracement level, and say YES
when the price has pulled back to that level, held it, turned back up, and at least one
other kind of support sits at the same price.

Pure logic: takes Bars (see bars.py), returns results. No data fetching, no web.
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
  - YES needs a confirmed bounce (price reached the zone and closes are now rising), not
    just a stock still falling toward the level.
  - YES also needs confluence: another reason for support at the same price.

The rally ("the pattern") must pass every gate, or the stock is left out entirely:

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

Then, for stocks that passed (all distances on the chosen scale):

    Step 6  fib_level()       level = high - (high - low) x ratio; the zone is level +- tolerance_atr ATRs
    Step 7  the stage         breached     closed below the zone
                              bouncing     a low reached the zone in the last touch_days, and
                                           closes over the last trend_days are rising
                              testing      closing inside the zone, not turning up yet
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
                                          it, and within rating_max_atr ATRs of the level
                              4 Good      YES
                              3 Building  bouncing without enough support for a YES, or at
                                          the level (testing) with at least one kind of support
                              2 Watch     at the level with no support, or approaching
                              1 Weak      above and not heading toward it, or breached

    check_watchlist()         check() over many stocks
    report()                  the page's one list, best setups first (rank()): every stock rated
                              always_show_rating or more, however many; then lower-rated ones,
                              but only while the list is shorter than max_shown

Settings (the check) and Report (the lists) are dataclasses with no defaults: every value is
set in ../config.py. The algorithm contract this follows is in __init__.py.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import List, Mapping, Optional, Sequence

from .bars import Bar, clean_bars
from .indicators import atr, rsi, slope, sma

LAYOUT = "fibonacci"
GROUPS = ("top",)
NEEDS = ()                        # prices only
RATED = True                      # every measured stock gets a 1-5 rating (step 10)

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

# Each rating's name and what it means, shown to people (step 10).
RATINGS = {
    5: ("Strong", "Bounced off the level with plenty of support, after a clean rally"),
    4: ("Good", "Bounced off the level, with support"),
    3: ("Building", "Bouncing without enough support yet, or at the level with support"),
    2: ("Watch", "At the level without support, or coming down toward it"),
    1: ("Weak", "Above the level and not heading toward it, or fell through it"),
}

LEVELS = (0.236, 0.382, 0.5, 0.618, 0.786, 1.0)   # the standard Fibonacci retracement levels
CLUSTER_RATIOS = (0.382, 0.5, 0.618, 0.786)        # levels of smaller swings checked for a cluster

# Every text the page and the column guides show (the algorithm contract).
TEXTS = {
    "reasons": REASONS,
    "excluded": list(EXCLUDED),
    "stages": STAGES,
    "stage_labels": STAGE_LABELS,
    "confluence": CONFLUENCE,
    "confluence_labels": CONFLUENCE_LABELS,
    "ratings": {str(n): {"label": label, "text": text} for n, (label, text) in RATINGS.items()},
}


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
    touch_days: int                  # a low in the zone this recently starts a bounce
    trend_days: int                  # recent trading days used to judge direction
    confluence_atr: float            # other support counts within this many ATRs
    min_confluence: int              # YES needs at least this many kinds of support
    sma_days: int                    # the moving average checked for confluence
    rsi_days: int                    # RSI length for the washout check
    rsi_max: float                   # RSI at or below this on the pullback = washed out
    pivot_bars: int                  # a swing high/low is the extreme of this many bars each side
    cluster_swings: int              # the latest N smaller swings checked for a cluster
    rating_min_support: int          # a 5 rating needs this many kinds of support ...
    rating_max_dip: float            # ... a rally with no dip deeper than this share of it ...
    rating_max_atr: float            # ... and the price within this many ATRs of the level
    min_days: int                    # fewer trading days than this = "not enough data"

    def __post_init__(self):
        if self.touch_days < 1 or self.trend_days < 2:
            raise ValueError("fibonacci Settings: touch_days must be at least 1 and trend_days at least 2")


@dataclass(frozen=True)
class Report:
    always_show_rating: int       # every stock rated this or more is shown, however many
    max_shown: int                # lower-rated stocks fill the list only up to this many


@dataclass(frozen=True)
class Rally:
    low: float
    low_date: date
    high: float
    high_date: date
    low_index: int = 0
    high_index: int = 0

    @property
    def gain_pct(self) -> float:
        return (self.high - self.low) / self.low * 100


@dataclass
class FibResult:
    symbol: str
    signal: str = "NO"                    # "YES" or "NO"
    reasons: List[str] = field(default_factory=list)
    eligible: bool = False                # fits the pattern (False = left out of the lists)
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
    price: Optional[float] = None
    price_date: Optional[str] = None
    distance_pct: Optional[float] = None  # |price - level| / level * 100
    distance_atr: Optional[float] = None  # (price - level) / ATR: negative = below the level
    stage: Optional[str] = None           # one of STAGES
    trend: Optional[str] = None           # distance to the level: "toward", "away", or "flat"
    trend_slope: Optional[float] = None   # change in distance per day (negative = closing in)
    confluence: List[str] = field(default_factory=list)   # keys of CONFLUENCE found
    rating: Optional[int] = None          # 1-5, how strong the setup is (None = left out)

    @property
    def is_yes(self) -> bool:
        return self.signal == "YES"

    @property
    def rating_label(self) -> Optional[str]:
        """The rating's name: "Strong", "Good", ... (RATINGS)."""
        return RATINGS[self.rating][0] if self.rating else None

    def to_dict(self) -> dict:
        d = asdict(self)
        d["rating_label"] = self.rating_label
        d["reason_text"] = [REASONS[r] for r in self.reasons]
        return d


# ---------------------------------------------------------------- the scale
def _to(x: float, log: bool) -> float:
    return math.log(x) if log else x


def fib_level(rally: Rally, ratio: float, log: bool) -> float:
    """The price `ratio` of the way back down the rally, on a log or straight-line scale."""
    hi, lo = _to(rally.high, log), _to(rally.low, log)
    y = hi - (hi - lo) * ratio
    return math.exp(y) if log else y


def retracement(rally: Rally, price: float, log: bool) -> float:
    """How much of the rally `price` has given back: 0 = at the high, 1 = at the low."""
    hi, lo = _to(rally.high, log), _to(rally.low, log)
    return (hi - _to(price, log)) / (hi - lo)


# ---------------------------------------------------------------- step 1
def swing_low(bars: Sequence[Bar], start: int, peak: int, min_gain_pct: float, fall_pct: float) -> int:
    """
    Where the rally up to bars[peak] starts, as ZigZag finds it: walking back from the peak
    (no further than `start`), the first low that came after a fall of at least fall_pct
    (some earlier high is that much above it) and that the peak is at least min_gain_pct
    above. A low after a smaller fall is a dip inside the rally, not its start. If there's
    no such low, the lowest low from `start` on (the rally began before the window did).
    """
    lo, confirmed = None, False
    for i in range(peak - 1, start - 1, -1):
        if lo is None or bars[i].low < bars[lo].low:
            lo, confirmed = i, False                       # a new lowest low, going back
        elif not confirmed and bars[lo].low <= bars[i].high * (1 - fall_pct / 100):
            confirmed = True                               # it came after a real fall
            if (bars[peak].high - bars[lo].low) / bars[lo].low * 100 >= min_gain_pct:
                return lo
    return lo


def find_rally(bars: Sequence[Bar], min_gain_pct: float, fall_pct: float) -> Optional[Rally]:
    """
    The latest major swing up. Every high that hasn't been exceeded since is a possible peak
    (scanning back from today, each one higher than the last); its rally starts at its
    swing_low() since the previous higher high. The most recent rally of at least
    min_gain_pct is returned; if none is that big, the biggest one (so its size can be shown);
    None if prices only ever fell. Of equal highs the latest is the peak: the pullback starts
    when the price last left the top.
    """
    peaks, top = [], -math.inf
    for i in range(len(bars) - 1, -1, -1):
        if bars[i].high > top:
            peaks.append(i)
            top = bars[i].high
    biggest = None
    for n, hi in enumerate(peaks):
        start = peaks[n + 1] + 1 if n + 1 < len(peaks) else 0
        if start >= hi:
            continue
        lo = swing_low(bars, start, hi, min_gain_pct, fall_pct)
        if bars[lo].low >= bars[hi].high:
            continue
        rally = Rally(bars[lo].low, bars[lo].date, bars[hi].high, bars[hi].date, lo, hi)
        if rally.gain_pct >= min_gain_pct:
            return rally
        if biggest is None or rally.gain_pct > biggest.gain_pct:
            biggest = rally
    return biggest


# ---------------------------------------------------------------- step 2
def rally_dip(bars: Sequence[Bar], rally: Rally, log: bool) -> float:
    """Deepest drop from a running high to a later low inside the rally, as a share of the rally."""
    peak, worst = _to(bars[rally.low_index].high, log), 0.0
    for b in bars[rally.low_index:rally.high_index + 1]:
        worst = max(worst, peak - _to(b.low, log))
        peak = max(peak, _to(b.high, log))
    return worst / (_to(rally.high, log) - _to(rally.low, log))


# ---------------------------------------------------------------- step 3
def invalidation_ratio(ratio: float) -> float:
    """The level whose close-through breaks the pattern: the next standard level past ratio."""
    return next((lv for lv in LEVELS if lv > ratio), 1.0)


# ---------------------------------------------------------------- step 8
def pivots(bars: Sequence[Bar], start: int, end: int, k: int, kind: str) -> List[int]:
    """Indexes in [start, end) that are swing highs (kind "high") or swing lows ("low"):
    the highest high / lowest low of the k bars on each side and themselves."""
    pick = (lambda b: b.high) if kind == "high" else (lambda b: -b.low)
    found = []
    for i in range(max(start, k), min(end, len(bars) - k)):
        if pick(bars[i]) == max(pick(b) for b in bars[i - k:i + k + 1]):
            found.append(i)
    return found


def confluence(bars: Sequence[Bar], rally: Rally, level: float, reach: float,
               settings: Settings) -> List[str]:
    """The kinds of support (CONFLUENCE keys) found within `reach` (price units) of the level."""
    closes = [b.close for b in bars]
    near = lambda price: abs(price - level) <= reach          # noqa: E731
    found = []
    average = sma(closes, settings.sma_days)
    if average is not None and near(average):
        found.append("sma")
    k = settings.pivot_bars
    if any(near(bars[i].high) for i in pivots(bars, rally.low_index + 1, rally.high_index, k, "high")):
        found.append("prior_high")
    lows = pivots(bars, rally.low_index + 1, rally.high_index, k, "low")
    lows = lows[max(len(lows) - settings.cluster_swings, 0):]        # the latest N (0 = none)
    inner = [Rally(bars[i].low, bars[i].date, rally.high, rally.high_date) for i in lows]
    if any(near(fib_level(r, ratio, settings.log_scale)) for r in inner for ratio in CLUSTER_RATIOS):
        found.append("fib_cluster")
    momentum = [rsi(closes, settings.rsi_days, ago) for ago in range(settings.touch_days)]
    if any(m is not None and m <= settings.rsi_max for m in momentum):
        found.append("rsi_washout")
    return found


# ---------------------------------------------------------------- the check
def _stage(bars: Sequence[Bar], zone_low: float, zone_high: float, trend: str,
           settings: Settings) -> str:
    """Where the price is relative to the zone (step 7)."""
    price = bars[-1].close
    touched = min(b.low for b in bars[-settings.touch_days:]) <= zone_high
    rising = slope([b.close for b in bars[-settings.trend_days:]]) > 0
    if price < zone_low:
        return "breached"
    if touched and rising:
        return "bouncing"
    if price <= zone_high:
        return "testing"
    return "approaching" if trend == "toward" else "above"


def check(symbol: str, bars: Sequence[Bar], settings: Settings) -> FibResult:
    """Has this stock pulled back to the golden-ratio level of its latest big rally and
    bounced, with support lined up? See the module docstring."""
    log = settings.log_scale
    res = FibResult(symbol=symbol, ratio=settings.ratio, scale="log" if log else "linear")
    bars = clean_bars(bars)
    if len(bars) < max(settings.min_days, settings.atr_days + 1):
        res.reasons = ["not_enough_data"]
        return res

    rally = find_rally(bars, settings.min_gain_pct, settings.swing_fall_pct)
    if rally is None:
        res.reasons = ["small_rise"]
        return res
    res.swing_low, res.swing_low_date = rally.low, rally.low_date.isoformat()
    res.swing_high, res.swing_high_date = rally.high, rally.high_date.isoformat()
    res.gain_pct = round(rally.gain_pct, 2)
    if rally.gain_pct < settings.min_gain_pct:
        res.reasons = ["small_rise"]           # no big rally: don't look for a retracement
        return res
    dip = rally_dip(bars, rally, log)
    res.rally_dip = round(dip, 3)
    if settings.max_rally_dip is not None and dip > settings.max_rally_dip:
        res.reasons = ["choppy_rally"]
        return res
    breaks_at = fib_level(rally, invalidation_ratio(settings.ratio), log)
    res.invalidation = round(breaks_at, 4)
    res.pullback_low = min((b.close for b in bars[rally.high_index + 1:]), default=None)
    if res.pullback_low is not None and res.pullback_low < breaks_at:
        res.reasons = ["broke_down"]
        return res
    last = bars[-1]
    res.retrace = round(retracement(rally, last.close, log), 3)
    if settings.min_retrace is not None and res.retrace < settings.min_retrace:
        res.reasons = ["shallow_pullback"]
        return res
    res.rally_days = rally.high_index - rally.low_index
    res.pullback_days = len(bars) - 1 - rally.high_index
    if settings.max_time_ratio is not None and res.pullback_days > res.rally_days * settings.max_time_ratio:
        res.reasons = ["stale_pullback"]
        return res
    res.eligible = True

    level = fib_level(rally, settings.ratio, log)
    true_range = atr([b.high for b in bars], [b.low for b in bars], [b.close for b in bars],
                     settings.atr_days)
    band = true_range * settings.tolerance_atr
    price = last.close
    res.level, res.atr = round(level, 4), round(true_range, 4)
    res.zone_low, res.zone_high = round(level - band, 4), round(level + band, 4)
    res.price, res.price_date = price, last.date.isoformat()
    res.distance_pct = round(abs(price - level) / level * 100, 3)
    res.distance_atr = round((price - level) / true_range, 2)

    # Trend: distance to the level over the last N closes; negative slope = closing in.
    s = slope([abs(b.close - level) for b in bars[-settings.trend_days:]])
    res.trend_slope = round(s, 4)
    res.trend = "toward" if s < 0 else ("away" if s > 0 else "flat")
    res.stage = _stage(bars, level - band, level + band, res.trend, settings)
    res.confluence = confluence(bars, rally, level, true_range * settings.confluence_atr, settings)

    if res.stage != "bouncing":
        res.reasons = [STAGES[res.stage]]
    elif len(res.confluence) < settings.min_confluence:
        res.reasons = ["no_confluence"]
    res.signal = "NO" if res.reasons else "YES"
    res.rating = rate(res, settings)
    return res


def check_watchlist(bars_by_symbol: Mapping[str, Sequence[Bar]],
                    settings: Settings) -> List[FibResult]:
    """check() every stock, in the order given (report() decides what's shown, and in what order)."""
    return [check(sym, bars, settings) for sym, bars in bars_by_symbol.items()]


# ---------------------------------------------------------------- step 10
def is_strong(r: FibResult, s: Settings) -> bool:
    """The extra bar a YES must clear to be rated 5."""
    return (len(r.confluence) >= s.rating_min_support
            and r.rally_dip <= s.rating_max_dip
            and abs(r.distance_atr) <= s.rating_max_atr)


def rate(r: FibResult, s: Settings) -> int:
    """1-5 for a stock that fits the pattern (the rules: step 10 in the module docstring)."""
    if r.is_yes:
        return 5 if is_strong(r, s) else 4
    if r.stage == "bouncing" or (r.stage == "testing" and r.confluence):
        return 3
    if r.stage in ("testing", "approaching"):
        return 2
    return 1                                          # above and drifting, or breached


# ---------------------------------------------------------------- the page's list
def rank(results: List[FibResult]) -> List[FibResult]:
    """The stocks that fit the pattern, best setup first: highest rating, then (for the same
    rating) closest to the level in average daily ranges, then by symbol."""
    return sorted((r for r in results if r.eligible),
                  key=lambda r: (-r.rating, abs(r.distance_atr), r.symbol))


def shown(ranked: List[FibResult], options: Report) -> List[FibResult]:
    """Which of the ranked stocks the page shows: every one rated always_show_rating or more,
    however many; then the next best, only while the list is shorter than max_shown."""
    must = [r for r in ranked if r.rating >= options.always_show_rating]
    rest = [r for r in ranked if r.rating < options.always_show_rating]
    return must + rest[:max(options.max_shown - len(must), 0)]


def report(results: List[FibResult], options: Report) -> dict:
    """
    The page's one list, "top": the stocks shown (shown()), best first (rank()). Stocks that
    don't fit the pattern are only counted, by reason; those that do, by stage and by rating.
    """
    ranked = rank(results)
    top = shown(ranked, options)
    return {
        "counts": {
            "checked": len(results),
            "measured": len(ranked),
            "shown": len(top),
            "yes": sum(r.is_yes for r in results),
            "left_out": len(results) - len(ranked),
            **{reason: sum(reason in r.reasons for r in results) for reason in EXCLUDED},
        },
        "stages": {stage: sum(r.stage == stage for r in ranked) for stage in STAGES},
        "ratings": {str(n): sum(r.rating == n for r in ranked) for n in sorted(RATINGS, reverse=True)},
        "top": [r.to_dict() for r in top],
    }


__all__ = ["LAYOUT", "GROUPS", "NEEDS", "RATED", "TEXTS", "Settings", "Report", "FibResult", "Rally",
           "REASONS", "EXCLUDED", "STAGES", "STAGE_LABELS", "CONFLUENCE", "CONFLUENCE_LABELS", "RATINGS",
           "LEVELS", "CLUSTER_RATIOS", "swing_low", "find_rally", "rally_dip", "invalidation_ratio",
           "fib_level", "retracement", "pivots", "confluence", "check", "check_watchlist", "is_strong",
           "rate", "rank", "shown", "report"]

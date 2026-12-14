"""
Earnings per share as companies file them, and the trailing-twelve-month (TTM) EPS from them.

Algorithms never fetch data: the service turns SEC filings (backend/sources/sec_edgar.py) into
EpsFacts and passes them in; tests build them by hand. Each fact is one number a company reported for
one period: a quarter (~91 days), a year-to-date stretch (6 or 9 months), or a fiscal year.

ttm_eps() tries three standard ways, all ending at the company's latest reported period:

    1. annual     the latest period IS a fiscal year (a 10-K just came out): use it.
    2. ytd        last fiscal year + this year-to-date - the same year-to-date a year earlier.
                  How analysts compute TTM from a 10-Q; works for any fiscal calendar.
    3. quarters   the last four quarters added up. A quarter companies don't report on its
                  own (usually Q4, which is only inside the annual figure) is worked out as
                  the fiscal year minus its other three quarters.

None when the filings don't allow any of them (gaps, or no data at all).

ttm_history() is every TTM the filings allow, one per reported period, each with the day it
became public: the period's end plus the SEC's filing deadline (a 10-Q's for a quarter, a 10-K's
for a fiscal year), or its filing date if that came sooner. So a TTM never counts early, and a
later filing that repeats the period (next year's 10-Q restating it) doesn't make it count late.

Stock splits. EPS is per share, and a split changes the share count: NVDA's 10-for-1 split in
June 2024 cut its EPS to a tenth. A filing states EPS in the shares of the day it was filed
(companies restate older periods in later filings), so adjust_for_splits() divides each figure
by every split that took effect after it was filed. Then all figures, and today's price, are
in today's shares.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Dict, Iterable, List, Optional, Tuple

QUARTER_DAYS = (80, 100)          # a fact this long is one quarter
YEAR_DAYS = (350, 380)            # ... one fiscal year (52/53-week years included)
YTD_DAYS = (80, 300)              # ... a year-to-date stretch shorter than a year
SLACK = timedelta(days=10)        # period boundaries may differ by a few days (52/53-week calendars)
YEAR = timedelta(days=365)


@dataclass(frozen=True)
class EpsFact:
    start: date
    end: date
    value: float                  # earnings per share for start..end, in dollars
    filed: Optional[date] = None  # when the filing that states it was made; None = unknown
                                  # (taken as the period's end)

    @property
    def days(self) -> int:
        return (self.end - self.start).days


@dataclass(frozen=True)
class TtmEps:
    value: float                  # dollars per share over the last twelve months
    period_end: date              # the last day those twelve months cover
    method: str                   # "annual", "ytd" or "quarters" (see the module docstring)


@dataclass(frozen=True)
class Split:
    ex_date: date                 # first day the stock traded in the new shares
    ratio: float                  # new shares per old share: 10 for 10-for-1, 0.1 for 1-for-10


def adjust_for_splits(facts: Iterable[EpsFact], splits: Iterable[Split]) -> List[EpsFact]:
    """Every figure in today's shares: divided by each split that took effect after it was filed."""
    splits = [s for s in splits if s.ratio > 0]
    out = []
    for f in facts:
        as_of = f.filed or f.end
        factor = 1.0
        for s in splits:
            if s.ex_date > as_of:
                factor *= s.ratio
        out.append(f if factor == 1.0 else EpsFact(f.start, f.end, round(f.value / factor, 6), f.filed))
    return out


def is_current(ttm: Optional["TtmEps"], as_of: date, max_age_days: int) -> bool:
    """True if the twelve months end no more than max_age_days before as_of (the price date):
    the one definition of "current" for P/E and for deciding which companies to look up again."""
    return ttm is not None and (as_of - ttm.period_end).days <= max_age_days


def ttm_history(facts: Iterable[EpsFact], quarter_lag_days: int,
                annual_lag_days: int) -> List[Tuple[date, TtmEps]]:
    """
    Every trailing-twelve-month EPS the facts allow, one per reported period end, each paired
    with the day it became public, sorted by that day. Each is ttm_eps() of the facts that had
    ended by then. Public = the period's end + quarter_lag_days (a TTM ending on a quarter:
    "ytd", "quarters") or + annual_lag_days ("annual"), or the earliest filing date of its
    latest period if that's sooner.
    """
    facts = list(facts)
    by_end: Dict[date, TtmEps] = {}
    for end in sorted({f.end for f in facts}):
        ttm = ttm_eps(f for f in facts if f.end <= end)
        if ttm is not None:
            by_end[ttm.period_end] = ttm
    history = []
    for ttm in by_end.values():
        lag = annual_lag_days if ttm.method == "annual" else quarter_lag_days
        deadline = ttm.period_end + timedelta(days=lag)
        history.append((min([f.filed for f in facts if f.end == ttm.period_end and f.filed] + [deadline]), ttm))
    return sorted(history, key=lambda pair: pair[0])


def _within(days: int, bounds: Tuple[int, int]) -> bool:
    return bounds[0] <= days <= bounds[1]


def _near(a: date, b: date) -> bool:
    return abs(a - b) <= SLACK


def _one_per_period(facts: Iterable[EpsFact]) -> List[EpsFact]:
    """First fact for each (start, end); callers put their preferred source first."""
    seen: Dict[Tuple[date, date], EpsFact] = {}
    for f in facts:
        seen.setdefault((f.start, f.end), f)
    return list(seen.values())


def quarters(facts: List[EpsFact]) -> Dict[date, EpsFact]:
    """Every quarter by its end date, including ones worked out from a fiscal year minus its
    other three quarters (usually Q4)."""
    out = {f.end: f for f in facts if _within(f.days, QUARTER_DAYS)}
    for year in (f for f in facts if _within(f.days, YEAR_DAYS)):
        inside = sorted((q for q in out.values() if q.start >= year.start - SLACK and q.end <= year.end + SLACK),
                        key=lambda q: q.start)
        if len(inside) != 3:
            continue
        # (day before the year, q1.start), (q1.end, q2.start), ..., (q3.end, day after the year):
        # the missing quarter is the pair that's more than a few days apart.
        edges = [year.start - timedelta(days=1)] + [d for q in inside for d in (q.start, q.end)] + [year.end + timedelta(days=1)]
        for gap_start, gap_end in zip(edges[0::2], edges[1::2]):
            if gap_end - gap_start > SLACK:
                missing = EpsFact(gap_start + timedelta(days=1), gap_end - timedelta(days=1),
                                  round(year.value - sum(q.value for q in inside), 4))
                out.setdefault(missing.end, missing)
                break
    return out


def ttm_eps(facts: Iterable[EpsFact]) -> Optional[TtmEps]:
    """Trailing-twelve-month EPS ending at the latest reported period (see the module docstring)."""
    facts = [f for f in _one_per_period(facts) if f.days <= YEAR_DAYS[1]]
    if not facts:
        return None
    latest = max(f.end for f in facts)

    # 1. a fiscal year ending at the latest period
    for f in facts:
        if _within(f.days, YEAR_DAYS) and _near(f.end, latest):
            return TtmEps(round(f.value, 4), f.end, "annual")

    # 2. last fiscal year + year-to-date - last year's year-to-date (longest stretch first)
    years = [f for f in facts if _within(f.days, YEAR_DAYS)]
    for ytd in sorted((f for f in facts if _within(f.days, YTD_DAYS) and _near(f.end, latest)), key=lambda f: -f.days):
        last_year = next((y for y in years if _near(y.end, ytd.start - timedelta(days=1))), None)
        before = next((f for f in facts if _near(f.start, ytd.start - YEAR) and _near(f.end, ytd.end - YEAR)), None)
        if last_year and before:
            return TtmEps(round(last_year.value + ytd.value - before.value, 4), ytd.end, "ytd")

    # 3. the last four quarters
    by_end = quarters(facts)
    chain = [by_end[e] for e in by_end if _near(e, latest)][:1]
    while chain and len(chain) < 4:
        prev = next((q for e, q in by_end.items() if _near(e, chain[-1].start - timedelta(days=1))), None)
        if prev is None:
            break
        chain.append(prev)
    if len(chain) == 4:
        return TtmEps(round(sum(q.value for q in chain), 4), chain[0].end, "quarters")
    return None


__all__ = ["EpsFact", "Split", "TtmEps", "adjust_for_splits", "is_current", "ttm_eps", "ttm_history",
           "quarters"]

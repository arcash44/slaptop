"""
P/E ratio (price to earnings, trailing twelve months), rated 1-5 against the stock's own
history: is it cheap for itself, with earnings that aren't falling?

    P/E = today's price / earnings per share over the last twelve months

Price is the latest daily close (Alpaca). EPS comes from the company's own 10-K and 10-Q
filings at the SEC: diluted EPS where reported, as companies tag it in their XBRL data. The
twelve months are worked out by earnings.ttm_eps() (latest fiscal year, or year-to-date
arithmetic, or the last four quarters). The service has already put every figure in today's
shares (earnings.adjust_for_splits), so a split doesn't throw the ratio off.

A low P/E across a whole fund mostly sorts companies by sector (15 is dear for a bank and
cheap for a software company), so each stock is compared with its own last HISTORY_YEARS:

    history      each week's close (split-adjusted only, like EPS) / the twelve-month EPS that
                 was public that week (earnings.ttm_history: no look-ahead), over the last
                 history_years. Only facts that ended within history_years + 2 years are worked
                 through: older ones can't change a twelve-month EPS that week could have used
    pe_pct       where today's P/E falls in that history, 0 (cheapest) to 100. Fewer than
                 min_history_weeks weeks = a young company (a recent listing or spin-off)
    growth_pct   twelve-month EPS now vs. the one public 52 weeks ago (a value-trap guard)
    peg          P/E / growth_pct, when earnings grew

Left out (counted, not rated): EXCLUDED, in this order

    no_price          no recent daily price
    no_earnings       no usable EPS in its SEC filings (e.g. foreign filers, companies that
                      report EPS separately per share class, or that use custom tags)
    stale_earnings    its latest filed period ended more than earnings_max_age_days before the
                      price date (a late filer)
    losing_money      twelve-month EPS at or below zero: a P/E isn't meaningful
    suspect_earnings  a P/E under min_plausible, or a TTM over max_ttm_jump times the one a
                      year earlier (or under 1/max_ttm_jump of it): a figure filed per a
                      different share class, or a tagging error

rate(), the first rule that matches wins:

    1 Expensive  P/E over max_meaningful, or EPS down more than trap_decline_pct (caps all below)
  established (pe_pct known):
    5 Strong     a YES, with EPS up at least strong_growth_pct, a PEG at most strong_max_peg
                 and a P/E at most strong_max_pe
    4 Good       a YES: pe_pct at most cheap_pct, and EPS known and not shrinking
    3 Fair       pe_pct at most fair_pct (its own median)
    2 Watch      pe_pct at most dear_pct
    1 Expensive  anything else
  young (pe_pct unknown), never above young_max_rating (so never a YES):
    3 Fair       P/E at most young_cheap_pe, and EPS not shrinking (or unknown)
    2 Watch      P/E at most young_fair_pe
    1 Expensive  anything else

report() lists them best rating first, then cheapest for itself (young companies after
established ones of the same rating). Pure logic: takes PriceSeries (bars.py) and EpsFacts,
returns results. No data fetching, no web.
"""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from datetime import date, timedelta
from statistics import median
from typing import List, Mapping, Optional, Sequence, Tuple

import numpy as np

from . import rated
from .bars import PriceSeries
from .earnings import EpsFact, TtmEps, is_current, ttm_eps, ttm_history
from .indicators import percentile
from .rated import RatedResult, Report

NEEDS = ("earnings", "weekly_prices")     # besides daily prices (see __init__.py)

# Reason codes, with the text shown to people. A rated NO gets the first that applies.
REASONS = {
    "no_price": "No recent price",
    "no_earnings": "No usable earnings per share in its SEC filings",
    "stale_earnings": "Its latest SEC earnings are out of date",
    "losing_money": "Losing money over the last twelve months (P/E isn't meaningful)",
    "suspect_earnings": "Its filed earnings look wrong (e.g. per a different share class)",
    "new_listing": "Too little history to tell if it's cheap for itself",
    "earnings_falling": "Earnings fell sharply over the last year",
    "earnings_tiny": "Earnings too small for the P/E to mean much",
    "growth_unknown": "No earnings from a year ago to compare with",
    "earnings_shrinking": "Earnings shrinking",
    "not_cheap_for_itself": "Not cheap compared with its own last 5 years",
}
EXCLUDED = ("no_price", "no_earnings", "stale_earnings", "losing_money", "suspect_earnings")

# Each rating's name and what it means, shown to people.
RATINGS = {
    5: ("Strong", "Cheap for itself, with earnings growing fast enough for a low P/E-to-growth"),
    4: ("Good", "Cheap for itself, with earnings not shrinking"),
    3: ("Fair", "At or below its own typical P/E, or a young company with a low P/E"),
    2: ("Watch", "Somewhat above its own typical P/E, or a young company with a fair P/E"),
    1: ("Expensive", "Dear for itself, earnings falling sharply, or earnings too small to mean much"),
}

YEAR_AGO = timedelta(weeks=52)
FACT_MARGIN_YEARS = 2         # a TTM public in the history can rest on facts this much older

# Every text the page and the column guides show (the algorithm contract).
TEXTS = rated.texts(REASONS, EXCLUDED, RATINGS, pe_range={
    "percentile": "{ordinal} percentile", "median": "median {pe}", "young": "new listing"})


@dataclass(frozen=True)
class Settings:
    earnings_max_age_days: int    # latest filed period must end within this many days of
                                  # the price (quarters are filed ~40-90 days after they end)
    history_years: int            # the stock's own P/E history covers this many years
    min_history_weeks: int        # fewer weekly P/Es than this = a young company
    quarter_report_lag_days: int  # a quarter's TTM counts as public from period end + this ...
    annual_report_lag_days: int   # ... a fiscal year's from period end + this (or filed, if sooner)
    cheap_pct: float              # YES: P/E at or below this percentile of its own history ...
    fair_pct: float               # 3 stars at or below this
    dear_pct: float               # 2 stars at or below this; above = 1
    strong_growth_pct: float      # 5 stars: EPS up at least this % ...
    strong_max_peg: float         # ... a PEG at most this ...
    strong_max_pe: float          # ... and a P/E at most this
    trap_decline_pct: float       # EPS down more than this: 1 star
    max_meaningful: float         # P/E above this: 1 star
    min_plausible: float          # P/E below this: suspect_earnings
    max_ttm_jump: float           # TTM over this many times the year before (or under 1/this): suspect
    young_max_rating: int         # young companies are never rated above this
    young_cheap_pe: float         # young: 3 stars at or below this P/E (EPS not shrinking)
    young_fair_pe: float          # young: 2 stars at or below this

    def __post_init__(self):
        if not self.cheap_pct < self.fair_pct < self.dear_pct:
            raise ValueError("pe_ratio Settings: cheap_pct < fair_pct < dear_pct is required")
        if self.young_cheap_pe > self.young_fair_pe:
            raise ValueError("pe_ratio Settings: young_cheap_pe must be at most young_fair_pe")
        if self.strong_growth_pct <= 0:
            raise ValueError("pe_ratio Settings: strong_growth_pct must be above 0 (a PEG needs growth)")


@dataclass
class PeResult(RatedResult):
    REASONS = REASONS
    RATINGS = RATINGS
    pe: Optional[float] = None
    eps: Optional[float] = None               # twelve-month EPS, in today's shares
    period_end: Optional[str] = None          # the last day those twelve months cover
    method: Optional[str] = None              # how they were worked out (earnings.ttm_eps)
    earnings_yield_pct: Optional[float] = None
    pe_pct: Optional[float] = None            # today's P/E in its own history, 0-100 (None = young)
    pe_median: Optional[float] = None         # the history's median P/E
    growth_pct: Optional[float] = None        # EPS now vs. a year earlier (None = unknown)
    peg: Optional[float] = None               # pe / growth_pct, when growth_pct > 0
    young: bool = False                       # too little history: rated on P/E alone, capped


History = Sequence[Tuple[date, TtmEps]]


def pe_history(weekly: PriceSeries, history: History) -> List[float]:
    """Each week's close / the TTM public by that week (history: earnings.ttm_history, sorted by
    the day each became public). Weeks with none yet, or a TTM at or below zero, are skipped."""
    public = np.array([day.toordinal() for day, _ in history], dtype=np.int64)
    eps = np.array([ttm.value for _, ttm in history], dtype=np.float64)
    known = np.searchsorted(public, weekly.days, side="right")   # how many were public that week
    has = known > 0
    ttm, closes = eps[known[has] - 1], weekly.close[has]
    return (closes[ttm > 0] / ttm[ttm > 0]).tolist()


def growth(history: History, latest: TtmEps, today: date) -> Optional[float]:
    """% change from the TTM public 52 weeks before today to the latest one (the P/E's, whether
    or not it counts as public yet). None when there was none then, or it was a loss (a %
    change from a loss means nothing)."""
    public = [day for day, _ in history]
    i = bisect_right(public, today - YEAR_AGO)
    if not i or history[i - 1][1].value <= 0:
        return None
    return (latest.value / history[i - 1][1].value - 1) * 100


def suspect(pe: float, growth_pct: Optional[float], s: Settings) -> bool:
    """A figure that can't be right: a P/E under min_plausible, or a TTM that jumped (or fell) by
    more than max_ttm_jump times in a year."""
    if pe < s.min_plausible:
        return True
    return growth_pct is not None and not 1 / s.max_ttm_jump <= 1 + growth_pct / 100 <= s.max_ttm_jump


def rate(r: PeResult, s: Settings) -> int:
    """1-5 for a stock that's rated (the rules: the module docstring)."""
    if r.pe > s.max_meaningful or (r.growth_pct is not None and r.growth_pct < s.trap_decline_pct):
        return 1
    if r.young:
        return min(_rate_young(r, s), s.young_max_rating)
    if r.pe_pct <= s.cheap_pct and r.growth_pct is not None and r.growth_pct >= 0:
        strong = r.growth_pct >= s.strong_growth_pct and r.peg <= s.strong_max_peg and r.pe <= s.strong_max_pe
        return 5 if strong else 4
    if r.pe_pct <= s.fair_pct:
        return 3
    return 2 if r.pe_pct <= s.dear_pct else 1


def _rate_young(r: PeResult, s: Settings) -> int:
    if r.pe <= s.young_cheap_pe and (r.growth_pct is None or r.growth_pct >= 0):
        return 3
    return 2 if r.pe <= s.young_fair_pe else 1


def reason(r: PeResult, s: Settings) -> str:
    """Why a rated stock isn't a YES: the first of these (REASONS' order) that applies."""
    g = r.growth_pct
    if r.young:
        return "new_listing"
    if g is not None and g < s.trap_decline_pct:
        return "earnings_falling"
    if r.pe > s.max_meaningful:
        return "earnings_tiny"
    if g is None:
        return "growth_unknown"
    return "earnings_shrinking" if g < 0 else "not_cheap_for_itself"


def check(symbol: str, bars: PriceSeries, weekly: PriceSeries, facts: Sequence[EpsFact],
          settings: Settings) -> PeResult:
    """One stock: left out (EXCLUDED) or rated, in the order of the module docstring."""
    s, res = settings, PeResult(symbol)
    if not bars:
        res.reasons = ["no_price"]
        return res
    price, as_of = float(bars.close[-1]), bars.date(-1)
    res.price, res.price_date = price, as_of.isoformat()
    ttm = ttm_eps(facts)
    if ttm is None:
        res.reasons = ["no_earnings"]
        return res
    res.eps, res.period_end, res.method = ttm.value, ttm.period_end.isoformat(), ttm.method
    if not is_current(ttm, as_of, s.earnings_max_age_days):
        res.reasons = ["stale_earnings"]
        return res
    if ttm.value <= 0:
        res.reasons = ["losing_money"]
        return res
    pe = price / ttm.value
    since = as_of - timedelta(days=366 * (s.history_years + FACT_MARGIN_YEARS))
    history = ttm_history([f for f in facts if f.end >= since], s.quarter_report_lag_days,
                          s.annual_report_lag_days)
    growth_pct = growth(history, ttm, as_of)
    res.pe, res.earnings_yield_pct = round(pe, 2), round(ttm.value / price * 100, 2)
    if suspect(pe, growth_pct, s):
        res.reasons = ["suspect_earnings"]
        return res

    res.eligible = True
    res.growth_pct = None if growth_pct is None else round(growth_pct, 1)
    res.peg = round(pe / growth_pct, 2) if growth_pct is not None and growth_pct > 0 else None
    pes = sorted(pe_history(weekly, history))
    res.young = len(pes) < s.min_history_weeks
    if not res.young:
        res.pe_pct, res.pe_median = round(percentile(pe, pes), 1), round(median(pes), 2)
    res.rating = rate(res, s)
    if not res.is_yes:
        res.reasons = [reason(res, s)]
    return res


def check_watchlist(bars_by_symbol: Mapping[str, PriceSeries], settings: Settings,
                    earnings: Mapping[str, Sequence[EpsFact]],
                    weekly_prices: Mapping[str, PriceSeries]) -> List[PeResult]:
    """check() every stock, in the order given (report() decides what's shown, and in what order)."""
    return [check(sym, bars, weekly_prices[sym], earnings.get(sym, []), settings)
            for sym, bars in bars_by_symbol.items()]


report = rated.reporter(EXCLUDED, tiebreak=lambda r: (r.pe_pct is None, r.pe_pct or 0))

__all__ = ["NEEDS", "REASONS", "EXCLUDED", "RATINGS", "TEXTS", "Settings",
           "Report", "PeResult", "pe_history", "growth", "suspect", "rate", "reason", "check",
           "check_watchlist", "report"]

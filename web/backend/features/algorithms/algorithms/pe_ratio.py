"""
P/E ratio (price to earnings, trailing twelve months) for every company in a fund.

    P/E = today's price / earnings per share over the last twelve months

Price is the latest daily close (Alpaca). EPS comes from the company's own 10-K and 10-Q
filings at the SEC: diluted EPS where reported, as companies tag it in their XBRL data. The
twelve months are worked out by earnings.ttm_eps() (latest fiscal year, or year-to-date
arithmetic, or the last four quarters). The service has already put every figure in today's
shares (earnings.adjust_for_splits), so a recent split doesn't throw the ratio off.

Every company is ranked, lowest P/E (cheapest per dollar of earnings) first, except:

    no_price         no recent daily price
    no_earnings      no usable EPS in its SEC filings (e.g. foreign filers, companies that
                     report EPS separately per share class, or that use custom tags)
    stale_earnings   its latest filed period ended more than earnings_max_age_days before
                     the price date (a late filer)
    losing_money     twelve-month EPS at or below zero: a P/E isn't meaningful

Pure logic: takes Bars and EpsFacts, returns results (see ranking.py). No data fetching, no web.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Mapping, Optional, Sequence

from .bars import Bar, clean_bars
from .earnings import EpsFact, is_current, ttm_eps
from .ranking import GROUPS, LAYOUT, RATED, RankResult, Report, reporter

NEEDS = ("earnings",)             # besides prices: EPS facts by symbol (see __init__.py)

REASONS = {
    "no_price": "No recent price",
    "no_earnings": "No usable earnings per share in its SEC filings",
    "stale_earnings": "Its latest SEC earnings are out of date",
    "losing_money": "Losing money over the last twelve months (P/E isn't meaningful)",
}
TEXTS = {"reasons": REASONS}


@dataclass(frozen=True)
class Settings:
    earnings_max_age_days: int    # latest filed period must end within this many days of
                                  # the price (quarters are filed ~40-90 days after they end)


def check(symbol: str, bars: Sequence[Bar], facts: Optional[Sequence[EpsFact]],
          settings: Settings) -> RankResult:
    res = RankResult(symbol)
    bars = clean_bars(bars)
    if not bars:
        res.reason = "no_price"
        return res
    price, as_of = bars[-1].close, bars[-1].date
    res.metrics = {"price": price, "price_date": as_of.isoformat()}

    ttm = ttm_eps(facts or [])
    if ttm is None:
        res.reason = "no_earnings"
        return res
    res.metrics.update(eps=ttm.value, period_end=ttm.period_end.isoformat(), method=ttm.method)
    if not is_current(ttm, as_of, settings.earnings_max_age_days):
        res.reason = "stale_earnings"
    elif ttm.value <= 0:
        res.reason = "losing_money"
    else:
        res.value = round(price / ttm.value, 2)
        res.metrics.update(pe=res.value, earnings_yield_pct=round(ttm.value / price * 100, 2))
    return res


def check_watchlist(bars_by_symbol: Mapping[str, Sequence[Bar]], settings: Settings,
                    earnings: Optional[Mapping[str, Sequence[EpsFact]]] = None) -> List[RankResult]:
    """P/E for every stock given (in no particular order: report() ranks them)."""
    earnings = earnings or {}
    return [check(sym, bars, earnings.get(sym), settings) for sym, bars in bars_by_symbol.items()]


report = reporter(REASONS, ascending=True)

__all__ = ["LAYOUT", "GROUPS", "NEEDS", "RATED", "REASONS", "TEXTS", "Settings", "Report", "report", "check", "check_watchlist"]

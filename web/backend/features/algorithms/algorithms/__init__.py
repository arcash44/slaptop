"""
THE ALGORITHM LIBRARY. One file per algorithm; pure logic, no data fetching.

    bars.py             PriceSeries: the price data every algorithm takes (prices and volume)
    earnings.py         EpsFact (filed earnings per share) and trailing-twelve-month EPS
    indicators.py       moving averages, RSI, % change, volume, ... (TA-Lib) shared by all of them
    rated.py            what every algorithm shares: the 1-5 rating (RatedResult, report, Report)
    fibonacci.py        bounce off the golden-ratio retracement of the latest big rally
    trend_template.py   Minervini Trend Template: strong, established uptrends
    rsi2_pullback.py    Connors RSI(2): a short dip inside a long-term uptrend, rated by depth
    pe_ratio.py         P/E ratio (trailing twelve months), rated against its own history

Every algorithm rates each stock that fits its pattern 1-5, and provides the same things, so
the service, API and page run any of them the same way (one route, one run function, one page,
one results table):

    NEEDS           data it takes besides daily prices, e.g. ("earnings", "weekly_prices");
                    () for none.
                    The service loads each one and passes it by name to check_watchlist()
                    (inputs it can load: ../input_service.py)
    TEXTS           every text the page, the results and the column guides show for this
                    algorithm, JSON-ready (string keys, lists): rated.texts(REASONS, EXCLUDED,
                    RATINGS, **its own), so "reasons", "excluded" and "ratings" are always there
    Settings        dataclass: the knobs check_watchlist() runs with
    Report          dataclass: which stocks the list shows (rated.Report)
                    (neither has defaults: every value is set in ../config.py)
    check_watchlist(bars_by_symbol, settings, **needs) -> results, each a rated.RatedResult
                    (bars_by_symbol: {symbol: PriceSeries}):
                    a 1-5 `rating` (None when left out), `rating_label`, `signal` (worked out
                    from the rating: a 4 or a 5 is a YES) and `price`, which the service saves
                    (../rating_service.py)
    report(results, options: Report) -> {"counts": {...}, "top": [row, ...]}

The bars are clean (the price service cleans them as they're kept: PriceSeries.clean): oldest
first, one per date, valid prices.

Adding an algorithm:
    1. Write algorithms/<name>.py with the pieces above: a RatedResult subclass, REASONS,
       RATINGS, EXCLUDED, `TEXTS = rated.texts(...)`, Settings, check_watchlist and
       `report = rated.reporter(EXCLUDED, tiebreak=...)`, importing Report from rated.py (see
       rated.py, and fibonacci.py,
       rsi2_pullback.py, pe_ratio.py, trend_template.py). Needs new outside data? Add a loader
       to ../input_service.py (and a source in backend/sources/).
    2. Register it in ALGORITHMS below (adds it to the picker, its page, its API, and loads its
       static/<key>.js on the page).
    3. Add its settings to ../config.py as <PREFIX>_<FIELD> for each Settings field, plus
       <PREFIX>_LOOKBACK_DAYS and <PREFIX>_CHART_RANGE (and <PREFIX>_<NAME>_CHOICES for
       each Param). A missing or unknown <PREFIX>_ name stops the app at startup
       (catalog_service.check).
    4. Explain it and pick its table columns (explain(), columns()) in
       frontend/features/algorithms/templates/algorithms/methods/<name>.html. A column showing
       one number needs no JS; one with more (data-cell) gets a renderer in static/<name>.js
       (the page loads that file for every algorithm, so it must exist).
    5. Write its column guides (COLUMN_GUIDES in ../config.py, one page each in
       frontend/.../templates/algorithms/guides/<name>/). "rating" and "signal" are required:
       every results table has those columns and links to them (catalog_service.check). Cite
       its sources in METHOD_SOURCES (../config.py): its page lists them.
    6. Tests with made-up Bars (PriceSeries.of) in web/tests/test_<name>.py.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from types import ModuleType
from typing import Dict, Sequence, Tuple

from . import fibonacci, pe_ratio, rsi2_pullback, trend_template
from .bars import Bar, PriceSeries


@dataclass(frozen=True)
class Param:
    """
    A Settings field visitors can change on the page, as ?<name>=<value> (e.g. Fibonacci's
    ratio). Its default is config <PREFIX>_<NAME>; its buttons, <PREFIX>_<NAME>_CHOICES, are
    the only values accepted: each value is a separate scan, so any other number would be a
    full re-run that nobody linked to.
    """
    name: str                 # the Settings field, and the URL parameter
    label: str                # control label on the page
    unit: str = ""            # "percent": 0.618 is shown as 61.8%

    def parse(self, raw: str, choices: Sequence[float]) -> float:
        """The value from a URL, as the matching choice (0.50 -> 0.5). Raises ValueError for
        anything that isn't one of `choices`."""
        try:
            value = float(raw)
        except (TypeError, ValueError):
            value = math.nan
        for choice in choices:
            if math.isclose(value, choice, rel_tol=0, abs_tol=1e-9):
                return choice
        raise ValueError(f"{self.name} must be one of {', '.join(f'{c:g}' for c in choices)}")


@dataclass(frozen=True)
class Algorithm:
    key: str                  # URL: /algorithms/<key>
    title: str
    summary: str
    prefix: str               # its settings in ../config.py are named <PREFIX>_<FIELD>
    module: ModuleType        # the algorithm itself (see the contract above)
    params: Tuple[Param, ...] = ()

    def to_dict(self) -> dict:
        return {"key": self.key, "title": self.title, "summary": self.summary,
                "params": [p.name for p in self.params],
                "needs": list(self.module.NEEDS)}


ALGORITHMS: Dict[str, Algorithm] = {a.key: a for a in (      # the picker, in this order
    Algorithm("fibonacci", "Fibonacci golden ratio",
              "Stocks bouncing off the 61.8% retracement of their latest big rally, with support lined up.",
              prefix="FIB", module=fibonacci,
              params=(Param("ratio", "Ratio", unit="percent"),)),
    Algorithm("pe_ratio", "P/E ratio",
              "Price to trailing-twelve-month earnings for every company, from SEC filings.",
              prefix="PE", module=pe_ratio),
    Algorithm("trend_template", "Trend Template",
              "Mark Minervini's 8 rules for a strong, established uptrend.",
              prefix="TT", module=trend_template),
    Algorithm("rsi2_pullback", "RSI(2) pullback",
              "Larry Connors' short, sharp dip inside a long-term uptrend.",
              prefix="RSI2", module=rsi2_pullback),
)}

__all__ = ["ALGORITHMS", "Algorithm", "Param", "Bar", "PriceSeries"]

"""
THE ALGORITHM LIBRARY. One file per algorithm; pure logic, no data fetching.

    bars.py             Bar: the daily price data every algorithm takes
    earnings.py         EpsFact (filed earnings per share) and trailing-twelve-month EPS
    indicators.py       moving averages, RSI, % change, ... (TA-Lib) shared by all of them
    screen.py           what every rule-based screen shares (ScreenResult, report, Report)
    ranking.py          what every ranking shares (RankResult, report, Report)
    fibonacci.py        bounce off the golden-ratio retracement of the latest big rally
    trend_template.py   Minervini Trend Template: strong, established uptrends
    rsi2_pullback.py    Connors RSI(2): a short dip inside a long-term uptrend
    pe_ratio.py         P/E ratio (trailing twelve months) of every company, ranked

Every algorithm module provides the same things, so the service, API and page run any
of them the same way (one route, one run function, one page):

    LAYOUT          how its results are shown: "screen" (passed / closest to passing),
                    "ranking" (every company in order) or "fibonacci" (near the level /
                    closest). Picks the result tables
                    (frontend templates/algorithms/layouts/<LAYOUT>.html, static/<LAYOUT>.js)
    GROUPS          names of the result lists report() returns, in page order
    NEEDS           data it takes besides daily prices, e.g. ("earnings",); () for none.
                    The service loads each one and passes it by name to check_watchlist()
                    (inputs it can load: ../input_service.py)
    TEXTS           every text the page, the results and the column guides show for this
                    algorithm, JSON-ready (string keys, lists). Must include "reasons"
                    ({key: text} for each reason a company is left out or not ranked);
                    anything else is the module's own
    RATED           True if results carry a 1-5 `rating` (None when left out), `rating_label`,
                    `signal` and `price`, which the service saves (../rating_service.py).
                    Screens and rankings import RATED = False from screen.py / ranking.py
    Settings        dataclass: the knobs check_watchlist() runs with
    Report          dataclass: how results are grouped into those lists
                    (neither has defaults: every value is set in ../config.py)
    check_watchlist(bars_by_symbol, settings, **needs) -> results
    report(results, options: Report) -> {"counts": {...}, <group>: [row, ...], ...}

A rule-based screen gets LAYOUT, GROUPS, RATED, Report and report() from screen.py; a ranking
gets them from ranking.py.

Adding an algorithm:
    1. Write algorithms/<name>.py with the pieces above (a screen: RULES, TEXTS, Settings,
       check_watchlist, `report = screen.reporter(RULES)`, see rsi2_pullback.py; a ranking:
       REASONS, TEXTS, Settings, check_watchlist, `report = ranking.reporter(REASONS)`, see
       pe_ratio.py). Needs new outside data? Add a loader to ../input_service.py (and a source
       in backend/sources/).
    2. Register it in ALGORITHMS below (adds it to the picker, its page and its API).
    3. Add its settings to ../config.py as <PREFIX>_<FIELD> for each Settings/Report field,
       plus <PREFIX>_LOOKBACK_DAYS and <PREFIX>_CHART_RANGE (and <PREFIX>_<NAME>_CHOICES for
       each Param). A missing or unknown <PREFIX>_ name stops the app at startup
       (catalog_service.check).
    4. Explain it (and, for a screen or ranking, pick its table columns) in
       frontend/features/algorithms/templates/algorithms/methods/<name>.html.
    5. Cite its sources in METHOD_SOURCES (../config.py): its page lists them.
    6. Tests with made-up Bars in web/tests/test_<name>.py.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from types import ModuleType
from typing import Dict, Sequence, Tuple

from . import fibonacci, pe_ratio, rsi2_pullback, trend_template
from .bars import Bar, clean_bars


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

    @property
    def layout(self) -> str:
        return self.module.LAYOUT

    def to_dict(self) -> dict:
        return {"key": self.key, "title": self.title, "summary": self.summary,
                "layout": self.layout, "params": [p.name for p in self.params],
                "needs": list(self.module.NEEDS)}


ALGORITHMS: Dict[str, Algorithm] = {a.key: a for a in (      # the picker, in this order
    Algorithm("pe_ratio", "P/E ratio",
              "Price to trailing-twelve-month earnings for every company, from SEC filings.",
              prefix="PE", module=pe_ratio),
    Algorithm("fibonacci", "Fibonacci golden ratio",
              "Stocks bouncing off the 61.8% retracement of their latest big rally, with support lined up.",
              prefix="FIB", module=fibonacci,
              params=(Param("ratio", "Ratio", unit="percent"),)),
    Algorithm("trend_template", "Trend Template",
              "Mark Minervini's 8 rules for a strong, established uptrend.",
              prefix="TT", module=trend_template),
    Algorithm("rsi2_pullback", "RSI(2) pullback",
              "Larry Connors' short, sharp dip inside a long-term uptrend.",
              prefix="RSI2", module=rsi2_pullback),
)}

__all__ = ["ALGORITHMS", "Algorithm", "Param", "Bar", "clean_bars"]

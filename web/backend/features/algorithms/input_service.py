"""
The data an algorithm lists in NEEDS besides daily prices, loaded for the companies of a run.
Outside data comes from backend/sources/ (named in config.py, e.g. EARNINGS_SOURCE).

To add an input: write its loader here, (symbols, bars) -> the value passed to check_watchlist
by name ({symbol: data} for per-company data such as earnings), and name it in _loaders. An
algorithm whose NEEDS has no loader stops the app at startup (check()).
"""
from __future__ import annotations

from datetime import date
from typing import Callable, Dict, Iterable, List, Mapping, Optional

import pandas as pd

from ...core import clock
from ...core.cache import ttl_cache
from ...core.errors import Unavailable
from ...sources import source
from ...sources.market import MarketData, market
from . import config
from .algorithms import Algorithm, PriceSeries
from .algorithms.earnings import EpsFact, Split, adjust_for_splits, is_current, ttm_eps
from .price_service import WEEKLY_SPLIT, PriceService, prices
from .strength_service import StrengthService, strength

Loader = Callable[[List[str], Mapping[str, PriceSeries]], object]


class InputService:
    """Loads each NEEDS entry (earnings, weekly_prices, ...) for a run."""

    def __init__(self, source: Callable[[str], Optional[object]] = source, market: MarketData = market,
                 prices: PriceService = prices, strength: StrengthService = strength, cfg=config):
        self.source, self.market, self.prices, self.strength, self.cfg = source, market, prices, strength, cfg
        self._loaders: Dict[str, Loader] = {"earnings": self.earnings, "weekly_prices": self.weekly_prices,
                                            "rs_reference": self.rs_reference}

    def load(self, need: str, symbols: List[str], bars: Mapping[str, PriceSeries]) -> object:
        """One NEEDS entry's data, passed to check_watchlist by name: {symbol: data} for most,
        one value for the run (the RS reference)."""
        return self._loaders[need](symbols, bars)

    def check(self, algorithms: List[Algorithm]) -> None:
        """Every NEEDS entry has a loader, and the RS reference fund exists (called at startup)."""
        self.strength.check()
        for algo in algorithms:
            for need in algo.module.NEEDS:
                if need not in self._loaders:
                    raise ValueError(f"algorithms: {algo.key} NEEDS {need!r}, which input_service.py "
                                     f"can't load (it loads: {', '.join(self._loaders)})")

    def weekly_prices(self, symbols: List[str], bars: Mapping[str, PriceSeries]) -> Dict[str, PriceSeries]:
        """HISTORY_YEARS of weekly bars, split-adjusted only (like filed EPS), for histories such
        as P/E's: a dividend adjustment would lower every older price."""
        return self.prices.bars(symbols, self.cfg.HISTORY_YEARS * 366, WEEKLY_SPLIT)

    def rs_reference(self, symbols: List[str], bars: Mapping[str, PriceSeries]) -> List[float]:
        """The sorted RS scores Trend Template ranks against: one value for the run, whatever it
        checks (strength_service.py)."""
        return self.strength.reference()

    def earnings(self, symbols: List[str], bars: Mapping[str, PriceSeries]) -> Dict[str, List[EpsFact]]:
        """
        Filed EPS for each company (config.EARNINGS_SOURCE) over HISTORY_YEARS + 1 years (the
        first week of a history needs the year before it), in today's shares. The cheap bulk
        download first; companies it can't give a current twelve-month EPS for (as of their price
        date) are then looked up one by one (_look_up), and both sets of figures are kept
        (per-company first: it's complete and has the latest restatements). Companies that split
        recently are always looked up one by one: only those figures say when they were filed,
        which is what tells whether a figure is in pre- or post-split shares
        (earnings.adjust_for_splits).
        """
        earnings = self.source(self.cfg.EARNINGS_SOURCE)
        if earnings is None:
            raise Unavailable(f"P/E needs an earnings source, and EARNINGS_SOURCE "
                              f"({self.cfg.EARNINGS_SOURCE!r}) isn't one.")
        today, max_age = clock.market_today(), self.cfg.EARNINGS_REFRESH_HOURS * 3600
        as_of = {sym: bars[sym].date(-1) if bars.get(sym) else today for sym in symbols}
        splits = self._split_history(symbols)

        bulk = earnings.bulk_facts(symbols, self.cfg.EARNINGS_CONCEPTS, today, max_age,
                                   self.cfg.HISTORY_YEARS + 1, self.cfg.EARNINGS_OLD_FRAME_REFRESH_DAYS * 86400)
        facts = {sym: _eps(found) for sym, found in bulk.items()}
        gaps = [s for s in symbols if s in splits or not self._is_current(facts.get(s, []), as_of[s])]
        for sym, more in self._look_up(earnings, gaps, as_of, max_age).items():
            facts[sym] = more if sym in splits else more + facts.get(sym, [])
        for sym in splits:
            if sym in facts:
                facts[sym] = adjust_for_splits(facts[sym], splits[sym])
        return facts

    def _look_up(self, earnings, symbols: List[str], as_of: Mapping[str, date],
                 max_age: float) -> Dict[str, List[EpsFact]]:
        """Each company's own filings, one EARNINGS_CONCEPTS tag at a time in preference order,
        asking only for the companies that still have no current twelve-month EPS (most need
        just the first tag)."""
        found: Dict[str, List[EpsFact]] = {}
        for concept in self.cfg.EARNINGS_CONCEPTS:
            if not symbols:
                break
            for sym, more in earnings.company_concept(symbols, concept, max_age).items():
                found[sym] = found.get(sym, []) + _eps(more)
            symbols = [s for s in symbols if not self._is_current(found.get(s, []), as_of[s])]
        return found

    def _is_current(self, facts: List[EpsFact], as_of: date) -> bool:
        """The facts give a twelve-month EPS recent enough for P/E (EARNINGS_MAX_AGE_DAYS)."""
        return is_current(ttm_eps(facts), as_of, self.cfg.EARNINGS_MAX_AGE_DAYS)

    def _split_history(self, symbols: List[str]) -> Dict[str, List[Split]]:
        """recent_splits() of these companies, as Splits."""
        in_run = set(symbols)
        return {sym: [Split(date.fromisoformat(d), r) for d, r in rows]
                for sym, rows in self.recent_splits().items() if sym in in_run}

    @ttl_cache(seconds=lambda self: self.cfg.SPLITS_REFRESH_HOURS * 3600, prefix="algorithms.splits")
    def recent_splits(self) -> Dict[str, List[list]]:
        """Every company's stock splits in the last SPLITS_LOOKBACK_DAYS: {symbol: [[ex_date, ratio]]}.
        One market-wide request (splits are rare)."""
        df = self.market.splits(start=f"{self.cfg.SPLITS_LOOKBACK_DAYS}d")
        out: Dict[str, List[list]] = {}
        if df.empty:                                  # no splits: no columns either
            return out
        for sym, ex, ratio in zip(df["symbol"], df["ex_date"], df["ratio"]):
            out.setdefault(str(sym), []).append([pd.Timestamp(ex).date().isoformat(), float(ratio)])
        return out


def _eps(facts: Iterable) -> List[EpsFact]:
    """A source's Facts as EpsFacts (algorithms never see a source's types)."""
    return [EpsFact(f.start, f.end, f.value, f.filed) for f in facts]


inputs = InputService()

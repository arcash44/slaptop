"""
The data an algorithm lists in NEEDS besides daily prices, loaded for the companies of a run.
Outside data comes from backend/sources/ (named in config.py, e.g. EARNINGS_SOURCE).

To add an input: write its loader here (symbols, bars) -> {symbol: data} and name it in
_loaders. An algorithm whose NEEDS has no loader stops the app at startup (check()).
"""
from __future__ import annotations

from datetime import date
from typing import Callable, Dict, List, Mapping, Optional

import pandas as pd

from ...core import clock
from ...core.cache import ttl_cache
from ...core.errors import Unavailable
from ...sources import source
from ...sources.market import MarketData, market
from . import config
from .algorithms import Algorithm, Bar
from .algorithms.earnings import EpsFact, Split, adjust_for_splits, is_current, ttm_eps

Loader = Callable[[List[str], Mapping[str, List[Bar]]], Dict[str, list]]


class InputService:
    """Loads each NEEDS entry (earnings, ...) for a run."""

    def __init__(self, source: Callable[[str], Optional[object]] = source, market: MarketData = market,
                 cfg=config):
        self.source, self.market, self.cfg = source, market, cfg
        self._loaders: Dict[str, Loader] = {"earnings": self.earnings}

    def load(self, need: str, symbols: List[str], bars: Mapping[str, List[Bar]]) -> Dict[str, list]:
        """One NEEDS entry's data: {symbol: data}."""
        return self._loaders[need](symbols, bars)

    def check(self, algorithms: List[Algorithm]) -> None:
        """Every NEEDS entry has a loader (called at startup)."""
        for algo in algorithms:
            for need in algo.module.NEEDS:
                if need not in self._loaders:
                    raise ValueError(f"algorithms: {algo.key} NEEDS {need!r}, which input_service.py "
                                     f"can't load (it loads: {', '.join(self._loaders)})")

    def earnings(self, symbols: List[str], bars: Mapping[str, List[Bar]]) -> Dict[str, List[EpsFact]]:
        """
        Filed EPS for each company (config.EARNINGS_SOURCE), in today's shares. The cheap bulk
        download first; companies it can't give a current twelve-month EPS for (as of their price
        date) are then looked up one by one, and both sets of figures are kept (per-company first:
        it's complete and has the latest restatements). Companies that split recently are always
        looked up one by one: only those figures say when they were filed, which is what tells
        whether a figure is in pre- or post-split shares (earnings.adjust_for_splits).
        """
        earnings = self.source(self.cfg.EARNINGS_SOURCE)
        if earnings is None:
            raise Unavailable(f"P/E needs an earnings source, and EARNINGS_SOURCE "
                              f"({self.cfg.EARNINGS_SOURCE!r}) isn't one.")
        today, max_age = clock.market_today(), self.cfg.EARNINGS_REFRESH_HOURS * 3600
        concepts = self.cfg.EARNINGS_CONCEPTS
        wanted = set(symbols)
        splits = {sym: [Split(date.fromisoformat(d), r) for d, r in rows]
                  for sym, rows in self.recent_splits().items() if sym in wanted}

        def eps(found: Dict[str, list]) -> Dict[str, List[EpsFact]]:
            return {sym: [EpsFact(f.start, f.end, f.value, f.filed) for f in fs] for sym, fs in found.items()}

        def as_of(sym: str) -> date:
            return bars[sym][-1].date if bars.get(sym) else today

        facts = eps(earnings.bulk_facts(symbols, concepts, today, max_age))
        gaps = [s for s in symbols if s in splits or not is_current(
            ttm_eps(facts.get(s, [])), as_of(s), self.cfg.EARNINGS_MAX_AGE_DAYS)]
        for sym, more in eps(earnings.company_facts(gaps, concepts, max_age)).items():
            facts[sym] = more if sym in splits else more + facts.get(sym, [])
        for sym in splits:
            if sym in facts:
                facts[sym] = adjust_for_splits(facts[sym], splits[sym])
        return facts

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


inputs = InputService()

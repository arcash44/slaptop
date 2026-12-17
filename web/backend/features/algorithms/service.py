"""
Algorithms: runs any algorithm from algorithms/ on a fund's companies or on one stock.

A run (run.py: one scan, as plain values) is put together from the feature's other services,
each doing one job:
    catalog_service.py   which algorithms exist, and their settings (config.py)
    target_service.py    what a run checks: a fund's companies or one stock
    price_service.py     prices (Alpaca), batched, cleaned, kept in memory and storage
    input_service.py     anything else an algorithm NEEDS (earnings, ...), from backend/sources/
    rating_service.py    each scan's 1-5 ratings, saved to the database
    view_service.py      what the pages show
The algorithms in algorithms/ only ever see plain data (Bars, EpsFacts).

Results are kept in storage (core/storage.py, S3 on AWS) for RESULTS_CACHE_SECONDS, so every
server copy and the scheduled precompute() share them; if a re-run fails, the last results
come back marked stale. Results are filed under RESULTS_FORMAT, in storage and in memory, so a
deploy or a local restart never serves results shaped by older code.
"""
from __future__ import annotations

import logging
from dataclasses import asdict
from typing import Mapping, Optional

from ...core import clock, jobs, storage, throttle
from ...core.cache import ttl_cache
from ...core.storage import cached_download
from ...sources.market import MarketData, market
from . import config
from .catalog_service import CatalogService, catalog
from .input_service import InputService, inputs
from .price_service import PriceService, prices
from .rating_service import RatingService, ratings
from .run import Run
from .target_service import TargetService, targets

log = logging.getLogger(__name__)

# The version of a run's results' shape (their fields, and each row's). Results are kept in
# memory and storage under it, so raise it whenever that shape changes: results kept by older
# code are then never read back, fresh or as the stale fallback, and the page's script never
# gets fields it can't read. tests/test_algorithm_runs.py pins the shape it stands for.
RESULTS_FORMAT = 1


class RunService:
    """Runs any algorithm on a fund or a stock: loads its prices and inputs, checks, saves the
    ratings, shapes the result. Results are kept in memory and in storage, shared by every
    server copy and the scheduled precompute."""

    def __init__(self, catalog: CatalogService = catalog, targets: TargetService = targets,
                 prices: PriceService = prices, inputs: InputService = inputs,
                 ratings: RatingService = ratings, market: MarketData = market, cfg=config):
        self.catalog, self.targets, self.prices, self.inputs = catalog, targets, prices, inputs
        self.ratings, self.market, self.cfg = ratings, market, cfg

    def check(self) -> None:
        """At startup: a misspelled or missing setting, or an algorithm needing data nothing
        loads, stops the app here instead of failing a visitor's run later."""
        self.catalog.check()
        self.inputs.check(self.catalog.all())

    def make(self, algo_key: str, fund: str = "", stock: str = "",
             query: Optional[Mapping[str, str]] = None) -> Run:
        """The run a request asks for (TargetService.asked; neither: DEFAULT_FUND; params from the
        query). Raises NotFound / UnknownSymbol (unknown algorithm or ticker) or InvalidParam."""
        algo = self.catalog.get(algo_key)
        symbol, kind = self.targets.asked(fund, stock)
        target = self.targets.require(symbol or self.cfg.DEFAULT_FUND, kind)
        return Run.of(algo, target, self.catalog.read_params(algo, query or {}))

    def answer(self, run: Run, client: str) -> jobs.Job:
        """
        The run for a visitor: its results at once if they're kept (in memory, or fresh in
        storage), free. Otherwise it runs in the background (core/jobs.py), joined by every
        visitor and server copy asking for it meanwhile; only starting it counts against the
        visitor's NEW_RUNS_PER_MINUTE.
        """
        key = f"algorithms:{run.key}"
        found, value = self.results.peek(run)
        if not found:
            stored = self._stored(run)
            found, value = stored is not None, {**(stored or {}), "stale": False}
        if found:
            return jobs.finished(key, value)
        return jobs.submit(key, lambda: self.results(run), wait=self.cfg.RUN_WAIT_SECONDS,
                           timeout=self.cfg.RUN_TIMEOUT_SECONDS,
                           before_start=lambda: throttle.limit("algorithm-runs", client,
                                                               self.cfg.NEW_RUNS_PER_MINUTE, 60,
                                                               self.cfg.BUSY_TEXT))

    @ttl_cache(seconds=lambda self: self.cfg.RESULTS_MEMORY_SECONDS,
               prefix=f"algorithms.run.v{RESULTS_FORMAT}",
               wait=lambda self: self.cfg.RUN_TIMEOUT_SECONDS)
    def results(self, run: Run) -> dict:
        """
        The run's results: the "top" list, each row with the company's name, fund weight and
        rating on the last earlier scan (previous_rating; "compared" False when there's none)
        added, its TEXTS, and "stale" (True when the latest re-run failed and these are
        the last results kept). Raises HoldingsUnavailable, SourceError, UpstreamError or an
        input's own error (e.g. the SEC unreachable for earnings) when nothing is kept.
        """
        got = cached_download(self._storage_key(run), self.cfg.RESULTS_CACHE_SECONDS, lambda: self._compute(run),
                              wait=self.cfg.RUN_TIMEOUT_SECONDS)
        return {**got.value, "stale": got.stale}

    @staticmethod
    def _storage_key(run: Run) -> str:
        return f"algorithms/results/v{RESULTS_FORMAT}/{run.key}.json"

    def _stored(self, run: Run) -> Optional[dict]:
        """The fresh results in storage (another copy or the precompute ran it), or None."""
        return storage.read_json(self._storage_key(run), self.cfg.RESULTS_CACHE_SECONDS)

    def precompute(self) -> None:
        """Run every algorithm, at every setting choice, on the PRECOMPUTE_FUNDS (default: every
        fund button), so visitors find results ready, then prunes old ratings. Scheduled by
        `python -m server.warm`. Keeps going past a failure; raises at the end if anything failed."""
        symbols = self.cfg.PRECOMPUTE_FUNDS or [s for group in self.cfg.SCAN_FUNDS.values() for s in group]
        funds = [t for t in map(self.targets.find, symbols) if t and t.available]
        failed = total = 0
        for target in funds:
            for algo in self.catalog.all():
                for params in self.catalog.param_sets(algo):
                    total += 1
                    try:
                        self.results(Run.of(algo, target, params))
                    except Exception:  # noqa: BLE001 - one fund's failure mustn't stop the others
                        failed += 1
                        log.exception("Precompute of %s on %s %s failed", algo.key, target.symbol, params)
        self.ratings.prune()
        if failed:
            raise RuntimeError(f"{failed} of {total} precomputed runs failed")

    def _compute(self, run: Run) -> dict:
        algo = self.catalog.get(run.algo_key)
        module = algo.module
        members = self.targets.members(run.target)
        settings = self.catalog.settings(algo, module.Settings, **run.param_values)
        options = self.catalog.settings(algo, module.Report)
        lookback = self.catalog.setting(algo, "LOOKBACK_DAYS")

        symbols = list(members)
        with self.market.bulk():                 # its own share of the Alpaca budget
            bars = self.prices.bars(symbols, lookback)
            needs = {need: self.inputs.load(need, symbols, bars) for need in module.NEEDS}
        results = module.check_watchlist(bars, settings, **needs)
        self.ratings.save(run, results)
        body = module.report(results, options)
        before = self.ratings.previous(run, [row["symbol"] for row in body["top"]])
        body["top"] = [{**row, **members[row["symbol"]], "previous_rating": (before or {}).get(row["symbol"])}
                       for row in body["top"]]
        return {
            "algorithm": algo.key,
            **run.target.to_dict(),
            "settings": {**asdict(settings), **asdict(options),
                         "max_tickers": self.cfg.MAX_TICKERS, "lookback_days": lookback},
            "texts": module.TEXTS,
            "compared": before is not None,      # previous_rating is from an earlier scan
            "generated_at": clock.market_now().isoformat(timespec="seconds"),
            **body,
        }


runs = RunService()

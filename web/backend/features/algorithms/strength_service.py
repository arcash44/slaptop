"""
The RS reference: how strong every RS_REFERENCE_FUND company has been over 12 months, so Trend
Template's RS rating ranks a stock against one fixed universe (SPY: the S&P 500) instead of
against whatever else the run checked. A stock's RS is then the same in every scan, fund and
one-stock run.

The sorted scores are kept in storage (S3 on AWS) for RS_REFERENCE_SECONDS, shared by every
server copy and the precompute; the reference fund's prices usually come from the shared price
cache, so building it costs no Alpaca calls.
"""
from __future__ import annotations

from typing import List

from ...core.storage import cached_download
from . import config
from .algorithms.trend_template import rs_score
from .price_service import PriceService, prices
from .target_service import TargetService, targets


class StrengthService:
    """Every RS_REFERENCE_FUND company's 12-month strength score (trend_template.rs_score), sorted."""

    def __init__(self, targets: TargetService = targets, prices: PriceService = prices, cfg=config):
        self.targets, self.prices, self.cfg = targets, prices, cfg

    def reference(self) -> List[float]:
        """The sorted scores, from storage when fresh; built by one server copy at a time, the
        others waiting for its file (cached_download)."""
        return cached_download(f"algorithms/strength/{self.cfg.RS_REFERENCE_FUND}.json",
                               self.cfg.RS_REFERENCE_SECONDS, self._build).value

    def check(self) -> None:
        """At startup: RS_REFERENCE_FUND is a fund whose holdings can be loaded."""
        fund = self.targets.find(self.cfg.RS_REFERENCE_FUND)
        if fund is None or fund.kind != "fund" or not fund.available:
            raise ValueError(f"algorithms config: RS_REFERENCE_FUND {self.cfg.RS_REFERENCE_FUND!r} "
                             f"isn't a fund with a holdings source")

    def _build(self) -> List[float]:
        members = self.targets.members(self.targets.require(self.cfg.RS_REFERENCE_FUND))
        bars = self.prices.bars(list(members), self.cfg.TT_LOOKBACK_DAYS)
        scores = (rs_score(series.close) for series in bars.values())
        return sorted(score for score in scores if score is not None)


strength = StrengthService()

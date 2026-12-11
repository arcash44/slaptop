"""
Today's move of a fund, approximately, and the holdings that moved it most: each of the
MOVERS_HOLDINGS largest companies' weight x its change since the previous close. Prices come in
one snapshot request (2 Alpaca calls), kept MOVERS_CACHE_SECONDS for every visitor and copy.
Its own service: its own dependency (prices) and a much shorter cache than the holdings.
"""
from __future__ import annotations

from typing import Dict, Optional

import pandas as pd

from ...core import clock
from ...core.cache import ttl_cache
from ...sources import MarketData, market
from . import config, stats
from .service import FundsService, funds


class MoversService:
    """Today's move of a fund's largest companies, and the ones that moved the fund most."""

    def __init__(self, funds: FundsService = funds, market: MarketData = market, cfg=config):
        self.funds, self.market, self.cfg = funds, market, cfg

    @ttl_cache(seconds=lambda self: self.cfg.MOVERS_CACHE_SECONDS, prefix="funds.movers")
    def movers(self, symbol: str) -> dict:
        """
        {"fund", "session": "today" or "last" (the market is closed: the last session's move),
        "delayed" (prices may be up to 15 minutes old), "covered_weight" (the % of the fund
        priced), "move_pct" (the fund's approximate move), "up" and "down" (MOVERS_SHOWN each:
        symbol, name, weight, change_pct, points)}. Raises as holdings() does.
        """
        data = self.funds.holdings(symbol)
        largest = data["holdings"][:self.cfg.MOVERS_HOLDINGS]
        prices = self.market.snapshots([c["symbol"] for c in largest]) if largest else pd.DataFrame()
        changes = self._changes(prices)
        moved = stats.contributions({c["symbol"]: c["weight"] for c in largest}, changes)
        names = {c["symbol"]: c["name"] for c in largest}
        rows = [{**m, "name": names[m["symbol"]], "points": round(m["points"], 3)} for m in moved]
        return {
            "fund": data["fund"],
            "session": "today" if self._traded_today(prices) else "last",
            "delayed": self.market.delayed,
            "covered_weight": round(sum(m["weight"] for m in moved), 1),
            "move_pct": round(sum(m["points"] for m in moved), 2),
            "up": [r for r in rows if r["points"] > 0][:self.cfg.MOVERS_SHOWN],
            "down": [r for r in rows if r["points"] < 0][:self.cfg.MOVERS_SHOWN],
        }

    @staticmethod
    def _changes(prices: pd.DataFrame) -> Dict[str, Optional[float]]:
        """{symbol: % change since the previous close}, None where it isn't known."""
        if prices.empty:
            return {}
        return {s: None if pd.isna(v) else float(v) for s, v in prices["change_pct"].items()}

    @staticmethod
    def _traded_today(prices: pd.DataFrame) -> bool:
        """Some price is from a trade today (New York); else the market is closed today."""
        if prices.empty:
            return False
        return any(not pd.isna(t) and t.date() == clock.market_today() for t in prices["price_time"])


movers = MoversService()

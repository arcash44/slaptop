"""
Today's moves. A fund's, approximately, and the holdings that moved it most: each of the
MOVERS_HOLDINGS largest companies' weight x its change since the previous close. Prices come in
one snapshot request (2 Alpaca calls) for the companies no other fund asked for lately: each
stock's price, and each fund's answer, is kept MOVERS_CACHE_SECONDS for every visitor and copy.
And the big indexes' (INDEX_FUNDS, the home page), from their funds' own prices.
Its own service: its own dependency (prices) and a much shorter cache than the holdings.
"""
from __future__ import annotations

from typing import Dict

from ...core import clock
from ...core.cache import ttl_cache
from ...sources import MarketData, market
from . import config, stats
from .service import FundsService, funds


class MoversService:
    """Today's move of a fund's largest companies and the ones that moved the fund most, and of
    the big indexes."""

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
        answer = {"fund": data["fund"], "delayed": self.market.delayed}
        if not largest:                                     # no companies (e.g. cash only)
            return {**answer, "session": "last", "covered_weight": 0, "move_pct": 0, "up": [], "down": []}
        prices = self.market.snapshots([c["symbol"] for c in largest], self.cfg.MOVERS_CACHE_SECONDS)
        changes = {symbol: row["change_pct"] for symbol, row in prices.items()}
        moved = stats.contributions({c["symbol"]: c["weight"] for c in largest}, changes)
        names = {c["symbol"]: c["name"] for c in largest}
        rows = [{**m, "name": names[m["symbol"]], "points": round(m["points"], 3)} for m in moved]
        return {
            **answer,
            "session": "today" if self._traded_today(prices) else "last",
            "covered_weight": round(sum(m["weight"] for m in moved), 1),
            "move_pct": round(sum(m["points"] for m in moved), 2),
            "up": [r for r in rows if r["points"] > 0][:self.cfg.MOVERS_SHOWN],
            "down": [r for r in rows if r["points"] < 0][:self.cfg.MOVERS_SHOWN],
        }

    @ttl_cache(seconds=lambda self: self.cfg.INDEX_REFRESH_SECONDS, prefix="funds.indexes")
    def indexes(self) -> dict:
        """
        The INDEX_FUNDS' move since the previous close: {"session": "today" or "last" (the market
        is closed: the last session's move), "delayed" (prices may be up to 15 minutes old),
        "quotes": [{symbol, name (its FUND_LABELS name), change_pct}] in INDEX_FUNDS order}. One
        snapshot request (2 Alpaca calls) per INDEX_REFRESH_SECONDS at most, for every visitor and
        copy. A fund without a price or previous close, or not in the symbol list, is left out.
        """
        prices = self.market.snapshots(self.cfg.INDEX_FUNDS, self.cfg.INDEX_REFRESH_SECONDS)
        quotes = [{"symbol": fund.symbol, "name": fund.label, "change_pct": price["change_pct"]}
                  for symbol in self.cfg.INDEX_FUNDS
                  if (price := prices.get(symbol)) and price["change_pct"] is not None
                  and (fund := self.funds.resolve(symbol))]
        return {"session": "today" if self._traded_today(prices) else "last",
                "delayed": self.market.delayed, "quotes": quotes}

    @staticmethod
    def _traded_today(prices: Dict[str, dict]) -> bool:
        """Some price is from a trade today (New York); else the market is closed today."""
        today = clock.market_today().isoformat()
        return any((row["price_time"] or "").startswith(today) for row in prices.values())


movers = MoversService()

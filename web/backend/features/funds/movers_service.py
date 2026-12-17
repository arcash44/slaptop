"""
Today's moves. A fund's, approximately, and the holdings that moved it most: each of the
MOVERS_HOLDINGS largest companies' weight x its change since the previous close. Prices come in
one snapshot request (2 Alpaca calls) for the companies no other fund asked for lately: each
stock's price, and each fund's answer, is kept MOVERS_CACHE_SECONDS for every visitor and copy.
And the big indexes' (INDEX_FUNDS, the home page), from their funds' own prices.
Each answer says when asking again is worth it (refresh_in): pages stop asking after the close,
once the delayed closing prices have arrived, and start again at the next open.
Its own service: its own dependency (prices) and a much shorter cache than the holdings.
"""
from __future__ import annotations

import logging
import math
from datetime import datetime, timedelta
from typing import Dict, Optional

from ...core import clock
from ...core.cache import ttl_cache
from ...core.errors import ServiceError
from ...sources import MarketData, market
from . import config, stats
from .service import FundsService, funds

log = logging.getLogger(__name__)


class MoversService:
    """Today's move of a fund's largest companies and the ones that moved the fund most, and of
    the big indexes."""

    def __init__(self, funds: FundsService = funds, market: MarketData = market, cfg=config):
        self.funds, self.market, self.cfg = funds, market, cfg

    @ttl_cache(seconds=lambda self: self.cfg.MOVERS_CACHE_SECONDS, prefix="funds.movers")
    def movers(self, symbol: str) -> dict:
        """
        {"fund", "session": "today" or "last" (the market is closed: the last session's move),
        "delayed" (prices may be up to 15 minutes old), "refresh_in" (_refresh_in),
        "covered_weight" (the % of the fund priced), "move_pct" (the fund's approximate move),
        "up" and "down" (MOVERS_SHOWN each: symbol, name, weight, change_pct, points)}. Raises
        as holdings() does.
        """
        data = self.funds.holdings(symbol)
        largest = data["holdings"][:self.cfg.MOVERS_HOLDINGS]
        answer = {"fund": data["fund"], "delayed": self.market.delayed, "refresh_in": self._refresh_in()}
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
        "refresh_in" (_refresh_in), "quotes": [{symbol, name (its FUND_LABELS name), change_pct}]
        in INDEX_FUNDS order}. One snapshot request (2 Alpaca calls) per INDEX_REFRESH_SECONDS at
        most, for every visitor and copy. A fund without a price or previous close, or not in the
        symbol list, is left out.
        """
        prices = self.market.snapshots(self.cfg.INDEX_FUNDS, self.cfg.INDEX_REFRESH_SECONDS)
        quotes = [{"symbol": fund.symbol, "name": fund.label, "change_pct": price["change_pct"]}
                  for symbol in self.cfg.INDEX_FUNDS
                  if (price := prices.get(symbol)) and price["change_pct"] is not None
                  and (fund := self.funds.resolve(symbol))]
        return {"session": "today" if self._traded_today(prices) else "last",
                "delayed": self.market.delayed, "refresh_in": self._refresh_in(), "quotes": quotes}

    def _refresh_in(self) -> Optional[int]:
        """
        Seconds until asking again is worth it, or None: keep asking on the page's usual
        interval. None while the market is open, and after the close until the plan's delayed
        prices have settled (delay_minutes + CLOSE_SETTLE_MARGIN_MINUTES); then the time to the
        next open (None once that has passed: the clock is cached a minute). Seconds, not a time
        of day, so a visitor's wrong computer clock doesn't matter. Measured when the answer is
        built: the answer is reused (here for its cache time, then by the page), so a page may
        resume up to a couple of minutes after the open. If Alpaca's clock or calendar can't be
        read, None: the page keeps asking.
        """
        try:
            market_clock = self.market.clock()
            if market_clock["is_open"]:
                return None
            settled = self.market.last_close() + timedelta(
                minutes=self.market.delay_minutes + self.cfg.CLOSE_SETTLE_MARGIN_MINUTES)
        except ServiceError as e:
            log.warning("Market clock unavailable (%s); pages keep refreshing", e)
            return None
        now = clock.market_now()
        if now < settled:
            return None
        wait = (datetime.fromisoformat(market_clock["next_open"]) - now).total_seconds()
        return math.ceil(wait) if wait > 0 else None     # passed: the cached clock is behind the open

    @staticmethod
    def _traded_today(prices: Dict[str, dict]) -> bool:
        """Some price is from a trade today (New York); else the market is closed today."""
        today = clock.market_today().isoformat()
        return any((row["price_time"] or "").startswith(today) for row in prices.values())


movers = MoversService()

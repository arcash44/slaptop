"""
What a run checks: a fund's companies (from the Funds feature, the same holdings as the Funds
page), or one listed stock (from the symbol list, no API call).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Tuple

from ...core import search
from ...core.errors import UnknownSymbol
from ...sources.market import MarketData, market
from ..funds.service import Fund, FundsService, funds
from . import config


@dataclass(frozen=True)
class Target:
    """What a run checks: a fund's companies, or one stock. Plain values (its repr is a cache key)."""
    kind: str                 # "fund" | "stock"
    symbol: str
    name: str
    issuer: str = ""
    available: bool = True    # a fund with a holdings source (a stock always is)

    @property
    def query(self) -> Dict[str, str]:
        """In page and API URLs: {"fund": "SPY"} or {"stock": "AAPL"}."""
        return {self.kind: self.symbol}

    @property
    def key(self) -> str:
        """In job and storage keys: "fund-SPY"."""
        return f"{self.kind}-{self.symbol}"

    def to_dict(self) -> dict:
        """The result's "kind" and "fund" / "stock" parts."""
        info = {"symbol": self.symbol, "name": self.name}
        if self.kind == "fund":
            info["issuer"] = self.issuer
        return {"kind": self.kind, self.kind: info}


class TargetService:
    """Turns tickers and typed text into Targets, and a Target into the companies it holds."""

    def __init__(self, funds: FundsService = funds, market: MarketData = market, cfg=config):
        self.funds, self.market, self.cfg = funds, market, cfg

    def find(self, symbol: str) -> Optional[Target]:
        """The ticker as a fund if it is one, else as a stock; None if unknown or ""."""
        fund = self.funds.resolve(symbol)
        return self._fund(fund) if fund else self._stock(symbol)

    @staticmethod
    def asked(fund: str, stock: str) -> Tuple[str, str]:
        """What a URL's ?fund= / ?stock= asks for: (symbol, kind). The one rule for pages and the
        API alike: stock= wins over fund=; neither is ("", "fund")."""
        return (stock, "stock") if stock else (fund, "fund")

    def require(self, symbol: str, kind: str = "fund") -> Target:
        """The fund or stock (`kind`) with this ticker. Raises UnknownSymbol (HTTP 404)."""
        if kind == "fund":
            return self._fund(self.funds.require(symbol))
        target = self._stock(symbol)
        if target is None:
            raise UnknownSymbol(symbol, "stock")
        return target

    def search(self, text: str) -> Optional[Target]:
        """What the "Run on" search box means: an exact ticker wins; otherwise the best name
        match, fund or stock (the same search as the site's main search bar)."""
        text = search.clean_query(text)
        if not text:
            return None
        return self.find(text) or self.find(search.resolve(text).symbol or "")

    def default(self) -> Optional[Target]:
        """config.DEFAULT_FUND, or None (the symbol list isn't loaded yet, or a bad setting)."""
        fund = self.funds.resolve(self.cfg.DEFAULT_FUND)
        return self._fund(fund) if fund else None

    def members(self, target: Target) -> Dict[str, dict]:
        """The companies a run checks: {symbol: {"name", "weight"}}. The fund's companies, up to
        MAX_TICKERS, by weight (weight None for a stock)."""
        if target.kind == "stock":
            return {target.symbol: {"name": target.name, "weight": None}}
        out: Dict[str, dict] = {}
        for h in self.funds.holdings(target.symbol)["holdings"]:
            if len(out) >= self.cfg.MAX_TICKERS:
                break
            if h["symbol"] not in out:
                out[h["symbol"]] = {"name": h["name"], "weight": h["weight"]}
        return out

    @staticmethod
    def _fund(fund: Fund) -> Target:
        return Target("fund", fund.symbol, fund.name, fund.issuer, fund.available)

    def _stock(self, symbol: str) -> Optional[Target]:
        company = self.market.company(symbol)
        if company is None or company.is_fund:
            return None
        return Target("stock", company.symbol, company.display_name)


targets = TargetService()

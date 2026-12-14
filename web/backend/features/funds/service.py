"""
Fund data: which listings are funds, the toggle-bar funds, fund search, and holdings sorted by
weight with their summary (concentration, sectors). What the pages show is view_service.py.

What to show is configured in config.py (displayed funds, labels, sources). Other features
(algorithms) use `funds` for fund lookups, labels, stand-ins and holdings, so every page agrees
on what a fund is, what it's called, and whether its holdings can be loaded.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Callable, List, Optional, Tuple

from ...core.cache import ttl_cache
from ...core.errors import UnknownSymbol, Unavailable
from ...sources import HoldingsSnapshot, MarketData, market, source
from . import config, stats


@dataclass(frozen=True)
class Fund:
    symbol: str
    name: str
    issuer: str
    source: Optional[str] = None      # holdings source: a name in sources.SOURCES; None = none yet
    available: bool = False           # a holdings source exists, so its companies can be listed or scanned
    label: str = ""                   # its short name (config.FUND_LABELS), else its name


class HoldingsUnavailable(Unavailable):
    """No data source is configured for this fund yet (HTTP 503)."""


class FundsService:
    """Funds: which listings are funds, the toggle-bar funds, fund search, and holdings by weight."""

    def __init__(self, market: MarketData = market,
                 source: Callable[[str], Optional[object]] = source, cfg=config):
        self.market, self.source, self.cfg = market, source, cfg

    # ---------------------------------------------------------------- lookups
    def resolve(self, symbol: str) -> Optional[Fund]:
        """
        Any fund by ticker (toggle-bar or not), or None ("" or not a fund). Name, issuer and
        holdings source are worked out from the symbol list.
        """
        company = self.market.company(symbol)
        if company is None or not (company.is_fund or company.symbol in self.cfg.FUNDS):
            return None
        lower = f"{company.display_name} {company.name}".lower()
        issuer = next((i for i in self.cfg.KNOWN_ISSUERS if i.lower() in lower), "")
        holdings_source = next((src for key, src in self.cfg.ISSUER_SOURCES if key.lower() in lower), None)
        return Fund(company.symbol, company.display_name, issuer, holdings_source,
                    available=holdings_source is not None and self.source(holdings_source) is not None,
                    label=self.cfg.FUND_LABELS.get(company.symbol, company.display_name))

    def require(self, symbol: str) -> Fund:
        """Any fund by ticker. Raises UnknownSymbol (HTTP 404)."""
        fund = self.resolve(symbol)
        if fund is None:
            raise UnknownSymbol(symbol, "fund")
        return fund

    def toggle_fund(self, symbol: str) -> Optional[Fund]:
        """One of the toggle-bar funds (config.FUNDS), or None."""
        return self.resolve(symbol) if symbol.upper() in self.cfg.FUNDS else None

    def toggle_funds(self) -> List[Fund]:
        """The toggle-bar funds, in order. Ones not in the symbol list are skipped."""
        return [f for f in map(self.resolve, self.cfg.FUNDS) if f]

    def default_fund(self) -> Optional[Fund]:
        """The fund selected when /funds opens."""
        return self.toggle_fund(self.cfg.DEFAULT_FUND) or next(iter(self.toggle_funds()), None)

    def stand_in(self, symbol: str) -> Optional[Fund]:
        """For a popular fund we can't get holdings for (e.g. QQQ), the fund that matches it (SPYG)."""
        symbol = symbol.upper()
        alt = next((key for key, covered in self.cfg.STAND_INS.items() if symbol in covered), None)
        return self.resolve(alt) if alt else None

    def stands_in_for(self, symbol: str) -> Tuple[str, ...]:
        """The popular funds this one is a stand-in for (config.STAND_INS), e.g. SPY -> VOO, IVV, ..."""
        return tuple(self.cfg.STAND_INS.get(symbol.upper(), ()))

    def supported_examples(self) -> str:
        """Which funds can be loaded today, for messages: "SPDR funds (SPY, DIA, SPTM, ...)"."""
        examples = [f.symbol for f in self.toggle_funds() if f.available][:3]
        issuers = ", ".join(issuer for issuer, _ in self.cfg.ISSUER_SOURCES)
        return f"{issuers} funds" + (f" ({', '.join(examples)}, ...)" if examples else "")

    # ---------------------------------------------------------------- search
    @ttl_cache(seconds=lambda self: self.cfg.SEARCH_CACHE_SECONDS)
    def search(self, query: str, limit: Optional[int] = None) -> List[dict]:
        """
        Fund suggestions for the fund search bar, SEARCH_SUGGESTIONS of them unless `limit`
        says otherwise ([] for no query). Same algorithm as the main search, run over funds/ETFs
        only. Cached: queries repeat a lot.
        """
        if not query:
            return []
        # The toggle-bar funds get a small boost so ties go to them ("spdr dow" -> DIA).
        featured = set(self.cfg.FUNDS)
        matches = self.market.search_funds(query, limit=self.cfg.SEARCH_POOL)
        matches.sort(key=lambda m: -(m["score"] + (self.cfg.FEATURED_BOOST if m["symbol"] in featured else 0)))
        wanted = limit or self.cfg.SEARCH_SUGGESTIONS
        found = []
        for m in matches:
            fund = self.resolve(m["symbol"])
            if fund:
                found.append({"symbol": m["symbol"], "display_name": m["display_name"],
                              "exchange": m.get("exchange"), "score": m["score"], "match": m["match"],
                              "available": fund.available})
                if len(found) == wanted:
                    break
        return found

    def best_match(self, query: str) -> Optional[str]:
        """Best fund ticker for a submitted search, or None."""
        results = self.search(query, limit=1)
        return results[0]["symbol"] if results else None

    # ---------------------------------------------------------------- holdings
    @ttl_cache(seconds=lambda self: self.cfg.HOLDINGS_CACHE_SECONDS)
    def holdings(self, symbol: str) -> dict:
        """
        The fund's companies, largest weight first and ranked 1..n, with its summary (count,
        top-N weight, the largest, effective holdings, sectors), and everything else it holds
        (cash, futures, holdings not listed in the US) as "other". Ready for JSON. Raises
        UnknownSymbol (not a fund), HoldingsUnavailable (no source) or SourceError (source failed).
        """
        fund = self.require(symbol)
        snap = self._load_snapshot(fund)
        companies, other = [], []
        for h in sorted(snap.holdings, key=lambda h: h.weight, reverse=True):
            company = self.market.company(h.symbol)
            weight = round(h.weight, 4)
            if company is None:
                other.append({"symbol": h.symbol, "name": h.name, "weight": weight})
            else:
                companies.append({"rank": len(companies) + 1, "symbol": company.symbol,
                                  "name": company.display_name, "weight": weight,
                                  "sector": h.sector or self.cfg.OTHER_SECTOR})
        effective = stats.effective_holdings([c["weight"] for c in companies])
        return {
            "fund": asdict(fund),
            "as_of": snap.as_of,
            "stale": snap.stale,                   # True: today's download failed, this is the last copy
            "source": snap.source,
            "source_url": snap.source_url,
            "count": len(companies),
            "top_n": self.cfg.TOP_N_SUMMARY,
            "top_weight": round(sum(c["weight"] for c in companies[:self.cfg.TOP_N_SUMMARY]), 2),
            "largest": {k: companies[0][k] for k in ("symbol", "name", "weight")} if companies else None,
            "effective_holdings": None if effective is None else round(effective, 1),
            "sectors": stats.sector_weights(companies),
            "holdings": companies,
            "other": other,
            "other_weight": round(sum(o["weight"] for o in other), 2),
        }

    def unavailable_message(self, fund: Fund) -> str:
        """Why a fund's holdings can't be shown, with the funds that can and its stand-in."""
        alt = self.stand_in(fund.symbol)
        return (f"No holdings data source is set up for {fund.symbol} yet. "
                f"Holdings are currently available for {self.supported_examples()}."
                + (f" The closest one available: {alt.symbol} ({alt.label})." if alt else ""))

    def _load_snapshot(self, fund: Fund) -> HoldingsSnapshot:
        """The fund's holdings from its source, which keeps them in storage (local disk now, S3 on
        AWS) for HOLDINGS_REFRESH_HOURS and falls back to the last copy if a download fails."""
        if not fund.available:
            raise HoldingsUnavailable(self.unavailable_message(fund))
        return self.source(fund.source).fetch(fund.symbol, max_age=self.cfg.HOLDINGS_REFRESH_HOURS * 3600)


funds = FundsService()

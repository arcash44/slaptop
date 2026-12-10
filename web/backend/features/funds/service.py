"""
Funds logic: which listings are funds, the toggle-bar funds, fund search, holdings sorted
by weight, and what the funds pages show.

What to show is configured in config.py (displayed funds, labels, page text, sources). Other
features (algorithms) use `funds` for fund lookups, labels, stand-ins and holdings, so every
page agrees on what a fund is, what it's called, and whether its holdings can be loaded.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from itertools import islice
from typing import Callable, List, Optional, Tuple

from fastapi import Request

from ...core import navigation
from ...core.cache import ttl_cache
from ...core.errors import UnknownSymbol, Unavailable, unknown_symbol_message
from ...core.navigation import Page
from ...core.search import clean_query, looks_like_ticker
from ...sources import HoldingsSnapshot, MarketData, market, source
from . import config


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
    """Funds: which listings are funds, the toggle-bar funds, fund search, holdings by weight,
    and the funds pages."""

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
        matches = self.market.search_funds(query, limit=200)   # wide pool so the boost can lift featured funds
        matches.sort(key=lambda m: -(m["score"] + (self.cfg.FEATURED_BOOST if m["symbol"] in featured else 0)))
        found = ((m, self.resolve(m["symbol"])) for m in matches)
        return [{"symbol": m["symbol"], "display_name": m["display_name"], "exchange": m.get("exchange"),
                 "score": m["score"], "match": m["match"], "available": fund.available}
                for m, fund in islice(((m, f) for m, f in found if f), limit or self.cfg.SEARCH_SUGGESTIONS)]

    def best_match(self, query: str) -> Optional[str]:
        """Best fund ticker for a submitted search, or None."""
        results = self.search(query, limit=1)
        return results[0]["symbol"] if results else None

    # ---------------------------------------------------------------- holdings
    @ttl_cache(seconds=lambda self: self.cfg.HOLDINGS_CACHE_SECONDS)
    def holdings(self, symbol: str) -> dict:
        """
        Every holding in the fund, largest weight first, ready for JSON. Raises UnknownSymbol
        (not a fund), HoldingsUnavailable (no source) or SourceError (source failed).
        """
        fund = self.require(symbol)
        snap = self._load_snapshot(fund)
        rows = sorted(snap.holdings, key=lambda h: h.weight, reverse=True)
        holdings = []
        for rank, h in enumerate(rows, start=1):
            company = self.market.company(h.symbol)
            holdings.append({
                "rank": rank,
                "symbol": company.symbol if company else h.symbol,
                "name": company.display_name if company else h.name,
                "weight": round(h.weight, 4),
                "shares": h.shares,
                "has_page": company is not None,   # links to /stock/<symbol> when True
            })
        return {
            "fund": asdict(fund),
            "as_of": snap.as_of,
            "stale": snap.stale,                   # True: today's download failed, this is the last copy
            "source": snap.source,
            "source_url": snap.source_url,
            "count": len(holdings),
            "top_n": self.cfg.TOP_N_SUMMARY,
            "top_weight": round(sum(h["weight"] for h in holdings[:self.cfg.TOP_N_SUMMARY]), 2),
            "holdings": holdings,
        }

    def _load_snapshot(self, fund: Fund) -> HoldingsSnapshot:
        """The fund's holdings from its source, which keeps them in storage (local disk now, S3 on
        AWS) for HOLDINGS_REFRESH_HOURS and falls back to the last copy if a download fails."""
        if not fund.available:
            alt = self.stand_in(fund.symbol)
            raise HoldingsUnavailable(
                f"No holdings data source is set up for {fund.symbol} yet. "
                f"Holdings are currently available for {self.supported_examples()}."
                + (f" The closest one available: {alt.symbol} ({alt.label})." if alt else ""))
        return self.source(fund.source).fetch(fund.symbol, max_age=self.cfg.HOLDINGS_REFRESH_HOURS * 3600)

    # ---------------------------------------------------------------- pages
    def funds_page(self, request: Request, fund: str) -> Page:
        """/funds?fund=: the toggle bar with that fund selected (none: DEFAULT_FUND). A fund that
        isn't on the toggle bar goes to its own page; a misspelled one to the canonical spelling."""
        if not fund:
            selected = self.default_fund()
        elif not looks_like_ticker(fund):
            return self._unknown_fund(fund)
        else:
            selected = self.toggle_fund(fund)
            if selected is None:
                return Page.go(navigation.to_result(navigation.path(request, "fund_page", symbol=fund.upper())))
            if selected.symbol != fund:
                return Page.go(navigation.to_canonical(
                    navigation.path(request, "funds_page", query={"fund": selected.symbol})))
        toggle = self.toggle_funds()
        symbol = selected.symbol if selected else ""
        return Page("funds/funds.html", {
            "funds": toggle,
            "selected": symbol,
            "selected_index": next((i for i, f in enumerate(toggle) if f.symbol == symbol), 0),
            "canonical": True,
        })

    def fund_page(self, request: Request, symbol: str) -> Page:
        """/funds/<FUND>: any fund's own page (canonical spelling: its ticker)."""
        fund = self.resolve(symbol) if looks_like_ticker(symbol) else None
        if fund is None:
            return self._unknown_fund(symbol)
        if fund.symbol != symbol:
            return Page.go(navigation.to_canonical(navigation.path(request, "fund_page", symbol=fund.symbol)))
        return Page("funds/fund.html", {"fund": fund, "canonical": True})

    def search_page(self, request: Request, q: str) -> Page:
        """/funds/search?q=: the best matching fund's page, else a message (404 for no match)."""
        query = clean_query(q)
        symbol = self.best_match(query)
        if symbol:
            return Page.go(navigation.to_result(navigation.path(request, "fund_page", symbol=symbol)))
        message = self.cfg.SEARCH_NO_MATCH_MESSAGE.format(query=query) if query else self.cfg.SEARCH_EMPTY_MESSAGE
        return Page("funds/fund.html", {"fund": None, "query": query, "message": message},
                    status=404 if query else 200)

    def link(self, request: Request, symbol: str) -> Optional[Tuple[str, str]]:
        """Other pages' link to a fund's holdings (Feature.link_for); None if it isn't a fund."""
        fund = self.resolve(symbol)
        if fund is None:
            return None
        return navigation.path(request, "fund_page", symbol=fund.symbol), self.cfg.LINK_TEXT.format(symbol=fund.symbol)

    def _unknown_fund(self, typed: str) -> Page:
        return Page("funds/fund.html", {"fund": None, "query": typed,
                                        "message": unknown_symbol_message(typed, "fund")}, status=404)


funds = FundsService()

"""
Fund data: which listings are funds, the toggle-bar funds, fund search, and holdings sorted by
weight with their summary (concentration, sectors). What the pages show is view_service.py.

What to show is configured in config.py (displayed funds, labels, sources). Other features
(algorithms) use `funds` for fund lookups, labels, stand-ins and holdings, so every page agrees
on what a fund is, what it's called, and whether its holdings can be loaded.
"""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from typing import Callable, Dict, List, Optional, Tuple

from ...core.cache import ttl_cache
from ...core.errors import ServiceError, UnknownSymbol, Unavailable
from ...sources import HoldingsSnapshot, MarketData, market, source
from . import config, stats

log = logging.getLogger(__name__)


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
        """For a popular fund we can't get holdings for (e.g. QQQ), the fund that matches it (QNDX)."""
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
        sectors = self.sector_lookup()
        companies, other = [], []
        for h in sorted(snap.holdings, key=lambda h: h.weight, reverse=True):
            company = self.market.company(h.symbol)
            weight = round(h.weight, 4)
            if company is None:
                other.append({"symbol": h.symbol, "name": h.name, "weight": weight})
            else:
                companies.append({"rank": len(companies) + 1, "symbol": company.symbol,
                                  "name": company.display_name, "weight": weight,
                                  "sector": h.sector or sectors.get(company.symbol) or self.cfg.OTHER_SECTOR})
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

    def sector_lookup(self) -> Dict[str, str]:
        """
        Each company's sector, for the holdings the issuer gives none: {symbol: GICS sector}.
        First the Select Sector SPDR fund a company is in (SECTOR_FUNDS), then the sectors the
        SECTOR_GIVING_FUNDS' own files list (MDY: the mid caps, which SPTM holds too); a company
        in both keeps the first. The issuer's own sector, where given, still wins (holdings()).

        Small caps are in none of them and stay OTHER_SECTOR (the owner's decision, 2026-12-15:
        nothing free covers the S&P 600). So SPY, DIA, QNDX, SPYG, MDY and the sector funds get full
        sectors; SPTM gets its large and mid caps', plus "Other" for its small caps (a few
        percent of its weight); SPSM is almost all "Other", so its page shows no sector buttons.

        The funds load at once, one thread each, so a cold start (no copies stored yet) or a
        slow State Street costs a visitor's request about one download, not one per fund in a
        row. A fund that can't be loaded (no copy kept, no source) is left out with a warning, so
        its companies show as OTHER_SECTOR until it loads, and holdings still answer.
        """
        given_by = self._sector_sources()
        with ThreadPoolExecutor(max(1, len(given_by))) as pool:
            loaded = list(pool.map(lambda given: self._sectors_or_none(*given), given_by))
        found: Dict[str, str] = {}
        for fund_sectors in loaded:                      # in config order: the first fund wins
            for company, name in fund_sectors.items():
                found.setdefault(company, name)
        return found

    def warm_sectors(self) -> None:
        """
        The precompute job (python -m server.warm): load every fund sector_lookup reads, so each
        is kept in storage for every copy. Tries them all, then raises if any failed, so the
        precompute exits 1 (its alarm) instead of reporting success while companies quietly show
        as OTHER_SECTOR. Page requests use the forgiving sector_lookup instead.
        """
        given_by = self._sector_sources()
        failed = []
        for fund_symbol, sector in given_by:
            try:
                self._fund_sectors(fund_symbol, sector)
            except ServiceError as e:
                log.warning("Sector fund %s failed to load (%s)", fund_symbol, e)
                failed.append(fund_symbol)
        if failed:
            raise RuntimeError(f"{len(failed)} of {len(given_by)} sector funds failed: {', '.join(failed)}")

    def _sector_sources(self) -> List[Tuple[str, Optional[str]]]:
        """Where sectors come from, in the order they count: (fund, its one sector) for each
        SECTOR_FUNDS fund, then (fund, None) for each SECTOR_GIVING_FUNDS fund (its own file's)."""
        return [*self.cfg.SECTOR_FUNDS.items(), *((symbol, None) for symbol in self.cfg.SECTOR_GIVING_FUNDS)]

    def _sectors_or_none(self, fund_symbol: str, sector: Optional[str]) -> Dict[str, str]:
        """_fund_sectors, or no sectors (with a warning) if this fund can't be loaded."""
        try:
            return self._fund_sectors(fund_symbol, sector)
        except ServiceError as e:
            log.warning("Sectors from %s unavailable (%s); its companies show as %s",
                        fund_symbol, e, self.cfg.OTHER_SECTOR)
            return {}

    @ttl_cache(seconds=lambda self: self.cfg.SECTOR_FUNDS_CACHE_SECONDS, prefix="funds.sectors")
    def _fund_sectors(self, fund_symbol: str, sector: Optional[str]) -> Dict[str, str]:
        """The sector of each company in this fund: `sector` for every one (a sector fund), or
        each one's own as the issuer gives it (None: a SECTOR_GIVING_FUNDS fund). Its holdings
        come through the same storage as holdings() (shared by every copy, the last copy served
        if State Street fails); each fund is cached on its own, so one that fails is asked again
        next time while the others aren't. Raises as holdings() does."""
        found: Dict[str, str] = {}
        for h in self._load_snapshot(self.require(fund_symbol)).holdings:
            company = self.market.company(h.symbol)
            if company is not None and (sector or h.sector):
                found.setdefault(company.symbol, sector or h.sector)
        return found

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

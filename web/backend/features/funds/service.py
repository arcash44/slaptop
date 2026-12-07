"""
Funds logic: the toggle-bar funds, fund search, and holdings sorted by weight.

What to show is configured in config.py (displayed funds, page text, sources).
Other features (algorithms) use this module for fund lookups, stand-ins and holdings,
so every page agrees on what a fund is and whether its holdings can be loaded.
"""
from __future__ import annotations

import logging
from dataclasses import asdict, dataclass
from typing import List, Optional, Tuple

import data_stream as ds

from ...core.cache import ttl_cache
from ...core.errors import NotFound, Unavailable
from ...sources import HoldingsSnapshot, SourceError, get_source
from . import config

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Fund:
    symbol: str
    name: str
    issuer: str
    source: Optional[str] = None       # holdings source: a name in sources.SOURCES; None = none yet
    label: str = ""                    # toggle-bar text (config.FUNDS), else the ticker
    sublabel: str = ""


class HoldingsUnavailable(Unavailable):
    """No data source is configured for this fund yet (HTTP 503)."""


def not_a_fund(symbol: str) -> NotFound:
    return NotFound(f"{symbol.upper()} isn't a fund we recognize.")


def _tab(symbol: str) -> Optional[config.Tab]:
    symbol = symbol.upper()
    return next((t for t in config.FUNDS if t.symbol.upper() == symbol), None)


def stands_in_for(symbol: str) -> Tuple[str, ...]:
    """The popular funds this one is a stand-in for (config.STAND_INS), e.g. SPY -> VOO, IVV, ..."""
    return tuple(config.STAND_INS.get(symbol.upper(), ()))


def stand_in(symbol: str) -> Optional[Fund]:
    """For a popular fund we can't get holdings for (e.g. QQQ), the fund that matches it (SPYG)."""
    symbol = symbol.upper()
    alt = next((key for key, covered in config.STAND_INS.items() if symbol in covered), None)
    return resolve_fund(alt) if alt else None


def has_holdings(fund: Optional[Fund]) -> bool:
    """Is there a holdings source for this fund (so its companies can be listed or scanned)?"""
    return bool(fund) and get_source(fund.source) is not None


def tab_funds() -> List[Fund]:
    """The toggle-bar funds (config.FUNDS), in order. Ones not in the symbol list are skipped."""
    funds = [resolve_fund(t.symbol) for t in config.FUNDS]
    return [f for f in funds if f]


def list_funds() -> List[dict]:
    """The toggle-bar funds, ready for templates/JSON."""
    return [{**asdict(f), "available": has_holdings(f)} for f in tab_funds()]


def get_fund(symbol: str) -> Optional[Fund]:
    """One of the toggle-bar funds, or None."""
    return resolve_fund(symbol) if _tab(symbol) else None


def default_fund() -> Optional[Fund]:
    """The fund selected when /funds opens."""
    return get_fund(config.DEFAULT_FUND) or next(iter(tab_funds()), None)


def is_fund_name(name: str) -> bool:
    """Is this listing a fund (a basket of stocks)? Shared rule in data_stream/symbols.py."""
    return ds.is_fund(name)


def resolve_fund(symbol: str) -> Optional[Fund]:
    """
    Any fund by ticker (toggle-bar or not). Name, issuer, and data source are
    worked out from the symbol list; config.FUNDS can override name/issuer.
    """
    tab = _tab(symbol)
    company = ds.get_company(symbol)
    if not company or not (tab or is_fund_name(company.get("name", ""))):
        return None
    name = (tab and tab.name) or company["display_name"]
    lower = f"{name} {company.get('name', '')}".lower()
    issuer = (tab and tab.issuer) or next((i for i in config.KNOWN_ISSUERS if i.lower() in lower), "")
    source = next((source_name for key, source_name in config.ISSUER_SOURCES if key.lower() in lower), None)
    sym = company["symbol"]
    return Fund(sym, name, issuer, source,
                label=tab.label if tab else sym,
                sublabel=(tab.sublabel or sym) if tab else issuer)


@ttl_cache(seconds=config.SEARCH_CACHE_SECONDS)
def search_funds(query: str, limit: int = config.SEARCH_SUGGESTIONS) -> List[dict]:
    """
    Fund suggestions for the fund search bar. Same algorithm as the main search
    (data_stream.search_funds), run over funds/ETFs only. Cached: queries repeat a lot.
    """
    # The toggle-bar funds get a small boost so ties go to them ("spdr dow" -> DIA).
    featured = {t.symbol.upper() for t in config.FUNDS}
    matches = ds.search_funds(query, limit=200)  # wide pool so the boost can lift featured funds
    matches.sort(key=lambda m: -(m["score"] + (config.FEATURED_BOOST if m["symbol"] in featured else 0)))
    out = []
    for m in matches[:limit]:
        fund = resolve_fund(m["symbol"])
        out.append({"symbol": m["symbol"], "display_name": m["display_name"],
                    "exchange": m.get("exchange"), "score": m["score"], "match": m["match"],
                    "available": has_holdings(fund)})
    return out


def best_fund(query: str) -> Optional[str]:
    """Best fund ticker for a submitted search, or None."""
    results = search_funds(query, limit=1)
    return results[0]["symbol"] if results else None


def supported_issuers() -> List[str]:
    return [issuer for issuer, _ in config.ISSUER_SOURCES]


def supported_examples() -> str:
    """Which funds can be loaded today, for messages: "SPDR funds (SPY, DIA, XLK, ...)"."""
    examples = [f.symbol for f in tab_funds() if has_holdings(f)][:3]
    issuers = ", ".join(supported_issuers())
    return f"{issuers} funds" + (f" ({', '.join(examples)}, ...)" if examples else "")


# ---------------------------------------------------------------- holdings
def _load_snapshot(fund: Fund) -> HoldingsSnapshot:
    """The fund's holdings from its source, which keeps them in storage (local disk now, S3 on
    AWS) for HOLDINGS_REFRESH_HOURS and falls back to the last copy if a download fails."""
    source = get_source(fund.source)
    if source is None:
        alt = stand_in(fund.symbol)
        raise HoldingsUnavailable(
            f"No holdings data source is set up for {fund.symbol} yet. "
            f"Holdings are currently available for {supported_examples()}."
            + (f" The closest one available: {alt.symbol} ({alt.label if alt.label != alt.symbol else alt.name})."
               if alt else ""))
    return source.fetch(fund.symbol, max_age=config.HOLDINGS_REFRESH_HOURS * 3600)


@ttl_cache(seconds=config.HOLDINGS_CACHE_SECONDS)
def get_holdings(symbol: str) -> dict:
    """
    Every holding in the fund, largest weight first, ready for JSON. Raises NotFound
    (not a fund), HoldingsUnavailable (no source) or SourceError (source failed).
    """
    fund = resolve_fund(symbol)
    if fund is None:
        raise not_a_fund(symbol)
    snap = _load_snapshot(fund)

    rows = sorted(snap.holdings, key=lambda h: h.weight, reverse=True)
    holdings = []
    for rank, h in enumerate(rows, start=1):
        company = ds.get_company(h.symbol) if h.symbol else None
        holdings.append({
            "rank": rank,
            "symbol": company["symbol"] if company else h.symbol,
            "name": company["display_name"] if company else h.name,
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
        "top_n": config.TOP_N_SUMMARY,
        "top_weight": round(sum(h["weight"] for h in holdings[:config.TOP_N_SUMMARY]), 2),
        "holdings": holdings,
    }


__all__ = ["Fund", "tab_funds", "list_funds", "get_fund", "default_fund", "resolve_fund", "has_holdings",
           "stand_in", "stands_in_for", "search_funds", "best_fund", "supported_issuers",
           "supported_examples", "get_holdings",
           "not_a_fund", "HoldingsUnavailable", "SourceError"]

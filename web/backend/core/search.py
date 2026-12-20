"""
Search box -> ticker. The steps the website takes with whatever was typed:

    1. clean_query()   trim, cap length, reject empty input
    2. suggest()       ranked matches for the autocomplete dropdown
    3. resolve()       pick the single best ticker for a submitted search (other searches use
                       it too, e.g. the algorithms page's "Run on")

The matching algorithm itself lives in data_stream/symbols.py so the website,
scripts, and any future service all share one implementation. Suggestions are cached for a
few minutes: people type the same prefixes ("a", "ap", "app") over and over, and each fresh
search scans every listed symbol. A lookup loads the symbol list if startup couldn't, so each
runs inside budget.alpaca_call(): a failed load is UpstreamError, MarketBusy or MarketNotSetUp,
like any Alpaca call.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import List, Optional

import data_stream as ds

from ..settings import get_settings
from . import config as site
from .budget import alpaca_call
from .cache import ttl_cache

log = logging.getLogger(__name__)
_TICKER = re.compile(r"[A-Z0-9.\-]{1,10}")          # BRK.B, BRK-B, SPY, 7203 ...
SUGGESTION_CACHE_SECONDS = 300


@dataclass
class SearchResult:
    query: str
    symbol: Optional[str] = None                     # set when a confident match was found
    suggestions: List[dict] = field(default_factory=list)
    message: Optional[str] = None                    # shown to the user when there's no match

    @property
    def found(self) -> bool:
        return self.symbol is not None


def clean_query(raw: Optional[str]) -> str:
    return (raw or "").strip()[:site.MAX_QUERY_LENGTH]


def looks_like_ticker(text: Optional[str]) -> bool:
    """Could this be a ticker? Pages check before putting typed text into a redirect URL."""
    return bool(_TICKER.fullmatch((text or "").strip().upper()))


def suggest(raw: Optional[str], limit: Optional[int] = None) -> List[dict]:
    """Autocomplete suggestions: [{symbol, display_name, exchange, score, match}, ...]."""
    q = clean_query(raw)
    if not q:
        return []
    return _suggest(q.lower(), limit or get_settings().search_suggestion_limit)


@ttl_cache(seconds=SUGGESTION_CACHE_SECONDS)
def _suggest(q: str, limit: int) -> List[dict]:
    with alpaca_call():
        matches = ds.search_symbols(q, limit=limit)
    return [{k: m[k] for k in ("symbol", "display_name", "exchange", "score", "match")} for m in matches]


def resolve(raw: Optional[str]) -> SearchResult:
    """Best ticker for a submitted search, plus alternatives if it wasn't confident."""
    q = clean_query(raw)
    if not q:
        return SearchResult(query=q, message=site.NO_MATCH_TEXTS["empty"])
    with alpaca_call():
        symbol = ds.resolve_symbol(q)
    if symbol:
        return SearchResult(query=q, symbol=symbol)
    return SearchResult(query=q, suggestions=suggest(q, limit=site.NO_MATCH_SUGGESTIONS),
                        message=site.NO_MATCH_TEXTS["none"].format(query=q))


def warm_up() -> None:
    """Load the symbol list at startup so the first search is instant. Without Alpaca keys
    there's nothing to load yet: the first search loads it once they're set."""
    if not ds.has_keys():
        log.warning("No Alpaca keys yet: open the site to set them up (or fill in alpaca/.env)")
        return
    ds.load_symbols()


def ready() -> bool:
    """Is the symbol list loaded (so search, stock and fund pages can answer)? For /readyz."""
    return ds.symbols_loaded()

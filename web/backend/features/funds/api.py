"""
Funds JSON API (mounted under /api/v1).

    /api/v1/funds                      the funds in the toggle bar
    /api/v1/funds/search?q=...         fund suggestions for the search bar
    /api/v1/funds/<FUND>/holdings      every company, largest weight first, with the fund's summary
    /api/v1/funds/<FUND>/movers        today's approximate move and the holdings that moved it
    /api/v1/funds/indexes              the big indexes' move today, by their funds (the home page)
"""
from __future__ import annotations

from fastapi import APIRouter, Query

from ...core import config as site
from ...core.search import clean_query
from .movers_service import movers
from .service import funds

router = APIRouter(prefix="/funds", tags=["funds"])


@router.get("")
def api_funds():
    return {"funds": funds.toggle_funds()}


@router.get("/search")
def api_fund_search(q: str = Query("", max_length=site.MAX_QUERY_LENGTH)):
    query = clean_query(q)
    return {"query": query, "results": funds.search(query)}


@router.get("/indexes")
def api_indexes():
    """502 if Alpaca fails."""
    return movers.indexes()


@router.get("/{symbol}/holdings")
def api_holdings(symbol: str):
    """404 not a fund, 503 no holdings source for it, 502 the source failed (core/errors.py)."""
    return funds.holdings(symbol.upper())


@router.get("/{symbol}/movers")
def api_movers(symbol: str):
    """The same errors as the holdings, and 502 if Alpaca fails."""
    return movers.movers(symbol.upper())

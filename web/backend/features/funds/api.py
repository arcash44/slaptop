"""
Funds JSON API (mounted under /api/v1).

    /api/v1/funds                      the funds in the toggle bar
    /api/v1/funds/search?q=...         fund suggestions for the search bar
    /api/v1/funds/<FUND>/holdings      every holding, largest weight first
"""
from __future__ import annotations

from fastapi import APIRouter, Query

from ...core.search import MAX_QUERY_LENGTH, clean_query
from .service import funds

router = APIRouter(prefix="/funds", tags=["funds"])


@router.get("")
def api_funds():
    return {"funds": funds.toggle_funds()}


@router.get("/search")
def api_fund_search(q: str = Query("", max_length=MAX_QUERY_LENGTH)):
    query = clean_query(q)
    return {"query": query, "results": funds.search(query)}


@router.get("/{symbol}/holdings")
def api_holdings(symbol: str):
    """404 not a fund, 503 no holdings source for it, 502 the source failed (core/errors.py)."""
    return funds.holdings(symbol.upper())

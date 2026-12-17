"""
Stocks JSON API (mounted under /api/v1).

    /api/v1/stocks/<TICKER>/quote             price header data
    /api/v1/stocks/<TICKER>/chart?range=5d    chart series + daily summary
    /api/v1/stocks/chart-ranges               ranges the chart supports

Quotes and charts not already cached count against a per-visitor limit (NEW_LOOKUPS_PER_MINUTE).

Errors (core/errors.py): 404 unknown ticker, 400 unknown range, 429 too many new lookups,
502 market data failed, 503 the market data budget is busy.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Query, Request

from ...core.throttle import client_ip
from .service import stocks

router = APIRouter(prefix="/stocks", tags=["stocks"])


@router.get("/{symbol}/quote")
def api_quote(request: Request, symbol: str):
    return stocks.quote(symbol, client_ip(request))


@router.get("/{symbol}/chart")
def api_chart(request: Request, symbol: str, range_: Optional[str] = Query(None, alias="range", max_length=12)):
    return stocks.chart(symbol, range_, client_ip(request))


@router.get("/chart-ranges")
def api_chart_ranges():
    return {"ranges": stocks.range_options()}
